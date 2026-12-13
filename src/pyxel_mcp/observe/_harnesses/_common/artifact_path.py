"""Validation helpers for caller-requested artifact output paths."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any


def absolute_path_error(value: Any, field: str) -> str | None:
    """Return a validation message when `value` is not an absolute path."""
    if not isinstance(value, str) or not value:
        return f"`{field}` must be a non-empty str"
    if not Path(value).is_absolute():
        return f"`{field}` must be an absolute path"
    return None


def _identity(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_dev, stat.st_ino


class OutputFiles:
    """Prevent two captures from silently returning the same, overwritten file."""

    def __init__(self):
        self._paths: set[Path] = set()
        self._files: set[tuple[int, int]] = set()

    def reserve(self, path: Path) -> None:
        resolved = path.resolve()
        identity = _identity(resolved)
        if resolved in self._paths or identity in self._files:
            raise ValueError(f"duplicate snapshot output: {path}. Use distinct paths.")
        self._paths.add(resolved)
        if identity is not None:
            self._files.add(identity)

    def write(self, path: Path, capture: Callable[..., dict], *args, **kwargs) -> dict:
        # Some aliases only become visible once a file exists (case-insensitive
        # volumes). A last-N pattern also depends on the actual stop frame.
        self.reserve(path)
        result = capture(*args, **kwargs)
        identity = _identity(path)
        if identity is not None:
            self._files.add(identity)
        return result
