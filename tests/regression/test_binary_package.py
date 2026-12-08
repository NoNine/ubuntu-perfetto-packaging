#!/usr/bin/env python3
"""Regression checks for binary package publication."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "tests" / "regression"))

import binary_package as BINARY
import output_layout as LAYOUT
from binary_test_support import (
    CHANGES,
    DEBS,
    OWNED,
    inspection,
    make_stage,
    pin,
    snapshot,
)


class SourcePreflightTest(unittest.TestCase):
    def test_binary_build_uses_source_artifact_preflight(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            with (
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
                    BINARY.build_binary(root)
            inspect.assert_called_once()
            self.assertEqual(inspect.call_args.args[0], root / "debian-source")


class BuildWorkflowTest(unittest.TestCase):
    def test_build_derives_all_paths_and_publishes_release_bundle(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            layout = LAYOUT.OutputLayout(root)
            layout.source_dir.mkdir(parents=True)
            layout.build_dir("linux-amd64").mkdir(parents=True)
            source_tree = (
                layout.build_dir("linux-amd64") / "perfetto-57.2"
            )
            source_tree.mkdir()
            source = inspection()

            def collect(work_root: Path, names):
                artifacts = {}
                for name in names:
                    path = work_root / name
                    path.write_text(f"{name}\n", encoding="utf-8")
                    artifacts[name] = path
                return artifacts

            with (
                mock.patch.object(
                    BINARY,
                    "current_build_target",
                    return_value=SimpleNamespace(
                        name="linux-amd64",
                        debian_architecture="amd64",
                    ),
                ),
                mock.patch.object(
                    BINARY.PerfettoPin,
                    "load",
                    return_value=pin(),
                ),
                mock.patch.object(
                    BINARY,
                    "inspect_source_artifacts",
                    return_value=source,
                ) as inspect,
                mock.patch.object(
                    BINARY,
                    "prepare_build_workspace",
                    return_value=SimpleNamespace(
                        source_tree=source_tree,
                        build_mode="clean",
                    ),
                ) as prepare,
                mock.patch.object(
                    BINARY,
                    "remove_previous_build_artifacts",
                ),
                mock.patch.object(
                    BINARY,
                    "check_build_dependencies",
                    return_value={"mode": "host"},
                ),
                mock.patch.object(
                    BINARY,
                    "prepare_build_environment",
                    return_value={"DEB_BUILD_OPTIONS": "noautodbgsym"},
                ),
                mock.patch.object(BINARY, "run_build_command"),
                mock.patch.object(
                    BINARY,
                    "collect_expected_artifacts",
                    side_effect=collect,
                ),
                mock.patch.object(
                    BINARY,
                    "build_report",
                    return_value={"target": "linux-amd64"},
                ),
            ):
                result = BINARY.build_binary(root)

            self.assertEqual(inspect.call_args.args[0], layout.source_dir)
            self.assertEqual(
                prepare.call_args.args[0],
                layout.build_dir("linux-amd64"),
            )
            self.assertEqual(prepare.call_args.args[1], layout.source_dir)
            self.assertTrue(
                all(
                    (layout.dist_dir("linux-amd64") / name).is_file()
                    for name in BINARY.expected_owned_names(source, "amd64")
                )
            )
            self.assertTrue(
                layout.release_archive_path(
                    source.source,
                    source.version,
                    "linux-amd64",
                ).is_file()
            )
            self.assertTrue(
                layout.release_checksum_path(
                    source.source,
                    source.version,
                    "linux-amd64",
                ).is_file()
            )
            self.assertEqual(result.target, "linux-amd64")
            self.assertNotIn(BINARY.CHECKSUMS_NAME, result.artifacts)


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
