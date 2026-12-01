# Android Tracing System and Perfetto Integration

**Research report**<br>
**Baseline:** Android 10 and later, with current AOSP `main` behavior called out where it differs<br>
**Research date:** 2026-08-08<br>
**Source policy:** Android, AOSP, Linux kernel, and Perfetto primary sources are preferred

## Executive summary

Android system tracing is not one tracer. It is a coordinated pipeline that combines kernel events, framework and application annotations, sampled system state, profiling data, and subsystem-specific protobuf data into one time-correlated Perfetto trace.

Perfetto is the platform-wide tracing system introduced in Android 10. Its central daemon, `traced`, owns tracing sessions and their final buffers. Producers advertise named data sources and write protobuf `TracePacket`s through producer-specific shared memory. Consumers such as `/system/bin/perfetto`, the Perfetto web UI recording transport, automated tools, and Android's Traceur app configure sessions and retrieve the result. The privileged `traced_probes` producer adapts kernel ftrace, `/proc`, `/sys`, logcat, power HALs, package metadata, and similar operating-system sources into the same packet stream.[R1][R2][R3]

There are two important Android userspace annotation paths:

1. The established ATrace path uses `android.os.Trace`, NDK `ATrace_*`, or platform `ATRACE_*` APIs. Enabled calls write markers to the kernel `trace_marker` interface; `traced_probes` reads them as part of `linux.ftrace` and encodes them into Perfetto packets.[R4][R5]
2. Current AOSP also supports selected framework categories through Perfetto TrackEvent. The framework bridge chooses direct Perfetto emission when a category is configured to prefer the SDK, and otherwise retains the ATrace path. This is an incremental, version-dependent migration, not a universal replacement for ATrace.[R6][R7][R8]

A tracing session is driven by a protobuf `TraceConfig`. It defines buffers, duration or triggers, output mode, data-source instances, source-specific filters, and producer filters. `traced` allocates session-isolated central buffers, matches requested data-source names to registered producers, and drives each instance through `SetupDataSource -> StartDataSource -> StopDataSource`. On completion it flushes outstanding producer pages, finalizes the trace, and serves or writes the result.[R9][R10]

Filtering is layered. The largest overhead reductions come from not enabling a data source and from filtering at the source: selected ftrace events, ATrace tags/apps, TrackEvent categories, PIDs/process names, polling intervals, and source-specific selectors. Producer-name filters narrow a multiprocess data source. `TraceConfig.trace_filter` is a post-filter applied at readback, so it can redact or remove packet fields but does not avoid collection cost or buffer pressure. PerfettoSQL `WHERE` clauses and UI track selection are analysis filters only.[R9][R11][R12]

## 1. Scope and terminology

This report covers system-wide tracing, not Java method tracing, native instruction tracing, or ordinary log collection in isolation. A Perfetto trace can contain samples from those domains, but its defining value is correlating activity across processes and subsystems on a common timeline.

The implementation changes across Android releases and OEM kernels. The stable conceptual model applies from Android 10 onward. Current-source details in this report are based on the pinned AOSP revisions in the references. Features marked with an Android or Perfetto version must not be assumed on older devices.

Key terms:

| Term | Meaning |
|---|---|
| Consumer | A trusted controller that creates a session, supplies `TraceConfig`, stops or detaches from it, and reads the result. |
| Service | `traced`, the long-lived session, registry, IPC, and central-buffer owner. |
| Producer | A process that registers one or more named data sources and supplies trace packets. Producers are treated as untrusted by the service. |
| Data source | A named capability such as `linux.ftrace`, `track_event`, `android.log`, or `android.surfaceflinger.frametimeline`. |
| Data-source instance | One activation of a registered data source for one tracing session. Concurrent sessions can create several instances. |
| Trace packet | The protobuf-framed unit written by a producer and stored in a Perfetto trace. |
| ATrace | Android's established userspace annotation API and category mechanism. It predates Perfetto. |
| ftrace / tracefs | The Linux kernel tracing infrastructure and its control/data filesystem. |
| Trace Processor | Perfetto's parser and SQL engine, used by the web UI and command-line/API analysis. |

## 2. Architecture

### 2.1 Logical architecture

```mermaid
flowchart TB
  subgraph Consumers[Consumers and control]
    WebUI[Perfetto UI recorder]
    Host["record_android_trace / adb"]
    Traceur["Android System Tracing / Traceur"]
    Cmd[on-device perfetto CLI]
  end

  subgraph Core[Perfetto core on Android]
    Service[traced\nsession manager + registry]
    Buffers[session-owned central buffers]
    ConsumerSock[traced_consumer Unix socket]
    ProducerSock[traced_producer Unix socket]
  end

  subgraph Producers[Producers]
    Probes[traced_probes\nftrace, procfs, sysfs, log, power]
    Perf[traced_perf\nlinux.perf sampling]
    Heap[heapprofd\nnative heap profiling]
    SDK["app and system processes\nTrackEvent/custom data sources"]
    Services[SurfaceFlinger, WindowManager, ART,\nstatsd and other subsystem sources]
  end

  subgraph Inputs[Underlying Android and kernel inputs]
    Kernel[tracefs per-CPU ftrace buffers]
    Marker[ATrace writes to trace_marker]
    Proc["/proc and /sys"]
    HAL[health, power-stats and vendor HALs]
    Logd["logd / logcat"]
  end

  WebUI --> Host
  Host --> Cmd
  Traceur --> Cmd
  Cmd --> ConsumerSock --> Service
  Service <--> Buffers
  Service <--> ProducerSock
  ProducerSock <--> Probes
  ProducerSock <--> Perf
  ProducerSock <--> Heap
  ProducerSock <--> SDK
  ProducerSock <--> Services
  Marker --> Kernel --> Probes
  Proc --> Probes
  HAL --> Probes
  Logd --> Probes
  Buffers --> Output[.perfetto-trace protobuf stream]
  Output --> TP[Trace Processor]
  TP --> Analysis[Perfetto UI, PerfettoSQL, metrics, scripts]
```

Control messages use IPC; high-rate trace data normally does not. Each producer has an IPC channel and a private shared-memory staging buffer shared only with `traced`. Writers serialize packets directly into chunks in that memory. `traced` validates committed chunks and copies complete packets into the central buffers belonging to the destination session. This keeps producers isolated and removes service IPC serialization from the event fast path.[R2][R3]

Kernel ftrace adds an earlier buffering stage because the kernel cannot write directly into a userspace producer buffer. It maintains per-CPU ring buffers. `traced_probes` drains them, translates events to protobuf, writes into its producer shared memory, and commits those pages to `traced`.[R3]

### 2.2 Main runtime components

| Component | Role | Android integration detail |
|---|---|---|
| `traced` | Central service, producer/data-source registry, session multiplexer, central-buffer owner, config router, and consumer readback endpoint | Built as `/system/bin/traced`; Android init exposes separate `traced_consumer` and `traced_producer` sockets. The daemon runs with a restricted identity, while SELinux controls actual access.[R13] |
| `traced_probes` | Privileged system producer | Reads tracefs, procfs, sysfs, logd, power sources, packages, statsd, and other OS interfaces. Its init groups/capabilities are narrowly assigned for these operations.[R13][R14] |
| `perfetto` | Consumer command-line client | Parses a text or binary `TraceConfig`, controls a session over the consumer socket, and writes the resulting `.perfetto-trace`; it can run, detach, attach, stop, query, or clone sessions.[R15] |
| `traced_perf` | Sampling producer for `linux.perf` | Started lazily or explicitly on Android; performs perf-event sampling and stack unwinding under a separate privilege profile.[R13] |
| `heapprofd` | Native heap profiling producer | Registers `android.heapprofd` and is started on demand by the built-in service integration.[R16] |
| SDK/system producers | In-process TrackEvent or custom data sources | Connect to the producer socket, register descriptors, and write from the instrumented process into that process's shared memory.[R17] |
| Traceur | Android's on-device System Tracing app | Builds a config, starts `perfetto` with a detached key, later reattaches/stops it, and publishes the trace for sharing or bugreport use.[R18] |
| Trace Processor | Offline parser and SQL engine | Parses packets, resolves clocks and incremental state, derives normalized tables, and executes PerfettoSQL for the UI, shell, Python API, or metrics.[R19] |

### 2.3 Buffer and data-flow model

Perfetto uses an asynchronous multiple-writer, single-reader pipeline:[R3]

1. A data-source writer acquires a free shared-memory chunk and serializes one or more `TracePacket`s directly into it.
2. On commit, the producer notifies `traced` over IPC. Full pages are normally committed asynchronously; a flush commits partially filled pages as well.
3. `traced` copies valid packet sequences into the session's selected central buffer and releases the producer chunk for reuse.
4. At the end, or periodically in long-trace mode, central-buffer contents are emitted to the output stream.

The central buffers are specified by `TraceConfig.buffers`. A source selects one through `target_buffer`. `RING_BUFFER` overwrites old chunks and is appropriate for a flight recorder where recent history matters. `DISCARD` preserves the beginning but drops new chunks after it fills. Multiple buffers prevent a high-rate source such as scheduler tracing from evicting low-rate but important metadata.[R9]

Packet order is guaranteed within one writer sequence, not globally across producers or writer threads. Consumers and analysis tools must use packet timestamps and clock snapshots rather than file order as a total event order.[R3]

## 3. How Perfetto is integrated into Android

### 3.1 Platform packaging and startup

Android's `external/perfetto` project is built with Soong into the platform binaries and libraries. The same project contains the tracing schemas, client libraries, daemons, CLI, and Trace Processor source. Android's init file defines `traced`, `traced_probes`, and relay/boot-trace services.[R13][R20]

The init integration demonstrates the security and lifecycle boundaries:

- `traced` receives two named stream sockets, one for consumers and one for producers.
- `traced_probes` receives `readproc`, `readtracefs`, and other narrowly scoped access needed by its data sources.
- `persist.traced.enable` controls the daemons. Upstream guidance states that the daemons are enabled by default on Android 11 and newer; Android 9 and 10 devices may require `setprop persist.traced.enable 1`.[R21]
- Trace output and configuration use dedicated directories under `/data/misc`, including `/data/misc/perfetto-traces` and, since Android 12, `/data/misc/perfetto-configs`.[R13][R21]
- Init also supports one-shot boot tracing once `/data` and `traced` are ready. This cannot cover the earliest kernel and mount phases.[R13][R22]

Android's developer documentation distinguishes Perfetto from the older Systrace tool: Perfetto was introduced as the platform-wide tracer in Android 10, and Android 10+ System Tracing files use Perfetto format.[R1]

### 3.2 Consumer integration

The most common Android consumers are:

- Host-driven recording through the Perfetto UI or `record_android_trace`, using the UI's ADB/WebSocket device transport or the script's ADB path to drive the on-device `perfetto` consumer.[R23]
- Direct `adb shell perfetto`, using lightweight flags or a full text/binary `TraceConfig`.[R15]
- Traceur, the on-device developer-option and Quick Settings experience. Current Traceur starts a detached session named `traceur`, writes to a temporary file, checks the detached state, and later uses `perfetto --stop --attach=traceur` before exposing the file.[R18]
- Automated performance and telemetry systems that supply configs, use triggers, clone a running flight-recorder session, or report a finished trace through Android framework services.[R10][R15]

Consumers are trusted relative to producers because a consumer can request sensitive system-wide information and destructively read its attached session buffers. Android relies on Unix socket permissions, UID checks, and SELinux policy, not the numeric socket mode alone, to limit who can act as a system consumer.[R2][R13]

Android also has a Binder-side reporting/control bridge in `TracingServiceProxy`. It publishes the `tracing.proxy` service, notifies Traceur when a session ends, and forwards an opted-in `TraceReportParams` to a declared reporting service after checking its permissions. This path handles framework notification and delivery; it is not the high-rate event dataplane, which still runs through Perfetto producer and consumer sockets.[R29]

### 3.3 Instrumentation integration: ATrace and TrackEvent

ATrace remains the compatibility surface used by:

- Java/Kotlin: `android.os.Trace` and Jetpack tracing wrappers.
- NDK code: `ATrace_beginSection`, asynchronous sections, and counters.
- Android platform native code: macros from `libcutils/trace.h` such as `ATRACE_BEGIN` and `ATRACE_INT`.[R4]

In the established path, a trace config's `atrace_categories` and `atrace_apps` cause Android to set a global category bitmask and per-app properties. Instrumentation checks those values before formatting and writing a marker into `/sys/kernel/tracing/trace_marker`. The marker appears as an ftrace `print` event, and Perfetto's ftrace producer converts the encoded begin/end/async/counter marker into structured slices or counters.[R4][R5][R12]

Current AOSP contains a migration bridge in `frameworks/native/libs/tracing_perfetto`. `android.os.Trace` JNI delegates to this bridge. For a category enabled in Perfetto TrackEvent, the bridge emits a direct TrackEvent unless concurrent compatibility requires ATrace; otherwise it calls the traditional `atrace_*` implementation. `FtraceConfig.atrace_categories_prefer_sdk` requests this direct path where supported.[R6][R7][R8][R12]

This distinction matters operationally:

- ATrace is widely compatible but pays a user/kernel transition and uses global system properties.
- TrackEvent writes protobuf data directly into the process's Perfetto shared memory, supports richer typed data and category filters, and has better session isolation.
- A mixed-version fleet must assume ATrace unless direct SDK support is positively known.

### 3.4 Trace format and analysis integration

All producers converge on Perfetto protobuf packets. A trace can therefore combine scheduling, process metadata, app slices, graphics frames, power samples, heap profiles, and subsystem protos without converting each source to a common text log first.

Trace Processor parses the packet stream into a normalized data model. Core tables such as `slice`, `counter`, `sched`, `thread`, and `process` are supplemented by Android tables and standard-library modules. The Perfetto UI embeds Trace Processor in WebAssembly and processes a local file in the browser; it does not upload the trace by default.[R19][R23]

## 4. How Android subsystems interface with Perfetto

The interaction is deliberately heterogeneous. A subsystem uses the lowest-cost interface that matches its data and privilege boundary, then Perfetto normalizes the output at the packet and analysis layers.

| Android source | Typical interface to Perfetto | Producer / data source | Result in analysis |
|---|---|---|---|
| CPU scheduler, wakeups, CPU frequency/idle, IRQ, binder driver, filesystem, memory kernel events | Kernel tracepoints enabled through tracefs | `traced_probes` / `linux.ftrace` | `sched`, `thread_state`, counters, raw/derived event tables |
| Framework and app duration/async/counter annotations | ATrace marker path; selected modern framework categories can prefer direct TrackEvent | `linux.ftrace` for ATrace, or each SDK process / `track_event` | `slice`, `counter`, flow and track tables |
| Process identities and periodic process state | `/proc` scanning and polling | `traced_probes` / `linux.process_stats` | `process`, `thread`, process counters and metadata |
| Memory, VM, pressure, CPU, disk, and similar system counters | `/proc` and `/sys` polling | `traced_probes` / `linux.sys_stats` | Counter tracks and standard-library memory/CPU views |
| Logcat | Read from Android logging interfaces, filtered by log ID/tag/priority where configured | `traced_probes` / `android.log` | Android log table and UI events |
| Battery and power rails | Poll Android `IHealth` and `IPowerStats` HALs where hardware supports them | `traced_probes` / `android.power` | Battery and rail counter tracks[R24] |
| SurfaceFlinger frame timing | Structured events from SurfaceFlinger | SurfaceFlinger / `android.surfaceflinger.frametimeline` | Expected/actual frame timeline slices and jank classification; Android 12+[R25] |
| SurfaceFlinger layers and transactions, WindowManager, ProtoLog, input method | Subsystem-owned Perfetto data sources with source-specific protobuf configs | Respective system processes | Winscope and specialized UI/SQL views |
| Native allocation profiling | Allocator hooks and a dedicated profiling daemon | `heapprofd` / `android.heapprofd` | Sampled allocations and callstacks |
| Java heap dumps | ART coordination and heap-dump data source | ART/system integration / `android.java_hprof` | Heap graph and dominator analysis |
| CPU callstack sampling | Linux perf events plus unwinding | `traced_perf` / `linux.perf` | Perf samples and flamegraphs |
| statsd atoms | Binder interaction with statsd | `traced_probes` / `android.statsd` | Raw or interpreted atom events |
| Vendor-specific trace events | Vendor ftrace events and ATrace HAL category expansion, subject to build support | Usually `linux.ftrace` | Known ftrace protos or generic ftrace events |
| App/custom structured instrumentation | Perfetto SDK TrackEvent or a custom data source | Instrumented process / `track_event` or custom name | Slices, counters, typed arguments, or custom protobuf packets |

The `DataSourceConfig` schema documents many of these canonical names and keeps each source's sub-configuration as opaque bytes while routing. That design lets a newer producer understand a source-specific field even if the central service itself was built before the field was defined.[R26]

### 4.1 Kernel and ATrace muxing

For `linux.ftrace`, concurrent sessions do not each get a physically separate kernel tracer by default. Perfetto's ftrace controller computes the union of requested events and drains the shared kernel buffers, then routes relevant data to session instances. Some settings, such as kernel buffer sizing and drain timing, are necessarily shared hints.[R11][R12]

ATrace is less isolated because its enable properties are global. Perfetto installs the union of categories and app packages requested by active sessions. Since an emitted marker does not reliably identify which category or package enabled it, every session requesting any ATrace userspace event can receive all currently enabled ATrace userspace events. Kernel tracepoints do not have this same routing limitation. Direct TrackEvent migration reduces this problem where available.[R11]

### 4.2 Polling, push, and snapshot sources

Not every source is event-driven:

- Polling sources read counters at a configured period. Lower periods increase temporal resolution and overhead.
- Push sources receive callbacks or Binder messages from another Android service.
- Snapshot sources emit metadata once at start, on flush, or on stop.
- Incremental sources intern strings or refer to earlier packets. Ring-buffer sessions should periodically request incremental-state clears so surviving packets remain independently decodable.[R3][R10]

## 5. Tracing-session management

### 5.1 Session lifecycle

```mermaid
sequenceDiagram
  participant C as Consumer (perfetto)
  participant S as traced
  participant P as Producer(s)
  participant B as Central buffers
  participant F as Trace file / reader

  C->>S: ConnectConsumer
  C->>S: EnableTracing(TraceConfig, optional output FD)
  S->>B: Validate config and allocate session buffers
  S->>P: SetupDataSource(instance ID, source config)
  S->>P: StartDataSource(instance ID, source config)
  loop While active
    P->>S: Commit shared-memory chunks
    S->>B: Copy complete TracePackets
    opt write_into_file
      S->>F: Periodic buffer drain
    end
  end
  Note over C,S: duration, trigger, max size, error, or DisableTracing
  S->>P: Flush(instance IDs)
  P->>S: Commit partial chunks + NotifyFlushComplete
  S->>P: StopDataSource(instance ID)
  S-->>C: OnTracingDisabled(status)
  alt in-memory readback
    C->>S: ReadBuffers
    S-->>C: OnTraceData(..., has_more)
  else service file output
    S->>F: Final write
  end
  C->>S: FreeBuffers / disconnect
```

The lifecycle has these phases:[R9][R10][R27]

1. **Discovery.** Long-lived producers connect and register `DataSourceDescriptor`s. The service exposes this registry to consumer queries.
2. **Enable.** The consumer sends `TraceConfig`. `traced` validates it, allocates buffers, creates a session ID, matches data-source names and producer-name filters, and sends each matched producer its opaque source config.
3. **Setup/start.** A producer receives `SetupDataSource` before `StartDataSource`. With `deferred_start`, setup happens early and the consumer later calls `StartTracing` for a low-latency start.
4. **Record.** Each instance writes to its configured target buffer. The service periodically commits, flushes, or writes data according to the config.
5. **Stop.** A duration, explicit consumer request, trigger, file-size limit, producer/service error, or exclusive-session preemption ends recording.
6. **Flush and teardown.** The service asks producers to commit incomplete pages and waits up to `flush_timeout_ms`; it then stops instances and waits up to `data_source_stop_timeout_ms`. Timeouts avoid a faulty producer hanging the session indefinitely.
7. **Read/free.** The consumer drains buffers over IPC, or the service writes through a supplied file descriptor/path in `write_into_file` mode. Readback is destructive for the attached session. Buffers are freed when no longer needed.

### 5.2 Ways to control session duration

| Mechanism | Use case |
|---|---|
| `duration_ms` | Fixed experiment or benchmark window. |
| Explicit stop / client termination | Interactive reproduction. Graceful stop is preferable to a hard kill because it flushes producers. |
| `START_TRACING` trigger | Arm a privileged config, remain idle, and begin after a named event. |
| `STOP_TRACING` trigger | Flight recorder: continuously retain recent history in a ring buffer and finalize after a fault signal. |
| `max_file_size_bytes` | Bound long-trace storage and stop at the cap. |
| Detach/attach | Let a session survive the original CLI, then reattach with the same UID and key. Traceur uses this pattern.[R18] |
| Clone | Take a read-only snapshot of an eligible running session, useful for bugreports without stealing the original session.[R15][R27] |

An unprivileged process can activate a trigger that was declared in advance, but it cannot redefine the privileged consumer's config or trigger action. This separates event detection from authority to collect sensitive system data.[R9]

### 5.3 Concurrent and exclusive sessions

`traced` supports multiple isolated sessions with separate configs and central buffers. Most Perfetto SDK and `traced_probes` sources support concurrent instances, but physical resources may still be shared. Notable constraints include global ATrace properties, shared ftrace kernel buffer settings, perf counter limits, and per-process heap-profiling constraints.[R11]

Current Perfetto also defines privileged exclusive sessions through `exclusive_prio`. A higher-priority exclusive session can abort lower-priority sessions and block new lower/equal-priority sessions. Advanced operations that modify global tracefs state, such as TID filters, CPU masks, or some function-graph controls, require this mode on supporting releases. It is a recent, explicitly version-gated feature and should not appear in fleet-wide configs without capability checks.[R12][R21]

## 6. How event filtering is realized

Filtering occurs at several independent stages. They should not be conflated because their overhead, privacy, and concurrency effects differ.

| Stage | Mechanism | What it saves | Important caveat |
|---|---|---|---|
| Session config | Omit unneeded `data_sources` entries | All work and volume for that source | Best first filter. Data sources are idle by default.[R9] |
| Producer match | `producer_name_filter` and `producer_name_regex_filter` | Avoids starting a multiprocess source in unrelated producers | Applies to producer identity, not event fields.[R9][R10] |
| Kernel source | `ftrace_events`, syscall lists, function filters, optional TIDs/CPU mask | Kernel generation and/or collection volume | Availability depends on kernel; some controls are global or require exclusive mode.[R12] |
| ATrace source | `atrace_categories`, `atrace_apps`, and marker `print_filter` | Avoids most disabled annotations; print filter can discard selected marker text | ATrace properties are global across concurrent sessions; any ATrace-requesting session may receive the union.[R11][R12] |
| TrackEvent source | enabled/disabled categories and tags | Prevents event serialization at the instrumented callsite | Category matching precedence matters; dynamic names/annotations have separate privacy filters.[R8] |
| Source-specific | Process cmdline/PID/UID, log IDs/tags/priority, counter lists, polling periods, heap sample interval, atom IDs, layer flags, and similar fields | Generation, polling, and packet volume for that source | Semantics are defined by each source, not by `traced`.[R26] |
| Buffer routing | Separate target buffers and fill policies | Protects low-rate data from high-rate eviction | Does not reduce event generation; it controls retention. |
| Readback post-filter | `TraceConfig.trace_filter` bytecode/string rules | Output size and disclosure after buffering | Applied at `ReadBuffers`; it does not reduce capture overhead or central-buffer pressure.[R10] |
| Analysis | PerfettoSQL predicates, metrics, UI track visibility | Analyst attention and query cost | Changes neither capture contents nor privacy of the saved file. |

### 6.1 ftrace selection

`FtraceConfig.ftrace_events` enables exact kernel tracepoints such as `sched/sched_switch`. High-rate event families should be selected narrowly. Current configs also support a syscall allowlist, compact encoding of scheduler events, a rules-based filter for `ftrace/print`, and version-gated function, TID, and CPU filters.[R12]

Filtering cannot repair an undersized kernel buffer. If `traced_probes` cannot drain per-CPU buffers quickly enough, the kernel records overruns. Tune event selection first, then kernel buffer/drain settings only with evidence.

### 6.2 ATrace category and application filtering

System ATrace annotations carry category tags such as `am`, `wm`, `gfx`, or `view`. App annotations share `ATRACE_TAG_APP`, so they are enabled by package/process selection rather than by fine-grained category. The libcutils fast path caches `debug.atrace.tags.enableflags`, checks whether the tag is enabled, then writes the marker only for enabled calls.[R4][R5]

For app-only investigations, specify the exact package in `atrace_apps` instead of `*`. For concurrent tracing, treat ATrace isolation as best effort due to its global property model.[R11]

### 6.3 TrackEvent category filtering

TrackEvent categories and tags are evaluated in this precedence order: exact enabled category, exact enabled tag, exact disabled category, exact disabled tag, then the same four classes as pattern matches. If nothing matches, the C++ API enables the category by default while the C API disables it by default. Explicitly using `disabled_categories: "*"` plus selected `enabled_categories` avoids ambiguous defaults.[R8]

`filter_debug_annotations` and `filter_dynamic_event_names` suppress potentially sensitive untyped/dynamic strings while retaining typed fields. This is producer-side TrackEvent behavior and is distinct from the service's packet post-filter.[R8]

### 6.4 Capture filtering versus analysis filtering

A useful decision order is:

1. State the performance question and required time resolution.
2. Enable only the data sources that can answer it.
3. Narrow each source at emission or collection time.
4. Separate high-rate and low-rate sources into suitable buffers.
5. Apply `trace_filter` if the exported trace needs field-level reduction or redaction.
6. Use SQL/UI filters to test hypotheses without altering the evidence file.

## 7. End-to-end capture and analysis procedure

### 7.1 Define the question

Choose sources from the symptom, not from a desire to collect everything:

| Question | Minimum useful sources |
|---|---|
| Main-thread stall / CPU starvation | `linux.ftrace` scheduler events, process stats, app/framework ATrace or TrackEvent |
| UI jank | Above plus `android.surfaceflinger.frametimeline`, graphics/view/input categories |
| Binder latency | Scheduler events, binder ftrace events, relevant service/app annotations |
| Memory growth | Process stats and sys stats; add heapprofd or Java heap dump only when allocation/retention evidence is required |
| Power regression | CPU frequency/idle, scheduler, `android.power`, and workload annotations |
| Rare incident | Ring buffers, periodic incremental-state clear, long duration, and a stop trigger or detached session |

### 7.2 Check the device

Prerequisites are ADB access and USB debugging. Android 10+ has the on-device Perfetto CLI; the web recorder workflow targets Android 11+ by default.[R1][R23]

```bash
adb shell perfetto --version
adb shell perfetto --query
adb shell atrace --list_categories
```

On Android 9 or 10 devices where the service is not active, enable it before recording:

```bash
adb shell setprop persist.traced.enable 1
```

Data-source, ATrace-category, kernel-event, and HAL support are device/build dependent. A portable config should tolerate missing optional events or maintain per-version variants.

### 7.3 Create a focused config

The following example captures a 15-second app/UI investigation. Replace `com.example.app` and the TrackEvent category with the target's real values. Remove sources that do not support the stated hypothesis.

```textproto
duration_ms: 15000

buffers {
  size_kb: 32768
  fill_policy: RING_BUFFER
}
buffers {
  size_kb: 4096
  fill_policy: DISCARD
}

data_sources {
  config {
    name: "linux.ftrace"
    target_buffer: 0
    ftrace_config {
      ftrace_events: "sched/sched_switch"
      ftrace_events: "sched/sched_waking"
      ftrace_events: "sched/sched_process_exit"
      ftrace_events: "power/cpu_frequency"
      ftrace_events: "power/cpu_idle"
      ftrace_events: "binder/binder_transaction"
      ftrace_events: "binder/binder_transaction_received"
      ftrace_events: "ftrace/print"

      atrace_categories: "am"
      atrace_categories: "wm"
      atrace_categories: "gfx"
      atrace_categories: "view"
      atrace_categories: "input"
      atrace_apps: "com.example.app"

      compact_sched { enabled: true }
    }
  }
}

data_sources {
  config {
    name: "linux.process_stats"
    target_buffer: 1
    process_stats_config { scan_all_processes_on_start: true }
  }
}

data_sources {
  config {
    name: "linux.sys_stats"
    target_buffer: 1
    sys_stats_config {
      meminfo_period_ms: 1000
      vmstat_period_ms: 1000
    }
  }
}

data_sources {
  config {
    name: "android.surfaceflinger.frametimeline"
    target_buffer: 1
  }
}

data_sources {
  config {
    name: "android.log"
    target_buffer: 1
  }
}

# Optional when the target process uses the Perfetto SDK directly.
data_sources {
  config {
    name: "track_event"
    target_buffer: 1
    track_event_config {
      disabled_categories: "*"
      enabled_categories: "myapp"
    }
  }
  producer_name_regex_filter: "com\\.example\\.app.*"
}

incremental_state_config { clear_period_ms: 5000 }
flush_timeout_ms: 5000
data_source_stop_timeout_ms: 5000
```

The config deliberately routes high-volume ftrace data to buffer 0 and lower-rate context to buffer 1. A ring buffer retains the latest scheduling history, while the small discard buffer preserves startup metadata.

### 7.4 Record and reproduce

Save the config as `android-trace.pbtx`, then stream it over ADB. Passing the config on stdin also works around pre-Android-12 SELinux restrictions on arbitrary config paths.[R9][R21]

```bash
adb shell perfetto --txt -c - \
  -o /data/misc/perfetto-traces/android-trace.perfetto-trace \
  < android-trace.pbtx
```

While it records, reproduce one controlled scenario. Record the exact gesture, input, or test iteration and avoid unrelated interaction. Then pull the completed file:

```bash
adb pull /data/misc/perfetto-traces/android-trace.perfetto-trace
```

For interactive capture, `record_android_trace` or the Perfetto UI recorder is the recommended wrapper. For long capture, set `write_into_file: true`, choose a practical `file_write_period_ms`, cap `max_file_size_bytes`, and use sufficient buffers to absorb the write interval.[R9][R23]

### 7.5 Validate before drawing conclusions

Open the trace in `https://ui.perfetto.dev`, or use `trace_processor_shell`. The UI processes local traces in-browser by default.[R23]

First check data loss in the SQL view:

```sql
SELECT name, idx, value, source
FROM stats
WHERE severity = 'data_loss' AND value != 0
ORDER BY name, idx;
```

Interpret common failure classes:[R3]

- ftrace overrun: reduce kernel events, increase per-CPU capacity, or drain more frequently.
- producer shared-memory packet loss: reduce burst size/rate or review producer shared-memory sizing and exhaustion policy.
- central-buffer overwrite: enlarge the ring, shorten duration, reduce sources, or accept that only the recent window is valid.
- central-buffer discard: the trace preserves its beginning but its later interval is incomplete.

Also verify that the target process, key annotations, expected frame tracks, and reproduction window are present. A visually plausible trace with missing source data is not valid evidence.

### 7.6 Analyze from broad correlation to a testable cause

Start with the timeline:

1. Mark the symptom interval using an app slice, input event, frame, or log marker.
2. Check actual versus expected frame timelines for jank attribution.
3. Inspect the main/render thread state: running, runnable, sleeping, or uninterruptible.
4. Correlate runnable delays with CPU scheduling and higher-priority work.
5. Follow flows and Binder events into system services.
6. Check CPU frequency/idle, memory pressure, I/O, GPU, or power only when the interval suggests them.
7. Use SQL to quantify a repeated pattern rather than relying on one visual slice.

Example CPU aggregation:

```sql
INCLUDE PERFETTO MODULE sched.with_context;

SELECT
  process_name,
  thread_name,
  ROUND(SUM(dur) / 1e6, 3) AS cpu_ms
FROM sched_with_thread_process
WHERE process_name = 'com.example.app'
GROUP BY process_name, thread_name
ORDER BY cpu_ms DESC
LIMIT 30;
```

Example longest app slices:

```sql
INCLUDE PERFETTO MODULE slices.with_context;

SELECT
  ts / 1e6 AS ts_ms,
  dur / 1e6 AS dur_ms,
  process_name,
  thread_name,
  name
FROM thread_or_process_slice
WHERE process_name = 'com.example.app'
ORDER BY dur DESC
LIMIT 50;
```

Example frame-jank summary:

```sql
SELECT
  process.name AS process_name,
  actual_frame_timeline_slice.jank_type,
  COUNT(*) AS frames,
  ROUND(AVG(actual_frame_timeline_slice.dur) / 1e6, 3) AS avg_ms
FROM actual_frame_timeline_slice
LEFT JOIN process USING (upid)
WHERE process.name = 'com.example.app'
GROUP BY process.name, actual_frame_timeline_slice.jank_type
ORDER BY frames DESC;
```

Perfetto's Android analysis cookbook contains additional joins for process metadata, memory, startup, thread state, and blocked-reason analysis.[R28]

### 7.7 Preserve reproducibility

Store together:

- the trace file;
- exact config and capture command;
- device model, build fingerprint, Android/API level, and Perfetto version;
- workload/test revision and reproduction steps;
- query files or notebook used for conclusions;
- data-loss query result.

Trace contents can expose package names, messages, file paths, URLs, logs, and user behavior. Treat a system trace as sensitive diagnostic data and use source filtering plus post-filtering before sharing.

## 8. Operational guidance and failure modes

### 8.1 Overhead and observer effects

- Scheduler tracing is commonly manageable, but syscall, page-fault, function-graph, and broad dynamic instrumentation can increase bandwidth by orders of magnitude.[R3]
- ATrace has nontrivial per-event cost because it formats strings and writes through the kernel marker interface. Avoid tracing tiny hot-loop operations.[R4]
- Short polling periods and stack unwinding consume CPU. Long-trace file writes add I/O and can affect the workload being measured.
- A larger buffer prevents loss but does not reduce generation overhead. Source selection is the primary control.

### 8.2 Configuration portability

- ATrace categories, ftrace events, HAL counters, and subsystem data sources vary by Android version, kernel, OEM, and build type.
- Text protobuf is convenient for human workflows but field names are not a stable machine-to-machine interface. Production automation should use the binary `TraceConfig` schema.[R9][R15]
- Missing optional data must be reported, not silently interpreted as a zero value.
- Advanced tracefs controls and exclusive sessions are recent and privileged.

### 8.3 Buffer strategy

Approximate required capacity as aggregate write rate multiplied by the time the buffer must retain. Measure the actual rate on the target device. Separate high-rate event streams from sparse metadata, and query `stats` for every captured trace.[R3]

Use:

- `RING_BUFFER` for incidents whose cause occurs before the detection signal;
- `DISCARD` for startup/boot investigations where the beginning is essential;
- `write_into_file` for long captures, with explicit duration and size caps;
- periodic incremental-state clear for long ring-buffer sessions.

### 8.4 Common interpretation errors

- Treating file packet order as timestamp order across producers.
- Treating a UI-hidden track as absent from the saved trace.
- Treating a SQL predicate as capture filtering.
- Assuming ATrace categories are session-isolated under concurrent capture.
- Diagnosing from a trace with nonzero loss statistics without bounding the missing interval.
- Enabling every source, then attributing the workload slowdown to the original problem.
- Comparing devices without recording build, kernel, source availability, and config differences.

## 9. Conclusions

Android's tracing architecture separates instrumentation, transport, session control, and analysis:

- Android subsystems expose events through kernel tracepoints, ATrace, TrackEvent/custom Perfetto data sources, polling, HAL calls, Binder callbacks, and dedicated profilers.
- Producers convert those sources into protobuf packets and write through isolated shared memory.
- `traced` is the policy and session hub: it matches sources, controls lifecycle, owns central buffers, multiplexes sessions, and finalizes output.
- A `TraceConfig` is both the session contract and the first line of filtering.
- Trace Processor turns the heterogeneous packet stream into a common timeline and relational model for visual and SQL analysis.

The most reliable workflow begins with a narrow question, filters as close to the source as possible, validates loss and source coverage, then uses timeline correlation and PerfettoSQL to test a concrete causal hypothesis.

## References

- **[R1]** Android Developers, [Overview of system tracing](https://developer.android.com/topic/performance/tracing), accessed 2026-08-08.
- **[R2]** Perfetto, [Service-based model](https://perfetto.dev/docs/concepts/service-model), accessed 2026-08-08.
- **[R3]** Perfetto, [Buffers and dataflow](https://perfetto.dev/docs/concepts/buffers), accessed 2026-08-08.
- **[R4]** Perfetto, [ATrace: Android system and app trace events](https://perfetto.dev/docs/data-sources/atrace), accessed 2026-08-08.
- **[R5]** AOSP system/core, [`libcutils/trace-dev.inc`](https://android.googlesource.com/platform/system/core/+/a3b721a32242006b59cb12bd62c9133632af3a2d/libcutils/trace-dev.inc), pinned revision.
- **[R6]** AOSP frameworks/base, [`android.os.Trace`](https://android.googlesource.com/platform/frameworks/base/+/1cdfff555f4a21f71ccc978290e2e212e2f8b168/core/java/android/os/Trace.java) and [`android_os_Trace.cpp`](https://android.googlesource.com/platform/frameworks/base/+/1cdfff555f4a21f71ccc978290e2e212e2f8b168/core/jni/android_os_Trace.cpp), pinned revision.
- **[R7]** AOSP frameworks/native, [`tracing_perfetto.cpp`](https://android.googlesource.com/platform/frameworks/native/+/4f463a6b1de9198963dc6aff74154a504ba3f8f6/libs/tracing_perfetto/tracing_perfetto.cpp) and [`tracing_perfetto_internal.cpp`](https://android.googlesource.com/platform/frameworks/native/+/4f463a6b1de9198963dc6aff74154a504ba3f8f6/libs/tracing_perfetto/tracing_perfetto_internal.cpp), pinned revision.
- **[R8]** Perfetto, [Track events](https://perfetto.dev/docs/instrumentation/track-events) and [`track_event_config.proto`](https://android.googlesource.com/platform/external/perfetto/+/40b529923598b739b2892a536a7692eedbed5685/protos/perfetto/config/track_event/track_event_config.proto), accessed/pinned 2026-08-08.
- **[R9]** Perfetto, [Trace configuration](https://perfetto.dev/docs/concepts/config), accessed 2026-08-08.
- **[R10]** AOSP Perfetto, [`trace_config.proto`](https://android.googlesource.com/platform/external/perfetto/+/40b529923598b739b2892a536a7692eedbed5685/protos/perfetto/config/trace_config.proto), pinned revision.
- **[R11]** Perfetto, [Concurrent tracing sessions](https://perfetto.dev/docs/concepts/concurrent-tracing-sessions), accessed 2026-08-08.
- **[R12]** AOSP Perfetto, [`ftrace_config.proto`](https://android.googlesource.com/platform/external/perfetto/+/40b529923598b739b2892a536a7692eedbed5685/protos/perfetto/config/ftrace/ftrace_config.proto), pinned revision.
- **[R13]** AOSP Perfetto, [`perfetto.rc`](https://android.googlesource.com/platform/external/perfetto/+/40b529923598b739b2892a536a7692eedbed5685/perfetto.rc) and [`traced_perf.rc`](https://android.googlesource.com/platform/external/perfetto/+/40b529923598b739b2892a536a7692eedbed5685/traced_perf.rc), pinned revision.
- **[R14]** AOSP Perfetto, [`probes_producer.cc`](https://android.googlesource.com/platform/external/perfetto/+/40b529923598b739b2892a536a7692eedbed5685/src/traced/probes/probes_producer.cc), pinned revision.
- **[R15]** Perfetto, [`perfetto` command-line reference](https://perfetto.dev/docs/reference/perfetto-cli), accessed 2026-08-08.
- **[R16]** AOSP Perfetto, [`heapprofd_producer.cc`](https://android.googlesource.com/platform/external/perfetto/+/40b529923598b739b2892a536a7692eedbed5685/src/profiling/memory/heapprofd_producer.cc), pinned revision.
- **[R17]** Perfetto, [Tracing SDK](https://perfetto.dev/docs/instrumentation/tracing-sdk), accessed 2026-08-08.
- **[R18]** AOSP Traceur, [`PerfettoUtils.java`](https://android.googlesource.com/platform/packages/apps/Traceur/+/c5ed6415327f79e2d40f49506883e60996130129/src_common/com/android/traceur/PerfettoUtils.java), pinned revision.
- **[R19]** Perfetto, [Trace Processor analysis](https://perfetto.dev/docs/analysis/getting-started), accessed 2026-08-08.
- **[R20]** AOSP Perfetto, [`Android.bp`](https://android.googlesource.com/platform/external/perfetto/+/40b529923598b739b2892a536a7692eedbed5685/Android.bp), pinned revision.
- **[R21]** Perfetto, [Advanced system tracing on Android](https://perfetto.dev/docs/learning-more/android), accessed 2026-08-08.
- **[R22]** Perfetto, [Recording Android traces locally](https://perfetto.dev/docs/getting-started/local-android-trace-recording), accessed 2026-08-08.
- **[R23]** Perfetto, [Recording system traces with Perfetto](https://perfetto.dev/docs/getting-started/system-tracing), accessed 2026-08-08.
- **[R24]** Perfetto, [Power data sources](https://perfetto.dev/docs/data-sources/battery-counters), accessed 2026-08-08.
- **[R25]** Perfetto, [Android jank detection with FrameTimeline](https://perfetto.dev/docs/data-sources/frametimeline), accessed 2026-08-08.
- **[R26]** AOSP Perfetto, [`data_source_config.proto`](https://android.googlesource.com/platform/external/perfetto/+/40b529923598b739b2892a536a7692eedbed5685/protos/perfetto/config/data_source_config.proto), pinned revision.
- **[R27]** AOSP Perfetto, [`tracing_service.h`](https://android.googlesource.com/platform/external/perfetto/+/40b529923598b739b2892a536a7692eedbed5685/include/perfetto/ext/tracing/core/tracing_service.h) and [`producer.h`](https://android.googlesource.com/platform/external/perfetto/+/40b529923598b739b2892a536a7692eedbed5685/include/perfetto/ext/tracing/core/producer.h), pinned revision.
- **[R28]** Perfetto, [Analyzing Android traces](https://perfetto.dev/docs/getting-started/android-trace-analysis), accessed 2026-08-08.
- **[R29]** AOSP frameworks/base, [`TracingServiceProxy.java`](https://android.googlesource.com/platform/frameworks/base/+/1cdfff555f4a21f71ccc978290e2e212e2f8b168/services/core/java/com/android/server/tracing/TracingServiceProxy.java), pinned revision.
