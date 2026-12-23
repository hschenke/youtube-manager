"""Unit tests for frame scoring, grading, night mode, and thumbnail rendering."""

import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageStat
from src.exceptions import ValidationError
from src.thumbnail_maker import (
    MAX_THUMB_BYTES,
    THUMB_SIZE,
    build_thumb_filename,
    is_night_spec,
    load_thumbnail_specs,
    render_thumbnail,
    score_frame,
)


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
