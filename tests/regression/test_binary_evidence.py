#!/usr/bin/env python3
"""Regression checks for binary build-report evidence."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "tests" / "regression"))

import binary_evidence as EVIDENCE
import packaging_common as COMMON
from binary_test_support import inspection, pin


class BuildReportTest(unittest.TestCase):
    def test_report_records_target_and_build_mode(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source_dir = root / "source"
            source_dir.mkdir()
            dsc = source_dir / "perfetto_57.2-1.dsc"
            dsc.write_text("dsc\n", encoding="utf-8")
            pin_path = root / "pin.json"
            pin_path.write_text("pin\n", encoding="utf-8")
            artifact = root / "artifact.deb"
            artifact.write_text("artifact\n", encoding="utf-8")
            source = inspection({dsc.name: COMMON.sha256_file(dsc)})
            with (
                mock.patch.object(
                    EVIDENCE,
                    "package_version",
                    return_value="1",
                ),
                mock.patch.object(
                    EVIDENCE,
                    "tool_version",
                    return_value="tool",
                ),
                mock.patch.object(
                    EVIDENCE,
                    "buildflags",
                    return_value={},
                ),
                mock.patch.object(
                    EVIDENCE,
                    "os_release",
                    return_value="test-os",
                ),
            ):
                report = EVIDENCE.build_report(
                    target="linux-arm64",
                    build_mode="incremental",
                    inspection=source,
                    source_dir=source_dir,
                    pin=pin(),
                    pin_path=pin_path,
                    artifacts={artifact.name: artifact},
                    command="build",
                    deb_build_options="noautodbgsym",
                    dependency_preflight={
                        "mode": "cross",
                        "foreign_architectures": ["arm64"],
                    },
                )
            self.assertEqual(report["target"], "linux-arm64")
            self.assertEqual(report["build_mode"], "incremental")
            self.assertEqual(
                report["builder"]["dependency_preflight"]["mode"],
                "cross",
            )
            self.assertNotIn(
                "fields",
                report["artifacts"][artifact.name],
            )


if __name__ == "__main__":
    unittest.main()
