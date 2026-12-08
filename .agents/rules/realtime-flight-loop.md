---
trigger: model_decision
description: "PREEMPT_RT core isolation and real-time rules for the flight-control loop (CPU 7) and for keeping NPU/media work off it."
---
# Real-Time Linux (PREEMPT_RT) and Core Isolation

- Boot arguments reserve CPU 7: `isolcpus=7 nohz_full=7 rcu_nocbs=7`.
- CPU 7 governor is `performance` (no clock-scaling latency spikes).
- `mlockall(MCL_CURRENT | MCL_FUTURE)` at start-up; pre-fault the stack (for example 1 MB) before the loop.
- The loop thread runs `SCHED_FIFO` priority 80, pinned to CPU 7 (`pthread_setaffinity_np`).
- No heap allocation inside the loop (`malloc`/`free`/`new`/`delete`, growing containers).
- NPU inference, V4L2 capture, video codecs and Wi-Fi telemetry run on CPUs 0-6 with `SCHED_OTHER`.
  CPU 7 is only for the flight loop, so NPU work cannot delay flight control.
