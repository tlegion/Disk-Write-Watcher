from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

from process_disk_write_watcher.gui_support import (
    GuiMonitorConfig,
    GuiProcessManager,
    GuiRuntimeState,
    LABELS,
    alert_key,
    build_summary_status,
    build_monitor_command,
    format_alert_popup,
    load_gui_view_model_for_runtime,
    load_gui_view_model,
    new_alert_rows_for_popup,
    prune_gui_logs,
    refresh_codex_storage_diagnostic,
    save_gui_summary,
    sort_process_rows,
)


def _write_jsonl(path: Path, records: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record))
            handle.write("\n")


class FakeProcess:
    def __init__(self, alive: bool = True) -> None:
        self.alive = alive

    def poll(self) -> int | None:
        return None if self.alive else 0


class FakePopenFactory:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self.processes: list[FakeProcess] = []

    def __call__(self, command, **kwargs):
        process = FakeProcess()
        self.calls.append({"command": command, **kwargs})
        self.processes.append(process)
        return process


def test_gui_view_model_from_empty_logs_does_not_create_runtime_dirs(tmp_path) -> None:
    snapshot = load_gui_view_model(tmp_path)

    assert snapshot["runtime_status"] == "未运行"
    assert snapshot["process_rows"] == []
    assert snapshot["codex_rows"] == []
    assert snapshot["alert_rows"] == []
    assert snapshot["cards"]["top_write_delta"]["value"] == "-"
    assert not (tmp_path / "state").exists()
    assert not (tmp_path / "logs").exists()
    assert not (tmp_path / "exports").exists()


def test_latest_summary_older_than_started_at_is_marked_stale(tmp_path) -> None:
    _write_jsonl(tmp_path / "logs" / "summary.jsonl", [{"timestamp": 100.0}])

    snapshot = load_gui_view_model_for_runtime(
        tmp_path,
        language="en",
        runtime_state=GuiRuntimeState(process_alive=True, started_at=200.0, summary_every=300),
        now=220.0,
    )

    assert snapshot["latest_summary_is_stale"] is True
    assert snapshot["waiting_for_first_summary"] is True
    assert "old record" in snapshot["latest_summary_text"]
    assert "waiting for new summary" in snapshot["latest_summary_text"]


def test_waiting_for_first_summary_status_text_when_no_summary_exists(tmp_path) -> None:
    status = build_summary_status(
        latest_summary_timestamp=None,
        runtime_state=GuiRuntimeState(process_alive=True, started_at=100.0, summary_every=300),
        language="zh",
        now=120.0,
    )

    assert status["waiting_for_first_summary"] is True
    assert status["latest_summary_text"] == "等待首次摘要"


def test_next_summary_countdown_uses_started_or_latest_summary_reference() -> None:
    waiting = build_summary_status(
        latest_summary_timestamp=50.0,
        runtime_state=GuiRuntimeState(process_alive=True, started_at=100.0, summary_every=300),
        language="en",
        now=130.0,
    )
    after_fresh_summary = build_summary_status(
        latest_summary_timestamp=150.0,
        runtime_state=GuiRuntimeState(process_alive=True, started_at=100.0, summary_every=300),
        language="en",
        now=180.0,
    )

    assert waiting["next_summary_seconds"] == 270
    assert waiting["next_summary_text"] == "in ~270s"
    assert after_fresh_summary["next_summary_seconds"] == 270


def test_overdue_summary_is_reported_instead_of_staying_at_zero() -> None:
    status = build_summary_status(
        latest_summary_timestamp=None,
        runtime_state=GuiRuntimeState(process_alive=True, started_at=100.0, summary_every=300),
        language="en",
        now=999.0,
    )

    assert status["next_summary_seconds"] is None
    assert status["summary_overdue"] is True
    assert status["summary_overdue_seconds"] == 599
    assert status["next_summary_text"] == "summary overdue by ~599s"
    assert status["monitor_stalled"] is True


def test_codex_only_countdown_uses_codex_churn_progress(tmp_path) -> None:
    _write_jsonl(tmp_path / "logs" / "codex_churn.jsonl", [{"timestamp": 350.0, "files": []}])

    snapshot = load_gui_view_model_for_runtime(
        tmp_path,
        language="en",
        runtime_state=GuiRuntimeState(
            codex_alive=True,
            started_at=100.0,
            summary_every=300,
            codex_started_at=100.0,
            codex_summary_every=300,
        ),
        now=400.0,
    )

    assert snapshot["latest_summary_timestamp"] == 350.0
    assert snapshot["next_summary_seconds"] == 250
    assert snapshot["summary_overdue"] is False


def test_gui_view_model_from_logs_returns_cards_and_rows(tmp_path) -> None:
    _write_jsonl(
        tmp_path / "logs" / "summary.jsonl",
        [
            {
                "timestamp": 100.0,
                "top_apps_by_write_delta": [
                    {
                        "display_name": "Writer",
                        "app_key": "/apps/writer",
                        "pids": [1, 2],
                        "write_delta_mib": 3.5,
                        "write_rate_mib_per_second": 0.25,
                    }
                ],
                "top_apps_by_rolling_total_bytes": [
                    {
                        "display_name": "Rolling",
                        "app_key": "/apps/rolling",
                        "pids": [3],
                        "rolling_total_gib": 9.25,
                    }
                ],
            }
        ],
    )
    _write_jsonl(
        tmp_path / "logs" / "codex_churn.jsonl",
        [
            {
                "timestamp": 101.0,
                "files": [
                    {
                        "path": "logs_2.sqlite",
                        "exists": True,
                        "size_mib": 76.0,
                        "size_delta_mib": 0.0,
                        "net_change_mib": 0.0,
                        "same_size_mtime_change_count": 4,
                    }
                ],
            }
        ],
    )
    _write_jsonl(
        tmp_path / "logs" / "alerts.jsonl",
        [{"timestamp": 102.0, "alert_type": "rolling_total", "display_name": "Writer"}],
    )

    snapshot = load_gui_view_model(tmp_path)

    assert snapshot["cards"]["top_write_delta"]["name"] == "Writer"
    assert snapshot["cards"]["top_write_delta"]["value"] == "3.500 MiB"
    assert snapshot["cards"]["top_write_rate"]["value"] == "0.250 MiB/s"
    assert snapshot["cards"]["top_rolling_total"]["name"] == "Rolling"
    assert snapshot["cards"]["codex_db"]["value"] == "76.000 MiB"
    assert snapshot["process_rows"][0]["display_name"] == "Writer"
    assert snapshot["process_rows"][0]["pids_label"] == "1, 2"
    assert snapshot["codex_rows"][0]["path"] == "logs_2.sqlite"
    assert snapshot["alert_rows"][0]["alert_type"] == "rolling_total"


def test_gui_process_filter_matches_display_name_and_app_key(tmp_path) -> None:
    _write_jsonl(
        tmp_path / "logs" / "summary.jsonl",
        [
            {
                "timestamp": 100.0,
                "top_apps_by_write_delta": [
                    {"display_name": "Alpha", "app_key": "/apps/alpha", "write_delta_mib": 2.0},
                    {"display_name": "Beta", "app_key": "/special/path", "write_delta_mib": 1.0},
                ],
            }
        ],
    )

    by_name = load_gui_view_model(tmp_path, process_filter="alp")
    by_key = load_gui_view_model(tmp_path, process_filter="special")

    assert [row["display_name"] for row in by_name["process_rows"]] == ["Alpha"]
    assert [row["display_name"] for row in by_key["process_rows"]] == ["Beta"]


def test_process_rows_sort_text_and_numeric_columns_in_both_directions() -> None:
    rows = [
        {
            "display_name": "zulu",
            "write_delta_mib": 2.0,
            "write_rate_mib_per_second": 3.0,
            "rolling_total_gib": 1.0,
        },
        {
            "display_name": "Alpha",
            "write_delta_mib": 1.0,
            "write_rate_mib_per_second": 2.0,
            "rolling_total_gib": 3.0,
        },
        {
            "display_name": "bravo",
            "write_delta_mib": 3.0,
            "write_rate_mib_per_second": 1.0,
            "rolling_total_gib": 2.0,
        },
    ]

    assert [row["display_name"] for row in sort_process_rows(rows, "app_process", descending=False)] == [
        "Alpha",
        "bravo",
        "zulu",
    ]
    assert [row["display_name"] for row in sort_process_rows(rows, "app_process", descending=True)] == [
        "zulu",
        "bravo",
        "Alpha",
    ]
    assert [row["display_name"] for row in sort_process_rows(rows, "window_write", descending=True)] == [
        "bravo",
        "zulu",
        "Alpha",
    ]
    assert [row["display_name"] for row in sort_process_rows(rows, "write_rate", descending=False)] == [
        "bravo",
        "Alpha",
        "zulu",
    ]
    assert [row["display_name"] for row in sort_process_rows(rows, "total_24h", descending=True)] == [
        "Alpha",
        "bravo",
        "zulu",
    ]


def test_alert_key_is_stable_and_differentiates_records() -> None:
    record = {
        "timestamp": 100.0,
        "alert_type": "rolling_total",
        "app_key": "/apps/chrome",
        "display_name": "Chrome",
        "observed_value": 12,
        "threshold": 10,
    }
    same = dict(record)
    different = {**record, "threshold": 11}

    assert alert_key(record) == alert_key(same)
    assert alert_key(record) != alert_key(different)
    assert alert_key({"alert_id": "abc", **different}) == "id:abc"


def test_existing_alerts_on_initial_gui_load_do_not_trigger_popup() -> None:
    shown: set[str] = set()
    existing = [{"timestamp": 1.0, "alert_type": "rolling_total", "display_name": "Chrome"}]

    new_rows = new_alert_rows_for_popup(existing, shown, suppress_existing=True)

    assert new_rows == []
    assert shown == {alert_key(existing[0])}


def test_new_alert_after_startup_triggers_once() -> None:
    shown: set[str] = set()
    existing = [{"timestamp": 1.0, "alert_type": "rolling_total", "display_name": "Chrome"}]
    new_alert = {"timestamp": 2.0, "alert_type": "sustained_rate", "display_name": "Codex"}

    assert new_alert_rows_for_popup(existing, shown, suppress_existing=True) == []
    assert new_alert_rows_for_popup(existing + [new_alert], shown, suppress_existing=False) == [new_alert]
    assert new_alert_rows_for_popup(existing + [new_alert], shown, suppress_existing=False) == []


def test_multiple_new_alerts_trigger_one_combined_popup_model() -> None:
    shown: set[str] = set()
    alerts = [
        {"timestamp": 1.0, "alert_type": "rolling_total", "display_name": "Chrome"},
        {"timestamp": 2.0, "alert_type": "sustained_rate", "display_name": "Codex / ChatGPT"},
    ]

    new_rows = new_alert_rows_for_popup(alerts, shown, suppress_existing=False)
    title, body = format_alert_popup(new_rows, "en")

    assert new_rows == alerts
    assert title == "Disk Write Alert"
    assert "Detected 2 new disk write alerts:" in body
    assert body.count("\n- ") == 2
    assert "Open the Alerts tab for details." in body


def test_alert_popup_text_works_in_zh_and_en() -> None:
    records = [
        {
            "timestamp": 1.0,
            "alert_type": "rolling_total",
            "display_name": "Chrome",
            "observed_value": 12,
            "threshold": 10,
        }
    ]

    zh_title, zh_body = format_alert_popup(records, "zh")
    en_title, en_body = format_alert_popup(records, "en")

    assert zh_title == "磁盘写入报警"
    assert "检测到 1 条新的磁盘写入报警：" in zh_body
    assert "请查看“报警”标签页获取详情。" in zh_body
    assert en_title == "Disk Write Alert"
    assert "Detected 1 new disk write alerts:" in en_body
    assert "Open the Alerts tab for details." in en_body


def test_language_dictionary_has_required_keys_for_zh_and_en() -> None:
    required = {
        "title",
        "status",
        "idle",
        "running",
        "stopping",
        "error",
        "start",
        "stop",
        "refresh",
        "save_summary",
        "latest_summary",
        "next_summary",
        "process_monitor",
        "codex_diagnostics",
        "auto_refresh",
        "filter",
        "sample_interval",
        "summary_interval",
        "refresh_interval",
        "process_ranking",
        "raw_summary",
        "app_process",
        "window_write",
        "write_rate",
        "total_24h",
        "pid",
    }

    for language in ("zh", "en"):
        assert required <= LABELS[language].keys()


def test_zh_view_model_labels_do_not_leave_primary_ui_in_english(tmp_path) -> None:
    snapshot = load_gui_view_model_for_runtime(tmp_path, language="zh")
    labels = snapshot["labels"]

    assert labels["filter"] == "筛选应用/进程"
    assert labels["sample_interval"] == "采样间隔"
    assert labels["summary_interval"] == "摘要间隔"
    assert labels["auto_refresh"] == "自动刷新"
    assert snapshot["process_table_columns"] == ["应用/进程", "窗口写入", "写速", "24小时累计", "PID"]


def test_process_table_model_excludes_app_key_from_primary_columns_but_keeps_raw_data(tmp_path) -> None:
    _write_jsonl(
        tmp_path / "logs" / "summary.jsonl",
        [
            {
                "timestamp": 100.0,
                "top_apps_by_write_delta": [
                    {"display_name": "Alpha", "app_key": "/apps/alpha", "write_delta_mib": 2.0}
                ],
            }
        ],
    )

    snapshot = load_gui_view_model_for_runtime(tmp_path, language="en")

    assert "App Key" not in snapshot["process_table_columns"]
    assert "app_key" in snapshot["process_rows"][0]
    raw_text = snapshot["raw_summary_text"]
    assert "/apps/alpha" in raw_text


def test_view_model_can_include_codex_storage_snapshot_without_auto_scanning(tmp_path, monkeypatch) -> None:
    calls = 0

    def fail_if_called(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        raise AssertionError("auto refresh should not scan Codex storage")

    monkeypatch.setattr("process_disk_write_watcher.gui_support.analyze_codex_storage", fail_if_called)

    snapshot = load_gui_view_model_for_runtime(tmp_path, language="en")
    with_snapshot = load_gui_view_model_for_runtime(
        tmp_path,
        language="en",
        codex_storage_diagnostic={
            "sqlite_logs": {"total_rows": 1, "opened": True, "error": None, "recent_rows": 1, "trace_rows_per_second": 0.0, "estimated_bytes_by_level": {}, "top_targets": []},
            "sessions": {"total_size_mib": 0.0, "jsonl_file_count": 0, "largest_files": []},
            "archived_sessions": {"total_size_mib": 0.0, "file_count": 0},
            "risk_hints": [],
        },
    )

    assert calls == 0
    assert snapshot["codex_storage"] is None
    assert "SQLite Logs" in with_snapshot["codex_storage_text"]


def test_manual_codex_diagnostics_refresh_calls_analyzer(tmp_path, monkeypatch) -> None:
    called = {}

    def fake_analyzer(base_path=None, *, recent_window_seconds=300):
        called["base_path"] = base_path
        called["recent_window_seconds"] = recent_window_seconds
        return {"ok": True}

    monkeypatch.setattr("process_disk_write_watcher.gui_support.analyze_codex_storage", fake_analyzer)

    result = refresh_codex_storage_diagnostic(tmp_path, recent_window_seconds=123)

    assert result == {"ok": True}
    assert called == {"base_path": tmp_path, "recent_window_seconds": 123}


def test_subprocess_command_construction_uses_module_root_and_intervals(tmp_path) -> None:
    command = build_monitor_command(root=tmp_path, kind="process", interval=60, summary_every=300)

    assert command == [
        sys.executable,
        "-m",
        "process_disk_write_watcher",
        "--root",
        str(tmp_path),
        "run",
        "--interval",
        "60",
        "--summary-every",
        "300",
    ]


def test_start_prevents_duplicate_process_monitor_if_alive(tmp_path) -> None:
    fake_popen = FakePopenFactory()
    manager = GuiProcessManager(tmp_path, popen_factory=fake_popen, executable=sys.executable)

    first = manager.start(GuiMonitorConfig(process_enabled=True, codex_enabled=False))
    second = manager.start(GuiMonitorConfig(process_enabled=True, codex_enabled=False))

    assert first["process"] == "started"
    assert second["process"] == "already_running"
    assert len(fake_popen.calls) == 1
    assert fake_popen.calls[0]["shell"] is False
    assert fake_popen.calls[0]["command"][0] == sys.executable


def test_started_monitor_keeps_the_config_used_by_the_child(tmp_path) -> None:
    fake_popen = FakePopenFactory()
    manager = GuiProcessManager(tmp_path, popen_factory=fake_popen, executable=sys.executable)

    manager.start(
        GuiMonitorConfig(process_enabled=True, codex_enabled=False, interval=60, summary_every=1800)
    )

    monitor = manager.monitors["process"]
    assert monitor.interval == 60
    assert monitor.summary_every == 1800


@pytest.mark.parametrize(
    "config",
    [
        GuiMonitorConfig(process_enabled=False, codex_enabled=False),
        GuiMonitorConfig(interval=300, summary_every=60),
        GuiMonitorConfig(interval=59, summary_every=300),
    ],
)
def test_gui_monitor_config_rejects_invalid_combinations(config) -> None:
    with pytest.raises(ValueError):
        config.validate()


def test_stop_creates_stop_request_without_broad_kill(tmp_path) -> None:
    manager = GuiProcessManager(tmp_path)

    path = manager.request_stop()

    assert path == tmp_path / "state" / "stop.request"
    assert path.read_text(encoding="utf-8") == "stop\n"


def test_stop_request_can_be_reissued_while_monitors_are_alive(tmp_path) -> None:
    manager = GuiProcessManager(tmp_path)
    manager.monitors["process"] = type(
        "Monitor",
        (),
        {"is_alive": True},
    )()

    path = manager.request_stop_if_alive()

    assert path == tmp_path / "state" / "stop.request"
    assert path.read_text(encoding="utf-8") == "stop\n"


def test_gui_log_pruning_deletes_only_matching_gui_logs_and_keeps_latest_10(tmp_path) -> None:
    log_dir = tmp_path / "logs" / "gui"
    log_dir.mkdir(parents=True)
    for index in range(12):
        path = log_dir / f"process_{index:02d}.log"
        path.write_text("log\n", encoding="utf-8")
    (log_dir / "codex_00.log").write_text("log\n", encoding="utf-8")
    (log_dir / "other.log").write_text("log\n", encoding="utf-8")

    deleted = prune_gui_logs(log_dir, kind="process", keep=10)

    remaining_process = sorted(path.name for path in log_dir.glob("process_*.log"))
    assert len(deleted) == 2
    assert len(remaining_process) == 10
    assert (log_dir / "codex_00.log").exists()
    assert (log_dir / "other.log").exists()


def test_save_summary_creates_exports_only_when_explicitly_invoked(tmp_path) -> None:
    snapshot = load_gui_view_model(tmp_path)

    assert not (tmp_path / "exports").exists()
    path = save_gui_summary(tmp_path, snapshot, timestamp="20260702_120000")

    assert path == tmp_path / "exports" / "gui_summary_20260702_120000.json"
    assert path.is_file()
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["root"] == str(tmp_path)
