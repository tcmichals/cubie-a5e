#!/usr/bin/env python3
"""Host-side camera test bench for Allwinner A733 (Cubie A7A, A7Z) and T527 (Cubie A5E).

Phase 1 of logs/camera-audit-20261208/REPORT.md section 5: make the existing
camera claims measurable. Runs on the development PC and drives the board over
SSH (or a serial console); Python 3 standard library only. The matrix is
testing/camera_matrix.json; the on-board helper is
project-cubie-a5e/board/radxa/cubie_a7a/src/cam_check.c, cross-compiled here
with the Buildroot gcc and pushed to the board unless --board-cam-check names
one already installed.

Stages (--stages, default all):
  preflight   DT model (/proc/device-tree/model) picks the board profile; kernel
              release has /lib/modules; media-ctl -p and --print-dot of every
              /dev/mediaN and v4l2-ctl --list-devices saved to raw/; every camera
              of the profile found BY ENTITY NAME (media device bus info, sensor
              entity regex, sun6i-csi-capture node, enabled links sensor ->
              capture, ISP subdev); a sensor the profile expects but the graph
              lacks fails the run; cam_check present. ISP version: from dmesg if
              the ISP has streamed since boot, else <debugfs>/<dev>.isp/isp_version
              after the first ISP capture (hard check once the ISP has streamed).
  compliance  v4l2-compliance on each capture node and ISP meta node, and -m on
              each camera media device; full output saved; totals parsed. Any
              failed test = FAIL; tool missing (or -m unsupported) = INCOMPLETE.
  capture     per matrix entry: every writable sensor control set back to its
              default (v4l2-compliance leaves IMX214 test_pattern at PN9 and
              other controls changed; the resets are in sensor_ctrl_resets),
              media-ctl -V commands from the matrix (any error
              fails the entry), then cam_check for N frames. FAIL on missing
              frames, sequence gap, duplicate/out-of-order sequence, short
              bytesused, error-flagged or constant frames, frame interval outside
              +-5 % of the median, or fps outside the entry's target tolerance.
  tdm         after each NV12 capture, the dmesg 'TDM chN stop: ... rx_fe=...'
              line (a dev_dbg(): needs CONFIG_DYNAMIC_DEBUG), else the ISP
              debugfs ch<n>/tdm_rx_frames, ch<n>/frame_sequence, tdm/tx_frames
              and tdm/rx_frm_err: rx_fe must be 0, rx_f >= isp_f >= frames
              received and rx_f - isp_f within a small slack. Neither = INCOMPLETE.
  dual        both cameras streaming at once (A7Z): every per-camera check, the
              two streams must overlap in time, and both TDM channels are checked.
  leak        light robustness: STREAMON/STREAMOFF cycles (cam_check -n small);
              each cycle must deliver its frames; CMA the drivers hold before/after
              from /sys/kernel/mm/cma/*/available_pages (CONFIG_CMA_SYSFS). Without
              it the stage is INCOMPLETE: CmaFree also counts movable pages.
  3a          per matrix 'isp3a' item (no colour chart): a733-isp-3a (pushed from
              the repo) runs the test AE + grey-world AWB loop on the ISP channel,
              starting from start_exp_frac of the maximum exposure, while
              cam_check --quality streams the NV12 node. Hard FAIL: tool or capture
              failure, an expected statistics block (--isp-stats, default
              ae,awb,hist0) all zero or stuck, AE statistics not following a 2x
              exposure change, AE not within +-ae_tol_pct of the target for 3
              frames (unless it ended at a range limit: scene too dark/bright),
              last two frames identical (test pattern or frozen input). A black
              scene (AE at the black level at maximum exposure and gain, frames
              live) is INCOMPLETE.
              Measurements only (scene dependent): frames to converge, overshoot,
              R/G and B/G of the AWB statistics and of the last frame (BT.601
              inverse of the Y/U/V means), temporal noise sigma per Y/U/V from the
              last two frames at the final gain, the AWB tap slope (how the AWB
              R/G follows a WB gain change: ~1 after the gains). The sensor
              exposure and gain are restored afterwards.

After every capture the new kernel log lines are scanned for CSI/MIPI/ISP/TDM
errors and kernel warnings; any such line fails the run. The debugfs counters
of the CSI DMA and CSI-2 ports (<debugfs>/<dev>.csi/) and the ISP
(<debugfs>/<dev>.isp/) are read before and after every capture: a rising
error counter fails the run. On a sequence gap, frames_no_buffer of the CSI
device and cam_check's user_hold tell a consumer that held every buffer (the
DMA wrote frames over the last buffer) from a frame the hardware dropped.

Verdicts: PASS, FAIL, INCOMPLETE (nothing failed, but something required did
not run or could not be measured: missing hardware, missing tool, missing TDM
line, blocked board). A missing check is never a PASS.

Not covered yet (later phases, listed as NOT-YET in the report): sensor test
patterns with bit-exact compare (phase 2), ISP per-block function checks
(phase 3; statistics and AE are the 3a stage), DMA-BUF zero-copy proof (phase 4),
encoder PSNR/SSIM (phase 5), soak and stress (phase 6). cam_check checks frame
delivery and that frames are not constant; it does not judge image content,
colour or quality.

The A5E (T527) profile is blocked (owner 2026-12-09: T527 camera/ISP waits for
the v4 remoteproc release); on that board the sweep reports INCOMPLETE.

Output: logs/camera-sweep-<board>-<timestamp>/{report.json,report.md,raw/}.
--baseline FILE fails the run on a regression (an entry that passed now
fails, fps drops by more than --fps-slack percent, compliance failures rise,
or a baseline entry is missing from this run); --save-baseline FILE writes
this run as the new baseline.

Examples:
  testing/camera_sweep.py --host 192.168.1.12                 # A7A or A7Z, everything
  testing/camera_sweep.py --host 192.168.1.12 --stages preflight,compliance
  testing/camera_sweep.py --host 192.168.1.12 --only 'nv12' --frames 100
  testing/camera_sweep.py --host 192.168.1.12 --save-baseline testing/baselines/camera-a7z.json
  testing/camera_sweep.py --host 192.168.1.12 --baseline testing/baselines/camera-a7z.json
  testing/camera_sweep.py --host 192.168.1.12 --dry-run
  testing/camera_sweep.py --host 192.168.1.11 --stages 3a --only csi_r --isp-stats ae   # AE only from frame 0
"""

import argparse
import datetime
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from npu_sweep import SerialTarget, Target, lines_after  # noqa: E402,F401  (shared SSH/serial transport)

DEFAULT_MATRIX = os.path.join(HERE, "camera_matrix.json")
CAM_CHECK_SRC = os.path.join(REPO, "project-cubie-a5e", "board", "radxa", "cubie_a7a", "src", "cam_check.c")
ISP_3A_SRC = os.path.join(REPO, "project-cubie-a5e", "board", "radxa", "cubie_a7a", "rootfs-overlay", "usr", "bin",
                          "a733-isp-3a")
DEFAULT_CROSS_CC = os.path.join(os.path.dirname(REPO), "bld.a7a", "host", "bin", "aarch64-buildroot-linux-gnu-gcc")
REMOTE_DIR = "/tmp/camera-sweep"
ALL_STAGES = ["preflight", "compliance", "capture", "tdm", "dual", "leak", "3a"]
DEFAULT_STAGES = list(ALL_STAGES)

# Kernel log lines that mean the camera path or the kernel misbehaved. The
# 'TDM chN stop:' line is informational (it is parsed by the tdm stage).
DMESG_ERROR_RX = re.compile(
    r"(sun6i-csi|sun6i-mipi-csi2|sun60i-isp|sun55i|\.csi\b|\.isp\b|mipi|dphy|imx214|ov5647|tdm|vb2|videobuf)"
    r".*(error|fail|timed? ?out|overflow|invalid|warn)"
    r"|ISP ch\d+ IRQ error|TDM IRQ error"
    r"|Unable to handle kernel|Internal error: Oops|WARNING: CPU|BUG:",
    re.IGNORECASE)
# Before 2026-12-10 the ISP printed 'Hardware ISP version: 0x...' at probe; it now
# prints 'ISP version 0x... (602.100)' at the first stream start (the register reads 0
# until the CSI enables the CSIC ISP clock gate) and keeps it in <debugfs>/<dev>.isp/isp_version.
ISP_VERSION_RX = re.compile(r"ISP version:? (0x[0-9a-fA-F]+)")
TDM_STOP_RX = re.compile(r"TDM ch(\d+) stop: (.*)$")
KV_RX = re.compile(r"(\w+)=(0x[0-9a-fA-F]+|\d+)")

# debugfs counters of the CSI DMA, CSI-2 ports (<debugfs>/<dev>.csi/) and ISP
# (<debugfs>/<dev>.isp/ch<n>/, tdm/), read before and after every capture.
DEBUGFS_CMD = ("mountpoint -q /sys/kernel/debug || mount -t debugfs debugfs /sys/kernel/debug 2>/dev/null; "
               "cd /sys/kernel/debug 2>/dev/null && for d in *.csi *.isp; do "
               "[ -d \"$d\" ] && grep -r . \"$d\" 2>/dev/null; done; true")
# Values that are not event counters (reset at stream start or constant): kept as read after the run.
DEBUGFS_STATE_RX = re.compile(r"/(isp_version|frame_sequence|tdm_rx_frames|tx_frames|stats_saves|module_bypass1)$")
# Counted but not a hardware error: frames the DMA wrote over a buffer because none was queued.
DEBUGFS_INFO_RX = re.compile(r"/frames_no_buffer$")
COMPLIANCE_TOTAL_RX = re.compile(
    r"(Grand Total|Total) for (.*?): (\d+), Succeeded: (\d+), Failed: (\d+), Warnings: (\d+)")


# ---------------------------------------------------------------------------
# Pure helpers (unit-tested in testing/test_camera_sweep.py)
# ---------------------------------------------------------------------------

def classify_board(dt_model, matrix):
    """Board profile key whose dt_model_regex matches /proc/device-tree/model, or 'unknown'."""
    for key, prof in (matrix.get("boards") or {}).items():
        rx = prof.get("dt_model_regex")
        if rx and dt_model and re.search(rx, dt_model, re.IGNORECASE):
            return key
    return "unknown"


def parse_media_ctl(text):
    """Parse `media-ctl -p` into {'info': {...}, 'entities': [...]}.

    Each entity: {id, name, devnode, pads: {n: {'dir', 'links': [{dir, remote,
    remote_pad, flags}]}}}.
    """
    info, entities, ent, pad = {}, [], None, None
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        m = re.match(r"^(driver|model|serial|bus info|hw revision|driver version)\s{2,}(.*)$", line)
        if m and ent is None:
            info[m.group(1).replace(" ", "_")] = m.group(2).strip()
            continue
        m = re.match(r"^- entity (\d+): (.+?) \(\d+ pads?, \d+ links?.*\)$", line)
        if m:
            ent = {"id": int(m.group(1)), "name": m.group(2), "devnode": None, "pads": {}}
            entities.append(ent)
            pad = None
            continue
        if ent is None:
            continue
        m = re.match(r"^\s*device node name (\S+)", line)
        if m:
            ent["devnode"] = m.group(1)
            continue
        m = re.match(r"^\s*pad(\d+): (\w+)", line)
        if m:
            pad = {"dir": m.group(2).upper(), "links": []}
            ent["pads"][int(m.group(1))] = pad
            continue
        m = re.match(r'^\s*(->|<-) "(.+?)":(\d+) \[([^\]]*)\]', line)
        if m and pad is not None:
            pad["links"].append({"dir": m.group(1), "remote": m.group(2),
                                 "remote_pad": int(m.group(3)), "flags": m.group(4)})
    return {"info": info, "entities": entities}


def find_entity(graph, name=None, regex=None):
    for e in graph.get("entities", []):
        if (name is not None and e["name"] == name) or (regex is not None and re.search(regex, e["name"])):
            return e
    return None


def linked_path(graph, src, dst):
    """True if `dst` is reachable from entity `src` over ENABLED source links."""
    by_name = {e["name"]: e for e in graph.get("entities", [])}
    seen, todo = set(), [src]
    while todo:
        n = todo.pop()
        if n == dst:
            return True
        if n in seen or n not in by_name:
            continue
        seen.add(n)
        for pad in by_name[n]["pads"].values():
            for lk in pad["links"]:
                if lk["dir"] == "->" and "ENABLED" in lk["flags"].upper():
                    todo.append(lk["remote"])
    return False


def resolve_camera(graphs, cam):
    """Locate one profile camera in the parsed media graphs.

    graphs: {"/dev/mediaN": parsed}. Returns a dict with media, video, sensor,
    sensor_subdev, linked, isp_present, meta_nodes, and 'missing' (what is not there).
    """
    out = {"media": None, "video": None, "sensor": None, "sensor_subdev": None,
           "linked": False, "isp_present": False, "meta_nodes": {}, "missing": []}
    media = next((d for d, g in sorted(graphs.items())
                  if g["info"].get("bus_info") == cam["media_bus_info"]), None)
    if not media:
        out["missing"].append(f"media device with bus info {cam['media_bus_info']}")
        return out
    g = graphs[media]
    out["media"] = media
    sensor = find_entity(g, regex=cam["sensor_regex"])
    if sensor:
        out["sensor"], out["sensor_subdev"] = sensor["name"], sensor["devnode"]
    else:
        out["missing"].append(f"sensor entity /{cam['sensor_regex']}/ in {media}")
    cap = find_entity(g, name=cam["capture_entity"])
    if cap and cap["devnode"]:
        out["video"] = cap["devnode"]
    else:
        out["missing"].append(f"capture entity {cam['capture_entity']} in {media}")
    if sensor and cap:
        out["linked"] = linked_path(g, sensor["name"], cap["name"])
    if cam.get("isp_entity"):
        out["isp_present"] = find_entity(g, name=cam["isp_entity"]) is not None
    for name in cam.get("isp_meta_entities", []):
        e = find_entity(g, name=name)
        if e and e["devnode"]:
            out["meta_nodes"][name] = e["devnode"]
    return out


def parse_cam_check(stdout):
    """The JSON object cam_check prints (last line starting with '{'), or None."""
    for line in reversed((stdout or "").splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("tool") == "cam_check":
            return obj
    return None


def evaluate_capture(entry, cc, rc, defaults, check_fps=True):
    """(verdict, problems) for one cam_check run against a matrix entry."""
    if cc is None:
        return "FAIL", [f"no cam_check JSON (exit code {rc})"]
    problems = []
    if cc.get("result") == "error" or rc == 2:
        errs = "; ".join(f"{e.get('stage')}: {e.get('msg')}" for e in cc.get("errors", [])) or "setup error"
        problems.append(f"setup/stream error: {errs}")
    elif rc not in (0, 1):
        problems.append(f"cam_check exit code {rc}")
    want, got = cc.get("frames_requested"), cc.get("frames_received")
    if got != want:
        problems.append(f"{got}/{want} frames")
    seq = cc.get("sequence") or {}
    if seq.get("gaps"):
        fg = seq.get("first_gap") or {}
        problems.append(f"{seq['gaps']} sequence gap(s), {seq.get('missed')} frame(s) missed, "
                        f"first at frame {fg.get('index')} ({fg.get('prev')} -> {fg.get('seq')})")
    if seq.get("dup_or_reorder"):
        problems.append(f"{seq['dup_or_reorder']} duplicate/out-of-order sequence number(s)")
    bu = cc.get("bytesused") or {}
    if bu.get("short"):
        problems.append(f"{bu['short']} short buffer(s), first at frame {bu.get('first_short_index')}")
    if cc.get("error_flag_frames"):
        problems.append(f"{cc['error_flag_frames']} frame(s) flagged V4L2_BUF_FLAG_ERROR")
    if cc.get("constant_frames"):
        problems.append(f"{cc['constant_frames']} constant frame(s), first at frame {cc.get('first_constant_index')}")
    ts = cc.get("timestamps") or {}
    max_out = entry.get("max_interval_outliers", defaults.get("max_interval_outliers", 0))
    if (ts.get("outside_5pct") or 0) > max_out:
        problems.append(f"{ts['outside_5pct']} frame interval(s) outside +-5 % of the median "
                        f"{ts.get('median_us')} us (min {ts.get('min_us')}, max {ts.get('max_us')})")
    target = entry.get("fps_target")
    if check_fps and target and got:
        fps = ts.get("fps")
        tol = entry.get("fps_tolerance_pct", defaults.get("fps_tolerance_pct", 3.0))
        if fps is None:
            problems.append("no fps (fewer than 2 frames)")
        elif abs(fps - target) / target * 100.0 > tol:
            problems.append(f"fps {fps:.3f} outside {target} +-{tol} %")
    return ("FAIL" if problems else "PASS"), problems


def parse_tdm_lines(lines):
    """Every 'TDM chN stop:' line -> {'ch': N, key: int, ..., 'line': text}."""
    out = []
    for ln in lines:
        m = TDM_STOP_RX.search(ln)
        if not m:
            continue
        d = {"ch": int(m.group(1)), "line": ln.strip()}
        for k, v in KV_RX.findall(m.group(2)):
            d[k] = int(v, 16) if v.startswith("0x") else int(v)
        out.append(d)
    return out


def evaluate_tdm(tdm, frames_received, slack):
    """(verdict, problems) for one parsed TDM stop line; None -> INCOMPLETE."""
    if tdm is None:
        return "INCOMPLETE", ["no 'TDM chN stop:' line in dmesg after the capture"]
    p = []
    need = ("rx_fe", "rx_f", "isp_f")
    missing = [k for k in need if k not in tdm]
    if missing:
        return "INCOMPLETE", [f"TDM line without {', '.join(missing)}"]
    if tdm["rx_fe"] != 0:
        p.append(f"rx_fe=0x{tdm['rx_fe']:08x} (TDM RX frame errors)")
    if frames_received is not None and tdm["isp_f"] < frames_received:
        p.append(f"isp_f={tdm['isp_f']} < {frames_received} frames received")
    if tdm["rx_f"] < tdm["isp_f"]:
        p.append(f"rx_f={tdm['rx_f']} < isp_f={tdm['isp_f']}")
    elif tdm["rx_f"] - tdm["isp_f"] > slack:
        p.append(f"rx_f={tdm['rx_f']} - isp_f={tdm['isp_f']} > {slack} (frames lost between TDM RX and ISP)")
    return ("FAIL" if p else "PASS"), p


def parse_debugfs(text):
    """'path:value' lines (grep -r . DIR) -> {path: int}."""
    out = {}
    for ln in (text or "").splitlines():
        path, sep, val = ln.rpartition(":")
        if not sep:
            continue
        try:
            out[path.strip()] = int(val.strip(), 0)
        except ValueError:
            continue
    return out


def debugfs_delta(before, after):
    """{'errors': {path: +n}, 'info': {path: +n}, 'state': {path: value}} between two snapshots.

    errors: hardware error counters that rose (any is a failure); info:
    frames_no_buffer (the consumer held every buffer); state: frame counts
    as read after the run."""
    d = {"errors": {}, "info": {}, "state": {}}
    for k, v in sorted(after.items()):
        if DEBUGFS_STATE_RX.search(k):
            d["state"][k] = v
            continue
        inc = v - before.get(k, 0)
        if inc:
            d["info" if DEBUGFS_INFO_RX.search(k) else "errors"][k] = inc
    return d


def debugfs_problems(dbg, cc):
    """Problems from a debugfs delta: rising error counters, and the cause of a sequence gap."""
    if not dbg or not (dbg["errors"] or dbg["info"] or dbg["state"]):
        return []
    p = [f"debugfs {k} +{v}" for k, v in dbg["errors"].items()]
    seq = (cc or {}).get("sequence") or {}
    if seq.get("gaps"):
        dev = ((cc or {}).get("bus_info") or "").partition(":")[2]
        nb = dbg["info"].get(f"{dev}/frames_no_buffer", 0)
        hold = (cc or {}).get("user_hold") or {}
        if nb:
            p.append(f"gap cause: {dev} frames_no_buffer +{nb} (no buffer queued: the consumer held them; "
                     f"cam_check user_hold max {hold.get('max_us')} us at frame {hold.get('max_index')})")
        else:
            p.append(f"gap cause: not buffer starvation ({dev} frames_no_buffer +0)")
    return p


def isp_version_from_runs(captures, duals, isp3a=None):
    """(ISP streamed?, isp_version from the debugfs after an ISP capture or None).

    An ISP capture is an entry with expect_tdm (NV12 through TDM200 and the ISP)
    that ran (verdict PASS or FAIL, debugfs read), or a 3a run (NV12)."""
    runs = [c for c in captures or [] if c.get("expect_tdm") and c.get("verdict") in ("PASS", "FAIL")]
    runs += [s for d in duals or [] if d.get("verdict") in ("PASS", "FAIL")
             for s in d.get("streams", []) if s.get("expect_tdm")]
    runs += [x for x in isp3a or [] if x.get("verdict") in ("PASS", "FAIL")]
    streamed, value = False, None
    for r in runs:
        st = (r.get("debugfs") or {}).get("state") or {}
        vals = [v for k, v in st.items() if k.endswith(".isp/isp_version")]
        if vals:
            streamed = True
            if vals[0]:
                value = vals[0]
    return streamed, value


def tdm_from_debugfs(dbg, ch):
    """A TDM record like parse_tdm_lines() from the debugfs counters of ISP channel ch, or None."""
    st, er = (dbg or {}).get("state") or {}, (dbg or {}).get("errors") or {}
    rx = [v for k, v in st.items() if k.endswith(f"/ch{ch}/tdm_rx_frames")]
    seq = [v for k, v in st.items() if k.endswith(f"/ch{ch}/frame_sequence")]
    if not rx or not seq:
        return None
    tx = [v for k, v in st.items() if k.endswith("/tdm/tx_frames")]
    fe = sum(v for k, v in er.items() if k.endswith("/tdm/rx_frm_err"))
    return {"ch": ch, "rx_fe": fe, "rx_f": rx[0], "tx_f": tx[0] if tx else None,
            "isp_f": (seq[0] + 1) & 0xffffffff, "line": "debugfs"}


def parse_compliance(text):
    """(total, succeeded, failed, warnings) from the last (Grand) Total line, or None."""
    m = COMPLIANCE_TOTAL_RX.findall(text or "")
    if not m:
        return None
    grand = [x for x in m if x[0] == "Grand Total"]
    t = (grand or m)[-1]
    return tuple(int(x) for x in t[2:])


def evaluate_compliance(text, rc):
    """(verdict, details, totals) for one v4l2-compliance run."""
    tot = parse_compliance(text)
    if tot is None:
        if re.search(r"unrecognized option|invalid option|unknown option", text or "", re.IGNORECASE):
            return "INCOMPLETE", "option not supported by this v4l2-compliance", None
        return "FAIL", f"no totals line (exit code {rc})", None
    total, ok, failed, warn = tot
    det = f"{ok}/{total} succeeded, {failed} failed, {warn} warnings"
    return ("FAIL" if failed else "PASS"), det, {"total": total, "succeeded": ok, "failed": failed, "warnings": warn}


def dmesg_errors(lines):
    return [ln for ln in lines if DMESG_ERROR_RX.search(ln)]


def parse_cma_sysfs_kb(text, page_size):
    """Sum of available_pages over the CMA areas ('path:value' lines of grep -H) in kB, or None.

    /sys/kernel/mm/cma/<area>/available_pages (CONFIG_CMA_SYSFS) counts only the pages
    cma_alloc() has not handed out. CmaFree in /proc/meminfo also drops when movable
    pages (page cache, anonymous memory) are placed in the CMA area, so it does not
    measure what the drivers hold."""
    vals = []
    for ln in (text or "").splitlines():
        path, sep, val = ln.rpartition(":")
        if sep and path.endswith("/available_pages") and val.strip().isdigit():
            vals.append(int(val.strip()))
    if not vals or not page_size:
        return None
    return sum(vals) * page_size // 1024


def parse_cma_free_kb(meminfo):
    m = re.search(r"^CmaFree:\s+(\d+) kB", meminfo or "", re.MULTILINE)
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------------------
# Stage 3a: statistics and a test 3A loop (a733-isp-3a), no colour chart
# ---------------------------------------------------------------------------

def parse_3a_output(text):
    """(start event, per-frame records, summary) from `a733-isp-3a --json` output."""
    start, frames, summary = None, [], None
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        ev = obj.get("event")
        if ev == "start":
            start = obj
        elif ev == "summary":
            summary = obj
        elif "seq" in obj and "ae" in obj:
            frames.append(obj)
    return start, frames, summary


def yuv_to_rgb(y, u, v):
    """BT.601 full range (the ISP output, sun60i_isp_set_fmt) Y'CbCr means -> R'G'B' means."""
    return (y + 1.402 * (v - 128.0),
            y - 0.344136 * (u - 128.0) - 0.714136 * (v - 128.0),
            y + 1.772 * (u - 128.0))


def grey_world_error(r, g, b):
    """(R/G, B/G, max deviation from 1) of channel means; None without green."""
    if not g or g <= 0:
        return None
    rg, bg = r / g, b / g
    return rg, bg, max(abs(rg - 1.0), abs(bg - 1.0))


def ae_convergence(frames, target, tol, hold=3):
    """Index of the first statistics frame (0 = first after start) from which the AE mean
    (8-bit scale) stays within target +-tol for `hold` frames (or to the end), or None;
    plus the largest overshoot after it, in percent of the target."""
    lo, hi = target * (1 - tol), target * (1 + tol)
    vals = [f["ae"]["mean8"] for f in frames]
    for i in range(len(vals)):
        win = vals[i:i + hold]
        if win and all(lo <= v <= hi for v in win):
            over = max(abs(v - target) for v in vals[i:]) / target * 100.0
            return i, over
    return None, None


def ae_limit(start, last, target, tol):
    """'dark' / 'bright' when AE ended at its range limit short of the target, else None."""
    if not start or not last:
        return None
    emin, emax = start.get("exp_range", [None, None])
    gmin, gmax = start.get("gain_range", [None, None])
    m = last["ae"]["mean8"]
    if m < target * (1 - tol) and last["exp"] >= emax and last["gain"] >= gmax:
        return "dark"
    if m > target * (1 + tol) and last["exp"] <= emin + 1 and last["gain"] <= gmin:
        return "bright"
    return None


def awb_tap_slope(frames):
    """How the AWB R/G of the statistics follows a WB R gain change: d log(R/G) / d log(gain).
    About 1: the AWB means are taken after the WB gains; about 0: before. Median over the
    gain changes, None without one."""
    slopes = []
    for i, f in enumerate(frames):
        new = f.get("wb_set")
        if not new:
            continue
        old = f["wb"]
        if not old[0] or abs(math.log(new[0] / old[0])) < 0.02:
            continue
        before = next((x for x in reversed(frames[:i + 1]) if x["wb"] == old and x["awb"].get("wb_settled")
                       and x["awb"].get("r_g")), None)
        after = next((x for x in frames[i + 1:] if x["wb"] == new and x["awb"].get("wb_settled")
                      and x["awb"].get("r_g")), None)
        if before and after:
            slopes.append(math.log(after["awb"]["r_g"] / before["awb"]["r_g"]) / math.log(new[0] / old[0]))
    if not slopes:
        return None
    slopes.sort()
    return round(slopes[len(slopes) // 2], 3)


def evaluate_3a(cfg, start, frames, summary, rc, cc, expect_blocks):
    """(verdict, problems, measurements) of one 3A run.

    Hard failures only for what scene content cannot explain: the tool or the
    capture failed, a statistics block that should run is all zero or stuck, the
    AE statistics do not follow a large exposure change, or AE did not converge
    without reaching a range limit. Grey-world error and noise are measurements."""
    p, inc, m = [], [], {}
    target = cfg.get("target", 50.0)
    tol = cfg.get("ae_tol_pct", 10.0) / 100.0
    if rc != 0:
        p.append(f"a733-isp-3a exit code {rc}" + (" (no statistics buffer for the timeout: ISP stalled or "
                                                    "the stream ended early)" if rc == 3 else ""))
    if not frames:
        p.append("no statistics frames from a733-isp-3a")
        return "FAIL", p, m
    summary = summary or {}
    last = frames[-1]
    first = frames[0]
    m["stats_frames"] = len(frames)
    m["stats_error_frames"] = summary.get("error_frames", sum(1 for f in frames if f.get("err")))
    seqs = [f["seq"] for f in frames]
    m["stats_seq_gaps"] = sum(1 for a, b in zip(seqs, seqs[1:]) if b != a + 1)
    if m["stats_error_frames"] == len(frames):
        p.append("every statistics buffer flagged V4L2_BUF_FLAG_ERROR")

    # stats sanity: non-zero, not stuck, follow the exposure
    ae_nz = sum(1 for f in frames if f["ae"]["nonzero"])
    awb_nz = sum(1 for f in frames if f["awb"]["nonzero"])
    hist_nz = sum(1 for f in frames if f["hist0"]["total"])
    m["nonzero_frames"] = {"ae": ae_nz, "awb": awb_nz, "hist0": hist_nz}
    if "ae" in expect_blocks and not ae_nz:
        p.append("AE statistics all zero")
    if "awb" in expect_blocks and not awb_nz:
        p.append("AWB statistics all zero")
    if "hist0" in expect_blocks and not hist_nz:
        p.append("HIST0 statistics all zero")
    if len(frames) > 2 and summary.get("identical_buffers", 0) >= len(frames) - 1:
        p.append("statistics buffers identical in every frame (stuck)")

    def total(f):
        g = f["gain"]
        return f["exp"] * (512.0 / (512.0 - g)) if g < 512 else float(f["exp"])

    t0, t1 = total(first), total(last)
    m["exposure_ratio"] = round(t1 / t0, 3) if t0 else None
    big = t0 and (t1 / t0 >= 2.0 or t1 / t0 <= 0.5)
    a0, a1 = first["ae"]["raw_mean"], last["ae"]["raw_mean"]
    m["ae_raw_mean_first_last"] = [a0, a1]
    m["awb_g_first_last"] = [first["awb"]["g"], last["awb"]["g"]]
    m["hist0_mean_bin_first_last"] = [first["hist0"]["mean_bin"], last["hist0"]["mean_bin"]]
    q = (cc or {}).get("quality")
    frozen = bool(q) and all(x == 0 for x in q["diff_std"])
    live = bool(q) and q["diff_std"][0] > 0
    if frozen:
        p.append("the last two frames are identical: sensor test pattern or frozen input "
                 "(v4l2-compliance leaves IMX214 test_pattern at PN9)")
    limit = ae_limit(start, last, target, tol)
    black = limit == "dark" and live      # live frames, AE at the black level: scene, not stats
    if len(frames) > 2 and len({f["ae"]["raw_mean"] for f in frames}) == 1 and ae_nz and not black:
        p.append(f"AE statistics constant over {len(frames)} frames (stuck)")
    if big and ae_nz:
        sat = max(a0, a1) >= 4000
        moved = a0 > 0 and a1 > 0 and (math.log(a1 / a0) / math.log(t1 / t0) > 0.3)
        if not moved and not sat and black:
            inc.append(f"scene too dark at the maximum exposure and gain (black or covered lens: AE mean "
                       f"{a0:.1f} -> {a1:.1f}): stats-follow-exposure not checked")
        elif not moved and not sat:
            p.append(f"AE statistics do not follow the exposure (exposure x{t1 / t0:.2f}, "
                     f"AE mean {a0:.1f} -> {a1:.1f})")
        if "awb" in expect_blocks and awb_nz and first["awb"]["g"] == last["awb"]["g"] and first["awb"]["g"] \
                and not black:
            p.append("AWB statistics unchanged after the exposure change (stuck)")
        if ("hist0" in expect_blocks and hist_nz and not black and first["hist0"]["mean_bin"] is not None
                and first["hist0"]["mean_bin"] == last["hist0"]["mean_bin"]):
            p.append("HIST0 unchanged after the exposure change (stuck)")
    elif not big:
        m["exposure_note"] = "exposure changed less than 2x: stats-follow-exposure check not run"

    # AE convergence
    conv, over = ae_convergence(frames, target, tol)
    m["ae"] = {"target": target, "tol_pct": tol * 100, "converged_frame": conv,
               "overshoot_pct": round(over, 1) if over is not None else None,
               "final_mean8": last["ae"]["mean8"], "final_exp": last["exp"], "final_gain": last["gain"],
               "start_exp": first["exp"], "start_gain": first["gain"], "limited": limit}
    if conv is None and limit is None and len(frames) >= 30:
        p.append(f"AE did not converge to {target} +-{tol * 100:.0f} % in {len(frames)} frames "
                 f"(final {last['ae']['mean8']:.1f}, exp {last['exp']}, gain {last['gain']})")
    elif conv is None and limit is None:
        m["ae"]["note"] = f"only {len(frames)} frames: convergence not judged (needs 30)"

    # AWB: grey world on the statistics and on the frame
    m["awb_stats"] = {"r_g": last["awb"].get("r_g"), "b_g": last["awb"].get("b_g"),
                      "used_windows": last["awb"].get("used"), "wb_gains": last["wb"]}
    m["awb_tap_slope"] = awb_tap_slope(frames)
    if q:
        y, u, v = q["yuv_mean_last"]
        r, g, b = yuv_to_rgb(y, u, v)
        ge = grey_world_error(r, g, b)
        ntol = cfg.get("awb_neutral_tol", 0.10)
        m["awb_frame"] = {"yuv_mean": [round(x, 2) for x in (y, u, v)],
                          "rgb_mean": [round(x, 2) for x in (r, g, b)],
                          "r_g": round(ge[0], 4) if ge else None, "b_g": round(ge[1], 4) if ge else None,
                          "error": round(ge[2], 4) if ge else None, "tolerance": ntol,
                          "within_tol": bool(ge and ge[2] <= ntol),
                          "note": "measurement: holds only for a neutral (grey) scene"}
        ds = q["diff_std"]
        m["noise"] = {"diff_std_yuv": ds, "sigma_yuv": [round(x / math.sqrt(2), 3) for x in ds],
                      "diff_mean_yuv": q["diff_mean"], "seq": q.get("noise_seq"),
                      "static_scene": all(abs(x) < 1.0 for x in q["diff_mean"]),
                      "exp": last["exp"], "gain": last["gain"],
                      "again_x": round(512.0 / (512.0 - last["gain"]), 3) if last["gain"] < 512 else None}
    else:
        m["awb_frame"] = None
        m["noise"] = None
        p.append("no cam_check --quality data (frame colour and noise not measured)")
    return ("FAIL" if p else "INCOMPLETE" if inc else "PASS"), p + inc, m


def measurement_deltas(report, baseline):
    """Informational changes of the 3a measurements against a baseline (not regressions)."""
    out = []
    base = {e["name"]: e for e in baseline.get("isp3a", [])}
    for e in report.get("isp3a", []):
        b = base.get(e["name"])
        if not b:
            continue
        cm, bm = e.get("measurements") or {}, b.get("measurements") or {}
        pairs = [("AE frames to converge", (bm.get("ae") or {}).get("converged_frame"),
                  (cm.get("ae") or {}).get("converged_frame")),
                 ("frame grey-world error", (bm.get("awb_frame") or {}).get("error"),
                  (cm.get("awb_frame") or {}).get("error")),
                 ("noise sigma Y", ((bm.get("noise") or {}).get("sigma_yuv") or [None])[0],
                  ((cm.get("noise") or {}).get("sigma_yuv") or [None])[0])]
        for label, old, new in pairs:
            if old != new:
                out.append(f"{e['name']}: {label} {old} -> {new}")
    return out


CTRL_LINE_RX = re.compile(r"^\s*(\w+) 0x[0-9a-fA-F]+ \((\w+)\)\s*:(.*)$")
CTRL_RESET_TYPES = ("int", "bool", "menu", "intmenu", "int64")


def parse_ctrl_list(text):
    """Controls of `v4l2-ctl -l`: [{name, type, min, max, default, value, flags}]."""
    out = []
    for ln in (text or "").splitlines():
        m = CTRL_LINE_RX.match(ln)
        if not m:
            continue
        kv = dict(re.findall(r"(\w+)=(\S+)", m.group(3)))
        c = {"name": m.group(1), "type": m.group(2), "flags": kv.get("flags", "")}
        for k in ("min", "max", "default", "value"):
            if k in kv:
                try:
                    c[k] = int(kv[k], 0)
                except ValueError:
                    pass
        out.append(c)
    return out


def ctrl_resets(ctrls):
    """[(name, value, default)] of the writable controls that are not at their default.

    v4l2-compliance leaves controls changed: every menu control at its last item
    (IMX214 test_pattern = PN9, a static pattern; link_frequency) and integer
    controls through their range (v4l2-test-controls.cpp testSimpleControls)."""
    out = []
    for c in ctrls:
        if c["type"] not in CTRL_RESET_TYPES or "default" not in c or "value" not in c:
            continue
        if any(f in c["flags"] for f in ("read-only", "write-only", "volatile", "inactive")):
            continue
        if c["value"] != c["default"]:
            out.append((c["name"], c["value"], c["default"]))
    return out


def parse_ctrls(text):
    """{'exposure': n, 'analogue_gain': n} from `v4l2-ctl -C exposure -C analogue_gain`."""
    return {k: int(v) for k, v in re.findall(r"^(exposure|analogue_gain): (-?\d+)", text or "", re.MULTILINE)}


def parse_interrupts(text, rx=r"isp|tdm|csi"):
    """{irq description: total count} for /proc/interrupts lines matching rx."""
    out = {}
    for ln in (text or "").splitlines():
        if not re.search(rx, ln, re.IGNORECASE):
            continue
        parts = ln.split()
        if not parts or not parts[0].endswith(":"):
            continue
        counts = []
        for x in parts[1:]:
            if x.isdigit():
                counts.append(int(x))
            else:
                break
        name = parts[0][:-1] + " " + " ".join(parts[1 + len(counts):])
        out[name.strip()] = sum(counts)
    return out


def media_ctl_args(spec, cam, info):
    """Expand one matrix media_ctl string ('-V "{sensor}":0[fmt:...]') into argv parts."""
    flag, _, arg = spec.partition(" ")
    arg = (arg.replace("{sensor}", info.get("sensor") or "")
              .replace("{csi2}", cam.get("csi2_entity", "sun6i-mipi-csi2"))
              .replace("{bridge}", cam.get("bridge_entity", "sun6i-csi-bridge"))
              .replace("{isp}", cam.get("isp_entity", "sun60i-isp")))
    return [flag, arg]


def compare_baseline(report, baseline, fps_slack_pct):
    """Regressions against a saved run. Entries in the baseline that this run
    should have covered (stage ran, not filtered by --only) but did not are
    regressions too."""
    reg = []
    only = re.compile(report["only"]) if report.get("only") else None
    stages = report.get("stages") or []

    def missing(section, stage, key="name"):
        if stage not in stages:
            return
        have = {e[key] for e in report.get(section, [])}
        for e in baseline.get(section, []):
            if e[key] not in have and not (only and not only.search(e[key])):
                reg.append(f"{section} {e[key]}: in the baseline but missing from this run")

    for section, stage in (("captures", "capture"), ("dual", "dual"), ("compliance", "compliance"),
                           ("tdm", "tdm"), ("leak", "leak"), ("isp3a", "3a")):
        missing(section, stage)

    base = {e["name"]: e for e in baseline.get("captures", [])}
    for c in report.get("captures", []):
        b = base.get(c["name"])
        if not b or b.get("verdict") != "PASS":
            continue
        if c["verdict"] != "PASS":
            reg.append(f"capture {c['name']}: was PASS, now {c['verdict']} ({'; '.join(c.get('problems', []))})")
            continue
        bf, cf = b.get("fps"), c.get("fps")
        if bf and cf and cf < bf * (1 - fps_slack_pct / 100.0):
            reg.append(f"capture {c['name']}: fps {bf:.3f} -> {cf:.3f}")
    for section in ("dual", "tdm", "leak", "isp3a"):
        base = {e["name"]: e for e in baseline.get(section, [])}
        for c in report.get(section, []):
            b = base.get(c["name"])
            if b and b.get("verdict") == "PASS" and c["verdict"] == "FAIL":
                reg.append(f"{section} {c['name']}: was PASS, now FAIL")
    base = {e["name"]: e for e in baseline.get("compliance", [])}
    for c in report.get("compliance", []):
        b = base.get(c["name"])
        bt, ct = (b or {}).get("totals"), c.get("totals")
        if bt and ct:
            if ct["failed"] > bt["failed"]:
                reg.append(f"compliance {c['name']}: failed {bt['failed']} -> {ct['failed']}")
            if ct["succeeded"] < bt["succeeded"]:
                reg.append(f"compliance {c['name']}: succeeded {bt['succeeded']} -> {ct['succeeded']}")
        elif b and b.get("verdict") == "PASS" and c["verdict"] == "FAIL":
            reg.append(f"compliance {c['name']}: was PASS, now FAIL")
    return reg


def build_cam_check(cc, out_path, src=CAM_CHECK_SRC):
    """Cross-compile cam_check.c. Returns (ok, message)."""
    if not cc or not shutil.which(cc) and not os.path.exists(cc):
        return False, f"compiler not found: {cc}"
    argv = [cc, "-O2", "-Wall", "-Wextra", "-Werror", "-o", out_path, src]
    p = subprocess.run(argv, capture_output=True, text=True)
    if p.returncode != 0:
        return False, f"{' '.join(argv)} failed:\n{p.stderr[-2000:]}"
    return True, " ".join(argv)


# ---------------------------------------------------------------------------
# Board stages
# ---------------------------------------------------------------------------

class Bench:
    def __init__(self, t, matrix, args, raw_dir, cam_check):
        self.t = t
        self.matrix = matrix
        self.args = args
        self.raw_dir = raw_dir
        self.cam_check = cam_check          # path on the board
        self.tool_3a = None                  # a733-isp-3a path on the board
        self.last_ctrl_resets = []           # sensor controls the last configure() reset
        self.defaults = matrix.get("defaults", {})
        self.dmesg_mark = None
        self.kernel_errors = []
        self.raw = {}                        # preflight raw outputs, written once raw_dir exists

    def save(self, name, text):
        if self.raw_dir:
            with open(os.path.join(self.raw_dir, name), "w") as f:
                f.write(text or "")
        else:
            self.raw[name] = text or ""

    def flush_raw(self):
        for name, text in self.raw.items():
            with open(os.path.join(self.raw_dir, name), "w") as f:
                f.write(text)
        self.raw = {}

    def d(self, key):
        return self.defaults.get(key)

    # kernel log -------------------------------------------------------------
    def dmesg_lines(self):
        _, out, _ = self.t.run("dmesg")
        return out.splitlines()

    def check_dmesg(self, stage):
        """(new lines since the last check, error lines among them)."""
        lines = self.dmesg_lines()
        new = lines_after(lines, self.dmesg_mark)
        self.dmesg_mark = lines[-1] if lines else None
        errs = dmesg_errors(new)
        for e in errs:
            self.kernel_errors.append({"stage": stage, "line": e})
        return new, errs

    def debugfs_snapshot(self):
        _, out, _ = self.t.run(DEBUGFS_CMD)
        return parse_debugfs(out)

    def irq_snapshot(self):
        _, out, _ = self.t.run("cat /proc/interrupts")
        return parse_interrupts(out)

    # preflight --------------------------------------------------------------
    def preflight(self):
        t = self.t
        c, incomplete = {}, []

        def check(name, ok, value, required=True):
            c[name] = {"ok": bool(ok), "value": value, "required": required}

        _, out, _ = t.run("uname -r; cat /proc/device-tree/model 2>/dev/null | tr -d '\\0'; echo")
        lines = out.splitlines() + ["", ""]
        kernel, dt_model = lines[0].strip(), lines[1].strip()
        board = classify_board(dt_model, self.matrix)
        prof = (self.matrix.get("boards") or {}).get(board, {})
        res = {"board": board, "kernel": kernel, "dt_model": dt_model, "profile_status": prof.get("status"),
               "checks": c, "cameras": {}, "incomplete": incomplete, "graphs": {}}
        rc, _, _ = t.run(f"test -d /lib/modules/{shlex.quote(kernel)}") if kernel else (1, "", "")
        check("kernel_modules_dir", rc == 0, f"/lib/modules/{kernel}")
        check("board_profile", bool(prof), dt_model or "no /proc/device-tree/model")

        if prof.get("status") == "blocked":
            res["blocked"] = prof.get("blocked_reason", "blocked")
            for v in c.values():
                v["required"] = False
            res["ok"] = True
            return res

        _, tools, _ = t.run("for x in media-ctl v4l2-ctl v4l2-compliance python3; do "
                            "command -v $x >/dev/null 2>&1 && echo $x; done")
        tools = set(tools.split())
        res["tools"] = sorted(tools)
        check("media_ctl_tool", "media-ctl" in tools, "media-ctl", required=False)
        check("v4l2_compliance_tool", "v4l2-compliance" in tools, "v4l2-compliance", required=False)

        _, mdevs, _ = t.run("ls -1 /dev/media* 2>/dev/null")
        mdevs = [m for m in mdevs.split() if m.startswith("/dev/media")]
        check("media_devices", bool(mdevs) or not prof.get("cameras"), " ".join(mdevs) or "none")
        graphs = {}
        if "media-ctl" in tools:
            for m in mdevs:
                tag = os.path.basename(m)
                _, txt, err = t.run(f"media-ctl -d {m} -p")
                self.save(f"media-ctl-{tag}.txt", txt + ("\n--- stderr ---\n" + err if err else ""))
                _, dot, _ = t.run(f"media-ctl -d {m} --print-dot")
                self.save(f"{tag}.dot", dot)
                graphs[m] = parse_media_ctl(txt)
        elif prof.get("cameras"):
            incomplete.append("preflight: media-ctl not on the board, cameras not resolved")
        if "v4l2-ctl" in tools:
            _, ld, _ = t.run("v4l2-ctl --list-devices")
            self.save("v4l2-ctl-list-devices.txt", ld)
        res["graphs"] = {m: {"bus_info": g["info"].get("bus_info"),
                             "entities": [e["name"] for e in g["entities"]]} for m, g in graphs.items()}

        if "media-ctl" in tools:
            for name, cam in (prof.get("cameras") or {}).items():
                info = resolve_camera(graphs, cam)
                res["cameras"][name] = info
                check(f"{name}_media_device", info["media"], info["media"] or cam["media_bus_info"])
                check(f"{name}_sensor", info["sensor"],
                      info["sensor"] or f"missing /{cam['sensor_regex']}/ (profile expects it)")
                check(f"{name}_capture_node", info["video"], info["video"] or "missing")
                if info["sensor"] and info["video"]:
                    check(f"{name}_linked", info["linked"], "sensor -> capture over enabled links")
                if cam.get("isp_entity"):
                    check(f"{name}_isp_entity", info["isp_present"], cam["isp_entity"])

        # VIDIOC_LOG_STATUS (v4l2-compliance) also prints 'ISP version 0x00000000' before the
        # first stream: only a non-zero value is a real read.
        _, dm, _ = t.run("dmesg | grep -iE 'ISP version:? 0x' | grep -v '0x00000000' | tail -n 1")
        m = ISP_VERSION_RX.search(dm)
        want = prof.get("isp_version")
        if want:
            if m:
                check("isp_version", int(m.group(1), 16) == int(want, 16), f"{m.group(1)} (expect {want}, dmesg)")
            else:
                # The ISP has not streamed since boot: checked after the first ISP capture
                # (finish_isp_version), from <debugfs>/<dev>.isp/isp_version.
                check("isp_version", True, "not read yet (the ISP has not streamed since boot)", required=False)
                res["isp_version_deferred"] = want

        rc, _, _ = t.run(f"test -x {shlex.quote(self.cam_check)}")
        check("cam_check", rc == 0, self.cam_check, required=False)
        res["cam_check_ok"] = rc == 0
        if rc != 0:
            incomplete.append(f"preflight: cam_check not found at {self.cam_check} (capture checks cannot run)")

        _, irq, _ = t.run("grep -iE 'isp|tdm|csi' /proc/interrupts")
        c["camera_irqs"] = {"ok": True, "value": irq.strip(), "required": False}

        all_dm = self.dmesg_lines()
        errs = dmesg_errors(all_dm)
        check("dmesg_clean_at_start", not errs, errs[-5:], required=False)
        self.dmesg_mark = all_dm[-1] if all_dm else None

        res["ok"] = all(v["ok"] for v in c.values() if v["required"])
        return res

    @staticmethod
    def finish_isp_version(pf, captures, duals, isp3a=None):
        """The deferred ISP version check, once an ISP capture ran: a hard check."""
        want = pf.pop("isp_version_deferred", None)
        if not want:
            return
        streamed, value = isp_version_from_runs(captures, duals, isp3a)
        c = pf["checks"]
        if not streamed:
            c["isp_version"] = {"ok": False, "required": False,
                                "value": "not read: no ISP capture ran and no version line in dmesg"}
            pf["incomplete"].append("preflight: ISP version not checked (no ISP capture ran)")
            return
        ok = value is not None and value == int(want, 16)
        c["isp_version"] = {"ok": ok, "required": True,
                            "value": f"{'0x%08x' % value if value is not None else 'reads 0'} "
                                     f"(expect {want}, debugfs after the first ISP capture)"}
        pf["ok"] = all(v["ok"] for v in c.values() if v["required"])

    # compliance -------------------------------------------------------------
    def compliance(self, pf):
        out = []
        prof = self.matrix["boards"].get(pf["board"], {})
        if "v4l2-compliance" not in pf.get("tools", []):
            out.append({"name": "v4l2-compliance", "verdict": "INCOMPLETE",
                        "details": "v4l2-compliance not on the board", "totals": None})
            return out
        medias = []
        for cam_name, cam in (prof.get("cameras") or {}).items():
            info = pf["cameras"].get(cam_name) or {}
            nodes = []
            if info.get("video"):
                nodes.append((f"{cam_name}:{cam['capture_entity']}", info["video"]))
            for ent, node in sorted((info.get("meta_nodes") or {}).items()):
                nodes.append((f"{cam_name}:{ent}", node))
            if not info.get("video"):
                out.append({"name": f"{cam_name}:{cam['capture_entity']}", "verdict": "INCOMPLETE",
                            "details": "capture node not resolved", "totals": None})
            for name, node in nodes:
                stream = " -s 10" if self.args.compliance_stream else ""
                rc, txt, err = self.t.run(f"v4l2-compliance -d {node}{stream} 2>&1", timeout=600)
                self.save(f"compliance-{name.replace(':', '-')}.txt", txt + err)
                verdict, det, tot = evaluate_compliance(txt + err, rc)
                out.append({"name": name, "node": node, "verdict": verdict, "details": det, "totals": tot})
                print(f"  {name:34s} {node:12s} {verdict} {det}")
            if info.get("media") and info["media"] not in medias:
                medias.append(info["media"])
        for m in medias:
            rc, txt, err = self.t.run(f"v4l2-compliance -m {m} 2>&1", timeout=900)
            tag = os.path.basename(m)
            self.save(f"compliance-m-{tag}.txt", txt + err)
            verdict, det, tot = evaluate_compliance(txt + err, rc)
            out.append({"name": f"media:{self.graph_bus(pf, m)}", "node": m, "verdict": verdict,
                        "details": det, "totals": tot})
            print(f"  -m {m:31s} {verdict} {det}")
        self.check_dmesg("compliance")
        return out

    @staticmethod
    def graph_bus(pf, media):
        return (pf.get("graphs", {}).get(media) or {}).get("bus_info") or media

    # capture ----------------------------------------------------------------
    def cam_check_cmd(self, info, entry, frames, dump=None, quality=False):
        b = entry.get("buffers", self.d("buffers") or 4)
        tmo = entry.get("timeout_ms", self.d("timeout_ms") or 2000)
        skip = entry.get("skip_intervals", self.d("skip_intervals") or 0)
        cmd = (f"{shlex.quote(self.cam_check)} -d {info['video']} -f {shlex.quote(entry['fourcc'])} "
               f"-w {entry['width']} -h {entry['height']} -n {frames} -b {b} -t {tmo} --skip {skip}")
        if quality:
            cmd += " --quality"
        if dump:
            cmd += f" -o {shlex.quote(dump)}"
            if self.args.dump_every:
                cmd += f" --dump-every {self.args.dump_every}"
        return cmd

    def reset_sensor_ctrls(self, subdev):
        """Set every writable sensor control back to its default; [(name, old, default)].

        Two passes: the exposure range (and default) follows vertical_blanking."""
        changed = []
        for _ in range(2):
            _, txt, _ = self.t.run(f"v4l2-ctl -d {shlex.quote(subdev)} -l")
            todo = ctrl_resets(parse_ctrl_list(txt))
            if not todo:
                break
            changed += [x for x in todo if x[0] not in {c[0] for c in changed}]
            self.t.run(f"v4l2-ctl -d {shlex.quote(subdev)} -c " + ",".join(f"{n}={d}" for n, _, d in todo))
        return changed

    def configure(self, entry, cam, info):
        """Reset the sensor controls, run the entry's media-ctl commands; returns (problems, log)."""
        problems = []
        log = []
        self.last_ctrl_resets = []
        if info.get("sensor_subdev"):
            self.last_ctrl_resets = self.reset_sensor_ctrls(info["sensor_subdev"])
            if self.last_ctrl_resets:
                log.append("sensor controls reset to default: " + ", ".join(
                    f"{n} {v} -> {d}" for n, v, d in self.last_ctrl_resets))
        for spec in entry.get("media_ctl", []):
            argv = media_ctl_args(spec, cam, info)
            cmd = f"media-ctl -d {info['media']} " + " ".join(shlex.quote(a) for a in argv)
            rc, o, e = self.t.run(cmd)
            log.append(f"$ {cmd}\nrc={rc}\n{o}{e}")
            if rc != 0:
                problems.append(f"media-ctl failed (rc {rc}): {argv[1]}: {e.strip()[-200:]}")
        return problems, "\n".join(log)

    def frames_for(self, entry):
        return self.args.frames or entry.get("frames") or self.d("frames") or 300

    def entry_setup(self, entry, pf):
        """(cam profile, resolved info, reason-if-not-runnable)."""
        prof = self.matrix["boards"].get(pf["board"], {})
        cam = (prof.get("cameras") or {}).get(entry.get("camera"))
        info = pf["cameras"].get(entry.get("camera"))
        if not cam:
            return None, None, f"camera {entry.get('camera')} not in the {pf['board']} profile"
        if not info or not info.get("video") or not info.get("media"):
            return cam, info, f"camera {entry.get('camera')} not resolved in preflight"
        if not info.get("sensor"):
            return cam, info, f"sensor for {entry.get('camera')} missing"
        if not pf.get("cam_check_ok"):
            return cam, info, f"cam_check not on the board ({self.cam_check})"
        return cam, info, None

    def capture(self, entries, pf):
        out = []
        for entry in entries:
            name = entry["name"]
            cam, info, why = self.entry_setup(entry, pf)
            rec = {"name": name, "camera": entry.get("camera"), "fourcc": entry.get("fourcc"),
                   "width": entry.get("width"), "height": entry.get("height"),
                   "fps_target": entry.get("fps_target"), "expect_tdm": bool(entry.get("expect_tdm")),
                   "isp_channel": (cam or {}).get("isp_channel")}
            if why:
                rec.update(verdict="INCOMPLETE", problems=[why])
                out.append(rec)
                print(f"  {name:36s} INCOMPLETE {why}")
                continue
            frames = self.frames_for(entry)
            problems, log = self.configure(entry, cam, info)
            irq0 = self.irq_snapshot()
            dbg0 = self.debugfs_snapshot()
            cc, rc = None, None
            if not problems:
                dump = f"{REMOTE_DIR}/dump-{name}" if self.args.dump else None
                cmd = self.cam_check_cmd(info, entry, frames, dump)
                rc, so, se = self.t.run(cmd, timeout=max(60, int(frames * 0.2) + 30))
                log += f"\n$ {cmd}\nrc={rc}\n--- stdout ---\n{so}\n--- stderr ---\n{se}"
                cc = parse_cam_check(so)
                _, p2 = evaluate_capture(entry, cc, rc, self.defaults)
                problems += p2
            irq1 = self.irq_snapshot()
            dbg = debugfs_delta(dbg0, self.debugfs_snapshot())
            problems += debugfs_problems(dbg, cc)
            new, errs = self.check_dmesg(f"capture {name}")
            if errs:
                problems.append(f"kernel: {errs[0]}")
            self.save(f"capture-{name}.log", log + "\n--- debugfs ---\n" + json.dumps(dbg, indent=1)
                      + "\n--- new dmesg ---\n" + "\n".join(new))
            if cc is not None:
                self.save(f"capture-{name}.json", json.dumps(cc, indent=2))
            ts = (cc or {}).get("timestamps") or {}
            rec.update(verdict="FAIL" if problems else "PASS", problems=problems, frames_requested=frames,
                       frames_received=(cc or {}).get("frames_received"), fps=ts.get("fps"),
                       interval_us={k: ts.get(k) for k in ("mean_us", "min_us", "max_us", "median_us", "p95_us")},
                       interval_outliers=ts.get("outside_5pct"), sequence=(cc or {}).get("sequence"),
                       short=((cc or {}).get("bytesused") or {}).get("short"),
                       constant_frames=(cc or {}).get("constant_frames"),
                       plane_mean_first=(cc or {}).get("plane_mean_first"),
                       plane_mean_last=(cc or {}).get("plane_mean_last"),
                       user_hold=(cc or {}).get("user_hold"), debugfs=dbg,
                       sensor_ctrl_resets=self.last_ctrl_resets,
                       exit_code=rc, tdm_lines=[x["line"] for x in parse_tdm_lines(new)],
                       irq_delta={k: irq1.get(k, 0) - irq0.get(k, 0) for k in irq1})
            fps = rec["fps"]
            print(f"  {name:36s} {rec['verdict']:5s} fps {fps if fps is None else f'{fps:.2f}'} "
                  f"frames {rec['frames_received']}/{frames} {'; '.join(problems)}")
            out.append(rec)
        return out

    # tdm --------------------------------------------------------------------
    def tdm(self, captures, duals):
        out = []
        slack = self.d("tdm_rx_isp_slack") or 2
        items = [(c["name"], c) for c in captures]
        for dl in duals:
            items += [(f"{dl['name']}:{s['name']}", s) for s in dl.get("streams", [])]
        for name, c in items:
            if not c.get("expect_tdm"):
                continue
            if c.get("frames_received") is None:
                out.append({"name": name, "channel": c.get("isp_channel"), "verdict": "INCOMPLETE",
                            "details": ["capture did not run"]})
                continue
            lines = [d for d in parse_tdm_lines(c.get("tdm_lines", [])) if d["ch"] == c.get("isp_channel")]
            tdm = lines[-1] if lines else tdm_from_debugfs(c.get("debugfs"), c.get("isp_channel"))
            verdict, p = evaluate_tdm(tdm, c.get("frames_received"), slack)
            out.append({"name": name, "channel": c.get("isp_channel"), "verdict": verdict, "details": p,
                        "values": {k: v for k, v in (tdm or {}).items() if k != "line"}})
            print(f"  {name:44s} {verdict} {'; '.join(p)}")
        return out

    # dual -------------------------------------------------------------------
    def dual(self, duals, by_name, pf):
        out = []
        for dl in duals:
            entries = [by_name.get(n) for n in dl["entries"]]
            rec = {"name": dl["name"], "streams": []}
            if any(e is None for e in entries):
                rec.update(verdict="INCOMPLETE", problems=["dual entry names a capture that is not in the matrix"])
                out.append(rec)
                continue
            setups = [self.entry_setup(e, pf) for e in entries]
            why = [s[2] for s in setups if s[2]]
            if why:
                rec.update(verdict="INCOMPLETE", problems=why)
                out.append(rec)
                print(f"  {dl['name']:36s} INCOMPLETE {'; '.join(why)}")
                continue
            frames = self.args.frames or dl.get("frames") or self.d("frames") or 300
            problems, log = [], ""
            for e, (cam, info, _) in zip(entries, setups):
                p, lg = self.configure(e, cam, info)
                problems += p
                log += lg + "\n"
            if not problems:
                parts = [f"rm -f {REMOTE_DIR}/dual*.json {REMOTE_DIR}/dual*.rc;"]
                for i, (e, (cam, info, _)) in enumerate(zip(entries, setups)):
                    base = f"{REMOTE_DIR}/dual{i}"
                    parts.append(f"( {self.cam_check_cmd(info, e, frames)} > {base}.json 2> {base}.err; "
                                 f"echo $? > {base}.rc ) &")
                cmd = " ".join(parts) + " wait"
                dbg0 = self.debugfs_snapshot()
                rc, so, se = self.t.run(cmd, timeout=max(60, int(frames * 0.2) + 30))
                dbg = debugfs_delta(dbg0, self.debugfs_snapshot())
                log += "--- debugfs ---\n" + json.dumps(dbg, indent=1) + "\n"
                problems += [x for x in debugfs_problems(dbg, None)]
                log += f"$ {cmd}\nrc={rc}\n{so}{se}\n"
                spans = []
                for i, (e, (cam, info, _)) in enumerate(zip(entries, setups)):
                    base = f"{REMOTE_DIR}/dual{i}"
                    _, js, _ = self.t.run(f"cat {base}.json; echo; echo RC=$(cat {base}.rc)")
                    m = re.search(r"RC=(\d+)", js)
                    src = int(m.group(1)) if m else None
                    cc = parse_cam_check(js)
                    v, p = evaluate_capture(e, cc, src, self.defaults)
                    p += [x for x in debugfs_problems(dbg, cc) if x.startswith("gap cause")]
                    ts = (cc or {}).get("timestamps") or {}
                    if ts.get("first_us") is not None:
                        spans.append((ts["first_us"], ts["last_us"]))
                    self.save(f"dual-{dl['name']}-{e['name']}.json", json.dumps(cc, indent=2))
                    rec["streams"].append({"name": e["name"], "camera": e.get("camera"), "verdict": v,
                                           "problems": p, "fps": ts.get("fps"),
                                           "frames_received": (cc or {}).get("frames_received"),
                                           "expect_tdm": bool(e.get("expect_tdm")),
                                           "isp_channel": cam.get("isp_channel"),
                                           "user_hold": (cc or {}).get("user_hold"), "debugfs": dbg})
                    problems += [f"{e['name']}: {x}" for x in p]
                if len(spans) == len(entries) and spans:
                    if max(s[0] for s in spans) >= min(s[1] for s in spans):
                        problems.append("streams did not overlap in time (not simultaneous)")
                elif not problems:
                    problems.append("no timestamps from one of the streams")
            new, errs = self.check_dmesg(f"dual {dl['name']}")
            if errs:
                problems.append(f"kernel: {errs[0]}")
            for s in rec["streams"]:
                s["tdm_lines"] = [x["line"] for x in parse_tdm_lines(new)]
            self.save(f"dual-{dl['name']}.log", log + "\n--- new dmesg ---\n" + "\n".join(new))
            rec.update(verdict="FAIL" if problems else "PASS", problems=problems, frames=frames)
            print(f"  {dl['name']:36s} {rec['verdict']} {'; '.join(problems)}")
            out.append(rec)
        return out

    # leak -------------------------------------------------------------------
    def cma_free(self):
        _, out, _ = self.t.run("grep -E '^CmaFree' /proc/meminfo")
        return parse_cma_free_kb(out)

    def cma_available(self):
        """kB of CMA not allocated by cma_alloc() (CONFIG_CMA_SYSFS), or None."""
        # busybox has no getconf: the page size is CmaTotal / sum(total_pages)
        _, out, _ = self.t.run("grep -E '^CmaTotal' /proc/meminfo; "
                               "grep -H . /sys/kernel/mm/cma/*/total_pages "
                               "/sys/kernel/mm/cma/*/available_pages 2>/dev/null")
        m = re.search(r"^CmaTotal:\s+(\d+) kB", out, re.MULTILINE)
        totals = [int(v) for p_, _, v in (ln.rpartition(":") for ln in out.splitlines())
                  if p_.endswith("/total_pages") and v.strip().isdigit()]
        page = (int(m.group(1)) * 1024 // sum(totals)) if m and sum(totals) else None
        return parse_cma_sysfs_kb(out, page)

    def leak(self, leaks, by_name, pf):
        out = []
        for lk in leaks:
            entry = by_name.get(lk["entry"])
            name = f"leak:{lk['entry']}"
            if entry is None:
                out.append({"name": name, "verdict": "INCOMPLETE", "details": ["entry not in the matrix"]})
                continue
            cam, info, why = self.entry_setup(entry, pf)
            if why:
                out.append({"name": name, "verdict": "INCOMPLETE", "details": [why]})
                continue
            cycles = self.args.leak_cycles or lk.get("cycles", 20)
            frames = lk.get("frames", 5)
            problems, log = self.configure(entry, cam, info)
            before = self.cma_free()
            avail0 = self.cma_available()
            fails = []
            if not problems:
                for i in range(cycles):
                    cmd = self.cam_check_cmd(info, entry, frames)
                    rc, so, _ = self.t.run(cmd, timeout=60)
                    cc = parse_cam_check(so)
                    if (cc is None or cc.get("result") == "error" or cc.get("frames_received") != frames
                            or (cc.get("sequence") or {}).get("gaps")):
                        errs = "; ".join(e.get("msg", "") for e in (cc or {}).get("errors", []))
                        fails.append(f"cycle {i}: rc {rc}, frames {(cc or {}).get('frames_received')}/{frames} {errs}".rstrip())
                        break
            after = self.cma_free()
            avail1 = self.cma_available()
            new, errs = self.check_dmesg(f"leak {lk['entry']}")
            details = problems + fails
            if errs:
                details.append(f"kernel: {errs[0]}")
            slack = self.args.leak_slack_kb
            verdict = "FAIL" if details else "PASS"
            if avail0 is not None and avail1 is not None:
                if avail0 - avail1 > slack:
                    verdict = "FAIL"
                    details.append(f"CMA allocated by drivers rose {avail0 - avail1} kB "
                                   f"(cma available_pages {avail0} -> {avail1} kB, more than {slack} kB)")
            else:
                # CmaFree also moves with page cache and anonymous pages placed in the CMA
                # area (2026-12-10 A7Z: +1636 kB over 20 NV12 cycles, -15212 kB over 20
                # RAW10 cycles, then +8172 kB at idle with no camera open): not a leak measure.
                if verdict == "PASS":
                    verdict = "INCOMPLETE"
                details.append("driver CMA use not measured: /sys/kernel/mm/cma/*/available_pages missing "
                               "(CONFIG_CMA_SYSFS); CmaFree also counts movable pages in the CMA area")
                if before is not None and after is not None and before - after > slack:
                    details.append(f"CmaFree {before} -> {after} kB (not attributable to a driver)")
            self.save(f"{name.replace(':', '-')}.log", log + "\n" + "\n".join(details))
            out.append({"name": name, "cycles": cycles, "frames": frames, "cma_free_before_kb": before,
                        "cma_free_after_kb": after, "cma_available_before_kb": avail0,
                        "cma_available_after_kb": avail1, "verdict": verdict, "details": details})
            print(f"  {name:36s} {verdict} {'; '.join(details)}")
        return out


    # 3a ---------------------------------------------------------------------
    def isp3a(self, items, by_name, pf):
        """Statistics sanity, AE convergence, grey-world error and temporal noise per item.

        a733-isp-3a runs on the board (pushed from the repo) on the ISP channel of the
        capture entry; once its queues stream, cam_check --quality streams the capture
        node. The sensor exposure and gain are restored afterwards."""
        out = []
        for it in items:
            name = it["name"]
            entry = by_name.get(it["entry"])
            rec = {"name": name, "entry": it["entry"]}
            if entry is None:
                rec.update(verdict="INCOMPLETE", problems=["entry not in the matrix"])
                out.append(rec)
                continue
            cam, info, why = self.entry_setup(entry, pf)
            if not why and "python3" not in pf.get("tools", []):
                why = "python3 not on the board (a733-isp-3a)"
            if not why and not self.tool_3a:
                why = "a733-isp-3a not available on the board"
            if not why and not info.get("sensor_subdev"):
                why = "sensor subdev node not resolved"
            if why:
                rec.update(verdict="INCOMPLETE", problems=[why])
                out.append(rec)
                print(f"  {name:36s} INCOMPLETE {why}")
                continue
            frames = self.args.frames_3a or it.get("frames", 150)
            tool_frames = max(10, frames - 20)
            stats = self.args.isp_stats
            expect = [x for x in (stats or it.get("expect_stats", "ae,awb,hist0")).split(",") if x]
            rec.update(camera=entry.get("camera"), isp_channel=cam.get("isp_channel"), frames=frames,
                       stats_requested=stats, expect_stats=expect)
            problems, log = self.configure(entry, cam, info)
            rec["sensor_ctrl_resets"] = self.last_ctrl_resets
            subdev = shlex.quote(info["sensor_subdev"])
            _, ctl0, _ = self.t.run(f"v4l2-ctl -d {subdev} -C exposure -C analogue_gain")
            ctrls = parse_ctrls(ctl0)
            dbg0 = self.debugfs_snapshot()
            rc3, cc, ccrc = None, None, None
            text3 = ""
            if not problems:
                R = REMOTE_DIR
                tool = (f"python3 {shlex.quote(self.tool_3a)} --ch {cam.get('isp_channel', 0)} --json "
                        f"--frames {tool_frames} --ready-file {R}/3a.ready --target {it.get('target', 50)} "
                        f"--start-exp-frac {it.get('start_exp_frac', 0.0625)} --start-gain 0")
                if stats:
                    tool += f" --stats {shlex.quote(stats)}"
                cmd = (f"rm -f {R}/3a.ready {R}/3a.json {R}/3a.err {R}/3a.rc; "
                       f"( {tool} > {R}/3a.json 2> {R}/3a.err; echo $? > {R}/3a.rc ) & "
                       f"i=0; while [ ! -e {R}/3a.ready ] && [ ! -e {R}/3a.rc ] && [ $i -lt 15 ]; do "
                       f"sleep 1; i=$((i+1)); done; "
                       f"if [ -e {R}/3a.ready ]; then echo '=== CC ==='; "
                       f"{self.cam_check_cmd(info, entry, frames, quality=True)}; echo \"=== CCRC $? ===\"; "
                       f"else echo '=== NOREADY ==='; fi; wait; "
                       f"echo '=== 3A ==='; cat {R}/3a.json; echo \"=== 3ARC $(cat {R}/3a.rc 2>/dev/null) ===\"; "
                       f"echo '=== 3AERR ==='; tail -n 30 {R}/3a.err")
                rc, so, se = self.t.run(cmd, timeout=max(90, int(frames * 0.2) + 60))
                log += f"\n$ {cmd}\nrc={rc}\n--- stdout ---\n{so}\n--- stderr ---\n{se}"
                if "=== NOREADY ===" in so:
                    problems.append("a733-isp-3a did not get ready (see the 3AERR part of the log)")
                cc_part = so.split("=== CC ===", 1)[1].split("=== CCRC", 1)[0] if "=== CC ===" in so else ""
                cc = parse_cam_check(cc_part)
                m = re.search(r"=== CCRC (\d+) ===", so)
                ccrc = int(m.group(1)) if m else None
                text3 = so.split("=== 3A ===", 1)[1].split("=== 3ARC", 1)[0] if "=== 3A ===" in so else ""
                m = re.search(r"=== 3ARC (\d+) ===", so)
                rc3 = int(m.group(1)) if m else None
                if "=== CC ===" in so:
                    _, p2 = evaluate_capture(entry, cc, ccrc, self.defaults, check_fps=False)
                    problems += [f"capture: {x}" for x in p2]
            if ctrls:
                self.t.run(f"v4l2-ctl -d {subdev} -c " + ",".join(f"{k}={v}" for k, v in ctrls.items()))
            dbg = debugfs_delta(dbg0, self.debugfs_snapshot())
            problems += debugfs_problems(dbg, cc)
            new, errs = self.check_dmesg(f"3a {name}")
            if errs:
                problems.append(f"kernel: {errs[0]}")
            start, recs, summary = parse_3a_output(text3)
            meas = {}
            if rc3 is not None or recs:
                v3, p3, meas = evaluate_3a(it, start, recs, summary, rc3, cc, expect)
                verdict = "FAIL" if problems else v3
                problems += p3
            else:
                verdict = "FAIL"
                problems.append("no a733-isp-3a output")
            ch = cam.get("isp_channel")
            st = dbg.get("state") or {}
            meas["debugfs"] = {k.rsplit("/", 1)[-1]: v for k, v in st.items()
                               if k.endswith((f"/ch{ch}/stats_saves", f"/ch{ch}/module_bypass1"))}
            self.save(f"3a-{name}.log", log + "\n--- debugfs ---\n" + json.dumps(dbg, indent=1)
                      + "\n--- new dmesg ---\n" + "\n".join(new))
            self.save(f"3a-{name}.jsonl", text3)
            rec.update(verdict=verdict, problems=problems, measurements=meas,
                       tool_exit_code=rc3, cam_check_exit_code=ccrc, restored_ctrls=ctrls,
                       frames_received=(cc or {}).get("frames_received"), debugfs=dbg)
            ae = meas.get("ae") or {}
            awbf = meas.get("awb_frame") or {}
            nz = meas.get("noise") or {}
            print(f"  {name:36s} {rec['verdict']:5s} AE conv {ae.get('converged_frame')} "
                  f"(final {ae.get('final_mean8')}, limit {ae.get('limited')}) grey-world err {awbf.get('error')} "
                  f"noise Y {(nz.get('sigma_yuv') or [None])[0]} {'; '.join(problems)}")
            out.append(rec)
        return out


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def incomplete_reasons(report):
    """Things that keep a run from counting as a full pass (not failures)."""
    r = []
    pf = report.get("preflight") or {}
    if pf.get("blocked"):
        r.append(f"board {pf.get('board')}: blocked ({pf['blocked']})")
    r += pf.get("incomplete", [])
    for section in ("compliance", "captures", "tdm", "dual", "leak", "isp3a"):
        for e in report.get(section, []):
            if e.get("verdict") == "INCOMPLETE":
                det = e.get("details", e.get("problems", ""))
                det = "; ".join(det) if isinstance(det, list) else det
                r.append(f"{section} {e['name']}: {det}")
    r += report.get("stage_notes", [])
    return r


def overall(report):
    """PASS, FAIL, or INCOMPLETE (nothing failed, but something required did not run)."""
    pf = report.get("preflight") or {}
    failed = not pf.get("ok", False)
    for section in ("compliance", "captures", "tdm", "dual", "leak", "isp3a"):
        failed |= any(e.get("verdict") == "FAIL" for e in report.get(section, []))
    failed |= bool(report.get("kernel_errors"))
    failed |= bool(report.get("regressions"))
    if failed:
        return "FAIL"
    return "INCOMPLETE" if incomplete_reasons(report) else "PASS"


def _fmt(v, nd=2):
    return f"{v:.{nd}f}" if isinstance(v, (int, float)) else "-"


def write_markdown(report, path):
    pf = report.get("preflight") or {}
    L = [f"# Camera sweep: {pf.get('board')} ({pf.get('dt_model')})", "",
         f"- Date: {report['date']}",
         f"- Kernel: `{pf.get('kernel')}`",
         f"- Stages: {', '.join(report.get('stages', []))}",
         f"- cam_check: `{report.get('cam_check')}`",
         f"- **Overall: {report['overall']}**", ""]
    if pf.get("blocked"):
        L += [f"Board profile blocked: {pf['blocked']}", ""]
    if pf.get("checks"):
        L += ["## Preflight", "", "| Check | OK | Value |", "| --- | --- | --- |"]
        for k, v in pf["checks"].items():
            mark = "yes" if v["ok"] else ("**NO**" if v["required"] else "no (info)")
            L.append(f"| {k} | {mark} | `{str(v['value'])[:120]}` |")
        L.append("")
    if pf.get("cameras"):
        L += ["## Cameras (found by entity name)", "",
              "| Camera | Media | Sensor | Sensor subdev | Capture node | Linked | ISP | Missing |",
              "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for n, i in pf["cameras"].items():
            L.append(f"| {n} | {i.get('media')} | {i.get('sensor')} | {i.get('sensor_subdev')} | {i.get('video')} | "
                     f"{i.get('linked')} | {i.get('isp_present')} | {'; '.join(i.get('missing', []))} |")
        L.append("")
    if report.get("compliance"):
        L += ["## v4l2-compliance", "", "| Node | Device | Verdict | Details |", "| --- | --- | --- | --- |"]
        for c in report["compliance"]:
            L.append(f"| {c['name']} | {c.get('node', '-')} | {c['verdict']} | {c['details']} |")
        L.append("")
    if report.get("captures"):
        L += ["## Captures", "",
              "| Entry | Fourcc | Frames | fps (target) | Interval median/p95/max us | Outliers | Gaps | Short | Const | Verdict | Problems |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for c in report["captures"]:
            iv = c.get("interval_us") or {}
            seq = c.get("sequence") or {}
            L.append(f"| {c['name']} | {c.get('fourcc')} | {c.get('frames_received', '-')}/{c.get('frames_requested', '-')} | "
                     f"{_fmt(c.get('fps'))} ({c.get('fps_target')}) | {iv.get('median_us', '-')}/{iv.get('p95_us', '-')}/"
                     f"{iv.get('max_us', '-')} | {c.get('interval_outliers', '-')} | {seq.get('gaps', '-')} | "
                     f"{c.get('short', '-')} | {c.get('constant_frames', '-')} | {c['verdict']} | "
                     f"{'; '.join(c.get('problems', []))} |")
        L.append("")
    if report.get("tdm"):
        L += ["## TDM200 counters (dmesg 'TDM chN stop:')", "",
              "| Capture | Ch | rx_fe | rx_f | tx_f | isp_f | Verdict | Details |",
              "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for x in report["tdm"]:
            v = x.get("values") or {}
            L.append(f"| {x['name']} | {x.get('channel')} | {v.get('rx_fe', '-')} | {v.get('rx_f', '-')} | "
                     f"{v.get('tx_f', '-')} | {v.get('isp_f', '-')} | {x['verdict']} | {'; '.join(x.get('details', []))} |")
        L.append("")
    if report.get("dual"):
        L += ["## Dual camera (simultaneous)", ""]
        for dl in report["dual"]:
            L.append(f"- {dl['name']}: **{dl['verdict']}** {'; '.join(dl.get('problems', []))}")
            for s in dl.get("streams", []):
                L.append(f"  - {s['name']}: {s['verdict']}, fps {_fmt(s.get('fps'))}, frames {s.get('frames_received')}")
        L.append("")
    if report.get("leak"):
        L += ["## STREAMON/STREAMOFF cycles", ""]
        for x in report["leak"]:
            L.append(f"- {x['name']}: **{x['verdict']}** {x.get('cycles', '-')} cycles, CMA available "
                     f"{x.get('cma_available_before_kb')} -> {x.get('cma_available_after_kb')} kB, CmaFree "
                     f"{x.get('cma_free_before_kb')} -> {x.get('cma_free_after_kb')} kB {'; '.join(x.get('details', []))}")
        L.append("")
    if report.get("isp3a"):
        L += ["## Statistics and 3A loop (a733-isp-3a, no colour chart)", "",
              "| Item | Stats | AE frames to +-tol (final, limit) | Stats R/G B/G | Frame R/G B/G (err) | "
              "Noise sigma Y/U/V (gain x) | AWB tap slope | Verdict | Problems |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for x in report["isp3a"]:
            mm = x.get("measurements") or {}
            ae, sa, fa, nz = (mm.get("ae") or {}), (mm.get("awb_stats") or {}), (mm.get("awb_frame") or {}), \
                (mm.get("noise") or {})
            L.append(f"| {x['name']} | {','.join(x.get('expect_stats') or [])} | {ae.get('converged_frame', '-')} "
                     f"({ae.get('final_mean8', '-')}, {ae.get('limited')}) | {sa.get('r_g', '-')} {sa.get('b_g', '-')} | "
                     f"{fa.get('r_g', '-')} {fa.get('b_g', '-')} ({fa.get('error', '-')}) | "
                     f"{'/'.join(str(v) for v in (nz.get('sigma_yuv') or ['-']))} ({nz.get('again_x', '-')}) | "
                     f"{mm.get('awb_tap_slope', '-')} | {x['verdict']} | {'; '.join(x.get('problems', []))} |")
        L.append("")
        L.append("Grey-world error and noise are measurements, not checks: they depend on the scene "
                 "(neutral, static). Hard failures: tool or capture failure, statistics zero or stuck, "
                 "AE statistics not following the exposure, AE not converging short of a range limit.")
        L.append("")
    if report.get("measurement_deltas"):
        L += ["## Measurement changes against the baseline (information)", ""]
        L += [f"- {x}" for x in report["measurement_deltas"]] + [""]
    if report.get("not_yet"):
        L += ["## Not covered by this run (later phases)", ""]
        L += [f"- phase {n.get('phase')}: {n['name']}: {n.get('note', '')}" for n in report["not_yet"]]
        L.append("")
    if report.get("kernel_errors"):
        L += ["## Kernel errors", ""] + [f"- {e['stage']}: `{e['line']}`" for e in report["kernel_errors"]] + [""]
    if report.get("incomplete"):
        L += ["## Incomplete (not a full pass)", ""] + [f"- {x}" for x in report["incomplete"]] + [""]
    if report.get("regressions") is not None:
        L += ["## Baseline regressions", ""] + ([f"- {x}" for x in report["regressions"]] or ["- none"]) + [""]
    with open(path, "w") as f:
        f.write("\n".join(L))


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def board_entries(matrix, board, section, only):
    rx = re.compile(only) if only else None
    act, nyet = [], []
    for e in matrix.get(section, []):
        if board not in e.get("boards", []):
            continue
        key = e.get("name") or e.get("entry")
        if rx and not rx.search(key):
            continue
        (nyet if e.get("status") == "not-yet" else act).append(e)
    return act, nyet


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=None, help="board IP or hostname (SSH)")
    ap.add_argument("--serial", default=None, metavar="TTY",
                    help="use a logged-in root shell on this serial console instead of SSH")
    ap.add_argument("--user", default="root")
    ap.add_argument("--port", type=int, default=22)
    ap.add_argument("--matrix", default=DEFAULT_MATRIX)
    ap.add_argument("--stages", default=",".join(DEFAULT_STAGES), help=f"comma list from {','.join(ALL_STAGES)}")
    ap.add_argument("--only", default=None, help="regex on capture/dual/leak entry names")
    ap.add_argument("--frames", type=int, default=None, help="frames per capture (default: matrix)")
    ap.add_argument("--cam-check", default=None, help="host cam_check binary to push (default: build it)")
    ap.add_argument("--cross-cc", default=DEFAULT_CROSS_CC, help="cross gcc used to build cam_check")
    ap.add_argument("--board-cam-check", default=None,
                    help="use this cam_check already on the board; nothing is built or pushed")
    ap.add_argument("--compliance-stream", action="store_true", help="add -s 10 (streaming tests) to v4l2-compliance")
    ap.add_argument("--dump", action="store_true",
                    help="cam_check -o: dump frame 0 and the last frame on the board (perturbs timing)")
    ap.add_argument("--dump-every", type=int, default=0)
    ap.add_argument("--leak-cycles", type=int, default=None)
    ap.add_argument("--isp-stats", default=None, metavar="BLOCKS",
                    help="3a stage: statistics blocks on from frame 0 (a733-isp-3a --stats), e.g. ae or "
                         "ae,awb or ae,awb,hist0; default: the kernel defaults, expected ae,awb,hist0")
    ap.add_argument("--frames-3a", type=int, default=None, help="frames per 3a run (default: matrix, 150)")
    ap.add_argument("--board-3a", default=None,
                    help="use this a733-isp-3a already on the board; nothing is pushed")
    ap.add_argument("--leak-slack-kb", type=int, default=1024)
    ap.add_argument("--baseline", default=None)
    ap.add_argument("--fps-slack", type=float, default=2.0, help="baseline fps drop allowed, percent")
    ap.add_argument("--save-baseline", default=None)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--force", action="store_true", help="continue after a failed preflight")
    ap.add_argument("--dry-run", action="store_true", help="print the ssh commands only")
    args = ap.parse_args(argv)

    stages = [s.strip() for s in args.stages.split(",") if s.strip()]
    unknown = [s for s in stages if s not in ALL_STAGES]
    if unknown:
        ap.error(f"unknown stage(s): {unknown}")
    if "preflight" not in stages:
        stages.insert(0, "preflight")       # node discovery is needed by every stage
    if bool(args.host) == bool(args.serial):
        ap.error("give exactly one of --host or --serial")
    with open(args.matrix) as f:
        matrix = json.load(f)
    t = SerialTarget(args.serial, dry_run=args.dry_run) if args.serial else Target(args.host, args.user, args.port, args.dry_run)

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    _, out, _ = t.run("cat /proc/device-tree/model 2>/dev/null | tr -d '\\0'")
    board = classify_board(out.strip(), matrix)
    out_dir = args.out_dir or os.path.join(REPO, "logs", f"camera-sweep-{board}-{stamp}")
    raw_dir = os.path.join(out_dir, "raw")
    os.makedirs(raw_dir, exist_ok=True)

    report = {"schema": "camera-sweep/1", "date": stamp, "only": args.only, "stages": stages,
              "host": args.host or f"serial:{args.serial}", "frames": args.frames, "stage_notes": [],
              "isp_stats": args.isp_stats,
              "compliance": [], "captures": [], "tdm": [], "dual": [], "leak": [], "isp3a": [], "not_yet": []}

    t.run(f"mkdir -p {REMOTE_DIR}")
    # cam_check: build + push, or use the board's own copy
    if args.board_cam_check:
        cam_check = args.board_cam_check
        report["cam_check"] = {"board_path": cam_check}
    else:
        cam_check = f"{REMOTE_DIR}/cam_check"
        local = args.cam_check
        if not local:
            local = os.path.join(raw_dir, "cam_check")
            ok, msg = build_cam_check(args.cross_cc, local)
            print(f"[build] cam_check: {'ok' if ok else 'FAILED'}: {msg.splitlines()[0] if msg else ''}")
            if not ok:
                local = None
                report["stage_notes"].append(f"cam_check not built: {msg.splitlines()[0]}")
        report["cam_check"] = {"host_path": local, "board_path": cam_check}
        if local:
            try:
                t.push(local, cam_check)
                # the shared push (ssh cat >) keeps the umask mode: make it runnable
                t.run(f"chmod 755 {shlex.quote(cam_check)}")
            except RuntimeError as e:
                report["stage_notes"].append(f"cam_check push failed: {e}")

    tool_3a = None
    if "3a" in stages:
        if args.board_3a:
            tool_3a = args.board_3a
        else:
            tool_3a = f"{REMOTE_DIR}/a733-isp-3a"
            try:
                t.push(ISP_3A_SRC, tool_3a)
            except RuntimeError as e:
                report["stage_notes"].append(f"a733-isp-3a push failed: {e}")
                tool_3a = None
        report["isp_3a_tool"] = tool_3a

    bench = Bench(t, matrix, args, raw_dir, cam_check)
    bench.tool_3a = tool_3a
    print("[preflight]")
    pf = bench.preflight()
    for k, v in pf["checks"].items():
        print(f"  {k:26s} {'ok' if v['ok'] else ('FAIL' if v['required'] else 'info')}  {str(v['value'])[:100]}")
    report["preflight"] = pf
    board = pf["board"]

    if pf.get("blocked"):
        print(f"  board {board} blocked: {pf['blocked']}")
    elif not pf["ok"] and not args.force and not args.dry_run:
        print("preflight failed (use --force to continue)", file=sys.stderr)
    else:
        caps, nyet = board_entries(matrix, board, "captures", args.only)
        duals, nyet_d = board_entries(matrix, board, "dual", args.only)
        leaks, _ = board_entries(matrix, board, "leak", args.only)
        items3a, nyet_3a = board_entries(matrix, board, "isp3a", args.only)
        report["not_yet"] = [{"name": e["name"], "phase": e.get("phase"), "note": e.get("note", "")}
                             for e in nyet + nyet_d + nyet_3a]
        by_name = {e["name"]: e for e in matrix.get("captures", [])}
        if "compliance" in stages:
            print("[compliance]")
            report["compliance"] = bench.compliance(pf)
        if "capture" in stages:
            print("[capture]")
            if not caps:
                report["stage_notes"].append(f"capture: no active entries for {board}")
            report["captures"] = bench.capture(caps, pf)
        if "dual" in stages and duals:
            print("[dual]")
            report["dual"] = bench.dual(duals, by_name, pf)
        if "tdm" in stages:
            print("[tdm]")
            if "capture" not in stages and "dual" not in stages:
                report["stage_notes"].append("tdm: needs the capture or dual stage")
            report["tdm"] = bench.tdm(report["captures"], report["dual"])
        if "leak" in stages and leaks:
            print("[leak]")
            report["leak"] = bench.leak(leaks, by_name, pf)
        if "3a" in stages:
            print("[3a]")
            if not items3a and not nyet_3a:
                report["stage_notes"].append(f"3a: no active entries for {board}")
            report["isp3a"] = bench.isp3a(items3a, by_name, pf)
        bench.finish_isp_version(pf, report["captures"], report["dual"], report["isp3a"])
        bench.check_dmesg("end")
    report["kernel_errors"] = bench.kernel_errors
    bench.flush_raw()
    if hasattr(t, "close"):
        t.close()

    if args.baseline:
        with open(args.baseline) as f:
            base = json.load(f)
        report["regressions"] = compare_baseline(report, base, args.fps_slack)
        report["measurement_deltas"] = measurement_deltas(report, base)
    if report.get("preflight"):
        Bench.finish_isp_version(report["preflight"], report["captures"], report["dual"],
                                 report["isp3a"])   # stages skipped
    report["overall"] = overall(report)
    report["incomplete"] = incomplete_reasons(report)

    with open(os.path.join(out_dir, "report.json"), "w") as f:
        json.dump(report, f, indent=2)
    write_markdown(report, os.path.join(out_dir, "report.md"))
    if args.save_baseline:
        os.makedirs(os.path.dirname(os.path.abspath(args.save_baseline)), exist_ok=True)
        with open(args.save_baseline, "w") as f:
            json.dump(report, f, indent=2)
    print(f"\nOverall: {report['overall']}  ->  {os.path.relpath(out_dir, REPO)}/report.md")
    for r in report["incomplete"]:
        print(f"  incomplete: {r}")
    return {"PASS": 0, "FAIL": 1}.get(report["overall"], 2)


if __name__ == "__main__":
    sys.exit(main())
