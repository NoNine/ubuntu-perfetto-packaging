#!/usr/bin/env python3
"""Regression checks for source-package pin and publication behavior."""

import dataclasses
import importlib.util
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "build" / "source_package.py"
SPEC = importlib.util.spec_from_file_location("source_package", MODULE_PATH)
SOURCE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = SOURCE
SPEC.loader.exec_module(SOURCE)


DSC = "perfetto_57.2-1.dsc"
ORIG = "perfetto_57.2.orig.tar.gz"
DEBIAN_TAR = "perfetto_57.2-1.debian.tar.xz"
OWNED = [
    ORIG,
    DEBIAN_TAR,
    DSC,
    SOURCE.SOURCE_REPORT_NAME,
    SOURCE.CHECKSUMS_NAME,
]


def make_stage(root: Path, label: str = "new") -> Path:
    stage = root / f"stage-{label}"
    stage.mkdir()
    for index, name in enumerate(OWNED):
        (stage / name).write_text(f"{label}-{index}-{name}\n", encoding="utf-8")
    return stage


def snapshot(root: Path) -> dict[str, tuple[str, bytes]]:
    result = {}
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


class PinManifestTest(unittest.TestCase):
    def test_multiline_deb822_value_has_no_leading_blank_line(self):
        fields = SOURCE.parse_deb822(
            "Fields:\n"
            " first value\n"
            " second value\n"
            "Other: value\n"
        )
        self.assertEqual(fields["Fields"], "first value\nsecond value")

    def test_upstream_values_drive_manifest_and_orig_name(self):
        data = json.loads(SOURCE.DEFAULT_PIN_PATH.read_text(encoding="utf-8"))
        data.update(
            {
                "tag": "v99.1",
                "upstream_version": "99.1",
                "commit": "1" * 40,
                "archive_url": "https://example.invalid/perfetto.tar.gz",
                "source_directory": "perfetto-99.1",
            }
        )
        with tempfile.TemporaryDirectory() as work:
            pin_path = Path(work) / "pin.json"
            pin_path.write_text(json.dumps(data), encoding="utf-8")
            pin = SOURCE.PerfettoPin.load(pin_path)
        metadata = SOURCE.DebianMetadata(
            source="perfetto",
            version="99.1-7",
            build_depends="debhelper-compat (= 13)",
        )
        dsc, orig, debian = SOURCE.expected_canonical_names(metadata, pin)
        self.assertEqual(pin.archive_url, data["archive_url"])
        self.assertEqual(dsc, "perfetto_99.1-7.dsc")
        self.assertEqual(orig, "perfetto_99.1.orig.tar.gz")
        self.assertEqual(debian, "perfetto_99.1-7.debian.tar.xz")

    def test_debian_revision_does_not_change_upstream_pin(self):
        pin = SOURCE.PerfettoPin.load()
        first = SOURCE.DebianMetadata("perfetto", "57.2-1", "debhelper-compat (= 13)")
        second = SOURCE.DebianMetadata("perfetto", "57.2-2", "debhelper-compat (= 13)")
        self.assertEqual(
            SOURCE.expected_canonical_names(first, pin)[1],
            SOURCE.expected_canonical_names(second, pin)[1],
        )

    def test_manifest_rejects_debian_metadata(self):
        data = json.loads(SOURCE.DEFAULT_PIN_PATH.read_text(encoding="utf-8"))
        data["package_version"] = "57.2-1"
        with tempfile.TemporaryDirectory() as work:
            pin_path = Path(work) / "pin.json"
            pin_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(
                SOURCE.SourcePackageError, "manifest keys mismatch"
            ):
                SOURCE.PerfettoPin.load(pin_path)

    def test_manifest_rejects_bad_archive_hash(self):
        data = json.loads(SOURCE.DEFAULT_PIN_PATH.read_text(encoding="utf-8"))
        data["archive_sha256"] = "not-a-hash"
        with tempfile.TemporaryDirectory() as work:
            pin_path = Path(work) / "pin.json"
            pin_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(SOURCE.SourcePackageError, "archive_sha256"):
                SOURCE.PerfettoPin.load(pin_path)


class PublicationTest(unittest.TestCase):
    def test_absent_output_is_created(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            stage = make_stage(root)
            destination = root / "absent" / "source"
            SOURCE.publish_staged_set(stage, destination)
            self.assertEqual({path.name for path in destination.iterdir()}, set(OWNED))

    def test_empty_output_directory_is_populated(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            stage = make_stage(root)
            destination = root / "source"
            destination.mkdir()
            SOURCE.publish_staged_set(stage, destination)
            self.assertEqual({path.name for path in destination.iterdir()}, set(OWNED))

    def test_empty_output_and_unrelated_files_are_preserved(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "source"
            destination.mkdir()
            (destination / "operator-notes.txt").write_text("keep\n", encoding="utf-8")
            first = make_stage(root, "first")
            SOURCE.publish_staged_set(first, destination)
            second = make_stage(root, "second")
            SOURCE.publish_staged_set(second, destination)
            self.assertEqual(
                (destination / "operator-notes.txt").read_text(encoding="utf-8"),
                "keep\n",
            )
            self.assertEqual(
                (destination / DSC).read_text(encoding="utf-8"),
                f"second-2-{DSC}\n",
            )

    def test_no_clobber_fails_before_changes(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "source"
            first = make_stage(root, "first")
            SOURCE.publish_staged_set(first, destination)
            before = snapshot(destination)
            second = make_stage(root, "second")
            with self.assertRaisesRegex(
                SOURCE.SourcePackageError, "refusing to clobber"
            ):
                SOURCE.publish_staged_set(second, destination, no_clobber=True)
            self.assertEqual(snapshot(destination), before)

    def test_symlink_owned_path_is_always_a_conflict(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "source"
            destination.mkdir()
            (destination / DSC).symlink_to(root / "outside")
            before = snapshot(destination)
            stage = make_stage(root)
            with self.assertRaisesRegex(
                SOURCE.SourcePackageError, "not a regular file"
            ):
                SOURCE.publish_staged_set(stage, destination)
            self.assertEqual(snapshot(destination), before)

    def test_fifo_owned_path_is_always_a_conflict(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "source"
            destination.mkdir()
            os.mkfifo(destination / DSC)
            before = snapshot(destination)
            stage = make_stage(root)
            with self.assertRaisesRegex(
                SOURCE.SourcePackageError, "not a regular file"
            ):
                SOURCE.publish_staged_set(stage, destination)
            self.assertEqual(snapshot(destination), before)

    def test_output_path_must_be_directory(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "source"
            destination.write_text("not a directory\n", encoding="utf-8")
            stage = make_stage(root)
            with self.assertRaisesRegex(
                SOURCE.SourcePackageError, "not a directory"
            ):
                SOURCE.publish_staged_set(stage, destination)
            self.assertEqual(destination.read_text(encoding="utf-8"), "not a directory\n")

    def test_publication_publishes_tarballs_before_dsc(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            stage = make_stage(root)
            destination = root / "source"
            published = []

            def recording_replace(source, target):
                if source.parent.name == "incoming":
                    published.append(target.name)
                SOURCE._replace_path(source, target)

            SOURCE.publish_staged_set(
                stage,
                destination,
                replace_path=recording_replace,
            )
            self.assertLess(published.index(ORIG), published.index(DSC))
            self.assertLess(published.index(DEBIAN_TAR), published.index(DSC))

    def test_replacement_hides_old_dsc_before_publishing_tarballs(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "source"
            first = make_stage(root, "first")
            SOURCE.publish_staged_set(first, destination)
            second = make_stage(root, "second")
            operations = []

            def recording_replace(source, target):
                operations.append(
                    (
                        source.name,
                        source.parent.name,
                        target.parent.name,
                    )
                )
                SOURCE._replace_path(source, target)

            SOURCE.publish_staged_set(
                second,
                destination,
                replace_path=recording_replace,
            )
            self.assertEqual(operations[0], (DSC, "source", "backup"))
            incoming = [
                source_name
                for source_name, source_parent, _ in operations
                if source_parent == "incoming"
            ]
            self.assertLess(incoming.index(ORIG), incoming.index(DSC))
            self.assertLess(incoming.index(DEBIAN_TAR), incoming.index(DSC))

    def test_publication_failure_restores_owned_set(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "source"
            first = make_stage(root, "first")
            SOURCE.publish_staged_set(first, destination)
            before = snapshot(destination)
            second = make_stage(root, "second")
            publish_count = 0

            def flaky_replace(source, target):
                nonlocal publish_count
                if source.parent.name == "incoming":
                    publish_count += 1
                    if publish_count == 3:
                        raise OSError("injected publication failure")
                SOURCE._replace_path(source, target)

            with self.assertRaisesRegex(
                SOURCE.SourcePackageError, "prior owned set restored"
            ):
                SOURCE.publish_staged_set(
                    second,
                    destination,
                    replace_path=flaky_replace,
                )
            self.assertEqual(snapshot(destination), before)

    def test_generation_failure_leaves_existing_output_untouched(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "source"
            first = make_stage(root, "first")
            SOURCE.publish_staged_set(first, destination)
            before = snapshot(destination)
            with patch.object(
                SOURCE,
                "build_source_stage",
                side_effect=SOURCE.SourcePackageError("injected generation failure"),
            ):
                with self.assertRaisesRegex(
                    SOURCE.SourcePackageError, "injected generation failure"
                ):
                    SOURCE.generate_source(destination)
            self.assertEqual(snapshot(destination), before)

    def test_prepublication_failure_leaves_existing_output_untouched(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            destination = root / "source"
            first = make_stage(root, "first")
            SOURCE.publish_staged_set(first, destination)
            before = snapshot(destination)
            second = make_stage(root, "second")
            with patch.object(SOURCE, "build_source_stage", return_value=second):
                with patch.object(
                    SOURCE,
                    "validate_staged_set",
                    side_effect=SOURCE.SourcePackageError(
                        "injected validation failure"
                    ),
                ):
                    with self.assertRaisesRegex(
                        SOURCE.SourcePackageError,
                        "injected validation failure",
                    ):
                        SOURCE.generate_source(destination)
            self.assertEqual(snapshot(destination), before)


class ArchiveSafetyTest(unittest.TestCase):
    def test_parent_traversal_member_is_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            archive = Path(work) / "unsafe.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                info = tarfile.TarInfo("../escape")
                payload = b"unsafe"
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))
            with self.assertRaisesRegex(
                SOURCE.SourcePackageError, "unsafe archive member"
            ):
                SOURCE._validated_tar_members(
                    archive,
                    expected_root="perfetto-deadbeef",
                )


if __name__ == "__main__":
    unittest.main()
