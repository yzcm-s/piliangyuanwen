from __future__ import annotations

import asyncio
import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException
from fastapi.testclient import TestClient

import main
import smart_layout


class TaskLayoutPreviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        paths = {
            "DATA_DIR": self.root / "data",
            "META_DIR": self.root / "data/meta",
            "ORIGINAL_DIR": self.root / "data/original",
            "AI_DIR": self.root / "data/ai",
            "LAYOUT_SOURCE_DIR": self.root / "data/layout_sources",
            "LAYOUT_BACKUP_DIR": self.root / "data/layout_backups",
            "ATOMIC_WRITE_TMP_DIR": self.root / "data/atomic",
            "CONFIG_APP": self.root / "config/app.json",
            "CONFIG_USERS_DIR": self.root / "config/users",
        }
        for name, path in paths.items():
            (path.parent if name == "CONFIG_APP" else path).mkdir(parents=True, exist_ok=True)
            patcher = mock.patch.object(main, name, path)
            patcher.start()
            self.addCleanup(patcher.stop)
        main.CONFIG_APP.write_text(json.dumps({"layout": {"smart": {"columns": 17, "prefix_lines": 1, "font": "微软雅黑"}}}, ensure_ascii=False), encoding="utf-8")
        self.client = TestClient(main.app, base_url="http://127.0.0.1:8121")
        self.addCleanup(self.client.close)

    def files_digest(self):
        return {
            str(path.relative_to(self.root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in self.root.rglob("*") if path.is_file()
        }

    def create_original(self, book_id="1234567890", *, owner_type="local", owner_id="local_admin", with_source=True):
        source = "我推开门，看见门口站着一个人，手里还握着手机。\n后续！！"
        output = smart_layout.format_document(source, {"columns": 17, "prefix_lines": 1}, preview_limit=0)["text"]
        main.write_layout_text_atomic(main.original_path(book_id), output)
        meta = {"book_id": book_id, "book_name": "测试书名", "owner_type": owner_type, "owner_id": owner_id}
        if with_source:
            meta["smart_layout_records"] = {"original": main.store_layout_source(book_id, "original", source, output)}
        main.write_json(main.meta_path(book_id), meta)
        return source, output, meta

    def test_api_uses_saved_source_and_draft_without_writing_any_file(self):
        source, output, _meta = self.create_original()
        before = self.files_digest()
        response = self.client.get("/api/tasks/1234567890/layout-preview")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertTrue(data["source_recorded"])
        self.assertEqual(data["basic"], source)
        self.assertEqual(data["formatted"], output)
        self.assertEqual(data["settings"]["prefix_lines"], 1)
        self.assertEqual(data["versions"], ["original"])
        changed = self.client.get("/api/tasks/1234567890/layout-preview?columns=13&prefix_lines=1&enabled=true")
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()["settings"]["columns"], 13)
        self.assertEqual(self.files_digest(), before)

    def test_old_or_unverified_source_is_explicitly_marked_as_current(self):
        _source, output, _meta = self.create_original(with_source=False)
        response = self.client.get("/api/tasks/1234567890/layout-preview")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["source_recorded"])
        self.assertEqual(response.json()["basic"], output)
        source, _output, meta = self.create_original()
        path = main.layout_version_path(main.LAYOUT_SOURCE_DIR, "1234567890", "original")
        path.write_text(source + "发生变化", encoding="utf-8")
        response = self.client.get("/api/tasks/1234567890/layout-preview")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["source_recorded"])
        self.assertEqual(main.read_meta("1234567890"), meta)

    def test_preview_shows_actual_orphan_merge_without_writing_files(self):
        book_id = "1234567899"
        source = "我还站在这里，顾瑶已经捧着香槟，\n笑出了眼泪。"
        main.write_layout_text_atomic(main.original_path(book_id), source)
        main.write_json(main.meta_path(book_id), {"book_id": book_id, "owner_type": "local", "owner_id": "local_admin"})
        before = self.files_digest()
        response = self.client.get(f"/api/tasks/{book_id}/layout-preview?columns=17&prefix_lines=0")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["basic"], source)
        self.assertEqual(data["formatted"], source.replace("\n", ""))
        self.assertEqual(data["stats"]["merged"], 1)
        self.assertEqual(data["stats"]["unresolved_orphans"], 0)
        self.assertEqual(self.files_digest(), before)

    def test_ai_versions_follow_existing_validation_guard(self):
        _source, _output, meta = self.create_original()
        path = main.ai_path("1234567890", 1)
        main.write_layout_text_atomic(path, "这是有效的 AI 文案。")
        meta["ai_output_validation"] = {"ai1": main.ai_output_file_record(path, status="valid")}
        main.write_json(main.meta_path("1234567890"), meta)
        response = self.client.get("/api/tasks/1234567890/layout-preview?version=ai1")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["versions"], ["original", "ai1"])
        self.assertEqual(response.json()["basic"], "这是有效的 AI 文案。")
        main.write_layout_text_atomic(path, "这份文案已被替换。")
        response = self.client.get("/api/tasks/1234567890/layout-preview?version=ai1")
        self.assertEqual(response.status_code, 409)

    def test_when_original_is_missing_the_first_existing_ai_is_previewed(self):
        book_id = "1234567891"
        path = main.ai_path(book_id, 2)
        main.write_layout_text_atomic(path, "只有这一份 AI 文案。")
        meta = {
            "book_id": book_id, "owner_type": "local", "owner_id": "local_admin",
            "ai_output_validation": {"ai2": main.ai_output_file_record(path, status="valid")},
        }
        main.write_json(main.meta_path(book_id), meta)
        response = self.client.get(f"/api/tasks/{book_id}/layout-preview")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["version"], "ai2")
        self.assertEqual(response.json()["basic"], "只有这一份 AI 文案。")

    def test_portal_access_is_isolated_and_does_not_create_user_config(self):
        book_id = "u_usera_1234567890"
        self.create_original(book_id, owner_type="user", owner_id="usera")
        client = TestClient(main.app, base_url="http://127.0.0.1:8122")
        self.addCleanup(client.close)
        client.cookies.set(main.ACCESS_SESSION_COOKIE, "test-session")
        before = self.files_digest()
        with mock.patch.object(main, "resolve_session_user", return_value={"user_id": "userb", "username": "B"}):
            response = client.get(f"/api/tasks/{book_id}/layout-preview")
            self.assertEqual(response.status_code, 403, response.text)
        with mock.patch.object(main, "resolve_session_user", return_value={"user_id": "usera", "username": "A"}):
            response = client.get(f"/api/tasks/{book_id}/layout-preview")
            self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.files_digest(), before)
        self.assertFalse(main.user_app_config_path("usera").exists())

    def test_limit_returns_busy_without_running_another_preview(self):
        self.assertTrue(main.LAYOUT_PREVIEW_SLOTS.acquire(blocking=False))
        self.assertTrue(main.LAYOUT_PREVIEW_SLOTS.acquire(blocking=False))
        try:
            response = self.client.get("/api/tasks/1234567890/layout-preview")
            self.assertEqual(response.status_code, 429)
        finally:
            main.LAYOUT_PREVIEW_SLOTS.release()
            main.LAYOUT_PREVIEW_SLOTS.release()

    def test_large_preview_is_rejected_without_changing_the_document(self):
        self.create_original(with_source=False)
        path = main.original_path("1234567890")
        path.write_bytes(b"x" * (main.LAYOUT_PREVIEW_MAX_BYTES + 1))
        before = self.files_digest()
        response = self.client.get("/api/tasks/1234567890/layout-preview")
        self.assertEqual(response.status_code, 413)
        self.assertEqual(self.files_digest(), before)

    def test_engine_checks_for_cancellation_during_a_long_paragraph(self):
        checks = 0

        def cancelled():
            nonlocal checks
            checks += 1
            return checks >= 8

        with self.assertRaises(smart_layout.LayoutCancelled):
            smart_layout.format_document("这一段测试内容，" * 12000, {"columns": 17}, preview_limit=0, cancel_check=cancelled)
        self.assertGreaterEqual(checks, 8)

    def test_disconnected_request_cooperatively_cancels_worker(self):
        stopped = threading.Event()

        class DisconnectedRequest:
            async def is_disconnected(self):
                return True

        def long_preview(_book_id, _version, _overrides, event):
            if event.wait(3):
                stopped.set()
                raise smart_layout.LayoutCancelled()
            raise RuntimeError("cancellation was not signalled")

        with mock.patch.object(main, "task_layout_preview", side_effect=long_preview):
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(main.task_layout_preview_api("1234567890", DisconnectedRequest()))
        self.assertEqual(caught.exception.status_code, 499)
        self.assertTrue(stopped.wait(2))
        self.assertTrue(main.LAYOUT_PREVIEW_SLOTS.acquire(blocking=False))
        main.LAYOUT_PREVIEW_SLOTS.release()


if __name__ == "__main__":
    unittest.main()
