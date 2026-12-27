# Kinetic animated lyric renderer.
# Per-line effects follow the lyric meaning via <song>.anim.json:
#   {"lines": ["shake", "glitch", "pop", "float", "drop", "zoom", "flash", ...]}
# Layers: kinetic typography (word-level), beat-driven motion (bass envelope),
# 2.5D parallax (horizon + particles drift), section flashes on repeated lines.
#
# Usage: python render_anim.py --song Song.flac --title "Title" [--out out.mp4]
import json
import bisect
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
TITLE = _arg("--title", "Moon")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = _arg("--out", os.path.join(_ROOT, TITLE + " anim.mp4"))
FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")

LW, LH, FPS, SCALE = 320, 180, 30, 4     # low-res scene grid
W, H = LW * SCALE, LH * SCALE            # 1280x720 text space

_FPX = os.path.join(FONT_DIR, 'PressStart2P-Regular.ttf')
f24 = ImageFont.truetype(_FPX, 24)
f16 = ImageFont.truetype(_FPX, 16)
f32 = ImageFont.truetype(_FPX, 32)
_AR = os.path.join(FONT_DIR, 'Amiri-Regular.ttf')
if not os.path.exists(_AR):
    _AR = os.path.join(FONT_DIR, "PressStart2P-Regular.ttf")
f_ar = ImageFont.truetype(_AR, 44)
f_head = ImageFont.truetype(_FPX, 16)
f_end = ImageFont.truetype(_FPX, 32)

# ---------------------------------------------------------------- data
base = os.path.splitext(SONG)[0]
with open(base + ".theme.json", encoding="utf-8") as f:
    THEME = json.load(f)
PAL = {k: tuple(v) for k, v in THEME["palette"].items()}

with open(base + ".timing.json", encoding="utf-8") as f:
    _data = json.load(f)
LINES, WORD_TIMES = [], {}
for _ln in _data["lines"]:
    LINES.append((_ln["start"], _ln["end"], _ln["text"]))
    for i, w in enumerate(_ln["words"]):
        WORD_TIMES[(round(_ln["start"], 2), i)] = (w["start"], w["end"])

EFFECTS = []
_anim = base + ".anim.json"
if os.path.exists(_anim):
    with open(_anim, encoding="utf-8") as f:
        EFFECTS = json.load(f).get("lines", [])

DUR = LINES[-1][1] if LINES else 30.0
END_CARD_START = max(DUR + 3.0, DUR)

# repeated lines -> section boundaries for evolving backgrounds
_SEEN = set()
IS_REPEAT = []
for (_, _, text) in LINES:
    IS_REPEAT.append(text in _SEEN)
    _SEEN.add(text)

SECTION_STARTS = []
_x = 0.0
while _x < DUR:
    SECTION_STARTS.append(round(_x, 2))
    _x += 16.0
_SEEN2 = set()
for (ls, le, text) in LINES:
    if text in _SEEN2 and all(abs(ls - s) > 8.0 for s in SECTION_STARTS):
        SECTION_STARTS.append(ls)
    _SEEN2.add(text)
SECTION_STARTS.sort()


def _rotate(rgb, deg):
    import colorsys
    r, g, b = [c / 255 for c in rgb]
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    r, g, b = colorsys.hls_to_rgb((h + deg / 360.0) % 1.0, l, s)
    return (int(r * 255), int(g * 255), int(b * 255))

# ---------------------------------------------------------------- audio envelope
_y, _sr = librosa.load(SONG, sr=22050, mono=True)
SONG_DUR = len(_y) / _sr
_S = np.abs(librosa.stft(_y, n_fft=1024, hop_length=512))
_freqs = librosa.fft_frequencies(sr=_sr, n_fft=1024)
_stft_t = librosa.frames_to_time(np.arange(_S.shape[1]), sr=_sr, hop_length=512)
_ft = np.arange(int(SONG_DUR * FPS)) / FPS
_idx = np.clip(np.searchsorted(_stft_t, _ft), 0, _S.shape[1] - 1)
_low = _S[_freqs < 180].mean(axis=0)[_idx]
BASS_ENV = np.clip(_low / (np.percentile(_low, 95) + 1e-9), 0, 1.5)


def bass_at(t):
    i = min(int(t * FPS), len(BASS_ENV) - 1)
    return float(BASS_ENV[i])


def lerp(a, b, f):
    return tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))


def is_arabic(text):
    return any("\u0600" <= ch <= "\u06FF" for ch in text)


def shape_ar(text):
    import arabic_reshaper
    from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(text))


# ---------------------------------------------------------------- low-res scene
def make_sky(rot=0):
    top = _rotate(PAL["sky_top"], rot)
    mid = _rotate(PAL["sky_mid"], rot)
    low_c = _rotate(PAL["sky_low"], rot)
    hor = _rotate(PAL["horizon_far"], rot)
    img = Image.new("RGB", (LW, LH))
    d = ImageDraw.Draw(img)
    for yy in range(LH):
        f = yy / LH
        if f < 0.45:
            c = lerp(top, mid, f / 0.45)
        elif f < 0.75:
            c = lerp(mid, low_c, (f - 0.45) / 0.30)
        else:
            c = lerp(low_c, hor, (f - 0.75) / 0.25)
        d.line([(0, yy), (LW, yy)], fill=c)
    cel = THEME.get("celestial", {"type": "moon", "x": 220, "y": 40, "r": 10})
    cx, cy, r = cel["x"] * LW // 320, cel["y"] * LH // 480 * 3, cel["r"]
    cx, cy = min(max(cx, r + 18), LW - r - 18), max(cy, 46)
    cel_col = (246, 238, 214) if cel.get("type") == "moon" else (255, 226, 160)
    px = img.load()
    for yy in range(max(0, cy - r - 16), min(LH, cy + r + 17)):
        for xx in range(max(0, cx - r - 16), min(LW, cx + r + 17)):
            dist = math.hypot(xx - cx, yy - cy)
            if dist <= r:
                f = 1.0
            elif dist <= r + 16:
                f = math.exp(-(dist - r) / 5.0) * 0.45
            else:
                continue
            c = px[xx, yy]
            px[xx, yy] = tuple(int(c[i] + (cel_col[i] - c[i]) * f) for i in range(3))
    return img


def make_horizon():
    rng = random.Random(THEME.get("seed", 1) + 2)
    img = Image.new("RGBA", (LW, LH), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    far, near = PAL["horizon_far"] + (255,), PAL["horizon_near"] + (255,)
    if THEME.get("scene") == "city":
        x = 0
        while x < LW:
            bw, bh = rng.randint(12, 26), rng.randint(20, 52)
            d.rectangle([x, LH - 40 - bh, x + bw, LH], fill=far)
            for wy in range(LH - 38 - bh, LH - 8, 8):
                for wx in range(x + 3, x + bw - 3, 6):
                    if rng.random() < 0.3:
                        d.point((wx, wy), fill=PAL["accent"] + (180,))
            x += bw + rng.randint(2, 7)
        d.rectangle([0, LH - 40, LW, LH], fill=near)
    else:
        for x in range(LW):
            hy = LH - 46 + int(5 * math.sin(x * 0.05 + 1.3) + 3 * math.sin(x * 0.013))
            d.line([(x, hy), (x, LH)], fill=far)
        for x in range(LW):
            hy = LH - 28 + int(4 * math.sin(x * 0.07 + 4) + 2 * math.sin(x * 0.02 + 2))
            d.line([(x, hy), (x, LH)], fill=near)
    return img


SKY_VARIANTS = [make_sky(k * 45) for k in range(4)]
HORIZON = make_horizon()

_rng = random.Random(THEME.get("seed", 1) + 3)
PARTICLES = [(_rng.randint(0, LW - 1), _rng.randint(0, LH - 1),
              _rng.uniform(0, math.tau), _rng.uniform(0.5, 1.5)) for _ in range(60)]


def draw_particles(d, t, kind):
    if kind == "rain":
        for (x, yy, ph, v) in PARTICLES:
            y = int((yy + t * 60 * v) % (LH + 10))
            d.line([(x, y), (x - 1, y - 3)], fill=PAL["lyric"])
    elif kind == "fireflies":
        for (x, yy, ph, v) in PARTICLES[:20]:
            fx = int(x + 7 * math.sin(t * 0.6 * v + ph))
            fy = int(yy + 5 * math.sin(t * 0.45 * v + ph * 2))
            b = 0.5 + 0.5 * math.sin(t * 2 * v + ph)
            c = lerp(PAL["accent"], (255, 244, 190), b)
            d.rectangle([fx - 1, fy - 1, fx + 1, fy + 1], fill=c)
    elif kind == "petals":
        for (x, yy, ph, v) in PARTICLES[:36]:
            y = int((yy + t * 14 * v) % LH)
            xx = int((x + 9 * math.sin(t * 0.9 * v + ph) + t * 7 * v) % LW)
            c = lerp(PAL["sung"], PAL["accent"], (math.sin(ph + t * v) + 1) / 2)
            d.rectangle([xx, y, xx + 1, y], fill=c)
    else:
        for (x, y, ph, v) in PARTICLES[:48]:
            b = 0.5 + 0.5 * math.sin(t * v * 2 + ph)
            c = lerp(PAL["horizon_far"], (255, 255, 255), b)
            d.point((x, y), fill=c)
            if b > 0.9:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    d.point((x + dx, y + dy), fill=c)


def draw_bars(d, t, boost=1.0):
    rng = random.Random(int(t * 12) * 7 + 1)
    x0 = LW // 2 - 33
    for b in range(8):
        h = int((3 + rng.random() * 8) * boost)
        c = lerp(PAL["accent"], PAL["sung"], b / 7)
        d.rectangle([x0 + b * 9, LH - 20 - h, x0 + b * 9 + 6, LH - 20], fill=c)


# ---------------------------------------------------------------- text engine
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


def word_color(t, key, wi, p):
    wt = WORD_TIMES.get((key, wi))
    if wt:
        ws, we = wt
        if t >= we:
            return PAL["sung"], True
        if t <= ws:
            return PAL["lyric"], False
        return lerp(PAL["lyric"], PAL["sung"], (t - ws) / max(we - ws, 0.01)), True
    return lerp(PAL["lyric"], PAL["sung"], p), p > 0


def draw_line(dl, idx, t, ls, le, text):
    if t < ls or t > le:
        return
    eff = EFFECTS[idx] if idx < len(EFFECTS) else "pop"
    a = min(1.0, (t - ls) / 0.15) * min(1.0, (le - t) / 0.15)
    if a <= 0.02:
        return
    p = min(1.0, max(0.0, (t - ls) / max(le - ls, 0.01)))
    bass = bass_at(t)
    rr = random.Random(int(t * 15))

    if is_arabic(text):
        disp = shape_ar(text)
        tw = f_ar.getlength(disp)
        x, y = (W - tw) / 2, 330
        dl.text((x + 2, y + 3), disp, font=f_ar, fill=(6, 5, 12, int(160 * a)))
        dl.text((x, y), disp, font=f_ar,
                fill=lerp(PAL["lyric"], PAL["sung"], p) + (int(255 * a),))
        return

    size = 24
    ox = oy = 0
    if eff == "shake":
        amp = 2.0 + 2.5 * bass
        ox, oy = rr.uniform(-amp, amp), rr.uniform(-amp, amp)
    elif eff == "glitch":
        if rr.random() < 0.35:
            ox = rr.choice((-4, -2, 2, 4))
        oy = rr.uniform(-1, 1)
    elif eff == "float":
        oy = 4 * math.sin(t * 1.3)
    elif eff == "drop":
        k = min(1.0, (t - ls) / 0.25)
        oy = int(-60 * (1 - k) ** 2)
    elif eff == "zoom":
        size = 24 if p < 0.15 else 32
    elif eff == "flash":
        if t - ls < 0.12:
            overlay_r = int(50 * (1 - (t - ls) / 0.12))
            if overlay_r > 0:
                pass  # handled in build_frame

    words = text.split()
    rows = wrap_measured(words, f24, W - 200)
    y0 = 340 - (len(rows) * 46) // 2
    wi = 0
    key = round(ls, 2)
    for ri, row in enumerate(rows):
        row_w = sum(f24.getlength(w) for w in row) + f24.getlength(" ") * (len(row) - 1)
        x = (W - row_w) / 2
        y = y0 + ri * 46
        for w in row:
            c, active = word_color(t, key, wi, p)
            f = f24
            wy = y
            if eff == "pop" and active:
                k = 0.1
                wt = WORD_TIMES.get((key, wi))
                if wt and t - wt[0] < k:
                    f = f32
                    wy = y - 8
            tw = f.getlength(w)
            if eff == "glitch":
                dl.text((x + ox + 3, wy + oy), w, font=f, fill=(255, 60, 90, int(90 * a)))
                dl.text((x + ox - 3, wy + oy), w, font=f, fill=(60, 200, 255, int(90 * a)))
            dl.text((x + 2 + ox, wy + 3 + oy), w, font=f, fill=(6, 5, 12, int(170 * a)))
            dl.text((x + ox, wy + oy), w, font=f, fill=c + (int(255 * a),))
            x += tw + f24.getlength(" ")
            wi += 1


# ---------------------------------------------------------------- frame
BLACK = Image.new("RGB", (W, H), (0, 0, 0))


def build_frame(t):
    k = bisect.bisect_right(SECTION_STARTS, t) - 1
    low = SKY_VARIANTS[k % len(SKY_VARIANTS)].copy()
    d = ImageDraw.Draw(low)

    # 2.5D parallax + per-section particle changes
    pl = Image.new("RGBA", (LW, LH), (0, 0, 0, 0))
    kind = THEME.get("particles", "stars") if k == 0 else ["embers", "dust", "rain"][k % 3]
    draw_particles(ImageDraw.Draw(pl), t, kind)
    low.paste(pl, (int(4 * math.sin(t * 0.11 + 1)), 0), pl.getchannel("A"))
    pan = 2 + 2 * (k % 3)
    low.paste(HORIZON, (int(-pan * math.sin(t * (0.13 + 0.05 * (k % 3)))), 0),
              HORIZON.getchannel("A"))

    active = -1
    for i, (ls, le, text) in enumerate(LINES):
        if ls <= t <= le:
            active = i
            break
    section_flash = 0.0
    if active >= 0 and IS_REPEAT[active]:
        rel = t - LINES[active][0]
        section_flash = max(0.0, 1 - rel / 0.25)

    draw_bars(d, t, boost=1.0 + (0.8 * section_flash) + 0.4 * bass_at(t))

    img = low.resize((W, H), Image.NEAREST)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dl = ImageDraw.Draw(layer)

    tw = f_head.getlength(TITLE)
    dl.text(((W - tw) / 2, 24), TITLE, font=f_head,
            fill=lerp(PAL["lyric"], PAL["sky_mid"], 0.45) + (160,))
    aw = f_head.getlength("DRTSP")
    dl.text(((W - aw) / 2, 48), "DRTSP", font=f_head,
            fill=lerp(PAL["lyric"], PAL["sky_mid"], 0.55) + (130,))

    if active >= 0:
        ls, le, text = LINES[active]
        draw_line(dl, active, t, ls, le, text)

    if active >= 0 and active < len(EFFECTS) and EFFECTS[active] == "flash":
        rel = t - LINES[active][0]
        if rel < 0.15:
            k = 1 - rel / 0.15
            layer.alpha_composite(Image.new("RGBA", (W, H), (255, 255, 255, int(50 * k))))

    if section_flash > 0:
        layer.alpha_composite(Image.new("RGBA", (W, H),
                                       tuple(PAL["accent"]) + (int(40 * section_flash),)))

    if t >= END_CARD_START:
        a = min(1.0, (t - END_CARD_START) / 1.5)
        c = lerp(PAL["sky_mid"], PAL["sung"], a)
        lines, cur = [], ""
        for w in TITLE.split():
            cand = (cur + " " + w).strip()
            if f32.getlength(cand) > W - 300 and cur:
                lines.append(cur)
                cur = w
            else:
                cur = cand
        if cur:
            lines.append(cur)
        yy = 310 - len(lines) * 25
        for ln in lines:
            lw = f32.getlength(ln)
            dl.text(((W - lw) / 2 + 2, yy + 3), ln, font=f32, fill=(6, 5, 12, int(140 * a)))
            dl.text(((W - lw) / 2, yy), ln, font=f32, fill=c + (int(230 * a),))
            yy += 50

    img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    if t < 1.0:
        img = Image.blend(BLACK, img, t)
    elif t > SONG_DUR - 3.0:
        img = Image.blend(img, BLACK, max(0.0, (t - (SONG_DUR - 3.0)) / 3.0))
    return img


def render():
    total = int(SONG_DUR * FPS)
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [
        ffmpeg, "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-i", SONG,
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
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
    print("ffmpeg exit:", rc, "->", OUT)
    return rc


def stills():
    for t in [10, 25, 45, 60, 75]:
        build_frame(float(t)).save(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), f"anim_still_{t:03d}.png"))
        print("saved still", t)


if __name__ == "__main__":
    if "--stills" in sys.argv:
        stills()
    else:
        sys.exit(render() or 0)
