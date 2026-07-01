from __future__ import annotations

from dataclasses import dataclass, field

from process_disk_write_watcher.models import AlertEvent, GapStatus, ProcessSample

MB = 1024 * 1024
GB = 1024 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class AlertConfig:
    sustained_write_rate_bytes_per_second: float = 1 * MB
    sustained_duration_seconds: float = 30 * 60
    daily_write_threshold_bytes: int = 20 * GB


@dataclass(slots=True)
class _SubjectState:
    continuous_high_write_seconds: float = 0.0
    daily_total_bytes: int = 0
    sustained_alerted: bool = False
    daily_alerted: bool = False


class AlertEngine:
    def __init__(self, config: AlertConfig | None = None) -> None:
        self.config = config or AlertConfig()
        self._states: dict[str, _SubjectState] = {}

    def evaluate(self, samples: list[ProcessSample] | tuple[ProcessSample, ...]) -> list[AlertEvent]:
        events: list[AlertEvent] = []
        for sample in samples:
            key = sample.identity.app_key
            state = self._states.setdefault(key, _SubjectState())
            state.daily_total_bytes += max(sample.write_delta, 0)

            if state.daily_total_bytes >= self.config.daily_write_threshold_bytes and not state.daily_alerted:
                state.daily_alerted = True
                events.append(
                    AlertEvent(
                        timestamp=sample.timestamp,
                        alert_type="daily_write_threshold",
                        subject_key=key,
                        message="Daily write total threshold exceeded.",
                        observed_value=float(state.daily_total_bytes),
                        threshold=float(self.config.daily_write_threshold_bytes),
                    )
                )

            if sample.gap_status == GapStatus.SUSPENDED_GAP_DETECTED:
                state.continuous_high_write_seconds = 0.0
                continue

            rate = sample.write_delta / sample.sample_gap_seconds if sample.sample_gap_seconds > 0 else 0.0
            if rate >= self.config.sustained_write_rate_bytes_per_second:
                state.continuous_high_write_seconds += sample.sample_gap_seconds
            else:
                state.continuous_high_write_seconds = 0.0
                state.sustained_alerted = False

            if (
                state.continuous_high_write_seconds >= self.config.sustained_duration_seconds
                and not state.sustained_alerted
            ):
                state.sustained_alerted = True
                events.append(
                    AlertEvent(
                        timestamp=sample.timestamp,
                        alert_type="sustained_write_rate",
                        subject_key=key,
                        message="Sustained write rate threshold exceeded.",
                        observed_value=rate,
                        threshold=self.config.sustained_write_rate_bytes_per_second,
                        metadata={"duration_seconds": state.continuous_high_write_seconds},
                    )
                )
        return events
