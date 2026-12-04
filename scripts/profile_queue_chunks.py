from __future__ import annotations

import json
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


ids = main.all_task_ids()
changed = 0
for offset in range(0, len(ids), 100):
    chunk = ids[offset : offset + 100]
    started = time.monotonic()
    result = main.migrate_queue_status_consistency(chunk)
    changed += int(result.get("changed") or 0)
    print(
        json.dumps(
            {
                "offset": offset,
                "count": len(chunk),
                "seconds": round(time.monotonic() - started, 3),
                "changed": result.get("changed", 0),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
main.write_json(
    main.QUEUE_STATUS_MIGRATION_STATE,
    {
        "version": main.QUEUE_STATUS_MIGRATION_VERSION,
        "checked": len(ids),
        "changed": changed,
        "completed_at": main.now_iso(),
        "completed_by": "chunked_migration",
    },
)
print(json.dumps({"complete": True, "checked": len(ids), "changed": changed}, ensure_ascii=False), flush=True)
