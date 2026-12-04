import datetime as dt
from pathlib import Path
import sys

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
        (main.ai_path(book_id, 1), main.AI_DIR),
        (main.web_submit_result_path(book_id, meta), main.SITE_SUBMIT_RESULT_DIR),
        (main.web_submit_log_path(book_id, meta), main.SITE_SUBMIT_LOG_DIR),
        (main.site_submit_history_path(owner_type, owner_id, source_id), main.SITE_SUBMIT_HISTORY_DIR),
    ):
        unlink(path, base)
    for index in range(1, 5):
        unlink(main.ai_path(book_id, index), main.AI_DIR)


def check_submit_history_blocks_repeat() -> None:
    user_id = "dup_guard_check"
    source_id = "9999999901000000001"
    book_id = f"u_{user_id}_{source_id}"
    main.initialize_user_files(user_id)
    token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": user_id, "user_id": user_id, "is_local_admin": False}
    )
    try:
        cleanup_task(book_id, main.OWNER_USER, user_id, source_id)
        main.write_json(
            main.meta_path(book_id),
            {
                "book_id": book_id,
                "source_book_id": source_id,
                "display_book_id": source_id,
                "owner_type": main.OWNER_USER,
                "owner_id": user_id,
                "task_instance_id": "task_new",
                "book_name": "duplicate guard",
                "platform_id": "2",
                "platform_name": "fanqie",
                "style": "modern",
                "gender": "female",
                "status": "ai_done",
                "classify_status": "classified",
                "original_status": "done",
                "ai_status": "done",
                "ai_count": 1,
            },
        )
        main.original_path(book_id).write_text("original\n" * 400, encoding="utf-8")
        main.ai_path(book_id, 1).parent.mkdir(parents=True, exist_ok=True)
        main.ai_path(book_id, 1).write_text("ai1\n" * 400, encoding="utf-8")
        main.append_web_submit_log(
            book_id,
            "site_submit_submitted",
            {"version": "ai1", "task_instance_id": "task_old_1", "group_id": "g1", "confirmed": True},
        )
        main.append_web_submit_log(
            book_id,
            "site_submit_submitted",
            {"version": "ai1", "task_instance_id": "task_old_2", "group_id": "g2", "confirmed": True},
        )
        repaired = main.repair_site_submit_success_history([book_id])
        assert repaired["added"] >= 2, repaired
        assert main.task_pending_submit_versions(book_id, ["ai1"]) == []
        cfg = main.normalize_web_submit_config(
            {"enabled": True, "skip_submitted": True, "min_file_size": 0, "submit_versions": ["ai1"]}
        )
        plan = main.build_site_submit_plan([book_id], ["ai1"], cfg, force=False, mark_failures=False)
        assert not plan["groups"], plan
        assert plan["skipped"][0]["reason"] == "submit_history", plan
        assert main.task_duplicate_submit_count(book_id) == 2
    finally:
        cleanup_task(book_id, main.OWNER_USER, user_id, source_id)
        main.CURRENT_ACCESS_CONTEXT.reset(token)


def check_partial_submit_history_keeps_missing_ai_queued() -> None:
    user_id = "partial_history_check"
    source_id = "9999999901000000005"
    book_id = f"u_{user_id}_{source_id}"
    main.initialize_user_files(user_id)
    token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": user_id, "user_id": user_id, "is_local_admin": False}
    )
    try:
        cleanup_task(book_id, main.OWNER_USER, user_id, source_id)
        main.write_json(
            main.meta_path(book_id),
            {
                "book_id": book_id,
                "source_book_id": source_id,
                "display_book_id": source_id,
                "owner_type": main.OWNER_USER,
                "owner_id": user_id,
                "task_instance_id": "task_partial",
                "book_name": "partial history",
                "platform_id": "2",
                "platform_name": "fanqie",
                "style": "modern",
                "gender": "female",
                "status": "ai_partial",
                "classify_status": "classified",
                "original_status": "done",
                "original_chars": 6000,
                "ai_status": "waiting_generate",
                "ai_count": 3,
            },
        )
        main.original_path(book_id).write_text("original\n" * 400, encoding="utf-8")
        main.ai_path(book_id, 1).parent.mkdir(parents=True, exist_ok=True)
        main.ai_path(book_id, 1).write_text("ai1\n" * 400, encoding="utf-8")
        main.append_web_submit_log(
            book_id,
            "site_submit_submitted",
            {"version": "original", "task_instance_id": "task_partial", "group_id": "g0", "confirmed": True},
        )
        main.append_web_submit_log(
            book_id,
            "site_submit_submitted",
            {"version": "ai1", "task_instance_id": "task_partial", "group_id": "g1", "confirmed": True},
        )
        repaired = main.repair_site_submit_success_history([book_id])
        assert repaired["added"] >= 2, repaired
        assert main.task_pending_submit_versions(book_id, ["original", "ai1"]) == []
        summary = main.web_submit_summary(
            book_id,
            main.read_meta(book_id),
            ["original", "ai1", "ai2", "ai3"],
            ["original", "ai1"],
        )
        assert summary["site_submit_status"] == "partial", summary
        assert summary["site_submit_done_versions"] == ["original", "ai1"], summary
        assert summary["site_submit_waiting_generate_versions"] == ["ai2", "ai3"], summary
        cfg = main.normalize_app_config(
            {"workflow": {"auto_classify_missing": True, "auto_fetch_original": True, "auto_rewrite_after_fetch": True}}
        )
        assert main.task_needs_queue_processing(book_id, cfg=cfg, auto_queue=False) is True
    finally:
        cleanup_task(book_id, main.OWNER_USER, user_id, source_id)
        main.CURRENT_ACCESS_CONTEXT.reset(token)


def check_admin_priority_manual_execute() -> None:
    user_id = "priority_check"
    source_id = "9999999901000000002"
    user_book_id = f"u_{user_id}_{source_id}"
    main.initialize_user_files(user_id)
    cleanup_task(source_id, main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, source_id)
    cleanup_task(user_book_id, main.OWNER_USER, user_id, source_id)
    old_start = main.start_manual_queue_job
    try:
        now = main.now_iso()
        main.write_json(
            main.meta_path(source_id),
            {
                "book_id": source_id,
                "source_book_id": source_id,
                "display_book_id": source_id,
                "owner_type": main.OWNER_LOCAL,
                "owner_id": main.LOCAL_ADMIN_ID,
                "book_name": "admin priority",
                "queue_status": "pending",
                "status": "queued",
                "pushed_at": now,
                "updated_at": now,
            },
        )
        token = main.CURRENT_ACCESS_CONTEXT.set(
            {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": user_id, "user_id": user_id, "is_local_admin": False}
        )
        try:
            row = main.apply_current_owner({"book_id": source_id, "book_name": "user priority", "source_book_id": source_id})
            gate = main.task_manual_gate_for_row(row, None, timestamp=now)
            assert gate["required"] and "admin_same_day_priority" in gate["reasons"], gate
            meta = main.merge_task_meta(row, main.platform_by_id("2"), 4000, 1)
            meta = main.mark_task_manual_required(meta, gate["reason"], reasons=gate["reasons"], details=gate["details"])
            meta["schedule_id"] = "schedule_priority_check"
            main.write_meta(user_book_id, meta)
            assert not main.task_needs_queue_processing(user_book_id, auto_queue=False)
            released = main.release_schedule_tasks_for_execution(
                {"schedule_id": "schedule_priority_check", "created_ids": [user_book_id], "run_at": now}
            )
            assert released == []

            def fake_start(req):
                return {"started": True, "status": "running", "job_id": "manual_check", "queued_count": len(req.ids)}

            main.start_manual_queue_job = fake_start
            result = main.execute_manual_task(user_book_id, main.TaskExecuteRequest(confirm=True, force=True))
            after = main.read_meta(user_book_id)
            assert result["ok"] is True
            assert after["queue_status"] == "pending"
            assert after["manual_required"] is False
            assert after["queue_source"] == "manual_execute"
        finally:
            main.CURRENT_ACCESS_CONTEXT.reset(token)
    finally:
        main.start_manual_queue_job = old_start
        cleanup_task(source_id, main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, source_id)
        cleanup_task(user_book_id, main.OWNER_USER, user_id, source_id)


def check_style_sync_is_owner_isolated() -> None:
    user_a = "style_check_a"
    user_b = "style_check_b"
    main.initialize_user_files(user_a)
    main.initialize_user_files(user_b)
    global_backup = main.read_json(main.CONFIG_STYLES, None)
    style_a_path = main.user_styles_path(user_a)
    style_b_path = main.user_styles_path(user_b)
    style_a_backup = main.read_json(style_a_path, None) if style_a_path.exists() else None
    style_b_backup = main.read_json(style_b_path, None) if style_b_path.exists() else None
    web_a_path = main.user_web_submit_config_path(user_a)
    web_b_path = main.user_web_submit_config_path(user_b)
    web_a_backup = main.read_json(web_a_path, None) if web_a_path.exists() else None
    web_b_backup = main.read_json(web_b_path, None) if web_b_path.exists() else None
    old_helper = main.run_site_submit_helper
    captured = []
    try:
        main.write_json(main.CONFIG_STYLES, ["global-style"])
        main.write_json(style_a_path, ["a-old"])
        main.write_json(style_b_path, ["b-old"])
        main.write_json(
            web_a_path,
            main.normalize_web_submit_config({"enabled": True, "username": "site_user_a", "password": "site_pass_a"}),
        )
        main.write_json(
            web_b_path,
            main.normalize_web_submit_config({"enabled": True, "username": "site_user_b", "password": "site_pass_b"}),
        )

        def fake_helper(payload, mode_flag=""):
            captured.append((mode_flag, payload))
            return 0, ["ok"], {"success": True, "style_catalog": [{"name": "a-new", "value": "a"}]}

        main.run_site_submit_helper = fake_helper
        token = main.CURRENT_ACCESS_CONTEXT.set(
            {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": user_a, "user_id": user_a, "is_local_admin": False}
        )
        try:
            result = main.sync_site_submit_data("styles")
            assert result["styles"] == ["a-new"]
            assert captured[-1][1]["settings"]["username"] == "site_user_a"
        finally:
            main.CURRENT_ACCESS_CONTEXT.reset(token)
        assert main.read_json(style_a_path, []) == ["a-new"]
        assert main.read_json(style_b_path, []) == ["b-old"]
        assert main.read_json(main.CONFIG_STYLES, []) == ["global-style"]
    finally:
        main.run_site_submit_helper = old_helper
        if global_backup is not None:
            main.write_json(main.CONFIG_STYLES, global_backup)
        if style_a_backup is None:
            unlink(style_a_path, main.CONFIG_USERS_DIR)
        else:
            main.write_json(style_a_path, style_a_backup)
        if style_b_backup is None:
            unlink(style_b_path, main.CONFIG_USERS_DIR)
        else:
            main.write_json(style_b_path, style_b_backup)
        if web_a_backup is None:
            unlink(web_a_path, main.CONFIG_USERS_DIR)
        else:
            main.write_json(web_a_path, web_a_backup)
        if web_b_backup is None:
            unlink(web_b_path, main.CONFIG_USERS_DIR)
        else:
            main.write_json(web_b_path, web_b_backup)


def check_task_pagination() -> None:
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
        assert page["total"] == 154
        assert page["filtered_total"] == 95
        assert page["page"] == 2
        assert page["page_size"] == 40
        assert page["total_pages"] == 3
        assert len(page["tasks"]) == 40
        assert main.list_tasks_page(page=1, page_size=999)["page_size"] == 30
    finally:
        main.task_list_records = old_records
        main.task_list_item_from_meta = old_item
        main.invalidate_task_list_cache()


if __name__ == "__main__":
    check_submit_history_blocks_repeat()
    check_partial_submit_history_keeps_missing_ai_queued()
    check_admin_priority_manual_execute()
    check_style_sync_is_owner_isolated()
    check_task_pagination()
    print("duplicate guard checks passed")
