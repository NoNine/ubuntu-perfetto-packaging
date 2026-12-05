"""Shared fixtures for binary-package regression tests."""

from __future__ import annotations

import os
from pathlib import Path

import binary_model as BINARY_MODEL
import source_model as SOURCE_MODEL


DEBS = (
    "perfetto_57.2-1_amd64.deb",
    "perfetto-dev_57.2-1_amd64.deb",
)
BUILDINFO = "perfetto_57.2-1_amd64.buildinfo"
CHANGES = "perfetto_57.2-1_amd64.changes"
ARTIFACTS = (*DEBS, BUILDINFO, CHANGES)
OWNED = (
    *ARTIFACTS,
    BINARY_MODEL.BUILD_REPORT_NAME,
    BINARY_MODEL.CHECKSUMS_NAME,
)


def inspection(
    canonical_hashes: dict[str, str] | None = None,
) -> SOURCE_MODEL.SourceInspection:
    return SOURCE_MODEL.SourceInspection(
        source="perfetto",
        version="57.2-1",
        build_depends="debhelper-compat (= 13)",
        canonical_hashes=canonical_hashes or {},
        debian_inventory={},
    )


def pin() -> SOURCE_MODEL.PerfettoPin:
    return SOURCE_MODEL.PerfettoPin(
        schema_version=1,
        project="perfetto",
        tag="v57.2",
        upstream_version="57.2",
        commit="1" * 40,
        release_date="2025-01-01",
        source_url="https://example.invalid/source",
        archive_url="https://example.invalid/archive",
        archive_size=1,
        archive_sha256="2" * 64,
        source_directory="perfetto-57.2",
        spot_checks={},
    )


def make_stage(root: Path, label: str = "new") -> Path:
    stage = root / f"stage-{label}"
    stage.mkdir()
    for index, name in enumerate(OWNED):
        (stage / name).write_text(f"{label}-{index}-{name}\n", encoding="utf-8")
    return stage


def snapshot(root: Path) -> dict[str, tuple[str, bytes]]:
    result: dict[str, tuple[str, bytes]] = {}
    if not root.exists():
        return result
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_dir() and not path.is_symlink():
            result[relative] = ("dir", b"")
        elif path.is_symlink():
            result[relative] = ("symlink", os.readlink(path).encode())
        elif path.is_file():
            result[relative] = ("file", path.read_bytes())
        else:
            result[relative] = ("other", b"")
    return result
