from __future__ import annotations

from abc import ABC, abstractmethod

from process_disk_write_watcher.models import ProcessSnapshot


class ProcessIoBackend(ABC):
    """Platform backend for cumulative process I/O counters."""

    @abstractmethod
    def sample(self) -> ProcessSnapshot:
        """Return one cumulative process I/O snapshot."""
