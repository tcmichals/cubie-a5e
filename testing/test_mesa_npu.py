#!/usr/bin/env python3
"""Host unit tests for our Mesa (Teflon / etnaviv) changes, without a board.

  python3 -m unittest testing/test_mesa_npu.py -v

Functions are extracted from the Mesa dev tree (~/projects/cubie/mesa-npu) and
compiled natively with small stubs, so every edit of that code is re-tested.
Skipped when the dev tree or gcc is missing.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
MESA = os.path.join(os.path.dirname(os.path.dirname(HERE)), "mesa-npu")
TFL = os.path.join(MESA, "src/gallium/frontends/teflon/tfl_device.c")


def extract(path, start, end_marker):
    s = open(path).read()
    a = s.index(start)
    b = s.index(end_marker, a) + len(end_marker)
    return s[a:b] + "\n"


@unittest.skipUnless(os.path.exists(TFL) and shutil.which("gcc"), "mesa-npu tree or gcc missing")
class TeflonRequant(unittest.TestCase):
    def test_requantize_per_channel(self):
        tmp = tempfile.mkdtemp(prefix="mesa-unit-", dir=HERE)
        try:
            with open(os.path.join(tmp, "rq_fn.c"), "w") as f:
                f.write(extract(TFL, "static void\nrequantize_per_channel",
                                "   weights->zero_points = NULL;\n}"))
            shutil.copy(os.path.join(HERE, "mesa_unit", "requant_test.c"), tmp)
            exe = os.path.join(tmp, "rq_test")
            b = subprocess.run(["gcc", "-O2", "-Wall", "-Wextra", "-Werror", "-o", exe,
                                os.path.join(tmp, "requant_test.c"), "-lm"],
                               capture_output=True, text=True, cwd=tmp)
            self.assertEqual(b.returncode, 0, b.stderr)
            r = subprocess.run([exe], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("bad=0", r.stdout)
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
