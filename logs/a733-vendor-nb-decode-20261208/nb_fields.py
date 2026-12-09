#!/usr/bin/env python3
"""Per-NN-op table of the descriptor words Mesa leaves unused/constant.
Usage: python3 -I nb_fields.py <dir-of-nb_parse.py> FILE.nb"""
import sys, struct
sys.path.insert(0, sys.argv[1])
import nb_parse as P
d = open(sys.argv[2], 'rb').read()
nb = P.parse(d)
for i, op in enumerate(nb['ops']):
    if op['type'] not in (2, 6): continue
    raw = nb['nn_desc'][op['index']]
    f = P.decode_desc(raw)
    w = struct.unpack('<48I', raw)
    print("op%-2d t%d k%d %4dx%-4d z%-4d ->%4dx%-4d z%-4d | sl_i %5x sl_o %5x xs_o %4x | u7 %d%d%d%d u8 %x u9 %2x u10 %2x | w23 %08x w24 %08x w25 %08x | f1 %08x f2 %08x f3 %08x f4 %08x f5 %08x f6 %08x f7 %08x f8 %08x | e %s" % (
        i, op['type'], f['kernel_xy_size'], f['in_image_x_size'], f['in_image_y_size'], f['kernel_z_size'],
        f['out_image_x_size'], f['out_image_y_size'], f['out_image_z_size'],
        f['in_image_y_stride'], f['out_image_y_stride'], f['out_image_x_stride'],
        f['unused7_0'], f['unused7_1'], f['unused7_2'], f['unused7_3'], f['unused8'], f['unused9'], f['unused10'],
        w[23], w[24], w[25], *w[26:34], ' '.join('%x' % x for x in w[34:41])))
