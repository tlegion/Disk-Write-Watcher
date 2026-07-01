from __future__ import annotations

import time
from dataclasses import replace

from process_disk_write_watcher.backends.base import ProcessIoBackend
from process_disk_write_watcher.models import AppAggregate, GapStatus, ProcessSample, ProcessSnapshot


def detect_gap(actual_gap_seconds: float, expected_interval_seconds: float) -> GapStatus:
    if expected_interval_seconds <= 0:
        return GapStatus.NORMAL
    if actual_gap_seconds > expected_interval_seconds * 2.5:
        return GapStatus.SUSPENDED_GAP_DETECTED
    return GapStatus.NORMAL


class ProcessSampler:
    def __init__(self, backend: ProcessIoBackend, expected_interval_seconds: float) -> None:
        self._backend = backend
        self._expected_interval_seconds = expected_interval_seconds
        self._previous_by_instance: dict[tuple[int, float | None], ProcessSample] = {}
        self._previous_monotonic: float | None = None

    def sample(self) -> ProcessSnapshot:
        monotonic_now = time.monotonic()
        raw = self._backend.sample()
        if self._previous_monotonic is None:
            gap = 0.0
            gap_status = GapStatus.FIRST_SAMPLE
        else:
            gap = monotonic_now - self._previous_monotonic
            gap_status = detect_gap(gap, self._expected_interval_seconds)

        enriched: list[ProcessSample] = []
        current: dict[tuple[int, float | None], ProcessSample] = {}
        for sample in raw.samples:
            key = sample.identity.process_instance_key
            previous = self._previous_by_instance.get(key)
            read_delta = 0
            write_delta = 0
            status = gap_status
            if previous is None:
                status = GapStatus.FIRST_SAMPLE
            else:
                read_delta = sample.read_bytes_total - previous.read_bytes_total
                write_delta = sample.write_bytes_total - previous.write_bytes_total
                if read_delta < 0 or write_delta < 0:
                    read_delta = max(read_delta, 0)
                    write_delta = max(write_delta, 0)
                    status = GapStatus.COUNTER_RESET
            enriched_sample = replace(
                sample,
                read_delta=read_delta,
                write_delta=write_delta,
                sample_gap_seconds=gap,
                gap_status=status,
            )
            enriched.append(enriched_sample)
            current[key] = enriched_sample

        self._previous_by_instance = current
        self._previous_monotonic = monotonic_now
        return replace(raw, samples=tuple(enriched), successful_count=len(enriched))


def aggregate_by_app(samples: tuple[ProcessSample, ...] | list[ProcessSample]) -> dict[str, AppAggregate]:
    grouped: dict[str, list[ProcessSample]] = {}
    for sample in samples:
        grouped.setdefault(sample.identity.app_key, []).append(sample)
    return {
        app_key: AppAggregate(
            app_key=app_key,
            read_delta=sum(sample.read_delta for sample in app_samples),
            write_delta=sum(sample.write_delta for sample in app_samples),
            pids=tuple(sorted({sample.pid for sample in app_samples})),
            samples=tuple(app_samples),
        )
        for app_key, app_samples in grouped.items()
    }
