from __future__ import annotations

from dataclasses import dataclass, field

from process_disk_write_watcher.config import GIB, MIB
from process_disk_write_watcher.formatting import bytes_per_second_to_mib_per_second, bytes_to_gib
from process_disk_write_watcher.models import AlertEvent, AppObservation, GapStatus

MB = MIB
GB = GIB


@dataclass(frozen=True, slots=True)
class AlertConfig:
    sustained_write_rate_bytes_per_second: float = 1.0 * MB
    sustained_duration_seconds: float = 30 * 60
    rolling_total_threshold_bytes: float = 20.0 * GB


@dataclass(slots=True)
class _SubjectState:
    continuous_high_write_seconds: float = 0.0
    sustained_alerted: bool = False
    rolling_alerted: bool = False


class AlertEngine:
    def __init__(self, config: AlertConfig | None = None) -> None:
        self.config = config or AlertConfig()
        self._states: dict[str, _SubjectState] = {}

    def evaluate(self, observations: list[AppObservation] | tuple[AppObservation, ...]) -> list[AlertEvent]:
        events: list[AlertEvent] = []
        for observation in observations:
            state = self._states.setdefault(observation.app_key, _SubjectState())

            if (
                observation.rolling_total_bytes >= self.config.rolling_total_threshold_bytes
                and not state.rolling_alerted
            ):
                state.rolling_alerted = True
                events.append(
                    AlertEvent(
                        timestamp=observation.timestamp,
                        alert_type="rolling_total",
                        app_key=observation.app_key,
                        display_name=observation.display_name,
                        pid_list=observation.pids,
                        observed_value=float(observation.rolling_total_bytes),
                        threshold=float(self.config.rolling_total_threshold_bytes),
                        recommended_user_action="Review the app's recent disk activity and pause or quit it if unexpected.",
                        metadata={
                            "window": "24h",
                            "observed_gib": bytes_to_gib(observation.rolling_total_bytes),
                            "threshold_gib": bytes_to_gib(self.config.rolling_total_threshold_bytes),
                        },
                    )
                )
            elif observation.rolling_total_bytes < self.config.rolling_total_threshold_bytes:
                state.rolling_alerted = False

            if observation.gap_status == GapStatus.SUSPENDED_GAP_DETECTED:
                state.continuous_high_write_seconds = 0.0
                state.sustained_alerted = False
                continue

            if observation.write_rate_bytes_per_second >= self.config.sustained_write_rate_bytes_per_second:
                state.continuous_high_write_seconds += observation.sample_gap_seconds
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
                        timestamp=observation.timestamp,
                        alert_type="sustained_rate",
                        app_key=observation.app_key,
                        display_name=observation.display_name,
                        pid_list=observation.pids,
                        observed_value=observation.write_rate_bytes_per_second,
                        threshold=self.config.sustained_write_rate_bytes_per_second,
                        recommended_user_action="Review the app and stop the workload if sustained writes are unexpected.",
                        metadata={
                            "duration_seconds": state.continuous_high_write_seconds,
                            "observed_mib_per_second": bytes_per_second_to_mib_per_second(
                                observation.write_rate_bytes_per_second
                            ),
                            "threshold_mib_per_second": bytes_per_second_to_mib_per_second(
                                self.config.sustained_write_rate_bytes_per_second
                            ),
                        },
                    )
                )
        return events
