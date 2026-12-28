"""Integration tests for DocSentinel through the real QwenPaw PluginTestHost."""

from __future__ import annotations

import asyncio
from pathlib import Path

from qwenpaw.plugins.testing import PluginTestHost

ROOT = Path(__file__).resolve().parents[1]
TOOL_POLICY = {
    "doc_snapshot_save": "allow",
    "doc_snapshot_list": "allow",
    "doc_snapshot_diff": "allow",
    "doc_scan_actions": "allow",
}


def run(coro):
    return asyncio.run(coro)


def test_plugin_loads_registers_reloads_and_unloads(tmp_path):
    async def scenario():
        async with PluginTestHost(tmp_path / "host", tool_policy=TOOL_POLICY) as host:
            ctx = await host.load(ROOT)
            assert ctx.plugin_id == "docsentinel"
            tools = set(await host.available_tools())
            assert {
                "doc_snapshot_save",
                "doc_snapshot_list",
                "doc_snapshot_diff",
                "doc_scan_actions",
            }.issubset(tools)

            reload_result = await host.reload(ctx.plugin_id)
            assert reload_result.ok
            unload_result = await host.unload(ctx.plugin_id)
            assert unload_result.clean
            assert unload_result.quiescent

    run(scenario())


def test_end_to_end_save_list_diff_scan(tmp_path):
    async def scenario():
        async with PluginTestHost(tmp_path / "host", tool_policy=TOOL_POLICY) as host:
            ctx = await host.load(ROOT)
            try:
                saved = await host.call_tool(
                    "doc_snapshot_save",
                    {
                        "document": "release-plan.md",
                        "content": "# Release plan\n- [ ] build package\nTODO: confirm version",
                        "note": "draft",
                    },
                )
                assert saved.is_error is False
                assert "Snapshot saved: v1" in saved.content[0].text
                assert saved.metadata["document"] == "release-plan.md"
                assert saved.metadata["version"] == 1
                assert saved.metadata["lines"] == 3
                assert len(saved.metadata["sha256"]) == 64

                saved2 = await host.call_tool(
                    "doc_snapshot_save",
                    {
                        "document": "release-plan.md",
                        "content": "# Release plan\n- [x] build package\n- [ ] publish notes\nTODO: confirm version\nFIXME: check checksum",
                        "note": "review update",
                    },
                )
                assert saved2.metadata["version"] == 2

                listing = await host.call_tool("doc_snapshot_list", {})
                assert "release-plan.md" in listing.content[0].text
                assert listing.metadata["total_documents"] == 1

                detail = await host.call_tool(
                    "doc_snapshot_list", {"document": "release-plan.md", "limit": 10}
                )
                assert "| v2 |" in detail.content[0].text
                assert "| v1 |" in detail.content[0].text
                assert detail.metadata["latest_version"] == "v2"

                diff = await host.call_tool(
                    "doc_snapshot_diff", {"document": "release-plan.md"}
                )
                assert "v1 → v2" in diff.content[0].text
                assert "**Changed lines**: +3 / -1" in diff.content[0].text
                assert "FIXME: check checksum" in diff.content[0].text
                assert diff.metadata["added_lines"] == 3
                assert diff.metadata["removed_lines"] == 1
                assert "diff" not in diff.metadata

                draft_diff = await host.call_tool(
                    "doc_snapshot_diff",
                    {
                        "document": "release-plan.md",
                        "current_text": "# Release plan\n- [x] build package\n- [x] publish notes",
                    },
                )
                assert "current draft" in draft_diff.content[0].text
                assert "current draft" == draft_diff.metadata["to_label"]

                scan = await host.call_tool(
                    "doc_scan_actions", {"document": "release-plan.md"}
                )
                assert "**Open checkboxes**: 1" in scan.content[0].text
                assert "**Completed checkboxes**: 1" in scan.content[0].text
                assert "**Keyword findings**: 2" in scan.content[0].text
                assert "[section: Release plan]" in scan.content[0].text
                assert "FIXME" in scan.content[0].text
                assert scan.metadata["open_checkboxes"] == 1
                assert scan.metadata["keyword_findings"] == 2

                missing = await host.call_tool(
                    "doc_snapshot_list", {"document": "missing.md"}
                )
                assert missing.is_error is True
                assert "DocSentinel error" in missing.content[0].text
            finally:
                unload_result = await host.unload(ctx.plugin_id)
                assert unload_result.clean and unload_result.quiescent

    run(scenario())


def test_workspace_isolation_and_cold_restart_persistence(tmp_path):
    async def scenario():
        root = tmp_path / "host"
        workspace_dirs = {"alpha": "shared-alpha", "beta": "shared-beta"}
        async with PluginTestHost(
            root, workspace_dirs=workspace_dirs, tool_policy=TOOL_POLICY
        ) as host:
            await host.load(ROOT)
            await host.call_tool(
                "doc_snapshot_save",
                {"document": "private.md", "content": "alpha only"},
                workspace_id="alpha",
            )
            beta_list = await host.call_tool(
                "doc_snapshot_list", {}, workspace_id="beta"
            )
            assert "No saved documents yet" in beta_list.content[0].text
            alpha_list = await host.call_tool(
                "doc_snapshot_list", {}, workspace_id="alpha"
            )
            assert "private.md" in alpha_list.content[0].text

        # Re-open the same isolated host root: persistent data must survive.
        async with PluginTestHost(
            root, workspace_dirs=workspace_dirs, tool_policy=TOOL_POLICY
        ) as host:
            await host.load(ROOT)
            alpha_list = await host.call_tool(
                "doc_snapshot_list", {}, workspace_id="alpha"
            )
            assert "private.md" in alpha_list.content[0].text
            beta_list = await host.call_tool(
                "doc_snapshot_list", {}, workspace_id="beta"
            )
            assert "No saved documents yet" in beta_list.content[0].text

    run(scenario())


def test_scan_inline_content_and_include_completed(tmp_path):
    async def scenario():
        async with PluginTestHost(tmp_path / "host", tool_policy=TOOL_POLICY) as host:
            await host.load(ROOT)
            text = "# Tasks\n- [ ] open\ntext\n- [x] done\n风险: demo"
            scan = await host.call_tool(
                "doc_scan_actions", {"content": text, "include_completed": True}
            )
            assert "**Open checkboxes**: 1" in scan.content[0].text
            assert "**Completed checkboxes**: 1" in scan.content[0].text
            assert "### Completed checkboxes (1)" in scan.content[0].text
            assert "[x]" in scan.content[0].text
            assert "风险" in scan.content[0].text
            assert scan.metadata["document"] is None
            assert scan.metadata["source"] == "provided content"

    run(scenario())
