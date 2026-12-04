from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read-only validation of the current website upload contract. No upload request is sent."
    )
    parser.add_argument("--task-id", action="append", required=True, help="Internal task ID; may be repeated.")
    return parser.parse_args()


def run_check(task_id: str) -> dict[str, Any]:
    task_id = main.safe_book_id(task_id)
    meta = main.read_meta(task_id)
    if not meta:
        return {"task_id": task_id, "ok": False, "error": "task_not_found"}

    def check_in_owner_context() -> dict[str, Any]:
        current_meta = main.read_meta(task_id)
        cfg = main.site_submit_config_for_task(task_id, current_meta)
        source_id = main.source_book_id_from_task_id(
            current_meta.get("source_book_id")
            or current_meta.get("display_book_id")
            or current_meta.get("book_id")
            or task_id
        )
        code, _lines, parsed = main.run_site_submit_helper(
            {
                "settings": cfg,
                "task": {"id": source_id},
                "files": [],
                "upload_items": [],
            },
            "--test-flow",
        )
        parsed = dict(parsed or {})
        checks = dict(parsed.get("checks") or {})
        contract = dict(checks.get("contract") or {})
        organization_control = dict(checks.get("organization_control") or {})
        organization_apply = dict(checks.get("organization_apply") or {})
        errors = {
            key: main.clean_cell(checks.get(key))
            for key in ("config_error", "organization_error", "style_error", "upload_error")
            if main.clean_cell(checks.get(key))
        }
        required_contract = (
            "filter_form",
            "bookid_input",
            "search_button",
            "add_button",
            "upload_form",
            "upload_panel",
            "file_input",
            "submit_button",
        )
        contract_ok = all(bool(contract.get(key)) for key in required_contract)
        organization_ok = bool(
            organization_control.get("ready")
            and main.clean_cell(organization_apply.get("cascade_value"))
            and main.clean_cell(organization_apply.get("hidden_value"))
            and organization_apply.get("ready") is True
            and organization_apply.get("option_exists") is True
        )
        ok = bool(
            code == 0
            and parsed.get("success") is True
            and checks.get("login") is True
            and checks.get("upload_panel") is True
            and checks.get("file_input") is True
            and contract_ok
            and organization_ok
            and not errors
        )
        owner_type, owner_id = main.task_owner_from_meta(current_meta)
        return {
            "task_id": task_id,
            "source_book_id": source_id,
            "owner_key": main.site_submit_owner_key(owner_type, owner_id),
            "target_key": main.site_submit_target_key(cfg),
            "ok": ok,
            "exit_code": code,
            "login": checks.get("login") is True,
            "config_count": int(checks.get("config_count") or 0),
            "organization_count": int(checks.get("organization_count") or 0),
            "style_count": int(checks.get("style_count") or 0),
            "contract": {key: bool(contract.get(key)) for key in required_contract},
            "upload_panel": checks.get("upload_panel") is True,
            "file_input": checks.get("file_input") is True,
            "organization_ready": organization_control.get("ready") is True,
            "organization_catalog_active": bool(
                organization_apply.get("ready") is True
                and organization_apply.get("option_exists") is True
            ),
            "organization_consistent": organization_ok,
            "errors": errors,
        }

    return main.run_in_task_access_context(task_id, check_in_owner_context)


def main_cli() -> int:
    rows = [run_check(value) for value in parse_args().task_id]
    result = {"ok": bool(rows) and all(row.get("ok") is True for row in rows), "accounts": rows}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main_cli())
