#!/usr/bin/env python3
"""PC Viewer for the CUBV v1 Wi-Fi Camera + NPU + ISP Calibration Demo.

Connects to board_streamer.py (or vision_stream_board on Cubie A7Z/A7A/A5E),
decodes 1 or 2 RGB24 / H.264 / H.265 streams, synchronizes per-frame object
detections by (cam_id, seq), and renders:
  - Default GUI: Python Dear ImGui (imgui-bundle + implot + OpenGL textures)
    with side-by-side stereo ordering (CSI-L | CSI-R), detection boxes,
    180-deg mount flip, stereo crosshair, .h264/.h265 recording, and an
    interactive ISP Calibration & 3A panel (BLC, AWB gains, exposure, gamma,
    live luminance histogram, and JSON export).
  - Headless (--headless): PIL overlay renderer + JSON summary for CI/tests.
"""

from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import queue
import socket
import subprocess
import sys
import threading
import time
from typing import Any

from PIL import Image, ImageDraw, ImageFont

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from board_validator import (  # noqa: E402
    ValidationReport,
    format_report,
    validate_board,
)
from protocol import (  # noqa: E402
    GLOBAL_CAM_ID,
    Codec,
    Detection,
    Flags,
    Header,
    IspParams,
    MsgType,
    ProtocolError,
    decode_json,
    pack_json_packet,
    recv_packet,
)

CLASS_COLORS = [
    (0, 220, 120),
    (255, 180, 0),
    (80, 180, 255),
    (255, 90, 120),
    (200, 120, 255),
]

POSITION_ORDER = {"left": 0, "center": 1, "right": 2}


@dataclass
class FrameMeta:
    seq: int
    board_ts_us: int
    recv_monotonic_us: int
    is_mock: bool
    payload_bytes: int


@dataclass
class DetectionFrame:
    seq: int
    infer_ms: float
    detections: list[Detection]


@dataclass
class CameraMetrics:
    cam_id: int
    name: str
    position: str
    width: int
    height: int
    sensor: str = "ov5647"
    codec: str = "h264"
    frames_received: int = 0
    frames_decoded: int = 0
    detections_received: int = 0
    matched_detections: int = 0
    isp_stats_received: int = 0
    non_black_frames: int = 0
    drops: int = 0
    wifi_drops: int = 0
    bytes_received: int = 0
    mock_source: bool = False
    last_seq: int = -1
    last_infer_ms: float = 0.0
    last_latency_ms: float = 0.0
    latency_sum_ms: float = 0.0
    latency_samples: int = 0
    first_recv_t: float = 0.0
    last_recv_t: float = 0.0
    first_decode_t: float = 0.0
    last_decode_t: float = 0.0
    board_stats: dict[str, Any] = field(default_factory=dict)
    latest_isp_stats: dict[str, Any] = field(default_factory=dict)
    fps_hist: deque[float] = field(default_factory=lambda: deque(maxlen=120))
    bitrate_hist: deque[float] = field(default_factory=lambda: deque(maxlen=120))
    latency_hist: deque[float] = field(default_factory=lambda: deque(maxlen=120))
    infer_hist: deque[float] = field(default_factory=lambda: deque(maxlen=120))
    cpu_hist: deque[float] = field(default_factory=lambda: deque(maxlen=120))
    temp_hist: deque[float] = field(default_factory=lambda: deque(maxlen=120))
    decode_ts: deque[float] = field(default_factory=lambda: deque(maxlen=60))

    @property
    def fps(self) -> float:
        if len(self.decode_ts) >= 2:
            dt = self.decode_ts[-1] - self.decode_ts[0]
            if dt > 0.0:
                return (len(self.decode_ts) - 1) / dt
        if self.frames_decoded < 2 or self.last_decode_t <= self.first_decode_t:
            return 0.0
        return (self.frames_decoded - 1) / (self.last_decode_t - self.first_decode_t)

    @property
    def avg_latency_ms(self) -> float:
        if self.latency_samples == 0:
            return 0.0
        return self.latency_sum_ms / self.latency_samples

    @property
    def avg_bitrate_kbps(self) -> float:
        dt = self.last_recv_t - self.first_recv_t
        if dt <= 0.0 or self.bytes_received == 0:
            return 0.0
        return (self.bytes_received * 8.0 / 1000.0) / dt

    def to_summary(self, recorded_file: str | None = None) -> dict[str, Any]:
        return {
            "cam_id": self.cam_id,
            "name": self.name,
            "position": self.position,
            "sensor": self.sensor,
            "width": self.width,
            "height": self.height,
            "codec": self.codec,
            "frames_received": self.frames_received,
            "frames_decoded": self.frames_decoded,
            "detections_received": self.detections_received,
            "matched_detections": self.matched_detections,
            "isp_stats_received": self.isp_stats_received,
            "latest_isp_stats": self.latest_isp_stats,
            "non_black_frames": self.non_black_frames,
            "drops": self.drops,
            "wifi_drops": self.wifi_drops,
            "bytes_received": self.bytes_received,
            "avg_bitrate_kbps": round(self.avg_bitrate_kbps, 1),
            "mock_source": self.mock_source,
            "fps": round(self.fps, 2),
            "avg_latency_ms": round(self.avg_latency_ms, 2),
            "last_infer_ms": round(self.last_infer_ms, 2),
            "recorded_file": recorded_file,
        }


def render_frame(
    rgb_bytes: bytes,
    width: int,
    height: int,
    cam_name: str,
    seq: int,
    fps: float,
    latency_ms: float,
    infer_ms: float,
    drops: int,
    is_mock: bool,
    detections: list[Detection],
    flip_180: bool = False,
) -> tuple[Image.Image, bool]:
    """Render bounding boxes and HUD bar onto an RGB frame for headless/snapshots."""
    img = Image.frombytes("RGB", (width, height), rgb_bytes)
    if flip_180:
        img = img.rotate(180)
    non_black = any(hi > 0 for _, hi in img.getextrema())

    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()

    for det in detections:
        x1 = int(max(0.0, min(1.0, det.x1)) * width)
        y1 = int(max(0.0, min(1.0, det.y1)) * height)
        x2 = int(max(0.0, min(1.0, det.x2)) * width)
        y2 = int(max(0.0, min(1.0, det.y2)) * height)
        if x2 <= x1 or y2 <= y1:
            continue
        color = CLASS_COLORS[det.class_id % len(CLASS_COLORS)]
        draw.rectangle([x1, y1, x2, y2], outline=color, width=2)
        tag = f"{det.label} {det.score:.2f}"
        tx = x1
        ty = max(22, y1 - 14)
        tw = len(tag) * 6 + 6
        draw.rectangle([tx, ty, tx + tw, ty + 14], fill=color)
        draw.text((tx + 3, ty + 2), tag, fill=(0, 0, 0), font=font)

    draw.rectangle([0, 0, width, 20], fill=(16, 20, 28))
    badge = "[MOCK]" if is_mock else "[LIVE]"
    badge_color = (255, 190, 40) if is_mock else (60, 230, 130)
    draw.text((6, 4), badge, fill=badge_color, font=font)
    hud = (
        f"{cam_name} {width}x{height} | {fps:4.1f} fps | "
        f"lat {latency_ms:4.1f} ms | npu {infer_ms:4.1f} ms | "
        f"seq {seq} | drops {drops}"
    )
    draw.text((54, 4), hud, fill=(235, 240, 245), font=font)
    return img, non_black


class CameraPipeline:
    """Decodes one compressed/raw camera stream, records Annex-B, and syncs detections/ISP."""

    def __init__(
        self,
        cam_id: int,
        name: str,
        position: str,
        width: int,
        height: int,
        sensor: str = "ov5647",
        codec: str = "h264",
        drop_on_lag: bool = False,
        record_dir: str | None = None,
        render_pil: bool = True,
    ) -> None:
        self.cam_id = cam_id
        self.name = name
        self.position = position
        self.width = width
        self.height = height
        self.sensor = sensor
        self.codec = codec
        self.drop_on_lag = drop_on_lag
        self.record_dir = record_dir
        self.render_pil = render_pil
        self.metrics = CameraMetrics(
            cam_id=cam_id,
            name=name,
            position=position,
            sensor=sensor,
            width=width,
            height=height,
            codec=codec,
        )

        self.lock = threading.Lock()
        self.meta_queue: deque[FrameMeta] = deque(maxlen=128)
        self.det_by_seq: dict[int, DetectionFrame] = {}
        self.det_order: deque[int] = deque(maxlen=128)
        self.latest_det: DetectionFrame | None = None
        self.latest_detections: list[Detection] = []
        self.latest_image: Image.Image | None = None
        self.latest_rgb: bytes | None = None
        self.latest_rgb_seq: int = -1

        self._proc: subprocess.Popen | None = None
        self._reader_thread: threading.Thread | None = None
        self._writer_thread: threading.Thread | None = None
        self._write_q: queue.Queue[bytes | None] = queue.Queue(maxsize=32 if drop_on_lag else 128)
        self._synced_keyframe = False
        self._need_resync = False
        self._closed = False

        self._recording_enabled = bool(record_dir)
        self._rec_fp = None
        self._rec_synced = False
        self.recorded_file: str | None = None

        self._bw_window_start = time.monotonic()
        self._bw_window_bytes = 0

    def set_recording(self, enabled: bool, record_dir: str | None = None) -> None:
        with self.lock:
            if record_dir:
                self.record_dir = record_dir
            self._recording_enabled = enabled
            if not enabled and self._rec_fp is not None:
                self._rec_fp.flush()
                self._rec_fp.close()
                self._rec_fp = None
                self._rec_synced = False

    def _write_recording_locked(self, codec_id: Codec, is_key: bool, payload: bytes) -> None:
        if not self._recording_enabled or not self.record_dir:
            return
        if codec_id not in (Codec.H264_ANNEXB, Codec.H265_ANNEXB):
            return
        if not self._rec_synced:
            if not is_key:
                return
            self._rec_synced = True
        if self._rec_fp is None:
            Path(self.record_dir).mkdir(parents=True, exist_ok=True)
            ext = "h265" if codec_id == Codec.H265_ANNEXB else "h264"
            safe_name = self.name.replace("/", "_")
            out_path = Path(self.record_dir) / f"{safe_name}.{ext}"
            self._rec_fp = open(out_path, "wb")
            self.recorded_file = str(out_path)
        self._rec_fp.write(payload)

    def start_decoder(self, codec_id: Codec) -> None:
        if self._proc is not None or self._closed:
            return
        if codec_id not in (Codec.H264_ANNEXB, Codec.H265_ANNEXB):
            return
        fmt = "h264" if codec_id == Codec.H264_ANNEXB else "hevc"
        self.metrics.codec = fmt
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-flags",
            "low_delay",
            "-f",
            fmt,
            "-i",
            "pipe:0",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ]
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self._reader_thread = threading.Thread(target=self._read_decoded_frames, daemon=True)
        self._writer_thread = threading.Thread(target=self._write_decoder_loop, daemon=True)
        self._reader_thread.start()
        self._writer_thread.start()

    def _write_decoder_loop(self) -> None:
        while True:
            item = self._write_q.get()
            if item is None:
                break
            proc = self._proc
            if proc is None or proc.stdin is None:
                continue
            try:
                proc.stdin.write(item)
                proc.stdin.flush()
            except (BrokenPipeError, OSError):
                break
        proc = self._proc
        if proc is not None and proc.stdin is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass

    def _read_exact_stdout(self, n: int) -> bytes | None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return None
        buf = bytearray()
        while len(buf) < n:
            chunk = proc.stdout.read(n - len(buf))
            if not chunk:
                return None
            buf.extend(chunk)
        return bytes(buf)

    def _handle_decoded_rgb(self, rgb_bytes: bytes) -> None:
        now = time.monotonic()
        now_us = time.monotonic_ns() // 1000
        with self.lock:
            meta = (
                self.meta_queue.popleft()
                if self.meta_queue
                else FrameMeta(
                    seq=self.metrics.frames_decoded,
                    board_ts_us=0,
                    recv_monotonic_us=now_us,
                    is_mock=False,
                    payload_bytes=0,
                )
            )
            det_frame = self.det_by_seq.get(meta.seq)
            if det_frame is not None:
                self.metrics.matched_detections += 1
                detections = det_frame.detections
                infer_ms = det_frame.infer_ms
            elif self.latest_det is not None:
                detections = self.latest_det.detections
                infer_ms = self.latest_det.infer_ms
            else:
                detections = []
                infer_ms = 0.0

            self.metrics.frames_decoded += 1
            if self.metrics.first_decode_t == 0.0:
                self.metrics.first_decode_t = now
            self.metrics.last_decode_t = now
            self.metrics.decode_ts.append(now)
            latency_ms = max(0.0, (now_us - meta.recv_monotonic_us) / 1000.0)
            self.metrics.last_latency_ms = latency_ms
            self.metrics.latency_sum_ms += latency_ms
            self.metrics.latency_samples += 1
            self.metrics.last_infer_ms = infer_ms
            fps = self.metrics.fps
            drops = self.metrics.drops

            self.metrics.fps_hist.append(fps)
            self.metrics.latency_hist.append(latency_ms)
            self.metrics.infer_hist.append(infer_ms)

            self.latest_rgb = rgb_bytes
            self.latest_rgb_seq = meta.seq
            self.latest_detections = list(detections)

        if self.render_pil:
            img, non_black = render_frame(
                rgb_bytes=rgb_bytes,
                width=self.width,
                height=self.height,
                cam_name=self.name,
                seq=meta.seq,
                fps=fps,
                latency_ms=latency_ms,
                infer_ms=infer_ms,
                drops=drops,
                is_mock=meta.is_mock,
                detections=detections,
            )
            with self.lock:
                if non_black:
                    self.metrics.non_black_frames += 1
                self.latest_image = img
        else:
            non_black = any(b > 0 for b in rgb_bytes[::257])
            if non_black:
                with self.lock:
                    self.metrics.non_black_frames += 1

    def _read_decoded_frames(self) -> None:
        frame_bytes = self.width * self.height * 3
        while True:
            rgb = self._read_exact_stdout(frame_bytes)
            if rgb is None:
                break
            self._handle_decoded_rgb(rgb)

    def push_video(self, hdr: Header, payload: bytes) -> None:
        now = time.monotonic()
        recv_us = time.monotonic_ns() // 1000
        is_mock = bool(hdr.flags & Flags.MOCK_SOURCE)
        is_key = bool(hdr.flags & Flags.KEYFRAME)

        with self.lock:
            if self.metrics.first_recv_t == 0.0:
                self.metrics.first_recv_t = now
            self.metrics.last_recv_t = now
            self.metrics.bytes_received += len(payload)
            self._bw_window_bytes += len(payload)
            dt_bw = now - self._bw_window_start
            if dt_bw >= 0.5:
                self.metrics.bitrate_hist.append((self._bw_window_bytes * 8.0 / 1000.0) / dt_bw)
                self._bw_window_start = now
                self._bw_window_bytes = 0

            if self.metrics.last_seq >= 0 and hdr.seq > self.metrics.last_seq + 1:
                self.metrics.drops += hdr.seq - self.metrics.last_seq - 1
            self.metrics.last_seq = hdr.seq
            self.metrics.frames_received += 1
            self.metrics.mock_source = self.metrics.mock_source or is_mock

            self._write_recording_locked(hdr.codec, is_key, payload)

        if hdr.codec == Codec.RGB24_RAW:
            self.metrics.codec = "rgb24"
            expected = self.width * self.height * 3
            if len(payload) == expected:
                with self.lock:
                    self.meta_queue.append(
                        FrameMeta(hdr.seq, hdr.timestamp_us, recv_us, is_mock, len(payload))
                    )
                self._handle_decoded_rgb(payload)
            return

        if hdr.codec == Codec.NV12_RAW:
            self.metrics.codec = "nv12"
            expected = self.width * self.height * 3 // 2
            if len(payload) == expected:
                import numpy as np
                w, h = self.width, self.height
                y_plane = np.frombuffer(payload, dtype=np.uint8, count=w * h).reshape((h, w)).astype(np.int16)
                uv = np.frombuffer(payload, dtype=np.uint8, offset=w * h, count=w * h // 2).reshape((h // 2, w // 2, 2))
                u_plane = uv[:, :, 0].repeat(2, axis=0).repeat(2, axis=1).astype(np.int16) - 128
                v_plane = uv[:, :, 1].repeat(2, axis=0).repeat(2, axis=1).astype(np.int16) - 128
                r = np.clip(y_plane + ((359 * v_plane) >> 8), 0, 255).astype(np.uint8)
                g = np.clip(y_plane - ((88 * u_plane + 183 * v_plane) >> 8), 0, 255).astype(np.uint8)
                b = np.clip(y_plane + ((454 * u_plane) >> 8), 0, 255).astype(np.uint8)
                rgb_bytes = np.stack((r, g, b), axis=-1).tobytes()
                with self.lock:
                    self.meta_queue.append(
                        FrameMeta(hdr.seq, hdr.timestamp_us, recv_us, is_mock, len(payload))
                    )
                self._handle_decoded_rgb(rgb_bytes)
            return

        if not self._synced_keyframe or self._need_resync:
            if not is_key:
                with self.lock:
                    self.metrics.wifi_drops += 1
                return
            self._synced_keyframe = True
            self._need_resync = False

        self.start_decoder(hdr.codec)

        if self.drop_on_lag and self._write_q.full():
            dropped = 0
            while not self._write_q.empty():
                try:
                    self._write_q.get_nowait()
                    dropped += 1
                except queue.Empty:
                    break
            with self.lock:
                self.meta_queue.clear()
                self.metrics.wifi_drops += dropped
            if not is_key:
                self._need_resync = True
                with self.lock:
                    self.metrics.wifi_drops += 1
                return

        with self.lock:
            self.meta_queue.append(FrameMeta(hdr.seq, hdr.timestamp_us, recv_us, is_mock, len(payload)))
        self._write_q.put(payload)

    def push_detections(self, hdr: Header, obj: dict[str, Any]) -> None:
        raw_dets = obj.get("detections", [])
        dets = [Detection.from_dict(d) for d in raw_dets]
        seq = int(obj.get("seq", hdr.seq))
        infer_ms = float(obj.get("infer_ms", 0.0))
        df = DetectionFrame(seq=seq, infer_ms=infer_ms, detections=dets)
        with self.lock:
            self.metrics.detections_received += 1
            if len(self.det_order) == self.det_order.maxlen:
                old = self.det_order.popleft()
                self.det_by_seq.pop(old, None)
            self.det_order.append(seq)
            self.det_by_seq[seq] = df
            self.latest_det = df

    def push_stats(self, obj: dict[str, Any]) -> None:
        with self.lock:
            self.metrics.board_stats = dict(obj)
            if "cpu_pct" in obj:
                self.metrics.cpu_hist.append(float(obj["cpu_pct"]))
            if "temp_c" in obj:
                self.metrics.temp_hist.append(float(obj["temp_c"]))

    def push_isp_stats(self, obj: dict[str, Any]) -> None:
        with self.lock:
            self.metrics.isp_stats_received += 1
            self.metrics.latest_isp_stats = dict(obj)

    def reset_for_reconnect(self) -> None:
        """Flush decoder cleanly on TCP drop while preserving cumulative metrics."""
        self.flush_decoder()
        with self.lock:
            self.meta_queue.clear()
            self.det_by_seq.clear()
            self.det_order.clear()
            self.latest_det = None
            self.latest_detections = []
            self.metrics.last_seq = -1
            self.metrics.decode_ts.clear()
            self._synced_keyframe = False
            self._need_resync = False
            self._closed = False
            self._write_q = queue.Queue(maxsize=32 if self.drop_on_lag else 128)

    def flush_decoder(self) -> None:
        self._closed = True
        if self._proc is not None:
            try:
                self._write_q.put(None, timeout=1.0)
            except queue.Full:
                pass
            if self._writer_thread is not None:
                self._writer_thread.join(timeout=3.0)
            if self._reader_thread is not None:
                self._reader_thread.join(timeout=3.0)
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout=2.0)
            for pipe in (self._proc.stdout, self._proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass
            self._proc = None
            self._writer_thread = None
            self._reader_thread = None

    def flush_and_close(self) -> None:
        self.flush_decoder()
        with self.lock:
            if self._rec_fp is not None:
                self._rec_fp.flush()
                self._rec_fp.close()
                self._rec_fp = None


class VisionReceiver:
    """Connects over TCP (with optional Wi-Fi auto-reconnect) and demuxes CUBV v1 packets."""

    def __init__(
        self,
        host: str,
        port: int,
        max_frames: int = 0,
        reconnect: bool = False,
        drop_on_lag: bool = False,
        record_dir: str | None = None,
        render_pil: bool = True,
        test_isp_calib: bool = False,
    ) -> None:
        self.host = host
        self.port = port
        self.max_frames = max_frames
        self.reconnect = reconnect
        self.drop_on_lag = drop_on_lag
        self.record_dir = record_dir
        self.render_pil = render_pil
        self.test_isp_calib = test_isp_calib

        self.lock = threading.Lock()
        self.send_lock = threading.Lock()
        self.cameras: dict[int, CameraPipeline] = {}
        self.expected_cams: int = 1
        self.hello_info: dict[str, Any] = {}
        self.protocol_errors: list[str] = []
        self.status: str = "CONNECTING"
        self.reconnects: int = 0
        self.isp_params_sent: int = 0
        self._isp_seq = 0
        self._test_isp_sent = False
        self.stop_event = threading.Event()
        self.sock: socket.socket | None = None
        self._rx_thread: threading.Thread | None = None

    def send_isp_params(self, cam_id: int, params: IspParams) -> bool:
        """Send ISP_PARAMS calibration settings from PC viewer to the board."""
        pkt = pack_json_packet(
            msg_type=MsgType.ISP_PARAMS,
            cam_id=cam_id,
            seq=self._isp_seq,
            timestamp_us=time.monotonic_ns() // 1000,
            obj=params.to_dict(),
        )
        self._isp_seq += 1
        with self.send_lock:
            sock = self.sock
            if sock is None:
                return False
            try:
                sock.sendall(pkt)
                self.isp_params_sent += 1
                return True
            except OSError:
                return False

    def _get_or_create_cam(self, cam_id: int) -> CameraPipeline:
        with self.lock:
            if cam_id not in self.cameras:
                self.cameras[cam_id] = CameraPipeline(
                    cam_id=cam_id,
                    name=f"cam{cam_id}",
                    position="center",
                    width=640,
                    height=360,
                    drop_on_lag=self.drop_on_lag,
                    record_dir=self.record_dir,
                    render_pil=self.render_pil,
                )
            return self.cameras[cam_id]

    def _handle_hello(self, obj: dict[str, Any]) -> None:
        with self.lock:
            self.hello_info = obj
            cams = obj.get("cameras", [])
            if cams:
                self.expected_cams = len(cams)
            for c in cams:
                cid = int(c["cam_id"])
                name = str(c.get("name", f"cam{cid}"))
                pos = str(c.get("position", "center"))
                sensor = str(c.get("sensor", obj.get("sensor", "ov5647")))
                w = int(c.get("width", 640))
                h = int(c.get("height", 360))
                codec = str(c.get("codec", "h264"))
                if cid not in self.cameras:
                    self.cameras[cid] = CameraPipeline(
                        cam_id=cid,
                        name=name,
                        position=pos,
                        width=w,
                        height=h,
                        sensor=sensor,
                        codec=codec,
                        drop_on_lag=self.drop_on_lag,
                        record_dir=self.record_dir,
                        render_pil=self.render_pil,
                    )
                else:
                    cam = self.cameras[cid]
                    cam.name = name
                    cam.position = pos
                    cam.sensor = sensor
                    cam.metrics.name = name
                    cam.metrics.position = pos
                    cam.metrics.sensor = sensor
                    cam.metrics.codec = codec

        if self.test_isp_calib and not self._test_isp_sent:
            self._test_isp_sent = True
            self.send_isp_params(
                GLOBAL_CAM_ID,
                IspParams(
                    blc=128,
                    r_gain=1.35,
                    g_gain=1.0,
                    b_gain=1.15,
                    exposure_us=12000,
                    analog_gain=1.5,
                    gamma=2.2,
                    ae_enable=False,
                    awb_enable=False,
                    hist_enable=True,
                ),
            )

    def sorted_cameras(self) -> list[CameraPipeline]:
        with self.lock:
            cams = list(self.cameras.values())
        return sorted(cams, key=lambda c: (POSITION_ORDER.get(c.position, 1), c.cam_id))

    def all_cameras_done(self) -> bool:
        if self.max_frames <= 0:
            return False
        with self.lock:
            if len(self.cameras) < self.expected_cams:
                return False
            cams = list(self.cameras.values())
        return all(c.metrics.frames_decoded >= self.max_frames for c in cams)

    def _open_socket(self, timeout: float = 5.0) -> socket.socket:
        sock = socket.create_connection((self.host, self.port), timeout=timeout)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(0.25)
        return sock

    def _rx_loop(self) -> None:
        try:
            while not self.stop_event.is_set() and not self.all_cameras_done():
                if self.sock is None:
                    self.status = "RECONNECTING"
                    try:
                        sock = self._open_socket(timeout=2.0)
                        with self.send_lock:
                            self.sock = sock
                        self.reconnects += 1
                        self.status = "CONNECTED"
                    except OSError:
                        time.sleep(0.25)
                        continue

                try:
                    hdr, payload = recv_packet(self.sock)
                except socket.timeout:
                    if self.all_cameras_done():
                        break
                    continue
                except (EOFError, OSError):
                    with self.send_lock:
                        if self.sock is not None:
                            try:
                                self.sock.close()
                            except OSError:
                                pass
                            self.sock = None
                    if not self.reconnect or self.stop_event.is_set() or self.all_cameras_done():
                        self.status = "DISCONNECTED"
                        break
                    with self.lock:
                        cams = list(self.cameras.values())
                    for cam in cams:
                        cam.flush_decoder()
                    if self.all_cameras_done():
                        self.status = "DISCONNECTED"
                        break
                    for cam in cams:
                        cam.reset_for_reconnect()
                    self.status = "RECONNECTING"
                    time.sleep(0.25)
                    continue
                except ProtocolError as exc:
                    self.protocol_errors.append(str(exc))
                    print(f"WARN: protocol error (reconnecting={self.reconnect}): {exc}", file=sys.stderr)
                    with self.send_lock:
                        if self.sock is not None:
                            try:
                                self.sock.close()
                            except OSError:
                                pass
                            self.sock = None
                    if not self.reconnect or self.stop_event.is_set():
                        break
                    with self.lock:
                        cams = list(self.cameras.values())
                    for cam in cams:
                        cam.reset_for_reconnect()
                    self.status = "RECONNECTING"
                    time.sleep(0.25)
                    continue

                if hdr.msg_type == MsgType.HELLO:
                    self._handle_hello(decode_json(payload))
                elif hdr.msg_type == MsgType.VIDEO_FRAME:
                    self._get_or_create_cam(hdr.cam_id).push_video(hdr, payload)
                elif hdr.msg_type == MsgType.DETECTIONS:
                    self._get_or_create_cam(hdr.cam_id).push_detections(hdr, decode_json(payload))
                elif hdr.msg_type == MsgType.STATS:
                    self._get_or_create_cam(hdr.cam_id).push_stats(decode_json(payload))
                elif hdr.msg_type == MsgType.ISP_STATS:
                    self._get_or_create_cam(hdr.cam_id).push_isp_stats(decode_json(payload))

                if self.all_cameras_done():
                    break
        finally:
            self.stop_event.set()

    def connect(self, timeout: float = 10.0) -> None:
        if not self.reconnect:
            self.sock = self._open_socket(timeout=timeout)
            self.status = "CONNECTED"
        else:
            try:
                self.sock = self._open_socket(timeout=2.0)
                self.status = "CONNECTED"
            except OSError:
                self.sock = None
                self.status = "RECONNECTING"
        self._rx_thread = threading.Thread(target=self._rx_loop, daemon=True)
        self._rx_thread.start()

    def close(self) -> None:
        self.stop_event.set()
        with self.send_lock:
            if self.sock is not None:
                try:
                    self.sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    self.sock.close()
                except OSError:
                    pass
                self.sock = None
        if self._rx_thread is not None:
            self._rx_thread.join(timeout=3.0)
        with self.lock:
            cams = list(self.cameras.values())
        for cam in cams:
            cam.flush_and_close()

    def snapshot_composite(self, flip_180: bool = False) -> Image.Image | None:
        imgs: list[Image.Image] = []
        for cam in self.sorted_cameras():
            with cam.lock:
                if cam.latest_image is not None:
                    im = cam.latest_image.copy()
                elif cam.latest_rgb is not None:
                    im, _ = render_frame(
                        rgb_bytes=cam.latest_rgb,
                        width=cam.width,
                        height=cam.height,
                        cam_name=cam.name,
                        seq=cam.latest_rgb_seq,
                        fps=cam.metrics.fps,
                        latency_ms=cam.metrics.last_latency_ms,
                        infer_ms=cam.metrics.last_infer_ms,
                        drops=cam.metrics.drops,
                        is_mock=cam.metrics.mock_source,
                        detections=cam.latest_detections,
                        flip_180=flip_180,
                    )
                else:
                    im = None
            if im is not None:
                imgs.append(im)
        if not imgs:
            return None
        if len(imgs) == 1:
            return imgs[0]
        total_w = sum(im.width for im in imgs)
        max_h = max(im.height for im in imgs)
        canvas = Image.new("RGB", (total_w, max_h), (0, 0, 0))
        x = 0
        for im in imgs:
            canvas.paste(im, (x, 0))
            x += im.width
        return canvas

    def summary(self) -> dict[str, Any]:
        cams = {
            str(cam.cam_id): cam.metrics.to_summary(recorded_file=cam.recorded_file)
            for cam in self.sorted_cameras()
        }
        return {
            "hello": self.hello_info,
            "status": self.status,
            "reconnects": self.reconnects,
            "isp_params_sent": self.isp_params_sent,
            "protocol_errors": self.protocol_errors,
            "cameras": cams,
        }


def run_headless(receiver: VisionReceiver, save_snapshot: str | None, stats_json: str | None, flip_180: bool) -> int:
    while not receiver.stop_event.is_set():
        if receiver.all_cameras_done():
            break
        time.sleep(0.05)

    receiver.close()
    snap = receiver.snapshot_composite(flip_180=flip_180)
    if save_snapshot and snap is not None:
        Path(save_snapshot).parent.mkdir(parents=True, exist_ok=True)
        snap.save(save_snapshot)

    summary = receiver.summary()
    if stats_json:
        Path(stats_json).parent.mkdir(parents=True, exist_ok=True)
        Path(stats_json).write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return 1 if receiver.protocol_errors else 0


def run_imgui_gui(
    receiver: VisionReceiver,
    save_snapshot: str | None,
    stats_json: str | None,
    flip_180: bool,
    board: str = "a7z",
    ssh_user: str = "root",
    ssh_port: int = 22,
    gui_screenshot: str | None = None,
    gui_exit_after: float = 0.0,
    gui_record_mp4: str | None = None,
    gui_demo_tour: bool = False,
) -> int:
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        receiver.close()
        print("ERROR: no DISPLAY/WAYLAND_DISPLAY set; re-run with --headless", file=sys.stderr)
        return 2

    try:
        import numpy as np
        from OpenGL import GL
        from imgui_bundle import hello_imgui, imgui, immapp, implot
    except ImportError as exc:
        receiver.close()
        print(
            f"ERROR: Dear ImGui deps missing ({exc}). Launch via ./tools/vision_demo/run_viewer.sh",
            file=sys.stderr,
        )
        return 2

    state: dict[str, Any] = {
        "textures": {},
        "tex_sizes": {},
        "show_detections": True,
        "flip_180": flip_180,
        "stereo_crosshair": True,
        "recording": bool(receiver.record_dir),
        "rec_dir": receiver.record_dir or "/tmp/cubie_recordings",
        "last_msg": "",
        "isp": IspParams(blc=264, r_gain=1.05, g_gain=1.0, b_gain=2.65, exposure_us=36000, analog_gain=10.0),
        "isp_cam_idx": 0,
        "codec_idx": 2,
        "cam_sel_idx": 0,
        "detect_idx": 2,
        "restarting": False,
        "val_lock": threading.Lock(),
        "val_running": False,
        "val_show": False,
        "val_report": None,
    }

    CODEC_PRESETS = [
        ("H.264 HQ (QP18)", "h264", 18),
        ("H.264 Balanced (QP24)", "h264", 24),
        ("H.264 Fast (QP30)", "h264", 30),
        ("H.265 HQ (QP20)", "h265", 20),
        ("Uncompressed NV12", "nv12", 18),
    ]
    CAM_PRESETS = [
        ("Dual Stereo (CSI-L | CSI-R)", True, "/dev/video0", "/dev/video2", "/dev/v4l-subdev7", "/dev/i2c-3", "CSI-R", "/dev/media0", "imx214 3-0010", "sun60i-isp"),
        ("CSI-R (/dev/video0)", False, "/dev/video0", "/dev/video2", "/dev/v4l-subdev7", "/dev/i2c-3", "CSI-R", "/dev/media0", "imx214 3-0010", "sun60i-isp"),
        ("CSI-L (/dev/video1)", False, "/dev/video1", "/dev/video4", "/dev/v4l-subdev3", "/dev/i2c-4", "CSI-L", "/dev/media1", "imx214 4-0010", "sun60i-isp-ch1"),
    ]
    DETECT_PRESETS = [
        ("Detect: Off", ""),
        ("Detect: CPU 4T (Accurate)", "--npu-model /root/models/ssd_mobilenet_v1_quant.tflite --detect-cpu"),
        ("Detect: NPU (Teflon)", "--npu-model /root/models/ssd_mobilenet_v1_quant.tflite"),
    ]

    def restart_board_stream() -> None:
        if state["restarting"]:
            return
        state["restarting"] = True
        label, codec_arg, qp_arg = CODEC_PRESETS[state["codec_idx"]]
        cam_label, is_dual, vdev, pdev, sdev, vcmdev, cname, mdev, sens, isp_ent = CAM_PRESETS[state["cam_sel_idx"]]
        det_label, det_flags = DETECT_PRESETS[state["detect_idx"]]
        state["last_msg"] = f"Restarting board: {label} / {cam_label} / {det_label}..."

        def worker() -> None:
            dual_setup = (
                "media-ctl -d /dev/media1 -V '\"imx214 4-0010\":0 [fmt:SRGGB10_1X10/1920x1080]' 2>/dev/null || true; "
                "media-ctl -d /dev/media1 -V '\"sun60i-isp-ch1\":0 [fmt:SRGGB10_1X10/1920x1080]' 2>/dev/null || true; "
                "media-ctl -d /dev/media1 -V '\"sun60i-isp-ch1\":1 [fmt:YUYV8_1_5X8/1920x1080]' 2>/dev/null || true; "
            ) if is_dual else ""
            dual_flags = (
                "--device2 /dev/video1 --isp-params2 /dev/video4 --sensor-subdev2 /dev/v4l-subdev3 --vcm-i2c2 /dev/i2c-4"
            ) if is_dual else ""
            remote_cmd = (
                "if [ -f /tmp/vision_stream_loop.pid ]; then kill -9 $(cat /tmp/vision_stream_loop.pid) 2>/dev/null || true; fi; "
                "killall -9 vision-stream-board 2>/dev/null || true; "
                "sleep 0.3; "
                f"media-ctl -d {mdev} -V '\"{sens}\":0 [fmt:SRGGB10_1X10/1920x1080]' 2>/dev/null || true; "
                f"media-ctl -d {mdev} -V '\"{isp_ent}\":0 [fmt:SRGGB10_1X10/1920x1080]' 2>/dev/null || true; "
                f"media-ctl -d {mdev} -V '\"{isp_ent}\":1 [fmt:YUYV8_1_5X8/1920x1080]' 2>/dev/null || true; "
                f"{dual_setup}"
                f"nohup sh -c 'echo $$ > /tmp/vision_stream_loop.pid; while true; do "
                f"/usr/bin/vision-stream-board --board a7z --codec {codec_arg} --qp {qp_arg} "
                f"--device {vdev} --enc /dev/video6 --isp-params {pdev} --sensor-subdev {sdev} --vcm-i2c {vcmdev} --name {cname} "
                f"--port {receiver.port} --width 1920 --height 1080 --fps 30 {dual_flags} {det_flags}; sleep 0.5; done' "
                ">/tmp/vision_stream.log 2>&1 </dev/null &"
            )
            try:
                subprocess.run(
                    ["ssh", "-o", "ConnectTimeout=5", "-o", "StrictHostKeyChecking=no",
                     "-p", str(ssh_port), f"{ssh_user}@{receiver.host}", remote_cmd],
                    check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15,
                )
                state["last_msg"] = f"Board restarted: {label} ({cname})"
            except Exception as exc:
                state["last_msg"] = f"Restart failed: {exc}"
            finally:
                state["restarting"] = False

        threading.Thread(target=worker, daemon=True).start()

    def start_board_validation(target_board: str) -> None:
        with state["val_lock"]:
            if state["val_running"]:
                return
            state["val_running"] = True
            state["val_show"] = True

        def worker() -> None:
            rep = validate_board(host=receiver.host, board=target_board, user=ssh_user, port=ssh_port)
            with state["val_lock"]:
                state["val_report"] = rep
                state["val_running"] = False

        threading.Thread(target=worker, daemon=True).start()

    def upload_texture(cam: CameraPipeline) -> int | None:
        with cam.lock:
            rgb = cam.latest_rgb
            w, h = cam.width, cam.height
        if rgb is None:
            return None

        tex_id = state["textures"].get(cam.cam_id)
        if tex_id is None:
            tex_id = int(GL.glGenTextures(1))
            GL.glBindTexture(GL.GL_TEXTURE_2D, tex_id)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
            state["textures"][cam.cam_id] = tex_id
            state["tex_sizes"][cam.cam_id] = (0, 0)

        GL.glBindTexture(GL.GL_TEXTURE_2D, tex_id)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        arr = np.frombuffer(rgb, dtype=np.uint8)
        if state["tex_sizes"][cam.cam_id] != (w, h):
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGB, w, h, 0, GL.GL_RGB, GL.GL_UNSIGNED_BYTE, arr)
            state["tex_sizes"][cam.cam_id] = (w, h)
        else:
            GL.glTexSubImage2D(GL.GL_TEXTURE_2D, 0, 0, 0, w, h, GL.GL_RGB, GL.GL_UNSIGNED_BYTE, arr)
        return tex_id

    def draw_gui() -> None:
        if (not receiver.reconnect and receiver.stop_event.is_set()) or receiver.all_cameras_done():
            hello_imgui.get_runner_params().app_shall_exit = True
            return

        hello = receiver.hello_info
        board_id = hello.get("board", "a7a")
        board_name = hello.get("board_name", board_id)
        sensor_name = hello.get("sensor", "ov5647")
        npu_name = hello.get("npu", "Vivante NPU")
        mount = hello.get("mount", "single")
        baseline = hello.get("baseline_mm", 0.0)
        is_mock = bool(hello.get("mock", False))

        status_color = (
            imgui.ImVec4(0.25, 0.90, 0.45, 1.0)
            if receiver.status == "CONNECTED"
            else imgui.ImVec4(1.0, 0.72, 0.20, 1.0)
        )
        imgui.text_colored(status_color, f"[{receiver.status}]")
        imgui.same_line()
        imgui.text(f"{receiver.host}:{receiver.port} | {board_name} | {sensor_name.upper()} | {npu_name}")
        imgui.same_line()
        badge_col = imgui.ImVec4(1.0, 0.78, 0.20, 1.0) if is_mock else imgui.ImVec4(0.25, 0.90, 0.55, 1.0)
        imgui.text_colored(badge_col, "[MOCK]" if is_mock else "[LIVE]")
        if mount == "stereo_70mm":
            imgui.same_line()
            imgui.text(f"| Stereo Mount {baseline:.0f} mm")
        imgui.same_line()
        imgui.text(f"| Reconnects: {receiver.reconnects}")
        first_cams = receiver.sorted_cameras()
        bs = next((c.metrics.board_stats for c in first_cams if c.metrics.board_stats), None)
        if bs:
            imgui.same_line()
            imgui.text_colored(
                imgui.ImVec4(0.45, 0.95, 0.65, 1.0),
                f"| Board CPU: {bs.get('cpu_pct', 0.0):.1f}% | Temp: {bs.get('temp_c', 0.0):.1f}C",
            )

        _, state["show_detections"] = imgui.checkbox("Detections", state["show_detections"])
        imgui.same_line()
        _, state["flip_180"] = imgui.checkbox("180° Flip", state["flip_180"])
        imgui.same_line()
        _, state["stereo_crosshair"] = imgui.checkbox("Crosshair", state["stereo_crosshair"])
        imgui.same_line()
        if imgui.button("Save Snapshot"):
            snap = receiver.snapshot_composite(flip_180=state["flip_180"])
            if snap is not None:
                out = save_snapshot or f"/tmp/cubie_vision_{int(time.time())}.png"
                snap.save(out)
                state["last_msg"] = f"Saved {out}"
        imgui.same_line()
        rec_label = "Stop Recording" if state["recording"] else "Record Annex-B"
        if imgui.button(rec_label):
            state["recording"] = not state["recording"]
            for cam in receiver.sorted_cameras():
                cam.set_recording(state["recording"], state["rec_dir"])
            state["last_msg"] = f"Recording -> {state['rec_dir']}" if state["recording"] else "Recording stopped"
        imgui.same_line()
        if imgui.button("Validate Board (SSH)"):
            start_board_validation(hello.get("board", board))
        if state["last_msg"]:
            imgui.same_line()
            imgui.text_colored(imgui.ImVec4(0.55, 0.85, 1.0, 1.0), state["last_msg"])

        # Stream / Compression / Camera / NPU live control bar
        imgui.set_next_item_width(180.0)
        _, state["codec_idx"] = imgui.combo(
            "Codec", state["codec_idx"], [c[0] for c in CODEC_PRESETS]
        )
        imgui.same_line()
        imgui.set_next_item_width(170.0)
        _, state["cam_sel_idx"] = imgui.combo(
            "Camera", state["cam_sel_idx"], [c[0] for c in CAM_PRESETS]
        )
        imgui.same_line()
        imgui.set_next_item_width(190.0)
        _, state["detect_idx"] = imgui.combo(
            "Detector", state["detect_idx"], [d[0] for d in DETECT_PRESETS]
        )
        imgui.same_line()
        if imgui.button("Restart Stream" if not state["restarting"] else "Restarting..."):
            restart_board_stream()

        imgui.separator()

        cams = receiver.sorted_cameras()
        avail = imgui.get_content_region_avail()
        bottom_h = 320.0
        video_area_h = max(260.0, avail.y - bottom_h - 10.0)

        if cams:
            cols = max(1, len(cams))
            panel_w = (avail.x - 10.0 * (cols - 1)) / cols
            for idx, cam in enumerate(cams):
                if idx > 0:
                    imgui.same_line()
                imgui.begin_child(f"cam_panel_{cam.cam_id}", imgui.ImVec2(panel_w, video_area_h), True)
                with cam.lock:
                    m = cam.metrics
                    dets = list(cam.latest_detections)
                    fps_v = m.fps
                    lat_v = m.last_latency_ms
                    inf_v = m.last_infer_ms
                    kbps_v = m.bitrate_hist[-1] if m.bitrate_hist else m.avg_bitrate_kbps
                    seq_v = m.last_seq
                    drops_v = m.drops + m.wifi_drops
                    codec_s = m.codec.upper()
                    pos_s = cam.position.upper()

                imgui.text(
                    f"{cam.name} [{pos_s}] ({codec_s}) | {fps_v:.1f} FPS | "
                    f"{kbps_v / 1000.0:.2f} Mbps | lat {lat_v:.1f} ms | npu {inf_v:.1f} ms | "
                    f"seq {seq_v} | drops {drops_v}"
                )

                tex_id = upload_texture(cam)
                if tex_id is not None:
                    box = imgui.get_content_region_avail()
                    scale = min(box.x / max(1, cam.width), box.y / max(1, cam.height))
                    disp_w = max(64.0, cam.width * scale)
                    disp_h = max(48.0, cam.height * scale)
                    uv0 = imgui.ImVec2(1.0, 1.0) if state["flip_180"] else imgui.ImVec2(0.0, 0.0)
                    uv1 = imgui.ImVec2(0.0, 0.0) if state["flip_180"] else imgui.ImVec2(1.0, 1.0)
                    p0 = imgui.get_cursor_screen_pos()
                    imgui.image(imgui.ImTextureRef(tex_id), imgui.ImVec2(disp_w, disp_h), uv0, uv1)
                    dl = imgui.get_window_draw_list()

                    if state["stereo_crosshair"]:
                        cx = p0.x + disp_w * 0.5
                        cy = p0.y + disp_h * 0.5
                        col_xhair = imgui.get_color_u32(imgui.ImVec4(0.3, 0.9, 1.0, 0.45))
                        dl.add_line(imgui.ImVec2(p0.x, cy), imgui.ImVec2(p0.x + disp_w, cy), col_xhair, 1.0)
                        dl.add_line(imgui.ImVec2(cx, p0.y), imgui.ImVec2(cx, p0.y + disp_h), col_xhair, 1.0)

                    if state["show_detections"]:
                        for det in dets:
                            x1, y1, x2, y2 = det.x1, det.y1, det.x2, det.y2
                            if state["flip_180"]:
                                x1, x2 = 1.0 - x2, 1.0 - x1
                                y1, y2 = 1.0 - y2, 1.0 - y1
                            sx1 = p0.x + max(0.0, min(1.0, x1)) * disp_w
                            sy1 = p0.y + max(0.0, min(1.0, y1)) * disp_h
                            sx2 = p0.x + max(0.0, min(1.0, x2)) * disp_w
                            sy2 = p0.y + max(0.0, min(1.0, y2)) * disp_h
                            if sx2 <= sx1 or sy2 <= sy1:
                                continue
                            r, g, b = CLASS_COLORS[det.class_id % len(CLASS_COLORS)]
                            col_u32 = imgui.get_color_u32(imgui.ImVec4(r / 255.0, g / 255.0, b / 255.0, 1.0))
                            dl.add_rect(imgui.ImVec2(sx1, sy1), imgui.ImVec2(sx2, sy2), col_u32, rounding=0.0, thickness=2.0)
                            tag = f"{det.label} {det.score:.2f}"
                            dl.add_rect_filled(
                                imgui.ImVec2(sx1, max(p0.y, sy1 - 16.0)),
                                imgui.ImVec2(sx1 + len(tag) * 7.5 + 8.0, max(p0.y, sy1 - 16.0) + 16.0),
                                col_u32,
                            )
                            dl.add_text(
                                imgui.ImVec2(sx1 + 4.0, max(p0.y, sy1 - 16.0) + 1.0),
                                imgui.get_color_u32(imgui.ImVec4(0.0, 0.0, 0.0, 1.0)),
                                tag,
                            )
                else:
                    imgui.text("Waiting for keyframe...")
                imgui.end_child()

        # Bottom row: Telemetry ImPlot (left 60%) + ISP Calibration & 3A (right 40%)
        left_w = (avail.x - 10.0) * 0.58
        right_w = avail.x - left_w - 10.0

        imgui.begin_child("telemetry_plots", imgui.ImVec2(left_w, bottom_h), True)
        plot_third = (left_w - 32.0) / 3.0
        if implot.begin_plot("Wi-Fi Bitrate (kbps)", imgui.ImVec2(plot_third, bottom_h - 20.0)):
            implot.setup_axes("Sample", "kbps", implot.AxisFlags_.auto_fit, implot.AxisFlags_.auto_fit)
            for cam in cams:
                with cam.lock:
                    vals = list(cam.metrics.bitrate_hist)
                if vals:
                    implot.plot_line(cam.name, np.asarray(vals, dtype=np.float64))
            implot.end_plot()
        imgui.same_line()
        if implot.begin_plot("Latency & NPU (ms)", imgui.ImVec2(plot_third, bottom_h - 20.0)):
            implot.setup_axes("Frame", "ms", implot.AxisFlags_.auto_fit, implot.AxisFlags_.auto_fit)
            for cam in cams:
                with cam.lock:
                    lat_vals = list(cam.metrics.latency_hist)
                    inf_vals = list(cam.metrics.infer_hist)
                if lat_vals:
                    implot.plot_line(f"{cam.name} lat", np.asarray(lat_vals, dtype=np.float64))
                if inf_vals:
                    implot.plot_line(f"{cam.name} npu", np.asarray(inf_vals, dtype=np.float64))
            implot.end_plot()
        imgui.same_line()
        if implot.begin_plot("Board CPU % & Temp C", imgui.ImVec2(plot_third, bottom_h - 20.0)):
            implot.setup_axes("Sec", "% / C", implot.AxisFlags_.auto_fit, 0)
            implot.setup_axis_limits(implot.ImAxis_.y1, 0.0, 100.0, imgui.Cond_.always)
            cpu_vals: list[float] = []
            temp_vals: list[float] = []
            for cam in cams:
                with cam.lock:
                    if cam.metrics.cpu_hist:
                        cpu_vals = list(cam.metrics.cpu_hist)
                        temp_vals = list(cam.metrics.temp_hist)
                        break
            if cpu_vals:
                implot.plot_line("CPU %", np.asarray(cpu_vals, dtype=np.float64))
            if temp_vals:
                implot.plot_line("Temp C", np.asarray(temp_vals, dtype=np.float64))
            implot.end_plot()
        imgui.end_child()

        imgui.same_line()
        imgui.begin_child("isp_calibration", imgui.ImVec2(right_w, bottom_h), True)
        imgui.text(f"ISP 602 Calibration & 3A ({sensor_name.upper()})")
        isp_cam = cams[min(state["isp_cam_idx"], len(cams) - 1)] if cams else None
        isp_stats = isp_cam.metrics.latest_isp_stats if isp_cam else {}
        if isp_stats:
            imgui.text(
                f"RGB: {isp_stats.get('r_mean', 0):.1f}/{isp_stats.get('g_mean', 0):.1f}/"
                f"{isp_stats.get('b_mean', 0):.1f} | Y={isp_stats.get('luma_mean', 0):.1f} | "
                f"BLC_est={isp_stats.get('black_level_est', 0)}"
            )
        p: IspParams = state["isp"]
        released = False
        c_blc, p.blc = imgui.slider_int("BLC", p.blc, 0, 512)
        released |= imgui.is_item_deactivated_after_edit()
        c_rg, p.r_gain = imgui.slider_float("R Gain", p.r_gain, 0.25, 4.0)
        released |= imgui.is_item_deactivated_after_edit()
        c_gg, p.g_gain = imgui.slider_float("G Gain", p.g_gain, 0.25, 4.0)
        released |= imgui.is_item_deactivated_after_edit()
        c_bg, p.b_gain = imgui.slider_float("B Gain", p.b_gain, 0.25, 4.0)
        released |= imgui.is_item_deactivated_after_edit()
        c_exp, p.exposure_us = imgui.slider_int("Exposure us", p.exposure_us, 100, 100000)
        released |= imgui.is_item_deactivated_after_edit()
        c_ag, p.analog_gain = imgui.slider_float("Analog Gain", p.analog_gain, 1.0, 16.0)
        released |= imgui.is_item_deactivated_after_edit()
        c_gam, p.gamma = imgui.slider_float("Gamma", p.gamma, 0.5, 3.5)
        released |= imgui.is_item_deactivated_after_edit()
        c_foc, p.focus = imgui.slider_int("Focus (DW9714)", p.focus, 0, 1023)
        released |= imgui.is_item_deactivated_after_edit()
        c_tp, p.test_pattern = imgui.combo(
            "Test Pattern",
            p.test_pattern,
            ["Disabled (Live)", "Color Bars", "Solid Color", "Grey Color Bars", "PN9"],
        )
        if released or c_tp:
            target_id = isp_cam.cam_id if isp_cam is not None else GLOBAL_CAM_ID
            ok = receiver.send_isp_params(target_id, p)
            state["last_msg"] = f"Applied ISP/Focus/Pattern -> cam {target_id}" if ok else "ISP send failed"
        _, p.ae_enable = imgui.checkbox("AE", p.ae_enable)
        imgui.same_line()
        _, p.awb_enable = imgui.checkbox("AWB", p.awb_enable)
        imgui.same_line()
        _, p.hist_enable = imgui.checkbox("HIST0", p.hist_enable)

        if imgui.button("Apply to Board"):
            target_id = isp_cam.cam_id if isp_cam is not None else GLOBAL_CAM_ID
            ok = receiver.send_isp_params(target_id, p)
            state["last_msg"] = f"Sent ISP_PARAMS -> cam {target_id}" if ok else "ISP send failed (disconnected)"
        imgui.same_line()
        if imgui.button("Auto WB"):
            if isp_cam is not None:
                with isp_cam.lock:
                    raw_rgb = isp_cam.latest_rgb
                if raw_rgb and len(raw_rgb) == isp_cam.width * isp_cam.height * 3:
                    arr = np.frombuffer(raw_rgb, dtype=np.uint8).reshape((-1, 3))
                    r_m, g_m, b_m = float(arr[:, 0].mean()), float(arr[:, 1].mean()), float(arr[:, 2].mean())
                    if r_m > 5.0 and g_m > 5.0 and b_m > 5.0:
                        p.r_gain = float(np.clip(p.r_gain * (g_m / r_m), 0.25, 4.0))
                        p.b_gain = float(np.clip(p.b_gain * (g_m / b_m), 0.25, 4.0))
                        target_id = isp_cam.cam_id
                        receiver.send_isp_params(target_id, p)
                        state["last_msg"] = f"Auto WB: R={p.r_gain:.2f} G={p.g_gain:.2f} B={p.b_gain:.2f}"
        imgui.same_line()
        if imgui.button("Reset Defaults"):
            state["isp"] = IspParams(blc=264 if sensor_name == "imx214" else 64, r_gain=1.05, g_gain=1.0, b_gain=2.65, exposure_us=36000, analog_gain=10.0)
        imgui.same_line()
        if imgui.button("Save Calib JSON"):
            calib_out = f"/tmp/isp_calib_{board_id}_{sensor_name}.json"
            Path(calib_out).write_text(json.dumps(p.to_dict(), indent=2) + "\n")
            state["last_msg"] = f"Saved {calib_out}"

        hist = isp_stats.get("hist", [])
        if hist and implot.begin_plot("ISP Luminance Hist", imgui.ImVec2(right_w - 20.0, 72.0)):
            implot.setup_axes(None, None, implot.AxisFlags_.auto_fit, implot.AxisFlags_.auto_fit)
            implot.plot_line("HIST0", np.asarray(hist, dtype=np.float64))
            implot.end_plot()
        imgui.end_child()

        if imgui.is_key_pressed(imgui.Key.q) or imgui.is_key_pressed(imgui.Key.escape):
            hello_imgui.get_runner_params().app_shall_exit = True
        if gui_demo_tour:
            el = time.monotonic() - gui_start_t
            p_tour: IspParams = state["isp"]
            step = tour_state["step"]
            if step == 0 and el >= 3.0:
                p_tour.test_pattern = 1  # Color Bars
                receiver.send_isp_params(GLOBAL_CAM_ID, p_tour)
                state["last_msg"] = "Demo Tour: Test Pattern -> Color Bars (live)"
                tour_state["step"] = 1
            elif step == 1 and el >= 5.0:
                p_tour.test_pattern = 0  # Disabled (Live)
                state["flip_180"] = True
                receiver.send_isp_params(GLOBAL_CAM_ID, p_tour)
                state["last_msg"] = "Demo Tour: Live + 180 deg Flip"
                tour_state["step"] = 2
            elif step == 2 and el >= 7.0:
                state["flip_180"] = False
                p_tour.analog_gain = 14.0
                receiver.send_isp_params(GLOBAL_CAM_ID, p_tour)
                state["last_msg"] = "Demo Tour: Live Analog Gain -> 14.0"
                tour_state["step"] = 3
            elif step == 3 and el >= 8.5:
                p_tour.analog_gain = 10.0
                receiver.send_isp_params(GLOBAL_CAM_ID, p_tour)
                state["last_msg"] = "Demo Tour: Dual 1080p30 H.264 + NPU (Gain 10.0)"
                tour_state["step"] = 4
        if gui_exit_after > 0.0 and (time.monotonic() - gui_start_t) >= gui_exit_after:
            hello_imgui.get_runner_params().app_shall_exit = True

    def on_before_swap() -> None:
        if not gui_record_mp4:
            return
        now_rec = time.monotonic()
        if (now_rec - gui_start_t) < 1.2 or (now_rec - rec_state["last_t"]) < 0.10:
            return
        vp = GL.glGetIntegerv(GL.GL_VIEWPORT)
        rw, rh = int(vp[2]), int(vp[3])
        if rw <= 64 or rh <= 64:
            return
        if rec_state["proc"] is None:
            Path(gui_record_mp4).parent.mkdir(parents=True, exist_ok=True)
            rec_state["w"], rec_state["h"] = rw, rh
            rec_state["proc"] = subprocess.Popen(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-f", "rawvideo", "-pix_fmt", "rgb24",
                    "-s", f"{rw}x{rh}", "-r", "10", "-i", "-",
                    "-vf", "vflip,scale=trunc(iw/2)*2:trunc(ih/2)*2",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-crf", "24", "-movflags", "+faststart",
                    gui_record_mp4,
                ],
                stdin=subprocess.PIPE,
            )
        if rec_state["proc"] is not None and rec_state["proc"].stdin is not None and rw == rec_state["w"] and rh == rec_state["h"]:
            GL.glPixelStorei(GL.GL_PACK_ALIGNMENT, 1)
            raw_fb = GL.glReadPixels(0, 0, rw, rh, GL.GL_RGB, GL.GL_UNSIGNED_BYTE)
            try:
                rec_state["proc"].stdin.write(raw_fb)
                rec_state["last_t"] = now_rec
            except BrokenPipeError:
                pass

        if state["val_show"]:
            opened, keep = imgui.begin("Board Driver & App Validation (SSH)", True)
            if not keep:
                state["val_show"] = False
            if opened:
                with state["val_lock"]:
                    running = state["val_running"]
                    rep: ValidationReport | None = state["val_report"]
                if running:
                    imgui.text("Running SSH preflight checks...")
                elif rep is not None:
                    ok_col = (
                        imgui.ImVec4(0.25, 0.90, 0.45, 1.0)
                        if rep.overall_ok
                        else imgui.ImVec4(1.0, 0.30, 0.30, 1.0)
                    )
                    imgui.text_colored(
                        ok_col,
                        f"Overall: {'PASS' if rep.overall_ok else 'FAIL'} ({rep.board} @ {rep.host})",
                    )
                    imgui.separator()
                    for c in rep.checks:
                        ccol = (
                            imgui.ImVec4(0.25, 0.90, 0.45, 1.0)
                            if c.ok
                            else imgui.ImVec4(1.0, 0.30, 0.30, 1.0)
                        )
                        imgui.text_colored(ccol, "[PASS]" if c.ok else "[FAIL]")
                        imgui.same_line()
                        imgui.text(f"{c.name}: {c.value}" + (f" ({c.detail})" if c.detail else ""))
            imgui.end()

    def on_exit() -> None:
        for tex_id in state["textures"].values():
            try:
                GL.glDeleteTextures([tex_id])
            except Exception:
                pass
        receiver.close()

    runner_params = hello_imgui.RunnerParams()
    runner_params.app_window_params.window_title = "Cubie Vision Demo (Wi-Fi Camera + NPU + ISP)"
    runner_params.app_window_params.window_geometry.size = (1440, 920)
    runner_params.imgui_window_params.default_imgui_window_type = (
        hello_imgui.DefaultImGuiWindowType.provide_full_screen_window
    )
    if hasattr(runner_params.imgui_window_params, "remember_window_state"):
        runner_params.imgui_window_params.remember_window_state = False
    elif hasattr(runner_params, "ini_disable"):
        runner_params.ini_disable = True
    runner_params.callbacks.show_gui = draw_gui
    runner_params.callbacks.before_swap = on_before_swap
    runner_params.callbacks.before_exit = on_exit

    gui_start_t = time.monotonic()
    rec_state: dict[str, Any] = {"proc": None, "last_t": 0.0, "w": 0, "h": 0}
    tour_state: dict[str, int] = {"step": 0}
    addons = immapp.AddOnsParams()
    addons.with_implot = True

    immapp.run(runner_params, addons)

    if rec_state["proc"] is not None:
        try:
            if rec_state["proc"].stdin is not None:
                rec_state["proc"].stdin.close()
            rec_state["proc"].wait(timeout=10)
        except Exception:
            pass

    if gui_screenshot:
        arr = hello_imgui.final_app_window_screenshot()
        if arr is not None and getattr(arr, "size", 0) > 0:
            Path(gui_screenshot).parent.mkdir(parents=True, exist_ok=True)
            img = Image.fromarray(arr)
            if Path(gui_screenshot).suffix.lower() in (".jpg", ".jpeg") and img.mode == "RGBA":
                img = img.convert("RGB")
            img.save(gui_screenshot, quality=92)

    if save_snapshot:
        snap = receiver.snapshot_composite(flip_180=state["flip_180"])
        if snap is not None:
            Path(save_snapshot).parent.mkdir(parents=True, exist_ok=True)
            snap.save(save_snapshot)
    if stats_json:
        Path(stats_json).parent.mkdir(parents=True, exist_ok=True)
        Path(stats_json).write_text(json.dumps(receiver.summary(), indent=2) + "\n")
    return 1 if receiver.protocol_errors else 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="CUBV v1 PC Viewer (Dear ImGui + Headless)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5555)
    ap.add_argument("--headless", action="store_true", help="decode and render without GUI/X11")
    ap.add_argument("--max-frames", type=int, default=0, help="stop after N decoded frames per camera (0 = unlimited)")
    ap.add_argument("--reconnect", dest="reconnect", action="store_true", default=None,
                    help="auto-reconnect on Wi-Fi/TCP drop (default on in GUI, off in headless)")
    ap.add_argument("--no-reconnect", dest="reconnect", action="store_false",
                    help="disable auto-reconnect")
    ap.add_argument("--drop-on-lag", dest="drop_on_lag", action="store_true", default=None,
                    help="drop queued frames when decoder lags (default on in GUI, off in headless)")
    ap.add_argument("--no-drop-on-lag", dest="drop_on_lag", action="store_false")
    ap.add_argument("--record-dir", default=None, help="directory to save raw compressed .h264/.h265 streams")
    ap.add_argument("--flip-180", action="store_true", help="rotate frames 180 deg (inverted camera mount)")
    ap.add_argument("--test-isp-calib", action="store_true",
                    help="send a test ISP_PARAMS calibration packet on connect (for CI)")
    ap.add_argument("--validate-board", action="store_true",
                    help="validate board drivers/apps over SSH and exit (0=PASS, 1=FAIL)")
    ap.add_argument("--board", choices=("a7z", "a7a", "a5e"), default="a7z",
                    help="expected board profile for SSH validation")
    ap.add_argument("--ssh-user", default="root")
    ap.add_argument("--ssh-port", type=int, default=22)
    ap.add_argument("--save-snapshot", default=None, help="save composite annotated PNG on exit")
    ap.add_argument("--gui-screenshot", default=None, help="save Dear ImGui app window screenshot on exit")
    ap.add_argument("--gui-record-mp4", default=None, help="record Dear ImGui app window to H.264 MP4 at 10 fps")
    ap.add_argument("--gui-demo-tour", action="store_true", help="cycle live Test Pattern, 180-flip, and Analog Gain during GUI run")
    ap.add_argument("--gui-exit-after", type=float, default=0.0, help="auto-exit GUI after N seconds (0 = manual)")
    ap.add_argument("--stats-json", default=None, help="write summary JSON on exit")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.validate_board:
        report = validate_board(
            host=args.host, board=args.board, user=args.ssh_user, port=args.ssh_port
        )
        print(format_report(report))
        if args.stats_json:
            Path(args.stats_json).parent.mkdir(parents=True, exist_ok=True)
            Path(args.stats_json).write_text(json.dumps(report.to_dict(), indent=2) + "\n")
        return 0 if report.overall_ok else 1

    reconnect = (not args.headless) if args.reconnect is None else args.reconnect
    drop_on_lag = (not args.headless) if args.drop_on_lag is None else args.drop_on_lag

    receiver = VisionReceiver(
        host=args.host,
        port=args.port,
        max_frames=args.max_frames,
        reconnect=reconnect,
        drop_on_lag=drop_on_lag,
        record_dir=args.record_dir,
        render_pil=args.headless or bool(args.save_snapshot),
        test_isp_calib=args.test_isp_calib,
    )
    try:
        receiver.connect()
    except OSError as exc:
        print(f"ERROR: failed to connect to {args.host}:{args.port}: {exc}", file=sys.stderr)
        return 1

    if args.headless:
        return run_headless(receiver, args.save_snapshot, args.stats_json, args.flip_180)
    return run_imgui_gui(
        receiver,
        args.save_snapshot,
        args.stats_json,
        args.flip_180,
        board=args.board,
        ssh_user=args.ssh_user,
        ssh_port=args.ssh_port,
        gui_screenshot=args.gui_screenshot,
        gui_exit_after=args.gui_exit_after,
        gui_record_mp4=args.gui_record_mp4,
        gui_demo_tour=args.gui_demo_tour,
    )


if __name__ == "__main__":
    sys.exit(main())
