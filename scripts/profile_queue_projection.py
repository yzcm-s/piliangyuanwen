from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


def main_cli() -> int:
    parser = argparse.ArgumentParser(description="Compare the queue polling projection with the legacy full scan.")
    parser.add_argument("--book-id", required=True, help="Any task owned by the user to profile.")
    args = parser.parse_args()
    started = time.perf_counter()
    index_result = main.rebuild_task_queue_index()
    index_ms = (time.perf_counter() - started) * 1000

    def compare() -> dict[str, object]:
        started_exact = time.perf_counter()
        exact = main.queued_task_ids(limit=10000, auto_queue=False)
        exact_ms = (time.perf_counter() - started_exact) * 1000
        started_projected = time.perf_counter()
        projected = [
            str(item.get("id") or "")
            for item in main.visible_task_queue_index_entries()
            if item.get("waiting") is True
        ]
        projected_ms = (time.perf_counter() - started_projected) * 1000
        return {
            "exact_count": len(exact),
            "projected_count": len(projected),
            "missing": sorted(set(exact) - set(projected))[:50],
            "extra": sorted(set(projected) - set(exact))[:50],
            "exact_ms": round(exact_ms, 2),
            "projected_ms": round(projected_ms, 2),
        }

    result = main.run_in_task_access_context(args.book_id, compare)
    print(json.dumps({"index": index_result, "index_ms": round(index_ms, 2), **result}, ensure_ascii=False, indent=2))
    return 0 if not result["missing"] and not result["extra"] else 1


if __name__ == "__main__":
    raise SystemExit(main_cli())
