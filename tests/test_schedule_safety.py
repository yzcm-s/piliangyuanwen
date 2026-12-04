from __future__ import annotations

import datetime as dt
from contextlib import ExitStack
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main


class FakeLock:
    def __init__(self, available: bool = True):
        self.available = available
        self.released = False

    def acquire(self, *args, **kwargs):
        return self.available

    def release(self):
        self.released = True


class ScheduleSafetyTests(unittest.TestCase):
    def setUp(self):
        self.future = (dt.datetime.now() + dt.timedelta(hours=2)).isoformat(timespec="seconds")
        self.past = (dt.datetime.now() - dt.timedelta(minutes=2)).isoformat(timespec="seconds")
        self.meta = {
            "book_id": "test-book", "owner_type": "user", "owner_id": "test-user",
            "task_instance_id": "instance-1", "schedule_id": "sched-test",
            "scheduled_execute_at": self.future, "scheduled_run_at": self.future,
            "queue_source": "scheduled_auto", "queue_status": "scheduled_waiting",
            "status": "scheduled_waiting", "classify_status": "waiting_classify",
            "created_at": main.now_iso(),
        }

    def test_future_time_takes_precedence_over_all_retry_paths(self):
        states = [
            {},
            {"retry_schedule": {"classify": {"next_retry_at": self.past}}},
            {"queue_status": "pending", "queue_recovery_pending": True},
            {"queue_status": "waiting_classify"},
            {"queue_status": "waiting_ai_service"},
        ]
        for extra in states:
            meta = {**self.meta, **extra}
            with self.subTest(extra=extra), patch.object(main, "read_meta", return_value=meta):
                self.assertFalse(main.task_auto_queue_allowed(meta, {}))
                self.assertFalse(main.task_needs_queue_processing("test-book", {}, auto_queue=True))
                self.assertFalse(main.task_needs_queue_processing("test-book", {}, auto_queue=False))
        due = {**self.meta, "scheduled_execute_at": self.past, "scheduled_run_at": self.past,
               "queue_status": "pending", "retry_schedule": {"classify": {"next_retry_at": self.past}}}
        self.assertTrue(main.task_auto_queue_allowed(due, {}))

    def test_recovery_does_not_change_unstarted_scheduled_tasks(self):
        with patch.object(main, "read_meta", return_value=dict(self.meta)), patch.object(main, "write_meta") as write:
            result = main.migrate_ai_service_waiting_states(["test-book"])
            self.assertEqual(result["changed"], 0)
            main.migrate_queue_status_consistency(["test-book"])
            write.assert_not_called()

    def test_manual_and_worker_paths_do_not_request_processing_before_due(self):
        with patch.object(main, "read_meta", return_value=dict(self.meta)), \
             patch.object(main, "require_task_visible", return_value=dict(self.meta)), \
             patch.object(main, "requests") as requests, \
             patch.object(main, "classify_missing_rows") as classify:
            for action in (
                lambda: main.fetch_original_for_task("test-book"),
                lambda: main.generate_ai_for_task("test-book"),
                lambda: main.retry_classify_meta(dict(self.meta)),
                lambda: main.process_waiting_sensitive_ai_for_task("test-book", dict(self.meta), {}),
            ):
                with self.assertRaises(main.HTTPException) as raised:
                    action()
                self.assertEqual(raised.exception.status_code, 409)
            requests.get.assert_not_called()
            classify.assert_not_called()
        with patch.object(main, "read_meta", return_value=dict(self.meta)), \
             patch.object(main, "task_retry_lock", return_value=threading.Lock()), \
             patch.object(main, "task_processing_cross_process_lock", return_value=FakeLock()), \
             patch.object(main, "start_task_processing_lease") as lease:
            result = main.process_single_queued_task_locked("test-book")
            self.assertEqual(result["status"], "scheduled_waiting")
            lease.assert_not_called()

    def test_submission_plan_skips_future_tasks(self):
        with patch.object(main, "read_meta", return_value=dict(self.meta)):
            plan = main.build_site_submit_plan(["test-book"], ["original"], {"min_file_size": 0})
        self.assertEqual(plan["groups"], [])
        self.assertEqual(plan["skipped"][0]["reason"], "schedule_not_due")

    def test_queue_start_and_release_recheck_the_appointment(self):
        with patch.object(main, "read_meta", return_value=dict(self.meta)), \
             patch.object(main, "startup_recovery_status", return_value={"status": "ready"}), \
             patch.object(main, "schedule_runtime_state_migration"), \
             patch.object(main, "process_job_lock_for_owner") as process_lock:
            result = main.start_auto_queue_job("manual_start", ["test-book"])
            self.assertFalse(result["started"])
            process_lock.assert_not_called()
        with patch.object(main, "read_meta") as read:
            self.assertEqual(main.release_schedule_tasks_for_execution({"schedule_id": "sched-test", "run_at": self.future}), [])
            read.assert_not_called()
        due_meta = {**self.meta, "scheduled_execute_at": self.past, "scheduled_run_at": self.past}
        writes = []
        with patch.object(main, "schedule_created_ids", return_value=["test-book"]), \
             patch.object(main, "read_meta", return_value=due_meta), \
             patch.object(main, "write_meta", side_effect=lambda _book, meta: writes.append(dict(meta))), \
             patch.object(main, "append_log"), patch.object(main, "append_realtime_event"):
            released = main.release_schedule_tasks_for_execution({"schedule_id": "sched-test", "run_at": self.past, "status": "waiting_execute"})
        self.assertEqual(released, ["test-book"])
        self.assertEqual(writes[0]["queue_status"], "pending")

    def test_stale_recovery_write_cannot_undo_cancellation(self):
        cancelled = {**self.meta, "scheduled_cancelled": True, "scheduled_cancelled_at": main.now_iso(),
                     "cancelled_scheduled_execute_at": self.future, "queue_source": "scheduled_cancelled", "queue_status": "manual_pending"}
        cancelled.pop("scheduled_execute_at")
        cancelled.pop("scheduled_run_at")
        captured = []
        with patch.object(main, "read_json", return_value=cancelled), \
             patch.object(main, "write_json", side_effect=lambda _path, meta: captured.append(dict(meta))), \
             patch.object(main, "invalidate_task_list_row_cache"), patch.object(main, "invalidate_task_list_cache"), \
             patch.object(main, "refresh_task_queue_index", return_value=False), patch.object(main, "invalidate_queue_status_cache"):
            main.write_meta("test-book", dict(self.meta))
        self.assertTrue(captured[0]["scheduled_cancelled"])
        self.assertNotIn("scheduled_execute_at", captured[0])
        self.assertEqual(captured[0]["queue_status"], "manual_pending")

    def test_first_persisted_shell_contains_schedule(self):
        captured = []
        initial = {key: self.meta[key] for key in ("schedule_id", "scheduled_execute_at", "scheduled_run_at", "queue_source", "queue_status", "status")}
        with patch.object(main, "read_meta", return_value={}), \
             patch.object(main, "app_config", return_value={}), \
             patch.object(main, "ai_model_label", return_value="model"), \
             patch.object(main, "current_owner_type_and_id", return_value=("user", "test-user")), \
             patch.object(main, "write_meta", side_effect=lambda _book, meta: captured.append(dict(meta))), \
             patch.object(main, "ensure_ai_slots"), patch.object(main, "append_log"):
            main.merge_task_meta({"book_id": "test-book"}, {"id": "2", "name": "test"}, 4000, 1, initial_schedule=initial)
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["scheduled_execute_at"], self.future)
        self.assertEqual(captured[0]["queue_status"], "scheduled_waiting")

    def test_past_time_and_unconfirmed_duplicates_create_nothing(self):
        with patch.object(main, "write_schedule") as write:
            with self.assertRaises(main.HTTPException) as raised:
                main.create_schedule(main.ScheduleCreateRequest(input_text="test-book", run_at=self.past))
            self.assertEqual(raised.exception.status_code, 400)
            write.assert_not_called()
        with patch.object(main, "write_schedule") as write, \
             patch.object(main, "platform_by_id", return_value={}), \
             patch.object(main, "schedule_duplicate_tasks", return_value=[{"book_id": "test-book", "status": "pending"}]):
            with self.assertRaises(main.HTTPException) as raised:
                main.create_schedule(main.ScheduleCreateRequest(input_text="test-book", run_at=self.future))
            self.assertEqual(raised.exception.status_code, 409)
            self.assertEqual(raised.exception.detail["code"], "schedule_duplicates")
            write.assert_not_called()

    def test_retention_uses_schedule_time_for_future_appointments(self):
        meta = {**self.meta, "created_at": (dt.datetime.now() - dt.timedelta(days=5)).isoformat(timespec="seconds")}
        self.assertEqual(main.task_retention_anchor(meta), main.parse_task_datetime(self.future))
        meta["scheduled_cancelled"] = True
        self.assertEqual(main.task_retention_anchor(meta), main.parse_task_datetime(meta["created_at"]))

    def test_create_wait_and_release_end_to_end_without_external_requests(self):
        real_datetime = dt.datetime
        initial_now = real_datetime.now().replace(microsecond=0)
        target = initial_now + dt.timedelta(hours=1)

        class FrozenDateTime(real_datetime):
            current = initial_now

            @classmethod
            def now(cls, tz=None):
                return cls.current if tz is None else cls.current.replace(tzinfo=tz)

        schedules, metas, first_writes = {}, {}, []
        starts = []

        def save_schedule(key, value):
            schedules[key] = dict(value)

        def save_meta(key, value):
            snapshot = dict(value)
            first_writes.append(snapshot)
            metas[key] = snapshot

        def start_job(trigger, ids):
            starts.append((trigger, list(ids)))
            return {"started": True, "job_id": "fake-job"}

        replacements = {
            "styles": lambda: [], "platform_by_id": lambda _id: {"id": "2", "name": "test"},
            "parse_books": lambda *args, **kwargs: [{"book_id": "12345", "book_name": "example"}],
            "apply_current_owner": lambda row: dict(row), "read_meta": lambda key: dict(metas.get(key, {})),
            "write_meta": save_meta, "read_schedule": lambda key: dict(schedules.get(key, {})),
            "write_schedule": save_schedule, "current_owner_type_and_id": lambda: ("user", "test-user"),
            "current_access_context": lambda: {"username": "test"}, "schedule_access_context": lambda _data: {},
            "app_config": lambda: {"workflow": {}}, "ai_model_label": lambda *_args: "fake-model",
            "ensure_ai_slots": lambda *_args: None, "task_ai_generation_complete": lambda *_args: False,
            "append_log": lambda *_args: None, "append_realtime_event": lambda *_args: None,
            "refresh_schedule_wake_timer": lambda: None, "public_schedule": lambda data: dict(data),
            "list_schedules": lambda: [], "effective_auto_queue_enabled": lambda _cfg: True,
            "start_auto_queue_job": start_job,
        }
        with ExitStack() as stack:
            stack.enter_context(patch.object(main.dt, "datetime", FrozenDateTime))
            for name, value in replacements.items():
                stack.enter_context(patch.object(main, name, side_effect=value))
            result = main.create_schedule(main.ScheduleCreateRequest(input_text="12345", run_at=target.isoformat()))
            schedule_id = result["schedule"]["schedule_id"]
            self.assertEqual(first_writes[0]["queue_status"], "scheduled_waiting")
            main.execute_due_schedule(schedules[schedule_id])
            self.assertEqual(starts, [])
            FrozenDateTime.current = target + dt.timedelta(seconds=1)
            main.execute_due_schedule(schedules[schedule_id])
            self.assertEqual(starts, [("schedule_due", ["12345"])])
            self.assertEqual(schedules[schedule_id]["status"], "running")
            self.assertEqual(metas["12345"]["queue_status"], "pending")

    def test_cancellation_preserves_files_and_blocks_auto_queue(self):
        record = {"schedule_id": "sched-test", "status": "waiting_execute", "owner_type": "user", "owner_id": "test-user", "created_ids": ["test-book"]}
        metas = {"test-book": dict(self.meta)}
        with patch.object(main, "read_schedule", side_effect=lambda _id: dict(record)), \
             patch.object(main, "schedule_owned_by_current", return_value=True), \
             patch.object(main, "schedule_access_context", return_value={}), \
             patch.object(main, "schedule_created_ids", return_value=["test-book"]), \
             patch.object(main, "read_meta", side_effect=lambda book: dict(metas.get(book, {}))), \
             patch.object(main, "write_meta", side_effect=lambda book, meta: metas.__setitem__(book, dict(meta))), \
             patch.object(main, "write_schedule", side_effect=lambda _id, data: record.update(data)), \
             patch.object(main, "public_schedule", side_effect=lambda data: data), \
             patch.object(main, "list_schedules", return_value=[]), \
             patch.object(main, "CrossProcessFileLock", return_value=FakeLock()), \
             patch.object(main, "task_processing_cross_process_lock", return_value=FakeLock()), \
             patch.object(main, "delete_task_files") as delete, \
             patch.object(main, "append_log"), patch.object(main, "append_realtime_event"):
            result = main.cancel_schedule("sched-test")
            self.assertEqual(result["preserved_count"], 1)
            self.assertEqual(record["status"], "cancelled")
            self.assertTrue(metas["test-book"]["scheduled_cancelled"])
            self.assertNotIn("scheduled_execute_at", metas["test-book"])
            self.assertFalse(main.task_auto_queue_allowed(metas["test-book"], {}))
            delete.assert_not_called()

    def test_cancel_during_active_processing_is_refused(self):
        record = {"schedule_id": "sched-test", "status": "waiting_execute", "owner_type": "user", "owner_id": "test-user"}
        with patch.object(main, "read_schedule", return_value=record), patch.object(main, "schedule_owned_by_current", return_value=True), \
             patch.object(main, "schedule_access_context", return_value={}), patch.object(main, "schedule_created_ids", return_value=["test-book"]), \
             patch.object(main, "read_meta", return_value=dict(self.meta)), patch.object(main, "CrossProcessFileLock", return_value=FakeLock()), \
             patch.object(main, "task_processing_cross_process_lock", return_value=FakeLock(False)), patch.object(main, "write_schedule") as write:
            with self.assertRaises(main.HTTPException) as raised:
                main.cancel_schedule("sched-test")
            self.assertEqual(raised.exception.status_code, 409)
            write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
