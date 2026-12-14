#!/usr/bin/env python3
"""Run and verify staged raw & compressed H.264/H.265 examples over localhost TCP.

Stages match the bring-up progression:
  1. stage1-ov5647-raw      : A7A single OV5647 uncompressed RGB24 (no detections)
  2. stage2-ov5647-h264     : A7A single OV5647 H.264 2 Mbps (no detections, PSNR/SSIM)
  3. stage3-ov5647-npu-raw  : A7A single OV5647 RGB24 + NPU detections drawn on PC
  4. stage4-ov5647-npu-h264 : A7A single OV5647 H.264 2 Mbps + NPU detections (PSNR/SSIM)
  5. stage5-a7z-stereo-h265 : A7Z dual IMX214 70mm stereo H.265 2 Mbps/cam + detections
  6. a5e-wifi-h264          : A5E single OV5647 low-bitrate Wi-Fi H.264 1 Mbps + detections
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
STREAMER = SCRIPT_DIR / "board_streamer.py"
VIEWER = SCRIPT_DIR / "pc_viewer.py"

EXAMPLES: dict[str, dict[str, Any]] = {
    "stage1-ov5647-raw": {
        "board": "a7a",
        "sensor": "ov5647",
        "cams": 1,
        "codec": "rgb24",
        "detections": False,
        "bitrate_kbps": 0,
        "width": 640,
        "height": 360,
        "fps": 15,
        "frames": 15,
    },
    "stage2-ov5647-h264": {
        "board": "a7a",
        "sensor": "ov5647",
        "cams": 1,
        "codec": "h264",
        "detections": False,
        "bitrate_kbps": 2000,
        "width": 640,
        "height": 360,
        "fps": 15,
        "frames": 30,
    },
    "stage3-ov5647-npu-raw": {
        "board": "a7a",
        "sensor": "ov5647",
        "cams": 1,
        "codec": "rgb24",
        "detections": True,
        "bitrate_kbps": 0,
        "width": 640,
        "height": 360,
        "fps": 15,
        "frames": 15,
    },
    "stage4-ov5647-npu-h264": {
        "board": "a7a",
        "sensor": "ov5647",
        "cams": 1,
        "codec": "h264",
        "detections": True,
        "bitrate_kbps": 2000,
        "width": 640,
        "height": 360,
        "fps": 15,
        "frames": 30,
    },
    "stage5-a7z-stereo-h265": {
        "board": "a7z",
        "sensor": "imx214",
        "cams": 2,
        "codec": "h265",
        "detections": True,
        "bitrate_kbps": 2000,
        "width": 640,
        "height": 360,
        "fps": 15,
        "frames": 30,
    },
    "a5e-wifi-h264": {
        "board": "a5e",
        "sensor": "ov5647",
        "cams": 1,
        "codec": "h264",
        "detections": True,
        "bitrate_kbps": 1000,
        "width": 640,
        "height": 360,
        "fps": 15,
        "frames": 30,
    },
}


def read_listening_port(proc: subprocess.Popen) -> int | None:
    """Read lines using readline() so stdout never blocks on read-ahead buffering."""
    assert proc.stdout is not None
    while True:
        line = proc.stdout.readline()
        if not line:
            return None
        if line.startswith("LISTENING "):
            return int(line.split()[1])


def probe_bitstream(path: Path) -> dict[str, Any]:
    """Run ffprobe on a raw .h264/.h265 file and return stream properties."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-count_frames",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=codec_name,width,height,nb_read_frames",
        "-of",
        "json",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(res.stdout)
    streams = data.get("streams", [])
    if not streams:
        raise RuntimeError(f"ffprobe found no video stream in {path}")
    st = streams[0]
    return {
        "codec_name": str(st["codec_name"]),
        "width": int(st["width"]),
        "height": int(st["height"]),
        "frames": int(st["nb_read_frames"]),
    }


def measure_psnr_ssim(
    path: Path,
    cam_id: int,
    width: int,
    height: int,
    fps: int,
    frames: int,
) -> dict[str, float]:
    """Measure real PSNR and SSIM of a recorded Annex-B stream vs the reference source."""
    fmt = "hevc" if path.suffix == ".h265" else "h264"
    src_filter = (
        f"testsrc2=size={width}x{height}:rate={fps}"
        if cam_id == 0
        else f"smptebars=size={width}x{height}:rate={fps}"
    )
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-r",
        str(fps),
        "-f",
        fmt,
        "-i",
        str(path),
        "-f",
        "lavfi",
        "-i",
        src_filter,
        "-filter_complex",
        (
            f"[0:v]trim=end_frame={frames},setpts=PTS-STARTPTS,split=2[d0][d1];"
            f"[1:v]trim=end_frame={frames},setpts=PTS-STARTPTS,format=yuv420p,split=2[r0][r1];"
            "[d0][r0]ssim;[d1][r1]psnr"
        ),
        "-f",
        "null",
        "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    m_ssim = re.search(r"All:([0-9.]+)", res.stderr)
    m_psnr = re.search(r"average:([0-9.]+|inf)", res.stderr)
    if not m_ssim or not m_psnr:
        raise RuntimeError(f"failed to parse SSIM/PSNR from ffmpeg output:\n{res.stderr}")
    psnr_val = 99.0 if m_psnr.group(1) == "inf" else float(m_psnr.group(1))
    return {
        "ssim_all": round(float(m_ssim.group(1)), 4),
        "psnr_avg_db": round(psnr_val, 2),
    }


def run_example(name: str, cfg: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    ex_dir = out_dir / name
    rec_dir = ex_dir / "recordings"
    snap_path = ex_dir / f"{name}.png"
    stats_path = ex_dir / "viewer_stats.json"
    ex_dir.mkdir(parents=True, exist_ok=True)
    rec_dir.mkdir(parents=True, exist_ok=True)

    det_flag = "--detections" if cfg["detections"] else "--no-detections"
    streamer_cmd = [
        sys.executable,
        str(STREAMER),
        "--board",
        cfg["board"],
        "--sensor",
        cfg["sensor"],
        "--source",
        "mock",
        "--cams",
        str(cfg["cams"]),
        "--codec",
        cfg["codec"],
        det_flag,
        "--width",
        str(cfg["width"]),
        "--height",
        str(cfg["height"]),
        "--fps",
        str(cfg["fps"]),
        "--max-frames",
        str(cfg["frames"] + (0 if cfg["codec"] == "rgb24" else 5)),
        "--no-realtime",
        "--once",
        "--port",
        "0",
    ]
    if cfg["bitrate_kbps"] > 0:
        streamer_cmd += ["--bitrate-kbps", str(cfg["bitrate_kbps"])]

    srv = subprocess.Popen(
        streamer_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        port = read_listening_port(srv)
        if port is None:
            err = srv.stderr.read() if srv.stderr else ""
            raise RuntimeError(f"{name}: streamer failed to listen: {err}")

        cli = subprocess.run(
            [
                sys.executable,
                str(VIEWER),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--headless",
                "--max-frames",
                str(cfg["frames"]),
                "--record-dir",
                str(rec_dir),
                "--save-snapshot",
                str(snap_path),
                "--stats-json",
                str(stats_path),
            ],
            capture_output=True,
            text=True,
            timeout=45,
        )
        if cli.returncode != 0:
            raise RuntimeError(f"{name}: viewer exited {cli.returncode}:\n{cli.stderr}")
        srv.wait(timeout=15)
        if srv.returncode != 0:
            err = srv.stderr.read() if srv.stderr else ""
            raise RuntimeError(f"{name}: streamer exited {srv.returncode}:\n{err}")
    finally:
        if srv.poll() is None:
            srv.terminate()
            srv.wait(timeout=5)
        for pipe in (srv.stdout, srv.stderr):
            if pipe is not None:
                pipe.close()

    summary = json.loads(stats_path.read_text())
    cam_reports: list[dict[str, Any]] = []
    for cid_str, cam in summary["cameras"].items():
        if cfg["codec"] == "rgb24":
            duration_s = max(0.001, cam["frames_decoded"] / cfg["fps"])
            actual_kbps = (cam["bytes_received"] * 8.0 / 1000.0) / duration_s
            cam_reports.append(
                {
                    "cam_id": int(cid_str),
                    "name": cam["name"],
                    "sensor": cam["sensor"],
                    "position": cam["position"],
                    "codec": "rgb24",
                    "frames": cam["frames_decoded"],
                    "matched_detections": cam["matched_detections"],
                    "actual_kbps": round(actual_kbps, 1),
                    "compression_ratio": 0.5,  # RGB24 is 2x larger than NV12
                    "psnr_avg_db": None,
                    "ssim_all": None,
                    "recorded_file": None,
                }
            )
            continue

        expected_probe_codec = "hevc" if cfg["codec"] == "h265" else "h264"
        rec_file = cam.get("recorded_file")
        if not rec_file or not Path(rec_file).is_file():
            raise RuntimeError(f"{name}: missing recorded bitstream for cam {cid_str}")
        rec_path = Path(rec_file)
        probe = probe_bitstream(rec_path)
        if probe["codec_name"] != expected_probe_codec:
            raise RuntimeError(
                f"{name}: expected {expected_probe_codec}, ffprobe got {probe['codec_name']}"
            )
        if probe["width"] != cfg["width"] or probe["height"] != cfg["height"]:
            raise RuntimeError(
                f"{name}: expected {cfg['width']}x{cfg['height']}, got {probe['width']}x{probe['height']}"
            )
        if probe["frames"] < cfg["frames"] - 2:
            raise RuntimeError(f"{name}: expected ~{cfg['frames']} frames, got {probe['frames']}")

        qual = measure_psnr_ssim(
            rec_path,
            cam_id=int(cid_str),
            width=cfg["width"],
            height=cfg["height"],
            fps=cfg["fps"],
            frames=probe["frames"],
        )
        raw_nv12_bytes = cfg["width"] * cfg["height"] * 3 // 2 * probe["frames"]
        file_bytes = rec_path.stat().st_size
        duration_s = probe["frames"] / cfg["fps"]
        actual_kbps = (file_bytes * 8.0 / 1000.0) / duration_s
        ratio = raw_nv12_bytes / max(1, file_bytes)

        cam_reports.append(
            {
                "cam_id": int(cid_str),
                "name": cam["name"],
                "sensor": cam["sensor"],
                "position": cam["position"],
                "codec": probe["codec_name"],
                "frames": probe["frames"],
                "matched_detections": cam["matched_detections"],
                "actual_kbps": round(actual_kbps, 1),
                "compression_ratio": round(ratio, 1),
                "psnr_avg_db": qual["psnr_avg_db"],
                "ssim_all": qual["ssim_all"],
                "recorded_file": str(rec_path),
            }
        )

    return {
        "example": name,
        "board": cfg["board"],
        "snapshot": str(snap_path),
        "cameras": cam_reports,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify staged raw & compressed streaming examples")
    ap.add_argument(
        "--example",
        choices=("all", *EXAMPLES.keys()),
        default="all",
        help="example stage to run",
    )
    ap.add_argument("--out-dir", default=None, help="directory for recorded streams, PNGs, and results.json")
    args = ap.parse_args(argv)

    names = list(EXAMPLES.keys()) if args.example == "all" else [args.example]
    tmp_ctx = None
    if args.out_dir:
        out_dir = Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
    else:
        tmp_ctx = tempfile.TemporaryDirectory(prefix="cubie_staged_")
        out_dir = Path(tmp_ctx.name)

    try:
        results = [run_example(name, EXAMPLES[name], out_dir) for name in names]
        print("| Stage / Example | Camera | Codec | Frames | Dets | Actual kbps | Ratio vs NV12 | PSNR (dB) | SSIM |")
        print("| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |")
        for ex in results:
            for c in ex["cameras"]:
                psnr_s = f"{c['psnr_avg_db']:.2f}" if c["psnr_avg_db"] is not None else "-"
                ssim_s = f"{c['ssim_all']:.4f}" if c["ssim_all"] is not None else "-"
                print(
                    f"| {ex['example']} | {c['name']} ({c['sensor']}) | {c['codec']} | "
                    f"{c['frames']} | {c['matched_detections']} | {c['actual_kbps']:.1f} | "
                    f"{c['compression_ratio']:.1f}x | {psnr_s} | {ssim_s} |"
                )
        if args.out_dir:
            (out_dir / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main())
