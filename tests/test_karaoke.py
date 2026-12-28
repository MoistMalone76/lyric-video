import importlib.util
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BACKEND = os.path.join(ROOT, "backend")
sys.path.insert(0, BACKEND)

from karaoke import karaoke_window  # noqa: E402

TIMES = [(10.0, 14.0), (15.0, 19.0), (20.0, 24.0)]


class KaraokeWindow(unittest.TestCase):
    def test_window_during_middle_line_shows_prev_current_next(self):
        self.assertEqual(karaoke_window(TIMES, 16.0),
                         [(0, "prev"), (1, "current"), (2, "next")])

    def test_window_in_gap_centres_upcoming_line(self):
        self.assertEqual(karaoke_window(TIMES, 14.5),
                         [(0, "prev"), (1, "current"), (2, "next")])
        self.assertEqual(karaoke_window(TIMES, 5.0),
                         [(0, "current"), (1, "next")])

    def test_window_after_last_line_keeps_centre_free(self):
        self.assertEqual(karaoke_window(TIMES, 30.0), [(2, "prev")])

    def test_window_with_no_lines_is_empty(self):
        self.assertEqual(karaoke_window([], 1.0), [])


def _dry_run(song_rel, title, style):
    return subprocess.run(
        [sys.executable, "-X", "utf8", os.path.join(BACKEND, "make_video.py"),
         "--song", os.path.join(BACKEND, *song_rel), "--title", title,
         "--style", style, "--karaoke", "--dry-run"],
        capture_output=True, text=True, encoding="utf-8", timeout=120)


class KaraokeCli(unittest.TestCase):
    def test_karaoke_dry_run_pixel(self):
        song = os.path.join(BACKEND, "songs", "DRTSP - Pulang", "DRTSP - Pulang.wav")
        if not os.path.exists(song):
            self.skipTest(f"missing song data: {song}")
        r = _dry_run(("songs", "DRTSP - Pulang", "DRTSP - Pulang.wav"),
                     "DRTSP - Pulang", "pixel")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("pixel", r.stdout)

    def test_karaoke_dry_run_cinematic(self):
        song = os.path.join(BACKEND, "songs", "Moon", "Moon.wav")
        if not os.path.exists(song):
            self.skipTest(f"missing song data: {song}")
        r = _dry_run(("songs", "Moon", "Moon.wav"), "Moon", "cinematic")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("cinematic", r.stdout)


class KaraokePixelFrame(unittest.TestCase):
    """Karaoke adds dimmed prev/next lines; the current line is unchanged."""

    @classmethod
    def setUpClass(cls):
        song = os.path.join(BACKEND, "songs", "DRTSP - Pulang", "DRTSP - Pulang.wav")
        if not os.path.exists(song):
            raise unittest.SkipTest(f"missing song data: {song}")
        code = r"""
import importlib.util, json, sys
import numpy as np
sys.path.insert(0, sys.argv[3])
song, pixel_py = sys.argv[1], sys.argv[2]
sys.argv = ["pixel_theme.py", "--song", song, "--title", "DRTSP - Pulang",
            "--karaoke", "--out", "unused.mp4"]
spec = importlib.util.spec_from_file_location("pixel_theme", pixel_py)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
t = 104.0  # line 8 (96.80-105.23); prev = line 7, next = line 9
karaoke = np.asarray(m.build_frame(t)).astype(int)
m.KARAOKE = False
normal = np.asarray(m.build_frame(t)).astype(int)
diff = np.abs(karaoke - normal).max(axis=2) > 30
bands = {"prev": (232, 312), "current": (352, 432), "next": (472, 552)}
print(json.dumps({k: int(diff[y0:y1].sum()) for k, (y0, y1) in bands.items()}))
"""
        r = subprocess.run(
            [sys.executable, "-c", code, song,
             os.path.join(BACKEND, "pixel_theme.py"), BACKEND],
            cwd=ROOT, capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise AssertionError("karaoke frame render failed:\n" + r.stderr)
        cls.counts = json.loads(r.stdout.strip().splitlines()[-1])

    def test_karaoke_adds_prev_and_next_lines(self):
        self.assertGreater(self.counts["prev"], 500)
        self.assertGreater(self.counts["next"], 500)

    def test_karaoke_leaves_current_line_unchanged(self):
        self.assertLess(self.counts["current"], 50)


if __name__ == "__main__":
    unittest.main()
