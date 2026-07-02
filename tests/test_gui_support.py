from __future__ import annotations

import json
from pathlib import Path
import sys

from process_disk_write_watcher.gui_support import (
    GuiMonitorConfig,
    GuiProcessManager,
    build_monitor_command,
    load_gui_view_model,
    prune_gui_logs,
    save_gui_summary,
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
