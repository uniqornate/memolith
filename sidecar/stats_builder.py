#!/usr/bin/env python3
"""
Usage-stats/heatmap computation for Memolith's Stats view.

Mem-palace's own mined "drawer" metadata has NO usable dates/tokens/model
info -- every drawer only carries `filed_at` (when the mining script ran,
identical across an entire file's chunks), not real per-message timestamps.
This module instead scans the RAW source files directly (still on disk,
never modified by mining) which DO carry real timestamps/tokens/models:

  _scan_claude_code() -- ~/.claude/projects/*/*.jsonl, top-level-only per
                          project dir (mirrors mine_all_projects.py's
                          discover_projects()). Each line has a real
                          top-level `timestamp`; assistant lines carry
                          `message.model` and `message.usage.*`.
  _scan_chatgpt()     -- Downloads/chatgpt-history/conversations-*.json,
                          each conversation's `mapping` nodes carry their
                          own `create_time` (unix); no token/usage field.
  _scan_cursor()      -- Cursor's global state.vscdb, cursorDiskKV table,
                          composerData:* entries' `fullConversationHeadersOnly`
                          carries per-bubble `createdAt`/`type`; no
                          token/usage/model field either.
"""

import json
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from cache_utils import get_cached_or_compute

CLAUDE_PROJECTS_ROOT = Path.home() / ".claude" / "projects"
CHATGPT_EXPORT_DIR = Path.home() / "Downloads" / "chatgpt-history"
CURSOR_GLOBAL_DB = Path.home() / "AppData" / "Roaming" / "Cursor" / "User" / "globalStorage" / "state.vscdb"


def _to_local_date_hour(dt: datetime) -> tuple[str, int]:
    local = dt.astimezone()
    return local.date().isoformat(), local.hour


def _scan_claude_code() -> list[dict]:
    records = []
    if not CLAUDE_PROJECTS_ROOT.is_dir():
        return records
    for project_dir in CLAUDE_PROJECTS_ROOT.iterdir():
        if not project_dir.is_dir():
            continue
        for jsonl_file in project_dir.glob("*.jsonl"):
            session_id = jsonl_file.stem
            try:
                with open(jsonl_file, "r", encoding="utf-8", errors="replace") as f:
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
                        ts = entry.get("timestamp")
                        if not ts:
                            continue
                        try:
                            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                        except ValueError:
                            continue
                        d, h = _to_local_date_hour(dt)

                        model = None
                        tokens = 0
                        if msg_type == "assistant":
                            message = entry.get("message", {})
                            model = message.get("model")
                            usage = message.get("usage", {}) or {}
                            tokens = int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))

                        records.append(
                            {"date": d, "hour": h, "model": model, "tokens": tokens, "session_id": f"cc:{session_id}"}
                        )
            except Exception:
                continue
    return records


def _scan_chatgpt() -> list[dict]:
    records = []
    if not CHATGPT_EXPORT_DIR.is_dir():
        return records
    files = sorted(CHATGPT_EXPORT_DIR.glob("conversations-*.json"))
    if not files:
        single = CHATGPT_EXPORT_DIR / "conversations.json"
        if single.is_file():
            files = [single]
    for path in files:
        try:
            with open(path, "r", encoding="utf-8") as f:
                conversations = json.load(f)
        except Exception:
            continue
        if not isinstance(conversations, list):
            conversations = [conversations]
        for conv in conversations:
            if not isinstance(conv, dict):
                continue
            conv_id = conv.get("conversation_id") or conv.get("id")
            default_model = conv.get("default_model_slug")
            mapping = conv.get("mapping", {}) or {}
            for node in mapping.values():
                message = node.get("message") if isinstance(node, dict) else None
                if not message:
                    continue
                create_time = message.get("create_time")
                if create_time is None:
                    continue
                role = (message.get("author") or {}).get("role")
                if role not in ("user", "assistant"):
                    continue
                dt = datetime.fromtimestamp(create_time)
                d, h = _to_local_date_hour(dt)
                model = default_model if role == "assistant" else None
                records.append(
                    {"date": d, "hour": h, "model": model, "tokens": 0, "session_id": f"chatgpt:{conv_id}"}
                )
    return records


def _parse_cursor_timestamp(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        # Cursor uses epoch milliseconds for numeric timestamps.
        return datetime.fromtimestamp(value / 1000)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _scan_cursor() -> list[dict]:
    records = []
    if not CURSOR_GLOBAL_DB.is_file():
        return records
    try:
        con = sqlite3.connect(f"file:{CURSOR_GLOBAL_DB}?mode=ro", uri=True)
        cur = con.cursor()
        cur.execute("SELECT key, value FROM cursorDiskKV WHERE key LIKE 'composerData:%'")
        rows = cur.fetchall()
        con.close()
    except Exception:
        return records

    for key, value in rows:
        composer_id = key.split(":", 1)[1]
        try:
            data = json.loads(value)
        except Exception:
            continue
        headers = data.get("fullConversationHeadersOnly") or []
        for h in headers:
            dt = _parse_cursor_timestamp(h.get("createdAt"))
            if dt is None:
                continue
            d, hour = _to_local_date_hour(dt)
            role = "user" if h.get("type") == 1 else "assistant"
            records.append(
                {"date": d, "hour": hour, "model": None, "tokens": 0, "session_id": f"cursor:{composer_id}"}
            )
            _ = role  # role isn't used in aggregation today, kept for future breakdowns
    return records


def _compute_streaks(day_counts: dict) -> tuple[int, int]:
    if not day_counts:
        return 0, 0
    active_dates = sorted(date.fromisoformat(d) for d in day_counts)
    active_set = set(active_dates)

    longest = run = 1
    for i in range(1, len(active_dates)):
        if (active_dates[i] - active_dates[i - 1]).days == 1:
            run += 1
            longest = max(longest, run)
        else:
            run = 1

    today = date.today()
    cursor = today if today.isoformat() in day_counts else today - timedelta(days=1)
    current = 0
    while cursor in active_set:
        current += 1
        cursor -= timedelta(days=1)
    return current, longest


def compute_usage_stats() -> dict:
    records = []
    records += _scan_claude_code()
    records += _scan_chatgpt()
    records += _scan_cursor()

    sessions = {r["session_id"] for r in records}
    total_messages = len(records)
    total_tokens = sum(r["tokens"] for r in records)

    day_counts: dict = {}
    hour_counts = [0] * 24
    model_counts: dict = {}
    for r in records:
        day_counts[r["date"]] = day_counts.get(r["date"], 0) + 1
        hour_counts[r["hour"]] += 1
        if r["model"]:
            model_counts[r["model"]] = model_counts.get(r["model"], 0) + 1

    active_days = len(day_counts)
    peak_hour = max(range(24), key=lambda h: hour_counts[h]) if any(hour_counts) else None
    favorite_model = max(model_counts, key=model_counts.get) if model_counts else None

    current_streak, longest_streak = _compute_streaks(day_counts)

    return {
        "sessions": len(sessions),
        "messages": total_messages,
        "total_tokens": total_tokens,
        "active_days": active_days,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "peak_hour": peak_hour,
        "favorite_model": favorite_model,
        "heatmap": day_counts,
        "date_range": {
            "first": min(day_counts) if day_counts else None,
            "last": max(day_counts) if day_counts else None,
        },
    }


def get_usage_stats(force: bool = False) -> dict:
    return get_cached_or_compute("usage_stats", compute_usage_stats, force=force)
