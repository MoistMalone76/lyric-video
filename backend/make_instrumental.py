# Build the vocal-free ("instrumental") stem for a song:
#   python make_instrumental.py --song "backend\songs\Song\Song.wav" [--force]
#                               [--engine auto|audiocpp|torch] [--vocal-level 0.25]
# Output: <song folder>\stems\<song>_instrumental.wav (drums+bass+other summed).
# With --vocal-level L (0..1) writes <song>_vocalmix<NN>.wav =
# instrumental + L*vocals (a quiet guide vocal for sing-along practice).
# Reuses the existing stem when present. Separation mirrors align.py:
# audio.cpp (Vulkan) when resolvable, otherwise torch Demucs on CPU.
# Also refreshes <song>_vocals.wav from the same separation when missing.
import os
import sys

import numpy as np
import soundfile as sf

BACK = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BACK)
import align as _align  # noqa: E402


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def mix_instrumental(stems):
    """Sum every stem except vocals. stems: {name: (samples, channels) array}.

    Arrays are truncated to the shortest length. Raises ValueError when
    there is no non-vocal stem to sum.
    """
    parts = [np.asarray(v, dtype=np.float32) for k, v in stems.items() if k != "vocals"]
    if not parts:
        raise ValueError("no non-vocal stems to sum (need drums/bass/other)")
    n = min(len(p) for p in parts)
    total = parts[0][:n].copy()
    for p in parts[1:]:
        total += p[:n]
    return total


def instrumental_path(song):
    base = os.path.splitext(os.path.basename(song))[0]
    return os.path.join(os.path.dirname(os.path.abspath(song)),
                        "stems", base + "_instrumental.wav")


def guide_path(song, level):
    base = os.path.splitext(os.path.basename(song))[0]
    pct = int(round(level * 100))
    return os.path.join(os.path.dirname(os.path.abspath(song)),
                        "stems", f"{base}_vocalmix{pct}.wav")


def mix_guide(instrumental, vocals, level):
    """instrumental + level*vocals (arrays: samples x channels).

    Truncated to the shorter input. Raises ValueError outside 0..1.
    """
    if not 0.0 <= level <= 1.0:
        raise ValueError(f"vocal level {level} out of range (use 0.0-1.0)")
    inst = np.asarray(instrumental, dtype=np.float32)
    voc = np.asarray(vocals, dtype=np.float32)
    n = min(len(inst), len(voc))
    return inst[:n] + float(level) * voc[:n]


def _separate_audiocpp(song, stems_dir, vocals_path):
    ac = _align.resolve_audiocpp()
    if ac is None:
        return None
    _align.SONG = song
    _align.STEM_DIR = stems_dir
    _align.VOCALS = vocals_path
    stage = _align._stage_dir()
    _align.separate_vocals_audiocpp(ac, stage)
    stage_stems = os.path.join(stage, "stems")
    stems = {}
    for name in os.listdir(stage_stems):
        if name.lower().endswith(".wav"):
            data, _sr = sf.read(os.path.join(stage_stems, name), always_2d=True,
                                dtype="float32")
            stems[os.path.splitext(name)[0].lower()] = data
    return stems


def _separate_torch(song, vocals_path):
    import torchaudio
    from demucs.api import Separator

    print("loading htdemucs ...")
    sep = Separator(model="htdemucs", device="cpu", shifts=1, overlap=0.25, progress=True)
    wav, sr = _align.load_audio(song)
    wav = torchaudio.functional.resample(wav, sr, sep.samplerate)
    print("separating (CPU, this takes a while) ...")
    _, separated = sep.separate_tensor(wav, sep.samplerate)
    stems = {k: v.numpy().T for k, v in separated.items()}
    if not os.path.exists(vocals_path) and "vocals" in stems:
        sf.write(vocals_path, stems["vocals"], sep.samplerate)
        print("saved", vocals_path)
    return stems, sep.samplerate


def _run_separation(song, engine, stems_dir, vocals_path):
    """Separate stems; (stems, sr) on success, (None, None) after an ERROR line."""
    stems = sr = None
    if engine in ("auto", "audiocpp"):
        result = _separate_audiocpp(song, stems_dir, vocals_path)
        if result is not None:
            stems, sr = result, 44100
        elif engine == "audiocpp":
            print("ERROR: audio.cpp requested (--engine audiocpp) but not found. "
                  "Run backend\\setup_audiocpp.ps1 or use --engine torch.")
            return None, None
        else:
            print("audio.cpp not available; falling back to torch Demucs")
    if stems is None:
        try:
            stems, sr = _separate_torch(song, vocals_path)
        except ImportError as exc:
            print(f"ERROR: torch Demucs unavailable ({exc}). Install torch+demucs "
                  "or run backend\\setup_audiocpp.ps1.")
            return None, None
    return stems, sr


def main():
    song = _arg("--song", None)
    if not song:
        print("usage: make_instrumental.py --song <audio> [--force] "
              "[--engine auto|audiocpp|torch] [--vocal-level 0.25]")
        return 2
    engine = _arg("--engine", "auto")
    if engine not in ("auto", "audiocpp", "torch"):
        print(f"unknown --engine {engine!r} (auto|audiocpp|torch)")
        return 2
    level_raw = _arg("--vocal-level", None)
    level = None
    if level_raw is not None:
        try:
            level = float(level_raw)
        except ValueError:
            print(f"ERROR: --vocal-level {level_raw!r} is not a number (use 0.0-1.0)")
            return 2
        if not 0.0 <= level <= 1.0:
            print(f"ERROR: --vocal-level {level} out of range (use 0.0-1.0)")
            return 2
    if not os.path.exists(song):
        print(f"song not found: {song}")
        return 2
    song_dir = os.path.dirname(os.path.abspath(song))
    stems_dir = os.path.join(song_dir, "stems")
    vocals_path = os.path.join(stems_dir,
                               os.path.splitext(os.path.basename(song))[0] + "_vocals.wav")
    inst_path = instrumental_path(song)
    mix_path = guide_path(song, level) if level is not None else None
    target = mix_path if (level is not None and level > 0) else inst_path
    target_label = "guide mix:" if target == mix_path and mix_path else "instrumental:"
    if os.path.exists(target) and "--force" not in sys.argv:
        print("stem exists, reusing")
        print(target_label, target)
        return 0
    os.makedirs(stems_dir, exist_ok=True)
    inst = voc = None
    sr = None
    if level is None or not (os.path.exists(inst_path) and os.path.exists(vocals_path)):
        stems, sr = _run_separation(song, engine, stems_dir, vocals_path)
        if stems is None:
            return 1
        try:
            inst = mix_instrumental(stems)
        except ValueError as exc:
            print(f"ERROR: {exc}")
            return 1
        voc = stems.get("vocals")
        sf.write(inst_path, inst, sr)
    else:
        inst, sr_i = sf.read(inst_path, always_2d=True, dtype="float32")
        voc, sr_v = sf.read(vocals_path, always_2d=True, dtype="float32")
        if sr_i != sr_v:
            print(f"ERROR: stem sample rates differ (instrumental {sr_i} Hz vs "
                  f"vocals {sr_v} Hz); delete stems\\*_vocals.wav and "
                  "stems\\*_instrumental.wav and rerun to regenerate both.")
            return 1
        sr = sr_i
    if level is None or level == 0:
        print("instrumental:", inst_path)
        return 0
    if voc is None:
        print("ERROR: separation produced no vocals stem; cannot build guide mix.")
        return 1
    sf.write(mix_path, mix_guide(inst, voc, level), sr)
    print("guide mix:", mix_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
