#!/usr/bin/env python3
"""Strict SSH preflight & hardware/driver validator for Cubie A7Z / A7A / A5E.

Checks board drivers, kernel modules match, V4L2/ISP/Cedrus nodes, Vivante NPU
etnaviv + Teflon libs, installed board test/stream apps, Wi-Fi/Ethernet IPv4,
and thermal zones. Never masks missing drivers or unreachable targets as SKIP/PASS.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import re
import subprocess
import sys
from typing import Any, Callable

Runner = Callable[[str], tuple[int, str, str]]

EXPECTED_BOARD_SIG: dict[str, dict[str, Any]] = {
    "a7z": {
        "model_substr": ("A7Z", "A733"),
        "npu_rev": "9202",
        "apps": (
            "/usr/bin/vision-stream-board",
            "/usr/bin/vision-stream-py",
            "/usr/bin/cam_check",
            "/usr/bin/csi-enc-zerocopy",
            "/usr/bin/npu-smoke-test",
            "/usr/bin/a733-isp-3a",
        ),
        "expect_isp": True,
    },
    "a7a": {
        "model_substr": ("A7A", "A733"),
        "npu_rev": "9202",
        "apps": (
            "/usr/bin/vision-stream-board",
            "/usr/bin/vision-stream-py",
            "/usr/bin/cam_check",
            "/usr/bin/csi-enc-zerocopy",
            "/usr/bin/npu-smoke-test",
            "/usr/bin/a733-isp-3a",
        ),
        "expect_isp": True,
    },
    "a5e": {
        "model_substr": ("A5E", "A527", "T527"),
        "npu_rev": "9003",
        "apps": (
            "/usr/bin/vision-stream-board",
            "/usr/bin/vision-stream-py",
            "/usr/bin/cam_check",
            "/usr/bin/csi-enc-zerocopy",
            "/usr/bin/npu-smoke-test",
        ),
        "expect_isp": False,
    },
}

PROBE_SCRIPT = r"""
echo "===UNAME==="
uname -r 2>/dev/null || true
echo "===MODEL==="
tr -d '\0' < /proc/device-tree/model 2>/dev/null || true
echo ""
echo "===MODULES==="
kver=$(uname -r 2>/dev/null)
[ -d "/lib/modules/$kver" ] && echo "OK:/lib/modules/$kver" || echo "MISSING:/lib/modules/$kver"
echo "===MEDIA==="
ls -1 /dev/media* /dev/video* 2>/dev/null || true
echo "===TOOLS==="
command -v v4l2-ctl media-ctl 2>/dev/null || true
echo "===DRV==="
ls -d /sys/bus/platform/drivers/*csi* /sys/bus/platform/drivers/*isp* /sys/bus/platform/drivers/*cedrus* /sys/bus/platform/drivers/*etnaviv* 2>/dev/null || true
echo "===DRI==="
cat /sys/class/drm/renderD128/device/uevent 2>/dev/null || true
ls -l /dev/dri/renderD128 2>/dev/null || true
echo "===DMESG_NPU==="
dmesg 2>/dev/null | grep -iE 'etnaviv|gc9000|recover hung GPU' | tail -n 30 || true
echo "===LIBS==="
for f in /usr/lib/libteflon.so /usr/lib/libtensorflow-lite.so; do
  [ -e "$f" ] && echo "OK:$f" || echo "MISSING:$f"
done
echo "===APPS==="
for f in /usr/bin/vision-stream-board /usr/bin/vision-stream-py /usr/bin/cam_check /usr/bin/csi-enc-zerocopy /usr/bin/npu-smoke-test /usr/bin/a733-isp-3a; do
  [ -x "$f" ] && echo "OK:$f" || echo "MISSING:$f"
done
echo "===NET==="
ip -4 -o addr show 2>/dev/null || true
echo "===THERMAL==="
for z in /sys/class/thermal/thermal_zone*; do
  [ -d "$z" ] && echo "$(cat "$z/type" 2>/dev/null):$(cat "$z/temp" 2>/dev/null)" || true
done
"""


@dataclass(frozen=True)
class CheckResult:
    name: str
    category: str
    ok: bool
    required: bool
    value: str
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ValidationReport:
    host: str
    board: str
    overall_ok: bool
    checks: list[CheckResult]

    def to_dict(self) -> dict[str, Any]:
        return {
            "host": self.host,
            "board": self.board,
            "overall_ok": self.overall_ok,
            "checks": [c.to_dict() for c in self.checks],
        }


def make_ssh_runner(host: str, user: str = "root", port: int = 22, timeout: int = 8) -> Runner:
    """Create a non-interactive SSH command runner."""

    def run(cmd: str) -> tuple[int, str, str]:
        argv = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            f"ConnectTimeout={timeout}",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-p",
            str(port),
            f"{user}@{host}",
            cmd,
        ]
        try:
            res = subprocess.run(argv, capture_output=True, text=True, timeout=timeout + 5)
            return res.returncode, res.stdout, res.stderr
        except subprocess.TimeoutExpired:
            return 124, "", f"SSH timeout after {timeout + 5}s"
        except OSError as exc:
            return 127, "", str(exc)

    return run


def _parse_sections(raw: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    cur: str | None = None
    for line in raw.splitlines():
        m = re.fullmatch(r"===([A-Z0-9_]+)===", line.strip())
        if m:
            cur = m.group(1)
            sections.setdefault(cur, [])
        elif cur is not None:
            sections[cur].append(line)
    return sections


def validate_board(
    host: str,
    board: str,
    user: str = "root",
    port: int = 22,
    runner: Runner | None = None,
) -> ValidationReport:
    """Run strict board validation checks; returns ValidationReport with zero fake passes."""
    if board not in EXPECTED_BOARD_SIG:
        raise ValueError(f"unknown board profile {board!r}")
    spec = EXPECTED_BOARD_SIG[board]
    run = runner or make_ssh_runner(host=host, user=user, port=port)

    rc, out, err = run(PROBE_SCRIPT)
    checks: list[CheckResult] = []
    if rc != 0 or "===UNAME===" not in out:
        checks.append(
            CheckResult(
                name="ssh_reachable",
                category="connectivity",
                ok=False,
                required=True,
                value=f"rc={rc}",
                detail=err.strip() or "SSH probe failed or shell output truncated",
            )
        )
        return ValidationReport(host=host, board=board, overall_ok=False, checks=checks)

    checks.append(
        CheckResult(
            name="ssh_reachable",
            category="connectivity",
            ok=True,
            required=True,
            value=f"{user}@{host}:{port}",
        )
    )
    sec = _parse_sections(out)

    # 2. Board model
    model_str = " ".join(s.strip() for s in sec.get("MODEL", []) if s.strip())
    model_ok = any(tok.lower() in model_str.lower() for tok in spec["model_substr"])
    checks.append(
        CheckResult(
            name="board_model",
            category="system",
            ok=model_ok,
            required=True,
            value=model_str or "(empty)",
            detail="" if model_ok else f"expected one of {spec['model_substr']}",
        )
    )

    # 3. Kernel modules match uname -r
    kver = " ".join(s.strip() for s in sec.get("UNAME", []) if s.strip())
    mod_lines = [s.strip() for s in sec.get("MODULES", []) if s.strip()]
    mod_ok = any(line.startswith("OK:") for line in mod_lines)
    checks.append(
        CheckResult(
            name="kernel_modules_match",
            category="system",
            ok=mod_ok,
            required=True,
            value=kver or "(unknown)",
            detail="" if mod_ok else "; ".join(mod_lines) or "missing /lib/modules",
        )
    )

    # 4. Camera / media nodes
    media_nodes = [s.strip() for s in sec.get("MEDIA", []) if s.strip()]
    has_media = any(n.startswith("/dev/media") for n in media_nodes)
    has_video = any(n.startswith("/dev/video") for n in media_nodes)
    cam_nodes_ok = has_media and has_video
    checks.append(
        CheckResult(
            name="camera_media_nodes",
            category="camera",
            ok=cam_nodes_ok,
            required=True,
            value=", ".join(media_nodes[:6]) or "none",
            detail="" if cam_nodes_ok else "missing /dev/media* or /dev/video*",
        )
    )

    # 5. Camera / ISP / Cedrus platform drivers
    drv_lines = [s.strip() for s in sec.get("DRV", []) if s.strip()]
    drv_names = " ".join(drv_lines)
    has_csi = "csi" in drv_names
    has_isp = ("sun60i-isp" in drv_names) or (not spec["expect_isp"])
    has_cedrus = ("cedrus" in drv_names) or (not spec["expect_isp"])
    cam_drv_ok = has_csi and has_isp and has_cedrus
    checks.append(
        CheckResult(
            name="camera_isp_drivers",
            category="camera",
            ok=cam_drv_ok,
            required=True,
            value=", ".join(d.rsplit("/", 1)[-1] for d in drv_lines) or "none",
            detail="" if cam_drv_ok else f"csi={has_csi} isp={has_isp} cedrus={has_cedrus}",
        )
    )

    # 6. NPU etnaviv DRM node & revision
    dri_lines = [s.strip() for s in sec.get("DRI", []) if s.strip()]
    dmesg_npu = [s.strip() for s in sec.get("DMESG_NPU", []) if s.strip()]
    dmesg_blob = "\n".join(dmesg_npu)
    has_render = any("renderD128" in line for line in dri_lines)
    is_etnaviv = any("etnaviv" in line for line in dri_lines)
    has_hung = "recover hung gpu" in dmesg_blob.lower()
    rev_match = re.search(r"rev(?:ision)?\s*(?:0x)?([0-9a-fA-F]{4})", dmesg_blob)
    got_rev = rev_match.group(1).lower() if rev_match else ""
    rev_ok = got_rev == spec["npu_rev"]
    npu_ok = has_render and is_etnaviv and rev_ok and not has_hung
    checks.append(
        CheckResult(
            name="npu_etnaviv_node",
            category="npu",
            ok=npu_ok,
            required=True,
            value=f"renderD128={'yes' if has_render else 'no'} rev={got_rev or '?'}",
            detail="" if npu_ok else f"etnaviv={is_etnaviv} expected_rev={spec['npu_rev']} hung={has_hung}",
        )
    )

    # 7. NPU Teflon + TFLite libraries
    lib_lines = [s.strip() for s in sec.get("LIBS", []) if s.strip()]
    missing_libs = [line.split(":", 1)[1] for line in lib_lines if line.startswith("MISSING:")]
    libs_ok = bool(lib_lines) and not missing_libs
    checks.append(
        CheckResult(
            name="npu_teflon_libs",
            category="npu",
            ok=libs_ok,
            required=True,
            value="libteflon.so + libtensorflow-lite.so" if libs_ok else "missing",
            detail=", ".join(missing_libs),
        )
    )

    # 8. Board apps & scripts installed
    app_status = {}
    for line in sec.get("APPS", []):
        if ":" in line:
            st, path = line.strip().split(":", 1)
            app_status[path] = st == "OK"
    missing_apps = [p for p in spec["apps"] if not app_status.get(p, False)]
    apps_ok = not missing_apps
    checks.append(
        CheckResult(
            name="board_apps_installed",
            category="apps",
            ok=apps_ok,
            required=True,
            value=f"{len(spec['apps']) - len(missing_apps)}/{len(spec['apps'])} present",
            detail="" if apps_ok else f"missing: {', '.join(missing_apps)}",
        )
    )

    # 9. Network / Wi-Fi IPv4 up
    net_lines = [s.strip() for s in sec.get("NET", []) if s.strip()]
    non_lo = [l for l in net_lines if not re.match(r"^\d+:\s*lo\b", l) and "inet " in l]
    net_ok = len(non_lo) > 0
    checks.append(
        CheckResult(
            name="network_wifi_up",
            category="network",
            ok=net_ok,
            required=True,
            value="; ".join(l.split()[1] + " " + l.split()[3] for l in non_lo[:3]) if non_lo else "no IPv4",
            detail="" if net_ok else "no active wlan0/eth0 IPv4 address",
        )
    )

    # 10. Thermal zones healthy (< 85 C)
    therm_lines = [s.strip() for s in sec.get("THERMAL", []) if ":" in s]
    temps_c: list[tuple[str, float]] = []
    for line in therm_lines:
        ztype, raw_t = line.split(":", 1)
        try:
            temps_c.append((ztype, int(raw_t.strip()) / 1000.0))
        except ValueError:
            pass
    peak_c = max((t for _, t in temps_c), default=-1.0)
    therm_ok = bool(temps_c) and peak_c < 85.0
    checks.append(
        CheckResult(
            name="thermal_zones_ok",
            category="system",
            ok=therm_ok,
            required=True,
            value=f"peak {peak_c:.1f} C ({len(temps_c)} zones)" if temps_c else "no sensors",
            detail="" if therm_ok else "missing thermal sensors or temp >= 85 C",
        )
    )

    overall_ok = all(c.ok for c in checks if c.required)
    return ValidationReport(host=host, board=board, overall_ok=overall_ok, checks=checks)


def format_report(report: ValidationReport) -> str:
    lines = [
        f"Board Validation: {report.board} @ {report.host} -> {'PASS' if report.overall_ok else 'FAIL'}",
        f"{'Check':24s} {'Verdict':8s} {'Value':36s} Detail",
        "-" * 96,
    ]
    for c in report.checks:
        v = "PASS" if c.ok else "FAIL"
        lines.append(f"{c.name:24s} {v:8s} {c.value[:36]:36s} {c.detail}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Strict SSH validator for Cubie board drivers/apps")
    ap.add_argument("--host", required=True, help="board IP or hostname")
    ap.add_argument("--board", choices=tuple(EXPECTED_BOARD_SIG), default="a7z")
    ap.add_argument("--user", default="root")
    ap.add_argument("--port", type=int, default=22)
    ap.add_argument("--json", default=None, help="optional path to write JSON report")
    args = ap.parse_args(argv)

    report = validate_board(host=args.host, board=args.board, user=args.user, port=args.port)
    print(format_report(report))
    if args.json:
        with open(args.json, "w") as fp:
            json.dump(report.to_dict(), fp, indent=2)
            fp.write("\n")
    return 0 if report.overall_ok else 1


if __name__ == "__main__":
    sys.exit(main())
