#!/usr/bin/env python3
"""Regression checks for deterministic release bundle creation."""

from __future__ import annotations

import sys
import tarfile
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build"))

import packaging_common as COMMON
import release_bundle as RELEASE


NAMES = (
    "artifact-one.txt",
    "artifact-two.deb",
    "CHECKSUMS.sha256",
)


def make_input(root: Path) -> Path:
    stage = root / "input"
    stage.mkdir()
    for index, name in enumerate(NAMES):
        (stage / name).write_bytes(f"artifact-{index}\n".encode())
    return stage


class ReleaseBundleTest(unittest.TestCase):
    def test_bundle_inventory_and_metadata_are_contract_controlled(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source = make_input(root)
            release_stage = root / "release-stage"
            archive_name, checksum_name = RELEASE.stage_release_bundle(
                source,
                release_stage,
                stem="perfetto-57.2-1-source",
                owned_names=NAMES,
                source_date_epoch=1_783_382_400,
            )
            archive = release_stage / archive_name
            checksum = release_stage / checksum_name
            digest = COMMON.sha256_file(archive)
            self.assertEqual(
                checksum.read_text(encoding="utf-8"),
                f"{digest}  {archive_name}\n",
            )
            with tarfile.open(archive, mode="r:gz") as bundle:
                members = bundle.getmembers()
            self.assertEqual(
                [member.name for member in members],
                [
                    "perfetto-57.2-1-source",
                    *(
                        f"perfetto-57.2-1-source/{name}"
                        for name in sorted(NAMES)
                    ),
                ],
            )
            self.assertTrue(members[0].isdir())
            self.assertTrue(all(member.isreg() for member in members[1:]))
            self.assertTrue(
                all(member.uid == 0 and member.gid == 0 for member in members)
            )
            self.assertTrue(
                all(member.mtime == 1_783_382_400 for member in members)
            )

    def test_repeated_bundle_generation_is_byte_identical(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source = make_input(root)
            digests = []
            for label in ("first", "second"):
                stage = root / label
                archive_name, _ = RELEASE.stage_release_bundle(
                    source,
                    stage,
                    stem="perfetto-57.2-1-source",
                    owned_names=NAMES,
                    source_date_epoch=1_783_382_400,
                )
                digests.append(COMMON.sha256_file(stage / archive_name))
            self.assertEqual(digests[0], digests[1])

    def test_extra_input_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source = make_input(root)
            (source / "unexpected.txt").write_text("unexpected\n", encoding="utf-8")
            with self.assertRaisesRegex(
                COMMON.PackagingError,
                "do not match",
            ):
                RELEASE.stage_release_bundle(
                    source,
                    root / "release-stage",
                    stem="perfetto-57.2-1-source",
                    owned_names=NAMES,
                    source_date_epoch=1_783_382_400,
                )

    def test_publication_no_clobber_preserves_existing_pair(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source = make_input(root)
            first = root / "first"
            names = RELEASE.stage_release_bundle(
                source,
                first,
                stem="perfetto-57.2-1-source",
                owned_names=NAMES,
                source_date_epoch=1_783_382_400,
            )
            destination = root / "release"
            RELEASE.publish_release_bundle(first, destination, names)
            before = {
                path.name: path.read_bytes()
                for path in destination.iterdir()
            }
            second = root / "second"
            RELEASE.stage_release_bundle(
                source,
                second,
                stem="perfetto-57.2-1-source",
                owned_names=NAMES,
                source_date_epoch=1_783_382_400,
            )
            with self.assertRaisesRegex(
                COMMON.PackagingError,
                "refusing to clobber",
            ):
                RELEASE.publish_release_bundle(
                    second,
                    destination,
                    names,
                    no_clobber=True,
                )
            self.assertEqual(
                {
                    path.name: path.read_bytes()
                    for path in destination.iterdir()
                },
                before,
            )


if __name__ == "__main__":
    unittest.main()
