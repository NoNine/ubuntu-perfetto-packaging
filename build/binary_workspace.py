"""Persistent source extraction and cache handling for binary builds."""

from __future__ import annotations

import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

from binary_model import SOURCE_MARKER_NAME
from packaging_common import (
    BinaryPackageError,
    PackagingError,
    parse_deb822,
    run_checked,
)
from source_model import PerfettoPin, SourceInspection


@dataclass(frozen=True)
class PreparedWorkspace:
    source_tree: Path
    build_mode: str


def source_marker_text(inspection: SourceInspection) -> str:
    return "".join(
        f"{digest}  {name}\n"
        for name, digest in sorted(inspection.canonical_hashes.items())
    )


def source_marker_matches(
    build_dir: Path,
    inspection: SourceInspection,
) -> bool:
    marker = build_dir / SOURCE_MARKER_NAME
    if not marker.is_file() or marker.is_symlink():
        return False
    try:
        return marker.read_text(encoding="utf-8") == source_marker_text(inspection)
    except OSError:
        return False


def extract_source(
    source_dir: Path,
    work_root: Path,
    pin: PerfettoPin,
    inspection: SourceInspection,
) -> Path:
    dsc_name = next(
        name for name in inspection.canonical_hashes if name.endswith(".dsc")
    )
    source_tree = work_root / f"{inspection.source}-{pin.upstream_version}"
    run_checked(
        ["dpkg-source", "-x", str(source_dir / dsc_name), str(source_tree)],
        cwd=work_root,
        timeout=600,
    )
    return source_tree


def validate_source_tree(
    source_tree: Path,
    inspection: SourceInspection,
) -> None:
    if source_tree.is_symlink() or not (source_tree / "debian").is_dir():
        raise BinaryPackageError(
            "canonical source extraction did not produce a debian/ tree"
        )

    control = parse_deb822(
        (source_tree / "debian" / "control").read_text(encoding="utf-8")
    )
    if control.get("Source") != inspection.source:
        raise BinaryPackageError(
            "extracted debian/control Source does not match source package"
        )
    if control.get("Build-Depends") != inspection.build_depends:
        raise BinaryPackageError(
            "extracted Build-Depends do not match source package metadata"
        )
    version = run_checked(
        [
            "dpkg-parsechangelog",
            "-l",
            str(source_tree / "debian" / "changelog"),
            "-S",
            "Version",
        ],
        timeout=30,
    ).stdout.strip()
    if version != inspection.version:
        raise BinaryPackageError(
            "extracted Debian version does not match source package"
        )


def write_source_marker(
    build_dir: Path,
    inspection: SourceInspection,
) -> None:
    marker = build_dir / SOURCE_MARKER_NAME
    temporary = build_dir / f".{SOURCE_MARKER_NAME}.tmp"
    temporary.write_text(source_marker_text(inspection), encoding="utf-8")
    os.replace(temporary, marker)


def reset_build_dir(build_dir: Path) -> None:
    if os.path.lexists(build_dir):
        if not stat.S_ISDIR(build_dir.lstat().st_mode):
            raise BinaryPackageError(
                f"build path exists but is not a directory: {build_dir}"
            )
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True)


def prepare_build_workspace(
    build_dir: Path,
    source_dir: Path,
    pin: PerfettoPin,
    inspection: SourceInspection,
    *,
    clean: bool,
) -> PreparedWorkspace:
    build_dir = build_dir.absolute()
    if os.path.lexists(build_dir) and not stat.S_ISDIR(
        build_dir.lstat().st_mode
    ):
        raise BinaryPackageError(
            f"build path exists but is not a directory: {build_dir}"
        )

    source_tree = build_dir / f"{inspection.source}-{pin.upstream_version}"
    if (
        not clean
        and build_dir.is_dir()
        and source_marker_matches(build_dir, inspection)
    ):
        try:
            validate_source_tree(source_tree, inspection)
        except (PackagingError, OSError):
            pass
        else:
            return PreparedWorkspace(source_tree, "incremental")

    reset_build_dir(build_dir)
    source_tree = extract_source(source_dir, build_dir, pin, inspection)
    validate_source_tree(source_tree, inspection)
    write_source_marker(build_dir, inspection)
    return PreparedWorkspace(source_tree, "clean")
