---
trigger: glob
description: "Device tree and binding rules: hardware described in DT, test parity with the bindings."
globs: "*.dts, *.dtsi, *.dtso, **/bindings/**/*.yaml"
paths:
  - "*.dts"
  - "*.dtsi"
  - "*.dtso"
  - "**/bindings/**/*.yaml"
---
# Device Tree Driven Hardware Configuration & Test Parity Rule

This rule strictly governs all Linux kernel driver development, Devicetree binding schemas, and target hardware testing across the **Cubie** project repository (`cubie-a5e`):

---

## 1. Strict Ban on Hardcoded Memory Layouts in Kernel Drivers
* **FORBIDDEN:** Drivers targeting upstream acceptance (including `sunxi_rproc.c` and `sun55i-msgbox.c`) must NEVER hardcode physical memory addresses, SRAM slice offsets, carveout names, or DMA window boundaries in C source code.
* **MANDATORY:** All memory topologies (on-chip SRAM banks, DDR DMA carveouts, vring buffers, and trace buffers) MUST be declared via standard Devicetree nodes:
  - In `reserved-memory`: nodes with `compatible = "shared-dma-pool"` and `no-map`.
  - In consumer nodes (`&rproc`): referenced via `memory-region = <&...>`.
* **Standard Kernel API Usage:** Drivers must parse memory regions dynamically using:
  - `of_count_phandle_with_args(np, "memory-region", NULL)`
  - `of_reserved_mem_device_init(dev)` for `memory-region[0]`, the DMA pool (vrings, vdev buffers)
  - `of_parse_phandle(np, "memory-region", index)` + `of_reserved_mem_lookup(rm_np)` for the rest
  - `rproc_mem_entry_init()` + `rproc_add_carveout()` in `.prepare()`, so the remoteproc core resolves
    DRAM, trace and vrings from the carveouts (decisions D7, D10 in DESIGN_DECISIONS.md)
  - Not `rproc_of_resm_mem_entry_init()`: that is the `vdev0buffer` node-name style D10 rejects.

---

## 2. Devicetree YAML Schema to Driver Parity
* **1-to-1 Schema Parity:** Every property, name list, and optional feature declared in an upstream YAML binding schema (`Documentation/devicetree/bindings/...`) MUST have an active, working implementation in the corresponding C driver.
* **No Phantom Bindings:** Every name list in the schema must be used by the driver. For `memory-region-names` (`"vram"`, `"dram"`, `"trace"`) the driver reads each name with `of_property_read_string_index()` and uses it **only as the carveout label**; behaviour follows the position (index 0 = DMA pool), never a name comparison (UPSTREAM_LESSONS_LEARNED.md Lesson 3.1e). `interrupt-names` (`"crash"`) is looked up by name (`platform_get_irq_byname_optional()`).

---

## 3. Test Validity: Hardware Configuration Requires Matching DT Overlay & Reboot
* **No Unaligned Testing:** A hardware benchmark or driver test that changes memory layouts (e.g., switching between DDR VirtIO, on-chip SRAM VirtIO, and Userspace UIO) is **STRICTLY INVALID** if performed by simply swapping firmware binaries (`.elf`) on a static Device Tree.
* **Mandatory Overlay Configuration:**
  - Hardware modes must be selected via Device Tree Overlays (`.dtbo`) configured in `/boot/config.txt` (`dtoverlay=...`).
  - The target board MUST undergo a clean reboot (`reboot`) to allow U-Boot to merge the overlay and the Linux kernel to bind the matching memory region.
* **Pre-Test Verification Gate:** Before running any benchmark or logging metrics:
  1. Inspect `/sys/firmware/devicetree/base/...` to confirm the active `memory-region` matches the test scope.
  2. Inspect `dmesg` to confirm the kernel bound the intended DMA pool without address mismatch warnings.
* **Documentation:** All manual test steps, required `/boot/config.txt` overlay settings, and verification commands must be explicitly documented in `riscv-firmware/tests.md`.

## 4. An Overlay Cannot Delete a Property or Node
* `/delete-property/` and `/delete-node/` work in a normal `.dts`/`.dtsi` (they act at build time),
  but **not in an overlay** (`.dtso` with `/plugin/`). The overlay format can only add nodes and
  set properties; `dtc` accepts the line without a warning and leaves it out of the `.dtbo`, so
  U-Boot never sees it.
* To remove something from the base tree, build a separate **base DTB** (a board `.dts` that
  `#include`s the normal one and deletes the property) and select it with `base_dtb=` in
  `/boot/config.txt`. Use overlays only to add or change things.
* Check an overlay by decompiling what was built:
  `dtc -I dtb -O dts <overlay>.dtbo` — a deletion that is not in the output did not happen.
* Example: UIO mode (Profile 3) must remove the remoteproc's `mboxes`. The single-overlay attempt
  (`cubie-a5e-uio.dtso`) never worked and was removed on 2026-10-16; Profile 3 uses
  `base_dtb=sun55i-a527-cubie-a5e-uio.dtb` plus the `cubie-a5e-testPing` overlay
  (`upstream-remoteproc/DESIGN_DECISIONS.md`).
