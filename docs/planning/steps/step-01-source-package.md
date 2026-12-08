# Step 01: Canonical Source Package

Status: complete

## Objective

Create the canonical Debian source-package set from the pinned Perfetto
archive and the new project's Debian metadata. The source package is the
project's primary deliverable and the only source input used by both
architecture builds.

## Design Coverage

- [PRD Sections 4.1 and 4.2](../../prd.md)
- [Packaging design Sections 2-5 and 8.1](../../ubuntu-perfetto-packaging-design.md)

## Entry Criteria

- Step 00 is complete.
- The test contract defines source-package integrity checks.
- The builder records access to the pinned source and declared
  `Build-Depends`.
- No architecture binary package is required to generate the source package.

## Work

- Implement the `source` subcommand from the Step 00 interface.
- Acquire the pinned Perfetto `v57.2` archive from the design-owned source
  location and verify its provenance.
- Create the pristine upstream `.orig` archive without applying source
  patches.
- Add the new project's Debian packaging tree and generate:
  - `perfetto_57.2-1.dsc`;
  - `perfetto_57.2.orig.tar.gz`;
  - `perfetto_57.2-1.debian.tar.xz`.
- Verify `.dsc` referenced-file checksums and source-format metadata through
  `SRC-001`.
- Extract the generated `.dsc` in a clean temporary directory through
  `SRC-002` and confirm that it reproduces the expected upstream source and
  Debian packaging tree.
- Record declared `Build-Depends` and fail if packaging requires an
  undeclared project-local tool or prior build output.
- Publish the canonical source set under `<out>/debian-source/` with a source
  report and checksum inventory.

## Required Test Cases

The following cases from the
[acceptance test contract](../../test-contract.md) gate this step:

- `SRC-001`
- `SRC-002`

Both must pass or have an explicitly authorized qualification before this step
is accepted.

## Runnable Checkpoints

1. **Source generation:** one command produces the complete source-package
   set.
2. **Source verification:** one command verifies filenames, checksums,
   version, pin, source format, and referenced files.
3. **Clean extraction:** `dpkg-source -x` succeeds outside the project build
   tree and yields the expected `debian/` contents.

The source-generation command is:

```bash
python3 build/package.py source [--out <out>] [--no-clobber]
```

The command stages the complete source set, trusts successful `dpkg-source -b`
output, verifies its exact owned inventory, and records canonical hashes before
publication. `SRC-001` independently verifies the published manifest and
`SRC-002` performs clean extraction. An absent output directory is created; an
existing output path must be a directory. Its owned inventory is the `.dsc`,
`.orig.tar.gz`, `.debian.tar.xz`, `source-report.json`, and
`CHECKSUMS.sha256`. The default replaces only owned regular files and preserves
unrelated files.
`--no-clobber` fails with status 1 before any change when an owned path already
exists. Symlinks and non-regular files at owned paths are always conflicts.
Tarballs are published before the `.dsc`; an existing `.dsc` is hidden before
its referenced tarballs are replaced. `--no-clobber` also covers the source
release bundle and checksum sidecar under `<out>/release/`.

## Verification And Exit Criteria

- All three source-package files exist with expected names.
- The `.dsc` checksums match the `.orig.tar.gz` and `.debian.tar.xz`.
- Clean extraction succeeds without modifying repository files.
- The package version and Perfetto pin match the packaging design.
- The extracted package declares the design-owned `Build-Depends`.
- No source patch, generated binary, or prior architecture build is hidden in
  the source package.
- The source checksum inventory is complete.

## Artifact Handoff

Step 02 receives the exact `<out>/debian-source/` path, source checksum
inventory, source report, source release bundle and sidecar, and test-contract
result for Step 01.

## Evidence

Expected evidence is recorded in the campaign run root or roots linked from
`project-state/execution-status.md` and includes the source manifest,
checksums, extraction report, package metadata, and bounded logs.

## Execution Record

- 2026-12-04: Generated and accepted the canonical source package from the
  upstream-only Perfetto pin in `build/perfetto-pin.json`. `SRC-001` and
  `SRC-002` passed for `perfetto_57.2-1.dsc`,
  `perfetto_57.2.orig.tar.gz`, and `perfetto_57.2-1.debian.tar.xz`.
  Canonical SHA-256 values are:
  - `5b6131e12bcaf6431a9f7bed1ccc76f943e41a21afefc23fce042eaeefe83910`
    for the `.dsc`;
  - `244a6b1284ac1f9932bf1aae93cd55db0d77aa199ede27b050e4e219a4287b74`
    for the upstream tarball;
  - `a9d5e49b1f6cecd0948af57b6651f7cc325818fc4f3d17ecb4dff996518d0c14`
    for the Debian changes tarball.

  Accepted campaign:
  `0004-step-01-source-package-final-20261204T091449Z`. The source handoff is
  `out/debian-source/`.
