# NPU Guide: VeriSilicon VIP9000 on the Allwinner A733 (Cubie A7A / A7Z) and T527 (Cubie A5E)

The **one** NPU reference document (owner, 2026-12-11: one guide, replacing the earlier two-file split; `NPU_ACCELERATION_GUIDE.md` was merged in here). Mainline Linux 7.1 `etnaviv` DRM + Mesa 26.1.7 Teflon (`/dev/dri/renderD128`): hardware, build, how the stack works, where each op runs (NPU or CPU) and why, the kernel/register map, the gap plan to keep every op on the NPU, and the test bench.

| What | Where |
| :--- | :--- |
| Everything about the NPU stack | this guide |
| What the bench expects per op/model/board (machine-readable) | [`testing/npu_matrix.json`](../../testing/npu_matrix.json), kept in step with §4.1 |
| Measured results | `logs/npu-sweep-<board>-<date>/report.md`; baselines in `testing/baselines/` |
| Open tasks | [TODO.md](../../TODO.md) Part II §2 (A733 NPU) only |
| Dated bring-up history | [CUBIE_A7A_DEBUG_LOG.md](../platforms/CUBIE_A7A_DEBUG_LOG.md) §14–§18 |
| Articles (published, not kept up to date) | `docs/articles/hackster_a733_vip9000_npu_etnaviv_teflon.md`, `part6`, `part7` |

Do not start another NPU document; new findings go into this guide, TODO.md or a dated `logs/` folder.

Labels used throughout: **measured** = taken from a board run (log linked); **source** = from reading the code, not yet confirmed on a board. The bench (§11) turns source entries into measured ones.

> **Supported: the A733 only (2026-12-16).** Everything here described as working was measured on the A733 (Cubie A7Z). The T527 has a different NPU (6 NN + 2 TP cores) and is not tested with this stack; its columns are reference notes.
>
> **Top rule (owner, 2026-12-08): the fastest and the best-tested NPU stack.** Every NPU change (kernel, Mesa, Teflon, DT) is measured with the bench in §11 on the A733 and the T527 against the saved baseline before it is committed: no op may move back to the CPU, no cosine may drop, no latency may rise beyond the slack. Each speed-up is recorded with its numbers. The comparison points are the TFLite CPU path and the vendor VIPLite stack. See [DESIGN_DECISIONS.md](../../upstream-remoteproc/DESIGN_DECISIONS.md) and §11 below.

> Visual walkthrough (article): [Freeing the 3.0 TOPS NPU on the Allwinner A733](../articles/hackster_a733_vip9000_npu_etnaviv_teflon.md).

## Contents

1. Hardware · 2. Software stack, build and Mesa patches · 3. Layer model · 4. Op map (NPU or CPU) · 5. Kernel and register map · 6. Live status · 7. Examples · 8. Common issues · 9. Vendor stack comparison · 10. Utilization review and gap plan · 11. Test bench · 12. Audit register · 13. Flight applications

---

## 1. Hardware

DT values are from the mainline device trees in `linux-cubie` (`sun60i-a733.dtsi`, `sun55i-a523.dtsi`). Register-level detail is in §5.

| Parameter | Radxa Cubie A7A (Allwinner A733 — Live Silicon Verified) | Radxa Cubie A5E (Allwinner A527 / T527) |
| :--- | :--- | :--- |
| **NPU Silicon IP** | VeriSilicon Vivante **VIP9000Nano-DI (`HW_V83`)** | VeriSilicon Vivante **VIP9000Nano-SI+** |
| **Chip ID / Revision** | Model `0x9000`, Rev **`0x9202`** (date `2023-05-18`) | Model `0x9000`, Rev **`0x9003`** |
| **Product / Customer / ECO ID** | `0x05090009` / **`0x1000003b`** / `0x08000000` | `0x05090009` / **`0x10000016`** / `0x06000000` |
| **Peak Performance** | **3.0 TOPS class (INT8)** (`420–1120 MHz` OPP) | **2.0 TOPS (INT8)** |
| **NN / TP / Shader Cores** | **8 NN cores** (64 MAD/core), **0 TP cores (`TP_ENGINE = 0`)**, **1 PPU shader core** | **6 NN cores** (64 MAD/core), **2 TP cores**, **1 PPU shader core** |
| **On-Chip VIP SRAM** | **512 KB** (`0x80000`, 128-byte physical width) | **512 KB** (`0x80000`, 64-byte physical width) |
| **MMU Architecture** | MMUv2 Secure AHB + **Page Descriptor (`0x003b4`)** | MMUv2 Secure AHB (`0x00388..0x003a8`) |
| **Physical MMIO Base** | **`0x03600000`** (`0x1000` byte window) | **`0x07122000`** (`0x1000` byte window) |
| **GIC Interrupt Vector** | **`GIC_SPI 65`** (`IRQ_TYPE_LEVEL_HIGH`) | **`GIC_SPI 199`** (`IRQ_TYPE_LEVEL_HIGH`) |
| **Clocks (`bus`, `core`, `reg`)** | `CLK_MBUS_NPU`, `CLK_NPU` (`pll-npu`, DT assigns 1008 MHz), `CLK_BUS_NPU` (parented to `CLK_AHB_NPU`) | `CLK_BUS_MCU_NPU_ACLK` (`mcu_ccu`), `CLK_NPU`, `CLK_BUS_MCU_NPU_HCLK` (`mcu_ccu`) |
| **Resets** | 4 resets in `0x0b04`: `RST_BUS_NPU_CORE`, `RST_BUS_NPU_AXI`, `RST_BUS_NPU_AHB`, `RST_BUS_NPU_SRAM` | 1 reset: `RST_BUS_MCU_NPU` (`mcu_ccu`) |
| **Power Domain & Supply** | `PD_NPU` (PCK-600 domain 4), AXP8191 `dcdc2` (`vdd-gpu-npu`, `800 mV`) | `PD_NPU` (`ppu`) |


On the A733 the 512 KB VIP SRAM is shared with the CPU/E902 through `SYSCTRL+0x08` bit 1 (§5.3).

---

## 2. Software stack, build and Mesa patches

```text
┌─────────────────────────────────────────────────────────┐
│    Application (Python tflite_runtime / C++ / DRM)      │
├─────────────────────────────────────────────────────────┤
│       TensorFlow Lite Engine (libtensorflow-lite.so)    │
├─────────────────────────────────────────────────────────┤
│       Mesa Teflon NPU Delegate (libteflon.so)           │
├─────────────────────────────────────────────────────────┤
│       Mesa 26.1.7 Gallium Etnaviv Driver                │
├─────────────────────────────────────────────────────────┤
│       Mainline Linux 7.1 etnaviv DRM (/dev/dri/renderD128) │
└─────────────────────────────────────────────────────────┘
```

In this Buildroot tree (`project-cubie-a5e`):
* `CONFIG_DRM_ETNAVIV=m` (or `y`) is enabled in `linux.config` to build the open-source kernel DRM driver.
* `BR2_PACKAGE_MESA3D=y` and `BR2_PACKAGE_MESA3D_GALLIUM_DRIVER_ETNAVIV=y` build Mesa's Etnaviv backend.
* The Teflon TensorFlow Lite delegate (`/usr/lib/libteflon.so`) is built because Mesa patch `0001` sets the meson option `teflon` to `true` by default. `BR2_PACKAGE_MESA3D_TEFLON=y` in the defconfigs has no effect: this Buildroot tree has no such option, so it is dropped from `.config`.
* `BR2_PACKAGE_TENSORFLOW_LITE=y` builds the TensorFlow Lite runtime (`/usr/lib/libtensorflow-lite.so`).
* Mesa patches (`project-cubie-a5e/board/radxa/<board>/patches/packages/mesa3d/`), and which build applies them:

| Patch | What it does | A7A / A7Z image (`cubie_a7a_defconfig`) | A5E (`cubie_a5e_defconfig`) |
| :--- | :--- | :--- | :--- |
| **`tcmichals/mesa-cubie`** (`cubie-npu-26.1`) | Replaces deleted patch series `0001`–`0015` via Buildroot `MESA3D_OVERRIDE_SRCDIR = $(TOPDIR)/../mesa-npu`; adds Allwinner hwdb (`0x8303`, `0x9003`, `0x9113`, `0x9202`), `HW_V83` 192-byte NN descriptors, native per-channel INT8, `NN` `ADD`/`SUB` & overlap planning, `AVERAGE_POOL_2D`, NEON staging, `NN+SP` 256-entry `FP21` LUT fused `CONV+SiLU`, and PPU `ETNA_JOB_TYPE_SH` shaders (`LUT`/`COPY`) | used by both `cubie_a7a_defconfig` and `cubie_a5e_defconfig` | built; A733 verified, T527 sweep pending |

  **A5E finding (2026-12-08), fixed 2026-12-08: `cubie_a5e_defconfig` now sets `BR2_GLOBAL_PATCH_DIR`; `bld.a5e` Mesa rebuilt with `0001` (hwdb present, `/usr/lib/libteflon.so` built). Not yet on the board (unreachable); the kernel is unchanged (v4 series untouched). `0002`-`0004` are not applied on the A5E (they target `HW_V83` / no TP).

Quick Buildroot summary:
* `CONFIG_DRM_ETNAVIV=y` (or `=m` for the reload test) in the board `linux.config`.
* `BR2_PACKAGE_MESA3D=y`, `BR2_PACKAGE_MESA3D_GALLIUM_DRIVER_ETNAVIV=y`, `BR2_PACKAGE_TENSORFLOW_LITE=y`.
* `BR2_GLOBAL_PATCH_DIR` pointing at the board `patches/packages` (A7A and, since 2026-12-08, A5E).
* The legacy vendor packages (`BR2_PACKAGE_SUNXI_GALCORE`, `BR2_PACKAGE_TIMVX_DELEGATE`) stay off. The `timvx-delegate` package directory is still in `project-cubie-a5e/package/` but is not selected.

The NPU needs no board-level overlay: the node is in the SoC `.dtsi` (`compatible = "vivante,gc"`, see §1) and `etnaviv` binds to it.

### History: why not the vendor driver

The first T527 bring-up tried the vendor stack: the out-of-tree `sunxi-galcore` kernel module (`/dev/galcore`) and the closed TIM-VX TFLite delegate. On Linux 7.1 it did not build without local patches: the vendor Kbuild passes include paths through `EXTRA_CFLAGS` (ignored by current Kbuild; `ccflags-y` is needed), `in_irq()` and `MAX_ORDER` are gone (`in_hardirq()`, `MAX_PAGE_ORDER`), `platform_driver.remove` returns `void` since 6.11, and `-Werror=missing-prototypes` stops the build. Keeping such a driver alive on every kernel update was judged not maintainable, so the project moved to in-tree `etnaviv` + Mesa Teflon: standard DRM UAPI, `dma-buf` zero-copy, no binary blobs. The A733 vendor stack (`vipcore` / VIPLite) is still used as a reference ("oracle") for register values; see §5 and §9.


### 2.1 Mesa patch effects per board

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

The A7A series has since grown to `0015` (§10.3 lists `0005`–`0015` with their bench results).

---

## 3. Layer model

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

### 3.1 How a model is compiled: Mesa and Allwinner

An NPU needs a compiler: something has to turn the model's layers into NPU jobs. Both stacks have one. Allwinner's runs on a PC before deployment, ours on the board when the model loads.

```text
Allwinner:  model → ACUITY on an x86 PC (optimize, compile) → .nb → VIPLite on the board (load, patch addresses, run)
Mesa:       .tflite → Teflon + etnaviv in libteflon.so on the board (optimize, compile, run)
```

| Step | Allwinner (seen in the `.nb` files and the compiler, §9.2) | Mesa |
| :--- | :--- | :--- |
| Fuse layers | activation, PAD, concat | SiLU, PAD, ReLU, concat scale (`tfl_device.c`) |
| Choose the engine | whole model stays on the NPU | unsupported ops go back to the CPU and split the model |
| Kernels per core, tile size | cost model, tiles up to 255 wide | rule per layer, tiles up to 80 wide (`calculate_tiling_v83()`) |
| On-chip SRAM | caches and intermediate tensors | caches only (`plan_sram_cache_v8()`) |
| Layout (NHWC/NCHW) | NN transpose jobs | CPU |
| Encode weights, write descriptors | offline | at load, cached on disk (`etnaviv_ml_nn_v8.c`) |

The methods are standard compiler work: fuse layers, split them into tiles that fit the on-chip memory, keep data there between layers, avoid CPU round trips. What is not published for this NPU is its descriptor format, limits and costs. Those come from decoding, probes and measurements on the board.

**Decision: extend Mesa, no separate compiler.** Python is used around it: the bench, the probes, the `.nb` decoder and later a tuner that tries tile and SRAM choices on the board (TODO Gate 3e).

**Provenance.** Mesa is MIT. Code for it is written from observed behaviour; no vendor code is copied. Vendor libraries, tools and compiled models stay outside git (`vendor-ref-npu/`).

---

---

## 4. Op map: where each op runs

### 4.1 Op table

Source reading of Mesa 26.1.7 + patches, 2026-12-08. **A733 column measured** on the Cubie A7Z (2026-12-08, `logs/npu-sweep-a733-20261208-082013` shipped Mesa `0001`–`0004`; `…-082951` and `…-084102` with patches `0005`–`0009`); every source-reading CPU/NPU prediction held. T527 column not measured yet.

Placement: **NPU** = Teflon claims it and the NPU raises IRQs; **CLAIMED** = claimed, CPU-staged inside Mesa; **CPU** = declined, TFLite runs it on the Cortex-A; **?** = not measured yet. The T527 column describes the T527 with the patches applied; the current A5E image has no Teflon at all (§2.1).

| TFLite op | Probe | (1) Teflon | (2) etnaviv gate | A733 `0x9202` | T527 `0x9003` | Models that need it | Unit that should run it / next step |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `CONV_2D` (incl. fused ReLU/ReLU6, per-channel INT8, fused SiLU LUT, 1×1, stride 2, int8) | `conv2d_*` | yes | yes (per-tensor & native `HW_V83` per-channel; no dilation) | **NPU**, exact (`cos 0.999986–1.0`; fused `CONV+SiLU` wrong, see §9.2) | ? | all CNNs, YOLOv8n | done (A733) |
| `DEPTHWISE_CONV_2D` | `dwconv_*` | yes | yes (incl. native `HW_V83` per-channel) | **NPU** (`cos 0.99913–1.0`, max diff 1) | ? | MobileNet, YOLO-lite | done (A733) |
| `FULLY_CONNECTED` | `fully_connected_64x16` | yes (u8/i8) | input channels < 1280 | **NPU**, bit-exact | ? | classifier heads | NN |
| `ADD` / `SUB` (incl. fused ReLU/ReLU6, residual) | `add`, `add_relu`, `add_relu6`, `sub`, `residual_conv_add`, `add_alias` | yes (activation checked since `0005`) | v8: conv lowering (`0005`); v7 with ext cmd: declined; `x + x` declined | **NPU**, bit-exact, since `0005` (CPU with `0001`–`0004`); `x + x` CPU | ? | MobileNetV2, ResNet, YOLOv8 `C2f`, MobileCLIP | done (A733) |
| `MUL` | `mul` | **no case** | — | CPU | CPU | YOLOv8/v11 SiLU, attention | Frontend case + NN elementwise or PPU |
| `CONCATENATION` axis 3 | `concat_axis3` | yes | yes (axis 3 / −1 only) | CLAIMED (no IRQ), exact | ? | Inception, YOLO neck | NN (output offsets) |
| `CONCATENATION` other axis | `concat_axis1` | yes | no | CPU | CPU | some detectors | layout change + NN |
| `PAD` | `pad_1`, `pad_conv_s2` | yes (zero pad, no batch pad) | folded into the next `CONV_2D`/`DEPTHWISE_CONV_2D` (VALID, ≤ 3 pixels, only user); alone it needs a TP core | before a conv: **NPU**, bit-exact; alone: CPU | ? | YOLOv8n (7×), PyTorch exports | done (A733) |
| `STRIDED_SLICE` | `strided_slice_ch` | yes | whole channels, stride 1, no TP cores | CLAIMED (offset, no job), exact | ? | YOLO split | done (A733) |
| `MAX_POOL_2D` | `maxpool_2x2_s2`, `maxpool_5x5_s1_same` | yes | equal strides, same quantization, no TP cores | CLAIMED, exact: 2×2 and 3×3 with stride 2 up to 160 pixels wide on the NN engine, others as a CPU step in the graph | ? | Inception, YOLO `SPPF` (5×5 s1) | NN pooling (vendor NN engine has it) / TP |
| `AVERAGE_POOL_2D` | `avgpool_2x2_s2` | yes | v8 depthwise conv when valid-padded | VALID-padded (MobileNetV1/V2, InceptionV1) **NPU**; SAME-padded probe **CPU** | ? | MobileNet GAP | Gate 3c (`SAME` pad / PPU pool) |
| `RESIZE_NEAREST_NEIGHBOR` | `resize_nearest_2x` | yes | exactly 2×, no TP cores | CLAIMED (CPU step in the graph), exact | ? | YOLO FPN 2× upsample | NN job as the vendor does |
| `RELU` (standalone) | `relu` | yes | needs a TP core | CPU | ? | rare (usually fused) | fuse into the previous NN op |
| `RELU6` (standalone) | `relu6` | **no case** | — | CPU | CPU | rare | fuse |
| `LOGISTIC` / `SiLU` (`LOGISTIC+MUL`) / `QUANTIZE` (q8→q8) | `logistic`, `silu` | yes (Teflon LUT + `CONV+LUT` fusion) | `NN+SP` 256-entry `FP21` LUT when preceded by `CONV_2D`; PPU `ETNA_JOB_TYPE_SH` standalone (`0.12 ms`) | **NPU**, bit-exact (`probe_logistic`/`probe_silu` `cos 1.0`, `0.12–0.14 ms`) | ? | YOLO heads & SiLU | done (A733); `t527` via TP LUT |
| `TANH` | `tanh` | **no case** | — | CPU | CPU | MobileCLIP, transformers | TP/PPU LUT |
| `ABS` | `abs_int8` | yes | needs a TP core | CPU | ? | rare | TP/PPU LUT |
| `LEAKY_RELU` | `leaky_relu` | **no case** | — | CPU | CPU | YOLOv3/v4-tiny | TP/PPU LUT |
| `HARD_SWISH` | `hard_swish` | **no case** | — | CPU | CPU | MobileNetV3 | TP/PPU LUT |
| `MEAN` | `mean_hw` | **no case** | — | CPU | CPU | EfficientNet, MobileCLIP | map to average pool |
| `TRANSPOSE` (NHWC↔NCHW) | `transpose_*`, `conv_transpose_*` | yes | yes (two perms) | correct since `0008`/`0009` (NPU/CLAIMED); **was WRONG** for NHWC input and for perm (0,2,3,1) of NN output | ? | every graph boundary | NN transpose (gap G3) |
| `RESHAPE` | `reshape` | yes | yes | CLAIMED, exact | ? | most models | no data movement |
| `SOFTMAX` | `softmax` | **no case** (by design) | — | CPU | CPU | classifiers | keep on the CPU (precision) |

---

### 4.2 What each layer declines (summary)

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
| Model switching in one process | Teflon + MMU context reset (§3) | ? | ? | switch |
| No etnaviv/NPU kernel errors | kernel log | checked after every step | same | all |
| DRM GEM leak | kernel | ? | ? | leak |
| Zero-copy V4L2/CMA `dma-buf` → NPU | PRIME | **PASS** (measured) | ? | on-target tool |
| PPU compute shader | kernel + `npu-ppu-test` | **PASS** (measured) | ? | on-target tool |


---

## 6. Live status (Cubie A7A)

### Quick On-Target Sanity Checks
```sh
dmesg | grep -i etnaviv
ls -l /dev/dri/renderD128
```

### Path B: Direct PPU Compute Shaders (`etnaviv` DRM — **PASS**)
The NPU's programmable Vivante PPU shader core runs directly via `DRM_IOCTL_ETNAVIV_GEM_SUBMIT` on `/dev/dri/renderD128`:
* **Tool**: [`project-cubie-a5e/board/radxa/cubie_a7a/src/npu_ppu_compute_test.c`](../../project-cubie-a5e/board/radxa/cubie_a7a/src/npu_ppu_compute_test.c) (`/usr/bin/npu-ppu-test`)
* **Verified Result (Cubie A7A, Linux 7.1 `PREEMPT_RT`, `0x9202`)**:
  * **10/10 consecutive runs PASS**, **`0.052–0.950 ms`** per dispatch, **5/5 bit-exact IEEE-754 float32 outputs** (`fill = 1, 2, 3, 5, 7` → `0x3d808000`, `0x3e008000`, `0x3e40c000`, `0x3ea0a000`, `0x3ee0e000`), **0 MMU faults**, **0 hangs**, clean `GIC_SPI 65` completion.
  * Cold-boot determinism fix: replaced the uninitialized `c3_512` uniform in `dp2x8` with a 28-DWORD shader (`img_load.u8` → `lshift.s32` → `rshift.s32` → `i2f.s32` → `mov t2, u2` → `mul` → `img_store.u8`) using an explicitly loaded uniform `u2` (`VIVS_SH_HALTI5_UNIFORMS(8..11)`) and non-overlapping per-row thread writes (`WORKGROUP_COUNT_X = 0`, `WORKGROUP_COUNT_Y = 5`).

### Zero-Copy V4L2 / CMA `dma-buf` PRIME → NPU (**PASS**)
Video and camera buffers (`V4L2` or CMA `dma-heap`) import into `etnaviv` without CPU `memcpy` via `DRM_IOCTL_PRIME_FD_TO_HANDLE`:
* **Tool**: [`project-cubie-a5e/board/radxa/cubie_a7a/src/npu_v4l2_dmabuf_test.c`](../../project-cubie-a5e/board/radxa/cubie_a7a/src/npu_v4l2_dmabuf_test.c) (`/usr/bin/npu-v4l2-dmabuf-test`)
* **Verified Result (Cubie A7A)**:
  * **V4L2 `VIDIOC_EXPBUF` (`/dev/video0`, `sun6i-csi-capture`) → PRIME → PPU shader**: **`0.206 ms`**, bit-exact `0x3ea0a000` (`fill = 5`), **PASS**.
  * **CMA `dma-heap` (`/dev/dma_heap/default_cma_region`) → PRIME → PPU shader**: **`0.220 ms`**, bit-exact `0x3ea0a000` (`fill = 5`), **PASS**.

### Path A: `HW_V83` NN Engine + Mesa 26.1.7 Teflon (**PASS since 2026-11-30**)

> [!NOTE]
> Current status (2026-12-08): the NN engine works on the A733 after the `SYSCTRL 0x03000008` bit 1 (VIP SRAM to NPU) fix and Mesa patches `0003`/`0004`. MobileNetV1 4.92 ms (cosine 0.999958), MobileNetV2 5.37 ms, InceptionV1 18.66 ms, and 6/6 `npu-smoke-test` bit-exact. See [CUBIE_A7A_DEBUG_LOG.md §16](../platforms/CUBIE_A7A_DEBUG_LOG.md). The rest of this subsection is the history of the bring-up. §4.1 lists what is still missing, and §11 below describes how it is tested.

How the fixes work (VIP SRAM window, `initcmd`, `MODE1_K` PDMODE, `SYSCTRL+0x08` bit 1): §5. Dated history: [CUBIE_A7A_DEBUG_LOG.md](../platforms/CUBIE_A7A_DEBUG_LOG.md) §14–§16 and the 5.15 oracle dump [`logs/a7a-npu-oracle-20261125/ORACLE_DIFF.md`](../../logs/a7a-npu-oracle-20261125/ORACLE_DIFF.md).

---

## 7. How-To Use Examples

### A. Python `tflite_runtime` + Mesa Teflon Delegate
*(Requires `tflite_runtime` Python package in rootfs; the default A7A Buildroot image ships C/C++ `libtensorflow-lite.so`.)*
```python
import numpy as np
import tflite_runtime.interpreter as tflite

# 1. Load Mesa Teflon NPU delegate
teflon_delegate = tflite.load_delegate("/usr/lib/libteflon.so")

# 2. Create interpreter with NPU delegate
interpreter = tflite.Interpreter(
    model_path="model_quant.tflite",
    experimental_delegates=[teflon_delegate],
)
interpreter.allocate_tensors()

in_det = interpreter.get_input_details()[0]
out_det = interpreter.get_output_details()[0]

# 3. Run inference
x = np.zeros(in_det["shape"], dtype=in_det["dtype"])
interpreter.set_tensor(in_det["index"], x)
interpreter.invoke()
y = interpreter.get_tensor(out_det["index"])
print("Output shape:", y.shape, "sample:", y.flat[:8])
```

### B. C/C++ TFLite External Delegate (`libteflon.so`)
```cpp
#include <cstdint>
#include <cstdio>
#include <vector>
#include "tensorflow/lite/c/c_api.h"
#include "tensorflow/lite/delegates/external/external_delegate.h"

int main() {
    TfLiteModel* model = TfLiteModelCreateFromFile("model_quant.tflite");
    TfLiteInterpreterOptions* opts = TfLiteInterpreterOptionsCreate();

    TfLiteExternalDelegateOptions ext_opts =
        TfLiteExternalDelegateOptionsDefault("/usr/lib/libteflon.so");
    TfLiteDelegate* delegate = TfLiteExternalDelegateCreate(&ext_opts);
    TfLiteInterpreterOptionsAddDelegate(opts, delegate);

    TfLiteInterpreter* interp = TfLiteInterpreterCreate(model, opts);
    TfLiteInterpreterAllocateTensors(interp);

    TfLiteTensor* in = TfLiteInterpreterGetInputTensor(interp, 0);
    std::vector<uint8_t> zeros(TfLiteTensorByteSize(in), 0);
    TfLiteTensorCopyFromBuffer(in, zeros.data(), zeros.size());

    TfLiteInterpreterInvoke(interp);

    const TfLiteTensor* out = TfLiteInterpreterGetOutputTensor(interp, 0);
    std::vector<uint8_t> res(TfLiteTensorByteSize(out));
    TfLiteTensorCopyToBuffer(out, res.data(), res.size());
    std::printf("First output byte: %u\n", res[0]);

    TfLiteInterpreterDelete(interp);
    TfLiteExternalDelegateDelete(delegate);
    TfLiteInterpreterOptionsDelete(opts);
    TfLiteModelDelete(model);
    return 0;
}
```
Cross-compile:
```sh
aarch64-buildroot-linux-gnu-g++ -O2 -o tflite_teflon_demo demo.cpp \
    -ltensorflow-lite -ldl
```

### C. Standalone Vivante PPU Compute Shader (`etnaviv` DRM)
Build and run the verified cold-boot-deterministic PPU compute shader tool (`npu_ppu_compute_test.c`):
```sh
aarch64-buildroot-linux-gnu-gcc -O2 -Wall -Wextra -o npu-ppu-test \
    project-cubie-a5e/board/radxa/cubie_a7a/src/npu_ppu_compute_test.c
scp -O npu-ppu-test root@192.168.0.194:/usr/bin/npu-ppu-test
ssh root@192.168.0.194 "/usr/bin/npu-ppu-test"
```

### D. Zero-Copy V4L2 / CMA `dma-buf` PRIME → NPU PPU Shader
Import a V4L2 capture buffer (`VIDIOC_EXPBUF`) or CMA `dma-heap` buffer directly into `etnaviv` via `DRM_IOCTL_PRIME_FD_TO_HANDLE` and run a PPU compute shader without CPU copies (`npu_v4l2_dmabuf_test.c`):
```sh
aarch64-buildroot-linux-gnu-gcc -O2 -Wall -Wextra -o npu-v4l2-dmabuf-test \
    project-cubie-a5e/board/radxa/cubie_a7a/src/npu_v4l2_dmabuf_test.c
scp -O npu-v4l2-dmabuf-test root@192.168.0.194:/usr/bin/npu-v4l2-dmabuf-test
ssh root@192.168.0.194 "/usr/bin/npu-v4l2-dmabuf-test && /usr/bin/npu-v4l2-dmabuf-test --cma"
```

---

## 8. Community Questions, Common A733 NPU Issues & Fixes

| Issue | Root Cause | Mainline Fix / Workaround |
| :--- | :--- | :--- |
| **T527 `*_t527.nb` fails `vpm_run` on A733** | T527 (`0x9003`: 6 NN / 2 TP) vs A733 (`0x9202`: 8 NN / **0 TP**, `HW_V83`, `SLICE=1`, `FP_POST_SCALE=1`) are binary-incompatible. | Mesa Teflon compiles standard `.tflite` files on-device at runtime—no Acuity Docker or per-SoC `.nb` exports. |
| **VIPLite `2.0.3.4-AW` vs `2.0.3.2` mismatch / missing libs on R6 & Trixie** | Proprietary `/dev/vipcore` and `libNBGlinker.so` blobs break across kernel/rootfs versions. | Uses standard Linux DRM UAPI (`/dev/dri/renderD128`, `etnaviv 1.4.0`) + Buildroot-compiled `libteflon.so`. |
| **Scrambled YOLO / Frigate bounding boxes** | `vip_query_output` reports NHWC while VIP9000 NN writes planar NCHW, and `0x9202` has `TP_ENGINE = 0`. | Teflon `0002` patch performs exact `NHWC ↔ NCHW` transpose/detranspose with GPU fence sync. |
| **NMS / TopK / Softmax accuracy loss on NPU** | Quantizing post-processing inside monolithic `.nb` breaks coordinate/score precision. | TFLite external delegate automatically keeps `NMS`, `TopK`, `Softmax`, and unsupported ops on Cortex-A76/A55 CPU. |
| **`aw_nna_vip` fails to compile on mainline 6.6 / 7.1** | Out-of-tree vendor driver depends on BSP 5.15 headers (`sunxi-autogen.h`). | Replaced with mainline `drivers/gpu/drm/etnaviv` + DT/CCU/reset/PDMODE patches. |
| **`0x03600000` register reads hang board** | Missing `PD_NPU`, `CLK_AHB_NPU` parent, or any of the 4 resets in `0x0b04`; or device runtime-suspended. | Parent `bus-npu` to `ahb-npu`, deassert resets via `reset_control_array`, only read MMIO while `runtime_status=active`. |
| **NN `Conv2D` returns constant output / ignores DRAM inputs on mainline Linux** | `SYSCTRL 0x03000008` bit 1 defaults to `1` (`0x00000002`) after reset, mapping the 512 KB shared VIP SRAM away from the NPU to CPUX/E902 (vendor `boot0`/5.15 clears it to `0`). | `sunxi_sram.c` (`allwinner,sun60i-a733-system-control`) clears `SYSCTRL+0x08` bit 1 at boot, restoring 100% bit-exact NN `Conv2D` (`max_diff = 0`, `Cosine = 1.000000` across all 6 `npu-smoke-test` models). |
| **PPU shader (`npu-ppu-test`) non-deterministic after cold boot** | `dp2x8` read uninitialized `c3_512` uniform and 16 X-threads overlapped writes. | Replaced with 28-DWORD shader loading explicit `u2` uniform (`VIVS_SH_HALTI5_UNIFORMS(8..11)`) and non-overlapping rows. |

---

## 9. Vendor Stack & Competitor Comparison (Allwinner VIPLite vs. Mesa Teflon vs. NXP i.MX8MP)

| Layer / Metric | Allwinner Vendor BSP (Linux 5.15 / VIPLite `.nb`) | Mainline Linux 7.1 `etnaviv` + Mesa Teflon (`tcmichals/mesa-cubie`) | NXP i.MX8M Plus (`VIP8000` / Mesa Teflon reference) |
| :--- | :--- | :--- | :--- |
| **Kernel driver** | Out-of-tree `vipcore` (`VIPLite 2.0.3.x`, `/dev/vipcore`) | In-tree `etnaviv` DRM (`/dev/dri/renderD128`) | In-tree `etnaviv` DRM |
| **Model format** | Offline `.nb` compiled per SoC by ACUITY Docker | Standard `.tflite` compiled on-board at load time | Standard `.tflite` |
| **Portability** | `.nb` locked per SoC (`T527` ≠ `A733`) | Single `.tflite` runs across A733, T527, i.MX8MP | Upstream Mesa target |
| **Kernel maintenance** | Breaks across kernel upgrades (removed Kbuild/IRQ APIs) | Follows mainline Linux | Follows mainline Linux |
| **Zero-copy camera** | Proprietary `AW_VIP` / vendor ION | Standard V4L2/CMA `dma-buf` PRIME | `dma-buf` PRIME |

### 9.1 Head-to-Head Inference Latency Table (Pinned CPU 7 on Cubie A7Z `0x9202`, Gate 3c, 2026-12-17)

| Model (Quantized INT8/UINT8) | Mainline Mesa Teflon (`A733`, Gate 3c) | Allwinner VIPLite `.nb` (`A733`, Radxa Zoo) | NXP i.MX8MP Mesa Teflon (`VIP8000`, Freescale) | Primary Gap vs. Allwinner `A733` |
| :--- | ---: | ---: | ---: | :--- |
| **MobileNetV1 (224×224)** | **3.6 ms** (`Cosine 0.999958`) | 1.80 ms | ~7.90 ms | All on the NPU; the gap is in how the jobs are built (tiles, VIP SRAM use, cost per job), not broken down |
| **MobileNetV2 (224×224)** | **4.3 ms** (`Cosine 0.999863`) | 2.00 ms | — | Same (`0` ops on the CPU) |
| **SSD-MobileNetV1 (300×300)** | **9.7 ms** (`Cosine 0.999981` pre-NMS) | — | ~24.4 ms (`SSDLite MobileDet`) | 6 `CONV_2D` declined, boundary transposes |
| **InceptionV1 (224×224)** | **8.7 ms** (`Cosine 0.999999`) | — | — | `MAX_POOL_2D`: 4 on the NN engine, 9 as CPU steps inside the NPU graph |
| **YOLOv8n (640×640 INT8), network only** | **~20.3 ms** | 12.60 ms | ~33 ms (`YOLOX` reference) | SiLU as separate jobs (up to ~9 ms; the vendor fuses it, with per-tensor weights); `RESIZE×2` and `MAX_POOL×3` as CPU steps inside the NPU graph |
| **YOLOv8n with box decoding on the CPU** | **25.8 ms** (right detections on a photo) | — | — | Box decoding is only 0.25 ms; the rest is the NPU part with its CPU steps (see below) |

*(Vendor A733 zoo times from `docs.radxa.com` for NPU-only frames: MobileNetV1 1.8 ms, MobileNetV2 2.0 ms, ResNet50 7.3 ms, YOLOv8n 640 12.6 ms, YOLOv5s 640 20.1 ms + 32 ms CPU post-process. Matching Radxa Linux 5.15 VIPLite CPU % via `npu_perf_compare.py --compare` remains on the roadmap. i.MX8MP Mesa Teflon numbers are from public upstream Mesa/Linumiz/Phoronix benchmarks.)*

The vendor times in the table are published by Radxa, not measured here. Two of Radxa's other published times were checked on our A7Z with the vendor system (5.15.147, VIPLite 2.0.3.4, NPU at 1008 MHz, CPU 7, 100 runs, median, 2026-12-17) and hold within about 5 %: YOLOv5s 20.05 ms on the NPU and 20.6 ms for the whole run (published 20.1), ResNet50 7.6 and 8.1 ms (published 7.3). The input copy is not in these times. Allwinner's model compiler (VeriSilicon ACUITY) was not run. Its licence forbids to disassemble, decompile or reverse engineer the software, and we did not want to risk that for an open-source driver. The download was deleted unused (owner, 2026-12-17). The vendor's YOLOv8n time is for the NPU part only; whether its network is cut at the same point as ours is not known.

Speed work stops here (owner, 2026-12-18): our times are about twice the vendor's, which is good enough for this project; closing the gap is left to Mesa developers. To get the vendor's speed, run Allwinner's own stack (VIPLite, `vipcore` driver) on Radxa's 5.15 image. Our Buildroot images use mainline Linux with `etnaviv` and have no `vipcore` driver, so they cannot run it.

### 9.1a Help wanted: time the same models with Allwinner's compiler

We do not run Allwinner's compiler (licence, see the note above), so the Allwinner column for MobileNet and YOLOv8n is still published numbers, for models that may differ from ours. Someone who already uses ACUITY for A733 work could check them. Results are welcome as a GitHub issue on this repo.

**Models**, the exact files our numbers come from:

| File | sha256 | Origin |
| :--- | :--- | :--- |
| `mobilenet_v1_1.0_224_quant.tflite` | `ecc3a67c47c5a609ec35f6a58a7d97532834e43df4cb7d3f1204a8164b7d20dd` | TensorFlow hosted models, `mobilenet_v1_1.0_224_quant.tgz` |
| `mobilenet_v2_1.0_224_quant.tflite` | `f08d447cde49b4e0446428aa921aff0a14ea589fa9c5817b31f83128e9a43c1d` | TensorFlow hosted models, `mobilenet_v2_1.0_224_quant.tgz` |
| `yolov8n_int8.tflite` | `c6908a3db2bff04ee8399da7c68db740f8c2124b8c24159806e5b2feee565a6b` | Ultralytics `yolov8n.pt`, int8 TFLite export, 640x640, per-channel weights |

Test image: Ultralytics `bus.jpg`.

**What to measure**, on an A733 board (Cubie A7A/A7Z or another):

1. Import the `.tflite` files as they are, keeping their quantization, so both stacks run the same 8-bit numbers. If ACUITY must requantize, say so.
2. `vpm_run`, 100 runs pinned to one big core (CPU 7), median of the NPU time and of the whole run. Also the input copy, if it can be measured.
3. The outputs for `bus.jpg`. We compare them with the TFLite CPU result by the largest difference, as in "How the output is checked".
4. For YOLOv8n: where the network is cut (whole model, or head on the CPU as in the vendor's `yolov8n_6.onnx`), and the time of the part on the CPU.
5. ACUITY and VIPLite versions, kernel, NPU clock, and the sha256 of each `.nb`.

The `.nb` files themselves would help most: we can run ready-made `.nb` files on our board with `vpm_run` and time both stacks side by side, without the compiler. Only share them if their licence allows it.

Our numbers for the same files are in the table above (Mesa: whole invoke, input and output copies included).

### 9.2 Why Mainline Currently Trails Allwinner on YOLOv8n — and the Parity Plan

| Gate | Status | Change in `tcmichals/mesa-cubie` | Measured / Target Impact |
| :--- | :--- | :--- | :--- |
| **Gate 1 + Pool** | **DONE** (2026-12-13) | Native `HW_V83` per-channel INT8 (`per_channel_post_mul=1`, v4 cache), `AVERAGE_POOL_2D`, NEON staging | `YOLOv8n` moves off CPU (`162.2 ms`), `MobileNetV1`/`V2` `5.1–5.3 ms` |
| **Gate 3a** | **DONE**, corrected 2026-12-16 | `NN+SP` 256-entry `FP21` LUT fused `CONV+SiLU` (57×), PPU `ETNA_JOB_TYPE_SH` (`LUT`/`COPY`), `ADD+CONCAT` isolation | `YOLOv8n` time withdrawn (fused LUT did not run, see below); `probe_logistic`/`probe_silu` `0.12 ms` (`cos 1.0`) |
| **Gate 3b** | **DONE** (2026-12-16) | VIP SRAM `FULL_CACHE` (`f717c65`), native stride 2 (`4605643`), `PAD`+`CONV` fold (`1846648`) | `YOLOv8n` time withdrawn, `MobileNetV1` `5.22 → 3.94 ms`, `SSD` `13.4 → 11.6 ms`; per-step table below |
| **Gate 3c** | First step **DONE** (2026-12-16), rest next | Whole model on the NPU: Concat by placement, `RESIZE_NEAREST_NEIGHBOR` 2× as an NN job, `MAX_POOL_2D` on NN pooling/PPU, `STRIDED_SLICE` as an address offset | First step: channel slices are offsets without a job; max pooling and 2× resize are CPU steps inside the graph on channels-first data (`etnaviv_ml_tp.c`). `YOLOv8n` 65.2 → 45.3 ms (15 → 4 subgraphs), `InceptionV1` 19.3 → 15.2 ms, output byte-identical to before. Switches: `ETNA_ML_NO_SLICE`, `ETNA_ML_NO_MAX_POOL`, `ETNA_ML_NO_RESIZE`. Sweep: `logs/npu-sweep-a733-20261216-224131`. Then all LUTs and tensor copies as NN jobs with 4 channels instead of shader jobs: `YOLOv8n` 33.7 ms, output byte-identical. 2026-12-17: tile size per layer, stride-2 max pooling on the NN engine, small parts left to the CPU: `YOLOv8n` 25.8 ms, `InceptionV1` 8.7 ms |
| **Gate 3d** | Planned | Boundary transposes as NN jobs, zero-copy `dma-buf` Teflon input | Cuts the fixed per-invoke CPU copy/sign-flip/transpose time |
| **Gate 3e** | Planned | Kernels per core, larger tiles, tensors in VIP SRAM, safe `NN+SP` overlap | Target with 3c–3d: `~1.8–2.5 ms` MobileNet, `~12–18 ms` YOLOv8n |

#### Correction 2026-12-16: the fused `CONV+LUT` did not run

Word 20 bits 27-29 of the descriptor select the ALU function. The vendor's NN+SP jobs use 7 (`unused9 = 0xe`, `0x1e` with stride 2); Mesa left 0, so the LUT was never applied and the output was the plain convolution, clamped. Every fused `CONV+LOGISTIC` was wrong and every fused SiLU approximate. In YOLOv8n the boxes had cosine 0.987 and all class scores were 0, while the cosine over the whole output read 0.999518. All YOLOv8n times with fusion (Gates 3a and 3b, including the table below) are for wrong output and are withdrawn. Without fusion (`ETNA_ML_NO_SP_LUT=1`) the model takes 142.7 ms, box cosine 0.99974, score cosine 0.957. Fixed in `ce8c7e3` for per-tensor weights; for per-channel weights the hardware uses the scale of the first channel only, so the fusion is declined. Their SiLU runs as a second NN job instead, a 1x1 pass-through convolution with the LUT (`ETNA_ML_NO_NN_LUT=1`: shader): YOLOv8n 142 to 65 ms with identical output. A depthwise pass-through hangs the NPU.

YOLOv8n on a street photo (`npu_exact_check.py --image`): the NPU, the CPU and exact arithmetic find the same four people and one bus, scores within 0.05; in 33 checked layers the NPU is on average closer to exact than the CPU.

#### Small graph parts stay on the CPU (2026-12-17, `93b82d3`)

TFLite cuts the graph at every operator Teflon declines, and each part copies its inputs to the NPU and its outputs back. At the end of YOLOv8n (box decoding) this gave three small parts: one with a `RESHAPE`, `LOGISTIC` and `QUANTIZE`, and two with a single `RESHAPE`. The first took 3.4 ms of copies for 0.8 ms of NPU work. `drop_small_partitions()` in `tfl_device.c` now leaves a part to TFLite if it has no convolution, fully connected, pooling or resize operator and another part of the model has one. A model with only small parts is delegated as before. A part with a `CONCATENATION` always stays on the NPU: a convolution in another part may write its input in the scale of the concat output, which TFLite would misread. The first version missed this and gave wrong output on 1 of 1300 random graphs (r27441, now in the default suite); YOLOv8n was not affected.

YOLOv8n, old and new build run alternately, 6 pairs: 31.2 to 28.6 ms (median), faster in all 6, output byte-identical for two inputs. Box decoding is not the rest: a model cut just before it is only 0.25 ms faster (2026-12-17).

Where YOLOv8n's time goes (2026-12-17, `ETNA_ML_PROFILE=1`, which waits after every job, so the sum is higher than a normal run): convolutions 16.3 ms (91 jobs), SiLU as separate LUT jobs 8.5 ms (59), input copy 2.4 ms, output read 1.4 ms, 2× resize on the CPU 1.5 ms (2), 5×5 max pooling on the CPU 1.0 ms (3). Of the input copy, 1.3–1.9 ms was a byte loop that flips the sign of the int8 input; with NEON (`48a06b0`) YOLOv8n went from 27.9 to 26.9 ms (3 pairs, old and new build run alternately, output byte-identical). More CPU threads do not help (1, 2, 4 threads: 28.8, 28.9, 28.4 ms). `TEFLON_KEEP_SMALL_PARTITIONS=1` gives the old behaviour; use it to test these operators on the NPU inside larger graphs.

#### How the output is checked (2026-12-16)

One cosine over a whole model hid the LUT bug and a race. Before every Mesa NPU commit:

1. `testing/npu_graph_check.py --board root@<ip>`: 88 fused variants and 300 random graphs, judged on the largest difference of each output. Two inputs alternate, because with one input a job that reads too early finds the right data of the invoke before. Add fresh seeds with `--suite random --first N --count M`.
   A graph that is out of tolerance against the CPU is calculated again with exact arithmetic on the same inputs (2026-12-17). It passes, with a `NOTE` line, only if the NPU is in tolerance of the exact values and the CPU is further away. First case: r26145, NPU 1 step off, CPU 4.
2. `testing/npu_exact_check.py --board root@<ip> MODEL.tflite`: every layer against exact arithmetic (per-tensor uint8). **TFLite's CPU kernels are not an exact reference**: the optimized depthwise kernel rounds twice and is off by one in 11-14 % of the values of the first depthwise layer of MobileNetV1/V2, which grows to 31 of 255 at the MobileNetV1 output.
3. `testing/npu_sweep.py` and the unit tests.
4. A long repeat run (2026-12-17): `testing/npu_sweep.py --host <ip> --stages models --only yolov8n --iters 12000` (and 1000 invokes of each other model). Every invoke must give the same output. The default 20 invokes did not catch a wrong YOLOv8n result that came once in about 2000 invokes (see below).

**Rare wrong results from the SRAM image cache (found and fixed 2026-12-17, `c80f0f9`).** From the larger tiles (`72d0b0e`) on, about one YOLOv8n invoke in 2000 gave a wrong result: same input, errors in every output scale, up to 255 steps in 10,000–16,000 values. Found while comparing builds; the gate had passed. It needed both the SRAM image cache and the larger tiles (none in 6000 invokes with `ETNA_ML_V8_CACHE=none`, `=kern` or `ETNA_ML_NO_BIG_TILES=1`), and running each job alone made it more frequent (12 in 6000). The image cache now holds two rows of tiles instead of one, and jobs that use the SRAM cache no longer overlap (all of them cache at the same address). Result: 0 in 24,000 normal invokes, 0 in 6000 with every job alone, 0 in 12,000 in the gate; MobileNetV1 and V2 0.1 ms slower.

| Model | NPU against exact | CPU against exact |
| :--- | :--- | :--- |
| MobileNetV1, 29 layers | every value equal | up to 79 steps in one layer |
| MobileNetV2, 64 operators | equal up to the first `ADD`, which is off by one in 1.2 % of values; later layers build on that | further from exact than the NPU in every layer where they differ |

The cosines in this guide compare with the TFLite CPU kernels and count 128 as zero, which raises them for outputs that are mostly 0.

#### Gate 3b per step (A7Z `0x9202`, pinned CPU 7, 2026-12-16)

Mean of 30 invokes (YOLOv8n 10) per cell, ms. Every invoke was compared with the CPU; outputs were identical on every invoke, with no etnaviv errors in the final code.

| Step (A/B toggle) | MobileNetV1 | MobileNetV2 | SSD | InceptionV1 | YOLOv8n (wrong output) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Gate 3a | 5.22 | 5.28 | 13.37 | 20.39 | 95.36 |
| + kernel cache only (`ETNA_ML_V8_CACHE=kern`) | 4.58 | 4.87 | 12.56 | 18.97 | 92.04 |
| + image and kernel cache (default `both`) | 3.88 | 4.67 | 11.64 | 18.64 | 90.81 |
| + native stride 2 (`ETNA_ML_NO_NATIVE_S2=1` disables) | 3.92 | 4.69 | 11.51 | 19.28 | 88.15 |
| + `PAD` fold (`TEFLON_NO_PAD_FOLD=1` disables) | 3.94 | 4.69 | 11.56 | 19.28 | **59.19** |

InceptionV1 loses 0.6 ms with native stride 2 because the reshuffle computed its 7×7 first layer wrongly (single 7×7 SAME conv at 224 px: cosine −0.016, native: bit-exact). The model's final cosine (0.99958) had hidden it.

Wrong results fixed on the way (single-op probes, now in the bench as `conv2d_7x7_s1`, `conv2d_7x7_s2`, `dwconv_5x5_s2_odd`, `pad_conv_s2`): stride-2 SAME convolutions with 4×4, 6×6, 7×7 and 8×8 kernels; 7×7 stride 1; depthwise 7×7 and odd-sized 5×5 stride 2. Stride 2 with kernels of 9×9 and larger was still wrong and is declined since the shape audit below.

#### Shape audit (A7Z, 2026-12-16, mesa-npu `b139c66` `350e718` `e7e963d`)

About 260 single-op models, each compared with the CPU on every invoke. Mesa claimed many shapes its lowering does not handle. Now each one is right on the NPU or declined to the CPU; no shape that was right before lost the NPU, except CONCATENATION with mixed scales, which was never exact.

| Op | Was wrong | Now |
| :--- | :--- | :--- |
| `CONV_2D`, `DEPTHWISE_CONV_2D` | stride 3 and above, unequal strides, non-square kernels (some hung the NPU), 13×13, stride 2 with 9×9 and above, 1×1 depthwise (hang), depth multiplier, dilation on version 1 ops | declined |
| `DEPTHWISE_CONV_2D`, `AVERAGE_POOL_2D` | 2–7 channels: crash of the process | fixed, bit-exact on the NPU |
| `FULLY_CONNECTED` | fused ReLU ignored; 4D input | ReLU fixed; 4D input declined |
| `ADD`, `SUB` | broadcasting (read out of bounds), batch 2 | declined |
| `CONCATENATION` | inputs with a different scale than the output, batch 2 | declined |
| `AVERAGE_POOL_2D` | 1×1 (hang), non-square windows that are not global | declined |

InceptionV1 has concats with mixed input scales. Declining them cost 2.5 ms (19.5 to 22.0 ms); since `d4062fc` the convolutions before a concat write in its scale, which gives 19.3 ms and cosine 0.999999 (was 0.999584). Not done for ReLU6, shared tensors and model outputs (`TEFLON_NO_CONCAT_RESCALE=1` disables it).

#### Verified `HW_V83` Hardware Spec (`yolov5s_rt_uint8_a733.nb` decode + A733 silicon, 2026-12-16)
- **VIP SRAM `FULL_CACHE`**: window `0x18000..0x80000`; `image_cache` first, `kernel_cache` right after it, mode 1, `kpat = (0, 0, 0)`, otherwise `NO_CACHE` with `0x0..0x0`. The vendor's kernel cache is `align(stream + 0xc0, 0x100)`, at least `0xa00`, without the SP LUT tail (`0x1040` bytes); Mesa uses the same with `0x200` alignment. Its image cache can be smaller than Mesa's bound. `further6` bits 13–14, which Mesa sets with the cache, are the dependency field of the second input (vendor compiler), not an SRAM flag; results were the same without them. E902 runs in System SRAM A2 (`0x00040000`) and never shares the NPU's SRAM.
- **Native stride 2 (`CONV_2D`)**: `unused9 = 0x10` (word 20 bit 30 only). **Not `0x1e`**: the vendor also sets `0xe`, on stride-1 convs too, but with Mesa's descriptor that hangs the NPU on every job. `pooling = NON`, `pooling_xy_size = 1`, `out_image_x/y_size = out × 2`, strides of the real output, even tile sizes, original weights. Kernels 2×2 to 8×8 (input buffer depth 9). A tile 128 wide hangs; 6 rows with a 7×7 kernel give wrong, changing output.
- **Start offset**: 5-bit two's complement `−padding` (3 bits + `in_image_x/y_offset_bit_3` + sign in `unused7_2`/`unused7_3`), for stride 1, first-pixel and native stride 2.
- **What the vendor still does that Mesa does not** (same decode, 69 NN jobs): 35 jobs read or write an intermediate tensor directly in VIP SRAM instead of DRAM; tiles up to 40 rows high (Mesa caps them at 4); 2 jobs use partial kernel caching; concat costs no job (producers write into the final buffer).

#### What the vendor's compiled models show (2026-12-16)
Sources: five `.nb` files for this chip (yolov5s in two builds, resnet50, lenet, ShuffleNetV2) and measurements on our A733 board. The vendor's compiler and its libraries are not a source.
- **The speed comes from the compiled file**: an `.nb` holds ready-made descriptors, and its patch table changes only address words when it is loaded (yolov5s). Both stacks run the NPU at 1008 MHz.
- **Op placement**: Concat has no job (producers write into the final buffer); Resize 2× is one NN job (2×2 conv + depth-to-space, word 28 bit 29, word 36 `0x4000`); MaxPool 5×5 is three PPU jobs; MaxPool 3×3 stride 2 uses NN pooling; transposes are NN jobs (word 0 `0x80000000`, tile and kernel 0). No sample shows a channel split.
- **Kernels per core**: in all 175 normal convolutions of these files, 32 / ceil(ceil(tile_w × tile_h / stride²) / 64), split evenly. Mesa's old rule gave the same number for 86.
- **Tile limits measured on the A733 (2026-12-16, corrected 2026-12-17)**: the input of a tile, (width + k − 1) × (height + k − 1), is at most 640 pixels (9 lines of 72 less 8; one less per side with native stride 2). 648 was wrong: it came from 1×1 and 3×3 kernels, and 5×5 and 7×7 give wrong output from 644 on, and a core takes at most 16 kernels at a time. Breaking either gives wrong output, no hang. Full-width tiles are the fastest; LUT and copy jobs are the fastest with 64×3.
- **Max pooling on the NN engine (2026-12-17)**: word 0 bits 27-28 = 1, bit 29 = 1 for a 3×3 window and 0 for 2×2, stride 2 only. The output size is the one before the pooling, odd for 3×3. Mesa puts it behind a 3×3 depthwise convolution that passes its input through; a 1×1 depthwise job hangs. The pooling unit takes few kernels per core: with 3×3 and a 64×4 tile 6 work and 8 hang. Mesa uses one per core with 64×6, as fast as four, and the vendor's 40×6 tile for images wider than 64. Only with a multiple of 8 channels (`713b3c6`): a 66×40×3 image with a 3×3 window, where five of the eight cores get no kernel, hangs the NPU (2 random graphs, recovered); with 24 channels it works. Why is not known.
- **Measure pinned to a Cortex-A76** (the bench uses CPU 7): on a Cortex-A55 the CPU steps make the models 2 to 3 times slower.
- **SiLU in the vendor models**: all 57 are fused into their convolution, with per-tensor weights (both A733 YOLOv5 files).
- **Word 27 bits 12–17**: AXI IDs of input, output and kernel (vendor 1, 1, 2; Mesa 1, 1, 1 on non-SP jobs; lenet also uses 1, 1, 1).
- **`0x3930`** differs between the files: `0x0491e040` without a two-input operation, `0x04b1e040` with ADD; lenet has Mesa's `0x0493e040`.

The work that follows from this is in `TODO.md` §2 (Gates 3b follow-ups to 3e).

---

## 10. Utilization review (2026-12-08)

**Is the NPU fully used? No.** On the A733 Teflon runs only CONV / DEPTHWISE_CONV / FULLY_CONNECTED on the NN engine (plus concat/reshape bookkeeping). The vendor runs nearly every quantized op on NN. The PPU is idle in Teflon. Everything below is from source and vendor documents; the bench (§11) has not yet run on silicon, so placements and costs are to be confirmed by measurement. "src" = checked in source (file:line), "inf" = inferred.

Speed reference: vendor A733 MobileNetV1 uint8 **1.8 ms** (Radxa model zoo page); ours 4.92 ms (measured, debug log §16): **2.7× behind** on the one model that is fully on the NPU. YOLOv8n: vendor 12.6 ms; ours not measured yet (needs MUL/SiLU first, see G9). (State of 2026-12-08; current times are in §9.1.)

### 10.1 Gaps (vendor has it, we do not)

| # | Gap | Evidence | Impact | Fix (layer) | Effort |
| :--- | :--- | :--- | :--- | :--- | :--- |
| G1 | Per-channel quantization | **DONE 2026-12-13** (`tcmichals/mesa-cubie` Gate 1): native `HW_V83` `per_channel_post_mul=1`, per-superblock zero points, v4 coeff cache | **Done**: `conv2d_3x3_int8_perchannel` (`cos 1.0`), `dwconv_3x3_int8_perchannel` (`cos 0.99913`), unlocks full `yolov8n_int8` on NPU | Fixed in Mesa | **DONE** |
| G2 | A733 op placement on NN | src: §4.1/§4.2; vendor list §3 | **Speed**: graph splits and CPU work in MobileNetV2, ResNet, YOLO | ADD/SUB (`etna_ml_lower_add_v8`), pool, concat/slice/pad, transpose (`NN_TRANSPOSE`), activations (Mesa) | L total |
| G3 | TP-class ops with TP = 0 | src: `etnaviv_ml.c:945-962` + `0002`/`0004`: flush, wait, CPU NEON per op | Speed: one submit/wait round trip per op, at least two layout changes per invoke | NN transpose instead of CPU (Mesa) | M |
| G4 | Per-invoke CPU overhead | src: `tfl_device.c:619,665` create/destroy a pipe context every invoke; `etnaviv_ml.c:903-915` per-byte sign loop for int8 | Speed: fixed cost per frame | cache the context per delegate; fold the sign flip into the zero point (Teflon/Mesa) | S–M |
| G5 | Compiled-graph cache | src: `tfl_device.c:526,556` compiles at every interpreter creation; vendor NBG loads in ~4 ms | start-up and model-switch time | cache keyed by model hash (Mesa/Teflon) | M |
| G6 | VIP SRAM planning / coefficient preload | image/kernel caches **DONE 2026-12-16** (Gate 3b); tensors in SRAM open (vendor: 32 of 69 jobs); inf: vendor `vpmdPRELOAD_COEFF 2` and 4.36 MB/frame DRAM read | speed/bandwidth | measure DRAM bandwidth first (MC counters) | L |
| G7 | PPU kernels for resize/upsample/float | vendor list §3; PPU proven by `npu-ppu-test` | speed for YOLO necks | Mesa PPU shader path | L |
| G8 | Zero-copy input into Teflon | src: TFLite tensors are CPU memory; kernel PRIME works | camera → NPU copy | Teflon custom option for a dma-buf input | M |
| G9 | SiLU = LOGISTIC + MUL (57× per Ultralytics YOLO) | **DONE 2026-12-15** (`tcmichals/mesa-cubie` Gate 3a): Pass 1 `LOGISTIC+MUL` -> `LUT`, Pass 2 `CONV+LUT` -> native `HW_V83` `NN+SP` (`256-entry FP21` LUT), plus PPU `ETNA_JOB_TYPE_SH` for standalone `LUT`/`COPY` | **Done**: **reopened 2026-12-16, fused form wrong (§9.2)**; standalone `silu`/`logistic` `0.12 ms` (`cos 1.0`) | Fixed in Mesa | **DONE** |
| R1 | Hang check 500 ms | src: `etnaviv_sched.c:34-70,150`; vendor 20 s | robustness: a long NN job may be judged hung (inf) | count NN busy as progress or a longer NPU timeout (kernel) | S–M |
| R2 | No priority / cancel | src: none in the etnaviv submit path; hwdb `NN_JOB_CANCELATION` | flight work cannot preempt background NPU work | drm_sched priorities (kernel) | M |
| R3 | `rmmod`/`insmod` re-probe | known: `GC0, revision: 0` | robustness | vendor clock/reset order (kernel) | M |
| R4 | Process-wide statics in Mesa ML | src: `etnaviv_ml.c:893,918` | multi-context / re-init after reset (inf) | move into the context (Mesa) | S |
| R5 | Runtime PM 200 ms autosuspend | src: `etnaviv_gpu.c:1999`; resume = full HW init | latency spike after idle (inf) | `power/autosuspend_delay_ms` now, NPU default later | S |

At parity or better: all NN cores are used (`etnaviv_ml_nn_v8.c:44-66`), async FE wait/link, kernel hang recovery (vendor has it off), thermal cooling device, PRIME import.

### 10.2 Plan (each step is done only when the bench shows it, with no baseline regression)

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

### 10.3 Mesa dev-tree changes and their bench results

**Shipped 2026-12-08 as A7A patches `0005`–`0010`** (`git format-patch shipped-a7a-20261208..npu`; checked to apply in Buildroot order and give the same tree): all bench-checked on the A733 except the opt-in requant. They take effect with the next A7A image build; the A5E still has only `0001`.

Dev tree `~/projects/cubie/mesa-npu`, branch `npu`, on top of tag `shipped-a7a-20261208` (= the Mesa in the shipped A7A image). Build with `tools/mesa_npu_build.sh a7a`, measure with `testing/npu_sweep.py --teflon-lib … --baseline testing/baselines/a733.json` (§11.1). Nothing here is in a board image until the bench passes.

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

Why the bench missed the overlap race: model accuracy was taken after the warm-up, when the stale data had converged; only the switch stage caught it. Fixed 2026-12-10 (§11): every invoke, warm-up included, is compared with the CPU; outputs that change between invokes or between `--repeat` processes fail; SSD is compared on the tensors feeding `TFLite_Detection_PostProcess` (`compare_inputs_of`), since the sorted detection outputs reorder on tied scores. Open: win the overlap back safely (see §10.5).

G1 options: **A** native per-channel through the A733's `NN_PER_CHANNEL_QUANT` (coefficient layout unknown: capture it from a vendor per-channel `.nb` running under VIPLite on the Radxa 5.15 image); **B** split the convolution into groups of channels with similar scales plus a concat (the upstream idea, Tomeu Vizoso, XDC 2025, with fewer jobs than one per channel); **C** requantize to one scale (done, opt-in, accuracy to be measured). C is the stopgap; A is the target.

### 10.4 Measured model results (A733, Cubie A7Z, 2026-12-08, pinned to a Cortex-A76)

Timing must be pinned (`--pin-cpu 7`): the same library gives MobileNetV1 8.9 ms on a Cortex-A55 and 5.07 ms on a Cortex-A76, so roughly 40 % of each "NPU" inference is CPU work (input copy and sign conversion, the NHWC↔NCHW transposes the A733 stages on the CPU, the pooling/softmax tail). Unpinned numbers, including the older 4.92 ms (A7A), are not comparable. Logs: `logs/npu-sweep-a733-20261208-172503` (shipped) and `-172558` (0001–0010).

| Model | Shipped Mesa (0001–0004) | 0001–0010 | Vendor (Radxa zoo page, not same conditions) |
| :--- | :--- | :--- | :--- |
| MobileNetV1 uint8 | 5.15 ms, cosine 0.99996 | 5.12 ms, cosine 0.99996; CPU: AVGPOOL, SOFTMAX | 1.8 ms |
| MobileNetV2 uint8 | 5.61 ms, **cosine 0.978 (wrong)**; CPU: ADD×10, AVGPOOL | **5.94 ms, cosine 0.99986**; CPU: AVGPOOL | 2.0 ms (per-channel build) |
| SSD MobileNetV1 uint8 | 12.5 ms, **cosine 0.24 (wrong)** | same (not caused by 0005–0010) | — |

2026-12-10 (dev tree with the fixes above, kernel idle-wait, pinned A76): MobileNetV1 6.52 ms cosine 0.99996; MobileNetV2 6.82 ms, max diff 4, same every run; SSD 14.06 ms, pre-NMS cosine 0.999997. The 5.1/5.9 ms numbers above came from overlapped NN jobs and were only correct when the timing happened to work out.

### 10.5 Getting the NN-job overlap back safely

**Done 2026-12-10 (mesa-npu `b1bb4bc`, A7A patch `0015`).** The vendor's dependency mechanism is descriptor word 31 (`further6`) bit 12 (0x1000): set on exactly the jobs that read the previous NN job's output (1003 vendor jobs decoded, no conv counterexample). On the A733 our descriptors must also keep bit 2 (0x4): every value without it hangs the core (measured, 1.5 s per inference with hang recovery). Board results with overlap (desc+1) forced on every job: further6 0x4 or 0x6004 non-deterministic and wrong; 0x1004 and 0x7004 deterministic and correct. Implemented rule: consecutive NN jobs overlap; a job that depends on the previous one (RAW/WAR/WAW, BO + byte ranges) gets 0x1004; a job that depends on an older job that may still be running ends the chain before it (bit 11 = 0x0800 "wait for all" is untested, behind `ETNA_MESA_DEBUG=npu_wait_older`); the last NN job before a TP/CPU op or the end keeps desc+0 + 0x10a4 = 0. `ETNA_MESA_DEBUG=npu_serial` forces the serialized form. Bench (`logs/npu-sweep-a733-20261210-064608`, --repeat 3, pinned A76, kernel with the threaded idle wait): MobileNetV1 6.27 ms (serialized 6.31), MobileNetV2 6.43 ms (6.51), SSD 13.82 ms (14.06); all identical on every invoke and every run, SSD pre-NMS cosine 0.999997. Kernel idle wait in the IRQ thread: max 175 us, average 3.4 us (hard-IRQ version: max 1385 us).

Earlier analysis (kept for the record):

The vendor writes desc+1 (overlap allowed) and still gets correct results, so its descriptors carry a dependency mechanism we do not decode yet. Options, best first:

1. **Decode the vendor's mechanism**: run the same model through VIPLite on the Radxa 5.15 image, capture the command stream and NN descriptors, and diff against ours (candidate undecoded bits: word 0 bit 30, word 18 bit 28, `further2`/`further6`). If a per-job "wait for producer" bit exists, set it only where a job reads the previous job's output.
2. **Overlap only independent jobs** (Mesa, compile time): desc+1 when the next job does not read the previous job's output (parallel branches: SSD heads, Inception, YOLO necks); desc+0 otherwise. Safe without new hardware knowledge; no gain on linear models such as MobileNet.
3. **Fewer jobs**: the cost is per job (~7 µs), so fusing ops (conv + ADD, conv + activation, merged small 7×7 layers) and moving the CPU-staged transposes onto the NN engine (G3) save more than the overlap ever did.

Next: find the SSD error (6 CONV declined, LOGISTIC, CONCAT on the CPU), then cut the CPU share (G3 transposes on NN, G4 per-invoke work) — that is where the gap to the vendor's 1.8 ms is.


---

## 11. NPU Test Bench (A733 + T527)

The bench runs on the host PC and drives the board over SSH, using only the Python standard library on both sides.

| File | Role |
| :--- | :--- |
| [`testing/npu_sweep.py`](../../testing/npu_sweep.py) | the bench (stages below) |
| [`testing/npu_matrix.json`](../../testing/npu_matrix.json) | board profiles, op probe expectations, models, switch pairs |
| [`testing/npu_op_probes.py`](../../testing/npu_op_probes.py) | writes one single-op `.tflite` per probe (pure Python FlatBuffers writer, no TensorFlow needed) |
| [`testing/test_npu_sweep.py`](../../testing/test_npu_sweep.py) | offline tests: parsers, verdicts, baseline comparison, a full run against a simulated board, and every probe loaded in the real aarch64 TFLite 2.11 under `qemu-aarch64` (from `bld.a7a/target`, read only) |
| [`tools/npu_perf_compare.py`](../../tools/npu_perf_compare.py) | on-target runner (Teflon vs. CPU reference: cosine and max diff of **every** invoke, determinism, NPU IRQs, latency) |
| [`tools/tflite_outputs.py`](../../tools/tflite_outputs.py) | re-points a model's outputs (`--inputs-of <op>`); the bench uses it for `compare_inputs_of` |

**Every invoke is checked** (since 2026-12-10). Accuracy taken after the warm-up hid the v8 NN-job overlap race (§10): the stale data had converged by then. `npu_perf_compare.py` now copies the outputs after every invoke, warm-up included (outside the timed region), and compares each one with the CPU reference (the CPU's first invoke). Per Teflon run it records `per_invoke` (cosine and max diff of each invoke), `accuracy_first` (the first invoke after load), `accuracy` (the **worst** invoke: lowest cosine, highest max diff), `deterministic` (all invokes byte-identical), `distinct_outputs`, `first_divergent_invoke` and `output_digest` (sha256 of the first invoke's outputs). With `--dump-outputs DIR` a non-deterministic run also writes every different output (`<workload>.teflon.v<k>.<i>.bin`). In the bench a probe or model whose first invoke is wrong, or whose outputs differ between invokes, is **WRONG / FAIL**, never KNOWN-GAP; a result without the per-invoke data or without a CPU reference fails too.

`--repeat N` runs every probe and model in N separate processes (`raw/<name>_r<k>.*`). All runs must agree on the placement and give the same output bytes (`output_digest`); one that differs fails the probe or model, so a flaky result cannot pass on a lucky run.

Stages (`--stages`, default all except `reload`):
1. **preflight**: `/lib/modules/$(uname -r)` exists, `etnaviv` probed with the NPU revision of the board profile (`9202` / `9003`), `renderD128` bound to `etnaviv`, `CONFIG_DRM_ETNAVIV`, `libteflon.so` + `libtensorflow-lite.so`, NPU IRQ line, NPU temperature, existing etnaviv errors in `dmesg`. A required check that fails stops the run (`--force` to continue).
2. **ops**: every probe in its own process with `TEFLON_DEBUG=verbose`. From Teflon's support table, the NPU IRQ delta and the CPU reference (cosine ≥ 0.999, max diff ≤ 2) the bench records **NPU / CLAIMED / PARTIAL / CPU / WRONG / ERROR** (PARTIAL: a multi-op probe with some nodes on the CPU; WRONG also when the outputs differ between invokes or `--repeat` runs) and compares it with the matrix: PASS, FAIL, KNOWN-GAP (expected CPU fallback), NEW (better than the matrix: update §4.1 and the JSON) or MEASURED (no expectation yet). The report lists the ops still on the CPU, grouped by the layer that declines them.
3. **models**: each real model in its own process: `min_cosine` on the first and the worst invoke, identical outputs on every invoke, NPU IRQs (no silent CPU fallback), per-board latency limit, and which ops Teflon left on the CPU (from the same verbose table). A model with `"compare_inputs_of": "<op>"` in the matrix is compared on the tensors that feed that op: the bench makes the derived model on the host (`tflite_outputs.inputs_of()`, saved as `raw/derived/<model>.inputs_of.tflite`), pushes it and runs it as `<model>.inputs_of`; the real model still runs for latency, offload and determinism, and its own cosine is ignored. SSD MobileNetV1 uses this with `TFLite_Detection_PostProcess`: the sorted NMS output reorders on tied scores, so its element-wise cosine was 0.075 while the box/class tensors matched at 0.999997.
4. **switch**: model pairs from the matrix loaded A→B→A… in **one** process. Every load must pass and give the same output bytes each time (`output_digest`), and every invoke of a load must be identical.
5. **reload** (`--reload N`): `rmmod`/`modprobe etnaviv`, re-check the revision (catches `GC0, revision: 0`) and run the conv probe. Skipped when etnaviv is built in.
6. **leak**: live etnaviv GEM objects before and after, from debugfs (mounted by the bench if needed). More after than before fails the run; an unreadable count makes it INCOMPLETE. Until 2026-12-16 a board without debugfs mounted was reported as "before 0, after 0", so those reports did not check for leaks.

After every probe, model and stage the new kernel log lines are checked for etnaviv/NPU errors (MMU fault, hang, recover, timeout, oops). Any such line fails the run.

```sh
python3 -m unittest testing/test_npu_sweep.py -v                  # offline, no board
testing/npu_sweep.py --host 192.168.1.12                           # A7A: preflight, ops, models, switch, leak
testing/npu_sweep.py --host <a5e-ip> --stages preflight,ops         # A5E op map
testing/npu_sweep.py --host 192.168.1.12 --save-baseline testing/baselines/a733.json
testing/npu_sweep.py --host 192.168.1.12 --baseline testing/baselines/a733.json   # regression gate
testing/npu_sweep.py --host 192.168.1.12 --stages preflight,models --repeat 5     # flaky-result check: 5 processes per model
testing/npu_sweep.py --host 192.168.1.12 --teflon-lib ../mesa-npu-build-a7a/src/gallium/targets/teflon/libteflon.so \
    --baseline testing/baselines/a733.json                         # A/B: dev Mesa vs. baseline
testing/npu_sweep.py --host 192.168.1.12 --env TEFLON_PER_CHANNEL=requant --stages ops --only perchannel
testing/npu_sweep.py --serial /dev/ttyUSB0 --stages preflight,ops  # no network: logged-in root shell on the console
testing/npu_sweep.py --host 192.168.1.12 --dry-run                 # print ssh commands only
testing/npu_op_probes.py --list                                    # probe names
```
`--serial` runs the same bench over the serial console (pyserial on the host, root logged in on the board): commands are wrapped in markers, files are sent base64 in chunks with an md5 check (about 0.8 KB/s at 115200 baud, so keep it to the probes; models and a dev `libteflon.so` need SSH), and console printk is muted for the run and restored. Models are read from `../downloads/tflite-models` (`--model-dir`). Results go to `logs/npu-sweep-<board>-<timestamp>/report.md` and `report.json`, with raw logs, Teflon tables and the probe files in `raw/`. The report tables show the worst-invoke cosine, the first-invoke cosine and "Same each invoke" per probe and model. The run ends **PASS** (exit 0), **FAIL** (exit 1: a failed check, wrong output on any invoke, outputs that change between invokes or runs, kernel error or baseline regression) or **INCOMPLETE** (exit 2: nothing failed, but something required did not run: a missing model, a probe without the Teflon support table, fewer timed iterations than requested, a skipped switch/reload). The report lists every reason. With `--baseline`, a probe or model in the baseline that the run should have covered (same stages, not filtered by `--only`) but did not is a regression. With `--baseline` the run fails if an op moves back toward the CPU (NPU → CLAIMED → CPU), a passing model fails, a cosine drops, a latency rises by more than `--latency-slack` (15 %), or a model has more ops on the CPU than before.

To add an op: add a builder to `PROBES` in `npu_op_probes.py`, add the entry (expectations per board and `declined_by`) to `npu_matrix.json`, and add the row to §4.1. `test_matrix_and_probes_agree` fails if the two files differ. To add a model: put the `.tflite` into the model directory, add it to `models` in the matrix, then refresh the baseline.

Probes include multi-op patterns from real models: `residual_conv_add` (conv output + graph input, the MobileNetV2/ResNet residual with mixed NCHW/NHWC inputs), `silu` (LOGISTIC → MUL, 57 per Ultralytics YOLO) and `add_alias` (`x + x`), plus per-channel int8 conv/depthwise (gap G1).

### 11.1 Developer workflow: change Mesa, prove it, ship it

1. **Edit** in the Mesa dev tree `~/projects/cubie/mesa-npu` (git, branch `npu`; tag `shipped-a7a-0010` is the Mesa from the A7A patches `0001`–`0010`; `0011`–`0014` are `7d0abd9`, `2002785`, `7feb0ac`, `7668515` of `npu`, i.e. `npu` at `7668515` without the debug commit `ae2c3d2`). One commit per change, with the reason in the message; keep debug-only code (e.g. `ETNA_NPU_REREAD`) in its own commit so it can stay out of the export. Never edit `bld.*/build/mesa3d-*`.
2. **Build** `libteflon.so` for the board: `tools/mesa_npu_build.sh a7a` (cross build out of tree with Buildroot's toolchain and the same meson options; about 1 minute after the first build).
3. **Prove** it on the board without installing it: `testing/npu_sweep.py --host <board> --teflon-lib <built libteflon.so> --baseline testing/baselines/a733.json`. The library is copied to `/tmp/npu-sweep/`; `/usr/lib/libteflon.so` is untouched. The target op must move (e.g. `add` CPU → NPU, verdict NEW), nothing may regress, and the report records the library md5 and the `mesa-npu` commit.
4. **Ship**: `git format-patch -N --start-number 15 7668515..npu` into `project-cubie-a5e/board/radxa/<board>/patches/packages/mesa3d/`, leaving out debug commits. If a fix depends on a debug commit textually, cherry-pick the fixes onto the last shipped state in a detached worktree (`git worktree add --detach`, removed afterwards) and export from there. Check that the patches apply with `patch -p1 -F0` in Buildroot order (Buildroot's `package/mesa3d/*.patch`, then the board's) on the release tarball and that the result equals the dev tree minus the debug commits; then update the matrix expectations and §4.1/§10, save the new baseline, commit.

### 11.2 Debugging an NPU problem

| Layer | Switch / file | What it shows |
| :--- | :--- | :--- |
| Teflon | `TEFLON_DEBUG=verbose` | per node: op, version, **supported/unsupported**, tensor types; graph compile and per-invoke time |
| Mesa etnaviv | `ETNA_MESA_DEBUG=ml_msgs` | lowering decisions: transposes/detransposes inserted, tensor layouts, job list |
| Mesa etnaviv | `ETNA_MESA_DEBUG=npu_no_batching` | one submit per NN/TP job: isolates which job faults or hangs |
| TFLite | `tools/npu_perf_compare.py --backends teflon,cpu --model m.tflite` | cosine / max diff vs. the CPU, NPU IRQ delta (a delta of 0 means a silent CPU fallback) |
| Kernel | `dmesg \| grep etnaviv`; `/sys/kernel/debug/dri/*/gpu`, `gem`, `mm`, `ring` | probe/revision, MMU faults, hangs and recoveries, GEM objects, MMU map, command ring |
| Kernel | `/proc/interrupts` (`3600000.npu` / `7122000.npu`) | IRQ count per job |
| Power | `/sys/bus/platform/devices/3600000.npu/power/runtime_status` (T527: `7122000.npu`) | only read NPU registers (`devmem`) when this says `active` (board-hang rule) |
| Vendor reference | 5.15 image: `vpm_run --layer_profile_dump 1` on ready-made `.nb` files (host ACUITY is not used: licence, see DESIGN_DECISIONS.md) | the vendor's per-layer NN/TP/PPU placement and timing for the same model |

A typical session: run the probe for the op in question with `--stages ops --only <probe>`; read `raw/op_<probe>.log` (Teflon table and ML messages); if the output is WRONG, rerun with `ETNA_MESA_DEBUG=ml_msgs,npu_no_batching` on the board using `npu_perf_compare.py` directly; any kernel error appears in the report's "Kernel errors" section with the stage that caused it.


---

## 12. Audit register

One row per audit. Findings that need work go into TODO.md.

| Date | Audit | Source | Finding | Tracked in |
| :--- | :--- | :--- | :--- | :--- |
| 2026-11-25 | Radxa 5.15 vendor oracle (`vipcore` 2.0.3.0) | live register/MMU dump on A7A | VIP SRAM window collides with low GPU VAs; vendor `initcmd`, PDMODE, PM register values | [ORACLE_DIFF.md](../../logs/a7a-npu-oracle-20261125/ORACLE_DIFF.md), debug log §14–§15 |
| 2026-11-26 | `vipcore` disassembly, kernel `#27` | live A7A + disassembly | FE start, STLB fill, 3D pipe commands, stall value differ from etnaviv; all four now in `linux-cubie` (§5.4) | debug log §15 |
| 2026-11-30 | NN DRAM-read root cause | live A/B on 5.15 and 7.1 | `SYSCTRL+0x08` bit 1 gives the VIP SRAM to the CPU; clearing it fixes NN | debug log §16, §5.3 |
| 2026-12-07 | Banana Pi BPI-M8 (A733) AI demo ([linuxgizmos](https://linuxgizmos.com/banana-pi-bpi-m8-demonstrates-ai-acceleration-under-armbian/)) | article | YOLOv5 via the vendor AWNPU Model Zoo under Armbian, i.e. the offline-compiled `.nb` stack. No performance numbers published | §9 |
| 2026-12-08 | Upstream readiness (Mesa + kernel) | source reading | HW ADD/SUB available in Mesa (`etna_ml_lower_add_v8`); PDMODE gating should use a feature bit; `sunxi_sram` claim; `-Dteflon` | TODO Part III §3, debug log §18 |
| 2026-12-08 | Op coverage | `tfl_device.c`, `etnaviv_ml.c` | pooling, strided slice, resize declined on both SoCs; MUL/TANH/LEAKY_RELU/HARD_SWISH/MEAN have no frontend case; A733 loses every TP op; PPU unused | §4.1, §4.2, `npu_matrix.json` |
| 2026-12-08 | Build audit | `bld.a5e`, `bld.a7a`, defconfigs, Buildroot | A5E applies no Mesa patch and has no `libteflon.so`; `BR2_PACKAGE_MESA3D_TEFLON` does not exist; Teflon comes from `0001` | §2.1, TODO |
| 2026-12-08 | Model switching (source) | `etnaviv_gpu.c` | a submit with another MMU context resets the NPU on the A733 | §3, bench switch stage |
| 2026-12-08 | AWNPU Model Zoo / BPI-M8 / Radxa NPU docs | zoo v0.9.0 (Radxa mirror, kept in `~/projects/cubie/vendor-ref-npu/`), docs.radxa.com, docs.banana-pi.org, ZIFENG278/ai-sdk, community repos | vendor A733 times (MobileNetV1 1.8 ms, YOLOv8n 12.6 ms); offline ACUITY flow; YOLO head cut to the CPU; SiLU = LOGISTIC+MUL is the main YOLO gap for Teflon | §9, §10 (G9) |
| 2026-12-08 | Vendor driver vs. etnaviv/Teflon | `old-kernels/linux-a733/bsp/drivers/npu/aw_nna_vip/vip2` (VIPLite 2.0.3), Allwinner op list v1.5 and T527 performance report | per-channel quantization declined by Mesa although the hardware has it; A733 vendor runs nearly all quantized ops on NN; per-invoke context churn and no compiled-graph cache in Teflon; 500 ms hang check, no priority/cancel | §10, TODO |

---

## 13. Vision-Based Flight Applications

1. **Precision Landing Target Detection**:
   - Quantized INT8/UINT8 MobileNet-YOLO running via Teflon NPU delegate alongside zero-copy CSI → ISP 602 → Cedrus H.264/H.265.
2. **Custom Vision / DSP Kernels**:
   - Low-latency Vivante PPU compute shaders via `etnaviv` (`0.052–0.950 ms`) with zero-copy V4L2/CMA `dma-buf` PRIME import (`0.206 ms`), feeding 14.5 µs MSGBOX setpoints to the on-die E902 RISC-V flight loop.
