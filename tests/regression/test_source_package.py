#!/usr/bin/env python3
"""Regression checks for source-package pin and publication behavior."""

import hashlib
import http.client
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build"
sys.path.insert(0, str(BUILD))

import packaging_common as COMMON
import output_layout as LAYOUT
import source_build as SOURCE_BUILD
import source_input as SOURCE_INPUT
import source_model as MODEL
import source_package as SOURCE


DSC = "perfetto_57.2-1.dsc"
ORIG = "perfetto_57.2.orig.tar.gz"
DEBIAN_TAR = "perfetto_57.2-1.debian.tar.xz"
OWNED = [
    ORIG,
    DEBIAN_TAR,
    DSC,
    SOURCE_BUILD.SOURCE_REPORT_NAME,
    SOURCE_BUILD.CHECKSUMS_NAME,
]


def make_stage(root: Path, label: str = "new") -> Path:
    stage = root / f"stage-{label}"
    stage.mkdir()
    for index, name in enumerate(OWNED):
        (stage / name).write_text(f"{label}-{index}-{name}\n", encoding="utf-8")
    return stage


def make_pin(payload: bytes) -> MODEL.PerfettoPin:
    return MODEL.PerfettoPin(
        schema_version=1,
        project="perfetto",
        tag="v57.2",
        upstream_version="57.2",
        commit="a" * 40,
        release_date="2026-07-07",
        source_url="https://example.invalid/perfetto",
        archive_url="https://example.invalid/perfetto.tar.gz",
        archive_size=len(payload),
        archive_sha256=hashlib.sha256(payload).hexdigest(),
        source_directory="perfetto-57.2",
        spot_checks={"BUILD.gn": "b" * 64},
    )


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
        fields = COMMON.parse_deb822(
            "Fields:\n"
            " first value\n"
            " second value\n"
            "Other: value\n"
        )
        self.assertEqual(fields["Fields"], "first value\nsecond value")

    def test_upstream_values_drive_manifest_and_orig_name(self):
        data = json.loads(MODEL.DEFAULT_PIN_PATH.read_text(encoding="utf-8"))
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
            pin = MODEL.PerfettoPin.load(pin_path)
        metadata = MODEL.DebianMetadata(
            source="perfetto",
            version="99.1-7",
            build_depends="debhelper-compat (= 13)",
        )
        dsc, orig, debian = MODEL.expected_canonical_names(metadata, pin)
        self.assertEqual(pin.archive_url, data["archive_url"])
        self.assertEqual(dsc, "perfetto_99.1-7.dsc")
        self.assertEqual(orig, "perfetto_99.1.orig.tar.gz")
        self.assertEqual(debian, "perfetto_99.1-7.debian.tar.xz")

    def test_debian_revision_does_not_change_upstream_pin(self):
        pin = MODEL.PerfettoPin.load()
        first = MODEL.DebianMetadata("perfetto", "57.2-1", "debhelper-compat (= 13)")
        second = MODEL.DebianMetadata("perfetto", "57.2-2", "debhelper-compat (= 13)")
        self.assertEqual(
            MODEL.expected_canonical_names(first, pin)[1],
            MODEL.expected_canonical_names(second, pin)[1],
        )

    def test_manifest_rejects_debian_metadata(self):
        data = json.loads(MODEL.DEFAULT_PIN_PATH.read_text(encoding="utf-8"))
        data["package_version"] = "57.2-1"
        with tempfile.TemporaryDirectory() as work:
            pin_path = Path(work) / "pin.json"
            pin_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(
                COMMON.SourcePackageError, "manifest keys mismatch"
            ):
                MODEL.PerfettoPin.load(pin_path)

    def test_manifest_rejects_bad_archive_hash(self):
        data = json.loads(MODEL.DEFAULT_PIN_PATH.read_text(encoding="utf-8"))
        data["archive_sha256"] = "not-a-hash"
        with tempfile.TemporaryDirectory() as work:
            pin_path = Path(work) / "pin.json"
            pin_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(COMMON.SourcePackageError, "archive_sha256"):
                MODEL.PerfettoPin.load(pin_path)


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
                COMMON.SourcePackageError, "refusing to clobber"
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
                COMMON.SourcePackageError, "not a regular file"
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
                COMMON.SourcePackageError, "not a regular file"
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
                COMMON.SourcePackageError, "not a directory"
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
                COMMON.SourcePackageError, "prior owned set restored"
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
            out_root = root / "out"
            destination = out_root / "debian-source"
            first = make_stage(root, "first")
            SOURCE.publish_staged_set(first, destination)
            before = snapshot(destination)
            with patch.object(
                SOURCE,
                "build_source_stage",
                side_effect=COMMON.SourcePackageError("injected generation failure"),
            ):
                with self.assertRaisesRegex(
                    COMMON.SourcePackageError, "injected generation failure"
                ):
                    SOURCE.generate_source(out_root)
            self.assertEqual(snapshot(destination), before)

    def test_prepublication_failure_leaves_existing_output_untouched(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            out_root = root / "out"
            destination = out_root / "debian-source"
            first = make_stage(root, "first")
            SOURCE.publish_staged_set(first, destination)
            before = snapshot(destination)
            second = make_stage(root, "second")
            with patch.object(SOURCE, "build_source_stage", return_value=second):
                with patch.object(
                    SOURCE,
                    "inspect_source_artifacts",
                    side_effect=COMMON.SourcePackageError(
                        "injected validation failure"
                    ),
                ):
                    with self.assertRaisesRegex(
                        COMMON.SourcePackageError,
                        "injected validation failure",
                    ):
                        SOURCE.generate_source(out_root)
            self.assertEqual(snapshot(destination), before)

    def test_generation_uses_output_root_for_cache_and_release(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            out_root = root / "package-output"
            stage = make_stage(root)
            inspection = MODEL.SourceInspection(
                source="perfetto",
                version="57.2-1",
                build_depends="debhelper-compat (= 13)",
                canonical_hashes={},
                debian_inventory={},
            )
            with (
                patch.object(
                    SOURCE,
                    "build_source_stage",
                    return_value=stage,
                ) as build,
                patch.object(
                    SOURCE,
                    "inspect_source_artifacts",
                    return_value=inspection,
                ),
                patch.object(SOURCE, "publish_staged_set") as publish_source,
            ):
                SOURCE.generate_source(
                    out_root,
                    refresh_source_archive=True,
                )
            self.assertEqual(
                build.call_args.kwargs["cache_dir"],
                out_root / "downloads" / "source",
            )
            self.assertTrue(build.call_args.kwargs["refresh_source_archive"])
            self.assertNotIn("archive_path", build.call_args.kwargs)
            self.assertEqual(
                publish_source.call_args.args[1],
                out_root / "debian-source",
            )
            layout = LAYOUT.OutputLayout(out_root)
            self.assertTrue(
                layout.release_archive_path(
                    inspection.source,
                    inspection.version,
                    "source",
                ).is_file()
            )
            self.assertTrue(
                layout.release_checksum_path(
                    inspection.source,
                    inspection.version,
                    "source",
                ).is_file()
            )

    def test_no_clobber_checks_release_before_source_publication(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            out_root = root / "package-output"
            stage = make_stage(root)
            inspection = MODEL.SourceInspection(
                source="perfetto",
                version="57.2-1",
                build_depends="debhelper-compat (= 13)",
                canonical_hashes={},
                debian_inventory={},
            )
            layout = LAYOUT.OutputLayout(out_root)
            layout.release_dir.mkdir(parents=True)
            archive = layout.release_archive_path(
                inspection.source,
                inspection.version,
                "source",
            )
            checksum = layout.release_checksum_path(
                inspection.source,
                inspection.version,
                "source",
            )
            archive.write_text("existing archive\n", encoding="utf-8")
            checksum.write_text("existing checksum\n", encoding="utf-8")
            with (
                patch.object(
                    SOURCE,
                    "build_source_stage",
                    return_value=stage,
                ),
                patch.object(
                    SOURCE,
                    "inspect_source_artifacts",
                    return_value=inspection,
                ),
                patch.object(SOURCE, "publish_staged_set") as publish_source,
            ):
                with self.assertRaisesRegex(
                    COMMON.PackagingError,
                    "refusing to clobber",
                ):
                    SOURCE.generate_source(out_root, no_clobber=True)
            publish_source.assert_not_called()
            self.assertFalse(layout.source_dir.exists())
            self.assertEqual(
                archive.read_text(encoding="utf-8"),
                "existing archive\n",
            )
            self.assertEqual(
                checksum.read_text(encoding="utf-8"),
                "existing checksum\n",
            )


class SourceArchiveCacheTest(unittest.TestCase):
    def test_valid_cache_hit_does_not_download(self):
        payload = b"pinned upstream archive"
        pin = make_pin(payload)
        with tempfile.TemporaryDirectory() as work:
            cache = Path(work) / "cache"
            cache.mkdir()
            cached = SOURCE_INPUT.source_archive_cache_path(pin, cache)
            cached.write_bytes(payload)
            with patch.object(SOURCE_INPUT, "download_archive") as download:
                acquired = SOURCE_INPUT.acquire_source_archive(
                    pin,
                    cache_dir=cache,
                )
            self.assertEqual(acquired, cached)
            download.assert_not_called()

    def test_missing_cache_downloads_once_and_atomically_publishes(self):
        payload = b"pinned upstream archive"
        pin = make_pin(payload)
        real_replace = os.replace
        with tempfile.TemporaryDirectory() as work:
            cache = Path(work) / "cache"
            cached = SOURCE_INPUT.source_archive_cache_path(pin, cache)
            downloads = []

            def download(_pin, destination):
                downloads.append(destination)
                self.assertEqual(destination.parent, cache)
                self.assertRegex(destination.name, r"^\.perfetto-.*\.tmp$")
                destination.write_bytes(payload)

            with patch.object(
                SOURCE_INPUT,
                "download_archive",
                side_effect=download,
            ):
                with patch.object(
                    SOURCE_INPUT.os,
                    "replace",
                    wraps=real_replace,
                ) as replace:
                    acquired = SOURCE_INPUT.acquire_source_archive(
                        pin,
                        cache_dir=cache,
                    )

            self.assertEqual(len(downloads), 1)
            self.assertEqual(acquired, cached)
            self.assertEqual(cached.read_bytes(), payload)
            self.assertEqual([path for path in cache.iterdir()], [cached])
            replace.assert_called_once_with(downloads[0], cached)

    def test_invalid_existing_cache_entries_are_rejected(self):
        payload = b"pinned upstream archive"
        pin = make_pin(payload)
        cases = ("corrupt", "wrong-size", "symlink", "fifo")
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                cache = root / "cache"
                cache.mkdir()
                cached = SOURCE_INPUT.source_archive_cache_path(pin, cache)
                if case == "corrupt":
                    cached.write_bytes(b"x" * len(payload))
                elif case == "wrong-size":
                    cached.write_bytes(payload + b"extra")
                elif case == "symlink":
                    target = root / "target"
                    target.write_bytes(payload)
                    cached.symlink_to(target)
                else:
                    os.mkfifo(cached)

                with patch.object(SOURCE_INPUT, "download_archive") as download:
                    with self.assertRaises(COMMON.SourcePackageError):
                        SOURCE_INPUT.acquire_source_archive(
                            pin,
                            cache_dir=cache,
                        )
                download.assert_not_called()

    def test_refresh_replaces_corrupt_regular_cache_entry(self):
        payload = b"pinned upstream archive"
        pin = make_pin(payload)
        with tempfile.TemporaryDirectory() as work:
            cache = Path(work) / "cache"
            cache.mkdir()
            cached = SOURCE_INPUT.source_archive_cache_path(pin, cache)
            cached.write_bytes(b"corrupt")

            def download(_pin, destination):
                destination.write_bytes(payload)

            with patch.object(
                SOURCE_INPUT,
                "download_archive",
                side_effect=download,
            ) as downloader:
                acquired = SOURCE_INPUT.acquire_source_archive(
                    pin,
                    refresh_source_archive=True,
                    cache_dir=cache,
                )

            self.assertEqual(acquired, cached)
            self.assertEqual(cached.read_bytes(), payload)
            downloader.assert_called_once()

    def test_invalid_download_is_not_published(self):
        payload = b"pinned upstream archive"
        pin = make_pin(payload)
        with tempfile.TemporaryDirectory() as work:
            cache = Path(work) / "cache"
            cached = SOURCE_INPUT.source_archive_cache_path(pin, cache)

            def download(_pin, destination):
                destination.write_bytes(b"invalid")

            with patch.object(
                SOURCE_INPUT,
                "download_archive",
                side_effect=download,
            ):
                with self.assertRaisesRegex(
                    COMMON.SourcePackageError,
                    "size mismatch",
                ):
                    SOURCE_INPUT.acquire_source_archive(
                        pin,
                        cache_dir=cache,
                    )

            self.assertFalse(cached.exists())
            self.assertEqual(list(cache.iterdir()), [])

    def test_truncated_download_is_reported_and_not_published(self):
        payload = b"pinned upstream archive"
        pin = make_pin(payload)

        class TruncatedResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, _size=-1):
                raise http.client.IncompleteRead(b"partial")

        with tempfile.TemporaryDirectory() as work:
            cache = Path(work) / "cache"
            with patch.object(
                SOURCE_INPUT.urllib.request,
                "urlopen",
                return_value=TruncatedResponse(),
            ):
                with self.assertRaisesRegex(
                    COMMON.SourcePackageError,
                    "cannot download pinned upstream archive",
                ):
                    SOURCE_INPUT.acquire_source_archive(
                        pin,
                        cache_dir=cache,
                    )

            self.assertEqual(list(cache.iterdir()), [])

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
                COMMON.SourcePackageError, "unsafe archive member"
            ):
                SOURCE_INPUT.validated_tar_members(
                    archive,
                    expected_root="perfetto-deadbeef",
                )


if __name__ == "__main__":
    unittest.main()
