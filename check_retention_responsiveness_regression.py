import datetime as dt
import hashlib
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import main
import cleanup_expired_tasks_once as offline_cleanup
from fastapi.testclient import TestClient


class RetentionRegression(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        data = self.root / "data"
        names = {
            "ROOT": self.root,
            "DATA_DIR": data,
            "META_DIR": data / "meta",
            "ORIGINAL_DIR": data / "original",
            "ORIGINAL_RAW_DIR": data / "original_raw",
            "AI_DIR": data / "ai",
            "LOG_DIR": data / "logs",
            "SENSITIVE_HITS_DIR": data / "sensitive_hits",
            "SENSITIVE_FIXED_DIR": data / "sensitive_fixed",
            "SITE_SUBMIT_LOG_DIR": data / "site_submit",
            "SITE_SUBMIT_RESULT_DIR": data / "site_submit_result",
            "SITE_SUBMIT_HISTORY_DIR": data / "site_submit_history",
            "RUNTIME_LOCK_DIR": self.root / "locks",
        }
        for key, path in names.items():
            path.mkdir(parents=True, exist_ok=True)
            patcher = mock.patch.object(main, key, path)
            patcher.start()
            self.addCleanup(patcher.stop)
        for key, value in {
            "TASK_QUEUE_INDEX": {},
            "TASK_META_INDEX": {},
            "TASK_QUEUE_INDEX_PENDING": {},
            "TASK_QUEUE_INDEX_READY": False,
            "TASK_QUEUE_INDEX_BUILDING": False,
            "RETENTION_ACTIVE_MUTATIONS": 0,
            "RETENTION_BATCH_RUNNING": False,
        }.items():
            patcher = mock.patch.object(main, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for key, value in {
            "local_app_config": {"storage": {"auto_cleanup_enabled": True, "cleanup_keep_days": 2}},
            "read_web_submit_result": {},
        }.items():
            patcher = mock.patch.object(main, key, return_value=value)
            patched = patcher.start()
            setattr(self, "mock_" + key, patched)
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(main, "append_system_log")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.now = dt.datetime(2026, 11, 16, 10, 0)

    def create_task(self, number, age_days, status, owner):
        book_id = f"u_{owner}_{11010578000 + number}"
        meta = {
            "book_id": book_id,
            "owner_type": "user",
            "owner_id": owner,
            "created_at": (self.now - dt.timedelta(days=age_days)).isoformat(),
            "queue_status": status,
        }
        main.meta_path(book_id).write_text(json.dumps(meta), encoding="utf-8")
        main.original_path(book_id).write_text("original " + book_id, encoding="utf-8")
        ai = main.ai_path(book_id, 1)
        ai.parent.mkdir(parents=True, exist_ok=True)
        ai.write_text("AI " + book_id, encoding="utf-8")
        return book_id

    def test_archive_old_completed_and_waiting_tasks_but_protect_active_and_unknown(self):
        completed = self.create_task(1, 3, "done", "user_a")
        waiting = self.create_task(2, 3, "pending", "user_b")
        active = self.create_task(3, 3, "processing", "user_a")
        unknown = self.create_task(4, 3, "done", "user_b")
        recent = self.create_task(5, 1, "done", "user_b")
        leased = self.create_task(12, 3, "pending", "user_b")
        ledger_unknown = self.create_task(13, 3, "done", "user_b")
        leased_meta = json.loads(main.meta_path(leased).read_text(encoding="utf-8"))
        leased_meta["queue_lease_id"] = "lease-in-progress"
        main.meta_path(leased).write_text(json.dumps(leased_meta), encoding="utf-8")
        self.mock_read_web_submit_result.side_effect = lambda book_id, *args: (
            {"versions": {"ai1": {"status": "unknown"}}} if book_id == unknown else {}
        )
        history = main.SITE_SUBMIT_HISTORY_DIR / "keep.json"
        history.write_text("history", encoding="utf-8")
        with mock.patch.object(main, "read_site_submit_history", side_effect=lambda book_id, *_args: (
            {"versions": {"ai1": [{"status": "unknown"}]}} if book_id == ledger_unknown else {}
        )):
            result = main.cleanup_expired_created_tasks(
                now=self.now, limit=20, candidate_ids=[completed, waiting, active, unknown, recent, leased, ledger_unknown]
            )
        self.assertEqual(result["deleted"], 2)
        self.assertEqual(result["skipped_busy"], 2)
        self.assertEqual(result["skipped_unknown"], 2)
        backup = Path(result["backup_dir"])
        for book_id in (completed, waiting):
            self.assertFalse(main.meta_path(book_id).exists())
            self.assertFalse(main.original_path(book_id).exists())
            self.assertFalse(main.ai_path(book_id, 1).exists())
            self.assertTrue((backup / "meta" / f"{book_id}.json").exists())
            self.assertEqual((backup / "original" / f"{book_id}.txt").read_text(encoding="utf-8"), "original " + book_id)
            self.assertEqual((backup / "ai" / "ai1" / f"{book_id}.txt").read_text(encoding="utf-8"), "AI " + book_id)
        for book_id in (active, unknown, recent, leased, ledger_unknown):
            self.assertTrue(main.meta_path(book_id).exists())
        self.assertTrue(history.exists())
        self.assertEqual(len((backup / "manifest.jsonl").read_text(encoding="utf-8").splitlines()), 2)

    def test_failed_backup_never_removes_task(self):
        book_id = self.create_task(6, 3, "done", "user_a")
        with mock.patch.object(main.os, "link", side_effect=OSError("unsupported")), mock.patch.object(main.filecmp, "cmp", return_value=False):
            result = main.cleanup_expired_created_tasks(now=self.now, candidate_ids=[book_id])
        self.assertEqual(result["deleted"], 0)
        self.assertEqual(result["failed"], 1)
        self.assertTrue(main.meta_path(book_id).exists())
        self.assertTrue(main.original_path(book_id).exists())
        self.assertTrue(main.ai_path(book_id, 1).exists())

    def test_resolved_unknown_history_does_not_prevent_cleanup(self):
        book_id = self.create_task(14, 3, "done", "user_a")
        history = {"versions": {"ai1": [{"status": "unknown", "resolved_at": self.now.isoformat()}]}}
        with mock.patch.object(main, "read_site_submit_history", return_value=history):
            result = main.cleanup_expired_created_tasks(now=self.now, candidate_ids=[book_id])
        self.assertEqual(result["deleted"], 1)

    def test_active_web_mutation_prevents_cleanup(self):
        book_id = self.create_task(7, 3, "done", "user_a")
        main.RETENTION_ACTIVE_MUTATIONS = 1
        result = main.cleanup_expired_created_tasks(now=self.now, candidate_ids=[book_id])
        self.assertEqual(result["status"], "busy")
        self.assertTrue(main.meta_path(book_id).exists())

    def test_unrelated_reconciliation_does_not_block_cleanup(self):
        book_id = self.create_task(11, 3, "done", "user_a")
        self.assertTrue(main.SITE_SUBMIT_RECONCILE_LOCK.acquire(blocking=False))
        try:
            result = main.cleanup_expired_created_tasks(now=self.now, candidate_ids=[book_id])
        finally:
            main.SITE_SUBMIT_RECONCILE_LOCK.release()
        self.assertEqual(result["deleted"], 1)

    def test_delete_failure_restores_metadata_and_content(self):
        book_id = self.create_task(10, 3, "done", "user_a")
        original_unlink = Path.unlink

        def fail_original(path, *args, **kwargs):
            if path == main.original_path(book_id).resolve():
                raise PermissionError("simulated delete failure")
            return original_unlink(path, *args, **kwargs)

        with mock.patch.object(Path, "unlink", fail_original):
            result = main.cleanup_expired_created_tasks(now=self.now, candidate_ids=[book_id])
        self.assertEqual(result["deleted"], 0)
        self.assertEqual(result["failed"], 1)
        self.assertTrue(main.meta_path(book_id).exists())
        self.assertTrue(main.original_path(book_id).exists())
        self.assertTrue(main.ai_path(book_id, 1).exists())

    def test_offline_parallel_cleanup_keeps_manifest_and_active_tasks(self):
        old = [self.create_task(number, 10, "done", "user_a") for number in range(20, 28)]
        active = self.create_task(28, 10, "processing", "user_b")
        leased = self.create_task(29, 10, "pending", "user_b")
        ledger_unknown = self.create_task(30, 10, "done", "user_b")
        leased_meta = json.loads(main.meta_path(leased).read_text(encoding="utf-8"))
        leased_meta["queue_lease_id"] = "lease-in-progress"
        main.meta_path(leased).write_text(json.dumps(leased_meta), encoding="utf-8")
        with mock.patch.object(main, "read_site_submit_history", side_effect=lambda book_id, *_args: (
            {"versions": {"ai1": [{"status": "unknown"}]}} if book_id == ledger_unknown else {}
        )):
            result = offline_cleanup.run(limit=50, workers=4)
        self.assertTrue(result["ok"])
        self.assertEqual(result["deleted"], len(old))
        self.assertEqual(result["skipped_busy"], 2)
        self.assertEqual(result["skipped_unknown"], 1)
        self.assertTrue(main.meta_path(active).exists())
        self.assertTrue(main.meta_path(leased).exists())
        self.assertTrue(main.meta_path(ledger_unknown).exists())
        backup = Path(result["backup_dir"])
        manifest = [json.loads(line) for line in (backup / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual({item["book_id"] for item in manifest}, set(old))
        for book_id in old:
            self.assertFalse(main.meta_path(book_id).exists())
            self.assertTrue((backup / "meta" / f"{book_id}.json").exists())

    def test_task_index_keeps_updates_and_deletes_during_scan(self):
        old = self.create_task(8, 3, "done", "user_a")
        entered, release = threading.Event(), threading.Event()
        original = main.read_json

        def paused_read(path, default):
            if path == main.meta_path(old) and not entered.is_set():
                entered.set()
                self.assertTrue(release.wait(5))
            return original(path, default)

        with mock.patch.object(main, "read_json", side_effect=paused_read):
            thread = threading.Thread(target=main.rebuild_task_queue_index)
            thread.start()
            self.assertTrue(entered.wait(5))
            new = "u_user_b_11010578009"
            main.refresh_task_queue_index(new, {"book_id": new, "owner_type": "user", "owner_id": "user_b", "queue_status": "pending"})
            main.remove_task_queue_index(old)
            release.set()
            thread.join(5)
            self.assertFalse(thread.is_alive())
        self.assertIn(new, main.TASK_META_INDEX)
        self.assertNotIn(old, main.TASK_META_INDEX)


class StartupRegression(unittest.TestCase):
    def test_default_list_skips_expired_completed_but_not_pending_tasks(self):
        cutoff = dt.datetime(2026, 11, 14, 10, 0)
        old_done = {"book_id": "11010578001", "owner_type": "local", "created_at": "2026-11-10T10:00:00", "queue_status": "done"}
        old_pending = {**old_done, "book_id": "11010578002", "queue_status": "pending"}
        with tempfile.TemporaryDirectory() as temp_dir:
            with (
                mock.patch.object(main, "AI_DIR", Path(temp_dir)),
                mock.patch.object(main, "app_config", return_value={}),
                mock.patch.object(main, "retention_cutoff", return_value=cutoff),
                mock.patch.object(main, "task_visible_to_current", return_value=True),
                mock.patch.object(main, "visible_task_meta_index_records", return_value=[("11010578001", old_done, 0)]),
                mock.patch.object(main, "task_list_static_snapshot", side_effect=RuntimeError("snapshot reached")),
                mock.patch.object(main, "site_submit_config_for_task", return_value={}),
            ):
                self.assertEqual(main.build_task_list("default", "2026-11-16", ""), [])
                with mock.patch.object(main, "visible_task_meta_index_records", return_value=[("11010578002", old_pending, 0)]):
                    with self.assertRaisesRegex(RuntimeError, "snapshot reached"):
                        main.build_task_list("default", "2026-11-16", "")

    def test_reconciliation_respects_per_task_lock(self):
        lock = mock.Mock()
        lock.acquire.return_value = False
        with (
            mock.patch.object(main, "task_processing_cross_process_lock", return_value=lock),
            mock.patch.object(main, "_apply_site_submit_reconciliation_locked") as apply,
        ):
            self.assertEqual(main.apply_site_submit_reconciliation({"book_id": "11010578001"}, {}), "busy")
            apply.assert_not_called()

    def test_repeated_request_returns_existing_job_and_rejects_changed_content(self):
        req = main.ProcessRequest(input_text="same input", request_id="stable-id")
        payload = {
            "platform_id": req.platform_id, "input_text": req.input_text, "parse_mode": req.parse_mode,
            "column_preset_id": req.column_preset_id, "column_order": req.column_order,
            "max_txt": req.max_txt, "ai_count": req.ai_count,
        }
        fingerprint = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        owner_key = main.process_owner_key()
        job_id = "job_req_" + hashlib.sha256((owner_key + "|" + req.request_id).encode("utf-8")).hexdigest()[:32]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / f"{job_id}.json"
            path.write_text(json.dumps({"id": job_id, "status": "done", "owner_type": "local", "owner_id": "local_admin", "request_fingerprint": fingerprint}), encoding="utf-8")
            with (
                mock.patch.object(main, "PROCESS_JOB_DIR", Path(temp_dir)),
                mock.patch.object(main, "wait_for_startup_recovery"),
                mock.patch.object(main, "schedule_runtime_state_migration") as schedule,
            ):
                self.assertEqual(main.start_process_job(req)["id"], job_id)
                schedule.assert_not_called()
                with self.assertRaises(main.HTTPException) as raised:
                    main.start_process_job(main.ProcessRequest(input_text="different input", request_id="stable-id"))
                self.assertEqual(raised.exception.status_code, 409)

    def test_new_request_is_recorded_and_retry_does_not_start_another_job(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        job_dir = root / "process_jobs"
        stop_dir = root / "stopped_jobs"
        meta_dir = root / "meta"
        lock_dir = root / "locks"
        job_dir.mkdir()
        stop_dir.mkdir()
        meta_dir.mkdir()
        lock_dir.mkdir()
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        calls = []

        def process(req, progress):
            calls.append(req.input_text)
            main.write_meta("11010578099", {
                "book_id": "11010578099", "owner_type": "local", "owner_id": "local_admin",
                "created_at": dt.datetime.now().isoformat(), "queue_status": "pending",
            })
            entered.set()
            if not release.wait(5):
                raise RuntimeError("test release timed out")
            finished.set()
            return {"steps": [], "accepted": 1}

        try:
            with (
                mock.patch.object(main, "PROCESS_JOB_DIR", job_dir),
                mock.patch.object(main, "PROCESS_JOB_STOP_DIR", stop_dir),
                mock.patch.object(main, "META_DIR", meta_dir),
                mock.patch.object(main, "RUNTIME_LOCK_DIR", lock_dir),
                mock.patch.object(main, "wait_for_startup_recovery"),
                mock.patch.object(main, "schedule_runtime_state_migration"),
                mock.patch.object(main, "save_work_form_state"),
                mock.patch.object(main, "process_batch", side_effect=process),
                mock.patch.object(main, "process_stop_requested", return_value=False),
                mock.patch.object(main, "ProcessJobHeartbeat"),
            ):
                req = main.ProcessRequest(input_text="isolated task", request_id="one-request")
                first = main.start_process_job(req)
                self.assertTrue(entered.wait(5))
                retry = main.start_process_job(req)
                self.assertEqual(first["id"], retry["id"])
                self.assertEqual(calls, ["isolated task"])
                self.assertTrue(main.meta_path("11010578099").exists())
                release.set()
                self.assertTrue(finished.wait(5))
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline and main.read_process_job(first["id"]).get("status") == "running":
                    time.sleep(0.01)
                self.assertEqual(main.read_process_job(first["id"])["status"], "done")
        finally:
            release.set()

    def test_task_is_persisted_before_scheduling_website_sync(self):
        saved = []
        row = {"book_id": "11010578001", "style": "test", "gender": "test"}

        def persist(*_args, **_kwargs):
            saved.append(row["book_id"])
            return dict(row)

        def check_order():
            self.assertEqual(saved, [row["book_id"]])
            raise RuntimeError("stop after verifying order")

        with (
            mock.patch.object(main, "app_config", return_value={"workflow": {}, "fetch": {}, "rewrite": {}}),
            mock.patch.object(main, "styles", return_value=[]),
            mock.patch.object(main, "platform_by_id", return_value={}),
            mock.patch.object(main, "parse_books", return_value=[row]),
            mock.patch.object(main, "apply_current_owner", side_effect=lambda item: dict(item)),
            mock.patch.object(main, "read_meta", return_value={}),
            mock.patch.object(main, "merge_task_meta", side_effect=persist),
            mock.patch.object(main, "schedule_site_style_sync", side_effect=check_order),
        ):
            with self.assertRaisesRegex(RuntimeError, "stop after verifying order"):
                main.process_batch(main.ProcessRequest(input_text="test"))

    def test_website_style_sync_does_not_block_task_thread(self):
        entered, release = threading.Event(), threading.Event()
        seen = []

        def slow_sync():
            seen.append(main.current_owner_type_and_id())
            entered.set()
            release.wait(5)
            return {"ok": True}

        token = main.CURRENT_ACCESS_CONTEXT.set({"owner_type": "user", "owner_id": "user_a"})
        try:
            with (
                mock.patch.object(main, "SITE_STYLE_SYNC_THREAD", None),
                mock.patch.object(main, "app_config", return_value={"workflow": {}}),
                mock.patch.object(main, "web_submit_config", return_value={"enabled": True}),
                mock.patch.object(main, "maybe_sync_site_styles_before_workflow", side_effect=slow_sync),
            ):
                started = time.monotonic()
                result = main.schedule_site_style_sync()
                self.assertLess(time.monotonic() - started, 1)
                self.assertTrue(result["scheduled"])
                self.assertTrue(entered.wait(5))
                self.assertEqual(seen, [("user", "user_a")])
                release.set()
                main.SITE_STYLE_SYNC_THREAD.join(5)
        finally:
            release.set()
            main.CURRENT_ACCESS_CONTEXT.reset(token)

    def test_recovery_keeps_recent_and_inflight_tasks(self):
        now = dt.datetime.now()
        old = (now - dt.timedelta(days=3)).isoformat()
        recent = (now - dt.timedelta(days=1)).isoformat()
        records = {
            "old_done": {"created_at": old, "queue_status": "done"},
            "old_inflight": {"created_at": old, "queue_status": "processing"},
            "recent": {"created_at": recent, "queue_status": "pending"},
            "no_creation_time": {"queue_status": "pending"},
        }
        with (
            mock.patch.object(main, "TASK_QUEUE_INDEX_READY", True),
            mock.patch.object(main, "TASK_META_INDEX", records),
            mock.patch.object(main, "local_app_config", return_value={"storage": {"auto_cleanup_enabled": True, "cleanup_keep_days": 2}}),
        ):
            self.assertEqual(set(main.recovery_candidate_task_ids()), {"old_inflight", "recent", "no_creation_time"})

    def test_http_reports_recovery_without_accepting_task(self):
        event = threading.Event()
        with (
            mock.patch.object(main, "STARTUP_RECOVERY_STARTED", True),
            mock.patch.object(main, "STARTUP_RECOVERY_DONE", event),
            mock.patch.object(main, "STARTUP_RECOVERY_ERROR", ""),
            mock.patch.object(main, "STARTUP_RECOVERY_STAGE", "process_job_index"),
        ):
            client = TestClient(main.app)
            status = client.get("/api/realtime/status")
            self.assertEqual(status.status_code, 200)
            self.assertEqual(status.json()["recovery"]["status"], "recovering")
            response = client.post("/api/process/start", json={"input_text": "test"})
            self.assertEqual(response.status_code, 503)
            self.assertIn("未接收", response.json()["detail"])

    def test_recent_sessions_do_not_rewrite_on_every_poll(self):
        token = "test-token"
        session = {
            "token_hash": main.token_hash(token),
            "user_id": "user_a",
            "expires_at": (dt.datetime.now() + dt.timedelta(days=1)).isoformat(),
            "last_seen_at": dt.datetime.now().isoformat(),
        }
        with (
            mock.patch.object(main, "read_sessions", return_value={"sessions": [session]}),
            mock.patch.object(main, "find_account", return_value={"user_id": "user_a", "enabled": True}),
            mock.patch.object(main, "write_sessions") as write,
        ):
            self.assertEqual(main.resolve_session_user(token)["user_id"], "user_a")
            self.assertEqual(main.resolve_session_user(token)["user_id"], "user_a")
            write.assert_not_called()

    def test_queue_candidates_use_each_owners_context_and_recheck_task(self):
        candidates = {
            "u_user_a_11010578001": {"owner_type": "user", "owner_id": "user_a", "queue_status": "pending"},
            "u_user_b_11010578002": {"owner_type": "user", "owner_id": "user_b", "queue_status": "pending"},
        }
        seen = []

        def needs(book_id, cfg, **_kwargs):
            seen.append((book_id, main.current_owner_type_and_id(), cfg["owner"]))
            return True

        def context(book_id, meta):
            return {"owner_type": "user", "owner_id": meta["owner_id"]}

        with (
            mock.patch.object(main, "TASK_META_INDEX", candidates),
            mock.patch.object(main, "ensure_task_queue_index"),
            mock.patch.object(main, "global_auto_queue_enabled", return_value=True),
            mock.patch.object(main, "owner_auto_queue_enabled", return_value=True),
            mock.patch.object(main, "task_auto_queue_allowed", return_value=True),
            mock.patch.object(main, "task_access_context", side_effect=context),
            mock.patch.object(main, "app_config", side_effect=lambda: {"owner": main.current_owner_type_and_id()[1]}),
            mock.patch.object(main, "task_needs_queue_processing", side_effect=needs),
        ):
            batches = main.queued_task_batches()
        self.assertEqual(sum(len(ids) for _owner, ids in batches), 2)
        self.assertEqual({(owner[1], configured) for _book_id, owner, configured in seen}, {("user_a", "user_a"), ("user_b", "user_b")})

    def test_job_index_keeps_updates_and_deletes_during_scan(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            job_dir = Path(temp_dir)
            old_path = job_dir / "job_old.json"
            old_path.write_text(json.dumps({"id": "job_old", "status": "done", "owner_type": "user", "owner_id": "user_a"}), encoding="utf-8")
            entered, release = threading.Event(), threading.Event()
            original = main.read_json

            def paused_read(path, default):
                if path == old_path and not entered.is_set():
                    entered.set()
                    self.assertTrue(release.wait(5))
                return original(path, default)

            with (
                mock.patch.object(main, "PROCESS_JOB_DIR", job_dir),
                mock.patch.object(main, "PROCESS_JOB_INDEX", {}),
                mock.patch.object(main, "PROCESS_JOB_OWNER_INDEX", {}),
                mock.patch.object(main, "PROCESS_JOB_INDEX_PENDING", {}),
                mock.patch.object(main, "PROCESS_JOB_INDEX_READY", False),
                mock.patch.object(main, "PROCESS_JOB_INDEX_BUILDING", False),
                mock.patch.object(main, "PROCESS_INSTANCE_JOB_IDS", set()),
                mock.patch.object(main, "read_json", side_effect=paused_read),
            ):
                thread = threading.Thread(target=main.rebuild_process_job_index)
                thread.start()
                self.assertTrue(entered.wait(5))
                main.update_process_job_index("job_new", {"status": "running", "owner_type": "user", "owner_id": "user_b"})
                main.remove_process_job_index("job_old")
                release.set()
                thread.join(5)
                self.assertFalse(thread.is_alive())
                self.assertIn("job_new", main.PROCESS_JOB_INDEX)
                self.assertNotIn("job_old", main.PROCESS_JOB_INDEX)

    def test_recovery_returns_quick_status_and_does_not_accept_start(self):
        event = threading.Event()
        with (
            mock.patch.object(main, "STARTUP_RECOVERY_STARTED", True),
            mock.patch.object(main, "STARTUP_RECOVERY_DONE", event),
            mock.patch.object(main, "STARTUP_RECOVERY_ERROR", ""),
            mock.patch.object(main, "STARTUP_RECOVERY_STAGE", "process_job_index"),
            mock.patch.object(main, "read_realtime_events", side_effect=AssertionError("must not scan")),
        ):
            self.assertEqual(main.realtime_status_summary()["recovery"]["status"], "recovering")
            self.assertEqual(main.queue_status_summary()["recovery"]["status"], "recovering")
            with self.assertRaises(main.HTTPException) as raised:
                main.process_start_api(main.ProcessRequest(input_text="test"))
            self.assertEqual(raised.exception.status_code, 503)

    def test_failed_recovery_does_not_open_dispatch_gate(self):
        event = threading.Event()
        with (
            mock.patch.object(main, "STARTUP_RECOVERY_STARTED", True),
            mock.patch.object(main, "STARTUP_RECOVERY_DONE", event),
            mock.patch.object(main, "STARTUP_RECOVERY_ERROR", ""),
            mock.patch.object(main, "STARTUP_RECOVERY_STAGE", ""),
            mock.patch.object(main, "append_system_log"),
            mock.patch.object(main, "rebuild_process_job_index", side_effect=RuntimeError("failure")),
        ):
            main.startup_recovery_worker()
            self.assertFalse(event.is_set())
            self.assertEqual(main.startup_recovery_status()["status"], "failed")


if __name__ == "__main__":
    unittest.main()
