"""The single compatibility boundary between Memolith and MemPalace."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
from typing import Any

REQUIRED_VERSION = "3.6.0"


class MemPalaceCompatibilityError(RuntimeError):
    pass


def installed_version() -> str:
    try:
        return version("mempalace")
    except PackageNotFoundError:
        return "not-installed"


def ensure_compatible() -> str:
    current = installed_version()
    if current != REQUIRED_VERSION:
        raise MemPalaceCompatibilityError(
            f"Memolith requires MemPalace {REQUIRED_VERSION}; found {current}."
        )
    return current


def palace_path() -> str:
    ensure_compatible()
    from mempalace.config import MempalaceConfig

    return MempalaceConfig().palace_path


def wing_room_counts(target_palace: str, collection_name: str = "mempalace_drawers"):
    """Return the private SQLite aggregate behind one tested boundary."""
    ensure_compatible()
    from mempalace.backends.chroma import _sqlite_wing_room_counts

    return _sqlite_wing_room_counts(target_palace, collection_name)


def collection(
    target_palace: str,
    collection_name: str = "mempalace_drawers",
    *,
    create: bool = False,
):
    ensure_compatible()
    from mempalace.palace import get_collection

    return get_collection(target_palace, collection_name, create=create)


def search(
    *,
    query: str,
    target_palace: str,
    wing: str | None = None,
    room: str | None = None,
    source_file: str | None = None,
    n_results: int = 20,
    max_distance: float = 0.0,
    collection_name: str | None = None,
    lexical_only: bool = False,
) -> dict:
    """Use the public search function, including its public BM25 route."""
    ensure_compatible()
    from mempalace.searcher import search_memories

    return search_memories(
        query=query,
        palace_path=target_palace,
        wing=wing,
        room=room,
        source_file=source_file,
        n_results=n_results,
        max_distance=max_distance,
        vector_disabled=lexical_only,
        candidate_strategy="vector" if lexical_only else "union",
        collection_name=collection_name,
    )


def submit_mine_job(
    source: str,
    agent: str,
    *,
    target_palace: str,
    timeout: float = 1800,
) -> dict[str, Any]:
    ensure_compatible()
    from mempalace.daemon import submit_job

    return submit_job(
        "mine",
        {"source": source, "mode": "convos", "agent": agent},
        palace_path=target_palace,
        dedupe_key=f"mine:{source}:convos",
        wait=True,
        auto_start=True,
        timeout=timeout,
    )


def mine_conversations(
    source: str,
    *,
    target_palace: str,
    wing: str,
    dry_run: bool = False,
):
    """Compatibility wrapper for the one-shot archive import utility."""
    ensure_compatible()
    from mempalace.convo_miner import mine_convos

    return mine_convos(
        source,
        palace_path=target_palace,
        wing=wing,
        dry_run=dry_run,
    )


def delete_by_source(source_file: str, *, dry_run: bool = True):
    """Route cleanup through MemPalace so derived indexes stay consistent."""
    ensure_compatible()
    from mempalace.mcp_server import tool_delete_by_source

    return tool_delete_by_source(source_file, dry_run=dry_run)


def extract_authored_at(source_file: str):
    ensure_compatible()
    from mempalace.convo_miner import _extract_authored_at

    return _extract_authored_at(source_file)
