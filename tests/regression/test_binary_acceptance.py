#!/usr/bin/env python3
"""Regression checks for binary-package acceptance helpers."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build"
sys.path.insert(0, str(BUILD))

MODULE_PATH = ROOT / "tests" / "acceptance" / "run_binary_package.py"
SPEC = importlib.util.spec_from_file_location("binary_acceptance", MODULE_PATH)
ACCEPTANCE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = ACCEPTANCE
SPEC.loader.exec_module(ACCEPTANCE)


class ParsingTest(unittest.TestCase):
    def test_environment_identity_has_required_fields(self):
        environment = ACCEPTANCE.environment_identity()
        self.assertTrue(
            {
                "os",
                "architecture",
                "kernel",
                "systemd",
                "tracefs_mount",
                "perf_event_paranoid",
            }.issubset(environment)
        )

    def test_checksum_manifest_round_trip(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            artifact = root / "artifact.bin"
            artifact.write_bytes(b"input\n")
            manifest = root / "CHECKSUMS.sha256"
            digest = ACCEPTANCE.sha256(artifact)
            manifest.write_text(f"{digest}  artifact.bin\n", encoding="utf-8")
            self.assertEqual(
                ACCEPTANCE.parse_checksums(manifest),
                {"artifact.bin": digest},
            )

    def test_query_result_skips_trace_processor_diagnostics(self):
        output = (
            "column 0 = trace_kind\n"
            "column 1 = rows\n"
            '"trace_kind","rows"\n'
            '"system",7\n'
        )
        self.assertEqual(
            ACCEPTANCE.Runner.parse_query_result(None, output),
            {"trace_kind": "system", "rows": "7"},
        )

    def test_bounded_output_keeps_both_ends(self):
        text = "head\n" + ("x" * 200) + "\ntail\n"
        result = ACCEPTANCE.bounded(text, limit=80)
        self.assertIn("truncated", result)
        self.assertTrue(result.startswith("head"))
        self.assertTrue(result.endswith("tail\n"))

    def test_inline_socket_probe_is_valid_python(self):
        compile(ACCEPTANCE.SOCKET_CONNECT_CODE, "<socket-probe>", "exec")
        self.assertNotIn("inputs", ACCEPTANCE.SOCKET_CONNECT_CODE)

    def test_analysis_tool_uses_system_install_path(self):
        self.assertEqual(
            ACCEPTANCE.DEFAULT_TRACE_PROCESSOR,
            Path("/usr/local/bin/trace_processor_shell"),
        )

    def test_architecture_profiles_match_debian_payloads(self):
        self.assertEqual(
            ACCEPTANCE.TARGET_DATA["amd64"]["build_target"],
            "linux-amd64",
        )
        self.assertEqual(
            ACCEPTANCE.TARGET_DATA["arm64"]["build_target"],
            "linux-arm64",
        )
        self.assertEqual(
            ACCEPTANCE.TARGET_DATA["arm64"]["elf_marker"],
            "ARM aarch64",
        )

    def test_build_report_requires_architecture_matched_builder(self):
        report = {
            "builder": {
                "architecture": "aarch64",
                "ubuntu_architecture": "arm64",
                "dependency_preflight": {"mode": "native"},
            }
        }
        ACCEPTANCE.validate_build_report_environment(report, "arm64")

    def test_build_report_rejects_cross_builder(self):
        report = {
            "builder": {
                "architecture": "x86_64",
                "ubuntu_architecture": "amd64",
                "dependency_preflight": {"mode": "cross"},
            }
        }
        with self.assertRaisesRegex(
            ACCEPTANCE.BlockedError,
            "builder architecture",
        ):
            ACCEPTANCE.validate_build_report_environment(report, "arm64")

    def test_build_report_requires_native_dependency_preflight(self):
        report = {
            "builder": {
                "architecture": "aarch64",
                "ubuntu_architecture": "arm64",
                "dependency_preflight": {"mode": "cross"},
            }
        }
        with self.assertRaisesRegex(
            ACCEPTANCE.BlockedError,
            "native dependency",
        ):
            ACCEPTANCE.validate_build_report_environment(report, "arm64")

    def test_selected_deb_uses_requested_architecture(self):
        runner = ACCEPTANCE.Runner.__new__(ACCEPTANCE.Runner)
        runner.target = "arm64"
        runner.package_copies = {
            "runtime": Path("perfetto_57.2-1_arm64.deb"),
            "dev": Path("perfetto-dev_57.2-1_arm64.deb"),
        }
        self.assertEqual(
            runner.selected_deb("perfetto"),
            Path("perfetto_57.2-1_arm64.deb"),
        )

    def test_binary_runner_does_not_require_git(self):
        self.assertFalse(
            hasattr(ACCEPTANCE.Runner, "_write_repository_state")
        )

    def test_installed_package_validation_follows_svc_001(self):
        self.assertEqual(
            ACCEPTANCE.DEPENDENCIES["SVC-001"],
            ("PKG-001", "PKG-002"),
        )
        self.assertEqual(
            ACCEPTANCE.DEPENDENCIES["PKG-003"],
            ("SVC-001",),
        )
        self.assertLess(
            ACCEPTANCE.CASES.index("SVC-001"),
            ACCEPTANCE.CASES.index("PKG-003"),
        )
        self.assertLess(
            ACCEPTANCE.CASES.index("PKG-003"),
            ACCEPTANCE.CASES.index("SVC-002"),
        )
        source = MODULE_PATH.read_text(encoding="utf-8")
        self.assertIn('Path("/lib/systemd/system")', source)
        self.assertIn("installed-version-", source)
        self.assertNotIn("mount -t", source)


class LintianTest(unittest.TestCase):
    def test_lintian_warning_tag_is_extracted(self):
        runner = ACCEPTANCE.Runner.__new__(ACCEPTANCE.Runner)
        line = "W: perfetto: initial-upload-closes-no-bugs"
        self.assertEqual(
            runner._lintian_tag_name(line),
            "initial-upload-closes-no-bugs",
        )

    def test_unexpected_warning_is_not_allowed(self):
        self.assertNotIn(
            "unexpected-warning",
            ACCEPTANCE.LINTIAN_WARNING_EXCEPTIONS,
        )


if __name__ == "__main__":
    unittest.main()
