#!/usr/bin/env python3
"""Regression checks for binary build command and artifact collection."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "tests" / "regression"))

import binary_build as BUILD
import binary_model as MODEL
from binary_test_support import ARTIFACTS


class BuildExecutionTest(unittest.TestCase):
    def test_previous_outputs_are_removed_before_build(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name in ARTIFACTS:
                (root / name).write_text(name + "\n", encoding="utf-8")
            BUILD.remove_previous_build_artifacts(root, ARTIFACTS)
            self.assertFalse(any((root / name).exists() for name in ARTIFACTS))

    def test_build_mode_selects_expected_command(self):
        target = MODEL.target_for("linux-amd64")
        self.assertEqual(
            BUILD.buildpackage_command("clean", target),
            ["dpkg-buildpackage", "-us", "-uc", "-b"],
        )
        self.assertEqual(
            BUILD.buildpackage_command("incremental", target),
            ["dpkg-buildpackage", "-nc", "-us", "-uc", "-b"],
        )
        with self.assertRaisesRegex(
            MODEL.BinaryPackageError,
            "unsupported build mode",
        ):
            BUILD.buildpackage_command("unknown", target)

    def test_cross_target_command_adds_architecture_and_dependency_bypass(self):
        target = MODEL.target_for("linux-arm64")
        self.assertEqual(
            BUILD.buildpackage_command("clean", target),
            [
                "dpkg-buildpackage",
                "-us",
                "-uc",
                "-b",
                "-a",
                "arm64",
                "-d",
            ],
        )

    def test_unimplemented_target_is_rejected(self):
        with self.assertRaisesRegex(
            MODEL.BinaryPackageError,
            "implemented in Step 03",
        ):
            BUILD.preflight_target(MODEL.target_for("linux-arm64"))


class ArtifactCollectionTest(unittest.TestCase):
    def test_exact_inventory_is_collected(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name in ARTIFACTS:
                (root / name).write_text(name + "\n", encoding="utf-8")
            self.assertEqual(
                set(BUILD.collect_artifacts(root, ARTIFACTS)),
                set(ARTIFACTS),
            )

    def test_extra_artifact_is_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name in ARTIFACTS:
                (root / name).write_text(name + "\n", encoding="utf-8")
            (root / "perfetto-dbgsym_57.2-1_amd64.deb").write_text(
                "unexpected\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(
                MODEL.BinaryPackageError,
                "inventory mismatch",
            ):
                BUILD.collect_artifacts(root, ARTIFACTS)


if __name__ == "__main__":
    unittest.main()
