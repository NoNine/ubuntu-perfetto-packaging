#!/usr/bin/env python3
"""Regression checks for binary package publication."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "tests" / "regression"))

import binary_package as BINARY
from binary_test_support import CHANGES, DEBS, OWNED, make_stage, snapshot


class SourcePreflightTest(unittest.TestCase):
    def test_binary_build_uses_source_artifact_preflight(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            with (
                mock.patch.object(BINARY, "preflight_target"),
                mock.patch.object(
                    BINARY.PerfettoPin,
                    "load",
                    return_value=mock.Mock(),
                ),
                mock.patch.object(
                    BINARY,
                    "inspect_source_artifacts",
                    side_effect=RuntimeError("stop after source preflight"),
                ) as inspect,
            ):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "stop after source preflight",
                ):
                    BINARY.build_binary("linux-amd64", root / "source")
            inspect.assert_called_once()


class PublicationTest(unittest.TestCase):
    def test_absent_output_is_created(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "dist"
            BINARY.publish_staged_set(make_stage(root), destination)
            self.assertEqual(
                {path.name for path in destination.iterdir()},
                set(OWNED),
            )

    def test_replacement_preserves_unrelated_files(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "dist"
            destination.mkdir()
            note = destination / "operator-notes.txt"
            note.write_text("keep\n", encoding="utf-8")
            BINARY.publish_staged_set(make_stage(root, "first"), destination)
            BINARY.publish_staged_set(make_stage(root, "second"), destination)
            self.assertEqual(note.read_text(encoding="utf-8"), "keep\n")
            self.assertEqual(
                (destination / DEBS[0]).read_text(encoding="utf-8"),
                f"second-0-{DEBS[0]}\n",
            )

    def test_symlink_owned_path_is_rejected_without_changes(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "dist"
            destination.mkdir()
            (destination / CHANGES).symlink_to(root / "outside")
            before = snapshot(destination)
            with self.assertRaisesRegex(
                BINARY.BinaryPackageError,
                "not a regular file",
            ):
                BINARY.publish_staged_set(make_stage(root), destination)
            self.assertEqual(snapshot(destination), before)

    def test_output_path_must_be_directory(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "dist"
            destination.write_text("not a directory\n", encoding="utf-8")
            with self.assertRaisesRegex(
                BINARY.BinaryPackageError,
                "not a directory",
            ):
                BINARY.publish_staged_set(make_stage(root), destination)
            self.assertEqual(
                destination.read_text(encoding="utf-8"),
                "not a directory\n",
            )

    def test_publication_failure_restores_owned_set(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "dist"
            BINARY.publish_staged_set(make_stage(root, "first"), destination)
            before = snapshot(destination)
            publish_count = 0

            def flaky_replace(source: Path, target: Path) -> None:
                nonlocal publish_count
                if source.parent.name == "incoming":
                    publish_count += 1
                    if publish_count == 3:
                        raise OSError("injected publication failure")
                BINARY._replace_path(source, target)

            with self.assertRaisesRegex(
                BINARY.BinaryPackageError,
                "prior owned set restored",
            ):
                BINARY.publish_staged_set(
                    make_stage(root, "second"),
                    destination,
                    replace_path=flaky_replace,
                )
            self.assertEqual(snapshot(destination), before)

    def test_stage_with_extra_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            stage = make_stage(root)
            (stage / "unexpected.txt").write_text("unexpected\n", encoding="utf-8")
            with self.assertRaisesRegex(
                BINARY.BinaryPackageError,
                "exactly six owned files",
            ):
                BINARY.publish_staged_set(stage, root / "dist")


if __name__ == "__main__":
    unittest.main()
