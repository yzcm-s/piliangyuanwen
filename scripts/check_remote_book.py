from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read-only remote lookup for a task before controlled recovery. No upload request is sent."
    )
    parser.add_argument("--task-id", action="append", required=True)
    return parser.parse_args()


def build_items(task_id: str, meta: dict[str, Any], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    source_id = main.source_book_id_from_task_id(
        meta.get("source_book_id") or meta.get("display_book_id") or meta.get("book_id") or task_id
    )
    platform_id = main.web_platform_id(meta)
    gender_name, gender_value = main.web_gender_pair(meta.get("gender"))
    style_value = main.web_style_value(main.clean_cell(meta.get("style")), cfg)
    versions = main.task_submission_target_versions(task_id, meta, cfg=cfg)
    items = []
    for version in versions:
        path = main.submit_version_path(task_id, version)
        canonical_hash = main.site_submit_canonical_text_sha256(path)
        probe_only = not bool(canonical_hash)
        if probe_only:
            canonical_hash = hashlib.sha256(
                f"remote-existence-probe:{source_id}:{version}".encode("utf-8")
            ).hexdigest()
        profile = main.apply_task_overrides_to_profile(
            main.select_site_profile(cfg, meta, version, style_value, gender_value, platform_id),
            meta,
            cfg,
        )
        items.append(
            {
                "book_id": task_id,
                "source_book_id": source_id,
                "version": version,
                "file": str(path),
                "upload_path": str(path),
                "remote_name": source_id + path.suffix.lower(),
                "canonical_sha256": canonical_hash,
                "existence_probe_only": probe_only,
                "platform_id": platform_id,
                "platform_name": main.clean_cell(meta.get("platform_name")),
                "organization": main.site_profile_organization(profile),
                "gender": gender_name,
                "gender_value": gender_value,
                "style": main.clean_cell(meta.get("style")),
                "style_value": style_value,
            }
        )
    return items


def check_task(task_id: str) -> dict[str, Any]:
    task_id = main.safe_book_id(task_id)
    meta = main.read_meta(task_id)
    if not meta:
        return {"task_id": task_id, "ok": False, "error": "task_not_found"}

    def in_owner_context() -> dict[str, Any]:
        current_meta = main.read_meta(task_id)
        cfg = main.site_submit_config_for_task(task_id, current_meta)
        items = build_items(task_id, current_meta, cfg)
        code, _lines, parsed = main.run_site_submit_helper(
            {"settings": cfg, "task": {}, "files": [], "upload_items": items},
            "--reconcile",
        )
        by_identity = {
            (main.clean_cell(row.get("book_id")), main.normalize_submit_version(row.get("version"))): dict(row)
            for row in main.normalize_items((parsed or {}).get("item_results"))
            if isinstance(row, dict)
        }
        rows = []
        for item in items:
            probe = by_identity.get((task_id, main.normalize_submit_version(item.get("version")))) or {}
            rows.append(
                {
                    "version": item.get("version"),
                    "local_content_available": not item.get("existence_probe_only"),
                    "status": main.clean_cell(probe.get("status")) or "missing",
                    "confirmed": probe.get("confirmed") is True,
                    "reason": main.clean_cell(probe.get("reason")),
                    "error": main.clean_cell(probe.get("error")),
                    "matching_remote_ids": probe.get("remote_ids") or [],
                    "checked_remote_ids": probe.get("checked_remote_ids") or [],
                    "remote_contracts": probe.get("remote_contracts") or [],
                }
            )
        owner_type, owner_id = main.task_owner_from_meta(current_meta)
        return {
            "task_id": task_id,
            "source_book_id": main.source_book_id_from_task_id(current_meta.get("source_book_id") or task_id),
            "owner_key": main.site_submit_owner_key(owner_type, owner_id),
            "target_key": main.site_submit_target_key(cfg),
            "ok": code == 0 and len(rows) == len(items),
            "exit_code": code,
            "rows": rows,
        }

    return main.run_in_task_access_context(task_id, in_owner_context)


def main_cli() -> int:
    rows = [check_task(value) for value in parse_args().task_id]
    result = {"read_only": True, "ok": all(row.get("ok") is True for row in rows), "tasks": rows}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main_cli())
