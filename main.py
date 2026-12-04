from __future__ import annotations

import ast
import asyncio
import csv
import copy
import base64
import contextvars
import datetime as dt
import filecmp
import hmac
import hashlib
import json
import os
import re
import shutil
import secrets
import stat
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from io import StringIO
from pathlib import Path
from typing import Any, Callable, Iterable

import requests
import smart_layout
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


ROOT = Path(__file__).resolve().parent
RUNTIME_DIR = ROOT / "runtime"
# Keep runtime coordination locks in a fresh directory. The previous folder
# could be created by an elevated launch and then become unreadable to the
# normal desktop user, preventing the web service from starting at all.
RUNTIME_LOCK_DIR = RUNTIME_DIR / "locks_v2"
RUNTIME_PYTHON = RUNTIME_DIR / "python" / "python.exe"
RUNTIME_CHROME = RUNTIME_DIR / "chrome-win64" / "chrome.exe"
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
ATOMIC_WRITE_TMP_DIR = DATA_DIR / "_atomic_tmp"
META_DIR = DATA_DIR / "meta"
ORIGINAL_DIR = DATA_DIR / "original"
ORIGINAL_RAW_DIR = DATA_DIR / "original_raw"
AI_DIR = DATA_DIR / "ai"
LAYOUT_SOURCE_DIR = DATA_DIR / "layout_sources"
LAYOUT_BACKUP_DIR = DATA_DIR / "layout_backups"
LAYOUT_JOB_DIR = DATA_DIR / "layout_jobs"
LOG_DIR = DATA_DIR / "logs"
REALTIME_EVENTS = LOG_DIR / "_realtime.jsonl"
REALTIME_EVENTS_FALLBACK = LOG_DIR / "_realtime_runtime.jsonl"
SENSITIVE_HITS_DIR = DATA_DIR / "sensitive_hits"
SENSITIVE_FIXED_DIR = DATA_DIR / "sensitive_fixed"
SITE_SUBMIT_LOG_DIR = DATA_DIR / "site_submit"
SITE_SUBMIT_RESULT_DIR = DATA_DIR / "site_submit_result"
SITE_SUBMIT_HISTORY_DIR = DATA_DIR / "site_submit_history"
SITE_SUBMIT_RECOVERY_DIR = DATA_DIR / "site_submit_recovery"
PERMANENT_DELETE_DIR = DATA_DIR / "permanent_deletes"
SITE_SUBMIT_GROUP_DIR = DATA_DIR / "site_submit_groups"
SITE_SUBMIT_TMP_DIR = DATA_DIR / "site_submit_tmp"
SITE_SUBMIT_SESSION_DIR = DATA_DIR / "site_submit_session"
SITE_SUBMIT_DEBUG_DIR = DATA_DIR / "site_submit_debug"
SITE_SUBMIT_MANIFEST_DIR = DATA_DIR / "site_submit_runs"
SITE_SUBMIT_ATTEMPT_DIR = DATA_DIR / "site_submit_attempts"
SITE_SUBMIT_ACCOUNT_STATE_FILE = DATA_DIR / "site_submit_account_state.json"
UI_DIR = DATA_DIR / "ui"
BOOKID_FETCH_STATE_DIR = UI_DIR / "bookid_fetch"
WORK_FORM_STATE = UI_DIR / "work_form.json"
PROCESS_JOB_DIR = DATA_DIR / "process_jobs"
PROCESS_JOB_STOP_DIR = RUNTIME_DIR / "stopped_process_jobs"
SCHEDULE_DIR = DATA_DIR / "schedules"
TASK_CLEANUP_STATE = RUNTIME_DIR / "task_cleanup.json"
SITE_SUBMIT_HISTORY_MIGRATION_STATE = RUNTIME_DIR / "site_submit_history_migration.json"
QUEUE_STATUS_MIGRATION_STATE = RUNTIME_DIR / "queue_status_migration.json"
AI_MANUAL_RETRY_MIGRATION_STATE = RUNTIME_DIR / "ai_manual_retry_migration.json"
STATIC_DIR = ROOT / "static"
KNOWLEDGE_DIR = CONFIG_DIR / "knowledge"

CONFIG_APP = CONFIG_DIR / "app.json"
CONFIG_ACCOUNTS = CONFIG_DIR / "access_accounts.json"
CONFIG_USERS_DIR = CONFIG_DIR / "users"
CONFIG_PLATFORMS = CONFIG_DIR / "platforms.json"
CONFIG_STYLES = CONFIG_DIR / "styles.json"
CONFIG_SENSITIVE = CONFIG_DIR / "sensitive.json"
CONFIG_WEB_SUBMIT = CONFIG_DIR / "web_submit.json"
CONFIG_STYLE_SYNC_BACKUP = CONFIG_DIR / "style_sync_backup.json"
CONFIG_HIGH_IMITATION = KNOWLEDGE_DIR / "high_imitation.json"
CONFIG_OPENING_PHRASES = KNOWLEDGE_DIR / "opening_phrases.json"
CONFIG_OPENING_ANALYZER = KNOWLEDGE_DIR / "opening_analyzer.json"
CONFIG_REWRITE_TEMPLATES = KNOWLEDGE_DIR / "rewrite_templates.json"
CONFIG_REWRITE_PLANS = KNOWLEDGE_DIR / "rewrite_plans.json"
CONFIG_LAYOUT_RULES = KNOWLEDGE_DIR / "layout_rules.json"
CONFIG_SYMBOL_RULES = KNOWLEDGE_DIR / "symbol_rules.json"
CONFIG_CHAPTER_RULES = KNOWLEDGE_DIR / "chapter_rules.json"
ACCESS_SESSIONS_STATE = UI_DIR / "access_sessions.json"

LOCAL_ADMIN_ID = "local_admin"
SYSTEM_OWNER_ID = "system"
OWNER_LOCAL = "local"
OWNER_SYSTEM = "system"
OWNER_USER = "user"
LOCAL_PORT = 8121
PORTAL_PORT = 8122
ACCESS_SESSION_COOKIE = "rewrite_access_session"
ADMIN_SWITCH_COOKIE = "rewrite_admin_switch_user"
ACCESS_SESSION_DAYS = 30
USER_COMPLETED_VISIBLE_DAYS = 3
SCHEDULED_FETCH_RETRY_INTERVAL_MINUTES = 60
BOOKID_FETCH_SOURCE = "changdu_bookid_fetch"
BOOKID_PARSE_MODE = "bookid_only"
DEFAULT_BOOKID_FETCH_URL = "http://changdu.author.121w.com/bookid.txt"
CURRENT_ACCESS_CONTEXT: contextvars.ContextVar[dict[str, Any]] = contextvars.ContextVar(
    "rewrite_access_context",
    default={"mode": "local", "owner_type": OWNER_LOCAL, "owner_id": LOCAL_ADMIN_ID, "is_local_admin": True},
)

FILE_LOCK = threading.RLock()
ACCESS_SESSIONS_LOCK = threading.RLock()
PROCESS_JOB_LOCK = threading.Lock()
PROCESS_JOB_LOCKS_LOCK = threading.Lock()
PROCESS_JOB_LOCKS: dict[str, threading.Lock] = {}
ACTIVE_PROCESS_JOB_IDS: dict[str, str] = {}
ACTIVE_PROCESS_FILE_LOCKS: dict[str, tuple[str, Any]] = {}
ACTIVE_PROCESS_JOB_FILE_LOCKS: dict[str, Any] = {}
PROCESS_INSTANCE_JOB_IDS_LOCK = threading.Lock()
PROCESS_INSTANCE_JOB_IDS: set[str] = set()
PROCESS_CONTROL_LOCK = threading.Lock()
TASK_CLEANUP_LOCK = threading.Lock()
LAYOUT_JOB_LOCK = threading.RLock()
LAYOUT_JOB_EVENTS: dict[str, threading.Event] = {}
LAYOUT_JOB_SLOTS = threading.BoundedSemaphore(2)
LAYOUT_PREVIEW_SLOTS = threading.BoundedSemaphore(2)
LAYOUT_PREVIEW_MAX_BYTES = 4 * 1024 * 1024
RETENTION_GATE_LOCK = threading.Lock()
RETENTION_MANIFEST_LOCK = threading.Lock()
RETENTION_ACTIVE_MUTATIONS = 0
RETENTION_WAITING_MUTATIONS = 0
RETENTION_BATCH_RUNNING = False
SCHEDULE_LOCK = threading.Lock()
PREFETCH_LOCK = threading.Lock()
AI_REQUEST_LOCK = threading.Lock()
AI_CIRCUIT_LOCK = threading.Lock()
STATE_MIGRATION_LOCK = threading.Lock()
STATE_MIGRATION_SCHEDULE_LOCK = threading.Lock()
SCHEDULE_WAKE_TIMER_LOCK = threading.Lock()
SITE_SUBMIT_OWNER_LOCKS_LOCK = threading.Lock()
SITE_SUBMIT_OWNER_SEMAPHORES: dict[str, tuple[int, threading.BoundedSemaphore]] = {}
AI_REQUEST_SEMAPHORES: dict[str, tuple[int, threading.BoundedSemaphore]] = {}
AI_CIRCUIT_STATES: dict[str, dict[str, Any]] = {}
SITE_SUBMIT_OWNER_LOCKS: dict[str, threading.Lock] = {}
SITE_STYLE_SYNC_LOCK = threading.Lock()
SITE_STYLE_SYNC_SCHEDULE_LOCK = threading.Lock()
SITE_STYLE_SYNC_THREAD: threading.Thread | None = None
TASK_RETRY_LOCKS_LOCK = threading.Lock()
TASK_RETRY_LOCKS: dict[str, threading.Lock] = {}
PROCESS_STOP_EVENTS: dict[str, threading.Event] = {}
ACTIVE_PROCESS_JOB_ID = ""
AUTO_QUEUE_JOB_ID = "auto_queue"
# Pushes and schedules dispatch immediately. This is only a recovery scan;
# completed jobs wake it early so idle systems avoid constant full scans.
AUTO_QUEUE_POLL_SECONDS = 20
AUTO_QUEUE_WAKE_EVENT = threading.Event()
BOOKID_FETCH_RUN_LOCK = threading.Lock()
BOOKID_FETCH_WAKE_EVENT = threading.Event()
PROCESS_JOB_STALE_SECONDS = 180
PROCESS_JOB_HEARTBEAT_SECONDS = 15
SITE_SUBMIT_HELPER_SYNC_TIMEOUT_SECONDS = 90
SITE_SUBMIT_HELPER_UPLOAD_BASE_TIMEOUT_SECONDS = 180
SITE_SUBMIT_HELPER_UPLOAD_PER_FILE_TIMEOUT_SECONDS = 30
SITE_SUBMIT_HELPER_UPLOAD_MAX_TIMEOUT_SECONDS = 300
SITE_SUBMIT_STALE_SUBMITTING_SECONDS = 360
SITE_SUBMIT_RULE_VERSION = "2026-09-10-v2"
SITE_SUBMIT_MANIFEST_VERSION = "1"
SITE_SUBMIT_HISTORY_MIGRATION_VERSION = "2026-09-24-v1"
QUEUE_STATUS_MIGRATION_VERSION = "2026-09-26-v4"
AI_OUTPUT_VALIDATOR_VERSION = "2026-10-05-v2"
AI_MANUAL_RETRY_MIGRATION_VERSION = "2026-10-05-v1"
# Historical confirmed files predate the deterministic normalizer and remain
# immutable.  Tasks created from this deployment onward must present a current
# validation receipt before their AI text is rendered in the detail view.
AI_OUTPUT_DETAIL_GUARD_CUTOFF_AT = "2026-10-05T11:15:00"
SITE_SUBMIT_MAX_FILES_PER_REQUEST = 20
TASK_RETRY_DELAYS_SECONDS = (30, 120, 300, 900, 1800)
# A syntactically bad model body is not an unavailable AI service.  The next
# queue pass must repair/re-request it immediately instead of leaving an
# automated batch apparently idle for minutes.
AI_OUTPUT_RETRY_DELAYS_SECONDS = (0,)
AI_CIRCUIT_DELAYS_SECONDS = (30, 120, 300, 900, 1800)
AI_INLINE_RETRY_MAX_SECONDS = 10
AI_REWRITE_ADAPTIVE_MAX_TOKENS = 8192
# Tasks created before this deployment keep their historical classification
# state. New instances created after this point use the repaired classifier.
CLASSIFICATION_FIX_CUTOFF_AT = "2026-09-16T10:20:48"
# Check due schedules frequently; the schedule worker only releases work and
# leaves processing to the per-owner queue lock.
SCHEDULE_POLL_SECONDS = 5
SCHEDULE_SLEEP_GAP_SECONDS = 30
SCHEDULE_WAKE_TIMER_HANDLE: Any = None
SCHEDULE_WAKE_TIMER_TARGET = ""
STATE_MIGRATION_INTERVAL_SECONDS = 60
LAST_STATE_MIGRATION_TS = 0.0
STATE_MIGRATION_THREAD: threading.Thread | None = None
TASK_LIST_CACHE_LOCK = threading.RLock()
TASK_LIST_CACHE: dict[tuple[str, str, str, str, str], tuple[float, list[dict[str, Any]]]] = {}
# Normal mutations invalidate or patch the affected cache row immediately. A
# longer TTL is only a safety net for files changed outside this process; it
# must not force the 10-second browser poll to rebuild thousands of rows.
TASK_LIST_CACHE_TTL_SECONDS = 900.0
TASK_LIST_CACHE_MIN_INVALIDATE_SECONDS = 4.0
TASK_LIST_CACHE_LAST_CLEAR = 0.0
TASK_LIST_BUILD_LOCKS: dict[tuple[str, str, str, str, str], threading.Lock] = {}
# Cold builds touch many file signatures. Limit that path to two concurrent
# owners so disk work remains bounded without making later owners wait behind
# every other cold view. Hot and dirty-row reads bypass the gate.
TASK_LIST_COLD_BUILD_LOCK = threading.BoundedSemaphore(2)
TASK_LIST_CACHE_DIRTY: dict[tuple[str, str, str, str, str], dict[str, int]] = {}
TASK_LIST_CACHE_CHANGE_SEQ = 0
TASK_LIST_ROW_CACHE_LOCK = threading.RLock()
TASK_LIST_ROW_CACHE: dict[str, tuple[tuple[Any, ...], float, dict[str, Any]]] = {}
TASK_LIST_ROW_CACHE_MAX_ITEMS = 10000
TASK_LIST_FILE_SIGNATURE_TTL_SECONDS = 30.0
QUEUE_STATUS_CACHE_LOCK = threading.RLock()
QUEUE_STATUS_CACHE: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}
QUEUE_STATUS_BUILD_LOCKS: dict[tuple[str, str, str], threading.Lock] = {}
QUEUE_STATUS_CACHE_TTL_SECONDS = 60.0
TASK_QUEUE_INDEX_LOCK = threading.RLock()
TASK_QUEUE_INDEX_BUILD_LOCK = threading.Lock()
TASK_QUEUE_INDEX: dict[str, dict[str, Any]] = {}
# Parsed metadata is populated by the same startup scan as the queue
# projection. Task-list reads can then filter in memory instead of reopening
# thousands of small JSON files on every cold cache key.
TASK_META_INDEX: dict[str, dict[str, Any]] = {}
TASK_QUEUE_INDEX_READY = False
TASK_QUEUE_INDEX_BUILDING = False
TASK_QUEUE_INDEX_PENDING: dict[str, tuple[dict[str, Any], dict[str, Any]] | None] = {}
TASK_QUEUE_INDEX_LAST_REBUILD = 0.0
TASK_QUEUE_INDEX_RECONCILE_THREAD: threading.Thread | None = None
PROCESS_JOB_INDEX_LOCK = threading.RLock()
PROCESS_JOB_INDEX_BUILD_LOCK = threading.Lock()
PROCESS_JOB_INDEX: dict[str, tuple[int, int, str, str, str]] = {}
PROCESS_JOB_OWNER_INDEX: dict[tuple[str, str], set[str]] = {}
PROCESS_JOB_INDEX_READY = False
PROCESS_JOB_INDEX_BUILDING = False
PROCESS_JOB_INDEX_PENDING: dict[str, tuple[int, int, str, str, str] | None] = {}
SITE_SUBMIT_RESULT_CACHE_LOCK = threading.RLock()
SITE_SUBMIT_RESULT_CACHE: dict[str, tuple[tuple[str, int, int], dict[str, Any]]] = {}
SITE_SUBMIT_HISTORY_LOCKS_LOCK = threading.Lock()
SITE_SUBMIT_HISTORY_LOCKS: dict[str, threading.RLock] = {}
SITE_SUBMIT_RECONCILE_LOCK = threading.Lock()
SITE_SUBMIT_RECONCILE_WAKE_EVENT = threading.Event()
SITE_SUBMIT_ACCOUNT_STATE_LOCK = threading.RLock()

STANDARD_FIELDS = [
    "book_id",
    "paid_book_id",
    "free_book_id",
    "book_name",
    "gender",
    "style",
    "tags",
    "reason",
    "rating",
]

HEADER_ALIASES = {
    "book_id": ["书籍ID", "书籍id", "书ID", "书id", "ID", "id", "book_id", "bookid", "book id"],
    "paid_book_id": ["付费书籍ID", "付费书籍id", "付费ID", "付费id", "paid_book_id", "paidid"],
    "free_book_id": ["免费书籍ID", "免费书籍id", "免费ID", "免费id", "free_book_id", "freeid"],
    "book_name": ["书籍名称", "书名", "名称", "标题", "小说名", "作品名", "book_name", "name", "title"],
    "gender": ["男女频", "性别", "频道", "男频女频", "频类", "gender"],
    "style": ["风格", "风格类型", "类型", "分类", "AI识别类型", "识别类型", "ai类型", "style", "type"],
    "tags": ["标签", "题材", "关键词", "卖点", "tag", "tags"],
    "reason": ["推荐理由", "理由", "推荐语", "简介", "文案", "卖点文案", "reason", "desc"],
    "rating": ["内容评级", "评级", "等级", "rating", "rank"],
}

RATING_VALUES = {"S", "S+", "A", "A+", "B", "B+", "C", "C+"}

PARSE_MODES = [
    {"id": "smart", "name": "智能识别"},
    {"id": "header", "name": "表头识别"},
    {"id": "multi_header", "name": "多表头识别"},
    {"id": "fixed_full_11", "name": "固定顺序：完整11列"},
    {"id": "fixed_from_b", "name": "固定顺序：从B列开始"},
    {"id": "fixed_paid_basic", "name": "固定顺序：付费ID/书名/男女频/推荐理由"},
    {"id": "custom", "name": "自定义列顺序"},
    {"id": BOOKID_PARSE_MODE, "name": "书城ID抓取"},
]

COLUMN_PRESETS = [
    {
        "id": "paid_name_reason",
        "name": "付费ID/书名/推荐理由",
        "columns": ["paid_book_id", "book_name", "reason"],
    },
    {
        "id": "paid_name_gender_reason",
        "name": "付费ID/书名/男女频/推荐理由",
        "columns": ["paid_book_id", "book_name", "gender", "reason"],
    },
    {
        "id": "free_paid_name_gender_reason",
        "name": "免费ID/付费ID/书名/男女频/推荐理由",
        "columns": ["free_book_id", "paid_book_id", "book_name", "gender", "reason"],
    },
    {
        "id": "sample_input",
        "name": "书籍ID/书名/推荐理由/男女频/标签/评级",
        "columns": ["book_id", "book_name", "reason", "gender", "tags", "rating"],
    },
    {
        "id": "full_11",
        "name": "完整11列",
        "columns": [
            "ignore",
            "free_book_id",
            "paid_book_id",
            "book_name",
            "rating",
            "ignore",
            "ignore",
            "ignore",
            "ignore",
            "gender",
            "reason",
        ],
    },
]

FIXED_MODE_COLUMNS = {
    "fixed_full_11": COLUMN_PRESETS[-1]["columns"],
    "fixed_from_b": COLUMN_PRESETS[-1]["columns"][1:],
    "fixed_paid_basic": ["paid_book_id", "book_name", "gender", "reason"],
}

DEFAULT_AI_SETTINGS = {
    "base_url": "",
    "api_key": "",
    "model": "",
    "timeout_seconds": 180,
    "max_concurrency": 6,
    "retry_times": 2,
    "stream": False,
    "json_mode": False,
    "max_tokens": 1200,
    "temperature": 0.45,
    "top_p": 0.9,
    "presence_penalty": 0,
    "frequency_penalty": 0,
    "enable_thinking": False,
    "disable_thinking": False,
    "force_serial_batch": False,
    "extra_body_json": "",
}

DEFAULT_APP_CONFIG = {
    "server": {"host": "0.0.0.0", "port": 8121, "access_code": ""},
    "workflow": {
        "auto_queue_enabled": True,
        "global_auto_queue_enabled": True,
        "auto_queue_history": False,
        "auto_queue_sources": ["workbench_push", BOOKID_FETCH_SOURCE],
        "auto_queue_task_timeout_seconds": 180,
        "auto_submit_batch_size": 12,
        "auto_submit_flush_seconds": 5,
        "skip_short_original": True,
        "min_original_chars": 2000,
        "auto_classify_missing": True,
        "auto_fetch_original": True,
        "auto_rewrite_after_fetch": True,
        "auto_submit_after_rewrite": True,
        "auto_sync_site_styles": True,
        "auto_reclassify_invalid_style": True,
    },
    "fetch": {
        "endpoint": "https://txt.121w.com/api.php",
        "default_max_txt": 4000,
        "timeout_seconds": 30,
        "concurrency": 4,
        "retries": 1,
    },
    "integrations": {
        "workbench_push_enabled": True,
        "bookid_fetch_enabled": False,
        "bookid_fetch_url": DEFAULT_BOOKID_FETCH_URL,
        "bookid_fetch_interval_minutes": 5,
        "bookid_fetch_platform_id": "2",
    },
    "ai": DEFAULT_AI_SETTINGS,
    "ai_presets": [],
    "ai_assignments": {"classifier": "__current__", "rewrite": "__current__", "sensitive_fix": "__current__"},
    "rewrite": {
        "default_ai_count": 1,
        "max_ai_count": 5,
        "process_line_count": 5,
        "anchor_line_count": 5,
        "temperature": 0.45,
        "strategy": "instruction",
        "method_sequence": ["high_imitation", "opening_instruction", "instruction"],
        "ai_slot_methods": {},
        "default_template_id": "",
        "opening_phrase_mode": "auto",
        "high_imitation_mode": "auto",
        "prompt": (
            "你是短视频小说正文改写师。请只根据原文、风格类型和男女频改写开头部分，"
            "保留故事事实、人物关系、时代背景和后续衔接。输出正文，不要解释。"
        ),
    },
    "layout": {
        "apply_to_original": True,
        "apply_to_ai": True,
        "apply_sensitive": True,
        "apply_chapter_cleanup": True,
        "apply_symbol_rules": True,
        "apply_pair_fill": True,
        "drop_empty_lines": True,
        "trim_lines": True,
        "smart": dict(smart_layout.DEFAULT_SETTINGS),
    },
    "sensitive_ai": {
        "enabled": False,
        "group_hits": True,
        "context_chars": 12,
        "max_hits_per_task": 80,
        "concurrency": 4,
        "retries": 1,
        "temperature": 0.2,
        "prompt": (
            "你是内容合规改写助手。请只改写下面命中敏感词的小段内容。\n"
            "要求：保留原剧情意思、人物关系和情绪；不增加新剧情；去掉违规、擦边、色情、低俗表达。\n"
            "只返回改写后的小段，不要解释。\n\n"
            "任务ID：{book_id}\n命中词：{keyword}\n\n原片段：\n{snippet}"
        ),
    },
    "storage": {
        "ai_folder_prefix": "ai",
        "auto_cleanup_enabled": True,
        "cleanup_keep_days": 3,
        "cleanup_interval_days": 3,
        "cleanup_interval_hours": 1,
    },
}

DEFAULT_WEB_SUBMIT_CONFIG = {
    "enabled": True,
    "base_url": "http://two.121w.com/tttadmin/booklist.php",
    "username": "",
    "password": "",
    "python_path": "{ROOT}/runtime/python/python.exe",
    "browser_mode": "headless",
    "browser_background": True,
    "browser_executable_path": "{ROOT}/runtime/chrome-win64/chrome.exe",
    "session_dir": "{ROOT}/data/site_submit_session",
    "debug_dir": "{ROOT}/data/site_submit_debug",
    "max_files_per_request": SITE_SUBMIT_MAX_FILES_PER_REQUEST,
    "parallel_upload_workers": 4,
    "retries": 1,
    "min_file_size": 3 * 1024,
    "skip_submitted": True,
    "selected_profile": "",
    "default_duration": "不限制",
    "submit_versions": ["ai1"],
    "upload_profiles": [],
    "style_catalog": [],
    "profile_bindings": {},
}

WEB_GENDER_NAME_TO_VALUE = {"男": "1", "男频": "1", "女": "2", "女频": "2"}
WEB_GENDER_VALUE_TO_NAME = {"1": "男", "2": "女"}


class ProcessRequest(BaseModel):
    platform_id: str = Field(default="2")
    input_text: str = ""
    request_id: str = Field(default="", max_length=128)
    parse_mode: str = "smart"
    column_preset_id: str = ""
    column_order: str = ""
    max_txt: int | None = Field(default=None, ge=1, le=200000)
    ai_count: int | None = Field(default=None, ge=1, le=20)


class ProcessStopRequest(BaseModel):
    job_id: str = ""
    pause_auto_queue: bool = True


class GenerateAiRequest(BaseModel):
    count: int = Field(default=1, ge=1, le=20)


class ConfigSaveRequest(BaseModel):
    app_config: dict[str, Any] | None = None
    platforms: list[dict[str, Any]] | None = None
    styles: list[str] | None = None
    sensitive: Any = None
    knowledge: dict[str, Any] | None = None


class AiTestRequest(BaseModel):
    purpose: str = "classifier"
    settings: dict[str, Any] | None = None


class TaskBatchRequest(BaseModel):
    ids: list[str] = Field(default_factory=list)
    mode: str = "selected"
    permanent: bool = False


class TaskExecuteRequest(BaseModel):
    confirm: bool = False
    force: bool = False


class BatchAiCountRequest(TaskBatchRequest):
    count: int = Field(default=1, ge=1, le=20)


class WebSubmitConfigRequest(BaseModel):
    settings: dict[str, Any] = Field(default_factory=dict)


class WebSubmitRequest(BaseModel):
    ids: list[str] = Field(default_factory=list)
    mode: str = "selected"
    versions: list[str] = Field(default_factory=list)
    force: bool = False
    grouped: bool = True
    dry_run: bool = False


class ApplyRulesRequest(BaseModel):
    ids: list[str] = Field(default_factory=list)
    mode: str = "selected"
    scope: str = "both"
    request_id: str = Field(default="", max_length=128)


class RulePreviewRequest(BaseModel):
    text: str = ""
    scope: str = "original"
    layout: dict[str, Any] | None = None


class LayoutConfigRequest(BaseModel):
    layout: dict[str, Any] = Field(default_factory=dict)


class KnowledgeOptimizeRequest(BaseModel):
    library_type: str = ""
    item: dict[str, Any] = Field(default_factory=dict)
    goal: str = ""


class RuleAiSuggestRequest(BaseModel):
    rule_type: str = ""
    sample_text: str = ""
    goal: str = ""
    current_config: dict[str, Any] = Field(default_factory=dict)


class OpeningAnalyzeRequest(BaseModel):
    source_text: str = ""
    style: str = ""
    extra_requirement: str = ""


class OpeningSaveRequest(BaseModel):
    item: dict[str, Any] = Field(default_factory=dict)


class WorkFormStateRequest(BaseModel):
    state: dict[str, Any] = Field(default_factory=dict)


class ScheduleCreateRequest(BaseModel):
    run_at: str = ""
    platform_id: str = Field(default="2")
    input_text: str = ""
    parse_mode: str = "smart"
    column_preset_id: str = ""
    column_order: str = ""
    allow_skip_duplicates: bool = False


class SchedulePatchRequest(BaseModel):
    status: str = ""


class WorkbenchPushBook(BaseModel):
    updated_time: str = ""
    book_id: str = ""
    book_name: str = ""
    author: str = ""
    category: str = ""
    recommendation_level: str = ""


class WorkbenchPushRequest(BaseModel):
    source: str = "changdu-workbench"
    source_run_id: str = ""
    trigger_mode: str = ""
    platform_id: str = "2"
    books: list[WorkbenchPushBook] = Field(default_factory=list)


class BookIdFetchRunRequest(BaseModel):
    url: str = ""
    platform_id: str = ""
    input_text: str = ""
    force: bool = False


class LoginRequest(BaseModel):
    username: str = ""
    password: str = ""


class AccountCreateRequest(BaseModel):
    username: str = ""
    display_name: str = ""
    password: str = ""


class AccountPatchRequest(BaseModel):
    display_name: str | None = None
    enabled: bool | None = None
    deleted: bool | None = None


class PasswordResetRequest(BaseModel):
    password: str = ""


class AdminSwitchUserRequest(BaseModel):
    user_id: str = ""


class ProcessBusyError(RuntimeError):
    def __init__(self, active_job_id: str = "") -> None:
        super().__init__("已有处理任务正在运行")
        self.active_job_id = active_job_id


class ProcessStoppedError(RuntimeError):
    pass


def ensure_dirs() -> None:
    for folder in (
        CONFIG_DIR,
        CONFIG_USERS_DIR,
        KNOWLEDGE_DIR,
        META_DIR,
        ORIGINAL_DIR,
        ORIGINAL_RAW_DIR,
        AI_DIR,
        LOG_DIR,
        SENSITIVE_HITS_DIR,
        SENSITIVE_FIXED_DIR,
        SITE_SUBMIT_LOG_DIR,
        SITE_SUBMIT_RESULT_DIR,
        SITE_SUBMIT_HISTORY_DIR,
        SITE_SUBMIT_RECOVERY_DIR,
        SITE_SUBMIT_GROUP_DIR,
        SITE_SUBMIT_TMP_DIR,
        SITE_SUBMIT_SESSION_DIR,
        SITE_SUBMIT_DEBUG_DIR,
        SITE_SUBMIT_MANIFEST_DIR,
        SITE_SUBMIT_ATTEMPT_DIR,
        UI_DIR,
        BOOKID_FETCH_STATE_DIR,
        PROCESS_JOB_DIR,
        PROCESS_JOB_STOP_DIR,
        SCHEDULE_DIR,
        RUNTIME_DIR,
        RUNTIME_LOCK_DIR,
        STATIC_DIR,
    ):
        folder.mkdir(parents=True, exist_ok=True)


class CrossProcessFileLock:
    """Small OS-backed lock shared by every running server process."""

    def __init__(self, name: str):
        safe_name = re.sub(r"[^a-zA-Z0-9_.-]", "_", clean_cell(name)) or "default"
        self.path = RUNTIME_LOCK_DIR / f"{safe_name}.lock"
        self.handle: Any = None

    def acquire(self, timeout: float = 0.0) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + max(0.0, float(timeout or 0.0))
        while True:
            handle = self.path.open("a+b")
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.handle = handle
                return True
            except OSError:
                handle.close()
                if time.monotonic() >= deadline:
                    return False
                time.sleep(0.05)

    def release(self) -> None:
        handle = self.handle
        self.handle = None
        if handle is None:
            return
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def today_str() -> str:
    return dt.datetime.now().date().isoformat()


def read_json(path: Path, default: Any) -> Any:
    try:
        if not path.exists():
            return default
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def read_json_candidates(
    paths: Iterable[Path],
    markers: tuple[str, ...],
    *,
    max_workers: int = 8,
) -> list[tuple[Path, dict[str, Any]]]:
    """Read only JSON files that can contain one of the requested states.

    Historical submit directories contain thousands of immutable terminal
    records.  Opening and parsing them serially on Windows lets filesystem
    filtering/antivirus latency add up to minutes.  The raw marker check is
    only a fast prefilter: every candidate is still parsed and fully validated
    by its caller, so this changes no recovery decision.
    """

    path_list = [path for path in paths if path.is_file()]
    wanted = tuple(marker for marker in markers if marker)
    if not path_list or not wanted:
        return []

    def load(path: Path) -> tuple[Path, dict[str, Any] | None]:
        try:
            raw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return path, None
        if not any(marker in raw for marker in wanted):
            return path, None
        try:
            value = json.loads(raw)
        except Exception:
            return path, None
        return path, value if isinstance(value, dict) else None

    workers = max(1, min(int(max_workers or 1), len(path_list)))
    if workers == 1:
        loaded = map(load, path_list)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            loaded = list(pool.map(load, path_list))
    return [(path, value) for path, value in loaded if isinstance(value, dict)]


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, ensure_ascii=False, indent=2)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        with temp_path.open("w", encoding="utf-8", newline="") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.replace(temp_path, path)
        except PermissionError:
            # Windows can briefly hold a JSON file open; preserve the prior
            # behavior as a fallback rather than losing the state update.
            path.write_text(payload, encoding="utf-8")
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass


def write_text_atomic(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # AI folders contain thousands of files and can be watched by antivirus;
    # creating a temporary sibling there has caused multi-minute stalls on
    # Windows.  A dedicated directory on the same volume keeps os.replace
    # atomic while avoiding that hot-directory penalty.
    ATOMIC_WRITE_TMP_DIR.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix="atomic_", suffix=".tmp", dir=str(ATOMIC_WRITE_TMP_DIR))
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        with temp_path.open("w", encoding="utf-8", newline="") as handle:
            handle.write(str(value or ""))
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.replace(temp_path, path)
        except PermissionError:
            path.write_text(str(value or ""), encoding="utf-8")
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass


def write_layout_text_atomic(path: Path, value: str) -> None:
    """Never fall back to truncating the existing document on a sharing error."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ATOMIC_WRITE_TMP_DIR.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix="layout_", suffix=".tmp", dir=str(ATOMIC_WRITE_TMP_DIR))
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(str(value or ""))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass


def current_access_context() -> dict[str, Any]:
    ctx = dict(CURRENT_ACCESS_CONTEXT.get() or {})
    ctx.setdefault("mode", "local")
    ctx.setdefault("owner_type", OWNER_LOCAL)
    ctx.setdefault("owner_id", LOCAL_ADMIN_ID)
    ctx.setdefault("is_local_admin", ctx.get("owner_type") == OWNER_LOCAL)
    return ctx


def process_owner_key() -> str:
    owner_type, owner_id = current_owner_type_and_id()
    return site_submit_owner_key(owner_type, owner_id)


def process_job_lock_for_owner(owner_key: str | None = None) -> threading.Lock:
    key = clean_cell(owner_key) or process_owner_key()
    with PROCESS_JOB_LOCKS_LOCK:
        lock = PROCESS_JOB_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            PROCESS_JOB_LOCKS[key] = lock
        return lock


def is_user_context() -> bool:
    return current_access_context().get("owner_type") == OWNER_USER


def current_user_id() -> str:
    return clean_cell(current_access_context().get("owner_id"))


def user_config_dir(user_id: str) -> Path:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(user_id))
    if not safe_id:
        raise ValueError("用户 ID 无效")
    return CONFIG_USERS_DIR / safe_id


def user_app_config_path(user_id: str) -> Path:
    return user_config_dir(user_id) / "app.json"


def user_web_submit_config_path(user_id: str) -> Path:
    return user_config_dir(user_id) / "web_submit.json"


def user_work_form_path(user_id: str) -> Path:
    return user_config_dir(user_id) / "work_form.json"


def user_styles_path(user_id: str) -> Path:
    return user_config_dir(user_id) / "styles.json"


def token_hash(value: str) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()


def password_hash(password: str, salt: str) -> str:
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        str(password or "").encode("utf-8"),
        str(salt or "").encode("utf-8"),
        180_000,
    )
    return base64.b64encode(digest).decode("ascii")


def read_accounts() -> dict[str, Any]:
    data = read_json(CONFIG_ACCOUNTS, {}) or {}
    if not isinstance(data, dict):
        data = {}
    accounts = data.get("accounts")
    if not isinstance(accounts, list):
        accounts = []
    return {"accounts": [dict(item) for item in accounts if isinstance(item, dict)]}


def write_accounts(data: dict[str, Any]) -> None:
    accounts = data.get("accounts") if isinstance(data, dict) else []
    write_json(CONFIG_ACCOUNTS, {"accounts": [dict(item) for item in normalize_items(accounts) if isinstance(item, dict)]})


def public_account(account: dict[str, Any]) -> dict[str, Any]:
    return {
        "user_id": clean_cell(account.get("user_id")),
        "username": clean_cell(account.get("username")),
        "display_name": clean_cell(account.get("display_name")),
        "enabled": account.get("enabled", True) is not False,
        "deleted": account.get("deleted", False) is True,
        "created_at": clean_cell(account.get("created_at")),
        "updated_at": clean_cell(account.get("updated_at")),
        "last_login_at": clean_cell(account.get("last_login_at")),
    }


def find_account(user_id: str = "", username: str = "") -> dict[str, Any] | None:
    wanted_id = clean_cell(user_id)
    wanted_name = clean_cell(username).lower()
    for account in read_accounts().get("accounts", []):
        if wanted_id and clean_cell(account.get("user_id")) == wanted_id:
            return dict(account)
        if wanted_name and clean_cell(account.get("username")).lower() == wanted_name:
            return dict(account)
    return None


def admin_switch_context(user_id: str) -> dict[str, Any] | None:
    if clean_cell(user_id) == LOCAL_ADMIN_ID:
        return {"mode": "local", "owner_type": OWNER_LOCAL, "owner_id": LOCAL_ADMIN_ID, "is_local_admin": True}
    account = find_account(user_id=user_id)
    if not account or account.get("deleted", False) is True:
        return None
    user_id = clean_cell(account.get("user_id"))
    initialize_user_files(user_id)
    return {
        "mode": "local",
        "owner_type": OWNER_USER,
        "owner_id": user_id,
        "user_id": user_id,
        "username": clean_cell(account.get("username")),
        "display_name": clean_cell(account.get("display_name")) or clean_cell(account.get("username")),
        "is_local_admin": True,
        "admin_impersonating": True,
    }


def admin_impersonating_user_id() -> str:
    ctx = current_access_context()
    return clean_cell(ctx.get("user_id") if ctx.get("admin_impersonating") else "")


def local_admin_global_view() -> bool:
    return current_request_is_local_admin() and not admin_impersonating_user_id()


def save_account(account: dict[str, Any]) -> dict[str, Any]:
    data = read_accounts()
    accounts = []
    found = False
    account = dict(account or {})
    account["updated_at"] = now_iso()
    for item in data.get("accounts", []):
        if clean_cell(item.get("user_id")) == clean_cell(account.get("user_id")):
            accounts.append(account)
            found = True
        else:
            accounts.append(item)
    if not found:
        accounts.append(account)
    write_accounts({"accounts": accounts})
    return account


def create_password_fields(password: str) -> dict[str, str]:
    salt = secrets.token_urlsafe(18)
    return {"password_salt": salt, "password_hash": password_hash(password, salt)}


def verify_account_password(account: dict[str, Any], password: str) -> bool:
    expected = clean_cell(account.get("password_hash"))
    salt = clean_cell(account.get("password_salt"))
    if not expected or not salt:
        return False
    return hmac.compare_digest(expected, password_hash(password, salt))


def account_user_id(username: str) -> str:
    base = re.sub(r"[^a-zA-Z0-9_-]+", "_", clean_cell(username).lower()).strip("_") or "user"
    if base == "user":
        base = f"user_{hashlib.md5(clean_cell(username).encode('utf-8')).hexdigest()[:8]}"
    candidate = base[:40]
    existing = {clean_cell(item.get("user_id")) for item in read_accounts().get("accounts", [])}
    if candidate not in existing:
        return candidate
    suffix = hashlib.md5((username + now_iso()).encode("utf-8")).hexdigest()[:8]
    return f"{candidate[:31]}_{suffix}"


def user_site_submit_session_dir(user_id: str) -> str:
    return token_path(SITE_SUBMIT_SESSION_DIR / "users" / re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(user_id)))


def user_site_submit_debug_dir(user_id: str) -> str:
    return token_path(SITE_SUBMIT_DEBUG_DIR / "users" / re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(user_id)))


def initialize_user_files(user_id: str) -> None:
    user_config_dir(user_id).mkdir(parents=True, exist_ok=True)
    if not user_app_config_path(user_id).exists():
        write_json(user_app_config_path(user_id), normalize_app_config(read_json(CONFIG_APP, {}) or {}))
    if not user_web_submit_config_path(user_id).exists():
        web_cfg = normalize_web_submit_config(read_json(CONFIG_WEB_SUBMIT, {}) or {})
        web_cfg["username"] = ""
        web_cfg["password"] = ""
        web_cfg["password_masked"] = False
        web_cfg["session_dir"] = user_site_submit_session_dir(user_id)
        web_cfg["debug_dir"] = user_site_submit_debug_dir(user_id)
        write_json(user_web_submit_config_path(user_id), web_cfg)
    if not user_work_form_path(user_id).exists():
        write_json(user_work_form_path(user_id), normalize_work_form_state(read_json(WORK_FORM_STATE, {}) or {}))
    if not user_styles_path(user_id).exists():
        write_json(user_styles_path(user_id), read_json(CONFIG_STYLES, []) or [])


def create_access_account(req: AccountCreateRequest) -> dict[str, Any]:
    username = clean_cell(req.username)
    password = str(req.password or "")
    if not username:
        raise HTTPException(status_code=400, detail="请输入账号")
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="密码至少 6 位")
    if find_account(username=username):
        raise HTTPException(status_code=400, detail="账号已存在")
    user_id = account_user_id(username)
    account = {
        "user_id": user_id,
        "username": username,
        "display_name": clean_cell(req.display_name) or username,
        "enabled": True,
        "deleted": False,
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "last_login_at": "",
        **create_password_fields(password),
    }
    save_account(account)
    initialize_user_files(user_id)
    return public_account(account)


def read_sessions() -> dict[str, Any]:
    data = read_json(ACCESS_SESSIONS_STATE, {}) or {}
    sessions = data.get("sessions") if isinstance(data, dict) else []
    if not isinstance(sessions, list):
        sessions = []
    return {"sessions": [dict(item) for item in sessions if isinstance(item, dict)]}


def write_sessions(data: dict[str, Any]) -> None:
    sessions = data.get("sessions") if isinstance(data, dict) else []
    write_json(ACCESS_SESSIONS_STATE, {"sessions": [dict(item) for item in normalize_items(sessions) if isinstance(item, dict)]})


def session_expiry_time() -> dt.datetime:
    return dt.datetime.now() + dt.timedelta(days=ACCESS_SESSION_DAYS)


def create_access_session(user_id: str) -> tuple[str, dict[str, Any]]:
    token = secrets.token_urlsafe(36)
    session = {
        "token_hash": token_hash(token),
        "user_id": user_id,
        "created_at": now_iso(),
        "last_seen_at": now_iso(),
        "expires_at": session_expiry_time().isoformat(timespec="seconds"),
    }
    with ACCESS_SESSIONS_LOCK:
        data = read_sessions()
        data["sessions"] = [item for item in data.get("sessions", []) if parse_task_datetime(item.get("expires_at")) and parse_task_datetime(item.get("expires_at")) > dt.datetime.now()]
        data["sessions"].append(session)
        write_sessions(data)
    return token, session


def delete_access_session(token: str) -> None:
    hashed = token_hash(token)
    with ACCESS_SESSIONS_LOCK:
        data = read_sessions()
        data["sessions"] = [item for item in data.get("sessions", []) if clean_cell(item.get("token_hash")) != hashed]
        write_sessions(data)


def resolve_session_user(token: str) -> dict[str, Any] | None:
    hashed = token_hash(token)
    now = dt.datetime.now()
    with ACCESS_SESSIONS_LOCK:
        data = read_sessions()
        changed = False
        kept = []
        matched: dict[str, Any] | None = None
        for session in data.get("sessions", []):
            expires = parse_task_datetime(session.get("expires_at"))
            if not expires or expires <= now:
                changed = True
                continue
            if clean_cell(session.get("token_hash")) == hashed:
                account = find_account(user_id=clean_cell(session.get("user_id")))
                if account and account.get("enabled", True) is not False and account.get("deleted", False) is not True:
                    last_seen = parse_task_datetime(session.get("last_seen_at"))
                    if not last_seen or (now - last_seen).total_seconds() >= 60:
                        session["last_seen_at"] = now_iso()
                        changed = True
                    matched = account
                else:
                    changed = True
                    continue
            kept.append(session)
        if changed:
            data["sessions"] = kept
            write_sessions(data)
        return matched


def current_request_is_local_admin() -> bool:
    return current_access_context().get("is_local_admin") is True


def expand_root_path(value: Any, default: Path | str | None = None) -> Path:
    text = clean_cell(value)
    if not text and default is not None:
        text = str(default)
    if text.startswith("{ROOT}"):
        text = str(ROOT) + text[len("{ROOT}") :]
    text = text.replace("/", "\\") if os.name == "nt" else text
    path = Path(text) if text else Path()
    if text and not path.is_absolute():
        path = ROOT / path
    return path


def token_path(value: Path | str) -> str:
    raw = clean_cell(value)
    if raw == "{ROOT}" or raw.startswith("{ROOT}/") or raw.startswith("{ROOT}\\"):
        suffix = raw[len("{ROOT}") :].replace("\\", "/")
        return "{ROOT}" + suffix
    path = Path(raw)
    try:
        # Tokenization is lexical; resolving through the filesystem here used
        # to perform four Win32 realpath calls every time a task's website
        # config was inspected. Queue and reconciliation scans therefore made
        # tens of thousands of unnecessary syscalls and starved active jobs.
        # ``abspath``/``relpath`` preserve the same stored path meaning without
        # touching disk or following links.
        absolute = os.path.normpath(os.path.abspath(str(path if path.is_absolute() else ROOT / path)))
        root = os.path.normpath(os.path.abspath(str(ROOT)))
        relative = os.path.relpath(absolute, root)
        if relative == ".":
            return "{ROOT}"
        if relative != os.pardir and not relative.startswith(os.pardir + os.sep):
            return "{ROOT}/" + Path(relative).as_posix()
    except Exception:
        pass
    return str(path)


def runtime_python_token() -> str:
    return token_path(RUNTIME_PYTHON)


def runtime_chrome_token() -> str:
    return token_path(RUNTIME_CHROME)


def clean_cell(value: Any) -> str:
    return str(value or "").replace("\ufeff", "").strip()


def deep_merge(default: Any, value: Any) -> Any:
    if isinstance(default, dict):
        result = {key: deep_merge(item, {}) for key, item in default.items()}
        if isinstance(value, dict):
            for key, item in value.items():
                result[key] = deep_merge(default.get(key), item) if key in default else item
        return result
    if value == {} and not isinstance(default, dict):
        return default
    return value if value not in (None, "") else default


def coerce_ai_settings(raw: dict[str, Any] | None) -> dict[str, Any]:
    raw = dict(raw or {})
    if "timeout" in raw and "timeout_seconds" not in raw:
        raw["timeout_seconds"] = raw.get("timeout")
    if "retries" in raw and "retry_times" not in raw:
        raw["retry_times"] = raw.get("retries")
    if "max_concurrency" not in raw and "batch_size" in raw:
        raw["max_concurrency"] = raw.get("batch_size")
    settings = dict(DEFAULT_AI_SETTINGS)
    for key in settings:
        if key in raw:
            settings[key] = raw[key]
    return settings


def normalize_app_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    cfg = deep_merge(DEFAULT_APP_CONFIG, raw or {})
    workflow = dict(cfg.get("workflow") or {})
    workflow["auto_queue_enabled"] = workflow.get("auto_queue_enabled", True) is not False
    workflow["global_auto_queue_enabled"] = workflow.get("global_auto_queue_enabled", True) is not False
    workflow["auto_queue_history"] = workflow.get("auto_queue_history", False) is True
    workflow["auto_queue_task_timeout_seconds"] = max(
        30,
        min(parse_int(workflow.get("auto_queue_task_timeout_seconds"), 180), 3600),
    )
    workflow["auto_submit_batch_size"] = max(
        1,
        min(parse_int(workflow.get("auto_submit_batch_size"), 12), 100),
    )
    workflow["auto_submit_flush_seconds"] = max(
        1,
        min(parse_int(workflow.get("auto_submit_flush_seconds"), 5), 60),
    )
    workflow["skip_short_original"] = workflow.get("skip_short_original", True) is not False
    workflow["min_original_chars"] = max(0, min(parse_int(workflow.get("min_original_chars"), 2000), 1000000))
    sources = workflow.get("auto_queue_sources")
    if isinstance(sources, str):
        sources = [item.strip() for item in re.split(r"[,，\s]+", sources) if item.strip()]
    elif not isinstance(sources, list):
        sources = list(DEFAULT_APP_CONFIG["workflow"]["auto_queue_sources"])
    workflow["auto_queue_sources"] = [clean_cell(item) for item in sources if clean_cell(item)]
    if not workflow["auto_queue_sources"]:
        workflow["auto_queue_sources"] = list(DEFAULT_APP_CONFIG["workflow"]["auto_queue_sources"])
    if BOOKID_FETCH_SOURCE not in workflow["auto_queue_sources"]:
        workflow["auto_queue_sources"].append(BOOKID_FETCH_SOURCE)
    cfg["workflow"] = workflow
    integrations = dict(cfg.get("integrations") or {})
    integrations["workbench_push_enabled"] = integrations.get("workbench_push_enabled", True) is not False
    integrations["bookid_fetch_enabled"] = integrations.get("bookid_fetch_enabled", False) is True
    integrations["bookid_fetch_url"] = clean_cell(integrations.get("bookid_fetch_url")) or DEFAULT_BOOKID_FETCH_URL
    integrations["bookid_fetch_interval_minutes"] = max(
        1,
        min(parse_int(integrations.get("bookid_fetch_interval_minutes"), 5), 1440),
    )
    integrations["bookid_fetch_platform_id"] = clean_cell(integrations.get("bookid_fetch_platform_id")) or "2"
    cfg["integrations"] = integrations
    cfg["ai"] = coerce_ai_settings(cfg.get("ai"))
    presets = []
    for index, item in enumerate(cfg.get("ai_presets") or [], start=1):
        if not isinstance(item, dict):
            continue
        preset = coerce_ai_settings(item)
        preset["id"] = clean_cell(item.get("id")) or f"preset_{index}"
        preset["name"] = clean_cell(item.get("name")) or preset["id"]
        presets.append(preset)
    cfg["ai_presets"] = presets
    assignments = dict(cfg.get("ai_assignments") or {})
    cfg["ai_assignments"] = {
        "classifier": clean_cell(assignments.get("classifier")) or "__current__",
        "rewrite": clean_cell(assignments.get("rewrite")) or "__current__",
        "sensitive_fix": clean_cell(assignments.get("sensitive_fix")) or "__current__",
    }
    rewrite = dict(cfg.get("rewrite") or {})
    rewrite["method_sequence"] = parse_method_sequence(rewrite.get("method_sequence")) or list(DEFAULT_APP_CONFIG["rewrite"]["method_sequence"])
    rewrite["ai_slot_methods"] = normalize_ai_slot_methods(rewrite.get("ai_slot_methods"))
    rewrite["strategy"] = normalize_rewrite_method(str(rewrite.get("strategy") or "")) or "instruction"
    cfg["rewrite"] = rewrite
    layout = dict(cfg.get("layout") or {})
    layout["smart"] = smart_layout.normalize_settings(layout.get("smart"))
    cfg["layout"] = layout
    storage = dict(cfg.get("storage") or {})
    storage["ai_folder_prefix"] = clean_cell(storage.get("ai_folder_prefix")) or "ai"
    storage["auto_cleanup_enabled"] = storage.get("auto_cleanup_enabled", True) is not False
    storage["cleanup_keep_days"] = max(1, min(parse_int(storage.get("cleanup_keep_days"), 3), 365))
    storage["cleanup_interval_days"] = max(1, min(parse_int(storage.get("cleanup_interval_days"), 3), 365))
    storage["cleanup_interval_hours"] = max(1, min(parse_int(storage.get("cleanup_interval_hours"), 1), 8760))
    cfg["storage"] = storage
    return cfg


def app_config() -> dict[str, Any]:
    if is_user_context():
        user_id = current_user_id()
        path = user_app_config_path(user_id)
        if not path.exists():
            write_json(path, normalize_app_config(read_json(CONFIG_APP, {}) or {}))
        return normalize_app_config(read_json(path, {}) or {})
    return normalize_app_config(read_json(CONFIG_APP, {}) or {})


def save_app_config(cfg: dict[str, Any]) -> dict[str, Any]:
    normalized = normalize_app_config(cfg)
    if is_user_context():
        write_json(user_app_config_path(current_user_id()), normalized)
    else:
        write_json(CONFIG_APP, normalized)
    owner_type, owner_id = current_owner_type_and_id()
    invalidate_task_list_cache({"owner_type": owner_type, "owner_id": owner_id})
    invalidate_queue_status_cache(owner_type, owner_id)
    return normalized


def public_app_config_for_current(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    data = copy.deepcopy(cfg if cfg is not None else app_config())
    if local_admin_global_view():
        return normalize_app_config(data)
    data = normalize_app_config(data)
    data.pop("integrations", None)
    workflow = dict(data.get("workflow") or {})
    sources = workflow.get("auto_queue_sources")
    if isinstance(sources, list):
        workflow["auto_queue_sources"] = [
            item for item in sources if clean_cell(item) not in {"workbench_push", BOOKID_FETCH_SOURCE}
        ]
    data["workflow"] = workflow
    return data


def set_auto_queue_enabled(enabled: bool) -> dict[str, Any]:
    cfg = app_config()
    workflow = dict(cfg.get("workflow") or {})
    workflow["auto_queue_enabled"] = bool(enabled)
    cfg["workflow"] = workflow
    return save_app_config(cfg)


def local_app_config() -> dict[str, Any]:
    return normalize_app_config(read_json(CONFIG_APP, {}) or {})


def set_global_auto_queue_enabled(enabled: bool) -> dict[str, Any]:
    cfg = local_app_config()
    workflow = dict(cfg.get("workflow") or {})
    workflow["global_auto_queue_enabled"] = bool(enabled)
    cfg["workflow"] = workflow
    write_json(CONFIG_APP, cfg)
    return cfg


def global_auto_queue_enabled() -> bool:
    workflow = dict(local_app_config().get("workflow") or {})
    return workflow.get("global_auto_queue_enabled", True) is not False


def owner_auto_queue_enabled(cfg: dict[str, Any] | None = None) -> bool:
    workflow = dict((cfg or app_config()).get("workflow") or {})
    return workflow.get("auto_queue_enabled", True) is not False


def effective_auto_queue_enabled(cfg: dict[str, Any] | None = None) -> bool:
    # The administrator's global gate is the deployment/maintenance safety
    # switch. Per-owner switches remain isolated underneath it.
    return global_auto_queue_enabled() and owner_auto_queue_enabled(cfg)


def current_request_has_global_queue_control() -> bool:
    return queue_control_scope() == "admin_global"


def queue_control_scope() -> str:
    ctx = current_access_context()
    if ctx.get("is_local_admin") and ctx.get("admin_impersonating"):
        return "impersonated_user"
    if clean_cell(ctx.get("owner_type")) == OWNER_USER:
        return "user"
    return "admin_global"


def normalize_work_form_state(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        value = {}
    return {
        "platform_id": clean_cell(value.get("platform_id")),
        "parse_mode": clean_cell(value.get("parse_mode")) or "smart",
        "column_preset_id": clean_cell(value.get("column_preset_id")),
        "column_order": clean_cell(value.get("column_order")) or "书籍ID,书名,推荐理由,男女频,标签,评级",
        "input_text": str(value.get("input_text") or ""),
        "last_process_job_id": clean_cell(value.get("last_process_job_id")),
        "updated_at": clean_cell(value.get("updated_at")),
    }


def work_form_state() -> dict[str, Any]:
    if is_user_context():
        path = user_work_form_path(current_user_id())
        if not path.exists():
            write_json(path, normalize_work_form_state({}))
        return normalize_work_form_state(read_json(path, {}) or {})
    return normalize_work_form_state(read_json(WORK_FORM_STATE, {}) or {})


def save_work_form_state(value: Any) -> dict[str, Any]:
    state = normalize_work_form_state(value)
    state["updated_at"] = now_iso()
    if is_user_context():
        write_json(user_work_form_path(current_user_id()), state)
    else:
        write_json(WORK_FORM_STATE, state)
    return state


def process_job_path(job_id: str) -> Path:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(job_id))
    return PROCESS_JOB_DIR / f"{safe_id}.json"


def process_job_file_lock_name(job_id: str) -> str:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(job_id))
    return f"process_job_{safe_id or 'unknown'}"


def process_job_stop_marker_path(job_id: str) -> Path:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(job_id))
    return PROCESS_JOB_STOP_DIR / f"{safe_id}.json"


def read_process_job_snapshot(job_id: str) -> dict[str, Any]:
    path = process_job_path(job_id)
    if not path.exists():
        return {}
    data = read_json(path, {}) or {}
    if not isinstance(data, dict):
        return {}
    data.setdefault("id", path.stem)
    return data


def read_process_job(job_id: str) -> dict[str, Any]:
    data = read_process_job_snapshot(job_id)
    return normalize_process_job_state(job_id, data) if data else {}


def write_process_job(job_id: str, data: dict[str, Any]) -> None:
    if process_job_stop_marker_path(job_id).exists():
        return
    data = dict(data or {})
    data["id"] = job_id
    timestamp = now_iso()
    data["updated_at"] = timestamp
    if clean_cell(data.get("status")) in {"running", "stopping"}:
        data["heartbeat_at"] = timestamp
        lease = dict(data.get("lease") or {})
        lease.update(
            {
                "owner_key": process_job_runtime_owner_key(data),
                "job_lock_name": process_job_file_lock_name(job_id),
                "pid": os.getpid(),
                "heartbeat_at": timestamp,
            }
        )
        data["lease"] = lease
    write_json(process_job_path(job_id), data)
    with PROCESS_INSTANCE_JOB_IDS_LOCK:
        if clean_cell(data.get("status")) in {"running", "stopping"} and not clean_cell(data.get("finished_at")):
            PROCESS_INSTANCE_JOB_IDS.add(job_id)
        else:
            PROCESS_INSTANCE_JOB_IDS.discard(job_id)
    update_process_job_index(job_id, data)


def touch_process_job(
    job_id: str,
    *,
    phase: str | None = None,
    active_submission_run_id: str | None = None,
    active_submission_group_id: str | None = None,
) -> bool:
    """Persist liveness while a job is blocked in a long-running child operation."""
    if not clean_cell(job_id) or process_job_stop_marker_path(job_id).exists():
        return False
    with FILE_LOCK:
        path = process_job_path(job_id)
        data = read_json(path, {}) or {}
        if not isinstance(data, dict) or clean_cell(data.get("status")) not in {"running", "stopping"}:
            return False
        timestamp = now_iso()
        data["updated_at"] = timestamp
        data["heartbeat_at"] = timestamp
        if phase is not None:
            data["phase"] = clean_cell(phase)
        if active_submission_run_id is not None:
            data["active_submission_run_id"] = clean_cell(active_submission_run_id)
        if active_submission_group_id is not None:
            data["active_submission_group_id"] = clean_cell(active_submission_group_id)
        lease = dict(data.get("lease") or {})
        lease.update(
            {
                "owner_key": process_job_runtime_owner_key(data),
                "job_lock_name": process_job_file_lock_name(job_id),
                "pid": os.getpid(),
                "heartbeat_at": timestamp,
            }
        )
        data["lease"] = lease
        write_json(path, data)
    return True


class ProcessJobHeartbeat:
    def __init__(self, job_id: str) -> None:
        self.job_id = clean_cell(job_id)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=max(1.0, PROCESS_JOB_HEARTBEAT_SECONDS + 1.0))

    def _run(self) -> None:
        while not self._stop.wait(PROCESS_JOB_HEARTBEAT_SECONDS):
            try:
                if not touch_process_job(self.job_id):
                    return
            except Exception as exc:
                append_system_log("process_job_heartbeat_failed", {"job_id": self.job_id, "error": str(exc)})


def mark_process_job_stop_requested(job_id: str) -> None:
    marker = process_job_stop_marker_path(job_id)
    if not clean_cell(job_id):
        return
    write_json(marker, {"job_id": clean_cell(job_id), "stopped_at": now_iso()})


def clear_process_owner_runtime(owner_key: str, job_id: str = "", *, replace_lock: bool = False) -> None:
    owner_key = clean_cell(owner_key) or process_owner_key()
    job_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(job_id))
    file_lock: CrossProcessFileLock | None = None
    job_file_lock: CrossProcessFileLock | None = None
    global ACTIVE_PROCESS_JOB_ID
    with PROCESS_JOB_LOCKS_LOCK:
        active_id = ACTIVE_PROCESS_JOB_IDS.get(owner_key, "")
        resolved_job_id = job_id or active_id
        if not job_id or active_id == job_id:
            ACTIVE_PROCESS_JOB_IDS.pop(owner_key, None)
            if replace_lock:
                PROCESS_JOB_LOCKS[owner_key] = threading.Lock()
        lock_item = ACTIVE_PROCESS_FILE_LOCKS.get(owner_key)
        if lock_item and (not job_id or lock_item[0] == job_id):
            _locked_job_id, file_lock = ACTIVE_PROCESS_FILE_LOCKS.pop(owner_key)
            resolved_job_id = resolved_job_id or _locked_job_id
        if resolved_job_id:
            job_file_lock = ACTIVE_PROCESS_JOB_FILE_LOCKS.pop(resolved_job_id, None)
        if not job_id or ACTIVE_PROCESS_JOB_ID == job_id:
            ACTIVE_PROCESS_JOB_ID = ""
    if file_lock is not None:
        try:
            file_lock.release()
        except Exception as exc:
            append_system_log("process_file_lock_release_failed", {"owner_key": owner_key, "job_id": job_id, "error": str(exc)})
    if job_file_lock is not None:
        try:
            job_file_lock.release()
        except Exception as exc:
            append_system_log("process_job_file_lock_release_failed", {"owner_key": owner_key, "job_id": job_id, "error": str(exc)})


def process_job_external_lock_held(data: dict[str, Any]) -> bool:
    """Check the exact job OS lock, never another job's owner-wide lock."""
    job_id = clean_cell(data.get("id"))
    lease = data.get("lease") if isinstance(data.get("lease"), dict) else {}
    lock_name = clean_cell(lease.get("job_lock_name")) or process_job_file_lock_name(job_id)
    probe = CrossProcessFileLock(lock_name)
    if probe.acquire():
        probe.release()
        return False
    return True


def process_job_is_active(job_id: str = "") -> bool:
    # Prefer the owner-scoped registry.  The legacy singleton lock is used by
    # task cleanup and must not make another owner's active job look stale.
    legacy_lock_active = False
    with PROCESS_JOB_LOCKS_LOCK:
        if job_id:
            owner_key = next((key for key, active_id in ACTIVE_PROCESS_JOB_IDS.items() if active_id == job_id), "")
            if not owner_key:
                legacy_lock_active = PROCESS_JOB_LOCK.locked() and ACTIVE_PROCESS_JOB_ID == job_id
        else:
            owner_key = process_owner_key()
            job_id = ACTIVE_PROCESS_JOB_IDS.get(owner_key, "")
            if not job_id:
                legacy_lock_active = PROCESS_JOB_LOCK.locked() and ACTIVE_PROCESS_JOB_ID != "task_cleanup"
                if not legacy_lock_active:
                    return False
                job_id = ACTIVE_PROCESS_JOB_ID
    data = read_json(process_job_path(job_id), {}) or {}
    if not isinstance(data, dict) or not data:
        if legacy_lock_active:
            return True
        if owner_key:
            clear_process_owner_runtime(owner_key, job_id, replace_lock=True)
        return False
    if clean_cell(data.get("status")) not in {"running", "stopping"} or clean_cell(data.get("finished_at")):
        if owner_key:
            clear_process_owner_runtime(owner_key, job_id, replace_lock=True)
        return False
    with PROCESS_INSTANCE_JOB_IDS_LOCK:
        written_by_current_process = job_id in PROCESS_INSTANCE_JOB_IDS
    if written_by_current_process:
        try:
            if time.time() - process_job_path(job_id).stat().st_mtime <= PROCESS_JOB_STALE_SECONDS:
                return True
        except OSError:
            pass
    if owner_key and ACTIVE_PROCESS_JOB_IDS.get(owner_key) == job_id:
        return True
    return process_job_external_lock_held(data)


def process_job_active_for_owner(owner_type: str, owner_id: str) -> bool:
    """Check the active registry for one task owner without crossing scopes."""
    owner_key = site_submit_owner_key(owner_type, owner_id)
    with PROCESS_JOB_LOCKS_LOCK:
        job_id = ACTIVE_PROCESS_JOB_IDS.get(owner_key, "")
    if job_id and process_job_is_active(job_id):
        return True
    wanted_owner = (clean_cell(owner_type), clean_cell(owner_id))
    ensure_process_job_index()
    with PROCESS_JOB_INDEX_LOCK:
        indexed_ids = set(PROCESS_JOB_OWNER_INDEX.get(wanted_owner, set()))
        indexed_ids.update(PROCESS_JOB_OWNER_INDEX.get(("mixed", ""), set()))
        candidate_ids = [
            indexed_id
            for indexed_id in indexed_ids
            if (entry := PROCESS_JOB_INDEX.get(indexed_id)) is not None
            if entry[4] in {"running", "stopping"}
        ]
    for indexed_id in candidate_ids:
        data = read_json(process_job_path(indexed_id), {}) or {}
        if not isinstance(data, dict):
            continue
        if process_job_owner(data) != wanted_owner:
            continue
        if clean_cell(data.get("status")) not in {"running", "stopping"} or clean_cell(data.get("finished_at")):
            continue
        if process_job_is_active(indexed_id):
            return True
    return False


def _release_stale_process_job_tasks(job: dict[str, Any], reason: str, error: str) -> int:
    released = 0
    queued_ids = job.get("queued_ids") if isinstance(job.get("queued_ids"), list) else []
    for item in queued_ids:
        book_id = safe_book_id(item)
        if not book_id:
            continue

        def release_if_incomplete(target_book_id: str) -> bool:
            meta = read_meta(target_book_id)
            if not meta:
                return False
            was_processing = clean_cell(meta.get("queue_status")) == "processing"
            if not was_processing and not task_needs_queue_processing(
                target_book_id,
                app_config(),
                auto_queue=False,
            ):
                return False
            meta["queue_status"] = "pending"
            meta["queue_last_release_reason"] = clean_cell(reason)
            meta["queue_last_release_at"] = now_iso()
            meta["queue_recovery_pending"] = True
            meta["queue_recovery_reason"] = clean_cell(reason) or "stale_process_job"
            meta.pop("queue_started_at", None)
            meta.pop("queue_lease_id", None)
            meta.pop("queue_lease_heartbeat_at", None)
            meta.pop("queue_lease_expires_at", None)
            if error:
                meta["queue_error"] = clean_cell(error)
            meta["updated_at"] = now_iso()
            write_meta(target_book_id, meta)
            append_log(
                target_book_id,
                "auto_queue_released_for_retry",
                {"reason": reason, "error": error, "one_shot_recovery": True},
            )
            return True

        if run_in_task_access_context(book_id, release_if_incomplete, book_id):
            released += 1
    return released


def infer_stale_process_job_terminal_outcome(job: dict[str, Any]) -> dict[str, Any]:
    """Recover a shell whose task work reached terminal state before final write."""
    ids = process_job_task_ids(job)
    if not ids:
        return {}
    completed: list[str] = []
    problems: list[str] = []
    for book_id in ids:
        meta = read_meta(book_id)
        if not meta:
            return {}

        def inspect_task(target_id: str) -> dict[str, Any]:
            current_meta = read_meta(target_id)
            cfg = app_config()
            summary = web_submit_summary(target_id, current_meta, cfg=site_submit_config_for_task(target_id, current_meta))
            needs_work = task_needs_queue_processing(target_id, cfg, auto_queue=False)
            problem = bool(
                summary.get("site_submit_failed_versions")
                or clean_cell(summary.get("site_submit_status")) == "unknown"
                or task_has_terminal_failure(target_id, current_meta, summary)
            )
            return {"needs_work": needs_work, "problem": problem}

        state = run_in_task_access_context(book_id, inspect_task, book_id)
        if state.get("needs_work"):
            return {}
        completed.append(book_id)
        if state.get("problem"):
            problems.append(book_id)
    steps = [dict(item) for item in normalize_items(job.get("steps")) if isinstance(item, dict)]
    has_terminal_step = any(
        clean_cell(item.get("type")) in {"submit", "complete", "queue"}
        and clean_cell(item.get("status")) in {"done", "partial", "completed"}
        for item in steps
    )
    if not has_terminal_step and not completed:
        return {}
    return {
        "status": "partial" if problems else "done",
        "completed_ids": completed,
        "problem_ids": problems,
        "result": {
            "recovered_from_terminal_steps": True,
            "completed": len(completed),
            "problems": len(problems),
            "completed_ids": completed,
            "problem_ids": problems,
        },
    }


def normalize_process_job_state(job_id: str, data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    data.setdefault("id", job_id)
    status = clean_cell(data.get("status"))
    # The owner-scoped OS lock is authoritative across service processes.  If
    # it is gone, the worker cannot still be alive even when its last heartbeat
    # is recent (for example, immediately after a forced service restart).
    if status in {"running", "stopping"} and not process_job_is_active(job_id):
        data = dict(data)
        terminal = infer_stale_process_job_terminal_outcome(data) if status == "running" else {}
        next_status = clean_cell(terminal.get("status")) or ("stopped" if status == "stopping" else "failed")
        message = (
            "业务步骤已全部完成，已根据任务最终状态补写作业终态。"
            if terminal
            else "处理任务停止请求已超时，已自动收尾。"
            if status == "stopping"
            else "处理任务已中断，后台没有继续运行。请重新点击处理。"
        )
        data["status"] = next_status
        data["finished_at"] = data.get("finished_at") or now_iso()
        data["error"] = "" if next_status in {"done", "partial", "stopped"} else (data.get("error") or message)
        if terminal:
            data["result"] = terminal.get("result")
            released = 0
        else:
            released = _release_stale_process_job_tasks(data, "stale_process_job", message)
        if released:
            try:
                previous_released = int(data.get("released_processing_count") or 0)
            except Exception:
                previous_released = 0
            data["released_processing_count"] = max(previous_released, released)
        steps = data.get("steps") if isinstance(data.get("steps"), list) else []
        if not steps or steps[-1].get("type") not in {"stale", "recovered_terminal"}:
            steps.append(
                {
                    "type": "recovered_terminal" if terminal else "stale",
                    "status": next_status,
                    "message": message,
                    "time": now_iso(),
                }
            )
        data["steps"] = steps
        write_process_job(job_id, data)
        owner_type, owner_id = process_job_owner(data)
        if owner_type in {OWNER_LOCAL, OWNER_SYSTEM, OWNER_USER}:
            clear_process_owner_runtime(site_submit_owner_key(owner_type, owner_id), job_id, replace_lock=True)
    return data


def latest_process_jobs(limit: int = 1) -> list[dict[str, Any]]:
    limit = max(1, min(parse_int(limit, 1), 20))
    ensure_process_job_index()
    current_type, current_id = current_owner_type_and_id()
    with PROCESS_JOB_INDEX_LOCK:
        if current_type == OWNER_USER:
            candidate_ids = set(PROCESS_JOB_OWNER_INDEX.get((OWNER_USER, current_id), set()))
        else:
            candidate_ids = {
                job_id
                for (owner_type, _owner_id), job_ids in PROCESS_JOB_OWNER_INDEX.items()
                if owner_type in {OWNER_LOCAL, OWNER_SYSTEM}
                for job_id in job_ids
            }
        candidate_ids.update(PROCESS_JOB_OWNER_INDEX.get(("mixed", ""), set()))
        candidates = [
            (entry[0], job_id, entry[2], entry[3])
            for job_id in candidate_ids
            if (entry := PROCESS_JOB_INDEX.get(job_id)) is not None
        ]
    candidates.sort(key=lambda item: item[0], reverse=True)
    rows: list[dict[str, Any]] = []
    missing_ids: list[str] = []
    for _mtime_ns, job_id, indexed_owner_type, _indexed_owner_id in candidates:
        path = process_job_path(job_id)
        if not path.exists():
            missing_ids.append(job_id)
            continue
        data = read_json(path, {}) or {}
        if not isinstance(data, dict):
            continue
        if indexed_owner_type == "mixed" and not process_job_matches_current_control_scope(data):
            continue
        data.setdefault("id", job_id)
        rows.append(data)
        if len(rows) >= limit:
            break
    if missing_ids:
        for job_id in missing_ids:
            remove_process_job_index(job_id)
    return rows


def repair_stale_process_jobs(
    candidate_ids: list[str] | None = None,
    *,
    include_all_owners: bool = False,
) -> dict[str, Any]:
    checked = 0
    changed_ids: list[str] = []
    recovered_tasks = 0
    if candidate_ids is None:
        # Only live jobs and failed jobs can require this repair. Re-reading
        # every completed historical job on each maintenance pass is costly.
        ensure_process_job_index()
        with PROCESS_JOB_INDEX_LOCK:
            paths = [
                process_job_path(job_id)
                for job_id, entry in PROCESS_JOB_INDEX.items()
                if entry[4] in {"running", "stopping", "failed"}
            ]
    else:
        paths = []
        for item in candidate_ids:
            safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(item))
            if safe_id:
                paths.append(process_job_path(safe_id))
    seen: set[Path] = set()
    for path in paths:
        if path in seen or not path.exists():
            continue
        seen.add(path)
        before = read_json(path, {}) or {}
        if not isinstance(before, dict):
            continue
        if not include_all_owners and not process_job_visible_to_current(before):
            continue
        checked += 1
        before_status = clean_cell(before.get("status"))
        after = normalize_process_job_state(path.stem, before)
        after_status = clean_cell(after.get("status"))
        if before_status in {"running", "stopping"} and after_status not in {"running", "stopping"}:
            changed_ids.append(path.stem)
        # Transitional recovery for jobs that an older service instance
        # already marked stale before one-shot task recovery was introduced.
        # Limit it to a recent, explicit stale termination and stamp the job so
        # historical failures can never be swept into the live queue.
        steps = after.get("steps") if isinstance(after.get("steps"), list) else []
        finished_at = parse_task_datetime(after.get("finished_at"))
        recent_stale = bool(
            finished_at
            and 0 <= (dt.datetime.now() - finished_at).total_seconds() <= 30 * 60
            and steps
            and clean_cell(steps[-1].get("type")) == "stale"
        )
        if (
            after_status == "failed"
            and recent_stale
            and clean_cell(after.get("stale_recovery_scan_version")) != "2026-09-17-v1"
        ):
            released = _release_stale_process_job_tasks(
                after,
                "stale_process_job_recovery",
                clean_cell(after.get("error")) or "处理任务已中断，未完成阶段已恢复。",
            )
            after = dict(after)
            after["stale_recovery_scan_version"] = "2026-09-17-v1"
            after["stale_recovery_scanned_at"] = now_iso()
            if released:
                after["released_processing_count"] = max(
                    parse_int(after.get("released_processing_count"), 0),
                    released,
                )
                recovered_tasks += released
            write_process_job(path.stem, after)
    if changed_ids:
        append_system_log("stale_process_jobs_repaired", {"count": len(changed_ids), "ids": changed_ids[:100]})
    if recovered_tasks:
        append_system_log("stale_process_tasks_recovered", {"count": recovered_tasks})
    return {
        "checked": checked,
        "changed": len(changed_ids),
        "ids": changed_ids,
        "recovered_tasks": recovered_tasks,
    }


def process_job_task_ids(job: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    for item in normalize_items(job.get("queued_ids")):
        book_id = safe_book_id(item)
        if book_id and book_id not in ids:
            ids.append(book_id)
    steps = job.get("steps") if isinstance(job.get("steps"), list) else []
    for step in steps:
        if not isinstance(step, dict):
            continue
        book_id = safe_book_id(step.get("book_id"))
        if book_id and book_id not in ids:
            ids.append(book_id)
    result = job.get("result") if isinstance(job.get("result"), dict) else {}
    for item in normalize_items(result.get("failed")):
        if not isinstance(item, dict):
            continue
        book_id = safe_book_id(item.get("book_id"))
        if book_id and book_id not in ids:
            ids.append(book_id)
    return ids


def process_job_owner(job: dict[str, Any]) -> tuple[str, str]:
    owner_type = clean_cell(job.get("owner_type"))
    owner_id = clean_cell(job.get("owner_id"))
    if owner_type in {OWNER_LOCAL, OWNER_SYSTEM, OWNER_USER}:
        if owner_type == OWNER_LOCAL:
            return OWNER_LOCAL, owner_id or LOCAL_ADMIN_ID
        if owner_type == OWNER_SYSTEM:
            return OWNER_SYSTEM, owner_id or SYSTEM_OWNER_ID
        return OWNER_USER, owner_id
    owners: list[tuple[str, str]] = []
    for book_id in process_job_task_ids(job):
        meta = read_meta(book_id)
        if not meta:
            continue
        owner = task_owner_from_meta(meta)
        if owner not in owners:
            owners.append(owner)
    if len(owners) == 1:
        return owners[0]
    if owners:
        return "mixed", ""
    return (OWNER_SYSTEM, SYSTEM_OWNER_ID) if clean_cell(job.get("trigger")) == "workbench_push" else (OWNER_LOCAL, LOCAL_ADMIN_ID)


def current_process_owner_matches(owner_type: str, owner_id: str) -> bool:
    current_type, current_id = current_owner_type_and_id()
    owner_type = clean_cell(owner_type)
    owner_id = clean_cell(owner_id)
    if current_type == OWNER_USER:
        return owner_type == OWNER_USER and owner_id == current_id
    return owner_type in {OWNER_LOCAL, OWNER_SYSTEM}


def process_job_task_owners(job: dict[str, Any]) -> list[tuple[str, str]]:
    owners: list[tuple[str, str]] = []
    for book_id in process_job_task_ids(job):
        owner = task_owner_from_meta(read_meta(book_id))
        if owner not in owners:
            owners.append(owner)
    return owners


def process_job_visible_task_ids(job: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    for book_id in process_job_task_ids(job):
        meta = read_meta(book_id)
        if meta and task_visible_to_current(meta) and book_id not in ids:
            ids.append(book_id)
    return ids


def process_job_visible_to_current(job: dict[str, Any]) -> bool:
    return process_job_matches_current_control_scope(job)


def process_job_matches_current_control_scope(job: dict[str, Any]) -> bool:
    owner_type, owner_id = process_job_owner(job)
    if owner_type == "mixed":
        owners = process_job_task_owners(job)
        return bool(owners) and all(current_process_owner_matches(item_type, item_id) for item_type, item_id in owners)
    return current_process_owner_matches(owner_type, owner_id)


def process_job_index_entry(job_id: str, job: dict[str, Any]) -> tuple[int, int, str, str, str]:
    path = process_job_path(job_id)
    try:
        stat = path.stat()
        mtime_ns = int(stat.st_mtime_ns)
        size = int(stat.st_size)
    except OSError:
        mtime_ns = time.time_ns()
        size = 0
    owner_type, owner_id = process_job_owner(job)
    return mtime_ns, size, owner_type, owner_id, clean_cell(job.get("status"))


def update_process_job_index(job_id: str, job: dict[str, Any]) -> None:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(job_id))
    if not safe_id or not isinstance(job, dict):
        return
    entry = process_job_index_entry(safe_id, job)
    with PROCESS_JOB_INDEX_LOCK:
        previous = PROCESS_JOB_INDEX.get(safe_id)
        if previous:
            previous_key = (previous[2], previous[3])
            previous_ids = PROCESS_JOB_OWNER_INDEX.get(previous_key)
            if previous_ids:
                previous_ids.discard(safe_id)
                if not previous_ids:
                    PROCESS_JOB_OWNER_INDEX.pop(previous_key, None)
        PROCESS_JOB_INDEX[safe_id] = entry
        PROCESS_JOB_OWNER_INDEX.setdefault((entry[2], entry[3]), set()).add(safe_id)
        if PROCESS_JOB_INDEX_BUILDING:
            PROCESS_JOB_INDEX_PENDING[safe_id] = entry


def remove_process_job_index(job_id: str) -> None:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(job_id))
    if not safe_id:
        return
    with PROCESS_INSTANCE_JOB_IDS_LOCK:
        PROCESS_INSTANCE_JOB_IDS.discard(safe_id)
    with PROCESS_JOB_INDEX_LOCK:
        previous = PROCESS_JOB_INDEX.pop(safe_id, None)
        if previous:
            previous_key = (previous[2], previous[3])
            previous_ids = PROCESS_JOB_OWNER_INDEX.get(previous_key)
            if previous_ids:
                previous_ids.discard(safe_id)
                if not previous_ids:
                    PROCESS_JOB_OWNER_INDEX.pop(previous_key, None)
        if PROCESS_JOB_INDEX_BUILDING:
            PROCESS_JOB_INDEX_PENDING[safe_id] = None


def rebuild_process_job_index(*, force: bool = True) -> dict[str, int]:
    """Build off-lock and merge writes made while the directory was scanned."""
    global PROCESS_JOB_INDEX_READY, PROCESS_JOB_INDEX_BUILDING
    with PROCESS_JOB_INDEX_BUILD_LOCK:
        with PROCESS_JOB_INDEX_LOCK:
            if not force and PROCESS_JOB_INDEX_READY:
                return {"indexed": len(PROCESS_JOB_INDEX), "invalid": 0}
            PROCESS_JOB_INDEX_BUILDING = True
            PROCESS_JOB_INDEX_PENDING.clear()
        entries: dict[str, tuple[int, int, str, str, str]] = {}
        invalid = 0
        try:
            for path in PROCESS_JOB_DIR.glob("*.json"):
                if not path.is_file():
                    continue
                data = read_json(path, {}) or {}
                if not isinstance(data, dict):
                    invalid += 1
                    continue
                entries[path.stem] = process_job_index_entry(path.stem, data)
            with PROCESS_JOB_INDEX_LOCK:
                for job_id, entry in PROCESS_JOB_INDEX_PENDING.items():
                    if entry is None:
                        entries.pop(job_id, None)
                    else:
                        entries[job_id] = entry
                owner_entries: dict[tuple[str, str], set[str]] = {}
                for job_id, entry in entries.items():
                    owner_entries.setdefault((entry[2], entry[3]), set()).add(job_id)
                PROCESS_JOB_INDEX.clear()
                PROCESS_JOB_INDEX.update(entries)
                PROCESS_JOB_OWNER_INDEX.clear()
                PROCESS_JOB_OWNER_INDEX.update(owner_entries)
                PROCESS_JOB_INDEX_READY = True
                PROCESS_JOB_INDEX_BUILDING = False
                PROCESS_JOB_INDEX_PENDING.clear()
            return {"indexed": len(entries), "invalid": invalid}
        finally:
            with PROCESS_JOB_INDEX_LOCK:
                PROCESS_JOB_INDEX_BUILDING = False
                PROCESS_JOB_INDEX_PENDING.clear()


def ensure_process_job_index() -> None:
    with PROCESS_JOB_INDEX_LOCK:
        ready = PROCESS_JOB_INDEX_READY
    if not ready:
        rebuild_process_job_index(force=False)


def process_job_public_for_current(job: dict[str, Any]) -> dict[str, Any]:
    if not job:
        return {}
    if process_job_matches_current_control_scope(job):
        public_job = copy.deepcopy(job)
        lease = public_job.get("lease") if isinstance(public_job.get("lease"), dict) else {}
        lease.pop("instance_id", None)
        return public_job
    return {}


def latest_process_job_summary() -> dict[str, Any]:
    rows = latest_process_jobs(1)
    if not rows:
        return {}
    data = rows[0]
    return {
        "id": data.get("id", ""),
        "status": data.get("status", ""),
        "trigger": data.get("trigger", ""),
        "updated_at": data.get("updated_at", ""),
        "started_at": data.get("started_at", ""),
        "finished_at": data.get("finished_at", ""),
        "error": data.get("error", ""),
    }



def append_process_job_step(job_id: str, step: dict[str, Any]) -> None:
    if process_job_stop_marker_path(job_id).exists():
        return
    with FILE_LOCK:
        job = read_process_job(job_id)
        if not job:
            return
        steps = job.get("steps") if isinstance(job.get("steps"), list) else []
        raw_step = dict(step or {})
        queued_ids = [
            safe_book_id(item)
            for item in normalize_items(raw_step.pop("_queued_ids", []))
            if safe_book_id(item)
        ]
        if queued_ids:
            existing_ids = [
                safe_book_id(item)
                for item in normalize_items(job.get("queued_ids"))
                if safe_book_id(item)
            ]
            job["queued_ids"] = list(dict.fromkeys([*existing_ids, *queued_ids]))
        item = {**raw_step, "time": now_iso()}
        steps.append(item)
        job["steps"] = steps
        job["status"] = job.get("status") or "running"
        write_process_job(job_id, job)
    append_realtime_event("process_step", {"job_id": job_id, **item})


def process_stop_requested(job_id: str) -> bool:
    job_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(job_id))
    if not job_id:
        return False
    if process_job_stop_marker_path(job_id).exists():
        return True
    with PROCESS_CONTROL_LOCK:
        event = PROCESS_STOP_EVENTS.get(job_id)
        if event and event.is_set():
            return True
    data = read_json(process_job_path(job_id), {}) or {}
    if not isinstance(data, dict):
        return False
    return clean_cell(data.get("status")) in {"stopping", "stopped"}


def find_latest_active_process_job_id() -> str:
    active_id = current_process_job_id()
    if active_id:
        return active_id
    for job in latest_process_jobs(20):
        job_id = clean_cell(job.get("id"))
        if (
            job_id
            and clean_cell(job.get("status")) in {"running", "stopping"}
            and process_job_matches_current_control_scope(job)
            and process_job_is_active(job_id)
        ):
            return job_id
    return ""


def self_heal_current_owner_process_jobs() -> dict[str, Any]:
    """Remove owner-scoped stopping shells left after a previous process died."""
    current_owner = current_owner_type_and_id()
    legacy_result = self_heal_legacy_user_queue()
    released_total = int(legacy_result.get("released") or 0) if current_owner == (OWNER_USER, LEGACY_USER_QUEUE_OWNER_ID) else 0
    checked = 0
    cleaned: list[str] = []
    ensure_process_job_index()
    with PROCESS_JOB_INDEX_LOCK:
        if current_owner[0] == OWNER_USER:
            indexed_ids = set(PROCESS_JOB_OWNER_INDEX.get(current_owner, set()))
        else:
            indexed_ids = {
                job_id
                for (owner_type, _owner_id), job_ids in PROCESS_JOB_OWNER_INDEX.items()
                if owner_type in {OWNER_LOCAL, OWNER_SYSTEM}
                for job_id in job_ids
            }
        indexed_ids.update(PROCESS_JOB_OWNER_INDEX.get(("mixed", ""), set()))
        candidate_ids = [
            job_id
            for job_id in indexed_ids
            if (entry := PROCESS_JOB_INDEX.get(job_id)) is not None
            if entry[4] == "stopping"
        ]
    for job_id in candidate_ids:
        path = process_job_path(job_id)
        if not path.exists():
            remove_process_job_index(job_id)
            continue
        job = read_json(path, {}) or {}
        if not isinstance(job, dict) or not process_job_matches_current_control_scope(job):
            continue
        checked += 1
        if clean_cell(job.get("status")) != "stopping" or not clean_cell(job.get("finished_at")):
            continue
        owner_key = process_job_runtime_owner_key(job)
        queued_ids = job.get("queued_ids") if isinstance(job.get("queued_ids"), list) else []
        released = release_processing_tasks_for_retry("stale_process_job", "处理队列已收尾，可重新处理。", queued_ids)
        released_total += released
        clear_process_owner_runtime(owner_key, path.stem, replace_lock=True)
        mark_process_job_stop_requested(path.stem)
        safe_unlink(path, PROCESS_JOB_DIR)
        remove_process_job_index(path.stem)
        cleaned.append(path.stem)
        append_system_log("stopping_process_job_shell_self_healed", {"job_id": path.stem, "released": released, "owner_key": owner_key})
    return {"checked": checked, "cleaned": cleaned, "count": len(cleaned), "released": released_total}


LEGACY_USER_QUEUE_ID = "queue_1787794594691_1591e6ea"
LEGACY_USER_QUEUE_OWNER_ID = "user_786a5f2e"


def self_heal_legacy_user_queue() -> dict[str, Any]:
    """Retire the known stale user queue without deleting any task content."""
    path = process_job_path(LEGACY_USER_QUEUE_ID)
    if not path.exists():
        return {"cleaned": False, "job_id": LEGACY_USER_QUEUE_ID}
    job = read_json(path, {}) or {}
    if not isinstance(job, dict):
        job = {}
    # This historical shell predates owner fields.  The exact queue id is a
    # known user-owned fixture; only an explicitly recorded different owner
    # prevents cleanup.
    raw_owner_type = clean_cell(job.get("owner_type"))
    raw_owner_id = clean_cell(job.get("owner_id"))
    if raw_owner_type or raw_owner_id:
        if raw_owner_type != OWNER_USER or raw_owner_id != LEGACY_USER_QUEUE_OWNER_ID:
            return {"cleaned": False, "job_id": LEGACY_USER_QUEUE_ID}
    token = CURRENT_ACCESS_CONTEXT.set(
        {
            "mode": "portal",
            "owner_type": OWNER_USER,
            "owner_id": LEGACY_USER_QUEUE_OWNER_ID,
            "user_id": LEGACY_USER_QUEUE_OWNER_ID,
            "is_local_admin": False,
        }
    )
    try:
        queued_ids = job.get("queued_ids") if isinstance(job.get("queued_ids"), list) else []
        released = release_processing_tasks_for_retry(
            "legacy_process_job_cleanup", "旧处理队列已清理，可重新提交。", queued_ids
        )
    finally:
        CURRENT_ACCESS_CONTEXT.reset(token)
    mark_process_job_stop_requested(LEGACY_USER_QUEUE_ID)
    clear_process_owner_runtime(
        site_submit_owner_key(OWNER_USER, LEGACY_USER_QUEUE_OWNER_ID),
        LEGACY_USER_QUEUE_ID,
        replace_lock=True,
    )
    safe_unlink(path, PROCESS_JOB_DIR)
    remove_process_job_index(LEGACY_USER_QUEUE_ID)
    append_system_log(
        "legacy_user_process_job_shell_cleaned",
        {"job_id": LEGACY_USER_QUEUE_ID, "owner_id": LEGACY_USER_QUEUE_OWNER_ID, "released": released},
    )
    return {"cleaned": True, "job_id": LEGACY_USER_QUEUE_ID, "released": released}


def release_processing_tasks_for_retry(reason: str, error: str = "", ids: list[str] | None = None) -> int:
    released = 0
    source_ids = [
        safe_book_id(item)
        for item in (ids or visible_task_ids())
    ]
    for book_id in source_ids:
        if not book_id:
            continue
        if ids is not None and not task_visible_to_current(read_meta(book_id)):
            continue
        meta = read_meta(book_id)
        if clean_cell(meta.get("queue_status")) != "processing":
            continue
        release_queued_task_for_retry(book_id, reason, error)
        released += 1
    return released


def active_process_job_ids_for_current_scope(limit: int = 50) -> list[str]:
    ids: list[str] = []
    active_id = current_process_job_id()
    if active_id:
        ids.append(active_id)
    for job in latest_process_jobs(limit):
        job_id = clean_cell(job.get("id"))
        if not job_id or job_id in ids:
            continue
        if clean_cell(job.get("status")) in {"running", "stopping"} and process_job_matches_current_control_scope(job):
            ids.append(job_id)
    return ids


def process_job_runtime_owner_key(job: dict[str, Any] | None = None) -> str:
    if isinstance(job, dict) and job:
        owner_type, owner_id = process_job_owner(job)
        if owner_type in {OWNER_LOCAL, OWNER_SYSTEM, OWNER_USER}:
            return site_submit_owner_key(owner_type, owner_id)
    return process_owner_key()


def delete_process_job_shell(job_id: str, reason: str = "manual_stop") -> dict[str, Any]:
    job_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(job_id))
    if not job_id:
        return {"deleted": False, "job_id": "", "released": 0, "job": {}}
    path = process_job_path(job_id)
    job = read_json(path, {}) or {}
    if not isinstance(job, dict):
        job = {}
    if job and not process_job_matches_current_control_scope(job):
        return {"deleted": False, "foreign": True, "job_id": job_id, "released": 0, "job": job}
    with PROCESS_CONTROL_LOCK:
        PROCESS_STOP_EVENTS.setdefault(job_id, threading.Event()).set()
    mark_process_job_stop_requested(job_id)
    queued_ids = job.get("queued_ids") if isinstance(job.get("queued_ids"), list) else None
    released = release_processing_tasks_for_retry(reason, "任务已手动停止。", queued_ids)
    clear_process_owner_runtime(process_job_runtime_owner_key(job), job_id, replace_lock=True)
    deleted = False
    if path.exists():
        safe_unlink(path, PROCESS_JOB_DIR)
        remove_process_job_index(job_id)
        deleted = True
    append_system_log(
        "process_job_shell_deleted",
        {
            "job_id": job_id,
            "reason": reason,
            "deleted": deleted,
            "released": released,
            "owner_key": process_job_runtime_owner_key(job),
        },
    )
    return {"deleted": deleted, "job_id": job_id, "released": released, "job": job}


def mark_process_job_stopped(job_id: str, released: int = 0, message: str = "") -> dict[str, Any]:
    job_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(job_id))
    if not job_id:
        return {}
    job = read_json(process_job_path(job_id), {}) or {}
    if not isinstance(job, dict):
        job = {}
    steps = job.get("steps") if isinstance(job.get("steps"), list) else []
    steps.append(
        {
            "type": "control",
            "status": "stopped",
            "message": message or f"任务已手动停止，已退回 {released} 个正在处理的任务。",
            "time": now_iso(),
        }
    )
    job["id"] = job_id
    job["status"] = "stopped"
    job["finished_at"] = now_iso()
    job["stop_requested_at"] = job.get("stop_requested_at") or now_iso()
    job["released_processing_count"] = released
    job["steps"] = steps
    if not isinstance(job.get("result"), dict):
        job["result"] = {"stopped": True, "released_processing_count": released}
    else:
        job["result"]["stopped"] = True
        job["result"]["released_processing_count"] = released
    write_process_job(job_id, job)
    return job


def stop_process_job(req: ProcessStopRequest) -> dict[str, Any]:
    heal_result = self_heal_current_owner_process_jobs()
    requested_job_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(req.job_id))
    owner_enabled = owner_auto_queue_enabled()
    if req.pause_auto_queue:
        if current_request_has_global_queue_control():
            set_global_auto_queue_enabled(False)
        set_auto_queue_enabled(False)
        owner_enabled = False
    job_ids: list[str] = []
    ignored_job_id = ""
    if requested_job_id:
        job_for_access = read_json(process_job_path(requested_job_id), {}) or {}
        if isinstance(job_for_access, dict) and job_for_access:
            if process_job_matches_current_control_scope(job_for_access):
                job_ids.append(requested_job_id)
            else:
                ignored_job_id = requested_job_id
        else:
            clear_process_owner_runtime(process_owner_key(), requested_job_id, replace_lock=True)
    for item in active_process_job_ids_for_current_scope():
        if item not in job_ids:
            job_ids.append(item)
    released = int(heal_result.get("released") or 0)
    deleted_job_ids: list[str] = []
    last_job: dict[str, Any] = {}
    for item in job_ids:
        result = delete_process_job_shell(item, "manual_stop")
        if result.get("foreign"):
            ignored_job_id = clean_cell(result.get("job_id"))
            continue
        released += int(result.get("released") or 0)
        if result.get("deleted"):
            deleted_job_ids.append(clean_cell(result.get("job_id")))
        if isinstance(result.get("job"), dict) and result.get("job"):
            last_job = dict(result.get("job") or {})
    if not job_ids:
        released = release_processing_tasks_for_retry("manual_stop", "任务已手动停止。")
    job_id = job_ids[0] if job_ids else ("" if ignored_job_id else requested_job_id)
    synthetic_job = {
        "id": job_id,
        "status": "stopped",
        "finished_at": now_iso(),
        "released_processing_count": released,
        "steps": [
            {
                "type": "control",
                "status": "stopped",
                "message": f"已暂停当前账号全自动，并清理 {len(deleted_job_ids)} 个处理队列任务；{released} 个处理中任务已退回待处理。",
                "time": now_iso(),
            }
        ],
        "result": {"stopped": True, "deleted_job_ids": deleted_job_ids, "released_processing_count": released},
        "error": "",
    }
    if last_job:
        synthetic_job["trigger"] = clean_cell(last_job.get("trigger"))
        synthetic_job["owner_type"] = clean_cell(last_job.get("owner_type"))
        synthetic_job["owner_id"] = clean_cell(last_job.get("owner_id"))
    return {
        "ok": True,
        "status": "stopped" if job_id or released or req.pause_auto_queue else "idle",
        "job_id": job_id,
        "scope": "owner",
        "auto_queue_enabled": effective_auto_queue_enabled(),
        "owner_auto_queue_enabled": owner_enabled,
        "global_auto_queue_enabled": global_auto_queue_enabled(),
        "released_processing_count": released,
        "deleted_job_ids": deleted_job_ids,
        "ignored_job_id": ignored_job_id,
        "job": synthetic_job if job_id or released or deleted_job_ids else {},
    }


def start_process_job(req: ProcessRequest) -> dict[str, Any]:
    wait_for_startup_recovery()
    owner_key = process_owner_key()
    request_id = clean_cell(req.request_id)
    fingerprint = ""
    if request_id:
        payload = {
            "platform_id": req.platform_id,
            "input_text": req.input_text,
            "parse_mode": req.parse_mode,
            "column_preset_id": req.column_preset_id,
            "column_order": req.column_order,
            "max_txt": req.max_txt,
            "ai_count": req.ai_count,
        }
        fingerprint = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        request_key = hashlib.sha256((owner_key + "|" + request_id).encode("utf-8")).hexdigest()[:32]
        job_id = "job_req_" + request_key
        previous = read_json(process_job_path(job_id), {}) or {}
        if isinstance(previous, dict) and previous:
            if clean_cell(previous.get("request_fingerprint")) != fingerprint:
                raise HTTPException(status_code=409, detail="同一请求标识对应了不同内容，请重新提交。")
            if not process_job_matches_current_control_scope(previous):
                raise HTTPException(status_code=403, detail="无权访问该处理任务")
            return read_process_job(job_id)
    else:
        job_id = f"job_{int(time.time() * 1000)}_{hashlib.md5((req.input_text + req.platform_id).encode('utf-8')).hexdigest()[:8]}"
    schedule_runtime_state_migration()
    process_lock = process_job_lock_for_owner(owner_key)
    if not process_lock.acquire(blocking=False):
        raise ProcessBusyError(ACTIVE_PROCESS_JOB_IDS.get(owner_key, ""))
    process_file_lock = CrossProcessFileLock(f"process_{owner_key}")
    if not process_file_lock.acquire():
        process_lock.release()
        raise ProcessBusyError("")
    if request_id:
        previous = read_json(process_job_path(job_id), {}) or {}
        if isinstance(previous, dict) and previous:
            process_file_lock.release()
            process_lock.release()
            if clean_cell(previous.get("request_fingerprint")) != fingerprint:
                raise HTTPException(status_code=409, detail="同一请求标识对应了不同内容，请重新提交。")
            if not process_job_matches_current_control_scope(previous):
                raise HTTPException(status_code=403, detail="无权访问该处理任务")
            return read_process_job(job_id)
    process_job_file_lock = CrossProcessFileLock(process_job_file_lock_name(job_id))
    if not process_job_file_lock.acquire():
        process_file_lock.release()
        process_lock.release()
        raise ProcessBusyError("")
    with PROCESS_JOB_LOCKS_LOCK:
        ACTIVE_PROCESS_JOB_IDS[owner_key] = job_id
        ACTIVE_PROCESS_FILE_LOCKS[owner_key] = (job_id, process_file_lock)
        ACTIVE_PROCESS_JOB_FILE_LOCKS[job_id] = process_job_file_lock
    if owner_key == process_owner_key():
        global ACTIVE_PROCESS_JOB_ID
        ACTIVE_PROCESS_JOB_ID = job_id
    owner_type, owner_id = current_owner_type_and_id()
    try:
        save_work_form_state(
            {
                "platform_id": req.platform_id,
                "parse_mode": req.parse_mode,
                "column_preset_id": req.column_preset_id,
                "column_order": req.column_order,
                "input_text": req.input_text,
                "last_process_job_id": job_id,
            }
        )
        write_process_job(
            job_id,
            {
                "status": "running",
                "owner_type": owner_type,
                "owner_id": owner_id,
                "request_fingerprint": fingerprint,
                "started_at": now_iso(),
                "steps": [
                    {
                        "type": "start",
                        "status": "running",
                        "message": "处理任务已启动。",
                        "time": now_iso(),
                    }
                ],
                "result": None,
                "error": "",
            },
        )
        invalidate_queue_status_cache(owner_type, owner_id)
    except Exception:
        clear_process_owner_runtime(owner_key, job_id)
        try:
            process_lock.release()
        except RuntimeError:
            pass
        raise

    job_access_context = current_access_context()

    def runner() -> None:
        global ACTIVE_PROCESS_JOB_ID
        access_token = CURRENT_ACCESS_CONTEXT.set(job_access_context)
        heartbeat = ProcessJobHeartbeat(job_id)
        heartbeat.start()
        try:
            def guarded_progress(step: dict[str, Any]) -> None:
                if process_stop_requested(job_id):
                    raise ProcessStoppedError("任务已手动停止")
                append_process_job_step(job_id, step)

            result = process_batch(req, progress=guarded_progress)
            if process_stop_requested(job_id):
                raise ProcessStoppedError("任务已手动停止")
            job = read_process_job(job_id)
            job["status"] = "done"
            job["finished_at"] = now_iso()
            job["error"] = ""
            job["result"] = result
            job["steps"] = result.get("steps") or job.get("steps") or []
            write_process_job(job_id, job)
        except ProcessStoppedError as exc:
            release_processing_tasks_for_retry("manual_stop", str(exc))
            mark_process_job_stopped(job_id, message=str(exc) or "任务已手动停止。")
        except Exception as exc:
            append_process_job_step(job_id, {"type": "error", "status": "failed", "message": str(exc)})
            job = read_process_job(job_id)
            job["status"] = "failed"
            job["finished_at"] = now_iso()
            job["error"] = str(exc)
            write_process_job(job_id, job)
        finally:
            heartbeat.stop()
            with PROCESS_CONTROL_LOCK:
                PROCESS_STOP_EVENTS.pop(job_id, None)
            clear_process_owner_runtime(owner_key, job_id)
            try:
                process_lock.release()
            except RuntimeError:
                pass
            AUTO_QUEUE_WAKE_EVENT.set()
            invalidate_queue_status_cache()
            CURRENT_ACCESS_CONTEXT.reset(access_token)

    threading.Thread(target=runner, daemon=True).start()
    return read_process_job(job_id)


def platforms() -> list[dict[str, Any]]:
    items = read_json(CONFIG_PLATFORMS, [])
    return [dict(item) for item in items if isinstance(item, dict)]


def styles() -> list[str]:
    path = user_styles_path(current_user_id()) if is_user_context() else CONFIG_STYLES
    if is_user_context() and not path.exists():
        write_json(path, read_json(CONFIG_STYLES, []) or [])
    items = read_json(path, [])
    return [str(item).strip() for item in items if str(item).strip()]


def sensitive_rules() -> list[dict[str, str]]:
    items = read_json(CONFIG_SENSITIVE, [])
    if isinstance(items, dict):
        rules: list[dict[str, str]] = []
        for group in items.get("groups") or []:
            if not isinstance(group, dict) or group.get("enabled") is False:
                continue
            apply_to_original = group.get("apply_to_original", True)
            apply_to_ai = group.get("apply_to_ai", True)
            for rule in group.get("rules") or []:
                if isinstance(rule, dict) and rule.get("enabled", True) is not False:
                    next_rule = dict(rule)
                    next_rule["apply_to_original"] = apply_to_original
                    next_rule["apply_to_ai"] = apply_to_ai
                    rules.append(next_rule)
        return rules
    return [dict(item) for item in items if isinstance(item, dict)]


def raw_sensitive_config() -> Any:
    return read_json(CONFIG_SENSITIVE, [])


def safe_owner_token(value: Any) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(value)) or "owner"


def site_submit_owner_key(owner_type: str, owner_id: str) -> str:
    owner_type = clean_cell(owner_type) or OWNER_LOCAL
    owner_id = clean_cell(owner_id)
    if owner_type == OWNER_USER:
        return "user_" + safe_owner_token(owner_id)
    if owner_type == OWNER_SYSTEM:
        return "system"
    return "local"


def site_submit_owner_for_task(book_id: str, meta: dict[str, Any] | None = None) -> tuple[str, str]:
    meta = meta if meta is not None else read_meta(book_id)
    if meta:
        return task_owner_from_meta(meta)
    if is_user_context():
        return OWNER_USER, current_user_id()
    return current_owner_type_and_id()


def site_submit_owner_dir(base_dir: Path, owner_type: str, owner_id: str) -> Path:
    if clean_cell(owner_type) == OWNER_USER:
        return base_dir / "users" / safe_owner_token(owner_id)
    return base_dir


def web_submit_legacy_log_path(book_id: str) -> Path:
    return SITE_SUBMIT_LOG_DIR / f"{book_id}.jsonl"


def web_submit_legacy_result_path(book_id: str) -> Path:
    return SITE_SUBMIT_RESULT_DIR / f"{book_id}.json"


def web_submit_log_path(book_id: str, meta: dict[str, Any] | None = None) -> Path:
    owner_type, owner_id = site_submit_owner_for_task(book_id, meta)
    return site_submit_owner_dir(SITE_SUBMIT_LOG_DIR, owner_type, owner_id) / f"{book_id}.jsonl"


def web_submit_result_path(book_id: str, meta: dict[str, Any] | None = None) -> Path:
    owner_type, owner_id = site_submit_owner_for_task(book_id, meta)
    return site_submit_owner_dir(SITE_SUBMIT_RESULT_DIR, owner_type, owner_id) / f"{book_id}.json"


def site_submit_history_path(owner_type: str, owner_id: str, source_id: str) -> Path:
    safe_source = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(source_id))
    if not safe_source:
        raise ValueError("来源书籍 ID 无效")
    return site_submit_owner_dir(SITE_SUBMIT_HISTORY_DIR, owner_type, owner_id) / f"{safe_source}.json"


def site_submit_history_lock(path: Path) -> threading.RLock:
    """Serialize one duplicate ledger without coupling unrelated accounts."""

    key = os.path.normcase(os.path.abspath(str(path)))
    with SITE_SUBMIT_HISTORY_LOCKS_LOCK:
        lock = SITE_SUBMIT_HISTORY_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            SITE_SUBMIT_HISTORY_LOCKS[key] = lock
        return lock


def site_submit_target_key(cfg: dict[str, Any] | None = None) -> str:
    # The idempotency key only depends on these two strings. Fully normalizing
    # browser paths here used to resolve four filesystem paths several times
    # per task-list row, creating tens of thousands of avoidable syscalls.
    settings = dict(cfg) if isinstance(cfg, dict) else dict(web_submit_config())
    base_url = clean_cell(settings.get("base_url")) or clean_cell(DEFAULT_WEB_SUBMIT_CONFIG.get("base_url"))
    username = clean_cell(settings.get("username"))
    if cfg is not None and not username:
        current = web_submit_config()
        username = clean_cell(current.get("username"))
        if not clean_cell((cfg or {}).get("base_url")):
            base_url = clean_cell(current.get("base_url")) or base_url
    seed = "|".join(
        (
            base_url.rstrip("/").lower(),
            username.lower(),
        )
    )
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


def site_submit_account_circuit_state(cfg: dict[str, Any]) -> dict[str, Any]:
    target_key = site_submit_target_key(cfg)
    with SITE_SUBMIT_ACCOUNT_STATE_LOCK:
        state = read_json(SITE_SUBMIT_ACCOUNT_STATE_FILE, {}) or {}
        accounts = state.get("accounts") if isinstance(state.get("accounts"), dict) else {}
        record = accounts.get(target_key)
        return dict(record) if isinstance(record, dict) else {}


def site_submit_account_circuit_open(cfg: dict[str, Any]) -> bool:
    record = site_submit_account_circuit_state(cfg)
    if clean_cell(record.get("status")) != "open":
        return False
    next_probe = parse_task_datetime(record.get("next_probe_at"))
    return bool(next_probe and next_probe > dt.datetime.now())


def open_site_submit_account_circuit(
    cfg: dict[str, Any],
    failure_kind: str,
    error: str,
    *,
    owner_key: str = "",
    debug_artifacts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    target_key = site_submit_target_key(cfg)
    delay_minutes = 30 if clean_cell(failure_kind) == "auth_expired" else 10
    timestamp = now_iso()
    record = {
        "status": "open",
        "target_key": target_key,
        "owner_key": clean_cell(owner_key),
        "failure_kind": clean_cell(failure_kind) or "site_contract_changed",
        "error": clean_cell(error),
        "opened_at": timestamp,
        "updated_at": timestamp,
        "next_probe_at": (dt.datetime.now() + dt.timedelta(minutes=delay_minutes)).isoformat(timespec="seconds"),
        "debug_artifacts": dict(debug_artifacts or {}),
    }
    with SITE_SUBMIT_ACCOUNT_STATE_LOCK:
        state = read_json(SITE_SUBMIT_ACCOUNT_STATE_FILE, {}) or {}
        if not isinstance(state, dict):
            state = {}
        accounts = state.get("accounts") if isinstance(state.get("accounts"), dict) else {}
        accounts[target_key] = record
        state["accounts"] = accounts
        state["updated_at"] = timestamp
        write_json(SITE_SUBMIT_ACCOUNT_STATE_FILE, state)
    append_system_log("site_submit_account_circuit_opened", record)
    return record


def close_site_submit_account_circuit(cfg: dict[str, Any], *, reason: str = "contract_probe_passed") -> bool:
    target_key = site_submit_target_key(cfg)
    changed = False
    with SITE_SUBMIT_ACCOUNT_STATE_LOCK:
        state = read_json(SITE_SUBMIT_ACCOUNT_STATE_FILE, {}) or {}
        if not isinstance(state, dict):
            return False
        accounts = state.get("accounts") if isinstance(state.get("accounts"), dict) else {}
        if target_key in accounts:
            accounts.pop(target_key, None)
            state["accounts"] = accounts
            state["updated_at"] = now_iso()
            write_json(SITE_SUBMIT_ACCOUNT_STATE_FILE, state)
            changed = True
    if changed:
        append_system_log(
            "site_submit_account_circuit_closed",
            {"target_key": target_key, "reason": clean_cell(reason)},
        )
    return changed


def site_submit_file_sha256(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    digest = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return ""
    return digest.hexdigest()


def site_submit_canonical_text_sha256(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return ""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.strip():
        return ""
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def site_submit_attempt_path(attempt_id: str) -> Path:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(attempt_id))
    return SITE_SUBMIT_ATTEMPT_DIR / f"{safe_id}.json"


def read_site_submit_attempt(path_or_id: Any) -> dict[str, Any]:
    raw = clean_cell(path_or_id)
    if not raw:
        return {}
    path = Path(raw)
    if not path.is_absolute():
        path = site_submit_attempt_path(raw)
    value = read_json(path, {}) or {}
    return value if isinstance(value, dict) else {}


def read_site_submit_history(book_id: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    meta = meta or read_meta(book_id)
    owner_type, owner_id = site_submit_owner_for_task(book_id, meta)
    source_id = source_book_id_from_task_id(
        (meta or {}).get("source_book_id")
        or (meta or {}).get("display_book_id")
        or (meta or {}).get("book_id")
        or book_id
    )
    if not source_id:
        return {}
    data = read_json(site_submit_history_path(owner_type, owner_id, source_id), {}) or {}
    return data if isinstance(data, dict) else {}


def site_submit_history_records(
    book_id: str,
    version: str = "",
    *,
    cfg: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    history = read_site_submit_history(book_id, meta)
    versions = history.get("versions") if isinstance(history.get("versions"), dict) else {}
    wanted = normalize_submit_version(version) if version else ""
    target_key = site_submit_target_key(cfg or site_submit_config_for_task(book_id, meta))
    records: list[dict[str, Any]] = []
    for current_version, values in versions.items():
        normalized = normalize_submit_version(current_version) or clean_cell(current_version)
        if wanted and normalized != wanted:
            continue
        for item in normalize_items(values):
            if not isinstance(item, dict) or item.get("confirmed") is not True:
                continue
            item_target = clean_cell(item.get("target_key"))
            if item_target and item_target != target_key:
                continue
            records.append(dict(item, version=normalized))
    return records


def site_submit_history_has_confirmed(
    book_id: str,
    version: str,
    *,
    cfg: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> bool:
    return bool(site_submit_history_records(book_id, version, cfg=cfg, meta=meta))


def site_submit_history_has_unknown(
    book_id: str,
    version: str,
    *,
    cfg: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> bool:
    history = read_site_submit_history(book_id, meta)
    versions = history.get("versions") if isinstance(history.get("versions"), dict) else {}
    target_key = site_submit_target_key(cfg or site_submit_config_for_task(book_id, meta))
    wanted = normalize_submit_version(version)
    for item in normalize_items(versions.get(wanted)):
        if not isinstance(item, dict):
            continue
        item_target = clean_cell(item.get("target_key"))
        if item_target and item_target != target_key:
            continue
        if (
            clean_cell(item.get("status")) == "unknown"
            and item.get("confirmed") is not True
            and not clean_cell(item.get("resolved_at"))
        ):
            return True
    return False


def site_submit_history_latest_record(
    book_id: str,
    version: str,
    *,
    cfg: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the latest ledger row for one target account and version."""
    meta = meta or read_meta(book_id)
    history = read_site_submit_history(book_id, meta)
    versions = history.get("versions") if isinstance(history.get("versions"), dict) else {}
    wanted = normalize_submit_version(version)
    target_key = site_submit_target_key(cfg or site_submit_config_for_task(book_id, meta))
    candidates: list[tuple[str, int, dict[str, Any]]] = []
    for index, item in enumerate(normalize_items(versions.get(wanted))):
        if not isinstance(item, dict):
            continue
        item_target = clean_cell(item.get("target_key"))
        if item_target and item_target != target_key:
            continue
        candidates.append((clean_cell(item.get("recorded_at")), index, dict(item, version=wanted)))
    if not candidates:
        return {}
    candidates.sort(key=lambda value: (value[0], value[1]))
    return candidates[-1][2]


def site_submit_history_has_executing(
    book_id: str,
    version: str,
    *,
    cfg: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> bool:
    if site_submit_history_has_confirmed(book_id, version, cfg=cfg, meta=meta):
        return False
    if site_submit_history_has_unknown(book_id, version, cfg=cfg, meta=meta):
        return False
    latest = site_submit_history_latest_record(book_id, version, cfg=cfg, meta=meta)
    return clean_cell(latest.get("status")) == "executing"


def site_submit_history_confirmed_versions(
    book_id: str,
    *,
    cfg: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> list[str]:
    result: list[str] = []
    for item in site_submit_history_records(book_id, cfg=cfg, meta=meta):
        version = normalize_submit_version(item.get("version"))
        if version and version not in result:
            result.append(version)
    return result


def site_submit_history_unknown_versions(
    book_id: str,
    *,
    cfg: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> list[str]:
    meta = meta or read_meta(book_id)
    result: list[str] = []
    for version in task_submission_target_versions(book_id, meta, cfg=cfg):
        if site_submit_history_has_unknown(book_id, version, cfg=cfg, meta=meta):
            result.append(version)
    return result


def record_site_submit_history_batch(
    book_id: str,
    entries: list[tuple[str, dict[str, Any]]],
    *,
    cfg: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    meta = meta or read_meta(book_id)
    if not meta:
        return {"added": 0, "written": False}
    owner_type, owner_id = task_owner_from_meta(meta)
    source_id = source_book_id_from_task_id(
        meta.get("source_book_id") or meta.get("display_book_id") or meta.get("book_id") or book_id
    )
    path = site_submit_history_path(owner_type, owner_id, source_id)
    target_key = site_submit_target_key(cfg or site_submit_config_for_task(book_id, meta))
    current_instance = current_task_instance_id(book_id, meta)
    file_cache: dict[str, tuple[str, int]] = {}
    added = 0
    written = False
    with site_submit_history_lock(path):
        history = read_json(path, {}) or {}
        if not isinstance(history, dict):
            history = {}
        versions = history.get("versions") if isinstance(history.get("versions"), dict) else {}
        for raw_version, raw_details in entries:
            version = normalize_submit_version(raw_version)
            details = dict(raw_details or {})
            confirmation = details.get("confirmation") if isinstance(details.get("confirmation"), dict) else {}
            confirmed = (
                details.get("confirmed") is True
                or details.get("site_confirmed") is True
                or confirmation.get("confirmed") is True
                or site_upload_confirmation_status(details) == "success"
            )
            status = clean_cell(details.get("status"))
            if confirmed:
                status = "confirmed"
            elif status == "submitting":
                status = "executing"
            if not version or status not in {"executing", "unknown", "failed", "confirmed"}:
                continue
            if version not in file_cache:
                submit_path = submit_version_path(book_id, version)
                try:
                    file_size = submit_path.stat().st_size if submit_path.is_file() else 0
                except OSError:
                    file_size = 0
                file_cache[version] = (site_submit_file_sha256(submit_path) if file_size else "", file_size)
            file_hash, file_size = file_cache[version]
            record = {
                "version": version,
                "status": status,
                "confirmed": confirmed,
                "target_key": target_key,
                "task_id": book_id,
                "task_instance_id": clean_cell(details.get("task_instance_id")) or current_instance,
                "group_id": clean_cell(details.get("group_id")),
                "manifest_id": clean_cell(details.get("manifest_id")),
                "submission_run_id": clean_cell(details.get("submission_run_id")),
                "file_sha256": file_hash,
                "file_size": file_size,
                "recorded_at": clean_cell(details.get("time")) or now_iso(),
            }
            if confirmed:
                record["confirmed_at"] = clean_cell(details.get("confirmed_at") or details.get("time")) or now_iso()
            identity = (
                record["version"],
                record["target_key"],
                record["task_instance_id"],
                record["group_id"],
                record["manifest_id"],
                record["submission_run_id"],
                record["file_sha256"],
            )
            records = [dict(item) for item in normalize_items(versions.get(version)) if isinstance(item, dict)]
            matched = False
            for index, item in enumerate(records):
                existing_identity = (
                    version,
                    clean_cell(item.get("target_key")),
                    clean_cell(item.get("task_instance_id")),
                    clean_cell(item.get("group_id")),
                    clean_cell(item.get("manifest_id")),
                    clean_cell(item.get("submission_run_id")),
                    clean_cell(item.get("file_sha256")),
                )
                if existing_identity != identity:
                    continue
                matched = True
                if item.get("confirmed") is True and not confirmed:
                    break
                became_confirmed = item.get("confirmed") is not True and confirmed
                merged = {**item, **record}
                if clean_cell(item.get("recorded_at")):
                    merged["recorded_at"] = item.get("recorded_at")
                if clean_cell(item.get("confirmed_at")):
                    merged["confirmed_at"] = item.get("confirmed_at")
                if merged != item:
                    records[index] = merged
                    versions[version] = records
                    written = True
                if became_confirmed:
                    added += 1
                break
            if matched:
                continue
            records.append(record)
            versions[version] = records
            added += 1
            written = True
        if written:
            history.update(
                {
                    "owner_type": owner_type,
                    "owner_id": owner_id,
                    "owner_key": site_submit_owner_key(owner_type, owner_id),
                    "source_book_id": source_id,
                    "versions": versions,
                    "updated_at": now_iso(),
                }
            )
            write_json(path, history)
    return {"added": added, "written": written}


def record_site_submit_history(
    book_id: str,
    version: str,
    data: dict[str, Any] | None = None,
    *,
    cfg: dict[str, Any] | None = None,
) -> bool:
    result = record_site_submit_history_batch(book_id, [(version, dict(data or {}))], cfg=cfg)
    return bool(result.get("written"))


def resolve_site_submit_history_unknown(
    book_id: str,
    version: str,
    resolution: str,
    *,
    cfg: dict[str, Any] | None = None,
    details: dict[str, Any] | None = None,
) -> int:
    """Resolve matching unknown receipts without deleting their audit trail."""
    meta = read_meta(book_id)
    if not meta:
        return 0
    owner_type, owner_id = task_owner_from_meta(meta)
    source_id = source_book_id_from_task_id(
        meta.get("source_book_id") or meta.get("display_book_id") or meta.get("book_id") or book_id
    )
    if not source_id:
        return 0
    path = site_submit_history_path(owner_type, owner_id, source_id)
    target_key = site_submit_target_key(cfg or site_submit_config_for_task(book_id, meta))
    normalized_version = normalize_submit_version(version)
    current_hash = site_submit_file_sha256(submit_version_path(book_id, normalized_version))
    wanted_hash = clean_cell((details or {}).get("attempt_file_sha256")) or current_hash
    changed = 0
    with site_submit_history_lock(path):
        history = read_json(path, {}) or {}
        if not isinstance(history, dict):
            return 0
        versions = history.get("versions") if isinstance(history.get("versions"), dict) else {}
        records = [dict(item) for item in normalize_items(versions.get(normalized_version)) if isinstance(item, dict)]
        for index, item in enumerate(records):
            if clean_cell(item.get("status")) != "unknown" or clean_cell(item.get("resolved_at")):
                continue
            item_target = clean_cell(item.get("target_key"))
            if item_target and item_target != target_key:
                continue
            item_hash = clean_cell(item.get("file_sha256"))
            if wanted_hash and item_hash and item_hash != wanted_hash:
                continue
            confirmed = resolution == "confirmed"
            records[index] = {
                **item,
                **dict(details or {}),
                "status": "confirmed" if confirmed else "failed",
                "confirmed": confirmed,
                "resolution": resolution,
                "resolved_at": now_iso(),
            }
            if confirmed:
                records[index]["confirmed_at"] = now_iso()
            changed += 1
        if changed:
            versions[normalized_version] = records
            history["versions"] = versions
            history["updated_at"] = now_iso()
            write_json(path, history)
    return changed


def task_duplicate_submit_count(book_id: str) -> int:
    return len(site_submit_history_records(book_id))


def web_submit_group_path(group_id: str, owner_type: str = "", owner_id: str = "") -> Path:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(group_id))
    owner_type = clean_cell(owner_type)
    owner_id = clean_cell(owner_id)
    if not owner_type:
        owner_type, owner_id = current_owner_type_and_id()
    return site_submit_owner_dir(SITE_SUBMIT_GROUP_DIR, owner_type, owner_id) / f"{safe_id}.json"


def submission_manifest_path(run_id: str) -> Path:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(run_id)) or f"submit_{int(time.time() * 1000)}"
    return SITE_SUBMIT_MANIFEST_DIR / f"{safe_id}.json"


def submission_item_key(item: dict[str, Any]) -> tuple[str, str, str]:
    return (
        clean_cell(item.get("id")),
        normalize_submit_version(item.get("version")) or clean_cell(item.get("version")),
        clean_cell(item.get("task_instance_id")),
    )


def persist_submission_manifest(
    plan: dict[str, Any],
    *,
    reason: str = "",
    process_job_id: str = "",
) -> dict[str, Any]:
    """Persist every planned item before the first website upload starts."""
    groups = [copy.deepcopy(group) for group in normalize_items(plan.get("groups")) if isinstance(group, dict)]
    run_id = clean_cell(plan.get("submission_run_id"))
    if not run_id:
        run_id = next((clean_cell(group.get("submission_run_id")) for group in groups if clean_cell(group.get("submission_run_id"))), "")
    if not run_id:
        run_id = f"submit_{int(time.time() * 1000)}_{secrets.token_hex(4)}"
    requested_items = [dict(item) for item in normalize_items(plan.get("requested_items")) if isinstance(item, dict)]
    planned_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    group_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for group in groups:
        group["manifest_id"] = run_id
        group["manifest_version"] = SITE_SUBMIT_MANIFEST_VERSION
        group["manifest_state"] = "ready"
        group["process_job_id"] = clean_cell(process_job_id)
        for item in normalize_items(group.get("items")):
            if not isinstance(item, dict):
                continue
            key = (clean_cell(item.get("id")), normalize_submit_version(item.get("version")) or clean_cell(item.get("version")))
            if key[0] and key[1]:
                planned_by_key[key] = dict(item)
                group_by_key[key] = group
    missing_by_key = {
        (clean_cell(item.get("id")), normalize_submit_version(item.get("version")) or clean_cell(item.get("version"))): dict(item)
        for item in normalize_items(plan.get("missing_items"))
        if isinstance(item, dict) and clean_cell(item.get("id")) and clean_cell(item.get("version"))
    }
    deferred_by_key = {
        (clean_cell(item.get("id")), normalize_submit_version(item.get("version")) or clean_cell(item.get("version"))): dict(item)
        for item in normalize_items(plan.get("deferred_items"))
        if isinstance(item, dict) and clean_cell(item.get("id")) and clean_cell(item.get("version"))
    }
    manifest_items: list[dict[str, Any]] = []
    for requested in requested_items:
        key = (clean_cell(requested.get("id")), normalize_submit_version(requested.get("version")) or clean_cell(requested.get("version")))
        item = dict(planned_by_key.get(key) or requested)
        group = group_by_key.get(key)
        missing = missing_by_key.get(key)
        deferred = deferred_by_key.get(key)
        item["id"] = key[0]
        item["version"] = key[1]
        item["state"] = "ready" if group else "deferred" if deferred else "failed"
        item["manifest_id"] = run_id
        item["error"] = clean_cell((deferred or missing or {}).get("error"))
        if deferred:
            item["reason"] = clean_cell(deferred.get("reason")) or clean_cell(deferred.get("status"))
        if group:
            item.update(
                {
                    "group_id": clean_cell(group.get("group_id")),
                    "parent_group_id": clean_cell(group.get("parent_group_id")) or clean_cell(group.get("group_id")),
                    "chunk_index": parse_int(group.get("chunk_index"), 1),
                    "chunk_count": parse_int(group.get("chunk_count"), 1),
                    "requested_count": parse_int(group.get("requested_count"), len(normalize_items(group.get("items")))),
                }
            )
        manifest_items.append(item)
    manifest_groups = []
    for group in groups:
        group_copy = {
            key: value
            for key, value in group.items()
            if key not in {"task", "profile"}
        }
        group_copy["state"] = "ready"
        group_copy["manifest_id"] = run_id
        group_copy["items"] = [
            {
                "id": clean_cell(item.get("id")),
                "version": normalize_submit_version(item.get("version")) or clean_cell(item.get("version")),
                "task_instance_id": clean_cell(item.get("task_instance_id")),
                "file": clean_cell(item.get("file")),
                "state": "ready",
            }
            for item in normalize_items(group.get("items"))
            if isinstance(item, dict)
        ]
        manifest_groups.append(group_copy)
    manifest = {
        "manifest_version": SITE_SUBMIT_MANIFEST_VERSION,
        "submission_rule_version": SITE_SUBMIT_RULE_VERSION,
        "submission_run_id": run_id,
        "process_job_id": clean_cell(process_job_id),
        "reason": clean_cell(reason),
        "status": "planned",
        "requested_count": len(requested_items),
        "planned_count": len(planned_by_key),
        "missing_count": len(missing_by_key),
        "deferred_count": len(deferred_by_key),
        "items": manifest_items,
        "groups": manifest_groups,
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    with FILE_LOCK:
        write_json(submission_manifest_path(run_id), manifest)
    if process_job_id:
        touch_process_job(
            process_job_id,
            phase="site_submit",
            active_submission_run_id=run_id,
            active_submission_group_id="",
        )
    plan["submission_run_id"] = run_id
    plan["groups"] = groups
    return manifest


def update_submission_manifest_group(
    manifest_id: str,
    group_id: str,
    status: str,
    result: dict[str, Any] | None = None,
) -> None:
    manifest_id = clean_cell(manifest_id)
    group_id = clean_cell(group_id)
    if not manifest_id or not group_id:
        return
    with FILE_LOCK:
        path = submission_manifest_path(manifest_id)
        manifest = read_json(path, {}) or {}
        if not isinstance(manifest, dict):
            return
        result = result if isinstance(result, dict) else {}
        per_item_results = {
            (
                clean_cell(item.get("id") or item.get("book_id")),
                normalize_submit_version(item.get("version")) or clean_cell(item.get("version")),
            ): dict(item)
            for item in normalize_items(result.get("item_results"))
            if isinstance(item, dict)
            and clean_cell(item.get("id") or item.get("book_id"))
            and clean_cell(item.get("version"))
        }
        groups = manifest.get("groups") if isinstance(manifest.get("groups"), list) else []
        changed = False
        matched_keys: set[tuple[str, str]] = set()
        for group in groups:
            if not isinstance(group, dict) or clean_cell(group.get("group_id")) != group_id:
                continue
            group["state"] = clean_cell(status) or "unknown"
            group["status"] = clean_cell(status) or "unknown"
            group["updated_at"] = now_iso()
            for key in (
                "requested_count",
                "success_count",
                "failed_count",
                "unknown_count",
                "error",
                "failure_kind",
                "retryable",
                "attempt_id",
                "request_sent",
                "response_received",
            ):
                if key in result:
                    group[key] = result.get(key)
            for item in normalize_items(group.get("items")):
                if isinstance(item, dict):
                    matched_keys.add((clean_cell(item.get("id")), normalize_submit_version(item.get("version")) or clean_cell(item.get("version"))))
            changed = True
        items = manifest.get("items") if isinstance(manifest.get("items"), list) else []
        for item in items:
            if not isinstance(item, dict):
                continue
            key = (clean_cell(item.get("id")), normalize_submit_version(item.get("version")) or clean_cell(item.get("version")))
            if key not in matched_keys:
                continue
            item_result = per_item_results.get(key, {})
            item_status = clean_cell(item_result.get("status")) or clean_cell(status) or "unknown"
            item["state"] = item_status
            item["status"] = item_status
            item["updated_at"] = now_iso()
            source = item_result or result
            for field in (
                "requested_count",
                "success_count",
                "failed_count",
                "unknown_count",
                "error",
                "confirmed",
                "failure_kind",
                "retryable",
                "attempt_id",
                "remote_name",
            ):
                if field in source:
                    item[field] = source.get(field)
            changed = True
        if not changed:
            return
        states = [clean_cell(item.get("state")) for item in items if isinstance(item, dict)]
        if states and all(state in {"submitted", "skipped"} for state in states):
            manifest["status"] = "submitted"
        elif any(state in {"failed", "unknown"} for state in states):
            manifest["status"] = "partial"
        elif any(state == "submitting" for state in states):
            manifest["status"] = "submitting"
        else:
            manifest["status"] = "planned"
        manifest["updated_at"] = now_iso()
        write_json(path, manifest)


def record_submission_manifest_result(group: dict[str, Any], result: dict[str, Any]) -> None:
    update_submission_manifest_group(
        clean_cell(group.get("manifest_id")),
        clean_cell(group.get("group_id")),
        clean_cell(result.get("status")) or "failed",
        result,
    )


def recover_stale_submission_manifests() -> dict[str, Any]:
    """Close abandoned new-run entries without touching historical records."""
    checked = 0
    changed = 0
    changed_items = 0
    now = dt.datetime.now()
    manifest_paths = list(SITE_SUBMIT_MANIFEST_DIR.glob("*.json"))
    for path, manifest in read_json_candidates(manifest_paths, ('"submitting"',)):
        if not isinstance(manifest, dict) or clean_cell(manifest.get("manifest_version")) != SITE_SUBMIT_MANIFEST_VERSION:
            continue
        checked += 1
        groups = manifest.get("groups") if isinstance(manifest.get("groups"), list) else []
        items = manifest.get("items") if isinstance(manifest.get("items"), list) else []
        manifest_changed = False
        for group in groups:
            if not isinstance(group, dict) or clean_cell(group.get("state")) != "submitting":
                continue
            group_updated = parse_task_datetime(group.get("updated_at") or manifest.get("updated_at") or manifest.get("created_at"))
            if group_updated and (now - group_updated).total_seconds() < SITE_SUBMIT_STALE_SUBMITTING_SECONDS:
                continue
            process_job_id = clean_cell(manifest.get("process_job_id"))
            if process_job_id and process_job_is_active(process_job_id):
                continue
            if site_submit_external_lock_held(clean_cell(group.get("owner_key"))):
                continue
            attempt = read_site_submit_attempt(group.get("attempt_id"))
            has_attempt_evidence = bool(clean_cell(group.get("attempt_id")) and attempt)
            request_sent = bool(
                group.get("request_sent")
                or attempt.get("request_sent")
                or attempt.get("request_sent_at")
            )
            recovered_status = "unknown" if request_sent or not has_attempt_evidence else "failed"
            recovered_error = (
                "上传请求已经发出，但进程在逐文件确认前中断；已进入远端核验，禁止自动重传。"
                if request_sent
                else "旧提交进程缺少可验证的请求证据；已进入远端核验，禁止自动重传。"
                if not has_attempt_evidence
                else "提交进程在目标上传请求发出前中断，已确认可以安全重试。"
            )
            group["state"] = recovered_status
            group["status"] = recovered_status
            group["request_sent"] = request_sent
            group["response_received"] = bool(
                group.get("response_received")
                or attempt.get("response_received")
                or attempt.get("response_received_at")
            )
            group["failure_kind"] = (
                "process_interrupted_after_request"
                if request_sent
                else "legacy_process_evidence_missing"
                if not has_attempt_evidence
                else "process_interrupted_before_request"
            )
            group["retryable"] = recovered_status == "failed"
            group["error"] = recovered_error
            group["updated_at"] = now_iso()
            group_items = {
                (clean_cell(item.get("id")), normalize_submit_version(item.get("version")) or clean_cell(item.get("version")))
                for item in normalize_items(group.get("items"))
                if isinstance(item, dict)
            }
            attempt_items = {
                (
                    clean_cell(item.get("book_id") or item.get("id")),
                    normalize_submit_version(item.get("version")) or clean_cell(item.get("version")),
                ): dict(item)
                for item in normalize_items(attempt.get("items"))
                if isinstance(item, dict)
            }
            for item in items:
                if not isinstance(item, dict):
                    continue
                key = (clean_cell(item.get("id")), normalize_submit_version(item.get("version")) or clean_cell(item.get("version")))
                if key not in group_items or clean_cell(item.get("state")) in {"submitted", "skipped", "confirmed"}:
                    continue
                item["state"] = recovered_status
                item["status"] = recovered_status
                item["request_sent"] = request_sent
                item["failure_kind"] = group["failure_kind"]
                item["retryable"] = recovered_status == "failed"
                item["error"] = recovered_error
                evidence_item = attempt_items.get(key, {})
                if clean_cell(evidence_item.get("file_sha256")):
                    item["file_sha256"] = clean_cell(evidence_item.get("file_sha256"))
                if clean_cell(evidence_item.get("canonical_sha256")):
                    item["canonical_sha256"] = clean_cell(evidence_item.get("canonical_sha256"))
                item["updated_at"] = now_iso()
                changed_items += 1
            for group_item in normalize_items(group.get("items")):
                if not isinstance(group_item, dict):
                    continue
                group_item_id = clean_cell(group_item.get("id"))
                group_item_version = normalize_submit_version(group_item.get("version"))
                evidence_item = attempt_items.get((group_item_id, group_item_version), {})
                mark_site_submit_version(
                    group_item_id,
                    group_item_version,
                    recovered_status,
                    {
                        "task_instance_id": clean_cell(group_item.get("task_instance_id")),
                        "group_id": clean_cell(group.get("group_id")),
                        "manifest_id": clean_cell(manifest.get("submission_run_id")),
                        "submission_run_id": clean_cell(manifest.get("submission_run_id")),
                        "owner_type": clean_cell(group.get("owner_type")),
                        "owner_id": clean_cell(group.get("owner_id")),
                        "attempt_id": clean_cell(group.get("attempt_id")),
                        "file_sha256": clean_cell(evidence_item.get("file_sha256")),
                        "canonical_sha256": clean_cell(evidence_item.get("canonical_sha256")),
                        "request_sent": request_sent,
                        "response_received": group.get("response_received") is True,
                        "remote_result_unknown": recovered_status == "unknown",
                        "failure_kind": group["failure_kind"],
                        "retryable": recovered_status == "failed",
                        "error": recovered_error,
                    },
                    cfg=site_submit_config_for_task(group_item_id, read_meta(group_item_id)),
                )
                if recovered_status == "unknown":
                    SITE_SUBMIT_RECONCILE_WAKE_EVENT.set()
            manifest_changed = True
        if not manifest_changed:
            continue
        states = [clean_cell(item.get("state")) for item in items if isinstance(item, dict)]
        manifest["status"] = "submitted" if states and all(state in {"submitted", "confirmed", "skipped", "deferred"} for state in states) else "partial"
        manifest["updated_at"] = now_iso()
        with FILE_LOCK:
            write_json(path, manifest)
        changed += 1
    if changed:
        append_system_log(
            "stale_submission_manifests_recovered",
            {"count": changed, "items": changed_items},
        )
    return {"checked": checked, "changed": changed, "items": changed_items}


def site_submit_owner_lock(owner_key: str) -> threading.Lock:
    owner_key = clean_cell(owner_key) or "local"
    with SITE_SUBMIT_OWNER_LOCKS_LOCK:
        lock = SITE_SUBMIT_OWNER_LOCKS.get(owner_key)
        if lock is None:
            lock = threading.Lock()
            SITE_SUBMIT_OWNER_LOCKS[owner_key] = lock
        return lock


def site_submit_owner_semaphore(owner_key: str, workers: int) -> threading.BoundedSemaphore:
    owner_key = clean_cell(owner_key) or "local"
    workers = max(1, min(parse_int(workers, 1), 4))
    with SITE_SUBMIT_OWNER_LOCKS_LOCK:
        current = SITE_SUBMIT_OWNER_SEMAPHORES.get(owner_key)
        if current is None or current[0] != workers:
            current = (workers, threading.BoundedSemaphore(workers))
            SITE_SUBMIT_OWNER_SEMAPHORES[owner_key] = current
        return current[1]


def normalize_submit_version(value: Any) -> str:
    text = clean_cell(value).lower()
    aliases = {
        "原文": "original",
        "original": "original",
        "ai": "ai1",
        "ai文案": "ai1",
        "ai1": "ai1",
        "ai2": "ai2",
        "ai3": "ai3",
        "ai4": "ai4",
        "ai5": "ai5",
    }
    if text in aliases:
        return aliases[text]
    match = re.fullmatch(r"ai\s*(\d+)", text)
    if match:
        return f"ai{match.group(1)}"
    return ""


def normalize_submit_versions(value: Any) -> list[str]:
    raw = value if isinstance(value, list) else re.split(r"[\s,，、|/]+", str(value or ""))
    result = []
    for item in raw:
        version = normalize_submit_version(item)
        if version and version not in result:
            result.append(version)
    return result or ["ai1"]


def normalize_profile_bindings(value: Any) -> dict[str, str]:
    source = value if isinstance(value, dict) else {}
    result: dict[str, str] = {}
    for raw_key, raw_value in source.items():
        version = normalize_submit_version(raw_key)
        profile_name = clean_cell(raw_value)
        if version and profile_name:
            result[version] = profile_name
    if result.get("ai1"):
        result["ai"] = result["ai1"]
    return result


def normalize_web_submit_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    raw = dict(raw or {})
    cfg = dict(DEFAULT_WEB_SUBMIT_CONFIG)
    cfg.update(raw)
    cfg["enabled"] = cfg.get("enabled", True) is not False
    cfg["base_url"] = clean_cell(cfg.get("base_url")) or DEFAULT_WEB_SUBMIT_CONFIG["base_url"]
    cfg["username"] = clean_cell(cfg.get("username"))
    cfg["password"] = str(cfg.get("password") or "")
    cfg["python_path"] = token_path(expand_root_path(cfg.get("python_path"), RUNTIME_PYTHON))
    cfg["browser_executable_path"] = token_path(expand_root_path(cfg.get("browser_executable_path"), RUNTIME_CHROME))
    cfg["session_dir"] = token_path(expand_root_path(cfg.get("session_dir"), SITE_SUBMIT_SESSION_DIR))
    cfg["debug_dir"] = token_path(expand_root_path(cfg.get("debug_dir"), SITE_SUBMIT_DEBUG_DIR))
    cfg["max_files_per_request"] = max(
        1,
        min(
            parse_int(cfg.get("max_files_per_request"), SITE_SUBMIT_MAX_FILES_PER_REQUEST),
            SITE_SUBMIT_MAX_FILES_PER_REQUEST,
        ),
    )
    mode = clean_cell(cfg.get("browser_mode")).lower()
    cfg["browser_mode"] = "visible" if mode in {"visible", "show", "browser", "启动浏览器执行"} else "headless"
    cfg["browser_background"] = cfg["browser_mode"] == "headless"
    cfg["parallel_upload_workers"] = max(1, min(parse_int(cfg.get("parallel_upload_workers"), 1), 4))
    cfg["retries"] = max(0, min(parse_int(cfg.get("retries"), 1), 5))
    cfg["min_file_size"] = max(0, parse_int(cfg.get("min_file_size"), 3 * 1024))
    cfg["skip_submitted"] = cfg.get("skip_submitted", True) is not False
    cfg["submit_versions"] = normalize_submit_versions(cfg.get("submit_versions") or ["ai1"])
    profiles = []
    for item in normalize_items(cfg.get("upload_profiles")):
        if isinstance(item, dict):
            profiles.append(dict(item))
    cfg["upload_profiles"] = profiles
    style_catalog = []
    for item in normalize_items(cfg.get("style_catalog")):
        if not isinstance(item, dict):
            continue
        name = clean_cell(item.get("name") or item.get("style"))
        value = clean_cell(item.get("value") or item.get("style_value"))
        if name and value:
            style_catalog.append({"name": name, "value": value})
    cfg["style_catalog"] = style_catalog
    cfg["profile_bindings"] = normalize_profile_bindings(cfg.get("profile_bindings"))
    return cfg


def web_submit_config() -> dict[str, Any]:
    if is_user_context():
        user_id = current_user_id()
        path = user_web_submit_config_path(user_id)
        if not path.exists():
            cfg = normalize_web_submit_config(read_json(CONFIG_WEB_SUBMIT, {}) or {})
            cfg["username"] = ""
            cfg["password"] = ""
            cfg["password_masked"] = False
            cfg["session_dir"] = user_site_submit_session_dir(user_id)
            cfg["debug_dir"] = user_site_submit_debug_dir(user_id)
            write_json(path, cfg)
        cfg = normalize_web_submit_config(read_json(path, {}) or {})
        cfg["session_dir"] = user_site_submit_session_dir(user_id)
        cfg["debug_dir"] = user_site_submit_debug_dir(user_id)
        return cfg
    return normalize_web_submit_config(read_json(CONFIG_WEB_SUBMIT, {}) or {})


def save_web_submit_config(settings: dict[str, Any]) -> dict[str, Any]:
    cfg = normalize_web_submit_config(settings)
    if is_user_context():
        user_id = current_user_id()
        cfg["session_dir"] = user_site_submit_session_dir(user_id)
        cfg["debug_dir"] = user_site_submit_debug_dir(user_id)
        write_json(user_web_submit_config_path(user_id), cfg)
    else:
        write_json(CONFIG_WEB_SUBMIT, cfg)
    owner_type, owner_id = current_owner_type_and_id()
    invalidate_task_list_cache({"owner_type": owner_type, "owner_id": owner_id})
    invalidate_queue_status_cache(owner_type, owner_id)
    return cfg


def web_submit_public_config(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    public = dict(normalize_web_submit_config(cfg or web_submit_config()))
    if public.get("password"):
        public["password_masked"] = True
        public["password"] = ""
    return public


def append_web_submit_log(book_id: str, event: str, data: dict[str, Any] | None = None) -> None:
    row = {"time": now_iso(), "event": event, "data": data or {}}
    path = web_submit_log_path(book_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with FILE_LOCK:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def new_task_instance_id(book_id: str) -> str:
    seed = f"{book_id}|{time.time_ns()}|{secrets.token_hex(4)}"
    return f"task_{int(time.time() * 1000)}_{hashlib.md5(seed.encode('utf-8')).hexdigest()[:10]}"


def current_task_instance_id(book_id: str, meta: dict[str, Any] | None = None) -> str:
    return clean_cell((meta or read_meta(book_id)).get("task_instance_id"))


def read_web_submit_result(book_id: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    path = web_submit_result_path(book_id)
    selected_path = path
    if not path.exists():
        legacy_path = web_submit_legacy_result_path(book_id)
        if path != legacy_path and legacy_path.exists():
            selected_path = legacy_path
    try:
        stat = selected_path.stat()
        signature = (str(selected_path), int(stat.st_mtime_ns), int(stat.st_size))
    except OSError:
        signature = (str(selected_path), 0, 0)
    with SITE_SUBMIT_RESULT_CACHE_LOCK:
        cached = SITE_SUBMIT_RESULT_CACHE.get(book_id)
        if cached and cached[0] == signature:
            data = copy.deepcopy(cached[1])
        else:
            data = read_json(selected_path, {}) or {}
            if not isinstance(data, dict):
                data = {}
            SITE_SUBMIT_RESULT_CACHE[book_id] = (signature, copy.deepcopy(data))
    if not isinstance(data, dict):
        return {}
    current_instance = current_task_instance_id(book_id, meta)
    result_instance = clean_cell(data.get("task_instance_id"))
    if current_instance and result_instance != current_instance:
        return {}
    return data


def write_web_submit_result(book_id: str, result: dict[str, Any]) -> None:
    result = dict(result or {})
    owner_type, owner_id = site_submit_owner_for_task(book_id)
    result["book_id"] = book_id
    result["owner_type"] = owner_type
    result["owner_id"] = owner_id
    result["owner_key"] = site_submit_owner_key(owner_type, owner_id)
    result["task_instance_id"] = current_task_instance_id(book_id)
    result["updated_at"] = now_iso()
    write_json(web_submit_result_path(book_id), result)
    invalidate_task_list_row_cache(book_id)
    invalidate_task_list_cache({"owner_type": owner_type, "owner_id": owner_id}, book_id)
    invalidate_queue_status_cache(owner_type, owner_id)


def web_submit_result_paths(candidate_ids: list[str] | None = None) -> list[Path]:
    paths: list[Path] = []
    wanted = {safe_book_id(item) for item in normalize_items(candidate_ids)} if candidate_ids is not None else set()
    for path in SITE_SUBMIT_RESULT_DIR.glob("*.json"):
        if path.is_file() and (not wanted or path.stem in wanted):
            paths.append(path)
    user_root = SITE_SUBMIT_RESULT_DIR / "users"
    if user_root.exists():
        if is_user_context():
            user_dirs = [user_root / safe_owner_token(current_user_id())]
        else:
            user_dirs = [path for path in user_root.iterdir() if path.is_dir()]
        for user_dir in user_dirs:
            for path in user_dir.glob("*.json") if user_dir.exists() else []:
                if path.is_file() and (not wanted or path.stem in wanted):
                    paths.append(path)
    if wanted:
        for book_id in wanted:
            for path in (web_submit_result_path(book_id), web_submit_legacy_result_path(book_id)):
                if path.exists():
                    paths.append(path)
    unique: list[Path] = []
    seen: set[Path] = set()
    for path in paths:
        if path in seen:
            continue
        seen.add(path)
        unique.append(path)
    return unique


def _stale_site_submit_error(item: dict[str, Any], book_id: str, version: str) -> str:
    file_path = clean_cell(item.get("file"))
    if file_path and Path(file_path).exists():
        return "上次提交中断，可重新提交"
    fallback = submit_version_path(book_id, version) if book_id and version else None
    if fallback and fallback.exists():
        return "上次提交中断，可重新提交"
    return "任务文件不存在"


def site_submit_external_lock_held(owner_key: str) -> bool:
    owner_key = clean_cell(owner_key)
    if not owner_key:
        return False
    probe = CrossProcessFileLock(f"site_submit_{owner_key}")
    if probe.acquire():
        probe.release()
        return False
    return True


def submission_manifest_group_active(item: dict[str, Any]) -> bool:
    manifest_id = clean_cell(item.get("manifest_id"))
    group_id = clean_cell(item.get("group_id"))
    if not manifest_id or not group_id:
        return False
    manifest = read_json(submission_manifest_path(manifest_id), {}) or {}
    if not isinstance(manifest, dict):
        return False
    groups = manifest.get("groups") if isinstance(manifest.get("groups"), list) else []
    for group in groups:
        if not isinstance(group, dict) or clean_cell(group.get("group_id")) != group_id:
            continue
        if clean_cell(group.get("state")) != "submitting":
            return False
        return site_submit_external_lock_held(clean_cell(group.get("owner_key")) or clean_cell(item.get("owner_key")))
    return False


def repair_stale_site_submit_submitting_records(candidate_ids: list[str] | None = None) -> dict[str, Any]:
    checked = 0
    changed_ids: list[str] = []
    changed_versions = 0
    now = dt.datetime.now()
    result_paths = list(web_submit_result_paths(candidate_ids))
    for path, result in read_json_candidates(result_paths, ('"submitting"',)):
        checked += 1
        book_id = safe_book_id(result.get("book_id")) or path.stem
        versions = result.get("versions") if isinstance(result.get("versions"), dict) else {}
        changed = False
        first_error = ""
        for version, raw_item in list(versions.items()):
            item = dict(raw_item or {}) if isinstance(raw_item, dict) else {}
            if clean_cell(item.get("status")) != "submitting":
                continue
            updated_at = parse_task_datetime(item.get("updated_at") or result.get("updated_at") or result.get("started_at"))
            if submission_manifest_group_active(item):
                continue
            if updated_at and (now - updated_at).total_seconds() < SITE_SUBMIT_STALE_SUBMITTING_SECONDS:
                continue
            error = "上次提交在网站确认前中断，结果未知，需先远端核对。"
            item["status"] = "unknown"
            item["confirmed"] = False
            item["site_confirmed"] = False
            item["error"] = error
            item["updated_at"] = now_iso()
            versions[version] = item
            first_error = first_error or error
            changed = True
            changed_versions += 1
        if not changed:
            continue
        result["versions"] = versions
        result["status"] = "unknown"
        result["error"] = first_error or clean_cell(result.get("error")) or "上次提交结果未知，需先远端核对"
        result["updated_at"] = now_iso()
        write_json(path, result)
        for version, item in versions.items():
            if isinstance(item, dict) and clean_cell(item.get("status")) == "unknown":
                record_site_submit_history(book_id, version, item)
        changed_ids.append(book_id)
    if changed_ids:
        append_system_log("stale_site_submit_records_repaired", {"count": len(changed_ids), "versions": changed_versions, "ids": changed_ids[:100]})
    return {"checked": checked, "changed": len(changed_ids), "versions": changed_versions, "ids": changed_ids}


def short_original_min_chars(cfg: dict[str, Any] | None = None) -> int:
    workflow = dict((cfg or app_config()).get("workflow") or {})
    if workflow.get("skip_short_original", True) is False:
        return 0
    return max(0, parse_int(workflow.get("min_original_chars"), 2000))


def short_original_error(chars: int, min_chars: int) -> str:
    return f"原文字数 {chars} 低于 {min_chars}，已跳过敏感词、AI处理和网站提交。"


def task_original_too_short(book_id: str, meta: dict[str, Any] | None = None, cfg: dict[str, Any] | None = None) -> bool:
    meta = meta or read_meta(book_id)
    if not meta:
        return False
    min_chars = short_original_min_chars(cfg)
    if min_chars <= 0:
        return False
    if meta.get("original_too_short") is True:
        return True
    status = clean_cell(meta.get("original_status"))
    if status in {"too_short", "skipped_short_original"}:
        return True
    chars = parse_int(meta.get("original_chars"), 0)
    return bool(status == "done" and 0 < chars < min_chars)


def mark_original_too_short(book_id: str, meta: dict[str, Any], chars: int, min_chars: int) -> dict[str, Any]:
    error = short_original_error(chars, min_chars)
    meta["original_status"] = "too_short"
    meta["original_too_short"] = True
    meta["original_min_chars"] = min_chars
    meta["original_chars"] = chars
    meta["status"] = "original_too_short"
    meta["queue_status"] = "done"
    meta["ai_status"] = "skipped_short_original"
    meta["ai_error"] = ""
    meta["error"] = error
    meta["updated_at"] = now_iso()
    write_meta(book_id, meta)
    write_web_submit_result(book_id, {"status": "skipped_short_original", "error": error, "versions": {}})
    append_web_submit_log(book_id, "site_submit_skipped_short_original", {"chars": chars, "min_chars": min_chars})
    append_log(book_id, "original_too_short_skipped", {"chars": chars, "min_chars": min_chars})
    append_realtime_event(
        "short_original_skipped",
        {"book_id": book_id, "book_name": meta.get("book_name", ""), "chars": chars, "min_chars": min_chars, "message": error},
    )
    return meta


def clear_original_too_short(book_id: str, meta: dict[str, Any]) -> dict[str, Any]:
    if meta.get("original_too_short") is True or clean_cell(meta.get("original_status")) in {"too_short", "skipped_short_original"}:
        meta["original_too_short"] = False
        meta["error"] = ""
        meta["queue_status"] = "pending"
        result = read_web_submit_result(book_id)
        if clean_cell(result.get("status")) == "skipped_short_original":
            write_web_submit_result(book_id, {"status": "", "versions": {}})
        append_log(book_id, "original_too_short_cleared", {"chars": meta.get("original_chars", 0)})
    return meta


def task_fetch_retry_interval_minutes(meta: dict[str, Any] | None = None) -> int:
    meta = meta or {}
    return max(
        1,
        min(
            parse_int(meta.get("original_fetch_retry_interval_minutes"), SCHEDULED_FETCH_RETRY_INTERVAL_MINUTES),
            24 * 60,
        ),
    )


def task_fetch_retry_next_time(meta: dict[str, Any] | None = None) -> dt.datetime | None:
    meta = meta or {}
    return parse_task_datetime(meta.get("original_fetch_next_retry_at"))


def task_fetch_retry_waiting(meta: dict[str, Any] | None = None, now: dt.datetime | None = None) -> bool:
    meta = meta or {}
    if clean_cell(meta.get("original_status")) != "waiting_fetch_retry":
        return False
    next_time = task_fetch_retry_next_time(meta)
    return bool(next_time and next_time > (now or dt.datetime.now()))


def task_fetch_retry_due(meta: dict[str, Any] | None = None, now: dt.datetime | None = None) -> bool:
    meta = meta or {}
    if clean_cell(meta.get("original_status")) != "waiting_fetch_retry":
        return False
    next_time = task_fetch_retry_next_time(meta)
    return not next_time or next_time <= (now or dt.datetime.now())


def task_fetch_retry_display_at(meta: dict[str, Any] | None = None, now: dt.datetime | None = None) -> str:
    """Return the next time the task can actually be attempted.

    A scheduled task can retain an older original-fetch retry timestamp after
    its next scheduled run has been moved forward.  Exposing that stale time
    makes a correctly deferred task look stuck, so task-list responses show
    the later schedule without changing the persisted retry record.
    """
    meta = meta or {}
    retry_text = clean_cell(meta.get("original_fetch_next_retry_at"))
    retry_time = task_fetch_retry_next_time(meta)
    scheduled_time = parse_task_datetime(meta.get("scheduled_execute_at") or meta.get("scheduled_run_at"))
    current_time = now or dt.datetime.now()
    if (
        clean_cell(meta.get("queue_source")) == "scheduled_auto"
        and scheduled_time
        and scheduled_time > current_time
        and (not retry_time or scheduled_time > retry_time)
    ):
        return scheduled_time.isoformat(timespec="seconds")
    return retry_text


def task_is_scheduled_auto(meta: dict[str, Any] | None = None) -> bool:
    meta = meta or {}
    return bool(
        clean_cell(meta.get("queue_source")) == "scheduled_auto"
        or clean_cell(meta.get("schedule_id"))
        or clean_cell(meta.get("scheduled_execute_at"))
        or clean_cell(meta.get("scheduled_run_at"))
    )


def task_schedule_not_due(meta: dict[str, Any] | None, now: dt.datetime | None = None) -> bool:
    """A future appointment gates every processing path, including retries."""
    meta = meta or {}
    if meta.get("scheduled_cancelled") is True:
        return False
    scheduled_at = parse_task_datetime(meta.get("scheduled_execute_at") or meta.get("scheduled_run_at"))
    return bool(scheduled_at and scheduled_at > (now or dt.datetime.now()))


def task_retention_anchor(meta: dict[str, Any] | None) -> dt.datetime | None:
    meta = meta or {}
    created_at = parse_task_datetime(meta.get("created_at"))
    if meta.get("scheduled_cancelled") is True:
        return created_at
    scheduled_at = parse_task_datetime(meta.get("scheduled_execute_at") or meta.get("scheduled_run_at"))
    if scheduled_at and (not created_at or scheduled_at > created_at):
        return scheduled_at
    return created_at


def require_task_schedule_due(meta: dict[str, Any] | None) -> None:
    if task_schedule_not_due(meta):
        run_at = clean_cell((meta or {}).get("scheduled_execute_at") or (meta or {}).get("scheduled_run_at"))
        raise HTTPException(status_code=409, detail=f"该任务定时 {run_at} 尚未到达，请等待到点或先取消定时。")


class ScheduledTaskExistsError(Exception):
    pass


def clear_original_fetch_retry_state(meta: dict[str, Any]) -> dict[str, Any]:
    for key in (
        "original_fetch_next_retry_at",
        "original_fetch_last_error",
        "original_fetch_retry_due_at",
    ):
        meta.pop(key, None)
    meta["original_fetch_retry_count"] = parse_int(meta.get("original_fetch_retry_count"), 0)
    meta["original_fetch_retry_interval_minutes"] = task_fetch_retry_interval_minutes(meta)
    return meta


def mark_original_fetch_retry_waiting(book_id: str, meta: dict[str, Any], error: str) -> dict[str, Any]:
    interval_minutes = task_fetch_retry_interval_minutes(meta)
    retry_count = parse_int(meta.get("original_fetch_retry_count"), 0) + 1
    next_retry_at = dt.datetime.now() + dt.timedelta(minutes=interval_minutes)
    meta["original_status"] = "waiting_fetch_retry"
    meta["status"] = "original_fetch_retry_waiting"
    meta["queue_status"] = "fetch_retry_waiting"
    meta["original_fetch_retry_count"] = retry_count
    meta["original_fetch_retry_interval_minutes"] = interval_minutes
    meta["original_fetch_next_retry_at"] = next_retry_at.isoformat(timespec="seconds")
    meta["original_fetch_last_error"] = clean_cell(error)
    meta["error"] = clean_cell(error)
    meta["queue_error"] = clean_cell(error)
    meta.pop("queue_started_at", None)
    meta["updated_at"] = now_iso()
    write_meta(book_id, meta)
    append_log(
        book_id,
        "original_fetch_retry_waiting",
        {
            "error": clean_cell(error),
            "retry_count": retry_count,
            "next_retry_at": meta["original_fetch_next_retry_at"],
            "interval_minutes": interval_minutes,
        },
    )
    append_realtime_event(
        "original_fetch_retry_waiting",
        {
            "book_id": book_id,
            "book_name": meta.get("book_name", ""),
            "next_retry_at": meta["original_fetch_next_retry_at"],
            "retry_count": retry_count,
            "message": f"原文抓取失败，{interval_minutes} 分钟后自动再抓 1 次。",
        },
    )
    return meta


def task_push_time(meta: dict[str, Any]) -> str:
    return clean_cell(
        meta.get("pushed_at")
        or meta.get("last_pushed_at")
        or meta.get("first_pushed_at")
        or meta.get("scheduled_ingested_at")
        or meta.get("created_at", "")
    )


def task_push_date(meta: dict[str, Any]) -> str:
    text = task_push_time(meta)
    match = re.search(r"\d{4}-\d{2}-\d{2}", text)
    return match.group(0) if match else ""


def task_list_date_filter(value: str | None) -> str:
    text = clean_cell(value)
    match = re.search(r"\d{4}-\d{2}-\d{2}", text)
    return match.group(0) if match else today_str()


def task_list_include(
    meta: dict[str, Any],
    scope: str,
    target_date: str,
    *,
    original_too_short: bool,
    needs_queue: bool,
    terminal_failure: bool,
    queue_status: str,
    recent_user_completed: bool = False,
) -> bool:
    push_date = task_push_date(meta)
    if clean_cell(scope) == "date":
        return push_date == target_date
    if push_date == target_date:
        return True
    if recent_user_completed:
        return True
    if original_too_short:
        return False
    queue = clean_cell(queue_status or meta.get("queue_status"))
    if needs_queue or terminal_failure or queue in {"pending", "processing", "failed", "unknown", "fetch_retry_waiting"}:
        return True
    status_text_value = status_text(meta)
    return any(item in status_text_value for item in ("waiting", "partial", "failed", "绛夊緟", "澶辫触"))


def web_submit_summary(
    book_id: str,
    meta: dict[str, Any] | None = None,
    expected_versions: list[str] | None = None,
    ready_versions: list[str] | None = None,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    meta = meta or read_meta(book_id)
    result = read_web_submit_result(book_id, meta)
    if task_original_too_short(book_id, meta):
        min_chars = max(parse_int(meta.get("original_min_chars"), 0), short_original_min_chars())
        chars = parse_int(meta.get("original_chars"), 0)
        error = clean_cell(meta.get("error")) or short_original_error(chars, min_chars)
        return {
            "site_submit_status": "skipped_short_original",
            "site_submit_done_versions": [],
            "site_submit_failed_versions": [],
            "site_submit_missing_versions": [],
            "site_submit_pending_versions": [],
            "site_submit_waiting_generate_versions": [],
            "site_submit_ready_versions": [],
            "site_submit_expected_versions": [],
            "site_submit_group_id": result.get("last_group_id", ""),
            "site_submit_error": error,
            "site_submit_updated_at": result.get("updated_at", meta.get("updated_at", "")),
        }
    if clean_cell(result.get("status")) == "skipped_short_original":
        return {
            "site_submit_status": "skipped_short_original",
            "site_submit_done_versions": [],
            "site_submit_failed_versions": [],
            "site_submit_missing_versions": [],
            "site_submit_pending_versions": [],
            "site_submit_waiting_generate_versions": [],
            "site_submit_ready_versions": [],
            "site_submit_expected_versions": [],
            "site_submit_group_id": result.get("last_group_id", ""),
            "site_submit_error": result.get("error", ""),
            "site_submit_updated_at": result.get("updated_at", ""),
        }
    versions = result.get("versions") if isinstance(result.get("versions"), dict) else {}
    history_done = site_submit_history_confirmed_versions(book_id, cfg=cfg, meta=meta)
    done_all = [
        key
        for key, item in versions.items()
        if isinstance(item, dict) and item.get("status") == "submitted" and site_submit_version_confirmed(item)
    ]
    for version in history_done:
        if version not in done_all:
            done_all.append(version)
    unconfirmed_all = [
        key
        for key, item in versions.items()
        if isinstance(item, dict) and item.get("status") == "submitted" and not site_submit_version_confirmed(item)
    ]
    failed_all = [
        key
        for key, item in versions.items()
        if isinstance(item, dict)
        and (item.get("status") == "failed" or key in unconfirmed_all)
        and not submit_version_preflight_only_error(item)
    ]
    unknown_all = [
        key
        for key, item in versions.items()
        if isinstance(item, dict) and clean_cell(item.get("status")) == "unknown"
    ]
    for version in site_submit_history_unknown_versions(book_id, cfg=cfg, meta=meta):
        if version not in unknown_all:
            unknown_all.append(version)
    target_versions = task_submission_target_versions(book_id, meta, cfg=cfg)
    expected = expected_versions if expected_versions is not None else target_versions
    ready = ready_versions if ready_versions is not None else [
        version for version in target_versions if version in task_existing_submit_versions(book_id, meta)
    ]
    done = [version for version in expected if version in done_all]
    failed = [
        version
        for version in expected
        if version in failed_all
        and version not in done_all
        and version in ready
        and not submit_version_failed_file_now_ready(book_id, version, versions.get(version))
    ]
    unknown = [version for version in expected if version in unknown_all]
    waiting_generate = [version for version in expected if version not in ready and version not in done and version not in unknown]
    missing = [version for version in ready if version in expected and version not in done and version not in failed and version not in unknown]
    extra_done = [version for version in done_all if version not in expected]
    extra_failed = [version for version in failed_all if version not in expected]
    partial_versions: list[str] = []
    submit_counts: dict[str, dict[str, Any]] = {}
    for version, item in versions.items():
        if not isinstance(item, dict):
            continue
        if item.get("partial_acceptance") is True:
            partial_versions.append(version)
        if any(item.get(key) is not None for key in ("requested_count", "success_count", "failed_count")):
            submit_counts[version] = {
                "requested_count": item.get("requested_count"),
                "success_count": item.get("success_count"),
                "failed_count": item.get("failed_count"),
            }
    latest_error = ""
    for key in unknown:
        item = versions.get(key) or {}
        latest_error = clean_cell(item.get("error")) or "网站提交结果未知，需先远端核对，禁止自动重传"
        if latest_error:
            break
    for key in failed:
        if latest_error:
            break
        item = versions.get(key) or {}
        latest_error = site_submit_unconfirmed_error(item) if key in unconfirmed_all else clean_cell(item.get("error"))
        if latest_error:
            break
    if unknown:
        status = "unknown"
    elif failed:
        status = "failed"
    elif waiting_generate:
        status = "partial" if done or missing else "waiting_generate"
    elif expected and not missing and done:
        status = "submitted"
    elif done and missing:
        status = "partial"
    elif missing:
        status = "waiting_submit"
    else:
        status = result.get("status") or ""
    stale_preflight_only = any(
        submit_version_preflight_only_error(item)
        for item in versions.values()
        if isinstance(item, dict)
    )
    return {
        "site_submit_status": status,
        "site_submit_done_versions": done,
        "site_submit_failed_versions": failed,
        "site_submit_missing_versions": missing,
        "site_submit_pending_versions": missing,
        "site_submit_waiting_generate_versions": waiting_generate,
        "site_submit_ready_versions": ready,
        "site_submit_expected_versions": expected,
        "site_submit_extra_done_versions": extra_done,
        "site_submit_extra_failed_versions": extra_failed,
        "site_submit_partial_versions": partial_versions,
        "site_submit_counts": submit_counts,
        "site_submit_group_id": result.get("last_group_id", ""),
        "site_submit_error": latest_error or ("" if stale_preflight_only and not failed else result.get("error", "")),
        "site_submit_updated_at": result.get("updated_at", ""),
    }


def task_recent_user_completed(
    meta: dict[str, Any],
    submit_summary: dict[str, Any],
    original_too_short: bool | None = None,
) -> bool:
    owner_type, _owner_id = task_owner_from_meta(meta)
    if owner_type != OWNER_USER:
        return False
    task_id = safe_book_id(meta.get("book_id") or meta.get("id"))
    if original_too_short is True or (original_too_short is None and task_original_too_short(task_id, meta)):
        return False
    if submit_summary.get("site_submit_failed_versions") or submit_summary.get("site_submit_pending_versions"):
        return False
    if submit_summary.get("site_submit_waiting_generate_versions"):
        return False
    queue_status = clean_cell(meta.get("queue_status"))
    meta_status = clean_cell(meta.get("status"))
    site_status = clean_cell(submit_summary.get("site_submit_status"))
    completed = site_status == "submitted" or queue_status == "done" or meta_status in {"done", "complete", "completed"}
    if not completed:
        return False
    candidates = [
        submit_summary.get("site_submit_updated_at"),
        meta.get("completed_at"),
        meta.get("finished_at"),
        meta.get("queue_finished_at"),
        meta.get("updated_at"),
        task_push_time(meta),
    ]
    times = [parsed for parsed in (parse_task_datetime(item) for item in candidates) if parsed]
    latest = max(times) if times else dt.datetime.now()
    return latest >= dt.datetime.now() - dt.timedelta(days=USER_COMPLETED_VISIBLE_DAYS)


def original_raw_path(book_id: str) -> Path:
    return ORIGINAL_RAW_DIR / f"{book_id}.txt"


def sensitive_hits_path(book_id: str) -> Path:
    return SENSITIVE_HITS_DIR / f"{book_id}.json"


def sensitive_fixed_path(book_id: str) -> Path:
    return SENSITIVE_FIXED_DIR / f"{book_id}.json"


def normalize_items(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if value in (None, ""):
        return []
    return [value]


def clean_rule_list(value: Any) -> list[dict[str, Any]]:
    rules = []
    for item in normalize_items(value):
        if not isinstance(item, dict):
            continue
        find = str(item.get("find") or "").strip()
        if not find:
            continue
        rules.append({"find": find, "replace": str(item.get("replace") or ""), "enabled": item.get("enabled", True)})
    return rules


def knowledge_counts() -> dict[str, Any]:
    opening = read_json(CONFIG_OPENING_PHRASES, {}) or {}
    rewrite_templates = read_json(CONFIG_REWRITE_TEMPLATES, {}) or {}
    high = read_json(CONFIG_HIGH_IMITATION, {}) or {}
    layout_rules = read_json(CONFIG_LAYOUT_RULES, {}) or {}
    symbol_rules = read_json(CONFIG_SYMBOL_RULES, {}) or {}
    chapter_rules = read_json(CONFIG_CHAPTER_RULES, {}) or {}
    sensitive = sensitive_rules()
    profiles = rewrite_templates.get("profiles") if isinstance(rewrite_templates, dict) else []
    temp_instructions = rewrite_templates.get("temporary_instructions") if isinstance(rewrite_templates, dict) else []
    opening_items = normalize_items(opening.get("items") if isinstance(opening, dict) else opening)
    opening_styles = unique_list(
        [
            clean_cell(item.get("style") or item.get("category"))
            for item in opening_items
            if isinstance(item, dict) and clean_cell(item.get("style") or item.get("category"))
        ]
    )
    return {
        "opening_phrases": len(opening_items),
        "opening_styles": len(opening_styles),
        "opening_categories": len(opening_styles),
        "rewrite_profiles": len(normalize_items(profiles)),
        "temporary_instructions": len(normalize_items(temp_instructions)),
        "high_imitation_prompts": len(normalize_items(high.get("prompts") if isinstance(high, dict) else [])),
        "high_imitation_references": len(normalize_items(high.get("references") if isinstance(high, dict) else [])),
        "sensitive_rules": len(sensitive),
        "symbol_rules": len(normalize_items(symbol_rules.get("symbol_rules") if isinstance(symbol_rules, dict) else [])),
        "pair_fill_rules": len(normalize_items(symbol_rules.get("pair_fill_rules") if isinstance(symbol_rules, dict) else [])),
        "chapter_exact_rules": len(normalize_items(chapter_rules.get("chapter_exact_rules") if isinstance(chapter_rules, dict) else [])),
        "chapter_inline_rules": len(normalize_items(chapter_rules.get("chapter_inline_rules") if isinstance(chapter_rules, dict) else [])),
        "layout_imported": bool(layout_rules),
        "last_imported_at": max(
            [
                str(item.get("imported_at") or "")
                for item in (opening, rewrite_templates, high, layout_rules, symbol_rules, chapter_rules)
                if isinstance(item, dict)
            ]
            or [""]
        ),
        "rewrite_template_options": [
            {"id": str(item.get("id") or ""), "name": str(item.get("name") or item.get("id") or "")}
            for item in normalize_items(profiles)
            if isinstance(item, dict)
        ],
    }


def read_knowledge_config() -> dict[str, Any]:
    return {
        "high_imitation": read_json(CONFIG_HIGH_IMITATION, {"references": [], "prompts": [], "settings": {}}),
        "opening_phrases": read_json(CONFIG_OPENING_PHRASES, {"items": []}),
        "opening_analyzer": read_json(CONFIG_OPENING_ANALYZER, default_opening_analyzer_config()),
        "rewrite_templates": read_json(CONFIG_REWRITE_TEMPLATES, {"profiles": [], "temporary_instructions": []}),
        "layout_rules": read_json(CONFIG_LAYOUT_RULES, {}),
        "symbol_rules": read_json(CONFIG_SYMBOL_RULES, {"symbol_rules": [], "pair_fill_rules": []}),
        "chapter_rules": read_json(CONFIG_CHAPTER_RULES, {"chapter_exact_rules": [], "chapter_inline_rules": []}),
    }


def validate_rewrite_templates_config(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("批量改文指令库格式无效")
    normalized = dict(value)
    profiles: list[dict[str, Any]] = []
    for raw_profile in normalize_items(value.get("profiles")):
        if not isinstance(raw_profile, dict):
            continue
        profile = dict(raw_profile)
        mode = clean_cell(profile.get("response_mode")).lower()
        if mode not in {"changed_lines_json", "plain_text"}:
            name = clean_cell(profile.get("name") or profile.get("id")) or "未命名模板"
            raise ValueError(f"改文模板“{name}”必须明确配置 response_mode：changed_lines_json 或 plain_text")
        profile["response_mode"] = mode
        profiles.append(profile)
    normalized["profiles"] = profiles
    return normalized


def save_knowledge_config(payload: dict[str, Any]) -> None:
    mapping = {
        "high_imitation": CONFIG_HIGH_IMITATION,
        "opening_phrases": CONFIG_OPENING_PHRASES,
        "opening_analyzer": CONFIG_OPENING_ANALYZER,
        "rewrite_templates": CONFIG_REWRITE_TEMPLATES,
        "layout_rules": CONFIG_LAYOUT_RULES,
        "symbol_rules": CONFIG_SYMBOL_RULES,
        "chapter_rules": CONFIG_CHAPTER_RULES,
    }
    for key, path in mapping.items():
        if key in payload:
            value = payload[key]
            if key == "opening_phrases":
                value = normalize_opening_library_data(value)
            elif key == "rewrite_templates":
                value = validate_rewrite_templates_config(value)
            write_json(path, value)


def default_opening_analyzer_config() -> dict[str, Any]:
    return {
        "name": "爆款开头拆解",
        "version": "website-20260818",
        "system_prompt": (
            "你是中文推文小说爆款开头拆解与入库模板专家。"
            "你的任务不是改写新文案，而是把爆款开头或有趣话题文案拆成后续 AI 改文可直接读取的开头骨架模板。"
            "必须只返回 JSON 对象，不要解释。"
        ),
        "user_prompt_template": (
            "【爆款文案 / 话题原文】\n{source_text}\n\n"
            "【当前适用风格类型】\n{current_style}\n\n"
            "【网站固定风格类型】\n{style_options}\n\n"
            "【补充要求】\n{extra_requirement}\n\n"
            "请拆解成可入库的开头词模板，返回 JSON："
            "{\"template_name\":\"模板名\",\"style\":\"从固定风格中选择一个适用风格类型\","
            "\"general_phrase\":\"保留句式骨架和剧情槽位的开头词内容\","
            "\"analysis\":\"拆解说明\",\"slot_hint\":\"槽位/适配提示\","
            "\"tags\":[\"标签1\"],\"linked_template_ids\":[]}"
        ),
        "response_mode": "json",
    }


def opening_analyzer_config() -> dict[str, Any]:
    data = read_json(CONFIG_OPENING_ANALYZER, {}) or {}
    if not isinstance(data, dict):
        data = {}
    return deep_merge(default_opening_analyzer_config(), data)


def normalize_opening_style(value: Any, fixed_styles: list[str] | None = None) -> str:
    text = clean_cell(value)
    fixed = fixed_styles or styles()
    if text in fixed:
        return text
    for style in fixed:
        if style and style in text:
            return style
    mapping = [
        ("现代女主", "现代女主"),
        ("现代女频", "现代女主"),
        ("现代虐", "现代虐文"),
        ("现代甜", "现代甜文"),
        ("现代悬疑", "现代悬疑"),
        ("现代", "现代通用"),
        ("古风虐", "古风虐文"),
        ("古风甜", "古风甜文"),
        ("古风", "古风通用"),
        ("年代虐", "年代虐文"),
        ("年代甜", "年代甜文"),
        ("年代", "年代通用"),
        ("都市", "男频都市"),
        ("男频", "男频都市"),
        ("玄幻", "玄幻"),
        ("历史", "历史"),
        ("奇葩", "家庭奇葩"),
        ("家庭伤感", "家庭伤感"),
        ("家庭", "家庭奇葩"),
        ("职场", "职场打脸"),
        ("BGM", "现代通用"),
        ("爆款", "现代通用"),
    ]
    for key, target in mapping:
        if key in text and target in fixed:
            return target
    return "现代通用" if "现代通用" in fixed else (fixed[0] if fixed else "")


def compact_json_note(value: Any) -> str:
    if value in (None, "", [], {}):
        return ""
    if isinstance(value, str):
        return value.strip()
    return json.dumps(value, ensure_ascii=False, indent=2)


def normalize_opening_item(item: dict[str, Any], index: int = 0, fixed_styles: list[str] | None = None) -> dict[str, Any]:
    fixed = fixed_styles or styles()
    raw_style = (
        item.get("style")
        or item.get("适用风格类型")
        or item.get("category")
        or item.get("开头分类")
        or item.get("hook_type")
        or ""
    )
    content = (
        item.get("content")
        or item.get("general_phrase")
        or item.get("template")
        or item.get("开头词内容")
        or ""
    )
    name = clean_cell(item.get("name") or item.get("template_name") or item.get("名称"))
    if not name:
        name = clean_cell(str(content)[:28]) or f"开头词{index + 1}"
    tags = []
    for value in normalize_items(item.get("tags")) + normalize_items(item.get("标签")):
        tag = clean_cell(value)
        if tag and tag not in tags:
            tags.append(tag)
    for value in (item.get("hook_type"), item.get("category")):
        tag = clean_cell(value)
        if tag and tag not in tags:
            tags.append(tag)

    slot_parts = []
    for key in ("sentence_map", "hook_chain", "detail_slots", "compression_rules", "reusable_variants", "adapt_notes", "risk_notes"):
        note = compact_json_note(item.get(key))
        if note:
            slot_parts.append(f"{key}:\n{note}")
    explicit_slot_hint = clean_cell(item.get("slot_hint") or item.get("槽位提示"))
    if explicit_slot_hint:
        slot_parts.insert(0, explicit_slot_hint)

    normalized = {
        "id": clean_cell(item.get("id")) or f"opening_{index + 1:03d}",
        "name": name,
        "style": normalize_opening_style(raw_style, fixed),
        "tags": tags,
        "content": str(content or "").strip(),
        "analysis": clean_cell(item.get("analysis") or item.get("拆解说明")),
        "slot_hint": "\n\n".join(part for part in slot_parts if part).strip(),
        "linked_template_ids": [
            clean_cell(value)
            for value in normalize_items(item.get("linked_template_ids"))
            if clean_cell(value)
        ],
        "enabled": item.get("enabled", True) is not False,
    }
    return normalized


def normalize_opening_library_data(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        data = {"items": normalize_items(data)}
    fixed = styles()
    items = []
    seen = set()
    for index, item in enumerate(normalize_items(data.get("items"))):
        if not isinstance(item, dict):
            continue
        normalized = normalize_opening_item(item, index, fixed)
        if not normalized["content"]:
            continue
        key = normalized["id"] or normalized["content"]
        if key in seen:
            continue
        seen.add(key)
        items.append(normalized)
    used_styles = unique_list([item["style"] for item in items if item.get("style")])
    return {
        "source": data.get("source") or "website",
        "updated_at": now_iso(),
        "styles": used_styles,
        "items": items,
    }


def normalize_opening_library() -> dict[str, Any]:
    normalized = normalize_opening_library_data(read_json(CONFIG_OPENING_PHRASES, {}) or {})
    write_json(CONFIG_OPENING_PHRASES, normalized)
    return {"ok": True, "summary": knowledge_counts(), "opening_phrases": normalized}


def save_opening_item(item: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise ValueError("开头词条目格式无效")
    normalized = normalize_opening_item(item, int(dt.datetime.now().timestamp()))
    if not normalized["content"]:
        raise ValueError("开头词内容不能为空")
    data = normalize_opening_library_data(read_json(CONFIG_OPENING_PHRASES, {}) or {})
    items = data["items"]
    target_id = clean_cell(normalized.get("id"))
    replaced = False
    for index, old in enumerate(items):
        if target_id and clean_cell(old.get("id")) == target_id:
            items[index] = normalized
            replaced = True
            break
    if not replaced:
        existing_names = {clean_cell(item.get("name")) for item in items}
        if normalized["name"] in existing_names:
            normalized["id"] = f"{normalized['id']}_{int(dt.datetime.now().timestamp())}"
        items.append(normalized)
    data["items"] = items
    data["styles"] = unique_list([item["style"] for item in items if item.get("style")])
    data["updated_at"] = now_iso()
    write_json(CONFIG_OPENING_PHRASES, data)
    return {"ok": True, "item": normalized, "opening_phrases": data, "summary": knowledge_counts()}


def analyze_opening_phrase(req: OpeningAnalyzeRequest) -> dict[str, Any]:
    source_text = str(req.source_text or "").strip()
    if not source_text:
        raise ValueError("请先粘贴爆款开头原文")
    cfg = app_config()
    if not ai_ready(cfg, "rewrite"):
        raise ValueError("AI改文模型还没有配置，无法拆解开头词")
    analyzer = opening_analyzer_config()
    selected_style = normalize_opening_style(req.style, styles()) if clean_cell(req.style) else ""
    variables = {
        "source_text": source_text,
        "current_style": selected_style or "让 AI 根据固定风格类型自动选择",
        "current_category": selected_style or "让 AI 根据固定风格类型自动选择",
        "style_options": "、".join(styles()),
        "extra_requirement": req.extra_requirement or "",
    }
    system_prompt = str(analyzer.get("system_prompt") or default_opening_analyzer_config()["system_prompt"])
    user_prompt = fill_prompt_template(str(analyzer.get("user_prompt_template") or ""), variables)
    def validate_opening_response(value: Any) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise ValueError("顶层必须是对象")
        if not clean_cell(value.get("general_phrase")):
            raise ValueError("缺少非空 general_phrase")
        ensure_ai_output_safe(value.get("general_phrase"), allowed_source=source_text, context="开头词骨架")
        return value

    parsed, _content = chat_completion_strict_json(
        [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        purpose="rewrite",
        temperature=0.2,
        context="开头词拆解响应",
        schema_validator=validate_opening_response,
    )
    if selected_style and not clean_cell(parsed.get("style")):
        parsed["style"] = selected_style
    item = normalize_opening_item(parsed, int(dt.datetime.now().timestamp()))
    return {"ok": True, "item": item, "raw": parsed, "model": ai_model_label("rewrite", cfg)}


def unique_list(items: list[Any]) -> list[Any]:
    result = []
    seen = set()
    for item in items:
        key = json.dumps(item, ensure_ascii=False, sort_keys=True) if isinstance(item, (dict, list)) else str(item)
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def normalize_header(value: str) -> str:
    return clean_cell(value).lower().replace(" ", "").replace("_", "").replace("-", "")


def alias_to_field(value: str) -> str:
    normalized = normalize_header(value)
    for field, aliases in HEADER_ALIASES.items():
        for alias in aliases:
            if normalize_header(alias) == normalized:
                return field
    return ""


def split_pasted_line(line: str) -> list[str]:
    line = line.rstrip("\r\n")
    if "\t" in line:
        return [clean_cell(item) for item in line.split("\t")]
    if "|" in line:
        return [clean_cell(item) for item in line.split("|")]
    if re.search(r"\s{2,}", line):
        return [clean_cell(item) for item in re.split(r"\s{2,}", line) if clean_cell(item)]
    if "," in line:
        try:
            return [clean_cell(item) for item in next(csv.reader(StringIO(line)))]
        except Exception:
            pass
    return [clean_cell(line)]


def parse_column_order(text: str) -> list[str]:
    result: list[str] = []
    for token in re.split(r"[\n\r\t,，、/|]+", text or ""):
        token = clean_cell(token)
        if not token:
            continue
        field = alias_to_field(token)
        if not field and normalize_header(token) in {"忽略", "跳过", "空", "ignore", "-"}:
            field = "ignore"
        if field:
            result.append(field)
    return result


def preset_columns(preset_id: str) -> list[str]:
    for item in COLUMN_PRESETS:
        if item["id"] == preset_id:
            return list(item["columns"])
    return []


def header_score(cells: list[str]) -> int:
    return len({alias_to_field(item) for item in cells if alias_to_field(item)})


def row_has_header(cells: list[str]) -> bool:
    return header_score(cells) >= 2


def book_id_from_url(value: Any) -> str:
    text = clean_cell(value)
    match = re.search(r"(?:bookid|book_id|bookId)\s*=\s*(\d{5,25})", text, flags=re.I)
    return match.group(1) if match else ""


def is_id_cell(value: Any) -> bool:
    return bool(re.fullmatch(r"\d{5,25}", clean_cell(value)))


def safe_book_id(value: Any) -> str:
    text = clean_cell(value)
    if re.fullmatch(r"u_[a-zA-Z0-9_-]+_\d{5,25}", text):
        return text
    from_url = book_id_from_url(text)
    if from_url:
        return from_url
    match = re.search(r"\d{5,25}", text)
    return match.group(0) if match else ""


def source_book_id_from_task_id(value: Any) -> str:
    text = clean_cell(value)
    match = re.search(r"(\d{5,25})$", text)
    return match.group(1) if match else safe_book_id(text)


def current_owner_type_and_id() -> tuple[str, str]:
    ctx = current_access_context()
    owner_type = clean_cell(ctx.get("owner_type")) or OWNER_LOCAL
    owner_id = clean_cell(ctx.get("owner_id")) or LOCAL_ADMIN_ID
    if owner_type not in {OWNER_LOCAL, OWNER_SYSTEM, OWNER_USER}:
        owner_type = OWNER_LOCAL
    return owner_type, owner_id


def task_storage_id(source_book_id: str, owner_type: str | None = None, owner_id: str | None = None) -> str:
    source_id = source_book_id_from_task_id(source_book_id)
    owner_type = clean_cell(owner_type) or current_owner_type_and_id()[0]
    owner_id = clean_cell(owner_id) or current_owner_type_and_id()[1]
    if owner_type == OWNER_USER:
        safe_owner = re.sub(r"[^a-zA-Z0-9_-]", "", owner_id) or "user"
        return f"u_{safe_owner}_{source_id}"
    return source_id


def task_owner_from_meta(meta: dict[str, Any] | None) -> tuple[str, str]:
    meta = meta or {}
    owner_type = clean_cell(meta.get("owner_type"))
    owner_id = clean_cell(meta.get("owner_id"))
    if not owner_type:
        source = clean_cell(meta.get("queue_source") or meta.get("parse_mode") or meta.get("push_source"))
        owner_type = OWNER_SYSTEM if source == "workbench_push" else OWNER_LOCAL
    if owner_type == OWNER_SYSTEM:
        owner_id = owner_id or SYSTEM_OWNER_ID
    elif owner_type == OWNER_USER:
        owner_id = owner_id or clean_cell(meta.get("user_id"))
    else:
        owner_type = OWNER_LOCAL
        owner_id = owner_id or LOCAL_ADMIN_ID
    return owner_type, owner_id


def apply_current_owner(row: dict[str, Any]) -> dict[str, Any]:
    owner_type, owner_id = current_owner_type_and_id()
    source_id = source_book_id_from_task_id(row.get("book_id"))
    row = dict(row)
    row["source_book_id"] = source_id
    row["book_id"] = task_storage_id(source_id, owner_type, owner_id)
    row["owner_type"] = owner_type
    row["owner_id"] = owner_id
    return row


def task_manual_gate_for_row(
    row: dict[str, Any],
    existing: dict[str, Any] | None = None,
    *,
    timestamp: str = "",
) -> dict[str, Any]:
    reasons: list[str] = []
    details: dict[str, Any] = {}
    owner_type = clean_cell(row.get("owner_type")) or current_owner_type_and_id()[0]
    source_id = source_book_id_from_task_id(row.get("source_book_id") or row.get("book_id"))
    target_time = parse_task_datetime(timestamp) or dt.datetime.now()
    if owner_type == OWNER_USER and source_id:
        admin_matches: list[str] = []
        for path in META_DIR.glob("*.json"):
            candidate = read_json(path, {}) or {}
            if not isinstance(candidate, dict):
                continue
            candidate_owner, _candidate_owner_id = task_owner_from_meta(candidate)
            if candidate_owner not in {OWNER_LOCAL, OWNER_SYSTEM}:
                continue
            candidate_source = source_book_id_from_task_id(
                candidate.get("source_book_id") or candidate.get("display_book_id") or candidate.get("book_id") or path.stem
            )
            if candidate_source != source_id:
                continue
            candidate_time = next(
                (
                    parsed
                    for parsed in (
                        parse_task_datetime(candidate.get(key))
                        for key in ("pushed_at", "last_pushed_at", "created_at", "updated_at")
                    )
                    if parsed
                ),
                None,
            )
            if candidate_time and candidate_time.date() == target_time.date():
                admin_matches.append(clean_cell(candidate.get("book_id")) or path.stem)
        if admin_matches:
            reasons.append("admin_same_day_priority")
            details["admin_task_ids"] = admin_matches
    if existing and existing.get("manual_required") is True:
        for reason in existing.get("manual_required_reasons") or []:
            if clean_cell(reason) and clean_cell(reason) not in reasons:
                reasons.append(clean_cell(reason))
    reason_text = "同一书籍当天已有管理员任务，需人工确认后执行" if "admin_same_day_priority" in reasons else "需人工确认后执行"
    return {"required": bool(reasons), "reasons": reasons, "reason": reason_text if reasons else "", "details": details}


def mark_task_manual_required(
    meta: dict[str, Any],
    reason: str,
    *,
    reasons: list[str] | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    meta = dict(meta or {})
    meta["manual_required"] = True
    meta["manual_required_reason"] = clean_cell(reason) or "需人工确认后执行"
    meta["manual_required_reasons"] = [clean_cell(item) for item in (reasons or []) if clean_cell(item)]
    meta["manual_required_details"] = dict(details or {})
    meta["queue_status"] = "manual_required"
    meta["status"] = "manual_required"
    meta["scheduled_manual_only"] = True
    meta["updated_at"] = now_iso()
    return meta


def execute_manual_task(book_id: str, req: TaskExecuteRequest) -> dict[str, Any]:
    book_id = safe_book_id(book_id)
    meta = require_task_visible(book_id)
    if meta.get("manual_required") is True and req.confirm is not True:
        return {
            "ok": False,
            "confirmation_required": True,
            "reason": clean_cell(meta.get("manual_required_reason")) or "需人工确认后执行",
            "reasons": meta.get("manual_required_reasons") or [],
        }
    meta["manual_required"] = False
    meta["manual_confirmed_at"] = now_iso()
    meta["queue_source"] = "manual_execute"
    meta["queue_status"] = "pending"
    meta["status"] = "manual_execute"
    meta["scheduled_manual_only"] = False
    meta.pop("scheduled_cancelled", None)
    meta["updated_at"] = now_iso()
    write_meta(book_id, meta)
    result = start_manual_queue_job(TaskBatchRequest(ids=[book_id], mode="selected"))
    return {"ok": result.get("started") is True or result.get("status") in {"running", "busy"}, **result}


def task_visible_to_current(meta: dict[str, Any] | None) -> bool:
    owner_type, owner_id = task_owner_from_meta(meta)
    ctx = current_access_context()
    if ctx.get("owner_type") == OWNER_USER:
        return owner_type == OWNER_USER and owner_id == clean_cell(ctx.get("owner_id"))
    return owner_type in {OWNER_LOCAL, OWNER_SYSTEM}


def task_owned_by_current(meta: dict[str, Any] | None) -> bool:
    """Return true only when the current identity owns the task being mutated."""
    owner_type, owner_id = task_owner_from_meta(meta)
    current_type, current_id = current_owner_type_and_id()
    if current_request_is_local_admin() and current_access_context().get("permanent_delete_authorized") is True:
        return True
    if current_type == OWNER_LOCAL:
        # Workbench-pushed system tasks are managed from the local admin view.
        return owner_type in {OWNER_LOCAL, OWNER_SYSTEM}
    return owner_type == current_type and owner_id == current_id


def require_task_visible(book_id: str) -> dict[str, Any]:
    meta = read_meta(book_id)
    if not meta:
        raise HTTPException(status_code=404, detail="任务不存在")
    if not task_visible_to_current(meta):
        raise HTTPException(status_code=403, detail="无权访问该任务")
    return meta


def task_access_context(book_id: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    owner_type, owner_id = task_owner_from_meta(meta or read_meta(book_id))
    if owner_type == OWNER_USER:
        account = find_account(user_id=owner_id) or {}
        return {
            "mode": "portal",
            "owner_type": OWNER_USER,
            "owner_id": owner_id,
            "user_id": owner_id,
            "username": clean_cell(account.get("username")),
            "is_local_admin": False,
        }
    return {"mode": "local", "owner_type": owner_type, "owner_id": owner_id, "is_local_admin": True}


def run_in_task_access_context(book_id: str, func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    token = CURRENT_ACCESS_CONTEXT.set(task_access_context(book_id))
    try:
        return func(*args, **kwargs)
    finally:
        CURRENT_ACCESS_CONTEXT.reset(token)


def safe_source_line_book_id(value: Any) -> str:
    text = clean_cell(value)
    from_url = book_id_from_url(text)
    if from_url:
        return from_url
    match = re.search(r"\d{10,25}", text)
    if match:
        return match.group(0)
    match = re.search(r"^\s*(\d{5,9})(?=\s|[\t,，|/]|$)", text)
    return match.group(1) if match else ""


# The project historically stored several gender labels after an encoding
# conversion. Keep those values readable, and also accept real Chinese labels
# from new pasted rows and AI responses.
def normalize_gender(value: Any) -> str:
    text = clean_cell(value)
    if not text:
        return ""
    male_values = {"男", "男频", "男性", "男生", "男向", "男性向", "��", "��Ƶ", "����", "����", "����", "��Ƶ��"}
    female_values = {"女", "女频", "女性", "女生", "女向", "女性向", "Ů", "ŮƵ", "Ů��", "Ů��", "Ů��", "ŮƵ��"}
    if text in male_values:
        return "男频" if any(token in text for token in ("男",)) else "��Ƶ"
    if text in female_values:
        return "女频" if any(token in text for token in ("女",)) else "ŮƵ"
    has_male = any(token in text for token in ("男频", "男性向", "男生", "男向", "��Ƶ", "����", "����", "����"))
    has_female = any(token in text for token in ("女频", "女性向", "女生", "女向", "ŮƵ", "Ů��", "Ů��", "Ů��"))
    if has_male and not has_female:
        return "男频" if any(token in text for token in ("男频", "男性向", "男生", "男向")) else "��Ƶ"
    if has_female and not has_male:
        return "女频" if any(token in text for token in ("女频", "女性向", "女生", "女向")) else "ŮƵ"
    return ""


def normalize_style_value(value: Any, fixed_styles: list[str]) -> str:
    text = clean_cell(value)
    if not text:
        return ""
    for style in fixed_styles:
        if text == style:
            return style
    for style in fixed_styles:
        if style and style in text:
            return style
    return ""


def empty_row() -> dict[str, Any]:
    return {field: "" for field in STANDARD_FIELDS}


def choose_book_id(row: dict[str, Any]) -> str:
    for key in ("book_id", "paid_book_id", "free_book_id"):
        book_id = safe_book_id(row.get(key, ""))
        if book_id:
            return book_id
    return safe_source_line_book_id(row.get("source_line", ""))


def enrich_row(row: dict[str, Any], fixed_styles: list[str], parse_mode: str, columns: list[str] | None = None) -> dict[str, Any]:
    row = dict(row)
    for key in STANDARD_FIELDS:
        row[key] = clean_cell(row.get(key, ""))
    row["book_id"] = choose_book_id(row)
    row["paid_book_id"] = safe_book_id(row.get("paid_book_id", ""))
    row["free_book_id"] = safe_book_id(row.get("free_book_id", ""))
    row["gender"] = normalize_gender(row.get("gender", ""))
    row["style"] = normalize_style_value(row.get("style", ""), fixed_styles)
    row["gender_source"] = "input" if row["gender"] else ""
    row["style_source"] = "input" if row["style"] else ""
    row["parse_mode"] = parse_mode
    row["parse_columns"] = [item for item in (columns or []) if item and item != "ignore"]
    return row


def infer_semantic_fields_from_cells(row: dict[str, Any], cells: list[str], fixed_styles: list[str]) -> dict[str, Any]:
    """Recover fields that a selected positional template could not express."""
    row = dict(row)
    row["gender"] = normalize_gender(row.get("gender", ""))
    row["style"] = normalize_style_value(row.get("style", ""), fixed_styles)
    for cell in cells:
        value = clean_cell(cell)
        if not value:
            continue
        if not row.get("gender"):
            gender = normalize_gender(value)
            if gender:
                row["gender"] = gender
                row["gender_source"] = "input"
        if not row.get("rating") and value.upper() in RATING_VALUES:
            row["rating"] = value.upper()
        if not row.get("style"):
            style = normalize_style_value(value, fixed_styles)
            if style:
                row["style"] = style
                row["style_source"] = "input"
    return row


def map_row_by_order(
    cells: list[str],
    order: list[str],
    fixed_styles: list[str],
    parse_mode: str,
) -> dict[str, Any]:
    row = empty_row()
    clean_cells = [clean_cell(cell) for cell in cells]
    for index, field in enumerate(order):
        if index >= len(clean_cells):
            break
        if not field or field == "ignore" or field not in row:
            continue
        if field in {"reason", "tags"} and index == len(order) - 1:
            row[field] = " ".join(item for item in clean_cells[index:] if item)
            break
        if row.get(field) and field in {"reason", "tags"}:
            row[field] = f"{row[field]} {clean_cells[index]}".strip()
        else:
            row[field] = clean_cells[index]
    row["source_line"] = "\t".join(clean_cells)
    row = infer_semantic_fields_from_cells(row, clean_cells, fixed_styles)
    return enrich_row(row, fixed_styles, parse_mode, order)


def merge_header_rows(header_rows: list[list[str]]) -> list[str]:
    width = max((len(row) for row in header_rows), default=0)
    headers = [""] * width
    for row in header_rows:
        for index, cell in enumerate(row):
            field = alias_to_field(cell)
            if field:
                headers[index] = field
    return headers


def parse_with_headers(
    raw_rows: list[list[str]],
    fixed_styles: list[str],
    parse_mode: str,
    max_scan_rows: int = 5,
) -> list[dict[str, Any]] | None:
    first_header_index = -1
    for index, cells in enumerate(raw_rows[:max_scan_rows]):
        if row_has_header(cells):
            first_header_index = index
            break
    if first_header_index < 0:
        return None

    last_header_index = first_header_index
    scan_limit = min(len(raw_rows), max_scan_rows)
    while last_header_index + 1 < scan_limit and row_has_header(raw_rows[last_header_index + 1]):
        last_header_index += 1

    headers = merge_header_rows(raw_rows[: last_header_index + 1])
    if len([item for item in headers if item]) < 2:
        return None

    rows = []
    for cells in raw_rows[last_header_index + 1 :]:
        if row_has_header(cells):
            continue
        rows.append(map_row_by_order(cells, headers, fixed_styles, parse_mode))
    return rows


def infer_no_header_row(cells: list[str], fixed_styles: list[str], parse_mode: str) -> dict[str, Any]:
    clean_cells = [clean_cell(cell) for cell in cells if clean_cell(cell)]
    row = empty_row()
    row["source_line"] = "\t".join(clean_cells)
    if not clean_cells:
        return enrich_row(row, fixed_styles, parse_mode)

    id_positions = [index for index, cell in enumerate(clean_cells) if is_id_cell(cell)]
    if len(id_positions) >= 2 and re.search(r"\d{4}[-/年]\d{1,2}", clean_cells[0]):
        row["free_book_id"] = clean_cells[id_positions[0]]
        row["paid_book_id"] = clean_cells[id_positions[1]]
        row["book_id"] = row["paid_book_id"]
        id_index = id_positions[1]
    elif id_positions:
        row["book_id"] = clean_cells[id_positions[0]]
        id_index = id_positions[0]
    else:
        id_index = -1

    metadata_indexes = set(id_positions)
    for index, cell in enumerate(clean_cells):
        gender = normalize_gender(cell)
        if gender and not row["gender"]:
            row["gender"] = gender
            metadata_indexes.add(index)
        if clean_cell(cell).upper() in RATING_VALUES and not row["rating"]:
            row["rating"] = clean_cell(cell).upper()
            metadata_indexes.add(index)

    for index in range(id_index + 1, len(clean_cells)):
        if index in metadata_indexes:
            continue
        row["book_name"] = clean_cells[index]
        metadata_indexes.add(index)
        break

    remaining = [cell for index, cell in enumerate(clean_cells) if index not in metadata_indexes and cell]
    if remaining:
        row["reason"] = " ".join(remaining)
        row["tags"] = " ".join(remaining)

    return enrich_row(row, fixed_styles, parse_mode)


def parse_book_ids_from_text(text: str) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r"\d{5,25}", str(text or "")):
        book_id = match.group(0)
        if book_id in seen:
            continue
        seen.add(book_id)
        result.append(book_id)
    return result


def parse_bookid_only_rows(text: str, fixed_styles: list[str] | None = None) -> list[dict[str, Any]]:
    return [
        enrich_row(
            {
                "book_id": book_id,
                "book_name": "",
                "style": "",
                "gender": "",
                "tags": "",
                "reason": "",
                "rating": "",
                "parse_mode": BOOKID_PARSE_MODE,
                "classify_status": "waiting_bookinfo",
                "source_line": book_id,
            },
            fixed_styles or styles(),
            BOOKID_PARSE_MODE,
        )
        for book_id in parse_book_ids_from_text(text)
    ]


def parse_books(
    text: str,
    column_order_text: str = "",
    fixed_styles: list[str] | None = None,
    parse_mode: str = "smart",
    column_preset_id: str = "",
) -> list[dict[str, Any]]:
    fixed_styles = list(fixed_styles or styles())
    mode = clean_cell(parse_mode) or "smart"
    if mode == BOOKID_PARSE_MODE:
        return parse_bookid_only_rows(text, fixed_styles)
    lines = [line for line in str(text or "").splitlines() if clean_cell(line)]
    raw_rows = [split_pasted_line(line) for line in lines]
    if not raw_rows:
        return []

    if mode not in {item["id"] for item in PARSE_MODES}:
        mode = "smart"

    order = []
    if mode in FIXED_MODE_COLUMNS:
        order = list(FIXED_MODE_COLUMNS[mode])
    elif column_preset_id:
        order = preset_columns(column_preset_id)
    elif mode == "custom":
        order = parse_column_order(column_order_text)

    if mode in {"header", "multi_header", "smart"}:
        header_rows = parse_with_headers(raw_rows, fixed_styles, mode, max_scan_rows=8 if mode == "multi_header" else 5)
        if header_rows is not None:
            return header_rows

    if order:
        return [map_row_by_order(cells, order, fixed_styles, mode) for cells in raw_rows if not row_has_header(cells)]

    return [infer_no_header_row(cells, fixed_styles, mode) for cells in raw_rows if not row_has_header(cells)]


def platform_by_id(platform_id: str) -> dict[str, Any]:
    for item in platforms():
        if str(item.get("id", "")).strip() == str(platform_id).strip():
            return dict(item)
    raise HTTPException(status_code=400, detail=f"未找到平台ID：{platform_id}")


def build_ai_url(base_url: str) -> str:
    url = str(base_url or "").strip()
    if not url:
        raise ValueError("AI 地址为空")
    if url.endswith("/chat/completions"):
        return url
    if url.endswith("/v1"):
        return url + "/chat/completions"
    if url.endswith("/"):
        return url.rstrip("/") + "/v1/chat/completions"
    if "/v1/" in url:
        return url
    return url + "/v1/chat/completions"


def resolve_ai_settings(purpose: str, cfg: dict[str, Any] | None = None, override: dict[str, Any] | None = None) -> dict[str, Any]:
    if override is not None:
        return coerce_ai_settings(override)
    cfg = normalize_app_config(cfg or app_config())
    assignment_id = clean_cell((cfg.get("ai_assignments") or {}).get(purpose)) or "__current__"
    if assignment_id != "__current__":
        for preset in cfg.get("ai_presets") or []:
            if clean_cell(preset.get("id")) == assignment_id:
                return coerce_ai_settings(preset)
    return coerce_ai_settings(cfg.get("ai"))


def ai_ready(cfg: dict[str, Any] | None = None, purpose: str = "classifier") -> bool:
    ai = resolve_ai_settings(purpose, cfg)
    return bool(clean_cell(ai.get("base_url")) and clean_cell(ai.get("model")))


def ai_model_label(purpose: str, cfg: dict[str, Any] | None = None) -> str:
    settings = resolve_ai_settings(purpose, cfg)
    return clean_cell(settings.get("model"))


def ai_max_concurrency(purpose: str = "rewrite", cfg: dict[str, Any] | None = None) -> int:
    settings = resolve_ai_settings(purpose, cfg)
    return max(1, min(parse_int(settings.get("max_concurrency"), DEFAULT_AI_SETTINGS["max_concurrency"]), 32))


def ai_credential_key(settings: dict[str, Any]) -> str:
    base_url = clean_cell(settings.get("base_url")).rstrip("/").lower()
    api_key = clean_cell(settings.get("api_key"))
    return hashlib.sha256(f"{base_url}|{api_key}".encode("utf-8")).hexdigest()


def ai_circuit_before_request(credential_key: str, *, allow_manual_probe: bool = False) -> None:
    # Circuit blocking is intentionally disabled.  Every logical AI call is
    # allowed to reach the configured provider and execute its own retry_times.
    # The account-scoped configured semaphore remains the only shared limiter.
    return None


def ai_circuit_record_success(credential_key: str) -> None:
    with AI_CIRCUIT_LOCK:
        AI_CIRCUIT_STATES.pop(credential_key, None)


def ai_circuit_record_failure(credential_key: str, retry_after_seconds: float = 0) -> None:
    # Retained as a compatibility hook for existing callers.  Failures are
    # tracked on the task itself after the configured immediate attempts are
    # exhausted; they never create a credential-wide block.
    return None


def ai_retry_after_seconds(response: requests.Response) -> float:
    value = clean_cell(response.headers.get("Retry-After"))
    if not value:
        return 0
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 0


def ai_request_semaphore(
    purpose: str,
    limit: int,
    settings: dict[str, Any] | None = None,
) -> threading.BoundedSemaphore:
    # Each account owns its own concurrency budget.  Classifier, sensitive
    # processing and rewriting for one account share that account's gate, but
    # another account never consumes or changes it even if both happen to use
    # the same upstream URL/key.
    owner_type, owner_id = current_owner_type_and_id()
    owner_key = f"{clean_cell(owner_type) or OWNER_LOCAL}:{clean_cell(owner_id) or LOCAL_ADMIN_ID}"
    if settings is None:
        key = f"legacy:{owner_key}:{clean_cell(purpose) or 'default'}"
    else:
        credential_key = ai_credential_key(settings)
        key = f"owner:{owner_key}:credential:{credential_key}"
    limit = max(1, min(int(limit or 1), 32))
    with AI_REQUEST_LOCK:
        current = AI_REQUEST_SEMAPHORES.get(key)
        if not current or current[0] != limit:
            current = (limit, threading.BoundedSemaphore(limit))
            AI_REQUEST_SEMAPHORES[key] = current
        return current[1]


class AIOutputRejectedError(RuntimeError):
    """A syntactically successful AI call whose body is unsafe to persist."""

    def __init__(
        self,
        message: str,
        *,
        reason_code: str = "ai_output_rejected",
        response_text: str = "",
        attempt_count: int = 1,
    ) -> None:
        super().__init__(message)
        response = str(response_text or "")
        self.reason_code = clean_cell(reason_code) or "ai_output_rejected"
        self.response_hash = hashlib.sha256(response.encode("utf-8", errors="replace")).hexdigest() if response else ""
        self.preview = re.sub(r"\s+", " ", response).strip()[:300]
        self.attempt_count = max(1, int(attempt_count or 1))


AI_OUTPUT_PROVIDER_MARKERS: tuple[tuple[str, str], ...] = (
    ("the prompt could not be submitted", "provider_policy_rejection"),
    ("generative ai prohibited use", "provider_policy_rejection"),
    ("try rephrasing the prompt", "provider_policy_rejection"),
    ("send feedback", "provider_policy_rejection"),
    ("policies.google.com/terms/generative-ai/use-policy", "provider_policy_rejection"),
    ("ai.google.dev/gemini-api/docs/troubleshooting", "provider_policy_rejection"),
    ("as an ai language model", "provider_policy_rejection"),
    ("i cannot assist with", "provider_policy_rejection"),
    ("i can't assist with", "provider_policy_rejection"),
    ("i am unable to comply", "provider_policy_rejection"),
    ("content policy", "provider_policy_rejection"),
    ("safety policy", "provider_policy_rejection"),
    ("too many requests", "provider_service_error"),
    ("rate limit", "provider_service_error"),
    ("insufficient quota", "provider_service_error"),
    ("quota exceeded", "provider_service_error"),
    ("service unavailable", "provider_service_error"),
    ("bad gateway", "provider_service_error"),
    ("gateway timeout", "provider_service_error"),
    ("traceback (most recent call last)", "provider_system_error"),
)


def ai_output_rejection(
    content: Any,
    reason_code: str,
    detail: str,
    *,
    attempt_count: int = 1,
) -> AIOutputRejectedError:
    return AIOutputRejectedError(
        f"AI 返回异常，已拦截并等待重试：{clean_cell(detail) or clean_cell(reason_code)}",
        reason_code=reason_code,
        response_text=str(content or ""),
        attempt_count=attempt_count,
    )


def strip_complete_ai_code_fence(content: Any) -> tuple[str, bool]:
    text = str(content or "").lstrip("\ufeff").strip()
    match = re.fullmatch(r"```(?:json|text)?\s*\n?(.*?)\n?```", text, flags=re.I | re.S)
    if not match:
        return text, False
    return match.group(1).strip(), True


def detect_ai_output_pollution(content: Any, *, allowed_source: str = "") -> tuple[str, str] | None:
    """Detect provider/system output without rejecting ordinary English prose."""
    text = str(content or "")
    normalized = text.lstrip("\ufeff").strip()
    if not normalized:
        return "empty_output", "AI 返回为空"
    lowered = normalized.lower()
    source_lower = str(allowed_source or "").lower()
    if "\ufffd" in normalized:
        return "encoding_artifact", "正文包含无法解码的替换字符"
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", normalized):
        return "encoding_artifact", "正文包含非法控制字符"
    if normalized.count("\\n") >= 3 and "\\n" not in str(allowed_source or ""):
        return "escaped_newline_artifact", "正文包含未还原的转义换行符"
    # A response envelope at the beginning is never business prose.  Check
    # escaped quotes as well so a double-encoded JSON document cannot pass as
    # an ordinary string containing literal ``\\n`` sequences.
    protocol_probe = normalized[:2000].replace('\\"', '"')
    if (
        re.match(r"^\s*(?:['\"]\s*)?[\[{]", protocol_probe)
        and re.search(r'"changed_lines"\s*:', protocol_probe)
        and re.search(r'"(?:id|line_no)"\s*:', protocol_probe)
    ):
        return "json_artifact", "正文开头包含 AI 响应 JSON 外壳"
    for marker, reason_code in AI_OUTPUT_PROVIDER_MARKERS:
        if marker in lowered:
            return reason_code, marker
    if re.search(r"<!doctype\s+html|<html(?:\s|>)|<body(?:\s|>)", lowered, flags=re.I):
        return "provider_html_error", "HTML 错误页"
    if re.search(r"(?:^|\n)\s*(?:[\w.]+error|exception)\s*:\s*[^\n]+", normalized, flags=re.I):
        return "provider_system_error", "异常堆栈或错误信息"
    if "```" in normalized and "```" not in str(allowed_source or ""):
        return "format_artifact", "输出中包含代码围栏"
    json_field = re.search(r"(?m)^\s*\"?(id|changed_lines|line_no)\"?\s*:\s*", normalized)
    if json_field:
        matched_line = json_field.group(0).strip().lower()
        if not source_lower or matched_line not in source_lower:
            return "json_artifact", f"正文中泄漏 JSON 字段 {json_field.group(1)}"
    if re.match(r"^\s*[\[{]", normalized) and re.search(r"\"(?:id|changed_lines|line_no)\"\s*:", normalized):
        return "json_artifact", "正文中包含 JSON 包装"
    return None


def ensure_ai_output_safe(content: Any, *, allowed_source: str = "", context: str = "") -> str:
    text = str(content or "")
    rejected = detect_ai_output_pollution(text, allowed_source=allowed_source)
    if rejected:
        reason_code, detail = rejected
        label = f"{context}：{detail}" if clean_cell(context) else detail
        raise ai_output_rejection(text, reason_code, label)
    return text


def parse_strict_ai_json_document(content: Any, *, context: str = "AI JSON") -> Any:
    raw = str(content or "")
    text, _fenced = strip_complete_ai_code_fence(raw)
    rejected = detect_ai_output_pollution(text)
    if rejected and rejected[0] not in {"json_artifact", "escaped_newline_artifact"}:
        reason_code, detail = rejected
        raise ai_output_rejection(raw, reason_code, f"{context}：{detail}")
    try:
        return json.loads(text)
    except Exception as exc:
        raise ai_output_rejection(raw, "invalid_json", f"{context}不是完整合法 JSON：{exc}") from exc


def parse_ai_json_content(content: str) -> Any:
    text = str(content or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    candidates = [text]
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char not in "[{":
            continue
        try:
            candidate, _end = decoder.raw_decode(text[index:])
        except Exception:
            continue
        candidates.append(json.dumps(candidate, ensure_ascii=False))
    last_error: Exception | None = None
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except Exception as exc:
            last_error = exc
    raise ValueError(f"AI 返回不是有效 JSON：{last_error}")


def extract_ai_response_text(value: Any) -> str:
    """Read text from common OpenAI-compatible response shapes."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(part for part in (extract_ai_response_text(item) for item in value) if part)
    if not isinstance(value, dict):
        return ""
    for key in (
        "content",
        "text",
        "output_text",
        "reasoning_content",
        "reasoning",
        "message",
        "delta",
        "response",
        "result",
        "choices",
        "output",
    ):
        if key not in value:
            continue
        text = extract_ai_response_text(value.get(key))
        if text:
            return text
    return ""


def build_ai_payload(messages: list[dict[str, str]], settings: dict[str, Any], temperature: float | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": clean_cell(settings.get("model")),
        "messages": messages,
        "temperature": temperature if temperature is not None else settings.get("temperature", 0.45),
    }
    if settings.get("stream"):
        payload["stream"] = True
    if settings.get("json_mode"):
        payload["response_format"] = {"type": "json_object"}
    for config_key, payload_key in (
        ("max_tokens", "max_tokens"),
        ("top_p", "top_p"),
        ("presence_penalty", "presence_penalty"),
        ("frequency_penalty", "frequency_penalty"),
    ):
        value = settings.get(config_key)
        if value not in ("", None):
            payload[payload_key] = value
    if settings.get("enable_thinking"):
        payload["thinking"] = {"type": "enabled"}
    if settings.get("disable_thinking"):
        payload["thinking"] = {"type": "disabled"}
    extra = clean_cell(settings.get("extra_body_json"))
    if extra:
        parsed = json.loads(extra)
        if not isinstance(parsed, dict):
            raise ValueError("额外JSON必须是对象")
        payload.update(parsed)
    return payload


def parse_streaming_chat_response(response: requests.Response) -> str:
    chunks: list[str] = []
    for line in response.iter_lines(decode_unicode=True):
        if not line:
            continue
        text = str(line).strip()
        if text.startswith("data:"):
            text = text[5:].strip()
        if text == "[DONE]":
            break
        try:
            item = json.loads(text)
        except Exception:
            continue
        choice = (item.get("choices") or [{}])[0]
        delta = choice.get("delta") or {}
        message = choice.get("message") or {}
        chunks.append(extract_ai_response_text(delta) or extract_ai_response_text(message))
    return "".join(chunks)


def chat_completion(
    messages: list[dict[str, str]],
    purpose: str = "classifier",
    temperature: float | None = None,
    override_settings: dict[str, Any] | None = None,
) -> str:
    cfg = app_config()
    settings = resolve_ai_settings(purpose, cfg, override_settings)
    url = build_ai_url(clean_cell(settings.get("base_url")))
    payload = build_ai_payload(messages, settings, temperature)
    headers = {"Content-Type": "application/json"}
    key = clean_cell(settings.get("api_key"))
    if key:
        headers["Authorization"] = "Bearer " + key
    timeout = int(settings.get("timeout_seconds") or 180)
    configured_limit = max(1, min(parse_int(settings.get("max_concurrency"), 1), 32))
    attempts = max(1, min(parse_int(settings.get("retry_times"), 0) + 1, 6))
    credential_key = ai_credential_key(settings)
    last_error: Exception | None = None
    # Every logical call reaches the provider and all configured retries are
    # real requests. No previous task or account failure can block this call.
    ai_circuit_before_request(credential_key)
    for attempt in range(1, attempts + 1):
        try:
            semaphore = ai_request_semaphore(purpose, configured_limit, settings)
            with semaphore:
                response = requests.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=timeout,
                    stream=bool(settings.get("stream")),
                )
        except requests.RequestException as exc:
            ai_circuit_record_failure(credential_key)
            last_error = AIServiceUnavailableError(
                ai_exhausted_error_message(exc, attempts),
                request_attempted=True,
                attempt_count=attempts,
            )
            if attempt < attempts:
                time.sleep(min(AI_INLINE_RETRY_MAX_SECONDS, 1.5 * attempt))
                continue
            raise last_error from exc
        if response.status_code >= 400:
            error = f"AI请求失败 HTTP {response.status_code}: {response.text[:800]}"
            if is_ai_service_unavailable_error(error):
                retry_after = ai_retry_after_seconds(response)
                ai_circuit_record_failure(credential_key, retry_after)
                last_error = AIServiceUnavailableError(
                    ai_exhausted_error_message(error, attempts),
                    request_attempted=True,
                    retry_after_seconds=retry_after,
                    attempt_count=attempts,
                )
                if attempt < attempts:
                    time.sleep(
                        min(
                            AI_INLINE_RETRY_MAX_SECONDS,
                            max(retry_after, 1.5 * attempt),
                        )
                    )
                    continue
                raise last_error
            ai_circuit_record_success(credential_key)
            raise RuntimeError(error)
        if settings.get("stream"):
            content = parse_streaming_chat_response(response)
        else:
            try:
                data = response.json()
            except ValueError:
                content = response.text or ""
            else:
                content = extract_ai_response_text(data)
        if clean_cell(content):
            ai_circuit_record_success(credential_key)
            return content
        ai_circuit_record_failure(credential_key)
        last_error = AIServiceUnavailableError(
            ai_exhausted_error_message("AI 返回为空", attempts),
            request_attempted=True,
            attempt_count=attempts,
        )
        if attempt < attempts:
            time.sleep(min(AI_INLINE_RETRY_MAX_SECONDS, 1.5 * attempt))
            continue
        raise last_error
    if last_error:
        raise last_error
    raise AIServiceUnavailableError(
        ai_exhausted_error_message("AI 请求暂时不可用", attempts),
        request_attempted=True,
        attempt_count=attempts,
    )


def chat_completion_strict_json(
    messages: list[dict[str, str]],
    *,
    purpose: str,
    temperature: float | None,
    context: str,
    schema_validator: Callable[[Any], Any] | None = None,
) -> tuple[Any, str]:
    """Retry content-contract failures without opening the credential circuit."""
    base_messages = [dict(item) for item in messages]
    current_messages = base_messages
    seen_hashes: dict[str, int] = {}
    last_error: AIOutputRejectedError | None = None
    for attempt in range(1, 4):
        content = chat_completion(current_messages, purpose=purpose, temperature=temperature)
        try:
            parsed = parse_strict_ai_json_document(content, context=context)
            if schema_validator is not None:
                parsed = schema_validator(parsed)
            return parsed, content
        except AIOutputRejectedError as exc:
            rejected = exc
        except Exception as exc:
            rejected = ai_output_rejection(content, "schema_error", f"{context}结构不正确：{exc}")
        rejected.attempt_count = attempt
        last_error = rejected
        if rejected.response_hash:
            seen_hashes[rejected.response_hash] = seen_hashes.get(rejected.response_hash, 0) + 1
        append_system_log(
            "ai_output_rejected",
            {
                "context": context,
                "purpose": purpose,
                "reason_code": rejected.reason_code,
                "response_hash": rejected.response_hash,
                "preview": rejected.preview,
                "attempt": attempt,
            },
        )
        if attempt >= 3 or (rejected.response_hash and seen_hashes[rejected.response_hash] >= 2):
            break
        current_messages = [dict(item) for item in base_messages]
        if current_messages:
            current_messages[-1]["content"] = str(current_messages[-1].get("content") or "") + (
                "\n\n上次返回未通过校验。只返回一个完整合法 JSON 对象；"
                "不要 Markdown 围栏、解释、链接或 JSON 之外的任何文字。"
            )
    if last_error is not None:
        raise last_error
    raise AIOutputRejectedError("AI 返回异常，已拦截并等待重试。")


CLASSIFIER_RESULT_WRAPPER_KEYS = (
    "results",
    "items",
    "data",
    "result",
    "classifications",
    "classification",
    "output",
)


def normalize_classifier_result_items(value: Any, inherited_book_id: str = "") -> list[dict[str, Any]]:
    """Normalize common single-item and wrapped classifier response shapes."""
    if isinstance(value, list):
        items: list[dict[str, Any]] = []
        for item in value:
            items.extend(normalize_classifier_result_items(item, inherited_book_id))
        return items
    if not isinstance(value, dict):
        return []

    if any(clean_cell(value.get(key)) for key in ("style", "gender")):
        item = dict(value)
        if inherited_book_id and not clean_cell(item.get("book_id")):
            item["book_id"] = inherited_book_id
        return [item]

    for key in CLASSIFIER_RESULT_WRAPPER_KEYS:
        if key not in value:
            continue
        items = normalize_classifier_result_items(value.get(key), inherited_book_id)
        if items:
            return items

    items = []
    for key, item in value.items():
        if not isinstance(item, (dict, list)):
            continue
        key_book_id = safe_book_id(key)
        items.extend(normalize_classifier_result_items(item, key_book_id or inherited_book_id))
    return items


def classifier_result_for_row(parsed: Any, row: dict[str, Any]) -> dict[str, Any] | None:
    items = normalize_classifier_result_items(parsed)
    if not items:
        return None
    expected_id = clean_cell(row.get("book_id"))
    expected_source_id = source_book_id_from_task_id(expected_id)
    for item in items:
        item_id = clean_cell(item.get("book_id") or item.get("id"))
        if item_id == expected_id:
            return item
        if item_id and source_book_id_from_task_id(item_id) == expected_source_id:
            return item
    return items[0] if len(items) == 1 else None


def classifier_prompt_for_row(row: dict[str, Any], fixed_styles: list[str]) -> tuple[str, str]:
    item = {
        "row_number": row.get("row_number"),
        "book_id": row.get("book_id", ""),
        "book_name": row.get("book_name", ""),
        "existing_gender": row.get("gender", ""),
        "existing_style": row.get("style", ""),
        "tags": row.get("tags", ""),
        "reason": row.get("reason", ""),
        "category": row.get("category", ""),
        "abstract": row.get("abstract", ""),
        "rating": row.get("rating", ""),
        "source_line": row.get("source_line", ""),
    }
    system_prompt = (
        "You classify one book row. Always return one fixed style for this row. "
        "If existing_gender is empty, also determine gender; if it is already valid, preserve it. "
        "Gender must be exactly 男频 or 女频. Values such as S, A, B, C are ratings, never gender. "
        "Use book_name, tags, reason, category, abstract, rating, and source_line as evidence. "
        "Return JSON only with results containing row_number, book_id, style, gender, confidence, and reason."
    )
    user_prompt = json.dumps(
        {
            "fixed_styles": fixed_styles,
            "item": item,
            "required_format": {
                "results": [
                    {
                        "row_number": "数字",
                        "book_id": "书籍ID",
                        "style": "固定风格类型之一",
                        "gender": "男频或女频",
                        "confidence": "0.00-1.00",
                        "reason": "一句话依据",
                    }
                ]
            },
        },
        ensure_ascii=False,
    )
    return system_prompt, user_prompt


def classify_single_row(
    row: dict[str, Any],
    fixed_styles: list[str],
    cfg: dict[str, Any],
    classifier_model: str,
) -> tuple[dict[str, Any], str]:
    row = dict(row)
    row["classifier_model"] = classifier_model
    system_prompt, user_prompt = classifier_prompt_for_row(row, fixed_styles)
    retries = 2
    last_error = ""
    last_service_error = False
    last_output_rejected = False
    rejection_hashes: dict[str, int] = {}
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    for attempt in range(1, retries + 2):
        try:
            content = chat_completion(
                messages,
                purpose="classifier",
                temperature=0,
            )
            parsed = parse_strict_ai_json_document(content, context="分类响应")
            item = classifier_result_for_row(parsed, row)
            if not item:
                raise ai_output_rejection(content, "schema_error", "分类结构中没有当前任务的可用结果")

            ai_style = normalize_style_value(item.get("style"), fixed_styles)
            if ai_style:
                row["style"] = ai_style
                row["style_source"] = "ai"
            elif not row.get("style"):
                raise ai_output_rejection(content, "schema_error", f"返回风格不在固定列表：{clean_cell(item.get('style'))}")

            if not row.get("gender"):
                ai_gender = normalize_gender(item.get("gender"))
                if ai_gender:
                    row["gender"] = ai_gender
                    row["gender_source"] = "ai"
            if not row.get("gender"):
                raise ai_output_rejection(content, "schema_error", "分类结果缺少有效男女频")

            row["classify_status"] = "classified"
            row["classify_error"] = ""
            row["classify_confidence"] = clean_cell(item.get("confidence"))
            row["classify_reason"] = clean_cell(item.get("reason"))
            return row, ""
        except Exception as exc:
            last_error = str(exc)
            last_service_error = isinstance(exc, AIServiceUnavailableError) or is_ai_service_unavailable_error(exc)
            last_output_rejected = isinstance(exc, AIOutputRejectedError)
            if last_output_rejected:
                if exc.response_hash:
                    rejection_hashes[exc.response_hash] = rejection_hashes.get(exc.response_hash, 0) + 1
                append_system_log(
                    "ai_output_rejected",
                    {
                        "context": "classifier",
                        "book_id": clean_cell(row.get("book_id")),
                        "reason_code": exc.reason_code,
                        "response_hash": exc.response_hash,
                        "preview": exc.preview,
                        "attempt": attempt,
                    },
                )
                messages = [
                    {"role": "system", "content": system_prompt},
                    {
                        "role": "user",
                        "content": user_prompt + "\n\n上次返回不合格。只返回一个完整 JSON 对象，不要代码围栏、解释或附加正文。",
                    },
                ]
                if exc.response_hash and rejection_hashes[exc.response_hash] >= 2:
                    break
            # Network/service retries are already exhausted inside
            # chat_completion according to the configured retry count.  The
            # outer classifier loop is only for malformed model output; using
            # it for network failures multiplied 3 configured attempts into 9.
            if last_service_error and not last_output_rejected:
                break
            if attempt <= retries:
                time.sleep(1.2 * attempt)

    row["classify_status"] = "waiting_ai_service" if (last_service_error or last_output_rejected) else "waiting_classify"
    row["classify_error"] = (
        last_error
        if last_output_rejected
        else (ai_waiting_error_message(last_error) if last_service_error else last_error)
    )
    return row, row["classify_error"]


def classify_missing_rows(
    rows: list[dict[str, Any]],
    on_result: Callable[[dict[str, Any], str, int, int], None] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    fixed_styles = styles()
    pending = [
        dict(row, row_number=index)
        for index, row in enumerate(rows, start=1)
        if row.get("book_id")
    ]
    if not pending:
        return rows, []

    cfg = app_config()
    classifier_model = ai_model_label("classifier", cfg)
    if not ai_ready(cfg, "classifier"):
        errors = []
        completed = 0
        for row in rows:
            if row.get("book_id"):
                row["classify_status"] = "waiting_ai_config"
                row["classify_error"] = "AI分类配置为空，已保留任务，配置后可重新判断"
                row["classifier_model"] = classifier_model
                errors.append(f"{row.get('book_id')} 等待AI分类配置")
                completed += 1
                if on_result:
                    on_result(dict(row), row["classify_error"], completed, len(pending))
        return rows, errors

    updated_by_row: dict[int, dict[str, Any]] = {}
    errors: list[str] = []
    workers = min(len(pending), ai_max_concurrency("classifier", cfg))
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        future_map = {}
        for row in pending:
            worker_context = contextvars.copy_context()
            future = pool.submit(
                worker_context.run,
                classify_single_row,
                row,
                fixed_styles,
                cfg,
                classifier_model,
            )
            future_map[future] = row

        completed = 0
        for future in as_completed(future_map):
            source_row = future_map[future]
            row_number = int(source_row.get("row_number") or 0)
            try:
                updated, error = future.result()
            except Exception as exc:
                updated = dict(source_row)
                error = str(exc)
                updated["classifier_model"] = classifier_model
                updated["classify_status"] = "waiting_classify"
                updated["classify_error"] = error
            updated_by_row[row_number] = updated
            completed += 1
            if error:
                errors.append(f"{source_row.get('book_id')}: {error}")
            if on_result:
                on_result(dict(updated), error, completed, len(pending))

    for index, row in enumerate(rows, start=1):
        updated = updated_by_row.get(index)
        if not updated:
            continue
        updated.pop("row_number", None)
        row.update(updated)
    return rows, errors


def meta_path(book_id: str) -> Path:
    return META_DIR / f"{book_id}.json"


def original_path(book_id: str) -> Path:
    return ORIGINAL_DIR / f"{book_id}.txt"


def ai_path(book_id: str, index: int) -> Path:
    return AI_DIR / f"ai{index}" / f"{book_id}.txt"


def layout_version_path(root: Path, book_id: str, version: str) -> Path:
    task_id = safe_book_id(book_id)
    name = clean_cell(version)
    if not task_id or not re.fullmatch(r"(?:original|ai[1-9][0-9]*)", name):
        raise ValueError("排版任务或版本无效")
    return root / name / f"{task_id}.txt"


def layout_text_hash(value: str) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()


def store_layout_source(book_id: str, version: str, source: str, output: str, current: str = "") -> dict[str, Any]:
    path = layout_version_path(LAYOUT_SOURCE_DIR, book_id, version)
    record = {
        "source_hash": layout_text_hash(source), "output_hash": layout_text_hash(output),
        "input_hash": layout_text_hash(current) if current else "", "version": 1,
    }
    write_layout_text_atomic(path, source)
    write_layout_text_atomic(path.with_suffix(".json"), json.dumps(record, ensure_ascii=False))
    return record


def verified_layout_source(book_id: str, version: str, current: str, meta: dict[str, Any]) -> tuple[str, bool]:
    records = meta.get("smart_layout_records") if isinstance(meta.get("smart_layout_records"), dict) else {}
    path = layout_version_path(LAYOUT_SOURCE_DIR, book_id, version)
    saved = records.get(version) if isinstance(records.get(version), dict) else {}
    journal = read_json(path.with_suffix(".json"), {}) or {}
    current_hash = layout_text_hash(current)
    candidates = [record for record in (saved, journal) if isinstance(record, dict) and current_hash in {record.get("output_hash"), record.get("input_hash")}]
    if not candidates:
        return current, False
    try:
        source = path.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError, UnicodeError):
        return current, False
    if any(record.get("source_hash") == layout_text_hash(source) for record in candidates):
        return source, True
    return current, False


def layout_source_for_reapply(book_id: str, version: str, current: str, meta: dict[str, Any]) -> str:
    return verified_layout_source(book_id, version, current, meta)[0]


def task_layout_paths(book_id: str) -> list[Path]:
    task_id = safe_book_id(book_id)
    if not task_id:
        return []
    result: list[Path] = []
    for root in (LAYOUT_SOURCE_DIR, LAYOUT_BACKUP_DIR):
        if not root.is_dir():
            continue
        for folder in root.iterdir():
            if folder.is_dir() and re.fullmatch(r"(?:original|ai[1-9][0-9]*)", folder.name):
                result.append(folder / f"{task_id}.txt")
                if root == LAYOUT_SOURCE_DIR:
                    result.append(folder / f"{task_id}.json")
                else:
                    result.append(folder / f"{task_id}.before_restore.txt")
    return result


def layout_recovery_path(book_id: str, version: str, meta: dict[str, Any]) -> Path | None:
    """Use a backup only if it belongs to the currently displayed version."""
    source = layout_version_path(LAYOUT_SOURCE_DIR, book_id, version)
    backup = layout_version_path(LAYOUT_BACKUP_DIR, book_id, version)
    target = original_path(book_id) if version == "original" else ai_path(book_id, int(version[2:]))
    try:
        current_hash = layout_text_hash(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return None
    records = meta.get("smart_layout_records") if isinstance(meta.get("smart_layout_records"), dict) else {}
    journal = read_json(source.with_suffix(".json"), {}) or {}
    candidates = [entry for entry in (records.get(version), journal) if isinstance(entry, dict) and entry.get("output_hash") == current_hash]
    for path, key in ((backup, "input_hash"), (source, "source_hash")):
        try:
            saved_hash = layout_text_hash(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError):
            continue
        if any(entry.get(key) and entry.get(key) == saved_hash for entry in candidates):
            return path
    return None


def task_layout_restore_versions(book_id: str, meta: dict[str, Any]) -> list[str]:
    """List only the current task's versions which have a saved layout source."""
    versions: set[str] = set()
    for root in (LAYOUT_BACKUP_DIR, LAYOUT_SOURCE_DIR):
        if not root.is_dir():
            continue
        for folder in root.iterdir():
            if folder.is_dir() and re.fullmatch(r"(?:original|ai[1-9][0-9]*)", folder.name):
                if (folder / f"{safe_book_id(book_id)}.txt").is_file() and layout_recovery_path(book_id, folder.name, meta):
                    versions.add(folder.name)
    return sorted(versions, key=lambda name: (name != "original", int(name[2:]) if name.startswith("ai") else 0))


def log_path(book_id: str) -> Path:
    return LOG_DIR / f"{book_id}.jsonl"


def read_meta(book_id: str) -> dict[str, Any]:
    return dict(read_json(meta_path(book_id), {}) or {})


def task_queue_index_entry(book_id: str, meta: dict[str, Any], sort_time: float | None = None) -> dict[str, Any]:
    """Build the constant-time queue projection used by polling endpoints."""
    owner_type, owner_id = task_owner_from_meta(meta)
    queue_status = clean_cell(meta.get("queue_status"))
    original_status = clean_cell(meta.get("original_status"))
    status = clean_cell(meta.get("status"))
    lease_expires = parse_task_datetime(meta.get("queue_lease_expires_at"))
    processing = queue_status == "processing" or bool(
        clean_cell(meta.get("queue_lease_id"))
        and lease_expires
        and lease_expires > dt.datetime.now()
    )
    terminal = queue_status in {"done", "manual_required", "scheduled_waiting"}
    excluded = bool(
        meta.get("manual_required") is True
        or meta.get("scheduled_cancelled") is True
        or original_status in {"too_short", "skipped_short_original", "process_failed", "original_process_failed"}
    )
    active_queue_status = queue_status in {
        "pending",
        "failed",
        "fetch_retry_waiting",
        "waiting_classify",
        "waiting_generate",
        "waiting_ai_service",
        "waiting_original",
    }
    active_task_status = status in {
        "partial",
        "failed",
        "retrying",
        "original_failed",
        "original_fetch_retry_waiting",
        "original_done",
        "waiting_classify",
        "waiting_generate",
        "waiting_ai_service",
        "waiting_sensitive_ai",
    }
    waiting = not processing and not terminal and not excluded and bool(active_queue_status or active_task_status)
    return {
        "id": safe_book_id(book_id),
        "owner_type": owner_type,
        "owner_id": owner_id,
        "queue_status": queue_status,
        "waiting": waiting,
        "processing": processing,
        "sort_time": float(sort_time if sort_time is not None else time.time()),
    }


def refresh_task_queue_index(book_id: str, meta: dict[str, Any], sort_time: float | None = None) -> bool:
    book_id = safe_book_id(book_id)
    if not book_id or not isinstance(meta, dict) or not meta:
        return False
    entry = task_queue_index_entry(book_id, meta, sort_time)
    with TASK_QUEUE_INDEX_LOCK:
        previous = TASK_QUEUE_INDEX.get(book_id)
        TASK_QUEUE_INDEX[book_id] = entry
        TASK_META_INDEX[book_id] = copy.deepcopy(meta)
        if TASK_QUEUE_INDEX_BUILDING:
            TASK_QUEUE_INDEX_PENDING[book_id] = (dict(entry), copy.deepcopy(meta))
    if not previous:
        return True
    return any(previous.get(key) != entry.get(key) for key in ("owner_type", "owner_id", "queue_status", "waiting", "processing"))


def remove_task_queue_index(book_id: str) -> None:
    with TASK_QUEUE_INDEX_LOCK:
        book_id = safe_book_id(book_id)
        TASK_QUEUE_INDEX.pop(book_id, None)
        TASK_META_INDEX.pop(book_id, None)
        if TASK_QUEUE_INDEX_BUILDING and book_id:
            TASK_QUEUE_INDEX_PENDING[book_id] = None


def rebuild_task_queue_index(*, force: bool = True) -> dict[str, int]:
    """Rebuild once at a time, preserving concurrent task updates and deletes."""
    global TASK_QUEUE_INDEX_READY, TASK_QUEUE_INDEX_BUILDING, TASK_QUEUE_INDEX_LAST_REBUILD
    with TASK_QUEUE_INDEX_BUILD_LOCK:
        with TASK_QUEUE_INDEX_LOCK:
            if not force and TASK_QUEUE_INDEX_READY:
                return {"indexed": len(TASK_QUEUE_INDEX), "invalid": 0}
            TASK_QUEUE_INDEX_BUILDING = True
            TASK_QUEUE_INDEX_PENDING.clear()
        entries: dict[str, dict[str, Any]] = {}
        meta_entries: dict[str, dict[str, Any]] = {}
        invalid = 0
        try:
            for path in META_DIR.glob("*.json"):
                if not path.is_file():
                    continue
                book_id = safe_book_id(path.stem)
                meta = read_json(path, {}) or {}
                if not book_id or not isinstance(meta, dict) or not meta:
                    invalid += 1
                    continue
                entries[book_id] = task_queue_index_entry(book_id, meta, safe_path_mtime(path))
                meta_entries[book_id] = meta
            with TASK_QUEUE_INDEX_LOCK:
                for book_id, pending in TASK_QUEUE_INDEX_PENDING.items():
                    if pending is None:
                        entries.pop(book_id, None)
                        meta_entries.pop(book_id, None)
                    else:
                        entries[book_id], meta_entries[book_id] = pending
                TASK_QUEUE_INDEX.clear()
                TASK_QUEUE_INDEX.update(entries)
                TASK_META_INDEX.clear()
                TASK_META_INDEX.update(meta_entries)
                TASK_QUEUE_INDEX_READY = True
                TASK_QUEUE_INDEX_LAST_REBUILD = time.monotonic()
                TASK_QUEUE_INDEX_BUILDING = False
                TASK_QUEUE_INDEX_PENDING.clear()
            with QUEUE_STATUS_CACHE_LOCK:
                QUEUE_STATUS_CACHE.clear()
                QUEUE_STATUS_BUILD_LOCKS.clear()
            return {"indexed": len(entries), "invalid": invalid}
        finally:
            with TASK_QUEUE_INDEX_LOCK:
                TASK_QUEUE_INDEX_BUILDING = False
                TASK_QUEUE_INDEX_PENDING.clear()


def ensure_task_queue_index() -> None:
    with TASK_QUEUE_INDEX_LOCK:
        ready = TASK_QUEUE_INDEX_READY
    if not ready:
        rebuild_task_queue_index(force=False)


def schedule_task_queue_index_reconcile() -> None:
    """Pick up files edited outside the service without blocking dispatch."""
    global TASK_QUEUE_INDEX_RECONCILE_THREAD
    with TASK_QUEUE_INDEX_LOCK:
        if not TASK_QUEUE_INDEX_READY or TASK_QUEUE_INDEX_BUILDING:
            return
        if time.monotonic() - TASK_QUEUE_INDEX_LAST_REBUILD < 300:
            return
        if TASK_QUEUE_INDEX_RECONCILE_THREAD and TASK_QUEUE_INDEX_RECONCILE_THREAD.is_alive():
            return

        def rebuild() -> None:
            try:
                rebuild_task_queue_index()
            except Exception as exc:
                append_system_log("task_queue_index_reconcile_failed", {"error": str(exc)})

        TASK_QUEUE_INDEX_RECONCILE_THREAD = threading.Thread(target=rebuild, daemon=True)
        TASK_QUEUE_INDEX_RECONCILE_THREAD.start()


def visible_task_queue_index_entries() -> list[dict[str, Any]]:
    ensure_task_queue_index()
    with TASK_QUEUE_INDEX_LOCK:
        rows = [dict(item) for item in TASK_QUEUE_INDEX.values()]
    rows = [
        item
        for item in rows
        if task_visible_to_current({"owner_type": item.get("owner_type"), "owner_id": item.get("owner_id")})
    ]
    rows.sort(key=lambda item: float(item.get("sort_time") or 0), reverse=True)
    return rows


def visible_task_meta_index_records() -> list[tuple[str, dict[str, Any], float]]:
    """Return parsed metadata visible to the current owner without disk IO."""
    ensure_task_queue_index()
    with TASK_QUEUE_INDEX_LOCK:
        rows = [
            (
                book_id,
                dict(meta),
                float((TASK_QUEUE_INDEX.get(book_id) or {}).get("sort_time") or 0),
            )
            for book_id, meta in TASK_META_INDEX.items()
            if task_visible_to_current(meta)
        ]
    rows.sort(key=lambda item: item[2], reverse=True)
    return rows


def task_list_cache_key_matches_owner(
    key: tuple[str, str, str, str, str],
    owner_type: str,
    owner_id: str,
) -> bool:
    owner_type = clean_cell(owner_type)
    owner_id = clean_cell(owner_id)
    if owner_type == OWNER_USER:
        return (key[0], key[1]) == (OWNER_USER, owner_id)
    # The local administrator view contains both local and workbench/system
    # tasks, so either owner must invalidate the same cache family.
    return key[0] == OWNER_LOCAL


def invalidate_task_list_cache(meta: dict[str, Any] | None = None, book_id: str = "") -> None:
    global TASK_LIST_CACHE_CHANGE_SEQ, TASK_LIST_CACHE_LAST_CLEAR
    now_ts = time.monotonic()
    book_id = safe_book_id(book_id)
    with TASK_LIST_CACHE_LOCK:
        if isinstance(meta, dict) and meta:
            owner_type, owner_id = task_owner_from_meta(meta)
            known_keys = set(TASK_LIST_CACHE) | set(TASK_LIST_BUILD_LOCKS)
            keys = [
                key
                for key in known_keys
                if task_list_cache_key_matches_owner(key, owner_type, owner_id)
            ]
            if book_id:
                TASK_LIST_CACHE_CHANGE_SEQ += 1
                change_seq = TASK_LIST_CACHE_CHANGE_SEQ
                for key in keys:
                    TASK_LIST_CACHE_DIRTY.setdefault(key, {})[book_id] = change_seq
            else:
                # Configuration changes can affect every row for this owner.
                for key in keys:
                    TASK_LIST_CACHE.pop(key, None)
                    TASK_LIST_CACHE_DIRTY.pop(key, None)
        else:
            if TASK_LIST_CACHE and now_ts - TASK_LIST_CACHE_LAST_CLEAR < TASK_LIST_CACHE_MIN_INVALIDATE_SECONDS:
                return
            TASK_LIST_CACHE.clear()
            TASK_LIST_CACHE_DIRTY.clear()
            TASK_LIST_CACHE_LAST_CLEAR = now_ts


def invalidate_task_list_row_cache(book_id: str) -> None:
    book_id = safe_book_id(book_id)
    if not book_id:
        return
    with TASK_LIST_ROW_CACHE_LOCK:
        TASK_LIST_ROW_CACHE.pop(book_id, None)


def invalidate_queue_status_cache(owner_type: str = "", owner_id: str = "") -> None:
    if not owner_type or not owner_id:
        owner_type, owner_id = current_owner_type_and_id()
    with QUEUE_STATUS_CACHE_LOCK:
        wanted = (clean_cell(owner_type), clean_cell(owner_id))
        keys = [key for key in QUEUE_STATUS_CACHE if key[:2] == wanted]
        for key in keys:
            QUEUE_STATUS_CACHE.pop(key, None)
            QUEUE_STATUS_BUILD_LOCKS.pop(key, None)


def write_meta(book_id: str, meta: dict[str, Any]) -> None:
    with FILE_LOCK:
        previous = read_json(meta_path(book_id), {}) or {}
        if not isinstance(previous, dict):
            previous = {}
        if (
            previous.get("scheduled_cancelled") is True
            and meta.get("scheduled_cancelled") is not True
            and clean_cell(previous.get("task_instance_id")) == clean_cell(meta.get("task_instance_id"))
        ):
            # A recovery pass may have read the task just before cancellation.
            # Do not let its stale snapshot undo the cancellation fence.
            meta = dict(meta)
            for key in ("scheduled_cancelled", "scheduled_cancelled_at", "cancelled_scheduled_execute_at", "queue_source", "queue_status", "status"):
                if key in previous:
                    meta[key] = previous[key]
            meta.pop("scheduled_execute_at", None)
            meta.pop("scheduled_run_at", None)
        write_json(meta_path(book_id), meta)
    invalidate_task_list_row_cache(book_id)
    invalidate_task_list_cache(meta, book_id)
    queue_index_changed = refresh_task_queue_index(book_id, meta)
    previous_owner = task_owner_from_meta(previous) if previous else ("", "")
    current_owner = task_owner_from_meta(meta)
    if previous and previous_owner != current_owner:
        invalidate_task_list_cache(previous, book_id)
    if (
        not previous
        or previous_owner != current_owner
        or clean_cell(previous.get("queue_status")) != clean_cell(meta.get("queue_status"))
        or queue_index_changed
    ):
        if previous_owner[0] and previous_owner[1]:
            invalidate_queue_status_cache(*previous_owner)
        invalidate_queue_status_cache(*current_owner)


def append_log(book_id: str, event: str, data: dict[str, Any] | None = None) -> None:
    entry = {"time": now_iso(), "event": event, "data": data or {}}
    path = log_path(book_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with FILE_LOCK:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def append_system_log(event: str, data: dict[str, Any] | None = None) -> None:
    entry = {"time": now_iso(), "event": event, "data": data or {}}
    path = LOG_DIR / "_system.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with FILE_LOCK:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def console_log(message: str) -> None:
    try:
        timestamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"[{timestamp}] {message}", flush=True)
    except Exception:
        pass


def append_realtime_event(event: str, data: dict[str, Any] | None = None) -> None:
    entry = {"time": now_iso(), "event": event, "data": data or {}}
    with FILE_LOCK:
        try:
            REALTIME_EVENTS.parent.mkdir(parents=True, exist_ok=True)
            with REALTIME_EVENTS.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except PermissionError:
            # A log file created by an elevated launch may be readable but
            # not appendable by the normal desktop user. Preserve it and
            # continue realtime updates in a new user-owned file.
            REALTIME_EVENTS_FALLBACK.parent.mkdir(parents=True, exist_ok=True)
            with REALTIME_EVENTS_FALLBACK.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def tail_text_lines(path: Path, limit: int, chunk_size: int = 64 * 1024) -> list[str]:
    """Read the last newline-delimited records without loading the whole file."""
    max_lines = max(0, int(limit or 0))
    if max_lines <= 0 or not path.exists():
        return []
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            position = handle.tell()
            chunks: list[bytes] = []
            newline_count = 0
            while position > 0 and newline_count <= max_lines:
                read_size = min(max(4096, int(chunk_size or 0)), position)
                position -= read_size
                handle.seek(position)
                chunk = handle.read(read_size)
                chunks.append(chunk)
                newline_count += chunk.count(b"\n")
        payload = b"".join(reversed(chunks))
        return [line.decode("utf-8", errors="replace") for line in payload.splitlines()[-max_lines:]]
    except OSError:
        return []


def read_realtime_events(limit: int = 80) -> list[dict[str, Any]]:
    paths = [path for path in (REALTIME_EVENTS, REALTIME_EVENTS_FALLBACK) if path.exists()]
    if not paths:
        return []
    max_items = max(1, min(int(limit or 80), 300))
    events: list[dict[str, Any]] = []
    for path in paths:
        for line in tail_text_lines(path, max_items):
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    events.append(item)
            except Exception:
                events.append({"time": "", "event": "raw", "data": {"raw": line}})
    events.sort(key=lambda item: clean_cell(item.get("time")))
    return events[-max_items:]


def ensure_ai_slots(book_id: str, count: int) -> None:
    cfg = app_config()
    rewrite = dict(cfg.get("rewrite") or {})
    max_count = int(rewrite.get("max_ai_count") or 5)
    count = max(1, min(int(count or 1), max_count))
    for index in range(1, count + 1):
        path = ai_path(book_id, index)
        path.parent.mkdir(parents=True, exist_ok=True)


def merge_task_meta(
    row: dict[str, Any],
    platform: dict[str, Any],
    max_txt: int,
    ai_count: int,
    *,
    new_instance: bool = False,
    initial_schedule: dict[str, Any] | None = None,
) -> dict[str, Any]:
    # The first visible write must already contain the schedule gate.  Serialize
    # the read/merge/write with other task-shell creation in this process.
    with FILE_LOCK:
        return _merge_task_meta_locked(row, platform, max_txt, ai_count, new_instance=new_instance, initial_schedule=initial_schedule)


def _merge_task_meta_locked(
    row: dict[str, Any],
    platform: dict[str, Any],
    max_txt: int,
    ai_count: int,
    *,
    new_instance: bool = False,
    initial_schedule: dict[str, Any] | None = None,
) -> dict[str, Any]:
    book_id = row["book_id"]
    source_book_id = source_book_id_from_task_id(row.get("source_book_id") or book_id)
    owner_type = clean_cell(row.get("owner_type")) or current_owner_type_and_id()[0]
    owner_id = clean_cell(row.get("owner_id")) or current_owner_type_and_id()[1]
    existing = read_meta(book_id)
    if initial_schedule is not None and existing:
        raise ScheduledTaskExistsError(book_id)
    if initial_schedule is None:
        require_task_schedule_due(existing)
    created_at = now_iso() if new_instance else (existing.get("created_at") or now_iso())
    task_instance_id = (
        new_task_instance_id(book_id)
        if new_instance or not clean_cell(existing.get("task_instance_id"))
        else clean_cell(existing.get("task_instance_id"))
    )
    cfg = app_config()
    meta = dict(existing)
    if new_instance:
        for key in (
            "scheduled_cancelled",
            "queue_started_at",
            "first_processing_started_at",
            "last_processing_started_at",
            "queue_error",
            "queue_last_release_reason",
            "queue_last_release_at",
            "stop_requested_at",
        ):
            meta.pop(key, None)
        meta["status"] = "created"
    meta.update(
        {
            "id": book_id,
            "book_id": book_id,
            "display_book_id": source_book_id,
            "source_book_id": source_book_id,
            "owner_type": clean_cell(existing.get("owner_type")) or owner_type,
            "owner_id": clean_cell(existing.get("owner_id")) or owner_id,
            "paid_book_id": row.get("paid_book_id") or existing.get("paid_book_id", ""),
            "free_book_id": row.get("free_book_id") or existing.get("free_book_id", ""),
            "book_name": row.get("book_name") or existing.get("book_name", ""),
            "platform_id": str(platform.get("id")),
            "platform_name": str(platform.get("name")),
            "style": row.get("style") or existing.get("style", ""),
            "style_source": row.get("style_source") or existing.get("style_source", ""),
            "gender": row.get("gender") or existing.get("gender", ""),
            "gender_source": row.get("gender_source") or existing.get("gender_source", ""),
            "tags": row.get("tags") or existing.get("tags", ""),
            "reason": row.get("reason") or existing.get("reason", ""),
            "category": row.get("category") or existing.get("category", ""),
            "bookinfo_category": row.get("bookinfo_category") or row.get("category") or existing.get("bookinfo_category", ""),
            "abstract": row.get("abstract") or existing.get("abstract", ""),
            "book_abstract": row.get("book_abstract") or row.get("abstract") or existing.get("book_abstract", ""),
            "rating": row.get("rating") or existing.get("rating", ""),
            "source_line": row.get("source_line") or existing.get("source_line", ""),
            "parse_mode": row.get("parse_mode") or existing.get("parse_mode", ""),
            "parse_columns": row.get("parse_columns") or existing.get("parse_columns", []),
            "max_txt": max_txt,
            "ai_count": ai_count,
            "classify_status": row.get("classify_status") or existing.get("classify_status", ""),
            "classify_error": row.get("classify_error") or existing.get("classify_error", ""),
            "classify_confidence": row.get("classify_confidence") or existing.get("classify_confidence", ""),
            "classify_reason": row.get("classify_reason") or existing.get("classify_reason", ""),
            "classifier_model": row.get("classifier_model") or existing.get("classifier_model", ai_model_label("classifier", cfg)),
            "rewrite_model": existing.get("rewrite_model") or ai_model_label("rewrite", cfg),
            "task_instance_id": task_instance_id,
            "created_at": created_at,
            "updated_at": now_iso(),
        }
    )
    if not meta.get("status"):
        meta["status"] = "created"
    if initial_schedule is not None:
        meta.update(initial_schedule)
    write_meta(book_id, meta)
    ensure_ai_slots(book_id, ai_count)
    append_log(book_id, "task_saved", {"platform": meta["platform_name"], "ai_count": ai_count})
    return meta


def parse_fetch_payload_text(text: str) -> dict[str, Any]:
    source = str(text or "").lstrip("\ufeff").strip()
    candidates = [source]
    left = source.find("{")
    right = source.rfind("}")
    if 0 <= left < right:
        candidates.append(source[left : right + 1])
    last_error: Exception | None = None
    for candidate in candidates:
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
            if not isinstance(parsed, dict):
                raise ValueError("接口JSON不是对象")
            return parsed
        except Exception as exc:
            last_error = exc
    raise RuntimeError(f"接口返回不是有效JSON：{last_error}")


def fetch_payload_from_response(response: requests.Response) -> dict[str, Any]:
    try:
        parsed = response.json()
        if not isinstance(parsed, dict):
            raise ValueError("接口JSON不是对象")
        return parsed
    except Exception:
        raw = response.content.decode(response.encoding or "utf-8", errors="replace")
        return parse_fetch_payload_text(raw)


def original_text_from_fetch_payload(payload: dict[str, Any]) -> str:
    try:
        code = int(payload.get("code", 0))
    except Exception:
        code = 0
    if code != 200:
        raise RuntimeError(str(payload.get("msg") or "接口返回失败"))
    data = payload.get("data")
    if not isinstance(data, str):
        raise RuntimeError("接口data不是正文文本")
    original = normalize_newlines(data)
    if not original.strip():
        raise RuntimeError("接口data为空")
    return original


BOOKINFO_PENDING_BOOK_NAMES = {"", "待抓取书名", "仅ID待补全", "待抓取书名/仅ID待补全"}


def is_bookid_task_meta(meta: dict[str, Any] | None) -> bool:
    meta = meta or {}
    return clean_cell(meta.get("parse_mode")) == BOOKID_PARSE_MODE or clean_cell(meta.get("queue_source")) == BOOKID_FETCH_SOURCE


def book_name_needs_bookinfo(value: Any) -> bool:
    return clean_cell(value) in BOOKINFO_PENDING_BOOK_NAMES


def bookinfo_book_name(meta_or_bookinfo: dict[str, Any] | None) -> str:
    data = meta_or_bookinfo or {}
    if isinstance(data.get("bookinfo"), dict):
        bookinfo = data["bookinfo"]
    elif any(key in data for key in ("book_id", "source_book_id", "parse_mode", "queue_source", "bookinfo_status", "original_status")):
        return ""
    else:
        bookinfo = data
    if not isinstance(bookinfo, dict):
        return ""
    return clean_cell(bookinfo.get("book_name") or bookinfo.get("title") or bookinfo.get("name"))


def task_real_book_name(meta: dict[str, Any] | None) -> str:
    meta = meta or {}
    current = clean_cell(meta.get("book_name"))
    if current and not book_name_needs_bookinfo(current):
        return current
    return bookinfo_book_name(meta)


def infer_gender_from_bookinfo_text(*values: Any) -> str:
    text = " ".join(clean_cell(value) for value in values if clean_cell(value))
    if not text:
        return ""
    if any(token in text for token in ("男频", "男生", "男向", "男性向")) and not any(token in text for token in ("女频", "女生", "女向", "女性向")):
        return "男频"
    if any(token in text for token in ("女频", "女生", "女向", "女性向")) and not any(token in text for token in ("男频", "男生", "男向", "男性向")):
        return "女频"
    return normalize_gender(text)


def apply_fetch_bookinfo_to_meta(meta: dict[str, Any], bookinfo: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(bookinfo, dict):
        bookinfo = {}
    meta["bookinfo"] = bookinfo
    book_name = clean_cell(bookinfo.get("book_name"))
    category = clean_push_cell(bookinfo.get("category"))
    abstract = normalize_newlines(str(bookinfo.get("abstract") or "")).strip()
    fixed_styles = styles()

    if book_name and book_name_needs_bookinfo(meta.get("book_name")):
        meta["book_name"] = book_name
    if book_name or category or abstract:
        meta["bookinfo_status"] = "done"
    if category:
        meta["category"] = category
        meta["bookinfo_category"] = category
        if not clean_cell(meta.get("tags")):
            meta["tags"] = category
        if not clean_cell(meta.get("reason")):
            meta["reason"] = category
    if abstract:
        meta["abstract"] = abstract
        meta["book_abstract"] = abstract

    if not clean_cell(meta.get("gender")):
        gender = infer_gender_from_bookinfo_text(category, abstract)
        if gender:
            meta["gender"] = gender
            meta["gender_source"] = "bookinfo"
    if not clean_cell(meta.get("style")):
        style = normalize_style_value(category, fixed_styles) or normalize_style_value(abstract, fixed_styles)
        if style:
            meta["style"] = style
            meta["style_source"] = "bookinfo"

    if clean_cell(meta.get("parse_mode")) == BOOKID_PARSE_MODE or clean_cell(meta.get("queue_source")) == BOOKID_FETCH_SOURCE:
        if clean_cell(meta.get("style")) and clean_cell(meta.get("gender")):
            meta["classify_status"] = "classified"
            meta["classify_error"] = ""
        elif book_name or category or abstract:
            if clean_cell(meta.get("classify_status")) == "waiting_bookinfo":
                meta["classify_status"] = "waiting_classify"
        else:
            meta["classify_status"] = "waiting_bookinfo"
    return meta


def repair_site_submit_group_titles_for_book(book_id: str, title: str) -> int:
    book_id = safe_book_id(book_id)
    title = clean_cell(title)
    if not book_id or not title or not SITE_SUBMIT_GROUP_DIR.exists():
        return 0
    source_id = source_book_id_from_task_id(book_id)
    changed_paths = 0
    for path in SITE_SUBMIT_GROUP_DIR.rglob("*.json"):
        if not path.is_file():
            continue
        data = read_json(path, {})
        if not isinstance(data, dict):
            continue
        changed = False
        for item in normalize_items(data.get("items")):
            if not isinstance(item, dict):
                continue
            item_id = safe_book_id(item.get("id"))
            task = item.get("task") if isinstance(item.get("task"), dict) else {}
            task_id = safe_book_id(task.get("id"))
            if item_id not in {book_id, source_id} and task_id not in {book_id, source_id}:
                continue
            current_title = clean_cell(task.get("title"))
            if current_title != title and book_name_needs_bookinfo(current_title):
                task["title"] = title
                item["task"] = task
                changed = True
        if changed:
            data["updated_at"] = now_iso()
            write_json(path, data)
            changed_paths += 1
    return changed_paths


def repair_bookid_book_name_meta(
    book_id: str,
    meta: dict[str, Any] | None = None,
    *,
    write: bool = True,
    repair_groups: bool = True,
) -> tuple[dict[str, Any], bool]:
    book_id = safe_book_id(book_id)
    meta = dict(meta or read_meta(book_id))
    if not book_id or not meta:
        return meta, False
    real_name = bookinfo_book_name(meta)
    changed = False
    if real_name and book_name_needs_bookinfo(meta.get("book_name")):
        meta["book_name"] = real_name
        changed = True
    if is_bookid_task_meta(meta) and real_name and clean_cell(meta.get("bookinfo_status")) != "done":
        meta["bookinfo_status"] = "done"
        changed = True
    if changed and write:
        write_meta(book_id, meta)
        append_log(book_id, "bookinfo_name_repaired", {"book_name": real_name})
    title = task_real_book_name(meta)
    if repair_groups and title:
        repair_site_submit_group_titles_for_book(book_id, title)
    return meta, changed


def repair_bookid_book_names(candidate_ids: list[str] | None = None) -> dict[str, Any]:
    ids = [safe_book_id(item) for item in (candidate_ids if candidate_ids is not None else all_task_ids())]
    ids = list(dict.fromkeys(item for item in ids if item))
    changed_ids: list[str] = []
    for book_id in ids:
        meta = read_meta(book_id)
        if not meta or not is_bookid_task_meta(meta):
            continue
        _meta, changed = repair_bookid_book_name_meta(book_id, meta, write=True, repair_groups=True)
        if changed:
            changed_ids.append(book_id)
    if changed_ids:
        append_system_log("bookid_book_name_repaired", {"count": len(changed_ids), "ids": changed_ids[:100]})
    return {"checked": len(ids), "changed": len(changed_ids), "ids": changed_ids}


def fetch_original_for_task(book_id: str, *, single_attempt: bool = False) -> dict[str, Any]:
    meta = require_task_visible(book_id)
    if not meta:
        raise ValueError("任务不存在")
    require_task_schedule_due(meta)
    cfg = app_config()
    fetch_cfg = dict(cfg.get("fetch") or {})
    endpoint = clean_cell(fetch_cfg.get("endpoint")) or "https://txt.121w.com/api.php"
    timeout = int(fetch_cfg.get("timeout_seconds") or 30)
    retries = int(fetch_cfg.get("retries") or 1)
    source_book_id = source_book_id_from_task_id(meta.get("source_book_id") or meta.get("display_book_id") or book_id)
    params = {
        "bookid": source_book_id,
        "platform": str(meta.get("platform_id") or ""),
        "max_txt": int(meta.get("max_txt") or fetch_cfg.get("default_max_txt") or 4000),
    }
    last_error = ""
    max_attempts = 1 if single_attempt else retries + 1
    for attempt in range(1, max_attempts + 1):
        try:
            response = requests.get(endpoint, params=params, timeout=timeout)
            response.raise_for_status()
            payload = fetch_payload_from_response(response)
            original = original_text_from_fetch_payload(payload)
            meta = clear_original_fetch_retry_state(meta)
            ORIGINAL_DIR.mkdir(parents=True, exist_ok=True)
            ORIGINAL_RAW_DIR.mkdir(parents=True, exist_ok=True)
            write_text_atomic(original_raw_path(book_id), original)
            meta["original_raw_status"] = "done"
            meta["original_raw_chars"] = len(original)
            meta["original_raw_fetched_at"] = now_iso()
            # Persist the next stage before invoking AI. If the process stops
            # between raw capture and sensitive-AI completion, the queue can
            # resume from raw instead of fetching the same source again.
            meta["original_status"] = "waiting_sensitive_ai"
            meta["status"] = "waiting_sensitive_ai"
            meta["queue_stage"] = "sensitive_ai"
            meta["sensitive_status"] = "pending"
            meta = apply_fetch_bookinfo_to_meta(meta, payload.get("bookinfo") if isinstance(payload.get("bookinfo"), dict) else {})
            meta["updated_at"] = now_iso()
            write_meta(book_id, meta)
            append_log(
                book_id,
                "original_raw_fetched",
                {
                    "raw_chars": len(original),
                    "attempt": attempt,
                    "json_keys": sorted(payload.keys()),
                },
            )
            if (
                (clean_cell(meta.get("parse_mode")) == BOOKID_PARSE_MODE or clean_cell(meta.get("queue_source")) == BOOKID_FETCH_SOURCE)
                and cfg.get("workflow", {}).get("auto_classify_missing", True)
                and meta_needs_classify(meta)
                and clean_cell(meta.get("classify_status")) != "waiting_bookinfo"
            ):
                meta = retry_classify_meta(meta)
            try:
                processed_original, sensitive_info = process_original_text(book_id, original, meta, cfg)
            except AIServiceUnavailableError as process_exc:
                meta["original_status"] = "waiting_sensitive_ai"
                meta["status"] = "waiting_sensitive_ai"
                meta["queue_stage"] = "sensitive_ai"
                meta["queue_status"] = "pending"
                meta["original_fetched_at"] = now_iso()
                meta["original_processed_at"] = ""
                meta["sensitive_status"] = "waiting_ai_service"
                meta["sensitive_fixed_count"] = 0
                meta["sensitive_failed_count"] = 0
                meta["error"] = str(process_exc)
                schedule_task_retry(
                    meta,
                    "sensitive",
                    process_exc,
                    retry_after_seconds=ai_retry_delay_hint_seconds(process_exc),
                )
                meta["updated_at"] = now_iso()
                write_meta(book_id, meta)
                append_log(
                    book_id,
                    "original_waiting_sensitive_ai",
                    {"raw_chars": len(original), "error": str(process_exc)},
                )
                return meta
            except Exception as process_exc:
                meta["original_status"] = "process_failed"
                meta["status"] = "original_process_failed"
                meta["original_fetched_at"] = now_iso()
                meta["original_processed_at"] = ""
                meta["error"] = f"已抓到原文raw，但系统规则/敏感词处理失败：{process_exc}"
                meta["updated_at"] = now_iso()
                write_meta(book_id, meta)
                append_log(
                    book_id,
                    "original_process_failed",
                    {"raw_chars": len(original), "error": str(process_exc)},
                )
                return meta
            write_layout_text_atomic(original_path(book_id), processed_original)
            processed_chars = len(processed_original)
            meta["original_raw_chars"] = len(original)
            meta["original_chars"] = processed_chars
            meta["original_fetched_at"] = now_iso()
            meta["original_processed_at"] = now_iso()
            meta["sensitive_mode"] = sensitive_info.get("mode", "")
            meta["sensitive_status"] = sensitive_info.get("status", "")
            meta["sensitive_hit_count"] = sensitive_info.get("hit_count", 0)
            meta["sensitive_fixed_count"] = sensitive_info.get("fixed_count", 0)
            meta["sensitive_failed_count"] = sensitive_info.get("failed_count", 0)
            meta["sensitive_model"] = sensitive_info.get("model", "")
            clear_task_retry(meta, "sensitive")
            min_chars = short_original_min_chars(cfg)
            if min_chars and processed_chars < min_chars:
                return mark_original_too_short(book_id, meta, processed_chars, min_chars)
            meta = clear_original_too_short(book_id, meta)
            meta["original_status"] = "done"
            meta["status"] = "original_done"
            if meta.get("ai_status") == "waiting_original":
                meta["ai_status"] = "waiting_generate"
            meta["error"] = ""
            meta["updated_at"] = now_iso()
            write_meta(book_id, meta)
            append_log(
                book_id,
                "original_fetched",
                {
                    "raw_chars": len(original),
                    "chars": len(processed_original),
                    "attempt": attempt,
                    "sensitive": sensitive_info,
                },
            )
            return meta
        except Exception as exc:
            last_error = str(exc)
            if attempt < max_attempts:
                time.sleep(0.8 * attempt)
    # Every source type uses the same persistent retry state.  Historically
    # only scheduled-auto tasks received a next retry time, while custom and
    # manually resumed tasks fell back to a terminal-looking ``failed`` state
    # even though the queue was expected to try them again.
    return mark_original_fetch_retry_waiting(book_id, meta, last_error)


def sensitive_ai_enabled(cfg: dict[str, Any] | None = None) -> bool:
    cfg = cfg or app_config()
    return bool(dict(cfg.get("sensitive_ai") or {}).get("enabled"))


def active_sensitive_rules(scope: str = "both") -> list[dict[str, Any]]:
    rules = []
    for rule in sensitive_rules():
        if scope == "original" and rule.get("apply_to_original") is False:
            continue
        if scope == "ai" and rule.get("apply_to_ai") is False:
            continue
        find = str(rule.get("find") or "")
        if find:
            rules.append(rule)
    return rules


def apply_sensitive(text: str, scope: str = "both") -> str:
    result = str(text or "")
    for rule in active_sensitive_rules(scope):
        find = str(rule.get("find") or "")
        replace = str(rule.get("replace") or "")
        result = result.replace(find, replace)
    return result


def normalize_newlines(text: str) -> str:
    return str(text or "").replace("\r\n", "\n").replace("\r", "\n")


def text_lines(text: str) -> list[str]:
    return normalize_newlines(text).split("\n")


def parse_int(value: Any, fallback: int) -> int:
    try:
        return int(str(value).strip())
    except Exception:
        return fallback


class AIServiceUnavailableError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        request_attempted: bool = True,
        retry_after_seconds: float = 0,
        attempt_count: int = 1,
    ) -> None:
        super().__init__(message)
        self.request_attempted = bool(request_attempted)
        self.retry_after_seconds = max(0.0, float(retry_after_seconds or 0))
        self.attempt_count = max(1, int(attempt_count or 1))


def is_ai_service_unavailable_error(error: Any) -> bool:
    text = clean_cell(error).lower()
    if not text:
        return False
    match = re.search(r"http\s+(\d{3})", text)
    if match:
        code = int(match.group(1))
        if code in {401, 402, 403, 408, 425, 429} or code >= 500:
            return True
    markers = (
        "invalid token",
        "invalid api key",
        "unauthorized",
        "authentication",
        "permission denied",
        "payment required",
        "insufficient quota",
        "quota",
        "billing",
        "balance",
        "credit",
        "not enough",
        "rate limit",
        "too many requests",
        "timeout",
        "timed out",
        "connection",
        "network",
        "service unavailable",
        "bad gateway",
        "gateway timeout",
        "无效",
        "令牌",
        "密钥",
        "鉴权",
        "认证",
        "未授权",
        "欠费",
        "续费",
        "余额",
        "额度",
        "限流",
        "超时",
        "连接",
        "网络",
    )
    return any(marker in text for marker in markers)


def ai_waiting_error_message(error: Any) -> str:
    detail = clean_cell(error)
    if detail.startswith("AI服务暂不可用") or detail.startswith("AI请求在自动尝试"):
        return detail
    if detail:
        return "AI服务暂不可用，已保留任务等待重试：" + detail
    return "AI服务暂不可用，已保留任务等待重试。"


def ai_exhausted_error_message(error: Any, attempts: int) -> str:
    detail = clean_cell(error)
    prefix = (
        f"AI请求在自动尝试 {max(1, int(attempts or 1))} 次后仍失败；"
        "请检查或调整当前账号的AI配置，然后点击“立即重试选中”再次尝试"
    )
    return f"{prefix}：{detail}" if detail else prefix


def ai_retry_delay_hint_seconds(error: Any) -> float:
    """Extract the remaining circuit delay carried by an AI waiting error."""
    text = clean_cell(error)
    match = re.search(r"约\s*(\d+(?:\.\d+)?)\s*秒后重试", text)
    if not match:
        return 0.0
    try:
        return max(0.0, float(match.group(1)))
    except (TypeError, ValueError):
        return 0.0


AI_CIRCUIT_BLOCK_MARKERS = (
    "AI凭证暂时熔断",
    "AI凭证正在执行恢复探测",
)


def ai_error_is_circuit_blocked(error: Any) -> bool:
    text = clean_cell(error)
    return any(marker in text for marker in AI_CIRCUIT_BLOCK_MARKERS)


def ai_error_requires_manual_retry(error: Any) -> bool:
    text = clean_cell(error)
    if not text or any(marker in text for marker in ("AI 返回异常", "ai_output_rejected", "invalid_json", "incomplete_prose")):
        return False
    return (
        "AI请求在自动尝试" in text
        or "AI服务暂不可用" in text
        or ai_error_is_circuit_blocked(text)
    )


def ai_error_is_output_rejection(error: Any) -> bool:
    text = clean_cell(error).lower()
    return bool(
        "ai 返回异常" in text
        or "ai_output_rejected" in text
        or "invalid_json" in text
        or "incomplete_prose" in text
    )


SENSITIVE_BREAK_CHARS = "\n。！？!?；;…"
SENSITIVE_RIGHT_QUOTES = "”’」』】）)》"
SENSITIVE_NEUTRAL_REPLACEMENTS = {
    "小三": "第三者",
    "逼": "害",
    "玩": "相处",
}


def sensitive_ai_settings(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or app_config()
    settings = dict(DEFAULT_APP_CONFIG["sensitive_ai"])
    raw = dict(cfg.get("sensitive_ai") or {})
    settings.update(raw)
    return settings


def sensitive_snippet_span(text: str, start: int, end: int, context_chars: int = 12) -> tuple[int, int]:
    text = str(text or "")
    left_candidates = [text.rfind(char, 0, start) for char in SENSITIVE_BREAK_CHARS]
    left = max(left_candidates) if left_candidates else -1
    if left >= 0:
        left += 1
    else:
        left = max(0, start - max(0, int(context_chars or 0)))

    right_candidates = [text.find(char, end) for char in SENSITIVE_BREAK_CHARS]
    right_candidates = [item for item in right_candidates if item >= 0]
    if right_candidates:
        right = min(right_candidates) + 1
    else:
        right = min(len(text), end + max(0, int(context_chars or 0)))
    while right < len(text) and text[right] in SENSITIVE_RIGHT_QUOTES:
        right += 1
    return left, right


def find_sensitive_hits(text: str, scope: str = "original", max_hits: int = 0, context_chars: int = 12) -> list[dict[str, Any]]:
    source = str(text or "")
    grouped: dict[tuple[int, int], dict[str, Any]] = {}
    for rule in active_sensitive_rules(scope):
        keyword = str(rule.get("find") or "")
        if not keyword:
            continue
        search_from = 0
        while True:
            index = source.find(keyword, search_from)
            if index < 0:
                break
            span = sensitive_snippet_span(source, index, index + len(keyword), context_chars)
            record = grouped.setdefault(
                span,
                {
                    "start": span[0],
                    "end": span[1],
                    "keywords": [],
                    "snippet": source[span[0] : span[1]],
                },
            )
            if keyword not in record["keywords"]:
                record["keywords"].append(keyword)
            search_from = index + max(1, len(keyword))
            if max_hits and len(grouped) >= max_hits:
                break
        if max_hits and len(grouped) >= max_hits:
            break
    hits = sorted(grouped.values(), key=lambda item: (int(item["start"]), int(item["end"])))
    for index, hit in enumerate(hits, start=1):
        hit["hit_index"] = index
        hit["keyword"] = "、".join(hit.get("keywords") or [])
    return hits


SENSITIVE_SUCCESS_STATUSES = {"done", "fallback", "local_replace"}


def save_sensitive_records(
    book_id: str,
    mode: str,
    hits: list[dict[str, Any]],
    fixed_items: list[dict[str, Any]] | None = None,
    status: str = "done",
    strategy: str = "",
) -> None:
    now = now_iso()
    fixed_items = fixed_items or []
    done_count = sum(1 for item in fixed_items if item.get("status") in SENSITIVE_SUCCESS_STATUSES)
    failed_count = sum(1 for item in fixed_items if item.get("status") not in SENSITIVE_SUCCESS_STATUSES)
    write_json(
        sensitive_hits_path(book_id),
        {
            "book_id": book_id,
            "mode": mode,
            "strategy": strategy,
            "status": status,
            "hit_count": len(hits),
            "updated_at": now,
            "hits": hits,
        },
    )
    write_json(
        sensitive_fixed_path(book_id),
        {
            "book_id": book_id,
            "mode": mode,
            "strategy": strategy,
            "status": status,
            "fixed_count": done_count,
            "failed_count": failed_count,
            "updated_at": now,
            "items": fixed_items,
        },
    )


def extract_sensitive_fixed_text(content: str) -> str:
    raw = str(content or "")
    text, fenced = strip_complete_ai_code_fence(raw)
    stripped = text.lstrip()
    looks_json = fenced or stripped.startswith("{") or stripped.startswith("[")
    if looks_json:
        parsed = parse_strict_ai_json_document(raw, context="敏感词单条响应")
        if not isinstance(parsed, dict):
            raise ai_output_rejection(raw, "schema_error", "敏感词单条响应 JSON 顶层必须是对象")
        allowed_keys = {"fixed_text", "text", "content", "result", "output"}
        if not set(parsed).issubset(allowed_keys) or not set(parsed):
            raise ai_output_rejection(raw, "schema_error", "敏感词单条响应包含未知字段")
        values = [parsed.get(key) for key in allowed_keys if isinstance(parsed.get(key), str) and parsed.get(key).strip()]
        if len(values) != 1:
            raise ai_output_rejection(raw, "schema_error", "敏感词单条响应必须只包含一个非空改写字段")
        fixed = str(values[0]).strip()
        ensure_ai_output_safe(fixed, context="敏感词改写文本")
        return fixed
    ensure_ai_output_safe(text, context="敏感词改写文本")
    return text.strip()


def configured_sensitive_replacement(keyword: str, scope: str = "original") -> str:
    keyword = str(keyword or "")
    if not keyword:
        return ""
    for rule in active_sensitive_rules(scope):
        if str(rule.get("find") or "") == keyword:
            replacement = str(rule.get("replace") or "")
            if replacement:
                return replacement
    return ""


def neutralize_sensitive_snippet(snippet: str, keyword_text: str, scope: str = "original") -> str:
    text = str(snippet or "")
    for keyword in re.split(r"[、,，|/]+", str(keyword_text or "")):
        keyword = keyword.strip()
        if not keyword:
            continue
        replacement = configured_sensitive_replacement(keyword, scope) or SENSITIVE_NEUTRAL_REPLACEMENTS.get(keyword) or "合规表达"
        text = text.replace(keyword, replacement)
    return text


def sensitive_keyword_parts(keyword_text: str) -> list[str]:
    keywords: list[str] = []
    for keyword in re.split(r"[\u3001,\uff0c|/]+", str(keyword_text or "")):
        keyword = keyword.strip()
        if keyword and keyword not in keywords:
            keywords.append(keyword)
    return keywords


def sensitive_text_has_keywords(text: str, keyword_text: str) -> bool:
    source = str(text or "")
    return any(keyword in source for keyword in sensitive_keyword_parts(keyword_text))


def local_sensitive_fallback_text(hit: dict[str, Any], scope: str = "original") -> str:
    for keyword in sensitive_keyword_parts(str(hit.get("keyword") or "")):
        replacement = configured_sensitive_replacement(keyword, scope)
        if replacement:
            return replacement
    return ""


def sensitive_fallback_note(after: str) -> str:
    if after:
        return "本地兜底：已用配置替换内容覆盖整段命中句。"
    return "本地兜底：无替换内容，已删除整段命中句。"


def repair_sensitive_hit(book_id: str, meta: dict[str, Any], hit: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    sensitive_cfg = sensitive_ai_settings(cfg)
    template = str(sensitive_cfg.get("prompt") or DEFAULT_APP_CONFIG["sensitive_ai"]["prompt"])
    variables = {
        "book_id": book_id,
        "book_name": meta.get("book_name", ""),
        "style": meta.get("style", ""),
        "gender": meta.get("gender", ""),
        "keyword": hit.get("keyword", ""),
        "snippet": hit.get("snippet", ""),
        "hit_index": hit.get("hit_index", ""),
    }
    user_prompt = fill_prompt_template(template, variables)
    system_prompt = "你是内容合规改写助手。只改写用户给出的命中片段，保持原意，去掉违规、擦边、色情、低俗表达。"
    retries = 2
    temperature = float(sensitive_cfg.get("temperature") or 0.2)
    last_error = ""
    service_waiting = False
    output_rejected = False
    rejection_hashes: dict[str, int] = {}
    for attempt in range(1, retries + 2):
        try:
            content = chat_completion(
                [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                purpose="sensitive_fix",
                temperature=temperature,
            )
            fixed = extract_sensitive_fixed_text(content)
            if not fixed:
                raise RuntimeError("AI返回内容为空")
            fallback_used = sensitive_text_has_keywords(fixed, str(hit.get("keyword") or ""))
            after = local_sensitive_fallback_text(hit, "original") if fallback_used else fixed
            return {
                "task_id": book_id,
                "hit_index": hit.get("hit_index"),
                "keyword": hit.get("keyword", ""),
                "before": hit.get("snippet", ""),
                "after": after,
                "status": "fallback" if fallback_used else "done",
                "source": "local_fallback" if fallback_used else "ai_single",
                "error": sensitive_fallback_note(after) if fallback_used else "",
                "attempt": attempt,
                "model": ai_model_label("sensitive_fix", cfg),
            }
        except Exception as exc:
            last_error = str(exc)
            if isinstance(exc, AIServiceUnavailableError) or is_ai_service_unavailable_error(exc):
                service_waiting = True
            if isinstance(exc, AIOutputRejectedError):
                output_rejected = True
                if exc.response_hash:
                    rejection_hashes[exc.response_hash] = rejection_hashes.get(exc.response_hash, 0) + 1
                append_log(
                    book_id,
                    "sensitive_ai_output_rejected",
                    {
                        "hit_index": hit.get("hit_index"),
                        "reason_code": exc.reason_code,
                        "response_hash": exc.response_hash,
                        "preview": exc.preview,
                        "attempt": attempt,
                    },
                )
                user_prompt += "\n\n上次返回不合格。只返回改写后的短片段或 {\"fixed_text\":\"...\"}，不要解释、链接或系统提示。"
                if exc.response_hash and rejection_hashes[exc.response_hash] >= 2:
                    break
            if service_waiting and not isinstance(exc, AIOutputRejectedError):
                break
            if attempt <= retries:
                time.sleep(0.8 * attempt)
    if output_rejected:
        raise AIServiceUnavailableError(last_error or "AI 返回异常，已拦截并等待重试。")
    if service_waiting:
        raise AIServiceUnavailableError(ai_waiting_error_message(last_error))
    return sensitive_fallback_item(book_id, hit, cfg, last_error)


def sensitive_fallback_item(book_id: str, hit: dict[str, Any], cfg: dict[str, Any], error: str = "") -> dict[str, Any]:
    fallback_text = local_sensitive_fallback_text(hit, "original")
    note = sensitive_fallback_note(fallback_text)
    return {
        "task_id": book_id,
        "hit_index": hit.get("hit_index"),
        "keyword": hit.get("keyword", ""),
        "before": hit.get("snippet", ""),
        "after": fallback_text,
        "status": "fallback",
        "source": "local_fallback",
        "error": f"{error} {note}".strip(),
        "model": ai_model_label("sensitive_fix", cfg),
    }


def local_sensitive_replace_items(book_id: str, hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for hit in hits:
        after = local_sensitive_fallback_text(hit, "original")
        items.append(
            {
                "task_id": book_id,
                "hit_index": hit.get("hit_index"),
                "keyword": hit.get("keyword", ""),
                "before": hit.get("snippet", ""),
                "after": after,
                "status": "local_replace",
                "source": "local_replace",
                "error": "本地直接替换：已用配置替换内容覆盖整段命中句。" if after else "本地直接替换：无替换内容，已删除整段命中句。",
                "model": "",
            }
        )
    return items


def sensitive_group_prompt_payload(book_id: str, meta: dict[str, Any], hits: list[dict[str, Any]]) -> str:
    payload = {
        "task_id": book_id,
        "book_name": meta.get("book_name", ""),
        "style": meta.get("style", ""),
        "gender": meta.get("gender", ""),
        "hits": [
            {
                "hit_index": hit.get("hit_index"),
                "keyword": hit.get("keyword", ""),
                "snippet": hit.get("snippet", ""),
            }
            for hit in hits
        ],
        "required_format": {
            "results": [
                {
                    "hit_index": "必须原样返回命中序号",
                    "fixed_text": "改写后的对应小片段",
                }
            ]
        },
    }
    return json.dumps(payload, ensure_ascii=False)


def normalize_sensitive_group_items(book_id: str, hits: list[dict[str, Any]], parsed: Any, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    raw_results = parsed.get("results") if isinstance(parsed, dict) else parsed
    if isinstance(raw_results, dict):
        raw_results = [
            {"hit_index": key, **value} if isinstance(value, dict) else {"hit_index": key, "fixed_text": value}
            for key, value in raw_results.items()
        ]
    if not isinstance(raw_results, list):
        serialized = json.dumps(parsed, ensure_ascii=False, default=str)
        raise ai_output_rejection(serialized, "schema_error", "敏感词整组响应缺少 results 数组")

    by_hit = {int(hit.get("hit_index") or 0): hit for hit in hits}
    fixed_by_index: dict[int, dict[str, Any]] = {}
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        hit_index = parse_int(item.get("hit_index") or item.get("index") or item.get("id"), 0)
        hit = by_hit.get(hit_index)
        if not hit or hit_index in fixed_by_index:
            continue
        fixed = ""
        for key in ("fixed_text", "text", "content", "result", "output", "after"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                fixed = value.strip()
                break
        if not fixed:
            continue
        ensure_ai_output_safe(fixed, context="敏感词整组改写文本")
        fallback_used = sensitive_text_has_keywords(fixed, str(hit.get("keyword") or ""))
        after = local_sensitive_fallback_text(hit, "original") if fallback_used else fixed
        fixed_by_index[hit_index] = {
            "task_id": book_id,
            "hit_index": hit_index,
            "keyword": hit.get("keyword", ""),
            "before": hit.get("snippet", ""),
            "after": after,
            "status": "fallback" if fallback_used else "done",
            "source": "local_fallback" if fallback_used else "ai_group",
            "error": sensitive_fallback_note(after) if fallback_used else "",
            "model": ai_model_label("sensitive_fix", cfg),
        }

    missing_indices = [
        int(hit.get("hit_index") or 0)
        for hit in hits
        if int(hit.get("hit_index") or 0) not in fixed_by_index
    ]
    if missing_indices:
        serialized = json.dumps(parsed, ensure_ascii=False, default=str)
        raise ai_output_rejection(
            serialized,
            "schema_error",
            "敏感词整组响应缺少命中序号：" + "、".join(str(item) for item in missing_indices[:10]),
        )
    fixed_items: list[dict[str, Any]] = []
    for hit in hits:
        hit_index = int(hit.get("hit_index") or 0)
        fixed_items.append(
            fixed_by_index[hit_index]
        )
    return fixed_items


def repair_sensitive_hits_group(book_id: str, meta: dict[str, Any], hits: list[dict[str, Any]], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    sensitive_cfg = sensitive_ai_settings(cfg)
    system_prompt = (
        "你是内容合规改写助手。请批量处理用户给出的敏感词命中片段。"
        "每条只改写对应 snippet，不要增加新剧情，不要改变人物关系和原意。"
        "必须只返回 JSON，不要解释。"
    )
    user_prompt = sensitive_group_prompt_payload(book_id, meta, hits)
    retries = 2
    temperature = float(sensitive_cfg.get("temperature") or 0.2)
    last_error = ""
    service_waiting = False
    output_rejected = False
    rejection_hashes: dict[str, int] = {}
    for attempt in range(1, retries + 2):
        try:
            content = chat_completion(
                [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                purpose="sensitive_fix",
                temperature=temperature,
            )
            parsed = parse_strict_ai_json_document(content, context="敏感词整组响应")
            fixed_items = normalize_sensitive_group_items(book_id, hits, parsed, cfg)
            if fixed_items:
                return fixed_items
            raise RuntimeError("AI整组返回为空")
        except Exception as exc:
            last_error = str(exc)
            if isinstance(exc, AIServiceUnavailableError) or is_ai_service_unavailable_error(exc):
                service_waiting = True
            if isinstance(exc, AIOutputRejectedError):
                output_rejected = True
                if exc.response_hash:
                    rejection_hashes[exc.response_hash] = rejection_hashes.get(exc.response_hash, 0) + 1
                append_log(
                    book_id,
                    "sensitive_ai_output_rejected",
                    {
                        "strategy": "group",
                        "reason_code": exc.reason_code,
                        "response_hash": exc.response_hash,
                        "preview": exc.preview,
                        "attempt": attempt,
                    },
                )
                try:
                    retry_payload = json.loads(user_prompt)
                except Exception:
                    user_prompt += "\n\n上次返回不合格。只返回完整 JSON 对象，不得遗漏序号，不要解释。"
                else:
                    retry_payload["retry_instruction"] = (
                        "上次返回不合格。只返回完整 JSON 对象；results 必须覆盖全部 hit_index，"
                        "每项只含 hit_index 和 fixed_text，不要解释。"
                    )
                    user_prompt = json.dumps(retry_payload, ensure_ascii=False)
                if exc.response_hash and rejection_hashes[exc.response_hash] >= 2:
                    break
            if service_waiting and not isinstance(exc, AIOutputRejectedError):
                break
            if attempt <= retries:
                time.sleep(0.8 * attempt)
    if output_rejected:
        raise AIServiceUnavailableError(last_error or "AI 返回异常，已拦截并等待重试。")
    if service_waiting:
        raise AIServiceUnavailableError(ai_waiting_error_message(last_error))
    append_log(book_id, "sensitive_ai_group_failed", {"error": last_error, "hit_count": len(hits)})
    return [sensitive_fallback_item(book_id, hit, cfg, last_error) for hit in hits]


def rebuild_text_with_sensitive_fixes(text: str, hits: list[dict[str, Any]], fixed_items: list[dict[str, Any]]) -> str:
    by_index = {int(item.get("hit_index") or 0): item for item in fixed_items if item.get("status") in SENSITIVE_SUCCESS_STATUSES}
    pieces: list[str] = []
    cursor = 0
    for hit in sorted(hits, key=lambda item: (int(item.get("start") or 0), int(item.get("end") or 0))):
        start = int(hit.get("start") or 0)
        end = int(hit.get("end") or start)
        if start < cursor:
            continue
        fixed = by_index.get(int(hit.get("hit_index") or 0))
        if not fixed:
            continue
        pieces.append(text[cursor:start])
        pieces.append(str(fixed.get("after") or ""))
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def repair_sensitive_hits_for_original(book_id: str, text: str, meta: dict[str, Any], cfg: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    sensitive_cfg = sensitive_ai_settings(cfg)
    max_hits = max(0, parse_int(sensitive_cfg.get("max_hits_per_task"), 80))
    context_chars = max(0, parse_int(sensitive_cfg.get("context_chars"), 12))
    hits = find_sensitive_hits(text, "original", max_hits=max_hits, context_chars=context_chars)
    if not hits:
        strategy = "group" if sensitive_cfg.get("group_hits", True) is not False else "single"
        save_sensitive_records(book_id, "ai_fix", [], [], "skipped", strategy=strategy)
        return text, {"mode": "ai_fix", "strategy": strategy, "status": "skipped", "hit_count": 0, "fixed_count": 0, "model": ai_model_label("sensitive_fix", cfg)}
    strategy = "group" if sensitive_cfg.get("group_hits", True) is not False else "single"
    save_sensitive_records(book_id, "ai_fix", hits, [], "pending", strategy=strategy)
    if not ai_ready(cfg, "sensitive_fix"):
        save_sensitive_records(book_id, "ai_fix", hits, [], "waiting_ai_config", strategy=strategy)
        raise RuntimeError("敏感词AI修复模型未配置")

    fixed_items: list[dict[str, Any]] = []
    try:
        if strategy == "group":
            fixed_items = repair_sensitive_hits_group(book_id, meta, hits, cfg)
        else:
            concurrency = max(1, parse_int(sensitive_cfg.get("concurrency"), 4))
            service_errors: list[str] = []
            with ThreadPoolExecutor(max_workers=min(concurrency, len(hits))) as pool:
                future_map = {}
                for hit in hits:
                    worker_context = contextvars.copy_context()
                    future_map[
                        pool.submit(worker_context.run, repair_sensitive_hit, book_id, meta, hit, cfg)
                    ] = hit
                for future in as_completed(future_map):
                    try:
                        fixed_items.append(future.result())
                    except AIServiceUnavailableError as exc:
                        service_errors.append(str(exc))
            if service_errors:
                raise AIServiceUnavailableError(service_errors[0])
    except AIServiceUnavailableError as exc:
        save_sensitive_records(book_id, "ai_fix", hits, [], "waiting_ai_service", strategy=strategy)
        append_log(book_id, "sensitive_ai_waiting_service", {"error": str(exc), "hit_count": len(hits), "strategy": strategy})
        raise
    fixed_items.sort(key=lambda item: int(item.get("hit_index") or 0))
    failed = [item for item in fixed_items if item.get("status") not in SENSITIVE_SUCCESS_STATUSES]
    done_count = len([item for item in fixed_items if item.get("status") in SENSITIVE_SUCCESS_STATUSES])
    repaired = rebuild_text_with_sensitive_fixes(text, hits, fixed_items)
    if failed:
        save_sensitive_records(book_id, "ai_fix", hits, fixed_items, "partial", strategy=strategy)
        append_log(
            book_id,
            "sensitive_ai_partial",
            {
                "hit_count": len(hits),
                "fixed_count": done_count,
                "failed_count": len(failed),
                "errors": [str(item.get("error") or item.get("keyword") or "") for item in failed[:5]],
            },
        )
        return repaired, {
            "mode": "ai_fix",
            "strategy": strategy,
            "status": "partial",
            "hit_count": len(hits),
            "fixed_count": done_count,
            "failed_count": len(failed),
            "model": ai_model_label("sensitive_fix", cfg),
        }
    save_sensitive_records(book_id, "ai_fix", hits, fixed_items, "done", strategy=strategy)
    return repaired, {"mode": "ai_fix", "strategy": strategy, "status": "done", "hit_count": len(hits), "fixed_count": done_count, "failed_count": 0, "model": ai_model_label("sensitive_fix", cfg)}


def process_original_text(book_id: str, raw_text: str, meta: dict[str, Any] | None = None, cfg: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    cfg = cfg or app_config()
    meta = meta or read_meta(book_id) or {"book_id": book_id}
    layout_cfg = dict(cfg.get("layout") or {})
    if layout_cfg.get("apply_to_original", True) is False:
        return normalize_newlines(raw_text), {"mode": "disabled", "status": "skipped", "hit_count": 0, "fixed_count": 0}

    def finish(source: str, info: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        source = "\n".join(smart_layout.basic_clean_lines(source))
        formatted = apply_smart_document_text(source, cfg)
        record = store_layout_source(book_id, "original", source, formatted)
        records = dict(meta.get("smart_layout_records") or {})
        records["original"] = record
        meta["smart_layout_records"] = records
        return formatted, info

    min_chars = short_original_min_chars(cfg)
    if min_chars and 0 < len(raw_text) < min_chars:
        save_sensitive_records(book_id, "skipped_short_original", [], [], "skipped")
        return finish(raw_text, {
            "mode": "skipped_short_original", "status": "skipped",
            "hit_count": 0, "fixed_count": 0, "failed_count": 0,
        })

    layout_rules = read_json(CONFIG_LAYOUT_RULES, {}) or {}
    preprocessed = prepare_document_text(raw_text, "original", include_sensitive=False, cfg=cfg)
    if layout_cfg.get("apply_sensitive", True) is False or layout_rules.get("apply_sensitive_replace", True) is False:
        save_sensitive_records(book_id, "disabled", [], [], "skipped")
        return finish(preprocessed, {"mode": "disabled", "status": "skipped", "hit_count": 0, "fixed_count": 0})

    sensitive_cfg = sensitive_ai_settings(cfg)
    max_hits = max(0, parse_int(sensitive_cfg.get("max_hits_per_task"), 80))
    context_chars = max(0, parse_int(sensitive_cfg.get("context_chars"), 12))
    if sensitive_ai_enabled(cfg):
        repaired, info = repair_sensitive_hits_for_original(book_id, preprocessed, meta, cfg)
        return finish(repaired, info)

    hits = find_sensitive_hits(preprocessed, "original", max_hits=max_hits, context_chars=context_chars)
    fixed_items = local_sensitive_replace_items(book_id, hits)
    replaced = rebuild_text_with_sensitive_fixes(preprocessed, hits, fixed_items)
    failed = [item for item in fixed_items if item.get("status") not in SENSITIVE_SUCCESS_STATUSES]
    status = "partial" if failed else ("done" if hits else "skipped")
    save_sensitive_records(book_id, "replace", hits, fixed_items, status, strategy="local")
    return finish(replaced, {
        "mode": "replace", "strategy": "local", "status": status,
        "hit_count": len(hits), "fixed_count": len(fixed_items) - len(failed),
        "failed_count": len(failed),
    })


def sensitive_ai_stage_pending(book_id: str, meta: dict[str, Any] | None = None) -> bool:
    meta = meta or read_meta(book_id)
    if not meta or not text_file_has_content(original_raw_path(book_id)):
        return False
    original_status = clean_cell(meta.get("original_status"))
    sensitive_status = clean_cell(meta.get("sensitive_status"))
    return original_status == "waiting_sensitive_ai" or (
        original_status != "done"
        and sensitive_status in {"waiting_ai_service", "waiting_sensitive_ai", "pending", "processing"}
    )


def process_waiting_sensitive_ai_for_task(book_id: str, meta: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    require_task_schedule_due(read_meta(book_id) or meta)
    """Continue sensitive-AI processing from persisted raw text without fetching again."""
    raw_path = original_raw_path(book_id)
    try:
        raw_text = raw_path.read_text(encoding="utf-8")
    except Exception as exc:
        meta["original_status"] = "process_failed"
        meta["status"] = "original_process_failed"
        meta["sensitive_status"] = "failed"
        meta["queue_stage"] = "sensitive_ai"
        meta["error"] = f"raw file could not be read: {exc}"
        meta["updated_at"] = now_iso()
        write_meta(book_id, meta)
        append_log(book_id, "sensitive_ai_process_failed", {"error": str(exc)})
        return meta
    meta["original_status"] = "waiting_sensitive_ai"
    meta["status"] = "waiting_sensitive_ai"
    meta["queue_stage"] = "sensitive_ai"
    meta["sensitive_status"] = "processing"
    meta["updated_at"] = now_iso()
    write_meta(book_id, meta)
    try:
        processed_original, sensitive_info = process_original_text(book_id, raw_text, meta, cfg)
    except AIServiceUnavailableError as exc:
        meta["original_status"] = "waiting_sensitive_ai"
        meta["status"] = "waiting_sensitive_ai"
        meta["queue_stage"] = "sensitive_ai"
        meta["queue_status"] = "pending"
        meta["original_processed_at"] = ""
        meta["sensitive_status"] = "waiting_ai_service"
        meta["sensitive_fixed_count"] = 0
        meta["sensitive_failed_count"] = 0
        meta["error"] = str(exc)
        schedule_task_retry(
            meta,
            "sensitive",
            exc,
            retry_after_seconds=ai_retry_delay_hint_seconds(exc),
        )
        meta["updated_at"] = now_iso()
        write_meta(book_id, meta)
        append_log(book_id, "sensitive_ai_waiting", {"raw_chars": len(raw_text), "error": str(exc)})
        return meta
    except Exception as exc:
        meta["original_status"] = "process_failed"
        meta["status"] = "original_process_failed"
        meta["queue_stage"] = "sensitive_ai"
        meta["sensitive_status"] = "failed"
        meta["original_processed_at"] = ""
        meta["error"] = f"raw text was captured but sensitive-AI processing failed: {exc}"
        meta["updated_at"] = now_iso()
        write_meta(book_id, meta)
        append_log(book_id, "sensitive_ai_process_failed", {"raw_chars": len(raw_text), "error": str(exc)})
        return meta

    write_layout_text_atomic(original_path(book_id), processed_original)
    processed_chars = len(processed_original)
    meta["original_raw_status"] = "done"
    meta["original_raw_chars"] = len(raw_text)
    meta["original_chars"] = processed_chars
    meta["original_processed_at"] = now_iso()
    meta["sensitive_mode"] = sensitive_info.get("mode", "")
    meta["sensitive_status"] = sensitive_info.get("status", "")
    meta["sensitive_hit_count"] = sensitive_info.get("hit_count", 0)
    meta["sensitive_fixed_count"] = sensitive_info.get("fixed_count", 0)
    meta["sensitive_failed_count"] = sensitive_info.get("failed_count", 0)
    meta["sensitive_model"] = sensitive_info.get("model", "")
    meta["queue_stage"] = "original"
    clear_task_retry(meta, "sensitive")
    min_chars = short_original_min_chars(cfg)
    if min_chars and processed_chars < min_chars:
        return mark_original_too_short(book_id, meta, processed_chars, min_chars)
    meta = clear_original_too_short(book_id, meta)
    meta["original_status"] = "done"
    meta["status"] = "original_done"
    if meta.get("ai_status") == "waiting_original":
        meta["ai_status"] = "waiting_generate"
    meta["error"] = ""
    meta["updated_at"] = now_iso()
    write_meta(book_id, meta)
    append_log(
        book_id,
        "sensitive_ai_resumed",
        {"raw_chars": len(raw_text), "chars": processed_chars, "sensitive": sensitive_info},
    )
    return meta


def parse_positions(value: Any) -> list[int]:
    if isinstance(value, list):
        raw_items = value
    else:
        raw_items = re.split(r"[\s,，、|/]+", str(value or ""))
    positions = []
    for item in raw_items:
        number = parse_int(item, 0)
        if number > 0 and number not in positions:
            positions.append(number)
    return positions


def enabled_rules(value: Any) -> list[dict[str, Any]]:
    return [dict(item) for item in normalize_items(value) if isinstance(item, dict) and item.get("enabled", True) is not False]


def safe_pattern_match(pattern: str, line: str) -> bool:
    try:
        return bool(re.match(pattern, line))
    except re.error:
        return pattern.strip() == line.strip()


def apply_chapter_cleanup(text: str) -> str:
    chapter = read_json(CONFIG_CHAPTER_RULES, {}) or {}
    cfg = app_config()
    layout = dict(cfg.get("layout") or {})
    if layout.get("apply_chapter_cleanup") is False:
        return text
    if chapter.get("chapter_cleanup_enabled", True) is False:
        return text
    remove_standalone = chapter.get("chapter_remove_standalone", True)
    remove_inline = chapter.get("chapter_remove_inline", False)
    exact_rules = enabled_rules(chapter.get("chapter_exact_rules")) + enabled_rules(chapter.get("chapter_builtin_exact_rules"))
    inline_rules = enabled_rules(chapter.get("chapter_inline_rules")) + enabled_rules(chapter.get("chapter_builtin_inline_rules"))
    out = []
    for raw in text_lines(text):
        if not raw.strip():
            out.append(raw)
            continue
        should_remove = False
        if remove_standalone:
            should_remove = any(safe_pattern_match(str(rule.get("find") or ""), raw) for rule in exact_rules)
        if not should_remove and remove_inline:
            should_remove = any(safe_pattern_match(str(rule.get("find") or ""), raw) for rule in inline_rules)
        out.append("" if should_remove else raw)
    return "\n".join(out)


def smart_layout_settings(cfg: dict[str, Any]) -> dict[str, Any]:
    layout = dict(cfg.get("layout") or {})
    return smart_layout.normalize_settings(layout.get("smart"))


def prepare_document_text(
    text: str,
    scope: str = "original",
    include_sensitive: bool = True,
    cfg: dict[str, Any] | None = None,
) -> str:
    """Run independent text rules before the single smart-layout stage."""
    cfg = cfg or app_config()
    layout = dict(cfg.get("layout") or {})
    value = normalize_newlines(text)
    if scope == "original" and layout.get("apply_to_original", True) is False:
        return value
    if scope == "ai" and layout.get("apply_to_ai", True) is False:
        return value
    value = "\n".join(smart_layout.basic_clean_lines(value))
    rules = read_json(CONFIG_LAYOUT_RULES, {}) or {}
    if include_sensitive and layout.get("apply_sensitive", True) and rules.get("apply_sensitive_replace", True) is not False:
        if not (scope == "original" and sensitive_ai_enabled(cfg)):
            value = apply_sensitive(value, scope)
    value = apply_chapter_cleanup(value)
    return "\n".join(smart_layout.basic_clean_lines(value))


def apply_smart_document_text(text: str, cfg: dict[str, Any]) -> str:
    settings = smart_layout_settings(cfg)
    if settings.get("enabled") is False:
        return "\n".join(smart_layout.basic_clean_lines(text))
    return smart_layout.format_document(text, settings, preview_limit=0)["text"]


def process_document_text(
    text: str,
    scope: str = "original",
    include_sensitive: bool = True,
    cfg: dict[str, Any] | None = None,
) -> str:
    cfg = cfg or app_config()
    layout = dict(cfg.get("layout") or {})
    if scope == "original" and layout.get("apply_to_original", True) is False:
        return normalize_newlines(text)
    if scope == "ai" and layout.get("apply_to_ai", True) is False:
        return normalize_newlines(text)
    prepared = prepare_document_text(text, scope, include_sensitive=include_sensitive, cfg=cfg)
    return apply_smart_document_text(prepared, cfg)


def rule_trace_samples(before: str, after: str, limit: int = 8) -> list[dict[str, Any]]:
    before_lines = text_lines(before)
    after_lines = text_lines(after)
    samples: list[dict[str, Any]] = []
    for index in range(max(len(before_lines), len(after_lines))):
        before_line = before_lines[index] if index < len(before_lines) else ""
        after_line = after_lines[index] if index < len(after_lines) else ""
        if before_line == after_line:
            continue
        samples.append({"line": index + 1, "before": before_line, "after": after_line})
        if len(samples) >= limit:
            break
    return samples


def rule_stage(name: str, title: str, text: str, before: str | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "title": title,
        "chars": len(text or ""),
        "lines": len(text_lines(text)),
        "changed": before is not None and before != text,
        "samples": rule_trace_samples(before or "", text) if before is not None else [],
        "preview": "\n".join(text_lines(text)[:12]),
    }


def process_document_trace(text: str, scope: str = "original") -> list[dict[str, Any]]:
    cfg = app_config()
    layout = dict(cfg.get("layout") or {})
    scope = clean_cell(scope) or "original"
    if scope not in {"original", "ai"}:
        scope = "original"
    source = normalize_newlines(text)
    stages = [rule_stage("raw", "处理前内容", source)]
    if (scope == "original" and layout.get("apply_to_original", True) is False) or (
        scope == "ai" and layout.get("apply_to_ai", True) is False
    ):
        return stages
    basic = "\n".join(smart_layout.basic_clean_lines(source))
    stages.append(rule_stage("basic", "基础清理：空行和行首缩进", basic, source))
    prepared = prepare_document_text(basic, scope, cfg=cfg)
    stages.append(rule_stage("independent_rules", "独立的敏感词与章节规则", prepared, basic))
    formatted = apply_smart_document_text(prepared, cfg)
    stages.append(rule_stage("smart_layout", "智能模拟排版", formatted, prepared))
    return stages


def task_rules_trace(book_id: str) -> dict[str, Any]:
    book_id = safe_book_id(book_id)
    if not book_id:
        raise HTTPException(status_code=404, detail="ID无效")
    meta = require_task_visible(book_id)
    if not meta:
        raise HTTPException(status_code=404, detail="任务不存在")
    source_name = "original_raw"
    source_path = original_raw_path(book_id)
    if not source_path.exists():
        source_name = "original"
        source_path = original_path(book_id)
    if not source_path.exists():
        raise HTTPException(status_code=404, detail="没有可追踪的原文文件")
    source_text = source_path.read_text(encoding="utf-8")
    saved_text = original_path(book_id).read_text(encoding="utf-8") if original_path(book_id).exists() else ""
    return {
        "meta": meta,
        "source": source_name,
        "source_chars": len(source_text),
        "saved_original_chars": len(saved_text),
        "stages": process_document_trace(source_text, "original"),
    }


def format_text(text: str) -> str:
    return process_document_text(text, "ai")


def first_enabled_profile() -> dict[str, Any]:
    data = read_json(CONFIG_REWRITE_TEMPLATES, {}) or {}
    profiles = [dict(item) for item in normalize_items(data.get("profiles")) if isinstance(item, dict) and item.get("enabled", True) is not False]
    if not profiles:
        return {}
    cfg = app_config()
    rewrite = dict(cfg.get("rewrite") or {})
    wanted = clean_cell(rewrite.get("default_template_id"))
    if wanted:
        for item in profiles:
            if clean_cell(item.get("id")) == wanted:
                return item
    for item in profiles:
        if clean_cell(item.get("name")) == "改文大师":
            return item
    return profiles[0]


def choose_opening_phrase(meta: dict[str, Any]) -> dict[str, Any]:
    data = read_json(CONFIG_OPENING_PHRASES, {}) or {}
    items = [
        normalize_opening_item(dict(item), index)
        for index, item in enumerate(normalize_items(data.get("items")))
        if isinstance(item, dict) and item.get("enabled", True) is not False
    ]
    if not items:
        return {}
    wanted_id = clean_cell(meta.get("opening_phrase_id"))
    wanted_name = clean_cell(meta.get("opening_phrase_name"))
    for item in items:
        if wanted_id and clean_cell(item.get("id")) == wanted_id:
            return item
        if wanted_name and clean_cell(item.get("name")) == wanted_name:
            return item
    style = clean_cell(meta.get("style"))
    matching_items = [item for item in items if style and clean_cell(item.get("style")) == style]
    return secrets.choice(matching_items) if matching_items else {}


def score_reference(reference: dict[str, Any], meta: dict[str, Any], original: str) -> int:
    score = 0
    if clean_cell(reference.get("style")) and clean_cell(reference.get("style")) == clean_cell(meta.get("style")):
        score += 5
    if clean_cell(reference.get("gender")) and clean_cell(reference.get("gender")) == clean_cell(meta.get("gender")):
        score += 3
    source = " ".join([clean_cell(meta.get("tags")), clean_cell(meta.get("reason")), original[:1200]])
    for tag in normalize_items(reference.get("tags")):
        if clean_cell(tag) and clean_cell(tag) in source:
            score += 1
    return score


def choose_high_imitation_reference(meta: dict[str, Any], original: str) -> dict[str, Any]:
    data = read_json(CONFIG_HIGH_IMITATION, {}) or {}
    references = [dict(item) for item in normalize_items(data.get("references")) if isinstance(item, dict) and item.get("enabled", True) is not False]
    if not references:
        return {}
    wanted_id = clean_cell(meta.get("high_imitation_reference_id"))
    if wanted_id:
        for item in references:
            if clean_cell(item.get("id")) == wanted_id:
                return item
    return max(references, key=lambda item: score_reference(item, meta, original))


def high_imitation_prompt() -> str:
    data = read_json(CONFIG_HIGH_IMITATION, {}) or {}
    prompts = [dict(item) for item in normalize_items(data.get("prompts")) if isinstance(item, dict)]
    for item in prompts:
        for key in ("content", "prompt", "system_prompt"):
            if clean_cell(item.get(key)):
                return str(item.get(key))
    return (
        "请先拆解参考文案的开口方式、节奏和冲突表达，再落回目标原文真实冲突。"
        "只能仿写前段，不能照搬参考剧情，不能新增重大设定。"
    )


def normalize_rewrite_method(value: str) -> str:
    method = clean_cell(value)
    aliases = {
        "high": "high_imitation",
        "mimic": "high_imitation",
        "高仿": "high_imitation",
        "opening": "opening_instruction",
        "开头词": "opening_instruction",
        "instruction": "instruction",
        "指令": "instruction",
    }
    method = aliases.get(method, method)
    return method if method in {"high_imitation", "opening_instruction", "instruction"} else ""


def parse_method_sequence(value: Any) -> list[str]:
    if isinstance(value, list):
        raw = value
    else:
        raw = re.split(r"[\s,，、|/]+", str(value or ""))
    result = []
    for item in raw:
        method = normalize_rewrite_method(str(item))
        if method:
            result.append(method)
    return result


def normalize_ai_slot_methods(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, str] = {}
    for key, raw_method in value.items():
        key_text = clean_cell(key).lower()
        match = re.search(r"(\d{1,2})", key_text)
        if not match:
            continue
        index = int(match.group(1))
        if index < 1 or index > 20:
            continue
        method = normalize_rewrite_method(str(raw_method))
        if method:
            result[f"ai{index}"] = method
    return result


def method_for_ai_index(rewrite: dict[str, Any], index: int) -> str:
    slot_methods = normalize_ai_slot_methods(rewrite.get("ai_slot_methods"))
    slot_method = slot_methods.get(f"ai{max(1, int(index or 1))}")
    if slot_method:
        return slot_method
    sequence = parse_method_sequence(rewrite.get("method_sequence"))
    if sequence:
        return sequence[(max(1, index) - 1) % len(sequence)]
    return normalize_rewrite_method(str(rewrite.get("strategy") or "")) or "instruction"


def method_label(method: str) -> str:
    return {
        "high_imitation": "高仿文章",
        "opening_instruction": "开头词+指令",
        "instruction": "指令改文",
    }.get(method, method)


def fill_prompt_template(template: str, variables: dict[str, Any]) -> str:
    result = str(template or "")
    for key, value in variables.items():
        result = result.replace("{" + key + "}", str(value or ""))
    return result


def build_high_imitation_messages(
    meta: dict[str, Any],
    original: str,
    target_lines: str,
    anchor_lines: str,
    process_line_count: int,
    version_index: int,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    cfg = app_config()
    rewrite = dict(cfg.get("rewrite") or {})
    reference = choose_high_imitation_reference(meta, original) if rewrite.get("high_imitation_mode", "auto") != "off" else {}
    selected: dict[str, Any] = {
        "strategy": "high_imitation",
        "strategy_name": method_label("high_imitation"),
        "ai_index": version_index,
        "high_imitation_has_reference": bool(reference),
        "response_mode": "changed_lines_json",
    }
    reference_text = ""
    if reference:
        selected["high_imitation_reference_id"] = reference.get("id", "")
        selected["high_imitation_reference_name"] = reference.get("name", "")
        reference_text = (
            f"名称：{reference.get('name', '')}\n"
            f"风格：{reference.get('style', '')}\n"
            f"男女频：{reference.get('gender', '')}\n"
            f"标签：{', '.join(str(item) for item in normalize_items(reference.get('tags')))}\n"
            f"参考内容：{reference.get('reference_text', '')}\n"
            f"拆解：{reference.get('analysis', '')}"
        )
    else:
        reference_text = "当前高仿文章库没有匹配参考文案。请只按高仿处理指令拆原文前段节奏，不要新增剧情。"
    system_prompt = high_imitation_prompt()
    user_prompt = json.dumps(
        {
            "book_id": meta.get("book_id") or meta.get("id") or "",
            "book_name": meta.get("book_name", ""),
            "style": meta.get("style", ""),
            "gender": meta.get("gender", ""),
            "version_index": version_index,
            "reference": reference_text,
            "full_text": original,
            "target_lines_text": target_lines,
            "anchor_lines_text": anchor_lines,
            "line_count": process_line_count,
            "task": "只高仿改写待处理块。参考文案只借开口方式、句式节奏、冲突结构，不照搬参考剧情。只读锚点不能复制，后文由本地系统拼回。",
            "return_format": {
                "id": meta.get("book_id") or meta.get("id") or "",
                "changed_lines": [{"line_no": 1, "text": "完整改写后的待处理块，可以包含换行"}],
            },
        },
        ensure_ascii=False,
    )
    return [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}], selected


def build_rewrite_extra_instruction(
    meta: dict[str, Any],
    original: str,
    strategy: str,
    version_index: int,
) -> tuple[str, dict[str, Any]]:
    cfg = app_config()
    rewrite = dict(cfg.get("rewrite") or {})
    parts = [
        f"本次生成第 {version_index} 个AI文案。",
        f"风格类型：{meta.get('style', '')}",
        f"男女频：{meta.get('gender', '')}",
    ]
    selected: dict[str, Any] = {"strategy": strategy, "strategy_name": method_label(strategy)}

    if strategy == "opening_instruction" and rewrite.get("opening_phrase_mode", "auto") != "off":
        opening = choose_opening_phrase(meta)
        if opening:
            selected["opening_phrase_id"] = opening.get("id", "")
            selected["opening_phrase_name"] = opening.get("name", "")
            selected["opening_phrase_style"] = opening.get("style", "")
            parts.append(
                "【已选开头词模板】\n"
                f"适用风格类型：{opening.get('style', '')}\n"
                f"名称：{opening.get('name', '')}\n"
                f"开头词骨架：{opening.get('content', '')}\n"
                f"拆解说明：{opening.get('analysis', '')}\n"
                f"槽位/适配提示：{opening.get('slot_hint', '')}\n"
                "要求：只借开口方式、句式节奏和钩子方向，不能照搬非原文剧情。"
            )

    custom_prompt = clean_cell(rewrite.get("prompt"))
    if custom_prompt:
        parts.append("【当前改文提示词】\n" + custom_prompt)
    return "\n\n".join(parts), selected


def build_rewrite_messages(
    meta: dict[str, Any],
    original: str,
    target_lines: str,
    anchor_lines: str,
    process_line_count: int,
    version_index: int,
    strategy: str = "",
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    cfg = app_config()
    rewrite = dict(cfg.get("rewrite") or {})
    strategy = normalize_rewrite_method(strategy) or normalize_rewrite_method(clean_cell(rewrite.get("strategy"))) or "instruction"
    if strategy == "high_imitation":
        return build_high_imitation_messages(meta, original, target_lines, anchor_lines, process_line_count, version_index)
    profile = first_enabled_profile()
    extra_instruction, selected = build_rewrite_extra_instruction(meta, original, strategy, version_index)
    selected["rewrite_template_id"] = profile.get("id", "")
    selected["rewrite_template_name"] = profile.get("name", "")
    response_mode = clean_cell(profile.get("response_mode")).lower()
    if response_mode not in {"changed_lines_json", "plain_text"}:
        raise ValueError(f"改文模板 response_mode 未配置或不受支持：{response_mode or '空'}")
    selected["response_mode"] = response_mode
    variables = {
        "content_id": meta.get("book_id") or meta.get("id") or "",
        "book_id": meta.get("book_id") or meta.get("id") or "",
        "book_name": meta.get("book_name", ""),
        "style": meta.get("style", ""),
        "gender": meta.get("gender", ""),
        "full_text": original,
        "target_lines_text": target_lines,
        "anchor_lines_text": anchor_lines,
        "line_count": process_line_count,
        "extra_instruction": extra_instruction,
    }
    system_prompt = str(profile.get("system_prompt") or rewrite.get("prompt") or "")
    user_template = str(profile.get("user_prompt_template") or "")
    if user_template:
        user_prompt = fill_prompt_template(user_template, variables)
    else:
        user_prompt = json.dumps(
            {
                "book_id": variables["book_id"],
                "book_name": variables["book_name"],
                "style": variables["style"],
                "gender": variables["gender"],
                "full_text": original,
                "target_lines_text": target_lines,
                "anchor_lines_text": anchor_lines,
                "line_count": process_line_count,
                "extra_instruction": extra_instruction,
                "output": "只输出改写后的正文，不要解释。",
            },
            ensure_ascii=False,
        )
    return [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}], selected


def build_rewrite_retry_messages(
    base_messages: list[dict[str, str]],
    *,
    reason_code: str,
    meta: dict[str, Any],
    target_lines: str,
    anchor_lines: str,
    process_line_count: int,
) -> list[dict[str, str]]:
    book_id = clean_cell(meta.get("book_id") or meta.get("id"))
    if reason_code == "provider_policy_rejection":
        reduced_payload = {
            "book_id": book_id,
            "book_name": clean_cell(meta.get("book_name")),
            "style": clean_cell(meta.get("style")),
            "gender": clean_cell(meta.get("gender")),
            "target_lines_text": target_lines,
            "anchor_lines_text": anchor_lines,
            "line_count": process_line_count,
            "task": "只改写 target_lines_text；anchor_lines_text 只用于衔接，不得复制。不要解释。",
            "required_json": {
                "id": book_id,
                "changed_lines": [{"line_no": 1, "text": "完整改写后的待处理块"}],
            },
        }
        return [
            {
                "role": "system",
                "content": "你是小说局部改写助手。只处理给出的短文本块，保持人物关系与剧情事实，且只返回完整 JSON 对象。",
            },
            {"role": "user", "content": json.dumps(reduced_payload, ensure_ascii=False)},
        ]
    messages = [dict(item) for item in base_messages]
    reminder = (
        "\n\n【格式纠正】上次返回未通过校验。只能返回一个完整 JSON 对象，"
        "顶层字段只能是 id、changed_lines；id 必须与任务书籍ID完全一致；"
        "changed_lines 必须是非空数组，每项只能含正整数 line_no 和非空字符串 text。"
        "不要 Markdown 围栏，不要解释，不要在 JSON 前后附加任何正文。"
    )
    if messages:
        messages[-1]["content"] = str(messages[-1].get("content") or "") + reminder
    return messages


def ai_response_text_sha256(value: Any) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8", errors="replace")).hexdigest()


def normalize_ai_text_for_equivalence(value: Any) -> str:
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.strip() for line in text.split("\n") if line.strip())


def parse_ai_json_envelope(content: Any, *, context: str = "改文响应") -> tuple[Any, str, str]:
    """Parse one deterministic JSON envelope and return any trailing text.

    The trailing text is not accepted here.  The schema-aware caller may only
    discard it after proving that it is an exact duplicate of the extracted
    business text.
    """
    raw = str(content or "")
    text, fenced = strip_complete_ai_code_fence(raw)
    rejected = detect_ai_output_pollution(text)
    if rejected and rejected[0] not in {"json_artifact", "escaped_newline_artifact"}:
        reason_code, detail = rejected
        raise ai_output_rejection(raw, reason_code, f"{context}：{detail}")
    if not text:
        raise ai_output_rejection(raw, "empty_output", f"{context}为空")

    trailing = ""
    normalization_kind = "unwrapped_code_fence_json" if fenced else "strict_json"
    try:
        parsed = json.loads(text)
    except Exception as full_error:
        try:
            parsed, end = json.JSONDecoder().raw_decode(text)
        except Exception as raw_decode_error:
            # Some OpenAI-compatible gateways serialize the requested JSON as
            # a complete Python dict literal.  literal_eval is deterministic
            # and safe for literals, so a complete document can be normalized
            # without asking the model (and charging the user) again.
            try:
                parsed = ast.literal_eval(text)
            except Exception as literal_error:
                raise ai_output_rejection(raw, "invalid_json", f"{context}不是完整合法 JSON：{full_error}") from literal_error
            if not isinstance(parsed, (dict, list, str)):
                raise ai_output_rejection(raw, "schema_error", f"{context}字面量不是可用对象") from raw_decode_error
            normalization_kind = "python_literal_json"
            if fenced:
                normalization_kind += "+unwrapped_code_fence"
        else:
            trailing = text[end:].strip()
    if isinstance(parsed, str):
        nested_text = parsed.lstrip("\ufeff").strip()
        try:
            parsed = json.loads(nested_text)
        except Exception as exc:
            raise ai_output_rejection(raw, "invalid_json", f"{context}二次编码内容不是完整合法 JSON：{exc}") from exc
        normalization_kind = "decoded_json_string"
        if fenced:
            normalization_kind += "+unwrapped_code_fence"
    return parsed, normalization_kind, trailing


def validate_ai_changed_lines_payload(
    parsed: Any,
    *,
    raw: str,
    expected_id: str,
    process_line_count: int,
    allowed_source_text: str = "",
) -> str:
    if not isinstance(parsed, dict):
        raise ai_output_rejection(raw, "schema_error", "改文响应顶层必须是 JSON 对象")
    if set(parsed) != {"id", "changed_lines"}:
        raise ai_output_rejection(raw, "schema_error", "改文响应顶层只能包含 id 和 changed_lines")
    if clean_cell(parsed.get("id")) != clean_cell(expected_id):
        raise ai_output_rejection(raw, "id_mismatch", "改文响应 id 与当前任务不一致")
    changed_lines = parsed.get("changed_lines")
    if not isinstance(changed_lines, list) or not changed_lines:
        raise ai_output_rejection(raw, "schema_error", "changed_lines 必须是非空数组")
    maximum_line = max(1, int(process_line_count or 1))
    seen_lines: set[int] = set()
    parts: list[str] = []
    for item in changed_lines:
        if not isinstance(item, dict) or set(item) != {"line_no", "text"}:
            raise ai_output_rejection(raw, "schema_error", "changed_lines 每项只能包含 line_no 和 text")
        line_no = item.get("line_no")
        if isinstance(line_no, bool) or not isinstance(line_no, int) or line_no <= 0 or line_no > maximum_line:
            raise ai_output_rejection(raw, "line_number_error", "changed_lines 存在非法或越界行号")
        if line_no in seen_lines:
            raise ai_output_rejection(raw, "line_number_error", "changed_lines 存在重复行号")
        seen_lines.add(line_no)
        value = item.get("text")
        if not isinstance(value, str) or not value.strip():
            raise ai_output_rejection(raw, "schema_error", "changed_lines.text 必须是非空字符串")
        ensure_ai_output_safe(value, allowed_source=allowed_source_text, context="改写正文")
        parts.append(value.strip())
    changed = "\n".join(parts).strip()
    ensure_ai_output_safe(changed, allowed_source=allowed_source_text, context="改写正文")
    return changed


def ai_response_normalization_record(raw: str, normalized: str, kind: str) -> dict[str, Any]:
    return {
        "kind": clean_cell(kind) or "unknown",
        "changed": clean_cell(kind) not in {"strict_json", "plain_text"},
        "raw_sha256": ai_response_text_sha256(raw),
        "normalized_sha256": ai_response_text_sha256(normalized),
    }


def looks_like_changed_lines_envelope(value: Any) -> bool:
    probe = str(value or "").lstrip("\ufeff").strip()[:4000].replace('\\"', '"')
    return bool(
        re.match(r"^\s*(?:['\"]\s*)?[\[{]", probe)
        and re.search(r'[\"\']changed_lines[\"\']\s*:', probe)
        and re.search(r'[\"\'](?:id|line_no)[\"\']\s*:', probe)
    )


AI_CHANGED_KEY_PATTERN = re.compile(
    r"(?<!\\)(?P<quote>[\"'])(?P<key>id|changed_lines|line_no|text)(?P=quote)\s*:\s*"
)


def decode_complete_loose_string(value: str, start: int) -> tuple[str, int, bool]:
    """Decode one complete quoted value, tolerating literal newlines only.

    A candidate quote closes the value only when the following character is a
    JSON structural delimiter.  This lets us recover prose containing raw
    newlines or unescaped dialogue quotes, while an actually truncated string
    still has no valid closing boundary and is rejected.
    """
    if start < 0 or start >= len(value) or value[start] not in {'"', "'"}:
        raise ValueError("字符串值缺少引号")
    quote = value[start]
    if quote == '"':
        try:
            decoded, relative_end = json.JSONDecoder().raw_decode(value[start:])
        except Exception:
            decoded = None
            relative_end = 0
        if isinstance(decoded, str):
            absolute_end = start + relative_end
            probe = value[absolute_end:].lstrip()
            if not probe or probe[0] in ",}]":
                return decoded, absolute_end, False

    output: list[str] = []
    index = start + 1
    simple_escapes = {
        '"': '"',
        "'": "'",
        "\\": "\\",
        "/": "/",
        "b": "\b",
        "f": "\f",
        "n": "\n",
        "r": "\r",
        "t": "\t",
    }
    while index < len(value):
        char = value[index]
        if char == "\\":
            if index + 1 >= len(value):
                raise ValueError("字符串以不完整转义结尾")
            marker = value[index + 1]
            if marker == "u" and index + 5 < len(value):
                digits = value[index + 2 : index + 6]
                if re.fullmatch(r"[0-9a-fA-F]{4}", digits):
                    output.append(chr(int(digits, 16)))
                    index += 6
                    continue
            output.append(simple_escapes.get(marker, marker))
            index += 2
            continue
        if char == quote:
            probe = value[index + 1 :].lstrip()
            if not probe or probe[0] in ",}]":
                return "".join(output), index + 1, True
            # An unescaped quote inside prose is data, not the end of the JSON
            # string.  It is safe to keep because a later structural boundary
            # is still required before recovery succeeds.
            output.append(char)
            index += 1
            continue
        if char == "\r":
            if index + 1 < len(value) and value[index + 1] == "\n":
                index += 1
            output.append("\n")
        else:
            output.append(char)
        index += 1
    raise ValueError("字符串没有完整结束引号")


def recover_malformed_changed_lines_envelope(
    content: Any,
    *,
    expected_id: str,
    process_line_count: int,
    allowed_source_text: str = "",
) -> tuple[str, str]:
    """Recover only complete prose values from a damaged JSON shell.

    This intentionally does not complete a cut-off prose string.  It accepts
    missing commas/brackets, single-quoted wrappers and literal newlines only
    when the task id, every line number and every text value are complete and
    unambiguous.
    """
    raw = str(content or "")
    text, fenced = strip_complete_ai_code_fence(raw)
    if not text.lstrip().startswith(("{", "[")) or not looks_like_changed_lines_envelope(text):
        raise ai_output_rejection(raw, "invalid_json", "改文响应不是可恢复的 changed_lines 文档")
    markers = list(AI_CHANGED_KEY_PATTERN.finditer(text))
    changed_marker = next((item for item in markers if item.group("key") == "changed_lines"), None)
    id_marker = next(
        (item for item in markers if item.group("key") == "id" and (changed_marker is None or item.start() < changed_marker.start())),
        None,
    )
    if changed_marker is None or id_marker is None:
        raise ai_output_rejection(raw, "schema_error", "改文响应缺少完整 id 或 changed_lines")
    try:
        recovered_id, _id_end, id_loose = decode_complete_loose_string(text, id_marker.end())
    except ValueError as exc:
        raise ai_output_rejection(raw, "invalid_json", f"改文响应 id 不完整：{exc}") from exc
    if clean_cell(recovered_id) != clean_cell(expected_id):
        raise ai_output_rejection(raw, "id_mismatch", "改文响应 id 与当前任务不一致")

    line_markers = [item for item in markers if item.group("key") == "line_no" and item.start() > changed_marker.end()]
    text_markers = [item for item in markers if item.group("key") == "text" and item.start() > changed_marker.end()]
    if not line_markers or len(line_markers) != len(text_markers):
        raise ai_output_rejection(raw, "invalid_json", "改文响应行项目不完整，不能安全提取")
    recovered_items: list[dict[str, Any]] = []
    used_loose = id_loose
    last_value_end = 0
    previous_text_end = changed_marker.end()
    for text_marker in text_markers:
        candidates = [item for item in line_markers if previous_text_end <= item.start() < text_marker.start()]
        if len(candidates) != 1:
            raise ai_output_rejection(raw, "invalid_json", "改文响应 line_no 与 text 无法唯一配对")
        line_marker = candidates[0]
        number_match = re.match(r"\d+", text[line_marker.end() :])
        if not number_match:
            raise ai_output_rejection(raw, "line_number_error", "改文响应 line_no 不是完整正整数")
        try:
            recovered_text, value_end, loose = decode_complete_loose_string(text, text_marker.end())
        except ValueError as exc:
            raise ai_output_rejection(raw, "invalid_json", f"改文正文被截断，不能安全补全：{exc}") from exc
        recovered_items.append({"line_no": int(number_match.group(0)), "text": recovered_text})
        used_loose = used_loose or loose
        last_value_end = value_end
        previous_text_end = value_end

    parsed = {"id": recovered_id, "changed_lines": recovered_items}
    changed = validate_ai_changed_lines_payload(
        parsed,
        raw=raw,
        expected_id=expected_id,
        process_line_count=process_line_count,
        allowed_source_text=allowed_source_text,
    )
    suffix = text[last_value_end:].strip()
    suffix_without_structure = re.sub(r"^[\s,\]\}`;]+|[\s,\]\}`;]+$", "", suffix)
    kind = "recovered_malformed_json"
    if used_loose:
        kind += "+normalized_string"
    if fenced:
        kind += "+unwrapped_code_fence"
    if suffix_without_structure:
        if normalize_ai_text_for_equivalence(suffix_without_structure) != normalize_ai_text_for_equivalence(changed):
            raise ai_output_rejection(raw, "mixed_output", "损坏 JSON 后还夹带了无法确认的其他内容")
        kind += "+deduplicated_trailing_copy"
    return changed, kind


def validate_rewrite_prose_candidate(
    value: Any,
    *,
    raw: str,
    allowed_source_text: str = "",
    target_source_text: str = "",
) -> str:
    text = str(value or "").strip()
    ensure_ai_output_safe(text, allowed_source=allowed_source_text, context="改写正文")
    if not text:
        raise ai_output_rejection(raw, "empty_output", "改写正文为空")
    if target_source_text:
        actual = len(re.sub(r"\s+", "", text))
        reference = len(re.sub(r"\s+", "", str(target_source_text or "")))
        minimum = min(180, max(1, int(reference * 0.18)))
        if actual < minimum:
            raise ai_output_rejection(
                raw,
                "incomplete_prose",
                f"改写正文过短，无法确认是完整文案（{actual} < {minimum}）",
            )
    return text


def extract_ai_changed_text(
    content: str,
    *,
    expected_id: str,
    process_line_count: int,
    response_mode: str,
    allowed_source_text: str = "",
    target_source_text: str = "",
    include_normalization: bool = False,
) -> tuple[str, str] | tuple[str, str, dict[str, Any]]:
    mode = clean_cell(response_mode).lower()
    raw = str(content or "")

    def result(changed: str, parsed_mode: str, kind: str) -> tuple[str, str] | tuple[str, str, dict[str, Any]]:
        normalization = ai_response_normalization_record(raw, changed, kind)
        if include_normalization:
            return changed, parsed_mode, normalization
        return changed, parsed_mode

    def extract_json_contract(*, mode_mismatch: bool = False) -> tuple[str, str] | tuple[str, str, dict[str, Any]]:
        try:
            parsed, kind, trailing = parse_ai_json_envelope(raw, context="改文响应")
            changed = validate_ai_changed_lines_payload(
                parsed,
                raw=raw,
                expected_id=expected_id,
                process_line_count=process_line_count,
                allowed_source_text=allowed_source_text,
            )
            if trailing:
                if normalize_ai_text_for_equivalence(trailing) != normalize_ai_text_for_equivalence(changed):
                    raise ai_output_rejection(raw, "mixed_output", "JSON 后附带了与解析正文不一致的内容")
                kind += "+deduplicated_trailing_copy"
        except AIOutputRejectedError as exc:
            if exc.reason_code != "invalid_json":
                raise
            changed, kind = recover_malformed_changed_lines_envelope(
                raw,
                expected_id=expected_id,
                process_line_count=process_line_count,
                allowed_source_text=allowed_source_text,
            )
        changed = validate_rewrite_prose_candidate(
            changed,
            raw=raw,
            allowed_source_text=allowed_source_text,
            target_source_text=target_source_text,
        )
        if mode_mismatch:
            kind = "mode_mismatch_json+" + kind
        return result(changed, "changed_lines_json", kind)

    if mode == "changed_lines_json":
        try:
            return extract_json_contract()
        except AIOutputRejectedError:
            text, fenced = strip_complete_ai_code_fence(raw)
            if (
                looks_like_changed_lines_envelope(text)
                or text.lstrip().startswith(("{", "["))
                or re.search(r"[\"'](?:id|changed_lines|line_no|text)[\"']\s*:", text)
            ):
                raise
            prose = validate_rewrite_prose_candidate(
                text,
                raw=raw,
                allowed_source_text=allowed_source_text,
                target_source_text=target_source_text,
            )
            kind = "mode_mismatch_plain_text"
            if fenced:
                kind += "+unwrapped_code_fence"
            return result(prose, "plain_text", kind)
    if mode == "plain_text":
        text, fenced = strip_complete_ai_code_fence(raw)
        if looks_like_changed_lines_envelope(text):
            return extract_json_contract(mode_mismatch=True)
        quoted_encoded = (
            len(text) >= 2
            and text.startswith('"')
            and text.endswith('"')
            and any(marker in text for marker in ("\\n", "\\r", "\\t", '\\"'))
        )
        if quoted_encoded:
            try:
                decoded = json.loads(text)
            except Exception as exc:
                raise ai_output_rejection(raw, "invalid_json", f"纯文本响应转义结构不完整：{exc}") from exc
            if not isinstance(decoded, str):
                raise ai_output_rejection(raw, "schema_error", "纯文本响应的转义包装必须解码为字符串")
            text = decoded.strip()
            ensure_ai_output_safe(text, allowed_source=allowed_source_text, context="纯文本改文响应")
            return result(text, "plain_text", "decoded_json_string_plain_text")
        ensure_ai_output_safe(text, allowed_source=allowed_source_text, context="纯文本改文响应")
        return result(text.strip(), "plain_text", "unwrapped_code_fence_plain_text" if fenced else "plain_text")
    raise ValueError(f"改文模板 response_mode 未配置或不受支持：{response_mode or '空'}")


def merge_changed_block_with_original(
    original_lines: list[str],
    changed_block: str,
    process_line_count: int,
    *,
    cfg: dict[str, Any] | None = None,
    layout_source_sink: list[str] | None = None,
) -> tuple[str, dict[str, Any]]:
    cfg = cfg or app_config()
    changed_lines = smart_layout.basic_clean_lines(changed_block)
    delete_count = max(1, min(int(process_line_count or 1), len(original_lines)))
    remaining_lines = original_lines[delete_count:]
    merged_lines = changed_lines + remaining_lines
    merged_text = "\n".join(merged_lines)
    layout = dict(cfg.get("layout") or {})
    if layout.get("apply_to_ai", True) is False:
        source = normalize_newlines(merged_text)
        final_text = source
    else:
        source = prepare_document_text(merged_text, "ai", cfg=cfg)
        final_text = apply_smart_document_text(source, cfg)
    if layout_source_sink is not None:
        layout_source_sink.append(source)
    return final_text, {
        "delete_line_count": delete_count,
        "changed_line_count": len(changed_lines),
        "remaining_line_count": len(remaining_lines),
        "final_line_count": len([line for line in text_lines(final_text) if line.strip()]),
    }


def ai_output_validation_records(meta: dict[str, Any]) -> dict[str, dict[str, Any]]:
    value = meta.get("ai_output_validation")
    if not isinstance(value, dict):
        return {}
    return {
        clean_cell(version): dict(record)
        for version, record in value.items()
        if clean_cell(version) and isinstance(record, dict)
    }


def ai_output_retry_records(meta: dict[str, Any]) -> dict[str, dict[str, Any]]:
    value = meta.get("ai_output_retry")
    if not isinstance(value, dict):
        return {}
    return {
        clean_cell(version): dict(record)
        for version, record in value.items()
        if clean_cell(version) and isinstance(record, dict)
    }


def ai_output_file_record(
    path: Path,
    *,
    status: str,
    reason_code: str = "",
    error: str = "",
    response_hash: str = "",
    preview: str = "",
    normalization: dict[str, Any] | None = None,
) -> dict[str, Any]:
    try:
        stat = path.stat()
        size = int(stat.st_size)
        modified_ns = int(stat.st_mtime_ns)
    except OSError:
        size = 0
        modified_ns = 0
    record = {
        "validator_version": AI_OUTPUT_VALIDATOR_VERSION,
        "status": clean_cell(status),
        "file": str(path),
        "file_size": size,
        "file_mtime_ns": modified_ns,
        "file_sha256": site_submit_file_sha256(path) if size else "",
        "reason_code": clean_cell(reason_code),
        "error": clean_cell(error),
        "response_hash": clean_cell(response_hash),
        "preview": str(preview or "")[:300],
        "checked_at": now_iso(),
    }
    if isinstance(normalization, dict) and normalization:
        record["normalization"] = {
            "kind": clean_cell(normalization.get("kind")),
            "changed": bool(normalization.get("changed")),
            "raw_sha256": clean_cell(normalization.get("raw_sha256")),
            "normalized_sha256": clean_cell(normalization.get("normalized_sha256")),
        }
    return record


def ai_output_validation_matches(path: Path, record: Any, *, required_status: str = "valid") -> bool:
    if not isinstance(record, dict):
        return False
    if clean_cell(record.get("validator_version")) != AI_OUTPUT_VALIDATOR_VERSION:
        return False
    if required_status and clean_cell(record.get("status")) != required_status:
        return False
    try:
        stat = path.stat()
    except OSError:
        return False
    if int(record.get("file_size") or -1) != int(stat.st_size):
        return False
    if int(record.get("file_mtime_ns") or -1) != int(stat.st_mtime_ns):
        return False
    expected_hash = clean_cell(record.get("file_sha256"))
    return bool(expected_hash and expected_hash == site_submit_file_sha256(path))


def ai_output_rejected_signature_matches(path: Path, record: Any) -> bool:
    """Cheap list-view check; full SHA verification is reserved for processing/submission."""
    if not isinstance(record, dict):
        return False
    if clean_cell(record.get("validator_version")) != AI_OUTPUT_VALIDATOR_VERSION:
        return False
    if clean_cell(record.get("status")) != "rejected":
        return False
    try:
        stat = path.stat()
    except OSError:
        return False
    return (
        int(record.get("file_size") or -1) == int(stat.st_size)
        and int(record.get("file_mtime_ns") or -1) == int(stat.st_mtime_ns)
    )


def validate_ai_prose_text(content: str, *, allowed_source: str = "", context: str = "AI文案") -> None:
    text = str(content or "")
    ensure_ai_output_safe(text, allowed_source=allowed_source, context=context)
    if not text.strip():
        raise ai_output_rejection(text, "empty_output", f"{context}为空")


def validate_ai_file_content(
    book_id: str,
    version: str,
    path: Path,
    *,
    meta: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, Any]]:
    try:
        content = path.read_text(encoding="utf-8-sig")
    except Exception as exc:
        return False, ai_output_file_record(
            path,
            status="rejected",
            reason_code="file_read_error",
            error=f"AI文案无法读取：{exc}",
        )
    source = ""
    try:
        if original_path(book_id).exists():
            source = original_path(book_id).read_text(encoding="utf-8-sig")
    except Exception:
        source = ""
    try:
        validate_ai_prose_text(content, allowed_source=source, context=f"{version}文案")
    except AIOutputRejectedError as exc:
        return False, ai_output_file_record(
            path,
            status="rejected",
            reason_code=exc.reason_code,
            error=str(exc),
            response_hash=exc.response_hash,
            preview=exc.preview,
        )
    return True, ai_output_file_record(path, status="valid")


def ai_version_ready_for_generation(book_id: str, index: int, meta: dict[str, Any]) -> bool:
    version = f"ai{index}"
    path = ai_path(book_id, index)
    if not text_file_has_content(path):
        return False
    # Confirmed historical versions are immutable and deliberately excluded
    # from the new validator/migration path.
    if site_submit_history_has_confirmed(book_id, version, meta=meta):
        return True
    records = ai_output_validation_records(meta)
    record = records.get(version)
    if ai_output_validation_matches(path, record, required_status="valid"):
        return True
    if ai_output_validation_matches(path, record, required_status="rejected"):
        return False
    valid, updated = validate_ai_file_content(book_id, version, path, meta=meta)
    records[version] = updated
    meta["ai_output_validation"] = records
    return valid


def count_ready_ai_versions_for_generation(book_id: str, count: int, meta: dict[str, Any]) -> int:
    return sum(1 for index in range(1, count + 1) if ai_version_ready_for_generation(book_id, index, meta))


def rewrite_retry_request_settings(
    base_settings: dict[str, Any],
    content_attempt: int,
) -> dict[str, Any] | None:
    """Increase response room only after a malformed body was returned.

    The user's saved configuration is not changed.  Attempt one uses it as-is;
    later content-contract attempts get a larger temporary output allowance and
    deterministic temperature so truncated/malformed JSON can recover now.
    """
    if content_attempt <= 1:
        return None
    settings = dict(base_settings)
    configured = max(256, parse_int(settings.get("max_tokens"), DEFAULT_AI_SETTINGS["max_tokens"]))
    multiplier = 2 ** (content_attempt - 1)
    requested = max(configured * multiplier, configured + (content_attempt - 1) * 1024)
    settings["max_tokens"] = min(max(configured, AI_REWRITE_ADAPTIVE_MAX_TOKENS), requested)
    return settings


def generate_ai_for_task(book_id: str, count: int = 1, *, missing_only: bool = False) -> dict[str, Any]:
    meta = read_meta(book_id)
    if not meta:
        raise ValueError("任务不存在")
    require_task_schedule_due(meta)
    cfg = app_config()
    if meta_needs_classify(meta):
        meta["pipeline_status"] = "waiting_classify"
        if not task_ai_generation_complete(book_id, meta):
            meta["ai_status"] = "waiting_classify"
        if clean_cell(meta.get("classify_status")) != "waiting_ai_config" and not task_retry_schedule(meta).get("classify"):
            schedule_task_retry(meta, "classify", meta.get("classify_error") or "分类尚未完成")
        meta["updated_at"] = now_iso()
        write_meta(book_id, meta)
        append_log(book_id, "ai_deferred_waiting_classify", {"classify_status": meta.get("classify_status", "")})
        return meta
    if sensitive_ai_stage_pending(book_id, meta):
        meta["pipeline_status"] = "waiting_sensitive_ai"
        meta["ai_status"] = "waiting_sensitive_ai"
        meta["updated_at"] = now_iso()
        write_meta(book_id, meta)
        append_log(book_id, "ai_deferred_waiting_sensitive", {})
        return meta
    if task_original_too_short(book_id, meta, cfg):
        min_chars = short_original_min_chars(cfg)
        chars = parse_int(meta.get("original_chars"), 0)
        return mark_original_too_short(book_id, meta, chars, min_chars)
    ensure_ai_slots(book_id, count)
    original_file = original_path(book_id)
    if meta.get("original_status") != "done" or not original_file.exists():
        meta["pipeline_status"] = "waiting_original"
        meta["ai_status"] = "waiting_original"
        meta["updated_at"] = now_iso()
        write_meta(book_id, meta)
        append_log(book_id, "ai_waiting_original", {})
        return meta

    rewrite = dict(cfg.get("rewrite") or {})
    rewrite_model = ai_model_label("rewrite", cfg)
    if not ai_ready(cfg, "rewrite"):
        meta["pipeline_status"] = "waiting_config"
        meta["ai_status"] = "waiting_ai_config"
        meta["rewrite_model"] = rewrite_model
        meta["updated_at"] = now_iso()
        write_meta(book_id, meta)
        append_log(book_id, "ai_waiting_config", {"count": count})
        return meta

    original = original_file.read_text(encoding="utf-8")
    process_line_count = int(rewrite.get("process_line_count") or 5)
    anchor_line_count = int(rewrite.get("anchor_line_count") or 5)
    original_lines = [line for line in original.replace("\r\n", "\n").replace("\r", "\n").split("\n") if line.strip()]
    target_lines = "\n".join(original_lines[:process_line_count])
    anchor_lines = "\n".join(original_lines[process_line_count : process_line_count + anchor_line_count])
    rewrite_request_settings = resolve_ai_settings("rewrite", cfg)
    rewrite_temperature = float(rewrite.get("temperature") or rewrite_request_settings.get("temperature") or 0.45)
    existing_ready: dict[int, bool] = {}
    target_indices: list[int] = []
    for index in range(1, count + 1):
        # Submission history prevents a duplicate website upload, but it does
        # not provide a local AI output for a newly created task instance.
        existing_ready[index] = ai_version_ready_for_generation(book_id, index, meta)
        if not missing_only or not existing_ready[index]:
            target_indices.append(index)
    if not target_indices:
        ready_count = count_ready_ai_versions_for_generation(book_id, count, meta)
        meta["ai_status"] = "done" if ready_count >= count else ("partial" if ready_count else "waiting_generate")
        meta["ai_generated_count"] = ready_count
        meta["ai_generated_this_run"] = 0
        meta["rewrite_model"] = rewrite_model
        meta["pipeline_status"] = "ready" if ready_count >= count else "waiting_generate"
        if ready_count >= count:
            clear_task_retry(meta, "rewrite")
        meta["updated_at"] = now_iso()
        write_meta(book_id, meta)
        append_log(book_id, "ai_generate_skipped", {"reason": "all_versions_exist", "count": count, "ready_count": ready_count})
        return meta

    generated = 0
    errors: list[str] = []
    service_errors: list[str] = []
    rejected_errors: list[dict[str, Any]] = []
    selected_records: list[dict[str, Any]] = []
    validation_updates: dict[str, dict[str, Any]] = {}
    layout_updates: dict[str, dict[str, Any]] = {}

    def generate_one(index: int) -> dict[str, Any]:
        strategy = method_for_ai_index(rewrite, index)
        base_messages, selected = build_rewrite_messages(
            meta,
            original,
            target_lines,
            anchor_lines,
            process_line_count,
            index,
            strategy,
        )
        response_mode = clean_cell(selected.get("response_mode"))
        messages = base_messages
        seen_rejections: dict[str, int] = {}
        changed_text = ""
        parsed_mode = ""
        normalization_info: dict[str, Any] = {}
        last_rejection: AIOutputRejectedError | None = None
        for content_attempt in range(1, 4):
            attempt_settings = rewrite_retry_request_settings(rewrite_request_settings, content_attempt)
            attempt_temperature = rewrite_temperature if content_attempt <= 1 else min(rewrite_temperature, 0.1)
            if attempt_settings is None:
                content = chat_completion(
                    messages,
                    purpose="rewrite",
                    temperature=attempt_temperature,
                )
            else:
                content = chat_completion(
                    messages,
                    purpose="rewrite",
                    temperature=attempt_temperature,
                    override_settings=attempt_settings,
                )
            try:
                changed_text, parsed_mode, normalization_info = extract_ai_changed_text(
                    content,
                    expected_id=book_id,
                    process_line_count=process_line_count,
                    response_mode=response_mode,
                    allowed_source_text=original,
                    target_source_text=target_lines,
                    include_normalization=True,
                )
                last_rejection = None
                break
            except AIOutputRejectedError as exc:
                exc.attempt_count = content_attempt
                last_rejection = exc
                if exc.response_hash:
                    seen_rejections[exc.response_hash] = seen_rejections.get(exc.response_hash, 0) + 1
                append_log(
                    book_id,
                    "ai_output_rejected",
                    {
                        "version": f"ai{index}",
                        "index": index,
                        "model": rewrite_model,
                        "reason_code": exc.reason_code,
                        "response_hash": exc.response_hash,
                        "preview": exc.preview,
                        "attempt": content_attempt,
                        "response_chars": len(str(content or "")),
                        "max_tokens": int((attempt_settings or rewrite_request_settings).get("max_tokens") or 0),
                    },
                )
                if content_attempt >= 3:
                    break
                messages = build_rewrite_retry_messages(
                    base_messages,
                    reason_code=exc.reason_code,
                    meta=meta,
                    target_lines=target_lines,
                    anchor_lines=anchor_lines,
                    process_line_count=process_line_count,
                )
        if last_rejection is not None:
            raise last_rejection
        layout_source: list[str] = []
        text, patch_info = merge_changed_block_with_original(
            original_lines, changed_text, process_line_count, cfg=cfg, layout_source_sink=layout_source,
        )
        validate_ai_prose_text(text, allowed_source=original, context=f"ai{index}合并文案")
        path = ai_path(book_id, index)
        layout_record = store_layout_source(book_id, f"ai{index}", layout_source[0], text)
        write_layout_text_atomic(path, text)
        selected["ai_index"] = index
        selected["response_mode"] = parsed_mode
        selected["response_normalization"] = normalization_info
        selected["patch"] = patch_info
        return {
            "index": index,
            "chars": len(text),
            "selected": selected,
            "validation": ai_output_file_record(path, status="valid", normalization=normalization_info),
            "layout_record": layout_record,
        }

    max_workers = min(len(target_indices), ai_max_concurrency("rewrite", cfg))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {}
        for index in target_indices:
            worker_context = contextvars.copy_context()
            future_map[pool.submit(worker_context.run, generate_one, index)] = index
        for future in as_completed(future_map):
            index = future_map[future]
            try:
                result = future.result()
                generated += 1
                selected = dict(result.get("selected") or {})
                selected_records.append(selected)
                validation_updates[f"ai{index}"] = dict(result.get("validation") or {})
                layout_updates[f"ai{index}"] = dict(result.get("layout_record") or {})
                append_log(book_id, "ai_generated", {"index": index, "chars": result.get("chars", 0), "model": rewrite_model, "knowledge": selected})
            except Exception as exc:
                error_text = str(exc)
                errors.append(f"ai{index}: {error_text}")
                if isinstance(exc, AIServiceUnavailableError) or is_ai_service_unavailable_error(exc):
                    service_errors.append(error_text)
                if isinstance(exc, AIOutputRejectedError):
                    rejected_errors.append(
                        {
                            "version": f"ai{index}",
                            "reason_code": exc.reason_code,
                            "response_hash": exc.response_hash,
                            "preview": exc.preview,
                            "attempts": exc.attempt_count,
                            "error": error_text,
                        }
                    )
                append_log(
                    book_id,
                    "ai_generate_failed",
                    {
                        "index": index,
                        "error": error_text,
                        "model": rewrite_model,
                        "reason_code": getattr(exc, "reason_code", ""),
                        "response_hash": getattr(exc, "response_hash", ""),
                    },
                )

    selected_records.sort(key=lambda item: int(item.get("ai_index") or 0))
    if layout_updates:
        layout_records = dict(meta.get("smart_layout_records") or {})
        layout_records.update(layout_updates)
        meta["smart_layout_records"] = layout_records
    validation_records = ai_output_validation_records(meta)
    validation_records.update(validation_updates)
    retry_records = ai_output_retry_records(meta)
    for version in validation_updates:
        retry_records.pop(version, None)
    for rejected in rejected_errors:
        version = clean_cell(rejected.get("version"))
        match = re.fullmatch(r"ai(\d+)", version)
        index = int(match.group(1)) if match else 0
        path = ai_path(book_id, index) if index else AI_DIR / version / f"{book_id}.txt"
        # A failed regeneration attempt cannot invalidate a previously valid
        # local file; only missing/already-invalid slots are marked rejected.
        if not existing_ready.get(index, False):
            validation_records[version] = ai_output_file_record(
                path,
                status="rejected",
                reason_code=clean_cell(rejected.get("reason_code")),
                error=clean_cell(rejected.get("error")),
                response_hash=clean_cell(rejected.get("response_hash")),
                preview=str(rejected.get("preview") or ""),
            )
        retry_records[version] = {
            "status": "waiting_retry",
            "reason_code": clean_cell(rejected.get("reason_code")),
            "error": clean_cell(rejected.get("error")),
            "response_hash": clean_cell(rejected.get("response_hash")),
            "preview": str(rejected.get("preview") or "")[:300],
            "attempts": int(rejected.get("attempts") or 1),
            "updated_at": now_iso(),
        }
    meta["ai_output_validation"] = validation_records
    if retry_records:
        meta["ai_output_retry"] = retry_records
    else:
        meta.pop("ai_output_retry", None)
    ready_count = count_ready_ai_versions_for_generation(book_id, count, meta)
    if ready_count >= count:
        meta["ai_status"] = "done"
        meta["pipeline_status"] = "ready"
        clear_task_retry(meta, "rewrite")
    elif ready_count:
        meta["ai_status"] = "partial"
        meta["pipeline_status"] = "waiting_generate"
    elif service_errors or rejected_errors:
        meta["ai_status"] = "waiting_ai_service"
        meta["pipeline_status"] = "waiting_generate"
    else:
        meta["ai_status"] = "failed"
        meta["pipeline_status"] = "waiting_generate"
    meta["ai_generated_count"] = ready_count
    meta["ai_generated_this_run"] = generated
    meta["ai_error"] = " | ".join(errors[:3])
    if ready_count < count and errors:
        retry_state = schedule_task_retry(meta, "rewrite", meta["ai_error"] or "AI生成尚未完成")
        for rejected in rejected_errors:
            version = clean_cell(rejected.get("version"))
            if version in retry_records:
                retry_records[version]["retry_count"] = int(retry_state.get("attempt") or 0)
                retry_records[version]["next_retry_at"] = clean_cell(retry_state.get("next_retry_at"))
        if retry_records:
            meta["ai_output_retry"] = retry_records
        if rejected_errors:
            first_rejected = rejected_errors[0]
            retry_message = (
                "已立即重新排队"
                if retry_state.get("immediate") is True
                else f"下次 {clean_cell(retry_state.get('next_retry_at'))}"
            )
            meta["ai_error"] = (
                "AI 返回异常，自动重试："
                f"{clean_cell(first_rejected.get('reason_code')) or 'ai_output_rejected'}；"
                f"即时尝试 {int(first_rejected.get('attempts') or 1)} 次；"
                f"后台重试 {int(retry_state.get('attempt') or 0)} 次；"
                f"{retry_message}"
            )
    meta["rewrite_model"] = rewrite_model
    if selected_records:
        history = [dict(item) for item in normalize_items(meta.get("rewrite_knowledge_history")) if isinstance(item, dict)]
        by_index = {int(item.get("ai_index") or 0): item for item in history}
        for item in selected_records:
            by_index[int(item.get("ai_index") or 0)] = item
        merged_history = [by_index[index] for index in sorted(by_index) if index > 0]
        meta["rewrite_knowledge"] = selected_records[-1]
        meta["rewrite_knowledge_history"] = merged_history
    meta["updated_at"] = now_iso()
    write_meta(book_id, meta)
    return meta


def task_source_display(meta: dict[str, Any]) -> str:
    source = clean_cell(meta.get("queue_source")) or clean_cell(meta.get("parse_mode")) or clean_cell(meta.get("push_source"))
    if source == "workbench_push":
        return "最终版推送"
    if source == BOOKID_FETCH_SOURCE or clean_cell(meta.get("parse_mode")) == BOOKID_PARSE_MODE:
        return "书城ID接口"
    if source == "scheduled_auto":
        return "定时自动"
    if source == "scheduled_manual":
        return "定时待手动"
    return source


def _list_tasks_full_scan(scope: str = "default", date: str | None = None, query: str = "") -> list[dict[str, Any]]:
    ctx = current_access_context()
    query = clean_cell(query)
    cache_key = (
        clean_cell(ctx.get("owner_type")) or OWNER_LOCAL,
        clean_cell(ctx.get("owner_id")) or LOCAL_ADMIN_ID,
        "date" if clean_cell(scope) == "date" else "default",
        task_list_date_filter(date),
        query,
    )
    now_ts = time.monotonic()
    with TASK_LIST_CACHE_LOCK:
        cached = TASK_LIST_CACHE.get(cache_key)
        if cached and now_ts - cached[0] < TASK_LIST_CACHE_TTL_SECONDS:
            return copy.deepcopy(cached[1])
    tasks = []
    cfg = app_config()
    list_scope = "date" if clean_cell(scope) == "date" else "default"
    target_date = task_list_date_filter(date)
    workflow = dict(cfg.get("workflow") or {})
    rewrite_cfg = dict(cfg.get("rewrite") or {})
    default_ai_count = parse_int(rewrite_cfg.get("default_ai_count"), 1)
    max_ai_count = max(1, parse_int(rewrite_cfg.get("max_ai_count"), 5))
    ai_folders = [folder for folder in sorted(AI_DIR.glob("ai*")) if folder.is_dir()]
    ai_file_index: dict[str, dict[str, Path]] = {}
    for folder in ai_folders:
        for candidate in folder.glob("*.txt"):
            if candidate.is_file():
                ai_file_index.setdefault(candidate.stem, {})[folder.name] = candidate
    submit_cfg_cache: dict[str, dict[str, Any]] = {}
    for path in META_DIR.glob("*.json"):
        meta = read_json(path, {})
        if not isinstance(meta, dict):
            continue
        if not task_visible_to_current(meta):
            continue
        book_id = safe_book_id(meta.get("book_id") or path.stem)
        if not book_id:
            continue
        if list_scope == "date" and task_push_date(meta) != target_date:
            continue
        display_book_id = source_book_id_from_task_id(meta.get("source_book_id") or meta.get("display_book_id") or book_id)
        if query and query not in {book_id, display_book_id} and query not in book_id and query not in display_book_id:
            continue
        owner_type, owner_id = task_owner_from_meta(meta)
        owner_key = site_submit_owner_key(owner_type, owner_id)
        if owner_key not in submit_cfg_cache:
            submit_cfg_cache[owner_key] = site_submit_config_for_task(book_id, meta)
        task_submit_cfg = submit_cfg_cache[owner_key]
        submit_targets = task_submission_target_versions(book_id, meta, cfg=task_submit_cfg)
        raw_file = original_raw_path(book_id)
        original_file = original_path(book_id)
        try:
            original_ready = original_file.exists() and original_file.is_file() and original_file.stat().st_size > 0
        except OSError:
            original_ready = False
        raw_chars = int(meta.get("original_raw_chars") or 0)
        if raw_file.exists() and raw_chars <= 0:
            try:
                raw_chars = raw_file.stat().st_size
            except OSError:
                raw_chars = 0
        raw_status = meta.get("original_raw_status") or ("done" if raw_file.exists() else "")
        ai_expected_count = max(1, min(parse_int(meta.get("ai_count"), default_ai_count), max_ai_count))
        ai_files = []
        generated_ai_versions: set[str] = set()
        validation_records = ai_output_validation_records(meta)
        for folder in ai_folders:
            candidate = ai_file_index.get(book_id, {}).get(folder.name)
            if candidate and candidate.exists():
                try:
                    size = candidate.stat().st_size
                except OSError:
                    size = 0
                ai_files.append({"name": folder.name, "exists": True, "chars": size})
                if (
                    size > 0
                    and folder.name.startswith("ai")
                    and not ai_output_rejected_signature_matches(candidate, validation_records.get(folder.name))
                ):
                    generated_ai_versions.add(folder.name)
        original_too_short = task_original_too_short(book_id, meta, cfg)
        ai_ready_count = len(generated_ai_versions)
        if original_too_short:
            missing_ai_versions = []
            expected_submit_versions = []
            ready_submit_versions = []
        else:
            missing_ai_versions = [f"ai{index}" for index in range(1, ai_expected_count + 1) if f"ai{index}" not in generated_ai_versions]
            expected_submit_versions = list(submit_targets) if original_ready or clean_cell(meta.get("original_status")) == "done" else []
            existing_submit_versions = set(task_existing_submit_versions(book_id, meta))
            ready_submit_versions = [version for version in submit_targets if version in existing_submit_versions]
        submit_summary = web_submit_summary(
            book_id,
            meta,
            expected_submit_versions,
            ready_submit_versions,
        )
        needs_queue = False
        terminal_failure = False
        scheduled_at = parse_task_datetime(meta.get("scheduled_execute_at") or meta.get("scheduled_run_at"))
        scheduled_future = task_schedule_not_due(meta)
        fetch_retry_waiting = task_fetch_retry_waiting(meta)
        if scheduled_future:
            queue_status = "scheduled_waiting"
        elif fetch_retry_waiting:
            queue_status = "fetch_retry_waiting"
        elif not original_too_short and not task_queue_processing_recent(meta, cfg):
            if workflow.get("auto_classify_missing", True) and meta_needs_classify(meta):
                needs_queue = True
            elif workflow.get("auto_fetch_original", True) and (meta.get("original_status") != "done" or not original_ready):
                needs_queue = True
            elif workflow.get("auto_rewrite_after_fetch", True) and meta.get("original_status") == "done" and missing_ai_versions:
                needs_queue = True
            elif workflow.get("auto_submit_after_rewrite", True) and submit_summary.get("site_submit_pending_versions"):
                needs_queue = True
        if scheduled_future:
            queue_status = "scheduled_waiting"
        elif fetch_retry_waiting:
            queue_status = "fetch_retry_waiting"
        elif needs_queue:
            queue_status = "pending"
        elif original_too_short:
            queue_status = "done"
        else:
            terminal_failure = task_has_terminal_failure(
                book_id, meta, submit_summary, original_too_short=original_too_short
            )
            if terminal_failure:
                queue_status = "failed"
            else:
                queue_status = clean_cell(meta.get("queue_status"))
        if original_too_short:
            terminal_failure = False
        recent_user_completed = task_recent_user_completed(
            meta, submit_summary, original_too_short=original_too_short
        )
        if not task_list_include(
            meta,
            list_scope,
            target_date,
            original_too_short=original_too_short,
            needs_queue=needs_queue,
            terminal_failure=terminal_failure,
            queue_status=queue_status,
            recent_user_completed=recent_user_completed,
        ):
            continue
        pushed_at = task_push_time(meta)
        if original_too_short:
            submit_summary["site_submit_status"] = "skipped_short_original"
            submit_summary["site_submit_pending_versions"] = []
            submit_summary["site_submit_missing_versions"] = []
            submit_summary["site_submit_waiting_generate_versions"] = []
        tasks.append(
            {
                "id": book_id,
                "book_id": book_id,
                "display_book_id": display_book_id,
                "source_book_id": display_book_id,
                "owner_type": owner_type,
                "book_name": task_real_book_name(meta) or meta.get("book_name", ""),
                "platform_name": meta.get("platform_name", ""),
                "platform_id": meta.get("platform_id", ""),
                "style": meta.get("style", ""),
                "gender": meta.get("gender", ""),
                "status": "skipped_short_original" if original_too_short else meta.get("status", ""),
                "parse_mode": meta.get("parse_mode", ""),
                "queue_source": meta.get("queue_source", ""),
                "source_display": task_source_display(meta),
                "category": meta.get("category", "") or meta.get("bookinfo_category", ""),
                "abstract": meta.get("abstract", "") or meta.get("book_abstract", ""),
                "classify_status": meta.get("classify_status", ""),
                "classifier_model": meta.get("classifier_model", ""),
                "original_raw_status": raw_status,
                "original_raw_chars": raw_chars,
                "original_status": "too_short" if original_too_short else meta.get("original_status", ""),
                "original_too_short": original_too_short,
                "original_chars": meta.get("original_chars", 0),
                "original_min_chars": max(parse_int(meta.get("original_min_chars"), 0), short_original_min_chars()),
                "sensitive_status": meta.get("sensitive_status", ""),
                "sensitive_hit_count": meta.get("sensitive_hit_count", 0),
                "sensitive_fixed_count": meta.get("sensitive_fixed_count", 0),
                "sensitive_failed_count": meta.get("sensitive_failed_count", 0),
                "ai_count": meta.get("ai_count", len(ai_files)),
                "ai_expected_count": ai_expected_count,
                "ai_ready_count": ai_ready_count,
                "ai_missing_versions": missing_ai_versions,
                "ai_status": "skipped_short_original" if original_too_short else meta.get("ai_status", ""),
                "ai_files": ai_files,
                "queue_status": queue_status or meta.get("status", ""),
                "stored_queue_status": meta.get("queue_status", ""),
                "queue_started_at": meta.get("queue_started_at", ""),
                "first_processing_started_at": meta.get("first_processing_started_at", ""),
                "queue_error": meta.get("queue_error", ""),
                "original_fetch_next_retry_at": task_fetch_retry_display_at(meta),
                "original_fetch_retry_count": meta.get("original_fetch_retry_count", 0),
                "original_fetch_last_error": meta.get("original_fetch_last_error", ""),
                "scheduled_execute_at": meta.get("scheduled_execute_at", ""),
                "pushed_at": pushed_at,
                **submit_summary,
                "updated_at": meta.get("updated_at", ""),
                "error": meta.get("error", "") or meta.get("classify_error", "") or meta.get("ai_error", ""),
            }
        )
    tasks.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
    with TASK_LIST_CACHE_LOCK:
        TASK_LIST_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(tasks))
        # Keep memory bounded when many users/view dates have been used.
        if len(TASK_LIST_CACHE) > 64:
            oldest = sorted(TASK_LIST_CACHE.items(), key=lambda item: item[1][0])[:16]
            for key, _value in oldest:
                TASK_LIST_CACHE.pop(key, None)
    return tasks


def task_list_file_signature(path: Path) -> tuple[str, int, int, int]:
    try:
        stat = path.stat()
        return str(path), 1, int(stat.st_mtime_ns), int(stat.st_size)
    except OSError:
        return str(path), 0, 0, 0


def task_list_value_digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def task_list_static_snapshot(
    book_id: str,
    meta: dict[str, Any],
    cfg: dict[str, Any],
    cfg_digest: str,
    task_submit_cfg: dict[str, Any],
    submit_cfg_digest: str,
    ai_folders: list[Path],
    default_ai_count: int,
    max_ai_count: int,
) -> dict[str, Any]:
    base_signature: tuple[Any, ...] = (
        task_list_value_digest(meta),
        cfg_digest,
        submit_cfg_digest,
    )
    now_ts = time.monotonic()
    with TASK_LIST_ROW_CACHE_LOCK:
        cached = TASK_LIST_ROW_CACHE.get(book_id)
        if (
            cached
            and cached[0][: len(base_signature)] == base_signature
            and now_ts - cached[1] < TASK_LIST_FILE_SIGNATURE_TTL_SECONDS
        ):
            return cached[2]

    raw_file = original_raw_path(book_id)
    original_file = original_path(book_id)
    raw_signature = task_list_file_signature(raw_file)
    original_signature = task_list_file_signature(original_file)
    indexed_ai = {
        folder.name: task_list_file_signature(folder / f"{book_id}.txt")
        for folder in ai_folders
    }
    ai_signatures = tuple(
        (
            folder.name,
            indexed_ai.get(folder.name, (str(folder / f"{book_id}.txt"), 0, 0, 0)),
        )
        for folder in ai_folders
    )
    submit_result = web_submit_result_path(book_id, meta)
    legacy_submit_result = web_submit_legacy_result_path(book_id)
    submit_result_signatures = (
        task_list_file_signature(submit_result),
        task_list_file_signature(legacy_submit_result) if legacy_submit_result != submit_result else (),
    )
    signature: tuple[Any, ...] = base_signature + (
        raw_signature,
        original_signature,
        ai_signatures,
        submit_result_signatures,
    )
    with TASK_LIST_ROW_CACHE_LOCK:
        cached = TASK_LIST_ROW_CACHE.get(book_id)
        if cached and cached[0] == signature:
            TASK_LIST_ROW_CACHE[book_id] = (signature, now_ts, cached[2])
            return cached[2]

    submit_targets = task_submission_target_versions(book_id, meta, cfg=task_submit_cfg)
    original_ready = bool(original_signature[1] and original_signature[3] > 0)
    raw_exists = bool(raw_signature[1])
    raw_chars = int(meta.get("original_raw_chars") or 0)
    if raw_exists and raw_chars <= 0:
        raw_chars = int(raw_signature[3])
    raw_status = meta.get("original_raw_status") or ("done" if raw_exists else "")
    ai_expected_count = max(1, min(parse_int(meta.get("ai_count"), default_ai_count), max_ai_count))
    ai_files: list[dict[str, Any]] = []
    generated_ai_versions: set[str] = set()
    validation_records = ai_output_validation_records(meta)
    for folder in ai_folders:
        candidate_signature = indexed_ai.get(folder.name)
        if not candidate_signature or not candidate_signature[1]:
            continue
        size = int(candidate_signature[3])
        ai_files.append({"name": folder.name, "exists": True, "chars": size})
        if (
            size > 0
            and folder.name.startswith("ai")
            and not ai_output_rejected_signature_matches(folder / f"{book_id}.txt", validation_records.get(folder.name))
        ):
            generated_ai_versions.add(folder.name)
    original_too_short = task_original_too_short(book_id, meta, cfg)
    ai_ready_count = len(generated_ai_versions)
    if original_too_short:
        missing_ai_versions: list[str] = []
        expected_submit_versions: list[str] = []
        ready_submit_versions: list[str] = []
    else:
        missing_ai_versions = [
            f"ai{index}"
            for index in range(1, ai_expected_count + 1)
            if f"ai{index}" not in generated_ai_versions
        ]
        expected_submit_versions = (
            list(submit_targets)
            if original_ready or clean_cell(meta.get("original_status")) == "done"
            else []
        )
        existing_submit_versions = set(task_existing_submit_versions(book_id, meta))
        ready_submit_versions = [version for version in submit_targets if version in existing_submit_versions]
    submit_summary = web_submit_summary(
        book_id,
        meta,
        expected_submit_versions,
        ready_submit_versions,
        cfg=task_submit_cfg,
    )
    display_book_id = source_book_id_from_task_id(
        meta.get("source_book_id") or meta.get("display_book_id") or book_id
    )
    owner_type, _owner_id = task_owner_from_meta(meta)
    snapshot = {
        "original_ready": original_ready,
        "original_too_short": original_too_short,
        "missing_ai_versions": missing_ai_versions,
        "submit_summary": submit_summary,
        "row_base": {
            "id": book_id,
            "book_id": book_id,
            "display_book_id": display_book_id,
            "source_book_id": display_book_id,
            "owner_type": owner_type,
            "book_name": task_real_book_name(meta) or meta.get("book_name", ""),
            "platform_name": meta.get("platform_name", ""),
            "platform_id": meta.get("platform_id", ""),
            "style": meta.get("style", ""),
            "gender": meta.get("gender", ""),
            "status": "skipped_short_original" if original_too_short else meta.get("status", ""),
            "parse_mode": meta.get("parse_mode", ""),
            "queue_source": meta.get("queue_source", ""),
            "source_display": task_source_display(meta),
            "category": meta.get("category", "") or meta.get("bookinfo_category", ""),
            "abstract": meta.get("abstract", "") or meta.get("book_abstract", ""),
            "classify_status": meta.get("classify_status", ""),
            "classifier_model": meta.get("classifier_model", ""),
            "original_raw_status": raw_status,
            "original_raw_chars": raw_chars,
            "original_status": "too_short" if original_too_short else meta.get("original_status", ""),
            "original_too_short": original_too_short,
            "original_chars": meta.get("original_chars", 0),
            "original_min_chars": max(parse_int(meta.get("original_min_chars"), 0), short_original_min_chars()),
            "sensitive_status": meta.get("sensitive_status", ""),
            "sensitive_hit_count": meta.get("sensitive_hit_count", 0),
            "sensitive_fixed_count": meta.get("sensitive_fixed_count", 0),
            "sensitive_failed_count": meta.get("sensitive_failed_count", 0),
            "ai_count": meta.get("ai_count", len(ai_files)),
            "ai_expected_count": ai_expected_count,
            "ai_ready_count": ai_ready_count,
            "ai_missing_versions": missing_ai_versions,
            "ai_status": "skipped_short_original" if original_too_short else meta.get("ai_status", ""),
            "ai_files": ai_files,
            "stored_queue_status": meta.get("queue_status", ""),
            "queue_started_at": meta.get("queue_started_at", ""),
            "first_processing_started_at": meta.get("first_processing_started_at", ""),
            "queue_error": meta.get("queue_error", ""),
                "original_fetch_next_retry_at": task_fetch_retry_display_at(meta),
            "original_fetch_retry_count": meta.get("original_fetch_retry_count", 0),
            "original_fetch_last_error": meta.get("original_fetch_last_error", ""),
            "scheduled_execute_at": meta.get("scheduled_execute_at", ""),
            "pushed_at": task_push_time(meta),
            "updated_at": meta.get("updated_at", ""),
            "error": meta.get("error", "") or meta.get("classify_error", "") or meta.get("ai_error", ""),
        },
    }
    with TASK_LIST_ROW_CACHE_LOCK:
        TASK_LIST_ROW_CACHE[book_id] = (signature, now_ts, snapshot)
        if len(TASK_LIST_ROW_CACHE) > TASK_LIST_ROW_CACHE_MAX_ITEMS:
            for stale_id in list(TASK_LIST_ROW_CACHE)[: len(TASK_LIST_ROW_CACHE) // 4]:
                if stale_id != book_id:
                    TASK_LIST_ROW_CACHE.pop(stale_id, None)
    return snapshot


def build_task_list(
    scope: str,
    target_date: str,
    query: str,
    candidate_metas: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    cfg = app_config()
    cutoff = retention_cutoff()
    cfg_digest = task_list_value_digest(cfg)
    workflow = dict(cfg.get("workflow") or {})
    rewrite_cfg = dict(cfg.get("rewrite") or {})
    default_ai_count = parse_int(rewrite_cfg.get("default_ai_count"), 1)
    max_ai_count = max(1, parse_int(rewrite_cfg.get("max_ai_count"), 5))
    ai_folders = [folder for folder in sorted(AI_DIR.glob("ai*")) if folder.is_dir()]
    submit_cfg_cache: dict[str, tuple[dict[str, Any], str]] = {}
    if candidate_metas is None:
        candidates = ((book_id, meta) for book_id, meta, _mtime in visible_task_meta_index_records())
    else:
        candidates = ((book_id, meta) for book_id, meta in candidate_metas.items())
    for candidate_id, meta in candidates:
        if not isinstance(meta, dict) or not task_visible_to_current(meta):
            continue
        created = task_retention_anchor(meta)
        if (
            clean_cell(scope) != "date"
            and cutoff
            and created
            and created < cutoff
            and clean_cell(meta.get("queue_status")) == "done"
            and not clean_cell(meta.get("queue_lease_id"))
        ):
            # The administrator has scheduled these completed tasks for
            # archival. Avoid expensive per-file inspection while the bounded
            # cleanup catches up; active and unfinished tasks remain visible.
            continue
        book_id = safe_book_id(meta.get("book_id") or candidate_id)
        if not book_id:
            continue
        if scope == "date" and task_push_date(meta) != target_date:
            continue
        display_book_id = source_book_id_from_task_id(
            meta.get("source_book_id") or meta.get("display_book_id") or book_id
        )
        if query and query not in {book_id, display_book_id} and query not in book_id and query not in display_book_id:
            continue
        owner_type, owner_id = task_owner_from_meta(meta)
        owner_key = site_submit_owner_key(owner_type, owner_id)
        if owner_key not in submit_cfg_cache:
            submit_cfg = site_submit_config_for_task(book_id, meta)
            submit_cfg_cache[owner_key] = (submit_cfg, task_list_value_digest(submit_cfg))
        task_submit_cfg, submit_cfg_digest = submit_cfg_cache[owner_key]
        snapshot = task_list_static_snapshot(
            book_id,
            meta,
            cfg,
            cfg_digest,
            task_submit_cfg,
            submit_cfg_digest,
            ai_folders,
            default_ai_count,
            max_ai_count,
        )
        original_ready = bool(snapshot.get("original_ready"))
        original_too_short = bool(snapshot.get("original_too_short"))
        missing_ai_versions = list(snapshot.get("missing_ai_versions") or [])
        submit_summary = copy.deepcopy(snapshot.get("submit_summary") or {})
        needs_queue = False
        terminal_failure = False
        scheduled_at = parse_task_datetime(meta.get("scheduled_execute_at") or meta.get("scheduled_run_at"))
        scheduled_future = task_schedule_not_due(meta)
        fetch_retry_waiting = task_fetch_retry_waiting(meta)
        if not scheduled_future and not fetch_retry_waiting and not original_too_short and not task_queue_processing_recent(meta, cfg):
            if workflow.get("auto_classify_missing", True) and meta_needs_classify(meta):
                needs_queue = True
            elif workflow.get("auto_fetch_original", True) and (meta.get("original_status") != "done" or not original_ready):
                needs_queue = True
            elif workflow.get("auto_rewrite_after_fetch", True) and meta.get("original_status") == "done" and missing_ai_versions:
                needs_queue = True
            elif workflow.get("auto_submit_after_rewrite", True) and submit_summary.get("site_submit_pending_versions"):
                needs_queue = True
        if scheduled_future:
            queue_status = "scheduled_waiting"
        elif fetch_retry_waiting:
            queue_status = "fetch_retry_waiting"
        elif needs_queue:
            queue_status = "pending"
        elif original_too_short:
            queue_status = "done"
        else:
            terminal_failure = task_has_terminal_failure(
                book_id, meta, submit_summary, original_too_short=original_too_short
            )
            queue_status = "failed" if terminal_failure else clean_cell(meta.get("queue_status"))
        if original_too_short:
            terminal_failure = False
        recent_user_completed = task_recent_user_completed(
            meta, submit_summary, original_too_short=original_too_short
        )
        if not task_list_include(
            meta,
            scope,
            target_date,
            original_too_short=original_too_short,
            needs_queue=needs_queue,
            terminal_failure=terminal_failure,
            queue_status=queue_status,
            recent_user_completed=recent_user_completed,
        ):
            continue
        if original_too_short:
            submit_summary["site_submit_status"] = "skipped_short_original"
            submit_summary["site_submit_pending_versions"] = []
            submit_summary["site_submit_missing_versions"] = []
            submit_summary["site_submit_waiting_generate_versions"] = []
        row = dict(snapshot.get("row_base") or {})
        row["queue_status"] = queue_status or meta.get("status", "")
        row.update(submit_summary)
        tasks.append(row)
    tasks.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
    return tasks


def list_tasks(scope: str = "default", date: str | None = None, query: str = "") -> list[dict[str, Any]]:
    ctx = current_access_context()
    list_scope = "date" if clean_cell(scope) == "date" else "default"
    target_date = task_list_date_filter(date)
    query = clean_cell(query)
    cache_key = (
        clean_cell(ctx.get("owner_type")) or OWNER_LOCAL,
        clean_cell(ctx.get("owner_id")) or LOCAL_ADMIN_ID,
        list_scope,
        target_date,
        query,
    )
    with TASK_LIST_CACHE_LOCK:
        cached = TASK_LIST_CACHE.get(cache_key)
        dirty = dict(TASK_LIST_CACHE_DIRTY.get(cache_key) or {})
        if cached and not dirty and time.monotonic() - cached[0] < TASK_LIST_CACHE_TTL_SECONDS:
            return copy.deepcopy(cached[1])
        build_lock = TASK_LIST_BUILD_LOCKS.setdefault(cache_key, threading.Lock())
    with build_lock:
        with TASK_LIST_CACHE_LOCK:
            cached = TASK_LIST_CACHE.get(cache_key)
            dirty = dict(TASK_LIST_CACHE_DIRTY.get(cache_key) or {})
            cache_fresh = bool(cached and time.monotonic() - cached[0] < TASK_LIST_CACHE_TTL_SECONDS)
            if cached and not dirty and cache_fresh:
                return copy.deepcopy(cached[1])
            cached_tasks = copy.deepcopy(cached[1]) if cached and cache_fresh else []
        if cached and cache_fresh and dirty:
            candidate_metas: dict[str, dict[str, Any]] = {}
            for book_id in dirty:
                meta = read_meta(book_id)
                if isinstance(meta, dict) and meta:
                    candidate_metas[book_id] = meta
            changed_rows = build_task_list(list_scope, target_date, query, candidate_metas)
            changed_ids = set(dirty)
            tasks = [
                row
                for row in cached_tasks
                if safe_book_id(row.get("id") or row.get("book_id")) not in changed_ids
            ]
            tasks.extend(changed_rows)
            tasks.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
        else:
            with TASK_LIST_COLD_BUILD_LOCK:
                tasks = build_task_list(list_scope, target_date, query)
        with TASK_LIST_CACHE_LOCK:
            TASK_LIST_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(tasks))
            current_dirty = TASK_LIST_CACHE_DIRTY.get(cache_key) or {}
            for book_id, change_seq in dirty.items():
                if current_dirty.get(book_id) == change_seq:
                    current_dirty.pop(book_id, None)
            if current_dirty:
                TASK_LIST_CACHE_DIRTY[cache_key] = current_dirty
            else:
                TASK_LIST_CACHE_DIRTY.pop(cache_key, None)
            if len(TASK_LIST_CACHE) > 64:
                oldest = sorted(TASK_LIST_CACHE.items(), key=lambda item: item[1][0])[:16]
                for key, _value in oldest:
                    TASK_LIST_CACHE.pop(key, None)
                    TASK_LIST_CACHE_DIRTY.pop(key, None)
                    TASK_LIST_BUILD_LOCKS.pop(key, None)
        return tasks


def task_list_records(
    scope: str = "default",
    date: str | None = None,
    query: str = "",
) -> tuple[int, list[tuple[str, dict[str, Any], str, float]]]:
    list_scope = "date" if clean_cell(scope) == "date" else "default"
    target_date = task_list_date_filter(date)
    query = clean_cell(query)
    total = 0
    records: list[tuple[str, dict[str, Any], str, float]] = []
    for indexed_book_id, meta, indexed_mtime in visible_task_meta_index_records():
        total += 1
        book_id = safe_book_id(meta.get("book_id") or indexed_book_id)
        if not book_id:
            continue
        if list_scope == "date" and task_push_date(meta) != target_date:
            continue
        display_id = source_book_id_from_task_id(
            meta.get("source_book_id") or meta.get("display_book_id") or book_id
        )
        if query and query not in {book_id, display_id} and query not in book_id and query not in display_id:
            continue
        updated_at = clean_cell(meta.get("updated_at"))
        records.append((book_id, meta, updated_at, indexed_mtime))
    records.sort(key=lambda item: (item[2], item[3]), reverse=True)
    return total, records


def task_list_item_from_meta(
    book_id: str,
    _meta: dict[str, Any] | None = None,
    *,
    scope: str = "default",
    date: str | None = None,
    query: str = "",
) -> dict[str, Any]:
    rows = build_task_list(
        "date" if clean_cell(scope) == "date" else "default",
        task_list_date_filter(date),
        clean_cell(query),
        {safe_book_id(book_id): dict(_meta or read_meta(book_id))},
    )
    return next((row for row in rows if clean_cell(row.get("id")) == clean_cell(book_id)), {})


def list_tasks_page(
    page: int = 1,
    page_size: int = 30,
    scope: str = "default",
    date: str | None = None,
    query: str = "",
) -> dict[str, Any]:
    page = max(1, parse_int(page, 1))
    requested_size = parse_int(page_size, 30)
    page_size = requested_size if 1 <= requested_size <= 500 else 30
    total, records = task_list_records(scope, date, query)
    materialized = [
        task_list_item_from_meta(book_id, meta, scope=scope, date=date, query=query)
        for book_id, meta, _updated_at, _mtime in records
    ]
    materialized = [item for item in materialized if item]
    filtered_total = len(materialized)
    total_pages = max(1, (filtered_total + page_size - 1) // page_size)
    page = min(page, total_pages)
    start = (page - 1) * page_size
    tasks = materialized[start : start + page_size]
    return {
        "tasks": tasks,
        "total": total,
        "filtered_total": filtered_total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "scope": "date" if clean_cell(scope) == "date" else "default",
        "date": task_list_date_filter(date),
        "query": clean_cell(query),
    }


def task_detail_ai_text(book_id: str, version: str, path: Path, meta: dict[str, Any]) -> str:
    """Render future AI files only when their current validation receipt matches."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except Exception:
        return "AI返回异常，等待重试"
    records = ai_output_validation_records(meta)
    record = records.get(version) if isinstance(records.get(version), dict) else {}
    created_at = clean_cell(meta.get("created_at") or meta.get("first_pushed_at"))
    try:
        modified_at = dt.datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")
    except OSError:
        modified_at = AI_OUTPUT_DETAIL_GUARD_CUTOFF_AT
    requires_current_receipt = (
        created_at >= AI_OUTPUT_DETAIL_GUARD_CUTOFF_AT
        or modified_at >= AI_OUTPUT_DETAIL_GUARD_CUTOFF_AT
        or clean_cell(record.get("validator_version")) == AI_OUTPUT_VALIDATOR_VERSION
    )
    if not requires_current_receipt:
        # Historical confirmed material is intentionally left untouched.
        return text
    if ai_output_validation_matches(path, record, required_status="valid"):
        return text
    return "AI返回异常，等待重试"


def preview_file_snapshot(path: Path) -> tuple[str, bytes, os.stat_result]:
    """Read one stable file without taking a processing or submission lock."""
    try:
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            if before.st_size > LAYOUT_PREVIEW_MAX_BYTES:
                raise HTTPException(status_code=413, detail="文案超过预览大小上限，请先缩小内容再预览")
            raw = handle.read(LAYOUT_PREVIEW_MAX_BYTES + 1)
            after = os.fstat(handle.fileno())
        current = path.stat()
    except HTTPException:
        raise
    except OSError as exc:
        raise HTTPException(status_code=404, detail="文案不存在或已被删除") from exc
    signature = lambda stat_result: (stat_result.st_size, stat_result.st_mtime_ns, stat_result.st_ino)
    if len(raw) > LAYOUT_PREVIEW_MAX_BYTES:
        raise HTTPException(status_code=413, detail="文案超过预览大小上限，请先缩小内容再预览")
    if signature(before) != signature(after) or signature(after) != signature(current):
        raise HTTPException(status_code=409, detail="文案正在更新，请稍后重新预览")
    try:
        return normalize_newlines(raw.decode("utf-8")), raw, current
    except UnicodeError as exc:
        raise HTTPException(status_code=400, detail="文案无法按 UTF-8 读取，请检查原始文件") from exc


def preview_ai_snapshot_allowed(raw: bytes, file_stat: os.stat_result, version: str, meta: dict[str, Any]) -> bool:
    """Match the existing detail-page guard against the exact file snapshot."""
    record = ai_output_validation_records(meta).get(version, {})
    created_at = clean_cell(meta.get("created_at") or meta.get("first_pushed_at"))
    modified_at = dt.datetime.fromtimestamp(file_stat.st_mtime).isoformat(timespec="seconds")
    requires_receipt = (
        created_at >= AI_OUTPUT_DETAIL_GUARD_CUTOFF_AT
        or modified_at >= AI_OUTPUT_DETAIL_GUARD_CUTOFF_AT
        or clean_cell(record.get("validator_version")) == AI_OUTPUT_VALIDATOR_VERSION
    )
    if not requires_receipt:
        return True
    return bool(
        clean_cell(record.get("validator_version")) == AI_OUTPUT_VALIDATOR_VERSION
        and clean_cell(record.get("status")) == "valid"
        and int(record.get("file_size") or -1) == int(file_stat.st_size)
        and int(record.get("file_mtime_ns") or -1) == int(file_stat.st_mtime_ns)
        and clean_cell(record.get("file_sha256")) == hashlib.sha256(raw).hexdigest()
    )


def task_layout_preview(
    book_id: str,
    requested_version: str = "",
    overrides: dict[str, Any] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Build a read-only comparison for one visible task and one version."""
    event = cancel_event or threading.Event()
    if event.is_set():
        raise smart_layout.LayoutCancelled()
    book_id = safe_book_id(book_id)
    if not book_id:
        raise HTTPException(status_code=404, detail="任务不存在")
    meta = require_task_visible(book_id)
    versions: list[str] = []
    if original_path(book_id).is_file():
        versions.append("original")
    ai_versions = []
    for folder in AI_DIR.glob("ai*"):
        if folder.is_dir() and re.fullmatch(r"ai[1-9][0-9]*", folder.name) and (folder / f"{book_id}.txt").is_file():
            ai_versions.append(folder.name)
    versions.extend(sorted(ai_versions, key=lambda item: int(item[2:])))
    version = clean_cell(requested_version) or (versions[0] if versions else "")
    if not versions:
        raise HTTPException(status_code=404, detail="任务还没有可预览的原文或 AI 文案")
    if not re.fullmatch(r"(?:original|ai[1-9][0-9]*)", version) or version not in versions:
        raise HTTPException(status_code=404, detail="该版本不存在，请重新选择")
    target = original_path(book_id) if version == "original" else ai_path(book_id, int(version[2:]))
    current, raw, snapshot_stat = preview_file_snapshot(target)
    if not current.strip():
        raise HTTPException(status_code=400, detail="该版本内容为空，无法预览")
    if version != "original" and not preview_ai_snapshot_allowed(raw, snapshot_stat, version, meta):
        raise HTTPException(status_code=409, detail="该 AI 文案尚未通过内容检查，暂不能预览")
    source_path = layout_version_path(LAYOUT_SOURCE_DIR, book_id, version)
    try:
        if source_path.is_file() and source_path.stat().st_size > LAYOUT_PREVIEW_MAX_BYTES:
            raise HTTPException(status_code=413, detail="排版前内容超过预览大小上限")
    except OSError as exc:
        raise HTTPException(status_code=409, detail="排版前内容正在更新，请稍后重试") from exc
    source, recorded_source = verified_layout_source(book_id, version, current, meta)
    if event.is_set():
        raise smart_layout.LayoutCancelled()
    # Unlike app_config(), this never creates a missing per-user file.
    config_path = user_app_config_path(current_user_id()) if is_user_context() else CONFIG_APP
    if is_user_context() and not config_path.is_file():
        config_path = CONFIG_APP
    raw_config = read_json(config_path, {}) or {}
    layout = raw_config.get("layout") if isinstance(raw_config, dict) else {}
    layout = layout if isinstance(layout, dict) else {}
    settings = smart_layout.normalize_settings(layout.get("smart"))
    for key in ("columns", "prefix_lines", "font", "enabled", "pair_fill"):
        if key in (overrides or {}) and overrides[key] is not None:
            settings[key] = overrides[key]
    settings = smart_layout.normalize_settings(settings)
    basic = "\n".join(smart_layout.basic_clean_lines(source))
    result = smart_layout.format_document(source, settings, preview_limit=0, cancel_check=event.is_set)
    try:
        current_stat = target.stat()
    except OSError as exc:
        raise HTTPException(status_code=409, detail="文案已变化，请重新预览") from exc
    if (current_stat.st_size, current_stat.st_mtime_ns, current_stat.st_ino) != (snapshot_stat.st_size, snapshot_stat.st_mtime_ns, snapshot_stat.st_ino):
        raise HTTPException(status_code=409, detail="文案已变化，请重新预览")
    require_task_visible(book_id)
    return {
        "book_id": book_id,
        "display_book_id": clean_cell(meta.get("display_book_id") or meta.get("source_book_id")) or source_book_id_from_task_id(book_id),
        "book_name": clean_cell(meta.get("book_name")),
        "version": version,
        "versions": versions,
        "source_recorded": recorded_source,
        "basic": basic,
        "formatted": result["text"],
        "settings": result["settings"],
        "font_css": result["font_css"],
        "font_used": result["font_used"],
        "font_available": result["font_available"],
        "stats": {key: result[key] for key in ("cleaned_lines", "processed_lines", "untouched_lines", "merged", "split", "added_pairs", "unresolved_orphans")},
    }


def task_detail_full_legacy(book_id: str) -> dict[str, Any]:
    book_id = safe_book_id(book_id)
    if not book_id:
        raise HTTPException(status_code=404, detail="ID无效")
    meta = require_task_visible(book_id)
    if not meta:
        raise HTTPException(status_code=404, detail="任务不存在")
    meta, _title_changed = repair_bookid_book_name_meta(book_id, meta, write=True)
    original = original_path(book_id).read_text(encoding="utf-8") if original_path(book_id).exists() else ""
    has_original_raw = original_raw_path(book_id).exists()
    sensitive_hits = read_json(sensitive_hits_path(book_id), {}) if sensitive_hits_path(book_id).exists() else {}
    sensitive_fixed = read_json(sensitive_fixed_path(book_id), {}) if sensitive_fixed_path(book_id).exists() else {}
    ai_texts = []
    for folder in sorted(AI_DIR.glob("ai*")):
        path = folder / f"{book_id}.txt"
        if path.exists():
            ai_texts.append({"name": folder.name, "text": task_detail_ai_text(book_id, folder.name, path, meta)})
    logs = []
    path = log_path(book_id)
    if path.exists():
        lines = path.read_text(encoding="utf-8").splitlines()
        for line in lines[-200:]:
            try:
                logs.append(json.loads(line))
            except Exception:
                logs.append({"raw": line})
    return {"meta": meta, "original": original, "has_original_raw": has_original_raw, "sensitive_hits": sensitive_hits, "sensitive_fixed": sensitive_fixed, "ai_texts": ai_texts, "logs": logs}


def task_detail_summary(book_id: str) -> dict[str, Any]:
    book_id = safe_book_id(book_id)
    if not book_id:
        raise HTTPException(status_code=404, detail="ID鏃犳晥")
    meta = require_task_visible(book_id)
    if not meta:
        raise HTTPException(status_code=404, detail="task_not_found")
    ai_files = []
    for folder in sorted(AI_DIR.glob("ai*")):
        path = folder / f"{book_id}.txt"
        if not path.exists():
            continue
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        ai_files.append({"name": folder.name, "exists": True, "chars": size})
    return {
        "meta": meta,
        "has_original_raw": text_file_has_content(original_raw_path(book_id)),
        "original_exists": text_file_has_content(original_path(book_id)),
        "ai_files": ai_files,
        "layout_restore_versions": task_layout_restore_versions(book_id, meta),
        "site_submit": web_submit_summary(book_id, meta),
        "content_loaded": False,
    }


def task_detail_content(book_id: str) -> dict[str, Any]:
    book_id = safe_book_id(book_id)
    if not book_id:
        raise HTTPException(status_code=404, detail="ID鏃犳晥")
    meta = require_task_visible(book_id)
    if not meta:
        raise HTTPException(status_code=404, detail="task_not_found")
    original_file = original_path(book_id)
    original = original_file.read_text(encoding="utf-8") if original_file.exists() else ""
    sensitive_hits = read_json(sensitive_hits_path(book_id), {}) if sensitive_hits_path(book_id).exists() else {}
    sensitive_fixed = read_json(sensitive_fixed_path(book_id), {}) if sensitive_fixed_path(book_id).exists() else {}
    ai_texts = []
    for folder in sorted(AI_DIR.glob("ai*")):
        path = folder / f"{book_id}.txt"
        if path.exists():
            ai_texts.append({"name": folder.name, "text": task_detail_ai_text(book_id, folder.name, path, meta)})
    logs = []
    path = log_path(book_id)
    if path.exists():
        lines = path.read_text(encoding="utf-8").splitlines()
        for line in lines[-200:]:
            try:
                logs.append(json.loads(line))
            except Exception:
                logs.append({"raw": line})
    return {
        "meta": meta,
        "original": original,
        "sensitive_hits": sensitive_hits,
        "sensitive_fixed": sensitive_fixed,
        "ai_texts": ai_texts,
        "logs": logs,
        "content_loaded": True,
    }


def task_detail(book_id: str) -> dict[str, Any]:
    summary = task_detail_summary(book_id)
    content = task_detail_content(book_id)
    return {**summary, **content}


def task_sensitive_log(book_id: str) -> dict[str, Any]:
    book_id = safe_book_id(book_id)
    if not book_id:
        raise HTTPException(status_code=404, detail="ID无效")
    meta = require_task_visible(book_id)
    if not meta:
        raise HTTPException(status_code=404, detail="任务不存在")
    sensitive_hits = read_json(sensitive_hits_path(book_id), {}) if sensitive_hits_path(book_id).exists() else {}
    sensitive_fixed = read_json(sensitive_fixed_path(book_id), {}) if sensitive_fixed_path(book_id).exists() else {}
    logs = []
    path = log_path(book_id)
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines()[-200:]:
            try:
                item = json.loads(line)
            except Exception:
                item = {"raw": line}
            event_text = str(item.get("event") or item.get("raw") or "").lower()
            if "sensitive" in event_text or "敏感" in event_text or "rules_applied" in event_text or "original_fetched" in event_text:
                logs.append(item)
    return {"meta": meta, "sensitive_hits": sensitive_hits, "sensitive_fixed": sensitive_fixed, "logs": logs}


def status_text(meta: dict[str, Any]) -> str:
    values = [
        meta.get("status", ""),
        meta.get("original_status", ""),
        meta.get("ai_status", ""),
        meta.get("classify_status", ""),
        meta.get("error", ""),
        meta.get("classify_error", ""),
        meta.get("ai_error", ""),
    ]
    return " ".join(clean_cell(item).lower() for item in values if clean_cell(item))


def task_is_failed(meta: dict[str, Any], book_id: str = "") -> bool:
    text = status_text(meta)
    if "failed" in text or "失败" in text:
        return True
    if book_id:
        try:
            summary = web_submit_summary(book_id, meta)
        except Exception:
            summary = {}
        return bool(summary.get("site_submit_failed_versions")) or clean_cell(summary.get("site_submit_status")) == "failed"
    return False


def task_needs_retry(meta: dict[str, Any], book_id: str = "") -> bool:
    text = status_text(meta)
    if any(item in text for item in ("failed", "失败", "waiting", "等待", "partial")):
        return True
    if book_id:
        try:
            summary = web_submit_summary(book_id, meta)
        except Exception:
            summary = {}
        return bool(
            summary.get("site_submit_failed_versions")
            or summary.get("site_submit_pending_versions")
            or summary.get("site_submit_waiting_generate_versions")
        )
    return False


AI_MANUAL_RETRY_READY_MESSAGE = (
    "旧版AI熔断等待已清除；请检查或调整当前账号的AI配置，"
    "然后点击“立即重试选中”重新发起真实请求"
)


def repair_ai_manual_retry_meta(meta: dict[str, Any]) -> bool:
    schedule = task_retry_schedule(meta)
    changed = False
    for stage, state in list(schedule.items()):
        error_text = clean_cell(state.get("error"))
        if not ai_error_requires_manual_retry(error_text):
            continue
        next_state = dict(state)
        next_state["manual_only"] = True
        next_state["next_retry_at"] = ""
        if ai_error_is_circuit_blocked(error_text):
            next_state["attempt"] = 0
            next_state["error"] = AI_MANUAL_RETRY_READY_MESSAGE
        next_state["updated_at"] = now_iso()
        schedule[stage] = next_state
        changed = True
    if not changed:
        return False
    for key in ("ai_error", "classify_error", "error", "queue_error"):
        if ai_error_is_circuit_blocked(meta.get(key)):
            meta[key] = AI_MANUAL_RETRY_READY_MESSAGE
    meta["retry_schedule"] = schedule
    refresh_task_retry_summary(meta)
    refresh_ai_manual_retry_hold(meta)
    meta["queue_status"] = "waiting_ai_service"
    return True


def repair_legacy_ai_manual_retry_states(candidate_ids: list[str] | None = None) -> dict[str, Any]:
    full_scan = candidate_ids is None
    if full_scan:
        state = read_json(AI_MANUAL_RETRY_MIGRATION_STATE, {}) or {}
        if clean_cell(state.get("version")) == AI_MANUAL_RETRY_MIGRATION_VERSION:
            return {"skipped": True, "reason": "already_done", "changed": 0, "ids": []}
    ids = [safe_book_id(item) for item in (candidate_ids if candidate_ids is not None else all_task_ids())]
    ids = list(dict.fromkeys(item for item in ids if item))
    changed_ids: list[str] = []
    for book_id in ids:
        meta = read_meta(book_id)
        if not meta or not repair_ai_manual_retry_meta(meta):
            continue
        meta["updated_at"] = now_iso()
        write_meta(book_id, meta)
        append_log(book_id, "ai_manual_retry_hold_repaired", {"message": AI_MANUAL_RETRY_READY_MESSAGE})
        changed_ids.append(book_id)
    if full_scan:
        write_json(
            AI_MANUAL_RETRY_MIGRATION_STATE,
            {
                "version": AI_MANUAL_RETRY_MIGRATION_VERSION,
                "finished_at": now_iso(),
                "checked": len(ids),
                "changed": len(changed_ids),
            },
        )
    if changed_ids:
        append_system_log("ai_manual_retry_states_repaired", {"count": len(changed_ids), "ids": changed_ids[:100]})
    return {"skipped": False, "checked": len(ids), "changed": len(changed_ids), "ids": changed_ids}


def migrate_ai_service_waiting_states(candidate_ids: list[str] | None = None) -> dict[str, Any]:
    ids = [safe_book_id(item) for item in (candidate_ids if candidate_ids is not None else all_task_ids())]
    ids = list(dict.fromkeys(item for item in ids if item))
    changed_ids: list[str] = []
    for book_id in ids:
        meta = read_meta(book_id)
        if not meta:
            continue
        if task_schedule_not_due(meta):
            continue
        changed = False
        error_text = " ".join(
            clean_cell(meta.get(key))
            for key in ("ai_error", "error", "classify_error")
            if clean_cell(meta.get(key))
        )
        sensitive_fixed = read_json(sensitive_fixed_path(book_id), {}) if sensitive_fixed_path(book_id).exists() else {}
        sensitive_errors = " ".join(
            clean_cell(item.get("error"))
            for item in normalize_items(sensitive_fixed.get("items") if isinstance(sensitive_fixed, dict) else [])
            if isinstance(item, dict) and clean_cell(item.get("error"))
        )
        service_error = error_text or sensitive_errors
        retry_schedule = task_retry_schedule(meta)
        if clean_cell(meta.get("ai_status")) == "failed" and is_ai_service_unavailable_error(error_text):
            meta["ai_status"] = "waiting_ai_service"
            meta["ai_error"] = ai_waiting_error_message(error_text)
            if "rewrite" not in retry_schedule:
                schedule_task_retry(meta, "rewrite", meta["ai_error"])
                retry_schedule = task_retry_schedule(meta)
            changed = True
        if clean_cell(meta.get("classify_status")) == "failed" and is_ai_service_unavailable_error(error_text):
            meta["classify_status"] = "waiting_ai_service"
            meta["classify_error"] = ai_waiting_error_message(error_text)
            if "classify" not in retry_schedule:
                schedule_task_retry(meta, "classify", meta["classify_error"])
                retry_schedule = task_retry_schedule(meta)
            changed = True
        sensitive_waiting = sensitive_ai_stage_pending(book_id, meta) and clean_cell(meta.get("sensitive_status")) in {
            "pending",
            "processing",
            "waiting_ai_service",
            "waiting_sensitive_ai",
        }
        sensitive_service_error = is_ai_service_unavailable_error(service_error)
        if sensitive_waiting and (sensitive_service_error or clean_cell(meta.get("sensitive_status")) == "waiting_ai_service"):
            if isinstance(sensitive_fixed, dict) and is_ai_service_unavailable_error(sensitive_errors):
                save_sensitive_records(
                    book_id,
                    clean_cell(sensitive_fixed.get("mode")) or "ai_fix",
                    read_json(sensitive_hits_path(book_id), {}).get("hits", []) if sensitive_hits_path(book_id).exists() else [],
                    [],
                    "waiting_ai_service",
                    strategy=clean_cell(sensitive_fixed.get("strategy")),
                )
            target_error = ai_waiting_error_message(service_error)
            target_values = {
                "original_status": "waiting_sensitive_ai",
                "status": "waiting_sensitive_ai",
                "sensitive_status": "waiting_ai_service",
                "sensitive_fixed_count": 0,
                "sensitive_failed_count": 0,
                "error": target_error,
            }
            if any(meta.get(key) != value for key, value in target_values.items()):
                meta.update(target_values)
                changed = True
            if "sensitive" not in retry_schedule:
                schedule_task_retry(
                    meta,
                    "sensitive",
                    target_error,
                    retry_after_seconds=ai_retry_delay_hint_seconds(target_error),
                )
                retry_schedule = task_retry_schedule(meta)
                changed = True
        elif isinstance(sensitive_fixed, dict) and is_ai_service_unavailable_error(sensitive_errors):
            save_sensitive_records(
                book_id,
                clean_cell(sensitive_fixed.get("mode")) or "ai_fix",
                read_json(sensitive_hits_path(book_id), {}).get("hits", []) if sensitive_hits_path(book_id).exists() else [],
                [],
                "waiting_ai_service",
                strategy=clean_cell(sensitive_fixed.get("strategy")),
            )
            if original_raw_path(book_id).exists():
                meta["original_status"] = "waiting_sensitive_ai"
                meta["status"] = "waiting_sensitive_ai"
            meta["sensitive_status"] = "waiting_ai_service"
            meta["sensitive_fixed_count"] = 0
            meta["sensitive_failed_count"] = 0
            meta["error"] = ai_waiting_error_message(sensitive_errors)
            if "sensitive" not in retry_schedule:
                schedule_task_retry(meta, "sensitive", meta["error"])
                retry_schedule = task_retry_schedule(meta)
            changed = True
        classify_status = clean_cell(meta.get("classify_status"))
        if (
            meta_needs_classify(meta)
            and classification_auto_recovery_enabled(meta)
            and classify_status not in {"waiting_ai_config", "waiting_bookinfo"}
            and "classify" not in retry_schedule
        ):
            schedule_task_retry(meta, "classify", meta.get("classify_error") or "分类尚未完成")
            changed = True
            retry_schedule = task_retry_schedule(meta)
        ai_status = clean_cell(meta.get("ai_status"))
        if (
            clean_cell(meta.get("original_status")) == "done"
            and not task_ai_generation_complete(book_id, meta)
            and ai_status in RETRY_AI_STATUSES
            and ai_status != "waiting_ai_config"
            and "rewrite" not in retry_schedule
        ):
            schedule_task_retry(meta, "rewrite", meta.get("ai_error") or "AI版本尚未补齐")
            changed = True
        if changed:
            meta["queue_status"] = (
                "waiting_ai_service"
                if meta.get("manual_ai_retry_required") is True
                else "pending"
            )
            meta["updated_at"] = now_iso()
            write_meta(book_id, meta)
            append_log(book_id, "ai_service_failure_migrated_to_waiting", {"error": ai_waiting_error_message(service_error)})
            changed_ids.append(book_id)
    if changed_ids:
        append_system_log("ai_service_waiting_migration_done", {"count": len(changed_ids), "ids": changed_ids[:100]})
    return {"checked": len(ids), "changed": len(changed_ids), "ids": changed_ids}


def migrate_queue_status_consistency(candidate_ids: list[str] | None = None) -> dict[str, Any]:
    full_scan = candidate_ids is None
    if full_scan:
        migration_state = read_json(QUEUE_STATUS_MIGRATION_STATE, {}) or {}
        if clean_cell(migration_state.get("version")) == QUEUE_STATUS_MIGRATION_VERSION:
            # The expensive consistency migration is versioned, but orphaned
            # ``processing`` states are runtime data and can be created after
            # any process stop or crash.  Always check just those candidates
            # on startup/maintenance even after the one-time migration ran.
            candidate_ids = []
            for path in META_DIR.glob("*.json"):
                if not path.is_file():
                    continue
                book_id = safe_book_id(path.stem)
                meta = read_meta(book_id) if book_id else {}
                if book_id and (
                    clean_cell(meta.get("queue_status")) == "processing"
                    or clean_cell(meta.get("queue_lease_id"))
                ):
                    candidate_ids.append(book_id)
            if not candidate_ids:
                return {
                    "checked": parse_int(migration_state.get("checked"), 0),
                    "changed": 0,
                    "ids": [],
                    "skipped": True,
                    "reason": "migration_complete",
                }
            full_scan = False
    ids: list[str] = []
    seen: set[str] = set()
    for item in candidate_ids if candidate_ids is not None else all_task_ids():
        book_id = safe_book_id(item)
        if book_id and book_id not in seen:
            seen.add(book_id)
            ids.append(book_id)
    changed_ids: list[str] = []
    owner_activity: dict[str, bool] = {}
    for book_id in ids:
        meta = read_meta(book_id)
        if not meta:
            continue
        if task_schedule_not_due(meta):
            continue
        owner_cfg = run_in_task_access_context(book_id, app_config)
        current = clean_cell(meta.get("queue_status"))
        owner_type, owner_id = task_owner_from_meta(meta)
        owner_key = site_submit_owner_key(owner_type, owner_id)
        has_processing_lease = bool(clean_cell(meta.get("queue_lease_id")))
        if (current == "processing" or has_processing_lease) and owner_key not in owner_activity:
            owner_activity[owner_key] = process_job_active_for_owner(owner_type, owner_id)
        if current == "processing" and not owner_activity.get(owner_key, False):
            release_queued_task_for_retry(
                book_id,
                "orphan_processing_after_restart",
                "后台任务已中断，已退回待处理。",
                clear_lease=True,
            )
            changed_ids.append(book_id)
            continue
        if task_queue_processing_recent(meta, owner_cfg):
            continue
        changed = False
        if has_processing_lease and not owner_activity.get(owner_key, False):
            meta.pop("queue_lease_id", None)
            meta.pop("queue_lease_heartbeat_at", None)
            meta.pop("queue_lease_expires_at", None)
            changed = True
        current_ai_status = clean_cell(meta.get("ai_status"))
        if current_ai_status in {"waiting_generate", "partial", "waiting_original"} and task_ai_generation_complete(book_id, meta):
            meta["ai_status"] = "done"
            meta["ai_generated_count"] = len(task_generated_ai_versions(book_id, meta))
            meta["ai_error"] = ""
            changed = True
            write_meta(book_id, meta)
        fetch_retry_waiting = task_fetch_retry_waiting(meta)
        needs_work = run_in_task_access_context(book_id, task_needs_queue_processing, book_id, owner_cfg, auto_queue=False)
        terminal_failure = run_in_task_access_context(book_id, task_has_terminal_failure, book_id, meta)
        next_status = (
            "fetch_retry_waiting"
            if fetch_retry_waiting
            else ("pending" if needs_work else ("failed" if terminal_failure else "done"))
        )
        release_reason = clean_cell(meta.get("queue_last_release_reason"))
        if (
            current == "pending"
            and needs_work
            and release_reason
            and meta.get("queue_recovery_pending") is not True
        ):
            meta["queue_recovery_pending"] = True
            meta["queue_recovery_reason"] = release_reason
            changed = True
        if current == next_status and not changed:
            continue
        if not needs_work and next_status == "done" and current not in {"pending", "processing"} and not changed:
            continue
        meta["queue_status"] = next_status
        if next_status == "pending" and current != "pending":
            # Persist a one-shot handoff for work discovered during startup or
            # consistency recovery.  Custom-form tasks are not continuous
            # polling sources, so without this marker an interrupted submit or
            # processing stage would remain pending forever after a restart.
            meta["queue_recovery_pending"] = True
            meta["queue_recovery_reason"] = "state_consistency"
        elif next_status != "pending":
            meta.pop("queue_recovery_pending", None)
            meta.pop("queue_recovery_reason", None)
        meta.pop("queue_started_at", None)
        meta["updated_at"] = now_iso()
        write_meta(book_id, meta)
        append_log(book_id, "queue_status_consistency_fixed", {"previous": current, "queue_status": next_status})
        changed_ids.append(book_id)
    if changed_ids:
        append_system_log("queue_status_consistency_fixed", {"count": len(changed_ids), "ids": changed_ids[:100]})
    if full_scan:
        write_json(
            QUEUE_STATUS_MIGRATION_STATE,
            {
                "version": QUEUE_STATUS_MIGRATION_VERSION,
                "checked": len(ids),
                "changed": len(changed_ids),
                "completed_at": now_iso(),
            },
        )
    return {"checked": len(ids), "changed": len(changed_ids), "ids": changed_ids, "skipped": False}


def site_submit_log_has_submitted(book_id: str, version: str) -> bool:
    path = web_submit_log_path(book_id)
    if not path.exists():
        return False
    wanted = clean_cell(version)
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if clean_cell(row.get("event")) != "site_submit_submitted":
                continue
            data = row.get("data") if isinstance(row.get("data"), dict) else {}
            if clean_cell(data.get("version")) == wanted:
                return True
    except Exception:
        return False
    return False


def repair_site_submit_success_history(candidate_ids: list[str] | None = None) -> dict[str, Any]:
    """Import confirmed website receipts into the cross-instance duplicate guard."""
    full_scan = candidate_ids is None
    if full_scan:
        migration_state = read_json(SITE_SUBMIT_HISTORY_MIGRATION_STATE, {}) or {}
        if clean_cell(migration_state.get("version")) == SITE_SUBMIT_HISTORY_MIGRATION_VERSION:
            return {
                "checked": parse_int(migration_state.get("checked"), 0),
                "added": 0,
                "changed": 0,
                "ids": [],
                "skipped": True,
                "reason": "migration_complete",
            }
    ids: list[str] = []
    seen: set[str] = set()
    for item in candidate_ids if candidate_ids is not None else all_task_ids():
        book_id = safe_book_id(item)
        if book_id and book_id not in seen:
            seen.add(book_id)
            ids.append(book_id)
    added = 0
    changed_ids: list[str] = []
    for book_id in ids:
        meta = read_meta(book_id)
        if not meta:
            continue
        entries: list[tuple[str, dict[str, Any]]] = []
        log_paths = [web_submit_log_path(book_id, meta)]
        legacy_log = web_submit_legacy_log_path(book_id)
        if legacy_log not in log_paths:
            log_paths.append(legacy_log)
        for path in log_paths:
            if not path.exists():
                continue
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            for line in lines:
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                if clean_cell(row.get("event")) != "site_submit_submitted":
                    continue
                data = row.get("data") if isinstance(row.get("data"), dict) else {}
                version = normalize_submit_version(data.get("version"))
                if not version or data.get("confirmed") is False or clean_cell(data.get("error")):
                    continue
                details = {**data, "confirmed": True, "time": clean_cell(row.get("time"))}
                entries.append((version, details))
        result_path = web_submit_result_path(book_id, meta)
        if not result_path.exists():
            legacy_result = web_submit_legacy_result_path(book_id)
            result_path = legacy_result if legacy_result.exists() else result_path
        result = read_json(result_path, {}) or {}
        versions = result.get("versions") if isinstance(result, dict) and isinstance(result.get("versions"), dict) else {}
        for version, item in versions.items():
            if not isinstance(item, dict) or not site_submit_version_confirmed(item):
                continue
            entries.append((version, {**item, "confirmed": True}))
        if not entries:
            continue
        cfg = site_submit_config_for_task(book_id, meta)
        batch_result = record_site_submit_history_batch(book_id, entries, cfg=cfg, meta=meta)
        added += parse_int(batch_result.get("added"), 0)
        if batch_result.get("written"):
            changed_ids.append(book_id)
    if added:
        append_system_log(
            "site_submit_success_history_repaired",
            {"checked": len(ids), "added": added, "tasks": len(changed_ids), "ids": changed_ids[:100]},
        )
    if full_scan:
        write_json(
            SITE_SUBMIT_HISTORY_MIGRATION_STATE,
            {
                "version": SITE_SUBMIT_HISTORY_MIGRATION_VERSION,
                "checked": len(ids),
                "added": added,
                "changed": len(changed_ids),
                "completed_at": now_iso(),
            },
        )
    return {"checked": len(ids), "added": added, "changed": len(changed_ids), "ids": changed_ids, "skipped": False}


def repair_site_submit_success_confirmations(candidate_ids: list[str] | None = None) -> dict[str, Any]:
    ids = [safe_book_id(item) for item in (candidate_ids if candidate_ids is not None else all_task_ids())]
    ids = list(dict.fromkeys(item for item in ids if item))
    changed_ids: list[str] = []
    changed_versions = 0
    for book_id in ids:
        path = web_submit_result_path(book_id)
        result = read_web_submit_result(book_id)
        versions = result.get("versions") if isinstance(result.get("versions"), dict) else {}
        if not versions:
            continue
        changed = False
        for version, item in list(versions.items()):
            if not isinstance(item, dict):
                continue
            if site_submit_version_confirmed(item):
                continue
            item_status = clean_cell(item.get("status"))
            if item_status not in {"failed", "submitted"}:
                if item_status != "submitting" or not site_submit_log_has_submitted(book_id, version):
                    continue
                item["status"] = "submitted"
                item["confirmed"] = True
                item["site_confirmed"] = True
                item["confirmation"] = {
                    "success": True,
                    "confirmed": True,
                    "source": "submission_log",
                    "repaired_from": "stale_submitting_status",
                }
                item["error"] = ""
                item["repaired_at"] = now_iso()
                versions[version] = item
                changed = True
                changed_versions += 1
                continue
            legacy_submitted = (
                item_status == "submitted"
                and not clean_cell(item.get("error"))
                and not item.get("confirmed") is True
                and not item.get("site_confirmed") is True
                and not isinstance(item.get("confirmation"), dict)
            )
            status_source = {
                "confirmation": item.get("confirmation"),
                "error": item.get("error"),
                "helper_output_tail": item.get("helper_output_tail"),
            }
            if not legacy_submitted and site_upload_confirmation_status(status_source) != "success":
                continue
            confirmation = dict(item.get("confirmation") or {})
            confirmation["success"] = True
            confirmation["confirmed"] = True
            confirmation["repaired_from"] = "legacy_submitted_status" if legacy_submitted else "site_success_text"
            item["status"] = "submitted"
            item["confirmed"] = True
            item["site_confirmed"] = True
            item["confirmation"] = confirmation
            item["error"] = ""
            item["repaired_at"] = now_iso()
            versions[version] = item
            changed = True
            changed_versions += 1
        version_items = [value for value in versions.values() if isinstance(value, dict)]
        statuses = [clean_cell(value.get("status")) for value in version_items]
        all_confirmed = bool(version_items) and all(site_submit_version_confirmed(value) for value in version_items)
        if not changed and not (all_confirmed and clean_cell(result.get("error"))):
            continue
        result["versions"] = versions
        result["status"] = (
            "failed"
            if "failed" in statuses
            else "submitted"
            if all_confirmed
            else clean_cell(result.get("status")) or "submitted"
        )
        if result["status"] == "submitted":
            result["error"] = ""
        result["updated_at"] = now_iso()
        write_json(path, result)
        append_web_submit_log(book_id, "site_submit_success_confirmation_repaired", {"versions": list(versions.keys())})
        changed_ids.append(book_id)
    if changed_ids:
        append_system_log(
            "site_submit_success_confirmation_repaired",
            {"count": len(changed_ids), "versions": changed_versions, "ids": changed_ids[:100]},
        )
    return {"checked": len(ids), "changed": len(changed_ids), "versions": changed_versions, "ids": changed_ids}


def retention_cutoff(now: dt.datetime | None = None) -> dt.datetime | None:
    storage = dict(local_app_config().get("storage") or {})
    if storage.get("auto_cleanup_enabled", True) is False:
        return None
    keep_days = max(1, min(parse_int(storage.get("cleanup_keep_days"), 3), 365))
    return (now or dt.datetime.now()) - dt.timedelta(days=keep_days)


def recovery_candidate_task_ids() -> list[str] | None:
    """Prioritize retained and in-flight tasks; expired tasks await archival."""
    cutoff = retention_cutoff()
    if cutoff is None:
        return None
    with TASK_QUEUE_INDEX_LOCK:
        if not TASK_QUEUE_INDEX_READY:
            return None
        rows = [(book_id, dict(meta)) for book_id, meta in TASK_META_INDEX.items()]
    result = []
    for book_id, meta in rows:
        created = task_retention_anchor(meta)
        if (
            not created
            or created >= cutoff
            or clean_cell(meta.get("queue_status")) == "processing"
            or clean_cell(meta.get("queue_lease_id"))
        ):
            result.append(book_id)
    return result


def migrate_runtime_states_if_needed(force: bool = False) -> dict[str, Any]:
    global LAST_STATE_MIGRATION_TS
    current_ts = time.time()
    if not force and STARTUP_RECOVERY_STARTED and not STARTUP_RECOVERY_DONE.is_set():
        return {"skipped": True, "reason": "startup_recovery_pending"}
    if not force and current_ts - LAST_STATE_MIGRATION_TS < STATE_MIGRATION_INTERVAL_SECONDS:
        return {"skipped": True, "reason": "throttled"}
    if not STATE_MIGRATION_LOCK.acquire(blocking=False):
        return {"skipped": True, "reason": "busy"}
    try:
        stage_timings: dict[str, float] = {}
        recovery_ids = recovery_candidate_task_ids()

        def run_stage(name: str, callback: Callable[[], Any]) -> Any:
            global STARTUP_RECOVERY_STAGE
            if force and STARTUP_RECOVERY_STARTED and not STARTUP_RECOVERY_DONE.is_set():
                STARTUP_RECOVERY_STAGE = name
            stage_started = time.monotonic()
            value = callback()
            elapsed = round(time.monotonic() - stage_started, 3)
            stage_timings[name] = elapsed
            if force or elapsed >= 1:
                append_system_log(
                    "runtime_state_migration_stage",
                    {"stage": name, "elapsed_seconds": elapsed, "force": bool(force)},
                )
            return value

        owner_cleanup = run_stage("owner_cleanup", self_heal_current_owner_process_jobs)
        process_job_result = run_stage(
            "process_jobs",
            lambda: repair_stale_process_jobs(include_all_owners=force),
        )
        manual_ai_retry_result = (
            run_stage("manual_ai_retry", repair_legacy_ai_manual_retry_states)
            if force
            else {"skipped": True, "reason": "startup_only"}
        )
        ai_result = run_stage("ai_service", lambda: migrate_ai_service_waiting_states(recovery_ids))
        bookid_name_result = run_stage("bookid_names", lambda: repair_bookid_book_names(recovery_ids))
        site_submit_result = run_stage("site_submit_confirmations", lambda: repair_site_submit_success_confirmations(recovery_ids))
        site_submit_history_result = (
            run_stage("site_submit_history", repair_site_submit_success_history)
            if force
            else {"skipped": True, "reason": "startup_only"}
        )
        submission_manifest_result = run_stage("submission_manifests", recover_stale_submission_manifests)
        stale_site_submit_result = run_stage("stale_site_submit", repair_stale_site_submit_submitting_records)
        queue_result = run_stage("queue_status", lambda: migrate_queue_status_consistency(recovery_ids))
        LAST_STATE_MIGRATION_TS = time.time()
        return {
            "skipped": False,
            "owner_cleanup": owner_cleanup,
            "process_jobs": process_job_result,
            "manual_ai_retry": manual_ai_retry_result,
            "ai_service": ai_result,
            "bookid_book_names": bookid_name_result,
            "site_submit": site_submit_result,
            "site_submit_history": site_submit_history_result,
            "submission_manifests": submission_manifest_result,
            "stale_site_submit": stale_site_submit_result,
            "queue_status": queue_result,
            "stage_timings": stage_timings,
        }
    finally:
        STATE_MIGRATION_LOCK.release()


def schedule_runtime_state_migration(force: bool = False) -> dict[str, Any]:
    global STATE_MIGRATION_THREAD
    with STATE_MIGRATION_SCHEDULE_LOCK:
        current_ts = time.time()
        if not force and current_ts - LAST_STATE_MIGRATION_TS < STATE_MIGRATION_INTERVAL_SECONDS:
            return {"scheduled": False, "reason": "throttled"}
        if STATE_MIGRATION_THREAD and STATE_MIGRATION_THREAD.is_alive():
            return {"scheduled": False, "reason": "busy"}

        def runner() -> None:
            try:
                migrate_runtime_states_if_needed(force=force)
            except Exception as exc:
                append_system_log("runtime_state_migration_failed", {"error": str(exc)})

        STATE_MIGRATION_THREAD = threading.Thread(target=runner, daemon=True)
        STATE_MIGRATION_THREAD.start()
    return {"scheduled": True}


def task_has_terminal_failure(
    book_id: str,
    meta: dict[str, Any] | None = None,
    submit_summary: dict[str, Any] | None = None,
    original_too_short: bool | None = None,
) -> bool:
    meta = meta or read_meta(book_id)
    if not meta or original_too_short is True or (original_too_short is None and task_original_too_short(book_id, meta)):
        return False
    status_values = {
        clean_cell(meta.get("original_status")),
        clean_cell(meta.get("ai_status")),
        clean_cell(meta.get("classify_status")),
        clean_cell(meta.get("queue_status")),
    }
    if "failed" in status_values or "process_failed" in status_values or "fetch_failed" in status_values:
        return True
    summary = submit_summary or web_submit_summary(book_id)
    return clean_cell(summary.get("site_submit_status")) == "failed" or bool(summary.get("site_submit_failed_versions"))


def all_task_ids() -> list[str]:
    ids = []
    for path in META_DIR.glob("*.json"):
        book_id = safe_book_id(path.stem)
        if book_id:
            ids.append(book_id)
    return ids


def visible_task_ids() -> list[str]:
    ids = []
    for book_id in all_task_ids():
        meta = read_meta(book_id)
        if meta and task_visible_to_current(meta):
            ids.append(book_id)
    return ids


def resolve_batch_ids(req: TaskBatchRequest, retry: bool = False) -> list[str]:
    mode = clean_cell(req.mode) or "selected"
    if mode == "all":
        return visible_task_ids()
    if mode == "failed":
        ids = []
        for book_id in visible_task_ids():
            meta = read_meta(book_id)
            if (task_needs_retry(meta, book_id) if retry else task_is_failed(meta, book_id)):
                ids.append(book_id)
        return ids
    seen = set()
    result = []
    for item in req.ids or []:
        book_id = safe_book_id(item)
        if book_id and book_id not in seen and task_visible_to_current(read_meta(book_id)):
            seen.add(book_id)
            result.append(book_id)
    return result


def safe_unlink(path: Path, base_dir: Path) -> None:
    try:
        target = path.resolve()
        base = base_dir.resolve()
        if not target.is_relative_to(base):
            raise ValueError(f"路径越界：{path}")
        if path.exists() and path.is_file():
            path.unlink()
    except FileNotFoundError:
        return


def safe_path_mtime(path: Path, default: float = 0.0) -> float:
    """Read a file mtime without failing when a concurrent cleanup removes it."""
    try:
        return path.stat().st_mtime
    except OSError:
        return default


def permanent_delete_path(source_book_id: str) -> Path:
    return PERMANENT_DELETE_DIR / "local_admin" / f"{source_book_id_from_task_id(source_book_id)}.json"


def permanently_deleted_by_local(source_book_id: str) -> bool:
    if current_owner_type_and_id()[0] != OWNER_LOCAL:
        return False
    return permanent_delete_path(source_book_id).exists()


def mark_permanently_deleted_by_local(source_book_id: str) -> None:
    if current_owner_type_and_id()[0] != OWNER_LOCAL:
        return
    path = permanent_delete_path(source_book_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, {"source_book_id": source_book_id_from_task_id(source_book_id), "owner_id": current_user_id(), "deleted_at": now_iso()})


def clear_local_permanent_deletes() -> int:
    if current_owner_type_and_id()[0] != OWNER_LOCAL:
        return 0
    folder = permanent_delete_path("0").parent
    count = 0
    for path in folder.glob("*.json") if folder.exists() else []:
        safe_unlink(path, folder)
        count += 1
    return count


def delete_task_files(book_id: str, *, force_local_admin: bool = False) -> dict[str, Any]:
    book_id = safe_book_id(book_id)
    if not book_id:
        return {"id": book_id, "ok": False, "error": "ID无效"}
    meta = read_meta(book_id)
    if not meta:
        return {"id": book_id, "ok": False, "error": "任务不存在"}
    if not force_local_admin and not task_owned_by_current(meta):
        owner_type, owner_id = task_owner_from_meta(meta)
        current_type, current_id = current_owner_type_and_id()
        return {
            "id": book_id,
            "ok": False,
            "error": "无权删除其他身份的任务",
            "task_owner": {"owner_type": owner_type, "owner_id": owner_id},
            "current_owner": {"owner_type": current_type, "owner_id": current_id},
        }
    try:
        safe_unlink(meta_path(book_id), META_DIR)
        safe_unlink(original_path(book_id), ORIGINAL_DIR)
        safe_unlink(original_raw_path(book_id), ORIGINAL_RAW_DIR)
        safe_unlink(sensitive_hits_path(book_id), SENSITIVE_HITS_DIR)
        safe_unlink(sensitive_fixed_path(book_id), SENSITIVE_FIXED_DIR)
        safe_unlink(web_submit_log_path(book_id), SITE_SUBMIT_LOG_DIR)
        safe_unlink(web_submit_result_path(book_id), SITE_SUBMIT_RESULT_DIR)
        legacy_log = web_submit_legacy_log_path(book_id)
        legacy_result = web_submit_legacy_result_path(book_id)
        if legacy_log != web_submit_log_path(book_id):
            safe_unlink(legacy_log, SITE_SUBMIT_LOG_DIR)
        if legacy_result != web_submit_result_path(book_id):
            safe_unlink(legacy_result, SITE_SUBMIT_RESULT_DIR)
        safe_unlink(log_path(book_id), LOG_DIR)
        for folder in AI_DIR.glob("ai*"):
            if folder.is_dir():
                safe_unlink(folder / f"{book_id}.txt", folder)
        for path in task_layout_paths(book_id):
            base = LAYOUT_SOURCE_DIR if path.is_relative_to(LAYOUT_SOURCE_DIR) else LAYOUT_BACKUP_DIR
            safe_unlink(path, base)
        remove_task_queue_index(book_id)
        invalidate_task_list_row_cache(book_id)
        invalidate_task_list_cache(meta, book_id)
        owner_type, owner_id = task_owner_from_meta(meta)
        invalidate_queue_status_cache(owner_type, owner_id)
        return {"id": book_id, "ok": True, "error": ""}
    except Exception as exc:
        return {"id": book_id, "ok": False, "error": str(exc)}


TASK_ACTIVITY_TIME_KEYS = {
    "created_at",
    "updated_at",
    "started_at",
    "finished_at",
    "submitted_at",
    "time",
}


def parse_task_datetime(value: Any) -> dt.datetime | None:
    text = clean_cell(value)
    if not text:
        return None
    candidates = [text.replace("Z", "+00:00")]
    if " " in text:
        candidates.append(text.replace(" ", "T", 1).replace("Z", "+00:00"))
    for candidate in candidates:
        try:
            parsed = dt.datetime.fromisoformat(candidate)
            if parsed.tzinfo is not None:
                return parsed.astimezone().replace(tzinfo=None)
            return parsed
        except ValueError:
            pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            pass
    return None


def task_retry_schedule(meta: dict[str, Any]) -> dict[str, dict[str, Any]]:
    value = meta.get("retry_schedule")
    if not isinstance(value, dict):
        return {}
    return {
        clean_cell(stage): dict(item)
        for stage, item in value.items()
        if clean_cell(stage) and isinstance(item, dict)
    }


def refresh_task_retry_summary(meta: dict[str, Any]) -> None:
    schedule = task_retry_schedule(meta)
    if not schedule:
        meta.pop("retry_schedule", None)
        meta.pop("retry_stage", None)
        meta.pop("retry_count", None)
        meta.pop("next_retry_at", None)
        meta.pop("last_retry_error", None)
        return
    ordered = sorted(
        schedule.items(),
        key=lambda item: parse_task_datetime(item[1].get("next_retry_at")) or dt.datetime.max,
    )
    stage, state = ordered[0]
    meta["retry_schedule"] = schedule
    meta["retry_stage"] = stage
    meta["retry_count"] = int(state.get("attempt") or 0)
    meta["next_retry_at"] = clean_cell(state.get("next_retry_at"))
    meta["last_retry_error"] = clean_cell(state.get("error"))


def refresh_ai_manual_retry_hold(meta: dict[str, Any]) -> None:
    manual_items = [
        (stage, state)
        for stage, state in task_retry_schedule(meta).items()
        if state.get("manual_only") is True
    ]
    if not manual_items:
        meta.pop("manual_ai_retry_required", None)
        meta.pop("manual_ai_retry_stage", None)
        meta.pop("manual_ai_retry_error", None)
        return
    stage, state = manual_items[0]
    meta["manual_ai_retry_required"] = True
    meta["manual_ai_retry_stage"] = stage
    meta["manual_ai_retry_error"] = clean_cell(state.get("error"))


def schedule_task_retry(
    meta: dict[str, Any],
    stage: str,
    error: Any,
    *,
    retry_after_seconds: int | float | None = None,
) -> dict[str, Any]:
    stage = clean_cell(stage) or "pipeline"
    schedule = task_retry_schedule(meta)
    previous = dict(schedule.get(stage) or {})
    error_text = clean_cell(error)
    attempt = int(previous.get("attempt") or 0) + 1
    if ai_error_requires_manual_retry(error_text):
        schedule[stage] = {
            "attempt": attempt,
            "next_retry_at": "",
            "error": error_text,
            "manual_only": True,
            "updated_at": now_iso(),
        }
    else:
        delay_series = AI_OUTPUT_RETRY_DELAYS_SECONDS if ai_error_is_output_rejection(error_text) else TASK_RETRY_DELAYS_SECONDS
        index = min(attempt - 1, len(delay_series) - 1)
        delay = float(delay_series[index])
        if retry_after_seconds is not None:
            delay = max(delay, float(retry_after_seconds or 0))
        next_retry = dt.datetime.now() + dt.timedelta(seconds=delay)
        schedule[stage] = {
            "attempt": attempt,
            "next_retry_at": next_retry.isoformat(timespec="seconds"),
            "error": error_text,
            "immediate": bool(ai_error_is_output_rejection(error_text) and delay <= 0),
            "updated_at": now_iso(),
        }
    meta["retry_schedule"] = schedule
    refresh_task_retry_summary(meta)
    refresh_ai_manual_retry_hold(meta)
    return schedule[stage]


def clear_task_retry(meta: dict[str, Any], stage: str = "") -> None:
    schedule = task_retry_schedule(meta)
    if clean_cell(stage):
        schedule.pop(clean_cell(stage), None)
    else:
        schedule.clear()
    meta["retry_schedule"] = schedule
    refresh_task_retry_summary(meta)
    refresh_ai_manual_retry_hold(meta)


def release_ai_manual_retry_hold(meta: dict[str, Any]) -> bool:
    schedule = task_retry_schedule(meta)
    manual_stages = [stage for stage, state in schedule.items() if state.get("manual_only") is True]
    if not manual_stages and meta.get("manual_ai_retry_required") is not True:
        return False
    for stage in manual_stages:
        schedule.pop(stage, None)
    meta["retry_schedule"] = schedule
    refresh_task_retry_summary(meta)
    refresh_ai_manual_retry_hold(meta)
    return True


def task_retry_due(meta: dict[str, Any], stage: str = "", *, now: dt.datetime | None = None) -> bool:
    schedule = task_retry_schedule(meta)
    if clean_cell(stage):
        states = [schedule.get(clean_cell(stage))]
    else:
        states = list(schedule.values())
    states = [state for state in states if isinstance(state, dict)]
    if not states:
        return True
    current = now or dt.datetime.now()
    for state in states:
        if state.get("manual_only") is True:
            continue
        due_at = parse_task_datetime(state.get("next_retry_at"))
        if not due_at or due_at <= current:
            return True
    return False


def collect_datetime_values(value: Any) -> list[dt.datetime]:
    values: list[dt.datetime] = []
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = clean_cell(key)
            if key_text in TASK_ACTIVITY_TIME_KEYS or key_text.endswith("_at") or key_text.endswith("_time"):
                parsed = parse_task_datetime(item)
                if parsed:
                    values.append(parsed)
            if isinstance(item, (dict, list)):
                values.extend(collect_datetime_values(item))
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, (dict, list)):
                values.extend(collect_datetime_values(item))
    return values


def file_modified_at(path: Path) -> dt.datetime | None:
    try:
        if path.exists() and path.is_file():
            return dt.datetime.fromtimestamp(path.stat().st_mtime)
    except OSError:
        return None
    return None


def task_local_data_paths(book_id: str) -> list[Path]:
    paths = [
        meta_path(book_id),
        original_path(book_id),
        original_raw_path(book_id),
        sensitive_hits_path(book_id),
        sensitive_fixed_path(book_id),
        web_submit_log_path(book_id),
        web_submit_result_path(book_id),
        log_path(book_id),
    ]
    legacy_log = web_submit_legacy_log_path(book_id)
    legacy_result = web_submit_legacy_result_path(book_id)
    if legacy_log not in paths:
        paths.append(legacy_log)
    if legacy_result not in paths:
        paths.append(legacy_result)
    for folder in AI_DIR.glob("ai*"):
        if folder.is_dir():
            paths.append(folder / f"{book_id}.txt")
    paths.extend(task_layout_paths(book_id))
    return paths


def latest_task_activity_at(book_id: str, meta: dict[str, Any]) -> dt.datetime | None:
    times = collect_datetime_values(meta)
    submit_result = read_web_submit_result(book_id)
    if submit_result:
        times.extend(collect_datetime_values(submit_result))
    for path in task_local_data_paths(book_id):
        modified = file_modified_at(path)
        if modified:
            times.append(modified)
    return max(times) if times else None


def task_cleanup_settings(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    storage = dict((cfg or app_config()).get("storage") or {})
    return {
        "enabled": storage.get("auto_cleanup_enabled", True) is not False,
        "keep_days": max(1, min(parse_int(storage.get("cleanup_keep_days"), 3), 365)),
        "interval_days": max(1, min(parse_int(storage.get("cleanup_interval_days"), 3), 365)),
    }


def cleanup_candidate_meta_paths(candidate_ids: list[str] | None = None) -> list[Path]:
    if candidate_ids is None:
        return [path for path in META_DIR.glob("*.json") if path.is_file()]
    paths: list[Path] = []
    seen: set[str] = set()
    for item in candidate_ids:
        book_id = safe_book_id(item)
        if book_id and book_id not in seen:
            seen.add(book_id)
            paths.append(meta_path(book_id))
    return paths


def latest_json_file_activity_at(path: Path) -> dt.datetime | None:
    times: list[dt.datetime] = []
    data = read_json(path, {})
    if isinstance(data, (dict, list)):
        times.extend(collect_datetime_values(data))
    modified = file_modified_at(path)
    if modified:
        times.append(modified)
    return max(times) if times else None


def cleanup_old_json_files(
    folder: Path,
    cutoff: dt.datetime,
    today: dt.date,
    active_stems: set[str] | None = None,
    owner_only: bool = True,
) -> dict[str, Any]:
    active_stems = active_stems or set()
    deleted = 0
    failed = 0
    skipped_today = 0
    kept = 0
    for path in folder.glob("*.json"):
        if not path.is_file():
            continue
        if path.stem in active_stems:
            kept += 1
            continue
        if owner_only:
            data = read_json(path, {})
            owner_type = clean_cell(data.get("owner_type")) if isinstance(data, dict) else ""
            owner_id = clean_cell(data.get("owner_id")) if isinstance(data, dict) else ""
            current_type, current_id = current_owner_type_and_id()
            if not owner_type or not owner_id or owner_type != current_type or owner_id != current_id:
                kept += 1
                continue
        activity_at = latest_json_file_activity_at(path)
        if not activity_at:
            kept += 1
            continue
        if activity_at.date() == today:
            skipped_today += 1
            continue
        if activity_at < cutoff:
            try:
                safe_unlink(path, folder)
                deleted += 1
            except Exception:
                failed += 1
        else:
            kept += 1
    return {"deleted": deleted, "failed": failed, "skipped_today": skipped_today, "kept": kept}


def archive_expired_task_files(book_id: str, meta: dict[str, Any], backup_dir: Path) -> int:
    """Verify a recoverable copy before removing any task file from live data."""
    data_root = DATA_DIR.resolve()
    backup_root = backup_dir.resolve()
    sources: list[Path] = []
    for path in task_local_data_paths(book_id):
        try:
            entry_stat = path.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(entry_stat.st_mode):
            raise ValueError("清理目标不是普通文件")
        resolved = path.resolve()
        if not resolved.is_relative_to(data_root):
            raise ValueError("清理文件路径不在数据目录内")
        if resolved not in sources:
            sources.append(resolved)
    metadata = meta_path(book_id).resolve()
    if metadata not in sources:
        raise ValueError("任务记录不存在，未执行清理")
    copies: list[tuple[Path, Path]] = []
    for source in sources:
        target = backup_root / source.relative_to(data_root)
        if target.exists():
            raise FileExistsError("备份目标已存在")
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            # The archive is on the same NTFS volume. A hard link preserves
            # the exact bytes without copying every large file; once the live
            # name is removed, the backup remains available independently.
            os.link(source, target)
            if not os.path.samefile(source, target):
                raise OSError("备份链接校验失败")
        except OSError:
            if target.exists():
                target.unlink()
            shutil.copy2(source, target)
            if not filecmp.cmp(source, target, shallow=False):
                raise OSError("备份校验失败")
        copies.append((source, target))
    # Keep a durable list of the original relative paths before removing any
    # live file. The metadata is removed first so a crash cannot dispatch a
    # partially removed task; its complete verified copy remains recoverable.
    manifest_path = backup_root / "manifest.jsonl"
    with RETENTION_MANIFEST_LOCK:
        with manifest_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "book_id": book_id,
                "created_at": clean_cell(meta.get("created_at")),
                "archived_at": now_iso(),
                "files": [str(source.relative_to(data_root)).replace("\\", "/") for source, _target in copies],
            }, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
    ordered = sorted(copies, key=lambda item: item[0] != metadata)
    removed: list[tuple[Path, Path]] = []
    try:
        for source, target in ordered:
            source.unlink()
            removed.append((source, target))
    except Exception:
        # Restore content first and metadata last, so the task is not exposed
        # to workers until its original files have been restored.
        for source, target in sorted(removed, key=lambda item: item[0] == metadata):
            if not source.exists():
                source.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, source)
        raise
    remove_task_queue_index(book_id)
    invalidate_task_list_row_cache(book_id)
    invalidate_task_list_cache(meta, book_id)
    owner_type, owner_id = task_owner_from_meta(meta)
    invalidate_queue_status_cache(owner_type, owner_id)
    return len(copies)


def task_submit_outcome_uncertain(book_id: str, meta: dict[str, Any], result: dict[str, Any] | None = None) -> bool:
    result = result if isinstance(result, dict) else read_web_submit_result(book_id, meta)
    if not isinstance(result, dict):
        result = {}
    versions = result.get("versions") if isinstance(result.get("versions"), dict) else {}
    if any(isinstance(item, dict) and clean_cell(item.get("status")) in {"submitting", "unknown"} for item in versions.values()):
        return True
    history = read_site_submit_history(book_id, meta)
    history_versions = history.get("versions") if isinstance(history.get("versions"), dict) else {}
    return any(
        isinstance(item, dict)
        and clean_cell(item.get("status")) == "unknown"
        and item.get("confirmed") is not True
        and not clean_cell(item.get("resolved_at"))
        for records in history_versions.values()
        for item in normalize_items(records)
    )


def cleanup_expired_created_tasks(
    *,
    limit: int = 25,
    now: dt.datetime | None = None,
    candidate_ids: list[str] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Archive tasks for all owners after their configured creation-age limit."""
    global RETENTION_BATCH_RUNNING
    if not TASK_CLEANUP_LOCK.acquire(blocking=False):
        return {"ok": False, "status": "busy", "deleted": 0}
    acquired: list[threading.Lock] = []
    gate_set = False
    try:
        cfg = local_app_config()
        storage = dict(cfg.get("storage") or {})
        if storage.get("auto_cleanup_enabled", True) is False:
            return {"ok": True, "status": "disabled", "deleted": 0}
        keep_days = max(1, min(parse_int(storage.get("cleanup_keep_days"), 3), 365))
        cutoff = (now or dt.datetime.now()) - dt.timedelta(days=keep_days)
        if candidate_ids is not None:
            candidates = [safe_book_id(item) for item in candidate_ids]
        else:
            with TASK_QUEUE_INDEX_LOCK:
                ready = TASK_QUEUE_INDEX_READY
                indexed = [(book_id, dict(meta)) for book_id, meta in TASK_META_INDEX.items()] if ready else []
            if ready:
                candidates = [book_id for book_id, meta in indexed if (created := task_retention_anchor(meta)) and created < cutoff]
            else:
                candidates = []
                for path in META_DIR.glob("*.json"):
                    meta = read_json(path, {}) or {}
                    created = task_retention_anchor(meta) if isinstance(meta, dict) else None
                    if created and created < cutoff:
                        candidates.append(safe_book_id(path.stem))
        candidates = list(dict.fromkeys(item for item in candidates if item))
        if not candidates:
            return {"ok": True, "status": "done", "deleted": 0, "candidates": 0, "cutoff": cutoff.isoformat(timespec="seconds")}
        # Background migration, schedule creation, prefetch and reconciliation
        # can mutate task files without an HTTP request. Do not overlap them.
        for lock in (STATE_MIGRATION_LOCK, SCHEDULE_LOCK, PREFETCH_LOCK):
            if not lock.acquire(blocking=False):
                return {"ok": False, "status": "busy", "deleted": 0, "candidates": len(candidates)}
            acquired.append(lock)
        backup_dir: Path | None = None
        deleted = 0
        files = 0
        skipped_busy = 0
        skipped_unknown = 0
        failures: list[dict[str, str]] = []
        interrupted = False
        busy_owners: set[str] = set()
        max_items = max(1, int(limit or 25))
        for book_id in candidates:
            if deleted >= max_items:
                break
            meta = read_meta(book_id)
            created = task_retention_anchor(meta) if meta else None
            if not created or created >= cutoff:
                continue
            owner_type, owner_id = task_owner_from_meta(meta)
            owner_key = site_submit_owner_key(owner_type, owner_id)
            if owner_key in busy_owners:
                skipped_busy += 1
                continue
            locks = [CrossProcessFileLock(f"process_{owner_key}"), CrossProcessFileLock(f"site_submit_{owner_key}"), task_processing_cross_process_lock(book_id)]
            held: list[CrossProcessFileLock] = []
            try:
                for lock in locks:
                    if not lock.acquire(timeout=0):
                        break
                    held.append(lock)
                if len(held) != len(locks):
                    if len(held) < 2:
                        busy_owners.add(owner_key)
                    skipped_busy += 1
                    continue
                with RETENTION_GATE_LOCK:
                    if RETENTION_ACTIVE_MUTATIONS or RETENTION_WAITING_MUTATIONS or RETENTION_BATCH_RUNNING:
                        interrupted = True
                        break
                    RETENTION_BATCH_RUNNING = True
                    gate_set = True
                with FILE_LOCK:
                    meta = read_meta(book_id)
                    created = task_retention_anchor(meta) if meta else None
                    if not created or created >= cutoff:
                        continue
                    if clean_cell(meta.get("queue_status")) == "processing" or clean_cell(meta.get("queue_lease_id")):
                        skipped_busy += 1
                        continue
                    if task_submit_outcome_uncertain(book_id, meta):
                        skipped_unknown += 1
                        continue
                    if backup_dir is None:
                        backup_dir = ROOT / "backups" / "expired_tasks" / (dt.datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + secrets.token_hex(4))
                        backup_dir.mkdir(parents=True, exist_ok=False)
                    files += archive_expired_task_files(book_id, meta, backup_dir)
                    deleted += 1
                    if progress and (deleted % 100 == 0 or deleted == len(candidates)):
                        progress(deleted, len(candidates))
            except PermissionError as exc:
                failures.append({"id": book_id, "error": str(exc)})
                break
            except Exception as exc:
                failures.append({"id": book_id, "error": str(exc)})
            finally:
                if gate_set:
                    with RETENTION_GATE_LOCK:
                        RETENTION_BATCH_RUNNING = False
                    gate_set = False
                for lock in reversed(held):
                    lock.release()
        result = {
            "ok": not failures,
            "status": "partial" if failures else ("busy" if interrupted or skipped_busy else "done"),
            "cutoff": cutoff.isoformat(timespec="seconds"),
            "candidates": len(candidates),
            "deleted": deleted,
            "archived_files": files,
            "skipped_busy": skipped_busy,
            "skipped_unknown": skipped_unknown,
            "failed": len(failures),
            "failures": failures[:20],
            "backup_dir": str(backup_dir) if backup_dir else "",
        }
        if deleted or failures:
            try:
                append_system_log("expired_tasks_archived", result)
            except OSError as exc:
                result["log_error"] = str(exc)
        return result
    finally:
        if gate_set:
            with RETENTION_GATE_LOCK:
                RETENTION_BATCH_RUNNING = False
        for lock in reversed(acquired):
            lock.release()
        TASK_CLEANUP_LOCK.release()


def cleanup_old_tasks(
    force: bool = False,
    cfg: dict[str, Any] | None = None,
    now: dt.datetime | None = None,
    candidate_ids: list[str] | None = None,
    include_auxiliary: bool = True,
    record_state: bool = True,
) -> dict[str, Any]:
    global ACTIVE_PROCESS_JOB_ID
    if not TASK_CLEANUP_LOCK.acquire(blocking=False):
        return {"ok": False, "status": "skipped", "reason": "cleanup_running"}
    try:
        settings = task_cleanup_settings(cfg)
        if not settings["enabled"]:
            return {"ok": True, "status": "skipped", "reason": "disabled", **settings}
        run_at = now or dt.datetime.now()
        state = read_json(TASK_CLEANUP_STATE, {}) if record_state else {}
        last_run_at = parse_task_datetime(state.get("last_run_at")) if isinstance(state, dict) else None
        if not force and last_run_at and run_at < last_run_at + dt.timedelta(days=settings["interval_days"]):
            return {
                "ok": True,
                "status": "skipped",
                "reason": "interval",
                "last_run_at": last_run_at.isoformat(timespec="seconds"),
                **settings,
            }
        if not PROCESS_JOB_LOCK.acquire(blocking=False):
            return {"ok": False, "status": "skipped", "reason": "busy", "active_job_id": ACTIVE_PROCESS_JOB_ID, **settings}
        previous_active_job_id = ACTIVE_PROCESS_JOB_ID
        ACTIVE_PROCESS_JOB_ID = "task_cleanup"
        try:
            cutoff = run_at - dt.timedelta(days=settings["keep_days"])
            today = run_at.date()
            candidate_paths = cleanup_candidate_meta_paths(candidate_ids)
            deleted_ids: list[str] = []
            failures: list[dict[str, Any]] = []
            skipped_today = 0
            skipped_recent = 0
            skipped_missing = 0
            for path in candidate_paths:
                if not path.exists():
                    skipped_missing += 1
                    continue
                meta = read_json(path, {}) or {}
                if not isinstance(meta, dict):
                    skipped_recent += 1
                    continue
                book_id = safe_book_id(meta.get("book_id") or path.stem)
                if not book_id:
                    skipped_recent += 1
                    continue
                if not task_owned_by_current(meta):
                    skipped_recent += 1
                    continue
                activity_at = latest_task_activity_at(book_id, meta)
                if not activity_at:
                    skipped_recent += 1
                    continue
                if activity_at.date() == today:
                    skipped_today += 1
                    continue
                if activity_at < cutoff:
                    result = delete_task_files(book_id)
                    if result.get("ok"):
                        deleted_ids.append(book_id)
                    else:
                        failures.append(result)
                else:
                    skipped_recent += 1

            auxiliary: dict[str, Any] = {}
            if include_auxiliary:
                auxiliary["process_jobs"] = cleanup_old_json_files(PROCESS_JOB_DIR, cutoff, today, {"task_cleanup"})
                auxiliary["site_submit_groups"] = cleanup_old_json_files(SITE_SUBMIT_GROUP_DIR, cutoff, today)
            summary = {
                "ok": not failures and all(item.get("failed", 0) == 0 for item in auxiliary.values()),
                "status": "done",
                "run_at": run_at.isoformat(timespec="seconds"),
                "cutoff": cutoff.isoformat(timespec="seconds"),
                "keep_days": settings["keep_days"],
                "interval_days": settings["interval_days"],
                "checked": len(candidate_paths),
                "deleted": len(deleted_ids),
                "deleted_ids": deleted_ids[:200],
                "skipped_today": skipped_today,
                "skipped_recent": skipped_recent,
                "skipped_missing": skipped_missing,
                "failed": len(failures),
                "failures": failures[:20],
                "auxiliary": auxiliary,
            }
            if record_state:
                write_json(TASK_CLEANUP_STATE, {"last_run_at": summary["run_at"], "last_result": summary})
                append_system_log("task_cleanup_done", summary)
            return summary
        finally:
            ACTIVE_PROCESS_JOB_ID = previous_active_job_id
            PROCESS_JOB_LOCK.release()
    finally:
        TASK_CLEANUP_LOCK.release()


def batch_delete_tasks(req: TaskBatchRequest) -> dict[str, Any]:
    # Permanent deletion is an explicit local-admin override and may remove
    # tasks in waiting/processing states. Normal deletion still waits for the job.
    if process_job_is_active() and not req.permanent:
        raise ProcessBusyError(ACTIVE_PROCESS_JOB_ID)
    if req.permanent and not current_request_is_local_admin():
        raise HTTPException(status_code=403, detail="永久删除仅限本机管理员")
    local_delete_token = None
    if req.permanent:
        # A stale admin-switch cookie must not turn a local-admin permanent
        # delete into a user-scoped delete.
        local_delete_token = CURRENT_ACCESS_CONTEXT.set({"mode": "local", "owner_type": OWNER_LOCAL, "owner_id": LOCAL_ADMIN_ID, "is_local_admin": True, "permanent_delete_authorized": True})
    try:
        effective_mode = clean_cell(req.mode) or "selected"
        if req.permanent and effective_mode not in {"selected", "failed", "all"}:
            raise HTTPException(status_code=400, detail="无效的永久删除范围")
        if req.permanent and effective_mode == "selected" and not (req.ids or []):
            raise HTTPException(status_code=400, detail="永久删除选中任务时必须先选择任务")
        ids = resolve_batch_ids(TaskBatchRequest(ids=req.ids, mode=effective_mode), retry=False)
        results = []
        for book_id in ids:
            result = delete_task_files(book_id, force_local_admin=req.permanent)
            if result.get("ok") and req.permanent:
                mark_permanently_deleted_by_local(book_id)
            results.append(result)
    finally:
        if local_delete_token is not None:
            CURRENT_ACCESS_CONTEXT.reset(local_delete_token)
    cleared_permanent = clear_local_permanent_deletes() if clean_cell(req.mode) == "all" and not req.permanent else 0
    deleted = sum(1 for item in results if item.get("ok"))
    failed = len(results) - deleted
    return {
        "requested": len(ids),
        "deleted": deleted,
        "failed": failed,
        "cleared_permanent": cleared_permanent,
        "results": results,
    }


def clamp_ai_count(count: int, cfg: dict[str, Any] | None = None) -> int:
    rewrite = dict((cfg or app_config()).get("rewrite") or {})
    max_count = max(1, min(parse_int(rewrite.get("max_ai_count"), 5), 20))
    return max(1, min(parse_int(count, 1), max_count))


def update_task_ai_count(book_id: str, count: int) -> dict[str, Any]:
    book_id = safe_book_id(book_id)
    meta = read_meta(book_id)
    if not book_id or not meta:
        return {"id": book_id, "ok": False, "error": "任务不存在"}
    count = clamp_ai_count(count)
    previous_count = task_expected_ai_count(meta)
    meta["ai_count"] = count
    ensure_ai_slots(book_id, count)
    ready_count = len(task_generated_ai_versions(book_id, meta))
    if task_original_too_short(book_id, meta):
        meta["ai_status"] = "skipped_short_original"
    elif ready_count >= count:
        meta["ai_status"] = "done"
        meta["ai_error"] = ""
    else:
        current_status = clean_cell(meta.get("ai_status"))
        current_error = clean_cell(meta.get("ai_error")) or clean_cell(meta.get("error"))
        meta["ai_status"] = "waiting_ai_service" if current_status == "waiting_ai_service" or is_ai_service_unavailable_error(current_error) else "waiting_generate"
    meta["ai_generated_count"] = ready_count
    meta["ai_generated_this_run"] = 0
    meta["updated_at"] = now_iso()
    submit_targets = task_submission_target_versions(book_id, meta)
    ready_submit_versions = [
        version for version in submit_targets
        if version in task_existing_submit_versions(book_id, meta)
    ]
    pending_submit_versions = task_pending_submit_versions(book_id, ready_submit_versions, meta=meta)
    if meta["ai_status"] != "done" or pending_submit_versions:
        meta["queue_status"] = "pending"
    elif clean_cell(meta.get("queue_status")) != "processing":
        meta["queue_status"] = "done"
    write_meta(book_id, meta)
    missing_ai_versions = task_missing_ai_versions(book_id, meta)
    submit_summary = web_submit_summary(book_id)
    append_log(
        book_id,
        "ai_count_updated",
        {
            "previous_count": previous_count,
            "count": count,
            "ready_count": ready_count,
            "missing_ai_versions": missing_ai_versions,
            "pending_submit_versions": pending_submit_versions,
            "ai_status": meta.get("ai_status", ""),
        },
    )
    return {
        "id": book_id,
        "ok": True,
        "previous_count": previous_count,
        "count": count,
        "ready_count": ready_count,
        "missing_ai_versions": missing_ai_versions,
        "pending_submit_versions": submit_summary.get("site_submit_pending_versions", []),
        "waiting_generate_versions": submit_summary.get("site_submit_waiting_generate_versions", []),
        "ai_status": meta.get("ai_status", ""),
        "queue_status": meta.get("queue_status", ""),
    }


def batch_update_ai_count(req: BatchAiCountRequest) -> dict[str, Any]:
    ids = resolve_batch_ids(req, retry=True)
    count = clamp_ai_count(req.count)
    results = [update_task_ai_count(book_id, count) for book_id in ids]
    updated = sum(1 for item in results if item.get("ok"))
    failed = len(results) - updated
    return {
        "requested": len(ids),
        "updated": updated,
        "failed": failed,
        "count": count,
        "results": results,
    }


CLASSIFY_RETRY_STATUSES = {"failed", "waiting_ai_config", "waiting_ai_service", "waiting_classify", "waiting_reclassify"}
CLASSIFY_META_KEYS = (
    "style",
    "style_source",
    "gender",
    "gender_source",
    "classify_status",
    "classify_error",
    "classify_confidence",
    "classify_reason",
    "classifier_model",
)


def classification_auto_recovery_enabled(meta: dict[str, Any]) -> bool:
    """All incomplete tasks recover unless an explicit manual-only flag exists."""
    return meta.get("classification_auto_recovery") is not False


def meta_needs_classify(meta: dict[str, Any]) -> bool:
    return (
        not clean_cell(meta.get("style"))
        or not clean_cell(meta.get("gender"))
        or clean_cell(meta.get("classify_status")) in CLASSIFY_RETRY_STATUSES
    )


def classify_row_from_meta(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "book_id": meta.get("book_id") or meta.get("id", ""),
        "paid_book_id": meta.get("paid_book_id", ""),
        "free_book_id": meta.get("free_book_id", ""),
        "book_name": meta.get("book_name", ""),
        "style": meta.get("style", ""),
        "gender": meta.get("gender", ""),
        "tags": meta.get("tags", ""),
        "reason": meta.get("reason", ""),
        "category": meta.get("category", "") or meta.get("bookinfo_category", ""),
        "abstract": meta.get("abstract", "") or meta.get("book_abstract", ""),
        "rating": meta.get("rating", ""),
        "source_line": meta.get("source_line", ""),
        "parse_mode": meta.get("parse_mode", ""),
        "parse_columns": meta.get("parse_columns", []),
    }


def apply_classify_row_to_meta(meta: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    for key in CLASSIFY_META_KEYS:
        if key in row:
            meta[key] = row.get(key)
    status = clean_cell(meta.get("classify_status"))
    if not meta_needs_classify(meta):
        clear_task_retry(meta, "classify")
    elif status != "waiting_ai_config":
        schedule_task_retry(meta, "classify", meta.get("classify_error") or "分类尚未完成")
        meta["queue_status"] = status or "waiting_classify"
    meta["updated_at"] = now_iso()
    write_meta(meta["book_id"], meta)
    return meta


def classify_queued_tasks(book_ids: list[str], progress: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for book_id in book_ids:
        meta = read_meta(book_id)
        if meta and not task_schedule_not_due(meta) and meta_needs_classify(meta):
            rows.append(classify_row_from_meta(meta))
    if not rows:
        return {"requested": 0, "classified": 0, "failed": 0, "errors": []}

    updated_rows, errors = classify_missing_rows(rows)
    by_id = {safe_book_id(row.get("book_id")): row for row in updated_rows if safe_book_id(row.get("book_id"))}
    classified = 0
    failed = 0
    for book_id in book_ids:
        row = by_id.get(book_id)
        if not row:
            continue
        meta = read_meta(book_id)
        if not meta:
            continue
        meta = apply_classify_row_to_meta(meta, row)
        status = clean_cell(meta.get("classify_status"))
        if status == "classified" or (clean_cell(meta.get("style")) and clean_cell(meta.get("gender"))):
            classified += 1
        else:
            failed += 1
        append_log(book_id, "classify_queued", {"status": status, "style": meta.get("style", ""), "gender": meta.get("gender", "")})
        if progress:
            progress(
                {
                    "type": "classify",
                    "status": status or "failed",
                    "book_id": book_id,
                    "message": f"{book_id} 队列分类：{status or 'failed'}；风格 {meta.get('style') or '-'}，男女频 {meta.get('gender') or '-'}。",
                }
            )
    return {"requested": len(rows), "classified": classified, "failed": failed, "errors": errors}


def retry_classify_meta(meta: dict[str, Any]) -> dict[str, Any]:
    require_task_schedule_due(meta)
    if meta.get("style") and meta.get("gender"):
        if clean_cell(meta.get("classify_status")) in CLASSIFY_RETRY_STATUSES:
            meta["classify_status"] = "input_ready"
            meta["classify_error"] = ""
            meta["updated_at"] = now_iso()
            write_meta(meta["book_id"], meta)
            append_log(meta["book_id"], "classify_retry_skipped", {"reason": "style_and_gender_exist"})
        return meta
    row = classify_row_from_meta(meta)
    rows, _errors = classify_missing_rows([row])
    updated = rows[0] if rows else row
    meta = apply_classify_row_to_meta(meta, updated)
    append_log(meta["book_id"], "classify_retried", {"status": meta.get("classify_status", "")})
    return meta


RETRY_AI_STATUSES = {
    "failed",
    "partial",
    "waiting_classify",
    "waiting_sensitive_ai",
    "waiting_original",
    "waiting_generate",
    "waiting_ai_config",
    "waiting_ai_service",
}


def task_retry_lock(book_id: str) -> threading.Lock:
    with TASK_RETRY_LOCKS_LOCK:
        lock = TASK_RETRY_LOCKS.get(book_id)
        if lock is None:
            lock = threading.Lock()
            TASK_RETRY_LOCKS[book_id] = lock
        return lock


def task_processing_cross_process_lock(book_id: str) -> CrossProcessFileLock:
    """Serialize every mutating task worker across both server processes."""
    normalized = safe_book_id(book_id)
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]
    return CrossProcessFileLock(f"task_processing_{digest}")


def retry_version_list(value: Any) -> list[str]:
    """Normalize an optional version list without defaulting an empty list to ai1."""
    raw = value if isinstance(value, list) else re.split(r"[\s,，、|/]+", str(value or ""))
    result: list[str] = []
    for item in raw:
        version = normalize_submit_version(item)
        if version and version not in result:
            result.append(version)
    return result


def task_ai_retry_needed(book_id: str, meta: dict[str, Any]) -> bool:
    if clean_cell(meta.get("original_status")) != "done" or not text_file_has_content(original_path(book_id)):
        return False
    ai_status = clean_cell(meta.get("ai_status"))
    if ai_status in RETRY_AI_STATUSES:
        return True
    # A completed status is only considered inconsistent when the task has
    # explicit generation metadata.  This keeps old records without an AI
    # stage from unexpectedly starting a new AI request.
    if ai_status == "done" and any(key in meta for key in ("ai_generated_count", "ai_expected_count", "ai_count")):
        return not task_ai_generation_complete(book_id, meta)
    return False


def retry_stage_state(
    book_id: str,
    meta: dict[str, Any] | None = None,
    *,
    app_cfg: dict[str, Any] | None = None,
    site_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Describe every incomplete stage before a retry mutates task state."""
    meta = meta or read_meta(book_id)
    app_cfg = app_cfg or app_config()
    site_cfg = site_cfg or site_submit_config_for_task(book_id, meta)
    original_too_short = task_original_too_short(book_id, meta, app_cfg)
    classify_pending = not original_too_short and meta_needs_classify(meta)
    sensitive_pending = not original_too_short and sensitive_ai_stage_pending(book_id, meta)
    original_pending = not original_too_short and (
        clean_cell(meta.get("original_status")) != "done"
        or not text_file_has_content(original_path(book_id))
    )
    ai_pending = task_ai_retry_needed(book_id, meta)
    target_versions = task_submission_target_versions(book_id, meta, cfg=site_cfg)
    ready_versions = [
        version
        for version in target_versions
        if version in task_existing_submit_versions(book_id, meta)
    ]
    submit_summary = web_submit_summary(
        book_id,
        meta,
        expected_versions=target_versions,
        ready_versions=ready_versions,
        cfg=site_cfg,
    )
    submit_pending = [
        version
        for version in retry_version_list(submit_summary.get("site_submit_pending_versions"))
        if version in ready_versions
    ]
    waiting_generate = retry_version_list(submit_summary.get("site_submit_waiting_generate_versions"))
    failed_versions = retry_version_list(submit_summary.get("site_submit_failed_versions"))
    processing_pending = []
    if classify_pending:
        processing_pending.append("classify")
    if sensitive_pending:
        processing_pending.append("sensitive_ai")
    if original_pending and not sensitive_pending:
        processing_pending.append("original")
    if ai_pending:
        processing_pending.append("ai")
    pending_versions = list(dict.fromkeys(submit_pending + failed_versions + waiting_generate))
    retryable = bool(processing_pending or pending_versions)
    return {
        "book_id": book_id,
        "classify_pending": classify_pending,
        "sensitive_pending": sensitive_pending,
        "original_pending": original_pending,
        "ai_pending": ai_pending,
        "processing_pending": processing_pending,
        "target_versions": target_versions,
        "ready_versions": ready_versions,
        "done_versions": retry_version_list(submit_summary.get("site_submit_done_versions")),
        "submit_pending": submit_pending,
        "pending_versions": pending_versions,
        "waiting_generate_versions": waiting_generate,
        "failed_versions": failed_versions,
        "site_submit_status": clean_cell(submit_summary.get("site_submit_status")),
        "site_submit_error": clean_cell(submit_summary.get("site_submit_error")),
        "retryable": retryable,
    }


def finalize_retry_meta(book_id: str, state: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    """Keep top-level task status aligned with the remaining real stages."""
    pending_versions = retry_version_list(state.get("pending_versions"))
    processing_pending = list(dict.fromkeys(clean_cell(item) for item in state.get("processing_pending") or [] if clean_cell(item)))
    failed_versions = retry_version_list(state.get("failed_versions"))
    processing_failed = any(
        clean_cell(meta.get(key)) in {"failed", "process_failed", "original_process_failed"}
        for key in ("classify_status", "original_status", "ai_status", "sensitive_status")
    )
    if not processing_pending and not pending_versions and not failed_versions and not processing_failed:
        meta["status"] = "retry_done"
        meta["queue_status"] = "done"
        meta["queue_finished_at"] = now_iso()
        meta["error"] = ""
    elif processing_pending:
        if task_fetch_retry_waiting(meta):
            meta["queue_status"] = "fetch_retry_waiting"
            meta["status"] = "original_fetch_retry_waiting"
            meta.pop("queue_started_at", None)
            meta["updated_at"] = now_iso()
            write_meta(book_id, meta)
            return meta
        process_failed = clean_cell(meta.get("original_status")) in {"process_failed", "original_process_failed"}
        meta["queue_status"] = (
            "waiting_ai_service"
            if meta.get("manual_ai_retry_required") is True
            else ("failed" if process_failed else "pending")
        )
        meta["status"] = "failed" if processing_failed else "partial"
    else:
        meta["queue_status"] = "pending"
        meta["status"] = "failed" if failed_versions or processing_failed else "partial"
    meta.pop("queue_started_at", None)
    meta["updated_at"] = now_iso()
    write_meta(book_id, meta)
    return meta


def retry_task(book_id: str) -> dict[str, Any]:
    book_id = safe_book_id(book_id)
    meta = read_meta(book_id)
    if not meta:
        raise ValueError("任务不存在")
    lock = task_retry_lock(book_id)
    if not lock.acquire(blocking=False):
        raise ProcessBusyError(f"任务 {book_id} 正在重试")
    process_lock = task_processing_cross_process_lock(book_id)
    lease_id = ""
    try:
        if not process_lock.acquire(timeout=0):
            raise ProcessBusyError(f"任务 {book_id} 正在由其他进程处理")
        meta = read_meta(book_id)
        if not meta:
            raise ValueError("任务不存在")
        require_task_schedule_due(meta)
        app_cfg = app_config()
        site_cfg = site_submit_config_for_task(book_id, meta)
        before = retry_stage_state(book_id, meta, app_cfg=app_cfg, site_cfg=site_cfg)
        append_log(book_id, "task_retry_started", {"stages": before})
        if not before.get("retryable"):
            append_log(book_id, "task_retry_skipped", {"reason": "no_retryable_stage"})
            append_log(book_id, "task_retry_finished", {"status": meta.get("status", ""), "action": "no_retryable_stage"})
            meta["_retry_result"] = {
                "action": "no_retryable_stage",
                "ok": True,
                "requeued": False,
                "submitted_versions": [],
                "pending_versions": [],
                "failed_versions": [],
                "error": "",
            }
            return meta

        # An explicit “retry selected” action releases the manual hold and
        # starts a fresh request cycle immediately.  Any new exhausted service
        # failure will put the hold back without affecting other accounts.
        if release_ai_manual_retry_hold(meta):
            meta["updated_at"] = now_iso()
            write_meta(book_id, meta)
        lease_id = start_task_processing_lease(book_id, app_cfg)
        meta = read_meta(book_id) or meta
        meta["status"] = "retrying"
        meta["queue_status"] = "pending"
        meta["queue_started_at"] = now_iso()
        meta["first_processing_started_at"] = clean_cell(meta.get("first_processing_started_at")) or meta["queue_started_at"]
        meta["last_processing_started_at"] = meta["queue_started_at"]
        meta["updated_at"] = now_iso()
        meta["error"] = ""
        write_meta(book_id, meta)
        before_done = set(before.get("done_versions") or [])
        submission_result: dict[str, Any] = {}
        try:
            if before.get("classify_pending"):
                touch_task_processing_lease(book_id, lease_id, app_cfg)
                meta = retry_classify_meta(meta)
            meta = read_meta(book_id)
            if not meta_needs_classify(meta):
                if sensitive_ai_stage_pending(book_id, meta):
                    touch_task_processing_lease(book_id, lease_id, app_cfg)
                    meta = process_waiting_sensitive_ai_for_task(book_id, meta, app_cfg)
                meta = read_meta(book_id)
                if (
                    clean_cell(meta.get("original_status")) != "done"
                    or not text_file_has_content(original_path(book_id))
                ) and not sensitive_ai_stage_pending(book_id, meta):
                    touch_task_processing_lease(book_id, lease_id, app_cfg)
                    meta = fetch_original_for_task(book_id)
                meta = read_meta(book_id)
                if task_ai_retry_needed(book_id, meta):
                    touch_task_processing_lease(book_id, lease_id, app_cfg)
                    meta = generate_ai_for_task(book_id, task_expected_ai_count(meta), missing_only=True)

            meta = read_meta(book_id)
            after_processing = retry_stage_state(book_id, meta, app_cfg=app_cfg, site_cfg=site_cfg)
            if not after_processing.get("processing_pending") and (
                after_processing.get("submit_pending") or after_processing.get("failed_versions")
            ):
                touch_task_processing_lease(book_id, lease_id, app_cfg)
                submission_result = submit_ready_tasks_batch(
                    [book_id],
                    cfg=site_cfg,
                    force=False,
                    require_ai_complete=True,
                    reason="selected_retry",
                )
            meta = read_meta(book_id)
            final_state = retry_stage_state(book_id, meta, app_cfg=app_cfg, site_cfg=site_cfg)
            submitted_versions = [
                version
                for version in final_state.get("done_versions") or []
                if version not in before_done
            ]
            final_meta = finalize_retry_meta(book_id, final_state, meta)
            processing_failed = any(
                clean_cell(final_meta.get(key)) in {"failed", "process_failed", "original_process_failed"}
                for key in ("classify_status", "original_status", "ai_status", "sensitive_status")
            )
            retry_result = {
                "action": "completed" if not final_state.get("retryable") else "resumed",
                "ok": not bool(final_state.get("failed_versions")) and not processing_failed,
                "requeued": bool(final_state.get("retryable")),
                "submitted_versions": submitted_versions,
                "pending_versions": final_state.get("pending_versions") or [],
                "failed_versions": final_state.get("failed_versions") or [],
                "processing_stages": final_state.get("processing_pending") or [],
                "submission_run_id": clean_cell(submission_result.get("submission_run_id")),
                "error": final_state.get("site_submit_error", "") or clean_cell(final_meta.get("error")),
            }
            if lease_id:
                clear_task_processing_lease(book_id, lease_id)
                lease_id = ""
                final_meta = read_meta(book_id) or final_meta
            final_meta["_retry_result"] = retry_result
            append_log(book_id, "task_retry_finished", {"status": final_meta.get("status", ""), **retry_result})
            return final_meta
        except Exception as exc:
            meta = read_meta(book_id) or meta
            meta["status"] = "failed"
            meta["queue_status"] = "failed"
            meta.pop("queue_started_at", None)
            meta["error"] = str(exc)
            meta["updated_at"] = now_iso()
            write_meta(book_id, meta)
            append_log(book_id, "task_retry_failed", {"error": str(exc)})
            raise
    finally:
        if lease_id:
            clear_task_processing_lease(book_id, lease_id)
        process_lock.release()
        lock.release()


def batch_retry_tasks(req: TaskBatchRequest) -> dict[str, Any]:
    ids = resolve_batch_ids(req, retry=True)
    results = []
    retried = 0
    failed = 0
    no_op = 0
    requeued = 0
    submitted_count = 0
    pending_count = 0
    for book_id in ids:
        try:
            meta = run_in_task_access_context(book_id, retry_task, book_id)
            retry_result = dict(meta.pop("_retry_result", {}) or {})
            action = clean_cell(retry_result.get("action")) or "completed"
            if action == "no_retryable_stage":
                no_op += 1
            else:
                retried += 1
            if retry_result.get("requeued"):
                requeued += 1
            submitted_count += len(retry_version_list(retry_result.get("submitted_versions")))
            pending_count += len(retry_version_list(retry_result.get("pending_versions")))
            is_ok = retry_result.get("ok", True) is not False
            if not is_ok:
                failed += 1
            results.append({
                "id": book_id,
                "ok": is_ok,
                "status": meta.get("status", ""),
                "action": action,
                "requeued": bool(retry_result.get("requeued")),
                "submitted_versions": retry_result.get("submitted_versions") or [],
                "pending_versions": retry_result.get("pending_versions") or [],
                "failed_versions": retry_result.get("failed_versions") or [],
                "processing_stages": retry_result.get("processing_stages") or [],
                "error": retry_result.get("error", "") or meta.get("error", ""),
            })
        except Exception as exc:
            detail = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
            status = "scheduled_waiting" if isinstance(exc, HTTPException) and exc.status_code == 409 else "failed"
            results.append({"id": book_id, "ok": False, "status": status, "action": "failed", "error": detail})
            failed += 1
    return {
        "requested": len(ids),
        "retried": retried,
        "failed": failed,
        "no_op": no_op,
        "requeued": requeued,
        "submitted_count": submitted_count,
        "pending_count": pending_count,
        "results": results,
    }


def apply_smart_layout_to_task(book_id: str, scope: str = "both", cfg_snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
    """Reformat existing files without re-running AI or independent rules."""
    book_id = safe_book_id(book_id)
    meta = read_meta(book_id)
    if task_schedule_not_due(meta):
        return {"id": book_id, "ok": False, "skipped": True, "error": "定时尚未到达，请等待到点或先取消定时。"}
    if not book_id or not meta:
        raise ValueError("任务不存在")
    scope = clean_cell(scope) if clean_cell(scope) in {"both", "original", "ai"} else "both"
    owner_type, owner_id = task_owner_from_meta(meta)
    owner_key = site_submit_owner_key(owner_type, owner_id)
    locks = [CrossProcessFileLock(f"process_{owner_key}"), CrossProcessFileLock(f"site_submit_{owner_key}"), task_processing_cross_process_lock(book_id)]
    held: list[CrossProcessFileLock] = []
    try:
        for lock in locks:
            if not lock.acquire(timeout=0):
                return {"id": book_id, "ok": False, "skipped": True, "error": "任务或账号正在处理，稍后重试"}
            held.append(lock)
        meta = read_meta(book_id)
        if not meta:
            raise ValueError("任务不存在")
        if clean_cell(meta.get("queue_status")) == "processing" or clean_cell(meta.get("queue_lease_id")):
            return {"id": book_id, "ok": False, "skipped": True, "error": "任务正在处理，稍后重试"}
        cfg = cfg_snapshot or app_config()
        versions: list[tuple[str, Path]] = []
        if scope in {"both", "original"} and original_path(book_id).is_file():
            versions.append(("original", original_path(book_id)))
        if scope in {"both", "ai"}:
            for folder in sorted(AI_DIR.glob("ai*")):
                if folder.is_dir() and re.fullmatch(r"ai[1-9][0-9]*", folder.name):
                    path = folder / f"{book_id}.txt"
                    if path.is_file():
                        versions.append((folder.name, path))
        changed: list[str] = []
        errors: list[dict[str, str]] = []
        records = dict(meta.get("smart_layout_records") or {})
        validations = ai_output_validation_records(meta)
        for version, path in versions:
            try:
                current = path.read_text(encoding="utf-8")
                if not current.strip():
                    continue
                prior = validations.get(version) if version != "original" else None
                prior_matches = isinstance(prior, dict) and ai_output_validation_matches(path, prior, required_status="")
                source = layout_source_for_reapply(book_id, version, current, meta)
                formatted = apply_smart_document_text(source, cfg)
                if formatted == current:
                    continue
                if path.read_text(encoding="utf-8") != current:
                    raise RuntimeError("文案在排版期间发生变化，未覆盖")
                write_layout_text_atomic(layout_version_path(LAYOUT_BACKUP_DIR, book_id, version), current)
                record = store_layout_source(book_id, version, source, formatted, current=current)
                write_layout_text_atomic(path, formatted)
                records[version] = record
                changed.append(version)
                if version == "original":
                    meta["original_chars"] = len(formatted)
                    meta["original_processed_at"] = now_iso()
                elif prior_matches:
                    validations[version] = ai_output_file_record(
                        path, status=clean_cell(prior.get("status")) or "valid",
                        reason_code=clean_cell(prior.get("reason_code")), error=clean_cell(prior.get("error")),
                        response_hash=clean_cell(prior.get("response_hash")), preview=str(prior.get("preview") or ""),
                        normalization=prior.get("normalization"),
                    )
                else:
                    _valid, validations[version] = validate_ai_file_content(book_id, version, path, meta=meta)
            except Exception as exc:
                errors.append({"version": version, "error": str(exc)})
        if changed:
            meta["smart_layout_records"] = records
            if validations:
                meta["ai_output_validation"] = validations
            meta["rules_applied_at"] = now_iso()
            meta["updated_at"] = now_iso()
            write_meta(book_id, meta)
            append_log(book_id, "smart_layout_applied", {"versions": changed, "errors": errors})
        return {"id": book_id, "ok": not errors, "changed": changed, "errors": errors}
    finally:
        for lock in reversed(held):
            lock.release()


def apply_rules_to_task(book_id: str, scope: str = "both") -> dict[str, Any]:
    # Compatibility entry point: the old fixed-position rule pass has been
    # replaced by the same protected layout used by the background job.
    result = apply_smart_layout_to_task(book_id, scope)
    changed = list(result.get("changed") or [])
    return {**result, "original": "original" in changed, "ai_files": sum(item.startswith("ai") for item in changed)}


def restore_layout_version(book_id: str, version: str) -> dict[str, Any]:
    """Restore one saved version without running rules or submitting it."""
    book_id = safe_book_id(book_id)
    version = clean_cell(version)
    if not book_id or not re.fullmatch(r"(?:original|ai[1-9][0-9]*)", version):
        raise ValueError("任务或文案版本无效")
    meta = require_task_visible(book_id)
    require_task_schedule_due(meta)
    owner_type, owner_id = task_owner_from_meta(meta)
    owner_key = site_submit_owner_key(owner_type, owner_id)
    locks = [CrossProcessFileLock(f"process_{owner_key}"), CrossProcessFileLock(f"site_submit_{owner_key}"), task_processing_cross_process_lock(book_id)]
    held: list[CrossProcessFileLock] = []
    try:
        for lock in locks:
            if not lock.acquire(timeout=0):
                raise HTTPException(status_code=409, detail="任务或账号正在处理，请稍后再试")
            held.append(lock)
        meta = require_task_visible(book_id)
        if clean_cell(meta.get("queue_status")) == "processing" or clean_cell(meta.get("queue_lease_id")):
            raise HTTPException(status_code=409, detail="任务正在处理，请稍后再试")
        backup = layout_version_path(LAYOUT_BACKUP_DIR, book_id, version)
        saved = layout_recovery_path(book_id, version, meta)
        if saved is None:
            raise ValueError("没有与当前文案匹配的排版备份")
        restored = saved.read_text(encoding="utf-8")
        target = original_path(book_id) if version == "original" else ai_path(book_id, int(version[2:]))
        if target.is_file():
            current = target.read_text(encoding="utf-8")
            before_restore = backup.with_name(f"{book_id}.before_restore.txt")
            write_layout_text_atomic(before_restore, current)
        write_layout_text_atomic(target, restored)
        records = dict(meta.get("smart_layout_records") or {})
        records.pop(version, None)
        meta["smart_layout_records"] = records
        if version == "original":
            meta["original_chars"] = len(restored)
            meta["original_processed_at"] = now_iso()
        else:
            validations = ai_output_validation_records(meta)
            _valid, validations[version] = validate_ai_file_content(book_id, version, target, meta=meta)
            meta["ai_output_validation"] = validations
        meta["updated_at"] = now_iso()
        write_meta(book_id, meta)
        append_log(book_id, "smart_layout_restored", {"version": version})
        return {"id": book_id, "version": version}
    finally:
        for lock in reversed(held):
            lock.release()


def restore_original_from_backup(book_id: str) -> dict[str, Any]:
    book_id = safe_book_id(book_id)
    if not book_id:
        raise ValueError("ID无效")
    meta = read_meta(book_id)
    if not meta:
        raise ValueError("任务不存在")
    require_task_schedule_due(meta)
    backup_path = original_raw_path(book_id)
    if not backup_path.exists():
        raise ValueError("没有可恢复的原文备份")
    raw_text = backup_path.read_text(encoding="utf-8")
    processed, sensitive_info = process_original_text(book_id, raw_text, meta, app_config())
    original_path(book_id).parent.mkdir(parents=True, exist_ok=True)
    write_layout_text_atomic(original_path(book_id), processed)
    meta["original_status"] = "done"
    meta["status"] = "original_restored"
    if meta.get("ai_status") == "waiting_original":
        meta["ai_status"] = "waiting_generate"
    meta["original_chars"] = len(processed)
    meta["original_raw_chars"] = len(raw_text)
    meta["sensitive_mode"] = sensitive_info.get("mode", "")
    meta["sensitive_status"] = sensitive_info.get("status", "")
    meta["sensitive_hit_count"] = sensitive_info.get("hit_count", 0)
    meta["sensitive_fixed_count"] = sensitive_info.get("fixed_count", 0)
    meta["sensitive_failed_count"] = sensitive_info.get("failed_count", 0)
    meta["sensitive_model"] = sensitive_info.get("model", "")
    meta["original_restored_at"] = now_iso()
    meta["original_processed_at"] = now_iso()
    meta["updated_at"] = now_iso()
    meta["error"] = ""
    write_meta(book_id, meta)
    append_log(book_id, "original_restored_from_backup", {"raw_chars": len(raw_text), "chars": len(processed), "sensitive": sensitive_info})
    return meta


def batch_apply_rules(req: ApplyRulesRequest) -> dict[str, Any]:
    return start_smart_layout_job(req)


def layout_job_path(job_id: str) -> Path:
    if not re.fullmatch(r"layout_[0-9a-f]{32}", clean_cell(job_id)):
        raise ValueError("排版任务编号无效")
    return LAYOUT_JOB_DIR / f"{job_id}.json"


def layout_job_public(job: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "status", "requested", "processed", "applied", "skipped", "failed", "errors", "started_at", "finished_at", "cancel_requested")
    return {key: job.get(key) for key in keys}


def write_layout_job(job: dict[str, Any]) -> None:
    job_id = clean_cell(job.get("id"))
    path = layout_job_path(job_id)
    with LAYOUT_JOB_LOCK:
        lock = CrossProcessFileLock(f"layout_state_{job_id}")
        if not lock.acquire(timeout=5):
            raise RuntimeError("排版进度暂时繁忙，请稍后重试")
        try:
            previous = read_json(path, {}) or {}
            if isinstance(previous, dict) and previous.get("cancel_requested") is True:
                job["cancel_requested"] = True
            write_layout_text_atomic(path, json.dumps(job, ensure_ascii=False))
        finally:
            lock.release()


def require_layout_job(job_id: str) -> dict[str, Any]:
    try:
        job = read_json(layout_job_path(job_id), {}) or {}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="排版任务不存在") from exc
    owner_type, owner_id = current_owner_type_and_id()
    if not isinstance(job, dict) or not job:
        raise HTTPException(status_code=404, detail="排版任务不存在")
    if (clean_cell(job.get("owner_type")), clean_cell(job.get("owner_id"))) != (owner_type, owner_id):
        raise HTTPException(status_code=403, detail="无权访问该排版任务")
    return job


def _run_layout_job(job: dict[str, Any], context: dict[str, Any], owner_lock: CrossProcessFileLock, event: threading.Event) -> None:
    token = CURRENT_ACCESS_CONTEXT.set(context)
    acquired_slot = False
    try:
        while not event.is_set() and not job.get("cancel_requested"):
            if LAYOUT_JOB_SLOTS.acquire(timeout=0.25):
                acquired_slot = True
                break
        if not acquired_slot:
            job["status"] = "cancelled"
            return
        job["status"] = "running"
        write_layout_job(job)
        ids = list(job.get("ids") or [])
        cfg = {"layout": dict(job.get("layout") or {})}
        last_checkpoint = time.monotonic()
        for index in range(int(job.get("processed") or 0), len(ids)):
            if event.is_set() or job.get("cancel_requested"):
                job["status"] = "cancelled"
                break
            book_id = safe_book_id(ids[index])
            try:
                meta = read_meta(book_id)
                if not meta or not task_visible_to_current(meta):
                    result = {"id": book_id, "ok": False, "skipped": True, "error": "任务不存在或不可访问"}
                else:
                    result = apply_smart_layout_to_task(book_id, clean_cell(job.get("scope")) or "both", cfg)
                if result.get("skipped"):
                    job["skipped"] = int(job.get("skipped") or 0) + 1
                elif result.get("ok"):
                    job["applied"] = int(job.get("applied") or 0) + 1
                else:
                    job["failed"] = int(job.get("failed") or 0) + 1
                if not result.get("ok") and len(job.setdefault("errors", [])) < 50:
                    job["errors"].append({"id": book_id, "error": clean_cell(result.get("error")) or str(result.get("errors") or "排版失败")})
            except Exception as exc:
                job["failed"] = int(job.get("failed") or 0) + 1
                if len(job.setdefault("errors", [])) < 50:
                    job["errors"].append({"id": book_id, "error": str(exc)})
            job["processed"] = index + 1
            if job["processed"] % 10 == 0 or time.monotonic() - last_checkpoint >= 1.0:
                write_layout_job(job)
                last_checkpoint = time.monotonic()
                time.sleep(0.01)
        else:
            job["status"] = "done"
    except Exception as exc:
        job["status"] = "failed"
        job.setdefault("errors", []).append({"id": "", "error": str(exc)})
    finally:
        job["finished_at"] = now_iso()
        try:
            write_layout_job(job)
        except Exception:
            pass
        if acquired_slot:
            LAYOUT_JOB_SLOTS.release()
        owner_lock.release()
        with LAYOUT_JOB_LOCK:
            LAYOUT_JOB_EVENTS.pop(clean_cell(job.get("id")), None)
        CURRENT_ACCESS_CONTEXT.reset(token)


def _launch_layout_job(job: dict[str, Any], context: dict[str, Any], owner_lock: CrossProcessFileLock) -> None:
    event = threading.Event()
    if job.get("cancel_requested"):
        event.set()
    with LAYOUT_JOB_LOCK:
        LAYOUT_JOB_EVENTS[clean_cell(job.get("id"))] = event
    try:
        threading.Thread(target=_run_layout_job, args=(job, context, owner_lock, event), daemon=True).start()
    except Exception:
        with LAYOUT_JOB_LOCK:
            LAYOUT_JOB_EVENTS.pop(clean_cell(job.get("id")), None)
        owner_lock.release()
        raise


def start_smart_layout_job(req: ApplyRulesRequest) -> dict[str, Any]:
    require_startup_recovery_ready()
    mode = clean_cell(req.mode) or "selected"
    if mode not in {"selected", "all"}:
        raise HTTPException(status_code=400, detail="排版范围无效")
    scope = clean_cell(req.scope) if clean_cell(req.scope) in {"both", "original", "ai"} else "both"
    owner_type, owner_id = current_owner_type_and_id()
    owner_key = site_submit_owner_key(owner_type, owner_id)
    request_id = clean_cell(req.request_id) or secrets.token_hex(16)
    job_id = "layout_" + hashlib.sha256((owner_key + "|" + request_id).encode("utf-8")).hexdigest()[:32]
    fingerprint = hashlib.sha256(json.dumps({"mode": mode, "scope": scope, "ids": req.ids}, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    previous = read_json(layout_job_path(job_id), {}) or {}
    if isinstance(previous, dict) and previous:
        if previous.get("fingerprint") != fingerprint:
            raise HTTPException(status_code=409, detail="同一排版请求对应不同内容，请重新提交")
        return layout_job_public(require_layout_job(job_id))
    owner_lock = CrossProcessFileLock(f"layout_job_{owner_key}")
    if not owner_lock.acquire(timeout=0):
        raise HTTPException(status_code=409, detail="当前账号已有排版任务正在处理")
    try:
        previous = read_json(layout_job_path(job_id), {}) or {}
        if isinstance(previous, dict) and previous:
            if previous.get("fingerprint") != fingerprint:
                raise HTTPException(status_code=409, detail="同一排版请求对应不同内容，请重新提交")
            owner_lock.release()
            return layout_job_public(require_layout_job(job_id))
        visible_rows = [book_id for book_id, _meta, _mtime in visible_task_meta_index_records()]
        visible = set(visible_rows)
        ids = visible_rows if mode == "all" else list(dict.fromkeys(safe_book_id(item) for item in req.ids if safe_book_id(item) in visible))
        context = current_access_context()
        context = {key: context.get(key) for key in ("mode", "owner_type", "owner_id", "user_id", "username", "is_local_admin") if key in context}
        job = {
            "id": job_id, "fingerprint": fingerprint, "owner_type": owner_type, "owner_id": owner_id,
            "context": context, "status": "queued", "scope": scope, "ids": ids,
            "layout": copy.deepcopy(dict(app_config().get("layout") or {})),
            "requested": len(ids), "processed": 0, "applied": 0, "skipped": 0, "failed": 0,
            "errors": [], "started_at": now_iso(), "finished_at": "", "cancel_requested": False,
        }
        write_layout_job(job)
        _launch_layout_job(job, context, owner_lock)
        return layout_job_public(job)
    except Exception:
        owner_lock.release()
        raise


def recover_layout_jobs() -> None:
    STARTUP_RECOVERY_DONE.wait()
    if not LAYOUT_JOB_DIR.is_dir():
        return
    for path in LAYOUT_JOB_DIR.glob("layout_*.json"):
        job = read_json(path, {}) or {}
        if not isinstance(job, dict) or clean_cell(job.get("status")) not in {"queued", "running"}:
            continue
        if not re.fullmatch(r"layout_[0-9a-f]{32}", clean_cell(job.get("id"))):
            continue
        owner_type, owner_id = clean_cell(job.get("owner_type")), clean_cell(job.get("owner_id"))
        context = dict(job.get("context") or {})
        if (clean_cell(context.get("owner_type")), clean_cell(context.get("owner_id"))) != (owner_type, owner_id):
            continue
        if owner_type == OWNER_USER:
            account = find_account(user_id=owner_id) or {}
            if not account or account.get("enabled", True) is False:
                job["status"] = "cancelled"
                job["finished_at"] = now_iso()
                write_layout_job(job)
                continue
        owner_key = site_submit_owner_key(owner_type, owner_id)
        owner_lock = CrossProcessFileLock(f"layout_job_{owner_key}")
        if not owner_lock.acquire(timeout=0):
            continue
        try:
            _launch_layout_job(job, context, owner_lock)
        except Exception:
            owner_lock.release()


def web_platform_id(meta: dict[str, Any]) -> str:
    platform_id = clean_cell(meta.get("platform_id"))
    if platform_id:
        return platform_id
    platform_name = clean_cell(meta.get("platform_name"))
    for item in platforms():
        if clean_cell(item.get("name")) == platform_name:
            return clean_cell(item.get("id"))
    return ""


def web_gender_pair(value: Any) -> tuple[str, str]:
    text = clean_cell(value)
    if text in WEB_GENDER_NAME_TO_VALUE:
        value_id = WEB_GENDER_NAME_TO_VALUE[text]
        return WEB_GENDER_VALUE_TO_NAME.get(value_id, text), value_id
    if text in WEB_GENDER_VALUE_TO_NAME:
        return WEB_GENDER_VALUE_TO_NAME[text], text
    if "男" in text:
        return "男", "1"
    if "女" in text:
        return "女", "2"
    return text, ""


def web_style_value(style: str, cfg: dict[str, Any]) -> str:
    style_text = clean_cell(style)
    if not style_text:
        return ""
    for item in normalize_items(cfg.get("style_catalog")):
        if not isinstance(item, dict):
            continue
        if clean_cell(item.get("name") or item.get("style")) == style_text:
            return clean_cell(item.get("value") or item.get("style_value"))
    for item in normalize_items(cfg.get("upload_profiles")):
        if not isinstance(item, dict):
            continue
        if clean_cell(item.get("style")) == style_text and clean_cell(item.get("style_value")):
            return clean_cell(item.get("style_value"))
    return ""


def submit_version_path(book_id: str, version: str) -> Path:
    version = normalize_submit_version(version)
    if version == "original":
        return original_path(book_id)
    match = re.fullmatch(r"ai(\d+)", version or "")
    if match:
        return ai_path(book_id, int(match.group(1)))
    return AI_DIR / version / f"{book_id}.txt"


def text_file_has_content(path: Path, min_size: int = 1) -> bool:
    try:
        return path.exists() and path.is_file() and path.stat().st_size >= max(1, int(min_size or 1))
    except OSError:
        return False


def validate_ai_version_for_submit(
    book_id: str,
    version: str,
    path: Path,
    meta: dict[str, Any],
) -> tuple[bool, dict[str, Any], bool]:
    """Validate one unconfirmed AI file only when it enters submit flow."""
    if site_submit_history_has_confirmed(book_id, version, meta=meta):
        return True, {}, False
    records = ai_output_validation_records(meta)
    current = records.get(version)
    if ai_output_validation_matches(path, current, required_status="valid"):
        return True, dict(current), False
    if ai_output_validation_matches(path, current, required_status="rejected"):
        return False, dict(current), False
    valid, record = validate_ai_file_content(book_id, version, path, meta=meta)
    records[version] = record
    meta["ai_output_validation"] = records
    return valid, record, True


def mark_ai_version_waiting_regeneration(
    book_id: str,
    version: str,
    meta: dict[str, Any],
    record: dict[str, Any],
) -> dict[str, Any]:
    error = clean_cell(record.get("error")) or "AI文案包含异常系统返回，已阻止提交并等待重新生成"
    retry_state = dict(task_retry_schedule(meta).get("rewrite") or {})
    if not retry_state:
        retry_state = schedule_task_retry(meta, "rewrite", error)
    retries = ai_output_retry_records(meta)
    retries[version] = {
        "status": "waiting_retry",
        "reason_code": clean_cell(record.get("reason_code")) or "ai_output_rejected",
        "error": error,
        "response_hash": clean_cell(record.get("response_hash")) or clean_cell(record.get("file_sha256")),
        "preview": str(record.get("preview") or "")[:300],
        "attempts": int((retries.get(version) or {}).get("attempts") or 0),
        "retry_count": int(retry_state.get("attempt") or 0),
        "next_retry_at": clean_cell(retry_state.get("next_retry_at")),
        "updated_at": now_iso(),
    }
    meta["ai_output_retry"] = retries
    expected_count = task_expected_ai_count(meta)
    ready_count = count_ready_ai_versions_for_generation(book_id, expected_count, meta)
    meta["ai_generated_count"] = ready_count
    meta["ai_status"] = "partial" if ready_count else "waiting_ai_service"
    meta["pipeline_status"] = "waiting_generate"
    meta["ai_error"] = error
    meta["updated_at"] = now_iso()
    return retry_state


def task_expected_ai_count(meta: dict[str, Any]) -> int:
    cfg = app_config()
    rewrite = dict(cfg.get("rewrite") or {})
    max_count = max(1, parse_int(rewrite.get("max_ai_count"), 5))
    return max(1, min(parse_int(meta.get("ai_count"), parse_int(rewrite.get("default_ai_count"), 1)), max_count))


def task_known_ai_count(book_id: str, meta: dict[str, Any] | None = None) -> int:
    """Preserve older tasks that generated/submitted more AI slots than meta.ai_count."""
    meta = meta or read_meta(book_id)
    count = task_expected_ai_count(meta)
    result = read_web_submit_result(book_id)
    versions = result.get("versions") if isinstance(result.get("versions"), dict) else {}
    for version in versions:
        match = re.fullmatch(r"ai(\d+)", clean_cell(version))
        if match and isinstance(versions.get(version), dict) and clean_cell(versions[version].get("status")) == "submitted":
            count = max(count, int(match.group(1)))
    return count


def task_existing_submit_versions(book_id: str, meta: dict[str, Any] | None = None, include_original: bool = True) -> list[str]:
    meta = meta or read_meta(book_id)
    versions: list[str] = []
    validation_records = ai_output_validation_records(meta)
    if include_original and text_file_has_content(original_path(book_id)):
        versions.append("original")
    expected = task_known_ai_count(book_id, meta)
    for index in range(1, expected + 1):
        version = f"ai{index}"
        path = ai_path(book_id, index)
        if text_file_has_content(path) and not ai_output_rejected_signature_matches(path, validation_records.get(version)):
            versions.append(version)
    return versions


def site_submit_config_for_task(book_id: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read the submit settings belonging to a task without changing request context."""
    meta = meta or read_meta(book_id)
    owner_type, owner_id = task_owner_from_meta(meta)
    if owner_type == OWNER_USER:
        raw = read_json(user_web_submit_config_path(owner_id), {}) or {}
        cfg = normalize_web_submit_config(raw if isinstance(raw, dict) else {})
        cfg["session_dir"] = user_site_submit_session_dir(owner_id)
        cfg["debug_dir"] = user_site_submit_debug_dir(owner_id)
        return cfg
    return normalize_web_submit_config(read_json(CONFIG_WEB_SUBMIT, {}) or {})


def task_submission_target_versions(
    book_id: str,
    meta: dict[str, Any] | None = None,
    *,
    cfg: dict[str, Any] | None = None,
    explicit_versions: list[str] | None = None,
) -> list[str]:
    if explicit_versions is not None:
        return normalize_submit_versions(explicit_versions)
    settings = cfg or site_submit_config_for_task(book_id, meta)
    return normalize_submit_versions(settings.get("submit_versions"))


def task_expected_submit_versions(book_id: str, meta: dict[str, Any] | None = None, include_original: bool = True) -> list[str]:
    meta = meta or read_meta(book_id)
    versions: list[str] = []
    original_ready = text_file_has_content(original_path(book_id))
    original_done = clean_cell(meta.get("original_status")) == "done"
    if include_original and original_ready:
        versions.append("original")
    if original_ready or original_done:
        for index in range(1, task_known_ai_count(book_id, meta) + 1):
            versions.append(f"ai{index}")
    return versions


def site_submit_confirmation_counts(value: Any) -> dict[str, int | None]:
    """Extract upload counts from the structured result and legacy text."""
    text = site_upload_confirmation_text(value).lower()

    def maximum(patterns: tuple[str, ...]) -> int | None:
        matches: list[int] = []
        for pattern in patterns:
            matches.extend(int(item) for item in re.findall(pattern, text))
        return max(matches) if matches else None

    requested = maximum(
        (
            r"\brequested_count\s*[:=]\s*(\d+)\b",
            r"\bfile_count\s*[:=]\s*(\d+)\b",
            r"\bfiles_count\s*[:=]\s*(\d+)\b",
        )
    )
    success = maximum((r"\bsuccess_count\s*[:=]\s*(\d+)\b", r"\bsuccess\s+count\s+(\d+)\b"))
    failed = maximum((r"\bfailed_count\s*[:=]\s*(\d+)\b", r"\bfailed\s+count\s+(\d+)\b"))
    return {"requested_count": requested, "success_count": success, "failed_count": failed}


def site_submit_new_result_complete(value: Any, requested_count: int | None = None) -> bool:
    """Validate only new-rule records; legacy records remain untouched."""
    if not isinstance(value, dict):
        return False
    if clean_cell(value.get("submission_rule_version")) != SITE_SUBMIT_RULE_VERSION:
        return False
    counts = site_submit_confirmation_counts(value)
    requested = parse_int(value.get("requested_count"), 0)
    requested = requested or parse_int(counts.get("requested_count"), 0) or parse_int(requested_count, 0)
    success = value.get("success_count")
    if success is None:
        success = counts.get("success_count")
    else:
        success = parse_int(success, -1)
    failed = value.get("failed_count")
    if failed is None:
        failed = counts.get("failed_count")
    else:
        failed = parse_int(failed, -1)
    if requested <= 0 or value.get("partial_acceptance") is True:
        return False
    if failed is not None and failed > 0:
        return False
    # A single-file upload can still use the site's old boolean-only response.
    if success is None:
        return requested == 1
    return success == requested


def site_submit_version_confirmed(current: Any) -> bool:
    if not isinstance(current, dict):
        return False
    if clean_cell(current.get("status")) != "submitted":
        return False
    if clean_cell(current.get("submission_rule_version")) == SITE_SUBMIT_RULE_VERSION:
        if not site_submit_new_result_complete(current):
            return False
    if current.get("site_confirmed") is True or current.get("confirmed") is True:
        return True
    # Older successful records were written before the explicit confirmation
    # flags were persisted. A submitted version with no error is authoritative
    # and must not be shown as failed or queued for another upload.
    if clean_cell(current.get("status")) == "submitted" and not clean_cell(current.get("error")):
        confirmation = current.get("confirmation")
        if not isinstance(confirmation, dict) or not confirmation:
            return True
    confirmation = current.get("confirmation")
    if isinstance(confirmation, dict):
        if confirmation.get("confirmed") is True and confirmation.get("success") is not False:
            return True
        if site_upload_confirmation_status(confirmation) == "success":
            return True
        return False
    if site_upload_confirmation_status(current) == "success":
        return True
    return False


def site_upload_confirmation_text(value: Any) -> str:
    parts: list[str] = []

    def walk(item: Any) -> None:
        if len(parts) >= 80:
            return
        if isinstance(item, dict):
            for key, sub_value in item.items():
                parts.append(clean_cell(key))
                walk(sub_value)
        elif isinstance(item, list):
            for sub_value in item:
                walk(sub_value)
        elif item is not None:
            parts.append(clean_cell(item))

    walk(value)
    return " ".join(part for part in parts if part)


def site_upload_confirmation_status(value: Any) -> str:
    text = site_upload_confirmation_text(value).lower()
    if not text.strip():
        return ""
    success_true = re.search(r"\bsuccess\s*(?:[:=]|\s)\s*(true|1|yes|ok)\b", text) is not None
    success_false = re.search(r"\bsuccess\s*(?:[:=]|\s)\s*(false|0|no)\b", text) is not None
    success_counts = [int(item) for item in re.findall(r"\bsuccess\s+count\s+(\d+)\b", text)]
    failed_counts = [int(item) for item in re.findall(r"\bfailed\s+count\s+(\d+)\b", text)]
    if failed_counts and any(count > 0 for count in failed_counts):
        return "failed"
    if success_false and not success_true and not any(count > 0 for count in success_counts):
        return "failed"
    if (success_true or any(count > 0 for count in success_counts)) and (
        not failed_counts or all(count == 0 for count in failed_counts)
    ):
        return "success"
    return ""


def site_submit_unconfirmed_error(current: Any) -> str:
    if not isinstance(current, dict):
        return "网站没有确认提交成功，需重新提交。"
    return clean_cell(current.get("error")) or "网站没有确认提交成功，需重新提交。"


def submit_version_is_final(current: Any) -> bool:
    if not isinstance(current, dict):
        return False
    status = clean_cell(current.get("status"))
    if status == "submitted":
        return site_submit_version_confirmed(current)
    return False


def submit_version_file_too_small_error(current: Any) -> bool:
    if not isinstance(current, dict):
        return False
    error = clean_cell(current.get("error")).lower()
    markers = ("文件小于", "鏂囦欢灏忎簬", "file too small", "smaller than", "min_file_size")
    return any(item in error for item in markers)


def submit_version_preflight_only_error(current: Any) -> bool:
    if not isinstance(current, dict) or clean_cell(current.get("status")) != "failed":
        return False
    error = clean_cell(current.get("error")).lower()
    markers = (
        "文件小于",
        "file too small",
        "smaller than",
        "min_file_size",
        "文件不存在",
        "无法映射网站字段",
        "请选择组织归属",
        "组织不存在或已停用",
        "组织归属未能稳定选中",
        "组织归属与上传配置不一致",
        "上传配置缺少组织归属",
        "invalid organization",
        "organization not found",
    )
    return any(marker.lower() in error for marker in markers)


def site_min_file_size(cfg: dict[str, Any] | None = None) -> int:
    cfg = cfg or web_submit_config()
    return max(0, parse_int(cfg.get("min_file_size"), 3 * 1024))


def submit_version_failed_file_now_ready(book_id: str, version: str, current: Any, cfg: dict[str, Any] | None = None) -> bool:
    if not isinstance(current, dict):
        return False
    if clean_cell(current.get("status")) != "failed":
        return False
    if not submit_version_file_too_small_error(current):
        return False
    path = submit_version_path(book_id, version)
    min_size = site_min_file_size(cfg)
    try:
        return path.exists() and path.is_file() and path.stat().st_size >= max(1, min_size)
    except OSError:
        return False


def task_generated_ai_versions(book_id: str, meta: dict[str, Any] | None = None) -> list[str]:
    return [version for version in task_existing_submit_versions(book_id, meta, include_original=False) if version.startswith("ai")]


def task_missing_ai_versions(book_id: str, meta: dict[str, Any] | None = None) -> list[str]:
    meta = meta or read_meta(book_id)
    existing = set(task_generated_ai_versions(book_id, meta))
    return [f"ai{index}" for index in range(1, task_expected_ai_count(meta) + 1) if f"ai{index}" not in existing]


def task_ai_generation_complete(book_id: str, meta: dict[str, Any] | None = None) -> bool:
    meta = meta or read_meta(book_id)
    return len(task_generated_ai_versions(book_id, meta)) >= task_expected_ai_count(meta)


def task_pending_submit_versions(
    book_id: str,
    versions: list[str] | None = None,
    *,
    meta: dict[str, Any] | None = None,
    cfg: dict[str, Any] | None = None,
) -> list[str]:
    meta = meta or read_meta(book_id)
    if task_original_too_short(book_id, meta, cfg):
        return []
    available = (
        normalize_submit_versions(versions)
        if versions is not None
        else task_submission_target_versions(book_id, meta, cfg=cfg)
    )
    result = read_web_submit_result(book_id, meta)
    current_versions = result.get("versions") if isinstance(result.get("versions"), dict) else {}
    pending: list[str] = []
    for version in available:
        if site_submit_history_has_confirmed(book_id, version, cfg=cfg, meta=meta):
            continue
        if site_submit_history_has_unknown(book_id, version, cfg=cfg, meta=meta):
            continue
        current = current_versions.get(version) if isinstance(current_versions, dict) else {}
        if isinstance(current, dict) and clean_cell(current.get("status")) == "unknown":
            continue
        if submit_version_failed_file_now_ready(book_id, version, current):
            pending.append(version)
            continue
        if not submit_version_is_final(current):
            pending.append(version)
    return pending


def task_site_submit_complete(book_id: str, versions: list[str] | None = None) -> bool:
    available = versions if versions is not None else task_submission_target_versions(book_id)
    if not available:
        return False
    return not task_pending_submit_versions(book_id, available)


def select_site_profile(cfg: dict[str, Any], meta: dict[str, Any], version: str, style_value: str, gender_value: str, platform_id: str) -> dict[str, Any]:
    profiles = [dict(item) for item in normalize_items(cfg.get("upload_profiles")) if isinstance(item, dict)]
    if not profiles:
        return {}
    bindings = dict(cfg.get("profile_bindings") or {})
    wanted_name = clean_cell(bindings.get(version)) or clean_cell(cfg.get("selected_profile"))
    if wanted_name:
        for item in profiles:
            if clean_cell(item.get("name")) == wanted_name:
                return dict(item)
    for item in profiles:
        if (
            clean_cell(item.get("platform_id")) == platform_id
            and clean_cell(item.get("gender_value")) == gender_value
            and clean_cell(item.get("style_value")) == style_value
        ):
            return dict(item)
    for item in profiles:
        if clean_cell(item.get("platform_id")) == platform_id and clean_cell(item.get("gender_value")) == gender_value:
            return dict(item)
    for item in profiles:
        if str(item.get("is_default", "")).strip() in {"1", "true", "True", "yes", "Y"}:
            return dict(item)
    return dict(profiles[0])


def site_profile_organization(profile: dict[str, Any] | None) -> str:
    profile = dict(profile or {})
    config_data = profile.get("config_data")
    if isinstance(config_data, str):
        try:
            parsed = json.loads(config_data)
            config_data = parsed if isinstance(parsed, dict) else {}
        except Exception:
            config_data = {}
    elif not isinstance(config_data, dict):
        config_data = {}
    for value in (
        profile.get("organization"),
        profile.get("organization_id"),
        config_data.get("organization"),
        config_data.get("organization_id"),
    ):
        text = clean_cell(value)
        if text:
            return text
    return ""


def apply_task_overrides_to_profile(profile: dict[str, Any], meta: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    platform_id = web_platform_id(meta)
    platform_name = clean_cell(meta.get("platform_name"))
    gender_name, gender_value = web_gender_pair(meta.get("gender"))
    style_name = clean_cell(meta.get("style"))
    style_value = web_style_value(style_name, cfg)
    result = dict(profile or {})
    if platform_name:
        result["platform"] = platform_name
    if platform_id:
        result["platform_id"] = platform_id
    if gender_name:
        result["gender"] = gender_name
    if gender_value:
        result["gender_value"] = gender_value
    if style_name:
        result["style"] = style_name
    if style_value:
        result["style_value"] = style_value
    result["duration"] = clean_cell(meta.get("site_duration")) or clean_cell(result.get("duration")) or clean_cell(cfg.get("default_duration")) or "不限制"
    result["tl5"] = "1" if result["duration"] == "限制" else "0"
    result["source"] = "task_final_overrides_quick_config"
    return result


def site_submit_task_payload(meta: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    task = {
        "id": source_book_id_from_task_id(meta.get("source_book_id") or meta.get("display_book_id") or meta.get("book_id") or meta.get("id")),
        "title": task_real_book_name(meta),
        "video_type": clean_cell(meta.get("platform_name")),
        "gender": clean_cell(profile.get("gender")),
        "category": clean_cell(meta.get("style")),
        "duration": clean_cell(profile.get("duration")) or "不限制",
    }
    for key in ("biaohong", "keywords"):
        if key in meta:
            task[key] = str(meta.get(key) or "")
        elif key in profile:
            task[key] = str(profile.get(key) or "")
    return task


def site_submit_upload_name(meta: dict[str, Any], book_id: str) -> str:
    """Return a filename accepted by the remote site without changing local IDs."""
    source_id = source_book_id_from_task_id(
        meta.get("source_book_id") or meta.get("display_book_id") or meta.get("book_id") or book_id
    )
    if re.fullmatch(r"\d+", source_id or "") or re.fullmatch(
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}",
        source_id or "",
    ):
        return source_id
    raise ValueError(f"任务 {book_id} 没有合法的网站书号，拒绝上传")


def site_submit_preflight_fingerprint(
    book_id: str,
    version: str,
    meta: dict[str, Any],
    cfg: dict[str, Any],
) -> dict[str, Any]:
    path = submit_version_path(book_id, version)
    try:
        size = path.stat().st_size if path.is_file() else 0
    except OSError:
        size = 0
    config_material = {
        "base_url": clean_cell(cfg.get("base_url")),
        "username": clean_cell(cfg.get("username")),
        "selected_profile": clean_cell(cfg.get("selected_profile")),
        "profile_bindings": cfg.get("profile_bindings") or {},
        "upload_profiles": cfg.get("upload_profiles") or [],
        "style_catalog": cfg.get("style_catalog") or [],
    }
    config_version = hashlib.sha256(
        json.dumps(config_material, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    dependencies = {
        "platform_id": web_platform_id(meta),
        "gender": clean_cell(meta.get("gender")),
        "style": clean_cell(meta.get("style")),
        "config_version": config_version,
        "file": str(path),
        "file_size": size,
        "file_sha256": site_submit_file_sha256(path) if size else "",
    }
    dependencies["fingerprint"] = hashlib.sha256(
        json.dumps(dependencies, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return dependencies


def clear_stale_preflight_failure(book_id: str, version: str, meta: dict[str, Any]) -> bool:
    changed = False
    with FILE_LOCK:
        result = read_web_submit_result(book_id, meta)
        versions = result.get("versions") if isinstance(result.get("versions"), dict) else {}
        current = versions.get(version)
        if not submit_version_preflight_only_error(current):
            return False
        versions.pop(version, None)
        result["versions"] = versions
        remaining = [item for item in versions.values() if isinstance(item, dict)]
        if remaining and all(site_submit_version_confirmed(item) for item in remaining):
            result["status"] = "partial"
        elif any(clean_cell(item.get("status")) == "failed" for item in remaining):
            result["status"] = "failed"
        else:
            result["status"] = "pending"
        if not any(clean_cell(item.get("error")) for item in remaining):
            result["error"] = ""
        write_web_submit_result(book_id, result)
        changed = True
    if changed:
        append_web_submit_log(book_id, "site_submit_preflight_invalidated", {"version": version})
    return changed


def record_site_submit_preflight(
    book_id: str,
    version: str,
    meta: dict[str, Any],
    cfg: dict[str, Any],
    status: str,
    error: str = "",
    *,
    reason: str = "",
    blocking: bool = False,
) -> dict[str, Any]:
    dependencies = site_submit_preflight_fingerprint(book_id, version, meta, cfg)
    records = meta.get("site_submit_preflight") if isinstance(meta.get("site_submit_preflight"), dict) else {}
    previous = records.get(version) if isinstance(records.get(version), dict) else {}
    record = {
        **dependencies,
        "status": clean_cell(status),
        "error": clean_cell(error),
        "reason": clean_cell(reason),
        "blocking": bool(blocking),
        "updated_at": now_iso(),
    }
    if (
        clean_cell(previous.get("fingerprint")) != record["fingerprint"]
        or clean_cell(previous.get("status")) != record["status"]
        or clean_cell(previous.get("error")) != record["error"]
        or clean_cell(previous.get("reason")) != record["reason"]
        or bool(previous.get("blocking")) != record["blocking"]
    ):
        records[version] = record
        meta["site_submit_preflight"] = records
        meta["updated_at"] = now_iso()
        write_meta(book_id, meta)
    clear_stale_preflight_failure(book_id, version, meta)
    return record


def mark_site_submit_version(
    book_id: str,
    version: str,
    status: str,
    data: dict[str, Any] | None = None,
    *,
    cfg: dict[str, Any] | None = None,
) -> None:
    incoming_instance = clean_cell((data or {}).get("task_instance_id"))
    current_instance = current_task_instance_id(book_id)
    if incoming_instance and current_instance and incoming_instance != current_instance:
        append_web_submit_log(
            book_id,
            "site_submit_stale_instance_ignored",
            {"version": version, "status": status, "task_instance_id": incoming_instance, "current_task_instance_id": current_instance},
        )
        return
    with FILE_LOCK:
        result = read_web_submit_result(book_id)
        versions = result.get("versions") if isinstance(result.get("versions"), dict) else {}
        item = dict(data or {})
        item["version"] = version
        item["status"] = status
        item["updated_at"] = now_iso()
        versions[version] = item
        version_items = [value for value in versions.values() if isinstance(value, dict)]
        task_meta = read_meta(book_id)
        target_versions = (
            task_submission_target_versions(book_id, task_meta, cfg=cfg)
            if task_meta
            else [key for key, value in versions.items() if isinstance(value, dict)]
        )
        relevant_items = [
            value for key, value in versions.items()
            if isinstance(value, dict) and (not target_versions or key in target_versions)
        ]
        statuses = [value.get("status") for value in relevant_items]
        result["versions"] = versions
        result["status"] = (
            "failed"
            if "failed" in statuses
            else "submitted"
            if relevant_items and all(site_submit_version_confirmed(value) for value in relevant_items) and len(relevant_items) >= len(target_versions or relevant_items)
            else "partial"
            if relevant_items and status == "submitted"
            else status
        )
        # A prior failed attempt can leave a top-level error behind. Once every
        # stored version is confirmed, that stale error must not make the task
        # appear failed or trigger an automatic re-submit.
        if item.get("group_id"):
            result["last_group_id"] = item.get("group_id")
        if item.get("error"):
            result["error"] = item.get("error")
        if result["status"] == "submitted":
            result["error"] = ""
        write_web_submit_result(book_id, result)
    append_web_submit_log(book_id, f"site_submit_{status}", {"version": version, **(data or {})})
    history_record = {"status": status, "version": version, **(data or {})}
    # The attempt journal and submission manifest are the authoritative
    # durable records while an upload is in flight.  Writing the secondary
    # duplicate-history index here used to put an audit-file lock directly in
    # front of the browser helper.  If a recovery/repair thread was touching
    # that index, a perfectly healthy batch could sit at ``submitting`` for
    # minutes even though no website request had been sent.  Persist terminal
    # outcomes synchronously, but never let the optional ``executing`` audit
    # row block dispatch of the actual upload.
    if status in {"unknown", "failed", "submitted"}:
        record_site_submit_history(book_id, version, history_record, cfg=cfg)


def site_submit_max_files_per_request(cfg: dict[str, Any] | None = None) -> int:
    cfg = cfg or web_submit_config()
    return max(
        1,
        min(
            parse_int(cfg.get("max_files_per_request"), SITE_SUBMIT_MAX_FILES_PER_REQUEST),
            SITE_SUBMIT_MAX_FILES_PER_REQUEST,
        ),
    )


def split_site_submit_groups(groups: list[dict[str, Any]], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Split each logical group into upload requests of at most 20 files."""
    limit = site_submit_max_files_per_request(cfg)
    submission_run_id = f"submit_{int(time.time() * 1000)}_{secrets.token_hex(4)}"
    result: list[dict[str, Any]] = []
    for group in groups:
        items = [dict(item) for item in normalize_items(group.get("items")) if isinstance(item, dict)]
        if not items:
            continue
        parent_group_id = clean_cell(group.get("group_id")) or f"site_group_{secrets.token_hex(6)}"
        chunks = [items[index : index + limit] for index in range(0, len(items), limit)]
        for chunk_index, chunk_items in enumerate(chunks, start=1):
            chunk = copy.deepcopy(group)
            chunk["parent_group_id"] = parent_group_id
            chunk["submission_run_id"] = submission_run_id
            chunk["chunk_index"] = chunk_index
            chunk["chunk_count"] = len(chunks)
            chunk["requested_count"] = len(chunk_items)
            chunk["items"] = chunk_items
            chunk["files"] = [clean_cell(item.get("file")) for item in chunk_items if clean_cell(item.get("file"))]
            chunk["group_id"] = f"{parent_group_id}_{submission_run_id}_part{chunk_index}"
            chunk_summary = dict(chunk.get("summary") or {})
            chunk_summary.update(
                {
                    "parent_group_id": parent_group_id,
                    "chunk_index": chunk_index,
                    "chunk_count": len(chunks),
                    "requested_count": len(chunk_items),
                }
            )
            chunk["summary"] = chunk_summary
            result.append(chunk)
    return result


def build_site_submit_plan(
    ids: list[str],
    versions: list[str],
    cfg: dict[str, Any],
    force: bool = False,
    mark_failures: bool = True,
    *,
    split_groups: bool = True,
) -> dict[str, Any]:
    groups: dict[str, dict[str, Any]] = {}
    skipped: list[dict[str, Any]] = []
    versions = normalize_submit_versions(versions or cfg.get("submit_versions"))
    requested_items: list[dict[str, str]] = []
    min_size = max(0, parse_int(cfg.get("min_file_size"), 3 * 1024))
    for book_id in ids:
        meta = read_meta(book_id)
        if not meta:
            skipped.append({"id": book_id, "status": "failed", "error": "任务不存在"})
            continue
        if task_schedule_not_due(meta):
            skipped.append({"id": book_id, "status": "scheduled_waiting", "reason": "schedule_not_due", "error": f"定时 {clean_cell(meta.get('scheduled_execute_at') or meta.get('scheduled_run_at'))} 尚未到达"})
            continue
        meta, _title_changed = repair_bookid_book_name_meta(book_id, meta, write=True, repair_groups=False)
        if is_bookid_task_meta(meta) and not task_real_book_name(meta):
            for version in versions:
                skipped.append({"id": book_id, "version": version, "status": "waiting_bookinfo", "error": "等待书名补全"})
            continue
        owner_type, owner_id = task_owner_from_meta(meta)
        owner_key = site_submit_owner_key(owner_type, owner_id)
        for version in versions:
            current_result = read_web_submit_result(book_id, meta)
            current_version = (current_result.get("versions") or {}).get(version) if isinstance(current_result.get("versions"), dict) else {}
            if site_submit_history_has_confirmed(book_id, version, cfg=cfg, meta=meta):
                skipped.append(
                    {
                        "id": book_id,
                        "version": version,
                        "status": "skipped",
                        "reason": "submit_history",
                        "error": "已确认提交，已由持久凭证跳过",
                    }
                )
                continue
            if site_submit_history_has_unknown(book_id, version, cfg=cfg, meta=meta):
                skipped.append(
                    {
                        "id": book_id,
                        "version": version,
                        "status": "unknown",
                        "reason": "remote_confirmation_required",
                        "deferred": True,
                        "error": "历史提交结果未知，需先远端核对",
                    }
                )
                continue
            if site_submit_history_has_executing(book_id, version, cfg=cfg, meta=meta) or (
                isinstance(current_version, dict) and clean_cell(current_version.get("status")) == "submitting"
            ):
                skipped.append(
                    {
                        "id": book_id,
                        "version": version,
                        "status": "executing",
                        "reason": "submission_in_progress",
                        "deferred": True,
                        "error": "该版本已有提交正在执行，已阻止重复派发",
                    }
                )
                continue
            if cfg.get("skip_submitted", True) and site_submit_version_confirmed(current_version):
                skipped.append({"id": book_id, "version": version, "status": "skipped", "reason": "confirmed_result", "error": "已提交，已跳过"})
                continue
            if isinstance(current_version, dict) and clean_cell(current_version.get("status")) == "unknown":
                skipped.append(
                    {
                        "id": book_id,
                        "version": version,
                        "status": "unknown",
                        "reason": "remote_confirmation_required",
                        "deferred": True,
                        "error": clean_cell(current_version.get("error")) or "上次提交结果未知，需先远端核对",
                    }
                )
                continue
            preflight_records = meta.get("site_submit_preflight") if isinstance(meta.get("site_submit_preflight"), dict) else {}
            blocking_preflight = preflight_records.get(version) if isinstance(preflight_records.get(version), dict) else {}
            if (
                clean_cell(blocking_preflight.get("status")) == "waiting_config"
                and bool(blocking_preflight.get("blocking"))
            ):
                current_dependencies = site_submit_preflight_fingerprint(book_id, version, meta, cfg)
                if clean_cell(blocking_preflight.get("fingerprint")) == clean_cell(current_dependencies.get("fingerprint")):
                    skipped.append(
                        {
                            "id": book_id,
                            "version": version,
                            "status": "waiting_config",
                            "reason": clean_cell(blocking_preflight.get("reason")) or "site_config_blocked",
                            "deferred": True,
                            "error": clean_cell(blocking_preflight.get("error")) or "网站上传配置需要重新确认",
                        }
                    )
                    continue
            requested_items.append({"id": book_id, "version": version})
            if meta_needs_classify(meta):
                error = clean_cell(meta.get("classify_error")) or "分类尚未完成"
                if mark_failures:
                    record_site_submit_preflight(book_id, version, meta, cfg, "waiting_classify", error)
                skipped.append(
                    {
                        "id": book_id,
                        "version": version,
                        "status": "waiting_classify",
                        "reason": "waiting_classify",
                        "deferred": True,
                        "error": error,
                    }
                )
                continue
            path = submit_version_path(book_id, version)
            if not path.exists():
                waiting_status = "waiting_original" if version == "original" else "waiting_generate"
                if mark_failures:
                    record_site_submit_preflight(book_id, version, meta, cfg, waiting_status, "文件尚未生成")
                skipped.append(
                    {
                        "id": book_id,
                        "version": version,
                        "status": waiting_status,
                        "reason": waiting_status,
                        "deferred": True,
                        "error": "文件尚未生成",
                        "file": str(path),
                    }
                )
                continue
            size = path.stat().st_size
            if min_size and size < min_size:
                waiting_status = "waiting_original" if version == "original" else "waiting_generate"
                waiting_error = f"文件尚未达到{min_size}字节"
                if mark_failures:
                    record_site_submit_preflight(book_id, version, meta, cfg, waiting_status, waiting_error)
                skipped.append(
                    {
                        "id": book_id,
                        "version": version,
                        "status": waiting_status,
                        "reason": waiting_status,
                        "deferred": True,
                        "error": waiting_error,
                        "file": str(path),
                        "size": size,
                    }
                )
                continue
            if re.fullmatch(r"ai\d+", version):
                ai_valid, validation_record, validation_changed = validate_ai_version_for_submit(
                    book_id,
                    version,
                    path,
                    meta,
                )
                if not ai_valid:
                    waiting_error = clean_cell(validation_record.get("error")) or "AI文案包含异常系统返回，已阻止提交并等待重新生成"
                    mark_ai_version_waiting_regeneration(book_id, version, meta, validation_record)
                    write_meta(book_id, meta)
                    if mark_failures:
                        record_site_submit_preflight(
                            book_id,
                            version,
                            meta,
                            cfg,
                            "waiting_generate",
                            waiting_error,
                            reason="ai_output_rejected",
                        )
                    if validation_changed:
                        append_log(
                            book_id,
                            "site_submit_blocked_invalid_ai",
                            {
                                "version": version,
                                "reason_code": clean_cell(validation_record.get("reason_code")),
                                "file_sha256": clean_cell(validation_record.get("file_sha256")),
                                "error": waiting_error,
                            },
                        )
                    skipped.append(
                        {
                            "id": book_id,
                            "version": version,
                            "status": "waiting_generate",
                            "reason": "ai_output_rejected",
                            "deferred": True,
                            "error": waiting_error,
                            "file": str(path),
                            "size": size,
                        }
                    )
                    continue
                if validation_changed:
                    write_meta(book_id, meta)
            platform_id = web_platform_id(meta)
            platform_name = clean_cell(meta.get("platform_name"))
            gender_name, gender_value = web_gender_pair(meta.get("gender"))
            style_name = clean_cell(meta.get("style"))
            style_value = web_style_value(style_name, cfg)
            missing = []
            if not platform_id:
                missing.append("平台")
            if not gender_value:
                missing.append("男女频")
            if not style_value:
                missing.append("风格类型")
            if missing:
                error = "无法映射网站字段：" + "、".join(missing)
                waiting_status = "waiting_classify" if meta_needs_classify(meta) or not style_name else "waiting_config"
                if mark_failures:
                    record_site_submit_preflight(book_id, version, meta, cfg, waiting_status, error)
                skipped.append(
                    {
                        "id": book_id,
                        "version": version,
                        "status": waiting_status,
                        "reason": waiting_status,
                        "deferred": True,
                        "error": error,
                    }
                )
                continue
            selected_profile = select_site_profile(cfg, meta, version, style_value, gender_value, platform_id)
            profile = apply_task_overrides_to_profile(selected_profile, meta, cfg)
            organization = site_profile_organization(profile)
            if selected_profile and not organization:
                error = "网站上传配置缺少组织归属，请先同步或重新保存上传配置"
                if mark_failures:
                    record_site_submit_preflight(
                        book_id,
                        version,
                        meta,
                        cfg,
                        "waiting_config",
                        error,
                        reason="organization_missing",
                        blocking=True,
                    )
                skipped.append(
                    {
                        "id": book_id,
                        "version": version,
                        "status": "waiting_config",
                        "reason": "organization_missing",
                        "deferred": True,
                        "error": error,
                    }
                )
                continue
            if mark_failures:
                record_site_submit_preflight(book_id, version, meta, cfg, "ready", "")
            profile_name = clean_cell(profile.get("name")) or "默认配置"
            group_seed = {
                "owner_type": owner_type,
                "owner_id": owner_id,
                "owner_key": owner_key,
                "version": version,
                "platform_id": platform_id,
                "platform_name": platform_name,
                "gender_value": gender_value,
                "gender": gender_name,
                "style": style_name,
                "style_value": style_value,
                "profile_name": profile_name,
                "config_id": clean_cell(profile.get("config_id")),
                "organization": organization,
                "duration": clean_cell(profile.get("duration")),
                "tl5": clean_cell(profile.get("tl5")),
                "biaohong": clean_cell(meta.get("biaohong") if "biaohong" in meta else profile.get("biaohong")),
                "keywords": clean_cell(meta.get("keywords") if "keywords" in meta else profile.get("keywords")),
            }
            group_key = json.dumps(group_seed, ensure_ascii=False, sort_keys=True)
            group_id = f"site_{owner_key}_{hashlib.md5(group_key.encode('utf-8')).hexdigest()[:12]}"
            group = groups.setdefault(
                group_key,
                {
                    "group_id": group_id,
                    "group_key": group_key,
                    "owner_type": owner_type,
                    "owner_id": owner_id,
                    "owner_key": owner_key,
                    "force": bool(force),
                    "version": version,
                    "profile": profile,
                    "summary": group_seed,
                    "items": [],
                    "files": [],
                },
            )
            task_payload = site_submit_task_payload(meta, profile)
            group["items"].append(
                {
                    "id": book_id,
                    "task_instance_id": current_task_instance_id(book_id, meta),
                    "version": version,
                    "file": str(path),
                    "size": size,
                    "task": task_payload,
                    "owner_type": owner_type,
                    "owner_id": owner_id,
                    "owner_key": owner_key,
                }
            )
            group["files"].append(str(path))
    ordered = list(groups.values())
    ordered.sort(key=lambda item: (item["summary"].get("platform_id", ""), item["summary"].get("gender_value", ""), item["summary"].get("style_value", ""), item.get("version", "")))
    if split_groups:
        ordered = split_site_submit_groups(ordered, cfg)
    planned_items = [
        {"id": clean_cell(item.get("id")), "version": clean_cell(item.get("version"))}
        for group in ordered
        for item in normalize_items(group.get("items"))
        if isinstance(item, dict) and clean_cell(item.get("id")) and clean_cell(item.get("version"))
    ]
    requested_keys = {(item["id"], item["version"]) for item in requested_items}
    planned_keys = {(item["id"], item["version"]) for item in planned_items}
    deferred_items = [
        dict(item)
        for item in skipped
        if isinstance(item, dict) and item.get("deferred") is True and clean_cell(item.get("id")) and clean_cell(item.get("version"))
    ]
    deferred_keys = {
        (clean_cell(item.get("id")), normalize_submit_version(item.get("version")) or clean_cell(item.get("version")))
        for item in deferred_items
    }
    missing_items = [
        item
        for item in requested_items
        if (item["id"], item["version"]) not in planned_keys
        and (item["id"], item["version"]) not in deferred_keys
    ]
    return {
        "groups": ordered,
        "skipped": skipped,
        "deferred_items": deferred_items,
        "versions": versions,
        "requested_items": requested_items,
        "planned_items": planned_items,
        "missing_items": missing_items,
        "plan_complete": not (requested_keys - planned_keys - deferred_keys),
    }


def daily_recovery_task_ids(target_date: str, candidate_ids: list[str] | None = None) -> list[str]:
    """Return stable, de-duplicated task IDs whose effective push date matches."""
    date_match = re.search(r"\d{4}-\d{2}-\d{2}", clean_cell(target_date))
    wanted_date = date_match.group(0) if date_match else today_str()
    source = candidate_ids if candidate_ids is not None else all_task_ids()
    result: list[str] = []
    seen: set[str] = set()
    for raw_id in source:
        book_id = safe_book_id(raw_id)
        if not book_id or book_id in seen:
            continue
        seen.add(book_id)
        meta = read_meta(book_id)
        if meta and task_push_date(meta) == wanted_date:
            result.append(book_id)
    return result


def repair_site_submit_preflight_states(candidate_ids: list[str] | None = None) -> dict[str, Any]:
    """Re-evaluate local eligibility without invoking the remote website."""
    ids = candidate_ids if candidate_ids is not None else all_task_ids()
    checked = 0
    cleared_versions = 0
    tasks: list[dict[str, Any]] = []
    for raw_id in ids:
        book_id = safe_book_id(raw_id)
        meta = read_meta(book_id)
        if not book_id or not meta:
            continue
        checked += 1
        cfg = site_submit_config_for_task(book_id, meta)
        versions = task_submission_target_versions(book_id, meta, cfg=cfg)
        before_result = read_web_submit_result(book_id, meta)
        before_versions = before_result.get("versions") if isinstance(before_result.get("versions"), dict) else {}
        before_preflight_failures = {
            normalize_submit_version(version) or clean_cell(version)
            for version, item in before_versions.items()
            if submit_version_preflight_only_error(item)
        }
        plan = build_site_submit_plan(
            [book_id],
            versions,
            cfg,
            force=False,
            mark_failures=True,
            split_groups=False,
        )
        after_result = read_web_submit_result(book_id, read_meta(book_id))
        after_versions = after_result.get("versions") if isinstance(after_result.get("versions"), dict) else {}
        cleared = sorted(version for version in before_preflight_failures if version not in after_versions)
        cleared_versions += len(cleared)
        planned = sorted(
            {
                clean_cell(item.get("version"))
                for group in normalize_items(plan.get("groups"))
                if isinstance(group, dict)
                for item in normalize_items(group.get("items"))
                if isinstance(item, dict) and clean_cell(item.get("id")) == book_id
            }
        )
        deferred = [
            {
                "version": clean_cell(item.get("version")),
                "status": clean_cell(item.get("status")),
                "reason": clean_cell(item.get("reason")),
                "error": clean_cell(item.get("error")),
            }
            for item in normalize_items(plan.get("skipped"))
            if isinstance(item, dict) and clean_cell(item.get("id")) == book_id
        ]
        if cleared or planned or deferred:
            tasks.append(
                {
                    "id": book_id,
                    "source_book_id": source_book_id_from_task_id(meta.get("source_book_id") or book_id),
                    "cleared_preflight_failures": cleared,
                    "ready_versions": planned,
                    "deferred": deferred,
                }
            )
    if checked:
        append_system_log(
            "site_submit_preflight_states_repaired",
            {"checked": checked, "cleared_versions": cleared_versions, "tasks": len(tasks)},
        )
    return {"checked": checked, "cleared_versions": cleared_versions, "tasks": tasks}


def _site_submit_inventory_state(
    book_id: str,
    version: str,
    meta: dict[str, Any],
    cfg: dict[str, Any],
    plan_state: dict[str, Any],
    result_item: dict[str, Any],
    planned: bool,
) -> tuple[str, str]:
    if site_submit_history_has_confirmed(book_id, version, cfg=cfg, meta=meta) or site_submit_version_confirmed(result_item):
        return "confirmed", "confirmed_receipt"
    if site_submit_history_has_unknown(book_id, version, cfg=cfg, meta=meta) or clean_cell(result_item.get("status")) == "unknown":
        return "unknown", "remote_confirmation_required"
    if site_submit_history_has_executing(book_id, version, cfg=cfg, meta=meta) or clean_cell(result_item.get("status")) == "submitting":
        return "executing", "submission_in_progress"
    if meta_needs_classify(meta):
        return "waiting_classify", clean_cell(meta.get("classify_error")) or "classification_required"
    path = submit_version_path(book_id, version)
    min_size = site_min_file_size(cfg)
    try:
        size = path.stat().st_size if path.is_file() else 0
    except OSError:
        size = 0
    if size < max(1, min_size):
        return "waiting_generate", "original_required" if version == "original" else "ai_generation_required"
    result_status = clean_cell(result_item.get("status"))
    latest_history = site_submit_history_latest_record(book_id, version, cfg=cfg, meta=meta)
    if result_status == "failed" and not submit_version_preflight_only_error(result_item):
        return "failed", clean_cell(result_item.get("error")) or "confirmed_remote_failure"
    if clean_cell(latest_history.get("status")) == "failed":
        return "failed", "confirmed_remote_failure"
    status = clean_cell(plan_state.get("status"))
    if status == "waiting_original":
        status = "waiting_generate"
    if status in {"waiting_classify", "waiting_generate", "waiting_config", "executing", "unknown"}:
        return status, clean_cell(plan_state.get("error") or plan_state.get("reason"))
    if status == "skipped" and clean_cell(plan_state.get("reason")) in {"submit_history", "confirmed_result"}:
        return "confirmed", clean_cell(plan_state.get("reason"))
    if planned:
        return "ready", "preflight_passed"
    if status == "failed":
        return "failed", clean_cell(plan_state.get("error"))
    return "waiting_config", clean_cell(plan_state.get("error")) or "preflight_incomplete"


def build_daily_recovery_inventory(
    target_date: str,
    candidate_ids: list[str] | None = None,
    *,
    persist: bool = False,
) -> dict[str, Any]:
    """Build a version-level recovery manifest; this function never uploads."""
    ids = daily_recovery_task_ids(target_date, candidate_ids)
    date_match = re.search(r"\d{4}-\d{2}-\d{2}", clean_cell(target_date))
    wanted_date = date_match.group(0) if date_match else today_str()
    counts = {state: 0 for state in ("confirmed", "unknown", "waiting_classify", "waiting_generate", "waiting_config", "ready", "executing", "failed")}
    owner_counts: dict[str, dict[str, int]] = {}
    tasks: list[dict[str, Any]] = []
    task_priority = ("unknown", "executing", "waiting_classify", "waiting_generate", "waiting_config", "failed", "ready", "confirmed")
    for book_id in ids:
        meta = read_meta(book_id)
        if not meta:
            continue
        cfg = site_submit_config_for_task(book_id, meta)
        target_versions = task_submission_target_versions(book_id, meta, cfg=cfg)
        result = read_web_submit_result(book_id, meta)
        result_versions = result.get("versions") if isinstance(result.get("versions"), dict) else {}
        history = read_site_submit_history(book_id, meta)
        history_versions = history.get("versions") if isinstance(history.get("versions"), dict) else {}
        versions: list[str] = []
        for raw_version in [*target_versions, *result_versions.keys(), *history_versions.keys()]:
            version = normalize_submit_version(raw_version)
            if version and version not in versions:
                versions.append(version)
        plan = build_site_submit_plan(
            [book_id],
            versions,
            cfg,
            force=False,
            mark_failures=False,
            split_groups=False,
        )
        planned_versions = {
            clean_cell(item.get("version"))
            for group in normalize_items(plan.get("groups"))
            if isinstance(group, dict)
            for item in normalize_items(group.get("items"))
            if isinstance(item, dict) and clean_cell(item.get("id")) == book_id
        }
        plan_states: dict[str, dict[str, Any]] = {}
        for item in normalize_items(plan.get("skipped")):
            if not isinstance(item, dict) or clean_cell(item.get("id")) != book_id:
                continue
            version = normalize_submit_version(item.get("version"))
            if version:
                plan_states[version] = dict(item)
        owner_type, owner_id = task_owner_from_meta(meta)
        owner_key = site_submit_owner_key(owner_type, owner_id)
        owner_bucket = owner_counts.setdefault(owner_key, {state: 0 for state in counts})
        version_rows: list[dict[str, Any]] = []
        for version in versions:
            result_item = result_versions.get(version) if isinstance(result_versions.get(version), dict) else {}
            state, reason = _site_submit_inventory_state(
                book_id,
                version,
                meta,
                cfg,
                plan_states.get(version, {}),
                result_item,
                version in planned_versions,
            )
            counts[state] = counts.get(state, 0) + 1
            owner_bucket[state] = owner_bucket.get(state, 0) + 1
            path = submit_version_path(book_id, version)
            try:
                size = path.stat().st_size if path.is_file() else 0
            except OSError:
                size = 0
            version_rows.append(
                {
                    "version": version,
                    "state": state,
                    "reason": reason,
                    "file": str(path),
                    "file_size": size,
                    "file_sha256": site_submit_file_sha256(path) if size else "",
                    "target_key": site_submit_target_key(cfg),
                    "result_status": clean_cell(result_item.get("status")),
                    "result_error": clean_cell(result_item.get("error")),
                }
            )
        states = {row["state"] for row in version_rows}
        task_state = next((state for state in task_priority if state in states), "confirmed")
        tasks.append(
            {
                "id": book_id,
                "source_book_id": source_book_id_from_task_id(meta.get("source_book_id") or book_id),
                "task_instance_id": current_task_instance_id(book_id, meta),
                "book_name": task_real_book_name(meta),
                "owner_type": owner_type,
                "owner_id": owner_id,
                "owner_key": owner_key,
                "created_at": clean_cell(meta.get("created_at")),
                "push_time": task_push_time(meta),
                "style": clean_cell(meta.get("style")),
                "gender": clean_cell(meta.get("gender")),
                "classify_status": clean_cell(meta.get("classify_status")),
                "queue_status": clean_cell(meta.get("queue_status")),
                "task_state": task_state,
                "versions": version_rows,
            }
        )
    inventory: dict[str, Any] = {
        "schema_version": 1,
        "target_date": wanted_date,
        "generated_at": now_iso(),
        "task_count": len(tasks),
        "version_count": sum(counts.values()),
        "counts": counts,
        "owner_counts": owner_counts,
        "tasks": tasks,
    }
    if persist:
        timestamp = re.sub(r"[^0-9]", "", inventory["generated_at"])[:14] or str(int(time.time()))
        folder = SITE_SUBMIT_RECOVERY_DIR / wanted_date
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"inventory_{timestamp}.json"
        inventory["inventory_path"] = str(path)
        write_json(path, inventory)
        write_json(folder / "latest.json", inventory)
    return inventory


def prepare_daily_recovery(target_date: str, candidate_ids: list[str] | None = None) -> dict[str, Any]:
    """Migrate receipts and repair only local state before controlled dispatch."""
    ids = daily_recovery_task_ids(target_date, candidate_ids)
    stale_manifests = recover_stale_submission_manifests()
    stale_submitting = repair_stale_site_submit_submitting_records(ids)
    confirmations = repair_site_submit_success_confirmations(ids)
    history = repair_site_submit_success_history(ids)
    preflight = repair_site_submit_preflight_states(ids)
    inventory = build_daily_recovery_inventory(target_date, ids, persist=True)
    append_system_log(
        "daily_recovery_prepared",
        {
            "target_date": inventory.get("target_date"),
            "tasks": inventory.get("task_count"),
            "counts": inventory.get("counts"),
            "inventory_path": inventory.get("inventory_path"),
        },
    )
    return {
        "target_date": inventory.get("target_date"),
        "task_count": len(ids),
        "stale_manifests": stale_manifests,
        "stale_submitting": stale_submitting,
        "confirmations": confirmations,
        "history": history,
        "preflight": preflight,
        "inventory": inventory,
    }


def site_helper_path() -> Path:
    return ROOT / "site_submit_helper.py"


def site_submit_helper_timeout_seconds(payload: dict[str, Any], mode_flag: str = "") -> int:
    if mode_flag in {"--sync-configs", "--sync-styles"}:
        return SITE_SUBMIT_HELPER_SYNC_TIMEOUT_SECONDS
    if mode_flag == "--reconcile":
        items = payload.get("upload_items") if isinstance(payload.get("upload_items"), list) else []
        return min(600, max(120, 60 + 30 * len(items)))
    files = payload.get("files") if isinstance(payload.get("files"), list) else []
    timeout = SITE_SUBMIT_HELPER_UPLOAD_BASE_TIMEOUT_SECONDS + SITE_SUBMIT_HELPER_UPLOAD_PER_FILE_TIMEOUT_SECONDS * len(files)
    return min(SITE_SUBMIT_HELPER_UPLOAD_MAX_TIMEOUT_SECONDS, max(SITE_SUBMIT_HELPER_SYNC_TIMEOUT_SECONDS, timeout))


def parse_site_submit_helper_output(output: str) -> tuple[list[str], dict[str, Any] | None]:
    lines: list[str] = []
    parsed = None
    for line in str(output or "").splitlines():
        text = line.strip()
        if not text:
            continue
        lines.append(text)
        try:
            maybe = json.loads(text)
            if isinstance(maybe, dict):
                parsed = maybe
        except Exception:
            pass
    return lines, parsed


def run_site_submit_helper(payload: dict[str, Any], mode_flag: str = "") -> tuple[int, list[str], dict[str, Any] | None]:
    helper = site_helper_path()
    if not helper.exists():
        raise RuntimeError("缺少网站提交助手：" + str(helper))
    settings = dict(payload.get("settings") or {})
    python_path = expand_root_path(settings.get("python_path"), RUNTIME_PYTHON)
    if not python_path.exists():
        raise RuntimeError("内置 Python 不存在：" + token_path(python_path))
    settings["python_path"] = token_path(python_path)
    browser_path = expand_root_path(settings.get("browser_executable_path"), RUNTIME_CHROME)
    settings["browser_executable_path"] = token_path(browser_path)
    settings["session_dir"] = token_path(expand_root_path(settings.get("session_dir"), SITE_SUBMIT_SESSION_DIR))
    settings["debug_dir"] = token_path(expand_root_path(settings.get("debug_dir"), SITE_SUBMIT_DEBUG_DIR))
    payload = {**payload, "settings": settings}
    fd, payload_path = tempfile.mkstemp(prefix="site_submit_payload_", suffix=".json", dir=str(SITE_SUBMIT_TMP_DIR))
    os.close(fd)
    Path(payload_path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    cmd = [str(python_path), str(helper)]
    if mode_flag:
        cmd.append(mode_flag)
    cmd.append(payload_path)
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    timeout_seconds = site_submit_helper_timeout_seconds(payload, mode_flag)
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=creationflags,
        )
        try:
            output, _ = proc.communicate(timeout=timeout_seconds)
            lines, parsed = parse_site_submit_helper_output(output)
            return proc.returncode or 0, lines, parsed
        except subprocess.TimeoutExpired as exc:
            partial = exc.output or ""
            if isinstance(partial, bytes):
                partial = partial.decode("utf-8", errors="replace")
            proc.kill()
            try:
                output, _ = proc.communicate(timeout=5)
            except Exception:
                output = ""
            lines, parsed = parse_site_submit_helper_output("\n".join([str(partial or ""), str(output or "")]))
            message = f"网站提交助手超过 {timeout_seconds} 秒未结束，已停止。"
            lines.append(message)
            timeout_result = {"success": False, "confirmed": False, "timeout": True, "error": message}
            if isinstance(parsed, dict):
                timeout_result["helper_result"] = parsed
            attempt_path = clean_cell(payload.get("attempt_journal_path"))
            if attempt_path:
                attempt = read_site_submit_attempt(attempt_path)
                if attempt:
                    timeout_result["attempt_journal"] = attempt
                    timeout_result["request_sent"] = bool(attempt.get("request_sent") or attempt.get("request_sent_at"))
                    timeout_result["response_received"] = bool(attempt.get("response_received") or attempt.get("response_received_at"))
                    if isinstance(attempt.get("item_results"), list):
                        timeout_result["item_results"] = attempt.get("item_results")
                    elif isinstance(attempt.get("response"), dict) and isinstance(attempt["response"].get("item_results"), list):
                        timeout_result["item_results"] = attempt["response"].get("item_results")
            return -1, lines, timeout_result
    finally:
        try:
            Path(payload_path).unlink()
        except Exception:
            pass


def site_submit_unknown_candidates(limit: int = 20, *, force: bool = False) -> list[dict[str, Any]]:
    now = dt.datetime.now()
    candidates: list[dict[str, Any]] = []
    # Most historical results are already final. Filter their raw JSON before
    # reading task metadata and per-owner configuration for reconciliation.
    for path, result in read_json_candidates(SITE_SUBMIT_RESULT_DIR.rglob("*.json"), ('"unknown"',)):
        book_id = safe_book_id(path.stem)
        meta = read_meta(book_id)
        if not book_id or not meta:
            continue
        versions = result.get("versions") if isinstance(result.get("versions"), dict) else {}
        cfg = site_submit_config_for_task(book_id, meta)
        for raw_version, raw_item in versions.items():
            version = normalize_submit_version(raw_version)
            item = dict(raw_item or {}) if isinstance(raw_item, dict) else {}
            if not version or clean_cell(item.get("status")) != "unknown":
                continue
            if site_submit_history_has_confirmed(book_id, version, cfg=cfg, meta=meta):
                continue
            next_at = parse_task_datetime(item.get("reconcile_next_at"))
            if not force and next_at and next_at > now:
                continue
            source_path = submit_version_path(book_id, version)
            current_file_hash = site_submit_file_sha256(source_path) if source_path.is_file() else ""
            attempted_file_hash = clean_cell(item.get("file_sha256"))
            attempted_canonical_hash = clean_cell(item.get("canonical_sha256"))
            content_changed_since_attempt = bool(
                attempted_file_hash
                and current_file_hash
                and attempted_file_hash != current_file_hash
            )
            canonical_hash = attempted_canonical_hash
            if not canonical_hash and not content_changed_since_attempt:
                canonical_hash = site_submit_canonical_text_sha256(source_path)
            source_book_id = source_book_id_from_task_id(
                meta.get("source_book_id") or meta.get("display_book_id") or meta.get("book_id") or book_id
            )
            platform_id = web_platform_id(meta)
            gender_name, gender_value = web_gender_pair(meta.get("gender"))
            style_value = web_style_value(clean_cell(meta.get("style")), cfg)
            profile = apply_task_overrides_to_profile(
                select_site_profile(cfg, meta, version, style_value, gender_value, platform_id),
                meta,
                cfg,
            )
            known_confirmed_hashes = []
            for confirmed_version in site_submit_history_confirmed_versions(book_id, cfg=cfg, meta=meta):
                if confirmed_version == version:
                    continue
                value = site_submit_canonical_text_sha256(submit_version_path(book_id, confirmed_version))
                if value and value not in known_confirmed_hashes:
                    known_confirmed_hashes.append(value)
            owner_type, owner_id = task_owner_from_meta(meta)
            candidates.append(
                {
                    "book_id": book_id,
                    "source_book_id": source_book_id,
                    "version": version,
                    "file": str(source_path),
                    "upload_path": str(source_path),
                    "remote_name": source_book_id + source_path.suffix.lower(),
                    "file_sha256": attempted_file_hash or current_file_hash,
                    "canonical_sha256": canonical_hash,
                    "content_changed_since_attempt": content_changed_since_attempt,
                    "known_confirmed_hashes": known_confirmed_hashes,
                    "platform_id": platform_id,
                    "platform_name": clean_cell(meta.get("platform_name")),
                    "organization": site_profile_organization(profile),
                    "gender": gender_name,
                    "gender_value": gender_value,
                    "style": clean_cell(meta.get("style")),
                    "style_value": style_value,
                    "owner_type": owner_type,
                    "owner_id": owner_id,
                    "owner_key": site_submit_owner_key(owner_type, owner_id),
                    "target_key": site_submit_target_key(cfg),
                    "cfg": cfg,
                    "current": item,
                }
            )
            if len(candidates) >= max(1, limit):
                return candidates
    return candidates


def apply_site_submit_reconciliation(candidate: dict[str, Any], probe: dict[str, Any]) -> str:
    book_id = safe_book_id(candidate.get("book_id"))
    if not book_id:
        return "busy"
    task_lock = task_processing_cross_process_lock(book_id)
    if not task_lock.acquire(timeout=0):
        return "busy"
    try:
        return _apply_site_submit_reconciliation_locked(candidate, probe)
    finally:
        task_lock.release()


def _apply_site_submit_reconciliation_locked(candidate: dict[str, Any], probe: dict[str, Any]) -> str:
    book_id = clean_cell(candidate.get("book_id"))
    version = normalize_submit_version(candidate.get("version"))
    current = dict(candidate.get("current") or {})
    cfg = dict(candidate.get("cfg") or {})
    probe_status = clean_cell(probe.get("status"))
    timestamp = now_iso()
    if probe_status == "submitted" and probe.get("confirmed") is True:
        resolve_site_submit_history_unknown(
            book_id,
            version,
            "confirmed",
            cfg=cfg,
            details={
                "reconciled_at": timestamp,
                "reconcile_source": "remote_hash_match",
                "remote_ids": probe.get("remote_ids") or [],
                "attempt_file_sha256": clean_cell(candidate.get("file_sha256")),
            },
        )
        mark_site_submit_version(
            book_id,
            version,
            "submitted",
            {
                **current,
                "confirmed": True,
                "site_confirmed": True,
                "confirmation": {
                    "success": True,
                    "confirmed": True,
                    "source": "remote_hash_match",
                    "remote_ids": probe.get("remote_ids") or [],
                },
                "reconciled_at": timestamp,
                "remote_result_unknown": False,
                "retryable": False,
                "error": "",
            },
            cfg=cfg,
        )
        refresh_queue_status_after_submit(book_id, cfg)
        return "confirmed"

    if probe_status == "absent":
        negative_count = max(0, parse_int(current.get("reconcile_negative_count"), 0)) + 1
        first_at = clean_cell(current.get("reconcile_first_negative_at")) or timestamp
        first_dt = parse_task_datetime(first_at) or dt.datetime.now()
        enough_spacing = (dt.datetime.now() - first_dt).total_seconds() >= 60
        if negative_count >= 2 and enough_spacing:
            resolve_site_submit_history_unknown(
                book_id,
                version,
                "remote_absent",
                cfg=cfg,
                details={
                    "reconciled_at": timestamp,
                    "reconcile_negative_count": negative_count,
                    "attempt_file_sha256": clean_cell(candidate.get("file_sha256")),
                },
            )
            mark_site_submit_version(
                book_id,
                version,
                "failed",
                {
                    **current,
                    "confirmed": False,
                    "site_confirmed": False,
                    "remote_result_unknown": False,
                    "failure_kind": "remote_absent",
                    "retryable": True,
                    "reconciled_at": timestamp,
                    "reconcile_negative_count": negative_count,
                    "error": "两次远端完整查询均未发现匹配正文，已确认可以安全重试",
                },
                cfg=cfg,
            )
            AUTO_QUEUE_WAKE_EVENT.set()
            return "safe_retry"
        next_at = (dt.datetime.now() + dt.timedelta(seconds=60)).isoformat(timespec="seconds")
        mark_site_submit_version(
            book_id,
            version,
            "unknown",
            {
                **current,
                "confirmed": False,
                "remote_result_unknown": True,
                "retryable": False,
                "reconcile_negative_count": negative_count,
                "reconcile_first_negative_at": first_at,
                "reconcile_last_at": timestamp,
                "reconcile_next_at": next_at,
                "reconciliation": probe,
                "error": "远端首次完整查询未发现匹配正文，等待第二次核验",
            },
            cfg=cfg,
        )
        return "pending_second_check"

    next_at = (dt.datetime.now() + dt.timedelta(minutes=5)).isoformat(timespec="seconds")
    mark_site_submit_version(
        book_id,
        version,
        "unknown",
        {
            **current,
            "confirmed": False,
            "remote_result_unknown": True,
            "retryable": False,
            "reconcile_last_at": timestamp,
            "reconcile_next_at": next_at,
            "reconciliation": probe,
            "error": clean_cell(probe.get("error")) or "远端核验结果仍不明确，禁止自动重传",
        },
        cfg=cfg,
    )
    return "ambiguous"


def reconcile_site_submit_unknowns(limit: int = 20, *, force: bool = False) -> dict[str, Any]:
    if not SITE_SUBMIT_RECONCILE_LOCK.acquire(blocking=False):
        return {"skipped": True, "reason": "busy"}
    try:
        candidates = site_submit_unknown_candidates(limit=limit, force=force)
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for item in candidates:
            grouped.setdefault((clean_cell(item.get("owner_key")), clean_cell(item.get("target_key"))), []).append(item)
        counts = {"checked": 0, "confirmed": 0, "safe_retry": 0, "pending_second_check": 0, "ambiguous": 0}
        for group_items in grouped.values():
            cfg = dict(group_items[0].get("cfg") or {})
            payload_items = [
                {key: value for key, value in item.items() if key not in {"cfg", "current"}}
                for item in group_items
            ]
            code, _lines, parsed = run_site_submit_helper(
                {"settings": cfg, "task": {}, "files": [], "upload_items": payload_items},
                "--reconcile",
            )
            rows = [dict(item) for item in normalize_items((parsed or {}).get("item_results")) if isinstance(item, dict)]
            by_identity = {
                (clean_cell(item.get("book_id")), normalize_submit_version(item.get("version"))): item
                for item in rows
            }
            for candidate in group_items:
                identity = (clean_cell(candidate.get("book_id")), normalize_submit_version(candidate.get("version")))
                probe = by_identity.get(identity) or {
                    "status": "ambiguous",
                    "error": clean_cell((parsed or {}).get("error")) or f"远端核验助手退出码 {code}",
                }
                outcome = apply_site_submit_reconciliation(candidate, probe)
                counts["checked"] += 1
                counts[outcome] = counts.get(outcome, 0) + 1
        if counts["checked"]:
            append_system_log("site_submit_unknown_reconciled", counts)
        return {"skipped": False, **counts}
    finally:
        SITE_SUBMIT_RECONCILE_LOCK.release()


def execute_site_submit_group(group: dict[str, Any], cfg: dict[str, Any], dry_run: bool = False) -> dict[str, Any]:
    group_id = clean_cell(group.get("group_id"))
    owner_type = clean_cell(group.get("owner_type")) or OWNER_LOCAL
    owner_id = clean_cell(group.get("owner_id")) or LOCAL_ADMIN_ID
    owner_key = clean_cell(group.get("owner_key")) or site_submit_owner_key(owner_type, owner_id)
    items = [dict(item) for item in normalize_items(group.get("items")) if isinstance(item, dict)]
    requested_count = len(items)
    parent_group_id = clean_cell(group.get("parent_group_id")) or group_id
    submission_run_id = clean_cell(group.get("submission_run_id"))
    manifest_id = clean_cell(group.get("manifest_id"))
    process_job_id = clean_cell(group.get("process_job_id"))
    chunk_index = parse_int(group.get("chunk_index"), 1)
    chunk_count = parse_int(group.get("chunk_count"), 1)
    if not items:
        return {"group_id": group_id, "status": "skipped", "error": "提交组为空"}
    if any(clean_cell(item.get("owner_key")) and clean_cell(item.get("owner_key")) != owner_key for item in items):
        return {"group_id": group_id, "status": "failed", "error": "提交组包含多个用户，已停止提交"}
    group_record = {
        **group,
        "owner_type": owner_type,
        "owner_id": owner_id,
        "owner_key": owner_key,
        "submission_rule_version": SITE_SUBMIT_RULE_VERSION,
        "parent_group_id": parent_group_id,
        "submission_run_id": submission_run_id,
        "manifest_id": manifest_id,
        "chunk_index": chunk_index,
        "chunk_count": chunk_count,
        "requested_count": requested_count,
        "status": "dry_run" if dry_run else "submitting",
        "updated_at": now_iso(),
    }
    update_submission_manifest_group(
        manifest_id,
        group_id,
        "dry_run" if dry_run else "submitting",
        {"requested_count": requested_count},
    )
    if process_job_id:
        touch_process_job(
            process_job_id,
            phase="site_submit",
            active_submission_run_id=manifest_id or submission_run_id,
            active_submission_group_id=group_id,
        )
    write_json(web_submit_group_path(group_id, owner_type, owner_id), group_record)
    if dry_run:
        for item in items:
            mark_site_submit_version(
                item["id"],
                item["version"],
                "dry_run",
                {
                    "group_id": group_id,
                    "file": item.get("file", ""),
                    "owner_type": owner_type,
                    "owner_id": owner_id,
                    "owner_key": owner_key,
                    "task_instance_id": item.get("task_instance_id", ""),
                    "submission_rule_version": SITE_SUBMIT_RULE_VERSION,
                    "manifest_id": manifest_id,
                    "parent_group_id": parent_group_id,
                    "submission_run_id": submission_run_id,
                    "chunk_index": chunk_index,
                    "chunk_count": chunk_count,
                    "requested_count": requested_count,
                },
                cfg=cfg,
            )
    if dry_run:
        return {
            "group_id": group_id,
            "status": "dry_run",
            "count": requested_count,
            "requested_count": requested_count,
            "parent_group_id": parent_group_id,
            "chunk_index": chunk_index,
            "chunk_count": chunk_count,
            "items": items,
        }
    # Internal task IDs may contain an owner prefix. Stage temporary copies
    # under remote-approved source IDs and persist the exact file mapping
    # before launching the browser helper.
    attempt_id = f"attempt_{int(time.time() * 1000)}_{secrets.token_hex(5)}"
    attempt_path = site_submit_attempt_path(attempt_id)
    staged_dir = Path(tempfile.mkdtemp(prefix=f"upload_{group_id}_", dir=str(SITE_SUBMIT_TMP_DIR)))
    upload_files: list[str] = []
    upload_items: list[dict[str, Any]] = []
    try:
        for item in items:
            source = Path(str(item.get("file") or ""))
            item_id = clean_cell(item.get("id"))
            item_version = clean_cell(item.get("version"))
            meta = read_meta(item_id)
            source_book_id = site_submit_upload_name(meta, item_id)
            upload_name = source_book_id + source.suffix.lower()
            target = staged_dir / upload_name
            shutil.copy2(source, target)
            upload_files.append(str(target))
            known_confirmed_hashes = []
            for confirmed_version in site_submit_history_confirmed_versions(item_id, cfg=cfg, meta=meta):
                if confirmed_version == item_version:
                    continue
                confirmed_hash = site_submit_canonical_text_sha256(submit_version_path(item_id, confirmed_version))
                if confirmed_hash and confirmed_hash not in known_confirmed_hashes:
                    known_confirmed_hashes.append(confirmed_hash)
            upload_items.append(
                {
                    "book_id": item_id,
                    "source_book_id": source_book_id,
                    "version": item_version,
                    "remote_name": upload_name,
                    "upload_path": str(target),
                    "file": str(source),
                    "file_sha256": site_submit_file_sha256(source),
                    "canonical_sha256": site_submit_canonical_text_sha256(source),
                    "known_confirmed_hashes": known_confirmed_hashes,
                    "platform_id": clean_cell((group.get("summary") or {}).get("platform_id")),
                    "platform_name": clean_cell((group.get("summary") or {}).get("platform_name")),
                    "organization": clean_cell((group.get("summary") or {}).get("organization")),
                    "gender": clean_cell((group.get("summary") or {}).get("gender")),
                    "gender_value": clean_cell((group.get("summary") or {}).get("gender_value")),
                    "style": clean_cell((group.get("summary") or {}).get("style")),
                    "style_value": clean_cell((group.get("summary") or {}).get("style_value")),
                }
            )
    except Exception as exc:
        shutil.rmtree(staged_dir, ignore_errors=True)
        error = f"准备网站上传文件失败：{exc}"
        for item in items:
            mark_site_submit_version(
                item["id"],
                item["version"],
                "failed",
                {
                    "group_id": group_id,
                    "file": item.get("file", ""),
                    "owner_type": owner_type,
                    "owner_id": owner_id,
                    "owner_key": owner_key,
                    "task_instance_id": item.get("task_instance_id", ""),
                    "submission_rule_version": SITE_SUBMIT_RULE_VERSION,
                    "request_sent": False,
                    "response_received": False,
                    "failure_kind": "local_staging_failed",
                    "retryable": True,
                    "error": error,
                },
                cfg=cfg,
            )
        group_record.update(
            {
                "status": "failed",
                "finished_at": now_iso(),
                "request_sent": False,
                "response_received": False,
                "failure_kind": "local_staging_failed",
                "retryable": True,
                "error": error,
            }
        )
        write_json(web_submit_group_path(group_id, owner_type, owner_id), group_record)
        return {
            "group_id": group_id,
            "status": "failed",
            "requested_count": requested_count,
            "success_count": 0,
            "failed_count": requested_count,
            "unknown_count": 0,
            "request_sent": False,
            "response_received": False,
            "failure_kind": "local_staging_failed",
            "retryable": True,
            "error": error,
        }
    write_json(
        attempt_path,
        {
            "attempt_id": attempt_id,
            "state": "prepared",
            "prepared_at": now_iso(),
            "updated_at": now_iso(),
            "owner_type": owner_type,
            "owner_id": owner_id,
            "owner_key": owner_key,
            "target_key": site_submit_target_key(cfg),
            "group_id": group_id,
            "parent_group_id": parent_group_id,
            "manifest_id": manifest_id,
            "submission_run_id": submission_run_id,
            "request_sent": False,
            "response_received": False,
            "items": upload_items,
        },
    )
    group_record["attempt_id"] = attempt_id
    group_record["attempt_journal_path"] = str(attempt_path)
    write_json(web_submit_group_path(group_id, owner_type, owner_id), group_record)
    update_submission_manifest_group(
        manifest_id,
        group_id,
        "submitting",
        {
            "attempt_id": attempt_id,
            "request_sent": False,
            "response_received": False,
            "requested_count": requested_count,
        },
    )
    for item, upload_item in zip(items, upload_items):
        mark_site_submit_version(
            item["id"],
            item["version"],
            "submitting",
            {
                "group_id": group_id,
                "file": item.get("file", ""),
                "remote_name": upload_item.get("remote_name", ""),
                "file_sha256": upload_item.get("file_sha256", ""),
                "canonical_sha256": upload_item.get("canonical_sha256", ""),
                "owner_type": owner_type,
                "owner_id": owner_id,
                "owner_key": owner_key,
                "task_instance_id": item.get("task_instance_id", ""),
                "submission_rule_version": SITE_SUBMIT_RULE_VERSION,
                "manifest_id": manifest_id,
                "parent_group_id": parent_group_id,
                "submission_run_id": submission_run_id,
                "chunk_index": chunk_index,
                "chunk_count": chunk_count,
                "requested_count": 1,
                "attempt_id": attempt_id,
                "attempt_journal_path": str(attempt_path),
                "request_sent": False,
                "response_received": False,
            },
            cfg=cfg,
        )
    payload = {
        "settings": {**cfg, "_active_profile": dict(group.get("profile") or {})},
        "task": dict(items[0].get("task") or {}),
        "files": upload_files,
        "upload_items": upload_items,
        "attempt_journal_path": str(attempt_path),
    }
    attempt: dict[str, Any] = {}
    code = -1
    lines: list[str] = []
    parsed: dict[str, Any] = {}
    try:
        dispatch_record = read_site_submit_attempt(str(attempt_path))
        if dispatch_record:
            dispatch_record["helper_dispatch_at"] = now_iso()
            dispatch_record["updated_at"] = now_iso()
            write_json(attempt_path, dispatch_record)
        code, lines, parsed = run_site_submit_helper(payload)
        attempt = read_site_submit_attempt(str(attempt_path))
    except Exception as exc:
        attempt = read_site_submit_attempt(str(attempt_path))
        request_was_sent = bool(attempt.get("request_sent") or attempt.get("request_sent_at"))
        response_was_received = bool(attempt.get("response_received") or attempt.get("response_received_at"))
        lines = [f"网站提交助手异常：{exc}"]
        parsed = {
            "success": False,
            "confirmed": False,
            "status": "unknown" if request_was_sent else "failed",
            "failure_kind": "helper_crashed_after_request" if request_was_sent else "helper_start_failed",
            "retryable": not request_was_sent,
            "request_sent": request_was_sent,
            "response_received": response_was_received,
            "error": str(exc),
        }
    finally:
        shutil.rmtree(staged_dir, ignore_errors=True)
    parsed = dict(parsed or {}) if isinstance(parsed, dict) else {}
    if isinstance(parsed.get("helper_result"), dict):
        parsed = {**dict(parsed.get("helper_result") or {}), **parsed}
    if isinstance(attempt.get("result"), dict):
        attempt_result = dict(attempt.get("result") or {})
        if not isinstance(parsed.get("item_results"), list) and isinstance(attempt_result.get("item_results"), list):
            parsed["item_results"] = attempt_result.get("item_results")
        for key in ("request_sent", "response_received", "status", "failure_kind", "retryable", "error"):
            if parsed.get(key) in (None, "") and attempt_result.get(key) not in (None, ""):
                parsed[key] = attempt_result.get(key)
    attempt_response = attempt.get("response") if isinstance(attempt.get("response"), dict) else {}
    if not isinstance(parsed.get("item_results"), list) and isinstance(attempt_response.get("item_results"), list):
        parsed["item_results"] = attempt_response.get("item_results")
    request_sent = bool(parsed.get("request_sent") or attempt.get("request_sent") or attempt.get("request_sent_at"))
    response_received = bool(
        parsed.get("response_received") or attempt.get("response_received") or attempt.get("response_received_at")
    )
    confirmation = parsed.get("confirmation") if isinstance(parsed.get("confirmation"), dict) else {}
    group_failure_kind = clean_cell(parsed.get("failure_kind"))
    group_error = clean_cell(parsed.get("error")) or "\n".join(lines[-12:]) or f"提交助手退出码 {code}"
    helper_rows = [dict(item) for item in normalize_items(parsed.get("item_results")) if isinstance(item, dict)]
    helper_by_identity: dict[tuple[str, str], dict[str, Any]] = {}
    helper_by_name: dict[str, dict[str, Any]] = {}
    for row in helper_rows:
        identity = (clean_cell(row.get("book_id")), normalize_submit_version(row.get("version")))
        if all(identity):
            helper_by_identity[identity] = row
        remote_name = Path(clean_cell(row.get("remote_name"))).name.lower()
        if remote_name:
            helper_by_name[remote_name] = row
            helper_by_name[Path(remote_name).stem] = row

    item_results: list[dict[str, Any]] = []
    for item, upload_item in zip(items, upload_items):
        identity = (clean_cell(item.get("id")), normalize_submit_version(item.get("version")))
        remote_name = Path(clean_cell(upload_item.get("remote_name"))).name.lower()
        helper_row = helper_by_identity.get(identity) or helper_by_name.get(remote_name) or helper_by_name.get(Path(remote_name).stem)
        helper_row = dict(helper_row or {})
        row_status = clean_cell(helper_row.get("status"))
        confirmed = bool(row_status == "submitted" and helper_row.get("confirmed") is True)
        if confirmed:
            item_status = "submitted"
        elif row_status == "failed":
            item_status = "failed"
        elif row_status in {"unknown", "ambiguous", "absent"}:
            item_status = "unknown"
        elif parsed.get("success") is True and parsed.get("confirmed") is True and requested_count == 1:
            item_status = "submitted"
            confirmed = True
        elif request_sent:
            item_status = "unknown"
        else:
            item_status = "failed"
        item_error = "" if confirmed else clean_cell(helper_row.get("error")) or group_error
        item_failure_kind = clean_cell(helper_row.get("failure_kind")) or group_failure_kind
        item_retryable = bool(item_status == "failed" and item_failure_kind not in {"waiting_config", "site_contract_changed", "auth_expired"})
        details = {
            "group_id": group_id,
            "file": item.get("file", ""),
            "remote_name": upload_item.get("remote_name", ""),
            "file_sha256": upload_item.get("file_sha256", ""),
            "canonical_sha256": upload_item.get("canonical_sha256", ""),
            "profile": group.get("summary", {}),
            "owner_type": owner_type,
            "owner_id": owner_id,
            "owner_key": owner_key,
            "task_instance_id": item.get("task_instance_id", ""),
            "submission_rule_version": SITE_SUBMIT_RULE_VERSION,
            "manifest_id": manifest_id,
            "parent_group_id": parent_group_id,
            "submission_run_id": submission_run_id,
            "chunk_index": chunk_index,
            "chunk_count": chunk_count,
            "requested_count": 1,
            "success_count": 1 if confirmed else 0,
            "failed_count": 1 if item_status == "failed" else 0,
            "partial_acceptance": False,
            "remote_result_unknown": item_status == "unknown",
            "failure_kind": item_failure_kind,
            "retryable": item_retryable,
            "confirmed": confirmed,
            "site_confirmed": confirmed,
            "confirmation": {
                **confirmation,
                "confirmed": confirmed,
                "success": confirmed,
                "receipt": clean_cell(helper_row.get("receipt")),
                "remote_ids": helper_row.get("remote_ids") or [],
            },
            "attempt_id": attempt_id,
            "attempt_journal_path": str(attempt_path),
            "request_sent": request_sent,
            "response_received": response_received,
            "helper_output_tail": lines[-20:],
            "error": item_error,
        }
        if isinstance(helper_row.get("reconciliation"), dict):
            details["reconciliation"] = helper_row.get("reconciliation")
        mark_site_submit_version(item["id"], item["version"], item_status, details, cfg=cfg)
        if item_status == "unknown":
            SITE_SUBMIT_RECONCILE_WAKE_EVENT.set()
        if item_status == "failed" and item_failure_kind == "waiting_config":
            item_meta = read_meta(identity[0])
            if item_meta:
                record_site_submit_preflight(
                    identity[0],
                    identity[1],
                    item_meta,
                    cfg,
                    "waiting_config",
                    item_error,
                    reason="organization_rejected",
                    blocking=True,
                )
        item_results.append(
            {
                **helper_row,
                "id": identity[0],
                "book_id": identity[0],
                "version": identity[1],
                "remote_name": upload_item.get("remote_name", ""),
                "status": item_status,
                "confirmed": confirmed,
                "failure_kind": item_failure_kind,
                "retryable": item_retryable,
                "error": item_error,
            }
        )

    success_count = sum(1 for item in item_results if item.get("status") == "submitted")
    failed_count = sum(1 for item in item_results if item.get("status") == "failed")
    unknown_count = sum(1 for item in item_results if item.get("status") == "unknown")
    ok = success_count == requested_count and requested_count > 0
    status = "submitted" if ok else "unknown" if unknown_count else "partial" if success_count else "failed"
    partial_acceptance = 0 < success_count < requested_count
    retryable = bool(not unknown_count and failed_count and all(item.get("retryable") for item in item_results if item.get("status") == "failed"))
    failure_kind = next((clean_cell(item.get("failure_kind")) for item in item_results if clean_cell(item.get("failure_kind"))), group_failure_kind)
    error = "" if ok else next((clean_cell(item.get("error")) for item in item_results if clean_cell(item.get("error"))), group_error)
    group_record.update(
        {
            "status": status,
            "finished_at": now_iso(),
            "helper_output": lines[-120:],
            "helper_result": parsed,
            "attempt_id": attempt_id,
            "attempt_journal_path": str(attempt_path),
            "request_sent": request_sent,
            "response_received": response_received,
            "confirmation": confirmation,
            "confirmed": ok,
            "partial_acceptance": partial_acceptance,
            "remote_result_unknown": bool(unknown_count),
            "failure_kind": failure_kind,
            "retryable": retryable,
            "requested_count": requested_count,
            "success_count": success_count,
            "failed_count": failed_count,
            "unknown_count": unknown_count,
            "item_results": item_results,
            "error": error,
        }
    )
    write_json(web_submit_group_path(group_id, owner_type, owner_id), group_record)
    return {
        "group_id": group_id,
        "status": status,
        "count": requested_count,
        "requested_count": requested_count,
        "success_count": success_count,
        "failed_count": failed_count,
        "unknown_count": unknown_count,
        "partial_acceptance": partial_acceptance,
        "parent_group_id": parent_group_id,
        "submission_run_id": submission_run_id,
        "chunk_index": chunk_index,
        "chunk_count": chunk_count,
        "items": items,
        "item_results": item_results,
        "attempt_id": attempt_id,
        "request_sent": request_sent,
        "response_received": response_received,
        "error": error,
        "failure_kind": failure_kind,
        "retryable": retryable,
        "helper_output": lines[-30:],
        "parsed": parsed,
    }


def resolve_web_submit_ids(req: WebSubmitRequest) -> list[str]:
    mode = clean_cell(req.mode) or "selected"
    if mode == "all":
        return visible_task_ids()
    if mode == "failed":
        ids = []
        for book_id in visible_task_ids():
            summary = web_submit_summary(book_id)
            if summary.get("site_submit_status") == "failed" or summary.get("site_submit_failed_versions"):
                ids.append(book_id)
        return ids
    seen = set()
    result = []
    for item in req.ids or []:
        book_id = safe_book_id(item)
        if book_id and book_id not in seen and task_visible_to_current(read_meta(book_id)):
            seen.add(book_id)
            result.append(book_id)
    return result


def preview_site_submit(req: WebSubmitRequest) -> dict[str, Any]:
    ids = resolve_web_submit_ids(req)
    owner_batches, missing_ids = split_submit_ids_by_owner(ids)
    combined = {
        "groups": [],
        "skipped": [{"id": book_id, "status": "failed", "reason": "task_missing"} for book_id in missing_ids],
        "deferred_items": [],
        "versions": [],
        "requested_items": [],
        "planned_items": [],
        "missing_items": [],
        "plan_complete": True,
    }

    def build_owner(owner_ids: list[str]) -> dict[str, Any]:
        cfg = web_submit_config()
        return build_site_submit_plan(
            owner_ids,
            req.versions or cfg.get("submit_versions"),
            cfg,
            force=req.force,
            mark_failures=False,
        )

    for _owner_key, owner_ids in owner_batches:
        owner_plan = run_in_task_access_context(owner_ids[0], build_owner, owner_ids)
        for key in ("groups", "skipped", "deferred_items", "requested_items", "planned_items", "missing_items"):
            combined[key].extend(normalize_items(owner_plan.get(key)))
        for version in owner_plan.get("versions") or []:
            if version not in combined["versions"]:
                combined["versions"].append(version)
        combined["plan_complete"] = combined["plan_complete"] and owner_plan.get("plan_complete", True)
    return {"ok": True, "requested": len(ids), **combined}


def execute_site_submit_group_with_retries(group: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    owner_key = clean_cell(group.get("owner_key")) or site_submit_owner_key(group.get("owner_type", ""), group.get("owner_id", ""))
    circuit = site_submit_account_circuit_state(cfg)
    if site_submit_account_circuit_open(cfg):
        return {
            "group_id": group.get("group_id", ""),
            "status": "deferred",
            "reason": "site_account_circuit_open",
            "failure_kind": clean_cell(circuit.get("failure_kind")) or "site_contract_changed",
            "retryable": False,
            "next_retry_at": clean_cell(circuit.get("next_probe_at")),
            "error": clean_cell(circuit.get("error")) or "网站账号提交已暂停，等待页面契约探测",
        }
    # A user account has one shared browser session state.  Keep its upload
    # requests single-filed while allowing different owners to run in parallel.
    semaphore = site_submit_owner_semaphore(owner_key, 1)
    if not semaphore.acquire(timeout=300):
        return {"group_id": group.get("group_id", ""), "status": "failed", "error": "等待网站提交并发槽超时"}
    owner_lock = site_submit_owner_lock(owner_key)
    owner_lock_acquired = False
    process_lock = None
    process_lock_acquired = False
    try:
        owner_lock.acquire()
        owner_lock_acquired = True
        process_lock_name = f"site_submit_{owner_key}"
        process_lock = CrossProcessFileLock(process_lock_name)
        if not process_lock.acquire(timeout=300):
            return {"group_id": group.get("group_id", ""), "status": "failed", "error": "等待同一账号的网站提交锁超时"}
        process_lock_acquired = True
        # The circuit may have been reopened while this caller was waiting for
        # the account lock.  Recheck here so an expired circuit permits exactly
        # one probe instead of letting every queued caller hit a changed site.
        circuit = site_submit_account_circuit_state(cfg)
        if site_submit_account_circuit_open(cfg):
            return {
                "group_id": group.get("group_id", ""),
                "status": "deferred",
                "reason": "site_account_circuit_open",
                "failure_kind": clean_cell(circuit.get("failure_kind")) or "site_contract_changed",
                "retryable": False,
                "next_retry_at": clean_cell(circuit.get("next_probe_at")),
                "error": clean_cell(circuit.get("error")) or "网站账号提交已暂停，等待页面契约探测",
            }
        active_group = dict(group)
        pending_items = []
        stale_items = 0
        unknown_items = 0
        for item in normalize_items(group.get("items")):
            if not isinstance(item, dict):
                continue
            item_instance = clean_cell(item.get("task_instance_id"))
            latest_instance = current_task_instance_id(clean_cell(item.get("id")))
            if item_instance and latest_instance and item_instance != latest_instance:
                stale_items += 1
                continue
            item_id = clean_cell(item.get("id"))
            item_version = clean_cell(item.get("version"))
            item_meta = read_meta(item_id)
            if site_submit_history_has_confirmed(item_id, item_version, cfg=cfg, meta=item_meta):
                continue
            if site_submit_history_has_unknown(item_id, item_version, cfg=cfg, meta=item_meta):
                unknown_items += 1
                continue
            latest = read_web_submit_result(item_id, item_meta)
            versions = latest.get("versions") if isinstance(latest.get("versions"), dict) else {}
            current = versions.get(item_version)
            if site_submit_version_confirmed(current):
                continue
            if isinstance(current, dict) and clean_cell(current.get("status")) == "unknown":
                unknown_items += 1
                continue
            pending_items.append(dict(item))
        if not pending_items:
            return {
                "group_id": group.get("group_id", ""),
                "status": "skipped",
                "reason": "remote_confirmation_required" if unknown_items else "stale_task_instance" if stale_items else "already_submitted_after_lock",
                "count": 0,
                "items": [],
            }
        active_group["items"] = pending_items
        active_group["files"] = [clean_cell(item.get("file")) for item in pending_items]

        result: dict[str, Any] = {}
        last_error = ""
        retries = max(0, parse_int(cfg.get("retries"), 1))
        for attempt in range(1, retries + 2):
            retry_items: list[dict[str, Any]] = []
            retry_unknown = False
            for item in normalize_items(active_group.get("items")):
                if not isinstance(item, dict):
                    continue
                item_id = clean_cell(item.get("id"))
                item_version = clean_cell(item.get("version"))
                item_meta = read_meta(item_id)
                if site_submit_history_has_confirmed(item_id, item_version, cfg=cfg, meta=item_meta):
                    continue
                if site_submit_history_has_unknown(item_id, item_version, cfg=cfg, meta=item_meta):
                    retry_unknown = True
                    continue
                retry_items.append(dict(item))
            if retry_unknown:
                return {
                    **result,
                    "group_id": group.get("group_id", ""),
                    "status": "unknown",
                    "reason": "remote_confirmation_required",
                    "retryable": False,
                }
            if not retry_items:
                return {
                    **result,
                    "group_id": group.get("group_id", ""),
                    "status": "submitted",
                    "reason": "confirmed_after_previous_attempt",
                    "retryable": False,
                }
            attempt_group = dict(active_group)
            attempt_group["items"] = retry_items
            attempt_group["files"] = [clean_cell(item.get("file")) for item in retry_items]
            result = execute_site_submit_group(attempt_group, cfg, dry_run=False)
            result["attempt"] = attempt
            result_failure_kind = clean_cell(result.get("failure_kind"))
            if result_failure_kind in {"site_contract_changed", "auth_expired"}:
                parsed_result = result.get("parsed") if isinstance(result.get("parsed"), dict) else {}
                open_site_submit_account_circuit(
                    cfg,
                    result_failure_kind,
                    clean_cell(result.get("error")),
                    owner_key=owner_key,
                    debug_artifacts=(parsed_result or {}).get("debug_artifacts")
                    if isinstance((parsed_result or {}).get("debug_artifacts"), dict)
                    else {},
                )
            else:
                attempt_record = read_site_submit_attempt(result.get("attempt_id"))
                if (
                    clean_cell(result.get("status")) == "submitted"
                    or bool(result.get("request_sent"))
                    or bool(attempt_record.get("preflight_passed_at"))
                ):
                    close_site_submit_account_circuit(cfg)
            if result.get("status") == "submitted":
                return result
            if result.get("status") == "unknown":
                return result
            if result.get("retryable") is False or clean_cell(result.get("failure_kind")) == "waiting_config":
                return result
            last_error = result.get("error", "")
            if attempt <= retries:
                time.sleep(1.0 * attempt)
        return {**result, "error": last_error}
    finally:
        if process_lock_acquired and process_lock is not None:
            process_lock.release()
        if owner_lock_acquired:
            owner_lock.release()
        semaphore.release()


def execute_site_submit_plan(plan: dict[str, Any], cfg: dict[str, Any], dry_run: bool = False) -> list[dict[str, Any]]:
    results = []
    groups = [group for group in normalize_items(plan.get("groups")) if isinstance(group, dict)]
    if dry_run:
        for group in groups:
            result = execute_site_submit_group(group, cfg, dry_run=True)
            record_submission_manifest_result(group, result)
            results.append(result)
    else:
        workers = max(1, min(parse_int(cfg.get("parallel_upload_workers"), 1), 4))
        owner_groups: dict[str, list[dict[str, Any]]] = {}
        for group in groups:
            owner_key = clean_cell(group.get("owner_key")) or site_submit_owner_key(group.get("owner_type", ""), group.get("owner_id", ""))
            owner_groups.setdefault(owner_key, []).append(group)

        def run_owner_groups(owner_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            owner_results: list[dict[str, Any]] = []
            blocked_kind = ""
            for group in owner_items:
                if blocked_kind:
                    result = {
                        "group_id": group.get("group_id", ""),
                        "status": "deferred",
                        "reason": "site_account_circuit_open",
                        "failure_kind": blocked_kind,
                        "retryable": False,
                        "error": "同一网站账号已因页面契约或登录异常暂停本轮提交",
                    }
                    record_submission_manifest_result(group, result)
                    owner_results.append(result)
                    continue
                result = execute_site_submit_group_with_retries(group, cfg)
                record_submission_manifest_result(group, result)
                owner_results.append(result)
                if clean_cell(result.get("failure_kind")) in {"site_contract_changed", "auth_expired"}:
                    blocked_kind = clean_cell(result.get("failure_kind"))
            return owner_results

        owner_items = list(owner_groups.values())
        if workers > 1 and len(owner_items) > 1:
            with ThreadPoolExecutor(max_workers=min(workers, len(owner_items))) as executor:
                future_map = {executor.submit(run_owner_groups, items): items for items in owner_items}
                for future in as_completed(future_map):
                    try:
                        results.extend(future.result())
                    except Exception as exc:
                        for group in future_map[future]:
                            result = {"group_id": group.get("group_id", ""), "status": "failed", "error": str(exc)}
                            record_submission_manifest_result(group, result)
                            results.append(result)
        else:
            for items in owner_items:
                results.extend(run_owner_groups(items))
    return results


def submit_site_tasks_for_ids(req: WebSubmitRequest, ids: list[str]) -> dict[str, Any]:
    cfg = web_submit_config()
    if not cfg.get("enabled", True):
        raise ValueError("网站提交未启用")
    plan = build_site_submit_plan(ids, req.versions or cfg.get("submit_versions"), cfg, force=req.force, mark_failures=True)
    manifest = persist_submission_manifest(plan, reason="manual_submit")
    missing_items = [item for item in normalize_items(plan.get("missing_items")) if isinstance(item, dict)]
    results = execute_site_submit_plan(plan, cfg, dry_run=req.dry_run)
    if missing_items:
        results.append(
            {
                "status": "failed",
                "reason": "submission_plan_incomplete",
                "error": "submission plan lost an internal item; ready groups were still executed",
                "missing_items": missing_items,
            }
        )
    if not req.dry_run:
        # Manual submission uses the same result ledger as the automatic
        # queue, but historically skipped the queue/task-state reconciliation
        # performed by submit_ready_tasks_batch().  Reconcile every requested
        # task even when every version was skipped by the duplicate guard, so
        # a confirmed upload cannot remain displayed as failed/pending.
        for book_id in ids:
            refresh_queue_status_after_submit(book_id, cfg)
    success = sum(1 for item in results if item.get("status") == "submitted")
    failed = sum(1 for item in results if item.get("status") in {"failed", "unknown", "partial", "deferred"})
    return {
        "ok": failed == 0,
        "requested": len(ids),
        "group_count": len(plan["groups"]),
        "success_groups": success,
        "failed_groups": failed,
        "skipped": plan["skipped"],
        "results": results,
        "submission_run_id": manifest.get("submission_run_id", ""),
    }


def submit_site_tasks(req: WebSubmitRequest) -> dict[str, Any]:
    ids = resolve_web_submit_ids(req)
    owner_batches, missing_ids = split_submit_ids_by_owner(ids)
    owner_results: list[dict[str, Any]] = []
    for _owner_key, owner_ids in owner_batches:
        owner_results.append(
            run_in_task_access_context(owner_ids[0], submit_site_tasks_for_ids, req, owner_ids)
        )
    skipped: list[dict[str, Any]] = [
        {"id": book_id, "status": "failed", "reason": "task_missing"} for book_id in missing_ids
    ]
    results: list[dict[str, Any]] = []
    for item in owner_results:
        skipped.extend([dict(row) for row in normalize_items(item.get("skipped")) if isinstance(row, dict)])
        results.extend([dict(row) for row in normalize_items(item.get("results")) if isinstance(row, dict)])
    success_groups = sum(parse_int(item.get("success_groups"), 0) for item in owner_results)
    failed_groups = sum(parse_int(item.get("failed_groups"), 0) for item in owner_results) + len(missing_ids)
    return {
        "ok": all(item.get("ok", True) is not False for item in owner_results) and not missing_ids,
        "requested": len(ids),
        "group_count": sum(parse_int(item.get("group_count"), 0) for item in owner_results),
        "success_groups": success_groups,
        "failed_groups": failed_groups,
        "skipped": skipped,
        "results": results,
        "submission_run_id": next((clean_cell(item.get("submission_run_id")) for item in owner_results if clean_cell(item.get("submission_run_id"))), ""),
    }


def build_site_submit_plan_for_book_versions(
    book_versions: dict[str, list[str]],
    cfg: dict[str, Any],
    *,
    force: bool = False,
    mark_failures: bool = True,
) -> dict[str, Any]:
    groups: dict[str, dict[str, Any]] = {}
    skipped: list[dict[str, Any]] = []
    deferred_items: list[dict[str, Any]] = []
    versions: list[str] = []
    requested_items: list[dict[str, str]] = []
    for book_id, pending_versions in book_versions.items():
        plan = build_site_submit_plan(
            [book_id],
            pending_versions,
            cfg,
            force=force,
            mark_failures=mark_failures,
            split_groups=False,
        )
        skipped.extend(plan.get("skipped") or [])
        deferred_items.extend(
            [dict(item) for item in normalize_items(plan.get("deferred_items")) if isinstance(item, dict)]
        )
        requested_items.extend(
            [dict(item) for item in normalize_items(plan.get("requested_items")) if isinstance(item, dict)]
        )
        for version in plan.get("versions") or []:
            if version not in versions:
                versions.append(version)
        for group in plan.get("groups") or []:
            if not isinstance(group, dict):
                continue
            group_key = clean_cell(group.get("group_key"))
            if not group_key:
                continue
            if group_key not in groups:
                groups[group_key] = copy.deepcopy(group)
                continue
            groups[group_key]["items"].extend(copy.deepcopy(group.get("items") or []))
            groups[group_key]["files"].extend([clean_cell(item) for item in group.get("files") or [] if clean_cell(item)])
    ordered = list(groups.values())
    ordered.sort(key=lambda item: (item["summary"].get("platform_id", ""), item["summary"].get("gender_value", ""), item["summary"].get("style_value", ""), item.get("version", "")))
    ordered = split_site_submit_groups(ordered, cfg)
    planned_items = [
        {"id": clean_cell(item.get("id")), "version": clean_cell(item.get("version"))}
        for group in ordered
        for item in normalize_items(group.get("items"))
        if isinstance(item, dict) and clean_cell(item.get("id")) and clean_cell(item.get("version"))
    ]
    requested_keys = {(item["id"], item["version"]) for item in requested_items}
    planned_keys = {(item["id"], item["version"]) for item in planned_items}
    deferred_keys = {
        (clean_cell(item.get("id")), normalize_submit_version(item.get("version")) or clean_cell(item.get("version")))
        for item in deferred_items
    }
    missing_items = [
        item
        for item in requested_items
        if (item["id"], item["version"]) not in planned_keys
        and (item["id"], item["version"]) not in deferred_keys
    ]
    return {
        "groups": ordered,
        "skipped": skipped,
        "deferred_items": deferred_items,
        "versions": versions,
        "requested_items": requested_items,
        "planned_items": planned_items,
        "missing_items": missing_items,
        "plan_complete": not (requested_keys - planned_keys - deferred_keys),
    }


def refresh_queue_status_after_submit(book_id: str, cfg: dict[str, Any] | None = None) -> None:
    meta = read_meta(book_id)
    if not meta:
        return
    app_cfg = app_config()
    if task_fetch_retry_waiting(meta):
        next_status = "fetch_retry_waiting"
    else:
        summary = web_submit_summary(book_id, meta, cfg=site_submit_config_for_task(book_id, meta))
        next_status = "unknown" if clean_cell(summary.get("site_submit_status")) == "unknown" else ("pending" if task_needs_queue_processing(book_id, app_cfg) else "done")
    if clean_cell(meta.get("queue_status")) == next_status and not clean_cell(meta.get("queue_started_at")):
        return
    meta["queue_status"] = next_status
    meta.pop("queue_started_at", None)
    if next_status == "done":
        meta["status"] = "done"
        meta["queue_finished_at"] = now_iso()
    elif next_status == "unknown":
        meta["status"] = "unknown"
        meta["queue_error"] = clean_cell(summary.get("site_submit_error"))
    elif next_status == "pending" and clean_cell(meta.get("status")) in {"done", "retry_done", "failed", "retrying"}:
        summary = web_submit_summary(book_id, meta, cfg=site_submit_config_for_task(book_id, meta))
        if summary.get("site_submit_failed_versions"):
            meta["status"] = "failed"
        elif summary.get("site_submit_pending_versions") or summary.get("site_submit_waiting_generate_versions"):
            meta["status"] = "partial" if summary.get("site_submit_done_versions") else "pending"
    meta["updated_at"] = now_iso()
    write_meta(book_id, meta)


def split_submit_ids_by_owner(ids: list[str]) -> tuple[list[tuple[str, list[str]]], list[str]]:
    grouped: dict[str, list[str]] = {}
    missing: list[str] = []
    for book_id in ids:
        meta = read_meta(book_id)
        if not meta:
            missing.append(book_id)
            continue
        owner_type, owner_id = task_owner_from_meta(meta)
        owner_key = site_submit_owner_key(owner_type, owner_id)
        grouped.setdefault(owner_key, []).append(book_id)
    return list(grouped.items()), missing


def submit_ready_tasks_batch(
    book_ids: list[str],
    *,
    cfg: dict[str, Any] | None = None,
    force: bool = False,
    require_ai_complete: bool = True,
    progress: Callable[[dict[str, Any]], None] | None = None,
    reason: str = "auto_batch",
    process_job_id: str = "",
) -> dict[str, Any]:
    ids = [safe_book_id(item) for item in book_ids]
    ids = list(dict.fromkeys(item for item in ids if item))
    owner_batches, missing_ids = split_submit_ids_by_owner(ids)
    current_key = process_owner_key()
    if owner_batches and (len(owner_batches) > 1 or owner_batches[0][0] != current_key):
        combined_skipped: list[dict[str, Any]] = [
            {"id": book_id, "status": "skipped", "reason": "task_missing"} for book_id in missing_ids
        ]
        combined_results: list[dict[str, Any]] = []
        combined_book_versions: dict[str, list[str]] = {}
        requested = 0
        group_count = 0
        success_groups = 0
        failed_groups = 0
        ok = True
        for owner_key, owner_ids in owner_batches:
            try:
                owner_result = run_in_task_access_context(
                    owner_ids[0],
                    submit_ready_tasks_batch,
                    owner_ids,
                    cfg=None,
                    force=force,
                    require_ai_complete=require_ai_complete,
                    progress=progress,
                    reason=reason,
                    process_job_id=process_job_id,
                )
            except Exception as exc:
                ok = False
                failed_groups += 1
                error = {"owner_key": owner_key, "status": "failed", "error": str(exc), "items": owner_ids}
                combined_results.append(error)
                append_system_log("site_submit_owner_batch_failed", error)
                continue
            ok = ok and owner_result.get("ok", True) is not False
            requested += parse_int(owner_result.get("requested"), 0)
            group_count += parse_int(owner_result.get("group_count"), 0)
            success_groups += parse_int(owner_result.get("success_groups"), 0)
            failed_groups += parse_int(owner_result.get("failed_groups"), 0)
            combined_skipped.extend([item for item in normalize_items(owner_result.get("skipped")) if isinstance(item, dict)])
            combined_results.extend([item for item in normalize_items(owner_result.get("results")) if isinstance(item, dict)])
            owner_book_versions = owner_result.get("book_versions") if isinstance(owner_result.get("book_versions"), dict) else {}
            for book_id, versions in owner_book_versions.items():
                combined_book_versions[book_id] = list(versions or [])
        return {
            "ok": ok and failed_groups == 0,
            "reason": reason,
            "requested": requested,
            "group_count": group_count,
            "success_groups": success_groups,
            "failed_groups": failed_groups,
            "owner_batch_count": len(owner_batches),
            "book_versions": combined_book_versions,
            "skipped": combined_skipped,
            "results": combined_results,
        }

    cfg = cfg or web_submit_config()
    if not cfg.get("enabled", True):
        return {"ok": True, "skipped": True, "reason": "web_submit_disabled", "requested": 0, "group_count": 0, "results": []}
    workflow = dict(app_config().get("workflow") or {})
    book_versions: dict[str, list[str]] = {}
    skipped: list[dict[str, Any]] = []
    for book_id in ids:
        meta = read_meta(book_id)
        if not meta:
            skipped.append({"id": book_id, "status": "skipped", "reason": "task_missing"})
            continue
        if task_schedule_not_due(meta):
            skipped.append({"id": book_id, "status": "scheduled_waiting", "reason": "schedule_not_due"})
            continue
        if task_original_too_short(book_id, meta):
            min_chars = short_original_min_chars()
            chars = parse_int(meta.get("original_chars"), 0)
            error = short_original_error(chars, min_chars)
            write_web_submit_result(book_id, {"status": "skipped_short_original", "error": error, "versions": {}})
            skipped.append({"id": book_id, "status": "skipped_short_original", "reason": "short_original", "error": error})
            continue
        ai_required = workflow.get("auto_rewrite_after_fetch", True) and clean_cell(meta.get("original_status")) == "done"
        if require_ai_complete and ai_required and not task_ai_generation_complete(book_id, meta):
            skipped.append({"id": book_id, "status": "skipped", "reason": "ai_not_complete"})
            continue
        task_cfg = site_submit_config_for_task(book_id, meta)
        target_versions = task_submission_target_versions(book_id, meta, cfg=task_cfg)
        versions = [
            version for version in target_versions
            if version in task_existing_submit_versions(book_id, meta)
        ]
        if not versions:
            skipped.append({"id": book_id, "status": "skipped", "reason": "no_ready_files"})
            continue
        pending = task_pending_submit_versions(book_id, versions, meta=meta, cfg=task_cfg)
        if not pending:
            skipped.append({"id": book_id, "status": "skipped", "reason": "already_submitted", "versions": versions, "pending_versions": []})
            refresh_queue_status_after_submit(book_id, cfg)
            continue
        book_versions[book_id] = pending
    if not book_versions:
        return {"ok": True, "skipped": skipped, "requested": 0, "group_count": 0, "success_groups": 0, "failed_groups": 0, "results": []}
    plan = build_site_submit_plan_for_book_versions(book_versions, cfg, force=force, mark_failures=True)
    manifest = persist_submission_manifest(plan, reason=reason, process_job_id=process_job_id)
    missing_items = [item for item in normalize_items(plan.get("missing_items")) if isinstance(item, dict)]
    plan_errors: list[dict[str, Any]] = []
    if missing_items:
        by_book: dict[str, list[str]] = {}
        for item in missing_items:
            missing_id = safe_book_id(item.get("id"))
            missing_version = normalize_submit_version(item.get("version"))
            if not missing_id or not missing_version:
                continue
            by_book.setdefault(missing_id, []).append(missing_version)
            append_web_submit_log(
                missing_id,
                "site_submit_plan_incomplete",
                {
                    "version": missing_version,
                    "reason": "submission_item_not_in_group",
                    "submission_rule_version": SITE_SUBMIT_RULE_VERSION,
                },
            )
        incomplete_result = {
            "status": "failed",
            "reason": "submission_plan_incomplete",
            "error": "submission plan lost an internal item; ready groups were still executed",
            "missing_items": missing_items,
        }
        plan_errors.append(incomplete_result)
    if progress:
        progress(
            {
                "type": "submit",
                "status": "running",
                "message": f"批量网站提交：{len(book_versions)} 本按风格/男女频/版本合并为 {len(plan.get('groups') or [])} 个提交组。",
            }
        )
    results = execute_site_submit_plan(plan, cfg, dry_run=False) + plan_errors
    for book_id in book_versions:
        refresh_queue_status_after_submit(book_id, cfg)
    success = sum(1 for item in results if item.get("status") == "submitted")
    failed = sum(1 for item in results if item.get("status") in {"failed", "unknown"})
    return {
        "ok": failed == 0,
        "reason": reason,
        "requested": len(book_versions),
        "group_count": len(plan.get("groups") or []),
        "success_groups": success,
        "failed_groups": failed,
        "book_versions": book_versions,
        "skipped": skipped + list(plan.get("skipped") or []),
        "results": results,
        "submission_run_id": manifest.get("submission_run_id", ""),
    }


def ingest_tasks_only(req: ProcessRequest, *, schedule: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = app_config()
    fixed_styles = styles()
    platform = platform_by_id(req.platform_id)
    fetch_cfg = dict(cfg.get("fetch") or {})
    rewrite = dict(cfg.get("rewrite") or {})
    max_ai_count = int(rewrite.get("max_ai_count") or 5)
    max_txt = int(req.max_txt or fetch_cfg.get("default_max_txt") or 4000)
    ai_count = max(1, min(int(req.ai_count or rewrite.get("default_ai_count") or 1), max_ai_count))
    bookid_only_mode = clean_cell(req.parse_mode) == BOOKID_PARSE_MODE
    parsed_rows = parse_books(
        req.input_text,
        req.column_order,
        fixed_styles,
        parse_mode=req.parse_mode,
        column_preset_id=req.column_preset_id,
    )
    empty_id_count = sum(1 for row in parsed_rows if not row.get("book_id"))
    rows = [apply_current_owner(row) for row in parsed_rows if row.get("book_id")]

    merged: dict[str, dict[str, Any]] = {}
    duplicate_input_count = 0
    for row in rows:
        book_id = row["book_id"]
        if book_id in merged:
            duplicate_input_count += 1
            current = merged[book_id]
            for key, value in row.items():
                if clean_cell(value) and not clean_cell(current.get(key)):
                    current[key] = value
        else:
            merged[book_id] = dict(row)

    schedule_id = clean_cell((schedule or {}).get("schedule_id"))
    run_at = clean_cell((schedule or {}).get("run_at"))
    ingested_at = now_iso()
    scheduled_mode = bool(schedule_id)
    run_at_dt = parse_task_datetime(run_at)
    scheduled_waiting = scheduled_mode and bool(run_at_dt and run_at_dt > dt.datetime.now())
    saved: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for row in merged.values():
        book_id = row["book_id"]
        existing = read_meta(book_id)
        existing_terminal = bool(
            existing
            and (
                clean_cell(existing.get("queue_status")) == "done"
                or clean_cell(existing.get("status")) in {"done", "submitted", "failed", "stopped", "cancelled"}
            )
        )
        if existing and (scheduled_mode or not existing_terminal):
            skipped.append({"book_id": book_id, "status": "skipped_duplicate", "error": "task_exists"})
            continue
        try:
            initial_schedule = None
            if scheduled_mode:
                initial_schedule = {
                    "scheduled_manual_only": False,
                    "queue_source": "scheduled_auto",
                    "queue_status": "scheduled_waiting" if scheduled_waiting else "pending",
                    "status": "scheduled_waiting" if scheduled_waiting else "scheduled_due",
                    "schedule_id": schedule_id,
                    "scheduled_run_at": run_at,
                    "scheduled_execute_at": run_at,
                    "scheduled_created_at": ingested_at,
                }
            meta = merge_task_meta(row, platform, max_txt, ai_count, new_instance=existing_terminal, initial_schedule=initial_schedule)
            if scheduled_mode:
                meta["scheduled_manual_only"] = False
                meta["queue_source"] = "scheduled_auto"
                meta["queue_status"] = "scheduled_waiting" if scheduled_waiting else "pending"
                meta["status"] = "scheduled_waiting" if scheduled_waiting else "scheduled_due"
                meta["schedule_id"] = schedule_id
                meta["scheduled_run_at"] = run_at
                meta["scheduled_execute_at"] = run_at
                meta["scheduled_created_at"] = ingested_at
            else:
                meta["scheduled_manual_only"] = True
                meta["queue_source"] = "scheduled_manual"
                meta["queue_status"] = "manual_pending"
                meta["status"] = "scheduled_pending"
            meta["scheduled_ingested_at"] = ingested_at
            meta["pushed_at"] = ingested_at
            meta["last_pushed_at"] = ingested_at
            if not clean_cell(meta.get("first_pushed_at")):
                meta["first_pushed_at"] = ingested_at
            if not clean_cell(meta.get("style")) or not clean_cell(meta.get("gender")):
                meta["classify_status"] = meta.get("classify_status") or "waiting_classify"
            if meta.get("original_status") != "done":
                meta["original_status"] = meta.get("original_status") or "waiting_fetch"
            if not task_ai_generation_complete(book_id, meta):
                meta["ai_status"] = meta.get("ai_status") or "waiting_original"
            meta["updated_at"] = ingested_at
            write_meta(book_id, meta)
            append_log(book_id, "scheduled_created_task" if scheduled_mode else "scheduled_ingested", {"schedule_id": schedule_id, "run_at": run_at})
            append_realtime_event(
                "schedule_created_task" if scheduled_mode else "schedule_ingested_task",
                {
                    "book_id": book_id,
                    "book_name": meta.get("book_name", ""),
                    "schedule_id": schedule_id,
                    "status": meta.get("queue_status", ""),
                    "message": "定时处理任务已入库，到点自动处理" if scheduled_mode else "定时处理任务已入库，等待手动处理",
                },
            )
            saved.append(meta)
        except ScheduledTaskExistsError:
            skipped.append({"book_id": book_id, "status": "skipped_duplicate", "error": "task_exists"})
        except Exception as exc:
            failed.append({"book_id": book_id, "status": "failed", "error": str(exc)})

    return {
        "ok": not failed,
        "parsed": len(parsed_rows),
        "empty_id_count": empty_id_count,
        "input_duplicate_count": duplicate_input_count,
        "created": len(saved),
        "skipped_duplicate": len(skipped),
        "failed": len(failed),
        "created_ids": [item.get("book_id") for item in saved],
        "skipped": skipped,
        "failures": failed,
        "ingested_at": ingested_at,
        "manual_only": not scheduled_mode,
        "scheduled": scheduled_mode,
    }


def schedule_path(schedule_id: str) -> Path:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(schedule_id))
    return SCHEDULE_DIR / f"{safe_id}.json"


def schedule_owner_from_data(data: dict[str, Any] | None) -> tuple[str, str]:
    data = data or {}
    owner_type = clean_cell(data.get("owner_type")) or OWNER_LOCAL
    owner_id = clean_cell(data.get("owner_id")) or LOCAL_ADMIN_ID
    if owner_type == OWNER_USER:
        return OWNER_USER, owner_id
    return OWNER_LOCAL, owner_id or LOCAL_ADMIN_ID


def schedule_visible_to_current(data: dict[str, Any] | None) -> bool:
    if not data:
        return False
    if local_admin_global_view():
        return True
    owner_type, owner_id = schedule_owner_from_data(data)
    ctx = current_access_context()
    if ctx.get("owner_type") == OWNER_USER:
        return owner_type == OWNER_USER and owner_id == clean_cell(ctx.get("owner_id"))
    return owner_type == OWNER_LOCAL


def schedule_owned_by_current(data: dict[str, Any] | None) -> bool:
    owner_type, owner_id = schedule_owner_from_data(data)
    current_type, current_id = current_owner_type_and_id()
    return owner_type == current_type and owner_id == current_id


def schedule_access_context(data: dict[str, Any]) -> dict[str, Any]:
    owner_type, owner_id = schedule_owner_from_data(data)
    if owner_type == OWNER_USER:
        account = find_account(user_id=owner_id)
        if not account or account.get("deleted", False) is True:
            raise RuntimeError("scheduled_user_missing_or_deleted")
        return {
            "mode": "portal",
            "owner_type": OWNER_USER,
            "owner_id": owner_id,
            "user_id": owner_id,
            "username": clean_cell(account.get("username")),
            "display_name": clean_cell(account.get("display_name")) or clean_cell(account.get("username")),
            "is_local_admin": False,
        }
    return {"mode": "local", "owner_type": OWNER_LOCAL, "owner_id": LOCAL_ADMIN_ID, "is_local_admin": True}


def normalize_schedule(schedule_id: str, data: dict[str, Any]) -> dict[str, Any]:
    data = dict(data or {})
    data["schedule_id"] = clean_cell(data.get("schedule_id")) or schedule_id
    owner_type, owner_id = schedule_owner_from_data(data)
    data["owner_type"] = owner_type
    data["owner_id"] = owner_id
    data["status"] = clean_cell(data.get("status")) or "pending"
    data["created_at"] = clean_cell(data.get("created_at"))
    data["updated_at"] = clean_cell(data.get("updated_at"))
    data["run_at"] = clean_cell(data.get("run_at"))
    return data


def read_schedule(schedule_id: str) -> dict[str, Any]:
    path = schedule_path(schedule_id)
    if not path.exists():
        return {}
    data = read_json(path, {}) or {}
    return normalize_schedule(path.stem, data) if isinstance(data, dict) else {}


def write_schedule(schedule_id: str, data: dict[str, Any]) -> None:
    data = normalize_schedule(schedule_id, data)
    data["updated_at"] = now_iso()
    write_json(schedule_path(schedule_id), data)


def next_schedule_wake_at(now: dt.datetime | None = None) -> dt.datetime | None:
    now = now or dt.datetime.now()
    candidates: list[dt.datetime] = []
    for path in SCHEDULE_DIR.glob("*.json"):
        if not path.is_file():
            continue
        data = read_json(path, {}) or {}
        if not isinstance(data, dict):
            continue
        data = normalize_schedule(path.stem, data)
        status = clean_cell(data.get("status"))
        if status not in {"creating", "pending", "waiting_execute", "paused", "waiting_retry"}:
            continue
        if status == "waiting_retry":
            data = update_schedule_retry_fields(data)
            target = parse_task_datetime(data.get("next_retry_at")) or parse_task_datetime(data.get("run_at"))
        else:
            target = parse_task_datetime(data.get("run_at"))
        if target and target > now:
            candidates.append(target)
    return min(candidates) if candidates else None


def refresh_schedule_wake_timer(target: dt.datetime | None = None) -> None:
    if os.name != "nt":
        return
    target = target or next_schedule_wake_at()
    target_key = target.isoformat(timespec="seconds") if target else ""
    global SCHEDULE_WAKE_TIMER_HANDLE, SCHEDULE_WAKE_TIMER_TARGET
    with SCHEDULE_WAKE_TIMER_LOCK:
        if target_key == SCHEDULE_WAKE_TIMER_TARGET:
            return
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateWaitableTimerW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
            kernel32.CreateWaitableTimerW.restype = wintypes.HANDLE
            kernel32.SetWaitableTimer.argtypes = (
                wintypes.HANDLE,
                ctypes.POINTER(ctypes.c_longlong),
                wintypes.LONG,
                wintypes.LPVOID,
                wintypes.LPVOID,
                wintypes.BOOL,
            )
            kernel32.SetWaitableTimer.restype = wintypes.BOOL
            kernel32.CancelWaitableTimer.argtypes = (wintypes.HANDLE,)
            kernel32.CancelWaitableTimer.restype = wintypes.BOOL
            if SCHEDULE_WAKE_TIMER_HANDLE is None:
                SCHEDULE_WAKE_TIMER_HANDLE = kernel32.CreateWaitableTimerW(None, True, "BatchRewriteScheduleWakeTimer")
            if not SCHEDULE_WAKE_TIMER_HANDLE:
                return
            if target is None:
                kernel32.CancelWaitableTimer(SCHEDULE_WAKE_TIMER_HANDLE)
                SCHEDULE_WAKE_TIMER_TARGET = ""
                return
            delay_seconds = max(1.0, (target - dt.datetime.now()).total_seconds())
            due_time = ctypes.c_longlong(-int(delay_seconds * 10_000_000))
            if kernel32.SetWaitableTimer(SCHEDULE_WAKE_TIMER_HANDLE, ctypes.byref(due_time), 0, None, None, True):
                SCHEDULE_WAKE_TIMER_TARGET = target_key
                append_system_log("schedule_wake_timer_set", {"target": target_key})
        except Exception as exc:
            append_system_log("schedule_wake_timer_failed", {"target": target_key, "error": str(exc)})


def list_schedules(limit: int = 100) -> list[dict[str, Any]]:
    rows: list[tuple[float, dict[str, Any]]] = []
    for path in SCHEDULE_DIR.glob("*.json"):
        if not path.is_file():
            continue
        data = read_json(path, {}) or {}
        if not isinstance(data, dict):
            continue
        data = normalize_schedule(path.stem, data)
        if schedule_visible_to_current(data):
            rows.append((safe_path_mtime(path), public_schedule(data)))
    rows.sort(key=lambda item: item[0], reverse=True)
    return [item for _mtime, item in rows[: max(1, min(parse_int(limit, 100), 300))]]


def public_schedule(data: dict[str, Any]) -> dict[str, Any]:
    data = update_schedule_retry_fields(data)
    account = find_account(user_id=clean_cell(data.get("owner_id"))) if clean_cell(data.get("owner_type")) == OWNER_USER else None
    return {
        "schedule_id": clean_cell(data.get("schedule_id")),
        "run_at": clean_cell(data.get("run_at")),
        "status": clean_cell(data.get("status")),
        "platform_id": clean_cell(data.get("platform_id")),
        "parse_mode": clean_cell(data.get("parse_mode")),
        "column_preset_id": clean_cell(data.get("column_preset_id")),
        "column_order": clean_cell(data.get("column_order")),
        "input_line_count": len([line for line in str(data.get("input_text") or "").splitlines() if clean_cell(line)]),
        "owner_type": clean_cell(data.get("owner_type")),
        "owner_id": clean_cell(data.get("owner_id")),
        "owner_name": clean_cell((account or {}).get("display_name") or (account or {}).get("username")) if account else "local_admin",
        "created_at": clean_cell(data.get("created_at")),
        "updated_at": clean_cell(data.get("updated_at")),
        "started_at": clean_cell(data.get("started_at")),
        "finished_at": clean_cell(data.get("finished_at")),
        "job_id": clean_cell(data.get("job_id")),
        "released_count": parse_int(data.get("released_count"), 0),
        "created_count": parse_int(data.get("created_count"), 0),
        "skipped_duplicate": parse_int(data.get("skipped_duplicate"), 0),
        "skipped": list((data.get("result") or {}).get("skipped") or []),
        "failed": parse_int(data.get("failed"), 0),
        "retry_waiting_count": parse_int(data.get("retry_waiting_count"), 0),
        "next_retry_at": clean_cell(data.get("next_retry_at")),
        "last_fetch_error": clean_cell(data.get("last_fetch_error")),
        "error": clean_cell(data.get("error")),
    }


def schedule_process_request(data: dict[str, Any]) -> ProcessRequest:
    return ProcessRequest(
        platform_id=clean_cell(data.get("platform_id")) or "2",
        input_text=str(data.get("input_text") or ""),
        parse_mode=clean_cell(data.get("parse_mode")) or "smart",
        column_preset_id=clean_cell(data.get("column_preset_id")),
        column_order=clean_cell(data.get("column_order")),
    )


def schedule_created_ids(data: dict[str, Any]) -> list[str]:
    ids = []
    for item in data.get("created_ids") or []:
        book_id = safe_book_id(item)
        if book_id and book_id not in ids:
            ids.append(book_id)
    result = data.get("result") if isinstance(data.get("result"), dict) else {}
    for item in result.get("created_ids") or []:
        book_id = safe_book_id(item)
        if book_id and book_id not in ids:
            ids.append(book_id)
    return ids


def schedule_fetch_retry_summary(data: dict[str, Any]) -> dict[str, Any]:
    schedule_id = clean_cell(data.get("schedule_id"))
    retry_count = 0
    next_times: list[dt.datetime] = []
    last_error = ""
    for book_id in schedule_created_ids(data):
        meta = read_meta(book_id)
        if not meta or clean_cell(meta.get("schedule_id")) != schedule_id:
            continue
        if clean_cell(meta.get("original_status")) != "waiting_fetch_retry":
            continue
        retry_count += 1
        parsed = task_fetch_retry_next_time(meta)
        if parsed:
            next_times.append(parsed)
        last_error = clean_cell(meta.get("original_fetch_last_error") or meta.get("error")) or last_error
    next_retry = min(next_times).isoformat(timespec="seconds") if next_times else ""
    return {"retry_waiting_count": retry_count, "next_retry_at": next_retry, "last_fetch_error": last_error}


def update_schedule_retry_fields(data: dict[str, Any]) -> dict[str, Any]:
    summary = schedule_fetch_retry_summary(data)
    data = dict(data)
    data["retry_waiting_count"] = summary["retry_waiting_count"]
    data["next_retry_at"] = summary["next_retry_at"]
    data["last_fetch_error"] = summary["last_fetch_error"]
    return data


def ensure_schedule_tasks_created(data: dict[str, Any]) -> dict[str, Any]:
    schedule_id = clean_cell(data.get("schedule_id"))
    current = read_schedule(schedule_id)
    if schedule_created_ids(current) or clean_cell(current.get("tasks_created_at")):
        if clean_cell(current.get("status")) in {"creating", "pending"}:
            current["status"] = "waiting_execute"
            write_schedule(schedule_id, current)
            current = read_schedule(schedule_id)
        return current
    token = CURRENT_ACCESS_CONTEXT.set(schedule_access_context(current))
    try:
        result = ingest_tasks_only(schedule_process_request(current), schedule=current)
        current.update(
            {
                "status": "waiting_execute",
                "created_count": result.get("created", 0),
                "skipped_duplicate": result.get("skipped_duplicate", 0),
                "failed": result.get("failed", 0),
                "created_ids": result.get("created_ids", []),
                "result": result,
                "tasks_created_at": now_iso(),
                "error": "",
            }
        )
        write_schedule(schedule_id, current)
        append_realtime_event(
            "schedule_tasks_created",
            {
                "schedule_id": schedule_id,
                "status": "waiting_execute",
                "message": f"定时处理任务已入库：新增 {result.get('created', 0)} 本，到点自动执行。",
            },
        )
        return read_schedule(schedule_id)
    finally:
        CURRENT_ACCESS_CONTEXT.reset(token)


def release_schedule_tasks_for_execution(data: dict[str, Any]) -> list[str]:
    schedule_id = clean_cell(data.get("schedule_id"))
    run_at = parse_task_datetime(data.get("run_at"))
    if not run_at or run_at > dt.datetime.now() or clean_cell(data.get("status")) in {"cancelled", "canceled"}:
        return []
    released: list[str] = []
    for book_id in schedule_created_ids(data):
        meta = read_meta(book_id)
        if not meta:
            continue
        if clean_cell(meta.get("schedule_id")) != schedule_id:
            continue
        if meta.get("manual_required") is True:
            continue
        queue_status = clean_cell(meta.get("queue_status"))
        if queue_status == "scheduled_waiting":
            meta["queue_status"] = "pending"
            meta["status"] = "scheduled_due"
            meta["scheduled_released_at"] = now_iso()
            meta["scheduled_manual_only"] = False
            meta["updated_at"] = now_iso()
            write_meta(book_id, meta)
            append_log(book_id, "schedule_released", {"schedule_id": schedule_id, "run_at": data.get("run_at")})
            append_realtime_event(
                "schedule_released_task",
                {
                    "book_id": book_id,
                    "book_name": meta.get("book_name", ""),
                    "schedule_id": schedule_id,
                    "status": "pending",
                    "message": "定时处理到点，任务已进入自动处理队列",
                },
            )
        elif queue_status == "fetch_retry_waiting" or clean_cell(meta.get("original_status")) == "waiting_fetch_retry":
            if task_fetch_retry_waiting(meta):
                continue
            meta["queue_status"] = "pending"
            meta["status"] = "original_fetch_retry_due"
            meta["original_fetch_retry_due_at"] = now_iso()
            meta.pop("queue_started_at", None)
            meta["updated_at"] = now_iso()
            write_meta(book_id, meta)
            append_log(book_id, "schedule_fetch_retry_released", {"schedule_id": schedule_id, "next_retry_at": meta.get("original_fetch_next_retry_at", "")})
            append_realtime_event(
                "schedule_fetch_retry_released",
                {
                    "book_id": book_id,
                    "book_name": meta.get("book_name", ""),
                    "schedule_id": schedule_id,
                    "status": "pending",
                    "message": "定时抓取重试到点，本轮只抓取 1 次",
                },
            )
        elif not task_needs_queue_processing(book_id, cfg=app_config(), auto_queue=False):
            continue
        released.append(book_id)
    return released


def refresh_running_schedule(data: dict[str, Any]) -> dict[str, Any]:
    if clean_cell(data.get("status")) != "running":
        return data
    job_id = clean_cell(data.get("job_id"))
    job = read_process_job(job_id) if job_id else {}
    job_status = clean_cell(job.get("status"))
    if job_status not in {"done", "partial", "failed", "stopped"}:
        return data
    data = dict(data)
    data = update_schedule_retry_fields(data)
    if parse_int(data.get("retry_waiting_count"), 0) > 0:
        data["status"] = "waiting_retry"
        data["error"] = clean_cell(data.get("last_fetch_error")) or "原文抓取失败，等待下次自动抓取。"
    else:
        data["status"] = "done" if job_status == "done" else job_status
    data["finished_at"] = clean_cell(job.get("finished_at")) or now_iso()
    data["job_status"] = job_status
    if data["status"] != "waiting_retry":
        data["error"] = clean_cell(job.get("error"))
    write_schedule(data["schedule_id"], data)
    append_realtime_event(
        "schedule_done" if data["status"] == "done" else ("schedule_waiting_retry" if data["status"] == "waiting_retry" else "schedule_finished"),
        {
            "schedule_id": data["schedule_id"],
            "status": data["status"],
            "job_id": job_id,
            "message": (
                "定时处理已完成"
                if data["status"] == "done"
                else (
                    f"原文抓取失败，等待下次自动抓取：{data.get('next_retry_at') or '-'}"
                    if data["status"] == "waiting_retry"
                    else f"定时处理结束：{data['status']}"
                )
            ),
        },
    )
    return read_schedule(data["schedule_id"])


def schedule_duplicate_tasks(req: ScheduleCreateRequest) -> list[dict[str, str]]:
    rows = parse_books(req.input_text, req.column_order, styles(), parse_mode=req.parse_mode, column_preset_id=req.column_preset_id)
    duplicates: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        if not row.get("book_id"):
            continue
        owned = apply_current_owner(row)
        book_id = safe_book_id(owned.get("book_id"))
        if not book_id or book_id in seen:
            continue
        seen.add(book_id)
        meta = read_meta(book_id)
        if meta:
            duplicates.append({
                "book_id": source_book_id_from_task_id(meta.get("source_book_id") or book_id),
                "book_name": clean_cell(meta.get("book_name")),
                "status": clean_cell(meta.get("queue_status") or meta.get("status")),
            })
    return duplicates


def create_schedule(req: ScheduleCreateRequest) -> dict[str, Any]:
    with SCHEDULE_LOCK:
        return _create_schedule_locked(req)


def _create_schedule_locked(req: ScheduleCreateRequest) -> dict[str, Any]:
    if not clean_cell(req.input_text):
        raise HTTPException(status_code=400, detail="请输入书籍信息")
    run_at = parse_task_datetime(req.run_at)
    if not run_at:
        raise HTTPException(status_code=400, detail="请选择有效的定时处理时间")
    if run_at <= dt.datetime.now():
        raise HTTPException(status_code=400, detail=f"定时时间必须晚于服务器当前时间（北京时间 {now_iso()}），请重新选择。")
    platform_by_id(req.platform_id)
    duplicates = schedule_duplicate_tasks(req)
    if duplicates and not req.allow_skip_duplicates:
        raise HTTPException(status_code=409, detail={
            "code": "schedule_duplicates",
            "message": f"发现 {len(duplicates)} 本书已有任务；请选择跳过这些书或取消创建。",
            "duplicates": duplicates,
        })
    owner_type, owner_id = current_owner_type_and_id()
    seed = f"{owner_type}|{owner_id}|{req.platform_id}|{req.run_at}|{req.input_text}|{now_iso()}"
    schedule_id = f"sched_{int(time.time() * 1000)}_{hashlib.md5(seed.encode('utf-8')).hexdigest()[:8]}"
    schedule = {
        "schedule_id": schedule_id,
        "owner_type": owner_type,
        "owner_id": owner_id,
        "run_at": run_at.isoformat(timespec="seconds"),
        "platform_id": clean_cell(req.platform_id) or "2",
        "parse_mode": clean_cell(req.parse_mode) or "smart",
        "column_preset_id": clean_cell(req.column_preset_id),
        "column_order": clean_cell(req.column_order),
        "input_text": str(req.input_text or ""),
        "status": "creating",
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "created_by": clean_cell(current_access_context().get("username")) or owner_id,
    }
    write_schedule(schedule_id, schedule)
    schedule = ensure_schedule_tasks_created(schedule)
    append_realtime_event(
        "schedule_created",
        {
            "schedule_id": schedule_id,
            "run_at": schedule["run_at"],
            "status": "waiting_execute",
            "message": "定时处理已创建，任务已入库，到点自动执行",
        },
    )
    refresh_schedule_wake_timer()
    return {"ok": True, "schedule": public_schedule(read_schedule(schedule_id)), "schedules": list_schedules()}


def cancel_schedule(schedule_id: str) -> dict[str, Any]:
    with SCHEDULE_LOCK:
        return _cancel_schedule_locked(schedule_id)


def _cancel_schedule_locked(schedule_id: str) -> dict[str, Any]:
    data = read_schedule(schedule_id)
    if not data:
        raise HTTPException(status_code=404, detail="定时处理记录不存在")
    if not schedule_owned_by_current(data):
        raise HTTPException(status_code=403, detail="无权操作该定时记录")
    status = clean_cell(data.get("status"))
    if status == "running":
        raise HTTPException(status_code=409, detail="定时任务已经开始处理，请先停止当前任务")
    if status not in {"creating", "pending", "waiting_execute", "paused", "waiting_retry"}:
        return {"ok": True, "schedule": public_schedule(data), "schedules": list_schedules()}
    held: list[CrossProcessFileLock] = []
    preserved_ids: list[str] = []
    token = CURRENT_ACCESS_CONTEXT.set(schedule_access_context(data))
    try:
        owner_key = site_submit_owner_key(clean_cell(data.get("owner_type")), clean_cell(data.get("owner_id")))
        submit_lock = CrossProcessFileLock(f"site_submit_{owner_key}")
        if not submit_lock.acquire(timeout=0):
            raise HTTPException(status_code=409, detail="当前账号正在提交任务，请等待提交完成后再取消定时。")
        held.append(submit_lock)
        for book_id in schedule_created_ids(data):
            meta = read_meta(book_id)
            if not meta or clean_cell(meta.get("schedule_id")) != clean_cell(data.get("schedule_id")):
                continue
            lock = task_processing_cross_process_lock(book_id)
            if not lock.acquire(timeout=0):
                raise HTTPException(status_code=409, detail=f"任务 {source_book_id_from_task_id(book_id)} 正在处理，请等待完成后再取消定时。")
            held.append(lock)
            preserved_ids.append(book_id)
        cancelled_at = now_iso()
        data["status"] = "cancelled"
        data["cancelled_at"] = cancelled_at
        write_schedule(data["schedule_id"], data)
        for book_id in preserved_ids:
            meta = read_meta(book_id)
            if not meta or clean_cell(meta.get("schedule_id")) != clean_cell(data.get("schedule_id")):
                continue
            meta["scheduled_cancelled"] = True
            meta["scheduled_cancelled_at"] = cancelled_at
            meta["cancelled_scheduled_execute_at"] = clean_cell(meta.get("scheduled_execute_at") or meta.get("scheduled_run_at"))
            meta.pop("scheduled_execute_at", None)
            meta.pop("scheduled_run_at", None)
            meta["queue_source"] = "scheduled_cancelled"
            meta["queue_status"] = "manual_pending"
            meta["status"] = "scheduled_cancelled"
            meta["updated_at"] = cancelled_at
            write_meta(book_id, meta)
            append_log(book_id, "schedule_cancelled_task_preserved", {"schedule_id": data["schedule_id"]})
    finally:
        for lock in reversed(held):
            lock.release()
        CURRENT_ACCESS_CONTEXT.reset(token)
    append_realtime_event("schedule_cancelled", {"schedule_id": data["schedule_id"], "status": "cancelled", "preserved_count": len(preserved_ids)})
    return {
        "ok": True,
        "schedule": public_schedule(read_schedule(schedule_id)),
        "schedules": list_schedules(),
        "deleted_count": 0,
        "preserved_count": len(preserved_ids),
        "preserved_ids": preserved_ids[:200],
    }


def delete_schedule_record(schedule_id: str) -> dict[str, Any]:
    data = read_schedule(schedule_id)
    if not data:
        raise HTTPException(status_code=404, detail="定时处理记录不存在")
    if not schedule_owned_by_current(data):
        raise HTTPException(status_code=403, detail="无权操作该定时记录")
    status = clean_cell(data.get("status"))
    if status not in {"cancelled", "canceled", "done", "partial", "failed", "stopped"}:
        raise HTTPException(status_code=409, detail="只能删除已取消、已完成或失败的定时记录；不会删除已入库任务。")
    safe_unlink(schedule_path(clean_cell(data.get("schedule_id"))), SCHEDULE_DIR)
    append_realtime_event(
        "schedule_deleted",
        {"schedule_id": clean_cell(data.get("schedule_id")), "status": "deleted", "message": "定时记录已删除，已入库任务保留。"},
    )
    return {"ok": True, "deleted": True, "schedules": list_schedules()}


def execute_due_schedule(data: dict[str, Any]) -> None:
    schedule_id = clean_cell(data.get("schedule_id"))
    current = read_schedule(schedule_id)
    status = clean_cell(current.get("status"))
    if status == "running":
        refresh_running_schedule(current)
        return
    if status not in {"pending", "waiting_execute", "paused", "waiting_retry"}:
        return
    run_at = parse_task_datetime(current.get("run_at"))
    if not run_at or run_at > dt.datetime.now():
        return
    if status == "waiting_retry":
        current = update_schedule_retry_fields(current)
        next_retry_at = parse_task_datetime(current.get("next_retry_at"))
        if next_retry_at and next_retry_at > dt.datetime.now():
            write_schedule(schedule_id, current)
            return
    token = CURRENT_ACCESS_CONTEXT.set(schedule_access_context(current))
    try:
        current = ensure_schedule_tasks_created(current)
        workflow = dict(app_config().get("workflow") or {})
        if not effective_auto_queue_enabled({"workflow": workflow}):
            current["status"] = "paused"
            current["last_pause_reason"] = "auto_queue_disabled"
            current["error"] = "自动队列已暂停，开启全自动后会继续执行。"
            write_schedule(schedule_id, current)
            append_realtime_event(
                "schedule_paused",
                {"schedule_id": schedule_id, "status": "paused", "message": "定时处理到点，但自动队列已暂停"},
            )
            return
        # Owners no longer wait for another identity's queue; each owner has
        # an independent process lock and can progress concurrently.
        if False:
            priority_ids = queued_task_ids(limit=1, auto_queue=True, include_all_owners=True)
            if priority_ids and task_owner_priority(read_meta(priority_ids[0])) == 0:
                current["status"] = "waiting_execute"
                current["last_busy_at"] = now_iso()
                current["error"] = "本机/系统任务优先，定时任务会下一轮继续启动。"
                write_schedule(schedule_id, current)
                append_realtime_event("schedule_busy", {"schedule_id": schedule_id, "status": "waiting_execute", "message": current["error"]})
                return
        due_ids = release_schedule_tasks_for_execution(current)
        if not due_ids:
            current = update_schedule_retry_fields(current)
            if parse_int(current.get("retry_waiting_count"), 0) > 0:
                current["status"] = "waiting_retry"
                current["error"] = clean_cell(current.get("last_fetch_error")) or "原文抓取失败，等待下次自动抓取。"
                write_schedule(schedule_id, current)
                append_realtime_event(
                    "schedule_waiting_retry",
                    {
                        "schedule_id": schedule_id,
                        "status": "waiting_retry",
                        "next_retry_at": current.get("next_retry_at", ""),
                        "message": f"定时处理等待下次自动抓取：{current.get('next_retry_at') or '-'}",
                    },
                )
                return
            current["status"] = "done"
            current["finished_at"] = now_iso()
            current["error"] = ""
            write_schedule(schedule_id, current)
            append_realtime_event(
                "schedule_done",
                {"schedule_id": schedule_id, "status": "done", "message": "定时处理已完成：没有需要继续处理的任务"},
            )
            return
        current["status"] = "running"
        current["started_at"] = clean_cell(current.get("started_at")) or now_iso()
        current["released_count"] = len(due_ids)
        current["error"] = ""
        write_schedule(schedule_id, current)
        result = start_auto_queue_job("schedule_due", due_ids)
        if not result.get("started"):
            current = update_schedule_retry_fields(current)
            if parse_int(current.get("retry_waiting_count"), 0) > 0 and result.get("status") != "busy":
                current["status"] = "waiting_retry"
            else:
                current["status"] = "waiting_execute" if result.get("status") == "busy" else "paused"
            current["last_busy_at"] = now_iso() if result.get("status") == "busy" else clean_cell(current.get("last_busy_at"))
            current["error"] = "当前有任务正在处理，定时任务会下一轮继续启动。" if result.get("status") == "busy" else clean_cell(result.get("status"))
            write_schedule(schedule_id, current)
            append_realtime_event("schedule_busy", {"schedule_id": schedule_id, "status": current["status"], "message": current["error"]})
            return
        current["status"] = "running"
        current["job_id"] = result.get("job_id", "")
        current["job_started_at"] = now_iso()
        write_schedule(schedule_id, current)
        append_realtime_event(
            "schedule_started",
            {
                "schedule_id": schedule_id,
                "status": "running",
                "job_id": result.get("job_id", ""),
                "message": f"定时处理到点启动：{len(due_ids)} 本进入自动流程",
            },
        )
    except Exception as exc:
        current["status"] = "failed"
        current["finished_at"] = now_iso()
        current["error"] = str(exc)
        write_schedule(schedule_id, current)
        append_realtime_event("schedule_failed", {"schedule_id": schedule_id, "status": "failed", "error": str(exc)})
    finally:
        CURRENT_ACCESS_CONTEXT.reset(token)


def schedule_ingest_worker() -> None:
    STARTUP_RECOVERY_DONE.wait()
    last_scan_at = dt.datetime.now()
    while True:
        try:
            if SCHEDULE_LOCK.acquire(blocking=False):
                try:
                    now = dt.datetime.now()
                    if (now - last_scan_at).total_seconds() > SCHEDULE_POLL_SECONDS + SCHEDULE_SLEEP_GAP_SECONDS:
                        append_system_log(
                            "schedule_worker_resumed_after_sleep",
                            {"last_scan_at": last_scan_at.isoformat(timespec="seconds"), "resumed_at": now.isoformat(timespec="seconds")},
                        )
                    last_scan_at = now
                    due: list[dict[str, Any]] = []
                    for path in SCHEDULE_DIR.glob("*.json"):
                        data = read_json(path, {}) or {}
                        if not isinstance(data, dict):
                            continue
                        data = normalize_schedule(path.stem, data)
                        data = refresh_running_schedule(data)
                        status = clean_cell(data.get("status"))
                        if status == "pending" and not schedule_created_ids(data):
                            data = ensure_schedule_tasks_created(data)
                            status = clean_cell(data.get("status"))
                        if status not in {"waiting_execute", "paused", "pending", "waiting_retry"}:
                            continue
                        run_at = parse_task_datetime(data.get("run_at"))
                        if status == "waiting_retry":
                            data = update_schedule_retry_fields(data)
                            next_retry_at = parse_task_datetime(data.get("next_retry_at"))
                            if next_retry_at and next_retry_at > now:
                                write_schedule(data["schedule_id"], data)
                                continue
                        if run_at and run_at <= now:
                            due.append(data)
                    due.sort(key=lambda item: clean_cell(item.get("run_at")))
                    for item in due:
                        execute_due_schedule(item)
                    refresh_schedule_wake_timer()
                finally:
                    SCHEDULE_LOCK.release()
        except Exception as exc:
            append_system_log("schedule_worker_failed", {"error": str(exc)})
        time.sleep(SCHEDULE_POLL_SECONDS)


def submit_ready_task_versions(book_id: str, *, force: bool = False) -> dict[str, Any]:
    cfg = web_submit_config()
    if not cfg.get("enabled", True):
        return {"ok": True, "skipped": True, "reason": "web_submit_disabled", "versions": []}
    meta = read_meta(book_id)
    if not meta:
        return {"ok": False, "skipped": True, "reason": "task_missing", "versions": []}
    if task_schedule_not_due(meta):
        return {"ok": False, "skipped": True, "reason": "schedule_not_due", "versions": []}
    if task_original_too_short(book_id, meta):
        min_chars = short_original_min_chars()
        chars = parse_int(meta.get("original_chars"), 0)
        error = short_original_error(chars, min_chars)
        write_web_submit_result(book_id, {"status": "skipped_short_original", "error": error, "versions": {}})
        return {"ok": True, "skipped": True, "reason": "short_original", "versions": [], "error": error}
    submit_targets = task_submission_target_versions(book_id, meta, cfg=cfg)
    versions = [
        version for version in submit_targets
        if version in task_existing_submit_versions(book_id, meta)
    ]
    if not versions:
        return {"ok": True, "skipped": True, "reason": "no_ready_files", "versions": []}
    # ``force`` may retry a definite failure, but confirmed/unknown ledger
    # entries are never bypassed.
    pending = task_pending_submit_versions(book_id, versions, meta=meta, cfg=cfg)
    if not pending:
        return {"ok": True, "skipped": True, "reason": "already_submitted", "versions": versions, "pending_versions": []}
    result = submit_site_tasks(
        WebSubmitRequest(
            ids=[book_id],
            mode="selected",
            versions=pending,
            force=force,
        )
    )
    result["versions"] = versions
    result["pending_versions"] = pending
    return result


def sync_site_styles_to_ai_styles(style_catalog: list[dict[str, Any]], source: str = "site") -> dict[str, Any]:
    names = unique_list(
        [
            clean_cell(item.get("name") or item.get("style"))
            for item in normalize_items(style_catalog)
            if isinstance(item, dict) and clean_cell(item.get("name") or item.get("style"))
        ]
    )
    if not names:
        raise RuntimeError("网站风格类型为空，已停止同步，避免误删本地风格")
    old_styles = styles()
    added = [item for item in names if item not in old_styles]
    removed = [item for item in old_styles if item not in names]
    backup = {
        "time": now_iso(),
        "source": source,
        "old_styles": old_styles,
        "new_styles": names,
        "added": added,
        "removed": removed,
    }
    style_path = user_styles_path(current_user_id()) if is_user_context() else CONFIG_STYLES
    write_json(CONFIG_STYLE_SYNC_BACKUP, backup)
    write_json(style_path, names)
    invalid_tasks = []
    if removed:
        cfg = app_config()
        auto_reclassify = (cfg.get("workflow") or {}).get("auto_reclassify_invalid_style", True) is not False
        removed_set = set(removed)
        for book_id in all_task_ids():
            meta = read_meta(book_id)
            current_style = clean_cell(meta.get("style"))
            if current_style not in removed_set:
                continue
            meta["style_invalid"] = True
            meta["style_invalid_at"] = now_iso()
            meta["style_error"] = "网站风格类型已删除：" + current_style
            if auto_reclassify:
                meta["style"] = ""
                meta["style_source"] = ""
                meta["classify_status"] = "waiting_reclassify"
            write_meta(book_id, meta)
            append_log(book_id, "style_invalid_after_site_sync", {"removed_style": current_style, "auto_reclassify": auto_reclassify})
            invalid_tasks.append(book_id)
    return {
        "old_count": len(old_styles),
        "new_count": len(names),
        "added": added,
        "removed": removed,
        "invalid_tasks": invalid_tasks,
        "synced_at": backup["time"],
    }


def sync_site_submit_data(mode: str, update_ai_styles: bool = True) -> dict[str, Any]:
    cfg = web_submit_config()
    base_url = clean_cell(cfg.get("base_url")).lower()
    if any(marker in base_url for marker in ("example.invalid", "example.com", "localhost.invalid")):
        raise ValueError(f"网站地址仍是占位地址，拒绝连接：{cfg.get('base_url', '')}")
    flag = "--sync-configs" if mode == "configs" else "--sync-styles"
    code, lines, parsed = run_site_submit_helper({"settings": cfg}, mode_flag=flag)
    if code != 0 or not isinstance(parsed, dict) or not parsed.get("success"):
        raise RuntimeError("\n".join(lines[-12:]) or "网站同步失败")
    if mode == "configs":
        cfg["upload_profiles"] = parsed.get("profiles") or []
        sync_result = {}
    else:
        cfg["style_catalog"] = parsed.get("style_catalog") or []
        sync_result = sync_site_styles_to_ai_styles(cfg["style_catalog"], source="manual_or_auto_site_sync") if update_ai_styles else {}
    save_web_submit_config(cfg)
    return {"ok": True, "settings": web_submit_public_config(cfg), "style_sync": sync_result, "styles": styles(), "output": lines[-20:]}


def maybe_sync_site_styles_before_workflow() -> dict[str, Any]:
    cfg = app_config()
    workflow = dict(cfg.get("workflow") or {})
    web_cfg = web_submit_config()
    if workflow.get("auto_sync_site_styles", True) is False:
        return {"skipped": True, "reason": "auto_sync_site_styles_disabled"}
    if not web_cfg.get("enabled", True):
        return {"skipped": True, "reason": "web_submit_disabled"}
    # Startup, manual processing and owner queues may become ready at the same
    # moment.  One style sync is sufficient; parallel browser helpers can
    # contend for the same site/session and must never hold up AI work.
    if not SITE_STYLE_SYNC_LOCK.acquire(blocking=False):
        return {"skipped": True, "reason": "style_sync_in_progress"}
    try:
        try:
            return sync_site_submit_data("styles", update_ai_styles=True)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
    finally:
        SITE_STYLE_SYNC_LOCK.release()


def schedule_site_style_sync() -> dict[str, Any]:
    """Keep a slow website from blocking task persistence or processing."""
    global SITE_STYLE_SYNC_THREAD
    workflow = dict(app_config().get("workflow") or {})
    if workflow.get("auto_sync_site_styles", True) is False:
        return {"skipped": True, "reason": "auto_sync_site_styles_disabled"}
    if not web_submit_config().get("enabled", True):
        return {"skipped": True, "reason": "web_submit_disabled"}
    with SITE_STYLE_SYNC_SCHEDULE_LOCK:
        if SITE_STYLE_SYNC_LOCK.locked() or (SITE_STYLE_SYNC_THREAD and SITE_STYLE_SYNC_THREAD.is_alive()):
            return {"skipped": True, "reason": "style_sync_in_progress"}
        context = contextvars.copy_context()

        def run_sync() -> None:
            result = context.run(maybe_sync_site_styles_before_workflow)
            if result.get("ok") is False:
                append_system_log("background_style_sync_failed", {"error": clean_cell(result.get("error"))})

        SITE_STYLE_SYNC_THREAD = threading.Thread(target=run_sync, daemon=True)
        SITE_STYLE_SYNC_THREAD.start()
    return {"scheduled": True, "reason": "background_after_task_persist"}


def environment_check() -> dict[str, Any]:
    cfg = web_submit_config()
    python_path = expand_root_path(cfg.get("python_path"), RUNTIME_PYTHON)
    chrome_path = expand_root_path(cfg.get("browser_executable_path"), RUNTIME_CHROME)
    checks = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    add("内置Python", python_path.exists(), token_path(python_path))
    add("内置Chrome", chrome_path.exists(), token_path(chrome_path))
    add("网站提交助手", site_helper_path().exists(), token_path(site_helper_path()))
    if python_path.exists():
        try:
            proc = subprocess.run(
                [str(python_path), "-X", "utf8", "-c", "import fastapi, uvicorn, requests, playwright; print('ok')"],
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            add("Python依赖", proc.returncode == 0, (proc.stdout or "").strip()[-500:])
        except Exception as exc:
            add("Python依赖", False, str(exc))
    else:
        add("Python依赖", False, "Python不存在，无法检查依赖")
    ok = all(item["ok"] for item in checks)
    return {"ok": ok, "checks": checks, "settings": web_submit_public_config(cfg)}


def test_site_submit_visible(req: WebSubmitRequest) -> dict[str, Any]:
    cfg = web_submit_config()
    # Verification must stay isolated from the user's desktop.  The helper's
    # test flow inspects login/config/style/upload controls and returns before
    # selecting a file or clicking the upload button, so headless is enough.
    cfg["browser_mode"] = "headless"
    cfg["browser_background"] = True
    ids = resolve_web_submit_ids(req)
    task = {}
    if ids:
        meta = read_meta(ids[0])
        if meta:
            task = site_submit_task_payload(meta, apply_task_overrides_to_profile(select_site_profile(cfg, meta, "ai1", web_style_value(meta.get("style", ""), cfg), web_gender_pair(meta.get("gender"))[1], web_platform_id(meta)), meta, cfg))
    payload = {"settings": cfg, "task": task, "files": []}
    code, lines, parsed = run_site_submit_helper(payload, mode_flag="--test-flow")
    if code != 0 or not isinstance(parsed, dict) or not parsed.get("success"):
        return {"ok": False, "output": lines[-80:], "result": parsed or {}}
    return {"ok": True, "output": lines[-80:], "result": parsed}


def process_batch(req: ProcessRequest, progress: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    cfg = app_config()
    workflow = dict(cfg.get("workflow") or {})
    steps: list[dict[str, Any]] = []

    def add_step(step: dict[str, Any]) -> None:
        public_step = {key: value for key, value in dict(step or {}).items() if not key.startswith("_")}
        steps.append(public_step)
        if progress:
            progress(step)

    if progress:
        progress({"type": "prepare", "status": "running", "message": "正在读取网站风格配置并解析输入内容。"})
    fixed_styles = styles()
    platform = platform_by_id(req.platform_id)
    fetch_cfg = dict(cfg.get("fetch") or {})
    rewrite = dict(cfg.get("rewrite") or {})
    max_ai_count = int(rewrite.get("max_ai_count") or 5)
    max_txt = int(req.max_txt or fetch_cfg.get("default_max_txt") or 4000)
    ai_count = max(1, min(int(req.ai_count or rewrite.get("default_ai_count") or 1), max_ai_count))
    bookid_only_mode = clean_cell(req.parse_mode) == BOOKID_PARSE_MODE
    parsed_rows = parse_books(
        req.input_text,
        req.column_order,
        fixed_styles,
        parse_mode=req.parse_mode,
        column_preset_id=req.column_preset_id,
    )
    empty_id_count = sum(1 for row in parsed_rows if not row.get("book_id"))
    rows = [apply_current_owner(row) for row in parsed_rows if row.get("book_id")]

    merged: dict[str, dict[str, Any]] = {}
    duplicate_count = 0
    for row in rows:
        book_id = row["book_id"]
        if book_id in merged:
            duplicate_count += 1
            current = merged[book_id]
            for key, value in row.items():
                if clean_cell(value) and not clean_cell(current.get(key)):
                    current[key] = value
        else:
            merged[book_id] = dict(row)
    unique_rows = list(merged.values())

    eligible_rows: list[dict[str, Any]] = []
    for row in unique_rows:
        existing = read_meta(row["book_id"])
        if task_schedule_not_due(existing):
            add_step({"type": "schedule", "status": "scheduled_waiting", "book_id": row["book_id"], "message": f"{row['book_id']} 定时尚未到达，已保留原定时并跳过处理。"})
            continue
        eligible_rows.append(row)
    unique_rows = eligible_rows

    # Persist task shells before any AI/network stage. A large batch may spend
    # minutes classifying, but accepted rows must be visible immediately and
    # recoverable if the worker or service exits during that stage.
    saved: list[dict[str, Any]] = []
    for row in unique_rows:
        initial_row = dict(row)
        if not bookid_only_mode and (
            not clean_cell(initial_row.get("style")) or not clean_cell(initial_row.get("gender"))
        ):
            initial_row["classify_status"] = clean_cell(initial_row.get("classify_status")) or "waiting_classify"
            initial_row["classify_error"] = clean_cell(initial_row.get("classify_error"))
        # Submitting the same book again from the work form is an explicit new
        # task. Preserve the prepared files, but give submission state a new
        # instance so an earlier successful run does not suppress this one.
        try:
            meta = merge_task_meta(
                initial_row,
                platform,
                max_txt,
                ai_count,
                new_instance=bool(read_meta(initial_row["book_id"])),
            )
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            add_step({"type": "schedule", "status": "scheduled_waiting", "book_id": initial_row["book_id"], "message": str(exc.detail)})
            continue
        if not bookid_only_mode and meta_needs_classify(meta):
            meta["pipeline_status"] = "waiting_classify"
            meta["queue_status"] = clean_cell(meta.get("classify_status")) or "waiting_classify"
        meta["last_processing_started_at"] = now_iso()
        meta["first_processing_started_at"] = clean_cell(meta.get("first_processing_started_at")) or meta["last_processing_started_at"]
        meta["updated_at"] = now_iso()
        write_meta(meta["book_id"], meta)
        saved.append(meta)

    saved_ids = {item["book_id"] for item in saved}
    unique_rows = [row for row in unique_rows if row["book_id"] in saved_ids]

    add_step(
        {
            "type": "parse",
            "status": "done",
            "message": f"解析并入库完成：共 {len(parsed_rows)} 行，有效 {len(saved)} 个ID，重复 {duplicate_count}，空ID {empty_id_count}。",
            "_queued_ids": [item["book_id"] for item in saved],
        }
    )
    style_sync = schedule_site_style_sync()

    classify_errors: list[str] = []
    if workflow.get("auto_classify_missing", True) and not bookid_only_mode:
        def persist_classification(updated: dict[str, Any], error: str, completed: int, total: int) -> None:
            book_id = safe_book_id(updated.get("book_id"))
            meta = read_meta(book_id) if book_id else {}
            if meta:
                apply_classify_row_to_meta(meta, updated)
            status = clean_cell(updated.get("classify_status")) or "waiting_classify"
            add_step(
                {
                    "type": "classify",
                    "status": "warning" if error else "done",
                    "book_id": book_id,
                    "message": (
                        f"分类进度 {completed}/{total}：{book_id or '-'} "
                        f"{status}{('；' + error) if error else ''}"
                    ),
                }
            )

        unique_rows, classify_errors = classify_missing_rows(unique_rows, on_result=persist_classification)
        saved = [current for current in (read_meta(item["book_id"]) for item in saved) if current]

    fetch_candidates: list[dict[str, Any]] = []
    for item in saved:
        current = read_meta(item["book_id"]) or item
        if bookid_only_mode or not meta_needs_classify(current):
            fetch_candidates.append(current)
            continue
        current["pipeline_status"] = "waiting_classify"
        current["queue_status"] = clean_cell(current.get("classify_status")) or "waiting_classify"
        if clean_cell(current.get("classify_status")) != "waiting_ai_config" and not task_retry_schedule(current).get("classify"):
            schedule_task_retry(current, "classify", current.get("classify_error") or "分类尚未完成")
        current["updated_at"] = now_iso()
        write_meta(current["book_id"], current)

    if classify_errors:
        add_step(
            {
                "type": "classify",
                "status": "warning",
                "message": f"分类阶段完成：{len(classify_errors)} 个任务等待后续自动重试。",
            }
        )
    elif not workflow.get("auto_classify_missing", True):
        add_step({"type": "classify", "status": "skipped", "message": "配置关闭了自动补齐风格类型/男女频。"})
    elif bookid_only_mode:
        add_step({"type": "classify", "status": "waiting_bookinfo", "message": "书城ID模式会先抓原文接口补齐书名、简介和分类信息，再判断风格/男女频。"})
    else:
        add_step({"type": "classify", "status": "done", "message": "风格类型/男女频补齐流程已执行。"})

    fetched = 0
    fetch_failed = 0
    raw_fetched = 0
    process_failed = 0
    if workflow.get("auto_fetch_original", True) and fetch_candidates:
        concurrency = max(1, int(fetch_cfg.get("concurrency") or 4))
        with ThreadPoolExecutor(max_workers=min(concurrency, len(fetch_candidates))) as pool:
            future_map = {pool.submit(run_in_task_access_context, item["book_id"], fetch_original_for_task, item["book_id"]): item["book_id"] for item in fetch_candidates}
            for future in as_completed(future_map):
                book_id = future_map[future]
                try:
                    meta = future.result()
                    if meta.get("original_raw_status") == "done":
                        raw_fetched += 1
                    if meta.get("original_status") == "done":
                        fetched += 1
                        add_step(
                            {
                                "type": "fetch",
                                "status": "done",
                                "book_id": book_id,
                                "message": f"{book_id} 原文已抓取并完成系统规则处理，正文 {meta.get('original_chars') or 0} 字。",
                            }
                        )
                    elif meta.get("original_status") == "process_failed":
                        process_failed += 1
                        add_step(
                            {
                                "type": "fetch",
                                "status": "warning",
                                "book_id": book_id,
                                "message": f"{book_id} 已抓到raw原文，但系统规则/敏感词处理失败：{meta.get('error') or '未知原因'}",
                            }
                        )
                    else:
                        fetch_failed += 1
                        add_step(
                            {
                                "type": "fetch",
                                "status": "failed",
                                "book_id": book_id,
                                "message": f"{book_id} 接口抓取失败：{meta.get('error') or '未知原因'}",
                            }
                        )
                except Exception as exc:
                    fetch_failed += 1
                    add_step(
                        {
                            "type": "fetch",
                            "status": "failed",
                            "book_id": book_id,
                            "message": f"{book_id} 接口抓取异常：{exc}",
                        }
                    )
    elif fetch_candidates:
        add_step({"type": "fetch", "status": "skipped", "message": "配置关闭了自动抓取原文，本次只保存任务信息。"})

    if bookid_only_mode and workflow.get("auto_classify_missing", True):
        classify_result = classify_queued_tasks([item["book_id"] for item in saved], progress=add_step)
        classify_errors.extend(str(item) for item in (classify_result.get("errors") or []))

    pipeline_saved = [
        current
        for current in (read_meta(item["book_id"]) for item in saved)
        if current and not meta_needs_classify(current)
    ]

    generated = 0
    auto_submit_enabled = workflow.get("auto_submit_after_rewrite", True)
    submit_results: list[dict[str, Any]] = []
    ready_auto_submit_ids: list[str] = []

    def auto_submit_book(book_id: str, reason: str) -> dict[str, Any]:
        if not auto_submit_enabled:
            return {"skipped": True, "reason": "auto_submit_disabled"}
        if book_id not in ready_auto_submit_ids:
            ready_auto_submit_ids.append(book_id)
        add_step({"type": "submit", "status": "queued", "book_id": book_id, "message": f"{book_id} 已准备好，等待批量合并提交。"})
        return {"ok": True, "queued": True, "book_id": book_id, "reason": reason}

    if workflow.get("auto_rewrite_after_fetch", False) and pipeline_saved:
        workers = min(len(pipeline_saved), ai_max_concurrency("rewrite", cfg))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            future_map = {
                pool.submit(run_in_task_access_context, item["book_id"], generate_ai_for_task, item["book_id"], ai_count, missing_only=True): item["book_id"]
                for item in pipeline_saved
            }
            for future in as_completed(future_map):
                book_id = future_map[future]
                try:
                    meta = future.result()
                    generated += int(meta.get("ai_generated_this_run") or 0)
                    add_step(
                        {
                            "type": "rewrite",
                            "status": meta.get("ai_status", ""),
                            "book_id": book_id,
                            "message": (
                                f"{book_id} AI状态：{meta.get('ai_status', '')}；"
                                f"已齐 {meta.get('ai_generated_count') or 0}/{ai_count}；"
                                f"本次新生成 {meta.get('ai_generated_this_run') or 0}。"
                            ),
                        }
                    )
                    if task_ai_generation_complete(book_id, meta):
                        auto_submit_book(book_id, "after_ai_generated")
                    else:
                        add_step(
                            {
                                "type": "submit",
                                "status": "skipped",
                                "book_id": book_id,
                                "message": f"{book_id} AI文案还没补齐，暂不提交，下一轮继续补齐。",
                            }
                        )
                except Exception as exc:
                    add_step({"type": "rewrite", "status": "failed", "book_id": book_id, "message": f"{book_id} AI文案生成异常：{exc}"})
        add_step({"type": "rewrite", "status": "done", "message": f"AI文案补齐完成：本次新生成 {generated} 个文件。"})
    elif pipeline_saved:
        add_step({"type": "rewrite", "status": "skipped", "message": "配置关闭了抓取后自动改文，本次不自动生成AI文案。"})
        if auto_submit_enabled:
            for item in pipeline_saved:
                auto_submit_book(item["book_id"], "existing_ready_files")

    if auto_submit_enabled and ready_auto_submit_ids:
        try:
            submit_results.append(
                submit_ready_tasks_batch(
                    ready_auto_submit_ids,
                    require_ai_complete=workflow.get("auto_rewrite_after_fetch", True),
                    progress=add_step,
                    reason="process_batch",
                )
            )
        except Exception as exc:
            submit_results.append({"ok": False, "error": str(exc), "requested": len(ready_auto_submit_ids), "group_count": 0, "success_groups": 0, "failed_groups": len(ready_auto_submit_ids)})
            for book_id in ready_auto_submit_ids:
                append_web_submit_log(book_id, "auto_submit_failed", {"error": str(exc)})
            add_step({"type": "submit", "status": "failed", "message": f"批量网站提交失败：{exc}"})

    submit_result: dict[str, Any] = {
        "ok": all(item.get("ok", True) is not False for item in submit_results),
        "results": submit_results,
        "requested": sum(int(item.get("requested") or 0) for item in submit_results),
        "group_count": sum(int(item.get("group_count") or 0) for item in submit_results),
        "success_groups": sum(int(item.get("success_groups") or 0) for item in submit_results),
        "failed_groups": sum(int(item.get("failed_groups") or 0) for item in submit_results),
        "skipped": [item for item in submit_results if item.get("skipped")],
    }
    if not auto_submit_enabled:
        submit_result = {"skipped": True, "reason": "auto_submit_disabled"}
        add_step({"type": "submit", "status": "skipped", "message": "配置关闭了自动网站提交。"})
    elif not submit_results:
        add_step({"type": "submit", "status": "skipped", "message": "当前没有可自动提交的文件。"})
    else:
        add_step(
            {
                "type": "submit",
                "status": "done" if submit_result.get("failed_groups", 0) == 0 else "warning",
                "message": f"网站提交汇总：提交组 {submit_result.get('group_count', 0)}，成功 {submit_result.get('success_groups', 0)}，失败 {submit_result.get('failed_groups', 0)}。",
            }
        )

    return {
        "parsed": len(parsed_rows),
        "empty_id_count": empty_id_count,
        "unique_tasks": len(saved),
        "duplicate_count": duplicate_count,
        "classify_errors": classify_errors,
        "raw_fetched": raw_fetched,
        "fetched": fetched,
        "process_failed": process_failed,
        "fetch_failed": fetch_failed,
        "generated_ai_files": generated,
        "style_sync": style_sync,
        "site_submit": submit_result,
        "steps": steps,
    }


def task_auto_queue_allowed(meta: dict[str, Any], cfg: dict[str, Any] | None = None) -> bool:
    if task_schedule_not_due(meta):
        return False
    if meta.get("scheduled_cancelled") is True or clean_cell(meta.get("queue_source")) == "scheduled_cancelled":
        return False
    # The configured in-request retries were already exhausted.  Leave the
    # task visible for an explicit retry after the user adjusts this account's
    # AI settings; automatic polling must not hammer the provider forever.
    if meta.get("manual_ai_retry_required") is True:
        return False
    retry_schedule = task_retry_schedule(meta)
    if retry_schedule:
        if not task_retry_due(meta):
            return False
        # A due persistent retry is independent of how the task was created.
        # This is what lets custom/manual tasks recover after 429, timeout, or
        # a truncated classifier response.
        return True
    queue_status = clean_cell(meta.get("queue_status"))
    if queue_status == "pending" and meta.get("queue_recovery_pending") is True:
        return True
    if meta_needs_classify(meta) and classification_auto_recovery_enabled(meta):
        # A classifier failure must remain recoverable after a process/service
        # interruption even when the original request came from the custom
        # form rather than one of the continuously watched queue sources.
        if queue_status in {"pending", "waiting_classify", "waiting_ai_service"}:
            return True
    scheduled_at = parse_task_datetime(meta.get("scheduled_execute_at") or meta.get("scheduled_run_at"))
    if scheduled_at and clean_cell(meta.get("queue_source")) == "scheduled_auto":
        if scheduled_at > dt.datetime.now():
            return False
        if clean_cell(meta.get("queue_status")) == "scheduled_waiting":
            return False
        return True
    if task_fetch_retry_due(meta):
        # Old custom/manual tasks may predate queue_source and the generic
        # retry_schedule fields.  Once their persisted original-fetch retry is
        # due, keep them recoverable instead of excluding them forever.  This
        # check intentionally follows the scheduled_auto gate above so a
        # future scheduled run is never pulled forward by an older retry time.
        return True
    if meta.get("scheduled_manual_only") is True:
        return False
    cfg = cfg or app_config()
    workflow = dict(cfg.get("workflow") or {})
    if workflow.get("auto_queue_history") is True:
        return True
    allowed = {
        clean_cell(item)
        for item in (workflow.get("auto_queue_sources") or [])
        if clean_cell(item)
    }
    source = clean_cell(meta.get("queue_source")) or clean_cell(meta.get("parse_mode"))
    return bool(source and source in allowed)


def task_owner_priority(meta: dict[str, Any] | None) -> int:
    owner_type, _owner_id = task_owner_from_meta(meta)
    return 1 if owner_type == OWNER_USER else 0


def auto_queue_task_timeout_seconds(cfg: dict[str, Any] | None = None) -> int:
    workflow = dict((cfg or app_config()).get("workflow") or {})
    return max(30, min(parse_int(workflow.get("auto_queue_task_timeout_seconds"), 180), 3600))


def task_queue_processing_recent(meta: dict[str, Any], cfg: dict[str, Any] | None = None) -> bool:
    if clean_cell(meta.get("queue_status")) != "processing":
        return False
    lease_id = clean_cell(meta.get("queue_lease_id"))
    lease_expires = parse_task_datetime(meta.get("queue_lease_expires_at"))
    if lease_id and lease_expires and lease_expires > dt.datetime.now():
        return True
    started_at = parse_task_datetime(meta.get("queue_started_at") or meta.get("updated_at"))
    if not started_at:
        return False
    return (dt.datetime.now() - started_at).total_seconds() < auto_queue_task_timeout_seconds(cfg)


def release_queued_task_for_retry(
    book_id: str,
    reason: str,
    error: str = "",
    *,
    clear_lease: bool = False,
) -> dict[str, Any]:
    meta = read_meta(book_id)
    if not meta:
        return {}
    meta["queue_status"] = "pending"
    meta["queue_last_release_reason"] = clean_cell(reason)
    meta["queue_last_release_at"] = now_iso()
    meta["queue_recovery_pending"] = True
    meta["queue_recovery_reason"] = clean_cell(reason) or "retry"
    meta.pop("queue_started_at", None)
    if clear_lease:
        meta.pop("queue_lease_id", None)
        meta.pop("queue_lease_heartbeat_at", None)
        meta.pop("queue_lease_expires_at", None)
    if error:
        meta["queue_error"] = clean_cell(error)
    meta["updated_at"] = now_iso()
    write_meta(book_id, meta)
    append_log(book_id, "auto_queue_released_for_retry", {"reason": reason, "error": error})
    return meta


def start_task_processing_lease(book_id: str, cfg: dict[str, Any] | None = None) -> str:
    lease_id = secrets.token_hex(16)
    timeout = max(300, auto_queue_task_timeout_seconds(cfg) + 120)
    meta = read_meta(book_id)
    if not meta:
        raise ValueError("任务不存在")
    now = dt.datetime.now()
    meta["queue_lease_id"] = lease_id
    meta["queue_lease_heartbeat_at"] = now.isoformat(timespec="seconds")
    meta["queue_lease_expires_at"] = (now + dt.timedelta(seconds=timeout)).isoformat(timespec="seconds")
    meta["updated_at"] = now_iso()
    write_meta(book_id, meta)
    return lease_id


def touch_task_processing_lease(book_id: str, lease_id: str, cfg: dict[str, Any] | None = None) -> None:
    if not lease_id:
        return
    meta = read_meta(book_id)
    if not meta or clean_cell(meta.get("queue_lease_id")) != lease_id:
        return
    timeout = max(300, auto_queue_task_timeout_seconds(cfg) + 120)
    now = dt.datetime.now()
    meta["queue_lease_heartbeat_at"] = now.isoformat(timespec="seconds")
    meta["queue_lease_expires_at"] = (now + dt.timedelta(seconds=timeout)).isoformat(timespec="seconds")
    meta["updated_at"] = now_iso()
    write_meta(book_id, meta)


def clear_task_processing_lease(book_id: str, lease_id: str) -> None:
    meta = read_meta(book_id)
    if not meta or clean_cell(meta.get("queue_lease_id")) != clean_cell(lease_id):
        return
    meta.pop("queue_lease_id", None)
    meta.pop("queue_lease_heartbeat_at", None)
    meta.pop("queue_lease_expires_at", None)
    meta["updated_at"] = now_iso()
    write_meta(book_id, meta)


def task_needs_queue_processing(
    book_id: str,
    cfg: dict[str, Any] | None = None,
    *,
    auto_queue: bool = False,
    ignore_processing_lease: bool = False,
) -> bool:
    meta = read_meta(book_id)
    if not meta:
        return False
    if task_schedule_not_due(meta) or (auto_queue and meta.get("scheduled_cancelled") is True):
        return False
    if meta.get("manual_required") is True:
        return False
    app_cfg = cfg or app_config()
    if auto_queue and not task_auto_queue_allowed(meta, app_cfg):
        return False
    if auto_queue and task_fetch_retry_waiting(meta):
        return False
    if not ignore_processing_lease and task_queue_processing_recent(meta, app_cfg):
        return False
    if task_original_too_short(book_id, meta, app_cfg):
        return False
    if clean_cell(meta.get("original_status")) in {"process_failed", "original_process_failed"}:
        return False
    workflow = dict(app_cfg.get("workflow") or {})
    if workflow.get("auto_classify_missing", True) and meta_needs_classify(meta):
        return classification_auto_recovery_enabled(meta)
    if sensitive_ai_stage_pending(book_id, meta):
        return True
    if workflow.get("auto_fetch_original", True) and (meta.get("original_status") != "done" or not original_path(book_id).exists()):
        return True
    if workflow.get("auto_rewrite_after_fetch", True) and meta.get("original_status") == "done" and not task_ai_generation_complete(book_id, meta):
        return True
    if workflow.get("auto_submit_after_rewrite", True):
        task_submit_cfg = site_submit_config_for_task(book_id, meta)
        if task_pending_submit_versions(book_id, meta=meta, cfg=task_submit_cfg):
            # A contract/login circuit only pauses this website account's
            # submit stage. Fetching, classification and AI work above remain
            # available, while repeated queue jobs are suppressed until the
            # next single probe is due.
            return not site_submit_account_circuit_open(task_submit_cfg)
    return False


def queued_task_ids(limit: int = 200, *, auto_queue: bool = True, include_all_owners: bool = False) -> list[str]:
    records: list[tuple[int, float, str, str]] = []
    paths = [path for path in META_DIR.glob("*.json") if path.is_file()]
    for path in paths:
        book_id = safe_book_id(path.stem)
        if not book_id:
            continue
        meta = read_meta(book_id)
        if not include_all_owners and not task_visible_to_current(meta):
            continue

        def needs_in_owner_context(target_book_id: str) -> bool:
            cfg = app_config()
            if auto_queue and not effective_auto_queue_enabled(cfg):
                return False
            return task_needs_queue_processing(target_book_id, cfg, auto_queue=auto_queue)

        if run_in_task_access_context(book_id, needs_in_owner_context, book_id):
            owner_type, owner_id = task_owner_from_meta(meta)
            records.append((task_owner_priority(meta), safe_path_mtime(path), site_submit_owner_key(owner_type, owner_id), book_id))
    records.sort(key=lambda item: (item[0], -item[1]))
    if auto_queue and include_all_owners and records:
        first_priority, _mtime, first_owner_key, _book_id = records[0]
        records = [item for item in records if item[0] == first_priority and item[2] == first_owner_key]
    max_items = max(1, int(limit or 200))
    return [book_id for _priority, _mtime, _owner_key, book_id in records[:max_items]]


def queued_task_batches(limit: int = 200) -> list[tuple[str, list[str]]]:
    """Return ready auto-queue work grouped by owner.

    The scheduler runs from the local-admin thread, so each candidate is
    checked inside its task owner context.  This keeps user-specific config,
    AI limits, and upload sessions isolated while allowing owners to run in
    parallel.
    """
    grouped: dict[str, list[tuple[float, str]]] = {}
    max_items = max(1, int(limit or 200))
    if not global_auto_queue_enabled():
        return []
    ensure_task_queue_index()
    cutoff = retention_cutoff()
    with TASK_QUEUE_INDEX_LOCK:
        candidates = [(book_id, dict(meta)) for book_id, meta in TASK_META_INDEX.items()]
    owner_cache: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    for book_id, meta in candidates:
        created = task_retention_anchor(meta)
        if cutoff and created and created < cutoff:
            continue
        owner_type, owner_id = task_owner_from_meta(meta)
        owner_key = site_submit_owner_key(owner_type, owner_id)
        if owner_key not in owner_cache:
            context = task_access_context(book_id, meta)
            token = CURRENT_ACCESS_CONTEXT.set(context)
            try:
                owner_cache[owner_key] = (context, app_config())
            finally:
                CURRENT_ACCESS_CONTEXT.reset(token)
        context, cfg = owner_cache[owner_key]
        if not owner_auto_queue_enabled(cfg) or not task_auto_queue_allowed(meta, cfg):
            continue
        token = CURRENT_ACCESS_CONTEXT.set(context)
        try:
            if task_needs_queue_processing(book_id, cfg, auto_queue=True):
                grouped.setdefault(owner_key, []).append((safe_path_mtime(meta_path(book_id)), book_id))
        finally:
            CURRENT_ACCESS_CONTEXT.reset(token)

    batches: list[tuple[str, list[str]]] = []
    for owner_key, records in grouped.items():
        records.sort(key=lambda item: item[0], reverse=True)
        batches.append((owner_key, [book_id for _mtime, book_id in records[:max_items]]))
    batches.sort(key=lambda item: item[0])
    return batches


def queue_worker_count(cfg: dict[str, Any], item_count: int) -> int:
    if item_count <= 0:
        return 1
    fetch_cfg = dict(cfg.get("fetch") or {})
    fetch_limit = max(1, min(parse_int(fetch_cfg.get("concurrency"), 4), 12))
    rewrite_limit = ai_max_concurrency("rewrite", cfg)
    return max(1, min(item_count, max(fetch_limit, rewrite_limit), 12))


def process_single_queued_task(
    book_id: str,
    progress: Callable[[dict[str, Any]], None] | None = None,
    job_id: str = "",
    defer_submit: bool = False,
    _lease_id: str = "",
) -> dict[str, Any]:
    cfg = app_config()
    workflow = dict(cfg.get("workflow") or {})

    def emit(step: dict[str, Any]) -> None:
        if progress:
            progress({"book_id": book_id, **step})

    def ensure_not_stopped() -> None:
        require_task_schedule_due(read_meta(book_id))
        touch_task_processing_lease(book_id, _lease_id, cfg)
        if job_id and process_stop_requested(job_id):
            release_queued_task_for_retry(book_id, "manual_stop", "任务已手动停止。")
            emit({"type": "control", "status": "stopped", "message": f"{book_id} 已停止，任务退回待处理。"})
            raise ProcessStoppedError("任务已手动停止")

    def defer_sensitive_stage(current_meta: dict[str, Any]) -> dict[str, Any] | None:
        current_meta = read_meta(book_id) or current_meta
        if not sensitive_ai_stage_pending(book_id, current_meta):
            return None
        error = clean_cell(current_meta.get("error")) or "敏感词AI处理尚未完成"
        if "sensitive" not in task_retry_schedule(current_meta):
            schedule_task_retry(
                current_meta,
                "sensitive",
                error,
                retry_after_seconds=ai_retry_delay_hint_seconds(error),
            )
        current_meta["pipeline_status"] = "waiting_sensitive_ai"
        current_meta["queue_stage"] = "sensitive_ai"
        current_meta["queue_status"] = "pending"
        current_meta.pop("queue_started_at", None)
        current_meta["updated_at"] = now_iso()
        write_meta(book_id, current_meta)
        emit(
            {
                "type": "queue",
                "status": "waiting_sensitive_ai",
                "message": f"{book_id} 敏感词AI尚未完成，已保留并按计划重试，不进入生成或提交阶段。",
            }
        )
        return {
            "book_id": book_id,
            "status": "partial",
            "ready_for_submit": False,
            "meta": current_meta,
            "site_submit": {"skipped": True, "reason": "sensitive_ai_pending"},
        }

    meta = read_meta(book_id)
    if not meta:
        raise ValueError("任务不存在")
    ensure_not_stopped()
    meta["queue_status"] = "processing"
    meta["queue_started_at"] = now_iso()
    meta["first_processing_started_at"] = clean_cell(meta.get("first_processing_started_at")) or meta["queue_started_at"]
    meta["last_processing_started_at"] = meta["queue_started_at"]
    meta["queue_error"] = ""
    meta.pop("queue_recovery_pending", None)
    meta.pop("queue_recovery_reason", None)
    meta["updated_at"] = now_iso()
    write_meta(book_id, meta)
    emit({"type": "queue", "status": "running", "message": f"{book_id} 开始自动补处理。"})
    id_only_task = clean_cell(meta.get("parse_mode")) == BOOKID_PARSE_MODE or clean_cell(meta.get("queue_source")) == BOOKID_FETCH_SOURCE

    ensure_not_stopped()
    if (
        id_only_task
        and workflow.get("auto_fetch_original", True)
        and not sensitive_ai_stage_pending(book_id, meta)
        and clean_cell(meta.get("original_status")) not in {"process_failed", "original_process_failed"}
        and (meta.get("original_status") != "done" or not original_path(book_id).exists())
    ):
        job_trigger = clean_cell(read_process_job(job_id).get("trigger")) if job_id else ""
        single_fetch_attempt = bool(task_is_scheduled_auto(meta) and job_trigger != "manual_start")
        meta = fetch_original_for_task(book_id, single_attempt=single_fetch_attempt)
        emit({"type": "fetch", "status": meta.get("original_status", ""), "message": f"{book_id} 原文状态：{meta.get('original_status', '')}。"})
        deferred = defer_sensitive_stage(meta)
        if deferred:
            return deferred

    ensure_not_stopped()
    if (
        workflow.get("auto_classify_missing", True)
        and meta_needs_classify(meta)
        and classification_auto_recovery_enabled(meta)
        and not (id_only_task and clean_cell(meta.get("classify_status")) == "waiting_bookinfo")
    ):
        meta = retry_classify_meta(meta)
        emit({"type": "classify", "status": meta.get("classify_status", ""), "message": f"{book_id} 分类状态：{meta.get('classify_status', '')}。"})
        if meta_needs_classify(meta):
            # Classification is a prerequisite for every downstream stage.
            # Keep the item at its exact waiting reason and do not let the
            # batch submitter pick it up as if this worker had completed.
            meta["queue_status"] = clean_cell(meta.get("classify_status")) or "waiting_classify"
            meta.pop("queue_started_at", None)
            meta["updated_at"] = now_iso()
            write_meta(book_id, meta)
            emit({"type": "queue", "status": meta["queue_status"], "message": f"{book_id} 分类尚未完成，已保留等待状态。"})
            return {
                "book_id": book_id,
                "status": "partial",
                "ready_for_submit": False,
                "meta": meta,
                "site_submit": {"skipped": True, "reason": "classification_pending"},
            }

    ensure_not_stopped()
    if sensitive_ai_stage_pending(book_id, meta):
        meta = process_waiting_sensitive_ai_for_task(book_id, meta, cfg)
        emit({
            "type": "sensitive_ai",
            "status": meta.get("sensitive_status", ""),
            "message": f"{book_id} raw file exists; continuing the sensitive AI stage.",
        })
        deferred = defer_sensitive_stage(meta)
        if deferred:
            return deferred

    ensure_not_stopped()
    if (
        not id_only_task
        and workflow.get("auto_fetch_original", True)
        and not sensitive_ai_stage_pending(book_id, meta)
        and clean_cell(meta.get("original_status")) not in {"process_failed", "original_process_failed"}
        and (meta.get("original_status") != "done" or not original_path(book_id).exists())
    ):
        job_trigger = clean_cell(read_process_job(job_id).get("trigger")) if job_id else ""
        single_fetch_attempt = bool(task_is_scheduled_auto(meta) and job_trigger != "manual_start")
        meta = fetch_original_for_task(book_id, single_attempt=single_fetch_attempt)
        emit({"type": "fetch", "status": meta.get("original_status", ""), "message": f"{book_id} 原文状态：{meta.get('original_status', '')}。"})
        deferred = defer_sensitive_stage(meta)
        if deferred:
            return deferred

    ensure_not_stopped()
    meta = read_meta(book_id)
    if workflow.get("auto_rewrite_after_fetch", True) and meta.get("original_status") == "done" and not task_ai_generation_complete(book_id, meta):
        meta = generate_ai_for_task(book_id, task_expected_ai_count(meta), missing_only=True)
        emit(
            {
                "type": "rewrite",
                "status": meta.get("ai_status", ""),
                "message": (
                    f"{book_id} AI状态：{meta.get('ai_status', '')}；"
                    f"已齐 {meta.get('ai_generated_count') or 0}/{task_expected_ai_count(meta)}；"
                    f"本次新生成 {meta.get('ai_generated_this_run') or 0}。"
                ),
            }
        )

    ensure_not_stopped()
    submit_result: dict[str, Any] = {"skipped": True, "reason": "auto_submit_disabled"}
    meta = read_meta(book_id)
    ai_required = workflow.get("auto_rewrite_after_fetch", True) and meta.get("original_status") == "done"
    if workflow.get("auto_submit_after_rewrite", True) and ai_required and not task_ai_generation_complete(book_id, meta):
        submit_result = {"skipped": True, "reason": "ai_not_complete"}
        emit({"type": "submit", "status": "skipped", "message": f"{book_id} AI文案还没补齐，暂不提交，下一轮继续补齐。"})
    elif workflow.get("auto_submit_after_rewrite", True):
        if defer_submit:
            pending_versions = task_pending_submit_versions(book_id)
            submit_result = {"ok": True, "deferred": True, "pending_versions": pending_versions}
            if pending_versions:
                emit({"type": "submit", "status": "queued", "message": f"{book_id} 已准备好，等待批量提交：{','.join(pending_versions)}。"})
            else:
                emit({"type": "submit", "status": "skipped", "message": f"{book_id} 暂不提交：无可提交版本。"})
        else:
            submit_result = submit_ready_task_versions(book_id)
        if submit_result.get("requested") is not None:
            emit(
                {
                    "type": "submit",
                    "status": "done" if submit_result.get("failed_groups", 0) == 0 else "warning",
                    "message": f"{book_id} 自动补提交：版本 {','.join(submit_result.get('pending_versions') or []) or '-'}；成功组 {submit_result.get('success_groups', 0)}，失败组 {submit_result.get('failed_groups', 0)}。",
                }
            )
        elif submit_result.get("skipped"):
            emit({"type": "submit", "status": "skipped", "message": f"{book_id} 暂不提交：{submit_result.get('reason') or '无可提交版本'}。"})

    final_meta = read_meta(book_id)
    if task_fetch_retry_waiting(final_meta):
        final_meta["queue_status"] = "fetch_retry_waiting"
    elif clean_cell(final_meta.get("original_status")) in {"process_failed", "original_process_failed"}:
        final_meta["queue_status"] = "failed"
    else:
        final_meta["queue_status"] = (
            "pending"
            if task_needs_queue_processing(book_id, cfg, ignore_processing_lease=True)
            else "done"
        )
    final_meta.pop("queue_started_at", None)
    final_meta["updated_at"] = now_iso()
    write_meta(book_id, final_meta)
    return {
        "book_id": book_id,
        "status": "done" if final_meta.get("queue_status") == "done" else "partial",
        "ready_for_submit": bool(submit_result.get("deferred") and submit_result.get("pending_versions")),
        "meta": final_meta,
        "site_submit": submit_result,
    }


def process_single_queued_task_locked(
    book_id: str,
    progress: Callable[[dict[str, Any]], None] | None = None,
    job_id: str = "",
    defer_submit: bool = False,
) -> dict[str, Any]:
    lock = task_retry_lock(book_id)
    lock.acquire()
    process_lock = task_processing_cross_process_lock(book_id)
    lease_id = ""
    try:
        if not process_lock.acquire(timeout=0):
            raise ProcessBusyError(f"任务 {book_id} 正在由其他进程处理")
        meta = read_meta(book_id)
        if task_schedule_not_due(meta) or meta.get("scheduled_cancelled") is True:
            return {"book_id": book_id, "status": "scheduled_waiting", "ready_for_submit": False, "meta": meta, "site_submit": {"skipped": True, "reason": "schedule_not_due"}}
        cfg = app_config()
        lease_id = start_task_processing_lease(book_id, cfg)
        return process_single_queued_task(book_id, progress, job_id, defer_submit, lease_id)
    finally:
        if lease_id:
            clear_task_processing_lease(book_id, lease_id)
        process_lock.release()
        lock.release()


class AutoSubmitBatcher:
    def __init__(self, cfg: dict[str, Any], job_id: str, access_context: dict[str, Any]) -> None:
        workflow = dict(cfg.get("workflow") or {})
        self.cfg = web_submit_config()
        self.job_id = job_id
        self.access_context = dict(access_context or {})
        self.batch_size = max(1, min(parse_int(workflow.get("auto_submit_batch_size"), 12), 100))
        self.flush_seconds = max(1, min(parse_int(workflow.get("auto_submit_flush_seconds"), 5), 60))
        self._condition = threading.Condition()
        self._pending: list[str] = []
        self._closed = False
        self.results: list[dict[str, Any]] = []
        self.errors: list[dict[str, Any]] = []
        self.deferred: list[str] = []
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def add(self, book_id: str) -> None:
        book_id = safe_book_id(book_id)
        if not book_id:
            return
        with self._condition:
            if book_id not in self._pending:
                self._pending.append(book_id)
            self._condition.notify_all()

    def close(self, flush: bool = True) -> None:
        deferred: list[str] = []
        with self._condition:
            if not flush:
                deferred = list(self._pending)
                self._pending.clear()
            self._closed = True
            self._condition.notify_all()
        self._thread.join()
        if deferred:
            self.deferred.extend(deferred)
            for book_id in deferred:
                append_web_submit_log(book_id, "auto_submit_deferred", {"job_id": self.job_id, "reason": "process_stop"})
            append_process_job_step(
                self.job_id,
                {
                    "type": "submit",
                    "status": "deferred",
                    "message": f"提交队列保留未执行任务：{len(deferred)} 个，等待原有队列继续处理。",
                },
            )

    def _run(self) -> None:
        token = CURRENT_ACCESS_CONTEXT.set(self.access_context)
        try:
            while True:
                with self._condition:
                    while not self._pending and not self._closed:
                        self._condition.wait(self.flush_seconds)
                    if not self._pending and self._closed:
                        return
                    if len(self._pending) < self.batch_size and not self._closed:
                        self._condition.wait(self.flush_seconds)
                    take_count = min(len(self._pending), self.batch_size)
                    batch = self._pending[:take_count]
                    del self._pending[:take_count]
                self._flush(batch)
        finally:
            CURRENT_ACCESS_CONTEXT.reset(token)

    def _flush(self, batch: list[str]) -> None:
        ids = [safe_book_id(item) for item in batch]
        ids = list(dict.fromkeys(item for item in ids if item))
        if not ids:
            return
        touch_process_job(self.job_id, phase="site_submit")
        try:
            result = submit_ready_tasks_batch(
                ids,
                cfg=self.cfg,
                require_ai_complete=True,
                progress=lambda step: append_process_job_step(self.job_id, step),
                reason="auto_queue_batch",
                process_job_id=self.job_id,
            )
            self.results.append(result)
            if result.get("requested"):
                append_process_job_step(
                    self.job_id,
                    {
                        "type": "submit",
                        "status": "done" if result.get("failed_groups", 0) == 0 else "warning",
                        "message": f"批量提交完成：{result.get('requested', 0)} 本，提交组 {result.get('group_count', 0)}，成功 {result.get('success_groups', 0)}，失败 {result.get('failed_groups', 0)}。",
                    },
                )
        except Exception as exc:
            error = {"ids": ids, "error": str(exc)}
            self.errors.append(error)
            for book_id in ids:
                append_web_submit_log(book_id, "auto_submit_batch_failed", {"error": str(exc)})
            append_process_job_step(self.job_id, {"type": "submit", "status": "failed", "message": f"批量网站提交失败：{exc}"})
        finally:
            touch_process_job(self.job_id, phase="queue", active_submission_run_id="", active_submission_group_id="")


def process_auto_queue_futures(
    ids: list[str],
    workers: int,
    cfg: dict[str, Any],
    job_id: str,
    processed: list[dict[str, Any]],
    failed: list[dict[str, Any]],
    submit_batcher: AutoSubmitBatcher | None = None,
) -> None:
    task_timeout = auto_queue_task_timeout_seconds(cfg)
    queued_ids = [safe_book_id(item) for item in ids]
    queued_ids = list(dict.fromkeys(item for item in queued_ids if item))
    worker_count = max(1, min(int(workers or 1), len(queued_ids) or 1))
    pool = ThreadPoolExecutor(max_workers=worker_count)
    future_map: dict[Any, str] = {}
    started_at: dict[Any, float] = {}
    pending: set[Any] = set()
    timeout_reported: set[Any] = set()
    next_index = 0
    stop_announced = False
    stopped = False

    def submit_available() -> None:
        nonlocal next_index
        # Keep at most one submitted future per worker.  A task that is still
        # waiting for a worker has not started and must not consume its
        # per-task timeout window.
        while not stopped and next_index < len(queued_ids) and len(pending) < worker_count:
            book_id = queued_ids[next_index]
            next_index += 1
            worker_context = contextvars.copy_context()
            future = pool.submit(
                worker_context.run,
                run_in_task_access_context,
                book_id,
                process_single_queued_task_locked,
                book_id,
                lambda step: append_process_job_step(job_id, step),
                job_id,
                submit_batcher is not None,
            )
            future_map[future] = book_id
            started_at[future] = time.monotonic()
            pending.add(future)

    try:
        submit_available()
        while pending or next_index < len(queued_ids):
            if process_stop_requested(job_id) and not stopped:
                stopped = True
                released = 0
                while next_index < len(queued_ids):
                    book_id = queued_ids[next_index]
                    next_index += 1
                    release_queued_task_for_retry(book_id, "manual_stop", "任务已手动停止。")
                    released += 1
                for future in list(pending):
                    book_id = future_map[future]
                    if future.cancel():
                        pending.discard(future)
                        release_queued_task_for_retry(book_id, "manual_stop", "任务已手动停止。")
                        released += 1
                if not stop_announced:
                    append_process_job_step(
                        job_id,
                        {
                            "type": "control",
                            "status": "stopping",
                            "message": f"停止信号已发出；已退回 {released} 个尚未启动任务，正在等待活动线程安全退出。",
                        },
                    )
                    stop_announced = True
            if not pending:
                submit_available()
                if not pending:
                    break
            done, _ = wait(pending, timeout=1.0, return_when=FIRST_COMPLETED)
            for future in done:
                pending.discard(future)
                book_id = future_map.pop(future)
                started_at.pop(future, None)
                timeout_reported.discard(future)
                try:
                    result = future.result()
                    processed.append(result)
                    if submit_batcher is not None and result.get("ready_for_submit", True):
                        submit_batcher.add(clean_cell(result.get("book_id")))
                except ProcessStoppedError:
                    append_process_job_step(
                        job_id,
                        {"type": "control", "status": "stopped", "book_id": book_id, "message": f"{book_id} 已停止，队列停止继续派发。"},
                    )
                    stopped = True
                except Exception as exc:
                    release_queued_task_for_retry(book_id, "auto_queue_failed", str(exc))
                    failed.append({"book_id": book_id, "error": str(exc), "retry": True})
                    append_process_job_step(
                        job_id,
                        {"type": "queue", "status": "failed", "book_id": book_id, "message": f"{book_id} 自动补处理失败：{exc}"},
                    )
            submit_available()
            now_mono = time.monotonic()
            for future in list(pending):
                if now_mono - started_at.get(future, now_mono) < task_timeout:
                    continue
                if future in timeout_reported:
                    continue
                book_id = future_map[future]
                # Only running work owns a Future now.  Network operations
                # enforce their own timeout, so keep the lease until the real
                # worker exits instead of releasing and dispatching a duplicate.
                timeout_reported.add(future)
                append_process_job_step(
                    job_id,
                    {
                        "type": "queue",
                        "status": "waiting_network_exit",
                        "book_id": book_id,
                        "message": f"{book_id} 已运行超过 {task_timeout} 秒；工作线程仍存活，保留租约并等待其安全退出，不重复派发。",
                    },
                )
        if stopped:
            raise ProcessStoppedError("任务已手动停止")
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def start_auto_queue_job(trigger: str = "auto_queue", candidate_ids: list[str] | None = None, *, include_all_owners: bool = False) -> dict[str, Any]:
    recovery = startup_recovery_status()
    if recovery["status"] != "ready":
        return {"started": False, "status": "recovering", "job_id": "", "queued_count": 0, "message": recovery["message"]}
    schedule_runtime_state_migration()
    source_ids = candidate_ids if candidate_ids is not None else queued_task_ids(include_all_owners=include_all_owners)
    ids = [safe_book_id(item) for item in source_ids]
    ids = list(dict.fromkeys(item for item in ids if item))
    eligible_ids: list[str] = []
    for book_id in ids:
        meta = read_meta(book_id)
        if meta and not task_schedule_not_due(meta) and meta.get("scheduled_cancelled") is not True:
            eligible_ids.append(book_id)
    ids = eligible_ids
    if not ids:
        return {"started": False, "status": "idle", "job_id": "", "queued_count": 0}
    owner_key = process_owner_key()
    process_lock = process_job_lock_for_owner(owner_key)
    if not process_lock.acquire(blocking=False):
        return {"started": False, "status": "busy", "job_id": ACTIVE_PROCESS_JOB_IDS.get(owner_key, ""), "queued_count": len(ids)}
    process_file_lock = CrossProcessFileLock(f"process_{owner_key}")
    if not process_file_lock.acquire():
        process_lock.release()
        return {"started": False, "status": "busy", "job_id": "", "queued_count": len(ids)}
    job_id = f"queue_{int(time.time() * 1000)}_{hashlib.md5('|'.join(ids).encode('utf-8')).hexdigest()[:8]}"
    process_job_file_lock = CrossProcessFileLock(process_job_file_lock_name(job_id))
    if not process_job_file_lock.acquire():
        process_file_lock.release()
        process_lock.release()
        return {"started": False, "status": "busy", "job_id": "", "queued_count": len(ids)}
    with PROCESS_JOB_LOCKS_LOCK:
        ACTIVE_PROCESS_JOB_IDS[owner_key] = job_id
        ACTIVE_PROCESS_FILE_LOCKS[owner_key] = (job_id, process_file_lock)
        ACTIVE_PROCESS_JOB_FILE_LOCKS[job_id] = process_job_file_lock
    global ACTIVE_PROCESS_JOB_ID
    if owner_key == process_owner_key():
        ACTIVE_PROCESS_JOB_ID = job_id
    owners: list[tuple[str, str]] = []
    for book_id in ids:
        owner = task_owner_from_meta(read_meta(book_id))
        if owner not in owners:
            owners.append(owner)
    job_owner_type, job_owner_id = owners[0] if len(owners) == 1 else ("mixed", "")
    write_process_job(
        job_id,
        {
            "status": "running",
            "trigger": trigger,
            "owner_type": job_owner_type,
            "owner_id": job_owner_id,
            "started_at": now_iso(),
            "queued_ids": ids,
            "steps": [
                {
                    "type": "queue",
                    "status": "running",
                    "message": f"自动队列已启动：待处理 {len(ids)} 本。",
                    "time": now_iso(),
                }
            ],
            "result": None,
            "error": "",
        },
    )
    invalidate_queue_status_cache()

    job_access_context = current_access_context()

    def runner() -> None:
        global ACTIVE_PROCESS_JOB_ID
        processed: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        access_token = CURRENT_ACCESS_CONTEXT.set(job_access_context)
        heartbeat = ProcessJobHeartbeat(job_id)
        heartbeat.start()
        try:
            cfg = app_config()
            append_process_job_step(
                job_id,
                {
                    "type": "style_sync",
                    "status": "skipped",
                    "message": "自动队列使用启动时已同步的风格目录，避免重复同步阻塞处理。",
                },
            )
            if process_stop_requested(job_id):
                raise ProcessStoppedError("任务已手动停止")
            classify_result = {"requested": 0, "classified": 0, "failed": 0, "skipped": True, "reason": "per_task_owner_context"}
            if process_stop_requested(job_id):
                raise ProcessStoppedError("任务已手动停止")
            if classify_result.get("requested"):
                append_process_job_step(
                    job_id,
                    {
                        "type": "classify",
                        "status": "done" if not classify_result.get("failed") else "warning",
                        "message": (
                            f"队列批量分类完成：待判断 {classify_result.get('requested', 0)} 本，"
                            f"成功 {classify_result.get('classified', 0)} 本，失败 {classify_result.get('failed', 0)} 本。"
                        ),
                    },
                )
            workers = queue_worker_count(cfg, len(ids))
            append_process_job_step(job_id, {"type": "queue", "status": "running", "message": f"自动队列并发处理中：并发 {workers}，任务 {len(ids)} 本。"})
            workflow = dict(cfg.get("workflow") or {})
            submit_batcher = (
                AutoSubmitBatcher(cfg, job_id, job_access_context)
                if workflow.get("auto_submit_after_rewrite", True)
                else None
            )
            try:
                process_auto_queue_futures(ids, workers, cfg, job_id, processed, failed, submit_batcher=submit_batcher)
            finally:
                if submit_batcher is not None:
                    submit_batcher.close(flush=not process_stop_requested(job_id))
            if process_stop_requested(job_id):
                raise ProcessStoppedError("任务已手动停止")
            job = read_process_job(job_id)
            site_submit_batches = submit_batcher.results if submit_batcher is not None else []
            site_submit_batch_errors = submit_batcher.errors if submit_batcher is not None else []
            site_submit_deferred = submit_batcher.deferred if submit_batcher is not None else []
            site_submit_failed_groups = sum(parse_int(item.get("failed_groups"), 0) for item in site_submit_batches)
            job["status"] = "done" if not failed and not site_submit_batch_errors and not site_submit_deferred and site_submit_failed_groups <= 0 else "partial"
            job["finished_at"] = now_iso()
            job["error"] = ""
            job["result"] = {
                "trigger": trigger,
                "queued_count": len(ids),
                "worker_count": workers,
                "classify": classify_result,
                "processed_count": len(processed),
                "failed_count": len(failed),
                "failed": failed,
                "site_submit_batches": site_submit_batches,
                "site_submit_batch_errors": site_submit_batch_errors,
                "site_submit_deferred": site_submit_deferred,
            }
            write_process_job(job_id, job)
        except ProcessStoppedError as exc:
            released = release_processing_tasks_for_retry("manual_stop", str(exc), ids)
            mark_process_job_stopped(job_id, released, str(exc) or "任务已手动停止。")
        except Exception as exc:
            append_process_job_step(job_id, {"type": "queue", "status": "failed", "message": str(exc)})
            job = read_process_job(job_id)
            job["status"] = "failed"
            job["finished_at"] = now_iso()
            job["error"] = str(exc)
            write_process_job(job_id, job)
        finally:
            heartbeat.stop()
            with PROCESS_CONTROL_LOCK:
                PROCESS_STOP_EVENTS.pop(job_id, None)
            clear_process_owner_runtime(owner_key, job_id)
            try:
                process_lock.release()
            except RuntimeError:
                pass
            AUTO_QUEUE_WAKE_EVENT.set()
            invalidate_queue_status_cache()
            CURRENT_ACCESS_CONTEXT.reset(access_token)

    threading.Thread(target=runner, daemon=True).start()
    return {"started": True, "status": "running", "job_id": job_id, "queued_count": len(ids)}


def start_manual_queue_job(req: TaskBatchRequest) -> dict[str, Any]:
    self_heal_current_owner_process_jobs()
    control_scope = queue_control_scope()
    if current_request_has_global_queue_control():
        set_global_auto_queue_enabled(True)
        set_auto_queue_enabled(True)
    else:
        set_auto_queue_enabled(True)
        if not global_auto_queue_enabled():
            return {
                "started": False,
                "status": "global_paused",
                "job_id": current_process_job_id(),
                "queued_count": 0,
                "auto_queue_enabled": False,
                "owner_auto_queue_enabled": True,
                "global_auto_queue_enabled": False,
                "control_scope": control_scope,
                "message": "本机总开关已暂停，当前账号不能单独开启全局自动处理。",
            }
    candidate_ids: list[str] | None = None
    if req.ids:
        candidate_ids = [
            book_id
            for book_id in [safe_book_id(item) for item in req.ids]
            if book_id
            and task_visible_to_current(read_meta(book_id))
            and run_in_task_access_context(book_id, task_needs_queue_processing, book_id, None, auto_queue=False)
        ]
    else:
        candidate_ids = queued_task_ids(limit=10000, auto_queue=False)
    result = start_auto_queue_job("manual_start", candidate_ids)
    result["auto_queue_enabled"] = effective_auto_queue_enabled()
    result["owner_auto_queue_enabled"] = owner_auto_queue_enabled()
    result["global_auto_queue_enabled"] = global_auto_queue_enabled()
    result["control_scope"] = control_scope
    return result


def build_queue_status_summary() -> dict[str, Any]:
    cfg = app_config()
    workflow = dict(cfg.get("workflow") or {})
    owner_enabled = owner_auto_queue_enabled(cfg)
    global_enabled = global_auto_queue_enabled()
    indexed_rows = visible_task_queue_index_entries()
    waiting_ids = [clean_cell(item.get("id")) for item in indexed_rows if item.get("waiting") is True]
    processing_ids = [clean_cell(item.get("id")) for item in indexed_rows if item.get("processing") is True]
    queue_enabled = effective_auto_queue_enabled(cfg)
    pending_ids = list(waiting_ids) if queue_enabled else []
    other_processing_count = 0
    latest_job = latest_process_job_summary()
    result = {
        "ok": True,
        "scope": "owner",
        "control_scope": queue_control_scope(),
        "auto_queue_enabled": queue_enabled,
        "owner_auto_queue_enabled": owner_enabled,
        "global_auto_queue_enabled": global_enabled,
        "pause_reason": "" if queue_enabled else ("global_paused" if not global_enabled and queue_control_scope() == "admin_global" else "owner_paused"),
        "active_job_id": find_latest_active_process_job_id(),
        "waiting_count": len(waiting_ids),
        "waiting_sample": waiting_ids[:20],
        "pending_count": len(pending_ids),
        "pending_sample": pending_ids[:20],
        "processing_count": len(processing_ids),
        "processing_sample": processing_ids[:20],
        "other_processing_count": other_processing_count,
        "latest_job": latest_job,
        "updated_at": now_iso(),
    }
    return result


def queue_status_summary() -> dict[str, Any]:
    recovery = startup_recovery_status()
    if recovery["status"] != "ready":
        return {"ok": True, "scope": "owner", "recovery": recovery, "updated_at": now_iso()}
    owner_key = (*current_owner_type_and_id(), queue_control_scope())
    now_ts = time.monotonic()
    with QUEUE_STATUS_CACHE_LOCK:
        cached = QUEUE_STATUS_CACHE.get(owner_key)
        if cached and now_ts - cached[0] < QUEUE_STATUS_CACHE_TTL_SECONDS:
            return copy.deepcopy(cached[1])
        build_lock = QUEUE_STATUS_BUILD_LOCKS.setdefault(owner_key, threading.Lock())
    with build_lock:
        with QUEUE_STATUS_CACHE_LOCK:
            cached = QUEUE_STATUS_CACHE.get(owner_key)
            if cached and time.monotonic() - cached[0] < QUEUE_STATUS_CACHE_TTL_SECONDS:
                return copy.deepcopy(cached[1])
        result = build_queue_status_summary()
        with QUEUE_STATUS_CACHE_LOCK:
            QUEUE_STATUS_CACHE[owner_key] = (time.monotonic(), copy.deepcopy(result))
            if len(QUEUE_STATUS_CACHE) > 128:
                oldest = sorted(QUEUE_STATUS_CACHE.items(), key=lambda item: item[1][0])[:32]
                for key, _value in oldest:
                    QUEUE_STATUS_CACHE.pop(key, None)
                    QUEUE_STATUS_BUILD_LOCKS.pop(key, None)
        return result


def realtime_event_visible(item: dict[str, Any]) -> bool:
    data = item.get("data") if isinstance(item.get("data"), dict) else {}
    book_id = safe_book_id(data.get("book_id") or item.get("book_id"))
    if not book_id:
        return False
    return task_visible_to_current(read_meta(book_id))


def mask_active_job_for_current(job: dict[str, Any]) -> dict[str, Any]:
    if not job or process_job_matches_current_control_scope(job):
        return job
    return {}
    if local_admin_global_view() or not job:
        return job
    steps = job.get("steps") if isinstance(job.get("steps"), list) else []
    latest = steps[-1] if steps else {}
    latest_book_id = safe_book_id((latest or {}).get("book_id"))
    if latest_book_id and task_visible_to_current(read_meta(latest_book_id)):
        return job
    return {
        "id": job.get("id", ""),
        "status": job.get("status", ""),
        "trigger": job.get("trigger", ""),
        "updated_at": job.get("updated_at", ""),
        "started_at": job.get("started_at", ""),
        "finished_at": job.get("finished_at", ""),
        "error": "",
        "latest_step": {"type": "queue", "status": "running", "message": "系统正在处理其他任务"},
    }


def realtime_status_summary() -> dict[str, Any]:
    recovery = startup_recovery_status()
    if recovery["status"] != "ready":
        return {"ok": True, "scope": "owner", "recovery": recovery, "updated_at": now_iso()}
    cfg = app_config()
    workflow = dict(cfg.get("workflow") or {})
    owner_enabled = owner_auto_queue_enabled(cfg)
    global_enabled = global_auto_queue_enabled()
    events = [item for item in read_realtime_events(120) if realtime_event_visible(item)]
    push_events = [
        item
        for item in reversed(events)
        if clean_cell(item.get("event")).startswith("workbench_push")
        or clean_cell(item.get("event")) == "short_original_skipped"
    ]
    process_events = []
    for item in reversed(events):
        if clean_cell(item.get("event")) != "process_step":
            continue
        data = item.get("data") if isinstance(item.get("data"), dict) else {}
        message = clean_cell(data.get("message"))
        job_id = clean_cell(data.get("job_id"))
        # Do not surface an old in-progress concurrency message after its job
        # has finished; it falsely looks like the queue is still processing.
        if message.startswith("自动队列并发处理中") and job_id:
            job = read_process_job(job_id)
            if clean_cell(job.get("status")) not in {"running", "stopping"}:
                continue
        process_events.append(item)
        if len(process_events) >= 30:
            break
    # A failed process step is already shown in recent_steps.  Only promote
    # explicit error events or events carrying an error field to recent_error;
    # otherwise the same failure is rendered twice and looks like a new error.
    error_events = []
    for item in reversed(events):
        event_name = clean_cell(item.get("event"))
        data = item.get("data") if isinstance(item.get("data"), dict) else {}
        has_error = bool(clean_cell(data.get("error")))
        explicit_error_event = event_name.endswith("_failed") or event_name.endswith("_error") or event_name.endswith("_timeout")
        if explicit_error_event or has_error:
            error_events.append(item)
    active_job_id = find_latest_active_process_job_id()
    active_job = read_process_job(active_job_id) if active_job_id else {}
    masked_job = mask_active_job_for_current(active_job)
    latest_job = latest_process_job_summary()
    return {
        "ok": True,
        "scope": "owner",
        "auto_queue_enabled": effective_auto_queue_enabled(cfg),
        "owner_auto_queue_enabled": owner_enabled,
        "global_auto_queue_enabled": global_enabled,
        "active_job_id": active_job_id,
        "active_job": {
            "id": masked_job.get("id", active_job_id),
            "status": masked_job.get("status", ""),
            "trigger": masked_job.get("trigger", ""),
            "updated_at": masked_job.get("updated_at", ""),
            "started_at": masked_job.get("started_at", ""),
            "finished_at": masked_job.get("finished_at", ""),
            "error": masked_job.get("error", ""),
            "latest_step": masked_job.get("latest_step")
            or ((active_job.get("steps") or [])[-1] if isinstance(active_job.get("steps"), list) and active_job.get("steps") else {}),
        }
        if active_job_id
        else {},
        "latest_job": latest_job,
        "recent_pushes": push_events[:20],
        "recent_steps": process_events[:30],
        "recent_error": error_events[0] if error_events else {},
        "updated_at": now_iso(),
    }


def prefetch_originals_for_tasks(book_ids: list[str]) -> None:
    ids = [safe_book_id(item) for item in book_ids]
    ids = list(dict.fromkeys(item for item in ids if item))
    if not ids or PREFETCH_LOCK.locked():
        return

    def runner() -> None:
        if not PREFETCH_LOCK.acquire(blocking=False):
            return
        try:
            cfg = app_config()
            fetch_cfg = dict(cfg.get("fetch") or {})
            concurrency = max(1, int(fetch_cfg.get("concurrency") or 4))
            targets = []
            for book_id in ids:
                meta = read_meta(book_id)
                if meta and (meta.get("original_status") != "done" or not original_path(book_id).exists()):
                    targets.append(book_id)
            if not targets:
                return
            with ThreadPoolExecutor(max_workers=min(concurrency, len(targets))) as pool:
                future_map = {pool.submit(run_in_task_access_context, book_id, fetch_original_for_task, book_id): book_id for book_id in targets}
                for future in as_completed(future_map):
                    book_id = future_map[future]
                    try:
                        future.result()
                    except Exception as exc:
                        append_log(book_id, "prefetch_original_failed", {"error": str(exc)})
        finally:
            PREFETCH_LOCK.release()

    threading.Thread(target=runner, daemon=True).start()


def auto_queue_worker() -> None:
    STARTUP_RECOVERY_DONE.wait()
    while True:
        try:
            schedule_runtime_state_migration()
            schedule_task_queue_index_reconcile()
            # Dispatch one job per owner.  Each job gets its own process lock,
            # config, AI semaphore, and site session instead of serializing
            # every user behind the local-admin scheduler.
            for _owner_key, ids in queued_task_batches(limit=200):
                if not global_auto_queue_enabled():
                    break
                if ids:
                    run_in_task_access_context(
                        ids[0],
                        start_auto_queue_job,
                        "queue_poll",
                        ids,
                        include_all_owners=False,
                    )
        except Exception as exc:
            append_system_log("auto_queue_failed", {"error": str(exc)})
        AUTO_QUEUE_WAKE_EVENT.wait(AUTO_QUEUE_POLL_SECONDS)
        AUTO_QUEUE_WAKE_EVENT.clear()


def site_submit_reconcile_worker() -> None:
    """Resolve only uncertain remote outcomes; this worker never uploads."""
    STARTUP_RECOVERY_DONE.wait()
    while True:
        try:
            reconcile_site_submit_unknowns(limit=20)
        except Exception as exc:
            append_system_log("site_submit_reconcile_failed", {"error": str(exc)})
        SITE_SUBMIT_RECONCILE_WAKE_EVENT.wait(60)
        SITE_SUBMIT_RECONCILE_WAKE_EVENT.clear()


def test_ai_connection(req: AiTestRequest) -> dict[str, Any]:
    settings = req.settings or resolve_ai_settings(req.purpose)
    content = chat_completion(
        [
            {"role": "system", "content": "你是接口连通性测试助手。"},
            {"role": "user", "content": "请只回复：ok"},
        ],
        purpose=req.purpose,
        temperature=0,
        override_settings=settings,
    )
    return {"ok": True, "content": content.strip()[:200]}


def optimize_knowledge_item(req: KnowledgeOptimizeRequest) -> dict[str, Any]:
    library_type = clean_cell(req.library_type)
    if library_type not in {"high_imitation", "opening_phrases", "rewrite_templates"}:
        raise ValueError("资料库类型无效")
    cfg = app_config()
    if not ai_ready(cfg, "rewrite"):
        raise ValueError("AI改文模型还没有配置，无法自动优化")
    item = dict(req.item or {})
    goal = clean_cell(req.goal) or "让这个条目更适合批量自动改文，保留原意，输出更清楚。"
    library_name = {
        "high_imitation": "高仿文章库",
        "opening_phrases": "爆款开头词库",
        "rewrite_templates": "批量改文指令库",
    }[library_type]
    required_fields = {
        "high_imitation": ["name", "reference_text", "analysis"],
        "opening_phrases": ["name", "style", "content", "analysis", "slot_hint", "tags", "linked_template_ids"],
        "rewrite_templates": ["name", "system_prompt", "user_prompt_template", "required_variables", "response_mode"],
    }[library_type]
    system_prompt = (
        "你是批量小说改文系统的提示词整理助手。"
        "只根据用户给的目标优化当前资料库条目，不要发散新功能。"
        "必须返回 JSON 对象，字段 item 内只放可保存字段。"
    )
    user_prompt = json.dumps(
        {
            "library_name": library_name,
            "library_type": library_type,
            "current_item": item,
            "user_goal": goal,
            "required_fields": required_fields,
            "rules": [
                "高仿文章库只整理参考内容和拆解，不要改成批量改文指令库模板。",
                "爆款开头词库要保留开头词可被指令模板调用的特点。",
                "批量改文指令库必须保留并优化 system_prompt 和 user_prompt_template。",
                "不要删除原有 id；没有把握的字段保持原值。",
            ],
            "return_format": {"item": {field: "优化后的字段值" for field in required_fields}},
        },
        ensure_ascii=False,
    )
    def validate_optimized_item(value: Any) -> dict[str, Any]:
        if not isinstance(value, dict) or not isinstance(value.get("item"), dict):
            raise ValueError("缺少 item 对象")
        if not value["item"]:
            raise ValueError("item 对象为空")
        return value

    parsed, _content = chat_completion_strict_json(
        [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        purpose="rewrite",
        temperature=0.35,
        context="资料库优化响应",
        schema_validator=validate_optimized_item,
    )
    optimized = dict(item)
    for key, value in parsed["item"].items():
        if value not in (None, ""):
            optimized[key] = value
    return {"ok": True, "item": optimized}


def rule_ai_schema(rule_type: str) -> dict[str, Any]:
    schemas = {
        "sensitive": {
            "rules": [{"find": "要查找/命中的敏感词", "replace": "关闭AI处理时才使用的替换内容，可留空", "enabled": True}],
            "note": "只提取确实需要处理的敏感词或违规词。开启敏感词AI处理时，会按配置选择整组发送或逐条发送；replace 只作为缺失结果的本地兜底。",
        },
        "layout_rules": {
            "layout_rules": {
                "indent_spaces": 0,
                "blank_lines_before": 0,
                "apply_sensitive_replace": True,
            },
            "layout": {
                "drop_empty_lines": True,
                "trim_lines": True,
                "apply_sensitive": True,
                "apply_chapter_cleanup": True,
                "apply_symbol_rules": True,
                "apply_pair_fill": True,
            },
            "note": "批量排版不负责换行；需要换行时请使用字位符号规则。",
        },
        "chapter_exact_rules": {
            "chapter_exact_rules": [{"find": "^第[一二三四五六七八九十百千万0-9]+章.*$", "replace": "", "enabled": True}],
            "chapter_inline_rules": [],
            "settings": {"chapter_cleanup_enabled": True, "chapter_remove_standalone": True, "chapter_remove_inline": False},
        },
        "chapter_inline_rules": {
            "chapter_exact_rules": [],
            "chapter_inline_rules": [{"find": "^第[一二三四五六七八九十百千万0-9]+章", "replace": "", "enabled": True}],
            "settings": {"chapter_cleanup_enabled": True, "chapter_remove_standalone": True, "chapter_remove_inline": True},
        },
        "symbol_rules": {
            "symbol_rules": [{"find": "异常符号", "replace": "", "enabled": True}],
            "settings": {"enable_symbol_trim": True, "symbol_trim_positions": "1,2", "symbol_trim_allow_adjacent": True},
        },
        "pair_fill_rules": {
            "pair_fill_rules": [{"find": "“", "replace": "”", "enabled": True}],
        },
    }
    return schemas.get(rule_type, schemas["sensitive"])


def normalize_ai_rule_suggestions(rule_type: str, parsed: Any) -> dict[str, Any]:
    if not isinstance(parsed, dict):
        raise ValueError("AI返回不是规则对象")
    result: dict[str, Any] = {"rule_type": rule_type}
    if rule_type == "sensitive":
        result["rules"] = clean_rule_list(parsed.get("rules") or parsed.get("sensitive_rules"))
    elif rule_type == "layout_rules":
        layout_rules = parsed.get("layout_rules") if isinstance(parsed.get("layout_rules"), dict) else {}
        layout = parsed.get("layout") if isinstance(parsed.get("layout"), dict) else {}
        result["layout_rules"] = {
            key: layout_rules[key]
            for key in (
                "indent_spaces",
                "blank_lines_before",
                "apply_sensitive_replace",
            )
            if key in layout_rules
        }
        result["layout"] = {
            key: layout[key]
            for key in (
                "drop_empty_lines",
                "trim_lines",
                "apply_sensitive",
                "apply_chapter_cleanup",
                "apply_symbol_rules",
                "apply_pair_fill",
            )
            if key in layout
        }
    elif rule_type in {"chapter_exact_rules", "chapter_inline_rules"}:
        result["chapter_exact_rules"] = clean_rule_list(parsed.get("chapter_exact_rules"))
        result["chapter_inline_rules"] = clean_rule_list(parsed.get("chapter_inline_rules"))
        result["settings"] = parsed.get("settings") if isinstance(parsed.get("settings"), dict) else {}
    elif rule_type == "symbol_rules":
        result["symbol_rules"] = clean_rule_list(parsed.get("symbol_rules"))
        result["settings"] = parsed.get("settings") if isinstance(parsed.get("settings"), dict) else {}
    elif rule_type == "pair_fill_rules":
        result["pair_fill_rules"] = clean_rule_list(parsed.get("pair_fill_rules"))
    return result


def suggest_rules_with_ai(req: RuleAiSuggestRequest) -> dict[str, Any]:
    rule_type = clean_cell(req.rule_type)
    allowed = {"sensitive", "layout_rules", "chapter_exact_rules", "chapter_inline_rules", "symbol_rules", "pair_fill_rules"}
    if rule_type not in allowed:
        raise ValueError("规则类型无效")
    if not clean_cell(req.sample_text) and rule_type != "layout_rules":
        raise ValueError("请输入样本文案")
    cfg = app_config()
    if not ai_ready(cfg, "rewrite"):
        raise ValueError("AI改文模型还没有配置，无法生成规则")
    names = {
        "sensitive": "敏感词AI助手",
        "layout_rules": "批量排版AI助手",
        "chapter_exact_rules": "章节整行清洗AI助手",
        "chapter_inline_rules": "章节行内清洗AI助手",
        "symbol_rules": "字位符号AI助手",
        "pair_fill_rules": "成对补符号AI助手",
    }
    system_prompt = (
        f"你是{names[rule_type]}。你只负责生成当前规则类型可以直接保存使用的规则。"
        "不要输出解释，不要输出Markdown，只输出JSON对象。"
    )
    user_prompt = json.dumps(
        {
            "rule_type": rule_type,
            "sample_text": req.sample_text,
            "user_goal": clean_cell(req.goal) or "根据样本文案生成可用规则。",
            "current_config": req.current_config or {},
            "required_json": rule_ai_schema(rule_type),
            "rules": [
                "敏感词规则必须有 find、enabled；replace 可留空，只有关闭敏感词AI处理时才会用于普通替换。",
                "章节规则的 find 可以是正则表达式，replace 通常为空。",
                "字位符号规则的 find 是单个或少量符号，位置参数放到 settings。",
                "成对补符号规则 find 是左符号，replace 是右符号。",
                "排版规则只返回参数，不返回具体正文。",
                "只生成确实有用、可直接加入系统规则的内容。",
            ],
        },
        ensure_ascii=False,
    )
    def validate_rule_response(value: Any) -> dict[str, Any]:
        normalized = normalize_ai_rule_suggestions(rule_type, value)
        payload_keys = [key for key in normalized if key not in {"rule_type"}]
        if not payload_keys or not any(normalized.get(key) for key in payload_keys):
            raise ValueError("没有生成可保存的规则")
        return {"parsed": value, "normalized": normalized}

    validated, content = chat_completion_strict_json(
        [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        purpose="rewrite",
        temperature=0.2,
        context="规则生成响应",
        schema_validator=validate_rule_response,
    )
    suggestions = dict(validated["normalized"])
    suggestions["assistant_name"] = names[rule_type]
    suggestions["raw_model_text"] = content[:3000]
    return {"ok": True, "suggestions": suggestions}


def current_process_job_id() -> str:
    owner_key = process_owner_key()
    with PROCESS_JOB_LOCKS_LOCK:
        active_id = ACTIVE_PROCESS_JOB_IDS.get(owner_key, "")
    if not active_id and PROCESS_JOB_LOCK.locked() and ACTIVE_PROCESS_JOB_ID != "task_cleanup":
        # Compatibility for pre-owner jobs that used the singleton lock.
        active_id = ACTIVE_PROCESS_JOB_ID
    if not active_id:
        return ""
    job = read_json(process_job_path(active_id), {}) or {}
    if (
        isinstance(job, dict)
        and clean_cell(job.get("status")) in {"running", "stopping"}
        and not clean_cell(job.get("finished_at"))
        and process_job_matches_current_control_scope(job)
    ):
        return active_id
    clear_process_owner_runtime(owner_key, active_id, replace_lock=True)
    return ""


def clean_push_cell(value: Any) -> str:
    return re.sub(r"[\t\r\n]+", " ", clean_cell(value)).strip()


def workbench_push_title_key(value: Any) -> str:
    return clean_push_cell(value)


def existing_workbench_push_title_map() -> dict[str, str]:
    result: dict[str, str] = {}
    for path in META_DIR.glob("*.json"):
        meta = read_json(path, {})
        if not isinstance(meta, dict):
            continue
        owner_type, owner_id = task_owner_from_meta(meta)
        if owner_type != OWNER_SYSTEM or owner_id != SYSTEM_OWNER_ID:
            continue
        title_key = workbench_push_title_key(meta.get("book_name"))
        book_id = safe_book_id(meta.get("book_id") or path.stem)
        if title_key and book_id and title_key not in result:
            result[title_key] = book_id
    return result


def workbench_push_line(book: WorkbenchPushBook) -> tuple[str, str, str]:
    book_id = safe_book_id(book.book_id)
    if not book_id:
        return "", "", "书籍ID无效"
    book_name = clean_push_cell(book.book_name)
    category = clean_push_cell(book.category)
    return book_id, "\t".join([book_id, book_name, category, category]), ""


def workbench_push_row(book: WorkbenchPushBook) -> tuple[str, dict[str, Any], str]:
    book_id = safe_book_id(book.book_id)
    if not book_id:
        return "", {}, "书籍ID无效"
    book_name = clean_push_cell(book.book_name)
    category = clean_push_cell(book.category)
    return (
        book_id,
        {
            "book_id": book_id,
            "book_name": book_name,
            "tags": category,
            "reason": category,
            "rating": clean_push_cell(book.recommendation_level),
            "parse_mode": "workbench_push",
            "source_line": "\t".join(
                [
                    clean_push_cell(book.updated_time),
                    book_id,
                    book_name,
                    clean_push_cell(book.author),
                    category,
                    clean_push_cell(book.recommendation_level),
                ]
            ),
        },
        "",
    )


def record_workbench_push_timestamp(book_id: str, row: dict[str, Any], req: WorkbenchPushRequest, push_time: str) -> dict[str, Any]:
    meta = read_meta(book_id)
    if not meta:
        return {}
    if not clean_cell(meta.get("first_pushed_at")):
        meta["first_pushed_at"] = meta.get("pushed_at") or push_time
    meta["owner_type"] = OWNER_SYSTEM
    meta["owner_id"] = SYSTEM_OWNER_ID
    meta["source_book_id"] = source_book_id_from_task_id(meta.get("source_book_id") or book_id)
    meta["display_book_id"] = meta["source_book_id"]
    meta["pushed_at"] = push_time
    meta["last_pushed_at"] = push_time
    meta["push_source"] = clean_cell(req.source)
    meta["source_run_id"] = clean_cell(req.source_run_id) or meta.get("source_run_id", "")
    meta["queue_trigger_mode"] = clean_cell(req.trigger_mode) or meta.get("queue_trigger_mode", "")
    if clean_cell(row.get("source_line")):
        meta["source_line"] = clean_cell(row.get("source_line"))
    meta["updated_at"] = push_time
    write_meta(book_id, meta)
    return meta


def integrations_config(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    return dict(normalize_app_config(cfg or app_config()).get("integrations") or {})


def workbench_push_enabled(cfg: dict[str, Any] | None = None) -> bool:
    return integrations_config(cfg).get("workbench_push_enabled", True) is not False


def system_push_access_context() -> dict[str, Any]:
    return {
        "mode": "local",
        "owner_type": OWNER_SYSTEM,
        "owner_id": SYSTEM_OWNER_ID,
        "is_local_admin": True,
    }


def require_push_integration_admin() -> None:
    if not local_admin_global_view():
        raise HTTPException(status_code=403, detail="push integrations are local-admin only")


def bookid_fetch_config(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    data = integrations_config(cfg)
    return {
        "enabled": data.get("bookid_fetch_enabled", False) is True,
        "url": clean_cell(data.get("bookid_fetch_url")) or DEFAULT_BOOKID_FETCH_URL,
        "interval_minutes": max(1, min(parse_int(data.get("bookid_fetch_interval_minutes"), 5), 1440)),
        "platform_id": clean_cell(data.get("bookid_fetch_platform_id")) or "2",
    }


def system_auto_queue_enabled(cfg: dict[str, Any] | None = None) -> bool:
    token = CURRENT_ACCESS_CONTEXT.set(system_push_access_context())
    try:
        return effective_auto_queue_enabled(cfg)
    finally:
        CURRENT_ACCESS_CONTEXT.reset(token)


def console_bookid_fetch_config(reason: str, cfg: dict[str, Any] | None = None) -> None:
    data = normalize_app_config(cfg or local_app_config())
    settings = bookid_fetch_config(data)
    console_log(
        f"bookid_config: reason={reason} enabled={str(settings['enabled']).lower()} "
        f"url={settings['url']} interval_minutes={settings['interval_minutes']} "
        f"platform_id={settings['platform_id']} auto_queue={str(system_auto_queue_enabled(data)).lower()} "
        f"will_poll={str(settings['enabled'] and bool(settings['url'])).lower()}"
    )


def maybe_wake_bookid_fetch_after_config_save(previous_cfg: dict[str, Any], saved_cfg: dict[str, Any]) -> bool:
    current = bookid_fetch_config(saved_cfg)
    should_run_now = current["enabled"] and bool(current["url"])
    if should_run_now:
        owner_type, owner_id = OWNER_SYSTEM, SYSTEM_OWNER_ID
        state = read_bookid_fetch_state(owner_type, owner_id)
        state["next_run_at"] = ""
        state["wake_reason"] = "config_save"
        write_bookid_fetch_state(owner_type, owner_id, state)
    BOOKID_FETCH_WAKE_EVENT.set()
    return should_run_now


def bookid_fetch_owner_for_current() -> tuple[str, str]:
    return OWNER_SYSTEM, SYSTEM_OWNER_ID


def bookid_fetch_state_path(owner_type: str, owner_id: str) -> Path:
    owner_key = site_submit_owner_key(owner_type, owner_id)
    return BOOKID_FETCH_STATE_DIR / f"{owner_key}.json"


def read_bookid_fetch_state(owner_type: str, owner_id: str) -> dict[str, Any]:
    data = read_json(bookid_fetch_state_path(owner_type, owner_id), {}) or {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("owner_type", owner_type)
    data.setdefault("owner_id", owner_id)
    data.setdefault("seen_ids_by_platform", {})
    return data


def write_bookid_fetch_state(owner_type: str, owner_id: str, data: dict[str, Any]) -> None:
    data = dict(data or {})
    data["owner_type"] = owner_type
    data["owner_id"] = owner_id
    data["updated_at"] = now_iso()
    write_json(bookid_fetch_state_path(owner_type, owner_id), data)


def bookid_fetch_seen_ids(owner_type: str, owner_id: str, platform_id: str) -> set[str]:
    state = read_bookid_fetch_state(owner_type, owner_id)
    by_platform = state.get("seen_ids_by_platform") if isinstance(state.get("seen_ids_by_platform"), dict) else {}
    return {safe_book_id(item) for item in normalize_items(by_platform.get(clean_cell(platform_id))) if safe_book_id(item)}


def mark_bookid_fetch_seen(owner_type: str, owner_id: str, platform_id: str, ids: list[str]) -> None:
    valid_ids = [safe_book_id(item) for item in ids if safe_book_id(item)]
    if not valid_ids:
        return
    state = read_bookid_fetch_state(owner_type, owner_id)
    by_platform = state.get("seen_ids_by_platform") if isinstance(state.get("seen_ids_by_platform"), dict) else {}
    platform_key = clean_cell(platform_id) or "2"
    seen = {safe_book_id(item) for item in normalize_items(by_platform.get(platform_key)) if safe_book_id(item)}
    seen.update(valid_ids)
    by_platform[platform_key] = sorted(seen)
    state["seen_ids_by_platform"] = by_platform
    write_bookid_fetch_state(owner_type, owner_id, state)


def task_exists_for_owner_source(source_book_id: str, platform_id: str, owner_type: str, owner_id: str) -> str:
    source_id = source_book_id_from_task_id(source_book_id)
    target_owner_key = site_submit_owner_key(owner_type, owner_id)
    for path in META_DIR.glob("*.json"):
        meta = read_json(path, {}) or {}
        if not isinstance(meta, dict):
            continue
        meta_source = source_book_id_from_task_id(meta.get("source_book_id") or meta.get("display_book_id") or meta.get("book_id") or path.stem)
        if meta_source != source_id:
            continue
        meta_platform = clean_cell(meta.get("platform_id"))
        if clean_cell(platform_id) and meta_platform and meta_platform != clean_cell(platform_id):
            continue
        meta_owner_type, meta_owner_id = task_owner_from_meta(meta)
        meta_owner_key = site_submit_owner_key(meta_owner_type, meta_owner_id)
        if owner_type == OWNER_USER:
            if meta_owner_key == target_owner_key:
                return safe_book_id(meta.get("book_id") or path.stem)
        elif meta_owner_type in {OWNER_LOCAL, OWNER_SYSTEM}:
            return safe_book_id(meta.get("book_id") or path.stem)
    return ""


def bookid_fetch_duplicate_reason(source_book_id: str, platform_id: str, owner_type: str, owner_id: str) -> tuple[bool, str, str]:
    source_id = source_book_id_from_task_id(source_book_id)
    if source_id in bookid_fetch_seen_ids(owner_type, owner_id, platform_id):
        return True, "history_seen", ""
    existing_task_id = task_exists_for_owner_source(source_id, platform_id, owner_type, owner_id)
    if existing_task_id:
        return True, "task_exists", existing_task_id
    if owner_type in {OWNER_LOCAL, OWNER_SYSTEM} and permanent_delete_path(source_id).exists():
        return True, "permanent_deleted", ""
    return False, "", ""


def create_bookid_fetch_task(source_book_id: str, platform: dict[str, Any], max_txt: int, ai_count: int, fetched_at: str, fetch_url: str, trigger: str) -> dict[str, Any]:
    owner_type, owner_id = bookid_fetch_owner_for_current()
    source_id = source_book_id_from_task_id(source_book_id)
    row = {
        "book_id": task_storage_id(source_id, owner_type, owner_id),
        "source_book_id": source_id,
        "owner_type": owner_type,
        "owner_id": owner_id,
        "book_name": "待抓取书名",
        "style": "",
        "gender": "",
        "tags": "",
        "reason": "",
        "rating": "",
        "parse_mode": BOOKID_PARSE_MODE,
        "classify_status": "waiting_bookinfo",
        "source_line": source_id,
    }
    meta = merge_task_meta(row, platform, max_txt, ai_count)
    meta["status"] = "queued"
    meta["queue_status"] = "pending"
    meta["queue_source"] = BOOKID_FETCH_SOURCE
    meta["queue_trigger_mode"] = clean_cell(trigger)
    meta["first_pushed_at"] = meta.get("first_pushed_at") or fetched_at
    meta["pushed_at"] = fetched_at
    meta["last_pushed_at"] = fetched_at
    meta["push_source"] = BOOKID_FETCH_SOURCE
    meta["bookid_fetch_url"] = fetch_url
    meta["bookinfo_status"] = "waiting_fetch"
    meta["classify_status"] = "waiting_bookinfo"
    if meta.get("original_status") != "done":
        meta["original_status"] = "waiting_fetch"
    if not task_ai_generation_complete(meta["book_id"], meta):
        meta["ai_status"] = meta.get("ai_status") or "waiting_original"
    meta["updated_at"] = fetched_at
    write_meta(meta["book_id"], meta)
    append_log(meta["book_id"], "bookid_fetch_accepted", {"source_book_id": source_id, "url": fetch_url, "trigger": trigger})
    append_realtime_event(
        "bookid_fetch_accepted",
        {
            "book_id": meta["book_id"],
            "source_book_id": source_id,
            "status": "accepted",
            "message": "书城ID接口已新增任务，等待抓原文补齐书名。",
        },
    )
    return meta


def bookid_fetch_text_from_request(req: BookIdFetchRunRequest, cfg: dict[str, Any]) -> tuple[str, str]:
    settings = bookid_fetch_config(cfg)
    if clean_cell(req.input_text):
        return str(req.input_text or ""), "manual_input"
    url = clean_cell(req.url) or settings["url"]
    response = requests.get(url, timeout=max(3, parse_int(dict(cfg.get("fetch") or {}).get("timeout_seconds"), 30)))
    response.raise_for_status()
    response.encoding = response.encoding or "utf-8"
    return response.text, url


def run_bookid_fetch(req: BookIdFetchRunRequest | None = None, *, trigger: str = "manual") -> dict[str, Any]:
    req = req or BookIdFetchRunRequest()
    if current_owner_type_and_id() != (OWNER_SYSTEM, SYSTEM_OWNER_ID):
        token = CURRENT_ACCESS_CONTEXT.set(system_push_access_context())
        try:
            return run_bookid_fetch(req, trigger=trigger)
        finally:
            CURRENT_ACCESS_CONTEXT.reset(token)
    cfg = app_config()
    settings = bookid_fetch_config(cfg)
    owner_type, owner_id = bookid_fetch_owner_for_current()
    if not settings["enabled"] and not req.force:
        console_log(
            f"bookid_fetch: status=disabled url={settings['url']} fetched=0 unique=0 accepted=0 "
            "skipped_duplicate=0 failed=0 auto_queue=false reason=interface_disabled"
        )
        return {"ok": False, "status": "disabled", "message": "书城ID接口已关闭。", "accepted": 0, "skipped_duplicate": 0, "failed": 0, "results": []}
    if not BOOKID_FETCH_RUN_LOCK.acquire(blocking=False):
        console_log(
            f"bookid_fetch: status=busy url={settings['url']} fetched=0 unique=0 accepted=0 "
            "skipped_duplicate=0 failed=0 reason=thread_lock_busy"
        )
        return {"ok": False, "status": "busy", "message": "书城ID接口正在拉取中。", "accepted": 0, "skipped_duplicate": 0, "failed": 0, "results": []}
    lock = CrossProcessFileLock(f"bookid_fetch_{site_submit_owner_key(owner_type, owner_id)}")
    if not lock.acquire(timeout=0.0):
        BOOKID_FETCH_RUN_LOCK.release()
        console_log(
            f"bookid_fetch: status=busy url={settings['url']} fetched=0 unique=0 accepted=0 "
            "skipped_duplicate=0 failed=0 reason=file_lock_busy"
        )
        return {"ok": False, "status": "busy", "message": "当前账号书城ID接口正在拉取中。", "accepted": 0, "skipped_duplicate": 0, "failed": 0, "results": []}
    fetched_at = now_iso()
    state = read_bookid_fetch_state(owner_type, owner_id)
    try:
        platform_id = clean_cell(req.platform_id) or settings["platform_id"]
        platform = platform_by_id(platform_id)
        fetch_cfg = dict(cfg.get("fetch") or {})
        rewrite = dict(cfg.get("rewrite") or {})
        max_ai_count = int(rewrite.get("max_ai_count") or 5)
        max_txt = int(fetch_cfg.get("default_max_txt") or 4000)
        ai_count = max(1, min(int(rewrite.get("default_ai_count") or 1), max_ai_count))
        try:
            text, source = bookid_fetch_text_from_request(req, cfg)
            raw_ids = re.findall(r"\d{5,25}", str(text or ""))
            source_ids = parse_book_ids_from_text(text)
            failed = 0
            error = ""
        except Exception as exc:
            raw_ids = []
            source_ids = []
            source = clean_cell(req.url) or settings["url"]
            failed = 1
            error = str(exc)
        results: list[dict[str, Any]] = []
        queued_ids: list[str] = []
        skipped_duplicate = max(0, len(raw_ids) - len(source_ids))
        accepted = 0
        mark_seen_ids: list[str] = []
        if error:
            results.append({"book_id": "", "status": "failed", "error": error})
        for source_id in source_ids:
            duplicate, reason, existing_task_id = bookid_fetch_duplicate_reason(source_id, platform_id, owner_type, owner_id)
            if duplicate:
                skipped_duplicate += 1
                results.append({"book_id": source_id, "existing_task_id": existing_task_id, "status": "skipped_duplicate", "reason": reason})
                mark_seen_ids.append(source_id)
                append_realtime_event(
                    "bookid_fetch_duplicate",
                    {
                        "book_id": source_id,
                        "existing_task_id": existing_task_id,
                        "status": "skipped_duplicate",
                        "message": "书城ID已存在或历史已拉取，跳过。",
                    },
                )
                continue
            try:
                meta = create_bookid_fetch_task(source_id, platform, max_txt, ai_count, fetched_at, source, trigger)
                accepted += 1
                queued_ids.append(meta["book_id"])
                mark_seen_ids.append(source_id)
                results.append({"book_id": source_id, "task_id": meta["book_id"], "status": "accepted", "error": ""})
            except Exception as exc:
                failed += 1
                results.append({"book_id": source_id, "status": "failed", "error": str(exc)})
                append_realtime_event(
                    "bookid_fetch_failed",
                    {"book_id": source_id, "status": "failed", "error": str(exc), "message": "书城ID任务创建失败。"},
                )
        mark_bookid_fetch_seen(owner_type, owner_id, platform_id, mark_seen_ids)
        state = read_bookid_fetch_state(owner_type, owner_id)

        queue_result: dict[str, Any] = {"started": False, "status": "paused", "job_id": ""}
        if queued_ids and effective_auto_queue_enabled(cfg):
            queue_result = start_auto_queue_job("bookid_fetch", queued_ids)
            if not queue_result.get("started") and queue_result.get("status") == "busy":
                prefetch_originals_for_tasks(queued_ids)
        queue_status = clean_cell(queue_result.get("status")) or ("queued" if queued_ids else "idle")
        will_process = bool(queued_ids) and effective_auto_queue_enabled(cfg)

        next_run_at = (dt.datetime.now() + dt.timedelta(minutes=settings["interval_minutes"])).isoformat(timespec="seconds")
        summary = {
            "ok": failed == 0,
            "status": "done" if failed == 0 else "partial",
            "trigger": trigger,
            "owner_type": owner_type,
            "owner_id": owner_id,
            "source": source,
            "platform_id": platform_id,
            "fetched_count": len(raw_ids),
            "unique_count": len(source_ids),
            "accepted": accepted,
            "skipped_duplicate": skipped_duplicate,
            "failed": failed,
            "results": results,
            "auto_queue_enabled": effective_auto_queue_enabled(cfg),
            "will_process": will_process,
            "queue_status": queue_status,
            "queued_count": len(queued_ids),
            "job_id": clean_cell(queue_result.get("job_id")),
            "poll_url": f"/api/process/jobs/{clean_cell(queue_result.get('job_id'))}" if clean_cell(queue_result.get("job_id")) else "",
            "run_at": fetched_at,
            "next_run_at": next_run_at,
            "last_error": error,
        }
        state["last_run_at"] = fetched_at
        state["next_run_at"] = next_run_at
        state["last_result"] = summary
        state["last_error"] = error
        write_bookid_fetch_state(owner_type, owner_id, state)
        append_system_log("bookid_fetch_done", {k: v for k, v in summary.items() if k != "results"})
        auto_queue_status = "enabled" if summary.get("auto_queue_enabled") else "paused"
        console_log(
            f"bookid_fetch: status={summary.get('status')} trigger={trigger} url={source} "
            f"fetched={len(raw_ids)} unique={len(source_ids)} accepted={accepted} "
            f"skipped_duplicate={skipped_duplicate} failed={failed} auto_queue={auto_queue_status} "
            f"queue_status={queue_status} queued_count={len(queued_ids)} "
            f"job_id={clean_cell(queue_result.get('job_id')) or '-'} next_run_at={next_run_at}"
        )
        return summary
    finally:
        lock.release()
        BOOKID_FETCH_RUN_LOCK.release()


def bookid_fetch_status_summary() -> dict[str, Any]:
    cfg = app_config()
    settings = bookid_fetch_config(cfg)
    owner_type, owner_id = bookid_fetch_owner_for_current()
    state = read_bookid_fetch_state(owner_type, owner_id)
    next_run_at = clean_cell(state.get("next_run_at"))
    parsed_next = parse_task_datetime(next_run_at)
    auto_queue_enabled = effective_auto_queue_enabled(cfg)
    last_result = state.get("last_result") if isinstance(state.get("last_result"), dict) else {}
    return {
        "ok": True,
        "enabled": settings["enabled"],
        "url": settings["url"],
        "interval_minutes": settings["interval_minutes"],
        "platform_id": settings["platform_id"],
        "owner_type": owner_type,
        "owner_id": owner_id,
        "auto_queue_enabled": auto_queue_enabled,
        "will_poll": bool(settings["enabled"] and settings["url"]),
        "will_process": bool(settings["enabled"] and auto_queue_enabled),
        "due_now": bool(settings["enabled"] and (not parsed_next or parsed_next <= dt.datetime.now())),
        "next_run_at": next_run_at,
        "last_run_at": clean_cell(state.get("last_run_at")),
        "last_error": clean_cell(state.get("last_error")),
        "last_result": last_result,
    }


def bookid_fetch_worker_contexts() -> list[dict[str, Any]]:
    return [system_push_access_context()]


def bookid_fetch_worker() -> None:
    STARTUP_RECOVERY_DONE.wait()
    while True:
        try:
            for ctx in bookid_fetch_worker_contexts():
                token = CURRENT_ACCESS_CONTEXT.set(ctx)
                try:
                    cfg = app_config()
                    settings = bookid_fetch_config(cfg)
                    owner_type, owner_id = bookid_fetch_owner_for_current()
                    if not settings["enabled"]:
                        continue
                    state = read_bookid_fetch_state(owner_type, owner_id)
                    next_run_at = parse_task_datetime(state.get("next_run_at"))
                    if next_run_at and next_run_at > dt.datetime.now():
                        continue
                    run_bookid_fetch(BookIdFetchRunRequest(), trigger="poll")
                except Exception as exc:
                    append_system_log("bookid_fetch_worker_failed", {"owner": ctx, "error": str(exc)})
                    console_log(f"bookid_fetch: status=failed trigger=poll error={exc}")
                finally:
                    CURRENT_ACCESS_CONTEXT.reset(token)
        finally:
            BOOKID_FETCH_WAKE_EVENT.wait(60)
            BOOKID_FETCH_WAKE_EVENT.clear()


def push_workbench_books(req: WorkbenchPushRequest) -> dict[str, Any]:
    if current_owner_type_and_id() != (OWNER_SYSTEM, SYSTEM_OWNER_ID):
        token = CURRENT_ACCESS_CONTEXT.set(system_push_access_context())
        try:
            return push_workbench_books(req)
        finally:
            CURRENT_ACCESS_CONTEXT.reset(token)
    received_count = len(req.books or [])
    cfg = app_config()
    def finish(result: dict[str, Any]) -> dict[str, Any]:
        console_log(
            f"workbench_push: status={result.get('status')} source={clean_cell(req.source) or '-'} "
            f"received={received_count} new={result.get('created', 0)} accepted={result.get('accepted', 0)} "
            f"skipped_duplicate={result.get('skipped_duplicate', 0)} failed={result.get('failed', 0)} "
            f"auto_queue={'enabled' if result.get('auto_queue_enabled', effective_auto_queue_enabled(cfg)) else 'paused'} "
            f"job_id={clean_cell(result.get('job_id')) or '-'}"
        )
        return result
    if not workbench_push_enabled(cfg):
        append_system_log("workbench_push_disabled", {"source": clean_cell(req.source), "source_run_id": clean_cell(req.source_run_id), "count": len(req.books or [])})
        return finish({
            "ok": False,
            "status": "disabled",
            "job_id": "",
            "accepted": 0,
            "created": 0,
            "skipped_duplicate": 0,
            "failed": 0,
            "results": [],
            "poll_url": "",
            "auto_queue_enabled": False,
            "message": "书单爬取数据显示 - 最终版推送接口已关闭。",
        })
    if not req.books:
        return finish({
            "ok": True,
            "status": "skipped",
            "job_id": "",
            "accepted": 0,
            "created": 0,
            "skipped_duplicate": 0,
            "failed": 0,
            "results": [],
            "poll_url": "",
        })
    seen: set[str] = set()
    seen_titles: set[str] = set()
    existing_title_map = existing_workbench_push_title_map()
    queued_ids: list[str] = []
    results: list[dict[str, Any]] = []
    skipped_duplicate = 0
    failed = 0
    created = 0
    fetch_cfg = dict(cfg.get("fetch") or {})
    rewrite = dict(cfg.get("rewrite") or {})
    max_ai_count = int(rewrite.get("max_ai_count") or 5)
    max_txt = int(fetch_cfg.get("default_max_txt") or 4000)
    ai_count = max(1, min(int(rewrite.get("default_ai_count") or 1), max_ai_count))
    platform = platform_by_id(clean_cell(req.platform_id) or "2")
    for book in req.books:
        book_id, row, error = workbench_push_row(book)
        if error:
            failed += 1
            results.append({"book_id": book_id or clean_cell(book.book_id), "status": "failed", "error": error})
            append_realtime_event(
                "workbench_push_failed",
                {
                    "book_id": book_id or clean_cell(book.book_id),
                    "book_name": clean_push_cell(book.book_name),
                    "status": "failed",
                    "error": error,
                    "source_run_id": clean_cell(req.source_run_id),
                },
            )
            continue
        row["source_book_id"] = book_id
        row["owner_type"] = OWNER_SYSTEM
        row["owner_id"] = SYSTEM_OWNER_ID
        title_key = workbench_push_title_key(row.get("book_name"))
        if permanently_deleted_by_local(book_id):
            if title_key:
                seen_titles.add(title_key)
                existing_title_map.setdefault(title_key, book_id)
            skipped_duplicate += 1
            results.append({"book_id": book_id, "status": "skipped_permanent_delete", "error": "本机管理员已永久删除，视为已完成"})
            append_realtime_event("workbench_push_permanent_skipped", {"book_id": book_id, "status": "skipped_permanent_delete", "message": "永久删除任务不再推送"})
            continue
        if book_id in seen:
            skipped_duplicate += 1
            append_realtime_event(
                "workbench_push_duplicate",
                {
                    "book_id": book_id,
                    "book_name": row.get("book_name", ""),
                    "status": "skipped_duplicate",
                    "message": "本轮推送重复",
                    "source_run_id": clean_cell(req.source_run_id),
                },
            )
            results.append({"book_id": book_id, "status": "skipped_duplicate", "error": "本次推送重复"})
            continue
        seen.add(book_id)
        if title_key:
            duplicate_title_id = existing_title_map.get(title_key)
            if title_key in seen_titles or (duplicate_title_id and duplicate_title_id != book_id):
                skipped_duplicate += 1
                kept_id = duplicate_title_id or ""
                append_realtime_event(
                    "workbench_push_duplicate",
                    {
                        "book_id": book_id,
                        "book_name": row.get("book_name", ""),
                        "matched_book_id": kept_id,
                        "status": "skipped_duplicate",
                        "message": "书名完全相同，已保留其中一个ID",
                        "source_run_id": clean_cell(req.source_run_id),
                    },
                )
                results.append(
                    {
                        "book_id": book_id,
                        "matched_book_id": kept_id,
                        "status": "skipped_duplicate",
                        "error": "书名完全相同，已保留其中一个ID",
                    }
                )
                continue
            seen_titles.add(title_key)
        push_time = now_iso()
        if meta_path(book_id).exists():
            if title_key:
                existing_title_map.setdefault(title_key, book_id)
            record_workbench_push_timestamp(book_id, row, req, push_time)
            if task_needs_queue_processing(book_id, cfg):
                queued_ids.append(book_id)
                append_realtime_event(
                    "workbench_push_queued",
                    {
                        "book_id": book_id,
                        "book_name": row.get("book_name", ""),
                        "status": "queued",
                        "message": "任务已存在，继续补处理",
                        "source_run_id": clean_cell(req.source_run_id),
                    },
                )
                results.append({"book_id": book_id, "status": "queued", "error": "任务已存在，继续补处理"})
            else:
                skipped_duplicate += 1
                results.append({"book_id": book_id, "status": "skipped_duplicate", "error": "任务已存在且已完成"})
            append_realtime_event(
                "workbench_push_existing",
                {
                    "book_id": book_id,
                    "book_name": row.get("book_name", ""),
                    "status": (results[-1] or {}).get("status", "") if results else "",
                    "message": (results[-1] or {}).get("error", "") if results else "",
                    "source_run_id": clean_cell(req.source_run_id),
                },
            )
            continue
        meta = merge_task_meta(row, platform, max_txt, ai_count)
        meta["status"] = "queued"
        meta["queue_status"] = "pending"
        meta["queue_source"] = "workbench_push"
        meta["queue_trigger_mode"] = clean_cell(req.trigger_mode)
        meta["source_run_id"] = clean_cell(req.source_run_id)
        meta["first_pushed_at"] = push_time
        meta["pushed_at"] = push_time
        meta["last_pushed_at"] = push_time
        meta["push_source"] = clean_cell(req.source)
        if not clean_cell(meta.get("style")) or not clean_cell(meta.get("gender")):
            meta["classify_status"] = meta.get("classify_status") or "waiting_classify"
        if meta.get("original_status") != "done":
            meta["original_status"] = meta.get("original_status") or "waiting_fetch"
        if not task_ai_generation_complete(book_id, meta):
            meta["ai_status"] = meta.get("ai_status") or "waiting_original"
        meta["updated_at"] = push_time
        write_meta(book_id, meta)
        append_log(book_id, "workbench_push_accepted", {"source": req.source, "source_run_id": req.source_run_id, "trigger_mode": req.trigger_mode})
        append_realtime_event(
            "workbench_push_accepted",
            {
                "book_id": book_id,
                "book_name": meta.get("book_name", ""),
                "status": "accepted",
                "message": "推送已接收并入队",
                "source_run_id": clean_cell(req.source_run_id),
            },
        )
        created += 1
        queued_ids.append(book_id)
        if title_key:
            existing_title_map.setdefault(title_key, book_id)
        results.append({"book_id": book_id, "status": "accepted", "error": ""})

    if not queued_ids:
        return finish({
            "ok": failed == 0,
            "status": "skipped" if failed == 0 else "failed",
            "job_id": "",
            "accepted": 0,
            "created": created,
            "skipped_duplicate": skipped_duplicate,
            "failed": failed,
            "results": results,
            "poll_url": "",
        })

    workflow = dict(cfg.get("workflow") or {})
    if not effective_auto_queue_enabled(cfg):
        append_system_log(
            "workbench_push_queued_auto_paused",
            {"count": len(queued_ids), "ids": queued_ids[:100], "source_run_id": clean_cell(req.source_run_id)},
        )
        return finish({
            "ok": True,
            "status": "paused",
            "job_id": "",
            "accepted": len(queued_ids),
            "created": created,
            "skipped_duplicate": skipped_duplicate,
            "failed": failed,
            "results": results,
            "poll_url": "",
            "auto_queue_enabled": False,
            "owner_auto_queue_enabled": owner_auto_queue_enabled(cfg),
            "global_auto_queue_enabled": global_auto_queue_enabled(),
            "message": "自动队列已暂停，任务已入队；点击开启全自动后会继续处理。",
        })

    queue_result = start_auto_queue_job("workbench_push", queued_ids)
    if not queue_result.get("started") and queue_result.get("status") == "busy":
        prefetch_originals_for_tasks(queued_ids)
    job_id = str(queue_result.get("job_id") or "")
    return finish({
        "ok": True,
        "status": "running" if queue_result.get("started") else "queued",
        "job_id": job_id,
        "accepted": len(queued_ids),
        "created": created,
        "skipped_duplicate": skipped_duplicate,
        "failed": failed,
        "results": results,
        "poll_url": f"/api/process/jobs/{job_id}" if job_id else "",
        "auto_queue_enabled": True,
    })


ensure_dirs()
app = FastAPI(title="批量原文改文系统")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
STARTUP_TASKS_STARTED = False
STARTUP_RECOVERY_STARTED = False
STARTUP_RECOVERY_DONE = threading.Event()
STARTUP_RECOVERY_STAGE = "not_started"
STARTUP_RECOVERY_ERROR = ""
STARTUP_RECOVERY_STARTED_AT = ""


def startup_recovery_status() -> dict[str, str]:
    if not STARTUP_RECOVERY_STARTED or STARTUP_RECOVERY_DONE.is_set():
        return {"status": "ready", "message": ""}
    if STARTUP_RECOVERY_ERROR:
        return {"status": "failed", "message": "启动恢复失败，任务尚未接收，请检查系统日志。", "stage": STARTUP_RECOVERY_STAGE, "started_at": STARTUP_RECOVERY_STARTED_AT}
    return {"status": "recovering", "message": "系统正在恢复任务状态，处理请求暂未接收，请稍后重试。", "stage": STARTUP_RECOVERY_STAGE, "started_at": STARTUP_RECOVERY_STARTED_AT}


def require_startup_recovery_ready() -> None:
    state = startup_recovery_status()
    if state["status"] != "ready":
        raise HTTPException(status_code=503, detail=state["message"])


def wait_for_startup_recovery() -> None:
    if STARTUP_RECOVERY_STARTED and not STARTUP_RECOVERY_DONE.is_set():
        STARTUP_RECOVERY_DONE.wait()


def request_port(request: Request) -> int:
    host = clean_cell(request.headers.get("host"))
    if ":" in host:
        raw_port = host.rsplit(":", 1)[-1]
        try:
            return int(raw_port)
        except ValueError:
            pass
    if request.url.port:
        return int(request.url.port)
    server = request.scope.get("server")
    if isinstance(server, tuple) and len(server) >= 2:
        try:
            return int(server[1])
        except Exception:
            return LOCAL_PORT
    return LOCAL_PORT


def is_portal_request(request: Request) -> bool:
    return request_port(request) == PORTAL_PORT


def portal_public_path(path: str) -> bool:
    return (
        path == "/"
        or path == "/favicon.ico"
        or path.startswith("/static/")
        or path in {"/api/auth/login", "/api/auth/logout", "/api/auth/me"}
    )


@app.middleware("http")
async def access_control_middleware(request: Request, call_next):
    path = request.url.path
    if not is_portal_request(request):
        switch_user_id = clean_cell(request.cookies.get(ADMIN_SWITCH_COOKIE, ""))
        context = await asyncio.to_thread(admin_switch_context, switch_user_id) if switch_user_id else None
        if context is None:
            context = {"mode": "local", "owner_type": OWNER_LOCAL, "owner_id": LOCAL_ADMIN_ID, "is_local_admin": True}
        token = CURRENT_ACCESS_CONTEXT.set(context)
        try:
            response = await call_next(request)
            response.headers["X-Rewrite-Access-Mode"] = "local"
            if switch_user_id and context.get("owner_type") != OWNER_USER:
                response.delete_cookie(ADMIN_SWITCH_COOKIE)
            return response
        finally:
            CURRENT_ACCESS_CONTEXT.reset(token)

    if path.startswith("/api/integrations/workbench/push"):
        return JSONResponse(status_code=403, content={"detail": "访客地址禁止访问推送接口"})
    if path.startswith("/api/admin/"):
        return JSONResponse(status_code=403, content={"detail": "访客地址不能管理账号"})

    session_token = request.cookies.get(ACCESS_SESSION_COOKIE, "")
    account = await asyncio.to_thread(resolve_session_user, session_token) if session_token else None
    if not account and path.startswith("/api/") and not portal_public_path(path):
        return JSONResponse(status_code=401, content={"detail": "login_required"})

    if account:
        user_id = clean_cell(account.get("user_id"))
        context = {
            "mode": "portal",
            "owner_type": OWNER_USER,
            "owner_id": user_id,
            "user_id": user_id,
            "username": clean_cell(account.get("username")),
            "display_name": clean_cell(account.get("display_name")),
            "is_local_admin": False,
        }
    else:
        context = {"mode": "portal", "owner_type": "", "owner_id": "", "is_local_admin": False}
    token = CURRENT_ACCESS_CONTEXT.set(context)
    try:
        response = await call_next(request)
        response.headers["X-Rewrite-Access-Mode"] = "portal"
        return response
    finally:
        CURRENT_ACCESS_CONTEXT.reset(token)


@app.middleware("http")
async def retention_mutation_guard(request: Request, call_next):
    """Keep a short cleanup batch from racing task-changing web requests."""
    global RETENTION_ACTIVE_MUTATIONS, RETENTION_WAITING_MUTATIONS
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return await call_next(request)
    waiting = False
    acquired = False
    with RETENTION_GATE_LOCK:
        if RETENTION_BATCH_RUNNING:
            RETENTION_WAITING_MUTATIONS += 1
            waiting = True
        else:
            RETENTION_ACTIVE_MUTATIONS += 1
            acquired = True
    try:
        deadline = time.monotonic() + 3.0
        while not acquired:
            with RETENTION_GATE_LOCK:
                if not RETENTION_BATCH_RUNNING:
                    RETENTION_WAITING_MUTATIONS -= 1
                    waiting = False
                    RETENTION_ACTIVE_MUTATIONS += 1
                    acquired = True
            if acquired:
                break
            if time.monotonic() >= deadline:
                return JSONResponse(status_code=503, content={"detail": "系统正在整理过期任务，本次请求尚未接收，请稍后重试。"})
            await asyncio.sleep(0.05)
        return await call_next(request)
    finally:
        with RETENTION_GATE_LOCK:
            if waiting:
                RETENTION_WAITING_MUTATIONS -= 1
            if acquired:
                RETENTION_ACTIVE_MUTATIONS -= 1


def startup_style_sync_worker() -> None:
    STARTUP_RECOVERY_DONE.wait()
    result = maybe_sync_site_styles_before_workflow()
    if result.get("ok") is False:
        append_system_log("startup_style_sync_failed", result)


def task_cleanup_worker() -> None:
    STARTUP_RECOVERY_DONE.wait()
    while True:
        delay = 3600
        try:
            result = cleanup_expired_created_tasks(limit=100)
            storage = dict(local_app_config().get("storage") or {})
            delay = max(1, min(parse_int(storage.get("cleanup_interval_hours"), 1), 8760)) * 3600
            if parse_int(result.get("deleted"), 0) >= 100:
                delay = 2
            elif parse_int(result.get("deleted"), 0) > 0:
                delay = 5
            elif result.get("status") == "busy":
                delay = 30
        except Exception as exc:
            append_system_log("task_cleanup_failed", {"error": str(exc)})
        time.sleep(delay)


def startup_recovery_worker() -> None:
    global STARTUP_RECOVERY_STAGE, STARTUP_RECOVERY_ERROR
    started_at = time.monotonic()
    try:
        append_system_log("startup_recovery_started", {})
        STARTUP_RECOVERY_STAGE = "process_job_index"
        job_index = rebuild_process_job_index(force=False)
        STARTUP_RECOVERY_STAGE = "task_queue_index"
        task_queue_index = rebuild_task_queue_index(force=False)
        result = migrate_runtime_states_if_needed(force=True)
        if result.get("skipped"):
            raise RuntimeError("启动恢复未完成：" + clean_cell(result.get("reason")))
        owner_recovery = dict(result.get("process_jobs") or {})
        append_system_log(
            "startup_recovery_finished",
            {
                "elapsed_seconds": round(time.monotonic() - started_at, 2),
                "skipped": bool(result.get("skipped")),
                "owner_recovered_tasks": parse_int(owner_recovery.get("recovered_tasks"), 0),
                "indexed_process_jobs": parse_int(job_index.get("indexed"), 0),
                "indexed_queue_tasks": parse_int(task_queue_index.get("indexed"), 0),
            },
        )
    except Exception as exc:
        STARTUP_RECOVERY_STAGE = "failed"
        STARTUP_RECOVERY_ERROR = str(exc) or exc.__class__.__name__
        append_system_log(
            "runtime_state_migration_failed",
            {"phase": "startup_background", "error": str(exc)},
        )
        return
    STARTUP_RECOVERY_STAGE = "ready"
    STARTUP_RECOVERY_DONE.set()


@app.on_event("startup")
def startup_tasks() -> None:
    global STARTUP_TASKS_STARTED, STARTUP_RECOVERY_STARTED, STARTUP_RECOVERY_STARTED_AT, STARTUP_RECOVERY_STAGE, STARTUP_RECOVERY_ERROR
    if STARTUP_TASKS_STARTED:
        return
    STARTUP_TASKS_STARTED = True
    STARTUP_RECOVERY_STARTED = True
    STARTUP_RECOVERY_STARTED_AT = now_iso()
    STARTUP_RECOVERY_STAGE = "process_job_index"
    STARTUP_RECOVERY_ERROR = ""
    STARTUP_RECOVERY_DONE.clear()
    # Let Uvicorn bind the web ports immediately. All state recovery remains
    # before queue dispatch because the workers wait on this event.
    threading.Thread(target=startup_recovery_worker, daemon=True).start()
    threading.Thread(target=startup_style_sync_worker, daemon=True).start()
    threading.Thread(target=task_cleanup_worker, daemon=True).start()
    threading.Thread(target=recover_layout_jobs, daemon=True).start()
    threading.Thread(target=schedule_ingest_worker, daemon=True).start()
    threading.Thread(target=bookid_fetch_worker, daemon=True).start()
    threading.Thread(target=site_submit_reconcile_worker, daemon=True).start()
    threading.Thread(target=auto_queue_worker, daemon=True).start()
    console_bookid_fetch_config("startup")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/favicon.ico")
def favicon() -> Response:
    return Response(status_code=204)


@app.get("/api/auth/me")
def auth_me_api() -> dict[str, Any]:
    ctx = current_access_context()
    if ctx.get("is_local_admin"):
        impersonating_id = admin_impersonating_user_id()
        impersonating_account = public_account(find_account(user_id=impersonating_id) or {}) if impersonating_id else None
        return {
            "authenticated": True,
            "mode": "local",
            "is_local_admin": True,
            "session_days": ACCESS_SESSION_DAYS,
            "admin_impersonating": bool(impersonating_id),
            "impersonating_user": impersonating_account,
            "user": {"user_id": LOCAL_ADMIN_ID, "username": "local_admin", "display_name": "本机管理员"},
        }
    if ctx.get("owner_type") == OWNER_USER:
        return {
            "authenticated": True,
            "mode": "portal",
            "is_local_admin": False,
            "session_days": ACCESS_SESSION_DAYS,
            "user": {
                "user_id": current_user_id(),
                "username": clean_cell(ctx.get("username")),
                "display_name": clean_cell(ctx.get("display_name")) or clean_cell(ctx.get("username")),
            },
        }
    return {"authenticated": False, "mode": "portal", "is_local_admin": False, "session_days": ACCESS_SESSION_DAYS, "user": None}


@app.post("/api/auth/login")
def auth_login_api(req: LoginRequest, response: Response) -> dict[str, Any]:
    account = find_account(username=req.username)
    if not account or account.get("deleted", False) is True or account.get("enabled", True) is False:
        raise HTTPException(status_code=401, detail="账号不可用或不存在")
    if not verify_account_password(account, req.password):
        raise HTTPException(status_code=401, detail="账号或密码错误")
    user_id = clean_cell(account.get("user_id"))
    token, _session = create_access_session(user_id)
    account["last_login_at"] = now_iso()
    save_account(account)
    initialize_user_files(user_id)
    response.set_cookie(
        ACCESS_SESSION_COOKIE,
        token,
        max_age=ACCESS_SESSION_DAYS * 24 * 60 * 60,
        httponly=True,
        samesite="lax",
    )
    return {"ok": True, "me": {"authenticated": True, "mode": "portal", "is_local_admin": False, "user": public_account(account)}}


@app.post("/api/auth/logout")
def auth_logout_api(request: Request, response: Response) -> dict[str, Any]:
    token = request.cookies.get(ACCESS_SESSION_COOKIE, "")
    if token:
        delete_access_session(token)
    response.delete_cookie(ACCESS_SESSION_COOKIE)
    return {"ok": True}


def require_local_admin() -> None:
    if not current_request_is_local_admin():
        raise HTTPException(status_code=403, detail="仅本机管理员可用")


def local_admin_account() -> dict[str, Any]:
    return {
        "user_id": LOCAL_ADMIN_ID,
        "username": "local_admin",
        "display_name": "本机管理员",
        "enabled": True,
        "deleted": False,
        "is_local_admin": True,
    }


def admin_accounts_payload() -> list[dict[str, Any]]:
    return [local_admin_account(), *[public_account(item) for item in read_accounts().get("accounts", [])]]


@app.get("/api/admin/accounts")
def admin_accounts_api() -> dict[str, Any]:
    require_local_admin()
    return {"accounts": admin_accounts_payload()}


@app.post("/api/admin/accounts")
def admin_create_account_api(req: AccountCreateRequest) -> dict[str, Any]:
    require_local_admin()
    account = create_access_account(req)
    return {"ok": True, "account": account, "accounts": admin_accounts_payload()}


@app.patch("/api/admin/accounts/{user_id}")
def admin_patch_account_api(user_id: str, req: AccountPatchRequest) -> dict[str, Any]:
    require_local_admin()
    account = find_account(user_id=user_id)
    if not account:
        raise HTTPException(status_code=404, detail="账号不存在")
    if req.display_name is not None:
        account["display_name"] = clean_cell(req.display_name) or account.get("username")
    if req.enabled is not None:
        account["enabled"] = bool(req.enabled)
    if req.deleted is not None:
        account["deleted"] = bool(req.deleted)
        if req.deleted:
            account["enabled"] = False
            account["deleted_at"] = now_iso()
    account = save_account(account)
    return {"ok": True, "account": public_account(account), "accounts": admin_accounts_payload()}


@app.post("/api/admin/accounts/{user_id}/reset-password")
def admin_reset_password_api(user_id: str, req: PasswordResetRequest) -> dict[str, Any]:
    require_local_admin()
    if len(str(req.password or "")) < 6:
        raise HTTPException(status_code=400, detail="密码至少 6 位")
    account = find_account(user_id=user_id)
    if not account:
        raise HTTPException(status_code=404, detail="账号不存在")
    account.update(create_password_fields(req.password))
    account = save_account(account)
    return {"ok": True, "account": public_account(account)}


@app.post("/api/admin/switch-user")
def admin_switch_user_api(req: AdminSwitchUserRequest, response: Response) -> dict[str, Any]:
    require_local_admin()
    if clean_cell(req.user_id) == LOCAL_ADMIN_ID:
        response.delete_cookie(ADMIN_SWITCH_COOKIE)
        return {"ok": True, "impersonating_user": None, "local_admin": True}
    account = find_account(user_id=req.user_id)
    if not account or account.get("deleted", False) is True:
        raise HTTPException(status_code=404, detail="账号不存在或已删除")
    user_id = clean_cell(account.get("user_id"))
    initialize_user_files(user_id)
    response.set_cookie(
        ADMIN_SWITCH_COOKIE,
        user_id,
        max_age=ACCESS_SESSION_DAYS * 24 * 60 * 60,
        httponly=True,
        samesite="lax",
    )
    return {"ok": True, "impersonating_user": public_account(account)}


@app.post("/api/admin/switch-user/clear")
def admin_clear_switch_user_api(response: Response) -> dict[str, Any]:
    # This endpoint must remain callable while the request is impersonating a
    # user; requiring the local-admin context here made it impossible to exit.
    response.delete_cookie(ADMIN_SWITCH_COOKIE)
    return {"ok": True}


@app.get("/api/config")
def get_config() -> dict[str, Any]:
    return {
        "app_config": public_app_config_for_current(),
        "platforms": platforms(),
        "styles": styles(),
        "sensitive": raw_sensitive_config(),
        "web_submit": web_submit_public_config(),
        "knowledge": read_knowledge_config(),
        "knowledge_summary": knowledge_counts(),
        "layout_fonts": smart_layout.available_fonts(),
        "task_layout_preview_available": True,
        "parse_modes": PARSE_MODES,
        "column_presets": COLUMN_PRESETS,
        "work_form": work_form_state(),
    }


@app.post("/api/config")
def save_config(payload: ConfigSaveRequest) -> dict[str, Any]:
    if payload.app_config is not None:
        previous_config = app_config()
        next_config = copy.deepcopy(payload.app_config)
        if not local_admin_global_view() and isinstance(next_config, dict):
            next_config.pop("integrations", None)
        saved_config = save_app_config(next_config)
        if local_admin_global_view():
            run_now = maybe_wake_bookid_fetch_after_config_save(previous_config, saved_config)
            console_bookid_fetch_config("config_save_run_now" if run_now else "config_save", saved_config)
    if payload.platforms is not None:
        write_json(CONFIG_PLATFORMS, payload.platforms)
    if payload.styles is not None:
        write_json(user_styles_path(current_user_id()) if is_user_context() else CONFIG_STYLES, payload.styles)
    if payload.sensitive is not None:
        write_json(CONFIG_SENSITIVE, payload.sensitive)
    if payload.knowledge is not None:
        try:
            save_knowledge_config(payload.knowledge)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "config": get_config()}


@app.post("/api/config/layout")
def save_layout_config(payload: LayoutConfigRequest) -> dict[str, Any]:
    """Update only this owner's layout options, not unrelated shared rules."""
    with FILE_LOCK:
        cfg = app_config()
        layout = dict(cfg.get("layout") or {})
        incoming = dict(payload.layout or {})
        for key in ("apply_to_original", "apply_to_ai", "apply_sensitive", "apply_chapter_cleanup"):
            if key in incoming:
                layout[key] = incoming[key] is not False
        if "smart" in incoming:
            layout["smart"] = smart_layout.normalize_settings(incoming.get("smart"))
        cfg["layout"] = layout
        saved = save_app_config(cfg)
    return {"ok": True, "layout": saved.get("layout", {})}


@app.get("/api/work-form")
def work_form_api() -> dict[str, Any]:
    return {"state": work_form_state()}


@app.post("/api/work-form")
def save_work_form_api(req: WorkFormStateRequest) -> dict[str, Any]:
    return {"ok": True, "state": save_work_form_state(req.state)}


@app.get("/api/schedules")
def schedules_api(limit: int = 100) -> dict[str, Any]:
    return {"schedules": list_schedules(limit), "server_now": now_iso()}


@app.post("/api/schedules")
def create_schedule_api(req: ScheduleCreateRequest) -> dict[str, Any]:
    return create_schedule(req)


@app.patch("/api/schedules/{schedule_id}")
def patch_schedule_api(schedule_id: str, req: SchedulePatchRequest) -> dict[str, Any]:
    status = clean_cell(req.status).lower()
    if status not in {"cancelled", "canceled", "cancel"}:
        raise HTTPException(status_code=400, detail="仅支持取消定时处理")
    return cancel_schedule(schedule_id)


@app.delete("/api/schedules/{schedule_id}")
def delete_schedule_api(schedule_id: str) -> dict[str, Any]:
    return delete_schedule_record(schedule_id)


@app.get("/api/knowledge")
def knowledge_api() -> dict[str, Any]:
    return {"summary": knowledge_counts()}


@app.post("/api/knowledge/optimize")
def optimize_knowledge_api(req: KnowledgeOptimizeRequest) -> dict[str, Any]:
    try:
        return optimize_knowledge_item(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/opening/analyze")
def opening_analyze_api(req: OpeningAnalyzeRequest) -> dict[str, Any]:
    try:
        return analyze_opening_phrase(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/opening/save")
def opening_save_api(req: OpeningSaveRequest) -> dict[str, Any]:
    try:
        result = save_opening_item(req.item)
        result["config"] = get_config()
        return result
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/opening/normalize")
def opening_normalize_api() -> dict[str, Any]:
    try:
        result = normalize_opening_library()
        result["config"] = get_config()
        return result
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/ai/test")
def ai_test_api(req: AiTestRequest) -> dict[str, Any]:
    try:
        return test_ai_connection(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/process")
def process_api(req: ProcessRequest) -> dict[str, Any]:
    require_startup_recovery_ready()
    if not clean_cell(req.input_text):
        raise HTTPException(status_code=400, detail="请输入书籍信息")
    save_work_form_state(
        {
            "platform_id": req.platform_id,
            "parse_mode": req.parse_mode,
            "column_preset_id": req.column_preset_id,
            "column_order": req.column_order,
            "input_text": req.input_text,
        }
    )
    result = process_batch(req)
    return result


@app.post("/api/process/start")
def process_start_api(req: ProcessRequest) -> dict[str, Any]:
    require_startup_recovery_ready()
    if not clean_cell(req.input_text):
        raise HTTPException(status_code=400, detail="请输入书籍信息")
    try:
        return start_process_job(req)
    except ProcessBusyError as exc:
        detail = f"已有处理任务正在运行：{exc.active_job_id or '-'}"
        raise HTTPException(status_code=409, detail=detail) from exc


@app.post("/api/process/stop")
def process_stop_api(req: ProcessStopRequest) -> dict[str, Any]:
    return stop_process_job(req)


@app.post("/api/process/queue/start")
def process_queue_start_api(req: TaskBatchRequest) -> dict[str, Any]:
    require_startup_recovery_ready()
    return start_manual_queue_job(req)


@app.get("/api/process/queue/status")
def process_queue_status_api() -> dict[str, Any]:
    return queue_status_summary()


@app.get("/api/realtime/status")
def realtime_status_api() -> dict[str, Any]:
    return realtime_status_summary()


@app.post("/api/integrations/workbench/push")
def workbench_push_api(req: WorkbenchPushRequest):
    try:
        return push_workbench_books(req)
    except ProcessBusyError as exc:
        return JSONResponse(
            status_code=409,
            content={
                "ok": False,
                "status": "busy",
                "active_job_id": exc.active_job_id or current_process_job_id(),
                "message": "已有处理任务正在运行",
            },
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/integrations/changdu/bookid-fetch/run")
def changdu_bookid_fetch_run_api(req: BookIdFetchRunRequest | None = None) -> dict[str, Any]:
    require_push_integration_admin()
    try:
        return run_bookid_fetch(req or BookIdFetchRunRequest(), trigger="manual")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/integrations/changdu/bookid-fetch/status")
def changdu_bookid_fetch_status_api() -> dict[str, Any]:
    require_push_integration_admin()
    return bookid_fetch_status_summary()


@app.get("/api/process/jobs/latest")
def process_latest_job_api(limit: int = 1) -> dict[str, Any]:
    recovery = startup_recovery_status()
    if recovery["status"] != "ready":
        return {"latest": {}, "jobs": [], "recovery": recovery}
    requested = max(1, min(parse_int(limit, 1), 20))
    jobs = []
    for job in latest_process_jobs(20):
        public_job = process_job_public_for_current(job)
        if public_job:
            jobs.append(public_job)
        if len(jobs) >= requested:
            break
    return {"latest": jobs[0] if jobs else {}, "jobs": jobs}


@app.get("/api/process/jobs/{job_id}")
def process_job_api(job_id: str) -> dict[str, Any]:
    raw_job = read_json(process_job_path(job_id), {}) or {}
    if not isinstance(raw_job, dict) or not raw_job:
        raise HTTPException(status_code=404, detail="处理任务不存在")
    if not process_job_matches_current_control_scope(raw_job):
        raise HTTPException(status_code=403, detail="无权访问该处理任务")
    raw_job.setdefault("id", re.sub(r"[^a-zA-Z0-9_-]", "", clean_cell(job_id)))
    return process_job_public_for_current(raw_job)


@app.get("/api/tasks")
def tasks_api(scope: str = "default", date: str = "", q: str = "") -> dict[str, Any]:
    require_startup_recovery_ready()
    list_scope = "date" if clean_cell(scope) == "date" else "default"
    target_date = task_list_date_filter(date)
    return {"tasks": list_tasks(list_scope, target_date, q), "scope": list_scope, "date": target_date, "query": clean_cell(q)}


@app.post("/api/tasks/batch-delete")
def batch_delete_api(req: TaskBatchRequest) -> dict[str, Any]:
    try:
        return batch_delete_tasks(req)
    except ProcessBusyError as exc:
        detail = f"正在处理任务，请处理结束后再删除：{exc.active_job_id or '-'}"
        raise HTTPException(status_code=409, detail=detail) from exc


@app.post("/api/tasks/permanent-delete")
@app.post("/api/tasks/permanent_delete")
def permanent_delete_api(req: TaskBatchRequest) -> dict[str, Any]:
    """Dedicated local-admin deletion path; never depends on client flags."""
    if not current_request_is_local_admin():
        raise HTTPException(status_code=403, detail="永久删除仅限本机管理员")
    try:
        mode = clean_cell(req.mode) or "selected"
        if mode not in {"selected", "failed", "all"}:
            raise HTTPException(status_code=400, detail="无效的永久删除范围")
        if mode == "selected" and not (req.ids or []):
            raise HTTPException(status_code=400, detail="永久删除选中任务时必须先选择任务")
        return batch_delete_tasks(TaskBatchRequest(ids=req.ids, mode=mode, permanent=True))
    except ProcessBusyError as exc:
        raise HTTPException(status_code=409, detail=f"永久删除失败：{exc.active_job_id or '-'}") from exc


@app.post("/api/tasks/batch-retry")
def batch_retry_api(req: TaskBatchRequest) -> dict[str, Any]:
    return batch_retry_tasks(req)


@app.post("/api/tasks/batch-ai-count")
def batch_ai_count_api(req: BatchAiCountRequest) -> dict[str, Any]:
    return batch_update_ai_count(req)


@app.post("/api/tasks/apply-rules")
def apply_rules_api(req: ApplyRulesRequest) -> dict[str, Any]:
    return batch_apply_rules(req)


@app.post("/api/layout/jobs")
def start_layout_job_api(req: ApplyRulesRequest) -> dict[str, Any]:
    return start_smart_layout_job(req)


@app.get("/api/layout/jobs/{job_id}")
def layout_job_status_api(job_id: str) -> dict[str, Any]:
    return layout_job_public(require_layout_job(job_id))


@app.post("/api/layout/jobs/{job_id}/cancel")
def cancel_layout_job_api(job_id: str) -> dict[str, Any]:
    with LAYOUT_JOB_LOCK:
        # Progress and cancel requests can arrive through different servers.
        # Serialize their read/modify/write operations across processes.
        layout_job_path(job_id)
        lock = CrossProcessFileLock(f"layout_state_{job_id}")
        if not lock.acquire(timeout=5):
            raise HTTPException(status_code=503, detail="排版进度暂时繁忙，请稍后重试")
        try:
            job = require_layout_job(job_id)
            if clean_cell(job.get("status")) in {"queued", "running"}:
                job["cancel_requested"] = True
                write_layout_text_atomic(layout_job_path(job_id), json.dumps(job, ensure_ascii=False))
                event = LAYOUT_JOB_EVENTS.get(job_id)
                if event is not None:
                    event.set()
            return layout_job_public(job)
        finally:
            lock.release()


@app.get("/api/web-submit/config")
def web_submit_config_api() -> dict[str, Any]:
    return {"settings": web_submit_public_config()}


@app.post("/api/web-submit/config")
def web_submit_save_config_api(req: WebSubmitConfigRequest) -> dict[str, Any]:
    incoming = dict(req.settings or {})
    current = web_submit_config()
    if not str(incoming.get("password") or "").strip() and current.get("password"):
        incoming["password"] = current.get("password")
    settings = save_web_submit_config(incoming)
    return {"ok": True, "settings": web_submit_public_config(settings)}


@app.post("/api/web-submit/sync-configs")
def web_submit_sync_configs_api() -> dict[str, Any]:
    try:
        return sync_site_submit_data("configs")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/web-submit/sync-styles")
def web_submit_sync_styles_api() -> dict[str, Any]:
    try:
        return sync_site_submit_data("styles")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/web-submit/environment")
def web_submit_environment_api() -> dict[str, Any]:
    return environment_check()


@app.post("/api/web-submit/test-visible")
def web_submit_test_visible_api(req: WebSubmitRequest) -> dict[str, Any]:
    try:
        return test_site_submit_visible(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/web-submit/preview")
def web_submit_preview_api(req: WebSubmitRequest) -> dict[str, Any]:
    try:
        return preview_site_submit(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/web-submit/submit")
def web_submit_submit_api(req: WebSubmitRequest) -> dict[str, Any]:
    try:
        return submit_site_tasks(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/rules/preview")
def rules_preview_api(req: RulePreviewRequest) -> dict[str, Any]:
    scope = clean_cell(req.scope) or "original"
    if scope not in {"original", "ai"}:
        scope = "original"
    if req.layout is not None:
        result = smart_layout.format_document(req.text, req.layout)
        return {"processed": result.pop("text"), "layout": result}
    return {"processed": process_document_text(req.text, scope)}


@app.post("/api/rules/trace")
def rules_trace_api(req: RulePreviewRequest) -> dict[str, Any]:
    scope = clean_cell(req.scope) or "original"
    if scope not in {"original", "ai"}:
        scope = "original"
    return {"stages": process_document_trace(req.text, scope)}


@app.post("/api/rules/ai-suggest")
def rules_ai_suggest_api(req: RuleAiSuggestRequest) -> dict[str, Any]:
    try:
        return suggest_rules_with_ai(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/tasks/{book_id}/layout-preview")
async def task_layout_preview_api(
    book_id: str,
    request: Request,
    version: str = "",
    columns: int | None = None,
    prefix_lines: int | None = None,
    font: str | None = None,
    enabled: bool | None = None,
    pair_fill: bool | None = None,
) -> JSONResponse:
    if not LAYOUT_PREVIEW_SLOTS.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="预览人数较多，请稍后再试")
    cancelled = threading.Event()
    overrides = {"columns": columns, "prefix_lines": prefix_lines, "font": font, "enabled": enabled, "pair_fill": pair_fill}

    def work() -> dict[str, Any]:
        try:
            return task_layout_preview(book_id, version, overrides, cancelled)
        finally:
            LAYOUT_PREVIEW_SLOTS.release()

    try:
        worker = asyncio.create_task(asyncio.to_thread(work))
    except BaseException:
        LAYOUT_PREVIEW_SLOTS.release()
        raise
    deadline = time.monotonic() + 15.0
    try:
        while True:
            done, _pending = await asyncio.wait({worker}, timeout=0.15)
            if done:
                return JSONResponse(await worker, headers={"Cache-Control": "no-store"})
            if await request.is_disconnected():
                raise HTTPException(status_code=499, detail="预览已关闭")
            if time.monotonic() >= deadline:
                raise HTTPException(status_code=504, detail="预览耗时较长，请稍后重试")
    finally:
        if not worker.done():
            cancelled.set()

            def consume_result(future: asyncio.Task[Any]) -> None:
                if not future.cancelled():
                    try:
                        future.exception()
                    except BaseException:
                        pass

            worker.add_done_callback(consume_result)


@app.get("/api/tasks/{book_id}/summary")
def task_detail_summary_api(book_id: str) -> dict[str, Any]:
    return task_detail_summary(book_id)


@app.get("/api/tasks/{book_id}/content")
def task_detail_content_api(book_id: str) -> dict[str, Any]:
    return task_detail_content(book_id)


@app.get("/api/tasks/{book_id}")
def task_detail_api(book_id: str) -> dict[str, Any]:
    return task_detail(book_id)


@app.get("/api/tasks/{book_id}/rules-trace")
def task_rules_trace_api(book_id: str) -> dict[str, Any]:
    return task_rules_trace(book_id)


@app.get("/api/tasks/{book_id}/sensitive-log")
def task_sensitive_log_api(book_id: str) -> dict[str, Any]:
    return task_sensitive_log(book_id)


@app.get("/api/tasks/{book_id}/site-submit-log")
def task_site_submit_log_api(book_id: str) -> dict[str, Any]:
    book_id = safe_book_id(book_id)
    if book_id:
        require_task_visible(book_id)
    if not book_id:
        raise HTTPException(status_code=404, detail="ID无效")
    meta = read_meta(book_id)
    if not meta:
        raise HTTPException(status_code=404, detail="任务不存在")
    rows = []
    path = web_submit_log_path(book_id)
    log_paths = [path]
    legacy_path = web_submit_legacy_log_path(book_id)
    if legacy_path != path:
        log_paths.append(legacy_path)
    for item_path in log_paths:
        if not item_path.exists():
            continue
        for line in item_path.read_text(encoding="utf-8").splitlines()[-200:]:
            try:
                rows.append(json.loads(line))
            except Exception:
                rows.append({"raw": line})
    rows = rows[-200:]
    return {"meta": meta, "result": read_web_submit_result(book_id), "logs": rows}


@app.post("/api/tasks/{book_id}/fetch")
def refetch_task_api(book_id: str) -> dict[str, Any]:
    book_id = safe_book_id(book_id)
    if not book_id:
        raise HTTPException(status_code=400, detail="ID无效")
    require_task_visible(book_id)
    lock = task_processing_cross_process_lock(book_id)
    if not lock.acquire(timeout=0):
        raise HTTPException(status_code=409, detail="任务正在处理，请稍后再试")
    try:
        return {"task": fetch_original_for_task(book_id)}
    finally:
        lock.release()


@app.post("/api/tasks/{book_id}/restore-original")
def restore_original_api(book_id: str) -> dict[str, Any]:
    try:
        book_id = safe_book_id(book_id)
        if not book_id:
            raise ValueError("ID无效")
        require_task_visible(book_id)
        lock = task_processing_cross_process_lock(book_id)
        if not lock.acquire(timeout=0):
            raise HTTPException(status_code=409, detail="任务正在处理，请稍后再试")
        try:
            return {"task": restore_original_from_backup(book_id)}
        finally:
            lock.release()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/tasks/{book_id}/restore-layout/{version}")
def restore_layout_api(book_id: str, version: str) -> dict[str, Any]:
    try:
        return {"restored": restore_layout_version(book_id, version)}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/tasks/{book_id}/generate-ai")
def generate_ai_api(book_id: str, req: GenerateAiRequest) -> dict[str, Any]:
    book_id = safe_book_id(book_id)
    if not book_id:
        raise HTTPException(status_code=400, detail="ID无效")
    require_task_visible(book_id)
    lock = task_processing_cross_process_lock(book_id)
    if not lock.acquire(timeout=0):
        raise HTTPException(status_code=409, detail="任务正在处理，请稍后再试")
    try:
        meta = read_meta(book_id)
        require_task_schedule_due(meta)
        if clean_cell(meta.get("manual_ai_retry_stage")) == "rewrite" and release_ai_manual_retry_hold(meta):
            meta["updated_at"] = now_iso()
            write_meta(book_id, meta)
        return {"task": generate_ai_for_task(book_id, req.count)}
    finally:
        lock.release()


@app.get("/api/logs")
def logs_api() -> dict[str, Any]:
    rows = []
    for path in sorted(LOG_DIR.glob("*.jsonl")):
        book_id = path.stem
        if book_id.startswith("_"):
            if not local_admin_global_view():
                continue
        else:
            meta = read_meta(book_id)
            if not meta or not task_visible_to_current(meta):
                continue
        for line in path.read_text(encoding="utf-8").splitlines()[-80:]:
            try:
                item = json.loads(line)
            except Exception:
                item = {"raw": line}
            item["book_id"] = book_id
            rows.append(item)
    rows.sort(key=lambda item: str(item.get("time", "")), reverse=True)
    return {"logs": rows[:300]}
