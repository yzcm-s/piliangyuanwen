import json
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


POLICY_REJECTION = (
    "The prompt could not be submitted.\n"
    "The prompt contains sensitive words that violate Google's Generative AI Prohibited Use policy.\n"
    "Try rephrasing the prompt. If you think this was an error, Send feedback."
)


def expect_rejected(callback, reason: str = "") -> main.AIOutputRejectedError:
    try:
        callback()
    except main.AIOutputRejectedError as exc:
        if reason:
            assert exc.reason_code == reason, (exc.reason_code, exc)
        return exc
    raise AssertionError("expected AIOutputRejectedError")


def cleanup_task(book_id: str) -> None:
    meta = main.read_meta(book_id)
    paths = [
        (main.meta_path(book_id), main.META_DIR),
        (main.original_path(book_id), main.ORIGINAL_DIR),
        (main.original_raw_path(book_id), main.ORIGINAL_RAW_DIR),
        (main.log_path(book_id), main.LOG_DIR),
        (main.sensitive_hits_path(book_id), main.SENSITIVE_HITS_DIR),
        (main.sensitive_fixed_path(book_id), main.SENSITIVE_FIXED_DIR),
        (main.web_submit_result_path(book_id, meta), main.SITE_SUBMIT_RESULT_DIR),
        (main.web_submit_log_path(book_id, meta), main.SITE_SUBMIT_LOG_DIR),
    ]
    for index in range(1, 5):
        paths.append((main.ai_path(book_id, index), main.AI_DIR))
    for path, base in paths:
        main.safe_unlink(path, base)


def write_generation_task(book_id: str, count: int = 1) -> None:
    cleanup_task(book_id)
    main.write_json(
        main.meta_path(book_id),
        {
            "book_id": book_id,
            "book_name": "AI输出安全门测试",
            "platform_id": "2",
            "platform_name": "番茄付费",
            "style": "现代女主",
            "gender": "女频",
            "status": "original_done",
            "classify_status": "classified",
            "original_status": "done",
            "original_chars": 5000,
            "ai_status": "waiting_generate",
            "ai_count": count,
        },
    )
    main.write_text_atomic(
        main.original_path(book_id),
        "第一行原文。\n第二行原文。\n第三行原文。\n" + ("后续原文内容。\n" * 500),
    )


def check_strict_contract() -> None:
    book_id = "9999999999999901001"
    valid = json.dumps(
        {"id": book_id, "changed_lines": [{"line_no": 1, "text": "合法改写正文，CEO George 使用 iPhone。"}]},
        ensure_ascii=False,
    )
    changed, mode = main.extract_ai_changed_text(
        valid,
        expected_id=book_id,
        process_line_count=3,
        response_mode="changed_lines_json",
        allowed_source_text="George 是 CEO。",
    )
    assert mode == "changed_lines_json"
    assert "George" in changed and "iPhone" in changed

    fenced = f"```json\n{valid}\n```"
    assert main.extract_ai_changed_text(
        fenced,
        expected_id=book_id,
        process_line_count=3,
        response_mode="changed_lines_json",
    )[0].startswith("合法改写正文")

    expected_changed = json.loads(valid)["changed_lines"][0]["text"]
    changed, parsed_mode, normalization = main.extract_ai_changed_text(
        fenced,
        expected_id=book_id,
        process_line_count=3,
        response_mode="changed_lines_json",
        include_normalization=True,
    )
    assert changed == expected_changed
    assert parsed_mode == "changed_lines_json"
    assert normalization["kind"] == "unwrapped_code_fence_json"
    assert normalization["raw_sha256"] != normalization["normalized_sha256"]

    double_encoded = json.dumps(valid, ensure_ascii=False)
    changed, parsed_mode, normalization = main.extract_ai_changed_text(
        double_encoded,
        expected_id=book_id,
        process_line_count=3,
        response_mode="changed_lines_json",
        include_normalization=True,
    )
    assert changed == expected_changed
    assert parsed_mode == "changed_lines_json"
    assert normalization["kind"] == "decoded_json_string"

    changed, parsed_mode, normalization = main.extract_ai_changed_text(
        valid,
        expected_id=book_id,
        process_line_count=3,
        response_mode="plain_text",
        include_normalization=True,
    )
    assert changed == expected_changed
    assert parsed_mode == "changed_lines_json"
    assert normalization["kind"].startswith("mode_mismatch_json+")

    duplicate_tail = valid + "\n" + expected_changed
    changed, parsed_mode, normalization = main.extract_ai_changed_text(
        duplicate_tail,
        expected_id=book_id,
        process_line_count=3,
        response_mode="changed_lines_json",
        include_normalization=True,
    )
    assert changed == expected_changed
    assert parsed_mode == "changed_lines_json"
    assert normalization["kind"].endswith("deduplicated_trailing_copy")

    quoted_plain = json.dumps("第一行正文\n第二行正文", ensure_ascii=False)
    changed, parsed_mode, normalization = main.extract_ai_changed_text(
        quoted_plain,
        expected_id=book_id,
        process_line_count=3,
        response_mode="plain_text",
        include_normalization=True,
    )
    assert changed == "第一行正文\n第二行正文"
    assert parsed_mode == "plain_text"
    assert normalization["kind"] == "decoded_json_string_plain_text"

    python_literal = repr(
        {"id": book_id, "changed_lines": [{"line_no": 1, "text": "字典外壳会被拆掉。\n这里只保留完整文案。"}]}
    )
    changed, parsed_mode, normalization = main.extract_ai_changed_text(
        python_literal,
        expected_id=book_id,
        process_line_count=3,
        response_mode="changed_lines_json",
        include_normalization=True,
    )
    assert changed == "字典外壳会被拆掉。\n这里只保留完整文案。"
    assert parsed_mode == "changed_lines_json"
    assert normalization["kind"] == "python_literal_json"

    missing_outer_closers = (
        '{"id":"' + book_id
        + '","changed_lines":[{"line_no":1,"text":"外层括号虽然缺失，正文字符串是完整的。\\n软件应直接提取文案。"}'
    )
    changed, parsed_mode, normalization = main.extract_ai_changed_text(
        missing_outer_closers,
        expected_id=book_id,
        process_line_count=3,
        response_mode="changed_lines_json",
        include_normalization=True,
    )
    assert changed == "外层括号虽然缺失，正文字符串是完整的。\n软件应直接提取文案。"
    assert parsed_mode == "changed_lines_json"
    assert normalization["kind"].startswith("recovered_malformed_json")

    literal_newlines_and_quotes = (
        '{"id":"' + book_id
        + '","changed_lines":[{"line_no":1,"text":"第一行正文。\n他说："别怕，我会处理。"\n第三行正文。"}'
    )
    changed, parsed_mode, normalization = main.extract_ai_changed_text(
        literal_newlines_and_quotes,
        expected_id=book_id,
        process_line_count=3,
        response_mode="changed_lines_json",
        include_normalization=True,
    )
    assert '他说："别怕，我会处理。"' in changed
    assert parsed_mode == "changed_lines_json"
    assert "normalized_string" in normalization["kind"]

    plain_prose = "第一句就是正常文案。\n第二句继续叙述故事，系统不应为了缺少 JSON 外壳而浪费一次请求。"
    changed, parsed_mode, normalization = main.extract_ai_changed_text(
        plain_prose,
        expected_id=book_id,
        process_line_count=3,
        response_mode="changed_lines_json",
        target_source_text="原文第一段内容足够长，用于验证完整文案。" * 4,
        include_normalization=True,
    )
    assert changed == plain_prose
    assert parsed_mode == "plain_text"
    assert normalization["kind"] == "mode_mismatch_plain_text"

    malformed = (
        '{"id":"' + book_id
        + '","changed_lines":[{"line_no":1,"text":"正文已经返回\\n但 JSON 没有闭合'
    )
    expect_rejected(
        lambda: main.extract_ai_changed_text(
            malformed,
            expected_id=book_id,
            process_line_count=3,
            response_mode="changed_lines_json",
        ),
        "invalid_json",
    )
    expect_rejected(
        lambda: main.extract_ai_changed_text(
            valid + "\n与解析结果不同的附加正文",
            expected_id=book_id,
            process_line_count=3,
            response_mode="changed_lines_json",
        ),
        "mixed_output",
    )

    expect_rejected(
        lambda: main.extract_ai_changed_text(
            valid + "\n这段是不应夹带的正文",
            expected_id=book_id,
            process_line_count=3,
            response_mode="changed_lines_json",
        ),
        "mixed_output",
    )
    expect_rejected(
        lambda: main.extract_ai_changed_text(
            '"id":"x",\n"changed_lines":[{"line_no":1,"text":"残片"}]',
            expected_id=book_id,
            process_line_count=3,
            response_mode="changed_lines_json",
        ),
        "invalid_json",
    )
    for payload, reason in (
        ({"id": "wrong", "changed_lines": [{"line_no": 1, "text": "正文"}]}, "id_mismatch"),
        ({"id": book_id, "changed_lines": []}, "schema_error"),
        ({"id": book_id, "changed_lines": [{"line_no": 4, "text": "正文"}]}, "line_number_error"),
        (
            {
                "id": book_id,
                "changed_lines": [
                    {"line_no": 1, "text": "正文一"},
                    {"line_no": 1, "text": "正文二"},
                ],
            },
            "line_number_error",
        ),
    ):
        text = json.dumps(payload, ensure_ascii=False)
        expect_rejected(
            lambda text=text: main.extract_ai_changed_text(
                text,
                expected_id=book_id,
                process_line_count=3,
                response_mode="changed_lines_json",
            ),
            reason,
        )

    expect_rejected(lambda: main.ensure_ai_output_safe(POLICY_REJECTION), "provider_policy_rejection")
    expect_rejected(
        lambda: main.ensure_ai_output_safe("这是中文开头。\n" + POLICY_REJECTION + "\n后面还有正文。"),
        "provider_policy_rejection",
    )
    main.ensure_ai_output_safe("George 是 CEO，使用 iPhone 与 GPT 缩写交流。")
    expect_rejected(
        lambda: main.validate_ai_prose_text('{"id":"x","changed_lines":[{"line_no":1,"text":"污染"}]}'),
        "json_artifact",
    )


def check_sensitive_guard() -> None:
    expect_rejected(lambda: main.extract_sensitive_fixed_text(POLICY_REJECTION), "provider_policy_rejection")
    expect_rejected(lambda: main.extract_sensitive_fixed_text('{"fixed_text":"截断"'), "invalid_json")
    assert main.extract_sensitive_fixed_text('{"fixed_text":"合规短句。"}') == "合规短句。"
    assert main.extract_sensitive_fixed_text("George 与 CEO 正常交谈。") == "George 与 CEO 正常交谈。"


def check_classifier_guard() -> None:
    original_chat = main.chat_completion
    book_id = "9999999999999901010"
    fixed_style = main.styles()[0]
    responses = iter(
        [
            POLICY_REJECTION,
            json.dumps(
                {
                    "results": [
                        {
                            "book_id": book_id,
                            "style": fixed_style,
                            "gender": "女频",
                            "confidence": "0.95",
                            "reason": "测试",
                        }
                    ]
                },
                ensure_ascii=False,
            ),
        ]
    )
    calls = []

    def fake_chat(messages, purpose="classifier", temperature=None, override_settings=None):
        calls.append(messages)
        return next(responses)

    try:
        main.chat_completion = fake_chat
        row, error = main.classify_single_row(
            {"book_id": book_id, "book_name": "分类拦截测试", "style": "", "gender": ""},
            [fixed_style],
            main.app_config(),
            "fake-model",
        )
        assert not error, error
        assert row["classify_status"] == "classified"
        assert row["style"] == fixed_style
        assert len(calls) == 2
    finally:
        main.chat_completion = original_chat


def check_generation_retry_and_atomic_write() -> None:
    success_id = "9999999999999901002"
    repeated_id = "9999999999999901003"
    preserve_id = "9999999999999901004"
    original_chat = main.chat_completion
    original_ready = main.ai_ready
    try:
        main.ai_ready = lambda cfg=None, purpose="rewrite": True

        write_generation_task(success_id)
        responses = iter(
            [
                (
                    '{"id":"' + success_id
                    + '","changed_lines":[{"line_no":1,"text":"正文已经返回\\n但 JSON 没有闭合'
                ),
                json.dumps(
                    {
                        "id": success_id,
                        "changed_lines": [
                            {
                                "line_no": 1,
                                "text": "第二次返回的合法正文。人物、事件和前后衔接都完整保留。\n这段长度足以确认不是错误提示或半截响应。",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
            ]
        )
        calls = []

        def refusal_then_success(messages, purpose="rewrite", temperature=None, override_settings=None):
            calls.append(messages)
            return next(responses)

        main.chat_completion = refusal_then_success
        result = main.generate_ai_for_task(success_id, 1, missing_only=True)
        assert result["ai_status"] == "done", result
        assert main.ai_path(success_id, 1).exists(), result
        saved = main.ai_path(success_id, 1).read_text(encoding="utf-8")
        assert len(calls) == 2
        assert "第二次返回的合法正文" in saved
        assert "prompt could not be submitted" not in saved.lower()
        assert '"changed_lines"' not in saved
        assert "\\n" not in saved
        validation = result["ai_output_validation"]["ai1"]
        assert validation["status"] == "valid"
        assert validation["validator_version"] == main.AI_OUTPUT_VALIDATOR_VERSION
        assert validation["normalization"]["kind"] == "strict_json"
        assert validation["normalization"]["raw_sha256"]
        assert validation["normalization"]["normalized_sha256"]

        write_generation_task(repeated_id)
        repeated_calls = []

        def repeated_refusal(messages, purpose="rewrite", temperature=None, override_settings=None):
            repeated_calls.append(messages)
            return POLICY_REJECTION

        main.chat_completion = repeated_refusal
        result = main.generate_ai_for_task(repeated_id, 1, missing_only=True)
        assert len(repeated_calls) == 3, len(repeated_calls)
        assert result["ai_status"] == "waiting_ai_service", result
        assert not main.ai_path(repeated_id, 1).exists()
        assert result["ai_output_retry"]["ai1"]["reason_code"] == "provider_policy_rejection"
        assert result["ai_output_retry"]["ai1"]["next_retry_at"]

        write_generation_task(preserve_id)
        old_text = "这是已经通过校验的旧版本。\n" + ("有效正文。\n" * 300)
        main.write_text_atomic(main.ai_path(preserve_id, 1), old_text)
        meta = main.read_meta(preserve_id)
        valid, record = main.validate_ai_file_content(preserve_id, "ai1", main.ai_path(preserve_id, 1), meta=meta)
        assert valid
        meta["ai_output_validation"] = {"ai1": record}
        main.write_meta(preserve_id, meta)
        main.chat_completion = repeated_refusal
        preserved = main.generate_ai_for_task(preserve_id, 1, missing_only=False)
        assert preserved["ai_status"] == "done", preserved
        assert main.ai_path(preserve_id, 1).read_text(encoding="utf-8") == old_text
    finally:
        main.chat_completion = original_chat
        main.ai_ready = original_ready
        for book_id in (success_id, repeated_id, preserve_id):
            cleanup_task(book_id)


def check_submit_preflight_guard() -> None:
    book_id = "9999999999999901005"
    try:
        write_generation_task(book_id)
        polluted = (POLICY_REJECTION + "\n正文。\n") * 80
        main.write_text_atomic(main.ai_path(book_id, 1), polluted)
        cfg = main.normalize_web_submit_config(
            {
                "enabled": True,
                "skip_submitted": True,
                "min_file_size": 1,
                "submit_versions": ["ai1"],
            }
        )
        plan = main.build_site_submit_plan(
            [book_id],
            ["ai1"],
            cfg,
            force=True,
            mark_failures=True,
            split_groups=False,
        )
        assert not plan["groups"], plan
        blocked = next(item for item in plan["skipped"] if item.get("version") == "ai1")
        assert blocked["status"] == "waiting_generate", blocked
        assert blocked["reason"] == "ai_output_rejected", blocked
        meta = main.read_meta(book_id)
        assert meta["ai_output_validation"]["ai1"]["status"] == "rejected"
        assert meta["ai_status"] == "waiting_ai_service"
        assert not main.site_submit_history_has_unknown(book_id, "ai1", meta=meta)
    finally:
        cleanup_task(book_id)


def check_future_detail_guard_and_template_modes() -> None:
    book_id = "9999999999999901006"
    try:
        write_generation_task(book_id)
        meta = main.read_meta(book_id)
        meta["created_at"] = "2099-01-01T00:00:00"
        main.write_meta(book_id, meta)
        polluted = '{"id":"' + book_id + '","changed_lines":[{"line_no":1,"text":"污染正文"}]}'
        path = main.ai_path(book_id, 1)
        main.write_text_atomic(path, polluted)
        assert main.task_detail_ai_text(book_id, "ai1", path, meta) == "AI返回异常，等待重试"

        clean = "这是经过新版校验的正文。\n" + ("后续正文。\n" * 300)
        main.write_text_atomic(path, clean)
        valid, record = main.validate_ai_file_content(book_id, "ai1", path, meta=meta)
        assert valid, record
        meta["ai_output_validation"] = {"ai1": record}
        main.write_meta(book_id, meta)
        assert main.task_detail_ai_text(book_id, "ai1", path, meta) == clean

        historical = dict(meta)
        historical["created_at"] = "2026-10-04T00:00:00"
        historical.pop("ai_output_validation", None)
        main.write_text_atomic(path, polluted)
        assert main.task_detail_ai_text(book_id, "ai1", path, historical) == "AI返回异常，等待重试"
        historical_timestamp = main.dt.datetime.fromisoformat("2026-10-04T00:00:00").timestamp()
        os.utime(path, (historical_timestamp, historical_timestamp))
        assert main.task_detail_ai_text(book_id, "ai1", path, historical) == polluted

        validated = main.validate_rewrite_templates_config(
            {"profiles": [{"id": "plain", "name": "显式纯文本", "response_mode": "plain_text"}]}
        )
        assert validated["profiles"][0]["response_mode"] == "plain_text"
        try:
            main.validate_rewrite_templates_config(
                {"profiles": [{"id": "missing", "name": "缺少模式"}]}
            )
        except ValueError:
            pass
        else:
            raise AssertionError("missing response_mode must be rejected")
    finally:
        cleanup_task(book_id)


def main_check() -> None:
    check_strict_contract()
    check_sensitive_guard()
    check_classifier_guard()
    check_generation_retry_and_atomic_write()
    check_submit_preflight_guard()
    check_future_detail_guard_and_template_modes()
    print("ai output guard checks passed")


if __name__ == "__main__":
    main_check()
