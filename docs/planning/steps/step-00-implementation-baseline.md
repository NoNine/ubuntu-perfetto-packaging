# Step 00: Implementation Baseline

Status: complete

## Objective

Establish a new build and validation baseline from this project's PRD and
packaging design. The old project at `5093f970` may be inspected only as
historical evidence; it is not copied as an accepted implementation or used
as an acceptance input.

No Debian source or binary package is accepted in this step.

## Design Coverage

- [PRD Sections 3-5](../../prd.md)
- [Packaging design Sections 2-3, 5, 8-9, and 11](../../ubuntu-perfetto-packaging-design.md)

## Entry Criteria

- The PRD and packaging design are available.
- The project is on the `source-package-delivery` branch.
- An Ubuntu 22.04 amd64 builder is identifiable.
- Network or lab-mirror access needed to obtain the pinned upstream archive
  and Ubuntu build dependencies is available or explicitly documented.

## Work

- Review the historical project at `5093f970` only to identify concrete prior
  constraints, failure modes, and useful implementation questions. Record any
  adopted approach as a new decision under this project's authority.
- Implement the new source-first repository and output layout:
  - source artifacts under `<out>/debian-source/`;
  - architecture artifacts under `<out>/<target>/debian/dist/`;
  - release bundles under `<out>/release/`;
  - bounded checkpoint evidence in the sequence-stamped campaign run roots
    defined by the
    [implementation plan's Evidence Rules](../implementation-plan.md#7-evidence-rules).
- Add the tracked `tools/new-run-root.sh` with the `--campaign <slug>` and
  `--dry-run` behavior defined by the Evidence Rules.
- Define the package command interface:

  ```bash
  python3 build/package.py source [--out <out>]
  python3 build/package.py build [--out <out>] [--clean]
  ```

  `--out` defaults to `out/` and is the only output-layout selector. The build
  command infers the target from the active Ubuntu Debian architecture.

- Record amd64 builder prerequisites without repairing or weakening host
  policy. Record the architecture-matched arm64 build environment as deferred
  to Step 03.
- Add local-only, read-only `tools/prereq_probe.py` with an explicit probe
  version. It reports OS, architecture, kernel, compiler, Debian tooling,
  configured package availability, tracefs, perf policy, and required source
  availability.
- Report preflight findings as `pass`, `observation`, `deferred`, or `blocker`.
  Local tracefs and perf policy are Step 02 observations. The arm64 build
  environment is deferred to Step 03.
- Do not give the probe a target, SSH, installation, mount, sysctl, or policy
  modification interface.
- Document the architecture-native versioned analysis dependencies in
  `docs/test-contract.md`. Step 00 validates the official amd64
  `trace_processor_shell` at `/usr/local/bin/trace_processor_shell`; arm64
  installation and validation are deferred to Step 03. No repository
  acquisition helper is added.
- Validate the current `docs/test-contract.md` against the prerequisites and
  check families required by Steps 01-03.
- Maintain `project-state/execution-status.md` with active step, accepted
  baseline, blockers, latest verification, next authorized action, and links
  to campaign run roots.
- Validate the execution-ledger, cumulative-acceptance, and
  campaign-run-root evidence rules in `AGENTS.md`.
- Record the builder, tools, test-contract revision, output paths, and evidence
  locations in the campaign run root and execution ledger.

## Runnable Checkpoints

1. **Prerequisite probe:** read-only command reports all required builder,
   source, and deferred Step 03 prerequisites without modifying policy.
2. **Analysis tooling:** operator provisioning installs the `v57.2` Trace
   Processor at `/usr/local/bin/trace_processor_shell`, and the local probe
   validates it.
3. **Planning baseline:** test-contract declarations and execution-ledger
   entries validate without running package acceptance.

## Verification And Exit Criteria

- The new implementation layout and command interface are unambiguous.
- The amd64 builder can run ordinary build commands and access required
  Ubuntu 22.04 packages.
- The installed analysis dependency is an amd64 ELF and reports the expected
  `v57.2` version.
- The test contract defines every check family needed by Steps 01-03.
- The ledger names Step 00 as active, or another explicitly authorized
  continuation, and contains no competing current state.
- The evidence contract uses campaign run roots rather than step-named
  directories, and every recorded evidence set is reachable from the ledger.
- No old artifact is treated as an input or accepted baseline.

## Artifact Handoff

The handoff contains:

- prerequisite report and bounded log;
- test-contract revision;
- ledger and AGENTS evidence rules;
- analysis dependency version and installed path;
- source and architecture output paths.

## Evidence

Expected evidence is recorded in the campaign run root or roots linked from
`project-state/execution-status.md` and includes the preflight report,
analysis-tool provenance, bounded logs, and checksum inventory.

## Execution Record

- 2026-12-01: The current acceptance test contract and repository-wide
  project-state, acceptance, and defect-resolution rules were established.
  Step 00 completed the local builder probe with no blockers, staged the
  `v57.2` analysis dependency, and passed build-interface and probe
  regressions. Campaign evidence is linked from the execution ledger.
