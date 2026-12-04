#!/usr/bin/env python3
"""Execute the source-package acceptance cases SRC-001 and SRC-002."""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import subprocess
import sys
import traceback
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SOURCE_MODULE_PATH = ROOT / "build" / "source_package.py"
SPEC = importlib.util.spec_from_file_location("source_package", SOURCE_MODULE_PATH)
SOURCE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = SOURCE
SPEC.loader.exec_module(SOURCE)

REQUIRED_BUILD_DEPENDS = {
    "debhelper-compat",
    "dpkg-dev",
    "generate-ninja",
    "libprotoc-dev",
    "ninja-build",
    "pandoc",
    "python3",
    "protobuf-compiler",
    "zlib1g-dev",
}

EXPECTED_DEBIAN_FILES = {
    "README.Debian",
    "README.source",
    "changelog",
    "control",
    "copyright",
    "get-cpu",
    "make-manpage",
    "perfetto-dev.README.Debian",
    "perfetto-dev.install",
    "perfetto.docs",
    "perfetto.install",
    "perfetto.manpages",
    "perfetto.pc.in",
    "perfetto.sysusers",
    "perfettoConfig.cmake",
    "postinst",
    "postrm",
    "prerm",
    "rules",
    "source/format",
    "traced-probes.service",
    "traced.service",
}


class BlockedError(RuntimeError):
    """A dependency or input needed by a case is unavailable."""


def utc_now() -> str:
    return (
        dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def sha256(path: Path) -> str:
    return SOURCE.sha256_file(path)


def input_manifest(
    source_dir: Path,
    pin_path: Path,
) -> dict[str, dict[str, object]]:
    inputs: dict[str, dict[str, object]] = {}
    candidates = [pin_path, *sorted(source_dir.iterdir())]
    for path in candidates:
        try:
            relative = str(path.relative_to(ROOT))
        except ValueError:
            relative = str(path)
        inputs[relative] = {
            "sha256": sha256(path),
            "size": path.stat().st_size,
        }
    return inputs


def git_status() -> str:
    result = subprocess.run(
        ["git", "status", "--porcelain=v1"],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=30,
        check=False,
    )
    if result.returncode != 0:
        raise SOURCE.SourcePackageError(
            f"cannot read repository status: {result.stdout.strip()}"
        )
    return result.stdout


def result_input_hashes(result: dict[str, object]) -> dict[str, str]:
    inputs = result.get("inputs", {})
    if not isinstance(inputs, dict):
        return {}
    return {
        path: value.get("sha256", "")
        for path, value in inputs.items()
        if isinstance(value, dict)
    }


def run_src_001(
    source_dir: Path,
    pin_path: Path,
    packaging_dir: Path,
) -> tuple[list[dict[str, str]], SOURCE.SourceInspection]:
    if not source_dir.is_dir():
        raise BlockedError(f"source directory not found: {source_dir}")
    pin = SOURCE.PerfettoPin.load(pin_path)
    inspection = SOURCE.inspect_source_set(
        source_dir,
        pin,
        packaging_dir,
        pin_path,
    )
    assertions = [
        {
            "name": "canonical-files-and-checksums",
            "result": "pass",
            "detail": ", ".join(sorted(inspection.canonical_hashes)),
        },
        {
            "name": "source-metadata",
            "result": "pass",
            "detail": f"{inspection.source} {inspection.version}",
        },
    ]
    actual_depends = set(
        item.split(" (", 1)[0].strip()
        for item in inspection.build_depends.replace("\n", " ").split(",")
        if item.strip()
    )
    missing_depends = REQUIRED_BUILD_DEPENDS - actual_depends
    if missing_depends:
        raise SOURCE.SourcePackageError(
            f"Build-Depends missing required entries: {sorted(missing_depends)}"
        )
    assertions.append(
        {
            "name": "build-depends",
            "result": "pass",
            "detail": ", ".join(sorted(actual_depends)),
        }
    )
    actual_files = set(inspection.debian_inventory)
    if actual_files != EXPECTED_DEBIAN_FILES:
        raise SOURCE.SourcePackageError(
            "Debian packaging inventory mismatch: "
            f"missing={sorted(EXPECTED_DEBIAN_FILES - actual_files)}, "
            f"extra={sorted(actual_files - EXPECTED_DEBIAN_FILES)}"
        )
    assertions.append(
        {
            "name": "packaging-inventory",
            "result": "pass",
            "detail": f"{len(actual_files)} files",
        }
    )
    return assertions, inspection


def run_src_002(
    source_dir: Path,
    pin_path: Path,
    packaging_dir: Path,
    run_root: Path,
) -> tuple[list[dict[str, str]], dict[str, str]]:
    dependency_path = run_root / "results" / "SRC-001.json"
    if not dependency_path.is_file():
        raise BlockedError(f"SRC-001 result is missing: {dependency_path}")
    dependency = json.loads(dependency_path.read_text(encoding="utf-8"))
    if dependency.get("status") != "pass":
        raise BlockedError("SRC-001 is not pass for the current input set")

    current_inputs = input_manifest(source_dir, pin_path)
    dependency_inputs = result_input_hashes(dependency)
    current_hashes = {
        path: value["sha256"] for path, value in current_inputs.items()
    }
    if dependency_inputs != current_hashes:
        raise BlockedError("SRC-001 input checksums do not match current inputs")

    before = git_status()
    pin = SOURCE.PerfettoPin.load(pin_path)
    inventory = SOURCE.validate_clean_extraction(
        source_dir,
        pin,
        packaging_dir,
    )
    after = git_status()
    if before != after:
        raise SOURCE.SourcePackageError(
            "clean extraction modified repository-tracked state"
        )
    actual_files = set(inventory)
    if actual_files != EXPECTED_DEBIAN_FILES:
        raise SOURCE.SourcePackageError(
            "extracted Debian packaging inventory mismatch"
        )
    assertions = [
        {
            "name": "dependency",
            "result": "pass",
            "detail": str(dependency_path),
        },
        {
            "name": "dpkg-source-extraction",
            "result": "pass",
            "detail": str(source_dir),
        },
        {
            "name": "repository-unmodified",
            "result": "pass",
            "detail": "git status unchanged",
        },
        {
            "name": "expected-source-tree",
            "result": "pass",
            "detail": f"{len(inventory)} Debian files",
        },
    ]
    return assertions, current_hashes


def write_result(
    *,
    run_root: Path,
    case_id: str,
    status: str,
    command: str,
    source_dir: Path,
    pin_path: Path,
    assertions: list[dict[str, str]],
    inputs: dict[str, dict[str, object]],
    error: str | None,
) -> None:
    result = {
        "case_id": case_id,
        "status": status,
        "executed_at_utc": utc_now(),
        "command": command,
        "source_dir": str(source_dir),
        "pin_manifest": str(pin_path),
        "inputs": inputs,
        "assertions": assertions,
        "error": error,
        "log": f"logs/{case_id}.log",
    }
    result_path = run_root / "results" / f"{case_id}.json"
    result_path.write_text(
        json.dumps(result, indent=2) + "\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Execute a canonical source-package acceptance case."
    )
    parser.add_argument("--case", required=True, choices=("SRC-001", "SRC-002"))
    parser.add_argument("--source-dir", required=True, type=Path)
    parser.add_argument("--run-root", required=True, type=Path)
    parser.add_argument("--pin", type=Path, default=SOURCE.DEFAULT_PIN_PATH)
    parser.add_argument(
        "--packaging-dir",
        type=Path,
        default=SOURCE.DEFAULT_PACKAGING_DIR,
    )
    args = parser.parse_args(argv)

    source_dir = args.source_dir.resolve()
    pin_path = args.pin.resolve()
    packaging_dir = args.packaging_dir.resolve()
    run_root = args.run_root.resolve()
    (run_root / "logs").mkdir(parents=True, exist_ok=True)
    (run_root / "results").mkdir(parents=True, exist_ok=True)
    log_path = run_root / "logs" / f"{args.case}.log"
    command = " ".join([sys.executable, *sys.argv])
    assertions: list[dict[str, str]] = []
    inputs: dict[str, dict[str, object]] = {}
    status = "fail"
    error_text: str | None = None

    with log_path.open("w", encoding="utf-8") as log:
        def emit(message: str = "") -> None:
            print(message)
            log.write(message + "\n")

        emit(f"CASE {args.case}")
        emit(f"COMMAND {command}")
        emit(f"SOURCE {source_dir}")
        try:
            if source_dir.is_dir():
                inputs = input_manifest(source_dir, pin_path)
            if args.case == "SRC-001":
                assertions, _ = run_src_001(source_dir, pin_path, packaging_dir)
            else:
                assertions, _ = run_src_002(
                    source_dir,
                    pin_path,
                    packaging_dir,
                    run_root,
                )
            status = "pass"
        except BlockedError as error:
            status = "blocked"
            error_text = str(error)
        except (SOURCE.SourcePackageError, OSError, ValueError, json.JSONDecodeError) as error:
            error_text = str(error)
        except Exception as error:
            error_text = f"unexpected error: {error}"
            log.write(traceback.format_exc())

        for assertion in assertions:
            emit(
                f"ASSERT {assertion['name']} {assertion['result']}: "
                f"{assertion['detail']}"
            )
        if error_text:
            emit(f"ERROR {error_text}")
        emit(f"RESULT {args.case} {status}")

    write_result(
        run_root=run_root,
        case_id=args.case,
        status=status,
        command=command,
        source_dir=source_dir,
        pin_path=pin_path,
        assertions=assertions,
        inputs=inputs,
        error=error_text,
    )
    return 0 if status == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
