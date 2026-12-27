"""Export options panel shown inside the main window's modal overlay."""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Pango

from .. import exporter
from . import theme
from .icons import icon_image
from .widgets import MatSlider, SegTabs, make_button, make_icon_button, make_entry


class ExportPanel(Gtk.Box):
    def __init__(self, photos: list[dict], initial: dict | None, on_export, on_close,
                 on_choose_folder, on_cancel_export=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=13)
        self.set_size_request(560, -1)
        self.photos = photos
        self.on_export = on_export
        self.on_close = on_close
        self.on_choose_folder = on_choose_folder
        self.on_cancel_export = on_cancel_export
        self.busy = False
        self._stopping = False

        init = dict(initial or {})
        out_dir = init.get("out_dir") or str(Path.home() / "Pictures" / "MatIt Exports")
        self.opts = {
            "format": init.get("format", "jpeg"),
            "quality": float(init.get("quality", 92)),
            "bit_depth": int(init.get("bit_depth", 8)),
            "resize_mode": init.get("resize_mode", "original"),
            "resize_long_edge": float(init.get("resize_long_edge", 2048)),
            "resize_percent": float(init.get("resize_percent", 100)),
            "out_dir": out_dir,
            "suffix": init.get("suffix", "_matit"),
        }

        # header -----------------------------------------------------------
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        titles.set_hexpand(True)
        tl = Gtk.Label(label="Export", xalign=0)
        tl.add_css_class("dialog-title")
        n = len(photos)
        sub = Gtk.Label(label=f"{n} photo{'s' if n != 1 else ''} · rendered at full resolution on your GPU",
                        xalign=0)
        sub.add_css_class("dialog-sub")
        titles.append(tl)
        titles.append(sub)
        top.append(titles)
        self.close_btn = make_icon_button("close", "Close", self._close, 32, 15)
        top.append(self.close_btn)
        self.append(top)

        # format -----------------------------------------------------------
        def overline(text):
            l = Gtk.Label(label=text, xalign=0)
            l.add_css_class("overline")
            return l

        self.append(overline("FILE FORMAT"))
        self.fmt_tabs = SegTabs([(f["id"], f["name"]) for f in exporter.FORMATS], 0, self._on_format)
        self.fmt_tabs.buttons[0].set_hexpand(True)
        self.append(self.fmt_tabs)

        self.quality_slider = MatSlider(
            "quality", "Quality", {"min": 40, "max": 100, "step": 1, "fmt": "int", "default": 92, "mid": None},
            self.opts["quality"], on_change=self._on_quality, default=92)
        self.bit_tabs = SegTabs([("8", "8-bit"), ("16", "16-bit")], 0, self._on_bits)
        self.bits_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        bl = Gtk.Label(label="Bit depth", xalign=0)
        bl.add_css_class("adjust-label")
        bl.set_hexpand(True)
        self.bits_box.append(bl)
        self.bits_box.append(self.bit_tabs)
        self.quality_slider.set_margin_top(2)
        self.append(self.quality_slider)
        self.append(self.bits_box)

        # size -------------------------------------------------------------
        self.append(overline("IMAGE SIZE"))
        self.size_tabs = SegTabs([("original", "Original"), ("long_edge", "Long edge"), ("percent", "Percent")],
                                 0, self._on_resize)
        self.append(self.size_tabs)
        self.long_slider = MatSlider(
            "resize_long_edge", "Long edge", {"min": 512, "max": 8192, "step": 64, "fmt": "int", "default": 2048,
                                              "mid": None},
            self.opts["resize_long_edge"], on_change=self._on_long, default=2048)
        self.append(self.long_slider)
        self.percent_slider = MatSlider(
            "resize_percent", "Scale", {"min": 10, "max": 100, "step": 1, "fmt": "int", "default": 100,
                                        "mid": None},
            self.opts["resize_percent"], on_change=self._on_percent, default=100)
        self.append(self.percent_slider)

        # destination ------------------------------------------------------
        self.append(overline("DESTINATION"))
        self.folder_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.folder_label = Gtk.Label(xalign=0, hexpand=True)
        self.folder_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.folder_label.add_css_class("small")
        self.folder_label.add_css_class("mono")
        self.folder_label.set_tooltip_text(out_dir)
        self.folder_label.set_label(self._pretty_path(out_dir))
        self.folder_box.append(self.folder_label)
        choose = make_button("Choose…", icon=None, on_click=self._choose, css="subtle-btn")
        self.folder_box.append(choose)
        self.append(self.folder_box)

        name_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        nl = Gtk.Label(label="Filename suffix", xalign=0)
        nl.add_css_class("adjust-label")
        nl.set_hexpand(True)
        name_row.append(nl)
        self.suffix_entry = make_entry("_matit", self.opts["suffix"], 16, on_change=self._on_suffix)
        name_row.append(self.suffix_entry)
        self.append(name_row)
        self.example_label = Gtk.Label(xalign=0)
        self.example_label.add_css_class("tiny")
        self.example_label.add_css_class("dim")
        self.example_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.append(self.example_label)

        # progress + footer ------------------------------------------------
        self.progress = Gtk.ProgressBar()
        self.progress.set_show_text(False)
        self.progress.set_visible(False)
        self.append(self.progress)
        self.status = Gtk.Label(xalign=0)
        self.status.add_css_class("small")
        self.status.add_css_class("muted")
        self.status.set_visible(False)
        self.append(self.status)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.summary = Gtk.Label(xalign=0, hexpand=True)
        self.summary.add_css_class("tiny")
        self.summary.add_css_class("dim")
        footer.append(self.summary)
        self.cancel_btn = make_button("Cancel", on_click=self._cancel_or_close, css="ghost-btn")
        footer.append(self.cancel_btn)
        self.export_btn = make_button("Export", "export", self._export, css="accent-btn", icon_color="#1A1033")
        footer.append(self.export_btn)
        self.append(footer)

        self.fmt_tabs.set_active(self._fmt_index(self.opts["format"]), notify=False)
        self.bit_tabs.set_active(1 if self.opts["bit_depth"] >= 16 else 0, notify=False)
        mode_idx = {"original": 0, "long_edge": 1, "percent": 2}.get(self.opts["resize_mode"], 0)
        self.size_tabs.set_active(mode_idx, notify=False)
        self._update_visibility()
        self._update_summary()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _pretty_path(p):
        try:
            home = str(Path.home())
            if p.startswith(home):
                return "~" + p[len(home):]
        except Exception:
            pass
        return p

    def _fmt_index(self, val):
        for i, f in enumerate(exporter.FORMATS):
            if f["id"] == val:
                return i
        return 0

    def _on_format(self, key, idx):
        self.opts["format"] = key
        self._update_visibility()
        self._update_summary()

    def _on_quality(self, key, val):
        self.opts["quality"] = float(val)

    def _on_bits(self, key, idx):
        self.opts["bit_depth"] = 16 if key == "16" else 8

    def _on_resize(self, key, idx):
        self.opts["resize_mode"] = key
        self._update_visibility()
        self._update_summary()

    def _on_long(self, key, val):
        self.opts["resize_long_edge"] = float(val)
        self._update_summary()

    def _on_percent(self, key, val):
        self.opts["resize_percent"] = float(val)
        self._update_summary()

    def _on_suffix(self, text):
        self.opts["suffix"] = text
        self._update_summary()

    def _choose(self):
        if self.busy:
            return
        self.on_choose_folder(self)

    def set_folder(self, path: str):
        self.opts["out_dir"] = path
        self.folder_label.set_label(self._pretty_path(path))
        self.folder_label.set_tooltip_text(path)
        self._update_summary()

    def _update_visibility(self):
        fmt = self.opts["format"]
        self.quality_slider.set_visible(fmt in ("jpeg", "webp"))
        self.bits_box.set_visible(fmt == "tiff")
        mode = self.opts["resize_mode"]
        self.long_slider.set_visible(mode == "long_edge")
        self.percent_slider.set_visible(mode == "percent")

    def _update_summary(self):
        self.summary.set_label(exporter.describe_options(self.opts))
        photo = self.photos[0] if self.photos else {"filename": "photo.jpg", "id": 0}
        ext = next((f["ext"] for f in exporter.FORMATS if f["id"] == self.opts["format"]), ".jpg")
        stem = Path(photo.get("filename", "photo")).stem
        sfx = self.opts.get("suffix", "")
        more = f"  (+{len(self.photos) - 1} more)" if len(self.photos) > 1 else ""
        self.example_label.set_label(f"e.g.  {stem}{sfx}{ext}{more}")
        self.folder_label.set_label(self._pretty_path(self.opts["out_dir"]))

    def _update_size_slider(self):
        pass

    # ------------------------------------------------------------------ export lifecycle
    def _export(self):
        if self.busy:
            return
        self.opts["quality"] = int(round(self.opts["quality"]))
        self.opts["resize_long_edge"] = int(round(self.opts["resize_long_edge"]))
        self.opts["resize_percent"] = int(round(self.opts["resize_percent"]))
        self.on_export(dict(self.opts))

    def _cancel_or_close(self):
        if self.busy:
            self._stopping = True
            self.status.set_label("Stopping after this photo…")
            if self.on_cancel_export:
                self.on_cancel_export()
        else:
            self._close()

    def _close(self):
        if self.busy:
            return
        self.on_close()

    def set_busy(self, busy: bool):
        self.busy = busify = bool(busy)
        self._stopping = False
        self.close_btn.set_sensitive(not busy)
        self.export_btn.set_sensitive(not busy)
        self.fmt_tabs.set_sensitive(not busy)
        self.size_tabs.set_sensitive(not busy)
        self.quality_slider.set_sensitive(not busy)
        self.long_slider.set_sensitive(not busy)
        self.percent_slider.set_sensitive(not busy)
        self.bits_box.set_sensitive(not busy)
        self.suffix_entry.set_sensitive(not busy)
        self.progress.set_visible(busy)
        self.status.set_visible(busy)
        self.cancel_btn.set_label("Stop" if busy else "Cancel")
        if busy:
            self.progress.set_fraction(0.0)
            self.status.set_label("Starting export…")

    def set_progress(self, done: int, total: int, message: str = ""):
        frac = done / max(1, total)
        self.progress.set_fraction(min(1.0, frac))
        if self._stopping:
            self.status.set_label("Stopping after this photo…")
        elif message:
            self.status.set_label(message)

    def finish(self, ok: bool, message: str = ""):
        self.busy = False
        self._stopping = False
        self.progress.set_visible(False)
        self.status.set_visible(False)
        self.close_btn.set_sensitive(True)
        self.export_btn.set_sensitive(True)
        self.fmt_tabs.set_sensitive(True)
        self.size_tabs.set_sensitive(True)
        self.quality_slider.set_sensitive(True)
        self.long_slider.set_sensitive(True)
        self.percent_slider.set_sensitive(True)
        self.bits_box.set_sensitive(True)
        self.suffix_entry.set_sensitive(True)
        self.cancel_btn.set_label("Cancel")

    def focus_default(self):
        try:
            self.export_btn.grab_focus()
        except Exception:
            pass
