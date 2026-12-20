# Silicon Sweep Performance History & Regression Tracking

- **Total Recorded Runs**: 33
- **Latest Run**: Run #33 (2026-12-20 09:09:46)
- **Kernel Commit**: `2d5b04a9ed7c` | **Firmware/Tools Commit**: `664d6f6`
- **Latest Overall Status**: **PASS**

## Engineering Invariants & Code Hygiene Audit

| Subsystem Invariant | Formal Design Rule | Component | Status |
| :--- | :--- | :--- | :---: |
| **RemoteProc VirtIO Doorbell Contract** | `priv->cl.knows_txdone = false, no mbox_client_txdone() (controller paces TX)` | `drivers/remoteproc/sunxi_rproc.c` | **PASS** |
| **Mailbox TX Completion** | `TX done by write IRQ only: txdone_irq set, no last_tx_done, send_data() arms the IRQ under the lock` | `drivers/mailbox/sun55i-msgbox.c` | **PASS** |
| **Zero-Sleep Benchmark Protocol** | `ping_rpmsg: blocking write, inotify for the node, no sleeps except optional -D (default 0)` | `apps/testPingRpmsg/linux/ping_rpmsg.cpp` | **PASS** |
| **PREEMPT_RT Hardirq Execution Bound** | `sun55i_msgbox_irq drain loop strictly bounded to FIFO_MAX` | `drivers/mailbox/sun55i-msgbox.c` | **PASS** |

### 🟢 Performance is Statistically Invariant & Stable

## Range Check Against the Last 10 Passing Runs

SLOW fails the sweep; FAST is reported only; NEW has fewer than 3 earlier runs.

| Metric | Current | Median | Range | Runs | Verdict |
| :--- | ---: | ---: | :---: | :---: | :---: |
| mbx_isr_freertos_p99_us | 226.58 | 220.29 | 198.26 .. 242.32 | 5 | **OK** |
| mbx_isr_freertos_rate_msgs_s | 5270.20 | 5308.90 | 4778.01 .. 5839.79 | 5 | **OK** |
| mbx_isr_freertos_rtt_us | 189.05 | 187.64 | 168.87 .. 206.40 | 5 | **OK** |
| mbx_isr_ping_p99_us | 199.58 | 195.00 | 175.50 .. 214.50 | 5 | **OK** |
| mbx_isr_ping_rate_msgs_s | 5940.10 | 5965.40 | 5368.86 .. 6561.94 | 5 | **OK** |
| mbx_isr_ping_rtt_us | 167.69 | 166.95 | 150.26 .. 183.65 | 5 | **OK** |
| mbx_isr_stress_rate_msgs_s | 11570.90 | 11568.60 | 10411.74 .. 12725.46 | 5 | **OK** |
| p1_dram_rtt_us | 192.12 | 192.87 | 173.58 .. 212.16 | 10 | **OK** |
| p1_dram_w16_rate_msgs_s | 5130.50 | 5108.10 | 4597.29 .. 5618.91 | 10 | **OK** |
| p1_rpmsg_jitter_us | 9.93 | 9.47 | 0.00 .. 18.95 | 10 | **OK** |
| p1_rpmsg_rate_msgs_s | 5822.80 | 5959.35 | 5363.41 .. 6555.29 | 10 | **OK** |
| p1_rpmsg_rtt_us | 167.62 | 166.99 | 150.29 .. 183.69 | 10 | **OK** |
| p1_stress_rate_msgs_s | 11571.00 | 11544.35 | 10389.91 .. 12698.78 | 10 | **OK** |
| p2_rpmsg_rate_msgs_s | 7252.40 | 7638.95 | 6875.06 .. 8402.84 | 10 | **OK** |
| p2_rpmsg_rtt_us | 133.74 | 130.15 | 117.13 .. 143.16 | 10 | **OK** |
| p2_stress_rate_msgs_s | 20382.10 | 20397.00 | 18357.30 .. 22436.70 | 10 | **OK** |
| p3_shm_bandwidth_mb_s | 8.98 | 8.77 | 7.89 .. 9.65 | 10 | **OK** |
| p3_shm_rate_msgs_s | 9190.90 | 8982.20 | 8083.98 .. 9880.42 | 10 | **OK** |
| p3_shm_rtt_us | 13.60 | 13.81 | 11.81 .. 15.81 | 10 | **OK** |
| p3_uio_irq_rtt_us | 59.28 | 59.32 | 53.39 .. 65.25 | 10 | **OK** |
| p3_uio_py_rate_msgs_s | 163.70 | 160.00 | 120.00 .. 200.00 | 10 | **OK** |
| p3_uio_py_rtt_us | 34.50 | 32.56 | 24.42 .. 40.70 | 10 | **OK** |

## Comparison Against Preceding Run

| Metric | Previous Run | Current Run | Delta | Statistical Assessment |
| :--- | :---: | :---: | :---: | :---: |
| KUnit In-Kernel Tests (Passed) | 58 tests | 58 tests | `+0 tests` | 🟢 Invariant (100% Pass) |
| Profile 1 C++ Rpmsg RTT | 170.98 µs | 167.62 µs | `-3.37 µs (-2.0%)` | 🟢 Invariant (Within Normal Jitter Band) |
| Profile 1 C++ Rpmsg Jitter | 10.19 µs | 9.93 µs | `-0.26 µs (-2.5%)` | 🟢 Invariant (Within Normal Jitter Band) |
| Profile 1 C++ Rpmsg Rate | 5707.90 msgs/s | 5822.80 msgs/s | `+114.90 msgs/s (+2.0%)` | 🟢 Invariant (Within Normal Jitter Band) |
| Profile 2 C++ Rpmsg RTT | 131.29 µs | 133.74 µs | `+2.45 µs (+1.9%)` | 🟢 Invariant (Within Normal Jitter Band) |
| Profile 3 C++ UIO Direct SRAM RTT | 13.54 µs | 13.60 µs | `+0.06 µs (+0.4%)` | 🟢 Invariant (Within Normal Jitter Band) |
| Profile 3 C++ UIO Throughput | 9010.00 msgs/s | 9190.90 msgs/s | `+180.90 msgs/s (+2.0%)` | 🟢 Invariant (Within Normal Jitter Band) |
| Profile 3 C++ UIO Bandwidth | 8.80 MB/s | 8.98 MB/s | `+0.18 MB/s (+2.0%)` | 🟢 Invariant (Within Normal Jitter Band) |
| Profile 3 Python UIO RTT | 34.02 µs | 34.50 µs | `+0.48 µs (+1.4%)` | 🟢 Invariant (Within Normal Jitter Band) |

## Every Run Against the Passing Runs Before It

SLOW: slower or lower rate than the band (fails the sweep since the check was added); FAST: better than the band.

| Run | Date | Kernel | Flavor | Status | In range | Out of range (value vs median of last 10 PASS) |
| ---: | :--- | :--- | :--- | :---: | ---: | :--- |
| #1 | 2026-10-02 23:38 | `b861276e3e76` | rt | PASS | 0/0 | - |
| #2 | 2026-10-02 23:46 | `b861276e3e76` | rt | PASS | 0/0 | - |
| #3 | 2026-10-02 23:51 | `b861276e3e76` | rt | PASS | 0/0 | - |
| #4 | 2026-10-03 00:04 | `b861276e3e76` | rt | PASS | 2/2 | - |
| #5 | 2026-10-14 18:12 | `64c3c511452a` | rt | FAIL | 2/2 | - |
| #6 | 2026-10-14 21:56 | `39e8db786df7` | rt | FAIL | 2/2 | - |
| #7 | 2026-10-14 21:59 | `39e8db786df7` | rt | PASS | 2/2 | - |
| #8 | 2026-10-15 04:54 | `39e8db786df7` | rt | FAIL | 1/1 | - |
| #9 | 2026-10-15 05:01 | `71b7756b25bb` | rt | FAIL | 1/1 | - |
| #10 | 2026-10-15 19:13 | `71b7756b25bb` | rt | PASS | 2/2 | - |
| #11 | 2026-10-16 04:10 | `82b64e947b5b` | rt | PASS | 2/2 | - |
| #12 | 2026-10-16 20:16 | `82b64e947b5b` | rt | PASS | 2/2 | - |
| #13 | 2026-10-16 21:01 | `82b64e947b5b` | rt | FAIL | 15/15 | - |
| #14 | 2026-10-17 11:51 | `82b64e947b5b` | rt | FAIL | 15/15 | - |
| #15 | 2026-10-17 12:33 | `82b64e947b5b` | rt | FAIL | 15/15 | - |
| #16 | 2026-10-17 13:06 | `82b64e947b5b` | rt | FAIL | 15/15 | - |
| #17 | 2026-10-17 14:24 | `82b64e947b5b` | rt | PASS | 15/15 | - |
| #18 | 2026-10-17 14:43 | `82b64e947b5b` | rt | PASS | 15/15 | - |
| #19 | 2026-10-20 21:23 | `d64ff2579e08` | rt | PASS | 15/15 | - |
| #20 | 2026-10-20 21:59 | `d64ff2579e08` | rt | PASS | 15/15 | - |
| #21 | 2026-10-27 18:38 | `b19a950e320c` | rt | FAIL | 9/9 | - |
| #22 | 2026-10-27 18:51 | `b19a950e320c` | rt | PASS | 15/15 | - |
| #23 | 2026-10-28 17:24 | `8671beca6667` | rt | FAIL | 15/15 | - |
| #24 | 2026-10-28 17:31 | `8671beca6667` | rt | PASS | 15/15 | - |
| #25 | 2026-10-28 18:50 | `8671beca6667` | preempt | PASS | 0/0 | - |
| #26 | 2026-10-28 19:21 | `8671beca6667` | preempt+lockdep | PASS | 0/0 | - |
| #27 | 2026-10-29 06:29 | `0a77050147bd` | rt | PASS | 15/15 | - |
| #28 | 2026-10-29 19:20 | `0a77050147bd` | rt | PASS | 29/29 | - |
| #29 | 2026-11-07 17:23 | `da2fdad67e0d` | rt | PASS | 22/22 | - |
| #30 | 2026-11-08 11:22 | `c98ae2c88913` | rt+lockdep | PASS | 0/0 | - |
| #31 | 2026-12-20 08:47 | `2d5b04a9ed7c` | rt | FAIL | 21/22 | p3_uio_irq_rtt_us 66.3 vs 59.3 (SLOW) |
| #32 | 2026-12-20 08:53 | `2d5b04a9ed7c` | rt | FAIL | 22/22 | - |
| #33 | 2026-12-20 09:09 | `2d5b04a9ed7c` | rt | PASS | 22/22 | - |

## Historical Runs Timeline

| Run # | Timestamp | Kernel | Tools | Status | KUnit | P1 Rpmsg RTT | P3 UIO RTT | P3 UIO Rate |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| #33 | 2026-12-20 09:09:46 | `2d5b04a9ed7c` | `664d6f6` | **PASS** | 58/58 | 167.62 µs | 13.60 µs | 9,191/s |
| #32 | 2026-12-20 08:53:50 | `2d5b04a9ed7c` | `664d6f6` | **FAIL** | 58/58 | 170.98 µs | 13.54 µs | 9,010/s |
| #31 | 2026-12-20 08:47:02 | `2d5b04a9ed7c` | `664d6f6` | **FAIL** | 58/58 | 171.38 µs | 14.48 µs | 8,990/s |
| #30 | 2026-11-08 11:22:16 | `c98ae2c88913` | `9283479` | **PASS** | 60/60 | 623.04 µs | 13.86 µs | 8,497/s |
| #29 | 2026-11-07 17:23:22 | `da2fdad67e0d` | `89bf219` | **PASS** | 60/60 | 167.20 µs | 13.89 µs | 8,982/s |
| #28 | 2026-10-29 19:20:54 | `0a77050147bd` | `a31e437` | **PASS** | 63/63 | 167.39 µs | 13.57 µs | 8,793/s |
| #27 | 2026-10-29 06:29:10 | `0a77050147bd` | `15a83d5` | **PASS** | 63/63 | 166.78 µs | 13.59 µs | 8,984/s |
| #26 | 2026-10-28 19:21:13 | `8671beca6667` | `e9b5795` | **PASS** | 63/63 | 364.94 µs | 14.20 µs | 8,415/s |
| #25 | 2026-10-28 18:50:14 | `8671beca6667` | `d740139` | **PASS** | 63/63 | 146.97 µs | 14.12 µs | 8,990/s |
| #24 | 2026-10-28 17:31:20 | `8671beca6667` | `3d9ad94` | **PASS** | 63/63 | 167.77 µs | 13.91 µs | 8,982/s |
| #23 | 2026-10-28 17:24:22 | `8671beca6667` | `3d9ad94` | **FAIL** | 63/63 | 168.39 µs | 13.64 µs | 8,987/s |
| #22 | 2026-10-27 18:51:35 | `b19a950e320c` | `bf729e7` | **PASS** | 61/63 | 167.52 µs | 13.73 µs | 8,795/s |
| #21 | 2026-10-27 18:38:08 | `b19a950e320c` | `bf729e7` | **FAIL** | 61/63 | 168.29 µs | N/A | N/A |
| #20 | 2026-10-20 21:59:02 | `d64ff2579e08` | `28eb1ce` | **PASS** | 54/54 | 166.14 µs | 13.71 µs | 8,988/s |
| #19 | 2026-10-20 21:23:31 | `d64ff2579e08` | `28eb1ce` | **PASS** | 51/51 | 165.90 µs | 13.93 µs | 8,981/s |
| #18 | 2026-10-17 14:43:43 | `82b64e947b5b` | `eb598cb` | **PASS** | 51/51 | 161.84 µs | 14.08 µs | 8,985/s |
| #17 | 2026-10-17 14:24:05 | `82b64e947b5b` | `eb598cb` | **PASS** | 51/51 | 162.71 µs | 13.69 µs | 8,789/s |
| #16 | 2026-10-17 13:06:22 | `82b64e947b5b` | `eb598cb` | **FAIL** | 51/51 | 172.69 µs | 13.74 µs | 8,973/s |
| #15 | 2026-10-17 12:33:23 | `82b64e947b5b` | `eb598cb` | **FAIL** | 51/51 | 169.68 µs | 14.45 µs | 8,985/s |
| #14 | 2026-10-17 11:51:49 | `82b64e947b5b` | `eb598cb` | **FAIL** | 51/51 | 167.59 µs | 14.35 µs | 8,986/s |

