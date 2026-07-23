#!/usr/bin/env python3
"""
Similarity-graph computation for Memolith's hierarchical drill-down view.

Not provided by mempalace itself (palace_graph.py builds a room-tag graph,
hallways.py does entity co-occurrence, knowledge_graph.py does temporal
triples -- none of these are embedding-based drawer/wing/room similarity).

Three levels, each cheap enough to compute on demand for a personal-size
palace (tens of wings, tens of rooms per wing, hundreds of drawers per room):

  compute_wing_graph()   -- nodes = wings, edges = wing-centroid similarity
  compute_room_graph()   -- nodes = rooms within one wing, same centroid idea
  compute_drawer_graph() -- nodes = drawers within one (wing, room), real
                            embedding nearest-neighbor edges (brute-force,
                            fine at this scale -- no need for ChromaDB's HNSW)
"""

import numpy as np

from cache_utils import get_cached_or_compute, invalidate_cache, slug as _slug  # noqa: F401 -- invalidate_cache re-exported for server.py


def _centroid(embeddings: list) -> np.ndarray:
    arr = np.array(embeddings, dtype=np.float32)
    centroid = arr.mean(axis=0)
    norm = np.linalg.norm(centroid)
    if norm > 0:
        centroid = centroid / norm
    return centroid


def _top_k_edges(labels: list, centroids: dict, top_k: int, min_similarity: float) -> list:
    """Top-k nearest neighbor edges by cosine similarity between centroid vectors, deduplicated."""
    seen_pairs = set()
    edges = []
    for label_a in labels:
        if label_a not in centroids:
            continue
        sims = []
        for label_b in labels:
            if label_b == label_a or label_b not in centroids:
                continue
            sim = float(np.dot(centroids[label_a], centroids[label_b]))
            sims.append((label_b, sim))
        sims.sort(key=lambda x: -x[1])
        for label_b, sim in sims[:top_k]:
            if sim < min_similarity:
                continue
            pair = frozenset((label_a, label_b))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            edges.append({"source": label_a, "target": label_b, "weight": sim})
    return edges


def compute_wing_graph(palace_path: str, wing_room_counts: dict, sample_size: int = 200, top_k: int = 3) -> dict:
    import mempalace_compat

    collection = mempalace_compat.collection(palace_path)
    wings = list(wing_room_counts.keys())

    centroids = {}
    for wing in wings:
        result = collection.get(where={"wing": wing}, limit=sample_size, include=["embeddings"])
        embeddings = result.get("embeddings")
        if embeddings is None or len(embeddings) == 0:
            continue
        centroids[wing] = _centroid(embeddings)

    nodes = [
        {
            "id": wing,
            "label": wing,
            "size": float(sum(rooms.values())),
            "kind": "wing",
            "meta": {"rooms": len(rooms)},
        }
        for wing, rooms in wing_room_counts.items()
    ]
    edges = _top_k_edges(wings, centroids, top_k, min_similarity=0.2)
    return {"nodes": nodes, "edges": edges}


def compute_room_graph(palace_path: str, wing: str, room_counts: dict, sample_size: int = 200, top_k: int = 3) -> dict:
    import mempalace_compat

    collection = mempalace_compat.collection(palace_path)
    rooms = list(room_counts.keys())

    centroids = {}
    for room in rooms:
        result = collection.get(
            where={"$and": [{"wing": wing}, {"room": room}]}, limit=sample_size, include=["embeddings"]
        )
        embeddings = result.get("embeddings")
        if embeddings is None or len(embeddings) == 0:
            continue
        centroids[room] = _centroid(embeddings)

    nodes = [
        {"id": room, "label": room, "size": float(count), "kind": "room", "meta": {"wing": wing}}
        for room, count in room_counts.items()
    ]
    edges = _top_k_edges(rooms, centroids, top_k, min_similarity=0.2)
    return {"nodes": nodes, "edges": edges}


def compute_drawer_graph(palace_path: str, wing: str, room: str, limit: int = 300, top_k: int = 6) -> dict:
    import mempalace_compat

    collection = mempalace_compat.collection(palace_path)
    result = collection.get(
        where={"$and": [{"wing": wing}, {"room": room}]},
        limit=limit,
        include=["embeddings", "documents", "metadatas"],
    )
    ids = result.get("ids", [])
    embeddings = result.get("embeddings")
    documents = result.get("documents", [])
    metadatas = result.get("metadatas", [])

    if embeddings is None or len(embeddings) == 0:
        return {"nodes": [], "edges": []}

    arr = np.array(embeddings, dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms[norms == 0] = 1
    normed = arr / norms
    sim_matrix = normed @ normed.T

    nodes = []
    for i, drawer_id in enumerate(ids):
        preview = (documents[i] or "")[:120] if i < len(documents) else ""
        meta = metadatas[i] if i < len(metadatas) and metadatas[i] else {}
        nodes.append(
            {
                "id": drawer_id,
                "label": preview,
                "size": 1.0,
                "kind": "drawer",
                # Stored drawer metadata key is "source_file" (holds the FULL path despite the
                # name -- search_memories() itself relabels this to "source_path" in its output).
                "meta": {"index": i, "source_path": meta.get("source_file")},
            }
        )

    edges = []
    seen_pairs = set()
    n = len(ids)
    for i in range(n):
        sims = [(j, sim_matrix[i, j]) for j in range(n) if j != i]
        sims.sort(key=lambda x: -x[1])
        for j, sim in sims[:top_k]:
            if sim < 0.3:
                continue
            pair = frozenset((i, j))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            edges.append({"source": ids[i], "target": ids[j], "weight": float(sim)})

    return {"nodes": nodes, "edges": edges}


def get_wing_graph(palace_path: str, wing_room_counts: dict, force: bool = False) -> dict:
    return get_cached_or_compute(
        "wings",
        lambda: compute_wing_graph(palace_path, wing_room_counts),
        force=force,
        allow_stale=True,
    )


def get_room_graph(palace_path: str, wing: str, room_counts: dict, force: bool = False) -> dict:
    return get_cached_or_compute(
        f"rooms_{_slug(wing)}",
        lambda: compute_room_graph(palace_path, wing, room_counts),
        force=force,
        allow_stale=True,
    )


def get_drawer_graph(palace_path: str, wing: str, room: str, force: bool = False) -> dict:
    return get_cached_or_compute(
        f"drawers_{_slug(wing)}_{_slug(room)}",
        lambda: compute_drawer_graph(palace_path, wing, room),
        force=force,
        allow_stale=True,
    )
