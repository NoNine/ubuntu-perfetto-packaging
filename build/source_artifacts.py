"""Inspect expected canonical source artifacts without unpacking them."""

from __future__ import annotations

from pathlib import Path

from packaging_common import SourcePackageError, sha256_file
from source_build import CHECKSUMS_NAME, SOURCE_REPORT_NAME
from source_model import (
    DEFAULT_PACKAGING_DIR,
    PerfettoPin,
    SourceInspection,
    expected_canonical_names,
    read_debian_metadata,
)


def inspect_source_artifacts(
    source_dir: Path,
    pin: PerfettoPin,
    packaging_dir: Path = DEFAULT_PACKAGING_DIR,
    *,
    allow_unrelated: bool = True,
) -> SourceInspection:
    if not source_dir.is_dir():
        raise SourcePackageError(f"source directory not found: {source_dir}")

    metadata = read_debian_metadata(packaging_dir)
    canonical_names = expected_canonical_names(metadata, pin)
    owned_names = {
        *canonical_names,
        SOURCE_REPORT_NAME,
        CHECKSUMS_NAME,
    }
    actual_names = {path.name for path in source_dir.iterdir()}
    if not allow_unrelated and actual_names != owned_names:
        raise SourcePackageError(
            "staged source output inventory mismatch: "
            f"missing={sorted(owned_names - actual_names)}, "
            f"extra={sorted(actual_names - owned_names)}"
        )

    for name in sorted(owned_names):
        path = source_dir / name
        try:
            regular_nonempty = (
                not path.is_symlink()
                and path.is_file()
                and path.stat().st_size > 0
            )
        except OSError as error:
            raise SourcePackageError(
                f"cannot inspect source artifact {name}: {error}"
            ) from error
        if not regular_nonempty:
            raise SourcePackageError(
                f"missing, empty, or non-regular source artifact: {name}"
            )

    return SourceInspection(
        source=metadata.source,
        version=metadata.version,
        build_depends=metadata.build_depends,
        canonical_hashes={
            name: sha256_file(source_dir / name)
            for name in canonical_names
        },
        debian_inventory={},
        source_format=metadata.source_format,
    )
