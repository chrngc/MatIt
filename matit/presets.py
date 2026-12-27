"""Built-in looks ("presets") — small bundles of adjustments that show off the
pipeline without pretending to replace a full preset marketplace."""

PRESETS = [
    {
        "name": "Original",
        "tag": "No edits",
        "colors": ("#2b2e35", "#3a3e47"),
        "settings": {},
    },
    {
        "name": "Golden Hour",
        "tag": "Warm, glowing",
        "colors": ("#f6a24b", "#b44a2b"),
        "settings": {
            "temp": 7200.0, "tint": 8.0, "exposure": 0.25, "contrast": 12.0,
            "highlights": -28.0, "shadows": 22.0, "whites": 12.0, "blacks": 6.0,
            "texture": 8.0, "clarity": 10.0, "vibrance": 22.0, "saturation": 4.0,
            "grade_hi_h": 42.0, "grade_hi_s": 22.0, "grade_sh_h": 215.0, "grade_sh_s": 8.0,
            "vignette_amt": -14.0,
        },
    },
    {
        "name": "Cool Steel",
        "tag": "Crisp, architectural",
        "colors": ("#7ba7d9", "#2e425e"),
        "settings": {
            "temp": 4500.0, "tint": -4.0, "exposure": -0.10, "contrast": 22.0,
            "highlights": -18.0, "shadows": 16.0, "whites": 10.0, "blacks": -10.0,
            "texture": 16.0, "clarity": 26.0, "dehaze": 12.0, "vibrance": -6.0,
            "saturation": -8.0, "sharpen_amt": 55.0, "sharpen_masking": 20.0,
            "grade_sh_h": 212.0, "grade_sh_s": 14.0, "grade_hi_h": 205.0, "grade_hi_s": 8.0,
        },
    },
    {
        "name": "Matte Film",
        "tag": "Faded blacks, soft colour",
        "colors": ("#c9a98a", "#6f7f6a"),
        "settings": {
            "contrast": -8.0, "highlights": -22.0, "shadows": 26.0, "blacks": 28.0,
            "vibrance": -10.0, "saturation": -14.0, "clarity": -8.0,
            "curve_rgb": [[0.0, 0.07], [0.25, 0.25], [0.75, 0.77], [1.0, 0.95]],
            "curve_interp": "pchip",
            "grade_sh_h": 155.0, "grade_sh_s": 10.0, "grade_hi_h": 44.0, "grade_hi_s": 10.0,
            "grade_blending": 62.0,
            "grain_amt": 26.0, "grain_size": 32.0, "grain_rough": 55.0, "grain_alg": "film",
            "vignette_amt": -10.0,
        },
    },
    {
        "name": "Vivid Pop",
        "tag": "Bold colour, punchy contrast",
        "colors": ("#ff5f6d", "#ffc371"),
        "settings": {
            "exposure": 0.05, "contrast": 26.0, "highlights": -20.0, "shadows": 14.0,
            "whites": 14.0, "blacks": -12.0, "texture": 12.0, "clarity": 20.0,
            "dehaze": 10.0, "vibrance": 38.0, "saturation": 12.0,
            "sharpen_amt": 52.0, "sharpen_radius": 1.0, "sharpen_detail": 30.0, "sharpen_masking": 15.0,
            "curve_rgb": [[0.0, 0.0], [0.22, 0.18], [0.78, 0.84], [1.0, 1.0]],
            "curve_interp": "pchip",
        },
    },
    {
        "name": "Noir",
        "tag": "High-contrast monochrome",
        "colors": ("#d7d7d7", "#3b3b3b"),
        "settings": {
            "saturation": -100.0, "contrast": 34.0, "highlights": -18.0, "shadows": 10.0,
            "whites": 12.0, "blacks": -16.0, "clarity": 24.0, "texture": 16.0,
            "dehaze": 8.0, "sharpen_amt": 60.0, "sharpen_masking": 30.0,
            "curve_rgb": [[0.0, 0.0], [0.25, 0.17], [0.75, 0.85], [1.0, 1.0]],
            "grain_amt": 30.0, "grain_size": 28.0, "grain_rough": 60.0, "grain_alg": "gaussian",
            "vignette_amt": -22.0, "vignette_mid": 42.0,
        },
    },
    {
        "name": "Cinematic",
        "tag": "Teal shadows, amber skin",
        "colors": ("#1f6f7a", "#f2a65a"),
        "settings": {
            "exposure": -0.08, "contrast": 14.0, "highlights": -26.0, "shadows": 18.0,
            "whites": -4.0, "blacks": 10.0, "clarity": 12.0, "vibrance": 10.0, "saturation": -6.0,
            "grade_sh_h": 196.0, "grade_sh_s": 26.0, "grade_mid_h": 36.0, "grade_mid_s": 8.0,
            "grade_hi_h": 40.0, "grade_hi_s": 22.0, "grade_blending": 42.0, "grade_balance": -8.0,
            "grade_gl_h": 205.0, "grade_gl_s": 6.0,
            "curve_rgb": [[0.0, 0.03], [0.3, 0.27], [0.72, 0.78], [1.0, 0.97]],
            "grain_amt": 14.0, "grain_size": 26.0, "grain_rough": 45.0,
            "vignette_amt": -16.0, "vignette_mid": 46.0,
        },
    },
    {
        "name": "Soft Portrait",
        "tag": "Gentle skin and open shadows",
        "colors": ("#f3c6b3", "#a77c7a"),
        "settings": {
            "temp": 6000.0, "tint": 4.0, "exposure": 0.22, "contrast": -6.0,
            "highlights": -20.0, "shadows": 24.0, "whites": 6.0, "blacks": 8.0,
            "texture": -18.0, "clarity": -14.0, "vibrance": 12.0, "saturation": -4.0,
            "sharpen_amt": 28.0, "sharpen_masking": 45.0,
            "nr_lum": 18.0, "nr_color": 30.0, "nr_alg": "bilateral",
            "grade_hi_h": 32.0, "grade_hi_s": 8.0, "grade_sh_h": 18.0, "grade_sh_s": 6.0,
            "vignette_amt": -8.0, "vignette_feather": 70.0,
        },
    },
    {
        "name": "Moody Forest",
        "tag": "Deep greens, cool air",
        "colors": ("#2f6b57", "#14231f"),
        "settings": {
            "temp": 5100.0, "tint": -6.0, "exposure": -0.18, "contrast": 18.0,
            "highlights": -30.0, "shadows": 20.0, "whites": -8.0, "blacks": -8.0,
            "texture": 14.0, "clarity": 22.0, "dehaze": 16.0, "vibrance": 6.0, "saturation": -4.0,
            "hsl_green_h": 14.0, "hsl_green_s": -18.0, "hsl_green_l": -12.0,
            "hsl_aqua_h": -10.0, "hsl_aqua_s": -10.0,
            "grade_sh_h": 175.0, "grade_sh_s": 18.0, "grade_hi_h": 48.0, "grade_hi_s": 8.0,
            "vignette_amt": -20.0,
        },
    },
]


def preset_override(preset: dict) -> dict:
    """Settings delta for a preset.  Curves are copied so callers can't mutate
    the preset table."""
    import copy

    return copy.deepcopy(preset.get("settings", {}))
