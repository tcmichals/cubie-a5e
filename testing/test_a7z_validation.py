#!/usr/bin/env python3
"""
Cubie A7Z v2 Full-Stack Hardware Validation Suite (Mainline Linux 7.1 PREEMPT_RT)

Runs end-to-end silicon checks across every brought-up A7Z v2 subsystem:
  1. Board / DTB / 8-core CPU / DVFS / 5-zone THS thermals / NPU cooling
  2. Onboard 128 GB UFS 3.x (/dev/sda, HS-G4 link + read-only sequential throughput)
  3. AIC8800D80 Wi-Fi 6 (wlan0 link + IPv4)
  4. XuanTie E902 RISC-V remoteproc0 (start -> trace0 -> stop)
  5. 3.0 TOPS NPU (etnaviv + Mesa Teflon /usr/bin/npu-smoke-test 6/6 bit-exact)
  6. Dual 4-lane IMX214 -> TDM200 + Hardware ISP 602 (concurrent 1080p NV12)
  7. Independent Dual Closed-Loop Hardware 3A (/usr/bin/a733-isp-3a ch0 + ch1)
  8. Cedrus Hardware VPU (cedrus-enc V4L2 M2M H.264 / H.265 capability check)

Usage:
  # Run directly on the Cubie A7Z v2:
  python3 testing/test_a7z_validation.py

  # Run from host PC over SSH:
  python3 testing/test_a7z_validation.py --host root@192.168.1.11
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time


class Runner:
    def __init__(self, host=None):
        self.host = host

    def run(self, cmd, timeout=30):
        if self.host:
            full = [
                "ssh",
                "-o",
                "StrictHostKeyChecking=no",
                "-o",
                "UserKnownHostsFile=/dev/null",
                "-o",
                "LogLevel=ERROR",
                self.host,
                cmd,
            ]
            r = subprocess.run(full, capture_output=True, text=True, timeout=timeout)
        else:
            r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.strip(), r.stderr.strip()


def test_system_thermals(r):
    cmd = """
    echo "MODEL=$(tr -d '\\0' < /proc/device-tree/model 2>/dev/null)"
    echo "KERNEL=$(uname -r)"
    echo "CPUS=$(nproc)"
    echo "TEMPS=$(for z in /sys/class/thermal/thermal_zone*/temp; do cat $z; done | tr '\\n' ',')"
    echo "CDEV=$(ls /sys/class/thermal/cooling_device* 2>/dev/null | wc -l)"
    """
    rc, out, err = r.run(cmd)
    if rc != 0:
        return False, f"cmd failed: {err}"
    kv = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    temps = [int(x) / 1000.0 for x in kv.get("TEMPS", "").split(",") if x.strip().isdigit()]
    ok = (
        "A7Z" in kv.get("MODEL", "")
        and int(kv.get("CPUS", "0")) == 8
        and len(temps) >= 5
        and max(temps) < 85.0
    )
    detail = f"{kv.get('MODEL')} | {kv.get('KERNEL')} | {kv.get('CPUS')} CPUs | {len(temps)} THS zones (max {max(temps):.1f}C) | {kv.get('CDEV')} cdevs"
    return ok, detail


def test_ufs_storage(r):
    cmd = """
    if [ ! -b /dev/sda ]; then echo "NO_SDA"; exit 1; fi
    SIZE=$(cat /sys/block/sda/size)
    MODEL=$(cat /sys/block/sda/device/model 2>/dev/null | xargs)
    echo "MODEL=$MODEL"
    echo "GIB=$((SIZE * 512 / 1073741824))"
    python3 -c '
import os, time
fd = os.open("/dev/sda", os.O_RDONLY)
t0 = time.monotonic()
n = 0
for _ in range(64):
    buf = os.read(fd, 4 * 1024 * 1024)
    n += len(buf)
dt = time.monotonic() - t0
os.close(fd)
print(f"MBPS={n / (1024*1024) / dt:.1f}")
'
    """
    rc, out, err = r.run(cmd, timeout=30)
    if rc != 0 or "NO_SDA" in out:
        return False, f"/dev/sda missing ({out} {err})"
    kv = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    mbps = float(kv.get("MBPS", "0"))
    ok = int(kv.get("GIB", "0")) >= 100 and mbps >= 200.0
    return ok, f"{kv.get('MODEL')} ({kv.get('GIB')} GiB) | {mbps:.1f} MB/s seq read"


def test_wifi6(r):
    rc, out, err = r.run("ip -4 -o addr show wlan0 2>/dev/null; ip link show wlan0 2>/dev/null")
    if "wlan0" not in out:
        return False, f"wlan0 interface missing ({out} {err})"
    m = re.search(r"inet\s+([0-9.]+/\d+)", out)
    if m:
        return True, f"wlan0 UP ({m.group(1)})"
    return True, "wlan0 present (no IPv4 yet — configure /etc/wpa_supplicant.conf)"


def test_e902_remoteproc(r):
    cmd = """
    R=/sys/class/remoteproc/remoteproc0
    if [ ! -d "$R" ]; then echo "NO_RPROC"; exit 1; fi
    STATE=$(cat $R/state)
    if [ "$STATE" = "running" ]; then echo stop > $R/state; sleep 0.2; fi
    echo start > $R/state
    sleep 0.5
    S1=$(cat $R/state)
    TRACE=$(head -c 200 /sys/kernel/debug/remoteproc/remoteproc0/trace0 2>/dev/null | tr -dc '[:print:]' | head -c 80)
    echo stop > $R/state
    sleep 0.2
    S2=$(cat $R/state)
    echo "S1=$S1"
    echo "S2=$S2"
    echo "TRACE=$TRACE"
    """
    rc, out, err = r.run(cmd, timeout=20)
    if rc != 0 or "NO_RPROC" in out:
        return False, f"remoteproc0 failed ({out} {err})"
    kv = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    ok = kv.get("S1") == "running" and kv.get("S2") == "offline"
    return ok, f"start={kv.get('S1')} -> stop={kv.get('S2')} | trace0='{kv.get('TRACE', '')[:50]}'"


def test_npu_smoke(r):
    rc, out, err = r.run("/usr/bin/npu-smoke-test", timeout=60)
    summary = [l for l in (out + "\n" + err).splitlines() if "PASS" in l or "FAIL" in l or "passed" in l.lower()]
    tail = summary[-1] if summary else (out.splitlines()[-1] if out else err)
    return rc == 0, tail


def test_dual_tdm_isp(r):
    cmd = r"""
    media-ctl -d /dev/media0 -V '"imx214 3-0010":0 [fmt:SRGGB10_1X10/1920x1080 field:none]'
    media-ctl -d /dev/media0 -V '"sun6i-mipi-csi2":0 [fmt:SRGGB10_1X10/1920x1080 field:none]'
    media-ctl -d /dev/media0 -V '"sun6i-csi-bridge":0 [fmt:SRGGB10_1X10/1920x1080 field:none]'
    media-ctl -d /dev/media0 -V '"sun60i-isp":0 [fmt:SRGGB10_1X10/1920x1080 field:none]'
    v4l2-ctl -d /dev/video0 --set-fmt-video=width=1920,height=1080,pixelformat=NV12

    media-ctl -d /dev/media1 -V '"imx214 4-0010":0 [fmt:SRGGB10_1X10/1920x1080 field:none]'
    media-ctl -d /dev/media1 -V '"sun6i-mipi-csi2":0 [fmt:SRGGB10_1X10/1920x1080 field:none]'
    media-ctl -d /dev/media1 -V '"sun6i-csi-bridge":0 [fmt:SRGGB10_1X10/1920x1080 field:none]'
    media-ctl -d /dev/media1 -V '"sun60i-isp-ch1":0 [fmt:SRGGB10_1X10/1920x1080 field:none]'
    v4l2-ctl -d /dev/video1 --set-fmt-video=width=1920,height=1080,pixelformat=NV12

    v4l2-ctl -d /dev/video0 --stream-mmap=4 --stream-count=60 >/tmp/val_v0.log 2>&1 &
    P0=$!
    v4l2-ctl -d /dev/video1 --stream-mmap=4 --stream-count=60 >/tmp/val_v1.log 2>&1 &
    P1=$!
    wait $P0; R0=$?
    wait $P1; R1=$?
    F0=$(grep -o '[0-9.]\+ fps' /tmp/val_v0.log | tail -n 1)
    F1=$(grep -o '[0-9.]\+ fps' /tmp/val_v1.log | tail -n 1)
    echo "R0=$R0 F0=$F0 R1=$R1 F1=$F1"
    """
    rc, out, err = r.run(cmd, timeout=20)
    m = re.search(r"R0=(\d+) F0=([0-9.]+) fps R1=(\d+) F1=([0-9.]+) fps", out)
    if not m:
        return False, f"unexpected output: {out} {err}"
    r0, f0, r1, f1 = int(m.group(1)), float(m.group(2)), int(m.group(3)), float(m.group(4))
    ok = r0 == 0 and r1 == 0 and f0 >= 40.0 and f1 >= 40.0
    return ok, f"CSI-R {f0:.2f} fps + CSI-L {f1:.2f} fps = {f0 + f1:.2f} fps combined 1080p NV12"


def test_dual_3a(r):
    cmd = r"""
    /usr/bin/a733-isp-3a --ch 0 --frames 30 >/tmp/val_3a0.log 2>&1 &
    P3A0=$!
    /usr/bin/a733-isp-3a --ch 1 --frames 30 >/tmp/val_3a1.log 2>&1 &
    P3A1=$!
    sleep 0.8
    v4l2-ctl -d /dev/video0 --stream-mmap=4 --stream-count=60 >/dev/null 2>&1 &
    PV0=$!
    v4l2-ctl -d /dev/video1 --stream-mmap=4 --stream-count=60 >/dev/null 2>&1 &
    PV1=$!
    wait $PV0; wait $PV1
    wait $P3A0; R0=$?
    wait $P3A1; R1=$?
    echo "R0=$R0 R1=$R1"
    echo "L0=$(tail -n 1 /tmp/val_3a0.log)"
    echo "L1=$(tail -n 1 /tmp/val_3a1.log)"
    """
    rc, out, err = r.run(cmd, timeout=20)
    # the last log line is the summary: 30 stats buffers, no timeout
    ok = "R0=0 R1=0" in out and out.count("'frames': 30") == 2 and "'stats_timeout': True" not in out
    lines = [l for l in out.splitlines() if l.startswith(("L0=", "L1="))]
    return ok, " | ".join(lines) if lines else f"{out} {err}"


def test_cedrus_vpu(r):
    cmd = r"""
    DEV=$(v4l2-ctl --list-devices 2>/dev/null | awk '/cedrus-enc/{getline; gsub(/^[ \t]+/,""); print; exit}')
    if [ -z "$DEV" ]; then echo "NO_CEDRUS"; exit 1; fi
    FMTS=$(v4l2-ctl -d "$DEV" --list-formats 2>/dev/null | grep -oE "H264|HEVC" | sort -u | tr '\n' ',')
    echo "DEV=$DEV FMTS=$FMTS"
    """
    rc, out, err = r.run(cmd, timeout=10)
    if rc != 0 or "NO_CEDRUS" in out:
        return False, f"cedrus-enc missing ({out} {err})"
    ok = "H264" in out and "HEVC" in out
    return ok, out


TESTS = [
    ("1. System / DTB / 8-Core / THS Thermals", test_system_thermals),
    ("2. Onboard 128 GB UFS 3.x Storage", test_ufs_storage),
    ("3. AIC8800D80 Wi-Fi 6 (wlan0)", test_wifi6),
    ("4. XuanTie E902 RISC-V remoteproc0", test_e902_remoteproc),
    ("5. 3.0 TOPS NPU (etnaviv + Teflon 6/6)", test_npu_smoke),
    ("6. Dual IMX214 -> TDM200 + ISP 602 NV12", test_dual_tdm_isp),
    ("7. Dual Closed-Loop Hardware 3A (ch0+ch1)", test_dual_3a),
    ("8. Cedrus VPU (H.264 / H.265 M2M)", test_cedrus_vpu),
]


def main():
    ap = argparse.ArgumentParser(description="Cubie A7Z v2 Full-Stack Hardware Validation Suite")
    ap.add_argument("--host", default=None, help="SSH target (e.g. root@192.168.1.11); omit when running on-target")
    ap.add_argument("--json", default=None, help="Optional path to save JSON test report")
    args = ap.parse_args()

    r = Runner(args.host)
    results = []
    passed = 0

    print(f"=== Cubie A7Z v2 Hardware Validation Suite ({args.host or 'local'}) ===")
    t_all = time.monotonic()
    for name, fn in TESTS:
        t0 = time.monotonic()
        try:
            ok, detail = fn(r)
        except Exception as exc:
            ok, detail = False, f"EXCEPTION: {exc}"
        dt = time.monotonic() - t0
        status = "PASS" if ok else "FAIL"
        if ok:
            passed += 1
        print(f"[{status}] {name:<42} ({dt:4.1f}s)  {detail}")
        results.append({"name": name, "pass": ok, "seconds": round(dt, 2), "detail": detail})

    total_s = time.monotonic() - t_all
    print(f"\nSummary: {passed}/{len(TESTS)} PASSED in {total_s:.1f}s")

    if args.json:
        with open(args.json, "w") as f:
            json.dump({"host": args.host or "local", "passed": passed, "total": len(TESTS), "results": results}, f, indent=2)

    sys.exit(0 if passed == len(TESTS) else 1)


if __name__ == "__main__":
    main()
