# MatIt

**A maths-first, GPU-accelerated darkroom and photo album for Linux.**

MatIt is a lightweight native GTK4 photo editor built for people who enjoyed image-processing class and want to *play with the maths*: every adjustment exposes **alternative algorithms** in a dropdown, explains what each one does, shows its formula, and lets you tune the engine's own parameters — while still providing a clean, fast, Lightroom-style workflow for real photos.

Sony RAW (ARW/ARQ/SR2/SRF), **Apple ProRAW DNG**, generic DNG and common RAW formats are developed with LibRaw; JPEG/PNG/TIFF/WebP work too. Preview and export share the same OpenGL 3.3 fragment pipeline, running on **Intel and AMD GPUs under Mesa**.

![MatIt library](docs/screenshots/library.jpg)

| Develop with algorithm drawer | Colour mixer + grading |
| --- | --- |
| ![Develop](docs/screenshots/develop_algorithm.jpg) | ![Colour](docs/screenshots/develop_color.jpg) |

| Crop tool (drawn in GL) | Export |
| --- | --- |
| ![Crop](docs/screenshots/crop_tool.jpg) | ![Export](docs/screenshots/export.jpg) |

---

## Download & install

Prebuilt packages are attached to the GitHub Releases page for **v0.2.0**:

| Artifact | Platform |
| --- | --- |
| `matit-0.2.0-1.fc45.x86_64.rpm` | Fedora 45, x86_64 |
| `matit-0.2.0-x86_64.flatpak` | Any x86_64 Linux with Flatpak + `org.gnome.Platform//51` |

### RPM (Fedora 45)

```bash
sudo dnf install ./matit-0.2.0-1.fc45.x86_64.rpm
matit
```

The RPM pulls in GTK4, PyGObject, NumPy, Pillow and Mesa from Fedora and bundles rawpy/LibRaw, PyOpenGL, exifread and tifffile inside `/usr/lib/matit/vendor`. It is unsigned (built locally); `dnf install ./file.rpm` installs it, or use `--nogpgcheck`. Uninstall with `sudo dnf remove matit`.

### Flatpak

```bash
flatpak remote-add --if-not-exists --user flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak install --user ./matit-0.2.0-x86_64.flatpak
flatpak run com.matit.MatIt
```

The bundle is self-contained for Python dependencies (`rawpy`, NumPy, Pillow, PyOpenGL, exifread, tifffile are unpacked into `/app/lib/matit-vendor`) and uses the GNOME 51 runtime for GTK4/PyGObject/Mesa. It has access to `home`, `/media`, `/run/media` and `/mnt` so RAWs/photos can be imported and exported anywhere. Uninstall with `flatpak uninstall --user com.matit.MatIt`. Build details are in [`packaging/README.md`](packaging/README.md).

## Quick start

Tested on Fedora 45 with system Python 3.15, GTK 4.24, Mesa 26.3, an Intel Arc Pro B50 and an AMD Radeon RX 5700 XT.

```bash
# 1. System packages (GTK4 bindings + Mesa OpenGL driver are system libraries)
sudo dnf install python3-gobject gtk4 mesa-dri-drivers

# 2. Python packages (rawpy, PyOpenGL, numpy, Pillow, exifread, tifffile)
/usr/bin/python3 -m pip install --user -r requirements.txt

# 3. Run
cd MatIt
./main.py                 # or: /usr/bin/python3 main.py
./main.py --gpu amd       # prefer the discrete/integrated GPU via DRI_PRIME=1
./main.py --gpu intel     # DRI_PRIME=0
```

> Use the system Python that owns PyGObject (on Fedora: `/usr/bin/python3`); GTK4 is not pip-installable. If both GPUs are present, Mesa picks one by default; `--gpu` switches it with `DRI_PRIME`.

- Catalog database: `~/.local/share/MatIt/catalog.db`
- Thumbnail / icon cache: `~/.cache/MatIt` (override with `MATIT_DATA` / `MATIT_CACHE`)
- Your original photo files are **never modified**; edits are stored in the catalog.
- Requires an OpenGL 3.3-capable renderer (Intel/AMD Mesa; Mesa's software rasteriser can act as a slow fallback). The UI is GPU-accelerated for preview and export.

---

## What you can do

### Library / photo album
- Import files, folders, or drag-and-drop onto the window. Imports run in the background with progress.
- Auto-generated thumbnails and EXIF metadata (camera, lens, exposure, ISO, dimensions, capture date, file size).
- Sidebar: All Photos, Recently Added, RAW Files, Edited, Favourites, **Albums** (create / rename / delete / add), and source folders.
- Search, sort (date, name, rating, size), filter chips (RAW, Edited, Favourites, ★4+), adjustable thumbnail size.
- Multi-select with **Ctrl/Shift-click**, star ratings 1–5, pick favourite, remove from catalog (never deletes files).
- Inspector shows a large preview, ratings, favourite, metadata, album membership, and “Open in Develop”.

### Develop
- **Light**: Temperature/Tint (with white-balance engine), Exposure, Contrast, Highlights, Shadows, Whites, Blacks, Texture, Clarity, Dehaze, Vibrance, Saturation.
- **Colour**: 8-band HSL/HSV/OKLCH colour mixer with a colour wheel for 4-way colour grading (Shadows / Midtones / Highlights / Global), Blending and Balance.
- **Tone Curve**: interactive RGB/R/G/B curve editor with live histogram; monotone cubic (PCHIP), Catmull–Rom or piecewise-linear interpolation.
- **Detail**: Sharpening (Amount, Radius, Detail, Masking) and Noise Reduction (Luminance, Colour, Detail, Contrast).
- **Effects**: Grain (Amount, Size, Roughness) and Vignette (Amount, Midpoint, Feather).
- **Lens & Geometry**: radial Distortion (Brown–Conrady or division model), Scale, Crop & Rotate (aspect presets, free crop, 90° rotations, straighten) — with a GPU-drawn crop frame, rule-of-thirds grid, handles and auto-zoom so straightening never shows empty corners.
- Before/After toggle (`B`), fit/zoom/pan, filmstrip of the current gallery view, presets (9 built-in looks), undo/redo (up to 80 steps), copy/paste edits, reset.
- Non-destructive: all adjustments persist per photo in SQLite.

### Batch workflow
1. In **Develop**, tune one photo and press **Copy edits** (`Ctrl+C`).
2. Back in **Library**, select as many photos as you like (Ctrl/Shift-click or `Ctrl+A`).
3. Press **Paste edits** (`Ctrl+V`). Exposure, tone, colour, curves, detail and effects are applied to every selected photo; each target keeps its own **crop/rotation**.
4. **Export N** renders the whole selection at full resolution. Progress and per-file failures are reported; batch steps yield to the UI between photos.

### Export
- Formats: **JPEG**, **PNG**, **WebP**, **TIFF (8 or 16-bit)**; quality slider for JPEG/WebP.
- Size: original crop resolution, long-edge pixels, or percentage.
- Output folder chooser, filename suffix, automatic collision avoidance.
- Renders from the original file at full resolution (not the preview) through the same GPU pipeline; previews and exports stay consistent. Example: a 24 MP Sony ARW (6024×4024) exported in ~4.5 s on an Intel Arc Pro B50.

### Keyboard shortcuts
| Key | Action |
| --- | --- |
| `Ctrl+I` / `Ctrl+E` | Import / export |
| `G` / `D` / `Enter` | Library / Develop / open selected photo |
| `Esc` | Close dialog, exit crop, back to library, clear selection |
| `←` `→` | Navigate photos |
| `1`–`5`, `0` | Set star rating / clear |
| `F` | Toggle favourite |
| `Ctrl+A` / `Ctrl+Shift`-click | Select all / range / toggle selection |
| `Ctrl+C` / `Ctrl+V` | Copy edits / paste edits (batch in Library) |
| `Ctrl+Z` / `Ctrl+Shift+Z` / `Ctrl+Y` | Undo / redo |
| `B` | Before / After |
| Mouse wheel on slider | Fine adjustment |
| Double-click slider | Reset that slider |
| Canvas wheel / drag / double-click | Zoom / pan / fit |
| Double-click a curve point | Remove control point |

`?` or `F1` opens the in-app field guide.

---

## The maths playground

Every feature has a **ƒ** button. It opens a drawer containing:

1. a **dropdown describing the alternatives** (name + one-line summary),
2. a plain-language explanation of how the selected algorithm works,
3. its **formula** in a monospace card,
4. sliders for the engine-specific parameters.

All parameter defaults, ranges, descriptions and formulas live in [`matit/algorithms.py`](matit/algorithms.py), and the same registry drives the UI, the GPU renderer and the tests. Selecting an alternative is not cosmetic: it switches a real branch in the GLSL pipeline (or the curve LUT builder).

| Feature | Engines |
| --- | --- |
| White balance | Bradford adaptation (Lightroom-like), Von Kries (HPE), CAT02, RGB gains — plus adaptation strength |
| Exposure | Linear gain `L·2^EV` (Lightroom core), ACES-fit filmic shoulder, extended Reinhard (white point), perceptual power law |
| Contrast | Pivot S-curve (Lightroom-like), logistic sigmoid (gain), sine S-curve |
| Highlights | Luminance-masked compression (threshold), extended Reinhard, log shoulder / exponential expansion |
| Shadows | Luminance-masked lift (threshold), shadow gamma, screen/multiply blend |
| Whites | White-point lift, highlight gain, white-level remap |
| Blacks | Black-point lift, toe gamma, black-level remap |
| Texture | Unsharp mask (radius), coring USM (radius + threshold + highlight protection), multi-scale detail (fine radius + medium mix) |
| Clarity | Mid-scale USM (radius), midtone-masked clarity, multi-scale local contrast |
| Dehaze | Dark Channel Prior (ω, t₀, patch radius), global transmission (ω, t₀) — negative values add haze |
| Vibrance | Adaptive chroma + skin guard (skin protection), HSV saturation, YCbCr chroma scaling |
| Saturation | Luma-preserving chroma, HSL saturation, OKLab perceptual chroma |
| Tone curve | Monotone cubic (PCHIP), Catmull–Rom (tension), piecewise linear |
| Colour mixer | HSL bands, HSV bands, OKLCH bands (band width) |
| Colour grading | Luminance-masked zero-luma tint, overlay blend (tint strength) |
| Sharpening | USM + fine-detail octave (coring), discrete Laplacian (coring), difference of Gaussians (σ ratio) |
| Noise reduction | Separable bilateral (spatial radius), Gaussian luma/chroma, 3×3 median + chroma blur |
| Grain | Value-noise Gaussian grain (chroma mix), photon/Poisson grain (chroma mix), film clumps (chroma mix) |
| Vignette | Smoothstep radial, cos⁴ optical falloff (max half-angle), inverse-square falloff |
| Distortion | Brown–Conrady k₁/k₂ (quartic k₂), division model |

### Pipeline order (GPU, GLSL 3.30)

```
LibRaw decode (ARW / DNG / ProRAW) or sRGB decode  →  scene-linear float RGB
→ geometry pass: rotation, crop, straighten (auto-zoom), radial distortion
→ linear pass: white-balance 3×3 matrix, exposure engine (linear/filmic/Reinhard/gamma), sRGB encode
→ noise reduction (bilateral H+V, Gaussian via mip blur, or median+chroma)
→ DCP transmission map (separable min filter, when dehaze engine is active)
→ final pass:
     contrast → highlights → shadows → whites → blacks (luminance masks, Y-ratio scaling)
   → dehaze → texture → clarity (mip-chain 13-tap low-pass + high-pass)
   → vibrance → saturation → HSL/HSV/OKLCH bands → tone-curve LUT (256×4)
   → colour grading → sharpening → grain → vignette
→ screen pass (fit/zoom/pan) + crop overlay pass (dim, thirds, frame, brackets, handles)
→ float readback → JPEG/PNG/WebP/TIFF encode
```

Why these choices:

- **Linear light for WB and exposure** mirrors how Lightroom's core exposure behaves; white balance uses real chromatic-adaptation matrices (Bradford / HPE / CAT02) built from Planckian white points.
- **Perceptual sRGB space for tone controls** lets highlights/shadows/whites/blacks use luminance masks and scale RGB by `Y′/Y`, preserving hue and colour ratios.
- **Mip-chain blurs for local operators** make clarity, texture and sharpening cheap at any export resolution (export weights spatial radii by `long_edge / 1600`, so a 6000 px export looks like the preview).
- **Tone curves are precomputed into a 256×4 LUT** (row 0 R, row 1 G, row 2 B, row 3 master) using the chosen interpolation.
- **OKLab / OKLCH** paths are implemented from the Ottosson 2020 matrices for perceptually uniform saturation and mixer moves.

### Honest notes on “Lightroom-like”
MatIt follows the same high-level model (linear-light exposure/WB → tone masks → local contrast → perceptual colour → curves → grading → detail → effects) and names its default engines after the Lightroom-style mechanism where that is what they implement. It is an independent implementation, **not bit-exact with Adobe Camera Raw**, and not affiliated with Adobe. Differences you may notice: LibRaw's demosaic/highlight handling rather than ACR's, simplified noise reduction, no lens profile database or chromatic-aberration correction, no perspective transform, no AI masks/healing/cloud, and sRGB-only output. Highlights slider is tone compression/recovery inside LibRaw's developed data rather than ACR's raw highlight reconstruction.

---

## Supported formats

| Input | Notes |
| --- | --- |
| Sony ARW / ARQ / SR2 / SRF, Apple ProRAW DNG, generic DNG | Developed through rawpy/LibRaw to scene-linear sRGB primaries. ProRAW linear DNGs use LibRaw Stack processing. |
| NEF, CR2/CR3, RAF, RW2, ORF, PEF and other LibRaw formats | Supported via LibRaw; metadata fallback varies. |
| JPEG, PNG, TIFF, WebP, BMP | sRGB decode, EXIF read, alpha composited on dark. |

RAW decoding uses half-size LibRaw for previews (max 1800 px decode for display) and full-size decode for export. Embedded RAW previews are used for fast thumbnails when available. Export is sRGB.

---

## Architecture

```
MatIt/
├── main.py                     launcher (--gpu, env setup, version)
├── requirements.txt
├── matit/
│   ├── algorithms.py           schema, defaults, 20 algorithm engines, formulas, params, sections
│   ├── color.py                sRGB transfer, WB matrices, curve LUTs
│   ├── rawio.py                LibRaw/PIL decode, EXIF metadata, thumbnails, dehaze stats
│   ├── catalog.py              SQLite photos / adjustments / albums / flags
│   ├── presets.py              9 built-in looks
│   ├── shaders.py              all GLSL (geometry, linear, NR, DCP, final, screen, GL crop overlay)
│   ├── render_gl.py            GLRenderer: programs, RGBA16F targets, mip blurs, readback, screen+overlay
│   ├── exporter.py             output sizing, unique filenames, JPEG/PNG/WebP/TIFF encoding
│   ├── app.py                  window, custom titlebar, modal layer, import/export jobs, shortcuts, DnD
│   └── ui/
│       ├── theme.py, style.css dark studio theme (lavender purple accent, mint secondary)
│       ├── icons.py            generated SVG line icons
│       ├── widgets.py          Cairo sliders, algorithm drawer, curve editor, colour wheel, histogram,
│       │                       thumbnail/film cards, tabs, toast, logo
│       ├── canvas.py           ImageCanvas (GLArea subclass) with zoom/pan and crop gestures
│       ├── library.py          library view (sidebar, grid, selection bar, inspector)
│       ├── develop.py          develop view (filmstrip, panel, presets, crop controls, history)
│       ├── dialogs.py          prompts, confirm, help/field guide
│       └── export_dialog.py    export options panel
├── tests/
│   ├── test_core.py            unit tests (no GUI/GPU needed)
│   └── test_gpu_variants.py    renders all 151 algorithm/parameter combinations on the GPU
└── docs/screenshots/
```

### Design / implementation notes
- **No GTK widgets are layered above the GLArea.** Crop framing and hit-testing live on the canvas itself (overlay rendered in GL); loading/empty/error states are a separate non-GL stack page; Before is indicated by a toolbar chip and status text. This avoids GTK dropping overlay-child allocations over GL surfaces.
- **The GLArea's bound framebuffer is GTK's FBO, not 0.** The renderer saves and restores the draw-framebuffer binding around every pass, target creation and readback; export binds 0 explicitly on its own context.
- **Always-mapped develop canvas**: Library and Develop are overlay siblings where the GL view stays mapped and Library is shown/hidden above it, keeping the GPU context warm and making switches instant (no animation delay).
- **Export** uses a tiny always-realised 1×1 GLArea as its GL context, runs photo-by-photo from `GLib.idle_add`, and frees its GPU textures after each batch.
- **Catalog** is a single SQLite file in WAL mode; thumbnails are cached JPEGs. No sidecar files are written next to your photos.

---

## Testing

```bash
/usr/bin/python3 tests/test_core.py           # 8 groups: WB, sRGB, curves, registry, settings, catalog, exporter
/usr/bin/python3 tests/test_gpu_variants.py   # 151 GPU variant renders; needs a display/OpenGL session
```

Verified during development on Fedora 45 (Mesa 26.3):

- Sony ARW and Apple ProRAW DNG decode, preview and export; metadata (camera, lens, exposure) parsed.
- OpenGL 4.6 Core on **Intel Arc Pro B50** (default) and **AMD Radeon RX 5700 XT** (`DRI_PRIME=1`).
- All 151 algorithm/parameter combinations render without GL errors, NaN, black or flat frames.
- Batch import (6 photos incl. 2 RAW in ~1.1 s) and batch export (3 photos in ~5 s).
- Full-res 24 MP ARW export (6024×4024 JPEG, ~11 MB) in ~4.5 s; PNG, WebP, 8/16-bit TIFF verified with PIL/tifffile.
- Scripted UI flows cover selection, filters, search, albums, sliders, undo/redo, algorithm switching and params, curve editing, colour wheel, presets, reset, batch paste, before/after, crop/rotate/aspect math, keyboard shortcuts, drag-and-drop and confirm-removal.

---

## Limitations / possible next steps

- No CPU rendering fallback of its own: OpenGL 3.3 via Mesa is required (Mesa's software rasteriser works but is slow).
- No AI features, healing/clone, masks, lens profiles, chromatic aberration removal, perspective transform, or cloud sync.
- Output is sRGB only; no display ICC management, HDR output, 16-bit PNG, or metadata/XMP embedding.
- Export runs photo-by-photo on the main thread (UI updates and repaints between photos); very large batches block briefly per file while decoding/rendering.
- Only a subset of Sony/Apple/other RAW quirks can be tested here; LibRaw handles camera support.
- No Lightroom catalog/XMP sidecar import or export.

Built with GTK4 / PyGObject, NumPy, rawpy (LibRaw), PyOpenGL, Pillow, exifread, tifffile and Mesa.

---

## License

MIT © 2026 chrngc. See [`LICENSE`](LICENSE).
