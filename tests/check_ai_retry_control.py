from __future__ import annotations

import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main


class FakeResponse:
    def __init__(self, status_code: int = 200, payload: dict | None = None, text: str = "", retry_after: str = "") -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text
        self.headers = {"Retry-After": retry_after} if retry_after else {}

    def json(self) -> dict:
        return self._payload


def settings(**updates: object) -> dict:
    value = {
        "base_url": "https://unit.invalid/v1",
        "api_key": "unit-key",
        "model": "unit-model",
        "timeout_seconds": 1,
        "retry_times": 2,
        "max_concurrency": 3,
        "max_tokens": 32,
        "temperature": 0,
        "top_p": 1,
        "presence_penalty": 0,
        "frequency_penalty": 0,
        "stream": False,
        "json_mode": False,
        "extra_json": {},
    }
    value.update(updates)
    return value


def check_real_immediate_retries_and_no_circuit_block() -> None:
    original_post = main.requests.post
    original_sleep = main.time.sleep
    calls: list[int] = []
    credential = main.ai_credential_key(settings())
    main.AI_CIRCUIT_STATES[credential] = {
        "consecutive_failures": 99,
        "open_until": time.time() + 3600,
        "adaptive_limit": 1,
    }

    def fake_post(*_args: object, **_kwargs: object) -> FakeResponse:
        calls.append(len(calls) + 1)
        if len(calls) < 3:
            raise requests.ConnectionError("connection reset")
        return FakeResponse(200, {"choices": [{"message": {"content": "ok"}}]})

    try:
        main.requests.post = fake_post
        main.time.sleep = lambda _seconds: None
        result = main.chat_completion(
            [{"role": "user", "content": "test"}],
            override_settings=settings(),
        )
        assert result == "ok", result
        assert len(calls) == 3, calls
    finally:
        main.requests.post = original_post
        main.time.sleep = original_sleep
        main.AI_CIRCUIT_STATES.clear()


def check_retry_after_does_not_cancel_configured_attempts() -> None:
    original_post = main.requests.post
    original_sleep = main.time.sleep
    calls: list[int] = []

    def fake_post(*_args: object, **_kwargs: object) -> FakeResponse:
        calls.append(len(calls) + 1)
        return FakeResponse(429, text="rate limit", retry_after="600")

    try:
        main.requests.post = fake_post
        main.time.sleep = lambda _seconds: None
        try:
            main.chat_completion(
                [{"role": "user", "content": "test"}],
                override_settings=settings(),
            )
        except main.AIServiceUnavailableError as exc:
            assert "自动尝试 3 次" in str(exc), str(exc)
            assert "立即重试选中" in str(exc), str(exc)
        else:
            raise AssertionError("429 should remain a service error after all attempts")
        assert len(calls) == 3, calls
    finally:
        main.requests.post = original_post
        main.time.sleep = original_sleep


def check_account_concurrency_isolation() -> None:
    main.AI_REQUEST_SEMAPHORES.clear()
    shared_settings = settings(max_concurrency=2)
    token_a = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": "user_a", "is_local_admin": False}
    )
    try:
        semaphore_a = main.ai_request_semaphore("classifier", 2, shared_settings)
        same_account = main.ai_request_semaphore("rewrite", 2, shared_settings)
        assert semaphore_a is same_account
    finally:
        main.CURRENT_ACCESS_CONTEXT.reset(token_a)

    token_b = main.CURRENT_ACCESS_CONTEXT.set(
        {"mode": "portal", "owner_type": main.OWNER_USER, "owner_id": "user_b", "is_local_admin": False}
    )
    try:
        semaphore_b = main.ai_request_semaphore("classifier", 2, shared_settings)
    finally:
        main.CURRENT_ACCESS_CONTEXT.reset(token_b)

    assert semaphore_a is not semaphore_b
    keys = list(main.AI_REQUEST_SEMAPHORES)
    assert any("user_a" in key for key in keys), keys
    assert any("user_b" in key for key in keys), keys


def check_manual_hold_and_expired_legacy_wait() -> None:
    meta: dict = {}
    error = (
        "AI请求在自动尝试 3 次后仍失败；请检查或调整当前账号的AI配置，"
        "然后点击“立即重试选中”再次尝试：connection reset"
    )
    state = main.schedule_task_retry(meta, "classify", error)
    assert state.get("manual_only") is True, state
    assert state.get("next_retry_at") == "", state
    assert meta.get("manual_ai_retry_required") is True, meta
    assert main.task_retry_due(meta) is False
    assert main.task_auto_queue_allowed(meta, {}) is False
    assert main.release_ai_manual_retry_hold(meta) is True
    assert not meta.get("manual_ai_retry_required"), meta

    output_meta: dict = {}
    output_state = main.schedule_task_retry(
        output_meta,
        "rewrite",
        "AI 返回异常，已拦截并等待重试：schema_error",
    )
    assert output_state.get("manual_only") is not True, output_state
    assert output_state.get("next_retry_at"), output_state
    assert output_state.get("immediate") is True, output_state
    assert main.task_retry_due(output_meta) is True, output_meta
    assert main.task_auto_queue_allowed(output_meta, {}) is True, output_meta

    base = settings(max_tokens=1200, temperature=0.45)
    assert main.rewrite_retry_request_settings(base, 1) is None
    second = main.rewrite_retry_request_settings(base, 2) or {}
    third = main.rewrite_retry_request_settings(base, 3) or {}
    assert second.get("max_tokens") == 2400, second
    assert third.get("max_tokens") == 4800, third

    legacy_meta = {
        "classify_error": "AI凭证暂时熔断，约 867 秒后重试",
        "queue_status": "pending",
        "retry_schedule": {
            "classify": {
                "attempt": 6,
                "next_retry_at": "2099-01-01T00:00:00",
                "error": "AI凭证暂时熔断，约 867 秒后重试",
            }
        },
    }
    assert main.repair_ai_manual_retry_meta(legacy_meta) is True
    repaired = main.task_retry_schedule(legacy_meta)["classify"]
    assert repaired.get("manual_only") is True, repaired
    assert repaired.get("attempt") == 0, repaired
    assert repaired.get("next_retry_at") == "", repaired
    assert "熔断等待已清除" in legacy_meta.get("classify_error", ""), legacy_meta


def main_check() -> None:
    check_real_immediate_retries_and_no_circuit_block()
    check_retry_after_does_not_cancel_configured_attempts()
    check_account_concurrency_isolation()
    check_manual_hold_and_expired_legacy_wait()
    print("check_ai_retry_control: ok")


if __name__ == "__main__":
    main_check()
