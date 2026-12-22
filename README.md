# Allwinner A527/T527 & A733 Mainline Linux Development

[![Linux Kernel](https://img.shields.io/badge/Kernel-7.1.0--PREEMPT__RT-blue.svg)](upstream-remoteproc/)
[![Buildroot](https://img.shields.io/badge/Buildroot-2026.05-orange.svg)](project-cubie-a5e/)
[![RISC-V](https://img.shields.io/badge/Co--Processor-XuanTie_E906_%2F_E902-green.svg)](firmware/)
[![Wi-Fi 6](https://img.shields.io/badge/Wireless-AIC8800_Wi--Fi_6-teal.svg)](docs/common/WIFI_AIC8800_GUIDE.md)
[![Upstream Status](https://img.shields.io/badge/Submissions-v4_sent%2C_awaiting_review-green.svg)](upstream-remoteproc/)

Mainline Linux 7.1 (`PREEMPT_RT`) bring-up, Buildroot images, co-processor firmware, and upstreamable drivers for the **Radxa Cubie A5E** (Allwinner A527/T527) and **Radxa Cubie A7A / A7Z v2** (Allwinner A733), replacing vendor Linux 5.10/5.15 BSP blobs with mainline-ready drivers.

This platform stack powers [AbstractX](https://github.com/tcmichals/AbstractX). Contributors and AI assistants: start with [AGENTS.md](AGENTS.md) and [TODO.md](TODO.md).

---

## 🚦 Platform Status Overview

### Subsystem Readiness

| Subsystem | Cubie A5E (A527 / T527) | Cubie A7A & A7Z v2 (A733 Unified Image) |
| :--- | :--- | :--- |
| **Boot & Kernel** | Mainline Linux 7.1 `PREEMPT_RT` (U-Boot + TF-A BL31) | Mainline Linux 7.1 `PREEMPT_RT` on **stock** vendor BL31 (no SCP needed; [RISC-V reference §13](docs/platforms/ALLWINNER_HETEROGENEOUS_RISCV_REFERENCE.md)); single unified `sdcard.img` **silicon-verified on both A7A & A7Z v2** auto-selecting `sun60i-a733-cubie-a7a.dtb` / `sun60i-a733-cubie-a7z.dtb` and board-specific overlays (`dtoverlay_a7a` / `dtoverlay_a7z`) via U-Boot `${fdtfile}` |
| **RISC-V Co-Processor** | **XuanTie E906**: `remoteproc` + `sun55i-msgbox`, `trace0`, crash capture (`0xDEADF00D`), VirtIO RPMsg & UIO IPC (DRAM + SRAM A3) | **XuanTie E902**: `remoteproc` + 2-bank `sun55i-msgbox` (`rproc@54000` in SRAM A2: `ping_rpmsg` **82.5 µs** avg / **132.0 µs** max; `stress_rpmsg` **20k/20k** 0 drops, **25,474 msgs/s**), `trace0`, 192 KB SRAM A2 (`0x40004000`), 11 ELFs incl. `testFreeRTOS` |
| **Thermal (THS) & CPUFreq** | `sun8i_thermal` (`ths0`/`ths1`: `cpu0`, `cpu4`, `gpu`, `ddr`, ~41–42 °C idle; **87 °C** under 4-core load without fan). No cpufreq yet ([heatsink plan](docs/platforms/CUBIE_A5E_HEATSINK.md)) | `sun8i_thermal` 5 sensors (`cpu-big`, `ddr`, `npu`, `cpu-little`, `gpu`, ~29–40 °C idle); `ccu-sun60i-a733-cpu` + **AXP8191/AXP318 DVFS** (`416–1794 MHz` little / `416–2002 MHz` big, `800–1050 mV`) + passive cooling (70/90 °C) bound to `cpufreq-cpu0`, `cpufreq-cpu6`, and **`3600000.npu` (7 states)** |
| **Camera, ISP & VPU** | Pending (OV5647 MIPI CSI-2 + ISP 602 backport) | **A7A**: **OV5647 1080p30** (`sun6i-mipi-csi2` → `sun6i-csi` → **Hardware ISP 602** `sun60i-isp` + `libcamera`) → **zero-copy Cedrus H.264 & H.265** (`v4l2-compliance` 49/49) + NPU `dma-buf` PRIME. **A7Z v2 (silicon verified)**: **Concurrent Dual 4-Lane Sony IMX214** (`csi` + `csi1`, **95.41 FPS combined** @ 1.2% CPU, 20 µs jitter), **Hardware ISP 602 1080p NV12** (6/6 V4L2 nodes 49/49 PASS + `sun60i-isp` KUnit), **Cedrus 1080p H.264 (62.97 FPS, 0 P-frame errors) & H.265/HEVC (72.62 FPS)**, **live dual 1080p30 H.264 + NPU SSD-MobileNetV1 Wi-Fi 6 demo** (`30.2 + 30.3 FPS`, 0 drops, `14.3% CPU`, `34.0 °C`), and **4-engine concurrent stress** — [Indoor Stereo Fixture Drawing PDF (1:1 A4)](docs/hardware/cubie_a7z_v2_stereo_fixture_drawing.pdf) |
| **Wi-Fi 6 (AIC8800D80)** | **SDIO**: `aic8800-rfcv3` (`aic8800_bsp` + `aic8800_fdrv`) | **USB**: `aic8800-rfcv3` + `aic_load_fw` (`a69c:8d80` → `8d81`), 5 GHz Wi-Fi 6 (`80 MHz`) + DHCP verified; upstream `wireless-next` v5 rebase in progress |
| **USB, Ethernet & LEDs** | USB, Ethernet, standard DT peripherals | USB 2.0 High-Speed + FE1.1S hub; active-low green LED (`PJ26`); `WDT_SRST_REG` reset; GMAC210 TX DMA fix pending |
| **Audio DSP / NPU** | Cadence HiFi4 DSP (`dsp-hifi4/`) + **2.0 TOPS NPU (`VIP9000Nano-SI+` `0x9003`, 6 NN + 2 TP + 1 PPU)** on shared mainline `etnaviv` + Mesa Teflon stack (`tcmichals/mesa-cubie`) | **3.0 TOPS NPU (`npu@3600000`, `VIP9000Nano-DI` `0x9202`, `HW_V83`, 8 NN + 0 TP + 1 PPU @ `1008 MHz`)**: mainline `etnaviv` DRM + [Mesa 26.1.7 Teflon (`tcmichals/mesa-cubie`)](https://github.com/tcmichals/mesa-cubie) **verified on silicon** (0 hangs, `42.5 °C`): **6/6 `npu-smoke-test` bit-exact**, native `HW_V83` per-channel INT8 + `NN+SP` fused `CONV+LUT` SiLU + PPU `ETNA_JOB_TYPE_SH` shaders (`probe_logistic`/`probe_silu` `0.12 ms`, `Cosine 1.000000`), `MobileNetV1` **3.6 ms** (`Cosine 0.999958`), `MobileNetV2` **4.3 ms** (`Cosine 0.999863`), `SSD-MobileNetV1` **9.7 ms** (`Cosine 0.999981` pre-NMS), `InceptionV1` **8.7 ms** (`Cosine 0.999999`), `YOLOv8n INT8` **25.8 ms**, and **V4L2/CMA `dma-buf` PRIME → NPU** (`0.803 ms`, zero-copy) |

### Next Priorities

- **Cubie A7Z v2 — Primary Flight Platform (Silicon Verified 2026-12-04/15; sole flight target 2026-12-21)**: Unified multi-DTB boot, AXP318/DVFS, THS 5 zones + CPU/NPU passive cooling, PM2 LED, auto-loading USB1 AIC8800D80 5 GHz Wi-Fi 6, E902 `remoteproc0`, 3.0 TOPS NPU (6/6 bit-exact, `npu_sweep.py` bench + native per-channel INT8 + `NN+SP` SiLU), **Cedrus 1080p H.264 (62.97 FPS) & H.265 (72.62 FPS)**, **concurrent dual 4-lane IMX214 → TDM200 + Hardware ISP 602 1080p NV12 (`97.30 FPS` combined)** + dual closed-loop 3A (`/usr/bin/a733-isp-3a`), 128 GB UFS 3.x, and **4-engine concurrent stress** all verified on silicon. Fabrication-ready 70 mm baseline stereo mount: **[Indoor Stereo Fixture Drawing PDF (1:1 A4)](docs/hardware/cubie_a7z_v2_stereo_fixture_drawing.pdf)** ([generator](tools/generate_stereo_fixture_pdf.py)). **Next for flight**: move GPS, ICM-42688-P IMU (`S_SPI0`), HMC5883L compass (`S_TWI2`), and **Sipeed Tang FPGA** (`SPI2` dual-SPI) to the A7Z v2 40-pin header + E902 I/O firmware ([`CUBIE_A7Z_PLATFORM_GUIDE.md`](docs/platforms/CUBIE_A7Z_PLATFORM_GUIDE.md)), finish fanless heatsink thermal validation, and board-verify warm-reboot (`a88b9606b9e1`).
- **Cubie A7A / Mesa NPU (`tcmichals/mesa-cubie`)**: correctness and accuracy on every model (long repeat runs, accuracy against the float models on real photos, stress tests); speed work is left to Mesa developers; rebase `aic8800-rfcv3/` onto upstream `wireless-next` v5; adopt upstream `linux-sunxi` A733 USB/combophy patches; add `sun50i-cpufreq-nvmem` multi-bin (`vfXXXX`) selection; fix GMAC210 TX DMA timeout; build A733 BL31 from source; upstream `sun60i-isp` RFC to `linux-media`.
- **Cubie A5E (Dropped from flight 2026-12-21 — inadequate fanless heatsink; upstream kernel series only)**: v4 remoteproc/msgbox series **sent 2026-12-21** ([lore thread](https://lore.kernel.org/linux-sunxi/20261221165702.2096171-1-tcmichals@gmail.com/), `next-20261218` base, 60/60 board KUnit, 66/66 UML, 100% line coverage, RT/lockdep/FAILSLAB + s2idle sleep sweep PASS; `upstream-remoteproc/v5/` in holding pattern awaiting human maintainer review). Sensor/flight work moved to Cubie A7Z v2.

> [!NOTE]
> Display / HDMI output is out of scope for this repository. For complete task tracking, see [TODO.md](TODO.md).

---

## 📷 A733 Camera, Hardware ISP 602 & Zero-Copy Video Encoding

On **Cubie A7A**, OV5647 1080p30 runs end-to-end on mainline `sun6i-mipi-csi2` → `sun6i-csi` → **Hardware ISP 602 (`sun60i-isp`)** (in-line ISP, CSI DMA0 NV12, `params`/`stats` metadata nodes) with a dedicated `rkisp1`-style `libcamera` `sun60i-isp` pipeline handler and IPA (Software ISP removed).

On **Cubie A7Z v2**, **2× Radxa Camera 13M 214 (Sony IMX214)** stream **concurrently** across both 4-lane MIPI CSI-2 ports (`MCSIB`/`i2c3` + `MCSIA`/`i2c4`) at **95.41 FPS combined** (1080p RAW10, 1.2% CPU, 20 µs jitter), alongside **Cedrus 1080p H.264 (62.97 FPS)**, **H.265/HEVC (72.62 FPS)**, and **3.0 TOPS NPU MobileNetV1 (148.4 FPS)** running simultaneously in 4-engine stress at 11.2% total CPU. For handheld indoor stereo testing and quad-frame mounting, see the 1:1 scale **[Cubie A7Z v2 Indoor Stereo Camera Test Fixture Drawing PDF](docs/hardware/cubie_a7z_v2_stereo_fixture_drawing.pdf)** (70.0 mm baseline, M2 camera standoffs, M2.5 A7Z carrier, 30.5×30.5 / 20×20 mm quad + 1/4"-20 grip mounts).

| Pipeline / Benchmark | Result | CPU Load | Notes |
| :--- | :--- | :--- | :--- |
| **Standalone 1080p H.264 (`sunxi-cedrus`)** | **78.3 fps** (`12.7 ms/frame`) | — | Hardware VPU (`0x01c10000`) |
| **Live CSI → VE_ENC H.264 (zero-copy `dma-buf`)** | **30.02 fps** | **0.89%** (1 core) | 0 decode errors |
| **Live CSI → VE_ENC H.265 CBR/VBR (zero-copy)** | **30.00 fps** (`1 & 4 Mbps`) | **1.55%** (1 core) | `v4l2-compliance` 49/49; 0 errors in `avdec_h265` / `libde265dec` |
| **Dual IMX214 1080p30 H.264 + NPU Wi-Fi 6 Demo** | **30.2 + 30.3 fps** (stereo) | **14.3%** total (`34.0 °C`) | 0 drops, 0 H.264 P-frame errors, `27.8 ms` SSD-MobileNetV1 NPU, A55-pinned |

### Live Vision Demo & Hardware ISP 602 / Cedrus H.264 Captures (Cubie A7Z v2)

![Cubie A7Z v2 Live Dual-Camera 1080p30 H.264 + Vivante NPU + ImPlot Telemetry Demo](docs/articles/media/a7z_vision_demo_live.gif)

*Live recording (also available as [H.264 MP4](docs/articles/media/a7z_vision_demo_live.mp4)): dual 1080p30 IMX214 → Hardware ISP 602 → zero-copy Cedrus H.264 + 3.0 TOPS Vivante NPU SSD-MobileNetV1 (`27.1 ms`) over 5 GHz Wi-Fi 6 at `30.0 + 30.1 FPS`, `0 drops`, `16.4%` Board CPU, `42.6 °C`.*

| Dear ImGui PC Viewer (Full Telemetry & ISP 602 Controls) | 1080p Hardware ISP 602 + NPU Annotated Still (`CSI-R`) |
| :---: | :---: |
| ![A7Z v2 Dear ImGui Viewer](docs/articles/media/a7z_vision_demo_app.jpg) | ![A7Z v2 1080p ISP 602 Still](docs/articles/media/a7z_csi_r_isp602_1080p.jpg) |

### Mainline Open-Source Stack vs. Allwinner Vendor BSP (Linux 5.15)

| Subsystem | Allwinner Vendor BSP (Linux 5.15) | This Project (Mainline Linux 7.1 `PREEMPT_RT`) |
| :--- | :--- | :--- |
| **3.0 TOPS NPU** | Closed `vipcore`/`galcore` + Acuity offline `.nb` per-SoC binaries | **Open-source `etnaviv` DRM + Mesa 26.1.7 Teflon** running standard `.tflite` at runtime + PPU compute shaders + `dma-buf` PRIME ([comparison §9](docs/common/NPU_ACCELERATION_GUIDE.md)) |
| **Camera & ISP** | Proprietary `sunxi-vin` + closed `libISP` binary blobs | **Mainline `sun6i-csi` / `sun6i-mipi-csi2` (`nickslkr` A523 base + A733 4-lane/VIPP) + open `sun60i-isp` (ISP 602 + TDM200)** + `libcamera` / V4L2 (6/6 nodes `49/49` compliant, 21-frame 3A) |
| **Video Encoder** | Closed `CedarX` / `libcedarc` (`/dev/cedar_dev`) | **Mainline V4L2 M2M `sunxi-cedrus`** (Bootlin H.264 base + A733 H.264 quirks & H.265) with zero-copy `dma-buf` (`0` P-frame decode errors) |
| **RISC-V Co-Proc** | Locked to closed vendor `scp.fex` | **Standard Linux `remoteproc` + `sun55i-msgbox` + VirtIO RPMsg** on stock BL31 (no SCP) |
| **Board Images** | Separate BSP image per board | **Single unified Buildroot `sdcard.img`** auto-selecting A7A / A7Z v2 via U-Boot `${fdtfile}` |

### How to Load the Board & Run the Live Vision Demo

1. **Build & flash the unified A733 SD card image** (includes `/usr/bin/vision-stream-board`, `libteflon.so`, `sun60i-isp`, `cedrus`, and `etnaviv`):
   ```bash
   make -C bld.a7a
   sudo dd if=bld.a7a/images/sdcard.img of=/dev/sdX bs=4M conv=fsync status=progress && sync
   ```
2. **Boot the Cubie A7Z v2** and confirm Wi-Fi IP (`ip addr show wlan0`) and cameras (`media-ctl -d /dev/media0 -p`).
3. **Start the board streamer** (dual 1080p30 H.264 + Vivante NPU SSD-MobileNetV1, confined to **3 Cortex-A55 cores `0–2`** so 3× A55 `3–5` and both Cortex-A76 cores `6–7` stay completely free):
   ```bash
   # Configure both IMX214 -> ISP 602 1080p NV12 pipelines (once per boot)
   for m in 0 1; do
     isp=$([ $m -eq 0 ] && echo sun60i-isp || echo sun60i-isp-ch1)
     sens=$([ $m -eq 0 ] && echo "imx214 3-0010" || echo "imx214 4-0010")
     media-ctl -d /dev/media$m -V "\"$sens\":0 [fmt:SRGGB10_1X10/1920x1080]"
     media-ctl -d /dev/media$m -V "\"sun6i-mipi-csi2\":0 [fmt:SRGGB10_1X10/1920x1080]"
     media-ctl -d /dev/media$m -V "\"sun6i-csi-bridge\":0 [fmt:SRGGB10_1X10/1920x1080]"
     media-ctl -d /dev/media$m -V "\"$isp\":0 [fmt:SRGGB10_1X10/1920x1080]"
     media-ctl -d /dev/media$m -V "\"$isp\":1 [fmt:YUYV8_1_5X8/1920x1080]"
   done

   /usr/bin/vision-stream-board --board a7z --codec h264 --qp 30 \
     --device /dev/video0 --enc /dev/video6 --isp-params /dev/video2 \
     --sensor-subdev /dev/v4l-subdev7 --vcm-i2c /dev/i2c-3 --name CSI-R \
     --device2 /dev/video1 --isp-params2 /dev/video4 \
     --sensor-subdev2 /dev/v4l-subdev3 --vcm-i2c2 /dev/i2c-4 \
     --npu-model /root/models/ssd_mobilenet_v1_quant.tflite \
     --port 5555 --width 1920 --height 1080 --fps 30
   ```
4. **Launch the PC Dear ImGui Viewer** (first-time setup: `uv venv tools/vision_demo/.venv && uv pip install --python tools/vision_demo/.venv/bin/python -r tools/vision_demo/requirements.txt`):
   ```bash
   ./tools/vision_demo/run_viewer.sh --host <board-ip> --port 5555
   ```
   Use the top bar to switch **Codec** (H.264 / H.265 / Raw NV12), **Camera** (Dual Stereo / CSI-R / CSI-L), **Detector** (Vivante NPU / CPU / Off), and click **Restart Stream**, or tune **ISP 602 BLC / RGB Gains / Exposure / Analog Gain / Focus / Test Pattern** live.

- **Camera & ISP Bring-Up Guide**: [docs/common/CAMERA_V4L2_GUIDE.md](docs/common/CAMERA_V4L2_GUIDE.md)
- **Wi-Fi Vision Demo, Staged Compressed Examples & ISP Calibration App (A7Z / A7A / A5E)**: [`tools/vision_demo/README.md`](tools/vision_demo/README.md) (How-To & `CUBV` v1 protocol), [`tools/vision_demo/compressed_examples.py`](tools/vision_demo/compressed_examples.py) (6 staged raw/H.264/H.265 examples with `ffprobe` + PSNR/SSIM), [`tools/vision_demo/run_viewer.sh`](tools/vision_demo/run_viewer.sh) (Python Dear ImGui PC viewer + live ISP 602 calibration + SSH board validator [`board_validator.py`](tools/vision_demo/board_validator.py)), and Buildroot package [`project-cubie-a5e/package/vision-stream/`](project-cubie-a5e/package/vision-stream/) (`BR2_PACKAGE_VISION_STREAM=y` -> `/usr/bin/vision-stream-board`, `/usr/bin/vision-stream-py`, `/usr/bin/cam_check`, `/usr/bin/csi-enc-zerocopy` baked into `sdcard.img`)
- **`libcamera` `sun60i-isp` Pipeline & IPA Patch**: [0001-libcamera-add-sun60i-isp-pipeline-handler-and-IPA.patch](project-cubie-a5e/board/radxa/cubie_a7a/patches/packages/libcamera/0001-libcamera-add-sun60i-isp-pipeline-handler-and-IPA.patch)
- **Hardware Video Encoder Guide (H.264 / H.265)**: [docs/common/A733_VE_ENCODER_GUIDE.md](docs/common/A733_VE_ENCODER_GUIDE.md)
- **Silicon Bring-Up Logs & Captures**: [logs/a7a-ve-enc-20261114/RESULTS.md](logs/a7a-ve-enc-20261114/RESULTS.md)

---

## 🧠 Mainline Open-Source NPU Stack: Allwinner T527 (A5E) & A733 (A7A)

A single flexible, **100% open-source mainline Linux 7.1 `etnaviv` DRM + Mesa 26.1.7 Teflon + PPU Shader** stack replaces proprietary vendor `galcore`/VIPLite/ACUITY blobs across **both** Allwinner VIP9000 platforms — letting you run standard `.tflite` models directly, swap kernels freely, share zero-copy `dma-buf` frames with V4L2/ISP/Cedrus H.264/H.265, and dispatch custom PPU compute shaders via `/dev/dri/renderD128`:

| Platform / Silicon | Compute Engines | Key Mainline Bring-Up Milestones |
| :--- | :--- | :--- |
| **Cubie A5E — Allwinner T527 / A527**<br>`VIP9000Nano-SI+` (`0x9000` rev `0x9003`, `0x10000016`, **2.0 TOPS**) | **6 NN cores**, **2 TP cores**, **1 PPU shader**, 512 KB VIP SRAM | Standard MMUv2 PTA (`0x00388..0x003a8`); shares mainline `etnaviv` + Mesa Teflon stack with feature-gated A733 patches |
| **Cubie A7A / A7Z — Allwinner A733**<br>`VIP9000Nano-DI` (`0x9000` rev `0x9202`, `0x1000003b`, `HW_V83`, **3.0 TOPS**) | **8 NN cores**, **`TP_ENGINE = 0`**, **1 PPU shader**, 512 KB VIP SRAM | **Operational** on Linux 7.1 `PREEMPT_RT` @ **`1008 MHz`** (`GIC_SPI 65`, `40–43 °C`, 0 hangs): `SYSCTRL 0x03000008` bit 1 claimed via `allwinner,sram`, `MODE1_K` PDMODE + `MTLB[0]` VIP SRAM + 36-word `initcmd`, Mesa `HW_V83` 192-byte descriptor (`cubie-npu-26.1`), native per-channel INT8, `NN+SP` `FP21` LUT for SiLU, and PPU `ETNA_JOB_TYPE_SH` shaders. **6/6 `npu-smoke-test` bit-exact**, **`probe_logistic`/`probe_silu` `0.12 ms` (`Cosine 1.000000`)**, **`MobileNetV1` 3.6 ms (`Cosine 0.999958`)**, **`MobileNetV2` 4.3 ms (`Cosine 0.999863`)**, **`SSD-MobileNetV1` 9.7 ms (`Cosine 0.999981`)**, **`InceptionV1` 8.7 ms (`Cosine 0.999999`)**, **`YOLOv8n INT8` 25.8 ms**, and **V4L2 `/dev/video0` → PRIME → NPU** (`0.803 ms`, zero-copy) |

### NPU Performance Comparison: Mesa Teflon (A733) vs. Allwinner Vendor VIPLite vs. NXP i.MX8M Plus

Mainline `etnaviv` + [Mesa Teflon (`tcmichals/mesa-cubie`)](https://github.com/tcmichals/mesa-cubie) vs. Radxa/Allwinner's published closed VIPLite `.nb` numbers (`A733`, 3.0 TOPS) and upstream Mesa Teflon on NXP i.MX8M Plus (`VIP8000` / `VIPNano-SI+`, 2.3 TOPS). All A733 Mesa measurements below are pinned to Cortex-A76 CPU 7 on Cubie A7Z v2 (Linux 7.1 `PREEMPT_RT`):

| Model (Quantized INT8/UINT8) | Mainline Mesa Teflon (`A733`, CPU 7) | Allwinner VIPLite `.nb` (`A733`, Radxa Zoo) | NXP i.MX8MP Mesa Teflon (Freescale `VIP8000`) | Primary Remaining Gap vs. Allwinner `A733` |
| :--- | ---: | ---: | ---: | :--- |
| **MobileNetV1 (224×224)** | **3.6 ms** (`Cosine 0.999958`) | 1.80 ms | ~7.90 ms | All on the NPU; the gap is in how the jobs are built (tiles, VIP SRAM use, cost per job), not broken down |
| **MobileNetV2 (224×224)** | **4.3 ms** (`Cosine 0.999863`) | 2.00 ms | — | Same (`0` ops on the CPU) |
| **SSD-MobileNetV1 (300×300)** | **9.7 ms** (`Cosine 0.999981` pre-NMS) | — | ~24.4 ms (`SSDLite MobileDet`) | 6 `CONV_2D` declined, boundary transposes |
| **InceptionV1 (224×224)** | **8.7 ms** (`Cosine 0.999999`) | — | — | `MAX_POOL_2D`: 4 on the NN engine, 9 as CPU steps inside the NPU graph |
| **YOLOv8n (640×640 INT8), network only** | **~20.3 ms** | 12.60 ms | ~33 ms (`YOLOX` reference) | SiLU as separate jobs (up to ~9 ms; the vendor fuses it, with per-tensor weights); `RESIZE×2` and `MAX_POOL×3` as CPU steps inside the NPU graph |
| **YOLOv8n with box decoding on the CPU** | **25.8 ms** (right detections on a photo) | — | — | Box decoding is only 0.25 ms; the rest is the NPU part with its CPU steps (see below) |

The vendor times in the table are published by Radxa, not measured here. Two of Radxa's other published times were checked on our A7Z with the vendor system (5.15.147, VIPLite 2.0.3.4, NPU at 1008 MHz, CPU 7, 100 runs, median, 2026-12-17) and hold within about 5 %: YOLOv5s 20.05 ms on the NPU and 20.6 ms for the whole run (published 20.1), ResNet50 7.6 and 8.1 ms (published 7.3). The input copy is not in these times. Allwinner's model compiler (VeriSilicon ACUITY) was not run. Its licence forbids to disassemble, decompile or reverse engineer the software, and we did not want to risk that for an open-source driver. The download was deleted unused (owner, 2026-12-17). The vendor's YOLOv8n time is for the NPU part only; whether its network is cut at the same point as ours is not known.

### Speed history ([`tcmichals/mesa-cubie`](https://github.com/tcmichals/mesa-cubie))

1. **Gate 3a (Done, corrected 2026-12-16)**: Native `HW_V83` per-channel INT8 + `AVERAGE_POOL_2D` + 57× YOLOv8n SiLUs fused into `NN+SP` (`256-entry FP21` LUT) + `ETNA_JOB_TYPE_SH` PPU shaders (`LUT`/`COPY`) (correction 2026-12-16: the fused LUT did not run, so the YOLOv8n times of Gates 3a and 3b are withdrawn).
2. **Gate 3b (Done — Silicon Verified 2026-12-16)**: 512 KB VIP SRAM `FULL_CACHE`, native `HW_V83` stride 2 without the CPU reshuffle, and `PAD` folded into the next convolution (`YOLOv8n` time withdrawn, see Gate 3a; `MobileNetV1`: `5.2 → 3.9 ms`).
3. **Gate 3c (YOLOv8n 65.2 → 25.8 ms, 15 subgraphs → 1, InceptionV1 19.3 → 8.7 ms)**: channel slices as address offsets, LUTs and copies on the NN engine, tile size per layer, stride-2 max pooling on the NN engine, small graph parts left to the CPU, faster CPU max pooling and 2× resize.
4. **Speed work stops here (2026-12-18)**: about twice the vendor's times is good enough for this project. The open speed items (SiLU fused into the convolution, resize and stride-1 max pooling on the NPU, intermediate tensors in VIP SRAM) are left to Mesa developers; they are listed in [TODO.md](TODO.md). Work from here is correctness and accuracy.
- **Automated Regression Bench**: [`testing/npu_sweep.py`](testing/npu_sweep.py) validates every invoke (cosine + determinism), model switching, leak checks, and kernel logs against [`testing/npu_matrix.json`](testing/npu_matrix.json).
- **`etnaviv.ko` `rmmod` / `insmod` Reload (`PD_NPU`)**: Built-in load works cleanly (with `etnaviv_open` NULL guard in place); unloading `etnaviv` powers off `PD_NPU`, requiring `PD_NPU` re-init on module reload.
- **Supported NPU: the Allwinner A733 only** (Cubie A7A, A7Z). The T527 (Cubie A5E) has a different NPU and is not tested with this stack; it is done if someone asks for it.
- **Need the vendor's NPU speed on mainline Linux? Available as a service.** This project stays on the open-source stack. Allwinner's own stack could run on these mainline images: its kernel driver `vipcore` is open source (MIT/GPL, in Radxa's BSP) and would be ported to Linux 7.1, with Allwinner's VIPLite library added by the customer. It runs models compiled with Allwinner's ACUITY toolkit (`.nb` files), which the customer licenses from Allwinner. Porting and testing on the A733 can be done on request: open a GitHub issue.

### NPU Documentation & Storyline
- **The One NPU Guide (T527 & A733 — Hardware, Build, Op/Driver Map, Gap Plan & Test Bench)**: [docs/common/NPU_ACCELERATION_GUIDE.md](docs/common/NPU_ACCELERATION_GUIDE.md)
- **Hackster.io Flagship (Flexible Linux 7.1 + Mesa Teflon + Zero-Copy Vision Pipeline How-To)**: [docs/articles/hackster_a733_vip9000_npu_etnaviv_teflon.md](docs/articles/hackster_a733_vip9000_npu_etnaviv_teflon.md)
- **Blog Part 6 (Use Cases — NN Cores vs. PPU Shaders vs. ARM NEON vs. RISC-V E902)**: [docs/articles/part6_a733_npu_nn_vs_shaders_best_uses.md](docs/articles/part6_a733_npu_nn_vs_shaders_best_uses.md)
- **Blog Part 7 (203 FPS MobileNetV1 & the 10 Driver and Software Bugs We Solved)**: [docs/articles/part7_a733_npu_silicon_debugging_problems_solved.md](docs/articles/part7_a733_npu_silicon_debugging_problems_solved.md)
- **Mesa 26.1.7 Teflon Source Tree (A733 & T527, `MESA3D_OVERRIDE_SRCDIR`)**: [`tcmichals/mesa-cubie` (`cubie-npu-26.1`)](https://github.com/tcmichals/mesa-cubie)
- **Standalone PPU Compute Tool**: [npu_ppu_compute_test.c](project-cubie-a5e/board/radxa/cubie_a7a/src/npu_ppu_compute_test.c)
- **Zero-Copy V4L2/CMA `dma-buf` PRIME → NPU Tool**: [npu_v4l2_dmabuf_test.c](project-cubie-a5e/board/radxa/cubie_a7a/src/npu_v4l2_dmabuf_test.c)

---

## 🌡️ Thermal Sensors (THS) & CPUFreq DVFS

Both boards report CPU, GPU, and DRAM temperatures through mainline `sun8i_thermal` (`/sys/class/thermal/thermal_zone*/temp` and `hwmon`).

| Parameter | Cubie A5E (A527 / T527) | Cubie A7A (A733) |
| :--- | :--- | :--- |
| **Sensors / Zones** | `ths0` + `ths1`: `cpu0`, `cpu4`, `gpu`, `ddr` | THS at `0x02522000`, 5 sensors: `cpu-big`, `ddr`, `npu`, `cpu-little`, `gpu` |
| **Clocks, IRQ & Calibration** | A523 CCU `bus-ths`, `gpadc0/1`; SID `0x38` & `0x44` | CCU `THS0_BGR` `0x0fe4`, `GPADC0_24M` `0x0fc0`; SPI 39 (IRQ 71); SID `0x44` |
| **CPUFreq & PMIC** | Pending ([CPUFREQ_DVFS_PLAN.md](docs/common/CPUFREQ_DVFS_PLAN.md)) | `ccu-sun60i-a733-cpu` (`0x08870000`, 26 MHz DCXO) + `axp20x-regulator` (AXP8191 `dcdc5`/`dcdc3`, `vf0400`: `416–1794 / 2002 MHz`, `800–1050 mV`) |
| **Trips & Cooling** | A523 DT; no cpufreq cooling yet | Passive 70 °C (`cpu-little`) / 90 °C (`cpu-big`/`gpu`/`npu`/`ddr`) via `cpufreq-cpu0` & `cpufreq-cpu6`; critical 110 °C |
| **Measured Thermals** | ~41–42 °C idle; **87 °C** (4 cores, no fan), ~47 °C with fan | ~29–39 °C idle; **61.4 °C** peak (3 min, 8 cores, fan fitted) |

- **A5E Thermal Results & Heatsink Plan**: [logs/a5e-thermal-20261111/RESULTS.md](logs/a5e-thermal-20261111/RESULTS.md), [CUBIE_A5E_HEATSINK.md](docs/platforms/CUBIE_A5E_HEATSINK.md)
- **A7A THS Bring-Up Notes**: [CUBIE_A7A_DEBUG_LOG.md](docs/platforms/CUBIE_A7A_DEBUG_LOG.md) (Milestone 22)

---

## 🛠️ Hardware Platform Comparison

| Hardware Feature | Radxa Cubie A5E | Radxa Cubie A7A | Radxa Cubie A7Z v2 *(Silicon Verified)* |
| :--- | :--- | :--- | :--- |
| **SoC** | Allwinner A527 / T527 | Allwinner A733 | Allwinner A733 |
| **Host CPU** | 8× Cortex-A55 @ 1.8 GHz | 2× Cortex-A76 + 6× Cortex-A55 | 2× Cortex-A76 + 6× Cortex-A55 |
| **Co-Processor** | XuanTie E906 (RV32IMAC, 32 GPRs) + HiFi4 DSP | XuanTie E902 (RV32EMC, 16 GPRs) | XuanTie E902 (RV32EMC, 16 GPRs) |
| **Co-Proc Memory** | SRAM A3 (32 KB) + DSP RAM (64 KB) | System SRAM A2 (192 KB usable at `0x40004000`; first 16 KB CPUS-only) | System SRAM A2 (192 KB usable at `0x40004000`; first 16 KB CPUS-only) |
| **System RAM** | 2 GiB / 4 GiB LPDDR4X | 4 GiB / 6 GiB LPDDR5 | LPDDR4 / LPDDR4X |
| **PMIC** | AXP717 / AXP323 | AXP318 / AXP8191 (`0x36`) | AXP318 / AXP8191 (`0x36`) |
| **MIPI CSI** | 1× 4-lane | 1× 4-lane (`MCSIB` / `i2c3`) | **2× 4-lane** (`MCSIB` / `i2c3` + `MCSIA` / `i2c4`) |
| **Storage / Expansion** | microSD / eMMC | microSD / eMMC / UFS / PCIe | 128 GB UFS 3.x (verified, `757 MB/s`) + microSD (video) + PCIe Gen 3 FPC (planned) |
| **Wi-Fi 6 / BT** | AIC8800D80 (SDIO) | AIC8800D80 (USB `a69c:8d80` → `8d81`) | AIC8800D80 (USB1, `PM0`/`PM1`) |
| **Base DTB** | `sun55i-a527-cubie-a5e.dtb` | `sun60i-a733-cubie-a7a.dtb` *(via `sun60i-a733.dtsi`)* | `sun60i-a733-cubie-a7z.dtb` *(via `sun60i-a733.dtsi`)* |

*(A configuration for Yuzuki Avaota A1 is also present in `project-cubie-a5e/configs/`, outside the primary test goal.)*

---

## 📢 Upstream Linux Kernel Submissions

Patch series, cover letters, and maintainer review tracking for `sun55i`/`sun60i` remoteproc and mailbox live in **[`upstream-remoteproc/`](upstream-remoteproc/)**:

| Series | Status | Lore Mailing List Thread | Notes |
| :---: | :---: | :--- | :--- |
| **RFC v1** | *Superseded* | [20260922034711.190253-1-tcmichals@gmail.com](https://lore.kernel.org/linux-sunxi/CAGb2v66_AaPnwErV72eF=KQ2k15spXA2UJcugnOcGcp5PAKVXw@mail.gmail.com/) | 7 patches; initial schema and driver feedback |
| **v2** | *Reviewed* | [20260927002021.797069-1-tcmichals@gmail.com](https://lore.kernel.org/linux-sunxi/20260927002021.797069-1-tcmichals@gmail.com/) | KUnit tests added |
| **v3** | *Superseded by v4* | [20261101185735.762559-1-tcmichals@gmail.com](https://lore.kernel.org/linux-sunxi/20261101185735.762559-1-tcmichals@gmail.com/) | 8 review replies resolved in v4 ([`v3/COMMENTS.md`](upstream-remoteproc/v3/COMMENTS.md)) |
| **v4** | **Sent 2026-12-21, under review** | [20261221165702.2096171-1-tcmichals@gmail.com](https://lore.kernel.org/linux-sunxi/20261221165702.2096171-1-tcmichals@gmail.com/) | Based on `next-20261218`; 60/60 board KUnit (66/66 UML), 100% line coverage, RT/lockdep/FAILSLAB + s2idle sleep sweep PASS; 6 Sashiko replies archived in [`v4/COMMENTS.md`](upstream-remoteproc/v4/COMMENTS.md) |
| **v5** | *On hold* | Awaiting v4 maintainer review | Workspace in [`upstream-remoteproc/v5/`](upstream-remoteproc/v5/) — holding pattern until human maintainers review v4 |

Design rationale and pre-submission gates: [`DESIGN_DECISIONS.md`](upstream-remoteproc/DESIGN_DECISIONS.md), [`UPSTREAM_LESSONS_LEARNED.md`](upstream-remoteproc/UPSTREAM_LESSONS_LEARNED.md), [`SUBMISSION_TRACKER.md`](upstream-remoteproc/SUBMISSION_TRACKER.md).

---

## 🧪 Verification Standards & Automated Silicon Sweep

| Check | Cubie A5E | Cubie A7A |
| :--- | :--- | :--- |
| **KUnit** | **60/60 PASS on v4** (board built-in & modules, 35 msgbox + 25 rproc; 66/66 UML) | `sun60i-isp` & `drm/etnaviv` Sunxi NPU KUnit suites added on `a7a_remoteproc_camera_usb` |
| **Full Board Sweep** | **PASS on v4** (2026-12-20/21: 3 profiles + 100 stop/start cycles + 5 crash recoveries + 10 rebinds + s2idle sleep check, 0 failures) | `--target a7a` covers E902 remoteproc only |
| **Driver Coverage** | **100% line coverage** on both drivers (v4, UML + board merged) | Not yet recorded |
| **RT / Lockdep / `W=1`** | **Done on v4** (PREEMPT_RT + PREEMPT + `PROVE_LOCKING` + `DEBUG_ATOMIC_SLEEP` + `FAILSLAB`, GCC + clang `W=1`, sparse `C=2`, checkpatch, `dt_binding_check`) | Pending for A7A-only patches |

Run the automated sweep over SSH/serial (results in [test_sweep_results.md](test_sweep_results.md) and [the wiki page](wiki/Full-Sweep-Tests.md)):

```bash
# Radxa Cubie A5E (XuanTie E906)
python3 tools/run_full_sweep.py --target a5e --ip <board-ip>

# Radxa Cubie A7A (XuanTie E902)
python3 tools/run_full_sweep.py --target a7a --ip <board-ip>
```

The sweep validates KUnit suites, sysfs ELF lifecycle, trap/crash capture (`0xDEADF00D`), VirtIO RPMsg (1,000-pkt ping + 100k stress), UIO/FreeRTOS/DRAM profiles, and clean `dmesg`.

---

## 🚀 Quick Start: Kernel Trees, Building & Flashing

### 1. Kernel Trees & Branches

Set per board in `bld.<board>/local.mk` by `tools/setup_workspace.sh`:

| Board | Kernel Tree | Branch | Purpose |
| :--- | :--- | :--- | :--- |
| **Cubie A5E** | `linux-v4-71` (worktree of `linux-cubie`) | `cubie-linux-7.1` | sun55i remoteproc and message box (v4 sent 2026-12-21; v5 on hold) |
| **Cubie A7A & A7Z v2** | `linux-cubie` | `a7a_remoteproc_camera_usb` | Unified A733 image (`sun60i-a733.dtsi`, U-Boot `${fdtfile}` auto-DTB): E902 remoteproc, NPU, camera/ISP/VPU, USB, AXP8191 DVFS |

*(Pre-cleanup material from 2026-11-07 is preserved on [`archive/pre-cleanup-20261107`](https://github.com/tcmichals/cubie-a5e/tree/archive/pre-cleanup-20261107).)*

### 2. Initialize, Sync & Build SD Card Images

```bash
git clone --recursive git@github.com:tcmichals/cubie-a5e.git
cd cubie-a5e
./tools/setup_workspace.sh

# Multi-PC sync helper (status | push | pull | rebuild)
./tools/sync_kernel.sh status

# Build full Buildroot SD card images
make -C bld.a5e    # -> bld.a5e/images/sdcard.img
make -C bld.a7a    # -> bld.a7a/images/sdcard.img

# Flash to microSD (verify /dev/sdX carefully)
sudo dd if=bld.a7a/images/sdcard.img of=/dev/sdX bs=4M conv=fsync status=progress
sync

# Run the automated 8-subsystem Cubie A7Z v2 hardware validation suite (~7 s)
python3 testing/test_a7z_validation.py --host root@<board-ip>
```

- **Automated A7Z v2 Validation Suite**: [`testing/test_a7z_validation.py`](testing/test_a7z_validation.py) — end-to-end verification of DTB/8-core/THS thermals, onboard 128 GB UFS 3.x throughput, Wi-Fi 6, XuanTie E902 `remoteproc0`, 3.0 TOPS NPU (6/6 bit-exact), concurrent dual-IMX214 TDM200 + Hardware ISP 602 1080p NV12 (`97.30 FPS` combined), dual closed-loop 3A (`/usr/bin/a733-isp-3a`), and Cedrus H.264/H.265 M2M.

---

## 📁 Repository Structure

```text
cubie-a5e/
├── AGENTS.md                    # Entry point for AI tools; rules live in .agents/rules/
├── TODO.md                      # Single centralized task tracker
├── upstream-remoteproc/         # Upstream RemoteProc & Mailbox patch series (v1–v5) and lore logs
├── aic8800-rfcv3/               # AIC8800 Wi-Fi 6 RFC v3 driver (SDIO for A5E, USB for A7A)
├── project-cubie-a5e/           # Buildroot BR2_EXTERNAL (boards, configs, dts-overlay, packages)
├── firmware/                    # Co-processor firmware (common HAL, bare-metal/FreeRTOS E906/E902, HiFi4 DSP)
├── testing/                     # Automated hardware benches (npu_sweep.py, camera_sweep.py, test_a7z_validation.py)
├── tools/                       # run_full_sweep.py, sweep_gcov.py, sync_kernel.sh, setup_workspace.sh, vision_demo/
├── logs/                        # Dated hardware test and benchmark logs
├── wiki/                        # Generated sweep reports
└── docs/                        # Architecture, platform, subsystem guides, and engineering articles
```

---

## 📖 Documentation Index

### Architecture & Subsystem Guides
- **[Linux RemoteProc and Mailbox Driver Guide](docs/architecture/LINUX_REMOTEPROC_AND_MAILBOX_DRIVER_GUIDE.md)** — Lifecycle state machines, SMP concurrency, and MMIO mapping.
- **[Allwinner A733 Camera & Hardware ISP Guide](docs/common/CAMERA_V4L2_GUIDE.md)** — MIPI CSI-2, V4L2 Media Controller, zero-copy CMA, and ISP 602 (`sun60i-isp`) + `libcamera` (§10 covers the Wi-Fi Vision Demo & ISP Calibration App).
- **[Wi-Fi Vision Demo & ISP Calibration How-To](tools/vision_demo/README.md)** — `CUBV` v1 protocol, staged raw/H.264/H.265 examples ([`compressed_examples.py`](tools/vision_demo/compressed_examples.py)), Dear ImGui PC viewer ([`run_viewer.sh`](tools/vision_demo/run_viewer.sh)), and SSH board validator ([`board_validator.py`](tools/vision_demo/board_validator.py)).
- **[Allwinner A733 Video Encoding Guide](docs/common/A733_VE_ENCODER_GUIDE.md)** — Cedrus H.264/H.265 encoder (`0x01c10000`) and zero-copy CSI → VE `dma-buf` pipelines.
- **[Allwinner A733 / T527 3.0 TOPS NPU Guide](docs/common/NPU_ACCELERATION_GUIDE.md)** — The one NPU guide: `etnaviv` DRM, Mesa 26.1.7 Teflon (`0001`–`0015`), op/driver map, gap plan, and `npu_sweep.py` bench.
- **[AIC8800 Wi-Fi 6 Subsystem Guide](docs/common/WIFI_AIC8800_GUIDE.md)** — `aic8800-rfcv3` SDIO/USB architecture, `aic_load_fw` lifecycle, and active `wireless-next` v5 upstream work.
- **[Allwinner A733 USB Board Guide](docs/platforms/ALLWINNER_A733_USB_DWC3_INTEGRATION_GUIDE.md)** — Cubie A7A/A7Z USB topology, power rails, FE1.1S hub (`linux-sunxi` lore = SoC SSOT).
- **[Boot Architecture & Disk Layout (A527 & A733)](docs/buildroot/BOOT_AND_DISK_LAYOUT.md)** — BROM offsets, partition geometry, and `genimage.cfg` / `boot.cmd` rules.
- **[CPUFreq / DVFS Plan](docs/common/CPUFREQ_DVFS_PLAN.md)** — A733 AXP8191 & A527 OPP/speed-binning roadmap.

### Platform References & Debug Logs
- **[Cubie A7Z v2 How-To: Linux on UFS + MicroSD Video Recording](docs/platforms/CUBIE_A7Z_V2_VIDEO_UFS_HOWTO.md)** — Unified A733 boot, UFS OS flashing, microSD `ext4`/`exFAT` alignment & writeback tuning, and power-loss-safe segmented H.264/H.265 recording.
- **[Cubie A7A Chronological Hardware Debug Log](docs/platforms/CUBIE_A7A_DEBUG_LOG.md)** — Rail sequencing, PMIC registers, PHY tuning, and peripheral bring-up.
- **[Allwinner Heterogeneous RISC-V Reference](docs/platforms/ALLWINNER_HETEROGENEOUS_RISCV_REFERENCE.md)** — E906 (T527) & E902 (A733) silicon comparison, clocks/resets, stock BL31 (`scp.fex` removal), rebuild steps, and DRAM glitch findings (§13).
- **[Cubie A7A Platform Specification & Resolved Issues](docs/platforms/CUBIE_A7A_PLATFORM_GUIDE.md)** — Hardware specs, GICv3, USB DWC3, watchdog, and bring-up fixes (§9).

---

## 📚 Engineering Articles: Heterogeneous RISC-V on Allwinner Silicon

| Part | Title & Focus | Platform | Links |
| :---: | :--- | :--- | :--- |
| **1** | **Architecture and Memory-Mapped Debugging** — *T527 register maps, SRAM/TCM boot windows, JTAG-less DMEM debugging.* | Cubie A5E | [Hackster.io](https://www.hackster.io/MichalsTC/unlocking-the-xuantie-risc-v-core-on-allwinner-t527-part-1-976063) • [Local](docs/articles/part1_heterogeneous_riscv_intro_architecture.md) |
| **2** | **Linux `remoteproc` Driver & Verification Suite** — *`sunxi_rproc.c`, `.resource_table` trace buffers, 6-test suite.* | Cubie A5E | [Hackster.io](https://www.hackster.io/MichalsTC/bringing-up-heterogeneous-risc-v-on-allwinner-socs-part-2-53deb8) • [Local](docs/articles/part2_building_remoteproc_and_hardware_proof.md) |
| **3** | **Ultra-Low-Latency IPC: Linux to RISC-V Messaging** — *Hardware mailbox doorbells, zero-copy SRAM rings, VirtIO RPMsg.* | Cubie A5E | [Local](docs/articles/part3_baremetal_firmware_ipc_and_coroutines_intro.md) |
| **4** | **C++20 Coroutines vs. FreeRTOS on Bare-Metal RISC-V** — *HALO optimization, 19× context-switch speedup.* | Cubie A5E | [Local](docs/articles/part4_deep_dive_baremetal_cpp_coroutines.md) |
| **5** | **MicroPython on Both Processors** — *Interactive MicroPython on E906, dynamic pin muxing, binary telemetry.* | Cubie A5E | [Blog Post](https://allthingsembedded.blogspot.com/2026/10/micropython-on-e906.html) • [AbstractX](https://github.com/tcmichals/AbstractX/tree/main/docs/articles/micropython-on-e906) |
| **6** | **Heterogeneous RemoteProc: Cubie A7A (E902) vs. A5E (E906)** — *Cache hazards, BL31 un-gating, unified FreeRTOS port.* | A7A vs A5E | [Blog Post](https://allthingsembedded.blogspot.com/2026/10/heterogeneous-risc-v-remoteproc-across.html) • [Local](docs/articles/part5_a733_e902_remoteproc_and_heterogeneous_comparison.md) |
| **Feature** | **Turning an 8-Core Desktop Processor into a Real-Time Robotics & Industrial Engine** — *E902/E906 unlock, `scp.fex` discovery, 16 KB SRAM trap, sub-15 µs IPC, H.265 & NPU roadmap.* | A7A & A5E | [Local](docs/articles/hackster_a733_e902_remoteproc.md) |
| **Feature (NPU)** | **Freeing the 3.0 TOPS NPU on the Allwinner A733 (`etnaviv` + Mesa Teflon + Zero-Copy Video)** — *8× NN cores vs. PPU shaders vs. `TP_ENGINE=0`, MMUv2 PDMODE, `HW_V83` silicon findings, community Q&A & 3 SVG diagrams.* | Cubie A7A | [Local](docs/articles/hackster_a733_vip9000_npu_etnaviv_teflon.md) |
| **8** | **Cubie A7Z on Linux 7.1: 97 FPS Dual ISP & 197 FPS Open NPU** — *One unified A733 SD image (A7A + A7Z v2), dual 4-lane IMX214 → TDM200 + ISP 602 NV12, dual 3A, 128 GB UFS 3.x (`757 MB/s`), and cross-NPU comparison.* | A7Z v2 & A7A | [Hackster.io](https://www.hackster.io/MichalsTC/cubie-a7z-on-linux-7-1-97-fps-dual-isp-197-fps-open-npu-119242) • [Local](docs/articles/part8_one_image_multiple_a733_boards_boot_script.md) |
| **Blog 7** | **Inside an Edge AI Chip: NN Cores, Shaders, and Why You Need Both** — *Plain-English guide to NN MAC arrays, 256-thread PPU shaders, and best-use workload mapping across NPU, ISP, VE, CPU & RISC-V.* | Cubie A7A | [Local](docs/articles/part6_a733_npu_nn_vs_shaders_best_uses.md) |
| **Blog 8** | **Freeing the Allwinner A733 3.0 TOPS NPU on Mainline Linux 7.1: 203 FPS MobileNetV1 & the 10 Driver and Software Bugs We Solved** — *`SYSCTRL 0x03000008` VIP SRAM ownership, `MODE1_K` PDMODE, `1008 MHz` clocks, `HW_V83` 192-byte extended descriptors, 6.3× cached NEON `TP_ENGINE=0` transpose, PPU shaders & V4L2 PRIME.* | Cubie A7A | [Local](docs/articles/part7_a733_npu_silicon_debugging_problems_solved.md) |
| **Draft** | **Two Ways to Run a Neural Network on the Allwinner A733: the Vendor Compiler and Mesa Teflon** — *How ACUITY/VIPLite and TensorFlow Lite/Teflon/etnaviv work, why the vendor is faster, and how the gap is being closed.* | Cubie A7A & A7Z | [Local](docs/articles/part10_a733_npu_vendor_compiler_vs_mesa_teflon.md) |

---

## 🤝 Acknowledgments & Credits

- **[The Linux-Sunxi Community](https://linux-sunxi.org/)**: Documentation, mainline porting, and hardware reverse engineering.
- **[YuzukiHD](https://github.com/YuzukiHD)**: [SyterKit](https://github.com/YuzukiHD/SyterKit) and [FreeRTOS-HIFI4-DSP](https://github.com/YuzukiHD/FreeRTOS-HIFI4-DSP) references.
- **[Radxa](https://radxa.com/)**: Engineering the Cubie A5E, Cubie A7A, and Cubie A7Z boards.
- **Linux Kernel RemoteProc & Mailbox Maintainers**: Architectural reviews and feedback.


## License

- **Repository (`cubie-a5e` firmware, Buildroot configs, scripts, CAD generators, and documentation)**: **GNU General Public License v3.0 or later (`GPL-3.0-or-later`)** — see [LICENSE](LICENSE).
- **Linux kernel drivers and patches** (in `linux-cubie` and kernel patch directories): **`GPL-2.0-or-later`** (or `GPL-2.0-only` where required by the upstream kernel subsystem) for full mainline Linux compatibility.
- **Mesa 3D (`etnaviv` / Teflon NPU tree [`tcmichals/mesa-cubie`](https://github.com/tcmichals/mesa-cubie))**: **`MIT`** (matching upstream Mesa 3D).
