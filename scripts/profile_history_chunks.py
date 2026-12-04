from __future__ import annotations

import json
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


ids = main.all_task_ids()
for offset in range(0, len(ids), 100):
    chunk = ids[offset : offset + 100]
    started = time.monotonic()
    result = main.repair_site_submit_success_history(chunk)
    print(
        json.dumps(
            {
                "offset": offset,
                "count": len(chunk),
                "seconds": round(time.monotonic() - started, 3),
                "added": result.get("added", 0),
                "changed": result.get("changed", 0),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
