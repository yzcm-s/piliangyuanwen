from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read-only sample of remote reconciliation for unresolved website submissions."
    )
    parser.add_argument("--per-account", type=int, default=1)
    return parser.parse_args()


def sanitized_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        key: row.get(key)
        for key in (
            "book_id",
            "source_book_id",
            "version",
            "status",
            "confirmed",
            "reason",
            "error",
            "remote_ids",
            "checked_remote_ids",
            "expected_contract",
            "remote_contracts",
        )
        if row.get(key) not in (None, "", [])
    }


def main_cli() -> int:
    args = parse_args()
    limit = max(1, int(args.per_account or 1))
    candidates = main.site_submit_unknown_candidates(limit=10000, force=True)
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = collections.defaultdict(list)
    for candidate in candidates:
        key = (main.clean_cell(candidate.get("owner_key")), main.clean_cell(candidate.get("target_key")))
        if len(grouped[key]) < limit:
            grouped[key].append(candidate)

    accounts = []
    for (owner_key, target_key), items in grouped.items():
        cfg = dict(items[0].get("cfg") or {})
        payload_items = [
            {key: value for key, value in item.items() if key not in {"cfg", "current"}}
            for item in items
        ]
        code, _lines, parsed = main.run_site_submit_helper(
            {"settings": cfg, "task": {}, "files": [], "upload_items": payload_items},
            "--reconcile",
        )
        rows = [
            sanitized_row(dict(item))
            for item in main.normalize_items((parsed or {}).get("item_results"))
            if isinstance(item, dict)
        ]
        accounts.append(
            {
                "owner_key": owner_key,
                "target_key": target_key,
                "exit_code": code,
                "rows": rows,
                "error": main.clean_cell((parsed or {}).get("error")),
            }
        )
    status_counts = collections.Counter(
        main.clean_cell(row.get("status")) or "missing"
        for account in accounts
        for row in account.get("rows") or []
    )
    print(
        json.dumps(
            {
                "read_only": True,
                "candidate_count": len(candidates),
                "account_count": len(accounts),
                "status_counts": dict(status_counts),
                "accounts": accounts,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
