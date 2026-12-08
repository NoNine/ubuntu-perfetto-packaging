# Step 03: arm64 Package Acceptance

Status: complete

## Objective

Build the arm64 `perfetto` and `perfetto-dev` packages in an
architecture-matched Ubuntu 22.04 arm64 environment from the exact canonical
source package accepted for amd64, then install and smoke-test them on the
supported Ubuntu 22.04 arm64 target.

## Design Coverage

- [PRD Sections 4.2-4.6 and 5](../../prd.md)
- [Packaging design Sections 2, 8.4, and 10.2](../../ubuntu-perfetto-packaging-design.md)

## Entry Criteria

- Step 02 is complete.
- The canonical source-package checksums are unchanged from Step 01.
- An Ubuntu 22.04 arm64 build environment is available on native ARM64
  hardware or through an externally provisioned QEMU-backed arm64 container.
- The AD1000 target is clean or has explicitly recorded package state and is
  reachable through the approved transport.
- Target tracefs, scheduler events, clock state, and required policy are
  recorded.

## Work

- Confirm the active build environment reports `uname -m` as aarch64/arm64
  and `dpkg --print-architecture` as arm64.
- Record the underlying build host, QEMU/binfmt or native execution
  mechanism, container image identity when applicable, and compiler identity.
- Run native `dpkg-checkbuilddeps`; do not enable a foreign architecture,
  install a cross compiler, or pass `-a arm64` or `-d`.
- Use the architecture-scoped `<out>/linux-arm64/debian/build/` workspace with
  the same source marker, incremental reuse, and clean-build selection applied
  to amd64.
- Execute the architecture-inferred `build/package.py build` command, which
  runs `dpkg-buildpackage -us -uc -b` in the active arm64 environment.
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

1. **Build-environment preflight:** architecture, native dependencies, and
   compiler checks pass or name the blocker.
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
- The architecture-matched build environment, emulation mechanism when
  applicable, and native dependency preflight are recorded.
- Every executable and target library in the binary packages is arm64, with no
  amd64 leakage.
- Package, service, socket, tracing, SDK, and purge checks pass on AD1000.
- Target-finalized traces retain matching checksums and successfully parse
  with the native target `v57.2` Trace Processor.
- Loss statistics show zero nonzero `data_loss`.

## Artifact Handoff

Project completion retains:

- the unchanged canonical source set and checksums;
- amd64 and arm64 package checksum inventories;
- the source, amd64, and arm64 release bundles and checksum sidecars;
- both architecture package-static and installed-integration evidence;
- system/SDK trace artifacts and loss results;
- target metadata and bounded logs;
- explicit blockers or qualified exceptions.

## Evidence

Expected evidence is recorded in the campaign run root or roots linked from
`project-state/execution-status.md` and includes the build-environment
identity, native dependency preflight, package reports, transfer checksums,
target preflight, service/socket output, traces and manifests, loss
statistics, purge results, and bounded logs.

## Execution Record

- 2026-12-08: Built and accepted the arm64 packages from the unchanged
  canonical source package at `32c3aec`. The clean build ran without a target
  selector in an operator-provisioned Ubuntu 22.04.5 arm64 container on
  amd64. The container reported `uname -m=aarch64`, Debian architecture
  `arm64`, compiler triplet `aarch64-linux-gnu`, and no foreign architecture.
  It used only `dpkg-buildpackage -us -uc -b` with native
  `dpkg-checkbuilddeps`.
- Accepted campaign:
  `0018-arm64-container-reacceptance-20261208T102909Z`.
- Accepted arm64 package SHA-256 values:
  - `a5790b5bd7f17ec444473702a06a3591a58271348d2c2a7294754b429b74e8ec`
    `perfetto_57.2-1_arm64.deb`;
  - `8fdb3a64e4943b6e3ab1ded39177fd9c60bf23cc54ee8ce2567c1543abc53210`
    `perfetto-dev_57.2-1_arm64.deb`.
- `SRC-001`, `SRC-002`, `PKG-001`, `PKG-002`, `PKG-003`, `SVC-001`,
  `SVC-002`, `CAP-001`, `SDK-001`, `SDK-002`, `LIF-001`, and `LIF-002`
  passed against the exact accepted artifacts.
- The system capture contained 589,673 scheduler slices with zero nonzero
  `data_loss` and zero ftrace setup errors. The SDK capture contained one
  expected slice and counter with zero nonzero `data_loss`.
- AD1000 completed with both packages purged, the group and runtime directory
  absent, services inactive, operator artifacts retained, and
  `perf_event_paranoid=2` unchanged.

The following cross-build record is historical and is superseded by the
architecture-matched arm64 build decision. Its package checksums are not
acceptance inputs for the revalidation campaign.

- 2026-12-07: Cross-built and accepted the arm64 packages at
  `c3359413d5a4b75bc56a5d3a85aacc7f65b29873` from the unchanged canonical
  source package. `SRC-001`, `SRC-002`, `PKG-001`, `PKG-002`, `PKG-003`,
  `SVC-001`, `SVC-002`, `CAP-001`, `SDK-001`, `SDK-002`, `LIF-001`, and
  `LIF-002` passed on Ubuntu 22.04 arm64.
- Accepted campaign:
  `0015-step-03-arm64-ad1000-final-20261207T070707Z`.
- The clean cross-build used `dpkg-buildpackage -us -uc -b -a arm64 -d`;
  its preflight and retained `-d` rationale are recorded in `build-report.json`.
- Accepted arm64 package SHA-256 values:
  - `1a5f47fdf848a3c5db988f7d39fbf6398f2494252640bf3af09dd544ae4efb9b`
    `perfetto_57.2-1_arm64.deb`;
  - `8fdb3a64e4943b6e3ab1ded39177fd9c60bf23cc54ee8ce2567c1543abc53210`
    `perfetto-dev_57.2-1_arm64.deb`.
- Installed units matched package-extracted and expected bytes;
  `systemd-analyze` accepted both installed units; and installed command
  versions matched the pinned revision.
- The target used the official native arm64
  `/usr/local/bin/trace_processor_shell`. System and SDK traces reported zero
  nonzero `data_loss`, one SDK slice, and one SDK counter.
- The target clock consistently reported 1970 in fresh SSH sessions and is
  recorded in the campaign. Test execution used a corrected single-session
  clock.
- `LIF-002` left both packages, the `perfetto` group, and `/run/perfetto`
  absent while preserving both operator traces. Temporary target staging was
  removed after evidence return.
