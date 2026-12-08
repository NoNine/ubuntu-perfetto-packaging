"""Target preflight and dpkg-buildpackage execution."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

from binary_evidence import tool_version
from binary_model import BinaryTarget, target_for_architecture
from packaging_common import (
    BinaryPackageError,
    run_checked,
)

def preflight_target(target: BinaryTarget) -> None:
    if not target.implemented:
        raise BinaryPackageError(
            f"{target.name} binary-package builds are implemented in Step 03"
        )
    machine = os.uname().machine
    if machine not in target.uname_architectures:
        raise BinaryPackageError(
            f"{target.name} packages require "
            f"{'/'.join(target.uname_architectures)} execution, not {machine}"
        )
    host_architecture = tool_version(["dpkg", "--print-architecture"])
    if host_architecture != target.debian_architecture:
        raise BinaryPackageError(
            "active Debian architecture is not "
            f"{target.debian_architecture}: {host_architecture}"
        )


def current_build_target() -> BinaryTarget:
    architecture = tool_version(["dpkg", "--print-architecture"])
    target = target_for_architecture(architecture)
    preflight_target(target)
    return target


def check_build_dependencies(source_tree: Path) -> dict[str, object]:
    dependency_check = run_checked(
        ["dpkg-checkbuilddeps"],
        cwd=source_tree,
        timeout=120,
    )
    if dependency_check.stdout.strip():
        print(dependency_check.stdout.rstrip())
    return {
        "mode": "native",
        "host_command": "dpkg-checkbuilddeps",
        "host_output": dependency_check.stdout.strip(),
    }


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


def buildpackage_command(build_mode: str) -> list[str]:
    command = ["dpkg-buildpackage"]
    if build_mode == "incremental":
        command.append("-nc")
    elif build_mode != "clean":
        raise BinaryPackageError(f"unsupported build mode: {build_mode}")
    command.extend(["-us", "-uc", "-b"])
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
