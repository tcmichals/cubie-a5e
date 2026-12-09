#!/usr/bin/env python3
"""Randomized differential probe models for the NPU test bench ("Level 2" tests).

testing/npu_op_probes.py holds one hand-written model per operator. This file
generates many randomized but valid quantized single-op models from a seed, so the
Teflon NPU path can be compared against the TFLite CPU reference over a wide
parameter space (kernel, stride, padding, fused activation, odd channel counts,
non-square inputs, extreme zero points and scales, broadcasting).

Families (--families):

  conv    CONV_2D            uint8 / int8 per-tensor, kernel 1/3/5, stride 1/2,
                             SAME/VALID, fused NONE/RELU/RELU6
  dwconv  DEPTHWISE_CONV_2D  same variety, depth multiplier 1 or 2
  fc      FULLY_CONNECTED    rank-2 and rank-4 (flattened) inputs, batch 1..3
  add     ADD                different input scales/zero points, broadcasting
  sub     SUB                same as add

Every fourth case of a family (index % 4 == 3) is an edge case: zero points at the
extremes (0/255, -128/127), tiny or large input scales, 1x1 spatial size, and
channel counts 1, 3, 17 or 255. The "edge" list in the parameters says which;
"adjusted" says where a bias or zero point was moved so that a fused RELU/RELU6
output is not constant for the bench input.

A case is fully determined by (family, seed, index): its name encodes all three
(diff_conv_s42_007) and its random stream is seeded from them, so a failing case
is rebuilt with generate_case(family, seed, index). Parameters are recorded as a
JSON-able dict next to the model.

Quantization follows what TFLite 2.11 checks: bias scale = input scale * weight
scale (float32), int32 bias with zero point 0, int8 weights symmetric (zero point
0), RELU6 output scale 6/255 or larger with the zero point at the bottom of the
range. Output scale and zero point are derived from the value range the bench input
(bytes 16..79, tools/npu_perf_compare.py) produces, so outputs use the quantized
range instead of saturating to a constant.

  testing/npu_diff_probes.py --seed 42 --count 8 --out-dir DIR [--families conv,fc]
  testing/npu_diff_probes.py --seed 42 --count 8 --list

--count is per family. Standard library only.
"""

import argparse
import json
import math
import os
import random
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from npu_op_probes import (ACT_NONE, ACT_RELU, ACT_RELU6, INT8, INT32, SAME,  # noqa: E402
                           UINT8, VALID, Graph)

FAMILIES = ("conv", "dwconv", "fc", "add", "sub")
FAMILY_OP = {"conv": "CONV_2D", "dwconv": "DEPTHWISE_CONV_2D", "fc": "FULLY_CONNECTED",
             "add": "ADD", "sub": "SUB"}
ACT_NAMES = {ACT_NONE: "NONE", ACT_RELU: "RELU", ACT_RELU6: "RELU6"}

MAX_MODEL_BYTES = 200 * 1024
MAX_WEIGHT_BYTES = 120 * 1024      # keeps every model well below MAX_MODEL_BYTES
MAX_MACS = 3_000_000               # CPU reference under qemu stays fast
MAX_ELEMS = 64 * 1024              # per activation tensor

# The bench feeds every input byte from 16..79 (tools/npu_perf_compare.py).
BENCH_LO, BENCH_HI = 16, 79
_BENCH = [((i * 13 + 10) % 64) + 16 for i in range(64)]

NORMAL_CH = (1, 2, 3, 4, 5, 7, 8, 9, 12, 13, 16, 17, 24, 31, 32)
EDGE_CH = (1, 3, 17, 255)


def f32(x):
    """Round to float32, as stored in the model."""
    return struct.unpack("<f", struct.pack("<f", float(x)))[0]


def qrange(dtype):
    return (0, 255) if dtype == UINT8 else (-128, 127)


def as_bytes(values, dtype):
    return bytes(v & 0xFF for v in values) if dtype == INT8 else bytes(values)


def bench_stats(zp, scale):
    """Mean and std of the real input value for the bench byte pattern."""
    vals = [(q - zp) * scale for q in _BENCH]
    mean = sum(vals) / len(vals)
    std = math.sqrt(sum((v - mean) ** 2 for v in vals) / len(vals))
    return mean, std


def log_uniform(rng, lo, hi):
    return math.exp(rng.uniform(math.log(lo), math.log(hi)))


def pick_act_quant(rng, dtype, act_fn, lo, hi):
    """Output (scale, zp) covering the real range [lo, hi] for the fused activation."""
    qmin, qmax = qrange(dtype)
    if act_fn == ACT_RELU6:
        return f32(6.0 / 255 * rng.uniform(1.0, 1.25)), qmin
    if act_fn == ACT_RELU:
        hi = max(hi, 1e-6)
        return f32(hi / 255 * rng.uniform(1.0, 1.3)), qmin
    lo, hi = min(lo, 0.0), max(hi, 0.0)
    if hi - lo < 1e-6:
        hi = lo + 1e-3
    scale = (hi - lo) / 255 * rng.uniform(1.0, 1.3)
    zp = qmin - int(round(lo / scale))
    return f32(scale), max(qmin, min(qmax, zp))


def pick_input_quant(rng, dtype, edge, tags, wide=True):
    """(scale, zp) for an activation input; edge cases pull extremes.
    wide: the zero point may lie anywhere in the type range (30 %)."""
    qmin, qmax = qrange(dtype)
    scale = log_uniform(rng, 0.01, 0.2)
    zp = rng.randint(BENCH_LO + 8, BENCH_HI - 8)     # bench bytes straddle zero
    if rng.random() < 0.3 and wide:
        zp = rng.randint(qmin, qmax)
    if edge:
        choice = rng.choice(("zp", "scale", "both"))
        if choice in ("zp", "both"):
            zp = rng.choice((qmin, qmax))
            tags.append(f"input_zp_{zp}")
        if choice in ("scale", "both"):
            if rng.random() < 0.5:
                scale = log_uniform(rng, 1e-4, 1e-3)
                tags.append("tiny_scale")
            else:
                scale = log_uniform(rng, 1.0, 10.0)
                tags.append("large_scale")
    return f32(scale), zp


def draw_weights(rng, n, dtype, edge, tags):
    """Quantized weight values and their zero point."""
    if dtype == INT8:
        r = 127 if (edge and rng.random() < 0.5) else rng.randint(4, 100)
        zp = 0
        vals = [rng.randint(-r, r) for _ in range(n)]
    else:
        if edge and rng.random() < 0.5:
            zp = rng.choice((0, 255))
            tags.append(f"weight_zp_{zp}")
        else:
            zp = rng.randint(100, 156)
        r = rng.randint(8, 120)
        vals = [max(0, min(255, zp + rng.randint(-r, r))) for _ in range(n)]
    if all(v == zp for v in vals):
        vals[0] = zp + 1 if zp < (127 if dtype == INT8 else 255) else zp - 1
    return vals, zp


def bias_and_range(rng, rows, w_zp, w_scale, bias_scale, mx, sx, act_fn, acc_q, tags,
                   frac=(1.0, 1.0, 1.0)):
    """Random int32 bias per output channel and the estimated real output range
    [lo, hi] for the bench input (mean +- 2.5 std per channel).

    frac = (mean, min, max) fraction of kernel taps inside the input over the
    output positions (SAME padding adds zeros at the border).

    With a fused RELU/RELU6 a channel whose result is mostly negative (RELU6:
    mostly above 6) would be a constant, so there the bias moves the channel's
    mean into the useful range (tag "bias_centered")."""
    f_mean, f_min, f_max = frac
    bias_r = max(1, int(acc_q * 0.5))
    bias, lo, hi = [], 0.0, 0.0
    centered = False
    for row in rows:
        wr = [(v - w_zp) * w_scale for v in row]
        mu0 = mx * sum(wr)
        sd = sx * math.sqrt(sum(v * v for v in wr) * f_mean)
        b = rng.randint(-bias_r, bias_r)
        mu = mu0 * f_mean + b * bias_scale
        if (act_fn != ACT_NONE and mu + 0.5 * sd <= 0) or (act_fn == ACT_RELU6 and mu - 0.5 * sd >= 6):
            want = rng.uniform(-0.5, 1.0) * sd
            if act_fn == ACT_RELU6:
                want = min(want, 4.0)
            b = int(round((want - mu0 * f_mean) / bias_scale))
            b = max(-(1 << 31), min((1 << 31) - 1, b))
            centered = True
        bias.append(b)
        for f in (f_min, f_mean, f_max):
            mu = mu0 * f + b * bias_scale
            lo, hi = min(lo, mu - 2.5 * sd), max(hi, mu + 2.5 * sd)
    if centered:
        tags.append("bias_centered")
    return bias, lo, hi


def tap_fraction(n, k, s, padding):
    """Per-axis fraction of kernel taps inside the input: (mean, min, max)."""
    o = out_size(n, k, s, padding)
    before = max(0, ((o - 1) * s + k - n) // 2) if padding == SAME else 0
    fr = []
    for i in range(o):
        start = i * s - before
        fr.append(sum(1 for t in range(k) if 0 <= start + t < n) / k)
    return sum(fr) / len(fr), min(fr), max(fr)


def out_size(n, k, s, padding):
    return (n + s - 1) // s if padding == SAME else (n - k) // s + 1


# ---------------------------------------------------------------------------
# Families
# ---------------------------------------------------------------------------


def _conv_like(rng, edge, depthwise):
    tags = []
    dtype = rng.choice((UINT8, INT8))
    k = rng.choice((1, 3, 3, 5))
    stride = rng.choice((1, 1, 2))
    padding = rng.choice((SAME, VALID))
    act_fn = rng.choice((ACT_NONE, ACT_RELU, ACT_RELU6))
    mult = 1
    if edge and rng.random() < 0.5:
        h = w = 1
        tags.append("1x1_spatial")
    elif rng.random() < 0.5:
        h, w = rng.randint(1, 8), rng.randint(1, 8)
    else:
        h, w = rng.randint(9, 24), rng.randint(9, 24)
    if edge:
        cin = rng.choice(EDGE_CH)
        cout = rng.choice(EDGE_CH)
        tags.append(f"channels_{cin}_{cout}")
    else:
        cin, cout = rng.choice(NORMAL_CH), rng.choice(NORMAL_CH)
    if depthwise:
        mult = rng.choice((1, 1, 1, 2))
        if cin * mult > 255:
            mult = 1
        cout = cin * mult
    if padding == VALID and (k > h or k > w):
        padding = SAME
    if out_size(h, k, stride, padding) * out_size(w, k, stride, padding) * cout < 2:
        # a single output value is constant whatever the input
        if depthwise:
            cin, cout = 3, 3 * mult
        else:
            cout = 3
    # Size caps: weights, activations and MACs.
    while True:
        kk = k * k * (1 if depthwise else cin)
        n_w = cout * kk
        oh, ow = out_size(h, k, stride, padding), out_size(w, k, stride, padding)
        if n_w <= MAX_WEIGHT_BYTES and oh * ow * cout * kk <= MAX_MACS and \
                h * w * cin <= MAX_ELEMS and oh * ow * cout <= MAX_ELEMS:
            break
        if h * w > 1 and (h * w * cin > MAX_ELEMS or oh * ow * cout * kk > MAX_MACS or oh * ow * cout > MAX_ELEMS):
            h, w = max(1, h * 3 // 4), max(1, w * 3 // 4)
            if padding == VALID and (k > h or k > w):
                padding = SAME
        elif not depthwise and cin > 1:
            cin = max(1, cin * 3 // 4)
        else:
            k = 1
    in_scale, in_zp = pick_input_quant(rng, dtype, edge, tags)
    qw, w_zp = draw_weights(rng, n_w, dtype, edge, tags)

    mx, sx = bench_stats(in_zp, in_scale)
    rms_x = math.sqrt(mx * mx + sx * sx) or in_scale
    rms_qw = math.sqrt(sum((v - w_zp) ** 2 for v in qw) / n_w) or 1.0
    target = rng.uniform(2.0, 4.0) if act_fn == ACT_RELU6 else log_uniform(rng, 0.5, 8.0)
    w_scale = f32(target / (math.sqrt(kk) * rms_qw * rms_x))

    acc_q = math.sqrt(kk) * rms_qw * rms_x / in_scale        # accumulator std, int units
    bias_scale = f32(in_scale * w_scale)
    rows = [qw[c * kk:(c + 1) * kk] if not depthwise else [qw[i * cout + c] for i in range(k * k)]
            for c in range(cout)]
    fh, fw = tap_fraction(h, k, stride, padding), tap_fraction(w, k, stride, padding)
    frac = (fh[0] * fw[0], fh[1] * fw[1], fh[2] * fw[2])
    bias, lo, hi = bias_and_range(rng, rows, w_zp, w_scale, bias_scale, mx, sx, act_fn, acc_q, tags, frac)
    out_scale, out_zp = pick_act_quant(rng, dtype, act_fn, lo, hi)
    if in_scale * w_scale >= out_scale:
        out_scale = f32(in_scale * w_scale * 1.01)

    params = dict(dtype="uint8" if dtype == UINT8 else "int8", input_shape=[1, h, w, cin],
                  kernel=k, stride=stride, padding="SAME" if padding == SAME else "VALID",
                  act=ACT_NAMES[act_fn], in_scale=in_scale, in_zp=in_zp, w_scale=w_scale, w_zp=w_zp,
                  bias_scale=bias_scale, out_scale=out_scale, out_zp=out_zp,
                  output_shape=[1, out_size(h, k, stride, padding), out_size(w, k, stride, padding), cout],
                  edge=tags)
    if depthwise:
        params["depth_multiplier"] = mult
        wshape = [1, k, k, cout]
    else:
        params["cout"] = cout
        wshape = [cout, k, k, cin]
    params["weight_shape"] = wshape

    g = Graph()
    x = g.tensor("input", [1, h, w, cin], dtype, in_scale, in_zp)
    wt = g.tensor("weights", wshape, dtype, w_scale, w_zp, as_bytes(qw, dtype))
    bt = g.tensor("bias", [cout], INT32, bias_scale, 0, struct.pack("<%di" % cout, *bias))
    y = g.tensor("output", params["output_shape"], dtype, out_scale, out_zp)
    if depthwise:
        data = g.build("DEPTHWISE_CONV_2D", [x, wt, bt], [y], "DepthwiseConv2DOptions",
                       [(0, "B", padding), (1, "i", stride), (2, "i", stride), (3, "i", mult),
                        (4, "B", act_fn), (5, "i", 1), (6, "i", 1)])
    else:
        data = g.build("CONV_2D", [x, wt, bt], [y], "Conv2DOptions",
                       [(0, "B", padding), (1, "i", stride), (2, "i", stride), (3, "B", act_fn),
                        (4, "i", 1), (5, "i", 1)])
    return params, data


def gen_conv(rng, edge):
    return _conv_like(rng, edge, depthwise=False)


def gen_dwconv(rng, edge):
    return _conv_like(rng, edge, depthwise=True)


def gen_fc(rng, edge):
    tags = []
    dtype = rng.choice((UINT8, INT8))
    act_fn = rng.choice((ACT_NONE, ACT_RELU, ACT_RELU6))
    if edge:
        n_in, n_out = rng.choice(EDGE_CH), rng.choice(EDGE_CH)
        tags.append(f"units_{n_in}_{n_out}")
    else:
        n_in, n_out = rng.randint(1, 300), rng.randint(1, 200)
    batch = rng.choice((1, 1, 1, 2, 3))
    if n_out == 1:
        batch = 3           # at least 2 output values, or the output is constant
    while n_in * n_out > MAX_WEIGHT_BYTES:
        n_in = max(1, n_in * 3 // 4)
    rank4 = None
    if batch == 1 and rng.random() < 0.3:
        # [1, h, w, c] input flattened by FULLY_CONNECTED (keep_num_dims false)
        c = rng.choice([d for d in (1, 2, 3, 4, 5, 8) if n_in % d == 0] or [1])
        rest = n_in // c
        h = rng.choice([d for d in range(1, rest + 1) if rest % d == 0])
        rank4 = [1, h, rest // h, c]
    in_shape = rank4 or [batch, n_in]
    in_scale, in_zp = pick_input_quant(rng, dtype, edge, tags)
    qw, w_zp = draw_weights(rng, n_in * n_out, dtype, edge, tags)
    mx, sx = bench_stats(in_zp, in_scale)
    rms_x = math.sqrt(mx * mx + sx * sx) or in_scale
    rms_qw = math.sqrt(sum((v - w_zp) ** 2 for v in qw) / len(qw)) or 1.0
    target = rng.uniform(2.0, 4.0) if act_fn == ACT_RELU6 else log_uniform(rng, 0.5, 8.0)
    w_scale = f32(target / (math.sqrt(n_in) * rms_qw * rms_x))
    acc_q = math.sqrt(n_in) * rms_qw * rms_x / in_scale
    bias_scale = f32(in_scale * w_scale)
    rows = [qw[o * n_in:(o + 1) * n_in] for o in range(n_out)]
    bias, lo, hi = bias_and_range(rng, rows, w_zp, w_scale, bias_scale, mx, sx, act_fn, acc_q, tags)
    out_scale, out_zp = pick_act_quant(rng, dtype, act_fn, lo, hi)
    if in_scale * w_scale >= out_scale:
        out_scale = f32(in_scale * w_scale * 1.01)
    out_shape = [1 if rank4 else batch, n_out]
    params = dict(dtype="uint8" if dtype == UINT8 else "int8", input_shape=in_shape,
                  units_in=n_in, units_out=n_out, act=ACT_NAMES[act_fn],
                  in_scale=in_scale, in_zp=in_zp, w_scale=w_scale, w_zp=w_zp, bias_scale=bias_scale,
                  out_scale=out_scale, out_zp=out_zp, output_shape=out_shape, edge=tags)
    g = Graph()
    x = g.tensor("input", in_shape, dtype, in_scale, in_zp)
    wt = g.tensor("weights", [n_out, n_in], dtype, w_scale, w_zp, as_bytes(qw, dtype))
    bt = g.tensor("bias", [n_out], INT32, bias_scale, 0, struct.pack("<%di" % n_out, *bias))
    y = g.tensor("output", out_shape, dtype, out_scale, out_zp)
    data = g.build("FULLY_CONNECTED", [x, wt, bt], [y], "FullyConnectedOptions",
                   [(0, "B", act_fn), (1, "B", 0), (2, "B", 0), (3, "B", 0)])
    return params, data


def _binary(rng, edge, op):
    tags = []
    dtype = rng.choice((UINT8, INT8))
    act_fn = rng.choice((ACT_NONE, ACT_RELU, ACT_RELU6))
    if edge and rng.random() < 0.5:
        h = w = 1
        tags.append("1x1_spatial")
    else:
        h, w = rng.randint(1, 24), rng.randint(1, 24)
    c = rng.choice(EDGE_CH) if edge else rng.choice(NORMAL_CH)
    if h * w == 1 and c == 1:
        c = 3               # a single output value is constant whatever the input
    if edge:
        tags.append(f"channels_{c}")
    while h * w * c > MAX_ELEMS:
        h, w = max(1, h * 3 // 4), max(1, w * 3 // 4)
    full = [1, h, w, c]
    bcast = rng.choice(("none", "none", "none", "channel", "spatial", "a_channel"))
    shape_a, shape_b = list(full), list(full)
    if bcast == "channel":
        shape_b = [1, 1, 1, c]
    elif bcast == "spatial":
        shape_b = [1, h, w, 1]
    elif bcast == "a_channel":
        shape_a = [1, 1, 1, c]
    if act_fn == ACT_RELU6:
        # keep both inputs in a few units so the sum crosses 0..6
        sa, sb = f32(log_uniform(rng, 0.05, 0.2)), f32(log_uniform(rng, 0.05, 0.2))
        za = pick_input_quant(rng, dtype, False, [], wide=False)[1]
        zb = pick_input_quant(rng, dtype, False, [], wide=False)[1]
        if edge:
            za = rng.choice(qrange(dtype))
            tags.append(f"input_zp_{za}")
    else:
        wide = act_fn == ACT_NONE
        sa, za = pick_input_quant(rng, dtype, edge, tags, wide)
        sb, zb = pick_input_quant(rng, dtype, edge and rng.random() < 0.5, tags, wide)

    def real_range():
        # exact real range of the result for the bench input
        a_lo, a_hi = (BENCH_LO - za) * sa, (BENCH_HI - za) * sa
        b_lo, b_hi = (BENCH_LO - zb) * sb, (BENCH_HI - zb) * sb
        if op == "ADD":
            return a_lo + b_lo, a_hi + b_hi
        return a_lo - b_hi, a_hi - b_lo

    lo, hi = real_range()
    if (act_fn != ACT_NONE and hi <= 0.25 * (hi - lo)) or (act_fn == ACT_RELU6 and lo >= 3.0):
        # RELU/RELU6 of a mostly negative (RELU6: mostly > 6) result is a constant: move the zero
        # points so about three quarters of the result is positive
        za = BENCH_LO + (BENCH_HI - BENCH_LO) // 4
        zb = za if op == "ADD" else BENCH_HI - (BENCH_HI - BENCH_LO) // 4
        tags.append("relu_zp_shift")
        lo, hi = real_range()
    out_scale, out_zp = pick_act_quant(rng, dtype, act_fn, lo, hi)
    # TFLite ADD/SUB: twice_max_input_scale / (2^20 * out_scale) must be < 1
    floor = 2 * max(sa, sb) / (1 << 20) * 1.01
    if out_scale <= floor:
        out_scale = f32(floor * 2)
    params = dict(dtype="uint8" if dtype == UINT8 else "int8", shape_a=shape_a, shape_b=shape_b,
                  output_shape=full, broadcast=bcast, act=ACT_NAMES[act_fn],
                  a_scale=sa, a_zp=za, b_scale=sb, b_zp=zb, out_scale=out_scale, out_zp=out_zp, edge=tags)
    g = Graph()
    a = g.tensor("input_a", shape_a, dtype, sa, za)
    b = g.tensor("input_b", shape_b, dtype, sb, zb)
    y = g.tensor("output", full, dtype, out_scale, out_zp)
    opt = "AddOptions" if op == "ADD" else "SubOptions"
    data = g.build(op, [a, b], [y], opt, [(0, "B", act_fn)])
    return params, data


def gen_add(rng, edge):
    return _binary(rng, edge, "ADD")


def gen_sub(rng, edge):
    return _binary(rng, edge, "SUB")


ADJUST_TAGS = ("bias_centered", "relu_zp_shift")

GENERATORS = {"conv": gen_conv, "dwconv": gen_dwconv, "fc": gen_fc, "add": gen_add, "sub": gen_sub}


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


def case_name(family, seed, index):
    return f"diff_{family}_s{seed}_{index:03d}"


def generate_case(family, seed, index):
    """One case, rebuilt from (family, seed, index) alone."""
    if family not in GENERATORS:
        raise ValueError(f"unknown family {family!r} (known: {', '.join(FAMILIES)})")
    rng = random.Random(f"npu-diff:{family}:{seed}:{index}")
    edge = index % 4 == 3
    params, data = GENERATORS[family](rng, edge)
    if len(data) >= MAX_MODEL_BYTES:
        raise AssertionError(f"{case_name(family, seed, index)}: {len(data)} bytes")
    # "edge" lists the deliberate edge choices; "adjusted" the corrections that keep
    # a fused RELU/RELU6 output from being constant
    tags = params.pop("edge")
    params = dict(params, family=family, op=FAMILY_OP[family], seed=seed, index=index,
                  edge=[t for t in tags if t not in ADJUST_TAGS],
                  adjusted=[t for t in tags if t in ADJUST_TAGS])
    return {"name": case_name(family, seed, index), "family": family, "params": params, "data": data}


def generate(seed, count, families=FAMILIES):
    """count cases per family -> [{name, family, params, data}]."""
    if isinstance(families, str):
        families = [f for f in families.split(",") if f]
    return [generate_case(fam, seed, i) for fam in families for i in range(count)]


def write_cases(out_dir, cases):
    os.makedirs(out_dir, exist_ok=True)
    for c in cases:
        with open(os.path.join(out_dir, c["name"] + ".tflite"), "wb") as f:
            f.write(c["data"])
    meta = [{"name": c["name"], "family": c["family"], "bytes": len(c["data"]), "params": c["params"]}
            for c in cases]
    with open(os.path.join(out_dir, "cases.json"), "w") as f:
        json.dump(meta, f, indent=1, sort_keys=True)
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--count", type=int, default=8, help="cases per family (default 8)")
    ap.add_argument("--families", default=",".join(FAMILIES))
    ap.add_argument("--out-dir")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args(argv)
    fams = [f for f in args.families.split(",") if f]
    bad = [f for f in fams if f not in GENERATORS]
    if bad:
        ap.error(f"unknown families: {', '.join(bad)} (known: {', '.join(FAMILIES)})")
    cases = generate(args.seed, args.count, fams)
    if args.list or not args.out_dir:
        for c in cases:
            p = c["params"]
            shape = p.get("input_shape") or p.get("shape_a")
            print(f"{c['name']:24s} {p['op']:18s} {p['dtype']:5s} {p['act']:5s} "
                  f"in={shape} out={p['output_shape']} {len(c['data'])}B"
                  + (f" edge={','.join(p['edge'])}" if p["edge"] else ""))
        return 0
    write_cases(args.out_dir, cases)
    print(f"{len(cases)} cases -> {args.out_dir} (cases.json)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
