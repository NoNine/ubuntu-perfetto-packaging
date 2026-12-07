# Step 03: arm64 Package Acceptance

Status: pending

## Objective

Cross-build the arm64 `perfetto` and `perfetto-dev` packages from the exact
canonical source package accepted for amd64, then install and smoke-test them
on the supported Ubuntu 22.04 arm64 target.

## Design Coverage

- [PRD Sections 4.2-4.6 and 5](../../prd.md)
- [Packaging design Sections 2, 8.4, and 10.2](../../ubuntu-perfetto-packaging-design.md)

## Entry Criteria

- Step 02 is complete.
- The canonical source-package checksums are unchanged from Step 01.
- The amd64 builder has the recorded arm64 cross toolchain and target
  development libraries.
- The AD1000 target is clean or has explicitly recorded package state and is
  reachable through the approved transport.
- Target tracefs, scheduler events, clock state, and required policy are
  recorded.

## Work

- Run the explicit cross-build dependency preflight: host-architecture
  `Build-Depends`, required `:arm64` libraries, cross compiler tuple, and the
  documented reason `dpkg-checkbuilddeps -a arm64` cannot be used unchanged.
- Use the architecture-scoped `out/linux-arm64/debian/build/` workspace with
  the same source marker, incremental reuse, and clean-build selection applied
  to amd64.
- Execute the design-owned `dpkg-buildpackage -a arm64 -d` cross-build.
- Produce the arm64 runtime and development `.deb` files, `.buildinfo`, and
  `.changes`.
- Verify source-package checksums consumed by this build equal Step 01 and
  inspect all package architecture metadata, ELF files, static libraries, and
  dependencies for arm64 correctness.
- Transfer the exact arm64 `.deb` files and checksum inventory to the target
  using the approved transport.
- Install the exact packages on the target, then run the same installed unit,
  command-version, service, socket, system-trace, SDK, and purge checks used
  by Step 02.
- Finalize traces on the target. Analyze them there with the native `v57.2`
  Trace Processor installed at `/usr/local/bin/trace_processor_shell`, and
  record architecture, OS, kernel, producer, config, and loss metadata.
- Restore or record the target package state required by the test contract.

## Required Test Cases

The following cases from the
[acceptance test contract](../../test-contract.md) gate this step:

- `SRC-001`
- `SRC-002`
- `PKG-001`
- `PKG-002`
- `PKG-003`
- `SVC-001`
- `SVC-002`
- `CAP-001`
- `SDK-001`
- `SDK-002`
- `LIF-001`
- `LIF-002`

All must pass or have an explicitly authorized qualification before this step
is accepted.

## Runnable Checkpoints

1. **Cross-build preflight:** explicit dependency and compiler checks pass or
   name the blocker.
2. **Build:** one command produces source-derived arm64 `.deb` files.
3. **Static acceptance:** binary packages are arm64-only and match the source
   and package contracts.
4. **Target integration:** the exact packages install; installed units and
   command versions pass validation; and services expose the expected
   sockets.
5. **Target smokes:** system and SDK traces contain expected evidence with
   zero nonzero `data_loss`.
6. **Lifecycle and transfer:** purge behavior passes and all evidence is
   returned with matching checksums.

## Verification And Exit Criteria

- The arm64 build consumes exactly the same source-package checksums as the
  amd64 checkpoint.
- The cross-build preflight and retained `-d` rationale are recorded.
- Every executable and target library in the binary packages is arm64, with no
  amd64 leakage.
- Package, service, socket, tracing, SDK, and purge checks pass on AD1000.
- Target-finalized traces retain matching checksums and successfully parse
  with the native target `v57.2` Trace Processor.
- Loss statistics show zero nonzero `data_loss`.

## Artifact Handoff

Step 04 receives:

- the unchanged canonical source set and checksums;
- amd64 and arm64 package checksum inventories;
- both architecture package-static and installed-integration evidence;
- system/SDK trace artifacts and loss results;
- target metadata and bounded logs;
- explicit blockers or qualified exceptions.

## Evidence

Expected evidence is recorded in the campaign run root or roots linked from
`project-state/execution-status.md` and includes cross-build preflight,
package reports, transfer checksums, target preflight, service/socket output,
traces and manifests, loss statistics, purge results, and bounded logs.

## Execution Record

To be recorded when this step executes.
