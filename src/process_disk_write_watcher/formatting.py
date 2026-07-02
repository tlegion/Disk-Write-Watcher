from __future__ import annotations

from process_disk_write_watcher.config import GIB, MIB


def bytes_to_mib(value: int | float) -> float:
    return round(float(value) / MIB, 3)


def bytes_to_gib(value: int | float) -> float:
    return round(float(value) / GIB, 3)


def bytes_per_second_to_mib_per_second(value: int | float) -> float:
    return bytes_to_mib(value)
