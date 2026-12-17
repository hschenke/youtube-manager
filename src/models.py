"""Immutable data models for yt-music-tagger."""

from dataclasses import dataclass


@dataclass(frozen=True)
class VideoItem:
    """Metadata for a single YouTube video or local media file."""

    video_id: str
    title: str
    url: str
    description: str
    duration_sec: float | None = None


@dataclass(frozen=True)
class TrackMatch:
    """Recognized music track metadata."""

    artist: str
    title: str
    offset_sec: int
    shazam_url: str | None = None

    @property
    def credit(self) -> str:
        """Return formatted Artist - Title credit string."""
        return f"{self.artist} - {self.title}"


@dataclass(frozen=True)
class ScanRow:
    """Single row stored in the review CSV."""

    video_id: str
    url: str
    title: str
    status: str
    artist: str
    track_title: str
    music_credit: str
    sample_offset_sec: str
    has_existing_music: bool
    existing_music: str
    apply: str
    notes: str


@dataclass(frozen=True)
class ApplySummary:
    """Aggregated outcome counts for applying CSV description updates."""

    total: int
    updated: int
    skipped: int
    failed: int
