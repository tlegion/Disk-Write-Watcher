# Disk Write Watcher

Disk Write Watcher is a Mac-first, cross-platform Python foundation for a low-overhead process-level disk write monitor. It samples cumulative per-process I/O counters, converts them to deltas in shared core logic, aggregates process activity by app, and evaluates basic write-volume alerts.

This project intentionally avoids ETW, `fs_usage` tracing, databases, daemon/service installers, and heavyweight packaging. Runtime state, logs, and exports default to project-local directories: `state/`, `logs/`, and `exports/`.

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
python -m process_disk_write_watcher --root . run --interval 60 --summary-every 60 --max-samples 2
python -m process_disk_write_watcher --root . run --interval 300 --summary-every 1800
python -m process_disk_write_watcher --root . codex-churn-once
python -m process_disk_write_watcher --root . codex-churn-run --interval 60 --summary-every 60 --max-samples 2
python -m process_disk_write_watcher --root . status
python -m process_disk_write_watcher --root . read-summary
python -m process_disk_write_watcher --root . read-summary --kind codex --limit 10
python -m process_disk_write_watcher --root . codex-storage-summary
python -m process_disk_write_watcher --root . codex-storage-summary --json
python -m process_disk_write_watcher --root . stop
.venv/bin/python -m process_disk_write_watcher.gui --root .
```

`--root` controls where `state/`, `logs/`, and `exports/` are created. If omitted, the tool walks upward from the package/current location to find `pyproject.toml`. `run --interval` defaults to 300 seconds and must be at least 60 seconds in normal mode. For safe smoke testing, use `--max-samples` or `--duration-seconds` so the process exits on its own.

`sample-once` prints a structured process snapshot summary. `run` performs repeated samples and reports process/app deltas. `stop` creates `state/stop.request` under the selected project root; all running monitors observe the shared request and exit cleanly. The request remains until the next normal start clears it, so process and Codex monitors cannot race to consume it. Ctrl+C and SIGTERM should also stop safe run modes cleanly.

## Stage 1 Observation

`run` keeps persistent output deliberately small:

- `logs/summary.jsonl` receives one bounded summary every `--summary-every` seconds.
- `logs/alerts.jsonl` receives alert events immediately when thresholds are crossed.
- Detailed per-process samples are not written to disk by default.

Default alert thresholds are:

- sustained write rate: `--sustained-mib-per-sec 1`
- sustained duration: `--sustained-minutes 30`
- rolling total: `--rolling-gib 20` over 24 hours

Stdout and summary records include raw byte fields plus readable companions. Recent write entries include `write_delta_bytes`, `write_delta_mib`, `write_rate_bytes_per_second`, and `write_rate_mib_per_second`. Rolling-total summary entries include `rolling_total_bytes` and `rolling_total_gib`. Alert JSONL records keep raw `observed_value` and `threshold` values and add readable MiB/sec or GiB metadata where it applies.

Summary records include top apps by recent write delta and rolling 24h total, capped to 10 entries each. App-level alerting uses aggregated multi-process app activity, while PID-level samples remain the source data. Summary records also include optional derived logical groups such as Codex / ChatGPT so helper processes can be read together without replacing the original app rows.

## Read-Only Status

Use `status` and `read-summary` to inspect existing project-local JSONL logs without tailing files manually:

```bash
.venv/bin/python -m process_disk_write_watcher --root . status
.venv/bin/python -m process_disk_write_watcher --root . read-summary
.venv/bin/python -m process_disk_write_watcher --root . read-summary --kind codex --limit 10
```

These commands only read existing `logs/summary.jsonl`, `logs/alerts.jsonl`, and `logs/codex_churn.jsonl` under the selected `--root`. They do not create `state/`, `logs/`, or `exports/`; do not modify `state/stop.request`; do not sample processes; and do not stat monitored Codex files.

`status` prints a compact JSON object with log existence, log sizes, latest timestamps, recent alert count, latest top writer/rolling-total app, compact latest Codex file churn fields, and corrupt JSONL line counts.

`read-summary` prints recent reduced records from Stage 1 process summaries, alerts, and Stage 2 Codex churn. It accepts `--limit N` with a positive integer defaulting to 5, and `--kind process|alerts|codex|all` to filter the output.

## GUI

Launch the first tkinter/ttk GUI with:

```bash
.venv/bin/python -m process_disk_write_watcher.gui --root .
```

The GUI opens a local dashboard with status, metric cards, monitor controls, process ranking, Codex diagnostics, alerts, and a raw JSON summary view. Refresh and auto-refresh are read-only: they only read existing project-local `logs/*.jsonl` files, do not sample processes, do not stat monitored Codex files, and do not create `state/`, `logs/`, or `exports/` if they are missing.

In the process ranking table, click the App/Process, Window Write, Write Rate, or 24h Total heading to sort that column. Clicking the same heading again reverses the order; numeric columns start descending, while App/Process starts alphabetically ascending. The selected ordering remains active across refreshes.

Clicking `启动监控` starts safe CLI subprocesses with the current Python executable and the selected intervals:

- process monitor: `python -m process_disk_write_watcher --root <root> run --interval <selected> --summary-every <selected>`
- Codex churn monitor: `python -m process_disk_write_watcher --root <root> codex-churn-run --interval <selected> --summary-every <selected>`

Subprocess stdout/stderr goes to `logs/gui/`. The GUI creates one run log per subprocess start and prunes only GUI-created run logs, keeping the latest 10 per kind. Clicking `停止` uses the existing `state/stop.request` stop mechanism and waits for GUI-started subprocesses to exit; this iteration does not use broad process killing.

Clicking `保存当前摘要` writes a user-requested snapshot to `exports/gui_summary_<timestamp>.json`. The GUI creates `exports/` only for this explicit export action.

The Codex diagnostics tab has a separate manual refresh button. It may inspect local Codex metadata using safe aggregate-only methods: file stat metadata, read-only SQLite schema/count/sum/group queries, and JSONL filename/size/mtime summaries. It does not read session JSONL contents, dump log rows, export raw Codex logs, or modify Codex files.

Current limitation: this is the first GUI iteration. The implementation stays cross-platform and standard-library-only; macOS is validated first, and Windows UI smoke testing is still pending.

## Codex Storage Diagnostics

`codex-storage-summary` prints safe local Codex metadata diagnostics:

```bash
.venv/bin/python -m process_disk_write_watcher --root . codex-storage-summary
.venv/bin/python -m process_disk_write_watcher --root . codex-storage-summary --json
.venv/bin/python -m process_disk_write_watcher --root . codex-storage-summary --codex-base /path/to/.codex
```

The command defaults to `<home>/.codex` and can be pointed at another base for tests. It opens SQLite databases read-only, detects schemas defensively, aggregates counts and sums only when safe columns exist, and summarizes `sessions/` and `archived_sessions/` by file metadata only. It does not create project runtime directories, read JSONL contents, dump message bodies, delete files, or vacuum databases.

## Stage 2 Codex Churn

`codex-churn-once` samples default Codex SQLite log file sizes and mtimes once. `codex-churn-run` repeats that safe stat-only sample loop with the same stop file, SIGINT/SIGTERM, `--max-samples`, and `--duration-seconds` behavior as Stage 1 `run`.

```bash
python -m process_disk_write_watcher --root . codex-churn-once
python -m process_disk_write_watcher --root . codex-churn-run --interval 60 --summary-every 60 --max-samples 2
python -m process_disk_write_watcher --root . codex-churn-run --path ./logs_2.sqlite --path ./logs_2.sqlite-wal
```

If `--path` is supplied, Stage 2 monitors exactly those paths. Missing files are reported with `exists=false` and are not created. If `--path` is omitted, Stage 2 uses the default Codex log paths. Stage 2 only stats file size and mtime; it does not read Codex log contents.

`codex-churn-run` writes bounded summary records to `logs/codex_churn.jsonl` every `--summary-every` seconds. Each file entry includes raw byte counts plus readable MiB fields for size, delta, cumulative growth, cumulative shrink, and net change.

## Windows Boundary

The Windows backend is present and import-safe on macOS. Its real collection path is designed to use `psutil` on Windows, especially `Process.io_counters()` for cumulative read/write bytes. Windows smoke testing is intentionally deferred until a Windows host is available.
