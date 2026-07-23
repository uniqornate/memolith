from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SIDECAR = Path(__file__).resolve().parents[1]
if str(SIDECAR) not in sys.path:
    sys.path.insert(0, str(SIDECAR))

import maintenance


class FakeCollection:
    def __init__(self, records: list[tuple[str, dict]]):
        self.records = records
        self.updates: list[tuple[list[str], list[dict]]] = []

    def get(self, *, include, limit, offset, where=None):
        records = self.records
        if where:
            records = [
                record
                for record in records
                if all(record[1].get(key) == value for key, value in where.items())
            ]
        page = records[offset : offset + limit]
        return {
            "ids": [record[0] for record in page],
            "metadatas": [record[1] for record in page],
        }

    def update(self, *, ids, metadatas):
        self.updates.append((list(ids), list(metadatas)))


class MaintenanceTests(unittest.TestCase):
    def test_authored_at_dry_run_does_not_write(self):
        collection = FakeCollection(
            [
                ("one", {"ingest_mode": "convos", "source_file": "session.jsonl"}),
                (
                    "two",
                    {
                        "ingest_mode": "convos",
                        "source_file": "session.jsonl",
                        "authored_at": "2026-01-01T00:00:00+00:00",
                    },
                ),
                ("three", {"ingest_mode": "files", "source_file": "note.md"}),
            ]
        )
        transcript = Path("C:/fixtures/session.jsonl")
        with (
            patch.object(maintenance, "_session_roots", return_value=[]),
            patch.object(
                maintenance,
                "_index_transcripts",
                return_value={"session.jsonl": transcript},
            ),
            patch.object(
                maintenance.mempalace_compat,
                "extract_authored_at",
                return_value="2026-01-01T00:00:00+00:00",
            ),
        ):
            result = maintenance.authored_at_status(
                apply=False, target_collection=collection
            )

        self.assertEqual(result["scanned_drawers"], 2)
        self.assertEqual(result["pending_drawers"], 1)
        self.assertFalse(result["applied"])
        self.assertEqual(collection.updates, [])

    def test_authored_at_apply_updates_only_pending_metadata(self):
        collection = FakeCollection(
            [("one", {"ingest_mode": "convos", "source_file": "session.jsonl"})]
        )
        with (
            patch.object(maintenance, "_session_roots", return_value=[]),
            patch.object(
                maintenance,
                "_index_transcripts",
                return_value={"session.jsonl": Path("C:/fixtures/session.jsonl")},
            ),
            patch.object(
                maintenance.mempalace_compat,
                "extract_authored_at",
                return_value="2026-04-03T10:15:00+00:00",
            ),
        ):
            result = maintenance.authored_at_status(
                apply=True, target_collection=collection
            )

        self.assertEqual(result["pending_drawers"], 1)
        self.assertTrue(result["applied"])
        self.assertEqual(collection.updates[0][0], ["one"])
        self.assertEqual(
            collection.updates[0][1][0]["authored_at"],
            "2026-04-03T10:15:00+00:00",
        )

    def test_tool_result_plan_is_narrow_and_source_based(self):
        collection = FakeCollection(
            [
                ("one", {"source_file": "C:/sessions/tool-results/call-1.txt"}),
                ("two", {"source_file": "C:/logs/preview_console_logs-1.txt"}),
                ("three", {"source_file": "C:/snapshots/dom_42.txt"}),
                ("four", {"source_file": "C:/chat/conversation.jsonl"}),
            ]
        )
        result = maintenance.tool_result_status(target_collection=collection)
        self.assertEqual(result["scanned_drawers"], 4)
        self.assertEqual(result["pending_drawers"], 3)
        self.assertEqual(result["pending_sources"], 3)
        self.assertNotIn("C:/chat/conversation.jsonl", result["sources"])

    def test_apply_requires_confirmation_and_idle_sync(self):
        with self.assertRaisesRegex(ValueError, "explicit confirmation"):
            maintenance.apply(["authored_at"], confirmed=False)

        with patch.object(maintenance.sync_manager, "sync_is_active", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "source sync is active"):
                maintenance.apply(["authored_at"], confirmed=True)

    def test_apply_creates_backup_before_changes(self):
        events: list[str] = []

        def backup(_reason):
            events.append("backup")
            return Path("C:/backups/test")

        def authored(*, apply=False, target_collection=None):
            events.append("authored")
            return {"pending_drawers": 1, "applied": apply}

        with (
            patch.object(maintenance.sync_manager, "sync_is_active", return_value=False),
            patch.object(maintenance, "create_backup", side_effect=backup),
            patch.object(maintenance, "authored_at_status", side_effect=authored),
        ):
            result = maintenance.apply(["authored_at"], confirmed=True)

        self.assertEqual(events, ["backup", "authored"])
        self.assertEqual(result["backup_path"], "C:\\backups\\test")

    def test_backup_copies_palace_and_writes_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            palace = root / "palace"
            backups = root / "backups"
            palace.mkdir()
            (palace / "chroma.sqlite3").write_bytes(b"sqlite fixture")
            (palace / "payload.bin").write_bytes(b"payload")
            with (
                patch.object(maintenance, "BACKUP_ROOT", backups),
                patch.object(
                    maintenance.mempalace_compat,
                    "palace_path",
                    return_value=str(palace),
                ),
                patch.object(
                    maintenance.mempalace_compat,
                    "installed_version",
                    return_value="3.6.0",
                ),
                patch.object(
                    maintenance.shutil,
                    "disk_usage",
                    return_value=maintenance.shutil._ntuple_diskusage(
                        1024**3, 0, 1024**3
                    ),
                ),
            ):
                target = maintenance.create_backup("contract-test")

            self.assertEqual((target / "payload.bin").read_bytes(), b"payload")
            manifest = json.loads(
                (target / "memolith-backup.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["mempalace_version"], "3.6.0")
            self.assertEqual(manifest["reason"], "contract-test")


if __name__ == "__main__":
    unittest.main()
