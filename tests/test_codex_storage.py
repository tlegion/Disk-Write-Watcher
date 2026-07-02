from __future__ import annotations

import json
import sqlite3

from process_disk_write_watcher.cli import main
from process_disk_write_watcher.codex_storage import analyze_codex_storage


def test_missing_codex_base_returns_structured_missing_status(tmp_path) -> None:
    missing = tmp_path / "missing"

    diagnostic = analyze_codex_storage(missing)

    assert diagnostic["base_exists"] is False
    assert diagnostic["sqlite_logs"]["exists"] is False
    assert diagnostic["sessions"]["exists"] is False
    assert not missing.exists()


def test_sqlite_logs_aggregates_safe_metadata(tmp_path) -> None:
    base = tmp_path / ".codex"
    base.mkdir()
    db = base / "logs_2.sqlite"
    with sqlite3.connect(db) as connection:
        connection.execute("CREATE TABLE logs(level TEXT, target TEXT, estimated_bytes INTEGER, ts REAL)")
        connection.executemany(
            "INSERT INTO logs(level, target, estimated_bytes, ts) VALUES (?, ?, ?, ?)",
            [
                ("TRACE", "codex", 10, 1000.0),
                ("INFO", "codex", 20, 1001.0),
                ("TRACE", "chatgpt", 30, 700.0),
            ],
        )

    diagnostic = analyze_codex_storage(base, recent_window_seconds=300)
    logs = diagnostic["sqlite_logs"]

    assert logs["opened"] is True
    assert logs["schema_supported"] is True
    assert logs["total_rows"] == 3
    assert logs["recent_rows"] == 0
    assert logs["rows_by_level"] == {"TRACE": 2, "INFO": 1}
    assert logs["estimated_bytes_by_level"]["TRACE"] == 40
    assert logs["top_targets"][0]["target"] == "codex"
    assert logs["trace_rows_per_second"] == 0.0


def test_sqlite_missing_columns_is_supported_but_fields_are_empty(tmp_path) -> None:
    base = tmp_path / ".codex"
    base.mkdir()
    with sqlite3.connect(base / "logs_2.sqlite") as connection:
        connection.execute("CREATE TABLE logs(message TEXT)")
        connection.execute("INSERT INTO logs(message) VALUES ('redacted')")

    logs = analyze_codex_storage(base)["sqlite_logs"]

    assert logs["schema_supported"] is True
    assert logs["total_rows"] == 1
    assert logs["rows_by_level"] == {}
    assert logs["top_targets"] == []


def test_corrupt_sqlite_returns_error_without_crashing(tmp_path) -> None:
    base = tmp_path / ".codex"
    base.mkdir()
    (base / "logs_2.sqlite").write_text("not sqlite", encoding="utf-8")

    logs = analyze_codex_storage(base)["sqlite_logs"]

    assert logs["opened"] is False or logs["error"]
    assert logs["error"]


def test_sessions_metadata_counts_jsonl_without_reading_contents(tmp_path) -> None:
    base = tmp_path / ".codex"
    sessions = base / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "small.jsonl").write_text("private message\n", encoding="utf-8")
    (sessions / "large.jsonl").write_bytes(b"x" * 20)
    (sessions / "ignored.txt").write_text("ignored", encoding="utf-8")

    diagnostic = analyze_codex_storage(base)
    summary = diagnostic["sessions"]

    assert summary["jsonl_file_count"] == 2
    assert summary["file_count"] == 2
    assert summary["total_size_bytes"] == len("private message\n") + 20
    assert summary["largest_files"][0]["path"] == "sessions/large.jsonl"


def test_sessions_scan_limit_sets_truncated(tmp_path) -> None:
    base = tmp_path / ".codex"
    sessions = base / "sessions"
    sessions.mkdir(parents=True)
    for index in range(3):
        (sessions / f"{index}.jsonl").write_text("{}\n", encoding="utf-8")

    summary = analyze_codex_storage(base, max_files_scanned=1)["sessions"]

    assert summary["truncated"] is True


def test_archived_sessions_summary_and_state_db_counts(tmp_path) -> None:
    base = tmp_path / ".codex"
    archived = base / "archived_sessions"
    archived.mkdir(parents=True)
    (archived / "archive.bin").write_bytes(b"abc")
    with sqlite3.connect(base / "state_5.sqlite") as connection:
        connection.execute("CREATE TABLE thread_spawn_edges(parent_thread_id TEXT)")
        connection.executemany(
            "INSERT INTO thread_spawn_edges(parent_thread_id) VALUES (?)",
            [("parent-a",), ("parent-a",), ("parent-b",)],
        )

    diagnostic = analyze_codex_storage(base)

    assert diagnostic["archived_sessions"]["file_count"] == 1
    assert diagnostic["state_db"]["thread_spawn_edges_rows"] == 3
    assert diagnostic["state_db"]["distinct_parent_thread_count"] == 2
    assert "parent-a" not in json.dumps(diagnostic["state_db"])


def test_codex_storage_summary_cli_json_and_human_modes(tmp_path, capsys) -> None:
    base = tmp_path / ".codex"
    base.mkdir()

    result_json = main(["codex-storage-summary", "--json", "--codex-base", str(base)])
    json_output = json.loads(capsys.readouterr().out)
    result_human = main(["codex-storage-summary", "--codex-base", str(base)])
    human_output = capsys.readouterr().out

    assert result_json == 0
    assert json_output["base_path"] == str(base)
    assert result_human == 0
    assert "Codex base:" in human_output
