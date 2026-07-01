from __future__ import annotations

import time
from pathlib import Path

from process_disk_write_watcher.codex_churn import CodexChurnSampler, default_codex_log_paths
from process_disk_write_watcher.paths import ensure_runtime_dirs


def test_project_local_path_creation_and_gitignored_runtime_dirs(tmp_path) -> None:
    paths = ensure_runtime_dirs(tmp_path)

    assert sorted(paths) == ["exports", "logs", "state"]
    assert all(path.exists() and path.is_dir() for path in paths.values())

    gitignore = Path(__file__).resolve().parents[1] / ".gitignore"
    ignored = gitignore.read_text(encoding="utf-8")
    assert "state/" in ignored
    assert "logs/" in ignored
    assert "exports/" in ignored


def test_default_codex_paths_for_macos_and_windows(tmp_path) -> None:
    mac_paths = default_codex_log_paths(home=tmp_path, system="Darwin")
    win_paths = default_codex_log_paths(home=tmp_path, system="Windows")

    assert mac_paths[0] == tmp_path / ".codex" / "logs_2.sqlite"
    assert win_paths[1] == tmp_path / ".codex" / "logs_2.sqlite-wal"
    assert len(mac_paths) == 3
    assert len(win_paths) == 3


def test_codex_file_churn_logic_uses_sizes_only(tmp_path) -> None:
    log_path = tmp_path / "logs_2.sqlite"
    log_path.write_bytes(b"abc")
    sampler = CodexChurnSampler([log_path])

    first = sampler.sample()[0]
    log_path.write_bytes(b"abcdef")
    second = sampler.sample()[0]
    log_path.write_bytes(b"ab")
    third = sampler.sample()[0]

    assert first.size_delta == 0
    assert second.size_delta == 3
    assert second.observed_positive_growth is True
    assert third.size_delta == -4
    assert third.observed_shrink_or_truncate is True


def test_codex_same_size_mtime_change_detection(tmp_path) -> None:
    log_path = tmp_path / "logs_2.sqlite"
    log_path.write_bytes(b"abc")
    sampler = CodexChurnSampler([log_path])
    sampler.sample()

    new_mtime = time.time() + 10
    log_path.touch()
    import os

    os.utime(log_path, (new_mtime, new_mtime))
    second = sampler.sample()[0]

    assert second.size_delta == 0
    assert second.same_size_mtime_changed is True
