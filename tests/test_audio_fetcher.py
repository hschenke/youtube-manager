"""Unit tests for yt-dlp fallback strategies and cookie env defaults."""

from pathlib import Path

import pytest
from src import audio_fetcher
from src.exceptions import AudioFetchError


def test_download_audio_succeeds_on_primary(tmp_path: Path, monkeypatch) -> None:
    calls: list[list[str]] = []

    def _fake_run(cmd: list[str], timeout_sec: int, label: str) -> str:
        calls.append(cmd)
        (tmp_path / "jTGgWwAAg8w.m4a").write_bytes(b"audio")
        return ""

    monkeypatch.setattr(audio_fetcher, "_run_cmd", _fake_run)
    result = audio_fetcher.download_audio("jTGgWwAAg8w", tmp_path)
    assert result.name == "jTGgWwAAg8w.m4a"
    assert len(calls) == 1


def test_download_audio_falls_back_on_403(tmp_path: Path, monkeypatch) -> None:
    calls: list[list[str]] = []
    stale_part = tmp_path / "jTGgWwAAg8w.m4a.part"
    stale_part.write_bytes(b"partial")

    def _fake_run(cmd: list[str], timeout_sec: int, label: str) -> str:
        calls.append(cmd)
        if len(calls) == 1:
            raise AudioFetchError("HTTP Error 403: Forbidden")
        assert not stale_part.exists()
        (tmp_path / "jTGgWwAAg8w.m4a").write_bytes(b"audio-hls")
        return ""

    monkeypatch.setattr(audio_fetcher, "_run_cmd", _fake_run)
    result = audio_fetcher.download_audio("jTGgWwAAg8w", tmp_path)
    assert result.name == "jTGgWwAAg8w.m4a"
    assert len(calls) == 2
    assert "bestaudio[protocol^=m3u8]/bestaudio[ext=m4a]/bestaudio/best" in calls[1]


def test_download_audio_raises_after_all_strategies_fail(tmp_path: Path, monkeypatch) -> None:
    calls: list[list[str]] = []

    def _fake_run(cmd: list[str], timeout_sec: int, label: str) -> str:
        calls.append(cmd)
        raise AudioFetchError(f"fail #{len(calls)}")

    monkeypatch.setattr(audio_fetcher, "_run_cmd", _fake_run)
    with pytest.raises(AudioFetchError, match="fail #3"):
        audio_fetcher.download_audio("jTGgWwAAg8w", tmp_path)
    assert len(calls) == len(audio_fetcher.DOWNLOAD_STRATEGIES)


def test_yt_dlp_base_cmd_uses_env_browser_cookies(monkeypatch) -> None:
    monkeypatch.setenv("YT_COOKIES_FROM_BROWSER", "edge")
    monkeypatch.delenv("YT_COOKIES_FILE", raising=False)
    cmd = audio_fetcher._yt_dlp_base_cmd()
    idx = cmd.index("--cookies-from-browser")
    assert cmd[idx + 1] == "edge"
