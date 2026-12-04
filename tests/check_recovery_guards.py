from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main


TEST_IDS = [
    "9999999904000000001",
    "9999999904000000002",
    "9999999904000000003",
    "9999999904000000004",
]


def unlink(path: Path, base: Path) -> None:
    try:
        resolved = path.resolve()
        root = base.resolve()
        if resolved != root and resolved.is_relative_to(root) and path.exists():
            path.unlink()
    except FileNotFoundError:
        pass


def cleanup(book_id: str) -> None:
    meta = main.read_meta(book_id)
    owner_type, owner_id = main.task_owner_from_meta(meta)
    source_id = main.source_book_id_from_task_id((meta or {}).get("source_book_id") or book_id)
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


def base_meta(book_id: str, *, classified: bool = True) -> dict[str, Any]:
    return {
        "book_id": book_id,
        "source_book_id": book_id,
        "display_book_id": book_id,
        "owner_type": main.OWNER_LOCAL,
        "owner_id": main.LOCAL_ADMIN_ID,
        "book_name": f"guard {book_id}",
        "platform_id": "2",
        "platform_name": "fanqie",
        "style": "modern" if classified else "",
        "gender": "女频" if classified else "",
        "classify_status": "classified" if classified else "waiting_classify",
        "original_status": "done",
        "original_chars": 5000,
        "ai_status": "waiting_generate",
        "ai_count": 1,
        "queue_source": "custom",
        "queue_status": "pending",
        "created_at": main.now_iso(),
        "updated_at": main.now_iso(),
    }


def submit_cfg() -> dict[str, Any]:
    current = main.web_submit_config()
    return main.normalize_web_submit_config(
        {
            **current,
            "enabled": True,
            "min_file_size": 100,
            "submit_versions": ["original", "ai1"],
            "style_catalog": [{"name": "modern", "value": "101"}],
        }
    )


def check_stage_and_preflight_guards() -> None:
    blocked_id, good_id, zero_id = TEST_IDS[:3]
    cfg = submit_cfg()
    for book_id in (blocked_id, good_id, zero_id):
        cleanup(book_id)
    try:
        blocked = base_meta(blocked_id, classified=False)
        main.write_meta(blocked_id, blocked)
        main.original_path(blocked_id).write_text("original\n" * 700, encoding="utf-8")
        returned = main.generate_ai_for_task(blocked_id, 1, missing_only=True)
        assert returned["ai_status"] == "waiting_classify", returned
        assert main.ai_path(blocked_id, 1).exists() is False

        good = base_meta(good_id)
        good["ai_status"] = "done"
        main.write_meta(good_id, good)
        main.original_path(good_id).write_text("original\n" * 700, encoding="utf-8")
        main.ai_path(good_id, 1).parent.mkdir(parents=True, exist_ok=True)
        main.ai_path(good_id, 1).write_text("ai1\n" * 700, encoding="utf-8")

        zero = base_meta(zero_id)
        main.write_meta(zero_id, zero)
        main.original_path(zero_id).write_text("original\n" * 700, encoding="utf-8")
        main.ai_path(zero_id, 1).parent.mkdir(parents=True, exist_ok=True)
        main.ai_path(zero_id, 1).write_text("", encoding="utf-8")

        plan = main.build_site_submit_plan(
            [blocked_id, good_id, zero_id], ["original", "ai1"], cfg, mark_failures=True
        )
        planned = {(item["id"], item["version"]) for group in plan["groups"] for item in group["items"]}
        assert (good_id, "original") in planned and (good_id, "ai1") in planned, plan
        assert not any(item_id == blocked_id for item_id, _version in planned), plan
        zero_ai = next(item for item in plan["skipped"] if item.get("id") == zero_id and item.get("version") == "ai1")
        assert zero_ai["status"] == "waiting_generate", zero_ai
        zero_result = main.read_web_submit_result(zero_id)
        assert not any(
            isinstance(item, dict) and item.get("status") == "failed"
            for item in (zero_result.get("versions") or {}).values()
        ), zero_result

        main.write_web_submit_result(
            good_id,
            {
                "status": "failed",
                "error": "文件小于3072字节",
                "versions": {"ai1": {"status": "failed", "error": "文件小于3072字节"}},
            },
        )
        refreshed = main.build_site_submit_plan([good_id], ["ai1"], cfg, mark_failures=True)
        assert refreshed["groups"], refreshed
        assert "ai1" not in (main.read_web_submit_result(good_id).get("versions") or {})
        assert main.read_meta(good_id)["site_submit_preflight"]["ai1"]["status"] == "ready"
    finally:
        for book_id in (blocked_id, good_id, zero_id):
            cleanup(book_id)


def check_retry_and_credential_gates() -> None:
    meta = base_meta(TEST_IDS[3])
    meta["ai_status"] = "waiting_ai_service"
    meta["retry_schedule"] = {
        "rewrite": {
            "attempt": 2,
            "next_retry_at": (dt.datetime.now() - dt.timedelta(seconds=1)).isoformat(timespec="seconds"),
            "error": "HTTP 429",
        }
    }
    main.refresh_task_retry_summary(meta)
    cfg = main.normalize_app_config({"workflow": {"auto_queue_sources": ["workbench_push"]}})
    assert main.task_auto_queue_allowed(meta, cfg) is True
    meta["retry_schedule"]["rewrite"]["next_retry_at"] = (dt.datetime.now() + dt.timedelta(minutes=5)).isoformat(timespec="seconds")
    main.refresh_task_retry_summary(meta)
    assert main.task_auto_queue_allowed(meta, cfg) is False

    settings = {"base_url": "https://ai.invalid/v1", "api_key": "shared", "max_concurrency": 3}
    first = main.ai_request_semaphore("classifier", 3, settings)
    token = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": "guard_user", "is_local_admin": False}
    )
    try:
        second = main.ai_request_semaphore("rewrite", 3, settings)
        same_user = main.ai_request_semaphore("classifier", 3, settings)
    finally:
        main.CURRENT_ACCESS_CONTEXT.reset(token)
    assert first is not second
    assert second is same_user


def check_ledger_unknown_and_force() -> None:
    book_id = TEST_IDS[3]
    cleanup(book_id)
    cfg = submit_cfg()
    old_helper = main.run_site_submit_helper
    try:
        meta = base_meta(book_id)
        meta["ai_status"] = "done"
        main.write_meta(book_id, meta)
        main.original_path(book_id).write_text("original\n" * 700, encoding="utf-8")
        main.ai_path(book_id, 1).parent.mkdir(parents=True, exist_ok=True)
        main.ai_path(book_id, 1).write_text("ai1\n" * 700, encoding="utf-8")
        plan = main.build_site_submit_plan([book_id], ["ai1"], cfg)
        group = plan["groups"][0]
        group["manifest_id"] = "guard_manifest"

        def ambiguous(_payload: dict[str, Any], mode_flag: str = "") -> tuple[int, list[str], dict[str, Any] | None]:
            return -1, ["开始上传...", "timeout"], {
                "success": False,
                "confirmed": False,
                "status": "unknown",
                "timeout": True,
                "request_sent": True,
                "response_received": False,
                "error": "timeout",
            }

        main.run_site_submit_helper = ambiguous
        result = main.execute_site_submit_group(group, cfg)
        assert result["status"] == "unknown", result
        assert main.task_pending_submit_versions(book_id, ["ai1"], cfg=cfg) == []
        blocked = main.build_site_submit_plan([book_id], ["ai1"], cfg, force=True)
        assert not blocked["groups"], blocked
        assert blocked["skipped"][0]["reason"] == "remote_confirmation_required", blocked
    finally:
        main.run_site_submit_helper = old_helper
        cleanup(book_id)


if __name__ == "__main__":
    check_stage_and_preflight_guards()
    check_retry_and_credential_gates()
    check_ledger_unknown_and_force()
    print("recovery guard checks passed")
