from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from process_disk_write_watcher.paths import project_root


@dataclass(frozen=True, slots=True)
class JsonlReadResult:
    records: list[dict[str, Any]]
    corrupt_line_count: int = 0


def read_only_log_paths(root: Path | str | None = None) -> dict[str, Path]:
    base = project_root(root)
    logs = base / "logs"
    return {
        "summary": logs / "summary.jsonl",
        "alerts": logs / "alerts.jsonl",
        "codex_churn": logs / "codex_churn.jsonl",
    }


def read_last_jsonl_records(path: Path, limit: int) -> JsonlReadResult:
    if limit <= 0:
        raise ValueError("limit must be positive")
    if not path.is_file():
        return JsonlReadResult(records=[])

    records: deque[dict[str, Any]] = deque(maxlen=limit)
    corrupt_line_count = 0
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                record = json.loads(stripped)
            except json.JSONDecodeError:
                corrupt_line_count += 1
                continue
            if isinstance(record, dict):
                records.append(record)
            else:
                corrupt_line_count += 1

    return JsonlReadResult(records=list(records), corrupt_line_count=corrupt_line_count)
