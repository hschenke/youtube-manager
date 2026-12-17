"""Unit tests for YouTube input and path validators."""

from pathlib import Path

import pytest
from src.exceptions import ValidationError
from src.validators import (
    build_watch_url,
    ensure_safe_path,
    parse_channel_url,
    parse_playlist_id,
    parse_video_id,
    validate_browser_name,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1ZKQDTvFBZ4", "1ZKQDTvFBZ4"),
        ("https://www.youtube.com/watch?v=1ZKQDTvFBZ4", "1ZKQDTvFBZ4"),
        ("https://youtu.be/1ZKQDTvFBZ4?t=12", "1ZKQDTvFBZ4"),
        ("https://youtube.com/shorts/1ZKQDTvFBZ4", "1ZKQDTvFBZ4"),
        ("https://studio.youtube.com/video/1ZKQDTvFBZ4/edit", "1ZKQDTvFBZ4"),
    ],
)
def test_parse_video_id_valid(raw: str, expected: str) -> None:
    assert parse_video_id(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "short",
        "--exec=calc",
        "https://evil.example.com/watch?v=1ZKQDTvFBZ4",
        "javascript:alert(1)",
    ],
)
def test_parse_video_id_invalid(raw: str) -> None:
    with pytest.raises(ValidationError):
        parse_video_id(raw)


def test_parse_playlist_id_valid_and_invalid() -> None:
    pid = "PLD8tbuzegHUjZOJBlK5LtLlF6GzSYbbnQ"
    assert parse_playlist_id(pid) == pid
    assert parse_playlist_id(f"https://www.youtube.com/playlist?list={pid}") == pid
    with pytest.raises(ValidationError):
        parse_playlist_id("https://evil.com/playlist?list=PLD8tbuzegHUjZOJBlK5LtLlF6GzSYbbnQ")


def test_parse_channel_url() -> None:
    assert parse_channel_url("@holgithegreat") == "https://www.youtube.com/@holgithegreat/videos"
    assert (
        parse_channel_url("https://www.youtube.com/@holgithegreat/streams")
        == "https://www.youtube.com/@holgithegreat/videos"
    )
    with pytest.raises(ValidationError):
        parse_channel_url("https://example.com/@holgithegreat")


def test_build_watch_url_and_safe_path(tmp_path: Path) -> None:
    assert build_watch_url("1ZKQDTvFBZ4") == "https://www.youtube.com/watch?v=1ZKQDTvFBZ4"
    inside = tmp_path / "clip.mp3"
    assert ensure_safe_path(inside, tmp_path) == inside.resolve()
    with pytest.raises(ValidationError):
        ensure_safe_path(tmp_path / ".." / "outside.mp3", tmp_path)


def test_validate_browser_name() -> None:
    assert validate_browser_name(" Chrome ") == "chrome"
    assert validate_browser_name("edge") == "edge"
    with pytest.raises(ValidationError):
        validate_browser_name("chrome;rm -rf")
