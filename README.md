# Ubuntu Perfetto Packaging

**A reproducible Debian packaging path for a pinned Perfetto release on
Ubuntu 22.04 LTS.**

This repository delivers one canonical Debian source package and the
architecture-specific binary packages derived from it. The packaging adds the
system services, socket policy, SDK development files, and lifecycle behavior
needed to run Perfetto as an installed Ubuntu component.

The project validates package integration and a bounded set of tracing
workflows. It does not fork or qualify the upstream Perfetto implementation.

## Deliverables

| Artifact | Purpose |
| --- | --- |
| **Debian source package** | The primary deliverable: `.dsc`, upstream `.orig` tarball, and Debian packaging tarball |
| **`perfetto`** | Runtime package with the CLI, `traced`, `traced_probes`, systemd units, and private runtime library |
| **`perfetto-dev`** | Development package with Perfetto SDK headers, generated schemas, static client library, and CMake/pkg-config metadata |

The same source package produces both architecture-specific package sets.

## Supported Baseline

| Property | Current baseline |
| --- | --- |
| Operating system | Ubuntu 22.04 LTS |
| Perfetto and package version | Perfetto `v57.2`, Debian package `57.2-1` |
| Architectures | Architecture-matched `amd64` and `arm64` builds; arm64 may run on native hardware or in a QEMU-backed arm64 container |
| Services | `traced.service` and `traced-probes.service` |
| Consumer access | `/run/perfetto/traced-consumer.sock`, group `perfetto`, mode `0660` |

The machine-readable upstream pin in
[`build/perfetto-pin.json`](build/perfetto-pin.json) and the
[packaging design](docs/ubuntu-perfetto-packaging-design.md) are authoritative
for the exact revision and package contract.

## What The Project Validates

- The canonical source package checksums, extracts, and builds through its
  declared `Build-Depends`.
- Both architecture package sets contain the expected files and dependencies
  and pass Debian package and systemd unit checks.
- The exact packages install cleanly and expose the expected service,
  account, group, socket, and command behavior.
- A bounded system capture contains scheduler evidence with zero nonzero
  `data_loss` statistics.
- An application built only from the installed SDK emits the expected
  TrackEvent slice and counter without data loss.
- Package removal and purge preserve operator-owned trace artifacts.

## Start Here

| Goal | Document |
| --- | --- |
| Build, install, or try a system capture | [Build Guide](build/README.md) |
| Review requirements and supported outcomes | [Product Requirements](docs/prd.md) |
| Understand the package layout and runtime design | [Packaging Design](docs/ubuntu-perfetto-packaging-design.md) |
| Review acceptance cases, environments, and evidence rules | [Test Contract](docs/test-contract.md) |
| Follow implementation status and delivery checkpoints | [Implementation Plan](docs/planning/implementation-plan.md) |

`out/` contains disposable build output. `project-state/` contains mutable
resume and evidence state and is not part of the canonical source-package
deliverable.

## Scope

The supported deployment target is Ubuntu 22.04 LTS on `amd64` and `arm64`.
The project does not qualify upstream Perfetto through its unit, integration,
or release suites; it does not provide Launchpad PPA publication, signed public
distribution, Ubuntu 24.04 support, or upgrade and rollback qualification.

Treat trace artifacts as sensitive diagnostic data. `trace_processor_shell`
is external analysis tooling and is not included in the Debian packages.

Distribution licensing and upstream provenance are recorded in
[`debian/copyright`](build/package/debian/copyright).
