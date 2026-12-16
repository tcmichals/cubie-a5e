# Cubie Project Master Roadmap & Task Dashboard

Single authoritative task tracker for all boards, firmware, drivers, NPU work, and upstream submissions in this repository.
For historical bring-up details and deep-dive logs, see git history, [`docs/platforms/CUBIE_A7A_DEBUG_LOG.md`](docs/platforms/CUBIE_A7A_DEBUG_LOG.md), [`docs/common/NPU_ACCELERATION_GUIDE.md`](docs/common/NPU_ACCELERATION_GUIDE.md), [`docs/common/CAMERA_V4L2_GUIDE.md`](docs/common/CAMERA_V4L2_GUIDE.md), and [`upstream-remoteproc/UPSTREAM_LESSONS_LEARNED.md`](upstream-remoteproc/UPSTREAM_LESSONS_LEARNED.md).

> **Rule**: Do NOT create secondary `TODO.md` or `TODO_*.md` files in subdirectories. All active tasks live here.

---

## Executive Board Status Matrix

| Board | SoC / Co-Processor | Current Verified Baseline (Linux 7.1 `PREEMPT_RT`) | Top Active Priorities |
| :--- | :--- | :--- | :--- |
| **Radxa Cubie A5E** | Allwinner A527 / T527 (`8× A55`)<br>XuanTie E906 + HiFi4 DSP + 2.0 TOPS NPU (`0x9003`) | E906 `remoteproc` + `sun55i-msgbox` (`ping_shm` `14.5 µs`, `ping_rpmsg` `141.7 µs` SRAM / `175.6 µs` DDR), 60/60 KUnit + 100% line coverage, AIC8800D80 SDIO Wi-Fi 6 (`433 Mbps`), HiFi4 DSP framework, `libteflon.so` built | 1. Export & send v4 upstream `remoteproc`/`msgbox` series<br>2. Live T527 `npu_sweep.py` on `tcmichals/mesa-cubie`<br>3. `aic8800-rfcv3` SDIO re-test + CPUFreq/DVFS + OV5647/ISP backport |
| **Radxa Cubie A7A** | Allwinner A733 (`2× A76 + 6× A55`)<br>XuanTie E902 + 3.0 TOPS NPU (`0x9202`) | Unified A733 `sdcard.img`, OV5647 1080p30 → `sun60i-isp` → zero-copy Cedrus H.264/H.265, USB AIC8800D80 5 GHz Wi-Fi 6, E902 `remoteproc0` in SRAM A2 (`82.5 µs` RTT, 20k/20k 0 drops), `tcmichals/mesa-cubie` NPU Gate 3a | 1. NPU Allwinner VIPLite parity (Gates 3b–3e)<br>2. GMAC210 TX DMA watchdog fix (multi-MSI)<br>3. A733 BL31 from source + `sun50i-cpufreq-nvmem` `vfXXXX` bins |
| **Radxa Cubie A7Z v2** | Allwinner A733 (`LPDDR4/4X`, unified `cubie_a7a_defconfig` image) | Concurrent Dual 4-lane IMX214 → TDM200 + ISP 602 (`95.4–97.3 FPS`), dual closed-loop 3A, Cedrus H.264 (`62.97 FPS`) / H.265 (`72.62 FPS`), live dual 1080p30 + NPU Wi-Fi 6 demo, **NPU Gate 3a** (`MobileNetV1 5.25 ms`, `YOLOv8n INT8 95.24 ms`, `cos 0.999518`, 0 hangs) | 1. NPU Allwinner VIPLite parity (Gates 3b–3e)<br>2. Flash/verify warm-reboot fix (`a88b9606b9e1`) + Radxa Forum post<br>3. PCIe Gen 3 + LPDDR4X/5 thermal/memory profiling |

---

# Part I: Radxa Cubie A5E (Allwinner A527 / T527)

## 1. Verified Silicon Milestones
- [x] **XuanTie E906 RemoteProc & `sun55i-msgbox`**: Direct SRAM UIO (`14.3–14.5 µs` avg RTT), pure SRAM VirtIO RPMsg (`141.7 µs` RTT), DRAM VirtIO RPMsg (`175.6 µs` RTT), `testCrash` (`0xDEADF00D`), IRQ-mode TX-done, 60/60 KUnit (RT, PREEMPT, lockdep, gcov 100% line coverage).
- [x] **AIC8800D80 SDIO Wi-Fi 6**: Mainline Linux 7.1 bring-up verified (`433.3 Mbps` RX / `351.0 Mbps` TX, `1.7 ms` steady ping).
- [x] **Cadence HiFi4 DSP Framework & Buildroot Image**: `dsp-hifi4/` apps built, `tcmichals/mesa-cubie` `libteflon.so` cross-compiled for A5E (`0x9003`).

## 2. Active A5E Tasks
- [ ] **Upstream Linux Kernel v4 Submission (`linux-remoteproc` / `linux-sunxi`)**:
  - All driver fixes, 60/60 KUnit, 100% line coverage, `C=2` sparse, `dtbs_check`, `checkpatch.pl --strict`, and lockdep sweeps are complete (`V3_TO_V4_RECONCILIATION_CHECKLIST.md`, `PRESEND_CHECKLIST.md`).
  - Remaining: review drafted patch changelogs (`v4-next-20261105`), add owner `Signed-off-by`, run `git format-patch -v4`, update recipients (`wens@kernel.org`, Cc Uwe Kleine-König), and `git send-email`.
- [ ] **Live T527 NPU Sweep (`0x9003`, `tcmichals/mesa-cubie`)**:
  - Deploy `libteflon.so` on live Cubie A5E, run `testing/npu_sweep.py --host <a5e> --stages preflight,ops,models,switch,leak`, save `testing/baselines/t527.json`, and fill the `T527` column in `docs/common/NPU_ACCELERATION_GUIDE.md` §4.1.
- [ ] **Wi-Fi, Thermal/DVFS & Camera Backport**:
  - [ ] Re-test `aic8800-rfcv3` SDIO on live A5E board after the unified USB/SDIO refactor.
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
  - **Gate 1 + Gate 3a verified on silicon (A7Z CPU 7)**: 6/6 `npu-smoke-test` (`Cosine 1.000000`), native `HW_V83` per-channel INT8, `AVERAGE_POOL_2D`, NEON input staging, `NN+SP` fused `CONV+LUT` (57× YOLOv8n SiLUs) + PPU `ETNA_JOB_TYPE_SH` (`probe_logistic`/`probe_silu` `0.12 ms`, `Cosine 1.000000`), `MobileNetV1` `5.25 ms`, `MobileNetV2` `5.33 ms`, `SSD-MobileNetV1` `13.43 ms`, `InceptionV1` `20.54 ms`, `YOLOv8n INT8` `95.24 ms` (`Cosine 0.999518`, down from `162.2 ms`), `0` GEM leaks, `0` hangs.

## 2. Priority 1 — NPU Allwinner VIPLite Parity Roadmap (`tcmichals/mesa-cubie`)

* **Handoff state (2026-12-16)**: `mesa-npu` (`cubie-npu-26.1`) is clean and pushed at `3090cc0`; `cubie-a5e` (`main`) is synced; target `root@192.168.1.11` (`/usr/lib/libteflon.so`) has Gate 3a deployed. Goal: close the remaining latency and op gap vs. Allwinner VIPLite `.nb` (`MobileNetV1 1.8 ms`, `YOLOv8n 12.6 ms`) and measure head-to-head CPU % on Radxa Linux 5.15 (`npu_perf_compare.py --compare`). See [`docs/common/NPU_ACCELERATION_GUIDE.md`](docs/common/NPU_ACCELERATION_GUIDE.md) §9–§10.

- [ ] **Gate 3b-1 — V8 VIP SRAM `FULL_CACHE` (`etnaviv_ml_nn.c:1341-1345`)**:
  - Replace the hardcoded `nn_core_version == 8` `NO_CACHE` override using the verified layout decoded from `yolov5s_rt_uint8_a733.nb`: usable window **`[0x18000 .. 0x80000)`** (`416 KB`; first 96 KB `[0x00000..0x18000)` reserved by `HW_V83`), `image_cache` first (`[0x18000 .. img_end]`, `0x200`-aligned), `kernel_cache` immediately after (`[img_end .. kern_end]`, `0x200`-aligned), `SRAM_CACHE_MODE_FULL_CACHE (1)`, `kpat = (0,0,0)`, falling back to kernel-only or `NO_CACHE` (`0x0..0x0`) if `image_cache_size + coef_cache_size` exceeds `0x80000`.
  - Gate with `ETNA_ML_V8_CACHE=both|kern|none` for A/B silicon verification on `192.168.1.11` (`MobileNetV1/V2`, `SSD`, `InceptionV1`, `YOLOv8n`).
- [ ] **Gate 3b-2 — Native `HW_V83` Stride-2 (`etnaviv_ml.c`, `etnaviv_ml_nn.c`, `etnaviv_ml_nn_v8.c`)**:
  - Implement decoded `HW_V83` native stride-2 from all 7 stride-2 layers in `yolov5s_rt_uint8_a733.nb`: `w[20]` bit 30 = `1` (`unused9 = 0x1e` vs stride-1 `0x0e`), `pooling = ETNA_NN_POOLING_NON (0)`, `pooling_xy_size = 1`, `out_image_x_size = out_w * 2`, `out_image_y_size = out_h * 2`, `out_image_x_stride = out_w`, `out_image_y_stride = out_w * out_h` (high bits in `further1`), even `tile_x`/`tile_y`, signed 4-bit `in_image_x/y_offset` (`-pad_left/-pad_top`, `unused7_2/3=1` when negative), original un-reshuffled `3×3` weights (skip `needs_reshuffle()` and `strided_to_normal()`), and bump `ETNA_ML_CACHE_VERSION` to `6u`.
  - Gate with `ETNA_ML_NO_NATIVE_S2=1` for A/B silicon verification (removes CPU stride-2 reshuffles across YOLOv8n, MobileNetV1/V2, SSD, and InceptionV1).
- [ ] **Gate 3b-3 — `PAD + CONV_2D` / `DEPTHWISE_CONV_2D` Fusion (`tfl_device.c`)**:
  - Add `match_pad_conv_pair()` + `check_pad_conv_support()` in `PrepareDelegate()`, and fold single-consumer spatial-only `PAD` (`0..3` border) + `CONV_2D(VALID)` in `partition_init()` before Pass 2 (`CONV+LUT`) so `PAD + CONV + SiLU` collapses into one `CONV+LUT` op (eliminates all 7 `PAD` CPU splits in `YOLOv8n`).
- [ ] **Gate 3c — PPU `ETNA_JOB_TYPE_SH` Ops (`etnaviv_ml_sh.c`, `etnaviv_ml.c`, `tfl_device.c`, collapses `YOLOv8n` 21 → 1–2 submits & moves `InceptionV1` pools off CPU)**:
  - Implement PPU shaders for `STRIDED_SLICE` (axis-3 channel slice copy), `RESIZE_NEAREST_NEIGHBOR` (2× FPN upsample), and `MAX_POOL_2D` (`5×5 s1` SPPF + general `k×k` for InceptionV1's 13 MaxPools); evaluate `AVERAGE_POOL_2D` `SAME` padding (`avgpool_2x2_s2`).
- [ ] **Gate 3d–3e — Boundary PPU Transpose, Safe `NN+SP` Overlap & Zero-Copy `dma-buf` Input**:
  - Move boundary `NHWC↔NCHW` transposes onto PPU/NN, investigate safe consecutive `NN+SP` overlap (`sp_start += 7`, `w[28] = 0x80000000`), and add Teflon `dma-buf` direct input to eliminate per-invoke CPU copy/sign-flip overhead (`G4`/`G5`/`G8`).
- [ ] **Head-to-Head Vendor 5.15 Capture & Upstream Prep**:
  - Capture matching Radxa 5.15 VIPLite `.nb` latency + CPU % via `tools/npu_perf_compare.py --compare`.
  - Test `linux-cubie` `deefe70613fd` (`etnaviv_gpu_hw_resume()` non-Cedrus `sync_state` fix) on live board (`CEDRUS=m` + `--repeat 3`).
  - Fix `etnaviv.ko` `rmmod`/`insmod` `PD_NPU` re-probe (`GC0 rev 0`), replace raw hex NN/initcmd writes with named `state.xml` definitions, shrink `hwdb` + split Teflon/etnaviv upstream patch series + add C++ layer unit tests.

## 3. Priority 2 — Board & Kernel Bring-Up (A7A / A7Z v2)
- [ ] **A7Z v2 Warm `reboot` Verification & Radxa Forum Post**: Flash clean-room `bld.a7a/images/sdcard.img`, verify plain `reboot` + `testing/test_a7z_validation.py` 8/8 PASS on silicon, and post mainline A7Z v2 results to `forum.radxa.com`.
- [ ] **Ethernet GMAC210 TX DMA Watchdog Fix (`eth0` on A7A)**: Capture `/proc/interrupts` TX/RX IRQ counts, wire vendor multi-MSI queue IRQs (`STMMAC_FLAG_MULTI_MSI_EN` + DTS `interrupt-names`) in `dwmac-sun55i.c`, and verify zero `NETDEV WATCHDOG` timeouts.
- [ ] **A733 BL31 from Source**: Build from `dlan17/trusted-firmware-a` (`A733` branch) with `SUNXI_BL31_IN_DRAM=1` (keep BL31 out of E902 SRAM A2, verify boot/reboot/rails/E902), commit audited fixes cleanly, integrate into `cubie_a7a_defconfig`.
- [ ] **SoC Features & Peripherals**:
  - Add `sun50i-cpufreq-nvmem` multi-bin (`vfXXXX`) OPP selection + GPU/NPU thermal/power-domain stress.
  - Enable PCIe Gen 3 (1-lane FPC `0x06000000`, Cadence combo PHY1 `0x06c02000`) on A7Z v2 and benchmark NVMe + LPDDR4X vs. LPDDR5 under heatsink.
  - Add optional `boot.cmd` 4 GB DRAM-aliasing check (Radxa `vehoelite` Issue #2).
  - Verify `e902` DDR vs. SRAM coherency behavior (NSI/CPUS bridge) if DDR code/buffers are needed beyond 128 KB SRAM A2.

## 4. Priority 3 — Upstream Camera/Wi-Fi & Articles
- [ ] **`sun60i-isp` / CSI / VE Upstream Prep (`linux-media`)**: Runtime PM callbacks, `remove()` lifetime, drop `tdm_offline`/`two_data` module params, DT bindings for CSI/MIPI-CSI2/D-PHY/VE, `v4l2-isp` extensible params, `FRAME_LOST` ISP reset recovery, and `camera_sweep.py` color-chart/PSNR regression baseline (including live A7A `ov5647` `npu-v4l2-dmabuf-test` + `python3-tflite-runtime`).
- [ ] **USB & `aic8800-rfcv3` Cleanliness**: Fetch `[PATCH wireless-next v5 0/4]` (`aic8800`), rebase USB+SDIO support and fix heavy-SSH `usb_busrx_thread` crash; audit A733 `phy-sun60i-usb2.c` against mainline `linux-sunxi` patches.
- [ ] **Documentation & Articles**: Update `docs/articles/part9_a733_dual_camera_tdm_isp_cedrus_npu_vision_pipeline.md` once head-to-head NPU numbers + Gate 3b/3c results land (strictly professional prose).
