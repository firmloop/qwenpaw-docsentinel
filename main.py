"""DocSentinel QwenPaw plugin entry point."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

from qwenpaw.plugins import PluginContext
from qwenpaw.plugins.messages import ContentBlock
from qwenpaw.plugins.tools import ToolContext, ToolResult, ToolSpec

from .core import (
    DEFAULT_DIFF_CHARS,
    MAX_DIFF_CHARS,
    MIN_DIFF_CHARS,
    DocSentinelError,
    diff_document,
    format_diff_result,
    format_list_result,
    format_save_result,
    format_scan_result,
    list_snapshots,
    save_snapshot,
    scan_document_actions,
)


def _result(
    text: str,
    *,
    metadata: dict[str, Any] | None = None,
    is_error: bool = False,
) -> ToolResult:
    return ToolResult(
        (ContentBlock(text=text),),
        is_error=is_error,
        metadata=metadata or {},
    )


def _error(message: str) -> ToolResult:
    return _result(f"DocSentinel error: {message}", is_error=True)


class Plugin:
    def __init__(self) -> None:
        # One lock per workspace serializes read-modify-write of library.json.
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def save_snapshot_tool(
        self, call: ToolContext, arguments: dict[str, Any]
    ) -> ToolResult:
        try:
            result = await save_snapshot(
                call.storage,
                self._locks[call.workspace_id],
                arguments.get("document"),
                arguments.get("content"),
                arguments.get("note", ""),
            )
        except DocSentinelError as exc:
            return _error(str(exc))
        snapshot = result["snapshot"]
        call.logger.info(
            "DocSentinel snapshot saved",
            fields={
                "document": result["document"],
                "version": snapshot["number"],
                "lines": snapshot["lines"],
            },
        )
        return _result(
            format_save_result(result),
            metadata={
                "document": result["document"],
                "version": snapshot["number"],
                "created_at": snapshot["created_at"],
                "sha256": snapshot["sha256"],
                "lines": snapshot["lines"],
                "characters": snapshot["characters"],
                "snapshot_count": result["snapshot_count"],
            },
        )

    async def list_snapshots_tool(
        self, call: ToolContext, arguments: dict[str, Any]
    ) -> ToolResult:
        try:
            result = await list_snapshots(
                call.storage,
                document=arguments.get("document"),
                limit=arguments.get("limit", 20),
            )
        except DocSentinelError as exc:
            return _error(str(exc))
        return _result(format_list_result(result), metadata=result)

    async def diff_document_tool(
        self, call: ToolContext, arguments: dict[str, Any]
    ) -> ToolResult:
        try:
            result = await diff_document(
                call.storage,
                arguments.get("document"),
                from_version=arguments.get("from_version"),
                to_version=arguments.get("to_version"),
                current_text=arguments.get("current_text"),
                context_lines=arguments.get("context_lines", 3),
                max_chars=arguments.get("max_chars", DEFAULT_DIFF_CHARS),
            )
        except DocSentinelError as exc:
            return _error(str(exc))
        metadata = {key: value for key, value in result.items() if key != "diff"}
        return _result(format_diff_result(result), metadata=metadata)

    async def scan_actions_tool(
        self, call: ToolContext, arguments: dict[str, Any]
    ) -> ToolResult:
        try:
            result = await scan_document_actions(
                call.storage,
                document=arguments.get("document"),
                content=arguments.get("content"),
                include_completed=arguments.get("include_completed", False),
            )
        except DocSentinelError as exc:
            return _error(str(exc))
        metadata = {
            "document": result.get("document"),
            "version": result.get("version"),
            "source": result["source"],
            "open_checkboxes": result["open_checkboxes"],
            "completed_checkboxes": result["completed_checkboxes"],
            "keyword_findings": result["keyword_findings"],
            "owners_found": result["owners_found"],
            "deadlines_found": result["deadlines_found"],
            "items": result["items"],
            "truncated": result["truncated"],
        }
        return _result(format_scan_result(result), metadata=metadata)

    def register(self, context: PluginContext) -> None:
        context.register_tool(
            ToolSpec(
                name="doc_snapshot_save",
                description=(
                    "Save a named text/Markdown snapshot into this workspace's "
                    "DocSentinel library and return its version (v1, v2, ...), "
                    "SHA-256, size, and timestamp. Use before editing important "
                    "documents, then compare with doc_snapshot_diff."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "document": {
                            "type": "string",
                            "description": "Document name, for example 'release-plan.md' or '会议纪要'.",
                        },
                        "content": {
                            "type": "string",
                            "description": "Full text of the snapshot to store (max 200,000 characters).",
                        },
                        "note": {
                            "type": "string",
                            "description": "Optional short note describing this version (max 300 characters).",
                        },
                    },
                    "required": ["document", "content"],
                    "additionalProperties": False,
                },
                handler=self.save_snapshot_tool,
                enabled=True,
                tool_type="internal",
                icon="📌",
            )
        )
        context.register_tool(
            ToolSpec(
                name="doc_snapshot_list",
                description=(
                    "List saved DocSentinel documents, or list the version history "
                    "of one document. Use it to discover document names and version "
                    "numbers before diffing or restoring context."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "document": {
                            "type": "string",
                            "description": "Optional document name. Omit to list all documents.",
                        },
                        "limit": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 100,
                            "default": 20,
                            "description": "Maximum rows to show (default 20).",
                        },
                    },
                    "additionalProperties": False,
                },
                handler=self.list_snapshots_tool,
                enabled=True,
                tool_type="internal",
                icon="📚",
            )
        )
        context.register_tool(
            ToolSpec(
                name="doc_snapshot_diff",
                description=(
                    "Compare two saved document snapshots, or compare a saved "
                    "snapshot with unsaved current_text, and return stats plus a "
                    "unified diff. With no version arguments, compares the previous "
                    "snapshot to the latest. Supports version aliases: latest, "
                    "previous, oldest, or vN."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "document": {
                            "type": "string",
                            "description": "Document name.",
                        },
                        "from_version": {
                            "type": "string",
                            "description": (
                                "Old side: latest, previous, oldest, or vN. "
                                "Defaults to latest when current_text is given; "
                                "otherwise defaults to previous."
                            ),
                        },
                        "to_version": {
                            "type": "string",
                            "description": (
                                "New side: latest, previous, oldest, or vN. "
                                "Defaults to latest; ignored when current_text is given."
                            ),
                        },
                        "current_text": {
                            "type": "string",
                            "description": "Unsaved draft to compare against from_version.",
                        },
                        "context_lines": {
                            "type": "integer",
                            "minimum": 0,
                            "maximum": 10,
                            "default": 3,
                            "description": "Unified diff context lines (default 3).",
                        },
                        "max_chars": {
                            "type": "integer",
                            "minimum": MIN_DIFF_CHARS,
                            "maximum": MAX_DIFF_CHARS,
                            "default": DEFAULT_DIFF_CHARS,
                            "description": "Cap on returned diff characters (default 12000).",
                        },
                    },
                    "required": ["document"],
                    "additionalProperties": False,
                },
                handler=self.diff_document_tool,
                enabled=True,
                tool_type="internal",
                icon="🔍",
            )
        )
        context.register_tool(
            ToolSpec(
                name="doc_scan_actions",
                description=(
                    "Scan a saved document's latest snapshot or supplied content "
                    "for open/completed Markdown checkboxes and TODO/FIXME/HACK/TBD/"
                    "待办/待确认/待定/下一步/风险/阻塞 markers, with line numbers, "
                    "nearest headings, and explicit owner/deadline hints (@name, "
                    "负责人:, owner:, 截止:, deadline:, dates). Fenced code blocks "
                    "are ignored."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "document": {
                            "type": "string",
                            "description": "Scan the latest snapshot of this document.",
                        },
                        "content": {
                            "type": "string",
                            "description": "Scan this text directly instead of a saved document.",
                        },
                        "include_completed": {
                            "type": "boolean",
                            "default": False,
                            "description": "Also list completed [x] checkbox items.",
                        },
                    },
                    "additionalProperties": False,
                },
                handler=self.scan_actions_tool,
                enabled=True,
                tool_type="internal",
                icon="✅",
            )
        )


plugin = Plugin()
