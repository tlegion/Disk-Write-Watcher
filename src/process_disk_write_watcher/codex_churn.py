from __future__ import annotations

import os
import platform
import time
from pathlib import Path

from process_disk_write_watcher.models import CodexFileSample

CODEX_LOG_BASENAMES = ("logs_2.sqlite", "logs_2.sqlite-wal", "logs_2.sqlite-shm")


def default_codex_log_paths(home: Path | None = None, system: str | None = None) -> tuple[Path, ...]:
    actual_system = system or platform.system()
    base_home = home or Path(os.environ.get("USERPROFILE") or Path.home())
    if actual_system == "Windows":
        base = base_home / ".codex"
    else:
        base = base_home / ".codex"
    return tuple(base / name for name in CODEX_LOG_BASENAMES)


class CodexChurnSampler:
    def __init__(self, paths: tuple[Path, ...] | list[Path] | None = None) -> None:
        self._paths = tuple(paths) if paths is not None else default_codex_log_paths()
        self._previous: dict[Path, CodexFileSample] = {}

    def sample(self) -> tuple[CodexFileSample, ...]:
        timestamp = time.time()
        samples: list[CodexFileSample] = []
        for path in self._paths:
            previous = self._previous.get(path)
            if path.exists():
                stat = path.stat()
                size = int(stat.st_size)
                mtime = float(stat.st_mtime)
                previous_size = previous.size_bytes if previous else size
                size_delta = size - previous_size
                previous_growth = previous.observed_growth_total_bytes if previous else 0
                previous_shrink = previous.observed_shrink_total_bytes if previous else 0
                previous_mtime_changes = previous.same_size_mtime_change_count if previous else 0
                same_size_mtime_changed = bool(
                    previous
                    and previous.exists
                    and previous.size_bytes == size
                    and previous.mtime is not None
                    and previous.mtime != mtime
                )
                sample = CodexFileSample(
                    path=path,
                    exists=True,
                    timestamp=timestamp,
                    size_bytes=size,
                    size_delta=size_delta,
                    observed_growth_total_bytes=previous_growth + max(size_delta, 0),
                    observed_shrink_total_bytes=previous_shrink + abs(min(size_delta, 0)),
                    net_change_bytes=(previous.net_change_bytes if previous else 0) + size_delta,
                    mtime=mtime,
                    same_size_mtime_change_count=previous_mtime_changes + int(same_size_mtime_changed),
                )
            else:
                sample = CodexFileSample(
                    path=path,
                    exists=False,
                    timestamp=timestamp,
                    observed_growth_total_bytes=previous.observed_growth_total_bytes if previous else 0,
                    observed_shrink_total_bytes=previous.observed_shrink_total_bytes if previous else 0,
                    net_change_bytes=previous.net_change_bytes if previous else 0,
                    same_size_mtime_change_count=previous.same_size_mtime_change_count if previous else 0,
                )
            samples.append(sample)
            self._previous[path] = sample
        return tuple(samples)
