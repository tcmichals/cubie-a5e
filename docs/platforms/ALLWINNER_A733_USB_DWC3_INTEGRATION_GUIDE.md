# Allwinner A733 USB Guide (Radxa Cubie A7A / A7Z): topology, power, PHY, DWC3 and FE1.1S hub

The **one** A733 USB document (2026-12-11). Merged here: `ALLWINNER_A733_USB_TOPOLOGY.md`, `CUBIE_A7A_USB_POWER_SCHEMATIC_REFERENCE.md`; the Gemini audit prompt bundle moved to `logs/a7a-usb-audit-bundle-20261001/`. Hard rules for changing USB code: [.agents/rules/usb-hardware-bringup.md](../../.agents/rules/usb-hardware-bringup.md). Dated history: [CUBIE_A7A_DEBUG_LOG.md](CUBIE_A7A_DEBUG_LOG.md). Tasks: [TODO.md](../../TODO.md) Part II.

> [!WARNING]
> Current tree vs. this guide (checked 2026-12-11, `linux-cubie` `a7a_remoteproc_camera_usb`, `sun60i-a733-cubie-a7a.dts`): `reg_usb1_vbus` **still has** `regulator-always-on` / `regulator-boot-on` and no `off-on-delay-us` / `startup-delay-us`, so §7.1 and invariant 1 of the USB rule are not yet in the DTS. The DWC3 core change in §7.4 conflicts with the rule's ban on `drivers/usb/dwc3/` changes; it is the debug finding, not the upstream plan.

---

## 1. Topology (schematic V1.10, checked against the mainline DTS)

Which controller feeds what, from the DTS: the hub is behind `dwc3` + `u2phy` with `vbus-supply = <&reg_usb1_vbus>` (PM5); `ehci0/1` + `usbphy` use `reg_usb0_vbus` (PL2). The older schematic note that put the hub behind EHCI1 was wrong and was dropped.

```mermaid
graph TD
    subgraph SoC["Allwinner A733 SoC"]
        DWC3["USB2 / DWC3 Controller<br/>Base: 0x06A00000<br/>PHY: 0x06B00000 (Tuning 0x143338D6)"]
        EHCI1["USB1 Host Controller<br/>Base: 0x04200000 (EHCI1 / OHCI1)<br/>PHY: phy@4100400 (PHY 1)"]
        EHCI0["USB0 Host Controller<br/>Base: 0x04101000 (EHCI0 / OHCI0)<br/>PHY: phy@4100400 (PHY 0)"]
        PM5["GPIO PM5<br/>Net: USB_HOST_EN"]
        PL2["GPIO PL2<br/>Net: USB0-DRVVBUS"]
        PM0["GPIO PM0<br/>Net: USB_WIFI_PWR"]
        PM1["GPIO PM1<br/>Net: WL-REG-ON"]
    end

    subgraph PowerRegulators["Power Switches & PMIC"]
        U5["U5 Power Switch (SGM2576)<br/>Feeds Hub VBUS (VCC5V0_USB20)"]
        U2["U2 Power Switch (SGM2576)<br/>Feeds Type-A 5V (VCC5V0_USB30_OTG)"]
        Q8["Q8 P-MOSFET Switch<br/>Feeds Wi-Fi 3.3V (WIFI_3V3)"]
    end

    subgraph Peripherals["Physical Ports & Onboard Chips"]
        U6["U6: FE1.1S 4-Port USB 2.0 Hub<br/>Reset: Analog RC delay (R60/C155, ~1ms)<br/>No SoC Reset GPIO!"]
        U3["U3: AIC8800 Wi-Fi 6 Module<br/>Physically connected to Hub Port 4!"]
        PortBottom["Bottom Type-A USB 2.0 Pins"]
        PortTypeC["Type-C Connector J16"]
    end

    PM5 -->|Active High| U5
    U5 -->|5V VBUS| U6
    DWC3 -->|USB2-DP / USB2-DM| U6
    U6 -->|Port 4 (USB4_DP/DM)| U3

    PM0 -->|Active High| Q8
    Q8 -->|3.3V Power| U3
    PM1 -->|Chip Enable| U3

    PL2 -->|Active High| U2
    U2 -->|5V VBUS| PortBottom
    EHCI1 -->|USB1-DP / USB1-DM| PortBottom

    EHCI0 -->|USB0-DP / USB0-DM| PortTypeC
```

---

### The three USB paths

#### Path 1: USB2 / DWC3 Controller (`0x06A00000`) -> FE1.1S Hub (`U6`) -> AIC8800 (`U3`)
- **Controller**: Synopsys DWC3 USB controller paired with Allwinner H6/A733 glue (`allwinner,sun50i-h6-dwc3`).
- **Power Domain**: `power-domains = <&pck600 PD_USB2>;` (Domain 8 in `sun55i-pck600.c`).
- **Downstream Hub Power**: Power switch `U5` (SGM2576) is gated by **`PM5` (`USB_HOST_EN`)**. Must be `regulator-always-on; regulator-boot-on;` in DT.
- **FE1.1S Reset**: Pin 16 `XRSTJ` is strictly an RC circuit (`R60` 10k to 3.3V, `C155` 100nF to GND). It has **NO SoC GPIO reset line**.
- **AIC8800 Wi-Fi 6 (`U3`)**:
  - Connected via **USB 2.0** on Hub downstream Port 4 (`USB4_DP` / `USB4_DM`), **NOT SDIO** and **NOT PCIe**.
  - Power: Switched 3.3V from `PM0` (`USB_WIFI_PWR`).
  - Enable: Direct 3.3V chip enable from `PM1` (`WL-REG-ON`).
  - Kernel package: `BR2_PACKAGE_AIC8800_DRIVER_USB=y`.

#### Path 2: USB1 Host Controller (`0x04200000`) -> Bottom Type-A Port USB 2.0 Lines
- **Controller**: `allwinner,sun50i-h616-ehci` / `ohci` + `usbphy 1`.
- **VBUS Power**: Switched by `U2` (SGM2576), gated by **`PL2` (`USB0-DRVVBUS`)**.
- **CCU Clocks**: Register `0x130C` requires gating both OHCI (bit 0) and EHCI DMA engine (bit 4): `BIT(4) | BIT(0)`.

#### Path 3: USB0 Host Controller (`0x04101000`) -> Type-C Port J16
- **Controller**: `allwinner,sun50i-h616-ehci` / `ohci` + `usbphy 0`.
- **PHY Configuration**: `usbphy: phy@4100400` requires explicit `dr_mode = "host";`. Without this or an ID-detect pin, `phy-sun4i-usb.c` defaults to peripheral mode, disables PHY passby, and reroutes away from EHCI/OHCI to a dummy MUSB core.

---

Open point: which of EHCI0/EHCI1 goes to the bottom Type-A and which to the Type-C `J16` is not confirmed (the two merged notes disagreed; both share `reg_usb0_vbus` in the DTS). Confirm with `lsusb -t` and a device in each port.

Hub downstream ports: 1 = top Type-A (`CON1`), 2 and 3 = internal header `J4` (`USB2D0_2`), 4 = AIC8800 Wi-Fi module `U3`.

---

## 2. Power rails

### 2.1 5V System Rail (`VCC5V0_SYS`)
- **Source**: Type-C Power Input (`J16`) via Ferrite Bead `FB2` (60R 5A).
- **Physical Verification**: Measured at **5.24V** on 40-pin header Pins 2 and 4 (Pin 6 is GND).
- **Supplies**:
  - `U2` Pin 5 (`IN`) -> SGM2576 Power Switch for Bottom Type-A port (`VCC5V0_USB30_OTG`).
  - `U5` Pin 5 (`IN`) -> SGM2576 Power Switch for Top Type-A port & FE1.1S Hub (`VCC5V0_USB20`).
  - `AXP PMIC` DCIN pins.

### 2.2 GPIO Bank Power (`VCC-PL` / `VCC-PM`)
- **Bank PL (pins PL0 - PL12)** and **Bank PM (pins PM0 - PM9)** require an external 3.3V I/O supply rail:
  - `VCC-PL` (ball `1M23`) is supplied by **`ALDO1` (3.3V)** from the **AXP PMIC**.
  - `VCC-PM` (ball `1P22`) is tied to `VCC-PL` via 0-ohm resistor `RA13`.
- **Significance**: If `ALDO1` is not enabled by the PMIC driver, GPIO outputs (`PL2`, `PM0`, `PM1`, `PM5`) cannot source 3.3V to enable `U2`, `U5`, or Wi-Fi FET `Q8`.

### 2.3 Wi-Fi Module Power (`U3` AIC8800)
- `VBAT` (pin 11): 3.3V supplied by `WIFI_3V3` via P-channel MOSFET `Q8` (WPM2015).
- `Q8` gate is pulled up to `VCC-WIFI` and pulled down by NPN transistor `Q9` driven by `PM0` (`USB_WIFI_PWR`).
- `CHIP_EN` (pin 18): Driven by `PM1` (`WL-REG-ON`).

---

### 2.4 Dual PMIC Subsystem on `R_I2C0` (`0x07083000`)

The board uses two PMICs connected to `R_I2C0` (SoC pins `PL0` / `PL1`):
1. **AXP515 (`0x34`)**:
   - Manages Type-C port, CC logic, and USB Power Delivery (`drivevbus`).
   - Register `0x11` (`AXP515_RBFET_SET`): Bit 6 enables `drivevbus`.
2. **AXP8191 (`0x36`)**:
   - Multi-channel DC-DC and LDO system PMIC.
   - Register `0x20` (`AXP8191_LDO_POWER_ON_OFF_CTL1`): Bit 0 enables `ALDO1` (3.3V for `VCC-PL`/`VCC-PM`).
   - Register `0x24` (`AXP8191_ALDO1OUT_VOL`): Sets `ALDO1` voltage level.

R_CCU TWI enable sequence (manual bring-up):
```bash
# Enable R_TWI0 clock (bit 0) and deassert reset (bit 16) in R_CCU (0x0701019c):
devmem 0x0701019c 32 0x00010001

# Enable TWI controller (bit 6 = BUS_EN in 0x0708300c):
devmem 0x0708300c 32 0x00000040
```

---

## 3. CCU clock and reset registers (EHCI/OHCI side)

| Register Name | Physical Addr | CCU Offset | Config Value | Description |
|:---|:---|:---|:---|:---|
| `USB_SYS_AHB_GATE` | `0x020025a4` | `0x05a4` | `0x00000001` | Bit 0: Master AHB Clock Gate for USB subsystem |
| `RES_DCAP_24M_CLK` | `0x02003a00` | `0x1a00` | `0x00000008` | Bit 3: 24 MHz Reference for PHY Resistance Calibration |
| `USB_REF_MSI_LITE` | `0x02003340` | `0x1340` | `0x80010001` | Bit 31: USB_REF (24M), Bit 16: MSI_LITE2 reset, Bit 0: MSI_LITE2 clk |
| `USB0_PHY_CFG` | `0x02003300` | `0x1300` | `0xc0000000` | Bit 31: PHY0 24M Clock Gate, Bit 30: PHY0 Reset Deassert |
| `USB0_HCI_CFG` | `0x02003304` | `0x1304` | `0x00110011` | Bits 20, 16: EHCI0/OHCI0 Resets, Bits 4, 0: EHCI0/OHCI0 Bus Clocks |
| `USB1_PHY_CFG` | `0x02003308` | `0x1308` | `0xc0000000` | Bit 31: PHY1 24M Clock Gate, Bit 30: PHY1 Reset Deassert |
| `USB1_HCI_CFG` | `0x0200330c` | `0x130c` | `0x00110011` | Bits 20, 16: EHCI1/OHCI1 Resets, Bits 4, 0: EHCI1/OHCI1 Bus Clocks |

---


> [!NOTE]
> These `devmem` values were early manual probes. For the DWC3 PHY the driver sequence in §7.3 (and the USB rule, invariant 3: `RESCAL_CTRL` bit 10 set, `CAL_EN` clear) is authoritative.

### 3.1 Manual PHY bring-up pokes (EHCI/OHCI PHYs)

#### SYSCFG 200-Ohm Resistor Calibration
Allwinner A733 requires initial resistor calibration in the SYSCFG register block (`0x03000000`):
```bash
devmem 0x03000160 32 0x00000030  # RESCAL Calibration Control
devmem 0x03000164 32 0x00000000  # RES0 Trim Offset
```

#### PHY PMU Passby & SIDDQ Power-Down Clear
```bash
# Clear SIDDQ power-down bit on PHY0 and PHY1:
devmem 0x04101810 32 0x00000000
devmem 0x04200810 32 0x00000000

# Enable ULPI bypass & AHB burst flags on PHY0 and PHY1 PMUs:
devmem 0x04101800 32 0x0000cf01
devmem 0x04200800 32 0x0000cf01
```

---

---

## 4. Kernel configuration

| Config Symbol | Required Value | Purpose |
| :--- | :--- | :--- |
| `CONFIG_SUN55I_PCK600` | `=y` (Built-in) | **Mandatory**. PCK-600 power domain driver. If `=m` or missing, `usb_dwc3` probe defers forever (`-EPROBE_DEFER`). |
| `CONFIG_USB_DWC3_OF_SIMPLE` | `=y` (Built-in) | **Mandatory**. Matches `allwinner,sun50i-h6-dwc3` wrapper to spawn `snps,dwc3` core. |
| `CONFIG_USB_DWC3_HOST` | `=y` | Forces DWC3 host mode operation. |
| `CONFIG_PHY_SUN4I_USB` | `=y` | Drives `usbphy: phy@4100400` (PHY0 and PHY1). |
| `CONFIG_USB_EHCI_HCD` & `CONFIG_USB_EHCI_PLATFORM` | `=y` | Host 0 and Host 1 USB 2.0 high-speed controller. |
| `CONFIG_USB_OHCI_HCD` & `CONFIG_USB_OHCI_PLATFORM` | `=y` | Host 0 and Host 1 USB 1.1 full/low-speed companion controller. |
| `CONFIG_AIC8800_USB_SUPPORT` | `=m` or Buildroot package | Kernel module for AIC8800 Wi-Fi 6 on hub port 4. |

---

---

## 5. Hub enumeration failure (`-71`): root causes

Under mainline Linux 7.1, the Allwinner A733 Synopsys DWC3 USB 2.0 controller on the Radxa Cubie A7A failed to enumerate downstream devices connected to the onboard Genesys Logic FE1.1S USB 2.0 hub (affecting the top USB Type-A port, the internal USB header, and the onboard AIC8800 Wi-Fi 6 module).

Transactions repeatedly stalled during control transfers on Endpoint 0:
```text
usb 1-1: new high-speed USB device number 2 using xhci-hcd
usb 1-1: device descriptor read/64, error -71
usb 1-1: device descriptor read/64, error -71
usb 1-1: device not accepting address 2, error -71
usb usb1-port1: unable to enumerate USB device
```

Comprehensive schematic tracing, register auditing, and vendor BSP cross-referencing identified **three concurrent root causes**:

1. **Regulator Framework State Trap & Missing Capacitor Bleed-Off**:
   - The hub's reset pin (`XRSTJ`) is tied to the permanent 3.3V board rail (`DCDC1`), so it is never reset by toggling power during warm reboots.
   - The hub's reset state machine is triggered **exclusively via its VBUS Monitor input (`VBUSM`, pin 17)**, which samples the switched 5V VBUS rail (`VCC5V0_USB20`) via a $200\,\text{k}\Omega$ voltage divider ($R_{64} = 100\,\text{k}\Omega, R_{65} = 100\,\text{k}\Omega$).
   - The Device Tree originally declared `reg_usb1_vbus` with `regulator-always-on; regulator-boot-on;`. This explicitly forbade the Linux regulator core from driving `PM5` (`USB_HOST_EN`) low.
   - If U-Boot left `PM5` high, `VCC5V0_USB20` never saw $0\text{ V}$. Furthermore, the $20\,\mu\text{F}$ capacitor bank ($C_{151} + C_{153}$) sustained charge above the FE1.1S brown-out detection threshold ($\sim 2.7\text{ V}$), locking the hub's internal Serial Interface Engine (SIE) into an indeterminate state inherited from the bootloader.

2. **Analog Wafer Trim Overwrite**:
   - The initial mainline PHY driver overwrote `PHY_USB2_PHYCTL` (`0x10`) with a raw literal (`0x000e2434`). This destroyed factory wafer calibration flags (such as `VATESTENB`, bits [1:0]) initialized by eFuse/BROM, degrading transmitter eye margins.

3. **UTMI Clock Domain Phase Misalignment**:
   - The DWC3 IP core operates on an external 60 MHz UTMI clock (`CLK_USB2_U2_REF` / CCU `0x1360`). Following PHY initialization or clock changes, the Synopsys DWC3 UTMI elastic FIFO requires a soft reset pulse (`DWC3_GUSB2PHYCFG_PHYSOFTRST`) to phase-align internal clock domains. Without this pulse in host mode, UTMI packet transactions corrupted with `EPROTO` (-71).


---

## 6. Hub and Wi-Fi schematic detail

```
                            ┌────────────────────────────────────────────────────────┐
                            │                  Allwinner A733 SoC                    │
                            │                                                        │
                            │   Synopsys DWC3 (0x06A00000)                           │
                            │        │                                               │
                            │      Sun60i USB 2.0 PHY (0x06B00000)                   │
                            │        │  (USB2-DP / USB2-DM)                          │
                            │        │  (SoC balls C36 / B37)                        │
                            └────────┼───────────────────────────────────────────────┘
                                     │
                                     │ Upstream DPU/DMU (via 0R resistors R53/R69)
                                     ▼
                    ┌─────────────────────────────────┐
                    │  Genesys Logic FE1.1S Hub (U6)  │
                    │                                 │
   DCDC1 (3.3V) ───►│ VDD (pin 5)                     │
  (via 0R R58)      │ XRSTJ (pin 16, 10k/100nF RC)    │
                    │                                 │
 PM5 (USB_HOST_EN) ─►[U5: SGM2576] ──► VBUSM (pin 17) │ (via R64/R65 100k/100k divider)
                    │   VOUT (5V)     │               │
                    │   +20uF bank    │               │
                    └────────┬────────┴───────────────┘
                             │
            ┌────────────────┼────────────────┐
            ▼                ▼                ▼
     Downstream Port 1  Downstream Port 2  Downstream Port 4
     Top USB 2.0 Port   Internal Header    AIC8800 Wi-Fi 6
     (CON1)             (J4)               Module (U3)
```

### Component Details
* **Power Switch `U5`**: SGMICRO SGM2576 single-channel power switch.
  * Enable Pin `EN` (pin 4): Driven by SoC `PM5` (`USB_HOST_EN`). Active-high.
  * **Automatic Output Discharge**: Features an integrated $\sim 100\,\Omega$ discharge N-MOSFET on `VOUT` when `EN` is driven low.
* **Capacitor Bank**: $C_{151}$ ($10\,\mu\text{F}$) + $C_{153}$ ($10\,\mu\text{F}$) = $20\,\mu\text{F}$ directly on `VCC5V0_USB20`.
* **Discharge Duration**:
  * SGM2576 internal FET: $\tau = 100\,\Omega \times 20\,\mu\text{F} = 2.0\text{ ms}$ (drained to $< 10\text{ mV}$ in $\sim 10\text{ ms}$).
  * Secondary divider bleed: $R_{64} + R_{65} = 200\,\text{k}\Omega$.
  * Device Tree specification `off-on-delay-us = <200000>` (200 ms) guarantees a full bleed-off margin regardless of component tolerances or board revisions.

### AIC8800 Wi-Fi 6 Module (`U3` FCU760K) Schematic Netlist
* **USB Interface Routing**:
  * `U3` Pin 13 (`USB_DP`): Wired to `USB4_DP` $\rightarrow$ `U6` (FE1.1S hub downstream port 4, pin 26).
  * `U3` Pin 12 (`USB_DM`): Wired to `USB4_DM` $\rightarrow$ `U6` (FE1.1S hub downstream port 4, pin 25).
  * Operating Speed: USB 2.0 High-Speed (480 Mbps).
  * Device Identity: Vendor ID `0xA69C`, Product ID `0x8800` (or `0x8D80`/`0x8D81`/`0x8D83`).
* **Power Architecture & Gating**:
  * `VBAT` (Pin 11): Powered by `WIFI_3V3`, filtered by capacitor bank $C_{103}$ ($100\text{ nF}$) + $C_{104}$ ($10\,\mu\text{F}$) + $C_{101}$ ($22\,\mu\text{F}$).
  * High-Side Power Switch `Q8` (WPM2015 P-channel MOSFET): Switches `VCC-WIFI` to `WIFI_3V3`.
  * Gate Control: `Q8` gate is pulled up to `VCC-WIFI` via $R_{33}$ ($10\,\text{k}\Omega$) and pulled down by $Q_9$ (MMBT3904 NPN).
  * `Q9` Base: Driven through $R_{41}$ ($10\,\text{k}\Omega$) by SoC GPIO `PM0` (`USB_WIFI_PWR`). Driving `PM0` high turns on $Q_9$, which pulls $Q_8$ gate low and asserts `WIFI_3V3`.
  * Chip Enable: Pin 18 (`CHIP_EN`) driven by SoC GPIO `PM1` (`WL_REG_ON`). Driving `PM1` high takes the AIC8800 out of shutdown.


---

## 7. Mainline implementation

### 7.1 Device Tree Specification (`sun60i-a733-cubie-a7a.dts`)

Hardware electrical timing characteristics are strictly decoupled from C drivers and defined in Device Tree:

```dts
	reg_usb1_vbus: usb1-vbus {
		compatible = "regulator-fixed";
		regulator-name = "usb1-vbus";
		regulator-min-microvolt = <5000000>;
		regulator-max-microvolt = <5000000>;
		gpios = <&r_pio 1 5 GPIO_ACTIVE_HIGH>; /* PM5 (USB_HOST_EN) */
		enable-active-high;

		/* Hardware RC Timing Properties */
		off-on-delay-us = <200000>; /* 200 ms: Bleed 20uF bank below FE1.1S BOR */
		startup-delay-us = <100000>; /* 100 ms: SGM2576 soft-start & 12 MHz crystal lock */

		status = "okay";
	};

	/* DWC3 Sun60i USB 2.0 PHY */
	u2phy: phy@6b00000 {
		compatible = "allwinner,sun60i-a733-usb2-phy";
		reg = <0x06b00000 0x800>;
		power-domains = <&pck600 PD_USB2>;
		vbus-supply = <&reg_usb1_vbus>;
		aw,phy_tune_param = <0x143338d6>;
		#phy-cells = <0>;
		status = "okay";
	};
```

### 7.2 PHY Driver Implementation (`drivers/phy/allwinner/phy-sun60i-usb2.c`)

The driver adheres strictly to the Linux regulator subsystem consumer model:

```c
static int sun60i_usb2_phy_init(struct phy *phy)
{
	struct sun60i_usb2_phy *priv = phy_get_drvdata(phy);
	int ret;

	if (priv->vbus) {
		/*
		 * 1. Increment consumer use_count from 0 to 1.
		 * Synchronizes software tracking with bootloader hardware state.
		 */
		ret = regulator_enable(priv->vbus);
		if (ret)
			return ret;

		/*
		 * 2. Force power cycle to flush the downstream hub state machine.
		 * Because use_count is now 1, this drops use_count to 0 cleanly,
		 * pulls PM5 low, and timestamps rdev->last_off without triggering
		 * kernel warnings about unbalanced disables.
		 */
		regulator_disable(priv->vbus);

		/*
		 * 3. Turn it back on. The Linux regulator core automatically
		 * checks rdev->last_off and sleeps for `off-on-delay-us` (200ms)
		 * via fsleep() before asserting PM5, then sleeps for
		 * `startup-delay-us` (100ms) before returning.
		 */
		ret = regulator_enable(priv->vbus);
		if (ret)
			return ret;
	}

	sun60i_usb2_phy_hw_init(priv);
	return 0;
}
```

### 7.3 Analog Silicon Calibration Preservation

To prevent wiping out factory eFuse wafer calibration:

```c
static void sun60i_usb2_phy_hw_init(struct sun60i_usb2_phy *priv)
{
	void __iomem *subsys_bgr;
	u32 val;

	/*
	 * Enable ACLK/HCLK and deassert PHY reset in SerDes top bridge.
	 * Strictly alters ACLK_EN, HCLK_EN, and USB2P0_PHY_RSTN via read-modify-write
	 * matching vendor combo_usb2_clk_set / combo_usb_clk_set without touching Bit 21.
	 */
	subsys_bgr = ioremap(SERDES_TOP_SUBSYS_BGR, 4);
	if (subsys_bgr) {
		val = readl(subsys_bgr);
		val |= BIT(17) | BIT(16) | BIT(4);
		writel(val, subsys_bgr);
		iounmap(subsys_bgr);
	}

	/* Configure 200-ohm calibration trim in SYSCFG (0x03000000) */
	{
		void __iomem *syscfg = ioremap(0x03000160, 0x10);

		if (syscfg) {
			/* RESCAL_CTRL (0x160): select PCIE_USB 200 ohm trim, clear CAL_EN */
			val = readl(syscfg + 0x00);
			val &= ~BIT(0);
			val |= BIT(10);
			writel(val, syscfg + 0x00);

			/* RES1_CTRL (0x168): clear manual trim bits [15:8] for auto-calibration */
			val = readl(syscfg + 0x08);
			val &= ~GENMASK(15, 8);
			writel(val, syscfg + 0x08);

			iounmap(syscfg);
		}
	}

	/* Force ID low and VBUS valid in ISCR to guarantee host mode */
	writel(0x0000b000, priv->base + PHY_USB2_ISCR);

	/*
	 * Clear SIDDQ (bit 3) and set OTGDISABLE (bit 10) | VBUSVLDEXT (bit 5) in PHYCTL
	 * using read-modify-write to preserve factory analog calibration trim.
	 */
	val = readl(priv->base + PHY_USB2_PHYCTL);
	val |= BIT(10) | BIT(5);
	val &= ~BIT(3);
	writel(val, priv->base + PHY_USB2_PHYCTL);

	/* Apply analog tuning (squelch threshold, pre-emphasis, DCAP) */
	writel(priv->tune_param, priv->base + PHY_USB2_PHYTUNE);
}
```

### 7.4 DWC3 Host-Mode UTMI Soft Reset (`drivers/usb/dwc3/core.c`)

```diff
--- a/drivers/usb/dwc3/core.c
+++ b/drivers/usb/dwc3/core.c
@@ -329,8 +329,22 @@ int dwc3_core_soft_reset(struct dwc3 *dwc)
 	 * XHCI driver will reset the host block. If dwc3 was configured for
 	 * host-only mode, then we can return early.
 	 */
-	if (dwc->current_dr_role == DWC3_GCTL_PRTCAP_HOST)
+	if (dwc->current_dr_role == DWC3_GCTL_PRTCAP_HOST ||
+	    dwc->dr_mode == USB_DR_MODE_HOST) {
+		u32 usb2_port;
+
+		usb2_port = dwc3_readl(dwc, DWC3_GUSB2PHYCFG(0));
+		usb2_port |= DWC3_GUSB2PHYCFG_PHYSOFTRST;
+		dwc3_writel(dwc, DWC3_GUSB2PHYCFG(0), usb2_port);
+
+		usleep_range(1000, 2000);
+
+		usb2_port &= ~DWC3_GUSB2PHYCFG_PHYSOFTRST;
+		dwc3_writel(dwc, DWC3_GUSB2PHYCFG(0), usb2_port);
+
+		msleep(50);
 		return 0;
+	}
```

---

## 8. Upstream patch plan

For submission to `linux-sunxi@lists.linux.dev` and `linux-usb@vger.kernel.org`:

1. **Patch 1**: `phy: allwinner: sun60i-usb2: add VBUS regulator power-cycle sequencing`
   - Implement `vbus` regulator support.
   - Synchronize consumer use count with bootloader state and trigger cold reset.
   - Preserves wafer analog calibration via read-modify-write.
2. **Patch 2**: `arm64: dts: allwinner: sun60i-a733-cubie-a7a: bind vbus-supply to u2phy with discharge delays`
   - Add `off-on-delay-us = <200000>` and `startup-delay-us = <100000>` to `reg_usb1_vbus`.
   - Remove `regulator-always-on` and `regulator-boot-on`.
   - Attach `vbus-supply = <&reg_usb1_vbus>;` to `u2phy`.
3. **Patch 3**: `usb: dwc3: core: pulse PHYSOFTRST during host-mode core soft reset`
   - Ensures UTMI clock phase lock with external 60 MHz clock generators during host probe.

Patch 3 must be dropped or replaced with a PHY-driver-only equivalent before sending (USB rule §0).
