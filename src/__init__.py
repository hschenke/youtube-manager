"""Public library exports for youtube-manager."""

from src.__version__ import __version__
from src.description import extract_existing_music, inject_music_credit, normalize_music_header
from src.models import TrackMatch
from src.recognizer import ShazamRecognizer

__all__ = [
    "ShazamRecognizer",
    "TrackMatch",
    "__version__",
    "extract_existing_music",
    "inject_music_credit",
    "normalize_music_header",
]
