# Shared song analysis used by the renderers and the lottery driver.
import numpy as np
import librosa

_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def analyze(path):
    y, sr = librosa.load(path, sr=22050, mono=True)
    tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
    bpm = float(np.atleast_1d(tempo)[0])
    rms = librosa.feature.rms(y=y)[0]
    energy = float(np.median(rms) / (np.percentile(rms, 95) + 1e-9))
    centroid = float(np.mean(librosa.feature.spectral_centroid(y=y, sr=sr)))
    brightness = min(1.0, centroid / 3500.0)
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr).mean(axis=1)

    def score(profile):
        return max(float(np.corrcoef(chroma, np.roll(profile, k))[0, 1]) for k in range(12))

    minor = score(_MINOR) > score(_MAJOR)
    if bpm < 80:
        mood = "melancholic" if minor else "dreamy"
    elif bpm < 110:
        mood = "nostalgic" if minor else "hopeful"
    else:
        mood = "energetic"
    return {
        "duration": len(y) / sr,
        "bpm": round(bpm, 1),
        "minor": bool(minor),
        "energy": round(energy, 3),
        "brightness": round(brightness, 3),
        "mood": mood,
    }


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(analyze(sys.argv[1]), indent=1))
