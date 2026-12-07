# Repository Instructions

## Project Goal

This repository delivers a Debian source package for a pinned Perfetto
revision on Ubuntu. The source package is the primary deliverable. The
architecture-specific `.deb` packages built from that source package must be
installed and smoke-tested because they contain project-specific Debian
integration that upstream Perfetto does not verify.

The project does not qualify the upstream Perfetto implementation. Upstream
unit suites, broad trace-behavior suites, and upstream release qualification
are outside this repository's acceptance scope.

## Documentation Authority

1. [`docs/prd.md`](docs/prd.md) owns product requirements, supported outcomes,
   success criteria, and non-goals.
2. [`docs/ubuntu-perfetto-packaging-design.md`](docs/ubuntu-perfetto-packaging-design.md)
   owns the pinned revision, source-package layout, binary-package layout,
   build mechanics, Debian-specific runtime behavior, runtime prerequisites,
   and package-validation requirements.
3. [`docs/test-contract.md`](docs/test-contract.md) owns the cumulative
   acceptance suite, stable test-case identities, acceptance execution
   environments, test-tool provisioning, input binding, dependencies, result
   states, rerun behavior, and evidence requirements.
4. [`build/README.md`](build/README.md) owns the maintained build command
   reference. It does not define requirements, build mechanics, or acceptance
   rules.
5. Documents under `docs/discussions/` are non-normative research and
   discussion references. They do not override the PRD or packaging design.
6. Source files, package metadata, generated package artifacts, installed
   state, tests, and bounded runtime evidence describe current implementation
   behavior. A discrepancy must be reported rather than silently folded back
   into the intended contract.

Keep each durable fact in its owning document. Prefer links or operational
consequences over duplicated normative text.

Use the
[General Documentation Authoring Guide](docs/discussions/general-documentation-authoring-guide.md)
when creating, restructuring, or revising documentation.

## Product And Validation Scope

- The current operating-system target is Ubuntu 22.04. Ubuntu 24.04 adoption
  is deferred and is not an acceptance gate.
- The supported architectures are amd64 and arm64.
- The amd64 binary package is built natively. The arm64 binary package is
  cross-built on amd64 and must be installed and exercised on an arm64 Ubuntu
  22.04 target.
- The source package must be buildable through its declared `Build-Depends`;
  out-of-band tool seeding is not an acceptable hidden build dependency.
- Validation must exercise the exact `.deb` files built from the canonical
  source-package set for the run.
- Debian-specific behavior is in scope: package ownership and layout,
  dependencies, systemd units, account and socket permissions, install and
  purge behavior, and service startup.
- Minimal Perfetto behavior needed to prove the installed package works is in
  scope: a short system capture with loss checking and a packaged-SDK
  TrackEvent smoke.
- Launchpad PPA publication and upgrade/rollback qualification are outside the
  current project scope.

## Packaging And Evidence Rules

- Keep the Perfetto daemon, CLI, SDK headers, static client library, generated
  protobuf schemas, and package metadata on the revision recorded by the
  packaging design.
- Keep amd64 and arm64 binaries and libraries architecture-specific while
  treating completed trace files and analysis queries as portable artifacts.
- Preserve the canonical source-package set and checksum its files before
  building either architecture.
- Record the exact source and binary package checksums, build architecture,
  build mode, compiler and `Build-Depends` information, target OS, kernel,
  package version, and bounded test results.
- Missing required sources, failed package installation, failed services,
  missing traces, or nonzero `data_loss` rows are failures or qualified
  evidence. They are not empty success.
- Do not weaken systemd hardening, socket permissions, groups, tracefs access,
  or capabilities to make a test pass.
- Detailed command output belongs in bounded logs. Durable summaries and
  checksum manifests may reference those logs but must not reproduce them.

## Acceptance And Project State

- The project has one cumulative acceptance suite. Test cases belong to that
  suite; implementation steps name required case IDs to gate their work but
  do not define separate per-step acceptance suites.
- amd64 and arm64 reuse the same package, service, capture, SDK, and lifecycle
  cases with different inputs and environments.
- Acceptance consumes the exact source and binary packages identified in the
  test contract and implementation plan. Tests of build helpers or other
  project tooling do not substitute for package acceptance.
- Treat `project-state/` as mutable resume and evidence state outside the
  deliverable. Do not stage or commit it as part of ordinary changes; a
  user-requested ledger snapshot is a separate explicit operation.
- Keep accepted resume state and campaign-run-root links in
  `project-state/execution-status.md`. Keep detailed evidence in sequence-
  stamped campaign run roots as defined by the
  [implementation plan](docs/planning/implementation-plan.md), never in
  step-named artifact directories.
- Operational logs that are not part of a campaign run belong under
  `project-state/logs/` with stable campaign, phase, and UTC stamp names.

## Documentation Authoring

- Change durable requirements in the PRD and durable packaging facts in the
  packaging design before changing implementation or tests that depend on
  them.
- Mark version-dependent statements with the applicable Ubuntu release,
  architecture, kernel, and Perfetto revision.
- Keep Debian and Ubuntu research comparisons non-normative.
- Keep Android, Chromium, and ChromeOS facts in their research documents and
  do not treat them as direct Ubuntu deployment requirements.
- Remove superseded normative statements from their owning document rather
  than maintaining copies in plans, comments, or reports.

## Defect Resolution

Repair the root cause at the layer that owns the failed contract.

1. Start from bounded evidence: a failing case, log, package result, service
   state, or trace statistic.
2. Identify the failed contract and its owning layer before editing.
3. Prove causality with the smallest relevant read-only inspection or
   controlled probe.
4. Fix the owning layer and add or update a focused regression when code,
   packaging, or tooling changes.
5. Verify narrowly, then broaden only when the changed contract is shared.

Do not hide defects behind retries, sleeps, fallback paths, stale-state reuse,
or weaker package policy. Broken environments are diagnostic evidence, not
compatibility targets.

## Commands And Logs

- Redirect verbose or long-running command output to a log file, capturing
  both stdout and stderr.
- Start each long-running build or verification once with output redirected,
  and retain its session identifier. Make at most one bounded
  startup/liveness check. Then wait for completion or failure instead of
  monitoring progress. If the wait mechanism times out, resume waiting without
  inspecting the log again unless a named phase boundary, expected completion
  or failure marker, or a task-specific quiet-period threshold has been
  reached. The default quiet-period threshold is five minutes.
- Do not use fixed short-interval `tail`, `stat`, `pgrep`, or similar checks
  merely to observe progress. When a check is justified, inspect only the
  bounded status, log path or size, relevant `rg` markers, or a small tail.
  Keep terminal success summaries short. User-facing commentary does not
  require a new log or process poll.
- Never stream verbose Docker, Jenkins, Gerrit, package-manager, build,
  download, SSH, VM, or verification output into the conversation.
- If the first download attempt from GitHub fails, retry through a trusted
  mirror and verify the artifact against its pinned checksum before use.
- Follow the campaign run-root and log scheme owned by the
  [implementation plan](docs/planning/implementation-plan.md) and
  [test contract](docs/test-contract.md). Acceptance logs and artifacts stay
  in their campaign run root, not under `/tmp` or another ephemeral location.
  Working output under `out/` is disposable and is never cited as acceptance
  evidence.

## Security

Treat traces as sensitive diagnostic artifacts. Do not expose trace files,
process metadata, command lines, logs, or application payloads beyond the
requested validation scope.

Package tests may install, start, stop, remove, and purge the packages under
test. They must not weaken system security policy to make the package pass.

## Commits

Use standard Git-style messages:

- The subject must be non-empty, imperative, capitalized, preferably about 50
  characters, and have no final period.
- The body should be separated from the subject by exactly one blank line.
  Explain why and important context rather than repeating the subject.
- Before producing the final answer, verify that every commit-message line is
  at most 72 characters. If any line is longer, rewrite it.
- Keep each commit to one logical change. A commit is one logical change when
  it delivers one outcome: its subject states that outcome; the changed files
  are exactly the code, tests, configuration, and documentation that outcome
  requires; and the commit can be reviewed and reverted as a unit without
  affecting an unrelated contract. Commit size is not the criterion; a
  logical change may be large when its parts and verification evidence belong
  together.
- Put relevant issue references or trailers last.

Do not use repeated `-m` flags to simulate wrapped body lines; each `-m`
argument creates a separate paragraph.

Before every commit or amend, verify that the staged paths exclude
`project-state/` unless the user explicitly requested the ledger snapshot
described above.
