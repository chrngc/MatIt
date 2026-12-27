"""GLSL sources for the MatIt GPU pipeline (OpenGL 3.3 core, works on Mesa
Intel and AMD drivers).  Every pass is a full-screen triangle; the number of
rendered pixels equals the working image size (preview or export)."""

VERSION = "#version 330 core\n"

VERT = VERSION + """
out vec2 v_uv;
void main() {
    // Full-screen triangle: positions (-1,-1), (3,-1), (-1,3).
    vec2 pos = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    v_uv = pos;                       // (0,0) is image top-left in our convention
    gl_Position = vec4(pos * 2.0 - 1.0, 0.0, 1.0);
}
"""

COMMON = """
const vec3 LUMA = vec3(0.2126, 0.7152, 0.0722);
float luma(vec3 c) { return dot(c, LUMA); }

vec3 srgb_encode(vec3 c) {
    c = clamp(c, 0.0, 1.0);
    return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c));
}
vec3 srgb_decode(vec3 c) {
    c = clamp(c, 0.0, 1.0);
    return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(vec3(0.04045), c));
}

vec3 rgb2hsv(vec3 c) {
    vec4 K = vec4(0.0, -1.0 / 3.0, 2.0 / 3.0, -1.0);
    vec4 p = mix(vec4(c.bg, K.wz), vec4(c.gb, K.xy), step(c.b, c.g));
    vec4 q = mix(vec4(p.xyw, c.r), vec4(c.r, p.yzx), step(p.x, c.r));
    float d = q.x - min(q.w, q.y);
    float e = 1.0e-10;
    return vec3(abs(q.z + (q.w - q.y) / (6.0 * d + e)), d / (q.x + e), q.x);
}
vec3 hsv2rgb(vec3 c) {
    vec4 K = vec4(1.0, 2.0 / 3.0, 1.0 / 3.0, 3.0);
    vec3 p = abs(fract(c.xxx + K.xyz) * 6.0 - K.www);
    return c.z * mix(K.xxx, clamp(p - K.xxx, 0.0, 1.0), c.y);
}
float hue2rgb_f(float p, float q, float t) {
    if (t < 0.0) t += 1.0;
    if (t > 1.0) t -= 1.0;
    if (t < 1.0 / 6.0) return p + (q - p) * 6.0 * t;
    if (t < 0.5) return q;
    if (t < 2.0 / 3.0) return p + (q - p) * (2.0 / 3.0 - t) * 6.0;
    return p;
}
vec3 rgb2hsl(vec3 c) {
    float mx = max(c.r, max(c.g, c.b));
    float mn = min(c.r, min(c.g, c.b));
    float l = (mx + mn) * 0.5;
    float d = mx - mn;
    float h = 0.0, s = 0.0;
    if (d > 1e-6) {
        s = l > 0.5 ? d / max(2.0 - mx - mn, 1e-5) : d / max(mx + mn, 1e-5);
        if (mx == c.r) h = (c.g - c.b) / d + (c.g < c.b ? 6.0 : 0.0);
        else if (mx == c.g) h = (c.b - c.r) / d + 2.0;
        else h = (c.r - c.g) / d + 4.0;
        h /= 6.0;
    }
    return vec3(h, s, l);
}
vec3 hsl2rgb(vec3 c) {
    float h = c.x, s = clamp(c.y, 0.0, 1.0), l = clamp(c.z, 0.0, 1.0);
    if (s < 1e-6) return vec3(l);
    float q = l < 0.5 ? l * (1.0 + s) : l + s - l * s;
    float p = 2.0 * l - q;
    return vec3(hue2rgb_f(p, q, h + 1.0 / 3.0), hue2rgb_f(p, q, h), hue2rgb_f(p, q, h - 1.0 / 3.0));
}

// ---- OKLab (Ottosson 2020) ----
vec3 lin2oklab(vec3 c) {
    float l = 0.4122214708 * c.r + 0.5363325363 * c.g + 0.0514459929 * c.b;
    float m = 0.2119034982 * c.r + 0.6806995451 * c.g + 0.1073969566 * c.b;
    float s = 0.0883024619 * c.r + 0.2817188376 * c.g + 0.6299787005 * c.b;
    l = pow(max(l, 0.0), 1.0 / 3.0);
    m = pow(max(m, 0.0), 1.0 / 3.0);
    s = pow(max(s, 0.0), 1.0 / 3.0);
    return vec3(
        0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
        1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
        0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s);
}
vec3 oklab2lin(vec3 c) {
    float l_ = c.x + 0.3963377774 * c.y + 0.2158037573 * c.z;
    float m_ = c.x - 0.1055613458 * c.y - 0.0638541728 * c.z;
    float s_ = c.x - 0.0894841775 * c.y - 1.2914855480 * c.z;
    float l = l_ * l_ * l_, m = m_ * m_ * m_, s = s_ * s_ * s_;
    return vec3(
        +4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
        -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
        -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s);
}

// Low-pass approximation using the mip chain of a texture + a 13-tap Gaussian.
// radius is expressed in source pixels.  Used for clarity/texture/sharpen/NR.
vec3 blur13(sampler2D tex, vec2 uv, float radius) {
    vec2 ts = vec2(textureSize(tex, 0));
    float lod = max(0.0, log2(max(radius, 0.75)) - 0.6);
    float sc = exp2(lod);
    vec2 px = vec2(sc) / ts;
    float k = max(radius / sc, 0.6);
    vec2 o = px * k;
    vec3 c = textureLod(tex, uv, lod).rgb * 0.20;
    c += (textureLod(tex, uv + vec2(o.x, 0.0), lod).rgb + textureLod(tex, uv - vec2(o.x, 0.0), lod).rgb
        + textureLod(tex, uv + vec2(0.0, o.y), lod).rgb + textureLod(tex, uv - vec2(0.0, o.y), lod).rgb) * 0.125;
    vec2 d = o * 0.75;
    c += (textureLod(tex, uv + vec2(d.x, d.y), lod).rgb + textureLod(tex, uv + vec2(-d.x, d.y), lod).rgb
        + textureLod(tex, uv + vec2(d.x, -d.y), lod).rgb + textureLod(tex, uv + vec2(-d.x, -d.y), lod).rgb) * 0.0625;
    vec2 e = o * 1.9;
    c += (textureLod(tex, uv + vec2(e.x, 0.0), lod).rgb + textureLod(tex, uv - vec2(e.x, 0.0), lod).rgb
        + textureLod(tex, uv + vec2(0.0, e.y), lod).rgb + textureLod(tex, uv - vec2(0.0, e.y), lod).rgb) * 0.03125;
    return c / 1.125;
}
"""

# ------------------------------------------------------------------ geometry
GEOM_FRAG = VERSION + """
in vec2 v_uv;
out vec4 out_color;
uniform sampler2D u_src;
uniform float u_aspect;      // rotated source width / height
uniform int u_rot;           // 0,1,2,3 quarter turns clockwise
uniform vec4 u_crop;         // x,y,w,h in rotated-normalised coords (top-left origin)
uniform float u_angle;       // straighten angle, degrees
uniform float u_distort;     // -100..100
uniform float u_distort_scale; // 0.5..1.5
uniform float u_k2;
uniform int u_distort_alg;   // 0 brown, 1 division

void main() {
    float A = max(u_aspect, 1e-4);
    vec2 cs = u_crop.zw;
    if (cs.x <= 1e-5 || cs.y <= 1e-5) { cs = vec2(1.0); }
    vec2 center = u_crop.xy + cs * 0.5;
    vec2 d = (v_uv - 0.5) * cs;
    d.x *= A;                                       // isotropic, height units

    float ang = radians(u_angle);
    float ca = cos(ang), sa = sin(ang);
    vec2 q = vec2(ca * d.x - sa * d.y, sa * d.x + ca * d.y);

    float halfDiag = 0.5 * length(vec2(cs.x * A, cs.y));
    vec2 n = q / max(halfDiag, 1e-5);
    float r2 = dot(n, n);
    if (u_distort_alg == 0) {
        q *= 1.0 + u_distort * 0.003 * r2 + u_k2 * r2 * r2;
    } else {
        q *= 1.0 / (1.0 + u_distort * 0.006 * r2);
    }
    // Auto-cover: zoom just enough that straightening never reveals empty
    // corners.  The rotated crop's bounding box must fit inside the crop.
    float hw = max(cs.x * A * 0.5, 1e-5);
    float hh = max(cs.y * 0.5, 1e-5);
    float absa = abs(ang);
    float auto_scale = max((hw * cos(absa) + hh * sin(absa)) / hw,
                           (hw * sin(absa) + hh * cos(absa)) / hh);
    q /= max(max(u_distort_scale, 0.05) * max(auto_scale, 1.0), 0.05);

    vec2 src = vec2(center.x + q.x / A, center.y + q.y);
    vec2 uv;
    if (u_rot == 0) uv = src;
    else if (u_rot == 1) uv = vec2(src.y, 1.0 - src.x);
    else if (u_rot == 2) uv = vec2(1.0 - src.x, 1.0 - src.y);
    else uv = vec2(1.0 - src.y, src.x);

    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) {
        out_color = vec4(0.0, 0.0, 0.0, 1.0);
    } else {
        out_color = vec4(texture(u_src, uv).rgb, 1.0);
    }
}
"""

# ------------------------------------------------------------------ linear stage
LINEAR_FRAG = VERSION + COMMON + """
in vec2 v_uv;
out vec4 out_color;
uniform sampler2D u_geom;
uniform mat3 u_wb;
uniform float u_ev;
uniform int u_exp_alg;        // 0 linear, 1 filmic, 2 reinhard, 3 gamma
uniform float u_filmic_mix;
uniform float u_white;

void main() {
    vec3 c = max(texture(u_geom, v_uv).rgb, 0.0);
    c = max(u_wb * c, 0.0);
    vec3 x = c * exp2(u_ev);
    if (u_exp_alg == 1) {
        vec3 f = (x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14);
        f = clamp(f, 0.0, 1.0);
        x = mix(clamp(x, 0.0, 1.0), f, u_filmic_mix);
    } else if (u_exp_alg == 2) {
        float w2 = max(u_white * u_white, 1e-4);
        x = clamp(x * (1.0 + x / w2) / (1.0 + x), 0.0, 1.0);
    } else if (u_exp_alg == 3) {
        vec3 y = srgb_encode(clamp(x, 0.0, 1.0));
        y = pow(y, vec3(exp2(-0.5 * u_ev)));
        x = srgb_decode(y);
    }
    out_color = vec4(srgb_encode(x), 1.0);
}
"""

# ------------------------------------------------------------------ noise reduction
NR_BILAT_FRAG = VERSION + COMMON + """
in vec2 v_uv;
out vec4 out_color;
uniform sampler2D u_tex;
uniform vec2 u_dir;          // one texel along the filtering axis
uniform float u_radius;      // pixels
uniform float u_lum;
uniform float u_color;
uniform float u_detail;
uniform float u_contrast;
uniform int u_final_pass;

vec3 to_ycc(vec3 c) { float y = luma(c); return vec3(y, c.b - y, c.r - y); }
vec3 from_ycc(vec3 c) {
    float r = c.x + c.z;
    float b = c.x + c.y;
    float g = (c.x - 0.2126 * r - 0.0722 * b) / 0.7152;
    return clamp(vec3(r, g, b), 0.0, 1.0);
}

void main() {
    vec3 c0 = to_ycc(texture(u_tex, v_uv).rgb);
    int R = int(clamp(floor(u_radius + 0.5), 1.0, 12.0));
    float sig_s = max(u_radius * 0.55, 0.7);
    float sig_l = mix(0.018, 0.24, u_lum);
    float sig_c = mix(0.018, 0.34, u_color);
    float inv_2sl2 = 1.0 / (2.0 * sig_l * sig_l);
    float inv_2sc2 = 1.0 / (2.0 * sig_c * sig_c);
    float sumY = 0.0, wY = 0.0, sumCb = 0.0, sumCr = 0.0, wC = 0.0;
    for (int i = -R; i <= R; i++) {
        float fi = float(i);
        vec3 s = to_ycc(texture(u_tex, v_uv + u_dir * fi).rgb);
        float ws = exp(-(fi * fi) / (2.0 * sig_s * sig_s));
        float dY = s.x - c0.x;
        float wy = ws * exp(-(dY * dY) * inv_2sl2);
        float dC = (s.y - c0.y) * (s.y - c0.y) + (s.z - c0.z) * (s.z - c0.z);
        float wc = ws * exp(-dC * inv_2sc2);
        sumY += wy * s.x; wY += wy;
        sumCb += wc * s.y; sumCr += wc * s.z; wC += wc;
    }
    float yf = sumY / max(wY, 1e-8);
    vec3 cf = vec3(0.0, sumCb / max(wC, 1e-8), sumCr / max(wC, 1e-8));
    float y = mix(c0.x, yf, clamp(u_lum, 0.0, 1.0) * 0.95);
    float cb = mix(c0.y, cf.y, clamp(u_color, 0.0, 1.0) * 0.95);
    float cr = mix(c0.z, cf.z, clamp(u_color, 0.0, 1.0) * 0.95);
    if (u_final_pass == 1) {
        y = mix(y, c0.x, clamp(u_detail, 0.0, 1.0) * 0.45);
        y = clamp((y - 0.5) * (1.0 + 0.6 * u_contrast) + 0.5, 0.0, 1.0);
    }
    out_color = vec4(from_ycc(vec3(y, cb, cr)), 1.0);
}
"""

NR_OTHER_FRAG = VERSION + COMMON + """
in vec2 v_uv;
out vec4 out_color;
uniform sampler2D u_tex;
uniform int u_mode;          // 0 gaussian, 1 median
uniform float u_radius;
uniform float u_lum;
uniform float u_color;
uniform float u_detail;
uniform float u_contrast;

vec3 to_ycc(vec3 c) { float y = luma(c); return vec3(y, c.b - y, c.r - y); }
vec3 from_ycc(vec3 c) {
    float r = c.x + c.z;
    float b = c.x + c.y;
    float g = (c.x - 0.2126 * r - 0.0722 * b) / 0.7152;
    return clamp(vec3(r, g, b), 0.0, 1.0);
}
float median9(float a[9]) {
    // sorting network for 9 elements
    #define CS(i,j) if (a[i] > a[j]) { float t = a[i]; a[i] = a[j]; a[j] = t; }
    CS(0,1) CS(2,3) CS(4,5) CS(6,7) CS(0,2) CS(1,3) CS(4,6) CS(5,7)
    CS(4,8) CS(0,4) CS(2,6) CS(1,5) CS(3,7) CS(2,4) CS(3,5) CS(1,4) CS(3,6) CS(1,2) CS(3,4) CS(5,6)
    #undef CS
    return a[4];
}

void main() {
    vec2 ts = vec2(textureSize(u_tex, 0));
    vec2 px = 1.0 / ts;
    vec3 c0 = to_ycc(texture(u_tex, v_uv).rgb);
    float yf = c0.x;
    vec2 cf = c0.yz;

    if (u_mode == 0) {
        vec3 low = blur13(u_tex, v_uv, u_radius);
        vec3 cl = to_ycc(low);
        yf = cl.x;
        cf = cl.yz;
    } else {
        float a[9];
        int k = 0;
        for (int dy = -1; dy <= 1; dy++) {
            for (int dx = -1; dx <= 1; dx++) {
                a[k++] = luma(texture(u_tex, v_uv + vec2(float(dx), float(dy)) * px).rgb);
            }
        }
        yf = median9(a);
        float step_px = max(1.0, floor(u_radius + 0.5));
        vec3 acc = vec3(0.0);
        for (int dy = -1; dy <= 1; dy++) {
            for (int dx = -1; dx <= 1; dx++) {
                acc += to_ycc(texture(u_tex, v_uv + vec2(float(dx), float(dy)) * px * step_px).rgb);
            }
        }
        cf = acc.yz / 9.0;
    }
    float y = mix(c0.x, yf, clamp(u_lum, 0.0, 1.0) * 0.95);
    float cb = mix(c0.y, cf.x, clamp(u_color, 0.0, 1.0) * 0.95);
    float cr = mix(c0.z, cf.y, clamp(u_color, 0.0, 1.0) * 0.95);
    y = mix(y, c0.x, clamp(u_detail, 0.0, 1.0) * 0.45);
    y = clamp((y - 0.5) * (1.0 + 0.6 * u_contrast) + 0.5, 0.0, 1.0);
    out_color = vec4(from_ycc(vec3(y, cb, cr)), 1.0);
}
"""

DCP_H_FRAG = VERSION + """
in vec2 v_uv;
out vec4 out_color;
uniform sampler2D u_tex;
uniform vec3 u_atmo;
uniform int u_R;
void main() {
    vec2 px = 1.0 / vec2(textureSize(u_tex, 0));
    float mn = 1.0e9;
    for (int i = -u_R; i <= u_R; i++) {
        vec3 c = texture(u_tex, v_uv + vec2(float(i) * px.x, 0.0)).rgb;
        float m = min(c.r / u_atmo.r, min(c.g / u_atmo.g, c.b / u_atmo.b));
        mn = min(mn, m);
    }
    out_color = vec4(mn, mn, mn, 1.0);
}
"""

DCP_V_FRAG = VERSION + """
in vec2 v_uv;
out vec4 out_color;
uniform sampler2D u_tex;
uniform int u_R;
uniform float u_omega;
void main() {
    vec2 px = 1.0 / vec2(textureSize(u_tex, 0));
    float mn = 1.0e9;
    for (int i = -u_R; i <= u_R; i++) {
        float m = texture(u_tex, v_uv + vec2(0.0, float(i) * px.y)).r;
        mn = min(mn, m);
    }
    float t = clamp(1.0 - u_omega * mn, 0.02, 1.0);
    out_color = vec4(t, t, t, 1.0);
}
"""

# ------------------------------------------------------------------ main colour + effects
FINAL_FRAG = VERSION + COMMON + """
in vec2 v_uv;
out vec4 out_color;

uniform sampler2D u_tex;       // nr_base (display-encoded RGB, mipmapped)
uniform sampler2D u_tmap;      // transmission map (DCP), mipmapped
uniform sampler2D u_curve;     // 256x4 LUT
uniform float u_scale;         // working long edge / 1600

uniform int u_contrast_alg;
uniform float u_contrast, u_contrast_pivot, u_contrast_gain;
uniform int u_highlights_alg;
uniform float u_highlights, u_highlights_threshold;
uniform int u_shadows_alg;
uniform float u_shadows, u_shadows_threshold;
uniform int u_whites_alg;
uniform float u_whites;
uniform int u_blacks_alg;
uniform float u_blacks;

uniform int u_dehaze_alg;
uniform float u_dehaze, u_dehaze_omega, u_dehaze_t0, u_dehaze_radius;
uniform vec3 u_atmo;
uniform float u_global_dark;

uniform int u_texture_alg;
uniform float u_texture, u_texture_radius, u_texture_threshold, u_texture_mix;
uniform int u_clarity_alg;
uniform float u_clarity, u_clarity_radius;

uniform int u_vibrance_alg;
uniform float u_vibrance, u_vibrance_skin;
uniform int u_saturation_alg;
uniform float u_saturation;

uniform int u_hsl_alg, u_hsl_active;
uniform float u_hsl_width;
uniform vec3 u_hsl[8];

uniform int u_curve_active;
uniform int u_grading_alg;
uniform float u_grade_blend, u_grade_balance, u_grade_strength;
uniform vec4 u_grade[4];       // (hue deg, sat 0..1, lum -1..1, unused)

uniform int u_sharpen_alg;
uniform float u_sharpen_amt, u_sharpen_radius, u_sharpen_detail, u_sharpen_masking;
uniform float u_sharpen_coring, u_sharpen_dog_ratio;

uniform int u_grain_alg;
uniform float u_grain_amt, u_grain_size, u_grain_rough, u_grain_color;
uniform int u_vignette_alg;
uniform float u_vignette_amt, u_vignette_mid, u_vignette_feather, u_vig_angle;

// ------------------------------------------------------------------ helpers

vec3 contrast_pivot(vec3 x, float a, float p) {
    p = clamp(p, 0.05, 0.95);
    float e = 1.0 + 0.8 * clamp(a, -1.0, 1.0);
    vec3 lo = p * pow(max(x, 0.0) / p, vec3(e));
    vec3 hi = 1.0 - (1.0 - p) * pow(max(1.0 - x, 0.0) / (1.0 - p), vec3(e));
    return mix(lo, hi, step(vec3(p), x));
}
vec3 contrast_sigmoid(vec3 x, float a, float p, float gain) {
    p = clamp(p, 0.05, 0.95);
    float k = max(0.35, 2.0 + clamp(a, -1.0, 1.0) * (gain - 2.0));
    vec3 S = 1.0 / (1.0 + exp(-k * (x - p)));
    float S0 = 1.0 / (1.0 + exp(k * p));
    float S1 = 1.0 / (1.0 + exp(-k * (1.0 - p)));
    return (S - S0) / max(S1 - S0, 1e-5);
}

vec3 apply_vibrance(vec3 c, float amt, int alg, float skinprot) {
    if (abs(amt) < 1e-4) return c;
    vec3 hsv = rgb2hsv(c);
    float hdeg = hsv.x * 360.0;
    float skin = smoothstep(8.0, 22.0, hdeg) * (1.0 - smoothstep(48.0, 62.0, hdeg));
    float skinw = 1.0 - 0.7 * skinprot * skin;
    if (alg == 0) {
        float k = amt * (1.0 - hsv.y) * skinw;
        float Y = luma(c);
        return clamp(Y + (1.0 + 1.4 * k) * (c - Y), 0.0, 1.0);
    } else if (alg == 1) {
        float s = amt > 0.0 ? hsv.y + 0.6 * amt * (1.0 - hsv.y) : hsv.y * (1.0 + 0.6 * amt);
        return clamp(hsv2rgb(vec3(hsv.x, clamp(s, 0.0, 1.0), hsv.z)), 0.0, 1.0);
    } else {
        float Y = luma(c);
        float cb = c.b - Y, cr = c.r - Y;
        float fac = amt > 0.0 ? 1.5 * amt * (1.0 - hsv.y) * skinw : amt * (1.0 - hsv.y) * skinw;
        float k = max(0.0, 1.0 + fac);
        float r = Y + k * cr, b = Y + k * cb;
        float g = (Y - 0.2126 * r - 0.0722 * b) / 0.7152;
        return clamp(vec3(r, g, b), 0.0, 1.0);
    }
}

vec3 apply_saturation(vec3 c, float amt, int alg) {
    if (abs(amt) < 1e-4) return c;
    if (alg == 0) {
        float Y = luma(c);
        return clamp(Y + (1.0 + amt) * (c - Y), 0.0, 1.0);
    } else if (alg == 1) {
        vec3 hsl = rgb2hsl(c);
        hsl.y = clamp(hsl.y * (1.0 + amt), 0.0, 1.0);
        return clamp(hsl2rgb(hsl), 0.0, 1.0);
    } else {
        vec3 lin = srgb_decode(c);
        vec3 lab = lin2oklab(lin);
        lab.yz *= (1.0 + amt);
        return clamp(srgb_encode(oklab2lin(lab)), 0.0, 1.0);
    }
}

const float BAND_CENTERS[8] = float[8](0.0, 30.0, 60.0, 120.0, 180.0, 240.0, 270.0, 300.0);

void band_weights(float hdeg, float width, out float w[8], out float sumw) {
    sumw = 0.0;
    for (int i = 0; i < 8; i++) {
        float d = abs(mod(hdeg - BAND_CENTERS[i] + 540.0, 360.0) - 180.0);
        w[i] = max(0.0, 1.0 - d / max(width, 1.0));
        sumw += w[i];
    }
}

vec3 apply_hsl(vec3 c, int alg, float width) {
    vec3 hsv = rgb2hsv(c);
    float w[8]; float sumw;
    band_weights(hsv.x * 360.0, width, w, sumw);
    if (sumw < 1e-5) {
        // fall back to nearest band
        float best = 1e9; int bi = 0;
        for (int i = 0; i < 8; i++) {
            float d = abs(mod(hsv.x * 360.0 - BAND_CENTERS[i] + 540.0, 360.0) - 180.0);
            if (d < best) { best = d; bi = i; }
        }
        for (int i = 0; i < 8; i++) w[i] = (i == bi) ? 1.0 : 0.0;
        sumw = 1.0;
    }
    vec3 adj = vec3(0.0);
    for (int i = 0; i < 8; i++) adj += w[i] * u_hsl[i];
    adj /= sumw;                       // (hue, sat, lum), each -1..1

    if (alg == 0) {
        vec3 hsl = rgb2hsl(c);
        hsl.x = fract(hsl.x + adj.x / 12.0);          // 30° at +100
        hsl.y = clamp(hsl.y * (1.0 + adj.y), 0.0, 1.0);
        float dl = adj.z;
        hsl.z = clamp(hsl.z + (dl > 0.0 ? 0.35 * dl * (1.0 - hsl.z) : 0.35 * dl * hsl.z), 0.0, 1.0);
        return clamp(hsl2rgb(hsl), 0.0, 1.0);
    } else if (alg == 1) {
        hsv.x = fract(hsv.x + adj.x / 12.0);
        hsv.y = clamp(hsv.y * (1.0 + adj.y), 0.0, 1.0);
        hsv.z = clamp(hsv.z * (1.0 + 0.5 * adj.z), 0.0, 1.0);
        return clamp(hsv2rgb(hsv), 0.0, 1.0);
    } else {
        vec3 lin = srgb_decode(c);
        vec3 lab = lin2oklab(lin);
        float C = length(lab.yz);
        float h = atan(lab.z, lab.y);
        h += radians(30.0 * adj.x);
        C *= (1.0 + adj.y);
        float L = lab.x * (1.0 + 0.3 * adj.z);
        lab = vec3(max(L, 0.0), C * cos(h), C * sin(h));
        return clamp(srgb_encode(oklab2lin(lab)), 0.0, 1.0);
    }
}

vec3 apply_curves(vec3 c) {
    // rows: 0 red, 1 green, 2 blue, 3 master
    float m = texture(u_curve, vec2(clamp(c.r, 0.0, 1.0), 0.875)).r;
    float mr = texture(u_curve, vec2(clamp(c.r, 0.0, 1.0), 0.125)).r;
    float mg = texture(u_curve, vec2(clamp(c.g, 0.0, 1.0), 0.375)).r;
    float mb = texture(u_curve, vec2(clamp(c.b, 0.0, 1.0), 0.625)).r;
    return vec3(clamp(texture(u_curve, vec2(m, 0.125)).r, 0.0, 1.0),
                clamp(texture(u_curve, vec2(texture(u_curve, vec2(clamp(c.g, 0.0, 1.0), 0.875)).r, 0.375)).r, 0.0, 1.0),
                clamp(texture(u_curve, vec2(texture(u_curve, vec2(clamp(c.b, 0.0, 1.0), 0.875)).r, 0.625)).r, 0.0, 1.0));
    // (mr, mg, mb are unused; master value is re-sampled above for clarity)
}

vec3 overlay_blend(vec3 b, vec3 t) {
    return mix(2.0 * b * t, 1.0 - 2.0 * (1.0 - b) * (1.0 - t), step(vec3(0.5), b));
}

// ---------------------------------------------------------------- grain noise
float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}
float vnoise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = hash21(i);
    float b = hash21(i + vec2(1.0, 0.0));
    float c = hash21(i + vec2(0.0, 1.0));
    float d = hash21(i + vec2(1.0, 1.0));
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

void main() {
    vec2 px = 1.0 / vec2(textureSize(u_tex, 0));
    vec3 base = texture(u_tex, v_uv).rgb;
    vec3 c = base;

    // ------------------------------------------------------------ contrast
    float ca = clamp(u_contrast, -1.0, 1.0);
    if (abs(ca) > 1e-4) {
        if (u_contrast_alg == 0) c = contrast_pivot(c, ca, u_contrast_pivot);
        else if (u_contrast_alg == 1) c = contrast_sigmoid(c, ca, u_contrast_pivot, u_contrast_gain);
        else c = c - 0.15 * ca * sin(6.28318530718 * c);
        c = clamp(c, 0.0, 1.0);
    }

    // ------------------------------------------------------------ tone: highlights -> shadows -> whites -> blacks
    float Y0 = luma(c);
    float Y = Y0;

    float h = clamp(u_highlights, -1.0, 1.0);
    if (abs(h) > 1e-4) {
        if (h < 0.0) {
            if (u_highlights_alg == 0) {
                float w = smoothstep(u_highlights_threshold, 1.0, Y);
                Y = Y - 0.55 * h * w * Y;
            } else if (u_highlights_alg == 1) {
                float k = -2.0 * h;
                float w = smoothstep(u_highlights_threshold, 1.0, Y);
                float yr = Y * (1.0 + k) / (1.0 + k * Y);
                Y = mix(Y, yr, w);
            } else {
                float k = 4.0 * (-h);
                float w = smoothstep(u_highlights_threshold, 1.0, Y);
                float yr = log(1.0 + k * Y) / log(1.0 + k);
                Y = mix(Y, yr, w);
            }
        } else {
            if (u_highlights_alg == 0 || u_highlights_alg == 1) {
                float w = smoothstep(u_highlights_threshold, 1.0, Y);
                Y = Y + 0.5 * h * w * (1.0 - Y);
            } else {
                float k = 4.0 * h;
                float w = smoothstep(u_highlights_threshold, 1.0, Y);
                float yr = (exp(k * Y) - 1.0) / (exp(k) - 1.0);
                Y = mix(Y, yr, w);
            }
        }
    }

    float s = clamp(u_shadows, -1.0, 1.0);
    if (abs(s) > 1e-4) {
        float w = 1.0 - smoothstep(0.0, u_shadows_threshold, Y);
        if (u_shadows_alg == 0) {
            Y = Y + 0.45 * s * w * (1.0 - Y) * sqrt(max(Y, 0.0));
        } else if (u_shadows_alg == 1) {
            float e = 1.0 - 0.6 * s * w;
            Y = pow(max(Y, 1e-5), e);
        } else {
            if (s > 0.0) Y = 1.0 - (1.0 - Y) * (1.0 - 0.5 * s * w);
            else Y = Y * (1.0 + 0.5 * s * w);
        }
    }

    float wa = clamp(u_whites, -1.0, 1.0);
    if (abs(wa) > 1e-4) {
        if (u_whites_alg == 0) {
            float w = smoothstep(0.55, 1.0, Y);
            Y = Y + 0.4 * wa * w * (wa > 0.0 ? (1.0 - Y) : Y);
        } else if (u_whites_alg == 1) {
            Y = Y * (1.0 + 0.5 * wa * smoothstep(0.5, 1.0, Y));
        } else {
            float w = smoothstep(0.3, 1.0, Y);
            float yr = clamp(Y / (1.0 - 0.4 * wa), 0.0, 1.0);
            Y = mix(Y, yr, w);
        }
    }

    float ba = clamp(u_blacks, -1.0, 1.0);
    if (abs(ba) > 1e-4) {
        if (u_blacks_alg == 0) {
            float w = (1.0 - Y) * (1.0 - Y);
            Y = clamp(Y + 0.18 * ba * w, 0.0, 1.0);
        } else if (u_blacks_alg == 1) {
            float w = 1.0 - smoothstep(0.0, 0.45, Y);
            Y = pow(max(Y, 1e-5), 1.0 - 0.6 * ba * w);
        } else {
            float b0 = -0.12 * ba;
            Y = clamp((Y - b0) / (1.0 - b0), 0.0, 1.0);
        }
    }

    if (abs(Y - Y0) > 1e-6) {
        float ratio = Y / max(Y0, 1e-4);
        c = mix(vec3(clamp(Y, 0.0, 1.0)), c * ratio, smoothstep(0.0, 0.03, Y0));
        c = clamp(c, 0.0, 1.0);
    }

    // ------------------------------------------------------------ dehaze
    float da = clamp(u_dehaze, -1.0, 1.0);
    if (abs(da) > 1e-4) {
        float t;
        if (u_dehaze_alg == 0) {
            float rpx = max(u_dehaze_radius * u_scale, 1.0);
            t = clamp(blur13(u_tmap, v_uv, rpx * 0.55).r, u_dehaze_t0, 1.0);
        } else {
            t = clamp(1.0 - u_dehaze_omega * u_global_dark, u_dehaze_t0, 1.0);
        }
        vec3 A = u_atmo;
        vec3 J = clamp((c - A) / t + A, 0.0, 1.0);
        vec3 H = clamp(c * t + A * (1.0 - t), 0.0, 1.0);
        c = da > 0.0 ? mix(c, J, da) : mix(c, H, -da);
        c = clamp(c, 0.0, 1.0);
    }

    // ------------------------------------------------------------ texture + clarity (local contrast from base)
    float ta = clamp(u_texture, -1.0, 1.0);
    float cla = clamp(u_clarity, -1.0, 1.0);
    float Yb = luma(base);
    if (abs(ta) > 1e-4) {
        vec3 low = blur13(u_tex, v_uv, max(u_texture_radius, 0.3) * u_scale);
        vec3 D = base - low;
        if (u_texture_alg == 1) {
            D = sign(D) * max(abs(D) - u_texture_threshold, 0.0);
            D *= 0.35 + 0.65 * (1.0 - smoothstep(0.6, 1.0, Yb));
        } else if (u_texture_alg == 2) {
            float r2 = min(max(u_texture_radius * 4.0, 1.0), 24.0) * u_scale;
            vec3 low2 = blur13(u_tex, v_uv, r2);
            D = mix(D, base - low2, clamp(u_texture_mix, 0.0, 1.0));
        }
        c += ta * D;
    }
    if (abs(cla) > 1e-4) {
        vec3 low = blur13(u_tex, v_uv, max(u_clarity_radius, 1.0) * u_scale);
        vec3 D = base - low;
        if (u_clarity_alg == 1) {
            float w = 1.0 - (2.0 * Yb - 1.0) * (2.0 * Yb - 1.0);
            c += cla * 1.35 * w * D;
        } else if (u_clarity_alg == 2) {
            vec3 low2 = blur13(u_tex, v_uv, u_clarity_radius * 4.0 * u_scale);
            D = 0.5 * D + 0.5 * (base - low2);
            c += cla * 1.35 * D;
        } else {
            c += cla * 1.35 * D;
        }
    }
    c = clamp(c, 0.0, 1.0);

    // ------------------------------------------------------------ vibrance + saturation
    c = apply_vibrance(c, clamp(u_vibrance, -1.0, 1.0), u_vibrance_alg, u_vibrance_skin);
    c = apply_saturation(c, clamp(u_saturation, -1.0, 1.0), u_saturation_alg);

    // ------------------------------------------------------------ colour mixer
    if (u_hsl_active == 1) {
        c = apply_hsl(c, u_hsl_alg, u_hsl_width);
        c = clamp(c, 0.0, 1.0);
    }

    // ------------------------------------------------------------ curves
    if (u_curve_active == 1) {
        vec3 cm = vec3(
            texture(u_curve, vec2(clamp(c.r, 0.0, 1.0), 0.875)).r,
            texture(u_curve, vec2(clamp(c.g, 0.0, 1.0), 0.875)).r,
            texture(u_curve, vec2(clamp(c.b, 0.0, 1.0), 0.875)).r);
        c.r = texture(u_curve, vec2(clamp(cm.r, 0.0, 1.0), 0.125)).r;
        c.g = texture(u_curve, vec2(clamp(cm.g, 0.0, 1.0), 0.375)).r;
        c.b = texture(u_curve, vec2(clamp(cm.b, 0.0, 1.0), 0.625)).r;
        c = clamp(c, 0.0, 1.0);
    }

    // ------------------------------------------------------------ colour grading
    float gradeSatSum = u_grade[0].y + u_grade[1].y + u_grade[2].y + u_grade[3].y;
    float gradeLumSum = abs(u_grade[0].z) + abs(u_grade[1].z) + abs(u_grade[2].z) + abs(u_grade[3].z);
    if (gradeSatSum > 1e-4 || gradeLumSum > 1e-4) {
        float Yg = luma(c);
        float yy = clamp(Yg + 0.22 * u_grade_balance, 0.0, 1.0);
        float k = mix(0.6, 3.2, clamp(u_grade_blend, 0.0, 1.0));
        float ws = pow(max(1.0 - yy, 0.0), k);
        float wh = pow(max(yy, 0.0), k);
        float wm = 4.0 * yy * (1.0 - yy) * (0.6 + 0.9 * clamp(u_grade_blend, 0.0, 1.0));
        float sum = max(ws + wm + wh, 1e-5);
        float w[4];
        w[0] = ws / sum; w[1] = wm / sum; w[2] = wh / sum; w[3] = 1.0;
        for (int i = 0; i < 4; i++) {
            vec3 tint = hsv2rgb(vec3(fract(u_grade[i].x / 360.0), 1.0, 1.0));
            float sat = u_grade[i].y * u_grade_strength;
            if (u_grading_alg == 0) {
                vec3 chroma = tint - vec3(luma(tint));
                c += chroma * sat * w[i] * 0.5;
            } else {
                float amt = clamp(sat * w[i], 0.0, 1.0);
                c = mix(c, overlay_blend(c, tint), amt);
            }
            c += vec3(u_grade[i].z * w[i] * 0.25 * u_grade_strength);
        }
        c = clamp(c, 0.0, 1.0);
    }

    // ------------------------------------------------------------ sharpening (applied at the end)
    if (u_sharpen_amt > 1e-4) {
        vec3 hp = vec3(0.0);
        float rpx = max(u_sharpen_radius, 0.3) * u_scale;
        vec3 fine = base - 0.25 * (texture(u_tex, v_uv + vec2(px.x, 0.0)).rgb
                                 + texture(u_tex, v_uv - vec2(px.x, 0.0)).rgb
                                 + texture(u_tex, v_uv + vec2(0.0, px.y)).rgb
                                 + texture(u_tex, v_uv - vec2(0.0, px.y)).rgb);
        if (u_sharpen_alg == 0) {
            vec3 low = blur13(u_tex, v_uv, rpx);
            hp = (base - low) + 0.6 * u_sharpen_detail * fine;
        } else if (u_sharpen_alg == 1) {
            // Laplacian: neighbours - 4*center ; sharpen by subtracting it
            vec3 lap = (texture(u_tex, v_uv + vec2(px.x, 0.0)).rgb + texture(u_tex, v_uv - vec2(px.x, 0.0)).rgb
                      + texture(u_tex, v_uv + vec2(0.0, px.y)).rgb + texture(u_tex, v_uv - vec2(0.0, px.y)).rgb
                      - 4.0 * base);
            hp = -lap + 0.4 * u_sharpen_detail * fine;
        } else {
            vec3 low1 = blur13(u_tex, v_uv, rpx);
            vec3 low2 = blur13(u_tex, v_uv, rpx * max(u_sharpen_dog_ratio, 1.2));
            hp = (low1 - low2) * 1.6 + 0.3 * u_sharpen_detail * fine;
        }
        if (u_sharpen_coring > 1e-5) hp = sign(hp) * max(abs(hp) - u_sharpen_coring, 0.0);
        float hy = luma(hp);
        float mask = 1.0;
        if (u_sharpen_masking > 1e-4) {
            float thr = u_sharpen_masking * 0.06;
            mask = smoothstep(thr, thr * 2.0 + 0.002, abs(hy));
        }
        c += u_sharpen_amt * 1.6 * mask * hp;
        c = clamp(c, 0.0, 1.0);
    }

    // ------------------------------------------------------------ grain
    float ga = clamp(u_grain_amt, 0.0, 1.0);
    if (ga > 1e-4) {
        vec2 dims = vec2(textureSize(u_tex, 0));
        vec2 p = v_uv * dims;                       // working pixels
        float cell = (0.65 + 6.5 * u_grain_size * u_grain_size) * u_scale;
        vec2 gp = p / max(cell, 0.35);
        float rough = clamp(u_grain_rough, 0.0, 1.0);
        float nLum;
        vec3 nCol;
        if (u_grain_alg == 0) {
            float n0 = hash21(floor(gp) + vec2(17.1, 3.7)) - 0.5;
            float n1 = hash21(floor(gp * 1.9) + vec2(5.3, 11.9)) - 0.5;
            nLum = n0 + rough * n1;
            nCol = vec3(hash21(floor(gp) + vec2(7.7, 1.3)), hash21(floor(gp) + vec2(2.1, 9.4)),
                        hash21(floor(gp) + vec2(13.3, 4.8))) - 0.5;
        } else if (u_grain_alg == 1) {
            float s0 = hash21(floor(gp) + vec2(1.3, 7.7)) + hash21(floor(gp) + vec2(4.2, 2.9))
                     + hash21(floor(gp * 1.7) + vec2(8.4, 5.1)) - 1.5;
            float s1 = (hash21(floor(gp) + vec2(9.1, 2.2)) + hash21(floor(gp * 1.3) + vec2(3.6, 6.8))) - 1.0;
            nLum = s0 + rough * s1;
            nCol = vec3(hash21(floor(gp) + vec2(3.3, 8.8)) + hash21(floor(gp * 1.3) + vec2(6.6, 1.1)) - 1.0,
                        hash21(floor(gp) + vec2(5.5, 2.4)) + hash21(floor(gp * 1.3) + vec2(7.7, 3.2)) - 1.0,
                        hash21(floor(gp) + vec2(8.2, 6.1)) + hash21(floor(gp * 1.3) + vec2(1.9, 9.3)) - 1.0);
        } else {
            float v0 = vnoise(gp + vec2(3.1, 7.2)) - 0.5;
            float v1 = hash21(floor(gp * 2.3) + vec2(2.7, 5.9)) - 0.5;
            nLum = v0 * 1.5 + rough * v1 * 0.9;
            nCol = vec3(vnoise(gp + vec2(1.0, 4.0)), vnoise(gp + vec2(6.0, 2.0)),
                        vnoise(gp + vec2(9.0, 8.0))) - 0.5;
        }
        float Yn = luma(c);
        float mid = 0.6 + 0.4 * (1.0 - abs(2.0 * Yn - 1.0));
        float chroma = clamp(u_grain_color, 0.0, 1.0);
        if (u_grain_alg == 1) {
            float sig = sqrt(max(Yn, 0.02));
            vec3 n = mix(vec3(nLum), nLum * 0.8 + nCol * 0.8, chroma);
            c += n * (0.28 * ga * sig);
        } else if (u_grain_alg == 2) {
            vec3 n = mix(vec3(nLum), nLum * 0.6 + nCol * 1.0, chroma);
            c += n * (0.22 * ga * mid);
        } else {
            vec3 n = mix(vec3(nLum), nLum * 0.7 + nCol * 1.0, chroma);
            c += n * (0.22 * ga * mid);
        }
        c = clamp(c, 0.0, 1.0);
    }

    // ------------------------------------------------------------ vignette
    float va = clamp(u_vignette_amt, -1.0, 1.0);
    if (abs(va) > 1e-4) {
        vec2 u2 = (v_uv - 0.5) * 2.0;
        float r = length(u2) / 1.41421356;
        float m = clamp(u_vignette_mid, 0.0, 1.0);
        float f = clamp(u_vignette_feather, 0.0, 1.0);
        float v = 0.0;
        if (u_vignette_alg == 0) {
            float inner = m * 0.9 - f * 0.4;
            float outer = m * 0.9 + f * 0.4 + 0.12;
            v = smoothstep(inner, outer, r);
        } else if (u_vignette_alg == 1) {
            float tmax = radians(clamp(u_vig_angle, 5.0, 75.0));
            float denom = 1.0 - pow(cos(min(tmax, 1.4)), 4.0);
            float ct = cos(atan(r * tan(tmax)));
            v = clamp((1.0 - pow(ct, 4.0)) / max(denom, 1e-4), 0.0, 1.0);
        } else {
            float kk = 1.0 + 4.0 * (1.0 - m);
            float r2 = r * r;
            v = clamp((r2 / (r2 + kk)) * (1.0 + kk), 0.0, 1.0);
        }
        if (va < 0.0) c *= (1.0 + va * v);
        else c = 1.0 - (1.0 - c) * (1.0 - va * v);
        c = clamp(c, 0.0, 1.0);
    }

    out_color = vec4(c, 1.0);
}
"""

# ------------------------------------------------------------------ screen blit
SCREEN_FRAG = VERSION + """
in vec2 v_uv;
out vec4 out_color;
uniform sampler2D u_final;
uniform float u_fit_w;    // fitted image width in NDC (at zoom 1)
uniform float u_fit_h;    // fitted image height in NDC (at zoom 1)
uniform float u_zoom;
uniform vec2 u_pan;       // NDC offset
uniform vec3 u_bg;

void main() {
    vec2 ndc = v_uv * 2.0 - 1.0;
    vec2 hs = vec2(u_fit_w, u_fit_h) * 0.5 * u_zoom;
    vec2 uv = (ndc - u_pan) / (2.0 * hs) + 0.5;
    // With our texture convention v=0 is the top of the image; NDC y is up.
    vec2 tuv = vec2(uv.x, 1.0 - uv.y);
    vec3 col = u_bg;
    if (uv.x >= 0.0 && uv.x <= 1.0 && uv.y >= 0.0 && uv.y <= 1.0) {
        col = texture(u_final, tuv).rgb;
    }
    out_color = vec4(col, 1.0);
}
"""

# ------------------------------------------------------------------ crop overlay (GL)
OVERLAY_FRAG = VERSION + """
in vec2 v_uv;
out vec4 out_color;
uniform vec2 u_view;     // framebuffer size in px
uniform vec4 u_full;     // displayed full image rect (x, y, w, h) in px
uniform vec4 u_crop;     // crop rect (x, y, w, h) in px
uniform vec3 u_accent;
uniform float u_scale;   // line-width scale (framebuffer height / 800)

float insideAA(vec2 p, vec2 lo, vec2 hi, float aa) {
    return smoothstep(lo.x - aa, lo.x + aa, p.x) * (1.0 - smoothstep(hi.x - aa, hi.x + aa, p.x))
         * smoothstep(lo.y - aa, lo.y + aa, p.y) * (1.0 - smoothstep(hi.y - aa, hi.y + aa, p.y));
}

// premultiplied "over" compositing
void over(inout vec3 prem, inout float a, vec3 col, float cov) {
    prem = col * cov + prem * (1.0 - cov);
    a = cov + a * (1.0 - cov);
}

void main() {
    // top-left origin pixel coordinates
    vec2 p = vec2(v_uv.x, 1.0 - v_uv.y) * u_view;
    float sa = max(0.7, u_scale);
    float aa = 0.8 * sa;
    vec4 F = u_full;
    vec4 K = u_crop;
    vec2 c = K.xy, e = K.xy + K.zw;
    vec3 prem = vec3(0.0);
    float alpha = 0.0;

    // 1. dim outside the crop rectangle (inside the full image)
    float inFull = insideAA(p, F.xy, F.xy + F.zw, aa);
    float inCropSoft = insideAA(p, c, e, aa);
    over(prem, alpha, vec3(0.008, 0.010, 0.016), inFull * (1.0 - inCropSoft) * 0.70);

    // 2. rule-of-thirds grid, only inside the crop
    float lw = 0.9 * sa;
    float v1 = 1.0 - smoothstep(lw, lw + aa, abs(p.x - (c.x + K.z / 3.0)));
    float v2 = 1.0 - smoothstep(lw, lw + aa, abs(p.x - (c.x + 2.0 * K.z / 3.0)));
    float h1 = 1.0 - smoothstep(lw, lw + aa, abs(p.y - (c.y + K.w / 3.0)));
    float h2 = 1.0 - smoothstep(lw, lw + aa, abs(p.y - (c.y + 2.0 * K.w / 3.0)));
    float insideX = smoothstep(c.x - aa, c.x + aa, p.x) * (1.0 - smoothstep(e.x - aa, e.x + aa, p.x));
    float insideY = smoothstep(c.y - aa, c.y + aa, p.y) * (1.0 - smoothstep(e.y - aa, e.y + aa, p.y));
    float thirds = max(max(v1, v2) * insideY, max(h1, h2) * insideX) * insideX * insideY;
    // Fade the grid near the border so it does not merge with the frame.
    float inset = insideAA(p, c + vec2(3.0, 3.0) * sa, e - vec2(3.0, 3.0) * sa, aa);
    over(prem, alpha, vec3(1.0), thirds * inset * 0.38);

    // 3. frame ring
    float bw = 1.7 * sa;
    float ring = insideAA(p, c - vec2(bw, bw), e + vec2(bw, bw), aa)
               * (1.0 - insideAA(p, c + vec2(bw, bw), e - vec2(bw, bw), aa));
    over(prem, alpha, u_accent, ring);

    // 4. corner brackets (L-shapes extending inward)
    float th = 1.8 * sa;       // half thickness
    float L = 19.0 * sa;
    float br = 0.0;
    // top-left
    br = max(br, insideAA(p, vec2(c.x - th, c.y - th), vec2(c.x + L, c.y + th), 0.6));
    br = max(br, insideAA(p, vec2(c.x - th, c.y - th), vec2(c.x + th, c.y + L), 0.6));
    // top-right
    br = max(br, insideAA(p, vec2(e.x - L, c.y - th), vec2(e.x + th, c.y + th), 0.6));
    br = max(br, insideAA(p, vec2(e.x - th, c.y - th), vec2(e.x + th, c.y + L), 0.6));
    // bottom-left
    br = max(br, insideAA(p, vec2(c.x - th, e.y - th), vec2(c.x + L, e.y + th), 0.6));
    br = max(br, insideAA(p, vec2(c.x - th, e.y - L), vec2(c.x + th, e.y + th), 0.6));
    // bottom-right
    br = max(br, insideAA(p, vec2(e.x - L, e.y - th), vec2(e.x + th, e.y + th), 0.6));
    br = max(br, insideAA(p, vec2(e.x - th, e.y - L), vec2(e.x + th, e.y + th), 0.6));
    over(prem, alpha, u_accent, br);

    // 5. edge handles (small pale bars at the middle of each side)
    vec2 mid = (c + e) * 0.5;
    float hlen = 14.0 * sa, hth = 2.6 * sa;
    float hd = 0.0;
    hd = max(hd, insideAA(p, vec2(mid.x - hlen, c.y - hth), vec2(mid.x + hlen, c.y + hth), 0.7));
    hd = max(hd, insideAA(p, vec2(mid.x - hlen, e.y - hth), vec2(mid.x + hlen, e.y + hth), 0.7));
    hd = max(hd, insideAA(p, vec2(c.x - hth, mid.y - hlen), vec2(c.x + hth, mid.y + hlen), 0.7));
    hd = max(hd, insideAA(p, vec2(e.x - hth, mid.y - hlen), vec2(e.x + hth, mid.y + hlen), 0.7));
    over(prem, alpha, vec3(0.98, 0.95, 0.90), hd * 0.96);

    out_color = vec4(prem, alpha);
}
"""
