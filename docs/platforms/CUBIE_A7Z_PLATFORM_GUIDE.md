# 🛸 Platform Guide: Radxa Cubie A7Z (Allwinner A733 Compact Form Factor)

This document details the hardware architecture, pinout, schematic analysis, and software bring-up specifications for the **Radxa Cubie A7Z** — the ultra-compact Raspberry Pi Zero-sized flight controller and embedded AI board based on the **Allwinner A733 SoC**.

---

## 1. Board Overview & Physical Specifications

Target revision: **v2.00** (owner, 2026-11-13). Specification source: Radxa product page
<https://docs.radxa.com/en/cubie/a7z?a7z-revision=v2> (read 2026-11-13). Rows marked *unverified*
are not on that page and still need the v2.00 schematic or a silicon readback.

| Parameter | Radxa Cubie A7Z Specification | Notes |
| :--- | :--- | :--- |
| **SoC** | **Allwinner A733 (`sun60iw2p1`)** | 2× Cortex-A76 (Big @ 2.0 GHz) + 6× Cortex-A55 (LITTLE @ 1.8 GHz) |
| **Form Factor** | **Ultra-Compact Zero (65 mm × 30 mm)** | Space and weight optimized for micro-drones and compact gimbals |
| **RAM** | **LPDDR4/4x (1 / 2 / 4 / 8 / 16 GiB)** | Radxa page. Auto-trained by `boot0` |
| **NPU AI Core** | **3.0 TOPs (INT8)** / **1.5 TOPs (FP16)** | VeriSilicon Vivante VIP9000 at MMIO `0x03600000` (IRQ 65) |
| **Video Engine (VPU)** | **Encode H.264/H.265 4K@30; decode H.265/VP9/AVS2 4K@60, H.264 4K@30** | Two VE instances: decoder `0x01C0E000` (SPI 49), encoder `0x01C10000` (SPI 48, PD 3); see `docs/common/A733_VE_ENCODER_GUIDE.md` |
| **Camera Interface** | **2× MIPI CSI-2, 4-lane each (v2.00)** | v1.10/v1.11 has 1× 4-lane. Connector type and pinout not on the Radxa page: check the v2.00 schematic |
| **Wireless Interface** | **Wi-Fi 6 + Bluetooth 5.4**, external antenna connector | Radxa page gives no chip vendor; AIC8800 on SDIO MMC2 (`0x04022000`) *unverified* for v2.00 |
| **Display Output** | **Micro-HDMI (4K@60), USB-C DisplayPort Alt Mode, 4-lane MIPI DSI (v2.00 only)** | Controller at `0x05520000` |
| **Storage** | **microSD; optional onboard UFS (up to 1 TB); PCIe 3.0 x1 FPC (NVMe)** | Radxa page. Mainline A733 PCIe and UFS support: not checked |
| **USB** | 1× USB-C 2.0 OTG (power + data), 1× USB-C 3.0 OTG with DP Alt Mode | Radxa page |
| **Fan** | 3-pin connector, 0.8 mm pitch | Radxa page; heat sink available |
| **Operating temperature** | 0 °C to 50 °C (recommended) | Radxa page |
| **Power Management** | **X-Powers AXP318 PMIC** *(unverified)* | Not on the Radxa page. Claimed on `r_i2c0` at `0x07083000` (PL0/PL1): if true, Linux owns that bus and the E902 must not use it for sensors |
| **Co-Processor** | **XuanTie E902 RISC-V (RV32EMC)** | Low-latency flight control loop & telemetry engine |
| **Reference Schematic**| `vendor-a733-reference/schematics/radxa_cubie_a7z_schematic_v1.11.pdf` | **v1.11, not v2.00**, and not in this repo on this PC. Get the v2.00 schematic |

---

## 2. Hardware Architecture & Block Diagram

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                          Radxa Cubie A7Z (Zero Form Factor)                 │
│                                                                             │
│   ┌──────────────────────────────────────────────────────────────────────┐  │
│   │                      Allwinner A733 Octa-Core SoC                    │  │
│   │   • 2x Cortex-A76 (2.0 GHz) + 6x Cortex-A55 (1.8 GHz) DynamIQ        │  │
│   │   • 3.0 TOPs VeriSilicon VIP9000 NPU (0x03600000)                    │  │
│   │   • VE decoder (0x01C0E000) + VE H.264/H.265 encoder (0x01C10000)    │  │
│   │   • XuanTie E902 Real-Time Co-Processor (CFG 0x07032000)             │  │
│   │   • PowerVR BXM-4-64 MC1 GPU                                         │  │
│   └───────────────────┬───────────────────────────┬──────────────────────┘  │
│                       │                           │                         │
│       ┌───────────────┴───────────────┐   ┌───────┴─────────────────┐       │
│       │ Wi-Fi 6 / BT 5.4              │   │ 2× MIPI CSI-2 4-lane    │       │
│       │ (SDIO MMC2 @ 0x04022000)      │   │ (v2.00; IMX415 etc.)    │       │
│       └───────────────────────────────┘   └─────────────────────────┘       │
│                       │                           │                         │
│       ┌───────────────┴───────────────┐   ┌───────┴─────────────────┐       │
│       │ Micro-HDMI 2.0 (4K@60)        │   │ Dual USB Type-C (OTG/Host)│     │
│       │ (0x05520000)                  │   │ (0x04101000 / 0x04200000)│      │
│       └───────────────────────────────┘   └─────────────────────────┘       │
│                       │                           │                         │
│       ┌───────────────┴───────────────┐   ┌───────┴─────────────────┐       │
│       │ MicroSD Slot (MMC0)           │   │ 40-Pin Expansion Header │       │
│       │ (0x04020000)                  │   │ (UART / I2C / SPI / PWM)│       │
│       └───────────────────────────────┘   └─────────────────────────┘       │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Peripheral Comparison: Cubie A7A vs. Cubie A7Z

| Hardware Subsystem | Radxa Cubie A7A (Full SBC) | Radxa Cubie A7Z (Zero Form Factor) | Mainline Compatibility |
| :--- | :--- | :--- | :--- |
| **Physical Dimensions**| Standard SBC (85 mm × 56 mm) | **Ultra-Compact (65 mm × 30 mm)** | Shared silicon drivers |
| **Ethernet** | Dual Gigabit RJ45 (`GMAC0`/`GMAC1`) | **None (Wi-Fi 6 / USB Ethernet only)** | A7Z omits PHY chip to save weight |
| **Video Out** | Full-Size HDMI 2.0 | **Micro-HDMI 2.0** | Same `0x05520000` controller |
| **USB Configuration** | 2× Type-A Host + 1× Type-C OTG | **2× Type-C (1× Power/OTG + 1× Host)**| Shared EHCI/OHCI/DWC3 nodes |
| **Wi-Fi / BT** | AIC8800 (SDIO / USB) | **AIC8800 (High-Speed SDIO)** | Shared `aic8800_fdrv.ko` |
| **Camera Port** | 31-pin J7 (`CAM_31P`), MCSIB 4-lane | **2× 4-lane MIPI CSI-2 (v2.00)** | Shared `sunxi-csi` & ISP |
| **Storage** | microSD (+ others, see A7A docs) | **microSD, optional UFS, PCIe 3.0 x1 FPC** | PCIe/UFS mainline: not checked |
| **NPU AI Engine** | 3.0 TOPs @ `0x03600000` | **3.0 TOPs @ `0x03600000`** | 100% Identical |
| **VPU Video Engine** | Decoder `0x01C0E000`, encoder `0x01C10000` | **Same** | Same silicon |
| **Power Co-Processor** | XuanTie E902 (`scp.fex` U-Boot PM) | **XuanTie E902 (`scp.fex` U-Boot PM)** | 100% Identical |

---

## 4. Software Bring-Up & Mainline Architecture Sharing

Because the **Cubie A7Z** uses the exact same Allwinner A733 silicon as the **Cubie A7A**, 100% of our bring-up work applies directly:
1. **Boot Chain**: Same 2-stage hybrid boot (`boot0` LPDDR4/4x PHY training on the A7Z + Mainline TF-A BL31 + U-Boot 2026.01).
2. **Clock Tree & Base Registers**: Shared Main CCU (`0x02002000`), PRCM R_CCU (`0x07010000`), PRCM R_PIO (`0x07025000`), PMIC I2C (`0x07083000`).
3. **Interrupt Table**: Identical GICv3 interrupt map (GIC-600 @ `0x03400000`/`0x03460000`).
4. **Device Tree**: `sun60i-a733-cubie-a7z.dts` simply disables the `gmac0`/`gmac1` nodes and routes USB over Type-C ports.

---

## E902 I/O plan: I2C, SPI and dual SPI at the same time (desk study, 2026-12-20)

Read from the A733 manual, the v2.00 schematic and our source; **nothing here is tested on hardware**.
The three buses are separate controllers with their own pins, FIFOs and interrupts, so they can run
at the same time. There is only one S_SPI, so one of the two SPI buses is SPI2 from the main domain.

| Signal | Pin | Header | Mux |
|---|---|---|---|
| S_SPI0 CLK / MOSI / MISO (gyro, full duplex) | PL5 / PL6 / PL7 | 22 / 13 / 15 | 4 |
| Gyro chip select (GPIO, 10k pull-up) | PB4 | 36 | 1 |
| Gyro data ready | PM3 | 33 | 14 |
| SPI2 CS0 / CLK / MOSI / MISO (dual) | PB0 / PB1 / PB2 / PB3 | 7 / 11 / 29 / 31 | 4 |
| UART4 TX / RX (GPS, 9600 baud) | PJ24 / PJ25 | 16 / 18 | 4 |
| TWI7 SDA / SCK (compass) | PJ23 / PJ22 | 3 / 5 | 6 |

IMU wiring (ICM-42688-P, board powered off): VCC to pin 1 or 17 (3.3 V, not 2 or 4: 5 V), GND to pin 20,
SCLK 22, SDI/MOSI 13, SDO/MISO 15, CS 36, INT1 33. The header's own SPI1 pins (19, 21, 23, 24) are not used.
GPS puck: TX to pin 18, RX to pin 16, compass SDA to pin 3, SCL to pin 5 (not 4: 5 V). FPGA: CS 7, CLK 11,
MOSI 29, MISO 31. Same tables for wiring: AbstractX `docs/tier3_targets/hardware/CUBIE_A7Z_E902_WIRING.md`.

PB4 is I2S0 MCLK, so this excludes I2S audio on the header. This wiring is for the A7Z only, not the A7A.

Rules:
- The E902 never writes a register Linux also writes: port L/M data registers (no set/clear registers)
  and `S_TWI_BGR_REG` (PRCM `0x19C`), which also holds the PMIC I2C clock and reset.
- Linux holds clocks, resets and pins through the remoteproc node (bulk clocks as in
  `imx_dsp_rproc.c`) and binds no driver to these controllers. Do not rely on `clk_ignore_unused`.
- Interrupts (manual table 12-2): S_SPI 38, port M 28 and message box 39 arrive directly. SPI2
  (GIC 58) arrives on line 57, TWI7 (GIC 50) on
  line 56 and UART4 (GIC 38) on line 54 after `INTC_CONFIG_REG0` (`0x02056010`) bits 26, 18 and 6 are set; the
  bit rule is inferred, the GIC numbers are from the vendor device tree. Nothing is polled (owner, 2026-12-22).
- Linux must hold the E902 timer clock (overlay clock `timer`, `CLK_R_RISCV`, `0x07010210` bit 31). It is off
  after reset and only the vendor BL31 turned it on, together with `scp.fex`, which this image leaves out. Without
  it `mtime` stands still. It runs at 26 MHz, the crystal, not 24. Details:
  [`ALLWINNER_HETEROGENEOUS_RISCV_REFERENCE.md`](ALLWINNER_HETEROGENEOUS_RISCV_REFERENCE.md) §13.2.
- Linux must leave the data-ready interrupt alone. Mainline `pinctrl-sunxi.c` chains a handler on every GPIO
  bank and masks each edge nobody in Linux requested. The A7A branch keeps a bank's interrupt off until a
  Linux driver uses a pin of that bank (2026-12-22, not yet run on a board). The firmware counts a cleared
  enable bit (`hal::drdy_rearms()`): it must stay 0.

Load estimate with guessed register costs: about 14 % of the E902 at 200 MHz for an 8 kHz gyro, a
4 kHz 64-byte dual transfer and two 100 Hz I2C sensors; about 34 % if register access is 3x slower.

Firmware: AbstractX target `targets/allwinner_e902` (2026-12-22) has the interrupt dispatcher, S_SPI0, SPI2
with dual SPI, UART4, TWI7 (compass) and RPMsg. Not run on a board.
SRAM A2 only, no DRAM: host `0x44000`-`0x63fff` firmware (128 KB), `0x64000`-`0x73fff` RPMsg pool (64 KB).
A firmware over 64 KB needs this overlay, not `cubie-a7a-rproc` (pool at `0x54000`).

Overlay (2026-12-22): `cubie-a7z-flight-e902.dtso` replaces `cubie-a7a-rproc` on the A7Z and gives the
IMU, GPS, compass and FPGA to the E902. Its remoteproc node holds the pins, clocks (S_SPI0 and SPI2 at 10 MHz)
and resets while the firmware runs (`sunxi_rproc.c`, optional `r-spi*`, `spi2*`, `uart4`, `twi7`, `timer` names).
PB4 is a GPIO hog, high at boot. Enable it in `config.txt`.
Booted on the A7Z 2026-12-23; the kernel needs `33546b40f221` (gpiolib hog fix), without it there is no console and no SD card.

Board test 2026-12-23 (`logs/a7z-sensors-20261223/`), with the E902 firmware and with `cubie-a7z-sensors-linux`
(same wires, Linux drivers: `/dev/spidev0.0`, `/dev/spidev2.0`, `/dev/ttyS1`, `/dev/i2c-7`):
- E902: starts by hand, clocks held, `mtime` at 26 MHz, compass answers at `0x1e`. Both SPI ports timed out.
- SPI controllers work: Linux `spi-sun6i` (`allwinner,sun55i-a523-spi`) completes every transfer, 1 and 10 MHz.
- After a FIFO reset (`FCR` bits 31 and 15) wait until the bits clear before writing `TXD`. The reset takes
  module-clock cycles; a byte written earlier is lost and `XCH` never ends. Reproduced on SPI2 at 23 kHz.
  Firmware with that wait (AbstractX `e902_bringup_app`, md5 `985e4fb3`): 147 s, 294 interrupts on each SPI port,
  two per report, no timeout.
- Two wiring faults, both corrected: GPS TX and RX were crossed (data on pin 16), and the IMU chip select and MISO/MOSI wires were wrong
  (every register read 00). After that the E902 reads `imu=47`, `compass=1e` and GPS bytes by DMA. The FPGA does not answer yet.
- IMU data-ready (PM3): the pulse is about 7 us. `PM_INT_DEB` (`0x07025238`) samples port M at 32 kHz after reset and misses
  it; the firmware sets bit 0 (24 MHz, whole bank). Then `inav_e902` gets 1008.9 Hz: 25224 samples in 25 s, no gap, 1.018 g.
- `virtio_rpmsg_bus: msg received with no recipient` repeats when the Linux reader closes its endpoint while the E902
  still sends. It is harmless and already rate-limited (`dev_warn_ratelimited`).
- PM3 also works as a Linux GPIO interrupt: `gpiochip1` line 35, with `PM_INT_DEB` bit 0 set.
- Shared clock for Linux and the E902: `TIMESTAMP_STA` `0x08010000` (A733 user manual V1.00, 5.1.7; low word, then high
  word, 24 MHz). It matches `CNTVCT` to within 9 ticks.
- `schedutil` (our default) causes 1 to 2 ms stalls in IMU reads by Linux and in RPMsg arrival: each speed change sets the
  core voltage over I2C. The `performance` governor removes them.
- The A733's E902 has no instruction cache: `mhcr` (`0x7C1`) stays 0 and access to `mcor` (`0x7C2`) traps as an illegal
  instruction. `inav_e902` uses about 12 % of the core (AbstractX `0bdf83e`).

The results from data-ready down and the IMU comparison (E902 against Linux, `[SPEC-IMULAT-01]` in the AbstractX
`engineering_log.md`) were measured by the AbstractX session on 2026-12-23.

GPS receive uses interrupts on the A7Z (AbstractX `846cb35`, 2026-12-23): the A733 DMAC writes UART data to SRAM
only in full 64-byte packages, so short u-blox answers arrive too late by DMA. `UART_DMA_REQ_EN` is at `+0x8C` on the
A733 (`+0xB4` on the T527). By interrupt: 8 samples/s, 1138 samples, 0 lost, with the IMU at 1 kHz.

The DMA path is still in the overlay and the firmware, off by default: the overlay also lists DMAC0's bus gate, memory-bus gate and
reset (`dma-bus`, `dma-mbus`, `dma`; `0x04601000`, A733 user manual 13.1). Linux has no driver on DMAC0; the
E902 firmware uses channels 8-15 and routes their interrupts to itself. The kernel needs the commit that adds
these three names to `sunxi_rproc.c`; an older kernel ignores them and the firmware then receives the GPS by
interrupt, which also works. The firmware tests each DMA channel with a 32-byte copy before it uses it, and
never touches DMAC0 when the clocks are off (AbstractX `[SPEC-E902-HAL-04]`).
Check on the board, in this order:
1. Kernel without the commit: GPS frames arrive; `clk_summary` shows `bus-dma0` and `mbus-dma0` off.
2. Kernel with it: both clocks on while the E902 runs, off after `echo stop`.
3. Firmware trace: whether a channel passed the test, and the interrupt count of lines 50 and 51 (one of them
   must count, about one per 64 GPS bytes plus one per frame on line 54).
4. GPS frames complete and in order for 10 minutes at 9600 and at 115200 baud; no dropped bytes, no byte twice
   (a doubled byte means the descriptor's wait cycles, `0x40`, are too short for this chip's UART clock).
5. Linux still works: USB, Wi-Fi, SD and cameras show no errors in `dmesg` while the E902 receives.

Bench test: S_SPI0 MOSI-MISO jumper with a changing pattern, an SPI flash read in dual mode (`0x3B`) and
compared with a single-mode read, an I2C EEPROM write/read. First each alone, then all three for
10 minutes while Linux uses the LED, the PMIC and the cameras. Any mismatch, timeout or missing transfer
fails. Removing the jumper, flash or EEPROM must make the test fail.
