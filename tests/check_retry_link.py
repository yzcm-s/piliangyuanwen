from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main


def test_retry_resumes_pending_site_versions() -> None:
    book_id = "9999999904000000001"
    store = {
        "book_id": book_id,
        "owner_type": main.OWNER_LOCAL,
        "owner_id": main.LOCAL_ADMIN_ID,
        "status": "failed",
        "queue_status": "failed",
        "original_status": "done",
        "ai_status": "done",
        "ai_count": 3,
    }
    states = [
        {
            "retryable": True,
            "classify_pending": False,
            "sensitive_pending": False,
            "processing_pending": [],
            "done_versions": ["ai1", "ai2"],
            "submit_pending": ["original"],
            "failed_versions": ["ai3"],
            "pending_versions": ["original", "ai3"],
        },
        {
            "retryable": True,
            "classify_pending": False,
            "sensitive_pending": False,
            "processing_pending": [],
            "done_versions": ["ai1", "ai2"],
            "submit_pending": ["original"],
            "failed_versions": ["ai3"],
            "pending_versions": ["original", "ai3"],
        },
        {
            "retryable": False,
            "classify_pending": False,
            "sensitive_pending": False,
            "processing_pending": [],
            "done_versions": ["original", "ai1", "ai2", "ai3"],
            "submit_pending": [],
            "failed_versions": [],
            "pending_versions": [],
        },
    ]
    submitted_calls: list[tuple[list[str], dict[str, object]]] = []
    writes = 0
    original_functions = {
        "read_meta": main.read_meta,
        "write_meta": main.write_meta,
        "append_log": main.append_log,
        "app_config": main.app_config,
        "site_submit_config_for_task": main.site_submit_config_for_task,
        "retry_stage_state": main.retry_stage_state,
        "task_ai_retry_needed": main.task_ai_retry_needed,
        "sensitive_ai_stage_pending": main.sensitive_ai_stage_pending,
        "text_file_has_content": main.text_file_has_content,
        "submit_ready_tasks_batch": main.submit_ready_tasks_batch,
        "start_task_processing_lease": main.start_task_processing_lease,
        "touch_task_processing_lease": main.touch_task_processing_lease,
        "clear_task_processing_lease": main.clear_task_processing_lease,
    }
    try:
        main.read_meta = lambda _book_id: deepcopy(store)

        def save_meta(_book_id: str, meta: dict[str, object]) -> None:
            nonlocal writes
            writes += 1
            store.update({key: value for key, value in meta.items() if not key.startswith("_")})

        main.write_meta = save_meta
        main.append_log = lambda *_args, **_kwargs: None
        main.app_config = lambda: {"workflow": {"skip_short_original": False}}
        main.site_submit_config_for_task = lambda *_args, **_kwargs: {"enabled": True, "submit_versions": ["original", "ai1", "ai2", "ai3"]}
        main.retry_stage_state = lambda *_args, **_kwargs: states.pop(0)
        main.task_ai_retry_needed = lambda *_args, **_kwargs: False
        main.sensitive_ai_stage_pending = lambda *_args, **_kwargs: False
        main.text_file_has_content = lambda *_args, **_kwargs: True
        main.start_task_processing_lease = lambda *_args, **_kwargs: "test-lease"
        main.touch_task_processing_lease = lambda *_args, **_kwargs: None
        main.clear_task_processing_lease = lambda *_args, **_kwargs: None

        def submit(ids: list[str], **kwargs: object) -> dict[str, object]:
            submitted_calls.append((ids, kwargs))
            return {"submission_run_id": "submit_test"}

        main.submit_ready_tasks_batch = submit
        result = main.retry_task(book_id)
        retry_result = result.pop("_retry_result")
        assert submitted_calls and submitted_calls[0][0] == [book_id]
        assert submitted_calls[0][1]["force"] is False
        assert retry_result["submitted_versions"] == ["original", "ai3"]
        assert retry_result["pending_versions"] == []
        assert result["status"] == "retry_done"
        assert result["queue_status"] == "done"
        assert writes == 2
    finally:
        for name, function in original_functions.items():
            setattr(main, name, function)


def test_retry_complete_task_is_a_truthful_noop() -> None:
    book_id = "9999999904000000002"
    meta = {"book_id": book_id, "status": "done", "queue_status": "done"}
    original_read = main.read_meta
    original_write = main.write_meta
    original_log = main.append_log
    original_state = main.retry_stage_state
    original_app_config = main.app_config
    original_site_config = main.site_submit_config_for_task
    try:
        main.read_meta = lambda _book_id: deepcopy(meta)
        main.write_meta = lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("complete retry must not write metadata"))
        main.append_log = lambda *_args, **_kwargs: None
        main.app_config = lambda: {"workflow": {"skip_short_original": False}}
        main.site_submit_config_for_task = lambda *_args, **_kwargs: {"enabled": True, "submit_versions": ["original"]}
        main.retry_stage_state = lambda *_args, **_kwargs: {"retryable": False, "processing_pending": [], "pending_versions": [], "failed_versions": []}
        result = main.retry_task(book_id)
        assert result["_retry_result"]["action"] == "no_retryable_stage"
        assert result["status"] == "done"
    finally:
        main.read_meta = original_read
        main.write_meta = original_write
        main.append_log = original_log
        main.retry_stage_state = original_state
        main.app_config = original_app_config
        main.site_submit_config_for_task = original_site_config


def test_selected_retry_does_not_expand_ids() -> None:
    selected = ["9999999904000000011", "9999999904000000012"]
    calls: list[str] = []
    original_resolve = main.resolve_batch_ids
    original_context = main.run_in_task_access_context
    original_retry = main.retry_task
    try:
        main.resolve_batch_ids = lambda req, retry=False: list(req.ids)

        def run_in_context(book_id: str, function, *args, **kwargs):
            return function(*args, **kwargs)

        def retry(book_id: str) -> dict[str, object]:
            calls.append(book_id)
            return {
                "status": "partial",
                "_retry_result": {
                    "action": "resumed",
                    "ok": True,
                    "requeued": True,
                    "submitted_versions": [],
                    "pending_versions": ["ai3"],
                    "failed_versions": [],
                },
            }

        main.run_in_task_access_context = run_in_context
        main.retry_task = retry
        result = main.batch_retry_tasks(main.TaskBatchRequest(ids=selected, mode="selected"))
        assert calls == selected
        assert result["requested"] == 2
        assert result["retried"] == 2
    finally:
        main.resolve_batch_ids = original_resolve
        main.run_in_task_access_context = original_context
        main.retry_task = original_retry


def test_manual_fetch_failure_keeps_a_persistent_retry_time() -> None:
    book_id = "9999999904000000003"
    meta = {
        "book_id": book_id,
        "parse_mode": "custom",
        "platform_id": "4",
        "max_txt": 4000,
        "original_fetch_retry_count": 2,
    }
    original_visible = main.require_task_visible
    original_config = main.app_config
    original_mark = main.mark_original_fetch_retry_waiting
    original_get = main.requests.get
    captured: dict[str, object] = {}
    try:
        main.require_task_visible = lambda _book_id: deepcopy(meta)
        main.app_config = lambda: {
            "fetch": {"endpoint": "https://example.invalid", "timeout_seconds": 1, "retries": 0},
            "workflow": {},
        }
        main.requests.get = lambda *_args, **_kwargs: (_ for _ in ()).throw(main.requests.Timeout("temporary"))

        def mark(_book_id: str, value: dict[str, object], error: str) -> dict[str, object]:
            captured.update({"book_id": _book_id, "error": error})
            value["original_status"] = "waiting_fetch_retry"
            value["original_fetch_next_retry_at"] = "2026-09-24T19:00:00"
            return value

        main.mark_original_fetch_retry_waiting = mark
        result = main.fetch_original_for_task(book_id, single_attempt=True)
        assert captured["book_id"] == book_id
        assert "temporary" in str(captured["error"])
        assert result["original_status"] == "waiting_fetch_retry"
        assert result["original_fetch_next_retry_at"]
    finally:
        main.require_task_visible = original_visible
        main.app_config = original_config
        main.mark_original_fetch_retry_waiting = original_mark
        main.requests.get = original_get


def test_retry_finalize_preserves_fetch_retry_state() -> None:
    book_id = "9999999904000000004"
    meta = {
        "book_id": book_id,
        "status": "original_fetch_retry_waiting",
        "queue_status": "fetch_retry_waiting",
        "original_status": "waiting_fetch_retry",
        "original_fetch_next_retry_at": "2099-01-01T00:00:00",
    }
    original_write = main.write_meta
    try:
        main.write_meta = lambda *_args, **_kwargs: None
        result = main.finalize_retry_meta(
            book_id,
            {"processing_pending": ["original"], "pending_versions": ["ai1"], "failed_versions": []},
            deepcopy(meta),
        )
        assert result["status"] == "original_fetch_retry_waiting"
        assert result["queue_status"] == "fetch_retry_waiting"
    finally:
        main.write_meta = original_write


if __name__ == "__main__":
    test_retry_resumes_pending_site_versions()
    test_retry_complete_task_is_a_truthful_noop()
    test_selected_retry_does_not_expand_ids()
    test_manual_fetch_failure_keeps_a_persistent_retry_time()
    test_retry_finalize_preserves_fetch_retry_state()
    print("retry link checks passed")
