#!/usr/bin/env python3
"""
Full-conversation reader for Memolith's "view full conversation" feature.

Search results and graph drawer nodes only carry a small chunk of text plus
a `source_path` pointing at the original file. This module reads that whole
file back and returns a structured, ordered message list -- not mem-palace's
chunked/embedded drawers, and not a flattened ">"-prefixed transcript like
mempalace's own normalize.py produces (that loses per-message timestamps).

Recently opened conversations are cached by path, size, and modification time.
This keeps retry/reopen instant while still invalidating automatically when
the source file changes.
"""

import json
import re
import sqlite3
from functools import lru_cache
from pathlib import Path

CURSOR_GLOBAL_DB = Path.home() / "AppData" / "Roaming" / "Cursor" / "User" / "globalStorage" / "state.vscdb"


def detect_source_kind(source_path: str) -> str:
    p = Path(source_path)
    normalized = str(p).replace("/", "\\").casefold()
    if "\\.codex\\sessions\\" in normalized:
        return "codex"
    if (
        "\\.mempalace_staging\\cursor\\" in normalized
        or "\\.mempalace_staging\\cursor_agent_transcripts\\" in normalized
        or "\\.cursor\\projects\\" in normalized
    ):
        return "cursor_jsonl" if p.suffix.casefold() == ".jsonl" else "cursor"
    if "chatgpt_history" in normalized:
        return "chatgpt"
    if "\\.gemini\\antigravity\\" in normalized:
        return "antigravity"
    if "\\antigravity_full\\" in normalized:
        return "antigravity_export"
    if p.suffix == ".jsonl":
        return "claude_code_jsonl"
    return "plain_text"


def get_conversation(source_path: str) -> dict:
    path = Path(source_path)
    if not path.is_file():
        raise FileNotFoundError(source_path)

    stat = path.stat()
    kind = detect_source_kind(source_path)
    return _get_conversation_cached(str(path), kind, stat.st_mtime_ns, stat.st_size)


def get_conversation_preview(source_path: str) -> dict:
    conversation = get_conversation(source_path)
    preview_messages = []
    total_characters = 0
    for message in conversation["messages"]:
        if len(preview_messages) >= 3 or total_characters >= 1800:
            break
        text = _preview_text(message.get("text", ""))
        if not text:
            continue
        remaining = max(240, 1800 - total_characters)
        clipped = text if len(text) <= remaining else f"{text[:remaining].rstrip()}…"
        preview_messages.append({**message, "text": clipped})
        total_characters += len(clipped)

    return {
        "source_path": conversation["source_path"],
        "kind": conversation["kind"],
        "messages": preview_messages,
        "message_count": len(conversation["messages"]),
    }


def _preview_text(value: str) -> str:
    text = value.strip()
    query = re.search(r"<user_query>\s*(.*?)\s*</user_query>", text, re.I | re.S)
    if query:
        return query.group(1).strip()
    if text.casefold().startswith(
        ("<recommended_plugins>", "<environment_context>", "<developer", "# agents.md")
    ):
        return ""
    return text


@lru_cache(maxsize=24)
def _get_conversation_cached(source_path: str, kind: str, _mtime_ns: int, _size: int) -> dict:
    path = Path(source_path)
    if kind == "claude_code_jsonl":
        messages = _parse_claude_code(path)
    elif kind == "codex":
        messages = _parse_codex(path)
    elif kind == "chatgpt":
        messages = _parse_chatgpt_staged(path)
    elif kind == "cursor":
        messages = _parse_cursor(path)
    elif kind == "cursor_jsonl":
        messages = _parse_cursor_jsonl(path)
    elif kind == "antigravity_export":
        messages = _parse_antigravity_export(path)
    else:
        messages = _parse_plain_text(path)

    return {"source_path": source_path, "kind": kind, "messages": messages}


def _parse_codex(path: Path) -> list:
    messages = []
    current_model = None
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            payload = entry.get("payload") or {}
            if entry.get("type") == "turn_context":
                current_model = payload.get("model") or current_model
                continue
            if entry.get("type") != "response_item" or payload.get("type") != "message":
                continue
            role = payload.get("role")
            if role not in ("user", "assistant"):
                continue
            parts = []
            for content in payload.get("content") or []:
                if not isinstance(content, dict):
                    continue
                text = content.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
            text = "\n\n".join(parts).strip()
            if text:
                messages.append(
                    {
                        "role": role,
                        "text": text,
                        "timestamp": entry.get("timestamp"),
                        "model": current_model if role == "assistant" else None,
                    }
                )
    return messages


def _extract_content(content) -> str:
    """Mirrors mempalace.normalize._extract_content -- pull text from str/list-of-blocks/dict."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(item.get("text", ""))
        return " ".join(parts).strip()
    if isinstance(content, dict):
        return content.get("text", "").strip()
    return ""


def _parse_claude_code(path: Path) -> list:
    messages = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            msg_type = entry.get("type")
            if msg_type not in ("user", "assistant"):
                continue
            message = entry.get("message", {}) or {}
            text = _extract_content(message.get("content", ""))
            if not text:
                continue
            messages.append(
                {
                    "role": msg_type,
                    "text": text,
                    "timestamp": entry.get("timestamp"),
                    "model": message.get("model") if msg_type == "assistant" else None,
                }
            )
    return messages


def _parse_chatgpt_staged(path: Path) -> list:
    with open(path, "r", encoding="utf-8") as f:
        conv = json.load(f)
    default_model = conv.get("default_model_slug")
    mapping = conv.get("mapping", {}) or {}

    nodes = []
    for node in mapping.values():
        message = node.get("message") if isinstance(node, dict) else None
        if not message:
            continue
        create_time = message.get("create_time")
        role = (message.get("author") or {}).get("role")
        if role not in ("user", "assistant"):
            continue
        content = message.get("content", {}) or {}
        parts = content.get("parts", []) if isinstance(content, dict) else []
        text = " ".join(str(p) for p in parts if isinstance(p, str) and p).strip()
        if not text:
            continue
        nodes.append(
            {
                "role": role,
                "text": text,
                "timestamp": _iso_or_none(create_time),
                "model": default_model if role == "assistant" else None,
                "_sort_key": create_time or 0,
            }
        )
    nodes.sort(key=lambda m: m["_sort_key"])
    for n in nodes:
        del n["_sort_key"]
    return nodes


def _iso_or_none(unix_ts) -> str | None:
    if unix_ts is None:
        return None
    from datetime import datetime

    try:
        return datetime.fromtimestamp(unix_ts).isoformat()
    except (ValueError, OSError, OverflowError):
        return None


def _parse_cursor(path: Path) -> list:
    composer_id = path.stem
    messages = _parse_cursor_from_sqlite(composer_id)
    if messages is not None:
        return messages
    # Composer no longer present in the live sqlite DB (deleted/pruned) --
    # degrade to the staged flattened text (lossy: no real timestamps, role
    # inferred from the ">" prefix convention) rather than erroring out.
    return _parse_plain_text(path)


def _parse_cursor_jsonl(path: Path) -> list:
    messages = []
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            role = entry.get("role") or entry.get("type")
            if role == "model":
                role = "assistant"
            if role not in ("user", "assistant"):
                continue
            message = entry.get("message")
            content = message.get("content") if isinstance(message, dict) else message
            text = _extract_content(content or entry.get("content") or entry.get("text"))
            if text:
                messages.append(
                    {
                        "role": role,
                        "text": text,
                        "timestamp": entry.get("timestamp") or entry.get("createdAt"),
                        "model": entry.get("model") if role == "assistant" else None,
                    }
                )
    return messages


def _parse_antigravity_export(path: Path) -> list:
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        record = json.load(handle)
    if not isinstance(record, dict):
        return []

    messages = []
    for entry in record.get("messages") or record.get("conversation") or []:
        if not isinstance(entry, dict):
            continue
        role = entry.get("role") or entry.get("author") or entry.get("type")
        if isinstance(role, dict):
            role = role.get("role")
        if role == "model":
            role = "assistant"
        if role not in ("user", "assistant"):
            continue
        text = _extract_content(
            entry.get("content")
            or entry.get("message")
            or entry.get("text")
            or entry.get("parts")
        )
        if not text:
            continue
        messages.append(
            {
                "role": role,
                "text": text,
                "timestamp": (
                    entry.get("timestamp")
                    or entry.get("created_at")
                    or entry.get("createdAt")
                ),
                "model": _clean_antigravity_model(
                    entry.get("model")
                    or record.get("model")
                    or record.get("model_name")
                )
                if role == "assistant"
                else None,
            }
        )
    return messages


def _clean_antigravity_model(value) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or cleaned.casefold().startswith("model_placeholder"):
        return None
    if cleaned.casefold().startswith("model_"):
        return cleaned[6:].replace("_", "-").casefold()
    return cleaned


def _parse_cursor_from_sqlite(composer_id: str) -> list | None:
    if not CURSOR_GLOBAL_DB.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{CURSOR_GLOBAL_DB}?mode=ro", uri=True)
        cur = con.cursor()
        cur.execute("SELECT value FROM cursorDiskKV WHERE key = ?", (f"composerData:{composer_id}",))
        row = cur.fetchone()
        if row is None:
            con.close()
            return None
        data = json.loads(row[0])
        headers = data.get("fullConversationHeadersOnly") or []

        messages = []
        for h in headers:
            bubble_id = h.get("bubbleId")
            if not bubble_id:
                continue
            bcur = con.cursor()
            bcur.execute("SELECT value FROM cursorDiskKV WHERE key = ?", (f"bubbleId:{composer_id}:{bubble_id}",))
            brow = bcur.fetchone()
            if brow is None:
                continue
            try:
                bdata = json.loads(brow[0])
            except Exception:
                continue
            text = (bdata.get("text") or "").strip()
            if not text:
                continue
            role = "user" if h.get("type") == 1 else "assistant"
            messages.append(
                {"role": role, "text": text, "timestamp": h.get("createdAt"), "model": None}
            )
        con.close()
        return messages
    except Exception:
        return None


def _parse_plain_text(path: Path) -> list:
    """Fallback for the flattened '>'-prefixed staged Cursor .txt (or any plain-text source):
    lossy role-alternation parse, no real per-message timestamps available."""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()

    lines = content.split("\n")
    messages = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith(">"):
            user_text = line.strip().lstrip(">").strip()
            i += 1
            assistant_lines = []
            while i < len(lines) and not lines[i].strip().startswith(">"):
                if lines[i].strip():
                    assistant_lines.append(lines[i])
                i += 1
            if user_text:
                messages.append({"role": "user", "text": user_text, "timestamp": None, "model": None})
            assistant_text = "\n".join(assistant_lines).strip()
            if assistant_text:
                messages.append({"role": "assistant", "text": assistant_text, "timestamp": None, "model": None})
        else:
            i += 1
    if messages:
        return messages

    fallback = content.strip()
    if not fallback:
        return []
    return [{"role": "source", "text": fallback, "timestamp": None, "model": None}]
