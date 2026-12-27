"""Export helpers: output geometry, filename generation and image encoding."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image

FORMATS = [
    {"id": "jpeg", "name": "JPEG", "ext": ".jpg"},
    {"id": "png", "name": "PNG", "ext": ".png"},
    {"id": "tiff", "name": "TIFF", "ext": ".tif"},
    {"id": "webp", "name": "WebP", "ext": ".webp"},
]


def _rot_dims(w, h, rotate):
    return (w, h) if int(rotate) % 180 == 0 else (h, w)


def crop_pixels(src_w: int, src_h: int, settings: dict):
    """Pixel size of the cropped region before any export resize."""
    rot = int(settings.get("rotate", 0)) % 360 // 90
    wr, hr = _rot_dims(src_w, src_h, rot * 90)
    cw = max(0.02, min(1.0, float(settings.get("crop_w", 1.0))))
    ch = max(0.02, min(1.0, float(settings.get("crop_h", 1.0))))
    cx = max(0.0, min(1.0 - cw, float(settings.get("crop_x", 0.0))))
    cy = max(0.0, min(1.0 - ch, float(settings.get("crop_y", 0.0))))
    return wr, hr, cx, cy, cw, ch


def compute_output_size(src_w: int, src_h: int, settings: dict, options: dict):
    """Return (out_w, out_h) for the requested crop + resize mode."""
    wr, hr, cx, cy, cw, ch = crop_pixels(src_w, src_h, settings)
    base_w, base_h = cw * wr, ch * hr
    mode = options.get("resize_mode", "original")
    scale = 1.0
    if mode == "long_edge":
        target = float(options.get("resize_long_edge", 2048))
        scale = target / max(base_w, base_h, 1.0)
    elif mode == "percent":
        scale = float(options.get("resize_percent", 100.0)) / 100.0
    ow = max(1, int(round(base_w * scale)))
    oh = max(1, int(round(base_h * scale)))
    return ow, oh


def destination_path(photo: dict, options: dict, used: set[str]) -> Path:
    out_dir = Path(options.get("out_dir") or (Path.home() / "Pictures" / "MatIt Exports")).expanduser()
    fmt = options.get("format", "jpeg")
    ext = next((f["ext"] for f in FORMATS if f["id"] == fmt), ".jpg")
    suffix = options.get("suffix", "_matit") or ""
    stem = Path(photo.get("filename") or f"photo_{photo.get('id', 0)}").stem
    suffix = "".join(c for c in suffix if c not in '/\\:*?"<>|').strip()
    base = f"{stem}{suffix}"
    cand = out_dir / f"{base}{ext}"
    n = 2
    while str(cand).lower() in used or cand.exists():
        cand = out_dir / f"{base}-{n}{ext}"
        n += 1
    used.add(str(cand).lower())
    return cand


def encode_image(rgb: np.ndarray, path: Path, fmt: str, quality: int = 90, bit_depth: int = 8):
    """Encode float display-sRGB RGB (H,W,3 in 0..1) to disk."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.clip(np.asarray(rgb, dtype=np.float32)[..., :3], 0.0, 1.0)
    h, w = arr.shape[:2]
    u8 = (arr * 255.0 + 0.5).astype(np.uint8)
    tmp = path.with_name(path.name + ".part" + path.suffix)
    if fmt == "jpeg":
        Image.fromarray(u8, "RGB").save(tmp, "JPEG", quality=int(max(1, min(100, quality))), optimize=True)
    elif fmt == "png":
        Image.fromarray(u8, "RGB").save(tmp, "PNG", compress_level=6)
    elif fmt == "webp":
        Image.fromarray(u8, "RGB").save(tmp, "WEBP", quality=int(max(1, min(100, quality))), method=4)
    elif fmt == "tiff":
        import tifffile

        if int(bit_depth) >= 16:
            u16 = (arr * 65535.0 + 0.5).astype(np.uint16)
            tifffile.imwrite(str(tmp), u16, photometric="rgb", metadata=None)
        else:
            tifffile.imwrite(str(tmp), u8, photometric="rgb", metadata=None)
    else:
        Image.fromarray(u8, "RGB").save(tmp, "PNG")
    tmp.replace(path)
    return path


def describe_options(options: dict) -> str:
    fmt = options.get("format", "jpeg").upper()
    mode = options.get("resize_mode", "original")
    if mode == "long_edge":
        size = f"{int(options.get('resize_long_edge', 2048))} px long edge"
    elif mode == "percent":
        size = f"{int(options.get('resize_percent', 100))}%"
    else:
        size = "original size"
    return f"{fmt} · {size} · sRGB"
