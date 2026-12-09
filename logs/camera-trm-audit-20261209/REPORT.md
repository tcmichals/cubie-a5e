# A733 camera drivers vs the A733 User Manual (TRM) chapter 16.1 CSIC (2026-12-09)

Read-only audit. Nothing built, run or edited. Snapshot: `linux-cubie` `a7a_remoteproc_camera_usb` @ `fb56bf259716`.
References: `tina-source/manuals-text/A733_User_Manual_V1.00.txt` (TRM, line numbers below are file lines),
vendor BSP `old-kernels/linux-a733/bsp/drivers/vin` (SUN60IW2 paths: `top_reg.c`, `vin.c`,
`vin-video/dma140`, `vin-video/vin_core.c`, `vin-mipi/combo_csi`), vendor DT
`bsp/configs/linux-5.15/sun60iw2p1.dtsi`, and the Allwinner guides `AW_Linux_MIPI_CSI_Guide_zh.txt`
(MG), `AW_Linux_ISP_Guide_zh.txt` (IG), `AW_AIOT_Linux_Camera_Guide_zh.txt` (AG).
Abbreviations: `a523csi.c` = `sun6i-csi/sun55i_a523_csi.c`, `mcsi2.c`/`mcsi2_reg.h` = `sun6i-mipi-csi2/*`,
`dphy.c` = `drivers/phy/allwinner/phy-sun55i-a523-mipi-dphy.c`, `dtsi` = `sun60i-a733.dtsi`.
[V] = verified in TRM/BSP/guide text; [P] = predicted effect. Earlier reports: `logs/camera-driver-compare-20261209`
(DC) and `logs/camera-isp-deep-review-20261209` (DR); not repeated except in section 7.

TRM facts used throughout: interrupt number = GIC SPI + 32 (UART0 = 34 = SPI 2, TRM 33222 vs `dtsi:613`).
The TRM has **no ISP, VIPP or TDM register chapter**: only the memory map (ISP 0x05900000-0x05CFFFFF, TRM 1458),
the CCU clock (ISP_CLK_REG 0x1860, TRM 11305-11339), the CSIC CCU ISP gate (TRM 45134-45196), the interrupt
table (TRM 33360-33378) and the IOMMU master list (TRM 23266). For ISP/VIPP/TDM the BSP is the only reference.

## 1. Top findings

| # | Prio | Finding | Evidence |
|---|---|---|---|
| 1 | High | Default bridge-bypass ("sync") mode breaks the TRM precondition: parser and post may run on the ISP core clock only when CLK_ISP equals their clock; CLK_ISP rate is never set (no assigned-clock, no clk_set_rate). Vendor runs CSI 600 MHz, ISP 540 MHz and always enables the async bridge | [V] TRM 44002-44025; `a523csi.c:580-619`; `dtsi:1100-1116`; vendor DT 2569-2570, `vin.c:703-713,808-812` |
| 2 | High | No DMA exception handling: FIFO_OF (bit 2) and LI_OF (bit 6) are enabled by `INT_VIDEO` 0x002f00c7 but acked silently; vendor resets the DMA on both. FRM_LOST (bit 15) not enabled, FRM_LOST_CNT never enabled | [V] TRM 53825-53836, 53925-53934, 53513-53541; `a523csi.c:51,72-94`; `vin_core.c:1281-1308,1152-1190` |
| 3 | High | CSI-2 error bits in `mcsi2_reg.h:31-62` are the A31 layout (bits 24-29, reg 0x50/0x58). A733 PORT CH0 INT is at 0x114/0x118, bits 0-12 (EOT 12, CHKSUM 11, ECC 10, ECC_WRN 9, LINE_SYNC 8, FRAME_SYNC 7); lane FIFO overflow at 0x1F0/0x1F4. No IRQ in DT (CSI_CMB = 165 = SPI 133; vendor puts it on mipi0) | [V] TRM 49750-49861, 50877-50906, 33376; `dtsi:945-1009`; vendor DT 2632 |
| 4 | Medium | In async mode only bridge channel 0 is enabled (TOP bits 12/16, CCU bits 12/16). dma_id 1 feeds ISP0 input 1, which needs channel 1 (bits 13/17); bit 20 = 0 makes the per-channel bits effective. Vendor enables per TDM RX channel. Blocks the fix for #1 | [V] TRM 45380-45402, 45140-45173; `a523csi.c:33-35,273-279,486-487,614-618`; `vin.c:569-635` |
| 5 | Medium | `writel(0x000f0f0f, MBUS_REQ_MAX)` clears MISP_MEM_LNUM_REQ_MAX[28:24] (default 0x0f) to 0 = 1 outstanding request. Vendor updates only MCSI_MEM, MCSI_MEM_1, MISP_MEM (RMW) | [V] TRM 46597-46625; `a523csi.c:620`; `top_reg.c:383-392` |
| 6 | Medium | D-PHY settle (S2P_DLY) fixed at 0x28 cmb_clk cycles; `hs_clk_rate`/`hs_settle` passed by `phy_configure()` are ignored. If cmb_clk = CLK_CSI 600 MHz (vendor mipi_bps formula uses csi_top), 0x28 = 66.7 ns, below D-PHY T_HS-SETTLE min (85 ns + 6 UI) [P]. Vendor sensors tune 0x09-0x32 and expose sysfs `settle_time` | [V] TRM 48873-48879; `dphy.c:84,220-226`; `sunxi_mipi.c:86-134,727-736,1638-1639`; MG 6382-6427 |
| 7 | Medium | Combo-top VREF fields: TRM says [11:10] = PHY_VREF_0P2 (25 mV steps), [9:8] = PHY_VREF_0P9 (50 mV steps). Driver (and vendor) call [9:8] "OP2" and [11:10] "OP9", writing 3 and 2. TRM and BSP disagree; one of them is wrong | [V] TRM 48446-48458; `dphy.c:20-21,101-106`; `combo_csi_reg_i.h:30-33`, `combo_csi_reg.c:161-162` |
| 8 | Medium | Hardware measurement blocks that tests could use are all unused (list in section 4): parser measured HT/VT/HB/VB/X/Y, DMA frame-interval counter, lost-frame counter, FIFO high-water mark, video-input timeout, D-PHY lane-rate counter, CSI-2 frame/line numbers | [V] see section 4 |
| 9 | Medium | CSIC pattern generator (DRAM replay into a COMBO port or BAYER12 into the ISP front end) exists and the vendor uses it for offline ISP injection; it answers DC's "parser TPG [UNVERIFIED]": not a colour-bar TPG, but a sensor-less input for CSI-2 and ISP tests | [V] TRM 45412-45553; `top_reg.c:433-470`; `sunxi_isp.c:2795-2797`, `vin_core.c:1127-1133`; MG 2574 |
| 10 | Medium | Multi-camera hardware sync (parser FSYNC generator, VSYNC wait, XVS/XHS slave-mode outputs) and the DMA FS frame counter are unused; vendor exposes them via VIDIOC_SYNC_CTRL. Needed for any dual-camera sync test | [V] TRM 52731-52916, 53130-53155; `vin_video.c:2766-2785`; MG 6041-6160 |

## 2. Register/field disagreements with the TRM (finding class 1)

| Prio | Item | Driver | TRM / vendor |
|---|---|---|---|
| Med | VREF fields (top #7) | `dphy.c:20-21` | TRM 48446-48458 |
| Med | MBUS_REQ_MAX (top #5) | `a523csi.c:620` | TRM 46603-46625 |
| Med | CSI-2 INT bits (top #3) | `mcsi2_reg.h:31-62` (A31 offsets/bits; not used for A733, but misleading) | TRM 49750-49861 |
| Low | CCU 0x010 "POST1_CLK_EN" | written at `a523csi.c:39,289-295,340-346` | TRM CSIC_CCU list ends at 0x00C then 0x014 (44335-44352): no 0x010 on A733. Vendor also writes it (`vin.c:714`, `top_reg.c:623-633`) |
| Low | PARSER_CLK_EN bits | sets bits 9 (COMBO1), 16/17 (MIPI0/1) (`a523csi.c:26-29,300-307`) | A733: bits 0-2 parsers, bit 8 COMBO0, rest reserved (TRM 45108-45131). PARSER2 (bit 2) never set |
| Info | All CCU gate writes are no-ops | CLK_GATING_DISABLE=1 kept set in resume and suspend (`a523csi.c:267,366`) | Bit 31 = 1 makes 0x004-0x010 "no effect" (TRM 45080-45086). Vendor does the same on SUN60IW2 (`vin.c:705-707`), so it matches silicon practice; the per-block enables document nothing |
| Low | TOP_EN bit 0 | `CSI_TOP_EN BIT(0)` (`a523csi.c:484`) | TRM marks [2:0] reserved (45409); vendor uses bit 0 (`top_reg_i.h:28`). TRM gap, keep |
| Low | Lane count check | `port_id == 3 && lanes > 2` (`mcsi2.c:881-888`) | Port 2 is the 2-lane port (TRM 49264-49268); there is no port 3 (TRM 44309-44316). Lane map row 3 and lane IDs 12/13 do not exist (TRM 49293-49353, max 0x9). `PORT_COUNT 4`, `DPHY_COUNT 4` should be 3 |
| Low | D-PHY masks wider than fields | LANECK_EN [9:8], TERM/HS CK_EN [5:4], LPCK_EN [13:12] (`dphy.c:32,50,55,66`) | Single bits 8, 4, 4, 12 (TRM 48559, 48802, 48850, 48905); value 1 lands on the right bit, harmless |
| Low | INT_SRC_SEL | not used | TRM contradicts itself: 16.1.6.4 says 1 = VS_INT default (44096-44098); register says 0 = VS_INT, default 0 (47034-47038) |
| Info | Verified correct | ISPx/DMAx input-select encodings and offsets (TRM 45556-45589, 46366-46394), DMA CFG FIELD_EITHER and RAW10/NV12 codes (53392-53487; vendor uses FIELD_UV_CB_YUV420 for progressive NV12, `vin_video.c:5906-5911`), HSIZE/VSIZE/BUF_LEN/FLIP_SIZE layouts (53556-53732), DMA TOP default soft-config bits preserved by RMW (52926-52946), parser PRS_EN MCSI value 0x80008003 (50916-50955), PORT_CTL/LANE_MAP/MIPI_CFG/DI/trigger fields (49245-49747), D-PHY OFSCAL/TRESCAL/S2P/MIPIRX values (match vendor `combo_csi_reg.c:125-170,232-240`), CCU CSI/ISP parent tables (TRM 11261-11324 vs `ccu-sun60i-a733.c:1542-1570`), MBUS gates bits 8/9 (TRM 6789-6803). Buffer address `>> 2` is vendor practice (`dma140_reg.c:27`); TRM is silent on the shift |

## 3. Programming-guideline steps the drivers skip (class 2)

| Prio | TRM step | Status |
|---|---|---|
| High | 16.1.6.1 async bridge: bypass only when ISP clock = parser/post clock | Top #1. Also confirms DR #10: in bypass the **post** (VIPP/BK, i.e. the RAW DMA path) runs on CLK_ISP too (TRM 44021-44025), so ISP power-off gates a running RAW camera |
| High | 16.1.6.3 CSI_CLK ≥ lanespeed/8 (1 pixel/clock), /16 in 2-pixel mode, 4-lane only | [V] TRM 44068-44083; MG 918-924 gives csi_top = fps·VTS·HTS·bpp/8/(2 if two-pixel) and csi_isp = fps·VTS·HTS. IMX214 4 lanes × 1.2 Gbps = 4.8 Gbps → CSI_CLK ≥ 600 MHz (exactly the DT rate, no margin) and ISP ≥ ~480 MHz pixel rate. CLK_ISP default reg value is /4 of VIDEO2PLL4X ([P] ~297 MHz). In bypass the parser runs on that clock. [P] the IMX214 4-lane "line truncation" blamed on deskew (`dphy.c:245-249`) may be clock starvation; check `clk_summary` for isp before more deskew tuning. `two_data` (OUT_NUM) is a module parameter, default off (`mcsi2.c:853-855`) |
| Med | 16.1.6.6 exception handling | Applies to the BK interrupt pool (FIFO_FULL, INT_LOST), which the driver does not use. The relevant DMA-level recovery (vendor `__sunxi_bk_reset`) is top #2. Vendor also runs a 2 s per-video watchdog (`vin_core.c:1273`) |
| Med | 16.1.6.4/16.1.6.5 interrupt coalescing + hardware timestamps | Not used. Pool entry = {20-bit timestamp delta, channel, BK id}, 1 µs clock (TRM 44086-44160, 47069-47129). Vendor enables it only on SUN60IW1 (`vin.c:839-846`), so Low for function, Medium for testing (µs-resolution hardware frame timing across both cameras). Today buffers get `ktime_get_ns()` at the **next** frame's VSYNC (`sun6i_csi_capture.c:520,542-546`) |
| Low | 16.1.6.2 CSI/SDRAM DFS (CHFREQ) | Not used; chfreq held in reset. CHFREQ_PAR2ISP_SEL must have a bit per active parser→ISP channel (TRM 46700-46708); default only par2isp0 ch0, driver uses ISP0 ch1 and ISP1/ISP2 ch0. Matters only if DRAM DFS is enabled [P]. DMA FIFO_THRS also gates DFS (53270-53278) |
| Low | 16.1.6.7 BK buffer-address FIFO mode | Not used (TRM 44227-44258, 53993-54104). Register mode with one address; FRM_DROP_EN (53349-53353) not set, so a frame arriving with no new address is written to the old one [P] |
| Low | 16.1.6.8 order "CSIC reset → PPU power-on → clocks" | Driver: genpd on, then deassert, then clocks (`a523csi.c:233-255`); vendor does clocks then 100 µs then CCU (`vin.c:827-828`). Order of reset vs PPU differs from the TRM text [P, no known effect] |
| Low | 16.1.6.8 MBUS soft resets (MISP bits 9:8, POST0 21:20) | Never pulsed; vendor neither (TRM 44279-44290; note TRM bit names differ from its own register text 45175-45184) |

## 4. Error/status hardware unused (class 3) and test features (class 4)

| Block | Register (TRM line) | Use for |
|---|---|---|
| DMA INT | FRM_LOST 15, PIXEL_REDUNDANT 20, LINE_REDUNDANT 22, LACK_HBLANK 23 not enabled; FIFO_OF 2, LI_OF 6, BUF_ADDR_UNDER/OVERFLOW 17/18, PIXEL/LINE_MISS 19/21 enabled but dropped (53763-53940) | per-type error counters, VB2_BUF_STATE_ERROR |
| DMA | FRM_LOST_CNT 0x208 (53513-53541), FRM_RATE_CLK_CNT 0x010 at 12 MHz and ACC_CLK_CNT 0x014 (">1 means lost frame") (53086-53127), FS_FRM_CNT 0x020 (53130-53155), FIFO_FRM_MAX 0x080 (53253-53267), PCLK_CNT_LINE_MAX/MIN 0x270 (53974-53990), VI_TO 0x040-0x048 + TOP INT (53158-53313), CAP_STA, F0_BUFA_RESULT (53625-53637) | fps jitter test without CPU timestamps, dropped-frame proof, DDR-bandwidth margin, no-signal detection, buffer address check |
| DMA | ABN_MSK 0x298 (drop rest of a broken frame), PIXELS_ADD 0x29C/0x2A0 (54107-54229) | deterministic behaviour on corrupt lines |
| Parser | INPUT_PARA1-3: measured HT, VT, HB, VB, X, Y (51580-51628), LINE_TIME (51705-51715), INT: X/Y/HB/VB change, MUL_ERR (51631-51702); IRQ SPI 125-127 not in DT | prove the sensor really sends the configured mode (vendor debug "prs_in", MG 6770-6772) |
| Parser | FPS_DS_PRD + CAP_FRM_MSK (51144-51345), FRM_PRE_MSK (51723-51740) | frame skipping in hardware |
| TOP | ISP0 bridge MAXUSE counters 0x070-0x078, bridge INT: buffer overflow, read-clock-too-slow, line-width mismatch (46156-46363) | direct detection of #1 (clock starvation) in async mode |
| CSI-2 port | PH, ECC, CKSUM (received vs calculated), FRAME_NUM, LINE_NUM per channel (49864-49933) | CRC/ECC error evidence, frame-number continuity |
| D-PHY | INT EN/PD: SOT detect, 1-bit sync error, no-sync timeout per lane, LP commands (49038-49204); SYNC_TOSET/TOEN (48945-48963); FREQ_CNT[31:16] = cmb_clk cycles per 1000 byte clocks (48966-48987; enabled at `dphy.c:241` but never read); auto-deskew + DESKEW3 match length (48680-48718, 49207-49240) | lane-rate check against link-frequencies, settle/deskew tuning by measurement (vendor prints mipi_bps and lane state from undocumented 0xF0, `sunxi_mipi.c:1575-1660`) |
| TOP | Pattern generator (top #9), multi-frame mode/INT (46651-46692) | sensor-less CSI-2/ISP tests |
| TOP | CHFREQ_OBS vblank length and frame-done time (46771-46785), DBG_OBS (46818-46879) | measured vblank (needed for the async dual-camera mode, MG 6094-6102) |

## 5. Device tree (class 5)

| Prio | Item | Evidence |
|---|---|---|
| Med | CLK_ISP has no rate; vendor 540 MHz from VIDEO0_4X (and CLK_CSI from VIDEO0_4X, ours PERI0_600M) | `dtsi:1100-1116,1027-1029`; vendor DT 2569-2581 |
| Med | mipi0/mipi1 have no `interrupts` (CSI_CMB SPI 133); parser IRQs SPI 125-127, CSI_TOP_PKT SPI 135 (vendor vind), VIPP SPI 121-124 not described | TRM 33364-33378; vendor DT 2574,2603-2632,2725-2824 |
| Low | No IOMMU node; TRM iommu0 master 1 = CSI, master 2 = ISP (vendor `CSI_IOMMU_MASTER 1`, `ISP_IOMMU_MASTER 2`; ISP/TDM `iommus = <&mmu_aw 2 0>`, VIPP `<&mmu_aw 1 0>`). Record as decision (DR owner question 2) | TRM 23266; `sun60iw2_vin_cfg.h`; vendor DT 2665-2827 |
| OK | IRQs: DMA0 149→SPI 117, DMA1 150→118, ISP0 161→129, TDM 166→134, "isp1" 162→130 (vendor uses it for ISP0 virtual channel 1, `isp01`) | TRM 33360-33377; `dtsi:1022,1068,1105-1108`; vendor DT 2671-2680 |
| OK | Reg ranges: CCU 0x800, TOP 0x200, parser/DMA 0x1000, PORT 0x400, PHY 0x100, combo-top 0x100, ISP 0x1300, TDM 0x400 match TRM/vendor. VIPP 0x100 (vendor 0x400) covers the registers written | TRM 44292-44332; vendor DT |
| OK | Single reset RST_BUS_CSI (0x1844 bit 16) for CSI and ISP: TRM has no ISP BGR register. VIDEO_IN_BGR (0x1884) is deasserted by default and not referenced by vendor VIN | TRM 11286-11302, 11342-11350 |
| Low | Max sizes: TRM 3264x4224 online / 5664x4248 offline (43596); IG 3384x4224 for ISP602, min 320x192, width multiple of 8, height of 2 (IG 368-396); MG A733 table (540-551). Driver accepts any size (DC) | |

## 6. What the Allwinner guides say that the drivers or tests miss

1. Settle time is per sensor and per link rate: driver value or `info->time_hs`, runtime `settle_time` sysfs,
   tuning rule "raise until the image breaks, then back off", range 0x00-0xff (MG 6382-6427, AG 905-940).
   Ours: fixed 0x28, no knob (top #6). Note: MG says the VIN driver computes the best value automatically;
   the vendor code does not (`sunxi_mipi.c:727-737`: sysfs override, else per-sensor, else 0x28).
2. Deskew: clock-lane delay 0-0xf, try 0, 2, 5, 7; try only after settle (MG 6432-6452, AG 942-957). Vendor
   defaults: 0x2 on PHY A, 0x7 on others (`combo_csi_reg.c:276-291`). Our 0x2 everywhere is a deliberate change
   (`dphy.c:245-252`); [P] see section 3 row 2 for an alternative cause.
3. MIPI debug view: lane enable, deskew, settle, measured `mipi_bps`, data/clock lane state (HS/LP11), port
   int_pending, current data type (MG 6323-6362). No equivalent in our drivers or tests.
4. Debug order: lane state → int_pending (ECC/CHKSUM = signal integrity) → ISP "frame error" (sensor size wrong)
   → parser `prs_in` measured size → CSI/ISP clocks (MG 6745-6772, 6838-6840).
5. Continuous-clock sensors need MIPI started before the sensor (`stream_seq`, MG 1921, 6751). Ours:
   `source_stream_last = true` (`mcsi2.c:964`, `a523csi.c:707`) — matches.
6. Clock sizing formulas (MG 918-943); too low → "CSI&ISP frequency too low" failures (MG 6838).
7. Multi-camera: synchronous mode (master sensor FSYNC → slave) and asynchronous interleave (parser SM_VS
   pulse at frame end, each sensor VBlank > 50 %, ≥ 2 ms margin, slave started after master) (MG 6041-6160).
   Not supported by our drivers; the A7A/A7Z dual-camera tests cannot claim frame alignment without it.
8. ISP: online (single sensor, direct) vs offline (TDM via DDR, multi-sensor, 3 buffers, two-buffer option)
   (IG 401-411, MG 715-751, 841); limits in section 5. Our design is offline-only with 2 channels (DR H11).
   IG §3.8 3A statistics are covered by DR.

## 7. Earlier reports: confirmations and corrections with TRM evidence

- DC "CSI-2: no IRQ, error bits defined but unused (`sun6i_mipi_csi2_reg.h:31-51`)": **corrected** — those are
  A31 bit positions; the A733 bits/offsets are in TRM 49750-49861, and the DT has no CMB IRQ (top #3).
- DC "parser TPG [UNVERIFIED]": **resolved** — CSIC TOP pattern generator (DRAM replay), top #9.
- DC "CSI DMA error bits acked silently": **confirmed and extended** — several error IRQs are enabled, not just
  ignored, and the vendor's documented recovery is a DMA disable/enable (top #2).
- DC "D-PHY settle fixed 0x28": **confirmed**; TRM gives the unit (cmb_clk cycles), so the value is
  clock-dependent (top #6).
- DR #10 "ISP/CSI clock coupling": **confirmed by TRM 44002-44025**; the vendor never uses bypass on SUN60IW2.
- DR "IOMMU not used": TRM confirms master IDs 1 (CSI) and 2 (ISP) on iommu0.
- DR ISP IRQ wiring (129/130/134): **confirmed** against the TRM interrupt table.

## 8. Suggested order (owner decides)

1. (S) Set CLK_ISP in DT (vendor 540 MHz) and make async the default; enable bridge channel = input index
   (TOP and CCU bits 12+n/16+n); test both cameras NV12 at full rate with bridge INT/MAXUSE read back.
2. (S) MBUS_REQ_MAX as RMW of three fields.
3. (M) DMA: enable FRM_LOST, FRM_LOST_CNT_EN, per-bit counters, FIFO_OF/LI_OF → DMA disable/enable + ERROR buffer.
4. (M) CSI-2: A733 PORT INT defines, CMB IRQ in DT/binding, PHY sync-error IRQs; counters via log_status/debugfs.
5. (M) D-PHY: settle from `hs_clk_rate` and the cmb_clk rate, debugfs override; read FREQ_CNT to report lane rate.
6. (S) Ask the owner/silicon: VREF field order (top #7) — read TOP_CTL back on a running board (power domain on).
7. (M) debugfs dump of parser measured size, DMA frame-interval/lost counters, FIFO high-water mark for the test suite.
8. (L) Pattern-generator input for sensor-less ISP tests; parser FSYNC/XVS for dual-camera sync tests.
