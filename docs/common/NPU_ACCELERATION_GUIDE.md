# Common Subsystem Guide: Mainline NPU & TinyML Acceleration (Allwinner T527 / A5E & A733 / A7A)

General guide for the VeriSilicon Vivante VIP9000 NPU on the **Radxa Cubie A5E** (Allwinner T527 / A527) and the **Radxa Cubie A7A / A7Z** (Allwinner A733), with mainline Linux 7.1 `etnaviv` DRM and Mesa 26.1.7 Teflon (`/dev/dri/renderD128`): hardware overview, build, how-to examples, known issues and the test bench.

> **How the stack works and where each op runs** (op → Teflon → Mesa → kernel map, kernel/register maps, Mesa patch effects, vendor comparison, audit register) is in the mapping SSOT: **[NPU_A733_T527_MAPPING.md](NPU_A733_T527_MAPPING.md)**.

NPU reference documentation is these **two files only** (owner, 2026-12-08). Do not start another NPU document:

| What | Where |
| :--- | :--- |
| Hardware overview, build, examples, issues, test bench usage, top rule | this guide |
| Layer model, **op → Teflon → Mesa → kernel map**, kernel/register maps, Mesa patch effects, vendor comparison, audit register | [NPU_A733_T527_MAPPING.md](NPU_A733_T527_MAPPING.md) |
| What the bench expects per op/model/board (machine-readable) | [`testing/npu_matrix.json`](../../testing/npu_matrix.json), kept in step with the mapping file §3 |
| Measured results | `logs/npu-sweep-<board>-<date>/report.md`; baselines in `testing/baselines/` |
| Open tasks | [TODO.md](../../TODO.md) Part III §2 (A733 NPU) only |
| Dated bring-up history | [CUBIE_A7A_DEBUG_LOG.md](../platforms/CUBIE_A7A_DEBUG_LOG.md) §14–§18 |
| Articles (published, not kept up to date) | `docs/articles/hackster_a733_vip9000_npu_etnaviv_teflon.md`, `part6`, `part7` |

> **Top rule (owner, 2026-12-08): the fastest and the best-tested NPU stack.** Every NPU change (kernel, Mesa, Teflon, DT) is measured with the bench in §7 on the A733 and the T527 against the saved baseline before it is committed: no op may move back to the CPU, no cosine may drop, no latency may rise beyond the slack. Each speed-up is recorded with its numbers. The comparison points are the TFLite CPU path and the vendor VIPLite stack. See [DESIGN_DECISIONS.md](../../upstream-remoteproc/DESIGN_DECISIONS.md) and §7 below.

> Visual walkthrough (article): [Freeing the 3.0 TOPS NPU on the Allwinner A733](../articles/hackster_a733_vip9000_npu_etnaviv_teflon.md).

---

## 1. Hardware Architecture & Platform Comparison

DT values are from the mainline device trees in `linux-cubie` (`sun60i-a733.dtsi`, `sun55i-a523.dtsi`). Register-level detail is in the [mapping file](NPU_A733_T527_MAPPING.md) §1 and §5.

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
* The Teflon TensorFlow Lite delegate (`/usr/lib/libteflon.so`) is built because Mesa patch `0001` sets the meson option `teflon` to `true` by default. `BR2_PACKAGE_MESA3D_TEFLON=y` in the defconfigs has no effect: this Buildroot tree has no such option, so it is dropped from `.config`.
* `BR2_PACKAGE_TENSORFLOW_LITE=y` builds the TensorFlow Lite runtime (`/usr/lib/libtensorflow-lite.so`).
* Mesa patches (`project-cubie-a5e/board/radxa/<board>/patches/packages/mesa3d/`), and which build applies them:

| Patch | What it does | A7A / A7Z image (`cubie_a7a_defconfig`) | A5E (`cubie_a5e_defconfig`) |
| :--- | :--- | :--- | :--- |
| `0001` hwdb | Allwinner `0x9000` feature database (`0x8303`, `0x9003`, `0x9113`, `0x9202`) | applied | applied since 2026-12-08 (`BR2_GLOBAL_PATCH_DIR` added) |
| `0002` HW_V83 / no TP | `TP_ENGINE = 0` CPU fallback for transpose/detranspose/reshuffle, slice strides, `FP_INIMAGE_POST_SCALE`, ADD/SUB declined on ext-cmd cores | applied | not applied |
| `0003` HW_V83 ext cmd | 192-byte NN descriptor and NN config for `HW_V83` | applied | not applied |
| `0004` NEON TP | cached NEON 8×8 CPU transpose for the `0002` fallback | applied | not applied |

  **A5E finding (2026-12-08), fixed 2026-12-08: `cubie_a5e_defconfig` now sets `BR2_GLOBAL_PATCH_DIR`; `bld.a5e` Mesa rebuilt with `0001` (hwdb present, `/usr/lib/libteflon.so` built). Not yet on the board (unreachable); the kernel is unchanged (v4 series untouched). `0002`-`0004` are not applied on the A5E (they target `HW_V83` / no TP).

Quick Buildroot summary:
* `CONFIG_DRM_ETNAVIV=y` (or `=m` for the reload test) in the board `linux.config`.
* `BR2_PACKAGE_MESA3D=y`, `BR2_PACKAGE_MESA3D_GALLIUM_DRIVER_ETNAVIV=y`, `BR2_PACKAGE_TENSORFLOW_LITE=y`.
* `BR2_GLOBAL_PATCH_DIR` pointing at the board `patches/packages` (A7A and, since 2026-12-08, A5E).
* The legacy vendor packages (`BR2_PACKAGE_SUNXI_GALCORE`, `BR2_PACKAGE_TIMVX_DELEGATE`) stay off. The `timvx-delegate` package directory is still in `project-cubie-a5e/package/` but is not selected.

The NPU needs no board-level overlay: the node is in the SoC `.dtsi` (`compatible = "vivante,gc"`, see §1) and `etnaviv` binds to it.

### History: why not the vendor driver

The first T527 bring-up tried the vendor stack: the out-of-tree `sunxi-galcore` kernel module (`/dev/galcore`) and the closed TIM-VX TFLite delegate. On Linux 7.1 it did not build without local patches: the vendor Kbuild passes include paths through `EXTRA_CFLAGS` (ignored by current Kbuild; `ccflags-y` is needed), `in_irq()` and `MAX_ORDER` are gone (`in_hardirq()`, `MAX_PAGE_ORDER`), `platform_driver.remove` returns `void` since 6.11, and `-Werror=missing-prototypes` stops the build. Keeping such a driver alive on every kernel update was judged not maintainable, so the project moved to in-tree `etnaviv` + Mesa Teflon: standard DRM UAPI, `dma-buf` zero-copy, no binary blobs. The A733 vendor stack (`vipcore` / VIPLite) is still used as a reference ("oracle") for register values; see the [mapping file](NPU_A733_T527_MAPPING.md) §5 and §7.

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
> Current status (2026-12-08): the NN engine works on the A733 after the `SYSCTRL 0x03000008` bit 1 (VIP SRAM to NPU) fix and Mesa patches `0003`/`0004`. MobileNetV1 4.92 ms (cosine 0.999958), MobileNetV2 5.37 ms, InceptionV1 18.66 ms, and 6/6 `npu-smoke-test` bit-exact. See [CUBIE_A7A_DEBUG_LOG.md §16](../platforms/CUBIE_A7A_DEBUG_LOG.md). The rest of this subsection is the history of the bring-up. The [mapping file](NPU_A733_T527_MAPPING.md) §3 lists what is still missing, and §7 below describes how it is tested.

How the fixes work (VIP SRAM window, `initcmd`, `MODE1_K` PDMODE, `SYSCTRL+0x08` bit 1): [mapping file](NPU_A733_T527_MAPPING.md) §5. Dated history: [CUBIE_A7A_DEBUG_LOG.md](../platforms/CUBIE_A7A_DEBUG_LOG.md) §14–§16 and the 5.15 oracle dump [`logs/a7a-npu-oracle-20261125/ORACLE_DIFF.md`](../../logs/a7a-npu-oracle-20261125/ORACLE_DIFF.md).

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

## 7. NPU Test Bench (A733 + T527)

The bench runs on the host PC and drives the board over SSH, using only the Python standard library on both sides.

| File | Role |
| :--- | :--- |
| [`testing/npu_sweep.py`](../../testing/npu_sweep.py) | the bench (stages below) |
| [`testing/npu_matrix.json`](../../testing/npu_matrix.json) | board profiles, op probe expectations, models, switch pairs |
| [`testing/npu_op_probes.py`](../../testing/npu_op_probes.py) | writes one single-op `.tflite` per probe (pure Python FlatBuffers writer, no TensorFlow needed) |
| [`testing/test_npu_sweep.py`](../../testing/test_npu_sweep.py) | offline tests: parsers, verdicts, baseline comparison, a full run against a simulated board, and every probe loaded in the real aarch64 TFLite 2.11 under `qemu-aarch64` (from `bld.a7a/target`, read only) |
| [`tools/npu_perf_compare.py`](../../tools/npu_perf_compare.py) | on-target runner (Teflon vs. CPU reference: cosine and max diff of **every** invoke, determinism, NPU IRQs, latency) |
| [`tools/tflite_outputs.py`](../../tools/tflite_outputs.py) | re-points a model's outputs (`--inputs-of <op>`); the bench uses it for `compare_inputs_of` |

**Every invoke is checked** (since 2026-12-10). Accuracy taken after the warm-up hid the v8 NN-job overlap race (mapping file §9): the stale data had converged by then. `npu_perf_compare.py` now copies the outputs after every invoke, warm-up included (outside the timed region), and compares each one with the CPU reference (the CPU's first invoke). Per Teflon run it records `per_invoke` (cosine and max diff of each invoke), `accuracy_first` (the first invoke after load), `accuracy` (the **worst** invoke: lowest cosine, highest max diff), `deterministic` (all invokes byte-identical), `distinct_outputs`, `first_divergent_invoke` and `output_digest` (sha256 of the first invoke's outputs). With `--dump-outputs DIR` a non-deterministic run also writes every different output (`<workload>.teflon.v<k>.<i>.bin`). In the bench a probe or model whose first invoke is wrong, or whose outputs differ between invokes, is **WRONG / FAIL**, never KNOWN-GAP; a result without the per-invoke data or without a CPU reference fails too.

`--repeat N` runs every probe and model in N separate processes (`raw/<name>_r<k>.*`). All runs must agree on the placement and give the same output bytes (`output_digest`); one that differs fails the probe or model, so a flaky result cannot pass on a lucky run.

Stages (`--stages`, default all except `reload`):
1. **preflight**: `/lib/modules/$(uname -r)` exists, `etnaviv` probed with the NPU revision of the board profile (`9202` / `9003`), `renderD128` bound to `etnaviv`, `CONFIG_DRM_ETNAVIV`, `libteflon.so` + `libtensorflow-lite.so`, NPU IRQ line, NPU temperature, existing etnaviv errors in `dmesg`. A required check that fails stops the run (`--force` to continue).
2. **ops**: every probe in its own process with `TEFLON_DEBUG=verbose`. From Teflon's support table, the NPU IRQ delta and the CPU reference (cosine ≥ 0.999, max diff ≤ 2) the bench records **NPU / CLAIMED / PARTIAL / CPU / WRONG / ERROR** (PARTIAL: a multi-op probe with some nodes on the CPU; WRONG also when the outputs differ between invokes or `--repeat` runs) and compares it with the matrix: PASS, FAIL, KNOWN-GAP (expected CPU fallback), NEW (better than the matrix: update the [mapping file](NPU_A733_T527_MAPPING.md) §3 and the JSON) or MEASURED (no expectation yet). The report lists the ops still on the CPU, grouped by the layer that declines them.
3. **models**: each real model in its own process: `min_cosine` on the first and the worst invoke, identical outputs on every invoke, NPU IRQs (no silent CPU fallback), per-board latency limit, and which ops Teflon left on the CPU (from the same verbose table). A model with `"compare_inputs_of": "<op>"` in the matrix is compared on the tensors that feed that op: the bench makes the derived model on the host (`tflite_outputs.inputs_of()`, saved as `raw/derived/<model>.inputs_of.tflite`), pushes it and runs it as `<model>.inputs_of`; the real model still runs for latency, offload and determinism, and its own cosine is ignored. SSD MobileNetV1 uses this with `TFLite_Detection_PostProcess`: the sorted NMS output reorders on tied scores, so its element-wise cosine was 0.075 while the box/class tensors matched at 0.999997.
4. **switch**: model pairs from the matrix loaded A→B→A… in **one** process. Every load must pass and give the same output bytes each time (`output_digest`), and every invoke of a load must be identical.
5. **reload** (`--reload N`): `rmmod`/`modprobe etnaviv`, re-check the revision (catches `GC0, revision: 0`) and run the conv probe. Skipped when etnaviv is built in.
6. **leak**: DRM GEM object count before and after.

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

To add an op: add a builder to `PROBES` in `npu_op_probes.py`, add the entry (expectations per board and `declined_by`) to `npu_matrix.json`, and add the row to the [mapping file](NPU_A733_T527_MAPPING.md) §3. `test_matrix_and_probes_agree` fails if the two files differ. To add a model: put the `.tflite` into the model directory, add it to `models` in the matrix, then refresh the baseline.

Probes include multi-op patterns from real models: `residual_conv_add` (conv output + graph input, the MobileNetV2/ResNet residual with mixed NCHW/NHWC inputs), `silu` (LOGISTIC → MUL, 57 per Ultralytics YOLO) and `add_alias` (`x + x`), plus per-channel int8 conv/depthwise (gap G1).

### 7.1 Developer workflow: change Mesa, prove it, ship it

1. **Edit** in the Mesa dev tree `~/projects/cubie/mesa-npu` (git, branch `npu`; tag `shipped-a7a-0010` is the Mesa from the A7A patches `0001`–`0010`; `0011`–`0014` are `7d0abd9`, `2002785`, `7feb0ac`, `7668515` of `npu`, i.e. `npu` at `7668515` without the debug commit `ae2c3d2`). One commit per change, with the reason in the message; keep debug-only code (e.g. `ETNA_NPU_REREAD`) in its own commit so it can stay out of the export. Never edit `bld.*/build/mesa3d-*`.
2. **Build** `libteflon.so` for the board: `tools/mesa_npu_build.sh a7a` (cross build out of tree with Buildroot's toolchain and the same meson options; about 1 minute after the first build).
3. **Prove** it on the board without installing it: `testing/npu_sweep.py --host <board> --teflon-lib <built libteflon.so> --baseline testing/baselines/a733.json`. The library is copied to `/tmp/npu-sweep/`; `/usr/lib/libteflon.so` is untouched. The target op must move (e.g. `add` CPU → NPU, verdict NEW), nothing may regress, and the report records the library md5 and the `mesa-npu` commit.
4. **Ship**: `git format-patch -N --start-number 15 7668515..npu` into `project-cubie-a5e/board/radxa/<board>/patches/packages/mesa3d/`, leaving out debug commits. If a fix depends on a debug commit textually, cherry-pick the fixes onto the last shipped state in a detached worktree (`git worktree add --detach`, removed afterwards) and export from there. Check that the patches apply with `patch -p1 -F0` in Buildroot order (Buildroot's `package/mesa3d/*.patch`, then the board's) on the release tarball and that the result equals the dev tree minus the debug commits; then update the matrix expectations and the [mapping file](NPU_A733_T527_MAPPING.md) §3/§9, save the new baseline, commit.

### 7.2 Debugging an NPU problem

| Layer | Switch / file | What it shows |
| :--- | :--- | :--- |
| Teflon | `TEFLON_DEBUG=verbose` | per node: op, version, **supported/unsupported**, tensor types; graph compile and per-invoke time |
| Mesa etnaviv | `ETNA_MESA_DEBUG=ml_msgs` | lowering decisions: transposes/detransposes inserted, tensor layouts, job list |
| Mesa etnaviv | `ETNA_MESA_DEBUG=npu_no_batching` | one submit per NN/TP job: isolates which job faults or hangs |
| TFLite | `tools/npu_perf_compare.py --backends teflon,cpu --model m.tflite` | cosine / max diff vs. the CPU, NPU IRQ delta (a delta of 0 means a silent CPU fallback) |
| Kernel | `dmesg \| grep etnaviv`; `/sys/kernel/debug/dri/*/gpu`, `gem`, `mm`, `ring` | probe/revision, MMU faults, hangs and recoveries, GEM objects, MMU map, command ring |
| Kernel | `/proc/interrupts` (`3600000.npu` / `7122000.npu`) | IRQ count per job |
| Power | `/sys/bus/platform/devices/3600000.npu/power/runtime_status` (T527: `7122000.npu`) | only read NPU registers (`devmem`) when this says `active` (board-hang rule) |
| Vendor reference | 5.15 image: `vpm_run --layer_profile_dump 1`; host ACUITY: `VIV_VX_DEBUG_LEVEL=1 VSIMULATOR_DEBUG=4 VIV_VX_ENABLE_GRAPH_TRANSFORM=-Dump` with `pegasus export` | the vendor's per-layer NN/TP/PPU placement and timing for the same model |

A typical session: run the probe for the op in question with `--stages ops --only <probe>`; read `raw/op_<probe>.log` (Teflon table and ML messages); if the output is WRONG, rerun with `ETNA_MESA_DEBUG=ml_msgs,npu_no_batching` on the board using `npu_perf_compare.py` directly; any kernel error appears in the report's "Kernel errors" section with the stage that caused it.

