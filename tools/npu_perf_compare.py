#!/usr/bin/env python3
"""Allwinner A733 NPU & Memory Performance Comparison tool.

Self-contained, zero-external-dependency Python 3 benchmark and comparison
utility for Radxa Cubie A7A (LPDDR5) and Cubie A7Z v2 (LPDDR4/4X) across:
  - Mainline Linux 7.1 etnaviv + Mesa Teflon delegate (libteflon.so)
  - TFLite CPU-only reference (configurable thread counts, e.g. 1, 4)
  - Optional Radxa Linux 5.15 VIPLite runner (vpm_run / .nb models)
  - Optional lightweight DRAM copy/write bandwidth probe

Reuses the ctypes libtensorflow-lite.so / libteflon.so bindings and synthetic
TFL3 flatbuffer templates from npu-smoke-test.
"""

import argparse
import base64
import ctypes
import datetime
import glob
import hashlib
import json
import math
import os
import platform
import random
import re
import socket
import struct
import subprocess
import sys
import time

SCHEMA_VERSION = "1.0"
REPORT_TITLE = (
    "Allwinner A733 NPU & Memory Performance Comparison — "
    "Mainline etnaviv/Teflon vs. Vendor VIPLite vs. Cortex-A76/A55 CPU"
)

# ---------------------------------------------------------------------------
# Synthetic TFL3 flatbuffer templates (from npu-smoke-test)
# ---------------------------------------------------------------------------

ADD_MODEL_B64 = (
    "DAAAAFRGTDMAAAAApv///wMAAAAMAgAARAAAACwAAAAEAAAABAAAABwAAAAUAAAADAAAAAQAAAAQ/v//"
    "FP7//xj+//8c/v//DQAAAHF1YW50aXplZF9hZGQAAAABAAAAFAAAAAAADgAYAAQACAAMABAAFAAOAAAA"
    "eAAAAGgAAABcAAAAFAAAAAQAAAAEAAAAbWFpbgAAAAABAAAAFAAAAAAADgAUAAAACAAMAAcAEAAOAAAA"
    "AAAACxgAAAAMAAAABAAAAJz+//8BAAAAAgAAAAIAAAAAAAAAAQAAAAEAAAACAAAAAgAAAAAAAAABAAAA"
    "AwAAAMgAAABgAAAABAAAAFL///8AAAADPAAAAAMAAAAsAAAABAAAAET///8YAAAABAAAAAEAAAAAAAAA"
    "AAAAAAAAAAABAAAAgYCAOwMAAABvdXQABAAAAAEAAAAIAAAACAAAAAMAAACq////AAAAAzgAAAACAAAA"
    "KAAAAAQAAACc////FAAAAAQAAAABAAAAAAAAAAAAAAABAAAAgYCAOwMAAABpbjEABAAAAAEAAAAIAAAA"
    "CAAAAAMAAAAAAA4AGAAIAAcADAAQABQADgAAAAAAAANIAAAAAQAAADgAAAAQAAAADAAMAAAAAAAEAAgA"
    "DAAAABgAAAAEAAAAAQAAAAAAAAAAAAAAAAAAAAEAAACBgIA7AwAAAGluMAAEAAAAAQAAAAgAAAAIAAAA"
    "AwAAAAEAAAAIAAAABAAEAAQAAAA="
)

CONV_MODEL_B64 = (
    "EAAAAFRGTDMAAAAAAAAAAOr+//8DAAAAOAMAAAABAADkAAAABAAAAAUAAADUAAAAyAAAAEAAAAAMAAAA"
    "BAAAAET////W////BAAAABAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAGAAgABAAGAAAA"
    "BAAAAGwAAAB7gomQl36FjJN6gYiPln2Ei5J5gIeOlXyDipF4f4aNlHuCiZCXfoWMk3qBiI+WfYSLknmA"
    "h46VfIOKkXh/ho2Ue4KJkJd+hYyTeoGIj5Z9hIuSeYCHjpV8g4qReH+GjZR7gomQl36FjJN6gYgAAAAA"
    "AAAAAAAAAAD8////BAAEAAQAAAAQAAAAcXVhbnRpemVkX2NvbnYyZAAAAAABAAAAFAAAAAAADgAYAAQA"
    "CAAMABAAFAAOAAAAjAAAAIAAAAB0AAAAFAAAAAQAAAAEAAAAbWFpbgAAAAABAAAAFAAAAAAADgAWAAAA"
    "CAAMAAcAEAAOAAAAAAAAASwAAAAgAAAAEAAAAAAACgAMAAAABAAIAAoAAAABAAAAAQAAAAEAAAADAAAA"
    "AwAAAAAAAAABAAAAAgAAAAEAAAADAAAAAQAAAAAAAAAEAAAAJAEAALQAAABgAAAABAAAAPr+//8AAAAD"
    "PAAAAAQAAAAoAAAABAAAAOz+//8UAAAABAAAAAEAAACAAAAAAAAAAAEAAACBgIA7BgAAAG91dHB1dAAA"
    "BAAAAAEAAAAIAAAACAAAAAQAAABS////AAAAAkAAAAADAAAALAAAAAQAAABE////GAAAAAQAAAABAAAA"
    "AAAAAAAAAAAAAAAAAQAAAIMBgTcEAAAAYmlhcwAAAAABAAAABAAAAKL///8AAAADQAAAAAIAAAAsAAAA"
    "BAAAAJT///8YAAAABAAAAAEAAACAAAAAAAAAAAAAAAABAAAAgYCAOwcAAAB3ZWlnaHRzAAQAAAAEAAAA"
    "AwAAAAMAAAADAAAAAAAOABgACAAHAAwAEAAUAA4AAAAAAAADSAAAAAEAAAA0AAAAEAAAAAwADAAAAAAA"
    "BAAIAAwAAAAUAAAABAAAAAEAAACAAAAAAAAAAAEAAACBgIA7BQAAAGlucHV0AAAABAAAAAEAAAAIAAAA"
    "CAAAAAMAAAABAAAAEAAAAAwADAAHAAAAAAAIAAwAAAAAAAADAwAAAA=="
)


def make_conv2d_model(in_h, in_w, in_c, kh, kw, stride, out_c=4):
    """Synthesize a valid TFL3 quantized CONV_2D flatbuffer from the 880B template."""
    w_bytes = out_c * kh * kw * in_c
    if out_c != 4 or w_bytes > 108:
        raise ValueError("Template supports out_c=4 and out_c*kh*kw*in_c <= 108")
    out_h = (in_h + stride - 1) // stride
    out_w = (in_w + stride - 1) // stride
    buf = bytearray(base64.b64decode(CONV_MODEL_B64))
    struct.pack_into("<I", buf, 0x07C, w_bytes)
    struct.pack_into("<II", buf, 0x194, stride, stride)
    struct.pack_into("<IIII", buf, 0x220, 1, out_h, out_w, out_c)
    struct.pack_into("<IIII", buf, 0x2CC, out_c, kh, kw, in_c)
    struct.pack_into("<IIII", buf, 0x340, 1, in_h, in_w, in_c)
    return bytes(buf)


def build_synthetic_suite():
    """Return the default built-in synthetic workload list."""
    return [
        {
            "name": "add_1x8x8x3",
            "data": base64.b64decode(ADD_MODEL_B64),
            "require_npu_irq": False,
            "source": "synthetic",
        },
        {
            "name": "conv2d_3x3_s1_64x64x3",
            "data": make_conv2d_model(64, 64, 3, 3, 3, 1),
            "require_npu_irq": True,
            "source": "synthetic",
        },
        {
            "name": "conv2d_3x3_s2_64x64x3",
            "data": make_conv2d_model(64, 64, 3, 3, 3, 2),
            "require_npu_irq": True,
            "source": "synthetic",
        },
        {
            "name": "conv2d_3x3_s1_128x128x3",
            "data": make_conv2d_model(128, 128, 3, 3, 3, 1),
            "require_npu_irq": True,
            "source": "synthetic",
        },
        {
            "name": "conv2d_3x3_s2_128x128x3",
            "data": make_conv2d_model(128, 128, 3, 3, 3, 2),
            "require_npu_irq": True,
            "source": "synthetic",
        },
        {
            "name": "conv2d_3x3_s1_224x224x3",
            "data": make_conv2d_model(224, 224, 3, 3, 3, 1),
            "require_npu_irq": True,
            "source": "synthetic",
        },
        {
            "name": "conv2d_3x3_s2_224x224x3",
            "data": make_conv2d_model(224, 224, 3, 3, 3, 2),
            "require_npu_irq": True,
            "source": "synthetic",
        },
        {
            "name": "conv2d_3x3_s1_320x320x3",
            "data": make_conv2d_model(320, 320, 3, 3, 3, 1),
            "require_npu_irq": True,
            "source": "synthetic",
        },
        {
            "name": "conv2d_3x3_s2_320x320x3",
            "data": make_conv2d_model(320, 320, 3, 3, 3, 2),
            "require_npu_irq": True,
            "source": "synthetic",
        },
    ]


# ---------------------------------------------------------------------------
# System & Telemetry Auto-Detection
# ---------------------------------------------------------------------------


def _read_text(path, default=None):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read().replace("\x00", "").strip()
    except OSError:
        return default


def _read_int(path, default=None):
    txt = _read_text(path)
    if txt is None:
        return default
    try:
        return int(txt)
    except ValueError:
        return default


def read_dt_model():
    model = _read_text("/proc/device-tree/model")
    if not model:
        model = _read_text("/sys/firmware/devicetree/base/model")
    return model or "unknown"


def classify_board(dt_model):
    low = (dt_model or "").lower()
    if "a7a" in low:
        return "Cubie A7A", "LPDDR5"
    if "a7z" in low:
        return "Cubie A7Z", "LPDDR4/4X"
    if "a5e" in low:
        return "Cubie A5E", "LPDDR4"
    return (dt_model if dt_model and dt_model != "unknown" else platform.machine()), "unknown"


def read_cpu_policies():
    policies = {}
    for pdir in sorted(glob.glob("/sys/devices/system/cpu/cpufreq/policy*")):
        name = os.path.basename(pdir)
        cur_khz = _read_int(os.path.join(pdir, "scaling_cur_freq"))
        max_khz = _read_int(os.path.join(pdir, "scaling_max_freq"))
        min_khz = _read_int(os.path.join(pdir, "scaling_min_freq"))
        policies[name] = {
            "related_cpus": _read_text(os.path.join(pdir, "related_cpus"), ""),
            "governor": _read_text(os.path.join(pdir, "scaling_governor"), "unknown"),
            "cur_mhz": round(cur_khz / 1000.0, 1) if cur_khz is not None else None,
            "max_mhz": round(max_khz / 1000.0, 1) if max_khz is not None else None,
            "min_mhz": round(min_khz / 1000.0, 1) if min_khz is not None else None,
        }
    return policies


def read_npu_devfreq():
    found = {}
    patterns = [
        "/sys/class/devfreq/*npu*",
        "/sys/class/devfreq/*vip*",
        "/sys/class/devfreq/*etnaviv*",
    ]
    seen = set()
    for pat in patterns:
        for ddir in sorted(glob.glob(pat)):
            real = os.path.realpath(ddir)
            if real in seen:
                continue
            seen.add(real)
            name = os.path.basename(ddir)
            cur_hz = _read_int(os.path.join(ddir, "cur_freq"))
            max_hz = _read_int(os.path.join(ddir, "max_freq"))
            min_hz = _read_int(os.path.join(ddir, "min_freq"))
            found[name] = {
                "governor": _read_text(os.path.join(ddir, "governor"), "unknown"),
                "cur_mhz": round(cur_hz / 1e6, 1) if cur_hz is not None else None,
                "max_mhz": round(max_hz / 1e6, 1) if max_hz is not None else None,
                "min_mhz": round(min_hz / 1e6, 1) if min_hz is not None else None,
            }
    return found


def read_npu_irqs():
    """Sum interrupt counts across all CPUs for NPU / etnaviv / vipcore IRQs."""
    total = 0
    try:
        with open("/proc/interrupts", "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                low = line.lower()
                if (
                    "3600000.npu" in low
                    or ".npu" in low
                    or "etnaviv" in low
                    or "vipcore" in low
                ):
                    parts = line.split()
                    for tok in parts[1:]:
                        if tok.isdigit():
                            total += int(tok)
                        else:
                            break
    except OSError:
        pass
    return total


def read_thermal_zones():
    """Return dict of {zone_label: temp_c} for all readable thermal zones."""
    zones = {}
    for zdir in sorted(glob.glob("/sys/devices/virtual/thermal/thermal_zone*")):
        zname = os.path.basename(zdir)
        ztype = _read_text(os.path.join(zdir, "type"), zname)
        raw = _read_int(os.path.join(zdir, "temp"))
        if raw is None:
            continue
        temp_c = raw / 1000.0 if abs(raw) >= 200 else float(raw)
        label = ztype if ztype not in zones else f"{ztype}_{zname}"
        zones[label] = round(temp_c, 2)
    return zones


def max_thermal(zones):
    if not zones:
        return None, None
    best_zone = max(zones, key=lambda k: zones[k])
    return best_zone, zones[best_zone]


def read_proc_stat_cpu():
    """Return (idle_ticks, total_ticks) from aggregate 'cpu ' line in /proc/stat."""
    try:
        with open("/proc/stat", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("cpu "):
                    vals = [int(x) for x in line.split()[1:]]
                    idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
                    total = sum(vals)
                    return idle, total
    except (OSError, ValueError, IndexError):
        pass
    return None, None


def compute_cpu_util_pct(stat_before, stat_after):
    if stat_before[0] is None or stat_after[0] is None:
        return None
    d_idle = stat_after[0] - stat_before[0]
    d_total = stat_after[1] - stat_before[1]
    if d_total <= 0:
        return 0.0
    busy = max(0.0, min(1.0, 1.0 - (d_idle / d_total)))
    return round(busy * 100.0, 2)


def collect_system_info():
    dt_model = read_dt_model()
    board, ram_hint = classify_board(dt_model)
    un = os.uname()
    uname_str = f"{un.sysname} {un.nodename} {un.release} {un.version} {un.machine}"
    zones = read_thermal_zones()
    max_z, max_t = max_thermal(zones)
    return {
        "dt_model": dt_model,
        "board": board,
        "ram_hint": ram_hint,
        "hostname": socket.gethostname(),
        "uname": uname_str,
        "kernel_release": un.release,
        "machine": un.machine,
        "cpu_count": os.cpu_count(),
        "cpu_policies": read_cpu_policies(),
        "npu_devfreq": read_npu_devfreq(),
        "npu_irq_initial": read_npu_irqs(),
        "thermal_initial": zones,
        "thermal_initial_max_c": max_t,
        "thermal_initial_max_zone": max_z,
    }


def check_thermal_guard(safe_temp_c):
    """Return (exceeded: bool, zone: str|None, temp_c: float|None, zones: dict)."""
    zones = read_thermal_zones()
    zone, temp_c = max_thermal(zones)
    if safe_temp_c is not None and safe_temp_c > 0 and temp_c is not None:
        if temp_c >= safe_temp_c:
            return True, zone, temp_c, zones
    return False, zone, temp_c, zones


# ---------------------------------------------------------------------------
# Lightweight DRAM Bandwidth Probe (pure Python + ctypes)
# ---------------------------------------------------------------------------


def run_mem_bench(buffer_mb=32, iters=20):
    """Measure sequential DRAM copy & write bandwidth via ctypes.memmove/memset."""
    size = int(buffer_mb) * 1024 * 1024
    src = ctypes.create_string_buffer(size)
    dst = ctypes.create_string_buffer(size)
    # Touch pages so buffers are faulted into physical DRAM before timing.
    ctypes.memset(src, 0x5A, size)
    ctypes.memset(dst, 0xA5, size)

    # Warmup
    ctypes.memmove(dst, src, size)
    ctypes.memset(dst, 0x3C, size)

    copy_times = []
    for _ in range(iters):
        t0 = time.perf_counter()
        ctypes.memmove(dst, src, size)
        copy_times.append(time.perf_counter() - t0)

    write_times = []
    for _ in range(iters):
        t0 = time.perf_counter()
        ctypes.memset(dst, 0x3C, size)
        write_times.append(time.perf_counter() - t0)

    mean_copy_s = sum(copy_times) / len(copy_times)
    best_copy_s = min(copy_times)
    mean_write_s = sum(write_times) / len(write_times)
    best_write_s = min(write_times)

    copy_mb_s = (size / (1024.0 * 1024.0)) / mean_copy_s if mean_copy_s > 0 else 0.0
    copy_peak_mb_s = (size / (1024.0 * 1024.0)) / best_copy_s if best_copy_s > 0 else 0.0
    # Copy moves 2*size bytes across DRAM (1 read + 1 write).
    dram_traffic_mb_s = copy_mb_s * 2.0
    write_mb_s = (size / (1024.0 * 1024.0)) / mean_write_s if mean_write_s > 0 else 0.0
    write_peak_mb_s = (size / (1024.0 * 1024.0)) / best_write_s if best_write_s > 0 else 0.0

    return {
        "buffer_mb": buffer_mb,
        "iters": iters,
        "copy_mb_s": round(copy_mb_s, 1),
        "copy_peak_mb_s": round(copy_peak_mb_s, 1),
        "dram_traffic_mb_s": round(dram_traffic_mb_s, 1),
        "write_mb_s": round(write_mb_s, 1),
        "write_peak_mb_s": round(write_peak_mb_s, 1),
    }


# ---------------------------------------------------------------------------
# TFLite & Mesa Teflon ctypes Wrapper (matching npu-smoke-test)
# ---------------------------------------------------------------------------

# TfLiteType enum values (from tensorflow/lite/core/c/c_api_types.h)
TFLITE_FLOAT32 = 1
TFLITE_INT32 = 2
TFLITE_UINT8 = 3
TFLITE_INT8 = 9


class TFLiteRuntime:
    def __init__(self, tflite_lib_path, teflon_lib_path=None):
        self.tflite = ctypes.CDLL(tflite_lib_path)
        self._bind_tflite()
        self.teflon = None
        if teflon_lib_path and os.path.exists(teflon_lib_path):
            self.teflon = ctypes.CDLL(teflon_lib_path)
            self._bind_teflon()

    def _bind_tflite(self):
        t = self.tflite
        t.TfLiteModelCreate.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        t.TfLiteModelCreate.restype = ctypes.c_void_p
        t.TfLiteModelDelete.argtypes = [ctypes.c_void_p]

        t.TfLiteInterpreterOptionsCreate.restype = ctypes.c_void_p
        t.TfLiteInterpreterOptionsDelete.argtypes = [ctypes.c_void_p]
        t.TfLiteInterpreterOptionsSetNumThreads.argtypes = [ctypes.c_void_p, ctypes.c_int32]
        t.TfLiteInterpreterOptionsAddDelegate.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

        t.TfLiteInterpreterCreate.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        t.TfLiteInterpreterCreate.restype = ctypes.c_void_p
        t.TfLiteInterpreterDelete.argtypes = [ctypes.c_void_p]
        t.TfLiteInterpreterAllocateTensors.argtypes = [ctypes.c_void_p]
        t.TfLiteInterpreterAllocateTensors.restype = ctypes.c_int
        t.TfLiteInterpreterInvoke.argtypes = [ctypes.c_void_p]
        t.TfLiteInterpreterInvoke.restype = ctypes.c_int

        t.TfLiteInterpreterGetInputTensorCount.argtypes = [ctypes.c_void_p]
        t.TfLiteInterpreterGetInputTensorCount.restype = ctypes.c_int32
        t.TfLiteInterpreterGetInputTensor.argtypes = [ctypes.c_void_p, ctypes.c_int32]
        t.TfLiteInterpreterGetInputTensor.restype = ctypes.c_void_p
        t.TfLiteInterpreterGetOutputTensorCount.argtypes = [ctypes.c_void_p]
        t.TfLiteInterpreterGetOutputTensorCount.restype = ctypes.c_int32
        t.TfLiteInterpreterGetOutputTensor.argtypes = [ctypes.c_void_p, ctypes.c_int32]
        t.TfLiteInterpreterGetOutputTensor.restype = ctypes.c_void_p

        t.TfLiteTensorByteSize.argtypes = [ctypes.c_void_p]
        t.TfLiteTensorByteSize.restype = ctypes.c_size_t
        t.TfLiteTensorCopyFromBuffer.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
        t.TfLiteTensorCopyFromBuffer.restype = ctypes.c_int
        t.TfLiteTensorCopyToBuffer.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
        t.TfLiteTensorCopyToBuffer.restype = ctypes.c_int

        self.has_tensor_type = hasattr(t, "TfLiteTensorType")
        if self.has_tensor_type:
            t.TfLiteTensorType.argtypes = [ctypes.c_void_p]
            t.TfLiteTensorType.restype = ctypes.c_int

    def _bind_teflon(self):
        tf = self.teflon
        tf.tflite_plugin_create_delegate.argtypes = [
            ctypes.POINTER(ctypes.c_char_p),
            ctypes.POINTER(ctypes.c_char_p),
            ctypes.c_size_t,
            ctypes.c_void_p,
        ]
        tf.tflite_plugin_create_delegate.restype = ctypes.c_void_p
        tf.tflite_plugin_destroy_delegate.argtypes = [ctypes.c_void_p]

    def _read_outputs(self, interp):
        t = self.tflite
        outputs = []
        out_types = []
        out_count = t.TfLiteInterpreterGetOutputTensorCount(interp)
        for idx in range(out_count):
            tensor = t.TfLiteInterpreterGetOutputTensor(interp, idx)
            nbytes = t.TfLiteTensorByteSize(tensor)
            ttype = t.TfLiteTensorType(tensor) if self.has_tensor_type else TFLITE_UINT8
            out_buf = ctypes.create_string_buffer(nbytes)
            if t.TfLiteTensorCopyToBuffer(tensor, out_buf, nbytes) != 0:
                raise RuntimeError("TfLiteTensorCopyToBuffer failed")
            outputs.append(out_buf.raw)
            out_types.append(ttype)
        return outputs, out_types

    def run(self, model_bytes, use_teflon, num_threads=1, warmup=5, iters=50, record_invokes=True,
            patterns=1, inputs=None):
        """Run warmup + iters invokes. With record_invokes, "invoke_outputs" holds
        the outputs of every invoke (warmup first), identical ones as one object.
        With patterns > 1, invoke n gets input pattern n % patterns: with one input,
        a job that reads its input too early finds the right data of the invoke before. inputs: bytes of every
        model input, instead of the pattern."""
        t = self.tflite
        if use_teflon and self.teflon is None:
            raise RuntimeError("libteflon.so not loaded")

        buf = ctypes.create_string_buffer(model_bytes, len(model_bytes))
        model = t.TfLiteModelCreate(buf, len(model_bytes))
        if not model:
            raise RuntimeError("TfLiteModelCreate failed")

        opts = t.TfLiteInterpreterOptionsCreate()
        t.TfLiteInterpreterOptionsSetNumThreads(opts, int(num_threads))

        delegate = None
        interp = None
        try:
            if use_teflon:
                delegate = self.teflon.tflite_plugin_create_delegate(None, None, 0, None)
                if not delegate:
                    raise RuntimeError("tflite_plugin_create_delegate failed")
                t.TfLiteInterpreterOptionsAddDelegate(opts, delegate)

            interp = t.TfLiteInterpreterCreate(model, opts)
            if not interp:
                raise RuntimeError("TfLiteInterpreterCreate failed")

            if t.TfLiteInterpreterAllocateTensors(interp) != 0:
                raise RuntimeError("TfLiteInterpreterAllocateTensors failed")

            in_count = t.TfLiteInterpreterGetInputTensorCount(interp)

            def set_inputs(variant):
                for idx in range(in_count):
                    tensor = t.TfLiteInterpreterGetInputTensor(interp, idx)
                    nbytes = t.TfLiteTensorByteSize(tensor)
                    # Fast deterministic pattern matching npu-smoke-test (periodic over 64 bytes).
                    tile = bytes([((i * 13 + idx * 17 + 10 + variant * 29) % 64) + 16 + variant * 80 for i in range(64)])
                    pattern = inputs[idx] if inputs else (tile * ((nbytes // 64) + 1))[:nbytes]
                    if patterns > 1 and not inputs:
                        # The tile gives every pixel the same values when the channels
                        # divide 64, which hides data taken from the wrong position.
                        pattern = random.Random(1000 * variant + idx).randbytes(nbytes)
                    in_buf = ctypes.create_string_buffer(pattern, nbytes)
                    if t.TfLiteTensorCopyFromBuffer(tensor, in_buf, nbytes) != 0:
                        raise RuntimeError("TfLiteTensorCopyFromBuffer failed")

            start_zones = read_thermal_zones()
            _, start_max_c = max_thermal(start_zones)
            peak_max_c = start_max_c
            peak_zone, _ = max_thermal(start_zones)

            # Every invoke's outputs are kept (identical ones share one copy), so a
            # wrong first invoke or outputs that change between invokes are seen:
            # a check of the last invoke only hid stale-buffer bugs (2026-12).
            invoke_keys = []
            unique_outputs = {}
            unique_keys = {}

            def record():
                if not record_invokes:
                    return
                outs = self._read_outputs(interp)[0]
                key = tuple(outs)
                # Keep one copy of each distinct output: a list entry per
                # invoke that holds its own copy ran a long YOLOv8n check
                # (705 KB per output) out of memory.
                key = unique_keys.setdefault(key, key)
                unique_outputs.setdefault(key, outs)
                invoke_keys.append(key)

            set_inputs(0)
            for n in range(max(0, warmup)):
                if patterns > 1:
                    set_inputs(n % patterns)
                if t.TfLiteInterpreterInvoke(interp) != 0:
                    raise RuntimeError("TfLiteInterpreterInvoke warmup failed")
                record()

            irq_before = read_npu_irqs()
            stat_before = read_proc_stat_cpu()

            latencies_ms = []
            for n in range(max(1, iters)):
                if patterns > 1:
                    set_inputs((max(0, warmup) + n) % patterns)
                t0 = time.perf_counter()
                rc = t.TfLiteInterpreterInvoke(interp)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                if rc != 0:
                    raise RuntimeError("TfLiteInterpreterInvoke failed")
                latencies_ms.append(dt_ms)
                record()          # outside the timed region

            stat_after = read_proc_stat_cpu()
            irq_delta = read_npu_irqs() - irq_before

            end_zones = read_thermal_zones()
            end_z, end_max_c = max_thermal(end_zones)
            if end_max_c is not None and (peak_max_c is None or end_max_c > peak_max_c):
                peak_max_c = end_max_c
                peak_zone = end_z

            outputs, out_types = self._read_outputs(interp)

            return {
                "invoke_outputs": [unique_outputs[k] for k in invoke_keys],
                "warmup": max(0, warmup),
                "latencies_ms": latencies_ms,
                "irq_delta": irq_delta,
                "cpu_util_pct": compute_cpu_util_pct(stat_before, stat_after),
                "outputs": outputs,
                "output_types": out_types,
                "thermal": {
                    "start_max_c": start_max_c,
                    "peak_max_c": peak_max_c,
                    "peak_zone": peak_zone,
                    "end_zones": end_zones,
                },
            }
        finally:
            if interp:
                t.TfLiteInterpreterDelete(interp)
            if opts:
                t.TfLiteInterpreterOptionsDelete(opts)
            if delegate and self.teflon:
                self.teflon.tflite_plugin_destroy_delegate(delegate)
            if model:
                t.TfLiteModelDelete(model)


# ---------------------------------------------------------------------------
# Statistics & Accuracy Helpers
# ---------------------------------------------------------------------------


def percentile(sorted_vals, pct):
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


def summarize_latencies(latencies_ms):
    s = sorted(latencies_ms)
    mean_ms = sum(s) / len(s)
    return {
        "samples": len(s),
        "mean": round(mean_ms, 4),
        "p50": round(percentile(s, 50), 4),
        "p95": round(percentile(s, 95), 4),
        "p99": round(percentile(s, 99), 4),
        "min": round(s[0], 4),
        "max": round(s[-1], 4),
    }


def _decode_tensor(raw, ttype):
    if ttype == TFLITE_FLOAT32 and len(raw) % 4 == 0:
        count = len(raw) // 4
        return struct.unpack(f"<{count}f", raw), 0.0
    if ttype == TFLITE_INT32 and len(raw) % 4 == 0:
        count = len(raw) // 4
        return struct.unpack(f"<{count}i", raw), 0.0
    if ttype == TFLITE_INT8:
        count = len(raw)
        return struct.unpack(f"<{count}b", raw), 0.0
    # Default: UINT8 (zero_point=128 matches npu-smoke-test).
    return raw, 128.0


def compute_accuracy(ref_outputs, test_outputs, output_types):
    """Compute Cosine Similarity, MAE, Max Diff across all output tensors."""
    if not ref_outputs or not test_outputs:
        return None
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    abs_sum = 0.0
    max_diff = 0.0
    exact = 0
    total = 0

    for idx, (ref_raw, tst_raw) in enumerate(zip(ref_outputs, test_outputs)):
        ttype = output_types[idx] if idx < len(output_types) else TFLITE_UINT8
        a_vals, zp = _decode_tensor(ref_raw, ttype)
        b_vals, _ = _decode_tensor(tst_raw, ttype)
        for x, y in zip(a_vals, b_vals):
            diff = abs(x - y)
            if diff == 0:
                exact += 1
            if diff > max_diff:
                max_diff = diff
            abs_sum += diff
            ax = float(x) - zp
            by = float(y) - zp
            dot += ax * by
            norm_a += ax * ax
            norm_b += by * by
            total += 1

    if total == 0:
        return None
    if norm_a == 0.0 and norm_b == 0.0:
        cos = 1.0
    elif norm_a == 0.0 or norm_b == 0.0:
        cos = 0.0
    else:
        cos = dot / (math.sqrt(norm_a) * math.sqrt(norm_b))

    return {
        "cosine": round(cos, 6),
        "mae": round(abs_sum / total, 5),
        "max_diff": round(max_diff, 5) if isinstance(max_diff, float) else max_diff,
        "exact_ratio": round(exact / total, 5),
        "elements": total,
    }


def outputs_digest(outputs):
    """sha256 over all output tensors of one invoke (compares runs across processes)."""
    h = hashlib.sha256()
    for raw in outputs:
        h.update(len(raw).to_bytes(8, "little"))
        h.update(raw)
    return h.hexdigest()


def invoke_check(invoke_outputs, warmup, ref_outputs=None, output_types=()):
    """Determinism and accuracy of every invoke of one run.

    invoke_outputs: one list of output tensors per invoke, warmup invokes first.
    Returns the per-invoke cosine/max_diff against ref_outputs (when given), the
    first invoke's accuracy, the worst over all invokes (lowest cosine and
    exact_ratio, highest max_diff and mae), and whether every invoke gave
    byte-identical outputs. None when no invoke was recorded.
    """
    if not invoke_outputs:
        return None
    digests = [outputs_digest(o) for o in invoke_outputs]
    distinct = list(dict.fromkeys(digests))
    diverged = next((i for i, d in enumerate(digests) if d != digests[0]), None)
    out = {
        "invokes": len(invoke_outputs),
        "warmup": warmup,
        "deterministic": len(distinct) == 1,
        "distinct_outputs": len(distinct),
        "first_divergent_invoke": diverged,
        # Which invokes differ from the first, and how many gave each output:
        # tells a single wrong invoke from a lasting change.
        "divergent_invokes": [i for i, d in enumerate(digests) if d != digests[0]][:100],
        "output_counts": [digests.count(d) for d in distinct],
        "output_digest": digests[0],
    }
    if ref_outputs is None:
        return out
    cache = {}
    per = []
    for d, outs in zip(digests, invoke_outputs):
        if d not in cache:
            cache[d] = compute_accuracy(ref_outputs, outs, output_types)
        per.append(cache[d])
    if any(a is None for a in per):
        return out
    out["cosine"] = [a["cosine"] for a in per]
    out["max_diff"] = [a["max_diff"] for a in per]
    out["first"] = per[0]
    out["worst"] = {
        "cosine": min(a["cosine"] for a in per),
        "mae": max(a["mae"] for a in per),
        "max_diff": max(a["max_diff"] for a in per),
        "exact_ratio": min(a["exact_ratio"] for a in per),
        "elements": per[0]["elements"],
    }
    return out


def invoke_fields(check):
    """Result fields from invoke_check(): "accuracy" is the worst invoke."""
    if not check:
        return {"accuracy": None, "deterministic": None}
    fields = {
        "accuracy": check.get("worst"),
        "accuracy_first": check.get("first"),
        "deterministic": check["deterministic"],
        "distinct_outputs": check["distinct_outputs"],
        "first_divergent_invoke": check["first_divergent_invoke"],
        "divergent_invokes": check.get("divergent_invokes"),
        "output_counts": check.get("output_counts"),
        "output_digest": check["output_digest"],
        "per_invoke": {"invokes": check["invokes"], "warmup": check["warmup"],
                       "cosine": check.get("cosine"), "max_diff": check.get("max_diff")},
    }
    return fields


# ---------------------------------------------------------------------------
# Optional VIPLite (Radxa Linux 5.15 vpm_run) Backend
# ---------------------------------------------------------------------------


def parse_viplite_output(stdout_text, iters):
    """Parse common vpm_run / VIPLite CLI timing formats into per-iter ms list."""
    latencies_ms = []

    # Pattern 1: "run time for this network 0: 1234 us." (or ms)
    for m in re.finditer(
        r"run\s+time\s+for\s+this\s+network(?:\s+\d+)?\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)\s*(us|ms|s)\b",
        stdout_text,
        re.IGNORECASE,
    ):
        val = float(m.group(1))
        unit = m.group(2).lower()
        if unit == "us":
            val /= 1000.0
        elif unit == "s":
            val *= 1000.0
        latencies_ms.append(val)

    if latencies_ms:
        return latencies_ms

    # Pattern 2: "profile inference time=1234 us, fps=810.37" or "inference time: 1.23 ms"
    for m in re.finditer(
        r"(?:profile\s+)?(?:avg|average|inference)\s+time\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)\s*(us|ms)\b",
        stdout_text,
        re.IGNORECASE,
    ):
        val = float(m.group(1))
        if m.group(2).lower() == "us":
            val /= 1000.0
        latencies_ms.append(val)

    if latencies_ms:
        return latencies_ms

    # Pattern 3: "fps=123.4" or "FPS: 123.4"
    m = re.search(r"\bfps\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)", stdout_text, re.IGNORECASE)
    if m:
        fps = float(m.group(1))
        if fps > 0:
            return [1000.0 / fps]

    # Pattern 4: "total time: 61.7 ms" divided by iters
    m = re.search(
        r"total\s+time\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)\s*(us|ms|s)\b",
        stdout_text,
        re.IGNORECASE,
    )
    if m and iters > 0:
        val = float(m.group(1))
        unit = m.group(2).lower()
        if unit == "us":
            val /= 1000.0
        elif unit == "s":
            val *= 1000.0
        return [val / iters]

    return []


def run_viplite_workload(viplite_bin, nb_spec, iters, extra_args=None):
    """Execute vpm_run / vendor VIPLite CLI and return unified result dict."""
    if "=" in nb_spec and not os.path.exists(nb_spec):
        name, path = nb_spec.split("=", 1)
    else:
        path = nb_spec
        name = os.path.splitext(os.path.basename(path))[0]

    if path.endswith(".txt"):
        cmd = [viplite_bin, "-s", path, "-l", str(iters)]
    else:
        cmd = [viplite_bin, "-b", path, "-l", str(iters)]
    if extra_args:
        cmd.extend(extra_args)

    start_zones = read_thermal_zones()
    _, start_max_c = max_thermal(start_zones)
    irq_before = read_npu_irqs()
    stat_before = read_proc_stat_cpu()

    t0 = time.perf_counter()
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    wall_ms = (time.perf_counter() - t0) * 1000.0

    stat_after = read_proc_stat_cpu()
    irq_delta = read_npu_irqs() - irq_before
    end_zones = read_thermal_zones()
    end_z, end_max_c = max_thermal(end_zones)
    peak_max_c = end_max_c if (start_max_c is None or (end_max_c is not None and end_max_c > start_max_c)) else start_max_c
    peak_zone = end_z if peak_max_c == end_max_c else max_thermal(start_zones)[0]

    if proc.returncode != 0:
        return {
            "workload": name,
            "backend": "viplite",
            "status": "error",
            "error": f"exit {proc.returncode}: {proc.stdout.strip()[:300]}",
            "npu_irq_delta": irq_delta,
            "cpu_util_pct": compute_cpu_util_pct(stat_before, stat_after),
            "thermal": {
                "start_max_c": start_max_c,
                "peak_max_c": peak_max_c,
                "peak_zone": peak_zone,
                "end_zones": end_zones,
            },
        }

    parsed = parse_viplite_output(proc.stdout, iters)
    if not parsed:
        # Fall back to wall-clock / iters when CLI does not emit per-network timing.
        parsed = [wall_ms / max(1, iters)]
        timing_source = "wall_clock_fallback"
    else:
        timing_source = "cli_parsed"

    lat = summarize_latencies(parsed)
    fps = round(1000.0 / lat["mean"], 2) if lat["mean"] > 0 else 0.0
    return {
        "workload": name,
        "backend": "viplite",
        "status": "ok",
        "timing_source": timing_source,
        "latency_ms": lat,
        "fps": fps,
        "npu_irq_delta": irq_delta,
        "npu_offloaded": irq_delta > 0,
        "cpu_util_pct": compute_cpu_util_pct(stat_before, stat_after),
        "accuracy": None,
        "thermal": {
            "start_max_c": start_max_c,
            "peak_max_c": peak_max_c,
            "peak_zone": peak_zone,
            "end_zones": end_zones,
        },
    }


# ---------------------------------------------------------------------------
# Markdown Formatting (Single Run & Multi-Run Comparison)
# ---------------------------------------------------------------------------


def _fmt_num(val, fmt="{:.3f}", na="-"):
    if val is None:
        return na
    return fmt.format(val)


def format_single_run_markdown(report):
    lines = []
    sys_info = report.get("system", {})
    label = report.get("run_label", "Run")
    lines.append(f"# {REPORT_TITLE}")
    lines.append("")
    lines.append(f"**Run**: `{label}`  |  **Timestamp (UTC)**: `{report.get('timestamp_utc', '')}`")
    lines.append(
        f"**Board**: {sys_info.get('board', 'unknown')} ({sys_info.get('ram_hint', 'unknown')})  |  "
        f"**DT Model**: `{sys_info.get('dt_model', 'unknown')}`"
    )
    lines.append(f"**Kernel**: `{sys_info.get('kernel_release', 'unknown')}` (`{sys_info.get('machine', '')}`)")

    pols = sys_info.get("cpu_policies", {})
    if pols:
        p_strs = []
        for pname, p in pols.items():
            p_strs.append(
                f"{pname} (cpus {p.get('related_cpus', '?')}): "
                f"{p.get('governor', '?')} {p.get('cur_mhz', '?')}/{p.get('max_mhz', '?')} MHz"
            )
        lines.append("**CPUFreq**: " + "; ".join(p_strs))

    npu_df = sys_info.get("npu_devfreq", {})
    if npu_df:
        n_strs = [
            f"{k}: {v.get('governor', '?')} {v.get('cur_mhz', '?')}/{v.get('max_mhz', '?')} MHz"
            for k, v in npu_df.items()
        ]
        lines.append("**NPU Devfreq**: " + "; ".join(n_strs))

    mb = report.get("mem_bench")
    if mb:
        lines.append(
            f"**DRAM Probe ({mb['buffer_mb']} MiB x {mb['iters']})**: "
            f"Copy {mb['copy_mb_s']:.1f} MB/s (DRAM traffic {mb['dram_traffic_mb_s']:.1f} MB/s, "
            f"peak {mb['copy_peak_mb_s']:.1f} MB/s) | Write {mb['write_mb_s']:.1f} MB/s"
        )

    tg = report.get("thermal_guard", {})
    if tg.get("triggered"):
        lines.append(
            f"> **Thermal Guard Triggered**: stopped early at {tg.get('temp_c')} C "
            f"({tg.get('zone')}) >= limit {report.get('config', {}).get('safe_temp_c')} C."
        )

    lines.append("")
    lines.append(
        "| Workload | Backend | Mean (ms) | p50 (ms) | p95 (ms) | p99 (ms) | FPS | "
        "NPU IRQs | CPU % | Cosine (worst) | Cosine (1st) | MAE | MaxDiff | Same each invoke | Peak °C |"
    )
    lines.append(
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: |"
    )

    for r in report.get("results", []):
        if r.get("status") != "ok":
            err = (r.get("error") or "error").replace("|", "/")[:48]
            lines.append(
                f"| `{r.get('workload')}` | `{r.get('backend')}` | ERROR | - | - | - | - | "
                f"{r.get('npu_irq_delta', '-')} | - | - | - | - | - | - | {err} |"
            )
            continue
        lat = r.get("latency_ms", {})
        acc = r.get("accuracy") or {}
        th = r.get("thermal") or {}
        lines.append(
            "| `{w}` | `{b}` | {mean} | {p50} | {p95} | {p99} | {fps} | "
            "{irq} | {cpu} | {cos} | {cos1} | {mae} | {md} | {det} | {temp} |".format(
                w=r.get("workload"),
                b=r.get("backend"),
                mean=_fmt_num(lat.get("mean"), "{:.3f}"),
                p50=_fmt_num(lat.get("p50"), "{:.3f}"),
                p95=_fmt_num(lat.get("p95"), "{:.3f}"),
                p99=_fmt_num(lat.get("p99"), "{:.3f}"),
                fps=_fmt_num(r.get("fps"), "{:.1f}"),
                irq=r.get("npu_irq_delta", "-"),
                cpu=_fmt_num(r.get("cpu_util_pct"), "{:.1f}%"),
                cos=_fmt_num(acc.get("cosine"), "{:.6f}"),
                cos1=_fmt_num((r.get("accuracy_first") or {}).get("cosine"), "{:.6f}"),
                mae=_fmt_num(acc.get("mae"), "{:.4f}"),
                md=_fmt_num(acc.get("max_diff"), "{}"),
                det={True: "yes", False: f"**NO** ({r.get('distinct_outputs')})"}.get(r.get("deterministic"), "-"),
                temp=_fmt_num(th.get("peak_max_c"), "{:.1f}"),
            )
        )
    return "\n".join(lines)


def format_comparison_markdown(reports):
    lines = []
    lines.append(f"# {REPORT_TITLE}")
    lines.append("")
    lines.append("## System & Memory Summary")
    lines.append("")
    lines.append(
        "| Run | Board | RAM | Kernel | CPU Max (MHz) | NPU Freq (MHz) | "
        "DRAM Copy (MB/s) | DRAM Traffic (MB/s) | Peak °C |"
    )
    lines.append("| :--- | :--- | :--- | :--- | :--- | :--- | ---: | ---: | ---: |")

    for rep in reports:
        s = rep.get("system", {})
        pols = s.get("cpu_policies", {})
        cpu_max = "/".join(
            str(int(round(p["max_mhz"])))
            for p in pols.values()
            if p.get("max_mhz") is not None
        ) or "-"
        npu_df = s.get("npu_devfreq", {})
        npu_freq = ", ".join(
            f"{v.get('cur_mhz', '?')}/{v.get('max_mhz', '?')}"
            for v in npu_df.values()
        ) or "-"
        mb = rep.get("mem_bench") or {}
        peaks = [
            r.get("thermal", {}).get("peak_max_c")
            for r in rep.get("results", [])
            if r.get("thermal", {}).get("peak_max_c") is not None
        ]
        peak_c = max(peaks) if peaks else s.get("thermal_initial_max_c")
        lines.append(
            "| `{label}` | {board} | {ram} | `{kern}` | {cmax} | {nfreq} | {copy} | {traf} | {peak} |".format(
                label=rep.get("run_label", "Run"),
                board=s.get("board", "unknown"),
                ram=s.get("ram_hint", "unknown"),
                kern=s.get("kernel_release", "unknown"),
                cmax=cpu_max,
                nfreq=npu_freq,
                copy=_fmt_num(mb.get("copy_mb_s"), "{:.1f}"),
                traf=_fmt_num(mb.get("dram_traffic_mb_s"), "{:.1f}"),
                peak=_fmt_num(peak_c, "{:.1f}"),
            )
        )

    # Collect ordered columns: (run_idx, run_label, backend)
    columns = []
    col_seen = set()
    workloads = []
    wl_seen = set()
    lookup = {}

    for idx, rep in enumerate(reports):
        rlabel = rep.get("run_label") or f"run{idx + 1}"
        for r in rep.get("results", []):
            wl = r.get("workload")
            be = r.get("backend")
            if wl not in wl_seen:
                wl_seen.add(wl)
                workloads.append(wl)
            col_key = (idx, rlabel, be)
            if col_key not in col_seen:
                col_seen.add(col_key)
                columns.append(col_key)
            lookup[(wl, col_key)] = r

    lines.append("")
    lines.append("## Side-by-Side Workload Latency & Throughput")
    lines.append("")
    header = ["Workload"] + [f"{lbl} / {be}" for _, lbl, be in columns]
    if len(columns) >= 2:
        header.append("Best vs. Slowest")
    lines.append("| " + " | ".join(header) + " |")
    lines.append("| :--- | " + " | ".join(["---:"] * (len(header) - 1)) + " |")

    for wl in workloads:
        row = [f"`{wl}`"]
        means = []
        for col in columns:
            r = lookup.get((wl, col))
            if not r:
                row.append("-")
            elif r.get("status") != "ok":
                row.append("ERR")
            else:
                m = r["latency_ms"]["mean"]
                fps = r.get("fps", 0.0)
                means.append(m)
                row.append(f"{m:.3f} ms ({fps:.1f} FPS)")
        if len(columns) >= 2:
            if len(means) >= 2 and min(means) > 0:
                row.append(f"{max(means) / min(means):.2f}x")
            else:
                row.append("-")
        lines.append("| " + " | ".join(row) + " |")

    # Accuracy & IRQ verification table for any Teflon / VIPLite rows
    npu_rows = []
    for idx, rep in enumerate(reports):
        rlabel = rep.get("run_label") or f"run{idx + 1}"
        for r in rep.get("results", []):
            if r.get("backend") in ("teflon", "viplite") and r.get("status") == "ok":
                npu_rows.append((rlabel, r))

    if npu_rows:
        lines.append("")
        lines.append("## NPU Offload, Accuracy & Thermal Verification")
        lines.append("")
        lines.append(
            "| Run | Workload | Backend | NPU IRQs | CPU % | Cosine | MAE | MaxDiff | Peak °C |"
        )
        lines.append("| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |")
        for rlabel, r in npu_rows:
            acc = r.get("accuracy") or {}
            th = r.get("thermal") or {}
            lines.append(
                "| `{rl}` | `{wl}` | `{be}` | {irq} | {cpu} | {cos} | {mae} | {md} | {pk} |".format(
                    rl=rlabel,
                    wl=r.get("workload"),
                    be=r.get("backend"),
                    irq=r.get("npu_irq_delta", "-"),
                    cpu=_fmt_num(r.get("cpu_util_pct"), "{:.1f}%"),
                    cos=_fmt_num(acc.get("cosine"), "{:.6f}"),
                    mae=_fmt_num(acc.get("mae"), "{:.4f}"),
                    md=_fmt_num(acc.get("max_diff"), "{}"),
                    pk=_fmt_num(th.get("peak_max_c"), "{:.1f}"),
                )
            )

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI & Main Entrypoint
# ---------------------------------------------------------------------------


def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description=REPORT_TITLE,
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument(
        "--backends",
        default="teflon,cpu",
        help="Comma-separated backends to run: teflon, cpu, viplite",
    )
    p.add_argument(
        "--cpu-threads",
        default="1,4",
        help="Comma-separated thread counts for the cpu backend",
    )
    p.add_argument(
        "--model",
        action="append",
        default=[],
        help="Path to an external .tflite model (repeatable)",
    )
    p.add_argument(
        "--no-synthetic",
        action="store_true",
        help="Skip built-in synthetic add + Conv2D sweep",
    )
    p.add_argument(
        "--filter",
        default=None,
        help="Only run workloads whose name matches this regex",
    )
    p.add_argument("--warmup", type=int, default=5, help="Warmup iterations per workload")
    p.add_argument("--iters", type=int, default=50, help="Timed iterations per workload")
    p.add_argument(
        "--cpu-iters",
        type=int,
        default=None,
        help="Timed iterations on the CPU backends (default: --iters). The CPU result "
        "is the reference; a few invokes are enough, and YOLOv8n takes ~0.3 s each.",
    )
    p.add_argument(
        "--safe-temp",
        type=float,
        default=75.0,
        help="Thermal guard ceiling in Celsius (0 to disable; stops cleanly if exceeded)",
    )
    p.add_argument(
        "--cooldown",
        type=float,
        default=0.0,
        help="Optional pause in seconds between workloads",
    )
    p.add_argument(
        "--mem-bench",
        action="store_true",
        help="Run lightweight DRAM copy/write bandwidth probe",
    )
    p.add_argument(
        "--mem-bench-mb",
        type=int,
        default=32,
        help="Buffer size in MiB for --mem-bench",
    )
    p.add_argument(
        "--mem-bench-iters",
        type=int,
        default=20,
        help="Iterations for --mem-bench",
    )
    p.add_argument(
        "--tflite-lib",
        default="/usr/lib/libtensorflow-lite.so",
        help="Path to libtensorflow-lite.so",
    )
    p.add_argument(
        "--teflon-lib",
        default="/usr/lib/libteflon.so",
        help="Path to Mesa Teflon delegate libteflon.so",
    )
    p.add_argument(
        "--no-accuracy",
        action="store_true",
        help="Skip CPU reference accuracy check when running teflon without cpu backend",
    )
    p.add_argument(
        "--viplite-bin",
        default="vpm_run",
        help="Path or command name for Radxa 5.15 VIPLite runner (e.g. vpm_run)",
    )
    p.add_argument(
        "--nb-model",
        action="append",
        default=[],
        help="VIPLite .nb model or sample.txt (repeatable; optional 'name=/path/to/model.nb')",
    )
    p.add_argument(
        "--label",
        default=None,
        help="Custom run label for JSON & comparison tables (auto-detected if omitted)",
    )
    p.add_argument("--dump-outputs", default=None, metavar="DIR",
                   help="write each workload's raw output tensors (<workload>.<backend>.<i>.bin) to DIR")
    p.add_argument("--pin-cpu", type=int, default=None,
                   help="Run on this CPU only (os.sched_setaffinity). On the A733 CPUs 0-5 are "
                        "Cortex-A55 and 6-7 Cortex-A76; unpinned timings vary by about 1.6x.")
    p.add_argument("--out", default=None, help="Write structured JSON results to this file")
    p.add_argument("--out-md", default=None, help="Write Markdown report to this file")
    p.add_argument(
        "--compare",
        nargs="+",
        metavar="JSON",
        help="Compare two or more saved JSON result files side-by-side",
    )
    return p.parse_args(argv)


def run_compare_mode(paths, out_md=None):
    reports = []
    for path in paths:
        with open(path, "r", encoding="utf-8") as f:
            rep = json.load(f)
            if not rep.get("run_label"):
                rep["run_label"] = os.path.splitext(os.path.basename(path))[0]
            reports.append(rep)
    md = format_comparison_markdown(reports)
    print(md)
    if out_md:
        with open(out_md, "w", encoding="utf-8") as f:
            f.write(md + "\n")
    return 0


def main(argv=None):
    args = parse_args(argv)

    if args.compare:
        return run_compare_mode(args.compare, out_md=args.out_md)

    backends = [b.strip().lower() for b in args.backends.split(",") if b.strip()]
    cpu_threads = [int(x.strip()) for x in args.cpu_threads.split(",") if x.strip()]

    if args.pin_cpu is not None:
        os.sched_setaffinity(0, {args.pin_cpu})
    sys_info = collect_system_info()
    sys_info["pinned_cpu"] = args.pin_cpu
    kern_short = ".".join(sys_info["kernel_release"].split(".")[:2])
    run_label = args.label or f"{sys_info['board']} ({sys_info['ram_hint']}, Linux {kern_short})"

    report = {
        "schema_version": SCHEMA_VERSION,
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "run_label": run_label,
        "system": sys_info,
        "config": {
            "backends": backends,
            "cpu_threads": cpu_threads,
            "warmup": args.warmup,
            "iters": args.iters,
            "cpu_iters": args.cpu_iters if args.cpu_iters is not None else args.iters,
            "safe_temp_c": args.safe_temp,
        },
        "thermal_guard": {"triggered": False, "zone": None, "temp_c": None},
        "mem_bench": None,
        "results": [],
    }

    # Initial thermal guard check
    exceeded, z, tc, _ = check_thermal_guard(args.safe_temp)
    if exceeded:
        print(
            f"[thermal-guard] Aborting before start: {z} = {tc:.1f} C >= {args.safe_temp:.1f} C",
            file=sys.stderr,
        )
        report["thermal_guard"] = {"triggered": True, "zone": z, "temp_c": tc}
        _emit_report(report, args)
        return 0

    if args.mem_bench:
        print(
            f"[mem-bench] Running {args.mem_bench_mb} MiB x {args.mem_bench_iters} DRAM probe...",
            file=sys.stderr,
        )
        report["mem_bench"] = run_mem_bench(args.mem_bench_mb, args.mem_bench_iters)

    # Assemble TFLite workloads
    workloads = []
    if ("teflon" in backends or "cpu" in backends) and not args.no_synthetic:
        workloads.extend(build_synthetic_suite())
    for mpath in args.model:
        with open(mpath, "rb") as f:
            data = f.read()
        workloads.append(
            {
                "name": os.path.splitext(os.path.basename(mpath))[0],
                "data": data,
                "require_npu_irq": True,
                "source": mpath,
            }
        )

    if args.filter:
        rx = re.compile(args.filter)
        workloads = [w for w in workloads if rx.search(w["name"])]

    # Load TFLite / Teflon runtime if needed
    runtime = None
    if workloads and ("teflon" in backends or "cpu" in backends):
        teflon_path = args.teflon_lib if "teflon" in backends else None
        runtime = TFLiteRuntime(args.tflite_lib, teflon_path)

    aborted = False
    for wl in workloads:
        exceeded, z, tc, _ = check_thermal_guard(args.safe_temp)
        if exceeded:
            print(
                f"[thermal-guard] Stopping cleanly before {wl['name']}: "
                f"{z} = {tc:.1f} C >= {args.safe_temp:.1f} C",
                file=sys.stderr,
            )
            report["thermal_guard"] = {"triggered": True, "zone": z, "temp_c": tc}
            aborted = True
            break

        ref_outputs = None
        ref_types = None

        # Run CPU backend(s) first so we have a numerical reference for Teflon.
        if "cpu" in backends:
            for nt in cpu_threads:
                be_name = f"cpu-{nt}t"
                print(f"[run] {wl['name']} on {be_name}...", file=sys.stderr)
                try:
                    res = runtime.run(
                        wl["data"],
                        use_teflon=False,
                        num_threads=nt,
                        warmup=args.warmup,
                        iters=args.cpu_iters if args.cpu_iters is not None else args.iters,
                    )
                    if ref_outputs is None:
                        # The first invoke is the reference; the CPU's own
                        # determinism is recorded below.
                        ref_outputs = (res["invoke_outputs"] or [res["outputs"]])[0]
                        ref_types = res["output_types"]
                    _dump_outputs(args, wl["name"], be_name, res["outputs"])
                    lat = summarize_latencies(res["latencies_ms"])
                    chk = invoke_check(res["invoke_outputs"], res["warmup"])
                    report["results"].append(
                        {
                            "workload": wl["name"],
                            "backend": be_name,
                            "status": "ok",
                            "latency_ms": lat,
                            "fps": round(1000.0 / lat["mean"], 2) if lat["mean"] > 0 else 0.0,
                            "npu_irq_delta": res["irq_delta"],
                            "cpu_util_pct": res["cpu_util_pct"],
                            **invoke_fields(chk),
                            "thermal": res["thermal"],
                        }
                    )
                except Exception as exc:
                    report["results"].append(
                        {
                            "workload": wl["name"],
                            "backend": be_name,
                            "status": "error",
                            "error": str(exc),
                        }
                    )
                if args.cooldown > 0:
                    time.sleep(args.cooldown)

        if "teflon" in backends:
            exceeded, z, tc, _ = check_thermal_guard(args.safe_temp)
            if exceeded:
                print(
                    f"[thermal-guard] Stopping cleanly before {wl['name']} (teflon): "
                    f"{z} = {tc:.1f} C >= {args.safe_temp:.1f} C",
                    file=sys.stderr,
                )
                report["thermal_guard"] = {"triggered": True, "zone": z, "temp_c": tc}
                aborted = True
                break

            if ref_outputs is None and not args.no_accuracy:
                try:
                    ref_res = runtime.run(wl["data"], use_teflon=False, num_threads=1, warmup=0, iters=1)
                    ref_outputs = ref_res["outputs"]
                    ref_types = ref_res["output_types"]
                except Exception:
                    ref_outputs = None

            print(f"[run] {wl['name']} on teflon...", file=sys.stderr)
            try:
                res = runtime.run(
                    wl["data"],
                    use_teflon=True,
                    num_threads=1,
                    warmup=args.warmup,
                    iters=args.iters,
                )
                _dump_outputs(args, wl["name"], "teflon", res["outputs"])
                lat = summarize_latencies(res["latencies_ms"])
                # Every invoke, warmup included, against the CPU reference.
                chk = invoke_check(res["invoke_outputs"], res["warmup"], ref_outputs,
                                   ref_types or res["output_types"])
                if chk and not chk["deterministic"]:
                    print(
                        f"  [FAIL] {wl['name']} teflon: {chk['distinct_outputs']} different outputs over "
                        f"{chk['invokes']} invokes (first change at invoke {chk['first_divergent_invoke']}; "
                        f"invokes per output {chk.get('output_counts')}, differing invokes "
                        f"{chk.get('divergent_invokes')})",
                        file=sys.stderr,
                    )
                    _dump_distinct_outputs(args, wl["name"], "teflon", res["invoke_outputs"])
                offloaded = res["irq_delta"] > 0
                if wl.get("require_npu_irq") and not offloaded:
                    print(
                        f"  [warn] {wl['name']} teflon IRQ delta == 0 (CPU fallback?)",
                        file=sys.stderr,
                    )
                report["results"].append(
                    {
                        "workload": wl["name"],
                        "backend": "teflon",
                        "status": "ok",
                        "latency_ms": lat,
                        "fps": round(1000.0 / lat["mean"], 2) if lat["mean"] > 0 else 0.0,
                        "npu_irq_delta": res["irq_delta"],
                        "npu_offloaded": offloaded,
                        "cpu_util_pct": res["cpu_util_pct"],
                        **invoke_fields(chk),
                        "thermal": res["thermal"],
                    }
                )
            except Exception as exc:
                report["results"].append(
                    {
                        "workload": wl["name"],
                        "backend": "teflon",
                        "status": "error",
                        "error": str(exc),
                    }
                )
            if args.cooldown > 0:
                time.sleep(args.cooldown)

    # Optional VIPLite (Radxa 5.15) workloads
    if not aborted and "viplite" in backends:
        for nb_spec in args.nb_model:
            exceeded, z, tc, _ = check_thermal_guard(args.safe_temp)
            if exceeded:
                print(
                    f"[thermal-guard] Stopping cleanly before VIPLite {nb_spec}: "
                    f"{z} = {tc:.1f} C >= {args.safe_temp:.1f} C",
                    file=sys.stderr,
                )
                report["thermal_guard"] = {"triggered": True, "zone": z, "temp_c": tc}
                break
            print(f"[run] {nb_spec} on viplite ({args.viplite_bin})...", file=sys.stderr)
            report["results"].append(
                run_viplite_workload(args.viplite_bin, nb_spec, args.iters)
            )
            if args.cooldown > 0:
                time.sleep(args.cooldown)

    _emit_report(report, args)
    return 0


def _dump_outputs(args, workload, backend, outputs):
    if not getattr(args, "dump_outputs", None):
        return
    os.makedirs(args.dump_outputs, exist_ok=True)
    for i, raw in enumerate(outputs):
        with open(os.path.join(args.dump_outputs, f"{workload}.{backend}.{i}.bin"), "wb") as f:
            f.write(raw)


def _dump_distinct_outputs(args, workload, backend, invoke_outputs):
    """Write each different output of a non-deterministic run (<workload>.<backend>.v<k>.<i>.bin)."""
    if not getattr(args, "dump_outputs", None):
        return
    os.makedirs(args.dump_outputs, exist_ok=True)
    seen = {}
    for outs in invoke_outputs:
        d = outputs_digest(outs)
        if d in seen:
            continue
        seen[d] = len(seen)
        for i, raw in enumerate(outs):
            with open(os.path.join(args.dump_outputs, f"{workload}.{backend}.v{seen[d]}.{i}.bin"), "wb") as f:
                f.write(raw)


def _emit_report(report, args):
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
            f.write("\n")
    md = format_single_run_markdown(report)
    print(md)
    if args.out_md:
        with open(args.out_md, "w", encoding="utf-8") as f:
            f.write(md + "\n")


if __name__ == "__main__":
    sys.exit(main())
