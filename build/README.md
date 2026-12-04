# Build Interfaces

This directory contains the package workflow entry point and its operational
documentation. Requirements, validation gates, and evidence rules remain owned
by the [PRD](../docs/prd.md), [packaging design](../docs/ubuntu-perfetto-packaging-design.md),
[implementation plan](../docs/planning/implementation-plan.md), and
[test contract](../docs/test-contract.md).

## Package Commands

Generate the canonical source package:

```bash
python3 build/package.py source --out-dir out/debian-source [--no-clobber]
```

The source command stages and validates the complete source set before
publishing anything. An absent output directory is created. An existing output
path must be a directory. By default, the command replaces only its owned
files:

```text
perfetto_<version>.dsc
perfetto_<upstream-version>.orig.tar.gz
perfetto_<version>.debian.tar.xz
source-report.json
CHECKSUMS.sha256
```

Unrelated files are preserved. `--no-clobber` fails with status 1 before any
change when an owned file already exists. Symlinks and non-regular files at
owned paths are conflicts in either mode.

Build a target from the canonical source directory:

```bash
python3 build/package.py build --target linux-amd64 \
  --source-dir out/debian-source
python3 build/package.py build --target linux-arm64 \
  --source-dir out/debian-source
```

`--source-dir` identifies the directory containing
`perfetto_57.2-1.dsc`, not an extracted source tree.

The upstream Perfetto identity is defined only by
[`perfetto-pin.json`](perfetto-pin.json). Debian source names, versions, and
Build-Depends are read independently from the packaging tree under
`build/package/debian/`.

The amd64 build command is implemented. It verifies the canonical source
inventory, extracts the `.dsc` into a fresh temporary directory, checks the
declared Build-Depends, and runs `dpkg-buildpackage -us -uc -b` natively. The
complete output set is staged and validated before publication; a failed build
does not replace the previous owned output files. Auto-generated debug-symbol
packages are disabled because they are not part of the binary deliverable.

The arm64 command remains an intentional status-3 stub until Step 03.

## Package Acceptance

`tests/acceptance/binary-package.py` executes the binary-package cases selected
by a step. It stages the exact package artifacts under a campaign run root,
records input and environment manifests, writes one result and bounded log per
case, and produces `EVIDENCE-CHECKSUMS.sha256`.

```bash
python3 tests/acceptance/binary-package.py \
  --target amd64 \
  --source-dir out/debian-source \
  --package-dir out/linux-amd64/debian/dist \
  --run-root <campaign-run-root>
```

Omit `--case` to run all binary cases in dependency order, or repeat `--case`
with a case ID for a dependency-aware rerun. The source runner must first
produce `SRC-001` and `SRC-002` results in the same run root.

## Output Layout

```text
out/debian-source/                 canonical .dsc and referenced files
out/linux-amd64/debian/dist/       amd64 packages, changes, buildinfo, report
out/linux-arm64/debian/dist/       cross-built arm64 binary-package outputs
out/tooling/perfetto-v57.2/        v57.2 host-side analysis dependency
```

`out/` contains disposable working artifacts. Acceptance evidence belongs under
the sequence-stamped campaign roots defined by the implementation plan.
