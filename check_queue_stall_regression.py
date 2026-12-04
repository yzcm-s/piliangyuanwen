from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from typing import Any

import main


def cleanup_task(book_id: str) -> None:
    meta = main.read_meta(book_id)
    for path, base in (
        (main.meta_path(book_id), main.META_DIR),
        (main.original_path(book_id), main.ORIGINAL_DIR),
        (main.original_raw_path(book_id), main.ORIGINAL_RAW_DIR),
        (main.log_path(book_id), main.LOG_DIR),
        (main.web_submit_result_path(book_id, meta), main.SITE_SUBMIT_RESULT_DIR),
        (main.web_submit_log_path(book_id, meta), main.SITE_SUBMIT_LOG_DIR),
    ):
        main.safe_unlink(path, base)
    for index in range(1, 6):
        main.safe_unlink(main.ai_path(book_id, index), main.AI_DIR)


def pending_meta(book_id: str) -> dict[str, Any]:
    return {
        "book_id": book_id,
        "source_book_id": book_id,
        "display_book_id": book_id,
        "owner_type": main.OWNER_LOCAL,
        "owner_id": main.LOCAL_ADMIN_ID,
        "book_name": "queue stall regression",
        "platform_id": "2",
        "platform_name": "fanqie",
        "style": "modern",
        "gender": "女频",
        "status": "queued",
        "parse_mode": "custom",
        "classify_status": "classified",
        "original_status": "waiting_fetch",
        "ai_status": "waiting_original",
        "ai_count": 1,
        "queue_source": "custom",
        "queue_status": "pending",
        "created_at": main.now_iso(),
        "updated_at": main.now_iso(),
    }


def check_released_custom_task_remains_recoverable() -> None:
    book_id = "9999999903000000006"
    cleanup_task(book_id)
    try:
        meta = pending_meta(book_id)
        meta["queue_status"] = "processing"
        main.write_meta(book_id, meta)
        released = main.release_queued_task_for_retry(book_id, "auto_queue_failed", "temporary failure")
        assert released["queue_status"] == "pending", released
        assert released["queue_recovery_pending"] is True, released
        assert released["queue_recovery_reason"] == "auto_queue_failed", released
        assert main.task_auto_queue_allowed(released, main.app_config()) is True, released
    finally:
        cleanup_task(book_id)


def check_waiting_tasks_do_not_expire_before_worker_start() -> None:
    ids = ["9999999903000000011", "9999999903000000012", "9999999903000000013"]
    old_context = main.run_in_task_access_context
    old_process = main.process_single_queued_task_locked
    old_timeout = main.auto_queue_task_timeout_seconds
    old_stop = main.process_stop_requested
    old_step = main.append_process_job_step
    old_release = main.release_queued_task_for_retry
    executed: list[str] = []
    released: list[str] = []
    processed: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    try:
        main.run_in_task_access_context = lambda _book_id, fn, *args: fn(*args)

        def fake_process(book_id: str, *_args: Any) -> dict[str, Any]:
            executed.append(book_id)
            time.sleep(0.06)
            return {"book_id": book_id, "status": "done", "ready_for_submit": False}

        main.process_single_queued_task_locked = fake_process
        main.auto_queue_task_timeout_seconds = lambda _cfg=None: 0.02
        main.process_stop_requested = lambda _job_id: False
        main.append_process_job_step = lambda *_args, **_kwargs: None
        main.release_queued_task_for_retry = lambda book_id, *_args, **_kwargs: released.append(book_id) or {}
        main.process_auto_queue_futures(ids, 1, {}, "queue_stall_regression", processed, failed)
        assert executed == ids, executed
        assert [item["book_id"] for item in processed] == ids, processed
        assert released == [], released
        assert failed == [], failed
    finally:
        main.run_in_task_access_context = old_context
        main.process_single_queued_task_locked = old_process
        main.auto_queue_task_timeout_seconds = old_timeout
        main.process_stop_requested = old_stop
        main.append_process_job_step = old_step
        main.release_queued_task_for_retry = old_release


def check_sensitive_ai_wait_blocks_downstream_stages() -> None:
    book_id = "9999999903000000007"
    app_backup = main.read_json(main.CONFIG_APP, {}) or {}
    old_fetch = main.fetch_original_for_task
    old_generate = main.generate_ai_for_task
    old_submit = main.submit_ready_task_versions
    cleanup_task(book_id)
    try:
        cfg = main.local_app_config()
        workflow = dict(cfg.get("workflow") or {})
        workflow.update(
            {
                "global_auto_queue_enabled": True,
                "auto_queue_enabled": True,
                "auto_classify_missing": True,
                "auto_fetch_original": True,
                "auto_rewrite_after_fetch": True,
                "auto_submit_after_rewrite": True,
            }
        )
        cfg["workflow"] = workflow
        main.write_json(main.CONFIG_APP, main.normalize_app_config(cfg))
        main.write_meta(book_id, pending_meta(book_id))

        def fake_fetch(target_id: str, single_attempt: bool = False) -> dict[str, Any]:
            item = main.read_meta(target_id)
            raw = "raw original text\n" * 400
            main.write_text_atomic(main.original_raw_path(target_id), raw)
            item.update(
                {
                    "original_raw_status": "done",
                    "original_raw_chars": len(raw),
                    "original_status": "waiting_sensitive_ai",
                    "sensitive_status": "waiting_ai_service",
                    "status": "waiting_sensitive_ai",
                    "error": "AI服务暂不可用，已保留任务等待重试：AI凭证暂时熔断，约 240 秒后重试",
                }
            )
            main.write_meta(target_id, item)
            return item

        def fail_downstream(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
            raise AssertionError("sensitive-AI waiting task must not enter rewrite or submit")

        main.fetch_original_for_task = fake_fetch
        main.generate_ai_for_task = fail_downstream
        main.submit_ready_task_versions = fail_downstream
        result = main.process_single_queued_task(book_id, defer_submit=True)
        after = main.read_meta(book_id)
        retry_state = main.task_retry_schedule(after).get("sensitive") or {}
        retry_at = main.parse_task_datetime(retry_state.get("next_retry_at"))
        assert result["status"] == "partial", result
        assert result["ready_for_submit"] is False, result
        assert result["site_submit"]["reason"] == "sensitive_ai_pending", result
        assert after["queue_status"] == "pending", after
        assert retry_state.get("attempt") == 1, retry_state
        assert retry_at is None, retry_state
        assert retry_state.get("manual_only") is True, retry_state
        assert after.get("manual_ai_retry_required") is True, after
        assert main.task_auto_queue_allowed(after, cfg) is False
    finally:
        main.fetch_original_for_task = old_fetch
        main.generate_ai_for_task = old_generate
        main.submit_ready_task_versions = old_submit
        main.write_json(main.CONFIG_APP, app_backup)
        main.invalidate_task_list_cache()
        cleanup_task(book_id)


def check_fetch_retry_waiting_survives_consistency_repair() -> None:
    book_id = "9999999903000000008"
    cleanup_task(book_id)
    try:
        meta = pending_meta(book_id)
        meta.update(
            {
                "status": "original_fetch_retry_waiting",
                "original_status": "waiting_fetch_retry",
                "queue_status": "fetch_retry_waiting",
                "original_fetch_next_retry_at": (dt.datetime.now() + dt.timedelta(hours=1)).isoformat(timespec="seconds"),
                "original_fetch_retry_count": 3,
                "error": "temporary source failure",
            }
        )
        main.write_meta(book_id, meta)
        main.migrate_queue_status_consistency([book_id])
        after = main.read_meta(book_id)
        assert after["queue_status"] == "fetch_retry_waiting", after
        assert after.get("queue_recovery_pending") is not True, after
    finally:
        cleanup_task(book_id)


def check_incomplete_rewrite_finishes_pending() -> None:
    book_id = "9999999903000000009"
    app_backup = main.read_json(main.CONFIG_APP, {}) or {}
    old_generate = main.generate_ai_for_task
    cleanup_task(book_id)
    try:
        cfg = main.local_app_config()
        workflow = dict(cfg.get("workflow") or {})
        workflow.update(
            {
                "auto_classify_missing": True,
                "auto_fetch_original": True,
                "auto_rewrite_after_fetch": True,
                "auto_submit_after_rewrite": True,
            }
        )
        cfg["workflow"] = workflow
        main.write_json(main.CONFIG_APP, main.normalize_app_config(cfg))
        meta = pending_meta(book_id)
        meta.update({"original_status": "done", "original_chars": 5000, "ai_status": "waiting_generate"})
        main.write_meta(book_id, meta)
        main.write_text_atomic(main.original_path(book_id), "original text\n" * 500)

        def fake_generate(target_id: str, count: int = 1, *, missing_only: bool = False) -> dict[str, Any]:
            item = main.read_meta(target_id)
            item["ai_status"] = "waiting_ai_service"
            item["ai_generated_count"] = 0
            item["ai_error"] = "AI service temporarily unavailable"
            main.schedule_task_retry(item, "rewrite", item["ai_error"])
            main.write_meta(target_id, item)
            return item

        main.generate_ai_for_task = fake_generate
        result = main.process_single_queued_task(book_id, defer_submit=True)
        after = main.read_meta(book_id)
        assert after["queue_status"] == "pending", after
        assert result["status"] == "partial", result
        assert result["ready_for_submit"] is False, result
        assert result["site_submit"]["reason"] == "ai_not_complete", result
        assert "rewrite" in main.task_retry_schedule(after), after
    finally:
        main.generate_ai_for_task = old_generate
        main.write_json(main.CONFIG_APP, app_backup)
        main.invalidate_task_list_cache()
        cleanup_task(book_id)


def check_completed_migration_still_releases_orphan_processing() -> None:
    book_id = "9999999903000000010"
    cleanup_task(book_id)
    try:
        meta = pending_meta(book_id)
        meta.update(
            {
                "queue_status": "processing",
                "queue_started_at": main.now_iso(),
                "queue_lease_id": "orphaned-test-lease",
                "queue_lease_expires_at": (dt.datetime.now() + dt.timedelta(minutes=5)).isoformat(timespec="seconds"),
            }
        )
        main.write_meta(book_id, meta)
        result = main.migrate_queue_status_consistency()
        after = main.read_meta(book_id)
        assert book_id in result["ids"], result
        assert after["queue_status"] == "pending", after
        assert after["queue_recovery_pending"] is True, after
        assert after["queue_recovery_reason"] == "orphan_processing_after_restart", after
        assert not after.get("queue_lease_id"), after
        assert not after.get("queue_lease_expires_at"), after
    finally:
        cleanup_task(book_id)


def check_config_path_tokenization_never_resolves_filesystem() -> None:
    original_resolve = Path.resolve
    try:
        Path.resolve = lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("filesystem resolve called"))
        started = time.perf_counter()
        for _ in range(1000):
            assert main.token_path(main.RUNTIME_PYTHON).startswith("{ROOT}/")
            assert main.token_path("{ROOT}\\data\\site_submit_session") == "{ROOT}/data/site_submit_session"
        assert time.perf_counter() - started < 1.0
    finally:
        Path.resolve = original_resolve


if __name__ == "__main__":
    token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "local", "owner_type": main.OWNER_LOCAL, "owner_id": main.LOCAL_ADMIN_ID, "is_local_admin": True}
    )
    try:
        check_released_custom_task_remains_recoverable()
        check_waiting_tasks_do_not_expire_before_worker_start()
        check_sensitive_ai_wait_blocks_downstream_stages()
        check_fetch_retry_waiting_survives_consistency_repair()
        check_incomplete_rewrite_finishes_pending()
        check_completed_migration_still_releases_orphan_processing()
        check_config_path_tokenization_never_resolves_filesystem()
    finally:
        main.CURRENT_ACCESS_CONTEXT.reset(token)
    print("queue stall regression checks passed")
