# YouTube Manager Workspace Rules

## YouTube Shorts Workflow
- **No music scans on Shorts:** Do not run or propose `shazamio` / audio music-credit scans for YouTube Shorts. If a Short already contains a `🎵 Music:` credit, preserve it; otherwise skip music recognition entirely.
- **Prioritize by views:** When preparing or executing Shorts optimization batches (titles, descriptions, playlist assignment), process Shorts prioritized by view count descending (highest-performing Shorts first).

## Single-Video vs. Batch Updates
- **Browser first for single videos:** For single-video updates (title, description, tags, playlist assignment — not bulk/batch processing), always use YouTube Studio in the browser first to conserve YouTube Data API v3 daily quota.
- **API for batches & thumbnails:** Reserve the YouTube Data API CLI (`batch-update`, `add-to-playlist`, `clean`, `apply`) for multi-video batch operations, and use `set-thumbnail` via API when uploading custom thumbnails (since browser thumbnail upload in YouTube Studio can be unreliable).

## Thumbnail Design Standards
- **No duplicate `4K` text:** Never put `4K` in `thumb_title` or `thumb_subtitle` when the `4K` corner badge is active (enforced automatically in `render_thumbnail()`).
- **Visual variety across videos:** Alternate `text_align` (`"left"` and `"right"`) and vary `style` presets (fonts and color palettes) across thumbnails so they do not look repetitive.
- **Subject clearance:** Select frames where the headline/subtitle overlay sits over open sky, water, or negative space rather than covering the main visual subject. Always visually inspect rendered thumbnails before finalizing.
