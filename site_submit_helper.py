from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from urllib.parse import urlencode, urljoin, urlparse

try:
    from playwright.sync_api import sync_playwright
except ModuleNotFoundError:
    print("缺少 Playwright 依赖，正在由主程序自动安装；如果仍失败，请执行：python -m pip install -U playwright", flush=True)
    raise


def log(message):
    print(str(message), flush=True)


GENDER_VALUE_TO_NAME = {"1": "男", "2": "女"}
STYLE_VALUE_TO_NAME = {
    "101": "古风虐文",
    "102": "古风甜文",
    "103": "古风通用",
    "201": "年代虐文",
    "202": "年代甜文",
    "203": "年代通用",
    "301": "现代虐文",
    "302": "现代甜文",
    "303": "现代悬疑",
    "304": "现代通用",
    "305": "男频都市",
    "306": "现代女主",
    "307": "玄幻",
    "308": "历史",
    "310": "家庭奇葩",
    "311": "家庭伤感",
    "312": "职场打脸",
    "309": "爆款BGM",
}
MIN_UPLOAD_TXT_SIZE = 3 * 1024
UPLOAD_CONFIRM_TIMEOUT_MS = 45000
UPLOAD_REQUEST_PATH = "/api/zbooklist_upload.php"
CURRENT_ATTEMPT_JOURNAL_PATH = ""
CURRENT_DEBUG_DIR = ""
LAST_DEBUG_ARTIFACTS = {}
UPLOAD_SUCCESS_WORDS = (
    "上传成功",
    "提交成功",
    "添加成功",
    "保存成功",
    "导入成功",
    "上传完成",
    "操作成功",
    "success",
    "uploaded",
)
UPLOAD_FAILURE_WORDS = (
    "上传失败",
    "提交失败",
    "添加失败",
    "保存失败",
    "导入失败",
    "失败",
    "错误",
    "异常",
    "禁止",
    "无效",
    "未登录",
    "登录失效",
    "文件小于",
    "请选择",
    "必填",
    "不能为空",
    "请填写",
    "failed",
    "error",
    "invalid",
    "denied",
)


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())


def _read_json_file(path, default=None):
    try:
        if not path or not os.path.isfile(path):
            return {} if default is None else default
        with open(path, "r", encoding="utf-8-sig") as fh:
            value = json.load(fh)
        return value
    except Exception:
        return {} if default is None else default


def _write_json_atomic(path, value):
    if not path:
        return
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            json.dump(value, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temp_path, path)
    finally:
        try:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        except Exception:
            pass


def _update_attempt_journal(state="", **fields):
    path = CURRENT_ATTEMPT_JOURNAL_PATH
    if not path:
        return {}
    value = _read_json_file(path, {})
    if not isinstance(value, dict):
        value = {}
    if state:
        value["state"] = state
        value[state + "_at"] = _now_iso()
    value.update(fields)
    value["updated_at"] = _now_iso()
    _write_json_atomic(path, value)
    return value


def _canonical_text(value):
    text = str(value or "")
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _canonical_file_sha256(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            text = fh.read()
    except Exception:
        return ""
    canonical = _canonical_text(text)
    if not canonical.strip():
        return ""
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _canonical_value_sha256(value):
    canonical = _canonical_text(value)
    if not canonical.strip():
        return ""
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _is_upload_request(value):
    try:
        path = urlparse(str(value or "")).path.rstrip("/").lower()
    except Exception:
        return False
    return path.endswith(UPLOAD_REQUEST_PATH)


def _response_file_name(value):
    if isinstance(value, dict):
        value = value.get("name") or value.get("file") or value.get("filename") or ""
    text = os.path.basename(str(value or "").strip())
    # The current site decorates result names as
    # ``123.txt (书籍id: 123)``.  Strip only that display suffix so partial
    # multi-file responses still map to the exact staged file.
    match = re.match(r"^(.+?\.txt)(?:\s*[（(].*)?$", text, flags=re.IGNORECASE)
    return (match.group(1) if match else text).strip().lower()


def _upload_response_file_results(payload):
    if not isinstance(payload, dict):
        return []
    result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
    rows = []
    for section_name, status, confirmed in (
        ("success", "submitted", True),
        ("overwrite", "submitted", True),
        ("failed", "failed", False),
    ):
        section = result.get(section_name)
        if isinstance(section, dict):
            values = section.get("files") or []
        elif isinstance(section, list):
            values = section
        else:
            values = []
        for value in values:
            reason = ""
            if isinstance(value, dict):
                reason = str(value.get("reason") or value.get("message") or "").strip()
            rows.append(
                {
                    "remote_name": _response_file_name(value),
                    "status": status,
                    "confirmed": confirmed,
                    "receipt": section_name,
                    "error": reason,
                }
            )
    return rows


def _classify_site_upload_count_text(text):
    lowered = str(text or "").lower()
    if not lowered.strip():
        return ""
    success_true = re.search(r"\bsuccess\s*(?:[:=]|\s)\s*(true|1|yes|ok)\b", lowered) is not None
    success_false = re.search(r"\bsuccess\s*(?:[:=]|\s)\s*(false|0|no)\b", lowered) is not None
    success_counts = [int(item) for item in re.findall(r"\bsuccess\s+count\s+(\d+)\b", lowered)]
    failed_counts = [int(item) for item in re.findall(r"\bfailed\s+count\s+(\d+)\b", lowered)]
    if failed_counts and any(count > 0 for count in failed_counts):
        return "failed"
    if success_false and not success_true and not any(count > 0 for count in success_counts):
        return "failed"
    if (success_true or any(count > 0 for count in success_counts)) and (
        not failed_counts or all(count == 0 for count in failed_counts)
    ):
        return "success"
    return ""


def _extract_upload_counts(text):
    lowered = str(text or "").lower()

    def maximum(patterns):
        values = []
        for pattern in patterns:
            values.extend(int(item) for item in re.findall(pattern, lowered))
        return max(values) if values else None

    return {
        "requested_count": maximum(
            (
                r"\brequested_count\s*[:=]\s*(\d+)\b",
                r"\bfile_count\s*[:=]\s*(\d+)\b",
                r"\bfiles_count\s*[:=]\s*(\d+)\b",
            )
        ),
        "success_count": maximum((r"\bsuccess_count\s*[:=]\s*(\d+)\b", r"\bsuccess\s+count\s+(\d+)\b")),
        "failed_count": maximum((r"\bfailed_count\s*[:=]\s*(\d+)\b", r"\bfailed\s+count\s+(\d+)\b")),
    }


def select_by_text(page, selector, text):
    text = str(text or "").strip()
    if not text:
        return False
    try:
        loc = page.locator(selector)
        count = min(loc.count(), 30)
        for i in range(count):
            item = loc.nth(i)
            for kwargs in ({"label": text}, {"value": text}):
                try:
                    item.select_option(**kwargs)
                    return True
                except Exception:
                    pass
    except Exception:
        pass
    return False


def select_one(page, selector, label=None, value=None):
    loc = page.locator(selector).first
    if value not in (None, ""):
        try:
            loc.select_option(value=str(value))
            return True
        except Exception:
            pass
    if label not in (None, ""):
        try:
            loc.select_option(label=str(label))
            return True
        except Exception:
            pass
        try:
            loc.select_option(value=str(label))
            return True
        except Exception:
            pass
    return False


def _merge_style_catalog(primary=None, fallback_profiles=None):
    catalog = []
    seen_names = set()
    seen_values = set()

    def add_entry(name_value, style_value):
        name_text = str(name_value or "").strip()
        value_text = str(style_value or "").strip()
        if not name_text or not value_text:
            return
        if name_text in seen_names or value_text in seen_values:
            return
        seen_names.add(name_text)
        seen_values.add(value_text)
        catalog.append({"name": name_text, "value": value_text})

    for item in list(primary or []):
        if not isinstance(item, dict):
            continue
        add_entry(item.get("name") or item.get("style"), item.get("value") or item.get("style_value"))

    for item in list(fallback_profiles or []):
        if not isinstance(item, dict):
            continue
        add_entry(item.get("style"), item.get("style_value"))

    return catalog


def _json_values(value, limit=120):
    values = []

    def walk(item):
        if len(values) >= limit:
            return
        if isinstance(item, dict):
            for key, sub_value in item.items():
                values.append(str(key))
                walk(sub_value)
        elif isinstance(item, list):
            for sub_value in item:
                walk(sub_value)
        elif item is not None:
            values.append(str(item))

    walk(value)
    return values[:limit]


def _classify_upload_feedback(value):
    explicit_success = False
    explicit_failure = False
    text_parts = []
    if isinstance(value, dict):
        for key in ("success", "ok"):
            if key in value:
                if value.get(key) is True:
                    explicit_success = True
                if value.get(key) is False:
                    explicit_failure = True
        for key in ("code", "status", "state", "errno"):
            raw = str(value.get(key, "")).strip().lower()
            if raw in {"0", "200", "ok", "success", "done", "true"}:
                explicit_success = True
            elif raw and raw not in {"", "1"}:
                if raw in {"fail", "failed", "error", "false", "-1", "401", "403", "500"}:
                    explicit_failure = True
        text_parts.extend(_json_values(value))
    elif isinstance(value, list):
        text_parts.extend(_json_values(value))
    else:
        text_parts.append(str(value or ""))
    text = " ".join(part.strip() for part in text_parts if part and part.strip())
    lowered = text.lower()
    count_status = _classify_site_upload_count_text(text)
    counts = _extract_upload_counts(text)
    result = {"status": "", "message": text[:800], **counts}
    if count_status:
        result["status"] = count_status
        return result
    if explicit_failure or any(word.lower() in lowered for word in UPLOAD_FAILURE_WORDS):
        result["status"] = "failed"
        return result
    if explicit_success or any(word.lower() in lowered for word in UPLOAD_SUCCESS_WORDS):
        result["status"] = "success"
        return result
    return result


def _upload_failure_kind(value):
    text = " ".join(_json_values(value)) if isinstance(value, (dict, list)) else str(value or "")
    lowered = text.lower()
    if "site_open_failed" in lowered or "site_navigation_failed" in lowered:
        return "site_connection_failed"
    if "site_contract_changed" in lowered:
        return "site_contract_changed"
    if "auth_expired" in lowered or "登录状态已失效" in text:
        return "auth_expired"
    if "organization_catalog_unavailable" in lowered:
        return "organization_catalog_unavailable"
    if "organization_not_ready" in lowered:
        return "organization_not_ready"
    organization_markers = (
        "请选择组织归属",
        "组织不存在或已停用",
        "组织归属与上传配置不一致",
        "上传配置缺少组织归属",
        "已不在当前组织目录中",
        "当前状态为",
        "organization not found",
        "organization is disabled",
        "invalid organization",
    )
    if any(marker.lower() in lowered for marker in organization_markers):
        return "waiting_config"
    return "failed"


def _parse_maybe_json(text):
    raw = str(text or "").strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        pass
    match = None
    if "{" in raw and "}" in raw:
        import re

        match = re.search(r"\{.*\}", raw, flags=re.S)
    if match:
        try:
            return json.loads(match.group(0))
        except Exception:
            pass
    return None


def _read_upload_page_feedback(page):
    selectors = [
        ".layui-layer-content",
        ".layui-layer-dialog",
        ".layui-layer-msg",
        ".toast",
        ".message",
        ".alert",
        ".el-message",
        ".ant-message",
        "#uploadStatus",
        "#uploadProgress",
        "#result",
        "#compactResult",
        ".upload-result",
        ".compact-result",
        ".compact-section",
    ]
    try:
        return page.evaluate(
            """(selectors) => {
                const visibleText = (element) => {
                    if (!element) return '';
                    const style = window.getComputedStyle(element);
                    const rect = element.getBoundingClientRect();
                    if (style.display === 'none' || style.visibility === 'hidden' || rect.width <= 0 || rect.height <= 0) return '';
                    return String(element.innerText || element.textContent || '').trim();
                };
                const result = [];
                for (const selector of selectors) {
                    for (const element of Array.from(document.querySelectorAll(selector)).slice(0, 20)) {
                        const text = visibleText(element);
                        if (text) result.push(text.slice(0, 600));
                    }
                }
                return result;
            }""",
            selectors,
        )
    except Exception:
        return []


def _confirmation_with_counts(source, status, message, **extra):
    result = {
        "success": status == "success",
        "confirmed": status == "success",
        "source": source,
        "message": message or "",
    }
    result.update({key: extra.get(key) for key in ("requested_count", "success_count", "failed_count")})
    for key in ("item_results", "response_payload", "url", "http_status", "request_sent", "response_received"):
        if key in extra:
            result[key] = extra.get(key)
    return result


def _wait_upload_confirmation(
    page,
    network_findings,
    dialog_messages,
    network_state=None,
    timeout_ms=UPLOAD_CONFIRM_TIMEOUT_MS,
):
    network_state = network_state if isinstance(network_state, dict) else {}
    deadline = time.monotonic() + max(5, timeout_ms / 1000)
    last_message = ""
    while time.monotonic() < deadline:
        for item in list(network_findings):
            status = item.get("status")
            if status in {"success", "failed"}:
                return _confirmation_with_counts(
                    item.get("source", "network"),
                    status,
                    item.get("message", ""),
                    requested_count=item.get("requested_count"),
                    success_count=item.get("success_count"),
                    failed_count=item.get("failed_count"),
                    item_results=item.get("item_results") or [],
                    response_payload=item.get("response_payload"),
                    request_sent=bool(network_state.get("request_sent")),
                    response_received=bool(network_state.get("response_received")),
                    url=item.get("url", ""),
                    http_status=item.get("http_status", ""),
                )
        for message in list(dialog_messages):
            verdict = _classify_upload_feedback(message)
            if verdict.get("message"):
                last_message = verdict["message"]
            if verdict.get("status") in {"success", "failed"}:
                if verdict["status"] == "success" and not network_state.get("request_sent"):
                    continue
                return _confirmation_with_counts(
                    "dialog",
                    verdict["status"],
                    verdict.get("message", ""),
                    requested_count=verdict.get("requested_count"),
                    success_count=verdict.get("success_count"),
                    failed_count=verdict.get("failed_count"),
                    request_sent=bool(network_state.get("request_sent")),
                    response_received=bool(network_state.get("response_received")),
                )
        for message in _read_upload_page_feedback(page):
            verdict = _classify_upload_feedback(message)
            if verdict.get("message"):
                last_message = verdict["message"]
            if verdict.get("status") in {"success", "failed"}:
                if verdict["status"] == "success" and not network_state.get("request_sent"):
                    continue
                return _confirmation_with_counts(
                    "page",
                    verdict["status"],
                    verdict.get("message", ""),
                    requested_count=verdict.get("requested_count"),
                    success_count=verdict.get("success_count"),
                    failed_count=verdict.get("failed_count"),
                    request_sent=bool(network_state.get("request_sent")),
                    response_received=bool(network_state.get("response_received")),
                )
        page.wait_for_timeout(500)
    return {
        "success": False,
        "confirmed": False,
        "source": "timeout",
        "message": last_message
        or (
            "页面校验未放行，目标上传请求没有发出。"
            if not network_state.get("request_sent")
            else "上传请求已经发出，但没有取得网站明确响应。"
        ),
        "request_sent": bool(network_state.get("request_sent")),
        "response_received": bool(network_state.get("response_received")),
    }


def _read_style_catalog_from_page(page):
    try:
        rows = page.evaluate(
            """() => {
                const select = document.getElementById('style');
                if (!select) return [];
                return Array.from(select.options).map(option => ({
                    name: String(option.textContent || option.label || '').trim(),
                    value: String(option.value || '').trim(),
                }));
            }"""
        )
    except Exception:
        return []
    return _merge_style_catalog(rows, [])


def _custom_page_url(base_url):
    text = str(base_url or "").strip()
    if not text:
        return text
    parsed = urlparse(text)
    path = parsed.path or "/"
    if path.endswith("booklist.php"):
        path = path[: -len("booklist.php")] + "zidingyi.php"
    elif not path.endswith("zidingyi.php"):
        path = path.rstrip("/") + "/zidingyi.php"
    return parsed._replace(path=path, query="", fragment="").geturl()


def _https_fallback_url(value):
    """Return the same HTTP(S) URL over HTTPS, without ever downgrading HTTPS."""
    text = str(value or "").strip()
    parsed = urlparse(text)
    if parsed.scheme.lower() != "http" or not parsed.netloc:
        return ""
    return parsed._replace(scheme="https").geturl()


def _site_base_after_navigation(page, requested_url):
    """Keep the configured path while adopting a same-host HTTP->HTTPS redirect."""
    requested = urlparse(str(requested_url or "").strip())
    current = urlparse(str(getattr(page, "url", "") or "").strip())
    if (
        requested.netloc
        and current.netloc
        and requested.netloc.lower() == current.netloc.lower()
        and current.scheme.lower() in {"http", "https"}
    ):
        return requested._replace(scheme=current.scheme).geturl()
    return str(requested_url or "").strip()


def _uses_https_fallback(configured_url, active_url):
    configured = urlparse(str(configured_url or "").strip())
    active = urlparse(str(active_url or "").strip())
    return bool(
        configured.scheme.lower() == "http"
        and active.scheme.lower() == "https"
        and configured.netloc
        and configured.netloc.lower() == active.netloc.lower()
    )


def _open_site_with_https_fallback(page, target_url, *, purpose="打开网站", timeout=45000):
    """Open a site page and safely retry the navigation over HTTPS if HTTP fails.

    This function is deliberately limited to page navigation before any upload
    request is sent.  It never changes an HTTPS configuration back to HTTP and
    therefore cannot create a duplicate submission after an upload attempt.
    """
    primary_url = str(target_url or "").strip()
    if not primary_url:
        raise RuntimeError("site_open_failed: 网站地址为空")
    fallback_url = _https_fallback_url(primary_url)

    def navigate(url):
        response = page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        try:
            status_code = int(getattr(response, "status", 0) or 0)
        except Exception:
            status_code = 0
        if status_code >= 400:
            raise RuntimeError(f"HTTP {status_code}")
        page_url = str(getattr(page, "url", "") or "").strip()
        scheme = urlparse(page_url).scheme.lower()
        if scheme and scheme not in {"http", "https"}:
            raise RuntimeError("页面没有打开到 HTTP(S) 地址：" + page_url)
        return _site_base_after_navigation(page, url)

    try:
        active_url = navigate(primary_url)
        if _uses_https_fallback(primary_url, active_url):
            log(f"{purpose}：HTTP 已自动跳转 HTTPS：{active_url}")
        return active_url
    except Exception as primary_error:
        if not fallback_url:
            raise RuntimeError(f"site_open_failed: {purpose}失败：{primary_error}") from primary_error
        log(f"{purpose}：HTTP 地址不可用，切换 HTTPS 保底地址：{fallback_url}")
        try:
            active_url = navigate(fallback_url)
        except Exception as fallback_error:
            raise RuntimeError(
                f"site_open_failed: {purpose}失败；HTTP={primary_error}；HTTPS={fallback_error}"
            ) from fallback_error
        log(f"{purpose}：HTTPS 保底地址已打开：{active_url}")
        return active_url


def _open_style_catalog_panel(page, base_url):
    target_url = _custom_page_url(base_url)
    if target_url:
        target_url = _open_site_with_https_fallback(page, target_url, purpose="打开风格页面")
        page.wait_for_timeout(500)
    ready = bool(
        page.locator("#filterForm").count()
        and page.locator("#uploadForm").count()
        and page.locator("#style").count()
    )
    # Some HTTP intercept/proxy pages respond with HTTP 200 but are not the
    # actual website.  A missing page contract is therefore also a safe
    # pre-request reason to try the same page over HTTPS once.
    fallback_url = _https_fallback_url(target_url)
    if not ready and fallback_url:
        log(f"打开风格页面：HTTP 页面未加载到网站契约，切换 HTTPS 保底地址：{fallback_url}")
        _open_site_with_https_fallback(page, fallback_url, purpose="打开风格页面")
        page.wait_for_timeout(500)
        ready = bool(
            page.locator("#filterForm").count()
            and page.locator("#uploadForm").count()
            and page.locator("#style").count()
        )
    return ready


def _site_contract_state(page):
    try:
        return page.evaluate(
            """() => ({
                url: String(location.href || ''),
                title: String(document.title || ''),
                login_visible: !!document.querySelector("input[type='password']"),
                filter_form: !!document.querySelector('#filterForm'),
                upload_form: !!document.querySelector('#uploadForm'),
                bookid_input: !!document.querySelector("textarea[name='bookid']"),
                search_button: !!document.querySelector(".filter-actions button[onclick='loadBookList(1)']"),
                add_button: !!document.querySelector(".floating-add-btn[onclick='openUploadPanel()']"),
                upload_panel: !!document.querySelector('#uploadPanel'),
                file_input: !!document.querySelector('#fileInput'),
                submit_button: !!document.querySelector('#submitBtn'),
            })"""
        )
    except Exception:
        return {}


def _open_custom_upload_page(page, base_url, task_id="", open_panel=True):
    target_url = _custom_page_url(base_url)
    last_state = {}
    for attempt in range(2):
        target_url = _open_site_with_https_fallback(
            page,
            target_url,
            purpose="打开自定义文案页面",
        )
        page.wait_for_timeout(700 if attempt == 0 else 1200)
        last_state = _site_contract_state(page)
        if last_state.get("login_visible"):
            raise RuntimeError("auth_expired: 网站登录状态已失效")
        required = (
            ("filter_form", "upload_form", "bookid_input", "search_button", "add_button", "upload_panel", "file_input", "submit_button")
            if open_panel
            else ("filter_form", "bookid_input", "search_button")
        )
        if all(last_state.get(key) for key in required):
            break
        if attempt == 0:
            fallback_url = _https_fallback_url(target_url)
            if fallback_url:
                # HTTP can return an interception/error page with a 200
                # status.  Missing the verified upload-page contract still
                # means it is unsafe to continue, so retry the exact page
                # over HTTPS before treating the site as structurally changed.
                log(f"自定义文案页面未加载到网站契约，切换 HTTPS 保底地址：{fallback_url}")
                target_url = fallback_url
            else:
                # Re-open through the same failover path instead of a raw
                # reload, so transient navigation failures stay protected.
                target_url = _open_site_with_https_fallback(
                    page,
                    target_url,
                    purpose="重新打开自定义文案页面",
                )
    else:
        raise RuntimeError(
            "site_contract_changed: 自定义文案页面结构与已验证契约不一致："
            + json.dumps(last_state, ensure_ascii=False)
        )

    if task_id:
        bookid_input = page.locator("textarea[name='bookid']")
        if bookid_input.count() != 1:
            raise RuntimeError("site_contract_changed: 书籍ID筛选框数量异常")
        bookid_input.fill(str(task_id))
        search_button = page.locator(".filter-actions button[onclick=\"loadBookList(1)\"]")
        if search_button.count() != 1:
            raise RuntimeError("site_contract_changed: 书籍搜索按钮数量异常")
        search_button.click(timeout=5000)
        page.wait_for_timeout(500)

    if open_panel:
        add_button = page.locator(".floating-add-btn[onclick=\"openUploadPanel()\"]")
        if add_button.count() != 1:
            raise RuntimeError("site_contract_changed: 添加文案按钮数量异常")
        add_button.click(timeout=5000)
        page.wait_for_selector("#uploadPanel.show", state="visible", timeout=10000)
        if page.locator("#uploadPanel.show #fileInput").count() != 1:
            raise RuntimeError("site_contract_changed: 上传面板已打开但没有唯一的文件输入框")
    return _site_contract_state(page)


def _site_request_url(base_url, page_url, relative_path):
    reference_url = str(page_url or "").strip() or str(base_url or "").strip()
    relative_text = str(relative_path or "").strip()
    if not reference_url:
        return relative_text
    return urljoin(reference_url, relative_text)


def _load_json_with_context_request(page, url, referer=""):
    request = getattr(getattr(page, "context", None), "request", None)
    if request is None:
        raise RuntimeError("浏览器上下文请求通道不可用")
    headers = {
        "accept": "application/json, text/javascript, */*; q=0.01",
        "x-requested-with": "XMLHttpRequest",
    }
    referer_text = str(referer or "").strip()
    if referer_text:
        headers["referer"] = referer_text
    response = request.get(url, headers=headers, timeout=45000)
    if not bool(getattr(response, "ok", False)):
        body_text = ""
        try:
            body_text = str(response.text() or "").strip()
        except Exception:
            pass
        raise RuntimeError(f"HTTP {getattr(response, 'status', 'unknown')}: {body_text[:240]}")
    try:
        payload = response.json()
    except Exception as exc:
        body_text = ""
        try:
            body_text = str(response.text() or "").strip()
        except Exception:
            pass
        raise RuntimeError("接口返回的不是有效 JSON：" + (body_text[:240] or str(exc)))
    if not isinstance(payload, dict):
        raise RuntimeError("接口返回格式无效")
    return payload


def _load_json_with_page_fetch(page, url):
    result = page.evaluate(
        """async (requestUrl) => {
            const response = await fetch(requestUrl, {
                credentials: 'include',
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
            });
            return await response.json();
        }""",
        url,
    )
    if not isinstance(result, dict):
        raise RuntimeError("页面 fetch 返回格式无效")
    return result


def _flatten_organization_rows(value):
    rows = []

    def visit(item):
        if isinstance(item, dict):
            item_id = str(item.get("id") or item.get("value") or item.get("organization_id") or "").strip()
            if item_id:
                rows.append(
                    {
                        "id": item_id,
                        "name": str(item.get("name") or item.get("label") or "").strip(),
                        "status": str(item.get("status") or item.get("enabled") or "").strip(),
                    }
                )
            for key in ("children", "items", "data", "list"):
                child = item.get(key)
                if isinstance(child, (dict, list)):
                    visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)

    visit(value)
    unique = {}
    for row in rows:
        unique[row["id"]] = row
    return list(unique.values())


def _fetch_live_organization_catalog(page, base_url):
    api_url = _site_request_url(
        base_url,
        getattr(page, "url", "") or base_url,
        "api/organization.php",
    )
    errors = []
    payload = None
    try:
        payload = _load_json_with_context_request(page, api_url, referer=getattr(page, "url", "") or base_url)
    except Exception as exc:
        errors.append("request=" + str(exc))
    if payload is None:
        try:
            payload = _load_json_with_page_fetch(page, api_url)
        except Exception as exc:
            errors.append("page_fetch=" + str(exc))
    if payload is None:
        raise RuntimeError("organization_catalog_unavailable: " + " | ".join(errors))
    if payload.get("success") is False:
        raise RuntimeError("organization_catalog_unavailable: " + str(payload.get("message") or "组织接口返回失败"))
    rows = _flatten_organization_rows(payload.get("data") if "data" in payload else payload)
    if not rows:
        raise RuntimeError("organization_catalog_unavailable: 当前组织目录为空")
    return rows


def _organization_enabled(row):
    status = str((row or {}).get("status") or "").strip().upper()
    if not status:
        return True
    return status in {"ENABLE", "ENABLED", "ACTIVE", "1", "TRUE", "ON"}


def _read_quick_config_data(page, config_id):
    config_id = str(config_id or "").strip()
    if not config_id:
        return ""
    try:
        return page.evaluate(
            """(configId) => {
                const select = document.getElementById('quickConfig');
                if (!select) return '';
                const option = Array.from(select.options).find(item => String(item.value) === String(configId));
                if (!option || !option.dataset || !option.dataset.config) return '';
                return option.dataset.config;
            }""",
            config_id,
        )
    except Exception:
        return ""


def _first_config_value(*values, default=None):
    for value in values:
        if value is None:
            continue
        if isinstance(value, str):
            text = value.strip()
            if not text or text.lower() in {"null", "undefined"}:
                continue
            return text
        return value
    return default


def _config_nested_value(config, *keys):
    if not isinstance(config, dict):
        return ""
    current = config
    for key in keys:
        if not isinstance(current, dict):
            return ""
        current = current.get(key)
    return current


def _normalize_multiline_text(value):
    if value is None:
        return ""
    return str(value).replace("\r\n", "\n").replace("\r", "\n").strip()


def _parse_profile_config_data(raw_config):
    if isinstance(raw_config, dict):
        return dict(raw_config)
    if isinstance(raw_config, str) and raw_config.strip():
        try:
            parsed = json.loads(raw_config)
        except Exception:
            return {}
        return dict(parsed) if isinstance(parsed, dict) else {}
    return {}


def _effective_profile_config(profile, page=None):
    raw_config = profile.get("config_data") if isinstance(profile, dict) else {}
    config = _parse_profile_config_data(raw_config)
    if config:
        return config
    if page is None or not isinstance(profile, dict):
        return {}
    return _parse_profile_config_data(_read_quick_config_data(page, profile.get("config_id")))


def _profile_organization_value(profile, profile_config=None):
    profile = profile if isinstance(profile, dict) else {}
    config = (
        dict(profile_config)
        if isinstance(profile_config, dict)
        else _effective_profile_config(profile)
    )
    value = _first_config_value(
        profile.get("organization"),
        profile.get("organization_id"),
        config.get("organization"),
        config.get("organization_id"),
        default="",
    )
    return str(value if value is not None else "").strip()


def _apply_upload_organization(page, organization, catalog=None):
    expected = str(organization or "").strip()
    if not expected:
        raise RuntimeError("网站上传配置缺少组织归属，请先同步或重新保存上传配置。")
    catalog_rows = [dict(item) for item in list(catalog or []) if isinstance(item, dict)]
    if catalog_rows:
        catalog_item = next((item for item in catalog_rows if str(item.get("id") or "").strip() == expected), None)
        if not catalog_item:
            raise RuntimeError(
                f"网站上传配置的组织归属 {expected} 已不在当前组织目录中，请同步或重新保存上传配置。"
            )
        if not _organization_enabled(catalog_item):
            raise RuntimeError(
                f"网站上传配置的组织归属 {expected} 当前状态为 {catalog_item.get('status') or 'DISABLED'}，请重新选择启用的组织。"
            )
    state = page.evaluate(
        """async (expected) => {
            const wait = (milliseconds) => new Promise(resolve => setTimeout(resolve, milliseconds));
            let cascade = null;
            for (let attempt = 0; attempt < 100; attempt += 1) {
                try {
                    if (typeof uploadOrganizationCascade !== 'undefined' && uploadOrganizationCascade) {
                        cascade = uploadOrganizationCascade;
                        break;
                    }
                } catch (e) {}
                await wait(100);
            }
            if (cascade && cascade.ready && typeof cascade.ready.then === 'function') {
                await cascade.ready;
            }
            if (cascade && typeof cascade.setValue === 'function') {
                await cascade.setValue(String(expected));
            }
            await wait(0);
            const container = document.getElementById('uploadOrganizationCascade');
            const select = container ? container.querySelector('select') : null;
            const hidden = document.getElementById('uploadOrganization');
            const hiddenValue = hidden ? String(hidden.value || '').trim() : '';
            let cascadeValue = '';
            try {
                if (cascade && typeof cascade.getValue === 'function') {
                    cascadeValue = String(cascade.getValue() || '').trim();
                }
            } catch (e) {}
            const selects = container ? Array.from(container.querySelectorAll('select')) : [];
            const option = selects
                .flatMap(current => Array.from(current.options || []))
                .find(item => String(item.value) === String(expected)) || null;
            let item = null;
            try {
                item = cascade && cascade.data && cascade.data.byId
                    ? cascade.data.byId[String(expected)] || null
                    : null;
            } catch (e) {}
            if (typeof checkSubmitButton === 'function') {
                checkSubmitButton();
            }
            return {
                expected: String(expected),
                cascade_value: cascadeValue,
                hidden_value: hiddenValue,
                option_exists: !!option,
                option_label: option ? String(option.textContent || '').trim() : '',
                item_status: item ? String(item.status || '').trim() : '',
                ready: !!(cascade && typeof cascade.getValue === 'function'),
            };
        }""",
        expected,
    )
    state = state if isinstance(state, dict) else {}
    cascade_value = str(state.get("cascade_value") or "").strip()
    hidden_value = str(state.get("hidden_value") or "").strip()
    if not state.get("ready"):
        raise RuntimeError("organization_not_ready: 网站组织级联组件尚未就绪")
    if not state.get("option_exists"):
        if catalog_rows:
            raise RuntimeError(
                f"organization_not_ready: 组织目录已包含 {expected}，但页面组织组件尚未加载该选项"
            )
        raise RuntimeError(f"网站上传配置的组织归属 {expected} 已不在当前组织目录中，请同步或重新保存上传配置。")
    status = str(state.get("item_status") or "").strip().upper()
    if status and status not in {"ENABLE", "ENABLED", "ACTIVE", "1", "TRUE"}:
        raise RuntimeError(
            f"网站上传配置的组织归属 {expected} 当前状态为 {status}，请重新选择启用的组织。"
        )
    if cascade_value != expected or hidden_value != expected:
        raise RuntimeError(
            "organization_not_ready: 网站组织归属未能稳定选中："
            f"期望 {expected}，级联组件 {cascade_value or '空'}，隐藏字段 {hidden_value or '空'}"
        )
    return state


def _resolve_upload_text_override(task, profile, field_name, profile_config=None):
    if isinstance(task, dict) and field_name in task:
        return _normalize_multiline_text(task.get(field_name))
    config = dict(profile_config) if isinstance(profile_config, dict) else _effective_profile_config(profile)
    profile_value = _normalize_multiline_text(
        _first_config_value(
            _config_nested_value(config, "gunping", field_name),
            config.get(field_name),
            default="",
        )
    )
    return profile_value


def _apply_upload_text_overrides(page, task, profile, profile_config=None):
    config = dict(profile_config) if isinstance(profile_config, dict) else _effective_profile_config(profile, page=page)
    payload = {
        "biaohong": _resolve_upload_text_override(task, profile, "biaohong", profile_config=config),
        "keywords": _resolve_upload_text_override(task, profile, "keywords", profile_config=config),
    }
    page.evaluate(
        """(payload) => {
            const setValue = (id, value) => {
                const element = document.getElementById(id);
                if (element) {
                    element.value = value === null || value === undefined ? '' : String(value);
                }
            };
            setValue('biaohong', payload.biaohong);
            setValue('keywords', payload.keywords);
            if (typeof checkSubmitButton === 'function') {
                checkSubmitButton();
            }
        }""",
        payload,
    )


def _apply_quick_config_direct(page, profile):
    config_id = str(profile.get("config_id") or "").strip()
    config = _effective_profile_config(profile, page=page)
    if not config:
        return None

    jieya = dict(config.get("jieya") or {})
    gunping = dict(config.get("gunping") or {})
    # quickConfig / “获取配置”只作为网站上传的基础底座（字体、滚屏、解压等）。
    # 最终提交到网站的 平台 / 男女 / 类型 / 时长 必须以软件当前任务的最终选择为准。
    # 旧逻辑优先使用 config_data，导致网站基础配置反向覆盖任务里的平台/男女/类型。
    payload = {
        "config_id": config_id,
        "platform_id": _first_config_value(profile.get("platform_id"), config.get("platform_id"), default=""),
        "organization": _first_config_value(profile.get("organization"), profile.get("organization_id"), config.get("organization"), config.get("organization_id"), default=""),
        "gender": _first_config_value(profile.get("gender_value"), config.get("gender"), default=""),
        "style": _first_config_value(profile.get("style_value"), config.get("style"), default=""),
        "tl5": _first_config_value(profile.get("tl5"), config.get("tl5"), default="0"),
        "jieya_num": _first_config_value(config.get("jieya_num"), jieya.get("jieya_num"), default=4),
        "font_color_styles": _first_config_value(config.get("font_color_styles"), jieya.get("font_color_styles"), default=[1]),
        "gunping_num": _first_config_value(config.get("gunping_num"), gunping.get("gunping_num"), default=4),
        "ziti": _first_config_value(config.get("ziti"), gunping.get("ziti"), default="1"),
        "zitidx": _first_config_value(config.get("zitidx"), gunping.get("zitidx"), default="36"),
        "gunping_speed": _first_config_value(config.get("gunping_speed"), gunping.get("speed"), default="1.0"),
    }

    page.evaluate(
        """(payload) => {
            const notify = (element) => {
                if (!element) return;
                element.dispatchEvent(new Event('input', { bubbles: true }));
                element.dispatchEvent(new Event('change', { bubbles: true }));
            };
            const setValue = (id, value) => {
                const element = document.getElementById(id);
                if (element) {
                    element.value = value === null || value === undefined ? '' : String(value);
                    notify(element);
                }
            };
            const setText = (id, value) => {
                const element = document.getElementById(id);
                if (element) {
                    element.textContent = value === null || value === undefined ? '' : String(value);
                }
            };
            setValue('quickConfig', payload.config_id);
            setValue('platformSelect', payload.platform_id);
            setValue('gender', payload.gender);
            setValue('style', payload.style);
            setValue('tl5', payload.tl5);
            setValue('jieya_num', payload.jieya_num);
            setValue('gunping_num', payload.gunping_num);
            setValue('ziti', payload.ziti);
            setValue('zitidx', payload.zitidx);
            setText('gunping_speed', payload.gunping_speed);
            setValue('gunping_speed_range', payload.gunping_speed);
            if (typeof setSelectedFontStyles === 'function') {
                setSelectedFontStyles('upload', payload.font_color_styles);
            }
            if (typeof enforceFontStyleSelectionLimit === 'function') {
                enforceFontStyleSelectionLimit('upload');
            }
            if (typeof checkSubmitButton === 'function') {
                checkSubmitButton();
            }
        }""",
        payload,
    )
    return config


def _read_upload_form_state(page):
    try:
        return page.evaluate(
            """() => {
                const value = (id) => {
                    const element = document.getElementById(id);
                    return element ? String(element.value || '').trim() : '';
                };
                let organizationCascade = '';
                try {
                    if (typeof uploadOrganizationCascade !== 'undefined'
                        && uploadOrganizationCascade
                        && typeof uploadOrganizationCascade.getValue === 'function') {
                        organizationCascade = String(uploadOrganizationCascade.getValue() || '').trim();
                    }
                } catch (e) {}
                const organizationHidden = value('uploadOrganization');
                let fileCount = 0;
                try {
                    if (typeof selectedFiles !== 'undefined' && selectedFiles) {
                        fileCount = selectedFiles.length || 0;
                    }
                } catch (e) {}
                if (!fileCount) {
                    const input = document.getElementById('fileInput');
                    fileCount = input && input.files ? input.files.length : 0;
                }
                let fontColorStyles = null;
                try {
                    if (typeof getValidatedFontStyles === 'function') {
                        fontColorStyles = getValidatedFontStyles('upload');
                    }
                } catch (e) {}
                const panel = document.getElementById('uploadPanel');
                const panelVisible = !!(panel && panel.classList.contains('show'));
                const submit = document.getElementById('submitBtn');
                return {
                    platform_id: value('platformSelect'),
                    organization: organizationCascade,
                    organization_cascade: organizationCascade,
                    organization_hidden: organizationHidden,
                    organization_option_exists: Array.from(document.querySelectorAll('#uploadOrganizationCascade select option'))
                        .some(option => String(option.value || '').trim() === organizationCascade),
                    category: value('uploadCategory'),
                    start_time: value('uploadStartTime'),
                    gender: value('gender'),
                    style: value('style'),
                    jieya_num: value('jieya_num'),
                    gunping_num: value('gunping_num'),
                    font_color_styles: fontColorStyles,
                    font_color_valid: Array.isArray(fontColorStyles) && fontColorStyles.length > 0,
                    file_count: fileCount,
                    panel_visible: panelVisible,
                    submit_disabled: !!(submit && submit.disabled)
                };
            }"""
        )
    except Exception:
        return {}


def _font_color_selection_valid(values, jieya_num):
    try:
        count = int(str(jieya_num or "0"))
    except Exception:
        return False
    if not isinstance(values, list) or count < 0:
        return False
    if count == 0:
        return len(values) == 0
    return 1 <= len(values) <= count


def _validate_upload_form_ready(
    page,
    expected_organization="",
    expected_file_count=0,
    expected_platform="",
    expected_gender="",
    expected_style="",
):
    state = _read_upload_form_state(page)
    missing = []
    if not state.get("panel_visible"):
        missing.append("上传面板未打开")
    platform_id = str(state.get("platform_id") or "").strip()
    if not platform_id:
        missing.append("请选择平台")
    elif expected_platform and platform_id != str(expected_platform).strip():
        missing.append("平台与上传配置不一致")
    organization = str(state.get("organization_cascade") or "").strip()
    hidden_organization = str(state.get("organization_hidden") or "").strip()
    if not organization:
        missing.append("请选择组织归属")
    elif expected_organization and organization != str(expected_organization).strip():
        missing.append("组织归属与上传配置不一致")
    if organization and hidden_organization != organization:
        missing.append("组织归属级联值与隐藏字段不一致")
    if organization and not state.get("organization_option_exists"):
        missing.append("组织归属在可见选项中不存在")
    if not str(state.get("start_time") or "").strip():
        missing.append("请选择预跑时间")
    gender = str(state.get("gender") or "").strip()
    if not gender:
        missing.append("请选择性别")
    elif expected_gender and gender != str(expected_gender).strip():
        missing.append("性别与上传配置不一致")
    style = str(state.get("style") or "").strip()
    if not style:
        missing.append("请选择风格")
    elif expected_style and style != str(expected_style).strip():
        missing.append("风格与上传配置不一致")
    if not _font_color_selection_valid(
        state.get("font_color_styles"),
        state.get("jieya_num"),
    ):
        missing.append("字体颜色配置无效")
    for key, label in (("jieya_num", "解压数量"), ("gunping_num", "滚屏数量")):
        try:
            count = int(str(state.get(key) or "0"))
        except Exception:
            count = -1
        if count < 0 or count > 100:
            missing.append(f"{label}必须在0-100之间")
    try:
        file_count = int(state.get("file_count") or 0)
    except Exception:
        file_count = 0
    if file_count <= 0:
        missing.append("请选择文件")
    elif expected_file_count and file_count != int(expected_file_count):
        missing.append(f"文件数量不一致：期望{expected_file_count}，实际{file_count}")
    if state.get("submit_disabled"):
        missing.append("开始上传按钮仍被网站禁用")
    if missing:
        raise RuntimeError("；".join(missing))
    return state


def first_visible(locator):
    count = min(locator.count(), 50)
    for i in range(count):
        item = locator.nth(i)
        try:
            if item.is_visible():
                return item
        except Exception:
            pass
    return locator.first


def dump_debug(page, name):
    global LAST_DEBUG_ARTIFACTS
    base = CURRENT_DEBUG_DIR or os.path.dirname(os.path.abspath(__file__))
    os.makedirs(base, exist_ok=True)
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(name or "debug"))
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime()) + f"_{os.getpid()}"
    png = os.path.join(base, f"web_upload_{safe}_{stamp}.png")
    html = os.path.join(base, f"web_upload_{safe}_{stamp}.html")
    context_path = os.path.join(base, f"web_upload_{safe}_{stamp}.json")
    artifacts = {"screenshot": "", "html": "", "context": ""}
    try:
        page.screenshot(path=png, full_page=True)
        artifacts["screenshot"] = png
        log("调试截图：" + png)
    except Exception:
        pass
    try:
        with open(html, "w", encoding="utf-8") as fh:
            fh.write(page.content())
        artifacts["html"] = html
        log("调试页面：" + html)
    except Exception:
        pass
    try:
        context = {
            "captured_at": _now_iso(),
            "url": str(getattr(page, "url", "") or ""),
            "title": page.title(),
            "contract": _site_contract_state(page),
        }
        _write_json_atomic(context_path, context)
        artifacts["context"] = context_path
    except Exception:
        pass
    LAST_DEBUG_ARTIFACTS = artifacts
    return artifacts


def _as_existing_file(path):
    try:
        text = os.path.abspath(str(path or "").strip().strip('"'))
    except Exception:
        return ""
    return text if text and os.path.isfile(text) else ""


def _is_accepted_upload_stem(value):
    text = str(value or "").strip()
    return bool(
        re.fullmatch(r"\d{5,25}", text)
        or re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}", text)
    )


def _remote_upload_filename(path, task_id):
    """Return a site-accepted basename while preserving the local source file."""
    stem, ext = os.path.splitext(os.path.basename(path))
    if _is_accepted_upload_stem(stem):
        return stem + ext.lower()
    source_id = str(task_id or "").strip()
    match = re.search(r"(\d{5,25})$", source_id)
    if match:
        source_id = match.group(1)
    if not _is_accepted_upload_stem(source_id):
        raise RuntimeError(f"任务ID没有合法的网站书号或UUID：{task_id}")
    return source_id + ext.lower()


def _base_dir():
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except Exception:
        return os.getcwd()


def _resolve_root_path(value, default=""):
    text = str(value or default or "").strip().strip('"')
    if text.startswith("{ROOT}"):
        text = os.path.join(_base_dir(), text[len("{ROOT}") :].lstrip("/\\"))
    if text and not os.path.isabs(text):
        text = os.path.join(_base_dir(), text)
    return os.path.abspath(text) if text else ""


def _safe_name(value):
    text = str(value or "default")
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in text)[:80] or "default"


def _session_state_path(settings, base_url, username):
    session_dir = _resolve_root_path(settings.get("session_dir"), os.path.join(_base_dir(), "data", "site_submit_session"))
    os.makedirs(session_dir, exist_ok=True)
    return os.path.join(session_dir, _safe_name((username or "") + "_" + (base_url or "")) + ".json")


def _quarantine_bad_session_state(path, reason):
    if not path or not os.path.isfile(path):
        return ""
    broken_path = path + ".broken_" + time.strftime("%Y%m%d%H%M%S")
    try:
        os.replace(path, broken_path)
        log("网站登录状态文件已损坏，已隔离：" + broken_path + "；原因：" + str(reason))
        return broken_path
    except Exception as exc:
        log("网站登录状态文件损坏且隔离失败：" + str(exc))
        try:
            os.remove(path)
            log("已删除损坏的网站登录状态文件：" + path)
        except Exception:
            pass
    return ""


def _load_session_state(path):
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            state = json.load(fh)
        if not isinstance(state, dict):
            raise ValueError("storageState 不是 JSON 对象")
        cookies = state.get("cookies")
        origins = state.get("origins")
        if cookies is not None and not isinstance(cookies, list):
            raise ValueError("storageState.cookies 不是数组")
        if origins is not None and not isinstance(origins, list):
            raise ValueError("storageState.origins 不是数组")
        return state
    except Exception as exc:
        _quarantine_bad_session_state(path, exc)
        return None


def _save_session_state(context, path):
    if not path:
        return
    try:
        state = context.storage_state()
        if not isinstance(state, dict):
            raise ValueError("storageState 不是 JSON 对象")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp_path = path + ".tmp_" + str(os.getpid()) + "_" + str(int(time.time() * 1000))
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False)
        with open(tmp_path, "r", encoding="utf-8") as fh:
            json.load(fh)
        os.replace(tmp_path, path)
    except Exception as exc:
        log("保存网站登录状态失败：" + str(exc))
        try:
            if "tmp_path" in locals() and os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass


def _extract_local_chrome_zip(base_dir):
    zip_path = os.path.join(base_dir, "chrome-win64.zip")
    target_dir = os.path.join(base_dir, "chrome-win64")
    if os.path.isfile(os.path.join(target_dir, "chrome.exe")):
        return os.path.join(target_dir, "chrome.exe")
    if not os.path.isfile(zip_path):
        return ""
    tmp_dir = os.path.join(base_dir, "chrome-win64_tmp")
    try:
        log("发现根目录 chrome-win64.zip，正在解压本地浏览器...")
        if os.path.isdir(tmp_dir):
            shutil.rmtree(tmp_dir, ignore_errors=True)
        os.makedirs(tmp_dir, exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(tmp_dir)
        source_dir = ""
        for candidate in (os.path.join(tmp_dir, "chrome-win64"), os.path.join(tmp_dir, "chrome-win"), tmp_dir):
            if os.path.isfile(os.path.join(candidate, "chrome.exe")):
                source_dir = candidate
                break
        if not source_dir:
            for root, _dirs, files in os.walk(tmp_dir):
                if "chrome.exe" in files:
                    source_dir = root
                    break
        if not source_dir:
            log("chrome-win64.zip 里没有找到 chrome.exe。")
            return ""
        if os.path.isdir(target_dir):
            shutil.rmtree(target_dir, ignore_errors=True)
        shutil.copytree(source_dir, target_dir)
        exe = os.path.join(target_dir, "chrome.exe")
        return exe if os.path.isfile(exe) else ""
    except Exception as exc:
        log("解压本地 chrome-win64.zip 失败：" + str(exc))
        return ""
    finally:
        try:
            if os.path.isdir(tmp_dir):
                shutil.rmtree(tmp_dir, ignore_errors=True)
        except Exception:
            pass


def resolve_browser_executable(settings):
    settings = dict(settings or {})
    base_dir = _base_dir()
    candidates = [
        _resolve_root_path(settings.get("browser_executable_path")),
        _resolve_root_path(settings.get("chromium_executable_path")),
        os.environ.get("TEXTLAYOUT_CHROME_EXE"),
        os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"),
        os.path.join(base_dir, "chrome-win64", "chrome.exe"),
        os.path.join(base_dir, "runtime", "chrome-win64", "chrome.exe"),
        os.path.join(base_dir, "chrome-win", "chrome.exe"),
        os.path.join(base_dir, "chromium", "chrome.exe"),
        os.path.join(base_dir, "chrome.exe"),
    ]
    for item in candidates:
        exe = _as_existing_file(item)
        if exe:
            return exe
    return _extract_local_chrome_zip(base_dir)

def normalize_browser_mode(settings):
    settings = dict(settings or {})
    mode = str(settings.get("browser_mode") or settings.get("browser_execution_mode") or "").strip().lower()
    if mode in {"visible", "foreground", "show", "browser", "open", "window", "launch", "启动浏览器执行"}:
        return "visible"
    if mode in {"headless", "background", "hidden", "silent", "后台浏览器执行"}:
        return "headless"
    return "headless" if bool(settings.get("browser_background", True)) else "visible"


def browser_mode_label(settings):
    return "后台浏览器执行" if normalize_browser_mode(settings) == "headless" else "启动浏览器执行"


def int_setting(settings, key, default=0):
    try:
        return int(float(str(dict(settings or {}).get(key, default)).strip() or default))
    except Exception:
        return default


def _login_site(page, base_url, username, password):
    active_base_url = _open_site_with_https_fallback(page, base_url, purpose="打开网站")
    if page.locator("input[type='password']").count() <= 0:
        return active_base_url
    page.locator("#username, input[name='username'], input[type='text']").first.fill(username)
    page.locator("#password, input[name='password'], input[type='password']").first.fill(password)
    page.locator("#loginBtn, button:has-text('登录'), input[type='submit'], button[type='submit']").first.click()
    try:
        page.wait_for_url(lambda url: "login" not in url and not url.endswith("booklist.php"), timeout=12000)
    except Exception:
        page.wait_for_timeout(1200)
    if page.locator("input[type='password']").count() > 0:
        error_text = ""
        try:
            error_text = page.locator("#errorMsg, .error-msg").first.inner_text(timeout=1000)
        except Exception:
            pass
        raise RuntimeError("网站登录失败：" + (error_text.strip() or "请检查账号密码"))
    return active_base_url


def _fetch_remote_upload_configs(page, base_url):
    api_url = _site_request_url(base_url, getattr(page, "url", ""), "api/zdy_config.php?action=list")
    errors = []
    result = None
    try:
        result = _load_json_with_context_request(page, api_url, referer=getattr(page, "url", "") or base_url)
    except Exception as exc:
        errors.append("request=" + str(exc))
    if result is None:
        try:
            result = _load_json_with_page_fetch(page, api_url)
        except Exception as exc:
            errors.append("page_fetch=" + str(exc))
    if result is None:
        raise RuntimeError("读取网站配置接口失败：" + " | ".join(errors))
    if not isinstance(result, dict) or not result.get("success"):
        return []
    return [row for row in list(result.get("data") or []) if isinstance(row, dict)]


def _profiles_from_remote_configs(remote_configs):
    profiles = []
    for item in list(remote_configs or []):
        if not isinstance(item, dict):
            continue
        config_data = item.get("config_data")
        if isinstance(config_data, str):
            try:
                config_data = json.loads(config_data)
            except Exception:
                config_data = {}
        elif not isinstance(config_data, dict):
            config_data = {}
        platform_id = str(config_data.get("platform_id") or item.get("platform_id") or "").strip()
        gender_value = str(config_data.get("gender") or item.get("gender_value") or item.get("gender") or "").strip()
        style_value = str(config_data.get("style") or item.get("style_value") or item.get("style") or "").strip()
        tl5_value = str(config_data.get("tl5") or item.get("tl5") or "0").strip()
        organization = config_data.get("organization")
        if organization in (None, ""):
            organization = config_data.get("organization_id")
        if organization in (None, ""):
            organization = item.get("organization")
        if organization in (None, ""):
            organization = item.get("organization_id") or item.get("org_id")
        if organization not in (None, ""):
            config_data.setdefault("organization", organization)
            config_data.setdefault("organization_id", organization)
        profiles.append(
            {
                "name": str(item.get("config_name") or "").strip() or str(item.get("id") or "").strip(),
                "platform": str(item.get("platform_name") or item.get("platform") or "").strip(),
                "platform_id": platform_id,
                "gender": GENDER_VALUE_TO_NAME.get(gender_value, str(item.get("gender_name") or item.get("gender") or "").strip()),
                "gender_value": gender_value,
                "style": STYLE_VALUE_TO_NAME.get(style_value, str(item.get("style_name") or item.get("style") or "").strip()),
                "style_value": style_value,
                "duration": "限制" if tl5_value == "1" else "不限制",
                "tl5": tl5_value,
                "organization": organization,
                "organization_id": organization,
                "config_id": str(item.get("id") or item.get("config_id") or "").strip(),
                "config_data": config_data,
                "is_default": item.get("is_default", 0),
            }
        )
    return profiles


def _current_site_user_id(page):
    try:
        return str(
            page.evaluate(
                """() => {
                    try {
                        if (typeof currentAdminId !== 'undefined' && currentAdminId) {
                            return String(currentAdminId);
                        }
                    } catch (e) {}
                    const select = document.querySelector("select[name='user']");
                    if (select && select.value) return String(select.value);
                    const currentUserText = String(document.querySelector('.user-info span')?.textContent || '').trim();
                    const currentUserName = currentUserText.replace(/^.*?[:：]\\s*/, '').trim();
                    if (select && currentUserName) {
                        const matched = Array.from(select.options || []).find(option => {
                            const label = String(option.textContent || '').trim();
                            return label === currentUserName || label.endsWith(currentUserName);
                        });
                        if (matched && matched.value) return String(matched.value);
                    }
                    return '';
                }"""
            )
            or ""
        ).strip()
    except Exception:
        return ""


def _remote_row_matches_upload_item(row, item):
    pairs = (
        (("platform_id", "book_platform", "platform", "platform_name"), ("platform_id", "platform_name")),
        (("organization", "organization_id"), ("organization",)),
        (("gender", "gender_value", "gender_name"), ("gender_value", "gender")),
        (("style", "style_value", "style_name"), ("style_value", "style")),
    )
    for row_keys, item_keys in pairs:
        expected_values = {
            str(item.get(item_key) or "").strip()
            for item_key in item_keys
            if str(item.get(item_key) or "").strip()
        }
        if not expected_values:
            continue
        actual_values = {
            str(row.get(key)).strip()
            for key in row_keys
            if row.get(key) not in (None, "") and str(row.get(key)).strip()
        }
        # APIs commonly return both a human label and its numeric ID.  Taking
        # only the first non-empty field made a matching ID look inconsistent
        # whenever the label appeared first in the response object.
        if not actual_values or actual_values.isdisjoint(expected_values):
            return False
    return True


def _remote_contract_snapshot(row):
    allowed = (
        "id",
        "bookid",
        "book_id",
        "platform_id",
        "book_platform",
        "platform",
        "platform_name",
        "organization",
        "organization_id",
        "gender",
        "gender_value",
        "gender_name",
        "style",
        "style_value",
        "style_name",
        "created_at",
        "upload_time",
    )
    snapshot = {
        key: row.get(key)
        for key in allowed
        if row.get(key) not in (None, "")
    }
    snapshot["keys"] = sorted(str(key) for key in row.keys())
    return snapshot


def _reconcile_remote_uploads(page, base_url, upload_items):
    _open_custom_upload_page(page, base_url, task_id="", open_panel=False)
    site_user_id = _current_site_user_id(page)
    results = []
    for raw_item in list(upload_items or []):
        item = dict(raw_item or {})
        book_id = str(item.get("source_book_id") or item.get("book_id") or item.get("id") or "").strip()
        local_path = str(item.get("upload_path") or item.get("file") or "").strip()
        content_changed_since_attempt = bool(item.get("content_changed_since_attempt"))
        local_hash = str(item.get("canonical_sha256") or "").strip()
        if not local_hash and not content_changed_since_attempt:
            local_hash = _canonical_file_sha256(local_path)
        result = {
            "book_id": str(item.get("book_id") or item.get("id") or book_id),
            "source_book_id": book_id,
            "version": str(item.get("version") or ""),
            "remote_name": str(item.get("remote_name") or ""),
            "canonical_sha256": local_hash,
            "status": "ambiguous",
            "confirmed": False,
            "remote_ids": [],
        }
        if content_changed_since_attempt and not local_hash:
            result["error"] = "提交后本地文件已变化且旧正文哈希缺失，无法安全判定远端结果"
            result["reason"] = "attempt_content_unavailable"
            results.append(result)
            continue
        if not book_id or not local_hash:
            result["error"] = "本地书籍ID或提交时正文哈希缺失，无法远端核验"
            results.append(result)
            continue
        if not site_user_id:
            result["error"] = "无法确认当前网站账号标识，禁止用不受账号约束的查询判定提交结果"
            result["reason"] = "remote_account_unverified"
            results.append(result)
            continue
        known_hashes = {
            str(value or "").strip()
            for value in list(item.get("known_confirmed_hashes") or [])
            if str(value or "").strip()
        }
        if local_hash in known_hashes:
            result["error"] = "该正文与其他已确认版本完全相同，无法仅凭远端正文区分版本"
            result["reason"] = "duplicate_content_ambiguous"
            results.append(result)
            continue
        params = {"bookid": book_id, "page": 1, "pageSize": 100}
        if site_user_id:
            params["user"] = site_user_id
        list_url = _site_request_url(
            base_url,
            getattr(page, "url", "") or base_url,
            "api/zbooklist_get.php?" + urlencode(params),
        )
        try:
            payload = _load_json_with_context_request(page, list_url, referer=getattr(page, "url", "") or base_url)
        except Exception as exc:
            result["error"] = "远端书籍查询失败：" + str(exc)
            result["reason"] = "remote_query_failed"
            results.append(result)
            continue
        if payload.get("success") is False:
            result["error"] = str(payload.get("message") or "远端书籍查询返回失败")
            result["reason"] = "remote_query_failed"
            results.append(result)
            continue
        remote_data = payload.get("data")
        if isinstance(remote_data, dict):
            remote_data = remote_data.get("rows") or remote_data.get("list") or remote_data.get("data") or []
        rows = [row for row in list(remote_data or []) if isinstance(row, dict)]
        exact_rows = [
            row
            for row in rows
            if str(row.get("bookid") or row.get("book_id") or "").strip() == book_id
        ]
        matching_rows = [row for row in exact_rows if _remote_row_matches_upload_item(row, item)]
        if exact_rows and not matching_rows:
            result["error"] = "远端存在同书籍ID记录，但账号配置字段不匹配，需人工核验"
            result["reason"] = "remote_configuration_ambiguous"
            result["expected_contract"] = {
                "platform_id": item.get("platform_id"),
                "platform_name": item.get("platform_name"),
                "organization": item.get("organization"),
                "gender": item.get("gender"),
                "gender_value": item.get("gender_value"),
                "style": item.get("style"),
                "style_value": item.get("style_value"),
            }
            result["remote_contracts"] = [
                _remote_contract_snapshot(row)
                for row in exact_rows[:10]
            ]
            results.append(result)
            continue
        view_errors = []
        matched_ids = []
        checked_ids = []
        for row in matching_rows:
            remote_id = str(row.get("id") or "").strip()
            if not remote_id:
                continue
            view_url = _site_request_url(
                base_url,
                getattr(page, "url", "") or base_url,
                "api/zbooklist_view_text.php?" + urlencode({"id": remote_id}),
            )
            try:
                text_payload = _load_json_with_context_request(
                    page,
                    view_url,
                    referer=getattr(page, "url", "") or base_url,
                )
                if text_payload.get("success") is False:
                    raise RuntimeError(str(text_payload.get("message") or "正文读取失败"))
                checked_ids.append(remote_id)
                text_data = text_payload.get("data") if isinstance(text_payload.get("data"), dict) else {}
                remote_content = (
                    text_payload.get("content")
                    or text_payload.get("text")
                    or text_data.get("content")
                    or text_data.get("text")
                    or ""
                )
                if _canonical_value_sha256(remote_content) == local_hash:
                    matched_ids.append(remote_id)
            except Exception as exc:
                view_errors.append(f"{remote_id}:{exc}")
        result["remote_ids"] = matched_ids
        result["checked_remote_ids"] = checked_ids
        if matched_ids:
            result.update(
                {
                    "status": "submitted",
                    "confirmed": True,
                    "receipt": "remote_hash_match",
                    "error": "",
                }
            )
        elif view_errors:
            result["error"] = "远端正文读取不完整：" + " | ".join(view_errors[:5])
            result["reason"] = "remote_content_unavailable"
        else:
            result.update(
                {
                    "status": "absent",
                    "confirmed": False,
                    "reason": "remote_hash_absent",
                    "error": "远端完整查询未发现匹配正文",
                }
            )
        results.append(result)
    return results


def _sync_style_catalog_from_site(page, base_url):
    if not _open_style_catalog_panel(page, base_url):
        raise RuntimeError("未找到网站风格分类下拉框")
    try:
        page.wait_for_function(
            """() => {
                const select = document.getElementById('style');
                return !!(select && select.options && select.options.length > 1);
            }""",
            timeout=10000,
        )
    except Exception:
        pass
    style_catalog = _read_style_catalog_from_page(page)
    if not style_catalog:
        raise RuntimeError("网站风格分类为空")
    return style_catalog


def main():
    global CURRENT_ATTEMPT_JOURNAL_PATH, CURRENT_DEBUG_DIR
    if len(sys.argv) < 2:
        raise SystemExit("missing payload path")

    sync_mode = ""
    test_mode = False
    reconcile_mode = False
    payload_path = sys.argv[1]
    if str(sys.argv[1]) == "--sync-configs":
        sync_mode = "configs"
        if len(sys.argv) < 3:
            raise SystemExit("missing payload path")
        payload_path = sys.argv[2]
    elif str(sys.argv[1]) == "--sync-styles":
        sync_mode = "styles"
        if len(sys.argv) < 3:
            raise SystemExit("missing payload path")
        payload_path = sys.argv[2]
    elif str(sys.argv[1]) == "--test-flow":
        test_mode = True
        if len(sys.argv) < 3:
            raise SystemExit("missing payload path")
        payload_path = sys.argv[2]
    elif str(sys.argv[1]) == "--reconcile":
        reconcile_mode = True
        if len(sys.argv) < 3:
            raise SystemExit("missing payload path")
        payload_path = sys.argv[2]
    with open(payload_path, "r", encoding="utf-8") as fh:
        payload = json.load(fh)

    settings = dict(payload.get("settings") or {})
    task = dict(payload.get("task") or {})
    upload_items = [dict(item) for item in list(payload.get("upload_items") or []) if isinstance(item, dict)]
    CURRENT_ATTEMPT_JOURNAL_PATH = os.path.abspath(str(payload.get("attempt_journal_path") or "").strip()) if payload.get("attempt_journal_path") else ""
    CURRENT_DEBUG_DIR = _resolve_root_path(settings.get("debug_dir"), os.path.join(_base_dir(), "data", "site_submit_debug"))
    files = [os.path.abspath(str(item or "")) for item in list(payload.get("files") or [])]
    files = [item for item in files if os.path.isfile(item)]
    if not sync_mode and not test_mode and not reconcile_mode and not files:
        raise SystemExit("no txt files to upload")

    base_url = str(settings.get("base_url") or "http://two.121w.com/tttadmin/booklist.php").strip()
    configured_base_url = base_url
    active_base_url = base_url
    https_fallback_used = False
    username = str(settings.get("username") or "").strip()
    password = str(settings.get("password") or "").strip()
    profile = dict(settings.get("_active_profile") or {})
    task_id = str(task.get("id") or "").strip()
    if not sync_mode and not test_mode and not reconcile_mode and not task_id:
        raise SystemExit("task id is empty")
    staged_upload_dir = ""
    if files and not sync_mode and not test_mode and not reconcile_mode:
        normalized_files = []
        for source in files:
            upload_name = _remote_upload_filename(source, task_id)
            if os.path.basename(source) == upload_name:
                normalized_files.append(source)
                continue
            if not staged_upload_dir:
                staged_upload_dir = tempfile.mkdtemp(prefix="rewrite_site_upload_names_")
            target = os.path.join(staged_upload_dir, upload_name)
            shutil.copy2(source, target)
            normalized_files.append(target)
        files = normalized_files

    browser_mode = normalize_browser_mode(settings)
    if test_mode or reconcile_mode:
        # Test-flow is a non-upload probe. Keep it headless unless the caller
        # explicitly asks for visible mode, avoiding desktop interference.
        if str(settings.get("browser_mode") or "").strip().lower() not in {"visible", "show", "browser", "启动浏览器执行"}:
            settings["browser_mode"] = "headless"
            settings["browser_background"] = True
            browser_mode = "headless"
    headless = browser_mode == "headless"
    log("浏览器模式：" + browser_mode_label(settings))

    with sync_playwright() as p:
        browser_exe = resolve_browser_executable(settings)
        launch_kwargs = {"headless": headless}
        if browser_exe:
            launch_kwargs["executable_path"] = browser_exe
            log("使用本地浏览器内核：" + browser_exe)
        try:
            browser = p.chromium.launch(**launch_kwargs)
        except Exception as exc:
            if not browser_exe:
                raise RuntimeError(
                    "没有可用的 Chromium 浏览器内核。请把 chrome-win64.zip 放到软件根目录，"
                    "运行“一键安装网站上传环境_最小修改版.bat”后再上传。原始错误：" + str(exc)
                )
            raise
        # Keep the session key based on the configured site URL so an HTTP
        # configuration and its HTTPS fallback share one per-user session.
        state_path = _session_state_path(settings, configured_base_url, username)
        context_kwargs = {"accept_downloads": True}
        session_state = _load_session_state(state_path)
        if session_state:
            context_kwargs["storage_state"] = session_state
            log("复用网站登录状态：" + state_path)
        context = browser.new_context(**context_kwargs)
        page = context.new_page()
        try:
            log("打开网站...")
            base_url = _open_site_with_https_fallback(page, base_url, purpose="打开网站")
            active_base_url = base_url
            https_fallback_used = _uses_https_fallback(configured_base_url, active_base_url)
            _update_attempt_journal(
                "",
                configured_site_url=configured_base_url,
                active_site_url=active_base_url,
                https_fallback_used=https_fallback_used,
            )

            if page.locator("input[type='password']").count() > 0:
                log("登录网站...")
                page.locator("#username, input[name='username'], input[type='text']").first.fill(username)
                page.locator("#password, input[name='password'], input[type='password']").first.fill(password)
                page.locator("#loginBtn, button:has-text('登录'), input[type='submit'], button[type='submit']").first.click()
                try:
                    page.wait_for_url(lambda url: "login" not in url and not url.endswith("booklist.php"), timeout=12000)
                except Exception:
                    page.wait_for_timeout(1200)
                if page.locator("input[type='password']").count() > 0:
                    error_text = ""
                    try:
                        error_text = page.locator("#errorMsg, .error-msg").first.inner_text(timeout=1000)
                    except Exception:
                        pass
                    raise RuntimeError("网站登录失败：" + (error_text.strip() or "请检查账号密码"))
                _save_session_state(context, state_path)
                log("已保存网站登录状态：" + state_path)
            else:
                _save_session_state(context, state_path)

            if reconcile_mode:
                log("正在执行远端提交核验...")
                item_results = _reconcile_remote_uploads(page, base_url, upload_items)
                print(
                    json.dumps(
                        {
                            "success": True,
                            "confirmed": False,
                            "reconcile_only": True,
                            "item_results": item_results,
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
                return

            if sync_mode == "configs":
                log("正在同步网站配置...")
                remote_configs = _fetch_remote_upload_configs(page, base_url)
                profiles = _profiles_from_remote_configs(remote_configs)
                print(json.dumps({"success": True, "profiles": profiles}, ensure_ascii=False))
                return

            if sync_mode == "styles":
                log("正在同步网站风格分类...")
                style_catalog = _sync_style_catalog_from_site(page, base_url)
                print(json.dumps({"success": True, "style_catalog": style_catalog}, ensure_ascii=False))
                return

            if test_mode:
                checks = {
                    "open_site": True,
                    "login": page.locator("input[type='password']").count() <= 0,
                    "configured_site_url": configured_base_url,
                    "active_site_url": active_base_url,
                    "https_fallback_used": https_fallback_used,
                }
                log("测试：读取网站配置...")
                remote_profiles = []
                try:
                    remote_profiles = _profiles_from_remote_configs(_fetch_remote_upload_configs(page, base_url))
                    checks["config_count"] = len(remote_profiles)
                    checks["configs"] = [
                        {
                            "name": item.get("name", ""),
                            "config_id": item.get("config_id", ""),
                            "organization": item.get("organization", ""),
                        }
                        for item in remote_profiles
                    ]
                except Exception as exc:
                    checks["config_error"] = str(exc)
                log("测试：读取网站组织目录...")
                try:
                    organization_url = _site_request_url(
                        base_url,
                        getattr(page, "url", "") or base_url,
                        "api/organization.php",
                    )
                    organization_payload = _load_json_with_context_request(
                        page,
                        organization_url,
                        referer=getattr(page, "url", "") or base_url,
                    )
                    organizations = [
                        {
                            "id": str(item.get("id") or ""),
                            "parent_id": str(item.get("parent_id") or ""),
                            "level": item.get("level"),
                            "name": str(item.get("name") or ""),
                            "status": str(item.get("status") or ""),
                        }
                        for item in list(organization_payload.get("data") or [])
                        if isinstance(item, dict)
                    ]
                    checks["organization_count"] = len(organizations)
                    checks["organizations"] = organizations
                except Exception as exc:
                    checks["organization_error"] = str(exc)
                log("测试：读取网站风格...")
                try:
                    checks["style_count"] = len(_sync_style_catalog_from_site(page, base_url))
                except Exception as exc:
                    checks["style_error"] = str(exc)
                if task_id:
                    log("测试：进入自定义文案并检查上传面板...")
                    try:
                        checks["contract"] = _open_custom_upload_page(page, base_url, task_id=task_id, open_panel=True)
                        checks["upload_panel"] = page.locator("#uploadPanel.show").count() == 1
                        checks["file_input"] = page.locator("#uploadPanel.show #fileInput").count() == 1
                        live_organizations = _fetch_live_organization_catalog(page, base_url)
                        checks["organization_control"] = page.evaluate(
                            """() => {
                                let currentAdminIdValue = '';
                                try {
                                    currentAdminIdValue = typeof currentAdminId !== 'undefined'
                                        ? String(currentAdminId || '')
                                        : '';
                                } catch (e) {}
                                const currentUserText = String(
                                    document.querySelector('.user-info span')?.textContent || ''
                                ).trim();
                                const currentUserName = currentUserText.replace(/^.*?[:：]\\s*/, '').trim();
                                if (!currentAdminIdValue && currentUserName) {
                                    const userSelect = document.querySelector("select[name='user']");
                                    const matched = userSelect
                                        ? Array.from(userSelect.options || []).find(option => {
                                            const label = String(option.textContent || '').trim();
                                            return label === currentUserName || label.endsWith(currentUserName);
                                        })
                                        : null;
                                    currentAdminIdValue = matched ? String(matched.value || '') : '';
                                }
                                const hidden = document.getElementById('uploadOrganization');
                                const cascade = document.getElementById('uploadOrganizationCascade');
                                const options = cascade
                                    ? Array.from(cascade.querySelectorAll('select option')).map(option => ({
                                        value: String(option.value || ''),
                                        label: String(option.textContent || '').trim(),
                                    }))
                                    : [];
                                return {
                                    current_admin_id: currentAdminIdValue,
                                    current_user_name: currentUserName,
                                    ready: !!(typeof uploadOrganizationCascade !== 'undefined'
                                        && uploadOrganizationCascade
                                        && uploadOrganizationCascade.ready),
                                    value: hidden ? String(hidden.value || '') : '',
                                    options,
                                };
                            }"""
                        )
                        if remote_profiles:
                            probe_profile = dict(remote_profiles[0])
                            probe_config = _apply_quick_config_direct(page, probe_profile)
                            probe_organization = _profile_organization_value(
                                probe_profile,
                                profile_config=probe_config,
                            )
                            checks["organization_apply"] = _apply_upload_organization(
                                page,
                                probe_organization,
                                catalog=live_organizations,
                            )
                        current_admin_id = str(
                            (checks.get("organization_control") or {}).get("current_admin_id") or ""
                        ).strip()
                        if current_admin_id:
                            own_books_url = _site_request_url(
                                base_url,
                                getattr(page, "url", "") or base_url,
                                "api/zbooklist_get.php?user=" + current_admin_id + "&page=1&pageSize=100",
                            )
                            own_books_payload = _load_json_with_context_request(
                                page,
                                own_books_url,
                                referer=getattr(page, "url", "") or base_url,
                            )
                            organization_counts = {}
                            for book in list(own_books_payload.get("data") or []):
                                if not isinstance(book, dict):
                                    continue
                                organization_value = str(book.get("organization") or "").strip()
                                if not organization_value:
                                    continue
                                organization_counts[organization_value] = organization_counts.get(organization_value, 0) + 1
                            checks["recent_own_book_organizations"] = organization_counts
                    except Exception as exc:
                        dump_debug(page, "test_flow_failed")
                        checks["upload_panel"] = False
                        checks["upload_error"] = str(exc)
                else:
                    checks["upload_panel"] = "未提供任务ID，已跳过上传面板检查"
                print(json.dumps({"success": True, "checks": checks}, ensure_ascii=False))
                return

            log("进入自定义文案...")
            log("搜索书籍 ID...")
            log("打开添加文案面板...")
            _open_custom_upload_page(page, base_url, task_id=task_id, open_panel=True)

            log("选择上传配置...")
            try:
                page.wait_for_function(
                    """configId => {
                        const select = document.getElementById('quickConfig');
                        return !!(select && Array.from(select.options).some(option => String(option.value) === String(configId) && option.dataset && option.dataset.config));
                    }""",
                    str(profile.get("config_id") or ""),
                    timeout=1 if profile.get("config_data") else 10000,
                )
            except Exception:
                pass
            profile_config = _apply_quick_config_direct(page, profile)
            if not profile_config:
                select_one(page, "#quickConfig", label=profile.get("name"), value=profile.get("config_id"))
                select_one(page, "#platformSelect", label=profile.get("platform"), value=profile.get("platform_id"))
                select_one(page, "#gender", label=profile.get("gender"), value=profile.get("gender_value"))
                select_one(page, "#style", label=profile.get("style"), value=profile.get("style_value"))
                select_one(page, "#tl5", label=profile.get("duration"), value=profile.get("tl5"))
            organization_value = _profile_organization_value(profile, profile_config=profile_config)
            log("选择组织归属...")
            live_organizations = _fetch_live_organization_catalog(page, base_url)
            _apply_upload_organization(page, organization_value, catalog=live_organizations)
            _apply_upload_text_overrides(page, task, profile, profile_config=profile_config)

            log("选择上传文件...")
            file_input = page.locator("#uploadPanel.show #fileInput")
            if file_input.count() != 1:
                dump_debug(page, "missing_file_input_before_upload")
                raise RuntimeError("site_contract_changed: 上传窗口里没有唯一的文件选择框")

            min_upload_size = max(0, int_setting(settings, "min_file_size", MIN_UPLOAD_TXT_SIZE))
            undersized_files = []
            for item in files:
                try:
                    size = os.path.getsize(item)
                except Exception:
                    size = 0
                if min_upload_size and size < min_upload_size:
                    undersized_files.append((os.path.basename(item), size))
            if undersized_files:
                details = "；".join(f"{name}（{size}字节）" for name, size in undersized_files[:5])
                raise RuntimeError(f"txt文件小于{min_upload_size}字节，网站禁止上传，无法继续：{details}")

            # 兼容隐藏的 txt 上传框，并等待页面脚本把文件加入 selectedFiles。
            file_input.set_input_files(files)
            try:
                page.wait_for_function(
                    """() => {
                        try {
                            if (typeof selectedFiles !== 'undefined' && selectedFiles && selectedFiles.length > 0) return true;
                        } catch (e) {}
                        const input = document.getElementById('fileInput');
                        return !!(input && input.files && input.files.length > 0);
                    }""",
                    timeout=15000,
                )
            except Exception:
                dump_debug(page, "file_not_selected")
                raise RuntimeError("文件写入选择框失败，可能是网站脚本拦截或文件不符合上传要求。")

            preflight_state = _validate_upload_form_ready(
                page,
                expected_organization=organization_value,
                expected_file_count=len(files),
                expected_platform=profile.get("platform_id"),
                expected_gender=profile.get("gender_value"),
                expected_style=profile.get("style_value"),
            )
            _update_attempt_journal(
                "preflight_passed",
                preflight=preflight_state,
                request_sent=False,
                response_received=False,
            )

            # 如果网站用 3KB 等规则拦截文件，会导致“开始上传”仍然禁用，这里提前给出更明确的错误。
            try:
                disabled = page.locator("#submitBtn").is_disabled(timeout=1000)
                if disabled:
                    dump_debug(page, "submit_disabled")
                    raise RuntimeError("开始上传按钮仍是禁用状态，请检查平台/性别/风格配置；若txt文件小于网站限制，网站会直接禁止上传。")
            except RuntimeError:
                raise
            except Exception:
                pass

            manifest_items = []
            for index, file_path in enumerate(files):
                source_item = dict(upload_items[index]) if index < len(upload_items) else {}
                source_item["upload_path"] = file_path
                source_item["remote_name"] = os.path.basename(file_path)
                source_item["canonical_sha256"] = (
                    str(source_item.get("canonical_sha256") or "").strip()
                    or _canonical_file_sha256(file_path)
                )
                manifest_items.append(source_item)

            network_findings = []
            dialog_messages = []
            network_state = {"request_sent": False, "response_received": False, "request_failed": False}

            def remember_request(request):
                try:
                    method = str(getattr(request, "method", "") or "").upper()
                    url = str(getattr(request, "url", "") or "")
                    if method != "POST" or not _is_upload_request(url):
                        return
                    network_state.update({"request_sent": True, "request_url": url, "request_method": method})
                    _update_attempt_journal(
                        "request_sent",
                        request_sent=True,
                        response_received=False,
                        request={"url": url, "method": method},
                    )
                except Exception:
                    pass

            def remember_request_failed(request):
                try:
                    method = str(getattr(request, "method", "") or "").upper()
                    url = str(getattr(request, "url", "") or "")
                    if method != "POST" or not _is_upload_request(url):
                        return
                    failure = str(getattr(request, "failure", "") or "")
                    network_state.update(
                        {
                            "request_sent": True,
                            "request_failed": True,
                            "request_failure": failure,
                            "request_url": url,
                        }
                    )
                    _update_attempt_journal(
                        "request_sent",
                        request_sent=True,
                        response_received=False,
                        request_failed=True,
                        request_failure=failure,
                    )
                except Exception:
                    pass

            def remember_response(response):
                try:
                    request = getattr(response, "request", None)
                    method = str(getattr(request, "method", "") or "").upper()
                    url = str(getattr(response, "url", "") or "")
                    if method != "POST" or not _is_upload_request(url):
                        return
                    status_code = int(getattr(response, "status", 0) or 0)
                    body_text = ""
                    try:
                        body_text = response.text() or ""
                    except Exception:
                        body_text = ""
                    if len(body_text) > 12000:
                        body_text = body_text[:12000]
                    parsed_body = _parse_maybe_json(body_text)
                    response_file_results = _upload_response_file_results(parsed_body)
                    verdict = _classify_upload_feedback(parsed_body if parsed_body is not None else body_text)
                    submitted_count = sum(1 for item in response_file_results if item.get("status") == "submitted")
                    response_failed_count = sum(1 for item in response_file_results if item.get("status") == "failed")
                    if response_file_results:
                        verdict["status"] = "success" if submitted_count else "failed"
                        verdict["success_count"] = submitted_count
                        verdict["failed_count"] = response_failed_count
                    if status_code >= 400 and verdict.get("status") != "success":
                        verdict = {
                            "status": "failed",
                            "message": f"HTTP {status_code}: {body_text[:800]}",
                            "success_count": submitted_count,
                            "failed_count": response_failed_count or len(files),
                        }
                    network_state.update(
                        {
                            "request_sent": True,
                            "response_received": True,
                            "response_status": status_code,
                            "request_url": url,
                        }
                    )
                    finding = {
                        "source": "network",
                        "status": verdict.get("status"),
                        "message": verdict.get("message", ""),
                        "url": url,
                        "http_status": status_code,
                        "requested_count": len(files),
                        "success_count": verdict.get("success_count"),
                        "failed_count": verdict.get("failed_count"),
                        "item_results": response_file_results,
                        "response_payload": parsed_body if isinstance(parsed_body, (dict, list)) else None,
                    }
                    network_findings.append(finding)
                    _update_attempt_journal(
                        "response_received",
                        request_sent=True,
                        response_received=True,
                        response={
                            "url": url,
                            "http_status": status_code,
                            "payload": parsed_body if isinstance(parsed_body, (dict, list)) else body_text[:2000],
                            "item_results": response_file_results,
                        },
                    )
                except Exception as exc:
                    network_findings.append({"source": "network", "status": "", "message": str(exc)})

            def remember_dialog(dialog):
                try:
                    dialog_messages.append(str(dialog.message or ""))
                    dialog.accept()
                except Exception:
                    pass

            page.on("request", remember_request)
            page.on("requestfailed", remember_request_failed)
            page.on("response", remember_response)
            page.on("dialog", remember_dialog)

            log("开始上传...")
            page.locator("#submitBtn").click(timeout=5000)
            confirmation = _wait_upload_confirmation(
                page,
                network_findings,
                dialog_messages,
                network_state=network_state,
            )
            requested_count = len(files)
            success_count = confirmation.get("success_count")
            failed_count = confirmation.get("failed_count")
            if success_count is not None:
                success_count = int(success_count)
            if failed_count is not None:
                failed_count = int(failed_count)
            response_results = list(confirmation.get("item_results") or [])
            by_name = {}
            for item in response_results:
                name = _response_file_name(item.get("remote_name"))
                if name:
                    by_name[name] = item
                    by_name[os.path.splitext(name)[0]] = item
            item_results = []
            complete_count_success = bool(
                confirmation.get("success")
                and confirmation.get("confirmed")
                and success_count == requested_count
                and (failed_count is None or failed_count == 0)
            )
            for item in manifest_items:
                remote_name = _response_file_name(item.get("remote_name"))
                matched = by_name.get(remote_name) or by_name.get(os.path.splitext(remote_name)[0])
                row = {
                    "book_id": str(item.get("book_id") or item.get("id") or ""),
                    "source_book_id": str(item.get("source_book_id") or item.get("book_id") or item.get("id") or ""),
                    "version": str(item.get("version") or ""),
                    "remote_name": remote_name,
                    "canonical_sha256": item.get("canonical_sha256") or "",
                }
                if matched:
                    row.update(dict(matched))
                elif complete_count_success:
                    row.update({"status": "submitted", "confirmed": True, "receipt": "complete_count"})
                elif network_state.get("request_sent"):
                    row.update(
                        {
                            "status": "unknown",
                            "confirmed": False,
                            "error": "上传请求已发出，但网站响应没有逐文件确认该版本",
                        }
                    )
                else:
                    row.update(
                        {
                            "status": "failed",
                            "confirmed": False,
                            "error": confirmation.get("message") or "页面校验未放行，上传请求没有发出",
                        }
                    )
                item_results.append(row)

            if network_state.get("request_sent") and any(item.get("status") == "unknown" for item in item_results):
                reconciliation = _reconcile_remote_uploads(page, base_url, manifest_items)
                reconciled = {
                    (str(item.get("book_id") or ""), str(item.get("version") or "")): item
                    for item in reconciliation
                }
                for index, item in enumerate(item_results):
                    probe = reconciled.get((str(item.get("book_id") or ""), str(item.get("version") or "")))
                    if probe and probe.get("status") == "submitted" and probe.get("confirmed") is True:
                        item_results[index] = {**item, **probe}
                    elif probe:
                        item_results[index]["reconciliation"] = probe

            success_count = sum(1 for item in item_results if item.get("status") == "submitted" and item.get("confirmed") is True)
            failed_count = sum(1 for item in item_results if item.get("status") == "failed")
            unknown_count = sum(1 for item in item_results if item.get("status") == "unknown")
            all_confirmed = requested_count > 0 and success_count == requested_count
            partial_acceptance = 0 < success_count < requested_count
            error = "" if all_confirmed else (
                confirmation.get("message")
                or ("部分文件已确认，其余文件需要远端核验" if unknown_count else "网站明确拒绝了部分或全部文件")
            )
            if not all_confirmed:
                dump_debug(page, "upload_unconfirmed")
            final_status = "submitted" if all_confirmed else "unknown" if unknown_count else "failed"
            failure_kind = "" if all_confirmed else _upload_failure_kind(error)
            retryable = bool(not network_state.get("request_sent") or (failed_count and not unknown_count))
            if failure_kind in {"waiting_config", "site_contract_changed", "auth_expired"}:
                retryable = False
            result_payload = {
                "success": all_confirmed,
                "confirmed": all_confirmed,
                "status": final_status,
                "configured_site_url": configured_base_url,
                "active_site_url": active_base_url,
                "https_fallback_used": https_fallback_used,
                "error": error,
                "failure_kind": failure_kind,
                "retryable": retryable,
                "confirmation": confirmation,
                "request_sent": bool(network_state.get("request_sent")),
                "response_received": bool(network_state.get("response_received")),
                "request_evidence": dict(network_state),
                "file_count": requested_count,
                "requested_count": requested_count,
                "success_count": success_count,
                "failed_count": failed_count,
                "unknown_count": unknown_count,
                "partial_acceptance": partial_acceptance,
                "item_results": item_results,
                "debug_artifacts": dict(LAST_DEBUG_ARTIFACTS),
            }
            _update_attempt_journal(
                "finalized",
                final_status=final_status,
                request_sent=bool(network_state.get("request_sent")),
                response_received=bool(network_state.get("response_received")),
                item_results=item_results,
                result=result_payload,
            )
            if all_confirmed:
                log("网站已确认上传成功。")
            print(
                json.dumps(result_payload, ensure_ascii=False),
                flush=True,
            )
        except Exception as exc:
            journal = _read_json_file(CURRENT_ATTEMPT_JOURNAL_PATH, {})
            request_sent = bool(journal.get("request_sent") or journal.get("request_sent_at"))
            response_received = bool(journal.get("response_received") or journal.get("response_received_at"))
            response_record = journal.get("response") if isinstance(journal.get("response"), dict) else {}
            recovered_item_results = list(
                journal.get("item_results")
                or response_record.get("item_results")
                or []
            )
            artifacts = dump_debug(page, "submit_failed")
            failure_kind = _upload_failure_kind(str(exc))
            # Once the target upload request left the browser, a generic
            # exception can never prove absence.  Even a received but
            # malformed/incomplete response stays uncertain unless its
            # per-file result rows provide explicit evidence.
            remote_unknown = request_sent
            result_payload = {
                "success": False,
                "confirmed": False,
                "status": "unknown" if remote_unknown else "failed",
                "configured_site_url": configured_base_url,
                "active_site_url": active_base_url,
                "https_fallback_used": https_fallback_used,
                "error": str(exc),
                "failure_kind": failure_kind,
                "retryable": bool(
                    not remote_unknown
                    and failure_kind not in {"waiting_config", "site_contract_changed", "auth_expired"}
                ),
                "request_sent": request_sent,
                "response_received": response_received,
                "request_evidence": {
                    "request_sent": request_sent,
                    "response_received": response_received,
                    "request": journal.get("request"),
                    "response": journal.get("response"),
                },
                "item_results": recovered_item_results,
                "debug_artifacts": artifacts,
            }
            _update_attempt_journal(
                "finalized",
                final_status=result_payload["status"],
                request_sent=request_sent,
                response_received=response_received,
                error=str(exc),
                result=result_payload,
            )
            print(json.dumps(result_payload, ensure_ascii=False), flush=True)
            raise
        finally:
            context.close()
            browser.close()
            if staged_upload_dir:
                shutil.rmtree(staged_upload_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
