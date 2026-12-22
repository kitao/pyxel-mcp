import os
import subprocess
import sys
from pathlib import Path


def test_instructions_present():
    # Resolve relative to this file so the test works regardless of CWD.
    repo_root = Path(__file__).parent.parent.parent
    text = (repo_root / "src/pyxel_mcp/instructions.md").read_text(encoding="utf-8")
    for marker in [
        "## Contract",
        "## Tools",
        "## Resources",
        "pyxel://run-snapshots-schema",
    ]:
        assert marker in text, f"missing section: {marker}"


def test_instructions_match_the_tool_surface():
    repo_root = Path(__file__).parent.parent.parent
    text = (repo_root / "src/pyxel_mcp/instructions.md").read_text(encoding="utf-8")

    for tool in [
        "`run`",
        "`validate`",
        "`pyxel_info`",
        "`lookup_api`",
        "`read_palette`",
        "`read_image`",
        "`read_tilemap`",
        "`read_audio`",
        "`diff_frames`",
    ]:
        assert tool in text

    for removed in [
        "read_animation",
        "layout",
        "ASSERT PASS",
        "hierarchy hints",
        "contrast warnings",
        "pyxel://api-reference",
    ]:
        assert removed not in text


def test_run_examples_do_not_show_relative_artifact_paths():
    from pyxel_mcp.server import run as run_tool

    repo_root = Path(__file__).parent.parent.parent
    schema = (repo_root / "src/pyxel_mcp/_resources/run-snapshots-schema.md").read_text(
        encoding="utf-8"
    )
    doc = run_tool.__doc__ or ""

    assert '"output": "out.png"' not in doc
    assert '"output": "clip.gif"' not in doc
    assert '"output": "<path>.png"' not in schema
    assert '"output_pattern": "<path>/{frame}_screen.png"' not in schema
    assert '"output": "<path>.gif"' not in schema


def test_server_works_when_the_default_encoding_is_not_utf8(tmp_path):
    """Japanese Windows defaults to cp932, which cannot decode the packaged text."""
    script = tmp_path / "game.py"
    script.write_text(
        "import pyxel\npyxel.init(8, 8, title='\u30b2\u30fc\u30e0')\n"
        "print('\u5f97\u70b9')\npyxel.run(lambda: None, lambda: pyxel.cls(1))\n",
        encoding="utf-8",
    )
    code = """
import asyncio, locale, sys
from pathlib import Path
import pyxel_mcp
from pyxel_mcp import server

assert locale.getencoding().lower().replace("-", "") != "utf8"
root = Path(pyxel_mcp.__file__).parent
assert server.mcp.instructions == (root / "instructions.md").read_text("utf-8")
schema = asyncio.run(server.mcp.read_resource("pyxel://run-snapshots-schema"))
expected = (root / "_resources/run-snapshots-schema.md").read_text("utf-8")
assert next(iter(schema)).content == expected
result = server.run(script=sys.argv[1], frames=1).structured_content
assert result["ok"] and "\\u5f97\\u70b9" in result["log"], result
"""
    env = {
        **os.environ,
        "LC_ALL": "C",
        "PYTHONUTF8": "0",
        "PYTHONCOERCECLOCALE": "0",
    }
    result = subprocess.run(
        [sys.executable, "-c", code, str(script)],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
