# Acceptance Test Contract

Status: current

## 1. Purpose

This document owns the cumulative acceptance suite for the Ubuntu Perfetto
Debian packaging project. It defines stable test-case identities, plans,
execution prerequisites, input binding, dependencies, result states, rerun
behavior, and evidence format.

The [PRD](prd.md) owns required outcomes. The
[Ubuntu Perfetto packaging design](ubuntu-perfetto-packaging-design.md) owns
durable package, build, service, socket, capture, and lifecycle contracts.
The [implementation plan](planning/implementation-plan.md) owns work order,
step gates, runnable handoffs, and evidence placement.

## 2. Acceptance Model

- The project has one cumulative test suite. A case validates a project
  contract; it does not belong to an implementation step or architecture.
- Plans select cases and bind them to a target. Steps 01-04 select plans and
  treat case results as gates; they do not define separate acceptance suites.
- The same package, service, capture, SDK, and lifecycle cases validate amd64
  and arm64. Architecture changes the execution environment and expected
  binary architecture, not the case's contract.
- Every case consumes exact inputs identified by path and SHA-256. Package
  cases consume the exact `.deb` files built from the canonical source set
  for that campaign.
- Tests of build helpers, fixture setup, or other project tooling may exist
  outside this contract. They do not substitute for package-level acceptance.
- Step 04 makes the final acceptance decision after all required plans and
  the delivery reconciliation pass.
- `Status: current` makes this contract normative. It does not claim that the
  executable harness exists yet: the step that activates a case owns adding
  its entry point and fixtures before selecting the plan for acceptance.

## 3. Plans

| Plan | Purpose | Selected by |
|---|---|---|
| `source-package` | Validate the canonical source-package set and clean extraction | Step 01 |
| `linux-amd64` | Validate amd64 packages, installed integration, captures, SDK, and lifecycle | Step 02 |
| `linux-arm64` | Validate arm64 packages on the arm64 target with returned-trace analysis | Step 03 |
| `delivery` | Reconcile accepted artifacts, checksums, evidence, and architecture coverage | Step 04 |

The `linux-amd64` and `linux-arm64` plans select the source cases plus the
same target-qualified cases. Their only differences are target metadata,
package inputs, execution environments, returned artifacts, and expected
architecture.

## 4. Test Case Registry

Case IDs are stable interfaces. A retired case keeps its ID and records its
retirement rather than being renumbered.

| ID | Acceptance outcome | Plans | Depends on |
|---|---|---|---|
| `SRC-001` | Source set, metadata, pin, version, and declarations are correct | `source-package`, `linux-amd64`, `linux-arm64` | None |
| `SRC-002` | Clean extraction reproduces the expected source and Debian tree | `source-package`, `linux-amd64`, `linux-arm64` | `SRC-001` |
| `PKG-001` | Runtime and development package layout and ownership are correct | `linux-amd64`, `linux-arm64` | `SRC-001` |
| `PKG-002` | Architecture, ABI, dependency, and version metadata are correct | `linux-amd64`, `linux-arm64` | `SRC-001` |
| `PKG-003` | Lintian and systemd-unit validation pass | `linux-amd64`, `linux-arm64` | `PKG-001` |
| `SVC-001` | Clean install and explicit service enablement behave correctly | `linux-amd64`, `linux-arm64` | `PKG-001`, `PKG-002`, `PKG-003` |
| `SVC-002` | Producer health, accounts, sockets, and access boundaries are correct | `linux-amd64`, `linux-arm64` | `SVC-001` |
| `CAP-001` | Installed services produce a usable scheduler capture with zero nonzero `data_loss` | `linux-amd64`, `linux-arm64` | `SVC-002` |
| `SDK-001` | A consumer builds using only installed `perfetto-dev` metadata | `linux-amd64`, `linux-arm64` | `PKG-001`, `PKG-002` |
| `SDK-002` | The packaged-SDK consumer emits expected TrackEvents into a lossless trace | `linux-amd64`, `linux-arm64` | `SDK-001`, `SVC-002` |
| `LIF-001` | Package removal preserves required groups and operator artifacts | `linux-amd64`, `linux-arm64` | `SVC-001`, `CAP-001`, `SDK-002` |
| `LIF-002` | Purge removes package state while preserving operator artifacts | `linux-amd64`, `linux-arm64` | `LIF-001` |
| `DEL-001` | Final manifests and evidence reconcile the canonical source and both architecture packages | `delivery` | All required prior cases |

### 4.1 Source Cases

`SRC-001` verifies:

- the `.dsc`, `.orig.tar.gz`, and `.debian.tar.xz` exist with design-owned
  filenames, version, source format, and Perfetto pin;
- `.dsc` checksums match the referenced source files;
- every referenced file is present and non-empty; and
- declared `Build-Depends` contain the build inputs required by the packaging
  design.

`SRC-002` verifies:

- `dpkg-source -x` succeeds in a clean temporary directory;
- extraction reproduces the expected upstream revision and Debian packaging
  tree;
- no binary package, architecture build output, cache, or undeclared local
  tool is embedded; and
- extraction does not modify repository files.

### 4.2 Package Cases

`PKG-001` verifies runtime and development package contents at their
design-owned paths, including package ownership and modes. It covers packaged
daemon, CLI, private runtime library, units, identity metadata, documentation,
SDK headers, generated protobuf schemas, static library, and package metadata.

`PKG-002` verifies:

- Debian architecture fields match the selected plan;
- all packaged executables and ELF objects have the expected architecture;
- every static library is the expected architecture;
- no foreign-architecture binary or library is present;
- dependencies are resolvable within the declared Ubuntu 22.04 package set;
  and
- package versions and the Perfetto pin match the packaging design.

`PKG-003` verifies:

- `lintian` reports no errors or unexplained exceptions;
- both packaged units pass `systemd-analyze verify`; and
- packaged command versions match the pinned revision.

### 4.3 Installed Integration Cases

`SVC-001` installs the exact runtime and development packages on a clean
environment and verifies:

- both units are inactive and disabled immediately after installation;
- explicit enablement succeeds;
- `traced` and `traced-probes` become active without restart loops; and
- the target remains healthy after startup.

`SVC-002` verifies:

- `perfetto --query` reports the packaged `linux.ftrace` producer;
- no tracing session is active before a test session starts;
- package-created user, group, ownership, and modes match the packaging
  design;
- consumer and producer socket paths, modes, ownership, and positive and
  negative access checks pass; and
- ordinary users cannot access tracefs while the packaged privileged producer
  can.

### 4.4 Capture Cases

`CAP-001` uses the installed CLI and services with a bounded ftrace
configuration centered on `sched/sched_switch`. A short deterministic workload
must produce:

- a non-empty finalized trace;
- scheduler-derived rows proving the capture is usable;
- zero nonzero `data_loss` rows; and
- recorded config identity, package checksums, target metadata, and analysis
  tool identity.

### 4.5 SDK Cases

`SDK-001` compiles the contract-owned example worker using only installed
`perfetto-dev` pkg-config or CMake metadata, headers, and the packaged static
library. The build must not reference the repository source tree or staged
build output.

`SDK-002` runs that worker while the installed runtime services capture
TrackEvents. The trace must contain the expected slices and counters with zero
nonzero `data_loss` rows and must be analyzable by the pinned Trace Processor.

### 4.6 Lifecycle Cases

`LIF-001` removes both binary packages and verifies that:

- packaged binaries and units are removed;
- package configuration state remains as designed before purge;
- the persistent `perfetto` group remains; and
- operator-owned trace artifacts remain unchanged.

`LIF-002` purges both packages and verifies that:

- remaining package configuration state is removed;
- the `perfetto` group is removed; and
- operator-owned trace artifacts remain unchanged.

### 4.7 Delivery Case

`DEL-001` verifies that:

- source and binary checksums consumed by all accepted results match the final
  delivery manifest;
- amd64 and arm64 packages were both derived from the same canonical source
  set;
- every required case has a pass or explicitly authorized qualification;
- no blocker or unexplained failure remains; and
- the delivery checksum inventory covers the canonical source package and both
  architecture package sets.

## 5. Execution Environments And Prerequisites

Prerequisites belong to the environment role and plan. A case does not
redefine host prerequisites.

### 5.1 Builder

The builder is Ubuntu 22.04 amd64 with:

- `dpkg-dev`, `dpkg-source`, `dpkg-buildpackage`, `debhelper`, `lintian`, and
  `systemd-analyze`;
- `generate-ninja`/`gn`, `ninja-build`, protobuf tooling and development
  libraries, and zlib development libraries;
- source archive tools and SHA-256 tooling;
- the arm64 cross compiler, cross development libraries, and target package
  dependencies recorded by the packaging design; and
- approved transport access to the arm64 target.

### 5.2 Installed amd64 Environment

The installed-validation environment is clean Ubuntu 22.04 amd64 with:

- root or approved `sudo`;
- systemd, tracefs, scheduler events, and the design-required perf policy;
- account and group tools, `runuser`, and `pkg-config`;
- a native compiler for the packaged-SDK consumer; and
- the capacity to run the bounded deterministic capture workload.

### 5.3 arm64 Target

The target is Ubuntu 22.04 arm64 with:

- root or approved `sudo`;
- systemd, tracefs, scheduler events, and the design-required perf policy;
- account and group tools, `runuser`, and `pkg-config`;
- a native arm64 compiler for the packaged-SDK consumer;
- approved transfer and command access from the amd64 workstation; and
- the capacity to run the bounded deterministic capture workload.

### 5.4 Analysis Environment

The amd64 workstation uses the exact pinned Trace Processor artifact recorded
by the packaging design. Returned arm64 traces are finalized on the target
before transfer and analyzed without rewriting them.

## 6. Input Manifest

Before a plan runs, record every acceptance input with:

- a stable role;
- source and target architecture;
- repository-relative or run-root-relative path;
- SHA-256 checksum;
- producing step or external provenance; and
- whether the input is a canonical source file, binary package, trace config,
  SDK fixture, analysis tool, or target identity.

Source and binary package inputs may reside under `out/` during the campaign,
but each case result records their exact paths and checksums. Acceptance
evidence copied into the campaign run root must match the input manifest.

A changed source package, binary package, config, fixture, or analysis tool
invalidates prior results that consumed the previous input.

Input roles are:

| Role | Content |
|---|---|
| `source-set` | Canonical `.dsc`, `.orig.tar.gz`, and `.debian.tar.xz` |
| `source-checksums` | Checksum inventory for the canonical source set |
| `runtime-deb` | Exact architecture-specific `perfetto` package |
| `dev-deb` | Exact architecture-specific `perfetto-dev` package |
| `binary-checksums` | Checksum inventory for the architecture package set |
| `trace-config` | Reviewed bounded system-capture configuration |
| `sdk-fixture` | Example worker source and contract-owned SDK inputs |
| `trace-processor` | Pinned analysis-tool artifact |
| `target-identity` | Run-scoped target identifier and connection metadata without credentials |

## 7. Dependencies And Result States

A case uses one of these states:

| State | Meaning |
|---|---|
| `pass` | The case executed and every required assertion passed |
| `fail` | The case executed and one or more required assertions failed |
| `blocked` | A required input, environment, prerequisite, or dependency was unavailable |
| `qualified` | An owning contract explicitly authorizes a named exception with owner, scope, and rationale |

`qualified` is not a pass. It cannot override a hard PRD requirement unless the
PRD or packaging design is explicitly amended by its owner.

A case with an unmet dependency is `blocked`, not an empty success. Missing
sources, missing packages, missing traces, unavailable services, and incomplete
evidence are never converted to `pass`.

## 8. Case Results And Evidence

Each case writes `<run-root>/cases/<case-id>/case-result.json` with:

- `schema_version`;
- `case_id`;
- `plan`;
- `target`;
- `status`;
- UTC `started_at` and `finished_at`;
- `environment` identity, including host role, OS, architecture, and kernel;
- `inputs`, each with role, path, and SHA-256;
- `commands`, each with a stable command ID, exact rendered command with
  credentials redacted, exit status, and bounded log path;
- `assertions`, each with a stable assertion ID, result, and concise detail;
- `artifacts`, each with role, path, and SHA-256;
- `loss`, when applicable, including `data_loss` row count and
  `ftrace_setup_errors`;
- `failure`, when applicable, including reason and owning layer; and
- `qualification`, only when the state is `qualified`.

Case-owned artifacts are stored under `<run-root>/cases/<case-id>/artifacts/`.
Each plan writes `<run-root>/run-summary.json` with the campaign and run-root
identity, source revision, selected plan, input-manifest identity, case-result
paths, and overall status.

Detailed command output belongs in
`<run-root>/logs/<case-id>-<phase>-<YYYYMMDDTHHMMSSZ>.log`. Secrets and
unrelated host or application data must not be recorded.

## 9. Rerun And Acceptance Rules

- Every rerun uses a new sequence-stamped campaign run root and a new UTC
  timestamp.
- A rerun must rebuild or freshly verify the exact inputs it accepts; evidence
  from a superseded package set is reference only.
- A case and its dependants rerun after a changed shared input or contract.
- A plan passes only when every selected required case is `pass` or has an
  explicitly authorized qualification.
- Step 04 accepts only after `DEL-001` passes with no unresolved blocker and
  no stale artifact identity.

## 10. Out Of Scope

- upstream Perfetto unit, integration, and release-qualification suites;
- broad performance, overhead, PMU, trigger, or high-rate capture
  qualification;
- Ubuntu releases and architectures outside Ubuntu 22.04 amd64 and arm64;
- native arm64 source-package builds;
- Launchpad PPA publication; and
- upgrade and rollback qualification.
