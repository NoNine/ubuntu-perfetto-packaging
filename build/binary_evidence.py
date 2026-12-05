"""Builder environment and binary build-report generation."""

from __future__ import annotations

import datetime as dt
import os
import subprocess
from pathlib import Path

from binary_model import REPORT_SCHEMA_VERSION
from packaging_common import os_release, sha256_file
from source_model import DebianMetadata, PerfettoPin, SourceInspection


def utc_now() -> str:
    return (
        dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def package_version(name: str) -> str:
    result = subprocess.run(
        [
            "dpkg-query",
            "-W",
            "-f=${Version}",
            name,
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
        timeout=30,
    )
    if result.returncode != 0:
        return "missing"
    return result.stdout.strip() or "unknown"


def tool_version(command: list[str]) -> str:
    result = subprocess.run(
        command,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
        timeout=30,
    )
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if result.returncode != 0 or not lines:
        return "unknown"
    return lines[0]


def buildflags() -> dict[str, str]:
    flags: dict[str, str] = {}
    for name in ("CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS"):
        result = subprocess.run(
            ["dpkg-buildflags", "--get", name],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
            timeout=30,
        )
        flags[name] = result.stdout.strip() if result.returncode == 0 else "unknown"
    return flags


def build_report(
    *,
    target: str,
    build_mode: str,
    inspection: SourceInspection,
    source_dir: Path,
    pin: PerfettoPin,
    pin_path: Path,
    artifacts: dict[str, Path],
    package_fields: dict[str, dict[str, str]],
    command: str,
    deb_build_options: str,
) -> dict[str, object]:
    uname = os.uname()
    metadata = DebianMetadata(
        source=inspection.source,
        version=inspection.version,
        build_depends=inspection.build_depends,
    )
    build_depends = [
        {
            "name": name,
            "installed_version": package_version(name),
        }
        for name in metadata.build_depends_names
    ]
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "generated_at_utc": utc_now(),
        "command": command,
        "target": target,
        "build_mode": build_mode,
        "debian": {
            "source": inspection.source,
            "version": inspection.version,
            "build_depends": inspection.build_depends,
        },
        "pin": {
            "manifest": str(pin_path),
            "sha256": sha256_file(pin_path),
            "tag": pin.tag,
            "upstream_version": pin.upstream_version,
            "commit": pin.commit,
            "archive_sha256": pin.archive_sha256,
        },
        "source_package": {
            "directory": str(source_dir),
            "files": {
                name: {
                    "sha256": digest,
                    "size": (source_dir / name).stat().st_size,
                }
                for name, digest in sorted(inspection.canonical_hashes.items())
            },
        },
        "builder": {
            "os": os_release(),
            "architecture": uname.machine,
            "kernel": uname.release,
            "ubuntu_architecture": tool_version(
                ["dpkg", "--print-architecture"]
            ),
            "deb_build_options": deb_build_options.split(),
            "compiler": {
                "gcc": tool_version(["gcc", "--version"]),
                "g++": tool_version(["g++", "--version"]),
            },
            "buildflags": buildflags(),
            "tools": {
                "dpkg_buildpackage": tool_version(
                    ["dpkg-buildpackage", "--version"]
                ),
                "dpkg_source": tool_version(["dpkg-source", "--version"]),
            },
            "build_depends": build_depends,
        },
        "artifacts": {
            name: {
                "sha256": sha256_file(path),
                "size": path.stat().st_size,
                **(
                    {"fields": package_fields[name]}
                    if name in package_fields
                    else {}
                ),
            }
            for name, path in sorted(artifacts.items())
        },
    }
