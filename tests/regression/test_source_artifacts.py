#!/usr/bin/env python3
"""Regression checks for production source-artifact preflight."""

import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build"))

import packaging_common as COMMON
import source_artifacts as ARTIFACTS
import source_build as SOURCE_BUILD
import source_model as MODEL


def make_source_set(
    root: Path,
) -> tuple[Path, MODEL.PerfettoPin, MODEL.DebianMetadata]:
    source_dir = root / "source"
    source_dir.mkdir()
    pin = MODEL.PerfettoPin.load()
    metadata = MODEL.read_debian_metadata()
    names = MODEL.expected_canonical_names(metadata, pin)
    for index, name in enumerate(
        (*names, SOURCE_BUILD.SOURCE_REPORT_NAME, SOURCE_BUILD.CHECKSUMS_NAME)
    ):
        (source_dir / name).write_text(f"artifact-{index}\n", encoding="utf-8")
    return source_dir, pin, metadata


class SourceArtifactPreflightTest(unittest.TestCase):
    def test_records_canonical_hashes_and_allows_unrelated_files(self):
        with tempfile.TemporaryDirectory() as work:
            source_dir, pin, metadata = make_source_set(Path(work))
            (source_dir / "operator-notes.txt").write_text(
                "keep\n",
                encoding="utf-8",
            )
            inspection = ARTIFACTS.inspect_source_artifacts(source_dir, pin)
            expected_hashes = {
                name: COMMON.sha256_file(source_dir / name)
                for name in MODEL.expected_canonical_names(metadata, pin)
            }
        self.assertEqual(inspection.source, metadata.source)
        self.assertEqual(inspection.version, metadata.version)
        self.assertEqual(inspection.debian_inventory, {})
        self.assertEqual(inspection.canonical_hashes, expected_hashes)

    def test_exact_inventory_rejects_unrelated_files(self):
        with tempfile.TemporaryDirectory() as work:
            source_dir, pin, _ = make_source_set(Path(work))
            (source_dir / "unexpected.txt").write_text(
                "unexpected\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(
                COMMON.SourcePackageError,
                "inventory mismatch",
            ):
                ARTIFACTS.inspect_source_artifacts(
                    source_dir,
                    pin,
                    allow_unrelated=False,
                )

    def test_rejects_empty_owned_file(self):
        with tempfile.TemporaryDirectory() as work:
            source_dir, pin, _ = make_source_set(Path(work))
            (source_dir / SOURCE_BUILD.CHECKSUMS_NAME).write_text(
                "",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(
                COMMON.SourcePackageError,
                "empty, or non-regular",
            ):
                ARTIFACTS.inspect_source_artifacts(source_dir, pin)

    def test_rejects_symlinked_owned_file(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source_dir, pin, _ = make_source_set(root)
            outside = root / "outside"
            outside.write_text("outside\n", encoding="utf-8")
            report = source_dir / SOURCE_BUILD.SOURCE_REPORT_NAME
            report.unlink()
            report.symlink_to(outside)
            with self.assertRaisesRegex(
                COMMON.SourcePackageError,
                "empty, or non-regular",
            ):
                ARTIFACTS.inspect_source_artifacts(source_dir, pin)


if __name__ == "__main__":
    unittest.main()
