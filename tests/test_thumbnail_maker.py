"""Unit tests for frame scoring, grading, night mode, and thumbnail rendering."""

import argparse
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageStat
from src import cli_thumbs
from src.exceptions import AudioFetchError, ValidationError
from src.thumbnail_maker import (
    MAX_THUMB_BYTES,
    THUMB_SIZE,
    build_thumb_filename,
    is_night_spec,
    load_thumbnail_specs,
    render_thumbnail,
    score_frame,
)
from src.thumbnail_styles import CalloutArrow, compose_collage, pick_style_for_spec


def _make_night_city_frame() -> Image.Image:
    img = Image.new("RGB", (640, 360), (8, 12, 24))
    draw = ImageDraw.Draw(img)
    for x in range(40, 600, 55):
        draw.rectangle([x, 220, x + 22, 260], fill=(255, 210, 90))
    for x in range(70, 580, 90):
        draw.ellipse([x, 120, x + 18, 138], fill=(255, 110, 180))
    return img


def test_score_frame_prefers_vivid_sharp_over_dark_flat() -> None:
    dark = Image.new("RGB", (640, 360), (5, 5, 5))
    vivid = Image.new("RGB", (640, 360), (20, 140, 180))
    draw = ImageDraw.Draw(vivid)
    for x in range(0, 640, 40):
        draw.rectangle([x, 80, x + 20, 260], fill=(245, 190, 70))
    assert score_frame(vivid) > score_frame(dark)


def test_is_night_spec_detection() -> None:
    assert is_night_spec("SARDINIA NIGHT", "ELECTRIC 4K") is True
    assert is_night_spec("BERLIN FIREWORKS", "NEW YEAR'S EVE") is True
    assert is_night_spec("TAMPA & CLEARWATER", "DAY TO NIGHT") is True
    assert is_night_spec("SARDINIA COAST", "ITALY · 4K DRONE") is False


def test_score_frame_night_mode_prefers_city_night_over_day_and_black() -> None:
    pitch_black = Image.new("RGB", (640, 360), (2, 2, 2))
    day_frame = Image.new("RGB", (640, 360), (145, 185, 220))
    night_city = _make_night_city_frame()
    night_score = score_frame(night_city, night_mode=True)
    assert night_score > score_frame(day_frame, night_mode=True)
    assert night_score > score_frame(pitch_black, night_mode=True)


def test_build_thumb_filename_slugifies_title_and_keeps_id() -> None:
    assert build_thumb_filename("GENOA TO GERMANY", "MJPbWTfoF6Q") == (
        "genoa_to_germany_MJPbWTfoF6Q.jpg"
    )
    assert build_thumb_filename("Sardinia & Coast!", "qExL9lUGZ3M") == (
        "sardinia_coast_qExL9lUGZ3M.jpg"
    )
    assert build_thumb_filename("   ", "14FUdYpNOx8") == "14FUdYpNOx8.jpg"


def test_render_thumbnail_outputs_1280x720_jpeg_under_limit(tmp_path: Path) -> None:
    frame = Image.new("RGB", (1920, 1080), (18, 120, 165))
    draw = ImageDraw.Draw(frame)
    draw.rectangle([0, 600, 1920, 1080], fill=(210, 155, 80))
    out_day = tmp_path / "sample_day.jpg"
    out_boost = tmp_path / "sample_boost.jpg"
    out_night = tmp_path / "sample_night.jpg"
    saved_day = render_thumbnail(frame, "SARDINIA COAST", out_day, subtitle="ITALY · 4K DRONE")
    saved_boost = render_thumbnail(
        frame, "GENOA TO GERMANY", out_boost, subtitle="FERRY ROADTRIP", color_boost=1.25
    )
    saved_night = render_thumbnail(
        _make_night_city_frame(),
        "SARDINIA NIGHT",
        out_night,
        subtitle="ELECTRIC 4K",
        night_mode=True,
    )
    for saved in (saved_day, saved_boost, saved_night):
        assert saved.is_file() and 0 < saved.stat().st_size <= MAX_THUMB_BYTES
        with Image.open(saved) as check:
            assert check.size == THUMB_SIZE
            assert check.format == "JPEG"
    with Image.open(out_day) as check:
        top_band = check.crop((0, 0, THUMB_SIZE[0], 220))
        assert ImageStat.Stat(top_band).stddev[0] > 20.0


def test_load_thumbnail_specs_valid_night_and_invalid(tmp_path: Path) -> None:
    spec_file = tmp_path / "specs.json"
    spec_file.write_text(
        json.dumps(
            [
                {
                    "video_id": "E_oKv4gPBiw",
                    "thumb_title": "SARDINIA",
                    "duration_sec": 180,
                    "frame_sec": 42,
                    "color_boost": 1.28,
                },
                {"video_id": "14FUdYpNOx8", "thumb_title": "SARDINIA NIGHT"},
                {
                    "video_id": "eFZeUtlK0yc",
                    "thumb_title": "TAMPA NIGHT",
                    "night_mode": False,
                },
            ]
        ),
        encoding="utf-8",
    )
    specs = load_thumbnail_specs(spec_file)
    assert len(specs) == 3
    assert specs[0].night_mode is False
    assert specs[0].frame_sec == 42
    assert specs[0].color_boost == 1.28
    assert specs[1].night_mode is True
    assert specs[1].frame_sec is None
    assert specs[1].color_boost == 1.0
    assert specs[2].night_mode is False

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"video_id": "E_oKv4gPBiw"}]), encoding="utf-8")
    with pytest.raises(ValidationError, match="thumb_title"):
        load_thumbnail_specs(bad)


def test_pick_style_for_spec_thematic_explicit_and_deterministic() -> None:
    assert pick_style_for_spec("id1", "PINK SALT LAKES").name == "neon_night"
    assert pick_style_for_spec("id2", "MIAMI SUNRISE").name == "sunset_amber"
    assert pick_style_for_spec("id3", "SCOOTER TRAIL").name == "action_italic"
    assert pick_style_for_spec("id4", "AIRLIE BEACH").name == "ocean_cyan"
    assert pick_style_for_spec("id5", "FLORIDA GOLF 4K").name == "emerald_nature"
    assert (
        pick_style_for_spec("id6", "PLAIN TITLE", explicit_style="sunset_amber").name
        == "sunset_amber"
    )
    first = pick_style_for_spec("sameVideoId", "NEUTRAL PLACE").name
    assert first == pick_style_for_spec("sameVideoId", "NEUTRAL PLACE").name


def test_compose_collage_and_callout_render(tmp_path: Path) -> None:
    f1 = Image.new("RGB", (640, 360), (20, 110, 200))
    f2 = Image.new("RGB", (640, 360), (220, 120, 40))
    f3 = Image.new("RGB", (640, 360), (30, 180, 110))
    collage = compose_collage([f1, f2, f3], THUMB_SIZE)
    assert collage.size == THUMB_SIZE
    out = tmp_path / "callout_collage.jpg"
    callout = CalloutArrow(start=(420, 260), end=(640, 420), label="RUINS")
    saved = render_thumbnail(
        collage,
        "CYPRUS BEST OF",
        out,
        subtitle="PART 2",
        style="ocean_cyan",
        video_id="jTGgWwAAg8w",
        callout=callout,
    )
    assert saved.is_file() and saved.stat().st_size <= MAX_THUMB_BYTES


def test_load_thumbnail_specs_extended_fields(tmp_path: Path) -> None:
    spec_file = tmp_path / "ext_specs.json"
    spec_file.write_text(
        json.dumps(
            [
                {
                    "video_id": "YS_dWmct0i4",
                    "thumb_title": "SAINT NICHOLAS",
                    "style": "gold_cinema",
                    "callout": {"start": [380, 250], "end": [610, 430], "label": "RUINS"},
                },
                {
                    "video_id": "jTGgWwAAg8w",
                    "thumb_title": "CYPRUS BEST OF",
                    "collage_secs": [20, 110, 190],
                },
            ]
        ),
        encoding="utf-8",
    )
    specs = load_thumbnail_specs(spec_file)
    assert specs[0].style == "gold_cinema"
    assert specs[0].callout is not None
    assert specs[0].callout.end == (610, 430)
    assert specs[0].callout.label == "RUINS"
    assert specs[1].collage_secs == (20, 110, 190)


def test_stage_cookies_copy_isolates_original(tmp_path: Path) -> None:
    src_cookies = tmp_path / "cookies.txt"
    original_content = "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tabc\n"
    src_cookies.write_text(original_content, encoding="utf-8")
    work_dir = tmp_path / "work"
    work_dir.mkdir()

    assert cli_thumbs._stage_cookies_copy(None, work_dir) is None
    staged = cli_thumbs._stage_cookies_copy(src_cookies, work_dir)
    assert staged is not None
    assert staged != src_cookies
    assert staged.read_text(encoding="utf-8") == original_content

    staged.write_text("mutated", encoding="utf-8")
    assert src_cookies.read_text(encoding="utf-8") == original_content

    with pytest.raises(AudioFetchError, match="not found"):
        cli_thumbs._stage_cookies_copy(tmp_path / "missing.txt", work_dir)


def test_handle_make_thumbnails_delays_only_between_rendered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec_file = tmp_path / "specs.json"
    out_dir = tmp_path / "thumbs"
    out_dir.mkdir()
    spec_file.write_text(
        json.dumps(
            [
                {"video_id": "aaa111bbb22", "thumb_title": "FIRST"},
                {"video_id": "ccc333ddd44", "thumb_title": "SECOND"},
                {"video_id": "eee555fff66", "thumb_title": "THIRD"},
            ]
        ),
        encoding="utf-8",
    )
    existing = out_dir / build_thumb_filename("FIRST", "aaa111bbb22")
    existing.write_bytes(b"already-rendered")

    sleep_calls: list[float] = []
    monkeypatch.setattr(cli_thumbs.time, "sleep", sleep_calls.append)
    monkeypatch.setattr(
        cli_thumbs,
        "extract_best_frame",
        lambda *_a, **_kw: Image.new("RGB", (64, 36), (10, 20, 30)),
    )

    def _fake_render(_frame: Image.Image, _title: str, out_path: Path, **_kw: object) -> Path:
        out_path.write_bytes(b"img")
        return out_path

    monkeypatch.setattr(cli_thumbs, "render_thumbnail", _fake_render)

    args = argparse.Namespace(
        input=spec_file,
        output_dir=out_dir,
        limit=None,
        resume=True,
        delay=2.5,
        export_upload_json=None,
        cookies_from_browser=None,
        cookies=None,
    )
    rc = cli_thumbs.handle_make_thumbnails(args)
    assert rc == 0
    assert sleep_calls == [2.5]


def test_render_thumbnail_right_align_and_4k_dedup(tmp_path: Path) -> None:
    uniform = Image.new("RGB", (1280, 720), (30, 90, 140))
    out_right = tmp_path / "right.jpg"
    render_thumbnail(
        uniform,
        "MALLORCA",
        out_right,
        subtitle="32 MIN",
        style="gold_cinema",
        text_align="right",
    )
    with Image.open(out_right) as img:
        left_corner = img.crop((20, 20, 190, 110))
        right_half = img.crop((760, 20, 1250, 210))
        assert ImageStat.Stat(left_corner).stddev[0] > 15.0
        assert ImageStat.Stat(right_half).stddev[0] > 25.0

    out_dedup = tmp_path / "dedup.jpg"
    render_thumbnail(
        uniform,
        "AUSTRALIA 4K",
        out_dedup,
        subtitle="ORIGINAL SPEED",
        style="ocean_cyan",
        text_align="left",
    )
    with Image.open(out_dedup) as img:
        right_badge_area = img.crop((1080, 20, 1265, 115))
        assert ImageStat.Stat(right_badge_area).stddev[0] < 12.0


def test_load_thumbnail_specs_text_align_validation(tmp_path: Path) -> None:
    valid = tmp_path / "align_ok.json"
    valid.write_text(
        json.dumps(
            [
                {"video_id": "aaa111bbb22", "thumb_title": "LEFT"},
                {"video_id": "ccc333ddd44", "thumb_title": "RIGHT", "text_align": "right"},
                {"video_id": "eee555fff66", "thumb_title": "EXPLICIT", "text_align": "left"},
            ]
        ),
        encoding="utf-8",
    )
    specs = load_thumbnail_specs(valid)
    assert [s.text_align for s in specs] == ["left", "right", "left"]

    invalid = tmp_path / "align_bad.json"
    invalid.write_text(
        json.dumps([{"video_id": "aaa111bbb22", "thumb_title": "BAD", "text_align": "center"}]),
        encoding="utf-8",
    )
    with pytest.raises(ValidationError, match="text_align"):
        load_thumbnail_specs(invalid)
