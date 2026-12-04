from __future__ import annotations

import datetime as dt
from pathlib import Path
import sys
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


def unlink(path: Path, base: Path) -> None:
    main.safe_unlink(path, base)


def cleanup_task(book_id: str, owner_type: str = "", owner_id: str = "", source_id: str = "") -> None:
    meta = main.read_meta(book_id)
    owner_type = owner_type or (meta.get("owner_type") if meta else "") or main.OWNER_LOCAL
    owner_id = owner_id or (meta.get("owner_id") if meta else "") or main.LOCAL_ADMIN_ID
    source_id = source_id or main.source_book_id_from_task_id((meta or {}).get("source_book_id") or book_id)
    for path, base in (
        (main.meta_path(book_id), main.META_DIR),
        (main.original_path(book_id), main.ORIGINAL_DIR),
        (main.original_raw_path(book_id), main.ORIGINAL_RAW_DIR),
        (main.web_submit_result_path(book_id, meta), main.SITE_SUBMIT_RESULT_DIR),
        (main.web_submit_log_path(book_id, meta), main.SITE_SUBMIT_LOG_DIR),
        (main.site_submit_history_path(owner_type, owner_id, source_id), main.SITE_SUBMIT_HISTORY_DIR),
    ):
        unlink(path, base)
    for index in range(1, 6):
        unlink(main.ai_path(book_id, index), main.AI_DIR)


def backup_json(path: Path) -> tuple[bool, Any]:
    return path.exists(), main.read_json(path, None) if path.exists() else None


def restore_json(path: Path, backup: tuple[bool, Any], base: Path) -> None:
    exists, value = backup
    if exists:
        main.write_json(path, value)
    else:
        unlink(path, base)


def set_local_config(**workflow_values: Any) -> dict[str, Any]:
    cfg = main.local_app_config()
    workflow = dict(cfg.get("workflow") or {})
    workflow.update(workflow_values)
    cfg["workflow"] = workflow
    main.write_json(main.CONFIG_APP, main.normalize_app_config(cfg))
    main.invalidate_task_list_cache()
    return cfg


def pending_meta(book_id: str, owner_type: str, owner_id: str, source_id: str = "") -> dict[str, Any]:
    now = main.now_iso()
    return {
        "book_id": book_id,
        "source_book_id": source_id or book_id,
        "display_book_id": source_id or book_id,
        "owner_type": owner_type,
        "owner_id": owner_id,
        "book_name": "queue flow check",
        "platform_id": "2",
        "platform_name": "fanqie",
        "style": "modern",
        "gender": "女频",
        "status": "queued",
        "parse_mode": "workbench_push",
        "classify_status": "classified",
        "original_status": "waiting_fetch",
        "ai_status": "waiting_original",
        "ai_count": 1,
        "queue_source": "workbench_push",
        "queue_status": "pending",
        "pushed_at": now,
        "updated_at": now,
    }


def with_fake_start_auto(callback: Callable[[list[dict[str, Any]]], None]) -> None:
    old_start = main.start_auto_queue_job
    captured: list[dict[str, Any]] = []

    def fake_start(trigger: str = "auto_queue", candidate_ids: list[str] | None = None, **kwargs: Any) -> dict[str, Any]:
        ids = [main.safe_book_id(item) for item in (candidate_ids or []) if main.safe_book_id(item)]
        captured.append({"trigger": trigger, "ids": ids, "kwargs": kwargs})
        return {"started": False, "status": "idle", "job_id": "", "queued_count": len(ids)}

    main.start_auto_queue_job = fake_start
    try:
        callback(captured)
    finally:
        main.start_auto_queue_job = old_start


def check_admin_global_queue_control() -> None:
    book_id = "9999999903000000001"
    app_backup = backup_json(main.CONFIG_APP)
    cleanup_task(book_id, main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, book_id)
    token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "local", "owner_type": main.OWNER_LOCAL, "owner_id": main.LOCAL_ADMIN_ID, "is_local_admin": True}
    )
    try:
        set_local_config(global_auto_queue_enabled=False, auto_queue_enabled=False, auto_queue_sources=["workbench_push"])
        main.write_meta(book_id, pending_meta(book_id, main.OWNER_LOCAL, main.LOCAL_ADMIN_ID))
        status = main.queue_status_summary()
        assert status["control_scope"] == "admin_global", status
        assert status["auto_queue_enabled"] is False, status
        assert status["pause_reason"] == "global_paused", status
        assert status["waiting_count"] >= 1, status
        assert status["pending_count"] == 0, status

        def scenario(captured: list[dict[str, Any]]) -> None:
            result = main.start_manual_queue_job(main.TaskBatchRequest(ids=[book_id], mode="selected"))
            assert result["control_scope"] == "admin_global", result
            assert result["auto_queue_enabled"] is True, result
            assert main.global_auto_queue_enabled() is True
            assert main.owner_auto_queue_enabled() is True
            assert captured and captured[-1]["ids"] == [book_id], captured

        with_fake_start_auto(scenario)
    finally:
        restore_json(main.CONFIG_APP, app_backup, main.CONFIG_DIR)
        cleanup_task(book_id, main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, book_id)
        main.CURRENT_ACCESS_CONTEXT.reset(token)


def check_user_queue_isolation() -> None:
    user_id = "queue_flow_user"
    source_id = "9999999903000000002"
    book_id = f"u_{user_id}_{source_id}"
    main.initialize_user_files(user_id)
    app_backup = backup_json(main.CONFIG_APP)
    user_app_backup = backup_json(main.user_app_config_path(user_id))
    cleanup_task(book_id, main.OWNER_USER, user_id, source_id)
    try:
        set_local_config(global_auto_queue_enabled=False, auto_queue_enabled=False, auto_queue_sources=["workbench_push"])
        user_cfg = main.normalize_app_config(main.read_json(main.user_app_config_path(user_id), {}) or {})
        user_workflow = dict(user_cfg.get("workflow") or {})
        user_workflow.update({"auto_queue_enabled": False, "auto_queue_sources": ["workbench_push"]})
        user_cfg["workflow"] = user_workflow
        main.write_json(main.user_app_config_path(user_id), user_cfg)
        main.write_meta(book_id, pending_meta(book_id, main.OWNER_USER, user_id, source_id))

        def portal_scenario(captured: list[dict[str, Any]]) -> None:
            token = main.CURRENT_ACCESS_CONTEXT.set(
                {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": user_id, "user_id": user_id, "is_local_admin": False}
            )
            try:
                result = main.start_manual_queue_job(main.TaskBatchRequest(ids=[book_id], mode="selected"))
                assert result["control_scope"] == "user", result
                assert result["status"] == "global_paused", result
                assert result["auto_queue_enabled"] is False, result
                assert main.global_auto_queue_enabled() is False
                assert main.owner_auto_queue_enabled() is True
                assert captured == [], captured
            finally:
                main.CURRENT_ACCESS_CONTEXT.reset(token)

        with_fake_start_auto(portal_scenario)

        assert not any(book_id in ids for _owner_key, ids in main.queued_task_batches(limit=10))
        set_local_config(global_auto_queue_enabled=True, auto_queue_enabled=False, auto_queue_sources=["workbench_push"])

        def enabled_portal_scenario(captured: list[dict[str, Any]]) -> None:
            token = main.CURRENT_ACCESS_CONTEXT.set(
                {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": user_id, "user_id": user_id, "is_local_admin": False}
            )
            try:
                result = main.start_manual_queue_job(main.TaskBatchRequest(ids=[book_id], mode="selected"))
                assert result["auto_queue_enabled"] is True, result
                assert main.global_auto_queue_enabled() is True
                assert captured and captured[-1]["ids"] == [book_id], captured
            finally:
                main.CURRENT_ACCESS_CONTEXT.reset(token)

        with_fake_start_auto(enabled_portal_scenario)

        batches = main.queued_task_batches(limit=10)
        assert any(book_id in ids for _owner_key, ids in batches), batches

        user_cfg = main.normalize_app_config(main.read_json(main.user_app_config_path(user_id), {}) or {})
        user_workflow = dict(user_cfg.get("workflow") or {})
        user_workflow["auto_queue_enabled"] = False
        user_cfg["workflow"] = user_workflow
        main.write_json(main.user_app_config_path(user_id), user_cfg)

        def impersonation_scenario(captured: list[dict[str, Any]]) -> None:
            token = main.CURRENT_ACCESS_CONTEXT.set(
                {
                    "mode": "local",
                    "owner_type": main.OWNER_USER,
                    "owner_id": user_id,
                    "user_id": user_id,
                    "is_local_admin": True,
                    "admin_impersonating": True,
                }
            )
            try:
                result = main.start_manual_queue_job(main.TaskBatchRequest(ids=[book_id], mode="selected"))
                assert result["control_scope"] == "impersonated_user", result
                assert result["auto_queue_enabled"] is True, result
                assert main.global_auto_queue_enabled() is True
                assert captured and captured[-1]["ids"] == [book_id], captured
            finally:
                main.CURRENT_ACCESS_CONTEXT.reset(token)

        with_fake_start_auto(impersonation_scenario)
    finally:
        restore_json(main.CONFIG_APP, app_backup, main.CONFIG_DIR)
        restore_json(main.user_app_config_path(user_id), user_app_backup, main.CONFIG_USERS_DIR)
        cleanup_task(book_id, main.OWNER_USER, user_id, source_id)


def check_single_task_flow_without_upload() -> None:
    book_id = "9999999903000000003"
    app_backup = backup_json(main.CONFIG_APP)
    cleanup_task(book_id, main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, book_id)
    old_classify = main.retry_classify_meta
    old_fetch = main.fetch_original_for_task
    old_generate = main.generate_ai_for_task
    token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "local", "owner_type": main.OWNER_LOCAL, "owner_id": main.LOCAL_ADMIN_ID, "is_local_admin": True}
    )
    try:
        set_local_config(
            global_auto_queue_enabled=True,
            auto_queue_enabled=True,
            auto_queue_sources=["workbench_push"],
            auto_classify_missing=True,
            auto_fetch_original=True,
            auto_rewrite_after_fetch=True,
            auto_submit_after_rewrite=True,
        )
        meta = pending_meta(book_id, main.OWNER_LOCAL, main.LOCAL_ADMIN_ID)
        meta["style"] = ""
        meta["gender"] = ""
        meta["classify_status"] = "waiting_classify"
        main.write_meta(book_id, meta)

        def fake_classify(item: dict[str, Any]) -> dict[str, Any]:
            item = dict(item)
            item["style"] = "modern"
            item["gender"] = "女频"
            item["classify_status"] = "classified"
            item["updated_at"] = main.now_iso()
            main.write_meta(book_id, item)
            return item

        def fake_fetch(target_id: str, single_attempt: bool = False) -> dict[str, Any]:
            item = main.read_meta(target_id)
            text = "original text\n" * 400
            main.original_raw_path(target_id).write_text(text, encoding="utf-8")
            main.original_path(target_id).write_text(text, encoding="utf-8")
            item["original_raw_status"] = "done"
            item["original_raw_chars"] = len(text)
            item["original_status"] = "done"
            item["original_chars"] = len(text)
            item["ai_status"] = "waiting_generate"
            item["updated_at"] = main.now_iso()
            main.write_meta(target_id, item)
            return item

        def fake_generate(target_id: str, count: int = 1, *, missing_only: bool = False) -> dict[str, Any]:
            item = main.read_meta(target_id)
            for index in range(1, count + 1):
                main.ai_path(target_id, index).parent.mkdir(parents=True, exist_ok=True)
                main.ai_path(target_id, index).write_text("ai text\n" * 400, encoding="utf-8")
            item["ai_status"] = "done"
            item["ai_generated_count"] = count
            item["ai_generated_this_run"] = count
            item["updated_at"] = main.now_iso()
            main.write_meta(target_id, item)
            return item

        main.retry_classify_meta = fake_classify
        main.fetch_original_for_task = fake_fetch
        main.generate_ai_for_task = fake_generate
        result = main.process_single_queued_task(book_id, defer_submit=True)
        after = main.read_meta(book_id)
        assert after["classify_status"] == "classified", after
        assert after["original_status"] == "done", after
        assert after["ai_status"] == "done", after
        assert result["site_submit"].get("deferred") is True, result
        assert result["site_submit"].get("pending_versions"), result
    finally:
        main.retry_classify_meta = old_classify
        main.fetch_original_for_task = old_fetch
        main.generate_ai_for_task = old_generate
        restore_json(main.CONFIG_APP, app_backup, main.CONFIG_DIR)
        cleanup_task(book_id, main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, book_id)
        main.CURRENT_ACCESS_CONTEXT.reset(token)


def check_submit_preview_dedupes_versions_without_upload() -> None:
    book_id = "9999999903000000004"
    cleanup_task(book_id, main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, book_id)
    old_helper = main.run_site_submit_helper
    token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "local", "owner_type": main.OWNER_LOCAL, "owner_id": main.LOCAL_ADMIN_ID, "is_local_admin": True}
    )
    try:
        meta = pending_meta(book_id, main.OWNER_LOCAL, main.LOCAL_ADMIN_ID)
        meta.update({"original_status": "done", "original_chars": 5000, "ai_status": "done", "ai_count": 3, "queue_status": "pending"})
        main.write_meta(book_id, meta)
        main.original_path(book_id).write_text("original\n" * 800, encoding="utf-8")
        for index in range(1, 4):
            main.ai_path(book_id, index).parent.mkdir(parents=True, exist_ok=True)
            main.ai_path(book_id, index).write_text(f"ai{index}\n" * 800, encoding="utf-8")
        main.record_site_submit_history(book_id, "original", {"group_id": "g0", "task_instance_id": "old", "confirmed": True})
        main.record_site_submit_history(book_id, "ai1", {"group_id": "g1", "task_instance_id": "old", "confirmed": True})

        def fail_upload(*args: Any, **kwargs: Any) -> tuple[int, list[str], dict[str, Any] | None]:
            raise AssertionError("preview must not call upload helper")

        main.run_site_submit_helper = fail_upload
        cfg = main.normalize_web_submit_config(
            {
                "enabled": True,
                "skip_submitted": True,
                "min_file_size": 0,
                "submit_versions": ["original", "ai1", "ai2", "ai3"],
                "style_catalog": [{"name": "modern", "value": "style-modern"}],
            }
        )
        plan = main.build_site_submit_plan(
            [book_id],
            ["original", "ai1", "ai2", "ai3"],
            cfg,
            force=False,
            mark_failures=False,
        )
        planned_versions = sorted({item["version"] for group in plan["groups"] for item in group.get("items", [])})
        skipped_versions = sorted({item.get("version") for item in plan["skipped"] if item.get("reason") == "submit_history"})
        assert planned_versions == ["ai2", "ai3"], plan
        assert skipped_versions == ["ai1", "original"], plan
    finally:
        main.run_site_submit_helper = old_helper
        cleanup_task(book_id, main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, book_id)
        main.CURRENT_ACCESS_CONTEXT.reset(token)


def check_site_sync_rejects_placeholder_url() -> None:
    config_backup = backup_json(main.CONFIG_WEB_SUBMIT)
    old_helper = main.run_site_submit_helper
    token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "local", "owner_type": main.OWNER_LOCAL, "owner_id": main.LOCAL_ADMIN_ID, "is_local_admin": True}
    )
    try:
        def fail_if_called(*args: Any, **kwargs: Any) -> tuple[int, list[str], dict[str, Any] | None]:
            raise AssertionError("placeholder site URL must be rejected before browser sync")

        main.run_site_submit_helper = fail_if_called
        main.save_web_submit_config(
            {
                "enabled": True,
                "base_url": "http://example.invalid/booklist.php",
                "username": "tester",
                "password": "secret",
            }
        )
        try:
            main.sync_site_submit_data("configs")
        except ValueError as exc:
            assert "example.invalid" in str(exc), exc
        else:
            raise AssertionError("placeholder site URL was not rejected")
    finally:
        main.run_site_submit_helper = old_helper
        restore_json(main.CONFIG_WEB_SUBMIT, config_backup, main.CONFIG_DIR)
        main.CURRENT_ACCESS_CONTEXT.reset(token)


def check_task_pagination_contract() -> None:
    old_records = main.task_list_records
    old_item = main.task_list_item_from_meta
    main.invalidate_task_list_cache()
    try:
        records = [
            (str(index), {"book_id": str(index), "updated_at": f"2026-09-02T12:{index:02d}:00"}, f"2026-09-02T12:{index:02d}:00", float(index))
            for index in range(95)
        ]
        main.task_list_records = lambda scope="default", date=None, query="": (154, records)
        main.task_list_item_from_meta = lambda book_id, *args, **kwargs: {"id": book_id}
        page = main.list_tasks_page(page=2, page_size=40)
        assert page["total"] == 154, page
        assert page["filtered_total"] == 95, page
        assert page["page"] == 2, page
        assert page["page_size"] == 40, page
        assert page["total_pages"] == 3, page
        assert len(page["tasks"]) == 40, page
        assert main.list_tasks_page(page=1, page_size=999)["page_size"] == 30
        main.invalidate_task_list_cache()
        main.task_list_item_from_meta = lambda book_id, *args, **kwargs: None if int(book_id) < 5 else {"id": book_id}
        filtered_page = main.list_tasks_page(page=1, page_size=500)
        assert filtered_page["filtered_total"] == 90, filtered_page
        assert len(filtered_page["tasks"]) == 90, filtered_page
        assert filtered_page["total_pages"] == 1, filtered_page
    finally:
        main.task_list_records = old_records
        main.task_list_item_from_meta = old_item
        main.invalidate_task_list_cache()


def check_due_schedule_uses_owner_queue_gate() -> None:
    book_id = "9999999903000000005"
    app_backup = backup_json(main.CONFIG_APP)
    cleanup_task(book_id, main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, book_id)
    token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "local", "owner_type": main.OWNER_LOCAL, "owner_id": main.LOCAL_ADMIN_ID, "is_local_admin": True}
    )
    try:
        set_local_config(global_auto_queue_enabled=False, auto_queue_enabled=True, auto_queue_sources=["workbench_push"])
        meta = pending_meta(book_id, main.OWNER_LOCAL, main.LOCAL_ADMIN_ID)
        run_at = (dt.datetime.now() - dt.timedelta(minutes=1)).isoformat(timespec="seconds")
        meta.update(
            {
                "queue_source": "scheduled_auto",
                "queue_status": "scheduled_waiting",
                "status": "scheduled_waiting",
                "schedule_id": "schedule_queue_flow",
                "scheduled_run_at": run_at,
                "scheduled_execute_at": run_at,
            }
        )
        main.write_meta(book_id, meta)
        released = main.release_schedule_tasks_for_execution(
            {"schedule_id": "schedule_queue_flow", "created_ids": [book_id], "run_at": run_at}
        )
        assert released == [book_id], released
        assert main.read_meta(book_id)["queue_status"] == "pending"
        assert book_id in main.queued_task_ids(limit=10000, auto_queue=False)
        assert book_id not in main.queued_task_ids(limit=10000, auto_queue=True)
        set_local_config(global_auto_queue_enabled=True, auto_queue_enabled=True, auto_queue_sources=["workbench_push"])
        assert book_id in main.queued_task_ids(limit=10000, auto_queue=True)
    finally:
        restore_json(main.CONFIG_APP, app_backup, main.CONFIG_DIR)
        cleanup_task(book_id, main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, book_id)
        main.CURRENT_ACCESS_CONTEXT.reset(token)


if __name__ == "__main__":
    check_admin_global_queue_control()
    check_user_queue_isolation()
    check_single_task_flow_without_upload()
    check_submit_preview_dedupes_versions_without_upload()
    check_site_sync_rejects_placeholder_url()
    check_task_pagination_contract()
    check_due_schedule_uses_owner_queue_gate()
    print("queue flow checks passed")
