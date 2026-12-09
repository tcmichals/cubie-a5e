# Camera/ISP/encoder drivers: ours (A733) vs mainline references (2026-12-09)

Source reading only of `linux-cubie` `a7a_remoteproc_camera_usb` @ `a88b9606b9e1`; nothing built
or run. [P] = predicted from source, [UNVERIFIED] = not checked. Abbreviations: `isp.c` =
`drivers/media/platform/sunxi/sun60i-isp/sun60i_isp.c`, `a523csi.c` =
`sun6i-csi/sun55i_a523_csi.c`, `bridge.c`/`capture.c` = `sun6i_csi_bridge/capture.c`, `mcsi2.c` =
`sun6i-mipi-csi2/sun6i_mipi_csi2.c`, `dphy.c` = `drivers/phy/allwinner/phy-sun55i-a523-mipi-dphy.c`,
`uapi.h` = `include/uapi/linux/sun60i-isp-config.h`. References: rkisp1, Arm mali-c55, Amlogic C3
ISP, Raspberry Pi rp1-cfe/PiSP, bcm2835-unicam, imx-mipi-csis/imx8-isi, staging sun6i-isp; encoder
vs chips-media wave5 (this tree has no stateless H.264/HEVC encode uAPI; Hantro is JPEG-only). The
tree has the generic extensible ISP params framework (`v4l2-isp.c`, `include/uapi/linux/media/v4l2-isp.h`,
`v4l2-isp.rst`), used by rkisp1 (ext params), mali-c55 and C3.

## 1. Comparison

| Feature | Ours | References |
| :--- | :--- | :--- |
| MC topology | sensor → mcsi2 → csi-bridge → capture; bridge source also linked to ISP pad 0 (`bridge.c:710-715`); ISP 4 pads (`isp.c:1254-1257`) but **ISP source pad never linked**; capture stays linked to the bridge (`capture.c:1058-1063`); ISP use chosen by capture pixelformat NV12 (`bridge.c:422-428`, `a523csi.c:417,593`) | real links ISP → resizer → capture, params/stats nodes (rkisp1.dot, mali-c55-graph.dot, rp1-cfe.dot) |
| Routing / streams | none; VC demux hard-coded per dma_id (`a523csi.c:412-418`) | rp1-cfe streams + set_routing (`csi2.c:398,477-514`); imx8-isi crossbar |
| Stream start | legacy `.s_stream`; **the CSI bridge starts the ISP** (`bridge.c:481-487`), inverted order | `enable_streams` (mali-c55 `:318-350`), pipeline start from capture |
| Subdev state | ISP keeps format in `ch->format` (`isp.c:1267-1271`), no init_state/init_finalize | rkisp1 `init_state` + `init_finalize` (`rkisp1-isp.c:550,1024,1054`) |
| Format propagation | ISP `set_fmt` accepts any code/size (`isp.c:808-831`); unknown code → GBRG silently (`:279-280`); TRY not propagated; `enum_mbus_code` YUYV8_1_5X8 (`:774`) vs `get_fmt` UYVY8_1X16 (`:802-803`); meta pads not METADATA_FIXED | clamp + propagate, METADATA_FIXED on meta pads (`rkisp1-isp.c:489,596`, `mali-c55-isp.c:477-482`) |
| Selection | none on ISP; VIPP scaler/crop not exposed; capture link_validate rejects any size change (`capture.c:916-922`) | crop/compose on ISP and resizers |
| link_validate | ISP none; capture lets an NV12 node validate against a RAW bridge (`capture.c:934-938`) | rkisp1 `:897-912`, mali-c55 `:491-504` |
| Params uAPI | fixed `sun60i_isp_params_cfg` (`uapi.h:74-92`), 4 blocks (BLC, WB, CCM, gamma), version + bitmasks, no block headers; header in `include/uapi/linux/` | v4l2-isp extensible params (mali-c55 `params.c:490,543`, C3, rkisp1 ext `videodev2.h:877`); headers under `linux/media/<vendor>/` |
| Params validation | `buf_prepare` checks size only (`isp.c:961-974`); wrong version ignored at apply (`:64-65`) but buffer returned DONE (`:185-187`); no range checks | rkisp1 copies to a kernel shadow (`kvmalloc`, `params.c:2616-2636`) and validates in buf_prepare (`:2656-2701`) |
| Params apply / frame association | **parsed in the hard IRQ straight from the user-mapped vmalloc buffer** (`isp.c:174-183`, memops `:1047`): TOCTOU; 30 KB uncached load-buffer memcpy (`:178`) + 1024-entry gamma loop (`:145-155`) in the IRQ; buffer `sequence = frame_count` undefined meaning (`:185`) | rkisp1 applies a kernel copy; `sequence = frame_sequence + 1` documented (`params.c:2301-2307`) |
| Stats uAPI | opaque arrays `ae[864]`, `awb[6144]`, `hist0[1024]` (`uapi.h:94-112`), layout undocumented | typed, documented structs (metafmt-rkisp1.rst, mali-c55-config.h) |
| Stats handling | hard IRQ memcpy ~8 KB from uncached `save_buf` that HW rewrites next frame (`isp.c:219-228`) [tearing UNVERIFIED]; `frame_id = frame_count` vs `sequence = frame_count - 1` off by one (`:219` vs `:232`); dropped silently when no buffer queued | rkisp1 reads regs in ISR, `sequence = frame_sequence`; C3 DMAs stats into the vb2 buffer (`c3-isp-stats.c:19-49`) |
| Shared frame counter | none: capture `state->sequence` (`capture.c:532-539`) vs ISP `frame_count` (`isp.c:207`) | one `frame_sequence` for capture/params/stats (rkisp1 `:967,1096`, mali-c55) |
| Timestamps | `ktime_get_ns()` at VSYNC/complete (`capture.c:520`); separate calls for stats/params (`isp.c:186,233,672`) | frame-start based (unicam `:791-796`) |
| FRAME_SYNC event | none | rkisp1 `:994-1099`, mali-c55 `:395-407`, cfe `:622,1686`, unicam `:706,2075` |
| Error reporting | CSI DMA: all but FRAME_DONE/VSYNC acked silently (`a523csi.c:72-93`, mask `:51`); CSI-2: no IRQ, error bits defined but unused (`sun6i_mipi_csi2_reg.h:31-51`); ISP: `dev_warn_ratelimited` only (`isp.c:259-267`); no VB2_BUF_STATE_ERROR while streaming | rkisp1 debugfs counters (`rkisp1-debug.c:199-222`); rp1-cfe per-VC/DT tables (`csi2.c:173-189`), ERROR buffers (`cfe.c:645`); imx-mipi-csis event counters + log_status (`:240-247,891,1231`) |
| Runtime PM | pm_runtime_enable, manual clocks/resets in s_stream (`isp.c:562-610`); no dev_pm_ops, no system sleep (`:1428-1435`) | rkisp1-dev `:310-358`, mali-c55-core `:675-766`, cfe |
| IRQ while unpowered | ISP/TDM IRQs requested IRQF_SHARED at probe with clocks off (`isp.c:1218,1354`); handler reads status unguarded (`:197`); TDM handler writes when !tdm_active (`:292-294`) [P]: violates the A733 register-access rule | handlers guard on power state |
| IOMMU | not used, 32-bit DMA mask (`isp.c:1369`), bypass by firmware | `iommus` in binding (rockchip-isp1.yaml:63) |
| Test pattern | no receiver TPG; sensor patterns (imx214.c:184-245, ov5647) unused; parser TPG [UNVERIFIED] | mali-c55 TPG subdev (`mali-c55-tpg.c`) |
| Module parameters | `tdm_offline` (`isp.c:40-43`), `sync_isp_clk` (`a523csi.c:580-583`), `a733_quirks`, `ddr_mode` (`cedrus_enc.c:62-77`) | none (debug-only at most) |
| debugfs / trace | none | rkisp1 debugfs; rp1-cfe tracepoints (`cfe-trace.h:16-109`) |
| KUnit | none | none found in media platform drivers (grep) |
| uAPI docs / MAINTAINERS | none (no metafmt rst, no admin-guide, no MAINTAINERS) | metafmt + admin-guide per driver |
| DT bindings | only `allwinner,sun60i-a733-isp.yaml`, mismatching the DT (1 reg/1 irq, no names, no channel@1, additionalProperties false, A523 CCU header in example: `:24-28,74` vs `sun60i-a733.dtsi:1100-1144`); none for A523 CSI, CSI-2, D-PHY, VE encoder | complete |
| Multi-camera | 2 ISP channels on TDM200, refcounted (`isp.c:621-707`), path fixed by DT/dma_id, no sync/timestamp correlation | streams API (cfe), ISI crossbar |
| libcamera | out-of-tree pipeline handler + IPA; AWB not closed-loop | upstream for rkisp1, mali-c55, rpi, imx8-isi |
| Encoder | stateful-style controls in staging stateless cedrus; H.264 fixed QP only, RC registers zero (`cedrus_enc_h264.c:1328-1334`), no BITRATE controls; H.265 frame-level CBR/VBR/CQ in software (`cedrus_enc_h265.c:385-387,662-671`); KEY/PFRAME flags (`h264.c:1422-1425`); encoder_cmd (`cedrus_proc.c:619-634`); watchdog → ERROR (`cedrus.c:154-169`); no request API [P] | wave5 CBR/VBR (`wave5-vpu-enc.c:768-773`) |

## 2. What a maintainer would flag

### (a) Correctness / robustness
1. **Params read from user memory in the hard IRQ (TOCTOU)**: `isp.c:174-183` (+ `:657-668`), vmalloc memops `:1047`. Fix: kernel shadow copy + validation in buf_prepare (rkisp1 `params.c:2616-2636,2656-2701`); IRQ applies the shadow.
2. **Heavy work in the hard IRQ under spin_lock**: 30 KB uncached load-buffer memcpy (`:178`), gamma loop (`:145-155`), 8 KB stats copy (`:219-228`). Fix: build the load buffer in buf_prepare/worker; DMA stats into the vb2 buffer (C3) or ping-pong save buffers. Stats tearing [UNVERIFIED].
3. **IRQ handlers touch registers while possibly unpowered** (`:197`, `:292-294`, shared IRQs at probe `:1218,1354`) [P]: guard with a power flag / `pm_runtime_get_if_active()` or non-shared IRQs.
4. **Errors invisible to userspace**: CSI DMA error bits dropped (`a523csi.c:72-93`); no CSI-2 IRQ though error bits exist (`sun6i_mipi_csi2_reg.h:31-51`); ISP warning only (`isp.c:259-267`); no VB2_BUF_STATE_ERROR while streaming.
5. **No shared frame sequence** across capture/params/stats (`capture.c:532-539`, `isp.c:207`); stats frame_id vs sequence off by one (`:219` vs `:232`); params sequence undefined (`:185`). Per-frame 3A cannot be proven without it.
6. **Unchecked formats**: `set_fmt` accepts any code/size (`:808-831`), unknown Bayer → GBRG (`:279-280`), enum vs get_fmt mismatch (`:774` vs `:802`); TDM buffers sized from unvalidated `ch->format` (`:629-631`), so 0x0 or huge sizes reach DMA allocation and registers [P].
7. **Wrong-version params silently ignored but returned DONE** (`:64-65`, `:185-187`): return -EINVAL from buf_prepare.
8. **D-PHY**: settle time fixed 0x28 regardless of hs_clk_rate (`dphy.c:79`); combo-top refcount is a driver-global atomic_t, not per instance, no on/off locking (`:94`) [P].
9. **Data path chosen by pixelformat, not by media links** (`bridge.c:422-428`, `capture.c:934-938`, ISP source unlinked): media-ctl graph does not match the hardware path; link_validate cannot catch a mismatch.

### (b) Testability: needed so tests can prove each block
1. CSI-2 error counters (CRC, ECC, EOT, line/frame sync, FIFO overflow) via log_status/debugfs (imx-mipi-csis `:240-247,1231`, rp1-cfe `csi2.c:173-189`).
2. CSI DMA overflow / frame-lost counters and ERROR buffers (`a523csi.c:72-93`); TDM rx_fe readable at runtime (debugfs), not only the stop-time dev_info (`isp.c:477-488`).
3. `V4L2_EVENT_FRAME_SYNC` with a shared frame_sequence (rkisp1 `:994-1099`), so params N / stats N / capture N can be lined up.
4. Documented sequence/timestamp semantics; start-of-frame timestamps (unicam `:791-796`) for dual-camera sync analysis.
5. Typed stats layout instead of opaque arrays (`uapi.h:94-112`), so tests decode AWB/HIST independently of the IPA.
6. Test-pattern path: sensor `V4L2_CID_TEST_PATTERN` in the test flow; check for a parser TPG [UNVERIFIED].
7. ISP subdev v4l2-compliance-clean: init_state, init_finalize, clamping, METADATA_FIXED meta pads [P: TRY/format tests likely fail today].
8. Tracepoints for buffer queue/complete and frame start/end (rp1-cfe `cfe-trace.h`).
9. H.264 rate control (BITRATE, BITRATE_MODE); fixed QP only today (`cedrus_enc_h264.c:1328-1334`).

### (c) Upstream acceptance
1. Params uAPI → v4l2-isp extensible format (`v4l2-isp.h`, mali-c55, C3, rkisp1 ext); header under `include/uapi/linux/media/allwinner/`.
2. uAPI docs: `metafmt-sun60i-isp.rst`, admin-guide rst + dot, MAINTAINERS (the staging sun6i-isp TODO.txt lists exactly these as unstaging requirements).
3. Upstream libcamera support (pipeline handler + IPA) is the de facto bar; ours is out of tree, AWB open loop.
4. DT bindings: fix the ISP binding (names, channel@1, ports, CCU header); add bindings for sun55i-a523-csi, -mipi-csi2, -mipi-dphy, sun60i-a733-video-engine-enc; dtbs_check predicted to fail [P].
5. Modern subdev API: state-based formats, enable_streams, streams API/routing for the TDM VCs, normal start order (capture → ISP → CSI → sensor) instead of the bridge starting the ISP (`bridge.c:481-487`).
6. Remove configuration module parameters (`isp.c:40-43`, `a523csi.c:580-583`, `cedrus_enc.c:62-77`).
7. Runtime PM callbacks (dev_pm_ops runtime + system sleep) instead of clocks in s_stream (rkisp1-dev `:310-358`, mali-c55-core `:675-766`).
8. Encoder placement: stateful-style encoder with in-kernel SPS/PPS and RC in staging stateless cedrus will be questioned (no upstream stateless encode uAPI; Bootlin base not mainline); `a733_quirks` module parameter will not be accepted [P].
9. D-PHY style: space-indented blocks (`dphy.c:101-136`) fail checkpatch.
10. IOMMU: references declare `iommus`; firmware bypass + 32-bit mask (`isp.c:1369`) needs a stated reason or IOMMU support (check DESIGN_DECISIONS.md).

## 3. Unverified / predicted
Stats tearing and save_buf rewrite timing (silicon); unpowered register access from the shared IRQ
(depends on CONFIG_DEBUG_SHIRQ / actual sharing); v4l2-compliance outcome for the ISP subdev and meta
nodes (no saved output); CSI parser TPG (vendor BSP not checked); request API on the cedrus encode
path; absence of KUnit in reference media drivers (grep only).
