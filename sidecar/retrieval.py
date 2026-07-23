"""Adaptive retrieval shared by the Memolith UI and future MCP entry points.

MemPalace's default search starts from vector candidates.  That is a good
default for sentence-like questions, but it can miss exact project/entity
names entirely. Short entity queries use the palace's exact lexical index and
then collapse repeated chunks into conversation-level results.
"""

from __future__ import annotations

import re
from collections import OrderedDict
from pathlib import Path


_TOKEN_RE = re.compile(r"[\w.-]+", re.UNICODE)
_BASE64_RE = re.compile(r"^[A-Za-z0-9+/=\s]{120,}$")
_WORDISH_RE = re.compile(r"[^\W_]+", re.UNICODE)
_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


def is_entity_query(query: str) -> bool:
    """Return True for compact project, product, repository, or person names."""
    tokens = [token for token in _TOKEN_RE.findall(query) if token.strip(".-_")]
    return 1 <= len(tokens) <= 2 and len(query.strip()) >= 3


def _is_low_signal(result: dict) -> bool:
    text = (result.get("text") or "").strip()
    source_path = (result.get("source_path") or "").casefold()
    source_file = (result.get("source_file") or "").casefold()

    # Browser/preview tool payloads are transport artifacts, not conversation
    # memories.  Their compressed/base64 bodies can accidentally sit close to
    # short query embeddings and overwhelm the vector candidate set.
    if "\\tool-results\\" in source_path and (
        source_file.startswith("mcp-") or "preview_console_logs" in source_file
    ):
        return True
    if re.match(r"^dom_\d+\.txt$", source_file):
        return True
    if "mempalace mine — conversations" in text.casefold():
        return True
    if not text:
        return True
    compact = "".join(text.split())
    if len(compact) >= 120 and _BASE64_RE.fullmatch(text):
        return True
    if len(compact) >= 160:
        word_chars = sum(character.isalpha() for character in compact)
        separators = sum(character.isspace() for character in text)
        if word_chars / len(compact) < 0.42 and separators / len(text) < 0.025:
            return True
    return False


def _conversation_key(result: dict) -> str:
    source_path = result.get("source_path") or result.get("source_file") or ""
    path = Path(source_path)
    # Cursor exports frequently contain both UUID.txt and UUID.jsonl for the
    # same conversation, sometimes under two staging roots. Treat them as one
    # card while keeping ordinary same-named files in different folders apart.
    if _UUID_RE.fullmatch(path.stem):
        return path.stem.casefold()
    return str(path.with_suffix("")).casefold()


def _preview_quality(result: dict, query: str) -> float:
    text = (result.get("text") or "").strip()
    folded = text.casefold()
    query_folded = query.casefold()
    score = 0.0
    if query_folded in folded:
        score += 5.0
    if text.startswith(("# ", "## ", "> <user_query>", "USER:", "ASSISTANT:")):
        score += 2.0
    if 30 <= len(text) <= 900:
        score += 1.0
    if len(_WORDISH_RE.findall(text)) >= 6:
        score += 1.0
    score -= min(text.count("node_modules") * 0.45, 4.0)
    score -= min(text.count("→") * 0.18, 3.0)
    return score


def _diversify(results: list[dict], query: str, limit: int) -> list[dict]:
    groups: OrderedDict[str, dict] = OrderedDict()
    quality: dict[str, float] = {}

    for result in results:
        if _is_low_signal(result):
            continue
        key = _conversation_key(result)
        current_quality = _preview_quality(result, query)
        if key not in groups:
            groups[key] = result
            quality[key] = current_quality
        elif current_quality > quality[key]:
            # Preserve the group's original rank but show its most readable,
            # query-bearing drawer as the card/MCP excerpt.
            groups[key] = result
            quality[key] = current_quality

    return list(groups.values())[:limit]


def search_memories_adaptive(
    *,
    query: str,
    palace_path: str,
    n_results: int = 20,
    wing: str | None = None,
    room: str | None = None,
    source_file: str | None = None,
    max_distance: float = 0.0,
    collection_name: str | None = None,
) -> dict:
    """Search MemPalace with exact-name recall for short entity queries."""
    import mempalace_compat

    entity_mode = is_entity_query(query)
    # Entity searches are explicitly recall-oriented: a project can span many
    # IDEs and dozens of archived sessions. Exact lexical retrieval is both
    # more correct here and avoids loading the embedding model for a query
    # whose spelling is already the strongest signal.
    candidate_count = min(300, max(200, n_results * 8)) if entity_mode else n_results
    if entity_mode:
        result = mempalace_compat.search(
            query=query,
            target_palace=palace_path,
            wing=wing,
            room=room,
            source_file=source_file,
            n_results=candidate_count,
            collection_name=collection_name,
            lexical_only=True,
        )
    else:
        result = mempalace_compat.search(
            query=query,
            target_palace=palace_path,
            wing=wing,
            room=room,
            source_file=source_file,
            n_results=candidate_count,
            max_distance=max_distance,
            collection_name=collection_name,
        )
    if result.get("error"):
        return result

    result["results"] = _diversify(result.get("results", []), query, n_results)
    result["retrieval_mode"] = "entity_exact" if entity_mode else "semantic"
    result["candidate_count"] = candidate_count
    return result
