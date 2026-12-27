"""Image I/O: RAW development (LibRaw via rawpy), standard image decoding,
EXIF metadata and thumbnail cache generation.

Sony ARW, Apple ProRAW (linear DNG) and ordinary DNG all go through LibRaw via
rawpy.  Decoding returns *scene-linear* float32 RGB in sRGB primaries; the rest
of MatIt works in linear light until the tone stage.
"""

from __future__ import annotations

import io
import os
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from .color import srgb_to_linear, linear_to_srgb

RAW_EXTS = {
    ".arw", ".arq", ".srf", ".sr2", ".srw",          # Sony
    ".dng",                                          # Adobe / Apple ProRAW / Leica / phones
    ".nef", ".nrw",                                  # Nikon
    ".cr2", ".cr3", ".crw",                          # Canon
    ".raf",                                          # Fujifilm
    ".rw2", ".rwl",                                  # Panasonic / Leica
    ".orf", ".ori",                                  # Olympus / OM System
    ".pef", ".ptx",                                  # Pentax
    ".3fr", ".fff", ".iiq", ".cap", ".eip",          # Hasselblad / Phase One
    ".erf", ".kdc", ".mef", ".mos", ".mrw", ".x3f", ".gpr", ".raw", ".rwz", ".dcr",
}
STANDARD_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp"}
SUPPORTED_EXTS = RAW_EXTS | STANDARD_EXTS


def is_raw(path) -> bool:
    return Path(path).suffix.lower() in RAW_EXTS


def format_label(path, make: str | None = None) -> str:
    ext = Path(path).suffix.lower()
    if ext in (".arw", ".arq", ".srf", ".sr2", ".srw"):
        return "Sony RAW"
    if ext == ".dng":
        if make is None:
            try:
                import exifread

                with open(path, "rb") as f:
                    tags = exifread.process_file(f, details=False, strict=False)
                make = str(tags.get("Image Make", "") or "")
            except Exception:
                make = ""
        if "apple" in str(make).lower():
            return "Apple ProRAW"
        return "DNG RAW"
    if ext in RAW_EXTS:
        return f"{ext[1:].upper()} RAW"
    return {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".tif": "TIFF", ".tiff": "TIFF",
            ".webp": "WebP", ".bmp": "BMP"}.get(ext, ext[1:].upper() or "IMAGE")


# ---------------------------------------------------------------------------
# metadata
# ---------------------------------------------------------------------------


def _fmt_shutter(t) -> str:
    try:
        v = float(t)
    except Exception:
        return str(t or "")
    if v <= 0:
        return ""
    if v >= 0.5:
        return f"{v:.1f} s" if abs(v - round(v)) > 0.05 else f"{v:.0f} s"
    return f"1/{int(round(1.0 / v))} s"


def _parse_exif_time(s: str) -> str:
    if not s:
        return ""
    s = str(s).strip().strip("\x00")
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s[:19], fmt).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
    return s[:19]


def _ratio(v):
    """EXIF rational / IFDRational → float."""
    try:
        return float(v)
    except Exception:
        try:
            return float(v.num) / float(v.den)
        except Exception:
            return 0.0


def read_metadata(path) -> dict:
    """Read camera/EXIF metadata without decoding pixels."""
    p = Path(path)
    meta = {
        "path": str(p.resolve()),
        "filename": p.name,
        "folder": str(p.resolve().parent),
        "ext": p.suffix.lower().lstrip("."),
        "file_size": p.stat().st_size if p.exists() else 0,
        "raw": 1 if is_raw(p) else 0,
        "width": 0,
        "height": 0,
        "make": "",
        "model": "",
        "lens": "",
        "iso": 0,
        "shutter": "",
        "aperture": 0.0,
        "focal": 0.0,
        "captured_at": "",
        "format": (p.suffix.upper().lstrip(".") if p.exists() else ""),
        "orientation": 0,
    }
    if not p.exists():
        return meta
    if is_raw(p):
        # Camera make/model/lens/EXIF via exifread (pure Python, reads TIFF/EXIF in RAW containers)
        try:
            import exifread

            with open(p, "rb") as f:
                tags = exifread.process_file(f, details=False, strict=False)
            def t(*names):
                for n in names:
                    if n in tags:
                        return str(tags[n]).strip().strip("\x00")
                return ""
            meta["make"] = t("Image Make", "Make")
            meta["model"] = t("Image Model", "Model")
            meta["lens"] = t("EXIF LensModel", "EXIF LensMake") or ""
            meta["captured_at"] = _parse_exif_time(t("EXIF DateTimeOriginal", "Image DateTime"))
            iso = t("EXIF ISOSpeedRatings", "EXIF ISO")
            try:
                meta["iso"] = int(float(iso.split(",")[0])) if iso else 0
            except Exception:
                pass
            fn = t("EXIF FNumber")
            if fn:
                try:
                    meta["aperture"] = float(fn.split("/")[0]) / (float(fn.split("/")[1]) if "/" in fn else 1.0)
                except Exception:
                    pass
            fl = t("EXIF FocalLength")
            if fl:
                try:
                    meta["focal"] = float(fl.split("/")[0]) / (float(fl.split("/")[1]) if "/" in fl else 1.0)
                except Exception:
                    pass
            et = t("EXIF ExposureTime")
            if et:
                try:
                    if "/" in et:
                        a, b = et.split("/")[:2]
                        meta["shutter"] = _fmt_shutter(float(a) / float(b))
                    else:
                        meta["shutter"] = _fmt_shutter(float(et))
                except Exception:
                    meta["shutter"] = et
            meta["format"] = format_label(p, meta.get("make", ""))
        except Exception:
            pass
        # Dimensions + LibRaw's own metadata fallback
        try:
            import rawpy

            raw = rawpy.imread(str(p))
            try:
                sz = raw.sizes
                meta["width"] = int(sz.width)
                meta["height"] = int(sz.height)
                if not meta["height"] and getattr(sz, "iheight", 0):
                    meta["width"], meta["height"] = int(sz.iwidth), int(sz.iheight)
                if int(getattr(sz, "flip", 0) or 0) in (5, 6, 7, 8):
                    meta["width"], meta["height"] = meta["height"], meta["width"]
            finally:
                try:
                    other = raw.other
                    if not meta["iso"]:
                        meta["iso"] = int(getattr(other, "iso_speed", 0) or 0)
                    if not meta["shutter"]:
                        meta["shutter"] = _fmt_shutter(getattr(other, "shutter_speed", 0) or 0)
                    if not meta["aperture"]:
                        meta["aperture"] = float(getattr(other, "aperture", 0) or 0)
                    if not meta["focal"]:
                        meta["focal"] = float(getattr(other, "focal_length", 0) or 0)
                    if not meta["captured_at"]:
                        ts = getattr(other, "timestamp", None)
                        if isinstance(ts, datetime):
                            meta["captured_at"] = ts.strftime("%Y-%m-%d %H:%M:%S")
                    if not meta["lens"]:
                        lens = getattr(raw, "lens", None)
                        if lens is not None:
                            meta["lens"] = str(getattr(lens, "model", "") or "")
                except Exception:
                    pass
                raw.close()
        except Exception:
            pass
    else:
        try:
            with Image.open(p) as im:
                meta["width"], meta["height"] = im.size
                try:
                    exif = im.getexif()
                    meta["make"] = str(exif.get(271, "") or "").strip()
                    meta["model"] = str(exif.get(272, "") or "").strip()
                    meta["captured_at"] = _parse_exif_time(str(exif.get(306, "") or ""))
                    ifd = exif.get_ifd(0x8769)
                    if ifd:
                        meta["lens"] = str(ifd.get(42036, "") or "").strip()
                        if ifd.get(36867):
                            meta["captured_at"] = _parse_exif_time(str(ifd.get(36867)))
                        try:
                            meta["iso"] = int(_ratio(ifd.get(34855, 0)) or 0)
                        except Exception:
                            pass
                        fn = ifd.get(33437)
                        if fn is not None:
                            meta["aperture"] = round(_ratio(fn), 1)
                        fl = ifd.get(37386)
                        if fl is not None:
                            meta["focal"] = round(_ratio(fl), 1)
                        et = ifd.get(33434)
                        if et is not None:
                            meta["shutter"] = _fmt_shutter(_ratio(et))
                except Exception:
                    pass
        except Exception:
            pass
    return meta


# ---------------------------------------------------------------------------
# decode to scene-linear RGB
# ---------------------------------------------------------------------------


def _resize_float(rgb: np.ndarray, max_side: int) -> np.ndarray:
    h, w = rgb.shape[:2]
    m = max(h, w)
    if m <= max_side:
        return rgb
    s = max_side / float(m)
    nw, nh = max(1, int(round(w * s))), max(1, int(round(h * s)))
    chans = []
    for c in range(3):
        im = Image.fromarray(np.ascontiguousarray(rgb[..., c].astype(np.float32)), mode="F")
        chans.append(np.asarray(im.resize((nw, nh), Image.LANCZOS), dtype=np.float32))
    return np.stack(chans, axis=-1)


def _raw_postprocess(raw, half: bool) -> np.ndarray:
    """LibRaw → linear float32 RGB (sRGB primaries)."""
    import rawpy

    kwargs = dict(
        half_size=half,
        gamma=(1, 1),
        no_auto_bright=True,
        output_bps=16,
        output_color=rawpy.ColorSpace.sRGB,
        use_camera_wb=True,
    )
    # Some LibRaw builds do not know all params; fall back to the essential ones.
    try:
        return raw.postprocess(**kwargs)
    except Exception:
        kwargs.pop("output_color", None)
        return raw.postprocess(**kwargs)


def load_linear(path, preview: bool = True, max_side: int | None = 1600) -> np.ndarray:
    """Decode an image to float32 linear-light RGB in [0,1] (H,W,3).

    preview=True uses LibRaw half-size decoding for RAWs and optionally
    downsamples so interactive work stays light.  preview=False decodes at full
    resolution for export.
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(str(p))
    if is_raw(p):
        import rawpy

        raw = rawpy.imread(str(p))
        try:
            long_side = int(raw.sizes.width or raw.sizes.iwidth)
            half = preview and long_side > 3000
            arr = _raw_postprocess(raw, half)
        finally:
            raw.close()
        lin = arr.astype(np.float32) / 65535.0
        if preview and max_side:
            lin = _resize_float(lin, max_side)
        return np.clip(lin, 0.0, 1.0)

    with Image.open(p) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (10, 11, 14, 255))
            im = Image.alpha_composite(bg, im)
        im = im.convert("RGB")
        if preview and max_side and max(im.size) > max_side:
            s = max_side / float(max(im.size))
            im = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
        srgb = np.asarray(im, dtype=np.float32) / 255.0
    return srgb_to_linear(srgb)


# ---------------------------------------------------------------------------
# thumbnails
# ---------------------------------------------------------------------------


def make_thumbnail(path, out_path, size: int = 720) -> bool:
    """Create/replace a small sRGB JPEG preview used by the gallery and
    filmstrip.  Uses the embedded RAW preview when available (fast), and falls
    back to a half-size LibRaw render."""
    p = Path(path)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img = None
    try:
        if is_raw(p):
            import rawpy

            raw = rawpy.imread(str(p))
            try:
                try:
                    th = raw.extract_thumb()
                    data = th.data
                    if isinstance(data, (bytes, bytearray)):
                        im = Image.open(io.BytesIO(data))
                        im.load()
                        if max(im.size) >= min(size, 400):
                            img = im.convert("RGB")
                except Exception:
                    img = None
                if img is None:
                    arr = raw.postprocess(half_size=True, output_bps=8, output_color=rawpy.ColorSpace.sRGB,
                                          use_camera_wb=True, no_auto_bright=False)
                    img = Image.fromarray(arr, "RGB")
            finally:
                raw.close()
        else:
            with Image.open(p) as im:
                im.draft("RGB", (size * 2, size * 2))
                img = ImageOps.exif_transpose(im).convert("RGB")
    except Exception:
        img = None
    if img is None:
        # Last-resort placeholder so the gallery never breaks on a bad file.
        img = Image.new("RGB", (size, int(size * 2 / 3)), (26, 28, 34))
        img.paste((40, 44, 52), (0, 0, size, size // 3))
    if img.mode != "RGB":
        img = img.convert("RGB")
    img.thumbnail((size, size), Image.LANCZOS)
    tmp = out.with_suffix(".tmp.jpg")
    img.save(tmp, "JPEG", quality=88, optimize=True)
    os.replace(tmp, out)
    return True


# ---------------------------------------------------------------------------
# dehaze atmospheric statistics
# ---------------------------------------------------------------------------


def _min_filter_small(img: np.ndarray, radius: int) -> np.ndarray:
    out = img.copy()
    for dy in range(-radius, radius + 1):
        shifted = np.roll(img, dy, axis=0)
        for dx in range(-radius, radius + 1):
            out = np.minimum(out, np.roll(shifted, dx, axis=1))
    return out


def dehaze_stats(display_rgb: np.ndarray) -> dict:
    """Estimate atmospheric light A, global dark-channel value and a first
    transmission estimate from a display-encoded RGB image.  Downsampled to
    ~192 px so this costs a few milliseconds."""
    h, w = display_rgb.shape[:2]
    s = max(1, int(round(max(h, w) / 160.0)))
    small = display_rgb[::s, ::s, :3]
    small = np.clip(small, 0.0, 1.0)
    minc = small.min(axis=2)
    rad = max(1, min(4, max(small.shape[:2]) // 40))
    dark = _min_filter_small(minc, rad)
    flat = dark.ravel()
    k = max(1, int(len(flat) * 0.001))
    # Atmospheric light: the brightest pixels in the dark channel (He et al.)
    idx = np.argpartition(flat, -k)[-k:]
    ys, xs = np.unravel_index(idx, dark.shape)
    A = small[ys, xs].mean(axis=0)
    A = np.clip(A, 0.45, 1.0).astype(np.float32)
    norm = small / np.maximum(A, 1e-3)
    ndark = _min_filter_small(norm.min(axis=2), rad)
    g = float(np.percentile(ndark, 10.0))
    return {"A": [float(A[0]), float(A[1]), float(A[2])], "global_dark": max(0.0, min(1.0, g))}


# ---------------------------------------------------------------------------
# small utilities for the UI
# ---------------------------------------------------------------------------


def human_size(n: int) -> str:
    try:
        n = float(n)
    except Exception:
        return "—"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GB"


def short_lens(make: str, model: str) -> str:
    m = (model or make or "").strip()
    return m


def short_gpu_name(renderer: str) -> str:
    r = renderer or ""
    for prefix in ("Mesa ",):
        if r.startswith(prefix):
            r = r[len(prefix):]
    r = r.replace("(R)", "").replace("(TM)", "").replace("(tm)", "")
    r = r.replace(" Graphics", "").replace("OpenGL Engine", "")
    import re
    r = re.sub(r"\s*\([^)]*\)", "", r).strip()
    return r
