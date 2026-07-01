from __future__ import annotations

import argparse
import json
import time

from process_disk_write_watcher.backends import default_backend
from process_disk_write_watcher.codex_churn import CodexChurnSampler
from process_disk_write_watcher.paths import ensure_runtime_dirs
from process_disk_write_watcher.sampler import ProcessSampler, aggregate_by_app


MIN_RUN_INTERVAL_SECONDS = 60.0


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


def _run(interval: float, root: str | None) -> int:
    ensure_runtime_dirs(root)
    sampler = ProcessSampler(default_backend(), expected_interval_seconds=interval)
    sampler.sample()
    while True:
        time.sleep(interval)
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
    subparsers.add_parser("codex-churn-once")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "sample-once":
        return _sample_once(args.root)
    if args.command == "run":
        return _run(args.interval, args.root)
    if args.command == "codex-churn-once":
        return _codex_churn_once(args.root)
    raise ValueError(f"Unknown command: {args.command}")
