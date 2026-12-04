#!/usr/bin/env python3
"""Regression checks for binary-package output and publication behavior."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build"
sys.path.insert(0, str(BUILD))

import binary_package as BINARY
import source_package as SOURCE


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


def inspection() -> SOURCE.SourceInspection:
    return SOURCE.SourceInspection(
        source="perfetto",
        version="57.2-1",
        build_depends="debhelper-compat (= 13)",
        canonical_hashes={},
        debian_inventory={},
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
