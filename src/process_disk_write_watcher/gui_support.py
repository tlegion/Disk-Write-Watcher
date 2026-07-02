from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Protocol

from process_disk_write_watcher.paths import project_root
from process_disk_write_watcher.read_logs import read_last_jsonl_records, read_only_log_paths
from process_disk_write_watcher.runtime import create_stop_request


GUI_LOG_PREFIXES = {"process": "process_", "codex": "codex_"}


class ProcessLike(Protocol):
    def poll(self) -> int | None: ...


def format_timestamp(value: Any) -> str:
    if value is None:
        return ""
    try:
        return datetime.fromtimestamp(float(value)).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OSError):
        return str(value)


def format_mib(value: Any) -> str:
    if value is None:
        return "-"
    try:
        return f"{float(value):.3f} MiB"
    except (TypeError, ValueError):
        return str(value)


def format_gib(value: Any) -> str:
    if value is None:
        return "-"
    try:
        return f"{float(value):.3f} GiB"
    except (TypeError, ValueError):
        return str(value)


def format_mib_per_second(value: Any) -> str:
    if value is None:
        return "-"
    try:
        return f"{float(value):.3f} MiB/s"
    except (TypeError, ValueError):
        return str(value)


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _first_dict(records: list[Any]) -> dict[str, Any]:
    for record in records:
        if isinstance(record, dict):
            return record
    return {}


def _record_key(record: dict[str, Any]) -> str:
    return str(record.get("app_key") or record.get("display_name") or "")


def _compact_codex_file(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "path": record.get("path"),
        "exists": record.get("exists"),
        "size_mib": record.get("size_mib"),
        "size_delta_mib": record.get("size_delta_mib"),
        "net_change_mib": record.get("net_change_mib"),
        "same_size_mtime_change_count": record.get("same_size_mtime_change_count"),
    }


def build_monitor_command(
    *,
    root: str | Path,
    kind: str,
    interval: int,
    summary_every: int,
    executable: str | None = None,
) -> list[str]:
    command = [
        executable or sys.executable,
        "-m",
        "process_disk_write_watcher",
        "--root",
        str(root),
    ]
    if kind == "process":
        command.append("run")
    elif kind == "codex":
        command.append("codex-churn-run")
    else:
        raise ValueError(f"unknown monitor kind: {kind}")
    command.extend(["--interval", str(interval), "--summary-every", str(summary_every)])
    return command


def prune_gui_logs(log_dir: Path, *, kind: str, keep: int = 10) -> list[Path]:
    prefix = GUI_LOG_PREFIXES[kind]
    if not log_dir.is_dir():
        return []

    matches = sorted(
        (path for path in log_dir.glob(f"{prefix}*.log") if path.is_file()),
        key=lambda path: (path.stat().st_mtime, path.name),
        reverse=True,
    )
    deleted: list[Path] = []
    for path in matches[keep:]:
        path.unlink()
        deleted.append(path)
    return deleted


@dataclass(frozen=True, slots=True)
class GuiMonitorConfig:
    process_enabled: bool = True
    codex_enabled: bool = True
    interval: int = 60
    summary_every: int = 300


@dataclass(slots=True)
class ManagedMonitor:
    kind: str
    process: ProcessLike
    started_at: float
    log_path: Path

    @property
    def is_alive(self) -> bool:
        return self.process.poll() is None


@dataclass(slots=True)
class GuiProcessManager:
    root: Path | str
    popen_factory: Any = subprocess.Popen
    executable: str = field(default_factory=lambda: sys.executable)
    monitors: dict[str, ManagedMonitor] = field(default_factory=dict)

    def start(self, config: GuiMonitorConfig) -> dict[str, str]:
        root = project_root(self.root)
        log_dir = root / "logs" / "gui"
        log_dir.mkdir(parents=True, exist_ok=True)
        result: dict[str, str] = {}
        if config.process_enabled:
            result["process"] = self._start_kind("process", root, config, log_dir)
        if config.codex_enabled:
            result["codex"] = self._start_kind("codex", root, config, log_dir)
        return result

    def _start_kind(self, kind: str, root: Path, config: GuiMonitorConfig, log_dir: Path) -> str:
        existing = self.monitors.get(kind)
        if existing is not None and existing.is_alive:
            return "already_running"

        prune_gui_logs(log_dir, kind=kind, keep=10)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        log_path = log_dir / f"{GUI_LOG_PREFIXES[kind]}{timestamp}.log"
        command = build_monitor_command(
            root=root,
            kind=kind,
            interval=config.interval,
            summary_every=config.summary_every,
            executable=self.executable,
        )
        with log_path.open("w", encoding="utf-8") as log_handle:
            process = self.popen_factory(
                command,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                shell=False,
            )
        self.monitors[kind] = ManagedMonitor(
            kind=kind,
            process=process,
            started_at=datetime.now().timestamp(),
            log_path=log_path,
        )
        prune_gui_logs(log_dir, kind=kind, keep=10)
        return "started"

    def request_stop(self) -> Path:
        return create_stop_request(self.root)

    def request_stop_if_alive(self) -> Path | None:
        if not self.alive_kinds():
            return None
        return create_stop_request(self.root)

    def alive_kinds(self) -> list[str]:
        return [kind for kind, monitor in self.monitors.items() if monitor.is_alive]

    def refresh_exited(self) -> None:
        self.monitors = {kind: monitor for kind, monitor in self.monitors.items() if monitor.is_alive}


def load_gui_view_model(root: str | Path | None, *, process_filter: str = "", runtime_status: str = "未运行") -> dict[str, Any]:
    base = project_root(root)
    paths = read_only_log_paths(base)
    summary = read_last_jsonl_records(paths["summary"], 10)
    alerts = read_last_jsonl_records(paths["alerts"], 10)
    codex = read_last_jsonl_records(paths["codex_churn"], 10)
    latest_summary = summary.records[-1] if summary.records else {}
    latest_codex = codex.records[-1] if codex.records else {}

    write_records = [record for record in _as_list(latest_summary.get("top_apps_by_write_delta")) if isinstance(record, dict)]
    rolling_records = [
        record for record in _as_list(latest_summary.get("top_apps_by_rolling_total_bytes")) if isinstance(record, dict)
    ]
    process_rows = build_process_rows(write_records, rolling_records, process_filter=process_filter)
    codex_files = [record for record in _as_list(latest_codex.get("files")) if isinstance(record, dict)]
    codex_rows = [_compact_codex_file(record) for record in codex_files]
    alert_rows = [record for record in alerts.records if isinstance(record, dict)]

    top_writer = process_rows[0] if process_rows else {}
    top_rate = max(process_rows, key=lambda row: row["write_rate_mib_per_second"], default={})
    top_rolling = max(process_rows, key=lambda row: row["rolling_total_gib"], default={})
    codex_db = _first_dict(codex_rows)

    status = {
        "root": str(base),
        "logs_dir_exists": (base / "logs").is_dir(),
        "summary_log_exists": paths["summary"].is_file(),
        "alerts_log_exists": paths["alerts"].is_file(),
        "codex_churn_log_exists": paths["codex_churn"].is_file(),
        "latest_summary_timestamp": latest_summary.get("timestamp"),
        "latest_codex_churn_timestamp": latest_codex.get("timestamp"),
        "recent_alert_count": len(alert_rows),
        "corrupt_line_counts": {
            "summary": summary.corrupt_line_count,
            "alerts": alerts.corrupt_line_count,
            "codex_churn": codex.corrupt_line_count,
        },
    }
    recent_summary = {
        "recent_process_summaries": summary.records[-5:],
        "recent_alerts": alert_rows[-5:],
        "recent_codex_churn": codex.records[-5:],
        "corrupt_line_counts": status["corrupt_line_counts"],
    }
    raw_summary = {"status": status, "read_summary": recent_summary}

    return {
        "root": str(base),
        "runtime_status": runtime_status,
        "latest_sample_timestamp": latest_summary.get("timestamp") or latest_codex.get("timestamp"),
        "latest_sample_display": format_timestamp(latest_summary.get("timestamp") or latest_codex.get("timestamp")),
        "cards": {
            "top_write_delta": {
                "title": "最近写入窗口 Top App",
                "name": top_writer.get("display_name", "-"),
                "value": top_writer.get("window_write_label", "-"),
            },
            "top_write_rate": {
                "title": "最近写速 Top App",
                "name": top_rate.get("display_name", "-"),
                "value": top_rate.get("write_rate_label", "-"),
            },
            "top_rolling_total": {
                "title": "Rolling 24h Top App",
                "name": top_rolling.get("display_name", "-"),
                "value": top_rolling.get("rolling_total_label", "-"),
            },
            "codex_db": {
                "title": "Codex DB / Churn",
                "name": codex_db.get("path", "-"),
                "value": format_mib(codex_db.get("size_mib")) if codex_db else "-",
            },
        },
        "process_rows": process_rows,
        "codex_rows": codex_rows,
        "alert_rows": alert_rows,
        "raw_summary": raw_summary,
        "raw_summary_text": json.dumps(raw_summary, indent=2, sort_keys=True, ensure_ascii=False),
    }


def build_process_rows(
    write_records: list[dict[str, Any]],
    rolling_records: list[dict[str, Any]],
    *,
    process_filter: str = "",
) -> list[dict[str, Any]]:
    rows_by_key: dict[str, dict[str, Any]] = {}
    for record in write_records:
        key = _record_key(record)
        rows_by_key[key] = {
            "display_name": str(record.get("display_name") or "-"),
            "app_key": str(record.get("app_key") or ""),
            "pids": record.get("pids", []),
            "write_delta_mib": float(record.get("write_delta_mib") or 0.0),
            "write_rate_mib_per_second": float(record.get("write_rate_mib_per_second") or 0.0),
            "rolling_total_gib": 0.0,
        }
    for record in rolling_records:
        key = _record_key(record)
        row = rows_by_key.setdefault(
            key,
            {
                "display_name": str(record.get("display_name") or "-"),
                "app_key": str(record.get("app_key") or ""),
                "pids": record.get("pids", []),
                "write_delta_mib": 0.0,
                "write_rate_mib_per_second": 0.0,
                "rolling_total_gib": 0.0,
            },
        )
        row["rolling_total_gib"] = float(record.get("rolling_total_gib") or 0.0)
        if not row.get("pids"):
            row["pids"] = record.get("pids", [])

    needle = process_filter.casefold().strip()
    rows = []
    for row in rows_by_key.values():
        if needle and needle not in row["display_name"].casefold() and needle not in row["app_key"].casefold():
            continue
        row["pids_label"] = ", ".join(str(pid) for pid in _as_list(row.get("pids")))
        row["window_write_label"] = format_mib(row["write_delta_mib"])
        row["write_rate_label"] = format_mib_per_second(row["write_rate_mib_per_second"])
        row["rolling_total_label"] = format_gib(row["rolling_total_gib"])
        rows.append(row)
    return sorted(rows, key=lambda item: item["write_delta_mib"], reverse=True)


def save_gui_summary(root: str | Path, snapshot: dict[str, Any], *, timestamp: str | None = None) -> Path:
    base = project_root(root)
    exports = base / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    stamp = timestamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    path = exports / f"gui_summary_{stamp}.json"
    path.write_text(json.dumps(snapshot, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8")
    return path
