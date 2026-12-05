"""Inspect source-package artifacts and verify clean Debian extraction."""

from __future__ import annotations

import json
import os
import re
import stat
import tarfile
import tempfile
from pathlib import Path

from packaging_common import (
    PackagingError,
    SourcePackageError,
    parse_checksums_file,
    parse_deb822,
    run_checked,
    sha256_file,
)
from source_build import CHECKSUMS_NAME, REPORT_SCHEMA_VERSION, SOURCE_REPORT_NAME
from source_input import (
    extract_tar,
    reject_source_artifacts,
    validated_tar_members,
    verify_spot_checks,
)
from source_model import (
    DEFAULT_PACKAGING_DIR,
    DEFAULT_PIN_PATH,
    PerfettoPin,
    SourceInspection,
    dpkg_parsechangelog,
    expected_canonical_names,
    read_debian_metadata,
)


def _tree_inventory(
    root: Path,
    *,
    reject_special: bool = True,
) -> dict[str, str]:
    inventory: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        if stat.S_ISREG(mode):
            permissions = stat.S_IMODE(mode)
            inventory[relative] = f"{sha256_file(path)}:{permissions:04o}"
            continue
        if reject_special:
            raise SourcePackageError(f"special file in packaging tree: {relative}")
        if stat.S_ISLNK(mode):
            inventory[relative] = "symlink:" + os.readlink(path)
            continue
        raise SourcePackageError(f"unsupported file in tree: {relative}")
    return inventory


def _extract_debian_tar(debian_tar: Path, destination: Path) -> Path:
    tar, members = validated_tar_members(
        debian_tar,
        expected_root="debian",
    )
    try:
        tar.extractall(path=destination, members=members)
    except (OSError, tarfile.TarError) as error:
        raise SourcePackageError(
            f"cannot extract Debian changes archive: {error}"
        ) from error
    finally:
        tar.close()
    debian = destination / "debian"
    if not debian.is_dir():
        raise SourcePackageError(
            "Debian changes archive did not contain a debian/ tree"
        )
    return debian
def _validate_dsc(
    dsc_path: Path,
    expected_names: tuple[str, str, str],
    expected_format: str = "3.0 (quilt)",
) -> tuple[dict[str, str], dict[str, str]]:
    try:
        fields = parse_deb822(dsc_path.read_text(encoding="utf-8"))
    except OSError as error:
        raise SourcePackageError(f"cannot read .dsc: {error}") from error
    except PackagingError as error:
        raise SourcePackageError(str(error)) from error
    if fields.get("Format") != expected_format:
        raise SourcePackageError(
            f"unexpected source format: {fields.get('Format')}"
        )
    checksum_lines = fields.get("Checksums-Sha256", "").splitlines()
    checksums: dict[str, str] = {}
    sizes: dict[str, int] = {}
    for line in checksum_lines:
        match = re.fullmatch(r"([0-9a-f]{64}) ([0-9]+) ([^/\\]+)", line)
        if not match:
            raise SourcePackageError(f"invalid .dsc checksum line: {line}")
        digest, size, name = match.groups()
        checksums[name] = digest
        sizes[name] = int(size)
    referenced = set(checksums)
    expected_references = {expected_names[1], expected_names[2]}
    if referenced != expected_references:
        raise SourcePackageError(
            ".dsc references mismatch: "
            f"expected {sorted(expected_references)}, got {sorted(referenced)}"
        )
    for name, digest in checksums.items():
        path = dsc_path.parent / name
        if path.stat().st_size != sizes[name]:
            raise SourcePackageError(f".dsc size mismatch for {name}")
        if sha256_file(path) != digest:
            raise SourcePackageError(f".dsc checksum mismatch for {name}")
    return fields, checksums


def _compare_packaging_tree(extracted: Path, expected: Path) -> dict[str, str]:
    expected_inventory = _tree_inventory(expected)
    actual_inventory = _tree_inventory(extracted)
    if actual_inventory != expected_inventory:
        expected_names = set(expected_inventory)
        actual_names = set(actual_inventory)
        missing = sorted(expected_names - actual_names)
        extra = sorted(actual_names - expected_names)
        changed = sorted(
            name
            for name in expected_names & actual_names
            if expected_inventory[name] != actual_inventory[name]
        )
        raise SourcePackageError(
            "Debian packaging tree mismatch: "
            f"missing={missing}, extra={extra}, changed={changed}"
        )
    return actual_inventory


def inspect_source_set(
    source_dir: Path,
    pin: PerfettoPin,
    packaging_dir: Path = DEFAULT_PACKAGING_DIR,
    pin_path: Path = DEFAULT_PIN_PATH,
    *,
    allow_unrelated: bool = True,
) -> SourceInspection:
    if not source_dir.is_dir():
        raise SourcePackageError(f"source directory not found: {source_dir}")
    stage_entries = list(source_dir.iterdir())

    fixed_metadata = read_debian_metadata(packaging_dir)
    expected_dsc, expected_orig, expected_debian = expected_canonical_names(
        fixed_metadata, pin
    )
    expected_names = {expected_dsc, expected_orig, expected_debian}
    dsc_path = source_dir / expected_dsc
    orig_path = source_dir / expected_orig
    debian_path = source_dir / expected_debian
    for path in (dsc_path, orig_path, debian_path):
        if not path.exists() or path.is_symlink() or path.stat().st_size == 0:
            raise SourcePackageError(f"missing or empty source artifact: {path.name}")
    owned_paths = [
        *(source_dir / name for name in expected_names),
        source_dir / SOURCE_REPORT_NAME,
        source_dir / CHECKSUMS_NAME,
    ]
    if any(
        not path.exists() or path.is_symlink() or not path.is_file()
        for path in owned_paths
    ):
        raise SourcePackageError("source output is missing an owned regular file")
    if not allow_unrelated and (
        len(stage_entries) != 5
        or {path.name for path in stage_entries} != set(expected_names) | {
            SOURCE_REPORT_NAME,
            CHECKSUMS_NAME,
        }
    ):
        raise SourcePackageError(
            "staged source output must contain exactly the five owned files"
        )

    dsc_fields, _ = _validate_dsc(
        dsc_path,
        (expected_dsc, expected_orig, expected_debian),
        fixed_metadata.source_format,
    )
    if dsc_fields.get("Source") != fixed_metadata.source:
        raise SourcePackageError(".dsc Source does not match debian/control")
    if dsc_fields.get("Version") != fixed_metadata.version:
        raise SourcePackageError(".dsc Version does not match debian/changelog")

    with tempfile.TemporaryDirectory(prefix="perfetto-source-inspect-") as work:
        work_path = Path(work)
        upstream = extract_tar(orig_path, work_path, pin.source_directory)
        verify_spot_checks(upstream, pin)
        reject_source_artifacts(upstream)
        if (upstream / "debian").exists():
            raise SourcePackageError("upstream orig archive contains debian/")

        debian_destination = work_path / "debian-tar"
        debian_destination.mkdir()
        extracted_debian = _extract_debian_tar(debian_path, debian_destination)
        debian_inventory = _compare_packaging_tree(
            extracted_debian,
            packaging_dir,
        )
        control = parse_deb822(
            (extracted_debian / "control").read_text(encoding="utf-8")
        )
        source = control.get("Source", "")
        if source != fixed_metadata.source:
            raise SourcePackageError(
                "extracted debian/control Source does not match fixed metadata"
            )
        build_depends = control.get("Build-Depends", "")
        if build_depends != fixed_metadata.build_depends:
            raise SourcePackageError(
                "extracted Build-Depends do not match the packaging tree"
            )
        version = dpkg_parsechangelog(
            extracted_debian / "changelog",
            "Version",
        )
        if version != fixed_metadata.version:
            raise SourcePackageError(
                "extracted changelog version does not match fixed metadata"
            )

    canonical_hashes = {
        path.name: sha256_file(path)
        for path in (dsc_path, orig_path, debian_path)
    }
    checksums = parse_checksums_file(source_dir / CHECKSUMS_NAME)
    if checksums != canonical_hashes:
        raise SourcePackageError(
            "CHECKSUMS.sha256 does not match canonical source files"
        )

    try:
        report = json.loads(
            (source_dir / SOURCE_REPORT_NAME).read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError) as error:
        raise SourcePackageError(f"cannot read source report: {error}") from error
    if report.get("schema_version") != REPORT_SCHEMA_VERSION:
        raise SourcePackageError("unsupported source report schema")
    report_files = report.get("canonical_files", {})
    if set(report_files) != set(canonical_hashes):
        raise SourcePackageError("source report canonical file inventory mismatch")
    for name, digest in canonical_hashes.items():
        if report_files[name].get("sha256") != digest:
            raise SourcePackageError(
                f"source report checksum mismatch for {name}"
            )
    pin_report = report.get("pin_manifest", {})
    if pin_report.get("sha256") != sha256_file(pin_path):
        raise SourcePackageError("source report pin-manifest checksum mismatch")
    if pin_report.get("commit") != pin.commit:
        raise SourcePackageError("source report commit does not match pin")
    return SourceInspection(
        source=source,
        version=version,
        build_depends=build_depends,
        canonical_hashes=canonical_hashes,
        debian_inventory=debian_inventory,
        source_format=fixed_metadata.source_format,
    )


def validate_clean_extraction(
    source_dir: Path,
    pin: PerfettoPin,
    packaging_dir: Path = DEFAULT_PACKAGING_DIR,
) -> dict[str, str]:
    metadata = read_debian_metadata(packaging_dir)
    dsc_name, _, _ = expected_canonical_names(metadata, pin)
    dsc = source_dir / dsc_name
    with tempfile.TemporaryDirectory(prefix="perfetto-source-extract-") as work:
        source_tree = Path(work) / "source"
        run_checked(["dpkg-source", "-x", str(dsc), str(source_tree)])
        if not source_tree.is_dir():
            raise SourcePackageError(
                "dpkg-source extraction did not produce the requested source directory"
            )
        verify_spot_checks(source_tree, pin)
        reject_source_artifacts(source_tree)
        debian = source_tree / "debian"
        if not debian.is_dir():
            raise SourcePackageError("clean extraction has no debian/ tree")
        if (debian / "patches").exists():
            raise SourcePackageError("clean extraction unexpectedly contains patches")
        inventory = _compare_packaging_tree(debian, packaging_dir)
    return inventory


def validate_staged_set(
    source_dir: Path,
    pin: PerfettoPin,
    packaging_dir: Path = DEFAULT_PACKAGING_DIR,
    pin_path: Path = DEFAULT_PIN_PATH,
) -> SourceInspection:
    inspection = inspect_source_set(
        source_dir,
        pin,
        packaging_dir,
        pin_path,
        allow_unrelated=False,
    )
    validate_clean_extraction(source_dir, pin, packaging_dir)
    return inspection
