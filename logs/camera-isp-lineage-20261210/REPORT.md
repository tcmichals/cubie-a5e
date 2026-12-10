# A733 ISP lineage: Allwinner in-house or licensed IP? (2026-12-10)

Read-only research (vendor BSP `old-kernels/linux-a733/bsp/drivers/vin`, `linux-cubie` mainline drivers, public sources).

## Answer

**In-house Allwinner design ("Hawkview" ISP family), no sign of a licensed IP; confidence ~90 %.** The A733/T527
ISP 600/602 descends directly from the A31 ISP (2013), which already has a mainline driver:
`drivers/staging/media/sunxi/sun6i-isp` (Bootlin, v6.2). No non-Allwinner SoC is known to use it. None of the
mainline ISPs from other vendors (VeriSilicon/rkisp1 incl. i.MX8MP, Arm Mali-C55, Amlogic C3) match.

## Evidence

1. **Top registers identical A31 → isp500** (`sun6i_isp_reg.h` vs `isp500/isp500_reg.h:25-42`): FE_CFG 0x0, FE_CTRL
   0x4, INT_EN 0x8, INT_STA 0xc, LINE_INT_NUM 0x18, ROT_OF_CFG 0x1c, REG_LOAD_ADDR 0x20, REG_SAVE_ADDR 0x24, LUT 0x28,
   DRC table 0x2c, STATS 0x30, SRAM_RW 0x38/0x3c, MODULE_EN 0x40, MODE 0x44. DMA addresses written `>> 2` in both.
2. **Interrupt bit order unchanged** (FINISH 0, START 1, PARA_SAVE 2, PARA_LOAD 3): sun6i, isp500, isp600
   (`isp600_reg.h:166-169`); isp522 splits per sensor stream, same order.
3. **Table-update bits and the load/save model**: sun6i PARA_READY/LUT/LENS/GAMMA/DRC/DISC_UPDATE = isp500
   (`isp500_reg_cfg.h:92-97`); isp600 keeps the names at higher bits (ours: `sun60i_isp_reg.h`). Same DRAM load
   buffer (`ISP_LOAD_REG_OFFSET 0x100`, size 0x1000, DRAM 0x7700/0xAF40) and save buffer (0x6a00 statistics),
   plus a new save-load buffer on isp600.
4. **Module-enable names and positions since 2013**: sun6i MODULE_EN AE 0, OBC 1, DPC 2/3, BDNF 4, AWB 6, WB 7, LSC 8,
   BGC 9, SAP 10, AF 11, RGB2RGB 12, RGB_DRC 13, TDNF 15, AFS 16, HIST 17; isp500 the same at the same bits;
   isp52x renames (BDNF → D2D, TDNF → D3D, SAP → SHARP); isp600 reorders into MODULE_BYPASS0/1 with comments tying
   names to the old ones (`drc_en //rgb_drc_en`, `gamma_en //bgc_en`). BGC, SAP, RGB_DRC, PLTM, CEM, AFS, CTC, GCA
   are Allwinner-specific names.
5. **Authorship**: all vin/ISP/TDM files "Copyright Allwinnertech" with Allwinner authors; vin-cci headers say
   "Hawkview ISP"; no VeriSilicon/Vivante/Arm/Cadence/Synopsys/Imagination strings in `bsp/drivers/vin`.
6. **Generations** (vendor `vin/Makefile:53-69`): isp600 on sun55iw3 (A523/A527/T527), sun55iw6, sun60iw1, sun60iw2
   (A733); isp520 sun8iw16, isp521 sun8iw19, isp522 sun50iw10, isp500 others (SoC names other than sun55iw3/sun60iw2
   unverified). TDM200 on the isp600 SoCs.

## Other ISPs compared

| Candidate | Fingerprint | Match |
| :--- | :--- | :--- |
| VeriSilicon ISP8000 / rkisp1 (RK3399, i.MX8MP via `imx8mp_isp_info`) | CIF layout VI_CCL 0x0, ISP_BASE 0x400, MI_BASE 0x1400; shadow registers, no DRAM load buffer; BLS/DPF/FLT/CPROC/IE | No |
| Arm Mali-C55 | ping/pong config spaces 0x0ab6c/0x22b2c, BYPASS_0 at 0x18eac | No |
| Amlogic C3 | ISP_TOP_INPUT_SIZE 0x0 …, Amlogic copyright | No |
| HiSilicon/Goke, SigmaStar, Novatek, Ingenic, Fullhan | not opened (unverified) | — |

"SmartColor" is Allwinner's display-engine branding, not the ISP.

## What it means

- No other vendor's driver can be extended for this hardware; `sun60i-isp` is the right approach.
- One driver should serve both A523/T527 and A733 (same isp600; differences: AHB stride, save-load buffer).
- Cover letter: name the lineage (same load/save design as staging sun6i-isp) and explain why it is a separate
  driver (register maps differ); reuse the uAPI ideas, use the v4l2-isp extensible params format; consider a shared
  load-buffer helper.
- Plan statistics and a libcamera IPA (rkisp1 / mali-c55 libipa-based IPAs as templates) from the start: the
  unstaging requirement sun6i-isp never met.

Sources: Bootlin blog (https://bootlin.com/blog/initial-allwinner-v3-isp-support-in-mainline-linux/), Kocialkowski
FOSDEM 2023 slides, CNX (https://www.cnx-software.com/2021/09/30/allwinner-v3-isp-driver-open-source-camera-mainline-linux/),
A31 ISP v8 series (https://lore.kernel.org/20221103163717.246217-1-paul.kocialkowski@bootlin.com/).
