# Camera sweep: a7z (Radxa Cubie A7Z)

- Date: 20261210-062336
- Kernel: `7.1.0`
- Stages: preflight, compliance, capture, tdm, dual, leak
- cam_check: `{'host_path': '/home/tcmichals/projects/cubie/cubie-a5e/logs/camera-sweep-a7z-20261210-062336/raw/cam_check', 'board_path': '/tmp/camera-sweep/cam_check'}`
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
| isp_version | **NO** | `0x00000000 (expect 0x00602100)` |
| cam_check | yes | `/tmp/camera-sweep/cam_check` |
| camera_irqs | yes | `19:          0          0          0          0          0          0          0          0    GICv3 149 Level     58008` |
| dmesg_clean_at_start | no (info) | `['[    0.142741] sun6i-mipi-csi2 5811000.csi: failed to get MIPI D-PHY', '[    0.142989] sun6i-mipi-csi2 5811400.csi: fa` |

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
| a7z_csi_r_raw10_1080p | RG10 | 120/120 | 29.76 (48.65) | 33324/33341/66668 | 1 | 2 | 0 | 0 | FAIL | 2 sequence gap(s), 2 frame(s) missed, first at frame 0 (-1 -> 1); 1 frame(s) flagged V4L2_BUF_FLAG_ERROR; 1 frame interval(s) outside +-5 % of the median 33324 us (min 33304, max 66668); fps 29.758 outside 48.65 +-3.0 % |
| a7z_csi_r_isp_nv12_1080p | NV12 | 0/120 | - (48.65) | None/None/None | 0 | 0 | 0 | 0 | FAIL | setup/stream error: dqbuf-timeout: no frame within 2000 ms after frame 0; 0/120 frames; kernel: [  360.704795] sun60i-isp 5900000.isp: TDM IRQ error status=0x00000008 st0=0x01000000 st1=0x00000000 rx0_fe=0x00000000 rx1_fe=0x00000000 |
| a7z_csi_l_raw10_1080p | RG10 | 120/120 | 29.76 (48.65) | 33324/33340/66662 | 1 | 2 | 0 | 0 | FAIL | 2 sequence gap(s), 2 frame(s) missed, first at frame 0 (-1 -> 1); 1 frame(s) flagged V4L2_BUF_FLAG_ERROR; 1 frame interval(s) outside +-5 % of the median 33324 us (min 33302, max 66662); fps 29.758 outside 48.65 +-3.0 % |
| a7z_csi_l_isp_nv12_1080p | NV12 | 0/120 | - (48.65) | None/None/None | 0 | 0 | 0 | 0 | FAIL | setup/stream error: dqbuf-timeout: no frame within 2000 ms after frame 0; 0/120 frames; kernel: [  370.358835] sun60i-isp 5900000.isp: TDM IRQ error status=0x00000008 st0=0x02000000 st1=0x00000000 rx0_fe=0x00000000 rx1_fe=0x00000000 |

## TDM200 counters (dmesg 'TDM chN stop:')

| Capture | Ch | rx_fe | rx_f | tx_f | isp_f | Verdict | Details |
| --- | --- | --- | --- | --- | --- | --- | --- |
| a7z_csi_r_isp_nv12_1080p | 0 | - | - | - | - | INCOMPLETE | no 'TDM chN stop:' line in dmesg after the capture |
| a7z_csi_l_isp_nv12_1080p | 1 | - | - | - | - | INCOMPLETE | no 'TDM chN stop:' line in dmesg after the capture |
| a7z_dual_isp_nv12_1080p:a7z_csi_r_isp_nv12_1080p | 0 | - | - | - | - | INCOMPLETE | no 'TDM chN stop:' line in dmesg after the capture |
| a7z_dual_isp_nv12_1080p:a7z_csi_l_isp_nv12_1080p | 1 | - | - | - | - | INCOMPLETE | no 'TDM chN stop:' line in dmesg after the capture |

## Dual camera (simultaneous)

- a7z_dual_isp_nv12_1080p: **FAIL** a7z_csi_r_isp_nv12_1080p: setup/stream error: dqbuf-timeout: no frame within 2000 ms after frame 0; a7z_csi_r_isp_nv12_1080p: 0/120 frames; a7z_csi_l_isp_nv12_1080p: setup/stream error: dqbuf-timeout: no frame within 2000 ms after frame 0; a7z_csi_l_isp_nv12_1080p: 0/120 frames; kernel: [  374.211976] sun60i-isp 5900000.isp: TDM IRQ error status=0x00000008 st0=0x01000000 st1=0x00000000 rx0_fe=0x00000000 rx1_fe=0x00000000
  - a7z_csi_r_isp_nv12_1080p: FAIL, fps -, frames 0
  - a7z_csi_l_isp_nv12_1080p: FAIL, fps -, frames 0
- a7z_dual_raw10_1080p: **FAIL** a7z_csi_r_raw10_1080p: 2 sequence gap(s), 2 frame(s) missed, first at frame 0 (-1 -> 1); a7z_csi_r_raw10_1080p: 1 frame(s) flagged V4L2_BUF_FLAG_ERROR; a7z_csi_r_raw10_1080p: 1 frame interval(s) outside +-5 % of the median 33324 us (min 33304, max 66665); a7z_csi_r_raw10_1080p: fps 29.758 outside 48.65 +-3.0 %; a7z_csi_l_raw10_1080p: 2 sequence gap(s), 2 frame(s) missed, first at frame 0 (-1 -> 1); a7z_csi_l_raw10_1080p: 1 frame(s) flagged V4L2_BUF_FLAG_ERROR; a7z_csi_l_raw10_1080p: 1 frame interval(s) outside +-5 % of the median 33324 us (min 33311, max 66645); a7z_csi_l_raw10_1080p: fps 29.758 outside 48.65 +-3.0 %
  - a7z_csi_r_raw10_1080p: FAIL, fps 29.76, frames 120
  - a7z_csi_l_raw10_1080p: FAIL, fps 29.76, frames 120

## STREAMON/STREAMOFF cycles

- leak:a7z_csi_r_isp_nv12_1080p: **FAIL** 20 cycles, CmaFree 126852 -> 122680 kB cycle 0: rc 2, frames 0/5 no frame within 2000 ms after frame 0; kernel: [  383.890514] sun60i-isp 5900000.isp: TDM IRQ error status=0x00000008 st0=0x01000000 st1=0x00000000 rx0_fe=0x00000000 rx1_fe=0x00000000; CmaFree 126852 -> 122680 kB (dropped more than 1024 kB)
- leak:a7z_csi_l_raw10_1080p: **FAIL** 20 cycles, CmaFree 122680 -> 125452 kB cycle 0: rc 1, frames 5/5

## Not covered by this run (later phases)

- phase 2: a7z_csi_r_testpattern_colorbars_raw10: IMX214 V4L2_CID_TEST_PATTERN colour bars (imx214.c imx214_test_pattern_menu), RAW10, bit-exact host compare with first bad pixel
- phase 2: a7z_csi_r_testpattern_pn9_raw10: IMX214 PN9 pattern: link integrity, bit-exact compare
- phase 2: a7z_csi_l_testpattern_colorbars_raw10: same as CSI-R on the second sensor
- phase 3: isp_wb_gain_r_x2: colour-bar input, SUN60I_ISP_MOD_WB R gain x2 via sun60i-isp-params (V4L2_META_FMT_SUN60I_ISP_PARAMS): R/G 1.8-2.2x within 2 frames
- phase 3: isp_blc_ccm_gamma_toggle: toggle SUN60I_ISP_MOD_BLC / CCM / GAMMA one at a time and check the expected change
- phase 3: isp_stats_frame_id_300: sun60i-isp-stats (V4L2_META_FMT_SUN60I_ISP_STAT) frame_id continuity over 300 frames; AE zone mean vs measured Y mean
- phase 3: isp_ae_convergence: AE from min and max exposure on both channels: frames to +-10 %, overshoot, final error. AWB stays out until an AWB algorithm exists (owner decision)

## Kernel errors

- capture a7z_csi_r_isp_nv12_1080p: `[  360.704795] sun60i-isp 5900000.isp: TDM IRQ error status=0x00000008 st0=0x01000000 st1=0x00000000 rx0_fe=0x00000000 rx1_fe=0x00000000`
- capture a7z_csi_l_isp_nv12_1080p: `[  370.358835] sun60i-isp 5900000.isp: TDM IRQ error status=0x00000008 st0=0x02000000 st1=0x00000000 rx0_fe=0x00000000 rx1_fe=0x00000000`
- dual a7z_dual_isp_nv12_1080p: `[  374.211976] sun60i-isp 5900000.isp: TDM IRQ error status=0x00000008 st0=0x01000000 st1=0x00000000 rx0_fe=0x00000000 rx1_fe=0x00000000`
- dual a7z_dual_isp_nv12_1080p: `[  374.232752] sun60i-isp 5900000.isp: TDM IRQ error status=0x00000008 st0=0x02000000 st1=0x00000000 rx0_fe=0x00000000 rx1_fe=0x00000000`
- dual a7z_dual_isp_nv12_1080p: `[  376.306815] sun60i-isp 5900000.isp: TDM TX frame done timeout at stop`
- leak a7z_csi_r_isp_nv12_1080p: `[  383.890514] sun60i-isp 5900000.isp: TDM IRQ error status=0x00000008 st0=0x01000000 st1=0x00000000 rx0_fe=0x00000000 rx1_fe=0x00000000`

## Incomplete (not a full pass)

- tdm a7z_csi_r_isp_nv12_1080p: no 'TDM chN stop:' line in dmesg after the capture
- tdm a7z_csi_l_isp_nv12_1080p: no 'TDM chN stop:' line in dmesg after the capture
- tdm a7z_dual_isp_nv12_1080p:a7z_csi_r_isp_nv12_1080p: no 'TDM chN stop:' line in dmesg after the capture
- tdm a7z_dual_isp_nv12_1080p:a7z_csi_l_isp_nv12_1080p: no 'TDM chN stop:' line in dmesg after the capture
