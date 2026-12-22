"""Script output stays bounded and behaves like a real console stream."""

import json

import pytest

from pyxel_mcp.observe._harnesses._common.output_log import OutputLog
from pyxel_mcp.server import run
from tests.conftest import structured


def _run(tmp_path, body: str, **kwargs):
    script = tmp_path / "game.py"
    script.write_text(body, encoding="utf-8")
    return structured(run(script=str(script), **{"frames": 3, **kwargs}))


def test_short_output_is_returned_unchanged():
    log = OutputLog()
    with log.capture():
        print("score", 10)
        print("得点 🎮")
    log.note("warning: careful")
    assert log.text() == "score 10\n得点 🎮\n[pyxel-mcp] warning: careful\n"


def test_long_output_keeps_both_ends():
    log = OutputLog()
    lines = [f"line {i} 得点\n" for i in range(20_000)]
    with log.capture():
        for line in lines:
            print(line, end="")
    text = log.text()

    assert text.startswith("line 0 得点\nline 1 ")
    assert text.endswith("line 19999 得点\n")
    assert "\ufffd" not in text
    kept = text.encode()
    total = sum(len(line.encode()) for line in lines)
    omitted = int(text.partition("[pyxel-mcp] ")[2].split()[0])
    # The notice is the only addition; a split character at each edge is lost.
    assert total - omitted <= len(kept) < 70 * 1024


def test_runaway_print_returns_a_small_reply_and_the_loop_location(tmp_path):
    result = _run(
        tmp_path,
        "import pyxel\npyxel.init(8, 8)\n"
        "def update():\n"
        "    while pyxel.frame_count == 2:\n"
        "        print('stuck')\n"
        "pyxel.run(update, lambda: pyxel.cls(1))\n",
        frames=10,
        timeout=1,
    )
    assert result["exit_status"] == "timeout"
    assert result["frame_count"] == 2
    assert "bytes of output omitted" in result["log"]
    assert len(json.dumps(result)) < 200_000
    traceback = result["errors"][0]["traceback"]
    assert "in update" in traceback
    assert "output_log.py" not in traceback


@pytest.mark.parametrize(
    "setup",
    [
        # Common ways to print Japanese on Windows, and to debug crashes.
        "sys.stdout.reconfigure(encoding='utf-8')",
        "sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')",
        "sys.stdout = io.TextIOWrapper(sys.stdout.detach(), encoding='utf-8')",
        "sys.stdout.buffer.write(b'raw\\n')",
        "faulthandler.enable()",
        "subprocess.run([sys.executable, '-c', ''], stdout=sys.stdout, check=True)",
        "io.TextIOWrapper(sys.stdout.buffer); gc.collect()",
        "print('\\udc80')",
    ],
)
def test_console_idioms_work(tmp_path, setup):
    result = _run(
        tmp_path,
        "import faulthandler, gc, io, subprocess, sys\nimport pyxel\n"
        f"{setup}\nprint('準備完了')\nsys.stdout.flush()\n"
        "pyxel.init(8, 8)\npyxel.run(lambda: None, lambda: pyxel.cls(1))\n",
    )
    assert result["ok"] is True, result["errors"]
    assert "準備完了" in result["log"]
