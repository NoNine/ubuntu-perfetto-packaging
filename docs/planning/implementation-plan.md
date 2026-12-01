# Implementation Plan: Ubuntu Perfetto Debian Packaging

Status: proposed; Steps 00-04 pending

## 1. Purpose

This plan sequences delivery of the Debian source and binary packages defined
by the [PRD](../prd.md) and
[Ubuntu Perfetto packaging design](../ubuntu-perfetto-packaging-design.md).
The PRD owns required outcomes; the packaging design owns durable package,
pin, service, build, and validation contracts. This plan owns work order,
entry and exit gates, runnable commands, handoffs, and checkpoint evidence.

The project at `5093f970` on the old `master` branch is historical reference
evidence only. Its source, commands, artifacts, tests, and results do not
define this implementation and are not acceptance inputs.

## 2. Project And Steps

The project is one delivery lifecycle producing one canonical Debian
source-package set and installed-package evidence for amd64 and arm64.
Implementation steps are ordered checkpoints within that lifecycle; they are
not separate projects.

The same source package is consumed by both architecture builds. The native
amd64 checkpoint must pass before arm64 cross-build and target acceptance
begins. Step 04 accepts the combined artifact set; no earlier passing step
claims final delivery.

No separate project-to-step document exists. This section owns that
relationship.

## 3. Execution Rules

- Execute Steps 00 through 04 in order. No step may borrow acceptance from an
  earlier architecture or from the historical project.
- Resolve durable requirement or design changes in the PRD or packaging
  design before implementing dependent work.
- Build one canonical source-package set and consume that exact set for both
  architecture builds. Do not regenerate an independent source package per
  architecture.
- Test the exact `.deb` files built from the canonical source package in the
  same run. Preserved or stale package files are not accepted inputs.
- Define test cases and execution prerequisites in
  `docs/test-contract.md` during Step 00 before Step 01 or later behavior
  gates begin.
- Every behavior-producing checkpoint must have a versioned command and
  bounded log.
- Missing source files, failed extraction, undeclared build dependencies,
  failed package installation, unhealthy services, incorrect socket policy,
  missing trace data, or nonzero `data_loss` are blockers or qualified
  failures. They are not empty success.
- Do not weaken systemd hardening, socket modes, groups, tracefs policy, or
  capabilities to make a checkpoint pass.
- Update `project-state/execution-status.md` when the active step, accepted
  baseline, latest verification, blockers, or next authorized action changes.
  Step 00 establishes the ledger.
- Keep detailed output in sequence-stamped campaign run roots under
  `project-state/artifacts/`, as defined in Section 7. Link each run root
  from the ledger, which records only durable conclusions and run-root
  references.
- Ubuntu 24.04, PPA publication, upgrade/rollback qualification, and upstream
  Perfetto qualification remain outside this plan.

## 4. Roadmap

| Step | Work package | Milestone result | Status |
|---|---|---|---|
| [00](steps/step-00-implementation-baseline.md) | Implementation baseline | New build/test baseline, hosts, analysis tooling, test contract, and ledger | Pending |
| [01](steps/step-01-source-package.md) | Canonical source package | Checksummed and cleanly extractable Debian source-package set | Pending |
| [02](steps/step-02-amd64-package-acceptance.md) | amd64 package acceptance | Native amd64 `.deb` files pass Debian integration and Perfetto smokes | Pending |
| [03](steps/step-03-arm64-package-acceptance.md) | arm64 package acceptance | Cross-built arm64 `.deb` files pass the same checks on the target | Pending |
| [04](steps/step-04-delivery-acceptance.md) | Delivery acceptance | Accepted source/binary package manifest and final handoff | Pending |

## 5. Dependency And Artifact Handoffs

| Step | Hard entry gate | Runnable handoff |
|---|---|---|
| 00 | PRD and packaging design accepted; builder and arm64 target identifiable | Baseline manifest, host preflight, pinned analysis tooling, test contract, run-root layout, and execution ledger |
| 01 | Step 00 complete | `out/debian-source/` canonical `.dsc`, `.orig.tar.gz`, `.debian.tar.xz`, checksum inventory, and source report |
| 02 | Step 01 complete | amd64 `.deb` files, static package reports, installed-package smokes, traces, loss results, and purge evidence |
| 03 | Step 02 complete | arm64 `.deb` files and the same package, service, trace, SDK, and purge evidence from the arm64 target |
| 04 | Step 03 complete; no unresolved blocker | Final delivery manifest and checksum inventory for the source and both architecture package sets |

## 6. Test Contract

Step 00 creates a focused `docs/test-contract.md`. It owns stable test-case
identifiers, host prerequisites, plan membership, input manifests, case
dependencies, rerun behavior, and evidence formats.

The contract must cover these check families:

- source-package set and extraction integrity;
- binary-package contents, metadata, architecture, dependencies, Lintian, and
  unit syntax;
- clean installation, installed identity, service health, and socket access;
- short system capture with scheduler evidence and loss validation;
- packaged SDK consumer build and TrackEvent capture;
- remove and purge state and operator-artifact retention.

Plan selection is fixed by step:

| Step | Plan |
|---|---|
| 01 | `source-package` |
| 02 | `linux-amd64` |
| 03 | `linux-arm64` |
| 04 | `delivery` |

Step documents name their selected plan and treat its required case results as
gates. They do not duplicate the test registry or define per-step variants of
the cases.

## 7. Evidence Rules

Evidence is organized by verification campaign, not implementation step. Each
campaign uses one run root:

`project-state/artifacts/NNNN-<campaign>-<YYYYMMDDTHHMMSSZ>/`

`NNNN` is a zero-padded, globally increasing sequence within this repository,
starting at `0001`. `<campaign>` is a concise lowercase hyphenated campaign
name, and `<stamp>` is the UTC campaign start time. A rerun receives a new
sequence and timestamp and must not reuse or append to an earlier campaign's
run root.

Step 00 adds `project-state/tools/new-run-root.sh --campaign <slug>` with a
`--dry-run` preview. The allocator selects the largest existing sequence plus
one, generates the UTC timestamp, and refuses to overwrite an existing root.

Run logs and acceptance artifacts are colocated in the run root. Working
output under `out/` remains disposable and is not evidence. Link each run root
from `project-state/execution-status.md`; the ledger records the active step,
accepted baseline, latest verification, blockers, and next authorized action
without reproducing detailed logs.

Each evidence checkpoint identifies:

- the run-root sequence and timestamp and the exact command and source
  revision;
- builder OS, kernel, architecture, compiler, and relevant dependency
  versions;
- source-package and binary-package filenames and SHA-256 checksums;
- installed target OS, architecture, and kernel;
- resolved smoke config and analysis-query identity;
- package, service, socket, install, and purge results;
- trace loss statistics and any qualified omissions;
- run-root-relative bounded log paths and stable artifact pointers.

Detailed output belongs in bounded logs inside the campaign run root. Step
documents record only results and run-root references.

## 8. Completion

The plan completes when Steps 00-04 are complete, Step 04 produces one
delivery manifest for the canonical source package and both architecture
package sets, and every gating check passes with no unresolved blocker.

Completion of amd64 does not complete the project. Completion requires arm64
installed-package evidence from the exact shared source-package set.
