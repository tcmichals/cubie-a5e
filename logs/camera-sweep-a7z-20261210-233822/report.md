# Camera sweep: a7z (Radxa Cubie A7Z)

- Date: 20261210-233822
- Kernel: `7.1.0`
- Stages: preflight, 3a
- cam_check: `{'host_path': '/home/tcmichals/projects/cubie/cubie-a5e/logs/camera-sweep-a7z-20261210-233822/raw/cam_check', 'board_path': '/tmp/camera-sweep/cam_check'}`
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
| isp_version | yes | `0x00602100 (expect 0x00602100, dmesg)` |
| cam_check | yes | `/tmp/camera-sweep/cam_check` |
| camera_irqs | yes | `19:        603          0          0          0          0          0          0          0    GICv3 149 Level     58008` |
| dmesg_clean_at_start | yes | `[]` |

## Cameras (found by entity name)

| Camera | Media | Sensor | Sensor subdev | Capture node | Linked | ISP | Missing |
| --- | --- | --- | --- | --- | --- | --- | --- |
| csi_r | /dev/media0 | imx214 3-0010 | /dev/v4l-subdev7 | /dev/video0 | True | True |  |
| csi_l | /dev/media1 | imx214 4-0010 | /dev/v4l-subdev3 | /dev/video1 | True | True |  |

## Statistics and 3A loop (a733-isp-3a, no colour chart)

| Item | Stats | AE frames to +-tol (final, limit) | Stats R/G B/G | Frame R/G B/G (err) | Noise sigma Y/U/V (gain x) | AWB tap slope | Verdict | Problems |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| a7z_csi_r_3a | ae,awb,hist0 | None (0.75, dark) | None None | 1.0001 1.0111 (0.0111) | 1.129/0.499/0.377 (8.0) | None | FAIL | AE statistics do not follow the exposure (exposure x128.00, AE mean 12.0 -> 12.0); HIST0 unchanged after the exposure change (stuck) |

Grey-world error and noise are measurements, not checks: they depend on the scene (neutral, static). Hard failures: tool or capture failure, statistics zero or stuck, AE statistics not following the exposure, AE not converging short of a range limit.
