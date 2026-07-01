from __future__ import annotations

import platform
import time

from process_disk_write_watcher.backends.base import ProcessIoBackend
from process_disk_write_watcher.models import ProcessIdentity, ProcessSample, ProcessSnapshot


class WindowsBackend(ProcessIoBackend):
    """Windows backend boundary using psutil when running on Windows."""

    def __init__(self) -> None:
        if platform.system() != "Windows":
            raise RuntimeError("WindowsBackend is only available on Windows")
        try:
            import psutil
        except ImportError as exc:
            raise RuntimeError("WindowsBackend requires optional dependency psutil") from exc
        self._psutil = psutil

    def sample(self) -> ProcessSnapshot:
        timestamp = time.time()
        samples: list[ProcessSample] = []
        skipped = 0
        inaccessible = 0

        for proc in self._psutil.process_iter(["pid", "name", "exe", "create_time"]):
            try:
                counters = proc.io_counters()
                info = proc.info
                identity = ProcessIdentity(
                    pid=int(info["pid"]),
                    create_time=info.get("create_time"),
                    process_name=info.get("name") or f"pid-{info['pid']}",
                    executable_path=info.get("exe"),
                )
                samples.append(
                    ProcessSample(
                        timestamp=timestamp,
                        platform="windows",
                        identity=identity,
                        read_bytes_total=int(counters.read_bytes),
                        write_bytes_total=int(counters.write_bytes),
                    )
                )
            except (self._psutil.NoSuchProcess, self._psutil.ZombieProcess):
                skipped += 1
            except self._psutil.AccessDenied:
                inaccessible += 1

        return ProcessSnapshot(
            timestamp=timestamp,
            platform="windows",
            samples=tuple(samples),
            successful_count=len(samples),
            skipped_count=skipped,
            inaccessible_count=inaccessible,
            metadata={"backend": "psutil"},
        )
