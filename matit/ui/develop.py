"""Develop view: filmstrip, GPU canvas, adjustment panel with mathematical
algorithm drawers, tone curve, colour mixer/grading, crop tool and presets."""

from __future__ import annotations

import copy
import math
import threading
import time
from collections import OrderedDict

import cairo
import gi
import numpy as np

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

from .. import rawio
from ..algorithms import (
    ALGORITHMS,
    ALGO_KEY,
    CROP_ASPECTS,
    CURVE_CHANNELS,
    DEFAULT_SETTINGS,
    GRADE_ZONES,
    HSL_BANDS,
    SECTIONS,
    aspect_value,
    default_settings,
    normalize_settings,
    fmt_value,
)
from ..presets import PRESETS, preset_override
from . import theme
from .canvas import ImageCanvas
from .icons import icon_image
from .widgets import (
    AlgorithmDrawer,
    ColorWheel,
    CurveEditor,
    FilmCard,
    HistogramWidget,
    MatSlider,
    PanelSection,
    SegTabs,
    clear_box,
    make_button,
    make_icon_button,
    rgba,
    icon_image_path,
)


def overline(text, margin_top=10, margin_bottom=2):
    l = Gtk.Label(label=text, xalign=0)
    l.add_css_class("overline")
    l.set_margin_top(margin_top)
    l.set_margin_bottom(margin_bottom)
    return l


class PresetSwatch(Gtk.DrawingArea):
    def __init__(self, colors, width=156, height=54):
        super().__init__()
        self.c1 = theme.hex_to_rgb(colors[0])
        self.c2 = theme.hex_to_rgb(colors[1])
        self.set_size_request(width, height)
        self.set_draw_func(self._draw)

    def _draw(self, area, cr, w, h):
        from .widgets import rounded_rect

        rounded_rect(cr, 0, 0, w, h, 12)
        cr.set_source_rgba(0.07, 0.08, 0.10, 1)
        cr.fill()
        rounded_rect(cr, 0, 0, w, h, 12)
        cr.save()
        cr.clip()
        pat = cairo.LinearGradient(0, 0, w, h)
        pat.add_color_stop_rgb(0, *self.c1)
        pat.add_color_stop_rgb(1, *self.c2)
        cr.set_source(pat)
        cr.paint()
        # soft glossy highlight + subtle math grid
        hl = cairo.LinearGradient(0, 0, 0, h)
        hl.add_color_stop_rgba(0, 1, 1, 1, 0.18)
        hl.add_color_stop_rgba(0.55, 1, 1, 1, 0.0)
        hl.add_color_stop_rgba(1, 0, 0, 0, 0.22)
        cr.set_source(hl)
        cr.paint()
        cr.set_source_rgba(1, 1, 1, 0.10)
        cr.set_line_width(1)
        for i in (1, 2):
            cr.move_to(w * i / 3, 0)
            cr.line_to(w * i / 3, h)
            cr.move_to(0, h * i / 3)
            cr.line_to(w, h * i / 3)
            cr.stroke()
        cr.restore()
        rounded_rect(cr, 0.5, 0.5, w - 1, h - 1, 12)
        cr.set_source_rgba(1, 1, 1, 0.08)
        cr.set_line_width(1)
        cr.stroke()


class DevelopView(Gtk.Box):
    def __init__(self, owner):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.owner = owner
        self.catalog = owner.catalog
        self.add_css_class("develop-root")
        self.set_hexpand(True)
        self.set_vexpand(True)

        self.photo_id: int | None = None
        self.photo: dict | None = None
        self.settings: dict = default_settings()
        self._rows: dict[str, MatSlider] = {}
        self._drawers: dict[str, AlgorithmDrawer] = {}
        self._revealers: dict[str, Gtk.Revealer] = {}
        self._fx_buttons: dict[str, list] = {}
        self._sections: dict[str, PanelSection] = {}
        self._syncing_fx = False
        self._syncing = False
        self._syncing_before = False
        self._syncing_crop = False

        self._loading_token = 0
        self._preview_cache: "OrderedDict[int, np.ndarray]" = OrderedDict()
        self._undo: list[dict] = []
        self._redo: list[dict] = []
        self._change_active = False
        self._snap: dict | None = None
        self._save_timer = 0
        self._preview_pixels = None
        self._curve_hist = None
        self._hist_curve_key = None
        self.active_band = "red"
        self.active_zone = 0
        self.active_curve = "rgb"
        self.before_mode = False
        self.crop_mode = False
        self._crop_hint_shown = False
        self._renderer_name = ""
        self._last_out_w = 0
        self._last_out_h = 0
        self._last_ms = 0.0
        self._film_pix_cache: dict[int, object] = {}

        self._build_layout()
        self._build_presets_popover()
        self._mark_algo_styles()
        self._update_history_buttons()
        self._update_zoom_label()

    # ================================================================== layout
    def _build_layout(self):
        self._build_filmstrip()
        self.append(self._build_filmstrip_widget())
        self.append(self._build_center())
        self.append(self._build_panel())

    def _build_filmstrip(self):
        self.film_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        self.film_box.set_halign(Gtk.Align.CENTER)
        self.film_box.set_margin_top(2)
        self.film_box.set_margin_bottom(12)
        self.film_cards: dict[int, FilmCard] = {}

    def _build_filmstrip_widget(self):
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        side.add_css_class("filmstrip")
        side.set_size_request(94, -1)
        side.set_hexpand(False)
        lbl = Gtk.Label(label="ROLL")
        lbl.add_css_class("film-label")
        lbl.set_halign(Gtk.Align.CENTER)
        side.append(lbl)
        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_child(self.film_box)
        side.append(sc)
        return side

    def _build_center(self):
        center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        center.set_hexpand(True)
        center.set_vexpand(True)
        center.add_css_class("canvas-wrap")

        # toolbar ----------------------------------------------------------
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bar.set_margin_top(8)
        bar.set_margin_bottom(6)
        bar.set_margin_start(12)
        bar.set_margin_end(12)
        bar.append(make_icon_button("arrow-left", "Back to library (G / Esc)", self.owner.show_library, 32, 16))
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        titles.set_hexpand(True)
        titles.set_margin_start(4)
        self.canvas_title = Gtk.Label(label="", xalign=0)
        self.canvas_title.add_css_class("canvas-title")
        self.canvas_title.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.canvas_meta = Gtk.Label(label="", xalign=0)
        self.canvas_meta.add_css_class("canvas-meta")
        titles.append(self.canvas_title)
        titles.append(self.canvas_meta)
        bar.append(titles)

        # before toggle
        self.before_btn = Gtk.ToggleButton()
        self.before_btn.add_css_class("ghost-btn")
        bb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bb.append(icon_image("compare", 14, theme.MUTED))
        bb.append(Gtk.Label(label="Before"))
        self.before_btn.set_child(bb)
        self.before_btn.set_tooltip_text("Show the unedited photo (B)")
        self.before_btn.connect("toggled", self._on_before_toggled)
        bar.append(self.before_btn)
        self.before_chip = Gtk.Label(label="BEFORE")
        self.before_chip.add_css_class("before-chip")
        self.before_chip.set_valign(Gtk.Align.CENTER)
        self.before_chip.set_visible(False)
        bar.append(self.before_chip)

        # zoom cluster
        zbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=1)
        zbox.add_css_class("canvas-bar")
        zbox.append(make_icon_button("zoom-out", "Zoom out", lambda: self._zoom_step(0.8), 28, 14))
        self.zoom_btn = Gtk.Button(label="Fit")
        self.zoom_btn.add_css_class("subtle-btn")
        self.zoom_btn.set_tooltip_text("Toggle Fit / 100%")
        self.zoom_btn.set_size_request(56, 28)
        self.zoom_btn.connect("clicked", self._on_zoom_btn)
        zbox.append(self.zoom_btn)
        zbox.append(make_icon_button("zoom-in", "Zoom in", lambda: self._zoom_step(1.25), 28, 14))
        zbox.append(make_icon_button("fit", "Fit to window", self._fit, 28, 14))
        bar.append(zbox)

        self.crop_btn = Gtk.ToggleButton()
        self.crop_btn.add_css_class("ghost-btn")
        cb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        cb.append(icon_image("crop", 14, theme.MUTED))
        cb.append(Gtk.Label(label="Crop"))
        self.crop_btn.set_child(cb)
        self.crop_btn.set_tooltip_text("Crop & rotate — drag the frame on the image")
        self.crop_btn.connect("toggled", self._on_crop_btn_toggled)
        bar.append(self.crop_btn)
        center.append(bar)

        # canvas + non-GL message page (placeholder / loading / errors) -----
        # No GTK overlay children are placed above the GLArea: GTK may not
        # allocate them, so crop framing is drawn in GL and status pages are
        # separate Gtk.Stack pages.
        self.canvas_stack = Gtk.Stack()
        self.canvas_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.canvas_stack.set_transition_duration(140)
        self.canvas_stack.set_vexpand(True)
        self.canvas_stack.set_hexpand(True)
        self.canvas = ImageCanvas(hist_callback=self._on_hist, stats_callback=self._on_stats,
                                  gpu_callback=self._on_gpu_info)
        self.canvas.on_crop_start = self._begin_change
        self.canvas.on_crop_end = self._commit_change
        self.canvas.view_callback = self._update_zoom_label
        self.canvas_stack.add_named(self.canvas, "canvas")
        self.canvas_message = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.canvas_message.set_halign(Gtk.Align.CENTER)
        self.canvas_message.set_valign(Gtk.Align.CENTER)
        self.msg_icon = icon_image("image", 36, theme.DIM)
        self.msg_icon.set_halign(Gtk.Align.CENTER)
        self.msg_spinner = Gtk.Spinner()
        self.msg_spinner.set_size_request(22, 22)
        self.msg_spinner.set_halign(Gtk.Align.CENTER)
        self.msg_label = Gtk.Label(label="Select a photo to begin")
        self.msg_label.add_css_class("muted")
        self.msg_label.set_justify(Gtk.Justification.CENTER)
        self.msg_label.set_wrap(True)
        self.msg_label.set_max_width_chars(52)
        self.canvas_message.append(self.msg_icon)
        self.canvas_message.append(self.msg_spinner)
        self.canvas_message.append(self.msg_label)
        self.canvas_stack.add_named(self.canvas_message, "message")
        self.canvas_stack.set_visible_child_name("message")
        center.append(self.canvas_stack)

        # status bar -------------------------------------------------------
        status = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        status.set_margin_top(5)
        status.set_margin_bottom(6)
        status.set_margin_start(14)
        status.set_margin_end(14)
        self.status_left = Gtk.Label(label="", xalign=0)
        self.status_left.add_css_class("small")
        self.status_left.add_css_class("muted")
        self.status_left.set_valign(Gtk.Align.CENTER)
        status.append(self.status_left)
        sp = Gtk.Box()
        sp.set_hexpand(True)
        status.append(sp)
        self.status_gpu = Gtk.Label(label="GPU warming up…", xalign=1)
        self.status_gpu.add_css_class("small")
        self.status_gpu.add_css_class("dim")
        self.status_gpu.set_valign(Gtk.Align.CENTER)
        status.append(self.status_gpu)
        status.set_size_request(-1, 26)
        center.append(status)
        self.status_bar = status
        self.center = center
        return center

    # ================================================================== panel header / shell
    def _build_panel(self):
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        panel.add_css_class("panel-right")
        panel.set_size_request(396, -1)
        panel.set_hexpand(False)
        self.panel = panel

        # header -----------------------------------------------------------
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        head.set_margin_top(12)
        head.set_margin_bottom(6)
        head.set_margin_start(16)
        head.set_margin_end(10)
        tv = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        tv.set_hexpand(True)
        tl = Gtk.Label(label="Edit", xalign=0)
        tl.add_css_class("title-lg")
        self.edit_sub = Gtk.Label(label="No photo", xalign=0)
        self.edit_sub.add_css_class("tiny")
        self.edit_sub.add_css_class("muted")
        self.edit_sub.set_ellipsize(Pango.EllipsizeMode.END)
        tv.append(tl)
        tv.append(self.edit_sub)
        head.append(tv)
        self.undo_btn = make_icon_button("undo", "Undo (Ctrl+Z)", self.undo, 32, 15, theme.TEXT)
        self.redo_btn = make_icon_button("redo", "Redo (Ctrl+Shift+Z)", self.redo, 32, 15, theme.TEXT)
        self.copy_btn = make_icon_button("copy", "Copy edits (Ctrl+C)", self.copy_edits, 32, 15, theme.TEXT)
        self.paste_btn = make_icon_button("clipboard", "Paste edits (Ctrl+V)", self.paste_edits, 32, 15, theme.TEXT)
        self.reset_btn = make_icon_button("reset", "Reset all edits", self.reset_all, 32, 15, theme.TEXT)
        for b in (self.undo_btn, self.redo_btn, self.copy_btn, self.paste_btn, self.reset_btn):
            head.append(b)
        panel.append(head)

        # presets row ------------------------------------------------------
        prow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        prow.set_margin_start(16)
        prow.set_margin_end(16)
        prow.set_margin_bottom(10)
        self.presets_btn = make_button("Presets", "layers", self._toggle_presets, css="ghost-btn", icon_size=14)
        self.presets_btn.set_hexpand(True)
        prow.append(self.presets_btn)
        pl = Gtk.Label(label=f"{len(PRESETS)} looks")
        pl.add_css_class("tiny")
        pl.add_css_class("dim")
        prow.append(pl)
        panel.append(prow)

        # scrollable sections ---------------------------------------------
        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.panel_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.panel_box.set_margin_bottom(30)
        sc.set_child(self.panel_box)
        panel.append(sc)

        for sec in SECTIONS:
            ps = PanelSection(sec["title"], sec.get("icon", "develop"), open=sec.get("open", False))
            ps.set_manager(self._exclusive_open)
            self._sections[sec["id"]] = ps
            special = sec.get("special")
            if special == "color":
                self._build_color_content(ps.content)
            elif special == "curve":
                self._build_curve_content(ps.content)
            else:
                self._build_generic_section(ps.content, sec)
                if sec.get("special_bottom") == "crop":
                    self._build_crop_content(ps.content)
            self.panel_box.append(ps)
        return panel

    def _exclusive_open(self, sec):
        for other in self._sections.values():
            if other is not sec and other.is_open:
                other.close_silent()

    def _build_generic_section(self, box, sec):
        for sg in sec.get("subgroups", []):
            if sg.get("title"):
                box.append(overline(sg["title"].upper(), 10, 1))
            for feat in sg["features"]:
                fid = feat.get("id") or feat.get("key")
                rows = feat.get("rows") or [feat]
                for r in rows:
                    spec = {"min": r["min"], "max": r["max"], "step": r["step"], "fmt": r["fmt"],
                            "default": r["default"], "mid": r.get("mid")}
                    s = MatSlider(
                        r["key"], r["label"], spec, self.settings.get(r["key"], r["default"]),
                        on_change=self._on_row_change, on_start=self._begin_change, on_end=self._commit_change,
                        on_algo_toggle=lambda key, active, f=fid: self._toggle_drawer(f, active),
                        default=r["default"],
                    )
                    self._rows[r["key"]] = s
                    self._fx_buttons.setdefault(fid, []).append(s.fx_button)
                    box.append(s)
                self._attach_drawer(box, fid)

    def _attach_drawer(self, box, fid):
        drawer = AlgorithmDrawer(fid, self.settings, self._on_algo_change, self._on_param_change,
                                 self._begin_change, self._commit_change)
        rev = Gtk.Revealer()
        rev.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        rev.set_transition_duration(170)
        rev.set_child(drawer)
        rev.set_reveal_child(False)
        box.append(rev)
        self._drawers[fid] = drawer
        self._revealers[fid] = rev

    def _make_fx_row(self, fid, caption="Engine"):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        row.set_margin_top(6)
        lbl = Gtk.Label(label=caption, xalign=0)
        lbl.set_hexpand(True)
        lbl.add_css_class("small")
        lbl.add_css_class("dim")
        row.append(lbl)
        btn = Gtk.ToggleButton(label="ƒ")
        btn.add_css_class("fx-btn")
        btn.set_tooltip_text("Algorithm — choose how this adjustment is computed, read the maths, tune parameters")
        btn.connect("toggled", lambda b: self._toggle_drawer(fid, b.get_active()))
        self._fx_buttons.setdefault(fid, []).append(btn)
        row.append(btn)
        return row

    # ------------------------------------------------------------------ curve
    def _build_curve_content(self, box):
        self.curve_tabs = SegTabs([(c["id"], c["name"]) for c in CURVE_CHANNELS], 0, self._on_curve_channel)
        box.append(self.curve_tabs)
        self.curve_editor = CurveEditor(
            self.settings.get("curve_rgb"), CURVE_CHANNELS[0]["color"], histogram=self._curve_hist,
            interp=self.settings.get("curve_interp", "pchip"), tension=float(self.settings.get("curve_tension", 0.5)),
            on_change=self._on_curve_change, on_start=self._begin_change, on_end=self._commit_change)
        self.curve_editor.set_margin_top(8)
        box.append(self.curve_editor)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hint = Gtk.Label(label="Click to add a point · drag to shape · double-click removes")
        hint.add_css_class("tiny")
        hint.add_css_class("dim")
        hint.set_hexpand(True)
        hint.set_wrap(True)
        row.append(hint)
        rb = make_button("Reset", "reset", self._reset_curve_channel, css="subtle-btn", icon_size=12)
        row.append(rb)
        box.append(row)
        box.append(self._make_fx_row("curve", "Curve interpolation"))
        self._attach_drawer(box, "curve")

    def _on_curve_channel(self, key, idx):
        self.active_curve = key
        ch = next((c for c in CURVE_CHANNELS if c["id"] == key), CURVE_CHANNELS[0])
        self.curve_editor.set_color(ch["color"])
        self.curve_editor.set_points(self.settings.get(ch["key"], [[0.0, 0.0], [1.0, 1.0]]))

    def _on_curve_change(self, points):
        ch = next((c for c in CURVE_CHANNELS if c["id"] == self.active_curve), CURVE_CHANNELS[0])
        self.settings[ch["key"]] = points
        self._settings_changed(ch["key"])

    def _reset_curve_channel(self):
        ch = next((c for c in CURVE_CHANNELS if c["id"] == self.active_curve), CURVE_CHANNELS[0])
        self._begin_change()
        self.settings[ch["key"]] = [[0.0, 0.0], [1.0, 1.0]]
        self.curve_editor.set_points(self.settings[ch["key"]])
        self._settings_changed(ch["key"])
        self._commit_change()

    # ------------------------------------------------------------------ colour mixer + grading
    def _build_color_content(self, box):
        box.append(overline("COLOUR MIXER", 8, 4))
        brows = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
        brows.set_halign(Gtk.Align.CENTER)
        self.band_buttons = []
        first = None
        for i, band in enumerate(HSL_BANDS):
            b = Gtk.ToggleButton()
            b.add_css_class("color-band-btn")
            dot = Gtk.DrawingArea()
            dot.set_size_request(22, 22)
            col = theme.hex_to_rgb(band["color"])
            dot.set_draw_func(self._draw_band_dot, col)
            b.set_child(dot)
            b.set_tooltip_text(band["name"])
            if first is None:
                first = b
            else:
                b.set_group(first)
            b.connect("toggled", self._on_band_toggled, i, band["id"])
            self.band_buttons.append(b)
            brows.append(b)
        box.append(brows)
        self.band_name = Gtk.Label(label="Red", xalign=0)
        self.band_name.add_css_class("title-md")
        self.band_name.set_margin_top(6)
        box.append(self.band_name)
        self.hsl_sliders = []
        self.hsl_keys = []
        for label in ("Hue", "Saturation", "Luminance"):
            spec = {"min": -100, "max": 100, "step": 1, "fmt": "signed", "default": 0, "mid": 0}
            s = MatSlider("hsl_red_h", label, spec, 0.0, on_change=self._on_hsl_change,
                          on_start=self._begin_change, on_end=self._commit_change,
                          on_algo_toggle=lambda key, active: self._toggle_drawer("hsl", active), default=0)
            self.hsl_sliders.append(s)
            box.append(s)
        self._fx_buttons.setdefault("hsl", []).extend([s.fx_button for s in self.hsl_sliders])
        self._attach_drawer(box, "hsl")

        sep = Gtk.Separator()
        sep.set_margin_top(12)
        sep.set_margin_bottom(2)
        box.append(sep)
        box.append(overline("COLOUR GRADING", 8, 4))
        self.zone_tabs = SegTabs([(z["id"], z["name"]) for z in GRADE_ZONES], 0, self._on_zone_change)
        box.append(self.zone_tabs)
        gbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        gbox.set_margin_top(8)
        self.wheel = ColorWheel(210.0, 0.0, on_change=self._on_wheel_change, on_start=self._begin_change,
                                on_end=self._commit_change)
        gbox.append(self.wheel)
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        side.set_hexpand(True)
        self.zone_note = Gtk.Label(label="Shadows", xalign=0)
        self.zone_note.add_css_class("small")
        self.zone_note.add_css_class("muted")
        self.zone_note.set_wrap(True)
        self.zone_note.set_max_width_chars(22)
        side.append(self.zone_note)
        self.grade_sat_slider = MatSlider(
            "grade_sh_s", "Saturation", {"min": 0, "max": 100, "step": 1, "fmt": "int", "default": 0, "mid": None},
            0.0, on_change=self._on_grade_slider, on_start=self._begin_change, on_end=self._commit_change, default=0)
        self.grade_lum_slider = MatSlider(
            "grade_sh_l", "Luminance", {"min": -100, "max": 100, "step": 1, "fmt": "signed", "default": 0, "mid": 0},
            0.0, on_change=self._on_grade_slider, on_start=self._begin_change, on_end=self._commit_change, default=0)
        side.append(self.grade_sat_slider)
        side.append(self.grade_lum_slider)
        gbox.append(side)
        box.append(gbox)
        self.grade_blend_slider = MatSlider(
            "grade_blending", "Blending", {"min": 0, "max": 100, "step": 1, "fmt": "int", "default": 50, "mid": None},
            50.0, on_change=self._on_row_change, on_start=self._begin_change, on_end=self._commit_change, default=50)
        box.append(self.grade_blend_slider)
        self.grade_balance_slider = MatSlider(
            "grade_balance", "Balance", {"min": -100, "max": 100, "step": 1, "fmt": "signed", "default": 0, "mid": 0},
            0.0, on_change=self._on_row_change, on_start=self._begin_change, on_end=self._commit_change,
            on_algo_toggle=lambda key, active: self._toggle_drawer("grading", active), default=0)
        box.append(self.grade_balance_slider)
        self._rows["grade_blending"] = self.grade_blend_slider
        self._fx_buttons.setdefault("grading", []).append(self.grade_balance_slider.fx_button)
        self._attach_drawer(box, "grading")

    def _draw_band_dot(self, area, cr, w, h, col):
        cr.arc(w / 2, h / 2, 8.0, 0, 2 * math.pi)
        cr.set_source_rgb(*col)
        cr.fill()
        cr.arc(w / 2, h / 2, 8.0, 0, 2 * math.pi)
        cr.set_source_rgba(1, 1, 1, 0.25)
        cr.set_line_width(1.0)
        cr.stroke()

    def _on_band_toggled(self, btn, idx, band_id):
        if self._syncing or not btn.get_active():
            return
        self.active_band = band_id
        self._bind_hsl_sliders()

    def _bind_hsl_sliders(self):
        band = next((b for b in HSL_BANDS if b["id"] == self.active_band), HSL_BANDS[0])
        self.band_name.set_label(band["name"])
        for s, suffix in zip(self.hsl_sliders, ("h", "s", "l")):
            key = f"hsl_{band['id']}_{suffix}"
            s.key = key
            s.set_value(float(self.settings.get(key, 0.0)), notify=False)

    def _on_hsl_change(self, key, val):
        self.settings[key] = val
        self._settings_changed(key)

    def _on_zone_change(self, key, idx):
        self.active_zone = idx
        self._bind_zone_controls()

    def _bind_zone_controls(self):
        z = GRADE_ZONES[self.active_zone]
        self.wheel.set_hue_sat(float(self.settings.get(z["hue"], 0.0)), float(self.settings.get(z["sat"], 0.0)) / 100.0)
        for s, k in ((self.grade_sat_slider, z["sat"]), (self.grade_lum_slider, z["lum"])):
            s.key = k
            s.set_value(float(self.settings.get(k, 0.0)), notify=False)
        self._update_zone_note()

    def _update_zone_note(self):
        z = GRADE_ZONES[self.active_zone]
        h = float(self.settings.get(z["hue"], 0.0))
        s = float(self.settings.get(z["sat"], 0.0))
        l = float(self.settings.get(z["lum"], 0.0))
        self.zone_note.set_label(f"{z['name']} tint\nHue {h:.0f}°  ·  Saturation {s:.0f}%\nLuminance {l:+.0f}".replace("+", ""))

    def _on_wheel_change(self, hue, sat):
        z = GRADE_ZONES[self.active_zone]
        self.settings[z["hue"]] = float(hue) % 360.0
        self.settings[z["sat"]] = max(0.0, min(100.0, float(sat)))
        self.grade_sat_slider.set_value(self.settings[z["sat"]], notify=False)
        self._update_zone_note()
        self._settings_changed(z["sat"])

    def _on_grade_slider(self, key, val):
        self.settings[key] = float(val)
        self._update_zone_note()
        self._settings_changed(key)

    # ------------------------------------------------------------------ crop & rotate
    def _build_crop_content(self, box):
        sep = Gtk.Separator()
        sep.set_margin_top(12)
        sep.set_margin_bottom(2)
        box.append(sep)
        box.append(overline("CROP & ROTATE", 8, 4))
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.aspect_dd = Gtk.DropDown.new_from_strings([a[0] for a in CROP_ASPECTS])
        self.aspect_dd.add_css_class("algo-dropdown")
        self.aspect_dd.set_hexpand(True)
        self.aspect_dd.set_tooltip_text("Aspect ratio")
        self.aspect_dd.connect("notify::selected", self._on_aspect_changed)
        row.append(self.aspect_dd)
        row.append(make_icon_button("rotate-left", "Rotate left 90°", lambda: self._rotate(-90), 32, 15))
        row.append(make_icon_button("rotate-right", "Rotate right 90°", lambda: self._rotate(90), 32, 15))
        row.append(make_icon_button("reset", "Reset crop, angle and rotation", self._reset_crop, 32, 14))
        box.append(row)
        self.crop_tool_btn = make_button("Crop tool — frame on the image", "crop", self._toggle_crop_from_panel,
                                         css="ghost-btn", icon_size=14)
        self.crop_tool_btn.set_margin_top(6)
        box.append(self.crop_tool_btn)
        angle_spec = {"min": -45, "max": 45, "step": 0.5, "fmt": "angle", "default": 0.0, "mid": 0}
        s = MatSlider("crop_angle", "Straighten", angle_spec, float(self.settings.get("crop_angle", 0.0)),
                      on_change=self._on_row_change, on_start=self._begin_change, on_end=self._commit_change, default=0)
        self._rows["crop_angle"] = s
        box.append(s)
        hint = Gtk.Label(label="Crop tool shows the uncropped frame — drag corners, edges or move inside. "
                               "Toggle Crop off to see the result with straighten applied.")
        hint.add_css_class("tiny")
        hint.add_css_class("dim")
        hint.set_wrap(True)
        hint.set_margin_top(4)
        box.append(hint)

    def _aspect_index(self, label):
        for i, (name, _) in enumerate(CROP_ASPECTS):
            if name == label:
                return i
        return 0

    def _aspect_px_ratio(self):
        s = self.settings
        src = self.canvas.source
        if src is None:
            sw, sh = 3000, 2000
        else:
            sh, sw = src.shape[:2]
        rot = int(s.get("rotate", 0)) % 360 // 90
        wr, hr = (sw, sh) if rot % 2 == 0 else (sh, sw)
        val = aspect_value(s.get("crop_aspect", "Free"))
        if val is None:
            return None, wr, hr
        if val == "original":
            return wr / max(hr, 1), wr, hr
        return float(val), wr, hr

    def _apply_aspect_to_crop(self):
        ratio, wr, hr = self._aspect_px_ratio()
        if ratio is None:
            return
        R = ratio * hr / max(wr, 1)  # normalised width/height
        s = self.settings
        x, y, w, h = float(s["crop_x"]), float(s["crop_y"]), float(s["crop_w"]), float(s["crop_h"])
        cx, cy = x + w / 2, y + h / 2
        if w / h > R:
            w = h * R
        else:
            h = w / R
        if w > 1.0:
            w = 1.0
            h = w / R
        if h > 1.0:
            h = 1.0
            w = h * R
        w = max(0.02, w)
        h = max(0.02, h)
        x = max(0.0, min(1.0 - w, cx - w / 2))
        y = max(0.0, min(1.0 - h, cy - h / 2))
        s["crop_x"], s["crop_y"], s["crop_w"], s["crop_h"] = x, y, w, h

    def _on_aspect_changed(self, dd, pspec):
        if self._syncing:
            return
        idx = dd.get_selected()
        if idx is None or idx < 0 or idx >= len(CROP_ASPECTS):
            return
        label = CROP_ASPECTS[idx][0]
        if label == self.settings.get("crop_aspect"):
            return
        self._begin_change()
        self.settings["crop_aspect"] = label
        self._apply_aspect_to_crop()
        self._settings_changed("crop_aspect")
        self.canvas.request_overlay_redraw()
        self._commit_change()

    def _rotate(self, delta):
        self._begin_change()
        self.settings["rotate"] = (int(self.settings.get("rotate", 0)) + delta) % 360
        self.settings["crop_x"], self.settings["crop_y"] = 0.0, 0.0
        self.settings["crop_w"], self.settings["crop_h"] = 1.0, 1.0
        self._settings_changed("rotate")
        self.canvas.request_overlay_redraw()
        self._update_header_meta()
        self._commit_change()

    def _reset_crop(self):
        self._syncing = True
        self._begin_change()
        self.settings.update(crop_x=0.0, crop_y=0.0, crop_w=1.0, crop_h=1.0, crop_angle=0.0, rotate=0,
                             crop_aspect="Free")
        self.aspect_dd.set_selected(0)
        if "crop_angle" in self._rows:
            self._rows["crop_angle"].set_value(0.0, notify=False)
        self._syncing = False
        self._settings_changed("crop")
        self.canvas.request_overlay_redraw()
        self._update_header_meta()
        self._commit_change()

    def _toggle_crop_from_panel(self):
        self._set_crop_mode(not self.crop_mode)

    def _on_crop_btn_toggled(self, btn):
        if self._syncing_crop:
            return
        self._set_crop_mode(btn.get_active())

    def _set_crop_mode(self, on: bool):
        on = bool(on)
        if on and self.before_mode:
            self._syncing_before = True
            self.before_btn.set_active(False)
            self._syncing_before = False
            self.before_mode = False
            self.canvas.set_before(False)
        if self.crop_mode == on:
            self._sync_crop_buttons()
            return
        self.crop_mode = on
        self.canvas.set_before(self.before_mode)
        self.canvas.set_crop_mode(on)
        self._sync_crop_buttons()
        self.before_chip.set_visible(self.before_mode and not self.crop_mode)
        self._update_status_left()
        if on and not self._crop_hint_shown:
            self._crop_hint_shown = True
            self.owner.toast.show("Drag the crop frame on the image · toggle Crop off to preview the result")
        # open lens section so crop controls are visible
        if on and "lens" in self._sections:
            self._sections["lens"].open()
            try:
                self.panel_box.get_parent().get_parent().get_vadjustment().set_value(10000)
            except Exception:
                pass

    def _sync_crop_buttons(self):
        self._syncing_crop = True
        self.crop_btn.set_active(self.crop_mode)
        self._syncing_crop = False

    # ================================================================== presets
    def _build_presets_popover(self):
        self.presets_popover = Gtk.Popover()
        self.presets_popover.set_has_arrow(False)
        self.presets_popover.set_position(Gtk.PositionType.BOTTOM)
        try:
            self.presets_popover.set_parent(self.presets_btn)
        except Exception:
            pass
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        outer.set_margin_top(8)
        outer.set_margin_bottom(8)
        outer.set_margin_start(8)
        outer.set_margin_end(8)
        hdr = Gtk.Label(label="LOOKS  ·  one click, fully editable afterwards", xalign=0)
        hdr.add_css_class("overline")
        hdr.set_margin_start(4)
        outer.append(hdr)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_size_request(372, 432)
        grid = Gtk.Grid(column_spacing=8, row_spacing=8)
        for i, preset in enumerate(PRESETS):
            btn = Gtk.Button()
            btn.add_css_class("preset-card")
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            card.append(PresetSwatch(preset["colors"]))
            tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            tb.set_margin_top(7)
            tb.set_margin_bottom(8)
            tb.set_margin_start(10)
            tb.set_margin_end(10)
            nl = Gtk.Label(label=preset["name"], xalign=0)
            nl.add_css_class("small")
            nl.set_markup(f"<b>{preset['name']}</b>")
            tg = Gtk.Label(label=preset["tag"], xalign=0)
            tg.add_css_class("tiny")
            tg.add_css_class("muted")
            tb.append(nl)
            tb.append(tg)
            card.append(tb)
            btn.set_child(card)
            btn.connect("clicked", lambda _b, p=preset: self.apply_preset(p))
            grid.attach(btn, i % 2, i // 2, 1, 1)
        sc.set_child(grid)
        outer.append(sc)
        self.presets_popover.set_child(outer)

    def _toggle_presets(self):
        if self.presets_popover.get_visible():
            self.presets_popover.popdown()
        else:
            self.presets_popover.popup()

    def apply_preset(self, preset):
        old = copy.deepcopy(self.settings)
        self._begin_change()
        new = default_settings()
        for k, v in preset_override(preset).items():
            new[k] = copy.deepcopy(v)
        for k in ("crop_x", "crop_y", "crop_w", "crop_h", "crop_angle", "rotate", "crop_aspect"):
            new[k] = old.get(k, new[k])
        self.settings = normalize_settings(new)
        self.canvas.set_settings(self.settings)
        self._refresh_panel_from_settings()
        self._commit_change()
        try:
            self.presets_popover.popdown()
        except Exception:
            pass
        self.owner.toast.show(f"Look applied — {preset['name']}", "success")

    # ================================================================== algorithm drawers
    def _on_algo_change(self, key, value):
        # settings already updated by the drawer
        self._mark_algo_styles()
        if key == "curve_interp":
            self.curve_editor.set_interp(self.settings.get("curve_interp", "pchip"),
                                         float(self.settings.get("curve_tension", 0.5)))
        self._settings_changed(key)

    def _on_param_change(self, key, value):
        self.settings[key] = value
        if key == "curve_tension":
            self.curve_editor.set_interp(self.settings.get("curve_interp", "pchip"), float(value))
        self._settings_changed(key)

    def _toggle_drawer(self, fid, active):
        if self._syncing_fx or fid not in self._revealers:
            return
        self._syncing_fx = True
        try:
            if active:
                for other, rev in self._revealers.items():
                    if other != fid and rev.get_reveal_child():
                        rev.set_reveal_child(False)
                        for b in self._fx_buttons.get(other, []):
                            if b is not None:
                                b.set_active(False)
            self._revealers[fid].set_reveal_child(bool(active))
            for b in self._fx_buttons.get(fid, []):
                if b is not None:
                    b.set_active(bool(active))
        finally:
            self._syncing_fx = False

    def _mark_algo_styles(self):
        for fid, btns in self._fx_buttons.items():
            group = ALGORITHMS.get(fid)
            if not group:
                continue
            key = ALGO_KEY.get(fid, fid + "_alg")
            first = next(iter(group["options"].keys()))
            active = self.settings.get(key, first) != first
            for b in btns:
                if b is None:
                    continue
                if active:
                    b.add_css_class("fx-active")
                else:
                    b.remove_css_class("fx-active")

    # ================================================================== slider callbacks
    def _on_row_change(self, key, val):
        self.settings[key] = val
        self._settings_changed(key)

    def _settings_changed(self, key=None):
        if key == "crop_angle" and self.crop_mode:
            self._schedule_save()
            return
        self.canvas.settings = self.settings
        self.canvas.invalidate(hist=True)
        self._schedule_save()

    # ================================================================== history & saving
    def _begin_change(self, key=None):
        if not self._change_active:
            self._change_active = True
            self._snap = copy.deepcopy(self.settings)

    def _commit_change(self, key=None):
        if not self._change_active:
            return
        self._change_active = False
        snap, self._snap = self._snap, None
        if snap is not None and snap != self.settings:
            self._undo.append(snap)
            if len(self._undo) > 80:
                self._undo.pop(0)
            self._redo.clear()
            self._update_history_buttons()
        self._schedule_save()

    def _update_history_buttons(self):
        self.undo_btn.set_sensitive(bool(self._undo))
        self.redo_btn.set_sensitive(bool(self._redo))
        self.paste_btn.set_sensitive(self.owner.copied_settings is not None)
        self.reset_btn.set_sensitive(self.photo_id is not None)

    def undo(self):
        if not self.photo_id:
            return
        if self._change_active:
            self._commit_change()
        if not self._undo:
            return
        self._redo.append(copy.deepcopy(self.settings))
        self.settings = self._undo.pop()
        self._restore_settings(self.settings)
        self.owner.toast.show("Undo", timeout=1400)

    def redo(self):
        if not self.photo_id or not self._redo:
            return
        self._undo.append(copy.deepcopy(self.settings))
        self.settings = self._redo.pop()
        self._restore_settings(self.settings)

    def _restore_settings(self, new_settings):
        self.settings = new_settings
        self.canvas.set_settings(self.settings)
        self._refresh_panel_from_settings()
        self._update_history_buttons()
        self._schedule_save()

    def _schedule_save(self):
        if not self.photo_id:
            return
        if self._save_timer:
            GLib.source_remove(self._save_timer)
        self._save_timer = GLib.timeout_add(320, self._flush_save)

    def _flush_save(self):
        self._save_timer = 0
        if self.photo_id and self.photo is not None:
            self.catalog.save_settings(self.photo_id, self.settings)
            p = self.catalog.get_photo(self.photo_id)
            if p:
                self.photo = p
                card = self.film_cards.get(self.photo_id)
                if card is not None:
                    card.photo = p
                    card.queue_draw()
            self.owner.on_edit_saved(self.photo_id)
        return False

    def force_save(self):
        if self._save_timer:
            GLib.source_remove(self._save_timer)
            self._save_timer = 0
        if self.photo_id and self.photo is not None:
            self.catalog.save_settings(self.photo_id, self.settings)

    def reset_all(self):
        if not self.photo_id:
            return
        self._begin_change()
        self.settings = default_settings()
        self.canvas.set_settings(self.settings)
        self._refresh_panel_from_settings()
        self._commit_change()
        self.owner.toast.show("All edits reset")

    def copy_edits(self):
        if not self.photo_id:
            return
        self.owner.copied_settings = copy.deepcopy(self.settings)
        self.owner.copied_from = self.photo_id
        self.owner.copied_label = self.photo.get("filename", "") if self.photo else ""
        self._update_history_buttons()
        self.owner.toast.show("Edits copied — select photos in Library and paste", "success", 2600)

    def paste_edits(self):
        clip = self.owner.copied_settings
        if clip is None or not self.photo_id:
            self.owner.toast.show("Nothing copied yet — copy edits from a photo first", "info")
            return
        self._begin_change()
        new = copy.deepcopy(clip)
        for k in ("crop_x", "crop_y", "crop_w", "crop_h", "crop_angle", "rotate", "crop_aspect"):
            new[k] = self.settings.get(k, DEFAULT_SETTINGS[k])
        self.settings = normalize_settings(new)
        self.canvas.set_settings(self.settings)
        self._refresh_panel_from_settings()
        self._commit_change()
        self.owner.toast.show("Edits pasted (crop and rotation kept)", "success")

    # ================================================================== refresh widgets from settings
    def _refresh_panel_from_settings(self):
        self._syncing = True
        try:
            for key, s in self._rows.items():
                if key in self.settings:
                    s.set_value(float(self.settings[key]), notify=False)
            for d in self._drawers.values():
                d.settings = self.settings
                d.refresh()
            # curve
            ch = next((c for c in CURVE_CHANNELS if c["id"] == self.active_curve), CURVE_CHANNELS[0])
            self.curve_editor.set_interp(self.settings.get("curve_interp", "pchip"),
                                         float(self.settings.get("curve_tension", 0.5)))
            self.curve_editor.set_color(ch["color"])
            self.curve_editor.set_points(self.settings.get(ch["key"], [[0.0, 0.0], [1.0, 1.0]]))
            # hsl sliders
            self._bind_hsl_sliders()
            for b in self.band_buttons:
                if b.get_active():
                    pass
            # grading
            self._bind_zone_controls()
            self.grade_blend_slider.set_value(float(self.settings.get("grade_blending", 50.0)), notify=False)
            # crop
            idx = self._aspect_index(self.settings.get("crop_aspect", "Free"))
            self.aspect_dd.set_selected(idx)
            self.canvas.request_overlay_redraw()
        except Exception as e:
            print("MatIt: panel refresh warning:", e)
        finally:
            self._syncing = False
        self._mark_algo_styles()
        self._update_history_buttons()

    # ================================================================== loading photos
    def filmstrip_photos(self):
        return self.owner.filmstrip_photos(self.photo_id)

    def _film_pixbuf(self, photo):
        pid = photo["id"]
        if pid in self._film_pix_cache:
            return self._film_pix_cache[pid]
        path = self.catalog.thumb_path(pid)
        pb = None
        if path.exists():
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 150, 150, True)
            except Exception:
                pb = None
        self._film_pix_cache[pid] = pb
        return pb

    def _rebuild_filmstrip(self):
        clear_box(self.film_box)
        self.film_cards = {}
        for p in self.filmstrip_photos():
            card = FilmCard(p, self._film_pixbuf(p), on_click=self.load_photo, active=(p["id"] == self.photo_id))
            self.film_cards[p["id"]] = card
            self.film_box.append(card)

    def _update_header_meta(self):
        p = self.photo
        if not p:
            self.canvas_title.set_label("")
            self.canvas_meta.set_label("")
            self.status_left.set_label("")
            return
        self.canvas_title.set_label(p.get("filename", ""))
        cam = " ".join(x for x in (p.get("make", ""), p.get("model", "")) if x).strip()
        meta = "  ·  ".join(x for x in (p.get("format", ""), cam,
                                        f"{p.get('width', 0)}×{p.get('height', 0)}") if x)
        self.canvas_meta.set_label(meta)
        self.edit_sub.set_label(p.get("filename", "No photo"))
        self._update_status_left()

    def _update_status_left(self):
        p = self.photo
        if not p:
            return
        if self.crop_mode:
            txt = "Crop tool  ·  drag handles to frame, inside to move"
        else:
            ow = self._last_out_w or p.get("width", 0)
            oh = self._last_out_h or p.get("height", 0)
            txt = f"Output {ow} × {oh} px  ·  {p.get('format', '')}  ·  sRGB"
            if p.get("raw"):
                txt += "  ·  scene-linear RAW decode"
        self.status_left.set_label(txt)

    def _update_zoom_label(self):
        if hasattr(self, "zoom_btn"):
            self.zoom_btn.set_label(self.canvas.zoom_percent_text())

    def load_photo(self, pid):
        if pid is None:
            return
        if pid == self.photo_id and self.photo is not None:
            return
        self.force_save()
        p = self.catalog.get_photo(pid)
        if not p:
            return
        self.photo_id = pid
        self.photo = p
        self.settings = self.catalog.get_settings(pid)
        self._undo = []
        self._redo = []
        self._change_active = False
        self._snap = None
        self._last_out_w = self._last_out_h = 0
        self._last_ms = 0.0
        # reset view modes
        self.before_mode = False
        self.crop_mode = False
        self._syncing_before = True
        self.before_btn.set_active(False)
        self._syncing_before = False
        self.canvas.before_mode = False
        self.canvas.set_before(False)
        self.canvas.set_crop_mode(False)
        self._sync_crop_buttons()
        self.canvas.settings = self.settings
        self.canvas.zoom = 1.0
        self.canvas.pan = [0.0, 0.0]
        self._update_zoom_label()

        self._refresh_panel_from_settings()
        self._update_header_meta()
        self._rebuild_filmstrip()
        self._update_history_buttons()

        # preview (cache or decode)
        rgb = self._preview_cache.get(pid)
        if rgb is not None:
            self._preview_cache.move_to_end(pid)
            self._show_canvas(rgb)
            return
        self._show_canvas_message("Developing RAW…" if p.get("raw") else "Loading photo…", loading=True)
        token = self._loading_token + 1
        self._loading_token = token
        path = p["path"]
        threading.Thread(target=self._decode_worker, args=(token, pid, path), daemon=True).start()

    def _show_canvas_message(self, text, loading=False, icon="image"):
        self.msg_label.set_label(text)
        self.msg_spinner.set_visible(bool(loading))
        if loading:
            try:
                self.msg_spinner.start()
            except Exception:
                pass
        else:
            try:
                self.msg_spinner.stop()
            except Exception:
                pass
        self.msg_icon.set_visible(not loading)
        if icon:
            self.msg_icon.set_from_file(icon_image_path(icon, theme.DIM))
        self.canvas_stack.set_visible_child_name("message")

    def _show_canvas(self, rgb):
        try:
            self.msg_spinner.stop()
        except Exception:
            pass
        self.canvas_stack.set_visible_child_name("canvas")
        self.canvas.set_settings(self.settings, invalidate=False)
        self.canvas.set_source(rgb)

    def _decode_worker(self, token, pid, path):
        try:
            rgb = rawio.load_linear(path, preview=True, max_side=1800)
            GLib.idle_add(self._preview_loaded, token, pid, rgb, None)
        except Exception as e:
            GLib.idle_add(self._preview_loaded, token, pid, None, str(e))

    def _preview_loaded(self, token, pid, rgb, err):
        if token != self._loading_token or pid != self.photo_id:
            return False
        if err is not None or rgb is None:
            self._show_canvas_message(f"Could not develop this file.\n\n{err}", loading=False, icon="info")
            self.owner.toast.show("Could not open preview — see message", "error")
            return False
        self._preview_cache[pid] = rgb
        self._preview_cache.move_to_end(pid)
        while len(self._preview_cache) > 3:
            self._preview_cache.popitem(last=False)
        self._show_canvas(rgb)
        return False

    def reload_after_external_change(self, pid=None):
        """Refresh panel (e.g. after batch paste) if this photo is open."""
        if pid is None or pid == self.photo_id:
            if not self.photo_id:
                return
            self.settings = self.catalog.get_settings(self.photo_id)
            self.canvas.set_settings(self.settings)
            self._refresh_panel_from_settings()
            self.photo = self.catalog.get_photo(self.photo_id)
            self._update_header_meta()

    # ================================================================== canvas callbacks
    def _on_hist(self, pixels):
        self._preview_pixels = pixels
        if self._curve_hist is None:
            self._curve_hist = self._compute_luma_hist(pixels)
        self.curve_editor.set_histogram(self._curve_hist)

    @staticmethod
    def _compute_luma_hist(pixels):
        arr = np.clip(np.asarray(pixels, dtype=np.float32)[..., :3], 0, 1)
        if arr.size == 0:
            return None
        y = 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]
        hist = np.bincount((np.clip(y.reshape(-1), 0, 1) * 255.0 + 0.5).astype(np.int32), minlength=256)[:256].astype(np.float32)
        k = np.array([0.25, 0.5, 0.25], dtype=np.float32)
        hist = np.convolve(hist, k, mode="same")
        norm = float(np.percentile(hist, 99.3)) or float(hist.max()) or 1.0
        return np.clip(hist / norm, 0.0, 1.0)

    def _on_stats(self, ms, ow, oh):
        self._last_ms = ms
        self._last_out_w, self._last_out_h = ow, oh
        short = rawio.short_gpu_name(self._renderer_name) or "GPU"
        self.status_gpu.set_label(f"GPU  ·  {short}  ·  {ms:.1f} ms  ·  OpenGL pipeline")
        self._update_status_left()

    def _on_gpu_info(self, name, version, vendor):
        if not name:
            self.status_gpu.set_label("GPU renderer unavailable")
            self.owner.set_gpu_info(None, None, None)
            return
        self._renderer_name = name
        self.status_gpu.set_label(f"GPU  ·  {rawio.short_gpu_name(name)}  ·  OpenGL pipeline")
        self.owner.set_gpu_info(name, version, vendor)

    # ================================================================== toolbar callbacks
    def _on_before_toggled(self, btn):
        if self._syncing_before:
            return
        on = btn.get_active()
        if on and self.crop_mode:
            self._set_crop_mode(False)
        self.before_mode = on
        self.canvas.set_before(on)
        self.before_chip.set_visible(on and not self.crop_mode)
        self._update_status_left()

    def toggle_before(self):
        if not self.photo_id:
            return
        self.before_btn.set_active(not self.before_btn.get_active())

    def _zoom_step(self, factor):
        if self.canvas.source is None:
            return
        self.canvas._apply_zoom(factor)
        self._update_zoom_label()

    def _fit(self):
        self.canvas.fit()
        self._update_zoom_label()

    def _on_zoom_btn(self):
        if abs(self.canvas.zoom - 1.0) < 1e-3:
            self.canvas.zoom_100()
        else:
            self.canvas.fit()
        self._update_zoom_label()

    def load_relative(self, delta):
        ids = [p["id"] for p in self.filmstrip_photos()]
        if not ids or self.photo_id not in ids:
            return
        i = ids.index(self.photo_id) + delta
        if 0 <= i < len(ids):
            self.load_photo(ids[i])

    def focus_panel_top(self):
        try:
            self.panel_box.get_parent().get_parent().get_vadjustment().set_value(0)
        except Exception:
            pass

    def on_show(self):
        """Called when the Develop view becomes visible."""
        self._update_zoom_label()
        if self.photo_id:
            self._update_history_buttons()
            self.canvas.invalidate(hist=True)
