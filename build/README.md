# Build Interfaces

This directory contains the package workflow entry point and its operational
documentation. Requirements, validation gates, and evidence rules remain owned
by the [PRD](../docs/prd.md), [packaging design](../docs/ubuntu-perfetto-packaging-design.md),
[implementation plan](../docs/planning/implementation-plan.md), and
[test contract](../docs/test-contract.md).

## Package Commands

Generate the canonical source package:

```bash
python3 build/package.py source --out-dir out/debian-source \
  [--archive-path PATH | --refresh-source-archive] [--no-clobber]
```

The source command trusts successful `dpkg-source -b` output, requires the
exact owned inventory, and records the canonical artifact hashes before
publishing anything. Independent manifest verification and clean extraction
belong to `SRC-001` and `SRC-002`. An absent output directory is created. An
existing output path must be a directory. By default, the command replaces
only its owned files:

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

By default, the command verifies and reuses the pinned upstream archive at
`out/downloads/source/<project>-<commit>.tar.gz`. The cache entry must be a
regular, non-symlink file matching the size and SHA-256 in
[`perfetto-pin.json`](perfetto-pin.json). A missing entry is downloaded to a
unique temporary file in that directory, verified, and atomically renamed. An
invalid entry fails the command; `--refresh-source-archive` intentionally
downloads a replacement. `--archive-path PATH` instead verifies and uses a
preloaded archive without reading or populating the cache. The two options are
mutually exclusive.

The cached upstream archive is builder-local, disposable state. It is not the
canonical Debian `.orig.tar.gz` generated from the verified source tree and
published under `out/debian-source/`.

Build a target from the canonical source directory:

```bash
python3 build/package.py build --target linux-amd64 \
  --source-dir out/debian-source [--clean]
python3 build/package.py build --target linux-arm64 \
  --source-dir out/debian-source [--clean]
```

`--source-dir` identifies the directory containing
`perfetto_57.2-1.dsc`, not an extracted source tree.

The upstream Perfetto identity is defined only by
[`perfetto-pin.json`](perfetto-pin.json). Debian source names, versions, and
Build-Depends are read independently from the packaging tree under
`build/package/debian/`.

Both target commands are implemented. Each target uses a persistent workspace
under `out/<target>/debian/build/` containing the extracted source tree,
GN/Ninja state, and a `source.sha256` marker. A matching marker reuses the
workspace with `dpkg-buildpackage -nc -us -uc -b`; a missing or mismatched
marker, invalid extracted metadata, or `--clean` performs a clean extraction
and build. Toolchain or dependency changes require `--clean`.

The arm64 target uses the design-owned cross command
`dpkg-buildpackage -us -uc -b -a arm64 -d`. Its preflight validates the native
Build-Depends, enabled arm64 architecture, required target development
libraries, `aarch64-linux-gnu` compiler commands, and a compiled AArch64 probe.
The resulting `build-report.json` records those checks and the explicit reason
the unmodified `dpkg-checkbuilddeps -a arm64` path is not used.

The build checks the declared Build-Depends, removes previous expected package
outputs, requires the expected `.deb`, `.buildinfo`, and `.changes` files, and
publishes only that owned set. Successful Debian tooling is authoritative for
the internal metadata in those files; package architecture, dependency, and
version qualification belongs to `PKG-002`. A failed build does not replace
the previous owned output files. `build-report.json` records the selected
clean or incremental build mode. Auto-generated debug-symbol packages are
disabled because they are not part of the binary deliverable.

## Package Acceptance

`tests/acceptance/run_binary_package.py` executes the binary-package cases
selected by a step on the current amd64 or arm64 environment. It stages the
exact package artifacts under a campaign run root, records input and
environment manifests, writes one result and bounded log per case, and
produces `EVIDENCE-CHECKSUMS.sha256`. The runner invokes
`/usr/local/bin/trace_processor_shell`, installed from the architecture-native
official Perfetto release asset.

```bash
python3 tests/acceptance/run_binary_package.py \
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
out/downloads/source/              verified upstream archive cache
out/linux-amd64/debian/build/      persistent amd64 source and GN/Ninja cache
out/linux-amd64/debian/dist/       amd64 packages, changes, buildinfo, report
out/linux-arm64/debian/build/      persistent arm64 source and GN/Ninja cache
out/linux-arm64/debian/dist/       cross-built arm64 binary-package outputs
/usr/local/bin/trace_processor_shell  native v57.2 acceptance analysis tool
```

`out/` contains disposable working artifacts. The target build directories are
builder-owned caches and may be removed safely with `--clean`; no build
directory content is acceptance evidence. Acceptance evidence belongs under the
sequence-stamped campaign roots defined by the implementation plan.
