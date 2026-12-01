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
   build mechanics, Debian-specific runtime behavior, and package-validation
   design.
3. Documents under `docs/discussions/` are non-normative research and
   discussion references. They do not override the PRD or packaging design.
4. Source files, package metadata, generated package artifacts, installed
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
- Keep each commit to one logical change.
- Separate a useful body from the subject with exactly one blank line.
- Put issue references or trailers last.
- Verify every commit-message line is at most 72 characters.
