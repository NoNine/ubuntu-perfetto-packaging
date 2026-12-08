#!/usr/bin/env python3
"""Regression checks for the optional arm64 build-environment image."""

from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = (
    ROOT / "build" / "container" / "ubuntu-22.04-arm64.Dockerfile"
)


class BuilderContainerTest(unittest.TestCase):
    def test_base_is_pinned_arm64_ubuntu_22_04(self):
        source = DOCKERFILE.read_text(encoding="utf-8")
        self.assertIn("FROM --platform=linux/arm64", source)
        self.assertIn(
            "ubuntu@sha256:"
            "b000e69a50ff940390233025e7a337fb8469b509e2334fa4d018ac30f3e18cdb",
            source,
        )

    def test_image_installs_build_environment_prerequisites(self):
        source = DOCKERFILE.read_text(encoding="utf-8")
        for package in (
            "build-essential",
            "debhelper",
            "dpkg-dev",
            "generate-ninja",
            "libprotoc-dev",
            "ninja-build",
            "pandoc",
            "pkg-config",
            "protobuf-compiler",
            "python3",
            "zlib1g-dev",
        ):
            self.assertIn(f"        {package} \\", source)

    def test_image_allows_a_trusted_ubuntu_ports_mirror(self):
        source = DOCKERFILE.read_text(encoding="utf-8")
        self.assertIn(
            "ARG APT_MIRROR=http://ports.ubuntu.com/ubuntu-ports",
            source,
        )
        self.assertIn('"s|http://ports.ubuntu.com/ubuntu-ports|', source)

    def test_image_does_not_add_cross_build_tooling(self):
        source = DOCKERFILE.read_text(encoding="utf-8")
        for obsolete in (
            "dpkg --add-architecture",
            "aarch64-linux-gnu",
            ":arm64",
        ):
            self.assertNotIn(obsolete, source)


if __name__ == "__main__":
    unittest.main()
