from __future__ import annotations

import copy
import runpy
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


original = copy.deepcopy(main.read_json(main.CONFIG_APP, {}) or {})
try:
    temporary = main.normalize_app_config(original)
    workflow = dict(temporary.get("workflow") or {})
    workflow["global_auto_queue_enabled"] = True
    temporary["workflow"] = workflow
    main.write_json(main.CONFIG_APP, temporary)
    runpy.run_path(str(ROOT / "tests" / "check_core.py"), run_name="__main__")
finally:
    main.write_json(main.CONFIG_APP, original)
