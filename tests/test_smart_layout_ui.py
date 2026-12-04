"""Browser smoke test using an isolated in-memory API and synthetic content."""
from __future__ import annotations

import json
import mimetypes
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import main
import smart_layout
from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parent.parent


class SmartLayoutUiTests(unittest.TestCase):
    def test_draft_preview_is_read_only_and_uses_new_engine(self):
        posts: list[str] = []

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
                self.wfile.write(body)

            def do_GET(self):
                path = urlsplit(self.path).path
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
                        "parse_modes": [], "column_presets": [], "work_form": {},
                    })
                if path == "/api/tasks":
                    return self.send({"tasks": []})
                return self.send({})

            def do_POST(self):
                path = urlsplit(self.path).path
                posts.append(path)
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if path == "/api/rules/preview":
                    result = smart_layout.format_document(payload.get("text"), payload.get("layout"))
                    return self.send({"processed": result.pop("text"), "layout": result})
                return self.send({"detail": "unexpected write in isolated test"}, code=403)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
                    errors: list[str] = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
                    page.wait_for_selector("#ruleManager > *", state="attached", timeout=10000)
                    page.click('button[data-tab="rules"]')
                    page.select_option("#ruleTypeSelect", "layout_rules")
                    page.select_option("#layoutSmartRange", "prefix")
                    page.fill("#layoutSmartLines", "1")
                    source = "　　我推开门，看见门口站着一个人，手里还握着手机。\n\n　　后续！！"
                    page.fill("#rulePreviewInput", source)
                    page.click("#previewRuleBtn")
                    page.wait_for_function("document.querySelector('#rulePreviewOutput').value.includes('手里还握着手机')")
                    self.assertEqual(page.input_value("#rulePreviewOutput"), "我推开门，看见门口站着一个人，\n手里还握着手机。\n后续！！")
                    self.assertTrue(page.is_visible("#layoutPreviewPanel"))
                    self.assertGreater(page.locator("#layoutPreviewVisual > div").count(), 0)
                    self.assertEqual(posts, ["/api/rules/preview"])
                    self.assertEqual(errors, [])
                    self.assertEqual(page.locator('#ruleTypeSelect option[value="symbol_rules"]').count(), 0)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
