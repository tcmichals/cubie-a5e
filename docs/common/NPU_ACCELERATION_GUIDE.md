# Common Subsystem Guide: Mainline NPU & TinyML Acceleration (Allwinner T527 / A5E & A733 / A7A)

This is the **single source of truth (SSOT)** for the VeriSilicon Vivante VIP9000 NPU on the **Radxa Cubie A5E** (Allwinner T527 / A527) and the **Radxa Cubie A7A / A7Z** (Allwinner A733), with mainline Linux 7.1 `etnaviv` DRM and Mesa 26.1.7 Teflon (`/dev/dri/renderD128`).

Where NPU information lives (owner, 2026-12-08). Do not start another NPU document:

| What | Where |
| :--- | :--- |
| Hardware, stack, **op → Teflon → Mesa → kernel map**, audit results, test bench | this guide (§1–§8) |
| What the bench expects per op/model/board (machine-readable) | [`testing/npu_matrix.json`](../../testing/npu_matrix.json), kept in step with §7 |
| Measured results | `logs/npu-sweep-<board>-<date>/report.md`; baselines in `testing/baselines/` |
| Open tasks | [TODO.md](../../TODO.md) Part III §2 (A733 NPU) only |
| Dated bring-up history | [CUBIE_A7A_DEBUG_LOG.md](../platforms/CUBIE_A7A_DEBUG_LOG.md) §14–§18 |
| Articles (published, not kept up to date) | `docs/articles/hackster_a733_vip9000_npu_etnaviv_teflon.md`, `part6`, `part7`, `docs/buildroot/FOSS_NPU_Migration_Article.md` |

> **Top rule (owner, 2026-12-08): the fastest and the best-tested NPU stack.** Every NPU change (kernel, Mesa, Teflon, DT) is measured with the bench in §8 on the A733 and the T527 against the saved baseline before it is committed: no op may move back to the CPU, no cosine may drop, no latency may rise beyond the slack. Each speed-up is recorded with its numbers. The comparison points are the TFLite CPU path and the vendor VIPLite stack. See [DESIGN_DECISIONS.md](../../upstream-remoteproc/DESIGN_DECISIONS.md).

> Visual walkthrough (article): [Freeing the 3.0 TOPS NPU on the Allwinner A733](../articles/hackster_a733_vip9000_npu_etnaviv_teflon.md).

---

## 1. Hardware Architecture & Platform Comparison

| Parameter | Radxa Cubie A7A (Allwinner A733 — Live Silicon Verified) | Radxa Cubie A5E (Allwinner A527 / T527) |
| :--- | :--- | :--- |
| **NPU Silicon IP** | VeriSilicon Vivante **VIP9000Nano-DI (`HW_V83`)** | VeriSilicon Vivante **VIP9000Nano-SI+** |
| **Chip ID / Revision** | Model `0x9000`, Rev **`0x9202`** (date `2023-05-18`) | Model `0x9000`, Rev **`0x9003`** |
| **Product / Customer / ECO ID** | `0x05090009` / **`0x1000003b`** / `0x08000000` | `0x05090009` / **`0x10000016`** / `0x06000000` |
| **Peak Performance** | **3.0 TOPS class (INT8)** (`420–1120 MHz` OPP) | **2.0 TOPS (INT8)** |
| **NN / TP / Shader Cores** | **8 NN cores** (64 MAD/core), **0 TP cores (`TP_ENGINE = 0`)**, **1 PPU shader core** | **6 NN cores** (64 MAD/core), **2 TP cores**, **1 PPU shader core** |
| **On-Chip VIP SRAM** | **512 KB** (`0x80000`, 128-byte physical width) | **512 KB** (`0x80000`, 64-byte physical width) |
| **MMU Architecture** | MMUv2 Secure AHB + **Page Descriptor (`0x003b4`)** | MMUv2 Secure AHB (`0x00388..0x003a8`) |
| **Physical MMIO Base** | **`0x03600000`** (`0x1000` byte window) | **`0x07122000`** (`0x2000` byte window) |
| **GIC Interrupt Vector** | **`GIC_SPI 65`** (`IRQ_TYPE_LEVEL_HIGH`) | **`GIC_SPI 211`** (`IRQ_TYPE_LEVEL_HIGH`) |
| **Clocks (`bus`, `core`, `reg`)** | `CLK_MBUS_NPU`, `CLK_NPU` (`pll-npu`, 420–840 MHz), `CLK_BUS_NPU` (parented to `CLK_AHB_NPU`) | `CLK_BUS_NPU_AXI`, `CLK_NPU`, `CLK_BUS_NPU_AHB` |
| **Resets** | 4 resets in `0x0b04`: `RST_BUS_NPU_CORE`, `RST_BUS_NPU_AXI`, `RST_BUS_NPU_AHB`, `RST_BUS_NPU_SRAM` | 1 reset: `RST_BUS_NPU` |
| **Power Domain & Supply** | `PD_NPU` (PCK-600 domain 4), AXP8191 `dcdc2` (`vdd-gpu-npu`, `800 mV`) | `PD_NPU` (PCK-600 domain 1), `dcdc3` |

---

## 2. Open-Source Software Stack & Buildroot Configuration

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
* `BR2_PACKAGE_MESA3D_TEFLON=y` builds the Teflon TensorFlow Lite external delegate (`/usr/lib/libteflon.so`).
* `BR2_PACKAGE_TENSORFLOW_LITE=y` builds the TensorFlow Lite runtime (`/usr/lib/libtensorflow-lite.so`).
* Mesa patches (`project-cubie-a5e/board/radxa/<board>/patches/packages/mesa3d/`), and which build applies them:

| Patch | What it does | A7A / A7Z image (`cubie_a7a_defconfig`) | A5E (`cubie_a5e_defconfig`) |
| :--- | :--- | :--- | :--- |
| `0001` hwdb | Allwinner `0x9000` feature database (`0x8303`, `0x9003`, `0x9113`, `0x9202`) | applied | **not applied** (copy exists, no `BR2_GLOBAL_PATCH_DIR`) |
| `0002` HW_V83 / no TP | `TP_ENGINE = 0` CPU fallback for transpose/detranspose/reshuffle, slice strides, `FP_INIMAGE_POST_SCALE`, ADD/SUB declined on ext-cmd cores | applied | not applied |
| `0003` HW_V83 ext cmd | 192-byte NN descriptor and NN config for `HW_V83` | applied | not applied |
| `0004` NEON TP | cached NEON 8×8 CPU transpose for the `0002` fallback | applied | not applied |

  **A5E finding (2026-12-08):** `bld.a5e/build/mesa3d-26.1.7` has no `src/etnaviv/hwdb/allwinner/`, so the A5E runs stock Mesa against the `0x9003` NPU. Fix: add `BR2_GLOBAL_PATCH_DIR` for `cubie_a5e` (TODO). The A7Z boots the A7A image (Part 8, one image for all A733 boards); `cubie_a7z_defconfig` applies no Mesa patch either.

---

## 3. Dual Mainline Compute Paths & Live Silicon Status (Cubie A7A)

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
> Current status (2026-12-08): the NN engine works on the A733 after the `SYSCTRL 0x03000008` bit 1 (VIP SRAM to NPU) fix and Mesa patches `0003`/`0004`. MobileNetV1 4.92 ms (cosine 0.999958), MobileNetV2 5.37 ms, InceptionV1 18.66 ms, and 6/6 `npu-smoke-test` bit-exact. See [CUBIE_A7A_DEBUG_LOG.md §16](../platforms/CUBIE_A7A_DEBUG_LOG.md). The rest of this subsection is the history of the bring-up. Section 7 lists what is still missing, and section 8 describes how it is tested.

Bring-up history (VIP SRAM window collision, `initcmd`, `MODE1_K`, PDMODE, the `SYSCTRL+0x08` bit 1 root cause): [CUBIE_A7A_DEBUG_LOG.md](../platforms/CUBIE_A7A_DEBUG_LOG.md) §14–§16 and the 5.15 oracle dump [`logs/a7a-npu-oracle-20261125/ORACLE_DIFF.md`](../../logs/a7a-npu-oracle-20261125/ORACLE_DIFF.md).

---

## 4. How-To Use Examples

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

## 5. Community Questions, Common A733 NPU Issues & Fixes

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

## 6. Vision-Based Flight Applications

1. **Precision Landing Target Detection**:
   - Quantized INT8/UINT8 MobileNet-YOLO running via Teflon NPU delegate alongside zero-copy CSI → ISP 602 → Cedrus H.264/H.265.
2. **Custom Vision / DSP Kernels**:
   - Low-latency Vivante PPU compute shaders via `etnaviv` (`0.052–0.950 ms`) with zero-copy V4L2/CMA `dma-buf` PRIME import (`0.206 ms`), feeding 14.5 µs MSGBOX setpoints to the on-die E902 RISC-V flight loop.

---

## 7. Op → Teflon → Mesa etnaviv → Kernel Map

This is the work list for using **all** of the NPU. It says, for each TFLite op, which layer accepts or declines it today, where it runs on each SoC, which models need it, and which NPU unit should run it. The expectations are also in [`testing/npu_matrix.json`](../../testing/npu_matrix.json). Each row has one single-op probe model ([`testing/npu_op_probes.py`](../../testing/npu_op_probes.py)) that the bench (§8) runs, so every entry can be measured.

### 7.1 The layers

| Layer | Code | What it decides |
| :--- | :--- | :--- |
| (1) Teflon frontend | Mesa `src/gallium/frontends/teflon/tfl_device.c` `fill_operation()` | Turns a TFLite node into a `pipe_ml_operation`. An op with no `case` here is **never** offered to the driver. |
| (2) Mesa etnaviv gate | `src/gallium/drivers/etnaviv/etnaviv_ml.c` `etna_ml_operation_supported()` | Accepts or declines each operation for this core (NN/TP core counts, feature bits, quantization). |
| (3) Mesa etnaviv lowering | `etnaviv_ml_nn.c` (NN engine), `etnaviv_ml_tp.c` (TP engine, or the `0002`/`0004` CPU-staged path when `tp_core_count == 0`) | Builds the NN/TP jobs. |
| (4) Kernel | `drivers/gpu/drm/etnaviv` + `sunxi_sram.c` | Submits the command stream: PDMODE MMU, `initcmd`, VIP SRAM mux, runtime PM. |

Units on the chip: **NN** (A733: 8 cores, T527: 6), **TP** (A733: 0, T527: 2), **PPU** shader core (1 on both, not used by Teflon today).

### 7.2 Map (source reading of Mesa 26.1.7 + our patches, 2026-12-08; "measured" entries come from bench reports)

Placement: **NPU** = Teflon claims it and the NPU raises IRQs; **CLAIMED** = claimed, CPU-staged inside Mesa; **CPU** = declined, TFLite runs it on the Cortex-A; **?** = not measured yet. The T527 column is for stock Mesa until the A5E applies the patches (§2).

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

Driver and platform features:

| Feature | Where | A733 | T527 | Bench stage |
| :--- | :--- | :--- | :--- | :--- |
| MMUv2 PDMODE (`0x003B4`, `MODE1_K`) | kernel `etnaviv_iommu_v2.c` | **PASS** | not used | every op/model |
| VIP SRAM mux (`SYSCTRL+0x08` bit 1) | kernel `sunxi_sram.c` | **PASS** (cleared at boot) | n/a | every op/model |
| NN init command buffer (`0x384c`, `0x3954`, …) | kernel `etnaviv_buffer.c` | **PASS** (gated on model/revision; must move to a feature bit) | n/a | every op/model |
| Runtime PM suspend/resume | kernel `etnaviv_gpu.c` + `PD_NPU` | PASS | ? | ops (many short jobs with idle gaps) |
| `rmmod`/`insmod` re-probe | kernel + PCK-600 | **FAIL** (`GC0, revision: 0`) | ? | `--reload N` |
| Model switching in one process | Mesa Teflon | ? | ? | switch |
| No etnaviv/NPU kernel errors | kernel | checked after every stage | same | all |
| DRM GEM leak | kernel | ? | ? | leak |
| Zero-copy V4L2/CMA `dma-buf` → NPU | kernel PRIME | **PASS** (`npu-v4l2-dmabuf-test`) | ? | on-target tool |
| PPU compute shader | kernel + `npu-ppu-test` | **PASS** | ? | on-target tool |

### 7.3 Why the vendor stack is faster today

The vendor flow (Radxa / Banana Pi / AWNPU Model Zoo: Acuity → `.nb` network binary → VIPLite on the closed `vipcore` driver) maps the whole graph **offline**. Each op is assigned to NN, TP or a **PPU shader kernel** when the `.nb` is built, so a YOLO graph stays on the NPU end to end. Teflon maps at runtime and only uses NN (and TP where it exists). Every op it cannot place goes back to the CPU, which splits the graph and adds a CPU↔NPU round trip each time. On the A733 (no TP) that is most of the non-conv ops in §7.2. The way to be faster than the vendor: (a) NN for everything the NN engine can do (ADD/SUB, pooling, concat), (b) **PPU shaders** for the TP-class ops on the A733 (LUT activations, transpose, resize, slice, pad), (c) keep whole graphs in one command buffer, and (d) zero-copy `dma-buf` input. We know the PPU path works (`npu-ppu-test`, 0.071 ms) but Teflon does not use it yet.

### 7.4 Audit register

One row per audit. Findings that need work go into TODO.md. The dated details stay in the debug log.

| Date | Audit | Source | Finding | Tracked in |
| :--- | :--- | :--- | :--- | :--- |
| 2026-11-25 | Radxa 5.15 vendor oracle (`vipcore` 2.0.3.0) | live register/MMU dump on A7A | VIP SRAM window collides with low GPU VAs; vendor `initcmd`, PDMODE, pulse eater values | [ORACLE_DIFF.md](../../logs/a7a-npu-oracle-20261125/ORACLE_DIFF.md), debug log §14–§15 |
| 2026-11-30 | NN DRAM-read root cause | live A/B on 5.15 and 7.1 | `SYSCTRL+0x08` bit 1 gives the VIP SRAM to the CPU; clearing it fixes NN | debug log §16 |
| 2026-12-07 | Banana Pi BPI-M8 (A733) AI demo ([linuxgizmos](https://linuxgizmos.com/banana-pi-bpi-m8-demonstrates-ai-acceleration-under-armbian/)) | article | YOLOv5 via the vendor AWNPU Model Zoo under Armbian, i.e. the closed offline-compiled stack. No performance numbers published. See §7.3 for the mapping difference | this guide §7.3 |
| 2026-12-08 | Upstream readiness (Mesa + kernel) | source reading | HW ADD/SUB available in Mesa (`etna_ml_lower_add_v8`), PDMODE gating should use a feature bit, `sunxi_sram` claim, Buildroot `-Dteflon` | TODO Part III §2 handoff, debug log §18 |
| 2026-12-08 | Op coverage (this map) | `tfl_device.c`, `etnaviv_ml.c` | pooling, strided slice and resize are declined on **both** SoCs; MUL/TANH/LEAKY_RELU/HARD_SWISH/MEAN have no frontend case; A733 loses every TP op; PPU unused | §7.2, `npu_matrix.json` |
| 2026-12-08 | Build audit | `bld.a5e`, defconfigs | A5E applies no Mesa patch (no `BR2_GLOBAL_PATCH_DIR`) | §2, TODO |

---

## 8. NPU Test Bench (A733 + T527)

The bench runs on the host PC and drives the board over SSH, using only the Python standard library on both sides.

| File | Role |
| :--- | :--- |
| [`testing/npu_sweep.py`](../../testing/npu_sweep.py) | the bench (stages below) |
| [`testing/npu_matrix.json`](../../testing/npu_matrix.json) | board profiles, op probe expectations, models, switch pairs |
| [`testing/npu_op_probes.py`](../../testing/npu_op_probes.py) | writes one single-op `.tflite` per probe (pure Python FlatBuffers writer, no TensorFlow needed) |
| [`testing/test_npu_sweep.py`](../../testing/test_npu_sweep.py) | offline tests: parsers, verdicts, baseline comparison, a full run against a simulated board, and every probe loaded in the real aarch64 TFLite 2.11 under `qemu-aarch64` (from `bld.a7a/target`, read only) |
| [`tools/npu_perf_compare.py`](../../tools/npu_perf_compare.py) | on-target runner (Teflon vs. CPU reference: cosine, max diff, NPU IRQs, latency) |

Stages (`--stages`, default all except `reload`):
1. **preflight**: `/lib/modules/$(uname -r)` exists, `etnaviv` probed with the NPU revision of the board profile (`9202` / `9003`), `renderD128` bound to `etnaviv`, `CONFIG_DRM_ETNAVIV`, `libteflon.so` + `libtensorflow-lite.so`, NPU IRQ line, NPU temperature, existing etnaviv errors in `dmesg`. A required check that fails stops the run (`--force` to continue).
2. **ops**: every probe in its own process with `TEFLON_DEBUG=verbose`. From Teflon's support table, the NPU IRQ delta and the CPU reference (cosine ≥ 0.999, max diff ≤ 2) the bench records **NPU / CLAIMED / CPU / WRONG / ERROR** and compares it with the matrix: PASS, FAIL, KNOWN-GAP (expected CPU fallback), NEW (better than the matrix: update §7.2 and the JSON) or MEASURED (no expectation yet). The report lists the ops still on the CPU, grouped by the layer that declines them.
3. **models**: each real model in its own process: cosine, NPU IRQs (no silent CPU fallback), per-board latency limit, and which ops Teflon left on the CPU (from the same verbose table).
4. **switch**: model pairs from the matrix loaded A→B→A… in **one** process. Every load must pass and give the same result each time.
5. **reload** (`--reload N`): `rmmod`/`modprobe etnaviv`, re-check the revision (catches `GC0, revision: 0`) and run the conv probe. Skipped when etnaviv is built in.
6. **leak**: DRM GEM object count before and after.

After every probe, model and stage the new kernel log lines are checked for etnaviv/NPU errors (MMU fault, hang, recover, timeout, oops). Any such line fails the run.

```sh
python3 -m unittest testing/test_npu_sweep.py -v                  # offline, no board
testing/npu_sweep.py --host 192.168.1.12                           # A7A: preflight, ops, models, switch, leak
testing/npu_sweep.py --host <a5e-ip> --stages preflight,ops         # A5E op map
testing/npu_sweep.py --host 192.168.1.12 --save-baseline testing/baselines/a733.json
testing/npu_sweep.py --host 192.168.1.12 --baseline testing/baselines/a733.json   # regression gate
testing/npu_sweep.py --host 192.168.1.12 --dry-run                 # print ssh/scp commands only
testing/npu_op_probes.py --list                                    # probe names
```
Models are read from `../downloads/tflite-models` (`--model-dir`). Results go to `logs/npu-sweep-<board>-<timestamp>/report.md` and `report.json`, with raw logs, Teflon tables and the probe files in `raw/`. The exit code is 0 only when the whole run passes. With `--baseline` the run fails if an op moves back toward the CPU (NPU → CLAIMED → CPU), a passing model fails, a cosine drops, a latency rises by more than `--latency-slack` (15 %), or a model has more ops on the CPU than before.

To add an op: add a builder to `PROBES` in `npu_op_probes.py`, add the entry (expectations per board and `declined_by`) to `npu_matrix.json`, and add the row to §7.2. `test_matrix_and_probes_agree` fails if the two files differ. To add a model: put the `.tflite` into the model directory, add it to `models` in the matrix, then refresh the baseline.
