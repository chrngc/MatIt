"""Custom-drawn GTK4 widgets for MatIt: sliders, algorithm drawers, curve
editor, colour wheel, histogram, thumbnails, tabs, toasts and small helpers."""

from __future__ import annotations

import math
from typing import Callable

import cairo
import gi
import numpy as np

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango, PangoCairo

from ..algorithms import (
    ALGORITHMS,
    ALGO_KEY,
    DEFAULT_SETTINGS,
    fmt_value,
)
from ..color import curve_lut
from ..ui.icons import icon_image, icon_pixbuf
from . import theme

# re-exported convenience
ACCENT = theme.ACCENT
ACCENT2 = theme.ACCENT_2
TEXT = theme.TEXT
MUTED = theme.MUTED
DIM = theme.DIM
DANGER = theme.DANGER


def rgba(hex_color: str, alpha: float = 1.0):
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0, alpha)


def rounded_rect(cr, x, y, w, h, r):
    r = min(r, w / 2.0, h / 2.0)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def draw_star(cr, cx, cy, r, filled, color, bg=(0.06, 0.07, 0.09, 1.0)):
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.45
        pts.append((cx + math.cos(ang) * rr, cy + math.sin(ang) * rr))
    cr.move_to(*pts[0])
    for p in pts[1:]:
        cr.line_to(*p)
    cr.close_path()
    if filled:
        cr.set_source_rgba(*color)
        cr.fill()
    else:
        cr.set_source_rgba(*color)
        cr.set_line_width(1.0)
        cr.stroke()


def _pango_text(cr, text, x, y, size_pt=9.0, color=(0.95, 0.94, 0.91, 1.0), weight=Pango.Weight.NORMAL,
                max_width=None, ellipsize=True, family="Cantarell"):
    layout = PangoCairo.create_layout(cr)
    fd = Pango.FontDescription()
    fd.set_family(family)
    fd.set_size(int(size_pt * Pango.SCALE))
    fd.set_weight(weight)
    layout.set_font_description(fd)
    layout.set_text(text, -1)
    if max_width is not None:
        layout.set_width(int(max_width * Pango.SCALE))
        if ellipsize:
            layout.set_ellipsize(Pango.EllipsizeMode.END)
    cr.set_source_rgba(*color)
    cr.move_to(x, y)
    PangoCairo.show_layout(cr, layout)
    w, h = layout.get_pixel_size()
    return w, h


# ===========================================================================
# Slider
# ===========================================================================


class MatSlider(Gtk.Box):
    """A flat, dark, custom-drawn slider with label/value header, double-click
    reset, wheel support and an optional ƒ button for the algorithm drawer."""

    PAD = 8.0

    def __init__(self, key: str, label: str, spec: dict, value: float,
                 on_change: Callable | None = None, on_start: Callable | None = None,
                 on_end: Callable | None = None, on_algo_toggle: Callable | None = None,
                 compact: bool = False, default: float | None = None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.key = key
        self.spec = spec
        self.lo = float(spec.get("min", 0.0))
        self.hi = float(spec.get("max", 100.0))
        self.step = float(spec.get("step", 1.0)) or 1.0
        self.fmt = spec.get("fmt")
        self.compact = compact
        self.default = float(default if default is not None else spec.get("default", 0.0))
        self.on_change = on_change
        self.on_start = on_start
        self.on_end = on_end
        self.on_algo_toggle = on_algo_toggle
        self._active = False
        self._hover = False
        self._drag_v0 = 0.0
        self._drag_active = False
        self.value = float(value)
        self._fallback_fmt = "float" if self.step < 1 else "int"

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        header.set_valign(Gtk.Align.CENTER)
        self.label_widget = Gtk.Label(label=label, xalign=0)
        self.label_widget.set_hexpand(True)
        self.label_widget.set_ellipsize(Pango.EllipsizeMode.END)
        self.label_widget.add_css_class("algo-param-label" if compact else "adjust-label")
        header.append(self.label_widget)
        self.value_label = Gtk.Label(xalign=1)
        self.value_label.add_css_class("algo-param-value" if compact else "adjust-value")
        self.value_label.set_valign(Gtk.Align.CENTER)
        header.append(self.value_label)
        self.fx_button = None
        if on_algo_toggle is not None:
            self.fx_button = Gtk.ToggleButton(label="ƒ")
            self.fx_button.add_css_class("fx-btn")
            self.fx_button.set_valign(Gtk.Align.CENTER)
            self.fx_button.set_tooltip_text("Algorithm — choose how this adjustment is computed, read the maths, tune its parameters")
            self.fx_button.connect("toggled", self._on_fx_toggled)
            header.append(self.fx_button)
        self.append(header)

        self.area = Gtk.DrawingArea()
        self.area.set_content_height(19 if compact else 24)
        self.area.set_hexpand(True)
        self.area.set_draw_func(self._draw)
        self.area.set_can_target(True)
        self.append(self.area)
        self._update_label()

        click = Gtk.GestureClick()
        click.connect("pressed", self._on_pressed)
        click.connect("released", self._on_released)
        self.area.add_controller(click)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.area.add_controller(drag)
        scroll = Gtk.EventControllerScroll.new(Gtk.Orientation.VERTICAL)
        scroll.connect("scroll", self._on_scroll)
        self.area.add_controller(scroll)
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self._on_enter)
        motion.connect("leave", self._on_leave)
        self.area.add_controller(motion)

    # ------------------------------------------------------------------ logic
    def _fmt(self, v):
        try:
            return fmt_value(self.key, v, self.fmt or self._fallback_fmt)
        except Exception:
            return f"{v:g}"

    def _update_label(self):
        self.value_label.set_label(self._fmt(self.value))
        modified = abs(self.value - self.default) > 1e-6
        if modified:
            self.value_label.add_css_class("modified")
        else:
            self.value_label.remove_css_class("modified")

    def _quantize(self, v):
        v = max(self.lo, min(self.hi, float(v)))
        steps = round((v - self.lo) / self.step)
        v = self.lo + steps * self.step
        v = max(self.lo, min(self.hi, v))
        nd = 0 if self.step >= 1 else min(6, max(0, int(math.ceil(-math.log10(self.step) - 1e-9))))
        return round(v, nd)

    def _x_of(self, v, w):
        span = max(1e-9, self.hi - self.lo)
        return self.PAD + (v - self.lo) / span * max(1.0, w - 2 * self.PAD)

    def _value_of_x(self, x, w):
        usable = max(1.0, w - 2 * self.PAD)
        t = max(0.0, min(1.0, (x - self.PAD) / usable))
        return self._quantize(self.lo + t * (self.hi - self.lo))

    def _begin(self):
        if not self._active:
            self._active = True
            if self.on_start:
                self.on_start(self.key)

    def _finish(self):
        if self._active:
            self._active = False
            if self.on_end:
                self.on_end(self.key)

    def _emit(self, v):
        v = self._quantize(v)
        if abs(v - self.value) < 1e-9:
            return False
        self.value = v
        self._update_label()
        self.area.queue_draw()
        if self.on_change:
            self.on_change(self.key, v)
        return True

    def set_value(self, v, notify=False):
        v = self._quantize(v)
        changed = abs(v - self.value) > 1e-9
        self.value = v
        self._update_label()
        self.area.queue_draw()
        if notify and changed and self.on_change:
            self.on_change(self.key, v)

    def set_algo_active(self, active: bool):
        if self.fx_button is not None:
            if active:
                self.fx_button.add_css_class("fx-active")
            else:
                self.fx_button.remove_css_class("fx-active")

    def _on_fx_toggled(self, btn):
        if self.on_algo_toggle:
            self.on_algo_toggle(self.key, btn.get_active())

    # ------------------------------------------------------------------ events
    def _on_pressed(self, gesture, n_press, x, y):
        if n_press >= 2:
            self._finish()
            self._begin()
            v = self._quantize(self.default)
            if abs(v - self.value) > 1e-9:
                self.value = v
                self._update_label()
                self.area.queue_draw()
                if self.on_change:
                    self.on_change(self.key, v)
            self._finish()
            return
        self._begin()
        self._emit(self._value_of_x(x, self.area.get_width()))

    def _on_released(self, gesture, n_press, x, y):
        if not self._drag_active:
            self._finish()

    def _on_drag_begin(self, gesture, sx, sy):
        self._drag_v0 = self.value
        self._drag_active = True
        self._begin()

    def _on_drag_update(self, gesture, offx, offy):
        usable = max(1.0, self.area.get_width() - 2 * self.PAD)
        self._emit(self._drag_v0 + offx / usable * (self.hi - self.lo))

    def _on_drag_end(self, gesture, offx, offy):
        self._drag_active = False
        self._finish()

    def _on_scroll(self, controller, dx, dy):
        if abs(dy) < 1e-6:
            return False
        mult = max(self.step, (self.hi - self.lo) / 120.0)
        self._begin()
        self._emit(self.value - dy * mult)
        self._finish()
        return True

    def _on_enter(self, controller, x, y):
        self._hover = True
        self.area.queue_draw()

    def _on_leave(self, controller):
        self._hover = False
        self.area.queue_draw()

    # ------------------------------------------------------------------ draw
    def _draw(self, area, cr, w, h):
        if w <= 1:
            return
        y = h / 2.0
        th = 3.5 if self.compact else 4.0
        x0, x1 = self.PAD, w - self.PAD
        accent = theme.ACCENT2_RGB if self.compact else theme.ACCENT_RGB

        # track
        rounded_rect(cr, x0, y - th / 2, max(1.0, x1 - x0), th, th / 2)
        cr.set_source_rgba(1, 1, 1, 0.105 if self._hover else 0.075)
        cr.fill()

        # zero / default tick
        mid = self.spec.get("mid")
        mid_v = float(mid) if mid is not None else None
        if mid_v is not None and self.lo < mid_v < self.hi:
            mx = self._x_of(mid_v, w)
            cr.set_source_rgba(1, 1, 1, 0.26)
            cr.set_line_width(1.0)
            cr.move_to(mx, y - 5.5)
            cr.line_to(mx, y + 5.5)
            cr.stroke()

        xv = self._x_of(self.value, w)
        start_v = mid_v if (mid_v is not None and self.lo < mid_v < self.hi and self.value >= self.lo) else self.lo
        if mid_v is not None and self.lo < mid_v < self.hi:
            start_x = self._x_of(mid_v, w)
            fill_a, fill_b = (min(start_x, xv), max(start_x, xv))
            if abs(xv - start_x) > 0.3:
                rounded_rect(cr, fill_a, y - th / 2, fill_b - fill_a, th, th / 2)
                cr.set_source_rgba(*accent, 0.92)
                cr.fill()
        else:
            if xv > x0 + 0.3:
                rounded_rect(cr, x0, y - th / 2, xv - x0, th, th / 2)
                cr.set_source_rgba(*accent, 0.92)
                cr.fill()

        # glow + knob
        r = 5.2 if self.compact else 6.2
        if self._hover or self._active:
            cr.arc(xv, y, r + 5.0, 0, 2 * math.pi)
            cr.set_source_rgba(*accent, 0.10)
            cr.fill()
        cr.arc(xv, y, r + 1.6, 0, 2 * math.pi)
        cr.set_source_rgba(*accent, 0.95 if (self._hover or self._active) else 0.55)
        cr.fill()
        cr.arc(xv, y, r, 0, 2 * math.pi)
        cr.set_source_rgb(0.973, 0.953, 0.922)
        cr.fill()
        cr.arc(xv, y, r * 0.34, 0, 2 * math.pi)
        cr.set_source_rgba(*accent, 1.0)
        cr.fill()


# ===========================================================================
# Algorithm drawer (dropdown + explanation + formula + extra parameters)
# ===========================================================================


class AlgorithmDrawer(Gtk.Box):
    def __init__(self, feature: str, settings: dict,
                 on_algo_change: Callable, on_param_change: Callable,
                 on_start: Callable | None = None, on_end: Callable | None = None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        self.add_css_class("algo-drawer")
        self.feature = feature
        self.group = ALGORITHMS[feature]
        self.options = self.group["options"]
        self.keys = list(self.options.keys())
        self.algo_key = ALGO_KEY.get(feature, feature + "_alg")
        self.settings = settings
        self.on_algo_change = on_algo_change
        self.on_param_change = on_param_change
        self.on_start = on_start
        self.on_end = on_end
        self._updating = False
        self._param_sliders = []

        cap = Gtk.Label(label="ENGINE  ·  HOW IT WORKS", xalign=0)
        cap.add_css_class("overline")
        self.append(cap)

        self.model = Gtk.StringList.new(self.keys)
        self.dropdown = Gtk.DropDown.new(self.model, None)
        self.dropdown.add_css_class("algo-dropdown")
        self.dropdown.set_hexpand(True)
        fac = Gtk.SignalListItemFactory()
        fac.connect("setup", self._setup_button_item)
        fac.connect("bind", self._bind_button_item)
        self.dropdown.set_factory(fac)
        lfac = Gtk.SignalListItemFactory()
        lfac.connect("setup", self._setup_list_item)
        lfac.connect("bind", self._bind_list_item)
        self.dropdown.set_list_factory(lfac)
        self._updating = True
        self.dropdown.set_selected(max(0, self.keys.index(self._current())))
        self._updating = False
        self.dropdown.connect("notify::selected", self._on_selected)
        self.append(self.dropdown)

        self.detail_label = Gtk.Label(xalign=0)
        self.detail_label.set_wrap(True)
        self.detail_label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.detail_label.set_max_width_chars(44)
        self.detail_label.add_css_class("algo-desc")
        self.append(self.detail_label)

        self.formula_label = Gtk.Label(xalign=0)
        self.formula_label.set_wrap(True)
        self.formula_label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.formula_label.set_max_width_chars(52)
        self.formula_label.add_css_class("algo-formula")
        self.append(self.formula_label)

        self.params_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        self.append(self.params_box)
        self._rebuild()

    def _current(self) -> str:
        return self.settings.get(self.algo_key, self.keys[0])

    def _setup_button_item(self, factory, item):
        lbl = Gtk.Label(xalign=0, hexpand=True)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        lbl.add_css_class("algo-item-title")
        item.set_child(lbl)

    def _bind_button_item(self, factory, item):
        key = item.get_item().get_string()
        opt = self.options.get(key, {})
        lbl = item.get_child()
        lbl.set_label(opt.get("name", key))
        lbl.set_tooltip_text(opt.get("summary", ""))

    def _setup_list_item(self, factory, item):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        title = Gtk.Label(xalign=0)
        title.add_css_class("popover-row-title")
        desc = Gtk.Label(xalign=0)
        desc.add_css_class("popover-row-desc")
        desc.set_wrap(True)
        desc.set_max_width_chars(46)
        box.append(title)
        box.append(desc)
        item.set_child(box)

    def _bind_list_item(self, factory, item):
        key = item.get_item().get_string()
        opt = self.options.get(key, {})
        box = item.get_child()
        title = box.get_first_child()
        desc = title.get_next_sibling()
        title.set_label(opt.get("name", key))
        desc.set_label(opt.get("summary", ""))

    def _on_selected(self, dropdown, pspec):
        if self._updating:
            return
        idx = dropdown.get_selected()
        if idx is None or idx < 0 or idx >= len(self.keys):
            return
        new = self.keys[idx]
        if new == self._current():
            return
        if self.on_start:
            self.on_start(self.algo_key)
        self.settings[self.algo_key] = new
        # reset defaults for params this option doesn't use? keep shared values
        for p in self.options[new]["params"]:
            self.settings.setdefault(p["key"], p["default"])
        if self.on_algo_change:
            self.on_algo_change(self.algo_key, new)
        self._rebuild()
        if self.on_end:
            self.on_end(self.algo_key)

    def _rebuild(self):
        opt = self.options.get(self._current(), self.options[self.keys[0]])
        self.detail_label.set_label(opt.get("detail", ""))
        self.formula_label.set_label("ƒ   " + opt.get("formula", ""))
        for ch in list(self._param_sliders):
            self.params_box.remove(ch)
        self._param_sliders = []
        params = opt.get("params", [])
        if not params:
            self.params_box.set_visible(False)
            return
        self.params_box.set_visible(True)
        cap = Gtk.Label(label="PARAMETERS", xalign=0)
        cap.add_css_class("overline")
        cap.set_margin_top(3)
        self.params_box.append(cap)
        for p in params:
            spec = {"min": p["min"], "max": p["max"], "step": p["step"], "fmt": p["fmt"],
                    "default": p["default"], "mid": None}
            s = MatSlider(p["key"], p["label"], spec, self.settings.get(p["key"], p["default"]),
                          on_change=self._param_change, on_start=self.on_start, on_end=self.on_end,
                          compact=True, default=p["default"])
            self._param_sliders.append(s)
            self.params_box.append(s)
        self._param_sliders = self._param_sliders  # keep references

    def _param_change(self, key, val):
        self.settings[key] = val
        if self.on_param_change:
            self.on_param_change(key, val)

    def refresh(self):
        """Sync UI from settings (after undo / reset / preset)."""
        self._updating = True
        try:
            idx = self.keys.index(self._current())
        except ValueError:
            idx = 0
        self.dropdown.set_selected(idx)
        self._updating = False
        self._rebuild()


# ===========================================================================
# Collapsible section
# ===========================================================================


class PanelSection(Gtk.Box):
    def __init__(self, title: str, icon_name: str, open: bool = False,
                 on_open: Callable | None = None, on_close: Callable | None = None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.add_css_class("section")
        self.is_open = bool(open)
        self.on_open = on_open
        self.on_close = on_close
        self._manager = None
        self._titles = title

        header = Gtk.Button()
        header.add_css_class("section-header")
        hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
        ic = icon_image(icon_name, 15, theme.ACCENT)
        ic.add_css_class("section-icon")
        hb.append(ic)
        lbl = Gtk.Label(label=title.upper(), xalign=0)
        lbl.set_hexpand(True)
        lbl.add_css_class("section-title")
        hb.append(lbl)
        self.chevron = icon_image("chevron-down", 14, theme.DIM)
        hb.append(self.chevron)
        header.set_child(hb)
        header.connect("clicked", lambda *_: self.toggle())
        self.header = header
        self.append(header)

        self.revealer = Gtk.Revealer()
        self.revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.revealer.set_transition_duration(170)
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.content.add_css_class("section-content")
        self.revealer.set_child(self.content)
        self.append(self.revealer)
        self._apply_open(False, False)

    def set_manager(self, fn):
        self._manager = fn

    def _apply_open(self, animate=True, notify=True):
        self.revealer.set_reveal_child(self.is_open)
        self.chevron.set_from_file(icon_image_path("chevron-down" if self.is_open else "chevron-right", theme.DIM))
        if notify:
            if self.is_open and self.on_open:
                self.on_open(self)
            if not self.is_open and self.on_close:
                self.on_close(self)

    def toggle(self):
        if self.is_open:
            self.close()
        else:
            self.open()

    def open(self):
        if self.is_open:
            return
        if self._manager:
            self._manager(self)
        self.is_open = True
        self._apply_open(True, True)

    def close(self):
        if not self.is_open:
            return
        self.is_open = False
        self._apply_open(True, True)

    def close_silent(self):
        self.is_open = False
        self.revealer.set_reveal_child(False)
        self.chevron.set_from_file(icon_image_path("chevron-right", theme.DIM))


def icon_image_path(name, color):
    from .icons import icon_path

    return icon_path(name, color)


# ===========================================================================
# Segmented tabs
# ===========================================================================


class SegTabs(Gtk.Box):
    """Radio-style segmented control.  items = [(key, label, icon_or_None), ...]"""

    def __init__(self, items, active: int = 0, on_change: Callable | None = None, css: str = "zone-tab",
                 spacing: int = 2, group: bool = True):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)
        self.items = list(items)
        self.on_change = on_change
        self.buttons = []
        self._updating = True
        first = None
        for i, item in enumerate(self.items):
            key, label = item[0], item[1]
            icon_name = item[2] if len(item) > 2 else None
            btn = Gtk.ToggleButton()
            btn.add_css_class(css)
            child = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
            if icon_name:
                child.append(icon_image(icon_name, 14, theme.MUTED))
            child.append(Gtk.Label(label=label))
            btn.set_child(child)
            btn.set_hexpand(True)
            if group:
                if first is None:
                    first = btn
                else:
                    btn.set_group(first)
            btn.connect("toggled", self._on_toggled, i, key)
            self.buttons.append(btn)
            self.append(btn)
        self._updating = False
        self.set_active(active, notify=False)

    def _on_toggled(self, btn, idx, key):
        if self._updating:
            return
        if btn.get_active() and self.on_change:
            self.on_change(key, idx)

    def set_active(self, index: int, notify=False):
        self._updating = True
        for i, b in enumerate(self.buttons):
            b.set_active(i == index)
        self._updating = False
        if notify and self.on_change:
            self.on_change(self.items[index][0], index)


# ===========================================================================
# Histogram
# ===========================================================================


class HistogramWidget(Gtk.DrawingArea):
    def __init__(self, height=84, bg=True, title=None):
        super().__init__()
        self._hist = None  # (3,256) float
        self._luma = None
        self._bg = bg
        self.set_size_request(-1, height)
        self.set_hexpand(True)
        self.set_draw_func(self._draw)

    def set_pixels(self, pixels: np.ndarray | None):
        if pixels is None or getattr(pixels, "size", 0) == 0:
            self._hist = None
            self._luma = None
            self.queue_draw()
            return
        arr = np.clip(pixels[..., :3], 0.0, 1.0)
        if arr.shape[0] * arr.shape[1] > 300000:
            step = int(math.sqrt(arr.shape[0] * arr.shape[1] / 200000.0)) + 1
            arr = arr[::step, ::step]
        flat = (arr.reshape(-1, 3) * 255.0 + 0.5).astype(np.int32)
        hist = np.zeros((3, 256), dtype=np.float32)
        for c in range(3):
            hist[c] = np.bincount(flat[:, c], minlength=256)[:256]
        luma_f = 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]
        luma = np.bincount((np.clip(luma_f.reshape(-1), 0, 1) * 255.0 + 0.5).astype(np.int32), minlength=256)[:256]
        # smooth a little for a refined curve
        k = np.array([0.25, 0.5, 0.25], dtype=np.float32)
        for c in range(3):
            hist[c] = np.convolve(hist[c], k, mode="same")
        luma = np.convolve(luma.astype(np.float32), k, mode="same")
        # robust normalisation: ignore extreme clipping spikes
        norm = float(np.percentile(hist, 99.3)) or float(hist.max()) or 1.0
        norm = max(norm, np.percentile(luma, 99.3), 1.0)
        self._hist = np.clip(hist / norm, 0.0, 1.0)
        self._luma = np.clip(luma / norm, 0.0, 1.0)
        self.queue_draw()

    def _draw(self, area, cr, w, h):
        if w <= 2 or h <= 2:
            return
        if self._bg:
            rounded_rect(cr, 0, 0, w, h, 10)
            cr.set_source_rgba(0.043, 0.051, 0.067, 1.0)
            cr.fill()
            rounded_rect(cr, 0.5, 0.5, w - 1, h - 1, 10)
            cr.set_source_rgba(1, 1, 1, 0.07)
            cr.set_line_width(1)
            cr.stroke()
        if self._hist is None:
            cr.set_source_rgba(1, 1, 1, 0.16)
            cr.select_font_face("Cantarell")
            cr.set_font_size(10)
            cr.move_to(12, h / 2 + 4)
            cr.show_text("Histogram appears with the image")
            return
        pad = 8 if self._bg else 2
        pw, ph = w - 2 * pad, h - 2 * pad
        cr.save()
        cr.rectangle(pad, pad, pw, ph)
        cr.clip()
        cr.set_operator(cairo.OPERATOR_ADD)
        baseline = pad + ph
        colors = [(1.0, 0.30, 0.30, 0.55), (0.35, 0.92, 0.50, 0.50), (0.34, 0.58, 1.0, 0.58)]
        for c in range(3):
            hist = self._hist[c]
            cr.move_to(pad, baseline)
            for i in range(256):
                x = pad + i / 255.0 * pw
                y = baseline - hist[i] * ph * 0.94
                cr.line_to(x, y)
            cr.line_to(pad + pw, baseline)
            cr.close_path()
            cr.set_source_rgba(*colors[c])
            cr.fill()
        # luma outline
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.move_to(pad, baseline)
        for i in range(256):
            x = pad + i / 255.0 * pw
            y = baseline - self._luma[i] * ph * 0.96
            cr.line_to(x, y)
        cr.set_source_rgba(1, 1, 1, 0.35)
        cr.set_line_width(1.0)
        cr.stroke()
        cr.restore()


# ===========================================================================
# ThumbCard
# ===========================================================================


class ThumbCard(Gtk.DrawingArea):
    def __init__(self, photo: dict, pixbuf, on_click=None, on_open=None, size=208):
        super().__init__()
        self.photo = photo
        self.pixbuf = pixbuf
        self.on_click = on_click
        self.on_open = on_open
        self._size = int(size)
        self._selected = False
        self._hover = False
        self.set_size_request(self._size, self._size)
        self.set_hexpand(False)
        self.set_valign(Gtk.Align.START)
        self.set_halign(Gtk.Align.START)
        self.set_draw_func(self._draw)
        self.set_can_target(True)
        try:
            self.set_cursor(Gdk.Cursor.new_from_name("pointer", None))
        except Exception:
            pass
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self._enter)
        motion.connect("leave", self._leave)
        self.add_controller(motion)
        click = Gtk.GestureClick()
        click.connect("pressed", self._pressed)
        self.add_controller(click)

    def set_size(self, size: int):
        self._size = int(size)
        self.set_size_request(self._size, self._size)
        self.queue_draw()

    def set_selected(self, selected: bool):
        if self._selected != selected:
            self._selected = selected
            self.queue_draw()

    def set_photo(self, photo: dict, pixbuf=None):
        self.photo = photo
        if pixbuf is not None:
            self.pixbuf = pixbuf
        self.queue_draw()

    def _enter(self, *args):
        self._hover = True
        self.queue_draw()

    def _leave(self, *args):
        self._hover = False
        self.queue_draw()

    def _pressed(self, gesture, n_press, x, y):
        state = 0
        try:
            ev = gesture.get_current_event()
            if ev is not None:
                state = ev.get_modifier_state()
        except Exception:
            pass
        if n_press >= 2:
            if self.on_open:
                self.on_open(self.photo["id"])
            return
        if self.on_click:
            self.on_click(self.photo["id"], state, n_press)

    def _draw(self, area, cr, w, h):
        if w <= 2 or h <= 2:
            return
        p = self.photo
        rad = 12.0
        # card background
        rounded_rect(cr, 0.5, 0.5, w - 1, h - 1, rad)
        if self._hover:
            cr.set_source_rgba(0.105, 0.121, 0.145, 1.0)
        else:
            cr.set_source_rgba(0.063, 0.074, 0.090, 1.0)
        cr.fill()

        # image (contained)
        cr.save()
        rounded_rect(cr, 1.0, 1.0, w - 2.0, h - 2.0, rad - 1)
        cr.clip()
        if self.pixbuf is not None:
            iw, ih = self.pixbuf.get_width(), self.pixbuf.get_height()
            if iw > 0 and ih > 0:
                s = min((w - 2) / iw, (h - 2) / ih)
                dw, dh = iw * s, ih * s
                dx, dy = (w - dw) / 2.0, (h - dh) / 2.0
                cr.save()
                cr.translate(dx, dy)
                cr.scale(s, s)
                Gdk.cairo_set_source_pixbuf(cr, self.pixbuf, 0, 0)
                cr.get_source().set_filter(cairo.FILTER_GOOD)
                cr.paint()
                cr.restore()
        else:
            # placeholder
            cr.set_source_rgba(0.10, 0.11, 0.14, 1.0)
            cr.rectangle(0, 0, w, h)
            cr.fill()
            cr.set_source_rgba(1, 1, 1, 0.08)
            cr.arc(w / 2, h / 2, 16, 0, 2 * math.pi)
            cr.fill()

        # bottom gradient for caption legibility
        grad = cairo.LinearGradient(0, h - 62, 0, h)
        grad.add_color_stop_rgba(0.0, 0.02, 0.025, 0.035, 0.0)
        grad.add_color_stop_rgba(1.0, 0.02, 0.025, 0.035, 0.88)
        cr.set_source(grad)
        cr.rectangle(0, h - 62, w, 62)
        cr.fill()
        # subtle top gradient for pills
        grad2 = cairo.LinearGradient(0, 0, 0, 44)
        grad2.add_color_stop_rgba(0.0, 0.02, 0.025, 0.035, 0.45)
        grad2.add_color_stop_rgba(1.0, 0.02, 0.025, 0.035, 0.0)
        cr.set_source(grad2)
        cr.rectangle(0, 0, w, 44)
        cr.fill()
        cr.restore()

        # format pill (top-left)
        fmt = (p.get("format") or p.get("ext") or "").upper()
        if "PRORAW" in fmt:
            pill = "PRORAW"
        elif "SONY" in fmt or p.get("raw"):
            pill = "RAW"
        else:
            pill = {"JPEG": "JPG"}.get(fmt, fmt)
        is_raw = bool(p.get("raw"))
        tw = max(26.0, len(pill) * 6.2 + 12.0)
        px, py, ph_ = 8.0, 8.0, 18.0
        if self._selected:
            px = 34.0
        rounded_rect(cr, px, py, tw, ph_, 6)
        cr.set_source_rgba(0.03, 0.035, 0.045, 0.70)
        cr.fill()
        if is_raw:
            cr.set_source_rgba(*theme.ACCENT_RGB, 0.95)
        else:
            cr.set_source_rgba(0.9, 0.9, 0.9, 0.70)
        _pango_text(cr, pill, px + 6.0, py + 2.2, 7.6, weight=Pango.Weight.BOLD, max_width=tw)

        # selected badge
        if self._selected:
            cx, cy, r = 19.0, 17.0, 9.0
            cr.arc(cx, cy, r, 0, 2 * math.pi)
            cr.set_source_rgba(*theme.ACCENT_RGB, 1.0)
            cr.fill()
            cr.set_source_rgba(0.10, 0.08, 0.04, 1.0)
            cr.set_line_width(1.8)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.move_to(cx - 3.8, cy + 0.3)
            cr.line_to(cx - 1.0, cy + 3.0)
            cr.line_to(cx + 4.2, cy - 3.0)
            cr.stroke()

        # favorite heart (top-right)
        if p.get("favorite"):
            icon = icon_pixbuf("heart-filled", 15, theme.ACCENT)
            if icon is not None:
                Gdk.cairo_set_source_pixbuf(cr, icon, w - 25.0, 8.0)
                cr.paint()

        # edited indicator dot + filename
        name = p.get("filename", "")
        tx = 11.0
        ty = h - 31.0
        if p.get("edited"):
            cr.arc(tx + 3.0, ty + 11.0, 3.0, 0, 2 * math.pi)
            cr.set_source_rgba(*theme.ACCENT_RGB, 1.0)
            cr.fill()
            tx += 11.0
        maxw = w - tx - 10.0 - 48.0
        if p.get("rating", 0) == 0:
            maxw = w - tx - 10.0
        _pango_text(cr, name, tx, ty, 9.2, color=(0.96, 0.95, 0.92, 0.96), weight=Pango.Weight.SEMIBOLD,
                    max_width=max(20.0, maxw))
        # stars bottom-right
        rating = int(p.get("rating") or 0)
        if rating > 0:
            for i in range(5):
                sx = w - 13.0 - (4 - i) * 10.5
                filled = i < rating
                col = (*theme.ACCENT_RGB, 0.95) if filled else (1, 1, 1, 0.20)
                draw_star(cr, sx, h - 18.5, 4.0, filled, col)

        # border
        rounded_rect(cr, 0.75, 0.75, w - 1.5, h - 1.5, rad - 0.75)
        if self._selected:
            cr.set_source_rgba(*theme.ACCENT_RGB, 0.95)
            cr.set_line_width(2.0)
        elif self._hover:
            cr.set_source_rgba(*theme.ACCENT_RGB, 0.42)
            cr.set_line_width(1.2)
        else:
            cr.set_source_rgba(1, 1, 1, 0.07)
            cr.set_line_width(1.0)
        cr.stroke()


# ===========================================================================
# Curve editor
# ===========================================================================


class CurveEditor(Gtk.DrawingArea):
    def __init__(self, points=None, color="#B57EDC", histogram=None, interp="pchip", tension=0.5,
                 on_change: Callable | None = None, on_start: Callable | None = None, on_end: Callable | None = None):
        super().__init__()
        self.points = [list(map(float, p)) for p in (points or [[0.0, 0.0], [1.0, 1.0]])]
        self.color = color
        self.hist = histogram
        self.interp = interp
        self.tension = tension
        self.on_change = on_change
        self.on_start = on_start
        self.on_end = on_end
        self._selected = -1
        self._drag_idx = None
        self._hover_idx = -1
        self._active = False
        self.PAD = 16.0
        self.set_size_request(-1, 190)
        self.set_hexpand(True)
        self.set_draw_func(self._draw)
        self.set_can_target(True)
        click = Gtk.GestureClick()
        click.connect("pressed", self._on_pressed)
        click.connect("released", self._on_released)
        self.add_controller(click)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.add_controller(drag)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self.add_controller(motion)

    # ------------- coordinate transforms
    def _plot(self):
        w, h = self.get_width(), self.get_height()
        return self.PAD, self.PAD, max(1.0, w - 2 * self.PAD), max(1.0, h - 2 * self.PAD)

    def _to_px(self, x, y):
        px, py, pw, ph = self._plot()
        return px + x * pw, py + (1.0 - y) * ph

    def _to_data(self, sx, sy):
        px, py, pw, ph = self._plot()
        return (sx - px) / pw, 1.0 - (sy - py) / ph

    def _hit(self, sx, sy):
        best, bd = -1, 13.0
        for i, (x, y) in enumerate(self.points):
            px, py = self._to_px(x, y)
            d = math.hypot(px - sx, py - sy)
            if d < bd:
                best, bd = i, d
        return best

    # ------------- public API
    def set_points(self, points):
        self.points = [list(map(float, p)) for p in points]
        self._selected = -1
        self._drag_idx = None
        self.queue_draw()

    def set_color(self, color):
        self.color = color
        self.queue_draw()

    def set_histogram(self, hist):
        self.hist = hist
        self.queue_draw()

    def set_interp(self, interp, tension=0.5):
        self.interp = interp
        self.tension = tension
        self.queue_draw()

    # ------------- events
    def _begin(self):
        if not self._active:
            self._active = True
            if self.on_start:
                self.on_start("curve")

    def _finish(self):
        if self._active:
            self._active = False
            if self.on_end:
                self.on_end("curve")

    def _on_pressed(self, gesture, n_press, x, y):
        hit = self._hit(x, y)
        if n_press >= 2:
            if hit >= 0 and len(self.points) > 2:
                self._begin()
                del self.points[hit]
                self._selected = -1
                self._changed()
                self._finish()
            return
        if hit >= 0:
            self._selected = hit
            self.queue_draw()
            return
        # add a control point
        dx, dy = self._to_data(x, y)
        dx = max(0.015, min(0.985, dx))
        dy = max(0.0, min(1.0, dy))
        if any(abs(p[0] - dx) < 0.015 for p in self.points):
            return
        self._begin()
        self.points.append([dx, dy])
        self.points.sort(key=lambda p: p[0])
        self._selected = next(i for i, p in enumerate(self.points) if abs(p[0] - dx) < 1e-9)
        self._changed()
        self._finish()

    def _on_released(self, gesture, n_press, x, y):
        if self._drag_idx is None:
            self._finish()

    def _on_drag_begin(self, gesture, sx, sy):
        hit = self._hit(sx, sy)
        if hit < 0:
            self._drag_idx = None
            return
        self._drag_idx = hit
        self._selected = hit
        self._begin()

    def _on_drag_update(self, gesture, offx, offy):
        if self._drag_idx is None:
            return
        idx = self._drag_idx
        px, py, pw, ph = self._plot()
        sx = None
        try:
            ok, sx, sy = gesture.get_start_point()
        except Exception:
            sx = None
        if sx is None:
            # fall back: current pointer minus offset is start; use current point coords
            start_px, start_py = self._to_px(*self.points[idx])
        else:
            start_px, start_py = sx, sy
        dx0, dy0 = self._to_data(start_px, start_py)
        nx = dx0 + offx / pw
        ny = dy0 - offy / ph
        lo = self.points[idx - 1][0] + 0.012 if idx > 0 else 0.0
        hi = self.points[idx + 1][0] - 0.012 if idx < len(self.points) - 1 else 1.0
        self.points[idx][0] = max(lo, min(hi, nx))
        self.points[idx][1] = max(0.0, min(1.0, ny))
        self._changed()

    def _on_drag_end(self, gesture, offx, offy):
        self._drag_idx = None
        self._finish()

    def _on_motion(self, controller, x, y):
        h = self._hit(x, y)
        if h != self._hover_idx:
            self._hover_idx = h
            self.queue_draw()

    def _on_leave(self, controller):
        self._hover_idx = -1
        self.queue_draw()

    def _changed(self):
        self.queue_draw()
        if self.on_change:
            self.on_change([list(p) for p in self.points])

    # ------------- draw
    def _draw(self, area, cr, w, h):
        if w <= 4 or h <= 4:
            return
        px, py, pw, ph = self._plot()
        rounded_rect(cr, 0.5, 0.5, w - 1, h - 1, 11)
        cr.set_source_rgba(0.043, 0.051, 0.067, 1.0)
        cr.fill()
        rounded_rect(cr, 0.5, 0.5, w - 1, h - 1, 11)
        cr.set_source_rgba(1, 1, 1, 0.075)
        cr.set_line_width(1)
        cr.stroke()

        # plot area clip
        cr.save()
        cr.rectangle(px, py, pw, ph)
        cr.clip()
        # histogram
        if self.hist is not None:
            hist = np.asarray(self.hist)
            luma = hist if hist.ndim == 1 else hist.mean(axis=0)
            base = py + ph
            cr.set_operator(cairo.OPERATOR_ADD)
            cr.move_to(px, base)
            for i in range(len(luma)):
                cr.line_to(px + i / (len(luma) - 1) * pw, base - float(min(1.0, luma[i])) * ph * 0.88)
            cr.line_to(px + pw, base)
            cr.close_path()
            cr.set_source_rgba(0.55, 0.58, 0.66, 0.22)
            cr.fill()
            cr.set_operator(cairo.OPERATOR_OVER)
        # grid
        cr.set_line_width(1.0)
        for i in range(1, 4):
            gx = px + pw * i / 4.0
            gy = py + ph * i / 4.0
            cr.set_source_rgba(1, 1, 1, 0.055)
            cr.move_to(gx, py)
            cr.line_to(gx, py + ph)
            cr.move_to(px, gy)
            cr.line_to(px + pw, gy)
            cr.stroke()
        # diagonal identity
        cr.set_source_rgba(1, 1, 1, 0.13)
        cr.set_dash([3.0, 4.0])
        cr.move_to(px, py + ph)
        cr.line_to(px + pw, py)
        cr.stroke()
        cr.set_dash([])
        # curve
        lut = curve_lut(self.points, self.interp, self.tension, 200)
        col = rgba(self.color, 1.0)
        cr.move_to(px, py + ph - float(lut[0]) * ph)
        for i in range(1, len(lut)):
            cr.line_to(px + i / (len(lut) - 1) * pw, py + ph - float(lut[i]) * ph)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_source_rgba(col[0], col[1], col[2], 0.16)
        cr.set_line_width(8.0)
        cr.stroke()
        cr.move_to(px, py + ph - float(lut[0]) * ph)
        for i in range(1, len(lut)):
            cr.line_to(px + i / (len(lut) - 1) * pw, py + ph - float(lut[i]) * ph)
        cr.set_source_rgba(*col)
        cr.set_line_width(2.2)
        cr.stroke()
        # control points
        for i, (dx, dy) in enumerate(self.points):
            cx, cy = self._to_px(dx, dy)
            sel = (i == self._selected) or (i == self._hover_idx) or (i == self._drag_idx)
            r = 5.2 if sel else 4.0
            if sel:
                cr.arc(cx, cy, r + 4.0, 0, 2 * math.pi)
                cr.set_source_rgba(col[0], col[1], col[2], 0.18)
                cr.fill()
            cr.arc(cx, cy, r, 0, 2 * math.pi)
            cr.set_source_rgba(0.043, 0.051, 0.067, 1.0)
            cr.fill_preserve()
            cr.set_source_rgba(*col)
            cr.set_line_width(2.0)
            cr.stroke()
            if sel:
                cr.arc(cx, cy, r * 0.42, 0, 2 * math.pi)
                cr.set_source_rgba(*col)
                cr.fill()
        cr.restore()


# ===========================================================================
# Colour wheel
# ===========================================================================


def _hsv_rgb(h, s=1.0, v=1.0):
    h = (h % 360.0) / 60.0
    c = v * s
    x = c * (1 - abs(h % 2 - 1))
    z = 0.0
    if h < 1:
        r, g, b = c, x, z
    elif h < 2:
        r, g, b = x, c, z
    elif h < 3:
        r, g, b = z, c, x
    elif h < 4:
        r, g, b = z, x, c
    elif h < 5:
        r, g, b = x, z, c
    else:
        r, g, b = c, z, x
    m = v - c
    return r + m, g + m, b + m


class ColorWheel(Gtk.DrawingArea):
    SIZE = 158

    def __init__(self, hue=0.0, sat=0.0, on_change: Callable | None = None,
                 on_start: Callable | None = None, on_end: Callable | None = None):
        super().__init__()
        self.hue = float(hue) % 360.0
        self.sat = max(0.0, min(1.0, float(sat)))
        self.on_change = on_change
        self.on_start = on_start
        self.on_end = on_end
        self._active = False
        self._drag = False
        self.set_size_request(self.SIZE, self.SIZE)
        self.set_halign(Gtk.Align.CENTER)
        self.set_draw_func(self._draw)
        self.set_can_target(True)
        try:
            self.set_cursor(Gdk.Cursor.new_from_name("crosshair", None))
        except Exception:
            pass
        click = Gtk.GestureClick()
        click.connect("pressed", self._on_pressed)
        click.connect("released", self._on_released)
        self.add_controller(click)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.add_controller(drag)

    def _geom(self):
        w, h = self.get_width(), self.get_height()
        cx, cy = w / 2.0, h / 2.0
        R = max(8.0, min(w, h) / 2.0 - 10.0)
        return cx, cy, R

    def set_hue_sat(self, hue, sat):
        self.hue = float(hue) % 360.0
        self.sat = max(0.0, min(1.0, float(sat)))
        self.queue_draw()

    def _begin(self):
        if not self._active:
            self._active = True
            if self.on_start:
                self.on_start("grade")

    def _finish(self):
        if self._active:
            self._active = False
            if self.on_end:
                self.on_end("grade")

    def _update_from_xy(self, x, y):
        cx, cy, R = self._geom()
        dx, dy = x - cx, y - cy
        dist = math.hypot(dx, dy)
        if dist < 2.5:
            # centre: keep hue, zero saturation
            self.sat = 0.0
        else:
            self.hue = (math.degrees(math.atan2(-dy, dx)) + 360.0) % 360.0
            self.sat = max(0.0, min(1.0, dist / R))
        self.queue_draw()
        if self.on_change:
            self.on_change(self.hue, self.sat * 100.0)

    def _on_pressed(self, gesture, n_press, x, y):
        self._begin()
        self._drag = True
        self._update_from_xy(x, y)

    def _on_released(self, gesture, n_press, x, y):
        if not self._drag:
            self._finish()

    def _on_drag_begin(self, gesture, sx, sy):
        self._drag = True
        self._begin()
        self._update_from_xy(sx, sy)

    def _on_drag_update(self, gesture, offx, offy):
        try:
            ok, sx, sy = gesture.get_start_point()
        except Exception:
            return
        if ok:
            self._update_from_xy(sx + offx, sy + offy)

    def _on_drag_end(self, gesture, offx, offy):
        self._drag = False
        self._finish()

    def _draw(self, area, cr, w, h):
        if w < 20 or h < 20:
            return
        cx, cy, R = self._geom()
        # soft outer shadow
        cr.arc(cx, cy, R + 4, 0, 2 * math.pi)
        cr.set_source_rgba(0, 0, 0, 0.22)
        cr.fill()
        # wheel wedges
        n = 180
        step = 2 * math.pi / n
        for i in range(n):
            a0 = i * step
            a1 = a0 + step + 0.004
            h_deg = (i * 360.0 / n)
            r_, g_, b_ = _hsv_rgb(h_deg, 1.0, 1.0)
            cr.move_to(cx, cy)
            cr.arc(cx, cy, R, a0, a1)
            cr.close_path()
            pat = cairo.RadialGradient(cx, cy, 0.0, cx, cy, R)
            pat.add_color_stop_rgb(0.0, 0.97, 0.97, 0.97)
            pat.add_color_stop_rgb(0.25, 0.75 + 0.25 * r_, 0.75 + 0.25 * g_, 0.75 + 0.25 * b_)
            pat.add_color_stop_rgb(0.55, 0.38 + 0.62 * r_, 0.38 + 0.62 * g_, 0.38 + 0.62 * b_)
            pat.add_color_stop_rgb(1.0, r_, g_, b_)
            cr.set_source(pat)
            cr.fill()
        # tinted zones overlay? keep pure wheel
        # rim
        cr.arc(cx, cy, R, 0, 2 * math.pi)
        cr.set_source_rgba(1, 1, 1, 0.18)
        cr.set_line_width(1.2)
        cr.stroke()
        cr.arc(cx, cy, R - 1.4, 0, 2 * math.pi)
        cr.set_source_rgba(0, 0, 0, 0.35)
        cr.set_line_width(1.0)
        cr.stroke()
        # marker
        ang = math.radians(self.hue)
        mx = cx + math.cos(ang) * self.sat * R
        my = cy - math.sin(ang) * self.sat * R
        mr_, mg_, mb_ = _hsv_rgb(self.hue, self.sat, 1.0)
        cr.arc(mx, my, 9.0, 0, 2 * math.pi)
        cr.set_source_rgba(0, 0, 0, 0.55)
        cr.fill()
        cr.arc(mx, my, 6.5, 0, 2 * math.pi)
        cr.set_source_rgb(mr_, mg_, mb_)
        cr.fill_preserve()
        cr.set_source_rgba(1, 1, 1, 0.95)
        cr.set_line_width(2.0)
        cr.stroke()


# ===========================================================================
# Toast
# ===========================================================================


class Toast(Gtk.Revealer):
    def __init__(self):
        super().__init__()
        self.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
        self.set_transition_duration(180)
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.END)
        self.set_margin_bottom(26)
        self.box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.box.add_css_class("toast")
        self.icon = Gtk.Image()
        self.label = Gtk.Label(label="")
        self.box.append(self.icon)
        self.box.append(self.label)
        self.set_child(self.box)
        self._timer = 0
        self.set_can_target(False)

    def show(self, message: str, kind: str = "info", timeout: int = 3200):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        name = {"success": "check", "error": "info", "info": "sparkle"}.get(kind, "sparkle")
        color = {"success": theme.ACCENT_2, "error": theme.DANGER}.get(kind, theme.ACCENT)
        self.icon.set_from_file(icon_image_path(name, color))
        self.icon.set_pixel_size(15)
        self.label.set_label(message)
        if kind == "error":
            self.box.add_css_class("error")
        else:
            self.box.remove_css_class("error")
        self.set_reveal_child(True)
        if timeout > 0:
            self._timer = GLib.timeout_add(timeout, self._hide)

    def _hide(self):
        self._timer = 0
        self.set_reveal_child(False)
        return False


# ===========================================================================
# Small helpers
# ===========================================================================


def make_button(label: str = "", icon: str | None = None, on_click: Callable | None = None,
                css: str = "ghost-btn", icon_size: int = 15, icon_color: str = theme.TEXT,
                tooltip: str | None = None, spacing: int = 7) -> Gtk.Button:
    btn = Gtk.Button()
    btn.add_css_class(css)
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)
    box.set_halign(Gtk.Align.CENTER)
    if icon:
        box.append(icon_image(icon, icon_size, icon_color))
    if label:
        box.append(Gtk.Label(label=label))
    btn.set_child(box)
    if tooltip:
        btn.set_tooltip_text(tooltip)
    if on_click:
        btn.connect("clicked", lambda *_: on_click())
    return btn


def make_icon_button(icon: str, tooltip: str, on_click: Callable | None = None, size: int = 34,
                     icon_size: int = 16, color: str = theme.MUTED, css: str = "icon-btn") -> Gtk.Button:
    btn = Gtk.Button()
    btn.add_css_class(css)
    btn.set_size_request(size, size)
    btn.set_valign(Gtk.Align.CENTER)
    btn.set_child(icon_image(icon, icon_size, color))
    btn.set_tooltip_text(tooltip)
    if on_click:
        btn.connect("clicked", lambda *_: on_click())
    return btn


def make_entry(placeholder: str = "", text: str = "", width_chars: int = 20, on_change: Callable | None = None) -> Gtk.Entry:
    e = Gtk.Entry()
    e.set_placeholder_text(placeholder)
    if text:
        e.set_text(text)
    e.set_width_chars(width_chars)
    if on_change:
        e.connect("changed", lambda w: on_change(w.get_text()))
    return e


def clear_box(box: Gtk.Widget):
    ch = box.get_first_child()
    while ch is not None:
        nxt = ch.get_next_sibling()
        box.remove(ch)
        ch = nxt


def set_label(el: Gtk.Widget, text: str):
    if isinstance(el, Gtk.Label):
        el.set_label(text)
    elif isinstance(el, Gtk.Button):
        el.set_label(text)


# ===========================================================================
# Logo mark
# ===========================================================================


class LogoMark(Gtk.DrawingArea):
    def __init__(self, size=30):
        super().__init__()
        self.set_size_request(size, size)
        self.set_valign(Gtk.Align.CENTER)
        self._size = size
        self.set_draw_func(self._draw)

    def _draw(self, area, cr, w, h):
        s = min(w, h)
        r = s * 0.29
        rounded_rect(cr, 0.5, 0.5, s - 1, s - 1, r)
        pat = cairo.LinearGradient(0, 0, s, s)
        pat.add_color_stop_rgb(0.0, 0.827, 0.678, 1.000)
        pat.add_color_stop_rgb(0.55, 0.710, 0.494, 0.863)
        pat.add_color_stop_rgb(1.0, 0.588, 0.392, 0.784)
        cr.set_source(pat)
        cr.fill()
        # inner subtle highlight
        rounded_rect(cr, 1.5, 1.5, s - 3, s - 3, r - 1)
        cr.set_source_rgba(1, 1, 1, 0.16)
        cr.set_line_width(1.0)
        cr.stroke()
        # math curve: y = smooth S-curve with control nodes
        cr.set_source_rgba(0.102, 0.063, 0.200, 0.95)
        cr.set_line_width(s * 0.075)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.move_to(s * 0.22, s * 0.72)
        cr.curve_to(s * 0.36, s * 0.72, s * 0.38, s * 0.30, s * 0.52, s * 0.30)
        cr.curve_to(s * 0.66, s * 0.30, s * 0.66, s * 0.62, s * 0.80, s * 0.38)
        cr.stroke()
        # nodes
        for nx, ny in ((0.22, 0.72), (0.52, 0.30), (0.80, 0.38)):
            cr.arc(s * nx, s * ny, s * 0.055, 0, 2 * math.pi)
            cr.set_source_rgb(0.937, 0.914, 1.000)
            cr.fill()


# ===========================================================================
# Filmstrip thumbnail
# ===========================================================================


class FilmCard(Gtk.DrawingArea):
    def __init__(self, photo: dict, pixbuf, on_click: Callable | None = None, active=False, size=(68, 52)):
        super().__init__()
        self.photo = photo
        self.pixbuf = pixbuf
        self.on_click = on_click
        self.active = active
        self._hover = False
        self.w0, self.h0 = size
        self.set_size_request(self.w0, self.h0)
        self.set_halign(Gtk.Align.CENTER)
        self.set_draw_func(self._draw)
        self.set_can_target(True)
        try:
            self.set_cursor(Gdk.Cursor.new_from_name("pointer", None))
        except Exception:
            pass
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self._enter)
        motion.connect("leave", self._leave)
        self.add_controller(motion)
        click = Gtk.GestureClick()
        click.connect("pressed", lambda g, n, x, y: self.on_click(self.photo["id"]) if self.on_click else None)
        self.add_controller(click)

    def _enter(self, *a):
        self._hover = True
        self.queue_draw()

    def _leave(self, *a):
        self._hover = False
        self.queue_draw()

    def set_active(self, active):
        if self.active != active:
            self.active = active
            self.queue_draw()

    def _draw(self, area, cr, w, h):
        if w < 4 or h < 4:
            return
        rad = 7.0
        rounded_rect(cr, 0.5, 0.5, w - 1, h - 1, rad)
        cr.set_source_rgba(0.07, 0.08, 0.10, 1.0)
        cr.fill()
        cr.save()
        rounded_rect(cr, 1, 1, w - 2, h - 2, rad - 1)
        cr.clip()
        if self.pixbuf is not None:
            iw, ih = self.pixbuf.get_width(), self.pixbuf.get_height()
            if iw > 0 and ih > 0:
                s = max((w - 2) / iw, (h - 2) / ih)
                dw, dh = iw * s, ih * s
                cr.translate((w - dw) / 2, (h - dh) / 2)
                cr.scale(s, s)
                Gdk.cairo_set_source_pixbuf(cr, self.pixbuf, 0, 0)
                cr.get_source().set_filter(cairo.FILTER_GOOD)
                cr.paint()
        else:
            cr.set_source_rgba(0.13, 0.15, 0.18, 1)
            cr.rectangle(0, 0, w, h)
            cr.fill()
        cr.restore()
        if self.photo.get("edited"):
            cr.arc(w - 8.5, h - 8.5, 3.0, 0, 2 * math.pi)
            cr.set_source_rgba(*theme.ACCENT_RGB, 1.0)
            cr.fill()
            cr.arc(w - 8.5, h - 8.5, 4.6, 0, 2 * math.pi)
            cr.set_source_rgba(0.04, 0.045, 0.055, 0.85)
            cr.set_line_width(1.3)
            cr.stroke()
        rounded_rect(cr, 0.75, 0.75, w - 1.5, h - 1.5, rad - 0.75)
        if self.active:
            cr.set_source_rgba(*theme.ACCENT_RGB, 1.0)
            cr.set_line_width(2.0)
        elif self._hover:
            cr.set_source_rgba(*theme.ACCENT_RGB, 0.5)
            cr.set_line_width(1.2)
        else:
            cr.set_source_rgba(1, 1, 1, 0.08)
            cr.set_line_width(1.0)
        cr.stroke()
