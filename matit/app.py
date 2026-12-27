"""Application window and orchestration: top bar, mode switching, import,
export, clipboard/batch operations, modal dialogs and keyboard shortcuts."""

from __future__ import annotations

import copy
import hashlib
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from . import APP_ID, APP_NAME, __version__, exporter, rawio
from .algorithms import normalize_settings
from .catalog import Catalog
from .render_gl import GLRenderer
from OpenGL import GL
from .ui import theme
from .ui.canvas import ImageCanvas
from .ui.dialogs import ConfirmDialog, HelpContent, TextPrompt
from .ui.export_dialog import ExportPanel
from .ui.develop import DevelopView
from .ui.library import LibraryView
from .ui.widgets import LogoMark, SegTabs, Toast, clear_box, icon_image, make_button, make_icon_button

CROP_KEYS = ("crop_x", "crop_y", "crop_w", "crop_h", "crop_angle", "rotate", "crop_aspect")


class MatItApp(Gtk.Application):
    def __init__(self, **kw):
        # Normal runs are single-instance (a second launch focuses the open
        # window).  Test harnesses can set MATIT_APP_ID to a unique id.
        app_id = os.environ.get("MATIT_APP_ID", APP_ID)
        super().__init__(application_id=app_id, **kw)
        self.catalog = Catalog()
        self.win = None
        self._css_loaded = False

    def do_activate(self):
        if not self._css_loaded:
            theme.load_css()
            self._css_loaded = True
        if self.win is None:
            self.win = MainWindow(self)
        self.win.present()


class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, app: MatItApp):
        super().__init__(application=app)
        self.app = app
        self.catalog = app.catalog
        self.set_title(APP_NAME)
        self.add_css_class("matit")
        self.set_default_size(1480, 920)
        self.set_size_request(1120, 700)
        # Optional override for testing / power users: MATIT_WINDOW_SIZE=1280x800
        _size = os.environ.get("MATIT_WINDOW_SIZE", "")
        if "x" in _size:
            try:
                _w, _h = (int(v) for v in _size.lower().split("x", 1))
                self.set_default_size(max(900, _w), max(640, _h))
            except Exception:
                pass
        # Custom client-side titlebar (the top bar is set as the window titlebar)
        # so GTK/Mutter keep resize borders, shadows and drag handling while
        # the app still looks fully custom.

        # shared state ------------------------------------------------------
        self.copied_settings: dict | None = None
        self.copied_from: int | None = None
        self.copied_label: str = ""
        self.active_view = "library"
        self.develop_view = None
        self.modal_kind = None
        self.export_panel: ExportPanel | None = None
        self.export_state: dict | None = None
        self.export_defaults: dict = {
            "format": "jpeg", "quality": 92, "bit_depth": 8, "resize_mode": "original",
            "resize_long_edge": 2048, "resize_percent": 100,
            "out_dir": str(Path.home() / "Pictures" / "MatIt Exports"), "suffix": "_matit",
        }
        self.export_renderer: GLRenderer | None = None
        self.export_gl_ready = False
        self._export_cleanup_pending = False
        self._import_state = None
        self._importing_paths: set[str] = set()
        self._gpu_name = ""
        self._gpu_version = ""
        self._gpu_vendor = ""

        self._build_ui()
        self.refresh_library()
        self._install_key_controller()
        self._install_drop_target()
        self.connect("close-request", self._on_close_request)

    # ================================================================== UI
    def _build_ui(self):
        root = Gtk.Overlay()
        self.set_child(root)
        self.root_overlay = root

        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        topbar_handle = self._build_topbar()
        try:
            self.set_titlebar(topbar_handle)
        except Exception:
            main.append(topbar_handle)

        # The Develop view (with its GLArea) is always mapped underneath; the
        # Library sits above it and is simply shown/hidden.  Keeping the GLArea
        # mapped avoids Gtk.Overlay re-allocation quirks on remap, keeps the GPU
        # context warm, and makes switching views instant.
        self.view_overlay = Gtk.Overlay()
        self.view_overlay.set_vexpand(True)
        self.view_overlay.set_hexpand(True)
        self.develop_view = DevelopView(self)
        self.view_overlay.set_child(self.develop_view)
        self.library = LibraryView(self)
        self.library.set_hexpand(True)
        self.library.set_vexpand(True)
        self.library.set_halign(Gtk.Align.FILL)
        self.library.set_valign(Gtk.Align.FILL)
        self.library.set_can_target(True)
        self.view_overlay.add_overlay(self.library)
        self.library.set_visible(True)
        self.active_view = "library"
        main.append(self.view_overlay)
        root.set_child(main)

        # tiny always-realised GLArea used by the export engine
        self.export_gl = Gtk.GLArea()
        self.export_gl.set_required_version(3, 3)
        self.export_gl.set_size_request(1, 1)
        self.export_gl.set_halign(Gtk.Align.START)
        self.export_gl.set_valign(Gtk.Align.START)
        self.export_gl.set_opacity(0.0)
        self.export_gl.set_can_target(False)
        self.export_gl.connect("realize", self._on_export_gl_realize)
        self.export_gl.connect("unrealize", lambda *a: setattr(self, "export_gl_ready", False))
        self.export_gl.connect("render", lambda a, c: False)
        root.add_overlay(self.export_gl)

        # modal layer -------------------------------------------------------
        self.modal_layer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.modal_layer.add_css_class("dim-backdrop")
        self.modal_layer.set_halign(Gtk.Align.FILL)
        self.modal_layer.set_valign(Gtk.Align.FILL)
        self.modal_layer.set_visible(False)
        self.modal_center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.modal_center.set_halign(Gtk.Align.FILL)
        self.modal_center.set_valign(Gtk.Align.FILL)
        self.modal_center.set_hexpand(True)
        self.modal_center.set_vexpand(True)
        self.modal_slot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.modal_slot.add_css_class("dialog-surface")
        self.modal_slot.set_halign(Gtk.Align.CENTER)
        self.modal_slot.set_valign(Gtk.Align.CENTER)
        self.modal_slot.set_vexpand(True)
        self.modal_center.append(self.modal_slot)
        self.modal_layer.append(self.modal_center)
        root.add_overlay(self.modal_layer)

        self.toast = Toast()
        root.add_overlay(self.toast)

    def _win_ctrl(self, label, tooltip, cb, close=False):
        b = Gtk.Button(label=label)
        b.add_css_class("win-ctrl")
        if close:
            b.add_css_class("win-close")
        b.set_tooltip_text(tooltip)
        b.set_valign(Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: cb())
        return b

    def _build_topbar(self):
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.add_css_class("topbar")

        brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
        brand.set_valign(Gtk.Align.CENTER)
        logo = LogoMark(26)
        logo.set_valign(Gtk.Align.CENTER)
        brand.append(logo)
        bv = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        bv.set_valign(Gtk.Align.CENTER)
        bv.set_margin_bottom(4)   # optically centre the cap height with the logo
        wl = Gtk.Label(label="MatIt", xalign=0)
        wl.add_css_class("brand-name")
        wl.set_valign(Gtk.Align.CENTER)
        tag = Gtk.Label(label="MATHS-FIRST DARKROOM", xalign=0)
        tag.add_css_class("brand-tag")
        tag.set_valign(Gtk.Align.CENTER)
        bv.append(wl)
        bv.append(tag)
        brand.append(bv)
        bar.append(brand)

        sp = Gtk.Box()
        sp.set_hexpand(True)
        bar.append(sp)

        pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        pill.add_css_class("nav-pill")
        pill.set_valign(Gtk.Align.CENTER)
        self.mode_tabs = SegTabs([("library", "Library", "library"), ("develop", "Develop", "develop")],
                                 0, self._on_mode_tab, css="mode-tab", spacing=2)
        for b in self.mode_tabs.buttons:
            b.set_hexpand(False)
        pill.append(self.mode_tabs)
        bar.append(pill)

        sp2 = Gtk.Box()
        sp2.set_hexpand(True)
        bar.append(sp2)

        gpu = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        gpu.add_css_class("gpu-pill")
        gpu.set_valign(Gtk.Align.CENTER)
        self.gpu_dot = Gtk.Box()
        self.gpu_dot.add_css_class("gpu-dot")
        self.gpu_dot.set_valign(Gtk.Align.CENTER)
        gpu.append(self.gpu_dot)
        self.gpu_label = Gtk.Label(label="GPU · OpenGL")
        self.gpu_label.add_css_class("tiny")
        gpu.append(self.gpu_label)
        gpu.set_tooltip_text("GPU-accelerated preview and export (OpenGL 3.3 · Mesa Intel / AMD)")
        bar.append(gpu)

        imp = make_button("Import", "import", self.import_files_dialog, css="ghost-btn", icon_size=14)
        imp.add_css_class("top-btn")
        imp.set_valign(Gtk.Align.CENTER)
        bar.append(imp)
        exp = make_button("Export", "export", self._export_from_topbar, css="accent-btn", icon_size=14,
                          icon_color="#1A1033")
        exp.add_css_class("top-btn")
        exp.set_valign(Gtk.Align.CENTER)
        bar.append(exp)
        self.topbar_import = imp
        self.topbar_export = exp

        ctrls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=1)
        ctrls.set_valign(Gtk.Align.CENTER)
        ctrls.set_margin_start(3)
        ctrls.set_margin_end(2)
        ctrls.append(self._win_ctrl("−", "Minimise", self._minimise))
        ctrls.append(self._win_ctrl("▢", "Maximise / restore", self._toggle_max))
        ctrls.append(self._win_ctrl("✕", "Close", self.close, close=True))
        bar.append(ctrls)

        self.topbar = bar
        handle = Gtk.WindowHandle()
        handle.set_child(bar)
        self.window_handle = handle
        return handle

    def _minimise(self):
        try:
            self.minimize()
        except Exception:
            pass

    def _toggle_max(self):
        try:
            if self.is_maximized():
                self.unmaximize()
            else:
                self.maximize()
        except Exception:
            pass

    # ================================================================== modes
    def _on_mode_tab(self, key, idx):
        if key == "library":
            self.show_library()
        else:
            self.show_develop()

    def show_library(self):
        if self.develop_view is not None:
            self.develop_view.force_save()
        self.active_view = "library"
        self.library.set_visible(True)
        self.mode_tabs.set_active(0, notify=False)
        self.library.refresh(keep_selection=True)

    def _default_photo_id(self):
        ids = self.library.selected_ids()
        if ids:
            return ids[-1]
        if self.library.photo_order:
            return self.library.photo_order[0]
        allp = self.catalog.list_photos(sort="newest")
        return allp[0]["id"] if allp else None

    def show_develop(self, pid=None):
        if pid is None:
            pid = self._default_photo_id()
        if pid is None:
            self.toast.show("Import photos first, then start editing", "info")
            self.mode_tabs.set_active(0, notify=False)
            return
        self.active_view = "develop"
        self.library.set_visible(False)
        self.mode_tabs.set_active(1, notify=False)
        self.develop_view.load_photo(pid)
        self.develop_view.on_show()

    def open_develop(self, pid):
        self.show_develop(pid)

    def filmstrip_photos(self, active_id=None):
        lib = self.library
        photos = [lib.photo_map[i] for i in lib.photo_order if i in lib.photo_map]
        if active_id is not None and active_id not in [p["id"] for p in photos]:
            p = self.catalog.get_photo(active_id)
            if p:
                photos = [p] + photos
        if not photos:
            photos = self.catalog.list_photos(sort="newest")
        return photos

    def set_gpu_info(self, name, version, vendor):
        if name:
            self._gpu_name, self._gpu_version, self._gpu_vendor = name, version or "", vendor or ""
            self.gpu_label.set_label(f"GPU · {rawio.short_gpu_name(name)}")
            self.gpu_label.set_tooltip_text(f"{name}\n{version or ''} · {vendor or ''}")
            self.gpu_dot.remove_css_class("off")
        else:
            self.gpu_label.set_label("GPU · unavailable")
            self.gpu_dot.add_css_class("off")

    def refresh_library(self, keep_selection=True):
        self.library.refresh(keep_selection=keep_selection)

    def on_edit_saved(self, pid):
        if self.active_view == "library":
            self.library.update_photo(pid)
        elif pid in self.library.photo_map:
            p = self.catalog.get_photo(pid)
            if p:
                self.library.photo_map[pid] = p

    # ================================================================== modal layer
    def show_modal(self, widget, kind="generic"):
        clear_box(self.modal_slot)
        self.modal_slot.append(widget)
        self.modal_kind = kind
        self.modal_layer.set_visible(True)
        try:
            self.modal_layer.set_can_target(True)
        except Exception:
            pass

    def close_modal(self):
        if self.modal_kind == "export" and self.export_state is not None:
            return
        self.modal_layer.set_visible(False)
        clear_box(self.modal_slot)
        self.modal_kind = None
        self.export_panel = None
        self.export_state = None

    def text_prompt(self, title, message, value, submit_label, on_submit, placeholder=""):
        def done(text):
            self.close_modal()
            on_submit(text)

        prompt = TextPrompt(title, message, placeholder, value, submit_label, on_submit=done, on_cancel=self.close_modal)
        self.show_modal(prompt, "prompt")

        def focus():
            prompt.focus_entry()
            return False

        GLib.idle_add(focus)

    def new_album_prompt(self, then_add=None):
        def done(name):
            aid = self.catalog.create_album(name)
            if then_add:
                self.catalog.add_to_album(aid, list(then_add))
                self.toast.show(f"Added {len(then_add)} photo{'s' if len(then_add) != 1 else ''} to “{name}”",
                                "success")
            else:
                self.toast.show(f"Album “{name}” created", "success")
            self.library.refresh(keep_selection=True)

        self.text_prompt("New album", "Group photos into an album. Photos can live in several albums at once.",
                         "", "Create", done, placeholder="e.g. Autumn in Kyoto")

    def confirm_dialog(self, title, message, confirm_label, on_confirm, danger=False):
        def go():
            self.close_modal()
            on_confirm()

        dlg = ConfirmDialog(title, message, confirm_label, on_confirm=go, on_cancel=self.close_modal, danger=danger)
        self.show_modal(dlg, "confirm")

    def remove_photos_confirm(self, ids):
        ids = list(ids)
        if not ids:
            return

        def go():
            for pid in ids:
                self.catalog.delete_photo(pid)
            self.library._preview_cache.pop(ids[0], None) if False else None
            self.library.pix_cache = {k: v for k, v in self.library.pix_cache.items() if k not in ids}
            self.library.selected = [i for i in self.library.selected if i not in ids]
            self.library.refresh(keep_selection=True)
            self.toast.show(f"Removed {len(ids)} photo{'s' if len(ids) != 1 else ''} from the library")

        self.confirm_dialog("Remove from library?",
                            f"{len(ids)} photo{'s' if len(ids) != 1 else ''} will be removed from the MatIt catalog "
                            "and their edits discarded. The original files on disk are not touched.",
                            "Remove", go, danger=True)

    def show_help(self):
        helpc = HelpContent()
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        wrap.set_size_request(620, 600)
        wrap.append(helpc)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_halign(Gtk.Align.END)
        ver = Gtk.Label(label=f"MatIt {__version__}", xalign=0)
        ver.add_css_class("tiny")
        ver.add_css_class("dim")
        ver.set_hexpand(True)
        row.append(ver)
        row.append(make_button("Close", on_click=self.close_modal, css="accent-btn"))
        wrap.append(row)
        self.show_modal(wrap, "help")

    # ================================================================== clipboard / batch
    def _copy_from_library(self):
        ids = self.library.selected_ids()
        if not ids:
            return False
        pid = ids[0]
        p = self.catalog.get_photo(pid)
        self.copied_settings = self.catalog.get_settings(pid)
        self.copied_from = pid
        self.copied_label = p.get("filename", "") if p else ""
        self.library._update_selection_ui()
        if self.develop_view is not None:
            self.develop_view._update_history_buttons()
        self.toast.show(f"Copied edits from {self.copied_label} — paste onto selected photos", "success", 2600)
        return True

    def paste_edits(self, ids):
        if self.copied_settings is None:
            self.toast.show("Nothing copied yet — copy edits from a photo first", "info")
            return
        ids = [i for i in ids if i != self.copied_from]
        if not ids:
            self.toast.show("Select one or more other photos to paste onto")
            return
        clip = copy.deepcopy(self.copied_settings)
        n = 0
        for pid in ids:
            if self.catalog.get_photo(pid) is None:
                continue
            cur = self.catalog.get_settings(pid)
            new = copy.deepcopy(clip)
            for k in CROP_KEYS:
                new[k] = cur.get(k, new.get(k))
            self.catalog.save_settings(pid, normalize_settings(new))
            n += 1
        self.library.pix_cache.pop(0, None) if False else None
        self.catalog  # no-op clarity
        self.library.refresh(keep_selection=True)
        if self.develop_view is not None and self.develop_view.photo_id in ids:
            self.develop_view.reload_after_external_change(self.develop_view.photo_id)
        self.toast.show(f"Pasted edits to {n} photo{'s' if n != 1 else ''} (crop & rotation kept)", "success")

    # ================================================================== import
    def _collect_supported(self, folder: Path, limit=2000):
        out = []
        for root, dirs, files in os.walk(folder):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for fn in sorted(files):
                if fn.startswith("."):
                    continue
                p = Path(root) / fn
                if p.suffix.lower() in rawio.SUPPORTED_EXTS:
                    out.append(str(p.resolve()))
                    if len(out) >= limit:
                        return out
        return out

    def import_files_dialog(self):
        dlg = Gtk.FileDialog()
        dlg.set_title("Import photos")
        dlg.set_modal(True)
        try:
            filters = Gio.ListStore.new(Gtk.FileFilter)
            ff = Gtk.FileFilter()
            ff.set_name("Photos & RAW")
            for ext in sorted(rawio.SUPPORTED_EXTS):
                ff.add_pattern("*" + ext)
                ff.add_pattern("*" + ext.upper())
            filters.append(ff)
            allf = Gtk.FileFilter()
            allf.set_name("All files")
            allf.add_pattern("*")
            filters.append(allf)
            dlg.set_filters(filters)
            dlg.set_default_filter(ff)
        except Exception:
            pass
        dlg.open_multiple(self, None, self._on_import_files_chosen)

    def _on_import_files_chosen(self, dlg, result):
        try:
            model = dlg.open_multiple_finish(result)
        except Exception:
            return
        if model is None:
            return
        paths = []
        try:
            for i in range(model.get_n_items()):
                f = model.get_item(i)
                if f is not None and getattr(f, "get_path", None):
                    paths.append(f.get_path())
        except Exception:
            pass
        self.import_paths(paths)

    def import_folder_dialog(self):
        dlg = Gtk.FileDialog()
        dlg.set_title("Import a folder")
        dlg.set_modal(True)
        dlg.select_folder(self, None, self._on_import_folder_chosen)

    def _on_import_folder_chosen(self, dlg, result):
        try:
            f = dlg.select_folder_finish(result)
        except Exception:
            return
        if f is None or not f.get_path():
            return
        paths = self._collect_supported(Path(f.get_path()))
        self.import_paths(paths)

    def import_paths(self, paths):
        existing = self.catalog.photo_paths()
        clean, seen = [], set()
        for p in paths:
            try:
                rp = str(Path(p).resolve())
            except Exception:
                continue
            if not os.path.isfile(rp):
                continue
            if Path(rp).suffix.lower() not in rawio.SUPPORTED_EXTS:
                continue
            if rp in existing or rp in self._importing_paths or rp in seen:
                continue
            seen.add(rp)
            clean.append(rp)
        if not clean:
            self.toast.show("No new supported photos found", "info")
            return
        self._importing_paths = set(clean)
        self._import_state = {"total": len(clean), "done": 0, "ok": 0, "errors": [],
                              "new_ids": []}
        self.toast.show(f"Importing {len(clean)} photo{'s' if len(clean) != 1 else ''}…", "info", 0)
        pending_dir = self.catalog.cache_dir / "pending"
        pending_dir.mkdir(parents=True, exist_ok=True)
        n_workers = max(1, min(4, len(clean)))
        threading.Thread(target=self._import_coordinator, args=(clean, pending_dir, n_workers), daemon=True).start()

    def _import_one(self, path, pending_dir):
        try:
            meta = rawio.read_metadata(path)
            h = hashlib.sha1(str(Path(path).resolve()).encode("utf-8")).hexdigest()[:16]
            pending = pending_dir / f"{h}.jpg"
            rawio.make_thumbnail(path, pending, size=720)
            return {"path": path, "meta": meta, "pending": str(pending), "error": None}
        except Exception as e:
            return {"path": path, "meta": None, "pending": None, "error": str(e)}

    def _import_coordinator(self, paths, pending_dir, n_workers):
        results = []
        try:
            with ThreadPoolExecutor(max_workers=n_workers) as ex:
                futs = [ex.submit(self._import_one, p, pending_dir) for p in paths]
                for fut in as_completed(futs):
                    try:
                        res = fut.result()
                    except Exception as e:
                        res = {"path": "?", "meta": None, "pending": None, "error": str(e)}
                    GLib.idle_add(self._on_import_item, res)
        finally:
            GLib.idle_add(self._on_import_done)

    def _on_import_item(self, res):
        st = self._import_state
        if st is None:
            return False
        st["done"] += 1
        path = res.get("path", "?")
        self._importing_paths.discard(path)
        try:
            if res.get("error") or not res.get("meta"):
                st["errors"].append((Path(path).name, res.get("error") or "unknown error"))
            else:
                meta = res["meta"]
                pid = self.catalog.add_or_update(meta)
                pending = Path(res["pending"])
                thumb = self.catalog.thumb_path(pid)
                if pending.exists():
                    try:
                        os.replace(pending, thumb)
                    except Exception:
                        pass
                st["ok"] += 1
                st["new_ids"].append(pid)
                self.library.pix_cache.pop(pid, None)
                self.toast.show(f"Importing {st['done']} of {st['total']} · {Path(path).name}", "info", 0)
        except Exception as e:
            st["errors"].append((Path(path).name, str(e)))
        return False

    def _on_import_done(self):
        st = self._import_state
        self._import_state = None
        self._importing_paths.clear()
        if st is None:
            return False
        try:
            self.library.refresh(keep_selection=True)
        except Exception as e:
            print("MatIt: refresh after import failed:", e)
        if self.develop_view is not None and self.develop_view.photo_id:
            self.develop_view._rebuild_filmstrip()
        n_ok = st.get("ok", 0)
        errs = st.get("errors", [])
        if n_ok and not errs:
            self.toast.show(f"Imported {n_ok} photo{'s' if n_ok != 1 else ''}", "success")
        elif n_ok and errs:
            self.toast.show(f"Imported {n_ok}, {len(errs)} failed — {errs[0][0]}: {errs[0][1][:60]}", "error", 6000)
        elif errs:
            self.toast.show(f"Import failed — {errs[0][0]}: {errs[0][1][:80]}", "error", 6000)
        return False

    # ================================================================== export
    def _export_from_topbar(self):
        if self.active_view == "develop" and self.develop_view is not None and self.develop_view.photo_id:
            self.develop_view.force_save()
            self.export_photos([self.develop_view.photo_id])
        else:
            ids = self.library.selected_ids()
            if not ids:
                self.toast.show("Select photos to export (Ctrl+A selects all)", "info")
                return
            self.export_photos(ids)

    def export_photos(self, ids):
        if not ids:
            self.toast.show("Nothing selected to export", "info")
            return
        photos = [self.catalog.get_photo(i) for i in ids]
        photos = [p for p in photos if p]
        if not photos:
            return
        if self.develop_view is not None:
            self.develop_view.force_save()
        panel = ExportPanel(photos, dict(self.export_defaults), on_export=self._start_export,
                            on_close=self.close_modal, on_choose_folder=self._choose_export_folder,
                            on_cancel_export=self._cancel_export)
        self.export_panel = panel
        self.show_modal(panel, "export")

    def _choose_export_folder(self, panel):
        dlg = Gtk.FileDialog()
        dlg.set_title("Export destination")
        dlg.set_modal(True)
        try:
            dlg.set_initial_folder(Gio.File.new_for_path(panel.opts.get("out_dir", str(Path.home()))))
        except Exception:
            pass

        def chosen(d, result):
            try:
                f = d.select_folder_finish(result)
            except Exception:
                return
            if f is not None and f.get_path():
                panel.set_folder(f.get_path())
                self.export_defaults["out_dir"] = f.get_path()

        dlg.select_folder(self, None, chosen)

    def _start_export(self, opts):
        panel = self.export_panel
        if panel is None:
            return
        self.export_defaults = dict(opts)
        photos = list(panel.photos)
        out_dir = Path(opts.get("out_dir") or "").expanduser()
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            panel.finish(False)
            self.toast.show(f"Cannot create export folder: {e}", "error", 5000)
            return
        if not self.export_gl_ready:
            panel.finish(False)
            self.toast.show("Export engine is not ready yet — try again in a moment", "error")
            return
        self.export_state = {
            "photos": photos, "opts": dict(opts), "index": 0, "done": 0, "failed": [],
            "used": set(), "cancel": False, "panel": panel, "out_dir": out_dir, "total": len(photos),
        }
        panel.set_busy(True)
        panel.set_progress(0, len(photos), "Preparing export…")
        GLib.idle_add(self._export_step)

    def _cancel_export(self):
        if self.export_state is not None:
            self.export_state["cancel"] = True

    def _export_step(self):
        st = self.export_state
        if st is None:
            return False
        panel: ExportPanel = st["panel"]
        photos = st["photos"]
        total = st["total"]
        if st["cancel"] or st["index"] >= total:
            return self._finish_export()
        i = st["index"]
        photo = photos[i]
        opts = st["opts"]
        panel.set_progress(i, total, f"Exporting {i + 1} of {total} · {photo.get('filename', '')}")
        try:
            settings = self.catalog.get_settings(photo["id"])
            linear = rawio.load_linear(photo["path"], preview=False)
            h, w = linear.shape[:2]
            ow, oh = exporter.compute_output_size(w, h, settings, opts)
            self.export_gl.make_current()
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
            if self.export_renderer is None:
                self.export_renderer = GLRenderer()
                self.export_renderer.setup()
            er = self.export_renderer
            er.set_source(linear)
            er.render(settings, out_size=(ow, oh))
            pixels = er.read_final()
            dest = exporter.destination_path(photo, opts, st["used"])
            exporter.encode_image(pixels, dest, opts["format"], opts.get("quality", 92), opts.get("bit_depth", 8))
            st["done"] += 1
            st["last"] = dest
            del linear, pixels
        except Exception as e:
            st["failed"].append((photo.get("filename", "?"), str(e)))
            print("MatIt: export error:", e)
        st["index"] += 1
        panel.set_progress(st["index"], total,
                           f"Exported {st['done']} of {total}…" if not st["cancel"] else "Stopping…")
        return True

    def _finish_export(self):
        st = self.export_state
        if st is None:
            return False
        panel: ExportPanel = st["panel"]
        was_cancelled = bool(st["cancel"])
        done, total, failed = st["done"], st["total"], st["failed"]
        out_dir = st["out_dir"]
        # release the export renderer's GPU resources
        try:
            if self.export_renderer is not None:
                self.export_gl.make_current()
                er = self.export_renderer
                for t in list(er.targets.values()):
                    try:
                        t.dispose()
                    except Exception:
                        pass
                er.targets = {}
                er.final = None
                if er.source_tex:
                    GL.glDeleteTextures([int(er.source_tex)])
                    er.source_tex = 0
                er.work_w = er.work_h = 0
        except Exception as e:
            print("MatIt: export cleanup warning:", e)
        self.export_state = None
        self.export_renderer = None
        panel.finish(ok=(not failed), message="")
        if failed:
            msg = f"Exported {done}/{total} · failed: " + "; ".join(f"{n}: {e[:50]}" for n, e in failed[:2])
            self.toast.show(msg, "error", 7000)
            if done == 0:
                # leave the dialog open so options can be adjusted
                return False
        elif was_cancelled:
            self.toast.show(f"Export stopped — {done} photo{'s' if done != 1 else ''} saved to {out_dir}")
        else:
            self.toast.show(f"Exported {done} photo{'s' if done != 1 else ''} to {out_dir}", "success", 4500)
        self.modal_layer.set_visible(False)
        self.modal_kind = None
        clear_box(self.modal_slot)
        self.export_panel = None
        return False

    # ================================================================== keyboard
    def _install_key_controller(self):
        kc = Gtk.EventControllerKey()
        kc.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        kc.connect("key-pressed", self._on_key_pressed)
        self.add_controller(kc)

    def _focus_is_text(self):
        f = self.get_focus()
        if f is None:
            return False
        try:
            return isinstance(f, (Gtk.Text, Gtk.Entry, Gtk.SearchEntry)) or f.get_css_name() in ("entry", "text")
        except Exception:
            return False

    def _on_key_pressed(self, controller, keyval, keycode, state):
        name = Gdk.keyval_name(keyval) or ""
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        alt = bool(state & Gdk.ModifierType.ALT_MASK)

        # modal handling ---------------------------------------------------
        if self.modal_layer.get_visible():
            if name == "Escape":
                if self.modal_kind == "export" and self.export_panel is not None:
                    self.export_panel._cancel_or_close()
                else:
                    self.close_modal()
                return True
            if name in ("Return", "KP_Enter") and self.modal_kind == "prompt":
                f = self.get_focus()
                if isinstance(f, Gtk.Entry):
                    f.emit("activate")
                    return True
            return False

        text_focus = self._focus_is_text()
        if text_focus:
            if name == "Escape":
                self.library.search_entry.set_text("")
                self.set_focus(None)
                return True
            return False

        # ctrl shortcuts ---------------------------------------------------
        if ctrl and not alt:
            lname = name.lower()
            if lname == "i":
                self.import_files_dialog()
                return True
            if lname == "e":
                self._export_from_topbar()
                return True
            if lname == "a" and self.active_view == "library":
                self.library.select_all()
                return True
            if lname == "c":
                if self.active_view == "develop" and self.develop_view is not None:
                    self.develop_view.copy_edits()
                else:
                    self._copy_from_library()
                return True
            if lname == "v":
                if self.active_view == "develop" and self.develop_view is not None:
                    self.develop_view.paste_edits()
                else:
                    self.paste_edits(self.library.selected_ids())
                return True
            if lname == "z":
                if self.active_view == "develop" and self.develop_view is not None:
                    if shift:
                        self.develop_view.redo()
                    else:
                        self.develop_view.undo()
                    return True
                return False
            if lname == "y" and self.active_view == "develop" and self.develop_view is not None:
                self.develop_view.redo()
                return True
            return False

        if alt:
            return False

        if self.active_view == "library":
            if name == "Escape":
                if self.library.selected:
                    self.library.clear_selection()
                    return True
                return False
            if name in ("Return", "KP_Enter", "d", "D"):
                ids = self.library.selected_ids()
                if ids:
                    self.open_develop(ids[-1])
                    return True
                return False
            if name in ("Left", "Right"):
                self.library.move_selection(-1 if name == "Left" else 1)
                return True
            if name in "12345" and len(name) == 1:
                self.library.set_rating_selected(int(name))
                return True
            if name == "0":
                self.library.set_rating_selected(0)
                return True
            if name in ("f", "F"):
                self.library.toggle_favorite_selected()
                return True
            if name in ("Delete", "BackSpace"):
                ids = self.library.selected_ids()
                if ids:
                    self.remove_photos_confirm(ids)
                    return True
                return False
            if name in ("question", "F1"):
                self.show_help()
                return True
            return False

        # develop shortcuts -------------------------------------------------
        dv = self.develop_view
        if dv is None:
            return False
        if name == "Escape":
            if dv.crop_mode:
                dv._set_crop_mode(False)
                return True
            if dv.before_mode:
                dv.before_btn.set_active(False)
                return True
            self.show_library()
            return True
        if name in ("g", "G"):
            self.show_library()
            return True
        if name in ("b", "B"):
            dv.toggle_before()
            return True
        if name == "Left":
            dv.load_relative(-1)
            return True
        if name == "Right":
            dv.load_relative(1)
            return True
        if name in ("plus", "equal", "KP_Add"):
            dv._zoom_step(1.25)
            return True
        if name in ("minus", "KP_Subtract"):
            dv._zoom_step(0.8)
            return True
        if name == "0":
            dv._fit()
            return True
        if name in ("f", "F"):
            if dv.photo_id:
                cur = bool(dv.photo.get("favorite")) if dv.photo else False
                self.catalog.update_flags(dv.photo_id, favorite=not cur)
                dv.photo = self.catalog.get_photo(dv.photo_id)
                card = dv.film_cards.get(dv.photo_id)
                if card is not None:
                    card.photo = dv.photo
                    card.queue_draw()
                if dv.photo_id in self.library.photo_map:
                    self.library.photo_map[dv.photo_id] = dv.photo
                self.toast.show("Added to favourites" if not cur else "Removed from favourites", "success")
                return True
            return False
        if name in ("question", "F1"):
            self.show_help()
            return True
        return False

    # ================================================================== DnD
    def _install_drop_target(self):
        try:
            dt = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        except Exception:
            return
        dt.connect("drop", self._on_drop)
        self.add_controller(dt)

    def _on_drop(self, target, value, x, y):
        paths = []
        try:
            files = value.get_files()
            for f in files:
                p = f.get_path()
                if p and os.path.isdir(p):
                    paths.extend(self._collect_supported(Path(p)))
                elif p:
                    paths.append(p)
        except Exception:
            return False
        if paths:
            self.import_paths(paths)
            return True
        return False

    # ================================================================== misc
    def _on_export_gl_realize(self, area):
        self.export_gl_ready = True

    def _on_close_request(self, *args):
        try:
            if self.develop_view is not None:
                self.develop_view.force_save()
        except Exception:
            pass
        try:
            self.app.catalog.close()
        except Exception:
            pass
        return False
