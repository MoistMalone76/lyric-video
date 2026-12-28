# Forced-alignment pipeline for lyric videos.
# song -> Demucs vocals -> MMS_FA (CTC) alignment of known lyrics -> onset snap
# -> timing.json (line + word times), lyrics.lrc, confidence report.
import json
import os
import re
import shutil
import subprocess
import sys

import librosa
import numpy as np
import soundfile as sf
# torch/torchaudio are imported lazily inside the torch functions so the
# audio.cpp engine also runs on machines without the torch stack.

PROJ = os.path.dirname(os.path.abspath(__file__))
SONG = None
LYRICS = []
STEM_DIR = VOCALS = OUT_JSON = OUT_LRC = None


try:
    from uroman import Uroman
    _uroman = Uroman()
except ImportError:
    _uroman = None


def normalize(text):
    text = text.lower()
    if _uroman is not None:
        text = _uroman.romanize_string(text)
    text = text.replace("é", "e")
    text = re.sub(r"[^a-z' ]+", "", text)
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------- 1. vocals
def load_audio(path):
    import torch
    data, sr = sf.read(path, always_2d=True, dtype="float32")
    return torch.from_numpy(data.T.copy()), sr


def separate_vocals(force=False):
    os.makedirs(STEM_DIR, exist_ok=True)
    if os.path.exists(VOCALS) and not force:
        print("vocals stem exists, reusing")
        return
    import torchaudio
    from demucs.api import Separator

    print("loading htdemucs ...")
    sep = Separator(model="htdemucs", device="cpu", shifts=1, overlap=0.25, progress=True)
    wav, sr = load_audio(SONG)
    wav = torchaudio.functional.resample(wav, sr, sep.samplerate)
    print("separating (CPU, this takes a while) ...")
    _, separated = sep.separate_tensor(wav, sep.samplerate)
    vocals = separated["vocals"]
    sf.write(VOCALS, vocals.numpy().T, sep.samplerate)
    print("saved", VOCALS)


# ------------------------------------------------------- audio.cpp engine
# Optional native engine (setup_audiocpp.ps1 installs it into backend\audiocpp\).
# Defaults: separation audio.cpp-first (identical output, ~10x faster on Vulkan),
# alignment torch-first (audio.cpp MMS diverges on fast/repetitive songs).
# Resolution: AUDIOCPP_BIN/AUDIOCPP_MODELS env -> backend\audiocpp\ -> trial folder (dev).
# audiocpp_cli mishandles paths with spaces and extracts GGUF specs under
# %TEMP%\audiocpp-gguf, so work is staged in a space-free dir with TEMP redirected there.
AUDIOCPP_TRIAL_BIN = os.path.join(PROJ, "..", "audiocpp-trial", "bin-vulkan", "audiocpp_cli.exe")
AUDIOCPP_TRIAL_MODELS = os.path.join(PROJ, "..", "audiocpp-trial", "models")


def resolve_audiocpp():
    bin_candidates = [os.environ.get("AUDIOCPP_BIN"),
                      os.path.join(PROJ, "audiocpp", "bin", "audiocpp_cli.exe"),
                      AUDIOCPP_TRIAL_BIN]
    bin_path = next((b for b in bin_candidates if b and os.path.exists(b)), None)
    models_root = next((m for m in (os.environ.get("AUDIOCPP_MODELS"),
                                     os.path.join(PROJ, "audiocpp", "models"),
                                     AUDIOCPP_TRIAL_MODELS)
                        if m and os.path.isdir(m)), None)
    if not bin_path or not models_root or not shutil.which("ffmpeg"):
        return None

    def find(*rel):
        for r in rel:
            p = os.path.join(models_root, r)
            if os.path.exists(p):
                return p
        return None

    sep_model = find(os.path.join("HTDemucs-GGUF2", "htdemucs-q8_0.gguf"),
                     os.path.join("HTDemucs-GGUF", "htdemucs-q8_0.gguf"), "htdemucs")
    mms_model = find(os.path.join("MMS-Forced-Aligner-GGUF", "mms-forced-aligner-q8_0.gguf"),
                     os.path.join("MMS-Forced-Aligner-GGUF", "mms-forced-aligner-f16.gguf"),
                     "mms-300m-1130-forced-aligner")
    if not sep_model or not mms_model:
        return None
    return {"bin": bin_path, "models": models_root, "sep_model": sep_model, "mms_model": mms_model}


def _stage_dir():
    slug = re.sub(r"[^A-Za-z0-9]+", "_", os.path.splitext(os.path.basename(SONG))[0]).strip("_") or "song"
    stage = os.path.join(PROJ, ".audiocpp_stage", slug)
    shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(os.path.join(stage, "tmp"), exist_ok=True)
    return stage


def _run_cli(ac_bin, cmd, stage_dir, ac_backend):
    env = {**os.environ, "TEMP": os.path.join(stage_dir, "tmp"), "TMP": os.path.join(stage_dir, "tmp")}
    full = [ac_bin, *cmd]
    if "--backend" in full:
        r = subprocess.run(full, capture_output=True, text=True, env=env)
        if r.returncode != 0 and full[full.index("--backend") + 1] != "cpu":
            print("audio.cpp backend failed; retrying with cpu", flush=True)
            full[full.index("--backend") + 1] = "cpu"
            r = subprocess.run(full, capture_output=True, text=True, env=env)
    else:
        r = subprocess.run(full, capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise RuntimeError(f"audiocpp_cli {' '.join(cmd[:4])} failed: {(r.stderr or r.stdout)[-800:]}")
    return r


def _ffmpeg(args):
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-nostdin", *args],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {r.stderr[-500:]}")


def separate_vocals_audiocpp(ac, stage_dir, ac_backend="vulkan"):
    mix44 = os.path.join(stage_dir, "mix44.wav")
    _ffmpeg(["-i", SONG, "-ar", "44100", "-ac", "2", mix44])
    stems = os.path.join(stage_dir, "stems")
    print("audio.cpp separation (htdemucs) ...")
    _run_cli(ac["bin"], ["--task", "sep", "--family", "htdemucs", "--model", ac["sep_model"],
                         "--backend", ac_backend, "--audio", mix44, "--out-dir", stems],
             stage_dir, ac_backend)
    os.makedirs(STEM_DIR, exist_ok=True)
    shutil.copy2(os.path.join(stems, "vocals.wav"), VOCALS)
    print("saved", VOCALS)


def _audiocpp_word_times(words, ac, stage_dir, ac_backend, lang):
    voc16 = os.path.join(stage_dir, "vocals16.wav")
    _ffmpeg(["-i", VOCALS, "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", voc16])
    text = " ".join(normalize(w) for _, _, w in words)
    words_out = os.path.join(stage_dir, "words.json")
    print("audio.cpp alignment (MMS forced aligner) ...")
    _run_cli(ac["bin"], ["--task", "align", "--family", "mms_forced_aligner", "--model", ac["mms_model"],
                         "--backend", ac_backend, "--audio", voc16, "--text", text,
                         "--language", lang, "--request-option", "text_normalization=pre_romanized",
                         "--words-out", words_out], stage_dir, ac_backend)
    data = json.load(open(words_out, encoding="utf-8"))
    if isinstance(data, dict):
        for key in ("words", "word_timestamps", "timestamps"):
            if key in data:
                data = data[key]
                break
    if len(data) != len(words):
        raise RuntimeError(f"aligner returned {len(data)} words, lyrics have {len(words)}")
    word_times = []
    for entry in data:
        if "start_sample" in entry:
            sr = entry.get("sample_rate") or 16000
            word_times.append([entry["start_sample"] / sr, entry["end_sample"] / sr])
        else:
            word_times.append([float(entry["start"]), float(entry["end"])])
    return word_times


# ---------------------------------------------------------------- 2. align
def _torch_word_times(words):
    import torch
    import torchaudio
    bundle = torchaudio.pipelines.MMS_FA
    print("loading MMS_FA model ...")
    model = bundle.get_model()
    model.eval()
    tokenizer = bundle.get_tokenizer()
    aligner = bundle.get_aligner()

    wav, sr = load_audio(VOCALS)
    wav = wav.mean(dim=0, keepdim=True)
    wav16 = torchaudio.functional.resample(wav, sr, 16000)

    with torch.inference_mode():
        emission, _ = model(wav16)
    emission = emission[0]  # (frames, vocab)
    frame_sec = 0.02
    print(f"emissions: {emission.shape[0]} frames = {emission.shape[0] * frame_sec:.1f}s")

    # token stream of the whole lyric, per word
    words = []
    for li, line in enumerate(LYRICS):
        for wi, w in enumerate(line.split()):
            words.append((li, wi, w))
    tokens = tokenizer([normalize(w) for _, _, w in words])  # list per word
    print(f"{len(words)} words, {sum(len(t) for t in tokens)} tokens")

    spans_per_word = aligner(emission, tokens)
    word_times = [[None, None] for _ in words]
    for wi, spans in enumerate(spans_per_word):
        if not spans:
            continue
        word_times[wi][0] = spans[0].start * frame_sec
        word_times[wi][1] = spans[-1].end * frame_sec
    return word_times


def align(engine="auto", ac_backend="vulkan", lang="ms"):
    words = []
    for li, line in enumerate(LYRICS):
        for wi, w in enumerate(line.split()):
            words.append((li, wi, w))

    # Default (auto): torch MMS_FA alignment (exact on fast/repetitive songs where
    # audio.cpp's MMS-300M port diverges), falling back to audio.cpp. --engine audiocpp
    # forces the native aligner. Separation is the opposite: audio.cpp first (see main).
    word_times = None
    ac = resolve_audiocpp() if engine in ("auto", "audiocpp") else None
    if engine == "audiocpp" and not ac:
        raise SystemExit("audio.cpp requested (--engine audiocpp) but not found. Run "
                         "backend\\setup_audiocpp.ps1 or set AUDIOCPP_BIN/AUDIOCPP_MODELS.")
    if engine == "audiocpp":
        stage_dir = _stage_dir()
        try:
            word_times = _audiocpp_word_times(words, ac, stage_dir, ac_backend, lang)
            print("alignment engine: audio.cpp (MMS forced aligner)")
        finally:
            shutil.rmtree(stage_dir, ignore_errors=True)
    else:
        try:
            word_times = _torch_word_times(words)
            print("alignment engine: torch MMS_FA")
        except Exception as e:
            if engine == "torch" or not ac:
                raise
            print(f"WARNING: torch alignment failed ({e}); falling back to audio.cpp MMS")
            stage_dir = _stage_dir()
            try:
                word_times = _audiocpp_word_times(words, ac, stage_dir, ac_backend, lang)
                print("alignment engine: audio.cpp (MMS forced aligner, fallback)")
            finally:
                shutil.rmtree(stage_dir, ignore_errors=True)

    # ------------------------------------------------------------ 3. onset snap
    y, osr = librosa.load(VOCALS, sr=None, mono=True)
    onset_env = librosa.onset.onset_strength(y=y, sr=osr, hop_length=256)
    onsets = librosa.onset.onset_detect(onset_envelope=onset_env, sr=osr,
                                       hop_length=256, units="time", backtrack=True)
    onsets = np.asarray(onsets)

    def snap(t, window=0.30):
        if len(onsets) == 0:
            return t
        i = int(np.argmin(np.abs(onsets - t)))
        if abs(onsets[i] - t) <= window:
            return float(onsets[i])
        return t

    problems = []
    for idx, (ws, we) in enumerate(word_times):
        if ws is None:
            problems.append(f"word not aligned: {words[idx][2]!r}")
            continue
        word_times[idx][0] = snap(ws)
        if we is None or we <= word_times[idx][0]:
            word_times[idx][1] = word_times[idx][0] + max(0.3, 0.06 * len(words[idx][2]))
            problems.append(f"zero-length word: {words[idx][2]!r}")

    # monotonic guard
    last = -1.0
    for idx in range(len(word_times)):
        if word_times[idx][0] < last:
            word_times[idx][0] = last + 0.01
            problems.append(f"backwards jump at {words[idx][2]!r}")
        last = word_times[idx][0]

    # ------------------------------------------------------------ 4. lines
    lines = []
    for li, line in enumerate(LYRICS):
        idxs = [i for i, (l, w, wd) in enumerate(words) if l == li]
        ws = word_times[idxs[0]][0]
        we = max(word_times[i][1] or word_times[i][0] for i in idxs)
        lines.append({
            "start": round(ws, 2),
            "end": round(we, 2),
            "text": line,
            "words": [
                {"w": words[i][2], "start": round(word_times[i][0], 2),
                 "end": round(word_times[i][1], 2)}
                for i in idxs
            ],
        })

    # line display windows: hold each line until the next begins
    for i in range(len(lines) - 1):
        lines[i]["end"] = round(max(lines[i]["words"][-1]["end"], lines[i + 1]["start"] - 0.05), 2)
    lines[-1]["end"] = round(lines[-1]["words"][-1]["end"] + 3.0, 2)

    # ------------------------------------------------------------ 5. confidence
    durations = [ln["end"] - ln["start"] for ln in lines]
    med = float(np.median(durations))
    for ln in lines:
        d = ln["end"] - ln["start"]
        chars = len(ln["text"])
        expected = chars * 0.12
        flag = ""
        if d < 0.35 * expected or d > 3.0 * expected + 3:
            flag = "  <-- CHECK"
        print(f"  {ln['start']:7.2f} - {ln['end']:7.2f}  {ln['text']}{flag}")

    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump({"song": os.path.basename(SONG), "lines": lines}, f,
                  ensure_ascii=False, indent=1)
    print("wrote", OUT_JSON)

    def mmss(t):
        m, s = divmod(t, 60)
        return f"[{int(m):02d}:{s:05.2f}]"

    with open(OUT_LRC, "w", encoding="utf-8") as f:
        f.write(f"[ti:{os.path.splitext(os.path.basename(SONG))[0]}]\n")
        for ln in lines:
            f.write(f"{mmss(ln['start'])}{ln['text']}\n")
    print("wrote", OUT_LRC)

    print(f"\n{len(problems)} alignment problems")
    for p in problems[:20]:
        print(" -", p)


def main():
    global SONG, LYRICS, STEM_DIR, VOCALS, OUT_JSON, OUT_LRC
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = sys.argv[1:]
    force = "--force" in args
    if "--song" not in args:
        raise SystemExit(
            "usage: python align.py --song <audio> [--lyrics <sheet>] "
            "[--engine auto|audiocpp|torch] [--force] [--align-only]\n"
            "  --lyrics defaults to <song>.lyrics.txt next to the audio")
    SONG = os.path.abspath(args[args.index("--song") + 1])
    base = os.path.splitext(os.path.basename(SONG))[0]
    proj = os.path.dirname(SONG)
    STEM_DIR = os.path.join(proj, "stems")
    VOCALS = os.path.join(STEM_DIR, base + "_vocals.wav")
    OUT_JSON = os.path.join(proj, base + ".timing.json")
    OUT_LRC = os.path.join(proj, base + ".lrc")
    if "--lyrics" in args:
        lyrics_path = args[args.index("--lyrics") + 1]
    else:
        lyrics_path = next((p for p in (os.path.join(proj, base + ".lyrics.txt"),
                                        os.path.join(proj, base + ".txt"))
                            if os.path.exists(p)), None)
        if not lyrics_path:
            raise SystemExit(f"no lyric sheet found: pass --lyrics or add {base}.lyrics.txt "
                             "next to the song")
    with open(lyrics_path, encoding="utf-8-sig") as f:
        LYRICS = [ln.strip() for ln in f if ln.strip()]
    engine = args[args.index("--engine") + 1] if "--engine" in args else "auto"
    lang = args[args.index("--lang") + 1] if "--lang" in args else "ms"
    ac_backend = args[args.index("--ac-backend") + 1] if "--ac-backend" in args else "vulkan"
    if engine not in ("auto", "audiocpp", "torch"):
        raise SystemExit(f"unknown --engine {engine!r} (auto|audiocpp|torch)")

    if "--align-only" not in args:
        ac = resolve_audiocpp() if engine in ("auto", "audiocpp") else None
        if engine == "audiocpp" and not ac:
            raise SystemExit("audio.cpp requested (--engine audiocpp) but not found. Run "
                             "backend\\setup_audiocpp.ps1 or set AUDIOCPP_BIN/AUDIOCPP_MODELS.")
        if ac and (force or not os.path.exists(VOCALS)):
            stage_dir = _stage_dir()
            try:
                separate_vocals_audiocpp(ac, stage_dir, ac_backend)
            except Exception as e:
                if engine == "audiocpp":
                    raise
                print(f"WARNING: audio.cpp separation failed ({e}); falling back to torch Demucs")
                separate_vocals(force=force)
            finally:
                shutil.rmtree(stage_dir, ignore_errors=True)
        elif ac:
            print("vocals stem exists, reusing")
        else:
            separate_vocals(force=force)
    align(engine=engine, ac_backend=ac_backend, lang=lang)


if __name__ == "__main__":
    main()
