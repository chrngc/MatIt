"""Shared colour science helpers: sRGB transfer, white balance matrices and
tone-curve interpolation.  Used by both the CPU reference pipeline and the
OpenGL renderer (which receives the precomputed 3×3 WB matrix and 256-entry
curve LUTs as uniforms/textures).
"""

from __future__ import annotations

import math
import numpy as np

# ---------------------------------------------------------------------------
# sRGB transfer functions
# ---------------------------------------------------------------------------


def srgb_to_linear(x):
    x = np.asarray(x, dtype=np.float32)
    return np.where(x <= 0.04045, x / 12.92, ((np.maximum(x, 0) + 0.055) / 1.055) ** 2.4).astype(np.float32)


def linear_to_srgb(x):
    x = np.asarray(x, dtype=np.float32)
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(np.maximum(x, 1e-8), 1 / 2.4) - 0.055).astype(np.float32)


def luminance(rgb):
    return 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]


# ---------------------------------------------------------------------------
# white balance
# ---------------------------------------------------------------------------

_M_BRADFORD = np.array(
    [[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]], dtype=np.float64
)
_M_HPE = np.array(
    [[0.38971, 0.68898, -0.07868], [-0.22981, 1.18340, 0.04641], [0.0, 0.0, 1.0]], dtype=np.float64
)
_M_CAT02 = np.array(
    [[0.7328, 0.4296, -0.1624], [-0.7036, 1.6975, 0.0061], [0.0030, 0.0136, 0.9834]], dtype=np.float64
)
_WB_MATS = {"bradford": _M_BRADFORD, "vonkries": _M_HPE, "cat02": _M_CAT02}

# Reference illuminant used by the slider's neutral position.
REF_TEMP = 5500.0


def planckian_xy(temp: float):
    """CIE 1931 xy of a black body, Kim et al. cubic approximation (1667–25000 K)."""
    T = float(max(1667.0, min(25000.0, temp)))
    if T <= 4000.0:
        x = -0.2661239e9 / T**3 - 0.2343589e6 / T**2 + 0.8776956e3 / T + 0.179910
    else:
        x = -3.0258469e9 / T**3 + 2.1070379e6 / T**2 + 0.2226347e3 / T + 0.240390
    x2, x3 = x * x, x * x * x
    if T <= 2222.0:
        y = -1.1063814 * x3 - 1.34811020 * x2 + 2.18555832 * x - 0.20219683
    elif T <= 4000.0:
        y = -0.9549476 * x3 - 1.37418593 * x2 + 2.09137015 * x - 0.16748867
    else:
        y = 3.0817580 * x3 - 5.87338670 * x2 + 3.75112997 * x - 0.37001483
    return x, y


def white_xyz(temp: float, tint: float = 0.0):
    """XYZ (Y=1) of the slider's target illuminant.  Positive tint moves the
    target white toward green, so the adapted image moves toward magenta."""
    x, y = planckian_xy(temp)
    # Perpendicular-ish shift in xy; positive tint = magenta output.
    y += (float(tint) / 150.0) * 0.035
    x *= 1.0 - 0.10 * (float(tint) / 150.0)
    x = min(max(x, 0.05), 0.75)
    y = min(max(y, 0.05), 0.85)
    if x + y > 0.95:
        k = 0.95 / (x + y)
        x *= k
        y *= k
    return np.array([x / y, 1.0, (1.0 - x - y) / y], dtype=np.float64)


def wb_matrix(temp: float, tint: float, alg: str = "bradford", strength: float = 100.0) -> np.ndarray:
    """Return a row-major 3×3 matrix that applies the chosen white balance to
    linear RGB.  At (REF_TEMP, 0) every algorithm returns identity."""
    strength = float(np.clip(strength, 0.0, 100.0)) / 100.0
    if alg == "rgb":
        t = (float(temp) - REF_TEMP) / REF_TEMP
        r = math.exp(0.35 * t)
        b = math.exp(-0.32 * t)
        g = math.exp(-(float(tint) / 150.0) * 0.30)
        # Keep overall luminance roughly neutral
        norm = 0.2126 * r + 0.7152 * g + 0.0722 * b
        gains = np.diag([r / norm, g / norm, b / norm])
        return ((1 - strength) * np.eye(3) + strength * gains).astype(np.float64)

    M = _WB_MATS.get(alg, _M_BRADFORD)
    src = white_xyz(REF_TEMP, 0.0)
    dst = white_xyz(temp, tint)
    cone_src = M @ src
    cone_dst = M @ dst
    gain = cone_src / np.maximum(cone_dst, 1e-6)
    adapt = np.linalg.inv(M) @ np.diag(gain) @ M
    # Guard against extreme gains at very low/high temperatures.
    A = (1 - strength) * np.eye(3) + strength * adapt
    return A


def wb_matrix_gl(temp: float, tint: float, alg: str = "bradford", strength: float = 100.0) -> np.ndarray:
    """Column-major float32 matrix for glUniformMatrix3fv(..., transpose=GL_FALSE)."""
    return np.ascontiguousarray(wb_matrix(temp, tint, alg, strength).T.astype(np.float32))


# ---------------------------------------------------------------------------
# tone curve LUT
# ---------------------------------------------------------------------------


def _pchip_slopes(x, y):
    n = len(x)
    h = np.diff(x)
    delta = np.diff(y) / h
    m = np.zeros(n)
    if n == 2:
        m[:] = delta[0]
        return m
    for i in range(1, n - 1):
        d0, d1 = delta[i - 1], delta[i]
        if d0 * d1 <= 0:
            m[i] = 0.0
        else:
            w1 = 2 * h[i] + h[i - 1]
            w2 = h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / d0 + w2 / d1)
    # endpoints (shape preserving three-point formula)
    m0 = ((2 * h[0] + h[1]) * delta[0] - h[0] * delta[1]) / (h[0] + h[1])
    if np.sign(m0) != np.sign(delta[0]):
        m0 = 0.0
    elif np.sign(delta[0]) != np.sign(delta[1]) and abs(m0) > 3 * abs(delta[0]):
        m0 = 3 * delta[0]
    m[-1] = ((2 * h[-1] + h[-2]) * delta[-1] - h[-1] * delta[-2]) / (h[-1] + h[-2])
    if np.sign(m[-1]) != np.sign(delta[-1]):
        m[-1] = 0.0
    elif np.sign(delta[-1]) != np.sign(delta[-2]) and abs(m[-1]) > 3 * abs(delta[-1]):
        m[-1] = 3 * delta[-1]
    return m


def _catmull_slopes(x, y, tension):
    n = len(x)
    m = np.zeros(n)
    if n == 2:
        m[:] = (y[1] - y[0]) / (x[1] - x[0])
        return m
    s = 1.0 - 0.9 * float(np.clip(tension, 0.0, 1.0))
    for i in range(n):
        if i == 0:
            m[i] = s * (y[1] - y[0]) / (x[1] - x[0])
        elif i == n - 1:
            m[i] = s * (y[-1] - y[-2]) / (x[-1] - x[-2])
        else:
            m[i] = s * (y[i + 1] - y[i - 1]) / (x[i + 1] - x[i - 1])
    return m


def curve_lut(points, interp="pchip", tension=0.5, n=256) -> np.ndarray:
    """Evaluate a control-point curve into an n-entry float32 LUT in [0,1]."""
    pts = sorted(((float(p[0]), float(p[1])) for p in points), key=lambda p: p[0])
    pts = [(max(0.0, min(1.0, x)), max(0.0, min(1.0, y))) for x, y in pts]
    # collapse duplicate x
    clean = []
    for p in pts:
        if clean and abs(p[0] - clean[-1][0]) < 1e-5:
            clean[-1] = p
        else:
            clean.append(p)
    if not clean:
        clean = [(0.0, 0.0), (1.0, 1.0)]
    if len(clean) == 1:
        clean.append((1.0, clean[0][1]))
    # ensure endpoints exist so LUT covers [0,1]
    if clean[0][0] > 1e-6:
        clean.insert(0, (0.0, clean[0][1]))
    if clean[-1][0] < 1 - 1e-6:
        clean.append((1.0, clean[-1][1]))
    x = np.array([p[0] for p in clean], dtype=np.float64)
    y = np.array([p[1] for p in clean], dtype=np.float64)
    xs = np.linspace(0.0, 1.0, n)

    if interp == "linear" or len(x) == 2 and interp == "linear":
        ys = np.interp(xs, x, y)
    else:
        if interp == "catmull":
            m = _catmull_slopes(x, y, tension)
        else:
            m = _pchip_slopes(x, y)
        h = np.diff(x)
        idx = np.clip(np.searchsorted(x, xs, side="right") - 1, 0, len(x) - 2)
        t = (xs - x[idx]) / h[idx]
        t2, t3 = t * t, t * t * t
        h00 = 2 * t3 - 3 * t2 + 1
        h10 = t3 - 2 * t2 + t
        h01 = -2 * t3 + 3 * t2
        h11 = t3 - t2
        ys = h00 * y[idx] + h10 * h[idx] * m[idx] + h01 * y[idx + 1] + h11 * h[idx] * m[idx + 1]
    return np.clip(ys, 0.0, 1.0).astype(np.float32)


def build_curve_texture(settings: dict) -> np.ndarray:
    """LUT texture for the GPU: 256×4 float32.  Row 0=red, 1=green, 2=blue,
    3=master.  Each texel stores (value, value, value, 1)."""
    n = 256
    arr = np.ones((4, n, 4), dtype=np.float32)
    for row, (key, interp_name) in enumerate(
        [("curve_r", "r"), ("curve_g", "g"), ("curve_b", "b"), ("curve_rgb", "rgb")]
    ):
        lut = curve_lut(settings.get(key, [[0, 0], [1, 1]]), settings.get("curve_interp", "pchip"),
                        settings.get("curve_tension", 0.5), n)
        arr[row, :, 0] = lut
        arr[row, :, 1] = lut
        arr[row, :, 2] = lut
        arr[row, :, 3] = 1.0
    return arr  # shape (4,256,4), row 0 at bottom; GL y sampling uses (row+0.5)/4


# ---------------------------------------------------------------------------
# small helpers for grading / hsl used by CPU fallback
# ---------------------------------------------------------------------------


def hue_to_rgb(h_deg, s=1.0, v=1.0):
    """HSV → RGB, vectorised.  h in degrees."""
    h = (np.asarray(h_deg, dtype=np.float32) % 360.0) / 60.0
    c = v * s
    x = c * (1 - np.abs(h % 2 - 1))
    z = np.zeros_like(h)
    out = np.zeros(h.shape + (3,), dtype=np.float32)
    conds = [(h < 1), (h < 2), (h < 3), (h < 4), (h < 5), (h >= 5)]
    vals = [(c, x, z), (x, c, z), (z, c, x), (z, x, c), (x, z, c), (c, z, x)]
    for cond, (r, g, b) in zip(conds, vals):
        out[..., 0] = np.where(cond, r, out[..., 0])
        out[..., 1] = np.where(cond, g, out[..., 1])
        out[..., 2] = np.where(cond, b, out[..., 2])
    m = v - c
    return (out + m).astype(np.float32)
