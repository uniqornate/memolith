from __future__ import annotations

import inspect
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SIDECAR = Path(__file__).resolve().parents[1]
if str(SIDECAR) not in sys.path:
    sys.path.insert(0, str(SIDECAR))

import mempalace_compat


class MemPalaceCompatibilityTests(unittest.TestCase):
    def test_installed_release_matches_contract(self):
        self.assertEqual(mempalace_compat.ensure_compatible(), "3.6.0")

    def test_public_search_contract_is_present(self):
        from mempalace.searcher import search_memories

        parameters = inspect.signature(search_memories).parameters
        for name in (
            "query",
            "palace_path",
            "wing",
            "room",
            "source_file",
            "n_results",
            "max_distance",
            "vector_disabled",
            "candidate_strategy",
            "collection_name",
        ):
            self.assertIn(name, parameters)

    def test_lexical_search_is_routed_through_public_api(self):
        expected = {"results": []}
        with patch("mempalace.searcher.search_memories", return_value=expected) as search:
            result = mempalace_compat.search(
                query="PolyMono",
                target_palace="test-palace",
                lexical_only=True,
                n_results=7,
            )

        self.assertIs(result, expected)
        kwargs = search.call_args.kwargs
        self.assertTrue(kwargs["vector_disabled"])
        self.assertEqual(kwargs["candidate_strategy"], "vector")
        self.assertEqual(kwargs["n_results"], 7)

    def test_semantic_search_uses_union_candidates(self):
        with patch("mempalace.searcher.search_memories", return_value={} ) as search:
            mempalace_compat.search(query="project history", target_palace="test-palace")

        kwargs = search.call_args.kwargs
        self.assertFalse(kwargs["vector_disabled"])
        self.assertEqual(kwargs["candidate_strategy"], "union")

    def test_private_contracts_exist_only_behind_boundary(self):
        from mempalace.backends.chroma import _sqlite_wing_room_counts
        from mempalace.convo_miner import _extract_authored_at

        self.assertTrue(callable(_sqlite_wing_room_counts))
        self.assertTrue(callable(_extract_authored_at))


if __name__ == "__main__":
    unittest.main()
