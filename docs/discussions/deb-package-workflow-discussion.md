# .deb Package Workflow Discussion: Debian, Ubuntu, and This Project

**Discussion note (open, non-normative)**<br>
**Last updated:** 2026-12-08<br>
**Scope:** compares the Debian, Ubuntu, and project-local `.deb` integration and deployment workflows for Perfetto.

This note is research and discussion material. It does not override the
[PRD](../prd.md) or the
[Ubuntu Perfetto packaging design](../ubuntu-perfetto-packaging-design.md);
durable requirements, packaging, and validation decisions belong to those
documents.

The project-specific workflow details recorded below describe the earlier
runtime-tracing project. They are retained as historical rationale and do not
define the current scope after the source-package reset.

## 1. Why this discussion exists

Debian and Ubuntu both integrate and deploy software through `.deb` packages. They share the same package format, source-package model, and core tooling, but their maintenance, build, upload, and distribution workflows differ. This project has since created a third workflow: a pinned, internally built `.deb` release path.

The practical question is not whether `.deb` is the right format. It is which integration and deployment workflow this project should own, how much of it should reuse the Debian/Ubuntu paths, and what happens to the divergence between them.

## 2. The shared substrate

All three workflows use the same Debian package model:

- A binary `.deb` contains the files to install plus control metadata and maintainer scripts.[D1]
- A source package is the unit of archive maintenance: `.dsc`, upstream `.orig` tarball, and Debian packaging changes such as `debian/control`, `debian/rules`, and maintainer scripts.[D2]
- `dpkg-buildpackage` drives the build from `debian/rules`, checks build dependencies, generates `.buildinfo`/`.changes`, and signs or skips signing based on options such as `-us`/`-uc`.[D2]
- Packages are consumed through `apt`/`dpkg` regardless of whether they come from an archive, a PPA, or a local file.

The differences are in *who* maintains the packaging, *where* source and binary packages are built, *how* packages are uploaded and signed, and *where* end users install them from.

## 3. Debian workflow

Debian maintains Perfetto as source package `perfetto` in the Debian archive. The current sid/testing version is `59.1-2`; the package lives under `pool/main/p/perfetto`, is maintained in Salsa at `debian/perfetto`, and is tracked by the Debian Package Tracker.[D4][D5][D6][D9]

The current source creates the single persistent identity, the `perfetto` group,
through a `systemd-sysusers` entry (`g perfetto`). The historical `56.0-1`
package instead used `addgroup --system perfetto` in `preinst` and depended on
`adduser`; the `59.1-1` changelog records the switch to sysusers for the current
package line.[D7][D8][D9]

The Debian workflow, generalized:

1. Packaging source is maintained in a VCS (`debian/` files) with a source package produced from an upstream tarball plus Debian changes.
2. A maintainer builds locally with `dpkg-buildpackage` (or a clean environment such as `sbuild`/`pbuilder`) and checks the result, commonly with `lintian`.
3. The `.changes` file is uploaded to Debian's upload queue with `dput`, which verifies required files, signatures, and content hashes before transfer.[D3]
4. Debian archive tooling accepts and signs the source package; build daemons build architecture-specific binaries; the package migrates through unstable/testing toward a stable release.
5. Users install from the Debian archive through `apt`.

Debian's workflow is therefore a public, maintainer-driven distribution pipeline. The binary file layout of `perfetto` in Debian is also the model this project adopted: `/usr/bin/perfetto`, `/usr/sbin/traced`, `/usr/sbin/traced_probes`, `libperfetto.so` under `/usr/lib/perfetto`, systemd units, manpages, and docs.[D6][D7]

## 4. Ubuntu workflow

Ubuntu uses Debian's packaging system and, for many packages including
`perfetto`, tracks the Debian source package. The Ubuntu package is in
`universe`: `53.0-3` in resolute (26.04 LTS) and `56.0-1` in stonking.
Resolute publishes amd64, amd64v3, arm64, and armhf binary variants.[U1][U2][U7]
The Ubuntu source page lists the same Debian maintainers and points at the
Debian Salsa repository.[U2] The Ubuntu changelog for `53.0-3` is the Debian
changelog with target `unstable`, confirming that this package tracks the
Debian source rather than being a separate implementation.[U3]

Launchpad's Resolute build records show architecture-matched builders: the
amd64 and amd64v3 builds ran on amd64 builders, while the arm64 build ran on an
arm64 builder. Ubuntu's Resolute `debian/rules` retains Debian's shared
`extra_cflags`, `extra_cxxflags`, and `extra_ldflags` GN arguments and derives
`host_cpu` from `DEB_BUILD_GNU_CPU`, consistent with architecture-matched
archive builds. The amd64v3 variant is an optimized x86-64 build, not an
AArch64 cross-build.[U7][U8][U9]

Ubuntu's general workflow:

1. Packaging source comes from Debian (or is maintained directly in Ubuntu for Ubuntu-specific packages) and lives in the Ubuntu source archive; Launchpad hosts the package source and bug workflow.
2. Contributors build locally. Ubuntu's contributor documentation recommends `dpkg-buildpackage` for source-only builds and `sbuild` for binary builds in a clean chroot.[U4]
3. For the primary archive and PPAs, uploads are source-only. A typical PPA flow is `debuild -S -sa` followed by `dput ppa:<launchpad-name>/<ppa-name> ../package.changes`.[U5][U6]
4. Launchpad builds binary packages for the requested architectures and publishes them in the archive or PPA.
5. Users add a PPA with `add-apt-repository ppa:<name>/<ppa-name>`, run `apt update`, and install through `apt`.[U5]

Ubuntu's workflow is therefore Debian-compatible at the packaging layer but has its own archive, Launchpad build infrastructure, PPA distribution, and release cadence.

## 5. This project's workflow

The current project scope is a self-contained Debian source package for
architecture-matched amd64 and arm64 builds. `Build-Depends` provide gn, ninja,
protobuf, zlib, and the supporting Debian tooling from the Ubuntu archive. An
arm64 build may run on native ARM64 hardware or in a QEMU-backed arm64
container on amd64. PPA publication is outside current scope. The current
contract is owned by the [PRD](../prd.md) and
[packaging design](../ubuntu-perfetto-packaging-design.md).[O1]

The project workflow, as planned and partially implemented:

1. Pin Perfetto `v57.2` at commit `da1d152cff27890903d158fe96751de3aab883cc` and keep daemon, CLI, SDK headers, and protobuf schemas on that same pin.[O2]
2. Acquire the pinned source through one of three provisioning paths: a spot-checked GitHub tarball (default), an upstream git checkout, or the package-style archive-only path. All record exact provenance.[O3]
3. Run `build/package.py build` in the target architecture's build environment;
   the command infers the architecture, then stages architecture-specific
   artifacts with checksums and a version report.
4. Assemble the Debian source package `perfetto_57.2-1` from the pinned `.orig` tarball plus `build/package/debian/`, and build binaries with `dpkg-buildpackage -us -uc -b`.[O4]
5. Validate with package-content inspection, `dpkg-shlibdeps`, `lintian`, and `systemd-analyze verify`.[O4]
6. Install locally with `apt install ./perfetto_*.deb`, then deploy and
   health-check services in later steps.[O1][O4]
7. PPA publication was considered by the earlier project but is not part of
   the current source-package delivery scope.

The project packages are `perfetto` (runtime) and `perfetto-dev` (SDK headers, `libperfetto_sdk.a`, generated protobuf schemas, CMake/pkg-config metadata). `perfetto-dev` is the project-specific addition; current Debian/Ubuntu package searches do not show a distro `perfetto-dev` package.[O1][O5]

## 6. Comparison

| Dimension | Debian | Ubuntu | This project |
| --- | --- | --- | --- |
| Source of packaging | Salsa `debian/perfetto` | Ubuntu archive source, tracked from Debian; Launchpad for bugs and PPAs | `build/package/debian/` in this repo |
| Current Perfetto version | `59.1-2` (sid/testing) | `53.0-3` resolute; `56.0-1` stonking | `57.2-1` |
| Local build entry | `dpkg-buildpackage`/`sbuild` | `dpkg-buildpackage`/`sbuild` | Debian source package then `dpkg-buildpackage` |
| Binary build | Architecture-matched Debian build daemons from source upload | Architecture-matched Launchpad builds from source-only upload | Architecture-matched amd64 and arm64 builds from one source-package set |
| Upload/distribution | `dput` to Debian archive | `dput` to Launchpad archive/PPA; `add-apt-repository ppa:` | Locally delivered source and binary packages; no PPA in current scope |
| Package set | Runtime `perfetto` | Runtime `perfetto` | Runtime `perfetto` plus project-specific `perfetto-dev` |
| Group/account creation | `systemd-sysusers` in 59.1-2; `adduser` maintainer scripts in 56.0-1 | Tracks Debian | `systemd-sysusers` (`g perfetto`) |
| Architectures | Debian-supported architectures | amd64, amd64v3, arm64, and armhf in resolute | amd64 and arm64 architecture-matched builds; both installed-package tested |
| GN host/target flags | `FINAL_*` passed to shared `extra_*`; archive builds are architecture-matched | Same Debian rules; Launchpad builds are architecture-matched | Shared `extra_*` arguments apply consistently because each build environment matches the package architecture |
| Ubuntu 22.04 compatibility | Not a Debian target | Current Ubuntu package depends on `libc6 (>= 2.38)` | Explicit Ubuntu 22.04 package and validation target |
| Update ownership | Debian maintainers | Debian sync plus Ubuntu maintenance | This project's release/implementation team |
| Signing | Required archive signatures | Required Launchpad signatures | Local validation artifacts are unsigned; public signing is out of scope |

## 7. Build topology and GN flag boundary

Debian `59.1-2` and Ubuntu Resolute `53.0-3` retain Debian's mapping from the
final Debian build flags to Perfetto's shared GN `extra_cflags`,
`extra_cxxflags`, and `extra_ldflags` arguments. Perfetto defines those
arguments as applying to both its target toolchain and its host toolchain. The
archive packages do not fail on that shared routing because their build
systems compile each architecture with a matching build and package
architecture. On an arm64 builder, both the build utilities and package
objects use the arm64 compiler; on an amd64 builder, arm64-only hardening
options are not selected.[D10][D11][D12][U7][U8][U9]

The earlier project path differed: it cross-built the arm64 package on an
amd64 builder. Target-only Debian compiler flags could therefore reach the
native `g++` used for GN host utilities. A bounded Ubuntu 24.04 Noble spike
reproduced that failure with `-mbranch-protection=standard`. Routing the final
Debian flags through Perfetto's target-only GN arguments kept the arm64
hardening on `aarch64-linux-gnu-g++` while leaving the native host-tool
commands free of arm64-only options.

The project selected Debian and Ubuntu's architecture-matched model instead.
Arm64 package production runs in an arm64 userspace whose compiler and
dependencies match the package architecture. The environment may execute on
native ARM64 hardware or in a QEMU-backed arm64 container on amd64; the
package build itself remains an ordinary native `dpkg-buildpackage -b`.
Installed-package verification still runs on the native AD1000 target. This
removes the mixed host/target toolchain condition without requiring
target-only GN routing or weakening arm64 hardening.

## 8. Distribution decision

The current distribution decision is a locally delivered Debian source-package
set plus the amd64 and arm64 `.deb` artifacts built from it. Launchpad PPA
publication remains out of scope. This discussion retains the alternatives,
rationale, and open questions that informed the decision.

## 9. Why the project created another workflow

The project did not start from zero: it deliberately adopted the Debian
`perfetto` 56.0-1 identity, socket, and systemd-unit model, and it uses the
same `perfetto` source and binary package names.[O1] Group creation was a
historical divergence: the project declared the `perfetto` group with
`systemd-sysusers` before Debian adopted that model. Debian `59.1-2` now uses
the same sysusers model, so this is no longer a behavioral divergence.[D8][D9]
What is new is the surrounding workflow and distribution boundary.

Observed reasons for a separate path:

- **Version control:** the project selected Perfetto `v57.2`; Debian has since
  advanced to `59.1-2`, while Ubuntu resolute remains on `53.0-3`. Distribution
  cadence and revision selection do not guarantee this project's required pin
  and package set.[D4][U1]
- **Target compatibility:** the current project targets Ubuntu 22.04; Ubuntu
  24.04 is deferred. The current Ubuntu `perfetto` package requires
  `libc6 >= 2.38`, which is not available on jammy; the packaging design
  therefore builds and validates against Ubuntu 22.04 and records minimum
  dependencies through `dpkg-shlibdeps`.[O1][U1]
- **SDK package:** `perfetto-dev` is needed for application instrumentation and is not present in current Debian/Ubuntu package searches.
- **Internal deployment:** the canonical Debian source package and its local
  binary builds are the deliverable.[O1]
- **Architecture control:** amd64 and arm64 packages must come from one pinned revision, with target-specific evidence, without waiting on distro release cadence.[O2][O4]

These are legitimate reasons, but they make this project responsible for maintenance that Debian and Ubuntu already perform publicly: tracking upstream releases, fixing packaging bugs, running lintian, maintaining manpages, and responding to security issues.

## 10. Risks and open questions

Open questions for the discussion:

1. **Permanent fork or upstream contribution?** Should this project keep a private `debian/` packaging tree, or should the new packaging work (for example `57.2`, `perfetto-dev`, 22.04 compatibility fixes) be contributed to Debian and consumed by Ubuntu?
2. **Package-name collision.** The project uses the archive name `perfetto`.
   If this package is ever published through a custom repository, how do we
   prevent `apt` from confusing it with the Debian/Ubuntu package? Versioning
   does not provide durable precedence: Debian's current `59.1-2` sorts above
   this project's `57.2-1`, so origin and pinning need an explicit policy.
3. **Distribution boundary.** The current project delivers local source and
   binary packages only. PPA owner, signing identity, publication, and
   Launchpad-built binary qualification are not current project questions.
4. **Sync strategy.** Should `build/package/debian/` track Debian's packaging files (maintainer scripts, units, sysusers, lintian fixes) on a defined cadence, or intentionally diverge and document every difference?
5. **SDK upstreaming.** Is `perfetto-dev` a permanent internal package, or should the contents be proposed to Debian/Ubuntu so application teams can install the SDK from the distro?
6. **Maintenance ownership.** Who owns the package after the amd64/arm64 milestone: release engineering, a platform team, or an upstream liaison? The answer determines whether this third workflow remains sustainable.
7. **Closing criterion.** Has the project selected a durable source-package
   build and local distribution boundary, and are the remaining questions
   explicitly assigned to future work?

## 11. Suggested discussion sequence

1. Keep local Debian source and binary package delivery as the current
   boundary; treat PPA publication as separate future work.
2. Decide whether Debian/Ubuntu upstreaming is in scope and, if so, which pieces (`perfetto-dev`, `57.2` packaging, jammy compatibility) are candidates.
3. Decide how `build/package/debian/` stays aligned with Debian's `perfetto` packaging.
4. Decide naming/versioning and apt conflict policy.
5. Promote only agreed durable requirements and packaging contracts into the
   PRD and packaging design.

## References

- **[D1]** Debian Policy Manual, [Binary packages](https://www.debian.org/doc/debian-policy/ch-binary.html), accessed 2026-08-10.
- **[D2]** `dpkg-buildpackage(1)`, Debian manpages, accessed 2026-08-10.
- **[D3]** `dput(1)`, Debian manpages, accessed 2026-08-10.
- **[D4]** Debian Package Tracker, [perfetto](https://tracker.debian.org/pkg/perfetto), accessed 2026-12-08.
- **[D5]** Debian packages, [perfetto source package](https://packages.debian.org/source/sid/perfetto), accessed 2026-12-08.
- **[D6]** Debian packages, [perfetto (59.1-2)](https://packages.debian.org/sid/amd64/perfetto), accessed 2026-12-08.
- **[D7]** Debian packaging sources, [Salsa `debian/perfetto`](https://salsa.debian.org/debian/perfetto), accessed 2026-12-08.
- **[D8]** Salsa `debian/perfetto`, commit f9b37a2249cb53dee982c093469a620ac32c494b "Install and use sysusers.d config files", 2026-07-13, and [perfetto.sysusers](https://salsa.debian.org/debian/perfetto/-/blob/debian/debian/perfetto.sysusers), accessed 2026-12-08.
- **[D9]** Debian package pool, [perfetto 59.1-2 source and binary files](https://deb.debian.org/debian/pool/main/p/perfetto/), accessed 2026-12-08.
- **[D10]** Debian packaging, [current `debian/rules`](https://salsa.debian.org/debian/perfetto/-/blob/debian/debian/rules), accessed 2026-12-08.
- **[D11]** Debian, [autobuilder network](https://buildd.debian.org/), accessed 2026-12-08.
- **[D12]** Debian packaging, [`debian/get-cpu`](https://salsa.debian.org/debian/perfetto/-/blob/debian/debian/get-cpu), accessed 2026-12-08.
- **[U1]** Ubuntu packages, [perfetto (resolute and stonking)](https://packages.ubuntu.com/search?keywords=perfetto&searchon=names&suite=all&section=all), accessed 2026-12-08.
- **[U2]** Ubuntu packages, [source package perfetto in resolute](https://packages.ubuntu.com/source/resolute/perfetto), accessed 2026-12-08.
- **[U3]** Ubuntu changelogs, [perfetto 53.0-3](https://changelogs.ubuntu.com/changelogs/pool/universe/p/perfetto/perfetto_53.0-3/changelog), accessed 2026-12-08.
- **[U4]** Ubuntu contributor documentation, [How to build packages locally](https://ubuntu.com/project/docs/contributors/building/build-packages-locally/), accessed 2026-12-08.
- **[U5]** Ubuntu contributor documentation, [How to upload packages to a PPA](https://ubuntu.com/project/docs/contributors/new-package/upload-packages-to-a-ppa/), accessed 2026-12-08.
- **[U6]** Launchpad documentation, [Building a source package](https://documentation.ubuntu.com/launchpad/en/latest/user/reference/packaging/ppas/building-a-source-package/), accessed 2026-12-08.
- **[U7]** Launchpad, [Resolute `perfetto` builds](https://launchpad.net/ubuntu/resolute/+source/perfetto/+builds), accessed 2026-12-08.
- **[U8]** Ubuntu packaging, [Resolute `debian/rules`](https://git.launchpad.net/ubuntu/+source/perfetto/plain/debian/rules?h=ubuntu/resolute), accessed 2026-12-08.
- **[U9]** Ubuntu packaging, [Resolute `debian/get-cpu`](https://git.launchpad.net/ubuntu/+source/perfetto/plain/debian/get-cpu?h=ubuntu/resolute), accessed 2026-12-08.
- **[O1]** [Ubuntu Perfetto packaging design](../ubuntu-perfetto-packaging-design.md), repository document.
- **[O2]** [Pinned baseline](../ubuntu-perfetto-packaging-design.md#3-pinned-baseline), repository document.
- **[O3]** [Source package](../ubuntu-perfetto-packaging-design.md#4-source-package), repository document.
- **[O4]** [Build and release flow](../ubuntu-perfetto-packaging-design.md#8-build-and-release-flow), repository document.
- **[O5]** [Binary packages](../ubuntu-perfetto-packaging-design.md#6-binary-packages), repository document.
