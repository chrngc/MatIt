"""Adjustment schema, defaults and the algorithm catalogue.

Everything the UI needs to draw a control lives here.  Each *feature* has one
main slider (or, for White Balance, two) and an algorithm selector.  Every
algorithm variant documents what it does, how it works, the formula it follows
and any extra parameters that can be tuned.

The same catalogue drives the GPU renderer and the NumPy reference pipeline, so
the dropdowns in the UI always correspond to real, selectable implementations.
"""

from __future__ import annotations

import copy

# ---------------------------------------------------------------------------
# small schema helpers
# ---------------------------------------------------------------------------


def P(key, label, lo, hi, default, step=1.0, unit="", fmt="int"):
    """Describe an algorithm-specific parameter."""
    return {
        "key": key,
        "label": label,
        "min": lo,
        "max": hi,
        "default": default,
        "step": step,
        "unit": unit,
        "fmt": fmt,
    }


def row(key, label, lo, hi, default, step=1.0, fmt="int", mid=None, **kw):
    """Describe a main adjustment slider."""
    if mid is None and lo < 0 < hi:
        mid = 0
    d = {
        "key": key,
        "label": label,
        "min": lo,
        "max": hi,
        "default": default,
        "step": step,
        "fmt": fmt,
        "mid": mid,
    }
    d.update(kw)
    return d


# Tone sliders share the explicit-zero marker.
def tone(key, label, lo=-100, hi=100, step=1.0):
    return row(key, label, lo, hi, 0, step, "signed", mid=0)


def _opt(name, summary, detail, formula, params=None):
    return {
        "name": name,
        "summary": summary,
        "detail": detail,
        "formula": formula,
        "params": params or [],
    }


# ---------------------------------------------------------------------------
# algorithm catalogue
# ---------------------------------------------------------------------------

ALGORITHMS = {
    # ---------------------------------------------------------------- white balance
    "wb": {
        "label": "White balance engine",
        "options": {
            "bradford": _opt(
                "Bradford adaptation",
                "Chromatic adaptation in XYZ using the Bradford cone response — closest to Lightroom.",
                "Converts the chosen illuminant white point into XYZ, adapts it to the D65 reference with "
                "the Bradford matrix, and applies the resulting 3×3 matrix to linear RGB. Temp sets the "
                "illuminant along the Planckian locus; Tint slides it toward green/magenta.",
                "M = M_B⁻¹ · diag(ρ_D65 / ρ_w) · M_B ,   w = xy(T, tint) ,   C′ = M · C",
                [P("wb_strength", "Adaptation strength", 0, 100, 100, 1, "%")],
            ),
            "vonkries": _opt(
                "Von Kries (HPE)",
                "Independent scaling of long, medium and short cone responses.",
                "Like Bradford, but uses the Hunt–Pointer–Estévez cone fundamentals. It gives slightly "
                "stronger red/green separation and is the classical von Kries coefficient law.",
                "M = M_HPE⁻¹ · diag(ρ_D65 / ρ_w) · M_HPE ,   C′ = M · C",
                [P("wb_strength", "Adaptation strength", 0, 100, 100, 1, "%")],
            ),
            "cat02": _opt(
                "CAT02 (CIECAM02)",
                "The CIECAM02 chromatic adaptation transform, tuned for complex viewing conditions.",
                "Uses the CAT02 cone matrix from CIECAM02. Compared with Bradford it tends to keep blues "
                "calmer when warming an image and is more conservative with saturated colours.",
                "M = M_CAT02⁻¹ · diag(ρ_D65 / ρ_w) · M_CAT02 ,   C′ = M · C",
                [P("wb_strength", "Adaptation strength", 0, 100, 100, 1, "%")],
            ),
            "rgb": _opt(
                "RGB channel gains",
                "Simple red/blue gains plus a green–magenta tint multiplier.",
                "Skips colour science entirely: warmer temperatures multiply red up and blue down. Fast, "
                "predictable and easy to reason about, but it can shift luminance slightly.",
                "R′ = R·g_R ,  G′ = G·g_G ,  B′ = B·g_B   (g from T and tint)",
                [P("wb_strength", "Effect strength", 0, 100, 100, 1, "%")],
            ),
        },
    },
    # ---------------------------------------------------------------- exposure
    "exposure": {
        "label": "Exposure engine",
        "options": {
            "linear": _opt(
                "Linear gain (Lightroom-like)",
                "Multiplies scene-linear RGB by 2^EV — a true one-stop exposure change.",
                "Exposure is applied to linear light before any tone mapping, so +1 EV doubles every "
                "scene value. This is how Lightroom's Exposure slider behaves at its core: midtones move, "
                "white balance stays intact, and highlights clip only when they run out of headroom.",
                "L′ = L · 2^EV",
            ),
            "filmic": _opt(
                "Filmic shoulder (ACES fit)",
                "ACES-style filmic S-curve that rolls highlights off smoothly instead of clipping.",
                "After the exposure gain, each channel passes through the Narkowicz ACES filmic fit. "
                "Highlights compress toward white, shadows get a gentle toe, and bright skies keep their "
                "gradient. A mix slider lets you dial the film character back toward linear.",
                "x = L·2^EV ;   f(x) = x(2.51x + 0.03) / (x(2.43x + 0.59) + 0.14)",
                [P("exposure_filmic_mix", "Filmic mix", 0, 100, 100, 1, "%")],
            ),
            "reinhard": _opt(
                "Extended Reinhard",
                "Luminance-preserving highlight roll-off with a tunable white point.",
                "Each channel is divided by (1 + L) and scaled by (1 + L/L_w²). L_w is the luminance that "
                "maps to white: lower values compress highlights harder, higher values keep more punch.",
                "L′ = L · (1 + L / L_w²) / (1 + L)",
                [P("exposure_white", "White point L_w", 1.5, 12, 4.0, 0.1, "", "float")],
            ),
            "gamma": _opt(
                "Perceptual power law",
                "Applies exposure as a gamma change on display-encoded values.",
                "Encodes RGB to sRGB, raises it to the power 2^(−0.5·EV), then decodes back to linear. "
                "Midtones respond more strongly than with a linear gain and highlights are protected, "
                "which makes it feel a little like a brightness/gamma control.",
                "y = srgb(L) ;   y′ = y^(2^(−0.5·EV)) ;   L′ = srgb⁻¹(y′)",
            ),
        },
    },
    # ---------------------------------------------------------------- contrast
    "contrast": {
        "label": "Contrast engine",
        "options": {
            "pivot": _opt(
                "Pivot S-curve (Lightroom-like)",
                "Two-sided power curve around a pivot; lifts highlights and deepens shadows.",
                "Pixel values below the pivot are darkened with one power curve and values above it are "
                "brightened with another. The pivot stays fixed, so you can decide whether the midtones "
                "anchor at 50% grey, skin tones, or a darker key.",
                "x < p:  p·(x/p)^(1+c) ;   x ≥ p:  1 − (1−p)·((1−x)/(1−p))^(1+c) ,   c = 0.8·amt",
                [P("contrast_pivot", "Pivot", 0.2, 0.8, 0.5, 0.01, "", "float")],
            ),
            "sigmoid": _opt(
                "Logistic S-curve",
                "Normalized logistic sigmoid; smooth, symmetrical and analytically clean.",
                "A logistic function centred on the pivot is rescaled so that x=0 maps to 0 and x=1 maps "
                "to 1. Gain controls the steepness. Negative amounts broaden the bell into a soft, flat "
                "low-contrast curve.",
                "S(x) = 1 / (1 + e^(−k(x−p))) ;   y = (S(x) − S(0)) / (S(1) − S(0))",
                [
                    P("contrast_pivot", "Pivot", 0.2, 0.8, 0.5, 0.01, "", "float"),
                    P("contrast_gain", "Max steepness k", 2, 12, 6.0, 0.1, "", "float"),
                ],
            ),
            "sine": _opt(
                "Sine wave contrast",
                "Adds a sinusoidal S-shape with fixed endpoints at 0 and 1.",
                "A single sine harmonic pushes low-midtones down and high-midtones up while pinning black "
                "and white. It is the gentlest of the three and never clips until the clamped extremes.",
                "y = x − 0.15·amt·sin(2πx)",
            ),
        },
    },
    # ---------------------------------------------------------------- highlights
    "highlights": {
        "label": "Highlights engine",
        "options": {
            "luminance": _opt(
                "Luminance-masked compression",
                "Darkens only bright pixels through a smooth luminance mask — Lightroom's basic idea.",
                "Builds a smooth mask from luminance above a threshold and scales RGB by the ratio Y′/Y. "
                "Negative values recover bright areas; positive values lift them toward white. Because the "
                "mask follows luminance, hue stays put and colour ratios are preserved.",
                "w = smoothstep(t, 1, Y) ;  h<0: Y′ = Y − 0.55·h·w·Y ;  h>0: Y′ = Y + 0.5·h·w·(1−Y)",
                [P("highlights_threshold", "Mask threshold", 0.2, 0.9, 0.5, 0.01, "", "float")],
            ),
            "reinhard": _opt(
                "Extended Reinhard highlights",
                "Normalized highlight compression that keeps white at white.",
                "Bright regions are compressed with an extended Reinhard curve whose strength grows with "
                "negative highlight amounts. The curve is normalized so 1.0 remains 1.0, avoiding grey "
                "highlights. Positive amounts use the same soft mask lift as the luminance mode.",
                "k = −2h ;  Y′ = Y·(1+k)/(1+kY)   (h<0, normalized to keep white)",
                [P("highlights_threshold", "Mask threshold", 0.2, 0.9, 0.5, 0.01, "", "float")],
            ),
            "log": _opt(
                "Logarithmic shoulder",
                "A log curve fits bright tones into range (or an exponential expands them).",
                "Negative highlights apply Y′ = ln(1+kY)/ln(1+k), which compresses the top end much like a "
                "film shoulder. Positive highlights use the inverse exponential expansion so bright tones "
                "bloom toward white.",
                "h<0: Y′ = ln(1+kY)/ln(1+k) ;   h>0: Y′ = (e^(kY)−1)/(e^k−1) ,   k = 4|h|",
            ),
        },
    },
    # ---------------------------------------------------------------- shadows
    "shadows": {
        "label": "Shadows engine",
        "options": {
            "luminance": _opt(
                "Luminance-masked lift",
                "Lifts (or deepens) dark tones with a smooth shadow mask, preserving white balance.",
                "A mask that is strongest at black and fades out at the threshold selects shadow pixels. "
                "The lift is proportional to √Y so pure black stays anchored while deep shadows open up. "
                "Negative values multiply the mask back down to deepen shadows.",
                "w = 1 − smoothstep(0, t, Y) ;   Y′ = Y + 0.45·s·w·(1−Y)·√Y",
                [P("shadows_threshold", "Mask threshold", 0.2, 0.9, 0.5, 0.01, "", "float")],
            ),
            "gamma": _opt(
                "Shadow gamma",
                "Applies a gamma change weighted toward shadows.",
                "Instead of adding light, this changes the exponent of the dark end (Y^(1−0.6sw)). Positive "
                "amounts open shadows smoothly; negative amounts crush them with a filmic toe.",
                "w = 1 − smoothstep(0, t, Y) ;   Y′ = Y^(1 − 0.6·s·w)",
                [P("shadows_threshold", "Mask threshold", 0.2, 0.9, 0.5, 0.01, "", "float")],
            ),
            "screen": _opt(
                "Screen / Multiply blend",
                "Screen blend lifts shadows, multiply blend deepens them.",
                "Positive amounts screen the shadow mask against the image, which lifts dark tones without "
                "ever touching highlights. Negative amounts multiply by the same mask, deepening shadows "
                "with a natural density.",
                "s>0: Y′ = 1 − (1−Y)(1 − 0.5·s·w) ;   s<0: Y′ = Y·(1 + 0.5·s·w)",
                [P("shadows_threshold", "Mask threshold", 0.2, 0.9, 0.5, 0.01, "", "float")],
            ),
        },
    },
    # ---------------------------------------------------------------- whites
    "whites": {
        "label": "Whites engine",
        "options": {
            "whitepoint": _opt(
                "White point lift",
                "Moves the brightest tones toward white (or pulls them back) with a highlight mask.",
                "A smoothstep mask focuses the change on the top of the histogram. Positive amounts push "
                "highlights toward white to set the white point; negative amounts recover detail from "
                "near-clipped brights.",
                "w = smoothstep(0.55, 1, Y) ;  a>0: Y′ = Y + 0.4·a·w·(1−Y) ;  a<0: Y′ = Y + 0.4·a·w·Y",
            ),
            "shoulder": _opt(
                "Highlight gain",
                "Gain applied only in the highlights; simple and predictable.",
                "A smoothstep-weighted multiplicative gain. It is linear in the highlights, so a small "
                "positive push creates crisp, bright whites while negative values act like a highlight "
                "exposure compensation.",
                "Y′ = Y · (1 + 0.5·a·smoothstep(0.5, 1, Y))",
            ),
            "levels": _opt(
                "White level remap",
                "Divides by a shifted white point — like moving the white input level.",
                "Positive amounts lower the white point, scaling up everything above the mask so near-whites "
                "reach 1.0. Negative amounts raise the white point and gently dim the highlights. Values are "
                "clamped to the display range.",
                "Y′ = clamp(Y / (1 − 0.4a), 0, 1)",
            ),
        },
    },
    # ---------------------------------------------------------------- blacks
    "blacks": {
        "label": "Blacks engine",
        "options": {
            "blackpoint": _opt(
                "Black point lift",
                "Raises or crushes the darkest tones with a shadow mask.",
                "Uses a quadratic shadow mask that is 1 at black and fades quickly. Positive amounts add a "
                "small offset to open up the darkest areas (matte look); negative amounts pull them toward "
                "black for deeper contrast.",
                "w = (1−Y)² ;   Y′ = clamp(Y + 0.18·a·w, 0, 1)",
            ),
            "toe": _opt(
                "Toe gamma",
                "Gamma applied near the black end, like a film toe.",
                "A gamma change limited to the lower half of the tone scale. Positive values lift the toe; "
                "negative values steepen it for a dense, filmic black.",
                "w = 1 − smoothstep(0, 0.45, Y) ;   Y′ = Y^(1 − 0.6·a·w)",
            ),
            "levels": _opt(
                "Black level remap",
                "Shifts the black input level; negative crushes, positive fogs the blacks.",
                "Maps the black point b = −0.12a to zero and rescales the rest of the range. Negative "
                "amounts remove a veil of darkness; positive amounts add a controllable matte lift.",
                "b = −0.12a ;   Y′ = clamp((Y − b) / (1 − b), 0, 1)",
            ),
        },
    },
    # ---------------------------------------------------------------- texture
    "texture": {
        "label": "Texture engine",
        "options": {
            "usm": _opt(
                "Unsharp mask",
                "Adds back small-scale detail (image minus a small Gaussian blur).",
                "A Gaussian low-pass with a small radius separates fine detail. The difference is added "
                "back to RGB. Negative amounts blend toward the low-pass, smoothing skin and fabric. This "
                "is the mechanism behind Lightroom's Texture slider.",
                "D = I − G_σ * I ;   I′ = I + a · D",
                [P("texture_radius", "Blur radius σ", 0.5, 8, 2.0, 0.1, " px", "float")],
            ),
            "soft": _opt(
                "Coring unsharp",
                "Unsharp mask with threshold coring and highlight protection — fewer halos on noise.",
                "Details below a coring threshold are ignored before boosting, so sensor noise is not "
                "amplified. A highlight-protection weight tapers the effect as luminance approaches white. "
                "The result is cleaner, more selective texture than plain USM.",
                "D = I − G_σ*I ;  D ← sign(D)·max(|D|−τ, 0) ;  I′ = I + a·(1−smoothstep(0.7,1,Y))·D",
                [
                    P("texture_radius", "Blur radius σ", 0.5, 8, 2.0, 0.1, " px", "float"),
                    P("texture_threshold", "Coring threshold τ", 0.0, 0.15, 0.03, 0.005, "", "float"),
                ],
            ),
            "multiscale": _opt(
                "Multi-scale detail",
                "Combines fine and medium detail bands for a richer, more textured look.",
                "Two high-pass bands are computed at σ and 4σ and mixed. The fine band restores micro-contrast, "
                "the medium band brings out pores, fabric weave and foliage. The Mix slider sets the balance.",
                "D = (1−m)(I − G_σ*I) + m(I − G_4σ*I) ;   I′ = I + a·D",
                [
                    P("texture_radius", "Fine radius σ", 0.5, 6, 1.5, 0.1, " px", "float"),
                    P("texture_mix", "Medium-scale mix", 0, 100, 40, 1, "%"),
                ],
            ),
        },
    },
    # ---------------------------------------------------------------- clarity
    "clarity": {
        "label": "Clarity engine",
        "options": {
            "usm": _opt(
                "Mid-scale unsharp mask",
                "Boosts local contrast with a wide blur radius — Lightroom-style clarity.",
                "Uses the same high-pass mechanism as texture but with a much larger radius, emphasising "
                "edges and structure at the scale of buildings, rocks and foliage. Negative values give a "
                "dreamy diffusion look.",
                "D = I − G_σ * I ;   I′ = I + c · D",
                [P("clarity_radius", "Blur radius σ", 4, 40, 14, 1, " px")],
            ),
            "midtone": _opt(
                "Midtone-masked clarity",
                "Applies local contrast mostly in midtones, protecting deep shadows and bright highlights.",
                "A parabolic luminance mask w = 1 − (2Y−1)² peaks at mid-grey. Local contrast is strongest in "
                "the midtones and fades to zero at black and white, which prevents halos around bright "
                "highlights and noisy shadows.",
                "w = 1 − (2Y−1)² ;   I′ = I + c·w·(I − G_σ*I)",
                [P("clarity_radius", "Blur radius σ", 4, 40, 14, 1, " px")],
            ),
            "multiscale": _opt(
                "Multi-scale local contrast",
                "Mixes two blur scales for structure at several sizes.",
                "A medium band (σ) and a broad band (4σ) are mixed equally. The medium band defines edges; "
                "the broad band adds depth and separation between objects, similar in spirit to tone mapping "
                "with local operators.",
                "D = 0.5(I − G_σ*I) + 0.5(I − G_4σ*I) ;   I′ = I + c·D",
                [P("clarity_radius", "Base blur radius σ", 3, 24, 8, 1, " px")],
            ),
        },
    },
    # ---------------------------------------------------------------- dehaze
    "dehaze": {
        "label": "Dehaze engine",
        "options": {
            "dcp": _opt(
                "Dark Channel Prior",
                "He et al. (2009): haze is estimated from the darkest channel in a local patch, then inverted.",
                "In haze-free photos at least one colour channel is close to zero somewhere in every local "
                "patch. The minimum channel in a patch estimates the haze transmission t. Atmospheric light A "
                "is measured from the brightest hazy pixels. Inverting the haze model recovers contrast and "
                "colour; negative amounts re-introduce haze instead.",
                "t = 1 − ω · min_{patch}(min_c I_c / A_c) ;   J = (I − A) / max(t, t₀) + A",
                [
                    P("dehaze_omega", "Haze retained ω", 0.5, 1.0, 0.95, 0.01, "", "float"),
                    P("dehaze_t0", "Lower transmission bound t₀", 0.05, 0.5, 0.2, 0.01, "", "float"),
                    P("dehaze_radius", "Patch radius", 3, 20, 8, 1, " px"),
                ],
            ),
            "global": _opt(
                "Global transmission",
                "Assumes one haze transmission for the whole image — fast and artifact-free.",
                "Estimates a single global dark-channel value from the image and uses it for every pixel. "
                "Because t is constant there are no patch boundaries or halos; it behaves like a physically "
                "motivated contrast and saturation correction.",
                "t = 1 − ω · d_global ;   J = (I − A) / max(t, t₀) + A",
                [
                    P("dehaze_omega", "Haze retained ω", 0.5, 1.0, 0.95, 0.01, "", "float"),
                    P("dehaze_t0", "Lower transmission bound t₀", 0.05, 0.5, 0.2, 0.01, "", "float"),
                ],
            ),
        },
    },
    # ---------------------------------------------------------------- vibrance
    "vibrance": {
        "label": "Vibrance engine",
        "options": {
            "adaptive": _opt(
                "Adaptive chroma + skin guard",
                "Boosts muted colours more than saturated ones and protects orange skin hues.",
                "Each pixel's HSV saturation S sets the headroom (1−S). A smooth hue mask reduces the boost "
                "around skin tones (about 15°–45°). Chroma is scaled around luminance, so neutrals stay "
                "neutral and already-vivid colours do not clip.",
                "k = v·(1−S)·(1 − 0.7·skin(h)) ;   C′ = Y + (1 + 1.4k)·(C − Y)",
                [P("vibrance_skin", "Skin-tone protection", 0, 100, 60, 1, "%")],
            ),
            "hsv": _opt(
                "HSV saturation",
                "Vibrance in HSV space; saturation is raised as a fraction of remaining headroom.",
                "Positive amounts move S toward 1 by a fraction of the remaining headroom, so muted colours "
                "gain more than saturated ones. Negative amounts scale S down. Value and hue are left alone.",
                "v>0: S′ = S + 0.6·v·(1−S) ;   v<0: S′ = S·(1 + 0.6·v)",
            ),
            "ycbcr": _opt(
                "YCbCr chroma",
                "Scales BT.709 chroma around luma with the adaptive weight, avoiding hue rotation.",
                "Converts RGB to YCbCr, and multiplies Cb and Cr by 1 + 1.5·v·(1−S)·(1−skin). Because chroma "
                "is scaled as a vector, hue cannot rotate, though very saturated colours may clip.",
                "k = 1 + 1.5·v·(1−S)·(1 − 0.7·skin(h)) ;   Cb′ = k·Cb ,  Cr′ = k·Cr",
                [P("vibrance_skin", "Skin-tone protection", 0, 100, 60, 1, "%")],
            ),
        },
    },
    # ---------------------------------------------------------------- saturation
    "saturation": {
        "label": "Saturation engine",
        "options": {
            "luma": _opt(
                "Luma-preserving chroma",
                "Scales RGB around Rec.709 luminance — Lightroom-like saturation.",
                "The colour difference (RGB − Y) is scaled by 1 + amount. Luminance does not move at all, "
                "so the image does not get darker or brighter as saturation changes. −100 produces a "
                "neutral monochrome image.",
                "C′ = Y + (1 + a)·(C − Y) ,   Y = 0.2126R + 0.7152G + 0.0722B",
            ),
            "hsl": _opt(
                "HSL saturation",
                "Scales saturation in HSL space; hue is preserved but luminance can drift.",
                "Converts to hue–saturation–lightness, multiplies S by 1 + amount, and converts back. This "
                "is the classic colour-wheel model; saturated blues get perceptually lighter while reds "
                "stay rich, which can be desirable or not depending on the photo.",
                "S′ = clamp(S·(1 + a), 0, 1) ;   C′ = hsl⁻¹(h, S′, L)",
            ),
            "oklab": _opt(
                "OKLab perceptual chroma",
                "Scales a/b chroma in OKLab, a perceptually uniform space; keeps lightness steady.",
                "OKLab is designed so equal numerical changes look equally different across hues. Scaling "
                "the a and b chroma axes around a fixed L avoids the hue-dependent brightness shifts of HSL "
                "and the clipping of simple RGB scaling.",
                "L, a, b = OKLab(C) ;   a′ = (1+a)·a ,  b′ = (1+a)·b ;   C′ = OKLab⁻¹(L, a′, b′)",
            ),
        },
    },
    # ---------------------------------------------------------------- sharpening
    "sharpen": {
        "label": "Sharpening engine",
        "options": {
            "usm": _opt(
                "Unsharp mask + fine detail",
                "Classic Lightroom-style sharpening: edge high-pass at radius, plus a fine-detail octave.",
                "A Gaussian high-pass extracts edges at the Radius scale. A second 4-neighbour high-pass adds "
                "fine detail weighted by the Detail slider. Masking suppresses sharpening where the local "
                "gradient is below a threshold, protecting smooth areas such as sky and skin.",
                "H = I − G_σ*I ;  F = I − blur₄(I) ;  I′ = I + k·M·(H + 0.6·d·F)",
                [P("sharpen_coring", "Coring threshold", 0, 0.05, 0.0, 0.002, "", "float")],
            ),
            "laplacian": _opt(
                "Discrete Laplacian",
                "Uses a 3×3 Laplacian kernel to extract edges — crisp, classic, a little noisy.",
                "The discrete Laplacian ∇²I is negative on the bright side of an edge and positive on the "
                "dark side. Subtracting a scaled Laplacian sharpens the edge symmetrically. It responds "
                "strongly to single-pixel detail, so Masking matters more here.",
                "∇²I = I(x+1,y)+I(x−1,y)+I(x,y+1)+I(x,y−1) − 4I ;   I′ = I − k·M·∇²I",
                [P("sharpen_coring", "Coring threshold", 0, 0.05, 0.0, 0.002, "", "float")],
            ),
            "dog": _opt(
                "Difference of Gaussians",
                "Band-pass sharpening: difference between a small and a large Gaussian blur.",
                "DoG is a smooth band-pass filter that approximates the Mexican-hat / LoG operator. It "
                "sharpens structure at a preferred scale set by the radius and σ ratio, with fewer "
                "single-pixel artefacts than a Laplacian.",
                "DoG = G_σ1*I − G_σ2*I ,  σ₂ = ρ·σ₁ ;   I′ = I + k·M·DoG",
                [P("sharpen_dog_ratio", "σ ratio ρ", 1.5, 6.0, 3.0, 0.1, "", "float")],
            ),
        },
    },
    # ---------------------------------------------------------------- noise reduction
    "nr": {
        "label": "Noise reduction engine",
        "options": {
            "bilateral": _opt(
                "Separable bilateral filter",
                "Edge-preserving smoothing; luma and chroma use separate range weights.",
                "A Gaussian blur in space is multiplied by a Gaussian weight in tone difference, so pixels "
                "only average with neighbours of similar brightness or colour. Luma and chroma are filtered "
                "separately in two 1-D passes. Detail blends some high-frequency luma back; Contrast "
                "restores local punch after smoothing.",
                "w = exp(−d²/2σ_s²)·exp(−(ΔY)²/2σ_r²) ;   out = Σw·I / Σw  (horizontal, then vertical)",
                [P("nr_radius", "Spatial radius", 1, 4, 2.0, 0.1, " px", "float")],
            ),
            "gaussian": _opt(
                "Gaussian luma / chroma",
                "Blurs chroma strongly and luma gently; classic fast noise reduction.",
                "Chroma noise is visually cheap to remove, so colour channels are smoothed with a wide "
                "Gaussian scaled by Color. Luma is blended toward a Gaussian blur scaled by Luminance, with "
                "a Detail control that preserves edge energy. Fast, soft, and predictable.",
                "Y′ = lerp(Y, G_σ*Y, s_L) ;   CbCr′ = lerp(CbCr, G_σ*CbCr, s_C)",
                [P("nr_radius", "Blur radius σ", 1, 4, 2.0, 0.1, " px", "float")],
            ),
            "median": _opt(
                "Median + chroma blur",
                "3×3 median on luminance kills salt-and-pepper noise; chroma is smoothed separately.",
                "A 3×3 median is robust to impulse noise and preserves edges better than averaging, at the "
                "cost of fine texture. Chroma is smoothed with a Gaussian and luma gets a Detail blend, so "
                "the result stays natural. Good for hot pixels and speckled high-ISO shadows.",
                "Y′ = median₃ₓ₃(Y) ;   CbCr′ = G_σ*CbCr ;   out = lerp(I, I′, s_L, s_C)",
                [P("nr_radius", "Chroma blur radius σ", 1, 4, 2.0, 0.1, " px", "float")],
            ),
        },
    },
    # ---------------------------------------------------------------- grain
    "grain": {
        "label": "Grain engine",
        "options": {
            "gaussian": _opt(
                "Value-noise grain",
                "Monochrome Gaussian-like grain created by hashing pixel coordinates.",
                "Pixel coordinates are divided by grain Size and hashed into a repeatable pseudo-random "
                "value centred on zero. Roughness mixes in a second, higher-frequency octave. Grain is "
                "strongest in the midtones, like silver-halide film, and fades in deep shadows and whites.",
                "n = hash(⌊p/s⌋) − 0.5 ;   I′ = I + 0.12·g·n·(0.6 + 0.4·(1 − |2Y−1|))",
                [P("grain_color", "Chroma grain", 0, 100, 0, 1, "%")],
            ),
            "poisson": _opt(
                "Photon (Poisson) grain",
                "Amplitude follows shot-noise statistics: stronger in brighter areas.",
                "Photon arrival is Poisson distributed; its standard deviation grows with √intensity. "
                "Three uniform hashes are summed to approximate a normal variate and scaled by √Y, so "
                "bright areas look properly noisier than deep shadows. A chroma mix adds independent "
                "per-channel grain.",
                "σ = √max(Y, 0.02) ;  n ≈ Σᵢ hashᵢ(p) − 1.5 ;   I′ = I + 0.09·g·σ·n",
                [P("grain_color", "Chroma grain", 0, 100, 0, 1, "%")],
            ),
            "film": _opt(
                "Film clumps",
                "Smooth, interpolated noise clumps with an optional colour component — more organic.",
                "Instead of per-pixel hash noise, the grain samples a smoothed value-noise field, producing "
                "soft clumps of grain at the Size scale. Roughness adds a finer octave. Chroma grain can "
                "be dialled in to mimic colour negative film.",
                "n = mix(hash(p/s), smoothNoise(p/s), 0.7) ;   I′ = I + 0.16·g·n",
                [P("grain_color", "Chroma grain", 0, 100, 35, 1, "%")],
            ),
        },
    },
    # ---------------------------------------------------------------- vignette
    "vignette": {
        "label": "Vignette engine",
        "options": {
            "smoothstep": _opt(
                "Smoothstep radial mask",
                "Radial falloff with independent midpoint and feather; natural and adjustable.",
                "The normalised radial distance r is 0 at the centre and 1 at the corners. A smoothstep "
                "between midpoint ± feather gives an S-shaped falloff. Negative amounts darken (multiply), "
                "positive amounts brighten (screen).",
                "r = ‖(uv − ½)·2‖ / √2 ;  v = smoothstep(m − f, m + f, r) ;  I′ = I·(1 − |a|·v)",
            ),
            "cos4": _opt(
                "Cos⁴ optical falloff",
                "Physical illumination falloff for a thin lens (off-axis angle θ).",
                "For an ideal thin lens, relative illuminance falls as cos⁴θ, where tanθ is proportional to "
                "radial distance. The Max half-angle parameter sets how much of that curve fits inside the "
                "frame. This is the optical reason real photos vignette in the first place.",
                "v = 1 − cos⁴(atan(r·tan θ_max)) normalised to [0,1] ;   I′ = I·(1 − |a|·v)",
                [P("vig_angle", "Max half-angle θ", 10, 70, 38, 1, "°")],
            ),
            "inverse": _opt(
                "Inverse-square falloff",
                "Illuminance falls with the square of distance from the optical axis.",
                "A point light at the exit pupil obeys an inverse-square law along the ray. With normalised "
                "coordinates, relative brightness becomes r²/(r²+k), where k is tied to the Midpoint "
                "slider. The curve has a soft shoulder at the centre and a firm edge.",
                "v = r² / (r² + k) ,  k = 1 + 4(1 − m) ;   I′ = I·(1 − |a|·v)",
            ),
        },
    },
    # ---------------------------------------------------------------- distortion
    "distortion": {
        "label": "Distortion engine",
        "options": {
            "brown": _opt(
                "Brown–Conrady (k₁, k₂)",
                "Classic radial distortion polynomial used in camera calibration.",
                "Normalised radius r is computed from the image centre. Output coordinates are pushed along "
                "the radius by (1 + k₁r² + k₂r⁴). Negative Amount corrects barrel distortion, positive "
                "corrects pincushion. Scale trims the frame after correction to hide empty corners.",
                "r² = x² + y² ;   (x′, y′) = (x, y)·(1 + k₁r² + k₂r⁴) ,   k₁ = 0.003·amt",
                [P("distort_k2", "Quartic k₂", -0.3, 0.3, 0.0, 0.005, "", "float")],
            ),
            "division": _opt(
                "Division model",
                "Single-parameter radial model (Fitzgibbon): r′ = r / (1 + λr²) — stable for strong distortion.",
                "The division model moves the singularity outside the image and fits wide-angle distortion "
                "with just one coefficient λ. It is often more stable than the polynomial when correcting "
                "strong barrel distortion on wide lenses.",
                "r′ = r / (1 + λ·r²) ,   λ = 0.006·amt ;   (x′, y′) = (x, y)·(r′/r)",
            ),
        },
    },
    # ---------------------------------------------------------------- curves
    "curve": {
        "label": "Curve interpolation",
        "options": {
            "pchip": _opt(
                "Monotone cubic (PCHIP)",
                "Smooth, shape-preserving cubic through your points — no overshoot, Lightroom-like.",
                "Fritsch–Carlson monotone cubic Hermite interpolation. Slopes are limited so the curve never "
                "overshoots between control points, which keeps skin tones smooth and prevents inverted "
                "tones. The Curve panel builds a 256-entry lookup table from these points.",
                "Cubic Hermite on each interval with limited slopes mᵢ; y(x) is monotone wherever points are",
            ),
            "catmull": _opt(
                "Catmull–Rom spline",
                "Tensioned cubic spline; more expressive and may overshoot between points.",
                "A cardinal / Catmull–Rom spline with a tension parameter. It passes through every point and "
                "has continuous first derivatives, but high tension with widely spaced points can overshoot, "
                "creating punchy or cross-processed looks.",
                "p(t) = Hermite(pᵢ₋₁, pᵢ, pᵢ₊₁, pᵢ₊₂; tension τ) , clamped to [0,1]",
                [P("curve_tension", "Tension τ", 0.0, 1.0, 0.5, 0.01, "", "float")],
            ),
            "linear": _opt(
                "Piecewise linear",
                "Straight segments between control points — exact, predictable, no smoothing.",
                "No interpolation maths beyond a line through adjacent points. Every control point is a "
                "hard corner. Useful when you want predictable zone boundaries or are studying the effect "
                "of interpolation itself.",
                "y = yᵢ + (yᵢ₊₁ − yᵢ)·(x − xᵢ)/(xᵢ₊₁ − xᵢ)   for x ∈ [xᵢ, xᵢ₊₁]",
            ),
        },
    },
    # ---------------------------------------------------------------- color mixer
    "hsl": {
        "label": "Colour mixer engine",
        "options": {
            "hsl": _opt(
                "HSL bands (Lightroom-like)",
                "Eight overlapping hue bands adjust hue, saturation and lightness in HSL space.",
                "Each band has a hue centre and a triangular falloff of width W degrees. Weights are "
                "normalised so overlapping bands blend smoothly. Hue shifts add in degrees, saturation is "
                "scaled, and lightness is lifted toward white or pulled toward black. This mirrors "
                "Lightroom's Color Mixer.",
                "wᵢ(h) = max(0, 1 − d_circ(h, hᵢ)/W) ;  Δh = 30°·Σwᵢhᵢ ;  S′ = S(1+Σwᵢsᵢ) ;  L′ = L + 0.35·Σwᵢlᵢ·(1−L or L)",
                [P("hsl_width", "Band width W", 15, 60, 40, 1, "°")],
            ),
            "hsv": _opt(
                "HSV bands",
                "Same band weights, but saturation and value are adjusted in HSV space.",
                "The same triangular band weights act on HSV instead of HSL. Hue shifts are identical; "
                "saturation scales linearly and lightness becomes value (V), giving brighter, more punchy "
                "colour moves that can clip at high values.",
                "S′ = S(1+Σwᵢsᵢ) ;  V′ = V(1 + 0.5·Σwᵢlᵢ) ;  h′ = h + 30°·Σwᵢhᵢ",
                [P("hsl_width", "Band width W", 15, 60, 40, 1, "°")],
            ),
            "oklch": _opt(
                "OKLCH bands",
                "Band weights come from RGB hue, adjustments happen in perceptual OKLCH space.",
                "Bands are chosen with the same hue-angle weights, but hue rotations, chroma scaling and "
                "lightness changes are performed in OKLCH. Because OKLCH is perceptually uniform, lifting "
                "yellow and blue by the same amount produces a similar visual change.",
                "L, C, h = OKLCH(C) ;  h′ = h + 30°·Σwᵢhᵢ ;  C′ = C(1+Σwᵢsᵢ) ;  L′ = L(1 + 0.3·Σwᵢlᵢ)",
                [P("hsl_width", "Band width W", 15, 60, 40, 1, "°")],
            ),
        },
    },
    # ---------------------------------------------------------------- color grading
    "grading": {
        "label": "Colour grading engine",
        "options": {
            "lumamask": _opt(
                "Luminance-masked tint",
                "Adds tint chromaticity weighted by smooth shadow/midtone/highlight masks; preserves brightness.",
                "Each zone (Shadows, Midtones, Highlights, Global) has its own wheel. The wheel gives a hue "
                "and saturation; the tint is formed as a zero-luminance chroma vector so adding it changes "
                "colour without changing brightness. Zone weights come from powers of luminance, shaped by "
                "Blending, and Balance slides the split toward shadows or highlights.",
                "w_s=(1−y)^k, w_m=4y(1−y), w_h=y^k ;  C′ = C + s·w(y)·(hue2rgb(h) − Y_tint)",
                [P("grade_strength", "Tint strength", 0, 200, 100, 1, "%")],
            ),
            "overlay": _opt(
                "Overlay blend",
                "Blends zone-weighted tint colours with an overlay (soft-light) formula.",
                "For each zone the tint colour is blended into the image using the overlay formula, which "
                "preserves contrast and lets shadows/highlights interact with the tint. Zone masks are the "
                "same as the luminance-masked mode. Good for bold, editorial colour washes.",
                "overlay(b,t) = b<0.5 ? 2bt : 1 − 2(1−b)(1−t) ;  C′ = lerp(C, overlay(C,t), s·w(y))",
                [P("grade_strength", "Tint strength", 0, 200, 100, 1, "%")],
            ),
        },
    },
}


# ---------------------------------------------------------------------------
# UI sections
# ---------------------------------------------------------------------------

SECTIONS = [
    {
        "id": "light",
        "title": "Light",
        "icon": "sun",
        "open": True,
        "subgroups": [
            {
                "title": "White Balance",
                "features": [
                    {
                        "id": "wb",
                        "label": "White Balance",
                        "rows": [
                            row("temp", "Temperature", 2000, 12000, 5500, 25, "k", mid=5500),
                            row("tint", "Tint", -150, 150, 0, 1, "signed", mid=0),
                        ],
                    }
                ],
            },
            {
                "title": "Tone",
                "features": [
                    {
                        "id": "exposure",
                        "label": "Exposure",
                        "key": "exposure",
                        "min": -5,
                        "max": 5,
                        "step": 0.05,
                        "default": 0.0,
                        "fmt": "ev",
                        "mid": 0,
                    },
                    tone("contrast", "Contrast"),
                    tone("highlights", "Highlights"),
                    tone("shadows", "Shadows"),
                    tone("whites", "Whites"),
                    tone("blacks", "Blacks"),
                ],
            },
            {
                "title": "Presence",
                "features": [
                    tone("texture", "Texture"),
                    tone("clarity", "Clarity"),
                    tone("dehaze", "Dehaze"),
                    tone("vibrance", "Vibrance"),
                    tone("saturation", "Saturation"),
                ],
            },
        ],
    },
    {"id": "color", "title": "Colour", "icon": "palette", "open": False, "special": "color"},
    {"id": "curve", "title": "Tone Curve", "icon": "curve", "open": False, "special": "curve"},
    {
        "id": "detail",
        "title": "Detail",
        "icon": "aperture",
        "open": False,
        "subgroups": [
            {
                "title": "Sharpening",
                "features": [
                    {
                        "id": "sharpen",
                        "label": "Sharpening",
                        "rows": [
                            row("sharpen_amt", "Amount", 0, 150, 40, 1, "int", mid=None),
                            row("sharpen_radius", "Radius", 0.3, 5.0, 1.0, 0.1, "px", mid=None),
                            row("sharpen_detail", "Detail", 0, 100, 25, 1, "int", mid=None),
                            row("sharpen_masking", "Masking", 0, 100, 0, 1, "int", mid=None),
                        ],
                    }
                ],
            },
            {
                "title": "Noise Reduction",
                "features": [
                    {
                        "id": "nr",
                        "label": "Noise Reduction",
                        "rows": [
                            row("nr_lum", "Luminance", 0, 100, 0, 1, "int", mid=None),
                            row("nr_color", "Colour", 0, 100, 25, 1, "int", mid=None),
                            row("nr_detail", "Detail", 0, 100, 50, 1, "int", mid=None),
                            row("nr_contrast", "Contrast", 0, 100, 0, 1, "int", mid=None),
                        ],
                    }
                ],
            },
        ],
    },
    {
        "id": "effects",
        "title": "Effects",
        "icon": "sparkle",
        "open": False,
        "subgroups": [
            {
                "title": "Grain",
                "features": [
                    {
                        "id": "grain",
                        "label": "Grain",
                        "rows": [
                            row("grain_amt", "Amount", 0, 100, 0, 1, "int", mid=None),
                            row("grain_size", "Size", 1, 100, 25, 1, "int", mid=None),
                            row("grain_rough", "Roughness", 0, 100, 50, 1, "int", mid=None),
                        ],
                    }
                ],
            },
            {
                "title": "Vignette",
                "features": [
                    {
                        "id": "vignette",
                        "label": "Vignette",
                        "rows": [
                            tone("vignette_amt", "Amount"),
                            row("vignette_mid", "Midpoint", 0, 100, 50, 1, "int", mid=None),
                            row("vignette_feather", "Feather", 0, 100, 50, 1, "int", mid=None),
                        ],
                    }
                ],
            },
        ],
    },
    {
        "id": "lens",
        "title": "Lens & Geometry",
        "icon": "crop",
        "open": False,
        "subgroups": [
            {
                "title": "Distortion",
                "features": [
                    {
                        "id": "distortion",
                        "label": "Distortion",
                        "rows": [
                            tone("distort_amt", "Amount"),
                            row("distort_scale", "Scale", 50, 150, 100, 1, "int", mid=None),
                        ],
                    }
                ],
            }
        ],
        "special_bottom": "crop",
    },
]


# ---------------------------------------------------------------------------
# colour mixer bands / grading zones
# ---------------------------------------------------------------------------

HSL_BANDS = [
    {"id": "red", "name": "Red", "center": 0.0, "color": "#e4574f"},
    {"id": "orange", "name": "Orange", "center": 30.0, "color": "#f08a3e"},
    {"id": "yellow", "name": "Yellow", "center": 60.0, "color": "#e9c84a"},
    {"id": "green", "name": "Green", "center": 120.0, "color": "#63b96a"},
    {"id": "aqua", "name": "Aqua", "center": 180.0, "color": "#4bb8c4"},
    {"id": "blue", "name": "Blue", "center": 240.0, "color": "#5a86e0"},
    {"id": "purple", "name": "Purple", "center": 270.0, "color": "#9270d8"},
    {"id": "magenta", "name": "Magenta", "center": 300.0, "color": "#d56ab2"},
]

GRADE_ZONES = [
    {"id": "sh", "name": "Shadows", "short": "S", "hue": "grade_sh_h", "sat": "grade_sh_s", "lum": "grade_sh_l"},
    {"id": "mid", "name": "Midtones", "short": "M", "hue": "grade_mid_h", "sat": "grade_mid_s", "lum": "grade_mid_l"},
    {"id": "hi", "name": "Highlights", "short": "H", "hue": "grade_hi_h", "sat": "grade_hi_s", "lum": "grade_hi_l"},
    {"id": "gl", "name": "Global", "short": "G", "hue": "grade_gl_h", "sat": "grade_gl_s", "lum": "grade_gl_l"},
]

CURVE_CHANNELS = [
    {"id": "rgb", "name": "RGB", "key": "curve_rgb", "color": "#b57edc"},
    {"id": "r", "name": "Red", "key": "curve_r", "color": "#ff6b6b"},
    {"id": "g", "name": "Green", "key": "curve_g", "color": "#6fdc8c"},
    {"id": "b", "name": "Blue", "key": "curve_b", "color": "#6aa8ff"},
]

CROP_ASPECTS = [
    ("Free", None),
    ("Original", "original"),
    ("1 : 1", 1.0),
    ("4 : 5", 0.8),
    ("5 : 4", 1.25),
    ("2 : 3", 2 / 3),
    ("3 : 2", 1.5),
    ("4 : 3", 4 / 3),
    ("3 : 4", 0.75),
    ("16 : 9", 16 / 9),
    ("9 : 16", 9 / 16),
]

def aspect_value(label):
    """Return the pixel aspect ratio for a crop-aspect label, the string
    'original', or None for a free crop."""
    if label in (None, "", "Free", "free"):
        return None
    if label == "original":
        return "original"
    for name, val in CROP_ASPECTS:
        if name == label and isinstance(val, (int, float)):
            return float(val)
    try:
        return float(label)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# default settings
# ---------------------------------------------------------------------------

DEFAULT_SETTINGS = {
    # white balance
    "temp": 5500.0,
    "tint": 0.0,
    "wb_alg": "bradford",
    # tone
    "exposure": 0.0,
    "exposure_alg": "linear",
    "contrast": 0.0,
    "contrast_alg": "pivot",
    "highlights": 0.0,
    "highlights_alg": "luminance",
    "shadows": 0.0,
    "shadows_alg": "luminance",
    "whites": 0.0,
    "whites_alg": "whitepoint",
    "blacks": 0.0,
    "blacks_alg": "blackpoint",
    # presence
    "texture": 0.0,
    "texture_alg": "usm",
    "clarity": 0.0,
    "clarity_alg": "usm",
    "dehaze": 0.0,
    "dehaze_alg": "dcp",
    "vibrance": 0.0,
    "vibrance_alg": "adaptive",
    "saturation": 0.0,
    "saturation_alg": "luma",
    # colour mixer
    "hsl_alg": "hsl",
    # grading
    "grade_alg": "lumamask",
    "grade_blending": 50.0,
    "grade_balance": 0.0,
    "grade_sh_h": 210.0,
    "grade_sh_s": 0.0,
    "grade_sh_l": 0.0,
    "grade_mid_h": 30.0,
    "grade_mid_s": 0.0,
    "grade_mid_l": 0.0,
    "grade_hi_h": 40.0,
    "grade_hi_s": 0.0,
    "grade_hi_l": 0.0,
    "grade_gl_h": 30.0,
    "grade_gl_s": 0.0,
    "grade_gl_l": 0.0,
    # curves (lists are copied on access)
    "curve_rgb": [[0.0, 0.0], [1.0, 1.0]],
    "curve_r": [[0.0, 0.0], [1.0, 1.0]],
    "curve_g": [[0.0, 0.0], [1.0, 1.0]],
    "curve_b": [[0.0, 0.0], [1.0, 1.0]],
    "curve_interp": "pchip",
    # detail
    "sharpen_amt": 40.0,
    "sharpen_radius": 1.0,
    "sharpen_detail": 25.0,
    "sharpen_masking": 0.0,
    "sharpen_alg": "usm",
    "nr_lum": 0.0,
    "nr_color": 25.0,
    "nr_detail": 50.0,
    "nr_contrast": 0.0,
    "nr_alg": "bilateral",
    # effects
    "grain_amt": 0.0,
    "grain_size": 25.0,
    "grain_rough": 50.0,
    "grain_alg": "gaussian",
    "vignette_amt": 0.0,
    "vignette_mid": 50.0,
    "vignette_feather": 50.0,
    "vignette_alg": "smoothstep",
    # lens / geometry
    "distort_amt": 0.0,
    "distort_scale": 100.0,
    "distort_alg": "brown",
    # crop / rotate
    "crop_x": 0.0,
    "crop_y": 0.0,
    "crop_w": 1.0,
    "crop_h": 1.0,
    "crop_angle": 0.0,
    "rotate": 0,
    "crop_aspect": "Free",
}

# HSL band sliders: hsl_<band>_h / _s / _l
for _b in HSL_BANDS:
    for _c in ("h", "s", "l"):
        DEFAULT_SETTINGS[f"hsl_{_b['id']}_{_c}"] = 0.0

# algorithm extras + defaults
for _fid, _group in ALGORITHMS.items():
    for _oname, _optdef in _group["options"].items():
        for _p in _optdef["params"]:
            # temp etc. use *_alg; some features use explicit names
            DEFAULT_SETTINGS.setdefault(_p["key"], _p["default"])

# algorithm keys not named after their feature id
ALGO_KEY = {
    "wb": "wb_alg",
    "exposure": "exposure_alg",
    "contrast": "contrast_alg",
    "highlights": "highlights_alg",
    "shadows": "shadows_alg",
    "whites": "whites_alg",
    "blacks": "blacks_alg",
    "texture": "texture_alg",
    "clarity": "clarity_alg",
    "dehaze": "dehaze_alg",
    "vibrance": "vibrance_alg",
    "saturation": "saturation_alg",
    "sharpen": "sharpen_alg",
    "nr": "nr_alg",
    "grain": "grain_alg",
    "vignette": "vignette_alg",
    "distortion": "distort_alg",
    "curve": "curve_interp",
    "hsl": "hsl_alg",
    "grading": "grade_alg",
}

# parameter -> owning algorithm feature (for lazy lookups)
FEATURE_OF_PARAM = {}
for _fid, _group in ALGORITHMS.items():
    for _oname, _optdef in _group["options"].items():
        for _p in _optdef["params"]:
            FEATURE_OF_PARAM[_p["key"]] = _fid


def default_settings() -> dict:
    """Return a fresh deep copy of the default adjustment set."""
    return copy.deepcopy(DEFAULT_SETTINGS)


def normalize_settings(data: dict | None) -> dict:
    """Merge stored/partial settings onto defaults, validating algorithms/curves."""
    out = default_settings()
    if not data:
        return out
    for k, v in data.items():
        if k not in out:
            continue
        if k in ("curve_rgb", "curve_r", "curve_g", "curve_b"):
            if isinstance(v, list) and len(v) >= 2:
                pts = []
                for p in v:
                    if isinstance(p, (list, tuple)) and len(p) == 2:
                        pts.append([min(1.0, max(0.0, float(p[0]))), min(1.0, max(0.0, float(p[1])))])
                pts.sort(key=lambda p: p[0])
                if len(pts) >= 2:
                    out[k] = pts
        elif k in ALGO_KEY.values():
            fid = next((f for f, ak in ALGO_KEY.items() if ak == k), None)
            if fid is not None and v in ALGORITHMS[fid]["options"]:
                out[k] = v
        elif isinstance(out[k], (int, float)) and not isinstance(v, bool):
            try:
                out[k] = float(v) if isinstance(out[k], float) else int(round(float(v)))
            except (TypeError, ValueError):
                pass
        else:
            out[k] = v
    _clamp_settings(out)
    return out


def _clamp_settings(s: dict) -> None:
    bounds = {}
    for sec in SECTIONS:
        for sg in sec.get("subgroups", []):
            for feat in sg["features"]:
                rows = feat.get("rows") or [feat]
                for r in rows:
                    bounds[r["key"]] = (r["min"], r["max"])
    for fid, group in ALGORITHMS.items():
        for o in group["options"].values():
            for p in o["params"]:
                bounds[p["key"]] = (p["min"], p["max"])
    for k, (lo, hi) in bounds.items():
        if k in s and isinstance(s[k], (int, float)):
            s[k] = max(lo, min(hi, float(s[k])))
    for b in HSL_BANDS:
        for c in ("h", "s", "l"):
            k = f"hsl_{b['id']}_{c}"
            s[k] = max(-100.0, min(100.0, float(s.get(k, 0.0))))
    s["rotate"] = int(s.get("rotate", 0)) % 360
    if s["rotate"] % 90:
        s["rotate"] = 0


def is_identity(s: dict) -> bool:
    """True when settings make no visible change (used for the Edited badge)."""
    d = default_settings()
    for k, v in s.items():
        if k in ("sharpen_amt", "sharpen_radius", "sharpen_detail", "sharpen_masking",
                 "nr_color", "nr_detail", "crop_x", "crop_y", "crop_w", "crop_h"):
            continue  # sharpening/NR defaults are non-zero but visually neutral-ish at these values
        if k in ("curve_rgb", "curve_r", "curve_g", "curve_b"):
            if v != [[0.0, 0.0], [1.0, 1.0]]:
                return False
        elif k in ("crop_aspect",):
            continue
        elif k.startswith("grade_") and k.endswith("_h"):
            continue  # hue is irrelevant while saturation is 0
        elif isinstance(v, float) and isinstance(d.get(k), (int, float)):
            if abs(v - d[k]) > 1e-6:
                return False
        elif v != d.get(k):
            return False
    # These keys are skipped in the loop because their defaults are non-neutral
    # (or geometry-related), so compare them explicitly against the defaults.
    for k in ("sharpen_amt", "sharpen_radius", "sharpen_detail", "sharpen_masking",
              "nr_lum", "nr_color", "nr_detail", "nr_contrast",
              "crop_x", "crop_y", "crop_w", "crop_h"):
        if abs(float(s.get(k, d[k])) - float(d[k])) > 1e-6:
            return False
    return True


def fmt_value(key: str, value, fmt: str | None = None) -> str:
    """Human-friendly value formatting for badges."""
    if fmt is None:
        if key == "temp":
            fmt = "k"
        elif key in ("exposure",):
            fmt = "ev"
        elif key == "tint":
            fmt = "signed"
        elif key.endswith("_radius") or key in ("exposure_white", "contrast_pivot", "contrast_gain",
                                                "texture_threshold", "dehaze_omega", "dehaze_t0",
                                                "curve_tension", "distort_k2", "sharpen_coring",
                                                "sharpen_dog_ratio", "wb_strength"):
            fmt = "float"
        elif key.startswith("grade_") and key.endswith("_h"):
            fmt = "deg"
        else:
            fmt = "int"
    v = float(value)
    if fmt == "k":
        return f"{int(round(v))} K"
    if fmt == "ev":
        return f"{v:+.2f} EV".replace("-", "−")
    if fmt == "deg":
        return f"{int(round(v))}°"
    if fmt == "px":
        return f"{v:.1f} px" if abs(v - round(v)) > 1e-6 else f"{int(round(v))} px"
    if fmt == "float":
        s = f"{v:.2f}".rstrip("0").rstrip(".")
        if s in ("-0", ""):
            s = "0"
        return s.replace("-", "−")
    if fmt == "angle":
        s = f"{v:.1f}°"
        return s.replace("-", "−")
    if fmt == "signed":
        iv = int(round(v))
        return ("+0" if iv == 0 else f"{iv:+d}").replace("-", "−")
    return f"{int(round(v))}".replace("-", "−")


def slider_base(s: dict, key: str) -> float:
    """Value a slider should return to on double-click / reset."""
    d = DEFAULT_SETTINGS.get(key, 0)
    return float(d) if isinstance(d, (int, float)) else 0.0
