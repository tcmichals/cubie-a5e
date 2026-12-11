# Camera sweep: a7z (Radxa Cubie A7Z)

- Date: 20261210-234909
- Kernel: `7.1.0`
- Stages: preflight, compliance, capture, tdm, dual, leak, 3a
- cam_check: `{'host_path': '/home/tcmichals/projects/cubie/cubie-a5e/logs/camera-sweep-a7z-20261210-234909/raw/cam_check', 'board_path': '/tmp/camera-sweep/cam_check'}`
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
| isp_version | yes | `0x00602100 (expect 0x00602100, debugfs after the first ISP capture)` |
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
| media:platform:5800800.csi | /dev/media0 | FAIL | 400/406 succeeded, 6 failed, 7 warnings |
| media:platform:5831000.csi | /dev/media1 | FAIL | 400/406 succeeded, 6 failed, 7 warnings |

## Captures

| Entry | Fourcc | Frames | fps (target) | Interval median/p95/max us | Outliers | Gaps | Short | Const | Verdict | Problems |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| a7z_csi_r_raw10_1080p | RG10 | 120/120 | 48.65 (48.65) | 20554/20569/20570 | 0 | 0 | 0 | 0 | PASS |  |
| a7z_csi_r_isp_nv12_1080p | NV12 | 120/120 | 30.01 (48.65) | 33324/33329/33336 | 0 | 0 | 0 | 0 | FAIL | fps 30.008 outside 48.65 +-3.0 % |
| a7z_csi_l_raw10_1080p | RG10 | 120/120 | 48.65 (48.65) | 20554/20568/20571 | 0 | 0 | 0 | 0 | PASS |  |
| a7z_csi_l_isp_nv12_1080p | NV12 | 120/120 | 30.01 (48.65) | 33324/33330/33343 | 0 | 0 | 0 | 0 | FAIL | fps 30.008 outside 48.65 +-3.0 % |

## TDM200 counters (dmesg 'TDM chN stop:')

| Capture | Ch | rx_fe | rx_f | tx_f | isp_f | Verdict | Details |
| --- | --- | --- | --- | --- | --- | --- | --- |
| a7z_csi_r_isp_nv12_1080p | 0 | 0 | 121 | 121 | 121 | PASS |  |
| a7z_csi_l_isp_nv12_1080p | 1 | 0 | 121 | 121 | 121 | PASS |  |
| a7z_dual_isp_nv12_1080p:a7z_csi_r_isp_nv12_1080p | 0 | 0 | 121 | 242 | 121 | PASS |  |
| a7z_dual_isp_nv12_1080p:a7z_csi_l_isp_nv12_1080p | 1 | 0 | 121 | 242 | 121 | PASS |  |

## Dual camera (simultaneous)

- a7z_dual_isp_nv12_1080p: **FAIL** a7z_csi_r_isp_nv12_1080p: fps 30.008 outside 48.65 +-3.0 %; a7z_csi_l_isp_nv12_1080p: fps 30.008 outside 48.65 +-3.0 %
  - a7z_csi_r_isp_nv12_1080p: FAIL, fps 30.01, frames 120
  - a7z_csi_l_isp_nv12_1080p: FAIL, fps 30.01, frames 120
- a7z_dual_raw10_1080p: **FAIL** a7z_csi_r_raw10_1080p: fps 30.008 outside 48.65 +-3.0 %; a7z_csi_l_raw10_1080p: fps 30.008 outside 48.65 +-3.0 %
  - a7z_csi_r_raw10_1080p: FAIL, fps 30.01, frames 120
  - a7z_csi_l_raw10_1080p: FAIL, fps 30.01, frames 120

## STREAMON/STREAMOFF cycles

- leak:a7z_csi_r_isp_nv12_1080p: **PASS** 20 cycles, CMA available 129672 -> 129672 kB, CmaFree 126948 -> 123004 kB 
- leak:a7z_csi_l_raw10_1080p: **PASS** 20 cycles, CMA available 129672 -> 129672 kB, CmaFree 123972 -> 113464 kB 

## Statistics and 3A loop (a733-isp-3a, no colour chart)

| Item | Stats | AE frames to +-tol (final, limit) | Stats R/G B/G | Frame R/G B/G (err) | Noise sigma Y/U/V (gain x) | AWB tap slope | Verdict | Problems |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| a7z_csi_r_3a | ae,awb,hist0 | None (12.027, dark) | 1.0011 1.0016 | 1.0027 1.0041 (0.0041) | 1.114/0.37/0.358 (8.0) | None | INCOMPLETE | scene too dark at the maximum exposure and gain (black or covered lens: AE mean 191.0 -> 192.4): stats-follow-exposure not checked |
| a7z_csi_l_3a | ae,awb,hist0 | None (11.955, dark) | 0.9972 1.0011 | 1.0024 1.0038 (0.0038) | 1.122/0.369/0.365 (8.0) | None | INCOMPLETE | scene too dark at the maximum exposure and gain (black or covered lens: AE mean 191.0 -> 191.3): stats-follow-exposure not checked |

Grey-world error and noise are measurements, not checks: they depend on the scene (neutral, static). Hard failures: tool or capture failure, statistics zero or stuck, AE statistics not following the exposure, AE not converging short of a range limit.

## Not covered by this run (later phases)

- phase 2: a7z_csi_r_testpattern_colorbars_raw10: IMX214 V4L2_CID_TEST_PATTERN colour bars (imx214.c imx214_test_pattern_menu), RAW10, bit-exact host compare with first bad pixel
- phase 2: a7z_csi_r_testpattern_pn9_raw10: IMX214 PN9 pattern: link integrity, bit-exact compare
- phase 2: a7z_csi_l_testpattern_colorbars_raw10: same as CSI-R on the second sensor
- phase 3: isp_wb_gain_r_x2: colour-bar input, SUN60I_ISP_MOD_WB R gain x2 via sun60i-isp-params (V4L2_META_FMT_SUN60I_ISP_PARAMS): R/G 1.8-2.2x within 2 frames
- phase 3: isp_blc_ccm_gamma_toggle: toggle SUN60I_ISP_MOD_BLC / CCM / GAMMA one at a time and check the expected change
- phase 3: isp_stats_frame_id_300: sun60i-isp-stats (V4L2_META_FMT_SUN60I_ISP_STAT) frame_id continuity over 300 frames; AE zone mean vs measured Y mean
- phase 3: isp_ae_from_max_exposure: AE from the maximum exposure (the 3a stage starts from start_exp_frac of the maximum); OV5647 needs its own gain model in a733-isp-3a

## Incomplete (not a full pass)

- isp3a a7z_csi_r_3a: scene too dark at the maximum exposure and gain (black or covered lens: AE mean 191.0 -> 192.4): stats-follow-exposure not checked
- isp3a a7z_csi_l_3a: scene too dark at the maximum exposure and gain (black or covered lens: AE mean 191.0 -> 191.3): stats-follow-exposure not checked
