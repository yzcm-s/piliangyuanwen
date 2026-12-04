from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Callable


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


def run_step(name: str, operation: Callable[[], Any]) -> None:
    started = time.monotonic()
    result = operation()
    elapsed = time.monotonic() - started
    summary = result if isinstance(result, dict) else {"result": str(result)}
    print(json.dumps({"step": name, "seconds": round(elapsed, 3), "result": summary}, ensure_ascii=False), flush=True)


def main_cli() -> int:
    steps: list[tuple[str, Callable[[], Any]]] = [
        ("process_job_index", main.rebuild_process_job_index),
        ("owner_cleanup", main.self_heal_current_owner_process_jobs),
        ("process_jobs", lambda: main.repair_stale_process_jobs(include_all_owners=True)),
        ("ai_service", main.migrate_ai_service_waiting_states),
        ("book_names", main.repair_bookid_book_names),
        ("success_confirmations", main.repair_site_submit_success_confirmations),
        ("success_history", main.repair_site_submit_success_history),
        ("submission_manifests", main.recover_stale_submission_manifests),
        ("stale_site_submit", main.repair_stale_site_submit_submitting_records),
        ("queue_consistency", main.migrate_queue_status_consistency),
    ]
    for name, operation in steps:
        run_step(name, operation)
    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
