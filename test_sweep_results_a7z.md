# Radxa Cubie A7Z Silicon Sweep Results

- **Timestamp**: 2026-12-20 09:40:18
- **Target**: 192.168.1.11 (Linux 7.1 PREEMPT_RT)
- **Board**: Radxa Cubie A7Z (Allwinner A733)
- **Co-Processor**: XuanTie E902 RISC-V (RV32EMC @ 200 MHz, 208 KB SRAM A2)
- **Overall Status**: **FAIL**

## Overall Test Summary

| Platform | Test / Tool | Status |
| :--- | :--- | :---: |
| A7Z | KUnit: sunxi_rproc (Remoteproc Driver) (0/0 tests) | **MISSING** |
| A7Z | KUnit: sun55i_msgbox (Mailbox Driver) (0/0 tests) | **MISSING** |
| A7Z | run_tests.py (A7Z Suite) | **PASS** |
| A7Z | C++ ping_rpmsg (1000 pkts) | **PASS** |
| A7Z | C++ stress_rpmsg (100k, 16 in flight) | **PASS** |
| A7Z | Python ping_rpmsg.py (1000 pkts) | **PASS** |
| A7Z | Python monitor_trace.py | **PASS** |
| A7Z | exampleRiscv lifecycle (start/running/stop) | **PASS** |
| A7Z | Kernel Health (dmesg clean) | **PASS** |

## Detailed Quantitative Metrics

### Radxa Cubie A7A/A7Z E902 RemoteProc (SRAM A2)

- **Node Mapping**: System SRAM A2 (0x00040000, 208 KB)

| Test / Application | Status | Packets | Avg RTT | Throughput | Bandwidth | Data Integrity |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| testBasic.elf | **PASS** | 1 beats | N/A | N/A | N/A | Verified |
| testStringBinaryTrace0.elf | **PASS** | N/A | N/A | N/A | N/A | Verified |
| testCrash.elf (Autopsy) | **PASS** | N/A | 0x30000002 | N/A | N/A | Verified |
| ping_rpmsg (C++ VirtIO) | **PASS** | 1000/1000 | 103.20 µs | 9,652.5 msgs/s | 9.13 MB/s | PASS (0 errors) |
| stress_rpmsg (C++ VirtIO, 16 in flight) | **PASS** | 100000/100000 | 712.51 µs | 22,104.3 msgs/s | 20.91 MB/s | PASS (0 errors) |
| ping_rpmsg.py (Python VirtIO) | **PASS** | 1000/1000 | 80.45 µs | 11,584.5 msgs/s | 1.41 MB/s | PASS (0 errors) |

