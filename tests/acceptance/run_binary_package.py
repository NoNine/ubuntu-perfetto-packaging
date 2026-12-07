#!/usr/bin/env python3
"""Execute binary-package acceptance cases on an installed Ubuntu host."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import pwd
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


ROOT = Path(__file__).resolve().parents[2]
BUILD_DIR = ROOT / "build"
sys.path.insert(0, str(BUILD_DIR))

import binary_package as BINARY
import packaging_common as COMMON
import source_model as MODEL


FIXTURES = ROOT / "tests" / "acceptance" / "fixtures"
DEFAULT_TRACE_PROCESSOR = (
    Path("/usr/local/bin/trace_processor_shell")
)

TARGET_DATA = {
    "amd64": {
        "build_target": "linux-amd64",
        "uname_architectures": ("x86_64", "amd64"),
        "elf_marker": "x86-64",
    },
    "arm64": {
        "build_target": "linux-arm64",
        "uname_architectures": ("aarch64", "arm64"),
        "elf_marker": "ARM aarch64",
    },
}

CASES = (
    "PKG-001",
    "PKG-002",
    "PKG-003",
    "SVC-001",
    "SVC-002",
    "CAP-001",
    "SDK-001",
    "SDK-002",
    "LIF-001",
    "LIF-002",
)

DEPENDENCIES = {
    "PKG-001": ("SRC-001",),
    "PKG-002": ("SRC-001",),
    "PKG-003": ("PKG-001",),
    "SVC-001": ("PKG-001", "PKG-002", "PKG-003"),
    "SVC-002": ("SVC-001",),
    "CAP-001": ("SVC-002",),
    "SDK-001": ("PKG-001", "PKG-002"),
    "SDK-002": ("SDK-001", "SVC-002"),
    "LIF-001": ("SVC-001", "CAP-001", "SDK-002"),
    "LIF-002": ("LIF-001",),
}

FIXTURE_FILES = (
    FIXTURES / "system-sched.textproto",
    FIXTURES / "sdk-track-event.textproto",
    FIXTURES / "sdk_worker.cc",
    FIXTURES / "scheduler_workload.py",
    FIXTURES / "analyze-system.sql",
    FIXTURES / "analyze-sdk.sql",
)

SOCKET_CONNECT_CODE = """
import socket
import sys

client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
try:
    client.connect(sys.argv[1])
except OSError as error:
    print(f"connect failed errno={error.errno}")
    raise SystemExit(1)
finally:
    client.close()
print("connect ok")
""".strip()

RUNTIME_REQUIRED = {
    "usr/bin/perfetto": 0o755,
    "usr/sbin/traced": 0o755,
    "usr/sbin/traced_probes": 0o755,
    "usr/lib/perfetto/libperfetto.so": 0o644,
    "lib/systemd/system/traced.service": 0o644,
    "lib/systemd/system/traced-probes.service": 0o644,
    "usr/lib/sysusers.d/perfetto.conf": 0o644,
    "usr/share/man/man1/perfetto.1.gz": 0o644,
    "usr/share/man/man8/traced.8.gz": 0o644,
    "usr/share/man/man8/traced_probes.8.gz": 0o644,
    "usr/share/doc/perfetto/README.Debian": 0o644,
    "usr/share/doc/perfetto/README.source": 0o644,
}

LINTIAN_WARNING_EXCEPTIONS = {
    "command-with-path-in-maintainer-script": (
        "The prerm deliberately invokes the package-owned CLI by absolute path."
    ),
    "initial-upload-closes-no-bugs": (
        "This project is a local source-package delivery, not an archive upload."
    ),
}


class BlockedError(RuntimeError):
    """A required dependency, input, or environment is unavailable."""


class CaseFailure(RuntimeError):
    """A required assertion did not hold."""


@dataclass
class CommandResult:
    command: list[str]
    returncode: int
    output: str


@dataclass
class CaseContext:
    case_id: str
    log: object
    assertions: list[dict[str, str]] = field(default_factory=list)
    artifacts: dict[str, dict[str, object]] = field(default_factory=dict)


def utc_now() -> str:
    return (
        dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def sha256(path: Path) -> str:
    return COMMON.sha256_file(path)


def bounded(text: str, limit: int = 8 * 1024 * 1024) -> str:
    encoded = text.encode("utf-8", "replace")
    if len(encoded) <= limit:
        return text
    half = limit // 2
    head = encoded[:half].decode("utf-8", "replace")
    tail = encoded[-half:].decode("utf-8", "replace")
    omitted = len(encoded) - 2 * half
    return (
        head
        + f"\n... [truncated {omitted} bytes] ...\n"
        + tail
    )


def parse_checksums(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match:
            raise CaseFailure(f"invalid checksum line in {path}: {line}")
        digest, name = match.groups()
        result[name] = digest
    return result


def parse_key_value_lines(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key] = value
    return values


def environment_identity() -> dict[str, object]:
    def command_output(command: list[str]) -> str:
        try:
            result = subprocess.run(
                command,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return "unknown"
        return result.stdout.strip() or "unknown"

    uname = os.uname()
    return {
        "os": COMMON.os_release(),
        "architecture": uname.machine,
        "kernel": uname.release,
        "systemd": command_output(["systemctl", "--version"]).splitlines()[0],
        "virtualization_container": command_output(
            ["systemd-detect-virt", "--container"]
        ),
        "virtualization_vm": command_output(["systemd-detect-virt", "--vm"]),
        "tracefs_mount": command_output(
            ["findmnt", "-n", "-o", "TARGET,SOURCE,FSTYPE", "/sys/kernel/tracing"]
        ),
        "perf_event_paranoid": command_output(
            ["cat", "/proc/sys/kernel/perf_event_paranoid"]
        ),
    }


def mode_from_text(value: str) -> int:
    bits = 0
    for offset, character in enumerate(value[-9:]):
        if character in ("r", "w", "x", "s", "t"):
            bits |= 1 << (8 - offset)
    return bits


class Runner:
    def __init__(
        self,
        *,
        target: str,
        source_dir: Path,
        package_dir: Path,
        run_root: Path,
        trace_processor: Path,
        selected_cases: list[str],
    ) -> None:
        self.target = target
        self.source_dir = source_dir.resolve()
        self.package_dir = package_dir.resolve()
        self.run_root = run_root.resolve()
        self.trace_processor = trace_processor.resolve()
        self.selected_cases = selected_cases
        try:
            self.target_data = TARGET_DATA[target]
        except KeyError as error:
            raise BlockedError(f"unsupported acceptance target: {target}") from error
        self.user = pwd.getpwuid(os.getuid()).pw_name
        self.package_inputs_dir = self.run_root / "inputs" / "packages"
        self.fixture_inputs_dir = self.run_root / "inputs" / "fixtures"
        self.results_dir = self.run_root / "results"
        self.logs_dir = self.run_root / "logs"
        self.traces_dir = self.run_root / "traces"
        self.build_artifacts_dir = self.run_root / "build"
        self.current_log = None
        self.inputs: dict[str, dict[str, object]] = {}
        self.package_copies: dict[str, Path] = {}
        self.build_report: dict[str, object] = {}
        self.packages_touched = False
        self.service_installed = False
        self.sdk_worker: Path | None = None
        self.environment = environment_identity()

    def prepare(self) -> None:
        self._validate_execution_environment()
        for directory in (
            self.package_inputs_dir,
            self.fixture_inputs_dir,
            self.results_dir,
            self.logs_dir,
            self.traces_dir,
            self.build_artifacts_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        self._stage_packages()
        self._stage_fixtures()
        self._build_input_manifest()
        (self.run_root / "input-manifest.json").write_text(
            json.dumps(self.inputs, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        (self.run_root / "environment.json").write_text(
            json.dumps(self.environment, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        self._write_repository_state()

    def _validate_execution_environment(self) -> None:
        architecture = os.uname().machine
        if architecture not in self.target_data["uname_architectures"]:
            raise BlockedError(
                f"target {self.target} must execute on "
                f"{'/'.join(self.target_data['uname_architectures'])}, "
                f"not {architecture}"
            )
        if not self.trace_processor.is_file():
            raise BlockedError(
                f"Trace Processor is unavailable: {self.trace_processor}"
            )

    def _write_repository_state(self) -> None:
        for command, name in (
            (["git", "rev-parse", "HEAD"], "git-head.txt"),
            (["git", "status", "--porcelain=v1"], "git-status.txt"),
        ):
            result = subprocess.run(
                command,
                cwd=ROOT,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=30,
                check=False,
            )
            if result.returncode != 0:
                raise CaseFailure(
                    f"cannot record repository state with {' '.join(command)}"
                )
            (self.run_root / name).write_text(
                result.stdout,
                encoding="utf-8",
            )

    def write_evidence_checksums(self) -> Path:
        checksum_path = self.run_root / "EVIDENCE-CHECKSUMS.sha256"
        entries: list[str] = []
        for path in sorted(self.run_root.rglob("*")):
            if (
                not path.is_file()
                or path.is_symlink()
                or path == checksum_path
            ):
                continue
            relative = path.relative_to(self.run_root).as_posix()
            entries.append(f"{sha256(path)}  {relative}")
        checksum_path.write_text("\n".join(entries) + "\n", encoding="utf-8")
        return checksum_path

    def _stage_packages(self) -> None:
        report_path = self.package_dir / BINARY.BUILD_REPORT_NAME
        checksums_path = self.package_dir / BINARY.CHECKSUMS_NAME
        if not report_path.is_file():
            raise BlockedError(f"build report not found: {report_path}")
        if not checksums_path.is_file():
            raise BlockedError(f"package checksum inventory not found: {checksums_path}")
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise BlockedError(f"invalid build report: {error}") from error
        if report.get("schema_version") != BINARY.REPORT_SCHEMA_VERSION:
            raise BlockedError("unsupported binary build-report schema")
        if report.get("target") != self.target_data["build_target"]:
            raise BlockedError(
                f"build report target does not match requested target: "
                f"{report.get('target')} vs {self.target}"
            )
        artifact_data = report.get("artifacts", {})
        if not isinstance(artifact_data, dict) or len(artifact_data) != 4:
            raise BlockedError("build report does not identify four artifacts")
        package_checksums = parse_checksums(checksums_path)
        if set(package_checksums) != set(artifact_data):
            raise BlockedError("binary checksum inventory does not match build report")
        for name, record in artifact_data.items():
            source_path = self.package_dir / name
            if not source_path.is_file() or source_path.is_symlink():
                raise BlockedError(f"binary artifact is missing: {source_path}")
            digest = sha256(source_path)
            if digest != package_checksums[name]:
                raise CaseFailure(f"binary checksum mismatch for {name}")
            if digest != record.get("sha256"):
                raise CaseFailure(f"build report checksum mismatch for {name}")
            destination = self.package_inputs_dir / name
            shutil.copy2(source_path, destination)
            self.package_copies[name] = destination
        for source in (report_path, checksums_path):
            destination = self.package_inputs_dir / source.name
            shutil.copy2(source, destination)
            self.package_copies[source.name] = destination
        self.build_report = report

    def _stage_fixtures(self) -> None:
        for fixture in FIXTURE_FILES:
            if not fixture.is_file():
                raise BlockedError(f"acceptance fixture is missing: {fixture}")
            shutil.copy2(fixture, self.fixture_inputs_dir / fixture.name)

    def _relative(self, path: Path) -> str:
        try:
            return str(path.relative_to(ROOT))
        except ValueError:
            return str(path)

    def _build_input_manifest(self) -> None:
        candidates: list[tuple[Path, str]] = []
        candidates.extend(
            (path, "canonical-source")
            for path in sorted(self.source_dir.iterdir())
            if path.is_file()
        )
        candidates.append((MODEL.DEFAULT_PIN_PATH, "upstream-pin"))
        candidates.extend(
            (path, "binary-package-input")
            for path in sorted(self.package_inputs_dir.iterdir())
            if path.is_file()
        )
        candidates.extend(
            (path, "acceptance-fixture")
            for path in sorted(self.fixture_inputs_dir.iterdir())
            if path.is_file()
        )
        candidates.append((self.trace_processor, "analysis-tool"))
        for path, provenance in candidates:
            if not path.is_file() or path.is_symlink():
                raise BlockedError(f"acceptance input is unavailable: {path}")
            key = self._relative(path)
            self.inputs[key] = {
                "sha256": sha256(path),
                "size": path.stat().st_size,
                "provenance": provenance,
            }

    def open_case(self, case_id: str) -> CaseContext:
        log_path = self.logs_dir / f"{case_id}.log"
        self.current_log = log_path.open("w", encoding="utf-8")
        context = CaseContext(case_id=case_id, log=self.current_log)
        self.emit(f"CASE {case_id}")
        self.emit(f"INPUT MANIFEST {self.run_root / 'input-manifest.json'}")
        return context

    def close_case(self, context: CaseContext) -> None:
        if self.current_log is not None:
            self.current_log.close()
        self.current_log = None

    def emit(self, message: str = "") -> None:
        print(message)
        if self.current_log is not None:
            self.current_log.write(message + "\n")
            self.current_log.flush()

    def assert_true(
        self,
        context: CaseContext,
        name: str,
        condition: bool,
        detail: str,
    ) -> None:
        if not condition:
            context.assertions.append(
                {"name": name, "result": "fail", "detail": detail}
            )
            self.emit(f"ASSERT {name} fail: {detail}")
            raise CaseFailure(f"{name}: {detail}")
        context.assertions.append(
            {"name": name, "result": "pass", "detail": detail}
        )
        self.emit(f"ASSERT {name} pass: {detail}")

    def record_artifact(
        self,
        context: CaseContext,
        path: Path,
        *,
        kind: str,
    ) -> None:
        if not path.is_file():
            raise CaseFailure(f"expected artifact is missing: {path}")
        key = self._relative(path)
        context.artifacts[key] = {
            "kind": kind,
            "sha256": sha256(path),
            "size": path.stat().st_size,
        }

    def command(
        self,
        command: list[str],
        *,
        check: bool = True,
        timeout: int = 300,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
    ) -> CommandResult:
        command_text = shlex.join(command)
        self.emit(f"COMMAND {command_text}")
        merged_env = os.environ.copy()
        if env:
            merged_env.update(env)
        try:
            result = subprocess.run(
                command,
                cwd=cwd,
                env=merged_env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise CaseFailure(
                f"command failed to run: {command_text}: {error}"
            ) from error
        output = bounded(result.stdout)
        if output:
            self.emit(output.rstrip())
        self.emit(f"EXIT {result.returncode}")
        if check and result.returncode != 0:
            raise CaseFailure(
                f"command returned {result.returncode}: {command_text}"
            )
        return CommandResult(command=command, returncode=result.returncode, output=output)

    def sudo(
        self,
        command: list[str],
        *,
        check: bool = True,
        timeout: int = 300,
        env: dict[str, str] | None = None,
    ) -> CommandResult:
        return self.command(
            ["sudo", "-n", *command],
            check=check,
            timeout=timeout,
            env=env,
        )

    def _dependency_error(self, case_id: str) -> str | None:
        for dependency in DEPENDENCIES[case_id]:
            path = self.results_dir / f"{dependency}.json"
            if not path.is_file():
                return f"dependency result is missing: {dependency}"
            try:
                result = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as error:
                return f"dependency result is invalid for {dependency}: {error}"
            if result.get("status") != "pass":
                return f"dependency {dependency} is {result.get('status')}, not pass"
            dependency_inputs = result.get("inputs", {})
            if not isinstance(dependency_inputs, dict):
                return f"dependency {dependency} has no input inventory"
            for path, value in dependency_inputs.items():
                current = self.inputs.get(path)
                if not isinstance(value, dict) or current is None:
                    return f"dependency {dependency} input is not bound: {path}"
                if value.get("sha256") != current.get("sha256"):
                    return f"dependency {dependency} used a different hash for {path}"
        return None

    def write_result(
        self,
        context: CaseContext,
        *,
        status: str,
        error: str | None,
    ) -> None:
        result = {
            "case_id": context.case_id,
            "status": status,
            "executed_at_utc": utc_now(),
            "target": self.target,
            "command": " ".join([sys.executable, *sys.argv]),
            "environment": self.environment,
            "dependencies": list(DEPENDENCIES[context.case_id]),
            "inputs": self.inputs,
            "assertions": context.assertions,
            "artifacts": context.artifacts,
            "error": error,
            "log": f"logs/{context.case_id}.log",
        }
        (self.results_dir / f"{context.case_id}.json").write_text(
            json.dumps(result, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def case_function(self, case_id: str) -> Callable[[CaseContext], None]:
        return {
            "PKG-001": self.run_pkg_001,
            "PKG-002": self.run_pkg_002,
            "PKG-003": self.run_pkg_003,
            "SVC-001": self.run_svc_001,
            "SVC-002": self.run_svc_002,
            "CAP-001": self.run_cap_001,
            "SDK-001": self.run_sdk_001,
            "SDK-002": self.run_sdk_002,
            "LIF-001": self.run_lif_001,
            "LIF-002": self.run_lif_002,
        }[case_id]

    def run_case(self, case_id: str) -> str:
        context = self.open_case(case_id)
        status = "fail"
        error_text: str | None = None
        try:
            dependency_error = self._dependency_error(case_id)
            if dependency_error:
                raise BlockedError(dependency_error)
            self.case_function(case_id)(context)
            status = "pass"
        except BlockedError as error:
            status = "blocked"
            error_text = str(error)
        except (
            CaseFailure,
            COMMON.PackagingError,
            OSError,
        ) as error:
            error_text = str(error)
        except Exception as error:
            error_text = f"unexpected error: {error}"
            self.emit(traceback.format_exc())
        if error_text:
            self.emit(f"ERROR {error_text}")
        self.emit(f"RESULT {case_id} {status}")
        self.write_result(context, status=status, error=error_text)
        self.close_case(context)
        return status

    def selected_deb(self, package: str) -> Path:
        for path in self.package_copies.values():
            if (
                path.name.startswith(f"{package}_")
                and path.name.endswith(f"_{self.target}.deb")
            ):
                return path
        raise BlockedError(
            f"{self.target} package artifact is missing for {package}"
        )

    @property
    def runtime_deb(self) -> Path:
        return self.selected_deb("perfetto")

    @property
    def dev_deb(self) -> Path:
        return self.selected_deb("perfetto-dev")

    def package_control(self, deb: Path) -> dict[str, str]:
        result = self.command(["dpkg-deb", "--field", str(deb)], timeout=60)
        return COMMON.parse_deb822(result.output)

    def package_entries(self, deb: Path) -> dict[str, dict[str, object]]:
        result = self.command(
            ["dpkg-deb", "--contents", str(deb)],
            timeout=120,
        )
        entries: dict[str, dict[str, object]] = {}
        for line in result.output.splitlines():
            if not line or line.startswith("drwx"):
                continue
            parts = line.split(maxsplit=5)
            if len(parts) != 6:
                raise CaseFailure(f"cannot parse package entry: {line}")
            mode_text, owner_group, size_text, _, _, raw_path = parts
            owner, group = owner_group.split("/", 1)
            path = raw_path.removeprefix("./")
            entries[path] = {
                "mode": mode_from_text(mode_text),
                "mode_text": mode_text,
                "owner": owner,
                "group": group,
                "size": int(size_text),
            }
        return entries

    def extract_deb(self, deb: Path, destination: Path) -> None:
        destination.mkdir(parents=True, exist_ok=True)
        self.command(
            ["dpkg-deb", "--extract", str(deb), str(destination)],
            timeout=120,
        )

    def run_pkg_001(self, context: CaseContext) -> None:
        runtime = self.package_entries(self.runtime_deb)
        dev = self.package_entries(self.dev_deb)
        self.assert_true(
            context,
            "runtime-required-layout",
            all(path in runtime for path in RUNTIME_REQUIRED),
            f"{len(RUNTIME_REQUIRED)} required runtime paths",
        )
        for path, expected_mode in RUNTIME_REQUIRED.items():
            entry = runtime[path]
            self.assert_true(
                context,
                f"runtime-mode-{path}",
                entry["mode"] == expected_mode
                and entry["owner"] == "root"
                and entry["group"] == "root",
                f"{entry['mode_text']} {entry['owner']}/{entry['group']}",
            )

        multiarch = self.command(
            [
                "dpkg-architecture",
                "-a",
                self.target,
                "-qDEB_HOST_MULTIARCH",
            ],
            timeout=30,
        ).output.strip()
        dev_required = {
            "usr/include/perfetto/perfetto/tracing.h": 0o644,
            "usr/include/perfetto/perfetto_build_flags.h": 0o644,
            f"usr/lib/{multiarch}/libperfetto_sdk.a": 0o644,
            f"usr/lib/{multiarch}/cmake/perfetto/perfettoConfig.cmake": 0o644,
            f"usr/lib/{multiarch}/pkgconfig/perfetto.pc": 0o644,
            "usr/share/doc/perfetto-dev/README.Debian": 0o644,
        }
        self.assert_true(
            context,
            "development-required-layout",
            all(path in dev for path in dev_required),
            f"{len(dev_required)} required development paths",
        )
        self.assert_true(
            context,
            "protobuf-schema-layout",
            any(path.startswith("usr/include/perfetto/protos/perfetto/") for path in dev),
            "generated protobuf schemas are packaged",
        )
        for path, expected_mode in dev_required.items():
            entry = dev[path]
            self.assert_true(
                context,
                f"development-mode-{path}",
                entry["mode"] == expected_mode
                and entry["owner"] == "root"
                and entry["group"] == "root",
                f"{entry['mode_text']} {entry['owner']}/{entry['group']}",
            )

        runtime_control = self.package_control(self.runtime_deb)
        self.assert_true(
            context,
            "runtime-no-conffiles",
            "Conffiles" not in runtime_control,
            "runtime package has no conffiles field",
        )
        forbidden_runtime_fragments = (
            "/etc/perfetto",
            "/var/lib/perfetto",
            "/var/log/perfetto",
            "/usr/share/perfetto",
            "trace_processor_shell",
        )
        self.assert_true(
            context,
            "runtime-no-config-or-output-paths",
            not any(
                fragment in path or path == fragment.lstrip("/")
                for path in runtime
                for fragment in forbidden_runtime_fragments
            ),
            "no package-owned capture configs, trace outputs, or analyzer",
        )
        self.assert_true(
            context,
            "runtime-no-capture-config-files",
            not any(
                path.endswith((".cfg", ".pbtxt", ".textproto"))
                for path in runtime
            ),
            "runtime ships no capture config files",
        )
        dev_forbidden = (
            "BUILD.gn",
            ".descriptor.d",
            ".pbzero.cc",
            "perfetto.h",
            "perfetto.cc",
        )
        self.assert_true(
            context,
            "development-no-build-or-amalgamated-files",
            not any(path.endswith(dev_forbidden) for path in dev),
            "development package excludes build and amalgamated SDK files",
        )

        with tempfile.TemporaryDirectory(prefix="perfetto-pkg001-") as work:
            root = Path(work)
            runtime_root = root / "runtime"
            dev_root = root / "dev"
            self.extract_deb(self.runtime_deb, runtime_root)
            self.extract_deb(self.dev_deb, dev_root)
            unit_checks = {
                "traced.service": BUILD_DIR / "package" / "debian" / "traced.service",
                "traced-probes.service": (
                    BUILD_DIR / "package" / "debian" / "traced-probes.service"
                ),
            }
            for name, expected_path in unit_checks.items():
                packaged = runtime_root / "lib/systemd/system" / name
                self.assert_true(
                    context,
                    f"unit-content-{name}",
                    packaged.read_bytes() == expected_path.read_bytes(),
                    str(expected_path.relative_to(ROOT)),
                )
            sysusers = runtime_root / "usr/lib/sysusers.d/perfetto.conf"
            sysusers_directives = [
                line.strip()
                for line in sysusers.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            ]
            self.assert_true(
                context,
                "sysusers-exact-identity",
                sysusers_directives == ["g perfetto -"],
                "exactly group perfetto with no members",
            )
            self.record_artifact(context, self.runtime_deb, kind="binary-package")
            self.record_artifact(context, self.dev_deb, kind="binary-package")

    def _all_elf_files_match_target(self, root: Path) -> list[str]:
        checked: list[str] = []
        elf_marker = str(self.target_data["elf_marker"])
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            try:
                with path.open("rb") as stream:
                    magic = stream.read(4)
            except OSError as error:
                raise CaseFailure(f"cannot read package payload {path}: {error}") from error
            if magic != b"\x7fELF":
                continue
            description = self.command(
                ["file", "--brief", str(path)],
                timeout=30,
            ).output.strip()
            checked.append(f"{path}: {description}")
            if "ELF 64-bit" not in description or elf_marker not in description:
                raise CaseFailure(
                    f"foreign or unexpected ELF architecture: {path}: {description}"
                )
        return checked

    def _archive_objects_match_target(
        self,
        archive: Path,
        work: Path,
    ) -> list[str]:
        members = [
            line
            for line in self.command(
                ["ar", "t", str(archive)],
                timeout=60,
            ).output.splitlines()
            if line
        ]
        if not members:
            raise CaseFailure(f"static archive has no members: {archive}")
        destination = work / "archive"
        destination.mkdir()
        self.command(["ar", "x", str(archive)], cwd=destination, timeout=120)
        checked: list[str] = []
        elf_marker = str(self.target_data["elf_marker"])
        for member in members:
            path = destination / member
            if not path.is_file():
                raise CaseFailure(f"static archive member was not extracted: {member}")
            description = self.command(
                ["file", "--brief", str(path)],
                timeout=30,
            ).output.strip()
            checked.append(f"{member}: {description}")
            if "ELF 64-bit" not in description or elf_marker not in description:
                raise CaseFailure(
                    f"foreign static-library object: {member}: {description}"
                )
        return checked

    def run_pkg_002(self, context: CaseContext) -> None:
        runtime_control = self.package_control(self.runtime_deb)
        dev_control = self.package_control(self.dev_deb)
        version = str(self.build_report["debian"]["version"])
        for package, control in (
            ("perfetto", runtime_control),
            ("perfetto-dev", dev_control),
        ):
            self.assert_true(
                context,
                f"{package}-identity",
                control.get("Package") == package
                and control.get("Version") == version
                and control.get("Architecture") == self.target,
                f"{control.get('Package')} {control.get('Version')} "
                f"{control.get('Architecture')}",
            )
        self.assert_true(
            context,
            "runtime-dependencies",
            "systemd" in runtime_control.get("Depends", ""),
            runtime_control.get("Depends", ""),
        )
        self.assert_true(
            context,
            "development-dependencies",
            "zlib1g-dev" in dev_control.get("Depends", ""),
            dev_control.get("Depends", ""),
        )
        self.command(
            [
                "apt-get",
                "--simulate",
                "--no-install-recommends",
                "install",
                str(self.runtime_deb),
                str(self.dev_deb),
            ],
            timeout=300,
        )
        self.assert_true(
            context,
            "dependency-resolution",
            True,
            "apt simulation resolved the exact package pair",
        )

        with tempfile.TemporaryDirectory(prefix="perfetto-pkg002-") as work:
            root = Path(work)
            runtime_root = root / "runtime"
            dev_root = root / "dev"
            self.extract_deb(self.runtime_deb, runtime_root)
            self.extract_deb(self.dev_deb, dev_root)
            elf_details = [
                *self._all_elf_files_match_target(runtime_root),
                *self._all_elf_files_match_target(dev_root),
            ]
            self.assert_true(
                context,
                "elf-architecture",
                bool(elf_details),
                f"{len(elf_details)} ELF files are {self.target}",
            )
            multiarch = self.command(
                [
                    "dpkg-architecture",
                    "-a",
                    self.target,
                    "-qDEB_HOST_MULTIARCH",
                ],
                timeout=30,
            ).output.strip()
            archive = dev_root / f"usr/lib/{multiarch}/libperfetto_sdk.a"
            archive_details = self._archive_objects_match_target(archive, root)
            self.assert_true(
                context,
                "static-library-architecture",
                bool(archive_details),
                f"{len(archive_details)} archive members are {self.target}",
            )
            dynamic = self.command(
                ["readelf", "-d", str(runtime_root / "usr/lib/perfetto/libperfetto.so")],
                timeout=60,
            ).output
            self.assert_true(
                context,
                "private-library-rpath",
                "Library runpath: [/usr/lib/perfetto]"
                in dynamic
                or "Library rpath: [/usr/lib/perfetto]" in dynamic,
                "/usr/lib/perfetto",
            )
            library_path = str(runtime_root / "usr/lib/perfetto")
            for command_name in ("perfetto", "traced", "traced_probes"):
                command_path = (
                    runtime_root / "usr/bin" / command_name
                    if command_name == "perfetto"
                    else runtime_root / "usr/sbin" / command_name
                )
                result = self.command(
                    [str(command_path), "--version"],
                    timeout=30,
                    env={"LD_LIBRARY_PATH": library_path},
                )
                self.assert_true(
                    context,
                    f"version-{command_name}",
                    f"Perfetto v{self.build_report['pin']['upstream_version']}" in result.output,
                    result.output.strip(),
                )
            self.assert_true(
                context,
                "pin-identity",
                self.build_report["pin"]["tag"] == "v57.2"
                and self.build_report["pin"]["commit"]
                == "da1d152cff27890903d158fe96751de3aab883cc",
                f"v57.2 {self.build_report['pin']['commit']}",
            )

    def _lintian_tags(self, output: str) -> tuple[list[str], list[str]]:
        errors: list[str] = []
        warnings: list[str] = []
        for line in output.splitlines():
            if line.startswith("E: "):
                errors.append(line)
            elif line.startswith("W: "):
                warnings.append(line)
        return errors, warnings

    def _lintian_tag_name(self, line: str) -> str:
        parts = line[3:].split()
        return parts[1] if len(parts) > 1 else ""

    def run_pkg_003(self, context: CaseContext) -> None:
        lintian = self.command(
            [
                "lintian",
                "--fail-on",
                "error",
                "--display-info",
                "--no-tag-display-limit",
                str(self.runtime_deb),
                str(self.dev_deb),
            ],
            check=False,
            timeout=600,
        )
        errors, warnings = self._lintian_tags(lintian.output)
        unexplained = [
            line
            for line in warnings
            if self._lintian_tag_name(line) not in LINTIAN_WARNING_EXCEPTIONS
        ]
        self.assert_true(
            context,
            "lintian-errors",
            not errors and lintian.returncode == 0,
            f"{len(errors)} errors",
        )
        self.assert_true(
            context,
            "lintian-warnings",
            not unexplained,
            (
                f"{len(warnings)} warnings, {len(unexplained)} unexplained"
                if warnings
                else "no warnings"
            ),
        )
        for line in warnings:
            tag = self._lintian_tag_name(line)
            self.emit(
                f"LINTIAN EXCEPTION {tag}: {LINTIAN_WARNING_EXCEPTIONS.get(tag, '')}"
            )

        with tempfile.TemporaryDirectory(prefix="perfetto-pkg003-") as work:
            root = Path(work)
            runtime_root = root / "runtime"
            overlay_upper = root / "overlay-upper"
            overlay_work = root / "overlay-work"
            overlay_upper.mkdir()
            overlay_work.mkdir()
            self.extract_deb(self.runtime_deb, runtime_root)
            # Expose the exact ExecStart binaries at their absolute paths in a
            # private mount namespace, without installing or changing the host.
            verify_script = """
set -e
mount --make-rprivate /
mount -t overlay overlay \
  -o "lowerdir=/usr/sbin,upperdir=$1/overlay-upper,workdir=$1/overlay-work" \
  /usr/sbin
/bin/cp "$1/runtime/usr/sbin/traced" /usr/sbin/traced
/bin/cp "$1/runtime/usr/sbin/traced_probes" /usr/sbin/traced_probes
/bin/chmod 0755 /usr/sbin/traced /usr/sbin/traced_probes
exec /usr/bin/systemd-analyze verify \
  "$1/runtime/lib/systemd/system/traced.service" \
  "$1/runtime/lib/systemd/system/traced-probes.service"
""".strip()
            try:
                verify = self.sudo(
                    [
                        "unshare",
                        "--mount",
                        "/bin/bash",
                        "-c",
                        verify_script,
                        "perfetto-systemd-verify",
                        str(root),
                    ],
                    timeout=120,
                )
            finally:
                self.sudo(
                    ["rm", "-rf", str(overlay_upper), str(overlay_work)],
                    check=False,
                    timeout=60,
                )
            self.assert_true(
                context,
                "systemd-unit-syntax",
                "traced.service" not in verify.output
                or not any(
                    line.startswith("traced.service:")
                    or line.startswith("traced-probes.service:")
                    for line in verify.output.splitlines()
                ),
                "both package-owned units accepted by systemd-analyze",
            )
            expected_units = {
                runtime_root / "lib/systemd/system/traced.service": (
                    BUILD_DIR / "package" / "debian" / "traced.service"
                ),
                runtime_root / "lib/systemd/system/traced-probes.service": (
                    BUILD_DIR / "package" / "debian" / "traced-probes.service"
                ),
            }
            self.assert_true(
                context,
                "unit-exact-contract",
                all(
                    path.read_bytes() == expected.read_bytes()
                    for path, expected in expected_units.items()
                ),
                "both units match the packaging contract",
            )
            for path in expected_units:
                text = path.read_text(encoding="utf-8")
                self.assert_true(
                    context,
                    f"restart-policy-{path.name}",
                    "Restart=on-failure" in text and "RestartSec=2s" in text,
                    "on-failure with 2s delay",
                )
            self.record_artifact(context, self.runtime_deb, kind="binary-package")
            self.record_artifact(context, self.dev_deb, kind="binary-package")

    def package_status(self, package: str) -> str:
        result = self.command(
            [
                "dpkg-query",
                "-W",
                "-f=${db:Status-Status}",
                package,
            ],
            check=False,
            timeout=30,
        )
        if result.returncode != 0:
            return "not-installed"
        return result.output.strip()

    def wait_for(
        self,
        context: CaseContext,
        name: str,
        predicate: Callable[[], tuple[bool, str]],
        *,
        timeout: float = 30.0,
    ) -> None:
        deadline = time.monotonic() + timeout
        last_detail = "not ready"
        while time.monotonic() < deadline:
            ready, last_detail = predicate()
            if ready:
                self.assert_true(context, name, True, last_detail)
                return
            time.sleep(0.25)
        self.assert_true(context, name, False, last_detail)

    def service_active(self, unit: str) -> bool:
        result = self.command(
            ["systemctl", "is-active", "--quiet", unit],
            check=False,
            timeout=30,
        )
        return result.returncode == 0

    def query_service(self) -> CommandResult:
        return self.sudo(
            ["/usr/bin/perfetto", "--query"],
            check=False,
            timeout=30,
        )

    def wait_for_socket(self, context: CaseContext, path: Path) -> None:
        self.wait_for(
            context,
            f"ready-{path.name}",
            lambda: (path.exists(), str(path)),
        )

    def wait_for_active(self, context: CaseContext, unit: str) -> None:
        self.wait_for(
            context,
            f"active-{unit}",
            lambda: (
                self.service_active(unit),
                "active" if self.service_active(unit) else "inactive",
            ),
        )

    def ensure_query_ready(self, context: CaseContext) -> str:
        result = self.query_service()
        self.assert_true(
            context,
            "producer-registration",
            result.returncode == 0 and "linux.ftrace" in result.output,
            "linux.ftrace registered by perfetto.traced_probes",
        )
        match = re.search(r"Tracing sessions:\s+(\d+)", result.output)
        self.assert_true(
            context,
            "zero-active-sessions",
            match is not None and int(match.group(1)) == 0,
            match.group(1) if match else "session count missing",
        )
        return result.output

    def ensure_clean_package_state(self, context: CaseContext) -> None:
        self.sudo(["true"], timeout=30)
        runtime_status = self.package_status("perfetto")
        dev_status = self.package_status("perfetto-dev")
        self.emit(f"PRIOR perfetto={runtime_status} perfetto-dev={dev_status}")
        if runtime_status != "not-installed" or dev_status != "not-installed":
            self.sudo(
                ["dpkg", "--purge", "perfetto-dev", "perfetto"],
                timeout=300,
            )
        runtime_status = self.package_status("perfetto")
        dev_status = self.package_status("perfetto-dev")
        group = self.command(
            ["getent", "group", "perfetto"],
            check=False,
            timeout=30,
        )
        self.assert_true(
            context,
            "clean-install-state",
            runtime_status == "not-installed"
            and dev_status == "not-installed"
            and group.returncode != 0,
            "packages and perfetto group absent before exact install",
        )

    def install_exact_packages(self, context: CaseContext) -> None:
        self.packages_touched = True
        self.sudo(
            [
                "dpkg",
                "--install",
                str(self.runtime_deb),
                str(self.dev_deb),
            ],
            timeout=900,
        )
        self.service_installed = True
        self.assert_true(
            context,
            "installed-versions",
            self.package_status("perfetto") == "installed"
            and self.package_status("perfetto-dev") == "installed",
            "both exact packages installed",
        )
        for unit in ("traced.service", "traced-probes.service"):
            active = self.command(
                ["systemctl", "is-active", unit],
                check=False,
                timeout=30,
            )
            enabled = self.command(
                ["systemctl", "is-enabled", unit],
                check=False,
                timeout=30,
            )
            self.assert_true(
                context,
                f"initial-inactive-{unit}",
                active.returncode != 0,
                active.output.strip() or "inactive",
            )
            self.assert_true(
                context,
                f"initial-disabled-{unit}",
                enabled.returncode != 0 and "disabled" in enabled.output,
                enabled.output.strip() or "disabled",
            )

    def start_services(self, context: CaseContext) -> None:
        self.sudo(["systemctl", "daemon-reload"], timeout=60)
        self.sudo(
            ["systemctl", "enable", "--now", "traced.service"],
            timeout=120,
        )
        self.wait_for_active(context, "traced.service")
        self.wait_for_socket(
            context,
            Path("/run/perfetto/traced-consumer.sock"),
        )
        self.sudo(
            ["systemctl", "enable", "--now", "traced-probes.service"],
            timeout=120,
        )
        self.wait_for_active(context, "traced-probes.service")
        self.ensure_query_ready(context)

    def run_svc_001(self, context: CaseContext) -> None:
        self.ensure_clean_package_state(context)
        self.install_exact_packages(context)
        self.start_services(context)

        self.sudo(
            ["systemctl", "stop", "traced-probes.service"],
            timeout=120,
        )
        self.assert_true(
            context,
            "ordered-stop-probes-first",
            not self.service_active("traced-probes.service")
            and self.service_active("traced.service"),
            "probes inactive while broker remains active",
        )
        self.sudo(
            ["systemctl", "stop", "traced.service"],
            timeout=120,
        )
        self.assert_true(
            context,
            "ordered-stop-broker-last",
            not self.service_active("traced.service"),
            "broker inactive after probes",
        )

        self.sudo(["systemctl", "start", "traced.service"], timeout=120)
        self.wait_for_active(context, "traced.service")
        self.wait_for_socket(
            context,
            Path("/run/perfetto/traced-consumer.sock"),
        )
        self.assert_true(
            context,
            "broker-before-probes",
            not self.service_active("traced-probes.service"),
            "probes remain inactive until explicitly started",
        )
        self.sudo(
            ["systemctl", "start", "traced-probes.service"],
            timeout=120,
        )
        self.wait_for_active(context, "traced-probes.service")
        self.ensure_query_ready(context)
        time.sleep(3.0)
        stability = self.systemctl_show("traced.service")
        probes_stability = self.systemctl_show("traced-probes.service")
        self.assert_true(
            context,
            "service-stability",
            self.service_active("traced.service")
            and self.service_active("traced-probes.service")
            and stability.get("NRestarts") == "0"
            and probes_stability.get("NRestarts") == "0",
            "both active with zero automatic restarts after three seconds",
        )

    def systemctl_show(self, unit: str) -> dict[str, str]:
        result = self.command(
            [
                "systemctl",
                "show",
                unit,
                "-p",
                "ActiveState,SubState,User,Group,DynamicUser,"
                "SupplementaryGroups,RuntimeDirectory,RuntimeDirectoryMode,"
                "NoNewPrivileges,PrivateTmp,PrivateDevices,PrivateNetwork,"
                "ProtectHome,ProtectSystem,RestrictAddressFamilies,"
                "SystemCallArchitectures,Restart,RestartUSec,MainPID,"
                "NRestarts",
            ],
            timeout=60,
        )
        return parse_key_value_lines(result.output)

    def process_uid(self, pid: str) -> int:
        status_path = Path("/proc") / pid / "status"
        if not status_path.is_file():
            raise CaseFailure(f"service main process is unavailable: {pid}")
        for line in status_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("Uid:"):
                return int(line.split()[1])
        raise CaseFailure(f"process UID is missing for pid {pid}")

    def socket_stat(self, path: Path) -> tuple[int, str, str]:
        result = self.command(
            ["stat", "-L", "-c", "%a %U %G", str(path)],
            timeout=30,
        )
        mode, owner, group = result.output.strip().split()
        return int(mode, 8), owner, group

    def run_svc_002(self, context: CaseContext) -> None:
        traced = self.systemctl_show("traced.service")
        probes = self.systemctl_show("traced-probes.service")
        self.assert_true(
            context,
            "traced-dynamic-user",
            traced.get("DynamicUser") == "yes"
            and self.process_uid(traced["MainPID"]) != 0,
            f"DynamicUser=yes uid={self.process_uid(traced['MainPID'])}",
        )
        self.assert_true(
            context,
            "probes-root-user",
            probes.get("User") == "root"
            and probes.get("Group") == "root"
            and self.process_uid(probes["MainPID"]) == 0,
            "root:root uid=0",
        )
        expected_traced = {
            "NoNewPrivileges": "yes",
            # DynamicUser=yes implies these stricter effective values.
            "PrivateTmp": "yes",
            "PrivateDevices": "yes",
            "PrivateNetwork": "yes",
            "ProtectHome": "yes",
            "ProtectSystem": "strict",
            "RestrictAddressFamilies": "AF_UNIX",
            "SystemCallArchitectures": "native",
            "Restart": "on-failure",
            "RestartUSec": "2s",
            "SupplementaryGroups": "perfetto",
            "RuntimeDirectory": "perfetto",
            "RuntimeDirectoryMode": "0755",
        }
        expected_probes = {
            "PrivateTmp": "yes",
            "ProtectHome": "yes",
            "Restart": "on-failure",
            "RestartUSec": "2s",
        }
        for key, value in expected_traced.items():
            self.assert_true(
                context,
                f"traced-property-{key}",
                traced.get(key) == value,
                f"{key}={traced.get(key)}",
            )
        for key, value in expected_probes.items():
            self.assert_true(
                context,
                f"probes-property-{key}",
                probes.get(key) == value,
                f"{key}={probes.get(key)}",
            )

        consumer_path = Path("/run/perfetto/traced-consumer.sock")
        producer_path = Path("/run/perfetto/traced-producer.sock")
        consumer_mode, consumer_owner, consumer_group = self.socket_stat(
            consumer_path
        )
        producer_mode, producer_owner, producer_group = self.socket_stat(
            producer_path
        )
        self.assert_true(
            context,
            "consumer-socket-policy",
            consumer_mode == 0o660
            and consumer_group == "perfetto"
            and consumer_owner != "root",
            f"{consumer_mode:04o} {consumer_owner}:{consumer_group}",
        )
        self.assert_true(
            context,
            "producer-socket-policy",
            producer_mode == 0o666 and producer_owner != "root",
            f"{producer_mode:04o} {producer_owner}:{producer_group}",
        )

        producer_connect = self.sudo(
            [
                "runuser",
                "-u",
                "nobody",
                "--",
                sys.executable,
                "-c",
                SOCKET_CONNECT_CODE,
                str(producer_path),
            ],
            check=False,
            timeout=30,
        )
        self.assert_true(
            context,
            "producer-unprivileged-connect",
            producer_connect.returncode == 0,
            producer_connect.output.strip(),
        )
        consumer_denied = self.sudo(
            [
                "runuser",
                "-u",
                "nobody",
                "--",
                sys.executable,
                "-c",
                SOCKET_CONNECT_CODE,
                str(consumer_path),
            ],
            check=False,
            timeout=30,
        )
        self.assert_true(
            context,
            "consumer-unprivileged-denied",
            consumer_denied.returncode != 0 and "errno=13" in consumer_denied.output,
            consumer_denied.output.strip(),
        )
        consumer_allowed = self.sudo(
            [
                "runuser",
                "-u",
                "nobody",
                "-g",
                "perfetto",
                "--",
                sys.executable,
                "-c",
                SOCKET_CONNECT_CODE,
                str(consumer_path),
            ],
            check=False,
            timeout=30,
        )
        self.assert_true(
            context,
            "consumer-group-allowed",
            consumer_allowed.returncode == 0,
            consumer_allowed.output.strip(),
        )
        unauthorized_query = self.sudo(
            [
                "runuser",
                "-u",
                "nobody",
                "--",
                "/usr/bin/perfetto",
                "--query",
            ],
            check=False,
            timeout=30,
        )
        self.assert_true(
            context,
            "consumer-cli-unauthorized",
            unauthorized_query.returncode != 0,
            f"exit {unauthorized_query.returncode}",
        )
        authorized_query = self.sudo(
            [
                "runuser",
                "-u",
                "nobody",
                "-g",
                "perfetto",
                "--",
                "/usr/bin/perfetto",
                "--query",
            ],
            check=False,
            timeout=30,
        )
        self.assert_true(
            context,
            "consumer-cli-authorized",
            authorized_query.returncode == 0
            and "linux.ftrace" in authorized_query.output,
            "group access lists linux.ftrace",
        )

        tracefs = Path("/sys/kernel/tracing/available_events")
        root_tracefs = self.sudo(["test", "-r", str(tracefs)], check=False, timeout=30)
        user_tracefs = self.sudo(
            ["runuser", "-u", "nobody", "--", "test", "-r", str(tracefs)],
            check=False,
            timeout=30,
        )
        self.assert_true(
            context,
            "tracefs-access-boundary",
            root_tracefs.returncode == 0 and user_tracefs.returncode != 0,
            "root probes can read tracefs; ordinary user cannot",
        )
        paranoid_before = Path("/proc/sys/kernel/perf_event_paranoid").read_text(
            encoding="utf-8"
        ).strip()
        self.assert_true(
            context,
            "perf-event-paranoid-before",
            paranoid_before == "2",
            paranoid_before,
        )
        group = self.command(["getent", "group", "perfetto"], timeout=30)
        self.assert_true(
            context,
            "group-has-no-granted-members",
            group.output.rstrip().endswith(":"),
            group.output.strip(),
        )
        paranoid_after = Path("/proc/sys/kernel/perf_event_paranoid").read_text(
            encoding="utf-8"
        ).strip()
        self.assert_true(
            context,
            "perf-event-paranoid-after",
            paranoid_after == "2",
            paranoid_after,
        )

    def capture_command(self, config: Path, trace: Path) -> list[str]:
        return [
            "sudo",
            "-n",
            "runuser",
            "-u",
            self.user,
            "-g",
            self.user,
            "--supp-group",
            "perfetto",
            "--",
            "/bin/sh",
            "-c",
            'umask 007; exec /usr/bin/perfetto --txt --config "$1" --out "$2"',
            "perfetto-acceptance-capture",
            str(config),
            str(trace),
        ]

    def start_capture(
        self,
        config: Path,
        trace: Path,
    ) -> subprocess.Popen[str]:
        if trace.exists():
            raise CaseFailure(f"trace output already exists: {trace}")
        self.emit(f"START CAPTURE {shlex.join(self.capture_command(config, trace))}")
        return subprocess.Popen(
            self.capture_command(config, trace),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )

    def wait_capture_started(
        self,
        context: CaseContext,
        process: subprocess.Popen[str],
    ) -> None:
        def ready() -> tuple[bool, str]:
            if process.poll() is not None:
                return False, f"capture exited early: {process.returncode}"
            query = self.query_service()
            match = re.search(r"Tracing sessions:\s+(\d+)", query.output)
            if match and int(match.group(1)) > 0:
                return True, f"{match.group(1)} active session"
            return False, "tracing session not active"

        self.wait_for(
            context,
            "capture-session-active",
            ready,
            timeout=15.0,
        )

    def finish_capture(
        self,
        context: CaseContext,
        process: subprocess.Popen[str],
        trace: Path,
    ) -> None:
        try:
            output, _ = process.communicate(timeout=30)
        except subprocess.TimeoutExpired as error:
            process.terminate()
            raise CaseFailure("capture command did not finish") from error
        if output:
            self.emit(bounded(output).rstrip())
        self.emit(f"EXIT {process.returncode}")
        self.assert_true(
            context,
            "capture-command",
            process.returncode == 0,
            f"exit {process.returncode}",
        )
        self.assert_true(
            context,
            "trace-file",
            trace.is_file() and not trace.is_symlink() and trace.stat().st_size > 0,
            f"{trace.stat().st_size if trace.exists() else 0} bytes",
        )
        self.record_artifact(context, trace, kind="trace")

    def parse_query_result(self, output: str) -> dict[str, str]:
        lines = output.splitlines()
        header_index = next(
            (
                index
                for index, line in enumerate(lines)
                if line.lstrip().startswith('"trace_kind"')
                or line.lstrip().startswith("trace_kind,")
            ),
            None,
        )
        if header_index is None:
            raise CaseFailure("Trace Processor query produced no header row")
        rows = list(csv.reader(lines[header_index:]))
        if len(rows) < 2 or len(rows[0]) != len(rows[1]):
            raise CaseFailure("Trace Processor query produced no data row")
        return dict(zip(rows[0], rows[1]))

    def analyze_trace(
        self,
        context: CaseContext,
        trace: Path,
        sql: Path,
    ) -> dict[str, str]:
        result = self.command(
            [
                str(self.trace_processor),
                "query",
                "--wide",
                "--query-file",
                str(sql),
                str(trace),
            ],
            timeout=300,
        )
        values = self.parse_query_result(result.output)
        context.artifacts[self._relative(trace)] = {
            "kind": "trace",
            "sha256": sha256(trace),
            "size": trace.stat().st_size,
            "analysis": values,
        }
        return values

    def assert_lossless(
        self,
        context: CaseContext,
        values: dict[str, str],
    ) -> None:
        self.assert_true(
            context,
            "zero-nonzero-data-loss",
            int(values["nonzero_data_loss_rows"]) == 0,
            f"nonzero rows={values['nonzero_data_loss_rows']} "
            f"total={values['data_loss_total']}",
        )
        self.assert_true(
            context,
            "ftrace-setup-errors",
            int(values["ftrace_setup_errors"]) == 0,
            values["ftrace_setup_errors"],
        )

    def run_cap_001(self, context: CaseContext) -> None:
        self.ensure_query_ready(context)
        config = self.fixture_inputs_dir / "system-sched.textproto"
        trace = self.traces_dir / "system.pftrace"
        process = self.start_capture(config, trace)
        self.wait_capture_started(context, process)
        workload = self.command(
            [sys.executable, str(self.fixture_inputs_dir / "scheduler_workload.py")],
            timeout=15,
        )
        self.assert_true(
            context,
            "bounded-scheduler-workload",
            workload.returncode == 0,
            "two seconds of bounded yield activity",
        )
        self.finish_capture(context, process, trace)
        values = self.analyze_trace(
            context,
            trace,
            self.fixture_inputs_dir / "analyze-system.sql",
        )
        self.assert_true(
            context,
            "scheduler-evidence",
            int(values["sched_slice_rows"]) > 0,
            f"{values['sched_slice_rows']} scheduler slices",
        )
        self.assert_lossless(context, values)
        self.ensure_query_ready(context)

    def run_sdk_001(self, context: CaseContext) -> None:
        cflags = self.command(["pkg-config", "--cflags", "perfetto"], timeout=30)
        libraries = self.command(
            ["pkg-config", "--static", "--libs", "perfetto"],
            timeout=30,
        )
        version = self.command(
            ["pkg-config", "--modversion", "perfetto"],
            timeout=30,
        )
        self.assert_true(
            context,
            "installed-sdk-metadata",
            version.output.strip() == "57.2"
            and "/usr/include/perfetto" in cflags.output
            and "-fno-rtti" in cflags.output,
            f"version={version.output.strip()} cflags={cflags.output.strip()}",
        )
        build_dir = self.build_artifacts_dir / "sdk"
        build_dir.mkdir(parents=True, exist_ok=True)
        worker = build_dir / "perfetto_sdk_smoke"
        command = [
            "g++",
            "-std=c++17",
            "-DNDEBUG",
            *shlex.split(cflags.output),
            str(self.fixture_inputs_dir / "sdk_worker.cc"),
            "-o",
            str(worker),
            *shlex.split(libraries.output),
        ]
        self.command(command, timeout=300, cwd=build_dir)
        self.assert_true(
            context,
            "installed-only-sdk-build",
            worker.is_file()
            and not any(str(ROOT) in token for token in command if token.startswith("-I")),
            "compiled from installed pkg-config metadata",
        )
        self.sdk_worker = worker
        self.record_artifact(context, worker, kind="sdk-worker")

    def run_sdk_002(self, context: CaseContext) -> None:
        if self.sdk_worker is None or not self.sdk_worker.is_file():
            raise BlockedError("SDK worker is unavailable from SDK-001")
        config = self.fixture_inputs_dir / "sdk-track-event.textproto"
        trace = self.traces_dir / "sdk.pftrace"
        self.emit(f"START WORKER {self.sdk_worker}")
        worker = subprocess.Popen(
            [str(self.sdk_worker)],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        capture = None
        try:
            self.wait_for(
                context,
                "sdk-producer-registered",
                lambda: (
                    worker.poll() is None and "track_event" in self.query_service().output,
                    "track_event producer registered",
                ),
                timeout=15.0,
            )
            capture = self.start_capture(config, trace)
            self.wait_capture_started(context, capture)
            try:
                worker_output, _ = worker.communicate(timeout=15)
            except subprocess.TimeoutExpired as error:
                worker.terminate()
                raise CaseFailure("SDK worker did not finish") from error
            if worker_output:
                self.emit(bounded(worker_output).rstrip())
            self.emit(f"WORKER EXIT {worker.returncode}")
            self.assert_true(
                context,
                "sdk-worker-exit",
                worker.returncode == 0,
                f"exit {worker.returncode}",
            )
            self.finish_capture(context, capture, trace)
        finally:
            if worker.poll() is None:
                worker.terminate()
            if capture is not None and capture.poll() is None:
                capture.terminate()
        values = self.analyze_trace(
            context,
            trace,
            self.fixture_inputs_dir / "analyze-sdk.sql",
        )
        self.assert_true(
            context,
            "sdk-slice",
            int(values["sdk_slice_rows"]) == 1,
            f"{values['sdk_slice_rows']} sdk_smoke_slice rows",
        )
        self.assert_true(
            context,
            "sdk-counter",
            int(values["sdk_counter_rows"]) == 1,
            f"{values['sdk_counter_rows']} sdk_smoke_counter rows",
        )
        self.assert_lossless(context, values)
        self.ensure_query_ready(context)

    def artifact_state(self, paths: list[Path]) -> dict[str, dict[str, object]]:
        state: dict[str, dict[str, object]] = {}
        for path in paths:
            if not path.is_file() or path.is_symlink():
                raise CaseFailure(f"operator artifact is missing: {path}")
            file_stat = path.stat()
            state[str(path)] = {
                "sha256": sha256(path),
                "size": file_stat.st_size,
                "mode": stat.S_IMODE(file_stat.st_mode),
            }
        return state

    def assert_artifacts_unchanged(
        self,
        context: CaseContext,
        before: dict[str, dict[str, object]],
        name: str,
    ) -> None:
        after = self.artifact_state([Path(path) for path in before])
        self.assert_true(
            context,
            name,
            before == after,
            f"{len(before)} operator traces retain content, mode, and path",
        )

    def remove_packages(self, *, purge: bool) -> None:
        action = "--purge" if purge else "--remove"
        self.sudo(
            ["dpkg", action, "perfetto", "perfetto-dev"],
            timeout=300,
        )

    def journal_stop_order(self, since: str) -> str:
        result = self.sudo(
            [
                "journalctl",
                "--since",
                since,
                "--no-pager",
                "-o",
                "short-iso",
                "-u",
                "traced-probes.service",
                "-u",
                "traced.service",
            ],
            timeout=60,
        )
        return result.output

    def run_lif_001(self, context: CaseContext) -> None:
        self.ensure_query_ready(context)
        artifacts = [
            self.traces_dir / "system.pftrace",
            self.traces_dir / "sdk.pftrace",
        ]
        before = self.artifact_state(artifacts)
        since = f"@{int(time.time())}"
        self.remove_packages(purge=False)
        journal = self.journal_stop_order(since)
        probes_positions = [
            journal.find("Perfetto data sources"),
            journal.find("traced-probes.service"),
        ]
        traced_positions = [
            journal.find("Perfetto tracing service"),
            journal.find("traced.service"),
        ]
        self.assert_true(
            context,
            "journal-stop-records",
            any(position >= 0 for position in probes_positions)
            and any(position >= 0 for position in traced_positions),
            "journal contains stop records for both units",
        )
        probes_position = min(position for position in probes_positions if position >= 0)
        traced_position = min(position for position in traced_positions if position >= 0)
        self.assert_true(
            context,
            "remove-stops-probes-before-broker",
            probes_position < traced_position,
            "journal records probes stop before broker stop",
        )
        self.assert_true(
            context,
            "remove-package-state",
            self.package_status("perfetto") == "config-files"
            and self.package_status("perfetto-dev") == "not-installed",
            "runtime config state remains; conffile-free development package is gone",
        )
        self.assert_true(
            context,
            "remove-binaries-and-units",
            not Path("/usr/bin/perfetto").exists()
            and not Path("/usr/sbin/traced").exists()
            and not Path("/usr/sbin/traced_probes").exists()
            and not Path("/lib/systemd/system/traced.service").exists()
            and not Path("/lib/systemd/system/traced-probes.service").exists(),
            "package executables and units removed",
        )
        group = self.command(
            ["getent", "group", "perfetto"],
            check=False,
            timeout=30,
        )
        self.assert_true(
            context,
            "remove-retains-group",
            group.returncode == 0,
            group.output.strip(),
        )
        self.assert_artifacts_unchanged(
            context,
            before,
            "remove-retains-operator-artifacts",
        )
        self.service_installed = False

    def run_lif_002(self, context: CaseContext) -> None:
        artifacts = [
            self.traces_dir / "system.pftrace",
            self.traces_dir / "sdk.pftrace",
        ]
        before = self.artifact_state(artifacts)
        self.remove_packages(purge=True)
        self.assert_true(
            context,
            "purge-package-state",
            self.package_status("perfetto") == "not-installed"
            and self.package_status("perfetto-dev") == "not-installed"
            and not list(Path("/var/lib/dpkg/info").glob("perfetto.*"))
            and not list(Path("/var/lib/dpkg/info").glob("perfetto-dev.*")),
            "remaining package state removed",
        )
        group = self.command(
            ["getent", "group", "perfetto"],
            check=False,
            timeout=30,
        )
        self.assert_true(
            context,
            "purge-removes-group",
            group.returncode != 0,
            "perfetto group absent",
        )
        self.assert_artifacts_unchanged(
            context,
            before,
            "purge-retains-operator-artifacts",
        )
        self.assert_true(
            context,
            "purge-removes-runtime-state",
            not Path("/run/perfetto").exists(),
            "/run/perfetto absent",
        )
        self.packages_touched = False

    def cleanup_after_failure(self) -> None:
        if not self.packages_touched:
            return
        with (self.logs_dir / "failure-cleanup.log").open(
            "w", encoding="utf-8"
        ) as cleanup_log:
            previous = self.current_log
            self.current_log = cleanup_log
            self.emit("CLEANUP purging packages after failed campaign")
            for command in (
                [
                    "sudo",
                    "-n",
                    "systemctl",
                    "stop",
                    "traced-probes.service",
                    "traced.service",
                ],
                ["sudo", "-n", "dpkg", "--purge", "perfetto-dev", "perfetto"],
            ):
                try:
                    result = subprocess.run(
                        command,
                        text=True,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        timeout=300,
                        check=False,
                    )
                    self.emit(
                        f"CLEANUP COMMAND {shlex.join(command)} exit={result.returncode}"
                    )
                    if result.stdout:
                        self.emit(bounded(result.stdout).rstrip())
                except (OSError, subprocess.TimeoutExpired) as error:
                    self.emit(f"CLEANUP ERROR {error}")
            self.current_log = previous


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Execute native binary-package acceptance cases."
    )
    parser.add_argument("--target", required=True, choices=tuple(TARGET_DATA))
    parser.add_argument("--source-dir", required=True, type=Path)
    parser.add_argument("--package-dir", required=True, type=Path)
    parser.add_argument("--run-root", required=True, type=Path)
    parser.add_argument(
        "--trace-processor",
        type=Path,
        default=DEFAULT_TRACE_PROCESSOR,
    )
    parser.add_argument(
        "--case",
        action="append",
        choices=CASES,
        dest="cases",
        help="execute a selected case; may be repeated",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    selected = args.cases or list(CASES)
    runner = Runner(
        target=args.target,
        source_dir=args.source_dir,
        package_dir=args.package_dir,
        run_root=args.run_root,
        trace_processor=args.trace_processor,
        selected_cases=selected,
    )
    try:
        runner.prepare()
    except (BlockedError, CaseFailure, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    overall = "pass"
    for case_id in selected:
        status = runner.run_case(case_id)
        if status != "pass":
            overall = "fail"
            break
    if overall != "pass":
        runner.cleanup_after_failure()
    checksum_path = runner.write_evidence_checksums()
    print(f"EVIDENCE CHECKSUMS {checksum_path}")
    print(f"RESULT binary-package acceptance {overall}")
    return 0 if overall == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
