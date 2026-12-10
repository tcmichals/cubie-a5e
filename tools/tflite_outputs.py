#!/usr/bin/env python3
"""List a .tflite model's operators and re-point its graph outputs (standard library only).

Used to compare intermediate tensors between the Teflon/NPU and the CPU reference,
e.g. the raw box/class tensors of an SSD before TFLite_Detection_PostProcess, whose
sorted NMS output is not comparable element by element.

  tools/tflite_outputs.py model.tflite --list
  tools/tflite_outputs.py model.tflite --inputs-of TFLite_Detection_PostProcess -o pre_nms.tflite
  tools/tflite_outputs.py model.tflite --outputs 165,174 -o out.tflite

The subgraph's outputs vector is rewritten in place (it can only shrink), so the
rest of the FlatBuffer is untouched.
"""

import argparse
import struct
import sys

BUILTIN_NAMES = {0: "ADD", 1: "AVERAGE_POOL_2D", 2: "CONCATENATION", 3: "CONV_2D", 4: "DEPTHWISE_CONV_2D",
                 9: "FULLY_CONNECTED", 14: "LOGISTIC", 17: "MAX_POOL_2D", 18: "MUL", 22: "RESHAPE",
                 25: "SOFTMAX", 32: "CUSTOM", 34: "PAD", 39: "TRANSPOSE", 40: "MEAN", 41: "SUB",
                 45: "STRIDED_SLICE", 97: "RESIZE_NEAREST_NEIGHBOR", 114: "QUANTIZE", 6: "DEQUANTIZE"}


class FB:
    def __init__(self, buf):
        self.b = buf

    def u32(self, o):
        return struct.unpack_from("<I", self.b, o)[0]

    def i32(self, o):
        return struct.unpack_from("<i", self.b, o)[0]

    def field(self, table, slot):
        """Absolute offset of a table field, or None if absent."""
        vt = table - self.i32(table)
        vt_len = struct.unpack_from("<H", self.b, vt)[0]
        off_pos = 4 + 2 * slot
        if off_pos >= vt_len:
            return None
        rel = struct.unpack_from("<H", self.b, vt + off_pos)[0]
        return table + rel if rel else None

    def ref(self, table, slot):
        o = self.field(table, slot)
        return None if o is None else o + self.u32(o)

    def vector(self, table, slot):
        v = self.ref(table, slot)
        if v is None:
            return None, 0
        return v + 4, self.u32(v)

    def tables(self, table, slot):
        start, n = self.vector(table, slot)
        return [start + 4 * i + self.u32(start + 4 * i) for i in range(n)] if start else []

    def ints(self, table, slot):
        start, n = self.vector(table, slot)
        return [self.i32(start + 4 * i) for i in range(n)] if start else []

    def string(self, table, slot):
        v = self.ref(table, slot)
        if v is None:
            return None
        n = self.u32(v)
        return self.b[v + 4:v + 4 + n].decode(errors="replace")


def model_info(buf):
    fb = FB(buf)
    root = fb.u32(0)
    codes = []
    for oc in fb.tables(root, 1):
        o = fb.field(oc, 3)
        code = fb.i32(o) if o else None
        if code is None or code == 0:
            o = fb.field(oc, 0)
            code = struct.unpack_from("<b", buf, o)[0] if o else 0
        name = fb.string(oc, 1) if code == 32 else BUILTIN_NAMES.get(code, f"builtin_{code}")
        codes.append(name)
    sg = fb.tables(root, 2)[0]
    ops = []
    for op in fb.tables(sg, 3):
        o = fb.field(op, 0)
        idx = fb.u32(o) if o else 0
        ops.append({"op": codes[idx], "inputs": fb.ints(op, 1), "outputs": fb.ints(op, 2)})
    tensors = [fb.string(t, 3) for t in fb.tables(sg, 0)]
    return fb, sg, ops, tensors


def set_outputs(buf, new_outputs):
    buf = bytearray(buf)
    fb, sg, _, _ = model_info(bytes(buf))
    start, n = fb.vector(sg, 2)
    if len(new_outputs) > n:
        raise SystemExit(f"can only shrink the outputs vector ({n} entries) in place")
    struct.pack_into("<I", buf, start - 4, len(new_outputs))
    for i, t in enumerate(new_outputs):
        struct.pack_into("<i", buf, start + 4 * i, t)
    return bytes(buf)


def inputs_of(buf, op_name):
    """Model bytes whose outputs are the non-constant inputs of the first operator
    named op_name -> (new_bytes, tensor_indices, tensor_names)."""
    _, _, ops, tensors = model_info(buf)
    op = next((o for o in ops if o["op"] == op_name), None)
    if not op:
        raise ValueError(f"no operator {op_name}")
    produced = {t for o in ops for t in o["outputs"]}
    outs = [t for t in op["inputs"] if t in produced]
    return set_outputs(buf, outs), outs, [tensors[t] for t in outs]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("model")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--inputs-of", help="use the non-constant inputs of the first operator with this name as outputs")
    ap.add_argument("--outputs", help="comma-separated tensor indices to use as outputs")
    ap.add_argument("-o", "--out")
    args = ap.parse_args()
    buf = open(args.model, "rb").read()
    fb, sg, ops, tensors = model_info(buf)
    if args.list:
        print("graph outputs:", fb.ints(sg, 2))
        for i, o in enumerate(ops):
            print(f"{i:3d} {o['op']:28s} in {o['inputs']} out {o['outputs']}")
        return 0
    if args.inputs_of:
        try:
            new, outs, _ = inputs_of(buf, args.inputs_of)
        except ValueError as e:
            raise SystemExit(str(e))
    else:
        outs = [int(x) for x in args.outputs.split(",")]
        new = set_outputs(buf, outs)
    open(args.out, "wb").write(new)
    print(f"{args.out}: outputs {outs} ({', '.join(str(tensors[t]) for t in outs)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
