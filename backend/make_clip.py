# Vertical (9:16) social clip: chorus section, 1080x1920, safe-area-aware.
# Reuses the per-song theme + timing produced by the main workflow.
#
# Usage:
#   python make_clip.py --song Song.wav --title "Title" --start 68.6 --end 97.2
import json
import math
import os
import random
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import imageio_ffmpeg


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


SONG = _arg("--song", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "songs", "Quick Fixed", "Quick Fixed.flac"))
TITLE = _arg("--title", "Quick Fixes")
START = float(_arg("--start", "0"))
END = float(_arg("--end", "30"))
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = _arg("--out", os.path.join(_ROOT, TITLE + " clip.mp4"))
FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")

W, H, FPS, SCALE = 270, 480, 30, 4
OUT_W, OUT_H = W * SCALE, H * SCALE
DUR = max(END - START, 1.0)

PIXEL_FONT = os.path.join(FONT_DIR, 'PressStart2P-Regular.ttf')
font8 = ImageFont.truetype(PIXEL_FONT, 8)
# Opening title card (seconds relative to the clip start). It sits in the band
# between the header and the lyric rows, so it never covers the first lyric.
CLIP_TITLE_IN = 0.35
CLIP_TITLE_OUT = 5.5
AR_PATH = os.path.join(FONT_DIR, 'Amiri-Regular.ttf')
if not os.path.exists(AR_PATH):
    AR_PATH = r"C:\Windows\Fonts\segoeui.ttf"
font_ar = ImageFont.truetype(AR_PATH, 15)
_GEORGIA_I = r"C:\Windows\Fonts\georgiai.ttf"
_GEO_FALLBACK = _GEORGIA_I if os.path.exists(_GEORGIA_I) else os.path.join(FONT_DIR, "Silkscreen-Regular.ttf")
if not os.path.exists(_GEO_FALLBACK):
    _GEO_FALLBACK = PIXEL_FONT
f_trans = ImageFont.truetype(_GEO_FALLBACK, 11)

# ---------------------------------------------------------------- data
base = os.path.splitext(SONG)[0]
with open(base + ".theme.json", encoding="utf-8") as f:
    THEME = json.load(f)
PAL = {k: tuple(v) for k, v in THEME["palette"].items()}

LINES, WORD_TIMES = [], {}
with open(base + ".timing.json", encoding="utf-8") as f:
    _data = json.load(f)
for _ln in _data["lines"]:
    if _ln["end"] >= START and _ln["start"] <= END:
        LINES.append((_ln["start"], _ln["end"], _ln["text"]))
        for i, w in enumerate(_ln["words"]):
            WORD_TIMES[(round(_ln["start"], 2), i)] = (w["start"], w["end"])

TRANSLATIONS = []
_tr = base + ".translations.txt"
_needs_translation = any(any(ord(ch) > 0x2FF for ch in ln[2]) for ln in LINES)
if os.path.exists(_tr) and _needs_translation:
    with open(_tr, encoding="utf-8") as f:
        TRANSLATIONS = [ln.strip() for ln in f if ln.strip()]
# translation file lines are indexed by full-song line order; best effort: match by index
_TR_INDEX = {}
if TRANSLATIONS:
    _all = _data["lines"]
    for i, ln in enumerate(_all):
        if i < len(TRANSLATIONS):
            _TR_INDEX[round(ln["start"], 2)] = TRANSLATIONS[i]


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
        f = yy / H
        if f < 0.45:
            c = lerp(PAL["sky_top"], PAL["sky_mid"], f / 0.45)
        elif f < 0.72:
            c = lerp(PAL["sky_mid"], PAL["sky_low"], (f - 0.45) / 0.27)
        else:
            c = lerp(PAL["sky_low"], PAL["horizon_far"], (f - 0.72) / 0.28)
        d.line([(0, yy), (W, yy)], fill=c)
    cel = THEME.get("celestial", {"type": "moon", "x": 190, "y": 120, "r": 12})
    cx = int(cel["x"] * W / 320)
    cy = int(cel["y"] * H / 480 * 3)
    cy = max(cy, 150)  # keep clear of the title header
    r = max(10, int(cel["r"] * 1.4))
    cel_col = (246, 238, 214) if cel.get("type") == "moon" else (255, 226, 160)
    base_px = img.load()
    for yy in range(max(0, cy - r - 18), min(H, cy + r + 19)):
        for xx in range(max(0, cx - r - 18), min(W, cx + r + 19)):
            dist = math.hypot(xx - cx, yy - cy)
            if dist <= r:
                f = 1.0
            elif dist <= r + 18:
                f = math.exp(-(dist - r) / 5.0) * 0.45
            else:
                continue
            c = base_px[xx, yy]
            base_px[xx, yy] = tuple(int(c[i] + (cel_col[i] - c[i]) * f) for i in range(3))
    # horizon
    rng = random.Random(THEME.get("seed", 1) + 2)
    if THEME.get("scene") == "city":
        x = 0
        while x < W:
            bw, bh = rng.randint(12, 26), rng.randint(20, 52)
            d.rectangle([x, H - 70 - bh, x + bw, H], fill=PAL["horizon_far"])
            for wy in range(H - 68 - bh, H - 8, 8):
                for wx in range(x + 3, x + bw - 3, 6):
                    if rng.random() < 0.3:
                        d.point((wx, wy), fill=PAL["accent"])
            x += bw + rng.randint(2, 7)
        d.rectangle([0, H - 70, W, H], fill=PAL["horizon_near"])
    elif THEME.get("scene") == "kampung":
        # Hometown dusk: padi hills, palm silhouettes, kampung houses with lit
        # windows, a surau dome/minaret and a fence line.
        # (The dusk gradient above is already in place; re-drawing it here would
        # paint over the moon, so only the landscape is added.)
        hill = lerp(PAL["horizon_far"], PAL["sky_low"], 0.3)
        for x in range(W):
            hy = 300 + int(11 * math.sin(x * 0.035 + 0.8) + 6 * math.sin(x * 0.011))
            d.line([(x, hy), (x, H)], fill=hill)
        # coconut palms on the hill line
        for px in (58, 150, 820, 900, 980):
            base_y = 300 + int(11 * math.sin(px * 0.035 + 0.8) + 6 * math.sin(px * 0.011))
            trunk = lerp(PAL["horizon_near"], PAL["sky_top"], 0.25)
            for k in range(38):
                d.line([(px + k // 12, base_y - k), (px + k // 12 + 2, base_y - k)], fill=trunk)
            topx, topy = px + 3, base_y - 38
            for ang in (-2.6, -2.1, -1.6, -1.1, -0.6, 0.5):
                for r in range(8, 24):
                    fx = int(topx + math.cos(ang) * r)
                    fy = int(topy + math.sin(ang) * r * 0.55 + r * r * 0.035)
                    d.rectangle([fx, fy, fx + 1, fy + 1], fill=trunk)
        # kampung houses
        rng = random.Random(THEME.get("seed", 1) + 9)
        x = 8
        while x < W - 30:
            hw, hh = rng.randint(38, 58), rng.randint(24, 34)
            base = 352
            wall = lerp(PAL["horizon_near"], (92, 64, 44), 0.5)
            roof = lerp(PAL["horizon_near"], (140, 70, 48), 0.6)
            d.rectangle([x, base - hh, x + hw, base], fill=wall)
            d.polygon([(x - 5, base - hh), (x + hw + 5, base - hh),
                       (x + hw // 2, base - hh - rng.randint(14, 22))], fill=roof)
            for wx in (x + 8, x + hw - 16):
                d.rectangle([wx, base - hh + 9, wx + 8, base - hh + 17],
                            fill=lerp(PAL["accent"], (255, 236, 170), rng.random() * 0.5))
            x += hw + rng.randint(8, 20)
        # surau dome + minaret (kept clear of the right-side safe area)
        sx, sb = 300, 352
        body = lerp(PAL["horizon_near"], (78, 70, 60), 0.55)
        dome = lerp(PAL["accent"], (220, 190, 130), 0.35)
        d.rectangle([sx - 24, sb - 34, sx + 24, sb], fill=body)
        d.ellipse([sx - 22, sb - 52, sx + 22, sb - 14], fill=dome)
        d.line([(sx, sb - 60), (sx, sb - 52)], fill=PAL["sung"], width=2)
        d.rectangle([sx + 32, sb - 56, sx + 42, sb], fill=body)
        d.polygon([(sx + 30, sb - 56), (sx + 44, sb - 56), (sx + 37, sb - 70)], fill=dome)
        # ground and fence
        d.rectangle([0, 352, W, H], fill=PAL["horizon_near"])
        fence = lerp(PAL["horizon_near"], PAL["sky_low"], 0.35)
        for fx in range(0, W, 22):
            d.line([(fx, 356), (fx, 366)], fill=fence)
        d.line([(0, 360), (W, 360)], fill=lerp(PAL["horizon_near"], PAL["sky_low"], 0.25))
    else:
        for x in range(W):
            hy = H - 96 + int(7 * math.sin(x * 0.05 + 1.3) + 4 * math.sin(x * 0.013))
            d.line([(x, hy), (x, H)], fill=PAL["horizon_far"])
        for x in range(W):
            hy = H - 70 + int(5 * math.sin(x * 0.07 + 4) + 3 * math.sin(x * 0.02 + 2))
            d.line([(x, hy), (x, H)], fill=PAL["horizon_near"])
    return img


BG = make_bg()

_rng = random.Random(THEME.get("seed", 1) + 3)
PARTICLES = [(_rng.randint(0, W - 1), _rng.randint(0, H - 1),
              _rng.uniform(0, math.tau), _rng.uniform(0.5, 1.5)) for _ in range(60)]


def draw_particles(d, t):
    kind = THEME.get("particles", "stars")
    if kind == "rain":
        for (x, yy, ph, v) in PARTICLES:
            y = int((yy + t * 60 * v) % (H + 10))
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
            y = int((yy + t * 14 * v) % H)
            xx = int((x + 9 * math.sin(t * 0.9 * v + ph) + t * 7 * v) % W)
            c = lerp(PAL["sung"], PAL["accent"], (math.sin(ph + t * v) + 1) / 2)
            d.rectangle([xx, y, xx + 1, y], fill=c)
    else:  # stars / dust
        for (x, y, ph, v) in PARTICLES[:48]:
            b = 0.5 + 0.5 * math.sin(t * v * 2 + ph)
            c = lerp(PAL["horizon_far"], (255, 255, 255), b)
            d.point((x, y), fill=c)
            if b > 0.9:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    d.point((x + dx, y + dy), fill=c)


def draw_bars(d, t):
    rng = random.Random(int(t * 12) * 7 + 1)
    x0 = W // 2 - 33
    for b in range(8):
        h = 3 + int(rng.random() * 10)
        # High-contrast cyan/mint equalizer, independent of the warm backdrop.
        c = lerp((64, 232, 255), (205, 255, 225), b / 7)
        d.rectangle([x0 + b * 9, 348 - h, x0 + b * 9 + 6, 348], fill=c)


def draw_title_card(img, t):
    """Large pixel title card during the clip opening, matching the full video."""
    if t < CLIP_TITLE_IN or t > CLIP_TITLE_OUT:
        return img
    a = min(1.0, (t - CLIP_TITLE_IN) / 0.5, (CLIP_TITLE_OUT - t) / 1.3)
    if a <= 0:
        return img
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dl = ImageDraw.Draw(layer)
    size = 16
    font = ImageFont.truetype(PIXEL_FONT, size)
    max_w = W - 36
    while size > 8 and font.getlength(TITLE) > max_w:
        size -= 1
        font = ImageFont.truetype(PIXEL_FONT, size)
    tw = font.getlength(TITLE)
    x = (W - tw) / 2
    y = 126
    pad_x, pad_y, sub_gap = 10, 16, 32
    dl.rounded_rectangle(
        [x - pad_x, y - pad_y, x + tw + pad_x, y + size + pad_y + sub_gap],
        radius=5, fill=(8, 6, 18, int(246 * a)))
    dl.line([(x, y - 9), (x + tw, y - 9)],
            fill=PAL["sung"] + (int(220 * a),), width=2)
    dl.line([(x, y + size + 9), (x + tw, y + size + 9)],
            fill=PAL["sung"] + (int(220 * a),), width=2)
    dl.text((x + 2, y + 2), TITLE, font=font, fill=(6, 5, 12, int(200 * a)))
    dl.text((x, y), TITLE, font=font,
            fill=lerp(PAL["lyric"], PAL["sung"], 0.55) + (int(255 * a),))
    sub = "LYRIC VIDEO"
    sw = font8.getlength(sub)
    sy = y + size + 22
    dl.text(((W - sw) / 2 + 1, sy + 1), sub, font=font8,
            fill=(6, 5, 12, int(180 * a)))
    dl.text(((W - sw) / 2, sy), sub, font=font8,
            fill=PAL["sung"] + (int(240 * a),))
    return Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")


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


def draw_lyric(d, t, ls, le, text):
    if t < ls or t > le:
        return
    p = min(1.0, max(0.0, (t - ls) / max(le - ls, 0.01)))
    if is_arabic(text):
        rows = wrap_measured(text.split(), font_ar, W - 30)
        y = 244 - (len(rows) * 26) // 2
        for row in rows:
            disp = shape_ar(" ".join(row))
            tw = font_ar.getlength(disp)
            d.text(((W - tw) / 2 + 1, y + 1), disp, font=font_ar, fill=(6, 5, 12))
            d.text(((W - tw) / 2, y), disp, font=font_ar,
                   fill=lerp(PAL["lyric"], PAL["sung"], p))
            y += 26
        tr = _TR_INDEX.get(round(ls, 2))
        if tr:
            rows = wrap_measured(tr.split(), f_trans, W - 60)
            for row in rows:
                disp = " ".join(row)
                tw = f_trans.getlength(disp)
                d.text(((W - tw) / 2, y + 6), disp, font=f_trans, fill=(176, 182, 196))
                y += 16
        return
    rows = wrap_measured(text.split(), font8, W - 40)
    y0 = 244 - (len(rows) * 14) // 2
    wi = 0
    key = round(ls, 2)
    for ri, row in enumerate(rows):
        row_w = sum(len(w) * 8 for w in row) + 8 * (len(row) - 1)
        x = (W - row_w) // 2
        y = y0 + ri * 14
        d.text((x + 1, y + 1), " ".join(row), font=font8, fill=(6, 5, 12))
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
            d.text((x, y), w, font=font8, fill=c)
            x += len(w) * 8 + 8
            wi += 1


def build_frame(t):
    img = BG.copy()
    d = ImageDraw.Draw(img)
    draw_particles(d, t)
    draw_bars(d, t)
    artist_in_title = TITLE.upper().startswith("DRTSP")
    tw = len(TITLE) * 8
    ty = 78 if artist_in_title else 70
    if tw <= W - 16:
        d.text(((W - tw) // 2 + 1, ty + 1), TITLE, font=font8, fill=(6, 5, 12))
        d.text(((W - tw) // 2, ty), TITLE, font=font8,
               fill=lerp(PAL["lyric"], PAL["sky_mid"], 0.4))
    if not artist_in_title:
        aw = 5 * 8
        d.text(((W - aw) // 2 + 1, 93), "DRTSP", font=font8, fill=(6, 5, 12))
        d.text(((W - aw) // 2, 92), "DRTSP", font=font8,
               fill=lerp(PAL["lyric"], PAL["sky_mid"], 0.55))
    img = draw_title_card(img, t - START)
    d = ImageDraw.Draw(img)
    for (ls, le, text) in LINES:
        if ls <= t <= le:
            draw_lyric(d, t, ls, le, text)
            break
    rel = t - START
    if rel < 0.8:
        img = Image.blend(Image.new("RGB", (W, H), (0, 0, 0)), img, rel / 0.8)
    elif rel > DUR - 2.0:
        img = Image.blend(img, Image.new("RGB", (W, H), (0, 0, 0)),
                          max(0.0, (rel - (DUR - 2.0)) / 2.0))
    return img


def render():
    total = int(DUR * FPS)
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    venc = (["-c:v", "h264_amf", "-b:v", "6M"] if "--gpu-encode" in sys.argv
            else ["-c:v", "libx264", "-preset", "medium", "-crf", "19"])
    cmd = [
        ffmpeg, "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-ss", str(START), "-t", str(DUR), "-i", _arg("--instrumental", "") or SONG,
        "-vf", f"scale={OUT_W}:{OUT_H}:flags=neighbor",
        "-af", f"afade=t=in:st=0:d=0.3,afade=t=out:st={max(DUR - 2.0, 0):.2f}:d=2",
        *venc, "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-shortest", OUT,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for i in range(total):
        proc.stdin.write(build_frame(START + i / FPS).tobytes())
    proc.stdin.close()
    rc = proc.wait()
    print("ffmpeg exit:", rc, "->", OUT)
    return rc


def stills():
    for t in [START + 2, START + DUR / 2, START + DUR - 2]:
        build_frame(t).resize((OUT_W, OUT_H), Image.NEAREST).save(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), f"clip_still_{int(t)}.png"))
        print("saved still", int(t))


if __name__ == "__main__":
    if "--stills" in sys.argv:
        stills()
    else:
        sys.exit(render() or 0)
