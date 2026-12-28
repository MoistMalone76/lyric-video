import os
import subprocess
import sys
import tempfile
import unittest

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BACKEND = os.path.join(ROOT, "backend")
sys.path.insert(0, BACKEND)

from make_instrumental import guide_path, instrumental_path, mix_guide, mix_instrumental  # noqa: E402


class MixInstrumental(unittest.TestCase):
    def test_sums_non_vocal_stems_and_ignores_vocals(self):
        stems = {
            "vocals": np.full((4, 2), 10.0, dtype=np.float32),
            "drums": np.full((4, 2), 1.0, dtype=np.float32),
            "bass": np.full((4, 2), 2.0, dtype=np.float32),
            "other": np.full((4, 2), 3.0, dtype=np.float32),
        }
        out = mix_instrumental(stems)
        self.assertEqual(out.shape, (4, 2))
        self.assertTrue(np.all(out == 6.0))

    def test_truncates_to_shortest_stem(self):
        stems = {
            "drums": np.ones((5, 1), dtype=np.float32),
            "bass": np.ones((3, 1), dtype=np.float32),
        }
        self.assertEqual(mix_instrumental(stems).shape, (3, 1))

    def test_vocals_only_raises(self):
        with self.assertRaises(ValueError):
            mix_instrumental({"vocals": np.ones((4, 2), dtype=np.float32)})


class InstrumentalCliReuse(unittest.TestCase):
    def test_existing_instrumental_is_reused_without_separation(self):
        with tempfile.TemporaryDirectory() as tmp:
            song = os.path.join(tmp, "Song.wav")
            with open(song, "wb") as f:
                f.write(b"fake")
            inst = instrumental_path(song)
            os.makedirs(os.path.dirname(inst))
            with open(inst, "wb") as f:
                f.write(b"fake")
            r = subprocess.run(
                [sys.executable, "-X", "utf8",
                 os.path.join(BACKEND, "make_instrumental.py"), "--song", song],
                capture_output=True, text=True, encoding="utf-8", timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("reusing", r.stdout)
            self.assertIn("instrumental:", r.stdout)

    def test_missing_song_is_a_named_error(self):
        r = subprocess.run(
            [sys.executable, "-X", "utf8",
             os.path.join(BACKEND, "make_instrumental.py"), "--song", "nope.wav"],
            capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(r.returncode, 2)
        self.assertIn("song not found", r.stdout)


class NoVocalsDryRun(unittest.TestCase):
    def _dry(self, song_rel, title, style):
        song = os.path.join(BACKEND, *song_rel)
        if not os.path.exists(song):
            self.skipTest(f"local song audio absent (not in repo): {song}")
        return subprocess.run(
            [sys.executable, "-X", "utf8", os.path.join(BACKEND, "make_video.py"),
             "--song", os.path.join(BACKEND, *song_rel), "--title", title,
             "--style", style, "--karaoke", "--no-vocals", "--dry-run"],
            capture_output=True, text=True, encoding="utf-8", timeout=120)

    def test_no_vocals_pixel_dry_run_names_instrumental(self):
        r = self._dry(("songs", "DRTSP - Pulang", "DRTSP - Pulang.wav"),
                      "DRTSP - Pulang", "pixel")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("_instrumental.wav", r.stdout)

    def test_no_vocals_cinematic_dry_run_names_instrumental(self):
        r = self._dry(("songs", "Moon", "Moon.wav"), "Moon", "cinematic")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("_instrumental.wav", r.stdout)


class MixGuide(unittest.TestCase):
    def test_level_scales_vocals_over_instrumental(self):
        inst = np.full((4, 1), 2.0, dtype=np.float32)
        voc = np.full((4, 1), 4.0, dtype=np.float32)
        self.assertTrue(np.all(mix_guide(inst, voc, 0.0) == 2.0))
        self.assertTrue(np.all(mix_guide(inst, voc, 0.25) == 3.0))
        self.assertTrue(np.all(mix_guide(inst, voc, 1.0) == 6.0))

    def test_level_out_of_range_raises(self):
        a = np.ones((2, 1), dtype=np.float32)
        for bad in (-0.1, 1.01):
            with self.assertRaises(ValueError):
                mix_guide(a, a, bad)

    def test_guide_path_encodes_percent(self):
        self.assertTrue(guide_path("Song.wav", 0.25).endswith("_vocalmix25.wav"))


class GuideMixCli(unittest.TestCase):
    def test_guide_mix_built_from_existing_stems(self):
        import soundfile as sf

        with tempfile.TemporaryDirectory() as tmp:
            song = os.path.join(tmp, "Song.wav")
            sf.write(song, np.zeros((4410, 2), dtype=np.float32), 44100)
            stems = os.path.join(tmp, "stems")
            os.makedirs(stems)
            sf.write(os.path.join(stems, "Song_instrumental.wav"),
                     np.full((4410, 2), 0.2, dtype=np.float32), 44100)
            sf.write(os.path.join(stems, "Song_vocals.wav"),
                     np.full((4410, 2), 0.4, dtype=np.float32), 44100)
            r = subprocess.run(
                [sys.executable, "-X", "utf8",
                 os.path.join(BACKEND, "make_instrumental.py"), "--song", song,
                 "--vocal-level", "0.25"],
                capture_output=True, text=True, encoding="utf-8", timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("guide mix:", r.stdout)
            data, _sr = sf.read(guide_path(song, 0.25), always_2d=True)
            self.assertAlmostEqual(float(data.mean()), 0.3, places=3)

    def test_invalid_vocal_level_rejected(self):
        r = subprocess.run(
            [sys.executable, "-X", "utf8",
             os.path.join(BACKEND, "make_instrumental.py"), "--song", "x.wav",
             "--vocal-level", "1.5"],
            capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(r.returncode, 2)
        self.assertIn("out of range", r.stdout)


class VocalLevelDryRun(unittest.TestCase):
    def _dry(self, *extra):
        song = os.path.join(BACKEND, "songs", "DRTSP - Pulang", "DRTSP - Pulang.wav")
        if not os.path.exists(song):
            self.skipTest(f"local song audio absent (not in repo): {song}")
        return subprocess.run(
            [sys.executable, "-X", "utf8", os.path.join(BACKEND, "make_video.py"),
             "--song", os.path.join(BACKEND, "songs", "DRTSP - Pulang",
                                    "DRTSP - Pulang.wav"),
             "--title", "DRTSP - Pulang", "--style", "pixel", "--karaoke",
             *extra, "--dry-run"],
            capture_output=True, text=True, encoding="utf-8", timeout=120)

    def test_guide_level_dry_run_names_mix_file(self):
        r = self._dry("--vocal-level", "0.25")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("_vocalmix25.wav", r.stdout)

    def test_level_zero_is_instrumental(self):
        r = self._dry("--vocal-level", "0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("_instrumental.wav", r.stdout)

    def test_level_one_is_original_mix(self):
        r = self._dry("--vocal-level", "1.0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("vocalmix", r.stdout)

    def test_invalid_level_rejected(self):
        r = self._dry("--vocal-level", "2")
        self.assertEqual(r.returncode, 2)
        self.assertIn("out of range", r.stdout)


if __name__ == "__main__":
    unittest.main()
