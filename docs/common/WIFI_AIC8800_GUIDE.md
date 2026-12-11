# Common Subsystem Guide: AIC8800 Wi-Fi 6 & Bluetooth (SDIO & USB)

The **one** AIC8800 wireless guide (2026-12-11). Merged here: `WirelessHowTo.md`, `AIC8800_Porting_Action_Plan.md`, `COVER_LETTER_AND_SUBMISSION_GUIDE.md`, and `armbian_pr_guide.md`. The dated porting log (`AIC8800_Porting_Notes.md`, 2026-10-31) moved to `logs/aic8800-porting-notes-20261031/`. For A733 USB hub and power rails see [ALLWINNER_A733_USB_DWC3_INTEGRATION_GUIDE.md](../platforms/ALLWINNER_A733_USB_DWC3_INTEGRATION_GUIDE.md). Tasks: [TODO.md](../../TODO.md).

---

## 1. Subsystem Architecture & Hardware Wiring

The AIC8800D80 Wi-Fi 6 / Bluetooth 5.2 chipset is used across both boards over different physical buses:

| Hardware Target | Host SoC | Physical Bus | Kernel Driver Modules | Device ID / Interface |
| :--- | :--- | :--- | :--- | :--- |
| **Radxa Cubie A5E** | Allwinner A527 / T527 (`sun55i`) | **SDIO 3.0** (4-bit, 50 MHz) | `aic8800_bsp.ko` + `aic8800_fdrv.ko` | `mmc1:390b:1` / `wlan0` |
| **Radxa Cubie A7A / A7Z** | Allwinner A733 (`sun60iw2`) | **USB 2.0 High-Speed** (FE1.1S Hub Port 4) | `aic_load_fw.ko` (BootROM) + `aic8800_fdrv.ko` | `0xA69C:0x8D80` / `wlan0` |

### 1.1 Radxa Cubie A5E (SDIO Transport)
- **SDIO Interface**: `mmc1`, `bus-width = <4>`, `non-removable` (`mmc1:390b:1`).
- **Power (VCC)**: `3v3-wifi` regulator enabled via `PIO 0 7` (`vmmc-supply`).
- **I/O Power (VCC-IO)**: Internal `reg_bldo1` (`vcc-pg-iowifi`, `vqmmc-supply`).
- **Reset Sequence**: `mmc-pwrseq-simple` driving `PIO 1 1` low.
- **Interrupts**: Host wake-up interrupt on `PIO 1 0` (active low, OOB IRQ 180).
- **Silicon ID**: Chip ID register `0x40500000` reads `0xfb078820` (`chip_id = 0x07` `PRODUCT_ID_AIC8800D80`, `chip_sub_id = 0x02` U02 silicon, firmware version `06090101`).

### 1.2 Radxa Cubie A7A / A7Z & External Dongles (USB Transport)
On the A7A/A7Z, the onboard AIC8800 module (`U3`) is wired to Downstream Port 4 of the FE1.1S USB 2.0 hub behind DWC3 (see [ALLWINNER_A733_USB_DWC3_INTEGRATION_GUIDE.md](../platforms/ALLWINNER_A733_USB_DWC3_INTEGRATION_GUIDE.md) for `PM0`/`PM1` power gating).

Across onboard modules and consumer USB dongles, AIC8800 devices use Vendor ID `0xA69C`:

| State / Hardware | USB VID:PID | Description | Driver Handling |
| :--- | :--- | :--- | :--- |
| **ZeroCD (Consumer Dongles)** | `1111:1111` | Initial fake CD-ROM mass storage mode | Requires 16-byte SCSI CDB mode-switch (`FD 00 00 ... 00 F2`) |
| **BootROM Mode** | `A69C:8D80` | AIC8800D80 BootROM stage | Firmware upload via `aic_load_fw.ko` / USB control transfers |
| **A7A / Standard Wi-Fi** | `A69C:8800` | AIC8800DC / 8800 USB Wi-Fi | Matched in `aicwf_usb_id_table` (`chipid = AIC8801`) |
| **A7A / Standard Combo** | `A69C:8801` | AIC8800DC / 8801 USB Wi-Fi + BT | Matched in `aicwf_usb_id_table` (`chipid = AIC8801`) |
| **D80 Combo (BW22, AX900)** | `A69C:8D81` | AIC8800D80 Wi-Fi 6 + BT 5.4 | Matched in `aicwf_usb_id_table` (`chipid = AIC8800D80`) |
| **D80 Wi-Fi Only** | `A69C:8D83` | AIC8800D80 Wi-Fi 6 Only | Matched in `aicwf_usb_id_table` (`chipid = AIC8800D80`) |

For consumer dongles stuck in `1111:1111` storage mode, issue the 16-byte SCSI CDB `FD 00 00 00 00 00 00 00 00 00 00 00 00 00 00 F2` to re-enumerate into `A69C:8D80` / `A69C:8D81`. For Bluetooth on USB combo devices (`A69C:8D81`, interface `0xE0`), blacklist standard `btusb` so `aic_btusb` can claim the interface without `-110` timeouts.

---

## 2. Unified Driver Design (`aic8800-rfcv3`) & Buildroot Packages

> **Single driver tree (updated 2026-11-15).** `aic8800-rfcv3/` is the sole AIC8800 driver in-tree, built by `project-cubie-a5e/package/aic8800-driver/aic8800-driver.mk` for both Cubie A5E (SDIO) and Cubie A7A/A7Z (USB, silicon-verified 2026-11-15; BootROM `a69c:8d80` firmware loading uses `aic_load_fw.ko` from `aic8800-firmware`). The older `aic8800-upstream/` tree was retired and removed.

1. **Transport Abstraction Layer**:
   - `aicwf_sdio.c` / `aicwf_sdiov3.c`: SDIO block transfers, CCCR interrupt enable, V3 sleep/wakeup registers, and `aic8800_bsp` registration.
   - `aicwf_usb.c` / `usb_host.c`: `usbcore` registration, asynchronous URB anchors, dynamic `skb` allocation, and vendor control pipe transactions.
2. **Bus-Agnostic Core MAC & Management**:
   - `rwnx_platform.c`: `rwnx_platform_get_dev()` and `rwnx_platform_get_hw()` allow `rwnx_tx.c`, `rwnx_main.c`, and `rwnx_rx.c` to run identically on SDIO and USB.
3. **Buildroot Configuration**:
   - **A5E** (`bld.a5e`): `CONFIG_SDIO_SUPPORT=y` builds `aic8800_bsp.ko` and `aic8800_fdrv.ko`.
   - **A7A / A7Z** (`bld.a7a`): `CONFIG_USB_SUPPORT=y` builds `aic8800_fdrv.ko` (paired with `aic_load_fw.ko` from `aic8800-firmware` for BootROM `a69c:8d80`).
   - Required user-space/firmware packages in the board defconfigs: `BR2_PACKAGE_LINUX_FIRMWARE=y`, `BR2_PACKAGE_WIRELESS_REGDB=y`, `BR2_PACKAGE_WPA_SUPPLICANT=y`, `BR2_PACKAGE_IW=y`, `BR2_PACKAGE_WIRELESS_TOOLS=y`, `aic8800-driver`, `aic8800-firmware`.
   - Boot init script in rootfs overlay: `/etc/init.d/S40network-wifi` (`modprobe aic8800_fdrv`, `wpa_supplicant -B -i wlan0 -c /etc/wpa_supplicant.conf`, `udhcpc -b -i wlan0 -R`).

---

## 3. Firmware Upload Stages & V3 SDIO Register Flow

```text
   ┌──────────────────────────────────────────────────────────┐
   │ 1. Read Chip Info / IPC Register (0x40500000)             │
   │    • Identify PRODUCT_ID_AIC8800D80 (0xfb078820)         │
   └─────────────────────────────┬────────────────────────────┘
                                 │
                                 ▼
   ┌──────────────────────────────────────────────────────────┐
   │ 2. Sequential Binary Firmware Upload                      │
   │    • fw_adid_8800d80_u02.bin   (Analog Die ID table)     │
   │    • fw_patch_8800d80_u02.bin  (ROM patch microcode)     │
   │    • fmacfw_8800d80_u02.bin    (FullMAC firmware binary) │
   └─────────────────────────────┬────────────────────────────┘
                                 │
                                 ▼
   ┌──────────────────────────────────────────────────────────┐
   │ 3. Patch Table & FMAC Configuration                      │
   │    • aicwifi_patch_config_8800d80() writes PTCH magic    │
   │    • Load userconfig: /lib/firmware/aic_userconfig.txt   │
   └─────────────────────────────┬────────────────────────────┘
                                 │
                                 ▼
   ┌──────────────────────────────────────────────────────────┐
   │ 4. Start Application & ROM Stack Start                   │
   │    • start_app write to chip -> cmd 123 (MM_SET_STACK)   │
   │    • rwnx_ic_rf_init() -> register wlan0                 │
   └──────────────────────────────────────────────────────────┘
```

### V3 SDIO Hardware Register Rules (AIC8800D80)
- **Wakeup**: Write `0x11` to `wakeup_reg` (`SDIOWIFI_INTR_TO_DEVICE_REG_V3`, offset `0x02`), then poll `sleep_reg` (offset `0x01`) until bit 4 (`val & 0x10`, PMU awake) is set.
- **Flow Control**: V3 flow control is at offset `0x03` (`SDIOWIFI_FLOW_CTRL_Q1_REG_V3`), not the legacy V1/V2 offsets.
- **In-Band Interrupt Enable**: Write `0x07` to SDIO CCCR register `0x04` (`sdio_f0_writeb(func, 0x07, 0x04, &ret)`) to physically enable Master and Function interrupts on the SDIO bus.

---

## 4. Known Pitfalls & Solutions

1. **SDIO V3 Sleep/Wakeup Register Mismatch**:
   - *Issue*: `aicwf_sdio_wakeup()` polled `wakeup_reg` (`0x02`) bit 0 instead of `sleep_reg` (`0x01`) bit 4 (`0x10`), and `aicwf_sdio_sleep_allow()` wrote to `wakeup_reg` instead of `sleep_reg` (`0x10`).
   - *Fix*: Poll `sleep_reg` (`0x01`) for `val & 0x10` (see Patch 4 in `docs/upstream_patches/`).
2. **Out-of-Band (OOB) Interrupt Trap**:
   - *Issue*: Writing `0x00000006` to `0x40504084` rerouted interrupts to an unconnected GPIO pin instead of SDIO DAT1.
   - *Fix*: Disable the `0x40504084` write when `CONFIG_OOB=n`.
3. **SDIO Phase Timing (`sunxi-mmc: data error, sending stop command`)**:
   - *Issue*: Writing IOPAD delay registers (`0xF0`, `0xF8`, `0xF1`) broke hardware timing on standard 25/50 MHz SDR/High-Speed modes on Allwinner `sun55i`/`sun60i`.
   - *Fix*: Guard IOPAD delay writes in `aicwf_sdiov3_func_init()`, wake the chip explicitly on probe (fixes `cmd:1024 timed-out`), and fall back cleanly if pre-boot `0x40500000` IPC is unavailable (Patch 3).
4. **Firmware Upload Order**:
   - *Issue*: Calling `rwnx_ic_rf_init()` before `cmd 123` (`MM_SET_STACK_START_REQ`) timed out because the ROM LMAC was inactive.
   - *Fix*: Enforce `rwnx_ic_system_init()` → `cmd 123` → `rwnx_ic_rf_init()`.
5. **USB FullMAC Endpoint Mapping & Command Confirmation Routing**:
   - *Issue*: On USB FullMAC (`a69c:8d80`), `wlan0` scanning hung with `command timeout (6300 ms)` (`-EBUSY`).
   - *Root Cause*: Interface 2 has 4 bulk endpoints (`ep_01`/`ep_81` for data, `ep_02`/`ep_82` for control). Control replies on `ep_82` were routed to `aicwf_process_rxframes()` as data packets instead of `rwnx_rx_handle_msg()`.
   - *Fix*: Added `aicwf_process_msg_rxframes()` in `aicwf_usb.c` wired to `rwnx_rx_handle_msg()`. Firmware queries drop from 6,300 ms timeout to **17 ms**.
6. **Silent Outgoing Data & EAPOL Drop on USB**:
   - *Issue*: Scanning worked, but WPA2/WPA3 association timed out (`reason 15`, `4WAY_HANDSHAKE_TIMEOUT`) with `TX: 0 bytes`.
   - *Root Cause*: `rwnx_tx_push()` in `rwnx_tx.c` was wrapped in `#ifdef AICWF_SDIO_SUPPORT`, compiling out TX on USB.
   - *Fix*: Added `#elif defined(AICWF_USB_SUPPORT)` calling `aicwf_usb_host_txdesc_push()` and `aicwf_frame_tx()`.
7. **Dynamic Buffer Sizing in `aicwf_usb.c`**:
   - *Issue*: Potential truncation on confirm-requested packets (`need_cfm`).
   - *Fix*: Allocate `skb->len + sizeof(usb_header) + sizeof(struct txdesc_api) + TX_ALIGNMENT`.
8. **Missing Regulatory Database (`regulatory.db failed with error -2`)**:
   - *Fix*: Enable `BR2_PACKAGE_WIRELESS_REGDB=y` in the board defconfig.

---

## 5. Network Configuration, Service Control & Diagnostics

### 5.1 Configure Wi-Fi Credentials
```bash
# Bring the interface up and scan
ip link set wlan0 up
iw dev wlan0 scan | grep SSID

# Generate encrypted PSK config
wpa_passphrase "Your_SSID" "Your_Password" > /etc/wpa_supplicant.conf
chmod 600 /etc/wpa_supplicant.conf
```

Prepend the global header to `/etc/wpa_supplicant.conf` (and optionally delete the commented `#psk=` line):
```text
ctrl_interface=DIR=/var/run/wpa_supplicant
update_config=1
country=US
```

### 5.2 Start / Stop Service
```bash
/etc/init.d/S40network-wifi start
/etc/init.d/S40network-wifi stop
```
Manual connect:
```bash
wpa_supplicant -B -i wlan0 -c /etc/wpa_supplicant.conf
udhcpc -i wlan0
```

### 5.3 Quick Diagnostics
```bash
dmesg | grep -iE "aic|wlan|mmc1"
ip link show wlan0
iw phy0 info
iw dev wlan0 link
ip addr show wlan0
ip route show
ping -I wlan0 -c 5 192.168.1.1
ping -I wlan0 -c 5 8.8.8.8
```

**Flight-use recommendation:** Keep Wi-Fi optional for commissioning and telemetry; do not make flight-control safety depend on wireless link availability.

---

## 6. Live Silicon Performance & Parity Matrix

Verified on physical hardware across both platforms:

| Parameter | Radxa Cubie A7A (USB 2.0) | Radxa Cubie A5E (SDIO) |
| :--- | :--- | :--- |
| **SoC / Bus** | Allwinner A733 / High-Speed USB 2.0 | Allwinner T527 / SDIO 3.0 (OOB IRQ 180) |
| **PHY Device ID** | `0xA69C:0x8D80` (Downstream Hub Port 4) | `mmc1` SDIO Function 1 (`0xA69C:0x8D80`) |
| **Firmware Bootstrap** | ~100 ms | ~300 ms |
| **Wi-Fi Association** | WPA2-PSK (5 GHz, 80 MHz) | WPA2-PSK (5 GHz, 80 MHz) |
| **PHY Link Rate** | **433.3 Mbps RX** / **234.0 Mbps TX** | **433.3 Mbps RX** / **351.0 Mbps TX** |
| **Gateway Ping RTT** | **0.58 ms avg** (0% loss) | **0.93 ms min / 1.25 ms avg** (0% loss) |
| **Internet Ping RTT** | **14.2 ms avg** (0% loss to 8.8.8.8) | **13.8 ms min / 15.8 ms avg** (0% loss to 8.8.8.8) |
| **Throughput Stress** | >30 MB sustained transfer | **50 MB sustained transfer** (65.8 MB RX total) |
| **Kernel / Driver Health** | 0 drops, 0 dmesg errors | 0 drops, 0 CRC errors, 0 dmesg errors |
| **Git Release Tag** | `v1.0.3-unified-dual-bus-wifi6-silicon-verified` | `v1.0.3-unified-dual-bus-wifi6-silicon-verified` |

---

## 7. Upstream Patch Series (`docs/upstream_patches/`) — Active Upstream Work

Upstream work against `wireless-next` is **still in progress** (tracked in [TODO.md](../../TODO.md) Part II §2 Step 11). Our local tree (`aic8800-rfcv3/`) is based on RFC v3; upstream has since moved to **`[PATCH wireless-next v5 0/4] wifi: aic: Add the AIC8800D80 and D80N FullMAC driver`** (Nov 2026, Yanli Yang — still SDIO-only, with `W=1`/sparse/kernel-doc cleanups and `cfg80211` updates; parallel `btaic` series on `linux-bluetooth`). Four fixes against RFC v3 are stored in [`docs/upstream_patches/`](../upstream_patches/):

1. `0001-wifi-aic-fix-stack-buffer-overflow-in-aicbt_patch_i.patch` — bounds-checks `memcpy` in `aicbt_patch_info_unpack()` to prevent `-fstack-protector` panics.
2. `0002-wifi-aic-update-cfg80211-API-compatibility-for-mode.patch` — updates `netif_rx`, `cfg80211_probe_status`, and `remain_on_channel` for Linux 6.x/7.x.
3. `0003-wifi-aic-fix-sdio-phase-timing-and-wakeup-sequence.patch` — guards IOPAD delay registers (`0xF0`, `0xF8`, `0xF1`), adds explicit probe wakeup, and falls back if `0x40500000` pre-boot IPC is unavailable.
4. `0004-wifi-aic-fix-sdio-v3-sleep-status-and-pmu-wakeup-po.patch` — fixes V3 `sleep_reg` (`0x01` bit 4) polling and `aicwf_sdio_sleep_allow()` register selection.

**Recipients** (when ready to send):
- To: `yanli.yang@bedmex.com`
- Cc: `zhirun.liu@aicsemi.com`, `dijia.xu@aicsemi.com`, `chunqiu.liu@aicsemi.com`, `johannes@sipsolutions.net`, `kvalo@kernel.org`, `linux-wireless@vger.kernel.org`

```bash
~/projects/cubie/linux-cubie/scripts/checkpatch.pl docs/upstream_patches/*.patch
git send-email \
  --to="yanli.yang@bedmex.com" \
  --cc="zhirun.liu@aicsemi.com" --cc="dijia.xu@aicsemi.com" --cc="chunqiu.liu@aicsemi.com" \
  --cc="johannes@sipsolutions.net" --cc="kvalo@kernel.org" --cc="linux-wireless@vger.kernel.org" \
  --dry-run docs/upstream_patches/000*.patch
```
