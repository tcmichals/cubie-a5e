#!/usr/bin/env python3
"""Offline tests for the NPU test bench (no board needed).

  python3 -m unittest testing/test_npu_sweep.py -v

test_probes_run_on_tflite_cpu also loads every probe model in the real aarch64
TFLite 2.11 from the A7A Buildroot target under qemu-aarch64, when both exist
(read only: nothing is built or changed in bld.a7a).
"""

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import npu_op_probes  # noqa: E402
import npu_sweep  # noqa: E402

SYSROOT = os.path.join(os.path.dirname(REPO), "bld.a7a", "target")

TEFLON_LOG = """\
idx type            ver support     inputs
================================================================================================
  0 CONV            v1  supported   in: 0(u8) 1(u8) 2(i32) out: 3(u8)
  1 MAXPOOL         v1  unsupported in: 3(u8) out: 4(u8)
  2 CONV            v1  supported   in: 4(u8) 5(u8) 6(i32) out: 7(u8)
teflon: compiling graph: 8 tensors 2 operations
idx type            ver support     inputs
  0 CONV            v1  supported   in: 0(u8) 1(u8) 2(i32) out: 3(u8)
"""


def teflon_result(cos=1.0, irq=7, status="ok", max_diff=0, lat=1.0):
    return {"workload": "w", "backend": "teflon", "status": status, "npu_irq_delta": irq,
            "npu_offloaded": irq > 0, "latency_ms": {"mean": lat},
            "accuracy": {"cosine": cos, "max_diff": max_diff}}


class ProbeModels(unittest.TestCase):
    def test_all_probes_build_with_tflite_identifier(self):
        for p in npu_op_probes.build_probes():
            data = p["data"]
            self.assertEqual(data[4:8], b"TFL3", p["name"])
            root = struct.unpack_from("<I", data, 0)[0]
            self.assertLess(root, len(data), p["name"])
            self.assertEqual(len(data) % 4, 0, p["name"])

    def test_matrix_and_probes_agree(self):
        with open(npu_sweep.DEFAULT_MATRIX) as f:
            matrix = json.load(f)
        names = [e["name"] for e in matrix["op_probes"]]
        self.assertEqual(sorted(names), sorted(npu_op_probes.PROBES), "matrix op_probes != npu_op_probes.PROBES")
        for e in matrix["op_probes"]:
            self.assertEqual(e["op"], npu_op_probes.PROBES[e["name"]][0], e["name"])
            for board, exp in e["expect"].items():
                self.assertIn(board, matrix["boards"])
                self.assertIn(exp, ("npu", "claimed", "partial", "cpu", "unknown"), e["name"])
                if exp in ("cpu", "partial"):
                    self.assertTrue(npu_sweep.declined_by(e, board), f"{e['name']}: cpu without declined_by")

    @unittest.skipUnless(shutil.which("qemu-aarch64") and os.path.exists(
        os.path.join(SYSROOT, "usr/lib/libtensorflow-lite.so")), "qemu-aarch64 or bld.a7a target missing")
    def test_probes_run_on_tflite_cpu(self):
        tmp = tempfile.mkdtemp(prefix="npu-probes-", dir=HERE)
        try:
            npu_op_probes.write_probes(tmp)
            script = os.path.join(tmp, "run.py")
            with open(script, "w") as f:
                f.write(
                    "import sys, glob, os\n"
                    "sys.path.insert(0, sys.argv[1])\n"
                    "import npu_perf_compare as p\n"
                    "rt = p.TFLiteRuntime(sys.argv[2])\n"
                    "for m in sorted(glob.glob(sys.argv[3] + '/*.tflite')):\n"
                    "    o = rt.run(open(m, 'rb').read(), use_teflon=False, warmup=0, iters=1)['outputs'][0]\n"
                    "    print(os.path.basename(m), len(set(o)))\n")
            out = subprocess.run(
                ["qemu-aarch64", "-L", SYSROOT, os.path.join(SYSROOT, "usr/bin/python3"), script,
                 os.path.join(REPO, "tools"), os.path.join(SYSROOT, "usr/lib/libtensorflow-lite.so"), tmp],
                capture_output=True, text=True, timeout=900)
            self.assertEqual(out.returncode, 0, out.stderr[-2000:])
            rows = [ln.split() for ln in out.stdout.splitlines() if ln.startswith("probe_")]
            self.assertEqual(len(rows), len(npu_op_probes.PROBES))
            for name, distinct in rows:
                self.assertGreaterEqual(int(distinct), 8, f"{name}: output nearly constant, weak test")
        finally:
            shutil.rmtree(tmp)


class Parsers(unittest.TestCase):
    def test_teflon_tables(self):
        t = npu_sweep.parse_teflon_support(TEFLON_LOG)
        self.assertEqual(len(t), 2)
        self.assertEqual(t[0][1], (1, "MAXPOOL", 1, False))
        self.assertEqual(npu_sweep.op_breakdown(t), {"CONV": {"npu": 2, "cpu": 0}, "MAXPOOL": {"npu": 0, "cpu": 1}})
        self.assertEqual(npu_sweep.parse_teflon_support(""), [])

    def test_etnaviv_probe_and_board(self):
        dm = "etnaviv-gpu 3600000.npu: model: GC9000, revision: 9202\n"
        self.assertEqual(npu_sweep.parse_etnaviv_probe(dm), ("9000", "9202"))
        self.assertEqual(npu_sweep.classify_board("Radxa Cubie A7A", ""), "a733")
        self.assertEqual(npu_sweep.classify_board("", "9003"), "t527")
        self.assertEqual(npu_sweep.classify_board("x", "1"), "unknown")

    def test_dmesg(self):
        lines = ["a", "b", "etnaviv-gpu 3600000.npu: MMU fault status 0x2", "c"]
        self.assertEqual(npu_sweep.lines_after(lines, "b"), lines[2:])
        self.assertEqual(npu_sweep.lines_after(lines, "gone"), lines)
        self.assertEqual(npu_sweep.dmesg_errors(lines), [lines[2]])
        self.assertEqual(npu_sweep.dmesg_errors(["etnaviv-gpu 3600000.npu: model: GC9000, revision: 9202"]), [])


class Verdicts(unittest.TestCase):
    def test_classify_probe(self):
        sup = [[(0, "CONV", 1, True)]]
        unsup = [[(0, "MAXPOOL", 1, False)]]
        self.assertEqual(npu_sweep.classify_probe(teflon_result(), sup)[0], "NPU")
        self.assertEqual(npu_sweep.classify_probe(teflon_result(irq=0), sup)[0], "CLAIMED")
        self.assertEqual(npu_sweep.classify_probe(teflon_result(irq=0), unsup)[0], "CPU")
        self.assertEqual(npu_sweep.classify_probe(teflon_result(cos=0.5), sup)[0], "WRONG")
        self.assertEqual(npu_sweep.classify_probe(teflon_result(max_diff=9), sup)[0], "WRONG")
        self.assertEqual(npu_sweep.classify_probe(teflon_result(status="error"), sup)[0], "ERROR")
        self.assertEqual(npu_sweep.classify_probe(None, sup)[0], "ERROR")
        mixed = [[(0, "CONV", 1, True), (1, "ADD", 1, False)]]
        self.assertEqual(npu_sweep.classify_probe(teflon_result(), mixed), ("PARTIAL", "on the CPU: ADD"))
        # no verbose log: fall back to IRQs
        self.assertEqual(npu_sweep.classify_probe(teflon_result(), [])[0], "NPU")
        self.assertEqual(npu_sweep.classify_probe(teflon_result(irq=0), [])[0], "CPU")

    def test_probe_verdict(self):
        v = npu_sweep.probe_verdict
        self.assertEqual(v("npu", "NPU"), "PASS")
        self.assertEqual(v("npu", "CPU"), "FAIL")
        self.assertEqual(v("npu", "CLAIMED"), "FAIL")
        self.assertEqual(v("claimed", "CLAIMED"), "PASS")
        self.assertEqual(v("cpu", "CPU"), "KNOWN-GAP")
        self.assertEqual(v("cpu", "NPU"), "NEW")
        self.assertEqual(v("cpu", "WRONG"), "FAIL")
        self.assertEqual(v("unknown", "CPU"), "MEASURED")
        self.assertEqual(v("partial", "PARTIAL"), "KNOWN-GAP")
        self.assertEqual(v("partial", "NPU"), "NEW")
        self.assertEqual(v("partial", "CPU"), "FAIL")

    def test_evaluate_model(self):
        e = {"expect": "npu", "min_cosine": 0.999, "max_latency_ms": {"a733": 6.0}}
        self.assertEqual(npu_sweep.evaluate_model(e, "a733", [teflon_result(lat=5.0)])[0], "PASS")
        self.assertEqual(npu_sweep.evaluate_model(e, "a733", [teflon_result(lat=7.0)])[0], "FAIL")
        self.assertEqual(npu_sweep.evaluate_model(e, "a733", [teflon_result(irq=0)])[0], "FAIL")
        self.assertEqual(npu_sweep.evaluate_model(dict(e, expect="partial"), "a733", [teflon_result(irq=0)])[0], "KNOWN-GAP")
        self.assertEqual(npu_sweep.evaluate_model(e, "a733", [])[0], "FAIL")
        # wrong output fails even when the model is only expected to run partly on the NPU
        self.assertEqual(npu_sweep.evaluate_model(dict(e, expect="partial"), "a733", [teflon_result(cos=0.24)])[0], "FAIL")

    def test_compare_baseline(self):
        base = {"ops": [{"name": "add", "placement": "NPU"}, {"name": "mul", "placement": "CPU"}],
                "models": [{"name": "m", "verdict": "PASS", "runs": [{"cosine": 1.0, "latency_ms": 5.0}],
                            "ops_on_cpu": {"MAXPOOL": 1}}]}
        cur = {"ops": [{"name": "add", "placement": "CPU"}, {"name": "mul", "placement": "NPU"}],
               "models": [{"name": "m", "verdict": "PASS", "details": "",
                           "runs": [{"cosine": 0.99, "latency_ms": 6.0}], "ops_on_cpu": {"MAXPOOL": 1, "ADD": 3}}]}
        r = npu_sweep.compare_baseline(cur, base, 0.15)
        self.assertEqual(len(r), 4, r)     # add fell back, cosine, latency, new CPU op
        self.assertEqual(npu_sweep.compare_baseline(base, base, 0.15), [])


class FakeBoard:
    """Stands in for Target: answers the commands npu_sweep sends to an A7A."""

    def __init__(self, *a, **k):
        self.files = {}
        self.dmesg = ["[ 1.0] etnaviv-gpu 3600000.npu: model: GC9000, revision: 9202"]

    def push(self, local, remote):
        self.files[remote] = local

    def run(self, cmd, timeout=600, check=False):
        if cmd.startswith("uname -r"):
            return 0, "7.1.0\nRadxa Cubie A7A\n", ""
        if cmd == "dmesg":
            return 0, "\n".join(self.dmesg) + "\n", ""
        if cmd.startswith("dmesg | grep -i etnaviv"):
            return 0, self.dmesg[0] + "\n", ""
        if "readlink" in cmd:
            return 0, "etnaviv\n", ""
        if "config.gz" in cmd:
            return 0, "CONFIG_DRM_ETNAVIV=y\n", ""
        if cmd.startswith("python3 --version"):
            return 0, "Python 3.14.4\n", ""
        if "/proc/interrupts" in cmd:
            return 0, " 65: 100 GICv3 97 Level 3600000.npu\n", ""
        if "TEFLON_DEBUG" in cmd:
            model = cmd.split("--model ")[1].split()[0]
            name = os.path.basename(model).replace(".tflite", "")
            self.last = name
            on_npu = "conv" in name or "mobilenet" in name
            if "maxpool" in name:                 # simulate a kernel fault on one probe
                self.dmesg.append("[ 9.0] etnaviv-gpu 3600000.npu: MMU fault status 0x00000002")
            op = "CONV" if on_npu else "MAXPOOL"
            log = f"  0 {op:15s} v1  {'supported' if on_npu else 'unsupported'} in: 0(u8) out: 1(u8)\n"
            n_models = cmd.count("--model ")
            self.report = {"results": [teflon_result(irq=5 if on_npu else 0, lat=1.0)] * n_models}
            return 0, "", log
        if cmd.startswith("cat /tmp/npu-sweep/") and cmd.endswith(".json 2>/dev/null"):
            return 0, json.dumps(self.report), ""
        if "debug/dri" in cmd:
            return 0, "12\n", ""
        return 0, "", ""


class EndToEnd(unittest.TestCase):
    def test_main_with_fake_board(self):
        out = tempfile.mkdtemp(prefix="npu-sweep-test-", dir=HERE)
        try:
            with mock.patch.object(npu_sweep, "Target", FakeBoard):
                rc = npu_sweep.main(["--host", "fake", "--out-dir", out, "--model-dir", out,
                                     "--only", "conv2d_3x3_s1|maxpool_2x2_s2|relu6$"])
            rep = json.load(open(os.path.join(out, "report.json")))
            ops = {p["name"]: p for p in rep["ops"]}
            self.assertEqual(rep["preflight"]["board"], "a733")
            self.assertTrue(rep["preflight"]["ok"])
            self.assertEqual(ops["conv2d_3x3_s1"]["placement"], "NPU")
            self.assertEqual(ops["conv2d_3x3_s1"]["verdict"], "PASS")
            self.assertEqual(ops["relu6"]["verdict"], "KNOWN-GAP")
            self.assertEqual(ops["maxpool_2x2_s2"]["verdict"], "FAIL")    # kernel fault
            self.assertEqual(rep["overall"], "FAIL")
            self.assertEqual(rc, 1)
            md = open(os.path.join(out, "report.md")).read()
            self.assertIn("Ops still on the CPU", md)
            self.assertIn("MMU fault", md)
        finally:
            shutil.rmtree(out)


class FakeSerialPort:
    """Pretends to be a root shell on a serial console: every line written is run
    by /bin/sh in a sandbox directory (/tmp/npu-sweep and the printk file are
    redirected there), and the output is returned with CRLF line ends."""

    def __init__(self, sandbox):
        self.sandbox = sandbox
        self.pending = b"# "
        os.makedirs(os.path.join(sandbox, "npu-sweep"), exist_ok=True)
        with open(os.path.join(sandbox, "printk"), "w") as f:
            f.write("7\t4\t1\t7\n")

    def write(self, data):
        for line in data.decode().splitlines():
            line = line.replace("/tmp/npu-sweep", os.path.join(self.sandbox, "npu-sweep"))
            line = line.replace("/proc/sys/kernel/printk", os.path.join(self.sandbox, "printk"))
            if line.strip() in ("", "stty -echo", "stty echo") or line.startswith("stty -echo;"):
                self.pending += b"\r\n# "
                continue
            out = subprocess.run(["/bin/sh", "-c", line], capture_output=True).stdout
            self.pending += out.replace(b"\n", b"\r\n") + b"# "

    def read(self, n):
        data, self.pending = self.pending[:n], self.pending[n:]
        return data

    def reset_input_buffer(self):
        self.pending = b""

    def close(self):
        pass


class SerialTransport(unittest.TestCase):
    def test_run_push_and_printk_restore(self):
        sandbox = tempfile.mkdtemp(prefix="npu-serial-", dir=HERE)
        try:
            port = FakeSerialPort(sandbox)
            fake_mod = mock.MagicMock()
            fake_mod.Serial.return_value = port
            with mock.patch.dict(sys.modules, {"serial": fake_mod}):
                t = npu_sweep.SerialTarget("/dev/fake")
                self.assertEqual(open(os.path.join(sandbox, "printk")).read().split()[0], "1")
                self.assertEqual(t.run("echo hello; echo world"), (0, "hello\nworld\n", ""))  # same as ssh
                rc, out, err = t.run("ls /definitely/missing")
                self.assertNotEqual(rc, 0)
                self.assertIn("missing", err)
                src = os.path.join(sandbox, "blob.bin")
                with open(src, "wb") as f:
                    f.write(bytes(range(256)) * 300)    # > 64 KB: xz-packed, several chunks
                t.push(src, "/tmp/npu-sweep/blob.bin")
                with open(os.path.join(sandbox, "npu-sweep", "blob.bin"), "rb") as f:
                    self.assertEqual(f.read(), bytes(range(256)) * 300)
                t.close()
                self.assertEqual(open(os.path.join(sandbox, "printk")).read().split()[0], "7")
        finally:
            shutil.rmtree(sandbox)


class HonestVerdicts(unittest.TestCase):
    """The run must not PASS when something required did not run."""

    def base(self):
        return {"preflight": {"ok": True}, "stages": ["preflight", "ops", "models"], "iters": 20, "op_iters": 5,
                "ops": [{"name": "add", "verdict": "PASS", "placement": "NPU", "teflon_log": True, "samples": 5}],
                "models": [{"name": "m", "verdict": "PASS", "runs": [{"samples": 20}]}], "switch": []}

    def test_pass(self):
        self.assertEqual(npu_sweep.overall(self.base()), "PASS")

    def test_skipped_model_is_incomplete(self):
        r = self.base()
        r["models"][0].update(verdict="SKIP", details="missing m.tflite")
        self.assertEqual(npu_sweep.overall(r), "INCOMPLETE")
        self.assertIn("not run", npu_sweep.incomplete_reasons(r)[0])

    def test_short_iterations_are_incomplete(self):
        r = self.base()
        r["ops"][0]["samples"] = 3
        self.assertEqual(npu_sweep.overall(r), "INCOMPLETE")
        r = self.base()
        r["models"][0]["runs"][0]["samples"] = 10
        self.assertEqual(npu_sweep.overall(r), "INCOMPLETE")

    def test_no_teflon_table_is_incomplete(self):
        r = self.base()
        r["ops"][0]["teflon_log"] = False
        self.assertEqual(npu_sweep.overall(r), "INCOMPLETE")

    def test_fail_beats_incomplete(self):
        r = self.base()
        r["models"][0]["verdict"] = "SKIP"
        r["ops"][0]["verdict"] = "FAIL"
        self.assertEqual(npu_sweep.overall(r), "FAIL")
        r = self.base()
        r["preflight"]["ok"] = False
        self.assertEqual(npu_sweep.overall(r), "FAIL")

    def test_baseline_entries_missing_from_run(self):
        base = {"ops": [{"name": "add", "placement": "NPU"}, {"name": "sub", "placement": "NPU"}],
                "models": [{"name": "m", "verdict": "PASS", "runs": []}]}
        cur = {"stages": ["ops"], "ops": [{"name": "add", "placement": "NPU"}], "models": []}
        r = npu_sweep.compare_baseline(cur, base, 0.15)
        self.assertEqual(r, ["op sub: in the baseline but missing from this run"])   # models stage not run: no complaint
        cur["only"] = "^add$"
        self.assertEqual(npu_sweep.compare_baseline(cur, base, 0.15), [])           # filtered out on purpose


if __name__ == "__main__":
    unittest.main()
