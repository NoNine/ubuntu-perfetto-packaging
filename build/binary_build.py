"""Target preflight and dpkg-buildpackage execution."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

from binary_evidence import tool_version
from binary_model import BinaryTarget
from packaging_common import (
    BinaryPackageError,
    parse_deb822,
    run_checked,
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


def check_build_dependencies(source_tree: Path) -> None:
    dependency_check = run_checked(
        ["dpkg-checkbuilddeps"],
        cwd=source_tree,
        timeout=120,
    )
    if dependency_check.stdout.strip():
        print(dependency_check.stdout.rstrip())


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


def validate_deb_metadata(
    deb_path: Path,
    *,
    package: str,
    version: str,
    architecture: str,
) -> dict[str, str]:
    result = run_checked(
        ["dpkg-deb", "--field", str(deb_path)],
        timeout=60,
    )
    fields = parse_deb822(result.stdout)
    expected = {
        "Package": package,
        "Version": version,
        "Architecture": architecture,
    }
    for key, value in expected.items():
        if fields.get(key) != value:
            raise BinaryPackageError(
                f"{deb_path.name} {key} mismatch: "
                f"expected {value!r}, got {fields.get(key)!r}"
            )
    return {
        key: fields.get(key, "")
        for key in (
            "Package",
            "Version",
            "Architecture",
            "Depends",
            "Section",
            "Priority",
        )
    }


def collect_artifacts(
    output_parent: Path,
    expected_names: tuple[str, str, str, str],
) -> dict[str, Path]:
    artifacts: dict[str, Path] = {}
    for name in expected_names:
        path = output_parent / name
        if not path.is_file() or path.is_symlink() or path.stat().st_size == 0:
            raise BinaryPackageError(f"missing or invalid build artifact: {name}")
        artifacts[name] = path

    candidates = {
        path.name
        for pattern in ("*.deb", "*.ddeb", "*.buildinfo", "*.changes")
        for path in output_parent.glob(pattern)
    }
    if candidates != set(expected_names):
        raise BinaryPackageError(
            "binary build output inventory mismatch: "
            f"expected={sorted(expected_names)}, got={sorted(candidates)}"
        )
    return artifacts
