#!/usr/bin/env python3
"""Generate and validate the canonical Perfetto Debian source package."""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PIN_PATH = Path(__file__).with_name("perfetto-pin.json")
DEFAULT_PACKAGING_DIR = ROOT / "build" / "package" / "debian"

SOURCE_REPORT_NAME = "source-report.json"
CHECKSUMS_NAME = "CHECKSUMS.sha256"
REPORT_SCHEMA_VERSION = 1
FIXED_OWNED_NAMES = {SOURCE_REPORT_NAME, CHECKSUMS_NAME}

PIN_KEYS = {
    "schema_version",
    "project",
    "tag",
    "upstream_version",
    "commit",
    "release_date",
    "source_url",
    "archive_url",
    "archive_size",
    "archive_sha256",
    "source_directory",
    "spot_checks",
}

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
RELATION_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]*")


class SourcePackageError(RuntimeError):
    """A bounded source-package generation or validation failure."""


@dataclass(frozen=True)
class PerfettoPin:
    schema_version: int
    project: str
    tag: str
    upstream_version: str
    commit: str
    release_date: str
    source_url: str
    archive_url: str
    archive_size: int
    archive_sha256: str
    source_directory: str
    spot_checks: dict[str, str]

    @property
    def release_epoch(self) -> int:
        release = dt.datetime.strptime(self.release_date, "%Y-%m-%d")
        return int(release.replace(tzinfo=dt.timezone.utc).timestamp())

    @classmethod
    def load(cls, path: Path = DEFAULT_PIN_PATH) -> "PerfettoPin":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise SourcePackageError(
                f"cannot read pin manifest {path}: {error}"
            ) from error
        except json.JSONDecodeError as error:
            raise SourcePackageError(
                f"pin manifest is not valid JSON: {error}"
            ) from error

        if not isinstance(data, dict):
            raise SourcePackageError("pin manifest must be a JSON object")
        if set(data) != PIN_KEYS:
            missing = sorted(PIN_KEYS - set(data))
            extra = sorted(set(data) - PIN_KEYS)
            raise SourcePackageError(
                f"pin manifest keys mismatch: missing={missing}, extra={extra}"
            )
        if not isinstance(data["spot_checks"], dict):
            raise SourcePackageError("pin manifest spot_checks must be an object")

        pin = cls(**data)
        pin.validate()
        return pin

    def validate(self) -> None:
        if self.schema_version != 1:
            raise SourcePackageError(
                f"unsupported pin schema version: {self.schema_version}"
            )
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", self.project):
            raise SourcePackageError(
                f"invalid upstream project name: {self.project}"
            )
        if not self.tag.startswith("v"):
            raise SourcePackageError(f"invalid upstream tag: {self.tag}")
        if self.tag[1:] != self.upstream_version:
            raise SourcePackageError(
                "upstream tag and upstream version disagree"
            )
        if not COMMIT_RE.fullmatch(self.commit):
            raise SourcePackageError("pin commit must be a 40-digit lowercase SHA")
        if not DATE_RE.fullmatch(self.release_date):
            raise SourcePackageError("pin release_date must use YYYY-MM-DD")
        try:
            self.release_epoch
        except ValueError as error:
            raise SourcePackageError(
                f"invalid pin release_date: {self.release_date}"
            ) from error
        if not self.source_url.startswith("https://"):
            raise SourcePackageError("pin source_url must use HTTPS")
        if not self.archive_url.startswith("https://"):
            raise SourcePackageError("pin archive_url must use HTTPS")
        if (
            not isinstance(self.archive_size, int)
            or isinstance(self.archive_size, bool)
            or self.archive_size <= 0
        ):
            raise SourcePackageError("pin archive_size must be a positive integer")
        if not SHA256_RE.fullmatch(self.archive_sha256):
            raise SourcePackageError(
                "pin archive_sha256 must be a lowercase SHA-256"
            )
        expected_directory = f"{self.project}-{self.upstream_version}"
        if self.source_directory != expected_directory:
            raise SourcePackageError(
                "pin source_directory must be "
                f"{expected_directory}, got {self.source_directory}"
            )
        if not self.spot_checks:
            raise SourcePackageError("pin spot_checks must not be empty")
        for relative, digest in self.spot_checks.items():
            if not isinstance(relative, str):
                raise SourcePackageError("pin spot-check paths must be strings")
            _safe_relative_path(relative, "pin spot-check path")
            if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
                raise SourcePackageError(
                    f"pin spot-check hash is invalid for {relative}"
                )


@dataclass(frozen=True)
class DebianMetadata:
    source: str
    version: str
    build_depends: str

    @property
    def build_depends_names(self) -> tuple[str, ...]:
        return tuple(
            name
            for name in (
                _relation_name(item) for item in split_relations(self.build_depends)
            )
            if name
        )


@dataclass(frozen=True)
class SourceInspection:
    source: str
    version: str
    build_depends: str
    canonical_hashes: dict[str, str]
    debian_inventory: dict[str, str]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_relative_path(value: str, context: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if (
        not value
        or path.is_absolute()
        or any(part in ("", ".", "..") for part in path.parts)
    ):
        raise SourcePackageError(f"unsafe {context}: {value}")
    return path


def parse_deb822(text: str) -> dict[str, str]:
    fields: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        if not line:
            break
        if line[0] in " \t":
            if current is None:
                raise SourcePackageError("deb822 continuation without a field")
            fields[current].append(line.strip())
            continue
        if ":" not in line:
            raise SourcePackageError(f"invalid deb822 field: {line}")
        key, value = line.split(":", 1)
        current = key.strip()
        initial = value.strip()
        fields[current] = [initial] if initial else []
    return {key: "\n".join(value) for key, value in fields.items()}


def split_relations(value: str) -> list[str]:
    return [part.strip() for part in re.split(r",(?![^<]*>)", value) if part.strip()]


def _relation_name(value: str) -> str:
    match = RELATION_NAME_RE.match(value.strip())
    return match.group(0) if match else ""


def _run(
    command: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 300,
) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SourcePackageError(
            f"command failed to start: {' '.join(command)}: {error}"
        ) from error
    if result.returncode != 0:
        detail = result.stdout.strip().splitlines()
        tail = " | ".join(detail[-8:])
        raise SourcePackageError(
            f"command failed ({result.returncode}): {' '.join(command)}"
            + (f": {tail}" if tail else "")
        )
    return result


def _dpkg_parsechangelog(changelog: Path, field: str) -> str:
    result = _run(
        ["dpkg-parsechangelog", "-l", str(changelog), "-S", field],
        timeout=30,
    )
    value = result.stdout.strip()
    if not value:
        raise SourcePackageError(f"empty changelog field: {field}")
    return value


def read_debian_metadata(packaging_dir: Path = DEFAULT_PACKAGING_DIR) -> DebianMetadata:
    control_path = packaging_dir / "control"
    changelog_path = packaging_dir / "changelog"
    try:
        control = parse_deb822(control_path.read_text(encoding="utf-8"))
    except OSError as error:
        raise SourcePackageError(
            f"cannot read Debian control: {control_path}: {error}"
        ) from error
    source = control.get("Source", "").strip()
    build_depends = control.get("Build-Depends", "").strip()
    if not source:
        raise SourcePackageError("Debian control has no Source field")
    if not build_depends:
        raise SourcePackageError("Debian control has no Build-Depends field")
    return DebianMetadata(
        source=source,
        version=_dpkg_parsechangelog(changelog_path, "Version"),
        build_depends=build_depends,
    )


def _filename_version(version: str) -> str:
    return version.split(":", 1)[-1]


def expected_canonical_names(
    metadata: DebianMetadata, pin: PerfettoPin
) -> tuple[str, str, str]:
    version = _filename_version(metadata.version)
    return (
        f"{metadata.source}_{version}.dsc",
        f"{metadata.source}_{pin.upstream_version}.orig.tar.gz",
        f"{metadata.source}_{version}.debian.tar.xz",
    )


def _download_archive(pin: PerfettoPin, destination: Path) -> None:
    request = urllib.request.Request(
        pin.archive_url,
        headers={"User-Agent": "ubuntu-perfetto-packaging"},
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            status = getattr(response, "status", 200)
            if status != 200:
                raise SourcePackageError(
                    f"upstream archive returned HTTP {status}"
                )
            with destination.open("xb") as output:
                shutil.copyfileobj(response, output, length=1024 * 1024)
    except SourcePackageError:
        raise
    except OSError as error:
        raise SourcePackageError(
            f"cannot download pinned upstream archive: {error}"
        ) from error


def _verify_archive_identity(path: Path, pin: PerfettoPin) -> None:
    try:
        size = path.stat().st_size
    except OSError as error:
        raise SourcePackageError(
            f"cannot stat upstream archive: {error}"
        ) from error
    if size != pin.archive_size:
        raise SourcePackageError(
            f"upstream archive size mismatch: expected {pin.archive_size}, got {size}"
        )
    actual_sha256 = sha256_file(path)
    if actual_sha256 != pin.archive_sha256:
        raise SourcePackageError(
            "upstream archive SHA-256 mismatch: "
            f"expected {pin.archive_sha256}, got {actual_sha256}"
        )


def _normalized_member_name(name: str) -> str:
    normalized = posixpath.normpath(name)
    pure = PurePosixPath(normalized)
    if (
        normalized in ("", ".")
        or pure.is_absolute()
        or any(part in ("", ".", "..") for part in pure.parts)
    ):
        raise SourcePackageError(f"unsafe archive member path: {name}")
    return normalized


def _validate_link_target(member_name: str, target: str, root: str) -> None:
    target_path = PurePosixPath(target)
    if not target or target_path.is_absolute():
        raise SourcePackageError(
            f"unsafe link target in archive member {member_name}: {target}"
        )
    if member_name == root:
        combined = posixpath.normpath(target)
    else:
        combined = posixpath.normpath(
            posixpath.join(posixpath.dirname(member_name), target)
        )
    if combined != root and not combined.startswith(root + "/"):
        raise SourcePackageError(
            f"link escapes source root in archive member {member_name}: {target}"
        )


def _validated_tar_members(
    archive: Path,
    *,
    expected_root: str,
) -> tuple[tarfile.TarFile, list[tarfile.TarInfo]]:
    try:
        tar = tarfile.open(archive, mode="r:*")
    except (OSError, tarfile.TarError) as error:
        raise SourcePackageError(f"cannot open archive {archive}: {error}") from error

    try:
        members = tar.getmembers()
        if not members:
            raise SourcePackageError(f"archive is empty: {archive}")
        seen: set[str] = set()
        validated: list[tarfile.TarInfo] = []
        for member in members:
            name = _normalized_member_name(member.name)
            if name in seen:
                raise SourcePackageError(f"duplicate archive member: {name}")
            seen.add(name)
            if not (name == expected_root or name.startswith(expected_root + "/")):
                raise SourcePackageError(
                    f"archive member outside expected root {expected_root}: {name}"
                )
            if not (
                member.isdir()
                or member.isreg()
                or member.issym()
                or member.islnk()
            ):
                raise SourcePackageError(
                    f"unsupported archive member type: {name}"
                )
            if member.issym():
                _validate_link_target(name, member.linkname, expected_root)
            if member.islnk():
                link = _normalized_member_name(member.linkname)
                if not (
                    link == expected_root or link.startswith(expected_root + "/")
                ):
                    raise SourcePackageError(
                        f"hardlink outside source root: {name} -> {member.linkname}"
                    )
            relative = name[len(expected_root) :].lstrip("/")
            if relative == "debian" or relative.startswith("debian/"):
                raise SourcePackageError(
                    f"upstream archive unexpectedly contains {relative}"
                )
            if relative == ".git" or relative.startswith(".git/"):
                raise SourcePackageError(
                    f"upstream archive unexpectedly contains {relative}"
                )
            validated.append(member)
        return tar, validated
    except Exception:
        tar.close()
        raise


def _extract_tar(archive: Path, destination: Path, root: str) -> Path:
    tar, members = _validated_tar_members(archive, expected_root=root)
    try:
        tar.extractall(path=destination, members=members)
    except (OSError, tarfile.TarError) as error:
        raise SourcePackageError(f"cannot extract archive {archive}: {error}") from error
    finally:
        tar.close()
    extracted = destination / root
    if not extracted.is_dir():
        raise SourcePackageError(f"archive did not produce expected root: {root}")
    return extracted


def _verify_spot_checks(source_tree: Path, pin: PerfettoPin) -> None:
    for relative, expected in pin.spot_checks.items():
        path = source_tree / relative
        if not path.is_file():
            raise SourcePackageError(f"pinned source file is missing: {relative}")
        actual = sha256_file(path)
        if actual != expected:
            raise SourcePackageError(
                f"pinned source hash mismatch for {relative}: "
                f"expected {expected}, got {actual}"
            )


def _reject_source_artifacts(source_tree: Path) -> None:
    prohibited_suffixes = {
        ".a",
        ".buildinfo",
        ".changes",
        ".deb",
        ".dsc",
        ".o",
        ".pyc",
        ".so",
    }
    for entry in source_tree.iterdir():
        if entry.name in {".git", "out"}:
            raise SourcePackageError(
                f"upstream source contains prohibited top-level entry: {entry.name}"
            )
    for entry in source_tree.rglob("*"):
        relative = entry.relative_to(source_tree)
        if "__pycache__" in relative.parts:
            raise SourcePackageError(
                f"upstream source contains cache directory: {relative}"
            )
        if entry.is_file() and entry.suffix in prohibited_suffixes:
            raise SourcePackageError(
                f"upstream source contains build artifact: {relative}"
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


def _copy_packaging_tree(source: Path, destination: Path) -> None:
    if not source.is_dir():
        raise SourcePackageError(f"Debian packaging tree not found: {source}")
    destination.mkdir(parents=True)
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        target = destination / relative
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            target.mkdir(exist_ok=True)
            continue
        if not stat.S_ISREG(mode):
            raise SourcePackageError(
                f"Debian packaging tree contains a special file: {relative}"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def _make_orig(source_parent: Path, source_directory: str, pin: PerfettoPin) -> Path:
    name = f"{pin.project}_{pin.upstream_version}.orig.tar.gz"
    tar_path = source_parent / f".{name}.tar"
    output_path = source_parent / name
    command = [
        "tar",
        "--sort=name",
        f"--mtime=@{pin.release_epoch}",
        "--owner=0",
        "--group=0",
        "--numeric-owner",
        "--format=gnu",
        "-cf",
        str(tar_path),
        "-C",
        str(source_parent),
        source_directory,
    ]
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    _run(command, env=env)
    try:
        with tar_path.open("rb") as source, output_path.open("xb") as raw_output:
            with gzip.GzipFile(
                filename="",
                mode="wb",
                compresslevel=9,
                fileobj=raw_output,
                mtime=0,
            ) as compressed:
                shutil.copyfileobj(source, compressed, length=1024 * 1024)
    finally:
        tar_path.unlink(missing_ok=True)
    return output_path


def _run_dpkg_source(
    build_root: Path,
    source_directory: str,
    pin: PerfettoPin,
) -> tuple[Path, Path, Path]:
    env = dict(os.environ)
    env["SOURCE_DATE_EPOCH"] = str(pin.release_epoch)
    _run(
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


def _parse_checksums_file(path: Path) -> dict[str, str]:
    checksums: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise SourcePackageError(f"cannot read checksums file: {error}") from error
    for line in lines:
        match = re.fullmatch(r"([0-9a-f]{64})  ([^/\\]+)", line)
        if not match:
            raise SourcePackageError(f"invalid checksum line: {line}")
        digest, name = match.groups()
        if name in checksums:
            raise SourcePackageError(f"duplicate checksum entry: {name}")
        checksums[name] = digest
    return checksums


def _write_checksums(path: Path, hashes: dict[str, str]) -> None:
    lines = [f"{digest}  {name}" for name, digest in sorted(hashes.items())]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _os_release() -> str:
    try:
        values = {}
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                values[key] = value.strip().strip('"')
        return values.get("PRETTY_NAME", "unknown")
    except OSError:
        return "unknown"


def _build_environment() -> dict[str, object]:
    dpkg_source = _run(["dpkg-source", "--version"], timeout=30).stdout.splitlines()
    uname = os.uname()
    return {
        "os": _os_release(),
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
            "format": "3.0 (quilt)",
            "build_depends": metadata.build_depends,
        },
        "canonical_files": canonical_data,
        "environment": _build_environment(),
    }


def build_source_stage(
    pin: PerfettoPin,
    pin_path: Path,
    packaging_dir: Path,
    work_root: Path,
    *,
    command: str,
    archive_path: Path | None = None,
) -> Path:
    metadata = read_debian_metadata(packaging_dir)
    expected_dsc, expected_orig, expected_debian = expected_canonical_names(
        metadata, pin
    )
    download = work_root / "upstream.tar.gz"
    if archive_path is None:
        _download_archive(pin, download)
    else:
        shutil.copy2(archive_path, download)
    _verify_archive_identity(download, pin)

    extracted_parent = work_root / "extracted"
    extracted_parent.mkdir()
    archive_root = f"{pin.project}-{pin.commit}"
    extracted = _extract_tar(download, extracted_parent, archive_root)
    _verify_spot_checks(extracted, pin)
    _reject_source_artifacts(extracted)

    build_root = work_root / "build"
    build_root.mkdir()
    source_tree = build_root / pin.source_directory
    shutil.move(str(extracted), source_tree)
    _make_orig(build_root, pin.source_directory, pin)
    _copy_packaging_tree(packaging_dir, source_tree / "debian")
    generated_dsc, generated_orig, generated_debian = _run_dpkg_source(
        build_root,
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
        archive_size=download.stat().st_size,
        archive_sha256=sha256_file(download),
        command=command,
    )
    (stage / SOURCE_REPORT_NAME).write_text(
        json.dumps(report, indent=2) + "\n",
        encoding="utf-8",
    )
    _write_checksums(
        stage / CHECKSUMS_NAME,
        {name: sha256_file(path) for name, path in canonical.items()},
    )
    return stage


def _extract_debian_tar(debian_tar: Path, destination: Path) -> Path:
    tar, members = _validated_tar_members(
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
) -> tuple[dict[str, str], dict[str, str]]:
    try:
        fields = parse_deb822(dsc_path.read_text(encoding="utf-8"))
    except OSError as error:
        raise SourcePackageError(f"cannot read .dsc: {error}") from error
    if fields.get("Format") != "3.0 (quilt)":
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
        or {path.name for path in stage_entries} != set(expected_names) | FIXED_OWNED_NAMES
    ):
        raise SourcePackageError(
            "staged source output must contain exactly the five owned files"
        )

    dsc_fields, _ = _validate_dsc(
        dsc_path,
        (expected_dsc, expected_orig, expected_debian),
    )
    if dsc_fields.get("Source") != fixed_metadata.source:
        raise SourcePackageError(".dsc Source does not match debian/control")
    if dsc_fields.get("Version") != fixed_metadata.version:
        raise SourcePackageError(".dsc Version does not match debian/changelog")

    with tempfile.TemporaryDirectory(prefix="perfetto-source-inspect-") as work:
        work_path = Path(work)
        upstream = _extract_tar(orig_path, work_path, pin.source_directory)
        _verify_spot_checks(upstream, pin)
        _reject_source_artifacts(upstream)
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
        version = _dpkg_parsechangelog(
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
    checksums = _parse_checksums_file(source_dir / CHECKSUMS_NAME)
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
        _run(["dpkg-source", "-x", str(dsc), str(source_tree)])
        if not source_tree.is_dir():
            raise SourcePackageError(
                "dpkg-source extraction did not produce the requested source directory"
            )
        _verify_spot_checks(source_tree, pin)
        _reject_source_artifacts(source_tree)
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


def _owned_names(stage: Path) -> list[str]:
    names = {path.name for path in stage.iterdir()}
    if len(names) != 5:
        raise SourcePackageError("staged source set must contain five files")
    tarballs = sorted(
        name for name in names if name.endswith((".orig.tar.gz", ".debian.tar.xz"))
    )
    dsc = [name for name in names if name.endswith(".dsc")]
    if len(tarballs) != 2 or len(dsc) != 1:
        raise SourcePackageError("staged source set has the wrong owned inventory")
    if names != set(tarballs) | set(dsc) | FIXED_OWNED_NAMES:
        raise SourcePackageError("staged source set has an unexpected file")
    return [*tarballs, dsc[0], SOURCE_REPORT_NAME, CHECKSUMS_NAME]


def _published_order(names: Iterable[str]) -> list[str]:
    return list(names)


def _replace_path(source: Path, destination: Path) -> None:
    os.replace(source, destination)


def publish_staged_set(
    stage: Path,
    out_dir: Path,
    *,
    no_clobber: bool = False,
    replace_path: Callable[[Path, Path], None] = _replace_path,
) -> list[str]:
    owned_names = _owned_names(stage)
    publication_order = _published_order(owned_names)
    out_exists = os.path.lexists(out_dir)
    if out_exists:
        out_mode = out_dir.lstat().st_mode
        if not stat.S_ISDIR(out_mode):
            raise SourcePackageError(
                f"output path exists but is not a directory: {out_dir}"
            )

    existing: list[str] = []
    for name in owned_names:
        destination = out_dir / name
        if not os.path.lexists(destination):
            continue
        mode = destination.lstat().st_mode
        if not stat.S_ISREG(mode):
            raise SourcePackageError(
                f"owned output path is not a regular file: {destination}"
            )
        if no_clobber:
            existing.append(name)
    if existing:
        raise SourcePackageError(
            f"refusing to clobber existing owned output: {sorted(existing)}"
        )

    created_output = False
    if not out_exists:
        out_dir.mkdir(parents=True)
        created_output = True

    try:
        with tempfile.TemporaryDirectory(
            prefix=".perfetto-source-publish-",
            dir=out_dir,
        ) as transaction_name:
            transaction = Path(transaction_name)
            incoming = transaction / "incoming"
            backup = transaction / "backup"
            incoming.mkdir()
            backup.mkdir()
            for name in owned_names:
                shutil.copy2(stage / name, incoming / name)

            existing_names = [
                name
                for name in owned_names
                if os.path.lexists(out_dir / name)
            ]
            moved_to_backup: list[str] = []
            published: list[str] = []
            try:
                if any(name.endswith(".dsc") for name in existing_names):
                    dsc_name = next(
                        name for name in existing_names if name.endswith(".dsc")
                    )
                    replace_path(out_dir / dsc_name, backup / dsc_name)
                    moved_to_backup.append(dsc_name)
                for name in existing_names:
                    if name in moved_to_backup:
                        continue
                    replace_path(out_dir / name, backup / name)
                    moved_to_backup.append(name)
                for name in publication_order:
                    replace_path(incoming / name, out_dir / name)
                    published.append(name)
            except Exception as error:
                rollback_errors: list[str] = []
                for name in reversed(published):
                    try:
                        (out_dir / name).unlink(missing_ok=True)
                    except OSError as rollback_error:
                        rollback_errors.append(str(rollback_error))
                for name in sorted(
                    moved_to_backup,
                    key=lambda item: item.endswith(".dsc"),
                ):
                    try:
                        replace_path(backup / name, out_dir / name)
                    except OSError as rollback_error:
                        rollback_errors.append(str(rollback_error))
                detail = (
                    f"; rollback errors: {' | '.join(rollback_errors)}"
                    if rollback_errors
                    else "; prior owned set restored"
                )
                raise SourcePackageError(
                    f"source publication failed: {error}{detail}"
                ) from error
    except Exception:
        if created_output:
            shutil.rmtree(out_dir, ignore_errors=True)
        raise

    return publication_order


def generate_source(
    out_dir: Path,
    *,
    no_clobber: bool = False,
    pin_path: Path = DEFAULT_PIN_PATH,
    packaging_dir: Path = DEFAULT_PACKAGING_DIR,
    command: str | None = None,
    archive_path: Path | None = None,
) -> SourceInspection:
    pin = PerfettoPin.load(pin_path)
    command_text = command or "build/package.py source"
    with tempfile.TemporaryDirectory(prefix="perfetto-source-generate-") as work:
        work_path = Path(work)
        stage = build_source_stage(
            pin,
            pin_path,
            packaging_dir,
            work_path,
            command=command_text,
            archive_path=archive_path,
        )
        inspection = validate_staged_set(stage, pin, packaging_dir, pin_path)
        publish_staged_set(
            stage,
            out_dir,
            no_clobber=no_clobber,
        )
    return inspection
