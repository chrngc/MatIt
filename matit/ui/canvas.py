"""GPU image canvas for the Develop view.

Only the GLArea lives here — no GTK overlay children above the GL surface
(GTK can drop their allocations).  Crop framing is drawn directly by the GL
renderer and its hit-testing/dragging is handled on the GLArea's own pointer
gestures.  Loading / empty / error states are shown by DevelopView in a
non-GL stack page.
"""

from __future__ import annotations

import math
import time

import gi
import numpy as np

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk

from ..algorithms import aspect_value, default_settings
from ..render_gl import GLRenderer
from . import theme

PREVIEW_LONG = 1600
NEUTRAL = default_settings()
NEUTRAL["sharpen_amt"] = 0.0
NEUTRAL["sharpen_radius"] = 0.3
NEUTRAL["nr_color"] = 0.0
NEUTRAL["nr_lum"] = 0.0

MIN_CROP = 0.05


def adjust_crop_rect(hit, x0, y0, w0, h0, dx, dy, R):
    """Geometry for dragging a crop handle.  Coordinates are normalised to the
    full rotated image.  Corners anchor the opposite corner and update BOTH
    axes, then apply the aspect lock R = width/height in normalised units."""
    if hit == "move":
        nx = max(0.0, min(1.0 - w0, x0 + dx))
        ny = max(0.0, min(1.0 - h0, y0 + dy))
        return nx, ny, w0, h0

    if hit in ("nw", "ne", "sw", "se"):
        east = "e" in hit
        south = "s" in hit
        anchor_x = x0 if east else x0 + w0
        anchor_y = y0 if south else y0 + h0
        px = (x0 + w0 if east else x0) + dx
        py = (y0 + h0 if south else y0) + dy
        avail_w = (1.0 - anchor_x) if east else anchor_x
        avail_h = (1.0 - anchor_y) if south else anchor_y
        raw_w = (px - anchor_x) if east else (anchor_x - px)
        raw_h = (py - anchor_y) if south else (anchor_y - py)
        raw_w = min(avail_w, max(MIN_CROP, raw_w))
        raw_h = min(avail_h, max(MIN_CROP, raw_h))
        if R is not None and R > 0:
            w_new = max(raw_w, raw_h * R)
            h_new = w_new / R
            if w_new > avail_w:
                w_new = avail_w
                h_new = w_new / R
            if h_new > avail_h:
                h_new = avail_h
                w_new = h_new * R
            if w_new < MIN_CROP:
                w_new = MIN_CROP
                h_new = min(avail_h, max(MIN_CROP, w_new / R))
            if h_new < MIN_CROP:
                h_new = MIN_CROP
                w_new = min(avail_w, max(MIN_CROP, h_new * R))
            raw_w, raw_h = w_new, h_new
        nx = anchor_x if east else anchor_x - raw_w
        ny = anchor_y if south else anchor_y - raw_h
        return nx, ny, raw_w, raw_h

    left, top, right, bottom = x0, y0, x0 + w0, y0 + h0
    cx0, cy0 = x0 + w0 / 2.0, y0 + h0 / 2.0

    if hit in ("w", "e"):
        if hit == "w":
            left = min(right - MIN_CROP, max(0.0, left + dx))
        else:
            right = max(left + MIN_CROP, min(1.0, right + dx))
        nw = right - left
        if R is not None and R > 0:
            nh = max(MIN_CROP, min(1.0, nw / R))
            nw = nh * R
            if nw > 1.0:
                nw = 1.0
                nh = nw / R
            if hit == "w":
                left = max(0.0, right - nw)
                right = left + nw
            else:
                right = min(1.0, left + nw)
                left = right - nw
            ny = max(0.0, min(1.0 - nh, cy0 - nh / 2.0))
            return left, ny, nw, nh
        return left, y0, nw, h0

    if hit == "n":
        top = min(bottom - MIN_CROP, max(0.0, top + dy))
    else:
        bottom = max(top + MIN_CROP, min(1.0, bottom + dy))
    nh = bottom - top
    if R is not None and R > 0:
        nw = max(MIN_CROP, min(1.0, nh * R))
        nh = nw / R
        if nh > 1.0:
            nh = 1.0
            nw = nh * R
        if hit == "n":
            top = max(0.0, bottom - nh)
            bottom = top + nh
        else:
            bottom = min(1.0, top + nh)
            top = bottom - nh
        nx = max(0.0, min(1.0 - nw, cx0 - nw / 2.0))
        return nx, top, nw, nh
    return x0, top, w0, nh


class ImageCanvas(Gtk.GLArea):
    def __init__(self, hist_callback=None, stats_callback=None, gpu_callback=None):
        super().__init__()
        self.set_required_version(3, 3)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_has_depth_buffer(False)
        self.add_css_class("canvas-wrap")
        self.hist_callback = hist_callback
        self.stats_callback = stats_callback
        self.gpu_callback = gpu_callback
        self.renderer: GLRenderer | None = None
        self.source: np.ndarray | None = None
        self.settings: dict = default_settings()
        self.before_mode = False
        self.crop_mode = False
        self.dirty = True
        self._hist_pending = False
        self.gl_error: str | None = None
        self.zoom = 1.0
        self.pan = [0.0, 0.0]
        self.out_w = 1600
        self.out_h = 1067
        self.last_ms = 0.0
        self._pan0 = None
        self.view_callback = None
        self._active_change = False
        self._crop_drag = None
        self._crop_start = None
        self._crop_full = None
        self.on_crop_start = None
        self.on_crop_end = None

        self.connect("realize", self._on_realize)
        self.connect("unrealize", self._on_unrealize)
        self.connect("render", self._on_render)

        scroll = Gtk.EventControllerScroll.new(Gtk.Orientation.VERTICAL)
        scroll.connect("scroll", self._on_scroll)
        self.add_controller(scroll)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.add_controller(drag)
        click = Gtk.GestureClick()
        click.connect("pressed", self._on_pressed)
        self.add_controller(click)

    # ------------------------------------------------------------------ source / modes
    def set_settings(self, settings: dict, invalidate=True):
        self.settings = settings
        if invalidate:
            self.invalidate()

    def set_source(self, rgb: np.ndarray):
        self.source = rgb
        if self.get_realized() and self.renderer is not None:
            try:
                self.make_current()
                self.renderer.set_source(rgb)
            except Exception as e:
                self.gl_error = str(e)
        self.zoom = 1.0
        self.pan = [0.0, 0.0]
        self._notify_view()
        self.invalidate(hist=True)

    def clear_source(self):
        self.source = None
        self.crop_mode = False
        self._crop_drag = None
        self.queue_render()

    def invalidate(self, hist=True):
        self.dirty = True
        if hist:
            self._hist_pending = True
        try:
            self.queue_render()
        except Exception:
            pass

    def set_before(self, on: bool):
        self.before_mode = bool(on)
        self.invalidate(hist=True)

    def set_crop_mode(self, on: bool):
        self.crop_mode = bool(on)
        self._crop_drag = None
        self._active_change = False
        if self.crop_mode:
            self.zoom = 1.0
            self.pan = [0.0, 0.0]
            self._notify_view()
            try:
                self.set_cursor(Gdk.Cursor.new_from_name("crosshair", None))
            except Exception:
                pass
        else:
            try:
                self.set_cursor(None)
            except Exception:
                pass
        self.invalidate(hist=True)

    # ------------------------------------------------------------------ GL callbacks
    def _on_realize(self, area):
        try:
            area.make_current()
            r = GLRenderer()
            r.setup()
            self.renderer = r
            self.gl_error = None
            if self.gpu_callback:
                self.gpu_callback(r.renderer_name, r.gl_version, r.renderer_vendor)
            if self.source is not None:
                r.set_source(self.source)
            self.dirty = True
        except Exception as e:
            self.renderer = None
            self.gl_error = str(e)
            if self.gpu_callback:
                self.gpu_callback(None, None, None)
            print("MatIt: GPU setup failed:", e)

    def _on_unrealize(self, area):
        self.renderer = None
        self.dirty = True

    def _on_render(self, area, ctx):
        r = self.renderer
        if r is None or self.source is None:
            return False
        try:
            if self.dirty:
                self._render_now()
            fb_w = max(1, int(area.get_width() * area.get_scale_factor()))
            fb_h = max(1, int(area.get_height() * area.get_scale_factor()))
            r.draw_screen(fb_w, fb_h, self.zoom, tuple(self.pan),
                          (theme.BG_RGB[0], theme.BG_RGB[1], theme.BG_RGB[2]))
            if self.crop_mode:
                s = self.settings
                r.draw_crop_overlay(fb_w, fb_h, (float(s.get("crop_x", 0.0)), float(s.get("crop_y", 0.0)),
                                                 float(s.get("crop_w", 1.0)), float(s.get("crop_h", 1.0))))
            if self._hist_pending:
                self._hist_pending = False
                pix = r.read_preview(256)
                if self.hist_callback:
                    self.hist_callback(pix)
            return True
        except Exception as e:
            self.gl_error = str(e)
            print("MatIt: render error:", e)
            return False

    def _render_now(self):
        r = self.renderer
        t0 = time.perf_counter()
        if self.before_mode and not self.crop_mode:
            r.render(NEUTRAL, target_long=PREVIEW_LONG)
        elif self.crop_mode:
            r.render(self.settings, target_long=PREVIEW_LONG, bypass_crop=True)
        else:
            r.render(self.settings, target_long=PREVIEW_LONG)
        self.last_ms = (time.perf_counter() - t0) * 1000.0
        self.dirty = False
        self.out_w, self.out_h = r.final.w, r.final.h
        if self.stats_callback and not self.crop_mode:
            self.stats_callback(self.last_ms, self.out_w, self.out_h)

    # ------------------------------------------------------------------ view state
    def _notify_view(self):
        if self.view_callback:
            try:
                self.view_callback()
            except Exception:
                pass

    def _fb_size(self):
        return (max(1, self.get_width()), max(1, self.get_height()))

    def request_overlay_redraw(self):
        if self.source is not None and self.crop_mode:
            self.queue_render()

    def fit(self):
        self.zoom = 1.0
        self.pan = [0.0, 0.0]
        self.queue_render()
        self._notify_view()

    def zoom_100(self):
        r = self.renderer
        if r is None or r.final is None:
            return
        w, h = self._fb_size()
        sf = self.get_scale_factor()
        if r.fit_w <= 0:
            return
        z = self.out_w / max(1.0, r.fit_w * (w * sf) / 2.0)
        self.zoom = max(0.15, min(40.0, z))
        self.pan = [0.0, 0.0]
        self.queue_render()
        self._notify_view()

    def zoom_percent_text(self) -> str:
        r = self.renderer
        if r is None:
            return "—"
        if abs(self.zoom - 1.0) < 1e-3:
            return "Fit"
        w, _ = self._fb_size()
        sf = self.get_scale_factor()
        shown = r.fit_w * self.zoom * (w * sf) / 2.0
        return f"{int(round(shown / max(1, self.out_w) * 100))}%"

    def _apply_zoom(self, factor, cx_ndc=None, cy_ndc=None):
        old = self.zoom
        new = max(0.15, min(40.0, old * factor))
        if cx_ndc is None:
            cx_ndc, cy_ndc = 0.0, 0.0
        k = new / old
        self.pan[0] = cx_ndc - (cx_ndc - self.pan[0]) * k
        self.pan[1] = cy_ndc - (cy_ndc - self.pan[1]) * k
        self.zoom = new
        self._clamp_pan()
        self.queue_render()
        self._notify_view()

    def _clamp_pan(self):
        r = self.renderer
        if r is None:
            return
        hx = max(0.05, r.fit_w * self.zoom * 0.5)
        hy = max(0.05, r.fit_h * self.zoom * 0.5)
        self.pan[0] = max(-hx, min(hx, self.pan[0]))
        self.pan[1] = max(-hy, min(hy, self.pan[1]))

    def _on_scroll(self, controller, dx, dy):
        if self.source is None or self.crop_mode:
            return False
        if abs(dy) < 1e-6:
            return False
        try:
            ok, x, y = controller.get_current_event().get_position()
        except Exception:
            x, y = 0, 0
        w, h = self._fb_size()
        self._apply_zoom(math.exp(-dy * 0.16), x / w * 2.0 - 1.0, -(y / h * 2.0 - 1.0))
        return True

    def _on_pressed(self, gesture, n_press, x, y):
        if n_press >= 2 and not self.crop_mode:
            self.fit()

    # ------------------------------------------------------------------ crop geometry / drag
    def full_aspect(self):
        if self.source is None:
            return 3.0 / 2.0
        h, w = self.source.shape[:2]
        rot = int(self.settings.get("rotate", 0)) % 360 // 90
        wr, hr = (w, h) if rot % 2 == 0 else (h, w)
        return wr / max(hr, 1)

    def _logical_full_rect(self):
        """Displayed full-image rectangle in logical widget pixels (crop mode
        always renders with fit and no pan/zoom)."""
        w, h = self._fb_size()
        aspect = self.full_aspect()
        vp = w / max(1.0, h)
        if aspect >= vp:
            fw, fh = float(w), w / aspect
        else:
            fh, fw = float(h), h * aspect
        return (w - fw) / 2.0, (h - fh) / 2.0, fw, fh

    def crop_pixel_rect(self):
        x0, y0, dw, dh = self._logical_full_rect()
        s = self.settings
        return (x0 + float(s.get("crop_x", 0.0)) * dw, y0 + float(s.get("crop_y", 0.0)) * dh,
                float(s.get("crop_w", 1.0)) * dw, float(s.get("crop_h", 1.0)) * dh)

    def norm_crop_ratio(self):
        """Desired normalised width/height ratio for the current aspect preset."""
        s = self.settings
        aspect = s.get("crop_aspect", "Free")
        val = aspect_value(aspect)
        if val is None:
            return None
        if self.source is not None:
            h, w = self.source.shape[:2]
        else:
            h, w = 2000, 3000
        rot = int(s.get("rotate", 0)) % 360 // 90
        wr, hr = (w, h) if rot % 2 == 0 else (h, w)
        px_ratio = (wr / max(hr, 1)) if val == "original" else float(val)
        return px_ratio * hr / max(wr, 1)

    def crop_hit(self, x, y):
        rx, ry, rw, rh = self.crop_pixel_rect()
        r, b = rx + rw, ry + rh
        tol = 16.0
        near_l, near_r = abs(x - rx) <= tol, abs(x - r) <= tol
        near_t, near_b = abs(y - ry) <= tol, abs(y - b) <= tol
        in_y = (ry - tol) <= y <= (b + tol)
        in_x = (rx - tol) <= x <= (r + tol)
        if near_l and near_t:
            return "nw"
        if near_r and near_t:
            return "ne"
        if near_l and near_b:
            return "sw"
        if near_r and near_b:
            return "se"
        if near_l and in_y:
            return "w"
        if near_r and in_y:
            return "e"
        if near_t and in_x:
            return "n"
        if near_b and in_x:
            return "s"
        if rx <= x <= r and ry <= y <= b:
            return "move"
        return None

    # ------------------------------------------------------------------ pointer gestures
    def _on_drag_begin(self, gesture, sx, sy):
        if self.crop_mode:
            self._pan0 = None
            if self.source is None:
                self._crop_drag = None
                return
            hit = self.crop_hit(sx, sy)
            if hit is None:
                self._crop_drag = None
                return
            s = self.settings
            self._crop_drag = hit
            self._crop_start = (float(s.get("crop_x", 0.0)), float(s.get("crop_y", 0.0)),
                                float(s.get("crop_w", 1.0)), float(s.get("crop_h", 1.0)))
            self._crop_full = self._logical_full_rect()
            if not self._active_change:
                self._active_change = True
                if self.on_crop_start:
                    self.on_crop_start()
            return
        self._pan0 = (self.pan[0], self.pan[1])

    def _on_drag_update(self, gesture, offx, offy):
        if self.crop_mode:
            if self._crop_drag is None or self._crop_start is None or self._crop_full is None:
                return
            _, _, dw, dh = self._crop_full
            if dw <= 1 or dh <= 1:
                return
            dx, dy = offx / dw, offy / dh
            R = self.norm_crop_ratio()
            x, y, w, h = adjust_crop_rect(self._crop_drag, *self._crop_start, dx, dy, R)
            s = self.settings
            s["crop_x"], s["crop_y"], s["crop_w"], s["crop_h"] = x, y, w, h
            # The pipeline is bypassed for crop framing; only redraw the overlay.
            self.queue_render()
            return
        if self._pan0 is None:
            return
        w, h = self._fb_size()
        self.pan[0] = self._pan0[0] + offx * 2.0 / w
        self.pan[1] = self._pan0[1] - offy * 2.0 / h
        self._clamp_pan()
        self.queue_render()

    def _on_drag_end(self, gesture, offx, offy):
        if self.crop_mode:
            self._crop_drag = None
            self._crop_start = None
            self._crop_full = None
            if self._active_change:
                self._active_change = False
                if self.on_crop_end:
                    self.on_crop_end()
            return
        self._pan0 = None
