from __future__ import annotations

import json
import statistics
import sys
import time
import tracemalloc
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


def main_cli() -> int:
    samples: list[float] = []
    counts: list[int] = []
    tracemalloc.start()
    for _index in range(10):
        started = time.perf_counter()
        lines = main.tail_text_lines(main.REALTIME_EVENTS, 120)
        samples.append((time.perf_counter() - started) * 1000)
        counts.append(len(lines))
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    ordered = sorted(samples)
    result = {
        "path": str(main.REALTIME_EVENTS),
        "file_mb": round(main.REALTIME_EVENTS.stat().st_size / (1024 * 1024), 2),
        "lines": counts[-1] if counts else 0,
        "mean_ms": round(statistics.mean(samples), 2),
        "p95_ms": round(ordered[min(len(ordered) - 1, 9)], 2),
        "max_ms": round(max(samples), 2),
        "peak_extra_mb": round(peak / (1024 * 1024), 2),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["lines"] == 120 and result["max_ms"] < 100 and result["peak_extra_mb"] < 10 else 1


if __name__ == "__main__":
    raise SystemExit(main_cli())
