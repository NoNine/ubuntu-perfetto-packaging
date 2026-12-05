#!/usr/bin/env python3
"""Regression checks for binary build workspace reuse."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "tests" / "regression"))

import binary_model as MODEL
import binary_workspace as WORKSPACE
from binary_test_support import inspection, pin


class BuildWorkspaceTest(unittest.TestCase):
    def test_clean_extraction_uses_dpkg_source(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source_dir = root / "source"
            build_dir = root / "build"
            dsc = source_dir / "perfetto_57.2-1.dsc"
            source = inspection({dsc.name: "1" * 64})
            with mock.patch.object(WORKSPACE, "run_checked") as run:
                source_tree = WORKSPACE.extract_source(
                    source_dir,
                    build_dir,
                    pin(),
                    source,
                )
            run.assert_called_once_with(
                ["dpkg-source", "-x", str(dsc), str(source_tree)],
                cwd=build_dir,
                timeout=600,
            )

    def test_matching_marker_reuses_extracted_tree(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            build_dir = root / "build"
            source_tree = build_dir / "perfetto-57.2"
            source_tree.mkdir(parents=True)
            source = inspection(
                {
                    "perfetto_57.2-1.dsc": "1" * 64,
                    "perfetto_57.2.orig.tar.gz": "2" * 64,
                    "perfetto_57.2-1.debian.tar.xz": "3" * 64,
                }
            )
            (build_dir / MODEL.SOURCE_MARKER_NAME).write_text(
                WORKSPACE.source_marker_text(source),
                encoding="utf-8",
            )
            with mock.patch.object(
                WORKSPACE,
                "validate_source_tree",
            ) as validate:
                prepared = WORKSPACE.prepare_build_workspace(
                    build_dir,
                    root / "source",
                    pin(),
                    source,
                    clean=False,
                )
            self.assertEqual(prepared.source_tree, source_tree)
            self.assertEqual(prepared.build_mode, "incremental")
            validate.assert_called_once_with(source_tree, source)

    def test_marker_mismatch_resets_cache(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            build_dir = root / "build"
            build_dir.mkdir()
            (build_dir / "old-state").write_text("stale\n", encoding="utf-8")
            (build_dir / MODEL.SOURCE_MARKER_NAME).write_text(
                "old marker\n",
                encoding="utf-8",
            )
            source = inspection({"perfetto_57.2-1.dsc": "1" * 64})

            def extract(
                source_dir: Path,
                work_root: Path,
                source_pin,
                source_inspection,
            ) -> Path:
                del source_dir, source_pin, source_inspection
                source_tree = work_root / "perfetto-57.2"
                source_tree.mkdir()
                return source_tree

            with (
                mock.patch.object(
                    WORKSPACE,
                    "extract_source",
                    side_effect=extract,
                ),
                mock.patch.object(WORKSPACE, "validate_source_tree"),
            ):
                prepared = WORKSPACE.prepare_build_workspace(
                    build_dir,
                    root / "source",
                    pin(),
                    source,
                    clean=False,
                )
            self.assertEqual(prepared.source_tree, build_dir / "perfetto-57.2")
            self.assertEqual(prepared.build_mode, "clean")
            self.assertFalse((build_dir / "old-state").exists())
            self.assertEqual(
                (build_dir / MODEL.SOURCE_MARKER_NAME).read_text(
                    encoding="utf-8"
                ),
                WORKSPACE.source_marker_text(source),
            )

    def test_clean_request_resets_matching_cache(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            build_dir = root / "build"
            source_tree = build_dir / "perfetto-57.2"
            source_tree.mkdir(parents=True)
            source = inspection({"perfetto_57.2-1.dsc": "1" * 64})
            (build_dir / MODEL.SOURCE_MARKER_NAME).write_text(
                WORKSPACE.source_marker_text(source),
                encoding="utf-8",
            )

            def extract(
                source_dir: Path,
                work_root: Path,
                source_pin,
                source_inspection,
            ) -> Path:
                del source_dir, source_pin, source_inspection
                replacement = work_root / "perfetto-57.2"
                replacement.mkdir()
                return replacement

            with (
                mock.patch.object(
                    WORKSPACE,
                    "extract_source",
                    side_effect=extract,
                ),
                mock.patch.object(WORKSPACE, "validate_source_tree"),
            ):
                prepared = WORKSPACE.prepare_build_workspace(
                    build_dir,
                    root / "source",
                    pin(),
                    source,
                    clean=True,
                )
            self.assertEqual(prepared.build_mode, "clean")

    def test_build_path_must_be_directory_and_not_symlink(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            file_path = root / "build"
            file_path.write_text("not a directory\n", encoding="utf-8")
            with self.assertRaisesRegex(
                MODEL.BinaryPackageError,
                "not a directory",
            ):
                WORKSPACE.prepare_build_workspace(
                    file_path,
                    root / "source",
                    pin(),
                    inspection(),
                    clean=False,
                )

            file_path.unlink()
            target = root / "target"
            target.mkdir()
            file_path.symlink_to(target, target_is_directory=True)
            with self.assertRaisesRegex(
                MODEL.BinaryPackageError,
                "not a directory",
            ):
                WORKSPACE.prepare_build_workspace(
                    file_path,
                    root / "source",
                    pin(),
                    inspection(),
                    clean=False,
                )


if __name__ == "__main__":
    unittest.main()
