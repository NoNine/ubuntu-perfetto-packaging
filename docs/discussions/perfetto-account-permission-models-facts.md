# Perfetto Account and Permission Models: Android, Chromium, ChromeOS, and Debian

**Research date:** 2026-08-14

**Status:** non-normative research reference; not product or deployment authority.

## Scope

This document records the OS account and permission model around the Perfetto
client and service on Android/AOSP, Chromium, ChromeOS, and Debian: which
accounts or groups run the service, who may act as a consumer or producer, and
how sockets and kernel interfaces are protected.

The [client integration fact
sheet](perfetto-client-integration-models-facts.md) records where the client
source lives, how it is built and linked, and how it connects to the service.
The [Android research
report](android-tracing-system-research-report.md) covers the broader Android
tracing architecture. Version note: Android facts follow AOSP main; ChromeOS
facts follow the ChromiumOS overlay at R132 (Perfetto 48.1 ebuild) and the
eclass-overlay account definitions added in 2024; Chromium facts follow its
in-tree tracing code and the upstream Perfetto security model; Debian facts
follow the shipped sid/testing package 56.0-1 and the current Salsa packaging
branch, which the Ubuntu Perfetto packaging design adopts as its identity
model.

## Shared trust model

A Perfetto system service exposes two endpoints: one for producers and one for
consumers. The producer endpoint is typically public and the consumer endpoint
is restricted to trusted consumers. Producers are never trusted: the service
validates their input, appends the producer's POSIX UID to packets for offline
attestation, and isolates each producer's shared memory from other producers
and from consumers. Consumers are trusted and must be allowed by each
platform's trust path.

## Android/AOSP

Android creates no dedicated Perfetto accounts. `init` launches the daemons as
`nobody:nobody` and relies on SELinux for enforcement:

- `traced` runs as `user nobody, group nobody`. `init` creates
  `/dev/socket/traced_consumer` and `/dev/socket/traced_producer` as stream
  sockets with mode `0666` and owner `root:root` (perfetto.rc). The upstream
  security model documents that `traced` "runs as nobody:nobody and is allowed
  to do very little", that the service does not open files or sockets itself
  (init passes the IPC sockets), and that the consumer trust path is
  "locking down the consumer socket to shell through SELinux".
- `traced_probes` also runs as `nobody`, with supplementary groups `readproc`,
  `log`, and `readtracefs`, the `DAC_READ_SEARCH` capability, `/dev/kmsg`
  write, and `shared_kallsyms`. The `readtracefs` group is the Android group
  introduced so selected processes can access ftrace. `traced_relay` runs as
  `nobody:nobody` like `traced`.
- SELinux types and rules: `traced` is a `coredomain` with `mlstrustedsubject`
  and strict neverallows (no execmem, no block-device access, no ptrace, no
  general data-file access). `traced_probes` may access debugfs tracing,
  procfs, sysfs, kallsyms, logd (userdebug/eng only), and selected HAL
  services. The `perfetto` CLI is a dedicated domain reached by
  `domain_auto_trans(X, perfetto_exec, perfetto)`.
- Consumer socket: connection is allowlisted to the `perfetto` CLI domain,
  `shell`, `adbd`, `traceur_app`, and debug-build `platform_app`. The
  `tracing.proxy` binder service in system_server provides a
  permission-checked framework path.
- Producer socket: `perfetto_producer()` is granted to `appdomain` broadly,
  plus `shell`, `system_server`, `surfaceflinger`, `heapprofd`, `traced_perf`,
  `traced_probes`, `gpuservice`, and the CLI; any app can register as a
  producer. Producers are untrusted: the service appends the POSIX UID of the
  producer to each packet for offline attestation and never shares memory
  across producers or with consumers.
- Trace output: `/data/misc/perfetto-traces` is created `0773 root shell`;
  `perfetto`, `shell`, `traced`, `dumpstate`, `incidentd`, and the trace
  redactor have scoped access.

## Chromium

Chromium defines no OS accounts or socket permissions for tracing:

- The tracing service can run in-process (for example in unit tests), as a
  Chrome Mojo service (`//services/tracing`), or against a system service on
  Android. The trust path for the Mojo form is the service manifest, not Unix
  identity.
- On Android, Chromium is an ordinary app process: it connects to the platform
  producer socket under its app UID/SELinux domain and names its producer with
  the host package name and PID. It does not act as a consumer.
- On ChromeOS, Chromium runs as the logged-in user `chronos` and sends Chrome
  trace data to the system `traced` through the `traced-producer` group.

## ChromeOS

ChromeOS creates dedicated system identities in the `chromeos-base/perfetto`
ebuild (`enewuser`/`enewgroup` in `pkg_preinst`) and in the eclass-overlay
account definitions:

| Identity | UID/GID | Role |
|---|---|---|
| `traced` user | 20160 | Runs the `traced` broker |
| `traced-probes` user | 20161 | Runs the `traced_probes` kernel-data producer |
| `traced` group | 20160 | Service group for the broker |
| `traced-probes` group | 20161 | Service group for the probes |
| `traced-producer` group | 20162 | Producer-side socket access; members include `traced`, `traced-probes`, `chronos`, and `crosvm` |
| `traced-consumer` group | 20164 | Consumer-side socket access; members include `traced`, `chronos`, and `debugd` |
| `debugfs-access` group | 605 | tracefs access, shared with Android |

The daemons run as upstart jobs under minijail:

- `traced`: `-u traced -g traced`, zero capabilities (`-c 0`), a seccomp
  policy, IPC/network/cgroup/UTS namespaces, no new privileges, and a
  bind-mounted `/run/perfetto` containing the sockets. tmpfiles creates
  `/run/perfetto` as `0755 traced:traced`. `traced` starts with
  `--set-socket-permissions traced-producer:0666:traced-consumer:0660` and
  `--enable-relay-endpoint`: the producer socket is group `traced-producer`
  (mode 0666 on the host, 0660 inside the Borealis VM) and the consumer socket
  is group `traced-consumer` (0660). Because the host producer socket is 0666,
  the `traced-producer` group is a membership model rather than an enforced
  admission boundary there.
- `traced_probes`: `-u traced-probes -g traced-probes`, zero capabilities,
  seccomp, and namespaces. It reaches tracefs through the `debugfs-access`
  group: tmpfiles assigns the group to the `trace_pipe_raw`, `trace`,
  `buffer_size_kb`, `trace_clock`, `tracing_on`, and event `enable` files, and
  the init pre-start hook chgrps all tracefs directories to it.

Consumers and producers are then defined by group membership plus socket mode:
`chronos` may run the `perfetto` CLI in crosh or collect traces through the
Perfetto UI, and `debugd` collects traces for feedback reports; `chronos`
(Chrome), `traced_probes`, and `crosvm` (VM guest producers via the vsock
relay) connect on the producer side.

## Debian

Debian maintains Perfetto as source package `perfetto`; sid/testing ships
`56.0-1` (initial release `53.0-1`, 2025-10), built for amd64, arm64, armhf,
and i386. Packaging is maintained at `salsa.debian.org/debian/perfetto`.
Version note: facts below distinguish the shipped `56.0-1` (uploaded
2026-06-04) from the current Salsa branch, which moved group creation to
`systemd-sysusers` after that upload (commit f9b37a22, 2026-07-13). The Ubuntu
Perfetto packaging design in this repository intentionally selects the newer
sysusers mechanism, ahead of the shipped Debian package.

- No static user accounts are created. The only persistent identity is the
  `perfetto` group:
  - shipped `56.0-1`: `preinst` runs `addgroup --system perfetto` if the group
    is absent and `postrm` runs `delgroup --system perfetto` on purge; the
    package depends on `adduser`;
  - current Salsa branch: `debian/perfetto.sysusers` declares `g perfetto`,
    applied through `dh_installsysusers` (`dh-sequence-installsysusers`), and
    the `adduser` dependency is dropped.
- `traced.service`: `DynamicUser=yes` (transient, unprivileged),
  `SupplementaryGroups=perfetto`, `RuntimeDirectory=/run/perfetto` (0755),
  `Type=forking`. Socket paths are forced with
  `PERFETTO_PRODUCER_SOCK_NAME=/run/perfetto/traced-producer.sock` and
  `PERFETTO_CONSUMER_SOCK_NAME=/run/perfetto/traced-consumer.sock`.
  `ExecStart` runs `traced --background --set-socket-permissions
  perfetto:0666:perfetto:0660`. Hardening: `PrivateTmp=no`, `PrivateDevices`,
  `PrivateNetwork`, `ProtectSystem`, `ProtectHome`, `NoNewPrivileges`,
  `RestrictAddressFamilies=AF_UNIX`, `SystemCallArchitectures=native`. The
  unit is installed with `--no-enable --no-start`; admins enable and start it
  explicitly.
- `traced-probes.service`: `User=root`, `Group=root`, `Requires`/`After`
  `traced.service`, with minimal hardening (`PrivateTmp=yes`,
  `ProtectHome=yes`). Root is required for tracefs access; the package ships no
  capability-bounded profile, AppArmor profile, or seccomp policy.
- Sockets under `/run/perfetto`: producer socket `0666` group `perfetto`
  (world-writable so any process can emit trace events); consumer socket
  `0660` group `perfetto`. `README.Debian` instructs users to add themselves to
  the `perfetto` group to trace without root.

## Factual comparison

| Property | Android/AOSP | Chromium | ChromeOS | Debian |
|---|---|---|---|---|
| Account model | No dedicated accounts; daemons run as `nobody:nobody`, enforced by SELinux | In-process or Chrome Mojo service; no OS accounts | Dedicated users `traced` (20160) and `traced-probes` (20161); group-gated sockets | No static user accounts; one persistent `perfetto` group; `traced` as DynamicUser, `traced_probes` as root |
| Group creation | n/a (SELinux) | n/a | eclass-overlay account definitions (2024) | `adduser` maintainer scripts in 56.0-1; `systemd-sysusers` in Salsa after 56.0-1 |
| Probes privilege | `readproc`, `log`, `readtracefs` groups plus `DAC_READ_SEARCH` | n/a | `debugfs-access` group on tracefs files; zero capabilities | root; no capability profile shipped |
| Producer authorization | World-writable socket; SELinux permits any app domain | Mojo service manifest | `traced-producer` group (0666 on host, 0660 in the Borealis VM) | 0666 socket, group `perfetto` (not an admission boundary) |
| Consumer authorization | 0666 socket plus SELinux allowlist (`perfetto`, `shell`, `adbd`, Traceur, debug platform apps) | Mojo service manifest | 0660 socket, `traced-consumer` group (`chronos`, `debugd`) | 0660 socket, group `perfetto` |
| Kernel access | SELinux policy on `traced_probes` | n/a | tracefs group ownership plus minijail and seccomp | root `traced_probes` with systemd hardening only |

## Related documents

- [Perfetto client integration models fact sheet](perfetto-client-integration-models-facts.md)
- [Android tracing system research report](android-tracing-system-research-report.md)
- [.deb package workflow discussion](deb-package-workflow-discussion.md)

## References

### Perfetto

- [Security model](https://perfetto.dev/docs/design-docs/security-model)
- [Tracing SDK](https://perfetto.dev/docs/instrumentation/tracing-sdk)
- [Service model](https://perfetto.dev/docs/concepts/service-model)

### Android/AOSP

- [AOSP perfetto.rc](https://android.googlesource.com/platform/external/perfetto/+/refs/heads/main/perfetto.rc)
- [AOSP traced.te](https://android.googlesource.com/platform/system/sepolicy/+/refs/heads/main/private/traced.te)
- [AOSP traced_probes.te](https://android.googlesource.com/platform/system/sepolicy/+/refs/heads/main/private/traced_probes.te)
- [AOSP perfetto.te](https://android.googlesource.com/platform/system/sepolicy/+/refs/heads/main/private/perfetto.te)
- [AOSP app.te](https://android.googlesource.com/platform/system/sepolicy/+/refs/heads/main/private/app.te)

### Chromium

- [Chromium base/tracing README](https://chromium.googlesource.com/chromium/src/+/main/base/tracing/README.md)
- [Chromium Perfetto platform adapter](https://chromium.googlesource.com/chromium/src/+/main/base/tracing/perfetto_platform.cc)

### ChromeOS

- [ChromeOS acct-user traced](https://cos.googlesource.com/third_party/overlays/eclass-overlay/+/refs/heads/main/acct-user/traced/traced-1-r1.ebuild)
- [ChromeOS acct-user traced-probes](https://cos.googlesource.com/third_party/overlays/eclass-overlay/+/refs/heads/main/acct-user/traced-probes/traced-probes-1-r1.ebuild)
- [ChromeOS traced-consumer group](https://cos.googlesource.com/third_party/overlays/eclass-overlay/+/refs/heads/main/profiles/base/accounts/group/traced-consumer)
- [ChromeOS traced-producer group](https://cos.googlesource.com/third_party/overlays/eclass-overlay/+/refs/heads/main/profiles/base/accounts/group/traced-producer)
- [ChromeOS perfetto ebuild](https://chromium.googlesource.com/chromiumos/overlays/chromiumos-overlay/+/HEAD/chromeos-base/perfetto/perfetto-57.0-r2.ebuild)
- [ChromeOS traced init config](https://chromium.googlesource.com/chromiumos/overlays/chromiumos-overlay/+/HEAD/chromeos-base/perfetto/files/init/traced.conf)
- [ChromeOS traced_probes init config](https://chromium.googlesource.com/chromiumos/overlays/chromiumos-overlay/+/HEAD/chromeos-base/perfetto/files/init/traced_probes.conf)
- [ChromeOS traced tmpfiles](https://chromium.googlesource.com/chromiumos/overlays/chromiumos-overlay/+/HEAD/chromeos-base/perfetto/files/tmpfiles.d/traced.conf)
- [ChromeOS traced_probes tmpfiles](https://chromium.googlesource.com/chromiumos/overlays/chromiumos-overlay/+/HEAD/chromeos-base/perfetto/files/tmpfiles.d/traced_probes.conf)
- [Borealis traced config](https://chromium.googlesource.com/chromiumos/platform/borealis/+/HEAD/build/etc/maitred/68-traced.textproto)

### Debian

- [Debian packages, perfetto (56.0-1)](https://packages.debian.org/sid/amd64/perfetto)
- [Debian pool, perfetto .deb files](https://deb.debian.org/debian/pool/main/p/perfetto/)
- [Salsa debian/perfetto packaging](https://salsa.debian.org/debian/perfetto)
- [Salsa perfetto.sysusers](https://salsa.debian.org/debian/perfetto/-/blob/debian/debian/perfetto.sysusers)
- [Salsa commit f9b37a22 "Install and use sysusers.d config files"](https://salsa.debian.org/debian/perfetto/-/commit/f9b37a2249cb53dee982c093469a620ac32c494b)
