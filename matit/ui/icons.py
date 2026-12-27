"""Generated line-icon set (SVG written to the cache dir, loaded by Gtk.Image)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GdkPixbuf, Gtk

from ..catalog import default_cache_dir

# Every icon is drawn on a 24×24 grid, stroke-based, round caps.
_PATHS = {
    "library": '<rect x="3.5" y="3.5" width="7" height="7" rx="1.8"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.8"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.8"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.8"/>',
    "develop": '<line x1="4" y1="7" x2="20" y2="7"/><circle cx="9" cy="7" r="2.2" fill="ICON_BG"/><line x1="4" y1="12" x2="20" y2="12"/><circle cx="15.5" cy="12" r="2.2" fill="ICON_BG"/><line x1="4" y1="17" x2="20" y2="17"/><circle cx="8" cy="17" r="2.2" fill="ICON_BG"/>',
    "import": '<path d="M12 3.5v10.5"/><path d="M8 10.5l4 4 4-4"/><path d="M4.5 16.5v2.2a1.8 1.8 0 0 0 1.8 1.8h11.4a1.8 1.8 0 0 0 1.8-1.8v-2.2"/>',
    "export": '<path d="M12 14.5V4"/><path d="M8 8l4-4 4 4"/><path d="M4.5 16.5v2.2a1.8 1.8 0 0 0 1.8 1.8h11.4a1.8 1.8 0 0 0 1.8-1.8v-2.2"/>',
    "search": '<circle cx="10.5" cy="10.5" r="5.8"/><line x1="15" y1="15" x2="20" y2="20"/>',
    "heart": '<path d="M12 20s-7.3-4.6-7.3-10A4.1 4.1 0 0 1 12 7.7 4.1 4.1 0 0 1 19.3 10c0 5.4-7.3 10-7.3 10z"/>',
    "heart-filled": '<path d="M12 20s-7.3-4.6-7.3-10A4.1 4.1 0 0 1 12 7.7 4.1 4.1 0 0 1 19.3 10c0 5.4-7.3 10-7.3 10z" fill="COLOR" stroke="COLOR"/>',
    "star": '<path d="M12 3.6l2.55 5.2 5.75.84-4.16 4.05.98 5.73L12 16.72l-5.12 2.7.98-5.73L3.7 9.64l5.75-.84z"/>',
    "star-filled": '<path d="M12 3.6l2.55 5.2 5.75.84-4.16 4.05.98 5.73L12 16.72l-5.12 2.7.98-5.73L3.7 9.64l5.75-.84z" fill="COLOR" stroke="COLOR"/>',
    "folder": '<path d="M3.5 7.2a1.8 1.8 0 0 1 1.8-1.8h4l2 2.2h7.4a1.8 1.8 0 0 1 1.8 1.8v8a1.8 1.8 0 0 1-1.8 1.8H5.3a1.8 1.8 0 0 1-1.8-1.8z"/>',
    "plus": '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
    "chevron-down": '<path d="M6 9.5l6 5.5 6-5.5"/>',
    "chevron-right": '<path d="M9.5 6l5.5 6-5.5 6"/>',
    "chevron-left": '<path d="M14.5 6L9 12l5.5 6"/>',
    "close": '<line x1="6" y1="6" x2="18" y2="18"/><line x1="18" y1="6" x2="6" y2="18"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "trash": '<path d="M4.5 7h15"/><path d="M9.5 7V4.8h5V7"/><path d="M6.5 7l.8 11.2a1.8 1.8 0 0 0 1.8 1.7h5.8a1.8 1.8 0 0 0 1.8-1.7L17.5 7"/><line x1="10" y1="11" x2="10.4" y2="16"/><line x1="14" y1="11" x2="13.6" y2="16"/>',
    "copy": '<rect x="8.5" y="8.5" width="11" height="11" rx="2"/><path d="M15.5 8.5V6.3a1.8 1.8 0 0 0-1.8-1.8H6.3a1.8 1.8 0 0 0-1.8 1.8v7.4a1.8 1.8 0 0 0 1.8 1.8h2.2"/>',
    "clipboard": '<rect x="5" y="5.5" width="14" height="15" rx="2"/><path d="M9 5.5V4.2h6v1.3"/><path d="M8.5 11h7M8.5 15h5"/>',
    "undo": '<path d="M8.5 5.5L4 10l4.5 4.5"/><path d="M4.5 10h9a5.5 5.5 0 0 1 0 11h-2"/>',
    "redo": '<path d="M15.5 5.5L20 10l-4.5 4.5"/><path d="M19.5 10h-9a5.5 5.5 0 0 0 0 11h2"/>',
    "rotate-left": '<path d="M4.5 5v5h5"/><path d="M5.2 10a8 8 0 1 1 2.2 7.5"/>',
    "rotate-right": '<path d="M19.5 5v5h-5"/><path d="M18.8 10a8 8 0 1 0-2.2 7.5"/>',
    "crop": '<path d="M7 3.5v13.5h13.5"/><path d="M3.5 7H17v13.5"/>',
    "reset": '<path d="M4.5 5v5h5"/><path d="M5.2 10A8 8 0 1 1 8 18"/>',
    "info": '<circle cx="12" cy="12" r="8.5"/><line x1="12" y1="11" x2="12" y2="16.5"/><circle cx="12" cy="7.8" r="0.9" fill="COLOR" stroke="none"/>',
    "zoom-in": '<circle cx="10.5" cy="10.5" r="6"/><line x1="15" y1="15" x2="20" y2="20"/><line x1="8" y1="10.5" x2="13" y2="10.5"/><line x1="10.5" y1="8" x2="10.5" y2="13"/>',
    "zoom-out": '<circle cx="10.5" cy="10.5" r="6"/><line x1="15" y1="15" x2="20" y2="20"/><line x1="8" y1="10.5" x2="13" y2="10.5"/>',
    "fit": '<path d="M4 9V4h5"/><path d="M20 9V4h-5"/><path d="M4 15v5h5"/><path d="M20 15v5h-5"/>',
    "more": '<circle cx="5.5" cy="12" r="1.3" fill="COLOR" stroke="none"/><circle cx="12" cy="12" r="1.3" fill="COLOR" stroke="none"/><circle cx="18.5" cy="12" r="1.3" fill="COLOR" stroke="none"/>',
    "camera": '<path d="M4 8.5A1.8 1.8 0 0 1 5.8 6.7h2.4l1.4-2h4.8l1.4 2h2.4A1.8 1.8 0 0 1 20 8.5v9a1.8 1.8 0 0 1-1.8 1.8H5.8A1.8 1.8 0 0 1 4 17.5z"/><circle cx="12" cy="12.7" r="3.6"/>',
    "image": '<rect x="3.5" y="4.5" width="17" height="15" rx="2.2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M4.5 17l5-5 3.5 3.5 2.5-2.5 4 4"/>',
    "gpu": '<rect x="6.5" y="6.5" width="11" height="11" rx="2"/><rect x="9.5" y="9.5" width="5" height="5" rx="0.8"/><path d="M9 3.5v3M15 3.5v3M9 17.5v3M15 17.5v3M3.5 9h3M3.5 15h3M17.5 9h3M17.5 15h3"/>',
    "filter": '<path d="M4 5.5h16l-6.2 7.4v5.6l-3.6 1.8V13z"/>',
    "sort": '<path d="M7 4.5v15M7 19.5l-3-3M7 19.5l3-3"/><path d="M17 19.5v-15M17 4.5l-3 3M17 4.5l3 3"/>',
    "arrow-left": '<line x1="19" y1="12" x2="5" y2="12"/><path d="M11 6l-6 6 6 6"/>',
    "arrow-right": '<line x1="5" y1="12" x2="19" y2="12"/><path d="M13 6l6 6-6 6"/>',
    "eye": '<path d="M2.5 12S6 5.8 12 5.8 21.5 12 21.5 12 18 18.2 12 18.2 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
    "compare": '<rect x="3.5" y="5" width="17" height="14" rx="2"/><line x1="12" y1="5" x2="12" y2="19"/><path d="M6.5 15l2.5-3 2 2.2"/>',
    "palette": '<path d="M12 3.5a8.5 8.5 0 1 0 0 17c1.2 0 1.8-.8 1.8-1.7 0-1.5-1.2-1.7-1.2-2.9 0-.9.7-1.5 1.7-1.5h2A4.2 4.2 0 0 0 20.5 10c0-3.6-3.8-6.5-8.5-6.5z"/><circle cx="7.7" cy="11" r="1" fill="COLOR" stroke="none"/><circle cx="10.2" cy="7.7" r="1" fill="COLOR" stroke="none"/><circle cx="14.3" cy="7.7" r="1" fill="COLOR" stroke="none"/><circle cx="16.8" cy="10.5" r="1" fill="COLOR" stroke="none"/>',
    "curve": '<path d="M4 19C8 19 8.5 5 12 5s4 14 8 14"/><circle cx="4" cy="19" r="1.6" fill="ICON_BG"/><circle cx="12" cy="5" r="1.6" fill="ICON_BG"/><circle cx="20" cy="19" r="1.6" fill="ICON_BG"/><line x1="4" y1="4.5" x2="4" y2="19" opacity="0.35"/><line x1="4" y1="19" x2="20" y2="19" opacity="0.35"/>',
    "aperture": '<circle cx="12" cy="12" r="8.5"/><line x1="12" y1="3.5" x2="16" y2="10.5"/><line x1="19.7" y1="8" x2="11.6" y2="8"/><line x1="20" y1="14.2" x2="16" y2="20"/><line x1="15.5" y1="20.5" x2="11.6" y2="13.6"/><line x1="4.8" y1="18.5" x2="8.4" y2="11.6"/><line x1="4" y1="10.2" x2="12.4" y2="10.2"/>',
    "sparkle": '<path d="M11 3.5l1.8 5.2 5.2 1.8-5.2 1.8L11 17.5l-1.8-5.2L4 10.5l5.2-1.8z"/><path d="M18 14.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.8v2.4M12 18.8v2.4M2.8 12h2.4M18.8 12h2.4M5.5 5.5l1.7 1.7M16.8 16.8l1.7 1.7M5.5 18.5l1.7-1.7M16.8 7.2l1.7-1.7"/>',
    "layers": '<path d="M12 3.5l9 4.5-9 4.5L3 8z"/><path d="M3 12l9 4.5 9-4.5"/><path d="M3 16l9 4.5 9-4.5"/>',
    "eye-off": '<path d="M4 4l16 16"/><path d="M9.9 5.1A9.6 9.6 0 0 1 12 4.9c6 0 9.5 7.1 9.5 7.1a17 17 0 0 1-2.6 3.5M6.3 6.9A17.6 17.6 0 0 0 2.5 12s3.5 7.1 9.5 7.1c1.4 0 2.7-.4 3.9-.9"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
    "folder-open": '<path d="M3.5 7.2a1.8 1.8 0 0 1 1.8-1.8h4l2 2.2h7.4a1.8 1.8 0 0 1 1.8 1.8v1H3.5z"/><path d="M3.5 10.4h17l-1.8 7.8a1.8 1.8 0 0 1-1.8 1.4H5.1a1.8 1.8 0 0 1-1.8-1.4z"/>',
    "flag": '<path d="M5.5 20.5v-17"/><path d="M5.5 4c4-2.2 8 2.2 12 0v9c-4 2.2-8-2.2-12 0"/>',
    "edit": '<path d="M4 20l1-4.2L16.3 4.5a2 2 0 0 1 2.8 0l.4.4a2 2 0 0 1 0 2.8L8.2 19z"/><path d="M14.5 6.3l3.2 3.2"/>',
    "collapse": '<path d="M4 12h16"/><path d="M8 8l4-4 4 4M8 16l4 4 4-4"/>',
    "keyboard": '<rect x="2.8" y="6" width="18.4" height="12" rx="2"/><path d="M6 10h.01M9.5 10h.01M13 10h.01M16.5 10h.01M7 14h10" stroke-width="2.2"/>',
}

_CACHE = {}
_ICON_DIR = None


def _icon_dir() -> Path:
    global _ICON_DIR
    if _ICON_DIR is None:
        _ICON_DIR = default_cache_dir() / "icons"
        _ICON_DIR.mkdir(parents=True, exist_ok=True)
    return _ICON_DIR


def icon_path(name: str, color: str = "#D9D5CD") -> str:
    clean = color.lstrip("#").upper()
    key = (name, clean)
    if key in _CACHE:
        return _CACHE[key]
    paths = _PATHS.get(name, _PATHS["info"])
    # icon background for enabled knobs: derive a contrasting fill from the icon color
    bg = "#0B0C0F" if _lum(clean) > 0.45 else "#F2EFE9"
    body = paths.replace("ICON_BG", bg).replace("COLOR", color)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
        f"{body}</svg>"
    )
    fname = f"{name}-{clean}.svg"
    path = _icon_dir() / fname
    if not path.exists():
        tmp = path.with_suffix(".tmp")
        tmp.write_text(svg, encoding="utf-8")
        os.replace(tmp, path)
    _CACHE[key] = str(path)
    return str(path)


def _lum(hex6: str) -> float:
    r, g, b = (int(hex6[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def icon_image(name: str, size: int = 16, color: str = "#D9D5CD"):
    """Return a Gtk.Image for a line icon, coloured and sized via pixel_size."""
    path = icon_path(name, color)
    img = Gtk.Image.new_from_file(path)
    img.set_pixel_size(size)
    return img


def icon_pixbuf(name: str, size: int = 16, color: str = "#D9D5CD"):
    path = icon_path(name, color)
    try:
        return GdkPixbuf.Pixbuf.new_from_file_at_scale(path, size, size, True)
    except Exception:
        return None
