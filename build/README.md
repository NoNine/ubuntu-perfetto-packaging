# Build Guide

This guide documents the source-package and binary-package build commands.
Durable build mechanics are owned by the
[Ubuntu Perfetto packaging design](../docs/ubuntu-perfetto-packaging-design.md).
Builder prerequisites are owned by the
[test contract](../docs/test-contract.md).

## Install Build Prerequisites

Run the following commands on the Ubuntu 22.04 amd64 builder. They install the
native packages needed for source generation, package builds, and build
validation:

```bash
sudo apt update
sudo apt install \
  build-essential ca-certificates curl debhelper dpkg-dev file \
  generate-ninja git libprotoc-dev lintian ninja-build pandoc \
  pkg-config protobuf-compiler python3 systemd unzip xz-utils zlib1g-dev
```

For an arm64 cross-build, also install the target architecture and compiler
toolchain:

```bash
sudo dpkg --add-architecture arm64
sudo apt update
sudo apt install \
  g++-aarch64-linux-gnu gcc-aarch64-linux-gnu \
  libprotobuf-dev:arm64 libprotoc-dev:arm64 zlib1g-dev:arm64
```

Check the local builder after installing these packages:

```bash
python3 tools/prereq_probe.py
```

Tracefs, `perf_event_paranoid=2`, and the externally supplied
`/usr/local/bin/trace_processor_shell` are validation-environment
prerequisites. The commands above do not install or configure them; see the
[test contract](../docs/test-contract.md).

## Source Package

Run from the repository root:

```bash
python3 build/package.py source
```

`--out` selects the output root and defaults to `out/`. Relative values resolve
from the current working directory. The command writes this owned set under
`<out>/debian-source/`:

```text
perfetto_<version>.dsc
perfetto_<upstream-version>.orig.tar.gz
perfetto_<version>.debian.tar.xz
source-report.json
CHECKSUMS.sha256
```

Source options:

- `--out PATH` selects the output root.
- `--refresh-source-archive` replaces the cached pinned archive.
- `--no-clobber` fails if an owned output already exists.

`--no-clobber` covers both the source-package set and the source release bundle.

The source command caches the upstream archive at
`<out>/downloads/source/<project>-<commit>.tar.gz`. To use an offline copy or a
trusted-mirror fallback, place the archive at that path; the command verifies
its size and SHA-256 before use.

## Binary Packages

Run from the repository root:

```bash
python3 build/package.py build --target linux-amd64
```

```bash
python3 build/package.py build --target linux-arm64
```

`--target` is required. `--out` selects the same output root used by the source
command and defaults to `out/`. The build reads the canonical source package
from `<out>/debian-source/`; there is no separate source-directory option.
`--clean` discards the target build workspace before building.

The expected binary artifacts are:

```text
perfetto_<version>_<architecture>.deb
perfetto-dev_<version>_<architecture>.deb
perfetto_<version>_<architecture>.buildinfo
perfetto_<version>_<architecture>.changes
```

## Release Bundles

Each successful source or binary command writes a deterministic `.tar.gz`
bundle and SHA-256 sidecar under `<out>/release/`:

```text
perfetto-<version>-source.tar.gz
perfetto-<version>-source.tar.gz.sha256
perfetto-<version>-linux-amd64.tar.gz
perfetto-<version>-linux-amd64.tar.gz.sha256
perfetto-<version>-linux-arm64.tar.gz
perfetto-<version>-linux-arm64.tar.gz.sha256
```

The source bundle contains the exact five published source files. Each
architecture bundle contains that target's exact six published binary files.
The bundles are transport conveniences; package validation continues to consume
the exact raw source and `.deb` files.

## Output Layout

```text
<out>/debian-source/               canonical source package
<out>/downloads/source/            pinned upstream archive cache
<out>/linux-amd64/debian/build/    amd64 build workspace
<out>/linux-amd64/debian/dist/     amd64 binary artifacts
<out>/linux-arm64/debian/build/    arm64 build workspace
<out>/linux-arm64/debian/dist/     arm64 binary artifacts
<out>/release/                     release bundles and checksum sidecars
```

`<out>` defaults to `out/` and contains disposable build output. The target
build workspaces can be discarded with `--clean`.

## Install And Enable Services

Install the exact packages built for the target architecture. For the current
Perfetto 57.2-1 pin on Ubuntu 22.04 amd64:

```bash
sudo apt install \
  ./out/linux-amd64/debian/dist/perfetto_57.2-1_amd64.deb \
  ./out/linux-amd64/debian/dist/perfetto-dev_57.2-1_amd64.deb
```

`perfetto-dev` is only needed when compiling SDK consumers; omit it for a
runtime-only deployment. For arm64, transfer the exact arm64 `.deb` files to
the arm64 target and use their target-local paths in the same command.

Installation leaves both units inactive and disabled. Enable the broker before
the probes, and wait for service and socket readiness between the two commands:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now traced.service

# Wait for traced.service and /run/perfetto/traced-consumer.sock.
sudo systemctl enable --now traced-probes.service

systemctl --no-pager --full status traced.service traced-probes.service
perfetto --query
```

## Basic System Capture

Run the capture as an account authorized to use the consumer socket. Package
installation creates the `perfetto` group but does not add existing accounts to
it. If needed, add the current account and start a new login session so the
group membership applies:

```bash
sudo usermod -aG perfetto "$USER"
```

With both services active, capture five seconds of scheduler switches:

```bash
mkdir -p out/tmp

perfetto --txt --config - \
  --out out/tmp/perfetto-system.pftrace <<'EOF'
buffers {
  size_kb: 4096
  fill_policy: RING_BUFFER
}

data_sources {
  config {
    name: "linux.ftrace"
    target_buffer: 0
    ftrace_config {
      ftrace_events: "sched/sched_switch"
    }
  }
}

duration_ms: 5000
flush_period_ms: 1000
EOF

ls -lh out/tmp/*.pftrace
```

The capture completes automatically after five seconds. Treat the resulting
trace as sensitive diagnostic data and keep it local.

To inspect the capture, open <https://ui.perfetto.dev/> and select **Open trace
file**, then choose:

```text
out/tmp/perfetto-system.pftrace
```

For UI navigation and trace-loading details, follow the
[official Perfetto UI guide](https://perfetto.dev/docs/visualization/perfetto-ui).
