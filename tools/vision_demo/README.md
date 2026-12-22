# Cubie Vision Demo: Wi-Fi Camera + NPU Detection + ISP Calibration Viewer

Offline-testable and board-ready implementation of the **Camera → NPU → PC App** demo (`TODO.md` Part III §2), supporting **Cubie A7Z v2** (`imx214` 70 mm stereo fixture), **Cubie A7A** (`ov5647` / `imx214`), and **Cubie A5E** (`ov5647`) over Wi-Fi with raw RGB24, compressed **H.264**, and **H.265/HEVC** streams plus live **ISP Calibration & 3A**.

## Files

| File | Role |
| :--- | :--- |
| [`protocol.py`](protocol.py) | `CUBV` v1 32-byte binary header + JSON detection/stats/`ISP_PARAMS`/`ISP_STATS` framing + `BOARD_PROFILES` |
| [`board_streamer.py`](board_streamer.py) | TCP streamer (`mock`, `file`, or `v4l2`), staged `rgb24`/`h264`/`h265` + `--detections`/`--no-detections` + ISP calibration responder |
| [`pc_viewer.py`](pc_viewer.py) | Python **Dear ImGui** (`imgui-bundle` + `implot` + OpenGL) & `--headless` viewer with Wi-Fi auto-reconnect, `CSI-L \| CSI-R` ordering, 180° flip, `.h264`/`.h265` recording, **ISP Calibration UI**, and **Board Validation (SSH)** |
| [`board_validator.py`](board_validator.py) | Strict SSH board validator checking kernel modules, V4L2/ISP/Cedrus drivers, `etnaviv`+Teflon NPU, installed `/usr/bin/*` binaries on `sdcard.img`, Wi-Fi IPv4, and thermals |
| [`run_viewer.sh`](run_viewer.sh) | Launcher using `tools/vision_demo/.venv/bin/python` |
| [`compressed_examples.py`](compressed_examples.py) | Runs all 6 staged raw & compressed examples with `ffprobe` + `ffmpeg` PSNR/SSIM verification |
| [`../../project-cubie-a5e/board/radxa/cubie_a7a/src/vision_stream_board.cpp`](../../project-cubie-a5e/board/radxa/cubie_a7a/src/vision_stream_board.cpp) | C++20 `Boost.Asio` coroutine (`io_context{1}` `epoll` on A55 `CPU 1`) + `concurrent_channel` zero-copy V4L2/Cedrus TCP framer + A55 `CPU 2` LUT/NEON NPU worker (keeping both A76 cores `CPU 6` & `CPU 7` free; installed as `/usr/bin/vision-stream-board`) |
| [`../../project-cubie-a5e/board/radxa/cubie_a7a/src/vision_stream_board.c`](../../project-cubie-a5e/board/radxa/cubie_a7a/src/vision_stream_board.c) | Legacy C11 `pthread` + `malloc`/`memcpy` baseline kept as `/usr/bin/vision-stream-board-legacy` for head-to-head A/B benchmarking (`--bench-local`) |
| [`../../testing/test_vision_demo.py`](../../testing/test_vision_demo.py) | Protocol tests, C ↔ Python wire check, staged raw/compressed/NPU/ISP tests, Wi-Fi reconnect, and strict `v4l2` checks |

---

## Staged Bring-Up Progression

| Stage | Description | Board / Sensor | Streamer Flags |
| :--- | :--- | :--- | :--- |
| **1** | Single camera uncompressed | `a7a` (`ov5647`) | `--board a7a --sensor ov5647 --codec rgb24 --no-detections` |
| **2** | Single camera compressed | `a7a` (`ov5647`) | `--board a7a --sensor ov5647 --codec h264 --no-detections` |
| **3** | Single camera + NPU detections (boxes drawn on PC) | `a7a` (`ov5647`) | `--board a7a --sensor ov5647 --codec rgb24 --detections` |
| **4** | Single camera compressed + NPU detections | `a7a` (`ov5647`) | `--board a7a --sensor ov5647 --codec h264 --detections` |
| **5** | Dual stereo 70 mm mount (`CSI-L \| CSI-R`) + H.265 + NPU | `a7z` (`imx214`) | `--board a7z --sensor imx214 --codec h265 --detections` |
| **A5E** | Low-bitrate Wi-Fi H.264 + NPU (2.0 TOPS) | `a5e` (`ov5647`) | `--board a5e --sensor ov5647 --codec h264 --bitrate-kbps 1000` |

---

## Wire Protocol (`CUBV` v1)

32-byte little-endian header (`<4sBBBBQQII`) followed by `payload_len` bytes (`<= 16 MiB`):

| Offset | Size | Field | Description |
| :--- | :--- | :--- | :--- |
| `0` | `4` | `magic` | `CUBV` (`0x43 0x55 0x42 0x56`) |
| `4` | `1` | `version` | `1` |
| `5` | `1` | `msg_type` | `1=HELLO`, `2=VIDEO_FRAME`, `3=DETECTIONS`, `4=STATS`, `5=ISP_PARAMS`, `6=ISP_STATS` |
| `6` | `1` | `cam_id` | `0`, `1`, ... (`0xFF` = global) |
| `7` | `1` | `flags` | Bit `0`: `KEYFRAME (0x01)`, Bit `1`: `MOCK_SOURCE (0x02)` |
| `8` | `8` | `seq` | Monotonic frame sequence per `cam_id` |
| `16` | `8` | `timestamp_us` | Monotonic capture timestamp (µs) |
| `24` | `4` | `codec` | `0=JSON`, `1=H264_ANNEXB`, `2=H265_ANNEXB`, `3=NV12_RAW`, `4=RGB24_RAW` |
| `28` | `4` | `payload_len` | Payload length in bytes |

---

## Setup & Localhost Quickstart (No Hardware Required)

```bash
uv venv tools/vision_demo/.venv
uv pip install --python tools/vision_demo/.venv/bin/python -r tools/vision_demo/requirements.txt

# Example: Stage 4 (OV5647 compressed H.264 + NPU detections + ISP Calibration UI)
python3 tools/vision_demo/board_streamer.py --board a7a --sensor ov5647 --source mock --codec h264 --port 5555
./tools/vision_demo/run_viewer.sh --host 127.0.0.1 --port 5555

# Run all 6 staged examples + ffprobe + PSNR/SSIM verification:
python3 tools/vision_demo/compressed_examples.py --example all

# Run automated test suite:
python3 -m unittest testing/test_vision_demo.py -v
```

---

## Board Validation & `sdcard.img` Test Apps

Buildroot (`BR2_PACKAGE_VISION_STREAM=y` in both `cubie_a7a_defconfig` and `cubie_a5e_defconfig`) installs the following onto `sdcard.img`:
- `/usr/bin/vision-stream-board` (zero-copy V4L2/Cedrus C streamer)
- `/usr/bin/vision-stream-py` (`board_streamer.py` + `protocol.py`)
- `/usr/bin/cam_check` and `/usr/bin/csi-enc-zerocopy` (plus rootfs overlay `a733-isp-3a`, `a7a-cam-capture`, `npu-smoke-test`)

Before streaming on hardware, validate the board over SSH (standalone or via the **Validate Board (SSH)** button inside the Dear ImGui viewer):
```bash
python3 tools/vision_demo/board_validator.py --host <BOARD_IP> --board a7z   # or a7a / a5e
# or through the viewer CLI:
./tools/vision_demo/run_viewer.sh --validate-board --host <BOARD_IP> --board a7z
```
