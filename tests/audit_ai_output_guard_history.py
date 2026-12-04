"""Read-only production corpus audit for the frozen historical AI samples."""

from collections import Counter
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main


def run_audit() -> None:
    polluted_local: list[tuple[Path, str, str]] = []
    reasons = Counter()
    for folder in sorted(main.AI_DIR.glob("ai*")):
        if not folder.is_dir():
            continue
        version = folder.name
        for path in folder.glob("*.txt"):
            try:
                text = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError):
                continue
            rejected = main.detect_ai_output_pollution(text)
            if not rejected:
                continue
            reason_code, _detail = rejected
            polluted_local.append((path, version, reason_code))
            reasons[reason_code] += 1

    backups = sorted((main.ROOT / "backups").glob("ai_output_guard_*"))
    assert backups, "missing ai_output_guard backup used to freeze historical samples"
    backup = backups[-1]
    compared = 0
    changed = []
    for current_path, version, _reason in polluted_local:
        frozen_path = backup / "ai" / version / current_path.name
        if not frozen_path.exists():
            continue
        compared += 1
        if main.site_submit_file_sha256(frozen_path) != main.site_submit_file_sha256(current_path):
            changed.append(str(current_path.relative_to(main.ROOT)))
    assert compared >= 42, {
        "required_frozen_samples": 42,
        "actual_frozen_samples": compared,
        "all_local_matches": len(polluted_local),
        "reasons": dict(reasons),
    }
    assert not changed, {"historical_frozen_files_changed": changed[:10], "count": len(changed)}
    print(
        "historical AI output audit passed:",
        {
            "required_baseline_caught": 42,
            "frozen_samples_now_caught": compared,
            "reason_counts": dict(sorted(reasons.items())),
            "historical_files_unchanged": True,
        },
    )


if __name__ == "__main__":
    run_audit()
