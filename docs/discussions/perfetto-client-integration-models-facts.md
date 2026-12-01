# Perfetto Client Integration: Android, Chromium, and ChromeOS

**Research date:** 2026-08-10

## Scope

This document records how Android/AOSP, Chromium, and ChromeOS integrate the Perfetto client library. It describes source location, build target, headers and schemas, link method, and connection to the Perfetto service.

Related document: [Perfetto account and permission models](perfetto-account-permission-models-facts.md).

## Shared runtime model

A Perfetto client can use either:

- the system backend, which connects to an external traced service; or
- the in-process backend, which hosts tracing inside the instrumented process.

With the system backend, an application is a producer. It registers data sources and writes trace packets through Perfetto IPC and shared memory. traced manages tracing sessions and central buffers. A separate consumer, such as the perfetto CLI, controls the session and reads the trace.

## Android/AOSP

### Source

AOSP contains Perfetto at:

    platform/external/perfetto

The source tree includes the client API, traced, traced_probes, the perfetto CLI, protobuf schemas, generated-code definitions, Trace Processor, Java SDK code, and JNI code.

### Native build target

The Android build exposes this static library target:

    libperfetto_client_experimental

The generated Android.bp defines it as a cc_library_static. Its inputs include:

- Perfetto public and internal headers required by the client;
- tracing core and IPC client sources;
- base and platform sources;
- protozero;
- generated protobuf C++ sources; and
- generated protozero sources.

The Perfetto BUILD.gn comment states that this target is exposed to the Android tree and is experimental/not API stable.

### Example dependency declaration

Android.bp.extras contains a sample named libperfetto_client_example. It links:

    static_libs:
      libperfetto_client_experimental
      perfetto_trace_protos

    shared_libs:
      libprotobuf-cpp-lite
      liblog

The sample also defines protobuf-related compiler flags for the Android platform build.

### Application APIs

Android applications and platform code can emit tracing data through:

- android.os.Trace;
- NDK ATrace functions;
- platform ATRACE macros;
- the native Perfetto TrackEvent API;
- custom Perfetto data sources; or
- the Perfetto Java SDK and its JNI implementation.

The Perfetto SDK documentation identifies android.os.Trace and ATrace as the existing Android-only instrumentation interfaces.

### Service connection

Android 9 and later include traced in the platform. A native Perfetto client using the system backend connects to the platform producer endpoint. The tracing session is controlled by a consumer such as the perfetto CLI or Traceur.

### Packaging form

AOSP builds the client and generated schemas inside the platform build. It does not integrate the client through a Debian-style development package or pkg-config file.

## Chromium

### Source

Chromium's DEPS file pins Perfetto at:

    src/third_party/perfetto

The dependency points to the upstream google/perfetto repository at a specific revision.

### Build target

When Perfetto is built with build_with_chromium enabled, its BUILD.gn defines:

    component("libperfetto")

The target depends on:

- src/tracing:client_api;
- src/tracing/core;
- selected tracing and tracing-core headers;
- selected generated protozero schemas;
- memory-tracker support; and
- optional tracing IPC components when IPC is enabled.

The target is part of Chromium's GN graph. Its static or component-library form follows the Chromium build configuration.

### Chromium adapter

Chromium implements a PerfettoPlatform class in base/tracing. It supplies:

- a Chromium-backed Perfetto task runner;
- process and thread identifiers;
- process naming; and
- Android host-package naming when Chromium runs on Android.

Chromium tracing code uses this adapter with the in-tree Perfetto target.

### Service connection

Chromium can use Perfetto's in-process backend. On a platform with a system traced service, Chromium can also use the system backend. The Perfetto source remains part of the Chromium build in both cases.

### Packaging form

Chromium does not discover Perfetto through a system pkg-config or CMake package. The source revision, generated schemas, compiler settings, and Chromium adapter are built together.

## ChromeOS

### Source and package recipe

ChromeOS builds Perfetto through:

    chromeos-base/perfetto

The ebuild uses the ChromeOS third_party/perfetto checkout and invokes Perfetto's GN and Ninja build.

### Built targets

The package recipe builds:

    traced
    traced_probes
    perfetto
    trace_processor_shell
    libtrace_processor.a
    libperfetto_client_experimental.a

Before compiling the SDK library, it generates the amalgamated perfetto.h and perfetto.cc files with tools/gen_amalgamated.

### Installed client files

The ebuild installs:

    /usr/include/perfetto/perfetto.h
    /usr/include/perfetto/perfetto.cc
    /usr/<libdir>/libperfetto_sdk.a
    /usr/<libdir>/pkgconfig/perfetto.pc
    /usr/include/perfetto/perfetto_build_flags.h
    /usr/include/perfetto/perfetto/
    /usr/include/perfetto/protos/perfetto/

The file libperfetto_client_experimental.a is installed under the name libperfetto_sdk.a.

For host builds, the package also installs the protozero_plugin code-generation executable and raw trace proto sources.

### pkg-config metadata

The installed perfetto.pc declares:

    Name: perfetto
    Libs: -L<libdir> -lperfetto_sdk -pthread
    Cflags: -I/usr/include/perfetto

The package recipe substitutes the Perfetto version and target library directory.

### Platform2 consumers

The ChromeOS perfetto_simple_producer and dbus_perfetto_producer builds declare:

    pkg_deps = [ "perfetto" ]

They also add the sysroot include directory:

    <sysroot>/usr/include/perfetto

These programs obtain the client archive, headers, and link flags from the ChromeOS sysroot package.

### Service connection

The same ChromeOS package recipe installs traced and traced_probes together with init, tmpfiles, and seccomp files. Platform2 producers link to libperfetto_sdk.a and connect to the target traced service through the system backend.

## Factual comparison

| Property | Android/AOSP | Chromium | ChromeOS |
|---|---|---|---|
| Perfetto source location | platform/external/perfetto | src/third_party/perfetto | ChromeOS third_party/perfetto |
| Revision selection | AOSP platform revision | Chromium DEPS pin | ChromeOS package revision |
| Client target | libperfetto_client_experimental | libperfetto component | libperfetto_sdk.a |
| Link form | Static Soong library | Chromium GN target | Static archive |
| Header delivery | Soong build dependencies | GN public dependencies | Installed under /usr/include/perfetto |
| Schema delivery | Generated Soong targets | Generated GN targets | Installed generated headers |
| Build metadata | Android.bp | BUILD.gn | perfetto.pc |
| Platform adapter | Android Perfetto platform code | Chromium PerfettoPlatform | Perfetto SDK platform implementation |
| External service | Android traced | Platform traced when system backend is used | ChromeOS traced |
| In-process backend | Supported | Supported | Supported by the SDK |
| OS development package | No | No | Yes, as part of the ChromeOS Perfetto package |

## References

### Perfetto

- [Tracing SDK](https://perfetto.dev/docs/instrumentation/tracing-sdk)
- [Perfetto v57.2 BUILD.gn](https://raw.githubusercontent.com/google/perfetto/v57.2/BUILD.gn)
- [Service model](https://perfetto.dev/docs/concepts/service-model)

### Android/AOSP

- [AOSP Perfetto Android.bp](https://android.googlesource.com/platform/external/perfetto/+/refs/heads/main/Android.bp)
- [AOSP Perfetto Android.bp.extras](https://android.googlesource.com/platform/external/perfetto/+/refs/heads/main/Android.bp.extras)
- [Android Perfetto integration](https://perfetto.dev/docs/learning-more/android)

### Chromium

- [Chromium DEPS](https://raw.githubusercontent.com/chromium/chromium/main/DEPS)
- [Chromium Perfetto platform adapter](https://chromium.googlesource.com/chromium/src/+/main/base/tracing/perfetto_platform.cc)
- [Perfetto Chromium build target](https://raw.githubusercontent.com/google/perfetto/v57.2/BUILD.gn)

### ChromeOS

- [ChromeOS Perfetto ebuild](https://chromium.googlesource.com/chromiumos/overlays/chromiumos-overlay/+/HEAD/chromeos-base/perfetto/perfetto-57.0-r2.ebuild)
- [ChromeOS perfetto.pc template](https://chromium.googlesource.com/chromiumos/overlays/chromiumos-overlay/+/HEAD/chromeos-base/perfetto/files/pkg-configs/perfetto.pc.in)
- [ChromeOS simple producer](https://chromium.googlesource.com/chromiumos/platform2/+/HEAD/perfetto_simple_producer/BUILD.gn)
- [ChromeOS DBus producer](https://chromium.googlesource.com/chromiumos/platform2/+/HEAD/dbus_perfetto_producer/BUILD.gn)
