#!/usr/bin/python3
"""Generate the MatIt app icon at several sizes (Cairo, no external assets)."""
import math, sys
from pathlib import Path
import cairo

def rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()

def draw(size, path):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr = cairo.Context(surf)
    s = float(size)
    rounded(cr, 0, 0, s, s, s * 0.225)
    pat = cairo.LinearGradient(0, 0, s, s)
    pat.add_color_stop_rgb(0.0, 0.973, 0.776, 0.443)
    pat.add_color_stop_rgb(0.55, 0.957, 0.655, 0.322)
    pat.add_color_stop_rgb(1.0, 0.918, 0.478, 0.310)
    cr.set_source(pat); cr.fill()
    rounded(cr, s * 0.018, s * 0.018, s * 0.964, s * 0.964, s * 0.21)
    cr.set_source_rgba(1, 1, 1, 0.16); cr.set_line_width(s * 0.012); cr.stroke()
    cr.set_source_rgba(0.090, 0.075, 0.045, 0.95)
    cr.set_line_width(s * 0.075); cr.set_line_cap(cairo.LINE_CAP_ROUND); cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.move_to(s * 0.22, s * 0.72)
    cr.curve_to(s * 0.36, s * 0.72, s * 0.38, s * 0.30, s * 0.52, s * 0.30)
    cr.curve_to(s * 0.66, s * 0.30, s * 0.66, s * 0.62, s * 0.80, s * 0.38)
    cr.stroke()
    for nx, ny in ((0.22, 0.72), (0.52, 0.30), (0.80, 0.38)):
        cr.arc(s * nx, s * ny, s * 0.055, 0, 2 * math.pi)
        cr.set_source_rgb(0.976, 0.949, 0.906); cr.fill()
    surf.write_to_png(str(path))

if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "icons"
    out.mkdir(parents=True, exist_ok=True)
    for sz in (64, 128, 256, 512):
        draw(sz, out / f"com.matit.MatIt-{sz}.png")
        print("icon", sz)
