from __future__ import annotations

from process_disk_write_watcher.formatting import bytes_per_second_to_mib_per_second, bytes_to_gib, bytes_to_mib


def test_bytes_to_mib_and_gib_display_values() -> None:
    assert bytes_to_mib(1024 * 1024) == 1.0
    assert bytes_to_gib(1024 * 1024 * 1024) == 1.0
    assert bytes_to_mib(1536 * 1024) == 1.5


def test_bytes_per_second_to_mib_per_second_display_value() -> None:
    assert bytes_per_second_to_mib_per_second(2 * 1024 * 1024) == 2.0
