# Lottery driver: draws a render style for a song (reproducibly, seeded by the
# song name) and renders it. Both styles are theme-generated from the song.
# --theme selects a named pixel preset (e.g. kampung) and forces pixel style;
# --scene overrides the scene. Without --theme, pixel_theme.py still auto-detects
# a theme from the title/lyrics (e.g. "Pulang" -> kampung).
#
# Usage: python make_video.py --song "backend\songs\Song\Song.wav" --title "Title"
#                             [--style pixel|cinematic] [--theme kampung]
#                             [--scene SCENE] [--karaoke] [--no-clip] [--dry-run]
# --karaoke draws the sung line centred with word highlight plus the
# neighbouring lines dimmed above/below (pixel and cinematic).
# --no-vocals renders to the instrumental stem (stems\<song>_instrumental.wav,
# built by make_instrumental.py when missing) instead of the full mix.
# --vocal-level 0.25 instead plays instrumental + 25% vocals (guide vocal).
# --song may also be a song folder (backend\songs\<Song>) or just the folder
# name. Layout: backend\songs\<Song>\<Song>.<audio|timing.json|lrc|theme.json|
# lyrics.txt|translations.txt> and backend\songs\<Song>\stems\<Song>_vocals.wav.
import hashlib
import json
import os
import random
import subprocess
import sys

BACK = os.path.dirname(os.path.abspath(__file__))


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def chorus_window(song):
    """Auto-detect the chorus: second occurrence of the most repeated line
    that still leaves room for a 32s clip."""
    timing = os.path.splitext(song)[0] + ".timing.json"
    if not os.path.exists(timing):
        return None
    with open(timing, encoding="utf-8") as f:
        lines = json.load(f)["lines"]
    song_end = lines[-1]["end"] if lines else 0.0
    from collections import Counter
    texts = [ln["text"] for ln in lines]
    best = None
    for text, count in Counter(texts).items():
        if count < 2:
            continue
        occ = [i for i, t in enumerate(texts) if t == text]
        start = max(0.0, lines[occ[1]]["start"] - 0.6)
        if start + 32.0 > song_end + 1.0:
            continue
        cand = (count, -start, start)
        if best is None or cand > best:
            best = cand
    if best is None:
        return None
    start = best[2]
    return round(start, 2), round(start + 32.0, 2)


def theme_hint(song, title):
    """Song-theme clue from the title and lyric text (e.g. kampung/hometown)."""
    parts = [title]
    for ext in (".timing.json", ".lyrics.txt"):
        p = os.path.splitext(song)[0] + ext
        if os.path.exists(p):
            try:
                if ext == ".timing.json":
                    with open(p, encoding="utf-8") as f:
                        parts += [ln.get("text", "") for ln in json.load(f).get("lines", [])]
                else:
                    with open(p, encoding="utf-8-sig") as f:
                        parts.append(f.read())
            except Exception:
                pass
    text = " ".join(parts).lower()
    if "kampung" in text or "pulang" in text or "balik kampung" in text:
        return "kampung"
    return None


def main():
    song = _arg("--song", None)
    if not song:
        print("usage: make_video.py --song Song.wav [--title Title] [--style pixel|cinematic]")
        return 2
    # Accept a song name / folder under backend\songs as well as a file path.
    if not os.path.exists(song) and os.path.exists(os.path.join(BACK, "songs", song)):
        song = os.path.join(BACK, "songs", song)
    if os.path.isdir(song):
        found = [f for f in sorted(os.listdir(song))
                 if f.lower().endswith((".wav", ".flac", ".mp3", ".m4a"))]
        if not found:
            print(f"no audio file in {song}")
            return 2
        song = os.path.join(song, found[0])
    if not os.path.exists(song):
        print(f"song not found: {song}")
        return 2
    title = _arg("--title", os.path.splitext(os.path.basename(song))[0])
    # Final videos live in the project root (backend\songs holds the sources).
    out = _arg("--out", os.path.join(os.path.dirname(BACK), title + ".mp4"))
    style = _arg("--style", None)
    karaoke = "--karaoke" in sys.argv
    no_vocals = "--no-vocals" in sys.argv
    _base = os.path.splitext(os.path.basename(song))[0]
    _stems = os.path.join(os.path.dirname(os.path.abspath(song)), "stems")
    instrumental = os.path.join(_stems, _base + "_instrumental.wav")
    # --vocal-level L: play instrumental + L*vocals (guide vocal). 0 = same as
    # --no-vocals; 1 = original mix (no override). Overrides --no-vocals.
    vocal_level = None
    if "--vocal-level" in sys.argv:
        _raw = _arg("--vocal-level", None)
        try:
            vocal_level = float(_raw)
        except (TypeError, ValueError):
            print(f"ERROR: --vocal-level {_raw!r} is not a number (use 0.0-1.0)")
            return 2
        if not 0.0 <= vocal_level <= 1.0:
            print(f"ERROR: --vocal-level {vocal_level} out of range (use 0.0-1.0)")
            return 2
    play_audio = None
    if vocal_level is not None and vocal_level < 1.0:
        if vocal_level == 0:
            play_audio = instrumental
        else:
            play_audio = os.path.join(_stems, f"{_base}_vocalmix{round(vocal_level * 100)}.wav")
    elif no_vocals:
        play_audio = instrumental
    theme = _arg("--theme", None)
    scene = _arg("--scene", None)
    if theme is None and style != "cinematic":
        theme = theme_hint(song, title)
    if theme and style is None:
        style = "pixel"  # named theme presets are pixel-art scenes
    if style is None:
        seed = int(hashlib.sha1(os.path.basename(song).encode()).hexdigest()[:8], 16)
        style = random.Random(seed).choice(["pixel", "cinematic"])
    print(f"lottery picked: {style}")
    if theme:
        print(f"song theme: {theme}")
    if play_audio is not None:
        print(f"instrumental: {play_audio}")
        if vocal_level is not None:
            print(f"vocal level: {vocal_level}")
    if "--dry-run" in sys.argv:
        return 0
    if play_audio is not None and not os.path.exists(play_audio):
        inst_cmd = [sys.executable, os.path.join(BACK, "make_instrumental.py"),
                    "--song", song]
        if vocal_level is not None and vocal_level > 0:
            inst_cmd += ["--vocal-level", str(vocal_level)]
        rc = subprocess.call(inst_cmd)
        if rc != 0 or not os.path.exists(play_audio):
            print("ERROR: instrumental/guide stem unavailable; "
                  "not rendering with vocals. Fix separation (see above) and retry.")
            return rc or 1
    if style == "pixel":
        cmd = [sys.executable, os.path.join(BACK, "pixel_theme.py"),
               "--song", song, "--title", title, "--out", out]
        if theme:
            cmd += ["--theme", theme]
        if scene:
            cmd += ["--scene", scene]
        if karaoke:
            cmd += ["--karaoke"]
        if play_audio is not None:
            cmd += ["--instrumental", play_audio]
    else:
        # Cinematic scenes cannot render a pixel theme preset; if a theme is
        # requested explicitly, render it with pixel_theme instead.
        if theme:
            print("cinematic cannot render this theme; switching to pixel style")
            style = "pixel"
            cmd = [sys.executable, os.path.join(BACK, "pixel_theme.py"),
                   "--song", song, "--title", title, "--out", out,
                   "--theme", theme] + (["--karaoke"] if karaoke else []) \
                  + (["--instrumental", play_audio] if play_audio is not None else [])
            if scene:
                cmd += ["--scene", scene]
        else:
            cmd = [sys.executable, os.path.join(BACK, "render_cine.py"),
                   "--song", song, "--title", title, "--out", out]
            if scene:
                cmd += ["--scene", scene]
            if karaoke:
                cmd += ["--karaoke"]
            if play_audio is not None:
                cmd += ["--instrumental", play_audio]
    rc = subprocess.call(cmd)

    # vertical social clip (chorus section), when a pixel theme exists
    if rc == 0 and "--no-clip" not in sys.argv:
        win = chorus_window(song)
        if win and os.path.exists(os.path.splitext(song)[0] + ".theme.json"):
            clip_out = os.path.splitext(out)[0] + " clip.mp4"
            print(f"social clip: {win[0]:.1f}s - {win[1]:.1f}s")
            clip_cmd = [sys.executable, os.path.join(BACK, "make_clip.py"),
                        "--song", song, "--title", title,
                        "--start", str(win[0]), "--end", str(win[1]),
                        "--out", clip_out]
            if play_audio is not None:
                clip_cmd += ["--instrumental", play_audio]
            subprocess.call(clip_cmd)
    return rc


if __name__ == "__main__":
    sys.exit(main())
