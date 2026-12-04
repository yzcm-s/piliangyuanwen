import datetime as dt
import json
import os
from pathlib import Path
import sys
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main
import site_submit_helper
from main import (
    CONFIG_APP,
    CONFIG_CHAPTER_RULES,
    CONFIG_LAYOUT_RULES,
    CONFIG_OPENING_PHRASES,
    CONFIG_SENSITIVE,
    CONFIG_SYMBOL_RULES,
    CONFIG_WEB_SUBMIT,
    BookIdFetchRunRequest,
    ConfigSaveRequest,
    ProcessRequest,
    TaskBatchRequest,
    WorkbenchPushBook,
    WorkbenchPushRequest,
    WebSubmitRequest,
    ai_path,
    apply_fetch_bookinfo_to_meta,
    apply_rules_to_task,
    app_config,
    batch_delete_tasks,
    batch_retry_tasks,
    build_site_submit_plan,
    classify_missing_rows,
    choose_opening_phrase,
    log_path,
    merge_changed_block_with_original,
    method_for_ai_index,
    meta_path,
    neutralize_sensitive_snippet,
    normalize_ai_rule_suggestions,
    normalize_opening_item,
    normalize_opening_library_data,
    original_raw_path,
    original_path,
    original_text_from_fetch_payload,
    parse_book_ids_from_text,
    parse_books,
    parse_fetch_payload_text,
    process_original_text,
    process_document_text,
    push_workbench_books,
    read_json,
    read_meta,
    run_bookid_fetch,
    restore_original_from_backup,
    preview_site_submit,
    save_web_submit_config,
    styles,
    web_submit_config,
    web_submit_log_path,
    web_submit_result_path,
    write_json,
)


fixed_styles = styles()

sample = (
    "7674515088685943832\t剧毒老实人想要侵犯小姑？重回5岁我在相亲局杀疯了\t"
    "污蔑,打脸虐渣,复仇,自己家人出事,反转\t女频\t现代世情,爽文,重生,擦边\tS"
)
rows = parse_books(
    sample,
    "书籍ID,书名,推荐理由,男女频,标签,评级",
    fixed_styles,
    parse_mode="custom",
)
assert len(rows) == 1
row = rows[0]
assert row["book_id"] == "7674515088685943832"
assert row["book_name"].startswith("剧毒老实人")
assert row["gender"] == "女频"
assert row["rating"] == "S"
assert row["style"] == ""

header_text = (
    "书籍ID\t书名\tAI识别类型\t男女频\t推荐理由\n"
    "7674515088685943832\t测试书\t家庭奇葩\t女频\t爽文打脸"
)
header_rows = parse_books(header_text, fixed_styles=fixed_styles, parse_mode="header")
assert header_rows[0]["style"] == "家庭奇葩"
assert header_rows[0]["style_source"] == "input"
assert header_rows[0]["gender"] == "女频"

multi_header_text = (
    "基础信息\t基础信息\t分类信息\t分类信息\n"
    "书籍ID\t书名\t男女频\t推荐理由\n"
    "7674515088685943832\t测试书\t女频\t强反转"
)
multi_rows = parse_books(multi_header_text, fixed_styles=fixed_styles, parse_mode="multi_header")
assert len(multi_rows) == 1
assert multi_rows[0]["book_id"] == "7674515088685943832"
assert multi_rows[0]["gender"] == "女频"
assert multi_rows[0]["style"] == ""

fixed_rows = parse_books(
    "7674515088685943832\t测试书\t女频\t推荐理由",
    fixed_styles=fixed_styles,
    parse_mode="fixed_paid_basic",
)
assert fixed_rows[0]["book_id"] == "7674515088685943832"
assert fixed_rows[0]["gender"] == "女频"

short_id_rows = parse_books(
    "725385\t七猫短ID测试\t女频\t推荐理由",
    fixed_styles=fixed_styles,
    parse_mode="fixed_paid_basic",
)
assert short_id_rows[0]["book_id"] == "725385"

url_id_rows = parse_books(
    "https://txt.121w.com/api.php?bookid=725385&platform=3&max_txt=4000\t七猫链接测试",
    fixed_styles=fixed_styles,
    parse_mode="smart",
)
assert url_id_rows[0]["book_id"] == "725385"

bookid_only_rows = parse_books(
    "7673480334440139800\n7673480334440139800, 7673480334440139801",
    fixed_styles=fixed_styles,
    parse_mode=main.BOOKID_PARSE_MODE,
)
assert [row["book_id"] for row in bookid_only_rows] == ["7673480334440139800", "7673480334440139801"]
assert bookid_only_rows[0]["book_name"] == ""
assert bookid_only_rows[0]["classify_status"] == "waiting_bookinfo"
assert parse_book_ids_from_text("1 7673480334440139800 7673480334440139800 7673480334440139801") == [
    "7673480334440139800",
    "7673480334440139801",
]

bookinfo_meta = apply_fetch_bookinfo_to_meta(
    {
        "book_id": "7673480334440139800",
        "source_book_id": "7673480334440139800",
        "parse_mode": main.BOOKID_PARSE_MODE,
        "classify_status": "waiting_bookinfo",
    },
    {
        "book_name": "港岛雨停，再无爱意",
        "category": "男生生活",
        "abstract": "简介内容",
        "author": "不写入主字段",
    },
)
assert bookinfo_meta["book_name"] == "港岛雨停，再无爱意"
assert bookinfo_meta["category"] == "男生生活"
assert bookinfo_meta["tags"] == "男生生活"
assert bookinfo_meta["reason"] == "男生生活"
assert bookinfo_meta["abstract"] == "简介内容"
assert bookinfo_meta["gender"] == "男频"
assert bookinfo_meta["gender_source"] == "bookinfo"
assert "author" not in bookinfo_meta
bookinfo_placeholder_meta = apply_fetch_bookinfo_to_meta(
    {
        "book_id": "7673480334440139801",
        "source_book_id": "7673480334440139801",
        "parse_mode": main.BOOKID_PARSE_MODE,
        "book_name": "待抓取书名",
        "bookinfo_status": "waiting_fetch",
        "classify_status": "waiting_bookinfo",
    },
    {"book_name": "真实书名", "category": "女生生活", "abstract": "简介内容"},
)
assert bookinfo_placeholder_meta["book_name"] == "真实书名"
assert bookinfo_placeholder_meta["bookinfo_status"] == "done"

original_app_config = read_json(CONFIG_APP, {})
try:
    write_json(CONFIG_APP, {"ai": {"base_url": "", "model": "", "api_key": ""}})
    missing_rows, errors = classify_missing_rows([dict(rows[0])])
    assert missing_rows[0]["classify_status"] == "waiting_ai_config"
    assert errors
finally:
    write_json(CONFIG_APP, original_app_config)

fields = getattr(ProcessRequest, "model_fields", getattr(ProcessRequest, "__fields__", {}))
assert "generate_ai" not in fields
assert "classify_missing" not in fields
assert "fetch_original" not in fields

process_batch_deps = {
    "app_config": main.app_config,
    "maybe_sync_site_styles_before_workflow": main.maybe_sync_site_styles_before_workflow,
    "styles": main.styles,
    "platform_by_id": main.platform_by_id,
    "parse_books": main.parse_books,
    "apply_current_owner": main.apply_current_owner,
    "read_meta": main.read_meta,
    "write_meta": main.write_meta,
    "merge_task_meta": main.merge_task_meta,
    "apply_classify_row_to_meta": main.apply_classify_row_to_meta,
    "classify_missing_rows": main.classify_missing_rows,
}
classified_calls: list[list[str]] = []
process_batch_meta_store: dict[str, dict] = {}
persisted_before_classify: list[bool] = []
try:
    main.app_config = lambda: {
        "workflow": {
            "auto_classify_missing": True,
            "auto_fetch_original": False,
            "auto_rewrite_after_fetch": False,
            "auto_submit_after_rewrite": False,
        },
        "fetch": {"default_max_txt": 4000},
        "rewrite": {"default_ai_count": 1, "max_ai_count": 5},
    }
    main.maybe_sync_site_styles_before_workflow = lambda: {"skipped": True}
    main.styles = lambda: []
    main.platform_by_id = lambda platform_id: {"id": platform_id, "name": "test platform"}

    def fake_process_batch_parse_books(input_text, column_order="", fixed_styles=None, parse_mode="smart", column_preset_id=""):
        if parse_mode == main.BOOKID_PARSE_MODE:
            return [
                {
                    "book_id": "9999999999999999901",
                    "book_name": "",
                    "parse_mode": main.BOOKID_PARSE_MODE,
                    "classify_status": "waiting_bookinfo",
                }
            ]
        return [
            {
                "book_id": "9999999999999999902",
                "book_name": "normal process batch title",
                "style": "",
                "gender": "",
                "parse_mode": parse_mode,
            }
        ]

    def fake_process_batch_merge_task_meta(row, platform, max_txt, ai_count, new_instance=False):
        meta = dict(row)
        meta["book_id"] = row["book_id"]
        meta["original_status"] = "waiting_fetch"
        meta["ai_status"] = "waiting_original"
        meta["status"] = "queued"
        process_batch_meta_store[meta["book_id"]] = dict(meta)
        return dict(meta)

    def fake_process_batch_classify_missing_rows(rows, on_result=None):
        classified_calls.append([row["book_id"] for row in rows])
        persisted_before_classify.append(all(row["book_id"] in process_batch_meta_store for row in rows))
        output = []
        for index, row in enumerate(rows, start=1):
            item = dict(row)
            item["style"] = item.get("style") or "classified_style"
            item["gender"] = item.get("gender") or "classified_gender"
            item["classify_status"] = "classified"
            output.append(item)
            if on_result:
                on_result(dict(item), "", index, len(rows))
        return output, []

    def fake_process_batch_write_meta(book_id, meta):
        process_batch_meta_store[book_id] = dict(meta)

    def fake_process_batch_apply_classify(meta, row):
        updated = dict(meta)
        updated.update({key: row.get(key) for key in main.CLASSIFY_META_KEYS if key in row})
        process_batch_meta_store[updated["book_id"]] = dict(updated)
        return updated

    main.parse_books = fake_process_batch_parse_books
    main.apply_current_owner = lambda row: dict(row)
    main.read_meta = lambda book_id: (
        {}
        if book_id == "9999999999999999901"
        else dict(process_batch_meta_store.get(book_id, {}))
    )
    main.write_meta = fake_process_batch_write_meta
    main.merge_task_meta = fake_process_batch_merge_task_meta
    main.apply_classify_row_to_meta = fake_process_batch_apply_classify
    main.classify_missing_rows = fake_process_batch_classify_missing_rows

    bookid_batch_result = main.process_batch(ProcessRequest(input_text="9999999999999999901", parse_mode=main.BOOKID_PARSE_MODE))
    assert classified_calls == []
    assert any(step["type"] == "classify" and step["status"] == "waiting_bookinfo" for step in bookid_batch_result["steps"])

    normal_batch_result = main.process_batch(ProcessRequest(input_text="9999999999999999902 normal", parse_mode="custom"))
    assert classified_calls == [["9999999999999999902"]]
    assert persisted_before_classify == [True]
    assert any(step["type"] == "parse" and "入库完成" in step["message"] for step in normal_batch_result["steps"])
    assert any(step["type"] == "classify" and "1/1" in step["message"] for step in normal_batch_result["steps"])
    assert any(step["type"] == "classify" and step["status"] == "done" for step in normal_batch_result["steps"])
finally:
    for name, func in process_batch_deps.items():
        setattr(main, name, func)

cfg = app_config()
assert "auto_rewrite_after_fetch" in cfg["workflow"]
assert "ai_presets" in cfg
assert "ai_assignments" in cfg
assert main.bookid_fetch_worker_contexts() == [main.system_push_access_context()]

push_scope_user_id = "push_scope_test_user"
push_scope_dir = main.user_config_dir(push_scope_user_id)
push_scope_app_path = main.user_app_config_path(push_scope_user_id)
push_scope_dir_existed = push_scope_dir.exists()
push_scope_app_backup = read_json(push_scope_app_path, None) if push_scope_app_path.exists() else None
push_scope_token = main.CURRENT_ACCESS_CONTEXT.set(
    {
        "mode": "portal",
        "owner_type": main.OWNER_USER,
        "owner_id": push_scope_user_id,
        "user_id": push_scope_user_id,
        "username": push_scope_user_id,
        "display_name": push_scope_user_id,
        "is_local_admin": False,
    }
)
try:
    user_config_payload = main.get_config()
    assert "integrations" not in user_config_payload["app_config"]
    try:
        main.changdu_bookid_fetch_status_api()
        raise AssertionError("bookid fetch status must be local-admin only")
    except main.HTTPException as exc:
        assert exc.status_code == 403
    main.save_config(
        ConfigSaveRequest(
            app_config={
                "workflow": {"auto_queue_enabled": True},
                "integrations": {"bookid_fetch_enabled": True, "bookid_fetch_url": "http://user.invalid/bookid.txt"},
            }
        )
    )
    saved_user_app = read_json(push_scope_app_path, {}) or {}
    assert (saved_user_app.get("integrations") or {}).get("bookid_fetch_url") != "http://user.invalid/bookid.txt"
    assert "integrations" not in main.get_config()["app_config"]
    push_scope_impersonation_token = main.CURRENT_ACCESS_CONTEXT.set(
        {
            "mode": "local",
            "owner_type": main.OWNER_USER,
            "owner_id": push_scope_user_id,
            "user_id": push_scope_user_id,
            "username": push_scope_user_id,
            "display_name": push_scope_user_id,
            "is_local_admin": True,
            "admin_impersonating": True,
        }
    )
    try:
        assert "integrations" not in main.get_config()["app_config"]
        try:
            main.changdu_bookid_fetch_status_api()
            raise AssertionError("impersonated admin must not manage bookid fetch")
        except main.HTTPException as exc:
            assert exc.status_code == 403
    finally:
        main.CURRENT_ACCESS_CONTEXT.reset(push_scope_impersonation_token)
finally:
    main.CURRENT_ACCESS_CONTEXT.reset(push_scope_token)
    if push_scope_app_backup is not None:
        write_json(push_scope_app_path, push_scope_app_backup)
    elif push_scope_dir.exists() and not push_scope_dir_existed:
        main.shutil.rmtree(push_scope_dir, ignore_errors=True)

fetch_payload = parse_fetch_payload_text('\ufeffcallback({"code":200,"msg":"ok","data":"正文内容","bookinfo":{"title":"多余信息"}});')
assert original_text_from_fetch_payload(fetch_payload) == "正文内容"
assert "多余信息" not in original_text_from_fetch_payload(fetch_payload)
try:
    original_text_from_fetch_payload({"code": 200, "data": {"text": "不是正文"}})
    raise AssertionError("接口data不是字符串时必须失败")
except RuntimeError as exc:
    assert "data" in str(exc)
try:
    original_text_from_fetch_payload({"code": 400, "msg": "获取书籍信息失败", "data": ""})
    raise AssertionError("接口code失败时必须失败")
except RuntimeError as exc:
    assert "获取书籍信息失败" in str(exc)

assert method_for_ai_index({"method_sequence": ["high_imitation", "opening_instruction", "instruction"]}, 1) == "high_imitation"

original_start_auto_queue_job = main.start_auto_queue_job
original_prefetch_originals_for_tasks = main.prefetch_originals_for_tasks
push_test_id = "999999999999999999001"
paused_id = "999999999999999999002"
portal_context_push_id = "999999999999999999012"
duplicate_name_ids = ["999999999999999999003", "999999999999999999004", "999999999999999999005", "999999999999999999008"]
try:
    original_push_app_config = read_json(CONFIG_APP, {})
    push_app_config = main.normalize_app_config(original_push_app_config)
    push_app_config["workflow"]["auto_queue_enabled"] = True
    push_app_config["workflow"]["global_auto_queue_enabled"] = True
    push_app_config["integrations"]["workbench_push_enabled"] = True
    write_json(CONFIG_APP, push_app_config)
    captured_push_queue = {}

    def fake_start_auto_queue_job(trigger, candidate_ids=None):
        captured_push_queue["trigger"] = trigger
        captured_push_queue["candidate_ids"] = list(candidate_ids or [])
        return {"started": False, "status": "busy", "job_id": "job_active_test", "queued_count": len(candidate_ids or [])}

    def fake_prefetch_originals_for_tasks(ids):
        captured_push_queue["prefetch_ids"] = list(ids or [])

    main.start_auto_queue_job = fake_start_auto_queue_job
    main.prefetch_originals_for_tasks = fake_prefetch_originals_for_tasks
    main.safe_unlink(main.permanent_delete_path(push_test_id), main.PERMANENT_DELETE_DIR)
    main.safe_unlink(main.permanent_delete_path(paused_id), main.PERMANENT_DELETE_DIR)
    batch_delete_tasks(TaskBatchRequest(ids=[push_test_id, portal_context_push_id], mode="selected"))
    push_result = push_workbench_books(
        WorkbenchPushRequest(
            platform_id="2",
            books=[
                WorkbenchPushBook(
                    updated_time="2026-08-21 08:21:30",
                    book_id=push_test_id,
                    book_name="假失忆撩死对头，她反手掏出了婚戒",
                    author="17860855",
                    category="男生情感,打脸逆袭,爽文",
                    recommendation_level="A",
                )
            ],
        )
    )
    pushed_meta = read_meta(push_test_id)
    assert push_result["status"] == "queued"
    assert push_result["accepted"] == 1
    assert push_result["results"][0]["status"] == "accepted"
    assert captured_push_queue["trigger"] == "workbench_push"
    assert captured_push_queue["candidate_ids"] == [push_test_id]
    assert captured_push_queue["prefetch_ids"] == [push_test_id]
    assert pushed_meta["book_name"] == "假失忆撩死对头，她反手掏出了婚戒"
    assert pushed_meta["tags"] == "男生情感,打脸逆袭,爽文"
    assert pushed_meta["reason"] == "男生情感,打脸逆袭,爽文"
    assert pushed_meta["classify_status"] == "waiting_classify"
    assert pushed_meta["style"] == ""
    assert pushed_meta["gender"] == ""

    captured_push_queue.clear()
    portal_push_token = main.CURRENT_ACCESS_CONTEXT.set(
        {
            "mode": "portal",
            "owner_type": main.OWNER_USER,
            "owner_id": push_scope_user_id,
            "user_id": push_scope_user_id,
            "username": push_scope_user_id,
            "display_name": push_scope_user_id,
            "is_local_admin": False,
        }
    )
    try:
        portal_push_result = push_workbench_books(
            WorkbenchPushRequest(
                platform_id="2",
                books=[
                    WorkbenchPushBook(
                        updated_time="2026-08-21 08:22:00",
                        book_id=portal_context_push_id,
                        book_name="portal context push must still be system",
                        author="17860855",
                        category="system-only-push",
                        recommendation_level="A",
                    )
                ],
            )
        )
    finally:
        main.CURRENT_ACCESS_CONTEXT.reset(portal_push_token)
    portal_push_meta = read_meta(portal_context_push_id)
    assert portal_push_result["accepted"] == 1
    assert portal_push_meta["owner_type"] == main.OWNER_SYSTEM
    assert portal_push_meta["owner_id"] == main.SYSTEM_OWNER_ID
    assert captured_push_queue["candidate_ids"] == [portal_context_push_id]

    batch_delete_tasks(TaskBatchRequest(ids=duplicate_name_ids, mode="selected"))
    captured_push_queue.clear()
    duplicate_name_result = push_workbench_books(
        WorkbenchPushRequest(
            platform_id="2",
            books=[
                WorkbenchPushBook(
                    updated_time="2026-08-21 08:23:30",
                    book_id=duplicate_name_ids[0],
                    book_name="Exact Duplicate Name",
                    author="author-a",
                    category="category-a",
                    recommendation_level="A",
                ),
                WorkbenchPushBook(
                    updated_time="2026-08-21 08:24:30",
                    book_id=duplicate_name_ids[1],
                    book_name="Exact Duplicate Name",
                    author="author-b",
                    category="category-b",
                    recommendation_level="A",
                ),
                WorkbenchPushBook(
                    updated_time="2026-08-21 08:25:30",
                    book_id=duplicate_name_ids[2],
                    book_name="Exact Duplicate Name X",
                    author="author-c",
                    category="category-c",
                    recommendation_level="A",
                ),
            ],
        )
    )
    assert duplicate_name_result["accepted"] == 2
    assert duplicate_name_result["skipped_duplicate"] == 1
    assert [item["status"] for item in duplicate_name_result["results"]] == ["accepted", "skipped_duplicate", "accepted"]
    assert read_meta(duplicate_name_ids[0])["book_name"] == "Exact Duplicate Name"
    assert read_meta(duplicate_name_ids[1]) == {}
    assert read_meta(duplicate_name_ids[2])["book_name"] == "Exact Duplicate Name X"
    assert captured_push_queue["candidate_ids"] == [duplicate_name_ids[0], duplicate_name_ids[2]]

    captured_push_queue.clear()
    existing_name_result = push_workbench_books(
        WorkbenchPushRequest(
            platform_id="2",
            books=[
                WorkbenchPushBook(
                    updated_time="2026-08-21 08:26:30",
                    book_id=duplicate_name_ids[3],
                    book_name="Exact Duplicate Name",
                    author="author-d",
                    category="category-d",
                    recommendation_level="A",
                )
            ],
        )
    )
    assert existing_name_result["accepted"] == 0
    assert existing_name_result["skipped_duplicate"] == 1
    assert existing_name_result["results"][0]["status"] == "skipped_duplicate"
    assert read_meta(duplicate_name_ids[3]) == {}
    assert captured_push_queue == {}

    batch_delete_tasks(TaskBatchRequest(ids=[paused_id], mode="selected"))
    captured_push_queue.clear()
    paused_config = main.normalize_app_config(read_json(CONFIG_APP, {}))
    paused_config["workflow"]["auto_queue_enabled"] = False
    write_json(CONFIG_APP, paused_config)
    paused_result = push_workbench_books(
        WorkbenchPushRequest(
            platform_id="2",
            books=[
                WorkbenchPushBook(
                    updated_time="2026-08-21 08:22:30",
                    book_id=paused_id,
                    book_name="paused auto queue push test",
                    author="17860855",
                    category="现代女主,爽文",
                    recommendation_level="A",
                )
            ],
        )
    )
    paused_meta = read_meta(paused_id)
    assert paused_result["status"] == "paused"
    assert paused_result["accepted"] == 1
    assert paused_result["auto_queue_enabled"] is False
    assert captured_push_queue == {}
    assert paused_meta["queue_status"] == "pending"
finally:
    main.start_auto_queue_job = original_start_auto_queue_job
    main.prefetch_originals_for_tasks = original_prefetch_originals_for_tasks
    write_json(CONFIG_APP, original_push_app_config)
    batch_delete_tasks(TaskBatchRequest(ids=[push_test_id, paused_id, portal_context_push_id, *duplicate_name_ids], mode="selected"))
    main.safe_unlink(main.permanent_delete_path(push_test_id), main.PERMANENT_DELETE_DIR)
    main.safe_unlink(main.permanent_delete_path(paused_id), main.PERMANENT_DELETE_DIR)

disabled_push_id = "999999999999999999011"
disabled_push_config_backup = read_json(CONFIG_APP, {})
try:
    batch_delete_tasks(TaskBatchRequest(ids=[disabled_push_id], mode="selected"))
    cfg = main.normalize_app_config(disabled_push_config_backup)
    cfg["integrations"]["workbench_push_enabled"] = False
    write_json(CONFIG_APP, cfg)
    disabled_push = push_workbench_books(
        WorkbenchPushRequest(
            platform_id="2",
            books=[WorkbenchPushBook(book_id=disabled_push_id, book_name="disabled push should not create")],
        )
    )
    assert disabled_push["status"] == "disabled", disabled_push
    assert read_meta(disabled_push_id) == {}
finally:
    write_json(CONFIG_APP, disabled_push_config_backup)
    batch_delete_tasks(TaskBatchRequest(ids=[disabled_push_id], mode="selected"))

bookid_fetch_ids = ["999999999999999999009", "999999999999999999010"]
bookid_state_path = main.bookid_fetch_state_path(main.OWNER_SYSTEM, main.SYSTEM_OWNER_ID)
bookid_state_backup = read_json(bookid_state_path, None) if bookid_state_path.exists() else None
original_bookid_app_config = read_json(CONFIG_APP, {})
original_start_auto_queue_job = main.start_auto_queue_job
try:
    batch_delete_tasks(TaskBatchRequest(ids=bookid_fetch_ids, mode="selected"))
    if bookid_state_path.exists():
        main.safe_unlink(bookid_state_path, main.BOOKID_FETCH_STATE_DIR)
    cfg = main.normalize_app_config(original_bookid_app_config)
    cfg["workflow"]["auto_queue_enabled"] = True
    cfg["workflow"]["global_auto_queue_enabled"] = True
    cfg["integrations"]["bookid_fetch_enabled"] = True
    cfg["integrations"]["bookid_fetch_platform_id"] = "2"
    write_json(CONFIG_APP, cfg)
    write_json(bookid_state_path, {"next_run_at": "2099-01-01T00:00:00"})
    previous_cfg = main.normalize_app_config(cfg)
    previous_cfg["integrations"]["bookid_fetch_enabled"] = False
    assert main.maybe_wake_bookid_fetch_after_config_save(previous_cfg, cfg) is True
    assert read_json(bookid_state_path, {})["next_run_at"] == ""
    write_json(bookid_state_path, {"next_run_at": "2099-01-01T00:00:00"})
    assert main.maybe_wake_bookid_fetch_after_config_save(cfg, cfg) is True
    assert read_json(bookid_state_path, {})["next_run_at"] == ""
    captured_bookid_queue = {}

    def fake_bookid_start_auto_queue_job(trigger, candidate_ids=None, **kwargs):
        captured_bookid_queue["trigger"] = trigger
        captured_bookid_queue["candidate_ids"] = list(candidate_ids or [])
        return {"started": False, "status": "idle", "job_id": "", "queued_count": len(candidate_ids or [])}

    main.start_auto_queue_job = fake_bookid_start_auto_queue_job
    first_fetch = run_bookid_fetch(
        BookIdFetchRunRequest(input_text=f"{bookid_fetch_ids[0]}\n{bookid_fetch_ids[0]}, {bookid_fetch_ids[1]}", platform_id="2"),
        trigger="test",
    )
    assert first_fetch["accepted"] == 2, first_fetch
    assert first_fetch["skipped_duplicate"] == 1, first_fetch
    assert first_fetch["queued_count"] == 2, first_fetch
    assert first_fetch["will_process"] is True, first_fetch
    assert first_fetch["queue_status"] == "idle", first_fetch
    assert captured_bookid_queue["trigger"] == "bookid_fetch"
    assert captured_bookid_queue["candidate_ids"] == bookid_fetch_ids
    first_meta = read_meta(bookid_fetch_ids[0])
    assert first_meta["book_name"] == "待抓取书名"
    assert first_meta["queue_source"] == main.BOOKID_FETCH_SOURCE
    assert first_meta["parse_mode"] == main.BOOKID_PARSE_MODE
    assert first_meta["classify_status"] == "waiting_bookinfo"
    assert first_meta["original_status"] == "waiting_fetch"

    captured_bookid_queue.clear()
    second_fetch = run_bookid_fetch(
        BookIdFetchRunRequest(input_text="\n".join(bookid_fetch_ids), platform_id="2"),
        trigger="test",
    )
    assert second_fetch["accepted"] == 0, second_fetch
    assert second_fetch["skipped_duplicate"] == 2, second_fetch
    assert captured_bookid_queue == {}
finally:
    main.start_auto_queue_job = original_start_auto_queue_job
    write_json(CONFIG_APP, original_bookid_app_config)
    batch_delete_tasks(TaskBatchRequest(ids=bookid_fetch_ids, mode="selected"))
    if bookid_state_backup is None:
        if bookid_state_path.exists():
            main.safe_unlink(bookid_state_path, main.BOOKID_FETCH_STATE_DIR)
    else:
        write_json(bookid_state_path, bookid_state_backup)

date_fast_target_id = "999999999999999999006"
date_fast_other_id = "999999999999999999007"
original_web_submit_summary = main.web_submit_summary
try:
    batch_delete_tasks(TaskBatchRequest(ids=[date_fast_target_id, date_fast_other_id], mode="selected"))
    for book_id, pushed_at in (
        (date_fast_target_id, "2099-01-02T10:00:00"),
        (date_fast_other_id, "2099-01-01T10:00:00"),
    ):
        write_json(
            meta_path(book_id),
            {
                "book_id": book_id,
                "book_name": f"date fast filter {book_id}",
                "owner_type": main.OWNER_LOCAL,
                "owner_id": main.LOCAL_ADMIN_ID,
                "status": "done",
                "queue_status": "done",
                "original_status": "done",
                "pushed_at": pushed_at,
                "updated_at": pushed_at,
            },
        )
    summary_calls = []

    def fake_web_submit_summary(book_id, meta=None, expected_versions=None, ready_versions=None, cfg=None):
        summary_calls.append(book_id)
        return {
            "site_submit_status": "",
            "site_submit_done_versions": [],
            "site_submit_failed_versions": [],
            "site_submit_missing_versions": [],
            "site_submit_pending_versions": [],
            "site_submit_waiting_generate_versions": [],
            "site_submit_ready_versions": [],
            "site_submit_expected_versions": [],
            "site_submit_group_id": "",
            "site_submit_error": "",
            "site_submit_updated_at": "",
        }

    main.web_submit_summary = fake_web_submit_summary
    listed = main.list_tasks("date", "2099-01-02")
    listed_ids = [item["id"] for item in listed]
    assert date_fast_target_id in listed_ids
    assert date_fast_other_id not in listed_ids
    assert summary_calls == [date_fast_target_id]
finally:
    main.web_submit_summary = original_web_submit_summary
    batch_delete_tasks(TaskBatchRequest(ids=[date_fast_target_id, date_fast_other_id], mode="selected"))

stale_job_id = "job_stale_check"
stale_job_path = main.process_job_path(stale_job_id)
original_stale_job = read_json(stale_job_path, {}) if stale_job_path.exists() else None
try:
    write_json(
        stale_job_path,
        {
            "id": stale_job_id,
            "status": "running",
            "started_at": "2026-08-21T11:02:17",
            "steps": [],
            "result": None,
            "error": "",
        },
    )
    stale_job = main.read_process_job(stale_job_id)
    assert stale_job["status"] == "failed"
    assert "中断" in stale_job["error"]
finally:
    if original_stale_job is None:
        stale_job_path.unlink(missing_ok=True)
    else:
        write_json(stale_job_path, original_stale_job)

assert main.PROCESS_JOB_LOCK.acquire(blocking=False)
try:
    main.ACTIVE_PROCESS_JOB_ID = "job_active_delete_check"
    try:
        batch_delete_tasks(TaskBatchRequest(ids=[], mode="all"))
        raise AssertionError("处理任务运行时必须禁止删除任务")
    except main.ProcessBusyError as exc:
        assert exc.active_job_id == "job_active_delete_check"
finally:
    main.ACTIVE_PROCESS_JOB_ID = ""
    main.PROCESS_JOB_LOCK.release()

assert method_for_ai_index({"method_sequence": ["high_imitation", "opening_instruction", "instruction"]}, 4) == "high_imitation"
assert method_for_ai_index(
    {
        "method_sequence": ["high_imitation", "opening_instruction", "instruction"],
        "ai_slot_methods": {"ai1": "instruction", "ai2": "high_imitation"},
    },
    1,
) == "instruction"
assert method_for_ai_index(
    {
        "method_sequence": ["instruction"],
        "ai_slot_methods": {"ai2": "opening_instruction"},
    },
    2,
) == "opening_instruction"

normalized_opening = normalize_opening_item(
    {
        "id": "opening_old",
        "name": "旧开头",
        "category": "现代女主",
        "gender": "女频",
        "general_phrase": "我是【剧情锚点】。",
    }
)
assert normalized_opening["style"] == "现代女主"
assert "category" not in normalized_opening
assert "gender" not in normalized_opening

original_opening_config = read_json(CONFIG_OPENING_PHRASES, {})
try:
    opening_data = normalize_opening_library_data(
        {
            "categories": ["现代女主"],
            "items": [
                {"id": "opening_a", "name": "现代女主开头", "category": "现代女主", "content": "现代女主骨架", "enabled": True},
                {"id": "opening_b", "name": "古风开头", "category": "古风虐文", "content": "古风骨架", "enabled": True},
                {"id": "opening_c", "name": "古风开头二", "category": "古风虐文", "content": "古风骨架二", "enabled": True},
            ],
        }
    )
    write_json(CONFIG_OPENING_PHRASES, opening_data)
    with mock.patch.object(main.secrets, "choice", side_effect=lambda candidates: candidates[-1]) as random_choice:
        chosen = choose_opening_phrase({"style": "古风虐文", "book_name": "测试"})
    candidate_ids = {item["id"] for item in random_choice.call_args.args[0]}
    assert candidate_ids == {"opening_b", "opening_c"}
    assert chosen["id"] == "opening_c"
    assert chosen["style"] == "古风虐文"
    assert "category" not in chosen
    assert choose_opening_phrase({"style": "不存在的风格", "book_name": "测试"}) == {}
    explicitly_chosen = choose_opening_phrase({"style": "古风虐文", "opening_phrase_id": "opening_a"})
    assert explicitly_chosen["id"] == "opening_a"
finally:
    write_json(CONFIG_OPENING_PHRASES, original_opening_config)

rewrite_profiles = {
    "profiles": [
        {"id": "template_a", "name": "模板甲", "system_prompt": "系统甲", "user_prompt_template": "用户甲 {book_name}", "response_mode": "changed_lines_json", "enabled": True},
        {"id": "template_b", "name": "模板乙", "system_prompt": "系统乙", "user_prompt_template": "用户乙 {book_name}", "response_mode": "changed_lines_json", "enabled": True},
    ]
}
with (
    mock.patch.object(main, "app_config", return_value={"rewrite": {"default_template_id": "template_b"}}),
    mock.patch.object(main, "read_json", return_value=rewrite_profiles),
):
    rewrite_messages, rewrite_selected = main.build_rewrite_messages(
        {"book_id": "template_test", "book_name": "模板应用测试", "style": "现代女主", "gender": "女频"},
        "原文",
        "待处理原文",
        "锚点原文",
        5,
        1,
        "instruction",
    )
assert rewrite_selected["rewrite_template_id"] == "template_b"
assert rewrite_selected["rewrite_template_name"] == "模板乙"
assert rewrite_messages[0]["content"] == "系统乙"
assert rewrite_messages[1]["content"] == "用户乙 模板应用测试"

merged_text, patch_info = merge_changed_block_with_original(
    ["甲行", "乙行", "丙行", "丁行"],
    "新甲行\n新乙行",
    2,
)
assert "新甲行" in merged_text
assert "新乙行" in merged_text
assert "丙行" in merged_text
assert "丁行" in merged_text
assert "甲行" not in merged_text.splitlines()
assert "乙行" not in merged_text.splitlines()
assert patch_info["delete_line_count"] == 2

ai_rule = normalize_ai_rule_suggestions(
    "sensitive",
    {"rules": [{"find": "敏感词", "replace": "", "enabled": True}]},
)
assert ai_rule["rules"][0]["find"] == "敏感词"
layout_rule = normalize_ai_rule_suggestions(
    "layout_rules",
    {
        "layout_rules": {"line_len_max": 18, "enable_len_wrap": True, "indent_spaces": 2},
        "layout": {"apply_to_ai": True, "drop_empty_lines": True},
    },
)
assert "line_len_max" not in layout_rule["layout_rules"]
assert layout_rule["layout_rules"]["indent_spaces"] == 2
chapter_rule = normalize_ai_rule_suggestions(
    "chapter_exact_rules",
    {"chapter_exact_rules": [{"find": "^第1章", "replace": "", "enabled": True}]},
)
assert chapter_rule["chapter_exact_rules"][0]["find"] == "^第1章"

original_app_config = read_json(CONFIG_APP, {})
try:
    write_json(CONFIG_APP, {"layout": {"apply_to_ai": False}})
    assert process_document_text("测试。。", "ai") == "测试。。"
finally:
    write_json(CONFIG_APP, original_app_config)

original_app_config = read_json(CONFIG_APP, {})
original_sensitive_config = read_json(CONFIG_SENSITIVE, [])
original_layout_rules = read_json(CONFIG_LAYOUT_RULES, {})
original_chat_completion = main.chat_completion
original_ai_ready = main.ai_ready
try:
    write_json(CONFIG_LAYOUT_RULES, {"apply_sensitive_replace": True})
    write_json(
        CONFIG_SENSITIVE,
        {
            "groups": [
                {
                    "name": "敏感词测试",
                    "enabled": True,
                    "apply_to_original": True,
                    "apply_to_ai": True,
                    "rules": [{"find": "禁词", "replace": "合规", "enabled": True}],
                }
            ]
        },
    )
    write_json(
        CONFIG_APP,
        {
            "workflow": {"skip_short_original": False},
            "layout": {"apply_to_original": True, "apply_to_ai": True, "apply_sensitive": True},
            "sensitive_ai": {"enabled": True},
        },
    )
    assert "禁词" in process_document_text("这句有禁词。", "original")
    assert "合规" in process_document_text("这句有禁词。", "ai")

    write_json(
        CONFIG_APP,
        {
            "workflow": {"skip_short_original": False},
            "layout": {"apply_to_original": True, "apply_to_ai": True, "apply_sensitive": True},
            "sensitive_ai": {"enabled": False},
        },
    )
    processed_original, sensitive_info = process_original_text(
        "9999999999999999996",
        "这句有禁词。",
        {"book_id": "9999999999999999996"},
        app_config(),
    )
    assert "合规" in processed_original
    assert processed_original.strip() == "\u5408\u89c4"
    assert sensitive_info["mode"] == "replace"
    replace_fixed = read_json(main.sensitive_fixed_path("9999999999999999996"), {})
    assert replace_fixed["strategy"] == "local"
    assert replace_fixed["items"][0]["source"] == "local_replace"

    write_json(
        CONFIG_SENSITIVE,
        {
            "groups": [
                {
                    "name": "\u6574\u53e5\u5220\u9664\u6d4b\u8bd5",
                    "enabled": True,
                    "apply_to_original": True,
                    "apply_to_ai": True,
                    "rules": [{"find": "\u5220\u8bcd", "replace": "", "enabled": True}],
                }
            ]
        },
    )
    deleted_original, deleted_info = process_original_text(
        "9999999999999999996",
        "\u8fd9\u53e5\u6709\u5220\u8bcd\u3002\u4e0b\u4e00\u53e5\u4fdd\u7559\u3002",
        {"book_id": "9999999999999999996"},
        app_config(),
    )
    assert "\u5220\u8bcd" not in deleted_original
    assert "\u8fd9\u53e5\u6709" not in deleted_original
    assert "\u4e0b\u4e00\u53e5\u4fdd\u7559" in deleted_original
    assert deleted_info["status"] == "done"

    write_json(
        CONFIG_SENSITIVE,
        {
            "groups": [
                {
                    "name": "敏感词AI部分失败测试",
                    "enabled": True,
                    "apply_to_original": True,
                    "apply_to_ai": True,
                    "rules": [
                        {"find": "禁词", "replace": "合规", "enabled": True},
                        {"find": "坏词", "replace": "稳妥", "enabled": True},
                    ],
                }
            ]
        },
    )
    write_json(
        CONFIG_APP,
        {
            "workflow": {"skip_short_original": False},
            "layout": {"apply_to_original": True, "apply_to_ai": True, "apply_sensitive": True},
            "sensitive_ai": {"enabled": True, "retries": 0},
        },
    )

    sensitive_group_calls = []

    def fake_sensitive_group_chat_completion(messages, purpose="rewrite", temperature=None):
        assert purpose == "sensitive_fix"
        payload = json.loads(messages[-1]["content"])
        sensitive_group_calls.append(payload)
        assert len(payload["hits"]) == 2
        return json.dumps(
            {
                "results": [
                    {
                        "hit_index": payload["hits"][0]["hit_index"],
                        "fixed_text": "这句已合规。",
                    }
                ]
            },
            ensure_ascii=False,
        )

    main.ai_ready = lambda cfg=None, purpose="": True
    main.chat_completion = fake_sensitive_group_chat_completion
    try:
        process_original_text(
            "9999999999999999996",
            "这句有禁词。那句有坏词。",
            {"book_id": "9999999999999999996"},
            app_config(),
        )
        raise AssertionError("incomplete sensitive group output must wait instead of writing a partial response")
    except main.AIServiceUnavailableError:
        pass
    assert len(sensitive_group_calls) == 2
    group_fixed = read_json(main.sensitive_fixed_path("9999999999999999996"), {})
    assert group_fixed["strategy"] == "group"
    assert group_fixed["status"] == "waiting_ai_service"
    assert group_fixed["fixed_count"] == 0
    assert not group_fixed["items"]

    def fake_sensitive_leak_chat_completion(messages, purpose="rewrite", temperature=None):
        assert purpose == "sensitive_fix"
        payload = json.loads(messages[-1]["content"])
        return json.dumps(
            {
                "results": [
                    {
                        "hit_index": payload["hits"][0]["hit_index"],
                        "fixed_text": "\u8fd9\u53e5\u4ecd\u6709\u7981\u8bcd\u3002",
                    }
                ]
            },
            ensure_ascii=False,
        )

    main.chat_completion = fake_sensitive_leak_chat_completion
    leak_original, leak_info = process_original_text(
        "9999999999999999996",
        "\u8fd9\u53e5\u6709\u7981\u8bcd\u3002",
        {"book_id": "9999999999999999996"},
        app_config(),
    )
    assert "\u7981\u8bcd" not in leak_original
    assert leak_original.strip() == "\u5408\u89c4"
    assert leak_info["status"] == "done"
    leak_fixed = read_json(main.sensitive_fixed_path("9999999999999999996"), {})
    assert leak_fixed["items"][0]["source"] == "local_fallback"
    assert leak_fixed["items"][0]["status"] == "fallback"

    def fake_ai_unavailable(messages, purpose="rewrite", temperature=None):
        raise RuntimeError("AI请求失败 HTTP 401: Invalid token")

    main.chat_completion = fake_ai_unavailable
    waiting_rows, waiting_errors = classify_missing_rows(
        [
            {
                "book_id": "9999999999999999996",
                "book_name": "等待AI服务测试",
                "style": "",
                "gender": "",
                "tags": "现代言情",
                "reason": "",
            }
        ]
    )
    assert waiting_rows[0]["classify_status"] == "waiting_ai_service"
    assert "AI服务暂不可用" in waiting_rows[0]["classify_error"]
    assert waiting_errors

    try:
        process_original_text(
            "9999999999999999996",
            "这句有禁词。",
            {"book_id": "9999999999999999996"},
            app_config(),
        )
        raise AssertionError("sensitive AI service outage should wait instead of fallback")
    except main.AIServiceUnavailableError:
        pass
    waiting_fixed = read_json(main.sensitive_fixed_path("9999999999999999996"), {})
    assert waiting_fixed["status"] == "waiting_ai_service"
    assert waiting_fixed["fixed_count"] == 0
    assert not waiting_fixed["items"]

    ai_wait_id = "9999999999999999995"
    original_path(ai_wait_id).parent.mkdir(parents=True, exist_ok=True)
    original_path(ai_wait_id).write_text(("这是用于AI生成等待测试的原文。\n" * 120), encoding="utf-8")
    write_json(
        meta_path(ai_wait_id),
        {
            "id": ai_wait_id,
            "book_id": ai_wait_id,
            "book_name": "AI生成等待测试",
            "platform_id": "1",
            "platform_name": "测试平台",
            "style": "现代言情",
            "gender": "女频",
            "original_status": "done",
            "original_chars": 2400,
            "ai_count": 3,
            "status": "original_done",
            "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
        },
    )
    waiting_ai_meta = main.generate_ai_for_task(ai_wait_id, 3, missing_only=True)
    assert waiting_ai_meta["ai_status"] == "waiting_ai_service", waiting_ai_meta
    assert waiting_ai_meta["ai_generated_count"] == 0
    assert not ai_path(ai_wait_id, 1).exists()

    write_json(
        CONFIG_APP,
        {
            "workflow": {"skip_short_original": False},
            "layout": {"apply_to_original": True, "apply_to_ai": True, "apply_sensitive": True},
            "sensitive_ai": {"enabled": True, "group_hits": False, "concurrency": 1, "retries": 0},
        },
    )
    sensitive_single_calls = []

    def fake_sensitive_single_chat_completion(messages, purpose="rewrite", temperature=None):
        assert purpose == "sensitive_fix"
        sensitive_single_calls.append(messages[-1]["content"])
        return "逐条已合规。"

    main.chat_completion = fake_sensitive_single_chat_completion
    single_original, single_info = process_original_text(
        "9999999999999999996",
        "这句有禁词。那句有坏词。",
        {"book_id": "9999999999999999996"},
        app_config(),
    )
    assert "禁词" not in single_original
    assert "坏词" not in single_original
    assert len(sensitive_single_calls) == 2
    assert single_info["status"] == "done"
    assert single_info["fixed_count"] == 2
    single_fixed = read_json(main.sensitive_fixed_path("9999999999999999996"), {})
    assert single_fixed["strategy"] == "single"
    assert all(item["source"] == "ai_single" for item in single_fixed["items"])

    neutralized = neutralize_sensitive_snippet("“我长大要当小三。”孩子在一起玩。你把孩子逼成什么样。", "小三、玩、逼")
    assert "小三" not in neutralized
    assert "玩" not in neutralized
    assert "逼" not in neutralized
    assert "第三者" in neutralized
finally:
    main.chat_completion = original_chat_completion
    main.ai_ready = original_ai_ready
    write_json(CONFIG_APP, original_app_config)
    write_json(CONFIG_SENSITIVE, original_sensitive_config)
    write_json(CONFIG_LAYOUT_RULES, original_layout_rules)
    batch_delete_tasks(TaskBatchRequest(ids=["9999999999999999996"], mode="selected"))
    batch_delete_tasks(TaskBatchRequest(ids=["9999999999999999995"], mode="selected"))

original_app_config = read_json(CONFIG_APP, {})
original_layout_rules = read_json(CONFIG_LAYOUT_RULES, {})
original_symbol_rules = read_json(CONFIG_SYMBOL_RULES, {})
try:
    write_json(CONFIG_APP, {"layout": {"apply_to_ai": True, "apply_symbol_rules": True}})
    write_json(
        CONFIG_LAYOUT_RULES,
        {
            "enable_len_wrap": True,
            "line_len_min": 1,
            "line_len_max": 6,
            "delimiters": ["。"],
            "drop_empty_lines": True,
        },
    )
    write_json(
        CONFIG_SYMBOL_RULES,
        {
            "enable_symbol_trim": True,
            "symbol_trim_positions": "2",
            "symbol_trim_allow_adjacent": False,
            "symbol_rules": [{"find": "，", "replace": "", "enabled": True}],
            "pair_fill_rules": [],
        },
    )
    auto_lines = process_document_text("甲，乙丙丁戊己庚。", "ai").splitlines()
    assert auto_lines[0] == "甲，"
    write_json(
        CONFIG_SYMBOL_RULES,
        {
            "enable_symbol_trim": False,
            "symbol_trim_positions": "2",
            "symbol_trim_allow_adjacent": False,
            "symbol_rules": [{"find": "，", "replace": "", "enabled": True}],
            "pair_fill_rules": [],
        },
    )
    write_json(
        CONFIG_LAYOUT_RULES,
        {
            "enable_len_wrap": True,
            "line_len_min": 1,
            "line_len_max": 6,
            "delimiters": ["。"],
            "drop_empty_lines": True,
        },
    )
    no_symbol_lines = process_document_text("甲，乙丙丁戊己庚。", "ai").splitlines()
    assert no_symbol_lines == ["甲，乙丙丁戊己庚。"]
finally:
    write_json(CONFIG_APP, original_app_config)
    write_json(CONFIG_LAYOUT_RULES, original_layout_rules)
    write_json(CONFIG_SYMBOL_RULES, original_symbol_rules)

original_app_config = read_json(CONFIG_APP, {})
original_symbol_rules = read_json(CONFIG_SYMBOL_RULES, {})
try:
    write_json(
        CONFIG_APP,
        {
            "workflow": {"skip_short_original": False},
            "layout": {
                "apply_to_original": True,
                "apply_to_ai": True,
                "apply_sensitive": False,
                "apply_chapter_cleanup": False,
                "apply_symbol_rules": True,
                "apply_pair_fill": False,
                "drop_empty_lines": True,
                "trim_lines": True,
            }
        },
    )
    write_json(
        CONFIG_SYMBOL_RULES,
        {
            "enable_symbol_trim": True,
            "symbol_trim_positions": "14,15,32,33",
            "symbol_trim_allow_adjacent": True,
            "symbol_rules": [
                {"find": "，", "replace": "", "enabled": True},
                {"find": "。", "replace": "", "enabled": True},
                {"find": "？", "replace": "", "enabled": True},
            ],
            "pair_fill_rules": [],
        },
    )
    assert process_document_text("abcdefghijklm，后续内容", "original") == "abcdefghijklm，\n后续内容"
    assert process_document_text("abcdefghijklmn。后续内容", "ai") == "abcdefghijklmn。\n后续内容"
    assert process_document_text("abcdefghijklmnopqrstuvwxyzabcde？后续内容", "ai") == "abcdefghijklmnopqrstuvwxyzabcde？\n后续内容"
    assert process_document_text("abcdef，离命中位置太早", "ai") == "abcdef，离命中位置太早"
finally:
    write_json(CONFIG_APP, original_app_config)
    write_json(CONFIG_SYMBOL_RULES, original_symbol_rules)

original_app_config = read_json(CONFIG_APP, {})
original_chapter_rules = read_json(CONFIG_CHAPTER_RULES, {})
chapter_apply_id = "9999999999999999991"
batch_delete_tasks(TaskBatchRequest(ids=[chapter_apply_id], mode="selected"))
try:
    write_json(
        CONFIG_APP,
        {
            "workflow": {"skip_short_original": False},
            "layout": {
                "apply_to_original": True,
                "apply_to_ai": True,
                "apply_sensitive": False,
                "apply_chapter_cleanup": True,
                "apply_symbol_rules": False,
                "apply_pair_fill": False,
                "drop_empty_lines": True,
                "trim_lines": True,
            }
        },
    )
    write_json(
        CONFIG_CHAPTER_RULES,
        {
            "chapter_cleanup_enabled": True,
            "chapter_remove_standalone": True,
            "chapter_remove_inline": True,
            "chapter_exact_rules": [
                {"find": r"^\s*第\s*(?:[一二三四五六七八九十百千万两]+|0*\d+)\s*章\s*$", "replace": "章节标题", "enabled": True}
            ],
            "chapter_inline_rules": [
                {"find": r"^\s*第\s*(?:[一二三四五六七八九十百千万两]+|0*\d+)\s*章\s*.+$", "replace": "章节标题开头整行", "enabled": True}
            ],
            "chapter_builtin_exact_rules": [],
            "chapter_builtin_inline_rules": [],
        },
    )
    chapter_processed = process_document_text("第1章 我重生了\n第二章她终于醒来\n第十二章：新的开始\n真正正文", "original")
    assert "第1章" not in chapter_processed
    assert "我重生了" not in chapter_processed
    assert "第二章她终于醒来" not in chapter_processed
    assert "第十二章：新的开始" not in chapter_processed
    assert chapter_processed == "真正正文"
    write_json(
        meta_path(chapter_apply_id),
        {
            "book_id": chapter_apply_id,
            "book_name": "章节规则落地测试",
            "style": "现代女主",
            "gender": "女频",
            "status": "original_lost",
            "original_status": "failed",
        },
    )
    original_raw_path(chapter_apply_id).parent.mkdir(parents=True, exist_ok=True)
    original_raw_path(chapter_apply_id).write_text("第1章 我重生了\n真正正文", encoding="utf-8")
    apply_result = apply_rules_to_task(chapter_apply_id, "original")
    assert apply_result["original"] is True
    assert apply_result["original_source"] == "original_raw"
    assert original_path(chapter_apply_id).read_text(encoding="utf-8") == "真正正文"
finally:
    write_json(CONFIG_APP, original_app_config)
    write_json(CONFIG_CHAPTER_RULES, original_chapter_rules)
    batch_delete_tasks(TaskBatchRequest(ids=[chapter_apply_id], mode="selected"))

fake_id = "9999999999999999999"
write_json(
    meta_path(fake_id),
    {
        "book_id": fake_id,
        "book_name": "删除测试",
        "style": "家庭奇葩",
        "gender": "女频",
        "status": "original_failed",
        "original_status": "failed",
    },
)
original_path(fake_id).parent.mkdir(parents=True, exist_ok=True)
original_path(fake_id).write_text("原文", encoding="utf-8")
ai_path(fake_id, 1).parent.mkdir(parents=True, exist_ok=True)
ai_path(fake_id, 1).write_text("AI", encoding="utf-8")
log_path(fake_id).parent.mkdir(parents=True, exist_ok=True)
log_path(fake_id).write_text("{}", encoding="utf-8")
write_json(web_submit_result_path(fake_id), {"status": "failed", "versions": {"ai1": {"status": "failed"}}})
web_submit_log_path(fake_id).parent.mkdir(parents=True, exist_ok=True)
web_submit_log_path(fake_id).write_text("{}", encoding="utf-8")
delete_result = batch_delete_tasks(TaskBatchRequest(ids=[fake_id], mode="selected"))
assert delete_result["deleted"] == 1
assert not meta_path(fake_id).exists()
assert not original_path(fake_id).exists()
assert not ai_path(fake_id, 1).exists()
assert not log_path(fake_id).exists()
assert not web_submit_result_path(fake_id).exists()
assert not web_submit_log_path(fake_id).exists()

old_cleanup_id = "9999999999999999986"
today_cleanup_id = "9999999999999999987"
batch_delete_tasks(TaskBatchRequest(ids=[old_cleanup_id, today_cleanup_id], mode="selected"))
cleanup_now = dt.datetime.now().replace(microsecond=0)
old_cleanup_time = cleanup_now - dt.timedelta(days=5)
today_cleanup_time = cleanup_now.replace(hour=1, minute=0, second=0)
try:
    write_json(
        meta_path(old_cleanup_id),
        {
            "book_id": old_cleanup_id,
            "book_name": "旧任务清理测试",
            "style": "家庭奇葩",
            "gender": "女频",
            "status": "done",
            "created_at": old_cleanup_time.isoformat(timespec="seconds"),
            "updated_at": old_cleanup_time.isoformat(timespec="seconds"),
        },
    )
    original_path(old_cleanup_id).write_text("旧原文", encoding="utf-8")
    ai_path(old_cleanup_id, 1).parent.mkdir(parents=True, exist_ok=True)
    ai_path(old_cleanup_id, 1).write_text("旧AI", encoding="utf-8")
    for path in [meta_path(old_cleanup_id), original_path(old_cleanup_id), ai_path(old_cleanup_id, 1)]:
        os.utime(path, (old_cleanup_time.timestamp(), old_cleanup_time.timestamp()))

    write_json(
        meta_path(today_cleanup_id),
        {
            "book_id": today_cleanup_id,
            "book_name": "当天任务保留测试",
            "style": "家庭奇葩",
            "gender": "女频",
            "status": "done",
            "created_at": today_cleanup_time.isoformat(timespec="seconds"),
            "updated_at": today_cleanup_time.isoformat(timespec="seconds"),
        },
    )
    original_path(today_cleanup_id).write_text("当天原文", encoding="utf-8")
    for path in [meta_path(today_cleanup_id), original_path(today_cleanup_id)]:
        os.utime(path, (today_cleanup_time.timestamp(), today_cleanup_time.timestamp()))

    cleanup_result = main.cleanup_old_tasks(
        force=True,
        cfg={"storage": {"auto_cleanup_enabled": True, "cleanup_keep_days": 3, "cleanup_interval_days": 3}},
        now=cleanup_now,
        candidate_ids=[old_cleanup_id, today_cleanup_id],
        include_auxiliary=False,
        record_state=False,
    )
    assert cleanup_result["deleted"] == 1
    assert cleanup_result["skipped_today"] == 1
    assert not meta_path(old_cleanup_id).exists()
    assert not original_path(old_cleanup_id).exists()
    assert not ai_path(old_cleanup_id, 1).exists()
    assert meta_path(today_cleanup_id).exists()
    assert original_path(today_cleanup_id).exists()
finally:
    batch_delete_tasks(TaskBatchRequest(ids=[old_cleanup_id, today_cleanup_id], mode="selected"))

retry_id = "9999999999999999998"
write_json(
    meta_path(retry_id),
    {
        "book_id": retry_id,
        "book_name": "重试测试",
        "style": "家庭奇葩",
        "gender": "女频",
        "status": "retrying",
        "classify_status": "failed",
        "classify_error": "旧失败",
        "original_status": "done",
    },
)
original_path(retry_id).write_text("原文", encoding="utf-8")
retry_result = batch_retry_tasks(TaskBatchRequest(ids=[retry_id], mode="selected"))
assert retry_result["retried"] == 1
retry_meta = read_meta(retry_id)
assert retry_meta["classify_status"] == "input_ready"
assert retry_meta["classify_error"] == ""
batch_delete_tasks(TaskBatchRequest(ids=[retry_id], mode="selected"))

queue_classify_id = "9999999999999999985"
batch_delete_tasks(TaskBatchRequest(ids=[queue_classify_id], mode="selected"))
original_classify_missing_rows = main.classify_missing_rows
try:
    write_json(
        meta_path(queue_classify_id),
        {
            "book_id": queue_classify_id,
            "book_name": "小三带野种上门那天，摆烂少儿手撕废物人设杀疯了",
            "platform_id": "2",
            "platform_name": "番茄付费",
            "tags": "女生生活,打脸逆袭,爽文",
            "reason": "女生生活,打脸逆袭,爽文",
            "status": "queued",
            "classify_status": "waiting_classify",
        },
    )

    def fake_classify_missing_rows(rows):
        result = []
        for row in rows:
            next_row = dict(row)
            next_row["style"] = "现代女主"
            next_row["gender"] = "女频"
            next_row["classify_status"] = "classified"
            next_row["classifier_model"] = "fake-classifier"
            result.append(next_row)
        return result, []

    main.classify_missing_rows = fake_classify_missing_rows
    classify_queue_result = main.classify_queued_tasks([queue_classify_id])
    queue_classify_meta = read_meta(queue_classify_id)
    assert classify_queue_result["classified"] == 1
    assert queue_classify_meta["style"] == "现代女主"
    assert queue_classify_meta["gender"] == "女频"
    assert queue_classify_meta["classify_status"] == "classified"
finally:
    main.classify_missing_rows = original_classify_missing_rows
    batch_delete_tasks(TaskBatchRequest(ids=[queue_classify_id], mode="selected"))

auto_scope_history_id = "9999999999999999983"
auto_scope_push_id = "9999999999999999982"
batch_delete_tasks(TaskBatchRequest(ids=[auto_scope_history_id, auto_scope_push_id], mode="selected"))
original_auto_scope_config = read_json(CONFIG_APP, {})
try:
    auto_scope_config = main.normalize_app_config(original_auto_scope_config)
    auto_scope_config["workflow"]["auto_queue_enabled"] = True
    auto_scope_config["workflow"]["global_auto_queue_enabled"] = True
    write_json(CONFIG_APP, auto_scope_config)
    base_pending_meta = {
        "platform_id": "2",
        "platform_name": "fanqie",
        "style": "modern",
        "gender": "female",
        "status": "queued",
        "classify_status": "classified",
        "original_status": "waiting_fetch",
    }
    write_json(
        meta_path(auto_scope_history_id),
        {
            **base_pending_meta,
            "book_id": auto_scope_history_id,
            "book_name": "history backlog should stay manual",
            "queue_source": "manual",
            "parse_mode": "custom",
        },
    )
    write_json(
        meta_path(auto_scope_push_id),
        {
            **base_pending_meta,
            "book_id": auto_scope_push_id,
            "book_name": "workbench push should auto queue",
            "queue_source": "workbench_push",
            "parse_mode": "workbench_push",
        },
    )
    scoped_ids = main.queued_task_ids(limit=10000)
    assert auto_scope_push_id in scoped_ids
    assert auto_scope_history_id not in scoped_ids
    assert main.task_needs_queue_processing(auto_scope_history_id, auto_queue=False)
finally:
    write_json(CONFIG_APP, original_auto_scope_config)
    batch_delete_tasks(TaskBatchRequest(ids=[auto_scope_history_id, auto_scope_push_id], mode="selected"))

short_original_id = "9999999999999999981"
batch_delete_tasks(TaskBatchRequest(ids=[short_original_id], mode="selected"))
try:
    write_json(
        meta_path(short_original_id),
        {
            "book_id": short_original_id,
            "book_name": "short original skip test",
            "platform_id": "2",
            "platform_name": "fanqie",
            "style": "modern",
            "gender": "female",
            "status": "original_done",
            "classify_status": "classified",
            "original_status": "done",
            "original_chars": 800,
            "ai_count": 2,
            "queue_source": "workbench_push",
            "parse_mode": "workbench_push",
        },
    )
    original_path(short_original_id).write_text("a" * 800, encoding="utf-8")
    short_meta = main.generate_ai_for_task(short_original_id, 2, missing_only=True)
    assert short_meta["original_status"] == "too_short"
    assert short_meta["ai_status"] == "skipped_short_original"
    assert main.task_pending_submit_versions(short_original_id) == []
    assert short_original_id not in main.queued_task_ids(limit=10000)
    assert main.read_web_submit_result(short_original_id)["status"] == "skipped_short_original"
    main.write_web_submit_result(
        short_original_id,
        {"status": "failed", "error": "old submit failure", "versions": {"original": {"status": "failed"}}},
    )
    short_summary = main.web_submit_summary(short_original_id)
    assert short_summary["site_submit_status"] == "skipped_short_original"
    assert "2000" in short_summary["site_submit_error"]

    short_meta["original_status"] = "done"
    short_meta["original_chars"] = 2200
    short_meta["ai_status"] = "waiting_generate"
    short_meta = main.clear_original_too_short(short_original_id, short_meta)
    write_json(meta_path(short_original_id), short_meta)
    original_path(short_original_id).write_text("b" * 2200, encoding="utf-8")
    assert not main.task_original_too_short(short_original_id)
    assert main.task_needs_queue_processing(short_original_id, auto_queue=True)
finally:
    batch_delete_tasks(TaskBatchRequest(ids=[short_original_id], mode="selected"))

processing_queue_id = "9999999999999999982"
batch_delete_tasks(TaskBatchRequest(ids=[processing_queue_id], mode="selected"))
try:
    queue_cfg = main.normalize_app_config(
        {"workflow": {"auto_queue_sources": ["workbench_push"], "auto_queue_task_timeout_seconds": 60}}
    )
    processing_meta = {
        "book_id": processing_queue_id,
        "book_name": "processing queue skip test",
        "platform_id": "2",
        "platform_name": "fanqie",
        "style": "modern",
        "gender": "female",
        "status": "original_done",
        "classify_status": "classified",
        "original_status": "done",
        "original_chars": 2200,
        "ai_count": 2,
        "queue_source": "workbench_push",
        "parse_mode": "workbench_push",
        "queue_status": "processing",
        "queue_started_at": main.now_iso(),
    }
    write_json(meta_path(processing_queue_id), processing_meta)
    original_path(processing_queue_id).write_text("c" * 2200, encoding="utf-8")
    assert not main.task_needs_queue_processing(processing_queue_id, queue_cfg, auto_queue=True)
    processing_meta["queue_started_at"] = (dt.datetime.now() - dt.timedelta(seconds=61)).isoformat(timespec="seconds")
    write_json(meta_path(processing_queue_id), processing_meta)
    assert main.task_needs_queue_processing(processing_queue_id, queue_cfg, auto_queue=True)
finally:
    batch_delete_tasks(TaskBatchRequest(ids=[processing_queue_id], mode="selected"))

process_control_id = "9999999999999999983"
process_control_job_id = "queue_test_manual_stop"
process_control_owner_id = "queue_manual_owner"
batch_delete_tasks(TaskBatchRequest(ids=[process_control_id], mode="selected"))
main.safe_unlink(main.process_job_path(process_control_job_id), main.PROCESS_JOB_DIR)
main.safe_unlink(main.process_job_stop_marker_path(process_control_job_id), main.PROCESS_JOB_STOP_DIR)
original_app_config = read_json(CONFIG_APP, {})
process_owner_cfg_path = main.user_app_config_path(process_control_owner_id)
process_owner_cfg_backup = read_json(process_owner_cfg_path, None) if process_owner_cfg_path.exists() else None
process_owner_token = None
try:
    main.initialize_user_files(process_control_owner_id)
    process_global_cfg = main.normalize_app_config(original_app_config)
    process_global_cfg["workflow"]["global_auto_queue_enabled"] = True
    write_json(CONFIG_APP, process_global_cfg)
    process_owner_token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": process_control_owner_id, "user_id": process_control_owner_id, "is_local_admin": False}
    )
    write_json(
        process_owner_cfg_path,
        {
            "workflow": {
                "auto_queue_enabled": True,
                "auto_queue_history": True,
                "auto_submit_after_rewrite": False,
                "auto_classify_missing": False,
                "auto_fetch_original": False,
                "auto_rewrite_after_fetch": False,
            }
        },
    )
    write_json(
        meta_path(process_control_id),
        {
            "book_id": process_control_id,
            "owner_type": main.OWNER_USER,
            "owner_id": process_control_owner_id,
            "book_name": "manual stop control test",
            "platform_id": "2",
            "platform_name": "fanqie",
            "style": "modern",
            "gender": "female",
            "status": "original_done",
            "classify_status": "classified",
            "original_status": "done",
            "original_chars": 2200,
            "ai_status": "done",
            "ai_count": 1,
            "queue_status": "processing",
            "queue_started_at": main.now_iso(),
        },
    )
    main.write_process_job(process_control_job_id, {"status": "running", "queued_ids": [process_control_id], "steps": []})
    stopped = main.stop_process_job(main.ProcessStopRequest(job_id=process_control_job_id, pause_auto_queue=True))
    assert stopped["status"] == "stopped"
    assert stopped["released_processing_count"] == 1
    assert main.app_config()["workflow"]["auto_queue_enabled"] is False
    stopped_meta = read_meta(process_control_id)
    assert stopped_meta["queue_status"] == "pending"
    assert "queue_started_at" not in stopped_meta
    assert not main.process_job_path(process_control_job_id).exists()

    # Repeating stop after the shell is gone is idempotent and does not
    # recreate a stopping/running queue record.
    repeated = main.stop_process_job(main.ProcessStopRequest(job_id=process_control_job_id, pause_auto_queue=False))
    assert repeated["status"] == "stopped"
    assert not main.process_job_path(process_control_job_id).exists()

    started = main.start_manual_queue_job(TaskBatchRequest(ids=[process_control_id], mode="selected"))
    assert started["status"] == "idle"
    assert started["auto_queue_enabled"] is True
    assert main.app_config()["workflow"]["auto_queue_enabled"] is True
finally:
    batch_delete_tasks(TaskBatchRequest(ids=[process_control_id], mode="selected"))
    if process_owner_token is not None:
        main.CURRENT_ACCESS_CONTEXT.reset(process_owner_token)
    write_json(CONFIG_APP, original_app_config)
    if process_owner_cfg_backup is None:
        main.safe_unlink(process_owner_cfg_path, main.CONFIG_USERS_DIR)
    else:
        write_json(process_owner_cfg_path, process_owner_cfg_backup)
    main.safe_unlink(main.process_job_path(process_control_job_id), main.PROCESS_JOB_DIR)
    main.safe_unlink(main.process_job_stop_marker_path(process_control_job_id), main.PROCESS_JOB_STOP_DIR)

stale_process_control_id = "9999999999999999984"
stale_process_job_id = "queue_test_stale_stopping"
batch_delete_tasks(TaskBatchRequest(ids=[stale_process_control_id], mode="selected"))
main.safe_unlink(main.process_job_path(stale_process_job_id), main.PROCESS_JOB_DIR)
main.safe_unlink(main.process_job_stop_marker_path(stale_process_job_id), main.PROCESS_JOB_STOP_DIR)
try:
    stale_time = (dt.datetime.now() - dt.timedelta(seconds=main.PROCESS_JOB_STALE_SECONDS + 10)).isoformat(timespec="seconds")
    write_json(
        meta_path(stale_process_control_id),
        {
            "book_id": stale_process_control_id,
            "book_name": "stale stopping queue test",
            "platform_id": "2",
            "platform_name": "fanqie",
            "style": "modern",
            "gender": "female",
            "status": "ai_done",
            "classify_status": "classified",
            "original_status": "done",
            "original_chars": 2200,
            "ai_status": "done",
            "ai_count": 1,
            "queue_status": "processing",
            "queue_started_at": stale_time,
        },
    )
    write_json(
        main.process_job_path(stale_process_job_id),
        {
            "id": stale_process_job_id,
            "status": "stopping",
            "owner_type": main.OWNER_LOCAL,
            "owner_id": main.LOCAL_ADMIN_ID,
            "queued_ids": [stale_process_control_id],
            "started_at": stale_time,
            "updated_at": stale_time,
            "stop_requested_at": stale_time,
            "steps": [],
        },
    )
    repaired_job = main.read_process_job(stale_process_job_id)
    assert repaired_job["status"] == "stopped"
    repaired_meta = read_meta(stale_process_control_id)
    assert repaired_meta["queue_status"] == "pending"
    assert "queue_started_at" not in repaired_meta
    assert main.find_latest_active_process_job_id() != stale_process_job_id
finally:
    batch_delete_tasks(TaskBatchRequest(ids=[stale_process_control_id], mode="selected"))
    main.safe_unlink(main.process_job_path(stale_process_job_id), main.PROCESS_JOB_DIR)
    main.safe_unlink(main.process_job_stop_marker_path(stale_process_job_id), main.PROCESS_JOB_STOP_DIR)

scope_user_a = "queue_scope_user_a"
scope_user_b = "queue_scope_user_b"
scope_user_job_id = "queue_scope_user_job"
scope_user_b_job_id = "queue_scope_user_b_job"
scope_local_job_id = "queue_scope_local_job"
scope_system_job_id = "queue_scope_system_job"
original_scope_app_config = read_json(CONFIG_APP, {})
scope_user_a_cfg_path = main.user_app_config_path(scope_user_a)
scope_user_b_cfg_path = main.user_app_config_path(scope_user_b)
scope_user_a_cfg_backup = read_json(scope_user_a_cfg_path, None) if scope_user_a_cfg_path.exists() else None
scope_user_b_cfg_backup = read_json(scope_user_b_cfg_path, None) if scope_user_b_cfg_path.exists() else None
try:
    for _job_id in (scope_user_job_id, scope_user_b_job_id, scope_local_job_id, scope_system_job_id):
        main.safe_unlink(main.process_job_path(_job_id), main.PROCESS_JOB_DIR)
        main.safe_unlink(main.process_job_stop_marker_path(_job_id), main.PROCESS_JOB_STOP_DIR)
    main.initialize_user_files(scope_user_a)
    main.initialize_user_files(scope_user_b)
    global_cfg = main.normalize_app_config(original_scope_app_config)
    global_cfg["workflow"]["auto_queue_enabled"] = True
    global_cfg["workflow"]["global_auto_queue_enabled"] = True
    write_json(CONFIG_APP, global_cfg)
    user_cfg = main.normalize_app_config(global_cfg)
    user_cfg["workflow"]["auto_queue_enabled"] = True
    write_json(scope_user_a_cfg_path, user_cfg)
    write_json(scope_user_b_cfg_path, user_cfg)
    main.write_process_job(
        scope_local_job_id,
        {"status": "running", "owner_type": main.OWNER_LOCAL, "owner_id": main.LOCAL_ADMIN_ID, "queued_ids": [], "steps": []},
    )
    token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": scope_user_a, "user_id": scope_user_a, "is_local_admin": False}
    )
    try:
        scoped_stop = main.stop_process_job(main.ProcessStopRequest(job_id=scope_local_job_id, pause_auto_queue=True))
        assert scoped_stop["status"] == "stopped"
        assert scoped_stop["owner_auto_queue_enabled"] is False
        assert scoped_stop["global_auto_queue_enabled"] is True
        assert scoped_stop["ignored_job_id"] == scope_local_job_id
        assert scoped_stop["job_id"] == ""
        assert read_json(main.process_job_path(scope_local_job_id), {}).get("status") != "stopped"
    finally:
        main.CURRENT_ACCESS_CONTEXT.reset(token)

    main.write_process_job(
        scope_user_job_id,
        {"status": "running", "owner_type": main.OWNER_USER, "owner_id": scope_user_a, "queued_ids": [], "steps": []},
    )
    main.write_process_job(
        scope_user_b_job_id,
        {"status": "running", "owner_type": main.OWNER_USER, "owner_id": scope_user_b, "queued_ids": [], "steps": []},
    )
    main.write_process_job(
        scope_system_job_id,
        {"status": "running", "owner_type": main.OWNER_SYSTEM, "owner_id": main.SYSTEM_OWNER_ID, "queued_ids": [], "steps": []},
    )
    token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": scope_user_a, "user_id": scope_user_a, "is_local_admin": False}
    )
    try:
        scoped_stop = main.stop_process_job(main.ProcessStopRequest(job_id=scope_user_job_id, pause_auto_queue=True))
        assert scoped_stop["status"] == "stopped"
        assert scoped_stop["owner_auto_queue_enabled"] is False
        assert scoped_stop["global_auto_queue_enabled"] is True
        assert not main.process_job_path(scope_user_job_id).exists()
        assert main.read_json(main.process_job_path(scope_user_b_job_id), {}).get("status") == "running"
    finally:
        main.CURRENT_ACCESS_CONTEXT.reset(token)

    # Local administrator controls only local and workbench/system queues;
    # named users remain untouched.
    admin_stop = main.stop_process_job(main.ProcessStopRequest(job_id=scope_local_job_id, pause_auto_queue=True))
    assert admin_stop["status"] == "stopped"
    assert {scope_local_job_id, scope_system_job_id}.issubset(set(admin_stop["deleted_job_ids"])), admin_stop
    assert main.read_json(main.process_job_path(scope_user_b_job_id), {}).get("status") == "running"

    global_cfg["workflow"]["auto_queue_enabled"] = False
    global_cfg["workflow"]["global_auto_queue_enabled"] = False
    write_json(CONFIG_APP, global_cfg)
    user_cfg["workflow"]["auto_queue_enabled"] = True
    write_json(scope_user_b_cfg_path, user_cfg)
    token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": scope_user_b, "user_id": scope_user_b, "is_local_admin": False}
    )
    try:
        # The global maintenance switch gates every owner while preserving the
        # user's own preference for restoration after maintenance.
        assert main.global_auto_queue_enabled() is False
        assert main.owner_auto_queue_enabled() is True
        assert main.effective_auto_queue_enabled() is False
        assert main.queue_status_summary()["auto_queue_enabled"] is False
        scoped_start = main.start_manual_queue_job(TaskBatchRequest(ids=[], mode="failed"))
        assert scoped_start["status"] == "global_paused"
        assert scoped_start["auto_queue_enabled"] is False
    finally:
        main.CURRENT_ACCESS_CONTEXT.reset(token)
finally:
    write_json(CONFIG_APP, original_scope_app_config)
    if scope_user_a_cfg_backup is None:
        main.safe_unlink(scope_user_a_cfg_path, main.CONFIG_USERS_DIR)
    else:
        write_json(scope_user_a_cfg_path, scope_user_a_cfg_backup)
    if scope_user_b_cfg_backup is None:
        main.safe_unlink(scope_user_b_cfg_path, main.CONFIG_USERS_DIR)
    else:
        write_json(scope_user_b_cfg_path, scope_user_b_cfg_backup)
    main.safe_unlink(main.process_job_path(scope_user_job_id), main.PROCESS_JOB_DIR)
    main.safe_unlink(main.process_job_path(scope_user_b_job_id), main.PROCESS_JOB_DIR)
    main.safe_unlink(main.process_job_path(scope_local_job_id), main.PROCESS_JOB_DIR)
    main.safe_unlink(main.process_job_path(scope_system_job_id), main.PROCESS_JOB_DIR)
    main.safe_unlink(main.process_job_stop_marker_path(scope_user_job_id), main.PROCESS_JOB_STOP_DIR)
    main.safe_unlink(main.process_job_stop_marker_path(scope_user_b_job_id), main.PROCESS_JOB_STOP_DIR)
    main.safe_unlink(main.process_job_stop_marker_path(scope_local_job_id), main.PROCESS_JOB_STOP_DIR)
    main.safe_unlink(main.process_job_stop_marker_path(scope_system_job_id), main.PROCESS_JOB_STOP_DIR)

# The historical user queue is retired without touching book content, and a
# fresh owner-scoped queue can be created immediately afterward.
legacy_queue_path = main.process_job_path(main.LEGACY_USER_QUEUE_ID)
legacy_marker_path = main.process_job_stop_marker_path(main.LEGACY_USER_QUEUE_ID)
legacy_queue_backup = read_json(legacy_queue_path, None) if legacy_queue_path.exists() else None
legacy_marker_backup = read_json(legacy_marker_path, None) if legacy_marker_path.exists() else None
legacy_meta_id = "u_user_786a5f2e_9999999999999999965"
legacy_meta_path = meta_path(legacy_meta_id)
legacy_meta_backup = read_json(legacy_meta_path, None) if legacy_meta_path.exists() else None
legacy_original_path = original_path(legacy_meta_id)
legacy_original_backup = legacy_original_path.read_text(encoding="utf-8") if legacy_original_path.exists() else None
try:
    legacy_original_path.write_text("legacy book body", encoding="utf-8")
    write_json(legacy_meta_path, {
        "book_id": legacy_meta_id,
        "owner_type": main.OWNER_USER,
        "owner_id": main.LEGACY_USER_QUEUE_OWNER_ID,
        "queue_status": "processing",
        "queue_started_at": main.now_iso(),
        "original_status": "done",
    })
    write_json(legacy_queue_path, {
        "status": "stopping",
        "owner_type": main.OWNER_USER,
        "owner_id": main.LEGACY_USER_QUEUE_OWNER_ID,
        "queued_ids": [legacy_meta_id],
    })
    main.safe_unlink(legacy_marker_path, main.PROCESS_JOB_STOP_DIR)
    repaired_legacy = main.self_heal_legacy_user_queue()
    assert repaired_legacy["cleaned"] is True
    assert not legacy_queue_path.exists()
    assert read_meta(legacy_meta_id)["queue_status"] == "pending"
    assert legacy_original_path.read_text(encoding="utf-8") == "legacy book body"
    fresh_job_id = "queue_legacy_followup_check"
    main.write_process_job(fresh_job_id, {"status": "running", "owner_type": main.OWNER_USER, "owner_id": main.LEGACY_USER_QUEUE_OWNER_ID, "queued_ids": [], "steps": []})
    assert main.read_process_job(fresh_job_id)["status"] == "running"
finally:
    main.safe_unlink(main.process_job_path("queue_legacy_followup_check"), main.PROCESS_JOB_DIR)
    main.safe_unlink(main.process_job_stop_marker_path("queue_legacy_followup_check"), main.PROCESS_JOB_STOP_DIR)
    if legacy_queue_backup is None:
        main.safe_unlink(legacy_queue_path, main.PROCESS_JOB_DIR)
    else:
        write_json(legacy_queue_path, legacy_queue_backup)
    if legacy_marker_backup is None:
        main.safe_unlink(legacy_marker_path, main.PROCESS_JOB_STOP_DIR)
    else:
        write_json(legacy_marker_path, legacy_marker_backup)
    if legacy_meta_backup is None:
        main.safe_unlink(legacy_meta_path, main.META_DIR)
    else:
        write_json(legacy_meta_path, legacy_meta_backup)
    if legacy_original_backup is None:
        main.safe_unlink(legacy_original_path, main.ORIGINAL_DIR)
    else:
        legacy_original_path.write_text(legacy_original_backup, encoding="utf-8")

site_success_text = "success True result success count 1 files 7677637258077293592.txt (书籍ID: 7677637258077293592) overwrite count 0 files failed count 0 files"
assert site_submit_helper._classify_upload_feedback(site_success_text)["status"] == "success"
assert site_submit_helper._classify_upload_feedback("success True result success count 1 files failed count 1 files")["status"] == "failed"
assert site_submit_helper._classify_upload_feedback("请选择组织归属")["status"] == "failed"
assert main.site_upload_confirmation_status({"message": site_success_text, "success": False, "confirmed": False}) == "success"
assert main.site_submit_version_confirmed({"status": "submitted", "error": ""}) is True

# Cancelling a timer detaches linked tasks instead of permanently marking them
# skipped; the same task can then be processed/submitted manually.
cancel_schedule_id = "sched_check_cancel_detach"
cancel_book_id = "9999999999999999911"
cancel_schedule_path = main.schedule_path(cancel_schedule_id)
cancel_schedule_backup = read_json(cancel_schedule_path, None) if cancel_schedule_path.exists() else None
cancel_meta_backup = read_json(meta_path(cancel_book_id), None) if meta_path(cancel_book_id).exists() else None
try:
    write_json(cancel_schedule_path, {
        "schedule_id": cancel_schedule_id,
        "owner_type": main.OWNER_LOCAL,
        "owner_id": main.LOCAL_ADMIN_ID,
        "status": "waiting_execute",
        "run_at": "2099-01-01T00:00:00",
        "created_ids": [cancel_book_id],
    })
    write_json(meta_path(cancel_book_id), {
        "book_id": cancel_book_id,
        "source_book_id": cancel_book_id,
        "owner_type": main.OWNER_LOCAL,
        "owner_id": main.LOCAL_ADMIN_ID,
        "schedule_id": cancel_schedule_id,
        "scheduled_execute_at": "2099-01-01T00:00:00",
        "queue_source": "scheduled_auto",
        "queue_status": "scheduled_waiting",
        "scheduled_manual_only": False,
        "original_status": "done",
        "status": "original_done",
    })
    cancelled = main.cancel_schedule(cancel_schedule_id)
    detached = read_json(meta_path(cancel_book_id), {})
    assert cancelled["schedule"]["status"] == "cancelled"
    assert not detached
finally:
    if cancel_schedule_backup is None:
        main.safe_unlink(cancel_schedule_path, main.SCHEDULE_DIR)
    else:
        write_json(cancel_schedule_path, cancel_schedule_backup)
    if cancel_meta_backup is None:
        main.safe_unlink(meta_path(cancel_book_id), main.META_DIR)
    else:
        write_json(meta_path(cancel_book_id), cancel_meta_backup)
assert main.site_submit_upload_name({"source_book_id": "11010543902"}, "u_user_786a5f2e_11010543902") == "11010543902"
try:
    main.site_submit_upload_name({"book_id": "u_user_bad"}, "u_user_bad")
except ValueError:
    pass
else:
    raise AssertionError("内部用户任务 ID 不得直接作为网站上传文件名")


class QuickConfigPayloadPage:
    def __init__(self):
        self.payloads = []

    def evaluate(self, _script, payload=None):
        self.payloads.append(payload)


quick_config_page = QuickConfigPayloadPage()
site_submit_helper._apply_quick_config_direct(
    quick_config_page,
    {
        "config_id": "329",
        "platform_id": "2",
        "gender_value": "2",
        "style_value": "301",
        "tl5": "0",
        "config_data": {"organization": 1, "jieya": {}, "gunping": {}},
    },
)
assert quick_config_page.payloads[-1]["organization"] == 1
assert site_submit_helper._profile_organization_value(
    {"organization_id": 7, "config_data": {"organization": 1}}
) == "7"
assert main.site_profile_organization({"config_data": '{"organization": 9}'}) == "9"


class OrganizationSelectionPage:
    def __init__(self, state):
        self.state = state
        self.script = ""
        self.expected = ""

    def evaluate(self, script, expected=None):
        self.script = script
        self.expected = expected
        return dict(self.state)


organization_page = OrganizationSelectionPage(
    {
        "expected": "1",
        "cascade_value": "1",
        "hidden_value": "1",
        "option_exists": True,
        "option_label": "博量(层1)",
        "item_status": "ENABLE",
        "ready": True,
    }
)
selected_organization = site_submit_helper._apply_upload_organization(organization_page, 1)
assert selected_organization["cascade_value"] == "1"
assert organization_page.expected == "1"
assert "await cascade.ready" in organization_page.script
assert "await cascade.setValue" in organization_page.script
assert site_submit_helper._upload_failure_kind("组织不存在或已停用，请刷新后重新选择") == "waiting_config"
assert site_submit_helper._upload_failure_kind("普通网络错误") == "failed"

missing_organization_page = OrganizationSelectionPage(
    {
        "expected": "99",
        "cascade_value": "",
        "hidden_value": "",
        "option_exists": False,
        "item_status": "",
        "ready": True,
    }
)
try:
    site_submit_helper._apply_upload_organization(missing_organization_page, 99)
except RuntimeError as exc:
    assert "不在当前组织目录" in str(exc)
else:
    raise AssertionError("不存在的组织归属必须在上传前被阻止")

# Site configuration sync writes the remote profile and organization fields
# into the active owner's config file only.
sync_users = ["sync_owner_fan", "sync_owner_cui"]
sync_config_paths = [main.user_web_submit_config_path(item) for item in sync_users]
sync_backups = [read_json(path, None) if path.exists() else None for path in sync_config_paths]
sync_local_backup = read_json(CONFIG_WEB_SUBMIT, None) if CONFIG_WEB_SUBMIT.exists() else None
original_sync_helper = main.run_site_submit_helper

def fake_sync_helper(payload, mode_flag=""):
    username = str((payload.get("settings") or {}).get("username") or "unknown")
    profile = {
        "name": "profile-" + username,
        "config_id": "config-" + username,
        "organization": "org-" + username,
        "organization_id": "orgid-" + username,
        "config_data": {
            "organization": "org-" + username,
            "organization_id": "orgid-" + username,
        },
    }
    return 0, [], {"success": True, "profiles": [profile]}

try:
    main.run_site_submit_helper = fake_sync_helper
    for user_id in sync_users:
        main.initialize_user_files(user_id)
        token = main.CURRENT_ACCESS_CONTEXT.set(
            {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": user_id, "user_id": user_id, "is_local_admin": False}
        )
        try:
            save_web_submit_config({"enabled": True, "username": user_id, "password": "secret"})
            synced = main.sync_site_submit_data("configs")
            saved = read_json(main.user_web_submit_config_path(user_id), {})
            assert synced["settings"]["upload_profiles"][0]["organization"] == "org-" + user_id
            assert saved["upload_profiles"][0]["organization"] == "org-" + user_id
            assert saved["upload_profiles"][0]["config_data"]["organization_id"] == "orgid-" + user_id
        finally:
            main.CURRENT_ACCESS_CONTEXT.reset(token)

    local_token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "local", "owner_type": main.OWNER_LOCAL, "owner_id": main.LOCAL_ADMIN_ID, "is_local_admin": True}
    )
    try:
        save_web_submit_config({"enabled": True, "username": "local-admin", "password": "secret"})
        main.sync_site_submit_data("configs")
        local_saved = read_json(CONFIG_WEB_SUBMIT, {})
        assert local_saved["upload_profiles"][0]["organization"] == "org-local-admin"
    finally:
        main.CURRENT_ACCESS_CONTEXT.reset(local_token)
    for user_id in sync_users:
        assert read_json(main.user_web_submit_config_path(user_id), {}).get("username") == user_id
    assert read_json(CONFIG_WEB_SUBMIT, {}).get("username") == "local-admin"
finally:
    main.run_site_submit_helper = original_sync_helper
    for path, backup in zip(sync_config_paths, sync_backups):
        if backup is None:
            main.safe_unlink(path, main.CONFIG_USERS_DIR)
        else:
            write_json(path, backup)
    if sync_local_backup is None:
        main.safe_unlink(CONFIG_WEB_SUBMIT, CONFIG_WEB_SUBMIT.parent)
    else:
        write_json(CONFIG_WEB_SUBMIT, sync_local_backup)

local_sem = main.ai_request_semaphore("rewrite", 1)
token = main.CURRENT_ACCESS_CONTEXT.set(
    {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": "queue_scope_user_a", "user_id": "queue_scope_user_a", "is_local_admin": False}
)
try:
    user_sem = main.ai_request_semaphore("rewrite", 1)
    assert user_sem is not local_sem
finally:
    main.CURRENT_ACCESS_CONTEXT.reset(token)

# Website credentials and sessions must follow the active user, never the
# local administrator's config.  Keep this isolated and restore the fixture.
credential_user = "queue_scope_user_a"
credential_path = main.user_web_submit_config_path(credential_user)
credential_backup = read_json(credential_path, None) if credential_path.exists() else None
try:
    credential_cfg = main.normalize_web_submit_config({"username": "user-only", "password": "secret", "enabled": True})
    write_json(credential_path, credential_cfg)
    token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": credential_user, "user_id": credential_user, "is_local_admin": False}
    )
    try:
        active_cfg = main.web_submit_config()
        assert active_cfg["username"] == "user-only"
        assert active_cfg["session_dir"] == main.user_site_submit_session_dir(credential_user)
    finally:
        main.CURRENT_ACCESS_CONTEXT.reset(token)
finally:
    if credential_backup is None:
        main.safe_unlink(credential_path, main.CONFIG_USERS_DIR)
    else:
        write_json(credential_path, credential_backup)

# A successful retry must clear a stale top-level error left by an earlier
# false-negative confirmation, otherwise the UI and auto queue keep retrying.
stale_error_id = "9999999999999999982"
batch_delete_tasks(TaskBatchRequest(ids=[stale_error_id], mode="selected"))
try:
    write_json(main.web_submit_result_path(stale_error_id), {
        "book_id": stale_error_id,
        "status": "failed",
        "error": site_success_text,
        "versions": {"ai1": {"status": "submitted", "confirmed": True, "site_confirmed": True}},
    })
    main.mark_site_submit_version(stale_error_id, "ai1", "submitted", {"confirmed": True, "site_confirmed": True})
    stale_repaired = read_json(main.web_submit_result_path(stale_error_id), {})
    assert stale_repaired["status"] == "submitted"
    assert stale_repaired.get("error", "") == ""
finally:
    batch_delete_tasks(TaskBatchRequest(ids=[stale_error_id], mode="selected"))
    main.safe_unlink(main.web_submit_result_path(stale_error_id), main.SITE_SUBMIT_RESULT_DIR)

stale_submit_id = "9999999999999999979"
batch_delete_tasks(TaskBatchRequest(ids=[stale_submit_id], mode="selected"))
main.safe_unlink(
    main.site_submit_history_path(main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, stale_submit_id),
    main.SITE_SUBMIT_HISTORY_DIR,
)
stale_submit_result_path = main.web_submit_result_path(stale_submit_id)
try:
    stale_submit_time = (dt.datetime.now() - dt.timedelta(seconds=main.SITE_SUBMIT_STALE_SUBMITTING_SECONDS + 10)).isoformat(timespec="seconds")
    write_json(
        meta_path(stale_submit_id),
        {
            "book_id": stale_submit_id,
            "book_name": "stale submitting site test",
            "task_instance_id": "task_stale_submit",
        },
    )
    original_path(stale_submit_id).write_text("s" * 4096, encoding="utf-8")
    write_json(
        stale_submit_result_path,
        {
            "book_id": stale_submit_id,
            "task_instance_id": "task_stale_submit",
            "status": "submitting",
            "updated_at": stale_submit_time,
            "versions": {
                "original": {
                    "status": "submitting",
                    "file": str(original_path(stale_submit_id)),
                    "updated_at": stale_submit_time,
                    "task_instance_id": "task_stale_submit",
                }
            },
        },
    )
    submit_repair = main.repair_stale_site_submit_submitting_records([stale_submit_id])
    assert submit_repair["versions"] == 1
    repaired_submit = read_json(stale_submit_result_path, {})
    assert repaired_submit["status"] == "unknown"
    assert repaired_submit["versions"]["original"]["status"] == "unknown"
    assert repaired_submit["versions"]["original"]["error"] == "上次提交在网站确认前中断，结果未知，需先远端核对。"
    assert main.task_pending_submit_versions(stale_submit_id, ["original"]) == []
finally:
    batch_delete_tasks(TaskBatchRequest(ids=[stale_submit_id], mode="selected"))
    main.safe_unlink(stale_submit_result_path, main.SITE_SUBMIT_RESULT_DIR)
    main.safe_unlink(
        main.site_submit_history_path(main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, stale_submit_id),
        main.SITE_SUBMIT_HISTORY_DIR,
    )

site_repair_id = "9999999999999999981"
batch_delete_tasks(TaskBatchRequest(ids=[site_repair_id], mode="selected"))
try:
    write_json(
        main.web_submit_result_path(site_repair_id),
        {
            "book_id": site_repair_id,
            "versions": {
                "ai1": {
                    "status": "failed",
                    "confirmation": {"success": False, "confirmed": False, "source": "network", "message": site_success_text},
                    "error": site_success_text,
                }
            },
            "status": "failed",
            "error": site_success_text,
        },
    )
    repair_result = main.repair_site_submit_success_confirmations([site_repair_id])
    repaired = read_json(main.web_submit_result_path(site_repair_id), {})
    assert repair_result["changed"] == 1
    assert repaired["versions"]["ai1"]["status"] == "submitted"
    assert repaired["versions"]["ai1"]["confirmed"] is True
    assert main.site_submit_version_confirmed(repaired["versions"]["ai1"]) is True
finally:
    batch_delete_tasks(TaskBatchRequest(ids=[site_repair_id], mode="selected"))
    main.safe_unlink(main.web_submit_result_path(site_repair_id), main.SITE_SUBMIT_RESULT_DIR)

missing_ai_id = "9999999999999999984"
batch_delete_tasks(TaskBatchRequest(ids=[missing_ai_id], mode="selected"))
original_app_config = read_json(CONFIG_APP, {})
original_chat_completion = main.chat_completion
try:
    write_json(
        CONFIG_APP,
        {
            "ai": {
                "base_url": "http://fake-ai.local/v1",
                "model": "fake-model",
                "api_key": "",
                "max_concurrency": 2,
            },
            "rewrite": {
                "default_ai_count": 2,
                "max_ai_count": 5,
                "process_line_count": 2,
                "anchor_line_count": 1,
            },
        },
    )
    write_json(
        meta_path(missing_ai_id),
        {
            "book_id": missing_ai_id,
            "book_name": "缺失AI补齐测试",
            "platform_id": "2",
            "platform_name": "番茄付费",
            "style": "现代女主",
            "gender": "女频",
            "status": "original_done",
            "classify_status": "classified",
            "original_status": "done",
            "ai_count": 2,
        },
    )
    original_path(missing_ai_id).write_text("第一行原文\n第二行原文\n第三行原文", encoding="utf-8")
    ai_path(missing_ai_id, 1).parent.mkdir(parents=True, exist_ok=True)
    ai_path(missing_ai_id, 1).write_text("已有AI1", encoding="utf-8")
    calls = []

    def fake_chat_completion(messages, purpose="classifier", temperature=None, override_settings=None):
        calls.append({"purpose": purpose, "messages": messages})
        return json.dumps(
            {
                "id": missing_ai_id,
                "changed_lines": [{"line_no": 1, "text": "补齐后的AI开头"}],
            },
            ensure_ascii=False,
        )

    main.chat_completion = fake_chat_completion
    missing_ai_meta = main.generate_ai_for_task(missing_ai_id, 2, missing_only=True)
    assert len(calls) == 1
    assert missing_ai_meta["ai_status"] == "done"
    assert missing_ai_meta["ai_generated_count"] == 2
    assert missing_ai_meta["ai_generated_this_run"] == 1
    assert ai_path(missing_ai_id, 1).read_text(encoding="utf-8") == "已有AI1"
    assert "补齐后的AI开头" in ai_path(missing_ai_id, 2).read_text(encoding="utf-8")
finally:
    main.chat_completion = original_chat_completion
    write_json(CONFIG_APP, original_app_config)
    batch_delete_tasks(TaskBatchRequest(ids=[missing_ai_id], mode="selected"))

batch_ai_count_ids = ["9999999999999999968", "9999999999999999969"]
batch_delete_tasks(TaskBatchRequest(ids=batch_ai_count_ids, mode="selected"))
original_app_config = read_json(CONFIG_APP, {})
try:
    write_json(
        CONFIG_APP,
        {
            "rewrite": {
                "default_ai_count": 3,
                "max_ai_count": 5,
            },
        },
    )
    lower_id, raise_id = batch_ai_count_ids
    write_json(
        meta_path(lower_id),
        {
            "book_id": lower_id,
            "book_name": "batch ai count lower test",
            "platform_id": "2",
            "platform_name": "fanqie",
            "style": "modern",
            "gender": "female",
            "status": "original_done",
            "classify_status": "classified",
            "original_status": "done",
            "original_chars": 2200,
            "ai_status": "waiting_ai_service",
            "ai_error": "AI request failed HTTP 401: Invalid token",
            "ai_count": 3,
        },
    )
    original_path(lower_id).write_text("original content\n" * 120, encoding="utf-8")
    for index in range(1, 4):
        ai_path(lower_id, index).parent.mkdir(parents=True, exist_ok=True)
        ai_path(lower_id, index).write_text(f"legacy ai{index}", encoding="utf-8")

    lower_result = main.batch_update_ai_count(main.BatchAiCountRequest(ids=[lower_id], mode="selected", count=1))
    assert lower_result["updated"] == 1
    lower_meta = read_meta(lower_id)
    assert lower_meta["ai_count"] == 1
    assert lower_meta["ai_status"] == "done"
    assert lower_meta["ai_generated_count"] == 1
    assert ai_path(lower_id, 2).read_text(encoding="utf-8") == "legacy ai2"
    assert main.task_generated_ai_versions(lower_id) == ["ai1"]
    assert main.task_expected_submit_versions(lower_id) == ["original", "ai1"]
    assert main.task_existing_submit_versions(lower_id) == ["original", "ai1"]
    assert set(main.task_pending_submit_versions(lower_id, ["original", "ai1"])) == {"original", "ai1"}

    write_json(
        meta_path(raise_id),
        {
            "book_id": raise_id,
            "book_name": "batch ai count raise test",
            "platform_id": "2",
            "platform_name": "fanqie",
            "style": "modern",
            "gender": "female",
            "status": "original_done",
            "classify_status": "classified",
            "original_status": "done",
            "original_chars": 2200,
            "ai_status": "waiting_ai_service",
            "ai_error": "AI request failed HTTP 401: Invalid token",
            "ai_count": 1,
        },
    )
    original_path(raise_id).write_text("original content\n" * 120, encoding="utf-8")
    ai_path(raise_id, 1).parent.mkdir(parents=True, exist_ok=True)
    ai_path(raise_id, 1).write_text("ready ai1", encoding="utf-8")
    main.write_web_submit_result(
        raise_id,
        {
            "status": "submitted",
            "versions": {
                "original": {"status": "submitted", "confirmed": True},
                "ai1": {"status": "submitted", "confirmed": True},
            },
        },
    )

    raise_result = main.batch_update_ai_count(main.BatchAiCountRequest(ids=[raise_id], mode="selected", count=3))
    assert raise_result["updated"] == 1
    raise_meta = read_meta(raise_id)
    assert raise_meta["ai_count"] == 3
    assert raise_meta["ai_status"] == "waiting_ai_service"
    assert raise_meta["ai_generated_count"] == 1
    assert main.task_generated_ai_versions(raise_id) == ["ai1"]
    assert main.task_expected_submit_versions(raise_id) == ["original", "ai1", "ai2", "ai3"]
    raise_summary = main.web_submit_summary(raise_id)
    assert raise_summary["site_submit_status"] == "partial"
    assert raise_summary["site_submit_done_versions"] == ["original", "ai1"]
    assert raise_summary["site_submit_waiting_generate_versions"] == ["ai2", "ai3"]
    assert raise_summary["site_submit_pending_versions"] == []
    assert not main.task_site_submit_complete(raise_id)
    assert main.task_needs_queue_processing(raise_id, auto_queue=False)
    assert not ai_path(raise_id, 2).exists()
    assert not ai_path(raise_id, 3).exists()
finally:
    write_json(CONFIG_APP, original_app_config)
    batch_delete_tasks(TaskBatchRequest(ids=batch_ai_count_ids, mode="selected"))

session_state_test_path = main.SITE_SUBMIT_SESSION_DIR / "_check_core_bad_storage_state.json"
for old_file in main.SITE_SUBMIT_SESSION_DIR.glob("_check_core_bad_storage_state.json*"):
    main.safe_unlink(old_file, main.SITE_SUBMIT_SESSION_DIR)
try:
    session_state_test_path.parent.mkdir(parents=True, exist_ok=True)
    session_state_test_path.write_text('{"cookies":[],"origins":[]}{"extra":true}', encoding="utf-8")
    assert site_submit_helper._load_session_state(str(session_state_test_path)) is None
    assert not session_state_test_path.exists()
    broken_files = list(main.SITE_SUBMIT_SESSION_DIR.glob("_check_core_bad_storage_state.json.broken_*"))
    assert broken_files

    class FakeBrowserContext:
        def storage_state(self):
            return {"cookies": [], "origins": []}

    site_submit_helper._save_session_state(FakeBrowserContext(), str(session_state_test_path))
    saved_state = json.loads(session_state_test_path.read_text(encoding="utf-8"))
    assert saved_state == {"cookies": [], "origins": []}
    assert site_submit_helper._load_session_state(str(session_state_test_path)) == saved_state
    assert site_submit_helper._remote_upload_filename(r"C:\tmp\11010546244.txt", "11010546281") == "11010546244.txt"
    assert site_submit_helper._remote_upload_filename(r"C:\tmp\u_user_abc_ai1.txt", "u_user_abc_11010546281") == "11010546281.txt"
finally:
    for old_file in main.SITE_SUBMIT_SESSION_DIR.glob("_check_core_bad_storage_state.json*"):
        main.safe_unlink(old_file, main.SITE_SUBMIT_SESSION_DIR)

restore_id = "9999999999999999997"
write_json(
    meta_path(restore_id),
    {
        "book_id": restore_id,
        "book_name": "备份恢复测试",
        "style": "家庭奇葩",
        "gender": "女频",
        "status": "original_lost",
        "original_status": "failed",
    },
)
original_raw_path(restore_id).parent.mkdir(parents=True, exist_ok=True)
original_raw_path(restore_id).write_text("备份原文", encoding="utf-8")
restore_meta = restore_original_from_backup(restore_id)
assert restore_meta["status"] == "original_restored"
assert original_path(restore_id).read_text(encoding="utf-8")
batch_delete_tasks(TaskBatchRequest(ids=[restore_id], mode="selected"))

original_web_submit_config = read_json(CONFIG_WEB_SUBMIT, {})
site_ids = ["9999999999999999993", "9999999999999999994", "9999999999999999995"]
site_bookid_title_id = "9999999999999999988"
site_bookid_missing_title_id = "9999999999999999987"
site_bookid_title_group_path = main.web_submit_group_path("site_system_title_repair_check", main.OWNER_SYSTEM, main.SYSTEM_OWNER_ID)
batch_delete_tasks(TaskBatchRequest(ids=[*site_ids, site_bookid_title_id, site_bookid_missing_title_id], mode="selected"))
for site_test_id in site_ids:
    main.safe_unlink(
        main.site_submit_history_path(main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, site_test_id),
        main.SITE_SUBMIT_HISTORY_DIR,
    )
try:
    save_web_submit_config(
        {
            "enabled": True,
            "base_url": "http://example.invalid/booklist.php",
            "username": "tester",
            "password": "secret",
            "browser_mode": "headless",
            "parallel_upload_workers": 2,
            "retries": 0,
            "min_file_size": 0,
            "skip_submitted": False,
            "submit_versions": ["ai1"],
            "style_catalog": [
                {"name": "家庭奇葩", "value": "310"},
                {"name": "现代女主", "value": "306"},
            ],
            "upload_profiles": [
                {
                    "name": "默认配置",
                    "platform": "番茄付费",
                    "platform_id": "2",
                    "gender": "女",
                    "gender_value": "2",
                    "style": "家庭奇葩",
                    "style_value": "310",
                    "duration": "不限制",
                    "tl5": "0",
                    "config_id": "1",
                    "organization": "1",
                }
            ],
        }
    )
    for index, book_id in enumerate(site_ids):
        write_json(
            meta_path(book_id),
            {
                "book_id": book_id,
                "book_name": f"网站提交测试{index}",
                "platform_id": "2",
                "platform_name": "番茄付费",
                "style": "现代女主" if index == 2 else "家庭奇葩",
                "gender": "女频",
                "status": "ai_done",
            },
        )
        ai_path(book_id, 1).parent.mkdir(parents=True, exist_ok=True)
        ai_path(book_id, 1).write_text(("AI文案内容。\n" * 20), encoding="utf-8")
    plan = build_site_submit_plan(site_ids, ["ai1"], web_submit_config(), force=True, mark_failures=False)
    assert len(plan["groups"]) == 2
    assert sorted(len(group["items"]) for group in plan["groups"]) == [1, 2]
    missing_org_cfg = json.loads(json.dumps(web_submit_config()))
    for missing_org_profile in missing_org_cfg.get("upload_profiles") or []:
        missing_org_profile.pop("organization", None)
        missing_org_profile.pop("organization_id", None)
        if isinstance(missing_org_profile.get("config_data"), dict):
            missing_org_profile["config_data"].pop("organization", None)
            missing_org_profile["config_data"].pop("organization_id", None)
    missing_org_plan = build_site_submit_plan(
        [site_ids[0]],
        ["ai1"],
        missing_org_cfg,
        force=True,
        mark_failures=False,
    )
    assert not missing_org_plan["groups"], missing_org_plan
    assert missing_org_plan["skipped"][0]["status"] == "waiting_config", missing_org_plan
    assert missing_org_plan["skipped"][0]["reason"] == "organization_missing", missing_org_plan
    original_execute_group = main.execute_site_submit_group
    non_retryable_calls = []

    def fake_non_retryable_group(group, cfg, dry_run=False):
        non_retryable_calls.append(group.get("group_id"))
        return {
            "group_id": group.get("group_id"),
            "status": "failed",
            "failure_kind": "waiting_config",
            "retryable": False,
            "error": "组织不存在或已停用",
        }

    try:
        main.execute_site_submit_group = fake_non_retryable_group
        retry_cfg = json.loads(json.dumps(web_submit_config()))
        retry_cfg["retries"] = 5
        non_retryable_result = main.execute_site_submit_group_with_retries(plan["groups"][0], retry_cfg)
        assert non_retryable_result["failure_kind"] == "waiting_config", non_retryable_result
        assert len(non_retryable_calls) == 1, non_retryable_calls
    finally:
        main.execute_site_submit_group = original_execute_group
    write_json(
        meta_path(site_bookid_title_id),
        {
            "book_id": site_bookid_title_id,
            "source_book_id": site_bookid_title_id,
            "book_name": "待抓取书名",
            "platform_id": "2",
            "platform_name": "番茄付费",
            "style": "家庭奇葩",
            "gender": "女频",
            "status": "ai_done",
            "parse_mode": main.BOOKID_PARSE_MODE,
            "queue_source": main.BOOKID_FETCH_SOURCE,
            "bookinfo": {"book_name": "书城ID真实书名"},
        },
    )
    ai_path(site_bookid_title_id, 1).parent.mkdir(parents=True, exist_ok=True)
    ai_path(site_bookid_title_id, 1).write_text(("AI文案内容。\n" * 20), encoding="utf-8")
    title_plan = build_site_submit_plan([site_bookid_title_id], ["ai1"], web_submit_config(), force=True, mark_failures=False)
    assert title_plan["groups"][0]["items"][0]["task"]["title"] == "书城ID真实书名"
    assert read_meta(site_bookid_title_id)["book_name"] == "书城ID真实书名"
    write_json(
        site_bookid_title_group_path,
        {"items": [{"id": site_bookid_title_id, "task": {"id": site_bookid_title_id, "title": "待抓取书名"}}]},
    )
    assert main.repair_site_submit_group_titles_for_book(site_bookid_title_id, "书城ID真实书名") == 1
    assert read_json(site_bookid_title_group_path, {})["items"][0]["task"]["title"] == "书城ID真实书名"
    write_json(
        meta_path(site_bookid_missing_title_id),
        {
            "book_id": site_bookid_missing_title_id,
            "source_book_id": site_bookid_missing_title_id,
            "book_name": "待抓取书名",
            "platform_id": "2",
            "platform_name": "番茄付费",
            "style": "家庭奇葩",
            "gender": "女频",
            "status": "ai_done",
            "parse_mode": main.BOOKID_PARSE_MODE,
            "queue_source": main.BOOKID_FETCH_SOURCE,
        },
    )
    ai_path(site_bookid_missing_title_id, 1).write_text(("AI文案内容。\n" * 20), encoding="utf-8")
    missing_title_plan = build_site_submit_plan([site_bookid_missing_title_id], ["ai1"], web_submit_config(), force=True, mark_failures=False)
    assert missing_title_plan["skipped"][0]["status"] == "waiting_bookinfo"
    captured_batch_payloads = []
    original_batch_helper = main.run_site_submit_helper

    def fake_batch_helper(payload, mode_flag=""):
        captured_batch_payloads.append(payload)
        success_count = len(payload.get("files") or [])
        item_results = [
            {
                "book_id": item.get("book_id"),
                "version": item.get("version"),
                "remote_name": item.get("remote_name"),
                "status": "submitted",
                "confirmed": True,
                "receipt": "success",
            }
            for item in payload.get("upload_items") or []
        ]
        result = {
            "success": True,
            "confirmed": True,
            "request_sent": True,
            "response_received": True,
            "success_count": success_count,
            "failed_count": 0,
            "item_results": item_results,
        }
        return 0, [json.dumps(result)], result

    try:
        main.run_site_submit_helper = fake_batch_helper
        batch_submit_result = main.submit_ready_tasks_batch(site_ids[:2], force=True, require_ai_complete=False)
        assert batch_submit_result["requested"] == 2
        assert batch_submit_result["group_count"] == 1
        assert batch_submit_result["success_groups"] == 1
        assert len(captured_batch_payloads) == 1
        assert len(captured_batch_payloads[0]["files"]) == 2
        assert len({Path(item).name for item in captured_batch_payloads[0]["files"]}) == 2

        original_manual_refresh = main.refresh_queue_status_after_submit
        manual_refresh_calls = []
        try:
            main.refresh_queue_status_after_submit = lambda book_id, cfg=None: manual_refresh_calls.append(book_id)
            manual_result = main.submit_site_tasks_for_ids(
                WebSubmitRequest(ids=[site_ids[0]], mode="selected", versions=["ai1"], dry_run=False),
                [site_ids[0]],
            )
            assert manual_result["failed_groups"] == 0, manual_result
            assert manual_refresh_calls == [site_ids[0]], manual_refresh_calls
        finally:
            main.refresh_queue_status_after_submit = original_manual_refresh

        mixed_users = ["submit_owner_a", "submit_owner_b"]
        mixed_user_paths = [main.user_web_submit_config_path(user_id) for user_id in mixed_users]
        mixed_user_backups = [read_json(path, None) if path.exists() else None for path in mixed_user_paths]
        mixed_user_ids = [
            main.task_storage_id("9999999999999999911", main.OWNER_USER, mixed_users[0]),
            main.task_storage_id("9999999999999999912", main.OWNER_USER, mixed_users[1]),
        ]
        try:
            for index, (user_id, path, book_id) in enumerate(zip(mixed_users, mixed_user_paths, mixed_user_ids), start=1):
                main.initialize_user_files(user_id)
                main.safe_unlink(
                    main.site_submit_history_path(
                        main.OWNER_USER,
                        user_id,
                        main.source_book_id_from_task_id(book_id),
                    ),
                    main.SITE_SUBMIT_HISTORY_DIR,
                )
                user_cfg = main.normalize_web_submit_config(
                    {
                        "enabled": True,
                        "base_url": "http://example.invalid/booklist.php",
                        "username": f"site-{user_id}",
                        "password": "secret",
                        "browser_mode": "headless",
                        "parallel_upload_workers": 1,
                        "retries": 0,
                        "min_file_size": 0,
                        "skip_submitted": False,
                        "submit_versions": ["ai1"],
                        "style_catalog": [{"name": "家庭奇葩", "value": "310"}],
                        "upload_profiles": [
                            {
                                "name": "默认配置",
                                "platform_id": "2",
                                "gender_value": "2",
                                "style_value": "310",
                                "config_id": f"user-config-{index}",
                                "organization": "1",
                            }
                        ],
                    }
                )
                write_json(path, user_cfg)
                write_json(
                    meta_path(book_id),
                    {
                        "book_id": book_id,
                        "source_book_id": main.source_book_id_from_task_id(book_id),
                        "owner_type": main.OWNER_USER,
                        "owner_id": user_id,
                        "book_name": f"跨账号提交测试{index}",
                        "platform_id": "2",
                        "platform_name": "番茄付费",
                        "style": "家庭奇葩",
                        "gender": "女频",
                        "status": "ai_done",
                    },
                )
                ai_path(book_id, 1).parent.mkdir(parents=True, exist_ok=True)
                ai_path(book_id, 1).write_text((f"用户{index}AI文案。\n" * 20), encoding="utf-8")
            mixed_before = len(captured_batch_payloads)
            mixed_result = main.submit_ready_tasks_batch([site_ids[2], *mixed_user_ids], force=True, require_ai_complete=False)
            mixed_payloads = captured_batch_payloads[mixed_before:]
            assert mixed_result["owner_batch_count"] == 3
            assert mixed_result["requested"] == 3
            assert len(mixed_payloads) == 3
            assert all(len(payload["files"]) == 1 for payload in mixed_payloads)
            settings_by_username = {
                (payload.get("settings") or {}).get("username"): payload.get("settings") or {}
                for payload in mixed_payloads
            }
            assert set(settings_by_username) == {"tester", "site-submit_owner_a", "site-submit_owner_b"}
            assert settings_by_username["site-submit_owner_a"]["session_dir"] == main.user_site_submit_session_dir("submit_owner_a")
            assert settings_by_username["site-submit_owner_b"]["session_dir"] == main.user_site_submit_session_dir("submit_owner_b")
        finally:
            for book_id in mixed_user_ids:
                meta = read_json(meta_path(book_id), {}) or {}
                owner_id = str(meta.get("owner_id") or "")
                main.safe_unlink(main.web_submit_result_path(book_id, meta), main.SITE_SUBMIT_RESULT_DIR)
                main.safe_unlink(main.web_submit_log_path(book_id, meta), main.SITE_SUBMIT_LOG_DIR)
                main.safe_unlink(ai_path(book_id, 1), main.AI_DIR)
                main.safe_unlink(meta_path(book_id), main.META_DIR)
                main.safe_unlink(
                    main.site_submit_history_path(
                        main.OWNER_USER,
                        owner_id,
                        main.source_book_id_from_task_id(book_id),
                    ),
                    main.SITE_SUBMIT_HISTORY_DIR,
                )
            for path, backup in zip(mixed_user_paths, mixed_user_backups):
                if backup is None:
                    main.safe_unlink(path, main.CONFIG_USERS_DIR)
                else:
                    write_json(path, backup)
    finally:
        main.run_site_submit_helper = original_batch_helper
    for book_id in site_ids[:2]:
        original_path(book_id).write_text(("ORIGINAL SITE SUBMIT CONTENT\n" * 20), encoding="utf-8")
    binding_cfg = web_submit_config()
    binding_cfg["username"] = "binding-test"
    binding_cfg["profile_bindings"] = {"original": "profile_original", "ai1": "profile_ai1"}
    binding_cfg["upload_profiles"].extend(
        [
            {"name": "profile_original", "platform_id": "2", "gender_value": "2", "style_value": "310", "config_id": "orig-config", "organization": "1"},
            {"name": "profile_ai1", "platform_id": "2", "gender_value": "2", "style_value": "310", "config_id": "ai-config", "organization": "1"},
        ]
    )
    binding_plan = build_site_submit_plan(site_ids[:2], ["original", "ai1"], binding_cfg, force=True, mark_failures=False)
    binding_profiles = {
        (group["version"], group["summary"].get("profile_name"), group["summary"].get("config_id"))
        for group in binding_plan["groups"]
    }
    assert ("original", "profile_original", "orig-config") in binding_profiles
    assert ("ai1", "profile_ai1", "ai-config") in binding_profiles
    missing_preview = preview_site_submit(WebSubmitRequest(ids=[site_ids[0]], mode="selected", versions=["ai2"]))
    assert missing_preview["skipped"][0]["status"] == "waiting_generate"
    assert "ai2" not in (read_json(web_submit_result_path(site_ids[0]), {}).get("versions") or {})

    auto_submit_id = "9999999999999999992"
    batch_delete_tasks(TaskBatchRequest(ids=[auto_submit_id], mode="selected"))
    main.safe_unlink(
        main.site_submit_history_path(main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, auto_submit_id),
        main.SITE_SUBMIT_HISTORY_DIR,
    )
    auto_cfg = web_submit_config()
    auto_cfg["skip_submitted"] = True
    auto_cfg["submit_versions"] = ["original", "ai1", "ai2", "ai3"]
    save_web_submit_config(auto_cfg)
    write_json(
        meta_path(auto_submit_id),
        {
            "book_id": auto_submit_id,
            "book_name": "自动提交版本测试",
            "platform_id": "2",
            "platform_name": "番茄付费",
            "style": "家庭奇葩",
            "gender": "女频",
            "status": "ai_done",
            "ai_count": 3,
        },
    )
    original_path(auto_submit_id).write_text(("原文内容。\n" * 20), encoding="utf-8")
    for index in range(1, 4):
        ai_path(auto_submit_id, index).parent.mkdir(parents=True, exist_ok=True)
        ai_path(auto_submit_id, index).write_text((f"AI{index}内容。\n" * 20), encoding="utf-8")
    assert main.task_existing_submit_versions(auto_submit_id) == ["original", "ai1", "ai2", "ai3"]
    assert set(main.task_pending_submit_versions(auto_submit_id)) == {"original", "ai1", "ai2", "ai3"}

    captured_submit_payloads = []
    original_run_site_submit_helper = main.run_site_submit_helper

    def fake_run_site_submit_helper(payload, mode_flag=""):
        captured_submit_payloads.append(payload)
        success_count = len(payload.get("files") or [])
        result = {"success": True, "confirmed": True, "success_count": success_count, "failed_count": 0}
        return 0, [json.dumps(result)], result

    try:
        main.run_site_submit_helper = fake_run_site_submit_helper
        all_submit_result = main.submit_ready_task_versions(auto_submit_id)
        submitted_versions = {
            item["version"]
            for group in all_submit_result["results"]
            for item in group.get("items", [])
        }
        assert submitted_versions == {"original", "ai1", "ai2", "ai3"}
        assert main.task_site_submit_complete(auto_submit_id)

        write_json(
            web_submit_result_path(auto_submit_id),
            {
                "status": "failed",
                "versions": {
                    "ai1": {"status": "failed", "error": "上次失败"},
                    "ai2": {"status": "submitted", "confirmed": True},
                },
            },
        )
        captured_submit_payloads.clear()
        retry_submit_result = main.submit_ready_task_versions(auto_submit_id)
        assert retry_submit_result["reason"] == "already_submitted"
        assert captured_submit_payloads == []
        summary = main.web_submit_summary(auto_submit_id)
        assert summary["site_submit_status"] == "submitted"
        assert set(summary["site_submit_done_versions"]) == {"original", "ai1", "ai2", "ai3"}
    finally:
        main.run_site_submit_helper = original_run_site_submit_helper
        batch_delete_tasks(TaskBatchRequest(ids=[auto_submit_id], mode="selected"))
        main.safe_unlink(
            main.site_submit_history_path(main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, auto_submit_id),
            main.SITE_SUBMIT_HISTORY_DIR,
        )

    queued_submit_id = "9999999999999999990"
    batch_delete_tasks(TaskBatchRequest(ids=[queued_submit_id], mode="selected"))
    main.safe_unlink(
        main.site_submit_history_path(main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, queued_submit_id),
        main.SITE_SUBMIT_HISTORY_DIR,
    )
    queued_web_cfg = web_submit_config()
    queued_web_cfg["submit_versions"] = ["original", "ai1", "ai2"]
    save_web_submit_config(queued_web_cfg)
    original_queued_submit_app_config = read_json(CONFIG_APP, {})
    try:
        queued_submit_app_config = main.normalize_app_config(original_queued_submit_app_config)
        queued_submit_app_config["workflow"]["auto_queue_enabled"] = True
        queued_submit_app_config["workflow"]["global_auto_queue_enabled"] = True
        write_json(CONFIG_APP, queued_submit_app_config)
        write_json(
            meta_path(queued_submit_id),
            {
                "book_id": queued_submit_id,
                "book_name": "历史待提交队列测试",
                "platform_id": "2",
                "platform_name": "番茄付费",
                "style": "家庭奇葩",
                "gender": "女频",
                "status": "ai_done",
                "classify_status": "classified",
                "original_status": "done",
                "ai_status": "done",
                "ai_count": 2,
                "queue_source": "workbench_push",
                "parse_mode": "workbench_push",
            },
        )
        original_path(queued_submit_id).write_text(("原文内容。\n" * 20), encoding="utf-8")
        ai_path(queued_submit_id, 1).parent.mkdir(parents=True, exist_ok=True)
        ai_path(queued_submit_id, 1).write_text(("AI1内容。\n" * 20), encoding="utf-8")
        ai_path(queued_submit_id, 2).parent.mkdir(parents=True, exist_ok=True)
        ai_path(queued_submit_id, 2).write_text(("AI2内容。\n" * 20), encoding="utf-8")
        write_json(
            web_submit_result_path(queued_submit_id),
            {
                "status": "partial",
                "versions": {
                    "original": {"status": "submitted", "confirmed": True},
                    "ai1": {"status": "submitted", "confirmed": True},
                    "ai2": {"status": "failed", "error": "上次提交失败"},
                },
            },
        )
        assert main.task_needs_queue_processing(queued_submit_id)
        assert queued_submit_id in main.queued_task_ids(limit=500)
        main.mark_site_submit_version(queued_submit_id, "ai2", "submitted", {"confirmed": True})
        assert not main.task_needs_queue_processing(queued_submit_id)
    finally:
        write_json(CONFIG_APP, original_queued_submit_app_config)
        batch_delete_tasks(TaskBatchRequest(ids=[queued_submit_id], mode="selected"))
        main.safe_unlink(
            main.site_submit_history_path(main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, queued_submit_id),
            main.SITE_SUBMIT_HISTORY_DIR,
        )
finally:
    write_json(CONFIG_WEB_SUBMIT, original_web_submit_config)
    batch_delete_tasks(TaskBatchRequest(ids=[*site_ids, site_bookid_title_id, site_bookid_missing_title_id], mode="selected"))
    for site_test_id in site_ids:
        main.safe_unlink(
            main.site_submit_history_path(main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, site_test_id),
            main.SITE_SUBMIT_HISTORY_DIR,
        )
    main.safe_unlink(site_bookid_title_group_path, main.SITE_SUBMIT_GROUP_DIR)

recent_user_meta = {
    "book_id": "u_user_visible_1234567890",
    "owner_type": main.OWNER_USER,
    "owner_id": "user_visible",
    "queue_status": "done",
    "status": "done",
    "original_status": "done",
    "updated_at": main.now_iso(),
}
recent_user_summary = {
    "site_submit_status": "submitted",
    "site_submit_done_versions": ["original", "ai1"],
    "site_submit_pending_versions": [],
    "site_submit_failed_versions": [],
    "site_submit_waiting_generate_versions": [],
    "site_submit_updated_at": main.now_iso(),
}
assert main.task_recent_user_completed(recent_user_meta, recent_user_summary)
old_user_meta = dict(recent_user_meta)
old_user_meta["updated_at"] = (dt.datetime.now() - dt.timedelta(days=4)).isoformat(timespec="seconds")
old_summary = dict(recent_user_summary)
old_summary["site_submit_updated_at"] = old_user_meta["updated_at"]
assert not main.task_recent_user_completed(old_user_meta, old_summary)
local_meta = dict(recent_user_meta)
local_meta["owner_type"] = main.OWNER_LOCAL
local_meta["owner_id"] = main.LOCAL_ADMIN_ID
assert not main.task_recent_user_completed(local_meta, recent_user_summary)

original_read_meta = main.read_meta
try:
    past = (dt.datetime.now() - dt.timedelta(minutes=1)).isoformat(timespec="seconds")
    future = (dt.datetime.now() + dt.timedelta(minutes=30)).isoformat(timespec="seconds")
    retry_meta = {
        "book_id": "999999999999999999777",
        "queue_source": "scheduled_auto",
        "scheduled_execute_at": past,
        "original_status": "waiting_fetch_retry",
        "queue_status": "fetch_retry_waiting",
        "original_fetch_next_retry_at": future,
        "classify_status": "classified",
        "style": "家庭奇葩",
        "gender": "女频",
    }
    main.read_meta = lambda _book_id: dict(retry_meta)
    assert not main.task_needs_queue_processing(retry_meta["book_id"], auto_queue=True)
    assert main.task_needs_queue_processing(retry_meta["book_id"], auto_queue=False)
    retry_meta["original_fetch_next_retry_at"] = past
    main.read_meta = lambda _book_id: dict(retry_meta)
    assert main.task_needs_queue_processing(retry_meta["book_id"], auto_queue=True)

    custom_retry_meta = dict(retry_meta)
    custom_retry_meta.pop("queue_source", None)
    custom_retry_meta.pop("scheduled_execute_at", None)
    custom_retry_meta["parse_mode"] = "custom"
    main.read_meta = lambda _book_id: dict(custom_retry_meta)
    assert main.task_needs_queue_processing(custom_retry_meta["book_id"], auto_queue=True)

    future_scheduled_retry_meta = dict(retry_meta)
    future_scheduled_retry_meta["scheduled_execute_at"] = future
    future_scheduled_retry_meta["original_fetch_next_retry_at"] = past
    main.read_meta = lambda _book_id: dict(future_scheduled_retry_meta)
    assert not main.task_needs_queue_processing(future_scheduled_retry_meta["book_id"], auto_queue=True)
    assert main.task_fetch_retry_display_at(future_scheduled_retry_meta) == future
    assert main.task_fetch_retry_display_at(custom_retry_meta) == past
finally:
    main.read_meta = original_read_meta

print("核心解析检查通过")
