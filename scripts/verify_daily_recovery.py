from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


def file_sha256(path: Path) -> str:
    if not path.is_file() or path.stat().st_size == 0:
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify a persisted daily recovery inventory before dispatch.")
    parser.add_argument("--date", required=True)
    parser.add_argument("--backup", default="", help="Optional repair backup directory containing state/.")
    parser.add_argument(
        "--freeze-cutoff",
        default="",
        help="Only receipts recorded at or before this ISO timestamp must match the pre-repair backup.",
    )
    parser.add_argument(
        "--baseline-inventory",
        default="",
        help="Optional pre-recovery inventory whose confirmed file hashes must remain unchanged.",
    )
    return parser.parse_args()


def parse_datetime(value: Any) -> dt.datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return dt.datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def verify(
    inventory: dict[str, Any],
    backup_root: Path | None,
    freeze_cutoff: dt.datetime | None = None,
    baseline_inventory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    guard_keys: set[tuple[str, str, str, str]] = set()
    confirmed = 0
    unknown = 0
    backup_checked = 0
    current_versions: dict[tuple[str, str], dict[str, Any]] = {}
    for task in inventory.get("tasks") or []:
        if not isinstance(task, dict):
            continue
        book_id = str(task.get("id") or "")
        source_id = str(task.get("source_book_id") or "")
        meta = main.read_meta(book_id)
        cfg = main.site_submit_config_for_task(book_id, meta)
        owner_key = str(task.get("owner_key") or "")
        for version_row in task.get("versions") or []:
            if not isinstance(version_row, dict):
                continue
            version = str(version_row.get("version") or "")
            state = str(version_row.get("state") or "")
            target_key = str(version_row.get("target_key") or "")
            guard_key = (owner_key, target_key, source_id, version)
            if guard_key in guard_keys:
                errors.append(f"duplicate recovery key: {guard_key}")
            guard_keys.add(guard_key)
            path = Path(str(version_row.get("file") or ""))
            frozen_hash = str(version_row.get("file_sha256") or "")
            current_versions[(book_id, version)] = version_row
            if file_sha256(path) != frozen_hash:
                errors.append(f"file changed after inventory: {book_id}/{version}")
            if state == "confirmed":
                confirmed += 1
                receipts = main.site_submit_history_records(book_id, version, cfg=cfg, meta=meta)
                if not receipts:
                    errors.append(f"confirmed version missing persistent receipt: {book_id}/{version}")
                frozen_receipt = not freeze_cutoff or any(
                    (parse_datetime(item.get("recorded_at") or item.get("confirmed_at")) or dt.datetime.min)
                    <= freeze_cutoff
                    for item in receipts
                )
                if backup_root is not None and frozen_receipt:
                    try:
                        relative = path.resolve().relative_to(main.DATA_DIR.resolve())
                    except (OSError, ValueError):
                        warnings.append(f"cannot map backup path: {book_id}/{version}")
                    else:
                        backup_path = backup_root / "state" / relative
                        if backup_path.is_file() or path.is_file():
                            backup_checked += 1
                            if file_sha256(backup_path) != frozen_hash:
                                errors.append(f"confirmed file differs from frozen backup: {book_id}/{version}")
            elif state == "unknown":
                unknown += 1
                if not main.site_submit_history_has_unknown(book_id, version, cfg=cfg, meta=meta):
                    errors.append(f"unknown version missing persistent hold: {book_id}/{version}")
    baseline_checked = 0
    for task in (baseline_inventory or {}).get("tasks") or []:
        if not isinstance(task, dict):
            continue
        book_id = str(task.get("id") or "")
        for version_row in task.get("versions") or []:
            if not isinstance(version_row, dict) or str(version_row.get("state") or "") != "confirmed":
                continue
            version = str(version_row.get("version") or "")
            baseline_hash = str(version_row.get("file_sha256") or "")
            current_row = current_versions.get((book_id, version))
            baseline_checked += 1
            if not current_row or str(current_row.get("state") or "") != "confirmed":
                errors.append(f"baseline confirmation missing: {book_id}/{version}")
                continue
            if str(current_row.get("file_sha256") or "") != baseline_hash:
                errors.append(f"baseline confirmed hash changed: {book_id}/{version}")
            if backup_root is not None:
                baseline_path = Path(str(version_row.get("file") or ""))
                try:
                    relative = baseline_path.resolve().relative_to(main.DATA_DIR.resolve())
                except (OSError, ValueError):
                    warnings.append(f"cannot map baseline backup path: {book_id}/{version}")
                else:
                    if file_sha256(backup_root / "state" / relative) != baseline_hash:
                        errors.append(f"baseline file differs from frozen backup: {book_id}/{version}")
    expected_counts = inventory.get("counts") if isinstance(inventory.get("counts"), dict) else {}
    if confirmed != int(expected_counts.get("confirmed") or 0):
        errors.append("confirmed count does not match inventory summary")
    if unknown != int(expected_counts.get("unknown") or 0):
        errors.append("unknown count does not match inventory summary")
    return {
        "ok": not errors,
        "target_date": inventory.get("target_date"),
        "task_count": inventory.get("task_count"),
        "version_count": inventory.get("version_count"),
        "confirmed": confirmed,
        "unknown": unknown,
        "guard_keys": len(guard_keys),
        "backup_hashes_checked": backup_checked,
        "baseline_confirmed_checked": baseline_checked,
        "errors": errors,
        "warnings": warnings,
    }


def main_cli() -> int:
    args = parse_args()
    inventory_path = main.SITE_SUBMIT_RECOVERY_DIR / args.date / "latest.json"
    inventory = main.read_json(inventory_path, {}) or {}
    backup_root = Path(args.backup).resolve() if args.backup else None
    baseline_inventory = main.read_json(Path(args.baseline_inventory).resolve(), {}) if args.baseline_inventory else None
    result = verify(inventory, backup_root, parse_datetime(args.freeze_cutoff), baseline_inventory)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main_cli())
