"""Unit tests for frame scoring and thumbnail rendering."""

import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from src.exceptions import ValidationError
from src.thumbnail_maker import (
    MAX_THUMB_BYTES,
    THUMB_SIZE,
    load_thumbnail_specs,
    render_thumbnail,
    score_frame,
)


def test_score_frame_prefers_vivid_sharp_over_dark_flat() -> None:
    dark = Image.new("RGB", (640, 360), (5, 5, 5))
    vivid = Image.new("RGB", (640, 360), (20, 140, 180))
    draw = ImageDraw.Draw(vivid)
    for x in range(0, 640, 40):
        draw.rectangle([x, 80, x + 20, 260], fill=(245, 190, 70))
    assert score_frame(vivid) > score_frame(dark)


def test_render_thumbnail_outputs_1280x720_jpeg_under_limit(tmp_path: Path) -> None:
    frame = Image.new("RGB", (1920, 1080), (18, 120, 165))
    draw = ImageDraw.Draw(frame)
    draw.rectangle([0, 600, 1920, 1080], fill=(210, 155, 80))
    out = tmp_path / "sample.jpg"
    saved = render_thumbnail(frame, "SARDINIA COAST", out, subtitle="ITALY · DRONE & DRIVE")
    assert saved == out and out.is_file()
    assert 0 < out.stat().st_size <= MAX_THUMB_BYTES
    with Image.open(out) as check:
        assert check.size == THUMB_SIZE
        assert check.format == "JPEG"


def test_load_thumbnail_specs_valid_and_invalid(tmp_path: Path) -> None:
    spec_file = tmp_path / "specs.json"
    spec_file.write_text(
        json.dumps([{"video_id": "E_oKv4gPBiw", "thumb_title": "SARDINIA", "duration_sec": 180}]),
        encoding="utf-8",
    )
    specs = load_thumbnail_specs(spec_file)
    assert len(specs) == 1
    assert specs[0].video_id == "E_oKv4gPBiw"
    assert specs[0].duration_sec == 180

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"video_id": "E_oKv4gPBiw"}]), encoding="utf-8")
    with pytest.raises(ValidationError, match="thumb_title"):
        load_thumbnail_specs(bad)
