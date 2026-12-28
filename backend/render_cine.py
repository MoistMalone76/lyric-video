# Cinematic lo-fi lyric video renderer (1280x720, 30 fps).
# Procedural painterly background, animated stars/clouds, beat-synced shimmer,
# serif lyrics with optional translation subtext, film grain, vignette.
import bisect
import json
import math
import os
import random
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
import imageio_ffmpeg


def _arg(name, default):
    if name in sys.argv:
        return sys.argv[sys.argv.index(name) + 1]
    return default


SONG = _arg("--song", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "songs", "Moon", "Moon.wav"))
# --instrumental replaces the played/analysed audio (karaoke backing track);
# timing and theme still come from SONG.
AUDIO = _arg("--instrumental", "") or SONG
OUT = _arg("--out", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "draft_moon_cine.mp4"))
TITLE = _arg("--title", "Moon")
KARAOKE = "--karaoke" in sys.argv
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from karaoke import karaoke_window  # noqa: E402
BG_IMAGE = _arg("--bg", "")
PALETTE_NAME = _arg("--palette", None)
SCENE = _arg("--scene", None)
if SCENE is None or PALETTE_NAME is None:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from song_analysis import analyze
    _feat = analyze(AUDIO)
    _mood = _feat["mood"]
    _srng = random.Random(os.path.basename(SONG))
    if SCENE is None:
        SCENE = _srng.choice({
            "melancholic": ["rain", "ocean", "vinyl"],
            "dreamy": ["moon", "watercolor", "glass"],
            "nostalgic": ["moon", "vinyl", "rooftop", "vhs"],
            "hopeful": ["moon", "ocean", "forest"],
            "energetic": ["rain", "rooftop", "comic", "vhs", "terminal"],
        }[_mood])
    if PALETTE_NAME is None:
        PALETTE_NAME = _srng.choice({
            "melancholic": ["rain", "indigo"],
            "dreamy": ["moonlit", "dusk"],
            "nostalgic": ["dusk", "indigo"],
            "hopeful": ["moonlit", "indigo"],
            "energetic": ["dusk", "rain", "indigo"],
        }[_mood])
    print(f"auto theme: mood={_mood} bpm={_feat['bpm']} scene={SCENE} palette={PALETTE_NAME}")
PROJ = os.path.dirname(SONG)
FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")

VERTICAL = "--vertical" in sys.argv
W, H = (1080, 1920) if VERTICAL else (1280, 720)
FPS = 30
ZW, ZH = (1152, 2048) if VERTICAL else (1440, 810)  # background canvas for zoom headroom
MOON_ZX, MOON_ZY = int(ZW * 0.72), int(ZH * 0.20)
MOON_R = 110 if VERTICAL else 62
# Layout anchors. Vertical keeps text clear of phone UI (top bar, bottom
# caption/actions, right-hand buttons): header low, lyrics/title centred,
# waveform/progress shifted up.
LYRIC_CY = H // 2 if VERTICAL else 392
TITLE_CY = (H // 2 - 40) if VERTICAL else 330
HEADER_Y = 210 if VERTICAL else 30
WAVE_Y = (H - 460) if VERTICAL else H - 78
PROGRESS_Y = (H - 400) if VERTICAL else H - 26
TEXT_PAD = 160 if VERTICAL else 260
TRANS_PAD = 200 if VERTICAL else 360

# ---------------------------------------------------------------- palettes
PALETTES = {
    "indigo": dict(
        sky=[(0.0, (8, 9, 24)), (0.42, (24, 20, 52)), (0.70, (48, 34, 66)),
             (0.88, (82, 56, 76)), (1.0, (96, 68, 82))],
        moon=(250, 236, 200), crater=(226, 210, 172),
        hill_far=(26, 18, 40), hill_near=(12, 9, 22), cloud=(120, 96, 140),
        unsung=(196, 188, 210), sung=(240, 198, 118),
        head=(168, 156, 196), gold=(214, 178, 108), shadow=(6, 5, 12),
        star=(226, 222, 250),
    ),
    "moonlit": dict(
        sky=[(0.0, (8, 15, 30)), (0.42, (19, 35, 58)), (0.70, (40, 54, 78)),
             (0.88, (92, 74, 86)), (1.0, (116, 88, 84))],
        moon=(252, 241, 214), crater=(230, 215, 184),
        hill_far=(22, 28, 44), hill_near=(9, 11, 19), cloud=(96, 116, 146),
        unsung=(212, 218, 228), sung=(250, 206, 132),
        head=(148, 170, 192), gold=(224, 182, 122), shadow=(5, 6, 12),
        star=(220, 230, 245),
    ),
    "dusk": dict(
        sky=[(0.0, (14, 10, 30)), (0.42, (46, 26, 52)), (0.70, (88, 48, 66)),
             (0.88, (138, 82, 74)), (1.0, (168, 108, 88))],
        moon=(255, 238, 200), crater=(232, 208, 166),
        hill_far=(36, 22, 42), hill_near=(15, 10, 20), cloud=(150, 106, 122),
        unsung=(224, 214, 224), sung=(255, 216, 130),
        head=(182, 152, 184), gold=(232, 188, 122), shadow=(8, 5, 12),
        star=(244, 236, 248),
    ),
    "rain": dict(
        sky=[(0.0, (7, 9, 16)), (1.0, (20, 22, 32))],
        moon=(255, 214, 160), crater=(220, 190, 150),
        hill_far=(20, 22, 30), hill_near=(10, 11, 16), cloud=(90, 100, 120),
        unsung=(206, 212, 224), sung=(255, 204, 146),
        head=(150, 164, 186), gold=(226, 186, 140), shadow=(5, 7, 12),
        star=(220, 228, 240),
    ),
}
for _p in PALETTES.values():
    _p.setdefault("sky_top", _p["sky"][0][1])
    _p.setdefault("sky_mid", _p["sky"][min(1, len(_p["sky"]) - 1)][1])
    _p.setdefault("sky_low", _p["sky"][min(3, len(_p["sky"]) - 1)][1])
    _p.setdefault("accent", _p["sung"])
    _p.setdefault("lyric", _p["unsung"])

P = PALETTES.get(PALETTE_NAME, PALETTES["moonlit"])


def song_duration():
    import soundfile as sf
    return sf.info(SONG).duration


def pick_font(candidates, size):
    for p in candidates:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size)


SERIF = [
    os.path.join(FONT_DIR, "Lora[wght].ttf"),
    os.path.join(FONT_DIR, "EBGaramond[wght].ttf"),
    r"C:\Windows\Fonts\georgia.ttf",
    r"C:\Windows\Fonts\constantia.ttf",
]
ARABIC = [
    os.path.join(FONT_DIR, "Amiri-Regular.ttf"),
    r"C:\Windows\Fonts\segoeui.ttf",
]

f_lyric = pick_font(SERIF, 58 if VERTICAL else 46)
f_ar = pick_font(ARABIC, 68 if VERTICAL else 52)
f_head = pick_font(SERIF, 30 if VERTICAL else 20)
f_trans = pick_font(SERIF, 36 if VERTICAL else 27)
f_end = pick_font(SERIF, 100 if VERTICAL else 84)
f_ar_end = pick_font(ARABIC, 100 if VERTICAL else 84)
f_end_sub = pick_font(SERIF, 60 if VERTICAL else 48)


def is_arabic(text):
    return any("\u0600" <= ch <= "\u06FF" or "\u0750" <= ch <= "\u077F" for ch in text)


def shape_arabic(text):
    import arabic_reshaper
    from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(text))


def lerp(a, b, f):
    return tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))


COL_UNSUNG = P["unsung"]
COL_SUNG = P["sung"]
COL_SHADOW = P["shadow"]
COL_HEAD = P["head"]
COL_GOLD = P["gold"]
COL_TRANS = (176, 182, 196)

# ---------------------------------------------------------------- timing
DUR = song_duration()


def load_timing():
    timing = os.path.splitext(SONG)[0] + ".timing.json"
    lines, word_times = [], {}
    if os.path.exists(timing):
        with open(timing, encoding="utf-8") as f:
            data = json.load(f)
        for ln in data["lines"]:
            lines.append({
                "start": ln["start"], "end": ln["end"], "text": ln["text"],
                "last_word_end": ln["words"][-1]["end"] if ln["words"] else ln["end"],
            })
            for i, w in enumerate(ln["words"]):
                word_times[(round(ln["start"], 2), i)] = (w["start"], w["end"])
    return lines, word_times


LINES, WORD_TIMES = load_timing()

TRANSLATIONS = []
_tr_path = os.path.splitext(SONG)[0] + ".translations.txt"
# English translations only for songs that are not English/Malay:
# i.e. only when the lyric uses a non-Latin script.
_needs_translation = any(any(ord(ch) > 0x2FF for ch in ln["text"]) for ln in LINES)
if os.path.exists(_tr_path) and _needs_translation:
    with open(_tr_path, encoding="utf-8") as f:
        TRANSLATIONS = [ln.strip() for ln in f if ln.strip()]

END_CARD_START = max(LINES[-1]["end"] + 3.0 if LINES else DUR - 16, DUR - 16)

# ---------------------------------------------------------------- audio analysis
try:
    import librosa
except ImportError:
    librosa = None

_y, _sr = None, None
BEATS = []
WAVE_MIN = np.array([])
WAVE_MAX = np.array([])
WAVE_RATE = 200.0
WAVE_NORM = 1.0
BASS_ENV = np.array([])

if librosa is not None:
    try:
        _y, _sr = librosa.load(AUDIO, sr=22050, mono=True)
        _tempo, _bt = librosa.beat.beat_track(y=_y, sr=_sr, units="time")
        BEATS = [float(b) for b in _bt]
    except Exception:
        BEATS = []

if _y is not None:
    # waveform buckets (5 ms min/max) for the ribbon
    hop = int(_sr * 0.005)
    n = len(_y) // hop * hop
    buckets = _y[:n].reshape(-1, hop)
    WAVE_MIN = buckets.min(axis=1)
    WAVE_MAX = buckets.max(axis=1)
    WAVE_RATE = _sr / hop
    WAVE_NORM = float(np.percentile(np.abs(_y), 99)) + 1e-9
    # low-band (bass) energy per video frame for the halo pulse
    S = np.abs(librosa.stft(_y, n_fft=1024, hop_length=512))
    freqs = librosa.fft_frequencies(sr=_sr, n_fft=1024)
    low = S[freqs < 180].mean(axis=0)
    times = librosa.frames_to_time(np.arange(S.shape[1]), sr=_sr, hop_length=512)
    ft = np.arange(int(DUR * FPS)) / FPS
    bass = np.interp(ft, times, low)
    BASS_ENV = np.clip(bass / (np.percentile(bass, 95) + 1e-9), 0, 1.5)


def beat_pulse(t):
    if not BEATS:
        return 0.0
    i = bisect.bisect_right(BEATS, t) - 1
    if i < 0:
        return 0.0
    return math.exp(-(t - BEATS[i]) * 4.0) * 0.6


# ---------------------------------------------------------------- background
def make_rain_background():
    rng = np.random.default_rng(9)
    ys = np.linspace(0, 1, ZH)
    top, bot = np.array((7, 9, 16)), np.array((20, 22, 32))
    col = top + ys[:, None] * (bot - top)
    img = np.repeat(col[:, None, :], ZW, axis=1)
    base = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).convert("RGBA")

    bokeh = Image.new("RGBA", (ZW, ZH), (0, 0, 0, 0))
    db = ImageDraw.Draw(bokeh)
    warm = [(255, 190, 120), (255, 150, 90), (250, 220, 160)]
    cool = [(120, 160, 255), (90, 120, 200), (150, 200, 230)]
    for _ in range(26):
        x, y = int(rng.integers(0, ZW)), int(rng.integers(int(ZH * 0.45), ZH))
        r = int(rng.integers(14, 46))
        c = warm[int(rng.integers(0, 3))] if rng.random() < 0.5 else cool[int(rng.integers(0, 3))]
        db.ellipse([x - r, y - r, x + r, y + r], fill=c + (int(rng.integers(26, 70)),))
    base = Image.alpha_composite(base, bokeh.filter(ImageFilter.GaussianBlur(18)))

    drops = Image.new("RGBA", (ZW, ZH), (0, 0, 0, 0))
    dd = ImageDraw.Draw(drops)
    for _ in range(90):
        x, y = int(rng.integers(0, ZW)), int(rng.integers(0, ZH))
        rw, rh = int(rng.integers(3, 7)), int(rng.integers(5, 12))
        dd.ellipse([x - rw, y - rh, x + rw, y + rh], fill=(190, 205, 225, 26))
        dd.ellipse([x - rw + 2, y - rh + 2, x - rw + 4, y - rh + 4], fill=(235, 242, 252, 60))
    base = Image.alpha_composite(base, drops)

    fog = Image.new("RGBA", (ZW, ZH), (0, 0, 0, 0))
    df = ImageDraw.Draw(fog)
    df.rectangle([0, 0, ZW, int(ZH * 0.12)], fill=(180, 190, 210, 26))
    df.rectangle([0, int(ZH * 0.94), ZW, ZH], fill=(180, 190, 210, 34))
    base = Image.alpha_composite(base, fog.filter(ImageFilter.GaussianBlur(30)))
    return base.convert("RGB")


def make_vinyl_background():
    base = Image.new("RGB", (ZW, ZH))
    d = ImageDraw.Draw(base)
    for yy in range(ZH):
        d.line([(0, yy), (ZW, yy)], fill=lerp(P["sky_top"], P["sky_mid"], yy / ZH))
    for r in range(240, 0, -12):
        a = (1 - r / 240) * 0.35
        d.ellipse([120 - r, 90 - r, 120 + r, 90 + r],
                  fill=lerp(P["sky_mid"], (255, 200, 130), a))
    cx, cy, rr = ZW // 2, int(ZH * 0.58), 210
    d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=(16, 14, 22))
    for g in range(rr - 10, 36, -14):
        d.ellipse([cx - g, cy - g, cx + g, cy + g], outline=(36, 32, 46))
    d.ellipse([cx - 36, cy - 36, cx + 36, cy + 36], fill=P["accent"])
    d.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=(16, 14, 22))
    d.line([(cx + rr - 30, cy - rr + 60), (cx + 70, cy - 30)], fill=(130, 126, 140), width=7)
    d.ellipse([cx + 58, cy - 42, cx + 82, cy - 18], fill=(170, 166, 180))
    return base.filter(ImageFilter.GaussianBlur(0.5))


def make_ocean_background():
    rng = np.random.default_rng(21)
    base = Image.new("RGB", (ZW, ZH))
    d = ImageDraw.Draw(base)
    horizon = int(ZH * 0.52)
    for yy in range(ZH):
        if yy < horizon:
            c = lerp(P["sky_top"], P["sky_mid"], yy / horizon)
        else:
            c = lerp(P["sky_mid"], P["hill_near"], (yy - horizon) / (ZH - horizon))
        d.line([(0, yy), (ZW, yy)], fill=c)
    mx = int(ZW * 0.5)
    for r in range(90, 0, -6):
        a = (1 - r / 90) * 0.4
        d.ellipse([mx - r, horizon // 2 - 34 - r, mx + r, horizon // 2 - 34 + r],
                  fill=lerp(P["sky_mid"], P["moon"], a))
    d.ellipse([mx - 24, horizon // 2 - 58, mx + 24, horizon // 2 - 10], fill=P["moon"])
    for yy in range(horizon, ZH, 4):
        f = 1 - (yy - horizon) / (ZH - horizon)
        w = int(34 * f + 6)
        x = mx + int(10 * math.sin(yy * 0.3))
        d.line([(x - w, yy), (x + w, yy)], fill=lerp(P["hill_near"], P["moon"], 0.55 * f))
    for _ in range(90):
        x, yy = int(rng.integers(0, ZW)), int(rng.integers(horizon + 6, ZH))
        w = int(rng.integers(10, 50))
        f = 1 - (yy - horizon) / (ZH - horizon)
        d.line([(x, yy), (x + w, yy)], fill=lerp(P["hill_near"], P["lyric"], 0.25 * f))
    return base.filter(ImageFilter.GaussianBlur(0.5))


def make_forest_background():
    rng = random.Random(31)
    base = Image.new("RGB", (ZW, ZH))
    d = ImageDraw.Draw(base)
    for yy in range(ZH):
        d.line([(0, yy), (ZW, yy)], fill=lerp(P["sky_top"], P["sky_mid"], yy / ZH))
    for yy in range(int(ZH * 0.45), int(ZH * 0.78)):
        f = math.sin((yy - ZH * 0.45) / (ZH * 0.33) * math.pi)
        d.line([(0, yy), (ZW, yy)], fill=lerp(P["sky_mid"], P["sky_low"], 0.35 * f))
    layers = [
        (lerp(P["hill_far"], P["sky_mid"], 0.45), 16, 250),
        (P["hill_far"], 11, 330),
        (P["hill_near"], 8, 430),
    ]
    for (col, count, hmax) in layers:
        for _ in range(count):
            x = rng.randint(-40, ZW + 20)
            h = rng.randint(hmax // 2, hmax)
            w = max(6, h // 7)
            d.polygon([(x - w, ZH), (x + w, ZH), (x, ZH - h)], fill=col)
            d.rectangle([x - 3, ZH - h // 3, x + 3, ZH], fill=col)
    return base.filter(ImageFilter.GaussianBlur(0.4))


def make_rooftop_background():
    rng = random.Random(41)
    base = Image.new("RGB", (ZW, ZH))
    d = ImageDraw.Draw(base)
    for yy in range(ZH):
        d.line([(0, yy), (ZW, yy)], fill=lerp(P["sky_top"], P["sky_mid"], yy / ZH))
    skyline = int(ZH * 0.62)
    x = 0
    while x < ZW:
        bw, bh = rng.randint(30, 80), rng.randint(60, 220)
        d.rectangle([x, skyline - bh, x + bw, skyline], fill=P["hill_far"])
        for wy in range(skyline - bh + 8, skyline - 6, 14):
            for wx in range(x + 6, x + bw - 6, 12):
                if rng.random() < 0.3:
                    d.point((wx, wy), fill=P["accent"])
        x += bw + rng.randint(4, 16)
    roof = int(ZH * 0.86)
    d.rectangle([0, roof, ZW, ZH], fill=P["hill_near"])
    d.line([(0, roof), (ZW, roof)], fill=lerp(P["hill_near"], P["sky_mid"], 0.5), width=3)
    for rx in range(30, ZW, 90):
        d.rectangle([rx, int(ZH * 0.80), rx + 4, roof], fill=P["hill_near"])
    d.line([(0, int(ZH * 0.80)), (ZW, int(ZH * 0.80))], fill=P["hill_near"], width=3)
    ax = int(ZW * 0.82)
    d.line([(ax, roof), (ax, int(ZH * 0.55))], fill=P["hill_near"], width=3)
    d.line([(ax - 18, int(ZH * 0.62)), (ax + 18, int(ZH * 0.62))], fill=P["hill_near"], width=2)
    d.line([(ax - 12, int(ZH * 0.68)), (ax + 12, int(ZH * 0.68))], fill=P["hill_near"], width=2)
    return base.filter(ImageFilter.GaussianBlur(0.4))


def make_vhs_background():
    rng = np.random.default_rng(51)
    ys = np.linspace(0, 1, ZH)
    col = np.array(P["sky_top"]) + ys[:, None] * (np.array(P["sky_low"]) - np.array(P["sky_top"]))
    img = np.repeat(col[:, None, :], ZW, axis=1)
    img += rng.normal(0, 6, img.shape)
    base = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).convert("RGB")
    d = ImageDraw.Draw(base)
    for yy in range(0, ZH, 4):
        d.line([(0, yy), (ZW, yy)], fill=(0, 0, 0))
    bars = [(235, 235, 235), (235, 210, 60), (60, 220, 220), (60, 200, 60),
            (220, 60, 220), (220, 60, 60), (60, 60, 220)]
    bw = ZW // len(bars)
    for i, c in enumerate(bars):
        d.rectangle([i * bw, 0, (i + 1) * bw - 1, 18], fill=c)
    for yy in range(int(ZH * 0.30), int(ZH * 0.34)):
        d.line([(0, yy), (ZW, yy)], fill=lerp(P["sky_mid"], (255, 255, 255), 0.1))
    return base


def make_terminal_background():
    rng = random.Random(61)
    base = Image.new("RGB", (ZW, ZH), (6, 10, 8))
    d = ImageDraw.Draw(base)
    f = ImageFont.truetype(os.path.join(FONT_DIR, 'PressStart2P-Regular.ttf'), 10)
    chars = "01abcdefghijklmnopqrstuvwxyz{}<>/\\|=+*#$%&@"
    for gy in range(14, ZH - 10, 22):
        for gx in range(12, ZW - 10, 22):
            if rng.random() < 0.5:
                a = rng.random() * 0.5
                d.text((gx, gy), rng.choice(chars), font=f,
                       fill=lerp((6, 10, 8), (80, 220, 140), a))
    return base.filter(ImageFilter.GaussianBlur(0.4))


def make_watercolor_background():
    rng = np.random.default_rng(71)
    base = Image.new("RGB", (ZW, ZH), lerp(P["sky_mid"], P["sky_low"], 0.4))
    wash = Image.new("RGBA", (ZW, ZH), (0, 0, 0, 0))
    dw = ImageDraw.Draw(wash)
    cols = [P["sky_low"], P["accent"], P["sung"], P["sky_top"]]
    for _ in range(16):
        x, y = int(rng.integers(0, ZW)), int(rng.integers(0, ZH))
        rx, ry = int(rng.integers(140, 420)), int(rng.integers(90, 260))
        c = cols[int(rng.integers(0, len(cols)))]
        dw.ellipse([x - rx, y - ry, x + rx, y + ry], fill=c + (int(rng.integers(34, 80)),))
    wash = wash.filter(ImageFilter.GaussianBlur(50))
    base = Image.alpha_composite(base.convert("RGBA"), wash).convert("RGB")
    arr = np.asarray(base).astype(np.int16) + rng.normal(0, 3, (ZH, ZW, 3)).astype(np.int16)
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def make_comic_background():
    base = Image.new("RGB", (ZW, ZH))
    d = ImageDraw.Draw(base)
    for yy in range(ZH):
        d.line([(0, yy), (ZW, yy)], fill=lerp(P["sky_mid"], P["sky_low"], yy / ZH))
    for gy in range(6, ZH, 9):
        for gx in range(6, ZW, 9):
            r = 1 + 3.2 * (gy / ZH)
            d.ellipse([gx - r, gy - r, gx + r, gy + r],
                      fill=lerp(P["sky_low"], P["sky_top"], 0.35))
    d.rectangle([0, int(ZH * 0.9), ZW, ZH], fill=P["hill_near"])
    for k in range(12):
        d.line([(k * 40, 0), (ZW * 0.45, ZH * 0.5)],
               fill=lerp(P["sky_top"], (255, 255, 255), 0.12), width=2)
    return base


def make_glass_background():
    base = Image.new("RGB", (ZW, ZH), (10, 8, 14))
    d = ImageDraw.Draw(base)
    cx, cy = ZW // 2, int(ZH * 0.55)
    jewels = [(180, 60, 70), (70, 120, 180), (200, 160, 60),
              (80, 140, 90), (150, 80, 160), (60, 90, 140)]
    for i, r in enumerate([360, 280, 210, 150, 100, 60, 28]):
        n = max(6, int(r / 40))
        for k in range(n):
            d.pieslice([cx - r, cy - r, cx + r, cy + r], k * 360 / n, (k + 1) * 360 / n,
                       fill=jewels[(i + k) % len(jewels)], outline=(12, 10, 16), width=4)
    return Image.blend(base, base.filter(ImageFilter.GaussianBlur(8)), 0.35)


def make_background():
    fn = {
        "moon": make_moon_background,
        "rain": make_rain_background,
        "vinyl": make_vinyl_background,
        "ocean": make_ocean_background,
        "forest": make_forest_background,
        "rooftop": make_rooftop_background,
        "vhs": make_vhs_background,
        "terminal": make_terminal_background,
        "watercolor": make_watercolor_background,
        "comic": make_comic_background,
        "glass": make_glass_background,
    }.get(SCENE, make_moon_background)
    return fn()


def make_moon_background():
    rng = np.random.default_rng(7)
    stops = P["sky"]
    ys = np.linspace(0, 1, ZH)
    col = np.zeros((ZH, 3), dtype=np.float64)
    for (f0, c0), (f1, c1) in zip(stops, stops[1:]):
        m = (ys >= f0) & (ys <= f1)
        k = (ys[m] - f0) / max(f1 - f0, 1e-9)
        col[m] = np.array(c0) + k[:, None] * (np.array(c1) - np.array(c0))
    img = np.repeat(col[:, None, :], ZW, axis=1)

    mx, my, mr = MOON_ZX, MOON_ZY, MOON_R
    yy, xx = np.mgrid[0:ZH, 0:ZW]
    dist = np.sqrt((xx - mx) ** 2 + (yy - my) ** 2)
    glow = np.exp(-(dist / (mr * 3.2)) ** 2) * 0.9
    warm = np.array(P["moon"])
    img += glow[..., None] * warm * 0.55
    disc_col = np.array(P["moon"])
    edge = np.clip((mr - dist) / 6, 0, 1)
    img = img * (1 - edge[..., None]) + disc_col * edge[..., None]
    cr = np.array(P["crater"])
    for (ox, oy, r) in [(-18, -8, 10), (14, 16, 8), (6, -22, 5), (-6, 22, 5)]:
        d2 = np.sqrt((xx - mx - ox) ** 2 + (yy - my - oy) ** 2)
        m = np.clip((r - d2) / 3, 0, 1) * edge
        img = img * (1 - m[..., None] * 0.7) + cr * m[..., None] * 0.7
    img = np.clip(img, 0, 255)
    base = Image.fromarray(img.astype(np.uint8)).convert("RGBA")

    hills = Image.new("RGBA", (ZW, ZH), (0, 0, 0, 0))
    dh = ImageDraw.Draw(hills)
    xs = np.arange(ZW)
    far_y = ZH * 0.88 + 18 * np.sin(xs * 0.004 + 1.2) + 8 * np.sin(xs * 0.013)
    near_y = ZH * 0.94 + 14 * np.sin(xs * 0.006 + 4.0) + 6 * np.sin(xs * 0.02 + 1)
    for x in range(ZW):
        dh.line([(x, far_y[x]), (x, ZH)], fill=P["hill_far"] + (255,))
    for x in range(ZW):
        dh.line([(x, near_y[x]), (x, ZH)], fill=P["hill_near"] + (255,))
    hills = hills.filter(ImageFilter.GaussianBlur(1.2))
    base = Image.alpha_composite(base, hills)
    return base.filter(ImageFilter.GaussianBlur(0.6)).convert("RGB")


# ---------------------------------------------------------------- animated layers
_rng = random.Random(23)
STARS = [(_rng.randint(0, W - 1), _rng.randint(0, int(H * 0.55)),
          _rng.uniform(0, math.tau), _rng.uniform(0.8, 2.6)) for _ in range(130)]


def make_cloud_sprites():
    rng = np.random.default_rng(5)
    sprites = []
    for (w, h, a) in [(420, 80, 30), (300, 60, 24), (520, 100, 18)]:
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        dd = ImageDraw.Draw(img)
        for _ in range(6):
            cx = int(rng.integers(w // 6, w - w // 6))
            cy = int(rng.integers(h // 3, h - h // 3))
            rw = int(rng.integers(w // 5, w // 3))
            rh = int(rng.integers(h // 3, h // 2))
            dd.ellipse([cx - rw // 2, cy - rh // 2, cx + rw // 2, cy + rh // 2],
                       fill=P["cloud"] + (a,))
        sprites.append(img.filter(ImageFilter.GaussianBlur(14)))
    return sprites


CLOUDS = make_cloud_sprites()
CLOUD_POS = ([(60, 700, 2.0), (420, 1100, 1.2), (700, 500, 2.8)]
             if VERTICAL else [(60, 470, 2.0), (620, 520, 1.2), (980, 430, 2.8)])
RAIN_STREAKS = [(_rng.randint(0, W), _rng.uniform(0, H), _rng.uniform(220, 420),
                 _rng.randint(18, 42)) for _ in range(12)]


def draw_rain_streaks(d, t):
    for (x, y0, sp, ln) in RAIN_STREAKS:
        y = (y0 + sp * t) % (H + 80) - 40
        for i in range(ln):
            a = int(34 * (1 - i / ln))
            d.point((x, int(y) - i), fill=(200, 214, 232, a))


def make_glow_levels(size=380):
    yy, xx = np.mgrid[0:size, 0:size]
    dist = np.sqrt((xx - size / 2) ** 2 + (yy - size / 2) ** 2)
    g = np.exp(-(dist / (size * 0.18)) ** 2)
    base = Image.new("RGBA", (size, size), P["moon"] + (0,))
    levels = []
    for k in range(8):
        lv = base.copy()
        lv.putalpha(Image.fromarray((g * (110 * (k + 1) / 8)).astype(np.uint8)))
        levels.append(lv)
    return levels


GLOW_LEVELS = make_glow_levels(560 if VERTICAL else 380)


def draw_waveform(d, t):
    if len(WAVE_MIN) == 0:
        return
    y0 = WAVE_Y
    x0, x1 = 110, W - 110
    n = 240
    tt = np.linspace(t - 0.18, t + 0.18, n)
    pos = np.clip(tt * WAVE_RATE, 0, len(WAVE_MIN) - 1)
    i0 = pos.astype(int)
    i1 = np.minimum(i0 + 1, len(WAVE_MIN) - 1)
    fr = pos - i0
    mn = WAVE_MIN[i0] * (1 - fr) + WAVE_MIN[i1] * fr
    mx = WAVE_MAX[i0] * (1 - fr) + WAVE_MAX[i1] * fr
    scale = (48.0 if VERTICAL else 30.0) / WAVE_NORM
    step = (x1 - x0) / (n - 1)
    for k in range(n):
        x = int(x0 + k * step)
        ya = int(y0 - mx[k] * scale)
        yb = int(y0 - mn[k] * scale)
        if yb < ya:
            ya, yb = yb, ya
        d.line([(x, ya), (x, yb)], fill=COL_GOLD + (64,), width=1)
    d.line([(x0, y0), (x1, y0)], fill=COL_GOLD + (28,), width=1)


def draw_animated_stars(d, t):
    pulse = beat_pulse(t)
    for (x, y, ph, sp) in STARS:
        b = 0.5 + 0.5 * math.sin(t * sp + ph)
        a = int(min(255, 26 + 140 * b * b + 160 * pulse * b))
        d.point((x, y), fill=P["star"] + (a,))


def draw_clouds(layer, t):
    for sprite, (x0, y, vx) in zip(CLOUDS, CLOUD_POS):
        w = sprite.width
        x = int((x0 + vx * t) % (W + w) - w)
        layer.alpha_composite(sprite, (x, y))


def draw_shooting_star(d, t):
    period = 19.0
    k = int(t // period)
    tt = t - k * period
    if tt > 0.9:
        return
    rng = random.Random(k * 13 + 3)
    x0 = rng.randint(200, 900)
    y0 = rng.randint(40, 200)
    prog = tt / 0.9
    for i in range(7):
        x = int(x0 - (i + 1) * 9 * prog)
        y = int(y0 + (i + 1) * 5 * prog)
        if 0 <= x < W and 0 <= y < H:
            f = max(0.0, 1 - i / 6) * (1 - prog)
            d.point((x, y), fill=lerp(P["sky"][1][1], (255, 250, 230), f) + (int(200 * f),))


def draw_fireflies_simple(d, t):
    rng = random.Random(91)
    for _ in range(14):
        x0, y0 = rng.randint(0, W), rng.randint(H // 2, H)
        ph, v = rng.uniform(0, 6.28), rng.uniform(0.5, 1.4)
        x = int(x0 + 8 * math.sin(t * 0.6 * v + ph))
        y = int(y0 + 6 * math.sin(t * 0.45 * v + ph * 2))
        b = 0.5 + 0.5 * math.sin(t * 2 * v + ph)
        c = lerp(P["accent"], (255, 240, 170), b)
        d.rectangle([x - 1, y - 1, x + 1, y + 1], fill=c)


def draw_dust_motes(d, t):
    rng = random.Random(92)
    for _ in range(30):
        x0, y0 = rng.randint(0, W), rng.randint(0, H)
        v, ph = rng.uniform(0.3, 1.0), rng.uniform(0, 6.28)
        x = int((x0 + t * 5 * v + 3 * math.sin(ph + t)) % W)
        y = int((y0 + t * 3 * v) % H)
        b = 0.3 + 0.3 * math.sin(t * v + ph)
        d.point((x, y), fill=lerp(P["sky_mid"], P["lyric"], b))


def draw_vhs_glitch(d, t):
    rng = random.Random(int(t * 2))
    if rng.random() < 0.5:
        yy = rng.randint(20, H - 30)
        h = rng.randint(2, 8)
        d.rectangle([0, yy, W, yy + h], fill=lerp(P["sky_mid"], (255, 255, 255), 0.12))
        if rng.random() < 0.4:
            off = rng.randint(-14, 14)
            d.rectangle([max(0, off + 100), yy, min(W, off + 300), yy + h],
                        fill=lerp(P["sky_mid"], P["accent"], 0.3))


def draw_cursor(d, t):
    if int(t * 2) % 2 == 0:
        d.rectangle([W - 44, H - 60, W - 34, H - 50], fill=(80, 220, 140))


def draw_ocean_shimmer(d, t):
    rng = random.Random(93)
    for _ in range(24):
        x0, ph = rng.uniform(0, W), rng.uniform(0, 6.28)
        y = int(130 + rng.uniform(0, 45))
        b = 0.5 + 0.5 * math.sin(t * 1.2 + ph)
        if b > 0.6:
            x = int((x0 + t * 4) % W)
            d.line([(x, y), (x + 6, y)], fill=lerp(P["sky_mid"], P["moon"], 0.4 * b))


def draw_sparkle(d, t):
    rng = random.Random(94)
    for _ in range(10):
        x, y = rng.randint(100, W - 100), rng.randint(120, H - 80)
        ph = rng.uniform(0, 6.28)
        b = 0.5 + 0.5 * math.sin(t * 2 + ph)
        if b > 0.85:
            for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
                d.point((x + dx, y + dy), fill=(255, 250, 230))


# ---------------------------------------------------------------- frame layers
def make_vignette():
    yy, xx = np.mgrid[0:H, 0:W]
    d = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
    v = 1.0 - 0.32 * np.clip(d / 1.35, 0, 1) ** 2
    return v.astype(np.float32)[..., None]


def make_noise():
    rng = np.random.default_rng(11)
    return rng.normal(0, 1.6, (8, H, W, 1)).astype(np.float32)


VIGNETTE = make_vignette()
NOISE = make_noise()
BG = (Image.open(BG_IMAGE).convert("RGB").resize((ZW, ZH), Image.LANCZOS)
      if BG_IMAGE else make_background())


def wrap_measured(words, font, max_px):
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


def draw_line_text(dl, idx, ln, t, cy=None, dim=1.0):
    # dim < 1: a neighbouring karaoke line - unsung colour, reduced opacity.
    ls, le, text = ln["start"], ln["end"], ln["text"]
    show_end = min(le, max(ln["last_word_end"] + 2.5, ls + 2.0))
    if dim >= 1.0 and (t < ls or t > show_end):
        return
    if dim < 1.0:
        alpha = dim
    else:
        a_in = min(1.0, (t - ls) / 0.35)
        a_out = min(1.0, (show_end - t) / 0.45)
        alpha = max(0.0, min(a_in, a_out))
    if alpha <= 0.02:
        return
    arabic = is_arabic(text)
    font = f_ar if arabic else f_lyric
    lh = (88 if arabic else 74) if VERTICAL else (66 if arabic else 58)
    t_lh = 46 if VERTICAL else 36
    rows = wrap_measured(text.split(), font, W - TEXT_PAD)
    translation = TRANSLATIONS[idx] if (dim >= 1.0 and idx < len(TRANSLATIONS)) else ""
    t_rows = wrap_measured(translation.split(), f_trans, W - TRANS_PAD) if translation else []
    t_h = len(t_rows) * t_lh

    block_h = len(rows) * lh + (18 + t_h if t_rows else 0)
    top = (LYRIC_CY if cy is None else cy) - block_h // 2

    p = min(1.0, max(0.0, (t - ls) / max(le - ls, 0.01)))
    key = round(ls, 2)
    wi = 0
    for ri, row in enumerate(rows):
        y = top + ri * lh
        if arabic:
            display = shape_arabic(" ".join(row))
            rw = font.getlength(display)
            x = (W - rw) / 2
            c = COL_UNSUNG if dim < 1.0 else lerp(COL_UNSUNG, COL_SUNG, p)
            dl.text((x + 2, y + 3), display, font=font, fill=COL_SHADOW + (int(150 * alpha),))
            dl.text((x, y), display, font=font, fill=c + (int(255 * alpha),))
            wi += len(row)
        else:
            rw = sum(font.getlength(w) for w in row) + font.getlength(" ") * (len(row) - 1)
            x = (W - rw) / 2
            for w in row:
                wt = WORD_TIMES.get((key, wi))
                if wt:
                    ws, we = wt
                    if t >= we:
                        c = COL_SUNG
                    elif t <= ws:
                        c = COL_UNSUNG
                    else:
                        c = lerp(COL_UNSUNG, COL_SUNG, (t - ws) / max(we - ws, 0.01))
                else:
                    c = lerp(COL_UNSUNG, COL_SUNG, p)
                if dim < 1.0:
                    c = COL_UNSUNG
                dl.text((x + 2, y + 3), w, font=font, fill=COL_SHADOW + (int(150 * alpha),))
                dl.text((x, y), w, font=font, fill=c + (int(255 * alpha),))
                x += font.getlength(w) + font.getlength(" ")
                wi += 1

    ty = top + len(rows) * lh + 18
    for ri, row in enumerate(t_rows):
        disp = " ".join(row)
        rw = f_trans.getlength(disp)
        x = (W - rw) / 2
        y = ty + ri * t_lh
        dl.text((x + 1, y + 2), disp, font=f_trans, fill=COL_SHADOW + (int(120 * alpha),))
        dl.text((x, y), disp, font=f_trans, fill=COL_TRANS + (int(210 * alpha),))


def draw_header(d):
    tw = f_head.getlength(TITLE)
    d.text(((W - tw) / 2, HEADER_Y), TITLE, font=f_head, fill=COL_HEAD + (150,))
    aw = f_head.getlength("DRTSP")
    d.text(((W - aw) / 2, HEADER_Y + (36 if VERTICAL else 22)), "DRTSP",
           font=f_head, fill=COL_HEAD + (110,))


def draw_progress(d, t):
    y = PROGRESS_Y
    d.line([(80, y), (W - 80, y)], fill=(255, 255, 255, 16), width=2)
    x1 = 80 + (W - 160) * min(1.0, t / DUR)
    d.line([(80, y), (x1, y)], fill=COL_GOLD + (90,), width=2)


INTRO_END = LINES[0]["start"] if LINES else 0.0


def draw_intro_card(d, t):
    """Title card in the middle during the intro, before the first lyric."""
    if not LINES or INTRO_END < 4.0 or t >= INTRO_END:
        return
    a = min(1.0,
            max(0.0, (t - 1.2) / 1.4),        # fade in after the video fade
            max(0.0, (INTRO_END - t) / 1.5))  # fade out before the lyric
    if a > 0.02:
        draw_title_block(d, a)


def draw_end_card(d, t):
    if t < END_CARD_START:
        return
    a = min(1.0, (t - END_CARD_START) / 1.8)
    if a <= 0:
        return
    draw_title_block(d, a)


def draw_title_block(d, a):
    arabic = is_arabic(TITLE)
    font = f_ar_end if arabic else f_end
    if arabic:
        lines = [shape_arabic(TITLE)]
    else:
        lines, cur = [], ""
        for w in TITLE.split():
            cand = (cur + " " + w).strip()
            if font.getlength(cand) > W - (180 if VERTICAL else 220) and cur:
                lines.append(cur)
                cur = w
            else:
                cur = cand
        if cur:
            lines.append(cur)
    lh = font.size + 16
    y = TITLE_CY - (len(lines) * lh) // 2
    for ln in lines:
        tw = font.getlength(ln)
        x = (W - tw) / 2
        d.text((x + 3, y + 4), ln, font=font, fill=COL_SHADOW + (int(140 * a),))
        d.text((x, y), ln, font=font, fill=COL_GOLD + (int(230 * a),))
        y += lh
    lw = int(min(220, max(font.getlength(ln) for ln in lines)) * a)
    d.line([(W / 2 - lw / 2, y + 12), (W / 2 + lw / 2, y + 12)],
           fill=COL_GOLD + (int(140 * a),), width=2)
    aw = f_end_sub.getlength("DRTSP")
    d.text(((W - aw) / 2, y + 26), "DRTSP", font=f_end_sub,
           fill=COL_GOLD + (int(200 * a),))


def build_frame(t):
    z = 1.02 + 0.05 * (t / DUR)
    cw, ch = int(ZW / z), int(ZH / z)
    cx = (ZW - cw) // 2
    cy = int((ZH - ch) / 2 + 14 * math.sin(t * 0.05))
    cy = max(0, min(ZH - ch, cy))
    img = BG.crop((cx, cy, cx + cw, cy + ch)).resize((W, H), Image.BILINEAR)

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    if SCENE == "moon":
        draw_animated_stars(d, t)
        draw_shooting_star(d, t)
        draw_clouds(layer, t)
        if len(BASS_ENV):
            fi = min(int(t * FPS), len(BASS_ENV) - 1)
            lvl = GLOW_LEVELS[int(np.clip(float(BASS_ENV[fi]), 0, 1) * 7)]
            sx = (MOON_ZX - cx) * W / cw
            sy = (MOON_ZY - cy) * H / ch
            layer.alpha_composite(lvl, (int(sx - lvl.width / 2), int(sy - lvl.height / 2)))
    elif SCENE == "rain":
        draw_rain_streaks(d, t)
    elif SCENE == "forest":
        draw_fireflies_simple(d, t)
    elif SCENE == "vinyl":
        draw_dust_motes(d, t)
    elif SCENE == "vhs":
        draw_vhs_glitch(d, t)
    elif SCENE == "terminal":
        draw_cursor(d, t)
    elif SCENE == "ocean":
        draw_ocean_shimmer(d, t)
    elif SCENE == "glass":
        draw_sparkle(d, t)
    draw_waveform(d, t)
    draw_header(d)
    draw_intro_card(d, t)
    if KARAOKE and LINES:
        off = 300 if VERTICAL else 115
        slots = {"prev": LYRIC_CY - off, "current": LYRIC_CY, "next": LYRIC_CY + off}
        for idx, role in karaoke_window([(ln["start"], ln["end"]) for ln in LINES], t):
            ln = LINES[idx]
            live = role == "current" and ln["start"] <= t <= ln["end"]
            draw_line_text(d, idx, ln, t, cy=slots[role],
                           dim=1.0 if live else 0.38)
    else:
        for idx, ln in enumerate(LINES):
            if ln["start"] <= t <= ln["end"]:
                draw_line_text(d, idx, ln, t)
                break
    draw_end_card(d, t)
    draw_progress(d, t)

    img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")

    arr = np.asarray(img, dtype=np.float32) * VIGNETTE
    arr += NOISE[int(t * FPS) % len(NOISE)]
    fade = 1.0
    if t < 1.5:
        fade = t / 1.5
    elif t > DUR - 3.0:
        fade = max(0.0, (DUR - t) / 3.0)
    if fade != 1.0:
        arr *= fade
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def render():
    total = int(DUR * FPS)
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    venc = (["-c:v", "h264_amf", "-b:v", "6M"] if "--gpu-encode" in sys.argv
            else ["-c:v", "libx264", "-preset", "medium", "-crf", "21"])
    cmd = [
        ffmpeg, "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-i", AUDIO,
        *venc, "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest", OUT,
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
        build_frame(float(t)).save(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), f"cine_still_{t:03d}.png"))
        print("saved still", t)


if __name__ == "__main__":
    if "--stills" in sys.argv:
        stills()
    else:
        sys.exit(render() or 0)
