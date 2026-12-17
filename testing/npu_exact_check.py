#!/usr/bin/env python3
"""Compare the layers of a quantized model on the NPU, and on the CPU, with exact arithmetic.

TFLite's CPU kernels are not a precise reference: the optimized depthwise kernel rounds
twice and is off by one in 11-14 % of the values of the first depthwise layer of
MobileNetV1/V2, and later layers build on that. This check computes each layer with one
correct rounding instead (2026-12-16: the NPU matches it on every value of MobileNetV1).

  python3 testing/npu_exact_check.py --board root@192.168.1.11 MODEL.tflite
  python3 testing/npu_exact_check.py --board ... --image bus.jpg --every 10 --yolo yolov8n_int8.tflite

uint8 and int8, per-tensor and per-channel weights. It stops at the first operator it
does not know. Needs numpy on the host, and PIL for --image.
--every N checks every Nth layer and the last one; --yolo prints the detections of an
Ultralytics YOLOv8 detection model (output [1, 4 + classes, boxes]).
Exit 0 if the NPU is at least as close to exact as the CPU in every checked layer.
"""
import argparse
import io
import math
import os
import struct
import subprocess
import sys
import tarfile
import zlib

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "../tools"))
import tflite_outputs as T  # noqa: E402

BOARD = r"""
import sys, os, zlib
sys.path.insert(0, '/tmp/npu-sweep')
import npu_perf_compare as p, tflite_outputs as T
rt = p.TFLiteRuntime('/usr/lib/libtensorflow-lite.so', '/usr/lib/libteflon.so')
d = open('exact.tflite', 'rb').read()
x = [open('exact.in', 'rb').read()]
_, _, ops, _ = T.model_info(d)
os.makedirs('dump', exist_ok=True)
for f in os.listdir('dump'):
    os.remove('dump/' + f)
for i in map(int, sys.argv[1].split(',')):
    b = T.set_outputs(d, [ops[i]['outputs'][0]])
    for n, t in (('c', False), ('n', True)):
        o = rt.run(b, use_teflon=t, warmup=0, iters=1, inputs=x)['outputs'][0]
        open('dump/%d%s' % (i, n), 'wb').write(zlib.compress(o, 1))
"""


class Model:
    """Reader and exact interpreter of one quantized model."""

    def __init__(self, d):
        self.d = d
        self.fb, self.sg, self.ops, _ = T.model_info(d)
        self.ts = self.fb.tables(self.sg, 0)
        self.bufs = self.fb.tables(self.fb.u32(0), 4)
        self.opt = self.fb.tables(self.sg, 3)
        self.inp = self.fb.ints(self.sg, 1)[0]
        self.v = {}

    def shape(self, t):
        return self.fb.ints(self.ts[t], 0)

    def dtype(self, t):
        o = self.fb.field(self.ts[t], 1)
        return {2: np.int32, 3: np.uint8, 9: np.int8}[self.d[o] if o else 0]

    def quant(self, t, channels=False):
        o = self.fb.field(self.ts[t], 4)
        qt = o + self.fb.u32(o)
        s, n = self.fb.vector(qt, 2)
        z, _ = self.fb.vector(qt, 3)
        # The scales are exact float32 values; calculate with them in double precision.
        sc = np.array(struct.unpack_from("<%df" % n, self.d, s), dtype=np.float64)
        zp = struct.unpack_from("<q", self.d, z)[0]
        return (sc if channels else float(sc[0])), zp

    def data(self, t):
        s, n = self.fb.vector(self.bufs[self.fb.u32(self.fb.field(self.ts[t], 2))], 0)
        return np.frombuffer(self.d[s:s + n], self.dtype(t)).astype(np.int64).reshape(self.shape(t) or [1])

    def get(self, t):
        return self.v[t] if t in self.v else self.data(t)

    def real(self, t):
        s, z = self.quant(t)
        return (self.get(t) - z) * s

    def option(self, k, slot, fmt="<i", default=0):
        f = self.fb.field(self.opt[k], 4)
        if not f:
            return default
        o = self.fb.field(f + self.fb.u32(f), slot)
        return struct.unpack_from(fmt, self.d, o)[0] if o else default

    @staticmethod
    def padding(x, k, s, same, value=0):
        if not same:
            return x
        r = [(0, 0)]
        for a in (0, 1):
            n = x.shape[a + 1]
            t = max((-(-n // s) - 1) * s + k[a] - n, 0)
            r.append((t // 2, t - t // 2))
        return np.pad(x, r + [(0, 0)], constant_values=value)

    def conv(self, k, o):
        x, w, b = o["inputs"]
        y = o["outputs"][0]
        (si, zi), (sw, zw), (so, zo) = self.quant(x), self.quant(w, True), self.quant(y)
        W, B, s = self.data(w) - zw, self.data(b).ravel(), self.option(k, 1)
        P = self.padding(self.v[x] - zi, W.shape[1:3], s, self.option(k, 0, "<b") == 0)
        h, wd = self.shape(y)[1:3]
        acc = 0
        for a in range(W.shape[1]):
            for c in range(W.shape[2]):
                z = P[0, a:a + (h - 1) * s + 1:s, c:c + (wd - 1) * s + 1:s].astype(float)
                acc = acc + (z * W[0, a, c] if o["op"][0] == "D" else z @ W[:, a, c].T.astype(float))
        return (acc + B) * (si * sw / so) + zo

    def step(self, k):
        """Compute operator k. False if it is not known."""
        o = self.ops[k]
        op, i, y = o["op"], o["inputs"], o["outputs"][0]
        info = np.iinfo(self.dtype(y))
        so, zo = self.quant(y)
        if op in ("CONV_2D", "DEPTHWISE_CONV_2D"):
            r = self.conv(k, o)
        elif op == "ADD":
            r = (self.real(i[0]) + self.real(i[1])) / so + zo
        elif op == "SUB":
            r = (self.real(i[0]) - self.real(i[1])) / so + zo
        elif op == "MUL":
            r = self.real(i[0]) * self.real(i[1]) / so + zo
        elif op == "LOGISTIC":
            r = 1 / (1 + np.exp(-self.real(i[0]))) / so + zo
        elif op == "SOFTMAX":
            e = self.real(i[0]) * self.option(k, 0, "<f")
            e = np.exp(e - e.max(axis=-1, keepdims=True))
            r = e / e.sum(axis=-1, keepdims=True) / so + zo
        elif op == "QUANTIZE":
            r = self.real(i[0]) / so + zo
        elif op == "AVERAGE_POOL_2D":
            r = self.real(i[0]).mean(axis=(1, 2)) / so + zo
        elif op == "CONCATENATION":
            r = np.concatenate([self.real(t) / so + zo for t in i], axis=self.option(k, 0))
        elif op == "MAX_POOL_2D":
            s, f = self.option(k, 1), self.option(k, 3)
            P = self.padding(self.v[i[0]], (f, f), s, self.option(k, 0, "<b") == 0, info.min)
            h, w = self.shape(y)[1:3]
            r = np.max([P[:, a:a + (h - 1) * s + 1:s, c:c + (w - 1) * s + 1:s]
                        for a in range(f) for c in range(f)], axis=0)
        elif op == "PAD":
            r = np.pad(self.v[i[0]], self.data(i[1]), constant_values=self.quant(i[0])[1])
        elif op == "TRANSPOSE":
            r = self.v[i[0]].transpose(self.data(i[1]).ravel())
        elif op == "RESIZE_NEAREST_NEIGHBOR":
            f = self.shape(y)[1] // self.shape(i[0])[1]
            r = self.v[i[0]].repeat(f, axis=1).repeat(f, axis=2)
        elif op == "STRIDED_SLICE":
            b, e, s = (self.data(t).ravel() for t in i[1:4])
            bm, em = self.option(k, 0), self.option(k, 1)
            r = self.v[i[0]][tuple(slice(None if bm >> a & 1 else int(b[a]), None if em >> a & 1 else int(e[a]), int(s[a]))
                                   for a in range(len(b)))]
        elif op == "RESHAPE":
            r = self.v[i[0]]
        else:
            return False
        self.v[y] = np.clip(np.floor(r + .5), info.min, info.max).astype(np.int64).reshape(self.shape(y))
        return True


def detections(m, raw, size):
    """(class, score, box in input pixels) after a plain NMS."""
    y = m.ops[-1]["outputs"][0]
    s, z = m.quant(y)
    o = (np.frombuffer(raw, m.dtype(y)).astype(float).reshape(m.shape(y))[0] - z) * s
    score, cls = o[4:].max(axis=0), o[4:].argmax(axis=0)
    out = []
    for i in np.argsort(-score):
        if score[i] < 0.25:
            break
        cx, cy, w, h = o[:4, i] * size
        b = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
        for c, _, q in out:
            iw, ih = min(b[2], q[2]) - max(b[0], q[0]), min(b[3], q[3]) - max(b[1], q[1])
            inter = max(iw, 0) * max(ih, 0)
            if c == cls[i] and inter > 0.45 * (w * h + (q[2] - q[0]) * (q[3] - q[1]) - inter):
                break
        else:
            out.append((int(cls[i]), float(score[i]), b))
    return out


def load_image(path, shape, quant, dtype):
    """Letterboxed RGB image, 0..1, in the input quantization."""
    from PIL import Image
    h, w = shape[1:3]
    im = Image.open(path).convert("RGB")
    f = min(w / im.width, h / im.height)
    im = im.resize((round(im.width * f), round(im.height * f)), Image.BILINEAR)
    bg = Image.new("RGB", (w, h), (114, 114, 114))
    bg.paste(im, ((w - im.width) // 2, (h - im.height) // 2))
    info = np.iinfo(dtype)
    return np.clip(np.floor(np.asarray(bg) / 255 / quant[0] + quant[1] + .5), info.min, info.max).astype(dtype).tobytes()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--board", required=True, help="user@host")
    ap.add_argument("--image")
    ap.add_argument("--every", type=int, default=1, metavar="N")
    ap.add_argument("--yolo", action="store_true")
    ap.add_argument("model")
    a = ap.parse_args()
    d = open(a.model, "rb").read()
    m = Model(d)
    shape, dtype = m.shape(m.inp), m.dtype(m.inp)
    n = math.prod(shape)
    if a.image:
        raw = load_image(a.image, shape, m.quant(m.inp), dtype)
    else:
        raw = (bytes([((i * 13 + 10) % 64) + 16 for i in range(64)]) * (n // 64 + 1))[:n]
    m.v[m.inp] = np.frombuffer(raw, dtype).astype(np.int64).reshape(shape)

    known = 0
    while known < len(m.ops) and m.step(known):
        known += 1
    if known < len(m.ops):
        print(f"stops at operator {known}, {m.ops[known]['op']}")
    if not known:
        return 1
    layers = sorted({k for k in range(0, known, a.every)} | {known - 1})
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        files = [("exact.tflite", d), ("exact.in", raw), ("exact_dump.py", BOARD.encode())]
        for f in ("npu_perf_compare.py", "tflite_outputs.py"):
            files.append((f, open(os.path.join(HERE, "../tools", f), "rb").read()))
        for name, data in files:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tar.addfile(ti, io.BytesIO(data))
    run = ("mkdir -p /tmp/npu-sweep; cd /tmp/npu-sweep; tar xf - ; python3 exact_dump.py "
           + ",".join(map(str, layers)) + " >&2 && tar cf - dump")
    out = subprocess.run(["ssh", a.board, run], input=buf.getvalue(), check=True, stdout=subprocess.PIPE).stdout
    tar = tarfile.open(fileobj=io.BytesIO(out))

    bad = exact = 0
    for k in layers:
        y = m.ops[k]["outputs"][0]
        r = []
        for who in "nc":
            b = zlib.decompress(tar.extractfile(f"dump/{k}{who}").read())
            e = np.abs(np.frombuffer(b, m.dtype(y)).astype(int) - m.v[y].ravel())
            r += [e.max(), (e == 0).mean(), e.mean()]
            if a.yolo and k == len(m.ops) - 1:
                print("NPU:" if who == "n" else "CPU:", *("%d %.2f (%.0f %.0f %.0f %.0f);" % (c, s, *q) for c, s, q in detections(m, b, shape[1])))
        worse = r[2] > r[5]
        bad += worse
        exact += r[0] == 0
        print(k, m.ops[k]["op"], "NPU max %d exact %.4f mean %.4f | CPU max %d exact %.4f mean %.4f" % tuple(r), "WORSE" if worse else "")
    if a.yolo and known == len(m.ops):
        y = m.ops[-1]["outputs"][0]
        print("exact:", *("%d %.2f (%.0f %.0f %.0f %.0f);" % (c, s, *q) for c, s, q in
                          detections(m, m.v[y].astype(m.dtype(y)).tobytes(), shape[1])))
    print(f"{len(layers)} layers checked, NPU exact in {exact}, worse than the CPU in {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
