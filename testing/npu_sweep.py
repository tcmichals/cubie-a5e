#!/usr/bin/env python3
"""Host-side NPU test bench for Allwinner A733 (Cubie A7A/A7Z) and T527 (Cubie A5E).

Runs from the development PC over SSH. Stages:

  1. preflight   kernel release, etnaviv probe (model/revision from dmesg),
                 /dev/dri/renderD128, Mesa libteflon/libtensorflow-lite present,
                 NPU IRQ line in /proc/interrupts.
  2. models      push tools/npu_perf_compare.py and every model in the matrix
                 (testing/npu_models.json) and run each model in its own
                 process: Teflon delegate vs. CPU reference (cosine, max diff,
                 NPU IRQ delta, latency).
  3. switch      load A -> B -> A ... in ONE process (model switching inside a
                 single libteflon instance) and check the results stay stable.
  4. reload      optional (--reload N): rmmod/modprobe etnaviv N times and
                 re-run the synthetic smoke models (needs etnaviv built as a module).
  5. leak        DRM GEM object count before/after (debugfs, if mounted).

Output: logs/npu-sweep-<board>-<timestamp>/{report.json,report.md,raw/}.
With --baseline FILE the run fails if a model regresses (cosine drops,
latency rises more than --latency-slack, or an 'npu' model stops offloading).

Only Python 3 standard library is used, on both host and target.
"""

import argparse
import datetime
import json
import os
import re
import shlex
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PERF_TOOL = os.path.join(REPO, "tools", "npu_perf_compare.py")
DEFAULT_MATRIX = os.path.join(REPO, "testing", "npu_models.json")
REMOTE_DIR = "/tmp/npu-sweep"


class Target:
    def __init__(self, host, user, port, dry_run=False):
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
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        if check and p.returncode != 0:
            raise RuntimeError(f"remote command failed ({p.returncode}): {cmd}\n{p.stderr}")
        return p.returncode, p.stdout, p.stderr

    def push(self, local, remote):
        argv = ["scp", "-q", "-P", self.port] + self.ssh_opts + [local, f"{self.dest}:{remote}"]
        if self.dry_run:
            print("[dry-run]", " ".join(shlex.quote(a) for a in argv))
            return
        subprocess.run(argv, check=True, timeout=600)


def classify_board(dt_model, revision):
    m = (dt_model or "").lower()
    if "a7a" in m or "a7z" in m or "a733" in m or revision == "9202":
        return "a733"
    if "a5e" in m or "t527" in m or "a527" in m or revision == "9003":
        return "t527"
    return "unknown"


def preflight(t):
    checks = {}
    _, out, _ = t.run("uname -r; cat /proc/device-tree/model 2>/dev/null | tr -d '\\0'; echo")
    lines = out.splitlines() + ["", ""]
    checks["kernel"] = lines[0].strip()
    checks["dt_model"] = lines[1].strip()

    _, out, _ = t.run("dmesg | grep -i etnaviv | tail -n 20")
    checks["etnaviv_dmesg"] = out.strip().splitlines()
    m = re.findall(r"model: GC([0-9a-fA-F]+), revision: ([0-9a-fA-F]+)", out)
    checks["gpu_model"], checks["gpu_revision"] = (m[-1] if m else ("", ""))

    rc, _, _ = t.run("test -c /dev/dri/renderD128")
    checks["render_node"] = rc == 0
    rc, _, _ = t.run("test -f /usr/lib/libteflon.so && test -f /usr/lib/libtensorflow-lite.so")
    checks["teflon_libs"] = rc == 0
    _, out, _ = t.run("grep -iE 'etnaviv|npu|3600000|7122000' /proc/interrupts | head -n 3")
    checks["npu_irq_line"] = out.strip()
    _, out, _ = t.run("python3 --version 2>&1")
    checks["python"] = out.strip()

    checks["board"] = classify_board(checks["dt_model"], checks["gpu_revision"])
    checks["ok"] = bool(checks["render_node"] and checks["teflon_libs"]
                        and checks["gpu_revision"] and checks["python"].startswith("Python 3"))
    return checks


def gem_count(t):
    rc, out, _ = t.run("cat /sys/kernel/debug/dri/*/gem 2>/dev/null | wc -l")
    try:
        return int(out.strip()) if rc == 0 and out.strip() else None
    except ValueError:
        return None


def run_perf(t, raw_dir, tag, model_paths, synthetic, iters, warmup):
    remote_json = f"{REMOTE_DIR}/{tag}.json"
    cmd = [f"python3 {REMOTE_DIR}/npu_perf_compare.py", "--backends teflon,cpu",
           "--cpu-threads 1", f"--iters {iters}", f"--warmup {warmup}",
           f"--label {shlex.quote(tag)}", f"--out {remote_json}"]
    if not synthetic:
        cmd.append("--no-synthetic")
    for mp in model_paths:
        cmd.append(f"--model {shlex.quote(mp)}")
    rc, out, err = t.run(" ".join(cmd), timeout=1800)
    with open(os.path.join(raw_dir, f"{tag}.log"), "w") as f:
        f.write(out + "\n--- stderr ---\n" + err)
    _, js, _ = t.run(f"cat {remote_json}")
    try:
        report = json.loads(js) if js else {}
    except json.JSONDecodeError:
        report = {}
    with open(os.path.join(raw_dir, f"{tag}.json"), "w") as f:
        json.dump(report, f, indent=2)
    return rc, report


def teflon_results(report):
    return [r for r in report.get("results", []) if r.get("backend") == "teflon"]


def evaluate(entry, board, results):
    """Return (verdict, details) for one matrix entry from its teflon results."""
    if not results:
        return "FAIL", "no teflon result (load or run error)"
    worst = None
    for r in results:
        if r.get("status") != "ok":
            return "FAIL", r.get("error", "error")
        acc = r.get("accuracy") or {}
        cos = acc.get("cosine")
        lat = (r.get("latency_ms") or {}).get("mean")
        off = r.get("npu_offloaded", r.get("npu_irq_delta", 0) > 0)
        problems = []
        if cos is not None and cos < entry.get("min_cosine", 0.99):
            problems.append(f"cosine {cos} < {entry.get('min_cosine')}")
        if entry.get("expect") == "npu" and not off:
            problems.append("no NPU IRQ (CPU fallback)")
        limit = (entry.get("max_latency_ms") or {}).get(board)
        if limit and lat and lat > limit:
            problems.append(f"latency {lat:.2f} ms > {limit} ms")
        if problems:
            worst = "; ".join(problems)
            break
    if worst is None:
        return "PASS", ""
    if entry.get("expect") in ("partial", "cpu"):
        return "KNOWN-GAP", worst
    return "FAIL", worst


def summarize(results):
    out = []
    for r in results:
        acc = r.get("accuracy") or {}
        out.append({
            "workload": r.get("workload"),
            "status": r.get("status"),
            "cosine": acc.get("cosine"),
            "max_diff": acc.get("max_diff"),
            "latency_ms": (r.get("latency_ms") or {}).get("mean"),
            "irq_delta": r.get("npu_irq_delta"),
            "error": r.get("error"),
        })
    return out


def compare_baseline(report, baseline, slack):
    regressions = []
    base = {m["name"]: m for m in baseline.get("models", [])}
    for m in report["models"]:
        b = base.get(m["name"])
        if not b or b["verdict"] != "PASS":
            continue
        if m["verdict"] != "PASS":
            regressions.append(f"{m['name']}: was PASS, now {m['verdict']} ({m['details']})")
            continue
        for cur, old in zip(m["runs"], b["runs"]):
            if old.get("cosine") and cur.get("cosine") is not None and cur["cosine"] < old["cosine"] - 1e-4:
                regressions.append(f"{m['name']}/{cur['workload']}: cosine {old['cosine']} -> {cur['cosine']}")
            if old.get("latency_ms") and cur.get("latency_ms") and cur["latency_ms"] > old["latency_ms"] * (1 + slack):
                regressions.append(f"{m['name']}/{cur['workload']}: latency {old['latency_ms']:.3f} -> {cur['latency_ms']:.3f} ms")
    return regressions


def write_markdown(report, path):
    pf = report["preflight"]
    L = [f"# NPU sweep: {pf.get('board')} ({pf.get('dt_model')})", "",
         f"- Date: {report['date']}",
         f"- Kernel: `{pf.get('kernel')}`",
         f"- NPU: GC{pf.get('gpu_model')} rev {pf.get('gpu_revision')}",
         f"- Preflight: {'PASS' if pf.get('ok') else 'FAIL'}", "",
         "## Models", "",
         "| Model | Expect | Verdict | Workload | Cosine | Max diff | Latency (ms) | NPU IRQs | Notes |",
         "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for m in report["models"]:
        runs = m["runs"] or [{}]
        for i, r in enumerate(runs):
            lat = r.get("latency_ms")
            L.append("| {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
                m["name"] if i == 0 else "", m["expect"] if i == 0 else "",
                m["verdict"] if i == 0 else "", r.get("workload", "-"),
                r.get("cosine", "-"), r.get("max_diff", "-"),
                f"{lat:.3f}" if isinstance(lat, (int, float)) else "-",
                r.get("irq_delta", "-"), (m["details"] if i == 0 else "") or (r.get("error") or "")))
    if report.get("switch"):
        s = report["switch"]
        L += ["", "## Model switching (single process)", "",
              f"- Sequence: {' -> '.join(s['sequence'])}",
              f"- Verdict: {s['verdict']} {s.get('details', '')}"]
    if report.get("reload"):
        r = report["reload"]
        L += ["", "## Driver reload", "", f"- Cycles: {r['cycles']}, verdict: {r['verdict']} {r.get('details', '')}"]
    L += ["", "## DRM GEM objects", "",
          f"- Before: {report['gem_before']}, after: {report['gem_after']}"]
    if report.get("regressions") is not None:
        L += ["", "## Baseline regressions", ""]
        L += [f"- {x}" for x in report["regressions"]] or ["- none"]
    L += ["", f"**Overall: {report['overall']}**", ""]
    with open(path, "w") as f:
        f.write("\n".join(L))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", required=True, help="board IP or hostname")
    ap.add_argument("--user", default="root")
    ap.add_argument("--port", type=int, default=22)
    ap.add_argument("--matrix", default=DEFAULT_MATRIX)
    ap.add_argument("--model-dir", default=os.path.join(os.path.dirname(REPO), "downloads", "tflite-models"),
                    help="host directory holding the .tflite files named in the matrix")
    ap.add_argument("--only", default=None, help="regex: only run matrix entries whose name matches")
    ap.add_argument("--iters", type=int, default=20)
    ap.add_argument("--warmup", type=int, default=3)
    ap.add_argument("--switch-rounds", type=int, default=3, help="A->B->A rounds in one process (0 = skip)")
    ap.add_argument("--reload", type=int, default=0, help="etnaviv rmmod/modprobe cycles (0 = skip)")
    ap.add_argument("--baseline", default=None, help="baseline report.json to compare against")
    ap.add_argument("--latency-slack", type=float, default=0.15, help="allowed latency increase vs baseline")
    ap.add_argument("--save-baseline", default=None, help="also write this run as a baseline file")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--dry-run", action="store_true", help="print the ssh/scp commands only")
    args = ap.parse_args()

    t = Target(args.host, args.user, args.port, args.dry_run)
    with open(args.matrix) as f:
        matrix = json.load(f)["models"]
    if args.only:
        matrix = [m for m in matrix if re.search(args.only, m["name"])]

    print("[1/5] preflight")
    pf = preflight(t)
    board = pf["board"]
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = args.out_dir or os.path.join(REPO, "logs", f"npu-sweep-{board}-{stamp}")
    raw_dir = os.path.join(out_dir, "raw")
    os.makedirs(raw_dir, exist_ok=True)
    report = {"schema": "npu-sweep/1", "date": stamp, "preflight": pf, "models": []}
    if not pf["ok"] and not args.dry_run:
        print(json.dumps(pf, indent=2))
        print("preflight failed; see report", file=sys.stderr)

    t.run(f"mkdir -p {REMOTE_DIR}", check=not args.dry_run)
    t.push(PERF_TOOL, f"{REMOTE_DIR}/npu_perf_compare.py")
    report["gem_before"] = gem_count(t)

    print("[2/5] models (one process per model)")
    pushed = {}
    for entry in matrix:
        if board not in entry.get("boards", []) and board != "unknown":
            continue
        remote_models, synthetic = [], entry.get("file") is None
        if not synthetic:
            local = os.path.join(args.model_dir, entry["file"])
            if not os.path.exists(local):
                report["models"].append({"name": entry["name"], "expect": entry.get("expect"),
                                         "verdict": "SKIP", "details": f"missing {local}", "runs": []})
                print(f"  {entry['name']}: SKIP (missing {local})")
                continue
            remote = f"{REMOTE_DIR}/{entry['file']}"
            t.push(local, remote)
            pushed[entry["name"]] = remote
            remote_models = [remote]
        rc, rep = run_perf(t, raw_dir, entry["name"], remote_models, synthetic, args.iters, args.warmup)
        res = teflon_results(rep)
        verdict, details = evaluate(entry, board, res)
        if rc != 0 and verdict == "PASS":
            verdict, details = "FAIL", f"tool exit code {rc}"
        report["models"].append({"name": entry["name"], "expect": entry.get("expect"),
                                 "features": entry.get("features", []), "verdict": verdict,
                                 "details": details, "runs": summarize(res)})
        print(f"  {entry['name']}: {verdict} {details}")

    print("[3/5] model switching")
    passing = [n for n in pushed if any(m["name"] == n and m["verdict"] == "PASS" for m in report["models"])]
    if args.switch_rounds and len(passing) >= 2:
        a, b = passing[0], passing[1]
        seq = []
        for _ in range(args.switch_rounds):
            seq += [a, b]
        seq.append(a)
        rc, rep = run_perf(t, raw_dir, "switch", [pushed[n] for n in seq], False, max(3, args.iters // 4), 1)
        res = teflon_results(rep)
        bad = [r for r in res if r.get("status") != "ok"
               or ((r.get("accuracy") or {}).get("cosine") or 0) < 0.99]
        # the same model must give the same cosine every time it is loaded
        by_name = {}
        for r in res:
            by_name.setdefault(r.get("workload"), set()).add((r.get("accuracy") or {}).get("cosine"))
        unstable = [k for k, v in by_name.items() if len(v) > 1]
        verdict = "PASS" if len(res) == len(seq) and not bad and not unstable else "FAIL"
        report["switch"] = {"sequence": seq, "verdict": verdict,
                            "details": f"{len(res)}/{len(seq)} runs, bad={len(bad)}, unstable={unstable}"}
        print(f"  switch: {verdict}")
    else:
        print("  switch: skipped (need two passing file models)")

    print("[4/5] driver reload")
    if args.reload:
        fails = 0
        for i in range(args.reload):
            t.run("rmmod etnaviv && sleep 1 && modprobe etnaviv && sleep 2")
            rc, rep = run_perf(t, raw_dir, f"reload{i}", [], True, 3, 1)
            v, _ = evaluate({"expect": "npu", "min_cosine": 0.99}, board, teflon_results(rep))
            fails += v != "PASS"
        _, dm, _ = t.run("dmesg | grep -i etnaviv | tail -n 5")
        report["reload"] = {"cycles": args.reload, "verdict": "PASS" if not fails else "FAIL",
                            "details": f"{fails} failing cycles; last dmesg: {dm.strip()[-300:]}"}
        print(f"  reload: {report['reload']['verdict']}")

    print("[5/5] leak check")
    report["gem_after"] = gem_count(t)

    failed = [m for m in report["models"] if m["verdict"] == "FAIL"]
    if report.get("switch", {}).get("verdict") == "FAIL" or report.get("reload", {}).get("verdict") == "FAIL":
        failed.append("stress")
    if args.baseline:
        with open(args.baseline) as f:
            report["regressions"] = compare_baseline(report, json.load(f), args.latency_slack)
        if report["regressions"]:
            failed.append("regression")
    report["overall"] = "PASS" if pf["ok"] and not failed else "FAIL"

    with open(os.path.join(out_dir, "report.json"), "w") as f:
        json.dump(report, f, indent=2)
    write_markdown(report, os.path.join(out_dir, "report.md"))
    if args.save_baseline:
        with open(args.save_baseline, "w") as f:
            json.dump(report, f, indent=2)
    print(f"\nOverall: {report['overall']}  ->  {out_dir}/report.md")
    return 0 if report["overall"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
