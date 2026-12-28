"""Unit tests for DocSentinel core logic (no QwenPaw host required)."""

from __future__ import annotations

import asyncio
import hashlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import core as ds


class MemoryStorage:
    def __init__(self, initial=None):
        self.data = dict(initial or {})

    async def aread_json(self, name, default=None):
        if name not in self.data:
            return default
        # Mimic JSON round-trip isolation.
        import copy

        return copy.deepcopy(self.data[name])

    async def awrite_json(self, name, value):
        import copy

        self.data[name] = copy.deepcopy(value)


def run(coro):
    return asyncio.run(coro)


def test_save_and_list_versions():
    async def scenario():
        storage = MemoryStorage()
        lock = asyncio.Lock()
        first = await ds.save_snapshot(
            storage, lock, "plan.md", "# Plan\r\n- item", "baseline"
        )
        second = await ds.save_snapshot(
            storage, lock, "plan.md", "# Plan\n- item\n- more", "next"
        )

        assert first["snapshot"]["number"] == 1
        assert first["snapshot"]["lines"] == 2
        assert first["snapshot"]["created_at"].endswith("Z")
        assert len(first["snapshot"]["sha256"]) == 64
        assert second["snapshot"]["number"] == 2
        assert second["snapshot_count"] == 2
        expected_hash = hashlib.sha256(b"# Plan\n- item").hexdigest()
        assert first["snapshot"]["sha256"] == expected_hash

        library = await ds.list_snapshots(storage)
        assert library["total_documents"] == 1
        row = library["documents"][0]
        assert row["document"] == "plan.md"
        assert row["latest_version"] == "v2"
        assert row["snapshot_count"] == 2
        assert row["latest_note"] == "next"

        detail = await ds.list_snapshots(storage, document="plan.md", limit=1)
        assert detail["total_snapshots"] == 2
        assert detail["latest_version"] == "v2"
        assert [snap["version"] for snap in detail["snapshots"]] == ["v2"]
        assert (
            detail["snapshots"][0]["sha256_short"] == second["snapshot"]["sha256"][:8]
        )

    run(scenario())


def test_document_names_are_normalized_and_validated():
    async def scenario():
        storage = MemoryStorage()
        lock = asyncio.Lock()
        await ds.save_snapshot(storage, lock, "  notes.md  ", "one")
        result = await ds.list_snapshots(storage, document="notes.md")
        assert result["document"] == "notes.md"
        with pytest.raises(ds.DocSentinelError):
            await ds.save_snapshot(storage, lock, "   ", "x")
        with pytest.raises(ds.DocSentinelError):
            await ds.save_snapshot(storage, lock, "bad\nname", "x")
        with pytest.raises(ds.DocSentinelError):
            await ds.save_snapshot(storage, lock, "x" * 121, "x")

    run(scenario())


def test_version_aliases_and_errors():
    async def scenario():
        storage = MemoryStorage()
        lock = asyncio.Lock()
        await ds.save_snapshot(storage, lock, "doc", "first")
        library = await ds.load_library(storage)
        doc = library["documents"]["doc"]
        with pytest.raises(ds.DocSentinelError, match="at least two snapshots"):
            ds.resolve_version(doc, "previous", "previous")

        await ds.save_snapshot(storage, lock, "doc", "second")
        await ds.save_snapshot(storage, lock, "doc", "third")
        doc = (await ds.load_library(storage))["documents"]["doc"]
        assert ds.resolve_version(doc, None, "latest")["number"] == 3
        assert ds.resolve_version(doc, "previous", "latest")["number"] == 2
        assert ds.resolve_version(doc, "oldest", "latest")["number"] == 1
        assert ds.resolve_version(doc, "v2", "latest")["number"] == 2
        assert ds.resolve_version(doc, "1", "latest")["number"] == 1
        with pytest.raises(ds.DocSentinelError, match="available versions"):
            ds.resolve_version(doc, "v9", "latest")
        with pytest.raises(ds.DocSentinelError):
            ds.resolve_version(doc, "middle", "latest")
        with pytest.raises(ds.DocSentinelError):
            await ds.list_snapshots(storage, document="missing")

    run(scenario())


def test_diff_previous_to_latest():
    async def scenario():
        storage = MemoryStorage()
        lock = asyncio.Lock()
        await ds.save_snapshot(
            storage, lock, "plan.md", "# Plan\n- [ ] ship\nTODO: test"
        )
        await ds.save_snapshot(
            storage,
            lock,
            "plan.md",
            "# Plan\n- [x] ship\n- [ ] docs\nTODO: test\nFIXME: bug",
        )
        result = await ds.diff_document(storage, "plan.md")
        assert result["status"] == "changed"
        assert result["from_version"] == "v1"
        assert result["to_label"] == "v2"
        assert result["added_lines"] == 3
        assert result["removed_lines"] == 1
        assert 0 < result["similarity"] < 1
        assert result["old_lines"] == 3 and result["new_lines"] == 5
        assert "--- v1" in result["diff"] and "+++ v2" in result["diff"]
        assert "- [x] ship" in result["diff"]
        assert "FIXME: bug" in result["diff"]
        text = ds.format_diff_result(result)
        assert "**Changed lines**: +3 / -1" in text
        assert "```diff" in text

    run(scenario())


def test_diff_with_current_text_and_statuses():
    async def scenario():
        storage = MemoryStorage()
        lock = asyncio.Lock()
        await ds.save_snapshot(storage, lock, "doc", "line one\nline two\n")
        current = "line one\nline two\n"
        same = await ds.diff_document(storage, "doc", current_text=current)
        assert same["status"] == "identical"
        assert same["added_lines"] == 0
        assert same["removed_lines"] == 0
        assert "identical" in ds.format_diff_result(same).lower()

        changed = await ds.diff_document(
            storage, "doc", current_text="line one\nline two changed", context_lines=0
        )
        assert changed["status"] == "changed"
        assert changed["to_label"] == "current draft"
        assert changed["to_version"] is None
        assert changed["added_lines"] == 1 and changed["removed_lines"] == 1

        newline_only = await ds.diff_document(
            storage, "doc", current_text="line one\nline two"
        )
        assert newline_only["status"] == "newline_only"
        assert "newline" in ds.format_diff_result(newline_only).lower()

        with pytest.raises(ds.DocSentinelError):
            await ds.diff_document(storage, "doc", context_lines=11)
        with pytest.raises(ds.DocSentinelError):
            await ds.diff_document(storage, "doc", max_chars=10)

    run(scenario())


def test_diff_truncates_long_output():
    async def scenario():
        storage = MemoryStorage()
        lock = asyncio.Lock()
        old = "\n".join(f"old line {i}" for i in range(200))
        new = "\n".join(f"new line {i}" for i in range(200))
        await ds.save_snapshot(storage, lock, "big.txt", old)
        await ds.save_snapshot(storage, lock, "big.txt", new)
        result = await ds.diff_document(storage, "big.txt", max_chars=500)
        assert result["truncated"] is True
        assert len(result["diff"]) <= 500 + 60
        assert "truncated" in result["diff"]

    run(scenario())


def test_scan_checkboxes_keywords_sections_and_fences():
    text = """# Project

## Release
- [ ] ship firmware
- [x] tag release
TODO: update changelog
FIXME: flaky test

## Risks
风险: vendor delay 阻塞: waiting
待确认 owner

```md
- [ ] ignored checkbox
TODO: ignored in code
```
"""
    result = ds.scan_actions_text(text)
    assert result["open_checkboxes"] == 1
    assert result["completed_checkboxes"] == 1
    assert result["keyword_findings"] == 4
    items = result["items"]
    assert [item["line"] for item in items] == [4, 6, 7, 10, 11]
    assert items[0]["section"] == "Release"
    assert items[1]["markers"] == ["TODO"]
    assert items[2]["markers"] == ["FIXME"]
    risk = items[3]
    assert risk["section"] == "Risks"
    assert risk["category"] == "risk"
    assert risk["markers"] == ["风险", "阻塞"]
    assert items[4]["markers"] == ["待确认"]
    assert all("ignored" not in item["text"] for item in items)
    formatted = ds.format_scan_result(
        {
            **result,
            "document": None,
            "version": None,
            "source": "test content",
            "include_completed": False,
        }
    )
    assert "**Open checkboxes**: 1" in formatted
    assert "**Completed checkboxes**: 1" in formatted
    assert "### Keyword findings (4)" in formatted
    assert "Completed checkboxes (" not in formatted

    with_done = ds.scan_actions_text(text, include_completed=True)
    assert any(item["state"] == "completed" for item in with_done["items"])


def test_scan_extracts_owner_and_deadline_hints():
    text = (
        "# Tasks\n"
        "- [ ] 完成接口联调 @李四 截止: 2027-01-05\n"
        "TODO: 补充回滚 负责人: 王五 deadline: 2027-01-04\n"
        "- [ ] 会议准备 2027年1月6日\n"
        "风险: 供应商延迟 due: 下周三\n"
    )
    result = ds.scan_actions_text(text)
    items = result["items"]
    assert items[0]["owner"] == "李四"
    assert items[0]["deadline"] == "2027-01-05"
    assert items[1]["owner"] == "王五"
    assert items[1]["deadline"] == "2027-01-04"
    assert items[2]["owner"] is None
    assert items[2]["deadline"] == "2027年1月6日"
    assert items[3]["owner"] is None
    assert items[3]["deadline"] == "下周三"
    assert result["owners_found"] == 2
    assert result["deadlines_found"] == 4

    formatted = ds.format_scan_result(
        {
            **result,
            "document": None,
            "version": None,
            "source": "test content",
            "include_completed": False,
        }
    )
    assert "owner: 李四; due: 2027-01-05" in formatted
    assert "**Owners / deadlines found**: 2 / 4" in formatted


def test_scan_document_and_validation_errors():
    async def scenario():
        storage = MemoryStorage()
        lock = asyncio.Lock()
        await ds.save_snapshot(
            storage, lock, "notes.md", "# Plan\n- [ ] one\nTODO two\n- [x] done"
        )
        result = await ds.scan_document_actions(storage, document="notes.md")
        assert result["version"] == "v1"
        assert result["open_checkboxes"] == 1
        assert result["completed_checkboxes"] == 1
        assert result["keyword_findings"] == 1
        assert result["items"][0]["line"] == 2
        with pytest.raises(ds.DocSentinelError, match="not both"):
            await ds.scan_document_actions(storage, document="notes.md", content="x")
        with pytest.raises(
            ds.DocSentinelError, match="provide a document name or content"
        ):
            await ds.scan_document_actions(storage)
        with pytest.raises(ds.DocSentinelError, match="no snapshots"):
            await ds.scan_document_actions(storage, document="missing")

    run(scenario())


def test_concurrent_saves_are_serialized():
    async def scenario():
        storage = MemoryStorage()
        lock = asyncio.Lock()

        async def save(i):
            return await ds.save_snapshot(
                storage, lock, "concurrent.md", f"version {i}"
            )

        results = await asyncio.gather(*(save(i) for i in range(10)))
        numbers = sorted(item["snapshot"]["number"] for item in results)
        assert numbers == list(range(1, 11))
        detail = await ds.list_snapshots(storage, document="concurrent.md", limit=100)
        assert detail["total_snapshots"] == 10

    run(scenario())


def test_corrupt_library_is_rejected_without_overwrite():
    async def scenario():
        bad = {"library.json": {"version": 999, "documents": []}}
        storage = MemoryStorage(bad)
        with pytest.raises(ds.DocSentinelError, match="corrupt"):
            await ds.load_library(storage)
        with pytest.raises(ds.DocSentinelError, match="corrupt"):
            await ds.save_snapshot(storage, asyncio.Lock(), "doc", "content")
        assert storage.data["library.json"] == bad["library.json"]

    run(scenario())
