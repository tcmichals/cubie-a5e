#!/usr/bin/env python3
"""Per-NN-op coefficient (LCD) blob size vs raw weight bytes and header bytes.
Usage: python3 -I nb_lcd.py <dir-of-nb_parse.py> FILE.nb"""
import sys
sys.path.insert(0, sys.argv[1])
import nb_parse as P
d = open(sys.argv[2], 'rb').read()
nb = P.parse(d)
for i, op in enumerate(nb['ops']):
    if op['type'] not in (2, 6): continue
    f = P.decode_desc(nb['nn_desc'][op['index']])
    lcd = [p[3] for p in nb['patches'][op['patch_start']:op['patch_start']+op['patch_count']] if p[1] == 0x14 and p[2] == 5]
    kz = f['kernel_z_size']; k = f['kernel_xy_size'] * f['kernel_y_size']; oz = f['out_image_z_size']
    w = k * kz * oz
    if lcd:
        o, s = nb['lcd_table'][lcd[0]]
        print("op%-2d lcd%-2d k%d kz%-4d oz%-4d dw%d pcpm=%d wbytes=%-7d lcd=%-7d (lcd-w)/oz=%.2f  head: %s" % (
            i, lcd[0], f['kernel_xy_size'], kz, oz, f['depthwise'], f['per_channel_post_mul'], w, s, (s - w) / oz,
            d[nb['lcd_off'] + o: nb['lcd_off'] + o + 32].hex()))
    else:
        print("op%-2d no lcd  pcpm=%d" % (i, f['per_channel_post_mul']))
