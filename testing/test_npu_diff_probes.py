#!/usr/bin/env python3
"""Offline tests for the randomized differential probes (no board needed).

  python3 -m unittest testing/test_npu_diff_probes.py -v

test_cases_run_on_tflite_cpu loads and invokes generated cases in the real aarch64
TFLite 2.11 from the A7A Buildroot target under qemu-aarch64, when both exist
(read only: nothing is built or changed in bld.a7a).
"""

import contextlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import npu_diff_probes as ndp  # noqa: E402

SYSROOT = os.path.join(os.path.dirname(REPO), "bld.a7a", "target")
TFLITE_LIB = os.path.join(SYSROOT, "usr/lib/libtensorflow-lite.so")


class Generation(unittest.TestCase):
    def test_deterministic(self):
        a = ndp.generate(42, 6)
        b = ndp.generate(42, 6)
        self.assertEqual([c["data"] for c in a], [c["data"] for c in b])
        self.assertEqual([c["params"] for c in a], [c["params"] for c in b])
        c = ndp.generate(43, 6)
        self.assertNotEqual([x["data"] for x in a], [x["data"] for x in c])

    def test_case_rebuilt_from_seed_and_index(self):
        cases = ndp.generate(7, 5, "conv,add")
        one = ndp.generate_case("add", 7, 3)
        match = [c for c in cases if c["name"] == "diff_add_s7_003"]
        self.assertEqual(len(match), 1)
        self.assertEqual(match[0]["data"], one["data"])
        self.assertEqual(match[0]["params"], one["params"])

    def test_names_unique_and_encoded(self):
        cases = ndp.generate(5, 10)
        names = [c["name"] for c in cases]
        self.assertEqual(len(names), len(set(names)))
        for c in cases:
            p = c["params"]
            self.assertEqual(c["name"], f"diff_{c['family']}_s5_{p['index']:03d}")
            self.assertEqual(p["seed"], 5)

    def test_params_recorded_and_valid(self):
        for c in ndp.generate(11, 12):
            p = c["params"]
            json.dumps(p)                             # JSON-able
            self.assertEqual(p["family"], c["family"])
            self.assertEqual(p["op"], ndp.FAMILY_OP[c["family"]])
            self.assertIn(p["act"], ("NONE", "RELU", "RELU6"))
            qmin, qmax = (0, 255) if p["dtype"] == "uint8" else (-128, 127)
            self.assertTrue(qmin <= p["out_zp"] <= qmax, c["name"])
            self.assertGreater(p["out_scale"], 0)
            if p["act"] == "RELU6":
                self.assertGreaterEqual(p["out_scale"], ndp.f32(6.0 / 255), c["name"])
                self.assertEqual(p["out_zp"], qmin, c["name"])
            if c["family"] in ("conv", "dwconv", "fc"):
                self.assertTrue(qmin <= p["in_zp"] <= qmax, c["name"])
                self.assertEqual(p["bias_scale"], ndp.f32(p["in_scale"] * p["w_scale"]), c["name"])
                if p["dtype"] == "int8":
                    self.assertEqual(p["w_zp"], 0, c["name"])
                self.assertLess(p["in_scale"] * p["w_scale"], p["out_scale"], c["name"])
            else:
                self.assertTrue(qmin <= p["a_zp"] <= qmax and qmin <= p["b_zp"] <= qmax, c["name"])

    def test_every_family_and_edge_coverage(self):
        cases = ndp.generate(1, 16)
        self.assertEqual({c["family"] for c in cases}, set(ndp.FAMILIES))
        for fam in ndp.FAMILIES:
            fc = [c for c in cases if c["family"] == fam]
            self.assertEqual(len(fc), 16)
            self.assertEqual({c["params"]["dtype"] for c in fc}, {"uint8", "int8"}, fam)
            self.assertTrue(any(c["params"]["edge"] for c in fc), fam)
        conv = [c["params"] for c in cases if c["family"] in ("conv", "dwconv")]
        self.assertEqual({p["kernel"] for p in conv}, {1, 3, 5})
        self.assertEqual({p["stride"] for p in conv}, {1, 2})
        self.assertEqual({p["padding"] for p in conv}, {"SAME", "VALID"})
        self.assertEqual({p["act"] for p in conv}, {"NONE", "RELU", "RELU6"})

    def test_models_well_formed_and_small(self):
        for c in ndp.generate(3, 12):
            data = c["data"]
            self.assertEqual(data[4:8], b"TFL3", c["name"])
            self.assertLess(struct.unpack_from("<I", data, 0)[0], len(data), c["name"])
            self.assertLess(len(data), ndp.MAX_MODEL_BYTES, c["name"])

    def test_cli_writes_cases(self):
        tmp = tempfile.mkdtemp(prefix="npu-diff-", dir=HERE)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = ndp.main(["--seed", "9", "--count", "2", "--families", "fc,sub", "--out-dir", tmp])
            self.assertEqual(rc, 0)
            with open(os.path.join(tmp, "cases.json")) as f:
                meta = json.load(f)
            self.assertEqual([m["name"] for m in meta],
                             ["diff_fc_s9_000", "diff_fc_s9_001", "diff_sub_s9_000", "diff_sub_s9_001"])
            for m in meta:
                with open(os.path.join(tmp, m["name"] + ".tflite"), "rb") as f:
                    self.assertEqual(f.read(), ndp.generate_case(m["family"], 9, m["params"]["index"])["data"])
        finally:
            shutil.rmtree(tmp)

    def test_unknown_family_rejected(self):
        with self.assertRaises(ValueError):
            ndp.generate_case("mul", 0, 0)

    @unittest.skipUnless(shutil.which("qemu-aarch64") and os.path.exists(TFLITE_LIB),
                         "qemu-aarch64 or bld.a7a target missing")
    def test_cases_run_on_tflite_cpu(self):
        tmp = tempfile.mkdtemp(prefix="npu-diff-", dir=HERE)
        try:
            cases = ndp.write_cases(tmp, ndp.generate(42, 8))       # 40 cases, all families
            script = os.path.join(tmp, "run.py")
            with open(script, "w") as f:
                f.write(
                    "import sys, json, os\n"
                    "sys.path.insert(0, sys.argv[1])\n"
                    "import npu_perf_compare as p\n"
                    "rt = p.TFLiteRuntime(sys.argv[2])\n"
                    "for c in json.load(open(sys.argv[3] + '/cases.json')):\n"
                    "    try:\n"
                    "        m = open(os.path.join(sys.argv[3], c['name'] + '.tflite'), 'rb').read()\n"
                    "        o = rt.run(m, use_teflon=False, warmup=0, iters=1)['outputs'][0]\n"
                    "        print('CASE', c['name'], len(set(o)))\n"
                    "    except Exception as e:\n"
                    "        print('CASE', c['name'], 'ERROR', repr(e).replace(' ', '_'))\n")
            out = subprocess.run(
                ["qemu-aarch64", "-L", SYSROOT, os.path.join(SYSROOT, "usr/bin/python3"), script,
                 os.path.join(REPO, "tools"), TFLITE_LIB, tmp],
                capture_output=True, text=True, timeout=900)
            self.assertEqual(out.returncode, 0, out.stderr[-2000:])
            rows = [ln.split()[1:] for ln in out.stdout.splitlines() if ln.startswith("CASE ")]
            self.assertEqual(len(rows), len(cases), out.stdout[-2000:] + out.stderr[-2000:])
            errors = [r for r in rows if r[1] == "ERROR"]
            self.assertEqual(errors, [], out.stderr[-2000:])
            constant = [r[0] for r in rows if int(r[1]) < 2]
            self.assertLessEqual(len(constant), len(rows) // 10, f"constant outputs: {constant}")
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
