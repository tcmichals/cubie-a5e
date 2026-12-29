# A5E camera, 2026-12-29: step 2 results

Clean `bld.a5e` image, Linux 7.1.0 built 2026-12-28 from `a5e-camera-7.1` (`0199d981a840`), OV5647 on MIPI0.
Run over the serial console. **Still no frames.** All four receivers show fixed values whatever their pins do.

| Test | Result |
| :--- | :--- |
| Boot, modules | OK, 7.1.0 matches `/lib/modules`. Wi-Fi has no credentials on this card. Load test not run |
| Voltage fix `c447549916c6` | Works: `0x02000380` = `0x13AF`, port K bit 10 clear without a manual write |
| Raw 1080p GB10, ISP link off | 0 interrupts, 0 bytes |
| 2a `0x02000384` bit 10 | No change, also after a PHY restart |
| 2b `0x05810004` bits 20:16 | Not a valid test: read-only result field (T527 UM 7.1.8.2). The write is ignored |
| 2c CSI clock | 480 and 594 MHz: no change. The T527 `csi-top` clock has no 600 MHz parent |
| Clock counter `0x05810134` | 0 counts: no high-speed clock seen, also with the sensor clock continuous |
| Lane state `0x058101f0` | Fixed `0x00010033`, also in sensor standby |
| All four receivers, pulls up/down | Fixed: `0x00010033` `0x22` `0x31` `0x31`; all four counters 0 |
| Calibration `0x05810004` | Software mode must give result = set value and flag (bit 3) = 1. Reads result `0x1a`, flag 0, for set `0xa` and `0x15` |
| Shared top block | Outputs 0 when off or in reset; the same fixed values appear when reset is released |

## Reading
- The digital part of the shared PHY block responds, its analog part does not. This is common to all four receivers.
- VCC-MCSI is wired directly to CLDO1 (schematic v1.2 page 17). CLDO1 reads enabled, 1.8 V, in the PMIC driver.
  The voltage at the chip was not measured.
- The flight-stack overlays set CLDO1 to 3.3 V from `6409b9b` (2026-08-25) to `f689b63` (2026-12-27). Limit: 2.16 V.
  Damage fits these readings but is **not proven**: no readings from a working T527 exist to compare with.
- Not checked: that the pin pulls act while the pins are in receiver mode.

## Scripts
`push.py FILE` copies a script to `/tmp` on the board, `ser.py SECONDS 'command'` runs a command (`/dev/ttyUSB0`, port must be free).
`base.sh` (run first, sets the format and ISP link), `step2abc.sh`, `rxstate.sh`, `all4pull.sh`, `calib.sh`.

## Reference: working A7Z (A733, same receiver design), same day
Two IMX214, 4 lanes, raw 1080p, 48.65 fps on both receivers, 400 frames each. Script: `a7z_reference.sh` (registers read only).

| Register (while streaming) | A7Z, both receivers | A5E |
| :--- | :--- | :--- |
| Top `0x05810000` | `0x00360B0F` | `0x00360B0F` (same settings) |
| Calibration `0x05810004` | `0x000A00AF`: result = set value, flag 1 | `0x001A00A7`: result wrong, flag 0 |
| PHY `+0x08` | `0x10101000` | `0x00101000`: bit 28 missing |
| Lane state `+0xf0` | changes: `0x33333`, `0x53333`, `0x55555` | fixed `0x00010033` |
| Clock counter `+0x34` | `0x0F9F0001` | `0x00000001` (0 counts) |
| Packet header (port `+0x11c`) | changes, RAW10 `0x2B` | 0 |

- So these registers are a valid health check, and the manual describes them correctly.
- The shared settings are identical, so the A5E's analog part does not respond to correct settings.
- This makes a hardware fault on this A5E the most likely cause. The A733 is another chip: proof needs a second A5E/T527, or
  Radxa's own system on this A5E.

## Step 3: Radxa 5.15, unmodified images
Both stop in Radxa's U-Boot, before Linux. The camera test was not reached.

| Image | U-Boot | Result |
| :--- | :--- | :--- |
| r7 bullseye CLI (5.15.147-20) | 2018.07-17, Apr 29 2026 | last line `update bootcmd`; log split between two readers |
| b1 bullseye KDE (5.15.147-10) | 2018.07-8, Aug 24 2025 | last line `update bootcmd` at 9.034 s, then 45 s silent, Enter ignored. Clean log: `radxa-b1-boot.txt` |

- b1 clean run: the owner was asked to remove the camera, 40-pin wiring, HDMI, USB, Ethernet and NVMe first.
- Both downloads match Radxa's published checksums. The 7.1 card boots on this board the same day.
- So the hang on 2026-12-27 was not caused by our changes to the image. The cause of the hang is not known.
- The images carry drivers and A5E overlays for IMX214, IMX219 and IMX415, not OV5647.
- `cap.py LOG` records one boot and reports a hang (`/dev/ttyUSB0`, nothing else may use the port).

## The hang is PCIe (same day)
Test: the r7 image with only `pcie@4800000` and `phy@4f00000` disabled, in U-Boot's and the kernel's device tree
(`radxa_nopcie_patch.py`), and kernel messages on. Log: `radxa-r7-nopcie-boot.txt`.

- U-Boot passes `update bootcmd` and starts Linux 5.15.147. With PCIe enabled it stops there. U-Boot calls `pci_init()` at that point.
- Our 7.1 device tree has no PCIe node, so 7.1 never touches that block.
- Not known: why PCIe hangs. Its 1.8 V supply is on CLDO1, like the camera receiver. A missing reference clock is not ruled out.
- The chip ID (eFuse, also on CLDO1) reads normally.
- The serial line turns to noise at 17.0 s, right after `bootconsole [earlycon0] disabled`. The early console was switched off
  because the screen console (`tty1`) started, not by the serial driver. Not readable at 21 speeds from 9600 to 3000000.
  The board LED is off and Ethernet has no link, so Linux may have stopped there. Not proven.

## Radxa's Linux stops at the power chip (same day)
Boot with `keep_bootcon ignore_loglevel initcall_debug initcall_blacklist=sunxi_uart_init` (`trace2.py`, log
`radxa-r7-nopcie-initcalls.txt`). The last readable line, at 3.77 s, is `AXP20x variant AXP2202 found`. Then only noise, and
the board LED is off (seen by the owner on the earlier boot).

- The next thing Radxa's driver does (`axp2202_dts_parse()`) is write the AXP717 power-off settings. One of them is
  register 0x22 bit 3: power off when an LDO is over current (AXP717 datasheet: typical 500 mA for ALDO/BLDO/CLDO).
- Suspected, not proven: an LDO is overloaded, so the chip switches the board off. CLDO1 would fit the damage theory.
- Test: `pmic_fault.sh` on the 7.1 card reads the over-current flag (register 0x4A bit 6). Read only.

### Result on 7.1: no LDO over current
- `pmic_fault.sh`: flag not set, but this proves nothing. The chip records it only while its interrupt enable is on (datasheet
  6.14), and that is off (0x42 = 0x00). `ldo_oc_flag.sh` turns the bit on for about a second: the flag stays 0. Setting restored.
- So no LDO is over its limit while 7.1 runs idle. The overload idea is weaker; an overload only under Radxa's kernel is not ruled out.
- 7.1 idles at 31 °C and CLDO1 is set to 1.8 V. The chip already powers off on DCDC under/over voltage (0x23 = 0x17).
- Power-off settings under 7.1: 0x22 = 0x16 (over-current power-off is off), 0x27 = 0x04 (restart on PWROK low is off).
  Radxa's driver turns both on. Not tested: which of them, if either, stops the board.

### Power rails: Radxa's U-Boot against 7.1 (chip registers read on the board)
| Rail | Feeds | Radxa | 7.1 |
|---|---|---|---|
| CLDO1 | camera receiver, PCIe | 1.8 V on | 1.8 V on |
| BLDO3 | camera connector | 3.3 V on | 3.3 V, on only while the sensor is powered (0x90 = 0x7e) |
| ALDO1 | not connected (base device tree) | 1.8 V on | off |
| AXP323 ALDO1 | display connector (MIPI DSI) | 1.8 V on | off |
| CLDO3, CLDO4, ALDO3 | IO, Ethernet PHY, USB | 3.3 V on | 3.3 V on |
| BLDO2 | LPDDR4 | 1.8 V on | 1.8 V on |

These are settings, not measured voltages. No difference found on the rails of the camera receiver.

### Sensor error on the later 7.1 boot: no camera was plugged in
`write sensor_oe_enable_regs error` and 0 of 5 retries (`sensor_probe.sh`) are expected: the owner had no camera connected.
Not a fault. It was connected for the capture tests earlier that day (the driver was bound, which needs an I2C answer).
BLDO3 does switch on when the driver powers the sensor.

### Why Radxa's Linux switches the board off: what is known
- The kernel on the card (disassembled) does the same power chip writes as the source: 0x27 bit 3, 0x27 bit 2, 0x25 bit 5, then 0x22 bit 3
  (over-current power-off on). `AXP20X driver loaded` is never printed, so the board dies between `found` and that line.
- The text stops 2 characters before its end. The UART FIFO holds 64 characters, so power was lost about 5 ms after the print.
- No BOOT0 text follows. A PWROK fault would restart the board; over current switches it off. Over current fits best. Not proven.
- `bldo3_oc.sh` on 7.1, no camera plugged in: BLDO3 on 5 times, no over current.
- Not tested: ALDO1 (on in Radxa's U-Boot, off in 7.1), and 0x22 bit 3 / 0x27 bit 3 themselves.

### Found: the LDO over-current shutdown switches the board off
- Same card, one change: `pmu_over_current = <0>` in the power chip node of Radxa's kernel device tree (`no_overcurrent_install.sh`).
  Radxa's driver then leaves 0x22 bit 3 off, as in 7.1.
- Result: `AXP20X driver loaded`, and Linux runs past 25 s (before: power lost at that step). The rail settings were not changed.
- So the AXP717 reports an LDO over current under Radxa's setup. Not known: which LDO. BLDO3 with no camera is fine on 7.1.
- Log: `radxa-r7-no-overcurrent-boot.txt`. Pieces are missing because minicom had the port open too.

### After the shutdown was turned off: Radxa's Linux still does not reach a login
- `mmc0: error -110 whilst initialising SD card`: Linux 5.15 cannot read the card that U-Boot reads. It waits for its root file system.
  Cause unknown. No power trip: messages at 37 s, and the serial line stays quiet instead of noisy.
- `rescue_shell.py` boots the same files to an initramfs shell. The prompt appears, but the shell receives no typing. In Radxa's
  device tree the `uart0` pin list is empty; whether that is why is not known.
- 7.1 against Radxa: 7.1's AXP717 driver never writes 0x22 (the register reads 0x16 on the board, bit 3 off). So 7.1 cannot trip,
  over current or not. Whether 7.1 would trip with the bit on is not tested.

## Result: this A5E has a power fault, 7.1 was hiding it
`oc_shutdown.sh` on 7.1.0, 27 s after boot, idle, no camera: turning on the AXP717 over-current shutdown (0x22 bit 3, the only change)
switched the board off at once. Seen on the serial line and by the owner.

- So an LDO is over current all the time, also without Radxa's software. 7.1 never enables this shutdown, so it kept running.
- LDOs on at that moment (0x90 = 0x3e, 0x91 = 0xdd): ALDO2-4, BLDO1-2, CLDO1, CLDO3, CLDO4, CPUSLDO. The fault is on one or more of
  these. ALDO1 and BLDO3 were off, so they are not needed for the trip.
- CLDO1 is the first suspect (3.3 V from 2026-08-25 to 2026-12-27; camera receiver and PCIe are on it). Not proven.
- The flag 0x4A bit 6 stayed 0 in `ldo_oc_flag.sh`. That test was not reliable; the shutdown is the valid one.
- Assumption: a healthy A5E does not trip. Radxa's image enables this on every A5E; not checked on a second board.

## The overloaded LDO is CLDO1
`cldo1_oc.sh` on 7.1.0, idle, no camera: CLDO1 switched off (0x91 = 0xdc), then the over-current shutdown on (0x22 = 0x1e):
the board ran the full 10 s. The same shutdown with CLDO1 on (`oc_shutdown.sh`) switched it off at once. One run of each.

- CLDO1 is the rail our overlays set to 3.3 V from 2026-08-25 to 2026-12-27. That this caused the damage is likely, not proven.
- What on the rail draws the current (A527 or another part) is not known.

## Protection added to the 7.1 tree
Kernel branch `a5e-camera-7.1`: AXP717 driver support for `regulator-over-current-protection`, set on the 9 LDOs the A5E uses.
`tools/check_rails.py` stops an A5E image without it. Compiled and schema-checked; not yet run on a board.
**An image with this will switch the damaged board off during boot. Use it on a healthy A5E.**
