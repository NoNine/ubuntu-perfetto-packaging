#!/usr/bin/env python3
"""Regression checks for the tracked campaign run-root allocator."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "new-run-root.sh"
STAMP = "20261207T123456Z"


class RunRootAllocatorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.artifacts = Path(self.work.name) / "artifacts"
        self.artifacts.mkdir()

    def run_allocator(
        self,
        *args: str,
        artifacts_root: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        environment["ARTIFACTS_ROOT"] = str(artifacts_root or self.artifacts)
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=environment,
            check=False,
            timeout=30,
        )

    def test_help(self) -> None:
        result = self.run_allocator("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Usage: new-run-root.sh", result.stdout)

    def test_invalid_campaign_is_rejected(self) -> None:
        result = self.run_allocator(
            "--campaign",
            "Invalid Campaign",
            "--stamp",
            STAMP,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("campaign must match", result.stderr)

    def test_invalid_stamp_is_rejected(self) -> None:
        result = self.run_allocator(
            "--campaign",
            "manual",
            "--stamp",
            "2026-12-07",
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("stamp must be UTC", result.stderr)

    def test_dry_run_does_not_create_root(self) -> None:
        result = self.run_allocator(
            "--campaign",
            "manual",
            "--stamp",
            STAMP,
            "--dry-run",
        )
        self.assertEqual(result.returncode, 0)
        target = Path(result.stdout.strip())
        self.assertEqual(target.name, f"0001-manual-{STAMP}")
        self.assertFalse(target.exists())

    def test_created_roots_increment_and_include_logs(self) -> None:
        first = self.run_allocator(
            "--campaign",
            "amd64",
            "--stamp",
            STAMP,
        )
        second = self.run_allocator(
            "--campaign",
            "arm64",
            "--stamp",
            STAMP,
        )
        self.assertEqual(first.returncode, 0)
        self.assertEqual(second.returncode, 0)
        first_root = Path(first.stdout.strip())
        second_root = Path(second.stdout.strip())
        self.assertEqual(first_root.name, f"0001-amd64-{STAMP}")
        self.assertEqual(second_root.name, f"0002-arm64-{STAMP}")
        self.assertTrue((first_root / "logs").is_dir())
        self.assertTrue((second_root / "logs").is_dir())

    def test_existing_campaign_and_stamp_is_rejected(self) -> None:
        first = self.run_allocator(
            "--campaign",
            "manual",
            "--stamp",
            STAMP,
        )
        self.assertEqual(first.returncode, 0)
        second = self.run_allocator(
            "--campaign",
            "manual",
            "--stamp",
            STAMP,
        )
        self.assertEqual(second.returncode, 1)
        self.assertIn("run root already exists", second.stderr)

    def test_sequence_uses_largest_existing_number(self) -> None:
        (self.artifacts / f"0042-existing-{STAMP}").mkdir()
        result = self.run_allocator(
            "--campaign",
            "manual",
            "--stamp",
            STAMP,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(Path(result.stdout.strip()).name, f"0043-manual-{STAMP}")

    def test_missing_artifacts_root_is_rejected(self) -> None:
        missing = Path(self.work.name) / "missing"
        result = self.run_allocator(
            "--campaign",
            "manual",
            "--stamp",
            STAMP,
            artifacts_root=missing,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("artifacts root not found", result.stderr)


if __name__ == "__main__":
    unittest.main()
