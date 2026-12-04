"""Exercise the task preview in a browser against an isolated test server."""
from __future__ import annotations

import json
import mimetypes
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright

import main
import smart_layout


ROOT = Path(__file__).resolve().parent.parent


class TaskLayoutPreviewUiTests(unittest.TestCase):
    def test_preview_runs_only_when_clicked_and_supports_comparison(self):
        preview_requests = []
        writes = []
        slow_started, slow_release = threading.Event(), threading.Event()
        raw_source = "　　我推开门，看见门口站着一个人，手里还握着手机。\n\n" + "\n".join(f"  后续第{i}段。" for i in range(160))
        source = "\n".join(smart_layout.basic_clean_lines(raw_source))

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def send(self, body, content_type="application/json; charset=utf-8", code=200):
                if not isinstance(body, bytes):
                    body = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

            def do_GET(self):
                parsed = urlsplit(self.path)
                path = parsed.path
                if path == "/" or path.startswith("/static/"):
                    file = ROOT / ("static/index.html" if path == "/" else path.lstrip("/"))
                    if not file.is_file():
                        return self.send({}, code=404)
                    return self.send(file.read_bytes(), mimetypes.guess_type(file.name)[0] or "application/octet-stream")
                if path == "/api/auth/me":
                    return self.send({"authenticated": True, "mode": "local", "is_local_admin": False})
                if path == "/api/config":
                    return self.send({
                        "app_config": main.normalize_app_config({}), "platforms": [], "styles": [],
                        "sensitive": {"groups": []}, "web_submit": {}, "knowledge": {},
                        "knowledge_summary": {}, "layout_fonts": smart_layout.available_fonts(),
                        "task_layout_preview_available": True,
                        "parse_modes": [], "column_presets": [], "work_form": {},
                    })
                if path == "/api/tasks":
                    return self.send({"tasks": [{"id": "1234567890", "book_name": "测试书名", "original_status": "done", "queue_status": "done"}]})
                if path == "/api/tasks/1234567890/layout-preview":
                    params = parse_qs(parsed.query)
                    preview_requests.append(params)
                    if params.get("columns") == ["6"]:
                        slow_started.set()
                        slow_release.wait(4)
                    settings = {
                        "columns": int(params.get("columns", ["17"])[0]),
                        "prefix_lines": int(params.get("prefix_lines", ["0"])[0]),
                        "font": params.get("font", ["微软雅黑"])[0],
                        "enabled": params.get("enabled", ["true"])[0] == "true",
                        "pair_fill": params.get("pair_fill", ["true"])[0] == "true",
                    }
                    version = params.get("version", ["original"])[0]
                    content = raw_source if version == "original" else "　　这是一份 AI 文案。"
                    formatted = smart_layout.format_document(content, settings, preview_limit=0)
                    return self.send({
                        "book_id": "1234567890", "display_book_id": "1234567890", "book_name": "测试书名",
                        "version": version, "versions": ["original", "ai1"], "source_recorded": version == "original",
                        "basic": "\n".join(smart_layout.basic_clean_lines(content)), "formatted": formatted["text"],
                        "settings": formatted["settings"], "font_css": formatted["font_css"],
                        "font_used": formatted["font_used"], "font_available": formatted["font_available"],
                        "stats": {key: formatted[key] for key in ("cleaned_lines", "processed_lines", "untouched_lines", "merged", "split", "added_pairs")},
                    })
                return self.send({})

            def do_POST(self):
                writes.append(urlsplit(self.path).path)
                return self.send({"detail": "unexpected write in isolated test"}, code=403)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={"width": 1400, "height": 950})
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
                    page.wait_for_selector('button[data-action="layoutPreview"]', state="attached", timeout=10000)
                    self.assertEqual(preview_requests, [])
                    page.click('button[data-tab="tasks"]')
                    page.click('button[data-action="layoutPreview"]')
                    page.wait_for_function("document.querySelector('#taskLayoutPreviewStatus').textContent.includes('模拟完成')")
                    self.assertEqual(len(preview_requests), 1)
                    self.assertTrue(page.is_visible("#taskLayoutPreviewDialog"))
                    self.assertIn("已匹配当前文案的排版前记录", page.inner_text("#taskLayoutPreviewStats"))
                    self.assertEqual(page.locator("#taskLayoutPreviewBasicReader > div").count(), 150)
                    for kind in ("Basic", "Smart"):
                        paragraph = page.locator(f"#taskLayoutPreview{kind}Reader > div").first
                        metrics = paragraph.evaluate("""(element) => {
                            const range = document.createRange();
                            range.setStart(element.firstChild, 0);
                            range.setEnd(element.firstChild, 1);
                            return {
                                offset: range.getBoundingClientRect().left - element.getBoundingClientRect().left,
                                fontSize: parseFloat(getComputedStyle(element).fontSize),
                                text: element.textContent,
                                selection: (() => {
                                    range.selectNodeContents(element);
                                    const selection = window.getSelection();
                                    selection.removeAllRanges();
                                    selection.addRange(range);
                                    const text = selection.toString();
                                    selection.removeAllRanges();
                                    return text;
                                })(),
                            };
                        }""")
                        self.assertAlmostEqual(metrics["offset"], 2 * metrics["fontSize"], delta=1)
                        self.assertFalse(metrics["text"].startswith((" ", "\t", "\u3000")))
                        self.assertFalse(metrics["selection"].startswith((" ", "\t", "\u3000")))
                    if os.environ.get("TASK_LAYOUT_PREVIEW_SCREENSHOT"):
                        page.screenshot(path=os.environ["TASK_LAYOUT_PREVIEW_SCREENSHOT"])
                    page.click("#taskLayoutPreviewBasicMore")
                    self.assertEqual(page.locator("#taskLayoutPreviewBasicReader > div").count(), 161)
                    self.assertEqual(len(preview_requests), 1)
                    page.click("#taskLayoutPreviewTextBtn")
                    self.assertEqual(page.inner_text("#taskLayoutPreviewBasicText"), source)
                    self.assertNotIn("　　", page.inner_text("#taskLayoutPreviewBasicText"))
                    smart_text = page.inner_text("#taskLayoutPreviewSmartText")
                    self.assertTrue(all(not line.startswith((" ", "\t", "\u3000")) for line in smart_text.splitlines()))
                    page.select_option("#taskLayoutPreviewVersion", "ai1")
                    page.fill("#taskLayoutPreviewColumns", "13")
                    page.locator("#taskLayoutPreviewColumns").dispatch_event("change")
                    self.assertEqual(len(preview_requests), 1)
                    page.click("#runTaskLayoutPreviewBtn")
                    page.wait_for_function("document.querySelector('#taskLayoutPreviewStats').textContent.includes('当前展示：AI1')")
                    self.assertEqual(len(preview_requests), 2)
                    self.assertEqual(preview_requests[1]["version"], ["ai1"])
                    self.assertEqual(preview_requests[1]["columns"], ["13"])
                    self.assertIn("没有可核验的排版前记录", page.inner_text("#taskLayoutPreviewStats"))
                    page.click("#closeTaskLayoutPreviewBtn")
                    self.assertFalse(page.is_visible("#taskLayoutPreviewDialog"))
                    self.assertEqual(page.locator("#taskLayoutPreviewBasicReader > div").count(), 0)
                    page.click('button[data-action="layoutPreview"]')
                    page.wait_for_function("document.querySelector('#taskLayoutPreviewStatus').textContent.includes('模拟完成')")
                    page.fill("#taskLayoutPreviewColumns", "6")
                    page.click("#runTaskLayoutPreviewBtn")
                    self.assertTrue(slow_started.wait(3))
                    page.click("#closeTaskLayoutPreviewBtn")
                    page.click('button[data-action="layoutPreview"]')
                    page.wait_for_function("document.querySelector('#taskLayoutPreviewStats').textContent.includes('当前展示：原文')")
                    slow_release.set()
                    page.wait_for_timeout(150)
                    self.assertTrue(page.is_visible("#taskLayoutPreviewDialog"))
                    self.assertIn("当前展示：原文", page.inner_text("#taskLayoutPreviewStats"))
                    page.set_viewport_size({"width": 390, "height": 844})
                    panes = page.locator(".task-layout-preview-pane")
                    first, second = panes.nth(0).bounding_box(), panes.nth(1).bounding_box()
                    self.assertAlmostEqual(first["x"], second["x"], delta=1)
                    self.assertGreater(second["y"], first["y"])
                    page.keyboard.press("Escape")
                    self.assertFalse(page.is_visible("#taskLayoutPreviewDialog"))
                    self.assertEqual(writes, [])
                    self.assertEqual(errors, [])
                finally:
                    browser.close()
        finally:
            slow_release.set()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
