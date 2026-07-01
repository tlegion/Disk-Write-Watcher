from __future__ import annotations

from pathlib import Path

from process_disk_write_watcher.paths import ensure_runtime_dirs, project_root

STOP_REQUEST_FILENAME = "stop.request"


def runtime_root(root: Path | str | None = None) -> Path:
    return project_root(root)


def stop_request_path(root: Path | str | None = None) -> Path:
    return runtime_root(root) / "state" / STOP_REQUEST_FILENAME


def create_stop_request(root: Path | str | None = None) -> Path:
    paths = ensure_runtime_dirs(root)
    path = paths["state"] / STOP_REQUEST_FILENAME
    path.write_text("stop\n", encoding="utf-8")
    return path


def clear_stop_request(root: Path | str | None = None) -> bool:
    path = stop_request_path(root)
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True


def stop_requested(root: Path | str | None = None) -> bool:
    return stop_request_path(root).is_file()
