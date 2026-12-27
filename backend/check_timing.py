"""Validate a lyric timing file: internal consistency + optional cross-checks.

Usage:
    python backend/check_timing.py [TIMING_OR_SONG] [options]

TIMING_OR_SONG may be a ``*.timing.json`` path, a song/base path (``.timing.json``
is added), or omitted (defaults to
``backend\\songs\\Moon\\Moon.timing.json``). Relative paths are resolved from
the current directory.

Checks:
  * internal: line/word durations, line overlaps, word order, words inside their
    line window, words re-assembling the line text, audio bounds;
  * lyrics sheet (``<base>.lyrics.txt`` when present, or ``--lyrics``);
  * LRC file (``<base>.lrc`` when present): timestamps and text vs timing;
  * isolated vocal stem (``<song folder>\\stems\\<song>_vocals.wav`` when present,
    or ``--vocals``): first sustained onset and each line start vs active regions;
  * ASR transcript (``--asr FILE``, ``[start - end] text`` rows): line starts
    vs independent segment starts.

Exit codes: 0 = no errors (warnings allowed unless ``--strict``), 1 = errors
(or warnings with ``--strict``), 2 = bad usage / unreadable timing file.
"""
import argparse
import json
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BACKEND = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TIMING = os.path.join(BACKEND, "songs", "Moon", "Moon.timing.json")

AUDIO_EXTS = (".wav", ".mp3", ".flac", ".m4a", ".ogg", ".opus", ".aiff", ".aif")
LRC_META = ("ti", "ar", "al", "by", "offset", "re", "ve", "length", "tool")
LRC_ROW = re.compile(r"^\[(\d+):(\d+\.\d+)\](.*)$")
ASR_ROW = re.compile(r"^\[\s*([\d.]+)\s*-\s*([\d.]+)\s*\]\s*(.*)$")

WINDOW_TOL = 0.011        # word may poke this far outside its line window
OVERLAP_TOL = 0.011       # line may start this far before the previous line ends
WORD_ORDER_TOL = 0.02     # allowed overlap between consecutive words (warning)
VOCAL_DB = -40.0          # active vocal frame threshold (dBFS RMS)
VOCAL_HOP = 0.02          # seconds
VOCAL_MIN_REGION = 0.08   # seconds
VOCAL_MERGE_GAP = 0.25    # merge active runs separated by <= this many seconds
LINE_VOCAL_MIN = 0.12     # a line window needs at least this much vocal activity


# ---------------------------------------------------------------- paths
def resolve_timing(arg):
    """Return (timing_path, base_without_suffix) for a timing/song argument."""
    candidates = []
    if arg is None:
        candidates.append(DEFAULT_TIMING)
    else:
        candidates.append(arg)
        if not arg.endswith(".timing.json"):
            candidates.append(arg + ".timing.json")
        root, ext = os.path.splitext(arg)
        if ext.lower() in AUDIO_EXTS:
            candidates.append(root + ".timing.json")
    for cand in candidates:
        cand = os.path.abspath(cand)
        if cand.endswith(".timing.json"):
            base = cand[: -len(".timing.json")]
        elif os.path.exists(cand + ".timing.json"):
            base = cand
        else:
            continue
        if os.path.exists(base + ".timing.json"):
            return base + ".timing.json", base
    raise FileNotFoundError(
        f"no timing file found for {arg!r} (tried: {', '.join(candidates)}); "
        "pass a *.timing.json or a song path next to one")


def default_vocals(timing_path, data):
    """<song folder>\\stems\\<song>_vocals.wav next to the timing file, if present."""
    song_dir = os.path.dirname(timing_path)
    stem_dir = os.path.join(song_dir, "stems")
    song = data.get("song") or os.path.basename(timing_path)[: -len(".timing.json")]
    names = [os.path.splitext(os.path.basename(song))[0] + "_vocals.wav",
             os.path.basename(timing_path)[: -len(".timing.json")] + "_vocals.wav"]
    for name in names:
        for p in (os.path.join(stem_dir, name), os.path.join(song_dir, name)):
            if os.path.exists(p):
                return p
    return None


# ---------------------------------------------------------------- internal
def load_lyrics(path):
    with open(path, encoding="utf-8-sig") as f:
        return [ln.strip() for ln in f if ln.strip()]


def check_internal(data, lyrics_path=None, lrc_path=None, audio_duration=None):
    """Validate the timing structure. Returns (errors, warnings, info)."""
    errors, warnings = [], []
    lines = data.get("lines")
    if not isinstance(lines, list) or not lines:
        return ["timing file has no 'lines' (fix: re-run align.py)"], warnings, {}
    info = {"lines": len(lines), "words": sum(len(ln.get("words", [])) for ln in lines)}
    prev_end = 0.0
    for i, ln in enumerate(lines):
        tag = f"line {i}"
        try:
            start, end, text = float(ln["start"]), float(ln["end"]), ln.get("text", "")
            words = ln.get("words", [])
        except (KeyError, TypeError, ValueError) as exc:
            errors.append(f"{tag}: missing/invalid field ({exc}); fix the timing entry")
            continue
        if not start < end:
            errors.append(f"{tag}: start {start:.2f} >= end {end:.2f} (fix: start must be before end)")
        if start < prev_end - OVERLAP_TOL:
            errors.append(f"{tag}: starts at {start:.2f}s, before line {i - 1} ends at "
                          f"{prev_end:.2f}s (fix: trim the hold or move the start)")
        prev_end = max(prev_end, end)
        if not words:
            errors.append(f"{tag}: no word timings (fix: re-run align.py)")
        if " ".join(w.get("w", "") for w in words) != text:
            errors.append(f"{tag}: words do not spell the line text {text!r} "
                          "(fix: keep word tokens identical to the lyrics)")
        prev_word_end = start
        for j, w in enumerate(words):
            wtext = w.get("w", "?")
            wtag = f"{tag} word {j} {wtext!r}"
            try:
                ws, we = float(w["start"]), float(w["end"])
            except (KeyError, TypeError, ValueError):
                errors.append(f"{wtag}: missing/invalid start/end (fix the word timing)")
                continue
            if not ws < we:
                errors.append(f"{wtag}: start {ws:.2f} >= end {we:.2f} (fix: start must be before end)")
            if ws < start - WINDOW_TOL:
                errors.append(f"{wtag}: starts at {ws:.2f}s, before line start {start:.2f}s "
                              "(fix: move the word inside the line or start the line earlier)")
            if we > end + WINDOW_TOL:
                errors.append(f"{wtag}: ends at {we:.2f}s, after line end {end:.2f}s "
                              "(fix: extend the line or move the word earlier)")
            if ws < prev_word_end - WORD_ORDER_TOL:
                warnings.append(f"{wtag}: starts at {ws:.2f}s before the previous word ends "
                                f"at {prev_word_end:.2f}s (word order overlaps; check karaoke fill)")
            prev_word_end = max(prev_word_end, we)
        if audio_duration and end > audio_duration + 0.05:
            errors.append(f"{tag}: ends at {end:.2f}s, after the audio ends at {audio_duration:.2f}s")

    if audio_duration and lines and float(lines[0]["start"]) < -0.05:
        errors.append(f"line 0: starts before the audio at {float(lines[0]['start']):.2f}s")

    # ---- lyrics sheet
    if lyrics_path:
        if not os.path.exists(lyrics_path):
            errors.append(f"lyrics sheet not found: {lyrics_path} (fix: pass --lyrics or --no-lyrics)")
        else:
            sheet = load_lyrics(lyrics_path)
            if len(sheet) != len(lines):
                errors.append(f"lyrics sheet has {len(sheet)} lines but timing has {len(lines)} "
                              f"({os.path.basename(lyrics_path)}; fix: align line counts)")
            for i, (ln, s) in enumerate(zip(lines, sheet)):
                if ln.get("text") != s:
                    errors.append(f"line {i}: timing text {ln.get('text')!r} != lyrics sheet {s!r} "
                                  "(fix: timing was aligned to different text; re-run align.py or correct it)")
                elif s != s.strip():
                    errors.append(f"line {i}: lyric sheet line has leading/trailing whitespace")
            info["lyrics"] = lyrics_path

    # ---- LRC
    if lrc_path and os.path.exists(lrc_path):
        errors.extend(check_lrc(lrc_path, lines))
        info["lrc"] = lrc_path
    return errors, warnings, info


def check_lrc(path, lines):
    errors = []
    with open(path, encoding="utf-8-sig") as f:
        rows = [r.rstrip("\n") for r in f if r.strip()]
    rows = [r for r in rows if not re.match(r"^\[(%s):" % "|".join(LRC_META), r)]
    if len(rows) != len(lines):
        errors.append(f"LRC {os.path.basename(path)}: {len(rows)} lyric rows vs {len(lines)} "
                      "timing lines (fix: regenerate the LRC from the timing)")
    for i, (ln, row) in enumerate(zip(lines, rows)):
        m = LRC_ROW.match(row)
        if not m:
            errors.append(f"LRC row {i + 1}: unparseable {row[:40]!r} (expected [mm:ss.xx]Text)")
            continue
        t = int(m.group(1)) * 60 + float(m.group(2))
        if abs(t - float(ln["start"])) > 0.021:
            errors.append(f"LRC row {i + 1}: timestamp {t:.2f}s != line start "
                          f"{float(ln['start']):.2f}s (fix: regenerate the LRC)")
        if m.group(3) != ln.get("text"):
            errors.append(f"LRC row {i + 1}: text {m.group(3)!r} != timing text {ln.get('text')!r} "
                          "(fix: regenerate the LRC)")
    return errors


# ---------------------------------------------------------------- vocals
def analyze_vocals(path, lines, onset_tol=0.75):
    """Compare line starts with isolated-vocal energy. Returns a result dict."""
    import numpy as np
    import soundfile as sf

    y, sr = sf.read(path, dtype="float32", always_2d=True)
    mono = y.mean(axis=1)
    n = int(len(mono) / sr / VOCAL_HOP)
    if n <= 0:
        return {"skipped": "vocal stem is empty", "warnings": []}
    hop = int(len(mono) / n)
    frames = mono[: n * hop].reshape(n, hop)
    db = 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-9)
    active = db > VOCAL_DB

    regions, start_i = [], None
    for i, a in enumerate(active):
        if a and start_i is None:
            start_i = i
        elif not a and start_i is not None:
            if (i - start_i) * VOCAL_HOP >= VOCAL_MIN_REGION - 1e-9:
                regions.append((start_i * VOCAL_HOP, i * VOCAL_HOP))
            start_i = None
    if start_i is not None and (n - start_i) * VOCAL_HOP >= VOCAL_MIN_REGION:
        regions.append((start_i * VOCAL_HOP, n * VOCAL_HOP))
    merged = []
    for a, b in regions:
        if merged and a - merged[-1][1] <= VOCAL_MERGE_GAP + 1e-9:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    regions = merged

    warnings = []
    rows = []
    if not regions:
        warnings.append("vocal stem has no active region above -40 dB (is it the right stem?)")
    for i, ln in enumerate(lines):
        s, e = float(ln["start"]), float(ln["end"])
        overlap = sum(max(0.0, min(e, b) - max(s, a)) for a, b in regions)
        inside = any(a - 0.03 <= s <= b for a, b in regions)
        nearest = min(regions, key=lambda r: abs(r[0] - s)) if regions else None
        delta = (s - nearest[0]) if nearest else None
        rows.append({"line": i, "start": s, "end": e, "vocal": overlap, "inside": inside,
                     "nearest_onset": nearest[0] if nearest else None, "delta": delta})
        if overlap < LINE_VOCAL_MIN and regions:
            warnings.append(f"line {i} ({ln.get('text', '')[:30]!r}): only {overlap:.2f}s of vocal "
                            f"activity in {s:.2f}-{e:.2f}s (line may be held over silence or mistimed)")
        elif not inside and delta is not None and abs(delta) > onset_tol:
            warnings.append(f"line {i}: starts {delta:+.2f}s from the nearest vocal onset at "
                            f"{nearest[0]:.2f}s (tolerance {onset_tol:.2f}s; check the line start)")
    first_onset = regions[0][0] if regions else None
    first_line = float(lines[0]["start"]) if lines else None
    if first_onset is not None and first_line is not None and abs(first_line - first_onset) > onset_tol:
        warnings.append(f"first line starts at {first_line:.2f}s but the first sustained vocal "
                        f"onset is at {first_onset:.2f}s (d={first_line - first_onset:+.2f}s)")
    return {"regions": regions, "rows": rows, "warnings": warnings,
            "first_onset": first_onset, "first_line": first_line}


# ---------------------------------------------------------------- ASR
def parse_asr(path):
    segs = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for row in f:
            m = ASR_ROW.match(row.strip())
            if m:
                segs.append({"start": float(m.group(1)), "end": float(m.group(2)),
                             "text": m.group(3).strip()})
    return segs


def check_asr(segs, lines, tol=1.5):
    """Match each line start to the nearest ASR segment start (warnings only)."""
    rows, warnings = [], []
    for i, ln in enumerate(lines):
        s = float(ln["start"])
        if not segs:
            break
        seg = min(segs, key=lambda g: abs(g["start"] - s))
        delta = s - seg["start"]
        rows.append({"line": i, "start": s, "asr_start": seg["start"], "delta": delta,
                     "text": ln.get("text", "")})
        if abs(delta) > tol:
            warnings.append(f"line {i}: starts at {s:.2f}s but the nearest ASR segment starts at "
                            f"{seg['start']:.2f}s (d={delta:+.2f}s, tolerance {tol:.2f}s)")
    return rows, warnings


# ---------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Validate a lyric timing file (internal consistency + optional vocal/ASR checks).",
        epilog="Exit codes: 0 ok, 1 errors (or warnings with --strict), 2 usage/unreadable timing.")
    ap.add_argument("timing", nargs="?", default=None,
                    help="*.timing.json or song/base path (default: backend\\songs\\Moon\\Moon.timing.json)")
    ap.add_argument("--lyrics", help="lyric sheet (default: <base>.lyrics.txt when it exists)")
    ap.add_argument("--no-lyrics", action="store_true", help="skip the lyric sheet comparison")
    ap.add_argument("--lrc", help="LRC file (default: <base>.lrc when it exists)")
    ap.add_argument("--no-lrc", action="store_true", help="skip the LRC comparison")
    ap.add_argument("--vocals", help="isolated vocal stem (default: <song folder>\\stems\\<song>_vocals.wav)")
    ap.add_argument("--no-vocals", action="store_true", help="skip the vocal-stem check")
    ap.add_argument("--asr", help="ASR transcript with '[start - end] text' rows")
    ap.add_argument("--asr-tol", type=float, default=1.5,
                    help="max |line start - nearest ASR start| before flagging (default 1.5s)")
    ap.add_argument("--onset-tol", type=float, default=0.75,
                    help="max |line start - nearest vocal onset| before flagging (default 0.75s)")
    ap.add_argument("--strict", action="store_true", help="exit 1 when there are warnings")
    ap.add_argument("--quiet", action="store_true", help="print the summary only")
    args = ap.parse_args(argv)

    try:
        timing_path, base = resolve_timing(args.timing)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        with open(timing_path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        print(f"error: cannot read {timing_path}: {exc}", file=sys.stderr)
        return 2
    lines = data.get("lines") or []
    if args.timing is None:
        print(f"(no timing argument: using default {timing_path})")
    print(f"timing : {timing_path}")
    print(f"song   : {data.get('song', '(not set)')}")

    # audio duration, when the song file sits next to the timing
    audio_duration = None
    song_path = os.path.join(os.path.dirname(timing_path), data.get("song", ""))
    if data.get("song") and os.path.exists(song_path):
        try:
            import soundfile as sf
            audio_duration = float(sf.info(song_path).duration)
        except Exception:
            audio_duration = None

    lyrics_path = None
    if not args.no_lyrics:
        if args.lyrics:
            lyrics_path = args.lyrics
        elif os.path.exists(base + ".lyrics.txt"):
            lyrics_path = base + ".lyrics.txt"
    lrc_path = None if args.no_lrc else (args.lrc or (base + ".lrc"))
    if lrc_path and not os.path.exists(lrc_path):
        if args.lrc:
            print(f"warning: LRC not found: {lrc_path}")
        lrc_path = None

    errors, warnings, info = check_internal(data, lyrics_path, lrc_path, audio_duration)
    print(f"lines: {info.get('lines', len(lines))}  words: {info.get('words', 0)}")
    if audio_duration is not None:
        print(f"audio  : {audio_duration:.2f}s")
    print(f"internal errors: {len(errors)}")
    print(f"internal warnings: {len(warnings)}")
    for e in errors:
        print("  ERROR  ", e)
    for w in warnings[:50]:
        print("  warning", w)
    if len(warnings) > 50:
        print(f"  ... and {len(warnings) - 50} more warnings")

    all_warnings = list(warnings)
    if not args.no_vocals and lines and not any("no 'lines'" in e for e in errors):
        vocals = args.vocals or default_vocals(timing_path, data)
        if args.vocals and not os.path.exists(vocals):
            print(f"vocal check: SKIPPED (stem not found: {vocals})")
        elif not vocals:
            print("vocal check: skipped (no stem; pass --vocals or run align.py first)")
        else:
            print(f"vocal check: {vocals}")
            res = analyze_vocals(vocals, lines, onset_tol=args.onset_tol)
            all_warnings += res["warnings"]
            if res.get("skipped"):
                print(f"  skipped: {res['skipped']}")
            else:
                fo, fl = res["first_onset"], res["first_line"]
                d = (fl - fo) if (fo is not None and fl is not None) else 0.0
                print(f"  first sustained vocal onset: {fo:.2f}s  |  first line starts: "
                      f"{fl:.2f}s  (d={d:+.2f}s)" if fo is not None else "  no vocal activity found")
                print(f"  active vocal regions: {len(res['regions'])}  |  "
                      f"vocal warnings: {len(res['warnings'])}")
                for w in res["warnings"]:
                    print("  warning", w)
                if not args.quiet:
                    for r in res["rows"]:
                        pos = ("in vocal region" if r["inside"] else
                               (f"gap {r['delta']:+.2f}s to nearest onset"
                                if r["delta"] is not None else "n/a"))
                        print(f"  line {r['line']:>2}  {r['start']:7.2f}-{r['end']:7.2f}  "
                              f"vocal {r['vocal']:5.2f}s  {pos}")

    if args.asr:
        if not os.path.exists(args.asr):
            print(f"ASR cross-check: SKIPPED (file not found: {args.asr})")
        else:
            segs = parse_asr(args.asr)
            print(f"ASR cross-check: {args.asr}  ({len(segs)} segments, tolerance {args.asr_tol:.2f}s)")
            rows, asr_warn = check_asr(segs, lines, tol=args.asr_tol)
            all_warnings += asr_warn
            if not segs:
                print("  no '[start - end] text' rows parsed; check the transcript format")
            else:
                for w in asr_warn:
                    print("  warning", w)
                if not args.quiet:
                    for r in rows:
                        flag = "  <-- check" if abs(r["delta"]) > args.asr_tol else ""
                        print(f" {r['start']:7.2f}  asr {r['asr_start']:7.2f}  d={r['delta']:+6.2f}  "
                              f"{r['text'][:34]}{flag}")
            print(f"  ASR warnings: {len(asr_warn)}")

    status = "OK" if not errors and (not args.strict or not all_warnings) else "FAILED"
    print(f"result: {status} ({len(errors)} errors, {len(all_warnings)} warnings)")
    if errors or (args.strict and all_warnings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
