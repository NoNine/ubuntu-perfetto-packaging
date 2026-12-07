"""Target preflight and dpkg-buildpackage execution."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

from binary_evidence import tool_version
from binary_model import BinaryTarget
from packaging_common import (
    BinaryPackageError,
    run_checked,
)

CROSS_TOOLCHAIN_PACKAGES = (
    "gcc-aarch64-linux-gnu",
    "g++-aarch64-linux-gnu",
)
CROSS_TARGET_DEV_PACKAGES = (
    "zlib1g-dev:arm64",
    "libprotobuf-dev:arm64",
    "libprotoc-dev:arm64",
)
CROSS_COMMANDS = (
    "aarch64-linux-gnu-ar",
    "aarch64-linux-gnu-g++",
    "aarch64-linux-gnu-gcc",
    "aarch64-linux-gnu-ld",
    "aarch64-linux-gnu-objcopy",
    "aarch64-linux-gnu-strip",
)
CROSS_CHECKBUILDDEPS_RATIONALE = (
    "dpkg-checkbuilddeps -a arm64 cannot be used unchanged because unqualified "
    "host-only Build-Depends such as generate-ninja, pandoc, python3, and "
    "protobuf-compiler must execute on the amd64 build host. The explicit "
    "preflight validates those native dependencies, the required arm64 "
    "development libraries, and the aarch64-linux-gnu compiler tuple before "
    "the design-authorized -d build."
)


def preflight_target(target: BinaryTarget) -> None:
    if not target.implemented:
        raise BinaryPackageError(
            f"{target.name} binary-package builds are implemented in Step 03"
        )
    if os.uname().machine not in target.host_uname_architectures:
        raise BinaryPackageError(
            f"{target.name} packages must be built on an "
            f"{target.host_debian_architecture} host"
        )
    host_architecture = tool_version(["dpkg", "--print-architecture"])
    if host_architecture != target.host_debian_architecture:
        raise BinaryPackageError(
            "host Debian architecture is not "
            f"{target.host_debian_architecture}: {host_architecture}"
        )


def package_identity(name: str) -> dict[str, str]:
    result = subprocess.run(
        [
            "dpkg-query",
            "-W",
            "-f=${db:Status-Status}|${Architecture}|${Version}",
            name,
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=30,
        check=False,
    )
    if result.returncode != 0:
        raise BinaryPackageError(f"required build package is missing: {name}")
    status, separator, remainder = result.stdout.strip().partition("|")
    architecture, separator2, version = remainder.partition("|")
    if not separator or not separator2 or status != "installed":
        raise BinaryPackageError(
            f"required build package is not installed: {name}"
        )
    return {
        "name": name,
        "architecture": architecture,
        "version": version,
    }


def cross_build_preflight(source_tree: Path) -> dict[str, object]:
    architectures = run_checked(
        ["dpkg", "--print-foreign-architectures"],
        timeout=30,
    ).stdout.strip().splitlines()
    if "arm64" not in architectures:
        raise BinaryPackageError(
            "arm64 must be enabled as a foreign architecture before cross-build"
        )

    packages = []
    for name in CROSS_TOOLCHAIN_PACKAGES + CROSS_TARGET_DEV_PACKAGES:
        identity = package_identity(name)
        expected_architecture = (
            "arm64" if name.endswith(":arm64") else "amd64"
        )
        if identity["architecture"] != expected_architecture:
            raise BinaryPackageError(
                f"required build package has architecture "
                f"{identity['architecture']}, expected {expected_architecture}: "
                f"{name}"
            )
        packages.append(identity)

    commands = {}
    for name in CROSS_COMMANDS:
        path = shutil.which(name)
        if path is None:
            raise BinaryPackageError(
                f"required arm64 cross command is missing: {name}"
            )
        commands[name] = path

    with tempfile.TemporaryDirectory(prefix="perfetto-cross-preflight-") as work:
        work_path = Path(work)
        source = work_path / "probe.c"
        output = work_path / "probe"
        source.write_text(
            "int main(void) { return 0; }\n",
            encoding="utf-8",
        )
        run_checked(
            [
                "aarch64-linux-gnu-gcc",
                str(source),
                "-o",
                str(output),
            ],
            timeout=60,
        )
        probe_description = run_checked(
            ["file", "--brief", str(output)],
            timeout=30,
        ).stdout.strip()
        if "ARM aarch64" not in probe_description:
            raise BinaryPackageError(
                "arm64 cross compiler produced an unexpected executable: "
                f"{probe_description}"
            )

    compatibility_check = subprocess.run(
        ["dpkg-checkbuilddeps", "-a", "arm64"],
        cwd=source_tree,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=120,
        check=False,
    )
    return {
        "foreign_architectures": architectures,
        "packages": packages,
        "commands": commands,
        "compile_probe": probe_description,
        "checkbuilddeps_arm64": {
            "command": "dpkg-checkbuilddeps -a arm64",
            "returncode": compatibility_check.returncode,
            "output": compatibility_check.stdout.strip(),
            "used": False,
            "rationale": CROSS_CHECKBUILDDEPS_RATIONALE,
        },
    }


def check_build_dependencies(
    source_tree: Path,
    target: BinaryTarget,
) -> dict[str, object]:
    dependency_check = run_checked(
        ["dpkg-checkbuilddeps"],
        cwd=source_tree,
        timeout=120,
    )
    if dependency_check.stdout.strip():
        print(dependency_check.stdout.rstrip())
    result: dict[str, object] = {
        "mode": "native",
        "host_command": "dpkg-checkbuilddeps",
        "host_output": dependency_check.stdout.strip(),
    }
    if target.cross_compile:
        cross = cross_build_preflight(source_tree)
        result = {
            "mode": "cross",
            "host_command": "dpkg-checkbuilddeps",
            "host_output": dependency_check.stdout.strip(),
            **cross,
        }
        print(
            "cross preflight: native Build-Depends and arm64 targets validated"
        )
        print(f"cross preflight: {CROSS_CHECKBUILDDEPS_RATIONALE}")
    return result


def remove_previous_build_artifacts(
    build_dir: Path,
    expected_names: tuple[str, str, str, str],
) -> None:
    for name in expected_names:
        path = build_dir / name
        if not os.path.lexists(path):
            continue
        if not stat.S_ISREG(path.lstat().st_mode):
            raise BinaryPackageError(
                f"previous build artifact is not a regular file: {path}"
            )
        path.unlink()


def buildpackage_command(
    build_mode: str,
    target: BinaryTarget,
) -> list[str]:
    command = ["dpkg-buildpackage"]
    if build_mode == "incremental":
        command.append("-nc")
    elif build_mode != "clean":
        raise BinaryPackageError(f"unsupported build mode: {build_mode}")
    command.extend(["-us", "-uc", "-b"])
    if target.cross_compile:
        command.extend(["-a", target.debian_architecture, "-d"])
    return command


def prepare_build_environment() -> dict[str, str]:
    environment = os.environ.copy()
    build_options = environment.get("DEB_BUILD_OPTIONS", "").split()
    if "noautodbgsym" not in build_options:
        build_options.append("noautodbgsym")
    environment["DEB_BUILD_OPTIONS"] = " ".join(build_options)
    return environment


def run_build_command(
    command: list[str],
    *,
    cwd: Path,
    timeout: int,
    env: dict[str, str] | None = None,
) -> None:
    print(f"build command: {' '.join(command)}", flush=True)
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            text=True,
            stdout=None,
            stderr=None,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise BinaryPackageError(
            f"build command failed to run: {' '.join(command)}: {error}"
        ) from error
    if result.returncode != 0:
        raise BinaryPackageError(
            f"build command failed ({result.returncode}): {' '.join(command)}"
        )


def collect_expected_artifacts(
    output_parent: Path,
    expected_names: tuple[str, str, str, str],
) -> dict[str, Path]:
    artifacts: dict[str, Path] = {}
    for name in expected_names:
        path = output_parent / name
        if not path.is_file() or path.is_symlink() or path.stat().st_size == 0:
            raise BinaryPackageError(f"missing or invalid build artifact: {name}")
        artifacts[name] = path
    return artifacts
