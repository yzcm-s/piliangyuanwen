from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main
import site_submit_helper


BOOK_IDS = [
    "9999999905000000001",
    "9999999905000000002",
    "9999999905000000003",
    "9999999905000000004",
    "9999999905000000005",
]


def remove_file(path: Path, base: Path) -> None:
    try:
        resolved = path.resolve()
        root = base.resolve()
        if resolved != root and resolved.is_relative_to(root) and path.exists():
            path.unlink()
    except (OSError, ValueError):
        pass


def cleanup_book(book_id: str) -> None:
    meta = main.read_meta(book_id)
    owner_type, owner_id = main.task_owner_from_meta(meta) if meta else (main.OWNER_LOCAL, main.LOCAL_ADMIN_ID)
    source_id = main.source_book_id_from_task_id((meta or {}).get("source_book_id") or book_id)
    for path, base in (
        (main.meta_path(book_id), main.META_DIR),
        (main.original_path(book_id), main.ORIGINAL_DIR),
        (main.original_raw_path(book_id), main.ORIGINAL_RAW_DIR),
        (main.ai_path(book_id, 1), main.AI_DIR),
        (main.web_submit_result_path(book_id, meta), main.SITE_SUBMIT_RESULT_DIR),
        (main.web_submit_log_path(book_id, meta), main.SITE_SUBMIT_LOG_DIR),
        (main.site_submit_history_path(owner_type, owner_id, source_id), main.SITE_SUBMIT_HISTORY_DIR),
    ):
        remove_file(path, base)


def base_meta(book_id: str) -> dict[str, Any]:
    return {
        "book_id": book_id,
        "source_book_id": book_id,
        "book_name": "evidence regression " + book_id,
        "owner_type": main.OWNER_LOCAL,
        "owner_id": main.LOCAL_ADMIN_ID,
        "platform_id": "2",
        "platform_name": "番茄付费",
        "style": "古风虐文",
        "gender": "女频",
        "classify_status": "classified",
        "original_status": "done",
        "ai_status": "done",
        "ai_count": 1,
        "queue_status": "pending",
    }


def submit_config() -> dict[str, Any]:
    return main.normalize_web_submit_config(
        {
            "enabled": True,
            "base_url": "https://submit.invalid/tttadmin/booklist.php",
            "username": "evidence-test",
            "password": "secret",
            "min_file_size": 1,
            "retries": 0,
            "submit_versions": ["ai1"],
        }
    )


def upload_group(book_ids: list[str]) -> dict[str, Any]:
    items = []
    for book_id in book_ids:
        path = main.ai_path(book_id, 1)
        items.append(
            {
                "id": book_id,
                "version": "ai1",
                "file": str(path),
                "size": path.stat().st_size,
                "task": {"id": book_id, "title": "evidence"},
                "owner_type": main.OWNER_LOCAL,
                "owner_id": main.LOCAL_ADMIN_ID,
                "owner_key": "local",
            }
        )
    return {
        "group_id": "site_evidence_regression",
        "owner_type": main.OWNER_LOCAL,
        "owner_id": main.LOCAL_ADMIN_ID,
        "owner_key": "local",
        "version": "ai1",
        "profile": {"config_id": "test", "organization": "org-1"},
        "summary": {
            "platform_id": "2",
            "platform_name": "番茄付费",
            "organization": "org-1",
            "gender": "女频",
            "gender_value": "2",
            "style": "古风虐文",
            "style_value": "101",
        },
        "items": items,
        "files": [item["file"] for item in items],
    }


def check_exact_contract_and_response_mapping() -> None:
    assert site_submit_helper._canonical_value_sha256("") == ""
    assert site_submit_helper._canonical_value_sha256(" \r\n\t") == ""
    assert site_submit_helper._font_color_selection_valid([], 0)
    assert site_submit_helper._font_color_selection_valid([1], 1)
    assert not site_submit_helper._font_color_selection_valid([1], 0)
    assert not site_submit_helper._font_color_selection_valid([], 1)
    assert not site_submit_helper._font_color_selection_valid([1, 2], 1)
    assert site_submit_helper._response_file_name("11010562307.txt (书籍id: 11010562307)") == "11010562307.txt"
    assert site_submit_helper._is_upload_request(
        "https://submit.invalid/tttadmin/api/zbooklist_upload.php?trace=1"
    )
    assert not site_submit_helper._is_upload_request(
        "https://submit.invalid/tttadmin/api/organization.php"
    )
    assert not site_submit_helper._is_upload_request(
        "https://submit.invalid/tttadmin/api/save_config.php"
    )
    assert site_submit_helper._remote_row_matches_upload_item(
        {
            "platform": "human platform label",
            "platform_id": "2",
            "organization": "human organization label",
            "organization_id": "org-1",
            "gender_name": "female",
            "gender_value": "2",
            "style_name": "human style label",
            "style_value": "101",
        },
        {
            "platform_id": "2",
            "organization": "org-1",
            "gender_value": "2",
            "style_value": "101",
        },
    )
    assert site_submit_helper._remote_row_matches_upload_item(
        {"book_platform": 2, "organization": 1, "gender": 2, "style": 101},
        {"platform_id": "2", "organization": "1", "gender_value": "2", "style_value": "101"},
    )
    rows = site_submit_helper._upload_response_file_results(
        {
            "result": {
                "success": {"files": ["1001.txt"]},
                "overwrite": {"files": [{"filename": "1002.txt"}]},
                "failed": {"files": [{"name": "1003.txt", "reason": "invalid"}]},
            }
        }
    )
    by_name = {item["remote_name"]: item for item in rows}
    assert by_name["1001.txt"]["confirmed"] is True
    assert by_name["1002.txt"]["receipt"] == "overwrite"
    assert by_name["1002.txt"]["confirmed"] is True
    assert by_name["1003.txt"]["status"] == "failed"

    source = Path(site_submit_helper.__file__).read_text(encoding="utf-8-sig")
    assert "textarea[name='bookid']" in source
    assert ".floating-add-btn[onclick='openUploadPanel()']" in source
    assert "#uploadPanel.show #fileInput" in source
    assert 'page.locator("#submitBtn").click' in source
    assert 'get_by_text("插入"' not in source
    assert "input:not([type='hidden'])" not in source
    assert "button:has-text('+')" not in source


class _NavigationResponse:
    def __init__(self, status: int) -> None:
        self.status = status


class _NavigationPage:
    def __init__(self, outcomes: dict[str, object]) -> None:
        self.outcomes = outcomes
        self.calls: list[str] = []
        self.url = ""

    def goto(self, url: str, **_kwargs: object) -> _NavigationResponse:
        self.calls.append(url)
        outcome = self.outcomes[url]
        if isinstance(outcome, BaseException):
            raise outcome
        status, page_url = outcome  # type: ignore[misc]
        self.url = str(page_url)
        return _NavigationResponse(int(status))


class _CountLocator:
    def __init__(self, count: int) -> None:
        self._count = count

    def count(self) -> int:
        return self._count


class _ContractNavigationPage(_NavigationPage):
    def wait_for_timeout(self, _timeout: int) -> None:
        return None

    def locator(self, _selector: str) -> _CountLocator:
        return _CountLocator(1 if self.url.startswith("https://") else 0)


def check_http_https_navigation_fallback() -> None:
    http_url = "http://submit.invalid/tttadmin/booklist.php"
    https_url = "https://submit.invalid/tttadmin/booklist.php"

    redirect_page = _NavigationPage(
        {http_url: (200, "https://submit.invalid/tttadmin/login.php")}
    )
    active_url = site_submit_helper._open_site_with_https_fallback(redirect_page, http_url)
    assert active_url == https_url
    assert redirect_page.calls == [http_url]
    assert site_submit_helper._uses_https_fallback(http_url, active_url)

    fallback_page = _NavigationPage(
        {
            http_url: RuntimeError("net::ERR_CONNECTION_REFUSED"),
            https_url: (200, https_url),
        }
    )
    active_url = site_submit_helper._open_site_with_https_fallback(fallback_page, http_url)
    assert active_url == https_url
    assert fallback_page.calls == [http_url, https_url]

    contract_fallback_page = _ContractNavigationPage(
        {
            http_url.replace("booklist.php", "zidingyi.php"): (
                200,
                http_url.replace("booklist.php", "zidingyi.php"),
            ),
            https_url.replace("booklist.php", "zidingyi.php"): (
                200,
                https_url.replace("booklist.php", "zidingyi.php"),
            ),
        }
    )
    assert site_submit_helper._open_style_catalog_panel(contract_fallback_page, http_url)
    assert contract_fallback_page.calls == [
        http_url.replace("booklist.php", "zidingyi.php"),
        https_url.replace("booklist.php", "zidingyi.php"),
    ]

    both_failed_page = _NavigationPage(
        {
            http_url: (503, http_url),
            https_url: (503, https_url),
        }
    )
    try:
        site_submit_helper._open_site_with_https_fallback(both_failed_page, http_url)
    except RuntimeError as exc:
        assert "site_open_failed" in str(exc)
    else:
        raise AssertionError("both unavailable protocols must report a clear navigation failure")
    assert both_failed_page.calls == [http_url, https_url]

    https_only_page = _NavigationPage({https_url: RuntimeError("net::ERR_TIMED_OUT")})
    try:
        site_submit_helper._open_site_with_https_fallback(https_only_page, https_url)
    except RuntimeError as exc:
        assert "site_open_failed" in str(exc)
    else:
        raise AssertionError("HTTPS failure must never downgrade to HTTP")
    assert https_only_page.calls == [https_url]
    assert site_submit_helper._upload_failure_kind("site_open_failed: connection refused") == "site_connection_failed"


def check_per_file_result_and_log_text_not_evidence() -> None:
    cfg = submit_config()
    before_attempts = {path.name for path in main.SITE_SUBMIT_ATTEMPT_DIR.glob("attempt_*.json")}
    old_helper = main.run_site_submit_helper
    try:
        for index, book_id in enumerate(BOOK_IDS, start=1):
            cleanup_book(book_id)
            main.write_meta(book_id, base_meta(book_id))
            main.ai_path(book_id, 1).parent.mkdir(parents=True, exist_ok=True)
            main.ai_path(book_id, 1).write_text((f"AI{index}正文。\n" * 700), encoding="utf-8")

        def partial_helper(payload: dict[str, Any], mode_flag: str = ""):
            upload_items = payload.get("upload_items") or []
            return 0, [], {
                "success": False,
                "confirmed": False,
                "status": "failed",
                "request_sent": True,
                "response_received": True,
                "item_results": [
                    {
                        "book_id": upload_items[0]["book_id"],
                        "version": "ai1",
                        "remote_name": upload_items[0]["remote_name"],
                        "status": "submitted",
                        "confirmed": True,
                        "receipt": "success",
                    },
                    {
                        "book_id": upload_items[1]["book_id"],
                        "version": "ai1",
                        "remote_name": upload_items[1]["remote_name"],
                        "status": "failed",
                        "confirmed": False,
                        "error": "remote rejected",
                    },
                ],
                "error": "one file rejected",
            }

        main.run_site_submit_helper = partial_helper
        partial = main.execute_site_submit_group(upload_group(BOOK_IDS[:2]), cfg)
        assert partial["status"] == "partial", partial
        assert partial["success_count"] == 1 and partial["failed_count"] == 1, partial
        assert main.site_submit_history_has_confirmed(BOOK_IDS[0], "ai1", cfg=cfg)
        assert not main.site_submit_history_has_confirmed(BOOK_IDS[1], "ai1", cfg=cfg)

        def text_only_helper(_payload: dict[str, Any], mode_flag: str = ""):
            return -1, ["开始上传...", "timeout"], {
                "success": False,
                "confirmed": False,
                "timeout": True,
                "error": "timeout before target request",
            }

        main.run_site_submit_helper = text_only_helper
        local_failure = main.execute_site_submit_group(upload_group([BOOK_IDS[2]]), cfg)
        assert local_failure["status"] == "failed", local_failure
        assert local_failure["request_sent"] is False, local_failure
        assert main.task_pending_submit_versions(BOOK_IDS[2], ["ai1"], cfg=cfg) == ["ai1"]
    finally:
        main.run_site_submit_helper = old_helper
        cleanup_group = main.web_submit_group_path("site_evidence_regression")
        remove_file(cleanup_group, main.SITE_SUBMIT_GROUP_DIR)
        for path in main.SITE_SUBMIT_ATTEMPT_DIR.glob("attempt_*.json"):
            if path.name not in before_attempts:
                remove_file(path, main.SITE_SUBMIT_ATTEMPT_DIR)
        for book_id in BOOK_IDS:
            cleanup_book(book_id)


def check_manifest_is_per_item_and_job_lock_is_exact() -> None:
    run_id = "submit_evidence_manifest"
    path = main.submission_manifest_path(run_id)
    backup = main.read_json(path, None) if path.exists() else None
    try:
        main.write_json(
            path,
            {
                "manifest_version": main.SITE_SUBMIT_MANIFEST_VERSION,
                "submission_run_id": run_id,
                "status": "submitting",
                "groups": [
                    {
                        "group_id": "evidence_group",
                        "state": "submitting",
                        "items": [
                            {"id": BOOK_IDS[0], "version": "ai1"},
                            {"id": BOOK_IDS[1], "version": "ai1"},
                        ],
                    }
                ],
                "items": [
                    {"id": BOOK_IDS[0], "version": "ai1", "state": "submitting"},
                    {"id": BOOK_IDS[1], "version": "ai1", "state": "submitting"},
                ],
            },
        )
        main.update_submission_manifest_group(
            run_id,
            "evidence_group",
            "partial",
            {
                "item_results": [
                    {"id": BOOK_IDS[0], "version": "ai1", "status": "submitted", "confirmed": True},
                    {"id": BOOK_IDS[1], "version": "ai1", "status": "failed", "confirmed": False},
                ]
            },
        )
        states = {
            (item["id"], item["version"]): item["state"]
            for item in main.read_json(path, {})["items"]
        }
        assert states[(BOOK_IDS[0], "ai1")] == "submitted"
        assert states[(BOOK_IDS[1], "ai1")] == "failed"
    finally:
        if backup is None:
            remove_file(path, main.SITE_SUBMIT_MANIFEST_DIR)
        else:
            main.write_json(path, backup)

    old_job_id = "queue_evidence_old"
    new_job_id = "queue_evidence_new"
    new_lock = main.CrossProcessFileLock(main.process_job_file_lock_name(new_job_id))
    assert new_lock.acquire()
    try:
        old_job = {
            "id": old_job_id,
            "status": "running",
            "lease": {"job_lock_name": main.process_job_file_lock_name(old_job_id)},
        }
        assert main.process_job_external_lock_held(old_job) is False
    finally:
        new_lock.release()


def check_circuit_is_rechecked_after_account_lock() -> None:
    cfg = submit_config()
    old_open = main.site_submit_account_circuit_open
    old_state = main.site_submit_account_circuit_state
    calls = 0
    try:
        def toggled_open(_cfg: dict[str, Any]) -> bool:
            nonlocal calls
            calls += 1
            return calls >= 2

        main.site_submit_account_circuit_open = toggled_open
        main.site_submit_account_circuit_state = lambda _cfg: {
            "failure_kind": "site_contract_changed",
            "next_probe_at": "2099-01-01T00:00:00",
            "error": "contract changed",
        }
        result = main.execute_site_submit_group_with_retries(
            {
                "group_id": "circuit_recheck",
                "owner_type": main.OWNER_LOCAL,
                "owner_id": main.LOCAL_ADMIN_ID,
                "owner_key": "local",
                "items": [],
            },
            cfg,
        )
        assert calls == 2, calls
        assert result["status"] == "deferred", result
        assert result["reason"] == "site_account_circuit_open", result
    finally:
        main.site_submit_account_circuit_open = old_open
        main.site_submit_account_circuit_state = old_state


def check_remote_reconciliation_transitions() -> None:
    cfg = submit_config()
    confirmed_id, absent_id = BOOK_IDS[3], BOOK_IDS[4]
    try:
        for index, book_id in enumerate((confirmed_id, absent_id), start=1):
            cleanup_book(book_id)
            main.write_meta(book_id, base_meta(book_id))
            path = main.ai_path(book_id, 1)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text((f"reconcile-{index}\n" * 700), encoding="utf-8")
            raw_hash = main.site_submit_file_sha256(path)
            main.mark_site_submit_version(
                book_id,
                "ai1",
                "unknown",
                {
                    "confirmed": False,
                    "remote_result_unknown": True,
                    "file_sha256": raw_hash,
                    "canonical_sha256": main.site_submit_canonical_text_sha256(path),
                    "reconcile_negative_count": 1 if book_id == absent_id else 0,
                    "reconcile_first_negative_at": (
                        dt.datetime.now() - dt.timedelta(minutes=2)
                    ).isoformat(timespec="seconds") if book_id == absent_id else "",
                },
                cfg=cfg,
            )

        def candidate(book_id: str) -> dict[str, Any]:
            result = main.read_web_submit_result(book_id)
            current = dict((result.get("versions") or {}).get("ai1") or {})
            path = main.ai_path(book_id, 1)
            return {
                "book_id": book_id,
                "version": "ai1",
                "file_sha256": main.site_submit_file_sha256(path),
                "canonical_sha256": main.site_submit_canonical_text_sha256(path),
                "cfg": cfg,
                "current": current,
            }

        confirmed = main.apply_site_submit_reconciliation(
            candidate(confirmed_id),
            {"status": "submitted", "confirmed": True, "remote_ids": ["remote-1"]},
        )
        assert confirmed == "confirmed", confirmed
        assert main.site_submit_history_has_confirmed(confirmed_id, "ai1", cfg=cfg)

        safe_retry = main.apply_site_submit_reconciliation(
            candidate(absent_id),
            {"status": "absent", "confirmed": False, "complete_query": True},
        )
        assert safe_retry == "safe_retry", safe_retry
        absent_result = main.read_web_submit_result(absent_id)
        absent_item = (absent_result.get("versions") or {}).get("ai1") or {}
        assert absent_item.get("status") == "failed", absent_item
        assert absent_item.get("retryable") is True, absent_item
        assert not main.site_submit_history_has_unknown(absent_id, "ai1", cfg=cfg)
    finally:
        cleanup_book(confirmed_id)
        cleanup_book(absent_id)


def check_inflight_audit_cannot_block_dispatch() -> None:
    book_id = BOOK_IDS[0]
    cfg = submit_config()
    original_record = main.record_site_submit_history
    try:
        cleanup_book(book_id)
        main.write_meta(book_id, base_meta(book_id))
        path = main.ai_path(book_id, 1)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("dispatch must not wait for audit\n" * 100, encoding="utf-8")

        def blocked_history(*args: Any, **kwargs: Any) -> bool:
            raise AssertionError("in-flight audit must not run before browser dispatch")

        main.record_site_submit_history = blocked_history
        main.mark_site_submit_version(
            book_id,
            "ai1",
            "submitting",
            {"group_id": "dispatch-test", "task_instance_id": main.current_task_instance_id(book_id)},
            cfg=cfg,
        )
        item = (main.read_web_submit_result(book_id).get("versions") or {}).get("ai1") or {}
        assert item.get("status") == "submitting", item
    finally:
        main.record_site_submit_history = original_record
        cleanup_book(book_id)


def check_history_locks_are_isolated_by_ledger() -> None:
    local_path = main.site_submit_history_path(main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, BOOK_IDS[0])
    same_local_path = main.site_submit_history_path(main.OWNER_LOCAL, main.LOCAL_ADMIN_ID, BOOK_IDS[0])
    user_path = main.site_submit_history_path(main.OWNER_USER, "history-lock-user", BOOK_IDS[0])
    assert main.site_submit_history_lock(local_path) is main.site_submit_history_lock(same_local_path)
    assert main.site_submit_history_lock(local_path) is not main.site_submit_history_lock(user_path)


if __name__ == "__main__":
    main.ensure_dirs()
    check_exact_contract_and_response_mapping()
    check_http_https_navigation_fallback()
    check_per_file_result_and_log_text_not_evidence()
    check_manifest_is_per_item_and_job_lock_is_exact()
    check_circuit_is_rechecked_after_account_lock()
    check_remote_reconciliation_transitions()
    check_inflight_audit_cannot_block_dispatch()
    check_history_locks_are_isolated_by_ledger()
    print("site submit evidence checks passed")
