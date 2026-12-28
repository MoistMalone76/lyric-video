# Song -> pixel-art lyric video with a theme generated from the song itself.
# Analysis: BPM, major/minor mode, energy, brightness -> mood -> scene, palette,
# particles and animation speed. A hash of the song seeds per-song randomness,
# so no two songs render the same video. Named theme presets (e.g. kampung)
# override the mood scene; lyric/title keywords such as "Pulang" or
# "kampung" auto-select the kampung preset so the background follows the song.
#
# Usage:
#   python pixel_theme.py --song Song.wav --title "Title" [--theme kampung]
#                         [--scene SCENE] [--palette NAME] [--particles NAME]
#                         [--force-theme] [--theme-only] [--stills]
# Timing comes from <song>.timing.json (run align.py first).
import hashlib
import json
import math
import os
import random
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import imageio_ffmpeg

import librosa


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


SONG = _arg("--song", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "songs", "Moon", "Moon.wav"))
# --instrumental replaces the played/analysed audio (karaoke backing track);
# timing and theme still come from SONG.
AUDIO = _arg("--instrumental", "") or SONG
TITLE = _arg("--title", "Badr")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = _arg("--out", os.path.join(_ROOT, TITLE + ".mp4"))
THEME_ARG = _arg("--theme", None)
SCENE_ARG = _arg("--scene", None)
PALETTE_ARG = _arg("--palette", None)
PARTICLES_ARG = _arg("--particles", None)
FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")

W, H, FPS, SCALE = 320, 180, 30, 4
OUT_W, OUT_H = W * SCALE, H * SCALE

font8 = ImageFont.truetype(os.path.join(FONT_DIR, 'PressStart2P-Regular.ttf'), 8)
font16 = ImageFont.truetype(os.path.join(FONT_DIR, 'PressStart2P-Regular.ttf'), 16)
AR_PATH = os.path.join(FONT_DIR, 'Amiri-Regular.ttf')
if not os.path.exists(AR_PATH):
    AR_PATH = r"C:\Windows\Fonts\segoeui.ttf"
font_ar = ImageFont.truetype(AR_PATH, 14)
font_ar_end = ImageFont.truetype(AR_PATH, 22)

# high-resolution text layer (drawn after the pixel scenery is upscaled)
_SEGOE = r"C:\Windows\Fonts\segoeui.ttf" if os.path.exists(r"C:\Windows\Fonts\segoeui.ttf") else os.path.join(FONT_DIR, "PressStart2P-Regular.ttf")
f_lyric_hi = ImageFont.truetype(_SEGOE, 34)
_GEORGIA_I = r"C:\Windows\Fonts\georgiai.ttf"
_GEO_FALLBACK2 = _GEORGIA_I if os.path.exists(_GEORGIA_I) else os.path.join(FONT_DIR, "Silkscreen-Regular.ttf")
if not os.path.exists(_GEO_FALLBACK2):
    _GEO_FALLBACK2 = os.path.join(FONT_DIR, "PressStart2P-Regular.ttf")
f_trans_hi = ImageFont.truetype(_GEO_FALLBACK2, 22)
font_ar_hi = ImageFont.truetype(AR_PATH, 44)
font_ar_end = ImageFont.truetype(AR_PATH, 52)
f_head_hi = ImageFont.truetype(os.path.join(FONT_DIR, 'PressStart2P-Regular.ttf'), 16)
f_intro_hi = ImageFont.truetype(os.path.join(FONT_DIR, 'PressStart2P-Regular.ttf'), 64)
f_intro_sub = ImageFont.truetype(os.path.join(FONT_DIR, 'PressStart2P-Regular.ttf'), 20)
_GEO2 = r"C:\Windows\Fonts\georgia.ttf" if os.path.exists(r"C:\Windows\Fonts\georgia.ttf") else os.path.join(FONT_DIR, "Silkscreen-Regular.ttf")
f_end_hi = ImageFont.truetype(_GEO2, 60)

# Equalizer colours are fixed high-contrast cyan/mint so the bars stand out
# from the warm kampung dusk background instead of blending into the palette.
SPECTRUM_A = (64, 232, 255)
SPECTRUM_B = (205, 255, 225)

# Large opening title card (seconds): fades in, holds, then clears before the
# first sung line so it never fights the karaoke lyrics.
INTRO_TITLE_IN = 0.4
INTRO_TITLE_HOLD = 5.0
INTRO_TITLE_OUT = 6.5

# ---------------------------------------------------------------- analysis
y, sr = librosa.load(AUDIO, sr=22050, mono=True)
DUR = len(y) / sr
_tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
BPM = float(np.atleast_1d(_tempo)[0])
_rms = librosa.feature.rms(y=y)[0]
ENERGY = float(np.median(_rms) / (np.percentile(_rms, 95) + 1e-9))
CENTROID = float(np.mean(librosa.feature.spectral_centroid(y=y, sr=sr)))
BRIGHT = min(1.0, CENTROID / 3500.0)
_chroma = librosa.feature.chroma_cqt(y=y, sr=sr).mean(axis=1)
_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def _key_score(profile):
    return max(float(np.corrcoef(_chroma, np.roll(profile, k))[0, 1]) for k in range(12))


IS_MINOR = _key_score(_MINOR) > _key_score(_MAJOR)
SEED = int(hashlib.sha1(
    f"{os.path.basename(SONG)}|{BPM:.0f}|{ENERGY:.2f}".encode()).hexdigest()[:8], 16)


BASE_PALETTES = {
    "night": {"sky_top": (10, 10, 28), "sky_mid": (26, 20, 52), "sky_low": (48, 36, 72),
              "horizon_far": (28, 20, 44), "horizon_near": (12, 9, 20),
              "accent": (255, 120, 170), "lyric": (214, 210, 230), "sung": (255, 214, 120)},
    "dusk": {"sky_top": (18, 12, 30), "sky_mid": (52, 30, 50), "sky_low": (110, 62, 60),
             "horizon_far": (44, 26, 40), "horizon_near": (16, 10, 18),
             "accent": (255, 170, 110), "lyric": (232, 220, 224), "sung": (255, 220, 140)},
    "rain": {"sky_top": (8, 10, 16), "sky_mid": (18, 22, 32), "sky_low": (30, 36, 50),
             "horizon_far": (20, 24, 34), "horizon_near": (9, 11, 16),
             "accent": (140, 180, 255), "lyric": (210, 216, 228), "sung": (255, 204, 146)},
    "ember": {"sky_top": (16, 8, 20), "sky_mid": (44, 18, 34), "sky_low": (96, 44, 40),
              "horizon_far": (38, 18, 28), "horizon_near": (14, 8, 12),
              "accent": (255, 140, 90), "lyric": (228, 214, 216), "sung": (255, 200, 120)},
    "violet": {"sky_top": (12, 10, 30), "sky_mid": (34, 22, 58), "sky_low": (64, 44, 92),
               "horizon_far": (32, 22, 50), "horizon_near": (12, 9, 20),
               "accent": (190, 120, 255), "lyric": (220, 214, 236), "sung": (255, 206, 150)},
    "kampung": {"sky_top": (20, 16, 42), "sky_mid": (66, 38, 58), "sky_low": (156, 88, 60),
                "horizon_far": (44, 44, 36), "horizon_near": (16, 15, 12),
                "accent": (255, 178, 96), "lyric": (246, 230, 206), "sung": (255, 208, 120)},
}

# Named theme presets: `--theme kampung` sets scene + palette + particles together.
THEME_PRESETS = {
    "kampung": {"scene": "kampung", "palette": "kampung", "particles": "fireflies"},
}
# Strong lyric/title clues override the mood-derived scene so the background
# follows what the song is about, not only its tempo.
THEME_KEYWORDS = {
    "kampung": ("kampung", "balik kampung", "kampung halaman", "desa", "sawah",
                "padi", "ladang", "kebun", "tanah air", "kampungku"),
}
KAMPUNG_CONTEXT = ("pulang", "asal", "halaman", "tanah", "desa", "kampung")


def _rotate(rgb, deg):
    import colorsys
    r, g, b = [c / 255 for c in rgb]
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    r, g, b = colorsys.hls_to_rgb((h + deg / 360.0) % 1.0, l, s)
    return (int(r * 255), int(g * 255), int(b * 255))


MOOD_SCENES = {
    "melancholic": ["hills", "waves"],
    "dreamy": ["dunes", "waves"],
    "nostalgic": ["hills", "forest"],
    "hopeful": ["dunes", "forest"],
    "energetic": ["city"],
}
MOOD_PARTICLES = {
    "melancholic": ["rain", "snow"],
    "dreamy": ["stars", "bubbles"],
    "nostalgic": ["petals", "dust"],
    "hopeful": ["fireflies", "stars"],
    "energetic": ["dust", "embers"],
}
MOOD_PALETTES = {
    "melancholic": "rain", "dreamy": "violet", "nostalgic": "dusk",
    "hopeful": "night", "energetic": "ember",
}
REG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "theme_registry.json")


def load_registry():
    if os.path.exists(REG_PATH):
        try:
            with open(REG_PATH, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_registry(reg):
    with open(REG_PATH, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=1)


def derive_theme():
    rng = random.Random(SEED)
    speed = round(0.6 + BPM / 160.0, 2)
    if BPM < 80:
        mood = "melancholic" if IS_MINOR else "dreamy"
    elif BPM < 110:
        mood = "nostalgic" if IS_MINOR else "hopeful"
    else:
        mood = "energetic"
    reg = load_registry()
    me = os.path.basename(SONG)
    others = [e for k, e in reg.items() if k != me]
    used_pairs = {(e.get("scene"), e.get("particles")) for e in others}
    used_pals = {e.get("palette") for e in others}
    hint = THEME_ARG or detect_theme_hint()
    preset = THEME_PRESETS.get(hint, {}) if hint else {}
    forced_scene = SCENE_ARG or preset.get("scene")
    forced_pal = PALETTE_ARG or preset.get("palette")
    forced_particles = PARTICLES_ARG or preset.get("particles")
    if forced_scene:
        scene = forced_scene
        particles = forced_particles or ("fireflies" if scene == "kampung"
                                         else rng.choice(MOOD_PARTICLES[mood]))
    else:
        pairs = [(s, p) for s in MOOD_SCENES[mood] for p in MOOD_PARTICLES[mood]
                 if (s, p) not in used_pairs]
        if not pairs:
            pairs = [(s, p) for s in MOOD_SCENES[mood] for p in MOOD_PARTICLES[mood]]
        scene, particles = rng.choice(sorted(pairs))
        if forced_particles:
            particles = forced_particles
    pref = MOOD_PALETTES[mood]
    if forced_pal:
        pal_name = forced_pal
    elif scene == "kampung":
        pal_name = "kampung"
    else:
        pal_name = pref if pref not in used_pals else next(
            (p for p in BASE_PALETTES if p not in used_pals), pref)
    reg[me] = {"scene": scene, "particles": particles, "palette": pal_name, "mood": mood}
    save_registry(reg)
    rot = rng.uniform(-14, 14)
    pal_base = BASE_PALETTES[pal_name]
    palette = {k: list(_rotate(v, rot)) for k, v in pal_base.items()}
    theme = {
        "mood": mood,
        "bpm": round(BPM, 1),
        "minor": bool(IS_MINOR),
        "brightness": round(BRIGHT, 2),
        "energy": round(ENERGY, 2),
        "scene": scene,
        "particles": particles,
        "palette_name": pal_name,
        "speed": speed,
        "celestial": {
            "type": "moon" if (IS_MINOR or BRIGHT < 0.4) else "sun",
            "x": rng.randint(48, W - 64),
            "y": rng.randint(18, 44),
            "r": rng.randint(8, 13),
        },
        "palette": palette,
        "seed": SEED,
    }
    return theme


THEME_PATH = os.path.splitext(SONG)[0] + ".theme.json"


def detect_theme_hint():
    """Infer a named theme from the title and lyric text (not just audio mood)."""
    parts = [TITLE]
    timing = os.path.splitext(SONG)[0] + ".timing.json"
    if os.path.exists(timing):
        try:
            with open(timing, encoding="utf-8") as f:
                parts += [ln.get("text", "") for ln in json.load(f).get("lines", [])]
        except Exception:
            pass
    lyrics_txt = os.path.splitext(SONG)[0] + ".lyrics.txt"
    if os.path.exists(lyrics_txt):
        try:
            parts.append(open(lyrics_txt, encoding="utf-8-sig").read())
        except Exception:
            pass
    text = " ".join(parts).lower()
    if "kampung" in text:
        return "kampung"
    # "Pulang" / "balik kampung" (returning home) implies kampung even when the
    # word "kampung" never appears in the title or lyrics.
    if any(k in text for k in ("pulang", "balik kampung", "kampung halaman")):
        return "kampung"
    return None


def apply_theme_override(theme, preset, scene=None, palette=None, particles=None):
    if preset:
        if preset not in THEME_PRESETS:
            raise SystemExit(f"unknown --theme {preset!r} (available: {', '.join(THEME_PRESETS)})")
        spec = THEME_PRESETS[preset]
        scene = scene or spec["scene"]
        palette = palette or spec["palette"]
        particles = particles or spec["particles"]
        theme["theme"] = preset
    if scene:
        theme["scene"] = scene
    if palette:
        if palette not in BASE_PALETTES:
            raise SystemExit(f"unknown --palette {palette!r} (available: {', '.join(BASE_PALETTES)})")
        rot = random.Random(SEED).uniform(-14, 14)
        theme["palette"] = {k: list(_rotate(v, rot)) for k, v in BASE_PALETTES[palette].items()}
        theme["palette_name"] = palette
    if particles:
        theme["particles"] = particles
    return theme


if os.path.exists(THEME_PATH) and "--force-theme" not in sys.argv:
    with open(THEME_PATH, encoding="utf-8") as f:
        THEME = json.load(f)
    _hint = detect_theme_hint()
    _override = THEME_ARG or _hint
    # Re-apply only when the requested theme actually differs from the cached one,
    # so a cache hit is not rewritten on every run.
    _want = THEME_PRESETS.get(_override, {}) if _override else {}
    _changed = (SCENE_ARG and THEME.get("scene") != SCENE_ARG) or \
               (PALETTE_ARG and THEME.get("palette_name") != PALETTE_ARG) or \
               (PARTICLES_ARG and THEME.get("particles") != PARTICLES_ARG) or \
               (_want and (THEME.get("scene") != _want.get("scene") or
                           THEME.get("particles") != _want.get("particles") or
                           THEME.get("theme") != _override))
    if _changed:
        THEME = apply_theme_override(THEME, _override, SCENE_ARG, PALETTE_ARG, PARTICLES_ARG)
        with open(THEME_PATH, "w", encoding="utf-8") as f:
            json.dump(THEME, f, ensure_ascii=False, indent=1)
    elif _override and not THEME.get("theme"):
        THEME["theme"] = _override
        with open(THEME_PATH, "w", encoding="utf-8") as f:
            json.dump(THEME, f, ensure_ascii=False, indent=1)
else:
    THEME = derive_theme()
    THEME = apply_theme_override(THEME, THEME_ARG or detect_theme_hint(),
                                 SCENE_ARG, PALETTE_ARG, PARTICLES_ARG)
    with open(THEME_PATH, "w", encoding="utf-8") as f:
        json.dump(THEME, f, ensure_ascii=False, indent=1)

PAL = {k: tuple(v) for k, v in THEME["palette"].items()}
# Karaoke mode flag – if present, all lyric lines are drawn with progressive word highlighting.
KARAOKE = "--karaoke" in sys.argv

if "--theme-only" in sys.argv:
    print(json.dumps(THEME, ensure_ascii=False, indent=1))
    sys.exit(0)

# ---------------------------------------------------------------- timing
TIMING = os.path.splitext(SONG)[0] + ".timing.json"
LINES, WORD_TIMES = [], {}
if os.path.exists(TIMING):
    with open(TIMING, encoding="utf-8") as f:
        _data = json.load(f)
    for _ln in _data["lines"]:
        LINES.append((_ln["start"], _ln["end"], _ln["text"]))
        for i, w in enumerate(_ln["words"]):
            WORD_TIMES[(round(_ln["start"], 2), i)] = (w["start"], w["end"])

END_CARD_START = max((LINES[-1][1] + 3.0) if LINES else DUR - 16, DUR - 16)

TRANSLATIONS = []
_tr = os.path.splitext(SONG)[0] + ".translations.txt"
# English translations only for non-English/Malay songs (non-Latin lyric script).
_needs_translation = any(any(ord(ch) > 0x2FF for ch in ln[2]) for ln in LINES)
if os.path.exists(_tr) and _needs_translation:
    with open(_tr, encoding="utf-8") as f:
        TRANSLATIONS = [ln.strip() for ln in f if ln.strip()]

# ---------------------------------------------------------------- audio envelopes
_S = np.abs(librosa.stft(y, n_fft=1024, hop_length=512))
_freqs = librosa.fft_frequencies(sr=sr, n_fft=1024)
_stft_t = librosa.frames_to_time(np.arange(_S.shape[1]), sr=sr, hop_length=512)
_ft = np.arange(int(DUR * FPS)) / FPS
_idx = np.clip(np.searchsorted(_stft_t, _ft), 0, _S.shape[1] - 1)
_edges = np.geomspace(60, 9000, 11)
BANDS = np.zeros((len(_ft), 10), dtype=np.float32)
for _b in range(10):
    _m = (_freqs >= _edges[_b]) & (_freqs < _edges[_b + 1])
    _v = _S[_m].mean(axis=0)[_idx]
    BANDS[:, _b] = _v / (np.percentile(_v, 95) + 1e-9)
np.clip(BANDS, 0, 1, out=BANDS)


def lerp(a, b, f):
    return tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))


def is_arabic(text):
    return any("\u0600" <= ch <= "\u06FF" for ch in text)


def shape_ar(text):
    import arabic_reshaper
    from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(text))


# ---------------------------------------------------------------- background
def make_bg():
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for yy in range(H):
        if yy < H * 0.5:
            c = lerp(PAL["sky_top"], PAL["sky_mid"], yy / (H * 0.5))
        else:
            c = lerp(PAL["sky_mid"], PAL["sky_low"], (yy - H * 0.5) / (H * 0.5))
        d.line([(0, yy), (W, yy)], fill=c)

    cel = THEME["celestial"]
    cx, cy, r = cel["x"], cel["y"], cel["r"]
    cel_col = (246, 238, 214) if cel["type"] == "moon" else (255, 226, 160)
    base = img.load()
    for yy in range(max(0, cy - r - 16), min(H, cy + r + 17)):
        for xx in range(max(0, cx - r - 16), min(W, cx + r + 17)):
            dist = math.hypot(xx - cx, yy - cy)
            if dist <= r:
                f = 1.0
            elif dist <= r + 16:
                f = math.exp(-(dist - r) / 5.0) * 0.45
            else:
                continue
            c = base[xx, yy]
            base[xx, yy] = tuple(int(c[i] + (cel_col[i] - c[i]) * f) for i in range(3))
    if cel["type"] == "moon":
        rng = random.Random(SEED + 5)
        for _ in range(4):
            ox, oy = rng.randint(-r // 2, r // 2), rng.randint(-r // 2, r // 2)
            rr = rng.randint(1, 2)
            d.ellipse([cx + ox - rr, cy + oy - rr, cx + ox + rr, cy + oy + rr],
                      fill=lerp(cel_col, PAL["horizon_far"], 0.35))

    mask = horizon_mask()
    img = Image.alpha_composite(img.convert("RGBA"), mask).convert("RGB")
    return img


def horizon_mask():
    scene, rng = THEME["scene"], random.Random(SEED + 2)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    far, near = tuple(PAL["horizon_far"]) + (255,), tuple(PAL["horizon_near"]) + (255,)
    if scene == "hills":
        for x in range(W):
            hy = 140 + int(5 * math.sin(x * 0.05 + 1.3) + 3 * math.sin(x * 0.013))
            d.line([(x, hy), (x, H)], fill=far)
        for x in range(W):
            hy = 154 + int(4 * math.sin(x * 0.07 + 4) + 2 * math.sin(x * 0.02 + 2))
            d.line([(x, hy), (x, H)], fill=near)
    elif scene == "dunes":
        for x in range(W):
            hy = 138 + int(9 * math.sin(x * 0.02 + 2) + 4 * math.sin(x * 0.011))
            d.line([(x, hy), (x, H)], fill=far)
        for x in range(W):
            hy = 152 + int(7 * math.sin(x * 0.03 + 5) + 3 * math.sin(x * 0.017 + 1))
            d.line([(x, hy), (x, H)], fill=near)
    elif scene == "city":
        x = 0
        while x < W:
            bw, bh = rng.randint(14, 30), rng.randint(24, 60)
            d.rectangle([x, H - 40 - bh, x + bw, H], fill=far)
            for wy in range(H - 38 - bh, H - 8, 8):
                for wx in range(x + 3, x + bw - 3, 6):
                    if rng.random() < 0.35:
                        d.point((wx, wy), fill=tuple(PAL["accent"]) + (180,))
            x += bw + rng.randint(2, 8)
        d.rectangle([0, H - 40, W, H], fill=near)
    elif scene == "forest":
        for x in range(-10, W + 10, 18):
            h, w = rng.randint(22, 44), rng.randint(10, 16)
            d.polygon([(x, 152), (x + w, 152), (x + w // 2, 152 - h)], fill=far)
        for x in range(-6, W + 10, 12):
            h, w = rng.randint(10, 24), rng.randint(6, 10)
            d.polygon([(x, 166), (x + w, 166), (x + w // 2, 166 - h)], fill=near)
        d.rectangle([0, 165, W, H], fill=near)
    elif scene == "kampung":
        # Hometown at dusk: gentle padi hills, a row of kampung houses with
        # lit windows, a surau dome and minaret, coconut palms in the foreground.
        for x in range(W):
            hy = 132 + int(5 * math.sin(x * 0.035 + 0.8) + 3 * math.sin(x * 0.011))
            d.line([(x, hy), (x, H)], fill=lerp(PAL["horizon_far"], PAL["sky_low"], 0.35) + (255,))
        # palm tree silhouettes on the far hills (two or three per hill)
        for px in (18, 42, 232, 258, 292):
            base_y = 132 + int(5 * math.sin(px * 0.035 + 0.8) + 3 * math.sin(px * 0.011))
            trunk = lerp(PAL["horizon_near"], PAL["sky_top"], 0.25)
            for k in range(14):
                d.point((px + (k // 5), base_y - k), fill=trunk)
                d.point((px + (k // 5) + 1, base_y - k), fill=trunk)
            top = (px + 2, base_y - 14)
            for ang in (-2.6, -2.1, -1.6, -1.1, -0.6, 0.5):
                for r in range(3, 9):
                    fx = int(top[0] + math.cos(ang) * r)
                    fy = int(top[1] + math.sin(ang) * r * 0.55 + r * r * 0.035)
                    d.point((fx, fy), fill=trunk)
        # kampung houses on the near ground, with zinc/thatched roofs
        x = 4
        while x < W - 14:
            hw, hh = rng.randint(14, 22), rng.randint(8, 13)
            base = 158
            wall = lerp(PAL["horizon_near"], (92, 64, 44), 0.45)
            roof = lerp(PAL["horizon_near"], (140, 70, 48), 0.55)
            d.rectangle([x, base - hh, x + hw, base], fill=wall)
            d.polygon([(x - 2, base - hh), (x + hw + 2, base - hh),
                       (x + hw // 2, base - hh - rng.randint(5, 8))], fill=roof)
            # lit window(s)
            for wx in (x + 3, x + hw - 6):
                if wx + 3 < x + hw:
                    d.rectangle([wx, base - hh + 3, wx + 3, base - hh + 6],
                                fill=lerp(PAL["accent"], (255, 236, 170), rng.random() * 0.5))
            x += hw + rng.randint(3, 8)
        # surau dome + minaret near the centre-left
        sx, sb = 96, 158
        d.rectangle([sx - 9, sb - 12, sx + 9, sb], fill=lerp(PAL["horizon_near"], (78, 70, 60), 0.5))
        d.ellipse([sx - 8, sb - 19, sx + 8, sb - 5], fill=lerp(PAL["accent"], (220, 190, 130), 0.35))
        d.line([(sx, sb - 22), (sx, sb - 19)], fill=PAL["sung"])
        d.rectangle([sx + 12, sb - 20, sx + 15, sb], fill=lerp(PAL["horizon_near"], (78, 70, 60), 0.5))
        d.polygon([(sx + 11, sb - 20), (sx + 16, sb - 20), (sx + 13, sb - 25)],
                  fill=lerp(PAL["accent"], (220, 190, 130), 0.35))
        # foreground ground band
        d.rectangle([0, 158, W, H], fill=near)
        # low fence posts along the ground
        for fx in range(0, W, 10):
            d.line([(fx, 160), (fx, 164)], fill=lerp(near, PAL["sky_low"], 0.35))
            d.line([(fx, 161), (fx + 10, 161)], fill=lerp(near, PAL["sky_low"], 0.25))
    return img.filter(ImageFilter.GaussianBlur(0.4)) if False else img


BG = make_bg()

_rng = random.Random(SEED + 3)
PARTICLES = [(_rng.randint(0, W - 1), _rng.randint(0, H - 1),
              _rng.uniform(0, math.tau), _rng.uniform(0.5, 1.5)) for _ in range(70)]


def draw_waves(d, t):
    for row in range(5):
        ybase = 140 + row * 8
        c = lerp(PAL["horizon_far"], PAL["horizon_near"], row / 4)
        for x in range(W):
            yy = ybase + int(2 * math.sin(x * 0.08 + t * THEME["speed"] * (1 + row * 0.3) + row))
            d.point((x, yy), fill=c)


def draw_particles(d, t):
    kind, sp = THEME["particles"], THEME["speed"]
    if kind == "stars":
        for (x, y, ph, v) in PARTICLES[:50]:
            b = 0.5 + 0.5 * math.sin(t * sp * v * 2 + ph)
            c = lerp(PAL["horizon_far"], (255, 255, 255), b)
            d.point((x, y), fill=c)
            if b > 0.9:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    d.point((x + dx, y + dy), fill=c)
    elif kind == "rain":
        for (x, yy, ph, v) in PARTICLES:
            y = int((yy + t * 60 * v) % (H + 10))
            d.line([(x, y), (x - 1, y - 3)], fill=PAL["lyric"])
    elif kind == "fireflies":
        for (x, yy, ph, v) in PARTICLES[:22]:
            fx = int(x + 7 * math.sin(t * 0.6 * v + ph))
            fy = int(yy + 5 * math.sin(t * 0.45 * v + ph * 2))
            b = 0.5 + 0.5 * math.sin(t * 2.2 * sp * v + ph)
            c = lerp(PAL["accent"], (255, 244, 190), b)
            d.rectangle([fx - 1, fy - 1, fx + 1, fy + 1], fill=c)
            if b > 0.55:
                halo = lerp(PAL["sky_mid"], c, 0.45)
                for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2)):
                    d.point((fx + dx, fy + dy), fill=halo)
    elif kind == "petals":
        for (x, yy, ph, v) in PARTICLES[:40]:
            y = int((yy + t * 14 * v) % H)
            xx = int((x + 9 * math.sin(t * 0.9 * v + ph) + t * 7 * v) % W)
            c = lerp(PAL["sung"], PAL["accent"], (math.sin(ph + t * v) + 1) / 2)
            if int(t * 2 * v + ph) % 2 == 0:
                d.rectangle([xx, y, xx + 1, y], fill=c)
            else:
                d.rectangle([xx, y, xx, y + 1], fill=c)
    elif kind == "snow":
        for (x, yy, ph, v) in PARTICLES[:55]:
            y = int((yy + t * 18 * v) % H)
            xx = int((x + 4 * math.sin(t * 0.6 * v + ph)) % W)
            d.point((xx, y), fill=(230, 236, 246))
    elif kind == "embers":
        for (x, yy, ph, v) in PARTICLES[:30]:
            y = int((yy - t * 22 * v) % H)
            xx = int((x + 3 * math.sin(t * 1.1 * v + ph)) % W)
            b = 0.5 + 0.5 * math.sin(t * 3 * v + ph)
            c = lerp(PAL["accent"], (255, 210, 140), b)
            d.point((xx, y), fill=c)
            if b > 0.8:
                d.point((xx, y - 1), fill=lerp(c, PAL["sky_mid"], 0.4))
    elif kind == "bubbles":
        for (x, yy, ph, v) in PARTICLES[:30]:
            y = int((yy - t * 10 * v) % H)
            xx = int((x + 5 * math.sin(t * 0.5 * v + ph)) % W)
            r = 1 + int(v)
            d.ellipse([xx - r, y - r, xx + r, y + r],
                      outline=lerp(PAL["accent"], PAL["lyric"], 0.4))
    else:  # dust
        for (x, yy, ph, v) in PARTICLES[:45]:
            xx = int((x + t * 6 * v + 3 * math.sin(ph + t)) % W)
            y = int((yy + t * 4 * v) % H)
            b = 0.4 + 0.4 * math.sin(t * 1.3 * v + ph)
            d.point((xx, y), fill=lerp(PAL["sky_low"], PAL["lyric"], b))


def draw_bars(d, t):
    fi = min(int(t * FPS), len(BANDS) - 1)
    x0, y0 = W // 2 - 38, H - 16
    for b in range(10):
        h = int(BANDS[fi, b] * 12)
        c = lerp(SPECTRUM_A, SPECTRUM_B, b / 9)
        d.rectangle([x0 + b * 8, y0 - h, x0 + b * 8 + 5, y0], fill=c)


def wrap_measured_hi(words, font, max_px):
    rows, cur, curw = [], [], 0
    space = font.getlength(" ")
    for w in words:
        ww = font.getlength(w)
        add = ww if not cur else ww + space
        if cur and curw + add > max_px:
            rows.append(cur)
            cur, curw = [w], ww
        else:
            cur.append(w)
            curw += add
    if cur:
        rows.append(cur)
    return rows


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from karaoke import karaoke_window  # noqa: E402


def draw_lyric(layer, idx, t, ls, le, text, cy=392, dim=1.0):
    # dim < 1: a neighbouring karaoke line - unsung colour, reduced opacity.
    if dim >= 1.0 and (t < ls or t > le):
        return
    dl = ImageDraw.Draw(layer)
    p = min(1.0, max(0.0, (t - ls) / max(le - ls, 0.01)))
    alpha = int(255 * dim)
    if is_arabic(text):
        rows = wrap_measured_hi(text.split(), font_ar_hi, OUT_W - 300)
        y = cy - (len(rows) * 64) // 2
        for row in rows:
            disp = shape_ar(" ".join(row))
            tw = font_ar_hi.getlength(disp)
            x = (OUT_W - tw) / 2
            dl.text((x + 2, y + 3), disp, font=font_ar_hi, fill=(6, 5, 12, alpha))
            c = PAL["lyric"] if dim < 1.0 else lerp(PAL["lyric"], PAL["sung"], p)
            dl.text((x, y), disp, font=font_ar_hi, fill=c + (alpha,))
            y += 64
        if dim >= 1.0:
            draw_translation(dl, idx, y + 4)
        return
    words = text.split()
    rows = wrap_measured_hi(words, f_lyric_hi, OUT_W - 300)
    y0 = cy - (len(rows) * 46) // 2
    wi = 0
    key = round(ls, 2)
    for ri, row in enumerate(rows):
        row_w = sum(f_lyric_hi.getlength(w) for w in row) + f_lyric_hi.getlength(" ") * (len(row) - 1)
        x = (OUT_W - row_w) / 2
        y = y0 + ri * 46
        for w in row:
            wt = WORD_TIMES.get((key, wi))
            if wt:
                ws, we = wt
                if t >= we:
                    c = PAL["sung"]
                elif t <= ws:
                    c = PAL["lyric"]
                else:
                    c = lerp(PAL["lyric"], PAL["sung"], (t - ws) / max(we - ws, 0.01))
            else:
                c = lerp(PAL["lyric"], PAL["sung"], p)
            if dim < 1.0:
                c = PAL["lyric"]
            dl.text((x + 2, y + 3), w, font=f_lyric_hi, fill=(6, 5, 12, alpha))
            dl.text((x, y), w, font=f_lyric_hi, fill=c + (alpha,))
            x += f_lyric_hi.getlength(w) + f_lyric_hi.getlength(" ")
            wi += 1
    if dim >= 1.0:
        draw_translation(dl, idx, y0 + len(rows) * 46 + 8)


def draw_translation(dl, idx, y):
    if idx >= len(TRANSLATIONS):
        return
    rows = wrap_measured_hi(TRANSLATIONS[idx].split(), f_trans_hi, OUT_W - 360)
    for row in rows:
        disp = " ".join(row)
        tw = f_trans_hi.getlength(disp)
        dl.text(((OUT_W - tw) / 2, y), disp, font=f_trans_hi, fill=(176, 182, 196, 225))
        y += 30


def _artist_in_title():
    # Titles like "DRTSP - Pulang" already carry the artist name; don't print
    # "DRTSP" a second time under the header or on the end card.
    return TITLE.upper().startswith("DRTSP")


def draw_header(layer):
    dl = ImageDraw.Draw(layer)
    tw = f_head_hi.getlength(TITLE)
    y = 28 if _artist_in_title() else 20
    dl.text(((OUT_W - tw) / 2, y), TITLE, font=f_head_hi,
            fill=lerp(PAL["lyric"], PAL["sky_mid"], 0.45) + (160,))
    if not _artist_in_title():
        aw = f_head_hi.getlength("DRTSP")
        dl.text(((OUT_W - aw) / 2, 46), "DRTSP", font=f_head_hi,
                fill=lerp(PAL["lyric"], PAL["sky_mid"], 0.55) + (130,))


def draw_intro_title(layer, t):
    """Large pixel title card at the start of the full video."""
    if t < INTRO_TITLE_IN or t > INTRO_TITLE_OUT:
        return
    a = min(1.0, (t - INTRO_TITLE_IN) / 0.6, (INTRO_TITLE_OUT - t) / 1.5)
    if a <= 0:
        return
    dl = ImageDraw.Draw(layer)
    font = f_intro_hi
    max_w = OUT_W - 180
    if font.getlength(TITLE) > max_w:
        size = font.size
        while size > 24 and font.getlength(TITLE) > max_w:
            size -= 4
            font = ImageFont.truetype(os.path.join(FONT_DIR, 'PressStart2P-Regular.ttf'), size)
    tw = font.getlength(TITLE)
    x = (OUT_W - tw) / 2
    y = 236
    pad_x, pad_y = 46, 34
    dl.rounded_rectangle([x - pad_x, y - pad_y, x + tw + pad_x, y + font.size + pad_y],
                         radius=12, fill=(8, 6, 18, int(150 * a)))
    dl.line([(x, y - 14), (x + tw, y - 14)], fill=PAL["sung"] + (int(210 * a),), width=4)
    dl.line([(x, y + font.size + 12), (x + tw, y + font.size + 12)],
            fill=PAL["sung"] + (int(210 * a),), width=4)
    dl.text((x + 5, y + 6), TITLE, font=font, fill=(6, 5, 12, int(190 * a)))
    dl.text((x, y), TITLE, font=font,
            fill=lerp(PAL["lyric"], PAL["sung"], 0.55) + (int(255 * a),))
    sub = "LYRIC VIDEO"
    sw = f_intro_sub.getlength(sub)
    sy = y + font.size + 34
    dl.text(((OUT_W - sw) / 2 + 2, sy + 3), sub, font=f_intro_sub,
            fill=(6, 5, 12, int(170 * a)))
    dl.text(((OUT_W - sw) / 2, sy), sub, font=f_intro_sub,
            fill=PAL["sung"] + (int(235 * a),))


def draw_end_card(layer, t):
    if t < END_CARD_START:
        return
    a = min(1.0, (t - END_CARD_START) / 1.5)
    if a <= 0:
        return
    dl = ImageDraw.Draw(layer)
    if is_arabic(TITLE):
        font = font_ar_end
        lines = [shape_ar(TITLE)]
    else:
        font = f_end_hi
        lines, cur = [], ""
        for w in TITLE.split():
            cand = (cur + " " + w).strip()
            if font.getlength(cand) > OUT_W - 300 and cur:
                lines.append(cur)
                cur = w
            else:
                cur = cand
        if cur:
            lines.append(cur)
    lh = font.size + 20
    y = 340 - (len(lines) * lh) // 2
    c = lerp(PAL["sky_mid"], PAL["sung"], a)
    for ln in lines:
        tw = font.getlength(ln)
        x = (OUT_W - tw) / 2
        dl.text((x + 3, y + 4), ln, font=font, fill=(6, 5, 12, int(140 * a)))
        dl.text((x, y), ln, font=font, fill=c + (int(255 * a),))
        y += lh
    lw = 200 * a
    dl.line([(OUT_W / 2 - lw / 2, y + 8), (OUT_W / 2 + lw / 2, y + 8)],
            fill=PAL["sung"] + (int(140 * a),), width=2)
    if not _artist_in_title():
        aw = f_head_hi.getlength("DRTSP")
        dl.text(((OUT_W - aw) / 2, y + 20), "DRTSP", font=f_head_hi,
                fill=PAL["sung"] + (int(120 * a),))


def build_frame(t):
    img = BG.copy()
    d = ImageDraw.Draw(img)
    draw_particles(d, t)
    if THEME["scene"] == "waves":
        draw_waves(d, t)
    draw_bars(d, t)
    d.rectangle([8, H - 4, W - 8, H - 3], fill=lerp(PAL["horizon_near"], (255, 255, 255), 0.1))
    fw = int((W - 16) * min(1.0, t / DUR))
    if fw > 0:
        d.rectangle([8, H - 4, 8 + fw, H - 3], fill=PAL["accent"])
    img = img.resize((OUT_W, OUT_H), Image.NEAREST)

    layer = Image.new("RGBA", (OUT_W, OUT_H), (0, 0, 0, 0))
    draw_header(layer)
    draw_intro_title(layer, t)
    if KARAOKE:
        slots = {"prev": 272, "current": 392, "next": 512}
        for idx, role in karaoke_window([(ls, le) for ls, le, _ in LINES], t):
            ls, le, text = LINES[idx]
            live = role == "current" and ls <= t <= le
            draw_lyric(layer, idx, t, ls, le, text, cy=slots[role],
                       dim=1.0 if live else 0.38)
    else:
        for idx, (ls, le, text) in enumerate(LINES):
            if ls <= t <= le:
                draw_lyric(layer, idx, t, ls, le, text)
                break
    draw_end_card(layer, t)
    img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")

    if t < 1.0:
        img = Image.blend(Image.new("RGB", (OUT_W, OUT_H), (0, 0, 0)), img, t)
    elif t > DUR - 3.0:
        img = Image.blend(img, Image.new("RGB", (OUT_W, OUT_H), (0, 0, 0)),
                          max(0.0, (t - (DUR - 3.0)) / 3.0))
    return img


def render():
    total = int(DUR * FPS)
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    venc = (["-c:v", "h264_amf", "-b:v", "6M"] if "--gpu-encode" in sys.argv
            else ["-c:v", "libx264", "-preset", "medium", "-crf", "18"])
    cmd = [
        ffmpeg, "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{OUT_W}x{OUT_H}", "-r", str(FPS), "-i", "-",
        "-i", AUDIO,
        *venc, "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-shortest", OUT,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for i in range(total):
        proc.stdin.write(build_frame(i / FPS).tobytes())
        if i % 600 == 0:
            print(f"frame {i}/{total}", flush=True)
    proc.stdin.close()
    rc = proc.wait()
    print("ffmpeg exit:", rc)
    return rc


def stills():
    for t in [20, 37, 57, 90, 127, 150, 170]:
        build_frame(float(t)).save(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), f"px_still_{t:03d}.png"))
        print("saved still", t)


if __name__ == "__main__":
    if "--stills" in sys.argv:
        stills()
    else:
        sys.exit(render() or 0)
