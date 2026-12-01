#!/usr/bin/env python3
"""Debian source-package and architecture-build command interface."""

import argparse
import sys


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
    return parser


def main():
    args = build_parser().parse_args()
    if args.command == "source":
        print(
            "error: source-package generation is implemented in Step 01",
            file=sys.stderr,
        )
    else:
        print(
            f"error: {args.target} binary-package builds are implemented in Step 02",
            file=sys.stderr,
        )
    return 3


if __name__ == "__main__":
    sys.exit(main())
