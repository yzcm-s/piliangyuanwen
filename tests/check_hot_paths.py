import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


class FakeOwnerLock:
    def acquire(self, blocking=True):
        return True

    def release(self):
        return None


class FakeFileLock:
    def __init__(self, _name):
        pass

    def acquire(self):
        return True


class FakeThread:
    def __init__(self, target=None, daemon=None, **_kwargs):
        self.target = target
        self.daemon = daemon

    def start(self):
        return None


class HotPathChecks(unittest.TestCase):
    def test_tail_text_lines_matches_full_splitlines(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "events.jsonl"
            expected = [json.dumps({"index": index, "text": f"事件-{index}"}, ensure_ascii=False) for index in range(1000)]
            path.write_text("\n".join(expected) + "\n", encoding="utf-8")
            self.assertEqual(main.tail_text_lines(path, 120, chunk_size=257), expected[-120:])

    def test_latest_process_jobs_uses_owner_index_and_mtime_order(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            job_dir = root / "jobs"
            stop_dir = root / "stops"
            job_dir.mkdir()
            stop_dir.mkdir()
            fixtures = [
                ("job_user_a_old", "user", "user_a", 100),
                ("job_local", "local", "local_admin", 200),
                ("job_user_b", "user", "user_b", 300),
                ("job_user_a_new", "user", "user_a", 400),
            ]
            for job_id, owner_type, owner_id, mtime in fixtures:
                path = job_dir / f"{job_id}.json"
                path.write_text(
                    json.dumps(
                        {
                            "id": job_id,
                            "status": "done",
                            "owner_type": owner_type,
                            "owner_id": owner_id,
                        }
                    ),
                    encoding="utf-8",
                )
                os.utime(path, (mtime, mtime))

            with (
                mock.patch.object(main, "PROCESS_JOB_DIR", job_dir),
                mock.patch.object(main, "PROCESS_JOB_STOP_DIR", stop_dir),
                mock.patch.object(main, "PROCESS_JOB_INDEX", {}),
                mock.patch.object(main, "PROCESS_JOB_OWNER_INDEX", {}),
                mock.patch.object(main, "PROCESS_JOB_INDEX_READY", False),
            ):
                result = main.rebuild_process_job_index()
                self.assertEqual(result["indexed"], 4)
                token = main.CURRENT_ACCESS_CONTEXT.set(
                    {
                        "mode": "portal",
                        "owner_type": "user",
                        "owner_id": "user_a",
                        "user_id": "user_a",
                        "is_local_admin": False,
                    }
                )
                try:
                    rows = main.latest_process_jobs(20)
                finally:
                    main.CURRENT_ACCESS_CONTEXT.reset(token)
                self.assertEqual([row["id"] for row in rows], ["job_user_a_new", "job_user_a_old"])

    def test_process_job_get_is_read_only_while_maintenance_can_repair(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            job_dir = root / "jobs"
            stop_dir = root / "stops"
            job_dir.mkdir()
            stop_dir.mkdir()
            job_id = "job_stale_read_only"
            path = job_dir / f"{job_id}.json"
            path.write_text(
                json.dumps(
                    {
                        "id": job_id,
                        "status": "running",
                        "owner_type": "local",
                        "owner_id": "local_admin",
                        "started_at": "2020-01-01T00:00:00",
                        "steps": [],
                    }
                ),
                encoding="utf-8",
            )
            before = path.read_bytes()
            with (
                mock.patch.object(main, "PROCESS_JOB_DIR", job_dir),
                mock.patch.object(main, "PROCESS_JOB_STOP_DIR", stop_dir),
                mock.patch.object(main, "PROCESS_JOB_INDEX", {}),
                mock.patch.object(main, "PROCESS_JOB_OWNER_INDEX", {}),
                mock.patch.object(main, "PROCESS_JOB_INDEX_READY", False),
                mock.patch.object(main, "PROCESS_INSTANCE_JOB_IDS", set()),
            ):
                snapshot = main.process_job_api(job_id)
                self.assertEqual(snapshot["status"], "running")
                self.assertEqual(path.read_bytes(), before)
                repaired = main.read_process_job(job_id)
                self.assertEqual(repaired["status"], "failed")

    def test_start_process_job_schedules_maintenance_without_running_it_inline(self):
        written = {}

        def fake_write(job_id, data):
            written[job_id] = {"id": job_id, **dict(data), "updated_at": main.now_iso()}

        def fake_read(job_id):
            return dict(written.get(job_id) or {})

        with (
            mock.patch.object(main, "ACTIVE_PROCESS_JOB_IDS", {}),
            mock.patch.object(main, "ACTIVE_PROCESS_FILE_LOCKS", {}),
            mock.patch.object(main, "ACTIVE_PROCESS_JOB_ID", ""),
            mock.patch.object(main, "process_job_lock_for_owner", return_value=FakeOwnerLock()),
            mock.patch.object(main, "CrossProcessFileLock", FakeFileLock),
            mock.patch.object(main.threading, "Thread", FakeThread),
            mock.patch.object(main, "save_work_form_state"),
            mock.patch.object(main, "write_process_job", side_effect=fake_write),
            mock.patch.object(main, "read_process_job", side_effect=fake_read),
            mock.patch.object(main, "invalidate_queue_status_cache"),
            mock.patch.object(main, "wait_for_startup_recovery") as wait_recovery,
            mock.patch.object(main, "schedule_runtime_state_migration", return_value={"scheduled": True}) as schedule,
            mock.patch.object(
                main,
                "migrate_runtime_states_if_needed",
                side_effect=AssertionError("migration must not run inline"),
            ),
        ):
            started_at = time.perf_counter()
            job = main.start_process_job(main.ProcessRequest(platform_id="2", input_text="123456"))
            elapsed = time.perf_counter() - started_at

        self.assertLess(elapsed, 1.0)
        self.assertEqual(job["status"], "running")
        wait_recovery.assert_called_once_with()
        schedule.assert_called_once_with()

    def test_queue_status_uses_projection_without_scanning_tasks(self):
        entries = {
            "u_user_a_10001": {
                "id": "u_user_a_10001",
                "owner_type": "user",
                "owner_id": "user_a",
                "queue_status": "pending",
                "waiting": True,
                "processing": False,
                "sort_time": 2.0,
            },
            "u_user_a_10002": {
                "id": "u_user_a_10002",
                "owner_type": "user",
                "owner_id": "user_a",
                "queue_status": "processing",
                "waiting": False,
                "processing": True,
                "sort_time": 3.0,
            },
            "u_user_b_10003": {
                "id": "u_user_b_10003",
                "owner_type": "user",
                "owner_id": "user_b",
                "queue_status": "pending",
                "waiting": True,
                "processing": False,
                "sort_time": 1.0,
            },
        }
        token = main.CURRENT_ACCESS_CONTEXT.set(
            {
                "mode": "portal",
                "owner_type": "user",
                "owner_id": "user_a",
                "user_id": "user_a",
                "is_local_admin": False,
            }
        )
        try:
            with (
                mock.patch.object(main, "TASK_QUEUE_INDEX", entries),
                mock.patch.object(main, "TASK_QUEUE_INDEX_READY", True),
                mock.patch.object(main, "queued_task_ids", side_effect=AssertionError("must not scan queued tasks")),
                mock.patch.object(main, "read_meta", side_effect=AssertionError("must not read task metadata")),
                mock.patch.object(main, "app_config", return_value={"workflow": {"auto_queue_enabled": True}}),
                mock.patch.object(main, "global_auto_queue_enabled", return_value=True),
                mock.patch.object(main, "latest_process_job_summary", return_value={}),
                mock.patch.object(main, "find_latest_active_process_job_id", return_value=""),
            ):
                result = main.build_queue_status_summary()
        finally:
            main.CURRENT_ACCESS_CONTEXT.reset(token)
        self.assertEqual(result["waiting_count"], 1)
        self.assertEqual(result["pending_count"], 1)
        self.assertEqual(result["processing_count"], 1)
        self.assertEqual(result["waiting_sample"], ["u_user_a_10001"])
        self.assertEqual(result["processing_sample"], ["u_user_a_10002"])

    def test_task_list_cache_rebuilds_only_dirty_task(self):
        token = main.CURRENT_ACCESS_CONTEXT.set(
            {
                "mode": "portal",
                "owner_type": "user",
                "owner_id": "user_a",
                "user_id": "user_a",
                "is_local_admin": False,
            }
        )
        calls = []

        def fake_build(scope, target_date, query, candidate_metas=None):
            calls.append(None if candidate_metas is None else sorted(candidate_metas))
            if candidate_metas is None:
                return [
                    {"id": "u_user_a_10001", "updated_at": "2026-09-24T10:00:00", "status": "old"},
                    {"id": "u_user_a_10002", "updated_at": "2026-09-24T09:00:00", "status": "same"},
                ]
            return [
                {"id": "u_user_a_10001", "updated_at": "2026-09-24T11:00:00", "status": "new"}
            ]

        try:
            with (
                mock.patch.object(main, "TASK_LIST_CACHE", {}),
                mock.patch.object(main, "TASK_LIST_BUILD_LOCKS", {}),
                mock.patch.object(main, "TASK_LIST_CACHE_DIRTY", {}),
                mock.patch.object(main, "TASK_LIST_CACHE_CHANGE_SEQ", 0),
                mock.patch.object(main, "build_task_list", side_effect=fake_build),
                mock.patch.object(
                    main,
                    "read_meta",
                    return_value={
                        "book_id": "u_user_a_10001",
                        "owner_type": "user",
                        "owner_id": "user_a",
                    },
                ),
            ):
                initial = main.list_tasks()
                main.invalidate_task_list_cache(
                    {"owner_type": "user", "owner_id": "user_a"},
                    "u_user_a_10001",
                )
                patched = main.list_tasks()
                cached = main.list_tasks()
        finally:
            main.CURRENT_ACCESS_CONTEXT.reset(token)

        self.assertEqual(calls, [None, ["u_user_a_10001"]])
        self.assertEqual([row["id"] for row in initial], ["u_user_a_10001", "u_user_a_10002"])
        self.assertEqual([row["id"] for row in patched], ["u_user_a_10001", "u_user_a_10002"])
        self.assertEqual(patched[0]["status"], "new")
        self.assertEqual(cached, patched)


if __name__ == "__main__":
    unittest.main()
