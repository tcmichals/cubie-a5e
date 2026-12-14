#!/usr/bin/env python3
"""Board / Mock TCP streamer for the CUBV v1 Camera + NPU + ISP Calibration Demo.

Supports the staged bring-up progression over Wi-Fi/TCP:
  Stage 1: Single camera uncompressed RGB24 (--codec rgb24 --no-detections)
  Stage 2: Single camera compressed H.264/H.265 (--codec h264 --no-detections)
  Stage 3: Single camera + NPU detections (--codec rgb24 --detections)
  Stage 4: Single camera compressed + NPU detections (--codec h264/h265 --detections)
  Stage 5: Dual stereo 70mm mount compressed + detections (--board a7z)

Also handles bidirectional ISP calibration (ISP_PARAMS from PC -> ISP_STATS back).
"""

from __future__ import annotations

import argparse
import math
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import threading
import time
from typing import Iterator

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from protocol import (  # noqa: E402
    BOARD_PROFILES,
    GLOBAL_CAM_ID,
    Codec,
    Detection,
    Flags,
    IspParams,
    MsgType,
    ProtocolError,
    decode_json,
    pack_json_packet,
    pack_packet,
    recv_packet,
)


def _read_pipe_chunk(stream, chunk_size: int) -> bytes:
    """Read available bytes immediately without waiting to fill BufferedReader."""
    if hasattr(stream, "fileno"):
        try:
            return os.read(stream.fileno(), chunk_size)
        except OSError:
            return b""
    return stream.read(chunk_size)


def iter_rgb24_frames(stream, frame_bytes: int) -> Iterator[tuple[bytes, bool]]:
    """Yield raw (frame_bytes, True) RGB24 frames from an ffmpeg pipe."""
    buf = bytearray()
    while True:
        chunk = _read_pipe_chunk(stream, max(65536, frame_bytes))
        if not chunk:
            break
        buf.extend(chunk)
        while len(buf) >= frame_bytes:
            frame = bytes(buf[:frame_bytes])
            del buf[:frame_bytes]
            yield frame, True


def iter_annexb_nals(stream, chunk_size: int = 65536) -> Iterator[bytes]:
    """Yield raw NAL unit payloads (without Annex-B start codes) from a byte stream."""
    buf = bytearray()

    def find_start(data: bytes | bytearray, pos: int) -> tuple[int, int]:
        idx3 = data.find(b"\x00\x00\x01", pos)
        idx4 = data.find(b"\x00\x00\x00\x01", pos)
        if idx3 == -1 and idx4 == -1:
            return -1, 0
        if idx4 != -1 and (idx3 == -1 or idx4 <= idx3):
            return idx4, 4
        return idx3, 3

    while True:
        chunk = _read_pipe_chunk(stream, chunk_size)
        if not chunk:
            break
        buf.extend(chunk)
        while True:
            s1, l1 = find_start(buf, 0)
            if s1 == -1:
                if len(buf) > 4:
                    del buf[:-4]
                break
            s2, _ = find_start(buf, s1 + l1)
            if s2 == -1:
                if s1 > 0:
                    del buf[:s1]
                break
            nal = bytes(buf[s1 + l1 : s2])
            del buf[:s2]
            if nal:
                yield nal

    s1, l1 = find_start(buf, 0)
    if s1 != -1:
        tail = bytes(buf[s1 + l1 :])
        if tail:
            yield tail


def iter_h264_access_units(stream) -> Iterator[tuple[bytes, bool]]:
    """Group Annex-B H.264 NAL units into (au_bytes, is_keyframe) frames."""
    au_nals: list[bytes] = []
    has_vcl = False
    is_idr = False

    def flush() -> tuple[bytes, bool]:
        data = b"".join(b"\x00\x00\x00\x01" + n for n in au_nals)
        key = is_idr
        au_nals.clear()
        return data, key

    for nal in iter_annexb_nals(stream):
        nal_type = nal[0] & 0x1F
        is_vcl = nal_type in (1, 5)
        starts_new_au = False

        if has_vcl:
            if nal_type in (6, 7, 8, 9):
                starts_new_au = True
            elif is_vcl and (len(nal) < 2 or (nal[1] & 0x80) != 0):
                starts_new_au = True

        if starts_new_au and au_nals:
            yield flush()
            has_vcl = False
            is_idr = False

        au_nals.append(nal)
        if is_vcl:
            has_vcl = True
        if nal_type == 5:
            is_idr = True

    if au_nals and has_vcl:
        yield flush()


def iter_hevc_access_units(stream) -> Iterator[tuple[bytes, bool]]:
    """Group Annex-B H.265/HEVC NAL units into (au_bytes, is_keyframe) frames."""
    au_nals: list[bytes] = []
    has_vcl = False
    is_irap = False

    def flush() -> tuple[bytes, bool]:
        data = b"".join(b"\x00\x00\x00\x01" + n for n in au_nals)
        key = is_irap
        au_nals.clear()
        return data, key

    for nal in iter_annexb_nals(stream):
        nal_type = (nal[0] >> 1) & 0x3F
        is_vcl = 0 <= nal_type <= 31
        is_prefix = nal_type in (32, 33, 34, 35, 39)
        starts_new_au = False

        if has_vcl:
            if is_prefix:
                starts_new_au = True
            elif is_vcl and (len(nal) < 3 or (nal[2] & 0x80) != 0):
                starts_new_au = True

        if starts_new_au and au_nals:
            yield flush()
            has_vcl = False
            is_irap = False

        au_nals.append(nal)
        if is_vcl:
            has_vcl = True
        if 16 <= nal_type <= 21:
            is_irap = True

    if au_nals and has_vcl:
        yield flush()


def synthetic_detections(cam_id: int, seq: int) -> list[Detection]:
    """Generate deterministic moving bounding boxes in [0, 1] coordinates."""
    phase = seq * 0.14 + cam_id * 1.3
    cx1 = 0.30 + 0.18 * math.sin(phase)
    cy1 = 0.45 + 0.14 * math.cos(phase * 0.8)
    w1, h1 = 0.20, 0.28

    dets = [
        Detection(
            x1=round(max(0.02, cx1 - w1 / 2), 4),
            y1=round(max(0.05, cy1 - h1 / 2), 4),
            x2=round(min(0.98, cx1 + w1 / 2), 4),
            y2=round(min(0.95, cy1 + h1 / 2), 4),
            score=round(0.86 + 0.08 * math.sin(phase * 0.5), 3),
            class_id=0,
            label="person",
        )
    ]
    if (seq + cam_id) % 2 == 0 or cam_id == 1:
        cx2 = 0.70 + 0.15 * math.cos(phase * 1.1)
        cy2 = 0.35 + 0.15 * math.sin(phase * 0.9)
        w2, h2 = 0.16, 0.18
        dets.append(
            Detection(
                x1=round(max(0.02, cx2 - w2 / 2), 4),
                y1=round(max(0.05, cy2 - h2 / 2), 4),
                x2=round(min(0.98, cx2 + w2 / 2), 4),
                y2=round(min(0.95, cy2 + h2 / 2), 4),
                score=round(0.79 + 0.09 * math.cos(phase * 0.7), 3),
                class_id=1,
                label="drone",
            )
        )
    return dets


def synthetic_isp_stats(cam_id: int, seq: int, sensor: str, params: IspParams) -> dict:
    """Build ISP 602 calibration & 3A telemetry reflecting applied IspParams."""
    base_pedestal = 256 if sensor == "imx214" else 64
    black_est = max(0, base_pedestal - params.blc)
    exp_scale = min(1.5, max(0.5, params.exposure_us / 16000.0)) * min(2.0, params.analog_gain)
    r_mean = round(min(255.0, 112.0 * params.r_gain * exp_scale), 2)
    g_mean = round(min(255.0, 118.0 * params.g_gain * exp_scale), 2)
    b_mean = round(min(255.0, 108.0 * params.b_gain * exp_scale), 2)
    luma_mean = round(0.299 * r_mean + 0.587 * g_mean + 0.114 * b_mean, 2)
    center = max(4, min(58, int((luma_mean / 255.0) * 63.0)))
    hist = []
    for i in range(64):
        dist = abs(i - center)
        val = int(max(10, 420 * math.exp(-(dist * dist) / 72.0) + 20 * math.sin(i * 0.4 + seq * 0.2)))
        hist.append(val)
    return {
        "cam_id": cam_id,
        "seq": seq,
        "sensor": sensor,
        "applied_params": params.to_dict(),
        "r_mean": r_mean,
        "g_mean": g_mean,
        "b_mean": b_mean,
        "luma_mean": luma_mean,
        "black_level_est": black_est,
        "hist": hist,
    }


def build_ffmpeg_cmd(args: argparse.Namespace, cam_id: int) -> list[str]:
    """Build the ffmpeg command producing RGB24, H.264, or H.265 bytes."""
    base = ["ffmpeg", "-hide_banner", "-loglevel", "error"]
    rate_flags = ["-re"] if args.realtime else []

    if args.source == "mock":
        src_filter = (
            f"testsrc2=size={args.width}x{args.height}:rate={args.fps}"
            if cam_id == 0
            else f"smptebars=size={args.width}x{args.height}:rate={args.fps}"
        )
        cmd = base + rate_flags + ["-f", "lavfi", "-i", src_filter]
        if args.max_frames > 0:
            cmd += ["-frames:v", str(args.max_frames)]
    elif args.source == "file":
        cmd = base + rate_flags + ["-stream_loop", "-1", "-i", args.input]
        cmd += ["-vf", f"scale={args.width}:{args.height},fps={args.fps}"]
        if args.max_frames > 0:
            cmd += ["-frames:v", str(args.max_frames)]
    elif args.source == "v4l2":
        dev = args.camera_specs[cam_id]["video_dev"]
        cmd = base + [
            "-f",
            "v4l2",
            "-input_format",
            args.v4l2_format,
            "-video_size",
            f"{args.width}x{args.height}",
            "-framerate",
            str(args.fps),
            "-i",
            dev,
        ]
        if args.max_frames > 0:
            cmd += ["-frames:v", str(args.max_frames)]
        if args.codec == "rgb24":
            cmd += ["-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
            return cmd
        enc = args.v4l2_encoder or ("hevc_v4l2m2m" if args.codec == "h265" else "h264_v4l2m2m")
        fmt = "hevc" if args.codec == "h265" else "h264"
        cmd += [
            "-c:v",
            enc,
            "-pix_fmt",
            "nv12" if enc.endswith("_v4l2m2m") else "yuv420p",
            "-b:v",
            f"{args.bitrate_kbps}k",
            "-g",
            str(args.gop),
            "-f",
            fmt,
            "-flush_packets",
            "1",
            "pipe:1",
        ]
        return cmd
    else:
        raise ValueError(f"unsupported source: {args.source}")

    if args.codec == "rgb24":
        cmd += ["-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
        return cmd

    br = args.bitrate_kbps
    gop = args.gop
    if args.codec == "h264":
        cmd += [
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-pix_fmt",
            "yuv420p",
            "-b:v",
            f"{br}k",
            "-maxrate",
            f"{br}k",
            "-bufsize",
            f"{br * 2}k",
            "-g",
            str(gop),
            "-keyint_min",
            str(gop),
            "-sc_threshold",
            "0",
            "-bf",
            "0",
            "-f",
            "h264",
            "-flush_packets",
            "1",
            "pipe:1",
        ]
    else:
        x265_params = (
            f"keyint={gop}:min-keyint={gop}:scenecut=0:repeat-headers=1:"
            f"vbv-maxrate={br}:vbv-bufsize={br * 2}:bframes=0:log-level=error"
        )
        cmd += [
            "-c:v",
            "libx265",
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-pix_fmt",
            "yuv420p",
            "-b:v",
            f"{br}k",
            "-x265-params",
            x265_params,
            "-f",
            "hevc",
            "-flush_packets",
            "1",
            "pipe:1",
        ]
    return cmd


def resolve_board_and_validate(args: argparse.Namespace) -> None:
    """Apply board profile defaults and strictly validate inputs."""
    profile = BOARD_PROFILES[args.board]
    args.profile = profile

    if args.cams is None:
        args.cams = int(profile["default_cams"])
    if args.cams not in (1, 2):
        raise SystemExit("--cams must be 1 or 2")
    if args.codec is None:
        args.codec = str(profile["default_codec"])
    if args.sensor is None:
        args.sensor = str(profile["sensor"])
    if args.bitrate_kbps is None:
        args.bitrate_kbps = int(profile["default_bitrate_kbps"])
    if args.gop is None:
        args.gop = max(1, args.fps)
    if args.detections is None:
        args.detections = args.source == "mock"

    specs: list[dict[str, str | int]] = []
    base_cams = profile["cameras"]
    for cam_id in range(args.cams):
        if cam_id < len(base_cams):
            spec = dict(base_cams[cam_id])
        else:
            spec = {
                "cam_id": cam_id,
                "name": f"CSI-{cam_id}",
                "position": "right" if cam_id == 0 else "left",
                "video_dev": f"/dev/video{cam_id}",
            }
        if cam_id < len(args.video_dev):
            spec["video_dev"] = args.video_dev[cam_id]
        specs.append(spec)
    args.camera_specs = specs

    if args.source == "file":
        if not args.input:
            raise SystemExit("ERROR: --input is required when --source=file")
        if not Path(args.input).is_file():
            raise SystemExit(f"ERROR: input file not found: {args.input}")
    elif args.source == "v4l2":
        if len(args.video_dev) > 0 and len(args.video_dev) < args.cams:
            raise SystemExit(
                f"ERROR: --cams={args.cams} requires {args.cams} --video-dev entries, got {len(args.video_dev)}"
            )
        for spec in specs:
            dev = str(spec["video_dev"])
            if not os.path.exists(dev):
                raise SystemExit(
                    f"ERROR: V4L2 device does not exist: {dev} "
                    "(strict hardware rule: refusing mock fallback)"
                )
            if not os.access(dev, os.R_OK):
                raise SystemExit(f"ERROR: V4L2 device is not readable: {dev}")

    if args.record_dir:
        Path(args.record_dir).mkdir(parents=True, exist_ok=True)


def stop_process(proc: subprocess.Popen | None) -> None:
    """Terminate an ffmpeg subprocess cleanly without leaving zombies."""
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2.0)
    except OSError:
        pass
    finally:
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass


class ClientSession:
    """Streams configured cameras and handles bidirectional ISP_PARAMS updates."""

    def __init__(self, conn: socket.socket, args: argparse.Namespace) -> None:
        self.conn = conn
        self.args = args
        self.send_lock = threading.Lock()
        self.isp_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.procs: list[subprocess.Popen] = []
        self.is_mock = args.source == "mock"
        self.base_flags = Flags.MOCK_SOURCE if self.is_mock else Flags.NONE
        if args.codec == "h265":
            self.codec_enum = Codec.H265_ANNEXB
        elif args.codec == "rgb24":
            self.codec_enum = Codec.RGB24_RAW
        else:
            self.codec_enum = Codec.H264_ANNEXB

        default_blc = 256 if args.sensor == "imx214" else 64
        self.isp_params: dict[int, IspParams] = {
            cid: IspParams(blc=default_blc) for cid in range(args.cams)
        }
        self.isp_dirty: dict[int, bool] = {cid: True for cid in range(args.cams)}
        self.isp_updates_received = 0

    def send_packet(self, data: bytes) -> None:
        with self.send_lock:
            self.conn.sendall(data)

    def send_hello(self) -> None:
        profile = self.args.profile
        cameras = [
            {
                "cam_id": int(spec["cam_id"]),
                "name": str(spec["name"]),
                "position": str(spec["position"]),
                "sensor": self.args.sensor,
                "width": self.args.width,
                "height": self.args.height,
                "fps": self.args.fps,
                "codec": self.args.codec,
                "bitrate_kbps": self.args.bitrate_kbps,
            }
            for spec in self.args.camera_specs
        ]
        hello = {
            "protocol": "CUBV/1",
            "board": self.args.board,
            "board_name": profile["name"],
            "soc": profile["soc"],
            "npu": profile["npu"],
            "sensor": self.args.sensor,
            "mount": profile["mount"] if self.args.cams == 2 else "single",
            "baseline_mm": profile["baseline_mm"] if self.args.cams == 2 else 0.0,
            "codec": self.args.codec,
            "bitrate_kbps": self.args.bitrate_kbps,
            "detections_enabled": bool(self.args.detections),
            "source": self.args.source,
            "mock": self.is_mock,
            "cameras": cameras,
        }
        pkt = pack_json_packet(
            msg_type=MsgType.HELLO,
            cam_id=GLOBAL_CAM_ID,
            seq=0,
            timestamp_us=time.monotonic_ns() // 1000,
            obj=hello,
            flags=self.base_flags,
        )
        self.send_packet(pkt)

    def _emit_isp_stats(self, cam_id: int, seq: int, ts_us: int) -> None:
        with self.isp_lock:
            params = self.isp_params.get(cam_id, IspParams())
            self.isp_dirty[cam_id] = False
        stats = synthetic_isp_stats(cam_id, seq, self.args.sensor, params)
        pkt = pack_json_packet(
            msg_type=MsgType.ISP_STATS,
            cam_id=cam_id,
            seq=seq,
            timestamp_us=ts_us,
            obj=stats,
            flags=self.base_flags,
        )
        self.send_packet(pkt)

    def _rx_control_loop(self) -> None:
        """Listen for ISP_PARAMS updates from the PC viewer."""
        while not self.stop_event.is_set():
            try:
                ready, _, _ = select.select([self.conn], [], [], 0.15)
            except (OSError, ValueError):
                break
            if not ready:
                continue
            try:
                hdr, payload = recv_packet(self.conn)
            except (EOFError, OSError, ProtocolError):
                break
            if hdr.msg_type == MsgType.ISP_PARAMS:
                obj = decode_json(payload)
                updated = IspParams.from_dict(obj)
                target_cams = (
                    list(self.isp_params.keys())
                    if hdr.cam_id == GLOBAL_CAM_ID
                    else [hdr.cam_id]
                )
                with self.isp_lock:
                    for cid in target_cams:
                        self.isp_params[cid] = updated
                        self.isp_dirty[cid] = True
                    self.isp_updates_received += 1
                for cid in target_cams:
                    try:
                        self._emit_isp_stats(cid, hdr.seq, time.monotonic_ns() // 1000)
                    except OSError:
                        break

    def _stream_camera(self, cam_id: int, errors: list[str]) -> None:
        cmd = build_ffmpeg_cmd(self.args, cam_id)
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.procs.append(proc)

        spec = self.args.camera_specs[cam_id]
        rec_file = None
        if self.args.record_dir and self.args.codec in ("h264", "h265"):
            ext = "h265" if self.args.codec == "h265" else "h264"
            rec_path = Path(self.args.record_dir) / f"{spec['name']}.{ext}"
            rec_file = open(rec_path, "wb")

        seq = 0
        t_start = time.monotonic()
        last_stats = t_start
        frames_since_stats = 0
        bytes_since_stats = 0
        total_bytes_sent = 0
        emit_dets = bool(self.args.detections)

        if self.args.codec == "h265":
            frame_iter = iter_hevc_access_units(proc.stdout)
        elif self.args.codec == "rgb24":
            frame_iter = iter_rgb24_frames(proc.stdout, self.args.width * self.args.height * 3)
        else:
            frame_iter = iter_h264_access_units(proc.stdout)

        try:
            assert proc.stdout is not None
            for frame_bytes, is_key in frame_iter:
                if self.stop_event.is_set():
                    break
                if self.args.max_frames > 0 and seq >= self.args.max_frames:
                    break

                if rec_file is not None:
                    rec_file.write(frame_bytes)

                ts_us = time.monotonic_ns() // 1000
                flags = self.base_flags | (Flags.KEYFRAME if is_key else Flags.NONE)

                if emit_dets:
                    dets = [d.to_dict() for d in synthetic_detections(cam_id, seq)]
                    det_obj = {
                        "cam_id": cam_id,
                        "seq": seq,
                        "timestamp_us": ts_us,
                        "infer_ms": 5.2 if self.args.board != "a5e" else 9.8,
                        "detections": dets,
                    }
                    det_pkt = pack_json_packet(
                        msg_type=MsgType.DETECTIONS,
                        cam_id=cam_id,
                        seq=seq,
                        timestamp_us=ts_us,
                        obj=det_obj,
                        flags=self.base_flags,
                    )
                    self.send_packet(det_pkt)

                with self.isp_lock:
                    need_isp = self.isp_dirty.get(cam_id, False) or (seq % 5 == 0)
                if need_isp:
                    self._emit_isp_stats(cam_id, seq, ts_us)

                vid_pkt = pack_packet(
                    msg_type=MsgType.VIDEO_FRAME,
                    cam_id=cam_id,
                    seq=seq,
                    timestamp_us=ts_us,
                    codec=self.codec_enum,
                    payload=frame_bytes,
                    flags=flags,
                )
                self.send_packet(vid_pkt)

                bytes_since_stats += len(frame_bytes)
                total_bytes_sent += len(frame_bytes)

                seq += 1
                frames_since_stats += 1
                now = time.monotonic()
                if now - last_stats >= 1.0:
                    dt = now - last_stats
                    fps = frames_since_stats / dt
                    kbps = (bytes_since_stats * 8.0 / 1000.0) / dt
                    stats_obj = {
                        "cam_id": cam_id,
                        "source": self.args.source,
                        "codec": self.args.codec,
                        "capture_fps": round(fps, 2),
                        "encode_fps": round(fps, 2),
                        "infer_fps": round(fps, 2) if emit_dets else 0.0,
                        "bitrate_kbps": round(kbps, 1),
                        "bytes_sent": total_bytes_sent,
                        "drops": 0,
                    }
                    stats_pkt = pack_json_packet(
                        msg_type=MsgType.STATS,
                        cam_id=cam_id,
                        seq=seq,
                        timestamp_us=ts_us,
                        obj=stats_obj,
                        flags=self.base_flags,
                    )
                    self.send_packet(stats_pkt)
                    last_stats = now
                    frames_since_stats = 0
                    bytes_since_stats = 0
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.stop_event.set()
        finally:
            if rec_file is not None:
                rec_file.close()
            stop_process(proc)
            if proc.returncode not in (0, None, -signal.SIGTERM, -signal.SIGKILL) and not self.stop_event.is_set():
                err = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
                errors.append(f"cam{cam_id} ffmpeg exited {proc.returncode}: {err.strip()}")
            if proc.stderr is not None:
                try:
                    proc.stderr.close()
                except OSError:
                    pass

    def run(self) -> int:
        errors: list[str] = []
        self.send_hello()
        ctrl_thread = threading.Thread(target=self._rx_control_loop, daemon=True)
        ctrl_thread.start()
        threads = [
            threading.Thread(target=self._stream_camera, args=(cam_id, errors), daemon=True)
            for cam_id in range(self.args.cams)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.stop_event.set()
        ctrl_thread.join(timeout=1.0)

        if errors:
            for e in errors:
                print(f"ERROR: {e}", file=sys.stderr)
            return 1
        return 0

    def close(self) -> None:
        self.stop_event.set()
        for proc in self.procs:
            stop_process(proc)
        try:
            self.conn.close()
        except OSError:
            pass


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="CUBV v1 Board/Mock Vision Streamer")
    ap.add_argument("--board", choices=tuple(BOARD_PROFILES), default="a7z",
                    help="board profile setting camera mount, sensor, NPU, and Wi-Fi bitrate")
    ap.add_argument("--sensor", choices=("ov5647", "imx214"), default=None,
                    help="camera sensor (default ov5647 on a7a/a5e, imx214 on a7z)")
    ap.add_argument("--host", default="0.0.0.0", help="bind address (default 0.0.0.0)")
    ap.add_argument("--port", type=int, default=5555, help="TCP port (0 for ephemeral)")
    ap.add_argument("--source", choices=("mock", "file", "v4l2"), default="mock")
    ap.add_argument("--codec", choices=("rgb24", "h264", "h265"), default=None,
                    help="video stream format (rgb24 uncompressed, h264, or h265)")
    ap.add_argument("--detections", dest="detections", action="store_true", default=None,
                    help="emit object detection packets (default on in mock mode)")
    ap.add_argument("--no-detections", dest="detections", action="store_false",
                    help="video-only mode without detection metadata")
    ap.add_argument("--bitrate-kbps", type=int, default=None,
                    help="target Wi-Fi video bitrate in kbps (default 2000 a7z/a7a, 1000 a5e)")
    ap.add_argument("--gop", type=int, default=None, help="IDR keyframe interval in frames (default = fps)")
    ap.add_argument("--input", default=None, help="input media path when --source=file")
    ap.add_argument("--mock-detections", action="store_true",
                    help="alias to emit synthetic detections in file mode")
    ap.add_argument("--video-dev", action="append", default=[], help="V4L2 device path (repeatable)")
    ap.add_argument("--v4l2-format", default="nv12", help="V4L2 input pixel format (default nv12)")
    ap.add_argument("--v4l2-encoder", default=None, help="ffmpeg encoder for v4l2 mode (auto h264/hevc_v4l2m2m)")
    ap.add_argument("--cams", type=int, default=None, help="number of camera channels (1 or 2; default from --board)")
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--height", type=int, default=360)
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--max-frames", type=int, default=0, help="frames per camera (0 = unlimited)")
    ap.add_argument("--realtime", dest="realtime", action="store_true", default=True,
                    help="pace mock/file ffmpeg source at realtime fps (default)")
    ap.add_argument("--no-realtime", dest="realtime", action="store_false",
                    help="encode mock/file source as fast as CPU allows (for CI/benchmarks)")
    ap.add_argument("--record-dir", default=None, help="optional directory to save raw .h264/.h265 bitstreams")
    ap.add_argument("--once", action="store_true", help="exit after handling one client")
    args = ap.parse_args(argv)
    if args.mock_detections:
        args.detections = True
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    resolve_board_and_validate(args)

    stop_server = threading.Event()

    def handle_sig(_signum, _frame) -> None:
        stop_server.set()

    signal.signal(signal.SIGINT, handle_sig)
    signal.signal(signal.SIGTERM, handle_sig)

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.settimeout(0.5)
    srv.bind((args.host, args.port))
    srv.listen(4)
    bound_port = srv.getsockname()[1]
    print(f"LISTENING {bound_port}", flush=True)

    rc = 0
    try:
        while not stop_server.is_set():
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            print(f"CLIENT {addr[0]}:{addr[1]}", flush=True)
            session = ClientSession(conn, args)
            try:
                rc = session.run()
            finally:
                session.close()
            if args.once:
                break
    finally:
        srv.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
