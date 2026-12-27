#!/usr/bin/python3
"""MatIt launcher.

Usage:
    python3 main.py                 # default GPU (whatever Mesa selects)
    python3 main.py --gpu intel     # prefer the Intel GPU (DRI_PRIME=0)
    python3 main.py --gpu amd       # prefer the AMD GPU (DRI_PRIME=1)
    python3 main.py --help

Environment:
    MATIT_DATA   catalog directory (default ~/.local/share/MatIt)
    MATIT_CACHE  thumbnail/icon cache (default ~/.cache/MatIt)
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _prepare_environment(gpu: str):
    os.environ.setdefault("PYOPENGL_PLATFORM", "egl")
    if gpu == "amd":
        os.environ.setdefault("DRI_PRIME", "1")
    elif gpu == "intel":
        os.environ.setdefault("DRI_PRIME", "0")
    # Launching from an environment without WAYLAND_DISPLAY (cron, odd shells)
    # still finds the running compositor socket.
    if not os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY"):
        runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        sock = Path(runtime) / "wayland-0"
        if sock.exists():
            os.environ["WAYLAND_DISPLAY"] = "wayland-0"


def main(argv=None):
    parser = argparse.ArgumentParser(description="MatIt — maths-first photo editor and album")
    parser.add_argument("--gpu", choices=["intel", "amd", "auto"], default="auto",
                        help="prefer a GPU via Mesa's DRI_PRIME (auto = driver default)")
    parser.add_argument("--version", action="store_true", help="print version and exit")
    args, _unknown = parser.parse_known_args(argv)
    if args.version:
        from matit import __version__

        print(f"MatIt {__version__}")
        return 0
    _prepare_environment(args.gpu)

    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import GLib

    from matit import APP_ID
    from matit.app import MatItApp
    GLib.set_application_name("MatIt")
    GLib.set_prgname("matit")
    app = MatItApp()
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
