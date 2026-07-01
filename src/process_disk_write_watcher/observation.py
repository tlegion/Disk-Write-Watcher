from __future__ import annotations

from collections import deque
from dataclasses import replace
from pathlib import PurePath, PureWindowsPath

from process_disk_write_watcher.models import AppObservation, GapStatus, ProcessSample
from process_disk_write_watcher.sampler import aggregate_by_app


def display_name_for_app(app_key: str) -> str:
    if ".app/" in app_key.lower() or app_key.lower().endswith(".app"):
        parts = app_key.replace("\\", "/").split("/")
        for part in parts:
            if part.lower().endswith(".app"):
                return part[:-4] or part

    if "\\" in app_key or ":" in app_key:
        name = PureWindowsPath(app_key).name
    else:
        name = PurePath(app_key).name
    if name.lower().endswith(".exe"):
        name = name[:-4]
    if "." in name:
        stem = name.rsplit(".", 1)[0]
        return stem or name
    return name or app_key


def observations_from_samples(samples: tuple[ProcessSample, ...] | list[ProcessSample]) -> tuple[AppObservation, ...]:
    observations: list[AppObservation] = []
    for aggregate in aggregate_by_app(samples).values():
        representative = aggregate.samples[0]
        gap_seconds = max((sample.sample_gap_seconds for sample in aggregate.samples), default=0.0)
        statuses = {sample.gap_status for sample in aggregate.samples}
        if GapStatus.SUSPENDED_GAP_DETECTED in statuses:
            gap_status = GapStatus.SUSPENDED_GAP_DETECTED
        elif GapStatus.COUNTER_RESET in statuses:
            gap_status = GapStatus.COUNTER_RESET
        elif GapStatus.FIRST_SAMPLE in statuses:
            gap_status = GapStatus.FIRST_SAMPLE
        else:
            gap_status = GapStatus.NORMAL
        rate = aggregate.write_delta / gap_seconds if gap_seconds > 0 else 0.0
        display_source = representative.identity.executable_path or aggregate.app_key
        observations.append(
            AppObservation(
                timestamp=representative.timestamp,
                app_key=aggregate.app_key,
                display_name=display_name_for_app(display_source),
                pids=aggregate.pids,
                read_delta=aggregate.read_delta,
                write_delta=aggregate.write_delta,
                sample_gap_seconds=gap_seconds,
                gap_status=gap_status,
                write_rate_bytes_per_second=rate,
            )
        )
    return tuple(observations)


class RollingWriteWindow:
    def __init__(self, window_seconds: float) -> None:
        self.window_seconds = window_seconds
        self._entries_by_app: dict[str, deque[tuple[float, int]]] = {}

    def add(self, observation: AppObservation) -> AppObservation:
        entries = self._entries_by_app.setdefault(observation.app_key, deque())
        positive_delta = max(observation.write_delta, 0)
        entries.append((observation.timestamp, positive_delta))
        self._prune(observation.app_key, observation.timestamp)
        total = sum(delta for _, delta in entries)
        return replace(observation, rolling_total_bytes=total)

    def total_for(self, app_key: str, now: float) -> int:
        self._prune(app_key, now)
        return sum(delta for _, delta in self._entries_by_app.get(app_key, ()))

    def _prune(self, app_key: str, now: float) -> None:
        cutoff = now - self.window_seconds
        entries = self._entries_by_app.get(app_key)
        if not entries:
            return
        while entries and entries[0][0] < cutoff:
            entries.popleft()
