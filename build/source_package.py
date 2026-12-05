#!/usr/bin/env python3
"""Generate and publish the canonical Perfetto Debian source package."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Callable, Iterable

from artifact_publication import publish_file_set
from artifact_publication import replace_path as _replace_path
from packaging_common import PublicationError, SourcePackageError
from source_build import (
    CHECKSUMS_NAME,
    FIXED_OWNED_NAMES,
    SOURCE_REPORT_NAME,
    build_source_stage,
)
from source_model import (
    DEFAULT_PACKAGING_DIR,
    DEFAULT_PIN_PATH,
    PerfettoPin,
    SourceInspection,
)
from source_artifacts import inspect_source_artifacts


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


def _source_withdrawal_order(names: Iterable[str]) -> list[str]:
    values = list(names)
    dsc = next(name for name in values if name.endswith(".dsc"))
    return [dsc, *(name for name in values if name != dsc)]


def publish_staged_set(
    stage: Path,
    out_dir: Path,
    *,
    no_clobber: bool = False,
    replace_path: Callable[[Path, Path], None] = _replace_path,
) -> list[str]:
    owned_names = _owned_names(stage)
    try:
        return publish_file_set(
            stage,
            out_dir,
            owned_names=owned_names,
            publication_order=owned_names,
            withdrawal_order=_source_withdrawal_order(owned_names),
            no_clobber=no_clobber,
            context="source",
            replace=replace_path,
        )
    except PublicationError as error:
        raise SourcePackageError(str(error)) from error


def generate_source(
    out_dir: Path,
    *,
    no_clobber: bool = False,
    pin_path: Path = DEFAULT_PIN_PATH,
    packaging_dir: Path = DEFAULT_PACKAGING_DIR,
    command: str | None = None,
    archive_path: Path | None = None,
    refresh_source_archive: bool = False,
) -> SourceInspection:
    if archive_path is not None and refresh_source_archive:
        raise SourcePackageError(
            "an explicit source archive cannot be combined with refresh"
        )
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
            refresh_source_archive=refresh_source_archive,
        )
        inspection = inspect_source_artifacts(
            stage,
            pin,
            packaging_dir,
            allow_unrelated=False,
        )
        publish_staged_set(
            stage,
            out_dir,
            no_clobber=no_clobber,
        )
    return inspection
