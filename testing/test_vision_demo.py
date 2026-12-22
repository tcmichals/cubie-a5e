#!/usr/bin/env python3
"""Host unit & localhost end-to-end tests for the CUBV v1 Wi-Fi Vision Demo."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
VISION_DIR = REPO_ROOT / "tools" / "vision_demo"
VENV_PY = VISION_DIR / ".venv" / "bin" / "python"
C_SRC = REPO_ROOT / "project-cubie-a5e" / "board" / "radxa" / "cubie_a7a" / "src" / "vision_stream_board.c"
CPP_SRC = REPO_ROOT / "project-cubie-a5e" / "board" / "radxa" / "cubie_a7a" / "src" / "vision_stream_board.cpp"
STREAMER = VISION_DIR / "board_streamer.py"
VIEWER = VISION_DIR / "pc_viewer.py"

if str(VISION_DIR) not in sys.path:
    sys.path.insert(0, str(VISION_DIR))

from board_validator import validate_board  # noqa: E402
from compressed_examples import measure_psnr_ssim, probe_bitstream, read_listening_port  # noqa: E402
from protocol import (  # noqa: E402
    BOARD_PROFILES,
    GLOBAL_CAM_ID,
    HEADER_SIZE,
    MAX_PAYLOAD_LEN,
    Codec,
    Detection,
    Flags,
    IspParams,
    MsgType,
    ProtocolError,
    decode_json,
    pack_header,
    pack_json_packet,
    pack_packet,
    recv_packet,
    unpack_header,
)


class BytesSocketAdapter:
    """Minimal socket adapter around a byte buffer to test partial recv_packet."""

    def __init__(self, data: bytes, max_chunk: int = 7) -> None:
        self._data = data
        self._pos = 0
        self._max_chunk = max_chunk

    def recv(self, n: int) -> bytes:
        if self._pos >= len(self._data):
            return b""
        take = min(n, self._max_chunk, len(self._data) - self._pos)
        out = self._data[self._pos : self._pos + take]
        self._pos += take
        return out


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class TestCubvProtocol(unittest.TestCase):
    def test_board_profiles_present(self) -> None:
        self.assertEqual(set(BOARD_PROFILES.keys()), {"a7z", "a7a", "a5e"})
        self.assertEqual(BOARD_PROFILES["a7z"]["default_cams"], 2)
        self.assertEqual(BOARD_PROFILES["a7z"]["sensor"], "imx214")
        self.assertEqual(BOARD_PROFILES["a7a"]["sensor"], "ov5647")
        self.assertEqual(BOARD_PROFILES["a5e"]["sensor"], "ov5647")
        self.assertEqual(BOARD_PROFILES["a7z"]["baseline_mm"], 70.0)
        self.assertEqual(BOARD_PROFILES["a5e"]["default_bitrate_kbps"], 1000)

    def test_round_trip_all_types_and_64bit_fields(self) -> None:
        seq = (1 << 50) + 12345
        ts = (1 << 42) + 987654
        cases = [
            (MsgType.HELLO, GLOBAL_CAM_ID, Flags.MOCK_SOURCE, Codec.JSON, b'{"ok":true}'),
            (MsgType.VIDEO_FRAME, 0, Flags.KEYFRAME, Codec.H264_ANNEXB, b"\x00\x00\x00\x01\x65\x88"),
            (MsgType.VIDEO_FRAME, 1, Flags.KEYFRAME, Codec.H265_ANNEXB, b"\x00\x00\x00\x01\x26\x01\xaf"),
            (MsgType.DETECTIONS, 1, Flags.NONE, Codec.JSON, b'{"detections":[]}'),
            (MsgType.STATS, 1, Flags.MOCK_SOURCE, Codec.RGB24_RAW, b"\x10\x20\x30"),
            (MsgType.ISP_PARAMS, 0, Flags.NONE, Codec.JSON, b'{"blc":128}'),
            (MsgType.ISP_STATS, 0, Flags.NONE, Codec.JSON, b'{"luma_mean":110.5}'),
        ]
        stream = bytearray()
        for mt, cid, fl, cd, payload in cases:
            stream.extend(pack_packet(mt, cid, seq, ts, cd, payload, flags=fl))

        sock = BytesSocketAdapter(bytes(stream), max_chunk=5)
        for mt, cid, fl, cd, payload in cases:
            hdr, got = recv_packet(sock)  # type: ignore[arg-type]
            self.assertEqual(hdr.msg_type, mt)
            self.assertEqual(hdr.cam_id, cid)
            self.assertEqual(hdr.flags, fl)
            self.assertEqual(hdr.seq, seq)
            self.assertEqual(hdr.timestamp_us, ts)
            self.assertEqual(hdr.codec, cd)
            self.assertEqual(got, payload)

        with self.assertRaises(EOFError):
            recv_packet(sock)  # type: ignore[arg-type]

    def test_header_validation_rejects_bad_magic_version_and_oversize(self) -> None:
        good = bytearray(pack_header(MsgType.VIDEO_FRAME, 0, 1, 2, Codec.H264_ANNEXB, 10))
        self.assertEqual(len(good), HEADER_SIZE)

        with self.assertRaises(ProtocolError):
            unpack_header(bytes(b"NOPE" + good[4:]))

        bad_ver = bytearray(good)
        bad_ver[4] = 99
        with self.assertRaises(ProtocolError):
            unpack_header(bytes(bad_ver))

        with self.assertRaises(ProtocolError):
            pack_header(MsgType.VIDEO_FRAME, 0, 1, 2, Codec.H264_ANNEXB, MAX_PAYLOAD_LEN + 1)

        s1, s2 = socket.socketpair()
        try:
            oversize_raw = bytearray(good)
            oversize_raw[28:32] = (MAX_PAYLOAD_LEN + 1).to_bytes(4, "little")
            s1.sendall(oversize_raw)
            with self.assertRaises(ProtocolError):
                recv_packet(s2)
        finally:
            s1.close()
            s2.close()

    def test_detection_and_isp_helpers(self) -> None:
        det = Detection(x1=0.1, y1=0.2, x2=0.5, y2=0.8, score=0.95, class_id=1, label="drone")
        pkt = pack_json_packet(MsgType.DETECTIONS, 0, 7, 1000, {"detections": [det.to_dict()]})
        sock = BytesSocketAdapter(pkt, max_chunk=11)
        hdr, payload = recv_packet(sock)  # type: ignore[arg-type]
        obj = decode_json(payload)
        self.assertEqual(hdr.msg_type, MsgType.DETECTIONS)
        self.assertEqual(Detection.from_dict(obj["detections"][0]), det)

        isp = IspParams(blc=999, r_gain=0.1, gamma=5.0).clamp()
        self.assertEqual(isp.blc, 512)
        self.assertEqual(isp.r_gain, 0.25)
        self.assertEqual(isp.gamma, 3.5)


class TestCBoardWireCompatibility(unittest.TestCase):
    def _verify_selftest_binary(self, bin_path: Path, tmpdir: str) -> None:
        out_path = Path(tmpdir) / f"{bin_path.name}_selftest.bin"
        run_res = subprocess.run(
            [str(bin_path), "--board", "a7z", "--codec", "h265", "--selftest", str(out_path)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(run_res.returncode, 0, msg=run_res.stderr)

        sock = BytesSocketAdapter(out_path.read_bytes(), max_chunk=9)
        h_hello, p_hello = recv_packet(sock)  # type: ignore[arg-type]
        self.assertEqual(h_hello.msg_type, MsgType.HELLO)
        self.assertEqual(h_hello.cam_id, GLOBAL_CAM_ID)
        hello_obj = decode_json(p_hello)
        self.assertEqual(hello_obj["board"], "a7z")
        self.assertEqual(hello_obj["codec"], "h265")
        self.assertEqual(hello_obj["cameras"][0]["name"], "CSI-R")

        h_h264, p_h264 = recv_packet(sock)  # type: ignore[arg-type]
        self.assertEqual(h_h264.msg_type, MsgType.VIDEO_FRAME)
        self.assertEqual(h_h264.codec, Codec.H264_ANNEXB)
        self.assertEqual(h_h264.flags, Flags.KEYFRAME)
        self.assertEqual(h_h264.seq, 42)
        self.assertEqual(p_h264, b"\x00\x00\x00\x01\x65\x88\x84\x21")

        h_h265, p_h265 = recv_packet(sock)  # type: ignore[arg-type]
        self.assertEqual(h_h265.msg_type, MsgType.VIDEO_FRAME)
        self.assertEqual(h_h265.codec, Codec.H265_ANNEXB)
        self.assertEqual(h_h265.flags, Flags.KEYFRAME)
        self.assertEqual(h_h265.seq, 43)
        self.assertEqual(p_h265, b"\x00\x00\x00\x01\x26\x01\xaf\x08")

        h_det, p_det = recv_packet(sock)  # type: ignore[arg-type]
        self.assertEqual(h_det.msg_type, MsgType.DETECTIONS)
        self.assertEqual(h_det.seq, 42)
        det_obj = decode_json(p_det)
        self.assertEqual(det_obj["detections"][0]["label"], "drone")
        self.assertAlmostEqual(det_obj["detections"][0]["score"], 0.93, places=3)

    def test_c_and_cpp_asio_selftest_match_python_protocol(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            c_bin = Path(tmpdir) / "vision_stream_board_legacy"
            cpp_bin = Path(tmpdir) / "vision_stream_board"

            c_res = subprocess.run(
                [
                    "gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                    "-pthread", "-DVISION_HOST_TEST", str(C_SRC), "-o", str(c_bin),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(c_res.returncode, 0, msg=f"gcc failed:\n{c_res.stderr}")
            self.assertEqual(c_res.stderr.strip(), "", msg=f"unexpected warnings:\n{c_res.stderr}")

            cpp_res = subprocess.run(
                [
                    "g++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-O2",
                    "-pthread", "-DVISION_HOST_TEST", str(CPP_SRC), "-o", str(cpp_bin),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(cpp_res.returncode, 0, msg=f"g++ failed:\n{cpp_res.stderr}")
            self.assertEqual(cpp_res.stderr.strip(), "", msg=f"unexpected warnings:\n{cpp_res.stderr}")

            self._verify_selftest_binary(c_bin, tmpdir)
            self._verify_selftest_binary(cpp_bin, tmpdir)

    def test_cpp_asio_concurrent_channel_dual_cam_and_isp_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cpp_bin = Path(tmpdir) / "vision_stream_board"
            cpp_res = subprocess.run(
                [
                    "g++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-O2",
                    "-pthread", "-DVISION_HOST_TEST", str(CPP_SRC), "-o", str(cpp_bin),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(cpp_res.returncode, 0, msg=cpp_res.stderr)

            proc = subprocess.Popen(
                [
                    str(cpp_bin), "--mock-serve", "--board", "a7z", "--codec", "h264",
                    "--device2", "mock", "--port", "0", "--max-frames", "24",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                port = read_listening_port(proc)
                self.assertIsNotNone(port)
                with socket.create_connection(("127.0.0.1", int(port)), timeout=5.0) as sock:
                    h0, p0 = recv_packet(sock)
                    self.assertEqual(h0.msg_type, MsgType.HELLO)
                    hello = decode_json(p0)
                    self.assertEqual(hello["source"], "asio-mock")
                    self.assertEqual(len(hello["cameras"]), 2)

                    # Send fragmented ISP_PARAMS control packet while dual-cam + NPU stream concurrently
                    isp_pkt = pack_json_packet(MsgType.ISP_PARAMS, 0, 99, 1000, {"blc": 250, "r_gain": 1.2})
                    sock.sendall(isp_pkt[:11])
                    sock.sendall(isp_pkt[11:])

                    cam_frames = {0: 0, 1: 0}
                    det_count = 0
                    isp_acks = 0
                    while True:
                        try:
                            hdr, payload = recv_packet(sock)
                        except EOFError:
                            break
                        if hdr.msg_type == MsgType.VIDEO_FRAME:
                            cam_frames[hdr.cam_id] = cam_frames.get(hdr.cam_id, 0) + 1
                            expected_len = 32768 if hdr.cam_id == 0 else 24576
                            self.assertEqual(len(payload), expected_len)
                            # Verify zero byte interleaving across concurrent coroutines!
                            self.assertEqual(len(set(payload)), 1)
                        elif hdr.msg_type == MsgType.DETECTIONS:
                            det_count += 1
                            d = decode_json(payload)
                            self.assertEqual(d["detections"][0]["label"], "tv")
                        elif hdr.msg_type == MsgType.STATS:
                            s = decode_json(payload)
                            if s.get("isp_ack", 0) >= 1 and s.get("blc") == 250:
                                isp_acks += 1

                    self.assertEqual(cam_frames[0], 24)
                    self.assertEqual(cam_frames[1], 24)
                    self.assertGreater(det_count, 0)
                    self.assertGreaterEqual(isp_acks, 1)
                proc.wait(timeout=5.0)
                self.assertEqual(proc.returncode, 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=3.0)
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()

    def test_ab_benchmark_asio_coro_vs_legacy_pthreads(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            c_bin = Path(tmpdir) / "vision_stream_board_legacy"
            cpp_bin = Path(tmpdir) / "vision_stream_board"
            subprocess.run(
                ["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                 "-pthread", "-DVISION_HOST_TEST", str(C_SRC), "-o", str(c_bin)],
                check=True,
            )
            subprocess.run(
                ["g++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-O2",
                 "-pthread", "-DVISION_HOST_TEST", str(CPP_SRC), "-o", str(cpp_bin)],
                check=True,
            )
            c_out = json.loads(
                subprocess.check_output([str(c_bin), "--bench-local", "1500"], text=True).strip()
            )
            cpp_out = json.loads(
                subprocess.check_output([str(cpp_bin), "--bench-local", "1500"], text=True).strip()
            )
            self.assertEqual(c_out["packets"], 3000)
            self.assertEqual(cpp_out["packets"], 3000)
            self.assertEqual(c_out["bytes"], cpp_out["bytes"])
            self.assertLess(cpp_out["nv12_to_rgb300_us"], c_out["nv12_to_rgb300_us"])

    def _build_cpp(self, tmpdir: str) -> Path:
        cpp_bin = Path(tmpdir) / "vision_stream_board"
        res = subprocess.run(
            ["g++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-O2",
             "-pthread", "-DVISION_HOST_TEST", str(CPP_SRC), "-o", str(cpp_bin)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        return cpp_bin

    def _start_mock(self, cpp_bin: Path, *extra: str) -> tuple[subprocess.Popen, int]:
        proc = subprocess.Popen(
            [str(cpp_bin), "--mock-serve", "--port", "0", *extra],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        port = read_listening_port(proc)
        self.assertIsNotNone(port)
        return proc, int(port)

    def test_cpp_neon_nv12_matches_scalar_for_every_yuv(self) -> None:
        """Runs the ARM NEON path under QEMU; an x86 build only has the scalar path."""
        candidates = [os.environ.get("CUBIE_AARCH64_CXX", "")] + [
            str(REPO_ROOT.parent / bld / "host" / "bin" / "aarch64-linux-g++")
            for bld in ("bld.a7a", "bld.a5e")
        ]
        cxx = next((c for c in candidates if c and Path(c).exists()), None)
        self.assertIsNotNone(cxx, "no Buildroot aarch64 g++ (set CUBIE_AARCH64_CXX)")
        qemu = shutil.which("qemu-aarch64") or shutil.which("qemu-aarch64-static")
        self.assertIsNotNone(qemu, "qemu-aarch64 (qemu-user) is not installed")
        with tempfile.TemporaryDirectory() as tmpdir:
            arm_bin = Path(tmpdir) / "vision_stream_board_arm"
            res = subprocess.run(
                [str(cxx), "-std=c++20", "-Wall", "-Wextra", "-Werror", "-O2", "-pthread",
                 "-static", "-DVISION_HOST_TEST", str(CPP_SRC), "-o", str(arm_bin)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            run = subprocess.run(
                [str(qemu), str(arm_bin), "--selftest-nv12"],
                capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(run.returncode, 0, msg=run.stdout + run.stderr)
            self.assertEqual(json.loads(run.stdout), {"nv12_path": "neon", "mismatches": 0})

    def test_cpp_stalled_isp_does_not_hold_video(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            proc, port = self._start_mock(
                self._build_cpp(tmpdir), "--max-frames", "400", "--mock-isp-stall-ms", "3000"
            )
            with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
                recv_packet(sock)
                t0 = time.monotonic()
                sock.sendall(pack_json_packet(MsgType.ISP_PARAMS, 0, 1, 1000, {"blc": 250}))
                frames = acks = 0
                while True:
                    try:
                        hdr, _ = recv_packet(sock)
                    except EOFError:
                        break
                    frames += hdr.msg_type == MsgType.VIDEO_FRAME
                    acks += hdr.msg_type == MsgType.STATS
                elapsed = time.monotonic() - t0
            self.assertEqual(frames, 400)
            self.assertEqual(acks, 1)
            self.assertLess(elapsed, 2.0)
            self.assertEqual(proc.wait(timeout=6.0), 0)

    def test_cpp_exits_when_client_stops_reading(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            # 8 frames: the cameras finish with packets still queued for a client that
            # never reads. 4000 frames: the client goes away while the cameras run.
            for frames, client_closes in (("8", False), ("4000", True)):
                with self.subTest(frames=frames):
                    proc, port = self._start_mock(
                        self._build_cpp(tmpdir), "--max-frames", frames
                    )
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                        sock.connect(("127.0.0.1", port))
                        if client_closes:
                            time.sleep(0.3)
                            sock.close()
                        self.assertEqual(proc.wait(timeout=5.0), 0)


class TestImGuiEnv(unittest.TestCase):
    def test_imgui_bundle_imports_in_venv(self) -> None:
        self.assertTrue(VENV_PY.is_file(), msg=f"missing venv python: {VENV_PY}")
        res = subprocess.run(
            [
                str(VENV_PY),
                "-c",
                (
                    "import sys; sys.path.insert(0, 'tools/vision_demo'); "
                    "from imgui_bundle import imgui, implot, hello_imgui; "
                    "import OpenGL.GL, numpy, PIL, pc_viewer; "
                    "assert hasattr(pc_viewer, 'run_imgui_gui'); "
                    "print('IMGUI_OK')"
                ),
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertIn("IMGUI_OK", res.stdout)


class TestVisionEndToEnd(unittest.TestCase):
    def _run_e2e(
        self,
        board: str,
        cams: int,
        codec: str,
        bitrate_kbps: int,
        streamer_frames: int,
        viewer_frames: int,
        sensor: str | None = None,
        detections: bool = True,
        test_isp_calib: bool = False,
    ) -> tuple[dict, Path, Path]:
        tmpdir_ctx = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir_ctx.cleanup)
        tmpdir = Path(tmpdir_ctx.name)
        snap_path = tmpdir / f"snap_{board}_{codec}.png"
        stats_path = tmpdir / f"stats_{board}_{codec}.json"
        rec_dir = tmpdir / "rec"

        cmd = [
            sys.executable,
            str(STREAMER),
            "--board",
            board,
            "--source",
            "mock",
            "--cams",
            str(cams),
            "--codec",
            codec,
            "--detections" if detections else "--no-detections",
            "--bitrate-kbps",
            str(bitrate_kbps),
            "--width",
            "640",
            "--height",
            "360",
            "--fps",
            "15",
            "--max-frames",
            str(streamer_frames),
            "--no-realtime",
            "--once",
            "--port",
            "0",
        ]
        if sensor:
            cmd += ["--sensor", sensor]

        srv = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            port = read_listening_port(srv)
            if port is None:
                self.fail(f"streamer failed to bind: {srv.stderr.read() if srv.stderr else ''}")

            viewer_cmd = [
                sys.executable,
                str(VIEWER),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--headless",
                "--max-frames",
                str(viewer_frames),
                "--record-dir",
                str(rec_dir),
                "--save-snapshot",
                str(snap_path),
                "--stats-json",
                str(stats_path),
            ]
            if test_isp_calib:
                viewer_cmd.append("--test-isp-calib")

            cli = subprocess.run(
                viewer_cmd,
                capture_output=True,
                text=True,
                timeout=35,
            )
            self.assertEqual(cli.returncode, 0, msg=f"viewer failed:\nstdout={cli.stdout}\nstderr={cli.stderr}")
            srv.wait(timeout=10)
            self.assertEqual(srv.returncode, 0, msg=f"streamer failed:\n{srv.stderr.read() if srv.stderr else ''}")
        finally:
            if srv.poll() is None:
                srv.terminate()
                srv.wait(timeout=5)
            for pipe in (srv.stdout, srv.stderr):
                if pipe is not None:
                    pipe.close()

        summary = json.loads(stats_path.read_text())
        return summary, snap_path, rec_dir

    def test_stage1_and_stage3_ov5647_raw_rgb24(self) -> None:
        # Stage 1: OV5647 single camera raw RGB24 without detections
        s1, snap1, _ = self._run_e2e(
            board="a7a", sensor="ov5647", cams=1, codec="rgb24", bitrate_kbps=0,
            streamer_frames=12, viewer_frames=12, detections=False,
        )
        self.assertEqual(s1["hello"]["sensor"], "ov5647")
        c1 = s1["cameras"]["0"]
        self.assertEqual(c1["codec"], "rgb24")
        self.assertGreaterEqual(c1["frames_decoded"], 12)
        self.assertEqual(c1["matched_detections"], 0)
        self.assertTrue(snap1.is_file())

        # Stage 3: OV5647 single camera raw RGB24 + NPU detections + ISP calib round-trip
        s3, snap3, _ = self._run_e2e(
            board="a7a", sensor="ov5647", cams=1, codec="rgb24", bitrate_kbps=0,
            streamer_frames=12, viewer_frames=12, detections=True, test_isp_calib=True,
        )
        c3 = s3["cameras"]["0"]
        self.assertGreaterEqual(c3["frames_decoded"], 12)
        self.assertGreaterEqual(c3["matched_detections"], 12)
        self.assertGreaterEqual(s3["isp_params_sent"], 1)
        self.assertGreaterEqual(c3["isp_stats_received"], 1)
        applied = c3["latest_isp_stats"]["applied_params"]
        self.assertEqual(applied["blc"], 128)
        self.assertAlmostEqual(applied["r_gain"], 1.35, places=2)
        self.assertFalse(applied["awb_enable"])
        self.assertTrue(snap3.is_file())

    def test_e2e_a7z_stereo_h265_and_quality(self) -> None:
        summary, snap_path, _ = self._run_e2e(
            board="a7z", sensor="imx214", cams=2, codec="h265", bitrate_kbps=2000,
            streamer_frames=25, viewer_frames=20,
        )
        self.assertEqual(summary["protocol_errors"], [])
        self.assertEqual(summary["hello"]["mount"], "stereo_70mm")
        self.assertEqual(summary["hello"]["baseline_mm"], 70.0)
        self.assertEqual(list(summary["cameras"].keys()), ["1", "0"])

        for cid in ("0", "1"):
            cam = summary["cameras"][cid]
            self.assertGreaterEqual(cam["frames_decoded"], 12)
            self.assertGreaterEqual(cam["matched_detections"], 12)
            self.assertGreaterEqual(cam["non_black_frames"], 12)
            self.assertTrue(cam["mock_source"])
            rec_path = Path(cam["recorded_file"])
            self.assertTrue(rec_path.is_file())
            probe = probe_bitstream(rec_path)
            self.assertEqual(probe["codec_name"], "hevc")
            self.assertEqual((probe["width"], probe["height"]), (640, 360))
            qual = measure_psnr_ssim(rec_path, int(cid), 640, 360, 15, probe["frames"])
            self.assertGreaterEqual(qual["psnr_avg_db"], 25.0)
            self.assertGreaterEqual(qual["ssim_all"], 0.85)

        with Image.open(snap_path) as img:
            self.assertEqual(img.mode, "RGB")
            self.assertEqual(img.size, (1280, 360))

    def test_e2e_a7a_ov5647_h264_and_quality(self) -> None:
        summary, snap_path, _ = self._run_e2e(
            board="a7a", sensor="ov5647", cams=1, codec="h264", bitrate_kbps=2000,
            streamer_frames=25, viewer_frames=20,
        )
        self.assertEqual(summary["protocol_errors"], [])
        self.assertEqual(summary["hello"]["sensor"], "ov5647")
        cam0 = summary["cameras"]["0"]
        self.assertGreaterEqual(cam0["frames_decoded"], 15)
        self.assertGreaterEqual(cam0["matched_detections"], 15)
        self.assertGreaterEqual(cam0["non_black_frames"], 15)
        self.assertTrue(cam0["mock_source"])

        rec_path = Path(cam0["recorded_file"])
        probe = probe_bitstream(rec_path)
        self.assertEqual(probe["codec_name"], "h264")
        self.assertEqual((probe["width"], probe["height"]), (640, 360))
        qual = measure_psnr_ssim(rec_path, 0, 640, 360, 15, probe["frames"])
        self.assertGreaterEqual(qual["psnr_avg_db"], 25.0)
        self.assertGreaterEqual(qual["ssim_all"], 0.85)

        with Image.open(snap_path) as img:
            self.assertEqual(img.mode, "RGB")
            self.assertEqual(img.size, (640, 360))

    def test_e2e_a5e_wifi_h264_1mbps(self) -> None:
        summary, snap_path, _ = self._run_e2e(
            board="a5e", sensor="ov5647", cams=1, codec="h264", bitrate_kbps=1000,
            streamer_frames=22, viewer_frames=18,
        )
        self.assertEqual(summary["protocol_errors"], [])
        self.assertEqual(summary["hello"]["board"], "a5e")
        cam0 = summary["cameras"]["0"]
        self.assertGreaterEqual(cam0["frames_decoded"], 15)
        self.assertGreaterEqual(cam0["matched_detections"], 15)
        self.assertTrue(snap_path.is_file())

    def test_e2e_wifi_auto_reconnect(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            stats_path = Path(tmpdir) / "reconnect_stats.json"
            port = _pick_free_port()

            def start_srv(frames: int) -> subprocess.Popen:
                p = subprocess.Popen(
                    [
                        sys.executable,
                        str(STREAMER),
                        "--board",
                        "a7a",
                        "--source",
                        "mock",
                        "--cams",
                        "1",
                        "--codec",
                        "h264",
                        "--width",
                        "320",
                        "--height",
                        "240",
                        "--fps",
                        "15",
                        "--max-frames",
                        str(frames),
                        "--no-realtime",
                        "--once",
                        "--port",
                        str(port),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                bound = read_listening_port(p)
                if bound is None:
                    raise RuntimeError("server did not start listening")
                return p

            srv1 = start_srv(10)
            srv2 = None
            try:
                cli = subprocess.Popen(
                    [
                        sys.executable,
                        str(VIEWER),
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(port),
                        "--headless",
                        "--reconnect",
                        "--max-frames",
                        "18",
                        "--stats-json",
                        str(stats_path),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                try:
                    srv1.wait(timeout=15)
                    self.assertEqual(srv1.returncode, 0)
                    srv2 = start_srv(15)
                    out, err = cli.communicate(timeout=25)
                    self.assertEqual(cli.returncode, 0, msg=f"stdout={out}\nstderr={err}")
                    srv2.wait(timeout=15)
                    self.assertEqual(srv2.returncode, 0)
                finally:
                    if cli.poll() is None:
                        cli.terminate()
                        cli.wait(timeout=5)
                    for pipe in (cli.stdout, cli.stderr):
                        if pipe is not None:
                            pipe.close()
            finally:
                for s in (srv1, srv2):
                    if s is not None:
                        if s.poll() is None:
                            s.terminate()
                            s.wait(timeout=5)
                        for pipe in (s.stdout, s.stderr):
                            if pipe is not None:
                                pipe.close()

            summary = json.loads(stats_path.read_text())
            self.assertGreaterEqual(summary["reconnects"], 1)
            self.assertGreaterEqual(summary["cameras"]["0"]["frames_decoded"], 18)
            self.assertEqual(summary["protocol_errors"], [])

    def test_v4l2_strict_failure_when_device_missing(self) -> None:
        res = subprocess.run(
            [
                sys.executable,
                str(STREAMER),
                "--board",
                "a7a",
                "--source",
                "v4l2",
                "--video-dev",
                "/dev/nonexistent_video_99",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("/dev/nonexistent_video_99", res.stderr)


class TestBoardValidator(unittest.TestCase):
    @staticmethod
    def _healthy_probe(board: str) -> str:
        if board == "a5e":
            model = "Radxa Cubie A5E"
            rev = "9003"
            drv = "/sys/bus/platform/drivers/sun6i-csi\n/sys/bus/platform/drivers/etnaviv"
            apps = (
                "OK:/usr/bin/vision-stream-board\n"
                "OK:/usr/bin/vision-stream-py\n"
                "OK:/usr/bin/cam_check\n"
                "OK:/usr/bin/csi-enc-zerocopy\n"
                "OK:/usr/bin/npu-smoke-test\n"
                "MISSING:/usr/bin/a733-isp-3a"
            )
        else:
            model = "Radxa Cubie A7Z" if board == "a7z" else "Radxa Cubie A7A"
            rev = "9202"
            drv = (
                "/sys/bus/platform/drivers/sun6i-csi\n"
                "/sys/bus/platform/drivers/sun60i-isp\n"
                "/sys/bus/platform/drivers/cedrus\n"
                "/sys/bus/platform/drivers/etnaviv"
            )
            apps = (
                "OK:/usr/bin/vision-stream-board\n"
                "OK:/usr/bin/vision-stream-py\n"
                "OK:/usr/bin/cam_check\n"
                "OK:/usr/bin/csi-enc-zerocopy\n"
                "OK:/usr/bin/npu-smoke-test\n"
                "OK:/usr/bin/a733-isp-3a"
            )
        return (
            "===UNAME===\n7.1.0\n"
            f"===MODEL===\n{model}\n"
            "===MODULES===\nOK:/lib/modules/7.1.0\n"
            "===MEDIA===\n/dev/media0\n/dev/video0\n/dev/video4\n"
            "===TOOLS===\n/usr/bin/v4l2-ctl\n/usr/bin/media-ctl\n"
            f"===DRV===\n{drv}\n"
            "===DRI===\nDRIVER=etnaviv\n/dev/dri/renderD128\n"
            f"===DMESG_NPU===\n[    2.100] etnaviv-gpu 3600000.npu: Vivante GC9000 rev {rev}\n"
            "===LIBS===\nOK:/usr/lib/libteflon.so\nOK:/usr/lib/libtensorflow-lite.so\n"
            f"===APPS===\n{apps}\n"
            "===NET===\n1: lo    inet 127.0.0.1/8 scope host lo\n3: wlan0 inet 192.168.1.42/24 brd 192.168.1.255 scope global wlan0\n"
            "===THERMAL===\ncpu-big:44100\nnpu-thermal:42500\n"
        )

    def test_validator_pass_a7z_a7a_a5e(self) -> None:
        for board in ("a7z", "a7a", "a5e"):
            payload = self._healthy_probe(board)
            rep = validate_board(
                host="192.168.1.42",
                board=board,
                runner=lambda _cmd, out=payload: (0, out, ""),
            )
            self.assertTrue(rep.overall_ok, msg=f"{board} failed: {rep.checks}")
            self.assertEqual(len(rep.checks), 10)
            self.assertTrue(all(c.ok for c in rep.checks))

    def test_validator_fails_strictly_on_missing_drivers_apps_or_gpu_hang(self) -> None:
        base = self._healthy_probe("a7z")
        cases = [
            ("modules", "OK:/lib/modules/7.1.0", "MISSING:/lib/modules/7.1.0", "kernel_modules_match"),
            ("apps", "OK:/usr/bin/vision-stream-board", "MISSING:/usr/bin/vision-stream-board", "board_apps_installed"),
            ("libs", "OK:/usr/lib/libteflon.so", "MISSING:/usr/lib/libteflon.so", "npu_teflon_libs"),
            ("rev", "rev 9202", "rev 9003", "npu_etnaviv_node"),
            ("hang", "Vivante GC9000 rev 9202", "Vivante GC9000 rev 9202\nrecover hung GPU!", "npu_etnaviv_node"),
            ("thermal", "npu-thermal:42500", "npu-thermal:89200", "thermal_zones_ok"),
        ]
        for label, old, new, expected_fail in cases:
            mutated = base.replace(old, new)
            rep = validate_board(
                host="192.168.1.42",
                board="a7z",
                runner=lambda _cmd, out=mutated: (0, out, ""),
            )
            self.assertFalse(rep.overall_ok, msg=f"{label} should have failed")
            failed_names = {c.name for c in rep.checks if not c.ok}
            self.assertIn(expected_fail, failed_names, msg=f"{label}: {failed_names}")

        ssh_fail = validate_board(
            host="192.168.1.99",
            board="a7z",
            runner=lambda _cmd: (255, "", "ssh: connect to host 192.168.1.99 port 22: No route to host"),
        )
        self.assertFalse(ssh_fail.overall_ok)
        self.assertEqual(ssh_fail.checks[0].name, "ssh_reachable")
        self.assertFalse(ssh_fail.checks[0].ok)

    def test_cam_check_and_csi_enc_compile_host(self) -> None:
        src_dir = REPO_ROOT / "project-cubie-a5e" / "board" / "radxa" / "cubie_a7a" / "src"
        with tempfile.TemporaryDirectory() as tmpdir:
            for name in ("cam_check.c", "csi_enc_zerocopy.c"):
                out_bin = Path(tmpdir) / name.replace(".c", "")
                res = subprocess.run(
                    ["gcc", "-O2", "-Wall", "-Wextra", str(src_dir / name), "-o", str(out_bin)],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(res.returncode, 0, msg=f"{name} gcc failed:\n{res.stderr}")


if __name__ == "__main__":
    unittest.main()
