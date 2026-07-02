from __future__ import annotations

import os
import json
import time
from pathlib import Path

from process_disk_write_watcher.cli import _codex_churn_once
from process_disk_write_watcher.codex_churn import CodexChurnSampler, default_codex_log_paths
from process_disk_write_watcher.paths import ensure_runtime_dirs, project_root


def test_project_local_path_creation_and_gitignored_runtime_dirs(tmp_path) -> None:
    paths = ensure_runtime_dirs(tmp_path)

    assert sorted(paths) == ["exports", "logs", "state"]
    assert all(path.exists() and path.is_dir() for path in paths.values())

    gitignore = Path(__file__).resolve().parents[1] / ".gitignore"
    ignored = gitignore.read_text(encoding="utf-8")
    assert "state/" in ignored
    assert "logs/" in ignored
    assert "exports/" in ignored


def test_project_root_resolves_from_package_location() -> None:
    root = project_root()

    assert (root / "pyproject.toml").is_file()
    assert root.name == "Disk-Write-Watcher"


def test_project_root_honors_explicit_root(tmp_path) -> None:
    explicit = tmp_path / "chosen"

    assert project_root(explicit) == explicit.resolve()


def test_runtime_dirs_use_project_root_not_arbitrary_cwd(tmp_path, monkeypatch) -> None:
    arbitrary_cwd = tmp_path / "elsewhere"
    arbitrary_cwd.mkdir()
    monkeypatch.chdir(arbitrary_cwd)

    paths = ensure_runtime_dirs()

    repo_root = project_root()
    assert all(path.parent == repo_root for path in paths.values())
    assert not (arbitrary_cwd / "state").exists()


def test_default_codex_paths_for_macos_and_windows(tmp_path) -> None:
    mac_paths = default_codex_log_paths(home=tmp_path, system="Darwin")
    win_paths = default_codex_log_paths(home=tmp_path, system="Windows")

    assert mac_paths[0] == tmp_path / ".codex" / "logs_2.sqlite"
    assert win_paths[1] == tmp_path / ".codex" / "logs_2.sqlite-wal"
    assert len(mac_paths) == 3
    assert len(win_paths) == 3


def test_codex_file_churn_tracks_cumulative_growth_and_shrink(tmp_path) -> None:
    log_path = tmp_path / "logs_2.sqlite"
    log_path.write_bytes(b"abc")
    sampler = CodexChurnSampler([log_path])

    first = sampler.sample()[0]
    log_path.write_bytes(b"abcdef")
    second = sampler.sample()[0]
    log_path.write_bytes(b"ab")
    third = sampler.sample()[0]

    assert first.size_delta == 0
    assert first.observed_growth_total_bytes == 0
    assert second.size_delta == 3
    assert second.observed_growth_total_bytes == 3
    assert second.observed_shrink_total_bytes == 0
    assert second.net_change_bytes == 3
    assert third.size_delta == -4
    assert third.observed_growth_total_bytes == 3
    assert third.observed_shrink_total_bytes == 4
    assert third.net_change_bytes == -1


def test_codex_same_size_mtime_change_count(tmp_path) -> None:
    log_path = tmp_path / "logs_2.sqlite"
    log_path.write_bytes(b"abc")
    sampler = CodexChurnSampler([log_path])
    sampler.sample()

    new_mtime = time.time() + 10
    log_path.touch()

    os.utime(log_path, (new_mtime, new_mtime))
    second = sampler.sample()[0]
    newer_mtime = new_mtime + 10
    os.utime(log_path, (newer_mtime, newer_mtime))
    third = sampler.sample()[0]

    assert second.size_delta == 0
    assert second.same_size_mtime_change_count == 1
    assert third.same_size_mtime_change_count == 2


def test_codex_churn_once_includes_readable_size_fields(tmp_path, capsys) -> None:
    log_path = tmp_path / "logs_2.sqlite"
    log_path.write_bytes(b"abc")

    result = _codex_churn_once(tmp_path, [log_path])

    record = json.loads(capsys.readouterr().out)[0]
    assert result == 0
    assert record["path"] == str(log_path)
    assert record["exists"] is True
    assert record["size_bytes"] == 3
    assert record["size_mib"] == 0.0
    assert record["size_delta_bytes"] == 0
    assert "observed_growth_total_mib" in record
