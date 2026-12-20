# Full Sweep Tests

Every full sweep (`tools/run_full_sweep.py`) on the Radxa Cubie A5E, from the first run to now: the E906 remoteproc, message box, rpmsg and UIO paths, KUnit on the board, and the performance of each IPC path. Generated from [`test_sweep_history.json`](https://github.com/tcmichals/cubie-a5e/blob/main/test_sweep_history.json) by `tools/make_sweep_wiki.py`; do not edit by hand.

**33 runs** from 2026-10-02 to 2026-12-20: 21 PASS, 12 FAIL. Kernel flavors: `preempt`, `preempt+lockdep`, `rt`, `rt+lockdep`. Latest: run #33 on `2d5b04a9ed7c` (rt), **PASS**, KUnit 58/58.

## Current performance (PREEMPT_RT)

Median and range over the last 10 passing RT runs (#17–#33).

| Path | Median | Min | Max | Spread | Latest |
|---|---:|---:|---:|---:|---:|
| rpmsg ping round trip, vrings in DRAM (Profile 1) | 167.0 µs | 161.8 | 167.8 | 4% | 167.6 |
| rpmsg ping jitter, DRAM | 9.5 µs | 8.2 | 11.0 | 29% | 9.9 |
| rpmsg ping rate, DRAM | 5,959 msg/s | 5,823 | 6,151 | 6% | 5,823 |
| rpmsg ping round trip, vrings in SRAM (Profile 2) | 130.1 µs | 126.1 | 133.7 | 6% | 133.7 |
| rpmsg ping rate, SRAM | 7,639 msg/s | 7,252 | 7,885 | 8% | 7,252 |
| rpmsg stress, DRAM, 16 in flight | 11,566 msg/s | 11,415 | 11,652 | 2% | 11,571 |
| rpmsg stress, SRAM, 16 in flight | 20,397 msg/s | 20,382 | 20,450 | 0% | 20,382 |
| ping, firmware in DRAM | 192.2 µs | 184.1 | 201.8 | 9% | 192.1 |
| ping rate, firmware in DRAM, 16 in flight | 5,119 msg/s | 5,002 | 5,218 | 4% | 5,130 |
| UIO direct to SRAM, polling (Profile 3) | 13.7 µs | 13.6 | 14.1 | 4% | 13.6 |
| UIO direct, rate | 8,982 msg/s | 8,789 | 9,191 | 4% | 9,191 |
| UIO direct, bandwidth | 8.8 MB/s | 8.6 | 9.0 | 5% | 9.0 |
| UIO with the mailbox interrupt | 59.3 µs | 58.8 | 60.1 | 2% | 59.3 |
| UIO from Python | 33.5 µs | 32.0 | 35.9 | 11% | 34.5 |
| message box ping, TX done by poll | 166.9 µs | 166.3 | 167.2 | 1% | – |
| message box ping p99, poll | 194.6 µs | 193.2 | 195.2 | 1% | – |
| message box ping, TX done by write interrupt | 167.0 µs | 166.2 | 167.7 | 1% | 167.7 |
| message box ping p99, write interrupt | 195.5 µs | 192.3 | 199.6 | 4% | 199.6 |
| FreeRTOS firmware ping, poll | 192.5 µs | 188.7 | 195.1 | 3% | – |
| FreeRTOS firmware ping, write interrupt | 187.7 µs | 186.2 | 191.0 | 3% | 189.0 |

## Kernel flavors

Latest passing run of each flavor.

| Path | `rt` (#33) | `preempt` (#25) | `rt+lockdep` (#30) | `preempt+lockdep` (#26) |
|---|---:|---:|---:|---:|
| rpmsg ping round trip, vrings in DRAM (Profile 1) | 167.6 µs | 147.0 µs | 623.0 µs | 364.9 µs |
| rpmsg ping round trip, vrings in SRAM (Profile 2) | 133.7 µs | 112.8 µs | 585.4 µs | 334.9 µs |
| rpmsg ping rate, DRAM | 5,823 msg/s | 6,772 msg/s | 1,601 msg/s | 2,730 msg/s |
| rpmsg stress, SRAM, 16 in flight | 20,382 msg/s | 20,481 msg/s | 4,203 msg/s | 9,370 msg/s |
| UIO with the mailbox interrupt | 59.3 µs | 27.9 µs | 48.7 µs | 27.2 µs |
| UIO from Python | 34.5 µs | 49.8 µs | 86.6 µs | 66.2 µs |
| message box ping p99, write interrupt | 199.6 µs | 165.8 µs | 681.7 µs | 449.8 µs |

## Trends (PREEMPT_RT, passing runs)

```mermaid
xychart-beta
    title "rpmsg round trip, DRAM vrings"
    x-axis ["#1", "#2", "#3", "#4", "#7", "#10", "#11", "#12", "#17", "#18", "#19", "#20", "#22", "#24", "#27", "#28", "#29", "#33"]
    y-axis "µs" 0 --> 1459
    line [200.2, 1242.4, 189.9, 517.8, 193.9, 169.7, 167.2, 172.0, 162.7, 161.8, 165.9, 166.1, 167.5, 167.8, 166.8, 167.4, 167.2, 167.6]
```

Runs before #8 used TX done by the 1 ms poll with the old FIFO pacing; the spikes are messages that waited a full poll period.

```mermaid
xychart-beta
    title "rpmsg round trip, SRAM vrings"
    x-axis ["#10", "#11", "#12", "#17", "#18", "#19", "#20", "#22", "#24", "#27", "#28", "#29", "#33"]
    y-axis "µs" 123 --> 141
    line [133.0, 130.5, 138.2, 126.1, 130.3, 128.9, 129.7, 131.3, 130.7, 130.0, 131.3, 129.6, 133.7]
```

```mermaid
xychart-beta
    title "rpmsg stress, SRAM vrings"
    x-axis ["#10", "#11", "#12", "#17", "#18", "#19", "#20", "#22", "#24", "#27", "#28", "#29", "#33"]
    y-axis "msg/s" 17943 --> 20868
    line [18361.0, 18749.0, 20204.9, 20391.7, 20443.7, 20393.0, 20441.3, 20450.2, 20397.2, 20447.2, 20396.8, 20384.3, 20382.1]
```

```mermaid
xychart-beta
    title "UIO with the mailbox interrupt"
    x-axis ["#10", "#11", "#12", "#17", "#18", "#19", "#20", "#22", "#24", "#27", "#28", "#29", "#33"]
    y-axis "µs" 57 --> 61
    line [58.0, 59.6, 59.5, 58.8, 58.9, 59.3, 59.2, 59.4, 59.8, 60.1, 59.3, 59.1, 59.3]
```

## Phases

| Phase | Runs | What changed |
|---|---|---|
| Early drivers (10-02 to 10-03) | #1–4 | All PASS, but the rpmsg round trip swung between 190 µs and 1,242 µs (jitter up to 600 µs, 720–3,000 msg/s): with TX done by the 1 ms poll timer, a message sometimes waited a full poll period. |
| Strict tests (10-14) | #5–7 | Ping tests made strict (no pacing, timeouts and lost data fail). The source checks also flagged three rule breaks: the remoteproc driver reported TX done itself (`knows_txdone`), the FIFO pacing, and a sleeping benchmark. All fixed. |
| TX done = FIFO has room (10-15 to 10-20) | #8–20 | A kick is a doorbell, so it is done once the receiver's FIFO has room (DESIGN_DECISIONS "Message box TX completion"). Round trip ~200 → 167 µs, rate about doubled to ~6,000 msg/s, jitter 600 → ~8 µs. Stress, SRAM-vring and UIO-interrupt metrics added from #10. The Profile 3 UIO numbers changed meaning at #8 (benchmark method, `6a3eb45`, `6779369`): earlier values are not comparable. |
| v3 hardening (10-27 on) | #21– | Final v3 code: 63 KUnit cases (37 message box, 26 remoteproc), message box latency per TX-done mode (#22 on), extra-RAM test (E906 uses DSP RAM, the DRAM carveout and SRAM A3_2), PREEMPT and lockdep kernels. |

## Why runs failed

Every row must pass. Up to #27 the result counted the functional, KUnit, dmesg and history rows,
while the source "invariant" checks were only reported; since 10-29 they are rows too and fail the
sweep. Causes from the sweep output kept in the session logs:

| Run | Date | Failed rows | Cause | Fixed by |
|---|---|---|---|---|
| #5 | 10-14 | Profile 3: `ping_shm`, `ping_uio.py`, UIO suite | New strict ping checks (`deedec4`) showed the UIO path never worked: the message box bank was clock-gated under `generic-uio` and the "doorbell" went to the wrong bank (DebugLog case study 13) | UIO driver and `-uio` DTB |
| #6 | 10-14 | `run_tests.py` in Profiles 1 and 2 | Test harness: `run_ping` took the last argument instead of the script path, so the Python tools were "not installed" | `37fe2db` (#7 PASS) |
| #8 | 10-15 | Profile 1: `ping_dram`, 16 in flight | The new 16-in-flight DRAM test got a malformed reply descriptor (the single-slot protocol had two writers per flag, case study 13) | firmware DRAM SPSC rings |
| #9 | 10-15 | every Profile 1 rpmsg row | Test harness: the sweep's 45 s SSH timeout dropped `run_tests.py` but left it running on the board, restarting the E906 under the next steps | timeout reported and killed, 300 s (`6779369`) |
| #13 | 10-16 | Kernel Health (dmesg) in Profiles 1 and 2 | Stress tests overflowed the mailbox core's 20-entry queue: `Try increasing MBOX_TX_QUEUE_LEN` (no data lost, the data is in the vrings) | VirtIO kick suppression in the firmware (`8f8c07b`, case study 15) |
| #14–16 | 10-17 | not in the logs | Most likely the same `MBOX_TX_QUEUE_LEN` warnings (case study 15 is from that day; #17 passed once kick suppression was on the board) — not confirmed | `8f8c07b` |
| #21 | 10-27 | KUnit, Profile 3 | 2 KUnit cases failed under PREEMPT_RT (the TX-done handler ran in its IRQ thread, outside the test's stubs); the dmesg check flagged a KUnit case that fills the mailbox queue on purpose; Profile 3 found no `remoteproc0` | `97f6e462ba87`; dmesg check ignores `sunxi-rproc-test` |
| #23 | 10-28 | Profile 1: FreeRTOS ping and stress | The new extra-RAM step ran before the FreeRTOS pings and left the E906 on the wrong firmware | step moved after them (#24 PASS) |

No run failed because of a driver regression. Five of the ten were the tests or the harness
(#6, #9, #21's dmesg check, #23, and #5's checks finding a path that had never worked); the
others found real firmware or integration problems that were then fixed.

From #21 to #27 two source checks (TX completion, drain bound) reported FAIL on correct code: they
matched text the 10-26 refactor changed and did not count toward the result then. Fixed on 10-29
(`b44a031`), and they now fail the sweep like every other row.

## Reading the numbers

- Profile 1: rpmsg with vrings in DRAM. Profile 2: vrings in SRAM. Profile 3: userspace UIO straight to the mailbox and SRAM, no rpmsg.
- RT = PREEMPT_RT, the board's normal kernel. On PREEMPT (non-RT) the interrupt paths are faster, because RT runs interrupt handlers in threads. Lockdep costs 2–3x on every lock-heavy path, as expected.
- The range check compares each run with the median of the last 10 PASS runs of the same kernel flavor; a SLOW result fails the sweep.

## Every run

| Run | Date | Kernel | Flavor | Result | KUnit | DRAM RTT | SRAM RTT | SRAM stress | UIO IRQ |
|---:|---|---|---|---|---:|---:|---:|---:|---:|
| #33 | 2026-12-20 09:09 | `2d5b04a9ed7c` | rt | PASS | 58/58 | 167.6 | 133.7 | 20,382 | 59.3 |
| #32 | 2026-12-20 08:53 | `2d5b04a9ed7c` | rt | **FAIL** | 58/58 | 171.0 | 131.3 | 20,429 | 59.3 |
| #31 | 2026-12-20 08:47 | `2d5b04a9ed7c` | rt | **FAIL** | 58/58 | 171.4 | 135.7 | 20,434 | 66.3 |
| #30 | 2026-11-08 11:22 | `c98ae2c88913` | rt+lockdep | PASS | 60/60 | 623.0 | 585.4 | 4,203 | 48.7 |
| #29 | 2026-11-07 17:23 | `da2fdad67e0d` | rt | PASS | 60/60 | 167.2 | 129.6 | 20,384 | 59.1 |
| #28 | 2026-10-29 19:20 | `0a77050147bd` | rt | PASS | 63/63 | 167.4 | 131.3 | 20,397 | 59.3 |
| #27 | 2026-10-29 06:29 | `0a77050147bd` | rt | PASS | 63/63 | 166.8 | 130.0 | 20,447 | 60.1 |
| #26 | 2026-10-28 19:21 | `8671beca6667` | preempt+lockdep | PASS | 63/63 | 364.9 | 334.9 | 9,370 | 27.2 |
| #25 | 2026-10-28 18:50 | `8671beca6667` | preempt | PASS | 63/63 | 147.0 | 112.8 | 20,481 | 27.9 |
| #24 | 2026-10-28 17:31 | `8671beca6667` | rt | PASS | 63/63 | 167.8 | 130.7 | 20,397 | 59.8 |
| #23 | 2026-10-28 17:24 | `8671beca6667` | rt | **FAIL** | 63/63 | 168.4 | 130.0 | 20,446 | 59.5 |
| #22 | 2026-10-27 18:51 | `b19a950e320c` | rt | PASS | 61/63 | 167.5 | 131.3 | 20,450 | 59.4 |
| #21 | 2026-10-27 18:38 | `b19a950e320c` | rt | **FAIL** | 61/63 | 168.3 | 130.4 | 20,448 | – |
| #20 | 2026-10-20 21:59 | `d64ff2579e08` | rt | PASS | 54/54 | 166.1 | 129.7 | 20,441 | 59.2 |
| #19 | 2026-10-20 21:23 | `d64ff2579e08` | rt | PASS | 51/51 | 165.9 | 128.9 | 20,393 | 59.3 |
| #18 | 2026-10-17 14:43 | `82b64e947b5b` | rt | PASS | 51/51 | 161.8 | 130.3 | 20,444 | 58.9 |
| #17 | 2026-10-17 14:24 | `82b64e947b5b` | rt | PASS | 51/51 | 162.7 | 126.1 | 20,392 | 58.8 |
| #16 | 2026-10-17 13:06 | `82b64e947b5b` | rt | **FAIL** | 51/51 | 172.7 | 133.4 | 19,490 | 58.8 |
| #15 | 2026-10-17 12:33 | `82b64e947b5b` | rt | **FAIL** | 51/51 | 169.7 | 134.7 | 19,105 | 59.6 |
| #14 | 2026-10-17 11:51 | `82b64e947b5b` | rt | **FAIL** | 51/51 | 167.6 | 136.6 | 19,015 | 58.8 |
| #13 | 2026-10-16 21:01 | `82b64e947b5b` | rt | **FAIL** | 47/47 | 170.5 | 136.7 | 20,187 | 59.4 |
| #12 | 2026-10-16 20:16 | `82b64e947b5b` | rt | PASS | 47/47 | 172.0 | 138.2 | 20,205 | 59.5 |
| #11 | 2026-10-16 04:10 | `82b64e947b5b` | rt | PASS | 47/47 | 167.2 | 130.5 | 18,749 | 59.6 |
| #10 | 2026-10-15 19:13 | `71b7756b25bb` | rt | PASS | 47/47 | 169.7 | 133.0 | 18,361 | 58.0 |
| #9 | 2026-10-15 05:01 | `71b7756b25bb` | rt | **FAIL** | 47/47 | – | 133.7 | – | – |
| #8 | 2026-10-15 04:54 | `39e8db786df7` | rt | **FAIL** | 47/47 | 166.5 | 130.7 | – | – |
| #7 | 2026-10-14 21:59 | `39e8db786df7` | rt | PASS | 47/47 | 193.9 | 133.9 | – | – |
| #6 | 2026-10-14 21:56 | `39e8db786df7` | rt | **FAIL** | 47/47 | 517.1 | 134.2 | – | – |
| #5 | 2026-10-14 18:12 | `64c3c511452a` | rt | **FAIL** | 47/67 | 1,242.7 | 132.4 | – | – |
| #4 | 2026-10-03 00:04 | `b861276e3e76` | rt | PASS | 67/67 | 517.8 | 136.4 | – | – |
| #3 | 2026-10-02 23:51 | `b861276e3e76` | rt | PASS | 67/67 | 189.9 | 140.1 | – | – |
| #2 | 2026-10-02 23:46 | `b861276e3e76` | rt | PASS | 67/67 | 1,242.4 | 143.1 | – | – |
| #1 | 2026-10-02 23:38 | `b861276e3e76` | rt | PASS | 67/67 | 200.2 | 142.7 | – | – |

RTT in µs, stress in msg/s. Full per-run data: [`test_sweep_history.md`](https://github.com/tcmichals/cubie-a5e/blob/main/test_sweep_history.md).
