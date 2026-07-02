from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any


class GapStatus(StrEnum):
    NORMAL = "normal"
    FIRST_SAMPLE = "first_sample"
    SUSPENDED_GAP_DETECTED = "suspended_gap_detected"
    COUNTER_RESET = "counter_reset"


@dataclass(frozen=True, slots=True)
class ProcessIdentity:
    pid: int
    create_time: float | None
    process_name: str
    executable_path: str | None = None

    @property
    def process_instance_key(self) -> tuple[int, float | None]:
        return (self.pid, self.create_time)

    @property
    def app_key(self) -> str:
        source = self.executable_path or self.process_name or f"pid:{self.pid}"
        normalized = source.strip().lower()
        return normalized or f"pid:{self.pid}"


@dataclass(frozen=True, slots=True)
class ProcessSample:
    timestamp: float
    platform: str
    identity: ProcessIdentity
    read_bytes_total: int
    write_bytes_total: int
    read_delta: int = 0
    write_delta: int = 0
    sample_gap_seconds: float = 0.0
    gap_status: GapStatus = GapStatus.FIRST_SAMPLE

    @property
    def pid(self) -> int:
        return self.identity.pid

    @property
    def process_name(self) -> str:
        return self.identity.process_name


@dataclass(frozen=True, slots=True)
class ProcessSnapshot:
    timestamp: float
    platform: str
    samples: tuple[ProcessSample, ...]
    successful_count: int
    skipped_count: int = 0
    inaccessible_count: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AppAggregate:
    app_key: str
    read_delta: int
    write_delta: int
    pids: tuple[int, ...]
    samples: tuple[ProcessSample, ...]


@dataclass(frozen=True, slots=True)
class AlertEvent:
    timestamp: float
    alert_type: str
    app_key: str
    display_name: str
    pid_list: tuple[int, ...]
    observed_value: float
    threshold: float
    recommended_user_action: str
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def subject_key(self) -> str:
        return self.app_key


@dataclass(frozen=True, slots=True)
class AppObservation:
    timestamp: float
    app_key: str
    display_name: str
    pids: tuple[int, ...]
    read_delta: int
    write_delta: int
    sample_gap_seconds: float
    gap_status: GapStatus
    write_rate_bytes_per_second: float
    rolling_total_bytes: int = 0


@dataclass(frozen=True, slots=True)
class CodexFileSample:
    path: Path
    exists: bool
    timestamp: float
    size_bytes: int = 0
    size_delta: int = 0
    observed_growth_total_bytes: int = 0
    observed_shrink_total_bytes: int = 0
    net_change_bytes: int = 0
    mtime: float | None = None
    same_size_mtime_change_count: int = 0
