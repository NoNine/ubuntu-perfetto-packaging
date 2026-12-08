#!/usr/bin/env python3
"""Regression checks for binary build command and artifact collection."""

from __future__ import annotations

import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "build" / "binary_build.py"
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "tests" / "regression"))

import binary_build as BUILD
import binary_model as MODEL
from binary_test_support import ARTIFACTS


class BuildExecutionTest(unittest.TestCase):
    def test_build_preflight_is_container_neutral(self):
        source = MODULE_PATH.read_text(encoding="utf-8").lower()
        for runtime_term in ("docker", "podman", "qemu", "binfmt", "container"):
            self.assertNotIn(runtime_term, source)

    def test_previous_outputs_are_removed_before_build(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name in ARTIFACTS:
                (root / name).write_text(name + "\n", encoding="utf-8")
            BUILD.remove_previous_build_artifacts(root, ARTIFACTS)
            self.assertFalse(any((root / name).exists() for name in ARTIFACTS))

    def test_build_mode_selects_expected_command(self):
        self.assertEqual(
            BUILD.buildpackage_command("clean"),
            ["dpkg-buildpackage", "-us", "-uc", "-b"],
        )
        self.assertEqual(
            BUILD.buildpackage_command("incremental"),
            ["dpkg-buildpackage", "-nc", "-us", "-uc", "-b"],
        )
        with self.assertRaisesRegex(
            MODEL.BinaryPackageError,
            "unsupported build mode",
        ):
            BUILD.buildpackage_command("unknown")

    def test_command_never_adds_cross_architecture_options(self):
        self.assertEqual(
            BUILD.buildpackage_command("clean"),
            ["dpkg-buildpackage", "-us", "-uc", "-b"],
        )

    def test_dependency_check_is_native(self):
        with tempfile.TemporaryDirectory() as work:
            source_tree = Path(work)
            host_check = subprocess.CompletedProcess(
                ["dpkg-checkbuilddeps"],
                0,
                stdout="",
                stderr="",
            )
            with mock.patch.object(
                BUILD,
                "run_checked",
                return_value=host_check,
            ) as run:
                result = BUILD.check_build_dependencies(source_tree)
            run.assert_called_once_with(
                ["dpkg-checkbuilddeps"],
                cwd=source_tree,
                timeout=120,
            )
            self.assertEqual(result["mode"], "native")
            self.assertEqual(result["host_command"], "dpkg-checkbuilddeps")

    def test_current_target_is_inferred_from_arm64_environment(self):
        with (
            mock.patch.object(
                BUILD.os,
                "uname",
                return_value=SimpleNamespace(machine="aarch64"),
            ),
            mock.patch.object(
                BUILD,
                "tool_version",
                return_value="arm64",
            ),
        ):
            target = BUILD.current_build_target()
        self.assertEqual(target.name, "linux-arm64")
        self.assertEqual(target.debian_architecture, "arm64")

    def test_current_target_rejects_unsupported_architecture(self):
        with (
            mock.patch.object(
                BUILD.os,
                "uname",
                return_value=SimpleNamespace(machine="riscv64"),
            ),
            mock.patch.object(
                BUILD,
                "tool_version",
                return_value="riscv64",
            ),
        ):
            with self.assertRaisesRegex(
                MODEL.BinaryPackageError,
                "unsupported Debian build architecture",
            ):
                BUILD.current_build_target()

    def test_current_target_rejects_uname_and_dpkg_mismatch(self):
        with (
            mock.patch.object(
                BUILD.os,
                "uname",
                return_value=SimpleNamespace(machine="x86_64"),
            ),
            mock.patch.object(
                BUILD,
                "tool_version",
                return_value="arm64",
            ),
        ):
            with self.assertRaisesRegex(
                MODEL.BinaryPackageError,
                "require aarch64/arm64 execution",
            ):
                BUILD.current_build_target()


class ArtifactCollectionTest(unittest.TestCase):
    def test_exact_inventory_is_collected(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name in ARTIFACTS:
                (root / name).write_text(name + "\n", encoding="utf-8")
            self.assertEqual(
                set(BUILD.collect_expected_artifacts(root, ARTIFACTS)),
                set(ARTIFACTS),
            )

    def test_unrelated_artifact_is_ignored(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name in ARTIFACTS:
                (root / name).write_text(name + "\n", encoding="utf-8")
            (root / "perfetto-dbgsym_57.2-1_amd64.deb").write_text(
                "unexpected\n",
                encoding="utf-8",
            )
            self.assertEqual(
                set(BUILD.collect_expected_artifacts(root, ARTIFACTS)),
                set(ARTIFACTS),
            )


if __name__ == "__main__":
    unittest.main()
