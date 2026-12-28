#!/usr/bin/env python3
"""Reproduce the three DocSentinel showcase cases on a real PluginTestHost."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

from qwenpaw.plugins.testing import PluginTestHost

PLUGIN_DIR = Path(__file__).resolve().parents[1]
TOOL_POLICY = {
    "doc_snapshot_save": "allow",
    "doc_snapshot_list": "allow",
    "doc_snapshot_diff": "allow",
    "doc_scan_actions": "allow",
}

V1 = """# 项目周会纪要

## 发布计划
- [ ] 完成接口联调
- [x] 确认发布窗口
TODO: 补充回滚步骤
"""

V2 = """# 项目周会纪要

## 发布计划
- [x] 完成接口联调 @李四
- [x] 确认发布窗口
- [ ] 补充回滚步骤 负责人: 王五 截止: 2027-01-04
TODO: 补充回滚步骤 @王五 截止: 2027-01-04
待确认: 灰度范围 @张敏
"""

DRAFT = """# 项目周会纪要

## 发布计划
- [x] 完成接口联调 @李四
- [x] 确认发布窗口
- [ ] 补充回滚步骤 负责人: 王五 截止: 2027-01-04
TODO: 补充回滚步骤 @王五 截止: 2027-01-04
待确认: 灰度范围 @张敏
风险: 供应商交付可能延迟 负责人: 赵六 截止: 2027-01-08
下一步: 与供应商确认交付时间 @赵六
"""


async def main() -> None:
    with tempfile.TemporaryDirectory(prefix="docsentinel-cases-") as tmp:
        async with PluginTestHost(Path(tmp) / "host", tool_policy=TOOL_POLICY) as host:
            await host.load(PLUGIN_DIR)

            print("=" * 72)
            print("CASE 1 — Versioned snapshots and history discovery")
            print("=" * 72)
            first = await host.call_tool(
                "doc_snapshot_save",
                {"document": "项目周会纪要.md", "content": V1, "note": "会前初稿"},
            )
            second = await host.call_tool(
                "doc_snapshot_save",
                {"document": "项目周会纪要.md", "content": V2, "note": "会后更新"},
            )
            assert first.metadata["version"] == 1
            assert second.metadata["version"] == 2
            print(first.content[0].text)
            print()
            print(second.content[0].text)
            print()
            library = await host.call_tool("doc_snapshot_list", {})
            print(library.content[0].text)
            print()
            history = await host.call_tool(
                "doc_snapshot_list", {"document": "项目周会纪要.md"}
            )
            print(history.content[0].text)

            print()
            print("=" * 72)
            print("CASE 2 — Review an unsaved draft against the latest snapshot")
            print("=" * 72)
            diff = await host.call_tool(
                "doc_snapshot_diff",
                {
                    "document": "项目周会纪要.md",
                    "current_text": DRAFT,
                    "context_lines": 2,
                },
            )
            assert diff.metadata["from_version"] == "v2"
            assert diff.metadata["to_label"] == "current draft"
            assert diff.metadata["added_lines"] == 2
            assert diff.metadata["removed_lines"] == 0
            print(diff.content[0].text)

            print()
            print("=" * 72)
            print("CASE 3 — Scan checkboxes, TODO markers, sections, and risks")
            print("=" * 72)
            scan = await host.call_tool(
                "doc_scan_actions",
                {"document": "项目周会纪要.md", "include_completed": True},
            )
            assert scan.metadata["open_checkboxes"] == 1
            assert scan.metadata["completed_checkboxes"] == 2
            assert scan.metadata["keyword_findings"] == 2
            assert scan.metadata["owners_found"] == 4
            assert scan.metadata["deadlines_found"] == 2
            print(scan.content[0].text)


if __name__ == "__main__":
    asyncio.run(main())
