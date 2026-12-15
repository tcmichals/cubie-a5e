#!/usr/bin/env python3
"""CUBV v1 wire protocol for Board -> PC video, NPU detections, and ISP calibration.

32-byte little-endian header (<4sBBBBQQII):
  magic        4s   "CUBV"
  version      B    1
  msg_type     B    MsgType (HELLO=1, VIDEO_FRAME=2, DETECTIONS=3, STATS=4,
                             ISP_PARAMS=5, ISP_STATS=6)
  cam_id       B    0, 1, ... (0xFF for global)
  flags        B    Flags bitmask (KEYFRAME=0x01, MOCK_SOURCE=0x02)
  seq          Q    monotonic frame sequence per cam_id
  timestamp_us Q    monotonic capture timestamp in microseconds
  codec        I    Codec (JSON=0, H264_ANNEXB=1, H265_ANNEXB=2, NV12_RAW=3, RGB24_RAW=4)
  payload_len  I    payload byte count following the 32-byte header
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import IntEnum, IntFlag
import json
import socket
import struct
from typing import Any

MAGIC = b"CUBV"
VERSION = 1
HEADER_FORMAT = "<4sBBBBQQII"
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)
assert HEADER_SIZE == 32
MAX_PAYLOAD_LEN = 16 * 1024 * 1024
GLOBAL_CAM_ID = 0xFF

BOARD_PROFILES: dict[str, dict[str, Any]] = {
    "a7z": {
        "name": "Cubie A7Z v2",
        "soc": "Allwinner A733",
        "npu": "VIP9000Nano-DI 3.0 TOPS",
        "sensor": "imx214",
        "mount": "stereo_70mm",
        "baseline_mm": 70.0,
        "default_cams": 2,
        "default_codec": "h265",
        "default_bitrate_kbps": 2000,
        "cameras": [
            {"cam_id": 0, "name": "CSI-R", "position": "right", "video_dev": "/dev/video0"},
            {"cam_id": 1, "name": "CSI-L", "position": "left", "video_dev": "/dev/video1"},
        ],
    },
    "a7a": {
        "name": "Cubie A7A",
        "soc": "Allwinner A733",
        "npu": "VIP9000Nano-DI 3.0 TOPS",
        "sensor": "ov5647",
        "mount": "single",
        "baseline_mm": 0.0,
        "default_cams": 1,
        "default_codec": "h264",
        "default_bitrate_kbps": 2000,
        "cameras": [
            {"cam_id": 0, "name": "CSI-0", "position": "center", "video_dev": "/dev/video0"},
        ],
    },
    "a5e": {
        "name": "Cubie A5E",
        "soc": "Allwinner A527/T527",
        "npu": "VIP9000Nano-SI+ 2.0 TOPS",
        "sensor": "ov5647",
        "mount": "single",
        "baseline_mm": 0.0,
        "default_cams": 1,
        "default_codec": "h264",
        "default_bitrate_kbps": 1000,
        "cameras": [
            {"cam_id": 0, "name": "CSI-0", "position": "center", "video_dev": "/dev/video0"},
        ],
    },
}


class ProtocolError(ValueError):
    """Raised when a received packet header or payload violates CUBV v1."""


class MsgType(IntEnum):
    HELLO = 1
    VIDEO_FRAME = 2
    DETECTIONS = 3
    STATS = 4
    ISP_PARAMS = 5
    ISP_STATS = 6


class Flags(IntFlag):
    NONE = 0x00
    KEYFRAME = 0x01
    MOCK_SOURCE = 0x02


class Codec(IntEnum):
    JSON = 0
    H264_ANNEXB = 1
    H265_ANNEXB = 2
    NV12_RAW = 3
    RGB24_RAW = 4


@dataclass(frozen=True)
class Header:
    magic: bytes
    version: int
    msg_type: MsgType
    cam_id: int
    flags: Flags
    seq: int
    timestamp_us: int
    codec: Codec
    payload_len: int


@dataclass(frozen=True)
class Detection:
    x1: float
    y1: float
    x2: float
    y2: float
    score: float
    class_id: int
    label: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Detection":
        return cls(
            x1=float(data["x1"]),
            y1=float(data["y1"]),
            x2=float(data["x2"]),
            y2=float(data["y2"]),
            score=float(data["score"]),
            class_id=int(data["class_id"]),
            label=str(data["label"]),
        )


@dataclass
class IspParams:
    """ISP 602 calibration & 3A control parameters exchanged over CUBV v1."""

    blc: int = 64
    r_gain: float = 1.0
    g_gain: float = 1.0
    b_gain: float = 1.0
    exposure_us: int = 16000
    analog_gain: float = 1.0
    gamma: float = 2.2
    ae_enable: bool = True
    awb_enable: bool = True
    hist_enable: bool = True
    focus: int = 0
    test_pattern: int = 0

    def clamp(self) -> "IspParams":
        return IspParams(
            blc=max(0, min(512, int(self.blc))),
            r_gain=round(max(0.25, min(4.0, float(self.r_gain))), 3),
            g_gain=round(max(0.25, min(4.0, float(self.g_gain))), 3),
            b_gain=round(max(0.25, min(4.0, float(self.b_gain))), 3),
            exposure_us=max(100, min(100000, int(self.exposure_us))),
            analog_gain=round(max(1.0, min(16.0, float(self.analog_gain))), 3),
            gamma=round(max(0.5, min(3.5, float(self.gamma))), 3),
            ae_enable=bool(self.ae_enable),
            awb_enable=bool(self.awb_enable),
            hist_enable=bool(self.hist_enable),
            focus=max(0, min(1023, int(self.focus))),
            test_pattern=max(0, min(4, int(self.test_pattern))),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self.clamp())

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "IspParams":
        return cls(
            blc=int(data.get("blc", 64)),
            r_gain=float(data.get("r_gain", 1.0)),
            g_gain=float(data.get("g_gain", 1.0)),
            b_gain=float(data.get("b_gain", 1.0)),
            exposure_us=int(data.get("exposure_us", 16000)),
            analog_gain=float(data.get("analog_gain", 1.0)),
            gamma=float(data.get("gamma", 2.2)),
            ae_enable=bool(data.get("ae_enable", True)),
            awb_enable=bool(data.get("awb_enable", True)),
            hist_enable=bool(data.get("hist_enable", True)),
            focus=int(data.get("focus", 0)),
            test_pattern=int(data.get("test_pattern", 0)),
        ).clamp()


def pack_header(
    msg_type: int,
    cam_id: int,
    seq: int,
    timestamp_us: int,
    codec: int,
    payload_len: int,
    flags: int = 0,
) -> bytes:
    """Serialize a 32-byte CUBV v1 header."""
    if payload_len < 0 or payload_len > MAX_PAYLOAD_LEN:
        raise ProtocolError(f"payload_len out of range: {payload_len}")
    if not (0 <= cam_id <= 0xFF):
        raise ProtocolError(f"cam_id out of range: {cam_id}")
    return struct.pack(
        HEADER_FORMAT,
        MAGIC,
        VERSION,
        int(msg_type),
        int(cam_id),
        int(flags),
        int(seq),
        int(timestamp_us),
        int(codec),
        int(payload_len),
    )


def unpack_header(raw: bytes) -> Header:
    """Parse and validate a 32-byte CUBV v1 header."""
    if len(raw) != HEADER_SIZE:
        raise ProtocolError(f"expected {HEADER_SIZE}-byte header, got {len(raw)}")
    magic, version, msg_type, cam_id, flags, seq, timestamp_us, codec, payload_len = (
        struct.unpack(HEADER_FORMAT, raw)
    )
    if magic != MAGIC:
        raise ProtocolError(f"bad magic {magic!r}, expected {MAGIC!r}")
    if version != VERSION:
        raise ProtocolError(f"unsupported version {version}, expected {VERSION}")
    try:
        mt = MsgType(msg_type)
    except ValueError as exc:
        raise ProtocolError(f"unknown msg_type {msg_type}") from exc
    try:
        cd = Codec(codec)
    except ValueError as exc:
        raise ProtocolError(f"unknown codec {codec}") from exc
    if payload_len > MAX_PAYLOAD_LEN:
        raise ProtocolError(f"payload_len {payload_len} exceeds {MAX_PAYLOAD_LEN}")
    return Header(
        magic=magic,
        version=version,
        msg_type=mt,
        cam_id=cam_id,
        flags=Flags(flags),
        seq=seq,
        timestamp_us=timestamp_us,
        codec=cd,
        payload_len=payload_len,
    )


def pack_packet(
    msg_type: int,
    cam_id: int,
    seq: int,
    timestamp_us: int,
    codec: int,
    payload: bytes,
    flags: int = 0,
) -> bytes:
    """Pack a complete CUBV v1 header + payload packet."""
    hdr = pack_header(
        msg_type=msg_type,
        cam_id=cam_id,
        seq=seq,
        timestamp_us=timestamp_us,
        codec=codec,
        payload_len=len(payload),
        flags=flags,
    )
    return hdr + payload


def encode_json(obj: Any) -> bytes:
    """Encode a JSON payload deterministically as compact UTF-8 bytes."""
    return json.dumps(obj, separators=(",", ":"), sort_keys=True).encode("utf-8")


def decode_json(payload: bytes) -> Any:
    """Decode a UTF-8 JSON payload."""
    try:
        return json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"invalid JSON payload: {exc}") from exc


def pack_json_packet(
    msg_type: int,
    cam_id: int,
    seq: int,
    timestamp_us: int,
    obj: Any,
    flags: int = 0,
) -> bytes:
    """Pack a JSON-encoded CUBV v1 packet."""
    return pack_packet(
        msg_type=msg_type,
        cam_id=cam_id,
        seq=seq,
        timestamp_us=timestamp_us,
        codec=Codec.JSON,
        payload=encode_json(obj),
        flags=flags,
    )


def recv_exact(sock: socket.socket, n: int, allow_initial_timeout: bool = False) -> bytes:
    """Read exactly n bytes from sock, raising EOFError on clean disconnect.

    Never loses TCP framing on socket.timeout: only lets socket.timeout escape
    when 0 bytes have been read and allow_initial_timeout is True.
    """
    if n == 0:
        return b""
    buf = bytearray()
    mid_timeouts = 0
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except socket.timeout:
            if len(buf) == 0 and allow_initial_timeout:
                raise
            mid_timeouts += 1
            if mid_timeouts > 10:
                raise EOFError("socket timed out mid-packet")
            continue
        if not chunk:
            raise EOFError("socket closed while reading")
        buf.extend(chunk)
        mid_timeouts = 0
    return bytes(buf)


def recv_packet(sock: socket.socket) -> tuple[Header, bytes]:
    """Receive and validate one CUBV v1 packet from sock."""
    raw_hdr = recv_exact(sock, HEADER_SIZE, allow_initial_timeout=True)
    hdr = unpack_header(raw_hdr)
    payload = recv_exact(sock, hdr.payload_len, allow_initial_timeout=False)
    return hdr, payload
