from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import shutil
import socket
import sys
import threading
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


DEFAULT_SAMPLE_IDS = (
    "11010562080",
    "11010562092",
    "11010561631",
    "11010561780",
    "11010561783",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run selected recovery tasks synchronously while both web services and all automatic queues are frozen. "
            "Confirmed and unknown submission receipts are never retried."
        )
    )
    parser.add_argument("--date", default=main.today_str())
    parser.add_argument("--source-id", action="append", default=[], help="Source book ID; may be repeated.")
    parser.add_argument("--samples", action="store_true", help="Use the five verified incident samples.")
    parser.add_argument(
        "--all-incomplete",
        action="store_true",
        help="Process every non-confirmed task from the selected day's recovery inventory.",
    )
    parser.add_argument(
        "--owner-workers",
        type=int,
        default=1,
        help="Maximum owners processed in parallel; tasks for one owner always remain serial.",
    )
    parser.add_argument("--inspect-only", action="store_true", help="Validate and print state without changing data.")
    return parser.parse_args()


def compact_retry_schedule(meta: dict[str, Any]) -> dict[str, Any]:
    schedules = meta.get("retry_schedule") if isinstance(meta.get("retry_schedule"), dict) else {}
    result: dict[str, Any] = {}
    for stage, value in schedules.items():
        if not isinstance(value, dict):
            continue
        result[str(stage)] = {
            "attempt": int(value.get("attempt") or 0),
            "next_retry_at": main.clean_cell(value.get("next_retry_at")),
            "error": main.clean_cell(value.get("error")),
        }
    return result


def task_summary(book_id: str) -> dict[str, Any]:
    meta = main.read_meta(book_id)
    cfg = main.site_submit_config_for_task(book_id, meta)
    versions = main.task_submission_target_versions(book_id, meta, cfg=cfg)
    version_rows = []
    for version in versions:
        path = main.submit_version_path(book_id, version)
        try:
            size = path.stat().st_size if path.is_file() else 0
        except OSError:
            size = 0
        receipt = main.site_submit_history_latest_record(book_id, version, cfg=cfg, meta=meta)
        version_rows.append(
            {
                "version": version,
                "size": size,
                "confirmed": main.site_submit_history_has_confirmed(book_id, version, cfg=cfg, meta=meta),
                "unknown": main.site_submit_history_has_unknown(book_id, version, cfg=cfg, meta=meta),
                "executing": main.site_submit_history_has_executing(book_id, version, cfg=cfg, meta=meta),
                "latest_receipt": main.clean_cell(receipt.get("status")),
            }
        )
    return {
        "id": book_id,
        "source_book_id": main.source_book_id_from_task_id(meta.get("source_book_id") or book_id),
        "status": main.clean_cell(meta.get("status")),
        "queue_status": main.clean_cell(meta.get("queue_status")),
        "classify_status": main.clean_cell(meta.get("classify_status")),
        "style": main.clean_cell(meta.get("style")),
        "gender": main.clean_cell(meta.get("gender")),
        "ai_status": main.clean_cell(meta.get("ai_status")),
        "ai_generated_count": int(meta.get("ai_generated_count") or 0),
        "original_fetch_retry_count": int(meta.get("original_fetch_retry_count") or 0),
        "original_fetch_next_retry_at": main.clean_cell(meta.get("original_fetch_next_retry_at")),
        "original_fetch_last_error": main.clean_cell(meta.get("original_fetch_last_error")),
        "retry_stage": main.clean_cell(meta.get("retry_stage")),
        "retry_count": int(meta.get("retry_count") or 0),
        "next_retry_at": main.clean_cell(meta.get("next_retry_at")),
        "retry_schedule": compact_retry_schedule(meta),
        "lease_id": main.clean_cell(meta.get("queue_lease_id")),
        "versions": version_rows,
    }


def service_ports_open() -> list[int]:
    open_ports: list[int] = []
    for port in (main.LOCAL_PORT, main.PORTAL_PORT):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(0.25)
        try:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                open_ports.append(port)
        finally:
            sock.close()
    return open_ports


def resolve_task_ids(target_date: str, source_ids: list[str]) -> list[str]:
    wanted = {main.source_book_id_from_task_id(value) for value in source_ids if value}
    matches: dict[str, list[str]] = {source_id: [] for source_id in wanted}
    for book_id in main.daily_recovery_task_ids(target_date):
        meta = main.read_meta(book_id)
        source_id = main.source_book_id_from_task_id(meta.get("source_book_id") or book_id)
        if source_id in matches:
            matches[source_id].append(book_id)
    missing = sorted(source_id for source_id, ids in matches.items() if not ids)
    duplicates = {source_id: ids for source_id, ids in matches.items() if len(ids) > 1}
    if missing:
        raise RuntimeError(f"当天未找到任务：{','.join(missing)}")
    if duplicates:
        raise RuntimeError(f"同一来源书籍存在多个当天任务实例，需人工选择：{duplicates}")
    return [matches[main.source_book_id_from_task_id(source_id)][0] for source_id in source_ids]


def assert_owner_queue_frozen(book_id: str) -> None:
    def check() -> bool:
        return main.owner_auto_queue_enabled(main.app_config())

    if main.run_in_task_access_context(book_id, check):
        raise RuntimeError(f"任务所属用户的自动队列仍开启：{book_id}")


def assert_no_active_workers(book_ids: list[str]) -> None:
    if service_ports_open():
        raise RuntimeError(f"双端口服务仍在运行：{service_ports_open()}")
    if main.global_auto_queue_enabled():
        raise RuntimeError("全局自动队列仍开启")
    for book_id in book_ids:
        assert_owner_queue_frozen(book_id)
        meta = main.read_meta(book_id)
        if main.task_queue_processing_recent(meta):
            raise RuntimeError(f"任务仍持有有效处理租约：{book_id}")
        probe = main.task_processing_cross_process_lock(book_id)
        if not probe.acquire(timeout=0):
            raise RuntimeError(f"任务仍由其他进程处理：{book_id}")
        probe.release()
    for path in main.PROCESS_JOB_DIR.glob("*.json"):
        job = main.read_json(path, {}) or {}
        if not isinstance(job, dict) or main.clean_cell(job.get("status")) not in {"running", "stopping"}:
            continue
        if main.process_job_external_lock_held(job):
            raise RuntimeError(f"仍有活动处理作业：{path.stem}")


def assert_submission_holds(book_ids: list[str], target_date: str) -> dict[str, Any]:
    inventory = main.build_daily_recovery_inventory(target_date, candidate_ids=book_ids, persist=False)
    blocked: list[str] = []
    for task in inventory.get("tasks") or []:
        for version in task.get("versions") or []:
            if version.get("state") in {"unknown", "executing"}:
                blocked.append(f"{task.get('id')}/{version.get('version')}:{version.get('state')}")
    if blocked:
        raise RuntimeError(f"存在禁止自动重传的版本：{','.join(blocked)}")
    return inventory


def archive_preclassification_ai(book_id: str, target_date: str) -> dict[str, Any]:
    """Move AI files produced before a successful classification into the recovery archive."""
    meta = main.read_meta(book_id)
    if not main.meta_needs_classify(meta):
        return {"archived": False, "files": []}
    paths = [main.ai_path(book_id, index) for index in range(1, main.task_expected_ai_count(meta) + 1)]
    existing = [path for path in paths if path.is_file()]
    if not existing:
        return {"archived": False, "files": []}
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    archive_dir = main.SITE_SUBMIT_RECOVERY_DIR / target_date / "preclassification_ai" / book_id / stamp
    archive_dir.mkdir(parents=True, exist_ok=False)
    main.write_json(archive_dir / "meta_before.json", meta)
    archived: list[dict[str, Any]] = []
    for path in existing:
        # ai1/ai2 files intentionally share the task filename, so preserve
        # their parent slot in the archive name to prevent silent overwrite.
        destination = archive_dir / f"{path.parent.name}_{path.name}"
        shutil.copy2(path, destination)
        source_hash = main.site_submit_file_sha256(path) if path.stat().st_size else ""
        archive_hash = main.site_submit_file_sha256(destination) if destination.stat().st_size else ""
        if source_hash != archive_hash:
            raise RuntimeError(f"归档校验失败：{path}")
        path.unlink()
        archived.append({"source": str(path), "archive": str(destination), "size": destination.stat().st_size, "sha256": archive_hash})
    meta = main.read_meta(book_id)
    meta["ai_status"] = "waiting_classify"
    meta["ai_generated_count"] = 0
    meta["ai_generated_this_run"] = 0
    meta["ai_error"] = ""
    meta["recovery_invalidated_ai"] = {
        "at": main.now_iso(),
        "reason": "generated_before_classification_completed",
        "files": archived,
    }
    meta["updated_at"] = main.now_iso()
    main.write_meta(book_id, meta)
    main.append_log(book_id, "recovery_preclassification_ai_archived", {"files": archived})
    return {"archived": True, "directory": str(archive_dir), "files": archived}


def checkpoint_path(target_date: str) -> Path:
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    return main.SITE_SUBMIT_RECOVERY_DIR / target_date / f"controlled_recovery_{stamp}.json"


def run_one(book_id: str, target_date: str) -> dict[str, Any]:
    before = main.run_in_task_access_context(book_id, task_summary, book_id)
    archived = main.run_in_task_access_context(book_id, archive_preclassification_ai, book_id, target_date)
    result = main.run_in_task_access_context(book_id, main.retry_task, book_id)
    retry_result = dict(result.get("_retry_result") or {})
    after = main.run_in_task_access_context(book_id, task_summary, book_id)
    complete = bool(after.get("versions")) and all(
        bool(item.get("confirmed")) for item in after.get("versions") or []
    )
    return {
        "id": book_id,
        "complete": complete,
        "before": before,
        "archived_preclassification_ai": archived,
        "retry_result": retry_result,
        "after": after,
    }


def incomplete_task_ids(inventory: dict[str, Any]) -> list[str]:
    tasks = [
        item
        for item in inventory.get("tasks") or []
        if isinstance(item, dict) and main.clean_cell(item.get("task_state")) != "confirmed"
    ]

    def priority(item: dict[str, Any]) -> tuple[int, int, str]:
        states = [main.clean_cell(row.get("state")) for row in item.get("versions") or [] if isinstance(row, dict)]
        classify_cost = 1 if "waiting_classify" in states else 0
        generate_cost = sum(1 for state in states if state == "waiting_generate")
        return (classify_cost + generate_cost, classify_cost, main.clean_cell(item.get("created_at")))

    tasks.sort(key=priority)
    return [main.safe_book_id(item.get("id")) for item in tasks if main.safe_book_id(item.get("id"))]


def progress_row(row: dict[str, Any]) -> dict[str, Any]:
    after = row.get("after") if isinstance(row.get("after"), dict) else {}
    retry_result = row.get("retry_result") if isinstance(row.get("retry_result"), dict) else {}
    return {
        "id": row.get("id"),
        "complete": row.get("complete") is True,
        "error": main.clean_cell(row.get("error")),
        "status": after.get("status"),
        "queue_status": after.get("queue_status"),
        "classify_status": after.get("classify_status"),
        "ai_status": after.get("ai_status"),
        "submitted_versions": retry_result.get("submitted_versions") or [],
        "pending_versions": retry_result.get("pending_versions") or [],
        "retry_stage": after.get("retry_stage"),
        "retry_count": after.get("retry_count"),
        "next_retry_at": after.get("next_retry_at"),
        "original_fetch_retry_count": after.get("original_fetch_retry_count"),
        "original_fetch_next_retry_at": after.get("original_fetch_next_retry_at"),
    }


def main_cli() -> int:
    args = parse_args()
    selected_modes = int(bool(args.samples)) + int(bool(args.source_id)) + int(bool(args.all_incomplete))
    if selected_modes != 1:
        raise SystemExit("必须且只能选择 --source-id、--samples 或 --all-incomplete 之一")
    initial_inventory = main.build_daily_recovery_inventory(args.date, persist=False)
    if args.all_incomplete:
        book_ids = incomplete_task_ids(initial_inventory)
    else:
        source_ids = list(DEFAULT_SAMPLE_IDS if args.samples else args.source_id)
        book_ids = resolve_task_ids(args.date, source_ids)
    assert_no_active_workers(book_ids)
    inventory = assert_submission_holds(book_ids, args.date)
    preview = {
        "mode": "inspect_only" if args.inspect_only else "controlled_recovery",
        "target_date": args.date,
        "book_ids": book_ids,
        "inventory_counts": inventory.get("counts") or {},
        "tasks": [main.run_in_task_access_context(book_id, task_summary, book_id) for book_id in book_ids],
    }
    if args.inspect_only:
        print(json.dumps(preview, ensure_ascii=False, indent=2))
        return 0

    output_path = checkpoint_path(args.date)
    run = {**preview, "started_at": main.now_iso(), "status": "running", "results": []}
    main.write_json(output_path, run)
    state_lock = threading.Lock()
    hard_failures = 0

    def record(row: dict[str, Any]) -> None:
        nonlocal hard_failures
        with state_lock:
            if main.clean_cell(row.get("error")):
                hard_failures += 1
            run["results"].append(row)
            run["updated_at"] = main.now_iso()
            main.write_json(output_path, run)
            payload = progress_row(row) if args.all_incomplete else row
            print(json.dumps(payload, ensure_ascii=False, indent=None if args.all_incomplete else 2), flush=True)

    def process_owner(ids: list[str]) -> None:
        for book_id in ids:
            try:
                row = run_one(book_id, args.date)
            except Exception as exc:
                row = {
                    "id": book_id,
                    "complete": False,
                    "error": str(exc),
                    "after": main.run_in_task_access_context(book_id, task_summary, book_id),
                }
            record(row)

    owner_groups: dict[str, list[str]] = {}
    for book_id in book_ids:
        meta = main.read_meta(book_id)
        owner_type, owner_id = main.task_owner_from_meta(meta)
        owner_groups.setdefault(main.site_submit_owner_key(owner_type, owner_id), []).append(book_id)
    worker_count = max(1, min(int(args.owner_workers or 1), len(owner_groups), 4))
    with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as executor:
        futures = [executor.submit(process_owner, ids) for ids in owner_groups.values()]
        for future in futures:
            future.result()

    remaining = [row.get("id") for row in run["results"] if row.get("complete") is not True]
    final_inventory = main.build_daily_recovery_inventory(args.date, persist=True)
    run["finished_at"] = main.now_iso()
    run["status"] = "failed" if hard_failures else ("partial" if remaining else "finished")
    run["remaining_ids"] = remaining
    run["final_inventory_counts"] = final_inventory.get("counts") or {}
    run["checkpoint"] = str(output_path)
    main.write_json(output_path, run)
    print(
        json.dumps(
            {
                "status": run["status"],
                "processed": len(run["results"]),
                "remaining": len(remaining),
                "hard_failures": hard_failures,
                "final_inventory_counts": run["final_inventory_counts"],
                "checkpoint": str(output_path),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 1 if hard_failures else (2 if remaining else 0)


if __name__ == "__main__":
    raise SystemExit(main_cli())
