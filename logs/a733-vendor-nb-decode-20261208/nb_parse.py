#!/usr/bin/env python3
"""Stdlib-only parser for VeriSilicon NBG (.nb, magic "VPMN") files, format 0x1001e.

Usage:  python3 -I nb_parse.py FILE.nb [--desc] [--raw] [--states] [--patch]

The layout was inferred from the files themselves (offset/size self-consistency)
plus symbol/diagnostic strings of the vendor libNBGlinker.so; VIPLite kernel
source (vip2) does not contain the NBG parser.  Names marked '?' are guesses.

Patch table entry (10 x u32): [kind(0/1), byte offset inside the op's NN descriptor
(or SH state chunk), source, source index (-1 = none), original offset, flag, 0...].
Sources seen: 1 = network input, 2 = network output, 3 = memory pool (DDR
intermediate), 5 = LCD coefficient blob (index into lcd_table), 8 = AXI SRAM,
0 = runtime/misc (meaning unknown), 6 = SH-specific.
"""
import struct
import sys

# --- Mesa etna_nn_params layout (mesa-npu etnaviv_ml_nn.c, ad467a5) -------
MESA_FIELDS = [
    ("layer_type", 1), ("no_z_offset", 1), ("kernel_xy_size", 4), ("kernel_z_size", 14),
    ("kernels_per_core", 7), ("pooling", 2), ("pooling_xy_size", 1), ("prelu", 1), ("nn_layer_flush", 1),
    ("kernel_data_type", 2), ("in_image_data_type", 2), ("out_image_data_type", 2),
    ("in_image_x_size", 13), ("in_image_y_size", 13),
    ("in_image_x_offset", 3), ("in_image_y_offset", 3), ("unused0", 1), ("brick_mode", 1),
    ("brick_distance", 16), ("relu", 1), ("unused1", 1), ("post_multiplier", 1), ("post_shift", 5),
    ("unused2", 3), ("no_flush", 1), ("unused3", 2), ("out_image_x_size", 13), ("out_image_y_size", 13),
    ("out_image_z_size", 14), ("rounding_mode", 2), ("in_image_x_offset_bit_3", 1),
    ("in_image_y_offset_bit_3", 1), ("out_image_tile_x_size", 7), ("out_image_tile_y_size", 7),
    ("kernel_address", 26), ("kernel_z_size2", 6),
    ("in_image_address", 32), ("out_image_address", 32),
    ("image_caching_mode", 2), ("kernel_caching_mode", 2), ("partial_cache_data_unit", 2),
    ("kernel_pattern_msb", 6), ("kernel_y_size", 4), ("out_image_y_stride", 16),
    ("kernel_pattern_low", 32), ("kernel_pattern_high", 32),
    ("kernel_cache_start_address", 32), ("kernel_cache_end_address", 32),
    ("image_cache_start_address", 32), ("image_cache_end_address", 32),
    ("in_image_border_mode", 2), ("in_image_border_const", 16), ("unused4", 1),
    ("kernel_data_type_bit_2", 1), ("in_image_data_type_bit_2", 1), ("out_image_data_type_bit_2", 1),
    ("post_multiplier_1_to_6", 6), ("post_shift_bit_5_6", 2), ("post_shift_bit_7", 1), ("unused5", 1),
    ("in_image_x_stride", 16), ("in_image_y_stride", 16),
    ("out_image_x_stride", 16), ("unused6", 8), ("post_multiplier_7_to_14", 8),
    ("out_image_circular_buf_size", 26), ("per_channel_post_mul", 1), ("unused7_0", 1),
    ("unused7_1", 1), ("unused7_2", 1), ("unused7_3", 2),
    ("out_image_circular_buf_end_addr_plus_1", 26), ("unused8", 6),
    ("in_image_circular_buf_size", 26), ("unused9", 6),
    ("in_image_circular_buf_end_addr_plus_1", 26), ("unused10", 6),
    ("coef_zero_point", 8), ("out_zero_point", 8), ("kernel_direct_stream_from_VIP_sram", 1),
    ("depthwise", 1), ("post_multiplier_15_to_22", 8), ("unused11", 6),
    ("unused12", 32), ("unused13", 4), ("unused14", 28), ("unused15", 4), ("unused16", 28),
] + [("further%d" % i, 32) for i in range(1, 9)] + [("ext_pad[%d]" % i, 32) for i in range(14)]

# Section table at 0x178: (offset, size) pairs.  Index -> name (inferred).
SECTION_NAMES = {
    0: "inputs (0x74/entry)", 1: "outputs (0x74/entry)", 2: "layers (0x4c/entry)",
    3: "operations (0x20/entry)", 4: "tp_op_data? (empty)", 5: "? (empty)",
    6: "nn_op_data (192 B/NN op = descriptor)", 7: "? (empty)", 8: "sh_op_data? (8 B/SH op)",
    9: "patch_table (0x28/entry)", 14: "? (empty)",
    18: "sh instructions? (in LCD area)", 19: "sh uniforms/params? (in LCD area)",
    20: "per-op load-state chunks (in LCD area)", 22: "lcd_table (off,size per coeff blob)",
    23: "lcd (coefficients, states, programs)", 24: "sh program table (off,size) into sec18",
    25: "(off,size) table into sec19?", 26: "op state table (off,size) into sec20",
}
OP_TYPES = {0: "NONE", 1: "SH", 2: "NN", 3: "TP", 4: "SW", 6: "NN+SP"}  # 6 inferred


def u32(d, o):
    return struct.unpack_from("<I", d, o)[0]


def decode_desc(raw):
    bits = int.from_bytes(raw, "little")
    out, pos = {}, 0
    for name, n in MESA_FIELDS:
        out[name] = (bits >> pos) & ((1 << n) - 1)
        pos += n
    assert pos == 192 * 8, pos
    return out


def post_scale(f):
    """Reconstruct the float post scale the way Mesa encodes it for HW_V83 (FP)."""
    mant = (f["post_multiplier"] | f["post_multiplier_1_to_6"] << 1 |
            f["post_multiplier_7_to_14"] << 7 | f["post_multiplier_15_to_22"] << 15)
    exp = f["post_shift"] | f["post_shift_bit_5_6"] << 5 | f["post_shift_bit_7"] << 7
    v = (exp << 23) | mant
    return struct.unpack("<f", struct.pack("<I", v))[0], exp, mant


def parse(d):
    nb = {}
    assert d[:4] == b"VPMN", "not an NBG"
    nb["version"] = u32(d, 4)
    nb["hw_target?"] = u32(d, 8)
    nb["name"] = d[12:76].split(b"\0")[0].decode()
    nb["hdr_words"] = [u32(d, o) for o in range(0x48, 0x70, 4)]
    nb["n_layers"], nb["n_ops"], nb["n_in"], nb["n_out"] = (u32(d, 0x4c + 4 * i) for i in range(4))
    nb["memory_pool_size?"] = u32(d, 0x15c)
    nb["mem_pool_align?"] = u32(d, 0x160)
    nb["axi_sram_size?"] = u32(d, 0x174)
    secs = []
    o = 0x178
    while o < u32(d, 0x178):  # table runs until the first section (inputs)
        secs.append((u32(d, o), u32(d, o + 4)))
        o += 8
    nb["sections"] = secs

    def io(off, n):
        r = []
        for i in range(n):
            b = off + i * 0x74
            r.append(dict(ndim=u32(d, b), dims=[u32(d, b + 4 + 4 * k) for k in range(6)],
                          fmt=u32(d, b + 0x1c), words=[u32(d, b + 0x20 + 4 * k) for k in range(3)],
                          scale=struct.unpack_from("<f", d, b + 0x2c)[0],
                          name=d[b + 0x34:b + 0x74].split(b"\0")[0].decode()))
        return r
    nb["inputs"] = io(secs[0][0], nb["n_in"])
    nb["outputs"] = io(secs[1][0], nb["n_out"])
    nb["layers"] = []
    for i in range(nb["n_layers"]):
        b = secs[2][0] + i * 0x4c
        nb["layers"].append(dict(name=d[b:b + 64].split(b"\0")[0].decode(), id=u32(d, b + 64),
                                 n_ops=u32(d, b + 68), uid=u32(d, b + 72)))
    nb["ops"] = []
    for i in range(nb["n_ops"]):
        w = struct.unpack_from("<8I", d, secs[3][0] + i * 32)
        nb["ops"].append(dict(type=w[0], index=w[1], layer=w[2], abs_id=w[3], patch_start=w[4],
                              patch_count=w[5], w6=w[6], w7=w[7]))
    nb["patches"] = [struct.unpack_from("<10I", d, secs[9][0] + i * 40)
                     for i in range(secs[9][1] // 40)]
    nb["nn_desc"] = [d[secs[6][0] + i * 192: secs[6][0] + (i + 1) * 192]
                     for i in range(secs[6][1] // 192)]
    nb["lcd_off"] = secs[23][0]
    nb["lcd_table"] = [struct.unpack_from("<2I", d, secs[22][0] + 8 * i) for i in range(secs[22][1] // 8)]
    nb["op_states_tab"] = [struct.unpack_from("<2I", d, secs[26][0] + 8 * i) for i in range(secs[26][1] // 8)]
    nb["op_states_base"] = secs[20][0]
    return nb


def states(d, nb, op):
    """Decode the op's load-state chunk (FE LOAD_STATE opcode 1)."""
    off, sz = nb["op_states_tab"][op]
    words = struct.unpack_from("<%dI" % (sz // 4), d, nb["op_states_base"] + off)
    res, i = [], 0
    while i < len(words):
        c = words[i]
        if c >> 27 == 1:
            cnt = (c >> 16) & 0x3ff or 0x400
            addr = (c & 0xffff) * 4
            res.append((addr, list(words[i + 1:i + 1 + cnt])))
            i += 1 + cnt
            i += (i & 1)  # 64-bit alignment
        else:
            res.append(("cmd", [c]))
            i += 1
    return res


def main():
    a = sys.argv[1:]
    path = a[0]
    d = open(path, "rb").read()
    nb = parse(d)
    print("file %s  size %d" % (path, len(d)))
    print("version 0x%08x hw_target? 0x%08x name %r" % (nb["version"], nb["hw_target?"], nb["name"]))
    print("layers %d ops %d inputs %d outputs %d  hdr[0x48..] %s" % (
        nb["n_layers"], nb["n_ops"], nb["n_in"], nb["n_out"], [hex(x) for x in nb["hdr_words"]]))
    print("memory_pool? 0x%x axi_sram? 0x%x" % (nb["memory_pool_size?"], nb["axi_sram_size?"]))
    print("\n== sections (offset,size) at 0x178 ==")
    for i, (o, s) in enumerate(nb["sections"]):
        print("  %2d 0x%08x 0x%08x %s" % (i, o, s, SECTION_NAMES.get(i, "")))
    for k in ("inputs", "outputs"):
        for t in nb[k]:
            print("%s: %s" % (k, t))
    print("\n== operations ==")
    count = {}
    for i, op in enumerate(nb["ops"]):
        L = nb["layers"][op["layer"]] if op["layer"] < nb["n_layers"] else {"name": "-", "uid": -1}
        tn = OP_TYPES.get(op["type"], str(op["type"]))
        count[tn] = count.get(tn, 0) + 1
        line = "op%-3d %-6s idx=%-3d layer=%-3d uid=%-5d patches=%d+%d %s" % (
            i, tn, op["index"], op["layer"], L["uid"], op["patch_start"], op["patch_count"], L["name"])
        if op["type"] in (2, 6):
            f = decode_desc(nb["nn_desc"][op["index"]])
            sc, e, m = post_scale(f)
            line += ("\n        in %dx%dx%d k=%dx%d out %dx%dx%d pool=%d/%d relu=%d dw=%d"
                     " kpc=%d off=(%d,%d) coefzp=%d outzp=%d borderc=%d scale~%.6g ext0=%08x" % (
                         f["in_image_x_size"], f["in_image_y_size"], f["kernel_z_size"],
                         f["kernel_xy_size"], f["kernel_y_size"],
                         f["out_image_x_size"], f["out_image_y_size"], f["out_image_z_size"],
                         f["pooling"], f["pooling_xy_size"], f["relu"], f["depthwise"],
                         f["kernels_per_core"],
                         f["in_image_x_offset"] | f["in_image_x_offset_bit_3"] << 3,
                         f["in_image_y_offset"] | f["in_image_y_offset_bit_3"] << 3,
                         f["coef_zero_point"], f["out_zero_point"], f["in_image_border_const"],
                         sc, f["ext_pad[0]"]))
        print(line)
        if "--patch" in a:
            for p in nb["patches"][op["patch_start"]:op["patch_start"] + op["patch_count"]]:
                print("        patch type=%d off=0x%x src=%d idx=%d orig=0x%x %s" % (
                    p[0], p[1], p[2], p[3] if p[3] != 0xffffffff else -1, p[4], list(p[5:])))
        if "--states" in a:
            for addr, vals in states(d, nb, i):
                if addr == "cmd":
                    print("        cmd %08x" % vals[0])
                else:
                    print("        state 0x%05x = %s" % (addr, " ".join("%08x" % v for v in vals)))
        if "--raw" in a and op["type"] in (2, 6):
            raw = struct.unpack("<48I", nb["nn_desc"][op["index"]])
            for r in range(0, 48, 8):
                print("        w%02d: %s" % (r, " ".join("%08x" % x for x in raw[r:r + 8])))
        if "--desc" in a and op["type"] in (2, 6):
            f = decode_desc(nb["nn_desc"][op["index"]])
            print("        " + " ".join("%s=%#x" % (k, v) for k, v in f.items() if v))
    print("\nop type counts:", count)
    print("lcd_table entries:", len(nb["lcd_table"]), " lcd @0x%x" % nb["lcd_off"])


if __name__ == "__main__":
    main()
