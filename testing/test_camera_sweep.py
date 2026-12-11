#!/usr/bin/env python3
"""Offline tests for the camera test bench (no board needed).

  python3 -m unittest testing/test_camera_sweep.py -v

A FakeBoard answers the commands camera_sweep.py sends (media-ctl, v4l2-ctl,
v4l2-compliance, cam_check, dmesg, /proc files) for a Cubie A7Z with two
IMX214, a Cubie A7A with an OV5647, and a blocked A5E. cam_check.c is also
compiled with the Buildroot cross gcc (skipped when bld.a7a is missing; nothing
in bld.a7a is changed) and with the host gcc, whose binary is run on a missing
device to check the JSON and exit code of the error path.
"""

import copy
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import camera_sweep  # noqa: E402

MEDIA_TMPL = """\
Media controller API version 7.1.0

Media device information
------------------------
driver          sun6i-csi
model           Allwinner A31 CSI Device
serial
bus info        platform:{bus}
hw revision     0x0
driver version  7.1.0

Device topology
- entity 1: sun6i-csi-bridge (2 pads, 2 links, 0 routes)
            type V4L2 subdev subtype Unknown flags 0
            device node name /dev/v4l-subdev{sd0}
\tpad0: SINK
\t\t[stream:0 fmt:SRGGB10_1X10/1920x1080 field:none colorspace:raw]
\t\t<- "sun6i-mipi-csi2":1 [ENABLED,IMMUTABLE]
\tpad1: SOURCE
\t\t[stream:0 fmt:SRGGB10_1X10/1920x1080 field:none colorspace:raw]
\t\t-> "sun6i-csi-capture":0 [ENABLED,IMMUTABLE]

- entity 4: sun6i-csi-capture (1 pad, 1 link)
            type Node subtype V4L flags 0
            device node name {video}
\tpad0: SINK
\t\t<- "sun6i-csi-bridge":1 [ENABLED,IMMUTABLE]

- entity 10: sun6i-mipi-csi2 (2 pads, 2 links, 0 routes)
            type V4L2 subdev subtype Unknown flags 0
            device node name /dev/v4l-subdev{sd1}
\tpad0: SINK
\t\t[stream:0 fmt:SRGGB10_1X10/1920x1080 field:none]
\t\t<- "{sensor}":0 [ENABLED,IMMUTABLE]
\tpad1: SOURCE
\t\t[stream:0 fmt:SRGGB10_1X10/1920x1080 field:none]
\t\t-> "sun6i-csi-bridge":0 [ENABLED,IMMUTABLE]
{sensor_block}
- entity 20: {isp} (4 pads, 2 links, 0 routes)
            type V4L2 subdev subtype Unknown flags 0
            device node name /dev/v4l-subdev{sd3}
\tpad0: SINK
\tpad1: SOURCE
\tpad2: SINK
\t\t<- "{params}":0 [ENABLED,IMMUTABLE]
\tpad3: SOURCE
\t\t-> "{stats}":0 [ENABLED,IMMUTABLE]

- entity 25: {params} (1 pad, 1 link)
            type Node subtype V4L flags 0
            device node name {pnode}
\tpad0: SOURCE
\t\t-> "{isp}":2 [ENABLED,IMMUTABLE]

- entity 28: {stats} (1 pad, 1 link)
            type Node subtype V4L flags 0
            device node name {snode}
\tpad0: SINK
\t\t<- "{isp}":3 [ENABLED,IMMUTABLE]
"""

SENSOR_BLOCK = """
- entity 15: {sensor} (1 pad, 1 link, 0 routes)
            type V4L2 subdev subtype Sensor flags 0
            device node name /dev/v4l-subdev{sd2}
\tpad0: SOURCE
\t\t[stream:0 fmt:SRGGB10_1X10/1920x1080 field:none colorspace:raw]
\t\t-> "sun6i-mipi-csi2":0 [ENABLED,IMMUTABLE]
"""


def media_text(bus, video, sensor, isp, params, stats, pnode, snode, base, with_sensor=True):
    block = SENSOR_BLOCK.format(sensor=sensor, sd2=base + 2) if with_sensor else ""
    return MEDIA_TMPL.format(bus=bus, video=video, sensor=sensor, isp=isp, params=params, stats=stats,
                             pnode=pnode, snode=snode, sd0=base, sd1=base + 1, sd3=base + 3,
                             sensor_block=block)


def fake_cc(dev, fourcc, n, fps, gap=False, constant=False):
    """A cam_check JSON object as the real tool prints it."""
    period = int(round(1e6 / fps))
    seqs = list(range(n))
    if gap and n > 3:
        seqs = list(range(n // 2)) + [s + 1 for s in range(n // 2, n)]
    ts = [1000000 + s * period for s in seqs]
    iv = [b - a for a, b in zip(ts, ts[1:])]
    srt = sorted(iv)
    med = srt[len(srt) // 2] if srt else None
    out = sum(1 for x in iv if med and abs(x - med) > 0.05 * med)
    first_gap = {"index": n // 2, "prev": n // 2 - 1, "seq": n // 2 + 1} if gap and n > 3 else None
    ok = not gap and not constant and out == 0
    return {
        "tool": "cam_check", "version": 1, "device": dev, "driver": "sun6i-csi", "card": "sun6i-csi-capture",
        "bus_info": "platform:5800800.csi", "mplane": False, "fourcc_requested": fourcc, "fourcc": fourcc,
        "width": 1920, "height": 1080, "num_planes": 1, "bytesperline": [1920], "sizeimage": [3110400],
        "buffers": 4, "frames_requested": n, "frames_received": n,
        "sequence": {"first": seqs[0], "last": seqs[-1], "gaps": 1 if first_gap else 0,
                     "missed": 1 if first_gap else 0, "dup_or_reorder": 0, "first_gap": first_gap},
        "timestamps": {"skip": 0, "intervals": len(iv), "mean_us": sum(iv) / len(iv), "min_us": srt[0],
                       "max_us": srt[-1], "median_us": med, "p95_us": srt[int(0.95 * len(srt)) - 1],
                       "outside_5pct": out, "fps": len(iv) * 1e6 / (ts[-1] - ts[0]),
                       "first_us": ts[0], "last_us": ts[-1]},
        "bytesused": {"short": 0, "first_short_index": None}, "error_flag_frames": 0,
        "constant_frames": n if constant else 0, "first_constant_index": 0 if constant else None,
        "plane_mean_unit": "u8", "plane_mean_first": [120.5, 128.0], "plane_mean_last": [121.0, 128.1],
        "dumps": [], "errors": [], "result": "pass" if ok else "fail"}


def fake_3a_lines(n, ch=0, start_exp=199, zero=(), ae_stuck=False, dark=False, rc=0, target=50.0):
    """a733-isp-3a --json output: AE ramps from start_exp to the target, AWB grey world settles."""
    exp_max, gain_max = 3184, 448
    out = [{"tool": "a733-isp-3a", "event": "start", "ch": ch, "sensor": "/dev/v4l-subdev2", "target": target,
            "exp": start_exp, "exp_range": [1, exp_max], "gain": 0, "gain_range": [0, gain_max],
            "wb": [256, 256, 256], "blc": -64, "stats_mask": None},
           {"tool": "a733-isp-3a", "event": "ready"}]
    exp, gain, wb = start_exp, 0, [256, 256, 256]
    k = 0.0005 if dark else 0.03125                  # mean8 per exposure line
    for i in range(n):
        mean8 = min(255.0, exp * k * (512.0 / (512.0 - gain)))
        if ae_stuck:
            mean8 = 7.0
        r_g = 1.25 * wb[0] / 256          # AWB means after the WB gains
        b_g = 0.8 * wb[2] / 256
        rec = {"seq": i, "err": False, "exp": exp, "gain": gain, "wb": list(wb),
               "ae": {"mean8": round(mean8, 3), "raw_mean": round(mean8 * 16, 2), "raw_min": 1,
                      "raw_max": 4000, "nonzero": 0 if "ae" in zero else 432},
               "awb": {"r": 0 if "awb" in zero else int(1000 * r_g * mean8),
                       "g": 0 if "awb" in zero else int(1000 * mean8),
                       "b": 0 if "awb" in zero else int(1000 * b_g * mean8),
                       "used": 0 if "awb" in zero else 700, "nonzero": 0 if "awb" in zero else 768,
                       "r_g": None if "awb" in zero else round(r_g, 4),
                       "b_g": None if "awb" in zero else round(b_g, 4), "wb_settled": True},
               "hist0": {"total": 0 if "hist0" in zero else 2073600, "nonzero_bins": 0 if "hist0" in zero else 120,
                         "mean_bin": None if "hist0" in zero else round(mean8, 3)}}
        if not ae_stuck and i % 4 == 0 and abs(mean8 / target - 1) > 0.05:
            tot = exp * (512.0 / (512.0 - gain)) * (target / max(mean8, 0.25)) ** 0.8
            exp = int(max(1, min(exp_max, round(tot))))
            g = tot / exp
            gain = int(max(0, min(gain_max, round(512 - 512 / max(g, 1.0)))))
            rec["ae_set"] = [exp, gain]
        if "awb" not in zero and i % 3 == 0 and i < 12:
            wb = [int(round(wb[0] / r_g ** 0.7)), 256, int(round(wb[2] / b_g ** 0.7))]
            rec["wb_set"] = list(wb)
        out.append(rec)
    out.append({"tool": "a733-isp-3a", "event": "summary", "frames": n, "error_frames": 0,
                "stats_timeout": rc == 3, "identical_buffers": 0, "params_applied": 4,
                "exp": exp, "gain": gain, "wb": wb})
    return "".join(json.dumps(x) + "\n" for x in out)


CTRL_LIST = """
User Controls

                       exposure 0x00980911 (int)    : min=1 max=3184 step=1 default=3184 value={exposure}
                horizontal_flip 0x00980914 (bool)   : default=0 value=0 flags=modify-layout

Image Source Controls

              vertical_blanking 0x009e0901 (int)    : min=2 max=64455 step=2 default=1194 value={vertical_blanking}
            horizontal_blanking 0x009e0902 (int)    : min=3448 max=3448 step=1 default=3448 value=3448 flags=read-only
                  analogue_gain 0x009e0903 (int)    : min=0 max=448 step=1 default=0 value={analogue_gain}

Image Processing Controls

                 link_frequency 0x009f0901 (intmenu): min=0 max=1 default=0 value={link_frequency} (600000000 0x23c34600)
                     pixel_rate 0x009f0902 (int64)  : min=1 max=2147483647 step=1 default=480000000 value=480000000 flags=read-only
                   test_pattern 0x009f0903 (menu)   : min=0 max=4 default=0 value={test_pattern} (PN9)
"""


class FakeBoard:
    """Stands in for Target: answers the commands camera_sweep sends."""

    # knobs, set per test through FakeBoard.cfg
    cfg = {}

    def __init__(self, *a, **k):
        c = dict(board="a7z", tools=("media-ctl", "v4l2-ctl", "v4l2-compliance", "python3"), missing_sensor=None,
                 gap_node=None, rx_fe_ch=None, compliance_failed=0, cma_leak=0, cma_sysfs=True,
                 isp_version=0x00602100, isp_version_dmesg=False, stats_zero=(), ae_stuck=False,
                 ae_dark=False, tool_rc=0)
        c.update(FakeBoard.cfg)
        self.c = c
        self.files = {}
        self.pushed = {}
        self.cma = 120000
        self.dmesg = ["[    1.100000] sun60i-isp 5900000.isp: TDM200 offline mode available (tdm_offline=1)"]
        self.isp_ver = 0                                    # read by the kernel at the first ISP stream
        if c["isp_version_dmesg"]:                          # the ISP streamed before the run
            self.isp_ver = c["isp_version"]
            self.dmesg.append(f"[    9.000000] sun60i-isp 5900000.isp: ISP version 0x{self.isp_ver:08x} (602.100)")
        b = c["board"]
        if b == "a7z":
            self.model = "Radxa Cubie A7Z"
            self.media = {
                "/dev/media0": media_text("5800800.csi", "/dev/video0", "imx214 3-0010", "sun60i-isp",
                                          "sun60i-isp-params", "sun60i-isp-stats", "/dev/video2", "/dev/video3",
                                          0, with_sensor=c["missing_sensor"] != "/dev/media0"),
                "/dev/media1": media_text("5831000.csi", "/dev/video1", "imx214 4-0010", "sun60i-isp-ch1",
                                          "sun60i-isp1-params", "sun60i-isp1-stats", "/dev/video4", "/dev/video5",
                                          4, with_sensor=c["missing_sensor"] != "/dev/media1"),
            }
            self.fps = 30.0   # IMX214 driver defaults (vertical_blanking 2114)
        elif b == "a7a":
            self.model = "Radxa Cubie A7A"
            self.media = {"/dev/media0": media_text("5800800.csi", "/dev/video0", "ov5647 3-0036", "sun60i-isp",
                                                    "sun60i-isp-params", "sun60i-isp-stats", "/dev/video2",
                                                    "/dev/video3", 0)}
            self.fps = 30.0
        else:
            self.model = "Radxa Cubie A5E"
            self.media = {}
            self.fps = 30.0
        self.isp_frames = {0: 0, 1: 0}
        # sensor controls as v4l2-compliance leaves them (last menu items, ranges walked)
        self.ctrls = {}
        self.ctrl_sets = []

    def push(self, local, remote):
        self.pushed[remote] = local

    def _cam_check(self, cmd):
        argv = shlex.split(cmd)
        opt = {argv[i]: argv[i + 1] for i in range(1, len(argv) - 1) if argv[i].startswith("-")}
        dev, fourcc, n = opt["-d"], opt["-f"], int(opt["-n"])
        cc = fake_cc(dev, fourcc, n, self.fps, gap=(dev == self.c["gap_node"]))
        if "--quality" in cmd:
            cc["quality"] = {"yuv_mean_last": [110.0, 127.0, 129.5], "noise_seq": [n - 2, n - 1],
                             "diff_mean": [0.02, -0.01, 0.0], "diff_std": [2.1, 0.9, 0.95]}
        if fourcc == "NV12":
            self.isp_ver = self.c["isp_version"]
            ch = 0 if dev == "/dev/video0" else 1
            fe = 0x10 if self.c["rx_fe_ch"] == ch else 0
            self.dmesg.append(f"[{50.0 + len(self.dmesg):12.6f}] sun60i-isp 5900000.isp: TDM ch{ch} stop: gcfg=0x00000001 ist=0x00000000 "
                              f"rx_cfg=0x00000003 rx_fe=0x{fe:08x} rx_st=0x00000000 tx_cfg=0x00000003 "
                              f"tx_st=0x00000000 rx_f={n + 1} tx_f={n} isp_f={n}")
        self.cma -= self.c["cma_leak"]
        rc = 0 if cc["result"] == "pass" else 1
        return rc, json.dumps(cc) + "\n", ""

    def run(self, cmd, timeout=600, check=False):
        c = self.c
        if cmd.startswith("mkdir -p") or cmd.startswith("test -d /lib/modules") or cmd.startswith("test -x"):
            return 0, "", ""
        if cmd.startswith("cat /proc/device-tree/model"):
            return 0, self.model, ""
        if cmd.startswith("uname -r"):
            return 0, f"7.1.0\n{self.model}\n", ""
        if cmd.startswith("for x in media-ctl"):
            return 0, "\n".join(c["tools"]) + "\n", ""
        if cmd.startswith("ls -1 /dev/media"):
            return (0, "\n".join(sorted(self.media)) + "\n", "") if self.media else (2, "", "")
        m = re.match(r"media-ctl -d (\S+) (.*)$", cmd)
        if m:
            if m.group(2) == "-p":
                return 0, self.media[m.group(1)], ""
            if m.group(2) == "--print-dot":
                return 0, "digraph board {}\n", ""
            return 0, "", ""
        if "3a.ready" in cmd:
            inner = re.search(r"echo '=== CC ==='; (.+?); echo \"=== CCRC", cmd).group(1)
            rc, ccout, _ = self._cam_check(inner)
            n = int(re.search(r"--frames (\d+)", cmd).group(1))
            ch = int(re.search(r"--ch (\d+)", cmd).group(1))
            self.last_3a_cmd = cmd
            text = fake_3a_lines(n, ch=ch, zero=c["stats_zero"], ae_stuck=c["ae_stuck"], dark=c["ae_dark"],
                                 rc=c["tool_rc"])
            return 0, (f"=== CC ===\n{ccout}=== CCRC {rc} ===\n=== 3A ===\n{text}"
                       f"=== 3ARC {c['tool_rc']} ===\n=== 3AERR ===\n"), ""
        m = re.match(r"v4l2-ctl -d (\S+) -l$", cmd)
        if m:
            cur = self.ctrls.setdefault(m.group(1), dict(exposure=1960, vertical_blanking=2,
                                                          analogue_gain=0, link_frequency=1, test_pattern=4))
            return 0, CTRL_LIST.format(**cur), ""
        m = re.match(r"v4l2-ctl -d (\S+) -c (\S+)$", cmd)
        if m:
            self.ctrl_sets.append(cmd)
            cur = self.ctrls.setdefault(m.group(1), {})
            for kv in m.group(2).split(","):
                k, v = kv.split("=")
                cur[k] = int(v)
            return 0, "", ""
        if re.match(r"v4l2-ctl -d \S+ -C exposure", cmd):
            return 0, "exposure: 3184\nanalogue_gain: 0\n", ""
        if cmd.startswith("v4l2-ctl --list-devices"):
            return 0, "sun6i-csi-capture (platform:5800800.csi):\n\t/dev/video0\n\t/dev/media0\n", ""
        if cmd.startswith("dmesg | grep -iE 'ISP version"):
            return 0, "".join(x + "\n" for x in self.dmesg if "ISP version" in x), ""
        if "cd /sys/kernel/debug" in cmd:
            return 0, f"5900000.isp/isp_version:0x{self.isp_ver:08x}\n", ""
        if "/sys/kernel/mm/cma" in cmd:
            if not c["cma_sysfs"]:
                return 0, "4096\n", ""
            return 0, ("CmaTotal:         131072 kB\n/sys/kernel/mm/cma/reserved/total_pages:32768\n"
                       f"/sys/kernel/mm/cma/reserved/available_pages:{self.cma // 4}\n"), ""
        if cmd == "dmesg":
            return 0, "\n".join(self.dmesg) + "\n", ""
        if "/proc/interrupts" in cmd:
            return 0, " 161:  262  0  GICv3 161 Level  5900000.isp\n 166:  525  0  GICv3 166 Level  5900000.isp\n", ""
        if cmd.startswith("v4l2-compliance"):
            node = cmd.split()[2]
            f = c["compliance_failed"]
            kind = "Grand Total for sun6i-csi device" if " -m " in cmd else "Total for sun6i-csi device"
            return (1 if f else 0), f"...\n{kind} {node}: 49, Succeeded: {49 - f}, Failed: {f}, Warnings: 1\n", ""
        if " wait" in cmd and "dual0" in cmd:
            for inner, base in re.findall(r"\( (.+?) > (\S+)\.json 2> \S+; echo \$\? > \S+ \) &", cmd):
                rc, out, _ = self._cam_check(inner)
                self.files[base] = (out, rc)
            return 0, "", ""
        m = re.match(r"cat (\S+)\.json; echo; echo RC=", cmd)
        if m:
            out, rc = self.files.get(m.group(1), ("", 1))
            return 0, f"{out}\nRC={rc}\n", ""
        if "cam_check" in cmd and " -d " in cmd:
            return self._cam_check(cmd)
        if "CmaFree" in cmd:
            return 0, f"CmaFree:        {self.cma} kB\n", ""
        return 0, "", ""


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="camera-sweep-test-", dir=HERE)

    def tearDown(self):
        shutil.rmtree(self.out)
        FakeBoard.cfg = {}

    def run_sweep(self, extra=(), **cfg):
        FakeBoard.cfg = cfg
        with mock.patch.object(camera_sweep, "Target", FakeBoard):
            rc = camera_sweep.main(["--host", "fake", "--out-dir", self.out, "--frames", "30",
                                    "--board-cam-check", "/usr/bin/cam_check", "--leak-cycles", "3"] + list(extra))
        with open(os.path.join(self.out, "report.json")) as f:
            return rc, json.load(f)

    def test_good_run_passes(self):
        rc, rep = self.run_sweep()
        self.assertEqual(rep["overall"], "PASS", rep["incomplete"])
        self.assertEqual(rc, 0)
        pf = rep["preflight"]
        self.assertEqual(pf["board"], "a7z")
        self.assertEqual(pf["cameras"]["csi_r"]["video"], "/dev/video0")
        self.assertEqual(pf["cameras"]["csi_l"]["video"], "/dev/video1")
        self.assertEqual(pf["cameras"]["csi_l"]["sensor"], "imx214 4-0010")
        self.assertTrue(pf["cameras"]["csi_l"]["linked"])
        self.assertEqual(len(rep["captures"]), 4)
        self.assertTrue(all(c["verdict"] == "PASS" for c in rep["captures"]))
        self.assertEqual(len(rep["tdm"]), 4)                   # 2 NV12 captures + 2 dual NV12 streams
        self.assertTrue(all(x["verdict"] == "PASS" for x in rep["tdm"]))
        self.assertEqual([d["verdict"] for d in rep["dual"]], ["PASS", "PASS"])
        self.assertEqual(len(rep["leak"]), 2)
        self.assertEqual([x["name"] for x in rep["isp3a"]], ["a7z_csi_r_3a", "a7z_csi_l_3a"])
        self.assertTrue(all(x["verdict"] == "PASS" for x in rep["isp3a"]), rep["isp3a"])
        m = rep["isp3a"][0]["measurements"]
        self.assertIsNotNone(m["ae"]["converged_frame"])
        self.assertIsNotNone(m["awb_frame"]["error"])
        self.assertAlmostEqual(m["noise"]["sigma_yuv"][0], 2.1 / 2 ** 0.5, places=3)
        self.assertEqual(rep["isp3a"][0]["restored_ctrls"], {"exposure": 3184, "analogue_gain": 0})
        # v4l2-compliance left test_pattern at PN9: reset before the first capture of each sensor
        cap = rep["captures"][0]
        self.assertIn(["test_pattern", 4, 0], [list(x) for x in cap["sensor_ctrl_resets"]])
        self.assertIn(["link_frequency", 1, 0], [list(x) for x in cap["sensor_ctrl_resets"]])
        self.assertEqual(rep["captures"][1]["sensor_ctrl_resets"], [])
        self.assertTrue(rep["not_yet"])                        # later phases listed, not counted
        self.assertTrue(os.path.exists(os.path.join(self.out, "raw", "media-ctl-media1.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.out, "raw", "media1.dot")))
        self.assertTrue(os.path.exists(os.path.join(self.out, "raw", "compliance-m-media0.txt")))
        md = open(os.path.join(self.out, "report.md")).read()
        self.assertIn("Not covered by this run", md)
        self.assertIn("**Overall: PASS**", md)
        self.assertIn("Statistics and 3A loop", md)

    def test_3a_awb_zero_fails(self):
        rc, rep = self.run_sweep(["--stages", "3a"], stats_zero=("awb",))
        self.assertEqual(rep["overall"], "FAIL")
        self.assertTrue(any("AWB statistics all zero" in p for p in rep["isp3a"][0]["problems"]))

    def test_3a_ae_only_passes_without_awb(self):
        rc, rep = self.run_sweep(["--stages", "3a", "--isp-stats", "ae"], stats_zero=("awb", "hist0"))
        self.assertEqual(rep["overall"], "PASS", rep["isp3a"])
        self.assertEqual(rep["isp3a"][0]["expect_stats"], ["ae"])

    def test_3a_tool_timeout_fails(self):
        rc, rep = self.run_sweep(["--stages", "3a"], tool_rc=3)
        self.assertEqual(rep["overall"], "FAIL")
        self.assertIn("exit code 3", rep["isp3a"][0]["problems"][0])

    def test_3a_dark_scene_is_not_a_failure(self):
        rc, rep = self.run_sweep(["--stages", "3a"], ae_dark=True)
        self.assertEqual(rep["overall"], "PASS", rep["isp3a"])
        self.assertEqual(rep["isp3a"][0]["measurements"]["ae"]["limited"], "dark")

    def test_a7a_good_run_passes(self):
        rc, rep = self.run_sweep(board="a7a")
        self.assertEqual(rep["overall"], "PASS", rep["incomplete"])
        self.assertEqual([c["name"] for c in rep["captures"]],
                         ["a7a_ov5647_raw10_1080p", "a7a_ov5647_isp_nv12_1080p"])
        self.assertEqual(rep["dual"], [])

    def test_sequence_gap_fails(self):
        rc, rep = self.run_sweep(gap_node="/dev/video1")
        self.assertEqual(rep["overall"], "FAIL")
        self.assertEqual(rc, 1)
        caps = {c["name"]: c for c in rep["captures"]}
        self.assertEqual(caps["a7z_csi_l_raw10_1080p"]["verdict"], "FAIL")
        self.assertIn("sequence gap", " ".join(caps["a7z_csi_l_raw10_1080p"]["problems"]))
        self.assertEqual(caps["a7z_csi_r_raw10_1080p"]["verdict"], "PASS")

    def test_missing_sensor_fails_preflight(self):
        rc, rep = self.run_sweep(missing_sensor="/dev/media1")
        self.assertFalse(rep["preflight"]["ok"])
        self.assertFalse(rep["preflight"]["checks"]["csi_l_sensor"]["ok"])
        self.assertEqual(rep["overall"], "FAIL")
        self.assertEqual(rc, 1)
        self.assertEqual(rep["captures"], [])                  # stopped after preflight without --force

    def test_missing_compliance_tool_is_incomplete(self):
        rc, rep = self.run_sweep(tools=("media-ctl", "v4l2-ctl"))
        self.assertEqual(rep["overall"], "INCOMPLETE")
        self.assertEqual(rc, 2)
        self.assertEqual(rep["compliance"][0]["verdict"], "INCOMPLETE")
        self.assertTrue(any("v4l2-compliance" in r for r in rep["incomplete"]))

    def test_compliance_failure_fails(self):
        rc, rep = self.run_sweep(compliance_failed=2)
        self.assertEqual(rep["overall"], "FAIL")
        self.assertTrue(all(c["verdict"] == "FAIL" for c in rep["compliance"]))

    def test_rx_fe_fails(self):
        rc, rep = self.run_sweep(rx_fe_ch=1)
        self.assertEqual(rep["overall"], "FAIL")
        bad = [x for x in rep["tdm"] if x["verdict"] == "FAIL"]
        self.assertTrue(bad)
        self.assertTrue(all(x["channel"] == 1 for x in bad))
        self.assertIn("rx_fe=0x00000010", bad[0]["details"][0])

    def test_cma_leak_fails(self):
        rc, rep = self.run_sweep(cma_leak=2048)
        self.assertEqual(rep["overall"], "FAIL")
        self.assertTrue(all(x["verdict"] == "FAIL" for x in rep["leak"]))
        self.assertIn("available_pages", rep["leak"][0]["details"][0])

    def test_cma_without_sysfs_is_incomplete(self):
        rc, rep = self.run_sweep(cma_sysfs=False, cma_leak=2048)
        self.assertEqual(rep["overall"], "INCOMPLETE")
        self.assertTrue(all(x["verdict"] == "INCOMPLETE" for x in rep["leak"]))
        self.assertIn("CONFIG_CMA_SYSFS", " ".join(rep["leak"][0]["details"]))

    def test_isp_version_from_debugfs_after_isp_capture(self):
        rc, rep = self.run_sweep()
        chk = rep["preflight"]["checks"]["isp_version"]
        self.assertTrue(chk["ok"] and chk["required"], chk)
        self.assertIn("0x00602100", chk["value"])
        rc, rep = self.run_sweep(isp_version=0x00602000)
        self.assertEqual(rep["overall"], "FAIL")
        self.assertFalse(rep["preflight"]["checks"]["isp_version"]["ok"])

    def test_isp_version_from_dmesg(self):
        rc, rep = self.run_sweep(isp_version_dmesg=True)
        self.assertEqual(rep["overall"], "PASS", rep["incomplete"])
        self.assertIn("dmesg", rep["preflight"]["checks"]["isp_version"]["value"])
        rc, rep = self.run_sweep(isp_version_dmesg=True, isp_version=0x1)
        self.assertEqual(rep["overall"], "FAIL")

    def test_isp_version_without_isp_capture_is_incomplete(self):
        rc, rep = self.run_sweep(["--only", "raw10", "--stages", "preflight,capture"])
        self.assertEqual(rep["overall"], "INCOMPLETE")
        self.assertIn("ISP version not checked", " ".join(rep["incomplete"]))

    def test_baseline_missing_entry_is_regression(self):
        base_path = os.path.join(self.out, "base.json")
        rc, rep = self.run_sweep(["--save-baseline", base_path])
        self.assertEqual(rep["overall"], "PASS")
        base = json.load(open(base_path))
        extra = copy.deepcopy(base["captures"][0])
        extra["name"] = "a7z_csi_r_extra_mode"
        base["captures"].append(extra)
        json.dump(base, open(base_path, "w"))
        rc, rep = self.run_sweep(["--baseline", base_path])
        self.assertEqual(rep["overall"], "FAIL")
        self.assertIn("captures a7z_csi_r_extra_mode: in the baseline but missing from this run", rep["regressions"])

    def test_blocked_a5e_is_incomplete(self):
        rc, rep = self.run_sweep(board="a5e")
        self.assertEqual(rep["overall"], "INCOMPLETE")
        self.assertEqual(rc, 2)
        self.assertIn("v4 remoteproc", rep["incomplete"][0])
        self.assertEqual(rep["captures"], [])


class Parsers(unittest.TestCase):
    def test_media_ctl(self):
        g = camera_sweep.parse_media_ctl(media_text("5831000.csi", "/dev/video1", "imx214 4-0010", "sun60i-isp-ch1",
                                                    "sun60i-isp1-params", "sun60i-isp1-stats", "/dev/video4",
                                                    "/dev/video5", 4))
        self.assertEqual(g["info"]["bus_info"], "platform:5831000.csi")
        names = [e["name"] for e in g["entities"]]
        self.assertIn("imx214 4-0010", names)
        self.assertTrue(camera_sweep.linked_path(g, "imx214 4-0010", "sun6i-csi-capture"))
        self.assertFalse(camera_sweep.linked_path(g, "sun6i-csi-capture", "imx214 4-0010"))
        cam = json.load(open(camera_sweep.DEFAULT_MATRIX))["boards"]["a7z"]["cameras"]["csi_l"]
        info = camera_sweep.resolve_camera({"/dev/media1": g}, cam)
        self.assertEqual(info["video"], "/dev/video1")
        self.assertEqual(info["sensor_subdev"], "/dev/v4l-subdev6")
        self.assertEqual(info["meta_nodes"], {"sun60i-isp1-params": "/dev/video4", "sun60i-isp1-stats": "/dev/video5"})
        self.assertTrue(info["isp_present"])
        self.assertEqual(info["missing"], [])
        info = camera_sweep.resolve_camera({}, cam)
        self.assertIsNone(info["video"])
        self.assertTrue(info["missing"])

    def test_cam_check_json(self):
        cc = fake_cc("/dev/video0", "NV12", 10, 30.0)
        out = "noise\n" + json.dumps({"tool": "other"}) + "\n" + json.dumps(cc) + "\ntrailing text\n"
        self.assertEqual(camera_sweep.parse_cam_check(out), cc)
        self.assertIsNone(camera_sweep.parse_cam_check("{broken\n"))
        self.assertIsNone(camera_sweep.parse_cam_check(""))

    def test_evaluate_capture(self):
        d = {"fps_tolerance_pct": 3.0, "max_interval_outliers": 0}
        e = {"fps_target": 30.0}
        ev = camera_sweep.evaluate_capture
        self.assertEqual(ev(e, fake_cc("v", "NV12", 30, 30.0), 0, d), ("PASS", []))
        self.assertEqual(ev(e, fake_cc("v", "NV12", 30, 25.0), 0, d)[0], "FAIL")          # fps off target
        self.assertEqual(ev(e, fake_cc("v", "NV12", 30, 30.0, gap=True), 1, d)[0], "FAIL")
        self.assertEqual(ev(e, fake_cc("v", "NV12", 30, 30.0, constant=True), 1, d)[0], "FAIL")
        self.assertEqual(ev(e, None, 127, d), ("FAIL", ["no cam_check JSON (exit code 127)"]))
        cc = fake_cc("v", "NV12", 30, 30.0)
        cc["frames_received"] = 29
        self.assertIn("29/30 frames", ev(e, cc, 1, d)[1])
        cc = fake_cc("v", "NV12", 30, 30.0)
        cc.update(result="error", errors=[{"stage": "dqbuf-timeout", "msg": "no frame within 2000 ms"}])
        v, p = ev(e, cc, 2, d)
        self.assertEqual(v, "FAIL")
        self.assertIn("dqbuf-timeout", p[0])
        cc = fake_cc("v", "NV12", 30, 30.0)
        cc["bytesused"] = {"short": 2, "first_short_index": 5}
        self.assertEqual(ev(e, cc, 1, d)[0], "FAIL")
        cc = fake_cc("v", "NV12", 30, 30.0)
        cc["timestamps"]["outside_5pct"] = 1
        self.assertEqual(ev(e, cc, 1, d)[0], "FAIL")
        self.assertEqual(ev(dict(e, max_interval_outliers=1), cc, 1, d)[0], "PASS")

    def test_tdm(self):
        lines = ["[ 5.0] sun60i-isp 5900000.isp: TDM ch1 stop: gcfg=0x00000001 ist=0x00000000 rx_cfg=0x00000003 "
                 "rx_fe=0x00000000 rx_st=0x00000000 tx_cfg=0x00000003 tx_st=0x00000000 rx_f=31 tx_f=30 isp_f=30",
                 "unrelated"]
        t = camera_sweep.parse_tdm_lines(lines)
        self.assertEqual(len(t), 1)
        self.assertEqual((t[0]["ch"], t[0]["rx_fe"], t[0]["rx_f"], t[0]["isp_f"]), (1, 0, 31, 30))
        self.assertEqual(camera_sweep.evaluate_tdm(t[0], 30, 2), ("PASS", []))
        self.assertEqual(camera_sweep.evaluate_tdm(t[0], 31, 2)[0], "FAIL")        # ISP saw fewer frames
        self.assertEqual(camera_sweep.evaluate_tdm(dict(t[0], rx_fe=4), 30, 2)[0], "FAIL")
        self.assertEqual(camera_sweep.evaluate_tdm(dict(t[0], rx_f=40), 30, 2)[0], "FAIL")
        self.assertEqual(camera_sweep.evaluate_tdm(None, 30, 2)[0], "INCOMPLETE")
        self.assertEqual(camera_sweep.dmesg_errors(lines), [])                    # the stop line is not an error
        self.assertTrue(camera_sweep.dmesg_errors(
            ["sun60i-isp 5900000.isp: TDM IRQ error status=0x4 st0=0x1 st1=0x0 rx0_fe=0x1 rx1_fe=0x0"]))

    def test_debugfs(self):
        before = camera_sweep.parse_debugfs("5800800.csi/fifo_overflow:0\n5800800.csi/frames_no_buffer:4\n"
                                            "5900000.isp/isp_version:0x00602100\n"
                                            "5900000.isp/ch0/tdm_rx_frames:0\n"
                                            "5900000.isp/ch0/frame_sequence:4294967295\nnot a counter\n")
        self.assertEqual(before["5900000.isp/isp_version"], 0x00602100)
        after = dict(before, **{"5800800.csi/frames_no_buffer": 22, "5900000.isp/ch0/tdm_rx_frames": 139,
                                "5900000.isp/ch0/frame_sequence": 137, "5900000.isp/tdm/tx_frames": 139,
                                "5900000.isp/tdm/rx_frm_err": 0})
        d = camera_sweep.debugfs_delta(before, after)
        self.assertEqual(d["errors"], {})
        self.assertEqual(d["info"], {"5800800.csi/frames_no_buffer": 18})
        cc = {"bus_info": "platform:5800800.csi", "sequence": {"gaps": 1},
              "user_hold": {"max_us": 380000, "max_index": 0}}
        p = camera_sweep.debugfs_problems(d, cc)
        self.assertEqual(len(p), 1)
        self.assertIn("frames_no_buffer +18", p[0])
        self.assertEqual(camera_sweep.debugfs_problems(d, dict(cc, sequence={"gaps": 0})), [])
        d2 = camera_sweep.debugfs_delta(before, dict(after, **{"5800800.csi/fifo_overflow": 2,
                                                               "5800800.csi/frames_no_buffer": 4}))
        p = camera_sweep.debugfs_problems(d2, cc)
        self.assertIn("debugfs 5800800.csi/fifo_overflow +2", p)
        self.assertIn("not buffer starvation", p[-1])
        self.assertEqual(camera_sweep.debugfs_problems(camera_sweep.debugfs_delta({}, {}), cc), [])
        t = camera_sweep.tdm_from_debugfs(d, 0)
        self.assertEqual((t["rx_fe"], t["rx_f"], t["tx_f"], t["isp_f"]), (0, 139, 139, 138))
        self.assertEqual(camera_sweep.evaluate_tdm(t, 120, 2)[0], "PASS")
        self.assertIsNone(camera_sweep.tdm_from_debugfs(d, 1))

    def test_compliance(self):
        txt = ("Total for sun6i-csi device /dev/video0: 49, Succeeded: 48, Failed: 1, Warnings: 2\n"
               "Grand Total for sun6i-csi device /dev/media0: 120, Succeeded: 120, Failed: 0, Warnings: 3\n")
        self.assertEqual(camera_sweep.parse_compliance(txt), (120, 120, 0, 3))
        self.assertEqual(camera_sweep.evaluate_compliance(txt.splitlines()[0], 1)[0], "FAIL")
        self.assertEqual(camera_sweep.evaluate_compliance("v4l2-compliance: unrecognized option '-m'", 1)[0],
                         "INCOMPLETE")
        self.assertEqual(camera_sweep.evaluate_compliance("Segmentation fault", 139)[0], "FAIL")

    def test_misc(self):
        m = json.load(open(camera_sweep.DEFAULT_MATRIX))
        self.assertEqual(camera_sweep.classify_board("Radxa Cubie A7Z", m), "a7z")
        self.assertEqual(camera_sweep.classify_board("Radxa Cubie A7A", m), "a7a")
        self.assertEqual(camera_sweep.classify_board("Radxa Cubie A5E", m), "a5e")
        self.assertEqual(camera_sweep.classify_board("", m), "unknown")
        self.assertEqual(camera_sweep.parse_cma_free_kb("CmaFree:  1234 kB\n"), 1234)
        self.assertIsNone(camera_sweep.parse_cma_free_kb(""))
        self.assertEqual(camera_sweep.parse_cma_sysfs_kb("/sys/kernel/mm/cma/a/available_pages:100\n"
                                                         "/sys/kernel/mm/cma/b/available_pages:28\n", 4096), 512)
        self.assertIsNone(camera_sweep.parse_cma_sysfs_kb("", 4096))
        irq = camera_sweep.parse_interrupts(" 161:  10  5  GICv3 161 Level  5900000.isp\n  1: 3 GICv3 eth\n")
        self.assertEqual(list(irq.values()), [15])
        argv = camera_sweep.media_ctl_args('-V "{sensor}":0[fmt:SRGGB10_1X10/1920x1080 field:none]',
                                           {"csi2_entity": "sun6i-mipi-csi2"}, {"sensor": "imx214 3-0010"})
        self.assertEqual(argv, ["-V", '"imx214 3-0010":0[fmt:SRGGB10_1X10/1920x1080 field:none]'])

    def test_matrix_consistency(self):
        m = json.load(open(camera_sweep.DEFAULT_MATRIX))
        names = {e["name"] for e in m["captures"]}
        for e in m["captures"]:
            for b in e["boards"]:
                self.assertIn(b, m["boards"])
                self.assertIn(e["camera"], m["boards"][b]["cameras"], e["name"])
            self.assertIn(e["status"], ("active", "not-yet"))
            if e["status"] == "active":
                for k in ("fourcc", "width", "height", "fps_target", "media_ctl"):
                    self.assertIn(k, e, e["name"])
                self.assertEqual(len(e["fourcc"]), 4)
        for d in m["dual"]:
            for n in d["entries"]:
                self.assertIn(n, names)
        for lk in m["leak"]:
            self.assertIn(lk["entry"], names)
        for it in m["isp3a"]:
            self.assertIn(it["entry"], names)
            e = next(x for x in m["captures"] if x["name"] == it["entry"])
            self.assertEqual(e["fourcc"], "NV12", it["name"])
            for b in it["boards"]:
                self.assertIn(b, e["boards"])
        self.assertEqual(m["boards"]["a5e"]["status"], "blocked")

    def test_3a_helpers(self):
        start, frames, summary = camera_sweep.parse_3a_output("junk\n" + fake_3a_lines(60))
        self.assertEqual(start["exp"], 199)
        self.assertEqual(len(frames), 60)
        self.assertEqual(summary["frames"], 60)
        conv, over = camera_sweep.ae_convergence(frames, 50.0, 0.10)
        self.assertIsNotNone(conv)
        self.assertLess(conv, 40)
        self.assertIsNone(camera_sweep.ae_limit(start, frames[-1], 50.0, 0.10))
        r, g, b = camera_sweep.yuv_to_rgb(100.0, 128.0, 128.0)
        self.assertEqual((r, g, b), (100.0, 100.0, 100.0))
        rg, bg, err = camera_sweep.grey_world_error(120.0, 100.0, 90.0)
        self.assertAlmostEqual(err, 0.2)
        self.assertIsNone(camera_sweep.grey_world_error(1.0, 0.0, 1.0))
        # the statistics are taken after the WB gains: R/G follows the R gain with slope ~1
        self.assertAlmostEqual(camera_sweep.awb_tap_slope(frames), 1.0, delta=0.05)
        self.assertIsNone(camera_sweep.awb_tap_slope(frames[:1]))

    def test_evaluate_3a(self):
        cfg = {"target": 50, "ae_tol_pct": 10}
        cc = fake_cc("v", "NV12", 150, 30.0)
        cc["quality"] = {"yuv_mean_last": [110, 128, 128], "noise_seq": [148, 149],
                         "diff_mean": [0, 0, 0], "diff_std": [2.0, 1.0, 1.0]}
        all3 = ["ae", "awb", "hist0"]
        ev = camera_sweep.evaluate_3a

        def run(expect=all3, rc=0, q=cc, **kw):
            st, fr, su = camera_sweep.parse_3a_output(fake_3a_lines(130, rc=rc, **kw))
            return ev(cfg, st, fr, su, rc, q, expect)

        v, p, m = run()
        self.assertEqual((v, p), ("PASS", []))
        self.assertEqual(m["awb_frame"]["error"], 0.0)
        self.assertTrue(m["awb_frame"]["within_tol"])
        self.assertEqual(run(zero=("hist0",))[0], "FAIL")
        self.assertEqual(run(expect=["ae", "awb"], zero=("hist0",))[0], "PASS")
        self.assertIn("AE statistics all zero", run(zero=("ae",))[1])
        v, p, _ = run(ae_stuck=True)
        self.assertEqual(v, "FAIL")
        self.assertTrue(any("stuck" in x or "did not converge" in x for x in p), p)
        v, p, m = run(dark=True)                         # scene too dark: limited, not a failure
        self.assertEqual(v, "PASS", p)
        self.assertEqual(m["ae"]["limited"], "dark")
        self.assertEqual(run(rc=3)[0], "FAIL")
        self.assertIn("no cam_check --quality data (frame colour and noise not measured)", run(q=None)[1])
        self.assertEqual(ev(cfg, None, [], None, 1, cc, all3)[0], "FAIL")

    def test_ctrl_resets(self):
        ctrls = camera_sweep.parse_ctrl_list(CTRL_LIST.format(exposure=1960, vertical_blanking=2, analogue_gain=0,
                                                              link_frequency=1, test_pattern=4))
        self.assertEqual(len(ctrls), 8)
        self.assertEqual(camera_sweep.ctrl_resets(ctrls),
                         [("exposure", 1960, 3184), ("vertical_blanking", 2, 1194),
                          ("link_frequency", 1, 0), ("test_pattern", 4, 0)])

    def test_evaluate_3a_frozen_and_black(self):
        cfg = {"target": 50, "ae_tol_pct": 10}
        cc = fake_cc("v", "NV12", 150, 30.0)
        st, fr, su = camera_sweep.parse_3a_output(fake_3a_lines(130, dark=True))
        for f in fr:                                     # black scene: AE stays at the black level
            f["ae"]["raw_mean"] = 12.0
        cc["quality"] = {"yuv_mean_last": [61, 128, 128], "noise_seq": [148, 149],
                         "diff_mean": [0, 0, 0], "diff_std": [1.6, 0.7, 0.5]}
        v, p, m = camera_sweep.evaluate_3a(cfg, st, fr, su, 0, cc, ["ae", "awb", "hist0"])
        self.assertEqual(v, "INCOMPLETE", p)
        self.assertIn("scene too dark", p[0])
        cc["quality"]["diff_std"] = [0.0, 0.0, 0.0]      # test pattern / frozen input
        v, p, m = camera_sweep.evaluate_3a(cfg, st, fr, su, 0, cc, ["ae", "awb", "hist0"])
        self.assertEqual(v, "FAIL")
        self.assertTrue(any("identical" in x for x in p), p)

    def test_measurement_deltas(self):
        b = {"isp3a": [{"name": "x", "measurements": {"ae": {"converged_frame": 12}, "noise": {"sigma_yuv": [1.5]}}}]}
        c = {"isp3a": [{"name": "x", "measurements": {"ae": {"converged_frame": 15}, "noise": {"sigma_yuv": [1.5]}}}]}
        self.assertEqual(camera_sweep.measurement_deltas(c, b), ["x: AE frames to converge 12 -> 15"])
        self.assertEqual(camera_sweep.parse_ctrls("exposure: 10\nanalogue_gain: 2\nfoo: 3\n"),
                         {"exposure": 10, "analogue_gain": 2})

    def test_baseline(self):
        base = {"captures": [{"name": "a", "verdict": "PASS", "fps": 48.6}, {"name": "b", "verdict": "PASS"}],
                "compliance": [{"name": "n", "verdict": "PASS", "totals": {"failed": 0, "succeeded": 49}}]}
        cur = {"stages": ["capture", "compliance"],
               "captures": [{"name": "a", "verdict": "PASS", "fps": 40.0}],
               "compliance": [{"name": "n", "verdict": "FAIL", "totals": {"failed": 1, "succeeded": 48}}]}
        r = camera_sweep.compare_baseline(cur, base, 2.0)
        self.assertIn("captures b: in the baseline but missing from this run", r)
        self.assertTrue(any("fps" in x for x in r))
        self.assertTrue(any("failed 0 -> 1" in x for x in r))
        cur["only"] = "^a$"
        self.assertNotIn("captures b: in the baseline but missing from this run",
                         camera_sweep.compare_baseline(cur, base, 2.0))
        cur["stages"] = ["compliance"]
        self.assertFalse(any(x.startswith("captures b") for x in camera_sweep.compare_baseline(cur, base, 2.0)))


class CamCheckBuild(unittest.TestCase):
    @unittest.skipUnless(os.path.exists(camera_sweep.DEFAULT_CROSS_CC), "Buildroot cross gcc (bld.a7a) missing")
    def test_cross_compile(self):
        tmp = tempfile.mkdtemp(prefix="cam-check-build-", dir=HERE)
        try:
            ok, msg = camera_sweep.build_cam_check(camera_sweep.DEFAULT_CROSS_CC, os.path.join(tmp, "cam_check"))
            self.assertTrue(ok, msg)
        finally:
            shutil.rmtree(tmp)

    @unittest.skipUnless(shutil.which("gcc") and os.path.exists("/usr/include/linux/videodev2.h"),
                         "host gcc or linux headers missing")
    def test_host_build_error_path_json(self):
        tmp = tempfile.mkdtemp(prefix="cam-check-host-", dir=HERE)
        try:
            exe = os.path.join(tmp, "cam_check")
            ok, msg = camera_sweep.build_cam_check("gcc", exe)
            self.assertTrue(ok, msg)
            p = subprocess.run([exe, "-d", os.path.join(tmp, "no-such-video"), "-f", "NV12", "-w", "1920",
                                "-h", "1080", "-n", "5"], capture_output=True, text=True, timeout=30)
            self.assertEqual(p.returncode, 2)
            cc = camera_sweep.parse_cam_check(p.stdout)
            self.assertIsNotNone(cc, p.stdout)
            self.assertEqual(cc["result"], "error")
            self.assertEqual(cc["errors"][0]["stage"], "open")
            self.assertEqual(cc["frames_received"], 0)
            v, problems = camera_sweep.evaluate_capture({"fps_target": 30}, cc, p.returncode, {})
            self.assertEqual(v, "FAIL")
            p = subprocess.run([exe, "-d", "/dev/null", "-f", "NV12"], capture_output=True, text=True, timeout=30)
            self.assertEqual(p.returncode, 2)
            self.assertEqual(camera_sweep.parse_cam_check(p.stdout)["errors"][0]["stage"], "args")
            # /dev/null is not a V4L2 device: QUERYCAP fails, no hang
            p = subprocess.run([exe, "-d", "/dev/null", "-f", "NV12", "-w", "64", "-h", "64", "-n", "1"],
                               capture_output=True, text=True, timeout=30)
            self.assertEqual(p.returncode, 2)
            self.assertEqual(camera_sweep.parse_cam_check(p.stdout)["errors"][0]["stage"], "querycap")
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
