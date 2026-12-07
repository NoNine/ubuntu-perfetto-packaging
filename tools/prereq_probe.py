#!/usr/bin/env python3
"""Report local Step 00 prerequisites without modifying the host."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path


PROBE_VERSION = 5
REPO_ROOT = Path(__file__).resolve().parent.parent
PERFETTO_TAG = "v57.2"
PERFETTO_COMMIT = "da1d152cff27890903d158fe96751de3aab883cc"
PERFETTO_COMMIT_API = (
    "https://api.github.com/repos/google/perfetto/commits/" + PERFETTO_COMMIT
)
PERFETTO_RELEASE_API = (
    "https://api.github.com/repos/google/perfetto/releases/tags/" + PERFETTO_TAG
)
PERFETTO_ARCHIVE = (
    "https://codeload.github.com/google/perfetto/tar.gz/" + PERFETTO_COMMIT
)
ANALYSIS_ASSET_NAME = "linux-amd64.zip"
ANALYSIS_ASSET_SIZE = 13102121
ANALYSIS_ASSET_DIGEST = (
    "sha256:a5354a4a133cc629bb398da53c95515e5a49d4bd96edfebe1ebc3221c85d936f"
)
ANALYSIS_TOOL_PATH = Path("/usr/local/bin/trace_processor_shell")
ANALYSIS_TOOL_SHA256 = (
    "55ba613fc6d4f71df81eee2dbfc293020063655c241b3e314bff75345b802684"
)
ANALYSIS_TOOL_VERSION = "Perfetto v57.2"

BUILD_PACKAGES = (
    "debhelper",
    "dpkg-dev",
    "generate-ninja",
    "libprotoc-dev",
    "lintian",
    "ninja-build",
    "pandoc",
    "protobuf-compiler",
    "python3",
    "systemd",
    "zlib1g-dev",
)
BUILD_COMMANDS = (
    "curl",
    "dpkg-buildpackage",
    "dpkg-checkbuilddeps",
    "dpkg-source",
    "file",
    "g++",
    "gcc",
    "git",
    "gn",
    "lintian",
    "ninja",
    "pkg-config",
    "protoc",
    "python3",
    "sha256sum",
    "systemd-analyze",
    "unzip",
)
CROSS_COMMANDS = (
    "aarch64-linux-gnu-ar",
    "aarch64-linux-gnu-g++",
    "aarch64-linux-gnu-gcc",
)

PASS = "pass"
OBSERVATION = "observation"
DEFERRED = "deferred"
BLOCKER = "blocker"


@dataclass
class Finding:
    check: str
    status: str
    observed: object
    requirement: str
    reference: str
    required_by: str = ""


def repo_revision():
    proc = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "--short=12", "HEAD"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return proc.stdout.strip() if proc.returncode == 0 else "unknown"


def first_line(command):
    try:
        proc = subprocess.run(
            command,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=10,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return ""
    lines = proc.stdout.strip().splitlines()
    return lines[0] if lines else ""


def package_version(package):
    try:
        proc = subprocess.run(
            [
                "dpkg-query",
                "-W",
                "-f=${Status}|${Version}",
                package,
            ],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    for value in proc.stdout.strip().splitlines():
        if value.startswith("install ok installed|"):
            return value.split("|", 1)[1]
    return None


def apt_candidate(package):
    try:
        proc = subprocess.run(
            ["apt-cache", "policy", package],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"^\s+Candidate:\s+(\S+)\s*$", proc.stdout, re.MULTILINE)
    if not match or match.group(1) == "(none)":
        return None
    return match.group(1)


def fetch_json(url):
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "ubuntu-perfetto-step00-prereq-probe",
        },
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.status, json.load(response)


def http_status(url):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "ubuntu-perfetto-step00-prereq-probe"},
        method="HEAD",
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.status


def check_host():
    findings = []
    os_release = {}
    try:
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator:
                os_release[key] = value.strip().strip('"')
    except OSError:
        pass

    os_id = os_release.get("ID", "unknown")
    version_id = os_release.get("VERSION_ID", "unknown")
    architecture = platform.machine()
    kernel = platform.release()
    findings.append(
        Finding(
            check="builder.os",
            status=PASS if (os_id, version_id) == ("ubuntu", "22.04") else BLOCKER,
            observed={
                "id": os_id,
                "version_id": version_id,
                "pretty_name": os_release.get("PRETTY_NAME", "unknown"),
            },
            requirement="Ubuntu 22.04",
            reference="docs/test-contract.md#41-builder",
        )
    )
    findings.append(
        Finding(
            check="builder.architecture",
            status=PASS if architecture == "x86_64" else BLOCKER,
            observed=architecture,
            requirement="amd64/x86_64",
            reference="docs/test-contract.md#41-builder",
        )
    )
    findings.append(
        Finding(
            check="builder.kernel",
            status=OBSERVATION,
            observed=kernel,
            requirement="Record the builder kernel",
            reference="docs/test-contract.md#41-builder",
        )
    )
    return findings


def check_build_packages():
    findings = []
    for package in BUILD_PACKAGES:
        installed = package_version(package)
        candidate = apt_candidate(package)
        if installed:
            findings.append(
                Finding(
                    check=f"builder.package.{package}",
                    status=PASS,
                    observed={"installed": installed, "candidate": candidate},
                    requirement=f"Ubuntu 22.04 package {package} installed",
                    reference="docs/test-contract.md#41-builder",
                )
            )
        else:
            findings.append(
                Finding(
                    check=f"builder.package.{package}",
                    status=BLOCKER,
                    observed={"installed": None, "candidate": candidate},
                    requirement=f"Ubuntu 22.04 package {package} installed",
                    reference="docs/test-contract.md#41-builder",
                )
            )
    return findings


def check_build_commands():
    findings = []
    for command in BUILD_COMMANDS:
        path = shutil.which(command)
        if path:
            findings.append(
                Finding(
                    check=f"builder.command.{command}",
                    status=PASS,
                    observed=path,
                    requirement=f"{command} available on PATH",
                    reference="docs/test-contract.md#41-builder",
                )
            )
        else:
            findings.append(
                Finding(
                    check=f"builder.command.{command}",
                    status=BLOCKER,
                    observed=None,
                    requirement=f"{command} available on PATH",
                    reference="docs/test-contract.md#41-builder",
                )
            )
    return findings


def check_native_compile():
    source = (
        "#include <iostream>\n"
        "int main() { std::cout << \"probe-ok\" << '\\n'; return 0; }\n"
    )
    try:
        with tempfile.TemporaryDirectory(prefix="perfetto-step00-") as work:
            source_path = Path(work) / "probe.cc"
            binary_path = Path(work) / "probe"
            source_path.write_text(source, encoding="utf-8")
            compile_proc = subprocess.run(
                [
                    "g++",
                    "-std=c++17",
                    str(source_path),
                    "-o",
                    str(binary_path),
                ],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=30,
                check=False,
            )
            if compile_proc.returncode != 0:
                detail = compile_proc.stdout.strip().splitlines()
                observed = detail[-1] if detail else "compilation failed"
                return Finding(
                    check="builder.native_compile",
                    status=BLOCKER,
                    observed=observed,
                    requirement="g++ can compile and run a native C++17 probe",
                    reference="docs/test-contract.md#41-builder",
                )
            run_proc = subprocess.run(
                [str(binary_path)],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=10,
                check=False,
            )
            passed = run_proc.returncode == 0 and run_proc.stdout.strip() == "probe-ok"
            return Finding(
                check="builder.native_compile",
                status=PASS if passed else BLOCKER,
                observed=run_proc.stdout.strip(),
                requirement="g++ can compile and run a native C++17 probe",
                reference="docs/test-contract.md#41-builder",
            )
    except (OSError, subprocess.TimeoutExpired) as error:
        return Finding(
            check="builder.native_compile",
            status=BLOCKER,
            observed=str(error),
            requirement="g++ can compile and run a native C++17 probe",
            reference="docs/test-contract.md#41-builder",
        )


def check_source_access():
    findings = []
    try:
        status, commit_data = fetch_json(PERFETTO_COMMIT_API)
        observed_sha = commit_data.get("sha", "")
        findings.append(
            Finding(
                check="source.pinned_commit",
                status=(
                    PASS
                    if status == 200 and observed_sha == PERFETTO_COMMIT
                    else BLOCKER
                ),
                observed={"http_status": status, "commit": observed_sha},
                requirement=f"GitHub reports Perfetto commit {PERFETTO_COMMIT}",
                reference=(
                    "docs/test-contract.md"
                    "#45-step-00-preflight-and-analysis-tooling"
                ),
            )
        )
    except (OSError, ValueError, urllib.error.URLError) as error:
        findings.append(
            Finding(
                check="source.pinned_commit",
                status=BLOCKER,
                observed=str(error),
                requirement=f"GitHub reports Perfetto commit {PERFETTO_COMMIT}",
                reference=(
                    "docs/test-contract.md"
                    "#45-step-00-preflight-and-analysis-tooling"
                ),
            )
        )

    try:
        status, release_data = fetch_json(PERFETTO_RELEASE_API)
        assets = [
            asset
            for asset in release_data.get("assets", [])
            if asset.get("name") == ANALYSIS_ASSET_NAME
        ]
        asset = assets[0] if len(assets) == 1 else {}
        observed = {
            "http_status": status,
            "tag": release_data.get("tag_name"),
            "asset_name": asset.get("name"),
            "asset_size": asset.get("size"),
            "asset_digest": asset.get("digest"),
        }
        findings.append(
            Finding(
                check="source.analysis_asset",
                status=(
                    PASS
                    if status == 200
                    and observed.get("tag") == PERFETTO_TAG
                    and observed.get("asset_name") == ANALYSIS_ASSET_NAME
                    and observed.get("asset_size") == ANALYSIS_ASSET_SIZE
                    and observed.get("asset_digest") == ANALYSIS_ASSET_DIGEST
                    else BLOCKER
                ),
                observed=observed,
                requirement=(
                    f"Official Perfetto {PERFETTO_TAG} "
                    f"{ANALYSIS_ASSET_NAME} release asset is available"
                ),
                reference=(
                    "docs/test-contract.md"
                    "#45-step-00-preflight-and-analysis-tooling"
                ),
            )
        )
    except (OSError, ValueError, urllib.error.URLError) as error:
        findings.append(
            Finding(
                check="source.analysis_asset",
                status=BLOCKER,
                observed=str(error),
                requirement=(
                    f"Official Perfetto {PERFETTO_TAG} "
                    f"{ANALYSIS_ASSET_NAME} release asset is available"
                ),
                reference=(
                    "docs/test-contract.md"
                    "#45-step-00-preflight-and-analysis-tooling"
                ),
            )
        )

    try:
        status = http_status(PERFETTO_ARCHIVE)
        findings.append(
            Finding(
                check="source.codeload_archive",
                status=PASS if status == 200 else BLOCKER,
                observed={"http_status": status},
                requirement="Pinned codeload archive is reachable over HTTPS",
                reference=(
                    "docs/test-contract.md"
                    "#45-step-00-preflight-and-analysis-tooling"
                ),
            )
        )
    except (OSError, urllib.error.URLError) as error:
        findings.append(
            Finding(
                check="source.codeload_archive",
                status=BLOCKER,
                observed=str(error),
                requirement="Pinned codeload archive is reachable over HTTPS",
                reference=(
                    "docs/test-contract.md"
                    "#45-step-00-preflight-and-analysis-tooling"
                ),
            )
        )
    return findings


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_amd64_elf(path):
    try:
        with path.open("rb") as stream:
            header = stream.read(20)
    except OSError:
        return False
    if len(header) < 20 or header[:4] != b"\x7fELF":
        return False
    is_64_bit = header[4] == 2
    is_little_endian = header[5] == 1
    machine = int.from_bytes(header[18:20], byteorder="little")
    return is_64_bit and is_little_endian and machine == 62


def analysis_tool_version_matches(version_line):
    return bool(
        version_line
        and re.match(
            rf"^{re.escape(ANALYSIS_TOOL_VERSION)}(?=$|[\s(-])",
            version_line,
        )
    )


def check_analysis_tooling(path=None):
    tool = ANALYSIS_TOOL_PATH if path is None else Path(path)
    reference = (
        "docs/test-contract.md#45-step-00-preflight-and-analysis-tooling"
    )
    requirement = (
        "Verified Perfetto v57.2 linux-amd64 trace_processor_shell at "
        f"{ANALYSIS_TOOL_PATH}"
    )
    if not tool.is_file():
        return Finding(
            check="analysis.trace_processor_shell",
            status=BLOCKER,
            observed={"path": str(tool), "exists": False},
            requirement=requirement,
            reference=reference,
        )

    tool_stat = tool.lstat()
    regular = stat.S_ISREG(tool_stat.st_mode)
    root_owned = tool_stat.st_uid == 0 and tool_stat.st_gid == 0
    expected_mode = stat.S_IMODE(tool_stat.st_mode) == 0o755
    executable = os.access(tool, os.X_OK)
    elf_ok = is_amd64_elf(tool)
    digest = sha256_file(tool)
    digest_ok = digest == ANALYSIS_TOOL_SHA256
    version_line = None
    if regular and executable and elf_ok and digest_ok:
        try:
            proc = subprocess.run(
                [str(tool), "--version"],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=15,
                check=False,
            )
            lines = proc.stdout.strip().splitlines()
            version_line = lines[0] if lines else None
        except (OSError, subprocess.TimeoutExpired):
            version_line = None

    version_ok = analysis_tool_version_matches(version_line)
    observed = {
        "path": str(tool),
        "exists": True,
        "regular": regular,
        "executable": executable,
        "root_owned": root_owned,
        "mode_0755": expected_mode,
        "amd64_elf": elf_ok,
        "version": version_line,
        "sha256": digest,
        "expected_sha256": ANALYSIS_TOOL_SHA256,
    }
    return Finding(
        check="analysis.trace_processor_shell",
        status=(
            PASS
            if regular
            and executable
            and root_owned
            and expected_mode
            and elf_ok
            and digest_ok
            and version_ok
            else BLOCKER
        ),
        observed=observed,
        requirement=requirement,
        reference=reference,
    )


def check_local_runtime():
    findings = []
    tracefs = Path("/sys/kernel/tracing")
    mounted = tracefs.is_dir() and os.path.ismount(tracefs)
    event_count = None
    sched_switch = False
    if mounted:
        try:
            events = (tracefs / "available_events").read_text(
                encoding="utf-8", errors="replace"
            )
            event_count = len(events.splitlines())
            sched_switch = "sched:sched_switch" in events.splitlines()
        except OSError:
            event_count = None
    findings.append(
        Finding(
            check="local.tracefs",
            status=OBSERVATION if mounted else DEFERRED,
            observed={
                "mounted": mounted,
                "available_events": event_count,
                "sched_switch": sched_switch,
            },
            requirement="Tracefs and sched:sched_switch are available for Step 02",
            reference="docs/test-contract.md#42-installed-amd64-environment",
            required_by="" if mounted else "Step 02",
        )
    )

    try:
        paranoid = Path("/proc/sys/kernel/perf_event_paranoid").read_text(
            encoding="utf-8"
        ).strip()
    except OSError:
        paranoid = None
    findings.append(
        Finding(
            check="local.perf_event_paranoid",
            status=OBSERVATION if paranoid is not None else DEFERRED,
            observed=paranoid,
            requirement="Record local perf policy for Step 02",
            reference="docs/test-contract.md#42-installed-amd64-environment",
            required_by="" if paranoid is not None else "Step 02",
        )
    )
    return findings


def check_cross_build():
    findings = []
    try:
        proc = subprocess.run(
            ["dpkg", "--print-foreign-architectures"],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
        foreign_architectures = proc.stdout.strip().splitlines()
    except (FileNotFoundError, subprocess.TimeoutExpired):
        foreign_architectures = []
    arm64_configured = "arm64" in foreign_architectures
    findings.append(
        Finding(
            check="deferred.cross.arm64_foreign_architecture",
            status=OBSERVATION if arm64_configured else DEFERRED,
            observed=foreign_architectures,
            requirement="arm64 foreign architecture before Step 03 cross-build",
            reference="docs/test-contract.md#41-builder",
            required_by="" if arm64_configured else "Step 03",
        )
    )
    for command in CROSS_COMMANDS:
        path = shutil.which(command)
        findings.append(
            Finding(
                check=f"deferred.cross.command.{command}",
                status=OBSERVATION if path else DEFERRED,
                observed=path,
                requirement="arm64 cross toolchain before Step 03",
                reference="docs/test-contract.md#41-builder",
                required_by="" if path else "Step 03",
            )
        )
    return findings


def collect_findings(include_network=True):
    findings = []
    findings.extend(check_host())
    findings.extend(check_build_packages())
    findings.extend(check_build_commands())
    findings.append(check_native_compile())
    if include_network:
        findings.extend(check_source_access())
    findings.append(check_analysis_tooling())
    findings.extend(check_local_runtime())
    findings.extend(check_cross_build())
    return findings


def blockers(findings):
    return [finding for finding in findings if finding.status == BLOCKER]


def print_summary(findings, revision):
    print(f"Step 00 prerequisite probe v{PROBE_VERSION} ({revision})")
    for finding in findings:
        detail = json.dumps(finding.observed, sort_keys=True)
        print(f"{finding.status:11} {finding.check:48} {detail}")
        if finding.status in (BLOCKER, DEFERRED) and finding.required_by:
            print(f"            required_by={finding.required_by}")
    counts = {
        status: sum(1 for finding in findings if finding.status == status)
        for status in (PASS, OBSERVATION, DEFERRED, BLOCKER)
    }
    print(
        "summary "
        + " ".join(f"{status}={counts[status]}" for status in counts)
    )
    print(
        "RESULT: "
        + ("PASS (no Step 00 blockers)" if counts[BLOCKER] == 0 else "BLOCKED")
    )


def write_report(path, findings, revision):
    payload = {
        "probe": "prereq_probe.py",
        "probe_version": PROBE_VERSION,
        "repository_revision": revision,
        "generated_at_utc": subprocess.run(
            ["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"],
            text=True,
            stdout=subprocess.PIPE,
            check=False,
        ).stdout.strip(),
        "result": "pass" if not blockers(findings) else "blocked",
        "findings": [asdict(finding) for finding in findings],
    }
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(destination)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Report local Step 00 prerequisites. This command does not modify "
            "packages, policy, mounts, or repository files."
        )
    )
    parser.add_argument(
        "--output",
        metavar="PATH",
        help="write the JSON evidence report to PATH",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="print the probe version and repository revision",
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    revision = repo_revision()
    if args.version:
        print(f"prereq_probe.py {PROBE_VERSION} ({revision})")
        return 0
    findings = collect_findings()
    print_summary(findings, revision)
    if args.output:
        write_report(args.output, findings, revision)
    return 0 if not blockers(findings) else 1


if __name__ == "__main__":
    sys.exit(main())
