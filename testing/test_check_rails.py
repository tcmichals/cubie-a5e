#!/usr/bin/env python3
"""Tests of tools/check_rails.py. Run: python3 -m unittest testing/test_check_rails.py -v"""
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(REPO, "tools", "check_rails.py")
DTC = shutil.which("dtc") or next(iter(glob.glob(os.path.join(REPO, "..", "bld.*", "host", "bin", "dtc"))), None)

BASE = """/dts-v1/; / { compatible = "radxa,cubie-a5e"; i2c { pmic@34 { compatible = "x-powers,axp717"; regulators {
 reg_cldo1: cldo1 { regulator-min-microvolt = <%d>; regulator-max-microvolt = <%d>; regulator-over-current-protection; };
 reg_aldo4: aldo4 { regulator-min-microvolt = <1800000>; regulator-max-microvolt = <1800000>; regulator-over-current-protection; };
 reg_cldo3: cldo3 { regulator-min-microvolt = <3300000>; regulator-max-microvolt = <3300000>; regulator-over-current-protection; };
 reg_cldo2: cldo2 { }; }; }; }; };"""
SET = "{ regulator-min-microvolt = <%d>; regulator-max-microvolt = <%d>; };"


class CheckRails(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(DTC, "no dtc: build an image or install device-tree-compiler")
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def dtb(self, name, src):
        out = os.path.join(self.dir.name, name)
        subprocess.run([DTC, "-q", "-@", "-I", "dts", "-O", "dtb", "-o", out], input=src.encode(), check=True)
        return out

    def run_tool(self, overlay=None, base=BASE % (1800000, 1800000)):
        files = [self.dtb("base.dtb", base)]
        if overlay:
            files.append(self.dtb("ov.dtbo", "/dts-v1/; /plugin/; " + overlay))
        return subprocess.run([sys.executable, TOOL] + files, capture_output=True, text=True)

    def safe(self, *a, **k):
        r = self.run_tool(*a, **k)
        self.assertEqual(r.returncode, 0, r.stderr)

    def unsafe(self, *a, **k):
        r = self.run_tool(*a, **k)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("UNSAFE RAIL", r.stderr)

    def test_the_2026_overlay_is_refused(self):
        self.unsafe("&reg_cldo1 " + SET % (3300000, 3300000))

    def test_only_one_limit_raised(self):
        self.unsafe("&reg_cldo1 { regulator-max-microvolt = <3300000>; };")
        self.unsafe("&reg_cldo1 { regulator-min-microvolt = <3300000>; };")

    def test_by_path_and_by_child_node(self):
        self.unsafe('&{/i2c/pmic@34/regulators/cldo1} ' + SET % (3300000, 3300000))
        self.unsafe('&{/i2c/pmic@34} { regulators { cldo1 ' + SET % (3300000, 3300000) + " }; };")

    def test_unused_output_and_unknown_label(self):
        self.unsafe("&reg_cldo2 " + SET % (3300000, 3300000))
        self.unsafe("&reg_other " + SET % (1800000, 1800000))

    def test_base_above_limit_or_without_limit(self):
        self.unsafe(base=BASE % (1800000, 3300000))
        self.unsafe(base=BASE.replace("regulator-min-microvolt = <%d>; regulator-max-microvolt = <%d>;", ""))

    def test_missing_over_current_protection(self):
        ocp = " regulator-over-current-protection;"
        good = BASE % (1800000, 1800000)
        self.assertEqual(good.count(ocp), 3)
        for n in range(3):
            parts = good.split(ocp)
            self.unsafe(base=ocp.join(parts[:n + 1]) + parts[n + 1] + "".join(ocp + p for p in parts[n + 2:]))

    def test_a733_boards_need_over_current_protection(self):
        for board in ("a7a", "a7z"):
            src = ('/dts-v1/; / { compatible = "radxa,cubie-%s", "allwinner,sun60i-a733"; i2c { pmic@36 { '
                   'compatible = "x-powers,axp8191"; regulators { dcdc2 ' % board + SET % (960000, 960000) + " %s }; }; }; };")
            ldo = "cldo3 { regulator-min-microvolt = <1800000>; regulator-max-microvolt = <1800000>; %s };"
            self.safe(base=src % (ldo % "regulator-over-current-protection;"))
            self.unsafe(base=src % (ldo % ""))
            self.unsafe(base=src % "")

    def test_safe_overlays(self):
        self.safe()
        self.safe("&reg_cldo1 { regulator-always-on; };")
        self.safe("&reg_cldo3 " + SET % (3300000, 3300000))
        self.safe('&{/} { wifi { regulator-min-microvolt = <3300000>; regulator-max-microvolt = <3300000>; }; };')


if __name__ == "__main__":
    unittest.main()
