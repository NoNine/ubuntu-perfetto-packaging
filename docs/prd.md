# PRD: Ubuntu Perfetto Debian Source Packaging

Status: current

## 1. Problem

Ubuntu users and application teams need a maintained Debian packaging path for
a pinned Perfetto release that includes the project-specific
`perfetto-dev` package and Ubuntu 22.04-compatible runtime integration.
Existing distribution packages do not satisfy the required revision, package
set, and support boundary.

The project must verify that the Debian source package can build the intended
binary packages and that those exact binary packages work after installation.
It does not need to establish general upstream Perfetto correctness.

## 2. Users And Stakeholders

- **Debian source-package consumers:** maintainers and build systems that
  extract and build the delivered source package.
- **Ubuntu operators:** users who install the resulting runtime package and
  expect the packaged services and client command to work.
- **Application developers:** users of `perfetto-dev` who compile and run a
  Perfetto client against the packaged SDK.
- **Packaging maintainers:** teams responsible for the pin, Debian metadata,
  package lifecycle, and validation evidence.

## 3. Objective

Deliver a canonical Debian source-package set whose declared build
dependencies produce architecture-correct amd64 and arm64 binary packages, and
prove the installed packages work through a small set of Debian-specific and
Perfetto integration smokes.

The Perfetto revision and Debian package version are durable packaging-design
facts, not PRD facts.

## 4. Requirements

### 4.1 Source Package

The project must deliver the complete Debian source-package set: `.dsc`,
upstream `.orig` tarball, and Debian changes tarball.

The `.dsc` must identify the intended source revision, package version, source
format, and referenced-file checksums. A clean extraction must reproduce the
Debian packaging tree and pinned upstream source.

The source package must declare the tools and development libraries needed to
build through Debian `Build-Depends`. Building from the source package must not
require undeclared project-local tools or staged development-build artifacts.

### 4.2 Binary Packages

One canonical source-package set must produce:

- `perfetto`, the runtime package containing the daemon, probes, CLI, private
  runtime library, systemd units, identity metadata, manpages, and docs.
- `perfetto-dev`, the development package containing the Perfetto SDK headers,
  generated protobuf schemas, target-architecture static client library, and
  pkg-config/CMake metadata.

The amd64 packages must be built natively. The arm64 packages must be
cross-built on Ubuntu 22.04 amd64 and must contain only arm64 binaries and
libraries.

### 4.3 Installed Debian Integration

The exact binary packages built from the source package must satisfy these
outcomes after installation:

- Package-owned files appear at their declared paths.
- Package installation does not silently start or enable tracing services.
- Explicit service enablement starts `traced` and `traced-probes` successfully.
- The service health path lists the packaged Linux producer and reports no
  active tracing sessions.
- The consumer socket is restricted to group `perfetto` with mode `0660`.
- The producer socket is mode `0666`, while producer registration does not
  grant consumer or kernel privileges.
- Runtime package dependencies, account/group creation, installed file modes,
  and systemd unit validity remain within the package design.

### 4.4 Perfetto Integration Smoke

The installed runtime package must produce a short system trace using a
reviewed ftrace configuration. The trace must contain expected scheduler
evidence and have zero nonzero `data_loss` statistics.

An application consumer built only against installed `perfetto-dev` metadata
must run and emit TrackEvent slices/counters into a short trace. Validation
must confirm the expected event counts and zero nonzero `data_loss`
statistics.

These checks prove package usability. They do not constitute upstream
performance benchmarking, full source coverage, or general Perfetto
qualification.

### 4.5 Removal And Purge

Removing the packages must remove their binaries and units while retaining
operator-owned trace artifacts and the persistent `perfetto` group.
Purging must remove package configuration state and the group without deleting
operator-owned trace artifacts.

### 4.6 Reproducible Evidence

For each accepted architecture, evidence must identify:

- source-package filenames and SHA-256 checksums;
- binary-package filenames and SHA-256 checksums;
- the Perfetto pin and Debian package version;
- build mode, architecture, compiler, and relevant build dependencies;
- the Ubuntu release, architecture, and kernel of the installed test target;
- service, socket, capture, SDK, install, and purge results;
- bounded logs and trace loss statistics.

## 5. Supported Scope

- Ubuntu 22.04 LTS.
- amd64 native package builds and installed-package validation.
- arm64 cross-builds and installed-package validation on the supported arm64
  test target.
- Runtime and development binary packages derived from one canonical source
  package.

Ubuntu 24.04 is the next operating-system version for adoption, but it is
deferred and is not part of current acceptance.

## 6. Non-Goals

- Qualifying the upstream Perfetto project or running its broad unit and
  integration suites.
- Launchpad PPA creation, publication, or archive maintenance.
- Signed public distribution.
- Upgrade and rollback qualification.
- Full performance, overhead, PMU, trigger, remote-debugging, or high-rate
  capture qualification.
- Package support for Ubuntu releases, architectures, kernels, or hypervisors
  outside the supported scope.
- Replacing journald, metrics, audit logging, or continuous profiling.

## 7. Success Criteria

The project succeeds when:

1. The canonical Debian source-package set is complete and checksummed.
2. The source package cleanly builds amd64 and arm64 binary packages through
   the documented native/cross build paths.
3. The built `perfetto` and `perfetto-dev` packages pass package-layout,
   dependency, architecture, Lintian, unit, install, purge, service, socket,
   system-trace, and SDK-smoke checks on both supported architectures.
4. The accepted evidence identifies the exact source and binary artifacts used
   for each result.

## 8. Open Questions

- The implementation plan now exists. The test contract and execution ledger
  will be created during Step 00 before package behavior is accepted.
- The old runtime-tracing project on `master` will be classified as historical
  in later work; this PRD does not prescribe whether that is done through
  documentation, tags, or branch retirement.
