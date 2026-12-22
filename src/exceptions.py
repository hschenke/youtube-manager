"""Domain-specific exception hierarchy for youtube-manager."""


class YouTubeManagerError(Exception):
    """Base error for all youtube-manager failures."""


class ValidationError(YouTubeManagerError):
    """Raised when user input, identifiers, or file paths are invalid."""


class AudioFetchError(YouTubeManagerError):
    """Raised when fetching media metadata or audio clips fails."""


class RecognitionError(YouTubeManagerError):
    """Raised when music recognition encounters an unrecoverable error."""


class YouTubeApiError(YouTubeManagerError):
    """Raised when YouTube Data API authentication or updates fail."""
