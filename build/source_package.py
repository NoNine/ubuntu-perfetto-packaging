#!/usr/bin/env python3
"""Generate and publish the canonical Perfetto Debian source package."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Callable, Iterable

from artifact_publication import publish_file_set
from artifact_publication import replace_path as _replace_path
from packaging_common import PublicationError, SourcePackageError
from output_layout import DEFAULT_OUTPUT_ROOT, OutputLayout, release_stem
from release_bundle import (
    publish_release_bundle,
    stage_release_bundle,
    validate_release_publication,
)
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
    out_root: Path = DEFAULT_OUTPUT_ROOT,
    *,
    no_clobber: bool = False,
    pin_path: Path = DEFAULT_PIN_PATH,
    packaging_dir: Path = DEFAULT_PACKAGING_DIR,
    command: str | None = None,
    refresh_source_archive: bool = False,
) -> SourceInspection:
    layout = OutputLayout(out_root)
    pin = PerfettoPin.load(pin_path)
    command_text = command or "build/package.py source --out out/"
    with tempfile.TemporaryDirectory(prefix="perfetto-source-generate-") as work:
        work_path = Path(work)
        stage = build_source_stage(
            pin,
            pin_path,
            packaging_dir,
            work_path,
            command=command_text,
            cache_dir=layout.source_archive_cache_dir,
            refresh_source_archive=refresh_source_archive,
        )
        inspection = inspect_source_artifacts(
            stage,
            pin,
            packaging_dir,
            allow_unrelated=False,
        )
        owned_names = _owned_names(stage)
        release_stage = work_path / "release-stage"
        release_names = stage_release_bundle(
            stage,
            release_stage,
            stem=release_stem(inspection.source, inspection.version, "source"),
            owned_names=owned_names,
            source_date_epoch=pin.release_epoch,
        )
        validate_release_publication(
            layout.release_dir,
            release_names,
            no_clobber=no_clobber,
        )
        publish_staged_set(
            stage,
            layout.source_dir,
            no_clobber=no_clobber,
        )
        publish_release_bundle(
            release_stage,
            layout.release_dir,
            release_names,
            no_clobber=no_clobber,
        )
    return inspection
