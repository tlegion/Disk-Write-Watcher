from __future__ import annotations

from pathlib import Path

RUNTIME_DIRS = ("state", "logs", "exports")


def project_root() -> Path:
    return Path.cwd()


def ensure_runtime_dirs(root: Path | None = None) -> dict[str, Path]:
    base = root or project_root()
    created: dict[str, Path] = {}
    for name in RUNTIME_DIRS:
        path = base / name
        path.mkdir(parents=True, exist_ok=True)
        created[name] = path
    return created
