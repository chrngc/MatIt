#!/usr/bin/env python3
"""Core unit tests for MatIt (no GUI / GPU required).

Run:  python3 tests/test_core.py
"""

from __future__ import annotations

import math
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image

from matit import exporter
from matit.algorithms import (
    ALGORITHMS,
    ALGO_KEY,
    CROP_ASPECTS,
    DEFAULT_SETTINGS,
    HSL_BANDS,
    SECTIONS,
    aspect_value,
    default_settings,
    fmt_value,
    is_identity,
    normalize_settings,
)
from matit.catalog import Catalog
from matit.color import (
    build_curve_texture,
    curve_lut,
    linear_to_srgb,
    srgb_to_linear,
    wb_matrix,
)


def test_wb():
    for alg in ("bradford", "vonkries", "cat02", "rgb"):
        M = wb_matrix(5500, 0, alg)
        assert np.allclose(M, np.eye(3), atol=1e-6), alg
        warm = wb_matrix(8000, 0, alg) @ np.ones(3) / 3
        cool = wb_matrix(3000, 0, alg) @ np.ones(3) / 3
        assert warm[0] > warm[2], (alg, "8000K should be warmer than neutral", warm)
        assert cool[2] > cool[0], (alg, "3000K should be cooler than neutral", cool)
        mag = wb_matrix(5500, 80, alg) @ np.ones(3) / 3
        assert mag[1] < mag[0] and mag[1] < mag[2], (alg, "positive tint should move toward magenta", mag)
    assert np.allclose(wb_matrix(5500, 0, "bradford", 0), np.eye(3))


def test_srgb_roundtrip():
    x = np.linspace(0, 1, 1001).astype(np.float32)
    y = srgb_to_linear(linear_to_srgb(x))
    assert np.allclose(y, x, atol=2e-5)


def test_curves():
    pts = [[0, 0], [0.25, 0.18], [0.75, 0.85], [1, 1]]
    p = curve_lut(pts, "pchip")
    assert p.shape == (256,) and p.dtype == np.float32
    assert p[0] == 0 and p[-1] == 1
    assert np.all(np.diff(p) >= -1e-5), "pchip curve should be monotone for monotone points"
    lin = curve_lut(pts, "linear")
    assert abs(float(lin[128]) - 0.518) < 0.03   # piecewise linear at x≈0.502
    cat = curve_lut(pts, "catmull", 0.4)
    assert np.all(cat >= 0) and np.all(cat <= 1)
    # flat/clamped safety
    flat = curve_lut([[0, 0.5], [1, 0.5]], "pchip")
    assert np.allclose(flat, 0.5, atol=1e-5)
    tex = build_curve_texture(default_settings())
    assert tex.shape == (4, 256, 4)


def test_algorithm_catalogue():
    # every section feature has a registered algorithm
    for sec in SECTIONS:
        for sg in sec.get("subgroups", []):
            for feat in sg["features"]:
                fid = feat.get("id") or feat.get("key")
                assert fid in ALGORITHMS, f"missing algorithm group for {fid}"
                key = ALGO_KEY[fid]
                assert DEFAULT_SETTINGS[key] in ALGORITHMS[fid]["options"], fid
                for opt in ALGORITHMS[fid]["options"].values():
                    assert opt["name"] and opt["summary"] and opt["detail"] and opt["formula"], fid
    for fid, group in ALGORITHMS.items():
        assert len(group["options"]) >= 2, f"{fid} needs alternatives"
        assert DEFAULT_SETTINGS[ALGO_KEY[fid]] in group["options"]
        for oname, opt in group["options"].items():
            for p in opt["params"]:
                assert p["key"] in DEFAULT_SETTINGS, p["key"]
                assert p["min"] <= p["default"] <= p["max"], (oname, p)
    for b in HSL_BANDS:
        for c in "hsl":
            assert f"hsl_{b['id']}_{c}" in DEFAULT_SETTINGS


def test_normalize_and_identity():
    s = default_settings()
    assert is_identity(s)
    s.update(exposure=0.7, contrast=35, temp=7000, crop_w=0.8, curve_rgb=[[0, 0], [0.4, 0.6], [1, 1]])
    assert not is_identity(s)
    assert not is_identity({**default_settings(), 'crop_w': 0.9})
    assert not is_identity({**default_settings(), 'sharpen_masking': 30})
    assert not is_identity({**default_settings(), 'nr_detail': 70})
    assert is_identity({**default_settings(), 'grade_sh_h': 120.0})  # hue is inert at zero saturation
    n = normalize_settings({"temp": 999999, "exposure": -99, "wb_alg": "nope", "rotation": 90,
                            "crop_aspect": "1 : 1", "curve_rgb": [[0.5, 0.7], [2, -2], [-1, 0.4]]})
    assert n["temp"] == 12000
    assert n["exposure"] == -5
    assert n["wb_alg"] == "bradford"
    assert n["rotate"] == 0
    assert n["curve_rgb"] == [[0.0, 0.4], [0.5, 0.7], [1.0, 0.0]]
    assert normalize_settings({"rotate": 270})["rotate"] == 270
    # every default value passes through unchanged
    assert normalize_settings(default_settings()) == default_settings()


def test_aspect_and_format():
    assert aspect_value("Free") is None
    assert aspect_value("1 : 1") == 1.0
    assert aspect_value("16 : 9") == 16 / 9
    assert aspect_value("original") == "original"
    assert fmt_value("exposure", 0.75, "ev") == "+0.75 EV"
    assert fmt_value("temp", 7200, "k") == "7200 K"
    assert fmt_value("contrast", -12, "signed") == "−12"
    assert fmt_value("crop_angle", -2.5, "angle") == "−2.5°"


def test_catalog_and_batch():
    tmp = Path(tempfile.mkdtemp(prefix="matit_test_"))
    try:
        cat = Catalog(db_path=tmp / "catalog.db", cache_dir=tmp / "cache")
        meta = {"path": str(tmp / "a.jpg"), "filename": "a.jpg", "folder": str(tmp), "ext": "jpg",
                "file_size": 123, "raw": 0, "width": 100, "height": 80, "format": "JPEG"}
        p1 = cat.add_or_update(meta)
        p2 = cat.add_or_update({**meta, "path": str(tmp / "b.jpg"), "filename": "b.jpg"})
        assert p1 != p2
        # re-import keeps id
        assert cat.add_or_update(meta) == p1
        a = cat.create_album("Trip")
        cat.add_to_album(a, [p1])
        assert [p["id"] for p in cat.list_photos(album_id=a)] == [p1]
        s = cat.get_settings(p1)
        s["exposure"] = 1.25
        s["crop_w"] = 0.8
        cat.save_settings(p1, s)
        assert cat.get_photo(p1)["edited"] == 1
        cat.update_flags(p1, rating=4, favorite=1)
        assert cat.list_photos(favorites=True)[0]["id"] == p1
        assert cat.list_photos(min_rating=4)[0]["id"] == p1
        # copy settings to p2 keeps p2's crop
        s2 = cat.get_settings(p2)
        s2["crop_w"] = 0.5
        cat.save_settings(p2, s2)
        clip = cat.get_settings(p1)
        for k in ("crop_w",):
            clip[k] = cat.get_settings(p2)[k]
        cat.save_settings(p2, clip)
        assert abs(cat.get_settings(p2)["exposure"] - 1.25) < 1e-9
        assert abs(cat.get_settings(p2)["crop_w"] - 0.5) < 1e-9
        cat.remove_from_album(a, [p1])
        assert cat.albums()[0]["count"] == 0
        cat.delete_album(a)
        cat.delete_photo(p2)
        assert len(cat.list_photos()) == 1
        cat.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_exporter():
    tmp = Path(tempfile.mkdtemp(prefix="matit_export_"))
    try:
        settings = default_settings()
        settings.update(crop_x=0.1, crop_y=0.2, crop_w=0.5, crop_h=0.5, rotate=90)
        # 400x300 decoded, rotated -> 300x400; crop 0.5 each -> 150x200
        ow, oh = exporter.compute_output_size(400, 300, settings, {"resize_mode": "original"})
        assert (ow, oh) == (150, 200), (ow, oh)
        ow, oh = exporter.compute_output_size(400, 300, settings, {"resize_mode": "long_edge", "resize_long_edge": 100})
        assert max(ow, oh) == 100, (ow, oh)
        ow, oh = exporter.compute_output_size(400, 300, settings, {"resize_mode": "percent", "resize_percent": 50})
        assert (ow, oh) == (75, 100), (ow, oh)

        rgb = np.zeros((24, 32, 3), dtype=np.float32)
        rgb[..., 0] = np.linspace(0, 1, 32)[None, :]
        rgb[..., 1] = np.linspace(0, 1, 24)[:, None]
        rgb[..., 2] = 0.4
        used = set()
        for fmt, ext, kw in (("jpeg", ".jpg", {"quality": 90}), ("png", ".png", {}), ("webp", ".webp", {"quality": 85}),
                             ("tiff", ".tif", {"bit_depth": 16}), ("tiff", ".tif", {"bit_depth": 8})):
            opts = {"format": fmt, "out_dir": str(tmp), "suffix": "_x", **kw}
            p = exporter.destination_path({"filename": "test.jpg", "id": 1}, opts, used)
            assert p.suffix == ext and p.name.startswith("test_x"), p
            exporter.encode_image(rgb, p, fmt, kw.get("quality", 90), kw.get("bit_depth", 8))
            assert p.exists() and p.stat().st_size > 50
            if fmt == "tiff":
                import tifffile

                arr = tifffile.imread(str(p))
                assert arr.shape == (24, 32, 3) and arr.dtype == (np.uint16 if kw["bit_depth"] == 16 else np.uint8)
            else:
                im = Image.open(p)
                assert im.size == (32, 24)
        # duplicate names never overwrite
        p1 = exporter.destination_path({"filename": "test.jpg", "id": 1}, {"format": "jpeg", "out_dir": str(tmp), "suffix": "_x"}, used)
        p2 = exporter.destination_path({"filename": "test.jpg", "id": 1}, {"format": "jpeg", "out_dir": str(tmp), "suffix": "_x"}, used)
        assert p1.name != p2.name
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"ok  {fn.__name__}")
    print(f"All {len(fns)} core test groups passed.")


if __name__ == "__main__":
    main()
