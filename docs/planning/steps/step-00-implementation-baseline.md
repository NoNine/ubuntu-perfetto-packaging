# Step 00: Implementation Baseline

Status: pending

## Objective

Establish a new build and validation baseline from this project's PRD and
packaging design. The old project at `5093f970` may be inspected only as
historical evidence; it is not copied as an accepted implementation or used
as an acceptance input.

No Debian source or binary package is accepted in this step.

## Design Coverage

- [PRD Sections 3-5](../../prd.md)
- [Packaging design Sections 2, 4, 7, 8, and 10](../../ubuntu-perfetto-packaging-design.md)

## Entry Criteria

- The PRD and packaging design are available.
- The project is on the `source-package-delivery` branch.
- An Ubuntu 22.04 amd64 builder is identifiable.
- The Ubuntu 22.04 arm64 target and access owner are identifiable.
- Network or lab-mirror access needed to obtain the pinned upstream archive
  and Ubuntu build dependencies is available or explicitly documented.

## Work

- Review the historical project at `5093f970` only to identify concrete prior
  constraints, failure modes, and useful implementation questions. Record any
  adopted approach as a new decision under this project's authority.
- Implement the new source-first repository and output layout:
  - source artifacts under `out/debian-source/`;
  - architecture artifacts under `out/<target>/debian/dist/`;
  - bounded checkpoint evidence in the sequence-stamped campaign run roots
    defined by the
    [implementation plan's Evidence Rules](../implementation-plan.md#7-evidence-rules).
- Add `project-state/tools/new-run-root.sh` with the `--campaign <slug>` and
  `--dry-run` behavior defined by the Evidence Rules.
- Define the package command interface:

  ```bash
  python3 build/package.py source --out-dir <dir>
  python3 build/package.py build --target <target> --source-dir <dir>
  ```

- Record amd64 builder and arm64 target prerequisites without repairing or
  weakening host policy.
- Add a versioned prerequisite probe that reports OS, architecture, kernel,
  tracefs, perf policy, compiler, Debian tooling, cross toolchain, target
  access, and required source availability.
- Add a pinned analysis-tooling entry for the official Perfetto `v57.2`
  `linux-amd64.zip`, verify:

  ```text
  sha256:a5354a4a133cc629bb398da53c95515e5a49d4bd96edfebe1ebc3221c85d936f
  ```

  and extract only the analysis tooling required by the smoke tests.
- Validate the current `docs/test-contract.md` against the prerequisites and
  check families required by Steps 01-04.
- Maintain `project-state/execution-status.md` with active step, accepted
  baseline, blockers, latest verification, next authorized action, and links
  to campaign run roots.
- Validate the execution-ledger, cumulative-acceptance, and
  campaign-run-root evidence rules in `AGENTS.md`.
- Produce a baseline manifest containing hosts, target, tools, test-contract
  revision, evidence locations, and ownership of Steps 01-04.

## Runnable Checkpoints

1. **Prerequisite probe:** read-only command reports all required builder,
   target, and source prerequisites without modifying policy.
2. **Analysis tooling:** one command downloads, verifies, and stages the pinned
   Trace Processor artifact.
3. **Planning baseline:** test-contract declarations and execution-ledger
   entries validate without running package acceptance.

## Verification And Exit Criteria

- The new implementation layout and command interface are unambiguous.
- The amd64 builder can run ordinary build commands and access required
  Ubuntu 22.04 packages.
- The arm64 target is reachable by the approved transport and its tracefs,
  architecture, kernel, and package state are recorded.
- The analysis-tooling checksum matches the packaging design input.
- The test contract defines every check family needed by Steps 01-04.
- The ledger names Step 00 as active, or another explicitly authorized
  continuation, and contains no competing current state.
- The evidence contract uses campaign run roots rather than step-named
  directories, and every recorded evidence set is reachable from the ledger.
- No old artifact is treated as an input or accepted baseline.

## Artifact Handoff

The handoff contains:

- baseline manifest;
- prerequisite report and bounded log;
- test-contract revision;
- ledger and AGENTS evidence rules;
- pinned analysis-tooling checksum;
- source and target output paths;
- confirmed ownership for Steps 01-04.

## Evidence

Expected evidence is recorded in the campaign run root or roots linked from
`project-state/execution-status.md` and includes the baseline manifest,
preflight report, analysis-tool provenance, bounded logs, and checksum
inventory.

## Execution Record

- 2026-12-01: The current acceptance test contract and repository-wide
  project-state, acceptance, and defect-resolution rules were established.
  Step 00 remains pending for host prerequisites, pinned analysis tooling,
  the baseline manifest, campaign evidence, and final exit review.
