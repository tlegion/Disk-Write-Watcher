from __future__ import annotations

import argparse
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

from process_disk_write_watcher.backends import default_backend
from process_disk_write_watcher.backends.base import ProcessIoBackend
from process_disk_write_watcher.codex_churn import CodexChurnSampler
from process_disk_write_watcher.paths import ensure_runtime_dirs
from process_disk_write_watcher.runtime import clear_stop_request, create_stop_request, stop_requested
from process_disk_write_watcher.sampler import ProcessSampler, aggregate_by_app


MIN_RUN_INTERVAL_SECONDS = 60.0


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
) -> int:
    ensure_runtime_dirs(root)
    if not respect_existing_stop_request:
        clear_stop_request(root)

    active_stop_event = stop_event or threading.Event()
    emitted_samples = 0
    started = time.monotonic()
    sampler = ProcessSampler(backend_factory(), expected_interval_seconds=interval)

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
                aggregates = aggregate_by_app(snapshot.samples)
                top = sorted(aggregates.values(), key=lambda item: item.write_delta, reverse=True)[:10]
                print(
                    json.dumps(
                        {
                            "timestamp": snapshot.timestamp,
                            "platform": snapshot.platform,
                            "sample_count": snapshot.successful_count,
                            "top_write_apps": [
                                {"app_key": item.app_key, "write_delta": item.write_delta, "pids": item.pids}
                                for item in top
                            ],
                        },
                        sort_keys=True,
                    ),
                    flush=True,
                )
                emitted_samples += 1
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


def _codex_churn_once(root: str | None) -> int:
    ensure_runtime_dirs(root)
    samples = CodexChurnSampler().sample()
    print(
        json.dumps(
            [
                {
                    "path": str(sample.path),
                    "exists": sample.exists,
                    "size_bytes": sample.size_bytes,
                    "size_delta": sample.size_delta,
                    "observed_growth_total_bytes": sample.observed_growth_total_bytes,
                    "observed_shrink_total_bytes": sample.observed_shrink_total_bytes,
                    "net_change_bytes": sample.net_change_bytes,
                    "mtime": sample.mtime,
                    "same_size_mtime_change_count": sample.same_size_mtime_change_count,
                }
                for sample in samples
            ],
            indent=2,
            sort_keys=True,
        )
    )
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="process_disk_write_watcher")
    parser.add_argument("--root", help="Project root for runtime state, logs, and exports.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("sample-once")
    run = subparsers.add_parser("run")
    run.add_argument("--interval", type=_run_interval, default=300.0)
    run.add_argument("--max-samples", type=_positive_int)
    run.add_argument("--duration-seconds", type=_positive_float)
    run.add_argument(
        "--respect-existing-stop-request",
        action="store_true",
        help="Exit immediately if a stop request already exists for this root.",
    )
    subparsers.add_parser("codex-churn-once")
    subparsers.add_parser("stop")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "sample-once":
        return _sample_once(args.root)
    if args.command == "run":
        return _run(
            args.interval,
            args.root,
            max_samples=args.max_samples,
            duration_seconds=args.duration_seconds,
            respect_existing_stop_request=args.respect_existing_stop_request,
        )
    if args.command == "codex-churn-once":
        return _codex_churn_once(args.root)
    if args.command == "stop":
        return _stop(args.root)
    raise ValueError(f"Unknown command: {args.command}")
