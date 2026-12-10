# Camera sweep: a7z (Radxa Cubie A7Z)

- Date: 20261210-064418
- Kernel: `7.1.0`
- Stages: preflight, compliance, capture, tdm, dual, leak
- cam_check: `{'host_path': '/home/tcmichals/projects/cubie/cubie-a5e/logs/camera-sweep-a7z-20261210-064418/raw/cam_check', 'board_path': '/tmp/camera-sweep/cam_check'}`
- **Overall: FAIL**

## Preflight

| Check | OK | Value |
| --- | --- | --- |
| kernel_modules_dir | yes | `/lib/modules/7.1.0` |
| board_profile | yes | `Radxa Cubie A7Z` |
| media_ctl_tool | yes | `media-ctl` |
| v4l2_compliance_tool | yes | `v4l2-compliance` |
| media_devices | yes | `/dev/media0 /dev/media1 /dev/media2` |
| csi_r_media_device | yes | `/dev/media0` |
| csi_r_sensor | yes | `imx214 3-0010` |
| csi_r_capture_node | yes | `/dev/video0` |
| csi_r_linked | yes | `sensor -> capture over enabled links` |
| csi_r_isp_entity | yes | `sun60i-isp` |
| csi_l_media_device | yes | `/dev/media1` |
| csi_l_sensor | yes | `imx214 4-0010` |
| csi_l_capture_node | yes | `/dev/video1` |
| csi_l_linked | yes | `sensor -> capture over enabled links` |
| csi_l_isp_entity | yes | `sun60i-isp-ch1` |
| isp_version | no (info) | `no 'Hardware ISP version' line in dmesg` |
| cam_check | yes | `/tmp/camera-sweep/cam_check` |
| camera_irqs | yes | `19:          0          0          0          0          0          0          0          0    GICv3 149 Level     58008` |
| dmesg_clean_at_start | yes | `[]` |

## Cameras (found by entity name)

| Camera | Media | Sensor | Sensor subdev | Capture node | Linked | ISP | Missing |
| --- | --- | --- | --- | --- | --- | --- | --- |
| csi_r | /dev/media0 | imx214 3-0010 | /dev/v4l-subdev7 | /dev/video0 | True | True |  |
| csi_l | /dev/media1 | imx214 4-0010 | /dev/v4l-subdev3 | /dev/video1 | True | True |  |

## v4l2-compliance

| Node | Device | Verdict | Details |
| --- | --- | --- | --- |
| csi_r:sun6i-csi-capture | /dev/video0 | PASS | 49/49 succeeded, 0 failed, 0 warnings |
| csi_r:sun60i-isp-params | /dev/video2 | PASS | 49/49 succeeded, 0 failed, 2 warnings |
| csi_r:sun60i-isp-stats | /dev/video3 | PASS | 49/49 succeeded, 0 failed, 2 warnings |
| csi_l:sun6i-csi-capture | /dev/video1 | PASS | 49/49 succeeded, 0 failed, 0 warnings |
| csi_l:sun60i-isp1-params | /dev/video4 | PASS | 49/49 succeeded, 0 failed, 2 warnings |
| csi_l:sun60i-isp1-stats | /dev/video5 | PASS | 49/49 succeeded, 0 failed, 2 warnings |
| media:platform:5800800.csi | /dev/media0 | FAIL | 395/406 succeeded, 11 failed, 7 warnings |
| media:platform:5831000.csi | /dev/media1 | FAIL | 395/406 succeeded, 11 failed, 7 warnings |

## Captures

| Entry | Fourcc | Frames | fps (target) | Interval median/p95/max us | Outliers | Gaps | Short | Const | Verdict | Problems |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| a7z_csi_r_raw10_1080p | RG10 | 120/120 | 47.85 (48.65) | 20554/20570/61661 | 1 | 1 | 0 | 0 | FAIL | 1 sequence gap(s), 2 frame(s) missed, first at frame 3 (2 -> 5); 1 frame interval(s) outside +-5 % of the median 20554 us (min 20538, max 61661) |
| a7z_csi_r_isp_nv12_1080p | NV12 | 120/120 | 42.26 (48.65) | 20554/20559/390517 | 1 | 1 | 0 | 0 | FAIL | 1 sequence gap(s), 18 frame(s) missed, first at frame 3 (2 -> 21); 1 frame interval(s) outside +-5 % of the median 20554 us (min 20537, max 390517); fps 42.261 outside 48.65 +-3.0 % |
| a7z_csi_l_raw10_1080p | RG10 | 120/120 | 48.65 (48.65) | 20553/20569/20571 | 0 | 0 | 0 | 0 | PASS |  |
| a7z_csi_l_isp_nv12_1080p | NV12 | 120/120 | 48.25 (48.65) | 20554/20560/41108 | 1 | 1 | 0 | 0 | FAIL | 1 sequence gap(s), 1 frame(s) missed, first at frame 3 (2 -> 4); 1 frame interval(s) outside +-5 % of the median 20554 us (min 20541, max 41108) |

## TDM200 counters (dmesg 'TDM chN stop:')

| Capture | Ch | rx_fe | rx_f | tx_f | isp_f | Verdict | Details |
| --- | --- | --- | --- | --- | --- | --- | --- |
| a7z_csi_r_isp_nv12_1080p | 0 | - | - | - | - | INCOMPLETE | no 'TDM chN stop:' line in dmesg after the capture |
| a7z_csi_l_isp_nv12_1080p | 1 | - | - | - | - | INCOMPLETE | no 'TDM chN stop:' line in dmesg after the capture |
| a7z_dual_isp_nv12_1080p:a7z_csi_r_isp_nv12_1080p | 0 | - | - | - | - | INCOMPLETE | no 'TDM chN stop:' line in dmesg after the capture |
| a7z_dual_isp_nv12_1080p:a7z_csi_l_isp_nv12_1080p | 1 | - | - | - | - | INCOMPLETE | no 'TDM chN stop:' line in dmesg after the capture |

## Dual camera (simultaneous)

- a7z_dual_isp_nv12_1080p: **FAIL** a7z_csi_r_isp_nv12_1080p: 1 sequence gap(s), 20 frame(s) missed, first at frame 3 (2 -> 23); a7z_csi_r_isp_nv12_1080p: 1 frame interval(s) outside +-5 % of the median 20554 us (min 20545, max 431625); a7z_csi_r_isp_nv12_1080p: fps 41.653 outside 48.65 +-3.0 %; a7z_csi_l_isp_nv12_1080p: 1 sequence gap(s), 20 frame(s) missed, first at frame 3 (2 -> 23); a7z_csi_l_isp_nv12_1080p: 1 frame interval(s) outside +-5 % of the median 20554 us (min 20540, max 431626); a7z_csi_l_isp_nv12_1080p: fps 41.653 outside 48.65 +-3.0 %
  - a7z_csi_r_isp_nv12_1080p: FAIL, fps 41.65, frames 120
  - a7z_csi_l_isp_nv12_1080p: FAIL, fps 41.65, frames 120
- a7z_dual_raw10_1080p: **FAIL** a7z_csi_r_raw10_1080p: 1 sequence gap(s), 2 frame(s) missed, first at frame 3 (2 -> 5); a7z_csi_r_raw10_1080p: 1 frame interval(s) outside +-5 % of the median 20554 us (min 20532, max 61662); a7z_csi_l_raw10_1080p: 1 sequence gap(s), 2 frame(s) missed, first at frame 3 (2 -> 5); a7z_csi_l_raw10_1080p: 1 frame interval(s) outside +-5 % of the median 20554 us (min 20536, max 61665)
  - a7z_csi_r_raw10_1080p: FAIL, fps 47.85, frames 120
  - a7z_csi_l_raw10_1080p: FAIL, fps 47.85, frames 120

## STREAMON/STREAMOFF cycles

- leak:a7z_csi_r_isp_nv12_1080p: **FAIL** 20 cycles, CmaFree 123068 -> 124568 kB cycle 0: rc 1, frames 5/5
- leak:a7z_csi_l_raw10_1080p: **FAIL** 20 cycles, CmaFree 124720 -> 123560 kB cycle 0: rc 1, frames 5/5; CmaFree 124720 -> 123560 kB (dropped more than 1024 kB)

## Not covered by this run (later phases)

- phase 2: a7z_csi_r_testpattern_colorbars_raw10: IMX214 V4L2_CID_TEST_PATTERN colour bars (imx214.c imx214_test_pattern_menu), RAW10, bit-exact host compare with first bad pixel
- phase 2: a7z_csi_r_testpattern_pn9_raw10: IMX214 PN9 pattern: link integrity, bit-exact compare
- phase 2: a7z_csi_l_testpattern_colorbars_raw10: same as CSI-R on the second sensor
- phase 3: isp_wb_gain_r_x2: colour-bar input, SUN60I_ISP_MOD_WB R gain x2 via sun60i-isp-params (V4L2_META_FMT_SUN60I_ISP_PARAMS): R/G 1.8-2.2x within 2 frames
- phase 3: isp_blc_ccm_gamma_toggle: toggle SUN60I_ISP_MOD_BLC / CCM / GAMMA one at a time and check the expected change
- phase 3: isp_stats_frame_id_300: sun60i-isp-stats (V4L2_META_FMT_SUN60I_ISP_STAT) frame_id continuity over 300 frames; AE zone mean vs measured Y mean
- phase 3: isp_ae_convergence: AE from min and max exposure on both channels: frames to +-10 %, overshoot, final error. AWB stays out until an AWB algorithm exists (owner decision)

## Incomplete (not a full pass)

- preflight: ISP version line not in dmesg (driver not probed or ring buffer wrapped)
- tdm a7z_csi_r_isp_nv12_1080p: no 'TDM chN stop:' line in dmesg after the capture
- tdm a7z_csi_l_isp_nv12_1080p: no 'TDM chN stop:' line in dmesg after the capture
- tdm a7z_dual_isp_nv12_1080p:a7z_csi_r_isp_nv12_1080p: no 'TDM chN stop:' line in dmesg after the capture
- tdm a7z_dual_isp_nv12_1080p:a7z_csi_l_isp_nv12_1080p: no 'TDM chN stop:' line in dmesg after the capture
