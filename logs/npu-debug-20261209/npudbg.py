#!/usr/bin/env python3
"""NPU correctness debug runner (board side).

Runs a .tflite model on the CPU and on Teflon with the npu_perf_compare input pattern,
optionally with extra graph outputs (intermediate tensors), and compares every output
per invoke.

  npudbg.py MODEL [--outputs all|i,j,..] [--iters N] [--teflon-lib L] [--procs-tag T]
"""
import argparse, ctypes, hashlib, os, struct, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tflite_outputs as tfo  # noqa: E402
from npu_perf_compare import TFLiteRuntime  # noqa: E402


def add_outputs(buf, outs):
    """Replace the subgraph outputs vector with a new one appended at the end."""
    buf = bytearray(buf)
    fb, sg, _, _ = tfo.model_info(bytes(buf))
    field = fb.field(sg, 2)
    while len(buf) % 4:
        buf += b"\0"
    vec = len(buf)
    buf += struct.pack("<I", len(outs)) + b"".join(struct.pack("<i", t) for t in outs)
    struct.pack_into("<I", buf, field, vec - field)
    return bytes(buf)


def run(rt, model_bytes, teflon, iters):
    t = rt.tflite
    buf = ctypes.create_string_buffer(model_bytes, len(model_bytes))
    model = t.TfLiteModelCreate(buf, len(model_bytes))
    opts = t.TfLiteInterpreterOptionsCreate()
    t.TfLiteInterpreterOptionsSetNumThreads(opts, 1)
    if teflon:
        d = rt.teflon.tflite_plugin_create_delegate(None, None, 0, None)
        t.TfLiteInterpreterOptionsAddDelegate(opts, d)
    interp = t.TfLiteInterpreterCreate(model, opts)
    assert interp and t.TfLiteInterpreterAllocateTensors(interp) == 0
    for idx in range(t.TfLiteInterpreterGetInputTensorCount(interp)):
        tensor = t.TfLiteInterpreterGetInputTensor(interp, idx)
        n = t.TfLiteTensorByteSize(tensor)
        tile = bytes([((i * 13 + idx * 17 + 10) % 64) + 16 for i in range(64)])
        pat = (tile * (n // 64 + 1))[:n]
        assert t.TfLiteTensorCopyFromBuffer(tensor, ctypes.create_string_buffer(pat, n), n) == 0
    t.TfLiteTensorNumDims.argtypes = [ctypes.c_void_p]
    t.TfLiteTensorNumDims.restype = ctypes.c_int32
    t.TfLiteTensorDim.argtypes = [ctypes.c_void_p, ctypes.c_int32]
    t.TfLiteTensorDim.restype = ctypes.c_int32
    res = []
    for _ in range(iters):
        assert t.TfLiteInterpreterInvoke(interp) == 0
        outs = []
        for idx in range(t.TfLiteInterpreterGetOutputTensorCount(interp)):
            tensor = t.TfLiteInterpreterGetOutputTensor(interp, idx)
            n = t.TfLiteTensorByteSize(tensor)
            ob = ctypes.create_string_buffer(n)
            t.TfLiteTensorCopyToBuffer(tensor, ob, n)
            nd = t.TfLiteTensorNumDims(tensor)
            shp = tuple(t.TfLiteTensorDim(tensor, i) for i in range(nd))
            outs.append((bytes(ob.raw), shp))
        res.append(outs)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--outputs", default=None, help="'all' or comma list of tensor indices")
    ap.add_argument("--iters", type=int, default=3)
    ap.add_argument("--teflon-lib", default="/tmp/npu-sweep/libteflon.so")
    ap.add_argument("--tflite-lib", default="/usr/lib/libtensorflow-lite.so")
    ap.add_argument("--save", default=None, help="save NPU outputs of the first iteration to this .npz")
    ap.add_argument("--no-cpu", action="store_true")
    ap.add_argument("--nchw", action="store_true", help="also compare NPU data read as NCHW")
    ap.add_argument("--cpu", type=int, default=None)
    a = ap.parse_args()
    if a.cpu is not None:
        os.sched_setaffinity(0, {a.cpu})
    mb = open(a.model, "rb").read()
    fb, sg, ops, names = tfo.model_info(mb)
    outs = fb.ints(sg, 2)
    if a.outputs == "all":
        # every op output (non-constant), in op order, plus the graph outputs
        outs = []
        for o in ops:
            for t in o["outputs"]:
                if t not in outs:
                    outs.append(t)
    elif a.outputs:
        outs = [int(x) for x in a.outputs.split(",")]
    mb = add_outputs(mb, outs)
    producer = {t: (i, o["op"]) for i, o in enumerate(ops) for t in o["outputs"]}
    rt = TFLiteRuntime(a.tflite_lib, a.teflon_lib)
    npu = run(rt, mb, True, a.iters)
    cpu = None if a.no_cpu else run(rt, mb, False, 1)[0]
    if a.save:
        d = {}
        for k, t in enumerate(outs):
            for i, it in enumerate(npu):
                d[f"npu{i}_{t}"] = np.frombuffer(it[k][0], np.uint8)
            if cpu is not None:
                d[f"cpu_{t}"] = np.frombuffer(cpu[k][0], np.uint8)
        np.savez_compressed(a.save, **d)
    for k, t in enumerate(outs):
        op = producer.get(t, (-1, "?"))
        line = f"t{t:4d} op{op[0]:3d} {op[1]:18s} {str(npu[0][k][1]):18s}"
        hs = [hashlib.md5(it[k][0]).hexdigest()[:6] for it in npu]
        line += " npu " + ",".join(hs)
        if cpu is not None:
            for it in npu:
                x = np.frombuffer(it[k][0], np.uint8).astype(np.int32)
                y = np.frombuffer(cpu[k][0], np.uint8).astype(np.int32)
                d = np.abs(x - y)
                line += f" | max {d.max():3d} n>1 {int((d > 1).sum()):6d}"
                shp = it[k][1]
                if len(shp) == 4 and a.nchw:
                    n_, h_, w_, c_ = shp
                    xt = x.reshape(n_, c_, h_, w_).transpose(0, 2, 3, 1).reshape(-1)
                    d2 = np.abs(xt - y)
                    line += f" (nchw max {d2.max():3d} n>1 {int((d2 > 1).sum()):6d})"
        line += f" {names[t]}"
        print(line, flush=True)


if __name__ == "__main__":
    main()
