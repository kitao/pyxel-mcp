"""sys.exit() ends a game like pyxel.quit() and must keep its observations."""

import os

import pytest

from pyxel_mcp.server import read_palette, run
from tests.conftest import structured

OBSERVE = [
    {"kind": "state", "last": 2, "attrs": ["n"]},
    {"kind": "state", "frame": "end", "attrs": ["n"]},
]


def _game(tmp_path, body: str):
    script = tmp_path / "game.py"
    script.write_text(f"import sys\nimport pyxel\npyxel.init(8, 8)\nn = 0\n{body}")
    return str(script)


def _callbacks(exit_call: str, *, where: str = "update") -> str:
    update_exit = f"    if n == 4: {exit_call}\n" if where == "update" else ""
    draw_exit = f"    if n == 4: {exit_call}\n" if where == "draw" else ""
    return (
        f"def update():\n    global n\n    n += 1\n{update_exit}"
        f"def draw():\n    pyxel.cls(n)\n{draw_exit}"
        "pyxel.run(update, draw)\n"
    )


@pytest.mark.parametrize("where", ["update", "draw"])
@pytest.mark.parametrize("call", ["sys.exit()", "sys.exit(0)", "exit()", "quit()"])
def test_exit_in_a_callback_keeps_completed_frames(tmp_path, call, where):
    script = _game(tmp_path, _callbacks(call, where=where))

    result = structured(run(script=script, frames=30, snapshots=OBSERVE, until="n > 9"))

    assert result["ok"] is True, result["errors"]
    assert result["exit_status"] == "ok"
    assert result["frame_count"] == 3
    assert [s["values"]["n"] for s in result["snapshots"]] == [2, 3, 3]
    assert result["until_met"] is False
    assert "sys.exit()" in result["log"]


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("sys.exit(3)", "script exited with status 3"),
        ("sys.exit('no save data')", "script exited: no save data"),
    ],
)
def test_failing_exit_is_reported_with_its_location(tmp_path, call, message):
    script = _game(tmp_path, _callbacks(call))

    result = structured(run(script=script, frames=30, snapshots=OBSERVE))

    assert result["ok"] is False
    assert result["exit_status"] == "crashed"
    assert result["frame_count"] == 3
    # Like any other game-loop crash, history survives and "end" is skipped.
    assert [s["values"]["n"] for s in result["snapshots"]] == [2, 3]
    (error,) = result["errors"]
    assert error["phase"] == "game_loop" and error["frame"] == 3
    assert error["message"] == message
    assert "in update" in error["traceback"]


def test_exit_from_a_manual_loop_keeps_presented_frames(tmp_path):
    script = _game(
        tmp_path,
        "while True:\n    n += 1\n    pyxel.cls(n)\n    pyxel.flip()\n"
        "    if n == 3: sys.exit()\n",
    )

    result = structured(run(script=script, frames=30, snapshots=OBSERVE))

    assert result["ok"] is True, result["errors"]
    assert result["frame_count"] == 3
    assert [s["values"]["n"] for s in result["snapshots"]] == [2, 3, 3]


@pytest.mark.parametrize("code", ["", "2"])
def test_exit_before_the_game_starts_is_an_error_with_its_output(tmp_path, code):
    script = tmp_path / "game.py"
    script.write_text(f"import sys\nprint('usage: game LEVEL')\nsys.exit({code})\n")

    result = structured(run(script=str(script), frames=5))

    assert result["ok"] is False
    assert result["exit_status"] == "crashed"
    assert result["errors"][0]["phase"] == "script_import"
    assert "before calling pyxel.run" in result["errors"][0]["message"]
    assert "usage: game LEVEL" in result["log"]

    reader = structured(read_palette(script=str(script)))
    assert reader["ok"] is False
    assert "before the pyxel.run checkpoint" in reader["errors"][0]["message"]


@pytest.mark.parametrize(
    "launcher",
    [
        "try:\n    start()\nfinally:\n    sys.exit()\n",
        "try:\n    start()\nexcept BaseException:\n    sys.exit(1)\n",
    ],
)
def test_launcher_exit_after_the_observation_is_not_a_failure(tmp_path, launcher):
    script = _game(
        tmp_path,
        f"def start():\n    pyxel.run(lambda: None, lambda: pyxel.cls(1))\n{launcher}",
    )

    result = structured(run(script=script, frames=3))
    assert result["ok"] is True, result["errors"]
    assert result["frame_count"] == 3

    reader = structured(read_palette(script=script))
    assert reader["ok"] is True, reader["errors"]


def test_missing_package_explains_the_server_environment(tmp_path):
    script = tmp_path / "game.py"
    script.write_text("import a_package_only_the_game_has\n")

    for reply in (run(script=str(script), frames=1), read_palette(script=str(script))):
        message = structured(reply)["errors"][0]["message"]
        assert "a_package_only_the_game_has" in message
        assert "uvx --with" in message


def test_exit_in_the_first_callback_is_an_orderly_stop(tmp_path):
    script = _game(tmp_path, "pyxel.run(sys.exit, lambda: pyxel.cls(1))\n")

    result = structured(run(script=script, frames=3))

    assert result["ok"] is True, result["errors"]
    assert result["frame_count"] == 0


@pytest.mark.parametrize(
    ("request_fields", "phase"),
    [
        (
            {"snapshots": [{"kind": "state", "frame": 1, "attrs": ["bad"]}]},
            "artifact",
        ),
        (
            {"snapshots": [{"kind": "state", "frame": "end", "attrs": ["bad"]}]},
            "artifact",
        ),
        ({"until": "bad == 1"}, "until"),
    ],
    ids=["frame", "end", "until"],
)
def test_exit_from_an_observed_property_is_not_a_success(
    tmp_path, request_fields, phase
):
    script = _game(
        tmp_path,
        "class App:\n"
        "    @property\n"
        "    def bad(self): sys.exit()\n"
        "    def update(self): pass\n"
        "    def draw(self): pyxel.cls(1)\n"
        "app = App()\n"
        "pyxel.run(app.update, app.draw)\n",
    )

    result = structured(run(script=script, frames=3, **request_fields))

    assert result["ok"] is False
    assert result["exit_status"] == "crashed"
    (error,) = result["errors"]
    assert error["phase"] == phase
    assert "sys.exit() interrupted" in error["message"]


@pytest.mark.skipif(not hasattr(os, "fork"), reason="requires os.fork")
def test_exit_of_a_forked_helper_does_not_replace_the_result(tmp_path):
    # The helper exits after the game has finished and before its process ends.
    script = tmp_path / "game.py"
    script.write_text(
        "import os, sys, threading, time\n"
        "if os.fork() == 0:\n"
        "    time.sleep(0.4)\n"
        "    sys.exit(0)\n"
        "threading.Thread(target=time.sleep, args=(0.8,)).start()\n"
        "import pyxel\npyxel.init(8, 8)\n"
        "pyxel.run(lambda: None, lambda: pyxel.cls(1))\n"
    )

    result = structured(run(script=str(script), frames=5))

    assert result["ok"] is True, result["errors"]
    assert result["frame_count"] == 5
