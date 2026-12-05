"""Binary target policy and artifact naming."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from packaging_common import BinaryPackageError
from source_model import SourceInspection


ROOT = Path(__file__).resolve().parents[1]
BUILD_REPORT_NAME = "build-report.json"
CHECKSUMS_NAME = "CHECKSUMS.sha256"
SOURCE_MARKER_NAME = "source.sha256"
REPORT_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class BinaryTarget:
    name: str
    debian_architecture: str
    host_debian_architecture: str
    host_uname_architectures: tuple[str, ...]
    cross_compile: bool
    implemented: bool


TARGETS = {
    "linux-amd64": BinaryTarget(
        name="linux-amd64",
        debian_architecture="amd64",
        host_debian_architecture="amd64",
        host_uname_architectures=("x86_64", "amd64"),
        cross_compile=False,
        implemented=True,
    ),
    "linux-arm64": BinaryTarget(
        name="linux-arm64",
        debian_architecture="arm64",
        host_debian_architecture="amd64",
        host_uname_architectures=("x86_64", "amd64"),
        cross_compile=True,
        implemented=False,
    ),
}
TARGET_ARCHITECTURES = {
    name: target.debian_architecture for name, target in TARGETS.items()
}
DEFAULT_OUTPUT_DIRS = {
    name: ROOT / "out" / name / "debian" / "dist" for name in TARGETS
}
DEFAULT_OUTPUT_DIR = DEFAULT_OUTPUT_DIRS["linux-amd64"]


@dataclass(frozen=True)
class BinaryBuildInspection:
    target: str
    source: str
    version: str
    artifacts: dict[str, str]


def target_for(name: str) -> BinaryTarget:
    try:
        return TARGETS[name]
    except KeyError as error:
        raise BinaryPackageError(f"unsupported binary target: {name}") from error


def target_architecture(target: str) -> str:
    return target_for(target).debian_architecture


def binary_build_dir(target: str, out_dir: Path | None = None) -> Path:
    target_for(target)
    output = out_dir if out_dir is not None else DEFAULT_OUTPUT_DIRS[target]
    return output.resolve().parent / "build"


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
