#!/usr/bin/env python3
"""Host-side NPU test bench for Allwinner A733 (Cubie A7A/A7Z) and T527 (Cubie A5E).

Runs on the development PC and drives the board over SSH. Python 3 standard
library only, on both sides. The matrix is testing/npu_matrix.json; the
human-readable map it measures is docs/common/NPU_ACCELERATION_GUIDE.md section 4.1.

Stages (--stages, default all but reload):
  preflight  kernel and stack checks: kernel release has /lib/modules, etnaviv
             probed with the NPU model/revision the board profile expects,
             renderD128 bound to etnaviv, CONFIG_DRM_ETNAVIV, libteflon +
             libtensorflow-lite, NPU IRQ line, no etnaviv errors in dmesg.
  ops        one single-op probe model per matrix entry (testing/npu_op_probes.py),
             each in its own process with TEFLON_DEBUG=verbose. From the Teflon
             support table, the NPU IRQ count and the CPU reference it records
             where the op ran (NPU / CLAIMED / CPU / WRONG / ERROR) and compares
             that with the expectation for the board. The result is the
             op -> Teflon -> Mesa etnaviv -> kernel map, and the list of ops that
             still fall back to the CPU (candidates to move to the NPU).
  models     real .tflite models (one process each): accuracy against the CPU
             reference, NPU IRQs, latency limits, and which ops Teflon declined.
             A model with "compare_inputs_of": "<op>" in the matrix is compared on
             the tensors feeding that op (a derived model made on the host with
             tools/tflite_outputs.py), e.g. the SSD tensors before
             TFLite_Detection_PostProcess, whose sorted output reorders on tied
             scores; the real model still gives latency, offload and determinism.
  switch     model pairs loaded A->B->A->... in ONE process; every load must pass
             and give the same result each time.
  reload     --reload N: rmmod/modprobe etnaviv N times, then the conv probe
             (needs CONFIG_DRM_ETNAVIV=m).
  leak       DRM GEM object count before and after (debugfs).

After every stage the new kernel log lines are scanned for etnaviv/NPU errors
(MMU fault, hang, recover, timeout); any such line fails the run.

Every invoke is checked, warmup included: the first invoke must match the CPU
reference, and all invokes of a run must give byte-identical outputs (the
"accuracy" of a run is its worst invoke). A probe or model whose outputs differ
between invokes is WRONG/FAIL, never masked by later invokes that converged.
--repeat N runs every probe and model in N separate processes; their outputs
must be identical too, so a flaky result fails.

Output: logs/npu-sweep-<board>-<timestamp>/{report.json,report.md,raw/}.
--baseline FILE fails the run on a regression: an op or model that worked
before now falls back or fails, a cosine drops, or a latency rises by more than
--latency-slack. --save-baseline FILE writes the run as the new baseline.

Examples:
  testing/npu_sweep.py --host 192.168.1.12                       # A7A, everything
  testing/npu_sweep.py --host 192.168.1.12 --stages preflight,ops
  testing/npu_sweep.py --host 192.168.1.12 --save-baseline testing/baselines/a733.json
  testing/npu_sweep.py --host 192.168.1.12 --baseline testing/baselines/a733.json
  testing/npu_sweep.py --host 192.168.1.12 --stages models --repeat 5
  testing/npu_sweep.py --host 192.168.1.12 --dry-run
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(REPO, "tools"))
import npu_op_probes  # noqa: E402
import tflite_outputs  # noqa: E402

PERF_TOOL = os.path.join(REPO, "tools", "npu_perf_compare.py")
DEFAULT_MATRIX = os.path.join(HERE, "npu_matrix.json")
REMOTE_DIR = "/tmp/npu-sweep"
ALL_STAGES = ["preflight", "ops", "models", "switch", "reload", "leak"]
DEFAULT_STAGES = ["preflight", "ops", "models", "switch", "leak"]

PROBE_MIN_COSINE = 0.999
PROBE_MAX_DIFF = 2

# Kernel log lines that mean the NPU or its driver misbehaved.
DMESG_ERROR_RX = re.compile(
    r"(etnaviv|\.npu|vivante).*(fault|hang|hung|recover|timed? ?out|error|fail|bug|warn)"
    r"|MMU fault|GPU hung|Unable to handle kernel|Internal error: Oops",
    re.IGNORECASE)

# Teflon verbose support table line:  "  0 CONV            v1  supported   in: ..."
TEFLON_ROW_RX = re.compile(r"^\s*(\d+)\s+(\S+)\s+v(\d+)\s+(supported|unsupported)\b", re.MULTILINE)


# ---------------------------------------------------------------------------
# Target access
# ---------------------------------------------------------------------------

class Target:
    def __init__(self, host, user="root", port=22, dry_run=False):
        self.dest = f"{user}@{host}"
        self.port = str(port)
        self.dry_run = dry_run
        self.ssh_opts = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                         "-o", "StrictHostKeyChecking=accept-new"]

    def run(self, cmd, timeout=600, check=False):
        argv = ["ssh", "-p", self.port] + self.ssh_opts + [self.dest, cmd]
        if self.dry_run:
            print("[dry-run]", " ".join(shlex.quote(a) for a in argv))
            return 0, "", ""
        try:
            p = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired:
            return 124, "", f"timeout after {timeout}s: {cmd}"
        if check and p.returncode != 0:
            raise RuntimeError(f"remote command failed ({p.returncode}): {cmd}\n{p.stderr}")
        return p.returncode, p.stdout, p.stderr

    def push(self, local, remote):
        """Copy a file with `ssh cat` (the boards have no sftp-server) and check its md5."""
        q = shlex.quote(remote)
        argv = ["ssh", "-p", self.port] + self.ssh_opts + [self.dest, f"cat > {q} && md5sum {q}"]
        if self.dry_run:
            print("[dry-run]", " ".join(shlex.quote(a) for a in argv), "<", local)
            return
        import lzma
        with open(local, "rb") as f:
            data = f.read()
        want = hashlib.md5(data).hexdigest()
        rc0 = subprocess.run(["ssh", "-p", self.port] + self.ssh_opts + [self.dest, f"md5sum {q} 2>/dev/null"],
                             capture_output=True, timeout=60)
        if rc0.returncode == 0 and rc0.stdout.decode(errors="replace").split()[:1] == [want]:
            return                                   # already on the board
        if len(data) > 65536:
            # Large files go xz-compressed (~10x less Wi-Fi traffic): heavy SSH
            # transfers crashed the A7Z's aic8800 Wi-Fi driver (2026-12-08/09).
            argv = argv[:-1] + [f"unxz > {q} && md5sum {q}"]
            data_to_send = lzma.compress(data, preset=6)
        else:
            data_to_send = data
        p = subprocess.run(argv, input=data_to_send, capture_output=True, timeout=600)
        got = p.stdout.decode(errors="replace").split()[:1]
        if p.returncode != 0 or got != [want]:
            raise RuntimeError(f"push {local} -> {remote} failed: rc={p.returncode} md5={got} want={want} "
                               f"{p.stderr.decode(errors='replace')[-300:]}")


class SerialTarget:
    """Runs the bench over a logged-in root shell on the serial console.

    For boards without network. Commands are wrapped in unique markers and the
    exit code is echoed; stderr goes to a file and is read back separately.
    Files are sent base64-encoded in chunks (no flow control on the console)
    and checked with md5sum. Console printk is muted for the run and restored.
    """

    def __init__(self, port, baud=115200, dry_run=False):
        self.port = port
        self.dry_run = dry_run
        self.n = 0
        self.saved_printk = None
        if dry_run:
            return
        import serial  # pyserial, only needed for this transport
        self.s = serial.Serial(port, baud, timeout=0.2)
        self._raw("\n")
        self._read_until(lambda b: b.rstrip().endswith(b"#"), 3)
        self._raw("stty -echo; mkdir -p /tmp/npu-sweep\n")
        self._read_until(lambda b: b.rstrip().endswith(b"#"), 3)
        rc, out, _ = self.run("cat /proc/sys/kernel/printk")
        self.saved_printk = out.split()[0] if rc == 0 and out.split() else None
        self.run("echo 1 > /proc/sys/kernel/printk")

    def close(self):
        if self.dry_run:
            return
        if self.saved_printk:
            self.run(f"echo {self.saved_printk} > /proc/sys/kernel/printk")
        self._raw("stty echo\n")
        self.s.close()

    def _raw(self, text):
        self.s.write(text.encode())

    def _read_until(self, pred, timeout):
        buf = b""
        end = time.time() + timeout
        while time.time() < end:
            buf += self.s.read(65536)
            if pred(buf):
                return buf
        return buf

    def run(self, cmd, timeout=600, check=False, read_err=True):
        if self.dry_run:
            print("[dry-run serial]", cmd)
            return 0, "", ""
        self.n += 1
        tag = f"NPUSW{os.getpid()}x{self.n}"
        err = f"/tmp/npu-sweep/.err{self.n % 4}"
        self.s.reset_input_buffer()
        self._raw(f"echo {tag}B; ( {cmd} ) 2>{err}; rc=$?; echo; echo {tag}E$rc\n")
        rx = re.compile((tag + r"E(\d+)").encode())
        buf = self._read_until(lambda b: rx.search(b) is not None, timeout)
        m = rx.search(buf)
        if not m:
            return 124, "", f"serial timeout after {timeout}s: {cmd}"
        start = buf.find((tag + "B").encode())
        body = buf[start + len(tag) + 1:m.start()].decode(errors="replace").replace("\r", "")
        body = body[1:] if body.startswith("\n") else body
        body = body[:-1] if body.endswith("\n") else body
        rc = int(m.group(1))
        e = ""
        if read_err and not cmd.startswith("cat /tmp/npu-sweep/.err"):
            _, e, _ = self.run(f"cat {err}")
        if check and rc != 0:
            raise RuntimeError(f"remote command failed ({rc}): {cmd}\n{e}")
        return rc, body, e

    def push(self, local, remote):
        import base64
        if self.dry_run:
            print("[dry-run serial] push", local, "->", remote)
            return
        import lzma
        with open(local, "rb") as f:
            data = f.read()
        want = hashlib.md5(data).hexdigest()
        rc, out, _ = self.run(f"md5sum {shlex.quote(remote)} 2>/dev/null", read_err=False)
        if rc == 0 and out.split()[:1] == [want]:
            return                            # already there (serial pushes are slow)
        packed = len(data) > 65536            # large files go as .xz (the boards have unxz)
        payload = lzma.compress(data, preset=9) if packed else data
        b64 = base64.b64encode(payload).decode()
        tmp = remote + ".b64"
        q = shlex.quote
        self.run(f"rm -f {q(tmp)}")
        step = 3500                           # one command line stays below the 4 KB tty limit
        for i in range(0, len(b64), step):
            rc, _, _ = self.run(f"echo {b64[i:i + step]} >> {q(tmp)}", timeout=30, read_err=False)
            if rc != 0:
                raise RuntimeError(f"serial push {local}: chunk {i // step} failed")
        unpack = f"base64 -d {q(tmp)} | unxz > {q(remote)}" if packed else f"base64 -d {q(tmp)} > {q(remote)}"
        rc, out, e = self.run(f"{unpack} && rm -f {q(tmp)} && md5sum {q(remote)}")
        if rc != 0 or out.split()[:1] != [want]:
            raise RuntimeError(f"serial push {local} -> {remote} failed: rc={rc} md5={out.split()[:1]} want={want} {e}")


# ---------------------------------------------------------------------------
# Pure helpers (unit-tested in testing/test_npu_sweep.py)
# ---------------------------------------------------------------------------

def classify_board(dt_model, revision):
    m = (dt_model or "").lower()
    rev = (revision or "").lower()
    if "a7a" in m or "a7z" in m or "a733" in m or rev == "9202":
        return "a733"
    if "a5e" in m or "t527" in m or "a527" in m or rev == "9003":
        return "t527"
    return "unknown"


def parse_etnaviv_probe(dmesg_text):
    """Last 'model: GCxxxx, revision: yyyy' from the kernel log, or ('', '')."""
    m = re.findall(r"model: GC([0-9a-fA-F]+), revision: ([0-9a-fA-F]+)", dmesg_text or "")
    return m[-1] if m else ("", "")


def lines_after(lines, mark):
    """Kernel log lines after the last line seen before (the ring buffer may wrap)."""
    if mark is None:
        return lines
    for i in range(len(lines) - 1, -1, -1):
        if lines[i] == mark:
            return lines[i + 1:]
    return lines


def dmesg_errors(lines):
    return [ln for ln in lines if DMESG_ERROR_RX.search(ln)]


def parse_teflon_support(log_text):
    """Return a list of support tables, one per delegate prepare.

    Each table is a list of (node_index, op_name, version, supported).
    A new table starts when the node index does not increase.
    """
    tables, cur, last = [], [], None
    for m in TEFLON_ROW_RX.finditer(log_text or ""):
        idx = int(m.group(1))
        if last is not None and idx <= last and cur:
            tables.append(cur)
            cur = []
        cur.append((idx, m.group(2), int(m.group(3)), m.group(4) == "supported"))
        last = idx
    if cur:
        tables.append(cur)
    return tables


def op_breakdown(tables):
    """{teflon_op_name: {'npu': n, 'cpu': n}} over the first table (one model)."""
    out = {}
    if not tables:
        return out
    for _, op, _, sup in tables[0]:
        d = out.setdefault(op, {"npu": 0, "cpu": 0})
        d["npu" if sup else "cpu"] += 1
    return out


def teflon_results(report):
    return [r for r in (report or {}).get("results", []) if r.get("backend") == "teflon"]


def invoke_problem(result):
    """Text when the invokes of one run did not all give the same output, else ''."""
    det = result.get("deterministic")
    if det is False:
        return (f"outputs differ between invokes ({result.get('distinct_outputs')} different, "
                f"first change at invoke {result.get('first_divergent_invoke')}, "
                f"invokes per output {result.get('output_counts')}, "
                f"differing invokes {result.get('divergent_invokes')})")
    if det is None:
        return "no per-invoke output check in the result"
    return ""


def runs_differ(results):
    """Text when separate runs (processes) of the same model gave different outputs, else ''."""
    digests = [r.get("output_digest") for r in results if r.get("status") == "ok"]
    if len(set(digests)) > 1:
        return f"outputs differ between runs ({len(set(digests))} different over {len(digests)} processes)"
    return ""


def classify_probe(result, tables):
    """Where did a single-op probe run? -> (placement, detail)."""
    if not result:
        return "ERROR", "no teflon result"
    if result.get("status") != "ok":
        return "ERROR", result.get("error", "error")
    bad = invoke_problem(result)
    if bad:
        return "WRONG", bad
    acc = result.get("accuracy") or {}
    cos, mdiff = acc.get("cosine"), acc.get("max_diff")
    irq = result.get("npu_irq_delta") or 0
    if tables:
        flags = [sup for (_, _, _, sup) in tables[0]]
        claimed, partial = any(flags), any(flags) and not all(flags)
    else:
        claimed, partial = irq > 0, False   # no verbose log: IRQs are the only evidence
    if not claimed:
        return "CPU", ""
    if cos is None:
        return "ERROR", "no accuracy data"
    if cos < PROBE_MIN_COSINE or (mdiff is not None and mdiff > PROBE_MAX_DIFF):
        first = (result.get("accuracy_first") or {}).get("cosine")
        return "WRONG", f"cosine {cos}, max_diff {mdiff} (worst invoke; first invoke cosine {first})"
    if partial:
        declined = sorted({op for (_, op, _, sup) in tables[0] if not sup})
        return "PARTIAL", "on the CPU: " + ", ".join(declined)
    # An op that runs on the NPU raises at least one IRQ per timed invoke. A CPU-staged op can
    # still see one stray IRQ (runtime resume of the core, or the tail of the previous process),
    # so fewer IRQs than invokes means CLAIMED, not NPU.
    samples = (result.get("latency_ms") or {}).get("samples") or 1
    if irq >= samples:
        return "NPU", ""
    return "CLAIMED", (f"{irq} stray NPU IRQ(s) over {samples} invokes" if irq else "")


def combine_probe_runs(classified, results):
    """One placement from --repeat runs: the worst one; runs that disagree on the
    placement or on the output bytes make the probe fail. -> (placement, detail, flaky)."""
    if not classified:
        return "ERROR", "no run", False
    worst = min(classified, key=lambda pd: GOOD_PLACEMENT.get(pd[0], -1))
    placements = [p for p, _ in classified]
    differ = runs_differ(results)
    if differ:
        return "WRONG", differ, True
    if len(set(placements)) > 1:
        return worst[0], "placement differs between runs: " + ", ".join(placements) + \
            (f"; {worst[1]}" if worst[1] else ""), True
    return worst[0], worst[1], False


def probe_verdict(expect, placement):
    """Compare a measured placement with the matrix expectation."""
    if placement in ("ERROR", "WRONG"):
        return "FAIL"
    if expect == "unknown" or expect is None:
        return "MEASURED"
    if expect == "npu":
        return "PASS" if placement == "NPU" else "FAIL"
    if expect == "claimed":
        return "PASS" if placement in ("NPU", "CLAIMED") else "FAIL"
    if expect == "partial":
        return {"PARTIAL": "KNOWN-GAP", "NPU": "NEW", "CLAIMED": "NEW"}.get(placement, "FAIL")
    if expect == "cpu":
        return "KNOWN-GAP" if placement == "CPU" else "NEW"
    return "MEASURED"


def output_problems(r, min_cos, check_accuracy=True):
    """Wrong-output problems of one run: outputs that change between invokes, and
    (check_accuracy) a first or worst invoke below min_cos or no accuracy data."""
    out = []
    bad = invoke_problem(r)
    if bad:
        out.append(bad)
    if not check_accuracy:
        return out
    acc = r.get("accuracy")
    if not acc or acc.get("cosine") is None:
        out.append("no accuracy data (CPU reference missing)")
        return out
    first = (r.get("accuracy_first") or {}).get("cosine")
    if first is not None and first < min_cos:
        out.append(f"first invoke cosine {first} < {min_cos}")
    elif acc["cosine"] < min_cos:
        out.append(f"cosine {acc['cosine']} < {min_cos} (worst invoke)")
    return out


def evaluate_model(entry, board, results, compare_results=None):
    """(verdict, details) for one model from its teflon results (one per --repeat run).

    compare_results: runs of the model re-pointed to the inputs of
    entry["compare_inputs_of"]; accuracy is then taken from them, and the real
    model's runs give latency, offload and determinism only.
    """
    if not results:
        return "FAIL", "no teflon result (load or run error)"
    min_cos = entry.get("min_cosine", 0.99)
    hard, soft = [], []      # hard: wrong output or run error, never excused
    for r in results:
        if r.get("status") != "ok":
            hard.append(r.get("error", "error"))
            continue
        hard += output_problems(r, min_cos, check_accuracy=compare_results is None)
        lat = (r.get("latency_ms") or {}).get("mean")
        off = r.get("npu_offloaded", (r.get("npu_irq_delta") or 0) > 0)
        if not off:
            soft.append("no NPU IRQ (whole graph on the CPU)")
        limit = (entry.get("max_latency_ms") or {}).get(board)
        if limit and lat and lat > limit:
            soft.append(f"latency {lat:.2f} ms > {limit} ms")
    if runs_differ(results):
        hard.append(runs_differ(results))
    if compare_results is not None:
        tag = f"inputs of {entry.get('compare_inputs_of')}"
        if not compare_results:
            hard.append(f"{tag}: no teflon result")
        for r in compare_results:
            if r.get("status") != "ok":
                hard.append(f"{tag}: {r.get('error', 'error')}")
                continue
            hard += [f"{tag}: {p}" for p in output_problems(r, min_cos)]
        if runs_differ(compare_results):
            hard.append(f"{tag}: {runs_differ(compare_results)}")
    problems = list(dict.fromkeys(hard + soft))
    if not problems:
        return "PASS", ""
    # "partial"/"cpu" only excuses missing offload and latency.
    if hard or entry.get("expect") not in ("partial", "cpu"):
        return "FAIL", "; ".join(problems)
    return "KNOWN-GAP", "; ".join(problems)


def summarize_runs(results):
    out = []
    for r in results:
        acc = r.get("accuracy") or {}
        per = r.get("per_invoke") or {}
        out.append({
            "workload": r.get("workload"),
            "status": r.get("status"),
            "cosine": acc.get("cosine"),            # worst invoke
            "max_diff": acc.get("max_diff"),
            "first_cosine": (r.get("accuracy_first") or {}).get("cosine"),
            "deterministic": r.get("deterministic"),
            "distinct_outputs": r.get("distinct_outputs"),
            "divergent_invokes": r.get("divergent_invokes"),
            "output_counts": r.get("output_counts"),
            "invokes": per.get("invokes"),
            "output_digest": r.get("output_digest"),
            "latency_ms": (r.get("latency_ms") or {}).get("mean"),
            "samples": (r.get("latency_ms") or {}).get("samples"),
            "irq_delta": r.get("npu_irq_delta"),
            "error": r.get("error"),
        })
    return out


GOOD_PLACEMENT = {"NPU": 3, "CLAIMED": 2, "PARTIAL": 1, "CPU": 0, "WRONG": -1, "ERROR": -1}


def compare_baseline(report, baseline, slack):
    regressions = []
    # Entries in the baseline that this run should have covered but did not.
    only = re.compile(report["only"]) if report.get("only") else None
    stages = report.get("stages") or []
    for section, stage in (("ops", "ops"), ("models", "models")):
        if stage not in stages:
            continue
        have = {e["name"] for e in report.get(section, [])}
        for e in baseline.get(section, []):
            if e["name"] not in have and not (only and not only.search(e["name"])):
                regressions.append(f"{section[:-1]} {e['name']}: in the baseline but missing from this run")
    base_ops = {p["name"]: p for p in baseline.get("ops", [])}
    for p in report.get("ops", []):
        b = base_ops.get(p["name"])
        if b and GOOD_PLACEMENT.get(p["placement"], -1) < GOOD_PLACEMENT.get(b["placement"], -1):
            regressions.append(f"op {p['name']}: {b['placement']} -> {p['placement']} {p.get('detail', '')}".rstrip())
    base_models = {m["name"]: m for m in baseline.get("models", [])}
    for m in report.get("models", []):
        b = base_models.get(m["name"])
        if not b or b["verdict"] != "PASS":
            continue
        if m["verdict"] != "PASS":
            regressions.append(f"model {m['name']}: was PASS, now {m['verdict']} ({m['details']})")
            continue
        for cur, old in zip(m["runs"], b["runs"]):
            if old.get("cosine") and cur.get("cosine") is not None and cur["cosine"] < old["cosine"] - 1e-4:
                regressions.append(f"model {m['name']}: cosine {old['cosine']} -> {cur['cosine']}")
            if old.get("latency_ms") and cur.get("latency_ms") and cur["latency_ms"] > old["latency_ms"] * (1 + slack):
                regressions.append(f"model {m['name']}: latency {old['latency_ms']:.3f} -> {cur['latency_ms']:.3f} ms")
        bo, co = b.get("ops_on_cpu", {}), m.get("ops_on_cpu", {})
        for op, n in co.items():
            if n > bo.get(op, 0):
                regressions.append(f"model {m['name']}: {op} on the CPU {bo.get(op, 0)} -> {n} nodes")
    return regressions


def declined_by(entry, board):
    d = entry.get("declined_by") or {}
    return d.get(board) or d.get("all") or ""


# ---------------------------------------------------------------------------
# Board stages
# ---------------------------------------------------------------------------

class Bench:
    def __init__(self, t, matrix, args, raw_dir):
        self.t = t
        self.matrix = matrix
        self.args = args
        self.raw_dir = raw_dir
        self.dmesg_mark = None      # last kernel log line seen
        self.teflon_lib = "/usr/lib/libteflon.so"
        self.env = list(getattr(args, "env", None) or [])
        self.repeat = max(1, getattr(args, "repeat", 1) or 1)
        self.kernel_errors = []

    # kernel log -------------------------------------------------------------
    def dmesg_lines(self):
        _, out, _ = self.t.run("dmesg")
        return out.splitlines()

    def check_dmesg(self, stage):
        lines = self.dmesg_lines()
        new = lines_after(lines, self.dmesg_mark)
        self.dmesg_mark = lines[-1] if lines else None
        errs = dmesg_errors(new)
        for e in errs:
            self.kernel_errors.append({"stage": stage, "line": e})
        return errs

    # preflight --------------------------------------------------------------
    def preflight(self):
        t = self.t
        c = {}

        def check(name, ok, value, required=True):
            c[name] = {"ok": bool(ok), "value": value, "required": required}

        _, out, _ = t.run("uname -r; cat /proc/device-tree/model 2>/dev/null | tr -d '\\0'; echo")
        lines = out.splitlines() + ["", ""]
        kernel, dt_model = lines[0].strip(), lines[1].strip()
        rc, _, _ = t.run(f"test -d /lib/modules/{shlex.quote(kernel)}") if kernel else (1, "", "")
        check("kernel_modules_dir", rc == 0, f"/lib/modules/{kernel}")

        _, dm, _ = t.run("dmesg | grep -i etnaviv | tail -n 40")
        gc_model, gc_rev = parse_etnaviv_probe(dm)
        if not gc_rev:
            # The probe line can rotate out of the kernel log; debugfs has the same identity.
            _, gpu, _ = t.run("mount | grep -q debugfs || mount -t debugfs none /sys/kernel/debug; "
                              "cat /sys/kernel/debug/dri/128/gpu 2>/dev/null | head -n 12")
            m = re.search(r"model: 0x([0-9a-fA-F]+)\s+revision: 0x([0-9a-fA-F]+)", gpu or "")
            if m:
                gc_model, gc_rev = m.groups()
        board = classify_board(dt_model, gc_rev)
        prof = self.matrix.get("boards", {}).get(board, {})
        check("etnaviv_probed", bool(gc_rev) and gc_rev != "0", f"GC{gc_model} rev {gc_rev}")
        if prof:
            check("npu_revision_matches", gc_rev.lower() == prof["npu_revision"],
                  f"expected {prof['npu_revision']}, got {gc_rev}")

        _, drv, _ = t.run("basename $(readlink /sys/class/drm/renderD128/device/driver) 2>/dev/null")
        check("render_node_etnaviv", drv.strip() == "etnaviv", drv.strip() or "missing")

        _, cfg, _ = t.run("zcat /proc/config.gz 2>/dev/null | grep -E '^CONFIG_DRM_ETNAVIV='")
        cfg = cfg.strip()
        check("kconfig_etnaviv", cfg.endswith("=y") or cfg.endswith("=m") or not cfg,
              cfg or "no /proc/config.gz", required=False)
        c["etnaviv_is_module"] = {"ok": True, "value": cfg.endswith("=m"), "required": False}

        rc, _, _ = t.run("test -f /usr/lib/libteflon.so && test -f /usr/lib/libtensorflow-lite.so")
        check("teflon_libs", rc == 0, "/usr/lib/libteflon.so, /usr/lib/libtensorflow-lite.so")
        _, py, _ = t.run("python3 --version 2>&1")
        check("python3", py.strip().startswith("Python 3"), py.strip())
        _, irq, _ = t.run("grep -iE 'etnaviv|\\.npu|vipcore' /proc/interrupts | head -n 3")
        check("npu_irq_line", bool(irq.strip()), irq.strip())
        _, temp, _ = t.run("for z in /sys/class/thermal/thermal_zone*; do "
                           "echo $(cat $z/type) $(cat $z/temp); done 2>/dev/null | grep -i npu")
        c["npu_temp"] = {"ok": True, "value": temp.strip(), "required": False}

        all_dm = self.dmesg_lines()
        errs = dmesg_errors(all_dm)
        check("dmesg_clean_at_start", not errs, errs[-5:], required=False)
        self.dmesg_mark = all_dm[-1] if all_dm else None

        ok = all(v["ok"] for v in c.values() if v["required"])
        return {"board": board, "kernel": kernel, "dt_model": dt_model,
                "gpu_model": gc_model, "gpu_revision": gc_rev, "checks": c, "ok": ok,
                "profile": prof}

    # perf tool --------------------------------------------------------------
    def run_perf(self, tag, model_paths, iters, warmup, timeout=None):
        if timeout is None:
            # 30 min, plus 0.1 s per NPU invoke for long repeat runs.
            timeout = 1800 + int(iters * 0.1)
        remote_json = f"{REMOTE_DIR}/{tag}.json"
        cmd = ["TEFLON_DEBUG=verbose"] + [shlex.quote(e) for e in self.env] + [
               f"python3 {REMOTE_DIR}/npu_perf_compare.py",
               "--backends teflon,cpu", "--cpu-threads 1", "--no-synthetic",
               f"--teflon-lib {self.teflon_lib}",
               f"--pin-cpu {self.args.pin_cpu}" if self.args.pin_cpu is not None and self.args.pin_cpu >= 0 else "",
               f"--iters {iters}", f"--cpu-iters {min(iters, self.args.cpu_iters)}",
               f"--warmup {warmup}", f"--label {shlex.quote(tag)}",
               f"--out {remote_json}"]
        for mp in model_paths:
            cmd.append(f"--model {shlex.quote(mp)}")
        rc, out, err = self.t.run(" ".join(cmd), timeout=timeout)
        log = out + "\n--- stderr ---\n" + err
        with open(os.path.join(self.raw_dir, f"{tag}.log"), "w") as f:
            f.write(log)
        _, js, _ = self.t.run(f"cat {remote_json} 2>/dev/null")
        try:
            rep = json.loads(js) if js.strip() else {}
        except json.JSONDecodeError:
            rep = {}
        with open(os.path.join(self.raw_dir, f"{tag}.json"), "w") as f:
            json.dump(rep, f, indent=2)
        return rc, rep, log   # Teflon's verbose table goes to stderr; parse both streams

    # ops --------------------------------------------------------------------
    def ops(self, board, pushed):
        probes_dir = os.path.join(self.raw_dir, "probes")
        rx = re.compile(self.args.only) if self.args.only else None
        entries = [e for e in self.matrix.get("op_probes", []) if not rx or rx.search(e["name"])]
        paths = npu_op_probes.write_probes(probes_dir, "^(" + "|".join(re.escape(e["name"]) for e in entries) + ")$") if entries else {}
        out = []
        for e in entries:
            local = paths.get(e["name"])
            if not local:
                out.append({"name": e["name"], "op": e["op"], "placement": "ERROR",
                            "detail": "probe not defined in npu_op_probes.py", "verdict": "FAIL"})
                continue
            remote = f"{REMOTE_DIR}/{os.path.basename(local)}"
            self.t.push(local, remote)
            pushed[e["name"]] = remote
            classified, results, all_tables, errs = [], [], [], []
            for k in range(self.repeat):
                tag = f"op_{e['name']}" + (f"_r{k}" if self.repeat > 1 else "")
                rc, rep, err = self.run_perf(tag, [remote], self.args.op_iters, 1, timeout=300)
                res = teflon_results(rep)
                tables = parse_teflon_support(err)
                pd = classify_probe(res[0] if res else None, tables)
                if rc != 0 and pd[0] != "ERROR":
                    pd = ("ERROR", f"tool exit code {rc}")
                classified.append(pd)
                results += res[:1]
                all_tables.append(tables)
                errs += self.check_dmesg(f"op {e['name']}")
            placement, detail, flaky = combine_probe_runs(classified, results)
            expect = (e.get("expect") or {}).get(board, "unknown")
            verdict = "FAIL" if flaky else probe_verdict(expect, placement)
            if errs:
                verdict, detail = "FAIL", (detail + "; " if detail else "") + f"kernel: {errs[0]}"
            runs = summarize_runs(results)
            r0 = runs[0] if runs else {}
            cos = [r["cosine"] for r in runs if r.get("cosine") is not None]
            mdiff = [r["max_diff"] for r in runs if r.get("max_diff") is not None]
            out.append({"name": e["name"], "op": e["op"], "expect": expect, "placement": placement,
                        "verdict": verdict, "detail": detail, "declined_by": declined_by(e, board),
                        "teflon_log": all(bool(t) for t in all_tables), "repeats": self.repeat,
                        **{k: r0.get(k) for k in ("latency_ms", "samples", "irq_delta", "first_cosine")},
                        "cosine": min(cos) if cos else None, "max_diff": max(mdiff) if mdiff else None,
                        "deterministic": all(r.get("deterministic") for r in runs) if runs else None})
            print(f"  {e['name']:24s} {placement:8s} expect {expect:8s} {verdict} {detail}")
        return out

    # models -----------------------------------------------------------------
    def models(self, board, pushed):
        rx = re.compile(self.args.only) if self.args.only else None
        out = []
        for entry in self.matrix.get("models", []):
            if rx and not rx.search(entry["name"]):
                continue
            if board != "unknown" and board not in entry.get("boards", []):
                continue
            local = os.path.join(self.args.model_dir, entry["file"])
            if not os.path.exists(local):
                out.append({"name": entry["name"], "expect": entry.get("expect"), "verdict": "SKIP",
                            "details": f"missing {local}", "runs": [], "ops_on_cpu": {}})
                print(f"  {entry['name']}: SKIP (missing {local})")
                continue
            remote = f"{REMOTE_DIR}/{entry['file']}"
            self.t.push(local, remote)
            pushed[entry["name"]] = remote
            cmp_op = entry.get("compare_inputs_of")
            cmp_remote, cmp_tensors = None, None
            if cmp_op:
                # Accuracy on the tensors that feed cmp_op (derived model, made here).
                with open(local, "rb") as f:
                    derived, idx, names = tflite_outputs.inputs_of(f.read(), cmp_op)
                cmp_local = os.path.join(self.raw_dir, "derived",
                                         os.path.splitext(entry["file"])[0] + ".inputs_of.tflite")
                os.makedirs(os.path.dirname(cmp_local), exist_ok=True)
                with open(cmp_local, "wb") as f:
                    f.write(derived)
                cmp_remote = f"{REMOTE_DIR}/{os.path.basename(cmp_local)}"
                cmp_tensors = [f"{i} {n}" for i, n in zip(idx, names)]
                self.t.push(cmp_local, cmp_remote)
            res, cmp_res, rcs, errs, err = [], [] if cmp_op else None, [], [], ""
            for k in range(self.repeat):
                sfx = f"_r{k}" if self.repeat > 1 else ""
                rc, rep, log = self.run_perf(entry["name"] + sfx, [remote], self.args.iters, self.args.warmup)
                res += teflon_results(rep)[:1]
                rcs.append(rc)
                err = err or log
                errs += self.check_dmesg(f"model {entry['name']}")
                if cmp_op:
                    rc, rep, _ = self.run_perf(entry["name"] + ".inputs_of" + sfx, [cmp_remote],
                                               self.args.iters, self.args.warmup)
                    cmp_res += teflon_results(rep)[:1]
                    rcs.append(rc)
                    errs += self.check_dmesg(f"model {entry['name']} (inputs of {cmp_op})")
            verdict, details = evaluate_model(entry, board, res, cmp_res)
            missing = [f"{len(x)}/{self.repeat} {what} runs gave a result"
                       for x, what in ((res, "model"), (cmp_res, "inputs_of")) if x is not None and len(x) != self.repeat]
            if missing:
                verdict, details = "FAIL", "; ".join(missing + ([details] if details else []))
            if any(rcs) and verdict == "PASS":
                verdict, details = "FAIL", f"tool exit code {[rc for rc in rcs if rc][0]}"
            if errs:
                verdict, details = "FAIL", (details + "; " if details else "") + f"kernel: {errs[0]}"
            brk = op_breakdown(parse_teflon_support(err))
            m = {"name": entry["name"], "expect": entry.get("expect"),
                 "features": entry.get("features", []), "verdict": verdict, "details": details,
                 "repeats": self.repeat, "runs": summarize_runs(res),
                 "ops_on_npu": {k: v["npu"] for k, v in brk.items() if v["npu"]},
                 "ops_on_cpu": {k: v["cpu"] for k, v in brk.items() if v["cpu"]}}
            if cmp_op:
                m.update(compare_inputs_of=cmp_op, compare_tensors=cmp_tensors,
                         compare_runs=summarize_runs(cmp_res))
            out.append(m)
            print(f"  {entry['name']}: {verdict} {details}")
        return out

    # switch -----------------------------------------------------------------
    def switch(self, pushed):
        out = []
        for a, b in self.matrix.get("switch", {}).get("pairs", []):
            if a not in pushed or b not in pushed:
                out.append({"pair": [a, b], "verdict": "SKIP", "details": "model not available"})
                continue
            seq = []
            for _ in range(self.args.switch_rounds):
                seq += [a, b]
            seq.append(a)
            rc, rep, _ = self.run_perf(f"switch_{a}_{b}", [pushed[n] for n in seq],
                                       max(3, self.args.iters // 4), 1)
            res = teflon_results(rep)
            bad = [r for r in res if r.get("status") != "ok"]
            by_name = {}
            for r in res:
                # Same output bytes on every load; every invoke of a load the same too.
                by_name.setdefault(r.get("workload"), set()).add(
                    r.get("output_digest") or (r.get("accuracy") or {}).get("cosine"))
            unstable = sorted({k for k, v in by_name.items() if len(v) > 1} |
                              {r.get("workload") for r in res if r.get("status") == "ok" and invoke_problem(r)})
            errs = self.check_dmesg(f"switch {a}/{b}")
            ok = rc == 0 and len(res) == len(seq) and not bad and not unstable and not errs
            out.append({"pair": [a, b], "sequence": seq, "verdict": "PASS" if ok else "FAIL",
                        "details": f"{len(res)}/{len(seq)} loads ok={len(res) - len(bad)}, "
                                   f"unstable={unstable}, kernel errors={len(errs)}"})
            print(f"  switch {a} <-> {b}: {out[-1]['verdict']} {out[-1]['details']}")
        return out

    # reload -----------------------------------------------------------------
    def reload(self, pushed, cycles):
        probe = pushed.get("conv2d_3x3_s1")
        if not probe:
            local = npu_op_probes.write_probes(os.path.join(self.raw_dir, "probes"), "^conv2d_3x3_s1$")["conv2d_3x3_s1"]
            probe = f"{REMOTE_DIR}/{os.path.basename(local)}"
            self.t.push(local, probe)
        fails = []
        for i in range(cycles):
            rc, _, err = self.t.run("rmmod etnaviv && sleep 1 && modprobe etnaviv && sleep 2")
            if rc != 0:
                fails.append(f"cycle {i}: rmmod/modprobe failed: {err.strip()[-200:]}")
                break
            _, dm, _ = self.t.run("dmesg | grep -i etnaviv | tail -n 20")
            _, rev = parse_etnaviv_probe(dm)
            rc, rep, err = self.run_perf(f"reload{i}", [probe], 3, 1, timeout=300)
            res = teflon_results(rep)
            placement, detail = classify_probe(res[0] if res else None, parse_teflon_support(err))
            errs = self.check_dmesg(f"reload {i}")
            if rev in ("", "0") or placement != "NPU" or errs:
                fails.append(f"cycle {i}: revision {rev or '?'}, probe {placement} {detail}, kernel errors {len(errs)}")
        return {"cycles": cycles, "verdict": "PASS" if not fails else "FAIL", "details": fails}

    def gem_count(self):
        """Live etnaviv GEM objects, or None when debugfs cannot be read (never 0 in that case)."""
        _, out, _ = self.t.run("grep -q ' /sys/kernel/debug debugfs' /proc/mounts || "
                               "mount -t debugfs none /sys/kernel/debug 2>/dev/null; "
                               "cat /sys/kernel/debug/dri/*/gem 2>/dev/null")
        totals = re.findall(r"Total (\d+) objects", out)
        return max(map(int, totals)) if totals else None  # the same device appears under several names


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def incomplete_reasons(report):
    """Things that keep a run from counting as a full pass (not failures)."""
    reasons = []
    for p in report.get("ops", []):
        if p.get("verdict") != "FAIL" and not p.get("teflon_log", True):
            reasons.append(f"op {p['name']}: no Teflon support table (placement from IRQs only)")
        want = report.get("op_iters")
        if want and p.get("samples") is not None and p["samples"] < want:
            reasons.append(f"op {p['name']}: {p['samples']}/{want} timed iterations")
    for m in report.get("models", []):
        if m.get("verdict") == "SKIP":
            reasons.append(f"model {m['name']}: not run ({m.get('details', '')})")
        want = report.get("iters")
        for r in m.get("runs", []):
            if want and r.get("samples") is not None and r["samples"] < want:
                reasons.append(f"model {m['name']}: {r['samples']}/{want} timed iterations")
    for s in report.get("switch", []):
        if s.get("verdict") == "SKIP":
            reasons.append(f"switch {'/'.join(s['pair'])}: not run ({s.get('details', '')})")
    if (report.get("reload") or {}).get("verdict") == "SKIP":
        reasons.append("reload: not run (" + "; ".join(report["reload"].get("details", [])) + ")")
    if "gem_before" in report and None in (report["gem_before"], report.get("gem_after")):
        reasons.append("leak: GEM object count not readable (debugfs)")
    return reasons


def gem_leaked(report):
    before, after = report.get("gem_before"), report.get("gem_after")
    return before is not None and after is not None and after > before


def overall(report):
    """PASS, FAIL, or INCOMPLETE (nothing failed, but something required did not run)."""
    pf = report.get("preflight") or {}
    failed = not pf.get("ok", False)
    failed |= any(p["verdict"] in ("FAIL", "ERROR") for p in report.get("ops", []))
    failed |= any(m["verdict"] == "FAIL" for m in report.get("models", []))
    failed |= any(s["verdict"] == "FAIL" for s in report.get("switch", []))
    failed |= (report.get("reload") or {}).get("verdict") == "FAIL"
    failed |= bool(report.get("kernel_errors"))
    failed |= bool(report.get("regressions"))
    failed |= gem_leaked(report)
    # a filter that matches nothing must not read as a pass
    if report.get("only") and {"ops", "models"} & set(report.get("stages", [])):
        failed |= not (report.get("ops") or report.get("models"))
    if failed:
        return "FAIL"
    return "INCOMPLETE" if incomplete_reasons(report) else "PASS"


def _det(v):
    return {True: "yes", False: "**NO**"}.get(v, "-")


def write_markdown(report, path):
    pf = report.get("preflight") or {}
    prof = pf.get("profile") or {}
    L = [f"# NPU sweep: {pf.get('board')} ({pf.get('dt_model')})", "",
         f"- Date: {report['date']}",
         f"- Kernel: `{pf.get('kernel')}`",
         f"- NPU: GC{pf.get('gpu_model')} rev {pf.get('gpu_revision')}"
         + (f" (profile: {prof.get('nn_cores')} NN / {prof.get('tp_cores')} TP cores, Mesa patches "
            f"{', '.join(prof.get('mesa_patches') or []) or 'none'})" if prof else ""),
         f"- Teflon: `{json.dumps(report.get('teflon_lib', {}))}`",
         f"- **Overall: {report['overall']}**", ""]
    if pf.get("checks"):
        L += ["## Preflight", "", "| Check | OK | Value |", "| --- | --- | --- |"]
        for k, v in pf["checks"].items():
            mark = "yes" if v["ok"] else ("**NO**" if v["required"] else "no (info)")
            L.append(f"| {k} | {mark} | `{str(v['value'])[:120]}` |")
        L.append("")
    if report.get("ops"):
        L += ["## Operator map (single-op probes)", "",
              "Placement: NPU = Teflon claimed every node and the NPU raised IRQs; CLAIMED = claimed, "
              "no IRQ (Mesa CPU-staged); PARTIAL = some nodes on the CPU; CPU = Teflon declined it; "
              "WRONG = claimed but output differs from the CPU, or differs between invokes or runs. "
              "Cosine and max diff are the worst invoke (warmup included) over all runs.", "",
              "| Probe | TFLite op | Expect | Placement | Verdict | IRQs | Cosine | 1st invoke | Max diff | Same each invoke | ms | Declined by / detail |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for p in report["ops"]:
            lat = p.get("latency_ms")
            L.append("| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
                p["name"], p["op"], p.get("expect", "-"), p["placement"], p["verdict"],
                p.get("irq_delta", "-"), p.get("cosine", "-"), p.get("first_cosine", "-"), p.get("max_diff", "-"),
                _det(p.get("deterministic")),
                f"{lat:.3f}" if isinstance(lat, (int, float)) else "-",
                p.get("detail") or (p.get("declined_by") if p["placement"] == "CPU" else "") or ""))
        cpu = [p for p in report["ops"] if p["placement"] == "CPU"]
        if cpu:
            L += ["", "### Ops still on the CPU (candidates to move to the NPU)", ""]
            groups = {}
            for p in cpu:
                groups.setdefault(p.get("declined_by") or "not recorded", []).append(p["name"])
            for why, names in sorted(groups.items()):
                L.append(f"- {why}: {', '.join(names)}")
        L.append("")
    if report.get("models"):
        L += ["## Models", "",
              "Cosine and max diff: worst invoke (warmup included) of the first run; 1st invoke: the "
              "first invoke after load. Same each invoke: every invoke of every run byte-identical. "
              "Models with \"compared on\" take accuracy from the tensors feeding that op.", "",
              "| Model | Expect | Verdict | Runs | Cosine | 1st invoke | Max diff | Same each invoke | Latency (ms) | NPU IRQs | Ops on CPU | Notes |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for m in report["models"]:
            r = (m.get("runs") or [{}])[0]
            a = (m.get("compare_runs") or m.get("runs") or [{}])[0]
            lat = r.get("latency_ms")
            det = [x.get("deterministic") for x in (m.get("runs") or []) + (m.get("compare_runs") or [])]
            cpu_ops = ", ".join(f"{k}×{v}" for k, v in sorted(m.get("ops_on_cpu", {}).items())) or "-"
            note = (f"compared on inputs of {m['compare_inputs_of']}; " if m.get("compare_inputs_of") else "") + \
                m.get("details", "")
            L.append(f"| {m['name']} | {m.get('expect')} | {m['verdict']} | {len(m.get('runs') or [])} | "
                     f"{a.get('cosine', '-')} | {a.get('first_cosine', '-')} | {a.get('max_diff', '-')} | "
                     f"{_det(False if False in det else (True if det and None not in det else None))} | "
                     f"{f'{lat:.3f}' if isinstance(lat, (int, float)) else '-'} | "
                     f"{r.get('irq_delta', '-')} | {cpu_ops} | {note} |")
        L.append("")
    if report.get("switch"):
        L += ["## Model switching (one process)", ""]
        for s in report["switch"]:
            L.append(f"- {' <-> '.join(s['pair'])}: **{s['verdict']}** {s.get('details', '')}")
        L.append("")
    if report.get("reload"):
        r = report["reload"]
        L += ["## Driver reload", "", f"- {r['cycles']} cycles: **{r['verdict']}**"]
        L += [f"  - {d}" for d in r.get("details", [])]
        L.append("")
    if "gem_before" in report:
        L += ["## DRM GEM objects", "", f"- before {report['gem_before']}, after {report.get('gem_after')}", ""]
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

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=None, help="board IP or hostname (SSH)")
    ap.add_argument("--serial", default=None, metavar="TTY",
                    help="use a logged-in root shell on this serial console instead of SSH "
                         "(slow: keep to small files, e.g. --stages preflight,ops)")
    ap.add_argument("--user", default="root")
    ap.add_argument("--port", type=int, default=22)
    ap.add_argument("--matrix", default=DEFAULT_MATRIX)
    ap.add_argument("--model-dir", default=os.path.join(os.path.dirname(REPO), "downloads", "tflite-models"),
                    help="host directory with the .tflite files named in the matrix")
    ap.add_argument("--stages", default=",".join(DEFAULT_STAGES),
                    help=f"comma list from {','.join(ALL_STAGES)} (reload is also enabled by --reload N)")
    ap.add_argument("--only", default=None, help="regex on probe/model names")
    ap.add_argument("--iters", type=int, default=20, help="timed iterations per model")
    ap.add_argument("--cpu-iters", type=int, default=20,
                    help="timed iterations on the CPU reference (at most --iters); the long "
                         "repeat run needs many NPU invokes, not many CPU ones")
    ap.add_argument("--warmup", type=int, default=3)
    ap.add_argument("--op-iters", type=int, default=5, help="timed iterations per op probe")
    ap.add_argument("--switch-rounds", type=int, default=3)
    ap.add_argument("--repeat", type=int, default=1, metavar="N",
                    help="run every op probe and model in N separate processes; a run that differs "
                         "from the others (placement or output bytes) fails")
    ap.add_argument("--reload", type=int, default=0, help="etnaviv rmmod/modprobe cycles")
    ap.add_argument("--baseline", default=None)
    ap.add_argument("--latency-slack", type=float, default=0.15)
    ap.add_argument("--save-baseline", default=None)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--force", action="store_true", help="continue after a failed preflight")
    ap.add_argument("--pin-cpu", type=int, default=7,
                    help="run on this CPU core (default 7, a Cortex-A76 on the A733); -1 = do not pin. "
                         "On a Cortex-A55 the models are 2 to 3 times slower, so without it the times vary")
    ap.add_argument("--env", action="append", default=[], metavar="KEY=VALUE",
                    help="extra environment for every on-board run, e.g. TEFLON_PER_CHANNEL=requant "
                         "or ETNA_MESA_DEBUG=ml_msgs (repeatable; recorded in the report)")
    ap.add_argument("--teflon-lib", default=None,
                    help="host path of a libteflon.so to test (e.g. from tools/mesa_npu_build.sh); it is "
                         "copied to the board's sweep directory, /usr/lib is not touched")
    ap.add_argument("--dry-run", action="store_true", help="print the ssh/scp commands only")
    args = ap.parse_args(argv)

    stages = [s.strip() for s in args.stages.split(",") if s.strip()]
    if args.reload and "reload" not in stages:
        stages.append("reload")
    unknown = [s for s in stages if s not in ALL_STAGES]
    if unknown:
        ap.error(f"unknown stage(s): {unknown}")

    with open(args.matrix) as f:
        matrix = json.load(f)
    if bool(args.host) == bool(args.serial):
        ap.error("give exactly one of --host or --serial")
    t = SerialTarget(args.serial, dry_run=args.dry_run) if args.serial else Target(args.host, args.user, args.port, args.dry_run)

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    bench = Bench(t, matrix, args, None)

    print("[preflight]")
    pf = bench.preflight()
    for k, v in pf["checks"].items():
        print(f"  {k:24s} {'ok' if v['ok'] else ('FAIL' if v['required'] else 'info')}  {str(v['value'])[:100]}")
    board = pf["board"]
    out_dir = args.out_dir or os.path.join(REPO, "logs", f"npu-sweep-{board}-{stamp}")
    bench.raw_dir = os.path.join(out_dir, "raw")
    os.makedirs(bench.raw_dir, exist_ok=True)

    for e in args.env:
        if "=" not in e:
            ap.error(f"--env needs KEY=VALUE, got {e!r}")
    report = {"schema": "npu-sweep/4", "date": stamp, "only": args.only, "repeat": args.repeat,
              "iters": args.iters, "op_iters": args.op_iters, "pin_cpu": args.pin_cpu, "host": args.host or f"serial:{args.serial}",
              "stages": stages, "env": args.env,
              "preflight": pf, "ops": [], "models": [], "switch": []}
    if not pf["ok"] and not args.force and not args.dry_run:
        print("preflight failed (use --force to continue)", file=sys.stderr)
    else:
        t.run(f"mkdir -p {REMOTE_DIR}", check=not args.dry_run)
        t.push(PERF_TOOL, f"{REMOTE_DIR}/npu_perf_compare.py")
        if args.teflon_lib:
            t.push(args.teflon_lib, f"{REMOTE_DIR}/libteflon.so")
            bench.teflon_lib = f"{REMOTE_DIR}/libteflon.so"
            with open(args.teflon_lib, "rb") as f:
                report["teflon_lib"] = {"host_path": args.teflon_lib, "md5": hashlib.md5(f.read()).hexdigest()}
            src = os.path.join(os.path.dirname(REPO), "mesa-npu")
            if os.path.isdir(os.path.join(src, ".git")):
                r = subprocess.run(["git", "-C", src, "describe", "--tags", "--always", "--dirty"],
                                   capture_output=True, text=True)
                report["teflon_lib"]["mesa_npu"] = r.stdout.strip()
        else:
            report["teflon_lib"] = {"board_path": "/usr/lib/libteflon.so"}
        pushed = {}
        if "leak" in stages:
            report["gem_before"] = bench.gem_count()
        if "ops" in stages:
            print("[ops]")
            report["ops"] = bench.ops(board, pushed)
        if "models" in stages:
            print("[models]")
            report["models"] = bench.models(board, pushed)
        if "switch" in stages:
            print("[switch]")
            report["switch"] = bench.switch(pushed)
        if "reload" in stages:
            print("[reload]")
            if not pf["checks"].get("etnaviv_is_module", {}).get("value"):
                report["reload"] = {"cycles": 0, "verdict": "SKIP",
                                    "details": ["etnaviv is built in (CONFIG_DRM_ETNAVIV=y)"]}
            else:
                report["reload"] = bench.reload(pushed, args.reload or 3)
            print(f"  {report['reload']['verdict']}")
        if "leak" in stages:
            report["gem_after"] = bench.gem_count()
        bench.check_dmesg("end")
    report["kernel_errors"] = bench.kernel_errors
    if hasattr(t, "close"):
        t.close()

    if args.baseline:
        with open(args.baseline) as f:
            report["regressions"] = compare_baseline(report, json.load(f), args.latency_slack)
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
