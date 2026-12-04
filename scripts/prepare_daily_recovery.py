from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build or apply the local-only daily recovery inventory. This command never uploads files."
    )
    parser.add_argument("--date", default=main.today_str(), help="Task push date (YYYY-MM-DD).")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Import confirmed receipts, invalidate stale preflight errors, and persist the inventory.",
    )
    return parser.parse_args()


def main_cli() -> int:
    args = parse_args()
    if args.apply:
        result = main.prepare_daily_recovery(args.date)
        inventory = result["inventory"]
        summary = {
            "mode": "applied_local_only",
            "target_date": result["target_date"],
            "task_count": result["task_count"],
            "counts": inventory["counts"],
            "inventory_path": inventory.get("inventory_path", ""),
            "confirmed_history_added": result["history"].get("added", 0),
            "stale_preflight_cleared": result["preflight"].get("cleared_versions", 0),
        }
    else:
        inventory = main.build_daily_recovery_inventory(args.date, persist=False)
        summary = {
            "mode": "preview",
            "target_date": inventory["target_date"],
            "task_count": inventory["task_count"],
            "counts": inventory["counts"],
        }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
