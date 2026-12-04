"""Recoverably archive expired task files while the service is stopped."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime as dt
import json
import secrets
import threading
import time

import main


def run(limit: int, workers: int) -> dict:
    started = time.monotonic()
    instance = main.CrossProcessFileLock("dual_server")
    if not instance.acquire():
        return {"ok": False, "error": "服务仍在运行，未执行离线清理"}
    held = [instance]
    try:
        storage = dict(main.local_app_config().get("storage") or {})
        if storage.get("auto_cleanup_enabled", True) is False:
            return {"ok": False, "error": "自动清理已关闭，未执行清理"}
        keep_days = max(1, min(main.parse_int(storage.get("cleanup_keep_days"), 3), 365))
        cutoff = dt.datetime.now() - dt.timedelta(days=keep_days)
        candidates = []
        owners = set()
        for path in main.META_DIR.glob("*.json"):
            meta = main.read_json(path, {}) or {}
            created = main.parse_task_datetime(meta.get("created_at")) if isinstance(meta, dict) else None
            book_id = main.safe_book_id(path.stem)
            if book_id and created and created < cutoff:
                candidates.append(book_id)
                owners.add(main.task_owner_from_meta(meta))
        candidates = candidates[:max(1, int(limit))]
        if not candidates:
            return {"ok": True, "candidates": 0, "deleted": 0}
        blocked_owners = set()
        for owner_type, owner_id in sorted(owners):
            owner_key = main.site_submit_owner_key(owner_type, owner_id)
            owner_locks = [main.CrossProcessFileLock(f"process_{owner_key}"), main.CrossProcessFileLock(f"site_submit_{owner_key}")]
            owner_held = []
            for lock in owner_locks:
                if not lock.acquire():
                    break
                owner_held.append(lock)
            if len(owner_held) != len(owner_locks):
                for lock in reversed(owner_held):
                    lock.release()
                blocked_owners.add((owner_type, owner_id))
            else:
                held.extend(owner_held)
        backup_dir = main.ROOT / "backups" / "expired_tasks" / (dt.datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + secrets.token_hex(4))
        backup_dir.mkdir(parents=True, exist_ok=False)
        stopped = threading.Event()

        def archive_one(book_id: str) -> tuple[str, str, int]:
            if stopped.is_set():
                return "skipped", book_id, 0
            task_lock = main.task_processing_cross_process_lock(book_id)
            try:
                if not task_lock.acquire():
                    return "busy", book_id, 0
                try:
                    meta = main.read_meta(book_id)
                    created = main.parse_task_datetime(meta.get("created_at")) if meta else None
                    if not created or created >= cutoff:
                        return "changed", book_id, 0
                    if (
                        main.task_owner_from_meta(meta) in blocked_owners
                        or main.clean_cell(meta.get("queue_status")) == "processing"
                        or main.clean_cell(meta.get("queue_lease_id"))
                    ):
                        return "busy", book_id, 0
                    if main.task_submit_outcome_uncertain(book_id, meta):
                        return "unknown", book_id, 0
                    count = main.archive_expired_task_files(book_id, meta, backup_dir)
                    return "deleted", book_id, count
                finally:
                    task_lock.release()
            except Exception as exc:
                if isinstance(exc, PermissionError):
                    stopped.set()
                return "failed", f"{book_id}: {exc}", 0

        counts = {"deleted": 0, "busy": 0, "unknown": 0, "changed": 0, "skipped": 0, "failed": 0}
        archived_files = 0
        failures = []
        with ThreadPoolExecutor(max_workers=max(1, min(workers, 8))) as pool:
            futures = [pool.submit(archive_one, book_id) for book_id in candidates]
            for future in as_completed(futures):
                state, detail, count = future.result()
                counts[state] += 1
                archived_files += count
                if state == "failed" and len(failures) < 20:
                    failures.append(detail)
                if state == "deleted" and counts["deleted"] % 100 == 0:
                    print(f"archived_tasks={counts['deleted']} candidates={len(candidates)}", flush=True)
        result = {
            "ok": not counts["failed"],
            "cutoff": cutoff.isoformat(timespec="seconds"),
            "candidates": len(candidates),
            "deleted": counts["deleted"],
            "archived_files": archived_files,
            "skipped_busy": counts["busy"],
            "skipped_unknown": counts["unknown"],
            "skipped_changed": counts["changed"],
            "skipped_after_failure": counts["skipped"],
            "failed": counts["failed"],
            "failures": failures,
            "backup_dir": str(backup_dir),
            "elapsed_seconds": round(time.monotonic() - started, 2),
        }
        try:
            main.append_system_log("expired_tasks_archived", result)
        except OSError as exc:
            result["log_error"] = str(exc)
        return result
    finally:
        for lock in reversed(held):
            lock.release()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=100000)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    result = run(args.limit, args.workers)
    print(json.dumps(result, ensure_ascii=True), flush=True)
    raise SystemExit(0 if result.get("ok") else 1)
