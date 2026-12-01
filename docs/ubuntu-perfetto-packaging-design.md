# Ubuntu Perfetto Debian Packaging Design

Status: proposed reference design

## 1. Purpose

This document defines the Debian source and binary package structure for a
pinned Perfetto release on Ubuntu 22.04. It owns the revision pin, package
layout, build mechanics, Debian-specific service integration, and the
installed-package smoke design.

The [PRD](prd.md) owns required outcomes and scope. The research under
[`discussions/`](discussions/) is non-normative.

## 2. Pinned Baseline

- Perfetto tag: `v57.2`
- Perfetto commit:
  `da1d152cff27890903d158fe96751de3aab883cc`
- Perfetto release date: 2026-07-07
- Debian package version: `57.2-1`
- Upstream source:
  `https://github.com/google/perfetto`

The daemon, CLI, SDK headers, generated protobuf schemas, static client
library, and package metadata come from this one revision. No source patches
are part of the current design. A required source divergence is a design
change and must be documented here before implementation.

The protobuf trace format and SQL analysis files are portable across
architectures. Binaries and static libraries are architecture-specific.

## 3. Source Package

The canonical Debian source package set is:

- `perfetto_57.2-1.dsc`
- `perfetto_57.2.orig.tar.gz`
- `perfetto_57.2-1.debian.tar.xz`

The source format is Debian `3.0 (quilt)`. The Debian changes tarball contains
the project packaging tree:

```text
debian/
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

## 4. Build Dependencies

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

## 5. Binary Packages

### 5.1 `perfetto`

Architecture: `amd64` and `arm64`.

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

The runtime package depends on `systemd` and dynamically generated shared
library dependencies. It declares an rpath of `/usr/lib/perfetto` for the
private runtime library.

The package ships no capture configs, output directories, conffiles, or
tmpfiles.

### 5.2 `perfetto-dev`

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

## 6. Identity, Services, And Sockets

The persistent identity is the `perfetto` group, declared through
`systemd-sysusers`:

```text
g perfetto
```

No static service user is created.

`traced.service` runs the broker as a systemd `DynamicUser` and receives
supplementary group `perfetto`. It owns the consumer-facing control boundary.

`traced-probes.service` runs as root because the pinned Debian model exposes
tracefs, `/proc`, `/sys`, and privileged perf sources through the probes
service. It uses the established minimal hardening and must not weaken host
policy.

The service contract uses:

```text
/run/perfetto/traced-consumer.sock
  mode 0660, group perfetto

/run/perfetto/traced-producer.sock
  mode 0666
```

Installation registers the units but does not enable or start them. Operators
explicitly enable and start the services.

`traced-probes.service` starts after `traced.service`. A clean restart starts
the broker first, waits for the consumer socket, starts probes, and confirms
producer registration through `perfetto --query`.

## 7. Build And Release Flow

### 7.1 Canonical Source First

One source package set is generated first from the pinned upstream archive and
the repository Debian packaging tree. Its `.dsc`, `.orig.tar.gz`, and
`.debian.tar.xz` checksums are recorded.

Later architecture builds consume that exact source-package set. They must not
independently regenerate an unverified source tree.

### 7.2 Native amd64 Build

The amd64 binary package is built from a clean extraction of the canonical
`.dsc` using:

```bash
dpkg-source -x perfetto_57.2-1.dsc
dpkg-buildpackage -us -uc -b
```

The build must pass the source package's declared `Build-Depends` contract.
The result is:

- `perfetto_57.2-1_amd64.deb`
- `perfetto-dev_57.2-1_amd64.deb`
- corresponding `.buildinfo` and `.changes` files

### 7.3 Cross arm64 Build

The arm64 package is cross-built on Ubuntu 22.04 amd64 from the same canonical
source-package set:

```bash
dpkg-source -x perfetto_57.2-1.dsc
dpkg-buildpackage -us -uc -b -a arm64 -d
```

The `-d` option is required for the current cross-build environment because
host-only build tools cannot be installed as arm64 on the amd64 builder. It is
not an implicit dependency bypass. The build workflow must explicitly
preflight and record:

- amd64 `Build-Depends`;
- required `:arm64` development libraries;
- the `aarch64-linux-gnu` compiler tuple;
- the reason `dpkg-checkbuilddeps -a arm64` cannot be used unchanged.

The result must contain only architecture-correct arm64 binaries and
`libperfetto_sdk.a` files. Native arm64 source-package buildability is not
claimed by this design.

## 8. Installed Package Validation

Validation uses the exact `.deb` files built from the canonical source package
in the same run.

### 8.1 Static Package Checks

Before installation, verify:

- source/binary package filenames and checksums;
- runtime and development package file ownership and paths;
- ELF and static-library architecture;
- package architecture metadata;
- dynamic and static dependency closure;
- no foreign-architecture binaries;
- `lintian` errors or unexplained exceptions;
- `systemd-analyze verify` for both units;
- expected packaged tool versions.

### 8.2 Install, Service, And Socket Smoke

Install the exact runtime and development packages on a clean Ubuntu 22.04
environment, then verify:

- both units are inactive and disabled immediately after installation;
- explicit enablement makes both units active;
- `perfetto --query` reports `linux.ftrace` and zero active sessions;
- consumer and producer socket paths, modes, ownership, and access behavior
  match this design;
- an unprivileged producer can connect, while an unauthorized user cannot use
  the consumer control path;
- tracefs remains accessible to probes and is not exposed to ordinary users.

### 8.3 System Trace Smoke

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

The analysis tool is the `v57.2` amd64 Trace Processor dependency on the test
workstation. It is supporting analysis tooling, not part of the delivered
Debian package.

### 8.4 SDK Smoke

On each supported architecture:

1. Install the exact development package.
2. Compile the example worker using only installed pkg-config metadata and
   headers.
3. Run the worker while the installed runtime services capture TrackEvents.
4. Verify the expected slices and counters from the resulting trace.
5. Require zero nonzero `data_loss` statistics.

This validates the packaged SDK and system producer path without claiming
upstream API completeness.

### 8.5 Remove And Purge

After installation tests:

- remove both binary packages;
- verify binaries and units are gone;
- verify the `perfetto` group and operator-owned trace artifacts remain;
- purge package state;
- verify the group is removed and operator-owned trace artifacts remain
  unchanged.

## 9. Architecture Validation

### 9.1 amd64

The amd64 source build and installed-package tests execute on Ubuntu 22.04
amd64. The binary package contains x86-64 executables and the x86_64 multiarch
SDK path.

### 9.2 arm64

The arm64 package is cross-built on Ubuntu 22.04 amd64 and transferred to the
supported arm64 Ubuntu 22.04 test target. The package is installed and the
same service, socket, system-trace, SDK, and purge checks execute on that
target.

Artifacts and logs are returned to the amd64 workstation. The returned trace
may be analyzed by the `v57.2` amd64 Trace Processor.

Ubuntu 24.04 amd64 and arm64 are deferred.

## 10. Evidence

Acceptance evidence records:

- source-package checksums;
- binary-package checksums;
- source-extraction and build logs;
- build tool and dependency versions;
- package content and Lintian reports;
- Ubuntu release, architecture, and kernel for installed-package tests;
- service and socket results;
- system and SDK traces;
- trace loss results;
- install and purge results.

Detailed output remains in bounded logs. Accepted evidence identifies exact
artifacts and does not preserve build caches as contract inputs.

## 11. Out Of Scope

- upstream Perfetto unit and integration suites;
- broad performance, overhead, PMU, trigger, or high-rate capture testing;
- Ubuntu 24.04 qualification;
- native arm64 source-package builds;
- Launchpad PPA publication;
- upgrade and rollback qualification;
- package support outside Ubuntu 22.04 amd64 and arm64.
