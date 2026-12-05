"""Create the canonical Debian source-package artifact set."""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sys
from pathlib import Path

from packaging_common import (
    SourcePackageError,
    os_release,
    run_checked,
    sha256_file,
    write_checksums,
)
from source_input import prepare_source_tree
from source_model import (
    DebianMetadata,
    PerfettoPin,
    expected_canonical_names,
    read_debian_metadata,
)


SOURCE_REPORT_NAME = "source-report.json"
CHECKSUMS_NAME = "CHECKSUMS.sha256"
REPORT_SCHEMA_VERSION = 1
FIXED_OWNED_NAMES = {SOURCE_REPORT_NAME, CHECKSUMS_NAME}


def _build_environment() -> dict[str, object]:
    dpkg_source = run_checked(
        ["dpkg-source", "--version"],
        timeout=30,
    ).stdout.splitlines()
    uname = os.uname()
    return {
        "os": os_release(),
        "architecture": uname.machine,
        "kernel": uname.release,
        "python": sys.version.split()[0],
        "dpkg_source": dpkg_source[0] if dpkg_source else "unknown",
    }


def _build_source_report(
    *,
    pin: PerfettoPin,
    pin_path: Path,
    metadata: DebianMetadata,
    canonical: dict[str, Path],
    archive_size: int,
    archive_sha256: str,
    command: str,
) -> dict[str, object]:
    canonical_data = {
        name: {
            "sha256": sha256_file(path),
            "size": path.stat().st_size,
        }
        for name, path in sorted(canonical.items())
    }
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "generated_at_utc": dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        "command": command,
        "pin_manifest": {
            "path": str(pin_path),
            "sha256": sha256_file(pin_path),
            "project": pin.project,
            "tag": pin.tag,
            "upstream_version": pin.upstream_version,
            "commit": pin.commit,
            "source_url": pin.source_url,
            "archive_url": pin.archive_url,
            "archive_size": archive_size,
            "archive_sha256": archive_sha256,
        },
        "debian": {
            "source": metadata.source,
            "version": metadata.version,
            "format": metadata.source_format,
            "build_depends": metadata.build_depends,
        },
        "canonical_files": canonical_data,
        "environment": _build_environment(),
    }


def _run_dpkg_source(
    build_root: Path,
    source_directory: str,
    pin: PerfettoPin,
) -> tuple[Path, Path, Path]:
    env = dict(os.environ)
    env["SOURCE_DATE_EPOCH"] = str(pin.release_epoch)
    run_checked(
        ["dpkg-source", "-b", source_directory],
        cwd=build_root,
        env=env,
    )
    dsc_files = sorted(build_root.glob("*.dsc"))
    debian_files = sorted(build_root.glob("*.debian.tar.xz"))
    if len(dsc_files) != 1:
        raise SourcePackageError(
            f"expected one .dsc, found {[path.name for path in dsc_files]}"
        )
    if len(debian_files) != 1:
        raise SourcePackageError(
            "expected one .debian.tar.xz, found "
            f"{[path.name for path in debian_files]}"
        )
    orig = build_root / f"{pin.project}_{pin.upstream_version}.orig.tar.gz"
    if not orig.is_file():
        raise SourcePackageError(f"expected orig archive missing: {orig.name}")
    return dsc_files[0], orig, debian_files[0]


def build_source_stage(
    pin: PerfettoPin,
    pin_path: Path,
    packaging_dir: Path,
    work_root: Path,
    *,
    command: str,
    archive_path: Path | None = None,
    refresh_source_archive: bool = False,
) -> Path:
    metadata = read_debian_metadata(packaging_dir)
    expected_dsc, expected_orig, expected_debian = expected_canonical_names(
        metadata, pin
    )
    prepared = prepare_source_tree(
        pin,
        packaging_dir,
        work_root,
        archive_path=archive_path,
        refresh_source_archive=refresh_source_archive,
    )
    generated_dsc, generated_orig, generated_debian = _run_dpkg_source(
        prepared.build_root,
        pin.source_directory,
        pin,
    )

    actual_names = (
        generated_dsc.name,
        generated_orig.name,
        generated_debian.name,
    )
    expected_names = (expected_dsc, expected_orig, expected_debian)
    if actual_names != expected_names:
        raise SourcePackageError(
            f"generated source names mismatch: expected {expected_names}, "
            f"got {actual_names}"
        )

    stage = work_root / "stage"
    stage.mkdir()
    canonical: dict[str, Path] = {}
    for source in (generated_dsc, generated_orig, generated_debian):
        destination = stage / source.name
        shutil.copy2(source, destination)
        canonical[source.name] = destination

    report = _build_source_report(
        pin=pin,
        pin_path=pin_path,
        metadata=metadata,
        canonical=canonical,
        archive_size=prepared.archive_size,
        archive_sha256=prepared.archive_sha256,
        command=command,
    )
    (stage / SOURCE_REPORT_NAME).write_text(
        json.dumps(report, indent=2) + "\n",
        encoding="utf-8",
    )
    write_checksums(
        stage / CHECKSUMS_NAME,
        {name: sha256_file(path) for name, path in canonical.items()},
    )
    return stage
