# Lyric video workflow

Every song gets its own generated look - no two videos share a theme.

Layout: final videos live in this folder (project root); backend scripts,
fonts, `theme_registry.json` and `songs\` live in `backend\`. Each song has its
own folder `backend\songs\<song>\` that holds everything about it:
`<song>.<wav|flac|mp3|m4a>`, `<song>.timing.json`, `<song>.lrc`,
`<song>.theme.json`, `<song>.lyrics.txt`, optional `<song>.translations.txt`
and `stems\<song>_vocals.wav`. `make_video.py --song` also accepts the folder
name or path under `backend\songs`; `--out` defaults to this folder.

### Song map

| Folder in `backend\songs\` | Audio | LRC `[ti:]` | Video title argument | Outputs in project root |
|---|---|---|---|---|
| `Quick Fixed` | `Quick Fixed.flac` | `Quick Fixed` | `Quick Fixes` | `Quick Fixes.mp4` (pixel, 263.5 s), `Quick Fixes clip.mp4` (136.4-171.3 s), `Quick Fixes karaoke.mp4` (karaoke + 25% guide vocal) |
| `DRTSP - Chipmunk Vers. Terima Kasih untuk Segalanya` | same name `.wav` | `Terima Kasih untuk Segalanya` | `Terima Kasih untuk Segalanya` | `Terima Kasih untuk Segalanya.mp4` (pixel, 224.0 s), `Terima Kasih untuk Segalanya clip.mp4` (68.6-97.2 s), `Terima Kasih untuk Segalanya karaoke.mp4` (karaoke + 25% guide) |
| `Moon` | `Moon.wav` | `Moon` | `Badr` | `Badr.mp4` (cinematic 1280x720), `Badr mobile.mp4` (vertical cinematic 1080x1920), `Badr_pixel.mp4` (pixel 1280x720) - all 181.3 s; `Badr clip.mp4` (vertical, 113.8-135.07 s); `Badr karaoke.mp4` (cinematic karaoke + 25% guide) |
| `DRTSP - Pulang` | `DRTSP - Pulang.wav` | `DRTSP - Pulang` | `DRTSP - Pulang` | `DRTSP - Pulang.mp4` (pixel kampung, 247.6 s), `DRTSP - Pulang clip.mp4` (96-120 s), `DRTSP - Pulang karaoke.mp4` (karaoke + 25% guide) + auto clip |

Moon is the `Badr` audio: its LRC header stays `Moon`, the video title is `Badr`,
and only Moon has `Moon.translations.txt`. `9mm` was removed from the project.
The Quick Fixed song title (`[ti:Quick Fixed]`) differs from its video title
(`Quick Fixes`). Existing clips for Quick Fixed, Chipmunk and Moon keep the
windows listed above from the previous renders; `make_video.py`'s auto-clip
would compute different windows with the current timing, so re-render an
existing clip with `make_clip.py --start/--end` as listed instead.

## 1. Add the song
Put the audio file (wav/mp3/flac/m4a) in `backend\songs\<song>\` (one folder
per song).

## 2. Get the lyric text
- If you have the lyrics: save them as one line per lyric line in
  `backend\songs\<song>\<song>.lyrics.txt`.
- If you only have audio: transcribe with the STT tool, then correct the text by ear.
- Optional: `backend\songs\<song>\<song>.translations.txt` with one translation line per lyric line.

## 3. Align the lyrics to the audio (timing)
```
python backend\align.py --song "backend\songs\<song>\<song>.wav" --lyrics "backend\songs\<song>\<song>.lyrics.txt"
```
`--lyrics` defaults to `<song>.lyrics.txt` next to the audio.
Pipeline: vocal isolation -> MMS_FA forced alignment (romanized via
uroman for non-Latin scripts) -> onset snapping.

Engines (`align.py --engine auto|audiocpp|torch`, default `auto`): separation
uses the native audio.cpp HTDemucs when installed (run
`backend\setup_audiocpp.ps1` once; ~10x faster on Vulkan, output identical to
Demucs), else Python Demucs. Alignment defaults to torch MMS_FA (audio.cpp's
MMS-300M port diverges on fast/repetitive songs) and falls back to audio.cpp
when torch is unavailable; `--engine audiocpp` forces the native aligner,
`--lang`/`--ac-backend` tune it. Without audio.cpp installed everything runs
exactly as before.
Outputs next to the song (inside `backend\songs\<song>\`): `<song>.timing.json`
(line + word times), `<song>.lrc` (player-ready), `stems\<song>_vocals.wav`,
plus a confidence report.

## 4. Render the video
One-shot lottery driver (picks pixel or cinematic, seeded by the song name so
the same song always gets the same style; override with `--style`; `--song`
may be the audio path, the song folder, or just the folder name):
```
python backend\make_video.py --song "backend\songs\<song>\<song>.wav" --title "Song Title" --out "C:\Projects\lyric-video\Song Title.mp4"
```

Pixel style, with the theme generated from the song itself:
```
python backend\pixel_theme.py --song "backend\songs\<song>\<song>.wav" --title "Song Title" --out "C:\Projects\lyric-video\Song Title.mp4"
```
Analysis (BPM, major/minor, energy, brightness) -> mood -> scene
(hills/dunes/waves/city/forest), particle type (stars/rain/fireflies/petals/dust),
palette family and animation speed. A hash of the song seeds the randomness, so
every song renders differently; `backend\songs\<song>\<song>.theme.json` caches
(and lets you tweak) the theme - use `--force-theme` to regenerate.

Song theme (background follows what the song is about, not only its tempo):
- The pixel theme auto-detects a named preset from the title and lyric text.
  Titles/lyrics mentioning `pulang`, `kampung`, `balik kampung`, `desa`,
  `sawah`, `padi` select the **kampung** preset: dusk padi hills, palm
  silhouettes, lit kampung houses, a surau dome/minaret, fence and fireflies.
  This overrides the mood-derived scene (a 124 BPM hometown song would
  otherwise become `city`).
- The full video opens with a large pixel title card (fades in at 0.4 s, holds
  ~5 s, clears before the first sung line). If the title already contains the
  artist (e.g. `DRTSP - Pulang`), the header/end card do not repeat `DRTSP`.
- The vertical clip opens with the same large pixel title card
  (`DRTSP - Pulang` + `LYRIC VIDEO`): it fades in at 0.35 s, holds and clears
  by 5.5 s (`CLIP_TITLE_IN`/`CLIP_TITLE_OUT` in `make_clip.py`). It sits in
  the band between the header and the lyric rows, so the first lyric (which
  can start 0.8 s into the clip) is never covered. The kampung landscape is
  drawn after the sky/moon, so the moon stays visible once the card clears.
- Equalizer bars use fixed high-contrast cyan/mint (`SPECTRUM_A`/`SPECTRUM_B`
  in `pixel_theme.py`, and the matching tuple in `make_clip.py`) so they stand
  out from the warm background palette.
- Force it explicitly with `--theme kampung` on `pixel_theme.py`, or
  `--theme kampung` on `make_video.py` (forces pixel style; the lottery does
  not apply). Other overrides: `--scene hills|dunes|waves|city|forest|kampung`,
  `--palette night|dusk|rain|ember|violet|kampung`, `--particles NAME`.
- The vertical clip (`make_clip.py`) reuses the cached theme, including the
  kampung scene, so full video and clip match.
- Add a new theme in `pixel_theme.py`: a `THEME_PRESETS` entry, a palette in
  `BASE_PALETTES`, a `horizon_mask()` scene branch, and (for the clip) a
  matching branch in `make_clip.py`; then add its keywords to
  `THEME_KEYWORDS`/`detect_theme_hint()` and `theme_hint()` in `make_video.py`.

Cinematic style alternative (procedural painterly background):
```
python backend\render_cine.py --song "backend\songs\<song>\<song>.wav" --title "Song Title" --scene moon|rain --palette moonlit|dusk|rain|indigo
```
Optional `--bg picture.jpg` uses your own artwork as the background.

### Karaoke mode (sing-along)
Add `--karaoke` to `make_video.py` (either style) or directly to
`pixel_theme.py` / `render_cine.py`:
```
python backend\make_video.py --song "backend\songs\<song>\<song>.wav" --title "Song Title" --karaoke --out "C:\Projects\lyric-video\Song Title karaoke.mp4"
```
The sung line stays centred with the usual word-by-word highlight; the
previous and next lines are shown dimmed above and below it (unsung colour,
~38% opacity, no translation subtext). In gaps/intros the upcoming line is
centred dimmed, and after the last line only it remains as the dimmed top
line so the centre stays free for the end card. The window logic lives in
`backend\karaoke.py` (`karaoke_window`). Without `--karaoke` every render is
unchanged. The auto social clip is not karaoke-styled. A song without
`<song>.timing.json` renders as before (no lyrics to window).

Karaoke version for every song (standard sing-along version: karaoke display
plus a 25% guide vocal over the backing track; the first run per song builds
`stems\<song>_vocalmix25.wav`, about 1-2 minutes, then it is reused):
```
python backend\make_video.py --song "backend\songs\Quick Fixed\Quick Fixed.flac" --title "Quick Fixes" --style pixel --karaoke --vocal-level 0.25 --out "C:\Projects\lyric-video\Quick Fixes karaoke.mp4"
python backend\make_video.py --song "backend\songs\DRTSP - Chipmunk Vers. Terima Kasih untuk Segalanya\DRTSP - Chipmunk Vers. Terima Kasih untuk Segalanya.wav" --title "Terima Kasih untuk Segalanya" --style pixel --karaoke --vocal-level 0.25 --out "C:\Projects\lyric-video\Terima Kasih untuk Segalanya karaoke.mp4"
python backend\make_video.py --song "backend\songs\Moon\Moon.wav" --title "Badr" --style cinematic --karaoke --vocal-level 0.25 --out "C:\Projects\lyric-video\Badr karaoke.mp4"
python backend\make_video.py --song "backend\songs\DRTSP - Pulang\DRTSP - Pulang.wav" --title "DRTSP - Pulang" --style pixel --karaoke --vocal-level 0.25 --out "C:\Projects\lyric-video\DRTSP - Pulang karaoke.mp4"
```
Drop `--vocal-level 0.25` for full vocals, or use `--no-vocals` for a pure
backing track. Karaoke outputs are local renders (gitignored like all mp4s).

### Vocal-free (instrumental) rendering
`--no-vocals` (with or without `--karaoke`) renders to the backing track
instead of the full mix:
```
python backend\make_video.py --song "backend\songs\<song>\<song>.wav" --title "Song Title" --karaoke --no-vocals
python backend\make_instrumental.py --song "backend\songs\<song>\<song>.wav" [--force] [--engine auto|audiocpp|torch]
```
Guide vocal: `--vocal-level L` (0.0-1.0) on either script plays
instrumental + L*vocals (`stems\<song>_vocalmix<NN>.wav`, built/reused on
demand) - e.g. `--vocal-level 0.25` for a quiet sing-along guide. Level 0 is
`--no-vocals`; level 1.0 is the original mix. Out-of-range levels are a
usage error.

`make_instrumental.py` separates with Demucs (audio.cpp/Vulkan when
resolvable, else torch CPU) and saves `stems\<song>_instrumental.wav` =
drums+bass+other summed (also refreshes `<song>_vocals.wav` when missing);
`make_video.py` builds it on demand and refuses to render with vocals if
separation fails. `--no-vocals` also applies to the auto social clip.
Expect normal Demucs bleed (reverb tails, backing vocals may remain in the
instrumental) - a sing-along practice track, not a studio instrumental.

## 5. Social clip (automatic)
`make_video.py` also renders a vertical 9:16 clip (1080x1920, chorus section,
safe-area aware) next to the full video: `"<Title> clip.mp4"`. The chorus is
auto-detected as the second occurrence of the most repeated lyric line; skip
with `--no-clip`, or cut any section manually:
```
python backend\make_clip.py --song "backend\songs\<song>\<song>.wav" --title "Title" --start 68.6 --end 97.2 --out "C:\Projects\lyric-video\Title clip.mp4"
```

`DRTSP - Pulang clip.mp4` uses the user-chosen tightened window
**01:36-02:00 (96-120 s)**, 24 s instead of the auto-detected chorus. It covers
`Dengarlah gema...` and all of Drop 1 (`Pulang! / Kembali ke asal. / Pulang! /
Kasih takkan pudar!`), ending on the last sung word (119.04 s; next line starts
at 153.60 s) with the 2 s fade-out starting at 118 s. No lyric-free tail.
Render it with:
```
python backend\make_clip.py --song "backend\songs\DRTSP - Pulang\DRTSP - Pulang.wav" --title "DRTSP - Pulang" --start 96 --end 120 --out "C:\Projects\lyric-video\DRTSP - Pulang clip.mp4"
```

### Timing audit (`DRTSP - Pulang`)
Every line was checked against three independent signals: isolated-vocal
energy, active-region boundaries, and targeted faster-whisper `large-v3`
slices with/without an `initial_prompt` (unprompted ASR hallucinates
`Terima kasih kerana menonton!` / `Sari kata oleh SDI Media` on wordless
vocal runs - ignore those). Confirmed fixes: line 13 `Biar` starts 153.60;
line 17 `hujung` 180.26-181.14 and `dunia` 181.14-183.38; line 18 `tempatku`
187.72-190.05; line 19 `Gendang` 197.72-198.95; line 23 `pudar!` 212.60;
line 24 ends 227.15 before line 25 `Jiwa` starts 227.20; line 8 `gema...`
is held 98.04-103.45 over the sustained vocal run. See
`tests\test_pulang_video.py`.

## Checks
- `python -m unittest discover -s tests -v`: regression suite for the Pulang
  assets and renderers (timing/lyric/LRC integrity, audited timings, kampung
  theme, title cards, equalizer colours, rendered dimensions/durations).
- `python backend\check_timing.py [TIMING_OR_SONG]` validates any timing file:
  internal consistency (line/word durations, overlaps, word order, words inside
  their line, word text re-assembling the line, audio bounds), the
  `<song>.lyrics.txt` sheet and `<song>.lrc` when present, and the isolated
  vocal stem `<song folder>\stems\<song>_vocals.wav` when present (first
  sustained onset, each line start vs active vocal regions). Options:
  `--asr FILE` for an `[start - end] text` transcript cross-check (`--asr-tol`),
  `--vocals`, `--lyrics`, `--lrc` to override paths, `--no-vocals/--no-lyrics/
  --no-lrc` to skip, `--onset-tol`, `--strict` (warnings fail), `--quiet`. The
  argument can be a `*.timing.json` or the song path; omitted, it checks
  `backend\songs\Moon\Moon.timing.json`. Exit codes: 0 ok, 1 errors (or
  warnings with `--strict`), 2 bad usage / unreadable timing. Errors name the
  line/word, value and fix; word-order overlaps are warnings because
  alignment may overlap adjacent words slightly.
- Timing audit status: all four songs pass the checker with 0 errors and
  no internal warnings - `DRTSP - Pulang` and `Terima Kasih untuk Segalanya`
  (Chipmunk) are 0 errors / 0 warnings; `Quick Fixed` and `Moon` each keep
  one expected warning because their first sustained vocal onset is a
  wordless intro run (0.14 s vs line 0 at 19.44 s; 12.84 s vs line 0 at
  34.84 s). The three older songs (Quick Fixed, Chipmunk, Moon) were remapped
  against isolated-vocal energy, active-region boundaries and targeted
  faster-whisper `large-v3` slices: lines that started early/late were
  re-anchored, word times follow the ASR/phrase boundaries, holds span
  wordless vocal runs (e.g. Moon line 7 `...فداءِ` 74.95-77.00 and line 16
  `يا قمري` 134.66-145.40, Quick Fixed line 52 226.38-232.80). Their `.lrc`
  files were regenerated with the right `[ti:...]` titles (`Quick Fixed`,
  `Terima Kasih untuk Segalanya`, `Moon`, `DRTSP - Pulang`).
- Full-video re-renders after the timing fixes: `Quick Fixes.mp4` (pixel),
  `Terima Kasih untuk Segalanya.mp4` (pixel), `Badr.mp4` (cinematic, Moon
  timing, title `Badr`), `Badr mobile.mp4` (vertical cinematic, Moon timing)
  and `Badr_pixel.mp4` (pixel, Moon timing). Clips: `Quick Fixes clip.mp4`
  (136.4-171.3 s), `Terima Kasih untuk Segalanya clip.mp4` (68.6-97.2 s) and
  `Badr clip.mp4` (113.8-135.07 s).
- Review the video; timestamp feedback ("2:32 delayed") goes straight into
  `<song>.timing.json` or the theme file and re-render. `make_clip.py --stills`
  saves frames at the clip start+2 s, middle and end-2 s for a quick check.
