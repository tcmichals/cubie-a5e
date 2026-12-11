---
trigger: model_decision
description: "A733 USB (DWC3, USB2 PHY, FE1.1S hub) verified hardware facts and bring-up rules for the Cubie A7A."
---
# Allwinner A733 USB Bringup & Hardware Invariants Rule

This rule governs all work on the Allwinner A733 USB subsystem (DWC3, USB 2.0 PHY, and FE1.1S Hub) on the Radxa Cubie A7A.
It prevents regression, eliminates "shotgun debugging", and keeps both AI assistants and human developers anchored to verified hardware invariants.

---

## 0. Strict Architectural Boundary Rule

1. **Driver Changes ONLY for A733**:
   - C code modifications are strictly permitted ONLY in the Allwinner A733 PHY driver:
     `drivers/phy/allwinner/phy-sun60i-usb2.c`
   - **FORBIDDEN**: Do NOT propose changes, quirks, or patches to core generic subsystems (`drivers/usb/dwc3/`, `drivers/usb/host/xhci*`, `drivers/usb/core/`). Upstream maintainers will reject architecture-specific hacks in core generic USB code.
2. **Device Tree Modifications ONLY for Cubie A7A**:
   - All board-specific wiring, pinmux, GPIO regulators, bleed-off timings, power domains, and transceiver tuning parameters MUST be configured cleanly in Devicetree:
     `arch/arm64/boot/dts/allwinner/sun60i-a733-cubie-a7a.dts`


---

## 1. Absolute Hardware Invariants (NEVER VIOLATE)

Any proposal, patch, or commit that violates these invariants is **automatically rejected**:

1. **Steady VBUS & Downstream Wi-Fi Regulators (Verified 2026-10-03, `e76f22783782`)**:
   - `reg_usb1_vbus` (`PM5`), `reg_wifi_power_en` (`PM0`), and `reg_wifi_chip_en` (`PM1`) MUST stay `regulator-always-on; regulator-boot-on;` in DTS, with a single `regulator_enable()` in `phy-sun60i-usb2.c`.
   - **FORBIDDEN**: Do NOT bounce `reg_usb1_vbus` (`enable -> disable -> enable`) during PHY init. The FE1.1S hub (`U6`) resets on `VBUSM` dips, so bouncing 5V during probe causes brownout disconnects, and leaving `PM0`/`PM1` off causes AIC8800 ESD back-feeding into Hub Port 4.

2. **PHY Control Register (`PHY_USB2_PHYCTL`, 0x10)**:
   - MUST use **read-modify-write ONLY**: setting `OTGDISABLE` (`bit 10`) and `VBUSVLDEXT` (`bit 5`), and clearing `SIDDQ` (`bit 3`) and `bit 9`.
   - **FORBIDDEN**: Never write raw literal `0x000e2434` or OR `0x000e2434`. This clobbers factory wafer analog calibration trim (bits [1:0] `VATESTENB`) programmed by eFuse/BROM, destroying transceiver eye margins.
   - **FORBIDDEN**: Never pulse `PHYCTL_RESET` (bit 0) while UTMI clocks are running.

3. **SYSCFG Resistor Calibration (`0x03000160` / `0x03000168`) & DCAP 24M**:
   - Must match the verified golden state (`e76f22783782`): `RESCAL_CTRL` (`0x160`) = `0x00c83532` (`CAL_EN` bit 0 clear), `RES1_CTRL` (`0x168`) = `0x00c80000`, and DCAP 24 MHz (`0x02003a00` bit 3) enabled.
   - **FORBIDDEN**: Never leave `CAL_EN` (`bit 0`) asserted. Continuous calibration modulates the 45-ohm termination resistors during active packet transfers, causing CRC and packet framing errors.

4. **DWC3 Host-Mode Settings**:
   - `maximum-speed = "high-speed"` in DTS (A7A has no SuperSpeed PIPE3 clock; `"super-speed-plus"` causes a 13.6 s xHCI `-110` timeout).
   - `GUSB2PHYCFG0 USBTRDTIM = 9` and `PHYTUNE = 0x143338d6` (verified 480 Mbps HS enumeration).
   - **FORBIDDEN**: Never add speculative parkmode or LPM quirks without documented hardware errata justification. Note: check upstream `linux-sunxi` `sun60i-a733` USB/combophy patches before changing local glue.

---

## 2. Single-Variable Scientific Debugging Protocol

1. **One Hypothesis, One Variable Per Commit**:
   - Every commit or patch must touch **exactly ONE variable** (e.g. test squelch threshold `PHYTUNE = 0x143338D0` vs `0x143338D6`).
   - Commits modifying multiple domains (e.g., regulator + DWC3 quirk + PHYCTL reset + resistor cal) are strictly prohibited.
2. **Lean Verification Log**:
   - Do NOT paste entire 500-line minicom dmesg logs into conversations.
   - Paste ONLY the 10 lines containing `usb 1-1:` and any driver error returns.
3. **Verify State Before Modifying**:
   - Before proposing code changes, cross-reference against:
     - `cubie-a5e/docs/platforms/CUBIE_A7A_DEBUG_LOG.md`
     - `cubie-a5e/docs/platforms/ALLWINNER_A733_USB_DWC3_INTEGRATION_GUIDE.md` (the one USB guide; old audit bundle: `logs/a7a-usb-audit-bundle-20261001/`)
     - Vendor reference: `A7A_kernel/linux-a733/bsp/drivers/usb/dwc3/phy-sunxi-plat.c`
