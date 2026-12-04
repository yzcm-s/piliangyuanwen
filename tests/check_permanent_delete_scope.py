from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main


def test_backend_preserves_selected_scope() -> None:
    selected = ["9999999905000000001", "9999999905000000002"]
    resolved: list[tuple[str, list[str]]] = []
    deleted: list[str] = []
    original = {
        "current_request_is_local_admin": main.current_request_is_local_admin,
        "process_job_is_active": main.process_job_is_active,
        "resolve_batch_ids": main.resolve_batch_ids,
        "delete_task_files": main.delete_task_files,
        "mark_permanently_deleted_by_local": main.mark_permanently_deleted_by_local,
    }
    try:
        main.current_request_is_local_admin = lambda: True
        main.process_job_is_active = lambda: False

        def resolve(req, retry=False):
            resolved.append((req.mode, list(req.ids)))
            return list(req.ids)

        main.resolve_batch_ids = resolve
        main.delete_task_files = lambda book_id, force_local_admin=False: (deleted.append(book_id) or {"ok": True, "book_id": book_id})
        main.mark_permanently_deleted_by_local = lambda _book_id: None

        result = main.batch_delete_tasks(main.TaskBatchRequest(ids=selected, mode="selected", permanent=True))
        assert result["requested"] == 2
        assert deleted == selected
        assert resolved == [("selected", selected)]
    finally:
        for name, function in original.items():
            setattr(main, name, function)


def test_empty_selected_permanent_delete_is_rejected() -> None:
    original = {
        "current_request_is_local_admin": main.current_request_is_local_admin,
        "process_job_is_active": main.process_job_is_active,
    }
    try:
        main.current_request_is_local_admin = lambda: True
        main.process_job_is_active = lambda: False
        try:
            main.batch_delete_tasks(main.TaskBatchRequest(ids=[], mode="selected", permanent=True))
        except main.HTTPException as exc:
            assert exc.status_code == 400
        else:
            raise AssertionError("empty selected permanent delete must be rejected")
    finally:
        for name, function in original.items():
            setattr(main, name, function)


def test_explicit_all_scope_remains_available() -> None:
    resolved_modes: list[str] = []
    original = {
        "current_request_is_local_admin": main.current_request_is_local_admin,
        "process_job_is_active": main.process_job_is_active,
        "resolve_batch_ids": main.resolve_batch_ids,
        "delete_task_files": main.delete_task_files,
        "mark_permanently_deleted_by_local": main.mark_permanently_deleted_by_local,
    }
    try:
        main.current_request_is_local_admin = lambda: True
        main.process_job_is_active = lambda: False

        def resolve(req, retry=False):
            resolved_modes.append(req.mode)
            return []

        main.resolve_batch_ids = resolve
        main.delete_task_files = lambda *_args, **_kwargs: {"ok": True}
        main.mark_permanently_deleted_by_local = lambda _book_id: None
        main.batch_delete_tasks(main.TaskBatchRequest(ids=[], mode="all", permanent=True))
        assert resolved_modes == ["all"]
    finally:
        for name, function in original.items():
            setattr(main, name, function)


def test_frontend_sends_ids_for_permanent_delete() -> None:
    source = (Path(__file__).resolve().parents[1] / "static" / "app.js").read_text(encoding="utf-8")
    assert 'if (mode === "selected" && !ids.length)' in source
    assert 'body: JSON.stringify({ mode, ids })' in source
    assert 'permanent ? { mode: "all", ids: [] }' not in source


if __name__ == "__main__":
    test_backend_preserves_selected_scope()
    test_empty_selected_permanent_delete_is_rejected()
    test_explicit_all_scope_remains_available()
    test_frontend_sends_ids_for_permanent_delete()
    print("permanent delete scope checks passed")
