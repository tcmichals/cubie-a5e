#!/usr/bin/env python3
"""
Generate a fabrication-ready, 1:1 scale engineering drawing PDF for the
Radxa Cubie A7Z v2 Indoor Stereo Camera Test Fixture (2x Radxa Camera 13M 214,
150 mm 31-pin opposite-side MIPI CSI-2 FPC cables).

Output:
    docs/hardware/cubie_a7z_v2_stereo_fixture_drawing.pdf

Coordinate System (Fixture Local, mm):
    X : Left (-) to Right (+), centered at X = 0 (optical symmetry plane)
    Y : Bottom (0) to Top (+46.0) along front vertical faceplate
    Z : Front face (0) to Rear (+51.0) along horizontal carrier plate

Verified Hardware References:
    - Radxa Camera 13M 214 (IMX214): 32.0 x 32.0 x 1.6 mm PCB, 4x M2 corner
      holes on 28.0 x 28.0 mm square, 8.5 x 8.5 x 6.38 mm AF VCM housing,
      front-bottom 31-pin 0.3 mm pitch horizontal FPC connector.
    - Radxa FPC Cable (150 mm): 31-pin 0.3 mm pitch opposite-side
      ribbon (~10.0 mm wide, ~143 mm free length between ZIF mouths).
    - Radxa Cubie A7Z v2.00 DXF: 65.0 x 30.0 mm PCB, 4x dia 2.8 mm (M2.5) holes
      on 58.0 x 23.0 mm pattern; top 40-pin GPIO near front faceplate wall
      (Z = 20.0 mm); Micro-HDMI + 2x USB-C (Power & OTG) overhanging the open
      rear edge (Z = 50.0 -> 51.4 mm, zero deck underneath USB-C plug boot);
      MicroSD on right short edge; PCIe Gen 3 FPC on left short edge; dual
      backside 31-pin CSI-2 connectors (J5 front @ X=+4.5, J7 rear @ X=-7.4).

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
C_FPC = (0.72, 0.38, 0.05)       # Amber/copper for 5.5" MIPI CSI-2 FPC routing
C_GRID = (0.72, 0.75, 0.78)
C_FILL_PLATE = (0.94, 0.95, 0.96)
C_FILL_GUSSET = (0.88, 0.90, 0.92)
C_FILL_PCB = (0.90, 0.96, 0.95)
C_FILL_FPC = (0.99, 0.94, 0.86)
C_FILL_TITLE = (0.95, 0.96, 0.98)
C_WHITE = (1.0, 1.0, 1.0)

FONT_SANS = "Liberation Sans"
FONT_MONO = "Liberation Mono"

# Key fixture dimensions (all in mm) — Rev 2.3 (open-bay FPC threading & 150 mm slack)
PLATE_T = 3.0            # Wall thickness (3.0 mm PETG/CF-PLA; 2.0 mm Al/FR4 alt)
FRONT_W = 112.0          # Front stereo faceplate width (clears 32x32 cams at +/-35)
FRONT_H = 46.0           # Front stereo faceplate height
BASE_W = 92.0            # Horizontal carrier plate width (X = -46..+46, outer ribs clear slots)
BASE_D = 51.0            # Overall depth (Z = 0..51; A7Z rear @ Z=50 so USB-C overhangs Z=51.4)
ROOT_FILLET_R = 2.0      # Inside corner fillet @ (Z=3, Y=3); ends @ Y=5.0 below Y=5.5 FPC slot
REAR_EDGE_R = 1.5        # Upper rear deck roundover @ (Z=51, Y=3) so CSI-L FPC cannot crease
J7_NOTCH_W = 14.0        # Local rear-edge relief width under J7 (X = -14.4..-0.4 @ X=-7.4)
J7_NOTCH_D = 1.5         # Local rear-edge relief setback (Z = 51.0 -> 49.5, clears OTG boot)

BASELINE = 70.0          # Optical baseline (CSI-L at -35.0, CSI-R at +35.0)
OPT_Y = 28.0             # Optical axis height above bottom datum (Y = 0)
CAM_W = 32.0             # Radxa Camera 13M 214 PCB width (32.00 +/- 0.20)
CAM_H = 32.0             # Radxa Camera 13M 214 PCB height (32.00 +/- 0.20)
CAM_PCB_T = 1.6          # Camera PCB thickness (1.60 +/- 0.10)
CAM_HOLE_X = 28.0        # 4x M2.0 corner hole pattern width
CAM_HOLE_Y = 28.0        # 4x M2.0 corner hole pattern height
CAM_HOLE_D = 2.2         # M2.0 thru hole dia
VCM_BOX = 8.5            # AF VCM square lens housing (8.50 x 8.50 mm)
VCM_H = 6.4              # AF VCM height forward of PCB (6.38 +/- 0.20 mm)
LENS_D = 13.0            # Faceplate VCM / optical clearance dia (clears 12.02 mm VCM diag)
CAM_STANDOFF = 4.0       # M2x4 mm brass standoff length on front face

# Enlarged horizontal FPC pass-through slots directly beneath each camera's 31-pin connector
SLOT_X = 35.0            # Aligned with CSI-L (-35.0) and CSI-R (+35.0) bottom FPC exit
SLOT_Y = 8.0             # Slot center height (Y = 5.0..11.0, above R2.0 fillet & below Y=14 M2)
SLOT_W = 16.0            # Horizontal slot width (X = +/-27..+/-43; easy ZIF-end feed, R2 lead-in)
SLOT_H = 6.0             # Horizontal slot height (rounded ends R3.0, chamfered front/rear edges)

FPC_LEN_MM = 150.0       # Actual Radxa 150 mm 31-pin 0.3 mm opposite-side FPC cable length
FPC_W_MM = 10.0          # 31-pin 0.3 mm pitch FPC ribbon width (~10.0 mm)

A7Z_W = 65.0             # Cubie A7Z v2.00 PCB width (long axis along X)
A7Z_D = 30.0             # Cubie A7Z v2.00 PCB depth (short axis along Z)
A7Z_Z_CTR = 35.0         # Center Z of A7Z v2 (Z = 20.0..50.0: 40P GPIO near wall, USB-C @ back!)
A7Z_HOLE_X = 58.0        # M2.5 hole pattern width (3.5 mm inset per Radxa DXF)
A7Z_HOLE_Z = 23.0        # M2.5 hole pattern depth (Z = 23.5 & 46.5, 4.5 mm from Z=51 edge)
A7Z_HOLE_D = 2.8         # 4x dia 2.8 mm thru hole per Radxa v2.00 DXF (M2.5 hardware)
A7Z_STANDOFF = 15.0      # M2.5x15 mm standoff height (enlarged 150 mm FPC under-board service bay)
A7Z_PCB_T = 1.6          # A7Z v2 PCB thickness

# Exact backside 31-pin CSI-2 connector centers when USB-C/HDMI overhang rear (+Z):
A7Z_CSI_FRONT_X = 4.5    # J5 under front 40-pin GPIO edge (Z = 20.0, opens -Z)
A7Z_CSI_REAR_X = -7.4    # J7 under rear edge (Z = 50.0, opens +Z, 12mm left of USB-C!)

HS_FAN_H = 17.0          # 10 mm heatsink + optional 7 mm 30x30 fan envelope

# Center-of-Gravity Quad / Tripod mount center (Z = 28.0 mm balances front cameras + rear A7Z)
MOUNT_Z_CTR = 28.0       # CG datum for 30.5x30.5 FC, 20.0x20.0 FC, and 1/4"-20 tripod mount
QUAD_30_P = 30.5         # Standard FC / quad frame M3 pattern
QUAD_20_P = 20.0         # Micro FC M2/M3 pattern
QUAD_HOLE_D = 3.2        # M3 thru hole dia
M3_NUT_AF = 5.6          # Top-side captive M3 hex nut pocket across-flats (1.8 mm deep)
TRIPOD_D = 6.5           # 1/4"-20 tripod / handheld grip core thru hole
TRIPOD_INSERT_D = 8.0    # 1/4"-20 brass heat-set / flanged insert seat dia

# Stiffening gussets: 2x outer ribs (X = +/-43..+/-46) + 1x arched center spine (open Y = 3..13.5)
GUSSET_T = 3.0           # Rib wall thickness (clears X=+/-43 slot, X=+/-49 M2 & X=+/-19 cam PCBs)
GUSSET_D = 15.0          # Rib depth behind faceplate (Z = 3..18, stops 2mm ahead of A7Z @ Z=20)
GUSSET_H = 43.0          # Outer rib height above base plate (Y = 3..46, stiffens 70mm baseline)
CENTER_RIB_ARCH_Y = 13.5 # Open pass-through arch under center rib (Y = 3.0..13.5) for J5 FPC sweep

# Under-bay zip-tie anchor slot pairs (3.5 x 1.6 mm slots, 6.0 mm pair spacing)
ZIP_SLOT_W = 3.5
ZIP_SLOT_H = 1.6
ZIP_ANCHORS = (
    (-22.5, 32.0), (-22.5, 38.0),  # Left bay bridge: locks CSI-L 180-deg half-twist before J7
    (22.5, 25.0),  (22.5, 31.0),   # Right bay bridge: tacks CSI-R S-loop slack before J5
)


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


def draw_hex_pocket(ctx, cx, cy, across_flats, lw=0.20, color=C_DARK):
    """Draw a top-side hexagonal captive nut pocket around a mounting hole."""
    r_circ = across_flats / math.sqrt(3.0)
    ctx.save()
    ctx.new_path()
    for k in range(6):
        ang = math.radians(30.0 + 60.0 * k)
        vx = cx + r_circ * math.cos(ang)
        vy = cy + r_circ * math.sin(ang)
        if k == 0:
            ctx.move_to(vx, vy)
        else:
            ctx.line_to(vx, vy)
    ctx.close_path()
    set_color(ctx, color)
    ctx.set_line_width(lw)
    ctx.stroke()
    ctx.restore()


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


def dim_h(ctx, x1, x2, y_dim, y_ref1, y_ref2=None, text=None, text_offset=-0.9,
          text_x=None, size=2.0, outside=False, color=C_DIM):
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
    overshoot = 1.3

    for x, yr in ((x1, y_ref1), (x2, y_ref2)):
        sgn = 1.0 if y_dim > yr else -1.0
        if abs(y_dim - yr) > gap + 0.5:
            ctx.move_to(x, yr + sgn * gap)
            ctx.line_to(x, y_dim + sgn * overshoot)
    ctx.stroke()

    span = x2 - x1
    if outside or span < 7.0:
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
    ctx.select_font_face(FONT_SANS, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(size)
    ext = ctx.text_extents(text)
    pad = 0.45
    set_color(ctx, C_WHITE, 0.92)
    ctx.rectangle(tx - ext.width / 2.0 - pad, ty - ext.height - pad / 2.0,
                  ext.width + 2 * pad, ext.height + pad)
    ctx.fill()
    draw_text(ctx, tx, ty, text, size=size, color=color, align="center")
    ctx.restore()


def dim_v(ctx, y1, y2, x_dim, x_ref1, x_ref2=None, text=None, text_offset=-1.1,
          text_y=None, size=2.0, outside=False, color=C_DIM, horizontal_text=False):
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
    overshoot = 1.3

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
                size=1.8, color=C_DIM, dot=False):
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
    tx = x_end + (0.9 if align == "left" else -0.9)
    lh = size * 1.26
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

    ctx.save()
    set_color(ctx, C_DARK)
    ctx.set_line_width(0.22)
    ctx.rectangle(m_out, m_out, PAGE_W_MM - 2 * m_out, PAGE_H_MM - 2 * m_out)
    ctx.stroke()

    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.50)
    ctx.rectangle(m_in, m_in, PAGE_W_MM - 2 * m_in, PAGE_H_MM - 2 * m_in)
    ctx.stroke()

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
    ctx.restore()


def draw_top_plan_view(ctx, ox, oy_front):
    """
    Top Plan View (Scale 1:1).
    ox       : Page X of fixture symmetry axis (X = 0)
    oy_front : Page Y of front face (Z = 0). Rear (+Z) extends UPWARD (oy_front - Z)
               for Third-Angle Projection directly above Front Elevation.
    """
    def px(x): return ox + x
    def py(z): return oy_front - z

    a7z_z0 = A7Z_Z_CTR - A7Z_D / 2.0   # 20.0 (40-pin GPIO right near front wall!)
    a7z_z1 = A7Z_Z_CTR + A7Z_D / 2.0   # 50.0 (USB-C ports overhang Z=51.0 back edge!)

    # --- 1. Outer T-shaped fixture footprint (Front faceplate 112x3 + Base 92x48 + J7 notch) ---
    nx_r = A7Z_CSI_REAR_X + J7_NOTCH_W / 2.0   # -0.4 (clears USB-C OTG @ +4.3)
    nx_l = A7Z_CSI_REAR_X - J7_NOTCH_W / 2.0   # -14.4 (clears uHDMI @ -21.5)
    nz = BASE_D - J7_NOTCH_D                   # 49.5 (1.5 mm local setback for J7 FPC loop)

    ctx.save()
    ctx.new_path()
    ctx.move_to(px(-FRONT_W / 2), py(0))
    ctx.line_to(px(FRONT_W / 2), py(0))
    ctx.line_to(px(FRONT_W / 2), py(PLATE_T))
    ctx.line_to(px(BASE_W / 2), py(PLATE_T))
    ctx.line_to(px(BASE_W / 2), py(BASE_D - 3.0))
    ctx.arc_negative(px(BASE_W / 2 - 3.0), py(BASE_D - 3.0), 3.0, 0, -math.pi / 2)
    # Local 14.0 x 1.5 mm J7 FPC relief notch along Z = 51.0 rear edge
    ctx.line_to(px(nx_r + 1.0), py(BASE_D))
    ctx.line_to(px(nx_r), py(nz))
    ctx.line_to(px(nx_l), py(nz))
    ctx.line_to(px(nx_l - 1.0), py(BASE_D))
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

    # Front faceplate inner edge line (Z = 3.0) + R2.0 root fillet tangent line (Z = 5.0)
    ctx.move_to(px(-BASE_W / 2), py(PLATE_T))
    ctx.line_to(px(BASE_W / 2), py(PLATE_T))
    ctx.set_line_width(0.32)
    ctx.stroke()
    ctx.save()
    set_color(ctx, C_DARK)
    ctx.set_line_width(0.16)
    ctx.move_to(px(-BASE_W / 2 + GUSSET_T), py(PLATE_T + ROOT_FILLET_R))
    ctx.line_to(px(-GUSSET_T / 2), py(PLATE_T + ROOT_FILLET_R))
    ctx.move_to(px(GUSSET_T / 2), py(PLATE_T + ROOT_FILLET_R))
    ctx.line_to(px(BASE_W / 2 - GUSSET_T), py(PLATE_T + ROOT_FILLET_R))
    ctx.stroke()
    ctx.restore()

    # 3x Full-height stiffening ribs: 2x outer (X=+/-43..+/-46) + 1x center spine (X=-1.5..+1.5), Z=3..18
    for sx in (-BASE_W / 2, -GUSSET_T / 2, BASE_W / 2 - GUSSET_T):
        ctx.rectangle(px(sx), py(PLATE_T + GUSSET_D), GUSSET_T, GUSSET_D)
        set_color(ctx, C_FILL_GUSSET)
        ctx.fill_preserve()
        set_color(ctx, C_BLACK)
        ctx.set_line_width(0.28)
        ctx.stroke()

    # 2x Horizontal FPC slots through front faceplate (X = +/-35, W = 14.0, Z = 0..3) — hidden lines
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

    # --- 2. Reference 2x Radxa Camera 13M 214 (32 x 32 mm PCB + 8.5 x 8.5 x 6.4 mm VCM) ---
    ctx.save()
    for sgn in (-1, 1):
        xc = sgn * (BASELINE / 2.0)
        ctx.set_dash([1.8, 1.0])
        set_color(ctx, C_REF)
        ctx.set_line_width(0.22)
        ctx.rectangle(px(xc - CAM_W / 2), py(-CAM_STANDOFF), CAM_W, CAM_PCB_T)
        ctx.stroke()
        ctx.rectangle(px(xc - VCM_BOX / 2), py(-CAM_STANDOFF - CAM_PCB_T), VCM_BOX, VCM_H)
        ctx.stroke()
        ctx.set_dash([])
        draw_centerline(ctx, px(xc), py(4.5), px(xc), py(-13.2), lw=0.15)
    ctx.restore()

    # --- 3. Dual 5.5" (139.7 mm) 31-Pin Opposite-Side FPC Routing Paths (Under-Board) ---
    ctx.save()
    # 3a. CSI-L (X=-35) -> thru slot -> under 12mm bay -> compact rear loop @ X=-7.4 -> J7 (away from USB-C!)
    ctx.new_path()
    ctx.move_to(px(-SLOT_X), py(-2.0))
    ctx.curve_to(px(-SLOT_X), py(22.0), px(A7Z_CSI_REAR_X - 9.0), py(36.0),
                 px(A7Z_CSI_REAR_X), py(54.5))
    ctx.curve_to(px(A7Z_CSI_REAR_X + 3.0), py(56.2), px(A7Z_CSI_REAR_X), py(52.5),
                 px(A7Z_CSI_REAR_X), py(a7z_z1 - 2.0))
    set_color(ctx, C_FPC, 0.26)
    ctx.set_line_width(FPC_W_MM * 0.58)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.stroke()

    ctx.new_path()
    ctx.move_to(px(-SLOT_X), py(-2.0))
    ctx.curve_to(px(-SLOT_X), py(22.0), px(A7Z_CSI_REAR_X - 9.0), py(36.0),
                 px(A7Z_CSI_REAR_X), py(54.5))
    ctx.curve_to(px(A7Z_CSI_REAR_X + 3.0), py(56.2), px(A7Z_CSI_REAR_X), py(52.5),
                 px(A7Z_CSI_REAR_X), py(a7z_z1 - 2.0))
    set_color(ctx, C_FPC, 0.90)
    ctx.set_line_width(0.24)
    ctx.set_dash([1.6, 1.0])
    ctx.stroke()

    # 3b. CSI-R (X=+35) -> thru slot -> gentle under-board S-service-loop -> J5 Front CSI (X=+4.5, Z=20)
    ctx.set_dash([])
    ctx.new_path()
    ctx.move_to(px(SLOT_X), py(-2.0))
    ctx.curve_to(px(SLOT_X), py(23.0), px(20.0), py(41.0), px(11.0), py(38.0))
    ctx.curve_to(px(4.0), py(35.0), px(A7Z_CSI_FRONT_X), py(10.0),
                 px(A7Z_CSI_FRONT_X), py(a7z_z0 + 2.0))
    set_color(ctx, C_FPC, 0.26)
    ctx.set_line_width(FPC_W_MM * 0.58)
    ctx.stroke()

    ctx.new_path()
    ctx.move_to(px(SLOT_X), py(-2.0))
    ctx.curve_to(px(SLOT_X), py(23.0), px(20.0), py(41.0), px(11.0), py(38.0))
    ctx.curve_to(px(4.0), py(35.0), px(A7Z_CSI_FRONT_X), py(10.0),
                 px(A7Z_CSI_FRONT_X), py(a7z_z0 + 2.0))
    set_color(ctx, C_FPC, 0.90)
    ctx.set_line_width(0.24)
    ctx.set_dash([1.6, 1.0])
    ctx.stroke()
    ctx.set_dash([])
    ctx.restore()

    # --- 4. Reference Cubie A7Z v2.00 PCB (65 x 30 mm) — USB-C overhanging back, GPIO near wall ---
    ctx.save()
    draw_rounded_rect(ctx, px(-A7Z_W / 2), py(a7z_z1), A7Z_W, A7Z_D, 2.5)
    set_color(ctx, C_FILL_PCB, 0.40)
    ctx.fill_preserve()
    set_color(ctx, C_REF)
    ctx.set_line_width(0.28)
    ctx.set_dash([2.4, 1.1])
    ctx.stroke()

    # Top-side 40-pin GPIO header along FRONT long edge near wall (Z = 20.8..25.6, X = -25.5..+25.5)
    ctx.rectangle(px(-25.5), py(a7z_z0 + 5.6), 51.0, 4.8)
    set_color(ctx, C_REF, 0.65)
    ctx.set_line_width(0.20)
    ctx.set_dash([1.2, 0.8])
    ctx.stroke()

    # Backside 31-pin MIPI CSI-2 connectors (J5 front @ X=+4.5, J7 rear @ X=-7.4)
    ctx.set_dash([1.2, 0.8])
    set_color(ctx, C_FPC)
    ctx.set_line_width(0.24)
    ctx.rectangle(px(A7Z_CSI_FRONT_X - 5.5), py(a7z_z0 + 3.2), 11.0, 3.2)
    ctx.rectangle(px(A7Z_CSI_REAR_X - 5.5), py(a7z_z1), 11.0, 3.2)
    ctx.stroke()

    # Rear-edge ports overhanging back edge Z=51.0 (Micro-HDMI @ -21.5, USB-C @ +4.3, USB-C PWR @ +20.1)
    ctx.set_dash([])
    set_color(ctx, C_REF, 0.90)
    ctx.set_line_width(0.24)
    for rx, rw, rd in ((-21.5, 6.6, 5.2), (4.3, 9.0, 6.4), (20.1, 9.0, 6.4)):
        ctx.rectangle(px(rx - rw / 2), py(a7z_z1 + 1.5), rw, rd)
        set_color(ctx, C_FILL_PCB, 0.75)
        ctx.fill_preserve()
        set_color(ctx, C_REF)
        ctx.stroke()

    # Clear rear plug-in labels right behind overhanging ports
    draw_text(ctx, px(-21.5), py(a7z_z1 + 3.2), "µHDMI",
              size=1.35, color=C_REF, align="center", bold=True)
    draw_text(ctx, px(4.3), py(a7z_z1 + 3.2), "USB-C OTG",
              size=1.32, color=C_REF, align="center", bold=True)
    draw_text(ctx, px(20.1), py(a7z_z1 + 3.2), "USB-C PWR ↑",
              size=1.35, color=C_REF, align="center", bold=True)

    draw_text(ctx, px(A7Z_W / 2 + 1.8), py(A7Z_Z_CTR + 4.6), "µSD →",
              size=1.42, color=C_REF, align="left", valign="middle", bold=True)
    draw_text(ctx, px(-A7Z_W / 2 - 1.8), py(A7Z_Z_CTR + 4.6), "← PCIe",
              size=1.42, color=C_REF, align="right", valign="middle", bold=True)

    draw_text(ctx, px(-12.0), py(a7z_z0 + 3.1), "40-PIN GPIO (NEAR WALL)",
              size=1.28, color=C_REF, align="center", valign="middle", bold=True)
    draw_text(ctx, px(2.7), py(15.2), "J5 CSI",
              size=1.28, color=C_FPC, align="left", valign="middle", bold=True)
    draw_text(ctx, px(A7Z_CSI_REAR_X - 6.2), py(a7z_z1 - 1.8), "J7 CSI",
              size=1.28, color=C_FPC, align="right", valign="middle", bold=True)
    draw_text(ctx, px(3.5), py(44.2), "A7Z v2",
              size=1.42, color=C_REF, align="center", valign="middle", bold=True)

    set_color(ctx, C_WHITE, 0.88)
    ctx.rectangle(px(-14.0), py(9.2), 28.0, 3.2)
    ctx.fill()
    draw_text(ctx, px(0), py(7.6), "2× 150mm 31P FPC",
              size=1.32, color=C_FPC, align="center", valign="middle", bold=True)
    ctx.restore()

    # --- 5. Mounting Holes on Base Plate ---
    # 5a. 4x A7Z v2 M2.5 mounting holes (58.0 x 23.0 centered at Z=35.0 -> Z=23.5 & 46.5)
    for sx in (-1, 1):
        for sz in (-1, 1):
            draw_hole(ctx, px(sx * A7Z_HOLE_X / 2), py(A7Z_Z_CTR + sz * A7Z_HOLE_Z / 2),
                      A7Z_HOLE_D, centermark=True)

    # 5b. 4x Quad-Frame 30.5 x 30.5 M3 mounting holes + captive M3 hex nut pockets (centered at CG Z=28.0)
    for sx in (-1, 1):
        for sz in (-1, 1):
            hx = px(sx * QUAD_30_P / 2)
            hy = py(MOUNT_Z_CTR + sz * QUAD_30_P / 2)
            draw_hex_pocket(ctx, hx, hy, M3_NUT_AF)
            draw_hole(ctx, hx, hy, QUAD_HOLE_D, centermark=True)

    # 5c. 4x Micro-Quad 20.0 x 20.0 M3 mounting holes + captive M3 hex nut pockets (centered at CG Z=28.0)
    for sx in (-1, 1):
        for sz in (-1, 1):
            hx = px(sx * QUAD_20_P / 2)
            hy = py(MOUNT_Z_CTR + sz * QUAD_20_P / 2)
            draw_hex_pocket(ctx, hx, hy, M3_NUT_AF)
            draw_hole(ctx, hx, hy, QUAD_HOLE_D, centermark=True)

    # 5d. Center 1/4"-20 tripod / grip hole + dia 8.0 brass heat-set insert pocket (CG Z=28.0)
    draw_hole(ctx, px(0), py(MOUNT_Z_CTR), TRIPOD_INSERT_D, centermark=False,
              lw=0.20, color=C_DARK, fill=None)
    draw_hole(ctx, px(0), py(MOUNT_Z_CTR), TRIPOD_D, centermark=True)

    # 5e. 4x Under-bay zip-tie anchor slots (2 pairs of 3.5 x 1.6 mm) to tack 5.5" FPC slack
    for zx, zz in ZIP_ANCHORS:
        ctx.save()
        draw_slot(ctx, px(zx), py(zz), ZIP_SLOT_W, ZIP_SLOT_H)
        set_color(ctx, C_WHITE)
        ctx.fill_preserve()
        set_color(ctx, C_DARK)
        ctx.set_line_width(0.22)
        ctx.stroke()
        ctx.restore()

    # Symmetry & CG centerlines
    draw_centerline(ctx, px(0), py(-2.0), px(0), py(BASE_D + 2.5), lw=0.16)
    draw_centerline(ctx, px(-BASE_W / 2 - 2.5), py(MOUNT_Z_CTR),
                    px(BASE_W / 2 + 2.5), py(MOUNT_Z_CTR), lw=0.14)

    # --- 6. Dimensions for Top Plan View ---
    # Top (above rear edge Z = 51.0, clearing USB-C labels)
    dim_h(ctx, px(-BASE_W / 2), px(BASE_W / 2), py(BASE_D) - 8.2,
          py(BASE_D), text="92.0", size=1.95)
    dim_h(ctx, px(-FRONT_W / 2), px(FRONT_W / 2), py(BASE_D) - 13.4,
          py(PLATE_T), text="112.0", size=2.0)

    # Left side vertical dimensions (overall depth 51.0, A7Z center 35.0, CG mount 28.0)
    dim_v(ctx, py(BASE_D), py(0), px(-FRONT_W / 2) - 10.5,
          px(-BASE_W / 2), px(-FRONT_W / 2), text="51.0", size=2.0)
    dim_v(ctx, py(A7Z_Z_CTR), py(0), px(-FRONT_W / 2) - 5.2,
          px(-A7Z_HOLE_X / 2), px(-FRONT_W / 2), text="35.0 (A7Z)", size=1.85)

    # Right side vertical dimensions (28.0 CG mount datum, 30.5 FC & 23.0 A7Z hole pitches)
    dim_v(ctx, py(MOUNT_Z_CTR), py(0), px(FRONT_W / 2) + 3.6,
          px(BASE_W / 2), px(FRONT_W / 2), text="28.0", size=1.85)
    dim_v(ctx, py(A7Z_Z_CTR + A7Z_HOLE_Z / 2), py(A7Z_Z_CTR - A7Z_HOLE_Z / 2),
          px(FRONT_W / 2) + 8.6, px(A7Z_HOLE_X / 2), text="23.0", size=1.85)
    dim_v(ctx, py(MOUNT_Z_CTR + QUAD_30_P / 2), py(MOUNT_Z_CTR - QUAD_30_P / 2),
          px(FRONT_W / 2) + 13.6, px(QUAD_30_P / 2), text="30.5", size=1.85)

    # Bottom horizontal dimensions (20.0 & 30.5 fit cleanly between cameras; 58.0 below VCM tips)
    dim_h(ctx, px(-QUAD_20_P / 2), px(QUAD_20_P / 2), py(0) + 4.8,
          py(MOUNT_Z_CTR - QUAD_20_P / 2), text="20.0", size=1.85)
    dim_h(ctx, px(-QUAD_30_P / 2), px(QUAD_30_P / 2), py(0) + 9.4,
          py(MOUNT_Z_CTR - QUAD_30_P / 2), text="30.5", size=1.85)
    dim_h(ctx, px(-A7Z_HOLE_X / 2), px(A7Z_HOLE_X / 2), py(0) + 15.2,
          py(A7Z_Z_CTR - A7Z_HOLE_Z / 2), text="58.0 (A7Z M2.5)", size=1.9)

    # Right-margin hole callout leaders (zero crossings)
    draw_leader(ctx, px(QUAD_30_P / 2) + 1.6, py(MOUNT_Z_CTR + QUAD_30_P / 2) - 1.2,
                px(FRONT_W / 2 + 16.0), py(BASE_D + 2.0), px(FRONT_W / 2 + 18.0),
                ["8× Ø3.2 + M3 HEX TRAP", "(5.6 AF×1.8 DP, 30.5/20)"], size=1.48)
    draw_leader(ctx, px(A7Z_HOLE_X / 2) + 1.1, py(A7Z_Z_CTR - A7Z_HOLE_Z / 2) + 0.8,
                px(FRONT_W / 2 + 16.0), py(14.0), px(FRONT_W / 2 + 18.0),
                ["4× Ø2.8 THRU + ZIP SLOTS", "(M2.5 A7Z & 4× 3.5×1.6)"], size=1.48)
    draw_leader(ctx, px(0) + TRIPOD_INSERT_D / 2 * 0.707, py(MOUNT_Z_CTR) + TRIPOD_INSERT_D / 2 * 0.707,
                px(FRONT_W / 2 + 16.0), py(2.0), px(FRONT_W / 2 + 18.0),
                ["1/4\"-20 HEAT-SET (Ø8.0)", "CAPTIVE CG TRIPOD"], size=1.48)

    draw_text(ctx, ox, py(0) + 20.5,
              "TOP PLAN VIEW — REAR USB-C POWER & FRONT 40-PIN GPIO  (SCALE 1:1)",
              size=2.2, bold=True, color=C_BLACK, align="center")


def draw_front_elevation(ctx, ox, oy_bot):
    """
    Front Elevation (Scale 1:1).
    ox     : Page X of fixture symmetry axis (X = 0)
    oy_bot : Page Y of bottom face (Y = 0). Height (+Y) extends UPWARD (oy_bot - Y).
    """
    def px(x): return ox + x
    def py(y): return oy_bot - y

    # --- 1. Front Faceplate (112 x 46 mm, R4 top corners) ---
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

    # Hidden line for horizontal base plate top surface (Y = 3.0) + R2.0 root fillet (Y = 5.0)
    ctx.set_dash([2.0, 1.2])
    set_color(ctx, C_DARK)
    ctx.set_line_width(0.22)
    ctx.move_to(px(-BASE_W / 2), py(PLATE_T))
    ctx.line_to(px(BASE_W / 2), py(PLATE_T))
    # Hidden lines for 2x full-height outer ribs + 1x arched center rib (open Y = 3..13.5 for J5 FPC)
    for sx in (-BASE_W / 2, BASE_W / 2 - GUSSET_T):
        ctx.rectangle(px(sx), py(PLATE_T + GUSSET_H), GUSSET_T, GUSSET_H)
    ctx.rectangle(px(-GUSSET_T / 2), py(FRONT_H), GUSSET_T, FRONT_H - CENTER_RIB_ARCH_Y)
    ctx.stroke()
    ctx.set_dash([])
    ctx.restore()

    # --- 2. Reference 2x Radxa Camera 13M 214 (32.0 x 32.0 mm PCB, 28.0 x 28.0 M2) ---
    for sgn in (-1, 1):
        xc = sgn * (BASELINE / 2.0)
        ctx.save()
        draw_rounded_rect(ctx, px(xc - CAM_W / 2), py(OPT_Y + CAM_H / 2), CAM_W, CAM_H, 2.0)
        set_color(ctx, C_FILL_PCB, 0.45)
        ctx.fill_preserve()
        set_color(ctx, C_REF)
        ctx.set_line_width(0.24)
        ctx.set_dash([2.2, 1.0])
        ctx.stroke()

        # Reference 8.5 x 8.5 mm AF VCM square outline inside dia 13.0 aperture
        ctx.rectangle(px(xc - VCM_BOX / 2), py(OPT_Y + VCM_BOX / 2), VCM_BOX, VCM_BOX)
        ctx.set_line_width(0.18)
        ctx.set_dash([1.2, 0.8])
        ctx.stroke()

        # Reference rear-bottom 31-pin horizontal FPC connector (11 x 2.6 mm)
        ctx.rectangle(px(xc - 5.5), py(OPT_Y - 11.7), 11.0, 2.6)
        set_color(ctx, C_FPC, 0.8)
        ctx.stroke()
        ctx.set_dash([])
        ctx.restore()

        # Faceplate VCM / optical clearance aperture (dia 13.0 THRU)
        draw_hole(ctx, px(xc), py(OPT_Y), LENS_D, centermark=True, lw=0.32)

        # 4x M2.0 corner mounting holes (28.0 x 28.0 mm square pattern)
        for hx in (-1, 1):
            for hy in (-1, 1):
                draw_hole(ctx, px(xc + hx * CAM_HOLE_X / 2),
                          py(OPT_Y + hy * CAM_HOLE_Y / 2),
                          CAM_HOLE_D, centermark=True, lw=0.26)

        draw_text(ctx, px(xc), py(OPT_Y + CAM_H / 2 - 2.6),
                  "CSI-L (13M 214)" if sgn < 0 else "CSI-R (13M 214)",
                  size=1.65, bold=True, color=C_REF, align="center", valign="middle")

    # --- 3. 2x Horizontal 31-Pin FPC Slots (14.0 x 4.0 mm at X = +/-35.0, Y = 7.5) ---
    for sgn in (-1, 1):
        xc = sgn * SLOT_X
        ctx.save()
        draw_slot(ctx, px(xc), py(SLOT_Y), SLOT_W, SLOT_H)
        set_color(ctx, C_WHITE)
        ctx.fill_preserve()
        set_color(ctx, C_BLACK)
        ctx.set_line_width(0.32)
        ctx.stroke()
        ctx.restore()
        draw_centermark(ctx, px(xc), py(SLOT_Y), 2.0, ext=1.2)

    # Centerlines: optical horizon (Y = 28.0) & symmetry axis (X = 0)
    draw_centerline(ctx, px(-FRONT_W / 2 - 2.5), py(OPT_Y),
                    px(FRONT_W / 2 + 2.5), py(OPT_Y), lw=0.15)
    draw_centerline(ctx, px(0), py(-2.0), px(0), py(FRONT_H + 2.5), lw=0.16)

    # --- 4. Dimensions for Front Elevation ---
    dim_h(ctx, px(-BASELINE / 2), px(BASELINE / 2), py(FRONT_H) - 9.2,
          py(OPT_Y + CAM_H / 2), text="70.0  OPTICAL BASELINE (CO-PLANAR)", size=2.05)
    dim_h(ctx, px(-BASELINE / 2 - CAM_HOLE_X / 2), px(-BASELINE / 2 + CAM_HOLE_X / 2),
          py(FRONT_H) - 4.2, py(OPT_Y + CAM_HOLE_Y / 2), text="28.0", size=1.9)

    dim_v(ctx, py(FRONT_H), py(0), px(-FRONT_W / 2) - 9.5,
          px(-FRONT_W / 2), text="46.0", size=2.0)
    dim_v(ctx, py(OPT_Y), py(0), px(-FRONT_W / 2) - 4.0,
          px(-FRONT_W / 2), text="28.0", size=1.9)

    dim_v(ctx, py(OPT_Y + CAM_H / 2), py(OPT_Y - CAM_H / 2),
          px(FRONT_W / 2) + 9.2, px(BASELINE / 2 + CAM_W / 2), text="32.0", size=1.95)
    dim_v(ctx, py(OPT_Y + CAM_HOLE_Y / 2), py(OPT_Y - CAM_HOLE_Y / 2),
          px(FRONT_W / 2) + 3.8, px(BASELINE / 2 + CAM_HOLE_X / 2), text="28.0", size=1.9)

    dim_h(ctx, px(-BASELINE / 2 - CAM_W / 2), px(-BASELINE / 2 + CAM_W / 2),
          py(0) + 5.0, py(OPT_Y - CAM_H / 2), text="32.0 (13M 214 PCB)", size=1.8)

    draw_leader(ctx, px(BASELINE / 2) + LENS_D / 2 * 0.707, py(OPT_Y) + LENS_D / 2 * 0.707,
                px(BASELINE / 2 + 13.5), py(0) + 5.2, px(BASELINE / 2 + 16.5),
                ["2× Ø13.0 THRU", "(8.5×8.5 VCM CLEAR)"], size=1.55)
    draw_leader(ctx, px(BASELINE / 2 - CAM_HOLE_X / 2), py(OPT_Y - CAM_HOLE_Y / 2) + 1.1,
                px(12.5), py(0) + 5.0, px(10.0),
                ["8× Ø2.2 THRU (M2.0, 28×28)"], size=1.55)
    draw_leader(ctx, px(SLOT_X - 3.0), py(SLOT_Y) + SLOT_H / 2,
                px(19.0), py(0) + 11.2, px(16.0),
                ["2× 16.0×6.0 HORIZ. SLOT @ Y=8.0", "31P FPC PASS-THRU (R3.0 + CHAMFER)"], size=1.50)

    draw_text(ctx, ox, py(0) + 17.6,
              "FRONT ELEVATION — 2× RADXA CAMERA 13M 214 FACEPLATE  (SCALE 1:1)",
              size=2.2, bold=True, color=C_BLACK, align="center")


def draw_side_profile(ctx, ox_front, oy_bot):
    """
    Right Side Profile / Stackup View (Scale 1:1).
    ox_front : Page X of front face (Z = 0). Rear (+Z) extends RIGHT (ox_front + Z).
    oy_bot   : Page Y of bottom face (Y = 0). Height (+Y) extends UPWARD (oy_bot - Y).
    """
    def px(z): return ox_front + z
    def py(y): return oy_bot - y

    # --- 1. L-Bracket Cross-Section (Front wall Z=0..3, Y=0..46; Base Z=0..51, Y=0..3; R2.0 root + R1.5 rear) ---
    ctx.save()
    ctx.new_path()
    ctx.move_to(px(0), py(0))
    ctx.line_to(px(BASE_D), py(0))
    ctx.line_to(px(BASE_D), py(PLATE_T - REAR_EDGE_R))
    # R1.5 upper rear deck roundover at (Z = 51.0, Y = 3.0) to protect CSI-L FPC
    ctx.arc_negative(px(BASE_D - REAR_EDGE_R), py(PLATE_T - REAR_EDGE_R),
                     REAR_EDGE_R, 0, -math.pi / 2)
    ctx.line_to(px(PLATE_T + ROOT_FILLET_R), py(PLATE_T))
    # R2.0 inner root fillet at (Z = 3.0, Y = 3.0) stopping @ Y = 5.0 below Y = 5.5 FPC slot
    ctx.arc(px(PLATE_T + ROOT_FILLET_R), py(PLATE_T + ROOT_FILLET_R),
            ROOT_FILLET_R, math.pi / 2, math.pi)
    ctx.line_to(px(PLATE_T), py(FRONT_H))
    ctx.line_to(px(0), py(FRONT_H))
    ctx.close_path()
    set_color(ctx, C_FILL_PLATE)
    ctx.fill_preserve()
    ctx.save()
    ctx.clip_preserve()
    draw_hatching(ctx, px(0), py(FRONT_H), BASE_D, FRONT_H, spacing=1.8)
    ctx.restore()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.42)
    ctx.stroke()

    # FPC horizontal slot cut through front wall (Y = 5.5..9.5)
    ctx.rectangle(px(0), py(SLOT_Y + SLOT_H / 2), PLATE_T, SLOT_H)
    set_color(ctx, C_WHITE)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.24)
    ctx.stroke()

    # Full-height stiffening rib (2x outer + 1x center spine: Z = 3..18, Y = 3..46)
    ctx.new_path()
    ctx.move_to(px(PLATE_T + ROOT_FILLET_R), py(PLATE_T))
    ctx.line_to(px(PLATE_T + GUSSET_D), py(PLATE_T))
    ctx.line_to(px(PLATE_T), py(FRONT_H))
    ctx.line_to(px(PLATE_T), py(PLATE_T + ROOT_FILLET_R))
    ctx.arc_negative(px(PLATE_T + ROOT_FILLET_R), py(PLATE_T + ROOT_FILLET_R),
                     ROOT_FILLET_R, math.pi, math.pi / 2)
    ctx.close_path()
    set_color(ctx, C_FILL_GUSSET, 0.7)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.32)
    ctx.stroke()
    # Center rib pass-through arch line (dashed @ Y = 13.5, open Y = 3..13.5 for J5 FPC sweep)
    ctx.set_dash([1.6, 1.0])
    set_color(ctx, C_FPC, 0.90)
    ctx.set_line_width(0.24)
    ctx.move_to(px(PLATE_T), py(CENTER_RIB_ARCH_Y))
    ctx.line_to(px(PLATE_T + GUSSET_D * (FRONT_H - CENTER_RIB_ARCH_Y) / GUSSET_H), py(CENTER_RIB_ARCH_Y))
    ctx.stroke()
    ctx.set_dash([])
    draw_text(ctx, px(PLATE_T + 5.2), py(PLATE_T + 18.0), "2× RIB",
              size=1.35, color=C_DARK, align="center", valign="middle")
    draw_text(ctx, px(PLATE_T + 5.2), py(PLATE_T + 15.2), "+ARCH",
              size=1.25, color=C_FPC, align="center", valign="middle", bold=True)
    ctx.restore()

    # --- 2. Reference Radxa Camera 13M 214 (32 x 32 PCB + 4 mm M2 Standoffs + 6.4 mm VCM) ---
    ctx.save()
    set_color(ctx, C_REF)
    ctx.set_line_width(0.24)
    for hy in (-CAM_HOLE_Y / 2, CAM_HOLE_Y / 2):
        ctx.rectangle(px(-CAM_STANDOFF), py(OPT_Y + hy + 1.4), CAM_STANDOFF, 2.8)
        set_color(ctx, C_FILL_PCB)
        ctx.fill_preserve()
        set_color(ctx, C_REF)
        ctx.stroke()

    ctx.rectangle(px(-CAM_STANDOFF - CAM_PCB_T), py(OPT_Y + CAM_H / 2), CAM_PCB_T, CAM_H)
    set_color(ctx, C_FILL_PCB)
    ctx.fill_preserve()
    set_color(ctx, C_REF)
    ctx.stroke()

    ctx.rectangle(px(-CAM_STANDOFF - CAM_PCB_T - VCM_H), py(OPT_Y + VCM_BOX / 2),
                  VCM_H, VCM_BOX)
    set_color(ctx, C_FILL_PCB, 0.65)
    ctx.fill_preserve()
    set_color(ctx, C_REF)
    ctx.stroke()

    # Front-mounted 31-pin horizontal FPC connector on Camera 13M 214 PCB
    ctx.rectangle(px(-CAM_STANDOFF - CAM_PCB_T - 1.4), py(OPT_Y - 11.7), 1.4, 2.6)
    set_color(ctx, C_FPC, 0.5)
    ctx.fill_preserve()
    set_color(ctx, C_FPC)
    ctx.stroke()

    draw_centerline(ctx, px(-14.5), py(OPT_Y), px(6.5), py(OPT_Y), lw=0.15)
    ctx.restore()

    # --- 3. Reference Cubie A7Z v2 + 12 mm M2.5 Standoffs + Flush Rear USB-C + 40-Pin GPIO ---
    a7z_z0 = A7Z_Z_CTR - A7Z_D / 2.0   # 20.0
    a7z_z1 = A7Z_Z_CTR + A7Z_D / 2.0   # 50.0
    pcb_y0 = PLATE_T + A7Z_STANDOFF    # 15.0
    pcb_y1 = pcb_y0 + A7Z_PCB_T        # 16.6

    ctx.save()
    # 2x M2.5x12 mm standoffs (at Z = 23.5 and 46.5)
    for hz in (A7Z_Z_CTR - A7Z_HOLE_Z / 2, A7Z_Z_CTR + A7Z_HOLE_Z / 2):
        ctx.rectangle(px(hz - 2.2), py(pcb_y0), 4.4, A7Z_STANDOFF)
        set_color(ctx, C_FILL_PCB)
        ctx.fill_preserve()
        set_color(ctx, C_REF)
        ctx.set_line_width(0.24)
        ctx.stroke()

    # A7Z v2 PCB (30 x 1.6 mm at Z = 20.0..50.0)
    ctx.rectangle(px(a7z_z0), py(pcb_y1), A7Z_D, A7Z_PCB_T)
    set_color(ctx, C_REF, 0.28)
    ctx.fill_preserve()
    set_color(ctx, C_REF)
    ctx.set_line_width(0.30)
    ctx.stroke()

    # Front 40-pin GPIO header pins near front wall (Z = 20.8..25.6, pins 8.5 mm tall)
    ctx.rectangle(px(a7z_z0 + 0.8), py(pcb_y1 + 2.5), 4.8, 2.5)
    set_color(ctx, C_DARK, 0.7)
    ctx.fill_preserve()
    ctx.stroke()
    for pz in (a7z_z0 + 2.0, a7z_z0 + 4.4):
        ctx.move_to(px(pz), py(pcb_y1 + 2.5))
        ctx.line_to(px(pz), py(pcb_y1 + 8.5))
    set_color(ctx, C_REF)
    ctx.set_line_width(0.35)
    ctx.stroke()
    draw_text(ctx, px(a7z_z0 + 3.2), py(pcb_y1 + 10.2), "40P",
              size=1.35, color=C_REF, align="center", bold=True)

    # Rear USB-C power port overhanging Z = 51.0 back edge (Z = 44.0..51.4, ZERO plate beneath!)
    ctx.rectangle(px(a7z_z1 - 6.0), py(pcb_y1 + 3.2), 7.4, 3.2)
    set_color(ctx, C_FILL_PCB, 0.9)
    ctx.fill_preserve()
    set_color(ctx, C_REF)
    ctx.set_line_width(0.26)
    ctx.stroke()

    # Dashed reference USB-C power plug boot plugging cleanly into rear edge!
    ctx.set_dash([1.4, 0.9])
    ctx.rectangle(px(a7z_z1 + 1.4), py(pcb_y1 + 4.8), 11.0, 6.4)
    set_color(ctx, C_REF, 0.75)
    ctx.set_line_width(0.20)
    ctx.stroke()
    ctx.set_dash([])
    draw_text(ctx, px(a7z_z1 + 6.9), py(pcb_y1 + 1.6), "USB-C",
              size=1.30, color=C_REF, align="center", valign="middle", bold=True)
    draw_text(ctx, px(a7z_z1 + 6.9), py(pcb_y1 + 8.2), "PLUG CLEAR",
              size=1.30, color=C_REF, align="center", bold=True)

    # Dual backside 31-pin MIPI CSI-2 connectors (J5 front @ Z=20..23.5, J7 rear @ Z=46.5..50)
    for cz in (a7z_z0 + 0.3, a7z_z1 - 3.8):
        ctx.rectangle(px(cz), py(pcb_y0), 3.5, 1.8)
        set_color(ctx, C_FPC, 0.40)
        ctx.fill_preserve()
        set_color(ctx, C_FPC)
        ctx.set_line_width(0.22)
        ctx.stroke()

    # 150 mm FPC Path 1 (solid, X=-7.4 away from USB-C): front ZIF -> wrap -> slot -> 15mm bay -> J7
    ctx.new_path()
    ctx.move_to(px(-CAM_STANDOFF - CAM_PCB_T - 0.7), py(OPT_Y - 14.3))
    ctx.curve_to(px(-CAM_STANDOFF - CAM_PCB_T - 1.5), py(SLOT_Y), px(-1.0), py(SLOT_Y),
                 px(PLATE_T + 2.0), py(SLOT_Y))
    ctx.curve_to(px(20.0), py(5.5), px(42.0), py(5.5), px(51.5), py(7.6))
    ctx.curve_to(px(55.5), py(9.2), px(55.5), py(pcb_y0 - 1.4), px(a7z_z1 - 0.3), py(pcb_y0 - 1.2))
    set_color(ctx, C_FPC)
    ctx.set_line_width(0.52)
    ctx.stroke()

    # 150 mm FPC Path 2 (dashed): slot -> under center-rib arch -> 15mm bay S-fold -> J5 front CSI
    ctx.new_path()
    ctx.move_to(px(PLATE_T + 2.0), py(SLOT_Y + 0.5))
    ctx.curve_to(px(16.0), py(9.2), px(40.0), py(9.2), px(40.0), py(12.6))
    ctx.curve_to(px(40.0), py(15.6), px(13.0), py(16.2), px(a7z_z0 + 0.3), py(pcb_y0 - 1.2))
    set_color(ctx, C_FPC, 0.85)
    ctx.set_line_width(0.40)
    ctx.set_dash([2.0, 1.0])
    ctx.stroke()
    ctx.set_dash([])

    # Heatsink (10 mm) + optional 30x30 Fan (7 mm) dashed clearance envelope
    ctx.rectangle(px(a7z_z0 + 7.0), py(pcb_y1 + HS_FAN_H), 17.0, HS_FAN_H)
    set_color(ctx, C_FILL_PCB, 0.32)
    ctx.fill_preserve()
    set_color(ctx, C_REF)
    ctx.set_line_width(0.22)
    ctx.set_dash([2.0, 1.0])
    ctx.stroke()
    ctx.move_to(px(a7z_z0 + 7.0), py(pcb_y1 + 10.0))
    ctx.line_to(px(a7z_z0 + 24.0), py(pcb_y1 + 10.0))
    ctx.stroke()
    ctx.set_dash([])

    draw_text(ctx, px(a7z_z0 + 15.5), py(pcb_y1 + 5.0), "10mm HS",
              size=1.35, color=C_REF, align="center", valign="middle")
    draw_text(ctx, px(a7z_z0 + 15.5), py(pcb_y1 + 13.5), "OPT. FAN",
              size=1.35, color=C_REF, align="center", valign="middle")
    draw_text(ctx, px(a7z_z0 + 12.5), py(11.8), "15mm FPC BAY",
              size=1.30, color=C_FPC, align="center", valign="middle", bold=True)
    ctx.restore()

    # --- 4. Dimensions for Side Profile ---
    dim_h(ctx, px(0), px(BASE_D), py(FRONT_H) - 9.5,
          py(FRONT_H), py(PLATE_T), text="51.0", size=1.95)
    dim_h(ctx, px(PLATE_T), px(a7z_z0), py(FRONT_H) - 4.2,
          py(FRONT_H), py(pcb_y1 + 8.5), text="17.0", size=1.8)
    dim_h(ctx, px(a7z_z0), px(a7z_z1), py(FRONT_H) - 4.2,
          py(pcb_y1 + HS_FAN_H), py(pcb_y1 + 3.2), text="30.0 (A7Z)", size=1.8)

    # Right vertical stackup dimensions (placed past USB-C reference plug at Z = 65+)
    dim_v(ctx, py(pcb_y0), py(PLATE_T), px(BASE_D) + 15.5,
          px(BASE_D), text="15.0", size=1.8, horizontal_text=True, text_offset=1.4)
    dim_v(ctx, py(pcb_y1 + HS_FAN_H), py(pcb_y1), px(BASE_D) + 15.5,
          px(a7z_z0 + 24.0), text="17.0", size=1.8, horizontal_text=True, text_offset=1.4)
    dim_v(ctx, py(FRONT_H), py(0), px(BASE_D) + 26.5,
          px(PLATE_T), px(BASE_D), text="46.0", size=1.95)

    # Bottom horizontal: 4.0 camera standoff + 3.0 wall thickness
    dim_h(ctx, px(-CAM_STANDOFF), px(0), py(0) + 4.8,
          py(OPT_Y - CAM_H / 2), py(0), text="4.0", size=1.75, outside=True,
          text_x=px(-CAM_STANDOFF - 5.5), text_offset=0.6)
    draw_leader(ctx, px(BASE_D - 1.2), py(PLATE_T - 0.4),
                px(BASE_D - 1.0), py(0) + 5.2, px(BASE_D + 2.5),
                ["3.0 WALL • R2.0 ROOT / R1.5 REAR"], size=1.48)

    draw_text(ctx, px(-CAM_STANDOFF - 5.2), py(OPT_Y + CAM_H / 2 + 2.0), "13M 214",
              size=1.55, color=C_REF, align="center", bold=True)
    draw_text(ctx, px(BASE_D / 2 + 4.0), py(0) + 11.2,
              "RIGHT SIDE PROFILE — REAR USB-C & 150mm FPC BAY  (SCALE 1:1)",
              size=2.1, bold=True, color=C_BLACK, align="center")


def draw_bom_and_notes(ctx, x, y, w, h):
    """BOM / Fastener Schedule Table + Fabrication Notes."""
    ctx.save()
    bom_h = 40.5
    ctx.rectangle(x, y, w, bom_h)
    set_color(ctx, C_WHITE)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.32)
    ctx.stroke()

    hdr_h = 4.5
    ctx.rectangle(x, y, w, hdr_h)
    set_color(ctx, C_FILL_TITLE)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.24)
    ctx.stroke()
    draw_text(ctx, x + w / 2, y + hdr_h / 2, "BILL OF MATERIALS & FASTENER SCHEDULE",
              size=1.95, bold=True, align="center", valign="middle")

    col_x = [x, x + 7.5, x + 15.0, x + 72.5, x + w]
    headers = ["#", "QTY", "COMPONENT / FASTENER", "SPEC / LOCATION"]
    rows = [
        ("1", "1", "Stereo Camera Fixture Bracket (Rev 2.3)", "3.0mm PETG / CF-PLA"),
        ("2", "2", "Radxa Camera 13M 214 (IMX214, 32×32mm)", "28×28 M2, Front ZIF"),
        ("3", "2", "Radxa 31-Pin 0.3mm Opposite-Side FPC", "150mm + 2× Zip-Tie"),
        ("4", "1", "Radxa Cubie A7Z v2.00 SBC (65×30mm)", "USB-C Flush Back, 40P Wall"),
        ("5", "8", "M2×4 Standoff + M2×6 SHCS + Nylon Wsh", "×16 Wsh (Protects Cam PCB)"),
        ("6", "4", "M2.5×15mm Standoff + M2.5×6 Screw (×8)", "A7Z v2 (15mm FPC Bay)"),
        ("7", "8", "M3 Nut (5.6 AF Trap) + 1/4\"-20 Insert", "Captive FC & Ø8.0 CG Tripod"),
    ]

    sub_h = 4.0
    row_h = (bom_h - hdr_h - sub_h) / len(rows)

    y_sub = y + hdr_h
    ctx.rectangle(x, y_sub, w, sub_h)
    set_color(ctx, (0.97, 0.98, 0.99))
    ctx.fill_preserve()
    set_color(ctx, C_DARK)
    ctx.set_line_width(0.18)
    ctx.stroke()
    for i, htxt in enumerate(headers):
        cx = (col_x[i] + col_x[i + 1]) / 2.0 if i < 2 else col_x[i] + 1.1
        al = "center" if i < 2 else "left"
        draw_text(ctx, cx, y_sub + sub_h / 2.0, htxt, size=1.55, bold=True,
                  color=C_DARK, align=al, valign="middle")

    for r_idx, r in enumerate(rows):
        ry = y_sub + sub_h + r_idx * row_h
        ctx.move_to(x, ry)
        ctx.line_to(x + w, ry)
        set_color(ctx, C_GRID)
        ctx.set_line_width(0.14)
        ctx.stroke()
        for i, val in enumerate(r):
            cx = (col_x[i] + col_x[i + 1]) / 2.0 if i < 2 else col_x[i] + 1.1
            al = "center" if i < 2 else "left"
            draw_text(ctx, cx, ry + row_h / 2.0, val, size=1.52,
                      color=C_BLACK, align=al, valign="middle")

    set_color(ctx, C_DARK)
    ctx.set_line_width(0.16)
    for cx in col_x[1:-1]:
        ctx.move_to(cx, y_sub)
        ctx.line_to(cx, y + bom_h)
    ctx.stroke()

    # --- Fabrication & Assembly Notes ---
    ny = y + bom_h + 2.2
    nh = h - bom_h - 2.2
    ctx.rectangle(x, ny, w, nh)
    set_color(ctx, C_WHITE)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.32)
    ctx.stroke()

    draw_text(ctx, x + 1.8, ny + 3.2, "FABRICATION & 150mm FPC ROUTING NOTES:", size=1.75,
              bold=True, color=C_BLACK)
    notes = [
        "1. 3D PRINT: PETG / CF-PLA, 3.0mm wall, 4 perimeters, ≥40% gyroid; print flat on Y=0;",
        "   2× full outer ribs + arched center rib (open Y=3..13.5) let J5 FPC sweep flat under A7Z.",
        "2. FRONT-ZIF THREADING: Enlarged 16×6mm slots @ Y=8.0 (R3 ends, R2 front/rear chamfer)",
        "   clear front-mounted 13M 214 ZIF wrap without creasing; use M2×4 standoffs + nylon wsh.",
        "3. 150mm 31P FPC BAY: 15mm A7Z standoffs + R1.5 rear edge + 14×1.5mm J7 notch absorb",
        "   150mm slack flat under board (clear of 40P GPIO); tack to 4× 3.5×1.6mm zip-tie slots.",
        "4. CAPTIVE UNDER-BAY MOUNTS: Press M3 nuts into 8× top hex traps (5.6 AF×1.8mm) and",
        "   1/4\"-20 heat-set insert (Ø8.0) BEFORE bolting A7Z v2 onto 15mm M2.5 standoffs.",
    ]
    for i, n in enumerate(notes):
        draw_text(ctx, x + 1.8, ny + 6.3 + i * 2.85, n, size=1.42, color=C_DARK)
    ctx.restore()


def draw_third_angle_symbol(ctx, cx, cy, scale=1.0):
    """Standard ISO / ASME Third-Angle Projection symbol."""
    ctx.save()
    set_color(ctx, C_DARK)
    ctx.set_line_width(0.22)
    r_out = 2.6 * scale
    r_in = 1.3 * scale
    c1x = cx - 4.2 * scale
    ctx.arc(c1x, cy, r_out, 0, 2 * math.pi)
    ctx.stroke()
    ctx.arc(c1x, cy, r_in, 0, 2 * math.pi)
    ctx.stroke()
    ctx.set_line_width(0.12)
    ctx.move_to(c1x - r_out - 1.0, cy)
    ctx.line_to(c1x + r_out + 1.0, cy)
    ctx.move_to(c1x, cy - r_out - 1.0)
    ctx.line_to(c1x, cy + r_out + 1.0)
    ctx.stroke()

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

    r1_h = 11.5
    ctx.rectangle(x, y, w, r1_h)
    set_color(ctx, C_FILL_TITLE)
    ctx.fill_preserve()
    set_color(ctx, C_BLACK)
    ctx.set_line_width(0.30)
    ctx.stroke()
    draw_text(ctx, x + w / 2, y + 4.3, "CUBIE A7Z v2 INDOOR STEREO CAMERA TEST FIXTURE",
              size=2.5, bold=True, color=C_BLACK, align="center", valign="middle")
    draw_text(ctx, x + w / 2, y + 8.6,
              "70.0mm BASELINE • 2× RADXA CAMERA 13M 214 (32×32) • 2× 150mm 31P FPC",
              size=1.60, color=C_DARK, align="center", valign="middle")

    r2_y = y + r1_h
    r2_h = 11.0
    ctx.move_to(x, r2_y + r2_h)
    ctx.line_to(x + w, r2_y + r2_h)
    c1 = x + 45.5
    c2 = x + 83.5
    ctx.move_to(c1, r2_y)
    ctx.line_to(c1, y + h)
    ctx.move_to(c2, r2_y)
    ctx.line_to(c2, y + h)
    ctx.set_line_width(0.24)
    ctx.stroke()

    draw_text(ctx, x + 1.8, r2_y + 2.6, "MATERIAL", size=1.4, bold=True, color=C_DARK)
    draw_text(ctx, x + 1.8, r2_y + 6.0, "PETG / CF-PLA (3.0 mm)", size=1.75, bold=True)
    draw_text(ctx, x + 1.8, r2_y + 9.0, "ALT: 6061-T6 Al / FR4 (2.0 mm)", size=1.50, color=C_DARK)

    draw_text(ctx, c1 + 1.8, r2_y + 2.6, "UNLESS OTHERWISE SPECIFIED", size=1.32, bold=True, color=C_DARK)
    draw_text(ctx, c1 + 1.8, r2_y + 6.0, "UNITS: MILLIMETERS (mm)", size=1.65, bold=True)
    draw_text(ctx, c1 + 1.8, r2_y + 9.0, "TOLERANCE: ±0.15 mm  /  ±0.5°", size=1.55, color=C_DARK)

    draw_text(ctx, (c2 + x + w) / 2, r2_y + 2.4, "THIRD-ANGLE PROJ.", size=1.30,
              bold=True, color=C_DARK, align="center")
    draw_third_angle_symbol(ctx, (c2 + x + w) / 2, r2_y + 7.8, scale=0.75)

    r3_y = r2_y + r2_h
    c3 = x + 64.5
    c4 = x + 100.5
    ctx.move_to(c3, r3_y)
    ctx.line_to(c3, y + h)
    ctx.move_to(c4, r3_y)
    ctx.line_to(c4, y + h)
    ctx.stroke()

    draw_text(ctx, x + 1.8, r3_y + 2.8, "DRAWING NO.", size=1.32, bold=True, color=C_DARK)
    draw_text(ctx, x + 1.8, r3_y + 7.2, "A7Z-STEREO-FIX-002", size=2.05, bold=True, font=FONT_MONO)

    draw_text(ctx, c1 + 1.8, r3_y + 2.8, "SCALE", size=1.32, bold=True, color=C_DARK)
    draw_text(ctx, c1 + 1.8, r3_y + 7.2, "1 : 1 (A4)", size=1.95, bold=True)

    draw_text(ctx, c3 + 1.8, r3_y + 2.8, "DATE", size=1.32, bold=True, color=C_DARK)
    draw_text(ctx, c3 + 1.8, r3_y + 7.2, "2026-12-14", size=1.80, bold=True)

    draw_text(ctx, c2 + 1.8, r3_y + 2.8, "REV", size=1.32, bold=True, color=C_DARK)
    draw_text(ctx, c2 + 1.8, r3_y + 7.2, "2.3", size=2.05, bold=True)

    draw_text(ctx, c4 + 1.8, r3_y + 2.8, "SHEET", size=1.32, bold=True, color=C_DARK)
    draw_text(ctx, c4 + 1.8, r3_y + 7.2, "1 OF 1", size=1.85, bold=True)
    ctx.restore()


def generate_pdf(out_path):
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    surface = cairo.PDFSurface(out_path, PAGE_W_MM * MM_TO_PT, PAGE_H_MM * MM_TO_PT)
    ctx = cairo.Context(surface)
    ctx.scale(MM_TO_PT, MM_TO_PT)

    set_color(ctx, C_WHITE)
    ctx.rectangle(0, 0, PAGE_W_MM, PAGE_H_MM)
    ctx.fill()

    # 1. Engineering border + zone grid
    draw_sheet_border(ctx)

    # 2. Top Plan View (Top-Left, Third-Angle Projection aligned with Front Elevation)
    left_cx = 83.5
    draw_top_plan_view(ctx, ox=left_cx, oy_front=86.0)

    # 3. Front Elevation (Bottom-Left, directly below Top Plan View)
    draw_front_elevation(ctx, ox=left_cx, oy_bot=177.5)

    # 4. Right Side Profile (Top-Right)
    draw_side_profile(ctx, ox_front=196.0, oy_bot=74.5)

    # 5. BOM & Fabrication Notes (Middle-Right)
    draw_bom_and_notes(ctx, x=170.0, y=90.5, w=117.0, h=73.5)

    # 6. Title Block (Bottom-Right)
    draw_title_block(ctx, x=170.0, y=166.0, w=117.0, h=34.0)

    surface.show_page()
    surface.finish()
    print(f"Generated: {out_path} ({os.path.getsize(out_path)} bytes)")


if __name__ == "__main__":
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    default_out = os.path.join(repo_root, "docs", "hardware",
                               "cubie_a7z_v2_stereo_fixture_drawing.pdf")
    out = sys.argv[1] if len(sys.argv) > 1 else default_out
    generate_pdf(out)
