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

Source reading of Mesa 26.1.7 + patches, 2026-12-08. The measured columns are filled from bench reports.

Placement: **NPU** = Teflon claims it and the NPU raises IRQs; **CLAIMED** = claimed, CPU-staged inside Mesa; **CPU** = declined, TFLite runs it on the Cortex-A; **?** = not measured yet. The T527 column describes the T527 with the patches applied; the current A5E image has no Teflon at all (§6).

| TFLite op | Probe | (1) Teflon | (2) etnaviv gate | A733 `0x9202` | T527 `0x9003` | Models that need it | Unit that should run it / next step |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `CONV_2D` (incl. fused ReLU/ReLU6, 1×1, stride 2, int8) | `conv2d_*` | yes | yes (per-tensor quant, no dilation) | **NPU** (measured: smoke test, MobileNet, Inception) | ? | all CNNs | NN. Dilation and per-channel quant are declined: add them. |
| `DEPTHWISE_CONV_2D` | `dwconv_*` | yes | yes | **NPU** (MobileNetV1/V2) | ? | MobileNet, YOLO-lite | NN |
| `FULLY_CONNECTED` | `fully_connected_64x16` | yes (u8/i8) | input channels < 1280 | ? | ? | classifier heads | NN |
| `ADD` / `SUB` | `add`, `add_relu6`, `sub` | yes | **no on A733**: declined when `NN_TENSOR_ADD_EXT_CMD` is set (`0002`) | CPU | ? | MobileNetV2, ResNet, YOLOv8 `C2f`, MobileCLIP | NN: turn `etna_ml_lower_add_v8()` back on; fix fused ReLU copy, mixed layouts, aliased inputs (TODO) |
| `MUL` | `mul` | **no case** | — | CPU | CPU | YOLOv8/v11 SiLU, attention | Frontend case + NN elementwise or PPU |
| `CONCATENATION` axis 3 | `concat_axis3` | yes | yes (axis 3 / −1 only) | ? (expect CLAIMED) | ? | Inception, YOLO neck | NN (output offsets) |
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
| `TRANSPOSE` (NHWC↔NCHW) | `transpose_nhwc_nchw` | yes | yes (two perms) | ? (expect CLAIMED: NEON `0004`) | ? | every graph boundary | PPU shader (TODO gap 3) |
| `RESHAPE` | `reshape` | yes | yes | ? (expect CLAIMED) | ? | most models | no data movement |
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

How to be faster than the vendor: put on the NN engine everything it can do (ADD/SUB, pooling, concat), use **PPU shaders** for the TP-class ops on the A733 (LUT activations, transpose, resize, slice, pad), keep whole graphs in one submit, and feed input zero-copy through `dma-buf`. The PPU path itself works (`npu-ppu-test`, 0.071 ms, measured); Teflon does not use it yet.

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
