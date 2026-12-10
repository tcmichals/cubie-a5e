# Paul Kocialkowski's Allwinner camera, ISP and encoder work: lessons for the A733 drivers (2026-12-09)

Scope: the upstream history of Paul Kocialkowski's (Bootlin, now sys-base) sun6i-csi, sun6i-mipi-csi2,
sun8i-a83t-mipi-csi2, staging sun6i-isp and cedrus H.264 encoder work, compared with our A733/A523 code in
`linux-cubie`, branch `a7a_remoteproc_camera_usb`, at `dcfaa9779ada` (line numbers are from that commit; the
tree is being changed by the fix work).

Sources: patchwork.linuxtv.org REST API (lore.kernel.org blocks automated reads; each review URL below is
`https://lore.kernel.org/r/<msgid>` built from patchwork), paulk.fr talks, bootlin.com blog, libcamera GitLab API,
GitHub API. Abbreviations: `isp.c` = `drivers/media/platform/sunxi/sun60i-isp/sun60i_isp.c`; `uapi.h` =
`include/uapi/linux/sun60i-isp-config.h`; `s6isp/` = `drivers/staging/media/sunxi/sun6i-isp/`; `a523csi.c` =
`sun6i-csi/sun55i_a523_csi.c`; `dphy.c` = `drivers/phy/allwinner/phy-sun55i-a523-mipi-dphy.c`.
Marks: [U] = unverified, [P] = predicted.

## 0. The 10 most important points

1. **sun6i-isp is still in staging four years after it was merged (v6.2).** Its TODO has not changed: full
   documented uAPI, stats, and libcamera support that closes the loop. Laurent Pinchart set that bar.
2. **Paul kept his ISP uAPI out of the stable kernel ABI; we put ours in it.** His header and fourcc stay inside
   the staging directory. Ours are in `include/uapi/linux/sun60i-isp-config.h` and `videodev2.h:883-884`, so every
   later change to our params/stats layout would break the ABI.
3. **The bar has risen since Paul.** Mainline now has the generic v4l2-isp extensible params format; mali-c55 and
   C3 entered mainline outside staging with it, documented metafmt pages and libcamera support. Our fixed struct
   with no block headers would be the first thing reviewers ask to change.
4. **Params-to-frame matching was the main open issue in his review.** Sakari Ailus and Laurent said matching by
   timing is unreliable; they want the request API or one params buffer per frame. Paul defined params
   `sequence = capture sequence + 1` (`sun6i_isp_params.c:278-279`). Ours is `frame_count` with no definition
   (`isp.c:190`), and stats use `frame_count - 1` (`isp.c:249`).
5. **Our CSI/ISP split goes against the reviewed design.** In Paul's design the CSI detects the ISP from the DT
   graph and joins the ISP's media device, and the ISP owns the capture node. Ours turns that off for A523/A733
   (`sun6i_csi.c:58-63`, only a dev_dbg); the ISP source pad is never linked and the path is picked by pixel
   format. Laurent's v6 questions (which side is master, both outputs capturing at once, warn when an ISP endpoint
   exists but the driver is disabled) apply directly.
6. **No bindings for the A523 CSI, MIPI CSI-2 or D-PHY.** The compatibles are used undocumented
   (`sun6i_csi.c:472`, `sun6i_mipi_csi2.c:973`, `phy-sun55i-a523-mipi-dphy.c:363`). Paul's 19-patch MIPI series went
   through about 10 rounds of binding review.
7. **Module parameters for clocks and modes repeat a rejected pattern.** Maxime Ripard NAKed clock policy outside
   the clock driver or per-SoC match data. We still have `sync_isp_clk`, `tdm_offline`, `a733_quirks`, `ddr_mode`.
8. **Maintainers now expect current subdev APIs.** Paul's 2026-05 series (sun6i-csi/isp MC-centric support)
   converts sun6i-csi, sun6i-mipi-csi2 and sun6i-isp to subdev active state and MC-centric enumeration and adds a
   params link_validate; it awaits a respin. Our A523/A733 changes sit in the same files and must be rebased on it.
   Ondřej Jirman is adding stats and A83T support to sun6i-isp (2026-08).
9. **There is no stateless encode uAPI in mainline yet.** Paul's H.264 stateless encode series (2026-05) is in
   changes-requested; Nicolas Dufresne treats it as an RFC until a spec exists and a second, non-Hantro
   implementation exists. Paul wants to add the Allwinner encoder on top. Coordinating could make the A733 VE that
   second implementation.
10. **Separate CSIC drivers are starting upstream.** A D1 CSIC driver (`sun20i-csi`) was posted 2026-09-30 as its
    own driver; Krzysztof Kozlowski asked "No second port to the ISP?". Paul's ELCE 2026 table lists "CSIC: Progress
    D1; Missing A523, A733" and "ISP522/ISP600: Missing A523, A733". Maintainers may ask whether A523/A733 belongs in
    sun20i-csi rather than sun6i-csi.

## 1. Paul's design write-ups and talks

| When | What | URL |
| :--- | :--- | :--- |
| 2021 | Bootlin blog "Initial Allwinner V3 ISP support in mainline Linux": debayer + 2D noise filter only; staging "until all ISP features are properly described"; 3A expected in libcamera | https://bootlin.com/blog/initial-allwinner-v3-isp-support-in-mainline-linux/ |
| ELC 2021 / ER 2022 / FOSDEM 2023 | "Advanced Camera Support on Allwinner SoCs with Mainline Linux" | https://paulk.fr/talks/2023-fosdem/2023-fosdem-allwinner-camera.pdf (2021: https://paulk.fr/talks/2021-elc/2021-elc-allwinner-camera.pdf) |
| FOSDEM 2024 | V4L2 stateless video encoding: hardware support and uAPI | https://fosdem.org/2024/events/attachments/fosdem-2024-3090-v4l2-stateless-video-encoding-hardware-support-and-uapi/slides/22199/v4l2-stateless-video-encoding_rGq1vIt.pdf |
| Media Summit 2025 / 2026 | Stateless encode uAPI, progress update | https://paulk.fr/talks/2026-linux-media-summit/2026-linux-media-summit-v4l2-stateless-video-encoding-uapi-progress-update.pdf |
| ELCE 2026 (2026-10-09) | Mainline Allwinner support status update | https://paulk.fr/talks/2026-elce/2026-elce-mainline-allwinner-support-status-update.pdf |

FOSDEM 2023 design points (slides 29-35): the ISP takes input only from a CSI; the internal mux "cannot switch back
to CSI DMA without reboot"; the CSI is split into a bridge subdev and a capture node, and with an ISP the CSI
registers into the ISP's media device (`sun6i_csi_isp_detect`); entities sun6i-isp-proc, -params (meta output),
-capture, no stats node; params "applied to next load buffer update"; roadmap: more SoCs, `hw_revision`, stats,
full uAPI, BLC/CCM/gamma, 3A in libcamera.

ELCE 2026 table (slides 40, 45-46): sun6i-isp "Supported V3s, Progress A83T, Most modules missing";
ISP522/ISP600 "Missing A133, A523, A733"; CSIC (sun20i-csi) "Progress D1, Missing … A523, A733"; Allwinner CSI-2
and D-PHY "Missing A133, A523, A733"; Cedrus "H.264 encode in progress; H.265, JPEG encode missing".

## 2. How sun6i-isp works (the reference our ISP 602 most resembles)

- **Load buffer:** one coherent DMA "load" table (plus save, lut, drc, stats tables) at LOAD/SAVE/…_ADDR
  (`s6isp/sun6i_isp.c:112-130`). The driver edits the load table in place and sets PARA_READY; hardware copies it
  into registers at the next vsync (`sun6i_isp.c:52-61,76-90`).
- **IRQ order:** "in chronology order": FINISH first (capture done), then PARA_LOAD (complete pending params, stage
  next) (`sun6i_isp.c:239-275`).
- **Params flow:** at most one pending params buffer, applied under the IRQ spinlock straight from the vmalloc vb2
  buffer (`sun6i_isp_params.c:226-249`, memops `:489`; same user-memory pattern as ours; rkisp1/mali-c55 copy to a
  kernel shadow), returned at PARA_LOAD with `sequence = capture sequence + 1`, documented as "applied starting from
  the next frame" (`:262-289`).
- **uAPI:** `modules_used` bitmask plus fixed sub-structs (`s6isp/uapi/sun6i-isp-config.h`, 43 lines); fourcc
  defined there (`:11`), not in `videodev2.h`, so the ABI stays unfrozen in staging.
- **Runtime PM:** `dev_pm_ops` runtime suspend/resume (`sun6i_isp.c:323-325`); clock rate and table sizes in a
  variant struct (Sakari's request).

Ours uses the same load/save/PARA_LOAD model, but ping-pongs two 30 KB load buffers with a memcpy in the IRQ
(`isp.c:166-192,255-264`), has a stats node (`isp.c:237-249`), and puts the uAPI and fourcc in `include/uapi`.

## 3. What maintainers required or criticised (themes)

Series: MIPI CSI-2 v1-v5 (2020-21, patchwork series 3708-4386); combined v1 (2021-09, 6292) and v2 (66 patches,
7274); split into Platform / MIPI / CSI Rework / ISP Driver v3-v8 (2022, 7430-9136); fixes (2022-12); Platform
v8-v10 (2025-26); MC-centric support (2026-05, 25351); H.264 stateless encode (2026-05, 25585).

- **Structure:** rewrite-and-delete of an existing driver NAKed; bisectable, small, refactor-first (Maxime, Sakari).
- **Policy in DT or module parameters:** clock parenting/rates belong in the clock driver or OF match data.
- **ABI:** meta formats must be documented; staging allowed only because the uAPI was incomplete.
- **Per-frame control:** association by timing unreliable; request API or one params buffer per frame.
- **PM:** runtime PM, not s_power or `v4l2_pipeline_pm`.
- **DT:** all hardware ports required even when unconnected, graph.yaml refs, `interconnects` instead of the mbus list.
- **Testing:** v4l2-compliance and the tested media-ctl setup in the cover letter.
- **Static analysis:** Smatch findings fixed (Dan Carpenter).

## 4. Status 2025-2026

- **sun6i-isp still in staging.** Only tree-wide cleanups since 2022 (latest 2025-08-10); TODO.txt unchanged; no
  stats upstream.
- **Paul's 2026-05 MC-centric series not merged**; respin needed (Paul, 2026-07-08).
  https://patchwork.linuxtv.org/project/linux-media/list/?series=25351
- **Ondřej Jirman (2026-08-03)** extending sun6i-isp: A83T, YUYV input, dual output with rotation, missing blocks,
  stats "similar to how rkisp1 does this". Not posted [U].
- **V3s DT nodes:** Platform v10 (2026-06-13) not applied; Krzysztof acked 1/6.
  https://patchwork.linuxtv.org/project/linux-media/list/?series=26404
- **libcamera has no Allwinner ISP pipeline handler.** `simple` lists `{ "sun6i-csi", {}, false }`
  (simple.cpp:268); no sun6i/allwinner patches on libcamera patchwork.
- **Stateless encode (series 25585, changes-requested):** no spec ("That omission qualify this submission as RFC",
  Nicolas 2026-05-22); second implementation needed (2026-09-24, 2026-12-01); reference-model upgrade plan
  (02/14, 2026-11-17); Paul working on v2, "still has in mind to add support for the Allwinner encoder"
  (2026-09-24); Collabora's longer-term direction is DRM/Vulkan Video. Others: Daniel Golle (RKVENC; a failed
  encode must be reported, not end the stream silently), Arun Iyengar (VEPU580 + HEVC stateless RFC, 2026-11-10).
- **A523/A733 camera upstream: none.** Only CSIC work is the D1 driver (Nguyen Minh Tien, 2026-09-30),
  https://patchwork.linuxtv.org/project/linux-media/list/?series=31438.

## 5. Paul's code outside mainline

| Repository | Last push | Use for us |
| :--- | :--- | :--- |
| github.com/bootlin/linux `cedrus/h264-encoding` | 2023-11-10 | Cedrus rework (dec/enc/engine/proc/context) our encoder follows; V3 H.264 encode CABAC + P frames, QP only |
| github.com/bootlin/v4l2-cedrus-enc-test | 2023-11-15 | userspace test for that encoder |
| github.com/paulkocialkowski/gstreamer `v4l2codecs/h264enc` | 2026-10-16 | `v4l2slh264enc` for the stateless uAPI |
| github.com/paulkocialkowski/v4l2-bayer | 2022-09-23 | raw Bayer capture/debayer tool [U] |
| github.com/paulkocialkowski/v4l2-request-test | — | request API test |
| github.com/paulkocialkowski/v4l2-hantro-h264-encoder | — | userspace rate control / bitstream reference |

No published libcamera branch.

## 6. Upstream acceptance checklist (status at `dcfaa9779ada`)

| # | Issue raised | Who, version, URL | Paul's resolution | Our status | What we must do |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | Rewrite-and-delete NAKed; bisectable, refactor-first | Maxime v1 15/22 https://lore.kernel.org/r/20210913081707.3pjcfuwan46pbdep@gilmour ; Sakari https://lore.kernel.org/r/YUJO2cG/46vOkuBe@paasikivi.fi.intel.com | CSI Rework v3-v7 (46 → 28 patches) | partly: A523 as extra file + hooks (`a523csi.c`, `sun6i_csi.c:472`) | Small patches on series 25351; settle sun6i-csi vs sun20i-csi first (RFC) |
| 2 | Clock parent/rate is policy: clock driver or OF match data | Maxime v1 01/22 https://lore.kernel.org/r/20210916163000.6ezo6muhq23bewyi@gilmour ; Sakari v2 21/66 https://lore.kernel.org/r/YgqDxWwUeVQu+05O@paasikivi.fi.intel.com | rate in variant; exclusive rate | missing: `sync_isp_clk` (`a523csi.c:580-583`); CLK_ISP rate never set | Variant data + clk API; drop the module parameter |
| 3 | `devm_add_action_or_reset`; explain reset/clock order | Maxime v2 21-22/66 https://lore.kernel.org/r/20220211164132.pt5ewk4aklkcokal@houat | done | [U] | Follow TRM gating order; say so in changelog |
| 4 | Runtime PM, not s_power / link_notify / pipeline_pm | Sakari v2 27/66 https://lore.kernel.org/r/YgqGGJJ0oVQgRoNy@paasikivi.fi.intel.com ; Laurent https://lore.kernel.org/r/Ygt6vwydxg9/WuDH@pendragon.ideasonboard.com ; Sakari MIPI v1 https://lore.kernel.org/r/20201105084556.GZ26150@paasikivi.fi.intel.com | runtime PM (`s6isp/sun6i_isp.c:323-325`) | partly: `pm_runtime_resume_and_get` (`isp.c:600`), clocks by hand, no dev_pm_ops | runtime_suspend/resume + system sleep |
| 5 | No fwnode re-match after v4l2-async; checkpatch --strict clean | Sakari v2 30/66 https://lore.kernel.org/r/YiFEq1liAnBy0fkq@paasikivi.fi.intel.com ; Maxime https://lore.kernel.org/r/20220209092419.i3kver4f2am7mnow@houat | fixed | 3 CHECKs left | checkpatch --strict at 0 |
| 6 | Explain hardware reasoning and testing in the commit log | Maxime v2 32-33/66 https://lore.kernel.org/r/20220211164503.5hftzazx56cwvk66@houat | added | — | Every hardware claim gets a TRM/BSP reference + the test |
| 7 | Meta format must be documented | Maxime v1 20/22 https://lore.kernel.org/r/20210913083135.v7q7joux2xckat62@gilmour | open; fourcc kept in staging uapi | missing: no metafmt rst; fourcc in `videodev2.h:883-884` | metafmt-sun60i-isp.rst + admin-guide, or header in staging |
| 8 | Staging vs ABI: semantic change is a regression | Laurent https://lore.kernel.org/r/YUCDVm4OA3C3Re09@pendragon.ideasonboard.com ; Maxime https://lore.kernel.org/r/20210914114801.krmzxbkwj6u7lfjd@gilmour | driver + uAPI in staging | header is stable ABI (`uapi.h`, no block headers) | v4l2-isp extensible format (mali-c55, C3), or staging |
| 9 | TODO file; libcamera proving the uAPI ("a very simple algorithm" is enough) | Laurent v2 63/66 https://lkml.iu.edu/2203.0/01659.html | TODO.txt | out-of-tree libcamera handler + IPA; AWB open loop | Upstream libcamera handler + IPA, closed-loop AE/AWB |
| 10 | Params vs capture scheduling; request API or per-frame params | Sakari v3 https://lore.kernel.org/r/YmsCJicyzf+Bz98y@valkosipuli.retiisi.eu ; Laurent https://lore.kernel.org/r/Yop0DGOo1ky2dfnv@pendragon.ideasonboard.com | open; `sequence = capture + 1` | missing: `frame_count` (`isp.c:190`), stats `frame_count - 1` (`:249`) | One shared documented sequence; FRAME_SYNC; consider request API |
| 11 | Subdev controls only on subdev nodes in MC drivers | Sakari v3 (above) | dropped | [U] | No control-handler forwarding |
| 12 | Per-platform data via `device_get_match_data` | Sakari v3 https://lore.kernel.org/r/YmqFQSRBsqs4ghNQ@valkosipuli.retiisi.eu | variant struct | partly: variant (`sun60i_isp.h:54-58`), A523 entry wrong (deep review H2/H3) | Model A523 fully (owner keeps the compatible) |
| 13 | Smatch: uninitialized value | Dan v3 https://lore.kernel.org/r/20220420074249.GB2951@kadam | fixed | not run | smatch, sparse, W=1, KASAN/KMSAN before posting |
| 14 | `TODO`, not `TODO.txt` | Sakari v3 | not done | — | — |
| 15 | Binding: all ports required, graph.yaml refs, unevaluatedProperties, yamllint | Laurent v2 61/66 https://lore.kernel.org/r/YgE/+UmP4nJVxtRT@pendragon.ideasonboard.com , v6 https://lore.kernel.org/r/Ywk3W6pTOOlzLYVn@pendragon.ideasonboard.com ; Rob https://lore.kernel.org/r/Yl69rY2/Fwfhc520@robh.at.kernel.org ; Maxime https://lore.kernel.org/r/20210914120637.dpaig2nx6i45hkec@gilmour | fixed (Rob R-b v4) | ISP binding mismatches DT; no CSI/MIPI/D-PHY/VE-enc bindings | Write and validate all; dt_binding_check + dtbs_check clean |
| 16 | CSI binding needs an ISP output port | Rob v3 2/4 https://lore.kernel.org/r/Yl60TLYX+Cgkvb00@robh.at.kernel.org ; Krzysztof (D1) https://lore.kernel.org/r/20261002-angelic-wombat-of-chemistry-af8a67@quoll | port@2 | DT has port@2, no binding | Include in the A523 CSI binding |
| 17 | `interconnects`, not the mbus list | Samuel v1 19/22 https://lore.kernel.org/r/208239ba-01b1-451e-6030-894bd25770c3@sholland.org ; Maxime https://lore.kernel.org/r/20210913083248.h3m775cbmwsvhg6g@gilmour | added (v7+) | missing | When an A733 MBUS binding exists [U] |
| 18 | ISP detection: warn if ISP endpoint but driver disabled; master side; dual capture | Laurent v6 5/6 https://lore.kernel.org/r/YxD2maSZhkotqMiL@pendragon.ideasonboard.com , 6/6 https://lore.kernel.org/r/YwlMsAG/vPUTNd4o@pendragon.ideasonboard.com | detect helper; CSI joins ISP media device | contrary: bypass with dev_dbg (`sun6i_csi.c:58-63`); ISP source unlinked; path by pixel format | Real links; document master; handle/reject dual capture; warn |
| 19 | D-PHY Rx vs Tx: submode, compatible or property | Jernej MIPI v1 https://lore.kernel.org/r/7673189.jqQXtdQLJ6@kista ; Rob v2 05/66 https://lore.kernel.org/r/YgZ6qsdO+SfTemPZ@robh.at.kernel.org ; Laurent https://lore.kernel.org/r/YgbLeVchq5IkfnFv@pendragon.ideasonboard.com | `allwinner,direction`; v10 dedicated V3s compatible | separate driver (`dphy.c:363`), no binding; settle fixed 0x28 | Explain why `phy-sun6i-mipi-dphy.c` cannot be extended; settle from `hs_clk_rate` |
| 20 | MIPI binding: no bus-type/clock-lanes when D-PHY only; data-lanes required; both ports required | Sakari https://lore.kernel.org/r/20201030165640.GU26150@paasikivi.fi.intel.com , v5 https://lore.kernel.org/r/YtP0YfPteyzsBWn3@paasikivi.fi.intel.com ; Laurent https://lore.kernel.org/r/YgFELcVluEqr9LAH@pendragon.ideasonboard.com | done | no binding (`sun6i_mipi_csi2.c:973`) | Write it |
| 21 | No-op IRQ handler rejected | Maxime MIPI v1 08/14 https://lore.kernel.org/r/20201026165407.rrq6ccsexcsub5bm@gilmour.lan | removed | no CSI-2 IRQ | Add an IRQ only with real error reporting |
| 22 | `v4l2_format_info` instead of private bpp tables | Helen MIPI v1 04/14 https://lore.kernel.org/r/60fc4f85-e08f-fec6-5687-005add5cbeed@collabora.com | done | [U] | Audit a523/ISP format tables |
| 23 | v4l2-compliance (and libcamera); media-ctl setup in the cover letter | Maxime MIPI v1 00/14 https://lore.kernel.org/r/20201026172020.u6nxsvpqnilo4ghe@gilmour.lan , v2 https://lore.kernel.org/r/20201201121241.cyafjhot45puusfc@gilmour | [U] | no saved output | `v4l2-compliance -m` + `media-ctl -p` with every series |
| 24 | MC-centric enumeration, subdev active state, params link_validate | Paul's series 25351 | pending respin | missing: format in `ch->format`, no init_state, no clamping | Rebase on 25351; init_state, init_finalize, link_validate |
| 25 | Stateless encode: spec, second implementation, reference-model plan, failed encode reported | Nicolas (2026-05-22; 02/14 2026-11-17); Daniel Golle (2026-12-01) | open; v2 in progress | stateful-style controls in staging cedrus (`cedrus_enc_h264.c:361-474`); fixed QP; `a733_quirks`/`ddr_mode` module params | Ask Paul whether the A733 VE can be the second implementation; else stateful encoder with V4L2 rate control |
| 26 | Cedrus V3 encoder needs a uAPI first | https://bootlin.com/blog/open-source-linux-kernel-support-for-the-allwinner-v3-v3s-s3-h-264-video-encoder/ | never posted | same | Same as row 25 |

Staging TODO unstaging requirements, verbatim (`s6isp/TODO.txt`):

```
Unstaging requirements:
- Add uAPI support and documentation for the configuration of all the hardware
  modules and description of the statistics data structures;
- Add support for statistics reporting;
- Add userspace support in libcamera which demonstrates the ability to receive
  statistics and adapt hardware modules configuration accordingly;
```

## 7. Reuse, rejected, acceptable

**Reuse:** Paul's load-table model (one table, PARA_READY, FINISH before PARA_LOAD, `sun6i_isp.c:239-275`); his
documented params sequence rule (`sun6i_isp_params.c:278-279`); variant data; runtime PM ops; the
`sun6i_csi_isp_detect` shared media-device topology with a warning when the ISP is absent; uAPI header in staging
until complete. From mainline: rkisp1's kernel shadow copy, v4l2-isp extensible params, C3's stats DMA into vb2.

**Rejected upstream, and we do it today:** module parameters for clock/mode policy (`isp.c:46`,
`a523csi.c:580-583`, `cedrus_enc.c:67,77`); bypassing the ISP topology (`sun6i_csi.c:58-63`); undocumented meta
format and stable-ABI uAPI header; compatibles without bindings; association by timing (`isp.c:190,249`); manual
clocks instead of runtime PM callbacks.

**Needed for an acceptable submission:**
1. Rebase CSI/MIPI/ISP changes on series 25351; small bisectable patches; settle sun6i-csi vs sun20i-csi (RFC).
2. Complete, validated bindings for CSI, MIPI CSI-2, D-PHY, ISP, VE-enc; W=1-clean DT.
3. ISP uAPI on v4l2-isp extensible blocks, typed stats, metafmt rst, admin-guide, MAINTAINERS; or staging.
4. One frame sequence across capture/params/stats, FRAME_SYNC, documented association.
5. Upstream libcamera pipeline handler and IPA with closed-loop AE/AWB.
6. v4l2-compliance, smatch/sparse, KASAN results in the cover letter.
7. Encoder: agree the uAPI path with Paul and Nicolas before posting.

## 8. Unverified

Ondřej Jirman's unposted stats work; Paul's v2 stateless spec; whether `interconnects` applies to the A733; rows
marked [U]; review mails patchwork did not archive (2022 CSI Rework v3-v7 partly collected; lore not reachable).
