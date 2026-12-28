"""Regression tests for the DRTSP - Pulang lyric video.

Run from the project root:  python -m unittest discover -s tests -v
Covers: timing/lyric/LRC integrity, the lyric fixes found by the timing audit,
the kampung theme, the intro title cards (full video + vertical clip) and the
high-contrast equalizer colours. Media-file checks skip when the render or
imageio_ffmpeg is unavailable.
"""
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND = os.path.join(ROOT, "backend")
SONG_DIR = os.path.join(BACKEND, "songs", "DRTSP - Pulang")
MOON = os.path.join(BACKEND, "songs", "Moon", "Moon.wav")
SONG = os.path.join(SONG_DIR, "DRTSP - Pulang.wav")
BASE = os.path.join(SONG_DIR, "DRTSP - Pulang")
TITLE = "DRTSP - Pulang"
FULL_MP4 = os.path.join(ROOT, TITLE + ".mp4")
CLIP_MP4 = os.path.join(ROOT, TITLE + " clip.mp4")


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _read_source(name):
    with open(os.path.join(BACKEND, name), encoding="utf-8") as f:
        return f.read()


def _lines():
    return _load_json(BASE + ".timing.json")["lines"]


def _word(line, index):
    return line["words"][index]


class TimingIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = _load_json(BASE + ".timing.json")
        cls.lines = cls.data["lines"]
        with open(BASE + ".lyrics.txt", encoding="utf-8-sig") as f:
            cls.sheet = [ln.strip() for ln in f if ln.strip()]

    def test_assets_use_new_song_name(self):
        self.assertEqual(self.data["song"], "DRTSP - Pulang.wav")
        if not os.path.exists(SONG):
            self.skipTest(f"local song audio absent (not in repo): {SONG}")
        self.assertTrue(os.path.exists(SONG))
        self.assertTrue(os.path.exists(os.path.join(SONG_DIR, "stems", "DRTSP - Pulang_vocals.wav")))

    def test_displayed_text_matches_corrected_lyric_sheet(self):
        self.assertEqual(len(self.sheet), 26)
        self.assertEqual([ln["text"] for ln in self.lines], self.sheet)
        for i, ln in enumerate(self.lines):
            self.assertEqual(" ".join(w["w"] for w in ln["words"]), ln["text"], f"line {i}")
        # Corrected spelling and no stage directions / ASR artefacts.
        self.assertIn("Biar ribut menghentam dada,", self.sheet)
        joined = "\n".join(self.sheet)
        for bad in ("menghentak", "Terima kasih", "SDI Media", "(", "["):
            self.assertNotIn(bad, joined)

    def test_times_are_monotonic_and_words_inside_lines(self):
        prev_end = 0.0
        for i, ln in enumerate(self.lines):
            self.assertLess(ln["start"], ln["end"], f"line {i}")
            self.assertGreaterEqual(ln["start"], prev_end - 1e-9, f"line {i} overlaps previous")
            prev_end = ln["end"]
            prev_w = ln["start"]
            for w in ln["words"]:
                self.assertLess(w["start"], w["end"], f"line {i} word {w['w']}")
                self.assertGreaterEqual(w["start"], prev_w - 1e-9, f"line {i} word {w['w']}")
                self.assertGreaterEqual(w["start"], ln["start"] - 1e-9, f"line {i} word {w['w']}")
                self.assertLessEqual(w["end"], ln["end"] + 1e-9, f"line {i} word {w['w']}")
                prev_w = w["end"]

    def test_lrc_matches_timing(self):
        with open(BASE + ".lrc", encoding="utf-8") as f:
            rows = [ln.rstrip("\n") for ln in f if ln.strip()]
        self.assertEqual(rows[0], f"[ti:{TITLE}]")
        self.assertEqual(len(rows) - 1, len(self.lines))
        for ln, row in zip(self.lines, rows[1:]):
            m = int(ln["start"] // 60)
            s = ln["start"] - m * 60
            self.assertEqual(row, f"[{m:02d}:{s:05.2f}]{ln['text']}")


class AuditedTimings(unittest.TestCase):
    """Boundaries confirmed by vocal-stem energy + prompted ASR slices."""

    @classmethod
    def setUpClass(cls):
        cls.lines = _lines()

    def assertNear(self, value, expected, tol=0.12, msg=None):
        self.assertAlmostEqual(value, expected, delta=tol, msg=msg)

    def test_line_2_laut_not_late(self):
        ln = self.lines[2]
        self.assertEqual(ln["text"], "Laut luas telah ku seberang,")
        self.assertNear(ln["start"], 57.95)
        self.assertNear(_word(ln, 0)["start"], 57.95)
        self.assertNear(_word(ln, 2)["start"], 60.65)  # telah after the breath

    def test_line_8_gema_held_over_vocal_run(self):
        ln = self.lines[8]
        self.assertEqual(ln["text"], "Dengarlah gema... suara negeri!")
        gema = _word(ln, 1)
        suara = _word(ln, 2)
        self.assertNear(gema["start"], 98.04)
        self.assertNear(gema["end"], 103.45, tol=0.15)
        self.assertNear(suara["start"], 103.50, tol=0.15)
        self.assertNear(_word(ln, 3)["end"], 105.20, tol=0.15)

    def test_line_13_biar_starts_at_vocal_onset(self):
        ln = self.lines[13]
        self.assertEqual(ln["text"], "Biar ribut menghentam dada,")
        self.assertNear(ln["start"], 153.60, tol=0.1)
        self.assertNear(_word(ln, 0)["start"], 153.60, tol=0.1)
        self.assertNear(_word(ln, 0)["end"], 155.25, tol=0.15)
        self.assertNear(_word(ln, 1)["start"], 155.25, tol=0.15)
        self.assertNear(_word(ln, 2)["start"], 156.30, tol=0.1)
        self.assertNear(_word(ln, 2)["end"], 157.34, tol=0.1)
        self.assertNear(_word(ln, 3)["start"], 157.40, tol=0.1)

    def test_line_16_ends_before_line_17_onset(self):
        self.assertLessEqual(self.lines[16]["end"], self.lines[17]["start"] + 1e-9)
        self.assertNear(self.lines[17]["start"], 179.72, tol=0.1)

    def test_line_17_hujung_and_dunia(self):
        ln = self.lines[17]
        self.assertEqual(ln["text"], "Walau ke hujung dunia ku pergi...")
        self.assertNear(_word(ln, 0)["start"], 179.72, tol=0.1)
        self.assertNear(_word(ln, 2)["start"], 180.26, tol=0.1)
        self.assertNear(_word(ln, 2)["end"], 181.14, tol=0.12)
        self.assertNear(_word(ln, 3)["start"], 181.14, tol=0.12)
        self.assertNear(_word(ln, 3)["end"], 183.38, tol=0.12)
        self.assertNear(_word(ln, 5)["start"], 183.52, tol=0.12)

    def test_line_18_tempatku_not_late(self):
        ln = self.lines[18]
        self.assertEqual(ln["text"], "Tanah ini jua tempatku mati.")
        self.assertNear(_word(ln, 2)["start"], 186.99, tol=0.1)
        self.assertNear(_word(ln, 2)["end"], 187.70, tol=0.1)
        self.assertNear(_word(ln, 3)["start"], 187.72, tol=0.12)
        self.assertNear(_word(ln, 3)["end"], 190.05, tol=0.12)
        self.assertNear(_word(ln, 4)["start"], 190.10, tol=0.12)

    def test_line_19_gendang_not_late(self):
        ln = self.lines[19]
        self.assertEqual(ln["text"], "Dengar! Gendang bertingkah!")
        self.assertNear(_word(ln, 0)["start"], 192.68, tol=0.1)
        self.assertNear(_word(ln, 1)["start"], 197.72, tol=0.12)
        self.assertNear(_word(ln, 1)["end"], 198.95, tol=0.12)
        self.assertNear(_word(ln, 2)["start"], 199.12, tol=0.12)
        self.assertNear(_word(ln, 2)["end"], 200.20, tol=0.15)

    def test_line_23_pudar(self):
        ln = self.lines[23]
        self.assertEqual(ln["text"], "Kasih takkan pudar!")
        self.assertNear(_word(ln, 0)["start"], 211.12, tol=0.1)
        self.assertNear(_word(ln, 1)["start"], 211.60, tol=0.12)
        self.assertNear(_word(ln, 1)["end"], 212.50, tol=0.12)
        self.assertNear(_word(ln, 2)["start"], 212.60, tol=0.12)
        self.assertNear(_word(ln, 2)["end"], 213.60, tol=0.12)

    def test_line_25_jiwa_starts_at_227(self):
        line24, line25 = self.lines[24], self.lines[25]
        self.assertEqual(line24["text"], "Langkah pulang...")
        self.assertEqual(line25["text"], "Jiwa kembali...")
        self.assertNear(line24["start"], 224.70, tol=0.1)
        self.assertNear(_word(line24, 1)["start"], 225.80, tol=0.12)
        self.assertNear(_word(line24, 1)["end"], 227.10, tol=0.12)
        self.assertLessEqual(line24["end"], line25["start"] + 1e-9)
        self.assertNear(line25["start"], 227.20, tol=0.1)
        self.assertNear(_word(line25, 0)["start"], 227.20, tol=0.1)
        self.assertNear(_word(line25, 0)["end"], 231.40, tol=0.15)
        self.assertNear(_word(line25, 1)["start"], 231.45, tol=0.15)
        self.assertNear(_word(line25, 1)["end"], 233.15, tol=0.15)
        self.assertNear(line25["end"], 236.10, tol=0.15)

    def test_intro_line_holds_over_vocal_tail(self):
        self.assertNear(self.lines[0]["end"], 17.00, tol=0.15)
        self.assertNear(self.lines[1]["end"], 26.65, tol=0.15)


class ThemeAndStyle(unittest.TestCase):
    def test_cached_theme_is_kampung(self):
        theme = _load_json(BASE + ".theme.json")
        self.assertEqual(theme.get("theme"), "kampung")
        self.assertEqual(theme.get("palette_name"), "kampung")
        self.assertEqual(theme.get("scene"), "kampung")
        self.assertEqual(theme.get("particles"), "fireflies")
        self.assertEqual(theme.get("celestial", {}).get("type"), "moon")

    def test_registry_entry(self):
        reg = _load_json(os.path.join(BACKEND, "theme_registry.json"))
        self.assertEqual(reg["DRTSP - Pulang.wav"],
                         {"scene": "kampung", "particles": "fireflies",
                          "palette": "kampung", "mood": "energetic"})
        self.assertNotIn("Pulang ke Asal.wav", reg)

    def test_theme_hint_recognises_pulang(self):
        sys.path.insert(0, BACKEND)
        try:
            import make_video
        finally:
            sys.path.remove(BACKEND)
        self.assertEqual(make_video.theme_hint(SONG, TITLE), "kampung")
        self.assertIsNone(make_video.theme_hint(MOON, "Moon"))

    def test_make_video_dry_run_routing(self):
        for needed in (SONG, MOON):
            if not os.path.exists(needed):
                self.skipTest(f"local song audio absent (not in repo): {needed}")

        def dry(song, title):
            return subprocess.run(
                [sys.executable, os.path.join(BACKEND, "make_video.py"),
                 "--song", song, "--title", title, "--dry-run"],
                cwd=ROOT, capture_output=True, text=True, timeout=60)
        r = dry(SONG, TITLE)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("pixel", r.stdout)
        self.assertIn("song theme: kampung", r.stdout)
        r = dry(MOON, "Moon")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("cinematic", r.stdout)
        self.assertNotIn("song theme", r.stdout)

    def test_equalizer_contrast_colours(self):
        px = _read_source("pixel_theme.py")
        clip = _read_source("make_clip.py")
        self.assertIn("SPECTRUM_A = (64, 232, 255)", px)
        self.assertIn("SPECTRUM_B = (205, 255, 225)", px)
        self.assertIn("lerp(SPECTRUM_A, SPECTRUM_B", px)
        self.assertIn("lerp((64, 232, 255), (205, 255, 225)", clip)

    def test_intro_title_card_in_full_video(self):
        px = _read_source("pixel_theme.py")
        self.assertIn("INTRO_TITLE_IN = 0.4", px)
        self.assertIn("INTRO_TITLE_HOLD = 5.0", px)
        self.assertIn("INTRO_TITLE_OUT = 6.5", px)
        self.assertIn("def draw_intro_title(", px)
        self.assertIn("draw_intro_title(layer, t)", px)
        self.assertIn('sub = "LYRIC VIDEO"', px)
        self.assertIn("def _artist_in_title()", px)


class ClipTitleCard(unittest.TestCase):
    """Renders real frames through make_clip in a subprocess (no ffmpeg needed)."""

    @classmethod
    def setUpClass(cls):
        code = r"""
import importlib.util, json, sys
import numpy as np
song, clip_py = sys.argv[1], sys.argv[2]
sys.argv = ["make_clip.py", "--song", song, "--title", "DRTSP - Pulang",
            "--start", "96", "--end", "120"]
spec = importlib.util.spec_from_file_location("make_clip", clip_py)
mc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mc)
def bright(arr, x0, x1, y0, y1):
    reg = arr[y0:y1, x0:x1].astype(int)
    return int(((reg[..., 0] > 200) & (reg[..., 1] > 170) & (reg[..., 2] > 120)).sum())
out = {"W": mc.W, "H": mc.H, "in": mc.CLIP_TITLE_IN, "out": mc.CLIP_TITLE_OUT, "frames": {}}
for rel in (1.5, 6.5):
    arr = np.asarray(mc.build_frame(96 + rel))
    out["frames"][str(rel)] = {
        # the moon sits at x 190-214, y 138-162; exclude it from the card band
        "title_band": bright(arr, 20, 180, 100, 205) + bright(arr, 222, 250, 100, 205),
        "lyric_rows": bright(arr, 20, 250, 215, 272),
        "moon": bright(arr, 185, 220, 135, 166),
    }
print(json.dumps(out))
"""
        r = subprocess.run(
            [sys.executable, "-c", code, SONG, os.path.join(BACKEND, "make_clip.py")],
            cwd=ROOT, capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            raise AssertionError("make_clip frame render failed:\n" + r.stderr)
        cls.res = json.loads(r.stdout.strip().splitlines()[-1])

    def test_card_visible_at_clip_start_and_gone_later(self):
        self.assertLess(self.res["in"], 1.5)
        self.assertGreater(self.res["out"], 1.5)
        self.assertGreater(self.res["frames"]["1.5"]["title_band"], 800)
        self.assertLess(self.res["frames"]["6.5"]["title_band"], 40)

    def test_card_does_not_cover_first_lyric(self):
        # Line 8 (Dengarlah gema...) is on screen from 96.80 s, under the card.
        self.assertGreater(self.res["frames"]["1.5"]["lyric_rows"], 400)

    def test_moon_visible_after_card(self):
        self.assertGreater(self.res["frames"]["6.5"]["moon"], 100)


class RenderedMedia(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import imageio_ffmpeg  # noqa: F401
        except Exception as exc:  # pragma: no cover
            raise unittest.SkipTest(f"imageio_ffmpeg unavailable: {exc}")

    def _probe(self, path):
        if not os.path.exists(path):
            self.skipTest(f"render missing: {path}")
        import imageio_ffmpeg
        gen = imageio_ffmpeg.read_frames(path)
        meta = next(gen)
        gen.close()
        frames, secs = imageio_ffmpeg.count_frames_and_secs(path)
        return meta, frames, secs

    def test_full_video(self):
        meta, frames, secs = self._probe(FULL_MP4)
        self.assertEqual(tuple(meta["size"]), (1280, 720))
        self.assertGreater(secs, 240.0)
        self.assertLess(secs, 255.0)
        self.assertGreater(frames, 7000)

    def test_clip_video(self):
        meta, frames, secs = self._probe(CLIP_MP4)
        self.assertEqual(tuple(meta["size"]), (1080, 1920))
        # Tightened window 96-120 s: ends on the last sung word, no lyric-free outro.
        self.assertAlmostEqual(secs, 24.0, delta=0.5)
        self.assertAlmostEqual(frames, 24 * 30, delta=15)

    def test_old_name_outputs_removed(self):
        stale = [n for n in os.listdir(ROOT)
                 if n.startswith("Pulang ke Asal") and n.lower().endswith((".mp4", ".lrc", ".png"))]
        self.assertEqual(stale, [])


if __name__ == "__main__":
    unittest.main()
