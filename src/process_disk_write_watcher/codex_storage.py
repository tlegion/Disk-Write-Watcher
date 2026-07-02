from __future__ import annotations

from dataclasses import dataclass
import hashlib
import sqlite3
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from process_disk_write_watcher.formatting import bytes_to_gib, bytes_to_mib


CODEX_STORAGE_FILENAMES = {
    "logs": "logs_2.sqlite",
    "logs_wal": "logs_2.sqlite-wal",
    "logs_shm": "logs_2.sqlite-shm",
    "sessions": "sessions",
    "archived_sessions": "archived_sessions",
    "state": "state_5.sqlite",
}
TIMESTAMP_COLUMNS = ("ts", "timestamp", "created_at", "time", "datetime")
LARGE_LOGS_DB_BYTES = 1_073_741_824
LARGE_SESSIONS_BYTES = 5 * 1_073_741_824
HUGE_SESSION_FILE_BYTES = 500 * 1_048_576
HIGH_TRACE_ROWS_PER_SECOND = 10.0


@dataclass(frozen=True, slots=True)
class CodexStoragePaths:
    base_path: Path
    logs_sqlite: Path
    logs_wal: Path
    logs_shm: Path
    sessions: Path
    archived_sessions: Path
    state_sqlite: Path


def discover_codex_storage_paths(base_path: Path | str | None = None) -> CodexStoragePaths:
    base = Path(base_path).expanduser() if base_path is not None else Path.home() / ".codex"
    base = base.resolve()
    return CodexStoragePaths(
        base_path=base,
        logs_sqlite=base / CODEX_STORAGE_FILENAMES["logs"],
        logs_wal=base / CODEX_STORAGE_FILENAMES["logs_wal"],
        logs_shm=base / CODEX_STORAGE_FILENAMES["logs_shm"],
        sessions=base / CODEX_STORAGE_FILENAMES["sessions"],
        archived_sessions=base / CODEX_STORAGE_FILENAMES["archived_sessions"],
        state_sqlite=base / CODEX_STORAGE_FILENAMES["state"],
    )


def _stat_file(path: Path) -> dict[str, Any]:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return {"exists": False, "size_bytes": 0, "size_mib": 0.0, "mtime": None}
    except OSError as exc:
        return {"exists": False, "size_bytes": 0, "size_mib": 0.0, "mtime": None, "error": str(exc)}
    return {
        "exists": True,
        "size_bytes": int(stat.st_size),
        "size_mib": bytes_to_mib(stat.st_size),
        "mtime": float(stat.st_mtime),
    }


def _connect_read_only(path: Path) -> sqlite3.Connection:
    uri = f"file:{quote(path.resolve().as_posix(), safe='/:')}?mode=ro"
    return sqlite3.connect(uri, uri=True)


def _tables_and_columns(connection: sqlite3.Connection) -> tuple[list[str], dict[str, list[str]]]:
    table_names = [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()
    ]
    columns_by_table = {
        table: [row[1] for row in connection.execute(f"PRAGMA table_info({table!r})").fetchall()]
        for table in table_names
    }
    return table_names, columns_by_table


def _timestamp_column(columns: list[str]) -> str | None:
    lowered = {column.lower(): column for column in columns}
    for candidate in TIMESTAMP_COLUMNS:
        if candidate in lowered:
            return lowered[candidate]
    return None


def _count_rows(connection: sqlite3.Connection, table: str) -> int:
    return int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def analyze_sqlite_logs(path: Path, *, recent_window_seconds: int = 300) -> dict[str, Any]:
    wal = path.with_name(path.name + "-wal")
    shm = path.with_name(path.name + "-shm")
    stat = _stat_file(path)
    result: dict[str, Any] = {
        "sqlite_path": str(path),
        "exists": stat["exists"],
        "size_bytes": stat["size_bytes"],
        "size_mib": stat["size_mib"],
        "wal_size_bytes": _stat_file(wal)["size_bytes"],
        "shm_size_bytes": _stat_file(shm)["size_bytes"],
        "opened": False,
        "schema_supported": False,
        "table_names": [],
        "logs_table_columns": [],
        "total_rows": None,
        "recent_window_seconds": recent_window_seconds,
        "recent_rows": None,
        "rows_by_level": {},
        "estimated_bytes_by_level": {},
        "top_targets": [],
        "trace_recent_rows": None,
        "trace_rows_per_second": None,
        "error": stat.get("error"),
    }
    if not stat["exists"]:
        return result

    try:
        with _connect_read_only(path) as connection:
            result["opened"] = True
            table_names, columns_by_table = _tables_and_columns(connection)
            result["table_names"] = table_names
            columns = columns_by_table.get("logs", [])
            result["logs_table_columns"] = columns
            if "logs" not in table_names:
                result["error"] = "logs table missing"
                return result
            result["schema_supported"] = True
            result["total_rows"] = _count_rows(connection, "logs")
            timestamp_column = _timestamp_column(columns)
            cutoff = time.time() - recent_window_seconds
            where_recent = ""
            params: tuple[Any, ...] = ()
            if timestamp_column:
                where_recent = f" WHERE {timestamp_column} >= ?"
                params = (cutoff,)
                result["recent_rows"] = int(
                    connection.execute(f"SELECT COUNT(*) FROM logs{where_recent}", params).fetchone()[0]
                )

            if "level" in columns:
                result["rows_by_level"] = {
                    str(level): int(count)
                    for level, count in connection.execute(
                        "SELECT level, COUNT(*) FROM logs GROUP BY level ORDER BY COUNT(*) DESC"
                    ).fetchall()
                }
                if "estimated_bytes" in columns:
                    result["estimated_bytes_by_level"] = {
                        str(level): int(total or 0)
                        for level, total in connection.execute(
                            "SELECT level, SUM(estimated_bytes) FROM logs GROUP BY level ORDER BY SUM(estimated_bytes) DESC"
                        ).fetchall()
                    }
                if timestamp_column:
                    trace_rows = int(
                        connection.execute(
                            f"SELECT COUNT(*) FROM logs{where_recent} AND lower(level) = 'trace'"
                            if where_recent
                            else "SELECT COUNT(*) FROM logs WHERE lower(level) = 'trace'",
                            params,
                        ).fetchone()[0]
                    )
                    result["trace_recent_rows"] = trace_rows
                    result["trace_rows_per_second"] = round(trace_rows / recent_window_seconds, 3)

            if "target" in columns:
                byte_expr = "SUM(estimated_bytes)" if "estimated_bytes" in columns else "0"
                result["top_targets"] = [
                    {
                        "target": str(target),
                        "row_count": int(count),
                        "estimated_bytes": int(total or 0),
                        "estimated_mib": bytes_to_mib(total or 0),
                    }
                    for target, count, total in connection.execute(
                        f"SELECT target, COUNT(*), {byte_expr} FROM logs GROUP BY target ORDER BY COUNT(*) DESC LIMIT 10"
                    ).fetchall()
                ]
    except sqlite3.Error as exc:
        result["error"] = str(exc)
    except OSError as exc:
        result["error"] = str(exc)
    return result


def analyze_jsonl_directory(
    path: Path,
    *,
    base_path: Path,
    top_n: int = 5,
    max_files_scanned: int = 50_000,
    jsonl_only: bool = True,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "path": str(path),
        "exists": path.is_dir(),
        "total_size_bytes": 0,
        "total_size_mib": 0.0,
        "total_size_gib": 0.0,
        "file_count": 0,
        "jsonl_file_count": 0,
        "directory_count": 0,
        "latest_mtime": None,
        "largest_files": [],
        "truncated": False,
        "errors": [],
    }
    if not path.is_dir():
        return result

    largest: list[dict[str, Any]] = []
    scanned = 0
    try:
        iterator = path.rglob("*")
        for item in iterator:
            if scanned >= max_files_scanned:
                result["truncated"] = True
                break
            try:
                if item.is_symlink():
                    continue
                if item.is_dir():
                    result["directory_count"] += 1
                    continue
                if not item.is_file():
                    continue
                scanned += 1
                if jsonl_only and item.suffix.lower() != ".jsonl":
                    continue
                stat = item.stat()
            except (OSError, PermissionError) as exc:
                result["errors"].append(str(exc))
                continue
            size = int(stat.st_size)
            result["file_count"] += 1
            if item.suffix.lower() == ".jsonl":
                result["jsonl_file_count"] += 1
            result["total_size_bytes"] += size
            mtime = float(stat.st_mtime)
            latest = result["latest_mtime"]
            result["latest_mtime"] = mtime if latest is None else max(float(latest), mtime)
            largest.append(
                {
                    "path": str(item.relative_to(base_path)),
                    "size_bytes": size,
                    "size_mib": bytes_to_mib(size),
                    "mtime": mtime,
                }
            )
    except (OSError, PermissionError) as exc:
        result["errors"].append(str(exc))

    result["total_size_mib"] = bytes_to_mib(result["total_size_bytes"])
    result["total_size_gib"] = bytes_to_gib(result["total_size_bytes"])
    result["largest_files"] = sorted(largest, key=lambda item: item["size_bytes"], reverse=True)[:top_n]
    return result


def _safe_id(value: Any) -> str:
    text = str(value)
    digest = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()
    return digest[:12]


def analyze_state_db(path: Path) -> dict[str, Any]:
    stat = _stat_file(path)
    result: dict[str, Any] = {
        "sqlite_path": str(path),
        "exists": stat["exists"],
        "size_bytes": stat["size_bytes"],
        "size_mib": stat["size_mib"],
        "opened": False,
        "schema_supported": False,
        "table_names": [],
        "thread_spawn_edges_rows": None,
        "distinct_parent_thread_count": None,
        "top_parent_thread_counts": [],
        "error": stat.get("error"),
    }
    if not stat["exists"]:
        return result
    try:
        with _connect_read_only(path) as connection:
            result["opened"] = True
            table_names, columns_by_table = _tables_and_columns(connection)
            result["table_names"] = table_names
            columns = columns_by_table.get("thread_spawn_edges", [])
            if "thread_spawn_edges" not in table_names:
                result["error"] = "thread_spawn_edges table missing"
                return result
            result["schema_supported"] = True
            result["thread_spawn_edges_rows"] = _count_rows(connection, "thread_spawn_edges")
            if "parent_thread_id" in columns:
                result["distinct_parent_thread_count"] = int(
                    connection.execute(
                        "SELECT COUNT(DISTINCT parent_thread_id) FROM thread_spawn_edges"
                    ).fetchone()[0]
                )
                result["top_parent_thread_counts"] = [
                    {"parent_thread_hash": _safe_id(parent), "edge_count": int(count)}
                    for parent, count in connection.execute(
                        "SELECT parent_thread_id, COUNT(*) FROM thread_spawn_edges GROUP BY parent_thread_id ORDER BY COUNT(*) DESC LIMIT 5"
                    ).fetchall()
                ]
    except sqlite3.Error as exc:
        result["error"] = str(exc)
    except OSError as exc:
        result["error"] = str(exc)
    return result


def risk_hints_for(diagnostic: dict[str, Any]) -> list[dict[str, Any]]:
    hints: list[dict[str, Any]] = []
    logs = diagnostic["sqlite_logs"]
    sessions = diagnostic["sessions"]
    if logs.get("trace_rows_per_second") is not None and logs["trace_rows_per_second"] > HIGH_TRACE_ROWS_PER_SECOND:
        hints.append({"kind": "high_trace_rate", "message": "TRACE logging rate is high."})
    if sessions.get("total_size_bytes", 0) > LARGE_SESSIONS_BYTES:
        hints.append({"kind": "large_sessions_dir", "message": "Sessions directory is larger than 5 GiB."})
    if any(item.get("size_bytes", 0) > HUGE_SESSION_FILE_BYTES for item in sessions.get("largest_files", [])):
        hints.append({"kind": "huge_single_session_file", "message": "A session JSONL file is larger than 500 MiB."})
    if logs.get("size_bytes", 0) > LARGE_LOGS_DB_BYTES:
        hints.append({"kind": "large_logs_db", "message": "logs_2.sqlite is larger than 1 GiB."})
    if logs.get("exists") and not logs.get("schema_supported"):
        hints.append({"kind": "unsupported_schema", "message": "SQLite logs schema was not understood."})
    return hints


def analyze_codex_storage(
    base_path: Path | str | None = None,
    *,
    recent_window_seconds: int = 300,
    max_files_scanned: int = 50_000,
) -> dict[str, Any]:
    paths = discover_codex_storage_paths(base_path)
    diagnostic: dict[str, Any] = {
        "base_path": str(paths.base_path),
        "base_exists": paths.base_path.is_dir(),
        "sqlite_logs": analyze_sqlite_logs(paths.logs_sqlite, recent_window_seconds=recent_window_seconds),
        "sessions": analyze_jsonl_directory(
            paths.sessions,
            base_path=paths.base_path,
            max_files_scanned=max_files_scanned,
            jsonl_only=True,
        ),
        "archived_sessions": analyze_jsonl_directory(
            paths.archived_sessions,
            base_path=paths.base_path,
            max_files_scanned=max_files_scanned,
            jsonl_only=False,
        ),
        "state_db": analyze_state_db(paths.state_sqlite),
        "risk_hints": [],
    }
    diagnostic["risk_hints"] = risk_hints_for(diagnostic)
    return diagnostic
