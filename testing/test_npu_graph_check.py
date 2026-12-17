#!/usr/bin/env python3
"""The exact recheck of npu_graph_check.py must not let wrong NPU output pass."""
import math
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import npu_graph_check as G  # noqa: E402

try:
    import numpy as np
    import npu_exact_check as X
except ImportError:
    np = None


@unittest.skipIf(np is None, "needs numpy")
class ExactRecheck(unittest.TestCase):
    def setUp(self):
        self.model = G.gen(26145)[0]
        self.right = []
        for variant in (0, 1):
            m = X.Model(self.model)
            raw = random.Random(1000 * variant).randbytes(math.prod(m.shape(m.inp)))
            m.v[m.inp] = np.frombuffer(raw, m.dtype(m.inp)).astype(np.int64).reshape(m.shape(m.inp))
            for k in range(len(m.ops)):
                self.assertTrue(m.step(k))
            self.right.append([m.v[t].astype(m.dtype(t)).tobytes() for t in m.fb.ints(m.sg, 2)])

    def off(self, by):
        """The right outputs with one value of the last one moved by this many steps."""
        out = [list(o) for o in self.right]
        v = np.frombuffer(out[1][-1], np.int8).copy()
        v[5] += by if v[5] < 0 else -by
        out[1][-1] = v.tobytes()
        return out

    def test_cpu_off(self):
        self.assertTrue(G.judge_exact(self.model, self.right, self.off(4), 3)[0])

    def test_npu_off(self):
        self.assertFalse(G.judge_exact(self.model, self.off(4), self.right, 3)[0])

    def test_npu_off_and_cpu_worse(self):
        self.assertFalse(G.judge_exact(self.model, self.off(4), self.off(9), 3)[0])

    def test_changing_output_is_never_rechecked(self):
        self.assertFalse(G.only_out_of_tolerance('{"same": false, "out": [[4, 0.9, 99]]}'))
        self.assertFalse(G.only_out_of_tolerance("ERROR timeout"))
        self.assertFalse(G.only_out_of_tolerance(None))


if __name__ == "__main__":
    unittest.main()
