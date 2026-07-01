from __future__ import annotations

import platform

from process_disk_write_watcher.backends.base import ProcessIoBackend


def default_backend() -> ProcessIoBackend:
    system = platform.system()
    if system == "Darwin":
        from process_disk_write_watcher.backends.macos import MacOSBackend

        return MacOSBackend()
    if system == "Windows":
        from process_disk_write_watcher.backends.windows import WindowsBackend

        return WindowsBackend()
    raise RuntimeError(f"Unsupported platform for real process I/O backend: {system}")
