# Ubuntu Perfetto Debian Packaging Design

Status: current

## 1. Purpose

This document defines the Debian source and binary package structure for a
pinned Perfetto release on Ubuntu 22.04. It owns the revision pin, package
layout, build mechanics, identities, systemd units, socket permissions,
maintainer-script behavior, runtime prerequisites, and installed-package smoke
requirements. These are inputs to source-package generation, not post-install
implementation choices. The
[acceptance test contract](test-contract.md) owns acceptance execution
environments, test-tool provisioning, and test-only tool installation.

The [PRD](prd.md) owns required outcomes and scope. The research under
[`discussions/`](discussions/) is non-normative.

## 2. Architecture at a glance

Perfetto separates the tracing system into the following responsibilities:

- **Consumers** configure, start, stop, and read sessions.
- **`traced`** is the long-lived session manager, producer registry, config
  router, and central-buffer owner.
- **Producers** expose named data sources and write protobuf `TracePacket`s
  through shared memory. Producers are not trusted to decide what a session
  may collect.
- **`traced_probes`** is the privileged producer for tracefs, `/proc`, `/sys`,
  and Linux perf sources.
- **Trace Processor** parses the finished protobuf stream and provides SQL and
  UI analysis.

Ubuntu-specific integrations are kept as producers rather than added to the
core service. The `linux.systemd_journald` source, for example, runs inside
`traced_probes` and emits selected journal records without making `traced`
understand journald storage or filtering semantics.

```mermaid
flowchart TB
  subgraph Operators[Operators and automation]
    CLI[perfetto CLI]
    Agent[Capture agent / CI job]
    UI[Perfetto UI or local Trace Processor]
  end

  subgraph Runtime[Target host]
    Consumer["Consumer endpoint<br/>group perfetto, 0660"]
    Service["traced<br/>sessions + registry + buffers"]
    ProducerSock["Producer endpoint<br/>world-writable 0666"]
    Probes["traced_probes<br/>tracefs + /proc + /sys + perf"]
    App["Instrumented application<br/>Perfetto SDK producer"]
    Output["Trace artifact<br/>operator-chosen path"]
  end

  Kernel["Linux kernel<br/>tracefs + perf events"] --> Probes
  Journald[systemd-journald] --> Probes
  CLI --> Consumer --> Service
  Agent --> CLI
  App --> ProducerSock --> Service
  Probes --> ProducerSock
  Service --> Output
  Output --> UI
  UI --> Analysis[PerfettoSQL / metrics / reports]
```

The overview includes journald, UI, capture automation, and capture-policy
context so the package is understood within the complete tracing system. The
PRD still owns acceptance scope: broad journald and trigger workflows, UI
operation, and general capture policy are not package gates.

### 2.1 Runtime components and ownership

| Component | Runs as | Responsibility | Owner |
| --- | --- | --- | --- |
| `traced` | unprivileged `DynamicUser` service (supplementary group `perfetto`) | Session lifecycle, data-source registry, config validation/routing, central buffers, flush/stop, consumer readback | Packaging maintainers for the service ABI and package; operators for sessions |
| `traced_probes` | root service with the Debian 56.0-1 minimal systemd hardening (`PrivateTmp`, `ProtectHome`); capability-bounded profile is a future option only if validated | Reads tracefs, `/proc`, `/sys`, and perf; converts records to Perfetto packets | Packaging maintainers, with host/kernel administrators |
| `perfetto` CLI | invoking operator or capture-agent account | Submits config, controls a session, writes or streams the result | Operators and capture automation |
| Perfetto SDK library (`perfetto-dev`) | application account | Registers `track_event` or custom data sources and emits app-owned events | Application teams for event semantics; packaging maintainers for the SDK ABI |
| `linux.systemd_journald` source (in `traced_probes`) | runs inside root `traced_probes` | Reads a filtered journald view and emits structured log packets when a capture config selects it | Operators and security review; not an acceptance gate |
| systemd units | PID 1 | Starts services in the right order, restarts failed daemons, and creates `/run/perfetto` at runtime | Packaging maintainers |
| Trace Processor / UI | analyst account or local browser | Parses, queries, and visualizes a completed trace | Analysts; Trace Processor is external tooling |
| Capture policy and configs | configuration repository | Defines approved source sets, retention, redaction, and trigger policy | Operators with security/privacy review; outside package acceptance |
| Kernel configuration and tracefs availability | host kernel | Provides tracepoints, PMU events, clocks, and permissions | Host/kernel administrators |

The packaging maintainers own the service ABI and package release.
Application teams own the meaning and rate of their custom events. No role
owns another team's event semantics, and application events are not an audit
record.

### 2.2 Responsibility boundary

The boundary is intentionally split into four planes:

1. **Control plane:** only consumers in the `perfetto` group, or an approved
   capture agent, may submit a `TraceConfig`, activate a trigger, stop a
   session, or read a trace. The control plane is the authority to collect
   sensitive data.
2. **Data plane:** producers may register named sources and write packets while
   the service is running. A producer cannot enable ftrace, change another
   producer's config, read central buffers, or read another process's memory.
3. **Kernel plane:** `traced_probes` alone changes tracefs and opens privileged
   perf events. The service does not hand tracefs file descriptors to
   applications.
4. **Analysis plane:** Trace Processor reads a completed artifact. SQL
   predicates and UI visibility are analysis choices; they do not
   retroactively reduce collection or redact a file already written.

The service is responsible for lifecycle and resource enforcement, not for
deciding whether a slice named `database.query` is semantically correct. The
application is responsible for event correctness, bounded names, units, and
privacy.

## 3. Pinned Baseline

- Debian package version: `57.2-1`
- Upstream source:
  `https://github.com/google/perfetto`

The normative machine-readable upstream pin is
[`build/perfetto-pin.json`](../build/perfetto-pin.json). It owns the Perfetto
tag, commit, release date, upstream version, archive identity, source directory,
and source-content hashes. Changes to that manifest are packaging-design
changes and require review against this document.

The daemon, CLI, SDK headers, generated protobuf schemas, static client
library, and package metadata come from the revision in that manifest. No
source patches are part of the current design. A required source divergence is
a design change and must be documented here before implementation.

The protobuf trace format and SQL analysis files are portable across
architectures. Binaries and static libraries are architecture-specific.

## 4. Source Package

The canonical Debian source package set is:

- `perfetto_57.2-1.dsc`
- `perfetto_57.2.orig.tar.gz`
- `perfetto_57.2-1.debian.tar.xz`

The source format is Debian `3.0 (quilt)`. The Debian changes tarball contains
the project packaging tree:

```text
debian/
  README.Debian
  README.source
  changelog
  control
  copyright
  get-cpu
  make-manpage
  perfetto-dev.install
  perfetto-dev.README.Debian
  perfetto.docs
  perfetto.install
  perfetto.manpages
  perfetto.pc.in
  perfetto.sysusers
  perfettoConfig.cmake
  postinst
  postrm
  prerm
  rules
  source/format
  traced-probes.service
  traced.service
```

The source package must extract with `dpkg-source -x` and build without
consuming project-local development-build output.

## 5. Build Dependencies

The source package declares these build dependencies:

```text
debhelper-compat (= 13)
dpkg-dev
generate-ninja
libprotoc-dev
ninja-build
pandoc
python3
protobuf-compiler
zlib1g-dev
```

The package build uses:

- system GCC with `is_clang=false`;
- Ubuntu `gn` and `ninja`;
- Ubuntu protobuf compiler and libraries;
- system zlib;
- Perfetto shared build logic;
- no hermetic Perfetto buildtools for the package build.

The GN invocation disables integration tests and upstream unit-test targets
that are not part of acceptance.

The package build uses the Debian hardening policy and the following fixed GN
arguments:

```text
is_debug=false
use_custom_libcxx=false
is_hermetic_clang=false
is_clang=false
skip_buildtools_check=true
enable_perfetto_integration_tests=false
enable_perfetto_unittests=false
enable_perfetto_x64_cpu_opt=false
enable_perfetto_re2=false
perfetto_use_system_protobuf=true
perfetto_use_system_zlib=true
perfetto_enable_git_rev_version_header=false
target_os="linux"
sysroot="/"
```

The target CPU and architecture-specific compiler flags come from the Debian
host architecture. `DEB_BUILD_MAINT_OPTIONS` enables all Debian hardening
options, and `dpkg-buildflags` supplies the exported compiler and linker
flags. The private runtime library uses the link-time rpath
`/usr/lib/perfetto`.

The package build invokes `dh_installsysusers` explicitly. Jammy's debhelper
13.6 predates the `dh-sequence-installsysusers` addon, so relying on the
default sequence would omit the `perfetto` group declaration.

## 6. Binary Packages

The package set has one runtime package and one optional development package:

| Package | Required contents | Intended installation |
| --- | --- | --- |
| `perfetto` | `perfetto`, `traced`, `traced_probes`, systemd units, manpages, identity metadata, and docs | Every target that captures traces |
| `perfetto-dev` | SDK headers (modular), `libperfetto_sdk.a`, exported protobuf schemas, and CMake/pkg-config metadata | Build machines and targets compiling custom applications |

### 6.1 `perfetto`

Architecture: `amd64` and `arm64`.

This is the runtime package for every target that captures traces. It remains
usable without `perfetto-dev`.

Required installed files:

```text
/usr/bin/perfetto
/usr/sbin/traced
/usr/sbin/traced_probes
/usr/lib/perfetto/libperfetto.so
/usr/lib/systemd/system/traced.service
/usr/lib/systemd/system/traced-probes.service
/usr/lib/sysusers.d/perfetto.conf
/usr/share/man/man1/perfetto.1.gz
/usr/share/man/man8/traced.8.gz
/usr/share/man/man8/traced_probes.8.gz
/usr/share/doc/perfetto/README.Debian
/usr/share/doc/perfetto/README.source
```

The package ships no capture configs, output directories, conffiles, or
tmpfiles.

The runtime package depends on `systemd` and the shared-library dependencies
generated by `dpkg-shlibdeps`. Build and installed-package validation run on
Ubuntu 22.04; the package must not acquire a newer C library or C++ runtime
requirement from an unrelated build host.

### 6.2 `perfetto-dev`

Architecture: `amd64` and `arm64`.

Required installed content:

```text
/usr/include/perfetto/perfetto/
/usr/include/perfetto/protos/perfetto/
/usr/include/perfetto/perfetto_build_flags.h
/usr/lib/<multiarch>/libperfetto_sdk.a
/usr/lib/<multiarch>/cmake/perfetto/perfettoConfig.cmake
/usr/lib/<multiarch>/pkgconfig/perfetto.pc
/usr/share/doc/perfetto-dev/README.Debian
```

The static client library is Perfetto's release client archive, published as
`libperfetto_sdk.a`. CMake and pkg-config expose one SDK include root and the
matching `-fno-rtti` ABI flag.

The development package does not ship:

- an amalgamated `perfetto.h`/`perfetto.cc` pair;
- `BUILD.gn` files;
- generated make-dep files;
- empty protozero implementation stubs.

`perfetto-dev` depends on `zlib1g-dev` to close the static library link
contract.

This package is optional. It is installed on build machines and targets that
compile Perfetto SDK consumers; it does not replace the runtime package on a
capture target.

The packaged SDK is a release build. Its metadata supplies the matching
`-fno-rtti` flag, and consumers define `NDEBUG` to match the release DCHECK
state of the static library.

`trace_processor_shell` is not packaged. Analysis environments consume the
separate native `v57.2` analysis dependency defined by the
[acceptance test contract](test-contract.md). The daemon, CLI, SDK headers,
static client library, and protobuf schemas remain on the single revision in
Section 3 so the producer protocol and `TraceConfig` schema cannot drift
between packages.

## 7. Ubuntu 22.04 Runtime Integration

### 7.1 Accounts, Groups, And Paths

The persistent identity is the `perfetto` group, declared through
`systemd-sysusers`. No static service user is created.

```text
# The only persistent identity: the consumer group for socket ownership.
# No static service accounts; traced uses DynamicUser.
g perfetto -
```

This follows the Debian `perfetto` 56.0-1 identity model while selecting the
sysusers mechanism upstream Debian adopted after that release. The package
does not grant group membership; operators and capture agents join `perfetto`
explicitly when they need the consumer control path.

| Identity | Access |
| --- | --- |
| `perfetto` group | Consumer socket (0660). Operators and capture agents join this group to control sessions and read traces through the service |
| `traced` (DynamicUser) | Runtime identity of the broker; no persistent account. Supplementary group `perfetto` lets it set socket ownership |
| `traced_probes` (root) | Kernel interfaces only (tracefs, `/proc`, `/sys`, perf); runs as root with Debian 56.0-1 minimal hardening (`PrivateTmp`, `ProtectHome`). A capability-bounded profile is a future option only if validated |

The service contract uses:

```text
/run/perfetto/traced-consumer.sock
  mode 0660, group perfetto

/run/perfetto/traced-producer.sock
  mode 0666
```

The consumer socket is the authorization boundary for session control and
trace readback. The producer endpoint is world-writable so unprivileged
processes can register and emit events. Producers are never trusted: the
service validates producer input, appends the producer UID for offline
attestation, and keeps producers isolated from central buffers. Registration
grants no consumer control, tracefs access, or kernel privilege.
Producer-name filters and buffer sizing are session activation and resource
controls, not admission controls.

The runtime directory `/run/perfetto` is owned and created by
`traced.service` with mode `0755`. Socket paths are set explicitly on both
services so neither daemon falls back to a `/tmp` path.

Trace output must use an operator-selected path outside `/tmp` and a
restrictive umask, for example `007`. Traces commonly contain command lines,
file paths, request data, and application strings. The package creates no
trace-output directory, capture config, conffile, or tmpfile. An
operator-owned retention policy is required, but package removal and purge
preserve trace artifacts regardless of that policy.

### 7.2 systemd Services

The units are installed under `/usr/lib/systemd/system` through the Jammy
usrmerge path. The exact packaged `traced.service` contract is:

```ini
[Unit]
Description=Perfetto tracing service daemon
Documentation=https://perfetto.dev/docs/

[Service]
# The service handles its own daemonization.
Type=forking

# Explicitly set socket paths to guarantee agreement between the service,
# probes, and clients, overriding any internal build defaults.
Environment=PERFETTO_PRODUCER_SOCK_NAME=/run/perfetto/traced-producer.sock
Environment=PERFETTO_CONSUMER_SOCK_NAME=/run/perfetto/traced-consumer.sock

# Define socket access controls:
# Producer (0666): world-writable to allow any process to emit trace events.
# Consumer (0660): restricted to members of the 'perfetto' group.
ExecStart=/usr/sbin/traced \
    --background \
    --set-socket-permissions perfetto:0666:perfetto:0660

Restart=on-failure
RestartSec=2s

# Security: run as a transient, unprivileged user; join the static 'perfetto'
# group only to set socket ownership.
DynamicUser=yes
SupplementaryGroups=perfetto

RuntimeDirectory=perfetto
RuntimeDirectoryMode=0755

NoNewPrivileges=true
PrivateTmp=no
PrivateDevices=yes
PrivateNetwork=yes
ProtectHome=true
ProtectSystem=yes
RestrictAddressFamilies=AF_UNIX
SystemCallArchitectures=native

[Install]
WantedBy=multi-user.target
```

The exact packaged `traced-probes.service` contract is:

```ini
[Unit]
Description=Perfetto data sources for system tracing (ftrace and /proc pollers)
Documentation=https://perfetto.dev/docs/
Requires=traced.service
After=traced.service local-fs.target
RequiresMountsFor=/sys/kernel/tracing
ConditionPathIsDirectory=/sys/kernel/tracing

[Service]
Type=forking
Environment=PERFETTO_PRODUCER_SOCK_NAME=/run/perfetto/traced-producer.sock
ExecStart=/usr/sbin/traced_probes --background
Restart=on-failure
RestartSec=2s
User=root
Group=root
ProtectHome=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
```

Both units are enabled through `multi-user.target`. The probes unit requires
the broker and tracefs mount before it can start. `traced.service` does not
depend on or start after the probes service.

### 7.3 Install, Start, And Restart

Package installation registers the units with
`dh_installsystemd --no-enable --no-start`. It does not enable or start either
service. The daemons are enabled explicitly during deployment:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now traced.service
sudo systemctl enable --now traced-probes.service
systemctl --no-pager --full status traced.service traced-probes.service
perfetto --query
```

After starting the broker, wait for an active service and the consumer
socket. After starting probes, wait for an active service and confirm
`linux.ftrace` registration through `perfetto --query`.

A clean restart stops `traced-probes.service` first and then
`traced.service`. It starts the broker first, waits for readiness, starts
probes, and confirms both a re-registered `linux.ftrace` producer and zero
active tracing sessions. Both services use the restart policy in their
packaged units; restart tests wait for readiness instead of assuming that
systemd restart completion means socket or producer readiness.

### 7.4 Maintainer Scripts

Maintainer scripts are idempotent, use `#DEBHELPER#`, and handle the defined
Debian invocation arguments without starting tracing unexpectedly.

- `postinst` performs no direct service start. The debhelper-generated systemd
  snippets reload unit state and register the units while preserving the
  disabled and inactive installation state.
- `prerm` handles `remove`, `upgrade`, and `deconfigure`. When systemd is
  running and `traced.service` is active, it creates the
  `/run/perfetto/draining` marker, queries the active-session count, waits at
  most 10 seconds when sessions are active, then stops
  `traced-probes.service` before `traced.service`.
- `postrm` removes the `perfetto` group only for purge, using a best-effort
  system-group removal. It performs no group removal for ordinary package
  removal.
- Neither maintainer scripts nor package removal deletes operator-owned trace
  artifacts.

The drain marker asks external capture automation not to begin a new session
and gives active sessions a bounded opportunity to finish before the services
stop. Upgrade and rollback qualification remain outside this project even
though the packaged scripts retain defined removal and upgrade arguments.

### 7.5 Tracefs And Kernel Prerequisites

Installed-package validation runs on Ubuntu 22.04 amd64 and arm64 targets
whose systemd accepts every packaged unit directive. The host validation
checks:

```bash
uname -m
uname -r
mountpoint /sys/kernel/tracing
test "$(findmnt -n -o FSTYPE /sys/kernel/tracing)" = tracefs
test -r /sys/kernel/tracing/available_events
grep -qx 'sched:sched_switch' /sys/kernel/tracing/available_events
test -r /proc/sys/kernel/perf_event_paranoid
test "$(cat /proc/sys/kernel/perf_event_paranoid)" = 2
```

The `perf_event_paranoid=2` value is an acceptance-environment prerequisite,
not a package-installed kernel policy. Installation and tests must not lower
or otherwise rewrite it. Additional events are discovered from
`available_events`; only `sched/sched_switch` is required by the acceptance
capture. The target must deny ordinary-user tracefs access while allowing the
root probes service to write the required sources.

### 7.6 Ubuntu Release Compatibility

| Release | Typical GA kernel | Compatibility rule |
| --- | --- | --- |
| Ubuntu 22.04 LTS | 5.15 series | Use the common Perfetto service and SDK contract; discover ftrace and optional PMU events at runtime. Use only systemd directives available in Jammy |
| Ubuntu 24.04 LTS | 6.8 series | Deferred and not part of current acceptance |

The service and SDK contracts are defined for Ubuntu 22.04 only. Ubuntu 24.04
adoption requires a separate compatibility and acceptance change.

## 8. Build And Release Flow

The package commands use one output root. `--out` selects that root and
defaults to `out/`; every source, cache, build, distribution, and release path
is defined relative to it. Callers do not select individual artifact
directories. Relative values, including the default, resolve from the command's
current working directory.

### 8.1 Canonical Source Generation

One source package set is generated first from the pinned upstream archive and
the repository Debian packaging tree. The source tree must contain the pinned
upstream source under its Debian source directory name, the repository
packaging tree under `debian/`, and no binary build output or other unvalidated
staged artifacts.

The source command caches the pinned upstream archive at
`<out>/downloads/source/<project>-<commit>.tar.gz`. An existing cache entry is
reused only when it is a regular, non-symlink file whose size and SHA-256 match
`build/perfetto-pin.json`; a valid cache hit does not download. A missing entry
is downloaded to a unique temporary file in the cache directory, verified, and
atomically renamed into place. An invalid entry is an error unless the operator
explicitly requests `--refresh-source-archive`, which downloads and replaces it.

The cache is builder-local disposable state and is not acceptance evidence.
For an offline build or trusted-mirror fallback, the operator places the
verified archive at the contract-owned cache path before generation. The source
command performs the same size and SHA-256 verification. The cached upstream
archive is distinct from the canonical Debian `.orig.tar.gz`, which is generated
from the verified extracted source tree and published only under
`<out>/debian-source/`.

From the directory containing the prepared `perfetto-57.2/` tree, generate the
canonical source package with the Debian-native command:

```bash
# release_date from build/perfetto-pin.json.
SOURCE_DATE_EPOCH="$(date -u -d '2026-07-07 00:00:00' +%s)" \
  dpkg-source -b perfetto-57.2
```

This produces the `.dsc`, `.orig.tar.gz`, and `.debian.tar.xz` files in the
parent directory. The date expression must be updated from `release_date` when
the pin changes.

The normal generation workflow trusts successful `dpkg-source -b` output for
the internal metadata and checksums in the canonical source-package files. It
requires the expected artifact inventory, records their SHA-256 values, and
publishes the set without parsing or extracting it again. Independent manifest
verification belongs to `SRC-001`; independent clean extraction belongs to
`SRC-002`.

### 8.2 Shared Binary Build Mechanics

Later architecture builds consume the exact source-package set generated in
Section 8.1 and accepted by the source cases. They must not independently
regenerate an unverified source tree.

Both binary targets use a persistent, builder-owned workspace at
`<out>/<target>/debian/build/`. The workspace contains the extracted source tree,
the GN/Ninja build state, and a `source.sha256` marker covering the canonical
`.dsc`, `.orig.tar.gz`, and `.debian.tar.xz`.

The builder reuses the workspace only when the marker matches the canonical
source hashes and the extracted package metadata still validates. A reused
workspace invokes `dpkg-buildpackage` with `-nc`; a missing, mismatched, or
invalid workspace, or an explicit `--clean`, discards only that target's
workspace, extracts the canonical source afresh, and performs a clean build.
Toolchain or dependency changes require an explicit clean build. Every build
removes the previous expected package outputs before compilation and publishes
only the newly validated package set to
`<out>/<target>/debian/dist/`. Build workspaces are disposable and are not
acceptance evidence.

The binary workflow infers the target from the active Ubuntu Debian
architecture and owns command execution, workspace state, expected artifact
collection, project evidence, and publication. It trusts successful Debian
tooling for the internal metadata and checksums in generated `.deb`,
`.buildinfo`, and `.changes` files. Independent package metadata,
architecture, dependency, and ABI verification belongs to the `PKG-*`
acceptance cases.

### 8.3 Native amd64 Build

The amd64 binary package is built from an extraction of the canonical `.dsc`.
The initial workspace population and each clean build use:

```bash
dpkg-source -x perfetto_57.2-1.dsc
dpkg-buildpackage -us -uc -b
```

The build must pass the source package's declared `Build-Depends` contract.
The result is:

- `perfetto_57.2-1_amd64.deb`
- `perfetto-dev_57.2-1_amd64.deb`
- corresponding `.buildinfo` and `.changes` files

### 8.4 Architecture-Matched arm64 Build

The arm64 package is built from the same canonical source-package set inside
an Ubuntu 22.04 arm64 environment:

```bash
dpkg-source -x perfetto_57.2-1.dsc
dpkg-checkbuilddeps
dpkg-buildpackage -us -uc -b
```

The environment may run on native ARM64 hardware or in a QEMU-backed arm64
container on amd64. The project does not provision or select the container
runtime, image, or emulation mechanism. In every supported case, the active
Debian architecture, userspace compiler, and package outputs are arm64.

The build uses unqualified arm64 `Build-Depends`; it does not enable arm64 as
a foreign architecture, invoke an `aarch64-linux-gnu` cross compiler, pass
`-a arm64`, or bypass dependency checks with `-d`. Perfetto's shared GN
`extra_*` arguments therefore apply Debian hardening flags to an
architecture-matched host and target toolchain.

The result must contain only architecture-correct arm64 binaries and
`libperfetto_sdk.a` files.

### 8.5 Release Bundles

Each successful source or binary build command also publishes a release bundle
under `<out>/release/`:

- `<source>-<version>-source.tar.gz`;
- `<source>-<version>-linux-amd64.tar.gz`;
- `<source>-<version>-linux-arm64.tar.gz`.

The Debian filename version excludes any epoch. Each bundle has a matching
`sha256sum`-compatible `.sha256` sidecar. The source bundle contains the exact
five published source files. Each architecture bundle contains that target's
exact six published binary files. A bundle contains one top-level directory and
does not contain build workspaces, acceptance evidence, traces, logs, or other
working output.

Bundles are deterministic: entries are sorted, ownership and modes are
normalized, entry timestamps come from the pin release date, and the gzip
header is timestamp-free. Bundle publication is staged and atomic. The source
command's `--no-clobber` applies to both the source set and the release bundle;
the binary command replaces its previous bundle atomically. A failed bundle
publication is an error and does not replace an existing bundle.

Release bundles are derived transport artifacts, not Debian package inputs.
They do not replace the canonical source set or architecture-specific `.deb`
files, and package acceptance continues to consume the exact raw artifacts.
There is no separate release command.

## 9. Installed Package Validation

Validation uses the exact `.deb` files built from the canonical source package
in the same run.

### 9.1 Static Package Checks

Before installation, verify:

- source/binary package filenames and checksums;
- runtime and development package file ownership and paths;
- ELF and static-library architecture;
- package architecture metadata;
- dynamic and static dependency closure;
- no foreign-architecture binaries;
- the packaged unit and sysusers bytes in Section 7;
- `lintian` errors or unexplained exceptions;

### 9.2 Install, Service, And Socket Smoke

Install the exact runtime and development packages on a clean Ubuntu 22.04
environment, then verify:

- both units are inactive and disabled immediately after installation;
- installed units are byte-for-byte equal to the units extracted from the
  exact runtime package and the design-owned expected units;
- both installed units pass `systemd-analyze verify`;
- installed runtime commands report the pinned Perfetto revision;
- explicit enablement makes both units active;
- a clean stop and start preserves the probes-before-broker and
  broker-before-probes order;
- `traced.service` uses `DynamicUser=yes` and `traced-probes.service` uses
  the root identity;
- the packaged hardening properties and both units' restart policy are
  active;
- `perfetto --query` reports `linux.ftrace` and zero active sessions;
- consumer and producer socket paths, modes, ownership, and access behavior
  match this design;
- an unprivileged producer can connect, while an unauthorized user cannot use
  the consumer control path;
- tracefs remains accessible to probes and is not exposed to ordinary users;
  and
- `perf_event_paranoid` remains `2` throughout the check.

### 9.3 System Trace Smoke

Run one reviewed, bounded capture using the installed `perfetto` command and
the packaged services. The config selects only a small ftrace set centered on
`sched/sched_switch`. A short deterministic workload supplies scheduler
activity.

Acceptance requires:

- a non-empty finalized trace;
- scheduler-derived rows proving the trace is usable;
- zero nonzero `data_loss` statistics;
- trace, config identity, package checksums, target metadata, and loss result
  recorded in bounded evidence.

Analysis uses the native `v57.2` Trace Processor dependency provisioned for
the execution environment as defined by the
[acceptance test contract](test-contract.md). It is supporting tooling, not
part of the delivered Debian package.

### 9.4 SDK Smoke

On each supported architecture:

1. Install the exact development package.
2. Compile the example worker using only installed pkg-config metadata and
   headers, including the release-build `NDEBUG` contract.
3. Run the worker while the installed runtime services capture TrackEvents.
4. Verify the expected slices and counters from the resulting trace.
5. Require zero nonzero `data_loss` statistics.

This validates the packaged SDK and system producer path without claiming
upstream API completeness.

### 9.5 Remove And Purge

After installation tests, with both services active:

- remove both binary packages;
- verify the maintainer scripts stop probes before the broker;
- verify binaries and units are gone;
- verify the `perfetto` group and operator-owned trace artifacts remain;
- verify artifact paths, modes, and contents are unchanged;
- purge package state;
- verify the group is removed and operator-owned trace artifacts remain
  unchanged.

## 10. Architecture Validation

### 10.1 amd64

The amd64 source build and installed-package tests execute on Ubuntu 22.04
amd64. The binary package contains x86-64 executables and the x86_64 multiarch
SDK path.

### 10.2 arm64

The arm64 package is built in an architecture-matched Ubuntu 22.04 arm64
environment and transferred to the supported arm64 Ubuntu 22.04 test target.
The package is installed and the same service, socket, system-trace, SDK, and
purge checks execute on that target.

Completed traces are analyzed on the arm64 target with its native `v57.2`
Trace Processor. Artifacts and logs are also returned to the amd64 workstation
for evidence reconciliation.

Ubuntu 24.04 amd64 and arm64 are deferred.

## 11. Evidence

Acceptance evidence records:

- source-package checksums;
- binary-package checksums;
- source-extraction and build logs;
- build environment identity, including architecture and emulation mechanism
  when applicable;
- build tool and dependency versions;
- package content and Lintian reports;
- packaged unit, sysusers, and maintainer-script contract results;
- Ubuntu release, architecture, and kernel for installed-package tests;
- installed systemd identities, restart properties, hardening properties, and
  service stop/start order;
- socket paths, modes, ownership, and access results;
- `perf_event_paranoid` before and after package and service checks;
- system and SDK traces;
- trace loss results;
- install and purge results.

Detailed output remains in bounded logs. Accepted evidence identifies exact
artifacts and does not preserve build caches as contract inputs.

## 12. Out Of Scope

- upstream Perfetto unit and integration suites;
- broad performance, overhead, PMU, trigger, or high-rate capture testing;
- Ubuntu 24.04 qualification;
- Launchpad PPA publication;
- upgrade and rollback qualification;
- package support outside Ubuntu 22.04 amd64 and arm64.
