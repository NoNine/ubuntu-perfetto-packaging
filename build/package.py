#!/usr/bin/env python3
"""Debian source-package and architecture-build command interface."""

import argparse
from pathlib import Path
import sys

from binary_package import build_linux_amd64, build_linux_arm64
from packaging_common import PackagingError
from source_package import generate_source


def build_parser():
    parser = argparse.ArgumentParser(
        description="Generate or build the canonical Perfetto Debian package."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    source = subparsers.add_parser(
        "source",
        help="generate the canonical Debian source-package set",
    )
    source.add_argument(
        "--out-dir",
        required=True,
        help="directory that will receive the canonical source-package set",
    )
    source.add_argument(
        "--no-clobber",
        action="store_true",
        help="fail if any file owned by the source package already exists",
    )
    archive_options = source.add_mutually_exclusive_group()
    archive_options.add_argument(
        "--archive-path",
        type=Path,
        help="use and verify a preloaded pinned upstream archive",
    )
    archive_options.add_argument(
        "--refresh-source-archive",
        action="store_true",
        help="download and replace the cached pinned upstream archive",
    )

    build = subparsers.add_parser(
        "build",
        help="build one target-architecture binary package set",
    )
    build.add_argument(
        "--target",
        required=True,
        choices=("linux-amd64", "linux-arm64"),
        help="target architecture",
    )
    build.add_argument(
        "--source-dir",
        required=True,
        help="directory containing the canonical .dsc source-package set",
    )
    build.add_argument(
        "--clean",
        action="store_true",
        help="discard the target build cache and perform a clean build",
    )
    return parser


def main():
    args = build_parser().parse_args()
    if args.command == "source":
        try:
            inspection = generate_source(
                Path(args.out_dir),
                no_clobber=args.no_clobber,
                archive_path=args.archive_path,
                refresh_source_archive=args.refresh_source_archive,
                command=" ".join([sys.executable, *sys.argv]),
            )
        except (PackagingError, OSError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        print("source package: pass")
        for name, digest in sorted(inspection.canonical_hashes.items()):
            print(f"{digest}  {name}")
        return 0
    if args.target in ("linux-amd64", "linux-arm64"):
        try:
            build = (
                build_linux_amd64
                if args.target == "linux-amd64"
                else build_linux_arm64
            )
            inspection = build(
                Path(args.source_dir),
                command=" ".join([sys.executable, *sys.argv]),
                clean=args.clean,
            )
        except (PackagingError, OSError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        print(f"binary package: pass ({inspection.target})")
        for name, digest in sorted(inspection.artifacts.items()):
            print(f"{digest}  {name}")
        return 0
    raise AssertionError(f"unhandled target: {args.target}")


if __name__ == "__main__":
    sys.exit(main())
