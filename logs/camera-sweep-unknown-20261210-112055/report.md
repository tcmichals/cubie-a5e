# Camera sweep: a7z (Radxa Cubie A7Z)

- Date: 20261210-112055
- Kernel: `7.1.0`
- Stages: preflight, compliance, capture, tdm, dual, leak
- cam_check: `{'host_path': '/home/tcmichals/projects/cubie/cubie-a5e/logs/camera-sweep-unknown-20261210-112055/raw/cam_check', 'board_path': '/tmp/camera-sweep/cam_check'}`
- **Overall: FAIL**

## Preflight

| Check | OK | Value |
| --- | --- | --- |
| kernel_modules_dir | yes | `/lib/modules/7.1.0` |
| board_profile | yes | `Radxa Cubie A7Z` |
| media_ctl_tool | yes | `media-ctl` |
| v4l2_compliance_tool | yes | `v4l2-compliance` |
| media_devices | yes | `/dev/media0 /dev/media1` |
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
| isp_version | no (info) | `not read: no ISP capture ran and no version line in dmesg` |
| cam_check | no (info) | `/tmp/camera-sweep/cam_check` |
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
| media:platform:5800800.csi | /dev/media0 | FAIL | 400/406 succeeded, 6 failed, 7 warnings |
| media:platform:5831000.csi | /dev/media1 | FAIL | 400/406 succeeded, 6 failed, 7 warnings |

## Captures

| Entry | Fourcc | Frames | fps (target) | Interval median/p95/max us | Outliers | Gaps | Short | Const | Verdict | Problems |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| a7z_csi_r_raw10_1080p | RG10 | -/- | - (48.65) | -/-/- | - | - | - | - | INCOMPLETE | cam_check not on the board (/tmp/camera-sweep/cam_check) |
| a7z_csi_r_isp_nv12_1080p | NV12 | -/- | - (48.65) | -/-/- | - | - | - | - | INCOMPLETE | cam_check not on the board (/tmp/camera-sweep/cam_check) |
| a7z_csi_l_raw10_1080p | RG10 | -/- | - (48.65) | -/-/- | - | - | - | - | INCOMPLETE | cam_check not on the board (/tmp/camera-sweep/cam_check) |
| a7z_csi_l_isp_nv12_1080p | NV12 | -/- | - (48.65) | -/-/- | - | - | - | - | INCOMPLETE | cam_check not on the board (/tmp/camera-sweep/cam_check) |

## TDM200 counters (dmesg 'TDM chN stop:')

| Capture | Ch | rx_fe | rx_f | tx_f | isp_f | Verdict | Details |
| --- | --- | --- | --- | --- | --- | --- | --- |
| a7z_csi_r_isp_nv12_1080p | 0 | - | - | - | - | INCOMPLETE | capture did not run |
| a7z_csi_l_isp_nv12_1080p | 1 | - | - | - | - | INCOMPLETE | capture did not run |

## Dual camera (simultaneous)

- a7z_dual_isp_nv12_1080p: **INCOMPLETE** cam_check not on the board (/tmp/camera-sweep/cam_check); cam_check not on the board (/tmp/camera-sweep/cam_check)
- a7z_dual_raw10_1080p: **INCOMPLETE** cam_check not on the board (/tmp/camera-sweep/cam_check); cam_check not on the board (/tmp/camera-sweep/cam_check)

## STREAMON/STREAMOFF cycles

- leak:a7z_csi_r_isp_nv12_1080p: **INCOMPLETE** - cycles, CMA available None -> None kB, CmaFree None -> None kB cam_check not on the board (/tmp/camera-sweep/cam_check)
- leak:a7z_csi_l_raw10_1080p: **INCOMPLETE** - cycles, CMA available None -> None kB, CmaFree None -> None kB cam_check not on the board (/tmp/camera-sweep/cam_check)

## Not covered by this run (later phases)

- phase 2: a7z_csi_r_testpattern_colorbars_raw10: IMX214 V4L2_CID_TEST_PATTERN colour bars (imx214.c imx214_test_pattern_menu), RAW10, bit-exact host compare with first bad pixel
- phase 2: a7z_csi_r_testpattern_pn9_raw10: IMX214 PN9 pattern: link integrity, bit-exact compare
- phase 2: a7z_csi_l_testpattern_colorbars_raw10: same as CSI-R on the second sensor
- phase 3: isp_wb_gain_r_x2: colour-bar input, SUN60I_ISP_MOD_WB R gain x2 via sun60i-isp-params (V4L2_META_FMT_SUN60I_ISP_PARAMS): R/G 1.8-2.2x within 2 frames
- phase 3: isp_blc_ccm_gamma_toggle: toggle SUN60I_ISP_MOD_BLC / CCM / GAMMA one at a time and check the expected change
- phase 3: isp_stats_frame_id_300: sun60i-isp-stats (V4L2_META_FMT_SUN60I_ISP_STAT) frame_id continuity over 300 frames; AE zone mean vs measured Y mean
- phase 3: isp_ae_convergence: AE from min and max exposure on both channels: frames to +-10 %, overshoot, final error. AWB stays out until an AWB algorithm exists (owner decision)

## Incomplete (not a full pass)

- preflight: cam_check not found at /tmp/camera-sweep/cam_check (capture checks cannot run)
- preflight: ISP version not checked (no ISP capture ran)
- captures a7z_csi_r_raw10_1080p: cam_check not on the board (/tmp/camera-sweep/cam_check)
- captures a7z_csi_r_isp_nv12_1080p: cam_check not on the board (/tmp/camera-sweep/cam_check)
- captures a7z_csi_l_raw10_1080p: cam_check not on the board (/tmp/camera-sweep/cam_check)
- captures a7z_csi_l_isp_nv12_1080p: cam_check not on the board (/tmp/camera-sweep/cam_check)
- tdm a7z_csi_r_isp_nv12_1080p: capture did not run
- tdm a7z_csi_l_isp_nv12_1080p: capture did not run
- dual a7z_dual_isp_nv12_1080p: cam_check not on the board (/tmp/camera-sweep/cam_check); cam_check not on the board (/tmp/camera-sweep/cam_check)
- dual a7z_dual_raw10_1080p: cam_check not on the board (/tmp/camera-sweep/cam_check); cam_check not on the board (/tmp/camera-sweep/cam_check)
- leak leak:a7z_csi_r_isp_nv12_1080p: cam_check not on the board (/tmp/camera-sweep/cam_check)
- leak leak:a7z_csi_l_raw10_1080p: cam_check not on the board (/tmp/camera-sweep/cam_check)
- cam_check push failed: push /home/tcmichals/projects/cubie/cubie-a5e/logs/camera-sweep-unknown-20261210-112055/raw/cam_check -> /tmp/camera-sweep/cam_check failed: rc=255 md5=[] want=bb4f941e86e64722ceeb99544970c3c4 ssh: connect to host 192.168.1.11 port 22: Connection refused

