from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
from pathlib import PurePath, PureWindowsPath

from process_disk_write_watcher.models import AppObservation, GapStatus, ProcessIdentity, ProcessSample


@dataclass(frozen=True, slots=True)
class AppIdentity:
    app_key: str
    display_name: str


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


def app_identity_for_process(identity: ProcessIdentity) -> AppIdentity:
    source = identity.executable_path or identity.process_name or f"pid:{identity.pid}"
    normalized_source = source.strip()
    normalized_path = normalized_source.replace("\\", "/")
    lower_path = normalized_path.lower()
    app_index = lower_path.find(".app/")
    if app_index >= 0:
        bundle_path = normalized_path[: app_index + 4]
        return AppIdentity(app_key=bundle_path.lower(), display_name=display_name_for_app(bundle_path))
    if lower_path.endswith(".app"):
        return AppIdentity(app_key=normalized_path.lower(), display_name=display_name_for_app(normalized_path))
    return AppIdentity(app_key=normalized_source.lower(), display_name=display_name_for_app(normalized_source))


def observations_from_samples(samples: tuple[ProcessSample, ...] | list[ProcessSample]) -> tuple[AppObservation, ...]:
    observations: list[AppObservation] = []
    grouped: dict[str, tuple[AppIdentity, list[ProcessSample]]] = {}
    for sample in samples:
        app_identity = app_identity_for_process(sample.identity)
        if app_identity.app_key not in grouped:
            grouped[app_identity.app_key] = (app_identity, [])
        grouped[app_identity.app_key][1].append(sample)

    for app_identity, app_samples in grouped.values():
        representative = app_samples[0]
        gap_seconds = max((sample.sample_gap_seconds for sample in app_samples), default=0.0)
        statuses = {sample.gap_status for sample in app_samples}
        if GapStatus.SUSPENDED_GAP_DETECTED in statuses:
            gap_status = GapStatus.SUSPENDED_GAP_DETECTED
        elif GapStatus.COUNTER_RESET in statuses:
            gap_status = GapStatus.COUNTER_RESET
        elif GapStatus.FIRST_SAMPLE in statuses:
            gap_status = GapStatus.FIRST_SAMPLE
        else:
            gap_status = GapStatus.NORMAL
        read_delta = sum(sample.read_delta for sample in app_samples)
        write_delta = sum(sample.write_delta for sample in app_samples)
        rate = write_delta / gap_seconds if gap_seconds > 0 else 0.0
        observations.append(
            AppObservation(
                timestamp=representative.timestamp,
                app_key=app_identity.app_key,
                display_name=app_identity.display_name,
                pids=tuple(sorted({sample.pid for sample in app_samples})),
                read_delta=read_delta,
                write_delta=write_delta,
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
        self._metadata_by_app: dict[str, tuple[str, tuple[int, ...], float]] = {}

    def add(self, observation: AppObservation) -> AppObservation:
        entries = self._entries_by_app.setdefault(observation.app_key, deque())
        positive_delta = max(observation.write_delta, 0)
        entries.append((observation.timestamp, positive_delta))
        self._metadata_by_app[observation.app_key] = (
            observation.display_name,
            observation.pids,
            observation.timestamp,
        )
        self._prune(observation.app_key, observation.timestamp)
        total = sum(delta for _, delta in entries)
        return replace(observation, rolling_total_bytes=total)

    def total_for(self, app_key: str, now: float) -> int:
        self._prune(app_key, now)
        return sum(delta for _, delta in self._entries_by_app.get(app_key, ()))

    def totals(self, now: float) -> tuple[AppObservation, ...]:
        observations: list[AppObservation] = []
        for app_key in list(self._entries_by_app):
            self._prune(app_key, now)
            total = sum(delta for _, delta in self._entries_by_app.get(app_key, ()))
            if total <= 0:
                continue
            display_name, pids, last_seen = self._metadata_by_app.get(app_key, (display_name_for_app(app_key), (), now))
            observations.append(
                AppObservation(
                    timestamp=last_seen,
                    app_key=app_key,
                    display_name=display_name,
                    pids=pids,
                    read_delta=0,
                    write_delta=0,
                    sample_gap_seconds=0.0,
                    gap_status=GapStatus.NORMAL,
                    write_rate_bytes_per_second=0.0,
                    rolling_total_bytes=total,
                )
            )
        return tuple(observations)

    def _prune(self, app_key: str, now: float) -> None:
        cutoff = now - self.window_seconds
        entries = self._entries_by_app.get(app_key)
        if not entries:
            return
        while entries and entries[0][0] < cutoff:
            entries.popleft()
        if not entries:
            self._entries_by_app.pop(app_key, None)
            self._metadata_by_app.pop(app_key, None)
