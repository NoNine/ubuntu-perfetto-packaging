#!/usr/bin/env python3
"""Generate bounded scheduler activity for the system-trace smoke."""

from __future__ import annotations

import multiprocessing
import os
import time


def run_yield_loop(deadline: float) -> None:
    while time.monotonic() < deadline:
        os.sched_yield()


def main() -> int:
    deadline = time.monotonic() + 2.0
    workers = [
        multiprocessing.Process(target=run_yield_loop, args=(deadline,))
        for _ in range(min(os.cpu_count() or 1, 4))
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
        if worker.exitcode != 0:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
