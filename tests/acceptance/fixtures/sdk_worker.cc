// Copyright (C) 2026 Ubuntu Perfetto packaging maintainers.
// SPDX-License-Identifier: Apache-2.0

#include "perfetto/tracing.h"

#include <chrono>
#include <condition_variable>
#include <mutex>
#include <thread>

PERFETTO_DEFINE_CATEGORIES(
    perfetto::Category("sdk_smoke")
        .SetDescription("Ubuntu Perfetto package acceptance"));

PERFETTO_TRACK_EVENT_STATIC_STORAGE();

namespace {

class TracingStartObserver : public perfetto::TrackEventSessionObserver {
 public:
  TracingStartObserver() {
    perfetto::TrackEvent::AddSessionObserver(this);
  }

  ~TracingStartObserver() override {
    perfetto::TrackEvent::RemoveSessionObserver(this);
  }

  void OnStart(const perfetto::DataSourceBase::StartArgs&) override {
    std::lock_guard<std::mutex> lock(mutex_);
    tracing_started_ = true;
    condition_.notify_one();
  }

  bool WaitForTracingStart() {
    std::unique_lock<std::mutex> lock(mutex_);
    return condition_.wait_for(lock, std::chrono::seconds(10), [this] {
      return tracing_started_;
    });
  }

 private:
  std::mutex mutex_;
  std::condition_variable condition_;
  bool tracing_started_ = false;
};

}  // namespace

int main() {
  perfetto::TracingInitArgs args;
  args.backends = perfetto::kSystemBackend;
  args.enable_system_consumer = false;
  perfetto::Tracing::Initialize(args);
  perfetto::TrackEvent::Register();

  TracingStartObserver observer;
  if (!observer.WaitForTracingStart()) {
    return 2;
  }

  TRACE_EVENT_BEGIN("sdk_smoke", "sdk_smoke_slice");
  std::this_thread::sleep_for(std::chrono::milliseconds(20));
  TRACE_COUNTER("sdk_smoke", "sdk_smoke_counter", 42);
  TRACE_EVENT_END("sdk_smoke");
  perfetto::TrackEvent::Flush();
  return 0;
}
