# Radxa 5.15 Vendor BSP NPU Oracle Dump (`0x9202`, 2026-11-25)

Captured from official Radxa Bullseye 5.15 image (`5.15.147-21-a733`, `vipcore.ko` `VIPLite driver version 2.0.3.0-AW-2024-05-29`) on Cubie A7A (`/dev/ttyUSB1`, `192.168.3.2`).

## 1. Clocks, Resets, Regulator, NSI Master 18

- **`CCU_NPU` (`0x02002b00..0x02002b0c`)**:
  - `0x02002b00`: `0x80000000` (`pll-npu` = `1008 MHz`, `npu` = `1008 MHz`)
  - `0x02002b04`: `0x000f0001` (all 4 resets `BIT(16..19)` deasserted, `bus_npu` gate `BIT(0)` enabled)
- **`regulator_summary`**: `axp8191-dcdc2` = `800 mV` (`960 mV` target at `1008 MHz` OPP)
- **`NSI_NPU_M18` (`0x02022400..0x020224fc`)**:
  - `+0x0000`: `00000003 00000001 00000040 00000000`
  - `+0x0010`: `00000000 00000000 00000001 00000004`
  - `+0x0020`: `00000008 0000000c 00000000 00000000`
  - `+0x0030`: `00000000 00000000 00000000 0000001f`
  - `+0x0050`: `00000000 00000000 0000000f 00000000`
  - `+0x0060`: `00000000 0000000f 00000000 00000000`
  - `+0x0070`: `00000002 00000000 00000000 00000000`
  - `+0x0080`: `00000000 00000000 00000000 00000001`
  - `+0x00f0`: `00000000 00000000 00000000 00000012`

## 2. Live Silicon Readback (`0x03600000`): Pre-Init vs. Post-`VIPDRV_INTRFACE_INIT` (`ioctl 0x7530`)

Triggered `VIPDRV_INTRFACE_INIT` (`cmd = 0x7530`, `command = 0`, `video_mem_size = 0x200000`, `version = 0x00020003` -> `ret = 0, status = 0`) on live 5.15 silicon:

| Offset | Register | Pre-Init (`/dev/vipcore` open) | Post-Init (`VIPDRV_INTRFACE_INIT`) | Linux 7.1 `etnaviv` |
| :--- | :--- | :--- | :--- | :--- |
| `+0x0000` | `HI_CLOCK_CONTROL` | `0x00070100` | `0x00070005` (idle after init) | `0x00000100` |
| `+0x0004` | `HI_IDLE_STATE` | `0x7fffffff` | `0x7fffffff` | `0x7fffffff` |
| `+0x0014` | `HI_INTR_ENBL` | `0x00000000` | `0xffffffff` | `0xffffffff` |
| `+0x0020` | `HI_CHIP_MODEL` | `0x00009000` | `0x00009000` | `0x00009000` |
| `+0x0024` | `HI_CHIP_REV` | `0x00009202` | `0x00009202` | `0x00009202` |
| `+0x0028` | `HI_CHIP_DATE` | `0x20230518` | `0x20230518` | `0x20230518` |
| `+0x002c` | `HI_CHIP_FEATURES` | `0x18222200` | `0x18222200` | `0x18222200` |
| `+0x0030` | `HI_CHIP_CUSTOMER_ID` | `0x1000003b` | `0x1000003b` | `0x1000003b` |
| `+0x0080` | `HI_AXI_CONFIG` | `0x00000000` | **`0x00000000`** | Writes `AWCACHE(2)\|ARCACHE(2)` |
| `+0x0090` | `HI_COMPRESSION_FLAGS` | `0x00000381` | **`0x000003c1`** (`\|= BIT(6)`) | `\|= BIT(6)` |
| `+0x0098` | `HI_UNK0098` | `0x00000005` | `0x00000005` | Untouched |
| `+0x0100` | `PM_POWER_CONTROLS` | `0x00140020` | **`0x00140021`** | Overwrites without `0x00140020` |
| `+0x0104` | `PM_MODULE_CONTROLS` | `0x00000000` | **`0x00000000`** | Sets `RA_HZ`/`RA_EZ` clock gating |
| `+0x0108` | `PM_MODULE_STATUS` | `0x00000000` | `0x0000000c` | Read-only |
| `+0x010c` | `PM_PULSE_EATER` | `0x015b0880` | **`0x015a0880` -> `0x015a0802`** (`& ~BIT(16) \| BIT(17)`) | Hardcodes **`0x01590880`** |
| `+0x0388` | `MMUv2_SEC_CONTROL` | `0x00000000` | **`0x00000021`** | `0x00000021` |
| `+0x0394` | `MMUv2_SAFE_ADDR_CFG` | `0x0000ffff` | `0x0000ffff` | Safe addr high bits |
| `+0x03a8` | `MMUv2_AHB_CONTROL` | `0x00000000` | **`0x00000012`** (writes `0x2`) | Writes `\|= 0x2` |
| `+0x03b4` | `MMUv2_PD_ENTRY` | `0x00000000` | **`0x0041c081`** (`((mtlb>>12)<<4)\|1`) | Matches |
| `+0x0414` | `MC_BUS_CONFIG` | `0x3c000000` | **`0x3c000000`** (`& ~BIT(0)`) | Untouched |
| `+0x0558` | `MC_UNK0558` | `0x00800005` | `0x00800005` | Untouched |
| `+0x055c` | `MC_L2_CACHE_CONFIG` | `0x00ff0a05` | **`0x00ffffff`** | `0x00ffffff` |
| `+0x0664` | `FE_DMA_ADDRESS` | `0x00000000` | **`0x01002090`** (end of `initcmd`) | — |

## 3. Live MMUv2 Page Table & VIP SRAM Remap Discovery (Root Cause of NN DRAM-Read Bug)

Reading the live MTLB (`0x41cbd000` / `0x41d00000`) and STLB tables after `VIPDRV_INTRFACE_INIT`:

1. **`MTLB[0]` (`VA 0x00000000..0x00ffffff`, 16 MB) = `0x41d00009` (1 MB page mode `0x8` | Present `0x1`):**
   - `STLB[0..5]` (`VA 0x00000000..0x005fffff`) = **`0x00000005`** (`Present | Writable`).
   - `vipdrv_mmu_page_init` (`0xd724..0xd748`) sets `context->vip_sram_address = 0x00400000`, reserves `STLB[0..5] = 0x5` in `MTLB[0]`, and never allocates DRAM buffers in `MTLB[0]` (`VA < 0x01000000`).
2. **`MTLB[1]` (`VA 0x01000000..0x01ffffff`, 16 MB..32 MB) = `0x41d04001` (4 KB page mode | Present `0x1`):**
   - `STLB[0]` (`VA 0x01000000`) = `0x41cff003` (MMU flush trampoline page):
     ```
     +0x00: 08010061 ffffff7f 08010e02 30000701
     +0x10: 48000000 30000701 4000ffff 01002000
     ```
   - `STLB[1]` (`VA 0x01001000`) = `0x41cfe007` (`Present | Exception | Writable`)
   - `STLB[2]` (`VA 0x01002000`) = `0x07b12013` (PA `0x1_07b12000`, `initcmd` buffer ending at `0x01002090`).
   - Note on `mmu_fill_stlb` (`0xc680..0xc6c4`): Every valid 4 KB STLB PTE sets low bits **`0x3`** (`Present | Exception`) plus **`0x4`** (`Writable`) when writable (`0x7`), and encodes `PA[39:32]` in `PTE[11:4]`.
3. **Why Linux 7.1 `etnaviv` NN `conv2d` failed DRAM reads:**
   - First, `quantized_add_8x8x3` in `npu-smoke-test` was actually running on the **CPU** (because `0002-etnaviv-teflon-add-hw-v83-and-no-tp-support.patch` returns `supported = false` when `ETNA_FEATURE_NN_TENSOR_ADD_EXT_CMD` is set).
   - Second, in `etnaviv_iommu_v2.c:317`:
     ```c
     drm_mm_init(&context->mm, SZ_4K, (u64)SZ_1G * 4 - SZ_4K);
     ```
     allocates `cmdbuf` at `VA 0x00001000` and the userspace NN buffers (`nn_config`, `coefficients`, `input`, `output`) at **`VA 0x00041000..0x00045000`**, while `VIVS_GL_SRAM_REMAP_ADDRESS` (`0x03938`) defaults to **`0x00000000`** (`512 KB` window `0x00000000..0x0007ffff`)!
   - When the `HW_V83` NN core accesses `in_image_address` / `kernel_address` in `0x00000000..0x0007ffff`, that VA range collides with the 512 KB on-chip VIP SRAM window!
   - Third, `etnaviv` never sent the `vipdrv_device_prepare_initcmd` startup command sequence:
     - `0x0A28 = 0x00000011`
     - `0x384C = 0x00000002`
     - `0x3848 = 0x18010000`
     - `0x3954 = 0x03010000 .. 0x03010007` (8 writes, one per NN core)
     - `0x3884 = 0x00020000`
     - `0x3808 = 0x00000701` + `SEM/STALL(0x48000000, 0x00000701)`
     - `0x08B0 = 0x0000001f`
     - `0x3938 = 0x00400000` (`VIVS_GL_SRAM_REMAP_ADDRESS`)
     - `0x3808 = 0x30000701` + `SEM/STALL(0x48000000, 0x30000701)`


## 4. Deep `vipcore.ko` Disassembly & Kernel `#27` Silicon Isolation (2026-11-26)

1. **Kernel `#27` (`MODE1_K` + `MTLB[0]` VIP SRAM + `initcmd` + `0xffffff7f` flush) Live Isolation (`v3/lenet.nb` Layer 0):**
   - Verified all 42 `pd_sections` patch entries of `v3/lenet.nb` via DWARF-enabled `nbinfo`.
   - On live silicon (`0x3b4 = 0x00423521`, `0x388 = 0x21`, `0x384 = 0`, `0x00c = 0`, `0x010 = 0`), the **NN Top Controller** reads `va_nn` and `va_comp[0:64]` (`etna_nn_header_v8`, `symbol_map = 0x13240567`, `stream_size[0..7]`) and writes all `2,880` output bytes (`20 × 12 × 12`) to DRAM with zero MMU/AXI faults, while **all 8 NN Core read streamers** (`va_comp[64:]` at `+0x40` in the same 4 KB page and `va_in`) receive `0xFFFFFFFF`.
2. **Bullseye 5.15 DTB & `check_smc_set_freq` Audit:**
   - Decompiled Bullseye 5.15 kernel DTB: `mmu_aw: iommu@3900000` `masters` list does **not** include NPU; clocks, resets, `pd_npu@4`, and `dcdc2` match mainline.
   - `check_smc_set_freq` (`0x22c30..0x22cd0`): logs `1.2 GHz` (`0x47868c00`) only — **no** SMC/ATF TrustZone calls.
3. **Four Remaining `vipcore.ko` vs `etnaviv` Hardware Differences (Target for Kernel `#28`):**
   - **`vipdrv_hw_trigger` (`0x1bb0`) vs `etnaviv_gpu_start_fe()`**: `vipcore.ko` writes **only** `0x0654` (`FE_COMMAND_ADDRESS`) + `0x03a4` (`MMUv2_SEC_COMMAND_CONTROL = 0x0001ffff`), never non-secure `0x0658` (`FE_COMMAND_CONTROL`).
   - **`mmu_alloc_page_info` (`0xce84..0xcfc8`) vs `etnaviv_iommuv2_ensure_stlb()`**: `vipcore.ko` initializes unmapped 4 KB STLB entries to `(safe_page_pa_low & 0xfffff000) | ((safe_page_pa_high & 0xff) << 4) | 0x7` (pointing to `bad_page_dma`), **never** `0x2` (`MMUv2_PTE_EXCEPTION`).
   - **`etnaviv_buffer_queue()` 3D/TS state pollution & MMU flush stall**: `etnaviv` emits `0x380c` (`GL_FLUSH_CACHE`), `0x3800 = 0` (`GL_PIPE_SELECT = 3D`), `0x1650 = 1` (`TS_FLUSH_CACHE`), and `0x0701` (`FE -> PE`) stall after `0x0184 = 0xffffff7f`, whereas `vipcore.ko` never touches `0x3800`/`0x1650` and uses `0x30000701` (`NN + TP + PE`) stall in `vipdrv_mmu_init` (`0xdac8`).
   - **`.rodata+0xb68` STLB page-mode table (`vipdrv_mmu_map` `0xde90`)**: `PDMODE` supports `16 MB` (`MTLB | 0xd`), `1 MB` (`MTLB | 0x9`, default for contiguous heap), `64 KB` (`MTLB | 0x5`), and `4 KB` (`MTLB | 0x1`).
