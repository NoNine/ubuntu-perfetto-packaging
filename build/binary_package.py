#!/usr/bin/env python3
"""Build and publish one architecture-specific Debian binary package set."""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from source_package import (
    DEFAULT_PACKAGING_DIR,
    DEFAULT_PIN_PATH,
    DebianMetadata,
    PerfettoPin,
    SourceInspection,
    SourcePackageError,
    _os_release,
    _run,
    _write_checksums,
    inspect_source_set,
    parse_deb822,
    sha256_file,
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ROOT / "out" / "linux-amd64" / "debian" / "dist"
BUILD_REPORT_NAME = "build-report.json"
CHECKSUMS_NAME = "CHECKSUMS.sha256"
REPORT_SCHEMA_VERSION = 1


class BinaryPackageError(RuntimeError):
    """A bounded binary-package build or publication failure."""


@dataclass(frozen=True)
class BinaryBuildInspection:
    target: str
    source: str
    version: str
    artifacts: dict[str, str]


def _utc_now() -> str:
    return (
        dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def expected_artifact_names(
    inspection: SourceInspection,
) -> tuple[str, str, str, str]:
    version = inspection.version.split(":", 1)[-1]
    base = f"{inspection.source}_{version}_amd64"
    return (
        f"{inspection.source}_{version}_amd64.deb",
        f"{inspection.source}-dev_{version}_amd64.deb",
        f"{base}.buildinfo",
        f"{base}.changes",
    )


def expected_owned_names(
    inspection: SourceInspection,
) -> tuple[str, ...]:
    return (
        *expected_artifact_names(inspection),
        BUILD_REPORT_NAME,
        CHECKSUMS_NAME,
    )


def _package_version(name: str) -> str:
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


def _tool_version(command: list[str]) -> str:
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


def _buildflags() -> dict[str, str]:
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


def _validate_deb_metadata(
    deb_path: Path,
    *,
    package: str,
    version: str,
    architecture: str,
) -> dict[str, str]:
    result = _run(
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


def _extract_and_validate_source(
    source_dir: Path,
    work_root: Path,
    pin: PerfettoPin,
    packaging_dir: Path,
    pin_path: Path,
) -> tuple[SourceInspection, Path]:
    inspection = inspect_source_set(
        source_dir,
        pin,
        packaging_dir,
        pin_path,
    )
    dsc_name = next(
        name for name in inspection.canonical_hashes if name.endswith(".dsc")
    )
    source_tree = work_root / f"{inspection.source}-{pin.upstream_version}"
    _run(
        ["dpkg-source", "-x", str(source_dir / dsc_name), str(source_tree)],
        cwd=work_root,
        timeout=600,
    )
    if not (source_tree / "debian").is_dir():
        raise BinaryPackageError(
            "canonical source extraction did not produce a debian/ tree"
        )

    control = parse_deb822(
        (source_tree / "debian" / "control").read_text(encoding="utf-8")
    )
    if control.get("Source") != inspection.source:
        raise BinaryPackageError(
            "extracted debian/control Source does not match source package"
        )
    if control.get("Build-Depends") != inspection.build_depends:
        raise BinaryPackageError(
            "extracted Build-Depends do not match source package metadata"
        )
    version = _run(
        [
            "dpkg-parsechangelog",
            "-l",
            str(source_tree / "debian" / "changelog"),
            "-S",
            "Version",
        ],
        timeout=30,
    ).stdout.strip()
    if version != inspection.version:
        raise BinaryPackageError(
            "extracted Debian version does not match source package"
        )
    return inspection, source_tree


def _run_build_command(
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


def _collect_artifacts(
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


def _build_report(
    *,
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
            "installed_version": _package_version(name),
        }
        for name in metadata.build_depends_names
    ]
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "generated_at_utc": _utc_now(),
        "command": command,
        "target": "linux-amd64",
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
            "os": _os_release(),
            "architecture": uname.machine,
            "kernel": uname.release,
            "ubuntu_architecture": _tool_version(["dpkg", "--print-architecture"]),
            "deb_build_options": deb_build_options.split(),
            "compiler": {
                "gcc": _tool_version(["gcc", "--version"]),
                "g++": _tool_version(["g++", "--version"]),
            },
            "buildflags": _buildflags(),
            "tools": {
                "dpkg_buildpackage": _tool_version(
                    ["dpkg-buildpackage", "--version"]
                ),
                "dpkg_source": _tool_version(["dpkg-source", "--version"]),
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


def _replace_path(source: Path, destination: Path) -> None:
    os.replace(source, destination)


def publish_staged_set(
    stage: Path,
    out_dir: Path,
    *,
    replace_path: Callable[[Path, Path], None] = _replace_path,
) -> list[str]:
    owned_names = [path.name for path in sorted(stage.iterdir())]
    deb_names = [name for name in owned_names if name.endswith(".deb")]
    buildinfo_names = [
        name for name in owned_names if name.endswith(".buildinfo")
    ]
    changes_names = [name for name in owned_names if name.endswith(".changes")]
    if (
        len(deb_names) != 2
        or len(buildinfo_names) != 1
        or len(changes_names) != 1
    ):
        raise BinaryPackageError(
            "staged binary set has the wrong artifact inventory"
        )
    required = {
        *deb_names,
        buildinfo_names[0],
        changes_names[0],
        BUILD_REPORT_NAME,
        CHECKSUMS_NAME,
    }
    if set(owned_names) != required or len(owned_names) != 6:
        raise BinaryPackageError(
            "staged binary set must contain exactly six owned files"
        )

    out_exists = os.path.lexists(out_dir)
    if out_exists and not stat.S_ISDIR(out_dir.lstat().st_mode):
        raise BinaryPackageError(
            f"output path exists but is not a directory: {out_dir}"
        )
    for name in owned_names:
        destination = out_dir / name
        if os.path.lexists(destination) and not stat.S_ISREG(
            destination.lstat().st_mode
        ):
            raise BinaryPackageError(
                f"owned output path is not a regular file: {destination}"
            )

    created_output = False
    if not out_exists:
        out_dir.mkdir(parents=True)
        created_output = True

    try:
        with tempfile.TemporaryDirectory(
            prefix=".perfetto-binary-publish-",
            dir=out_dir,
        ) as transaction_name:
            transaction = Path(transaction_name)
            incoming = transaction / "incoming"
            backup = transaction / "backup"
            incoming.mkdir()
            backup.mkdir()
            for name in owned_names:
                shutil.copy2(stage / name, incoming / name)

            existing_names = [
                name for name in owned_names if os.path.lexists(out_dir / name)
            ]
            moved_to_backup: list[str] = []
            published: list[str] = []
            try:
                for name in existing_names:
                    replace_path(out_dir / name, backup / name)
                    moved_to_backup.append(name)
                for name in owned_names:
                    replace_path(incoming / name, out_dir / name)
                    published.append(name)
            except Exception as error:
                rollback_errors: list[str] = []
                for name in reversed(published):
                    try:
                        (out_dir / name).unlink(missing_ok=True)
                    except OSError as rollback_error:
                        rollback_errors.append(str(rollback_error))
                for name in moved_to_backup:
                    try:
                        replace_path(backup / name, out_dir / name)
                    except OSError as rollback_error:
                        rollback_errors.append(str(rollback_error))
                detail = (
                    f"; rollback errors: {' | '.join(rollback_errors)}"
                    if rollback_errors
                    else "; prior owned set restored"
                )
                raise BinaryPackageError(
                    f"binary publication failed: {error}{detail}"
                ) from error
    except Exception:
        if created_output:
            shutil.rmtree(out_dir, ignore_errors=True)
        raise
    return owned_names


def build_linux_amd64(
    source_dir: Path,
    *,
    out_dir: Path = DEFAULT_OUTPUT_DIR,
    pin_path: Path = DEFAULT_PIN_PATH,
    packaging_dir: Path = DEFAULT_PACKAGING_DIR,
    command: str | None = None,
) -> BinaryBuildInspection:
    source_dir = source_dir.resolve()
    out_dir = out_dir.resolve()
    pin_path = pin_path.resolve()
    packaging_dir = packaging_dir.resolve()
    if os.uname().machine not in ("x86_64", "amd64"):
        raise BinaryPackageError(
            "linux-amd64 packages must be built on an amd64 host"
        )
    if _tool_version(["dpkg", "--print-architecture"]) != "amd64":
        raise BinaryPackageError("native build host architecture is not amd64")
    pin = PerfettoPin.load(pin_path)
    command_text = command or "build/package.py build --target linux-amd64"

    with tempfile.TemporaryDirectory(prefix="perfetto-binary-build-") as work:
        work_root = Path(work)
        inspection, source_tree = _extract_and_validate_source(
            source_dir,
            work_root,
            pin,
            packaging_dir,
            pin_path,
        )
        expected_names = expected_artifact_names(inspection)

        dependency_check = _run(
            ["dpkg-checkbuilddeps"],
            cwd=source_tree,
            timeout=120,
        )
        if dependency_check.stdout.strip():
            print(dependency_check.stdout.rstrip())

        build_env = os.environ.copy()
        build_options = build_env.get("DEB_BUILD_OPTIONS", "").split()
        if "noautodbgsym" not in build_options:
            build_options.append("noautodbgsym")
        build_env["DEB_BUILD_OPTIONS"] = " ".join(build_options)
        _run_build_command(
            ["dpkg-buildpackage", "-us", "-uc", "-b"],
            cwd=source_tree,
            timeout=14400,
            env=build_env,
        )
        artifacts = _collect_artifacts(work_root, expected_names)
        deb_names = tuple(name for name in expected_names if name.endswith(".deb"))
        package_fields = {
            deb_names[0]: _validate_deb_metadata(
                artifacts[deb_names[0]],
                package=inspection.source,
                version=inspection.version,
                architecture="amd64",
            ),
            deb_names[1]: _validate_deb_metadata(
                artifacts[deb_names[1]],
                package=f"{inspection.source}-dev",
                version=inspection.version,
                architecture="amd64",
            ),
        }

        stage = work_root / "stage"
        stage.mkdir()
        for name, source in artifacts.items():
            shutil.copy2(source, stage / name)
        report = _build_report(
            inspection=inspection,
            source_dir=source_dir,
            pin=pin,
            pin_path=pin_path,
            artifacts=artifacts,
            package_fields=package_fields,
            command=command_text,
            deb_build_options=build_env["DEB_BUILD_OPTIONS"],
        )
        (stage / BUILD_REPORT_NAME).write_text(
            json.dumps(report, indent=2) + "\n",
            encoding="utf-8",
        )
        _write_checksums(
            stage / CHECKSUMS_NAME,
            {
                name: sha256_file(path)
                for name, path in artifacts.items()
            },
        )
        publish_staged_set(stage, out_dir)

    return BinaryBuildInspection(
        target="linux-amd64",
        source=inspection.source,
        version=inspection.version,
        artifacts={
            name: sha256_file(out_dir / name)
            for name in expected_owned_names(inspection)
            if not name.endswith(CHECKSUMS_NAME)
        },
    )
