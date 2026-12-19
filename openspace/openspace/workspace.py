"""Resolve workspace paths and writable storage without importing the runtime."""

from __future__ import annotations

import os
from pathlib import Path


# Parent of the package. A wheel installs here under site-packages.
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def is_source_checkout(root: Path | None = None) -> bool:
    candidate = root if root is not None else PROJECT_ROOT
    return (candidate / "pyproject.toml").is_file() and (
        candidate / "openspace" / "__init__.py"
    ).is_file()


def data_home_override() -> Path | None:
    """Return the configured data directory, if any."""
    for name in ("OPENSPACE_HOME", "OPENSPACE_DATA_DIR"):
        raw = os.environ.get(name, "").strip()
        if raw:
            return Path(raw).expanduser().resolve()
    return None


def get_data_home(*, create: bool = False) -> Path:
    """Return the data directory for stores without an explicit workspace."""
    path = data_home_override()
    if path is None:
        root = PROJECT_ROOT if is_source_checkout() else Path.home()
        path = (root / ".openspace").resolve()
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def get_default_db_path(*, create: bool = True) -> Path:
    """Default SQLite file shared by skills, tool quality, and cloud metadata."""
    return get_data_home(create=create) / "openspace.db"


def get_cache_dir(name: str, *, create: bool = False) -> Path:
    path = get_data_home() / name
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def get_log_dir(*, create: bool = True) -> Path:
    path = get_data_home() / "logs"
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def resolve_workspace_dir(workspace_dir: str | Path | None = None) -> str | None:
    """Prefer an explicit workspace over the environment; keep legacy defaults otherwise."""
    value = workspace_dir or os.environ.get("OPENSPACE_WORKSPACE")
    if not value or not str(value).strip():
        return None
    return str(Path(value).expanduser().resolve())
