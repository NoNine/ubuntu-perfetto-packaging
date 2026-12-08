"""Binary target policy and artifact naming."""

from __future__ import annotations

from dataclasses import dataclass

from packaging_common import BinaryPackageError
from source_model import SourceInspection


BUILD_REPORT_NAME = "build-report.json"
CHECKSUMS_NAME = "CHECKSUMS.sha256"
SOURCE_MARKER_NAME = "source.sha256"
REPORT_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class BinaryTarget:
    name: str
    debian_architecture: str
    uname_architectures: tuple[str, ...]
    implemented: bool


TARGETS = {
    "amd64": BinaryTarget(
        name="linux-amd64",
        debian_architecture="amd64",
        uname_architectures=("x86_64", "amd64"),
        implemented=True,
    ),
    "arm64": BinaryTarget(
        name="linux-arm64",
        debian_architecture="arm64",
        uname_architectures=("aarch64", "arm64"),
        implemented=True,
    ),
}
TARGET_ARCHITECTURES = {
    target.name: target.debian_architecture for target in TARGETS.values()
}
@dataclass(frozen=True)
class BinaryBuildInspection:
    target: str
    source: str
    version: str
    artifacts: dict[str, str]


def target_for_architecture(architecture: str) -> BinaryTarget:
    try:
        return TARGETS[architecture]
    except KeyError as error:
        raise BinaryPackageError(
            f"unsupported Debian build architecture: {architecture}"
        ) from error


def expected_artifact_names(
    inspection: SourceInspection,
    architecture: str = "amd64",
) -> tuple[str, str, str, str]:
    version = inspection.version.split(":", 1)[-1]
    base = f"{inspection.source}_{version}_{architecture}"
    return (
        f"{inspection.source}_{version}_{architecture}.deb",
        f"{inspection.source}-dev_{version}_{architecture}.deb",
        f"{base}.buildinfo",
        f"{base}.changes",
    )


def expected_owned_names(
    inspection: SourceInspection,
    architecture: str = "amd64",
) -> tuple[str, ...]:
    return (
        *expected_artifact_names(inspection, architecture),
        BUILD_REPORT_NAME,
        CHECKSUMS_NAME,
    )
