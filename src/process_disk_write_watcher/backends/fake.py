from __future__ import annotations

from collections.abc import Iterable

from process_disk_write_watcher.backends.base import ProcessIoBackend
from process_disk_write_watcher.models import ProcessIdentity, ProcessSample, ProcessSnapshot


class FakeBackend(ProcessIoBackend):
    def __init__(
        self,
        snapshots: Iterable[ProcessSnapshot] | None = None,
        *,
        platform: str = "fake",
    ) -> None:
        self._snapshots = list(snapshots or [])
        self._platform = platform
        self._index = 0

    @classmethod
    def from_rows(cls, rows_by_snapshot: Iterable[Iterable[dict]]) -> "FakeBackend":
        snapshots: list[ProcessSnapshot] = []
        for rows in rows_by_snapshot:
            samples = []
            timestamp = 0.0
            for row in rows:
                timestamp = float(row["timestamp"])
                identity = ProcessIdentity(
                    pid=int(row["pid"]),
                    create_time=row.get("create_time"),
                    process_name=str(row.get("process_name", f"pid-{row['pid']}")),
                    executable_path=row.get("executable_path"),
                )
                samples.append(
                    ProcessSample(
                        timestamp=timestamp,
                        platform="fake",
                        identity=identity,
                        read_bytes_total=int(row.get("read_bytes_total", 0)),
                        write_bytes_total=int(row.get("write_bytes_total", 0)),
                    )
                )
            snapshots.append(
                ProcessSnapshot(
                    timestamp=timestamp,
                    platform="fake",
                    samples=tuple(samples),
                    successful_count=len(samples),
                )
            )
        return cls(snapshots)

    def sample(self) -> ProcessSnapshot:
        if not self._snapshots:
            return ProcessSnapshot(
                timestamp=0.0,
                platform=self._platform,
                samples=(),
                successful_count=0,
            )
        snapshot = self._snapshots[min(self._index, len(self._snapshots) - 1)]
        self._index += 1
        return snapshot
