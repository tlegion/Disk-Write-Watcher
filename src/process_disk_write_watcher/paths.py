from __future__ import annotations

from pathlib import Path

RUNTIME_DIRS = ("state", "logs", "exports")
PROJECT_MARKER = "pyproject.toml"


def _walk_for_project_root(start: Path) -> Path | None:
    current = start.resolve()
    if current.is_file():
        current = current.parent
    for candidate in (current, *current.parents):
        if (candidate / PROJECT_MARKER).is_file():
            return candidate
    return None


def project_root(explicit_root: Path | str | None = None, start: Path | None = None) -> Path:
    if explicit_root is not None:
        return Path(explicit_root).expanduser().resolve()

    package_root = Path(__file__).resolve()
    from_package = _walk_for_project_root(package_root)
    if from_package is not None:
        return from_package

    from_start = _walk_for_project_root(start or Path.cwd())
    if from_start is not None:
        return from_start

    return (start or Path.cwd()).resolve()


def ensure_runtime_dirs(root: Path | str | None = None) -> dict[str, Path]:
    base = project_root(root)
    created: dict[str, Path] = {}
    for name in RUNTIME_DIRS:
        path = base / name
        path.mkdir(parents=True, exist_ok=True)
        created[name] = path
    return created
