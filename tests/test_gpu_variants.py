#!/usr/bin/env python3
"""GPU pipeline stress test: renders every algorithm variant (defaults and
parameter extremes) on a synthetic image and checks for GL errors/NaN/black
frames.  Needs a graphical session with OpenGL 3.3 (Intel, AMD or Mesa
software).

Run:  python3 tests/test_gpu_variants.py
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("PYOPENGL_PLATFORM", "egl")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk
from OpenGL import GL

import numpy as np

from matit.algorithms import (
    ALGORITHMS,
    ALGO_KEY,
    GRADE_ZONES,
    HSL_BANDS,
    default_settings,
    normalize_settings,
)
from matit.color import srgb_to_linear
from matit.render_gl import GLRenderer

FEATURE_VALUES = {
    "wb": {"temp": 6800.0, "tint": 25.0},
    "exposure": {"exposure": 0.6},
    "contrast": {"contrast": 35.0},
    "highlights": {"highlights": -45.0},
    "shadows": {"shadows": 40.0},
    "whites": {"whites": 25.0},
    "blacks": {"blacks": -20.0},
    "texture": {"texture": 30.0},
    "clarity": {"clarity": 30.0},
    "dehaze": {"dehaze": 35.0},
    "vibrance": {"vibrance": 35.0},
    "saturation": {"saturation": 20.0},
    "sharpen": {"sharpen_amt": 70.0, "sharpen_radius": 1.5, "sharpen_detail": 60.0, "sharpen_masking": 10.0},
    "nr": {"nr_lum": 50.0, "nr_color": 35.0, "nr_radius": 2.0},
    "grain": {"grain_amt": 35.0, "grain_size": 40.0, "grain_rough": 60.0},
    "vignette": {"vignette_amt": -40.0},
    "distortion": {"distort_amt": 30.0, "distort_scale": 105.0},
    "curve": {"curve_rgb": [[0, 0], [0.25, 0.2], [0.75, 0.86], [1, 1]], "curve_r": [[0, 0], [0.5, 0.56], [1, 1]]},
    "hsl": {**{f"hsl_{b['id']}_h": 25.0 for b in HSL_BANDS},
            **{f"hsl_{b['id']}_s": -20.0 for b in HSL_BANDS},
            **{f"hsl_{b['id']}_l": 10.0 for b in HSL_BANDS}},
    "grading": {"grade_sh_h": 200.0, "grade_sh_s": 30.0, "grade_gl_s": 8.0, "grade_hi_s": 28.0,
                "grade_mid_s": 12.0, "grade_blending": 40.0, "grade_balance": 10.0},
}


def synthetic_image(w=640, h=426):
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    u, v = x / (w - 1), y / (h - 1)
    r = 0.15 + 0.75 * u
    g = 0.15 + 0.70 * v
    b = 0.55 - 0.45 * u * v
    # colour patches for HSL / vibrance / grading
    for i, (x0, x1) in enumerate(((0.05, 0.2), (0.25, 0.38), (0.43, 0.56), (0.62, 0.75), (0.8, 0.95))):
        m = (u > x0) & (u < x1) & (v > 0.08) & (v < 0.32)
        col = [(0.9, 0.2, 0.15), (0.95, 0.7, 0.15), (0.2, 0.75, 0.3), (0.2, 0.6, 0.9), (0.7, 0.25, 0.8)][i]
        r = np.where(m, col[0], r)
        g = np.where(m, col[1], g)
        b = np.where(m, col[2], b)
    # fine detail + highlights/shadows
    tex = 0.08 * np.sin(x * 0.35) * np.sin(y * 0.31)
    r = np.clip(r + tex, 0, 1)
    g = np.clip(g - tex * 0.6, 0, 1)
    b = np.clip(b + tex * 0.4, 0, 1)
    # dark corner and bright spot
    r[:40, :60] *= 0.05
    g[:40, :60] *= 0.05
    b[:40, :60] *= 0.05
    yy, xx = np.mgrid[0:h, 0:w]
    spot = ((xx - w * 0.72) ** 2 + (yy - h * 0.3) ** 2) < (h * 0.1) ** 2
    for ch in (r, g, b):
        ch[spot] = 0.98
    return srgb_to_linear(np.stack([r, g, b], axis=-1).astype(np.float32))


class Win(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app)
        self.set_default_size(200, 200)
        self.area = Gtk.GLArea()
        self.area.set_required_version(3, 3)
        self.set_child(self.area)
        self.area.connect("realize", self.run)
        self.failed = False

    def run(self, area):
        fails, cases = [], 0
        t0 = time.time()
        try:
            area.make_current()
            r = GLRenderer()
            r.setup()
            print(f"GPU: {r.renderer_name} · {r.gl_version}")
            r.set_source(synthetic_image())
            for fid, group in ALGORITHMS.items():
                algkey = ALGO_KEY[fid]
                for oname, opt in group["options"].items():
                    base = default_settings()
                    base.update(FEATURE_VALUES.get(fid, {}))
                    base[algkey] = oname
                    for p in opt["params"]:
                        base[p["key"]] = p["default"]
                    variants = [("default", {})]
                    for p in opt["params"]:
                        variants.append((p["key"] + "=min", {p["key"]: p["min"]}))
                        variants.append((p["key"] + "=max", {p["key"]: p["max"]}))
                    for vname, upd in variants:
                        cases += 1
                        s = normalize_settings({**base, **upd})
                        try:
                            r.render(s, target_long=640)
                            a = r.read_final()
                            err = GL.glGetError()
                            mean, std = float(a.mean()), float(a.std())
                            if not (np.isfinite(a).all() and err == 0 and 0.015 < mean < 0.97 and std > 0.01):
                                fails.append((fid, oname, vname, f"mean={mean:.3f} std={std:.3f} err={err}"))
                        except Exception as e:  # noqa: BLE001
                            fails.append((fid, oname, vname, "EXC " + repr(e)[:120]))
            print(f"{cases} variant renders in {time.time() - t0:.1f}s — {len(fails)} failed")
            for f in fails[:20]:
                print("  FAIL", f)
            self.failed = bool(fails)
        except Exception as e:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            self.failed = True
        app = self.get_application()
        app._failed = self.failed
        GLib.timeout_add(150, app.quit)


def main():
    app = Gtk.Application(application_id="com.matit.gputest")

    def act(a):
        Win(a).present()

    app.connect("activate", act)
    app.run([sys.argv[0]])
    return 1 if getattr(app, "_failed", False) else 0


if __name__ == "__main__":
    sys.exit(main())
