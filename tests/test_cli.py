from __future__ import annotations

import json
import threading

import pytest

from process_disk_write_watcher.backends.fake import FakeBackend
from process_disk_write_watcher.cli import (
    _WaitResult,
    _codex_churn_run,
    _run,
    _stop,
    _wait_for_reporting_interval,
    build_parser,
    main,
)
from process_disk_write_watcher.config import Stage1Config
from process_disk_write_watcher.runtime import create_stop_request, stop_request_path


def _fake_backend(sample_count: int = 4) -> FakeBackend:
    return FakeBackend.from_rows(
        [
            [
                {
                    "timestamp": index,
                    "pid": 10,
                    "create_time": 100.0,
                    "process_name": "writer",
                    "write_bytes_total": index * 10,
                }
            ]
            for index in range(sample_count)
        ]
    )


def _fake_backend_from_rows(rows_by_snapshot) -> FakeBackend:
    return FakeBackend.from_rows(rows_by_snapshot)


def _write_jsonl(path, records) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for record in records:
            if isinstance(record, str):
                handle.write(record)
            else:
                handle.write(json.dumps(record))
            handle.write("\n")


def test_cli_accepts_root_before_command() -> None:
    args = build_parser().parse_args(["--root", ".", "sample-once"])

    assert args.root == "."
    assert args.command == "sample-once"


def test_cli_run_interval_defaults_to_300() -> None:
    args = build_parser().parse_args(["run"])

    assert args.interval == 300.0


@pytest.mark.parametrize("value", ["0", "-1", "59.9"])
def test_cli_run_interval_rejects_invalid_values(value: str) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["run", "--interval", value])


def test_cli_run_interval_accepts_minimum() -> None:
    args = build_parser().parse_args(["run", "--interval", "60"])

    assert args.interval == 60.0


def test_cli_accepts_status_and_read_summary_commands() -> None:
    status_args = build_parser().parse_args(["--root", ".", "status"])
    summary_args = build_parser().parse_args(["--root", ".", "read-summary", "--kind", "codex", "--limit", "10"])

    assert status_args.command == "status"
    assert summary_args.command == "read-summary"
    assert summary_args.kind == "codex"
    assert summary_args.limit == 10


def test_cli_run_max_samples_is_parsed() -> None:
    args = build_parser().parse_args(["run", "--max-samples", "2"])

    assert args.max_samples == 2


@pytest.mark.parametrize("value", ["0", "-1", "abc"])
def test_cli_run_max_samples_rejects_invalid_values(value: str) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["run", "--max-samples", value])


@pytest.mark.parametrize("value", ["0", "-1", "abc"])
def test_cli_run_duration_seconds_rejects_invalid_values(value: str) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["run", "--duration-seconds", value])


@pytest.mark.parametrize("value", ["0", "-1", "abc"])
def test_cli_read_summary_limit_rejects_invalid_values(value: str) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["read-summary", "--limit", value])


def test_cli_rejects_summary_every_lower_than_interval() -> None:
    with pytest.raises(SystemExit):
        main(["run", "--interval", "60", "--summary-every", "30", "--max-samples", "1"])


def test_run_max_samples_exits_without_ctrl_c(tmp_path, capsys) -> None:
    wait_calls = 0

    def fake_wait(**_kwargs) -> _WaitResult:
        nonlocal wait_calls
        wait_calls += 1
        return _WaitResult.INTERVAL_ELAPSED

    result = _run(
        60,
        tmp_path,
        max_samples=2,
        backend_factory=lambda: _fake_backend(),
        wait_for_interval=fake_wait,
    )

    output = capsys.readouterr()
    assert result == 0
    assert wait_calls == 2
    assert output.out.count('"top_write_apps"') == 2
    assert "sample limit reached" in output.err


def test_run_stdout_includes_readable_write_fields_and_raw_bytes(tmp_path, capsys) -> None:
    result = _run(
        60,
        tmp_path,
        max_samples=1,
        backend_factory=lambda: _fake_backend(),
        wait_for_interval=lambda **_kwargs: _WaitResult.INTERVAL_ELAPSED,
    )

    output = capsys.readouterr()
    record = json.loads(output.out.splitlines()[0])
    top_app = record["top_write_apps"][0]
    assert result == 0
    assert top_app["app_key"] == "writer"
    assert top_app["display_name"] == "writer"
    assert top_app["pids"] == [10]
    assert top_app["write_delta_bytes"] == 10
    assert top_app["write_delta_mib"] == 0.0
    assert top_app["write_rate_bytes_per_second"] > 0
    assert "write_rate_mib_per_second" in top_app


def test_run_does_not_emit_before_interval_elapsed(tmp_path, capsys) -> None:
    result = _run(
        60,
        tmp_path,
        duration_seconds=1,
        backend_factory=lambda: _fake_backend(),
        wait_for_interval=lambda **_kwargs: _WaitResult.DURATION_ELAPSED,
    )

    output = capsys.readouterr()
    assert result == 0
    assert '"top_write_apps"' not in output.out
    assert "duration limit reached" in output.err


def test_run_max_samples_does_not_bypass_interval_waiting(tmp_path, capsys) -> None:
    wait_results = [_WaitResult.INTERVAL_ELAPSED, _WaitResult.INTERVAL_ELAPSED]

    def fake_wait(**_kwargs) -> _WaitResult:
        return wait_results.pop(0)

    result = _run(
        60,
        tmp_path,
        max_samples=2,
        backend_factory=lambda: _fake_backend(),
        wait_for_interval=fake_wait,
    )

    output = capsys.readouterr()
    assert result == 0
    assert wait_results == []
    assert output.out.count('"top_write_apps"') == 2


def test_stop_command_creates_stop_request_under_root(tmp_path, capsys) -> None:
    result = _stop(str(tmp_path))

    output = capsys.readouterr()
    expected = tmp_path / "state" / "stop.request"
    assert result == 0
    assert expected.is_file()
    assert str(expected) in output.out


def test_run_observes_existing_stop_request_and_exits(tmp_path, capsys) -> None:
    path = stop_request_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("stop\n", encoding="utf-8")

    result = _run(
        60,
        tmp_path,
        respect_existing_stop_request=True,
        backend_factory=lambda: _fake_backend(),
    )

    output = capsys.readouterr()
    assert result == 0
    assert path.exists()
    assert "shutdown requested by stop file" in output.err


def test_wait_observes_stop_request_created_during_wait(tmp_path) -> None:
    class StopDuringWait:
        def __init__(self) -> None:
            self.waits = 0

        def is_set(self) -> bool:
            return False

        def wait(self, _seconds: float) -> bool:
            self.waits += 1
            create_stop_request(tmp_path)
            return False

    stop_event = StopDuringWait()

    result = _wait_for_reporting_interval(
        interval=60,
        root=tmp_path,
        stop_event=stop_event,  # type: ignore[arg-type]
        started_monotonic=0,
        duration_seconds=None,
        now=lambda: 0,
    )

    assert result == _WaitResult.STOP_FILE
    assert stop_event.waits == 1
    assert stop_request_path(tmp_path).exists()


def test_one_stop_request_is_visible_to_both_monitor_waiters(tmp_path) -> None:
    create_stop_request(tmp_path)

    results = [
        _wait_for_reporting_interval(
            interval=60,
            root=tmp_path,
            stop_event=threading.Event(),
            started_monotonic=0,
            duration_seconds=1,
            now=lambda: 1,
        )
        for _ in range(2)
    ]

    assert results == [_WaitResult.STOP_FILE, _WaitResult.STOP_FILE]
    assert stop_request_path(tmp_path).exists()


def test_wait_duration_limit_can_end_run_during_wait(tmp_path) -> None:
    clock = {"now": 0.0}

    class DurationDuringWait:
        def is_set(self) -> bool:
            return False

        def wait(self, _seconds: float) -> bool:
            clock["now"] = 11.0
            return False

    result = _wait_for_reporting_interval(
        interval=60,
        root=tmp_path,
        stop_event=DurationDuringWait(),  # type: ignore[arg-type]
        started_monotonic=0,
        duration_seconds=10,
        now=lambda: clock["now"],
    )

    assert result == _WaitResult.DURATION_ELAPSED


def test_run_clears_stale_stop_request_by_default(tmp_path) -> None:
    path = stop_request_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("stop\n", encoding="utf-8")

    result = _run(
        60,
        tmp_path,
        max_samples=1,
        backend_factory=lambda: _fake_backend(),
        wait_for_interval=lambda **_kwargs: _WaitResult.INTERVAL_ELAPSED,
    )

    assert result == 0
    assert not path.exists()


def test_run_writes_runtime_files_only_under_explicit_root(tmp_path, monkeypatch) -> None:
    explicit_root = tmp_path / "root"
    arbitrary_cwd = tmp_path / "cwd"
    explicit_root.mkdir()
    arbitrary_cwd.mkdir()
    monkeypatch.chdir(arbitrary_cwd)

    result = _run(
        60,
        explicit_root,
        max_samples=1,
        backend_factory=lambda: _fake_backend(),
        wait_for_interval=lambda **_kwargs: _WaitResult.INTERVAL_ELAPSED,
    )

    assert result == 0
    assert (explicit_root / "state").is_dir()
    assert (explicit_root / "logs").is_dir()
    assert (explicit_root / "exports").is_dir()
    assert not (arbitrary_cwd / "state").exists()


def test_summary_jsonl_writes_only_when_summary_interval_elapses(tmp_path) -> None:
    clock = {"now": 0.0}

    def fake_wait(**_kwargs) -> _WaitResult:
        clock["now"] += 30.0
        return _WaitResult.INTERVAL_ELAPSED

    result = _run(
        60,
        tmp_path,
        max_samples=2,
        backend_factory=lambda: _fake_backend(),
        wait_for_interval=fake_wait,
        now=lambda: clock["now"],
        stage1_config=Stage1Config(sample_interval_seconds=60, summary_interval_seconds=60),
    )

    summary_path = tmp_path / "logs" / "summary.jsonl"
    lines = summary_path.read_text(encoding="utf-8").splitlines()
    assert result == 0
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert len(record["top_apps_by_write_delta"]) <= 10
    assert len(record["top_apps_by_rolling_total_bytes"]) <= 10
    top_write = record["top_apps_by_write_delta"][0]
    top_rolling = record["top_apps_by_rolling_total_bytes"][0]
    assert top_write["write_delta_bytes"] == 10
    assert "write_delta_mib" in top_write
    assert "write_rate_mib_per_second" in top_write
    assert top_rolling["rolling_total_bytes"] == 20
    assert "rolling_total_gib" in top_rolling


def test_summary_rolling_top_includes_app_not_in_current_sample(tmp_path) -> None:
    clock = {"now": 0.0}

    def fake_wait(**_kwargs) -> _WaitResult:
        clock["now"] += 60.0
        return _WaitResult.INTERVAL_ELAPSED

    backend = _fake_backend_from_rows(
        [
            [
                {
                    "timestamp": 0,
                    "pid": 1,
                    "create_time": 1.0,
                    "process_name": "Gone",
                    "executable_path": "/Applications/Gone.app/Contents/MacOS/Gone",
                    "write_bytes_total": 0,
                }
            ],
            [
                {
                    "timestamp": 60,
                    "pid": 1,
                    "create_time": 1.0,
                    "process_name": "Gone",
                    "executable_path": "/Applications/Gone.app/Contents/MacOS/Gone",
                    "write_bytes_total": 1_000,
                }
            ],
            [
                {
                    "timestamp": 120,
                    "pid": 2,
                    "create_time": 2.0,
                    "process_name": "Current",
                    "executable_path": "/usr/bin/current",
                    "write_bytes_total": 10,
                }
            ],
        ]
    )

    result = _run(
        60,
        tmp_path,
        max_samples=2,
        backend_factory=lambda: backend,
        wait_for_interval=fake_wait,
        now=lambda: clock["now"],
        stage1_config=Stage1Config(sample_interval_seconds=60, summary_interval_seconds=120),
    )

    record = json.loads((tmp_path / "logs" / "summary.jsonl").read_text(encoding="utf-8").splitlines()[0])
    rolling_names = [item["display_name"] for item in record["top_apps_by_rolling_total_bytes"]]
    current_names = [item["display_name"] for item in record["top_apps_by_write_delta"]]
    assert result == 0
    assert "Gone" in rolling_names
    assert "Gone" not in current_names


def test_summary_rolling_top_is_capped_to_10(tmp_path) -> None:
    clock = {"now": 0.0}

    def fake_wait(**_kwargs) -> _WaitResult:
        clock["now"] += 60.0
        return _WaitResult.INTERVAL_ELAPSED

    baseline = [
        {
            "timestamp": 0,
            "pid": pid,
            "create_time": float(pid),
            "process_name": f"App {pid}",
            "executable_path": f"/usr/bin/app-{pid}",
            "write_bytes_total": 0,
        }
        for pid in range(20)
    ]
    next_rows = [
        {
            **row,
            "timestamp": 60,
            "write_bytes_total": (row["pid"] + 1) * 100,
        }
        for row in baseline
    ]

    result = _run(
        60,
        tmp_path,
        max_samples=1,
        backend_factory=lambda: _fake_backend_from_rows([baseline, next_rows]),
        wait_for_interval=fake_wait,
        now=lambda: clock["now"],
        stage1_config=Stage1Config(sample_interval_seconds=60, summary_interval_seconds=60),
    )

    record = json.loads((tmp_path / "logs" / "summary.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert result == 0
    assert len(record["top_apps_by_rolling_total_bytes"]) == 10


def test_summary_rolling_logical_groups_use_all_rolling_apps(tmp_path) -> None:
    clock = {"now": 0.0}

    def fake_wait(**_kwargs) -> _WaitResult:
        clock["now"] += 60.0
        return _WaitResult.INTERVAL_ELAPSED

    baseline = [
        {
            "timestamp": 0,
            "pid": pid,
            "create_time": float(pid),
            "process_name": f"App {pid}",
            "executable_path": f"/usr/bin/app-{pid}",
            "write_bytes_total": 0,
        }
        for pid in range(20)
    ] + [
        {
            "timestamp": 0,
            "pid": 100,
            "create_time": 100.0,
            "process_name": "codex",
            "executable_path": "/Users/test/.codex/bin/codex",
            "write_bytes_total": 0,
        },
        {
            "timestamp": 0,
            "pid": 101,
            "create_time": 101.0,
            "process_name": "ChatGPT",
            "executable_path": "/Applications/ChatGPT.app/Contents/MacOS/ChatGPT",
            "write_bytes_total": 0,
        },
    ]
    next_rows = [
        {
            **row,
            "timestamp": 60,
            "write_bytes_total": (row["pid"] + 1) * 100,
        }
        for row in baseline[:20]
    ] + [
        {
            **baseline[20],
            "timestamp": 60,
            "write_bytes_total": 100,
        },
        {
            **baseline[21],
            "timestamp": 60,
            "write_bytes_total": 200,
        },
    ]

    result = _run(
        60,
        tmp_path,
        max_samples=1,
        backend_factory=lambda: _fake_backend_from_rows([baseline, next_rows]),
        wait_for_interval=fake_wait,
        now=lambda: clock["now"],
        stage1_config=Stage1Config(sample_interval_seconds=60, summary_interval_seconds=60),
    )

    record = json.loads((tmp_path / "logs" / "summary.jsonl").read_text(encoding="utf-8").splitlines()[0])
    top_rolling_names = {item["display_name"] for item in record["top_apps_by_rolling_total_bytes"]}
    rolling_groups = record["top_logical_groups_by_rolling_total"]
    codex_group = next(
        item for item in rolling_groups if item["logical_group_key"] == "codex_chatgpt"
    )
    assert result == 0
    assert "codex" not in top_rolling_names
    assert "ChatGPT" not in top_rolling_names
    assert codex_group["rolling_total_bytes"] == 300


def test_alert_jsonl_appends_immediately(tmp_path) -> None:
    result = _run(
        60,
        tmp_path,
        max_samples=1,
        backend_factory=lambda: _fake_backend(),
        wait_for_interval=lambda **_kwargs: _WaitResult.INTERVAL_ELAPSED,
        stage1_config=Stage1Config(
            sample_interval_seconds=60,
            summary_interval_seconds=3600,
            rolling_total_threshold_bytes=1,
            sustained_write_threshold_bytes_per_second=1_000_000,
        ),
    )

    alert_path = tmp_path / "logs" / "alerts.jsonl"
    lines = alert_path.read_text(encoding="utf-8").splitlines()
    assert result == 0
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["alert_type"] == "rolling_total"
    assert record["display_name"] == "writer"
    assert record["metadata"]["observed_gib"] == 0.0
    assert record["metadata"]["threshold_gib"] == 0.0


def test_alert_jsonl_sustained_rate_includes_readable_metadata(tmp_path) -> None:
    result = _run(
        60,
        tmp_path,
        max_samples=1,
        backend_factory=lambda: _fake_backend(),
        wait_for_interval=lambda **_kwargs: _WaitResult.INTERVAL_ELAPSED,
        stage1_config=Stage1Config(
            sample_interval_seconds=60,
            summary_interval_seconds=3600,
            rolling_total_threshold_bytes=10_000,
            sustained_write_threshold_bytes_per_second=0.1,
            sustained_duration_seconds=0,
        ),
    )

    record = json.loads((tmp_path / "logs" / "alerts.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert result == 0
    assert record["alert_type"] == "sustained_rate"
    assert "observed_mib_per_second" in record["metadata"]
    assert record["metadata"]["threshold_mib_per_second"] == 0.0


def test_run_handles_keyboard_interrupt(capsys, tmp_path) -> None:
    class InterruptBackend(FakeBackend):
        def sample(self):
            raise KeyboardInterrupt

    result = _run(60, tmp_path, backend_factory=InterruptBackend)

    output = capsys.readouterr()
    assert result == 0
    assert "keyboard interrupt" in output.err


def test_run_honors_external_stop_event(capsys, tmp_path) -> None:
    stop_event = threading.Event()
    stop_event.set()

    result = _run(60, tmp_path, backend_factory=lambda: _fake_backend(), stop_event=stop_event)

    output = capsys.readouterr()
    assert result == 0
    assert "run stopped cleanly" in output.err


def test_cli_rejects_codex_churn_summary_every_lower_than_interval() -> None:
    with pytest.raises(SystemExit):
        main(["codex-churn-run", "--interval", "60", "--summary-every", "30", "--max-samples", "1"])


def test_codex_churn_run_max_samples_exits_without_real_sleep(tmp_path, capsys) -> None:
    log_path = tmp_path / "logs_2.sqlite"
    log_path.write_bytes(b"abc")
    wait_calls = 0

    def fake_wait(**_kwargs) -> _WaitResult:
        nonlocal wait_calls
        wait_calls += 1
        log_path.write_bytes(b"abcdef")
        return _WaitResult.INTERVAL_ELAPSED

    result = _codex_churn_run(
        60,
        tmp_path,
        summary_every=60,
        max_samples=2,
        paths=[log_path],
        wait_for_interval=fake_wait,
        now=lambda: float(wait_calls * 60),
    )

    output = capsys.readouterr()
    assert result == 0
    assert wait_calls == 2
    assert output.out.count('"files"') == 2
    assert "sample limit reached" in output.err


def test_codex_churn_run_writes_jsonl_only_at_summary_interval(tmp_path) -> None:
    log_path = tmp_path / "logs_2.sqlite"
    log_path.write_bytes(b"a")
    clock = {"now": 0.0}

    def fake_wait(**_kwargs) -> _WaitResult:
        clock["now"] += 60.0
        log_path.write_bytes(b"aa")
        return _WaitResult.INTERVAL_ELAPSED

    result = _codex_churn_run(
        60,
        tmp_path,
        summary_every=120,
        max_samples=3,
        paths=[log_path],
        wait_for_interval=fake_wait,
        now=lambda: clock["now"],
    )

    lines = (tmp_path / "logs" / "codex_churn.jsonl").read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    assert result == 0
    assert len(lines) == 1
    assert record["paths"] == [str(log_path)]
    assert record["files"][0]["size_bytes"] == 2
    assert "size_mib" in record["files"][0]


def test_codex_churn_run_custom_paths_monitor_exactly_supplied_paths(tmp_path, capsys) -> None:
    first = tmp_path / "first.sqlite"
    second = tmp_path / "second.sqlite"
    first.write_bytes(b"abc")
    second.write_bytes(b"def")

    result = _codex_churn_run(
        60,
        tmp_path,
        summary_every=60,
        max_samples=1,
        paths=[first, second],
        wait_for_interval=lambda **_kwargs: _WaitResult.INTERVAL_ELAPSED,
        now=lambda: 60.0,
    )

    record = json.loads(capsys.readouterr().out.splitlines()[0])
    assert result == 0
    assert record["paths"] == [str(first), str(second)]


def test_codex_churn_run_missing_file_reports_false_without_creating_it(tmp_path, capsys) -> None:
    missing = tmp_path / "missing.sqlite"

    result = _codex_churn_run(
        60,
        tmp_path,
        summary_every=60,
        max_samples=1,
        paths=[missing],
        wait_for_interval=lambda **_kwargs: _WaitResult.INTERVAL_ELAPSED,
        now=lambda: 60.0,
    )

    record = json.loads(capsys.readouterr().out.splitlines()[0])
    assert result == 0
    assert record["files"][0]["exists"] is False
    assert not missing.exists()


def test_codex_churn_run_stop_request_during_wait_remains_visible_to_peers(tmp_path, capsys) -> None:
    class StopDuringWait:
        def __init__(self) -> None:
            self.stopped = False

        def is_set(self) -> bool:
            return self.stopped

        def set(self) -> None:
            self.stopped = True

        def wait(self, _seconds: float) -> bool:
            create_stop_request(tmp_path)
            return False

    result = _codex_churn_run(60, tmp_path, stop_event=StopDuringWait())  # type: ignore[arg-type]

    output = capsys.readouterr()
    assert result == 0
    assert stop_request_path(tmp_path).exists()
    assert "shutdown requested by stop file" in output.err


def test_codex_churn_run_writes_runtime_files_only_under_explicit_root(tmp_path, monkeypatch) -> None:
    explicit_root = tmp_path / "root"
    arbitrary_cwd = tmp_path / "cwd"
    explicit_root.mkdir()
    arbitrary_cwd.mkdir()
    monitored = explicit_root / "logs_2.sqlite"
    monitored.write_bytes(b"abc")
    monkeypatch.chdir(arbitrary_cwd)
    clock = {"now": 0.0}

    def fake_wait(**_kwargs) -> _WaitResult:
        clock["now"] += 60.0
        return _WaitResult.INTERVAL_ELAPSED

    result = _codex_churn_run(
        60,
        explicit_root,
        summary_every=60,
        max_samples=1,
        paths=[monitored],
        wait_for_interval=fake_wait,
        now=lambda: clock["now"],
    )

    assert result == 0
    assert (explicit_root / "state").is_dir()
    assert (explicit_root / "logs" / "codex_churn.jsonl").is_file()
    assert (explicit_root / "exports").is_dir()
    assert not (arbitrary_cwd / "state").exists()


def test_status_with_no_logs_does_not_create_runtime_dirs(tmp_path, capsys) -> None:
    result = main(["--root", str(tmp_path), "status"])

    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert output["logs_dir_exists"] is False
    assert output["summary_log_exists"] is False
    assert output["latest_summary_timestamp"] is None
    assert output["latest_codex_files"] == []
    assert output["corrupt_line_counts"] == {"alerts": 0, "codex_churn": 0, "summary": 0}
    assert not (tmp_path / "state").exists()
    assert not (tmp_path / "logs").exists()
    assert not (tmp_path / "exports").exists()


def test_status_reads_existing_logs_and_returns_latest_compact_values(tmp_path, capsys) -> None:
    _write_jsonl(
        tmp_path / "logs" / "summary.jsonl",
        [
            {
                "timestamp": 1.0,
                "sample_count": 2,
                "top_apps_by_write_delta": [],
                "top_apps_by_rolling_total_bytes": [],
            },
            {
                "timestamp": 2.0,
                "sample_count": 3,
                "top_apps_by_write_delta": [{"display_name": "writer", "write_delta_mib": 4.5}],
                "top_apps_by_rolling_total_bytes": [{"display_name": "roller", "rolling_total_gib": 6.75}],
            },
        ],
    )
    _write_jsonl(tmp_path / "logs" / "alerts.jsonl", [{"timestamp": 3.0, "alert_type": "rolling_total"}])
    _write_jsonl(
        tmp_path / "logs" / "codex_churn.jsonl",
        [
            {
                "timestamp": 4.0,
                "files": [
                    {
                        "path": "logs_2.sqlite",
                        "exists": True,
                        "size_mib": 1.0,
                        "size_delta_mib": 0.25,
                        "net_change_mib": 0.5,
                        "same_size_mtime_change_count": 2,
                    }
                ],
            }
        ],
    )

    result = main(["--root", str(tmp_path), "status"])

    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert output["logs_dir_exists"] is True
    assert output["latest_summary_timestamp"] == 2.0
    assert output["latest_alert_timestamp"] == 3.0
    assert output["latest_codex_churn_timestamp"] == 4.0
    assert output["recent_alert_count"] == 1
    assert output["latest_top_writer_display_name"] == "writer"
    assert output["latest_top_writer_write_delta_mib"] == 4.5
    assert output["latest_top_rolling_display_name"] == "roller"
    assert output["latest_top_rolling_total_gib"] == 6.75
    assert output["latest_codex_files"] == [
        {
            "exists": True,
            "net_change_mib": 0.5,
            "path": "logs_2.sqlite",
            "same_size_mtime_change_count": 2,
            "size_delta_mib": 0.25,
            "size_mib": 1.0,
        }
    ]


def test_read_summary_respects_limit_and_reduces_process_records(tmp_path, capsys) -> None:
    _write_jsonl(
        tmp_path / "logs" / "summary.jsonl",
        [
            {
                "timestamp": index,
                "sample_count": index,
                "inaccessible_count": 0,
                "skipped_count": 1,
                "alert_count": 2,
                "top_apps_by_write_delta": [{"display_name": f"writer-{item}"} for item in range(7)],
                "top_apps_by_rolling_total_bytes": [{"display_name": f"roller-{item}"} for item in range(7)],
            }
            for index in range(3)
        ],
    )

    result = main(["--root", str(tmp_path), "read-summary", "--kind", "process", "--limit", "2"])

    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert [record["timestamp"] for record in output["recent_process_summaries"]] == [1, 2]
    assert len(output["recent_process_summaries"][0]["top_apps_by_write_delta"]) == 5
    assert output["recent_alerts"] == []
    assert output["recent_codex_churn"] == []


@pytest.mark.parametrize(
    ("kind", "expected_process", "expected_alerts", "expected_codex"),
    [
        ("process", 1, 0, 0),
        ("alerts", 0, 1, 0),
        ("codex", 0, 0, 1),
        ("all", 1, 1, 1),
    ],
)
def test_read_summary_kind_filters_logs(
    tmp_path,
    capsys,
    kind: str,
    expected_process: int,
    expected_alerts: int,
    expected_codex: int,
) -> None:
    _write_jsonl(tmp_path / "logs" / "summary.jsonl", [{"timestamp": 1.0}])
    _write_jsonl(tmp_path / "logs" / "alerts.jsonl", [{"timestamp": 2.0, "alert_type": "rolling_total"}])
    _write_jsonl(tmp_path / "logs" / "codex_churn.jsonl", [{"timestamp": 3.0, "files": []}])

    result = main(["--root", str(tmp_path), "read-summary", "--kind", kind])

    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert len(output["recent_process_summaries"]) == expected_process
    assert len(output["recent_alerts"]) == expected_alerts
    assert len(output["recent_codex_churn"]) == expected_codex


def test_read_summary_skips_and_counts_corrupt_jsonl_lines(tmp_path, capsys) -> None:
    _write_jsonl(
        tmp_path / "logs" / "summary.jsonl",
        [
            {"timestamp": 1.0},
            "{not json",
            ["not", "an", "object"],
            {"timestamp": 2.0},
        ],
    )

    result = main(["--root", str(tmp_path), "read-summary", "--kind", "process", "--limit", "5"])

    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert [record["timestamp"] for record in output["recent_process_summaries"]] == [1.0, 2.0]
    assert output["corrupt_line_counts"]["summary"] == 2


def test_read_only_commands_do_not_sample_or_touch_stop_file(tmp_path, monkeypatch, capsys) -> None:
    stop_path = tmp_path / "state" / "stop.request"
    stop_path.parent.mkdir()
    stop_path.write_text("stop\n", encoding="utf-8")

    def fail_if_sampled(*_args, **_kwargs):
        raise AssertionError("read-only command should not sample")

    monkeypatch.setattr("process_disk_write_watcher.cli.ProcessSampler", fail_if_sampled)
    monkeypatch.setattr("process_disk_write_watcher.cli.CodexChurnSampler", fail_if_sampled)

    status_result = main(["--root", str(tmp_path), "status"])
    read_summary_result = main(["--root", str(tmp_path), "read-summary"])

    capsys.readouterr()
    assert status_result == 0
    assert read_summary_result == 0
    assert stop_path.read_text(encoding="utf-8") == "stop\n"
    assert not (tmp_path / "exports").exists()


def test_read_only_commands_read_logs_from_explicit_root_not_cwd(tmp_path, monkeypatch, capsys) -> None:
    explicit_root = tmp_path / "root"
    arbitrary_cwd = tmp_path / "cwd"
    explicit_root.mkdir()
    arbitrary_cwd.mkdir()
    _write_jsonl(explicit_root / "logs" / "summary.jsonl", [{"timestamp": 10.0}])
    _write_jsonl(arbitrary_cwd / "logs" / "summary.jsonl", [{"timestamp": 99.0}])
    monkeypatch.chdir(arbitrary_cwd)

    result = main(["--root", str(explicit_root), "read-summary", "--kind", "process"])

    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert output["recent_process_summaries"][0]["timestamp"] == 10.0
