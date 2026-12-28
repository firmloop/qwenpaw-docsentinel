"""Pure core logic for the DocSentinel QwenPaw plugin.

The module has no dependency on QwenPaw internals. It receives an async storage
object (``aread_json`` / ``awrite_json``) so the same code can run inside a real
workspace or under ``PluginTestHost``.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from datetime import UTC, datetime
from typing import Any, Protocol

LIBRARY_KEY = "library.json"
LIBRARY_VERSION = 1
MAX_DOCUMENT_NAME = 120
MAX_CONTENT_CHARS = 200_000
MAX_NOTE_CHARS = 300
MAX_SCAN_ITEMS = 200
DEFAULT_DIFF_CHARS = 12_000
MIN_DIFF_CHARS = 500
MAX_DIFF_CHARS = 80_000

_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_CHECKBOX_RE = re.compile(r"^\s*[-*+]\s+\[([ xX])\]\s+(.*\S)\s*$")
_EN_KEYWORD_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_])(TODO|FIXME|XXX|HACK|TBD)(?![A-Za-z0-9_])"
)
_ZH_KEYWORD_RE = re.compile(r"(待办|待确认|待定|下一步|风险|阻塞)")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_OWNER_AT_RE = re.compile(r"(?<![\w@])@([\w.\-]+)")
_OWNER_LABEL_RE = re.compile(r"(?i)(?:owner|负责人|责任人)\s*[:：]\s*([^\s,，;；|]+)")
_DEADLINE_LABEL_RE = re.compile(
    r"(?i)(?:deadline|due|截止(?:日期|时间)?)\s*[:：]\s*([^\s,，;；|]+)"
)
_DEADLINE_DATE_RE = re.compile(
    r"(?<!\d)(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{4}年\d{1,2}月\d{1,2}日|\d{1,2}月\d{1,2}日)(?!\d)"
)

_RISK_MARKERS = {"HACK", "风险", "阻塞"}


class AsyncStorage(Protocol):
    async def aread_json(self, name: str, default: Any = None) -> Any: ...

    async def awrite_json(self, name: str, value: Any) -> None: ...


class DocSentinelError(ValueError):
    """A user-correctable error that should be returned as a tool error."""


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def normalize_content(text: str) -> str:
    """Canonicalize line endings without changing meaningful whitespace."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def validate_document_name(value: Any) -> str:
    if not isinstance(value, str):
        raise DocSentinelError("document must be a string")
    name = value.strip()
    if not name:
        raise DocSentinelError("document name must not be empty")
    if len(name) > MAX_DOCUMENT_NAME:
        raise DocSentinelError(
            f"document name must be at most {MAX_DOCUMENT_NAME} characters"
        )
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise DocSentinelError("document name must not contain control characters")
    return name


def validate_content(value: Any, field_name: str = "content") -> str:
    if not isinstance(value, str):
        raise DocSentinelError(f"{field_name} must be a string")
    if len(value) > MAX_CONTENT_CHARS:
        raise DocSentinelError(
            f"{field_name} must be at most {MAX_CONTENT_CHARS} characters"
        )
    return normalize_content(value)


def validate_note(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise DocSentinelError("note must be a string")
    note = value.strip()
    if len(note) > MAX_NOTE_CHARS:
        raise DocSentinelError(f"note must be at most {MAX_NOTE_CHARS} characters")
    return note


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def count_lines(text: str) -> int:
    return len(text.splitlines())


def empty_library() -> dict[str, Any]:
    return {"version": LIBRARY_VERSION, "documents": {}}


async def load_library(storage: AsyncStorage) -> dict[str, Any]:
    raw = await storage.aread_json(LIBRARY_KEY, None)
    if raw is None:
        return empty_library()
    if (
        not isinstance(raw, dict)
        or raw.get("version") != LIBRARY_VERSION
        or not isinstance(raw.get("documents"), dict)
    ):
        raise DocSentinelError(
            "snapshot library is unreadable or corrupt; refusing to overwrite it"
        )
    for name, doc in raw["documents"].items():
        if (
            not isinstance(name, str)
            or not isinstance(doc, dict)
            or not isinstance(doc.get("snapshots"), list)
        ):
            raise DocSentinelError(
                "snapshot library contains an invalid document record"
            )
    return raw


async def save_snapshot(
    storage: AsyncStorage,
    lock: Any,
    document: Any,
    content: Any,
    note: Any = "",
) -> dict[str, Any]:
    name = validate_document_name(document)
    text = validate_content(content)
    note_text = validate_note(note)
    created_at = utc_now()
    snapshot = {
        "number": 0,
        "created_at": created_at,
        "note": note_text,
        "sha256": sha256_text(text),
        "characters": len(text),
        "lines": count_lines(text),
        "content": text,
    }
    async with lock:
        library = await load_library(storage)
        doc = library["documents"].get(name)
        if doc is None:
            doc = {
                "name": name,
                "created_at": created_at,
                "updated_at": created_at,
                "snapshots": [],
            }
            library["documents"][name] = doc
        snapshots = doc["snapshots"]
        next_number = (
            max((int(item.get("number", 0)) for item in snapshots), default=0) + 1
        )
        snapshot["number"] = next_number
        snapshots.append(snapshot)
        doc["updated_at"] = created_at
        await storage.awrite_json(LIBRARY_KEY, library)
    return {
        "document": name,
        "snapshot": {key: snapshot[key] for key in snapshot if key != "content"},
        "snapshot_count": len(snapshots),
    }


def _find_document(library: dict[str, Any], name: str) -> dict[str, Any]:
    doc = library["documents"].get(name)
    if doc is None:
        raise DocSentinelError(
            f"no snapshots found for document {name!r}; save a snapshot first"
        )
    if not doc.get("snapshots"):
        raise DocSentinelError(f"document {name!r} has no snapshots")
    return doc


def resolve_version(
    doc: dict[str, Any], reference: Any, default: str
) -> dict[str, Any]:
    raw = (
        default
        if reference is None or str(reference).strip() == ""
        else str(reference).strip()
    )
    lowered = raw.lower()
    snapshots = doc["snapshots"]
    if lowered == "latest":
        return snapshots[-1]
    if lowered == "previous":
        if len(snapshots) < 2:
            raise DocSentinelError(
                "need at least two snapshots for 'previous'; save another snapshot or pass current_text"
            )
        return snapshots[-2]
    if lowered == "oldest":
        return snapshots[0]
    match = re.fullmatch(r"v?(\d+)", lowered)
    if not match:
        raise DocSentinelError(
            "version must be 'latest', 'previous', 'oldest', or a version such as 'v2'"
        )
    number = int(match.group(1))
    for snapshot in snapshots:
        if int(snapshot.get("number", -1)) == number:
            return snapshot
    available = ", ".join(f"v{snap['number']}" for snap in snapshots)
    raise DocSentinelError(
        f"version {raw!r} not found; available versions: {available}"
    )


async def list_snapshots(
    storage: AsyncStorage,
    document: Any = None,
    limit: int = 20,
) -> dict[str, Any]:
    if (
        not isinstance(limit, int)
        or isinstance(limit, bool)
        or limit < 1
        or limit > 100
    ):
        raise DocSentinelError("limit must be an integer between 1 and 100")
    library = await load_library(storage)
    if document is not None:
        name = validate_document_name(document)
        doc = _find_document(library, name)
        snapshots = list(reversed(doc["snapshots"]))
        selected = snapshots[:limit]
        return {
            "mode": "document",
            "document": name,
            "total_snapshots": len(snapshots),
            "latest_version": f"v{doc['snapshots'][-1]['number']}",
            "snapshots": [
                {
                    "version": f"v{item['number']}",
                    "number": item["number"],
                    "created_at": item["created_at"],
                    "note": item.get("note", ""),
                    "lines": item.get("lines", 0),
                    "characters": item.get("characters", 0),
                    "sha256": item.get("sha256", ""),
                    "sha256_short": item.get("sha256", "")[:8],
                }
                for item in selected
            ],
        }
    docs = []
    for doc in library["documents"].values():
        snapshots = doc.get("snapshots", [])
        if not snapshots:
            continue
        latest = snapshots[-1]
        docs.append(
            {
                "document": doc.get("name", ""),
                "latest_version": f"v{latest['number']}",
                "snapshot_count": len(snapshots),
                "updated_at": doc.get("updated_at", latest["created_at"]),
                "latest_note": latest.get("note", ""),
            }
        )
    docs.sort(key=lambda row: (row["updated_at"], row["document"]), reverse=True)
    return {
        "mode": "library",
        "total_documents": len(docs),
        "documents": docs[:limit],
    }


async def diff_document(
    storage: AsyncStorage,
    document: Any,
    from_version: Any = None,
    to_version: Any = None,
    current_text: Any = None,
    context_lines: int = 3,
    max_chars: int = DEFAULT_DIFF_CHARS,
) -> dict[str, Any]:
    if (
        not isinstance(context_lines, int)
        or isinstance(context_lines, bool)
        or not 0 <= context_lines <= 10
    ):
        raise DocSentinelError("context_lines must be an integer between 0 and 10")
    if (
        not isinstance(max_chars, int)
        or isinstance(max_chars, bool)
        or not MIN_DIFF_CHARS <= max_chars <= MAX_DIFF_CHARS
    ):
        raise DocSentinelError(
            f"max_chars must be an integer between {MIN_DIFF_CHARS} and {MAX_DIFF_CHARS}"
        )
    name = validate_document_name(document)
    library = await load_library(storage)
    doc = _find_document(library, name)

    if current_text is not None:
        old_snapshot = resolve_version(doc, from_version, "latest")
        new_text = validate_content(current_text, "current_text")
        new_label = "current draft"
        new_version = None
        old_label = f"v{old_snapshot['number']}"
    else:
        old_snapshot = resolve_version(doc, from_version, "previous")
        new_snapshot = resolve_version(doc, to_version, "latest")
        old_label = f"v{old_snapshot['number']}"
        new_label = f"v{new_snapshot['number']}"
        new_version = new_label
        new_text = normalize_content(new_snapshot.get("content", ""))

    old_text = normalize_content(old_snapshot.get("content", ""))
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    added = 0
    removed = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "delete"):
            removed += i2 - i1
        if tag in ("replace", "insert"):
            added += j2 - j1
    similarity = round(matcher.ratio(), 3)

    if old_text == new_text:
        status = "identical"
        diff_text = ""
    else:
        diff_lines = list(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=old_label,
                tofile=new_label,
                n=context_lines,
                lineterm="",
            )
        )
        diff_text = "\n".join(diff_lines)
        status = "changed" if diff_lines else "newline_only"

    truncated = False
    if len(diff_text) > max_chars:
        omitted = len(diff_text) - max_chars
        diff_text = diff_text[:max_chars] + f"\n... [truncated {omitted} characters]"
        truncated = True

    metadata = {
        "document": name,
        "from_version": old_label,
        "to_version": new_version,
        "to_label": new_label,
        "status": status,
        "added_lines": added,
        "removed_lines": removed,
        "similarity": similarity,
        "old_lines": len(old_lines),
        "new_lines": len(new_lines),
        "old_characters": len(old_text),
        "new_characters": len(new_text),
        "truncated": truncated,
        "diff": diff_text,
    }
    return metadata


def _fence_for(text: str) -> str:
    longest = 0
    for match in re.finditer(r"`+", text):
        longest = max(longest, len(match.group(0)))
    return "`" * max(3, longest + 1)


def _md_cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def format_save_result(result: dict[str, Any]) -> str:
    snap = result["snapshot"]
    lines = [
        f"## Snapshot saved: v{snap['number']}",
        "",
        f"- **Document**: {result['document']}",
        f"- **Created (UTC)**: {snap['created_at']}",
        f"- **Size**: {snap['lines']} lines · {snap['characters']} characters",
        f"- **SHA-256**: `{snap['sha256']}`",
    ]
    if snap.get("note"):
        lines.append(f"- **Note**: {snap['note']}")
    lines.append(f"- **Total snapshots**: {result['snapshot_count']}")
    return "\n".join(lines)


def format_list_result(result: dict[str, Any]) -> str:
    if result["mode"] == "document":
        lines = [
            f"## {result['document']} — snapshots",
            "",
            f"- **Latest**: {result['latest_version']}",
            f"- **Total snapshots**: {result['total_snapshots']}",
            "",
        ]
        if not result["snapshots"]:
            lines.append("No snapshots to show.")
            return "\n".join(lines)
        lines.extend(
            [
                "| Version | Created (UTC) | Lines | Chars | SHA-256 | Note |",
                "|---|---|---:|---:|---|---|",
            ]
        )
        for item in result["snapshots"]:
            lines.append(
                "| {version} | {created} | {lines} | {chars} | `{sha}` | {note} |".format(
                    version=item["version"],
                    created=item["created_at"],
                    lines=item["lines"],
                    chars=item["characters"],
                    sha=item["sha256_short"],
                    note=_md_cell(item.get("note", "")),
                )
            )
        if len(result["snapshots"]) < result["total_snapshots"]:
            lines.extend(
                [
                    "",
                    f"Showing the latest {len(result['snapshots'])} of {result['total_snapshots']} snapshots.",
                ]
            )
        return "\n".join(lines)

    if not result["documents"]:
        return "No saved documents yet. Use `doc_snapshot_save` to create the first snapshot."
    lines = [
        "## DocSentinel library",
        "",
        "| Document | Latest | Snapshots | Updated (UTC) | Latest note |",
        "|---|---|---:|---|---|",
    ]
    for item in result["documents"]:
        lines.append(
            "| {document} | {latest} | {count} | {updated} | {note} |".format(
                document=_md_cell(item["document"]),
                latest=item["latest_version"],
                count=item["snapshot_count"],
                updated=item["updated_at"],
                note=_md_cell(item.get("latest_note", "")),
            )
        )
    if len(result["documents"]) < result["total_documents"]:
        lines.extend(
            [
                "",
                f"Showing {len(result['documents'])} of {result['total_documents']} documents.",
            ]
        )
    return "\n".join(lines)


def format_diff_result(result: dict[str, Any]) -> str:
    lines = [
        f"## Diff: {result['document']} — {result['from_version']} → {result['to_label']}",
        "",
        f"- **Result**: {result['status']}",
        f"- **Changed lines**: +{result['added_lines']} / -{result['removed_lines']}",
        f"- **Similarity**: {result['similarity'] * 100:.1f}%",
        f"- **Size**: {result['old_lines']} → {result['new_lines']} lines",
    ]
    if result["status"] == "identical":
        lines.extend(["", "The two texts are identical (line endings normalized)."])
        return "\n".join(lines)
    if result["status"] == "newline_only":
        lines.extend(
            [
                "",
                "No line-level changes; only trailing newline/line-ending bytes differ.",
            ]
        )
        return "\n".join(lines)
    fence = _fence_for(result["diff"])
    lines.extend(["", f"{fence}diff", result["diff"], fence])
    if result["truncated"]:
        lines.extend(["", "_Diff was truncated; increase `max_chars` to see more._"])
    return "\n".join(lines)


def extract_owner_deadline(text: str) -> tuple[str | None, str | None]:
    """Extract explicit owner and due-date hints from a single line.

    Supported hints: ``@name``, ``owner: name``, ``负责人: name``, ``责任人: name``;
    ``deadline: ...``, ``due: ...``, ``截止: ...``, or an explicit date such as
    ``2027-01-05`` / ``2027年1月5日`` / ``1月5日``. Extraction is intentionally
    conservative and only reads markers already present in the line.
    """
    owner_match = _OWNER_LABEL_RE.search(text)
    if owner_match:
        owner = owner_match.group(1).lstrip("@")
    else:
        at_match = _OWNER_AT_RE.search(text)
        owner = at_match.group(1) if at_match else None

    deadline_match = _DEADLINE_LABEL_RE.search(text)
    if deadline_match:
        deadline = deadline_match.group(1)
    else:
        date_match = _DEADLINE_DATE_RE.search(text)
        deadline = date_match.group(0) if date_match else None
    return owner, deadline


def scan_actions_text(
    text: str,
    *,
    include_completed: bool = False,
) -> dict[str, Any]:
    """Scan Markdown for checkboxes and TODO/FIXME/risk markers.

    Fenced code blocks are ignored, and each finding carries the nearest
    preceding heading as its section.
    """
    text = normalize_content(text)
    section = ""
    in_fence = False
    open_checkboxes = 0
    completed_checkboxes = 0
    keyword_findings = 0
    items: list[dict[str, Any]] = []
    truncated = False

    def add_item(item: dict[str, Any]) -> None:
        nonlocal truncated
        if len(items) >= MAX_SCAN_ITEMS:
            truncated = True
            return
        items.append(item)

    for lineno, raw in enumerate(text.splitlines(), 1):
        fence = _FENCE_RE.match(raw)
        if fence:
            in_fence = not in_fence
            continue
        if in_fence:
            continue

        heading = _HEADING_RE.match(raw)
        if heading:
            section = heading.group(2).strip()
            continue

        box = _CHECKBOX_RE.match(raw)
        if box:
            done = box.group(1).lower() == "x"
            if done:
                completed_checkboxes += 1
            else:
                open_checkboxes += 1
            if not done or include_completed:
                item_text = box.group(2).strip()
                owner, deadline = extract_owner_deadline(item_text)
                add_item(
                    {
                        "kind": "checkbox",
                        "state": "completed" if done else "open",
                        "line": lineno,
                        "section": section,
                        "text": item_text,
                        "markers": [],
                        "owner": owner,
                        "deadline": deadline,
                    }
                )
            continue

        markers: list[str] = []
        for match in _EN_KEYWORD_RE.finditer(raw):
            marker = match.group(1).upper()
            if marker not in markers:
                markers.append(marker)
        for match in _ZH_KEYWORD_RE.finditer(raw):
            marker = match.group(1)
            if marker not in markers:
                markers.append(marker)
        if markers:
            keyword_findings += 1
            item_text = raw.strip()
            owner, deadline = extract_owner_deadline(item_text)
            add_item(
                {
                    "kind": "keyword",
                    "state": "open",
                    "line": lineno,
                    "section": section,
                    "text": item_text,
                    "markers": markers,
                    "category": "risk"
                    if any(m in _RISK_MARKERS for m in markers)
                    else "action",
                    "owner": owner,
                    "deadline": deadline,
                }
            )

    return {
        "open_checkboxes": open_checkboxes,
        "completed_checkboxes": completed_checkboxes,
        "keyword_findings": keyword_findings,
        "owners_found": sum(1 for item in items if item.get("owner")),
        "deadlines_found": sum(1 for item in items if item.get("deadline")),
        "items": items,
        "truncated": truncated,
    }


async def scan_document_actions(
    storage: AsyncStorage,
    *,
    document: Any = None,
    content: Any = None,
    include_completed: bool = False,
) -> dict[str, Any]:
    if document is not None and content is not None:
        raise DocSentinelError("provide either document or content, not both")
    if document is None and content is None:
        raise DocSentinelError("provide a document name or content to scan")

    if content is not None:
        text = validate_content(content)
        source = "provided content"
        version = None
    else:
        name = validate_document_name(document)
        library = await load_library(storage)
        doc = _find_document(library, name)
        latest = doc["snapshots"][-1]
        text = normalize_content(latest.get("content", ""))
        source = f"document {name!r}"
        version = f"v{latest['number']}"
        document = name

    result = scan_actions_text(text, include_completed=include_completed)
    result.update(
        {
            "document": document,
            "version": version,
            "source": source,
            "include_completed": include_completed,
        }
    )
    return result


def format_scan_result(result: dict[str, Any]) -> str:
    source = result["source"]
    if result.get("version"):
        source += f" ({result['version']})"
    lines = [
        f"## Action scan: {source}",
        "",
        f"- **Open checkboxes**: {result['open_checkboxes']}",
        f"- **Completed checkboxes**: {result['completed_checkboxes']}",
        f"- **Keyword findings**: {result['keyword_findings']}",
    ]
    owners_found = result.get(
        "owners_found", sum(1 for item in result["items"] if item.get("owner"))
    )
    deadlines_found = result.get(
        "deadlines_found",
        sum(1 for item in result["items"] if item.get("deadline")),
    )
    if owners_found or deadlines_found:
        lines.append(
            f"- **Owners / deadlines found**: {owners_found} / {deadlines_found}"
        )
    open_items = [
        item
        for item in result["items"]
        if item["kind"] == "checkbox" and item["state"] == "open"
    ]
    done_items = [
        item
        for item in result["items"]
        if item["kind"] == "checkbox" and item["state"] == "completed"
    ]
    keyword_items = [item for item in result["items"] if item["kind"] == "keyword"]

    def render_item(item: dict[str, Any]) -> str:
        section = f" [section: {item['section']}]" if item.get("section") else ""
        details = []
        if item.get("owner"):
            details.append(f"owner: {item['owner']}")
        if item.get("deadline"):
            details.append(f"due: {item['deadline']}")
        suffix = f" — {'; '.join(details)}" if details else ""
        if item["kind"] == "checkbox":
            mark = "[x]" if item["state"] == "completed" else "[ ]"
            return f"- **L{item['line']}** {mark}{section} {item['text']}{suffix}"
        markers = ", ".join(f"`{marker}`" for marker in item.get("markers", []))
        return f"- **L{item['line']}** {markers}{section} {item['text']}{suffix}"

    sections = [
        ("Open checkboxes", open_items),
        ("Completed checkboxes", done_items),
        ("Keyword findings", keyword_items),
    ]
    for title, items in sections:
        if not items:
            continue
        lines.extend(["", f"### {title} ({len(items)})", ""])
        lines.extend(render_item(item) for item in items)

    if not result["items"]:
        lines.extend(["", "No open action items or TODO/risk markers found."])
    elif result["truncated"]:
        lines.extend(
            ["", f"_Showing the first {MAX_SCAN_ITEMS} findings; output truncated._"]
        )
    return "\n".join(lines)
