# sun60i-isp deep review (A733 ISP 602 + TDM200), snapshot `a88b9606b9e1` (2026-12-09)

Read-only review of `drivers/media/platform/sunxi/sun60i-isp/*` (`isp.c` = sun60i_isp.c, `_reg.h`,
`_tbl.h`, `_tdm.h`), `include/uapi/linux/sun60i-isp-config.h` (`uapi.h`), the ISP binding (`yaml`),
`sun60i-a733.dtsi:1100-1144`, sun6i-csi bridge/capture and `sun55i_a523_csi.c` (`a523csi.c`), against
the vendor BSP `old-kernels/linux-a733/bsp/drivers/vin` (vin-isp/sunxi_isp.c, isp600/*,
isp_default_tbl.h, vin-stat/vin_h3a.c, vin-tdm/vin_tdm.c, tdm200/*, vin.c,
configs/linux-6.1/sun60iw2p1.dtsi). Nothing built or run. checkpatch --strict: 0 errors/warnings,
3 CHECKs (lock comments, `sun60i_isp.h:48,112,113`). [V] verified in code/vendor/table arithmetic,
[P] predicted runtime effect. Does not repeat `logs/camera-driver-compare-20261209` /
`logs/camera-audit-20261208` (§3 confirms/corrects them).

## 1. Top 10

1. **High [V] AWB and HIST0 statistics are never enabled**: `MODULE_BYPASS1` (load +0x134) default
   0x00000080 (`_tbl.h:37`) has only bit 7 (WB gain); AWB is bit 26, HIST0 bit 28
   (`isp600_reg_cfg.h:132-156`). The driver adds only GAMMA and AE (`isp.c:540-544`); the comment "AWB is
   enabled in default table" is wrong (`CUBIE_A7A_DEBUG_LOG.md:2099` read word 9 = +0x024, not +0x134).
   `ISP_MOD1_HIST_EN` is BIT(27) (`_reg.h:125`) = **AFS** (anti-flicker); HIST0 is bit 28. The recorded
   "HIST_EN stalls frame 1" was AFS, not HIST0. `stat_buffer.awb[]`/`hist0[]` (`uapi.h:111-113`) are stale.
2. **High [V] A523 table override written at the wrong offset**: `memcpy(&load[92], override, 16)`
   (`isp.c:507-510`) hits +0x170..+0x17c (VIN_CFG0); the vendor's SoC row is words 88-91 = +0x160
   (`isp_default_tbl.h:325-333`). Latent (no A523 ISP DT node yet).
3. **High [V] A523 uses a different register map**: AHB stride 0x20 not 0x30 and SAVE_LOAD_ADDR at load
   +0x114 (`isp600_reg.h:27-31,52-62`); our A523 path writes save_load_dma>>2 to 0x40 = ch1 AHB_CFG0
   (`isp.c:679-680`). Binding/match table (`yaml:20-22`, `isp.c:1421-1423`) claim support the driver lacks.
4. **High [V code / P effect] stop vs IRQ race with power-off**: the handler reads/acks INT_STATUS before
   `isp->lock` (`isp.c:197-203`); stop (`:722-739`) masks, unlocks, then `hw_power_off()` (reset, clocks,
   pm_runtime_put) with no `disable_irq()`/`synchronize_irq()`; a waiting handler then touches
   `ISP_CH_AHB_CFG0` (`:239,:255`) and INTER_STAT0-2 (`:260-266`) on a gated block. PREEMPT_RT makes the
   window wide. The TDM handler writes INT_STATUS0 when `!tdm_active` (`:292-295`).
5. **High [V/P] TDM RX buffers freed while DMA may use them**: `tdm_rx_stop()` only writes RX_CFG0=0
   (`isp.c:490`), `tdm_free_ch_bufs()` follows (`:741`). The vendor waits up to 100 ms for TX_FRM_DONE
   (`vin_tdm.c` stop ~1203-1225) and for the ISP to leave PRO0/PRO1/WRITE_SDRAM/FINISH_END_WAIT
   (`sunxi_isp.c:1006-1020`). With the other channel streaming: DMA use-after-free.
6. **High [P] stale TDM RX address-ring entries on restart**: the vendor pushes exactly 16 words to
   TDM_RX_CFG2 (n addresses + 16-n zeros, `vin_tdm.c:475-481`); we push 2 (`isp.c:456-458`). The ring
   pointer is reset only by RST_BUS_CSI (shared, stays deasserted), so a restart can write into the previous
   session's freed buffers.
7. **High [V] ISP sink format never propagated or validated; default Bayer order wrong**: default GBRG10
   1920x1080 (`isp.c:1269-1273`); OV5647 is BGGR10, IMX214 RGGB10. No link_validate on bridge→ISP
   (`sun6i_csi_bridge.c:710-715`); correct colours depend on userspace media-ctl. The Phase 1 magenta cast
   fits a wrong Bayer phase [P]. AE/AF/AWB/HIST windows stay at vendor 1080p values (`_tbl.h:119,131-132`).
8. **Medium [V] TDM FIFO depths from the wrong SoC branch**: ours 16/256 (`_tdm.h:120-121`) = SUN55IW3/
   SUN60IW1; A733 (SUN60IW2) MAX_TX 64/320, MAX_RX 64/880, offline TX max, RX0/1 32/440, fifo_mode, TX id0
   depth (`tdm200_reg.h:31-35`, `vin_tdm.c:1063-1083,669-686`).
9. **Medium [V] GLOBAL_CFG1 shift bug**: `(val & ~((0x3<<4)|(0x7f<<8))) | (3<<4) | (5<<8)`
   (`isp.c:532-535`) vs fields speed_mode[2:0], last_blank_cycle[6:4], dbg_out_sel[12:8]: 0x53 → 0x573
   (blank 7 instead of 5, dbg_out_sel 5).
10. **Medium [V/P] ISP/CSI clock coupling can starve a RAW camera; CLK_ISP rate never set**: sync_isp_clk
    moves parser/post to CLK_ISP for the first NV12 user (`a523csi.c:603-612`), back only at top refcount 0
    (`:675-687`); NV12 A + RAW B, A stops → ISP gates CLK_ISP (`isp.c:738-739`) while B runs from it. DT
    sets only CLK_CSI 600 MHz (`dtsi:1027-1029`).

## 2. Findings by dimension

Hardware vs vendor: H1-H3 (above); H4 no ISP-idle/TX_FRM_DONE wait before stop (`isp.c:717-744`);
H5 RX ring (above); H6 GLOBAL_CFG1; H7 FIFO depths, no RX data FIFO clear at TDM start; H8 stats: vendor
rotates SAVE_ADDR at every PARA_LOAD (data lands one PARA_SAVE after LOAD_SET, READY one later,
`vin_h3a.c:386-478`); we copy one save_buf the HW rewrites every frame (tearing + ambiguous frame
association); H9 stats windows fixed at 1080p; H10 no error recovery (vendor `__sunxi_isp_reset_v3` on
FRAME_LOST, per-bit status clear, `sunxi_isp.c:2850-2861`); H11 vendor supports 4 virtual channels, online
mode default, ISP `iommus = <&mmu_aw 2 1>`; we use 2 channels, offline, no IOMMU (record as a design
decision); H12 TOP_CFG0 written whole (vendor RMW); H13 extra RX0/RX1/TX FRM_DONE IRQs only for counting;
H14 2 RX buffers (vendor 3 above 30 fps); H15 `ISP_LOAD_D3D_CFG0` = 0x134 duplicates BYPASS1 (vendor
+0x320), D3D_EN via magic BIT(5). Info: default table identical to the vendor `isp_default_reg[]`
(SUN60IW2 row, all 1024 words); IRQ enable set and stream-on order match the vendor (except CEM_UPDATE /
per-PARA_LOAD table flags); stats offsets AE 0x100, AWB 0x4080, HIST0 0x5a80 agree.

Feature coverage: hardware blocks WDR, DPC, CTC, GCA, D2D/D3D NR, BLC, WB, DG, RSC/LSC, MSC, PLTM, LCA,
sharpen, CCM, CNR, DRC, gamma, CEM; stats AE, AF, AWB, AFS, HIST0/1, PLTM. uAPI programs BLC (off by
default, vendor value -64 @12-bit is right), WB (on, Q8: guide §9.3 "0x0400 = 1.0" is wrong), CCM (off),
gamma (on, ~γ2.0; LUT packing inferred [P]). Everything else off with zeroed tables: output = demosaic + WB
+ gamma, no NR/sharpen/LSC. Stats: AE real (windows 1080p), AWB/HIST0 off, AF/AFS/HIST1/PLTM unused.
Nothing tuned for OV5647/IMX214 (Radxa `allwinner-isp6xx` has an IMX214 tuning header).

Concurrency: C1 stop/IRQ race (fix: check streaming under the lock before MMIO; synchronize/disable IRQs
before power-off); C2 TDM free without quiesce; C3 `remove()` does not stop streaming, frees DMA buffers
with devm IRQs live, meta vdevs use `video_device_release_empty` in devm memory (UAF on open fd at
unbind); C4 IRQF_SHARED with no other user of SPI 129/130/134: drop it; C5 `init_load_buffer` (2 x 30 KB +
1024 int_sqrt) under spin_lock_irqsave; C6 set_fmt ACTIVE accepted while streaming; C7 `tdm_offline` 0644
can mix modes between channels, online with 2 channels not rejected; C8 `params_pending` dead flag. Buffer
lists/refcounts/probe unwind otherwise consistent.

V4L2/MC: ISP subdev has no entity.ops (bridge→ISP link never validated; link ENABLED but not IMMUTABLE);
bridge error path leaks the CSI IRQ enable (`sun6i_csi_bridge.c:478-484`); stop order inverted vs vendor
(vendor: TDM_RX, CSI, MIPI, sensor, ISP, capture, `vin.c:1390-1392`); meta pads report Bayer/UYVY
formats inconsistently; a restart re-runs init_load_buffer and drops earlier params (vendor keeps
load_shadow). A dma-contig stats queue with SAVE_ADDR = vb2 buffer would fix H8 and the IRQ memcpy.

Power/clocks: IRQ access after power-off (C1); clocks/reset by hand in s_stream, no dev_pm_ops (system
suspend while streaming [P]); probe continues with isp_ver=0 silently on failure; shared reset means the
ISP is never really reset between sessions while the CSI is active (why H5 matters); 32-bit DMA mask with
34-bit register reach.

uAPI: no size/reserved fields (any new block = V2); 6 KB gamma always carried; values silently masked; no
way to enable/configure stats blocks or windows; no zone geometry; AF/AFS/HIST1/PLTM missing; units and
endianness undocumented.

DT binding: clocks minItems 2 without reason; port@1 described but unused; channel@1 without reg and no
#address-cells (dtc W=1 warning [P]); resets not required; no iommus; sun55i-a523-isp listed though H3.

Style: sparse address-space warnings from readl/writel on coherent DMA memory [P]; table defined in a
header; dev_info with register reads at every TDM stop and probe; Kconfig lacks
`depends on ARCH_SUNXI || COMPILE_TEST` and OF.

Six-tier status: T1 DT FAIL, T2 hardware invariants FAIL, T3 unwind/lifetimes FAIL (C3), T4 lifecycle
races FAIL (C1, C2), T5 done in the prior report, T6 no decision conflicts. Verdict: ACTION REQUIRED.

## 3. Earlier reports
Confirmed and extended: IRQ while unpowered (real stop-time race, not only DEBUG_SHIRQ; IRQs not actually
shared); stats tearing (vendor three-state pipeline). Corrected: "HIST_EN stalls" was AFS (bit 27); "AWB
enabled in default table" is false. Confirmed: unknown code → GBRG, and the default is wrong for both
sensors; dtbs_check failure.

## 4. Vendor does X, we don't
1 wait for ISP idle before stop (matters); 2 wait TX_FRM_DONE before freeing RX buffers (matters); 3 fill
the RX ring to 16 (likely matters); 4 rotate SAVE_ADDR, deliver only READY stats (matters for 3A); 5 A733
TDM FIFO depths/fifo_mode (medium); 6 clear RX data FIFO at start (low); 7 FRAME_LOST recovery (medium,
long runs); 8 per-bit error clear (low); 9 CEM_UPDATE / table flags per PARA_LOAD (needed once CEM/LSC
tables load); 10 RX buffer count by fps (low); 11 LBC-compressed TDM RX (bandwidth, ~2x DDR traffic [P]);
12 keep user params across restarts (low); 13 stop order input first, ISP before capture (medium);
14 reject 2 channels online (low); 15 4 virtual channels + IOMMU (design choice); 16 per-sensor tuning
(feature gap).

## 5. Fix plan (priority, effort)
1. (S) H1: AFS BIT(27), HIST0 BIT(28), HIST1 BIT(29); enable AWB + HIST0 at init; fix comment and debug log; retest HIST0.
2. (S) H6, H2: GLOBAL_CFG1 masks; A523 override to load[88] or drop A523 (H3).
3. (M) C1, C4, H4, C2: drop IRQF_SHARED; handlers read nothing unless streaming/tdm_active under the lock; stop: clear cap_en, poll INTER_STATUS1 ≤100 ms, stop RX, poll TX_FRM_DONE, synchronize/disable IRQs, then top-off, power-off, free.
4. (S) H5: push 16 RX addresses (n real + zeros); silicon check: restart ch0 while ch1 streams with KASAN.
5. (M) format: init_state + init_finalize + state formats; clamp to 10-bit Bayer, even sizes, ≤ ISP_MAX_SIZE; link_validate; IMMUTABLE bridge→ISP link; windows from the format.
6. (M) bridge error path (irq_disable) and vendor stop order.
7. (M) CLK_ISP rate (assigned-clocks or clk_set_rate); CCU_MODE sync follows ISP power, not top refcount.
8. (M) SUN60IW2 FIFO depths, fifo_mode, id0 depth; RX FIFO clear; drop FRM_DONE IRQs; 3 buffers > 30 fps.
9. (L) stats on dma-contig with SAVE_ADDR rotation (vendor three-state); params kernel shadow (TOCTOU).
10. (M) remove() stops streaming; refcounted video_device release; runtime PM callbacks; system sleep ops.
11. (M) binding/DT fixes; drop A523 compatible until modelled.
12. (L) uAPI redesign (v4l2-isp extensible, stats enable/windows, typed stats); FRAME_LOST recovery.
13. (XL) features: BLC default on; LSC/DPC/NR/sharpen/CCM from Radxa IMX214 tuning (licence check).

## 6. Owner questions (yes/no)
1. Drop `allwinner,sun55i-a523-isp` from binding and driver until the T527 register map is implemented?
2. Offline TDM with 2 virtual channels and no ISP IOMMU as the recorded design (DESIGN_DECISIONS.md)?
3. Move stats to dma-contig with hardware SAVE_ADDR rotation instead of the IRQ memcpy?
4. Keep `sync_isp_clk` as a module parameter, or fix the sync/async choice with CLK_ISP set in DT?
5. Keep the last user params across a stream restart (vendor load_shadow)?
6. Enable BLC by default (vendor −64 @12-bit) for OV5647 and IMX214?
