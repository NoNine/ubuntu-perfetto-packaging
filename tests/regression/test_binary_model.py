#!/usr/bin/env python3
"""Regression checks for binary target policy and artifact naming."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "tests" / "regression"))

import binary_model as MODEL
from binary_test_support import ARTIFACTS, OWNED, inspection


class ArtifactNameTest(unittest.TestCase):
    def test_amd64_names_follow_debian_metadata(self):
        self.assertEqual(
            MODEL.expected_artifact_names(inspection()),
            ARTIFACTS,
        )

    def test_owned_inventory_contains_report_and_checksums(self):
        self.assertEqual(
            MODEL.expected_owned_names(inspection()),
            OWNED,
        )

    def test_arm64_names_use_the_same_layout(self):
        self.assertEqual(
            MODEL.expected_artifact_names(inspection(), "arm64"),
            (
                "perfetto_57.2-1_arm64.deb",
                "perfetto-dev_57.2-1_arm64.deb",
                "perfetto_57.2-1_arm64.buildinfo",
                "perfetto_57.2-1_arm64.changes",
            ),
        )


class TargetProfileTest(unittest.TestCase):
    def test_amd64_is_native_and_implemented(self):
        target = MODEL.target_for("linux-amd64")
        self.assertEqual(target.debian_architecture, "amd64")
        self.assertFalse(target.cross_compile)
        self.assertTrue(target.implemented)

    def test_arm64_is_cross_and_implemented(self):
        target = MODEL.target_for("linux-arm64")
        self.assertEqual(target.debian_architecture, "arm64")
        self.assertEqual(target.host_debian_architecture, "amd64")
        self.assertTrue(target.cross_compile)
        self.assertTrue(target.implemented)

    def test_unknown_target_is_rejected(self):
        with self.assertRaisesRegex(
            MODEL.BinaryPackageError,
            "unsupported binary target",
        ):
            MODEL.target_for("linux-riscv64")


if __name__ == "__main__":
    unittest.main()
