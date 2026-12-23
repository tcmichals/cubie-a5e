# Cubie Project Master Roadmap & Task Dashboard

Single authoritative task tracker for all boards, firmware, drivers, NPU work, and upstream submissions in this repository.
For historical bring-up details and deep-dive logs, see git history, [`docs/platforms/CUBIE_A7A_DEBUG_LOG.md`](docs/platforms/CUBIE_A7A_DEBUG_LOG.md), [`docs/common/NPU_ACCELERATION_GUIDE.md`](docs/common/NPU_ACCELERATION_GUIDE.md), [`docs/common/CAMERA_V4L2_GUIDE.md`](docs/common/CAMERA_V4L2_GUIDE.md), and [`upstream-remoteproc/UPSTREAM_LESSONS_LEARNED.md`](upstream-remoteproc/UPSTREAM_LESSONS_LEARNED.md).

> **Rule**: Do NOT create secondary `TODO.md` or `TODO_*.md` files in subdirectories. All active tasks live here.

---

## Executive Board Status Matrix

| Board | SoC / Co-Processor | Current Verified Baseline (Linux 7.1 `PREEMPT_RT`) | Top Active Priorities |
| :--- | :--- | :--- | :--- |
| **Radxa Cubie A5E** | Allwinner A527 / T527 (`8× A55`)<br>XuanTie E906 + HiFi4 DSP + 2.0 TOPS NPU (`0x9003`) | E906 `remoteproc` + `sun55i-msgbox` (`ping_shm` `14.5 µs`, `ping_rpmsg` `141.7 µs` SRAM / `175.6 µs` DDR), 60/60 KUnit + 100% line coverage, AIC8800D80 SDIO Wi-Fi 6 (`433 Mbps`), HiFi4 DSP framework, `libteflon.so` built | **Dropped from flight (owner, 2026-12-21 — inadequate fanless heatsink)**.<br>Only active scope: upstream `sun55i` `remoteproc`/`msgbox` (`v4` sent `2026-12-21`; `v5/` on hold awaiting maintainer review) |
| **Radxa Cubie A7A** | Allwinner A733 (`2× A76 + 6× A55`)<br>XuanTie E902 + 3.0 TOPS NPU (`0x9202`) | Unified A733 `sdcard.img`, OV5647 1080p30 → `sun60i-isp` → zero-copy Cedrus H.264/H.265, USB AIC8800D80 5 GHz Wi-Fi 6, E902 `remoteproc0` in SRAM A2 (`82.5 µs` RTT, 20k/20k 0 drops), `tcmichals/mesa-cubie` NPU Gate 3b | 1. GMAC210 TX DMA watchdog board test (`iperf3`)<br>2. NPU correctness/accuracy sweep (`tcmichals/mesa-cubie`)<br>3. A733 BL31 from source + `sun50i-cpufreq-nvmem` `vfXXXX` bins |
| **Radxa Cubie A7Z v2** | Allwinner A733 (`LPDDR4/4X`, unified `cubie_a7a_defconfig` image) | Concurrent Dual 4-lane IMX214 → TDM200 + ISP 602 (`95.4–97.3 FPS`), dual closed-loop 3A, Cedrus H.264 (`62.97 FPS`) / H.265 (`72.62 FPS`), live dual 1080p30 + NPU Wi-Fi 6 demo, **NPU Gate 3c** (`MobileNetV1 3.6 ms`, `YOLOv8n INT8 25.8 ms`) | **1. Primary Flight Target**: move GPS, ICM-42688-P IMU, HMC5883L compass + **Tang FPGA** (`SPI2` dual-SPI) to A7Z v2 & E902 I/O firmware to start flying<br>2. Passive heatsink fanless thermal validation + warm-reboot verify<br>3. NPU model repeat/accuracy gate + Radxa Forum / HN post |

---

# Part I: Radxa Cubie A5E (Allwinner A527 / T527)

## 1. Verified Silicon Milestones
- [x] **XuanTie E906 RemoteProc & `sun55i-msgbox`**: Direct SRAM UIO (`14.3–14.5 µs` avg RTT), pure SRAM VirtIO RPMsg (`141.7 µs` RTT), DRAM VirtIO RPMsg (`175.6 µs` RTT), `testCrash` (`0xDEADF00D`), IRQ-mode TX-done, 60/60 KUnit (RT, PREEMPT, lockdep, gcov 100% line coverage).
- [x] **AIC8800D80 SDIO Wi-Fi 6**: Mainline Linux 7.1 bring-up verified (`433.3 Mbps` RX / `351.0 Mbps` TX, `1.7 ms` steady ping).
- [x] **Cadence HiFi4 DSP Framework & Buildroot Image**: `dsp-hifi4/` apps built, `tcmichals/mesa-cubie` `libteflon.so` cross-compiled for A5E (`0x9003`).

## 2. Active A5E Tasks
- [x] **Upstream Linux Kernel v4 Submission (`linux-remoteproc` / `linux-sunxi`) — SENT 2026-12-21**:
  - All driver fixes, 60/60 KUnit, 100% line coverage, `C=2` sparse, `dtbs_check`, `checkpatch.pl --strict`, and lockdep sweeps complete (`V3_TO_V4_RECONCILIATION_CHECKLIST.md`, `PRESEND_CHECKLIST.md`).
  - [x] **Final sleep test hang (2026-12-20/21): not v4.** A debug kernel (same code, `PM_SLEEP_DEBUG`, `DPM_WATCHDOG`) showed the remoteproc refusing with -EBUSY as designed; the hang is the out-of-tree AIC8800 Wi-Fi driver: on resume after the aborted suspend, `mmc_sdio_resume()` waits forever in `__mmc_claim_host()` for card `mmc1:390b` (DPM watchdog panic, `logs/a5e-v4-final-20261220/pmdbg-serial.txt`). With Wi-Fi unloaded: sleep refused with the E906 running; with it stopped, a real s2idle woken by the RTC, then start and 2000/2000 pings. Final kernel (`dc4e72b1d90f`): sleep refused, 100 cycles BAD=0, 5 crash recoveries, 10 rebinds BAD=0, 20000/20000 messages, 0 warnings (`final-short-tests.txt`). Cover letter updated (rproc board KUnit 25, sleep test line), `draft-unsigned` regenerated. Signed by the owner 2026-12-21; final `v4/v4-000[0-7]*.patch` made and checked (checkpatch, `git am`, arm64 GCC and clang W=1; Lesson 6.8). **Sent 2026-12-21** (`<20261221165702.2096171-1-tcmichals@gmail.com>`), reply to Krzysztof's v3 3/7 posted (`v4/replies/krzysztof-v3-3of7.eml`).
- [ ] **Upstream Linux Kernel v5 Preparation (`upstream-remoteproc/v5/`)**:
  - [x] **Patch 1/7 approved (`2026-12-22`)**: `Reviewed-by: Krzysztof Kozlowski <krzysztof.kozlowski@oss.qualcomm.com>` on `[PATCH v4 1/7] dt-bindings: mailbox: Add Allwinner A523 message box` (`15_20261222-thankful-daring-caracara-797d15_quoll.eml`); carry `Reviewed-by:` forward and leave `sun55i-a523-msgbox.yaml` untouched in v5.
  - [x] Ingested initial 6 Sashiko v4 review emails (`2026-12-21`) into `upstream-remoteproc/v4/emails/` and `upstream-remoteproc/v4/COMMENTS.md` (0 High, 10 Medium, 3 Low across patches 2–7; 0 findings on 1/7).
  - [x] Created `upstream-remoteproc/v5/` workspace (`README.md`, `V4_TO_V5_RECONCILIATION_CHECKLIST.md`, `PRESEND_CHECKLIST.md`, `COVER_LETTER_DRAFT.txt`).
  - **On hold (owner, 2026-12-21): no v5 code changes until human maintainers review v4.** Sashiko findings are recorded only; maintainer comments set the v5 scope. Claude's check of agy's triage (2026-12-21): S8 read-back in `shutdown()` matches sun6i `41cdea157165` (reviewed by Chen-Yu, merged by Jassi); S9/S10 mostly false alarms (the handlers read the enable register under the same lock first); S11 disagree (shared resets since v2 on purpose, never asserted); S13 a real recovery bug (imx_rproc, imx_dsp_rproc and omap open the channel per run).
  - [ ] Resolve 3 owner yes/no questions (`Q1` shared PRCM `remap` vs syscon/D9; `Q2` blocking-send `-ETIME` dropped held message; `Q3` per-run vs probe/remove `mbox_chan` lifecycle across E906 restart).
  - [ ] Implement 8 planned code & KUnit fixes on `cubie-linux-7.1` (`V4-S7` active-channel check in `sun55i_msgbox_tx_irq()`; `V4-S8`/`S9`/`S10` MMIO read-back flushes in `probe()`/`shutdown()`/ISRs; `V4-S11` exclusive msgbox resets; `V4-S3` `__force` casts in `sun55i_msgbox_kunit.c`; `V4-S4`/`S5` per-test `software_node` + devm teardown order in `sunxi_rproc_kunit.c` verified under `CONFIG_DEBUG_KOBJECT_RELEASE=y`).
  - [ ] Re-run `fetch_lore_reviews.py --version v4 --msgid 20261221165702.2096171-1-tcmichals@gmail.com` as human maintainer reviews arrive on v4 before folding/exporting v5.
- [ ] **Semcode for `/kreview` (V4 `linux-v4-71` + A7A `linux-cubie` `a7a_remoteproc_camera_usb`)** — started 2026-12-19 (Claude session crashed; continued by Gemini). Status, so either tool can pick it up:
  - [x] Clone: `~/projects/cubie/downloads/semcode` (`facebookexperimental/semcode`, commit `48acec1`).
  - [x] Toolchain: system rustc 1.93.1 is too old (lancedb/parking_lot need ≥1.95). User-local rustup installed in `~/.cargo` / `~/.rustup` (not on PATH; no system change), `rustup override set stable` (1.100.1) in the semcode dir only.
  - [x] Build: `~/projects/cubie/downloads/semcode/target/release/{semcode,semcode-index,semcode-lsp,semcode-mcp}` (`rc=0`, log `downloads/semcode-build.log`).
  - [x] Index V4: `linux-v4-71/.semcode.db` (1.3 GB, `cubie-linux-7.1`, `rc=0` in 11m32s, log `downloads/semcode-index-v4.log`).
  - [ ] Index A7A: running on `linux-cubie` (verified branch `a7a_remoteproc_camera_usb`) → `linux-cubie/.semcode.db` (log `downloads/semcode-index-a7a.log`).
  - [x] MCP: configured `semcode-v4` and `semcode-a7a` (`--include-profile linux`) in both Claude (`cubie-a5e/.mcp.json`) and Gemini/Antigravity (`~/.gemini/config/mcp_config.json`). Do not run review-prompts' `setup.sh` (owner, 2026-12-18).
  - [x] Added semcode and Sashiko notes to `.agents/skills/kreview/SKILL.md` (`testing/test_ai_config.py` passing).
- [ ] **Sashiko local review (needed before v4 send)** — started 2026-12-19:
  - [x] Clone: `~/projects/cubie/downloads/sashiko` (commit `f2afd12`, pins rustc 1.93.1 via `rust-toolchain.toml`).
  - [x] Config: `~/.config/sashiko.toml`, `provider = "claude-cli"`, `model = "opus"`, concurrency 2 (owner choice: Claude backend, so it differs from the Gemini kreview). Needs Claude Code ≥2.1.325 (installed 2.1.353), signed in.
  - [x] Build: `~/projects/cubie/downloads/sashiko/target/release/sashiko` (`rc=0`, log `downloads/sashiko-build.log`). Dry run (`--no-ai`) passed on `ddfe51b0a0f5..HEAD` in `linux-v4-review` (`v4-next-20261105-r2`).
  - [x] Patches 1-3 (2026-12-19, run twice: `--resume` started over instead of skipping them). Findings and the owner's answers: `upstream-remoteproc/v4/kreview-local-20261219.md`.
  - [ ] Patches 4-7: not done; the 2026-12-20 run hit the Claude limit with none finished (5.1M input tokens). Run one patch at a time, most important first (4/7: `cda1b0815f52~..cda1b0815f52`), in `~/projects/cubie/linux-v4-review`, with nothing else using the quota. Exit code 0 does not mean it finished: look for `Incomplete`.
  - [x] Review fixes (2026-12-19): on `cubie-linux-7.1` (`435c5deac538`, pushed), folded into the 7 patches (`v4-next-20261105-r2`, tip `d89deeb8b54f`, local only), per-patch builds and final /kreview done 2026-12-20.
  - [ ] Board test of that code (A5E image built 2026-12-20 07:45, `bld.a5e/images/sdcard.img`), then fill in the KUnit `TBD` in the cover letter.
  - [x] Msgbox DSP and RISC-V banks work with those power domains off (A5E, 2026-12-20): no `power-domains` needed in the binding.
- [ ] **Live T527 NPU Sweep (`0x9003`, `tcmichals/mesa-cubie`)** — on hold, only if someone asks for it (owner, 2026-12-16; the NPU release is A733 only):
  - Deploy `libteflon.so` on live Cubie A5E, run `testing/npu_sweep.py --host <a5e> --stages preflight,ops,models,switch,leak`, save `testing/baselines/t527.json`, and fill the `T527` column in `docs/common/NPU_ACCELERATION_GUIDE.md` §4.1.
- [ ] **Wi-Fi, Thermal/DVFS & Camera Backport — ON HOLD / DROPPED FROM FLIGHT (owner, 2026-12-21)**:
  - **Owner decision (2026-12-21)**: Cubie A5E is dropped due to lack of a good fanless heatsink; GPS, ICM-42688-P IMU, HMC5883L compass, and Tang FPGA move to **Cubie A7Z v2** (Part II §3). Items below are kept as historical hardware notes only unless A5E is reopened:
  - [ ] *(deferred)* Re-test `aic8800-rfcv3` SDIO on live A5E board after the unified USB/SDIO refactor.
  - [x] **A5E hard lockup on CPU hotplug (2026-12-20)**: `testExtraRam` overwrote TF-A's stacks and `.bss` at `0x00021000`-`0x00025fff` (DSP RAM, already off limits in `HowToRISCV.md` 2.3). Not heat, not the v4 drivers. Test fixed. `logs/a5e-v4-sweep-lockup-20261220/RESULTS.md`.
  - [ ] *(deferred)* **AbstractX `e906_repl_app` uses the same memory** (`src/main.cpp:96-98`, MicroPython heap at `0x00020000`, 128 KB): CPU hotplug, and so shutdown, can hang. Move the heap (SRAM A3_2 `0x07300000` or the E906 DRAM carveout). Check whether it explains the two resets of 2026-11-11.
  - [ ] *(deferred)* **AIC8800 Wi-Fi hangs system sleep (2026-12-21)**: after a suspend that another device aborts, resume of the SDIO card (`mmc1:390b`) blocks in `__mmc_claim_host()` from `mmc_sdio_resume()`, so the board hangs. Out-of-tree driver (`aic8800-rfcv3`), not v4. Until fixed, unload `aic8800_fdrv` and `aic8800_bsp` before any sleep test. A real sleep with Wi-Fi loaded was not tried.
  - [ ] *(deferred)* **A5E `eth1` (`4510000.ethernet`, dwmac-sun55i) does not survive a system sleep attempt without a cable (2026-12-20)**: after a refused `freeze`, `stmmac_resume()` fails with `Failed to reset the dma` (-110); closing the interface then warns in `phy_stop()` and shutdown hangs with the rtnl lock held, so a power cycle is needed. Not part of v4. Until fixed, take `eth1` down before any sleep test. `cubie-linux-7.1` still has `3716ef80bae8` (A733 syscfg support), which also changes the A523 path: own DMA reset, init/exit hooks, fixed `clk_csr`. The A7A branch reverted it (`09884d52edb9`) for Jerome Brunet's GMAC210 patch (`94ae4ce9a162`). Not proven to be the cause. After the v4 board test, do the same on `cubie-linux-7.1` and repeat the sleep test with and without a cable.
  - [x] **A5E cooling — closed, A5E dropped (owner, 2026-12-21)**: the fitted 25×25×10 mm heatsink is too small even with a fan and the case does not work (`docs/platforms/CUBIE_A5E_HEATSINK.md`). Quadcopter and sensors moved permanently to Cubie A7Z v2.
  - [x] **A5E sensor wiring (measured 2026-12-20; sensors moving to A7Z v2, 2026-12-21)**: wire-order findings to carry over when wiring onto the A7Z v2 40-pin header: GPS puck outputs 9600-baud TX on its green/yellow pair (was swapped on A5E pins 16/31); ICM-42688-P answered (`WHO_AM_I = 0x47`) once MOSI/MISO were unswapped; HMC5883L compass at I2C `0x1e` verified working.
  - [ ] **linux-sunxi patches for `cubie-linux-7.1`** (audit 2026-12-20 against next-20261218 and Patchwork since 2026-05; apply after the v4 board test). Trial cherry-pick on `435c5deac538`:
    - Update: A523 thermal series, v7 is on the list (2026-12-04), the branch has the 2026-07 version (v5). A523 CPU CCU: v3 is the latest and is in.
    - In linux-next, applies: `f43bed1fb1dd` `f2aee33d06d5` `1002cc9d6094` (single-divider clocks), `9ef62592b80c` (PLL lock wait), `4bcba49984ff` (mux rate), `81f4ddc9f7e0` (CCU probe error), `eaf84ff67340` `6b81aa0c8a4f` (A523 GPIO interrupt), `334f7bcbdc79` `a13f7f5d14af` (pinctrl), `5e32202f532d` (mmc), `ab1150115e68` `f472919f4c06` `9096bdc8d930` `c90b6973daa3` (DMA).
    - In linux-next, needs a manual merge: `59dced16a82d` (MBUS, IOMMU and DRAM clocks), `ef56085dfd1d` (A523 pin voltage withstand). `c5895eadf287` (pinctrl npins) did not apply, not looked into.
    - In linux-next, not tried: A523 CCU module aliases (2 patches), nkm 32-bit overflow.
    - Only on the list: A523 GPU clock divider and OPPs, v2 (`20260803180755.288793-1`, Juan Manuel Lopez Carrillo).
    - Finding patches: Patchwork API search (lore refuses scripted searches), then `t.mbox.gz` by message ID from lore.
  - [ ] Add A527/T527 CPUFreq OPP + thermal cooling ([`docs/common/CPUFREQ_DVFS_PLAN.md`](docs/common/CPUFREQ_DVFS_PLAN.md)).
  - [ ] Backport OV5647 + ISP 602 (`sun60i-isp`) pipeline after v4 remoteproc submission.
- [ ] **Future E906 & HiFi4 Co-Processor Work**:
  - [ ] Validate dual remoteproc (`remoteproc0` E906 + `remoteproc1` HiFi4 DSP) concurrently on A5E hardware.
  - [ ] Wire `rproc_report_crash()` doorbell alert, `dev_pm_ops` suspend/resume, and multi-endpoint RPMsg stress.

---

# Part II: Radxa Cubie A7A & A7Z v2 (Allwinner A733 Unified Image)

## 1. Verified Silicon Milestones
- [x] **Unified A7A / A7Z v2 `sdcard.img`**: Auto-selects `sun60i-a733-cubie-a7a.dtb` / `sun60i-a733-cubie-a7z.dtb` and board overlays via U-Boot `${fdtfile}`, AXP8191/AXP318 DVFS (`416–2002 MHz`), 5-zone `sun8i_thermal` + passive cooling, `cubie-npu` OPP up to `1008 MHz`.
- [x] **Camera, Dual IMX214 TDM200, Hardware ISP 602 & Cedrus Video**: Single OV5647 1080p30 (A7A) and concurrent dual 4-lane IMX214 → TDM200 → ISP 602 NV12 (`95.4–97.3 FPS` combined, A7Z v2) + dual 3A (`/usr/bin/a733-isp-3a`) + zero-copy Cedrus H.264 (`62.97 FPS`, 0 P-frame errors) & H.265 (`72.62 FPS`), 12/12 `sun60i-isp` KUnit PASS, plus live dual 1080p30 + NPU Wi-Fi 6 Dear ImGui demo.
- [x] **XuanTie E902 RemoteProc (SRAM A2)**: Stock vendor BL31 with `scp.fex` removed from FIT boots `e902-firmware.elf` at `0x00040000` (`ping_rpmsg` `82.5 µs` avg RTT, `20k/20k` 0 drops).
- [x] **3.0 TOPS NPU (`VIP9000Nano-DI` `0x9202`, `tcmichals/mesa-cubie` `cubie-npu-26.1`)**:
  - `SYSCTRL 0x03000008` bit 1 claimed via `allwinner,sram = <&vip_sram 1>` + 8/8 `etnaviv-sunxi` KUnit PASS.
  - **Gates 1 and 3b verified (3a reopened, see below) on silicon (A7Z CPU 7)**: 6/6 `npu-smoke-test` (`Cosine 1.000000`), native `HW_V83` per-channel INT8, `AVERAGE_POOL_2D`, NEON input staging, PPU `ETNA_JOB_TYPE_SH` (`probe_logistic`/`probe_silu` `0.12 ms`, `Cosine 1.000000`), VIP SRAM cache, native stride 2, `PAD` fold, `MobileNetV1` `3.94 ms`, `MobileNetV2` `4.71 ms`, `SSD-MobileNetV1` `11.59 ms`, `InceptionV1` `19.29 ms`, `YOLOv8n INT8` `65.2 ms`, `0` GEM leaks, `0` hangs.

## 2. Priority 1 — NPU Allwinner VIPLite Parity Roadmap (`tcmichals/mesa-cubie`)

* **Handoff state (2026-12-17)**: `mesa-npu` (`cubie-npu-26.1`) is pushed at `93b82d3`; target `root@192.168.1.11` (`/usr/lib/libteflon.so`) runs that build (Gate 3a kept as `/root/libteflon.so.gate3a`). Goal: close the remaining latency and op gap vs. Allwinner VIPLite `.nb` (`MobileNetV1 1.8 ms`, `YOLOv8n 12.6 ms`) and measure head-to-head CPU % on Radxa Linux 5.15 (`npu_perf_compare.py --compare`). See [`docs/common/NPU_ACCELERATION_GUIDE.md`](docs/common/NPU_ACCELERATION_GUIDE.md) §9–§10.

- [x] **Gate 3b — DONE 2026-12-16** (`f717c65` VIP SRAM cache, `4605643` native stride 2, `1846648` `PAD` fold): `YOLOv8n` time withdrawn (see the next item), `MobileNetV1` `3.94 ms`, `MobileNetV2` `4.71 ms`, `SSD` `11.59 ms`, `InceptionV1` `19.45 ms`. Per-step numbers, toggles and the corrected hardware spec (`unused9 = 0x10`, not `0x1e`, which hangs): guide §9.2.
- [x] **Fused `CONV+LUT` on the A733 was wrong — found and fixed 2026-12-16.** Descriptor word 20 bits 27-29 (ALU function) were 0, so the Stream Processor never ran and the output was the plain convolution. YOLOv8n: box cosine 0.987, all class scores 0 (no detections); the whole-output cosine 0.999518 hid it. Without fusion (`ETNA_ML_NO_SP_LUT=1`): 142.7 ms, box cosine 0.99974, score cosine 0.957.
  - [x] Per-tensor weights: fixed (`ce8c7e3`: ALU function 7, LUT on a 64-byte boundary). 88 `CONV+LOGISTIC`/`SiLU` variants within 2 steps.
  - [x] Per-channel weights: the hardware uses only the scale of the first channel with the LUT, no vendor file shows another form. Fusion declined, output right, YOLOv8n 142 ms.
  - [x] Speed: the SiLU of a per-channel convolution is a second NN job (`491a75e`, 1x1 pass-through convolution with the LUT). YOLOv8n 142 to 65 ms, same output. A depthwise pass-through hangs the NPU.
  - [x] YOLOv8n on a photo: same four people and bus as the CPU and exact arithmetic. The score cosine of 0.957 on synthetic input was against a CPU reference that is further from exact than the NPU.
  - [ ] Do not flip unknown descriptor bits on the board: the A7Z dropped off the network during such a scan (word 20, 2026-12-16) and needed a power cycle.
- [x] **Random graph failures — DONE 2026-12-16**: memory sharing rewritten (`29968ef`), dependency bit for concat and ADD inputs (`634ffa3`), saturation of rescaled convolutions (`066ab59`). 2788 graphs, 0 failures (was 14 of 150 flagged).
- [ ] **Solid before new features** (owner, 2026-12-16): exact check for per-channel int8 models (done); A733 only, no T527 run (owner); Mesa changes are not sent upstream by this project (owner, 2026-12-17): the branch `tcmichals/mesa-cubie` `cubie-npu-26.1` is public, anyone who wants them in Mesa can do it. The kernel NPU patches need their own review before posting.
- [x] **Gate 3c, first step (2026-12-16)**: channel slices as an offset without a job; max pooling and 2x resize as CPU steps inside the NPU graph, on channels-first data. YOLOv8n 65.2 to 45.3 ms, InceptionV1 19.3 to 15.2 ms, same output. Off switches: `ETNA_ML_NO_SLICE`, `ETNA_ML_NO_MAX_POOL`, `ETNA_ML_NO_RESIZE`.
  - [ ] Resize on the NN engine as the vendor does (2x2 convolution and depth-to-space); copy the complete job settings, no bit scans.
  - [x] Max pooling 2x2 and 3x3 with stride 2 on the NN engine (2026-12-17, `fcdf160`), up to 64 pixels wide: 4 to 5 times faster than the CPU step, InceptionV1 13.9 to 12.1 ms (sweep), output byte-identical. Off switch `ETNA_ML_NO_NN_MAX_POOL`.
  - [x] Max pooling wider than 64 pixels (2026-12-17, `ef86bf4`), up to 160, with the vendor's 40x6 tile: InceptionV1 12.3 to 12.0 ms in a side by side run, output byte-identical. The first try, with 8 kernels per core and a 64x4 tile, took the whole A7Z down.
  - [ ] Max pooling with stride 1 (9 in InceptionV1, 6.1 ms of CPU time; 3 in YOLOv8n, 1.0 ms): no vendor file does it on the NN engine. Measure the shader against the CPU step.
  - [x] **NPU hang with max pooling of few channels (2026-12-17, fixed in `713b3c6`)**: 66x40x3 with a 3x3 window, in `fcdf160`/`ef86bf4`. Channel counts that are not a multiple of 8 are CPU steps again; the benchmark models have none. The `pool` suite has 80 more graphs around that size.
  - A 1x1 depthwise job hangs the NPU, with or without pooling.
  - [x] Profile (`ETNA_ML_PROFILE=1`, 2026-12-16): all LUTs and tensor copies moved from the shader to the NN engine, YOLOv8n 45.3 to 33.7 ms, output byte-identical.
  - [x] Tile size and kernel groups from a small rule per layer (2026-12-16, `calculate_tiling_v83()`): YOLOv8n 33.7 to 31.2 ms (sweep), InceptionV1 15.2 to 13.9, MobileNetV1 4.0 to 3.5, V2 4.8 to 4.2, output byte-identical. From 432 measured layer and tile combinations; within 4 % of the best choice. Off switch `ETNA_ML_NO_BIG_TILES`.
  - [x] **Wrong output with 5x5 and 7x7 kernels (2026-12-17, fixed in `d74555d`)**: the tile rule of `72d0b0e` allowed 648 input pixels, measured with 1x1 and 3x3 kernels only. The limit is 640. The benchmark models were not affected. Found by a random graph; the graph check now has a `tiles` suite that fails with the old limit.
  - [ ] Unit choice (NN, shader, CPU) for resize, max pooling and transposes, then measure again before any work on a planner for the 512 KB SRAM (owner).
  - The remaining CPU steps make the time depend on the core: on a Cortex-A55 InceptionV1 takes 46-50 ms instead of 13.9 and YOLOv8n 63 instead of 30.
  - [ ] The weight cache in `~/.cache/mesa_teflon_nn` has no size limit: 14,874 files (173 MB) filled the rootfs of the A7Z. Needs a limit before a release.
  - [x] Small graph parts (reshapes, slices, LUTs) left to the CPU when the model has a part with convolutions (2026-12-17, `93b82d3`): YOLOv8n 31.2 to 28.6 ms in a side by side run, output byte-identical. Switch back: `TEFLON_KEEP_SMALL_PARTITIONS=1`.
  - [ ] **Allwinner stack on the A7Z** (owner, 2026-12-17): so far its times are only published ones, and they differ (YOLOv8n 12.6 ms at Radxa, 70.8 FPS in Allwinner's model zoo). Stage 1 done (2026-12-17): the Radxa r6 image runs on the A7Z, YOLOv5s 20.05 ms and ResNet50 7.6 ms on the NPU, so Radxa's published 20.1 and 7.3 ms hold. Stage 2 cancelled: Allwinner's model compiler (VeriSilicon ACUITY) was not run. Its licence forbids to disassemble, decompile or reverse engineer the software, and we did not want to risk that for an open-source driver. The download was deleted unused (owner, 2026-12-17). No A733 `.nb` of MobileNet or YOLOv8n is public, so those stay published numbers. The findings of the 2026-12-16 analysis of vendor libraries were taken out of guide §9.2, which now cites only the `.nb` files and board measurements; the report and the library copies were deleted (owner, 2026-12-17).
  - [x] Rare wrong YOLOv8n results (about 1 in 2000 invokes) from the SRAM image cache since `72d0b0e`: fixed 2026-12-17 (`c80f0f9`), two rows of tiles in the image cache and no overlap of jobs with SRAM caches; 0 in 12,000 in the gate. The gate now includes a long repeat run (guide, "How the output is checked", step 4).
  - [x] Faster CPU steps (2026-12-17): input sign flip with NEON (`48a06b0`, YOLOv8n −1.1 ms); max pooling and 2× resize (`71c0f9d`, YOLOv8n −0.9 ms, InceptionV1 12.0 to 8.5 ms).
  - Speed work stopped (owner, 2026-12-18): speed is good enough; the open speed items below are left for anyone who wants them.
  - [ ] (open to others) YOLOv8n (25.8 ms): SiLU as 59 separate jobs (8.5 ms), 2× resize and 5×5 max pooling still on the CPU, output read (1.4 ms). Box decoding is only 0.25 ms.
  - [ ] **Solid on every model (2026-12-18)**: 12,000-invoke repeat run on every model in the bench; accuracy against the float model on real photos (top-1 for the classifiers, detections for SSD and YOLOv8n, including the TV-and-chair camera scene); model switching in one process; a 30-minute run for heat. Fix the stale rows of guide §9.1 (SSD 10.7 ms, the MobileNetV1 gap reason, unchecked i.MX8MP numbers).
  - Layer-by-layer comparison with the vendor's `.nb` files: not done here, left to Mesa developers (owner, 2026-12-18). The YOLOv5s ONNX the vendor's A733 `.nb` was built from is in Radxa's model zoo (`examples/yolov5/convert_model/yolov5s_rt.onnx`).
  - Allwinner stack on our image: not done, open-source path only (owner, 2026-12-18). Possible later: port the open `vipcore` driver (`radxa/allwinner-bsp`, `drivers/npu/aw_nna_vip/vip2/`) to 7.1 as an optional package, NPU overlay with `allwinner,npu` instead of etnaviv, closed VIPLite from a folder the user provides. Runs only ACUITY-made `.nb` files.
  - [x] Long repeat run added to `.agents/rules/testing-strict-pass.md` item 6 (owner, 2026-12-18).
  - [ ] (open to others) Try a YOLOv8n export with per-tensor weights: the SiLU can then be fused. Accuracy comes first (owner, 2026-12-17): compare detections of both exports with the float model on a set of real images; use it only if the loss is small.
  - SiLU: the vendor fuses all 57 into their convolutions (NN+SP), always with per-tensor weights (both A733 YOLOv5 files). Per-channel models cannot do this, their SiLU jobs cost about 9 ms in YOLOv8n.
* **Plan from here (2026-12-16)**: do in Mesa what the vendor's offline compiler does. A vendor `.nb` holds tiling, SRAM use and op placement already chosen by the compiler (guide §9.2, from the `.nb` files). Every step keeps an A/B toggle and the Gate 3b pass criteria. Gains are estimates until measured.

- [x] **Mesa correctness audit — DONE 2026-12-16** (`b139c66` `350e718` `e7e963d`): about 260 single-op shapes against the CPU. Wrong, hanging and crashing shapes are fixed or declined (table in guide §9.2); 11 regression probes added to the bench.
- [x] **InceptionV1 concat scales — DONE 2026-12-16** (`d4062fc`): `22.0 → 19.3 ms`, cosine `0.999999`.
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
    - **ICM-42688-P IMU (`WHO_AM_I = 0x47`)**: `S_SPI0` (`0x07092000`, E902 IRQ 38, full duplex) on header pins 22 (`PL5` CLK), 13 (`PL6` MOSI), 15 (`PL7` MISO) + GPIO CS `PB4` (pin 36, **not `PM3`**) + data-ready `PM3` (pin 33, edge interrupt). Carry over the 2026-12-20 MOSI/MISO wire fix from A5E.
    - **Tang FPGA (dual-SPI link, DShot/PWM/RC)**: `SPI2` (`PB0` CS0 pin 7, `PB1` CLK pin 11, `PB2` MOSI pin 29, `PB3` MISO pin 31; dual mode via `SPI_BCC` bit 28 half-duplex) + complete Gowin Tang FPGA bitstream & framing handshake.
    - **HMC5883L Compass (`0x1e`) / Baro**: `TWI7` (`PJ23` SDA pin 3, `PJ22` SCK pin 5, the standard I2C pins; wired by the owner 2026-12-22), driven by the E902.
    - **GPS Puck (9600 baud UART)**: `UART4` (`PJ24` TX pin 16 -> GPS RX, `PJ25` RX pin 18 <- GPS TX), driven by the E902 (owner, 2026-12-22). Carry over the 2026-12-20 green/yellow TX/RX wire swap check.
    - [x] **Overlay `cubie-a7z-flight-e902`** (2026-12-22): IMU, GPS, compass and FPGA pins, clocks and resets held by the remoteproc node. Open: boot it on the A7Z (`/sys/kernel/debug/pinctrl`, `clk_summary`, E902 still starts).
    - [ ] **GPS UART by DMA on the E902** (owner, 2026-12-22: all serial uses DMA, as on the E906): AbstractX `[SPEC-E902-HAL-04]` written and host-tested (DMAC0 channels 8-15, start-up test copy per channel, interrupt fallback); overlay lists `dma-bus`, `dma-mbus`, `dma`. Kernel part committed and pushed 2026-12-22 (`b04d70156291` on `a7a_remoteproc_camera_usb`). The A7A image of 2026-12-22 13:44 has the overlay and this kernel commit (checked 2026-12-23: the driver source matches, `dma-bus`/`dma-mbus` are in `Image`); not flashed or booted yet. Open: the board test (`bus-dma0`/`mbus-dma0` on in `clk_summary`, `gps dma=1` in the firmware output, 10 minutes at 9600 and 115200 without lost bytes).
    - [ ] **AbstractX on the E902** (owner, 2026-12-22): target `allwinner_e902` written in the AbstractX repo; shares the E906 sources, interrupt driven, dual SPI on SPI2, SRAM only (128 KB firmware, 64 KB RPMsg pool). Host-tested, `gps_imu_app` is 112 KB. Open, on the A7Z: run `e902_bringup_app` first (it prints WHO_AM_I, compass address, FPGA bytes, GPS bytes and the count of every interrupt line), check `hal::drdy_rearms()` stays 0 and about 200000 kcycles per second (that proves the 26 MHz `mtime` clock, which needs kernel `fc847b8995a6` and the overlay clock `timer`), then `gps_imu_app`; time the soft-float fusion.
    - **E902 Firmware & Kernel Glue**: add A733 SPI + I2C HAL drivers (`firmware/common/hal/` is currently T527-only), E902 CLIC dispatcher, A7Z flight DT overlay (holding clocks/resets/pinctrl via `sunxi_rproc` without Linux binding to those controllers), and run the 10-minute 3-bus concurrent bench test before flight integration.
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
- [x] **v4 series: all tests done 2026-12-20, signed and sent 2026-12-21** (`logs/a5e-v4-final-20261220/`, `<20261221165702.2096171-1-tcmichals@gmail.com>`).

## 4. Priority 3 — Upstream Camera/Wi-Fi & Articles
- [ ] **Send A733 thermal sensor support upstream** (owner, 2026-12-20), after remoteproc v4 and on top of Mikhail Kalashnikov's A523 THS series (v7, 2026-12-04, not merged): `42a3961e03ce` (binding, SID) and `41043596d66e` (driver) on `a7a_remoteproc_camera_usb`. Same `sun8i_thermal.c` and register layout, own conversion and calibration. Nobody else has posted A733 THS (Patchwork search 2026-12-20).
- [ ] **Waiting on vendor license clarification (updated 2026-12-21)**: inquiry sent 2026-12-18 and acknowledged 2026-12-21 (referred to Allwinner community/DevRel; follow up in early Jan 2027 if still open). Open questions: (1) license terms for using and redistributing `npu-runtime` (`vpm_run`, `libVIPlite`/`libNBGlinker`) on a mainline kernel (no `vipcore` port or redistribution until answered in writing); (2) A733 `.nb` builds of MobileNetV1/V2 and YOLOv8n; (3) ISP 602 tuning-header license and register documentation (`radxa/allwinner-isp6xx` issue #2, opened 2026-12-10).
- [ ] **`sun60i-isp` / CSI / VE Upstream Prep (`linux-media`)**: Coordinate base A523 CSI / MIPI-CSI2 / D-PHY authorship and `Signed-off-by` with `@nickslkr` (`tcmichals/cubie-a5e#4`, `nickslkr/orangepi-4a-imx219`, imported in `bf888f8962eb`) before `linux-media` / `linux-phy` submission; add runtime PM callbacks, `remove()` lifetime, drop `tdm_offline`/`two_data` module params, DT bindings for CSI/MIPI-CSI2/D-PHY/VE, `v4l2-isp` extensible params, `FRAME_LOST` ISP reset recovery, and `camera_sweep.py` color-chart/PSNR regression baseline (including live A7A `ov5647` `npu-v4l2-dmabuf-test` + `python3-tflite-runtime`).
- [ ] **USB & `aic8800-rfcv3` Cleanliness**: Fetch `[PATCH wireless-next v5 0/4]` (`aic8800`), rebase USB+SDIO support and fix heavy-SSH `usb_busrx_thread` crash; audit A733 `phy-sun60i-usb2.c` against mainline `linux-sunxi` patches.
- [ ] **Hacker News article (owner, 2026-12-18)**: after the NPU correctness round, and depending on Radxa's reply to the 2026-12-18 email. The A733 from start to end (boot, power, E902, cameras, ISP, encoder, NPU) ending with a small live demo; lively but with real numbers and limits; posted on a personal blog or the repo; README ready for visitors. The unpushed `part10` draft has material.
- [x] **Documentation & Articles (`2026-12-22`)**: Updated [`docs/articles/part9_a733_dual_camera_tdm_isp_cedrus_npu_vision_pipeline.md`](docs/articles/part9_a733_dual_camera_tdm_isp_cedrus_npu_vision_pipeline.md) and [`docs/articles/part10_a733_npu_vendor_compiler_vs_mesa_teflon.md`](docs/articles/part10_a733_npu_vendor_compiler_vs_mesa_teflon.md) with Gate 3c NPU numbers, C++20 `Boost.Asio` coroutine A55 streamer, A7Z v2 flight consolidation, upstream `v4` `1/7` `Reviewed-by`, and Radxa/Allwinner runtime/ISP license holding-pattern wrap-up.

---

## 5. Questions for Allwinner (ask when they contact us about the ISP or anything else; owner, 2026-12-22)
- [ ] **A733 E902 reads old data from DRAM.** When Linux (Arm) and the E902 use DRAM at the same time, the E902 sometimes reads a newer value and then an older one: 7 backwards reads and 16 mismatches in about 100,000 loops at `0x4E008000`, also with the two sides on separate 4 KB pages. E902 code run from DRAM (`0x4E010000`) hung after 52,737 loops. SRAM A2 passes 100,000 of 100,000, and so does DRAM used by the E902 alone.
  - Ruled out: caches (the E902 has no data cache, `mhcr` was 0; Linux side `no-map`, `O_SYNC`, `dsb sy`), `RISCV_24M_CLK_REG` (`0x07010210`), `ahbs-auto-clk` (`0x0701033c`).
  - Ask: is there a read buffer or prefetch between the E902 AHB and DRAM (`P2P_ASYNC` bridge, NSI port 11), how is it turned off or drained, is this a known erratum, does the vendor E902 firmware (`arisc`, `sun60iw2p1`) keep its code and messages out of DRAM on purpose, and is running code from DRAM through `0x80000000` with `E902_DDR_REMAP_REG` the supported way?
  - Data: `docs/platforms/ALLWINNER_HETEROGENEOUS_RISCV_REFERENCE.md` §13.7. Not blocking: firmware and RPMsg are in SRAM A2.
- [ ] **ISP 602**: collect the open points from `docs/common/CAMERA_V4L2_GUIDE.md` here before replying.
