import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import main


class SmartLayoutIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        names = {
            "DATA_DIR": self.root / "data",
            "META_DIR": self.root / "data" / "meta",
            "ORIGINAL_DIR": self.root / "data" / "original",
            "ORIGINAL_RAW_DIR": self.root / "data" / "original_raw",
            "AI_DIR": self.root / "data" / "ai",
            "LOG_DIR": self.root / "data" / "logs",
            "LAYOUT_SOURCE_DIR": self.root / "data" / "layout_sources",
            "LAYOUT_BACKUP_DIR": self.root / "data" / "layout_backups",
            "LAYOUT_JOB_DIR": self.root / "data" / "layout_jobs",
            "ATOMIC_WRITE_TMP_DIR": self.root / "data" / "atomic",
            "RUNTIME_LOCK_DIR": self.root / "locks",
        }
        for key, path in names.items():
            path.mkdir(parents=True, exist_ok=True)
            patcher = mock.patch.object(main, key, path)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.cfg = {
            "layout": {
                "apply_to_original": True, "apply_to_ai": True,
                "apply_sensitive": False, "apply_chapter_cleanup": False,
                "smart": {"columns": 17, "prefix_lines": 1, "font": "微软雅黑", "pair_fill": True},
            },
            "workflow": {"min_original_chars": 0, "skip_short_original": False},
        }
        patcher = mock.patch.object(main, "app_config", return_value=self.cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(main, "save_sensitive_records")
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(main, "apply_chapter_cleanup", side_effect=lambda text: text)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_original_is_cleaned_then_formatted_and_source_recorded(self):
        meta = {"book_id": "1234567890", "owner_type": "local", "owner_id": "local_admin"}
        source = "　　我推开门，看见门口站着一个人，手里还握着手机。\n\n　　保留！！\n"
        output, _info = main.process_original_text("1234567890", source, meta, self.cfg)
        self.assertEqual(output, "我推开门，看见门口站着一个人，\n手里还握着手机。\n保留！！")
        baseline = main.layout_version_path(main.LAYOUT_SOURCE_DIR, "1234567890", "original")
        self.assertEqual(baseline.read_text(encoding="utf-8"), "我推开门，看见门口站着一个人，手里还握着手机。\n保留！！")
        self.assertIn("original", meta["smart_layout_records"])

    def test_ai_merge_runs_layout_once_after_combining_content(self):
        original = ["旧开头。", "后续！！", "……"]
        sink = []
        with mock.patch.object(main, "apply_smart_document_text", wraps=main.apply_smart_document_text) as apply:
            output, info = main.merge_changed_block_with_original(
                original, "　　我推开门，看见门口站着一个人，手里还握着手机。\n\n", 1,
                cfg=self.cfg, layout_source_sink=sink,
            )
        self.assertEqual(apply.call_count, 1)
        self.assertEqual(output, "我推开门，看见门口站着一个人，\n手里还握着手机。\n后续！！\n……")
        self.assertEqual(sink[0], "我推开门，看见门口站着一个人，手里还握着手机。\n后续！！\n……")
        self.assertEqual(info["remaining_line_count"], 2)

    def test_original_and_ai_generation_both_apply_orphan_merge(self):
        self.cfg["layout"]["smart"]["prefix_lines"] = 0
        first = "我还站在这里，顾瑶已经捧着香槟，"
        following = "笑出了眼泪。"
        meta = {"book_id": "1234567890", "owner_type": "local", "owner_id": "local_admin"}
        original, _info = main.process_original_text("1234567890", first + "\n" + following, meta, self.cfg)
        self.assertEqual(original, first + following)
        smell = "我能闻到每个人心里最依赖的味道。"
        father = "父亲身上是妹妹最喜欢的水蜜桃味。"
        mother = "母亲身上也是。"
        ai_text, _info = main.merge_changed_block_with_original(
            ["旧开头。", mother], smell + "\n" + father, 1, cfg=self.cfg,
        )
        self.assertEqual(ai_text, smell + father + "\n" + mother)
        self.assertNotIn("\u3000", original + ai_text)

    def test_manual_processing_writes_original_and_all_ai_versions(self):
        self.cfg["layout"]["smart"]["prefix_lines"] = 0
        book_id = "1234567895"
        meta = {"book_id": book_id, "owner_type": "local", "owner_id": "local_admin", "queue_status": "done"}
        main.write_json(main.meta_path(book_id), meta)
        source = "我还站在这里，顾瑶已经捧着香槟，\n笑出了眼泪。"
        paths = [main.original_path(book_id), main.ai_path(book_id, 1), main.ai_path(book_id, 2)]
        for path in paths:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
        with mock.patch.object(main.requests, "get") as fetch, \
             mock.patch.object(main, "chat_completion") as model, \
             mock.patch.object(main, "run_site_submit_helper") as submit:
            first = main.apply_smart_layout_to_task(book_id, "both", self.cfg)
            self.assertTrue(first["ok"])
            self.assertEqual(set(first["changed"]), {"original", "ai1", "ai2"})
            for path in paths:
                self.assertEqual(path.read_text(encoding="utf-8"), source.replace("\n", ""))
            second = main.apply_smart_layout_to_task(book_id, "both", self.cfg)
            self.assertEqual(second["changed"], [])
            fetch.assert_not_called()
            model.assert_not_called()
            submit.assert_not_called()

    def test_manual_job_updates_every_ai_version_and_is_repeatable(self):
        book_id = "1234567890"
        meta = {"book_id": book_id, "owner_type": "local", "owner_id": "local_admin", "queue_status": "done"}
        main.write_json(main.meta_path(book_id), meta)
        source = "　　我推开门，看见门口站着一个人，手里还握着手机。\n\n　　后续！！"
        main.original_path(book_id).write_text(source, encoding="utf-8")
        for index in (1, 2):
            path = main.ai_path(book_id, index)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
        first = main.apply_smart_layout_to_task(book_id, "both", self.cfg)
        self.assertTrue(first["ok"])
        self.assertEqual(set(first["changed"]), {"original", "ai1", "ai2"})
        expected = "我推开门，看见门口站着一个人，\n手里还握着手机。\n后续！！"
        for version, path in [("original", main.original_path(book_id)), ("ai1", main.ai_path(book_id, 1)), ("ai2", main.ai_path(book_id, 2))]:
            self.assertEqual(path.read_text(encoding="utf-8"), expected)
            self.assertEqual(main.layout_version_path(main.LAYOUT_BACKUP_DIR, book_id, version).read_text(encoding="utf-8"), source)
        second = main.apply_smart_layout_to_task(book_id, "both", self.cfg)
        self.assertEqual(second["changed"], [])
        self.assertEqual(main.ai_path(book_id, 1).read_text(encoding="utf-8"), expected)

    def test_active_lease_is_skipped_without_writes(self):
        book_id = "1234567891"
        meta = {"book_id": book_id, "owner_type": "local", "owner_id": "local_admin", "queue_status": "pending", "queue_lease_id": "in-flight"}
        main.write_json(main.meta_path(book_id), meta)
        main.original_path(book_id).write_text("  内容", encoding="utf-8")
        result = main.apply_smart_layout_to_task(book_id, "both", self.cfg)
        self.assertTrue(result["skipped"])
        self.assertEqual(main.original_path(book_id).read_text(encoding="utf-8"), "  内容")

    def test_restore_original_and_ai_uses_matching_backup_and_retains_current(self):
        book_id = "1234567893"
        meta = {"book_id": book_id, "owner_type": "local", "owner_id": "local_admin", "queue_status": "done"}
        main.write_json(main.meta_path(book_id), meta)
        source = "　　我推开门，看见门口站着一个人，手里还握着手机。\n\n　　后续！！"
        paths = [("original", main.original_path(book_id)), ("ai1", main.ai_path(book_id, 1))]
        for _version, path in paths:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
        self.assertTrue(main.apply_smart_layout_to_task(book_id, "both", self.cfg)["ok"])
        meta = main.read_meta(book_id)
        self.assertEqual(main.task_layout_restore_versions(book_id, meta), ["original", "ai1"])
        for version, path in paths:
            formatted = path.read_text(encoding="utf-8")
            main.restore_layout_version(book_id, version)
            self.assertEqual(path.read_text(encoding="utf-8"), source)
            snapshot = main.layout_version_path(main.LAYOUT_BACKUP_DIR, book_id, version).with_name(f"{book_id}.before_restore.txt")
            self.assertEqual(snapshot.read_text(encoding="utf-8"), formatted)
        meta = main.read_meta(book_id)
        self.assertEqual(main.task_layout_restore_versions(book_id, meta), [])
        self.assertEqual(main.task_detail_ai_text(book_id, "ai1", paths[1][1], meta), source)

    def test_old_backup_is_not_used_for_new_generation(self):
        book_id = "1234567894"
        meta = {"book_id": book_id, "owner_type": "local", "owner_id": "local_admin", "queue_status": "done"}
        main.write_json(main.meta_path(book_id), meta)
        path = main.ai_path(book_id, 1)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("　　我推开门，看见门口站着一个人，手里还握着手机。", encoding="utf-8")
        main.apply_smart_layout_to_task(book_id, "ai", self.cfg)
        meta = main.read_meta(book_id)
        new_source = "全新的一份文案，不是上一份文案。"
        new_output = main.apply_smart_document_text(new_source, self.cfg)
        record = main.store_layout_source(book_id, "ai1", new_source, new_output)
        main.write_layout_text_atomic(path, new_output)
        meta["smart_layout_records"]["ai1"] = record
        main.write_meta(book_id, meta)
        self.assertEqual(main.layout_recovery_path(book_id, "ai1", meta), main.layout_version_path(main.LAYOUT_SOURCE_DIR, book_id, "ai1"))
        main.restore_layout_version(book_id, "ai1")
        self.assertEqual(path.read_text(encoding="utf-8"), new_source)

    def test_remote_cancel_survives_progress_checkpoint(self):
        job = {"id": "layout_" + "a" * 32, "owner_type": "local", "owner_id": "local_admin", "status": "running", "processed": 0}
        main.write_layout_job(job)
        main.cancel_layout_job_api(job["id"])
        job["processed"] = 1
        main.write_layout_job(job)
        self.assertTrue(main.require_layout_job(job["id"])["cancel_requested"])
        self.assertTrue(job["cancel_requested"])

    def test_background_job_acceptance_and_retry_are_idempotent(self):
        started, release = threading.Event(), threading.Event()
        book_id = "1234567892"
        meta = {"book_id": book_id, "owner_type": "local", "owner_id": "local_admin", "queue_status": "done"}
        main.write_json(main.meta_path(book_id), meta)

        def work(*_args):
            started.set()
            if not release.wait(5):
                raise RuntimeError("test timed out")
            return {"ok": True, "changed": ["original"]}

        req = main.ApplyRulesRequest(mode="selected", ids=[book_id], scope="both", request_id="stable-test")
        try:
            with (
                mock.patch.object(main, "visible_task_meta_index_records", return_value=[(book_id, meta, 0.0)]),
                mock.patch.object(main, "apply_smart_layout_to_task", side_effect=work) as apply,
                mock.patch.object(main, "require_startup_recovery_ready"),
            ):
                first = main.start_smart_layout_job(req)
                self.assertTrue(started.wait(5))
                retry = main.start_smart_layout_job(req)
                self.assertEqual(first["id"], retry["id"])
                self.assertEqual(apply.call_count, 1)
                release.set()
                deadline = time.monotonic() + 5
                job = {}
                while time.monotonic() < deadline:
                    job = main.require_layout_job(first["id"])
                    if job.get("status") == "done":
                        break
                    time.sleep(0.02)
                self.assertEqual(job.get("status"), "done")
                self.assertEqual(job.get("applied"), 1)
        finally:
            release.set()


if __name__ == "__main__":
    unittest.main()
