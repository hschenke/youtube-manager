"""Immutable data models for youtube-manager."""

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


@dataclass(frozen=True)
class AuthStatus:
    """Local OAuth credential and token readiness snapshot."""

    client_secrets_path: str
    client_secrets_exists: bool
    token_path: str
    token_exists: bool
    token_valid: bool
    token_expired: bool
    has_refresh_token: bool


@dataclass(frozen=True)
class ChannelInfo:
    """Basic metadata for the authenticated YouTube channel."""

    channel_id: str
    title: str
    custom_url: str
    uploads_playlist_id: str
    video_count: int


@dataclass(frozen=True)
class ChannelVideo:
    """Metadata and statistics for a video fetched from YouTube Data API."""

    video_id: str
    title: str
    description: str
    published_at: str
    privacy_status: str
    category_id: str
    tags: tuple[str, ...]
    duration_sec: int | None
    view_count: int
    like_count: int
    comment_count: int
    default_language: str | None = None
    default_audio_language: str | None = None
    is_short_candidate: bool = False

    @property
    def url(self) -> str:
        """Return canonical YouTube watch URL."""
        return f"https://www.youtube.com/watch?v={self.video_id}"


@dataclass(frozen=True)
class QuotaEstimate:
    """Estimated YouTube Data API v3 quota usage for a batch action."""

    operation: str
    item_count: int
    units_per_item: int
    total_units: int
    daily_limit: int
    fits_daily_quota: bool


@dataclass(frozen=True)
class CleanChange:
    """Planned title and/or description cleanup change for one video."""

    video_id: str
    old_title: str
    new_title: str
    old_description: str
    new_description: str

    @property
    def title_changed(self) -> bool:
        """Return True when title differs."""
        return self.old_title != self.new_title

    @property
    def description_changed(self) -> bool:
        """Return True when description differs."""
        return self.old_description != self.new_description

    @property
    def changed(self) -> bool:
        """Return True when either title or description differs."""
        return self.title_changed or self.description_changed


@dataclass(frozen=True)
class BatchUpdateItem:
    """Requested title, description, and/or tags update for one video."""

    video_id: str
    title: str | None = None
    description: str | None = None
    tags: tuple[str, ...] | None = None
