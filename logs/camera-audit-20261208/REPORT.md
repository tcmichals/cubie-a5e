# Camera / ISP / V4L2 / DMA-BUF / encoder audit (2026-12-08)

Read-only audit against the owner's camera test-program prompt (Phase 1: inventory and
evidence check). Nothing was built or run; "predicted" = from source only.
Trees: `cubie-a5e` main @ `bd1480a`; `linux-cubie` `a7a_remoteproc_camera_usb` @ `a88b9606b9e1`
(A733); `linux-v4-71` `cubie-linux-7.1` @ `7fe4eb19f9f0` (A5E). Evidence levels: board (dated
TODO/guide/debug-log/logs result), build, source, none. Most A733 camera board evidence exists
only as text (CUBIE_A7A_DEBUG_LOG.md §17, TODO.md); raw artefacts are archived only for the
encoder (`logs/a7a-ve-enc-20261114/`).

## 0. Main findings

1. **T527 ISP: no implementation or evidence found in these trees** (owner says it is
   implemented: location needed). Guide Phase 6 unticked (CAMERA_V4L2_GUIDE.md:174-179); TODO.md:200,
   :202 and README.md:24,:33 say T527 pending. Only T527 ISP code: `allwinner,sun55i-a523-isp`
   compatible + 4 override words (`sun60i_isp.c:50-56,1421-1423`), on the A733 branch only.
   `cubie-linux-7.1` has no `sun60i-isp`, no A523 D-PHY driver, no camera DT nodes;
   `cubie_a5e/linux.config` has no ISP, D-PHY, OV5647, Cedrus or DMABUF_HEAPS options.
2. **The "zero-copy CSI → Cedrus" H.264 proof encoded raw Bayer as NV12**: `csi_enc_zerocopy.c:88`
   SGBRG10 capture, `:117` given to the encoder as NV12; TODO.md:211 calls it "live camera pipeline
   verified"; the encoder guide's own plan (:500-508) required a "RAW-as-luma, test-only" label. Later
   ISP-NV12 → H.264/H.265 runs (guide :793, VE guide :657,:665) used tools not in the repo.
3. **The "camera → NPU zero-copy" test never captures a frame**: `npu_v4l2_dmabuf_test.c` does
   REQBUFS + EXPBUF but no STREAMON/DQBUF, fills the buffer with memset (:268-277), and silently falls
   back to a CMA buffer when /dev/video0 is missing (:251-258), still printing PASS.
4. **AWB is not closed-loop**: the libcamera IPA takes WB gains only from the app's ColourGains;
   `a733-isp-3a` queues one fixed WB buffer (:211-216). "Closed-loop AE/WB" (TODO.md:1494,1497, guide
   :807) is AE only; Phase 4's exit criterion (guide :124) is ticked at :170 without it.
5. **`testing/test_a7z_validation.py` passes on weak evidence**: 3A test has no convergence check;
   "Cedrus H.264/H.265 M2M" only lists formats; Wi-Fi passes without an IPv4 address; media-ctl and
   set-format errors are ignored.
6. **ISP binding vs DT** (`dtbs_check` predicted to fail): binding allows one reg, one interrupt, no
   reg-names/interrupt-names/channel@1, additionalProperties: false
   (`allwinner,sun60i-a733-isp.yaml:24-28,74`; example includes the A523 CCU header); DT has 2 reg,
   3 interrupts, channel@1 (`sun60i-a733.dtsi:1100-1144`). No bindings for sun55i-a523-csi,
   -mipi-csi2, -mipi-dphy, sun60i-a733-video-engine-enc.
7. **CSI-2 / CSI DMA errors are invisible**: the CSI IRQ handler acts only on FRAME_DONE/VSYNC; the
   other enabled bits (mask 0x002f00c7) are cleared silently (`sun55i_a523_csi.c:72-93`); no CSI-2
   error counters. "0 FIFO errors in dmesg" (TODO.md:211) cannot fail. Only real counters: TDM frame
   counts and rx_fe at stream stop (`sun60i_isp.c:478-488`).
8. **The camera guide contradicts itself**: :86 "Status (2026-11-09): not started"; Phases 1-3
   unticked (:138-162) while Phase 4 and TODO.md:205-207 are ticked; §7 (:505,:508) "ISP: none yet",
   "H.264 encoder: none yet"; §9.1 clocks/reset/IOMMU differ from the DT.

## 1. Pipeline maps

### 1.1 A733 (A7A, A7Z v2), linux-cubie

| Block | DT | Driver | Evidence |
| :--- | :--- | :--- | :--- |
| OV5647 (A7A, 2 lanes) | overlay `cubie-a7a-ov5647.dtso`, i2c3 0x36, fixed 25 MHz, pwdn PE8 | mainline ov5647.c + `928a9c657b3f` (hblank), `eb680fc2b40b` (default mode) | board: RAW 1080p30 300 frames (`logs/a7a-test-20261111/RESULTS.md:39`); ISP NV12 15 frames (guide :792) |
| IMX214 ×2 (A7Z, 4 lanes) | overlay `cubie-a7z-imx214.dtso:83-146`, i2c3/i2c4 0x10, raw `<&ccu 260/259>` clocks, one GPIO regulator for all supplies, 600 MHz link | mainline imx214.c, DW9714 VCM | board (text only): probe, 4-lane 1080p ~47-48.65 fps RAW and NV12 (TODO.md:1486,1491-1492; debug log §17) |
| D-PHY | `dphy0@5810100`, `dphy1@5810200`, sun55i-a523-mipi-dphy (dtsi:935-981), combo-top, PD_VI, no clocks/resets | project `phy-sun55i-a523-mipi-dphy.c` (379 lines) | board; no binding |
| MIPI CSI-2 | `mipi0@5811000`, `mipi1@5811400`, sun55i-a523-mipi-csi2, no IRQ | mainline sun6i_mipi_csi2.c + A523/A733 support; no error counters | board; no binding |
| CSI parser / CSI_TOP / CCU / VIPP / BK DMA | `csi@5800800` SPI 117 (CLK_CSI 600 MHz), `csi1@5831000` SPI 118; bus/top/mbus clocks, RST_BUS_CSI, PD_VI; IOMMU master 1 bypassed by boot firmware, no `iommus` | project `sun55i_a523_csi.c` (708 lines) on mainline sun6i_csi | board single and dual; no binding |
| TDM200 | inside the ISP node: reg "tdm" 0x05908000, SPI 134; `tdm_offline` default true | sun60i-isp | board: TDM frame counters (TODO.md:1495-1496) |
| ISP 602 ch0/ch1 | `isp@5900000` sun60i-a733-isp + `channel@1`; CLK_ISP, CLK_MBUS_ISP, CLK_BUS_CSI; RST_BUS_CSI (shared); SPI 129/130; IOMMU master 2 bypass | project `sun60i-isp/` (~2160 lines) | board: version 0x00602100 (TODO.md:193), dual NV12 100/100, stats frame_id 1..3 (§17.2) |
| VIPP / scaler | programmed from the CSI glue, no subdev or crop/scale API | — | board: 1:1 NV12 only |
| Capture DMA / VB2 | — | sun6i_csi_capture.c dma-contig, MMAP+DMABUF, min_queued_buffers 2, monotonic timestamps, sequence counter (:1008-1013, :520-538); CMA 128 MB, DMABUF_HEAPS_CMA | board |
| libcamera | — | project patch (1272 lines): pipeline handler + IPA | board: OV5647 single camera only |
| VE encoder | `video-codec@1c10000` sun60i-a733-video-engine-enc, SPI 48, PD_VE_ENC, PLL_VE1, IOMMU master 3 bypass | staging cedrus + Bootlin encoder base + project H.264/H.265 | board: synthetic 1080p H.264 78.3 fps (RESULTS.md:383-412); ISP → H.265 text only |
| NPU consumer | etnaviv | — | camera frame → NPU: none |
| Display | none in sun60i-a733.dtsi | — | — |

Board enables: A7A `sun60i-a733-cubie-a7a.dts:262-280`, A7Z `sun60i-a733-cubie-a7z.dts:250-282`;
overlays per board in `cubie_a7a/config.txt:16-17`.

### 1.2 T527 (A5E), cubie-linux-7.1

Sensor: no DT node, no camera overlay (only `vcc-mipi-cam`, `sun55i-a527-cubie-a5e.dts:248`);
kernel config has IMX219/OV5640/OV5648/IMX477 but not OV5647 (`linux.config:25-28`). D-PHY: none.
CSI-2/CSI: no DT nodes; A523 compatibles only on the A733 branch (`sun6i_csi.c:472`,
`sun6i_mipi_csi2.c:973`); vendor values in guide :475-480 (CSI0 SPI 130, MIPI0 SPI 137, vinc00 SPI 122,
4 CSI + 4 MIPI). ISP 601: no DT node; A523 variant on the A733 branch only, override words without a
source; vendor: SPI 133, IOMMU master 0. VE: none; `cedrus_variant_sun55i_a523` exists on the A733
branch (`cedrus.c:665-672,746-747`), Cedrus not enabled in the A5E config. `docs/buildroot/CameraTesting.md`
is generic IMX219 text with wrong entity names.

A733 vs T527: T527 IRQs 4-5 higher; ISP IOMMU master 2 vs 0; 3 vs 4 CSI/MIPI receivers; ISP 602 vs
601; VE separate encoder at 0x01C10000 vs combined VE at 0x01c0e000. Guide §6 rows for the T527 still
"not checked" (:482-484).

## 2. Stale, contradictory or unsupported claims

CAMERA_V4L2_GUIDE.md:
1. :13, :771 ISP `iommus=<&mmu_aw 2 0>`: DT has no iommus (bypass).
2. :16 IMX219/IMX477/OV5647 on 15/22-pin: actual OV5647 and IMX214 ×2 (31-pin).
3. :25 "ISP 5.0": it is ISP 602.
4. :44-48 entity "sunxi-csi" does not exist.
5. :86 "not started", Software ISP: superseded.
6. :136-137 0.10/0.11 unticked though the driver exists.
7. :138-162 Phases 1-3 unticked and exits not shown met (300 frames asked, 15 recorded; colours and
   CPU-vs-SoftISP no evidence; `v4l2-compliance -m` never run; WB-in-2-frames no evidence; lens-cover AE
   approximated by a dark-room ramp).
8. :124 vs :170 AWB not automatic, Phase 4 exit not met as written.
9. :174-179 Phase 6 (T527) has no status.
10. :412-416 open questions (VIPP bypass, GBRG order, zero-table frame) unanswered.
11. :470 version register "still to read": read 2026-11-15 (:412).
12. :484 T527 CSI/MIPI "not checked".
13. :505-508 §7 table stale (ISP none, IOMMU none, Software ISP, H.264 none); lacks sun60i-isp, TDM200,
    csi1, IMX214, H.265.
14. :514-523 §8 camera choice omits IMX214.
15. :767-770 §9.1 CLK_ISP_MOD 0x0A00, RST_BUS_ISP vs DT CLK_ISP/CLK_MBUS_ISP/CLK_BUS_CSI/RST_BUS_CSI
    (§5.4 puts the ISP clock at 0x1860).
16. :776 diagram 2-lane CSI → ISP; A7Z uses 4 lanes via TDM200.
17. :793 EXPBUF ISP → Cedrus tool not in the repo.
18. :797 "GB10 0 CSI IRQs" probably fixed by `151bd935aec5`, not marked.
19. :807 WB gains "queued each frame": fixed after the first buffer.
20. :808 "13.9 % CPU" has no script or log.

TODO.md:
21. :15 status matrix (27.22 FPS; next items done); no A5E row.
22. :58-60 A5E section lists A7A work, "ISP 5.22".
23. :65 `CONFIG_VIDEO_OV5647=y` claimed for the A5E: not in its config.
24. :84 still Software ISP.
25. :193/:200/:201/:202 contradict (Phases 1-4 complete vs "Next: Phase 0 → 1" vs "Phase 6 not now").
26. :205-207 "v4l2-compliance 49/49" for three phases, no saved output.
27. :208 Phase 4 verified on OV5647 only, undated.
28. :211 RAW-as-NV12 input; "0 dropped" never measured (no sequence check); "0 FIFO errors" cannot fail.
29. :212 `csi_enc_zerocopy_null` not in the repo; RESULTS.md:425 shows ~6.8 % of a core for the writing variant.
30. :223-226 stale (`/dev/video-enc`, m2m encoder already done; GStreamer never run).
31. :1283-1290 vendor-BSP text only.
32. :1472 vs :1494 different /dev/videoN numbers (probe order).
33. :1494 "AE/WB closed-loop" is AE only; rc=0 is not convergence.
34. :1497 "8/8 PASS verifying Cedrus M2M": test 8 checks the format list only.
35. :1499-1505 4-engine, jitter, IMX214 → H.265 runs have no script or raw log.

A733_VE_ENCODER_GUIDE.md: 36. :510-513 step (e) lacks the RAW-as-luma label and sequence check;
37. :657, :665, :670 H.265 and v4l2-compliance results not archived; 38. :725-740 legacy table reads as current.

Other: 39. README.md:24, :33 T527 pending; 40. CameraTesting.md stale; 41. `configs/cubie_a7z_defconfig:36`
builds the A5E kernel branch with a camera-less fragment and lacks `a733-isp-3a` (stale duplicate of the
unified `cubie_a7a_defconfig`).

## 3. Gaps by test level (A733 / T527; E exists, P partial, M missing)

| Level | A733 | T527 |
| :--- | :--- | :--- |
| L0 smoke (probe, graph, version) | P (test 6 sets up the graph; version only in dmesg) | M |
| L1 sensor | P (chip ID/probe; IMX214 colour-bar/PN9 patterns `imx214.c:184-245` and OV5647 patterns unused) | M |
| L1 D-PHY/CSI-2 | P (fps only; no CRC/ECC counters in the driver) | M |
| L1 CSI DMA | P (fps only; error bits dropped; sequence/timestamps unread) | M |
| L1 ISP/VIPP | P (TDM stop counters in dmesg, not parsed; VIPP scaling never run) | M |
| L1 VB2 | P (no restart/starvation) | M |
| L2 per-block A/B (BLC, WB, CCM, gamma, DPC, LSC, demosaic) | M (gamma and 10→12-bit expand checked by eye) | M |
| L2 stats | P (AE zones populated; AWB/HIST never decoded; HIST_EN stalls; frame_id gaps unchecked) | M |
| L2 AE/AWB convergence | P (one AE ramp; AWB not automatic; IPA target 2048 vs `a733-isp-3a` 140/120: check the stats unit) | M |
| L2 image quality (charts, ΔE, MTF, noise, shading) | M (guide §9 and fixture drawing only) | M |
| L3 RAW | P ("non-zero pixel %") | M |
| L3 ISP NV12 | P (frame counts) | M |
| L3 dual camera | P (100/100 each; no sync/timestamp analysis) | n/a |
| L3 libcamera vs V4L2 | M (`cam -C N` captures N-1) | M |
| L4 buffer identity | P (RAW only; buffers memset by the CPU; NPU test never streams) | M |
| L4 zero-copy proof (dma_buf bufinfo) | M | M |
| L4 CPU copies | stats memcpy 8.6 KB/frame in hard IRQ (:219-228), unmeasured | M |
| L5 ffprobe + independent decode | P (manual, H.264 only) | M |
| L5 PSNR/SSIM | M | M |
| L6 perf/stress | P (numbers in TODO, scripts not in repo; one 4.39 s 4-engine run; no soak/cycling/reload) | M |
| Build/static | W=1 claimed per commit, no log; sparse M; checkpatch step (a) only; dt_binding_check/dtbs_check M (ISP binding predicted to fail); missing bindings CSI, CSI-2, D-PHY, VE enc; no uAPI doc for `V4L2_META_FMT_SUN60I_ISP_*` (`videodev2.h:882-884`) | M |
| v4l2-compliance / media-ctl snapshot | P (claimed, no output; `-m` never run) / M | M |

## 4. Harness honesty

- `test_a7z_validation.py`: no error checks on media-ctl/set-format (:151-161); a 20 s SSH timeout fails
  but leaves background v4l2-ctl running on the board; test 6 PASS = rc 0 and last fps ≥ 40 (:178), no
  frame count/sequence/timestamp/pixel check; test 7 PASS = rc 0 and "ae_mean=" printed (:201), races a
  0.8 s sleep (:188); test 8 lists formats only (:206-217); Wi-Fi passes without an IP (:114); only
  PASS/FAIL, no INCOMPLETE, baseline or raw directory.
- `a733-isp-3a`: exits 0 whether AE converged or not (:224-264); never checks frame_id (:227); DQBUF
  without timeout (:131-136); WB fixed after the first buffer (:211-216).
- `csi_enc_zerocopy.c`: prints the requested count even after an error break and returns 0
  (:239-309, :325); ignores sequence, timestamps and S_CTRL failures; hard-codes /dev/video0 and
  /dev/video1 (on the A7Z /dev/video1 is CSI-L, not Cedrus); RAW Bayer to the encoder as NV12.
- `npu_v4l2_dmabuf_test.c`: silent CMA fallback, never streams, CPU-filled buffer, PASS.
- `a7a-cam-capture`: demosaics on the CPU (:242-301), against DESIGN_DECISIONS.md "no video processing on the CPU".
- Kernel: CSI error bits cleared silently; ISP errors only rate-limited warnings, no counters, no
  VB2_BUF_STATE_ERROR (`sun60i_isp.c:258-266`); a stats frame with no queued buffer dropped silently; the
  stats memcpy reads a save_buf the hardware rewrites each frame (tearing unverified).
- Usable signals: CSI `sequence` (increments on every frame-done even without a queued buffer,
  `sun6i_csi_capture.c:532-539`), ISP stats frame_id, dmesg `TDM chN stop: … rx_fe rx_f tx_f isp_f`,
  /proc/interrupts.

## 5. Phase plan

New `testing/camera_sweep.py` + `camera_matrix.json`, following `npu_sweep.py`: host over SSH,
--dry-run/--stages, `logs/camera-sweep-<board>-<ts>/` (report.json, report.md, raw/), PASS/FAIL/INCOMPLETE,
--save-baseline/--baseline, dmesg check per stage. On-board helpers in C under `cubie_a7a/src/`.

1. **Make the existing claims measurable** (no kernel change): preflight (DT model, `media-ctl -p` and
   --print-dot saved, nodes by entity name not /dev/videoN, missing sensor = INCOMPLETE, ISP version line);
   C helper `cam_check` streams N frames with a poll timeout, records sequence/timestamp/bytesused, FAILs on
   any sequence gap, frame interval outside ±5 %, short buffers, constant planes; RAW10 and NV12, each camera
   and both; parse the TDM stop line and /proc/interrupts (rx_fe 0, counts match); save v4l2-compliance
   output (per node and -m) to raw/; harden `test_a7z_validation.py` meanwhile and rename test 8 "Cedrus capability".
2. **Link integrity with sensor test patterns**: IMX214 PN9/colour bars and OV5647 colour bars as RAW10,
   bit-exact host compare with first bad pixel. Later (kernel change): expose CSI/CSI-2 error counters.
3. **ISP function and statistics**: colour-bar input, toggle each `SUN60I_ISP_MOD_*` and check the expected
   ratio change (e.g. WB R gain ×2 → R/G 1.8-2.2×) within 2 frames; frame_id continuity over 300 frames;
   AE zone mean vs measured Y mean (settles the stats unit/target scale); AE convergence from min and max
   exposure on both channels (frames to ±10 %, overshoot, final error). AWB stays INCOMPLETE until an AWB
   algorithm exists (owner decision).
4. **DMA-BUF proof**: fix `csi_enc_zerocopy` (or new `isp_enc_zerocopy`): ISP NV12 input, nodes by name,
   sequence checks, real exit codes, no CPU mapping, `/sys/kernel/debug/dma_buf/bufinfo` snapshot while
   streaming; NPU test with STREAMON/DQBUF of real frames, CMA fallback = INCOMPLETE, CPU reference compare;
   CPU % against the < 2 % budget (DESIGN_DECISIONS.md:374-381).
5. **Encoder quality**: deterministic host NV12 sequence → Cedrus (DMABUF) H.264/H.265 with CBR/VBR/fixed QP;
   host `ffprobe -count_frames`, ffmpeg and libde265 decode, per-frame PSNR/SSIM, baseline minimum PSNR;
   live camera path: count, decode, timestamps.
6. **Performance and stress**: ≥ 1 h soak dual camera + encoder + NPU (fps, drops, rx_fe, temperature,
   CPU %); 100 stream on/off cycles; Cedrus reload; slow-consumer starvation; commit the 4-engine and jitter
   scripts and baseline them.
7. **Static gates and the T527 track**: W=1 and sparse on sun60i-isp, sun6i-csi, sun6i-mipi-csi2, the D-PHY
   driver and cedrus; `checkpatch --strict` on `cubie-linux-7.1..HEAD` for media/phy/staging;
   dt_binding_check and dtbs_check; fix the ISP binding (2 reg, 3 interrupts, names, channel@1, A733 CCU
   header) and add the missing bindings. T527: record where the T527 ISP work and evidence live; if not on
   `cubie-linux-7.1`, bring over the D-PHY driver, CSI glue and sun60i-isp; A523 DT nodes (IRQs, IOMMU master
   0), A5E sensor overlay, drivers and DMABUF_HEAPS_CMA in `cubie_a5e/linux.config`; run the sweep on the A5E.

Documentation clean-up (owner's call): fix items 1-41 above; in particular a dated T527 ISP status, Phase 1-3
ticks matching the evidence, H.264 step (e) relabelled RAW-as-luma, "AE (WB manual)", and A7Z camera evidence
moved from debug-log text into dated `logs/` folders with raw output.
