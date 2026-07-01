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
    subject_key: str
    message: str
    observed_value: float
    threshold: float
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CodexFileSample:
    path: Path
    exists: bool
    timestamp: float
    size_bytes: int = 0
    size_delta: int = 0
    observed_positive_growth: bool = False
    observed_shrink_or_truncate: bool = False
    net_change: int = 0
    mtime: float | None = None
    same_size_mtime_changed: bool = False
