#!/usr/bin/env python3
"""Regression checks for binary-package output and publication behavior."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build"
sys.path.insert(0, str(BUILD))

import binary_package as BINARY
import packaging_common as COMMON
import source_model as MODEL


DEBS = (
    "perfetto_57.2-1_amd64.deb",
    "perfetto-dev_57.2-1_amd64.deb",
)
BUILDINFO = "perfetto_57.2-1_amd64.buildinfo"
CHANGES = "perfetto_57.2-1_amd64.changes"
OWNED = (
    *DEBS,
    BUILDINFO,
    CHANGES,
    BINARY.BUILD_REPORT_NAME,
    BINARY.CHECKSUMS_NAME,
)


def inspection(
    canonical_hashes: dict[str, str] | None = None,
) -> MODEL.SourceInspection:
    return MODEL.SourceInspection(
        source="perfetto",
        version="57.2-1",
        build_depends="debhelper-compat (= 13)",
        canonical_hashes=canonical_hashes or {},
        debian_inventory={},
    )


def pin() -> MODEL.PerfettoPin:
    return MODEL.PerfettoPin(
        schema_version=1,
        project="perfetto",
        tag="v57.2",
        upstream_version="57.2",
        commit="1" * 40,
        release_date="2025-01-01",
        source_url="https://example.invalid/source",
        archive_url="https://example.invalid/archive",
        archive_size=1,
        archive_sha256="2" * 64,
        source_directory="perfetto-57.2",
        spot_checks={},
    )


def make_stage(root: Path, label: str = "new") -> Path:
    stage = root / f"stage-{label}"
    stage.mkdir()
    for index, name in enumerate(OWNED):
        (stage / name).write_text(f"{label}-{index}-{name}\n", encoding="utf-8")
    return stage


def snapshot(root: Path) -> dict[str, tuple[str, bytes]]:
    result: dict[str, tuple[str, bytes]] = {}
    if not root.exists():
        return result
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_dir() and not path.is_symlink():
            result[relative] = ("dir", b"")
        elif path.is_symlink():
            result[relative] = ("symlink", os.readlink(path).encode())
        elif path.is_file():
            result[relative] = ("file", path.read_bytes())
        else:
            result[relative] = ("other", b"")
    return result


class ArtifactNameTest(unittest.TestCase):
    def test_amd64_names_follow_debian_metadata(self):
        self.assertEqual(
            BINARY.expected_artifact_names(inspection()),
            (*DEBS, BUILDINFO, CHANGES),
        )

    def test_owned_inventory_contains_report_and_checksums(self):
        self.assertEqual(
            BINARY.expected_owned_names(inspection()),
            OWNED,
        )

    def test_arm64_names_use_the_same_layout(self):
        self.assertEqual(
            BINARY.expected_artifact_names(inspection(), "arm64"),
            (
                "perfetto_57.2-1_arm64.deb",
                "perfetto-dev_57.2-1_arm64.deb",
                "perfetto_57.2-1_arm64.buildinfo",
                "perfetto_57.2-1_arm64.changes",
            ),
        )


class BuildPathTest(unittest.TestCase):
    def test_targets_use_distinct_build_directories(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            amd64_out = root / "out" / "linux-amd64" / "debian" / "dist"
            arm64_out = root / "out" / "linux-arm64" / "debian" / "dist"
            self.assertEqual(
                BINARY.binary_build_dir("linux-amd64", amd64_out),
                amd64_out.parent / "build",
            )
            self.assertEqual(
                BINARY.binary_build_dir("linux-arm64", arm64_out),
                arm64_out.parent / "build",
            )
            self.assertNotEqual(
                BINARY.binary_build_dir("linux-amd64", amd64_out),
                BINARY.binary_build_dir("linux-arm64", arm64_out),
            )

    def test_unknown_target_is_rejected(self):
        with self.assertRaisesRegex(
            BINARY.BinaryPackageError,
            "unsupported binary target",
        ):
            BINARY.binary_build_dir("linux-riscv64")


class BuildWorkspaceTest(unittest.TestCase):
    def test_matching_marker_reuses_extracted_tree(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            build_dir = root / "build"
            source_tree = build_dir / "perfetto-57.2"
            source_tree.mkdir(parents=True)
            source = inspection(
                {
                    "perfetto_57.2-1.dsc": "1" * 64,
                    "perfetto_57.2.orig.tar.gz": "2" * 64,
                    "perfetto_57.2-1.debian.tar.xz": "3" * 64,
                }
            )
            (build_dir / BINARY.SOURCE_MARKER_NAME).write_text(
                BINARY.source_marker_text(source),
                encoding="utf-8",
            )
            with mock.patch.object(BINARY, "_validate_source_tree") as validate:
                selected, mode = BINARY._prepare_build_workspace(
                    build_dir,
                    root / "source",
                    pin(),
                    source,
                    clean=False,
                )
            self.assertEqual(selected, source_tree)
            self.assertEqual(mode, "incremental")
            validate.assert_called_once_with(source_tree, source)

    def test_marker_mismatch_resets_cache(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            build_dir = root / "build"
            build_dir.mkdir()
            (build_dir / "old-state").write_text("stale\n", encoding="utf-8")
            (build_dir / BINARY.SOURCE_MARKER_NAME).write_text(
                "old marker\n",
                encoding="utf-8",
            )
            source = inspection({"perfetto_57.2-1.dsc": "1" * 64})

            def extract(
                source_dir: Path,
                work_root: Path,
                source_pin: MODEL.PerfettoPin,
                source_inspection: MODEL.SourceInspection,
            ) -> Path:
                del source_dir, source_pin, source_inspection
                source_tree = work_root / "perfetto-57.2"
                source_tree.mkdir()
                return source_tree

            with (
                mock.patch.object(BINARY, "_extract_source", side_effect=extract),
                mock.patch.object(BINARY, "_validate_source_tree"),
            ):
                selected, mode = BINARY._prepare_build_workspace(
                    build_dir,
                    root / "source",
                    pin(),
                    source,
                    clean=False,
                )
            self.assertEqual(selected, build_dir / "perfetto-57.2")
            self.assertEqual(mode, "clean")
            self.assertFalse((build_dir / "old-state").exists())
            self.assertEqual(
                (build_dir / BINARY.SOURCE_MARKER_NAME).read_text(encoding="utf-8"),
                BINARY.source_marker_text(source),
            )

    def test_clean_request_resets_matching_cache(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            build_dir = root / "build"
            source_tree = build_dir / "perfetto-57.2"
            source_tree.mkdir(parents=True)
            source = inspection({"perfetto_57.2-1.dsc": "1" * 64})
            (build_dir / BINARY.SOURCE_MARKER_NAME).write_text(
                BINARY.source_marker_text(source),
                encoding="utf-8",
            )

            def extract(
                source_dir: Path,
                work_root: Path,
                source_pin: MODEL.PerfettoPin,
                source_inspection: MODEL.SourceInspection,
            ) -> Path:
                del source_dir, source_pin, source_inspection
                replacement = work_root / "perfetto-57.2"
                replacement.mkdir()
                return replacement

            with (
                mock.patch.object(BINARY, "_extract_source", side_effect=extract),
                mock.patch.object(BINARY, "_validate_source_tree"),
            ):
                _, mode = BINARY._prepare_build_workspace(
                    build_dir,
                    root / "source",
                    pin(),
                    source,
                    clean=True,
                )
            self.assertEqual(mode, "clean")

    def test_build_path_must_be_directory_and_not_symlink(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            file_path = root / "build"
            file_path.write_text("not a directory\n", encoding="utf-8")
            with self.assertRaisesRegex(
                BINARY.BinaryPackageError,
                "not a directory",
            ):
                BINARY._prepare_build_workspace(
                    file_path,
                    root / "source",
                    pin(),
                    inspection(),
                    clean=False,
                )

            file_path.unlink()
            target = root / "target"
            target.mkdir()
            file_path.symlink_to(target, target_is_directory=True)
            with self.assertRaisesRegex(
                BINARY.BinaryPackageError,
                "not a directory",
            ):
                BINARY._prepare_build_workspace(
                    file_path,
                    root / "source",
                    pin(),
                    inspection(),
                    clean=False,
                )

    def test_previous_outputs_are_removed_before_build(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            expected = (*DEBS, BUILDINFO, CHANGES)
            for name in expected:
                (root / name).write_text(name + "\n", encoding="utf-8")
            BINARY._remove_previous_build_artifacts(root, expected)
            self.assertFalse(any((root / name).exists() for name in expected))

    def test_build_mode_selects_expected_command(self):
        self.assertEqual(
            BINARY._buildpackage_command("clean"),
            ["dpkg-buildpackage", "-us", "-uc", "-b"],
        )
        self.assertEqual(
            BINARY._buildpackage_command("incremental"),
            ["dpkg-buildpackage", "-nc", "-us", "-uc", "-b"],
        )
        with self.assertRaisesRegex(
            BINARY.BinaryPackageError,
            "unsupported build mode",
        ):
            BINARY._buildpackage_command("unknown")


class BuildReportTest(unittest.TestCase):
    def test_report_records_target_and_build_mode(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source_dir = root / "source"
            source_dir.mkdir()
            dsc = source_dir / "perfetto_57.2-1.dsc"
            dsc.write_text("dsc\n", encoding="utf-8")
            pin_path = root / "pin.json"
            pin_path.write_text("pin\n", encoding="utf-8")
            artifact = root / "artifact.deb"
            artifact.write_text("artifact\n", encoding="utf-8")
            source = inspection({dsc.name: COMMON.sha256_file(dsc)})
            with (
                mock.patch.object(BINARY, "_package_version", return_value="1"),
                mock.patch.object(BINARY, "_tool_version", return_value="tool"),
                mock.patch.object(BINARY, "_buildflags", return_value={}),
                mock.patch.object(BINARY, "os_release", return_value="test-os"),
            ):
                report = BINARY._build_report(
                    target="linux-arm64",
                    build_mode="incremental",
                    inspection=source,
                    source_dir=source_dir,
                    pin=pin(),
                    pin_path=pin_path,
                    artifacts={artifact.name: artifact},
                    package_fields={},
                    command="build",
                    deb_build_options="noautodbgsym",
                )
            self.assertEqual(report["target"], "linux-arm64")
            self.assertEqual(report["build_mode"], "incremental")


class PublicationTest(unittest.TestCase):
    def test_absent_output_is_created(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "dist"
            BINARY.publish_staged_set(make_stage(root), destination)
            self.assertEqual(
                {path.name for path in destination.iterdir()},
                set(OWNED),
            )

    def test_replacement_preserves_unrelated_files(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "dist"
            destination.mkdir()
            note = destination / "operator-notes.txt"
            note.write_text("keep\n", encoding="utf-8")
            BINARY.publish_staged_set(make_stage(root, "first"), destination)
            BINARY.publish_staged_set(make_stage(root, "second"), destination)
            self.assertEqual(note.read_text(encoding="utf-8"), "keep\n")
            self.assertEqual(
                (destination / DEBS[0]).read_text(encoding="utf-8"),
                f"second-0-{DEBS[0]}\n",
            )

    def test_symlink_owned_path_is_rejected_without_changes(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "dist"
            destination.mkdir()
            (destination / CHANGES).symlink_to(root / "outside")
            before = snapshot(destination)
            with self.assertRaisesRegex(
                BINARY.BinaryPackageError,
                "not a regular file",
            ):
                BINARY.publish_staged_set(make_stage(root), destination)
            self.assertEqual(snapshot(destination), before)

    def test_output_path_must_be_directory(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "dist"
            destination.write_text("not a directory\n", encoding="utf-8")
            with self.assertRaisesRegex(
                BINARY.BinaryPackageError,
                "not a directory",
            ):
                BINARY.publish_staged_set(make_stage(root), destination)
            self.assertEqual(
                destination.read_text(encoding="utf-8"),
                "not a directory\n",
            )

    def test_publication_failure_restores_owned_set(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "dist"
            BINARY.publish_staged_set(make_stage(root, "first"), destination)
            before = snapshot(destination)
            publish_count = 0

            def flaky_replace(source: Path, target: Path) -> None:
                nonlocal publish_count
                if source.parent.name == "incoming":
                    publish_count += 1
                    if publish_count == 3:
                        raise OSError("injected publication failure")
                BINARY._replace_path(source, target)

            with self.assertRaisesRegex(
                BINARY.BinaryPackageError,
                "prior owned set restored",
            ):
                BINARY.publish_staged_set(
                    make_stage(root, "second"),
                    destination,
                    replace_path=flaky_replace,
                )
            self.assertEqual(snapshot(destination), before)

    def test_stage_with_extra_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            stage = make_stage(root)
            (stage / "unexpected.txt").write_text("unexpected\n", encoding="utf-8")
            with self.assertRaisesRegex(
                BINARY.BinaryPackageError,
                "exactly six owned files",
            ):
                BINARY.publish_staged_set(stage, root / "dist")


class ArtifactCollectionTest(unittest.TestCase):
    def test_exact_inventory_is_collected(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            expected = (*DEBS, BUILDINFO, CHANGES)
            for name in expected:
                (root / name).write_text(name + "\n", encoding="utf-8")
            self.assertEqual(
                set(BINARY._collect_artifacts(root, expected)),
                set(expected),
            )

    def test_extra_artifact_is_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            expected = (*DEBS, BUILDINFO, CHANGES)
            for name in expected:
                (root / name).write_text(name + "\n", encoding="utf-8")
            (root / "perfetto-dbgsym_57.2-1_amd64.deb").write_text(
                "unexpected\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(
                BINARY.BinaryPackageError,
                "inventory mismatch",
            ):
                BINARY._collect_artifacts(root, expected)


if __name__ == "__main__":
    unittest.main()
