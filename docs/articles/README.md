# Technical Articles & Engineering Publications

This directory contains long-form technical articles, multi-part engineering series, and case studies derived from the active bring-up of the Radxa Cubie A5E and Cubie A7A hardware platforms in the [cubie-a5e GitHub repository](https://github.com/tcmichals/cubie-a5e).

---

## 📚 Multi-Part Series: Bringing Up Heterogeneous RISC-V on Allwinner SoCs

A comprehensive 4-part series documenting the architecture, Linux driver development, verification, and bare-metal firmware design for the **XuanTie E906 RISC-V co-processor** on the **Allwinner T527 / A527 (`sun55i`)**:

1. **[Part 1: Architecture and Memory-Mapped Debugging](part1_heterogeneous_riscv_intro_architecture.md)**
   * **Topics**: Why use the co-processor (deterministic SRAM vs. DRAM, offloading Linux, safety), silicon taxonomy, T527 User Manual register mappings, SRAM / TCM hardware architecture & RemoteProc boot mechanics, and the JTAG-less DMEM paradigm.
2. **[Part 2: Building the Linux `remoteproc` Driver and Hardware Verification Suite](part2_building_remoteproc_and_hardware_proof.md)**
   * **Topics**: Implementing `sunxi_rproc.c` on Linux 7.1, memory-mapped ELF loading into PubSRAM C and Dedicated MCU SRAM, live trace logging via `.resource_table`, and systematically proving hardware state using the all-new `riscv-firmware/apps` verification suite (testBasic, testStringBinaryTrace0, testCrash, testPing, testPingRpmsg, testDRAMMsg).
3. **[Part 3: Ultra-Low-Latency IPC: Connecting Linux and RISC-V on Allwinner T527](part3_baremetal_firmware_ipc_and_coroutines_intro.md)**
   * **Topics**: Memory determinism (zero-wait-state 1-cycle TCM vs DDR DRAM arbitration), lightweight lock-free circular ring buffer (libmetal) + Hardware Mailbox doorbell interrupts, interactive OpenOCD/GDB debugging, and introduction to stackless C++20 coroutines.
4. **[Part 4: C++20 Coroutines vs. FreeRTOS on Bare-Metal RISC-V: 19x Faster Context Switching](part4_deep_dive_baremetal_cpp_coroutines.md)**
   * **Topics**: Deploying the open-source `AbstractX` framework on bare-metal RISC-V, triggering HALO (Heap Allocation eLision Optimization) for zero-cost coroutines, benchmarks vs FreeRTOS (19x speedup, <400 B RAM for 8 tasks), and non-blocking hardware awaiters.
5. **[Part 5: Experiment First, Compile Later: Python on Both Processors of the Allwinner T527](https://github.com/tcmichals/AbstractX/blob/main/docs/articles/micropython-on-e906/README.md)** (in the AbstractX repository)
   * **Topics**: How the device-tree overlay and U-Boot hand UART3, I²C1 and DMA channels to the E906; remoteproc; RPMsg explained layer by layer (doorbell, vrings, addressed messages, endpoints, `/dev/rpmsgN`) and the three streams built on it; MicroPython running inside AbstractX on the E906; Python on Linux driving Python on the E906; live CPU, profiler and timeline views; sharing the DMA controller with Linux; board measurements.
6. **[Part 6: Heterogeneous RISC-V RemoteProc Across Allwinner Silicon: Cubie A7A (E902) vs. Cubie A5E (E906)](part5_a733_e902_remoteproc_and_heterogeneous_comparison.md)**
   * **Topics**: Bringing up Linux RemoteProc on Allwinner A733 (Radxa Cubie A7A) with XuanTie E902 (RV32EMC); comprehensive comparison with Allwinner T527 (Cubie A5E) XuanTie E906; memory models (SRAM A3 + HiFi4 DSP RAM vs System SRAM A2); D-cache coherency hazards in shared SRAM; apples-to-apples RPMsg benchmarks; and unified multi-core firmware architecture (`portASM_e90x.S`).
7. **[Blog Post — Inside an Edge AI Chip: NN Cores, Shaders, and Why You Need Both (Best Uses on the Allwinner A733)](part6_a733_npu_nn_vs_shaders_best_uses.md)**
   * **Topics**: Plain-English breakdown of the A733 `VIP9000Nano-DI` (`0x9202`) internals—8× fixed-function INT8 NN cores vs. 1× programmable 256-thread PPU shader core vs. `TP_ENGINE = 0`; why real vision/robotics pipelines need both paths; and a practical best-use matrix spanning NN cores, PPU shaders, Hardware ISP 602 + Cedrus VE, Arm Cortex-A76/A55, and the 200 MHz E902 RISC-V core.
8. **[Blog Post — Freeing the Allwinner A733 NPU on Mainline Linux 7.1: The 9 Real-World Problems We Solved on Live Silicon](part7_a733_npu_silicon_debugging_problems_solved.md)**
   * **Topics**: Engineering war story & community FAQ covering all 9 real Radxa Forum / Armbian / GitHub A733 NPU issues—T527 vs. A733 `.nb` incompatibility, VIPLite `2.0.3.4` vs. `2.0.3.2` drift & `aw_nna_vip` mainline build failures, `0x03600000` clocks/resets/PD_NPU, MMUv2 PDMODE (`MODE4_K` + `0xffffff7f` TLB flush), `TP_ENGINE = 0` Frigate/YOLO & Teflon layout fixes, `HW_V83` `FP_INIMAGE_POST_SCALE` + `NN_CMD_SUPPORT_SLICE` silicon sweeps, CPU post-processing partitioning, live PPU shader compute, and the Radxa 5.15 oracle dump that cracked the `HW_V83` NN DRAM-read bug (MMUv2 `SZ_4K` vs. `0x00000000..0x0007ffff` VIP SRAM VA collision, `MTLB[0]` `0x5` entries, 36-word `0x3954` 8-core `initcmd`, and `0x0010C` pulse-eater fix).
9. **[Blog Post — One Image, Multiple A733 Boards: U-Boot Board-ID Auto-Detection & Dynamic Multi-DTB/Overlay Boot Script](part8_one_image_multiple_a733_boards_boot_script.md)**
   * **Topics**: Follow-up to [Using Device Trees to Configure Linux Hardware Interfaces](https://www.hackster.io/MichalsTC/using-device-trees-to-configure-linux-hardare-interfaces-4b0569) extending the `/boot/config.txt` + `boot.cmd` overlay pattern to a unified 592 MiB mainline Linux 7.1 SD image for both Radxa Cubie A7A (LPDDR5, GMAC, OV5647) and Cubie A7Z v2 (LPDDR4/4X, Wi-Fi 6, dual 4-lane IMX214); `boot0` / `SPL-2.0` `DDR-PARA-SEL` DRAM auto-training + `patch_fit_no_scp.py` (freeing E902 `remoteproc0`); Radxa A733 U-Boot GPADC/`BOARD-ID-SEL-GPIO` `${fdtfile}` auto-detection; board-scoped `dtoverlay_a7a` / `dtoverlay_a7z` with automatic clean-DTB rollback; and first-silicon verification on both boards.

---

## 📖 Case Studies & Deep Dives

* **[Freeing the 3.0 TOPS NPU on the Allwinner A733: How an On-Die Neural Accelerator Works, Mainline Linux `etnaviv` + Mesa Teflon Bring-Up, and Zero-Copy Video Processing (Hackster.io)](hackster_a733_vip9000_npu_etnaviv_teflon.md)**
  * **Topics**: Basic intro to what an on-die NPU does and how INT8 spatial MAC + VIP SRAM + hardware weight decompression works; live-silicon comparison of the Allwinner A733 **3.0 TOPS-class `VIP9000Nano-DI`** (`0x9202`, `product_id 0x05090009`, `customer_id 0x1000003b`, 8 NN cores, 1 PPU shader core, `TP_ENGINE=0`, `HW_V83`, 512 KB VIP SRAM @ 128-byte width, `MMU_PAGE_DESCRIPTOR`) vs. Allwinner T527 **2.0 TOPS `VIP9000Nano-SI+`** (`0x9003`, 6 NN cores, 2 TP cores); breaking out of the proprietary `vipcore`/`VIPlite` vendor blob trap; inside the silicon & DMA dataflow (CCU 4-clock tree, 3 reset lines, PCK-600 `PD_NPU` domain 4, Front-End Wait-Link command parser, MMUv2 `0x003B4` Page Descriptor handshake); the 4-layer open-source AI software stack (`libtensorflow-lite.so` $\rightarrow$ Mesa Teflon `libteflon.so` $\rightarrow$ Etnaviv Gallium ML $\rightarrow$ mainline Linux 7.1 `etnaviv` DRM driver); live A7A silicon verification results (kernel `etnaviv` + MMUv2 + IRQ 65 + NN DMA verified, plus the two Mesa 26.1.8 `TP_ENGINE=0` & `HW_V83` bring-up findings); and zero-copy `dma-buf` video processing uniting MIPI CSI-2 (`OV5647`), in-line Hardware ISP 602 (`sun60i-isp`), Hardware H.264/H.265 Video Encoder (`ve@1c10000` at `< 1.6% CPU`), and NPU inference. Includes 3 custom SVG diagrams ([`a733_vip9000_npu_silicon_dma.svg`](media/a733_vip9000_npu_silicon_dma.svg), [`etnaviv_teflon_driver_ai_stack.svg`](media/etnaviv_teflon_driver_ai_stack.svg), [`a733_zero_copy_vision_npu_ve_pipeline.svg`](media/a733_zero_copy_vision_npu_ve_pipeline.svg)).

* **[Turning an 8-Core Desktop Processor into a Hard Real-Time Robotics & Industrial Engine: An Industrial Hacker's Guide (Hackaday / Hackster)](hackster_a733_e902_remoteproc.md)**
  * **Topics**: Unlocking on-die 200 MHz XuanTie RISC-V coprocessors (E902 / E906) on Allwinner A733 & T527; eliminating external companion MCUs (STM32/RP2040) across robotics, smart agriculture, machine control, and flight systems; autopsy of false assumptions (TrustZone SError myth vs reset vector race); the 16 KB reserved SRAM trap; unlocking stock Arm Trusted Firmware (BL31) by stripping `scp.fex` from the TOC1 bootstream; mainline Linux `remoteproc`/`rpmsg` driver architecture; and sub-15 µs shared-SRAM IPC benchmarks.

* **[Mainline Flightstack Bring-Up Case Study](../buildroot/Mainline_Flightstack_Bringup_Article.md)**
  * **Topics**: Tri-domain real-time architecture across Linux PREEMPT_RT, XuanTie RISC-V, and FPGA domains.

* **[Open-Source NPU Migration Case Study](../buildroot/FOSS_NPU_Migration_Article.md)**
  * **Topics**: Migrating from proprietary vendor NPU binary blobs to upstream Linux `etnaviv` DRM driver and Mesa Teflon TFLite delegate.

* **[Mastering Dynamic Device Tree Overlays & UIO](devicetreeOverlay.md)**
  * **Topics**: Multi-overlay boot chains in U-Boot (`boot.cmd`/`uEnv.txt`), converting Allwinner MSGBOX to generic UIO (`uio_pdrv_genirq`), dual MMIO mapping, and 0% CPU event-driven Python IPC with `select.epoll()`.

* **[Introduction to the Radxa Cubie A5E](introToCubieA5E.md)**
  * **Topics**: Comprehensive overview of the Radxa Cubie A5E SBC, Allwinner T527/A527 octa-core Cortex-A55 silicon, XuanTie E906 RISC-V co-processor, HiFi4 DSP, 2.0 TOPS VIP9000 NPU, and upstream mainline Linux ecosystem.
