"""Source, IDE, provider, and model metadata for indexed memory files.

The vector index intentionally stores only stable source fields. This module
adds presentation metadata at read time from the original archive, so cards do
not depend on a re-index when a new UI field is introduced.
"""

import json
import re
import sqlite3
from functools import lru_cache
from pathlib import Path

CURSOR_GLOBAL_DB = Path.home() / "AppData" / "Roaming" / "Cursor" / "User" / "globalStorage" / "state.vscdb"
_MODEL_PATTERN = re.compile(
    r'"(?:default_model_slug|modelName|model_name|model)"\s*:\s*"([^"]+)"',
    re.IGNORECASE,
)


def get_source_metadata(source_path: str) -> dict:
    """Return card metadata, omitting values that cannot be established."""
    if not source_path:
        return {"ide": "unknown", "provider": None, "model": None}

    path = Path(source_path)
    ide = detect_ide(source_path)
    model = None
    provider = None

    try:
        stat = path.stat()
        model, provider = _read_model_cached(
            str(path),
            ide,
            stat.st_mtime_ns,
            stat.st_size,
        )
    except (OSError, ValueError):
        pass

    provider = provider or provider_from_model(model) or default_provider_for_ide(ide)
    return {"ide": ide, "provider": provider, "model": model}


def detect_ide(source_path: str) -> str:
    normalized = source_path.replace("/", "\\").casefold()
    if "\\.codex\\sessions\\" in normalized:
        return "codex"
    if "\\.claude\\" in normalized or "\\claude_code\\" in normalized:
        return "claude_code"
    if (
        "\\.cursor\\" in normalized
        or "\\cursor\\" in normalized
        or "\\cursor_agent_transcripts\\" in normalized
    ):
        return "cursor"
    if (
        "\\.gemini\\antigravity\\" in normalized
        or "\\antigravity\\" in normalized
        or "\\antigravity_full\\" in normalized
    ):
        return "antigravity"
    if "\\chatgpt_history\\" in normalized or "chatgpt" in normalized:
        return "chatgpt"
    if "\\windsurf\\" in normalized:
        return "windsurf"
    return "unknown"


def provider_from_model(model: str | None) -> str | None:
    if not model:
        return None
    normalized = model.casefold()
    if "claude" in normalized:
        return "anthropic"
    if "gemini" in normalized or "gemma" in normalized:
        return "google"
    if normalized.startswith("composer"):
        return "cursor"
    if "grok" in normalized:
        return "xai"
    if (
        normalized.startswith(("gpt", "o1", "o3", "o4"))
        or "codex" in normalized
        or "openai" in normalized
    ):
        return "openai"
    return None


def default_provider_for_ide(ide: str) -> str | None:
    # These archives are provider-owned products. Cursor and Windsurf can use
    # several providers, so we only label them when their model proves it.
    return {
        "codex": "openai",
        "chatgpt": "openai",
        "claude_code": "anthropic",
        "antigravity": "google",
    }.get(ide)


@lru_cache(maxsize=256)
def _read_model_cached(
    source_path: str,
    ide: str,
    _mtime_ns: int,
    _size: int,
) -> tuple[str | None, str | None]:
    path = Path(source_path)
    if ide == "cursor":
        model = _read_cursor_model(path)
        return model, provider_from_model(model)
    if path.suffix.casefold() == ".jsonl":
        return _read_jsonl_model(path)
    if path.suffix.casefold() == ".json":
        model = _read_json_prefix_model(path)
        return model, provider_from_model(model)
    model = _read_text_prefix_model(path)
    return model, provider_from_model(model)


def _read_cursor_model(path: Path) -> str | None:
    normalized = str(path).replace("/", "\\").casefold()
    is_staged_cursor = (
        "\\.mempalace_staging\\cursor\\" in normalized
        or "\\.mempalace_staging\\cursor_agent_transcripts\\" in normalized
    )
    if not is_staged_cursor or not CURSOR_GLOBAL_DB.is_file():
        return None

    composer_id = path.stem
    try:
        with sqlite3.connect(f"file:{CURSOR_GLOBAL_DB}?mode=ro", uri=True) as connection:
            row = connection.execute(
                "SELECT value FROM cursorDiskKV WHERE key = ?",
                (f"composerData:{composer_id}",),
            ).fetchone()
        if not row:
            return None
        data = json.loads(row[0])
        model_config = data.get("modelConfig") or {}
        return _clean_model(model_config.get("modelName"))
    except (OSError, sqlite3.Error, json.JSONDecodeError, TypeError, ValueError):
        return None


def _read_jsonl_model(path: Path) -> tuple[str | None, str | None]:
    provider = None
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for index, line in enumerate(handle):
                if index > 600:
                    break
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(entry, dict):
                    continue
                payload = entry.get("payload") or {}
                message = entry.get("message") or {}
                if entry.get("type") == "session_meta":
                    provider = _normalize_provider(payload.get("model_provider")) or provider
                model = (
                    message.get("model")
                    or (payload.get("model") if entry.get("type") == "turn_context" else None)
                )
                model = _clean_model(model)
                if model:
                    return model, provider or provider_from_model(model)
    except OSError:
        pass
    return None, provider


def _read_json_prefix_model(path: Path) -> str | None:
    return _read_text_prefix_model(path, 96 * 1024)


def _read_text_prefix_model(path: Path, limit: int = 64 * 1024) -> str | None:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            prefix = handle.read(limit)
    except OSError:
        return None
    match = _MODEL_PATTERN.search(prefix)
    return _clean_model(match.group(1)) if match else None


def _clean_model(model) -> str | None:
    if not isinstance(model, str):
        return None
    cleaned = model.strip()
    if (
        not cleaned
        or cleaned.casefold() in {"default", "unknown", "auto"}
        or cleaned.casefold().startswith("model_placeholder")
    ):
        return None
    if cleaned.casefold().startswith("model_"):
        cleaned = cleaned[6:].replace("_", "-").casefold()
    return cleaned


def _normalize_provider(provider) -> str | None:
    if not isinstance(provider, str):
        return None
    normalized = provider.strip().casefold()
    if "openai" in normalized:
        return "openai"
    if "anthropic" in normalized:
        return "anthropic"
    if "google" in normalized or "gemini" in normalized:
        return "google"
    return None
