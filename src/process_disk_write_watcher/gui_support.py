from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import json
from math import ceil
from pathlib import Path
import subprocess
import sys
from typing import Any, Protocol

from process_disk_write_watcher.codex_storage import analyze_codex_storage
from process_disk_write_watcher.paths import project_root
from process_disk_write_watcher.read_logs import read_last_jsonl_records, read_only_log_paths
from process_disk_write_watcher.runtime import create_stop_request


GUI_LOG_PREFIXES = {"process": "process_", "codex": "codex_"}
LANGUAGES = ("zh", "en")

LABELS: dict[str, dict[str, str]] = {
    "zh": {
        "title": "硬盘读写监控",
        "status": "状态",
        "idle": "未运行",
        "running": "运行中",
        "stalled": "无新数据",
        "stopping": "停止中",
        "error": "错误",
        "start": "启动监控",
        "stop": "停止",
        "refresh": "刷新",
        "save_summary": "保存当前摘要",
        "started_at": "启动时间",
        "latest_summary": "最近摘要",
        "next_summary": "下次摘要",
        "old_record_waiting": "旧记录 {timestamp}；等待新摘要",
        "waiting_first_summary": "等待首次摘要",
        "next_summary_countdown": "约 {seconds} 秒",
        "summary_due": "摘要到期，正在等待新数据",
        "summary_overdue": "摘要已逾期约 {seconds} 秒",
        "process_running": "进程监控: {state}",
        "codex_running": "Codex 诊断: {state}",
        "yes": "运行中",
        "no": "未运行",
        "monitor_options": "监控选项",
        "timing": "时间设置",
        "display": "显示",
        "process_monitor": "进程监控",
        "codex_diagnostics": "Codex 诊断",
        "auto_refresh": "自动刷新",
        "filter": "筛选应用/进程",
        "language": "语言",
        "sample_interval": "采样间隔",
        "summary_interval": "摘要间隔",
        "refresh_interval": "刷新间隔",
        "interval_60_test": "60 秒（测试）",
        "interval_60": "60 秒",
        "interval_300": "300 秒",
        "interval_1800": "1800 秒",
        "interval_5": "5 秒",
        "interval_15": "15 秒",
        "process_ranking": "进程排行",
        "alerts": "报警",
        "raw_summary": "原始摘要",
        "app_process": "应用/进程",
        "window_write": "窗口写入",
        "write_rate": "写速",
        "total_24h": "24小时累计",
        "pid": "PID",
        "path": "路径",
        "exists": "存在",
        "size": "大小",
        "delta": "变化",
        "net_change": "净变化",
        "same_size_mtime_count": "同大小 mtime 次数",
        "timestamp": "时间",
        "type": "类型",
        "app": "应用",
        "observed": "观测值",
        "threshold": "阈值",
        "action": "建议操作",
        "card_window_writer": "最近窗口写入",
        "card_write_rate": "最近写速",
        "card_rolling_total": "24小时累计写入",
        "card_codex": "Codex 数据库",
        "codex_file_size_watch": "Codex 文件大小观察",
        "codex_file_size_watch_hint": "仅观察 size/mtime，不代表 SQLite 内部真实写入字节。",
        "refresh_codex_diagnostics": "刷新 Codex 诊断",
        "sqlite_logs": "SQLite 日志",
        "recent_rows": "最近5分钟行数",
        "trace_rows_per_second": "TRACE 行/秒",
        "estimated_log_bytes": "估算日志字节",
        "top_targets": "Top targets",
        "sessions_directory": "Sessions 目录",
        "jsonl_files": "JSONL 文件数",
        "largest_jsonl": "最大 JSONL",
        "archived_sessions": "归档 Sessions",
        "risk_hints": "风险提示",
        "logical_group_card": "Codex/ChatGPT 进程组",
        "evidence": "证据",
        "empty": "-",
        "saved_title": "已保存",
        "saved_message": "摘要已保存到:\n{path}",
        "save_error": "保存失败",
        "start_error": "启动失败",
        "stop_error": "停止失败",
        "stop_warning_title": "仍在停止",
        "stop_warning": "监控进程尚未在 20 秒内退出。",
    },
    "en": {
        "title": "Disk Write Watcher",
        "status": "Status",
        "idle": "Idle",
        "running": "Running",
        "stalled": "No new data",
        "stopping": "Stopping",
        "error": "Error",
        "start": "Start",
        "stop": "Stop",
        "refresh": "Refresh",
        "save_summary": "Save Summary",
        "started_at": "Started at",
        "latest_summary": "Latest summary",
        "next_summary": "Next summary",
        "old_record_waiting": "old record {timestamp}; waiting for new summary",
        "waiting_first_summary": "Waiting for first summary",
        "next_summary_countdown": "in ~{seconds}s",
        "summary_due": "summary due; waiting for new data",
        "summary_overdue": "summary overdue by ~{seconds}s",
        "process_running": "Process Monitor: {state}",
        "codex_running": "Codex Diagnostics: {state}",
        "yes": "Running",
        "no": "Idle",
        "monitor_options": "Monitor Options",
        "timing": "Timing",
        "display": "Display",
        "process_monitor": "Process Monitor",
        "codex_diagnostics": "Codex Diagnostics",
        "auto_refresh": "Auto Refresh",
        "filter": "Filter app/process",
        "language": "Language",
        "sample_interval": "Sample Interval",
        "summary_interval": "Summary Interval",
        "refresh_interval": "Refresh Interval",
        "interval_60_test": "60s (test)",
        "interval_60": "60s",
        "interval_300": "300s",
        "interval_1800": "1800s",
        "interval_5": "5s",
        "interval_15": "15s",
        "process_ranking": "Process Ranking",
        "alerts": "Alerts",
        "raw_summary": "Raw Summary",
        "app_process": "App / Process",
        "window_write": "Window Write",
        "write_rate": "Write Rate",
        "total_24h": "24h Total",
        "pid": "PID",
        "path": "Path",
        "exists": "Exists",
        "size": "Size",
        "delta": "Delta",
        "net_change": "Net Change",
        "same_size_mtime_count": "Same-size mtime count",
        "timestamp": "Timestamp",
        "type": "Type",
        "app": "App",
        "observed": "Observed",
        "threshold": "Threshold",
        "action": "Action",
        "card_window_writer": "Top Window Writer",
        "card_write_rate": "Top Write Rate",
        "card_rolling_total": "Top Rolling Total",
        "card_codex": "Codex DB / Churn",
        "codex_file_size_watch": "Codex File Size Watch",
        "codex_file_size_watch_hint": "Size/mtime only; not true SQLite internal write bytes.",
        "refresh_codex_diagnostics": "Refresh Codex Diagnostics",
        "sqlite_logs": "SQLite Logs",
        "recent_rows": "Recent rows",
        "trace_rows_per_second": "TRACE rows/sec",
        "estimated_log_bytes": "Estimated log bytes",
        "top_targets": "Top targets",
        "sessions_directory": "Sessions directory",
        "jsonl_files": "JSONL files",
        "largest_jsonl": "Largest JSONL",
        "archived_sessions": "Archived sessions",
        "risk_hints": "Risk hints",
        "logical_group_card": "Codex/ChatGPT Process Group",
        "evidence": "Evidence",
        "empty": "-",
        "saved_title": "Saved",
        "saved_message": "Summary saved to:\n{path}",
        "save_error": "Save failed",
        "start_error": "Start failed",
        "stop_error": "Stop failed",
        "stop_warning_title": "Still stopping",
        "stop_warning": "Monitor processes have not exited within 20 seconds.",
    },
}


class ProcessLike(Protocol):
    def poll(self) -> int | None: ...


def labels_for(language: str) -> dict[str, str]:
    if language not in LABELS:
        return LABELS["zh"]
    return LABELS[language]


def format_timestamp(value: Any) -> str:
    if value is None:
        return ""
    try:
        return datetime.fromtimestamp(float(value)).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OSError):
        return str(value)


def interval_label(seconds: int, language: str, *, test: bool = False) -> str:
    labels = labels_for(language)
    if seconds == 60 and test:
        return labels["interval_60_test"]
    return labels.get(f"interval_{seconds}", f"{seconds}s")


def parse_interval_label(value: str) -> int:
    digits = []
    for char in value:
        if char.isdigit():
            digits.append(char)
        elif digits:
            break
    if not digits:
        raise ValueError(f"interval value must start with digits: {value}")
    return int("".join(digits))


def alert_key(record: dict[str, Any]) -> str:
    dedicated_id = record.get("alert_id") or record.get("id")
    if dedicated_id:
        return f"id:{dedicated_id}"
    parts = [
        record.get("timestamp"),
        record.get("alert_type"),
        record.get("app_key") or record.get("display_name"),
        record.get("observed_value"),
        record.get("threshold"),
    ]
    return json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str)


def _alert_value(record: dict[str, Any], key: str) -> Any:
    value = record.get(key)
    if value not in (None, ""):
        return value
    metadata = record.get("metadata")
    if not isinstance(metadata, dict):
        return "-"
    prefix = "observed_" if key == "observed_value" else "threshold_"
    for metadata_key in sorted(metadata):
        if metadata_key.startswith(prefix):
            return metadata[metadata_key]
    return "-"


def format_alert_popup(records: list[dict[str, Any]], language: str) -> tuple[str, str]:
    if language == "en":
        title = "Disk Write Alert"
        intro = f"Detected {len(records)} new disk write alerts:"
        outro = "Open the Alerts tab for details."
    else:
        title = "磁盘写入报警"
        intro = f"检测到 {len(records)} 条新的磁盘写入报警："
        outro = "请查看“报警”标签页获取详情。"

    lines = [intro]
    for record in records[:5]:
        app = record.get("display_name") or record.get("app_key") or "-"
        alert_type = record.get("alert_type") or "-"
        observed = _alert_value(record, "observed_value")
        threshold = _alert_value(record, "threshold")
        lines.append(f"- {app}: {alert_type} observed={observed} threshold={threshold}")
    if len(records) > 5:
        lines.append(f"... +{len(records) - 5}")
    lines.append(outro)
    return title, "\n".join(lines)


def new_alert_rows_for_popup(
    records: list[dict[str, Any]],
    shown_alert_keys: set[str],
    *,
    suppress_existing: bool,
) -> list[dict[str, Any]]:
    keyed_records = [(alert_key(record), record) for record in records]
    if suppress_existing:
        shown_alert_keys.update(key for key, _record in keyed_records)
        return []

    new_records = [record for key, record in keyed_records if key not in shown_alert_keys]
    shown_alert_keys.update(key for key, _record in keyed_records)
    return new_records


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

    def validate(self) -> None:
        if not self.process_enabled and not self.codex_enabled:
            raise ValueError("select at least one monitor")
        if self.interval < 60:
            raise ValueError("sample interval must be at least 60 seconds")
        if self.summary_every < self.interval:
            raise ValueError("summary interval must be greater than or equal to sample interval")


@dataclass(frozen=True, slots=True)
class GuiRuntimeState:
    process_alive: bool = False
    codex_alive: bool = False
    started_at: float | None = None
    summary_every: int = 300
    process_started_at: float | None = None
    codex_started_at: float | None = None
    process_summary_every: int | None = None
    codex_summary_every: int | None = None
    process_interval: int | None = None
    codex_interval: int | None = None

    @property
    def any_alive(self) -> bool:
        return self.process_alive or self.codex_alive


@dataclass(slots=True)
class ManagedMonitor:
    kind: str
    process: ProcessLike
    started_at: float
    log_path: Path
    interval: int
    summary_every: int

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
        config.validate()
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
            interval=config.interval,
            summary_every=config.summary_every,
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
    return load_gui_view_model_for_runtime(
        root,
        process_filter=process_filter,
        language="zh",
        runtime_state=GuiRuntimeState(),
        runtime_status=runtime_status,
    )


def build_summary_status(
    *,
    latest_summary_timestamp: Any,
    latest_codex_timestamp: Any = None,
    runtime_state: GuiRuntimeState,
    language: str,
    now: float | None = None,
) -> dict[str, Any]:
    labels = labels_for(language)

    def numeric_timestamp(value: Any) -> float | None:
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    process_latest = numeric_timestamp(latest_summary_timestamp)
    codex_latest = numeric_timestamp(latest_codex_timestamp)
    current_time = datetime.now().timestamp() if now is None else now

    sources: list[tuple[float | None, float | None, int]] = []
    if runtime_state.process_alive:
        sources.append(
            (
                process_latest,
                runtime_state.process_started_at
                if runtime_state.process_started_at is not None
                else runtime_state.started_at,
                runtime_state.process_summary_every
                if runtime_state.process_summary_every is not None
                else runtime_state.summary_every,
            )
        )
    if runtime_state.codex_alive:
        sources.append(
            (
                codex_latest,
                runtime_state.codex_started_at
                if runtime_state.codex_started_at is not None
                else runtime_state.started_at,
                runtime_state.codex_summary_every
                if runtime_state.codex_summary_every is not None
                else runtime_state.summary_every,
            )
        )

    active_latest = [latest for latest, _started, _interval in sources if latest is not None]
    latest = max(active_latest) if active_latest else process_latest
    if runtime_state.codex_alive and not runtime_state.process_alive:
        latest = codex_latest
    latest_display = format_timestamp(latest) if latest is not None else ""
    stale_sources = [
        latest_value is not None and started is not None and latest_value < started
        for latest_value, started, _interval in sources
    ]
    fresh_sources = [
        latest_value is not None and started is not None and latest_value >= started
        for latest_value, started, _interval in sources
    ]
    is_stale = any(stale_sources) and not any(fresh_sources)
    waiting = bool(sources and any(not fresh for fresh in fresh_sources))

    if is_stale:
        latest_text = labels["old_record_waiting"].format(timestamp=latest_display)
    elif latest_display:
        latest_text = latest_display
    elif waiting:
        latest_text = labels["waiting_first_summary"]
    else:
        latest_text = labels["empty"]

    next_text = labels["waiting_first_summary"]
    next_seconds = None
    overdue = False
    overdue_seconds = 0
    monitor_stalled = False
    deadlines: list[float] = []
    for latest_value, started, interval in sources:
        if started is None:
            continue
        reference = latest_value if latest_value is not None and latest_value >= started else started
        deadlines.append(reference + interval)
    if deadlines:
        remaining = min(deadlines) - current_time
        if remaining > 0:
            next_seconds = max(1, ceil(remaining))
            next_text = labels["next_summary_countdown"].format(seconds=next_seconds)
        elif remaining == 0:
            next_text = labels["summary_due"]
        else:
            overdue = True
            overdue_seconds = max(1, ceil(-remaining))
            next_text = labels["summary_overdue"].format(seconds=overdue_seconds)
            active_intervals = [
                interval
                for alive, interval in (
                    (runtime_state.process_alive, runtime_state.process_interval),
                    (runtime_state.codex_alive, runtime_state.codex_interval),
                )
                if alive and interval is not None
            ]
            progress_grace = max(5, min(active_intervals, default=runtime_state.summary_every))
            monitor_stalled = overdue_seconds > progress_grace

    return {
        "latest_summary_timestamp": latest,
        "latest_summary_display": latest_display,
        "latest_summary_text": latest_text,
        "latest_summary_is_stale": is_stale,
        "waiting_for_first_summary": waiting,
        "next_summary_seconds": next_seconds,
        "next_summary_text": next_text,
        "summary_overdue": overdue,
        "summary_overdue_seconds": overdue_seconds,
        "monitor_stalled": monitor_stalled,
    }


def runtime_status_text(runtime_state: GuiRuntimeState, language: str, fallback: str | None = None) -> str:
    labels = labels_for(language)
    if runtime_state.any_alive:
        return labels["running"]
    if fallback:
        return fallback
    return labels["idle"]


def load_gui_view_model_for_runtime(
    root: str | Path | None,
    *,
    process_filter: str = "",
    language: str = "zh",
    runtime_state: GuiRuntimeState | None = None,
    runtime_status: str | None = None,
    now: float | None = None,
    codex_storage_diagnostic: dict[str, Any] | None = None,
) -> dict[str, Any]:
    labels = labels_for(language)
    runtime_state = runtime_state or GuiRuntimeState()
    base = project_root(root)
    paths = read_only_log_paths(base)
    summary = read_last_jsonl_records(paths["summary"], 10, scan_all=False)
    alerts = read_last_jsonl_records(paths["alerts"], 10, scan_all=False)
    codex = read_last_jsonl_records(paths["codex_churn"], 10, scan_all=False)
    latest_summary = summary.records[-1] if summary.records else {}
    latest_codex = codex.records[-1] if codex.records else {}
    summary_status = build_summary_status(
        latest_summary_timestamp=latest_summary.get("timestamp"),
        latest_codex_timestamp=latest_codex.get("timestamp"),
        runtime_state=runtime_state,
        language=language,
        now=now,
    )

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
        "process_monitor_alive": runtime_state.process_alive,
        "codex_churn_alive": runtime_state.codex_alive,
        "started_at": runtime_state.started_at,
        "summary_every": runtime_state.summary_every,
        "summary_status": summary_status,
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
    if codex_storage_diagnostic is not None:
        raw_summary["codex_storage"] = codex_storage_diagnostic

    logical_groups = [
        row
        for row in _as_list(latest_summary.get("top_logical_groups_by_write_delta"))
        if isinstance(row, dict)
    ]
    logical_group = _first_dict(logical_groups)

    return {
        "root": str(base),
        "language": language,
        "labels": labels,
        "runtime_status": runtime_status or runtime_status_text(runtime_state, language),
        "runtime_lines": [
            labels["process_running"].format(state=labels["yes"] if runtime_state.process_alive else labels["no"]),
            labels["codex_running"].format(state=labels["yes"] if runtime_state.codex_alive else labels["no"]),
        ],
        "started_at_timestamp": runtime_state.started_at,
        "started_at_display": format_timestamp(runtime_state.started_at),
        "latest_summary_timestamp": summary_status["latest_summary_timestamp"],
        "latest_summary_display": summary_status["latest_summary_display"],
        "latest_summary_text": summary_status["latest_summary_text"],
        "latest_summary_is_stale": summary_status["latest_summary_is_stale"],
        "waiting_for_first_summary": summary_status["waiting_for_first_summary"],
        "next_summary_seconds": summary_status["next_summary_seconds"],
        "next_summary_text": summary_status["next_summary_text"],
        "summary_overdue": summary_status["summary_overdue"],
        "summary_overdue_seconds": summary_status["summary_overdue_seconds"],
        "monitor_stalled": summary_status["monitor_stalled"],
        "latest_codex_churn_timestamp": latest_codex.get("timestamp"),
        "latest_codex_churn_display": format_timestamp(latest_codex.get("timestamp")),
        "latest_sample_timestamp": latest_summary.get("timestamp") or latest_codex.get("timestamp"),
        "latest_sample_display": format_timestamp(latest_summary.get("timestamp") or latest_codex.get("timestamp")),
        "cards": {
            "top_write_delta": {
                "title": labels["card_window_writer"],
                "name": top_writer.get("display_name", "-"),
                "value": top_writer.get("window_write_label", "-"),
                "hint": labels["window_write"],
            },
            "top_write_rate": {
                "title": labels["card_write_rate"],
                "name": top_rate.get("display_name", "-"),
                "value": top_rate.get("write_rate_label", "-"),
                "hint": labels["write_rate"],
            },
            "top_rolling_total": {
                "title": labels["card_rolling_total"],
                "name": top_rolling.get("display_name", "-"),
                "value": top_rolling.get("rolling_total_label", "-"),
                "hint": labels["total_24h"],
            },
            "codex_db": {
                "title": labels["card_codex"],
                "name": codex_db.get("path", "-"),
                "value": format_mib(codex_db.get("size_mib")) if codex_db else "-",
                "hint": labels["codex_diagnostics"],
            },
            "logical_group": {
                "title": labels["logical_group_card"],
                "name": logical_group.get("logical_group_name", "-"),
                "value": f"{float(logical_group.get('write_delta_mib') or 0.0):.3f} MiB" if logical_group else "-",
                "hint": ", ".join(str(item) for item in _as_list(logical_group.get("grouping_evidence"))) if logical_group else "-",
            },
        },
        "process_table_columns": [
            labels["app_process"],
            labels["window_write"],
            labels["write_rate"],
            labels["total_24h"],
            labels["pid"],
        ],
        "process_rows": process_rows,
        "codex_rows": codex_rows,
        "codex_storage": codex_storage_diagnostic,
        "codex_storage_text": format_codex_storage_diagnostic(codex_storage_diagnostic, language),
        "alert_rows": alert_rows,
        "raw_summary": raw_summary,
        "raw_summary_text": json.dumps(raw_summary, indent=2, sort_keys=True, ensure_ascii=False),
    }


def format_codex_storage_diagnostic(diagnostic: dict[str, Any] | None, language: str = "zh") -> str:
    labels = labels_for(language)
    if diagnostic is None:
        return labels["empty"]
    logs = diagnostic["sqlite_logs"]
    sessions = diagnostic["sessions"]
    archived = diagnostic["archived_sessions"]
    top_targets = logs.get("top_targets") or []
    largest = sessions.get("largest_files") or []
    risk_hints = diagnostic.get("risk_hints") or []
    lines = [
        f"{labels['sqlite_logs']}: rows={logs.get('total_rows')} opened={logs.get('opened')} error={logs.get('error') or '-'}",
        f"{labels['recent_rows']}: {logs.get('recent_rows')}",
        f"{labels['trace_rows_per_second']}: {logs.get('trace_rows_per_second')}",
        f"{labels['estimated_log_bytes']}: {sum((logs.get('estimated_bytes_by_level') or {}).values())}",
        f"{labels['top_targets']}: "
        + (", ".join(f"{item.get('target')} ({item.get('row_count')})" for item in top_targets[:5]) or "-"),
        f"{labels['sessions_directory']}: {sessions.get('total_size_mib')} MiB",
        f"{labels['jsonl_files']}: {sessions.get('jsonl_file_count')}",
        f"{labels['largest_jsonl']}: "
        + (", ".join(f"{item.get('path')} ({item.get('size_mib')} MiB)" for item in largest[:3]) or "-"),
        f"{labels['archived_sessions']}: {archived.get('total_size_mib')} MiB / files={archived.get('file_count')}",
        f"{labels['risk_hints']}: "
        + (", ".join(str(item.get("kind")) for item in risk_hints) if risk_hints else "-"),
    ]
    return "\n".join(lines)


def refresh_codex_storage_diagnostic(
    base_path: Path | str | None = None,
    *,
    recent_window_seconds: int = 300,
) -> dict[str, Any]:
    return analyze_codex_storage(base_path, recent_window_seconds=recent_window_seconds)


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


def sort_process_rows(
    rows: list[dict[str, Any]],
    column: str,
    *,
    descending: bool,
) -> list[dict[str, Any]]:
    """Sort process-table rows by their raw values, never by formatted labels."""
    if column == "app_process":
        return sorted(rows, key=lambda row: str(row.get("display_name") or "").casefold(), reverse=descending)

    numeric_fields = {
        "window_write": "write_delta_mib",
        "write_rate": "write_rate_mib_per_second",
        "total_24h": "rolling_total_gib",
    }
    field = numeric_fields.get(column)
    if field is None:
        raise ValueError(f"unsupported process sort column: {column}")

    rows_by_name = sorted(rows, key=lambda row: str(row.get("display_name") or "").casefold())
    return sorted(rows_by_name, key=lambda row: float(row.get(field) or 0.0), reverse=descending)


def save_gui_summary(root: str | Path, snapshot: dict[str, Any], *, timestamp: str | None = None) -> Path:
    base = project_root(root)
    exports = base / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    stamp = timestamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    path = exports / f"gui_summary_{stamp}.json"
    path.write_text(json.dumps(snapshot, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8")
    return path
