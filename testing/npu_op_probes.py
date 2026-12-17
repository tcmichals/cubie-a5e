#!/usr/bin/env python3
"""Single-operator TFLite probe models for the NPU test bench.

Each probe is a tiny quantized .tflite file with exactly one operator. The bench
(testing/npu_sweep.py) runs every probe through the Teflon delegate and the TFLite
CPU reference, and from the Teflon verbose log, the NPU IRQ count and the output
comparison it decides where the op ran:

  NPU      Teflon claimed the op and the NPU raised interrupts
  CLAIMED  Teflon claimed the op, no NPU interrupt (Mesa CPU-staged path)
  CPU      Teflon declined the op; TFLite ran it on the Cortex-A
  WRONG    Teflon claimed the op and the output differs from the CPU reference

That gives the operator -> Teflon -> Mesa etnaviv -> kernel map in
docs/common/NPU_ACCELERATION_GUIDE.md section 4.1 as measured data.

The models are written with a small FlatBuffers writer in this file, so neither
TensorFlow nor the flatbuffers package is needed on the host (standard library only).

  testing/npu_op_probes.py --list
  testing/npu_op_probes.py --out-dir /path/to/dir [--only REGEX]
"""

import argparse
import os
import re
import struct
import sys

# ---------------------------------------------------------------------------
# Minimal FlatBuffers writer (back-to-front, like the reference builder)
# ---------------------------------------------------------------------------


class Builder:
    def __init__(self):
        self.buf = bytearray()   # grows at the front; offsets count from the end
        self.minalign = 1
        self._fields = None
        self._table_start = 0

    def off(self):
        return len(self.buf)

    def _pad(self, n):
        self.buf[0:0] = b"\0" * n

    def prep(self, align, additional):
        self.minalign = max(self.minalign, align)
        pad = (-(len(self.buf) + additional)) % align
        self._pad(pad)

    def _prepend(self, fmt, val):
        self.buf[0:0] = struct.pack("<" + fmt, val)

    def scalar(self, fmt, val):
        size = struct.calcsize(fmt)
        self.prep(size, 0)
        self._prepend(fmt, val)
        return self.off()

    def uoffset(self, target):
        self.prep(4, 0)
        self._prepend("I", self.off() + 4 - target)

    def string(self, s):
        data = s.encode() + b"\0"
        self.prep(4, len(data))
        self.buf[0:0] = data
        self._prepend("I", len(data) - 1)
        return self.off()

    def bytes_vector(self, data, align=16):
        self.prep(4, len(data))
        self.prep(align, len(data))
        self.buf[0:0] = bytes(data)
        self._prepend("I", len(data))
        return self.off()

    def scalar_vector(self, fmt, values):
        size = struct.calcsize(fmt)
        self.prep(4, size * len(values))
        self.prep(size, size * len(values))
        for v in reversed(values):
            self._prepend(fmt, v)
        self._prepend("I", len(values))
        return self.off()

    def offset_vector(self, offsets):
        self.prep(4, 4 * len(offsets))
        for o in reversed(offsets):
            self.uoffset(o)
        self._prepend("I", len(offsets))
        return self.off()

    def start(self):
        self._fields = {}
        self._table_start = self.off()

    def add(self, slot, fmt, val):
        self._fields[slot] = self.scalar(fmt, val)

    def add_off(self, slot, target):
        self.uoffset(target)
        self._fields[slot] = self.off()

    def end(self):
        self.prep(4, 0)
        self._prepend("i", 0)               # soffset to the vtable, patched below
        obj = self.off()
        nslots = (max(self._fields) + 1) if self._fields else 0
        vt = [0] * nslots
        for slot, pos in self._fields.items():
            vt[slot] = obj - pos
        for v in reversed(vt):
            self._prepend("H", v)
        self._prepend("H", obj - self._table_start)
        self._prepend("H", 4 + 2 * nslots)
        vt_off = self.off()
        idx = len(self.buf) - obj
        struct.pack_into("<i", self.buf, idx, vt_off - obj)
        self._fields = None
        return obj

    def finish(self, root, ident=b"TFL3"):
        self.prep(max(self.minalign, 4), 8)
        self.buf[0:0] = ident
        self.uoffset(root)
        return bytes(self.buf)


# ---------------------------------------------------------------------------
# TFLite schema constants (schema.fbs)
# ---------------------------------------------------------------------------

FLOAT32, INT32, UINT8, INT8 = 0, 2, 3, 9

OP = {
    "ADD": 0, "AVERAGE_POOL_2D": 1, "CONCATENATION": 2, "CONV_2D": 3,
    "DEPTHWISE_CONV_2D": 4, "FULLY_CONNECTED": 9, "LOGISTIC": 14, "MAX_POOL_2D": 17,
    "MUL": 18, "RELU": 19, "RELU6": 21, "RESHAPE": 22, "SOFTMAX": 25, "TANH": 28,
    "PAD": 34, "TRANSPOSE": 39, "MEAN": 40, "SUB": 41, "STRIDED_SLICE": 45,
    "RESIZE_NEAREST_NEIGHBOR": 97, "LEAKY_RELU": 98, "ABS": 101, "HARD_SWISH": 117,
}

# BuiltinOptions union index -> list of (slot, fmt) in schema order
OPT = {
    "Conv2DOptions": 1, "DepthwiseConv2DOptions": 2, "Pool2DOptions": 5,
    "FullyConnectedOptions": 8, "SoftmaxOptions": 9, "ConcatenationOptions": 10,
    "AddOptions": 11, "ReshapeOptions": 17, "MulOptions": 21, "PadOptions": 22,
    "TransposeOptions": 26, "ReducerOptions": 27, "SubOptions": 28,
    "StridedSliceOptions": 32, "ResizeNearestNeighborOptions": 74,
    "LeakyReluOptions": 75, "AbsOptions": 78, "HardSwishOptions": 91,
}

SAME, VALID = 0, 1
ACT_NONE, ACT_RELU, ACT_RELU6 = 0, 1, 3


def lcg_bytes(n, seed, lo, hi):
    """Deterministic pseudo-random bytes in [lo, hi]."""
    out = bytearray()
    x = seed & 0xFFFFFFFF
    for _ in range(n):
        x = (1103515245 * x + 12345) & 0x7FFFFFFF
        out.append(lo + (x >> 16) % (hi - lo + 1))
    return bytes(out)


class Graph:
    """One subgraph with one operator."""

    def __init__(self):
        self.tensors = []

    def tensor(self, name, shape, ttype, scale=None, zp=None, data=None, qdim=0):
        """scale/zp may be lists (per-channel quantization along axis qdim)."""
        self.tensors.append(dict(name=name, shape=list(shape), type=ttype,
                                 scale=scale, zp=zp, data=data, qdim=qdim))
        return len(self.tensors) - 1

    def build(self, op_name, inputs, outputs, opt_name=None, opt_fields=(), opt_vectors=()):
        return self.build_ops([dict(op=op_name, inputs=inputs, outputs=outputs, opt=opt_name,
                                    fields=opt_fields, vectors=opt_vectors)], outputs)

    def build_ops(self, ops, graph_outputs):
        """Several operators in one subgraph (run in list order)."""
        b = Builder()
        # buffers: 0 = sentinel, then one per tensor
        buf_offs = []
        for t in self.tensors:
            data_off = b.bytes_vector(t["data"]) if t["data"] is not None else None
            b.start()
            if data_off is not None:
                b.add_off(0, data_off)
            buf_offs.append(b.end())
        b.start()
        sentinel = b.end()

        tensor_offs = []
        for i, t in enumerate(self.tensors):
            q_off = None
            if t["scale"] is not None:
                scales = t["scale"] if isinstance(t["scale"], list) else [t["scale"]]
                zps = t["zp"] if isinstance(t["zp"], list) else [t["zp"]]
                s_off = b.scalar_vector("f", scales)
                z_off = b.scalar_vector("q", zps)
                b.start()
                b.add_off(2, s_off)
                b.add_off(3, z_off)
                if len(scales) > 1:
                    b.add(6, "i", t["qdim"])
                q_off = b.end()
            name_off = b.string(t["name"])
            shape_off = b.scalar_vector("i", t["shape"])
            b.start()
            b.add_off(0, shape_off)
            b.add(1, "B", t["type"])
            b.add(2, "I", i + 1)
            b.add_off(3, name_off)
            if q_off is not None:
                b.add_off(4, q_off)
            tensor_offs.append(b.end())

        codes = []
        op_offs = []
        for o in ops:
            if OP[o["op"]] not in codes:
                codes.append(OP[o["op"]])
            opt_off = None
            if o["opt"]:
                vec_offs = {slot: b.scalar_vector(fmt, vals) for slot, fmt, vals in o["vectors"]}
                b.start()
                for slot, fmt, val in o["fields"]:
                    b.add(slot, fmt, val)
                for slot, voff in vec_offs.items():
                    b.add_off(slot, voff)
                opt_off = b.end()
            in_off = b.scalar_vector("i", o["inputs"])
            out_off = b.scalar_vector("i", o["outputs"])
            b.start()
            b.add(0, "I", codes.index(OP[o["op"]]))
            b.add_off(1, in_off)
            b.add_off(2, out_off)
            if opt_off is not None:
                b.add(3, "B", OPT[o["opt"]])
                b.add_off(4, opt_off)
            op_offs.append(b.end())
        produced = {t for o in ops for t in o["outputs"]}
        consumed = [t for o in ops for t in o["inputs"]]
        g_inputs = []
        for t in consumed:
            if t not in produced and self.tensors[t]["data"] is None and t not in g_inputs:
                g_inputs.append(t)

        tens_vec = b.offset_vector(tensor_offs)
        g_in = b.scalar_vector("i", g_inputs)
        g_out = b.scalar_vector("i", graph_outputs)
        ops_vec = b.offset_vector(op_offs)
        sg_name = b.string("main")
        b.start()
        b.add_off(0, tens_vec)
        b.add_off(1, g_in)
        b.add_off(2, g_out)
        b.add_off(3, ops_vec)
        b.add_off(4, sg_name)
        sg_off = b.end()

        opcode_offs = []
        for code in codes:
            b.start()
            b.add(0, "b", min(code, 127))
            b.add(2, "i", 1)
            b.add(3, "i", code)
            opcode_offs.append(b.end())

        opcodes = b.offset_vector(opcode_offs)
        subgraphs = b.offset_vector([sg_off])
        buffers = b.offset_vector([sentinel] + buf_offs)
        desc = b.string("npu-op-probe " + "+".join(o["op"] for o in ops))
        b.start()
        b.add(0, "I", 3)
        b.add_off(1, opcodes)
        b.add_off(2, subgraphs)
        b.add_off(3, desc)
        b.add_off(4, buffers)
        return b.finish(b.end())


# ---------------------------------------------------------------------------
# Probe definitions
# ---------------------------------------------------------------------------

# The bench feeds bytes 16..79 (npu_perf_compare.py). A zero point of 48 makes that
# -32..31, so every probe sees negative and positive values and a constant or
# sign-broken NPU output cannot match the CPU reference by accident.
IN_SCALE, IN_ZP = 0.05, 48           # uint8 activations
I8_SCALE, I8_ZP = 0.05, 48           # int8 activations


def act(g, name, shape, dtype=UINT8, scale=None, zp=None):
    if dtype == UINT8:
        return g.tensor(name, shape, UINT8, scale or IN_SCALE, IN_ZP if zp is None else zp)
    return g.tensor(name, shape, INT8, scale or I8_SCALE, I8_ZP if zp is None else zp)


def i32_const(g, name, values, shape=None):
    return g.tensor(name, shape or [len(values)], INT32, data=struct.pack("<%di" % len(values), *values))


def conv(kh=3, kw=3, cin=8, cout=16, hw=16, stride=1, padding=SAME, act_fn=ACT_NONE,
         dtype=UINT8, depthwise=False, per_channel=False, out_scale=0.1):
    """per_channel: int8 weights with one scale per output channel (TFLite/Ultralytics
    int8 export style; Mesa etnaviv declines it today, etnaviv_ml.c tensor_quantization_supported())."""
    assert not per_channel or dtype == INT8, "TFLite per-channel quantization is int8 only"
    g = Graph()
    x = act(g, "input", [1, hw, hw, cin], dtype)
    w_scale = 0.02
    if depthwise:
        cout = cin
        wshape = [1, kh, kw, cout]
    else:
        wshape = [cout, kh, kw, cin]
    n = wshape[0] * wshape[1] * wshape[2] * wshape[3]
    if dtype == UINT8:
        w = g.tensor("weights", wshape, UINT8, w_scale, 128, lcg_bytes(n, 7, 120, 136))
    else:
        raw = lcg_bytes(n, 7, 0, 16)
        qdim = 3 if depthwise else 0
        if per_channel:
            w_scales = [w_scale * (0.5 + 0.1 * (c % 8)) for c in range(cout)]
            w = g.tensor("weights", wshape, INT8, w_scales, [0] * cout,
                         bytes((v - 8) & 0xFF for v in raw), qdim=qdim)
        else:
            w = g.tensor("weights", wshape, INT8, w_scale, 0, bytes((v - 8) & 0xFF for v in raw))
    bias_vals = [((i * 37) % 21) - 10 for i in range(cout)]
    in_scale = IN_SCALE if dtype == UINT8 else I8_SCALE
    if per_channel:
        b = g.tensor("bias", [cout], INT32, [in_scale * ws for ws in w_scales], [0] * cout,
                     struct.pack("<%di" % cout, *bias_vals))
    else:
        b = g.tensor("bias", [cout], INT32, in_scale * w_scale, 0,
                     struct.pack("<%di" % cout, *bias_vals))
    out_hw = (hw + stride - 1) // stride if padding == SAME else (hw - kh) // stride + 1
    if act_fn == ACT_RELU6:
        y = act(g, "output", [1, out_hw, out_hw, cout], dtype,
                scale=6.0 / 255 if dtype == UINT8 else 6.0 / 127,
                zp=0 if dtype == UINT8 else 0)
    else:
        y = act(g, "output", [1, out_hw, out_hw, cout], dtype, scale=out_scale, zp=128 if dtype == UINT8 else 0)
    if depthwise:
        return g.build("DEPTHWISE_CONV_2D", [x, w, b], [y], "DepthwiseConv2DOptions",
                       [(0, "B", padding), (1, "i", stride), (2, "i", stride), (3, "i", 1),
                        (4, "B", act_fn), (5, "i", 1), (6, "i", 1)])
    return g.build("CONV_2D", [x, w, b], [y], "Conv2DOptions",
                   [(0, "B", padding), (1, "i", stride), (2, "i", stride), (3, "B", act_fn),
                    (4, "i", 1), (5, "i", 1)])


def fully_connected(n_in=64, n_out=16, act_fn=ACT_NONE, shape=None):
    g = Graph()
    x = act(g, "input", shape or [1, n_in])
    w = g.tensor("weights", [n_out, n_in], UINT8, 0.02, 128, lcg_bytes(n_in * n_out, 11, 120, 136))
    b = g.tensor("bias", [n_out], INT32, IN_SCALE * 0.02, 0, struct.pack("<%di" % n_out, *([3] * n_out)))
    y = act(g, "output", [1, n_out], scale=0.1, zp=128)
    return g.build("FULLY_CONNECTED", [x, w, b], [y], "FullyConnectedOptions", [(0, "B", act_fn)])


def binary(op, act_fn=ACT_NONE, shape=(1, 16, 16, 8)):
    g = Graph()
    a = act(g, "input_a", shape)
    b = act(g, "input_b", shape, scale=0.04, zp=40)
    if act_fn == ACT_RELU6:
        y = act(g, "output", shape, scale=6.0 / 255, zp=0)
    elif op == "MUL":
        y = act(g, "output", shape, scale=0.02, zp=128)
    else:
        y = act(g, "output", shape, scale=0.05, zp=128)
    opt = {"ADD": "AddOptions", "SUB": "SubOptions", "MUL": "MulOptions"}[op]
    return g.build(op, [a, b], [y], opt, [(0, "B", act_fn)])


def binary_broadcast(op):
    """16x16x8 op 1x1x8. Mesa once read past the small input instead of broadcasting."""
    g = Graph()
    a = act(g, "input_a", (1, 16, 16, 8))
    b = act(g, "input_b", (1, 1, 1, 8), scale=0.04, zp=40)
    y = act(g, "output", (1, 16, 16, 8), scale=0.05, zp=128)
    return g.build(op, [a, b], [y], {"ADD": "AddOptions", "SUB": "SubOptions"}[op], [(0, "B", ACT_NONE)])


def concat(axis, rescale=False):
    g = Graph()
    if axis in (3, -1):
        a, b, out = [1, 8, 8, 4], [1, 8, 8, 4], [1, 8, 8, 8]
    else:
        a, b, out = [1, 4, 8, 8], [1, 4, 8, 8], [1, 8, 8, 8]
    x0 = act(g, "input_a", a)
    x1 = act(g, "input_b", b, scale=0.02 if rescale else None, zp=10 if rescale else None)
    y = act(g, "output", out)
    return g.build("CONCATENATION", [x0, x1], [y], "ConcatenationOptions",
                   [(0, "i", axis), (1, "B", ACT_NONE)])


def pad(p=1):
    g = Graph()
    x = act(g, "input", [1, 16, 16, 8])
    pads = i32_const(g, "paddings", [0, 0, p, p, p, p, 0, 0], [4, 2])
    y = act(g, "output", [1, 16 + 2 * p, 16 + 2 * p, 8])
    return g.build("PAD", [x, pads], [y], "PadOptions")


def pad_conv(p=1):
    """PAD + CONV_2D VALID stride 2: how PyTorch exports (YOLOv8) write a padded strided conv."""
    g = Graph()
    x = act(g, "input", [1, 32, 32, 8])
    pads = i32_const(g, "paddings", [0, 0, p, p, p, p, 0, 0], [4, 2])
    hw = 32 + 2 * p
    m = act(g, "padded", [1, hw, hw, 8])
    w = g.tensor("weights", [16, 3, 3, 8], UINT8, 0.02, 128, lcg_bytes(16 * 9 * 8, 7, 120, 136))
    bias = g.tensor("bias", [16], INT32, IN_SCALE * 0.02, 0, struct.pack("<16i", *range(-8, 8)))
    out_hw = (hw - 3) // 2 + 1
    y = act(g, "output", [1, out_hw, out_hw, 16], scale=0.1, zp=128)
    return g.build_ops([
        dict(op="PAD", inputs=[x, pads], outputs=[m], opt="PadOptions", fields=[], vectors=()),
        dict(op="CONV_2D", inputs=[m, w, bias], outputs=[y], opt="Conv2DOptions",
             fields=[(0, "B", VALID), (1, "i", 2), (2, "i", 2), (3, "B", ACT_NONE), (4, "i", 1), (5, "i", 1)],
             vectors=()),
    ], [y])


def conv_concat_rescale(act_fn=ACT_NONE, visible=False, shared=False):
    """Two 1x1 convolutions with their own output scales into one CONCATENATION, as in InceptionV1.
    visible: the first convolution's output is also a model output; shared: it is read twice."""
    g = Graph()
    x = act(g, "input", [1, 16, 16, 8])
    ops, mids = [], []
    for i, scale in enumerate((0.05, 6.0 / 255 if act_fn == ACT_RELU6 else 0.08)):
        w = g.tensor(f"weights_{i}", [8, 1, 1, 8], UINT8, 0.02, 128, lcg_bytes(64, 7 + i, 100, 156))
        b = g.tensor(f"bias_{i}", [8], INT32, IN_SCALE * 0.02, 0, struct.pack("<8i", *([3] * 8)))
        m = act(g, f"mid_{i}", [1, 16, 16, 8], scale=scale, zp=0 if act_fn else 100)
        ops.append(dict(op="CONV_2D", inputs=[x, w, b], outputs=[m], opt="Conv2DOptions",
                        fields=[(0, "B", VALID), (1, "i", 1), (2, "i", 1), (3, "B", act_fn),
                                (4, "i", 1), (5, "i", 1)], vectors=()))
        mids.append(m)
    ins = mids + mids[:1] if shared else mids
    y = act(g, "output", [1, 16, 16, 8 * len(ins)], scale=0.09, zp=0 if act_fn else 120)
    ops.append(dict(op="CONCATENATION", inputs=ins, outputs=[y], opt="ConcatenationOptions",
                    fields=[(0, "i", 3), (1, "B", ACT_NONE)], vectors=()))
    return g.build_ops(ops, [y, mids[0]] if visible else [y])


def strided_slice():
    g = Graph()
    x = act(g, "input", [1, 16, 16, 8])
    begin = i32_const(g, "begin", [0, 0, 0, 0])
    end = i32_const(g, "end", [1, 16, 16, 4])
    strides = i32_const(g, "strides", [1, 1, 1, 1])
    y = act(g, "output", [1, 16, 16, 4])
    return g.build("STRIDED_SLICE", [x, begin, end, strides], [y], "StridedSliceOptions",
                   [(0, "i", 0), (1, "i", 0), (2, "i", 0), (3, "i", 0), (4, "i", 0)])


def pool(op, k, s, padding=VALID, hw=16, channels=8):
    g = Graph()
    x = act(g, "input", [1, hw, hw, channels])
    out = (hw + s - 1) // s if padding == SAME else (hw - k) // s + 1
    y = act(g, "output", [1, out, out, channels])
    return g.build(op, [x], [y], "Pool2DOptions",
                   [(0, "B", padding), (1, "i", s), (2, "i", s), (3, "i", k), (4, "i", k),
                    (5, "B", ACT_NONE)])


def resize_nearest(factor=2):
    g = Graph()
    x = act(g, "input", [1, 8, 8, 8])
    size = i32_const(g, "size", [8 * factor, 8 * factor])
    y = act(g, "output", [1, 8 * factor, 8 * factor, 8])
    return g.build("RESIZE_NEAREST_NEIGHBOR", [x, size], [y], "ResizeNearestNeighborOptions",
                   [(0, "B", 0), (1, "B", 0)])


def unary(op, dtype=UINT8, out_scale=None, out_zp=None, opt_name=None, opt_fields=(), shape=(1, 16, 16, 8)):
    g = Graph()
    x = act(g, "input", shape, dtype)
    y = act(g, "output", shape, dtype, scale=out_scale, zp=out_zp)
    return g.build(op, [x], [y], opt_name, opt_fields)


def transpose(perm=(0, 3, 1, 2)):
    g = Graph()
    x = act(g, "input", [1, 16, 16, 8])
    p = i32_const(g, "perm", list(perm))
    in_shape = [1, 16, 16, 8]
    y = act(g, "output", [in_shape[i] for i in perm])
    return g.build("TRANSPOSE", [x, p], [y], "TransposeOptions")


def reshape():
    g = Graph()
    x = act(g, "input", [1, 16, 16, 8])
    s = i32_const(g, "shape", [1, 16, 128, 1])
    y = act(g, "output", [1, 16, 128, 1])
    return g.build("RESHAPE", [x, s], [y], "ReshapeOptions", opt_vectors=[(0, "i", [1, 16, 128, 1])])


def mean():
    g = Graph()
    x = act(g, "input", [1, 16, 16, 8])
    axes = i32_const(g, "axes", [1, 2])
    y = act(g, "output", [1, 1, 1, 8])
    return g.build("MEAN", [x, axes], [y], "ReducerOptions", [(0, "B", 1)])


def softmax():
    g = Graph()
    x = act(g, "input", [1, 16])
    y = act(g, "output", [1, 16], scale=1.0 / 256, zp=0)
    return g.build("SOFTMAX", [x], [y], "SoftmaxOptions", [(0, "f", 1.0)])


def residual_conv_add():
    """conv(x) + x: MobileNetV2/ResNet residual; one ADD input is the NHWC graph
    input, the other an NCHW NN output (mixed layouts)."""
    g = Graph()
    x = act(g, "input", [1, 16, 16, 8])
    w = g.tensor("weights", [8, 3, 3, 8], UINT8, 0.02, 128, lcg_bytes(8 * 9 * 8, 7, 120, 136))
    bias = g.tensor("bias", [8], INT32, IN_SCALE * 0.02, 0, struct.pack("<8i", *range(-4, 4)))
    y = act(g, "conv_out", [1, 16, 16, 8], scale=0.05, zp=128)
    z = act(g, "output", [1, 16, 16, 8], scale=0.08, zp=128)
    return g.build_ops([
        dict(op="CONV_2D", inputs=[x, w, bias], outputs=[y], opt="Conv2DOptions",
             fields=[(0, "B", SAME), (1, "i", 1), (2, "i", 1), (3, "B", ACT_NONE), (4, "i", 1), (5, "i", 1)],
             vectors=()),
        dict(op="ADD", inputs=[y, x], outputs=[z], opt="AddOptions", fields=[(0, "B", ACT_NONE)], vectors=()),
    ], [z])


def silu():
    """x * sigmoid(x): the SiLU activation, 57 times in an Ultralytics YOLO (gap G9)."""
    g = Graph()
    x = act(g, "input", [1, 16, 16, 8])
    sgm = act(g, "sigmoid", [1, 16, 16, 8], scale=1.0 / 256, zp=0)
    y = act(g, "output", [1, 16, 16, 8], scale=0.02, zp=128)
    return g.build_ops([
        dict(op="LOGISTIC", inputs=[x], outputs=[sgm], opt=None, fields=(), vectors=()),
        dict(op="MUL", inputs=[x, sgm], outputs=[y], opt="MulOptions", fields=[(0, "B", ACT_NONE)], vectors=()),
    ], [y])


def add_alias():
    """x + x: both ADD inputs are the same tensor (must be declined or handled)."""
    g = Graph()
    x = act(g, "input", [1, 16, 16, 8])
    y = act(g, "output", [1, 16, 16, 8], scale=0.1, zp=128)
    return g.build("ADD", [x, x], [y], "AddOptions", [(0, "B", ACT_NONE)])


def conv_then_transpose(perm):
    """conv output (channels-first inside the NPU) followed by an explicit TRANSPOSE."""
    g = Graph()
    x = act(g, "input", [1, 16, 16, 8])
    w = g.tensor("weights", [8, 3, 3, 8], UINT8, 0.02, 128, lcg_bytes(8 * 9 * 8, 7, 120, 136))
    bias = g.tensor("bias", [8], INT32, IN_SCALE * 0.02, 0, struct.pack("<8i", *range(-4, 4)))
    y = act(g, "conv_out", [1, 16, 16, 8], scale=0.05, zp=128)
    p = i32_const(g, "perm", list(perm))
    z = act(g, "output", [[1, 16, 16, 8][i] for i in perm], scale=0.05, zp=128)
    return g.build_ops([
        dict(op="CONV_2D", inputs=[x, w, bias], outputs=[y], opt="Conv2DOptions",
             fields=[(0, "B", SAME), (1, "i", 1), (2, "i", 1), (3, "B", ACT_NONE), (4, "i", 1), (5, "i", 1)],
             vectors=()),
        dict(op="TRANSPOSE", inputs=[y, p], outputs=[z], opt="TransposeOptions", fields=(), vectors=()),
    ], [z])


# name -> (TFLite op, builder). Keep the names stable: baselines and
# testing/npu_matrix.json refer to them.
PROBES = {
    "conv2d_3x3_s1":          ("CONV_2D", lambda: conv()),
    "conv2d_3x3_s2":          ("CONV_2D", lambda: conv(stride=2)),
    "conv2d_7x7_s1":          ("CONV_2D", lambda: conv(kh=7, kw=7, hw=20)),
    "conv2d_7x7_s2":          ("CONV_2D", lambda: conv(kh=7, kw=7, hw=64, cin=3, stride=2)),
    "conv2d_1x1":             ("CONV_2D", lambda: conv(kh=1, kw=1)),
    "conv2d_3x3_relu6":       ("CONV_2D", lambda: conv(act_fn=ACT_RELU6)),
    "conv2d_3x3_valid":       ("CONV_2D", lambda: conv(padding=VALID)),
    "conv2d_3x3_int8":        ("CONV_2D", lambda: conv(dtype=INT8)),
    "conv2d_3x3_int8_perchannel": ("CONV_2D", lambda: conv(dtype=INT8, per_channel=True)),
    "dwconv_3x3_int8_perchannel": ("DEPTHWISE_CONV_2D", lambda: conv(dtype=INT8, depthwise=True, per_channel=True)),
    "dwconv_3x3_s1":          ("DEPTHWISE_CONV_2D", lambda: conv(depthwise=True)),
    "dwconv_3x3_s2":          ("DEPTHWISE_CONV_2D", lambda: conv(depthwise=True, stride=2)),
    "dwconv_5x5_s2_odd":      ("DEPTHWISE_CONV_2D", lambda: conv(kh=5, kw=5, hw=17, depthwise=True, stride=2)),
    "fully_connected_64x16":  ("FULLY_CONNECTED", lambda: fully_connected()),
    "add":                    ("ADD", lambda: binary("ADD")),
    "add_relu":               ("ADD", lambda: binary("ADD", ACT_RELU)),
    "add_relu6":              ("ADD", lambda: binary("ADD", ACT_RELU6)),
    "add_alias":              ("ADD", lambda: add_alias()),
    "residual_conv_add":      ("CONV_2D+ADD", lambda: residual_conv_add()),
    "silu":                   ("LOGISTIC+MUL", lambda: silu()),
    "sub":                    ("SUB", lambda: binary("SUB")),
    "mul":                    ("MUL", lambda: binary("MUL")),
    "concat_axis3":           ("CONCATENATION", lambda: concat(3)),
    "concat_axis1":           ("CONCATENATION", lambda: concat(1)),
    "pad_1":                  ("PAD", lambda: pad(1)),
    "pad_conv_s2":            ("PAD+CONV_2D", lambda: pad_conv()),
    "strided_slice_ch":       ("STRIDED_SLICE", lambda: strided_slice()),
    "maxpool_2x2_s2":         ("MAX_POOL_2D", lambda: pool("MAX_POOL_2D", 2, 2)),
    "maxpool_5x5_s1_same":    ("MAX_POOL_2D", lambda: pool("MAX_POOL_2D", 5, 1, SAME)),
    "avgpool_2x2_s2":         ("AVERAGE_POOL_2D", lambda: pool("AVERAGE_POOL_2D", 2, 2)),
    "resize_nearest_2x":      ("RESIZE_NEAREST_NEIGHBOR", lambda: resize_nearest(2)),
    "relu":                   ("RELU", lambda: unary("RELU")),
    "relu6":                  ("RELU6", lambda: unary("RELU6")),
    "logistic":               ("LOGISTIC", lambda: unary("LOGISTIC", out_scale=1.0 / 256, out_zp=0)),
    "tanh":                   ("TANH", lambda: unary("TANH", out_scale=1.0 / 128, out_zp=128)),
    "abs_int8":               ("ABS", lambda: unary("ABS", INT8, opt_name="AbsOptions")),
    "leaky_relu":             ("LEAKY_RELU", lambda: unary("LEAKY_RELU", opt_name="LeakyReluOptions",
                                                           opt_fields=[(0, "f", 0.1)])),
    "hard_swish":             ("HARD_SWISH", lambda: unary("HARD_SWISH", opt_name="HardSwishOptions")),
    "mean_hw":                ("MEAN", lambda: mean()),
    "transpose_nhwc_nchw":    ("TRANSPOSE", lambda: transpose()),
    "transpose_nchw_nhwc":    ("TRANSPOSE", lambda: transpose((0, 2, 3, 1))),
    "conv_transpose_nchw":    ("CONV_2D+TRANSPOSE", lambda: conv_then_transpose((0, 3, 1, 2))),
    "conv_transpose_nhwc":    ("CONV_2D+TRANSPOSE", lambda: conv_then_transpose((0, 2, 3, 1))),
    "reshape":                ("RESHAPE", lambda: reshape()),
    "softmax":                ("SOFTMAX", lambda: softmax()),
    "conv2d_9x9_s2":           ("CONV_2D", lambda: conv(kh=9, kw=9, hw=32, stride=2)),
    "conv2d_3x3_s3":           ("CONV_2D", lambda: conv(stride=3)),
    "conv2d_1x7_s1":           ("CONV_2D", lambda: conv(kh=1, kw=7)),
    "conv2d_13x13_s1":         ("CONV_2D", lambda: conv(kh=13, kw=13, hw=32)),
    "dwconv_1x1":              ("DEPTHWISE_CONV_2D", lambda: conv(kh=1, kw=1, depthwise=True, out_scale=0.01)),
    "dwconv_3x3_c3":           ("DEPTHWISE_CONV_2D", lambda: conv(cin=3, depthwise=True)),
    "fully_connected_relu":    ("FULLY_CONNECTED", lambda: fully_connected(n_out=64, act_fn=ACT_RELU)),
    "fully_connected_4d":      ("FULLY_CONNECTED", lambda: fully_connected(n_in=512, shape=[1, 4, 4, 32])),
    "add_broadcast":           ("ADD", lambda: binary_broadcast("ADD")),
    "concat_rescale":          ("CONCATENATION", lambda: concat(3, rescale=True)),
    "conv_concat_rescale":     ("CONV_2D+CONCATENATION", lambda: conv_concat_rescale()),
    "conv_concat_relu":        ("CONV_2D+CONCATENATION", lambda: conv_concat_rescale(ACT_RELU)),
    "conv_concat_relu6":       ("CONV_2D+CONCATENATION", lambda: conv_concat_rescale(ACT_RELU6)),
    "conv_concat_visible":     ("CONV_2D+CONCATENATION", lambda: conv_concat_rescale(visible=True)),
    "conv_concat_shared":      ("CONV_2D+CONCATENATION", lambda: conv_concat_rescale(shared=True)),
    "avgpool_3x3_s1_c5":       ("AVERAGE_POOL_2D", lambda: pool("AVERAGE_POOL_2D", 3, 1, channels=5)),
}


def build_probes(only=None):
    rx = re.compile(only) if only else None
    out = []
    for name, (op, fn) in PROBES.items():
        if rx and not rx.search(name):
            continue
        out.append({"name": name, "op": op, "data": fn()})
    return out


def write_probes(out_dir, only=None):
    os.makedirs(out_dir, exist_ok=True)
    paths = {}
    for p in build_probes(only):
        path = os.path.join(out_dir, f"probe_{p['name']}.tflite")
        with open(path, "wb") as f:
            f.write(p["data"])
        paths[p["name"]] = path
    return paths


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir")
    ap.add_argument("--only")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.list or not args.out_dir:
        for name, (op, _) in PROBES.items():
            print(f"{name:24s} {op}")
        return 0
    for name, path in write_probes(args.out_dir, args.only).items():
        print(f"{path} ({os.path.getsize(path)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
