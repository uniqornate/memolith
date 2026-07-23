#!/usr/bin/env python3
"""One-shot ChatGPT export -> mempalace staging -> mine (dedup by conversation id)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIDECAR = ROOT / "sidecar"
if str(SIDECAR) not in sys.path:
    sys.path.insert(0, str(SIDECAR))

import mempalace_compat

ARCHIVE_DEFAULT = Path.home() / "Downloads" / "chatgpt-export"
STAGING_DEFAULT = Path.home() / ".mempalace_staging" / "chatgpt_history"


def load_archive_ids(archive_dir: Path) -> dict[str, dict]:
    conversations: dict[str, dict] = {}
    for path in sorted(archive_dir.glob("conversations-*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            continue
        for conv in data:
            if not isinstance(conv, dict):
                continue
            conv_id = conv.get("id") or conv.get("conversation_id")
            if conv_id:
                conversations[str(conv_id)] = conv
    return conversations


def stage_new_conversations(
    archive_dir: Path,
    staging_dir: Path,
    *,
    dry_run: bool = False,
) -> tuple[int, int, int]:
    staging_dir.mkdir(parents=True, exist_ok=True)
    archive = load_archive_ids(archive_dir)
    staged_ids = {p.stem for p in staging_dir.glob("*.json")}

    written = 0
    skipped_existing = 0
    for conv_id, conv in sorted(archive.items()):
        out_path = staging_dir / f"{conv_id}.json"
        if conv_id in staged_ids and out_path.exists():
            skipped_existing += 1
            continue
        if not dry_run:
            out_path.write_text(json.dumps(conv, ensure_ascii=False), encoding="utf-8")
        written += 1

    return len(archive), skipped_existing, written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=ARCHIVE_DEFAULT)
    parser.add_argument("--staging", type=Path, default=STAGING_DEFAULT)
    parser.add_argument("--stage-only", action="store_true")
    parser.add_argument("--mine-only", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--wing", default="chatgpt_history")
    args = parser.parse_args()

    if not args.mine_only:
        total, skipped, written = stage_new_conversations(
            args.archive, args.staging, dry_run=args.dry_run
        )
        print(f"Archive conversations: {total}")
        print(f"Already staged (skipped): {skipped}")
        print(f"Newly staged: {written}")
        if args.dry_run:
            print("Dry run — no files written.")
            return 0

    if args.stage_only:
        return 0

    palace_path = mempalace_compat.palace_path()
    print(f"\nMining {args.staging} -> palace {palace_path} (wing={args.wing})")
    mempalace_compat.mine_conversations(
        str(args.staging),
        target_palace=palace_path,
        wing=args.wing,
        dry_run=args.dry_run,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
