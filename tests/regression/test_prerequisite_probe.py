#!/usr/bin/env python3
"""Regression checks for the local Step 00 prerequisite probe."""

import importlib.util
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tools" / "prereq_probe.py"
SPEC = importlib.util.spec_from_file_location("prereq_probe", MODULE_PATH)
PROBE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PROBE
SPEC.loader.exec_module(PROBE)


class ProbeContractTest(unittest.TestCase):
    def test_version_has_no_remote_options(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(PROBE.main(["--version"]), 0)
        self.assertIn("prereq_probe.py 6", output.getvalue())

        parser = PROBE.parse_args
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                parser(["--target", "root@example.invalid"])
            with self.assertRaises(SystemExit):
                parser(["--ssh", "root@example.invalid"])

    def test_all_finding_states_are_supported(self):
        findings = [
            PROBE.Finding("pass", PROBE.PASS, "ok", "req", "ref"),
            PROBE.Finding("observation", PROBE.OBSERVATION, "fact", "req", "ref"),
            PROBE.Finding(
                "deferred",
                PROBE.DEFERRED,
                "later",
                "req",
                "ref",
                required_by="Step 03",
            ),
            PROBE.Finding(
                "blocker",
                PROBE.BLOCKER,
                "missing",
                "req",
                "ref",
            ),
        ]
        self.assertEqual([item.status for item in findings], [
            PROBE.PASS,
            PROBE.OBSERVATION,
            PROBE.DEFERRED,
            PROBE.BLOCKER,
        ])
        self.assertEqual(PROBE.blockers(findings), [findings[-1]])

    def test_report_is_written_and_preserves_blocker_exit(self):
        findings = [
            PROBE.Finding(
                "blocker",
                PROBE.BLOCKER,
                "missing",
                "req",
                "ref",
            )
        ]
        with tempfile.TemporaryDirectory() as work:
            report = Path(work) / "nested" / "report.json"
            PROBE.write_report(report, findings, "deadbeef")
            text = report.read_text(encoding="utf-8")
        self.assertIn('"result": "blocked"', text)
        self.assertIn('"probe_version": 6', text)
        self.assertNotIn("schema", text.lower())
        self.assertNotIn("remediation", text.lower())

    def test_analysis_asset_validation_uses_release_identity(self):
        release = {
            "tag_name": PROBE.PERFETTO_TAG,
            "assets": [
                {
                    "name": PROBE.ANALYSIS_ASSET_NAME,
                    "size": PROBE.ANALYSIS_ASSET_SIZE,
                    "digest": PROBE.ANALYSIS_ASSET_DIGEST,
                }
            ],
        }

        def fetch(url):
            if url == PROBE.PERFETTO_COMMIT_API:
                return 200, {"sha": PROBE.PERFETTO_COMMIT}
            if url == PROBE.PERFETTO_RELEASE_API:
                return 200, release
            raise AssertionError(f"unexpected URL: {url}")

        with patch.object(PROBE, "fetch_json", side_effect=fetch):
            with patch.object(PROBE, "http_status", return_value=200):
                findings = PROBE.check_source_access()

        asset = next(
            finding
            for finding in findings
            if finding.check == "source.analysis_asset"
        )
        self.assertEqual(asset.status, PROBE.PASS)
        self.assertEqual(asset.observed["asset_size"], PROBE.ANALYSIS_ASSET_SIZE)
        self.assertEqual(asset.observed["asset_digest"], PROBE.ANALYSIS_ASSET_DIGEST)

    def test_analysis_asset_validation_rejects_wrong_digest(self):
        release = {
            "tag_name": PROBE.PERFETTO_TAG,
            "assets": [
                {
                    "name": PROBE.ANALYSIS_ASSET_NAME,
                    "size": PROBE.ANALYSIS_ASSET_SIZE,
                    "digest": "sha256:" + "0" * 64,
                }
            ],
        }

        def fetch(url):
            if url == PROBE.PERFETTO_COMMIT_API:
                return 200, {"sha": PROBE.PERFETTO_COMMIT}
            if url == PROBE.PERFETTO_RELEASE_API:
                return 200, release
            raise AssertionError(f"unexpected URL: {url}")

        with patch.object(PROBE, "fetch_json", side_effect=fetch):
            with patch.object(PROBE, "http_status", return_value=200):
                findings = PROBE.check_source_access()

        asset = next(
            finding
            for finding in findings
            if finding.check == "source.analysis_asset"
        )
        self.assertEqual(asset.status, PROBE.BLOCKER)

    def test_analysis_version_does_not_require_git_suffix(self):
        self.assertTrue(PROBE.analysis_tool_version_matches("Perfetto v57.2"))
        self.assertTrue(
            PROBE.analysis_tool_version_matches(
                "Perfetto v57.2-da1d152cf "
                "(da1d152cff27890903d158fe96751de3aab883cc)"
            )
        )
        self.assertFalse(
            PROBE.analysis_tool_version_matches("Perfetto v57.20-da1d152cf")
        )

    def test_missing_analysis_tooling_is_a_blocker(self):
        with tempfile.TemporaryDirectory() as work:
            finding = PROBE.check_analysis_tooling(Path(work) / "missing")
        self.assertEqual(finding.status, PROBE.BLOCKER)
        self.assertEqual(finding.check, "analysis.trace_processor_shell")
        self.assertFalse(finding.observed["exists"])

    def test_analysis_tool_uses_system_path_and_installed_hash(self):
        self.assertEqual(
            PROBE.ANALYSIS_TOOL_PATH,
            Path("/usr/local/bin/trace_processor_shell"),
        )
        self.assertEqual(len(PROBE.ANALYSIS_TOOL_SHA256), 64)

    def test_multiarch_package_version_uses_installed_record(self):
        result = type(
            "Result",
            (),
            {
                "stdout": (
                    "install ok installed|3.12.4\n"
                    "install ok installed|3.12.4\n"
                )
            },
        )()
        with patch.object(PROBE.subprocess, "run", return_value=result):
            self.assertEqual(PROBE.package_version("libprotoc-dev"), "3.12.4")

    def test_current_python_is_amd64_elf(self):
        self.assertTrue(PROBE.is_amd64_elf(Path(sys.executable)))

    def test_probe_source_has_no_target_network_path(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        self.assertNotIn("subprocess.run([\"ssh\"", source)
        self.assertNotIn("urllib.request.urlopen(request, timeout=15)  # target", source)
        for forbidden in ("--target", "--ssh", "--remote"):
            self.assertNotIn(forbidden, source)
        for obsolete in ("cross-build", "aarch64-linux-gnu", ":arm64"):
            self.assertNotIn(obsolete, source)


if __name__ == "__main__":
    unittest.main()
