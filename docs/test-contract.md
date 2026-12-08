# Acceptance Test Contract

Status: current

## 1. Purpose

This document owns the cumulative acceptance suite for the Ubuntu Perfetto
Debian packaging project. It defines stable test-case identities, execution
prerequisites, input binding, dependencies, result states, rerun behavior, and
evidence requirements.

The [PRD](prd.md) owns required outcomes. The
[Ubuntu Perfetto packaging design](ubuntu-perfetto-packaging-design.md) owns
durable package, build, service, socket, capture, and lifecycle contracts.
The [implementation plan](planning/implementation-plan.md) owns work order,
step gates, runnable handoffs, and evidence placement.

## 2. Acceptance Model

- The project has one cumulative test suite. A case validates a project
  contract; it does not belong to an implementation step or architecture.
- Gate selection is outside this contract: implementation work names the case
  IDs it requires. The test contract does not map cases to implementation work
  or define separate acceptance suites.
- The same package, service, capture, SDK, and lifecycle cases validate amd64
  and arm64. Architecture changes the execution environment and expected
  binary architecture, not the case's contract.
- Every case consumes exact inputs identified by path and SHA-256. Package
  cases consume the exact `.deb` files built from the canonical source set
  for that campaign.
- Tests of build helpers, fixture setup, or other project tooling may exist
  outside this contract. They do not substitute for package-level acceptance.
- `Status: current` makes this contract normative. It does not claim that the
  executable harness exists yet: implementation work that activates a case
  owns adding its entry point and fixtures before acceptance.

## 3. Test Case Registry

Case IDs are stable interfaces. A retired case keeps its ID and records its
retirement rather than being renumbered.

| ID | Acceptance outcome | Targets | Depends on |
|---|---|---|---|
| `SRC-001` | Source set, metadata, pin, version, and declarations are correct | Source, amd64, arm64 | None |
| `SRC-002` | Clean extraction reproduces the expected source and Debian tree | Source, amd64, arm64 | `SRC-001` |
| `PKG-001` | Runtime and development package layout and ownership are correct | amd64, arm64 | `SRC-001` |
| `PKG-002` | Architecture, ABI, dependency, and version metadata are correct | amd64, arm64 | `SRC-001` |
| `PKG-003` | Installed units, command versions, Lintian, and systemd validation pass | amd64, arm64 | `SVC-001` |
| `SVC-001` | Clean install, explicit enablement, and orderly restart behave correctly | amd64, arm64 | `PKG-001`, `PKG-002` |
| `SVC-002` | Service identities, hardening, sockets, and access boundaries are correct | amd64, arm64 | `SVC-001` |
| `CAP-001` | Installed services produce a usable scheduler capture with zero nonzero `data_loss` | amd64, arm64 | `SVC-002` |
| `SDK-001` | A consumer builds using only installed `perfetto-dev` metadata | amd64, arm64 | `PKG-001`, `PKG-002` |
| `SDK-002` | The packaged-SDK consumer emits expected TrackEvents into a lossless trace | amd64, arm64 | `SDK-001`, `SVC-002` |
| `LIF-001` | Package removal stops services and preserves groups and operator artifacts | amd64, arm64 | `SVC-001`, `CAP-001`, `SDK-002` |
| `LIF-002` | Purge removes package state while preserving operator artifacts | amd64, arm64 | `LIF-001` |
| `DEL-001` | Retired: Steps 02 and 03 own the combined source and architecture evidence | — | — |

### 3.1 Source Cases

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

### 3.2 Package Cases

`PKG-001` verifies runtime and development package contents at their
design-owned paths, including package ownership and modes. It covers packaged
daemon, CLI, private runtime library, units, identity metadata, documentation,
SDK headers, generated protobuf schemas, static library, and package metadata.
It also verifies that the runtime package does not ship capture configs,
trace-output directories, conffiles, tmpfiles, or `trace_processor_shell`, and
that the identity metadata declares exactly `g perfetto -`.

`PKG-002` verifies:

- Debian architecture fields match the execution target;
- all packaged executables and ELF objects have the expected architecture;
- every static library is the expected architecture;
- no foreign-architecture binary or library is present;
- dependencies are resolvable within the declared Ubuntu 22.04 package set;
  and
- package versions and the Perfetto pin match the packaging design.

`PKG-003` verifies:

- installed units are byte-for-byte equal to the units extracted from the
  exact runtime package and the design-owned expected units, including
  `Restart=on-failure` and `RestartSec=2s` for both services;
- `lintian` reports no errors or unexplained exceptions;
- both installed units pass `systemd-analyze verify`; and
- installed runtime command versions match the pinned revision.

### 3.3 Installed Integration Cases

`SVC-001` installs the exact runtime and development packages on a clean
environment and verifies:

- both units are inactive and disabled immediately after installation;
- explicit enablement succeeds;
- `traced` and `traced-probes` become active without restart loops;
- a clean stop and start uses the design-owned order: probes stop before the
  broker, the broker starts before probes, and startup waits for service and
  socket readiness;
- `perfetto --query` reports `linux.ftrace` and zero active sessions after the
  restart; and
- the target remains healthy after startup.

`SVC-002` verifies:

- `perfetto --query` reports the packaged `linux.ftrace` producer;
- no tracing session is active before a test session starts;
- `traced` runs as `DynamicUser=yes` and not as root;
- `traced-probes` runs as root;
- the packaged hardening and restart properties are active for both units;
- package-created group, ownership, and modes match the packaging design;
- consumer and producer socket paths, modes, ownership, and positive and
  negative access checks pass;
- ordinary users cannot access tracefs while the packaged privileged producer
  can; and
- `/proc/sys/kernel/perf_event_paranoid` remains unchanged at `2`.

### 3.4 Capture Cases

`CAP-001` uses the installed CLI and services with a bounded ftrace
configuration centered on `sched/sched_switch`. A short deterministic workload
must produce:

- a non-empty finalized trace;
- scheduler-derived rows proving the capture is usable;
- zero nonzero `data_loss` rows; and
- recorded config identity, package checksums, target metadata, and analysis
  tool identity.

### 3.5 SDK Cases

`SDK-001` compiles the contract-owned example worker using only installed
`perfetto-dev` pkg-config or CMake metadata, headers, and the packaged static
library. The build defines `NDEBUG` to match the release static library and
must not reference the repository source tree or staged build output.

`SDK-002` runs that worker while the installed runtime services capture
TrackEvents. The trace must contain the expected slices and counters with zero
nonzero `data_loss` rows and must be analyzable by the `v57.2` Trace Processor.

### 3.6 Lifecycle Cases

`LIF-001` begins with both services active, then removes both binary packages
and verifies that:

- the maintainer scripts stop probes before the broker;
- packaged binaries and units are removed;
- package configuration state remains as designed before purge;
- the persistent `perfetto` group remains; and
- operator-owned trace artifacts retain their paths, modes, and checksums.

`LIF-002` purges both packages and verifies that:

- remaining package configuration state is removed;
- the `perfetto` group is removed; and
- operator-owned trace artifacts retain their paths, modes, and checksums.

### 3.7 Retired Cases

`DEL-001` is retired. It previously required a separate final delivery
manifest. Steps 02 and 03 already bind each architecture package set to the
same accepted canonical source and retain its package, installed-integration,
trace, SDK, and lifecycle evidence. No separate combined delivery gate is
required.

## 4. Execution Environments And Prerequisites

Prerequisites belong to the environment role and execution target. A case does
not redefine host prerequisites.

### 4.1 Build Environments

The build environment is Ubuntu 22.04 with a Debian architecture matching the
binary package architecture. The build command infers the target from that
active architecture.

The amd64 build environment runs on amd64. The arm64 build environment runs on
arm64 hardware or in a QEMU-backed arm64 userspace container on amd64. In both
arm64 variants, `uname`, the Debian architecture, `Build-Depends`, compiler,
and package outputs are arm64. The project does not require or select a
particular container runtime or image.

Each build environment has:

- `debhelper`, `dpkg-dev`, `generate-ninja`, `libprotoc-dev`, `ninja-build`,
  `pandoc`, `python3`, `protobuf-compiler`, and `zlib1g-dev`;
- `lintian`, `systemd`, native `gcc` and `g++`, `pkg-config`, source archive
  tools, ZIP tooling, and SHA-256 tooling;
- approved HTTPS access to the pinned GitHub source and release metadata;
- approved transport access to the arm64 target for Step 03.

Cross compilers, foreign architectures, and architecture-suffixed development
packages are not build prerequisites. The environment executes `SRC-001` and
`SRC-002` for its architecture campaign. Their hashed results are carried in
the campaign run root.

### 4.2 Installed amd64 Environment

The installed-validation environment is clean Ubuntu 22.04 amd64 with:

- root or approved `sudo`;
- systemd that accepts every packaged unit directive;
- mounted `tracefs` at `/sys/kernel/tracing`;
- a non-empty `/sys/kernel/tracing/available_events` containing
  `sched:sched_switch`;
- `perf_event_paranoid=2`, which remains unchanged throughout the run;
- account and group tools, `runuser`, and `pkg-config`;
- a native compiler for the packaged-SDK consumer; and
- the capacity to run the bounded deterministic capture workload.

### 4.3 arm64 Target

The target is Ubuntu 22.04 arm64 with:

- root or approved `sudo`;
- systemd that accepts every packaged unit directive;
- mounted `tracefs` at `/sys/kernel/tracing`;
- a non-empty `/sys/kernel/tracing/available_events` containing
  `sched:sched_switch`;
- `perf_event_paranoid=2`, which remains unchanged throughout the run;
- account and group tools, `runuser`, and `pkg-config`;
- a native arm64 compiler for the packaged-SDK consumer;
- `lintian` for target-side static package validation;
- the native `v57.2` Trace Processor defined in Section 4.5;
- approved transfer and command access from the amd64 workstation; and
- the capacity to run the bounded deterministic capture workload.

The target does not require a repository checkout.

### 4.4 Analysis Environment

Each validation environment uses the native `v57.2` Trace Processor
dependency defined in Section 4.5. Completed traces are analyzed without
rewriting them. The amd64 build environment validates amd64 packages and
analysis tooling; the arm64 target validates arm64 packages and analysis
tooling. Returned target artifacts remain available for evidence
reconciliation.

### 4.5 Step 00 Preflight And Analysis Tooling

Step 00 validates only the local amd64 build environment, pinned source access,
local readiness observations, and analysis tooling. It does not contact the
arm64 build environment or target.

Preflight findings use these meanings:

| Finding | Meaning |
|---|---|
| `pass` | A current Step 00 requirement is met |
| `observation` | Non-gating local context is recorded |
| `deferred` | A later named step owns the requirement |
| `blocker` | A current Step 00 requirement is unmet |

These findings are not acceptance case results and do not create another
acceptance suite. Local tracefs and perf-policy findings are observations for
Step 02 readiness.

The `v57.2` analysis dependency consists of the official Perfetto release
assets for the execution architecture:

| Architecture | Asset | Size | Archive SHA-256 | Archive member | Installed SHA-256 |
| --- | --- | ---: | --- | --- | --- |
| amd64 | `linux-amd64.zip` | `13102121` | `a5354a4a133cc629bb398da53c95515e5a49d4bd96edfebe1ebc3221c85d936f` | `linux-amd64/trace_processor_shell` | `55ba613fc6d4f71df81eee2dbfc293020063655c241b3e314bff75345b802684` |
| arm64 | `linux-arm64.zip` | `12480509` | `1a15f63477c03984f8117929484cf599ad8410e0b638f23d2ac1b023679ca10e` | `linux-arm64/trace_processor_shell` | `1dcc1d9aaff2eb92e8bc58f1957e4e445600294bd61dbc09345c1018c5ff0868` |

The required member is installed without renaming or wrapping at:

`/usr/local/bin/trace_processor_shell`

The installed file must be a root-owned regular executable with mode `0755`,
match the execution architecture, have the archive-member SHA-256, and report a
version beginning `Perfetto v57.2`.

Step 00 validates the amd64 installation on its build environment. Step 03
validates the arm64 installation on the target; the arm64 installation is
deferred during Step 00. The release assets are external tooling and are not
acquired or produced by repository tooling.

## 5. Input Manifest

Before a test run, record every acceptance input with:

- source and target architecture;
- repository-relative or run-root-relative path;
- SHA-256 checksum;
- producing workflow or external provenance; and
- whether the input is a canonical source file, binary package, trace config,
  SDK fixture, analysis tool, or target identity.

Source and binary package inputs may reside under `out/` during the campaign,
but each case result records their exact paths and checksums. Acceptance
evidence copied into the campaign run root must match the input manifest.

A changed source package, binary package, config, fixture, or analysis tool
invalidates prior results that consumed the previous input.

## 6. Dependencies And Result States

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

## 7. Evidence Requirements

For each executed case, preserve or reference bounded evidence containing:

- the case ID and result state;
- exact input and produced-artifact paths and SHA-256 checksums;
- execution target and environment identity;
- command logs under the campaign run root;
- assertion results needed to establish the case outcome;
- applicable trace-loss and `ftrace_setup_errors` results;
- failure and owning-layer details for `fail` or `blocked`; and
- the authorizing owner, scope, and rationale for `qualified`.

The evidence representation and filenames may be selected when the test
runner is implemented. Detailed command output remains in bounded logs under
the campaign run root. Secrets and unrelated host or application data must not
be recorded.

## 8. Rerun And Acceptance Rules

### 8.1 Execution Procedure

Before executing a step's required cases:

1. Allocate a new campaign run root with
   [`tools/new-run-root.sh`](../tools/new-run-root.sh).
2. Verify the execution prerequisites for the case targets and stop with a
   `blocked` result when a required prerequisite is unavailable.
3. Record every acceptance input and its SHA-256 in the input manifest.
4. Execute cases only after their declared dependencies have results for the
   same inputs.
5. Preserve each case result and bounded evidence under the campaign run root.
6. Record the exact command, environment identity, result state, and run-root
   location before reporting the step outcome.
7. On a failure, repair the owning layer and rerun affected cases in a new
   campaign run root.

Step documents select required case IDs and other runnable checkpoints; they do
not define a second execution sequence.

### 8.2 Rerun And Acceptance Rules

- Every rerun uses a new sequence-stamped campaign run root and a new UTC
  timestamp.
- A rerun must rebuild or freshly verify the exact inputs it accepts; evidence
  from a superseded package set is reference only.
- A case and its dependants rerun after a changed shared input or contract.
- A set of required cases passes only when every selected case is `pass` or
  has an explicitly authorized qualification.

## 9. Out Of Scope

- upstream Perfetto unit, integration, and release-qualification suites;
- broad performance, overhead, PMU, trigger, or high-rate capture
  qualification;
- Ubuntu releases and architectures outside Ubuntu 22.04 amd64 and arm64;
- Launchpad PPA publication; and
- upgrade and rollback qualification.
