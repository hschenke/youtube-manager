"""Unit tests for batch_updater loading, dry-run, backup, and execute flows."""

import json
from pathlib import Path
from typing import Any

import pytest
from src.batch_updater import apply_batch_updates, load_batch_updates
from src.exceptions import ValidationError, YouTubeApiError
from src.models import BatchUpdateItem


class _FakeClient:
    def __init__(self, fail_id: str | None = None) -> None:
        self.fail_id = fail_id
        self.events: list[tuple[str, str]] = []
        self.snippets: dict[str, dict[str, Any]] = {
            "E_oKv4gPBiw": {"title": "Old Sardinia", "description": "Keep", "tags": ["drone"]},
            "yYFBS8eyUqw": {"title": "Same Title", "description": "Keep", "tags": ["bali"]},
            "PrQNF3YYAAU": {"title": "Old Flight", "description": "Keep", "tags": ["4k"]},
        }

    def get_videos_batch(self, video_ids: list[str]) -> list[dict[str, Any]]:
        return [
            {"id": vid, "snippet": dict(self.snippets[vid])}
            for vid in video_ids
            if vid in self.snippets
        ]

    def update_video_snippet(
        self,
        video_id: str,
        *,
        title: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        self.events.append(("update", video_id))
        if video_id == self.fail_id:
            raise YouTubeApiError("Simulated failure")
        return {"title": title, "description": description, "tags": tags}


def test_load_batch_updates_json_formats(tmp_path: Path) -> None:
    list_path = tmp_path / "list.json"
    list_path.write_text(
        json.dumps([{"video_id": "E_oKv4gPBiw", "title": "New Title", "tags": ["a", " b "]}]),
        encoding="utf-8",
    )
    items = load_batch_updates(list_path)
    assert items == [BatchUpdateItem("E_oKv4gPBiw", title="New Title", tags=("a", "b"))]

    obj_path = tmp_path / "obj.json"
    obj_path.write_text(
        json.dumps({"updates": [{"video_id": "yYFBS8eyUqw", "description": "New desc"}]}),
        encoding="utf-8",
    )
    assert load_batch_updates(obj_path) == [
        BatchUpdateItem("yYFBS8eyUqw", description="New desc")
    ]


def test_load_batch_updates_csv_and_validation(tmp_path: Path) -> None:
    csv_path = tmp_path / "updates.csv"
    csv_path.write_text(
        "video_id,title,description,tags\n"
        "E_oKv4gPBiw,Sardinia 4K,,drone|beach\n"
        "yYFBS8eyUqw,,New Desc,\n",
        encoding="utf-8",
    )
    items = load_batch_updates(csv_path)
    assert items[0] == BatchUpdateItem("E_oKv4gPBiw", title="Sardinia 4K", tags=("drone", "beach"))
    assert items[1] == BatchUpdateItem("yYFBS8eyUqw", description="New Desc")

    bad_path = tmp_path / "bad.txt"
    bad_path.write_text("nope", encoding="utf-8")
    with pytest.raises(ValidationError, match="Unsupported"):
        load_batch_updates(bad_path)


def test_apply_batch_updates_dry_run_and_execute_with_backup(tmp_path: Path) -> None:
    updates = [
        BatchUpdateItem("E_oKv4gPBiw", title="Sardinia From Above"),
        BatchUpdateItem("yYFBS8eyUqw", title="Same Title"),
        BatchUpdateItem("PrQNF3YYAAU", title="Higher & Faster"),
    ]
    client = _FakeClient(fail_id="PrQNF3YYAAU")

    dry = apply_batch_updates(updates, client, execute=False, backup_dir=tmp_path)
    assert (dry.total, dry.updated, dry.skipped, dry.failed) == (3, 0, 3, 0)
    assert client.events == []
    assert list(tmp_path.glob("*_batch_update.json")) == []

    live = apply_batch_updates(updates, client, execute=True, backup_dir=tmp_path)
    assert (live.total, live.updated, live.skipped, live.failed) == (3, 1, 1, 1)
    assert client.events == [("update", "E_oKv4gPBiw"), ("update", "PrQNF3YYAAU")]
    backups = list(tmp_path.glob("*_batch_update.json"))
    assert len(backups) == 1
    saved = json.loads(backups[0].read_text(encoding="utf-8"))
    assert saved["count"] == 2
    assert [entry["video_id"] for entry in saved["items"]] == ["E_oKv4gPBiw", "PrQNF3YYAAU"]
