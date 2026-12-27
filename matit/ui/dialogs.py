"""Small modal dialog contents used inside the MainWindow overlay layer."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Pango

from . import theme
from .icons import icon_image
from .widgets import make_button, make_icon_button, make_entry


class TextPrompt(Gtk.Box):
    def __init__(self, title: str, message: str, placeholder: str = "", value: str = "",
                 submit_label: str = "Create", on_submit=None, on_cancel=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.set_size_request(420, -1)
        self.on_submit = on_submit
        self.on_cancel = on_cancel
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        tl = Gtk.Label(label=title, xalign=0, hexpand=True)
        tl.add_css_class("dialog-title")
        top.append(tl)
        top.append(make_icon_button("close", "Close", self._cancel, 30, 14))
        self.append(top)
        if message:
            ml = Gtk.Label(label=message, xalign=0)
            ml.set_wrap(True)
            ml.add_css_class("dialog-sub")
            self.append(ml)
        self.entry = make_entry(placeholder, value, 34)
        self.entry.connect("activate", lambda *_: self._submit())
        self.append(self.entry)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_halign(Gtk.Align.END)
        row.set_margin_top(4)
        row.append(make_button("Cancel", on_click=self._cancel, css="ghost-btn"))
        row.append(make_button(submit_label, on_click=self._submit, css="accent-btn"))
        self.append(row)

    def focus_entry(self):
        self.entry.grab_focus()

    def _submit(self):
        text = self.entry.get_text().strip()
        if not text:
            return
        if self.on_submit:
            self.on_submit(text)

    def _cancel(self):
        if self.on_cancel:
            self.on_cancel()


class ConfirmDialog(Gtk.Box):
    def __init__(self, title: str, message: str, confirm_label: str = "Confirm", danger: bool = False,
                 on_confirm=None, on_cancel=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.set_size_request(440, -1)
        tl = Gtk.Label(label=title, xalign=0)
        tl.add_css_class("dialog-title")
        self.append(tl)
        ml = Gtk.Label(label=message, xalign=0)
        ml.set_wrap(True)
        ml.set_max_width_chars(52)
        ml.add_css_class("dialog-sub")
        self.append(ml)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_halign(Gtk.Align.END)
        row.set_margin_top(4)
        row.append(make_button("Cancel", on_click=lambda: on_cancel() if on_cancel else None, css="ghost-btn"))
        b = make_button(confirm_label, on_click=lambda: on_confirm() if on_confirm else None,
                        css="danger-btn" if danger else "accent-btn")
        if danger:
            b.add_css_class("ghost-btn")
            # use ghost styling tinted with danger via inline class fallback
            b.remove_css_class("ghost-btn")
            b.add_css_class("danger-btn")
        row.append(b)
        self.append(row)


class HelpContent(Gtk.Box):
    SHORTCUTS = [
        ("Ctrl + I", "Import photos"),
        ("Ctrl + E", "Export selection / current photo"),
        ("G", "Library (grid)"),
        ("D / Enter", "Develop selected photo"),
        ("Esc", "Back to library / close dialog"),
        ("← →", "Previous / next photo in Develop"),
        ("1 – 5 / 0", "Set star rating (0 clears)"),
        ("F", "Toggle favourite"),
        ("Ctrl + A", "Select all in Library"),
        ("Ctrl + C / Ctrl + V", "Copy edits / paste edits to selection"),
        ("Ctrl + Z / Ctrl + Shift + Z", "Undo / redo in Develop"),
        ("B", "Toggle Before / After in Develop"),
        ("Double-click slider", "Reset that slider to default"),
        ("Mouse wheel on slider", "Fine adjustment"),
        ("Scroll on canvas", "Zoom · drag to pan · double-click fits"),
    ]

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.set_size_request(620, 560)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        tl = Gtk.Label(label="MatIt — field guide", xalign=0, hexpand=True)
        tl.add_css_class("dialog-title")
        top.append(tl)
        self.append(top)
        intro = Gtk.Label(xalign=0)
        intro.set_wrap(True)
        intro.set_max_width_chars(72)
        intro.set_markup(
            "<span foreground='#B9BBC2'>A maths-first, GPU-accelerated darkroom and album. Every adjustment has an "
            "<b>ƒ</b> button: open it to choose the algorithm, read what it does, see the formula, and tune the "
            "engine's own parameters. Everything is non-destructive — your originals are never modified.</span>")
        self.append(intro)

        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        sec = Gtk.Label(label="KEYBOARD", xalign=0)
        sec.add_css_class("overline")
        body.append(sec)
        grid = Gtk.Grid(column_spacing=16, row_spacing=7)
        for i, (k, d) in enumerate(self.SHORTCUTS):
            kl = Gtk.Label(label=k, xalign=0)
            kl.add_css_class("help-key")
            kl.set_halign(Gtk.Align.START)
            dl = Gtk.Label(label=d, xalign=0)
            dl.add_css_class("small")
            dl.add_css_class("muted")
            grid.attach(kl, 0, i, 1, 1)
            grid.attach(dl, 1, i, 1, 1)
        body.append(grid)
        sec2 = Gtk.Label(label="THE PIPELINE", xalign=0)
        sec2.add_css_class("overline")
        sec2.set_margin_top(8)
        body.append(sec2)
        pipe = Gtk.Label(xalign=0)
        pipe.set_wrap(True)
        pipe.set_max_width_chars(70)
        pipe.add_css_class("small")
        pipe.add_css_class("muted")
        pipe.set_markup(
            "Decode (LibRaw for Sony ARW / Apple ProRAW / DNG, linear light)  →  geometry, rotation, crop, lens "
            "distortion  →  white balance matrix + exposure in linear light  →  noise reduction  →  sRGB encode  "
            "→  contrast, highlights, shadows, whites, blacks (luminance-masked)  →  dehaze  →  texture &amp; clarity  "
            "→  vibrance, saturation, HSL bands  →  tone curve LUT  →  colour grading  →  sharpening, grain, "
            "vignette.\n\nThe preview and the export use the same GLSL 3.30 fragment pipeline on your GPU "
            "(OpenGL via Mesa — Intel and AMD). Export renders at the full resolution of the file, not the preview.")
        body.append(pipe)
        sec3 = Gtk.Label(label="FORMATS", xalign=0)
        sec3.add_css_class("overline")
        sec3.set_margin_top(8)
        body.append(sec3)
        fmt = Gtk.Label(xalign=0)
        fmt.set_wrap(True)
        fmt.add_css_class("small")
        fmt.add_css_class("muted")
        fmt.set_markup(
            "RAW: Sony ARW / ARQ / SR2 / SRF, Apple ProRAW DNG, generic DNG, plus NEF, CR2/CR3, RAF, RW2, ORF, PEF. "
            "Standard: JPEG, PNG, TIFF, WebP, BMP. Export: JPEG, PNG, WebP, 8/16-bit TIFF.")
        body.append(fmt)
        sc.set_child(body)
        self.append(sc)
        self.scroll = sc
