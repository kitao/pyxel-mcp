"""Script diagnostics must never be mistaken for the harness result."""

import json
import os
import sys
import time

import pytest

from pyxel_mcp.dispatch import dispatch
from pyxel_mcp.server import read_palette, run
from tests.conftest import structured


@pytest.mark.parametrize("diagnostic", ["123", "{}", '{"ok":false,"errors":[]}'])
@pytest.mark.parametrize("tool", ["run", "read_palette"])
def test_exit_handler_json_does_not_replace_tool_result(tmp_path, diagnostic, tool):
    script = tmp_path / "game.py"
    script.write_text(
        "import atexit\n"
        "import pyxel\n"
        f"atexit.register(lambda: print({diagnostic!r}))\n"
        "pyxel.init(8, 8)\n"
        "pyxel.run(lambda: None, lambda: pyxel.cls(1))\n"
    )

    if tool == "run":
        result = structured(run(script=str(script), frames=2))
        assert result["frame_count"] == 2
        assert result["log"].strip() == diagnostic
    else:
        result = structured(read_palette(script=str(script)))
        assert result["palette_size"] >= 16
    assert result["ok"] is True
    assert result["errors"] == []


def test_native_non_utf8_diagnostics_stay_in_log(tmp_path):
    script = tmp_path / "game.py"
    script.write_text(
        "import os\n"
        "import pyxel\n"
        "os.write(1, b'output: \\xff\\n')\n"
        "os.write(2, b'error: \\xff\\n')\n"
        "pyxel.init(8, 8)\n"
        "pyxel.run(lambda: None, lambda: pyxel.cls(1))\n"
    )

    result = structured(run(script=str(script), frames=1))

    assert result["ok"] is True
    assert "output: \ufffd" in result["log"]
    assert "error: \ufffd" in result["log"]
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("statement", ["raise ValueError(name)", "sys.exit(name)"])
def test_undecodable_text_does_not_lose_the_reply(tmp_path, statement):
    script = tmp_path / "game.py"
    script.write_text(
        f"import sys\nname = '得点🎮' + chr(0xDC80)\n{statement}\n", encoding="utf-8"
    )

    result = structured(run(script=str(script), frames=1))

    assert "得点🎮?" in result["errors"][0]["message"]
    json.dumps(result, ensure_ascii=False).encode("utf-8")


def test_script_cannot_supply_a_result_by_printing_json_and_exiting(tmp_path):
    script = tmp_path / "game.py"
    script.write_text('print(\'{"ok":true,"errors":[]}\')\nraise SystemExit(0)\n')

    result = dispatch("read_palette", {"script": str(script)})

    assert result["ok"] is False
    assert "exited before the pyxel.run checkpoint" in result["errors"][0]["message"]


GAME = """
pyxel.init(8, 8)
n = 0
def update():
    global n
    n += 1
pyxel.run(update, lambda: pyxel.cls(n))
"""


@pytest.mark.parametrize(
    "leftover",
    [
        # A helper keeps the inherited stdout open after the game ends.
        (
            "import subprocess, sys\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'])\n"
        ),
        # The interpreter waits for ordinary threads before it exits.
        (
            "import threading, time\n"
            "threading.Thread(target=lambda: time.sleep(20)).start()\n"
        ),
        "import atexit, time\natexit.register(time.sleep, 20)\n",
        # Runs so late in shutdown that no other thread can end the process.
        "class Endless:\n    def __del__(self):\n        while True: pass\nx = Endless()\n",
    ],
    ids=["process", "thread", "atexit", "finalizer"],
)
def test_background_work_does_not_hold_back_the_result(tmp_path, leftover):
    script = tmp_path / "game.py"
    script.write_text(f"{leftover}import pyxel\n{GAME}")

    started = time.monotonic()
    result = structured(run(script=str(script), frames=3, timeout=10))

    assert result["ok"] is True, result["errors"]
    assert result["frame_count"] == 3
    assert time.monotonic() - started < 10


def test_native_crash_names_the_signal(tmp_path):
    script = tmp_path / "game.py"
    script.write_text("import os, signal\nos.kill(os.getpid(), signal.SIGTERM)\n")

    result = structured(run(script=str(script), frames=1))

    assert result["exit_status"] == "crashed"
    if sys.platform != "win32":
        assert "-15 (SIGTERM)" in result["errors"][0]["message"]


def test_direct_output_uses_plain_line_breaks(tmp_path):
    # Child processes end lines with CRLF on Windows, and progress bars use CR.
    script = tmp_path / "game.py"
    script.write_text(
        f"import os\nos.write(1, b'one\\r\\ntwo\\rthree\\n')\nimport pyxel\n{GAME}"
    )

    result = structured(run(script=str(script), frames=1))

    assert result["log"] == "one\ntwo\nthree\n"


def test_child_process_output_is_shortened_with_a_notice(tmp_path):
    script = tmp_path / "game.py"
    script.write_text(
        "import subprocess, sys\n"
        "print('before')\n"
        "code = 'for i in range(20000): print(\"line\", i)'\n"
        "subprocess.run([sys.executable, '-c', code], check=True)\n"
        f"import pyxel\n{GAME}"
    )

    result = structured(run(script=str(script), frames=1))

    assert result["ok"] is True, result["errors"]
    assert result["log"].startswith("before\nline 0\nline 1\n")
    assert result["log"].rstrip().endswith("line 19999")
    assert "bytes of output omitted" in result["log"]
    assert len(result["log"]) < 70 * 1024


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX pipe behavior")
def test_leftover_process_cannot_keep_writing_after_the_result(tmp_path):
    # Its output goes nowhere, so let the closed pipe end it.
    ended = tmp_path / "ended"
    helper = tmp_path / "helper.py"
    helper.write_text(
        "import os, pathlib, sys, time\n"
        "try:\n"
        "    for _ in range(200):\n"
        "        os.write(1, b'tick\\n')\n"
        "        time.sleep(0.05)\n"
        "except BrokenPipeError:\n"
        "    pathlib.Path(sys.argv[1]).touch()\n"
    )
    script = tmp_path / "game.py"
    script.write_text(
        "import subprocess, sys\n"
        f"subprocess.Popen([sys.executable, {str(helper)!r}, {str(ended)!r}])\n"
        f"import pyxel\n{GAME}"
    )

    result = structured(run(script=str(script), frames=3))

    assert result["ok"] is True, result["errors"]
    deadline = time.monotonic() + 5
    while not ended.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert ended.exists()


def test_unresponsive_game_is_terminated(tmp_path):
    pid_file = tmp_path / "pid"
    script = tmp_path / "game.py"
    script.write_text(
        "import os, pathlib, signal, time\n"
        f"pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid()))\n"
        # Neither timer can interrupt native code that ignores signals.
        "if hasattr(signal, 'pthread_sigmask'):\n"
        "    signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGALRM])\n"
        "time.sleep(60)\n"
    )

    result = dispatch("run", {"script": str(script), "frames": 1, "timeout": 1}, 2)

    assert result["exit_status"] == "timeout"
    assert "subprocess timed out" in result["errors"][0]["message"]
    if sys.platform != "win32":
        with pytest.raises(ProcessLookupError):
            os.kill(int(pid_file.read_text()), 0)
