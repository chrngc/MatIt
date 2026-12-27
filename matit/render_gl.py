"""OpenGL 3.3 GPU renderer for the MatIt pipeline.

The same shader pipeline renders the interactive preview and (at full size)
exports.  FBOs are RGBA16F; the final texture is display-referred sRGB and can
be read straight back for encoding.  Works on Mesa drivers for Intel and AMD
GPUs through GTK's GLArea EGL/GLX context.
"""

from __future__ import annotations

import os

os.environ.setdefault("PYOPENGL_PLATFORM", "egl")

import numpy as np
from OpenGL import GL

from . import shaders
from .algorithms import ALGORITHMS, GRADE_ZONES, HSL_BANDS, default_settings
from .color import build_curve_texture, linear_to_srgb, wb_matrix_gl
from .rawio import dehaze_stats

GL_DEBUG = bool(os.environ.get("MATIT_GL_DEBUG"))


def _opt_index(feature: str, name: str) -> int:
    return list(ALGORITHMS[feature]["options"].keys()).index(name)


class GLProgram:
    def __init__(self, name: str, vert_src: str, frag_src: str):
        self.name = name
        vs = self._compile(GL.GL_VERTEX_SHADER, vert_src, name + ".vert")
        fs = self._compile(GL.GL_FRAGMENT_SHADER, frag_src, name + ".frag")
        prog = GL.glCreateProgram()
        GL.glAttachShader(prog, vs)
        GL.glAttachShader(prog, fs)
        GL.glLinkProgram(prog)
        if not GL.glGetProgramiv(prog, GL.GL_LINK_STATUS):
            log = GL.glGetProgramInfoLog(prog)
            if isinstance(log, bytes):
                log = log.decode("utf-8", "replace")
            raise RuntimeError(f"Shader link failed for {name}: {log}")
        GL.glDeleteShader(vs)
        GL.glDeleteShader(fs)
        self.id = int(prog)
        self._loc = {}

    def _compile(self, kind, src, label):
        sh = GL.glCreateShader(kind)
        GL.glShaderSource(sh, src)
        GL.glCompileShader(sh)
        if not GL.glGetShaderiv(sh, GL.GL_COMPILE_STATUS):
            log = GL.glGetShaderInfoLog(sh)
            if isinstance(log, bytes):
                log = log.decode("utf-8", "replace")
            lines = src.splitlines()
            # show a few lines around reported errors
            import re

            ctx = []
            for m in re.finditer(r"(\d+):(\d+)\(?[^)]*\)?:\s*error[^\\n]*", log):
                ln = int(m.group(2))
                ctx.append(f"  line {ln}: {lines[ln - 1] if 0 < ln <= len(lines) else '?'}")
            raise RuntimeError(f"Shader compile failed for {label}:\n{log}\n" + "\n".join(ctx[:8]))
        return sh

    def use(self):
        GL.glUseProgram(self.id)

    def loc(self, name):
        if name not in self._loc:
            self._loc[name] = GL.glGetUniformLocation(self.id, name)
        return self._loc[name]

    def set(self, name, val):
        loc = self.loc(name)
        if loc < 0:
            return
        if isinstance(val, (bool, int)):
            GL.glUniform1i(loc, int(val))
        elif isinstance(val, (float, np.floating)):
            GL.glUniform1f(loc, float(val))
        elif isinstance(val, np.ndarray) and val.shape == (3, 3):
            GL.glUniformMatrix3fv(loc, 1, GL.GL_TRUE, np.ascontiguousarray(val, dtype=np.float32))
        elif isinstance(val, (tuple, list, np.ndarray)):
            arr = [float(x) for x in val]
            if len(arr) == 2:
                GL.glUniform2f(loc, *arr)
            elif len(arr) == 3:
                GL.glUniform3f(loc, *arr)
            elif len(arr) == 4:
                GL.glUniform4f(loc, *arr)
            else:
                raise ValueError(f"Unsupported uniform size {len(arr)} for {name}")
        else:
            raise TypeError(f"Unsupported uniform type for {name}: {type(val)}")

    def set_vec3_array(self, name, arr: np.ndarray):
        loc = self.loc(name)
        if loc >= 0:
            GL.glUniform3fv(loc, len(arr), np.ascontiguousarray(arr, dtype=np.float32))

    def set_vec4_array(self, name, arr: np.ndarray):
        loc = self.loc(name)
        if loc >= 0:
            GL.glUniform4fv(loc, len(arr), np.ascontiguousarray(arr, dtype=np.float32))


class Target:
    """An offscreen RGBA16F framebuffer."""

    def __init__(self, w: int, h: int, mip: bool = False):
        self.w, self.h, self.mip = int(w), int(h), mip
        self.tex = int(GL.glGenTextures(1))
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA16F, self.w, self.h, 0, GL.GL_RGBA, GL.GL_FLOAT, None)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER,
                           GL.GL_LINEAR_MIPMAP_LINEAR if mip else GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
        self.fbo = int(GL.glGenFramebuffers(1))
        try:
            prev_fbo = int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        except Exception:
            prev_fbo = 0
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbo)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, self.tex, 0)
        status = GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, prev_fbo)
        if status != GL.GL_FRAMEBUFFER_COMPLETE:
            raise RuntimeError(f"Framebuffer incomplete: {status:#x}")

    def bind(self):
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbo)
        GL.glViewport(0, 0, self.w, self.h)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex)

    def generate_mipmap(self):
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex)
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)

    def dispose(self):
        try:
            GL.glDeleteFramebuffers(1, [self.fbo])
            GL.glDeleteTextures([self.tex])
        except Exception:
            pass


class GLRenderer:
    """Owns GL programs, source texture and FBO targets for one GL context."""

    def __init__(self):
        self.ready = False
        self.source_tex = 0
        self.src_w = 0
        self.src_h = 0
        self.atmo = [0.8, 0.85, 0.9]
        self.global_dark = 0.2
        self.work_w = 0
        self.work_h = 0
        self.final = None
        self.targets = {}
        self.curve_tex = 0
        self.vao = 0
        self.renderer_name = ""
        self.renderer_vendor = ""
        self.gl_version = ""
        self.max_tex = 0
        self.fit_w = 1.0
        self.fit_h = 1.0

    # ------------------------------------------------------------------ setup
    def setup(self):
        if self.ready:
            return
        try:
            name = GL.glGetString(GL.GL_RENDERER)
            self.renderer_name = name.decode() if isinstance(name, bytes) else str(name)
            vendor = GL.glGetString(GL.GL_VENDOR)
            self.renderer_vendor = vendor.decode() if isinstance(vendor, bytes) else str(vendor)
            ver = GL.glGetString(GL.GL_VERSION)
            self.gl_version = ver.decode() if isinstance(ver, bytes) else str(ver)
        except Exception:
            pass
        self.max_tex = int(GL.glGetInteger(GL.GL_MAX_TEXTURE_SIZE))
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_BLEND)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glDisable(GL.GL_FRAMEBUFFER_SRGB)
        self.vao = int(GL.glGenVertexArrays(1))
        GL.glBindVertexArray(self.vao)

        v, f = shaders.VERT, shaders
        self.p_geom = GLProgram("geom", v, f.GEOM_FRAG)
        self.p_linear = GLProgram("linear", v, f.LINEAR_FRAG)
        self.p_bilat = GLProgram("nr_bilat", v, f.NR_BILAT_FRAG)
        self.p_nrother = GLProgram("nr_other", v, f.NR_OTHER_FRAG)
        self.p_dcph = GLProgram("dcp_h", v, f.DCP_H_FRAG)
        self.p_dcpv = GLProgram("dcp_v", v, f.DCP_V_FRAG)
        self.p_final = GLProgram("final", v, f.FINAL_FRAG)
        self.p_screen = GLProgram("screen", v, f.SCREEN_FRAG)
        self.p_overlay = GLProgram("overlay", v, f.OVERLAY_FRAG)
        for p in (self.p_bilat, self.p_nrother, self.p_dcph, self.p_dcpv):
            p.use()
            p.set("u_tex", 0)
        self.p_geom.use()
        self.p_geom.set("u_src", 0)
        self.p_linear.use()
        self.p_linear.set("u_geom", 0)
        self.p_final.use()
        self.p_final.set("u_tex", 0)
        self.p_final.set("u_curve", 1)
        self.p_final.set("u_tmap", 2)
        self.p_screen.use()
        self.p_screen.set("u_final", 0)

        # Curve LUT texture (256×4 RGBA32F)
        self.curve_tex = int(GL.glGenTextures(1))
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.curve_tex)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
        self.ready = True

    # ------------------------------------------------------------------ source
    def set_source(self, rgb: np.ndarray):
        """Upload a float32 linear-light RGB image (H,W,3) in sRGB primaries."""
        self.setup()
        rgb = np.ascontiguousarray(rgb, dtype=np.float32)
        h, w = rgb.shape[:2]
        if self.source_tex == 0:
            self.source_tex = int(GL.glGenTextures(1))
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.source_tex)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGB16F, w, h, 0, GL.GL_RGB, GL.GL_FLOAT, rgb)
        self.src_w, self.src_h = w, h
        display = linear_to_srgb(np.clip(rgb, 0, 1))
        st = dehaze_stats(display)
        self.atmo = st["A"]
        self.global_dark = st["global_dark"]

    # ------------------------------------------------------------------ targets
    def _ensure_targets(self, w: int, h: int):
        w = int(max(1, w))
        h = int(max(1, h))
        if self.work_w == w and self.work_h == h and self.final is not None:
            return
        for t in list(self.targets.values()):
            t.dispose()
        self.targets = {}
        self.targets["geom"] = Target(w, h)
        self.targets["base"] = Target(w, h, mip=True)
        self.targets["nr_h"] = Target(w, h)
        self.targets["nr_base"] = Target(w, h, mip=True)
        self.targets["dcp_h"] = Target(w, h)
        self.targets["dcp_t"] = Target(w, h, mip=True)
        self.final = Target(w, h)
        self.targets["final"] = self.final
        self.work_w, self.work_h = w, h

    def _draw(self, prog: GLProgram, target: Target, bind_tex_units=None):
        target.bind()
        if bind_tex_units:
            for unit, tex in bind_tex_units:
                GL.glActiveTexture(GL.GL_TEXTURE0 + unit)
                GL.glBindTexture(GL.GL_TEXTURE_2D, int(tex))
        prog.use()
        GL.glBindVertexArray(self.vao)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)

    # ------------------------------------------------------------------ render
    def render(self, s: dict, target_long: float = 1600, out_size=None, bypass_crop: bool = False) -> Target:
        """Run the full pipeline.  Returns the final Target (display sRGB float)."""
        if not self.ready:
            self.setup()
        if self.source_tex == 0:
            raise RuntimeError("No source image loaded")
        try:
            prev_fbo = int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        except Exception:
            prev_fbo = 0
        src_w, src_h = self.src_w, self.src_h
        rot = int(s.get("rotate", 0)) % 360 // 90
        Wr, Hr = (src_w, src_h) if rot % 2 == 0 else (src_h, src_w)

        if bypass_crop:
            crop = (0.0, 0.0, 1.0, 1.0)
            angle = 0.0
        else:
            crop = (
                float(np.clip(s.get("crop_x", 0.0), 0.0, 1.0)),
                float(np.clip(s.get("crop_y", 0.0), 0.0, 1.0)),
                float(np.clip(s.get("crop_w", 1.0), 0.02, 1.0)),
                float(np.clip(s.get("crop_h", 1.0), 0.02, 1.0)),
            )
            angle = float(s.get("crop_angle", 0.0))
            # keep crop inside the frame
            if crop[0] + crop[2] > 1.0:
                crop = (max(0.0, 1.0 - crop[2]), crop[1], crop[2], crop[3])
            if crop[1] + crop[3] > 1.0:
                crop = (crop[0], max(0.0, 1.0 - crop[3]), crop[2], crop[3])

        crop_aspect = (crop[2] * Wr) / max(crop[3] * Hr, 1e-6)
        if out_size is not None:
            ow, oh = int(out_size[0]), int(out_size[1])
        else:
            long_edge = float(target_long)
            if crop_aspect >= 1.0:
                ow, oh = int(round(long_edge)), int(round(long_edge / crop_aspect))
            else:
                oh, ow = int(round(long_edge)), int(round(long_edge * crop_aspect))
        max_dim = min(self.max_tex or 16384, 16384)
        ow, oh = max(1, min(ow, max_dim)), max(1, min(oh, max_dim))
        self._ensure_targets(ow, oh)
        scale = max(ow, oh) / 1600.0
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_BLEND)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glDisable(GL.GL_FRAMEBUFFER_SRGB)

        # 1. geometry -------------------------------------------------------
        t_geom = self.targets["geom"]
        p = self.p_geom
        p.use()
        p.set("u_aspect", Wr / max(Hr, 1))
        p.set("u_rot", rot)
        p.set("u_crop", crop)
        p.set("u_angle", angle)
        p.set("u_distort", float(s.get("distort_amt", 0.0)))
        p.set("u_distort_scale", float(s.get("distort_scale", 100.0)) / 100.0)
        p.set("u_k2", float(s.get("distort_k2", 0.0)))
        p.set("u_distort_alg", _opt_index("distortion", s.get("distort_alg", "brown")))
        self._draw(p, t_geom, [(0, self.source_tex)])

        # 2. linear: WB + exposure -----------------------------------------
        t_base = self.targets["base"]
        p = self.p_linear
        p.use()
        p.set("u_wb", wb_matrix_gl(float(s["temp"]), float(s["tint"]), s.get("wb_alg", "bradford"),
                                   float(s.get("wb_strength", 100.0))))
        p.set("u_ev", float(s.get("exposure", 0.0)))
        p.set("u_exp_alg", _opt_index("exposure", s.get("exposure_alg", "linear")))
        p.set("u_filmic_mix", float(s.get("exposure_filmic_mix", 100.0)) / 100.0)
        p.set("u_white", float(s.get("exposure_white", 4.0)))
        self._draw(p, t_base, [(0, t_geom.tex)])
        t_base.generate_mipmap()

        # 3. noise reduction ------------------------------------------------
        t_nr = self.targets["nr_base"]
        nr_lum = float(s.get("nr_lum", 0.0)) / 100.0
        nr_color = float(s.get("nr_color", 0.0)) / 100.0
        nr_detail = float(s.get("nr_detail", 50.0)) / 100.0
        nr_contrast = float(s.get("nr_contrast", 0.0)) / 100.0
        nr_alg = s.get("nr_alg", "bilateral")
        nr_r_px = max(0.5, float(s.get("nr_radius", 2.0)) * scale)
        if nr_lum > 1e-4 or nr_color > 1e-4:
            if nr_alg == "bilateral":
                for target, src_tex, direction, final_pass in (
                    (self.targets["nr_h"], t_base.tex, (1.0 / ow, 0.0), 0),
                    (t_nr, self.targets["nr_h"].tex, (0.0, 1.0 / oh), 1),
                ):
                    p = self.p_bilat
                    p.use()
                    p.set("u_dir", direction)
                    p.set("u_radius", nr_r_px)
                    p.set("u_lum", nr_lum)
                    p.set("u_color", nr_color)
                    p.set("u_detail", nr_detail)
                    p.set("u_contrast", nr_contrast)
                    p.set("u_final_pass", final_pass)
                    self._draw(p, target, [(0, src_tex)])
            elif nr_alg == "gaussian":
                p = self.p_nrother
                p.use()
                p.set("u_mode", 0)
                p.set("u_radius", nr_r_px)
                p.set("u_lum", nr_lum)
                p.set("u_color", nr_color)
                p.set("u_detail", nr_detail)
                p.set("u_contrast", nr_contrast)
                self._draw(p, t_nr, [(0, t_base.tex)])
            else:  # median
                p = self.p_nrother
                p.use()
                p.set("u_mode", 1)
                p.set("u_radius", nr_r_px)
                p.set("u_lum", nr_lum)
                p.set("u_color", nr_color)
                p.set("u_detail", nr_detail)
                p.set("u_contrast", nr_contrast)
                self._draw(p, t_nr, [(0, t_base.tex)])
        else:
            # pass-through copy (rare; default colour NR is 25)
            GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, t_base.fbo)
            GL.glBindFramebuffer(GL.GL_DRAW_FRAMEBUFFER, t_nr.fbo)
            GL.glBlitFramebuffer(0, 0, ow, oh, 0, 0, ow, oh, GL.GL_COLOR_BUFFER_BIT, GL.GL_NEAREST)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
        t_nr.generate_mipmap()

        # 4. transmission map (DCP) ----------------------------------------
        t_tmap = self.targets["dcp_t"]
        dehaze = float(s.get("dehaze", 0.0)) / 100.0
        dehaze_alg = s.get("dehaze_alg", "dcp")
        omega = float(s.get("dehaze_omega", 0.95))
        dcp_ready = False
        if abs(dehaze) > 1e-4 and dehaze_alg == "dcp":
            R = int(np.clip(round(float(s.get("dehaze_radius", 8.0)) * scale), 1, 24))
            atmo = self.atmo
            for target, tex, p in ((self.targets["dcp_h"], t_nr.tex, self.p_dcph),
                                   (t_tmap, self.targets["dcp_h"].tex, self.p_dcpv)):
                p.use()
                p.set("u_R", R)
                if p is self.p_dcph:
                    p.set("u_atmo", atmo)
                else:
                    p.set("u_omega", omega)
                self._draw(p, target, [(0, tex)])
            t_tmap.generate_mipmap()
            dcp_ready = True

        # 5. final colour stage --------------------------------------------
        lut = build_curve_texture(s)
        GL.glActiveTexture(GL.GL_TEXTURE1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.curve_tex)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA32F, 256, 4, 0, GL.GL_RGBA, GL.GL_FLOAT,
                        np.ascontiguousarray(lut, dtype=np.float32))
        GL.glActiveTexture(GL.GL_TEXTURE0)

        p = self.p_final
        p.use()
        p.set("u_scale", scale)
        p.set("u_contrast_alg", _opt_index("contrast", s.get("contrast_alg", "pivot")))
        p.set("u_contrast", float(s.get("contrast", 0.0)) / 100.0)
        p.set("u_contrast_pivot", float(s.get("contrast_pivot", 0.5)))
        p.set("u_contrast_gain", float(s.get("contrast_gain", 6.0)))
        p.set("u_highlights_alg", _opt_index("highlights", s.get("highlights_alg", "luminance")))
        p.set("u_highlights", float(s.get("highlights", 0.0)) / 100.0)
        p.set("u_highlights_threshold", float(s.get("highlights_threshold", 0.5)))
        p.set("u_shadows_alg", _opt_index("shadows", s.get("shadows_alg", "luminance")))
        p.set("u_shadows", float(s.get("shadows", 0.0)) / 100.0)
        p.set("u_shadows_threshold", float(s.get("shadows_threshold", 0.5)))
        p.set("u_whites_alg", _opt_index("whites", s.get("whites_alg", "whitepoint")))
        p.set("u_whites", float(s.get("whites", 0.0)) / 100.0)
        p.set("u_blacks_alg", _opt_index("blacks", s.get("blacks_alg", "blackpoint")))
        p.set("u_blacks", float(s.get("blacks", 0.0)) / 100.0)
        p.set("u_dehaze_alg", _opt_index("dehaze", dehaze_alg))
        p.set("u_dehaze", dehaze)
        p.set("u_dehaze_omega", omega)
        p.set("u_dehaze_t0", float(s.get("dehaze_t0", 0.2)))
        p.set("u_dehaze_radius", float(s.get("dehaze_radius", 8.0)))
        p.set("u_atmo", self.atmo)
        p.set("u_global_dark", float(self.global_dark))
        p.set("u_texture_alg", _opt_index("texture", s.get("texture_alg", "usm")))
        p.set("u_texture", float(s.get("texture", 0.0)) / 100.0)
        p.set("u_texture_radius", float(s.get("texture_radius", 2.0)))
        p.set("u_texture_threshold", float(s.get("texture_threshold", 0.03)))
        p.set("u_texture_mix", float(s.get("texture_mix", 40.0)) / 100.0)
        p.set("u_clarity_alg", _opt_index("clarity", s.get("clarity_alg", "usm")))
        p.set("u_clarity", float(s.get("clarity", 0.0)) / 100.0)
        p.set("u_clarity_radius", float(s.get("clarity_radius", 14.0)))
        p.set("u_vibrance_alg", _opt_index("vibrance", s.get("vibrance_alg", "adaptive")))
        p.set("u_vibrance", float(s.get("vibrance", 0.0)) / 100.0)
        p.set("u_vibrance_skin", float(s.get("vibrance_skin", 60.0)) / 100.0)
        p.set("u_saturation_alg", _opt_index("saturation", s.get("saturation_alg", "luma")))
        p.set("u_saturation", float(s.get("saturation", 0.0)) / 100.0)

        hsl_arr = []
        hsl_active = False
        for b in HSL_BANDS:
            hval = float(s.get(f"hsl_{b['id']}_h", 0.0)) / 100.0
            sval = float(s.get(f"hsl_{b['id']}_s", 0.0)) / 100.0
            lval = float(s.get(f"hsl_{b['id']}_l", 0.0)) / 100.0
            if abs(hval) + abs(sval) + abs(lval) > 1e-4:
                hsl_active = True
            hsl_arr.append((hval, sval, lval))
        p.set("u_hsl_active", 1 if hsl_active else 0)
        p.set("u_hsl_alg", _opt_index("hsl", s.get("hsl_alg", "hsl")))
        p.set("u_hsl_width", float(s.get("hsl_width", 40.0)))
        p.set_vec3_array("u_hsl", np.array(hsl_arr, dtype=np.float32))

        ident = [[0.0, 0.0], [1.0, 1.0]]
        curve_active = any(
            [[float(q[0]), float(q[1])] for q in s.get(k, ident)] != ident
            for k in ("curve_rgb", "curve_r", "curve_g", "curve_b")
        )
        p.set("u_curve_active", 1 if curve_active else 0)

        grade_arr = []
        for z in GRADE_ZONES:
            grade_arr.append((float(s.get(z["hue"], 0.0)), float(s.get(z["sat"], 0.0)) / 100.0,
                              float(s.get(z["lum"], 0.0)) / 100.0, 0.0))
        p.set("u_grading_alg", _opt_index("grading", s.get("grade_alg", "lumamask")))
        p.set("u_grade_blend", float(s.get("grade_blending", 50.0)) / 100.0)
        p.set("u_grade_balance", float(s.get("grade_balance", 0.0)) / 100.0)
        p.set("u_grade_strength", float(s.get("grade_strength", 100.0)) / 100.0)
        p.set_vec4_array("u_grade", np.array(grade_arr, dtype=np.float32))

        p.set("u_sharpen_alg", _opt_index("sharpen", s.get("sharpen_alg", "usm")))
        p.set("u_sharpen_amt", float(s.get("sharpen_amt", 0.0)) / 100.0)
        p.set("u_sharpen_radius", float(s.get("sharpen_radius", 1.0)))
        p.set("u_sharpen_detail", float(s.get("sharpen_detail", 25.0)) / 100.0)
        p.set("u_sharpen_masking", float(s.get("sharpen_masking", 0.0)) / 100.0)
        p.set("u_sharpen_coring", float(s.get("sharpen_coring", 0.0)))
        p.set("u_sharpen_dog_ratio", float(s.get("sharpen_dog_ratio", 3.0)))
        p.set("u_grain_alg", _opt_index("grain", s.get("grain_alg", "gaussian")))
        p.set("u_grain_amt", float(s.get("grain_amt", 0.0)) / 100.0)
        p.set("u_grain_size", float(s.get("grain_size", 25.0)) / 100.0)
        p.set("u_grain_rough", float(s.get("grain_rough", 50.0)) / 100.0)
        p.set("u_grain_color", float(s.get("grain_color", 0.0)) / 100.0)
        p.set("u_vignette_alg", _opt_index("vignette", s.get("vignette_alg", "smoothstep")))
        p.set("u_vignette_amt", float(s.get("vignette_amt", 0.0)) / 100.0)
        p.set("u_vignette_mid", float(s.get("vignette_mid", 50.0)) / 100.0)
        p.set("u_vignette_feather", float(s.get("vignette_feather", 50.0)) / 100.0)
        p.set("u_vig_angle", float(s.get("vig_angle", 38.0)))

        self._draw(p, self.final, [(0, t_nr.tex), (1, self.curve_tex),
                                   (2, t_tmap.tex if dcp_ready else t_nr.tex)])
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, prev_fbo)
        self.work_aspect = crop_aspect
        return self.final

    # ------------------------------------------------------------------ screen
    def draw_screen(self, fb_w: int, fb_h: int, zoom: float = 1.0, pan=(0.0, 0.0), bg=(0.043, 0.047, 0.059)):
        """Blit the final texture to the default framebuffer, fitted with zoom/pan."""
        fb_w, fb_h = int(max(1, fb_w)), int(max(1, fb_h))
        GL.glViewport(0, 0, fb_w, fb_h)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_BLEND)
        vp_aspect = fb_w / float(fb_h)
        img_aspect = getattr(self, "work_aspect", 1.0)
        # Full NDC span is 2.0 units; the fitted image fills the viewport in its
        # limiting dimension, so store the full (not half) NDC extents.
        if img_aspect >= vp_aspect:
            fit_w, fit_h = 2.0, 2.0 * vp_aspect / img_aspect
        else:
            fit_h, fit_w = 2.0, 2.0 * img_aspect / vp_aspect
        self.fit_w, self.fit_h = fit_w, fit_h
        p = self.p_screen
        p.use()
        p.set("u_fit_w", fit_w)
        p.set("u_fit_h", fit_h)
        p.set("u_zoom", float(zoom))
        p.set("u_pan", (float(pan[0]), float(pan[1])))
        p.set("u_bg", bg)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, int(self.final.tex))
        GL.glBindVertexArray(self.vao)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)

    def draw_crop_overlay(self, fb_w: int, fb_h: int, crop_norm):
        """Draw the crop frame (dim, thirds, border, brackets, handles) over the
        already-rendered screen using OpenGL.  Uses fit_w/fit_h from draw_screen."""
        fb_w, fb_h = int(max(1, fb_w)), int(max(1, fb_h))
        fw = (self.fit_w / 2.0) * fb_w
        fh = (self.fit_h / 2.0) * fb_h
        x0 = (fb_w - fw) / 2.0
        y0 = (fb_h - fh) / 2.0
        cx, cy, cw, ch = [float(v) for v in crop_norm]
        cx = max(0.0, min(1.0, cx)); cy = max(0.0, min(1.0, cy))
        cw = max(0.02, min(1.0, cw)); ch = max(0.02, min(1.0, ch))
        p = self.p_overlay
        p.use()
        p.set("u_view", (float(fb_w), float(fb_h)))
        p.set("u_full", (x0, y0, fw, fh))
        p.set("u_crop", (x0 + cx * fw, y0 + cy * fh, cw * fw, ch * fh))
        p.set("u_accent", (0.957, 0.722, 0.376))
        p.set("u_scale", max(0.8, min(3.0, fb_h / 800.0)))
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glBindVertexArray(self.vao)
        GL.glDisable(GL.GL_SCISSOR_TEST)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glDisable(GL.GL_BLEND)

    # ------------------------------------------------------------------ readback
    def read_final(self) -> np.ndarray:
        """Read the final FBO as float32 display RGB, row 0 = image top."""
        t = self.final
        try:
            prev_fbo = int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        except Exception:
            prev_fbo = 0
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, t.fbo)
        GL.glReadBuffer(GL.GL_COLOR_ATTACHMENT0)
        GL.glPixelStorei(GL.GL_PACK_ALIGNMENT, 1)
        data = GL.glReadPixels(0, 0, t.w, t.h, GL.GL_RGBA, GL.GL_FLOAT)
        if isinstance(data, (bytes, bytearray)):
            arr = np.frombuffer(data, dtype=np.float32).copy()
        else:
            arr = np.asarray(data, dtype=np.float32).copy()
        arr = arr.reshape(t.h, t.w, 4)[..., :3]
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, prev_fbo)
        return np.clip(arr, 0.0, 1.0)

    def read_preview(self, max_side: int = 256) -> np.ndarray:
        """Downsampled copy of the final image for histograms (H,W,3 float)."""
        arr = self.read_final()
        h, w = arr.shape[:2]
        step = max(1, int(round(max(h, w) / float(max_side))))
        return arr[::step, ::step]


class _DefaultTarget:
    """Tiny adapter so _draw() can bind the default framebuffer."""

    fbo = 0

    def bind(self):
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
