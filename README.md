# Disk Write Watcher

Disk Write Watcher is a Mac-first, cross-platform Python foundation for a low-overhead process-level disk write monitor. It samples cumulative per-process I/O counters, converts them to deltas in shared core logic, aggregates process activity by app, and evaluates basic write-volume alerts.

This round intentionally avoids a GUI, ETW, `fs_usage` tracing, databases, and heavyweight packaging. Runtime state, logs, and exports default to project-local directories: `state/`, `logs/`, and `exports/`.

## Current State

- macOS has the first real backend, using `ctypes` calls into `libproc` where available.
- Windows has an import-safe backend boundary designed around `psutil.Process(pid).io_counters()`.
- Shared data models, gap handling, aggregation, alert rules, path handling, and Codex log churn sampling are platform-neutral.
- Permission-denied or inaccessible processes are counted as skipped and do not fail a sample.

## Install

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

On Windows, `psutil` is installed automatically by the package metadata. On macOS, installation stays lightweight and does not install `psutil` unless you ask for the optional extra:

```bash
python -m pip install -e ".[dev,psutil]"
```

## Test

```bash
python -m compileall src tests
python -m pytest
```

## CLI

```bash
python -m process_disk_write_watcher --root . sample-once
python -m process_disk_write_watcher --root . run --interval 60 --max-samples 2
python -m process_disk_write_watcher --root . run --interval 300 --summary-every 1800
python -m process_disk_write_watcher --root . codex-churn-once
python -m process_disk_write_watcher --root . stop
```

`--root` controls where `state/`, `logs/`, and `exports/` are created. If omitted, the tool walks upward from the package/current location to find `pyproject.toml`. `run --interval` defaults to 300 seconds and must be at least 60 seconds in normal mode. For safe smoke testing, use `--max-samples` or `--duration-seconds` so the process exits on its own.

`sample-once` prints a structured process snapshot summary. `run` performs repeated samples and reports process/app deltas. `stop` creates `state/stop.request` under the selected project root; a running monitor consumes that file and exits cleanly. Ctrl+C and SIGTERM should also stop `run` cleanly. `codex-churn-once` samples Codex SQLite log file sizes and mtimes only; it does not read file contents.

## Stage 1 Observation

`run` keeps persistent output deliberately small:

- `logs/summary.jsonl` receives one bounded summary every `--summary-every` seconds.
- `logs/alerts.jsonl` receives alert events immediately when thresholds are crossed.
- Detailed per-process samples are not written to disk by default.

Default alert thresholds are:

- sustained write rate: `--sustained-mib-per-sec 1`
- sustained duration: `--sustained-minutes 30`
- rolling total: `--rolling-gib 20` over 24 hours

Summary records include top apps by recent write delta and rolling 24h total, capped to 10 entries each. App-level alerting uses aggregated multi-process app activity, while PID-level samples remain the source data.

## Windows Boundary

The Windows backend is present and import-safe on macOS. Its real collection path is designed to use `psutil` on Windows, especially `Process.io_counters()` for cumulative read/write bytes. Windows smoke testing is intentionally deferred until a Windows host is available.
