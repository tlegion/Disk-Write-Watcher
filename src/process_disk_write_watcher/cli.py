from __future__ import annotations

import argparse
import json
import time

from process_disk_write_watcher.backends import default_backend
from process_disk_write_watcher.codex_churn import CodexChurnSampler
from process_disk_write_watcher.paths import ensure_runtime_dirs
from process_disk_write_watcher.sampler import ProcessSampler, aggregate_by_app


def _sample_once() -> int:
    ensure_runtime_dirs()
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


def _run(interval: float) -> int:
    ensure_runtime_dirs()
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


def _codex_churn_once() -> int:
    ensure_runtime_dirs()
    samples = CodexChurnSampler().sample()
    print(
        json.dumps(
            [
                {
                    "path": str(sample.path),
                    "exists": sample.exists,
                    "size_bytes": sample.size_bytes,
                    "size_delta": sample.size_delta,
                    "observed_positive_growth": sample.observed_positive_growth,
                    "observed_shrink_or_truncate": sample.observed_shrink_or_truncate,
                    "net_change": sample.net_change,
                    "mtime": sample.mtime,
                    "same_size_mtime_changed": sample.same_size_mtime_changed,
                }
                for sample in samples
            ],
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="process_disk_write_watcher")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("sample-once")
    run = subparsers.add_parser("run")
    run.add_argument("--interval", type=float, default=300.0)
    subparsers.add_parser("codex-churn-once")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "sample-once":
        return _sample_once()
    if args.command == "run":
        return _run(args.interval)
    if args.command == "codex-churn-once":
        return _codex_churn_once()
    raise ValueError(f"Unknown command: {args.command}")
