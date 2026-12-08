# Step 02: amd64 Package Acceptance

Status: complete

## Objective

Build the amd64 `perfetto` and `perfetto-dev` `.deb` packages natively from
the canonical source package, then install and smoke-test those exact binary
packages.

## Design Coverage

- [PRD Sections 4.2-4.6](../../prd.md)
- [Packaging design Sections 2, 6-9, and 10.1](../../ubuntu-perfetto-packaging-design.md)

## Entry Criteria

- Step 01 is complete and the canonical source checksum inventory is
  accepted.
- The amd64 builder is a clean Ubuntu 22.04 environment or has explicitly
  recorded installed-package state.
- The test contract defines package-static, installed-integration,
  system-trace, SDK-smoke, and purge checks.
- Tracefs, scheduler events, and the required perf policy are available.

## Work

- Implement the `build` path from the Step 00 interface in an Ubuntu 22.04
  amd64 environment.
- Use the persistent `<out>/linux-amd64/debian/build/` workspace, reusing its
  canonical-source extraction incrementally when `source.sha256` matches and
  rebuilding cleanly when it does not or `--clean` is requested.
- Build with the declared `Build-Depends`.
- Produce `perfetto_57.2-1_amd64.deb`,
  `perfetto-dev_57.2-1_amd64.deb`, `.buildinfo`, and `.changes`.
- Record the source-package checksum consumed by the build and all generated
  binary-package checksums.
- Run pre-install checks for layout, file ownership, dependencies,
  architecture, and Lintian.
- Install the exact `.deb` files on the amd64 validation host.
- Verify installed and package-extracted unit bytes against the design-owned
  units, validate both installed units with `systemd-analyze`, and execute the
  installed command versions.
- Verify services remain inactive and disabled after installation, then
  explicitly enable and start them.
- Verify service health, producer registration, account/group state, socket
  paths and modes, and producer/consumer access boundaries.
- Run the short scheduler capture and packaged-SDK TrackEvent smoke required
  by the test contract. Record trace/config identities and loss statistics.
- Remove and purge the packages and verify the design-owned retention and
  group behavior.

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

1. **Build:** one command produces amd64 source-derived binary packages.
2. **Pre-install acceptance:** package layout, architecture, and Lintian
   checks pass.
3. **Installed package acceptance:** installed units and command versions
   match the package and design contracts.
4. **Installed integration:** service and socket checks pass on a clean host.
5. **Perfetto smokes:** system and SDK traces contain expected data with zero
   nonzero `data_loss`.
6. **Lifecycle:** remove and purge preserve operator artifacts and remove
   package state as designed.

## Verification And Exit Criteria

- Binary package architecture and all embedded ELF/static libraries are
  amd64-only.
- The exact `.deb` files consumed by tests match the accepted checksum
  inventory.
- Package contents, dependencies, units, Lintian results, and version report
  pass the test contract.
- Services start in order and report the expected producer sources.
- Socket modes, ownership, and positive/negative access checks match the
  packaging design.
- System and SDK traces contain expected scheduler/TrackEvent evidence and
  zero nonzero `data_loss`.
- Remove and purge satisfy the contract without deleting operator-owned trace
  artifacts.

## Artifact Handoff

Step 03 receives:

- the unchanged canonical `<out>/debian-source/` artifact set and checksums;
- the accepted amd64 package build entry and source-input identity;
- the amd64 release bundle and checksum sidecar;
- amd64 package checksums and static reports;
- installed-package, trace, SDK, loss, remove, and purge evidence.

## Evidence

Expected evidence is recorded in the campaign run root or roots linked from
`project-state/execution-status.md` and includes the build report, package
checksums, content and Lintian reports, service/socket output, traces and
manifests, loss statistics, lifecycle results, and bounded logs.

## Execution Record

- 2026-12-04: Built the amd64 packages at
  `4337cc44610047dae93e135623ad381b06d25957` from the accepted canonical
  source package in a clean build through the declared `Build-Depends`.
  `SRC-001`, `SRC-002`, `PKG-001`, `PKG-002`, `PKG-003`, `SVC-001`,
  `SVC-002`, `CAP-001`, `SDK-001`, `SDK-002`, `LIF-001`, and `LIF-002`
  passed.
- Current cumulative-suite campaign:
  `0016-step-02-amd64-revalidation-20261207T071713Z`.
- The earlier `0009-step-02-amd64-head-20261204T122643Z` campaign remains
  historical evidence for the previous PKG-003 ordering.
- Accepted package SHA-256 values:
  - `5a89b430af8b5a0cf19502521fe2c698b955ab62b7958e90fb9370aab8cf7b8a`
    `perfetto_57.2-1_amd64.deb`;
  - `d2beb34bda064868f42e3d8484d280cd6fd1dea6bd4e81e199f667977be0a8bd`
    `perfetto-dev_57.2-1_amd64.deb`.
- The system and SDK traces recorded zero nonzero `data_loss`, and
  `LIF-002` restored the host to the purged package state.
- 2026-12-07: Revalidated at `c3359413d5a4b75bc56a5d3a85aacc7f65b29873`
  after moving `PKG-003` after `SVC-001`. The canonical source set and all
  twelve required cases passed using the current runner. The clean amd64
  build reproduced the accepted runtime and development package SHA-256
  values. Both traces reported zero nonzero `data_loss`, installed units
  matched package-extracted and expected bytes, installed command versions
  matched the pin, and `LIF-002` left the host purged.
