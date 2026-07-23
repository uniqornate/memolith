"""Dry-run-first, backed-up maintenance for MemPalace upgrades."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path

import mempalace_compat
import sync_manager

PAGE = 2000
BATCH = 1000
BACKUP_ROOT = Path.home() / ".mempalace" / "backups"
_maintenance_lock = threading.Lock()
_DOM_FILE = re.compile(r"^dom_\d+\.txt$", re.IGNORECASE)


def _session_roots() -> list[Path]:
    candidates = [
        Path.home() / ".claude",
        Path.home() / ".codex",
        Path.home() / ".cursor",
        Path.home() / ".gemini",
        Path.home() / ".continue",
        Path.home() / ".config" / "pi" / "agent" / "sessions",
    ]
    for source in sync_manager.list_sources():
        path = Path(source.get("path", "")).expanduser()
        if path.is_dir():
            candidates.append(path)
    unique: dict[str, Path] = {}
    for path in candidates:
        if path.is_dir():
            unique[os.path.normcase(str(path.resolve()))] = path.resolve()
    return list(unique.values())


def _index_transcripts(roots: list[Path]) -> dict[str, Path]:
    index: dict[str, Path] = {}
    for root in roots:
        try:
            for path in root.rglob("*.jsonl"):
                if path.is_file():
                    index.setdefault(path.name.casefold(), path)
        except OSError:
            continue
    return index


def _resolve_transcript(source_file: str, index: dict[str, Path]) -> Path | None:
    direct = Path(source_file).expanduser()
    if direct.is_file():
        return direct
    return index.get(direct.name.casefold())


def authored_at_status(*, apply: bool = False, target_collection=None) -> dict:
    target_palace = mempalace_compat.palace_path()
    drawers = target_collection or mempalace_compat.collection(target_palace)
    transcript_index = _index_transcripts(_session_roots())
    authored_cache: dict[str, str | None] = {}
    unresolved: set[str] = set()
    pending_ids: list[str] = []
    pending_metas: list[dict] = []
    scanned = updated = resolvable = 0

    def flush() -> None:
        nonlocal pending_ids, pending_metas, updated
        if apply and pending_ids:
            drawers.update(ids=pending_ids, metadatas=pending_metas)
        updated += len(pending_ids)
        pending_ids = []
        pending_metas = []

    offset = 0
    while True:
        result = drawers.get(
            where={"ingest_mode": "convos"},
            include=["metadatas"],
            limit=PAGE,
            offset=offset,
        )
        ids = result.get("ids") or []
        if not ids:
            break
        for drawer_id, metadata in zip(ids, result.get("metadatas") or []):
            scanned += 1
            metadata = metadata or {}
            source_file = str(metadata.get("source_file") or "")
            if not source_file:
                continue
            if source_file not in authored_cache:
                transcript = _resolve_transcript(source_file, transcript_index)
                authored_cache[source_file] = (
                    mempalace_compat.extract_authored_at(str(transcript)) if transcript else None
                )
                if transcript is None:
                    unresolved.add(source_file)
            authored_at = authored_cache[source_file]
            if authored_at:
                resolvable += 1
            if authored_at and metadata.get("authored_at") != authored_at:
                next_metadata = dict(metadata)
                next_metadata["authored_at"] = authored_at
                pending_ids.append(drawer_id)
                pending_metas.append(next_metadata)
                if len(pending_ids) >= BATCH:
                    flush()
        offset += len(ids)
    flush()
    return {
        "scanned_drawers": scanned,
        "pending_drawers": updated,
        "resolved_sources": sum(1 for value in authored_cache.values() if value),
        "unresolved_sources": len(unresolved),
        "applied": apply,
    }


def _is_tool_result_source(source_file: str) -> bool:
    normalized = source_file.replace("\\", "/").casefold()
    name = Path(source_file).name
    return (
        "/tool-results/" in normalized
        or "preview_console_logs" in name.casefold()
        or _DOM_FILE.fullmatch(name) is not None
    )


def tool_result_status(*, target_collection=None) -> dict:
    target_palace = mempalace_compat.palace_path()
    drawers = target_collection or mempalace_compat.collection(target_palace)
    sources: dict[str, int] = {}
    scanned = offset = 0
    while True:
        result = drawers.get(include=["metadatas"], limit=PAGE, offset=offset)
        ids = result.get("ids") or []
        if not ids:
            break
        for metadata in result.get("metadatas") or []:
            scanned += 1
            source_file = str((metadata or {}).get("source_file") or "")
            if source_file and _is_tool_result_source(source_file):
                sources[source_file] = sources.get(source_file, 0) + 1
        offset += len(ids)
    ordered = sorted(sources.items(), key=lambda item: (-item[1], item[0]))
    return {
        "scanned_drawers": scanned,
        "pending_drawers": sum(sources.values()),
        "pending_sources": len(sources),
        "sources": [source for source, _count in ordered],
        "samples": [
            {"source_path": source, "drawer_count": count}
            for source, count in ordered[:8]
        ],
    }


def plan() -> dict:
    with _maintenance_lock:
        return {
            "mempalace_version": mempalace_compat.ensure_compatible(),
            "authored_at": authored_at_status(),
            "tool_results": tool_result_status(),
            "backup_required": True,
        }


def _directory_size(path: Path) -> int:
    total = 0
    for item in path.rglob("*"):
        try:
            if item.is_file():
                total += item.stat().st_size
        except OSError:
            continue
    return total


def _sqlite_signature(palace: Path):
    sqlite_path = palace / "chroma.sqlite3"
    stat = sqlite_path.stat()
    return stat.st_mtime_ns, stat.st_size


def create_backup(reason: str) -> Path:
    palace = Path(mempalace_compat.palace_path()).expanduser().resolve()
    if not palace.is_dir():
        raise RuntimeError(f"Palace directory is unavailable: {palace}")
    size = _directory_size(palace)
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(BACKUP_ROOT).free
    if free < max(256 * 1024 * 1024, int(size * 1.15)):
        raise RuntimeError(
            f"Not enough free space for a verified palace backup ({size} bytes required)."
        )
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = (BACKUP_ROOT / f"{timestamp}-{reason}").resolve()
    if target.exists():
        raise RuntimeError(f"Backup target already exists: {target}")
    before = _sqlite_signature(palace)
    shutil.copytree(palace, target)
    after = _sqlite_signature(palace)
    if before != after:
        shutil.rmtree(target)
        raise RuntimeError("The palace changed during backup. Close other writers and try again.")
    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "reason": reason,
        "source": str(palace),
        "mempalace_version": mempalace_compat.installed_version(),
        "size_bytes": size,
    }
    (target / "memolith-backup.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return target


def apply(actions: list[str], *, confirmed: bool) -> dict:
    allowed = {"authored_at", "tool_results"}
    selected = list(dict.fromkeys(actions))
    if not confirmed:
        raise ValueError("Maintenance changes require explicit confirmation.")
    if not selected or any(action not in allowed for action in selected):
        raise ValueError("No supported maintenance action was selected.")
    if sync_manager.sync_is_active():
        raise RuntimeError("A source sync is active. Wait for it to finish before maintenance.")

    with _maintenance_lock:
        backup = create_backup("-".join(selected))
        result: dict = {"backup_path": str(backup), "actions": {}}
        if "authored_at" in selected:
            result["actions"]["authored_at"] = authored_at_status(apply=True)
        if "tool_results" in selected:
            cleanup = tool_result_status()
            deleted_sources = 0
            for source_file in cleanup["sources"]:
                mempalace_compat.delete_by_source(source_file, dry_run=False)
                deleted_sources += 1
            result["actions"]["tool_results"] = {
                "deleted_sources": deleted_sources,
                "deleted_drawers_planned": cleanup["pending_drawers"],
            }
        return result
