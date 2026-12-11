# Camera sweep: a7z (Radxa Cubie A7Z)

- Date: 20261210-112213
- Kernel: `7.1.0`
- Stages: preflight, compliance, capture, tdm, dual, leak
- cam_check: `{'host_path': '/home/tcmichals/projects/cubie/cubie-a5e/logs/camera-sweep-a7z-20261210-112213/raw/cam_check', 'board_path': '/tmp/camera-sweep/cam_check'}`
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
| isp_version | **NO** | `0x00000000 (expect 0x00602100, dmesg)` |
| cam_check | yes | `/tmp/camera-sweep/cam_check` |
| camera_irqs | yes | `19:          0          0          0          0          0          0          0          0    GICv3 149 Level     58008` |
| dmesg_clean_at_start | yes | `[]` |

## Cameras (found by entity name)

| Camera | Media | Sensor | Sensor subdev | Capture node | Linked | ISP | Missing |
| --- | --- | --- | --- | --- | --- | --- | --- |
| csi_r | /dev/media0 | imx214 3-0010 | /dev/v4l-subdev7 | /dev/video0 | True | True |  |
| csi_l | /dev/media1 | imx214 4-0010 | /dev/v4l-subdev3 | /dev/video1 | True | True |  |
