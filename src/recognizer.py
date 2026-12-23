"""Shazam-based music recognition via shazamio."""

import asyncio
import logging
from pathlib import Path
from typing import Any

import aiohttp
from shazamio import Shazam

from src.audio_fetcher import SAMPLE_DURATION_SEC, compute_sample_offsets, extract_clip
from src.exceptions import RecognitionError
from src.models import TrackMatch

logger = logging.getLogger(__name__)

RECOGNIZE_TIMEOUT_SEC = 30.0
DEFAULT_DELAY_SEC = 2.5
MAX_RETRIES = 2
BACKOFF_BASE_SEC = 1.5


def _parse_track_payload(result: dict[str, Any], offset_sec: int) -> TrackMatch | None:
    track = result.get("track")
    if not isinstance(track, dict):
        return None
    title = str(track.get("title") or "").strip()
    artist = str(track.get("subtitle") or "").strip()
    if not title or not artist:
        return None
    shazam_url = str(track.get("url") or "").strip() or None
    return TrackMatch(artist=artist, title=title, offset_sec=offset_sec, shazam_url=shazam_url)


class ShazamRecognizer:
    """Async audio clip recognizer backed by shazamio."""

    def __init__(self, endpoint_country: str = "DE", language: str = "en-US") -> None:
        self._endpoint_country = endpoint_country
        self._language = language

    async def _recognize_once(self, clip_path: Path) -> dict[str, Any]:
        async with Shazam(
            language=self._language,
            endpoint_country=self._endpoint_country,
        ) as shazam:
            return await asyncio.wait_for(
                shazam.recognize(str(clip_path)),
                timeout=RECOGNIZE_TIMEOUT_SEC,
            )

    async def recognize_clip(self, clip_path: Path, offset_sec: int) -> TrackMatch | None:
        """Recognize a single audio clip with retries and exponential backoff."""
        last_error: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                result = await self._recognize_once(clip_path)
                return _parse_track_payload(result, offset_sec)
            except (TimeoutError, OSError, aiohttp.ClientError) as exc:
                last_error = exc
                err_detail = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
                if attempt >= MAX_RETRIES:
                    break
                sleep_sec = BACKOFF_BASE_SEC * (2**attempt)
                logger.warning("Shazam call failed (%s), retrying in %.1fs", err_detail, sleep_sec)
                await asyncio.sleep(sleep_sec)
        last_detail = (
            f"{type(last_error).__name__}: {last_error}"
            if last_error is not None and str(last_error)
            else type(last_error).__name__ if last_error is not None else "unknown"
        )
        raise RecognitionError(f"Shazam recognition failed after retries: {last_detail}")

    async def recognize_audio_file(
        self,
        audio_path: Path,
        duration_sec: float | None,
        work_dir: Path,
        delay_sec: float = DEFAULT_DELAY_SEC,
    ) -> TrackMatch | None:
        """Slice 1-2 short clips from audio_path and return the first match."""
        offsets = compute_sample_offsets(duration_sec, SAMPLE_DURATION_SEC)
        for idx, offset_sec in enumerate(offsets):
            clip_path = work_dir / f"clip_{offset_sec}.mp3"
            extract_clip(audio_path, clip_path, start_sec=offset_sec)
            match = await self.recognize_clip(clip_path, offset_sec=offset_sec)
            if match is not None:
                return match
            if idx + 1 < len(offsets) and delay_sec > 0:
                await asyncio.sleep(delay_sec)
        return None
