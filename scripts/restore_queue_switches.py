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
    parser = argparse.ArgumentParser(description="Restore only automatic-queue switches from a frozen repair backup.")
    parser.add_argument("--backup", required=True)
    return parser.parse_args()


def restore_flags(current_path: Path, backup_path: Path, keys: tuple[str, ...]) -> dict[str, Any]:
    current = main.read_json(current_path, {}) or {}
    backup = main.read_json(backup_path, {}) or {}
    if not isinstance(current, dict) or not isinstance(backup, dict):
        raise RuntimeError(f"配置格式无效：{current_path}")
    current_workflow = dict(current.get("workflow") or {})
    backup_workflow = dict(backup.get("workflow") or {})
    restored: dict[str, Any] = {}
    for key in keys:
        if key not in backup_workflow:
            continue
        current_workflow[key] = backup_workflow[key]
        restored[key] = backup_workflow[key]
    current["workflow"] = current_workflow
    main.write_json(current_path, current)
    return restored


def main_cli() -> int:
    args = parse_args()
    backup = Path(args.backup).resolve()
    if not backup.is_dir():
        raise SystemExit(f"备份目录不存在：{backup}")
    changes = [
        {
            "scope": "global",
            "path": str(main.CONFIG_APP),
            "restored": restore_flags(
                main.CONFIG_APP,
                backup / "app.json",
                ("auto_queue_enabled", "global_auto_queue_enabled"),
            ),
        }
    ]
    backup_users = backup / "users"
    if backup_users.is_dir():
        for user_dir in sorted(path for path in backup_users.iterdir() if path.is_dir()):
            backup_app = user_dir / "app.json"
            current_app = main.CONFIG_USERS_DIR / user_dir.name / "app.json"
            if not backup_app.is_file() or not current_app.is_file():
                continue
            changes.append(
                {
                    "scope": user_dir.name,
                    "path": str(current_app),
                    "restored": restore_flags(current_app, backup_app, ("auto_queue_enabled",)),
                }
            )
    print(json.dumps({"ok": True, "backup": str(backup), "changes": changes}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
