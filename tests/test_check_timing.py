"""Tests for the generic timing checker (backend/check_timing.py).

Run from the project root:  python -m unittest discover -s tests -v
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND = os.path.join(ROOT, "backend")
CHECKER = os.path.join(BACKEND, "check_timing.py")


def run_checker(*args):
    return subprocess.run([sys.executable, CHECKER, *args], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=120)


def write_timing(dirpath, lines, name="song"):
    base = os.path.join(dirpath, name)
    with open(base + ".timing.json", "w", encoding="utf-8") as f:
        json.dump({"song": "song.wav", "lines": lines}, f, ensure_ascii=False, indent=1)
    return base


def line(start, end, words_text, word_times):
    return {"start": start, "end": end, "text": words_text,
            "words": [{"w": w, "start": s, "end": e}
                      for (w, (s, e)) in zip(words_text.split(), word_times)]}


class GenericChecker(unittest.TestCase):
    def test_default_run_checks_moon(self):
        r = run_checker("--quiet", "--no-vocals")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("using default", r.stdout)
        self.assertIn("Moon.timing.json", r.stdout)
        self.assertIn("internal errors: 0", r.stdout)
        self.assertIn("result: OK", r.stdout)

    def test_pulang_clean_with_vocal_stem(self):
        stem = os.path.join(BACKEND, "songs", "DRTSP - Pulang", "stems",
                            "DRTSP - Pulang_vocals.wav")
        if not os.path.exists(stem):
            self.skipTest(f"local vocal stem absent (not in repo): {stem}")
        r = run_checker(os.path.join(BACKEND, "songs", "DRTSP - Pulang", "DRTSP - Pulang.wav"), "--quiet")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("lines: 26  words: 91", r.stdout)
        self.assertIn("internal errors: 0", r.stdout)
        self.assertIn("vocal warnings: 0", r.stdout)
        self.assertIn("DRTSP - Pulang_vocals.wav", r.stdout)
        self.assertRegex(r.stdout, r"first sustained vocal onset: \d+\.\d\ds")
        self.assertIn("result: OK (0 errors, 0 warnings)", r.stdout)

    def test_pulang_with_lyrics_and_lrc(self):
        # No --no-lyrics/--no-lrc: both sibling files are auto-detected.
        r = run_checker(os.path.join(BACKEND, "songs", "DRTSP - Pulang",
                                     "DRTSP - Pulang.timing.json"),
                        "--no-vocals", "--quiet")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("internal errors: 0", r.stdout)
        self.assertIn("result: OK", r.stdout)

    def test_internal_errors_name_line_field_and_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            lines = [
                # words spell a different text, last word pokes past the line end
                {"start": 1.0, "end": 4.0, "text": "hello there",
                 "words": [{"w": "hello", "start": 1.0, "end": 1.5},
                           {"w": "world", "start": 3.5, "end": 4.5}]},
                # overlaps line 0, has a backwards word
                line(3.0, 6.0, "foo bar", [(3.0, 3.5), (4.0, 3.8)]),
                line(6.5, 8.0, "ok", [(6.6, 7.0)]),
            ]
            base = write_timing(tmp, lines)
            r = run_checker(base, "--no-lyrics", "--no-lrc", "--no-vocals", "--quiet")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("line 0: words do not spell the line text 'hello there'", r.stdout)
        self.assertIn("line 0 word 1 'world': ends at 4.50s, after line end 4.00s", r.stdout)
        self.assertIn("line 1: starts at 3.00s, before line 0 ends at 4.00s", r.stdout)
        self.assertIn("line 1 word 1 'bar': start 4.00 >= end 3.80", r.stdout)
        self.assertIn("result: FAILED", r.stdout)

    def test_lyrics_sheet_and_lrc_mismatches_are_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = write_timing(tmp, [line(1.0, 2.0, "alpha beta", [(1.0, 1.4), (1.5, 1.9)]),
                                      line(2.5, 3.5, "gamma", [(2.5, 3.0)])])
            with open(base + ".lyrics.txt", "w", encoding="utf-8") as f:
                f.write("alpha beta\ngamma delta\n")
            with open(base + ".lrc", "w", encoding="utf-8") as f:
                f.write("[ti:Test]\n[00:01.00]alpha beta\n[00:02.90]gamma delta\n")
            r = run_checker(base, "--no-vocals", "--quiet")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("line 1: timing text 'gamma' != lyrics sheet 'gamma delta'", r.stdout)
        self.assertIn("LRC row 2: timestamp 2.90s != line start 2.50s", r.stdout)
        self.assertIn("LRC row 2: text 'gamma delta' != timing text 'gamma'", r.stdout)
        self.assertIn("result: FAILED", r.stdout)

    def test_word_order_overlap_is_warning_unless_strict(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = write_timing(tmp, [
                line(1.0, 3.0, "one two three", [(1.0, 1.4), (1.3, 1.8), (2.0, 2.5)]),
            ])
            r = run_checker(base, "--no-lyrics", "--no-lrc", "--no-vocals", "--quiet")
            strict = run_checker(base, "--no-lyrics", "--no-lrc", "--no-vocals",
                                 "--quiet", "--strict")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("internal warnings: 1", r.stdout)
        self.assertIn("line 0 word 1 'two': starts at 1.30s before the previous word ends at 1.40s",
                      r.stdout)
        self.assertIn("result: OK (0 errors, 1 warnings)", r.stdout)
        self.assertEqual(strict.returncode, 1, strict.stdout + strict.stderr)
        self.assertIn("result: FAILED", strict.stdout)

    def test_asr_crosscheck(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = write_timing(tmp, [line(10.0, 12.0, "first", [(10.2, 11.5)]),
                                      line(20.0, 22.0, "second", [(20.2, 21.5)])])
            asr = os.path.join(tmp, "asr.txt")
            with open(asr, "w", encoding="utf-8") as f:
                f.write("[  10.20 -   12.00] first\n[  15.00 -   17.00] second\n")
            r = run_checker(base, "--no-lyrics", "--no-lrc", "--no-vocals", "--quiet",
                            "--asr", asr)
            strict = run_checker(base, "--no-lyrics", "--no-lrc", "--no-vocals", "--quiet",
                                 "--asr", asr, "--strict")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ASR warnings: 1", r.stdout)
        self.assertIn("line 1: starts at 20.00s but the nearest ASR segment starts at 15.00s",
                      r.stdout)
        self.assertIn("result: OK (0 errors, 1 warnings)", r.stdout)
        self.assertEqual(strict.returncode, 1, strict.stdout + strict.stderr)

    def test_vocal_stem_warnings(self):
        try:
            import numpy as np
            import soundfile as sf
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"numpy/soundfile unavailable: {exc}")
        with tempfile.TemporaryDirectory() as tmp:
            write_timing(tmp, [line(0.2, 1.0, "a", [(0.3, 0.9)]),
                                line(2.0, 3.0, "b", [(2.1, 2.9)])])
            stems = os.path.join(tmp, "stems")
            os.makedirs(stems)
            sr = 16000
            y = np.zeros(sr * 4, dtype="float32")
            tone = np.arange(int(sr * 0.9)) / sr
            at = int(sr * 2.1)
            y[at:at + len(tone)] = 0.2 * np.sin(2 * np.pi * 220 * tone)
            sf.write(os.path.join(stems, "song_vocals.wav"), y, sr)
            r = run_checker(os.path.join(tmp, "song.timing.json"),
                            "--no-lyrics", "--no-lrc", "--quiet")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("song_vocals.wav", r.stdout)
        self.assertIn("only 0.00s of vocal activity", r.stdout)
        self.assertIn("first line starts at 0.20s but the first sustained vocal onset is at",
                      r.stdout)
        self.assertIn("result: OK (0 errors,", r.stdout)

    def test_resolve_timing_paths(self):
        sys.path.insert(0, BACKEND)
        try:
            import check_timing
        finally:
            sys.path.remove(BACKEND)
        # paths: timing file, song/base path, base without suffix
        with tempfile.TemporaryDirectory() as tmp:
            base = write_timing(tmp, [line(1.0, 2.0, "a", [(1.0, 1.5)])])
            for arg in (base + ".timing.json", base, base + ".wav"):
                timing, got_base = check_timing.resolve_timing(arg)
                self.assertEqual(os.path.normcase(timing),
                                 os.path.normcase(base + ".timing.json"), arg)
                self.assertEqual(os.path.normcase(got_base), os.path.normcase(base), arg)
        with self.assertRaises(FileNotFoundError):
            check_timing.resolve_timing(os.path.join(tmp, "missing.wav"))

    def test_missing_timing_exits_2(self):
        r = run_checker(os.path.join(BACKEND, "does-not-exist.wav"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("no timing file found", r.stderr)

    def test_unreadable_timing_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "broken.timing.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write("{not json")
            r = run_checker(p, "--quiet")
        self.assertEqual(r.returncode, 2)
        self.assertIn("cannot read", r.stderr)


if __name__ == "__main__":
    unittest.main()
