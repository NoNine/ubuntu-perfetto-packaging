# Build Interfaces

This directory contains the package workflow entry point and its operational
documentation. Requirements, validation gates, and evidence rules remain owned
by the [PRD](../docs/prd.md), [packaging design](../docs/ubuntu-perfetto-packaging-design.md),
[implementation plan](../docs/planning/implementation-plan.md), and
[test contract](../docs/test-contract.md).

## Package Commands

Generate the canonical source package:

```bash
python3 build/package.py source --out-dir out/debian-source
```

Build a target from the canonical source directory:

```bash
python3 build/package.py build --target linux-amd64 \
  --source-dir out/debian-source
python3 build/package.py build --target linux-arm64 \
  --source-dir out/debian-source
```

`--source-dir` identifies the directory containing
`perfetto_57.2-1.dsc`, not an extracted source tree.

During Step 00 these commands validate their arguments but intentionally exit
with status 3. Source generation belongs to Step 01; architecture builds belong
to Steps 02 and 03.

## Output Layout

```text
out/debian-source/                 canonical .dsc and referenced files
out/linux-amd64/debian/dist/       native amd64 binary-package outputs
out/linux-arm64/debian/dist/       cross-built arm64 binary-package outputs
out/tooling/perfetto-v57.2/        v57.2 host-side analysis dependency
```

`out/` contains disposable working artifacts. Acceptance evidence belongs under
the sequence-stamped campaign roots defined by the implementation plan.
