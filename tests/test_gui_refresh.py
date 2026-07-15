from __future__ import annotations

from process_disk_write_watcher.gui import DiskWriteWatcherApp
from process_disk_write_watcher.gui_support import GuiMonitorConfig, GuiProcessManager


class _StatusVar:
    def __init__(self) -> None:
        self.value = ""

    def set(self, value: str) -> None:
        self.value = value


def test_auto_refresh_reschedules_after_refresh_failure() -> None:
    scheduled = []

    class DummyApp:
        _auto_refresh_after_id = "completed-callback"
        runtime_status = _StatusVar()
        last_refresh_error = None

        def refresh(self) -> None:
            raise OSError("temporary log read failure")

        def _schedule_auto_refresh(self) -> None:
            scheduled.append(True)

        def _t(self, key: str) -> str:
            return key

    app = DummyApp()
    DiskWriteWatcherApp._auto_refresh_tick(app)  # type: ignore[arg-type]

    assert scheduled == [True]
    assert app._auto_refresh_after_id is None
    assert app.runtime_status.value == "error"
    assert isinstance(app.last_refresh_error, OSError)


def test_runtime_state_uses_launched_monitor_config_not_current_selector(tmp_path) -> None:
    process = type("FakeProcess", (), {"poll": lambda self: None})()
    manager = GuiProcessManager(tmp_path, popen_factory=lambda *_args, **_kwargs: process)
    manager.start(
        GuiMonitorConfig(process_enabled=True, codex_enabled=False, interval=60, summary_every=1800)
    )

    app = type("DummyApp", (), {"manager": manager})()
    state = DiskWriteWatcherApp._runtime_state(app)  # type: ignore[arg-type]

    assert state.process_alive is True
    assert state.process_interval == 60
    assert state.process_summary_every == 1800


def test_process_heading_click_uses_expected_initial_direction_and_toggles() -> None:
    updates = []
    renders = []

    class DummyApp:
        _process_sort_column = None
        _process_sort_descending = False
        current_snapshot = {}

        def _update_process_sort_headings(self) -> None:
            updates.append((self._process_sort_column, self._process_sort_descending))

        def _render_process_rows(self, snapshot) -> None:
            renders.append(snapshot)

    app = DummyApp()

    DiskWriteWatcherApp._toggle_process_sort(app, "total_24h")  # type: ignore[arg-type]
    assert (app._process_sort_column, app._process_sort_descending) == ("total_24h", True)

    DiskWriteWatcherApp._toggle_process_sort(app, "total_24h")  # type: ignore[arg-type]
    assert (app._process_sort_column, app._process_sort_descending) == ("total_24h", False)

    DiskWriteWatcherApp._toggle_process_sort(app, "app_process")  # type: ignore[arg-type]
    assert (app._process_sort_column, app._process_sort_descending) == ("app_process", False)
    assert len(updates) == 3
    assert len(renders) == 3
