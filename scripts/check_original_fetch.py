from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read-only original-source API check for one or more tasks.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--task-id", action="append")
    source.add_argument("--date", help="Check incomplete tasks from this recovery date.")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--summary-only", action="store_true")
    return parser.parse_args()


def check_task(task_id: str) -> dict[str, Any]:
    task_id = main.safe_book_id(task_id)
    meta = main.read_meta(task_id)
    if not meta:
        return {"task_id": task_id, "ok": False, "error": "task_not_found"}

    def in_owner_context() -> dict[str, Any]:
        current_meta = main.read_meta(task_id)
        cfg = main.app_config()
        fetch_cfg = dict(cfg.get("fetch") or {})
        endpoint = main.clean_cell(fetch_cfg.get("endpoint")) or "https://txt.121w.com/api.php"
        parsed_url = urlparse(endpoint)
        source_id = main.source_book_id_from_task_id(
            current_meta.get("source_book_id") or current_meta.get("display_book_id") or task_id
        )
        params = {
            "bookid": source_id,
            "platform": str(current_meta.get("platform_id") or ""),
            "max_txt": int(current_meta.get("max_txt") or fetch_cfg.get("default_max_txt") or 4000),
        }
        try:
            response = requests.get(endpoint, params=params, timeout=int(fetch_cfg.get("timeout_seconds") or 30))
            payload = main.fetch_payload_from_response(response)
            data = payload.get("data")
            bookinfo = payload.get("bookinfo") if isinstance(payload.get("bookinfo"), dict) else {}
            code = int(payload.get("code") or 0)
            return {
                "task_id": task_id,
                "source_book_id": source_id,
                "endpoint": f"{parsed_url.scheme}://{parsed_url.netloc}{parsed_url.path}",
                "http_status": response.status_code,
                "payload_code": code,
                "message": main.clean_cell(payload.get("msg")),
                "data_type": type(data).__name__,
                "data_chars": len(data) if isinstance(data, str) else 0,
                "bookinfo_keys": sorted(str(key) for key in bookinfo.keys()),
                "ok": response.ok and code == 200 and isinstance(data, str) and bool(data.strip()),
            }
        except Exception as exc:
            return {
                "task_id": task_id,
                "source_book_id": source_id,
                "endpoint": f"{parsed_url.scheme}://{parsed_url.netloc}{parsed_url.path}",
                "ok": False,
                "error": str(exc),
            }

    return main.run_in_task_access_context(task_id, in_owner_context)


def main_cli() -> int:
    args = parse_args()
    if args.date:
        inventory = main.build_daily_recovery_inventory(args.date, persist=False)
        ids = [
            main.safe_book_id(task.get("id"))
            for task in inventory.get("tasks") or []
            if isinstance(task, dict)
            and main.clean_cell(task.get("task_state")) != "confirmed"
            and (
                main.clean_cell(main.read_meta(task.get("id")).get("original_status")) != "done"
                or not main.text_file_has_content(main.original_path(task.get("id")))
            )
        ]
    else:
        ids = [main.safe_book_id(value) for value in args.task_id or []]
    ids = [value for index, value in enumerate(ids) if value and value not in ids[:index]]
    workers = max(1, min(int(args.workers or 1), 8, len(ids) or 1))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        rows = list(executor.map(check_task, ids))
    counts = collections.Counter(
        "ok" if row.get("ok") else f"code_{row.get('payload_code')}" if row.get("payload_code") is not None else "error"
        for row in rows
    )
    result = {
        "read_only": True,
        "ok": all(row.get("ok") for row in rows),
        "checked": len(rows),
        "counts": dict(counts),
        "available_task_ids": [row.get("task_id") for row in rows if row.get("ok")],
        "unavailable_task_ids": [row.get("task_id") for row in rows if not row.get("ok")],
    }
    if not args.summary_only:
        result["tasks"] = rows
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if all(row.get("ok") for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main_cli())
