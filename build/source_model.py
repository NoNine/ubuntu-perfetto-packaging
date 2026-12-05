"""Models and Debian metadata derived from source-package inputs."""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from packaging_common import (
    PackagingError,
    SourcePackageError,
    parse_deb822,
    relation_name,
    run_checked,
    split_relations,
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PIN_PATH = Path(__file__).with_name("perfetto-pin.json")
DEFAULT_PACKAGING_DIR = ROOT / "build" / "package" / "debian"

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


def safe_relative_path(value: str, context: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if (
        not value
        or path.is_absolute()
        or any(part in ("", ".", "..") for part in path.parts)
    ):
        raise SourcePackageError(f"unsafe {context}: {value}")
    return path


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
            safe_relative_path(relative, "pin spot-check path")
            if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
                raise SourcePackageError(
                    f"pin spot-check hash is invalid for {relative}"
                )


@dataclass(frozen=True)
class DebianMetadata:
    source: str
    version: str
    build_depends: str
    source_format: str = "3.0 (quilt)"

    @property
    def build_depends_names(self) -> tuple[str, ...]:
        return tuple(
            name
            for name in (
                relation_name(item) for item in split_relations(self.build_depends)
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
    source_format: str = "3.0 (quilt)"


def dpkg_parsechangelog(changelog: Path, field: str) -> str:
    result = run_checked(
        ["dpkg-parsechangelog", "-l", str(changelog), "-S", field],
        timeout=30,
    )
    value = result.stdout.strip()
    if not value:
        raise SourcePackageError(f"empty changelog field: {field}")
    return value


def read_debian_metadata(
    packaging_dir: Path = DEFAULT_PACKAGING_DIR,
) -> DebianMetadata:
    control_path = packaging_dir / "control"
    changelog_path = packaging_dir / "changelog"
    format_path = packaging_dir / "source" / "format"
    try:
        control = parse_deb822(control_path.read_text(encoding="utf-8"))
        source_format = format_path.read_text(encoding="utf-8").strip()
    except OSError as error:
        raise SourcePackageError(f"cannot read Debian metadata: {error}") from error
    except PackagingError as error:
        raise SourcePackageError(str(error)) from error
    source = control.get("Source", "").strip()
    build_depends = control.get("Build-Depends", "").strip()
    if not source:
        raise SourcePackageError("Debian control has no Source field")
    if not build_depends:
        raise SourcePackageError("Debian control has no Build-Depends field")
    if not source_format:
        raise SourcePackageError("Debian source format is empty")
    return DebianMetadata(
        source=source,
        version=dpkg_parsechangelog(changelog_path, "Version"),
        build_depends=build_depends,
        source_format=source_format,
    )


def filename_version(version: str) -> str:
    return version.split(":", 1)[-1]


def expected_canonical_names(
    metadata: DebianMetadata, pin: PerfettoPin
) -> tuple[str, str, str]:
    version = filename_version(metadata.version)
    return (
        f"{metadata.source}_{version}.dsc",
        f"{metadata.source}_{pin.upstream_version}.orig.tar.gz",
        f"{metadata.source}_{version}.debian.tar.xz",
    )
