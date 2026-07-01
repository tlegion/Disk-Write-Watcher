from __future__ import annotations

import importlib
import platform

import pytest


def test_windows_backend_import_safe_on_macos() -> None:
    module = importlib.import_module("process_disk_write_watcher.backends.windows")

    assert hasattr(module, "WindowsBackend")


def test_macos_backend_import_safe_on_non_darwin_where_possible() -> None:
    module = importlib.import_module("process_disk_write_watcher.backends.macos")

    assert hasattr(module, "MacOSBackend")
    if platform.system() != "Darwin":
        with pytest.raises(RuntimeError, match="Darwin"):
            module.MacOSBackend()
