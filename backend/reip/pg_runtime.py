"""Resolve the optional private PostgreSQL 16 runtime in the local workspace."""

import re
from pathlib import Path

from .storage import _plain_path, _validate_ancestors


def gis_binary_dir(data: Path) -> Path:
    workspace = data / "gis-runtime"
    marker = workspace / "active-bin.txt"
    if not marker.exists() and not marker.is_symlink():
        directory = workspace / "pgsql" / "bin"
        _validate_ancestors(directory)
        return directory

    _validate_ancestors(workspace)
    _plain_path(marker, directory=False)
    if marker.stat().st_size > 64:
        raise RuntimeError("Invalid private PostgreSQL runtime selection.")
    release = marker.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"pgsql-16\.\d+(?:-[a-z0-9]+)?", release):
        raise RuntimeError("Select a project-local PostgreSQL 16 runtime.")
    directory = workspace / release / "bin"
    _validate_ancestors(directory)
    _plain_path(directory / "postgres.exe", directory=False)
    return directory
