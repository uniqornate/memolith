"""Registered-source management and observable sync jobs for Memolith."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

CONFIG_FILE = Path.home() / ".mempalace" / "sync_config.json"
STATE_FILE = Path.home() / ".mempalace" / "sync_state.json"
RECENT_FILE = Path.home() / ".mempalace" / "memolith_recent.json"
ANTIGRAVITY_PB_DIR = Path.home() / ".gemini" / "antigravity" / "conversations"
ANTIGRAVITY_EXPORT_DIR = Path.home() / ".mempalace" / "staging" / "antigravity_full"

_task_lock = threading.Lock()
_tasks: dict[str, dict] = {}
_active_task_id: str | None = None


class SourceRecognitionError(ValueError):
    def __init__(self, path: str, details: str, samples: list[str]):
        self.path = path
        self.details = details
        self.samples = samples
        self.prompt = _build_debug_prompt(path, details, samples)
        super().__init__(details)


def load_config() -> dict:
    try:
        config = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        if isinstance(config, dict):
            config.setdefault("roots", [])
            return config
    except (OSError, json.JSONDecodeError):
        pass
    return {"poll_interval_sec": 90, "mine_interval_sec": 3600, "roots": []}


def list_sources() -> list[dict]:
    sources = []
    for root in load_config().get("roots", []):
        path = Path(root.get("path", "")).expanduser()
        sources.append(
            {
                "id": root.get("id", ""),
                "path": str(path),
                "format": root.get("format", "unknown"),
                "exists": path.is_dir(),
                "file_count": len(_iter_root_files(root, limit=5000)),
            }
        )
    if ANTIGRAVITY_PB_DIR.is_dir():
        sources.append(
            {
                "id": "antigravity_full",
                "path": str(ANTIGRAVITY_PB_DIR),
                "format": "antigravity_pb",
                "exists": True,
                "file_count": len(list(ANTIGRAVITY_PB_DIR.glob("*.pb"))),
            }
        )
    return sources


def add_source(path_value: str) -> dict:
    path = Path(path_value).expanduser()
    try:
        path = path.resolve(strict=True)
    except OSError as exc:
        raise SourceRecognitionError(path_value, f"The selected directory cannot be read: {exc}", [])
    if not path.is_dir():
        raise SourceRecognitionError(str(path), "The selected path is not a directory.", [])

    detected = detect_source(path)
    config = load_config()
    normalized = os.path.normcase(str(path))
    for existing in config.get("roots", []):
        if os.path.normcase(str(Path(existing.get("path", "")).expanduser().resolve())) == normalized:
            return {"added": False, "source": existing}

    digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:8]
    source_id = f"manual_{detected['format']}_{digest}"
    root = {
        "id": source_id,
        "path": str(path),
        "format": detected["format"],
        "agent": detected["agent"],
        "mode": "convos",
    }
    if detected.get("globs"):
        root["globs"] = detected["globs"]
    config["roots"].append(root)
    _atomic_json_write(CONFIG_FILE, config)
    return {"added": True, "source": root}


def detect_source(path: Path) -> dict:
    normalized = str(path).replace("\\", "/").casefold()
    files = _sample_files(path, 80)
    samples = [str(file.relative_to(path)) for file in files[:12]]
    names = {file.name.casefold() for file in files}

    if "/.claude/projects" in normalized or _has_jsonl_marker(files, "claude"):
        return {"format": "claude", "agent": "claude", "globs": ["**/*.jsonl"]}
    if "/.codex/sessions" in normalized or _has_jsonl_marker(files, "codex"):
        return {"format": "codex", "agent": "codex", "globs": ["**/*.jsonl"]}
    if "/.cursor/projects" in normalized or any("agent-transcripts" in str(f).casefold() for f in files):
        return {
            "format": "cursor",
            "agent": "cursor-ide",
            "globs": ["**/agent-transcripts/**/*.jsonl", "**/agent-transcripts/**/*.txt"],
        }
    if "/.gemini/antigravity" in normalized or any(file.suffix.casefold() == ".pb" for file in files):
        if any(file.suffix.casefold() == ".pb" for file in files):
            return {"format": "antigravity_pb", "agent": "antigravity", "globs": ["**/*.pb"]}
        return {
            "format": "antigravity",
            "agent": "antigravity",
            "globs": ["**/task.md", "**/implementation_plan.md", "**/.system_generated/messages/*.json"],
        }
    if "conversations.json" in names or any("chatgpt" in name for name in names):
        return {
            "format": "chatgpt",
            "agent": "chatgpt",
            "globs": ["**/conversations.json", "**/conversations-*.json", "**/*.json"],
        }
    if _has_supported_transcript(files):
        return {
            "format": "mixed",
            "agent": "manual",
            "globs": ["**/*.json", "**/*.jsonl", "**/*.md", "**/*.txt"],
        }

    detail = (
        "No supported conversation layout was detected. Memolith currently recognizes "
        "ChatGPT exports, Claude/Claude Code JSONL, Codex sessions, Cursor agent transcripts, "
        "Antigravity archives, and role-based JSON conversations."
    )
    raise SourceRecognitionError(str(path), detail, samples)


def start_sync(source_ids: list[str] | None = None) -> dict:
    global _active_task_id
    with _task_lock:
        if _active_task_id:
            active = _tasks.get(_active_task_id)
            if active and active["status"] in {"queued", "running"}:
                return _snapshot(active)
        task_id = uuid.uuid4().hex
        task = {
            "id": task_id,
            "status": "queued",
            "stage": "Preparing sources",
            "progress": 0,
            "completed_sources": 0,
            "total_sources": 0,
            "events": [],
            "new_items": [],
            "warnings": [],
            "error": None,
            "started_at": time.time(),
            "finished_at": None,
        }
        _tasks[task_id] = task
        _active_task_id = task_id
    threading.Thread(target=_run_sync, args=(task_id, source_ids), daemon=True).start()
    return _snapshot(task)


def get_sync_status(task_id: str) -> dict:
    with _task_lock:
        task = _tasks.get(task_id)
        if not task:
            raise KeyError(task_id)
        return _snapshot(task)


def get_recent_chats(limit: int = 10) -> list[dict]:
    recent = _read_json(RECENT_FILE, [])
    if not recent:
        state = _read_json(STATE_FILE, {"files": {}})
        candidates = sorted(
            (
                (path, info.get("synced_at", 0))
                for path, info in state.get("files", {}).items()
                if Path(path).is_file()
            ),
            key=lambda item: item[1],
            reverse=True,
        )[: max(limit * 2, 20)]
        recent = [_describe_file(Path(path), synced_at) for path, synced_at in candidates]
        recent = [item for item in recent if item]
    return recent[: max(1, min(limit, 20))]


def sync_is_active() -> bool:
    with _task_lock:
        if not _active_task_id:
            return False
        task = _tasks.get(_active_task_id)
        return bool(task and task.get("status") in {"queued", "running"})


def _run_sync(task_id: str, source_ids: list[str] | None) -> None:
    global _active_task_id
    task = _tasks[task_id]
    try:
        _update_task(task, status="running", stage="Scanning registered sources", progress=3)
        config = load_config()
        roots = list(config.get("roots", []))
        if source_ids:
            allowed = set(source_ids)
            roots = [root for root in roots if root.get("id") in allowed]
        include_antigravity = (
            ANTIGRAVITY_PB_DIR.is_dir()
            and (not source_ids or "antigravity_full" in set(source_ids))
        )
        task["total_sources"] = len(roots) + (1 if include_antigravity else 0)
        if task["total_sources"] == 0:
            raise RuntimeError("No readable sync source is registered.")

        state = _read_json(STATE_FILE, {"files": {}, "last_mine": {}})
        state.setdefault("files", {})
        recent_items = []

        for root in roots:
            source_id = root.get("id", "source")
            path = Path(root.get("path", "")).expanduser()
            if not path.is_dir():
                _warning(task, f"{source_id}: directory is unavailable")
                _advance_source(task)
                continue
            changed = _changed_files(root, state)
            _event(task, "source", f"Syncing {source_id}", str(path))
            _update_task(task, stage=f"Indexing {source_id}")
            ok, output = _mine_directory(path, root.get("agent", "mempalace"))
            if not ok:
                _warning(task, f"{source_id}: {output[-500:]}")
            else:
                now = time.time()
                for file in changed:
                    state["files"][str(file.resolve())] = {
                        "mtime": file.stat().st_mtime,
                        "synced_at": now,
                    }
                    item = _describe_file(file, now)
                    if item:
                        recent_items.append(item)
                task["new_items"] = _dedupe_recent(recent_items)[:50]
                _event(task, "done", f"{source_id} is up to date", f"{len(changed)} new or changed file(s)")
            _advance_source(task)

        if include_antigravity:
            _update_task(task, stage="Reading Antigravity conversations")
            _event(task, "source", "Antigravity full history", f"{len(list(ANTIGRAVITY_PB_DIR.glob('*.pb')))} local chats")
            exported, export_message, exported_paths = _export_antigravity()
            if exported:
                _update_task(task, stage="Indexing Antigravity conversations", progress=48)
                ok, mine_output = _mine_directory(ANTIGRAVITY_EXPORT_DIR / "sessions", "antigravity")
                if ok:
                    now = time.time()
                    changed_paths = [
                        path
                        for path in exported_paths
                        if state["files"].get(str(path.resolve()), {}).get("mtime")
                        != path.stat().st_mtime
                    ]
                    for path in changed_paths:
                        state["files"][str(path.resolve())] = {
                            "mtime": path.stat().st_mtime,
                            "synced_at": now,
                        }
                        item = _describe_file(path, now)
                        if item:
                            recent_items.append(item)
                    task["new_items"] = _dedupe_recent(recent_items)[:50]
                    _event(task, "done", "Antigravity history indexed", export_message)
                else:
                    _warning(task, f"Antigravity mining failed: {mine_output[-500:]}")
            else:
                _warning(task, export_message)
            _advance_source(task)

        _atomic_json_write(STATE_FILE, state)
        if recent_items:
            prior = _read_json(RECENT_FILE, [])
            merged = _dedupe_recent(recent_items + prior)
            _atomic_json_write(RECENT_FILE, merged[:40])
        task["new_items"] = _dedupe_recent(recent_items)[:50]
        task["status"] = "complete"
        task["stage"] = "Sync complete"
        task["progress"] = 100
    except Exception as exc:
        task["status"] = "error"
        task["stage"] = "Sync stopped"
        task["error"] = str(exc)
    finally:
        task["finished_at"] = time.time()
        with _task_lock:
            if _active_task_id == task_id:
                _active_task_id = None


def _mine_directory(path: Path, agent: str) -> tuple[bool, str]:
    try:
        import mempalace_compat

        source = str(path.resolve())
        job = mempalace_compat.submit_mine_job(
            source,
            agent,
            target_palace=mempalace_compat.palace_path(),
        )
        if job.get("state") == "succeeded":
            return True, json.dumps(job.get("result") or {}, ensure_ascii=False)
        error = job.get("error") or job.get("result") or {}
        return False, json.dumps(error, ensure_ascii=False)
    except Exception as exc:
        return False, f"MemPalace daemon queue failed: {exc}"


def _export_antigravity() -> tuple[bool, str, list[Path]]:
    sessions_dir = ANTIGRAVITY_EXPORT_DIR / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    export_file = ANTIGRAVITY_EXPORT_DIR / "conversations_export.json"
    export_error = None
    try:
        # Calling the library directly works both in the project-local Python
        # runtime and in the frozen release executable.
        from antigravity_history.cli import export

        export(
            output=str(ANTIGRAVITY_EXPORT_DIR),
            format="json",
            today=False,
            ids=None,
            thinking=False,
            full=True,
            port=None,
            token=None,
        )
    except BaseException as exc:
        export_error = exc

    used_cached_export = export_error is not None and export_file.is_file()
    if export_error is not None and not used_cached_export:
        return (
            False,
            "Antigravity is not currently readable. Open Antigravity with a workspace, "
            f"then run Sync again. Details: {_compact_output(str(export_error))}",
            [],
        )

    try:
        records = json.loads(export_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, f"Antigravity export could not be decoded: {exc}", []
    if not isinstance(records, list):
        return False, "Antigravity export returned an unexpected layout.", []

    written = []
    for record in records:
        if not isinstance(record, dict):
            continue
        cascade_id = str(record.get("cascade_id") or uuid.uuid4())
        target = sessions_dir / f"{cascade_id}.json"
        _atomic_json_write(target, record)
        written.append(target)
    message = f"{len(records)} conversation(s) exported"
    if used_cached_export:
        message += " from the latest local Antigravity snapshot"
    return True, message, written


def _changed_files(root: dict, state: dict) -> list[Path]:
    changed = []
    for path in _iter_root_files(root):
        try:
            previous = state.get("files", {}).get(str(path.resolve()), {})
            if previous.get("mtime") != path.stat().st_mtime:
                changed.append(path)
        except OSError:
            continue
    return changed


def _iter_root_files(root: dict, limit: int = 100000) -> list[Path]:
    path = Path(root.get("path", "")).expanduser()
    if not path.is_dir():
        return []
    patterns = root.get("globs")
    if not patterns:
        pattern = root.get("glob")
        patterns = [pattern] if pattern else ["**/*.jsonl"]
    found: dict[str, Path] = {}
    for pattern in patterns:
        for file in path.glob(pattern):
            if file.is_file():
                found[str(file)] = file
                if len(found) >= limit:
                    return list(found.values())
    return list(found.values())


def _sample_files(path: Path, limit: int) -> list[Path]:
    supported = {".json", ".jsonl", ".md", ".txt", ".pb"}
    files = []
    try:
        for file in path.rglob("*"):
            if file.is_file() and file.suffix.casefold() in supported:
                files.append(file)
                if len(files) >= limit:
                    break
    except OSError:
        pass
    return files


def _has_jsonl_marker(files: list[Path], kind: str) -> bool:
    for file in files:
        if file.suffix.casefold() != ".jsonl":
            continue
        try:
            prefix = file.read_text(encoding="utf-8", errors="replace")[:32768]
        except OSError:
            continue
        if kind == "codex" and '"type":"session_meta"' in prefix.replace(" ", ""):
            return True
        if kind == "claude" and '"sessionId"' in prefix and re.search(r'"type"\s*:\s*"(user|assistant)"', prefix):
            return True
    return False


def _has_supported_transcript(files: list[Path]) -> bool:
    for file in files[:30]:
        if file.suffix.casefold() in {".md", ".txt"}:
            try:
                prefix = file.read_text(encoding="utf-8", errors="replace")[:32768]
            except OSError:
                continue
            if sum(1 for line in prefix.splitlines() if line.lstrip().startswith(">")) >= 2:
                return True
            continue
        if file.suffix.casefold() not in {".json", ".jsonl"}:
            continue
        try:
            prefix = file.read_text(encoding="utf-8", errors="replace")[:65536]
        except OSError:
            continue
        if re.search(r'"role"\s*:\s*"(user|assistant|model)"', prefix):
            return True
        if '"mapping"' in prefix and '"author"' in prefix:
            return True
    return False


def _describe_file(path: Path, synced_at: float) -> dict | None:
    try:
        import conversation_reader
        import source_metadata

        preview = conversation_reader.get_conversation_preview(str(path))
        message = next(
            (
                item
                for item in preview["messages"]
                if item.get("role") == "user" and _summary_text(item.get("text", ""))
            ),
            None,
        )
        if not message:
            message = next(
                (item for item in preview["messages"] if _summary_text(item.get("text", ""))),
                None,
            )
        if not message:
            return None
        text = _summary_text(message["text"])
        metadata = source_metadata.get_source_metadata(str(path))
        return {
            "source_path": str(path),
            "summary": text[:150] + ("…" if len(text) > 150 else ""),
            "synced_at": synced_at,
            **metadata,
        }
    except Exception:
        return None


def _summary_text(value: str) -> str:
    text = value.strip()
    user_query = re.search(r"<user_query>\s*(.*?)\s*</user_query>", text, re.I | re.S)
    if user_query:
        text = user_query.group(1)
    if text.casefold().startswith(
        (
            "<recommended_plugins>",
            "<environment_context>",
            "<developer",
            "# agents.md",
        )
    ):
        return ""
    return re.sub(r"\s+", " ", text).strip()


def _dedupe_recent(items: list[dict]) -> list[dict]:
    seen = set()
    result = []
    for item in sorted(items, key=lambda value: value.get("synced_at", 0), reverse=True):
        key = item.get("source_path") or item.get("summary")
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def _event(task: dict, kind: str, title: str, detail: str = "") -> None:
    task["events"].append(
        {"kind": kind, "title": title, "detail": detail, "timestamp": time.time()}
    )
    task["events"] = task["events"][-40:]


def _warning(task: dict, message: str) -> None:
    task["warnings"].append(message)
    _event(task, "warning", "Needs attention", message)


def _advance_source(task: dict) -> None:
    task["completed_sources"] += 1
    total = max(1, task["total_sources"])
    task["progress"] = min(96, 5 + round(task["completed_sources"] / total * 90))


def _update_task(task: dict, **values) -> None:
    task.update(values)


def _snapshot(task: dict) -> dict:
    return json.loads(json.dumps(task))


def _read_json(path: Path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback


def _atomic_json_write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def _compact_output(output: str) -> str:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return " ".join(lines[-4:])[:700]


def _build_debug_prompt(path: str, details: str, samples: list[str]) -> str:
    sample_text = "\n".join(f"- {sample}" for sample in samples) or "- No supported files were found"
    return f"""I am debugging a Memolith manual archive import.

Selected root:
{path}

Memolith error:
{details}

Sample files:
{sample_text}

The importer currently supports ChatGPT exports, Claude/Claude Code JSONL, Codex sessions,
Cursor agent transcripts, Antigravity archives, and role-based JSON conversations.

Please inspect this archive layout and propose the smallest safe parser/detection change for
Memolith. Do not modify or delete the archive. Explain which files contain user/assistant
messages, timestamps, model/provider metadata, and stable conversation IDs."""
