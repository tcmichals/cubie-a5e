# Cubie Project Master Roadmap & Task Dashboard

Single authoritative task tracker for all boards, firmware, drivers, NPU work, and upstream submissions in this repository.
For historical bring-up details and deep-dive logs, see git history, [`docs/platforms/CUBIE_A7A_DEBUG_LOG.md`](docs/platforms/CUBIE_A7A_DEBUG_LOG.md), [`docs/common/NPU_ACCELERATION_GUIDE.md`](docs/common/NPU_ACCELERATION_GUIDE.md), [`docs/common/CAMERA_V4L2_GUIDE.md`](docs/common/CAMERA_V4L2_GUIDE.md), and [`upstream-remoteproc/UPSTREAM_LESSONS_LEARNED.md`](upstream-remoteproc/UPSTREAM_LESSONS_LEARNED.md).

> **Open work only** (owner, 2026-12-27): finished items were removed; read them with `git show 6fe3515:TODO.md`.

> **Rule**: Do NOT create secondary `TODO.md` or `TODO_*.md` files in subdirectories. All active tasks live here.

---

## Executive Board Status Matrix

| Board | SoC / Co-Processor | Current Verified Baseline (Linux 7.1 `PREEMPT_RT`) | Top Active Priorities |
| :--- | :--- | :--- | :--- |
| **Radxa Cubie A5E** | Allwinner A527 / T527 (`8× A55`)<br>XuanTie E906 + HiFi4 DSP + 2.0 TOPS NPU (`0x9003`) | E906 `remoteproc` + `sun55i-msgbox` (`ping_shm` `14.5 µs`, `ping_rpmsg` `141.7 µs` SRAM / `175.6 µs` DDR), 60/60 KUnit + 100% line coverage, AIC8800D80 SDIO Wi-Fi 6 (`433 Mbps`), HiFi4 DSP framework, `libteflon.so` built | **1. TOP PRIORITY (owner, 2026-12-27): stable 7.1 and a working camera** (Part I §1).<br>2. Upstream `sun55i` `remoteproc`/`msgbox` (`v4` sent `2026-12-21`; `v5/` on hold awaiting maintainer review).<br>Not a flight board (owner, 2026-12-21: heatsink) |
| **Radxa Cubie A7A** | Allwinner A733 (`2× A76 + 6× A55`)<br>XuanTie E902 + 3.0 TOPS NPU (`0x9202`) | Unified A733 `sdcard.img`, OV5647 1080p30 → `sun60i-isp` → zero-copy Cedrus H.264/H.265, USB AIC8800D80 5 GHz Wi-Fi 6, E902 `remoteproc0` in SRAM A2 (`82.5 µs` RTT, 20k/20k 0 drops), `tcmichals/mesa-cubie` NPU Gate 3b | 1. GMAC210 TX DMA watchdog board test (`iperf3`)<br>2. NPU correctness/accuracy sweep (`tcmichals/mesa-cubie`)<br>3. A733 BL31 from source + `sun50i-cpufreq-nvmem` `vfXXXX` bins |
| **Radxa Cubie A7Z v2** | Allwinner A733 (`LPDDR4/4X`, unified `cubie_a7a_defconfig` image) | Concurrent Dual 4-lane IMX214 → TDM200 + ISP 602 (`95.4–97.3 FPS`), dual closed-loop 3A, Cedrus H.264 (`62.97 FPS`) / H.265 (`72.62 FPS`), live dual 1080p30 + NPU Wi-Fi 6 demo, **NPU Gate 3c** (`MobileNetV1 3.6 ms`, `YOLOv8n INT8 25.8 ms`) | **1. Primary Flight Target**: move GPS, ICM-42688-P IMU, HMC5883L compass + **Tang FPGA** (`SPI2` dual-SPI) to A7Z v2 & E902 I/O firmware to start flying<br>2. Passive heatsink fanless thermal validation + warm-reboot verify<br>3. NPU model repeat/accuracy gate + Radxa Forum / HN post |

---

# Part I: Radxa Cubie A5E (Allwinner A527 / T527)

## 1. TOP PRIORITY: Stable 7.1 and a Working Camera
- [ ] **A5E camera on Linux 7.1 (OV5647, 2 lanes, MIPI0): no frames yet** (state 2026-12-27; continue on the other PC)
  - **Status: no camera frames on the A5E with 7.1 or with Nick's series on 7.4.** Both fail the same way, so treat it as one problem: find the cause on 7.1, then apply the fix to 7.4. The cause is not known.
  - **Fixes we have (none of them brings frames yet):**

    | Fix | Where | Tested |
    | :--- | :--- | :--- |
    | Port voltage modes were reversed on 7.1 (Andre Przywara's patch; 7.4 already has it) | `c447549916c6` on `cubie-linux-7.1` and `a5e-camera-7.1` | on the board 2026-12-29: port K is in 1.8 V mode; no frames |
    | CLDO1 back to 1.8 V in the three flight-stack overlays | `cubie-a5e` `f689b63` | checked in the merged device trees, not booted |
    | A7A camera drivers and A5E camera device tree on 7.1 | `a5e-camera-7.1` | on the board: sensor detected and streams, no frames |
    | AIC8800 Wi-Fi driver builds on 7.4 | `cubie-a5e` `c629e7b` | see the commit |
    | Nick's series + A5E OV5647 overlay on 7.4 | `a5e-camera-preview` (`03aa6a815363`) on GitHub `linux-cubie` | on the board: no frames |

    Still to fix: the lane table and the pinout document (below).
  - **Direction (owner, 2026-12-27):** stay on 7.1, use the A7A camera code, one SD card, one change at a time. Nick's 7.4 series comes after 7.1 works. "Receiver damaged" is unproven: do not treat it as the cause.
  - **Known:** the camera driver files on the A5E tree are identical to the A7A ones (`a7a_remoteproc_camera_usb`, works on A733 on receivers 0 and 1). Only the device tree, clocks, power and pins differ. On the A5E the sensor answers and streams (LED on only while streaming), the lanes idle high and toggle, CSI clock and VI power are on, but there are 0 interrupts and 0 frames, and the receiver status `0x058101f0` stays `0x00010033`.
  - **Already tried, no effect:** receiver re-init, deskew, forced termination/HS/S2P, CSI clock 100/300/400 MHz, master clocks, ISP reset/clock, port K set to 1.8 V (`0x02000380` bit 10 cleared).
  - **Compared with Nick's working board (Orange Pi 4A, T527, IMX219 on receiver 2; done 2026-12-27, by reading only):** no mistake found in the A5E camera nodes. Same supply (CLDO1 1.8 V for port K and VCC-MCSI), same power domain, same receiver settings, same wiring of the nodes. Nick's 7.4 series gives no frames on the A5E either. What differs: receiver 0 instead of 2, the sensor, this board, and a running camera master clock (tried here, no effect). Nick's code also leaves out 2a and 2b and works, so these are quick checks, not likely fixes. Step 3 is the test that decides.
  - **Decision (owner, 2026-12-27): work on 7.1 only, from a clean kernel.** One kernel (`a5e-camera-7.1`, fresh checkout and full rebuild), one Claude session (session A). Session B and Nick's 7.4 series are parked until 7.1 gives frames.
  - **Sessions** (one board, one card, so only session A uses them):
    - **Session A, 7.1 and the board:** owns the board, SD card, serial port, `bld.a5e` and `linux-a5e-camera-71`. Prompt: `Read TODO.md Part I section 1. You are session A: do steps 1 to 3 on the A5E. Stay on 7.1, one change at a time, record every result in TODO.md.`
    - **Session B, parked: Nick's series, no board:** owns its own kernel folder with Nick's 7.4 series: `git -C linux-cubie fetch origin && git -C linux-cubie worktree add ../linux-a5e-preview a5e-camera-preview`. Prompt: `Read TODO.md Part I section 1. You are session B: work on Nick's A523 camera series at the desk. Do not use the board, SD card, serial port or bld.a5e. Send nothing to Nick or a mailing list.`
      - [ ] Check Nick's receiver 0 path against the vendor code: PHY, CSI-2 port, parser and clock gates for port 0, compared with port 2.
      - [ ] List every register the vendor writes for receiver 0 that Nick's code and ours do not, as a table session A can test.
      - [ ] Check for a newer version of the series and what reviewers said.
      - [ ] Fix the lane table below on `a5e-camera-7.1` only after agreeing with session A, which has that folder.
    - Both: `git pull --ff-only` before editing `TODO.md`, commit small, push at once. One kernel build at a time.
  - **Start on the desktop** (no AI needed for the build; if `git status` lists files, sort them out before pulling):
    ```sh
    cd ~/projects/cubie/cubie-a5e && git status --short && git pull --ff-only
    git -C ../linux-cubie status --short && git -C ../linux-cubie pull --ff-only   # stays on the A7A branch
    tools/build_a5e_clean.sh --check                       # one minute, deletes nothing
    nohup tools/build_a5e_clean.sh >/dev/null 2>&1 &       # hours; deletes bld.a5e, saves the old image first
    tail -3 ../build-a5e.log                               # finished when it says BUILD OK or BUILD FAILED
    ```
    - If `--check` stops, it prints what is missing and the command to fix it. New PC: run `tools/setup_workspace.sh` first.
    - The script gets the camera kernel (`a5e-camera-7.1` in `linux-a5e-camera-71`), writes `local.mk`, builds, and checks modules, `v4l2-ctl` and the boot files. The image boots the camera device tree with Wi-Fi by default; the flight stack is a comment in `config.txt`.
    - Then write `bld.a5e/images/sdcard.img` to the card and run `sudo tools/setup_a5e_card.sh` (asks for the Wi-Fi name and password, adds this PC's SSH key).
    - Test scripts and the engineering log: `logs/a5e-camera-20261227/`. Then session A does step 1 below.
    - Bring: the A5E, camera, SD card, wall supply and USB serial adapter. The card still holds the Radxa system that did not boot.
    - Before the next A7A build: `make -C bld.a7a cubie_a7a_defconfig` (two A7Z overlays moved to `dts-overlay-a733`).
  - [ ] **Step 1. Stable base:** full clean build with `tools/build_a5e_clean.sh` (`a5e-camera-7.1`), with the pin voltage fix and the overlays at 1.8 V; boot; Wi-Fi and SSH work; `uname -r` matches `/lib/modules`; 10 minutes of full CPU and memory load on the wall supply (over 3 minutes passed on 2026-12-27; PC USB power is too weak).
  - **Result 2026-12-29 (`logs/a5e-camera-20261229/`): step 2 done, no frames.** All four receivers show fixed values whatever their pins do, and the shared PHY calibration does not behave as the manual says. The digital part of the shared PHY block responds, the analog part does not. Its supply VCC-MCSI is wired directly to CLDO1 (1.8 V according to the PMIC driver), which the flight-stack overlays set to 3.3 V from 2026-08-25 to 2026-12-27. Damage fits but is not proven. A working A7Z (A733) read the same day with the same shared settings gives the values the manual describes on both receivers, so a hardware fault on this A5E is the most likely cause; the A733 is another chip, so it is not proof. Next is step 3, or the same readings on another A5E or T527 board.
  - [ ] **Step 2. Raw frames.** Each boot, first disable the ISP link (`media-ctl -d /dev/media0 -l '"sun6i-csi-bridge":1->"sun60i-isp":0[0]'`) and set 1920x1080 `GB10`. Read receiver registers only while streaming. One test at a time:
    - [x] 2a. Pin voltage self-adaption (`0x02000384` bit 10): no change.
    - [x] 2b. Not a valid test: `0x05810004` bits 20:16 are a read-only result (T527 manual 7.1.8.2).
    - [x] 2c. CSI clock at 480 and 594 MHz: no change (the T527 has no 600 MHz source for this clock).
    - Pass: at least 300 frames at 30 fps, no CSI error counters, and a saved image that looks right. Then put the fix in the driver or device tree and repeat after a cold boot.
  - [ ] **Step 3. As soon as 2a to 2c fail (no more register guessing):** Radxa's 5.15 system **unmodified** on the same card, then the camera driver on top. Our modified image reached U-Boot only (cause unknown). Frames there: compare its registers with ours. No frames there: stop camera work until another A5E can be tried.
    - **Result 2026-12-29:** blocked. Two unmodified Radxa images (r7, b1) hang in Radxa's U-Boot after `update bootcmd`, before Linux; the 7.1 card boots on the same board. With PCIe disabled in the device trees the r7 image starts Linux 5.15, so the hang is PCIe (supply also on CLDO1; why it hangs is not known). Radxa's Linux then switched the board off: its driver enables the AXP717 LDO over-current shutdown. With that off (`pmu_over_current = <0>`) the kernel runs, but it cannot read the SD card (`mmc0: error -110`). **Board power fault:** turning the same shutdown on in 7.1 switches the board off at once, so an LDO is over current all the time (`logs/a5e-camera-20261229/`). 7.1 never turns it on and hid this. Do not judge the camera driver on this board. It is CLDO1: with CLDO1 switched off the shutdown does not trip. The 7.1 tree now turns the protection on (`regulator-over-current-protection`), so a new image switches this board off by design. Next: a replacement A5E, first boot with the new image. Open (A7A/A7Z): the AXP8191 has the same LDO over-current shutdown, REG 53H bit 2, chip default off; Allwinner's driver turns it on, our 7.1 does not. A7Z read 2026-12-29: 0x52=0xff, 0x53=0xab, so DCDC under/over-voltage and over-temperature shutdown are on, LDO over-current is off. No A733 overlay in git ever set a rail voltage. With the bit on, the A7Z ran 10 s at idle (`logs/a7z-ldo-overcurrent-20261229/`). Added to `a7a_remoteproc_camera_usb` and required by `check_rails.py`; booted on the A7Z 2026-12-29: the driver sets the bit, and both cameras, encoder, NPU and 8 busy cores ran 60 s with it on. Next: 10 s test on the A7A before its first boot, long A7Z run with the E902 and sensors. Open: `refcount_warn_saturate` in `sunxi_pmx_free` at boot (GPIO hogs freed when the pin controller probe is deferred). Owner decision 2026-12-29: the power-off stays on, also in flight.
  - [ ] **Step 4. ISP:** RAW10 in, NV12 out, using the A7A ISP work (T527 ISP is revision 601, A733 is 602; guide section 6). Then the video encoder.
  - [ ] **Step 5. Compare with Nick's series** on 7.4. Nothing is sent without the owner's go-ahead.
  - [ ] Fix the lane table: `sun55i_a523_mipi_csi2_lane_map` holds the A733 values. The T527 needs `{0,1,4,5} {4,5} {8,9,12,13} {12,13}` and has 4 receivers (vendor `combo_csi_reg.c:25-29`). Receiver 0 with 2 lanes is not affected.
  - [ ] Fix `docs/platforms/RISCV_HARDWARE_PINOUT_AND_INTERFACES.md`: header pins 19/21/23/24 are SPI1 on port B, not SPI0 on port C.
- [x] **Rail voltage check (2026-12-29):** `tools/check_rails.py` stops the A5E and A7A/A7Z image builds if an overlay raises a PMIC output; rule in `devicetree-hardware-configuration.md` section 5.
- [ ] **A5E 3.3 V on the CLDO1 rail:** the three flight-stack overlays set CLDO1 to 3.3 V, but it also feeds the camera receiver (maximum 2.16 V, A527 datasheet table 6-1). They now keep 1.8 V. Do not boot older images with those overlays; boot-test the new ones.

## 2. Other A5E Tasks
- [ ] **Upstream Linux Kernel v5 Preparation (`upstream-remoteproc/v5/`)**:
  - **On hold (owner, 2026-12-21): no v5 code changes until human maintainers review v4.** Sashiko findings are recorded only; maintainer comments set the v5 scope. Claude's check of agy's triage (2026-12-21): S8 read-back in `shutdown()` matches sun6i `41cdea157165` (reviewed by Chen-Yu, merged by Jassi); S9/S10 mostly false alarms (the handlers read the enable register under the same lock first); S11 disagree (shared resets since v2 on purpose, never asserted); S13 a real recovery bug (imx_rproc, imx_dsp_rproc and omap open the channel per run).
  - [ ] Resolve 3 owner yes/no questions (`Q1` shared PRCM `remap` vs syscon/D9; `Q2` blocking-send `-ETIME` dropped held message; `Q3` per-run vs probe/remove `mbox_chan` lifecycle across E906 restart).
  - [ ] Implement 8 planned code & KUnit fixes on `cubie-linux-7.1` (`V4-S7` active-channel check in `sun55i_msgbox_tx_irq()`; `V4-S8`/`S9`/`S10` MMIO read-back flushes in `probe()`/`shutdown()`/ISRs; `V4-S11` exclusive msgbox resets; `V4-S3` `__force` casts in `sun55i_msgbox_kunit.c`; `V4-S4`/`S5` per-test `software_node` + devm teardown order in `sunxi_rproc_kunit.c` verified under `CONFIG_DEBUG_KOBJECT_RELEASE=y`).
  - [ ] Re-run `fetch_lore_reviews.py --version v4 --msgid 20261221165702.2096171-1-tcmichals@gmail.com` as human maintainer reviews arrive on v4 before folding/exporting v5.
- [ ] **Semcode for `/kreview` (V4 `linux-v4-71` + A7A `linux-cubie` `a7a_remoteproc_camera_usb`)** — started 2026-12-19 (Claude session crashed; continued by Gemini). Status, so either tool can pick it up:
  - [ ] Index A7A: running on `linux-cubie` (verified branch `a7a_remoteproc_camera_usb`) → `linux-cubie/.semcode.db` (log `downloads/semcode-index-a7a.log`).
- [ ] **Sashiko local review (needed before v4 send)** — started 2026-12-19:
  - [ ] Patches 4-7: not done; the 2026-12-20 run hit the Claude limit with none finished (5.1M input tokens). Run one patch at a time, most important first (4/7: `cda1b0815f52~..cda1b0815f52`), in `~/projects/cubie/linux-v4-review`, with nothing else using the quota. Exit code 0 does not mean it finished: look for `Incomplete`.
  - [ ] Board test of that code (A5E image built 2026-12-20 07:45, `bld.a5e/images/sdcard.img`), then fill in the KUnit `TBD` in the cover letter.
- [ ] **Live T527 NPU Sweep (`0x9003`, `tcmichals/mesa-cubie`)** — on hold, only if someone asks for it (owner, 2026-12-16; the NPU release is A733 only):
  - Deploy `libteflon.so` on live Cubie A5E, run `testing/npu_sweep.py --host <a5e> --stages preflight,ops,models,switch,leak`, save `testing/baselines/t527.json`, and fill the `T527` column in `docs/common/NPU_ACCELERATION_GUIDE.md` §4.1.
- [ ] **Wi-Fi, Thermal/DVFS & Camera Backport — ON HOLD / DROPPED FROM FLIGHT (owner, 2026-12-21)**:
  - **Owner decision (2026-12-21)**: Cubie A5E is dropped due to lack of a good fanless heatsink; GPS, ICM-42688-P IMU, HMC5883L compass, and Tang FPGA move to **Cubie A7Z v2** (Part II §3). The A5E was reopened on 2026-12-27 for a stable 7.1 and the camera (§1), not for flight. The items below stay deferred:
  - [ ] *(deferred)* Re-test `aic8800-rfcv3` SDIO on live A5E board after the unified USB/SDIO refactor.
  - [ ] *(deferred)* **AbstractX `e906_repl_app` uses the same memory** (`src/main.cpp:96-98`, MicroPython heap at `0x00020000`, 128 KB): CPU hotplug, and so shutdown, can hang. Move the heap (SRAM A3_2 `0x07300000` or the E906 DRAM carveout). Check whether it explains the two resets of 2026-11-11.
  - [ ] *(deferred)* **AIC8800 Wi-Fi hangs system sleep (2026-12-21)**: after a suspend that another device aborts, resume of the SDIO card (`mmc1:390b`) blocks in `__mmc_claim_host()` from `mmc_sdio_resume()`, so the board hangs. Out-of-tree driver (`aic8800-rfcv3`), not v4. Until fixed, unload `aic8800_fdrv` and `aic8800_bsp` before any sleep test. A real sleep with Wi-Fi loaded was not tried.
  - [ ] *(deferred)* **A5E `eth1` (`4510000.ethernet`, dwmac-sun55i) does not survive a system sleep attempt without a cable (2026-12-20)**: after a refused `freeze`, `stmmac_resume()` fails with `Failed to reset the dma` (-110); closing the interface then warns in `phy_stop()` and shutdown hangs with the rtnl lock held, so a power cycle is needed. Not part of v4. Until fixed, take `eth1` down before any sleep test. `cubie-linux-7.1` still has `3716ef80bae8` (A733 syscfg support), which also changes the A523 path: own DMA reset, init/exit hooks, fixed `clk_csr`. The A7A branch reverted it (`09884d52edb9`) for Jerome Brunet's GMAC210 patch (`94ae4ce9a162`). Not proven to be the cause. After the v4 board test, do the same on `cubie-linux-7.1` and repeat the sleep test with and without a cable.
  - [ ] **linux-sunxi patches for `cubie-linux-7.1`** (audit 2026-12-20 against next-20261218 and Patchwork since 2026-05; apply after the v4 board test). Trial cherry-pick on `435c5deac538`:
    - Update: A523 thermal series, v7 is on the list (2026-12-04), the branch has the 2026-07 version (v5). A523 CPU CCU: v3 is the latest and is in.
    - In linux-next, applies: `f43bed1fb1dd` `f2aee33d06d5` `1002cc9d6094` (single-divider clocks), `9ef62592b80c` (PLL lock wait), `4bcba49984ff` (mux rate), `81f4ddc9f7e0` (CCU probe error), `eaf84ff67340` `6b81aa0c8a4f` (A523 GPIO interrupt), `334f7bcbdc79` `a13f7f5d14af` (pinctrl), `5e32202f532d` (mmc), `ab1150115e68` `f472919f4c06` `9096bdc8d930` `c90b6973daa3` (DMA).
    - In linux-next, needs a manual merge: `59dced16a82d` (MBUS, IOMMU and DRAM clocks). `ef56085dfd1d` (A523 pin voltage withstand) is in as `c447549916c6`, board test open (§1 step 1). `c5895eadf287` (pinctrl npins) did not apply, not looked into.
    - In linux-next, not tried: A523 CCU module aliases (2 patches), nkm 32-bit overflow.
    - Only on the list: A523 GPU clock divider and OPPs, v2 (`20260803180755.288793-1`, Juan Manuel Lopez Carrillo).
    - Finding patches: Patchwork API search (lore refuses scripted searches), then `t.mbox.gz` by message ID from lore.
  - [ ] Add A527/T527 CPUFreq OPP + thermal cooling ([`docs/common/CPUFREQ_DVFS_PLAN.md`](docs/common/CPUFREQ_DVFS_PLAN.md)).
- [ ] **Future E906 & HiFi4 Co-Processor Work**:
  - [ ] Validate dual remoteproc (`remoteproc0` E906 + `remoteproc1` HiFi4 DSP) concurrently on A5E hardware.
  - [ ] Wire `rproc_report_crash()` doorbell alert, `dev_pm_ops` suspend/resume, and multi-endpoint RPMsg stress.

---

# Part II: Radxa Cubie A7A & A7Z v2 (Allwinner A733 Unified Image)

## 1. Baseline
See the status matrix at the top.

## 2. Priority 1 — NPU Allwinner VIPLite Parity Roadmap (`tcmichals/mesa-cubie`)

* **Handoff state (2026-12-17)**: `mesa-npu` (`cubie-npu-26.1`) is pushed at `93b82d3`; target `root@192.168.1.11` (`/usr/lib/libteflon.so`) runs that build (Gate 3a kept as `/root/libteflon.so.gate3a`). Goal: close the remaining latency and op gap vs. Allwinner VIPLite `.nb` (`MobileNetV1 1.8 ms`, `YOLOv8n 12.6 ms`) and measure head-to-head CPU % on Radxa Linux 5.15 (`npu_perf_compare.py --compare`). See [`docs/common/NPU_ACCELERATION_GUIDE.md`](docs/common/NPU_ACCELERATION_GUIDE.md) §9–§10.

- [ ] Do not flip unknown descriptor bits on the board: the A7Z dropped off the network during such a scan (word 20, 2026-12-16) and needed a power cycle.
- [ ] **Solid before new features** (owner, 2026-12-16): exact check for per-channel int8 models (done); A733 only, no T527 run (owner); Mesa changes are not sent upstream by this project (owner, 2026-12-17): the branch `tcmichals/mesa-cubie` `cubie-npu-26.1` is public, anyone who wants them in Mesa can do it. The kernel NPU patches need their own review before posting.
- **NPU notes and owner decisions to keep:**
  - A 1x1 depthwise job hangs the NPU, with or without pooling.
  - The remaining CPU steps make the time depend on the core: on a Cortex-A55 InceptionV1 takes 46-50 ms instead of 13.9 and YOLOv8n 63 instead of 30.
  - Speed work stopped (owner, 2026-12-18): speed is good enough; the open speed items below are left for anyone who wants them.
  - Layer-by-layer comparison with the vendor's `.nb` files: not done here, left to Mesa developers (owner, 2026-12-18). The YOLOv5s ONNX the vendor's A733 `.nb` was built from is in Radxa's model zoo (`examples/yolov5/convert_model/yolov5s_rt.onnx`).
  - Allwinner stack on our image: not done, open-source path only (owner, 2026-12-18). Possible later: port the open `vipcore` driver (`radxa/allwinner-bsp`, `drivers/npu/aw_nna_vip/vip2/`) to 7.1 as an optional package, NPU overlay with `allwinner,npu` instead of etnaviv, closed VIPLite from a folder the user provides. Runs only ACUITY-made `.nb` files.
  - SiLU: the vendor fuses all 57 into their convolutions (NN+SP), always with per-tensor weights (both A733 YOLOv5 files). Per-channel models cannot do this, their SiLU jobs cost about 9 ms in YOLOv8n.
- [ ] Resize on the NN engine as the vendor does (2x2 convolution and depth-to-space); copy the complete job settings, no bit scans.
- [ ] Max pooling with stride 1 (9 in InceptionV1, 6.1 ms of CPU time; 3 in YOLOv8n, 1.0 ms): no vendor file does it on the NN engine. Measure the shader against the CPU step.
- [ ] Unit choice (NN, shader, CPU) for resize, max pooling and transposes, then measure again before any work on a planner for the 512 KB SRAM (owner).
- [ ] The weight cache in `~/.cache/mesa_teflon_nn` has no size limit: 14,874 files (173 MB) filled the rootfs of the A7Z. Needs a limit before a release.
- [ ] **Allwinner stack on the A7Z** (owner, 2026-12-17): so far its times are only published ones, and they differ (YOLOv8n 12.6 ms at Radxa, 70.8 FPS in Allwinner's model zoo). Stage 1 done (2026-12-17): the Radxa r6 image runs on the A7Z, YOLOv5s 20.05 ms and ResNet50 7.6 ms on the NPU, so Radxa's published 20.1 and 7.3 ms hold. Stage 2 cancelled: Allwinner's model compiler (VeriSilicon ACUITY) was not run. Its licence forbids to disassemble, decompile or reverse engineer the software, and we did not want to risk that for an open-source driver. The download was deleted unused (owner, 2026-12-17). No A733 `.nb` of MobileNet or YOLOv8n is public, so those stay published numbers. The findings of the 2026-12-16 analysis of vendor libraries were taken out of guide §9.2, which now cites only the `.nb` files and board measurements; the report and the library copies were deleted (owner, 2026-12-17).
- [ ] (open to others) YOLOv8n (25.8 ms): SiLU as 59 separate jobs (8.5 ms), 2× resize and 5×5 max pooling still on the CPU, output read (1.4 ms). Box decoding is only 0.25 ms.
- [ ] **Solid on every model (2026-12-18)**: 12,000-invoke repeat run on every model in the bench; accuracy against the float model on real photos (top-1 for the classifiers, detections for SSD and YOLOv8n, including the TV-and-chair camera scene); model switching in one process; a 30-minute run for heat. Fix the stale rows of guide §9.1 (SSD 10.7 ms, the MobileNetV1 gap reason, unchecked i.MX8MP numbers).
- [ ] (open to others) Try a YOLOv8n export with per-tensor weights: the SiLU can then be fused. Accuracy comes first (owner, 2026-12-17): compare detections of both exports with the float model on a set of real images; use it only if the loss is small.
* **Plan from here (2026-12-16)**: do in Mesa what the vendor's offline compiler does. A vendor `.nb` holds tiling, SRAM use and op placement already chosen by the compiler (guide §9.2, from the `.nb` files). Every step keeps an A/B toggle and the Gate 3b pass criteria. Gains are estimates until measured.

- [ ] **Vendor files in the public repo**: `scp.bin` and `dragonsecboot` removed 2026-12-16 (unused; still in the git history). `docs/extracted_vendor/` (schematic text, kernel config, System.map, DTS) removed 2026-12-22, also still in the history. Decide on the vendor DTS inside `logs/a7a-usb-audit-bundle-20261001/` and the vendor descriptor dumps in `logs/a733-vendor-nb-decode-20261208/`. Read the ACUITY licence before using the tool.
- [ ] **Remaining Mesa fixes (before new features)**:
  - Same audit for op sequences (shared inputs, several outputs, conv → concat → conv) and for INT8 per-channel shapes; run the audit on the T527.
  - Put back on the NPU the declined shapes real models use: non-square kernels (InceptionV3), broadcast ADD.
- [ ] **Gate 3b follow-ups (small, do first)**:
  - Separate AXI ID for kernel reads: word 27 `0x25000` on non-SP jobs, with `0x3930` = `0x0491e040` (no two-input op) or `0x04b1e040` (with ADD). Ours, `0x0493e040`, equals the vendor's lenet value. Estimate 0–10 %, low confidence.
  - Tile width ≥ 128: set word 28 bit 31 (tile width bit 7), then retest the hang.
  - Word 31 bits 13–14 are the second input's dependency field, not an SRAM flag: remove `NN_FURTHER6_SRAM` after a repeat run with ADD models shows identical output.
- [ ] **Gate 3c — Keep the Whole Model on the NPU (`etnaviv_ml_nn.c`, `etnaviv_ml_sh.c`, `etnaviv_ml.c`, `tfl_device.c`; `YOLOv8n` 15 → 1–2 submits, the largest gain)**:
  - `CONCATENATION` without a job: producers write straight into the final buffer. Check which YOLOv8n concats still copy.
  - `RESIZE_NEAREST_NEIGHBOR` 2×: one NN job (2×2 conv to 4× channels + depth-to-space, word 28 bit 29), as the vendor does.
  - `MAX_POOL_2D`: 3×3 stride 2 on the NN engine's pooling unit (vendor resnet50), `5×5 s1` (SPPF) and general `k×k` as PPU shaders; covers InceptionV1's 13 pools. Evaluate `AVERAGE_POOL_2D` `SAME` (`avgpool_2x2_s2`).
  - `STRIDED_SLICE` channel split as an address offset, PPU copy as fallback. Own design: no vendor sample has one.
- [ ] **Gate 3d — Transposes on the NN Engine + Zero-Copy Input**:
  - Move boundary `NHWC↔NCHW` transposes from the CPU to NN transpose jobs (vendor: 48 jobs in ShuffleNetV2, 30 in one yolov5s build). Estimate up to ~1 ms on MobileNetV1.
  - Teflon `dma-buf` direct input to remove the per-invoke CPU copy/sign flip (`G4`/`G5`/`G8`).
- [ ] **Gate 3e — Compiler-Style Planning (tiles, kernels per core, SRAM)**:
  - Tuner first: a debug override in Mesa for tile size, kernels per core and SRAM use per job, and a Python script that tries choices on the board, checks every output and records times. Compare with the vendor `.nb`, then put a simple rule in Mesa. Keep it inside the known safe limits.
  - Kernels per core: `32 / ceil(ceil(tile_w * tile_h / stride²) / 64)`, split evenly (matches all 175 normal convs in the vendor files). Change `calc_superblocks()` and the coefficient layout together.
  - Then larger tiles in `etna_ml_calculate_tiling_v8()`: lift the 4-row cap, widths up to 255, reshape 1×1 convs to fill 64-pixel units. Estimate 5–20 % of NPU time for both.
  - Keep intermediate tensors in VIP SRAM (vendor: 35 of 69 yolov5s jobs). First check that GPU address `0x400000` works as a tensor address under etnaviv's MMU, then one producer + one consumer, then a planner. Estimate 10–25 % MobileNetV1, 5–10 % YOLO.
  - Safe overlap of consecutive `NN+SP` jobs (own SP program per job, `sp_start += 7`).
- [ ] **Head-to-Head Vendor 5.15 Capture & Upstream Prep**:
  - Capture matching Radxa 5.15 VIPLite `.nb` latency + CPU % via `tools/npu_perf_compare.py --compare`.
  - Test `linux-cubie` `deefe70613fd` (`etnaviv_gpu_hw_resume()` non-Cedrus `sync_state` fix) on live board (`CEDRUS=m` + `--repeat 3`).
  - Fix `etnaviv.ko` `rmmod`/`insmod` `PD_NPU` re-probe (`GC0 rev 0`), replace raw hex NN/initcmd writes with named `state.xml` definitions, shrink `hwdb` + add C++ layer unit tests (no upstream Mesa series, owner 2026-12-17).

## 3. Priority 2 — Board & Kernel Bring-Up (A7A / A7Z v2)

- [ ] **Quadcopter Flight Stack on Cubie A7Z v2 + Tang FPGA (confirmed sole flight target, owner 2026-12-21; A5E dropped due to heatsink)**:
  - **Architecture**: camera video H.265-encoded to SD card, flight software on an isolated Cortex-A76, deterministic sensor/FPGA I/O firmware on the E902 (RV32EMC, 200 MHz), Sipeed Tang FPGA (Tang Primer 25K) handling DShot/PWM/RC hard real-time I/O, large passive heatsink and **no fan**.
  - [ ] **Heat test (passive heatsink, no fan)**: worst case (8 cores busy) started 2026-12-20; repeat with the flight mix: camera + H.265 encoder + SD writes, one A76 busy, E902 running. Pass: below the 70 °C trip after 30 minutes.
  - [ ] **Move GPS, ICM-42688-P IMU, HMC5883L compass & Tang FPGA to A7Z v2 40-pin header** ([`docs/platforms/CUBIE_A7Z_PLATFORM_GUIDE.md`](docs/platforms/CUBIE_A7Z_PLATFORM_GUIDE.md) "E902 I/O plan"; PMIC owns `r_i2c0` on `PL0`/`PL1`, heartbeat LED owns `PM2` so E902 never writes Port L/M data regs):
    - **ICM-42688-P IMU (`WHO_AM_I = 0x47`)**: `S_SPI0` (`0x07092000`, E902 IRQ 38, full duplex) on header pins 22 (`PL5` CLK), 13 (`PL6` MOSI), 15 (`PL7` MISO) + GPIO CS `PB4` (pin 36, **not `PM3`**) + data-ready `PM3` (pin 33, edge interrupt). **Answers `0x47` from the E902 (2026-12-23) after the owner corrected the CS and MISO/MOSI wires; before that every register read 00.** `inav_e902` samples at 1008.9 Hz by data-ready interrupt, 25224 samples without a gap, gravity 1.018 g (AbstractX session, 2026-12-23). Data-ready needs `PM_INT_DEB` (`0x07025238`) bit 0 set (24 MHz sampling), the firmware does it: the pulse is about 7 us and the reset value samples at 32 kHz. Open: one power-up read `ff` with SDO undriven; rule out a loose connector.
    - **Tang FPGA (dual-SPI link, DShot/PWM/RC)**: `SPI2` (`PB0` CS0 pin 7, `PB1` CLK pin 11, `PB2` MOSI pin 29, `PB3` MISO pin 31; dual mode via `SPI_BCC` bit 28 half-duplex) + complete Gowin Tang FPGA bitstream & framing handshake.
    - **HMC5883L Compass (`0x1e`) / Baro**: `TWI7` (`PJ23` SDA pin 3, `PJ22` SCK pin 5, the standard I2C pins; wired by the owner 2026-12-22), driven by the E902.
    - **GPS Puck (9600 baud UART)**: `UART4` (`PJ24` TX pin 16 -> GPS RX, `PJ25` RX pin 18 <- GPS TX), driven by the E902 (owner, 2026-12-22). **Wires swapped 2026-12-23 (TX and RX were crossed): the E902 receives about 500 bytes/s with DMA.** Board to GPS works too: the receiver answers as u-blox 8. `inav_e902` sets it up and gets 8 samples/s: 1138 samples, 0 lost, with the IMU at 1 kHz at the same time (2026-12-23).
    - [ ] **GPS UART by DMA on the E902** (owner, 2026-12-22: all serial uses DMA, as on the E906): AbstractX `[SPEC-E902-HAL-04]` written and host-tested (DMAC0 channels 8-15, start-up test copy per channel, interrupt fallback); overlay lists `dma-bus`, `dma-mbus`, `dma`. Kernel part committed and pushed 2026-12-22 (`b04d70156291` on `a7a_remoteproc_camera_usb`). The A7A image of 2026-12-22 13:44 has the overlay and this kernel commit (checked 2026-12-23: the driver source matches, `dma-bus`/`dma-mbus` are in `Image`); booted 2026-12-23: both DMA clocks on and `gps dma=1`. GPS wires swapped 2026-12-23. **Board result 2026-12-23 (AbstractX session): the A733 DMAC writes UART data to SRAM only in full 64-byte packages, so short u-blox answers arrive too late; AbstractX `846cb35` receives UART4 by interrupt on this chip.** The overlay keeps the DMA clocks (`set_dma(true)` uses them). Open: the owner confirms interrupts instead of DMA for the A7Z GPS; then a 10-minute run without lost bytes.
    - [ ] **AbstractX on the E902** (owner, 2026-12-22): target `allwinner_e902` written in the AbstractX repo; shares the E906 sources, interrupt driven, dual SPI on SPI2, SRAM only (128 KB firmware, 64 KB RPMsg pool). Host-tested, `gps_imu_app` is 112 KB. Open, on the A7Z: run `e902_bringup_app` first (it prints WHO_AM_I, compass address, FPGA bytes, GPS bytes and the count of every interrupt line), check `hal::drdy_rearms()` stays 0 and about 200000 kcycles per second (that proves the 26 MHz `mtime` clock, which needs kernel `fc847b8995a6` and the overlay clock `timer`), then `gps_imu_app`; time the soft-float fusion.
    - **E902 Firmware & Kernel Glue**: add A733 SPI + I2C HAL drivers (`firmware/common/hal/` is currently T527-only), E902 CLIC dispatcher, A7Z flight DT overlay (holding clocks/resets/pinctrl via `sunxi_rproc` without Linux binding to those controllers), and run the 10-minute 3-bus concurrent bench test before flight integration.
- [ ] **A7Z CPU governor for the flight image** (AbstractX session, 2026-12-23): `schedutil` causes 1 to 2 ms stalls (core voltage writes over I2C at each speed change); `performance` removes them (E902 worst arrival 2.2 ms -> 0.17 ms). **`schedutil` stays the default** (owner's answer to the AbstractX session, 2026-12-23: temperature has to be supported). Open: get rid of the stalls some other way, e.g. fewer speed changes or a limited frequency range, with the temperature measured. Later the same day: with `schedutil` and an idle system, Linux reading the IMU at 4 kHz lost 2,479 of 16,000 samples, with `performance` 0; the AbstractX session reports the owner now wants the CPU speed fixed if samples are lost. Owner to confirm directly before the image changes.
- [ ] **A7Z hung during the Linux IMU runs** (2026-12-23, `cubie-a7z-sensors-linux`, two SCHED_FIFO 80 readers on CPU 7 and load on all cores): no ping, no console text, Enter echoed once but no login prompt, SysRq `w`/`l`/`m` printed nothing. The serial log shows `imu_latency` (SCHED_FIFO 80) spinning in user space on CPU 7 from about 350 s uptime, with RCU stall reports every 63 s; the AbstractX session found the cause in its test program (a spin lock whose holder waits for the same core) and is fixing it. Not a kernel or image fault. SysRq over serial had no effect. For the next debug kernel: `CONFIG_FTRACE` (sched, irq), `SOFTLOCKUP_DETECTOR` and `DETECT_HUNG_TASK`.
- [ ] **A7Z `cubie-a7z-sensors-linux`: first SPI read after a pause returns 00, then 47** (seen several times, 2026-12-23): check `spi-sun6i` runtime suspend against the wiring.
- [ ] **A7Z v2 Warm `reboot` Verification & Radxa Forum Post**: Flash clean-room `bld.a7a/images/sdcard.img`, verify plain `reboot` + `testing/test_a7z_validation.py` 8/8 PASS on silicon, and post mainline A7Z v2 results to `forum.radxa.com`.
- [ ] **Ethernet GMAC210 TX DMA Watchdog Fix (`eth0` on A7A)**: replaced our own glue change with Jerome Brunet's upstream series "net: stmmac: Add support for Allwinner A733 GMAC210" (net-next v2, 2026-09-10, tested by him on a Cubie A7A: per-DMA-channel interrupts, glue reset order, PTP clock and AHB reset, 900 ps TX delay, EEE off). In `linux-cubie` 2026-12-18: revert `09884d52edb9`, patches `38789ec55e74` `94ae4ce9a162`, DT `577761c2ffa9`; builds with W=1, `dtbs_check` and `checkpatch --strict` clean. Open: board test on the A7A (`iperf3` both ways, zero `NETDEV WATCHDOG`). Review points on v2 (a v3 is likely): the glue registers are written before the AHB reset is released and the MBUS clock is on (works if the boot loader left them on); no resume callback. Take v3 when it is posted.
- [ ] **A733 BL31 from Source**: Build from `dlan17/trusted-firmware-a` (`A733` branch) with `SUNXI_BL31_IN_DRAM=1` (keep BL31 out of E902 SRAM A2, verify boot/reboot/rails/E902), commit audited fixes cleanly, integrate into `cubie_a7a_defconfig`.
- [ ] **SoC Features & Peripherals**:
  - Add `sun50i-cpufreq-nvmem` multi-bin (`vfXXXX`) OPP selection + GPU/NPU thermal/power-domain stress.
  - Enable PCIe Gen 3 (1-lane FPC `0x06000000`, Cadence combo PHY1 `0x06c02000`) on A7Z v2 and benchmark NVMe + LPDDR4X vs. LPDDR5 under heatsink.
  - Add optional `boot.cmd` 4 GB DRAM-aliasing check (Radxa `vehoelite` Issue #2).
  - Verify `e902` DDR vs. SRAM coherency behavior (NSI/CPUS bridge) if DDR code/buffers are needed beyond 128 KB SRAM A2.

- [ ] **After v4, small fixes for core code found by the v4 tests** (offer separately, ask the owner first):
  - `rproc_add()`: `put_device()` when `device_add()` fails drops the caller's reference (use after free; every driver).
  - `rpmsg_eptdev_poll()`: checks `eptdev->ept` before taking `ept_lock`, so unbind during poll hits the `WARN_ON(!ept)` in `rpmsg_poll()`.
  - `virtio_rpmsg_bus.c` `get_a_tx_buf()`: takes a mutex inside a wait condition (`__might_sleep` warning).

## 4. Priority 3 — Upstream Camera/Wi-Fi & Articles
- [ ] **Send A733 thermal sensor support upstream** (owner, 2026-12-20), after remoteproc v4 and on top of Mikhail Kalashnikov's A523 THS series (v7, 2026-12-04, not merged): `42a3961e03ce` (binding, SID) and `41043596d66e` (driver) on `a7a_remoteproc_camera_usb`. Same `sun8i_thermal.c` and register layout, own conversion and calibration. Nobody else has posted A733 THS (Patchwork search 2026-12-20).
- [ ] **Waiting on vendor license clarification (updated 2026-12-21)**: inquiry sent 2026-12-18 and acknowledged 2026-12-21 (referred to Allwinner community/DevRel; follow up in early Jan 2027 if still open). Open questions: (1) license terms for using and redistributing `npu-runtime` (`vpm_run`, `libVIPlite`/`libNBGlinker`) on a mainline kernel (no `vipcore` port or redistribution until answered in writing); (2) A733 `.nb` builds of MobileNetV1/V2 and YOLOv8n; (3) ISP 602 tuning-header license and register documentation (`radxa/allwinner-isp6xx` issue #2, opened 2026-12-10).
- [ ] **`sun60i-isp` / CSI / VE Upstream Prep (`linux-media`)**: Coordinate base A523 CSI / MIPI-CSI2 / D-PHY authorship and `Signed-off-by` with `@nickslkr` (`tcmichals/cubie-a5e#4`, `nickslkr/orangepi-4a-imx219`, imported in `bf888f8962eb`) before `linux-media` / `linux-phy` submission; add runtime PM callbacks, `remove()` lifetime, drop `tdm_offline`/`two_data` module params, DT bindings for CSI/MIPI-CSI2/D-PHY/VE, `v4l2-isp` extensible params, `FRAME_LOST` ISP reset recovery, and `camera_sweep.py` color-chart/PSNR regression baseline (including live A7A `ov5647` `npu-v4l2-dmabuf-test` + `python3-tflite-runtime`).
- [ ] **USB & `aic8800-rfcv3` Cleanliness**: Fetch `[PATCH wireless-next v5 0/4]` (`aic8800`), rebase USB+SDIO support and fix heavy-SSH `usb_busrx_thread` crash; audit A733 `phy-sun60i-usb2.c` against mainline `linux-sunxi` patches.
- [ ] **Hacker News article (owner, 2026-12-18)**: after the NPU correctness round, and depending on Radxa's reply to the 2026-12-18 email. The A733 from start to end (boot, power, E902, cameras, ISP, encoder, NPU) ending with a small live demo; lively but with real numbers and limits; posted on a personal blog or the repo; README ready for visitors. The unpushed `part10` draft has material.

---

## 5. Questions for Allwinner (ask when they contact us about the ISP or anything else; owner, 2026-12-22)
- [ ] **A733 E902 reads old data from DRAM.** When Linux (Arm) and the E902 use DRAM at the same time, the E902 sometimes reads a newer value and then an older one: 7 backwards reads and 16 mismatches in about 100,000 loops at `0x4E008000`, also with the two sides on separate 4 KB pages. E902 code run from DRAM (`0x4E010000`) hung after 52,737 loops. SRAM A2 passes 100,000 of 100,000, and so does DRAM used by the E902 alone.
  - Ruled out: caches (the E902 has no data cache, `mhcr` was 0; Linux side `no-map`, `O_SYNC`, `dsb sy`), `RISCV_24M_CLK_REG` (`0x07010210`), `ahbs-auto-clk` (`0x0701033c`).
  - Ask: is there a read buffer or prefetch between the E902 AHB and DRAM (`P2P_ASYNC` bridge, NSI port 11), how is it turned off or drained, is this a known erratum, does the vendor E902 firmware (`arisc`, `sun60iw2p1`) keep its code and messages out of DRAM on purpose, and is running code from DRAM through `0x80000000` with `E902_DDR_REMAP_REG` the supported way?
  - Data: `docs/platforms/ALLWINNER_HETEROGENEOUS_RISCV_REFERENCE.md` §13.7. Not blocking: firmware and RPMsg are in SRAM A2.
- [ ] **ISP 602**: collect the open points from `docs/common/CAMERA_V4L2_GUIDE.md` here before replying.
