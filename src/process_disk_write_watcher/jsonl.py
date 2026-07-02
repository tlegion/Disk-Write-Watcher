from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from process_disk_write_watcher.paths import ensure_runtime_dirs


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True, ensure_ascii=False))
        handle.write("\n")
        handle.flush()


def log_paths(root: Path | str | None = None) -> dict[str, Path]:
    paths = ensure_runtime_dirs(root)
    return {
        "summary": paths["logs"] / "summary.jsonl",
        "alerts": paths["logs"] / "alerts.jsonl",
        "codex_churn": paths["logs"] / "codex_churn.jsonl",
    }
