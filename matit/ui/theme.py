"""GTK4 theme loader and design tokens for MatIt."""

from __future__ import annotations

import os
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk

# Design tokens (keep in sync with style.css)
BG = "#0A0B0E"
PANEL = "#101216"
PANEL_2 = "#14171C"
CARD = "#181C22"
BORDER = "rgba(255,255,255,0.075)"
TEXT = "#F3EFE8"
MUTED = "#9A9DA6"
DIM = "#62666F"
ACCENT = "#B57EDC"
ACCENT_2 = "#7BD9CD"
DANGER = "#FF6B6B"

ACCENT_RGB = (0.710, 0.494, 0.863)
ACCENT2_RGB = (0.482, 0.851, 0.804)
TEXT_RGB = (0.953, 0.937, 0.910)
MUTED_RGB = (0.604, 0.616, 0.651)
BG_RGB = (0.039, 0.043, 0.055)
CARD_RGB = (0.094, 0.110, 0.133)

_CSS = Path(__file__).with_name("style.css")


def hex_to_rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def load_css():
    display = Gdk.Display.get_default()
    if display is None:
        return None
    provider = Gtk.CssProvider()
    path = str(_CSS)
    try:
        provider.load_from_path(path)
    except Exception as e:
        print(f"MatIt: CSS load failed: {e}")
        try:
            provider.load_from_data(_CSS.read_text().encode("utf-8"))
        except Exception as e2:
            print(f"MatIt: CSS fallback failed: {e2}")
            return None
    Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    return provider


def set_dark(settings=None):
    try:
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
    except Exception:
        pass
