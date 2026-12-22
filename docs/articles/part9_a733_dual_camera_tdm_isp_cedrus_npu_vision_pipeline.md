# Dual 1080p30 Stereo Cameras, TDM200 Hardware ISP 602, Cedrus H.264/H.265 & 3.0 TOPS Open-Source NPU on Mainline Linux 7.1 (Cubie A7Z v2)

*Part 9 of the Allwinner Mainline Linux & Heterogeneous Silicon Series — Radxa Cubie A7Z v2 (Allwinner A733, `PREEMPT_RT`)*

---

## 1. The Goal: Zero Vendor Blobs, Four Hardware Engines, Three Little Cores

Most single-board computer camera and AI demos rely on a frozen vendor Linux 5.15 BSP stitched together from closed-source binary blobs: proprietary `sunxi-vin` camera stacks, closed `libISP` tuning libraries, `/dev/cedar_dev` (`CedarX`) video encoders, and offline-compiled `VIPLite` / Acuity `.nb` NPU binaries tied to a single SoC revision.

On the **Radxa Cubie A7Z v2** (Allwinner A733, 65 × 30 mm), we replaced the **entire** vision and AI stack with **100% open-source mainline Linux 7.1 (`PREEMPT_RT`) + Mesa 26.1.7 Teflon** — and verified all four hardware engines running simultaneously over 5 GHz Wi-Fi 6:

- **2× 4-lane Sony IMX214 cameras** (`CSI-R` + `CSI-L`) streaming **1080p30 simultaneously** through a **single Hardware ISP 602** via **TDM200** time-division multiplexing
- **Zero-copy `dma-buf` Cedrus V4L2 M2M H.264 & H.265 encoding** (`30.0 + 30.1 FPS`, **0 drops**, **0 P-frame decode errors**)
- **3.0 TOPS Vivante `VIP9000Nano-DI` NPU** running standard `.tflite` (`SSD-MobileNetV1` @ **26.4–27.1 ms**) via mainline `etnaviv` DRM + Mesa Teflon
- **Confined to just 3 Cortex-A55 cores (`cpu0–cpu2`, ~15–16% total CPU, ~38–42 °C)** — leaving **5 full cores (`3× Cortex-A55` + `2× Cortex-A76`)** completely free for real-time flight control, SLAM, or E902 RISC-V IPC.

![Cubie A7Z v2 Live Dual-Camera 1080p30 H.264 + Vivante NPU + ImPlot Telemetry Demo](media/a7z_vision_demo_live.gif)

*Live 10-second feature tour (also available as [H.264 MP4](media/a7z_vision_demo_live.mp4)): dual 1080p30 H.264 + live Vivante NPU bounding boxes (`tv 0.73`, `chair 0.67`), live `V4L2_CID_TEST_PATTERN` Color Bars switch (zero stream restart), live 180° rotation with synchronized bounding boxes, and live Analog Gain adjustment with real-time ImPlot bitrate, latency, CPU %, and temperature graphs.*

| Dear ImGui PC Viewer (Telemetry & Live ISP 602 Controls) | 1080p Hardware ISP 602 + NPU Annotated Still (`CSI-R`) |
| :---: | :---: |
| ![A7Z v2 Dear ImGui Viewer](media/a7z_vision_demo_app.jpg) | ![A7Z v2 1080p ISP 602 Still](media/a7z_csi_r_isp602_1080p.jpg) |

---

## 2. End-to-End Zero-Copy Architecture

Every pixel stays in contiguous CMA memory (`dma-buf`) from the MIPI CSI-2 receiver through TDM200, Hardware ISP 602, and into the Cedrus VPU encoder — the ARM cores never `memcpy` 1080p video frames just to encode them:

```mermaid
flowchart LR
  subgraph SENSORS["2× Radxa Camera 13M 214 (4-Lane MIPI CSI-2)"]
    CAM0["IMX214 CSI-R (i2c-3)\n1920×1080 RAW10 @ 30 FPS"]
    CAM1["IMX214 CSI-L (i2c-4)\n1920×1080 RAW10 @ 30 FPS"]
  end

  subgraph FRONTEND["Mainline MIPI + CSI Frontend"]
    DPHY["phy-sun55i-a523-mipi-dphy\n+ sun6i-mipi-csi2 + sun6i-csi-bridge"]
    TDM["Allwinner TDM200 (0x05908000)\nOffline Time-Division Multiplexer"]
    ISP["Hardware ISP 602 (sun60i-isp)\nch0 + ch1 NV12, 3A params/stats"]
  end

  subgraph ACCEL["Zero-Copy Hardware Accelerators"]
    VPU["Cedrus V4L2 M2M (0x01c10000)\nH.264 / H.265 (V4L2_MEMORY_DMABUF)"]
    NPU["VIP9000Nano-DI 3.0 TOPS (0x03600000)\netnaviv DRM + Mesa 26.1.7 Teflon"]
  end

  subgraph HOST["Board Streamer (3× A55 Cores 0–2) → Wi-Fi 6"]
    TX["vision-stream-board (CUBV/1 TCP)\nAIC8800D80 5 GHz 80 MHz (390 Mbps)"]
    PC["PC Viewer (Dear ImGui + ImPlot)\nLive Video + NPU + ISP 602 Control"]
  end

  CAM0 --> DPHY
  CAM1 --> DPHY
  DPHY --> TDM --> ISP
  ISP -->|"dma-buf NV12 (0 memcpy)"| VPU --> TX --> PC
  ISP -->|"NV12 → RGB300 async"| NPU -->|"JSON Detections"| TX
  PC -->|"Live ISP_PARAMS / Focus / Test Pattern"| TX
```

---

## 3. How the Drivers Work on Mainline Linux 7.1

### 3.1 Dual-Camera TDM200 + Hardware ISP 602 (`sun60i-isp`)

The Allwinner A733 exposes two 4-lane MIPI CSI-2 ports (`MCSIB` on `i2c-3` and `MCSIA` on `i2c-4`), but has **one** Hardware ISP 602 (`0x05900000`). To process both stereo cameras into demosaiced, white-balanced 1080p NV12 simultaneously, the SoC puts a **TDM200** (`0x05908000`, `GIC_SPI 134`) time-division multiplexer in front of the ISP.

In our mainline `sun60i-isp` driver (`drivers/media/platform/sunxi/sun60i-isp/sun60i_isp.c`):

- **Offline TDM mode (`tdm_offline=1` default)**: Each incoming MIPI CSI-2 channel (`ch0` = CSI-R, `ch1` = CSI-L) writes its RAW10 frame into a per-channel TDM ring buffer in DRAM. TDM200 then arbitrates frame-by-frame access into the single ISP 602 pipeline (`ch0` frame → ISP → `video0` NV12, `ch1` frame → ISP → `video1` NV12), swapping per-channel ISP register contexts (`ISP_LOAD_DRAM` / `ISP_SAVE_DRAM`) automatically between frames.
- **Standard V4L2 metadata nodes (`rkisp1` / `mali-c55` style)**: Each ISP channel exposes a `sun60i-isp-params` (`V4L2_BUF_TYPE_META_OUTPUT`) node for BLC, WB gains, CCM, and gamma, plus a `sun60i-isp-stats` (`V4L2_BUF_TYPE_META_CAPTURE`) node delivering hardware AE, AWB, and HIST0 histograms every frame.
- **Closed-loop 3A (`a733-isp-3a`)**: In our lit-scene dual-camera sweep (`testing/camera_sweep.py`), **both** `CSI-R` and `CSI-L` converged AE in **21 frames** (`grey-world error 0.033`, luma noise `sigma Y = 2.11`) with **4/4 TDM200 checks PASS** (`0 rx_fe` errors, exact `rx`/`tx`/`isp` frame parity).
- **Compliance & KUnit**: All **6/6 V4L2 video & metadata nodes** (`/dev/video0..5`) pass **`v4l2-compliance` 49/49 (0 failed)**, backed by an in-tree `sun60i-isp` KUnit test suite (`3fe8aab25ad2`).
  - *Note on `v4l2-compliance 1.32.0 -m /dev/media*`*: Inspecting `libv4l-1.32.0/utils/v4l2-compliance/v4l2-test-subdevs.cpp` confirmed the 5 tool-reported subdev failures are `v4l2-compliance 1.32.0` quirks rather than driver bugs: 4× `checkMBusFrameFmt()` rejecting `width=0, height=0` on `MEDIA_BUS_FMT_METADATA_FIXED` (`0x7001`, identical to mainline `rkisp1-isp.c` and `c3-isp-core.c`), and 1× `node->enum_frame_interval_pad >= 0` tripping on the second frame size of multi-mode mainline `imx214`.

### 3.2 Zero-Copy Hardware H.264 & H.265 (`sunxi-cedrus`)

The A733 Video Engine (`0x01c10000`, `GIC_SPI 80`) runs through our V4L2 M2M `sunxi-cedrus` encoder driver (`cedrus_enc_h264.c` & `cedrus_enc_h265.c`), importing `sun6i-csi-capture` NV12 buffers directly via `V4L2_MEMORY_DMABUF`:

- **Standalone silicon throughput (A7Z v2)**: **62.97 FPS** 1080p H.264 and **72.62 FPS** 1080p H.265/HEVC at ~4–6% CPU.
- **The H.264 P-frame corruption bug we solved (`79dd1293347f`)**: On A733, the VE writes a quarter-resolution subpixel reference buffer (`~w * h / 4`, matching H.265). The legacy H.264 buffer-size formula allocated only ~50 KiB at 1080p, overflowing straight into the adjacent CMA reconstruction buffer and corrupting P-frames. Raising `h264_buffer->subpix_size` to `ALIGN(w * h / 4 + SZ_16K, SZ_4K)` eliminated the corruption completely — verified with **0 `ffmpeg -v error` decode errors across 3,123+ live I/P frames** on both `CSI-R` and `CSI-L`.

### 3.3 Open-Source 3.0 TOPS NPU (`etnaviv` DRM + Mesa 26.1.7 Teflon)

The A733's `VIP9000Nano-DI` (`0x9202`, `HW_V83`) has **8× INT8 NN cores**, **1× PPU shader core**, **512 KB VIP SRAM**, and **`TP_ENGINE = 0`** (the v8 NN engine absorbs TP work). Instead of the out-of-tree vendor `vipcore` / `galcore` blob, we run:

1. **Mainline `drivers/gpu/drm/etnaviv`** (`/dev/dri/renderD128`, `1008 MHz`, `GIC_SPI 65`, `npu-thermal` passive cooling bound to `3600000.npu`, plus our `drm/etnaviv` Sunxi NPU KUnit suite `d8b8cc2be8a5`).
2. **`sunxi_sram.c`** clearing `SYSCTRL 0x03000008` bit 1 at boot so the 512 KB shared VIP SRAM routes to the NPU instead of CPUX/E902.
3. **Mesa 26.1.7 Teflon (`libteflon.so`)** with patches `0001`–`0016` adding `HW_V83` 192-byte extended NN descriptors, v8 NN `ADD`/`SUB` lowering (keeping MobileNetV2 on NPU), safe NN-job overlap, odd-size stride-2, and the `dafcaad` **RESHAPE subgraph output detranspose fix** — which turned `ssd_mobilenet_v1_quant` to **PASS** and eliminated 40+ `yolov8n_int8` `recover hung GPU!` kernel errors in `testing/npu_sweep.py`.

---

## 4. Honest Comparison: Mainline Open-Source Stack vs. Allwinner Vendor BSP

### 4.1 Architecture & Maintainability

| Subsystem | Allwinner Vendor BSP (Linux 5.15) | This Project (Mainline Linux 7.1 `PREEMPT_RT`) |
| :--- | :--- | :--- |
| **3.0 TOPS NPU** | Closed `vipcore`/`galcore` + Acuity offline `.nb` per-SoC binaries | **Open-source `etnaviv` DRM + Mesa 26.1.7 Teflon** running standard `.tflite` at runtime + PPU compute shaders + `dma-buf` PRIME |
| **Camera & ISP** | Proprietary `sunxi-vin` + closed `libISP` binary blobs | **Mainline `sun6i-csi` / `sun6i-mipi-csi2` (`nickslkr` A523 base + A733 4-lane/VIPP) + open `sun60i-isp` (ISP 602 + TDM200)** + `libcamera` / V4L2 (`49/49` on 6/6 nodes, 21-frame 3A) |
| **Video Encoder** | Closed `CedarX` / `libcedarc` (`/dev/cedar_dev`) | **Mainline V4L2 M2M `sunxi-cedrus`** (Bootlin H.264 base + A733 quirks & H.265) with zero-copy `dma-buf` (`0` P-frame decode errors) |
| **RISC-V E902** | Locked to closed vendor `scp.fex` | **Standard Linux `remoteproc` + `sun55i-msgbox` + VirtIO RPMsg** on stock BL31 (no SCP) |
| **Board Images** | Separate BSP image per board | **Single unified Buildroot `sdcard.img`** auto-selecting A7A / A7Z v2 via U-Boot `${fdtfile}` |

### 4.2 NPU Speed: Mesa Teflon vs. Published Vendor VIPLite (`.nb`)

We track every model honestly against both CPU-4T TFLite and Radxa's published vendor VIPLite `.nb` numbers (full gap plan in [`NPU_ACCELERATION_GUIDE.md` §9–10](../common/NPU_ACCELERATION_GUIDE.md)):

| Model (A733, 8-bit) | Vendor VIPLite (`.nb`, published) | Mainline `etnaviv` + Mesa Teflon (Gate 3c, measured) | CPU-4T TFLite (measured) |
| :--- | :--- | :--- | :--- |
| **MobileNetV1 224×224** | **1.8 ms** | **3.6 ms** (**277 FPS**, exact-checked, `0` errors) | ~18 ms |
| **MobileNetV2 224×224** | **2.0 ms** | **4.3 ms** (**232 FPS**, exact-checked, `0` errors) | ~22 ms |
| **SSD-MobileNetV1 300×300** | — | **9.7 ms** (**103 FPS**, live detector in vision demo) | **21.8 ms** (`45.8 FPS`) |
| **InceptionV1 224×224** | — | **8.7 ms** (**115 FPS**, NN stride-2 maxpool + NEON) | ~45 ms |
| **YOLOv8n 640 INT8** | **12.6 ms** | **20.3 ms** NPU network (**25.8 ms** with CPU box decode; `12,000`-invoke repeat = `0` mismatches) | ~500 ms |

*(Vendor `.nb` verification on the same A7Z v2 running Radxa's r6 5.15 image confirmed published figures within ~5%: YOLOv5s measured `20.05 ms` vs `20.1 ms` published, ResNet50 `7.6 ms` vs `7.3 ms` published; see [Part 10](part10_a733_npu_vendor_compiler_vs_mesa_teflon.md) for the full compiler comparison and current Radxa/Allwinner runtime license inquiry status.)*

**Takeaway**: Native `HW_V83` per-channel INT8 quantization, VIP SRAM input/weight caching, `PAD` folding, learned tiling, and NN-engine LUT/maxpool brought YOLOv8n down from `~475 ms` to **`20.3 ms`** (`1.6×` of published vendor `.nb`) while running standard `.tflite` files directly on mainline Linux 7.1 `PREEMPT_RT` with zero proprietary blobs and ~1,800 random-graph + 12,000-invoke repeatability checks.

---

## 5. Systems Engineering: Confining the Vision Pipeline to Cortex-A55 Cores

The A733 has **6× Cortex-A55 (`cpu0–cpu5`) + 2× Cortex-A76 (`cpu6–cpu7`)**. In our latest C++20 `Boost.Asio` coroutine update ([`vision_stream_board.cpp`](../../project-cubie-a5e/board/radxa/cubie_a7a/src/vision_stream_board.cpp)), all non-blocking V4L2/Cedrus/TCP I/O and NPU preprocessing stay strictly on the **A55 cluster** (`cpu0–cpu2`, with the legacy C11 pthread baseline preserved as `/usr/bin/vision-stream-board-legacy`):

| Thread (`vision-stream-board`) | Pinned Core | Responsibility |
| :--- | :---: | :--- |
| Kernel IRQs + USB2 `aic8800` Wi-Fi | **A55 `cpu0`** | Hardware interrupts and Wi-Fi 6 USB driver threads |
| `asio-io` (`io_context{1}` C++20 coroutines) | **A55 `cpu1`** | Lock-free `epoll` V4L2 `cam-0`/`cam-1` + Cedrus M2M + `concurrent_channel` zero-copy scatter-gather TCP (`async_write`, `<100 µs` `ISP_PARAMS` RX, 0 per-frame `malloc`/`memcpy`) |
| `npu-det` (1-thread Teflon + NEON) | **A55 `cpu2`** | LUT + ARM64 NEON `NV12→RGB300` straight into `TfLiteTensorData(input)` + Vivante NPU `SSD-MobileNetV1` (`9.7 ms`) |
| **Unused by vision** | **`cpu3–cpu5` (3× A55) + `cpu6–cpu7` (2× A76)** | **Both Cortex-A76 big cores (`cpu6` & isolated `cpu7`) + 3 A55 cores completely free** for PREEMPT_RT flight loop, autonomy, and E902 IPC |

Both 3-core and 6-core layouts delivered the **exact same 60.0 FPS combined (`30.0 + 30.1 FPS`, 0 drops)** over 5 GHz Wi-Fi 6 (`390 MBit/s`, `-48 dBm`) at ~15–16% total CPU. Confining the entire vision pipeline to **3 A55 cores** minimizes cache migration and leaves five cores completely uncontended for hard real-time control.

**Sustained thermal headroom (verified live during dual-1080p30 H.264 + NPU streaming):**
- All five `sun8i_thermal` zones (`cpu-little`, `cpu-big`, `npu`, `gpu`, `ddr`) stabilized at **46.2–47.3 °C** (more than 22 °C below the 70 °C passive trip point).
- All three passive cooling devices remained at **`state=0`** (`3600000.npu 0/6`, `cpufreq-cpu0 0/8`, `cpufreq-cpu6 0/11`), with both CPU clusters holding full clock (**1794 MHz** little / **2002 MHz** big) and zero thermal throttling.

---

## 6. Hardware Iteration: Rotating the Cubie A7Z 90° (Fixture Rev 2.4)

Building and running the physical stereo rig revealed two practical mechanical improvements over Rev 2.3:

1. **Rotate the Cubie A7Z v2 90° longitudinal (`30 × 65 mm` front-to-back)**: Instead of twisting two 150 mm 31-pin MIPI ribbons under a sideways board, rotating the A7Z 90° places `J5` on the left long edge and `J7` on the right long edge — so `CSI-L` sweeps smoothly into `J5` on the left and `CSI-R` sweeps smoothly into `J7` on the right with wide, stress-free bend radii. Meanwhile, the 40-pin GPIO runs unobstructed down the left edge, USB-C Power/OTG and µHDMI exit cleanly to the right, and the board aligns down a quadcopter centerline.
2. **Enlarge the 4× M2.5 mounting holes (`Ø2.8 mm` → `Ø3.1 mm`)**: Nominal `Ø2.8 mm` holes shrink to ~`2.4–2.5 mm` on FDM 3D prints, making M2.5 screws bind. Bumping the CAD holes to **`Ø3.1 mm`** gives clean drop-in clearance without drilling.

Download the 1:1 scale A4 fabrication PDF: **[Cubie A7Z v2 Indoor Stereo Camera Test Fixture Drawing (Rev 2.4)](../hardware/cubie_a7z_v2_stereo_fixture_drawing.pdf)** (generated by [`tools/generate_stereo_fixture_pdf.py`](../../tools/generate_stereo_fixture_pdf.py)).

---

## 7. Quick-Start: Run It Yourself

1. **Build and flash the unified A733 SD card image** (works on both Cubie A7A and Cubie A7Z v2):
   ```bash
   make -C bld.a7a
   sudo dd if=bld.a7a/images/sdcard.img of=/dev/sdX bs=4M conv=fsync status=progress && sync
   ```
2. **Configure both IMX214 → TDM200 → ISP 602 pipelines and launch `/usr/bin/vision-stream-board` on the A7Z**:
   ```bash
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
3. **Launch the PC Dear ImGui + ImPlot Viewer**:
   ```bash
   ./tools/vision_demo/run_viewer.sh --host <board-ip> --port 5555
   ```
   Switch **Codec** (H.264 / H.265 / Raw NV12), **Camera** (Dual Stereo / CSI-R / CSI-L), **Detector** (Vivante NPU / CPU / Off), **Test Pattern** (Live / Color Bars / Solid / Grey / PN9), **DW9714 Focus**, and **ISP 602 BLC / RGB Gains / Exposure / Analog Gain** live from your desktop.
