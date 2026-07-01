from __future__ import annotations

from dataclasses import dataclass

MIB = 1024 * 1024
GIB = 1024 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class Stage1Config:
    sample_interval_seconds: float = 300.0
    summary_interval_seconds: float = 1800.0
    sustained_write_threshold_bytes_per_second: float = 1.0 * MIB
    sustained_duration_seconds: float = 1800.0
    rolling_total_threshold_bytes: float = 20.0 * GIB
    rolling_window_seconds: float = 24 * 60 * 60
