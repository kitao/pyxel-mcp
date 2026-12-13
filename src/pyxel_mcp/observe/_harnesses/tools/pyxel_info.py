"""pyxel_info() — discovery."""

from __future__ import annotations

import sys
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version
from pathlib import Path
from typing import Any

from pyxel_mcp.api import stub_path
from pyxel_mcp.observe._harnesses._common.error_capture import make_validation_error
from pyxel_mcp.observe._harnesses._common.pyxel_patcher import (
    frame_clock,
    headless_step,
)


def _description(path: Path) -> str | None:
    """Read the `# desc:` or `# title:` header that Pyxel apps use."""
    fields: dict[str, str] = {}
    try:
        with path.open(encoding="utf-8") as source:
            for line in source:
                if not line.startswith("#"):
                    break
                key, sep, value = line[1:].partition(":")
                if sep:
                    fields.setdefault(key.strip().lower(), value.strip())
    except (OSError, UnicodeDecodeError):
        return None
    return fields.get("desc") or fields.get("title") or None


def _examples() -> list[dict[str, Any]]:
    """Locate Pyxel example scripts shipped with the package."""
    import pyxel

    examples_dir = Path(pyxel.__file__).parent / "examples"
    if not examples_dir.is_dir():
        return []
    out = []
    for pattern in ("*.py", "cube/*.py"):
        for path in sorted(examples_dir.glob(pattern)):
            name = path.relative_to(examples_dir).with_suffix("").as_posix()
            out.append(
                {"name": name, "path": str(path), "description": _description(path)}
            )
    return out


def _safe_version(pkg: str, errors: list[dict[str, Any]]) -> str:
    try:
        return _pkg_version(pkg)
    except PackageNotFoundError as e:
        errors.append(make_validation_error(f"package metadata not found: {pkg}: {e}"))
        return "unknown"


def run(payload: dict[str, Any]) -> dict[str, Any]:
    """Return version + resource discovery info. Degrades gracefully on broken envs.

    If `import pyxel` fails or `importlib.metadata` cannot find a package, we
    report it through the `errors` channel rather than letting the exception
    bubble to main.py's catch-all (which would mislabel the phase as
    `script_import` — pyxel_info has no script context).

    Result includes `ok: bool` — True iff `len(errors) == 0`.
    """
    errors: list[dict[str, Any]] = []
    try:
        base_path = stub_path("pyxel")
        cube_path = stub_path("pyxel.cube")
        stubs = str(base_path) if base_path.is_file() else ""
        cube_stubs = str(cube_path) if cube_path.is_file() else ""
        examples = _examples()
        step = headless_step()
        clock = frame_clock(step)
        supports_step = step is not None
    except (ImportError, FileNotFoundError) as e:
        stubs = ""
        cube_stubs = ""
        examples = []
        clock = supports_step = None
        errors.append(make_validation_error(f"pyxel module import failed: {e}"))

    # Resolve versions eagerly — _safe_version may append to `errors`, so compute
    # `ok` after both calls have completed.
    pyxel_mcp_version = _safe_version("pyxel-mcp", errors)
    pyxel_version = _safe_version("pyxel", errors)

    return {
        "ok": len(errors) == 0,
        "pyxel_mcp_version": pyxel_mcp_version,
        "pyxel_version": pyxel_version,
        "python_version": sys.version.split()[0],
        "headless_frame_stepping": supports_step,
        "default_clock": clock,
        "stubs_path": stubs,
        "cube_stubs_path": cube_stubs,
        "examples": examples,
        "resources": {
            "default_palette": "pyxel://palette/default",
            "examples": "pyxel://examples/{name}",
            "cube_examples": "pyxel://examples/cube/{name}",
            "run_snapshots_schema": "pyxel://run-snapshots-schema",
            "validation_patterns": "pyxel://validation-patterns",
        },
        "errors": errors,
    }
