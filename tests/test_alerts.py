from __future__ import annotations

from process_disk_write_watcher.alerts import AlertConfig, AlertEngine
from process_disk_write_watcher.models import AppObservation, GapStatus
from process_disk_write_watcher.observation import RollingWriteWindow


def _observation(
    *,
    timestamp: float = 1.0,
    write_delta: int,
    gap: float,
    rate: float | None = None,
    rolling_total: int = 0,
    status: GapStatus = GapStatus.NORMAL,
    pids: tuple[int, ...] = (1, 2),
) -> AppObservation:
    return AppObservation(
        timestamp=timestamp,
        app_key="/Applications/App.app/Contents/MacOS/App",
        display_name="App",
        pids=pids,
        read_delta=0,
        write_delta=write_delta,
        sample_gap_seconds=gap,
        gap_status=status,
        write_rate_bytes_per_second=rate if rate is not None else write_delta / gap,
        rolling_total_bytes=rolling_total,
    )


def test_app_level_sustained_alert_counts_gap_once_per_app_not_once_per_pid() -> None:
    engine = AlertEngine(
        AlertConfig(
            sustained_write_rate_bytes_per_second=10,
            sustained_duration_seconds=20,
            rolling_total_threshold_bytes=10_000,
        )
    )

    first = engine.evaluate([_observation(write_delta=100, gap=10, rate=10, pids=(1, 2, 3))])
    second = engine.evaluate([_observation(write_delta=100, gap=10, rate=10, pids=(1, 2, 3))])

    assert first == []
    assert [event.alert_type for event in second] == ["sustained_rate"]
    assert second[0].metadata["duration_seconds"] == 20


def test_suspended_gap_counts_toward_rolling_total_but_not_sustained_window() -> None:
    window = RollingWriteWindow(window_seconds=24 * 60 * 60)
    engine = AlertEngine(
        AlertConfig(
            sustained_write_rate_bytes_per_second=10,
            sustained_duration_seconds=20,
            rolling_total_threshold_bytes=500,
        )
    )

    suspended = window.add(
        _observation(write_delta=1_000, gap=100, rate=100, status=GapStatus.SUSPENDED_GAP_DETECTED)
    )
    events = engine.evaluate([suspended])
    next_events = engine.evaluate([window.add(_observation(timestamp=2, write_delta=100, gap=10, rate=10))])

    assert suspended.rolling_total_bytes == 1_000
    assert [event.alert_type for event in events] == ["rolling_total"]
    assert [event.alert_type for event in next_events] == []


def test_rolling_24h_total_prunes_old_entries() -> None:
    window = RollingWriteWindow(window_seconds=10)
    window.add(_observation(timestamp=1, write_delta=100, gap=1))
    latest = window.add(_observation(timestamp=12, write_delta=50, gap=1))

    assert latest.rolling_total_bytes == 50


def test_rolling_total_ignores_negative_deltas() -> None:
    window = RollingWriteWindow(window_seconds=10)
    window.add(_observation(timestamp=1, write_delta=100, gap=1))
    latest = window.add(_observation(timestamp=2, write_delta=-50, gap=1, rate=0))

    assert latest.rolling_total_bytes == 100


def test_rolling_total_alert_fires_once_when_crossing_threshold() -> None:
    engine = AlertEngine(
        AlertConfig(
            sustained_write_rate_bytes_per_second=1_000,
            sustained_duration_seconds=20,
            rolling_total_threshold_bytes=100,
        )
    )

    first = engine.evaluate([_observation(write_delta=40, gap=1, rolling_total=40)])
    second = engine.evaluate([_observation(write_delta=70, gap=1, rolling_total=110)])
    third = engine.evaluate([_observation(write_delta=10, gap=1, rolling_total=120)])

    assert first == []
    assert [event.alert_type for event in second] == ["rolling_total"]
    assert third == []


def test_sustained_alert_fires_once_and_resets_after_rate_drops() -> None:
    engine = AlertEngine(
        AlertConfig(
            sustained_write_rate_bytes_per_second=10,
            sustained_duration_seconds=20,
            rolling_total_threshold_bytes=10_000,
        )
    )

    assert engine.evaluate([_observation(write_delta=100, gap=10, rate=10)]) == []
    assert [event.alert_type for event in engine.evaluate([_observation(write_delta=100, gap=10, rate=10)])] == [
        "sustained_rate"
    ]
    assert engine.evaluate([_observation(write_delta=100, gap=10, rate=10)]) == []
    assert engine.evaluate([_observation(write_delta=1, gap=10, rate=0.1)]) == []
    assert [event.alert_type for event in engine.evaluate([_observation(write_delta=100, gap=20, rate=10)])] == [
        "sustained_rate"
    ]
