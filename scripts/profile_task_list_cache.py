from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


def timed(operation):
    started = time.perf_counter()
    result = operation()
    return result, round((time.perf_counter() - started) * 1000, 2)


def main_cli() -> int:
    parser = argparse.ArgumentParser(description="Profile cold, hot, and one-row task-list cache paths.")
    parser.add_argument("--book-id", required=True, help="A task whose owner should be profiled.")
    parser.add_argument("--scope", choices=("default", "date"), default="default")
    parser.add_argument("--date", default="")
    parser.add_argument("--query", default="")
    args = parser.parse_args()

    book_id = main.safe_book_id(args.book_id)
    meta = main.read_meta(book_id)
    if not meta:
        raise SystemExit(f"task not found: {book_id}")
    index_started = time.perf_counter()
    index_result = main.rebuild_task_queue_index()
    index_ms = round((time.perf_counter() - index_started) * 1000, 2)

    def profile() -> dict[str, object]:
        main.invalidate_task_list_cache()
        cold, cold_ms = timed(lambda: main.list_tasks(args.scope, args.date, args.query))
        hot, hot_ms = timed(lambda: main.list_tasks(args.scope, args.date, args.query))
        main.invalidate_task_list_cache(meta)
        row_warm, row_warm_ms = timed(lambda: main.list_tasks(args.scope, args.date, args.query))
        main.invalidate_task_list_row_cache(book_id)
        main.invalidate_task_list_cache(meta, book_id)
        patched, patched_ms = timed(lambda: main.list_tasks(args.scope, args.date, args.query))
        return {
            "owner": main.current_owner_type_and_id(),
            "startup_index": index_result,
            "startup_index_ms": index_ms,
            "rows": len(cold),
            "cold_ms": cold_ms,
            "hot_ms": hot_ms,
            "row_warm_rebuild_ms": row_warm_ms,
            "one_row_patch_ms": patched_ms,
            "hot_equal": hot == cold,
            "row_warm_equal": row_warm == cold,
            "patch_equal": patched == cold,
        }

    result = main.run_in_task_access_context(book_id, profile)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["hot_equal"] and result["row_warm_equal"] and result["patch_equal"] else 1


if __name__ == "__main__":
    raise SystemExit(main_cli())
