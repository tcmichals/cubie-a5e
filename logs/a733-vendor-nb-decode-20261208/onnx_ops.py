#!/usr/bin/env python3
"""Minimal stdlib-only ONNX graph lister (python3 -I onnx_ops.py model.onnx).

Decodes just enough protobuf to print nodes (op_type, name, inputs, outputs,
selected attributes) and initializer shapes. No onnx/protobuf package needed.
"""
import struct
import sys
from collections import Counter


def varint(b, i):
    r = s = 0
    while True:
        c = b[i]
        i += 1
        r |= (c & 0x7F) << s
        s += 7
        if c < 0x80:
            return r, i


def fields(b):
    i = 0
    while i < len(b):
        k, i = varint(b, i)
        f, t = k >> 3, k & 7
        if t == 0:
            v, i = varint(b, i)
        elif t == 1:
            v = b[i:i + 8]
            i += 8
        elif t == 2:
            n, i = varint(b, i)
            v = b[i:i + n]
            i += n
        elif t == 5:
            v = b[i:i + 4]
            i += 4
        else:
            raise ValueError("wire type %d" % t)
        yield f, t, v


def attr(b):
    a = {"name": None}
    ints = []
    for f, t, v in fields(b):
        if f == 1:
            a["name"] = v.decode()
        elif f == 2:
            a["f"] = struct.unpack("<f", v)[0]
        elif f == 3:
            a["i"] = v - (1 << 64) if v >= 1 << 63 else v
        elif f == 4:
            a["s"] = v.decode(errors="replace")
        elif f == 8:
            if t == 2:
                j = 0
                while j < len(v):
                    x, j = varint(v, j)
                    ints.append(x - (1 << 64) if x >= 1 << 63 else x)
            else:
                ints.append(v)
    if ints:
        a["ints"] = ints
    return a


def main(path):
    m = open(path, "rb").read()
    graph = next(v for f, t, v in fields(m) if f == 7)
    nodes, inits = [], {}
    for f, t, v in fields(graph):
        if f == 1:
            n = {"in": [], "out": [], "attrs": []}
            for g, _, w in fields(v):
                if g == 1:
                    n["in"].append(w.decode())
                elif g == 2:
                    n["out"].append(w.decode())
                elif g == 3:
                    n["name"] = w.decode()
                elif g == 4:
                    n["op"] = w.decode()
                elif g == 5:
                    n["attrs"].append(attr(w))
            nodes.append(n)
        elif f == 5:
            dims, name = [], None
            for g, _, w in fields(v):
                if g == 1:
                    dims.append(w)
                elif g == 8:
                    name = w.decode()
            inits[name] = dims
    for k, n in enumerate(nodes):
        at = []
        for a in n["attrs"]:
            val = a.get("ints", a.get("i", a.get("f", a.get("s"))))
            at.append("%s=%s" % (a["name"], val))
        ws = [str(inits[x]) for x in n["in"] if x in inits]
        print("%3d %-10s %-28s in=%s out=%s %s %s" % (
            k, n["op"], n.get("name", ""), [x for x in n["in"] if x not in inits],
            n["out"], " ".join(at), " ".join(ws)))
    print("op counts:", dict(Counter(n["op"] for n in nodes)))


if __name__ == "__main__":
    main(sys.argv[1])
