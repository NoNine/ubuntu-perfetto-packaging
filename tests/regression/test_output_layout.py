#!/usr/bin/env python3
"""Regression checks for the contract-defined package output layout."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build"))

import output_layout as LAYOUT


class OutputLayoutTest(unittest.TestCase):
    def test_default_root_is_out_relative_to_cwd(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            with mock.patch("os.getcwd", return_value=str(root)):
                layout = LAYOUT.OutputLayout()
            self.assertEqual(layout.root, root / "out")

    def test_all_package_paths_are_derived_from_one_root(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            layout = LAYOUT.OutputLayout(root)
            self.assertEqual(layout.source_dir, root / "debian-source")
            self.assertEqual(
                layout.source_archive_cache_dir,
                root / "downloads" / "source",
            )
            self.assertEqual(
                layout.build_dir("linux-amd64"),
                root / "linux-amd64" / "debian" / "build",
            )
            self.assertEqual(
                layout.dist_dir("linux-arm64"),
                root / "linux-arm64" / "debian" / "dist",
            )
            self.assertEqual(layout.release_dir, root / "release")

    def test_target_workspaces_are_distinct(self):
        layout = LAYOUT.OutputLayout("/tmp/package-output")
        self.assertNotEqual(
            layout.build_dir("linux-amd64"),
            layout.build_dir("linux-arm64"),
        )
        self.assertNotEqual(
            layout.dist_dir("linux-amd64"),
            layout.dist_dir("linux-arm64"),
        )

    def test_release_names_use_filename_version_and_scope(self):
        layout = LAYOUT.OutputLayout("/tmp/package-output")
        self.assertEqual(
            layout.release_archive_path("perfetto", "1:57.2-1", "source"),
            Path("/tmp/package-output/release/perfetto-57.2-1-source.tar.gz"),
        )
        self.assertEqual(
            layout.release_checksum_path(
                "perfetto",
                "1:57.2-1",
                "linux-arm64",
            ),
            Path(
                "/tmp/package-output/release/"
                "perfetto-57.2-1-linux-arm64.tar.gz.sha256"
            ),
        )


if __name__ == "__main__":
    unittest.main()
