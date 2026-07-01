from __future__ import annotations

from process_disk_write_watcher.alerts import AlertConfig, AlertEngine
from process_disk_write_watcher.models import GapStatus, ProcessIdentity, ProcessSample


def _sample(write_delta: int, gap: float, status: GapStatus = GapStatus.NORMAL) -> ProcessSample:
    return ProcessSample(
        timestamp=1.0,
        platform="test",
        identity=ProcessIdentity(pid=1, create_time=1.0, process_name="writer"),
        read_bytes_total=0,
        write_bytes_total=write_delta,
        write_delta=write_delta,
        sample_gap_seconds=gap,
        gap_status=status,
    )


def test_alert_engine_ignores_suspended_gap_deltas_for_sustained_rate() -> None:
    engine = AlertEngine(
        AlertConfig(
            sustained_write_rate_bytes_per_second=10,
            sustained_duration_seconds=20,
            daily_write_threshold_bytes=10_000,
        )
    )

    events = engine.evaluate([_sample(1_000, 100, GapStatus.SUSPENDED_GAP_DETECTED)])
    events.extend(engine.evaluate([_sample(100, 10, GapStatus.NORMAL)]))

    assert [event.alert_type for event in events] == []


def test_alert_engine_counts_post_resume_delta_toward_daily_total() -> None:
    engine = AlertEngine(
        AlertConfig(
            sustained_write_rate_bytes_per_second=10,
            sustained_duration_seconds=20,
            daily_write_threshold_bytes=500,
        )
    )

    events = engine.evaluate([_sample(1_000, 100, GapStatus.SUSPENDED_GAP_DETECTED)])

    assert [event.alert_type for event in events] == ["daily_write_threshold"]
