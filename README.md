# Lyric‑Video Generator

A fully‑automated, open‑source pipeline that turns a song (audio + lyrics) into a **pixel‑styled** or **cinematic** lyric video **and** a vertical 9:16 social‑clip.

---

## Features
- **Deterministic theme** – song analysis (BPM, energy, brightness, key) + lyric‑keyword detection seeds a unique visual theme (scene, palette, particles). The same song always renders the same style unless you override it.
- **Accurate lyric sync** – forced‑alignment (MMS‑FA) on an isolated vocal stem produces line‑ and word‑level timestamps (`.timing.json`). A comprehensive checker validates timing, LRC, and vocal‑stem consistency.
- **Two rendering styles** –
  - *Pixel* (procedural pixel‑art background, high‑contrast cyan/mint equalizer bars).
  - *Cinematic* (painterly background, optional custom picture).
- **Vertical clip** – automatically extracts the chorus (second most‑repeated line) into a 1080×1920 clip ready for Instagram Reels, TikTok, etc.
- **Extensible** – add new theme presets by editing `pixel_theme.py` (just a few dict entries).
- **Tested** – 37 unit tests covering alignment, timing, theme, rendering, and media metadata.

---

## Quick‑Start
```bash
# 1. Clone / open this repo (already at C:\Projects\lyric-video)
#    Large audio/stem files are stored with Git LFS; install Git LFS first:
#      https://git-lfs.com   then run `git lfs install` before cloning.
# 2. Create a Python virtual environment (recommended)
python -m venv .venv
.venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Add a song
#    Create a folder under backend\songs\<song_name> and place:
#      - audio file (.wav, .flac, .mp3, .m4a)
#      - <song>.lyrics.txt (one line per lyric line)
#      - optional <song>.translations.txt

# 5. Align lyrics to audio (generates timing, LRC, vocal stem)
python backend\align.py --song "backend\songs\<song>\<song>.wav"

# 6. Run the test suite to verify everything works
python -m unittest discover -s tests -v

# 7. Render the full video (pixel style by default)
python backend\make_video.py --song "backend\songs\<song>\<song>.wav" --title "<Display Title>"

# 8. (Optional) Render a vertical clip
python backend\make_clip.py --song "backend\songs\<song>\<song>.wav" --title "<Display Title>"
```

---

## Advanced Usage
| Option | Description |
|--------|-------------|
| `--style pixel|cinematic` | Force a specific rendering style.
| `--theme <preset>` | Override the auto‑detected theme (e.g., `kampung`).
| `--scene dunes|city|...` | Manually set the background scene.
| `--palette night|dusk|ember|...` | Manually set the colour palette.
| `--particles stars|fireflies|dust|...` | Choose particle effect.
| `--dry-run` | Show the rendering plan without creating files.
| `--no-clip` | Skip automatic vertical‑clip generation.
| `--bg <image.jpg>` | Use a custom background picture (cinematic mode only).

---

## Security & Compatibility Notes
- **No network calls** – the entire pipeline runs locally; no API keys or external services are required.
- **Subprocess usage** – commands are built from internal paths and titles. Avoid passing untrusted user input directly to the CLI; the scripts assume the caller controls the arguments.
- **Supported platforms** – Windows (PowerShell) and Unix‑like systems with Python 3.9+ and the listed Python packages.
- **Dependencies** – see `requirements.txt`. If you do not need the deep‑learning based aligner, you can skip installing `torch`, `torchaudio`, and `demucs` – the fallback uses the pure‑Python version (slower but works).
- **License** – the repository is MIT‑licensed (see `LICENSE` if present). All third‑party libraries are used under their respective licences.

---

## Generating a Screenshot (optional)
If you want a quick visual preview of a rendered video frame, you can extract a frame with `ffmpeg` after rendering:
```bash
ffmpeg -i "DRTSP - Pulang.mp4" -ss 00:00:05 -vframes 1 preview.png
```
The resulting `preview.png` can be used in documentation or promotional material.

---

## Troubleshooting
- **Missing `imageio_ffmpeg`** – install it via `pip install imageio-ffmpeg`. The tests that probe rendered media will be skipped if the library is unavailable.
- **Audio‑cpp alignment** – run `backend\setup_audiocpp.ps1` once to install the native `audio.cpp` backend (requires Vulkan support for the speed‑up).
- **ASR cross‑check warnings** – these are informational; they indicate a mismatch between the timing file and an optional ASR transcript.
- **Test failures** – ensure you have the required Python packages and that the `backend/songs` folder contains the original media files (they are part of the repo).

---

## Contributing
Feel free to fork the repo, add new theme presets, improve the alignment pipeline, or add CI integration. All contributions should include unit tests for new functionality.

---

*Prepared on $(date)*
