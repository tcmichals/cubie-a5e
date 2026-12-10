# NPU Mapping: A733 and T527, Op → Teflon → Mesa → Kernel

This file is the **single source of truth for how the NPU stack works and where each op runs** on the Allwinner A733 (Cubie A7A / A7Z) and T527 (Cubie A5E). It covers the layer model, the op map, the kernel and register maps, what each Mesa patch changes, the vendor-stack comparison, and the audit register.

General NPU material (hardware overview, build, examples, test bench usage) is in [NPU_ACCELERATION_GUIDE.md](NPU_ACCELERATION_GUIDE.md). These are the only two NPU reference files (owner, 2026-12-08). Tasks go into [TODO.md](../../TODO.md) Part III §2, and dated history into [CUBIE_A7A_DEBUG_LOG.md](../platforms/CUBIE_A7A_DEBUG_LOG.md) §14–§18.

Labels used throughout: **measured** = taken from a board run (log linked); **source** = from reading the code, not yet confirmed on a board. The bench ([`testing/npu_sweep.py`](../../testing/npu_sweep.py)) turns source entries into measured ones. Its expectations are in [`testing/npu_matrix.json`](../../testing/npu_matrix.json), which must stay in step with §3.

---

## 1. The two NPUs

| | A733 (Cubie A7A / A7Z) | T527 (Cubie A5E) |
| :--- | :--- | :--- |
| Core | VIP9000Nano-DI, `HW_V83` | VIP9000Nano-SI+ |
| `etnaviv` model / revision | `0x9000` / **`0x9202`** (measured, A7A dmesg) | `0x9000` / **`0x9003`** |
| NN cores / TP cores / PPU | **8 / 0 / 1** (`TP_ENGINE = 0`) | **6 / 2 / 1** |
| VIP SRAM | 512 KB, shared with CPU/E902 through `SYSCTRL+0x08` bit 1 (§5.3) | 512 KB |
| MMU | MMUv2 with **PDMODE** (`0x003B4`), secure command start | MMUv2, standard page table array |
| DT node (mainline source) | `npu@3600000`, `reg 0x1000`, `GIC_SPI 65`, clocks `CLK_MBUS_NPU` / `CLK_NPU` (1008 MHz from `pll-npu`) / `CLK_BUS_NPU`, 4 resets, `pck600 PD_NPU` (`sun60i-a733.dtsi`, `linux-cubie`) | `npu@7122000`, `reg 0x1000`, `GIC_SPI 199`, clocks `CLK_BUS_MCU_NPU_ACLK` / `CLK_NPU` / `CLK_BUS_MCU_NPU_HCLK`, reset `RST_BUS_MCU_NPU`, `ppu PD_NPU` (`sun55i-a523.dtsi`) |
| Mesa as built | 26.1.7 + patches `0001`–`0004` | 26.1.7 **without patches and without Teflon** (§6) |

---

## 2. Layer model

```text
TFLite interpreter (libtensorflow-lite.so)
  │  delegate: PrepareDelegate() asks Teflon about every node
  ▼
(1) Teflon frontend      src/gallium/frontends/teflon/tfl_device.c
  │  fill_operation(): TFLite node → pipe_ml_operation. No case = never offered.
  ▼
(2) etnaviv gate         src/gallium/drivers/etnaviv/etnaviv_ml.c
  │  etna_ml_operation_supported(): accept/decline per core (NN/TP counts, feature bits, quantization)
  ▼
(3) etnaviv lowering     etnaviv_ml_nn.c  → NN jobs (conv, dwconv, FC, add on v7)
  │                      etnaviv_ml_tp.c  → TP jobs (transpose, pad, LUT ops) on T527;
  │                                         on A733 (no TP) the 0002/0004 path runs them on the CPU
  ▼                                         inside the same subgraph ("CPU-staged")
libdrm_etnaviv           GEM buffers + command stream
  │  DRM_IOCTL_ETNAVIV_GEM_SUBMIT on /dev/dri/renderD128
  ▼
(4) kernel etnaviv       MMU context, initcmd, FE start, IRQ, runtime PM   (drivers/gpu/drm/etnaviv)
    + sunxi_sram          VIP SRAM to the NPU (A733)                         (drivers/soc/sunxi/sunxi_sram.c)
    + PD_NPU / CCU        power domain, clocks, resets
  ▼
NPU: NN cores, TP cores (T527), PPU shader core, VIP SRAM
```

Every op Teflon declines stays a normal TFLite node and runs on the Cortex-A. A model with declined ops in the middle is split into several NPU subgraphs, each with its own submit and a CPU round trip between them.

Model switching: each TFLite interpreter gets its own delegate and Mesa context. On the A733, a submit with a different MMU context than the last one makes the kernel end the ring, reset the NPU and run `hw_init` again (`etnaviv_gpu.c`, `etnaviv_gpu_submit()`, source). Switching models therefore costs a full NPU reset per switch. The bench "switch" stage measures this.

---

## 3. Op map

Source reading of Mesa 26.1.7 + patches, 2026-12-08. **A733 column measured** on the Cubie A7Z (2026-12-08, `logs/npu-sweep-a733-20261208-082013` shipped Mesa `0001`–`0004`; `…-082951` and `…-084102` with patches `0005`–`0009`); every source-reading CPU/NPU prediction held. T527 column not measured yet.

Placement: **NPU** = Teflon claims it and the NPU raises IRQs; **CLAIMED** = claimed, CPU-staged inside Mesa; **CPU** = declined, TFLite runs it on the Cortex-A; **?** = not measured yet. The T527 column describes the T527 with the patches applied; the current A5E image has no Teflon at all (§6).

| TFLite op | Probe | (1) Teflon | (2) etnaviv gate | A733 `0x9202` | T527 `0x9003` | Models that need it | Unit that should run it / next step |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `CONV_2D` (incl. fused ReLU/ReLU6, 1×1, stride 2, int8) | `conv2d_*` | yes | yes (per-tensor quant, no dilation) | **NPU**, bit-exact (probes; MobileNet, Inception) | ? | all CNNs | NN. Dilation declined; per-channel: §9.3 G1 |
| `DEPTHWISE_CONV_2D` | `dwconv_*` | yes | yes | **NPU** (probes, MobileNetV1/V2; max diff 1) | ? | MobileNet, YOLO-lite | NN |
| `FULLY_CONNECTED` | `fully_connected_64x16` | yes (u8/i8) | input channels < 1280 | **NPU**, bit-exact | ? | classifier heads | NN |
| `ADD` / `SUB` (incl. fused ReLU/ReLU6, residual) | `add`, `add_relu`, `add_relu6`, `sub`, `residual_conv_add`, `add_alias` | yes (activation checked since `0005`) | v8: conv lowering (`0005`); v7 with ext cmd: declined; `x + x` declined | **NPU**, bit-exact, since `0005` (CPU with `0001`–`0004`); `x + x` CPU | ? | MobileNetV2, ResNet, YOLOv8 `C2f`, MobileCLIP | done (A733) |
| `MUL` | `mul` | **no case** | — | CPU | CPU | YOLOv8/v11 SiLU, attention | Frontend case + NN elementwise or PPU |
| `CONCATENATION` axis 3 | `concat_axis3` | yes | yes (axis 3 / −1 only) | CLAIMED (no IRQ), exact | ? | Inception, YOLO neck | NN (output offsets) |
| `CONCATENATION` other axis | `concat_axis1` | yes | no | CPU | CPU | some detectors | layout change + NN |
| `PAD` | `pad_1` | yes (zero pad, no batch pad) | needs a TP core | CPU | ? | MobileNetV2 stride 2 | A733: PPU or fold into the next conv's padding |
| `STRIDED_SLICE` | `strided_slice_ch` | yes | **no case** | CPU | CPU | YOLO split | TP (T527), PPU or NN slice (A733) |
| `MAX_POOL_2D` | `maxpool_2x2_s2`, `maxpool_5x5_s1_same` | yes | **no case** | CPU | CPU | Inception, YOLO `SPPF` (5×5 s1) | NN pooling (vendor NN engine has it) / TP |
| `AVERAGE_POOL_2D` | `avgpool_2x2_s2` | yes | **no case** | CPU | CPU | MobileNet GAP | NN pooling / TP |
| `RESIZE_NEAREST_NEIGHBOR` | `resize_nearest_2x` | yes | **no case** | CPU | CPU | YOLO FPN 2× upsample | TP (T527), PPU (A733) |
| `RELU` (standalone) | `relu` | yes | needs a TP core | CPU | ? | rare (usually fused) | fuse into the previous NN op |
| `RELU6` (standalone) | `relu6` | **no case** | — | CPU | CPU | rare | fuse |
| `LOGISTIC` | `logistic` | yes | needs a TP core | CPU | ? | YOLO heads, SiLU | TP LUT (T527), PPU 256-entry LUT (A733) |
| `TANH` | `tanh` | **no case** | — | CPU | CPU | MobileCLIP, transformers | TP/PPU LUT |
| `ABS` | `abs_int8` | yes | needs a TP core | CPU | ? | rare | TP/PPU LUT |
| `LEAKY_RELU` | `leaky_relu` | **no case** | — | CPU | CPU | YOLOv3/v4-tiny | TP/PPU LUT |
| `HARD_SWISH` | `hard_swish` | **no case** | — | CPU | CPU | MobileNetV3 | TP/PPU LUT |
| `MEAN` | `mean_hw` | **no case** | — | CPU | CPU | EfficientNet, MobileCLIP | map to average pool |
| `TRANSPOSE` (NHWC↔NCHW) | `transpose_*`, `conv_transpose_*` | yes | yes (two perms) | correct since `0008`/`0009` (NPU/CLAIMED); **was WRONG** for NHWC input and for perm (0,2,3,1) of NN output | ? | every graph boundary | NN transpose (gap G3) |
| `RESHAPE` | `reshape` | yes | yes | CLAIMED, exact | ? | most models | no data movement |
| `SOFTMAX` | `softmax` | **no case** (by design) | — | CPU | CPU | classifiers | keep on the CPU (precision) |

---

## 4. What each layer declines (summary)

| Reason | Ops | A733 | T527 |
| :--- | :--- | :--- | :--- |
| No `case` in Teflon `fill_operation()` | MUL, TANH, LEAKY_RELU, HARD_SWISH, MEAN, SOFTMAX, standalone RELU6 | CPU | CPU |
| Parsed by Teflon, no `case` in `etna_ml_operation_supported()` | MAX_POOL_2D, AVERAGE_POOL_2D, STRIDED_SLICE, RESIZE_NEAREST_NEIGHBOR | CPU | CPU |
| Needs a TP core (`tp_core_count > 0`) | RELU, ABS, LOGISTIC, PAD | CPU | TP (once the T527 build has the patches) |
| `NN_TENSOR_ADD_EXT_CMD` set (patch `0002`) | ADD, SUB | CPU | NN (v7 add) |
| Restriction | CONCATENATION axis ≠ 3, conv with dilation or per-channel quant, FC with ≥ 1280 inputs | CPU | CPU |
| Not used by Teflon at all | PPU shader core | idle | idle |

---

## 5. Kernel and register map

### 5.1 Power, clocks, resets

| Item | A733 | T527 |
| :--- | :--- | :--- |
| Power domain | `PD_NPU` on PCK-600 (`pck600`, domain 4) | `PD_NPU` on `ppu` |
| Supply | AXP8191 `dcdc2` `vdd-gpu-npu`, 800 mV (measured) | see A5E DT |
| Clock rate | `pll-npu`/`npu` 1008 MHz (DT `assigned-clock-rates`; vendor 5.15 also 1008 MHz, measured) | DT default |
| Vendor init order (`vip_drv_device_platform.c` `npu_clk_init`, source) | deassert AHB → AXI → core reset, enable `ahb_gate` (`CLK_AHB_NPU`, 0x5c0 bit 6), set rate, enable `mbus_gate` (`CLK_MBUS_NPU`, 0x5e0 bit 18) and the module clock | — |
| etnaviv init order (source) | runtime PM enables the clocks first, `reset_deassert` follows in `etnaviv_gpu_init()` | same |

The order difference is the first suspect for the `rmmod`/`insmod` re-probe failure (`GC0, revision: 0`) on the A733. Not yet tested.

**Register-access rule:** read NPU MMIO (`0x03600000` / `0x07122000`) only while the device is resumed (`runtime_status = active`, `PD_NPU` on, clocks running). On the A733, reading the NPU window without power, or sweeping unimplemented offsets, hangs the AXI/AHB bus (measured on 5.15, debug log §14).

### 5.2 MMU and GPU virtual address layout (A733)

| Item | Vendor `vipcore` 2.0.3.0 (measured, oracle dump) | Mainline `etnaviv` (`linux-cubie`, source) |
| :--- | :--- | :--- |
| Page table mode | PDMODE; `0x003B4` = `((mtlb >> 12) << 4) | 1` | same (`MODE1_K`: 256 MTLB entries × 16 MB, 16 KB STLBs) |
| `MTLB[0]` (VA `0x0000_0000`–`0x00FF_FFFF`) | 1 MB page mode (`| 0x9`), `STLB[0..5] = 0x5`, reserved for VIP SRAM | same |
| VIP SRAM GPU VA (`VIVS_GL_SRAM_REMAP_ADDRESS`, `0x3938`) | `0x0040_0000` | `0x0040_0000` (written by `initcmd`) |
| First DRAM VA | `0x0100_0000` (16 MB) | `SZ_16M` in PDMODE (`etnaviv_iommu_v2.c`); `SZ_4K` on other cores |
| Unmapped STLB slots | point at the safe page, `| 0x7` | point at `bad_page_dma` with present + exception bits |
| PTE bits for DRAM | `0x3` RO / `0x7` RW (`MMUv2_PTE_EXCEPTION` set) | same in PDMODE |

Why it matters: with the old `SZ_4K` start, small NN buffers landed at VA `0x41000`–`0x45000`, inside the default VIP SRAM window at VA 0. NN reads then hit SRAM instead of DRAM (debug log §14).

### 5.3 VIP SRAM ownership (A733)

`SYSCTRL 0x03000008` bit 1: `1` = shared 512 KB VIP SRAM belongs to CPU/E902 (reset default), `0` = belongs to the NPU. The vendor `boot0` leaves it at 0; mainline U-Boot left it at 1, so the NN core streamers had no SRAM while PPU shaders still worked. Proven both ways on the 5.15 image (measured, debug log §16). Fix in `sunxi_sram.c` (`allwinner,sun60i-a733-system-control`, `has_npu_sram`): bit 1 is cleared at boot. Upstream plan (owner decision pending): model it as an SRAM section claimed by the NPU node through `allwinner,sram`.

### 5.4 NN init command buffer and power registers (A733)

`etnaviv_buffer_init()` sends the vendor `initcmd` once (gated today on `model == 0x9000 && revision >= 0x9100`, to be moved to a hwdb feature bit):

| Register | Value | Name / meaning |
| :--- | :--- | :--- |
| `0x0A28` | `0x00000011` | no public name (NN config) |
| `0x384C` | `0x00000002` | `VIVS_GL_API_MODE` = OpenCL |
| `0x3848` | `0x18010000` | no public name |
| `0x3954` | `0x03010000` + core index, once per NN core (0–7) | no public name (per-core NN config) |
| `0x3884` | `0x00020000` | `VIVS_GL_USC_CONTROL` |
| `0x08B0` | `0x0000001F` | `VIVS_VS_ICACHE_INVALIDATE` |
| `0x3938` | `0x00400000` | `VIVS_GL_SRAM_REMAP_ADDRESS` (VIP SRAM at GPU VA 4 MB) |
| semaphore/stall | `0x30000701` | FE → NN + TP + PE |

Other A733 differences from a GPU, all in `linux-cubie` (source):
- `PM_POWER_CONTROLS = 0x00140021`, `PM_MODULE_CONTROLS = 0`, `PM_PULSE_EATER = (read & ~BIT(16)) | BIT(17)` (vendor values, measured on 5.15).
- FE start uses only the secure `VIVS_MMUv2_SEC_COMMAND_CONTROL` (`0x03A4`); the non-secure `0x0658` is not written, as in `vipdrv_hw_trigger`.
- No `GL_PIPE_SELECT` (3D) or `TS_FLUSH_CACHE`; cache flush `0x0184 = 0xFFFFFF7F` followed by the `0x30000701` stall.
- Mesa `0003` also sets `VIVS_GL_NN_CONFIG` (`0x3930`) = `0x0493E040`, `0x3968 = 0x00451440` and `VIVS_PS_NN_INST_ADDR` (`0x10A0`) = `va_nn | 1`, and fills the 192-byte `HW_V83` NN descriptor.

Register dumps of vendor vs. mainline: [ORACLE_DIFF.md](../../logs/a7a-npu-oracle-20261125/ORACLE_DIFF.md).

### 5.5 Driver and platform features

| Feature | Where | A733 | T527 | Bench stage |
| :--- | :--- | :--- | :--- | :--- |
| MMUv2 PDMODE (`0x003B4`, `MODE1_K`) | `etnaviv_iommu_v2.c` | **PASS** (measured) | not used | every op/model |
| VIP SRAM mux (`SYSCTRL+0x08` bit 1) | `sunxi_sram.c` | **PASS** (measured) | n/a | every op/model |
| NN `initcmd` | `etnaviv_buffer.c` | **PASS** (measured; gate must become a feature bit) | n/a | every op/model |
| Runtime PM suspend/resume | `etnaviv_gpu.c` + `PD_NPU` | PASS | ? | ops |
| `rmmod`/`insmod` re-probe | etnaviv + PCK-600 | **FAIL** (`GC0, revision: 0`) | ? | `--reload N` |
| Model switching in one process | Teflon + MMU context reset (§2) | ? | ? | switch |
| No etnaviv/NPU kernel errors | kernel log | checked after every step | same | all |
| DRM GEM leak | kernel | ? | ? | leak |
| Zero-copy V4L2/CMA `dma-buf` → NPU | PRIME | **PASS** (measured) | ? | on-target tool |
| PPU compute shader | kernel + `npu-ppu-test` | **PASS** (measured) | ? | on-target tool |

---

## 6. Mesa build and patch effects per board

| Patch | Gate or code it changes | Effect | A7A / A7Z image | A5E image |
| :--- | :--- | :--- | :--- | :--- |
| `0001` | `meson.options` `teflon` default → **true**; new `src/etnaviv/hwdb/allwinner/gc_feature_database.h`; `tp_core_count` from the hwdb | **Teflon is built at all**; NN/TP core counts and feature bits for `0x8303`, `0x9003`, `0x9113`, `0x9202` | applied | **not applied** |
| `0002` | `etna_ml_operation_supported()`: ADD/SUB → false on ext-cmd cores; PAD/RELU/ABS/LOGISTIC → need TP; TP jobs → CPU when `tp_core_count == 0`; slice strides; `FP_INIMAGE_POST_SCALE` | A733: these ops go to the CPU or the CPU-staged path | applied | not applied |
| `0003` | `etnaviv_ml_nn.c`: 192-byte `HW_V83` NN descriptor, `0x3930`/`0x3968`/`0x10A0` | NN works on `HW_V83` without hangs | applied | not applied (A733 only) |
| `0004` | `etnaviv_ml_tp.c`: cached NEON 8×8 transpose | faster CPU-staged transpose on the A733 | applied | not applied |

Build findings (2026-12-08, source):
- `BR2_PACKAGE_MESA3D_TEFLON` does not exist in this Buildroot tree, so the line in the defconfigs is dropped from `.config`. Teflon is built only because `0001` changes the meson default.
- A5E: fixed 2026-12-08: `cubie_a5e_defconfig` now sets `BR2_GLOBAL_PATCH_DIR`; `bld.a5e` Mesa rebuilt with `0001` (hwdb present, `/usr/lib/libteflon.so` built). Not yet on the board (unreachable); the kernel is unchanged (v4 series untouched). Until 2026-12-08 the A5E applied no Mesa patch and had no `libteflon.so`, so it could not run Teflon at all.
- The A7Z boots the A7A image; `cubie_a7z_defconfig` applies no Mesa patch either.
- Upstream: the `meson.options` hunk in `0001` must move to a Buildroot-side option (`-Dteflon=true` in `mesa3d.mk`) before `0001` is sent.

---

## 7. Vendor stack comparison

| | Vendor (Radxa 5.15 / Armbian / AWNPU Model Zoo) | Mainline (this project) |
| :--- | :--- | :--- |
| Kernel driver | out-of-tree `vipcore` (VIPLite 2.0.3.x, `/dev/vipcore`); older BSPs `sunxi-galcore` (`/dev/galcore`) | in-tree `etnaviv` DRM (`/dev/dri/renderD128`) |
| Model format | `.nb` network binary, compiled offline per SoC by Acuity | standard `.tflite`, compiled on the board at load time by Teflon |
| Op mapping | done **offline**: each op is assigned to NN, TP or a PPU shader kernel when the `.nb` is built, so the whole graph stays on the NPU | done **at runtime**: NN (and TP on T527); every op Teflon cannot place runs on the CPU |
| Portability | a `.nb` built for the T527 does not run on the A733 | the same `.tflite` runs on both |
| Kernel upgrades | the out-of-tree driver breaks on new kernels (Kbuild `EXTRA_CFLAGS`, `in_irq()`, `MAX_ORDER`, `.remove` returning `void` since 6.11, `-Werror=missing-prototypes`); dropped for that reason | in-tree, follows mainline |

Vendor placement on the A733 (Allwinner `NPU_算子支持列表` v1.5, §3 "MR536/T536/A733/T736", in `tina-source/docs/Software 软件类文档/SDK模块开发指南/NPU模块开发指南/`; checked 2026-12-08): for i8/u8/i16, conv/fc, add, subtract, multiply, concat, pad, permute, slice, strided_slice, pool and the activations run on the **NN** engine; resize and upsample run on the **PPU** for every data type; float runs on the PPU. The A733 has no TP because its NN v8 engine took over the TP work. On the T527 (§2 of the same list) activations, concat, pad, permute and slice run on the TP.

Vendor A733 inference times (published by Radxa for the AWNPU Model Zoo, `docs.radxa.com/en/cubie/a7a/app-dev/npu-dev/model-zoo/`; per frame, NPU only): MobileNetV1 uint8 **1.8 ms**, MobileNetV2 per-channel 2.0 ms, ResNet50 (TFLite) 7.3 ms, SqueezeNet 2.5 ms, YOLOv8n 640 **12.6 ms**, YOLOv5s 640 20.1 ms (+32 ms CPU post-processing), RetinaFace-R50 15.7 ms. T527: MobileNetV1 3.8 ms, YOLOv8n 31.0 ms. These are the targets for §9.

How the vendor gets a zoo model running (zoo v0.9.0 scripts, Radxa and Banana Pi BPI-M8 guides): ACUITY in the vendor Docker image (A733 `ubuntu-npu:v2.0.10.2`) runs `pegasus import` (ONNX/TFLite/Caffe/…), `pegasus quantize` (uint8 asymmetric, int8 per-channel "pcq", int16, bf16; 12 calibration images), `pegasus export ovxlib --pack-nbg-unify --optimize VIP9000NANODI_PLUS_PID0X1000003B` (T527: `VIP9000NANOSI_PLUS_PID0X10000016`) into a target-specific `.nb`, which VIPLite 2.0.3 loads through `/dev/vipcore`. The YOLO head is cut off before export (`onnx_extract.py`): sigmoid/DFL decode, NMS and letterbox run on the CPU, because 8-bit quantization of the head loses accuracy. To do the same on this stack: take the same cut ONNX, convert with onnx2tf to full-int8 per-channel TFLite (`-oiqt -qt per-channel`), run it through Teflon and reuse the same CPU post-processing. Vendor per-layer placement can be dumped on the host (`VIV_VX_DEBUG_LEVEL=1 VSIMULATOR_DEBUG=4 VIV_VX_ENABLE_GRAPH_TRANSFORM=-Dump` with `pegasus export`) and on the board (`vpm_run --layer_profile_dump 1`).

Biggest YOLO gap (op counts of the zoo ONNX: yolov5s/yolov8n each have 57 Sigmoid + 57 Mul = SiLU, plus 3 MaxPool 5×5 s1, 2 Resize, 6-7 Add, 13 Concat): Teflon has no MUL, so every SiLU splits the graph; the vendor runs SiLU as one activation on NN (A733) / TP (T527). Vendor NN pool limits: max pool ≤ 3×3 stride ≤ 2, average pool ≤ 15, so SPPF 5×5 s1 needs decomposing (two 3×3) on the NPU.

Note: the vendor op list and the Vivante app note carry confidentiality marks; this document only summarises them.

Vendor speed reference (Allwinner `T527_NPU_常见网络性能_测试报告`, VIPLite, T527, uint8): MobileNetV1 1.0 347.58 FPS (2.88 ms) at 696 MHz, DRAM read 4.36 MB and write 1.29 MB per frame; MobileNetV2 348.43 FPS; ssd_mobilenet_v1 155.35 FPS. Not yet measured on the A733 with VIPLite.

How to be faster than the vendor: put on the **NN** engine everything the A733 NN v8 engine can do (ADD/SUB/MUL, pooling, concat/slice/pad, transpose, activations), use **PPU shaders** only for resize/upsample (and float), keep whole graphs in one submit, cut per-invoke CPU work, and feed input zero-copy through `dma-buf`. See §9 for the ranked plan.

---

## 8. Audit register

One row per audit. Findings that need work go into TODO.md.

| Date | Audit | Source | Finding | Tracked in |
| :--- | :--- | :--- | :--- | :--- |
| 2026-11-25 | Radxa 5.15 vendor oracle (`vipcore` 2.0.3.0) | live register/MMU dump on A7A | VIP SRAM window collides with low GPU VAs; vendor `initcmd`, PDMODE, PM register values | [ORACLE_DIFF.md](../../logs/a7a-npu-oracle-20261125/ORACLE_DIFF.md), debug log §14–§15 |
| 2026-11-26 | `vipcore` disassembly, kernel `#27` | live A7A + disassembly | FE start, STLB fill, 3D pipe commands, stall value differ from etnaviv; all four now in `linux-cubie` (§5.4) | debug log §15 |
| 2026-11-30 | NN DRAM-read root cause | live A/B on 5.15 and 7.1 | `SYSCTRL+0x08` bit 1 gives the VIP SRAM to the CPU; clearing it fixes NN | debug log §16, §5.3 |
| 2026-12-07 | Banana Pi BPI-M8 (A733) AI demo ([linuxgizmos](https://linuxgizmos.com/banana-pi-bpi-m8-demonstrates-ai-acceleration-under-armbian/)) | article | YOLOv5 via the vendor AWNPU Model Zoo under Armbian, i.e. the offline-compiled `.nb` stack. No performance numbers published | §7 |
| 2026-12-08 | Upstream readiness (Mesa + kernel) | source reading | HW ADD/SUB available in Mesa (`etna_ml_lower_add_v8`); PDMODE gating should use a feature bit; `sunxi_sram` claim; `-Dteflon` | TODO Part III §2, debug log §18 |
| 2026-12-08 | Op coverage | `tfl_device.c`, `etnaviv_ml.c` | pooling, strided slice, resize declined on both SoCs; MUL/TANH/LEAKY_RELU/HARD_SWISH/MEAN have no frontend case; A733 loses every TP op; PPU unused | §3, §4, `npu_matrix.json` |
| 2026-12-08 | Build audit | `bld.a5e`, `bld.a7a`, defconfigs, Buildroot | A5E applies no Mesa patch and has no `libteflon.so`; `BR2_PACKAGE_MESA3D_TEFLON` does not exist; Teflon comes from `0001` | §6, TODO |
| 2026-12-08 | Model switching (source) | `etnaviv_gpu.c` | a submit with another MMU context resets the NPU on the A733 | §2, bench switch stage |
| 2026-12-08 | AWNPU Model Zoo / BPI-M8 / Radxa NPU docs | zoo v0.9.0 (Radxa mirror, kept in `~/projects/cubie/vendor-ref-npu/`), docs.radxa.com, docs.banana-pi.org, ZIFENG278/ai-sdk, community repos | vendor A733 times (MobileNetV1 1.8 ms, YOLOv8n 12.6 ms); offline ACUITY flow; YOLO head cut to the CPU; SiLU = LOGISTIC+MUL is the main YOLO gap for Teflon | §7, §9 (G9) |
| 2026-12-08 | Vendor driver vs. etnaviv/Teflon | `old-kernels/linux-a733/bsp/drivers/npu/aw_nna_vip/vip2` (VIPLite 2.0.3), Allwinner op list v1.5 and T527 performance report | per-channel quantization declined by Mesa although the hardware has it; A733 vendor runs nearly all quantized ops on NN; per-invoke context churn and no compiled-graph cache in Teflon; 500 ms hang check, no priority/cancel | §9, TODO |

---

## 9. Utilization review (2026-12-08)

**Is the NPU fully used? No.** On the A733 Teflon runs only CONV / DEPTHWISE_CONV / FULLY_CONNECTED on the NN engine (plus concat/reshape bookkeeping). The vendor runs nearly every quantized op on NN. The PPU is idle in Teflon. Everything below is from source and vendor documents; the bench (general guide §7) has not yet run on silicon, so placements and costs are to be confirmed by measurement. "src" = checked in source (file:line), "inf" = inferred.

Speed reference: vendor A733 MobileNetV1 uint8 **1.8 ms** (Radxa model zoo page); ours 4.92 ms (measured, debug log §16): **2.7× behind** on the one model that is fully on the NPU. YOLOv8n: vendor 12.6 ms; ours not measured yet (needs MUL/SiLU first, see G9).

### 9.1 Gaps (vendor has it, we do not)

| # | Gap | Evidence | Impact | Fix (layer) | Effort |
| :--- | :--- | :--- | :--- | :--- | :--- |
| G1 | Per-channel quantization | src: `etnaviv_ml.c:640-647` requires `scales == NULL`; hwdb 0x9202 has `NN_PER_CHANNEL_QUANT(_ASYM)` | **Speed, critical**: TF/Ultralytics int8 exports are per-channel, so every conv of those models runs on the CPU (our MobileNet test models are per-tensor) | per-channel scales in the NN descriptor (Mesa) | M–L |
| G2 | A733 op placement on NN | src: §3/§4; vendor list §3 | **Speed**: graph splits and CPU work in MobileNetV2, ResNet, YOLO | ADD/SUB (`etna_ml_lower_add_v8`), pool, concat/slice/pad, transpose (`NN_TRANSPOSE`), activations (Mesa) | L total |
| G3 | TP-class ops with TP = 0 | src: `etnaviv_ml.c:945-962` + `0002`/`0004`: flush, wait, CPU NEON per op | Speed: one submit/wait round trip per op, at least two layout changes per invoke | NN transpose instead of CPU (Mesa) | M |
| G4 | Per-invoke CPU overhead | src: `tfl_device.c:619,665` create/destroy a pipe context every invoke; `etnaviv_ml.c:903-915` per-byte sign loop for int8 | Speed: fixed cost per frame | cache the context per delegate; fold the sign flip into the zero point (Teflon/Mesa) | S–M |
| G5 | Compiled-graph cache | src: `tfl_device.c:526,556` compiles at every interpreter creation; vendor NBG loads in ~4 ms | start-up and model-switch time | cache keyed by model hash (Mesa/Teflon) | M |
| G6 | VIP SRAM planning / coefficient preload | inf: vendor `vpmdPRELOAD_COEFF 2` and 4.36 MB/frame DRAM read | speed/bandwidth | measure DRAM bandwidth first (MC counters) | L |
| G7 | PPU kernels for resize/upsample/float | vendor list §3; PPU proven by `npu-ppu-test` | speed for YOLO necks | Mesa PPU shader path | L |
| G8 | Zero-copy input into Teflon | src: TFLite tensors are CPU memory; kernel PRIME works | camera → NPU copy | Teflon custom option for a dma-buf input | M |
| G9 | SiLU = LOGISTIC + MUL (57× per Ultralytics YOLO) | src: Teflon has no MUL case; A733 LOGISTIC needs TP; zoo ONNX op counts | **Speed, critical for YOLO**: ~60 graph splits per invoke | fuse LOGISTIC+MUL into one NN activation (Teflon pattern + Mesa) | M–L |
| R1 | Hang check 500 ms | src: `etnaviv_sched.c:34-70,150`; vendor 20 s | robustness: a long NN job may be judged hung (inf) | count NN busy as progress or a longer NPU timeout (kernel) | S–M |
| R2 | No priority / cancel | src: none in the etnaviv submit path; hwdb `NN_JOB_CANCELATION` | flight work cannot preempt background NPU work | drm_sched priorities (kernel) | M |
| R3 | `rmmod`/`insmod` re-probe | known: `GC0, revision: 0` | robustness | vendor clock/reset order (kernel) | M |
| R4 | Process-wide statics in Mesa ML | src: `etnaviv_ml.c:893,918` | multi-context / re-init after reset (inf) | move into the context (Mesa) | S |
| R5 | Runtime PM 200 ms autosuspend | src: `etnaviv_gpu.c:1999`; resume = full HW init | latency spike after idle (inf) | `power/autosuspend_delay_ms` now, NPU default later | S |

At parity or better: all NN cores are used (`etnaviv_ml_nn_v8.c:44-66`), async FE wait/link, kernel hang recovery (vendor has it off), thermal cooling device, PRIME import.

### 9.2 Plan (each step is done only when the bench shows it, with no baseline regression)

| Step | Work | Gaps |
| :--- | :--- | :--- |
| 0 | A733 baseline (`testing/baselines/a733.json`); zoo models (cut yolov5s/yolov8n ONNX → onnx2tf full-int8) in the bench; VIPLite on the Radxa 5.15 image for the same models | reference |
| 1 | Per-channel quantization | G1 |
| 2 | A733 NN placement: ADD/SUB first, then SiLU (LOGISTIC+MUL), pool (5×5 as two 3×3), transpose, concat/slice/pad, activations | G2, G3, G9 |
| 3 | Per-invoke overhead and graph cache | G4, G5 |
| 4 | PPU shaders for resize/upsample | G7 |
| 5 | Robustness | R1–R5 |
| 6 | T527 on the same bench (after the A5E deploy) | — |
| later | SRAM planning, zero-copy Teflon input | G6, G8 |

### 9.3 Mesa dev-tree changes and their bench results

**Shipped 2026-12-08 as A7A patches `0005`–`0010`** (`git format-patch shipped-a7a-20261208..npu`; checked to apply in Buildroot order and give the same tree): all bench-checked on the A733 except the opt-in requant. They take effect with the next A7A image build; the A5E still has only `0001`.

Dev tree `~/projects/cubie/mesa-npu`, branch `npu`, on top of tag `shipped-a7a-20261208` (= the Mesa in the shipped A7A image). Build with `tools/mesa_npu_build.sh a7a`, measure with `testing/npu_sweep.py --teflon-lib … --baseline testing/baselines/a733.json` (general guide §7.1). Nothing here is in a board image until the bench passes.

| Commit | Change | Gap | Tested so far | Bench check on the A733 |
| :--- | :--- | :--- | :--- | :--- |
| `adc1b50` (`0005`) | ADD/SUB on the NN engine of v8 cores (keep the ext-cmd decline for v7 only); copy the fused ReLU (it was dropped); Teflon checks SUB's activation and the ReLU6 range; decline `x + x` and per-channel; transpose both inputs to NCHW when their layouts differ | G2 | **done**: `add`, `add_relu`, `add_relu6`, `sub` CPU → NPU bit-exact; `add_alias` CPU; `residual_conv_add` PARTIAL → NPU. Open: MobileNetV2 latency (needs models over SSH) |
| `b454482` (`0008`) | explicit TRANSPOSE of NHWC data moves the bytes (real transpose / detranspose instead of a relabel) | bug | cross-build | **done**: `transpose_nhwc_nchw` WRONG (cosine 0.95) → correct |
| `da32597` (`0009`) | channels-last TRANSPOSE of channels-first data (two detransposes) | bug | cross-build | **done**: `conv_transpose_nhwc` WRONG → correct |
| `e7facf1` (`0006`) | one pipe context per delegate instead of one per invoke; NPU init commands tracked per context (was a process-wide static) | G4, R4 | **done** for probes: conv 3×3 0.21 → 0.11 ms, FC 0.14 → 0.08 ms (5 iterations, noisy). Open: MobileNet latency and switch stage |
| `abfae81` (`0010`) | v8 ADD/SUB as a plain 1×1 convolution (2C → C) instead of the reshaped width-1 form | G2 speed | cross-build | **done**: ADD 56×56×24 1.77 → 0.22 ms (CPU 0.34 ms), bit-exact; MobileNetV2 fully on the NPU 5.94 ms, cosine 0.99986 (shipped: 5.61 ms, **wrong**, cosine 0.978) |
| `5b1f436` (`0007`) | opt-in `TEFLON_PER_CHANNEL=requant`: fold per-channel weight scales into one scale at load time (option C below) | G1 | cross-build; host unit test (`testing/test_mesa_npu.py`) | `--env TEFLON_PER_CHANNEL=requant`: `conv2d_3x3_int8_perchannel` / `dwconv_3x3_int8_perchannel` CPU → NPU and their cosine; then real per-channel models |

**Correctness fixes 2026-12-09/10** (dev tree, after tag `shipped-a7a-0010`; exported 2026-12-10 as A7A patches `0011` (`7d0abd9`), `0012` (`2002785`), `0013` (`7feb0ac`), `0014` (`7668515`), checked to apply in Buildroot order on Mesa 26.1.7 and to equal the dev tree without the `ETNA_NPU_REREAD` debug commit `ae2c3d2`, which is not shipped; in a board image only after the next A7A build; logs `logs/npu-debug-20261209/`, `logs/npu-sweep-a733-20261209-180705`):

| Where | Change | Bug | Bench check on the A733 |
| :--- | :--- | :--- | :--- |
| kernel `linux-cubie` `fb56bf259716` | IRQ handler polls `HI_IDLE_STATE` until every module except FE is idle before signalling fences (vendor `EXPECT_IDLE_VALUE_NOT_FE`), 5 ms limit, counters in debugfs `gpu` | completion IRQ arrives while NN cores still write (seen up to 1.4 ms) | conv 64-320 px exact 48/48 (224 s1 failed 3-4/8); `ETNA_NPU_REREAD` 0 bytes change after fences |
| `7d0abd9` | high bits of the NN slice strides in descriptor word 26 (`further1`, as in the vendor HW_V83 binaries); integer ReLU6 range check in Teflon | 16-bit `in/out_image_y_stride` truncated a slice above 64 KiB (300×300 SSD input); float ReLU6 check declined valid ReLU6 a few ulps above 6 | no separate run; every board measurement of the three fixes below was taken with it in the tree, so it ships with them |
| `2002785` | v8 NN jobs serialized: instruction address desc+0 (not the vendor's desc+1) and 0x10a4 = 0; desc+1 only with `ETNA_MESA_DEBUG=npu_parallel` (same default as the v7 path) | desc+1 let a job start before the previous one finished writing; MobileNetV2 differed on every run (max diff 19-102) | V2 identical every run (max diff 4); switch V1↔V2 PASS; cost ~7 µs per NN job (V1 6.30→6.52, V2 6.41→6.82, SSD 13.54→14.06 ms) |
| `7feb0ac` | stride-2 jobs on odd input sizes start one pixel early (TFLite SAME pads 1 at top/left) | SSD 75→38 and 19→10 dwconv off by one pixel | SSD op7 exact |
| `7668515` | NCHW subgraph outputs detransposed while copying out, read at the tensor offset; NCHW reshape feeding an in-graph op gets a detranspose job | SSD box/class heads (RESHAPE relabelled NCHW bytes) and the backbone output read by CPU layers | SSD pre-NMS cosine 0.9978 → 0.999997, max diff 163 → 7 |

Why the bench missed the overlap race: model accuracy was taken after the warm-up, when the stale data had converged; only the switch stage caught it. Fixed 2026-12-10 (general guide §7): every invoke, warm-up included, is compared with the CPU; outputs that change between invokes or between `--repeat` processes fail; SSD is compared on the tensors feeding `TFLite_Detection_PostProcess` (`compare_inputs_of`), since the sorted detection outputs reorder on tied scores. Open: win the overlap back safely (see §9.5).

G1 options: **A** native per-channel through the A733's `NN_PER_CHANNEL_QUANT` (coefficient layout unknown: capture it from a vendor per-channel `.nb` running under VIPLite on the Radxa 5.15 image); **B** split the convolution into groups of channels with similar scales plus a concat (the upstream idea, Tomeu Vizoso, XDC 2025, with fewer jobs than one per channel); **C** requantize to one scale (done, opt-in, accuracy to be measured). C is the stopgap; A is the target.

### 9.4 Measured model results (A733, Cubie A7Z, 2026-12-08, pinned to a Cortex-A76)

Timing must be pinned (`--pin-cpu 7`): the same library gives MobileNetV1 8.9 ms on a Cortex-A55 and 5.07 ms on a Cortex-A76, so roughly 40 % of each "NPU" inference is CPU work (input copy and sign conversion, the NHWC↔NCHW transposes the A733 stages on the CPU, the pooling/softmax tail). Unpinned numbers, including the older 4.92 ms (A7A), are not comparable. Logs: `logs/npu-sweep-a733-20261208-172503` (shipped) and `-172558` (0001–0010).

| Model | Shipped Mesa (0001–0004) | 0001–0010 | Vendor (Radxa zoo page, not same conditions) |
| :--- | :--- | :--- | :--- |
| MobileNetV1 uint8 | 5.15 ms, cosine 0.99996 | 5.12 ms, cosine 0.99996; CPU: AVGPOOL, SOFTMAX | 1.8 ms |
| MobileNetV2 uint8 | 5.61 ms, **cosine 0.978 (wrong)**; CPU: ADD×10, AVGPOOL | **5.94 ms, cosine 0.99986**; CPU: AVGPOOL | 2.0 ms (per-channel build) |
| SSD MobileNetV1 uint8 | 12.5 ms, **cosine 0.24 (wrong)** | same (not caused by 0005–0010) | — |

2026-12-10 (dev tree with the fixes above, kernel idle-wait, pinned A76): MobileNetV1 6.52 ms cosine 0.99996; MobileNetV2 6.82 ms, max diff 4, same every run; SSD 14.06 ms, pre-NMS cosine 0.999997. The 5.1/5.9 ms numbers above came from overlapped NN jobs and were only correct when the timing happened to work out.

### 9.5 Getting the NN-job overlap back safely

**Done 2026-12-10 (mesa-npu `b1bb4bc`, A7A patch `0015`).** The vendor's dependency mechanism is descriptor word 31 (`further6`) bit 12 (0x1000): set on exactly the jobs that read the previous NN job's output (1003 vendor jobs decoded, no conv counterexample). On the A733 our descriptors must also keep bit 2 (0x4): every value without it hangs the core (measured, 1.5 s per inference with hang recovery). Board results with overlap (desc+1) forced on every job: further6 0x4 or 0x6004 non-deterministic and wrong; 0x1004 and 0x7004 deterministic and correct. Implemented rule: consecutive NN jobs overlap; a job that depends on the previous one (RAW/WAR/WAW, BO + byte ranges) gets 0x1004; a job that depends on an older job that may still be running ends the chain before it (bit 11 = 0x0800 "wait for all" is untested, behind `ETNA_MESA_DEBUG=npu_wait_older`); the last NN job before a TP/CPU op or the end keeps desc+0 + 0x10a4 = 0. `ETNA_MESA_DEBUG=npu_serial` forces the serialized form. Bench (`logs/npu-sweep-a733-20261210-064608`, --repeat 3, pinned A76, kernel with the threaded idle wait): MobileNetV1 6.27 ms (serialized 6.31), MobileNetV2 6.43 ms (6.51), SSD 13.82 ms (14.06); all identical on every invoke and every run, SSD pre-NMS cosine 0.999997. Kernel idle wait in the IRQ thread: max 175 us, average 3.4 us (hard-IRQ version: max 1385 us).

Earlier analysis (kept for the record):

The vendor writes desc+1 (overlap allowed) and still gets correct results, so its descriptors carry a dependency mechanism we do not decode yet. Options, best first:

1. **Decode the vendor's mechanism**: run the same model through VIPLite on the Radxa 5.15 image, capture the command stream and NN descriptors, and diff against ours (candidate undecoded bits: word 0 bit 30, word 18 bit 28, `further2`/`further6`). If a per-job "wait for producer" bit exists, set it only where a job reads the previous job's output.
2. **Overlap only independent jobs** (Mesa, compile time): desc+1 when the next job does not read the previous job's output (parallel branches: SSD heads, Inception, YOLO necks); desc+0 otherwise. Safe without new hardware knowledge; no gain on linear models such as MobileNet.
3. **Fewer jobs**: the cost is per job (~7 µs), so fusing ops (conv + ADD, conv + activation, merged small 7×7 layers) and moving the CPU-staged transposes onto the NN engine (G3) save more than the overlap ever did.

Next: find the SSD error (6 CONV declined, LOGISTIC, CONCAT on the CPU), then cut the CPU share (G3 transposes on NN, G4 per-invoke work) — that is where the gap to the vendor's 1.8 ms is.

