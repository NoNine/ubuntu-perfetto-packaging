#!/usr/bin/env python3
"""Build and publish one architecture-specific Debian binary package set."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Callable

from artifact_publication import PublicationError, publish_file_set
from artifact_publication import replace_path as _replace_path
from binary_build import (
    buildpackage_command,
    check_build_dependencies,
    collect_artifacts,
    prepare_build_environment,
    preflight_target,
    remove_previous_build_artifacts,
    run_build_command,
    validate_deb_metadata,
)
from binary_evidence import build_report
from binary_model import (
    BUILD_REPORT_NAME,
    CHECKSUMS_NAME,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_OUTPUT_DIRS,
    REPORT_SCHEMA_VERSION,
    SOURCE_MARKER_NAME,
    TARGET_ARCHITECTURES,
    BinaryBuildInspection,
    binary_build_dir,
    expected_artifact_names,
    expected_owned_names,
    target_architecture,
    target_for,
)
from binary_workspace import (
    prepare_build_workspace,
    source_marker_matches,
    source_marker_text,
)
from packaging_common import (
    BinaryPackageError,
    sha256_file,
    write_checksums,
)
from source_model import (
    DEFAULT_PACKAGING_DIR,
    DEFAULT_PIN_PATH,
    PerfettoPin,
)
from source_validation import inspect_source_set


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
    try:
        return publish_file_set(
            stage,
            out_dir,
            owned_names=owned_names,
            publication_order=owned_names,
            withdrawal_order=owned_names,
            context="binary",
            replace=replace_path,
        )
    except PublicationError as error:
        raise BinaryPackageError(str(error)) from error


def build_binary(
    target_name: str,
    source_dir: Path,
    *,
    out_dir: Path | None = None,
    pin_path: Path = DEFAULT_PIN_PATH,
    packaging_dir: Path = DEFAULT_PACKAGING_DIR,
    command: str | None = None,
    clean: bool = False,
) -> BinaryBuildInspection:
    target = target_for(target_name)
    output_dir = (out_dir if out_dir is not None else DEFAULT_OUTPUT_DIRS[target.name])
    source_dir = source_dir.resolve()
    output_dir = output_dir.resolve()
    pin_path = pin_path.resolve()
    packaging_dir = packaging_dir.resolve()
    preflight_target(target)
    pin = PerfettoPin.load(pin_path)
    command_text = command or (
        f"build/package.py build --target {target.name}"
    )
    inspection = inspect_source_set(
        source_dir,
        pin,
        packaging_dir,
        pin_path,
    )
    expected_names = expected_artifact_names(
        inspection,
        target.debian_architecture,
    )
    work_root = binary_build_dir(target.name, output_dir)
    workspace = prepare_build_workspace(
        work_root,
        source_dir,
        pin,
        inspection,
        clean=clean,
    )
    remove_previous_build_artifacts(work_root, expected_names)
    check_build_dependencies(workspace.source_tree)

    build_env = prepare_build_environment()
    run_build_command(
        buildpackage_command(workspace.build_mode, target),
        cwd=workspace.source_tree,
        timeout=14400,
        env=build_env,
    )
    artifacts = collect_artifacts(work_root, expected_names)
    deb_names = tuple(name for name in expected_names if name.endswith(".deb"))
    package_fields = {
        deb_names[0]: validate_deb_metadata(
            artifacts[deb_names[0]],
            package=inspection.source,
            version=inspection.version,
            architecture=target.debian_architecture,
        ),
        deb_names[1]: validate_deb_metadata(
            artifacts[deb_names[1]],
            package=f"{inspection.source}-dev",
            version=inspection.version,
            architecture=target.debian_architecture,
        ),
    }

    with tempfile.TemporaryDirectory(
        prefix=".perfetto-binary-stage-",
        dir=work_root,
    ) as stage_name:
        stage = Path(stage_name)
        for name, source in artifacts.items():
            shutil.copy2(source, stage / name)
        report = build_report(
            target=target.name,
            build_mode=workspace.build_mode,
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
        write_checksums(
            stage / CHECKSUMS_NAME,
            {
                name: sha256_file(path)
                for name, path in artifacts.items()
            },
        )
        publish_staged_set(stage, output_dir)

    return BinaryBuildInspection(
        target=target.name,
        source=inspection.source,
        version=inspection.version,
        artifacts={
            name: sha256_file(output_dir / name)
            for name in expected_owned_names(
                inspection,
                target.debian_architecture,
            )
            if not name.endswith(CHECKSUMS_NAME)
        },
    )


def build_linux_amd64(
    source_dir: Path,
    *,
    out_dir: Path = DEFAULT_OUTPUT_DIR,
    pin_path: Path = DEFAULT_PIN_PATH,
    packaging_dir: Path = DEFAULT_PACKAGING_DIR,
    command: str | None = None,
    clean: bool = False,
) -> BinaryBuildInspection:
    return build_binary(
        "linux-amd64",
        source_dir,
        out_dir=out_dir,
        pin_path=pin_path,
        packaging_dir=packaging_dir,
        command=command,
        clean=clean,
    )


__all__ = [
    "BUILD_REPORT_NAME",
    "CHECKSUMS_NAME",
    "DEFAULT_OUTPUT_DIR",
    "DEFAULT_OUTPUT_DIRS",
    "REPORT_SCHEMA_VERSION",
    "SOURCE_MARKER_NAME",
    "TARGET_ARCHITECTURES",
    "BinaryBuildInspection",
    "BinaryPackageError",
    "binary_build_dir",
    "build_binary",
    "build_linux_amd64",
    "expected_artifact_names",
    "expected_owned_names",
    "publish_staged_set",
    "source_marker_matches",
    "source_marker_text",
    "target_architecture",
]
