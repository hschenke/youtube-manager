# yt-music-tagger

Free Python CLI and reusable library for identifying background music in YouTube videos (via `yt-dlp` + `ffmpeg` + `shazamio`) and cleanly writing `Artist - Title` credits into YouTube descriptions via YouTube Data API v3.

## Requirements

- Python 3.11+
- `ffmpeg` installed and on `PATH` (e.g. `winget install Gyan.FFmpeg`)

## Setup

```powershell
cd C:\Users\holge\projects\yt-music-tagger
uv venv .venv
uv pip install -e ".[dev]"
```

## Quickstart

### 1. Scan 2-3 videos (dry-run export to CSV)

```powershell
.venv\Scripts\yt-music-tagger.exe scan --videos 1ZKQDTvFBZ4 --output music_matches.csv
```

Or scan a playlist / channel (default limit 10; skips videos that already have a `Music:` entry unless `--include-existing` is passed):

```powershell
.venv\Scripts\yt-music-tagger.exe scan --playlist PLD8tbuzegHUjZOJBlK5LtLlF6GzSYbbnQ --limit 10 --output music_matches.csv
.venv\Scripts\yt-music-tagger.exe scan --channel @holgithegreat --limit 25 --output music_matches.csv
```

To include your own private or unlisted videos, pass browser cookies (e.g. `chrome`, `edge`, `firefox`):

```powershell
.venv\Scripts\yt-music-tagger.exe scan --videos 1ZKQDTvFBZ4 --cookies-from-browser chrome --output music_matches.csv
```

Or scan local video/audio files:

```powershell
.venv\Scripts\yt-music-tagger.exe scan --local-dir "D:\Videos\Raw" --output local_matches.csv
```

### 2. Review `music_matches.csv`

Open `music_matches.csv`. Only rows with `apply = yes` and a non-empty `music_credit` will be updated. You can edit `music_credit` or toggle `apply` to `no`/`yes` before applying.

### 3. Dry-run and execute YouTube description updates

Preview changes without touching YouTube:

```powershell
.venv\Scripts\yt-music-tagger.exe apply --input music_matches.csv
```

To apply updates live (`--execute`), create a free Google Cloud OAuth Desktop client (`YouTube Data API v3` enabled), download `client_secret.json` into the project root (or set `YT_CLIENT_SECRETS` in `.env`), and run:

```powershell
.venv\Scripts\yt-music-tagger.exe apply --input music_matches.csv --execute
```

Only the `Music:` block is filled (using `Artist - Title`); existing playlist links, maps, chapters, hashtags, and channel handles remain untouched.

## Reusing in `youtube-upload-bot`

Core modules (`src/recognizer.py`, `src/description.py`, `src/audio_fetcher.py`, `src/models.py`) are decoupled from the CLI and YouTube API:

```python
from src import ShazamRecognizer, extract_existing_music, inject_music_credit
```

## Development Checks

```powershell
.venv\Scripts\ruff.exe check .
.venv\Scripts\pytest.exe -v
```
