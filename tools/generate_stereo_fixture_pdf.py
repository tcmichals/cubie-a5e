#!/usr/bin/env python3
"""
Generate a fabrication-ready, 1:1 scale engineering drawing PDF for the
Radxa Cubie A7Z v2 Indoor Stereo Camera Test Fixture (2x Radxa Camera 13M 214).

Output:
    docs/hardware/cubie_a7z_v2_stereo_fixture_drawing.pdf

Coordinate System (Fixture Local, mm):
    X : Left (-) to Right (+), centered at X = 0 (optical symmetry plane)
    Y : Bottom (0) to Top (+36.0) along front vertical faceplate
    Z : Front face (0) to Rear (+56.0) along horizontal carrier plate

Usage:
    python3 tools/generate_stereo_fixture_pdf.py
"""

import math
import os
import sys
import cairo

# Page geometry: ISO A4 Landscape (297 x 210 mm), 1 mm = 72 / 25.4 pt
MM_TO_PT = 72.0 / 25.4
PAGE_W_MM = 297.0
PAGE_H_MM = 210.0

# Color palette (clean engineering drawing, B&W-print safe)
C_BLACK = (0.08, 0.08, 0.10)
C_DARK = (0.18, 0.20, 0.24)
C_DIM = (0.08, 0.28, 0.52)       # Engineering blue for dimensions
C_CENTER = (0.55, 0.15, 0.15)    # Muted crimson for centerlines / optical axis
C_REF = (0.10, 0.45, 0.42)       # Teal for reference hardware (A7Z, IMX214, HS)
C_FPC = (0.72, 0.38, 0.05)       # Amber/copper for MIPI CSI-2 FPC routing
C_GRID = (0.72, 0.75, 0.78)
C_FILL_PLATE = (0.94, 0.95, 0.96)
C_FILL_GUSSET = (0.88, 0.90, 0.92)
C_FILL_PCB = (0.90, 0.96, 0.95)
C_FILL_FPC = (0.99, 0.94, 0.86)
C_FILL_TITLE = (0.95, 0.96, 0.98)
C_WHITE = (1.0, 1.0, 1.0)

FONT_SANS = "Liberation Sans"
FONT_MONO = "Liberation Mono"

# Key fixture dimensions (all in mm)
PLATE_T = 3.0            # Wall thickness (3.0 mm PETG/CF-PLA; 2.0 mm Al/FR4 alt)
FRONT_W = 110.0          # Front stereo faceplate width
FRONT_H = 36.0           # Front stereo faceplate height
BASE_W = 86.0            # Horizontal carrier plate width
BASE_D = 56.0            # Overall depth (Z = 0..56)

BASELINE = 70.0          # Optical baseline (CSI-L at -35, CSI-R at +35)
OPT_Y = 19.0             # Optical axis height above bottom face (Y = 0)
CAM_W = 25.0             # Radxa Camera 13M 214 PCB width
CAM_H = 24.0             # Radxa Camera 13M 214 PCB height
CAM_HOLE_X = 21.0        # M2.0 hole pattern width
CAM_HOLE_Y = 12.5        # M2.0 hole pattern height
CAM_HOLE_D = 2.2         # M2.0 thru hole dia
LENS_D = 10.5            # Lens barrel clearance aperture dia
CAM_STANDOFF = 4.0       # M2 brass standoff length on front face

SLOT_X = 18.0            # FPC slot center X (+/-18.0 mm)
SLOT_W = 4.0             # FPC slot width
SLOT_H = 16.0            # FPC slot height (rounded ends R2.0)

A7Z_W = 65.0             # Cubie A7Z v2 PCB width
A7Z_D = 30.0             # Cubie A7Z v2 PCB depth
A7Z_Z_CTR = 34.0         # Center Z of A7Z v2 (and quad/tripod patterns)
A7Z_HOLE_X = 58.0        # M2.5 pattern width (3.5 mm inset)
A7Z_HOLE_Z = 23.0        # M2.5 pattern depth (3.5 mm inset)
A7Z_HOLE_D = 2.7         # M2.5 thru hole dia
A7Z_STANDOFF = 8.0       # M2.5 standoff height (under-board FPC clearance)
A7Z_PCB_T = 1.6          # A7Z v2 PCB thickness
HS_FAN_H = 17.0          # 10 mm heatsink + optional 7 mm 30x30 fan envelope

QUAD_30_P = 30.5         # Standard FC / quad frame M3 pattern
QUAD_20_P = 20.0         # Micro FC M2/M3 pattern
QUAD_HOLE_D = 3.2        # M3 thru hole dia
TRIPOD_D = 6.5           # 1/4"-20 tripod / handheld grip thru hole

GUSSET_T = 3.0           # Side stiffening rib thickness
GUSSET_D = 19.0          # Rib depth behind faceplate (Z = 3..22, clears MicroSD/USB-C)
GUSSET_H = 29.0          # Rib height above base plate (Y = 3..32)


def set_color(ctx, col, alpha=1.0):
    ctx.set_source_rgba(col[0], col[1], col[2], alpha)


def draw_text(ctx, x, y, text, size=2.4, bold=False, color=C_BLACK,
              align="left", valign="baseline", font=FONT_SANS, angle=0.0):
    ctx.save()
    set_color(ctx, color)
    weight = cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL
    ctx.select_font_face(font, cairo.FONT_SLANT_NORMAL, weight)
    ctx.set_font_size(size)
    ext = ctx.text_extents(text)
    dx = 0.0
    if align == "center":
        dx = -(ext.x_bearing + ext.width / 2.0)
    elif align == "right":
        dx = -(ext.x_bearing + ext.width)
    dy = 0.0
    if valign == "middle":
        dy = -(ext.y_bearing + ext.height / 2.0)
    elif valign == "top":
        dy = -ext.y_bearing
    ctx.translate(x, y)
    if angle != 0.0:
        ctx.rotate(math.radians(angle))
    ctx.move_to(dx, dy)
    ctx.show_text(text)
    ctx.restore()


def draw_rounded_rect(ctx, x, y, w, h, r):
    r = min(r, w / 2.0, h / 2.0)
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    ctx.close_path()


def draw_slot(ctx, cx, cy, w, h):
    r = min(w, h) / 2.0
    draw_rounded_rect(ctx, cx - w / 2.0, cy - h / 2.0, w, h, r)


def draw_centermark(ctx, cx, cy, r, ext=1.6, lw=0.14):
    ctx.save()
    set_color(ctx, C_CENTER)
    ctx.set_line_width(lw)
    ctx.set_dash([])
    span = r + ext
    ctx.move_to(cx - span, cy)
    ctx.line_to(cx + span, cy)
    ctx.move_to(cx, cy - span)
    ctx.line_to(cx, cy + span)
    ctx.stroke()
    ctx.restore()


def draw_centerline(ctx, x1, y1, x2, y2, lw=0.16, color=C_CENTER):
    ctx.save()
    set_color(ctx, color)
    ctx.set_line_width(lw)
    ctx.set_dash([5.0, 1.4, 1.2, 1.4])
    ctx.move_to(x1, y1)
    ctx.line_to(x2, y2)
    ctx.stroke()
    ctx.restore()


def draw_hole(ctx, cx, cy, dia, centermark=True, lw=0.28, color=C_BLACK, fill=C_WHITE):
    r = dia / 2.0
    ctx.save()
    ctx.new_path()
    ctx.arc(cx, cy, r, 0, 2 * math.pi)
    if fill is not None:
        set_color(ctx, fill)
        ctx.fill_preserve()
    set_color(ctx, color)
    ctx.set_line_width(lw)
    ctx.stroke()
    ctx.restore()
    if centermark:
        draw_centermark(ctx, cx, cy, r, ext=max(1.2, r * 0.6))


def draw_arrowhead(ctx, x, y, angle_rad, length=2.0, half_w=0.48, color=C_DIM):
    ctx.save()
    set_color(ctx, color)
    ctx.translate(x, y)
    ctx.rotate(angle_rad)
    ctx.move_to(0, 0)
    ctx.line_to(-length, -half_w)
    ctx.line_to(-length, half_w)
    ctx.close_path()
    ctx.fill()
    ctx.restore()


def dim_h(ctx, x1, x2, y_dim, y_ref1, y_ref2=None, text=None, text_offset=-1.0,
          text_x=None, size=2.1, outside=False, color=C_DIM):
    """Horizontal engineering dimension line with extension lines & arrowheads."""
    if y_ref2 is None:
        y_ref2 = y_ref1
    if x1 > x2:
        x1, x2 = x2, x1
        y_ref1, y_ref2 = y_ref2, y_ref1
    if text is None:
        text = f"{x2 - x1:.1f}"

    ctx.save()
    set_color(ctx, color)
    ctx.set_line_width(0.16)
    gap = 1.2
    overshoot = 1.4

    # Extension lines
    for x, yr in ((x1, y_ref1), (x2, y_ref2)):
        sgn = 1.0 if y_dim > yr else -1.0
        if abs(y_dim - yr) > gap + 0.5:
            ctx.move_to(x, yr + sgn * gap)
            ctx.line_to(x, y_dim + sgn * overshoot)
    ctx.stroke()

    span = x2 - x1
    if outside or span < 7.0:
        # Outside arrows
        ctx.move_to(x1 - 4.5, y_dim)
        ctx.line_to(x2 + 4.5, y_dim)
        ctx.stroke()
        draw_arrowhead(ctx, x1, y_dim, 0.0, color=color)
        draw_arrowhead(ctx, x2, y_dim, math.pi, color=color)
    else:
        ctx.move_to(x1, y_dim)
        ctx.line_to(x2, y_dim)
        ctx.stroke()
        draw_arrowhead(ctx, x1, y_dim, math.pi, color=color)
        draw_arrowhead(ctx, x2, y_dim, 0.0, color=color)

    tx = text_x if text_x is not None else (x1 + x2) / 2.0
    ty = y_dim + text_offset
    # White halo behind text if crossing anything
    ctx.select_font_face(FONT_SANS, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(size)
    ext = ctx.text_extents(text)
    pad = 0.5
    set_color(ctx, C_WHITE, 0.92)
    ctx.rectangle(tx - ext.width / 2.0 - pad, ty - ext.height - pad / 2.0,
                  ext.width + 2 * pad, ext.height + pad)
    ctx.fill()
    draw_text(ctx, tx, ty, text, size=size, color=color, align="center")
    ctx.restore()


def dim_v(ctx, y1, y2, x_dim, x_ref1, x_ref2=None, text=None, text_offset=-1.2,
          text_y=None, size=2.1, outside=False, color=C_DIM, horizontal_text=False):
    """Vertical engineering dimension line with extension lines & arrowheads."""
    if x_ref2 is None:
        x_ref2 = x_ref1
    if y1 > y2:
        y1, y2 = y2, y1
        x_ref1, x_ref2 = x_ref2, x_ref1
    if text is None:
        text = f"{y2 - y1:.1f}"

    ctx.save()
    set_color(ctx, color)
    ctx.set_line_width(0.16)
    gap = 1.2
    overshoot = 1.4

    for y, xr in ((y1, x_ref1), (y2, x_ref2)):
        sgn = 1.0 if x_dim > xr else -1.0
        if abs(x_dim - xr) > gap + 0.5:
            ctx.move_to(xr + sgn * gap, y)
            ctx.line_to(x_dim + sgn * overshoot, y)
    ctx.stroke()

    span = y2 - y1
    if outside or span < 6.5:
        ctx.move_to(x_dim, y1 - 4.0)
        ctx.line_to(x_dim, y2 + 4.0)
        ctx.stroke()
        draw_arrowhead(ctx, x_dim, y1, math.pi / 2.0, color=color)
        draw_arrowhead(ctx, x_dim, y2, -math.pi / 2.0, color=color)
    else:
        ctx.move_to(x_dim, y1)
        ctx.line_to(x_dim, y2)
        ctx.stroke()
        draw_arrowhead(ctx, x_dim, y1, -math.pi / 2.0, color=color)
        draw_arrowhead(ctx, x_dim, y2, math.pi / 2.0, color=color)

    ty = text_y if text_y is not None else (y1 + y2) / 2.0
    if horizontal_text:
        align = "left" if text_offset > 0 else "right"
        draw_text(ctx, x_dim + text_offset, ty, text, size=size, color=color,
                  align=align, valign="middle")
    else:
        draw_text(ctx, x_dim + text_offset, ty, text, size=size, color=color,
                  align="center", valign="baseline", angle=-90.0)
    ctx.restore()


def draw_leader(ctx, x_tip, y_tip, x_knee, y_knee, x_end, lines,
                size=1.95, color=C_DIM, dot=False):
    """Leader arrow + landing line + stacked text lines."""
    ctx.save()
    set_color(ctx, color)
    ctx.set_line_width(0.16)
    ctx.move_to(x_tip, y_tip)
    ctx.line_to(x_knee, y_knee)
    ctx.line_to(x_end, y_knee)
    ctx.stroke()
    if dot:
        ctx.arc(x_tip, y_tip, 0.45, 0, 2 * math.pi)
        ctx.fill()
    else:
        ang = math.atan2(y_tip - y_knee, x_tip - x_knee)
        draw_arrowhead(ctx, x_tip, y_tip, ang, length=1.8, half_w=0.42, color=color)

    align = "left" if x_end >= x_knee else "right"
    tx = x_end + (1.0 if align == "left" else -1.0)
    lh = size * 1.28
    y0 = y_knee - (len(lines) - 1) * lh / 2.0
    for i, ln in enumerate(lines):
        draw_text(ctx, tx, y0 + i * lh, ln, size=size, color=color,
                  align=align, valign="middle", bold=(i == 0 and len(lines) > 1))
    ctx.restore()


def draw_hatching(ctx, x, y, w, h, spacing=1.6, color=(0.55, 0.58, 0.62)):
    """45-degree section hatching clipped to a rectangle."""
    ctx.save()
    ctx.rectangle(x, y, w, h)
    ctx.clip()
    set_color(ctx, color)
    ctx.set_line_width(0.12)
    diag = w + h
    d = -h
    while d < diag:
        ctx.move_to(x + d, y + h)
        ctx.line_to(x + d + h, y)
        d += spacing
    ctx.stroke()
    ctx.restore()


def draw_sheet_border(ctx):
    """Standard ISO A4 Landscape engineering border with zone markers."""
    m_out = 6.0
    m_in = 10.0

    # Outer thin border
    ctx.save()
    set_color(ctx, C_DARK)
    ctx.set_line_width(0.22)
    ctx.rectangle(m_out, m_out, PAGE_W_MM - 2 * m_out, PAGE_H_MM - 2 * m_out)
    ctx.stroke()

    # Inner thick border
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.50)
    ctx.rectangle(m_in, m_in, PAGE_W_MM - 2 * m_in, PAGE_H_MM - 2 * m_in)
    ctx.stroke()

    # Zone ticks & labels: 6 columns (1..6), 4 rows (A..D)
    cols = 6
    rows = 4
    inner_w = PAGE_W_MM - 2 * m_in
    inner_h = PAGE_H_MM - 2 * m_in
    set_color(ctx, C_DARK)
    ctx.set_line_width(0.18)
    for i in range(1, cols):
        x = m_in + i * inner_w / cols
        ctx.move_to(x, m_out)
        ctx.line_to(x, m_in)
        ctx.move_to(x, PAGE_H_MM - m_in)
        ctx.line_to(x, PAGE_H_MM - m_out)
    for j in range(1, rows):
        y = m_in + j * inner_h / rows
        ctx.move_to(m_out, y)
        ctx.line_to(m_in, y)
        ctx.move_to(PAGE_W_MM - m_in, y)
        ctx.line_to(PAGE_W_MM - m_out, y)
    ctx.stroke()

    for i in range(cols):
        cx = m_in + (i + 0.5) * inner_w / cols
        lbl = str(i + 1)
        draw_text(ctx, cx, (m_out + m_in) / 2.0, lbl, size=2.1, color=C_DARK,
                  align="center", valign="middle")
        draw_text(ctx, cx, PAGE_H_MM - (m_out + m_in) / 2.0, lbl, size=2.1,
                  color=C_DARK, align="center", valign="middle")
    for j, lbl in enumerate(["A", "B", "C", "D"]):
        cy = m_in + (j + 0.5) * inner_h / rows
        draw_text(ctx, (m_out + m_in) / 2.0, cy, lbl, size=2.1, color=C_DARK,
                  align="center", valign="middle")
        draw_text(ctx, PAGE_W_MM - (m_out + m_in) / 2.0, cy, lbl, size=2.1,
                  color=C_DARK, align="center", valign="middle")

    # Subtle column divider separating orthographic views (left) from side/BOM/title (right)
    ctx.restore()


def draw_top_plan_view(ctx, ox, oy_front):
    """
    Top Plan View (Scale 1:1).
    ox       : Page X of fixture symmetry axis (X = 0)
    oy_front : Page Y of front face (Z = 0). Rear (+Z) extends UPWARD (oy_front - Z)
               for exact Third-Angle Projection above Front Elevation.
    """
    def px(x): return ox + x
    def py(z): return oy_front - z

    # --- 1. Outer T-shaped fixture footprint (Front faceplate 110x3 + Base 86x53) ---
    ctx.save()
    # Base plate fill (Z = 3..56, X = -43..+43)
    draw_rounded_rect(ctx, px(-BASE_W / 2), py(BASE_D), BASE_W, BASE_D - PLATE_T + 2.0, 3.0)
    set_color(ctx, C_FILL_PLATE)
    ctx.fill()

    # Exact outline path: front bar (-55..+55, Z=0..3) stepped to base (-43..+43, Z=3..56)
    ctx.new_path()
    ctx.move_to(px(-FRONT_W / 2), py(0))
    ctx.line_to(px(FRONT_W / 2), py(0))
    ctx.line_to(px(FRONT_W / 2), py(PLATE_T))
    ctx.line_to(px(BASE_W / 2), py(PLATE_T))
    ctx.line_to(px(BASE_W / 2), py(BASE_D - 3.0))
    ctx.arc_negative(px(BASE_W / 2 - 3.0), py(BASE_D - 3.0), 3.0, 0, -math.pi / 2)
    ctx.line_to(px(-BASE_W / 2 + 3.0), py(BASE_D))
    ctx.arc_negative(px(-BASE_W / 2 + 3.0), py(BASE_D - 3.0), 3.0, -math.pi / 2, -math.pi)
    ctx.line_to(px(-BASE_W / 2), py(PLATE_T))
    ctx.line_to(px(-FRONT_W / 2), py(PLATE_T))
    ctx.close_path()
    set_color(ctx, C_FILL_PLATE)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.42)
    ctx.stroke()

    # Front faceplate inner edge line (Z = 3.0 across base width)
    ctx.move_to(px(-BASE_W / 2), py(PLATE_T))
    ctx.line_to(px(BASE_W / 2), py(PLATE_T))
    ctx.set_line_width(0.32)
    ctx.stroke()

    # Side stiffening gussets (X = -43..-40 and +40..+43, Z = 3..22)
    for sx in (-BASE_W / 2, BASE_W / 2 - GUSSET_T):
        ctx.rectangle(px(sx), py(PLATE_T + GUSSET_D), GUSSET_T, GUSSET_D)
        set_color(ctx, C_FILL_GUSSET)
        ctx.fill_preserve()
        set_color(ctx, C_BLACK)
        ctx.set_line_width(0.28)
        ctx.stroke()

    # FPC slots through front faceplate (Z = 0..3, X = +/-18, width 4 mm) — hidden/cut lines
    for sgn in (-1, 1):
        xc = sgn * SLOT_X
        ctx.rectangle(px(xc - SLOT_W / 2), py(PLATE_T), SLOT_W, PLATE_T)
        set_color(ctx, C_WHITE)
        ctx.fill_preserve()
        set_color(ctx, C_BLACK)
        ctx.set_line_width(0.22)
        ctx.set_dash([1.2, 0.8])
        ctx.stroke()
        ctx.set_dash([])
    ctx.restore()

    # --- 2. Reference Camera Modules on front face (Z = -4..-5.6, lens to -13.6) ---
    ctx.save()
    for sgn, lbl in ((-1, "CSI-L"), (1, "CSI-R")):
        xc = sgn * (BASELINE / 2.0)
        # Standoffs (4 mm) + PCB (1.6 mm) in dashed reference teal
        ctx.set_dash([1.8, 1.0])
        set_color(ctx, C_REF)
        ctx.set_line_width(0.22)
        ctx.rectangle(px(xc - CAM_W / 2), py(-CAM_STANDOFF), CAM_W, 1.6)
        ctx.stroke()
        # Lens barrel outline (Ø10.5 x 8 mm)
        ctx.rectangle(px(xc - LENS_D / 2), py(-CAM_STANDOFF - 1.6), LENS_D, 6.5)
        ctx.stroke()
        ctx.set_dash([])
        # Optical axis centerline
        draw_centerline(ctx, px(xc), py(5.0), px(xc), py(-13.5), lw=0.16)
    ctx.restore()

    # --- 3. Reference Cubie A7Z v2 PCB (65 x 30 mm) + Heatsink/Fan (30 x 30 mm) ---
    ctx.save()
    a7z_z0 = A7Z_Z_CTR - A7Z_D / 2.0   # 19.0
    a7z_z1 = A7Z_Z_CTR + A7Z_D / 2.0   # 49.0
    draw_rounded_rect(ctx, px(-A7Z_W / 2), py(a7z_z1), A7Z_W, A7Z_D, 2.5)
    set_color(ctx, C_FILL_PCB, 0.42)
    ctx.fill_preserve()
    set_color(ctx, C_REF)
    ctx.set_line_width(0.26)
    ctx.set_dash([2.5, 1.2])
    ctx.stroke()

    # 30x30 mm Heatsink + Fan keepout envelope (centered slightly left/center of A7Z)
    hs_w, hs_d = 30.0, 22.0
    ctx.rectangle(px(-hs_w / 2), py(A7Z_Z_CTR + hs_d / 2), hs_w, hs_d)
    set_color(ctx, C_REF, 0.75)
    ctx.set_line_width(0.18)
    ctx.set_dash([1.2, 1.0])
    ctx.stroke()

    # 40-pin GPIO header reference strip along rear edge of A7Z (51 x 5 mm)
    ctx.rectangle(px(-25.5), py(a7z_z1 - 0.8), 51.0, 5.0)
    set_color(ctx, C_REF, 0.55)
    ctx.set_line_width(0.16)
    ctx.set_dash([1.0, 0.8])
    ctx.stroke()
    ctx.set_dash([])

    # Port access annotations around A7Z v2
    draw_text(ctx, px(0), py(a7z_z1 - 2.6), "40-PIN GPIO (CLEAR)",
              size=1.50, color=C_REF, align="center", valign="middle")
    draw_text(ctx, px(0), py(A7Z_Z_CTR - 6.0), "A7Z v2 (65×30 REF)",
              size=1.55, color=C_REF, align="center", valign="middle", bold=True)
    draw_text(ctx, px(0), py(A7Z_Z_CTR + 5.8), "HEATSINK / FAN ZONE",
              size=1.45, color=C_REF, align="center", valign="middle")

    # Left-edge MicroSD & Right-edge USB-C access markers
    draw_text(ctx, px(-A7Z_W / 2 - 2.8), py(A7Z_Z_CTR), "µSD",
              size=1.65, color=C_REF, align="right", valign="middle", bold=True)
    draw_text(ctx, px(A7Z_W / 2 + 2.2), py(A7Z_Z_CTR + 5.0), "USB-C",
              size=1.55, color=C_REF, align="left", valign="middle", bold=True)
    draw_text(ctx, px(A7Z_W / 2 + 2.2), py(A7Z_Z_CTR - 5.0), "OTG",
              size=1.55, color=C_REF, align="left", valign="middle", bold=True)
    ctx.restore()

    # --- 4. Dual MIPI CSI-2 FPC routing paths (gentle curves from slots to A7Z backside) ---
    ctx.save()
    for sgn, lbl in ((-1, "FPC-L"), (1, "FPC-R")):
        x_slot = sgn * SLOT_X
        x_conn = sgn * 14.0
        z_conn = a7z_z0 + 4.5
        ctx.new_path()
        ctx.move_to(px(x_slot), py(0.0))
        ctx.curve_to(px(x_slot), py(10.0), px(x_conn), py(12.0), px(x_conn), py(z_conn))
        set_color(ctx, C_FPC, 0.35)
        ctx.set_line_width(4.5)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.stroke()

        ctx.move_to(px(x_slot), py(0.0))
        ctx.curve_to(px(x_slot), py(10.0), px(x_conn), py(12.0), px(x_conn), py(z_conn))
        set_color(ctx, C_FPC, 0.90)
        ctx.set_line_width(0.22)
        ctx.set_dash([1.5, 1.0])
        ctx.stroke()
        ctx.set_dash([])
    draw_text(ctx, px(0), py(12.2), "16 mm FPC BAY",
              size=1.55, color=C_FPC, align="center", valign="middle", bold=True)
    draw_text(ctx, px(0), py(9.2), "2× 4-LANE CSI-2",
              size=1.45, color=C_FPC, align="center", valign="middle")
    ctx.restore()

    # --- 5. Mounting Holes on Base Plate ---
    # 5a. 4x A7Z v2 M2.5 mounting holes (58.0 x 23.0)
    for sx in (-1, 1):
        for sz in (-1, 1):
            draw_hole(ctx, px(sx * A7Z_HOLE_X / 2), py(A7Z_Z_CTR + sz * A7Z_HOLE_Z / 2),
                      A7Z_HOLE_D, centermark=True)

    # 5b. 4x Quad-Frame 30.5 x 30.5 M3 mounting holes
    for sx in (-1, 1):
        for sz in (-1, 1):
            draw_hole(ctx, px(sx * QUAD_30_P / 2), py(A7Z_Z_CTR + sz * QUAD_30_P / 2),
                      QUAD_HOLE_D, centermark=True)

    # 5c. 4x Micro-Quad 20.0 x 20.0 M2/M3 mounting holes
    for sx in (-1, 1):
        for sz in (-1, 1):
            draw_hole(ctx, px(sx * QUAD_20_P / 2), py(A7Z_Z_CTR + sz * QUAD_20_P / 2),
                      QUAD_HOLE_D, centermark=True)

    # 5d. Center 1/4"-20 tripod / handheld grip hole (Ø6.5 THRU)
    draw_hole(ctx, px(0), py(A7Z_Z_CTR), TRIPOD_D, centermark=True)

    # Symmetry centerlines
    draw_centerline(ctx, px(0), py(-2.0), px(0), py(BASE_D + 3.0), lw=0.16)
    draw_centerline(ctx, px(-BASE_W / 2 - 3.0), py(A7Z_Z_CTR),
                    px(BASE_W / 2 + 3.0), py(A7Z_Z_CTR), lw=0.14)

    # --- 6. Dimensions for Top Plan View ---
    # Top (above rear edge Z = 56)
    dim_h(ctx, px(-BASE_W / 2), px(BASE_W / 2), py(BASE_D) - 5.0,
          py(BASE_D), text="86.0", size=2.0)
    dim_h(ctx, px(-FRONT_W / 2), px(FRONT_W / 2), py(BASE_D) - 10.5,
          py(PLATE_T), text="110.0", size=2.05)

    # Left side vertical dimensions (overall depth 56.0, center Z=34.0)
    dim_v(ctx, py(BASE_D), py(0), px(-FRONT_W / 2) - 9.5,
          px(-BASE_W / 2), px(-FRONT_W / 2), text="56.0", size=2.05)
    dim_v(ctx, py(A7Z_Z_CTR), py(0), px(-FRONT_W / 2) - 4.0,
          px(-BASE_W / 2), px(-FRONT_W / 2), text="34.0", size=1.95)

    # Right side vertical dimensions (30.5, 23.0, 20.0 hole pitches)
    dim_v(ctx, py(A7Z_Z_CTR + QUAD_30_P / 2), py(A7Z_Z_CTR - QUAD_30_P / 2),
          px(FRONT_W / 2) + 9.5, px(QUAD_30_P / 2), text="30.5", size=1.95)
    dim_v(ctx, py(A7Z_Z_CTR + A7Z_HOLE_Z / 2), py(A7Z_Z_CTR - A7Z_HOLE_Z / 2),
          px(FRONT_W / 2) + 3.8, px(A7Z_HOLE_X / 2), text="23.0", size=1.95)

    # Bottom horizontal dimensions (58.0 A7Z, 30.5 FC, 20.0 Micro FC)
    dim_h(ctx, px(-QUAD_20_P / 2), px(QUAD_20_P / 2), py(0) + 5.5,
          py(A7Z_Z_CTR - QUAD_20_P / 2), text="20.0", size=1.9)
    dim_h(ctx, px(-QUAD_30_P / 2), px(QUAD_30_P / 2), py(0) + 10.5,
          py(A7Z_Z_CTR - QUAD_30_P / 2), text="30.5", size=1.9)
    dim_h(ctx, px(-A7Z_HOLE_X / 2), px(A7Z_HOLE_X / 2), py(0) + 16.5,
          py(A7Z_Z_CTR - A7Z_HOLE_Z / 2), text="58.0 (A7Z M2.5)", size=1.95)

    # Hole callout leaders (cleanly stacked on the right open margin, zero crossings)
    draw_leader(ctx, px(QUAD_30_P / 2) + 1.2, py(A7Z_Z_CTR + QUAD_30_P / 2) - 1.0,
                px(FRONT_W / 2 + 12.5), py(BASE_D) + 1.5, px(FRONT_W / 2 + 15.0),
                ["8× Ø3.2 THRU (M3)", "30.5 & 20.0 FC"], size=1.60)
    draw_leader(ctx, px(A7Z_HOLE_X / 2) + 1.1, py(A7Z_Z_CTR - A7Z_HOLE_Z / 2) + 0.8,
                px(FRONT_W / 2 + 12.5), py(19.0), px(FRONT_W / 2 + 15.0),
                ["4× Ø2.7 THRU", "(M2.5 A7Z)"], size=1.60)
    draw_leader(ctx, px(0) + TRIPOD_D / 2 * 0.707, py(A7Z_Z_CTR) + TRIPOD_D / 2 * 0.707,
                px(FRONT_W / 2 + 12.5), py(7.5), px(FRONT_W / 2 + 15.0),
                ["Ø6.5 THRU (1/4\"-20)", "TRIPOD / GRIP"], size=1.60)

    # View title
    draw_text(ctx, ox, py(0) + 22.0, "TOP PLAN VIEW — A7Z v2 CARRIER & QUAD / TRIPOD MOUNT  (SCALE 1:1)",
              size=2.3, bold=True, color=C_BLACK, align="center")


def draw_front_elevation(ctx, ox, oy_bot):
    """
    Front Elevation (Scale 1:1).
    ox     : Page X of fixture symmetry axis (X = 0)
    oy_bot : Page Y of bottom face (Y = 0). Height (+Y) extends UPWARD (oy_bot - Y).
    """
    def px(x): return ox + x
    def py(y): return oy_bot - y

    # --- 1. Front Faceplate (110 x 36 mm, R4 top corners) ---
    ctx.save()
    ctx.new_path()
    ctx.move_to(px(-FRONT_W / 2), py(0))
    ctx.line_to(px(FRONT_W / 2), py(0))
    ctx.line_to(px(FRONT_W / 2), py(FRONT_H - 4.0))
    ctx.arc_negative(px(FRONT_W / 2 - 4.0), py(FRONT_H - 4.0), 4.0, 0, -math.pi / 2)
    ctx.line_to(px(-FRONT_W / 2 + 4.0), py(FRONT_H))
    ctx.arc_negative(px(-FRONT_W / 2 + 4.0), py(FRONT_H - 4.0), 4.0, -math.pi / 2, -math.pi)
    ctx.close_path()
    set_color(ctx, C_FILL_PLATE)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.42)
    ctx.stroke()

    # Hidden line for horizontal base plate top surface (Y = 3.0 across X = -43..+43)
    ctx.set_dash([2.0, 1.2])
    set_color(ctx, C_DARK)
    ctx.set_line_width(0.22)
    ctx.move_to(px(-BASE_W / 2), py(PLATE_T))
    ctx.line_to(px(BASE_W / 2), py(PLATE_T))
    # Hidden lines for side gussets behind faceplate (X = +/-40..+/-43, Y = 3..32)
    for sx in (-BASE_W / 2, BASE_W / 2 - GUSSET_T):
        ctx.rectangle(px(sx), py(PLATE_T + GUSSET_H), GUSSET_T, GUSSET_H)
    ctx.stroke()
    ctx.set_dash([])
    ctx.restore()

    # --- 2. Reference 2x Radxa Camera 13M 214 (IMX214) 25 x 24 mm PCB Outlines ---
    for sgn, lbl in ((-1, "CSI-L (MCSIA / i2c4)"), (1, "CSI-R (MCSIB / i2c3)")):
        xc = sgn * (BASELINE / 2.0)
        ctx.save()
        draw_rounded_rect(ctx, px(xc - CAM_W / 2), py(OPT_Y + CAM_H / 2), CAM_W, CAM_H, 1.5)
        set_color(ctx, C_FILL_PCB, 0.45)
        ctx.fill_preserve()
        set_color(ctx, C_REF)
        ctx.set_line_width(0.24)
        ctx.set_dash([2.2, 1.0])
        ctx.stroke()
        ctx.set_dash([])
        ctx.restore()

        # Lens clearance aperture (Ø10.5 THRU)
        draw_hole(ctx, px(xc), py(OPT_Y), LENS_D, centermark=True, lw=0.32)

        # 4x M2.0 mounting holes (21.0 x 12.5 pattern)
        for hx in (-1, 1):
            for hy in (-1, 1):
                draw_hole(ctx, px(xc + hx * CAM_HOLE_X / 2),
                          py(OPT_Y + hy * CAM_HOLE_Y / 2),
                          CAM_HOLE_D, centermark=True, lw=0.26)

        # Channel label inside top of camera PCB outline
        draw_text(ctx, px(xc), py(OPT_Y + CAM_H / 2 - 2.3),
                  "CSI-L" if sgn < 0 else "CSI-R",
                  size=1.8, bold=True, color=C_REF, align="center", valign="middle")

    # --- 3. 2x FPC Cable Relief Slots (4.0 x 16.0 mm, R2.0 ends, centered at X = +/-18.0) ---
    for sgn in (-1, 1):
        xc = sgn * SLOT_X
        ctx.save()
        draw_slot(ctx, px(xc), py(OPT_Y), SLOT_W, SLOT_H)
        set_color(ctx, C_WHITE)
        ctx.fill_preserve()
        set_color(ctx, C_BLACK)
        ctx.set_line_width(0.32)
        ctx.stroke()
        ctx.restore()
        draw_centermark(ctx, px(xc), py(OPT_Y), 2.0, ext=1.5)

    # Centerlines: optical horizon (Y = 19.0) & symmetry axis (X = 0)
    draw_centerline(ctx, px(-FRONT_W / 2 - 3.0), py(OPT_Y),
                    px(FRONT_W / 2 + 3.0), py(OPT_Y), lw=0.15)
    draw_centerline(ctx, px(0), py(-2.0), px(0), py(FRONT_H + 3.0), lw=0.16)

    # --- 4. Dimensions for Front Elevation ---
    # Above faceplate: 70.0 optical baseline + 36.0 slot pitch + 21.0 camera M2 width
    dim_h(ctx, px(-BASELINE / 2), px(BASELINE / 2), py(FRONT_H) - 10.5,
          py(OPT_Y + CAM_H / 2), text="70.0  OPTICAL BASELINE (CO-PLANAR)", size=2.1)
    dim_h(ctx, px(-SLOT_X), px(SLOT_X), py(FRONT_H) - 4.8,
          py(OPT_Y + SLOT_H / 2), text="36.0", size=1.95)
    dim_h(ctx, px(-BASELINE / 2 - CAM_HOLE_X / 2), px(-BASELINE / 2 + CAM_HOLE_X / 2),
          py(FRONT_H) - 4.8, py(OPT_Y + CAM_H / 2), text="21.0", size=1.9)

    # Left vertical dimensions: 36.0 height, 19.0 optical height
    dim_v(ctx, py(FRONT_H), py(0), px(-FRONT_W / 2) - 9.5,
          px(-FRONT_W / 2), text="36.0", size=2.05)
    dim_v(ctx, py(OPT_Y), py(0), px(-FRONT_W / 2) - 4.0,
          px(-FRONT_W / 2), text="19.0", size=1.95)

    # Right vertical dimensions: 24.0 cam PCB, 12.5 M2 hole pitch
    dim_v(ctx, py(OPT_Y + CAM_H / 2), py(OPT_Y - CAM_H / 2),
          px(FRONT_W / 2) + 9.5, px(BASELINE / 2 + CAM_W / 2), text="24.0", size=1.95)
    dim_v(ctx, py(OPT_Y + CAM_HOLE_Y / 2), py(OPT_Y - CAM_HOLE_Y / 2),
          px(FRONT_W / 2) + 4.0, px(BASELINE / 2 + CAM_HOLE_X / 2), text="12.5", size=1.95)

    # Bottom dimensions & feature callouts
    dim_h(ctx, px(-BASELINE / 2 - CAM_W / 2), px(-BASELINE / 2 + CAM_W / 2),
          py(0) + 5.5, py(OPT_Y - CAM_H / 2), text="25.0 (IMX214 PCB)", size=1.85)

    # Leaders for Ø10.5 lens, 8x Ø2.2 M2, 2x FPC slot
    draw_leader(ctx, px(BASELINE / 2) + LENS_D / 2 * 0.707, py(OPT_Y) + LENS_D / 2 * 0.707,
                px(BASELINE / 2 + 12.0), py(0) + 6.5, px(BASELINE / 2 + 16.0),
                ["2× Ø10.5 THRU", "LENS CLEARANCE"], size=1.7)
    draw_leader(ctx, px(BASELINE / 2 - CAM_HOLE_X / 2), py(OPT_Y - CAM_HOLE_Y / 2) + 1.1,
                px(BASELINE / 2 - 14.0), py(0) + 12.5, px(BASELINE / 2 - 10.0),
                ["8× Ø2.2 THRU (M2.0)", "OR Ø3.2 HEAT-SET BOSS"], size=1.7)
    draw_leader(ctx, px(-SLOT_X), py(OPT_Y - SLOT_H / 2) + 0.5,
                px(-SLOT_X + 2.0), py(0) + 12.5, px(-SLOT_X + 6.0),
                ["2× 4.0×16.0 SLOT", "FPC PASS-THRU (R2.0)"], size=1.7)

    # View title
    draw_text(ctx, ox, py(0) + 19.5, "FRONT ELEVATION — STEREO CAMERA FACEPLATE  (SCALE 1:1)",
              size=2.3, bold=True, color=C_BLACK, align="center")


def draw_side_profile(ctx, ox_front, oy_bot):
    """
    Right Side Profile / Stackup View (Scale 1:1).
    ox_front : Page X of front face (Z = 0). Rear (+Z) extends RIGHT (ox_front + Z).
    oy_bot   : Page Y of bottom face (Y = 0). Height (+Y) extends UPWARD (oy_bot - Y).
    """
    def px(z): return ox_front + z
    def py(y): return oy_bot - y

    # --- 1. L-Bracket Cross-Section (Front wall Z=0..3, Y=0..36; Base Z=0..56, Y=0..3) ---
    ctx.save()
    ctx.new_path()
    ctx.move_to(px(0), py(0))
    ctx.line_to(px(BASE_D), py(0))
    ctx.line_to(px(BASE_D), py(PLATE_T))
    ctx.line_to(px(PLATE_T), py(PLATE_T))
    ctx.line_to(px(PLATE_T), py(FRONT_H))
    ctx.line_to(px(0), py(FRONT_H))
    ctx.close_path()
    set_color(ctx, C_FILL_PLATE)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.42)
    ctx.stroke()

    # Cross-hatch the L-bracket wall for crisp engineering readability
    draw_hatching(ctx, px(0), py(FRONT_H), PLATE_T, FRONT_H, spacing=1.8)
    draw_hatching(ctx, px(PLATE_T), py(PLATE_T), BASE_D - PLATE_T, PLATE_T, spacing=1.8)

    # Triangular stiffening gusset behind faceplate (Z = 3..22, Y = 3..32)
    ctx.new_path()
    ctx.move_to(px(PLATE_T), py(PLATE_T))
    ctx.line_to(px(PLATE_T + GUSSET_D), py(PLATE_T))
    ctx.line_to(px(PLATE_T), py(PLATE_T + GUSSET_H))
    ctx.close_path()
    set_color(ctx, C_FILL_GUSSET, 0.7)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.32)
    ctx.stroke()
    draw_text(ctx, px(PLATE_T + 4.8), py(PLATE_T + 14.5), "RIB",
              size=1.55, color=C_DARK, align="center", valign="middle")
    ctx.restore()

    # --- 2. Reference Camera Module + 4 mm M2 Standoffs + Lens Barrel (on front face) ---
    ctx.save()
    # 2x M2 standoffs (Z = -4..0, Y = 19 +/- 6.25)
    set_color(ctx, C_REF)
    ctx.set_line_width(0.24)
    for hy in (-CAM_HOLE_Y / 2, CAM_HOLE_Y / 2):
        ctx.rectangle(px(-CAM_STANDOFF), py(OPT_Y + hy + 1.5), CAM_STANDOFF, 3.0)
        set_color(ctx, C_FILL_PCB)
        ctx.fill_preserve()
        set_color(ctx, C_REF)
        ctx.stroke()
    # Camera PCB (1.6 mm thick at Z = -5.6..-4.0, Y = 7..31)
    ctx.rectangle(px(-CAM_STANDOFF - 1.6), py(OPT_Y + CAM_H / 2), 1.6, CAM_H)
    set_color(ctx, C_FILL_PCB)
    ctx.fill_preserve()
    set_color(ctx, C_REF)
    ctx.stroke()
    # Lens barrel (Ø10.5 x 6.5 mm extending forward to Z = -12.1)
    ctx.rectangle(px(-CAM_STANDOFF - 1.6 - 6.5), py(OPT_Y + LENS_D / 2), 6.5, LENS_D)
    set_color(ctx, C_FILL_PCB, 0.65)
    ctx.fill_preserve()
    set_color(ctx, C_REF)
    ctx.stroke()
    # Optical axis centerline
    draw_centerline(ctx, px(-15.5), py(OPT_Y), px(7.0), py(OPT_Y), lw=0.16)
    ctx.restore()

    # --- 3. Reference Cubie A7Z v2 + 8 mm M2.5 Standoffs + Heatsink/Fan Envelope ---
    a7z_z0 = A7Z_Z_CTR - A7Z_D / 2.0   # 19.0
    a7z_z1 = A7Z_Z_CTR + A7Z_D / 2.0   # 49.0
    pcb_y0 = PLATE_T + A7Z_STANDOFF    # 11.0
    pcb_y1 = pcb_y0 + A7Z_PCB_T        # 12.6

    ctx.save()
    # 2x M2.5 standoffs (8.0 mm tall, at Z = 22.5 and 45.5)
    for hz in (A7Z_Z_CTR - A7Z_HOLE_Z / 2, A7Z_Z_CTR + A7Z_HOLE_Z / 2):
        ctx.rectangle(px(hz - 2.2), py(pcb_y0), 4.4, A7Z_STANDOFF)
        set_color(ctx, C_FILL_PCB)
        ctx.fill_preserve()
        set_color(ctx, C_REF)
        ctx.set_line_width(0.24)
        ctx.stroke()

    # A7Z v2 PCB (30 x 1.6 mm)
    ctx.rectangle(px(a7z_z0), py(pcb_y1), A7Z_D, A7Z_PCB_T)
    set_color(ctx, C_REF, 0.28)
    ctx.fill_preserve()
    set_color(ctx, C_REF)
    ctx.set_line_width(0.30)
    ctx.stroke()

    # Backside MIPI CSI-2 connector under A7Z PCB (Z = 22..26, Y = 8.5..11.0)
    ctx.rectangle(px(a7z_z0 + 3.0), py(pcb_y0), 4.0, 2.2)
    set_color(ctx, C_FPC, 0.35)
    ctx.fill_preserve()
    set_color(ctx, C_FPC)
    ctx.set_line_width(0.22)
    ctx.stroke()

    # Gentle S-curve FPC ribbon from camera rear (Z=-4, Y=12) through slot (Z=0..3, Y=12) to A7Z connector (Z=24, Y=8.8)
    ctx.new_path()
    ctx.move_to(px(-CAM_STANDOFF), py(12.5))
    ctx.curve_to(px(4.0), py(12.5), px(12.0), py(6.5), px(a7z_z0 + 5.0), py(pcb_y0 - 2.2))
    set_color(ctx, C_FPC)
    ctx.set_line_width(0.55)
    ctx.stroke()

    # Heatsink (10 mm) + optional 30x30 Fan (7 mm) dashed clearance envelope
    ctx.rectangle(px(a7z_z0 + 4.0), py(pcb_y1 + HS_FAN_H), 22.0, HS_FAN_H)
    set_color(ctx, C_FILL_PCB, 0.35)
    ctx.fill_preserve()
    set_color(ctx, C_REF)
    ctx.set_line_width(0.22)
    ctx.set_dash([2.0, 1.0])
    ctx.stroke()
    # Divider between 10 mm heatsink and 7 mm fan
    ctx.move_to(px(a7z_z0 + 4.0), py(pcb_y1 + 10.0))
    ctx.line_to(px(a7z_z0 + 26.0), py(pcb_y1 + 10.0))
    ctx.stroke()
    ctx.set_dash([])

    draw_text(ctx, px(a7z_z0 + 15.0), py(pcb_y1 + 5.0), "10 mm HS",
              size=1.5, color=C_REF, align="center", valign="middle")
    draw_text(ctx, px(a7z_z0 + 15.0), py(pcb_y1 + 13.5), "OPT. FAN",
              size=1.5, color=C_REF, align="center", valign="middle")
    draw_text(ctx, px(a7z_z0 + 15.0), py(pcb_y0 - 4.2), "8 mm FPC GAP",
              size=1.45, color=C_FPC, align="center", valign="middle", bold=True)
    ctx.restore()

    # --- 4. Dimensions for Side Profile ---
    # Top horizontal dimensions: 56.0 overall, 16.0 bay, 30.0 A7Z
    dim_h(ctx, px(0), px(BASE_D), py(FRONT_H) - 10.5,
          py(FRONT_H), py(PLATE_T), text="56.0", size=2.0)
    dim_h(ctx, px(PLATE_T), px(a7z_z0), py(FRONT_H) - 4.8,
          py(FRONT_H), py(pcb_y1), text="16.0", size=1.85)
    dim_h(ctx, px(a7z_z0), px(a7z_z1), py(FRONT_H) - 4.8,
          py(pcb_y1 + HS_FAN_H), text="30.0 (A7Z)", size=1.85)

    # Right vertical stackup dimensions: 8.0 standoff, 17.0 HS+fan, 36.0 overall
    dim_v(ctx, py(pcb_y0), py(PLATE_T), px(BASE_D) + 4.8,
          px(a7z_z1), text="8.0", size=1.85, horizontal_text=True, text_offset=1.6)
    dim_v(ctx, py(pcb_y1 + HS_FAN_H), py(pcb_y1), px(BASE_D) + 4.8,
          px(a7z_z0 + 26.0), text="17.0", size=1.85, horizontal_text=True, text_offset=1.6)
    dim_v(ctx, py(FRONT_H), py(0), px(BASE_D) + 16.0,
          px(PLATE_T), px(BASE_D), text="36.0", size=2.0)

    # Bottom horizontal: 4.0 camera standoff + 3.0 wall thickness callout
    dim_h(ctx, px(-CAM_STANDOFF), px(0), py(0) + 5.5,
          py(OPT_Y - CAM_H / 2), py(0), text="4.0", size=1.8, outside=True,
          text_x=px(-CAM_STANDOFF - 5.5), text_offset=0.7)
    draw_leader(ctx, px(BASE_D - 5.0), py(PLATE_T / 2.0),
                px(BASE_D - 1.0), py(0) + 6.0, px(BASE_D + 3.0),
                ["3.0 WALL (TYP.)"], size=1.65)
    draw_leader(ctx, px(a7z_z0 + 1.5), py(pcb_y1),
                px(a7z_z0 - 1.5), py(pcb_y1 + 16.5), px(a7z_z0 - 3.0),
                ["A7Z v2"], size=1.55, color=C_REF)

    # Labels
    draw_text(ctx, px(-CAM_STANDOFF - 5.0), py(OPT_Y + CAM_H / 2 + 2.5), "IMX214",
              size=1.65, color=C_REF, align="center", bold=True)
    draw_text(ctx, px(BASE_D / 2 - 2.0), py(0) + 12.5,
              "RIGHT SIDE PROFILE — STACKUP & CLEARANCE  (SCALE 1:1)",
              size=2.2, bold=True, color=C_BLACK, align="center")


def draw_bom_and_notes(ctx, x, y, w, h):
    """BOM / Fastener Schedule Table + Fabrication Notes."""
    ctx.save()
    # Section header: BOM
    bom_h = 39.0
    ctx.rectangle(x, y, w, bom_h)
    set_color(ctx, C_WHITE)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.32)
    ctx.stroke()

    # Header bar
    hdr_h = 4.6
    ctx.rectangle(x, y, w, hdr_h)
    set_color(ctx, C_FILL_TITLE)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.24)
    ctx.stroke()
    draw_text(ctx, x + w / 2, y + hdr_h / 2, "BILL OF MATERIALS & FASTENER SCHEDULE",
              size=2.0, bold=True, align="center", valign="middle")

    # Columns: ITEM | QTY | DESCRIPTION / SPEC | PURPOSE
    col_x = [x, x + 8.5, x + 16.5, x + 69.5, x + w]
    headers = ["#", "QTY", "COMPONENT / FASTENER", "LOCATION"]
    rows = [
        ("1", "1", "Stereo Camera Fixture Bracket (This Drawing)", "3.0mm PETG/CF-PLA"),
        ("2", "2", "Radxa Camera 13M 214 (IMX214, 25×24mm)", "CSI-L / CSI-R Front"),
        ("3", "1", "Radxa Cubie A7Z v2.00 SBC (65×30mm)", "Top Carrier Plate"),
        ("4", "8", "M2×4mm Brass Standoff + M2×6mm SHCS (×16)", "2× IMX214 Mount"),
        ("5", "4", "M2.5×8mm Brass/Nylon Standoff + M2.5×6 (×8)", "Cubie A7Z v2 Mount"),
        ("6", "4", "M3×8mm Low-Profile Screw + Locknut", "30.5 or 20.0 FC"),
        ("7", "1", "1/4\"-20 Hex Nut / Heat-Set Tripod Insert", "Center Grip Mount"),
    ]

    sub_h = 4.2
    row_h = (bom_h - hdr_h - sub_h) / len(rows)

    # Subheader
    y_sub = y + hdr_h
    ctx.rectangle(x, y_sub, w, sub_h)
    set_color(ctx, (0.97, 0.98, 0.99))
    ctx.fill_preserve()
    set_color(ctx, C_DARK)
    ctx.set_line_width(0.18)
    ctx.stroke()
    for i, htxt in enumerate(headers):
        cx = (col_x[i] + col_x[i + 1]) / 2.0 if i < 2 else col_x[i] + 1.2
        al = "center" if i < 2 else "left"
        draw_text(ctx, cx, y_sub + sub_h / 2.0, htxt, size=1.65, bold=True,
                  color=C_DARK, align=al, valign="middle")

    # Table rows
    for r_idx, r in enumerate(rows):
        ry = y_sub + sub_h + r_idx * row_h
        ctx.move_to(x, ry)
        ctx.line_to(x + w, ry)
        set_color(ctx, C_GRID)
        ctx.set_line_width(0.14)
        ctx.stroke()
        for i, val in enumerate(r):
            cx = (col_x[i] + col_x[i + 1]) / 2.0 if i < 2 else col_x[i] + 1.2
            al = "center" if i < 2 else "left"
            draw_text(ctx, cx, ry + row_h / 2.0, val, size=1.62,
                      color=C_BLACK, align=al, valign="middle")

    # Vertical column dividers
    set_color(ctx, C_DARK)
    ctx.set_line_width(0.16)
    for cx in col_x[1:-1]:
        ctx.move_to(cx, y_sub)
        ctx.line_to(cx, y + bom_h)
    ctx.stroke()

    # --- Fabrication Notes box below BOM ---
    ny = y + bom_h + 2.5
    nh = h - bom_h - 2.5
    ctx.rectangle(x, ny, w, nh)
    set_color(ctx, C_WHITE)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.32)
    ctx.stroke()

    draw_text(ctx, x + 2.0, ny + 3.4, "FABRICATION & ASSEMBLY NOTES:", size=1.85,
              bold=True, color=C_BLACK)
    notes = [
        "1. 3D PRINT: PETG or CF-PLA, 3.0mm wall, 4 perimeters, ≥40% gyroid infill, print on",
        "   bottom base face (Y=0) with minimal support under FPC slots; ream holes to size.",
        "2. CNC / SHEET ALT: 2.0mm 6061-T6 Al or 3.0mm FR4 (2-piece bolted or 90° bend).",
        "3. STEREO CO-PLANARITY: Faceplate flatness ≤0.15mm; verify baseline = 70.0±0.15mm.",
        "4. FPC ROUTING: Route 2× 22-pin MIPI CSI-2 FPCs gently (R≥4mm) thru 4×16mm slots.",
        "5. THERMAL: Top of A7Z v2 unobstructed for 5–10mm heatsink + optional 30×30mm fan.",
    ]
    for i, n in enumerate(notes):
        draw_text(ctx, x + 2.0, ny + 6.8 + i * 3.1, n, size=1.55, color=C_DARK)
    ctx.restore()


def draw_third_angle_symbol(ctx, cx, cy, scale=1.0):
    """Standard ISO / ASME Third-Angle Projection symbol."""
    ctx.save()
    set_color(ctx, C_DARK)
    ctx.set_line_width(0.22)
    # Concentric circles on left
    r_out = 2.6 * scale
    r_in = 1.3 * scale
    c1x = cx - 4.2 * scale
    ctx.arc(c1x, cy, r_out, 0, 2 * math.pi)
    ctx.stroke()
    ctx.arc(c1x, cy, r_in, 0, 2 * math.pi)
    ctx.stroke()
    # Centerlines on circles
    ctx.set_line_width(0.12)
    ctx.move_to(c1x - r_out - 1.0, cy)
    ctx.line_to(c1x + r_out + 1.0, cy)
    ctx.move_to(c1x, cy - r_out - 1.0)
    ctx.line_to(c1x, cy + r_out + 1.0)
    ctx.stroke()

    # Truncated cone on right
    ctx.set_line_width(0.22)
    x_l = cx + 0.5 * scale
    x_r = cx + 6.0 * scale
    ctx.move_to(x_l, cy - r_in)
    ctx.line_to(x_r, cy - r_out)
    ctx.line_to(x_r, cy + r_out)
    ctx.line_to(x_l, cy + r_in)
    ctx.close_path()
    ctx.stroke()
    ctx.set_line_width(0.12)
    ctx.move_to(x_l - 1.0, cy)
    ctx.line_to(x_r + 1.0, cy)
    ctx.stroke()
    ctx.restore()


def draw_title_block(ctx, x, y, w, h):
    """ASME / ISO Engineering Title Block (Bottom-Right)."""
    ctx.save()
    ctx.rectangle(x, y, w, h)
    set_color(ctx, C_WHITE)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.50)
    ctx.stroke()

    # Top banner
    r1_h = 11.5
    ctx.rectangle(x, y, w, r1_h)
    set_color(ctx, C_FILL_TITLE)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.30)
    ctx.stroke()
    draw_text(ctx, x + w / 2, y + 4.4, "CUBIE A7Z v2 INDOOR STEREO CAMERA TEST FIXTURE",
              size=2.55, bold=True, color=C_BLACK, align="center", valign="middle")
    draw_text(ctx, x + w / 2, y + 8.6,
              "70.0 mm CO-PLANAR BASELINE  •  2× RADXA CAMERA 13M 214 (IMX214)  •  QUAD + 1/4\"-20",
              size=1.65, color=C_DARK, align="center", valign="middle")

    # Row 2: Material | Tolerance | Projection
    r2_y = y + r1_h
    r2_h = 11.0
    ctx.move_to(x, r2_y + r2_h)
    ctx.line_to(x + w, r2_y + r2_h)
    c1 = x + 46.0
    c2 = x + 84.0
    ctx.move_to(c1, r2_y)
    ctx.line_to(c1, y + h)
    ctx.move_to(c2, r2_y)
    ctx.line_to(c2, y + h)
    ctx.set_line_width(0.24)
    ctx.stroke()

    draw_text(ctx, x + 1.8, r2_y + 2.6, "MATERIAL", size=1.4, bold=True, color=C_DARK)
    draw_text(ctx, x + 1.8, r2_y + 6.0, "PETG / CF-PLA (3.0 mm)", size=1.8, bold=True)
    draw_text(ctx, x + 1.8, r2_y + 9.0, "ALT: 6061-T6 Al / FR4 (2.0 mm)", size=1.55, color=C_DARK)

    draw_text(ctx, c1 + 1.8, r2_y + 2.6, "UNLESS OTHERWISE SPECIFIED", size=1.35, bold=True, color=C_DARK)
    draw_text(ctx, c1 + 1.8, r2_y + 6.0, "UNITS: MILLIMETERS (mm)", size=1.7, bold=True)
    draw_text(ctx, c1 + 1.8, r2_y + 9.0, "TOLERANCE: ±0.15 mm  /  ±0.5°", size=1.6, color=C_DARK)

    draw_text(ctx, (c2 + x + w) / 2, r2_y + 2.5, "THIRD-ANGLE PROJ.", size=1.35,
              bold=True, color=C_DARK, align="center")
    draw_third_angle_symbol(ctx, (c2 + x + w) / 2, r2_y + 7.4, scale=0.82)

    # Row 3: DWG NO | SCALE | REV | DATE | SHEET
    r3_y = r2_y + r2_h
    c3 = x + 65.0
    c4 = x + 101.0
    ctx.move_to(c3, r3_y)
    ctx.line_to(c3, y + h)
    ctx.move_to(c4, r3_y)
    ctx.line_to(c4, y + h)
    ctx.stroke()

    draw_text(ctx, x + 1.8, r3_y + 2.8, "DRAWING NO.", size=1.35, bold=True, color=C_DARK)
    draw_text(ctx, x + 1.8, r3_y + 7.2, "A7Z-STEREO-FIX-001", size=2.1, bold=True, font=FONT_MONO)

    draw_text(ctx, c1 + 1.8, r3_y + 2.8, "SCALE", size=1.35, bold=True, color=C_DARK)
    draw_text(ctx, c1 + 1.8, r3_y + 7.2, "1 : 1 (A4)", size=2.0, bold=True)

    draw_text(ctx, c3 + 1.8, r3_y + 2.8, "DATE", size=1.35, bold=True, color=C_DARK)
    draw_text(ctx, c3 + 1.8, r3_y + 7.2, "2026-12-06", size=1.85, bold=True)

    draw_text(ctx, c2 + 1.8, r3_y + 2.8, "REV", size=1.35, bold=True, color=C_DARK)
    draw_text(ctx, c2 + 1.8, r3_y + 7.2, "1.0", size=2.1, bold=True)

    draw_text(ctx, c4 + 1.8, r3_y + 2.8, "SHEET", size=1.35, bold=True, color=C_DARK)
    draw_text(ctx, c4 + 1.8, r3_y + 7.2, "1 OF 1", size=1.9, bold=True)
    ctx.restore()


def generate_pdf(out_path):
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    surface = cairo.PDFSurface(out_path, PAGE_W_MM * MM_TO_PT, PAGE_H_MM * MM_TO_PT)
    ctx = cairo.Context(surface)
    # Work directly in millimeters!
    ctx.scale(MM_TO_PT, MM_TO_PT)

    # White background
    set_color(ctx, C_WHITE)
    ctx.rectangle(0, 0, PAGE_W_MM, PAGE_H_MM)
    ctx.fill()

    # 1. Engineering border + zone grid
    draw_sheet_border(ctx)

    # 2. Top Plan View (Top-Left, Third-Angle Projection aligned with Front Elevation)
    left_cx = 86.0
    draw_top_plan_view(ctx, ox=left_cx, oy_front=81.0)

    # 3. Front Elevation (Bottom-Left, directly below Top Plan View)
    draw_front_elevation(ctx, ox=left_cx, oy_bot=175.0)

    # 4. Right Side Profile (Top-Right)
    draw_side_profile(ctx, ox_front=197.0, oy_bot=75.0)

    # 5. BOM & Fabrication Notes (Middle-Right)
    draw_bom_and_notes(ctx, x=169.0, y=93.0, w=118.0, h=69.5)

    # 6. Title Block (Bottom-Right)
    draw_title_block(ctx, x=169.0, y=166.0, w=118.0, h=34.0)

    surface.show_page()
    surface.finish()
    print(f"Generated: {out_path} ({os.path.getsize(out_path)} bytes)")


if __name__ == "__main__":
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    default_out = os.path.join(repo_root, "docs", "hardware",
                               "cubie_a7z_v2_stereo_fixture_drawing.pdf")
    out = sys.argv[1] if len(sys.argv) > 1 else default_out
    generate_pdf(out)
