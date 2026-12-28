# Lyric-Video Generator

Turn a song (audio + lyrics) into a **pixel-styled** or **cinematic** lyric video,
plus a vertical 9:16 clip for social media. Optional **karaoke mode** shows the
previous/next lines dimmed around the sung line, and can render to a
vocal-free backing track (or with a quiet guide vocal). Everything runs on your
own computer. No API keys and no internet connection are needed.

## What it looks like

Karaoke mode - previous/next lines dimmed around the sung line:

![Karaoke scene](screenshots/karaoke-scene.png)

Regular pixel scenes:

![Pixel scene 1](screenshots/pixel-scene-1.png)
![Pixel scene 2](screenshots/pixel-scene-2.png)
![Pixel scene 3](screenshots/pixel-scene-3.png)

## What you need

- A computer with **Python 3.9 or newer**.
- The packages listed in `requirements.txt`.
- Song audio and stems are **local only** - they are not in this repository
  (see `.gitignore`). You supply your own audio files.
- `ffmpeg` on your PATH is optional. It is only needed by the optional
  audio.cpp separation/alignment backend; rendering uses a bundled ffmpeg.

## Step-by-step (for beginners)

1. **Get the code**
   ```bash
   git clone https://github.com/MoistMalone76/lyric-video.git
   cd lyric-video
   ```
2. **Create a virtual environment** (recommended)
   ```bash
   python -m venv .venv
   # Windows:
   .venv\Scripts\activate
   # macOS / Linux:
   source .venv/bin/activate
   ```
3. **Install the packages**
   ```bash
   pip install -r requirements.txt
   ```
4. **Add a song**
   - Create a folder: `backend\songs\My Song`
   - Put your audio file in it (`.wav`, `.flac`, `.mp3`, or `.m4a`).
   - Add a text file named `My Song.lyrics.txt` with one lyric line per line.
   - Optional: add `My Song.translations.txt` for translations.
5. **Align lyrics to the audio** (creates timing files)
   ```bash
   python backend\align.py --song "backend\songs\My Song\My Song.wav"
   ```
6. **Check the timing** (optional but recommended)
   ```bash
   python backend\check_timing.py "backend\songs\My Song\My Song.wav"
   ```
7. **Render the video**
   ```bash
   python backend\make_video.py --song "backend\songs\My Song\My Song.wav" --title "My Song"
   ```
   A full video and a vertical clip are saved in the project folder.
8. **Run the tests** to make sure everything works
   ```bash
   python -m unittest discover -s tests -v
   ```

## Useful options

| Option | What it does |
|--------|--------------|
| `--style pixel` or `--style cinematic` | Force a rendering style. |
| `--theme kampung` | Use a named theme preset. |
| `--scene hills\|dunes\|waves\|city\|forest` | Set the background scene. |
| `--palette night\|dusk\|ember` | Set the colour palette. |
| `--particles stars\|fireflies\|dust` | Choose a particle effect. |
| `--dry-run` | Show the plan without creating files. |
| `--no-clip` | Skip the vertical clip. |
| `--karaoke` | Sing-along mode: prev/next lines dimmed around the sung line. |
| `--no-vocals` | Render to the instrumental backing track (built on demand). |
| `--vocal-level 0.25` | Backing track plus a quiet guide vocal at that level (0-1). |
| `--bg picture.jpg` | Use your own background picture (cinematic mode). |

## Where files are stored

- Final videos go in the project root folder.
- Scripts, fonts, and themes live in `backend\`.
- Each song has its own folder under `backend\songs\` with the audio, lyrics,
  timing, theme, and (optional) vocal stem.

## Troubleshooting

- **Missing `imageio_ffmpeg`** – run `pip install imageio-ffmpeg`.
- **Audio alignment is slow** – run `backend\setup_audiocpp.ps1` once to install
  the faster native backend (needs Vulkan support).
- **Tests skipped** – tests that need your local song audio/vocal stems skip
  automatically when those files are absent (they are not in the repository).
- **Fonts not found on Linux/macOS** – the project uses bundled fonts in
  `backend\fonts`; check they cloned correctly.

## License

MIT. See the `LICENSE` file.
