# youtube-manager

Free Python CLI and reusable library for identifying background music in YouTube videos (via `yt-dlp` + `ffmpeg` + `shazamio`) and cleanly writing `Artist - Title` credits into YouTube descriptions via YouTube Data API v3.

## Requirements

- Python 3.11+
- `ffmpeg` installed and on `PATH` (e.g. `winget install Gyan.FFmpeg`)

## Setup

```powershell
cd C:\Users\holge\projects\youtube-manager
uv venv .venv
uv pip install -e ".[dev]"
```

## Quickstart

### 0. One-time OAuth setup (`auth`)

Create a free Google Cloud project, enable **YouTube Data API v3**, configure an OAuth consent screen (External, add your Google account as a Test User), create an OAuth Client ID of type **Desktop App**, and save the downloaded JSON as `client_secret.json` in the project root (or set `YT_CLIENT_SECRETS` in `.env`).

```powershell
.venv\Scripts\youtube-manager.exe auth --status
.venv\Scripts\youtube-manager.exe auth
```

### 1. Export full channel inventory (`inventory`)

Fetch all uploaded videos and statistics directly via YouTube Data API v3 and save a UTF-8 JSON snapshot (and optional CSV):

```powershell
.venv\Scripts\youtube-manager.exe inventory --csv backups\channel_inventory.csv
```

### 2. Clean legacy branding or custom regex (`clean`)

Preview changes offline from an inventory export (dry-run is the default; `--preset branding` removes `@holgithegreat`, `#holgithegreat`, `@holgisnet`, and `Holgi` while preserving `Holli`):

```powershell
.venv\Scripts\youtube-manager.exe clean --from-inventory backups\inventory.json --privacy public --field description --preset branding --show-diffs 5
```

Execute live (automatically writes a pre-write backup to `backups/<timestamp>_clean.json`):

```powershell
.venv\Scripts\youtube-manager.exe clean --from-inventory backups\inventory.json --privacy public --field description --preset branding --execute
```

### 3. Prune verified low-view Shorts (`prune-shorts`)

Verifies official Shorts via the channel `/shorts` tab (0 API quota, protects regular 16:9 videos under 60s), previews matches by default, and writes a pre-delete JSON backup before deleting with `--execute`:

```powershell
.venv\Scripts\youtube-manager.exe prune-shorts --from-inventory backups\inventory.json --max-views 99
.venv\Scripts\youtube-manager.exe prune-shorts --from-inventory backups\inventory.json --max-views 99 --execute
```

### 4. Scan 2-3 videos (dry-run export to CSV)

```powershell
.venv\Scripts\youtube-manager.exe scan --videos 1ZKQDTvFBZ4 --output music_matches.csv
```

Or scan a playlist / channel (default limit 10; skips videos that already have a `Music:` entry unless `--include-existing` is passed):

```powershell
.venv\Scripts\youtube-manager.exe scan --playlist PLD8tbuzegHUjZOJBlK5LtLlF6GzSYbbnQ --limit 10 --output music_matches.csv
.venv\Scripts\youtube-manager.exe scan --channel @holgithegreat --limit 25 --output music_matches.csv
```

To include your own private or unlisted videos, pass browser cookies (e.g. `chrome`, `edge`, `firefox`):

```powershell
.venv\Scripts\youtube-manager.exe scan --videos 1ZKQDTvFBZ4 --cookies-from-browser chrome --output music_matches.csv
```

Or scan local video/audio files:

```powershell
.venv\Scripts\youtube-manager.exe scan --local-dir "D:\Videos\Raw" --output local_matches.csv
```

### 3. Review `music_matches.csv`

Open `music_matches.csv`. Only rows with `apply = yes` and a non-empty `music_credit` will be updated. You can edit `music_credit` or toggle `apply` to `no`/`yes` before applying.

### 4. Dry-run and execute YouTube description updates

Preview changes without touching YouTube:

```powershell
.venv\Scripts\youtube-manager.exe apply --input music_matches.csv
```

To apply updates live (`--execute`), create a free Google Cloud OAuth Desktop client (`YouTube Data API v3` enabled), download `client_secret.json` into the project root (or set `YT_CLIENT_SECRETS` in `.env`), and run:

```powershell
.venv\Scripts\youtube-manager.exe apply --input music_matches.csv --execute
```

Before any live write, original snippets are automatically saved to `backups/<timestamp>_apply.json` (UTF-8 without BOM; `backups/` is git-ignored).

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
