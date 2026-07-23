#!/usr/bin/env python3
"""
Shared disk-cache envelope used by graph_builder.py and stats_builder.py.

Both modules compute expensive things (embedding similarity graphs, full
filesystem/sqlite scans across hundreds of MB) that should be computed once
and reused across requests, not recomputed per HTTP call.
"""

import json
import re
import time
from pathlib import Path

CACHE_DIR = Path(__file__).parent / "cache"
DEFAULT_MAX_AGE_SECONDS = 24 * 60 * 60  # 24h: source content changes at human-editing pace, not real-time


def slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", value)


def _cache_path(cache_key: str) -> Path:
    return CACHE_DIR / f"{cache_key}.json"


def _read_cache(cache_key: str, max_age_seconds: float) -> dict | None:
    path = _cache_path(cache_key)
    if not path.is_file():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        age = time.time() - payload.get("computed_at", 0)
        payload["stale"] = age > max_age_seconds
        return payload
    except Exception:
        return None


def _write_cache(cache_key: str, value: dict) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"computed_at": time.time(), "value": value}
    with open(_cache_path(cache_key), "w", encoding="utf-8") as f:
        json.dump(payload, f)


def get_cached_or_compute(
    cache_key: str,
    compute_fn,
    force: bool = False,
    max_age_seconds: float = DEFAULT_MAX_AGE_SECONDS,
    allow_stale: bool = False,
) -> dict:
    """
    Serve `compute_fn()`'s result from disk cache when fresh; otherwise compute
    synchronously, cache, and return. Callers that prefer responsiveness over
    freshness can set `allow_stale=True`; an explicit invalidation/force call
    remains responsible for rebuilding that value.
    """
    if not force:
        cached = _read_cache(cache_key, max_age_seconds)
        if cached is not None and (allow_stale or not cached.get("stale")):
            return cached["value"]
    value = compute_fn()
    _write_cache(cache_key, value)
    return value


def invalidate_cache(scope: str) -> int:
    """
    Delete cache files matching scope: 'all', 'wing:<name>', 'room:<wing>/<room>',
    or 'stats'. Returns count removed.
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if scope == "all":
        patterns = ["*.json"]
    elif scope == "stats":
        patterns = ["usage_stats.json"]
    elif scope.startswith("wing:"):
        wing = slug(scope.split(":", 1)[1])
        patterns = [f"rooms_{wing}.json", f"drawers_{wing}_*.json"]
    elif scope.startswith("room:"):
        wing_room = scope.split(":", 1)[1]
        wing, _, room = wing_room.partition("/")
        patterns = [f"drawers_{slug(wing)}_{slug(room)}.json"]
    else:
        patterns = []

    removed = 0
    for pattern in patterns:
        for path in CACHE_DIR.glob(pattern):
            path.unlink(missing_ok=True)
            removed += 1
    return removed
