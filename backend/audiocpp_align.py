# Trial: lyric alignment via audio.cpp (HTDemucs separation + MMS forced aligner).
# Production pipeline in align.py is untouched; this writes to
# <song folder>\audiocpp_trial\ (backend\songs\<song>\audiocpp_trial\ for the
# normal layout). The folder is scratch space and can be deleted after a run.
# Usage:
#   python audiocpp_align.py --song "backend\songs\<song>\<song>.wav" --lyrics "backend\songs\<song>\<song>.lyrics.txt" [--backend vulkan] [--skip-sep] [--compare "backend\songs\<song>\<song>.timing.json"]
import argparse
import json
import os
import re
import subprocess
import sys
import time

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
# Install-run resolution (in order): env AUDIOCPP_BIN/AUDIOCPP_MODELS ->
# project-local audiocpp\ (created by setup_audiocpp.ps1) -> trial folder (dev only).
# If none exist this script exits with install instructions; align.py is unaffected.
_TRIAL = os.path.join(BACKEND_DIR, "..", "audiocpp-trial")


def _resolve(env, local, trial):
    for c in (os.environ.get(env), local, trial):
        if c and os.path.exists(c):
            return c
    return local


BIN = _resolve("AUDIOCPP_BIN", os.path.join(BACKEND_DIR, "audiocpp", "bin", "audiocpp_cli.exe"),
               os.path.join(_TRIAL, "bin-vulkan", "audiocpp_cli.exe"))
MODELS = _resolve("AUDIOCPP_MODELS", os.path.join(BACKEND_DIR, "audiocpp", "models"),
                  os.path.join(_TRIAL, "models"))


_CLI_TMP = None  # set in main(); audiocpp_cli extracts GGUF specs under %TEMP%\audiocpp-gguf


def run(cmd, fallback_cpu=False):
    print("+", " ".join(cmd), flush=True)
    t0 = time.time()
    env = None
    if _CLI_TMP:  # redirect TEMP/TMP: system %TEMP%\audiocpp-gguf can be ACL-locked in sandbox shells
        env = {**os.environ, "TEMP": _CLI_TMP, "TMP": _CLI_TMP}
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    print(f"  exit={r.returncode} {time.time()-t0:.1f}s")
    if r.returncode != 0 and fallback_cpu and "--backend" in cmd and cmd[cmd.index("--backend") + 1] != "cpu":
        print("  backend failed; retrying with cpu", flush=True)
        cmd = list(cmd)
        cmd[cmd.index("--backend") + 1] = "cpu"
        return run(cmd)
    if r.returncode != 0:
        print(r.stdout[-2000:])
        print(r.stderr[-2000:])
        raise SystemExit(f"command failed: {cmd[0]} {cmd[1:3]}")
    return r


def check_install(bin_path):
    if not os.path.exists(bin_path):
        raise SystemExit(
            f"audio.cpp not installed (looked for {bin_path}).\n"
            "Install once with backend\\setup_audiocpp.ps1 (or copy setup_audiocpp.ps1 "
            "from C:\\Projects\\audiocpp-trial\\), or set AUDIOCPP_BIN / AUDIOCPP_MODELS.\n"
            "The existing align.py pipeline does not depend on this script.")


def ffmpeg(args):
    run(["ffmpeg", "-y", "-v", "error", "-nostdin", *args])


def normalize(text):
    text = text.lower().replace("é", "e")
    text = re.sub(r"[^a-z' ]+", "", text)
    return re.sub(r"\s+", " ", text).strip()


def find_model(*candidates):
    for c in candidates:
        if os.path.exists(c):
            return c
    raise SystemExit("model not found; tried:\n" + "\n".join(candidates))


def parse_words(path):
    """audio.cpp --words-out JSON -> [(word, start_s, end_s)]. Handles the
    shapes documented/plausible: list, {words:[...]}, samples or seconds."""
    data = json.load(open(path, encoding="utf-8"))
    if isinstance(data, dict):
        for key in ("words", "word_timestamps", "timestamps", "segments"):
            if key in data:
                data = data[key]
                break
    out = []
    for w in data:
        word = w.get("word") or w.get("text") or w.get("token") or ""
        if "start_sample" in w:
            sr = w.get("sample_rate") or 16000
            s, e = w["start_sample"] / sr, w["end_sample"] / sr
        elif "start" in w and "end" in w:
            s, e = float(w["start"]), float(w["end"])
            if s > 10000:  # looks like samples
                s, e = s / 16000, e / 16000
        else:
            continue
        out.append((str(word), float(s), float(e)))
    return out


def build_timing(lines_text, words):
    """Map flat timed words onto lyric lines by word count (align.py schema)."""
    flat = []
    for li, line in enumerate(lines_text):
        ws = line.split()
        flat.append(ws)
    total = sum(len(x) for x in flat)
    if len(words) != total:
        print(f"WARNING: aligner returned {len(words)} words, lyrics have {total}")
    lines, idx = [], 0
    for li, orig in enumerate(lines_text):
        lw = flat[li]
        entries = []
        for w in lw:
            if idx < len(words):
                _, s, e = words[idx]
                idx += 1
            else:
                s = e = (entries[-1]["end"] if entries else 0.0)
            entries.append({"w": w, "start": round(s, 2), "end": round(e, 2)})
        lines.append({
            "start": entries[0]["start"] if entries else 0.0,
            "end": entries[-1]["end"] if entries else 0.0,
            "text": orig,
            "words": entries,
        })
    for i in range(len(lines) - 1):
        lines[i]["end"] = round(max(lines[i]["words"][-1]["end"], lines[i + 1]["start"] - 0.05), 2)
    if lines:
        lines[-1]["end"] = round(lines[-1]["words"][-1]["end"] + 3.0, 2)
    return {"lines": lines, "source": "audiocpp mms_forced_aligner trial (no onset snap)"}


def compare(new, old_path):
    old = json.load(open(old_path, encoding="utf-8"))["lines"]
    new_lines = new["lines"]
    n = min(len(old), len(new_lines))
    if n != len(old) or n != len(new_lines):
        print(f"compare: line count mismatch old={len(old)} new={len(new_lines)}")
    line_d, word_d = [], []
    worst = []
    for i in range(n):
        d = abs(new_lines[i]["start"] - old[i]["start"])
        line_d.append(d)
        worst.append((d, i, old[i]["text"][:40]))
        for a, b in zip(new_lines[i]["words"], old[i]["words"]):
            word_d.append(abs(a["start"] - b["start"]))
    def stats(name, ds):
        if not ds:
            return
        ds = sorted(ds)
        print(f"{name}: n={len(ds)} mean={sum(ds)/len(ds):.3f}s median={ds[len(ds)//2]:.3f}s "
              f"p90={ds[int(len(ds)*0.9)]:.3f}s max={ds[-1]:.3f}s "
              f"within0.1s={sum(d<=0.1 for d in ds)/len(ds):.1%} within0.3s={sum(d<=0.3 for d in ds)/len(ds):.1%}")
    stats("line starts", line_d)
    stats("word starts", word_d)
    print("worst line-start deltas:")
    for d, i, t in sorted(worst, reverse=True)[:5]:
        print(f"  line {i} d={d:.2f}s  {t}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--song", required=True)
    ap.add_argument("--lyrics", required=True)
    ap.add_argument("--backend", default="vulkan", choices=["vulkan", "cpu"])
    ap.add_argument("--language", default="ms")
    ap.add_argument("--skip-sep", action="store_true", help="reuse <song folder>\\stems\\<song>_vocals.wav")
    ap.add_argument("--compare")
    ap.add_argument("--bin", default=None)
    ap.add_argument("--models", default=MODELS)
    args = ap.parse_args()
    args.bin = os.path.abspath(args.bin) if args.bin else BIN
    check_install(args.bin)

    song = os.path.abspath(args.song)
    base = os.path.splitext(os.path.basename(song))[0]
    # audiocpp_cli mishandles quoted paths containing spaces on Windows
    # (verified: any spaced --audio/--out-dir arg breaks model-path parsing),
    # so stage everything under a space-free slug directory.
    slug = re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_") or "song"
    out_dir = os.path.join(os.path.dirname(song), "audiocpp_trial")
    os.makedirs(out_dir, exist_ok=True)
    global _CLI_TMP
    _CLI_TMP = os.path.join(out_dir, "tmp")
    os.makedirs(_CLI_TMP, exist_ok=True)
    lyrics = [ln.strip() for ln in open(args.lyrics, encoding="utf-8-sig") if ln.strip()]

    # 1. separation (audio.cpp htdemucs, 44.1 kHz WAV in)
    existing_vocals = os.path.join(os.path.dirname(song), "stems", base + "_vocals.wav")
    if args.skip_sep and os.path.exists(existing_vocals):
        vocals = existing_vocals
        print("sep skipped, reusing", vocals)
    else:
        mix44 = os.path.join(out_dir, "mix44.wav")
        ffmpeg(["-i", song, "-ar", "44100", "-ac", "2", mix44])
        # GGUF2 first: the model-manager-created HTDemucs-GGUF dir ended up with
        # sandbox ACLs (access denied) in this trial environment; fresh curl copy works.
        model = find_model(
            os.path.join(args.models, "HTDemucs-GGUF2", "htdemucs-q8_0.gguf"),
            os.path.join(args.models, "HTDemucs-GGUF", "htdemucs-q8_0.gguf"),
            os.path.join(args.models, "htdemucs"),
        )
        stems = os.path.join(out_dir, "stems")
        run([args.bin, "--task", "sep", "--family", "htdemucs", "--model", model,
             "--backend", args.backend, "--audio", mix44, "--out-dir", stems], fallback_cpu=True)
        vocals = os.path.join(stems, "vocals.wav")
        if not os.path.exists(vocals):
            raise SystemExit(f"vocals.wav not produced; stems dir has {os.listdir(stems)}")

    # 2. forced alignment (audio.cpp MMS, 16 kHz mono in, pre-romanized text)
    voc16 = os.path.join(out_dir, "vocals16.wav")
    ffmpeg(["-i", vocals, "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", voc16])
    model = find_model(
        os.path.join(args.models, "MMS-Forced-Aligner-GGUF", "mms-forced-aligner-q8_0.gguf"),
        os.path.join(args.models, "MMS-Forced-Aligner-GGUF", "mms-forced-aligner-f16.gguf"),
        os.path.join(args.models, "mms-300m-1130-forced-aligner"),
    )
    text = " ".join(normalize(ln) for ln in lyrics)
    words_out = os.path.join(out_dir, "words.json")
    run([args.bin, "--task", "align", "--family", "mms_forced_aligner", "--model", model,
         "--backend", args.backend, "--audio", voc16, "--text", text,
         "--language", args.language, "--request-option", "text_normalization=pre_romanized",
         "--words-out", words_out], fallback_cpu=True)

    words = parse_words(words_out)
    print(f"aligner words: {len(words)} (lyrics words: {sum(len(l.split()) for l in lyrics)})")
    timing = build_timing(lyrics, words)
    out_json = os.path.join(out_dir, base + ".timing.audiocpp.json")
    json.dump(timing, open(out_json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("wrote", out_json)
    if args.compare:
        compare(timing, args.compare)


if __name__ == "__main__":
    main()
