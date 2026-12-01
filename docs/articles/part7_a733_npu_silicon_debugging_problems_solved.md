# Freeing the Allwinner A733 NPU on Mainline Linux 7.1: The 9 Real-World Problems We Solved on Live Silicon

**By Tim Michals**  
*Embedded Linux, Edge AI & Robotics Engineering Blog*

---

Spend ten minutes browsing the **Radxa Forums**, **Armbian Forums**, or **GitHub** issues for the **Allwinner A733** (Radxa Cubie A7A / A7Z / A7S, Orange Pi 4 Pro), and you will see developers hitting the exact same brick walls over and over:

* *"Why does `vpm_run` crash with `*_t527.nb` models?"*
* *"Why did `vip_init` break after updating my OS image (`2.0.3.4` vs `2.0.3.2`)?"*
* *"Why are my Frigate NVR / YOLOv8 bounding boxes completely scrambled?"*
* *"Why won't `aw_nna_vip` compile on Linux 6.6 / 6.18 / 7.1?"*
* *"Why does Mesa Teflon output all `128` (`0x80`) or ignore input tensor DRAM reads on `0x9202`?"*

When we brought up the A733 NPU from scratch on **mainline Linux `7.1.0 PREEMPT_RT` + Mesa 26.1.8 Teflon** on live Radxa Cubie A7A hardware, we didn't paper over these symptoms—we hunted down every single silicon root cause.

Here are the **9 concrete problems we ran into and solved**, why they happen in hardware, and how our open-source mainline stack fixes them for the entire A733 ecosystem.

---

## Problem 1: Marketing Specs vs. Live Silicon Identity (and Why T527 `.nb` Files Crash A733)

**The Problem:** Many early community notes assumed the A733 used Allwinner's 12-core `0x9113` (`VIP9000UL-DI+`) NPU, and users routinely tried running Allwinner T527 (`*_t527.nb`) pre-compiled models on A733 boards—only to hit immediate `vpm_run` crashes.

**What Live Silicon Proved:** Reading `/sys/kernel/debug/dri/0/gpu` directly from the Radxa Cubie A7A proved the A733 silicon is actually **`model 0x9000`, `revision 0x9202`**, `product_id 0x05090009`, **`customer_id 0x1000003b`** (`VeriSilicon VIP9000Nano-DI`, **`HW_V83`**, chip date `2023-05-18`).

Comparing it to the T527 (`0x9003`, `cid 0x10000016`) explains why `.nb` binaries can never cross between them:
* **T527 (`0x9003`)**: 6 NN cores, **2 TP cores**, `NN_CMD_SUPPORT_SLICE = 0`, `FP_INIMAGE_POST_SCALE = 0`, `MMU_PAGE_DESCRIPTOR = 0`.
* **A733 (`0x9202`)**: 8 NN cores, **0 TP cores (`TP_ENGINE = 0`)**, `HW_V83 = 1`, `NN_CMD_SUPPORT_SLICE = 1`, `FP_INIMAGE_POST_SCALE = 1`, `MMU_PAGE_DESCRIPTOR = 1`.

**How We Solved It:** Added exact `0x9202` HWDB entries to both mainline kernel `etnaviv_hwdb.c` and Mesa 26.1.8 (`0001-etnaviv-hwdb-add-allwinner-npu-feature-database.patch`). Because Mesa Teflon compiles standard **`.tflite` flatbuffers on-device at runtime**, the exact same `.tflite` model works across A733, T527, i.MX8MP, and Amlogic—no x86 Acuity Docker container and no per-SoC `.nb` exports.

---

## Problem 2: Vendor `aw_nna_vip` Build Failures & VIPLite Version Hell (`2.0.3.4` vs `2.0.3.2`)

**The Problem:** On vendor BSP images, users routinely hit `vip_init` failures from kernel/userspace version drift (`2.0.3.4-AW` vs `2.0.3.2`), missing `LD_LIBRARY_PATH` exports, and missing VIPLite packages on Debian R6 / Trixie. Meanwhile, Armbian and mainline developers trying to compile `aw_nna_vip` on Linux 6.6–7.1 hit missing `sunxi-autogen.h` headers and broken kernel APIs.

**How We Solved It:** Dropped the 44,000-line out-of-tree `aw_nna_vip` module entirely and bound `npu@3600000` directly to **in-tree mainline `drivers/gpu/drm/etnaviv`** (`/dev/dri/renderD128`, standard DRM UAPI) paired with Buildroot-compiled **Mesa 26.1.8 `libteflon.so`**. Zero proprietary blobs, zero ABI drift.

---

## Problem 3: `0x03600000` Bus Hangs During Bring-Up (4 Clocks, 3 Resets & Power Domain)

**The Problem:** Accessing the NPU MMIO window (`0x03600000`) on the A733 hangs the SoC if *any* piece of its power/clock/reset hierarchy is missing:
1. PCK-600 power domain **`PD_NPU` (domain 4)** and AXP8191 **`dcdc2` (`800 mV`)** must be active.
2. Register access traverses **two series AHB gates**: `CLK_AHB_NPU` (`0x05c0` bit 6) **and** `CLK_BUS_NPU` (`0x0b04` bit 0).
3. DMA stalls silently if **`CLK_MBUS_NPU`** (`0x05e0` bit 18, `600 MHz`) isn't enabled.
4. Unlike T527's single reset bit, A733 splits resets across **3 separate bits** in `0x0b04` (`CORE` bit 16, `AXI` bit 17, `AHB` bit 18)—and mainline `etnaviv` only fetched one reset line!

**How We Solved It:**
* Parented `bus_npu_clk` (`CLK_BUS_NPU`) directly to `ahb_npu_clk` (`CLK_AHB_NPU`) in `ccu-sun60i-a733.c`, added `CLK_SET_RATE_PARENT` to `npu_clk` (`840 MHz` `pll-npu`), and synced with upstream A733 CCU v7.
* Switched `etnaviv_gpu_platform_probe()` to `devm_reset_control_array_get_optional_exclusive()` and updated `vivante,gc.yaml` to `maxItems: 3`.
* Verified live readbacks: `0x02002b04 = 0x000F0000`, `GIC_SPI 65` (GICv3 hwirq 97) firing cleanly on every job, NPU thermal zone `35.9 °C`.

---

## Problem 4: Cracking MMUv2 `PDMODE` (`0x003B4`, `0x00388 = 0x21`, and the `0x00184` TLB Flush Trap)

**The Problem:** Even after `etnaviv` probed cleanly and executed PPU shaders, controlled silicon experiments revealed a wild hardware quirk: under legacy PTA mode (`0x003B4 = 0x1`, `0x00388 = 0x01`), NN descriptor reads and output writes hit DRAM properly, **yet NN input and compressed-coefficient DMA streams both returned `0xFF`** (even though unmapping them triggered exact MMU 0 page faults!).

Cross-checking Allwinner's vendor `vip_drv_hardware.c` and `vip_drv_mmu.c`—and verifying on live silicon—uncovered **three coupled MMUv2 PDMODE bugs** we had to fix in `linux-cubie`:
1. **`0x003B4` Mode Bit (`MODE4_K` vs `MODE1_K`)**: In PDMODE, `0x003B4 = ((mtlb_dma >> 12) << 4) | mode`. Vendor `vip2` uses 1 KB / 16 MB MTLBs (`mode = 1`), whereas mainline `etnaviv_iommu_v2.c` allocates 4 KB / 4 MB MTLBs (`MTLB_SHIFT = 22`, **`mode = 0 = MODE4_K`**). Setting bit 0 = `1` made every VA $\ge 4\text{ MB}$ (`0x10000000`, `0xfff00000`) fault with `slave not present`!
2. **Don't mix `PTA_CONTROL` with `PDMODE`**: On `0x9000 rev >= 0x9100`, skip writing `PTA_ADDRESS_*` / `PTA_CONTROL = 1`; instead program `0x0055C = 0x00FFFFFF` (`MC_L2_CACHE_CONFIG`), `0x00090 |= BIT(6)` (`bypass_reorder`), `0x003B4 = ((mtlb_dma >> 12) << 4) | MODE4_K`, and `0x00388 = 0x21` (`PDMODE | ENABLE`).
3. **The `VIVS_MMUv2_CONFIGURATION` (`0x00184`) TLB Flush Trap**: Mainline `etnaviv_buffer.c` flushes MMUv2 TLBs by writing `0x00000018` (`MODE_MASK | FLUSH`) to `0x00184`—leaving bit 8 (`ADDRESS_MASK`) as **`0`**, which **zeroed the MTLB base address** on every dynamic BO flush! Changing the PDMODE flush word to **`0xffffff7f`** (exact value from `vip_drv_mmu.c`, setting `ADDRESS_MASK = 1`, `MODE_MASK = 1`, `FLUSH_MASK = 0`, `FLUSH = 1`) preserves the page-table base cleanly.

---

## Problem 5: `TP_ENGINE = 0` — Why Frigate/YOLO Layouts Scramble and Why Mesa Teflon Zeroed Buffers

**The Problem:** Community developers building Frigate NVR and YOLOv8/YOLO11 plugins on A733 repeatedly hit scrambled bounding boxes because the VIP9000 NN engine uses planar **`NCHW`** internally while TFLite / Frigate expect **`NHWC`**. Worse, upstream Mesa `etna_hwdb.c` had:
```c
info->npu.tp_core_count = db->TPEngine_CoreCount ? db->TPEngine_CoreCount : 1;
```
That forced `tp_core_count = 1` on A733 even though `db->TP_ENGINE == 0`—turning Mesa's `TRANSPOSE` and `DETRANSPOSE` jobs into silent hardware no-ops that left output tensors all zeros!

**How We Solved It (`0002-etnaviv-teflon-add-hw-v83-and-no-tp-support.patch`):**
* Report `tp_core_count = 0` whenever `db->TP_ENGINE == 0`.
* Execute internal layout conversions (`ETNA_ML_TP_TRANSPOSE`, `ETNA_ML_TP_DETRANSPOSE`, `ETNA_ML_TP_RESHUFFLE`) cleanly on CPU with proper GPU batch flushing/synchronization, so TFLite callers always get exact `NHWC` tensors.
* Decline standalone TP ops (`PAD`, `RELU`, `ABSOLUTE`, `LOGISTIC`) in `etna_ml_operation_supported()` when `tp_core_count == 0`, letting TFLite's NEON CPU kernels run them natively.

---

## Problem 6: Cracking `HW_V83` NN Descriptors (`FP_INIMAGE_POST_SCALE` & `NN_CMD_SUPPORT_SLICE`)

**The Problem:** Comparing all 21 NPU entries in Mesa's HWDB revealed that **A733 `0x9202` is the very first chip in Mesa** with `FP_INIMAGE_POST_SCALE = 1` (`NN_INT8_SCALE = 0`) and one of only three with `NN_CMD_SUPPORT_SLICE = 1`. Unmodified Mesa 26.1.8 produced `128` (`0x80`, the output zero-point) everywhere and only wrote 1 of 4 output channels!

**What Live Silicon Bit-Sweeps Proved:**
1. **`FP_INIMAGE_POST_SCALE = 1`**: Older V8 chips took `shift = 127 - exp` (e.g. `8`) in `post_shift`. On `0x9202`, `HW_V83` reconstructs a full **IEEE-754 float32** directly from `{sign(w27[28]), biased_exp(w15[30:28], w2[31:27]), mantissa(w22[25:18], w17[31:24], w15[27:22], w2[26])}`! Writing `8` gave $2^{8-127} \approx 0$, zeroing every accumulator to `0 + 128 = 128`. Passing the **raw IEEE-754 biased exponent (`scale_bits >> 23`)** immediately produced real spatially-structured 3×3 `SAME`-padded Conv2D outputs on live silicon (`0.11 ms` per dispatch).
2. **`NN_CMD_SUPPORT_SLICE = 1`**: `w8[31:16]` (`out_image_y_stride`) and `w16[31:16]` (`in_image_y_stride`) are **channel-slice byte strides (`x * y`)**, not row counts (`y`). Setting `out_image_y_stride = 64` (`8 * 8`) immediately wrote all 4 output channels cleanly (`256/256` bytes, `TotalWrites = 0x20`).
3. **`NN_TENSOR_ADD_FIELD_MOVE_TO_EXT_CMD = 1`**: `0x9202` moved NN tensor-add fields into an extended command format, causing Mesa's legacy v8 add lowering to hang the NN core. Declining `ADD`/`SUBTRACT` when `ETNA_FEATURE_NN_TENSOR_ADD_EXT_CMD` is set routes them cleanly to TFLite CPU with zero hangs until ext-cmd lowering is implemented.

---

## Problem 7: Post-Processing Accuracy Loss (`NMS`, `TopK`, `argmax`, `Softmax`)

**The Problem:** Vendor tutorials often struggle with NMS, `TopK`, or `Softmax` losing bounding-box precision when forced through INT8 quantization inside a monolithic `.nb` binary.

**How We Solved It:** Because Mesa Teflon plugs in as a standard **TFLite external delegate**, `etna_ml_operation_supported()` automatically partitions any `.tflite` graph: heavy quantized convolutions run on the 8× NN cores while precision-sensitive float32 post-processing (`NMS`, `TopK`, `Softmax`) stays seamlessly on the Arm Cortex-A76/A55 CPU—zero manual model surgery.

---

## Problem 8: Unlocking General-Purpose Shader Compute (`0.052–0.950 ms` & V4L2 `dma-buf` Verified Live)

**The Problem:** Proprietary VIPLite `.nb` blobs only run static neural graphs and completely hide the NPU's programmable Vivante PPU shader core. Additionally, an earlier 16-DWORD `dp2x8` test shader read an uninitialized `c3_512` uniform and had overlapping X-thread writes, causing cold-boot non-determinism.

**How We Solved It:** Built and verified a standalone, zero-header-dependency mainline `etnaviv` DRM compute tool—[`npu_ppu_compute_test.c`](../../project-cubie-a5e/board/radxa/cubie_a7a/src/npu_ppu_compute_test.c)—using a 28-DWORD shader with an explicitly loaded uniform `u2` (`VIVS_SH_HALTI5_UNIFORMS(8..11)`) and non-overlapping per-row thread writes. On live Cubie A7A silicon, it passes **10/10 consecutive runs** in **`0.052–0.950 ms`** with **5/5 bit-exact IEEE-754 float32 outputs**, and [`npu_v4l2_dmabuf_test.c`](../../project-cubie-a5e/board/radxa/cubie_a7a/src/npu_v4l2_dmabuf_test.c) proves zero-copy V4L2 (`0.206 ms`) and CMA `dma-heap` (`0.220 ms`) `dma-buf` PRIME import into the PPU shader.

---

## Problem 9: The Radxa 5.15 Oracle Dump — Why the `HW_V83` NN Engine Ignored Input Tensor DRAM Reads (and Why We Missed It at First)

**The Problem:** Even after PPU compute shaders passed 10/10 and `HW_V83` Conv2D descriptors dispatched in `0.105 ms` and wrote all 256 output bytes to DRAM, `quantized_conv2d_8x8x3x4` and `lenet_v3.nb` produced a constant per-channel output—the NN engine read the 64-byte config headers and wrote outputs to DRAM, **but ignored input tensor and weight-body DRAM reads**.

To stop guessing, we booted the official Radxa Debian Bullseye 5.15 image (`5.15.147-21-a733`, `vipcore.ko` `VIPLite 2.0.3.0-AW-2024-05-29`) on a spare SD card, triggered `VIPDRV_INTRFACE_INIT` (`ioctl 0x7530`, `version = 0x00020003`) live from Python, dumped the live post-init MMIO registers (`0x03600000`) and physical MMUv2 MTLB/STLB tables from `/dev/mem`, and disassembled `vipdrv_hw_init`, `vipdrv_mmu_page_init`, and `vipdrv_device_prepare_initcmd`.

### What the Live 5.15 Silicon Oracle Revealed

1. **MMUv2 Virtual Address Collision with On-Chip VIP SRAM (`0x00000000..0x0007ffff`)**:
   * Mainline `etnaviv_iommu_v2.c` initializes the GPU virtual address allocator starting at **`SZ_4K` (`0x00001000`)**:
     ```c
     drm_mm_init(&context->mm, SZ_4K, (u64)SZ_1G * 4 - SZ_4K);
     ```
     while leaving `VIVS_GL_SRAM_REMAP_ADDRESS` (`0x03938`) at its reset default **`0x00000000`** (`512 KB` on-chip VIP SRAM window `0x00000000..0x0007ffff`).
   * That placed the kernel `cmdbuf` (`VA 0x00001000`) and every small userspace NN buffer (`nn_config`, `coefficients`, `input`, and `output` at **`VA 0x00041000..0x00045000`**) **directly inside the 512 KB on-chip VIP SRAM virtual address range**!
   * While the Front-End (`FE`) and PPU Shader (`SH`) go straight through MMUv2 to DRAM, the **`HW_V83` NN engine decodes `in_image_address` and `kernel_address` inside `[SRAM_REMAP, SRAM_REMAP + 0x80000)` as on-chip VIP SRAM accesses instead of DRAM accesses**.
   * By contrast, dumping the live 5.15 MMUv2 page tables (`MTLB` at `0x41d00000`) proved that `vipcore.ko`:
     1. Configures **`MTLB[0]` (`VA 0x00000000..0x00ffffff`, 16 MB)** in 1 MB page mode (`0x41d00009`) with **`STLB[0..5] = 0x00000005`** (`Present | Writable` covering `VA 0x00000000..0x005fffff`),
     2. Remaps the 512 KB VIP SRAM to **`VA 0x00400000`** (`LOAD_STATE(0x3938, 0x00400000)`), and
     3. Allocates all DRAM buffers starting in **`MTLB[1]` (`VA 0x01000000+`, `SZ_16M`)** so DRAM virtual addresses never overlap `MTLB[0]`.
2. **Missing 36-Word FE Startup Command (`vipdrv_device_prepare_initcmd`)**:
   * During `VIPDRV_INTRFACE_INIT`, `vipcore.ko` submits a startup command buffer (`VA 0x01002000..0x01002090`) that initializes all 8 NN cores (`0x3954`) and VIP SRAM remap (`0x3938`) before any user job runs:
     * `0x0A28 = 0x00000011`, `0x384C = 0x00000002`, `0x3848 = 0x18010000`
     * **`0x3954 = 0x03010000 .. 0x03010007`** (8× `LOAD_STATE`, one per NN core `0..7`)
     * `0x3884 = 0x00020000`, `0x3808 = 0x00000701` + `SEM/STALL(0x48000000, 0x00000701)`
     * `0x08B0 = 0x0000001f`, **`0x3938 = 0x00400000`** (`VIVS_GL_SRAM_REMAP_ADDRESS`)
     * `0x3808 = 0x30000701` + `SEM/STALL(0x48000000, 0x30000701)`
3. **3D-GPU Defaults Overwriting NPU Power & Pulse-Eater Registers (`0x00100`, `0x00104`, `0x0010C`, `0x00414`)**:

| Offset | Register | Live 5.15 Post-Init (`vipcore.ko`) | Unpatched Linux 7.1 `etnaviv` |
| :--- | :--- | :--- | :--- |
| `+0x0080` | `HI_AXI_CONFIG` | **`0x00000000`** | `AWCACHE(2) \| ARCACHE(2)` |
| `+0x0100` | `PM_POWER_CONTROLS` | **`0x00140021`** (preserves `0x00140020` reset bits) | Overwrites `0x00140020` |
| `+0x0104` | `PM_MODULE_CONTROLS` | **`0x00000000`** | Sets `RA_HZ` / `RA_EZ` clock gating |
| `+0x010c` | `PM_PULSE_EATER` | **`0x015a0880` → `0x015a0802`** (`(0x015b0880 & ~BIT(16)) \| BIT(17)`) | Hardcodes **`0x01590880`** (clearing `BIT(17)` & `BIT(19)`) |
| `+0x0414` | `MC_BUS_CONFIG` | **`0x3c000000`** (`read(0x414) & ~BIT(0)`) | Untouched |

### Engineering Post-Mortem: Why We Missed This in Our Earlier Sweeps

1. **False Positive #1 — `quantized_add_8x8x3` Was Silently Running on the CPU:**
   Our smoke test reported `quantized_add_8x8x3` passing `192/192` exact (`0.002–0.010 ms`), which fooled us into thinking the NN engine could read DRAM for `ADD` and only `Conv2D` had a descriptor bug. In reality, our own `0002` patch returned `supported = false` for `ADD` when `ETNA_FEATURE_NN_TENSOR_ADD_EXT_CMD` is set (`0x9202`), so TFLite quietly ran `quantized_add_8x8x3` on the Cortex-A76 CPU!
2. **False Negative #2 — Testing `0x03938` (`SRAM_REMAP_ADDRESS`) Without `SZ_16M` and `MTLB[0]` `0x5` Entries:**
   We had previously tested writing `0x03938 = 0x00400000` in isolation and ruled it out. Only dumping the live 5.15 MTLB/STLB tables revealed that `0x03938` is half of a two-part setup: if you remap VIP SRAM to `0x00400000` without populating `Present | Writable` (`0x5`) STLB entries in `MTLB[0]`, MMUv2 blocks VIP SRAM accesses with `MMUv2_PTE_EXCEPTION` (`0x2`); and if you leave `0x03938 = 0`, `etnaviv`'s `SZ_4K` IOVA start collides with `[0x00000000, 0x00080000)`.
3. **False Lead #3 — Guessing `0x0010C BIT(18)` Instead of Disassembling `vipdrv_hw_init`:**
   Mainline `etnaviv_gpu_setup_pulse_eater()` only reads `0x0010C` and sets `BIT(18)` when `chipFeatures_PIPE_3D` is set; because `0x9202` is a pure NPU (`PIPE_3D = 0`), `etnaviv` fell through and wrote the hardcoded constant `0x01590880`. Disassembling the actual A733 `vipcore.ko` binary proved `vipdrv_hw_init` does `(read(0x0010C) & ~BIT(16)) | BIT(17)` (`0x015a0880`).

---

## Problem 8 (The Final Boss): `SYSCTRL 0x03000008` Bit 1 & `HW_V83` `0x3930`/`0x3968` — 100% Solved!

Even after matching `vipcore.ko`'s `MODE1_K` page tables, `initcmd`, and power registers, an MMU-OFF (`0x0388 = 0`) bisection on 32-bit physical buffers proved that Vivante MMUv2 was **not** the final blocker: the 8 NN Core streamers still couldn't read DRAM.

Booting Radxa's stock Bullseye 5.15 image (`5.15.147-21-a733`) and running `v3/lenet.nb` natively against `/dev/vipcore` exposed the **single SoC register difference**:

* **`SYSCTRL 0x03000008` bit 1 (`0x00000002`)** switches the A733's **512 KB shared VIP SRAM** between CPU/E902 (`1`, hardware reset default) and the NPU (`0`).
* Vendor `boot0`/5.15 cleared `0x03000008 = 0x0`; mainline U-Boot + Linux 7.1 left it at `0x2`, stealing VIP SRAM away from the NN engine (while PPU shaders still passed because they don't use VIP SRAM).
* **Live bidirectional proof**: writing `0x03000008 = 0x2` on working Bullseye 5.15 immediately hung `lenet.nb`; restoring `0x0` immediately fixed it. Clearing bit 1 in `drivers/soc/sunxi/sunxi_sram.c` (`allwinner,sun60i-a733-system-control`) immediately made **all 6 built-in `/usr/bin/npu-smoke-test` models pass 100% bit-exact (`max_diff = 0`, `Cosine = 1.000000`) on cold boot!**
* Finally, adding `0003-etnaviv-teflon-hw-v83-ext-cmd-and-nn-config.patch` (192-byte extended NN descriptor + `0x3930 = 0x0493e040`, `0x3968 = 0x00451440`, `0x10a0 = va_nn | 1`) eliminated all large-tile `1×1`/stride-2 hangs, and `0004-etnaviv-teflon-fast-cached-neon-tp-cpu.patch` fixed the uncached `ETNA_BO_WC` byte-strided `TP_ENGINE=0` transpose via cached RAM + AArch64 NEON 8×8 `vtrn`:
  * **Full MobileNetV1 (`224×224`, 4.1 MB)**: **`4.92 ms` (`203 FPS`)** @ 840 MHz (`5.69 ms` @ 420 MHz, vs `19–42 ms` CPU), **`Cosine = 0.999958`**, 994/1001 exact, zero hangs.
  * **Full MobileNetV2 (`224×224`, 3.5 MB)**: **`5.37 ms` (`186 FPS`)** @ 840 MHz (`5.98 ms` @ 420 MHz, **3.3× faster than Cortex-A76 CPU**), 73 NPU IRQs, zero hangs.
  * **Full InceptionV1 (`224×224`, 6.5 MB)**: **`18.66 ms` (`53.6 FPS`)** (down from `118.4 ms`, **2× faster than CPU**), **`Cosine = 0.999624`**, 217 NPU IRQs, zero hangs.
  * **Single-layer MobileNetV2 ops** (`000`, `002`, `010`): **100% bit-exact** (`401,408/401,408`, `200,704/200,704` in `1.42 ms`, `451,584/451,584` in `1.65 ms`, `Cosine = 1.000000`).

---

## Where to Grab the Code & Patches

* **Mainline Linux 7.1 Kernel (`etnaviv` + A733 CCU/DT/ISP/VE/RemoteProc)**: [linux-cubie (`a7a_remoteproc_camera_usb`)](https://github.com/tcmichals/linux-cubie)
* **Mesa 26.1.7 Teflon Patches & PPU Utility**:
  * [`0001-etnaviv-hwdb-add-allwinner-npu-feature-database.patch`](../../project-cubie-a5e/board/radxa/cubie_a7a/patches/packages/mesa3d/0001-etnaviv-hwdb-add-allwinner-npu-feature-database.patch)
  * [`0002-etnaviv-teflon-add-hw-v83-and-no-tp-support.patch`](../../project-cubie-a5e/board/radxa/cubie_a7a/patches/packages/mesa3d/0002-etnaviv-teflon-add-hw-v83-and-no-tp-support.patch)
  * [`0003-etnaviv-teflon-hw-v83-ext-cmd-and-nn-config.patch`](../../project-cubie-a5e/board/radxa/cubie_a7a/patches/packages/mesa3d/0003-etnaviv-teflon-hw-v83-ext-cmd-and-nn-config.patch)
  * [`0004-etnaviv-teflon-fast-cached-neon-tp-cpu.patch`](../../project-cubie-a5e/board/radxa/cubie_a7a/patches/packages/mesa3d/0004-etnaviv-teflon-fast-cached-neon-tp-cpu.patch)
  * [`npu_ppu_compute_test.c`](../../project-cubie-a5e/board/radxa/cubie_a7a/src/npu_ppu_compute_test.c)
* **Companion Guides**:
  * [Part 6: NN Cores, Shaders & Best Uses on the Allwinner A733](part6_a733_npu_nn_vs_shaders_best_uses.md)
  * [Hackster.io Full NPU Architecture & Zero-Copy Vision Deep Dive](hackster_a733_vip9000_npu_etnaviv_teflon.md)
