# Step 04: Delivery Acceptance

Status: pending

## Objective

Accept and hand off the canonical Debian source package together with the
verified amd64 and arm64 binary packages produced from it.

## Design Coverage

- [PRD Sections 4.6, 5, and 7](../../prd.md)
- [Packaging design Sections 7 and 10](../../ubuntu-perfetto-packaging-design.md)

## Entry Criteria

- Steps 00-03 are complete.
- The canonical source-package checksums are unchanged.
- No open blocker invalidates a package, service, trace, SDK, or lifecycle
  check.
- Every test-contract check required by Steps 02 and 03 has a passing result.

## Work

- Verify that the source package and both architecture package sets have not
  changed after their accepted checkpoints.
- Reconcile source, amd64, and arm64 checksum inventories.
- Verify that:
  - amd64 tests consumed the amd64 packages derived from the canonical source;
  - arm64 tests consumed the arm64 packages derived from the same source;
  - installed-package tests used exact checksummed `.deb` files;
  - system and SDK traces contain expected evidence with zero nonzero
    `data_loss`.
- Review service, socket, install, remove, purge, architecture, Lintian,
  dependency, and version results.
- Record all deferred or out-of-scope items explicitly. No unverified behavior
  is implied by acceptance.
- Produce `out/delivery/manifest.json` and
  `out/delivery/CHECKSUMS.sha256` referencing the accepted source and binary
  artifacts.
- Update the implementation plan, step statuses, and execution ledger with the
  final accepted baseline and campaign run-root references.

## Test Selection

Run the `delivery` plan from the
[acceptance test contract](../../test-contract.md). `DEL-001` and the accepted
results from Steps 01-03 are the final delivery gate.

## Runnable Checkpoints

1. **Artifact reconciliation:** source and both binary package sets match their
   accepted checksums.
2. **Evidence reconciliation:** every test-contract gate has a passing,
   traceable result.
3. **Delivery manifest:** one command emits the final machine-readable
   manifest and checksum inventory.
4. **Handoff verification:** a fresh verification command opens the manifest,
   confirms every referenced artifact exists, and rechecks checksums.

## Verification And Exit Criteria

- The complete Debian source-package set is present under
  `out/debian-source/`.
- Accepted amd64 and arm64 `.deb` sets are present under their recorded
  target output directories.
- Manifest entries identify exact filenames, sizes, SHA-256 checksums,
  Perfetto pin, Debian package version, architecture, and producer step.
- Every acceptance result references an artifact checksum and bounded log.
- No unresolved blocker or unexplained test failure remains.
- Ubuntu 24.04, PPA publication, upgrades, and upstream qualification are
  recorded as out of scope rather than reported as accepted.

## Artifact Handoff

Final delivery consists of:

- the canonical Debian source-package set;
- amd64 and arm64 binary packages;
- delivery manifest and checksum inventory;
- accepted test summaries, traces, metadata, and bounded logs.

## Evidence

Expected evidence is recorded in the campaign run root or roots linked from
`project-state/execution-status.md` and includes artifact reconciliation,
final manifest validation, plan/ledger status, and checksum verification
logs.

## Execution Record

To be recorded when this step executes.
