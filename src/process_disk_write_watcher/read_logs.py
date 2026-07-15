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


def _decode_jsonl_record(raw_line: bytes) -> dict[str, Any] | None:
    try:
        decoded = raw_line.decode("utf-8").strip()
        if not decoded:
            return None
        record = json.loads(decoded)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return record if isinstance(record, dict) else None


def _read_jsonl_tail(path: Path, limit: int) -> JsonlReadResult:
    records: list[dict[str, Any]] = []
    corrupt_line_count = 0
    chunk_size = 64 * 1024
    with path.open("rb") as handle:
        handle.seek(0, 2)
        position = handle.tell()
        pending = b""
        while position > 0 and len(records) < limit:
            read_size = min(chunk_size, position)
            position -= read_size
            handle.seek(position)
            parts = (handle.read(read_size) + pending).split(b"\n")
            pending = parts[0]
            for raw_line in reversed(parts[1:]):
                if not raw_line.strip():
                    continue
                record = _decode_jsonl_record(raw_line)
                if record is None:
                    corrupt_line_count += 1
                else:
                    records.append(record)
                    if len(records) >= limit:
                        break
        if position == 0 and len(records) < limit and pending.strip():
            record = _decode_jsonl_record(pending)
            if record is None:
                corrupt_line_count += 1
            else:
                records.append(record)
    records.reverse()
    return JsonlReadResult(records=records, corrupt_line_count=corrupt_line_count)


def read_last_jsonl_records(path: Path, limit: int, *, scan_all: bool = True) -> JsonlReadResult:
    if limit <= 0:
        raise ValueError("limit must be positive")
    if not path.is_file():
        return JsonlReadResult(records=[])
    if not scan_all:
        return _read_jsonl_tail(path, limit)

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
