"""Domain-specific exception hierarchy for yt-music-tagger."""


class MusicTaggerError(Exception):
    """Base error for all yt-music-tagger failures."""


class ValidationError(MusicTaggerError):
    """Raised when user input, identifiers, or file paths are invalid."""


class AudioFetchError(MusicTaggerError):
    """Raised when fetching media metadata or audio clips fails."""


class RecognitionError(MusicTaggerError):
    """Raised when music recognition encounters an unrecoverable error."""


class YouTubeApiError(MusicTaggerError):
    """Raised when YouTube Data API authentication or updates fail."""
