"""Library view: sidebar navigation, albums, grid of thumbnails, selection
bar and the metadata inspector."""

from __future__ import annotations

import os
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

from .. import rawio
from ..algorithms import SECTIONS
from . import theme
from .icons import icon_image
from .widgets import (
    LogoMark,
    ThumbCard,
    clear_box,
    make_button,
    make_icon_button,
)

SORT_OPTIONS = [
    ("Newest first", "newest"),
    ("Oldest first", "oldest"),
    ("Capture date ↓", "date_desc"),
    ("Capture date ↑", "date_asc"),
    ("File name A–Z", "name"),
    ("File name Z–A", "name_desc"),
    ("Rating", "rating"),
    ("File size", "size"),
]
SORT_INDEX = {key: i for i, (_, key) in enumerate(SORT_OPTIONS)}

CHIPS = [
    ("all", "All"),
    ("raw", "RAW"),
    ("edited", "Edited"),
    ("favorites", "Favourites"),
    ("rated", "★ 4+"),
]


class LibraryView(Gtk.Box):
    def __init__(self, owner):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.owner = owner
        self.cat = owner.catalog
        self.add_css_class("library-root")
        self.set_hexpand(True)
        self.set_vexpand(True)

        self.cat_filter = {"kind": "all", "value": None}
        self.extra = "all"
        self.search = ""
        self.sort = "newest"
        self.thumb_size = 208
        self.selected: list[int] = []
        self.anchor: int | None = None
        self.photo_map: dict[int, dict] = {}
        self.photo_order: list[int] = []
        self.cards: dict[int, ThumbCard] = {}
        self.pix_cache: dict[int, object] = {}
        self._search_timer = 0
        self._chips_updating = False
        self._albums_cache: list[dict] = []

        self._build_sidebar()
        self._build_center()
        self._build_inspector()
        self.append(self.sidebar)
        self.append(self.center_overlay)
        self.append(self.inspector)

    # ================================================================== build
    def _build_sidebar(self):
        self.sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.sidebar.add_css_class("sidebar")
        self.sidebar.set_size_request(218, -1)
        self.sidebar.set_hexpand(False)
        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.sidebar_body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.sidebar_body.set_margin_top(16)
        self.sidebar_body.set_margin_bottom(14)
        self.sidebar_body.set_margin_start(10)
        self.sidebar_body.set_margin_end(10)
        sc.set_child(self.sidebar_body)
        self.sidebar.append(sc)
        foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        foot.set_margin_start(16)
        foot.set_margin_end(12)
        foot.set_margin_bottom(14)
        foot.set_margin_top(8)
        foot.append(icon_image("gpu", 13, theme.DIM))
        fl = Gtk.Label(label="Non-destructive · originals untouched", xalign=0)
        fl.add_css_class("tiny")
        fl.add_css_class("dim")
        fl.set_ellipsize(Pango.EllipsizeMode.END)
        foot.append(fl)
        self.sidebar.append(foot)

    def _build_center(self):
        self.center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.center.set_hexpand(True)
        self.center.set_vexpand(True)
        self.center_overlay = Gtk.Overlay()
        self.center_overlay.set_hexpand(True)
        self.center_overlay.set_vexpand(True)

        # header -----------------------------------------------------------
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        header.set_margin_top(20)
        header.set_margin_bottom(10)
        header.set_margin_start(24)
        header.set_margin_end(24)
        r1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        titles.set_hexpand(True)
        self.title_label = Gtk.Label(label="All Photos", xalign=0)
        self.title_label.add_css_class("lib-title")
        self.sub_label = Gtk.Label(label="", xalign=0)
        self.sub_label.add_css_class("lib-sub")
        titles.append(self.title_label)
        titles.append(self.sub_label)
        r1.append(titles)
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search photos")
        self.search_entry.set_size_request(220, -1)
        self.search_entry.set_valign(Gtk.Align.CENTER)
        self.search_entry.connect("search-changed", self._on_search_changed)
        r1.append(self.search_entry)
        self.sort_dd = Gtk.DropDown.new_from_strings([s[0] for s in SORT_OPTIONS])
        self.sort_dd.add_css_class("algo-dropdown")
        self.sort_dd.set_valign(Gtk.Align.CENTER)
        self.sort_dd.set_selected(0)
        self.sort_dd.connect("notify::selected", self._on_sort_changed)
        r1.append(self.sort_dd)
        header.append(r1)

        r2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.chips_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        first = None
        self.chip_buttons = {}
        for key, label in CHIPS:
            b = Gtk.ToggleButton(label=label)
            b.add_css_class("filter-chip")
            if first is None:
                first = b
            else:
                b.set_group(first)
            b.connect("toggled", self._on_chip_toggled, key)
            self.chip_buttons[key] = b
            self.chips_box.append(b)
        r2.append(self.chips_box)
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        r2.append(spacer)
        self.size_label = Gtk.Label(label="")
        self.size_label.add_css_class("tiny")
        self.size_label.add_css_class("dim")
        r2.append(self.size_label)
        b_out = make_icon_button("zoom-out", "Smaller thumbnails", lambda: self._change_thumb_size(-28), 28, 14)
        b_in = make_icon_button("zoom-in", "Larger thumbnails", lambda: self._change_thumb_size(28), 28, 14)
        r2.append(b_out)
        r2.append(b_in)
        header.append(r2)
        self.center.append(header)

        # body stack --------------------------------------------------------
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(150)
        self.stack.set_vexpand(True)
        self.stack.set_hexpand(True)

        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        sc.set_hexpand(True)
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.flow = Gtk.FlowBox()
        self.flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.flow.set_max_children_per_line(24)
        self.flow.set_min_children_per_line(1)
        self.flow.set_row_spacing(12)
        self.flow.set_column_spacing(12)
        self.flow.set_margin_top(6)
        self.flow.set_margin_bottom(96)
        self.flow.set_margin_start(24)
        self.flow.set_margin_end(24)
        self.flow.set_halign(Gtk.Align.FILL)
        self.flow.set_valign(Gtk.Align.START)
        self.flow.set_hexpand(True)
        sc.set_child(self.flow)
        self.stack.add_named(sc, "grid")

        self.stack.add_named(self._build_onboarding(), "empty_library")
        self.stack.add_named(self._build_empty_filter(), "empty_filter")
        self.center.append(self.stack)

        # selection bar overlay ---------------------------------------------
        self.center_overlay.set_child(self.center)
        self.sel_revealer = Gtk.Revealer()
        self.sel_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
        self.sel_revealer.set_transition_duration(160)
        self.sel_revealer.set_halign(Gtk.Align.CENTER)
        self.sel_revealer.set_valign(Gtk.Align.END)
        self.sel_revealer.set_margin_bottom(18)
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.add_css_class("selection-bar")
        self.sel_count = Gtk.Label(label="0 selected")
        self.sel_count.add_css_class("title-md")
        self.sel_count.set_margin_end(4)
        bar.append(self.sel_count)
        self.copy_sel_btn = make_button("Copy edits", "copy", self._copy_clicked, css="ghost-btn", icon_size=13)
        self.copy_sel_btn.set_tooltip_text("Copy this photo's edits (Ctrl+C), then paste onto other photos")
        bar.append(self.copy_sel_btn)
        self.album_btn = make_button("Add to album", "folder", self._open_album_popover, css="ghost-btn", icon_size=14)
        bar.append(self.album_btn)
        self.paste_btn = make_button("Paste edits", "clipboard", self._paste_clicked, css="ghost-btn", icon_size=14)
        bar.append(self.paste_btn)
        self.sel_export_btn = make_button("Export", "export", self._export_clicked, css="accent-btn",
                                          icon_size=14, icon_color="#1A1033")
        bar.append(self.sel_export_btn)
        bar.append(make_icon_button("close", "Deselect all (Esc)", self.clear_selection, 32, 14))
        self.sel_revealer.set_child(bar)
        self.center_overlay.add_overlay(self.sel_revealer)
        self.sel_revealer.set_can_target(True)

        self._make_album_popover()

    def _build_onboarding(self):
        sc = Gtk.ScrolledWindow()
        sc.set_hexpand(True)
        sc.set_vexpand(True)
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.START)
        box.set_margin_top(34)
        box.set_margin_bottom(46)
        box.set_margin_start(30)
        box.set_margin_end(30)
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        wrap.set_halign(Gtk.Align.CENTER)
        wrap.set_valign(Gtk.Align.START)
        logo = LogoMark(52)
        logo.set_halign(Gtk.Align.CENTER)
        wrap.append(logo)
        ov = Gtk.Label(label="YOUR DARKROOM")
        ov.add_css_class("overline")
        wrap.append(ov)
        title = Gtk.Label(label="Bring your photos in")
        title.add_css_class("empty-title")
        wrap.append(title)
        desc = Gtk.Label()
        desc.set_markup(
            "<span foreground='#9A9DA6'>MatIt develops Sony RAW, Apple ProRAW and DNG in linear light, "
            "then lets you tune the maths behind every slider. Lightweight, non-destructive, "
            "GPU-accelerated on Intel and AMD.</span>")
        desc.set_justify(Gtk.Justification.CENTER)
        desc.set_max_width_chars(56)
        desc.set_wrap(True)
        desc.set_halign(Gtk.Align.CENTER)
        desc.add_css_class("empty-desc")
        wrap.append(desc)
        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        btns.set_halign(Gtk.Align.CENTER)
        btns.set_margin_top(4)
        btns.append(make_button("Import photos", "import", self.owner.import_files_dialog, css="accent-btn",
                                icon_color="#1A1033", icon_size=16))
        btns.append(make_button("Import folder", "folder-open", self.owner.import_folder_dialog, css="ghost-btn",
                                icon_size=16))
        wrap.append(btns)
        pills = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        pills.set_halign(Gtk.Align.CENTER)
        pills.set_margin_top(6)
        for name in ("Sony ARW", "Apple ProRAW", "DNG", "JPEG", "PNG", "TIFF", "WebP"):
            p = Gtk.Label(label=name)
            p.add_css_class("format-pill")
            pills.append(p)
        wrap.append(pills)
        tip = Gtk.Label(label="or drop files straight onto this window")
        tip.add_css_class("small")
        tip.add_css_class("dim")
        wrap.append(tip)
        box.append(wrap)
        sc.set_child(box)
        return sc

    def _build_empty_filter(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.CENTER)
        ic = icon_image("image", 38, theme.DIM)
        ic.set_halign(Gtk.Align.CENTER)
        box.append(ic)
        t = Gtk.Label(label="Nothing here yet")
        t.add_css_class("title-lg")
        box.append(t)
        d = Gtk.Label(label="Try another filter, clear the search, or import more photos.")
        d.add_css_class("muted")
        box.append(d)
        b = make_button("Show all photos", on_click=self._show_all, css="ghost-btn")
        b.set_halign(Gtk.Align.CENTER)
        b.set_margin_top(4)
        box.append(b)
        return box

    def _build_inspector(self):
        self.inspector = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.inspector.add_css_class("panel-right")
        self.inspector.set_size_request(304, -1)
        self.inspector.set_hexpand(False)
        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.inspector_body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.inspector_body.set_margin_top(20)
        self.inspector_body.set_margin_bottom(20)
        self.inspector_body.set_margin_start(18)
        self.inspector_body.set_margin_end(18)
        sc.set_child(self.inspector_body)
        self.inspector.append(sc)

    def _make_album_popover(self):
        self.album_popover = Gtk.Popover()
        self.album_popover.set_has_arrow(False)
        self.album_popover.set_offset(0, -6)
        self.album_popover.set_position(Gtk.PositionType.TOP)
        try:
            self.album_popover.set_parent(self.album_btn)
        except Exception:
            pass
        self.album_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        self.album_box.set_size_request(220, -1)
        self.album_popover.set_child(self.album_box)

    # ================================================================== data
    def _ensure_pixbuf(self, photo: dict):
        pid = photo["id"]
        if pid in self.pix_cache:
            return self.pix_cache[pid]
        path = self.cat.thumb_path(pid)
        if not path.exists() and Path(photo["path"]).exists():
            try:
                rawio.make_thumbnail(photo["path"], path)
            except Exception:
                pass
        pb = None
        if path.exists():
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 420, 420, True)
            except Exception:
                pb = None
        self.pix_cache[pid] = pb
        return pb

    def _query(self) -> list[dict]:
        kind = self.cat_filter["kind"]
        val = self.cat_filter["value"]
        favorites = kind == "favorites" or self.extra == "favorites"
        raw_only = kind == "raw" or self.extra == "raw"
        edited_only = kind == "edited" or self.extra == "edited"
        min_rating = 4 if self.extra == "rated" else 0
        sort = "newest" if kind == "recent" else self.sort
        photos = self.cat.list_photos(
            album_id=val if kind == "album" else None,
            favorites=favorites,
            raw_only=raw_only,
            edited_only=edited_only,
            min_rating=min_rating,
            folder=val if kind == "folder" else None,
            search=self.search.strip(),
            sort=sort,
        )
        if kind == "recent":
            photos = photos[:30]
        return photos

    def refresh(self, keep_selection=True):
        # rebuild sidebar (album counts can change)
        self._rebuild_sidebar()
        photos = self._query()
        new_map = {p["id"]: p for p in photos}
        if keep_selection:
            self.selected = [pid for pid in self.selected if pid in new_map]
            if self.anchor not in new_map:
                self.anchor = None
        else:
            self.selected = []
            self.anchor = None
        self.photo_map = new_map
        self.photo_order = [p["id"] for p in photos]
        self._update_header(photos)

        # rebuild grid
        clear_box(self.flow)
        self.cards = {}
        whole = self.cat.counts()
        if not photos:
            self.stack.set_visible_child_name("empty_filter" if whole.get("total", 0) > 0 else "empty_library")
        else:
            self.stack.set_visible_child_name("grid")
            for p in photos:
                card = ThumbCard(p, self._ensure_pixbuf(p), on_click=self._card_click,
                                 on_open=self.owner.open_develop, size=self.thumb_size)
                card.set_selected(p["id"] in self.selected)
                self.cards[p["id"]] = card
                self.flow.append(card)
        self._sync_thumb_label()
        self._update_selection_ui()

    def _rebuild_sidebar(self):
        clear_box(self.sidebar_body)
        albums = self.cat.albums()
        self._albums_cache = albums
        folders = self.cat.folders()
        counts = self.cat.counts()

        def overline(text, top=8, bottom=2):
            l = Gtk.Label(label=text, xalign=0)
            l.add_css_class("overline")
            l.set_margin_top(top)
            l.set_margin_bottom(bottom)
            l.set_margin_start(6)
            return l

        self.sidebar_body.append(overline("LIBRARY", 0, 4))
        self.sidebar_body.append(self._nav("image", "All Photos", counts.get("total", 0), "all"))
        self.sidebar_body.append(self._nav("sparkle", "Recently Added", "", "recent"))
        self.sidebar_body.append(self._nav("camera", "RAW Files", counts.get("raw", 0), "raw"))
        self.sidebar_body.append(self._nav("edit", "Edited", counts.get("edited", 0), "edited"))
        self.sidebar_body.append(self._nav("heart", "Favourites", counts.get("favorites", 0), "favorites"))

        # albums header with plus / rename / delete
        ah = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        ah.set_margin_top(10)
        ah.set_margin_start(6)
        ah.set_margin_end(2)
        al = Gtk.Label(label="ALBUMS", xalign=0)
        al.add_css_class("overline")
        al.set_hexpand(True)
        ah.append(al)
        if self.cat_filter["kind"] == "album":
            ah.append(make_icon_button("edit", "Rename album", self._rename_current_album, 26, 12))
            ah.append(make_icon_button("trash", "Delete album", self._delete_current_album, 26, 12))
        ah.append(make_icon_button("plus", "New album", self.owner.new_album_prompt, 26, 13))
        self.sidebar_body.append(ah)
        if not albums:
            hint = Gtk.Label(label="Create albums to group your photos.", xalign=0)
            hint.add_css_class("tiny")
            hint.add_css_class("dim")
            hint.set_margin_start(6)
            hint.set_margin_top(2)
            hint.set_margin_bottom(2)
            hint.set_wrap(True)
            self.sidebar_body.append(hint)
        for a in albums:
            self.sidebar_body.append(self._nav("folder", a["name"], a.get("count", 0), "album", a["id"]))

        # folders
        self.sidebar_body.append(overline("FOLDERS", 12, 2))
        if not folders:
            hint = Gtk.Label(label="Imported photos appear here.", xalign=0)
            hint.add_css_class("tiny")
            hint.add_css_class("dim")
            hint.set_margin_start(6)
            self.sidebar_body.append(hint)
        for f in folders[:12]:
            name = os.path.basename(f["folder"].rstrip("/")) or f["folder"]
            b = self._nav("folder-open", name, f.get("count", 0), "folder", f["folder"])
            b.set_tooltip_text(f["folder"])
            self.sidebar_body.append(b)

    def _nav(self, icon, label, count, kind, value=None) -> Gtk.Button:
        active = self.cat_filter["kind"] == kind and self.cat_filter.get("value") == value
        b = Gtk.Button()
        b.add_css_class("nav-item")
        if active:
            b.add_css_class("active")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
        box.append(icon_image(icon, 15, theme.ACCENT if active else theme.MUTED))
        lbl = Gtk.Label(label=label, xalign=0)
        lbl.set_hexpand(True)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(lbl)
        if count != "":
            cl = Gtk.Label(label=str(count))
            cl.add_css_class("nav-count")
            box.append(cl)
        b.set_child(box)
        b.connect("clicked", lambda *_: self._set_category(kind, value))
        return b

    def _set_category(self, kind, value=None):
        self.cat_filter = {"kind": kind, "value": value}
        self.extra = "all"
        self._chips_updating = True
        self.chip_buttons["all"].set_active(True)
        self._chips_updating = False
        self.selected = []
        self.anchor = None
        self.refresh(keep_selection=False)

    def _show_all(self):
        self.search_entry.set_text("")
        self.search = ""
        self._set_category("all")
        self._set_chip("all")

    def _update_header(self, photos: list[dict]):
        kind = self.cat_filter["kind"]
        val = self.cat_filter.get("value")
        title = {
            "all": "All Photos", "recent": "Recently Added", "raw": "RAW Files", "edited": "Edited",
            "favorites": "Favourites",
        }.get(kind)
        if kind == "album":
            a = self.cat.get_album(val) if val is not None else None
            title = a["name"] if a else "Album"
        elif kind == "folder":
            title = os.path.basename(str(val).rstrip("/")) or str(val)
        self.title_label.set_label(title or "Library")
        n = len(photos)
        raw = sum(1 for p in photos if p.get("raw"))
        ed = sum(1 for p in photos if p.get("edited"))
        sub = f"{n} photo{'s' if n != 1 else ''}"
        if raw:
            sub += f"  ·  {raw} RAW"
        if ed:
            sub += f"  ·  {ed} edited"
        self.sub_label.set_label(sub)

    # ================================================================== selection
    def _update_selection_ui(self):
        sel = set(self.selected)
        for pid, card in self.cards.items():
            card.set_selected(pid in sel)
        n = len(self.selected)
        self.sel_revealer.set_reveal_child(n > 0)
        if n > 0:
            self.sel_count.set_label(f"{n} selected")
            has_clip = self.owner.copied_settings is not None
            self.copy_sel_btn.set_visible(n == 1)
            self.paste_btn.set_visible(has_clip)
            self.sel_export_btn.set_label(f"Export {n}")
        self._refresh_inspector()

    def _card_click(self, pid, state, n_press):
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        if shift and self.anchor in self.photo_order and pid in self.photo_order:
            a = self.photo_order.index(self.anchor)
            b = self.photo_order.index(pid)
            lo, hi = min(a, b), max(a, b)
            self.selected = self.photo_order[lo:hi + 1]
        elif ctrl:
            if pid in self.selected:
                self.selected.remove(pid)
            else:
                self.selected.append(pid)
            self.anchor = pid
        else:
            self.selected = [pid]
            self.anchor = pid
        self._update_selection_ui()

    def select_all(self):
        self.selected = list(self.photo_order)
        self.anchor = self.selected[0] if self.selected else None
        self._update_selection_ui()

    def clear_selection(self):
        self.selected = []
        self.anchor = None
        self._update_selection_ui()

    def selected_photos(self) -> list[dict]:
        return [self.photo_map[i] for i in self.selected if i in self.photo_map]

    def selected_ids(self) -> list[int]:
        return [i for i in self.selected if i in self.photo_map]

    def move_selection(self, delta: int):
        if not self.photo_order:
            return
        if not self.selected:
            self.selected = [self.photo_order[0]]
            self.anchor = self.selected[0]
        else:
            cur = self.selected[-1]
            idx = self.photo_order.index(cur) if cur in self.photo_order else 0
            idx = max(0, min(len(self.photo_order) - 1, idx + delta))
            self.selected = [self.photo_order[idx]]
            self.anchor = self.selected[0]
        self._ensure_visible(self.selected[0])
        self._update_selection_ui()

    def _ensure_visible(self, pid):
        card = self.cards.get(pid)
        if card is not None:
            try:
                self.flow.scroll_to_child(card, Gtk.Align.CENTER)
            except Exception:
                pass

    # ================================================================== flags
    def update_photo(self, pid):
        p = self.cat.get_photo(pid)
        if not p:
            return
        if pid in self.photo_map:
            self.photo_map[pid] = p
        if pid in self.cards:
            self.cards[pid].set_photo(p)
        # flags may change filter membership; refresh only if needed
        if self.extra in ("edited", "favorites", "rated") or self.cat_filter["kind"] in ("edited", "favorites"):
            self.refresh()
        else:
            self._refresh_inspector()

    def set_rating_selected(self, rating: int):
        ids = self.selected_ids()
        if not ids:
            return
        if len(ids) == 1:
            cur = self.photo_map[ids[0]].get("rating", 0)
            new = 0 if cur == rating else rating
            self.cat.update_flags(ids[0], rating=new)
            self.update_photo(ids[0])
        else:
            for pid in ids:
                self.cat.update_flags(pid, rating=rating)
                self.update_photo(pid)
        self.owner.toast.show(f"Rated {len(ids)} photo{'s' if len(ids) != 1 else ''} {'★' * rating if rating else 'unrated'}")

    def toggle_favorite_selected(self):
        ids = self.selected_ids()
        if not ids:
            return
        if len(ids) == 1:
            cur = bool(self.photo_map[ids[0]].get("favorite"))
            self.cat.update_flags(ids[0], favorite=not cur)
            self.owner.toast.show("Added to favourites" if not cur else "Removed from favourites", "success")
            self.update_photo(ids[0])
        else:
            for pid in ids:
                self.cat.update_flags(pid, favorite=1)
                self.update_photo(pid)
            self.owner.toast.show(f"Added {len(ids)} photos to favourites", "success")

    # ================================================================== sidebar actions
    def _rename_current_album(self):
        if self.cat_filter["kind"] != "album":
            return
        a = self.cat.get_album(self.cat_filter["value"])
        if not a:
            return

        def done(name):
            self.cat.rename_album(a["id"], name)
            self.refresh()

        self.owner.text_prompt("Rename album", "Choose a new name for this album.", a["name"], "Rename", done)

    def _delete_current_album(self):
        if self.cat_filter["kind"] != "album":
            return
        a = self.cat.get_album(self.cat_filter["value"])
        if not a:
            return

        def done():
            self.cat.delete_album(a["id"])
            self.cat_filter = {"kind": "all", "value": None}
            self.refresh(keep_selection=False)
            self.owner.toast.show(f"Deleted album “{a['name']}”")
            self.owner.refresh_library()

        self.owner.confirm_dialog("Delete album?", f"“{a['name']}” will be removed. The photos themselves stay in "
                                "your library and on disk.", "Delete album", done, danger=True)

    # ================================================================== album popover / selection actions
    def _open_album_popover(self):
        clear_box(self.album_box)
        hdr = Gtk.Label(label="ADD TO ALBUM", xalign=0)
        hdr.add_css_class("overline")
        hdr.set_margin_start(6)
        hdr.set_margin_top(4)
        hdr.set_margin_bottom(4)
        self.album_box.append(hdr)
        for a in self.cat.albums():
            b = Gtk.Button()
            b.add_css_class("nav-item")
            hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            hb.append(icon_image("folder", 14, theme.MUTED))
            lbl = Gtk.Label(label=a["name"], xalign=0, hexpand=True)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            hb.append(lbl)
            cl = Gtk.Label(label=str(a.get("count", 0)))
            cl.add_css_class("nav-count")
            hb.append(cl)
            b.set_child(hb)
            b.connect("clicked", lambda _b, aid=a["id"], aname=a["name"]: self._add_to_album(aid, aname))
            self.album_box.append(b)
        nb = make_button("New album…", "plus", self._new_album_from_popover, css="ghost-btn", icon_size=13)
        nb.set_margin_top(3)
        self.album_box.append(nb)
        self.album_popover.popup()

    def _new_album_from_popover(self):
        self.album_popover.popdown()
        self.owner.new_album_prompt(then_add=self.selected_ids())

    def _add_to_album(self, aid, aname):
        ids = self.selected_ids()
        if not ids:
            return
        self.cat.add_to_album(aid, ids)
        self.album_popover.popdown()
        self.owner.toast.show(f"Added {len(ids)} photo{'s' if len(ids) != 1 else ''} to “{aname}”", "success")
        self._rebuild_sidebar()
        for pid in ids:
            if pid in self.photo_map:
                pass
        self._refresh_inspector()

    def _copy_clicked(self):
        self.owner._copy_from_library()

    def _paste_clicked(self):
        self.owner.paste_edits(self.selected_ids())

    def _export_clicked(self):
        self.owner.export_photos(self.selected_ids())

    # ================================================================== inspector
    def _refresh_inspector(self):
        clear_box(self.inspector_body)
        ids = self.selected_ids()
        b = self.inspector_body
        if len(ids) == 1:
            self._inspector_single(b, self.photo_map[ids[0]])
        elif len(ids) > 1:
            self._inspector_multi(b, ids)
        else:
            self._inspector_overview(b)

    def _inspector_overview(self, b):
        t = Gtk.Label(label="Library", xalign=0)
        t.add_css_class("title-lg")
        b.append(t)
        s = Gtk.Label(label="A quiet home for your photos and edits.", xalign=0)
        s.add_css_class("small")
        s.add_css_class("muted")
        s.set_wrap(True)
        b.append(s)

        counts = self.cat.counts()
        grid = Gtk.Grid(column_spacing=10, row_spacing=10)
        grid.set_margin_top(4)
        stats = [("PHOTOS", str(counts.get("total", 0))), ("RAW", str(counts.get("raw", 0))),
                 ("EDITED", str(counts.get("edited", 0))), ("FAVOURITES", str(counts.get("favorites", 0)))]
        for i, (k, v) in enumerate(stats):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            card.add_css_class("inspector-card")
            card.set_size_request(126, 68)
            kl = Gtk.Label(label=k, xalign=0)
            kl.add_css_class("overline")
            vl = Gtk.Label(label=v, xalign=0)
            vl.add_css_class("title-xl")
            card.append(kl)
            card.append(vl)
            grid.attach(card, i % 2, i // 2, 1, 1)
        b.append(grid)

        tip = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        tip.add_css_class("inspector-card")
        tip.set_margin_top(4)
        h = Gtk.Label(label="BATCH WORKFLOW", xalign=0)
        h.add_css_class("overline")
        tip.append(h)
        for line in ("Select photos, then Ctrl + C copies the first photo's edits.",
                     "Select many, Ctrl + V applies those edits to all of them (crop stays put).",
                     "Export renders the whole selection at full resolution."):
            l = Gtk.Label(label=line, xalign=0)
            l.set_wrap(True)
            l.add_css_class("small")
            l.add_css_class("muted")
            l.set_max_width_chars(34)
            tip.append(l)
        b.append(tip)

        fmt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        fmt.add_css_class("inspector-card")
        h2 = Gtk.Label(label="SUPPORTED", xalign=0)
        h2.add_css_class("overline")
        fmt.append(h2)
        fl = Gtk.Label(label="Sony ARW / ARQ / SR2 / SRF · Apple ProRAW DNG · generic DNG · NEF · CR2 / CR3 · RAF · RW2 · "
                            "ORF · JPEG · PNG · TIFF · WebP", xalign=0)
        fl.set_wrap(True)
        fl.add_css_class("small")
        fl.add_css_class("muted")
        fmt.append(fl)
        b.append(fmt)

    def _meta_row(self, key, value):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        k = Gtk.Label(label=key, xalign=0)
        k.add_css_class("meta-key")
        k.set_size_request(78, -1)
        k.set_valign(Gtk.Align.START)
        v = Gtk.Label(label=value or "—", xalign=0)
        v.add_css_class("meta-val")
        v.set_hexpand(True)
        v.set_wrap(True)
        v.set_max_width_chars(24)
        v.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        row.append(k)
        row.append(v)
        return row

    def _inspector_single(self, b, p: dict):
        pid = p["id"]
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        ov = Gtk.Label(label="SELECTED", xalign=0)
        ov.add_css_class("overline")
        ov.set_hexpand(True)
        top.append(ov)
        if p.get("edited"):
            ch = Gtk.Label(label="● EDITED")
            ch.add_css_class("tiny")
            ch.add_css_class("accent")
            top.append(ch)
        b.append(top)
        card = ThumbCard(p, self._ensure_pixbuf(p), on_click=None, on_open=None, size=266)
        card.set_can_target(False)
        b.append(card)
        name = Gtk.Label(label=p.get("filename", ""), xalign=0)
        name.add_css_class("title-md")
        name.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        name.set_tooltip_text(p.get("path", ""))
        b.append(name)
        folder = Gtk.Label(label=str(Path(p.get("folder", "")).parent), xalign=0)
        folder.add_css_class("tiny")
        folder.add_css_class("dim")
        folder.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        b.append(folder)

        # rating + favourite
        rrow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        rating = int(p.get("rating") or 0)
        for i in range(1, 6):
            sb = Gtk.Button()
            sb.add_css_class("star-btn")
            sb.set_tooltip_text(f"{i} star{'s' if i != 1 else ''}")
            sb.set_child(icon_image("star-filled" if i <= rating else "star", 17,
                                    theme.ACCENT if i <= rating else theme.DIM))
            sb.connect("clicked", lambda _b, n=i: self._set_rating(pid, n))
            rrow.append(sb)
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        rrow.append(spacer)
        fav = bool(p.get("favorite"))
        hb = make_icon_button("heart-filled" if fav else "heart", "Favourite (F)",
                              lambda: self._toggle_favorite(pid), 32, 17,
                              theme.ACCENT if fav else theme.MUTED)
        rrow.append(hb)
        b.append(rrow)

        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        meta.add_css_class("inspector-card")
        meta.append(self._meta_row("FORMAT", p.get("format") or p.get("ext", "").upper()))
        cam = " ".join(x for x in (p.get("make", ""), p.get("model", "")) if x).strip()
        meta.append(self._meta_row("CAMERA", cam))
        if p.get("lens"):
            meta.append(self._meta_row("LENS", p.get("lens")))
        exp = []
        if p.get("focal"):
            exp.append(f"{p['focal']:g} mm")
        if p.get("aperture"):
            exp.append(f"ƒ/{p['aperture']:g}")
        if p.get("shutter"):
            exp.append(str(p["shutter"]))
        if p.get("iso"):
            exp.append(f"ISO {p['iso']}")
        if exp:
            meta.append(self._meta_row("EXPOSURE", "  ·  ".join(exp)))
        dims = f"{p.get('width', 0)} × {p.get('height', 0)}"
        meta.append(self._meta_row("SIZE", dims))
        if p.get("captured_at"):
            meta.append(self._meta_row("CAPTURED", p.get("captured_at")))
        meta.append(self._meta_row("ON DISK", rawio.human_size(p.get("file_size", 0))))
        b.append(meta)

        albums = self.cat.albums_for_photo(pid)
        arow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        arow.set_margin_top(2)
        for a in albums[:3]:
            chip = Gtk.Label(label="  " + a["name"] + "  ")
            chip.add_css_class("format-pill")
            chip.set_ellipsize(Pango.EllipsizeMode.END)
            arow.append(chip)
        if albums:
            b.append(arow)

        open_btn = make_button("Open in Develop", "develop", lambda: self.owner.open_develop(pid), css="accent-btn",
                               icon_color="#1A1033", icon_size=15)
        open_btn.set_hexpand(True)
        b.append(open_btn)
        hint = Gtk.Label(label="Double-click any photo to edit  ·  1–5 rates, F favourites")
        hint.add_css_class("tiny")
        hint.add_css_class("dim")
        hint.set_halign(Gtk.Align.CENTER)
        hint.set_margin_top(2)
        b.append(hint)

    def _inspector_multi(self, b, ids):
        t = Gtk.Label(label=f"{len(ids)} selected", xalign=0)
        t.add_css_class("title-lg")
        b.append(t)
        s = Gtk.Label(label="Batch actions apply to every selected photo.", xalign=0)
        s.add_css_class("small")
        s.add_css_class("muted")
        s.set_wrap(True)
        b.append(s)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("inspector-card")
        n_raw = sum(1 for i in ids if self.photo_map.get(i, {}).get("raw"))
        n_ed = sum(1 for i in ids if self.photo_map.get(i, {}).get("edited"))
        for k, v in (("PHOTOS", len(ids)), ("RAW FILES", n_raw), ("ALREADY EDITED", n_ed)):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            kl = Gtk.Label(label=k, xalign=0, hexpand=True)
            kl.add_css_class("meta-key")
            vl = Gtk.Label(label=str(v), xalign=1)
            vl.add_css_class("meta-val")
            row.append(kl)
            row.append(vl)
            card.append(row)
        b.append(card)
        pe = make_button("Paste copied edits", "clipboard", self._paste_clicked, css="ghost-btn", icon_size=15)
        pe.set_sensitive(self.owner.copied_settings is not None)
        if self.owner.copied_settings is None:
            pe.set_tooltip_text("Copy edits from a photo in Develop first (Ctrl+C)")
        b.append(pe)
        ex = make_button(f"Export {len(ids)} photos", "export", self._export_clicked, css="accent-btn",
                         icon_color="#1A1033", icon_size=15)
        b.append(ex)
        ab = make_button("Add to album", "folder", self._open_album_popover, css="ghost-btn", icon_size=15)
        b.append(ab)
        clr = make_button("Deselect all", "close", self.clear_selection, css="ghost-btn", icon_size=15)
        b.append(clr)
        rm = make_button("Remove from library", "trash", lambda: self.owner.remove_photos_confirm(ids),
                         css="ghost-btn", icon_size=15)
        b.append(rm)
        tip = Gtk.Label(label="Removing from the library never deletes files from disk.")
        tip.add_css_class("tiny")
        tip.add_css_class("dim")
        tip.set_wrap(True)
        tip.set_halign(Gtk.Align.CENTER)
        b.append(tip)

    def _set_rating(self, pid, rating):
        cur = int(self.photo_map.get(pid, {}).get("rating", 0))
        new = 0 if cur == rating else rating
        self.cat.update_flags(pid, rating=new)
        self.update_photo(pid)

    def _toggle_favorite(self, pid):
        cur = bool(self.photo_map.get(pid, {}).get("favorite"))
        self.cat.update_flags(pid, favorite=not cur)
        self.owner.toast.show("Added to favourites" if not cur else "Removed from favourites", "success")
        self.update_photo(pid)

    # ================================================================== toolbar events
    def _on_search_changed(self, entry):
        if self._search_timer:
            GLib.source_remove(self._search_timer)
        text = entry.get_text()

        def apply():
            self._search_timer = 0
            self.search = text
            self.refresh()
            return False

        self._search_timer = GLib.timeout_add(200, apply)

    def _on_sort_changed(self, dd, pspec):
        idx = dd.get_selected()
        if idx is None or idx < 0 or idx >= len(SORT_OPTIONS):
            return
        self.sort = SORT_OPTIONS[idx][1]
        self.refresh()

    def _on_chip_toggled(self, btn, key):
        if self._chips_updating:
            return
        if btn.get_active():
            self.extra = key
            self.refresh()

    def _set_chip(self, key):
        self.extra = key
        self._chips_updating = True
        self.chip_buttons[key].set_active(True)
        self._chips_updating = False
        self.refresh()

    def _change_thumb_size(self, delta):
        self.thumb_size = max(148, min(316, self.thumb_size + delta))
        for card in self.cards.values():
            card.set_size(self.thumb_size)
        self._sync_thumb_label()

    def _sync_thumb_label(self):
        self.size_label.set_label(f"{self.thumb_size} px")
