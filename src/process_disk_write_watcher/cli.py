from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import signal
import sys
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from enum import StrEnum
from pathlib import Path
from types import FrameType
from typing import Any

from process_disk_write_watcher.backends import default_backend
from process_disk_write_watcher.backends.base import ProcessIoBackend
from process_disk_write_watcher.alerts import AlertConfig, AlertEngine
from process_disk_write_watcher.codex_churn import CodexChurnSampler
from process_disk_write_watcher.codex_storage import analyze_codex_storage
from process_disk_write_watcher.config import GIB, MIB, Stage1Config
from process_disk_write_watcher.formatting import bytes_per_second_to_mib_per_second, bytes_to_gib, bytes_to_mib
from process_disk_write_watcher.jsonl import append_jsonl, log_paths
from process_disk_write_watcher.logical_groups import logical_group_records
from process_disk_write_watcher.models import AppObservation, CodexFileSample
from process_disk_write_watcher.observation import RollingWriteWindow, observations_from_samples
from process_disk_write_watcher.paths import ensure_runtime_dirs, project_root
from process_disk_write_watcher.read_logs import read_last_jsonl_records, read_only_log_paths
from process_disk_write_watcher.runtime import clear_stop_request, create_stop_request, stop_requested
from process_disk_write_watcher.sampler import ProcessSampler


MIN_RUN_INTERVAL_SECONDS = 60.0
DEFAULT_CODEX_CHURN_INTERVAL_SECONDS = 300.0
DEFAULT_CODEX_CHURN_SUMMARY_SECONDS = 1800.0


class _WaitResult(StrEnum):
    INTERVAL_ELAPSED = "interval_elapsed"
    STOP_EVENT = "stop_event"
    STOP_FILE = "stop_file"
    DURATION_ELAPSED = "duration_elapsed"


def _sample_once(root: str | None) -> int:
    ensure_runtime_dirs(root)
    snapshot = ProcessSampler(default_backend(), expected_interval_seconds=1).sample()
    print(
        json.dumps(
            {
                "timestamp": snapshot.timestamp,
                "platform": snapshot.platform,
                "successful_count": snapshot.successful_count,
                "skipped_count": snapshot.skipped_count,
                "inaccessible_count": snapshot.inaccessible_count,
                "metadata": snapshot.metadata,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


@contextmanager
def _shutdown_signals(stop_event: threading.Event):
    previous_handlers: dict[int, signal.Handlers] = {}

    def request_stop(signum: int, _frame: FrameType | None) -> None:
        print(f"shutdown requested by signal {signum}", file=sys.stderr, flush=True)
        stop_event.set()

    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous_handlers[signum] = signal.getsignal(signum)
            signal.signal(signum, request_stop)
    try:
        yield
    finally:
        for signum, previous in previous_handlers.items():
            signal.signal(signum, previous)


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("value must be a positive integer") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be a positive integer")
    return parsed


def _positive_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("value must be a positive number of seconds") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be a positive number of seconds")
    return parsed


def _top_write_app_record(item: AppObservation) -> dict[str, object]:
    return {
        "app_key": item.app_key,
        "display_name": item.display_name,
        "pids": item.pids,
        "write_delta_bytes": item.write_delta,
        "write_delta_mib": bytes_to_mib(item.write_delta),
        "write_rate_bytes_per_second": item.write_rate_bytes_per_second,
        "write_rate_mib_per_second": bytes_per_second_to_mib_per_second(item.write_rate_bytes_per_second),
    }


def _top_rolling_app_record(item: AppObservation) -> dict[str, object]:
    return {
        "app_key": item.app_key,
        "display_name": item.display_name,
        "pids": item.pids,
        "rolling_total_bytes": item.rolling_total_bytes,
        "rolling_total_gib": bytes_to_gib(item.rolling_total_bytes),
    }


def _codex_file_record(sample: CodexFileSample) -> dict[str, object]:
    return {
        "path": str(sample.path),
        "exists": sample.exists,
        "size_bytes": sample.size_bytes,
        "size_mib": bytes_to_mib(sample.size_bytes),
        "size_delta_bytes": sample.size_delta,
        "size_delta_mib": bytes_to_mib(sample.size_delta),
        "observed_growth_total_bytes": sample.observed_growth_total_bytes,
        "observed_growth_total_mib": bytes_to_mib(sample.observed_growth_total_bytes),
        "observed_shrink_total_bytes": sample.observed_shrink_total_bytes,
        "observed_shrink_total_mib": bytes_to_mib(sample.observed_shrink_total_bytes),
        "net_change_bytes": sample.net_change_bytes,
        "net_change_mib": bytes_to_mib(sample.net_change_bytes),
        "mtime": sample.mtime,
        "same_size_mtime_change_count": sample.same_size_mtime_change_count,
    }


def _codex_churn_record(samples: tuple[CodexFileSample, ...]) -> dict[str, object]:
    timestamp = max((sample.timestamp for sample in samples), default=time.time())
    return {
        "timestamp": timestamp,
        "paths": [str(sample.path) for sample in samples],
        "files": [_codex_file_record(sample) for sample in samples],
    }


def _compact_process_summary(record: dict[str, Any]) -> dict[str, Any]:
    top_write_apps = record.get("top_apps_by_write_delta", [])
    top_rolling_apps = record.get("top_apps_by_rolling_total_bytes", [])
    if not isinstance(top_write_apps, list):
        top_write_apps = []
    if not isinstance(top_rolling_apps, list):
        top_rolling_apps = []
    return {
        "timestamp": record.get("timestamp"),
        "sample_count": record.get("sample_count"),
        "inaccessible_count": record.get("inaccessible_count"),
        "skipped_count": record.get("skipped_count"),
        "alert_count": record.get("alert_count"),
        "top_apps_by_write_delta": top_write_apps[:5],
        "top_apps_by_rolling_total_bytes": top_rolling_apps[:5],
    }


def _compact_codex_file(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "path": record.get("path"),
        "exists": record.get("exists"),
        "size_mib": record.get("size_mib"),
        "size_delta_mib": record.get("size_delta_mib"),
        "net_change_mib": record.get("net_change_mib"),
        "same_size_mtime_change_count": record.get("same_size_mtime_change_count"),
    }


def _compact_codex_churn(record: dict[str, Any]) -> dict[str, Any]:
    files = record.get("files", [])
    if not isinstance(files, list):
        files = []
    return {
        "timestamp": record.get("timestamp"),
        "files": [_compact_codex_file(item) for item in files if isinstance(item, dict)],
    }


def _latest_timestamp(records: list[dict[str, Any]]) -> Any:
    if not records:
        return None
    return records[-1].get("timestamp")


def _first_dict(value: Any) -> dict[str, Any]:
    if not isinstance(value, list):
        return {}
    for item in value:
        if isinstance(item, dict):
            return item
    return {}


def _read_status(root: str | Path | None) -> int:
    base = project_root(root)
    paths = read_only_log_paths(base)
    reads = {name: read_last_jsonl_records(path, 10) for name, path in paths.items()}
    latest_summary = reads["summary"].records[-1] if reads["summary"].records else {}
    latest_codex = reads["codex_churn"].records[-1] if reads["codex_churn"].records else {}
    latest_alert = reads["alerts"].records[-1] if reads["alerts"].records else {}
    top_writer = _first_dict(latest_summary.get("top_apps_by_write_delta"))
    top_rolling = _first_dict(latest_summary.get("top_apps_by_rolling_total_bytes"))
    latest_codex_files = latest_codex.get("files", [])
    if not isinstance(latest_codex_files, list):
        latest_codex_files = []

    output = {
        "root": str(base),
        "logs_dir_exists": (base / "logs").is_dir(),
        "summary_log_exists": paths["summary"].is_file(),
        "alerts_log_exists": paths["alerts"].is_file(),
        "codex_churn_log_exists": paths["codex_churn"].is_file(),
        "summary_log_size_bytes": paths["summary"].stat().st_size if paths["summary"].is_file() else None,
        "alerts_log_size_bytes": paths["alerts"].stat().st_size if paths["alerts"].is_file() else None,
        "codex_churn_log_size_bytes": paths["codex_churn"].stat().st_size
        if paths["codex_churn"].is_file()
        else None,
        "latest_summary_timestamp": _latest_timestamp(reads["summary"].records),
        "latest_codex_churn_timestamp": _latest_timestamp(reads["codex_churn"].records),
        "latest_alert_timestamp": latest_alert.get("timestamp"),
        "recent_alert_count": len(reads["alerts"].records),
        "latest_top_writer_display_name": top_writer.get("display_name"),
        "latest_top_writer_write_delta_mib": top_writer.get("write_delta_mib"),
        "latest_top_rolling_display_name": top_rolling.get("display_name"),
        "latest_top_rolling_total_gib": top_rolling.get("rolling_total_gib"),
        "latest_codex_files": [_compact_codex_file(item) for item in latest_codex_files if isinstance(item, dict)],
        "corrupt_line_counts": {name: result.corrupt_line_count for name, result in reads.items()},
    }
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0


def _read_summary(root: str | Path | None, *, limit: int, kind: str) -> int:
    paths = read_only_log_paths(root)
    read_process = kind in {"process", "all"}
    read_alerts = kind in {"alerts", "all"}
    read_codex = kind in {"codex", "all"}
    process = read_last_jsonl_records(paths["summary"], limit) if read_process else None
    alerts = read_last_jsonl_records(paths["alerts"], limit) if read_alerts else None
    codex = read_last_jsonl_records(paths["codex_churn"], limit) if read_codex else None

    output = {
        "recent_process_summaries": [
            _compact_process_summary(record) for record in (process.records if process is not None else [])
        ],
        "recent_alerts": alerts.records if alerts is not None else [],
        "recent_codex_churn": [
            _compact_codex_churn(record) for record in (codex.records if codex is not None else [])
        ],
        "corrupt_line_counts": {
            "summary": process.corrupt_line_count if process is not None else 0,
            "alerts": alerts.corrupt_line_count if alerts is not None else 0,
            "codex_churn": codex.corrupt_line_count if codex is not None else 0,
        },
    }
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0


def _codex_storage_summary(
    *,
    codex_base: Path | str | None,
    recent_window_seconds: int,
    json_output: bool,
) -> int:
    diagnostic = analyze_codex_storage(codex_base, recent_window_seconds=recent_window_seconds)
    if json_output:
        print(json.dumps(diagnostic, indent=2, sort_keys=True, ensure_ascii=False))
        return 0

    logs = diagnostic["sqlite_logs"]
    sessions = diagnostic["sessions"]
    archived = diagnostic["archived_sessions"]
    state_db = diagnostic["state_db"]
    print(f"Codex base: {diagnostic['base_path']}")
    print(
        "SQLite logs: "
        f"exists={logs['exists']} opened={logs['opened']} rows={logs['total_rows']} "
        f"recent_rows={logs['recent_rows']} trace_rows_per_second={logs['trace_rows_per_second']}"
    )
    print(
        "Sessions: "
        f"exists={sessions['exists']} jsonl_files={sessions['jsonl_file_count']} "
        f"size={sessions['total_size_mib']} MiB truncated={sessions['truncated']}"
    )
    print(
        "Archived sessions: "
        f"exists={archived['exists']} files={archived['file_count']} "
        f"size={archived['total_size_mib']} MiB truncated={archived['truncated']}"
    )
    print(
        "State DB: "
        f"exists={state_db['exists']} opened={state_db['opened']} "
        f"thread_spawn_edges={state_db['thread_spawn_edges_rows']}"
    )
    if diagnostic["risk_hints"]:
        print("Risk hints:")
        for hint in diagnostic["risk_hints"]:
            print(f"- {hint['kind']}: {hint['message']}")
    else:
        print("Risk hints: none")
    return 0


def _wait_for_reporting_interval(
    *,
    interval: float,
    root: str | Path | None,
    stop_event: threading.Event,
    started_monotonic: float,
    duration_seconds: float | None,
    now: Callable[[], float] = time.monotonic,
) -> _WaitResult:
    wait_started = now()
    while not stop_event.is_set():
        if stop_requested(root):
            clear_stop_request(root)
            return _WaitResult.STOP_FILE

        elapsed_total = now() - started_monotonic
        if duration_seconds is not None and elapsed_total >= duration_seconds:
            return _WaitResult.DURATION_ELAPSED

        remaining_interval = interval - (now() - wait_started)
        if remaining_interval <= 0:
            return _WaitResult.INTERVAL_ELAPSED

        wait_seconds = remaining_interval
        if duration_seconds is not None:
            wait_seconds = min(wait_seconds, duration_seconds - elapsed_total)
        if wait_seconds <= 0:
            return _WaitResult.DURATION_ELAPSED

        stop_event.wait(min(wait_seconds, 1.0))

    return _WaitResult.STOP_EVENT


def _run(
    interval: float,
    root: str | Path | None,
    *,
    max_samples: int | None = None,
    duration_seconds: float | None = None,
    respect_existing_stop_request: bool = False,
    backend_factory: Callable[[], ProcessIoBackend] = default_backend,
    stop_event: threading.Event | None = None,
    wait_for_interval: Callable[..., _WaitResult] = _wait_for_reporting_interval,
    stage1_config: Stage1Config | None = None,
    now: Callable[[], float] = time.monotonic,
) -> int:
    ensure_runtime_dirs(root)
    if not respect_existing_stop_request:
        clear_stop_request(root)

    config = stage1_config or Stage1Config(sample_interval_seconds=interval)
    active_stop_event = stop_event or threading.Event()
    emitted_samples = 0
    started = now()
    last_summary_at = started
    alert_count_since_summary = 0
    sampler = ProcessSampler(backend_factory(), expected_interval_seconds=interval)
    rolling_window = RollingWriteWindow(config.rolling_window_seconds)
    alert_engine = AlertEngine(
        AlertConfig(
            sustained_write_rate_bytes_per_second=config.sustained_write_threshold_bytes_per_second,
            sustained_duration_seconds=config.sustained_duration_seconds,
            rolling_total_threshold_bytes=config.rolling_total_threshold_bytes,
        )
    )
    paths = log_paths(root)

    try:
        with _shutdown_signals(active_stop_event):
            sampler.sample()
            while not active_stop_event.is_set():
                wait_result = wait_for_interval(
                    interval=interval,
                    root=root,
                    stop_event=active_stop_event,
                    started_monotonic=started,
                    duration_seconds=duration_seconds,
                    now=now,
                )
                if wait_result == _WaitResult.STOP_FILE:
                    print("shutdown requested by stop file", file=sys.stderr, flush=True)
                    active_stop_event.set()
                    break
                if wait_result == _WaitResult.STOP_EVENT:
                    break
                if wait_result == _WaitResult.DURATION_ELAPSED:
                    print("duration limit reached; stopping", file=sys.stderr, flush=True)
                    break

                snapshot = sampler.sample()
                observations = tuple(
                    rolling_window.add(observation) for observation in observations_from_samples(snapshot.samples)
                )
                alerts = alert_engine.evaluate(observations)
                for alert in alerts:
                    append_jsonl(paths["alerts"], asdict(alert))
                alert_count_since_summary += len(alerts)
                top_write_apps = sorted(observations, key=lambda item: item.write_delta, reverse=True)[:10]
                all_rolling_apps = tuple(rolling_window.totals(snapshot.timestamp))
                top_rolling_apps = sorted(
                    all_rolling_apps,
                    key=lambda item: item.rolling_total_bytes,
                    reverse=True,
                )[:10]
                top_logical_groups_by_write_delta = sorted(
                    logical_group_records(observations),
                    key=lambda item: item["write_delta_bytes"],
                    reverse=True,
                )[:10]
                top_logical_groups_by_rolling_total = sorted(
                    logical_group_records(all_rolling_apps),
                    key=lambda item: item["rolling_total_bytes"],
                    reverse=True,
                )[:10]
                print(
                    json.dumps(
                        {
                            "timestamp": snapshot.timestamp,
                            "platform": snapshot.platform,
                            "sample_count": snapshot.successful_count,
                            "top_write_apps": [
                                _top_write_app_record(item) for item in top_write_apps
                            ],
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                    flush=True,
                )
                emitted_samples += 1
                current_monotonic = now()
                if current_monotonic - last_summary_at >= config.summary_interval_seconds:
                    append_jsonl(
                        paths["summary"],
                        {
                            "timestamp": snapshot.timestamp,
                            "platform": snapshot.platform,
                            "sample_count": snapshot.successful_count,
                            "inaccessible_count": snapshot.inaccessible_count,
                            "skipped_count": snapshot.skipped_count,
                            "top_apps_by_write_delta": [
                                _top_write_app_record(item) for item in top_write_apps
                            ],
                            "top_apps_by_rolling_total_bytes": [
                                _top_rolling_app_record(item) for item in top_rolling_apps
                            ],
                            "top_logical_groups_by_write_delta": top_logical_groups_by_write_delta,
                            "top_logical_groups_by_rolling_total": top_logical_groups_by_rolling_total,
                            "alert_count": alert_count_since_summary,
                        },
                    )
                    last_summary_at = current_monotonic
                    alert_count_since_summary = 0
                if max_samples is not None and emitted_samples >= max_samples:
                    print("sample limit reached; stopping", file=sys.stderr, flush=True)
                    break
            if active_stop_event.is_set():
                print("run stopped cleanly", file=sys.stderr, flush=True)
            return 0
    except KeyboardInterrupt:
        active_stop_event.set()
        print("run stopped by keyboard interrupt", file=sys.stderr, flush=True)
        return 0


def _codex_churn_once(root: str | Path | None, paths: list[Path] | None = None) -> int:
    ensure_runtime_dirs(root)
    samples = CodexChurnSampler(paths).sample()
    print(
        json.dumps(
            [_codex_file_record(sample) for sample in samples],
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _codex_churn_run(
    interval: float,
    root: str | Path | None,
    *,
    summary_every: float = DEFAULT_CODEX_CHURN_SUMMARY_SECONDS,
    max_samples: int | None = None,
    duration_seconds: float | None = None,
    respect_existing_stop_request: bool = False,
    paths: list[Path] | None = None,
    sampler: CodexChurnSampler | None = None,
    stop_event: threading.Event | None = None,
    wait_for_interval: Callable[..., _WaitResult] = _wait_for_reporting_interval,
    now: Callable[[], float] = time.monotonic,
) -> int:
    ensure_runtime_dirs(root)
    if not respect_existing_stop_request:
        clear_stop_request(root)

    active_stop_event = stop_event or threading.Event()
    emitted_samples = 0
    started = now()
    last_summary_at = started
    churn_sampler = sampler or CodexChurnSampler(paths)
    paths_by_log_name = log_paths(root)

    try:
        with _shutdown_signals(active_stop_event):
            churn_sampler.sample()
            while not active_stop_event.is_set():
                wait_result = wait_for_interval(
                    interval=interval,
                    root=root,
                    stop_event=active_stop_event,
                    started_monotonic=started,
                    duration_seconds=duration_seconds,
                    now=now,
                )
                if wait_result == _WaitResult.STOP_FILE:
                    print("shutdown requested by stop file", file=sys.stderr, flush=True)
                    active_stop_event.set()
                    break
                if wait_result == _WaitResult.STOP_EVENT:
                    break
                if wait_result == _WaitResult.DURATION_ELAPSED:
                    print("duration limit reached; stopping", file=sys.stderr, flush=True)
                    break

                record = _codex_churn_record(churn_sampler.sample())
                print(json.dumps(record, ensure_ascii=False, sort_keys=True), flush=True)
                emitted_samples += 1

                current_monotonic = now()
                if current_monotonic - last_summary_at >= summary_every:
                    append_jsonl(paths_by_log_name["codex_churn"], record)
                    last_summary_at = current_monotonic

                if max_samples is not None and emitted_samples >= max_samples:
                    print("sample limit reached; stopping", file=sys.stderr, flush=True)
                    break
            if active_stop_event.is_set():
                print("codex churn run stopped cleanly", file=sys.stderr, flush=True)
            return 0
    except KeyboardInterrupt:
        active_stop_event.set()
        print("codex churn run stopped by keyboard interrupt", file=sys.stderr, flush=True)
        return 0


def _stop(root: str | None) -> int:
    path = create_stop_request(root)
    print(f"stop requested: {path}")
    return 0


def _run_interval(value: str) -> float:
    try:
        interval = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("interval must be a number of seconds") from exc
    if interval <= 0:
        raise argparse.ArgumentTypeError("interval must be positive")
    if interval < MIN_RUN_INTERVAL_SECONDS:
        raise argparse.ArgumentTypeError(
            f"normal mode interval must be at least {MIN_RUN_INTERVAL_SECONDS:g} seconds"
        )
    return interval


def _path(value: str) -> Path:
    return Path(value).expanduser()


def _mib_per_second(value: str) -> float:
    return _positive_float(value) * MIB


def _minutes(value: str) -> float:
    return _positive_float(value) * 60


def _gib(value: str) -> float:
    return _positive_float(value) * GIB


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="process_disk_write_watcher")
    parser.add_argument("--root", help="Project root for runtime state, logs, and exports.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("sample-once")
    run = subparsers.add_parser("run")
    run.add_argument("--interval", type=_run_interval, default=300.0)
    run.add_argument("--summary-every", type=_positive_float, default=1800.0)
    run.add_argument("--sustained-mib-per-sec", type=_mib_per_second, default=1.0 * MIB)
    run.add_argument("--sustained-minutes", type=_minutes, default=30.0 * 60)
    run.add_argument("--rolling-gib", type=_gib, default=20.0 * GIB)
    run.add_argument("--max-samples", type=_positive_int)
    run.add_argument("--duration-seconds", type=_positive_float)
    run.add_argument(
        "--respect-existing-stop-request",
        action="store_true",
        help="Exit immediately if a stop request already exists for this root.",
    )
    codex_once = subparsers.add_parser("codex-churn-once")
    codex_once.add_argument("--path", action="append", type=_path)
    codex_run = subparsers.add_parser("codex-churn-run")
    codex_run.add_argument("--interval", type=_run_interval, default=DEFAULT_CODEX_CHURN_INTERVAL_SECONDS)
    codex_run.add_argument("--summary-every", type=_positive_float, default=DEFAULT_CODEX_CHURN_SUMMARY_SECONDS)
    codex_run.add_argument("--max-samples", type=_positive_int)
    codex_run.add_argument("--duration-seconds", type=_positive_float)
    codex_run.add_argument(
        "--respect-existing-stop-request",
        action="store_true",
        help="Exit immediately if a stop request already exists for this root.",
    )
    codex_run.add_argument("--path", action="append", type=_path)
    subparsers.add_parser("status")
    read_summary = subparsers.add_parser("read-summary")
    read_summary.add_argument("--limit", type=_positive_int, default=5)
    read_summary.add_argument("--kind", choices=("process", "alerts", "codex", "all"), default="all")
    codex_storage = subparsers.add_parser("codex-storage-summary")
    codex_storage.add_argument("--codex-base", type=_path)
    codex_storage.add_argument("--recent-window-seconds", type=_positive_int, default=300)
    codex_storage.add_argument("--json", action="store_true")
    subparsers.add_parser("stop")
    return parser


def _validate_run_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if args.command in {"run", "codex-churn-run"} and args.summary_every < args.interval:
        parser.error("--summary-every must be greater than or equal to --interval")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _validate_run_args(parser, args)
    if args.command == "sample-once":
        return _sample_once(args.root)
    if args.command == "run":
        return _run(
            args.interval,
            args.root,
            max_samples=args.max_samples,
            duration_seconds=args.duration_seconds,
            respect_existing_stop_request=args.respect_existing_stop_request,
            stage1_config=Stage1Config(
                sample_interval_seconds=args.interval,
                summary_interval_seconds=args.summary_every,
                sustained_write_threshold_bytes_per_second=args.sustained_mib_per_sec,
                sustained_duration_seconds=args.sustained_minutes,
                rolling_total_threshold_bytes=args.rolling_gib,
            ),
        )
    if args.command == "codex-churn-once":
        return _codex_churn_once(args.root, args.path)
    if args.command == "codex-churn-run":
        return _codex_churn_run(
            args.interval,
            args.root,
            summary_every=args.summary_every,
            max_samples=args.max_samples,
            duration_seconds=args.duration_seconds,
            respect_existing_stop_request=args.respect_existing_stop_request,
            paths=args.path,
        )
    if args.command == "status":
        return _read_status(args.root)
    if args.command == "read-summary":
        return _read_summary(args.root, limit=args.limit, kind=args.kind)
    if args.command == "codex-storage-summary":
        return _codex_storage_summary(
            codex_base=args.codex_base,
            recent_window_seconds=args.recent_window_seconds,
            json_output=args.json,
        )
    if args.command == "stop":
        return _stop(args.root)
    raise ValueError(f"Unknown command: {args.command}")
