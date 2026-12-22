import json
import re
import signal
import subprocess
import sys

import pytest
from PIL import Image

from tests.conftest import SCRIPTS

_HARNESS = "pyxel_mcp.observe._harnesses.main"

# Windows has no SIGALRM. Remove the POSIX timer to exercise that code path
# on every platform.
_WITHOUT_SIGALRM = f"""
import runpy, signal
vars(signal).pop("setitimer", None)
runpy.run_module({_HARNESS!r}, run_name="__main__", alter_sys=True)
"""

both_deadline_timers = pytest.mark.parametrize(
    "posix_timer",
    [
        pytest.param(
            True,
            marks=pytest.mark.skipif(
                not hasattr(signal, "setitimer"), reason="requires a POSIX timer"
            ),
        ),
        False,
    ],
)


def _run(subcommand: str, payload: dict, *, posix_timer: bool = True) -> dict:
    harness = ["-m", _HARNESS] if posix_timer else ["-c", _WITHOUT_SIGALRM]
    proc = subprocess.run(
        [sys.executable, *harness, subcommand],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert proc.returncode == 0, f"stderr: {proc.stderr}"
    return json.loads(proc.stdout)


def test_validate_via_subprocess():
    result = _run("validate", {"script": str(SCRIPTS / "minimal.py")})
    assert result["ok"] is True


@pytest.mark.parametrize(
    "fields",
    [
        {"frames": True},
        {"random_seed": 2**32},
        {"snapshots": [{"kind": "state"}]},
        {"snapshots": [{"kind": "state", "frame": 0, "unknown": 1}]},
        {"inputs": [{"frame": 0, "mouse_pos": [1]}]},
        {"inputs": [{"frame": 0, "buttons": ["init"]}]},
        {"inputs": [{"frame": 0, "axes": {"init": 0.5}}]},
        {"trace": [{"line": 3}]},
        {"trace": [{"line": 1}, {"line": 1}]},
        {"trace": [{"line": 1, "attrs": ["app.save()"]}]},
    ],
)
def test_invalid_requests_are_rejected_before_script_execution(tmp_path, fields):
    marker = tmp_path / "executed"
    script = tmp_path / "game.py"
    script.write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")

    result = _run("run", {"script": str(script), "frames": 1, **fields})

    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"
    assert not marker.exists()


def test_seed_repeats_noise_across_fresh_processes(tmp_path):
    script = tmp_path / "noise.py"
    script.write_text(
        "import pyxel\n"
        "pyxel.init(8, 8)\n"
        "def draw():\n"
        "    for y in range(8):\n"
        "        for x in range(8):\n"
        "            pyxel.pset(x, y, 7 if pyxel.noise(x/10, y/10) > 0 else 0)\n"
        "pyxel.run(lambda: None, draw)\n"
    )

    def grid(seed):
        result = _run(
            "run",
            {
                "script": str(script),
                "frames": 1,
                "random_seed": seed,
                "snapshots": [{"kind": "screen_grid", "frame": 0}],
            },
        )
        assert result["ok"] and result["seeded"]
        return result["snapshots"][0]["grid"]

    assert grid(77) == grid(77) != grid(78)


def test_trace_follows_manual_flip_and_excludes_script_cleanup(tmp_path):
    script = tmp_path / "manual.py"
    script.write_text(
        "import pyxel\n"
        "def present(x):\n"
        "    pyxel.cls(x)\n"
        "pyxel.init(8, 8)\n"
        "try:\n"
        "    for i in range(1, 7):\n"
        "        present(i)\n"
        "        if i == 3:\n"
        "            present(i+1)\n"
        "        pyxel.flip()\n"
        "finally:\n"
        "    present(9)\n"
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 6,
            "trace": [
                {"line": 3, "attrs": ["x"], "last": 2},
                {"line": 9, "stop": True},
            ],
            "snapshots": [{"kind": "screen_grid", "last": 2, "bbox": [0, 0, 1, 1]}],
        },
    )
    assert result["ok"] and result["frame_count"] == 3
    draw, extra = result["trace"]
    assert draw["hits"] == 4 and extra["hits"] == 1
    assert [(e["frame"], e["order"], e["values"]["x"]) for e in draw["events"]] == [
        (2, 2, 3),
        (2, 4, 4),
    ]
    assert extra["events"][0]["order"] == 3
    assert [snap["grid"] for snap in result["snapshots"]] == [[[2]], [[4]]]


def test_frames_run_before_the_script_can_reach_post_run_code(tmp_path):
    script = tmp_path / "post_run.py"
    script.write_text(
        "import pyxel\n"
        "pyxel.init(8, 8)\n"
        "counter = 0\n"
        "def update():\n"
        "    global counter\n"
        "    counter += 1\n"
        "pyxel.run(update, lambda: pyxel.cls(1))\n"
        "raise RuntimeError('post-run code must not execute')\n"
    )

    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 3,
            "snapshots": [{"kind": "state", "frame": "end", "attrs": ["counter"]}],
        },
    )

    assert result["ok"] is True, result["errors"]
    assert result["snapshots"][0]["values"] == {"counter": 3}


def test_pyxel_info_via_subprocess():
    result = _run("pyxel_info", {})
    assert "pyxel_version" in result
    assert result["resources"]["run_snapshots_schema"] == "pyxel://run-snapshots-schema"


@pytest.mark.parametrize(
    ("name", "attrs", "values", "inputs", "until"),
    [
        (
            "cube/c01_hello_cube",
            ["scene.camera.transform.pos.y"],
            {"scene.camera.transform.pos.y": 78.0},
            [],
            None,
        ),
        (
            "cube/c04_mesh_and_motion",
            ["gazelle.motion_index"],
            {"gazelle.motion_index": 1},
            [{"frame": 2, "buttons": ["KEY_2"]}],
            "gazelle.motion_index == 1",
        ),
    ],
)
def test_cube_examples_render_and_expose_state_in_a_fresh_process(
    tmp_path, name, attrs, values, inputs, until
):
    examples = {
        example["name"]: example for example in _run("pyxel_info", {})["examples"]
    }
    image_path = tmp_path / "cube.png"
    result = _run(
        "run",
        {
            "script": examples[name]["path"],
            "frames": 10 if until else 3,
            "inputs": inputs,
            "until": until,
            "snapshots": [
                {"kind": "state", "frame": "end", "attrs": attrs},
                {"kind": "screen_image", "frame": "end", "output": str(image_path)},
            ],
        },
    )

    assert result["ok"] is True, result["errors"]
    assert result["frame_count"] == 3
    if until:
        assert result["until_met"] is True
    assert result["snapshots"][0]["values"] == values
    with Image.open(image_path) as image:
        colors = image.getcolors(maxcolors=image.width * image.height)
        assert colors is not None and len(colors) > 1


def test_relative_asset_paths_resolve_from_the_script_directory():
    """`pyxel.load("assets/...")` must work exactly as under `python game.py`."""
    result = _run(
        "run",
        {
            "script": str(SCRIPTS / "relative_asset.py"),
            "frames": 1,
            "snapshots": [{"kind": "state", "frame": 0, "attrs": ["loaded_color"]}],
        },
    )
    assert result["exit_status"] == "ok", result["errors"]
    assert result["snapshots"][0]["values"]["loaded_color"] != 0


def test_read_tools_share_the_script_context():
    result = _run("read_palette", {"script": str(SCRIPTS / "relative_asset.py")})
    assert result["ok"] is True, result["errors"]


def test_script_is_registered_as_main_during_import_and_game_loop(tmp_path):
    script = tmp_path / "main_context.py"
    script.write_text(
        """from __future__ import annotations
from dataclasses import dataclass, fields
from typing import ClassVar
import __main__
import pickle
import pyxel

@dataclass
class Player:
    shared: ClassVar[int] = 7
    score: int = 1

field_names = [field.name for field in fields(Player)]
player = Player()
identity_matches = False
restored_score = 0

def update():
    global identity_matches, restored_score
    identity_matches = __main__.player is player
    restored_score = pickle.loads(pickle.dumps(player)).score

pyxel.init(16, 16)
pyxel.run(update, lambda: pyxel.cls(0))
"""
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 1,
            "snapshots": [
                {
                    "kind": "state",
                    "frame": "end",
                    "attrs": ["field_names", "identity_matches", "restored_score"],
                }
            ],
        },
    )
    assert result["ok"] is True, result["errors"]
    assert result["snapshots"][0]["values"] == {
        "field_names": ["score"],
        "identity_matches": True,
        "restored_score": 1,
    }


def test_axes_replacement_and_empty_map_release_engine_values(tmp_path):
    script = tmp_path / "axes.py"
    script.write_text(
        """import pyxel
left = []
right = []
def update():
    left.append(pyxel.btnv(pyxel.GAMEPAD1_AXIS_LEFTX))
    right.append(pyxel.btnv(pyxel.GAMEPAD1_AXIS_RIGHTX))
pyxel.init(16, 16)
pyxel.run(update, lambda: pyxel.cls(0))
"""
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 5,
            "inputs": [
                {"frame": 0, "axes": {"GAMEPAD1_AXIS_LEFTX": 1.0}},
                {"frame": 1, "buttons": []},
                {"frame": 2, "axes": {"GAMEPAD1_AXIS_RIGHTX": -1.0}},
                {"frame": 3, "axes": {}},
            ],
            "snapshots": [
                {"kind": "state", "frame": "end", "attrs": ["left", "right"]}
            ],
        },
    )
    assert result["ok"] is True, result["errors"]
    assert result["snapshots"][0]["values"] == {
        "left": [32767, 32767, 0, 0, 0],
        "right": [0, 0, -32767, 0, 0],
    }


@pytest.mark.parametrize(
    "init_args",
    [
        "16, 16, 'Positional', 30",
        "16, 16, 'Positional', 30, pyxel.KEY_NONE, None, 2, 10, False",
    ],
)
def test_positional_init_arguments_remain_supported(tmp_path, init_args):
    script = tmp_path / "positional_init.py"
    script.write_text(
        f"import pyxel\npyxel.init({init_args})\n"
        "pyxel.run(lambda: None, lambda: pyxel.cls(0))\n"
    )
    result = _run("run", {"script": str(script), "frames": 2})
    assert result["ok"] is True, result["errors"]
    assert result["frame_count"] == 2


@pytest.mark.parametrize("encoding", ["latin-1", "utf-8-sig"])
def test_script_source_encoding_matches_python(tmp_path, encoding):
    script = tmp_path / "encoded.py"
    coding = "latin-1" if encoding == "latin-1" else "utf-8"
    script.write_bytes(
        (
            f"# coding: {coding}\nimport pyxel\nmessage = 'caf\u00e9'\n"
            "pyxel.init(16, 16)\n"
            "pyxel.run(lambda: None, lambda: pyxel.cls(0))\n"
        ).encode(encoding)
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 1,
            "snapshots": [{"kind": "state", "frame": "end", "attrs": ["message"]}],
        },
    )
    assert result["ok"] is True, result["errors"]
    assert result["snapshots"][0]["values"]["message"] == "caf\u00e9"


def test_bundled_pyxel_example_runs_with_its_assets():
    info = _run("pyxel_info", {})
    hello = next((e for e in info["examples"] if e["name"] == "01_hello_pyxel"), None)
    if hello is None:
        pytest.skip("01_hello_pyxel is not bundled with this Pyxel build")

    result = _run("run", {"script": hello["path"], "frames": 2})
    assert result["exit_status"] == "ok", result["errors"]


@pytest.mark.parametrize("display", ["show", "flip"])
def test_bundled_static_screen_and_manual_animation(display):
    name = {"show": "05_color_palette", "flip": "99_flip_animation"}[display]
    entry = next(e for e in _run("pyxel_info", {})["examples"] if e["name"] == name)
    result = _run(
        "run",
        {
            "script": entry["path"],
            "frames": 3,
            "snapshots": [{"kind": "screen_grid", "frames": [0, 2]}],
        },
    )
    assert result["ok"] and result["frame_count"] == 3
    first, last = (snap["grid"] for snap in result["snapshots"])
    assert len({pixel for row in first for pixel in row}) > 1
    assert (first == last) == (display == "show")


@pytest.mark.parametrize("mode", ["run", "flip"])
def test_one_frame_inputs_and_held_buttons(tmp_path, mode):
    script = tmp_path / "inputs.py"
    body = (
        "pyxel.run(update, lambda: None)"
        if mode == "run"
        else "while True:\n    update()\n    pyxel.flip()"
    )
    script.write_text(
        "import pyxel\npyxel.init(8, 8)\n"
        "def update():\n"
        "    global text, paths, wheel, press\n"
        "    text, paths = pyxel.input_text, list(pyxel.dropped_files)\n"
        "    wheel = [pyxel.btnv(pyxel.MOUSE_WHEEL_X), pyxel.mouse_wheel]\n"
        "    press = [pyxel.btn(pyxel.KEY_A), pyxel.btnp(pyxel.KEY_A)]\n" + body
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 2,
            "inputs": [
                {
                    "frame": 0,
                    "buttons": ["KEY_A"],
                    "input_text": "字",
                    "dropped_files": ["a.tmx"],
                    "mouse_wheel": [3, -2],
                }
            ],
            "snapshots": [
                {
                    "kind": "state",
                    "frames": "all",
                    "attrs": ["text", "paths", "wheel", "press"],
                }
            ],
        },
    )
    assert result["ok"], result["errors"]
    assert [s["values"] for s in result["snapshots"]] == [
        {"text": "字", "paths": ["a.tmx"], "wheel": [3, -2], "press": [True, True]},
        {"text": "", "paths": [], "wheel": [0, 0], "press": [True, False]},
    ]


@pytest.mark.parametrize("stop", ["pyxel.quit()", "pass", "raise ValueError('broken')"])
def test_manual_loop_keeps_only_presented_frame(tmp_path, stop):
    script = tmp_path / "finite.py"
    script.write_text(
        f"import pyxel\npyxel.init(8, 8)\nn = 1\npyxel.cls(4)\npyxel.flip()\nn = 2\npyxel.cls(5)\n{stop}\n"
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 3,
            "snapshots": [
                {"kind": "state", "frame": "end", "attrs": ["n"]},
                {"kind": "screen_grid", "frame": "end", "bbox": [0, 0, 1, 1]},
            ],
        },
    )
    assert result["frame_count"] == 1
    if stop.startswith("raise"):
        assert result["errors"][0]["phase"] == "game_loop"
        assert result["errors"][0]["frame"] == 1
    else:
        assert result["ok"], result["errors"]
        state, grid = result["snapshots"]
        assert state["values"] == {"n": 1}
        assert grid["grid"] == [[4]]


def test_stall_requires_all_signals_on_consecutive_frames(tmp_path):
    script = tmp_path / "progress.py"
    script.write_text(
        "import pyxel\npyxel.init(8, 8)\nfor n in range(5):\n    pyxel.cls(3)\n    pyxel.flip()\n"
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 5,
            "stall_window_frames": 2,
            "snapshots": [
                {"kind": "screen_grid", "bbox": [0, 0, 1, 1], "frames": "all"},
                {"kind": "state", "attrs": ["n"], "frames": "all"},
            ],
        },
    )
    assert result["ok"] and result["frame_count"] == 5
    sparse = _run(
        "run",
        {
            "script": str(script),
            "frames": 5,
            "stall_window_frames": 2,
            "snapshots": [{"kind": "screen_grid", "frames": [0, 2, 4]}],
        },
    )
    assert sparse["ok"] and sparse["frame_count"] == 5


def test_short_palette_matches_native_png_in_all_renders(tmp_path):
    script = tmp_path / "short_palette.py"
    script.write_text(
        "import pyxel\npyxel.init(8, 8)\npyxel.images[0].cls(12)\n"
        "pyxel.colors[:] = [0, 0xABCDEF]\npyxel.colors = [0xFF0000]\n"
        "pyxel.run(lambda: None, lambda: pyxel.cls(12))"
    )
    native = tmp_path / "live.png.png"
    end = tmp_path / "end.png"
    video = tmp_path / "clip.gif"
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 1,
            "snapshots": [
                {"kind": "screen_image", "frame": 0, "output": str(native)},
                {"kind": "screen_image", "frame": "end", "output": str(end)},
                {
                    "kind": "video",
                    "start_frame": 0,
                    "end_frame": 1,
                    "output": str(video),
                },
            ],
        },
    )
    assert result["ok"], result["errors"]
    palette = _run("read_palette", {"script": str(script)})
    assert palette["colors"] == {"0": "#000000", "1": "#abcdef"}
    renders = [native, end, video]
    for tool, args in [
        ("read_image", {"image": 0, "w": 8, "h": 8}),
        ("read_tilemap", {"tilemap": 0, "bbox": [0, 0, 1, 1]}),
    ]:
        path = tmp_path / f"{tool}.png"
        assert _run(tool, {"script": str(script), "render_path": str(path), **args})[
            "ok"
        ]
        renders.append(path)
    for path in renders:
        with Image.open(path) as image:
            assert image.size == (8, 8)
            assert image.convert("RGB").getcolors() == [(64, (0xAB, 0xCD, 0xEF))]


def test_bundled_platformer_can_stop_on_its_module_level_player():
    path = next(
        e["path"]
        for e in _run("pyxel_info", {})["examples"]
        if e["name"] == "10_platformer"
    )
    scenario = {
        "script": path,
        "frames": 30,
        "until": "__main__.player.x >= 5",
        "snapshots": [
            {"kind": "state", "frame": "end", "attrs": ["__main__.player.x"]}
        ],
    }
    waiting = _run("run", scenario)
    moving = _run(
        "run", {**scenario, "inputs": [{"frame": 0, "buttons": ["KEY_RIGHT"]}]}
    )
    assert waiting["ok"] and waiting["until_met"] is False
    assert waiting["snapshots"][0]["values"]["__main__.player.x"] == 0
    assert moving["ok"] and moving["until_met"] is True and moving["frame_count"] < 30
    assert moving["snapshots"][0]["values"]["__main__.player.x"] >= 5


def test_reset_stops_like_quit_instead_of_restarting_the_harness(tmp_path):
    script = tmp_path / "reset.py"
    script.write_text(
        "import pyxel\npyxel.init(8, 8)\nn = 0\n"
        "def update():\n"
        "    global n\n"
        "    n += 1\n"
        "    if n == 4:\n"
        "        pyxel.reset()\n"
        "pyxel.run(update, lambda: pyxel.cls(n))\n"
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 30,
            "snapshots": [{"kind": "state", "frame": "end", "attrs": ["n"]}],
        },
    )
    assert result["ok"], result["errors"]
    assert result["frame_count"] == 3
    assert "pyxel.reset()" in result["log"]
    assert "not emulated" in result["log"]
    assert result["snapshots"][0]["values"] == {"n": 3}


@both_deadline_timers
def test_hung_update_times_out_with_completed_frames_and_location(
    tmp_path, posix_timer
):
    script = tmp_path / "hang.py"
    script.write_text(
        "import pyxel\npyxel.init(8, 8)\nn = 0\n"
        "def update():\n"
        "    global n\n"
        "    n += 1\n"
        "    while n > 5:\n"
        "        pass\n"
        "pyxel.run(update, lambda: pyxel.cls(n % 16))\n"
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 100,
            "timeout": 1,
            "snapshots": [
                {"kind": "state", "last": 2, "attrs": ["n"]},
                {"kind": "state", "frame": "end", "attrs": ["n"]},
                {"kind": "screen_grid", "frame": "end", "bbox": [0, 0, 1, 1]},
            ],
        },
        posix_timer=posix_timer,
    )
    assert result["ok"] is False
    assert result["exit_status"] == "timeout"
    assert result["frame_count"] == 5
    error = result["errors"][0]
    assert error["phase"] == "game_loop" and error["frame"] == 5
    assert re.search(r'hang\.py", line [78], in update', error["traceback"])
    assert "_expire" not in error["traceback"]
    prev, current, state, grid = result["snapshots"]
    assert prev["values"] == {"n": 4} and current == state
    assert state["values"] == {"n": 5}
    assert grid["grid"] == [[5]]


def test_frame_budget_beyond_timeout_returns_partial_run(tmp_path):
    script = tmp_path / "long.py"
    script.write_text(
        "import pyxel\npyxel.init(8, 8)\nn = 0\n"
        "def update():\n"
        "    global n\n"
        "    n += 1\n"
        "pyxel.run(update, lambda: pyxel.cls(1))\n"
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 1_000_000,
            "timeout": 1,
            "until": "n < 0",
            "snapshots": [{"kind": "state", "frame": "end", "attrs": ["n"]}],
        },
    )
    assert result["exit_status"] == "timeout"
    assert result["until_met"] is False
    assert 0 < result["frame_count"] < 1_000_000
    assert result["snapshots"][0]["values"] == {"n": result["frame_count"]}
    assert result["errors"][0]["phase"] == "game_loop"


@both_deadline_timers
def test_hung_import_times_out_as_script_import(tmp_path, posix_timer):
    script = tmp_path / "import_hang.py"
    script.write_text("import pyxel\npyxel.init(8, 8)\nwhile True:\n    pass\n")
    result = _run(
        "run",
        {"script": str(script), "frames": 10, "timeout": 1},
        posix_timer=posix_timer,
    )
    assert result["exit_status"] == "timeout"
    assert result["frame_count"] == 0 and result["snapshots"] == []
    assert result["errors"][0]["phase"] == "script_import"
    assert result["errors"][0]["path"] == str(script.resolve())


@both_deadline_timers
def test_hung_manual_loop_keeps_last_presented_frame(tmp_path, posix_timer):
    script = tmp_path / "flip_hang.py"
    script.write_text(
        "import pyxel\npyxel.init(8, 8)\nfor n in range(3):\n"
        "    pyxel.cls(n + 1)\n    pyxel.flip()\n"
        "while True:\n    pass\n"
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 10,
            "timeout": 1,
            "snapshots": [
                {"kind": "screen_grid", "frame": "end", "bbox": [0, 0, 1, 1]}
            ],
        },
        posix_timer=posix_timer,
    )
    assert result["exit_status"] == "timeout"
    assert result["frame_count"] == 3
    assert result["snapshots"][0]["grid"] == [[3]]


_HANG = "def hang():\n    while True:\n        pass\n"
_HANG_IN_A_LOOP = f"""{_HANG}
def main():
    for n in range(3):
        pyxel.cls(n + 1)
        pyxel.flip()
    hang()
"""
_HANG_IN_A_CALLBACK = f"""{_HANG}
def update():
    try:
        if pyxel.frame_count == 3:
            hang()
    except BaseException:
        sys.exit()
pyxel.run(update, lambda: pyxel.cls(pyxel.frame_count + 1))
"""


@both_deadline_timers
@pytest.mark.parametrize(
    "body",
    [
        f"{_HANG_IN_A_LOOP}try:\n    main()\nfinally:\n    sys.exit()\n",
        f"{_HANG_IN_A_LOOP}try:\n    main()\nexcept:\n    sys.exit(1)\n",
        f"{_HANG_IN_A_LOOP}try:\n    main()\nfinally:\n    pyxel.quit()\n",
        _HANG_IN_A_CALLBACK,
    ],
    ids=["finally", "except", "quit", "callback"],
)
def test_exit_during_a_timeout_is_still_a_timeout(tmp_path, body, posix_timer):
    script = tmp_path / "hang.py"
    script.write_text(f"import sys, pyxel\npyxel.init(8, 8)\n{body}")
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 10,
            "timeout": 1,
            "snapshots": [
                {"kind": "screen_grid", "frame": "end", "bbox": [0, 0, 1, 1]}
            ],
        },
        posix_timer=posix_timer,
    )
    assert result["ok"] is False
    assert result["exit_status"] == "timeout"
    assert result["frame_count"] == 3
    assert result["snapshots"][0]["grid"] == [[3]]
    (error,) = result["errors"]
    assert "in hang" in error["traceback"]


@both_deadline_timers
@pytest.mark.parametrize("hangs", [False, True])
def test_trace_and_deadline_work_together(tmp_path, hangs, posix_timer):
    # Python 3.11 traces every line through the same check that delivers the
    # deadline, so a timer that disturbs it stops the script for good.
    script = tmp_path / "traced.py"
    script.write_text(
        "import pyxel\npyxel.init(8, 8)\nn = 0\n"
        "def update():\n"
        "    global n\n"
        "    n += 1\n"
        f"    while {hangs} and n == 4: pass\n"
        "pyxel.run(update, lambda: pyxel.cls(1))\n"
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 6,
            "timeout": 1,
            "snapshots": [{"kind": "state", "last": 1, "attrs": ["n"]}],
            "trace": [{"line": 6, "attrs": ["n"], "last": 1}],
        },
        posix_timer=posix_timer,
    )
    assert result["exit_status"] == ("timeout" if hangs else "ok")
    assert result["frame_count"] == (3 if hangs else 6)
    assert result["snapshots"][0]["values"] == {"n": 3 if hangs else 6}
    assert result["trace"][0]["hits"] == (4 if hangs else 6)


@both_deadline_timers
def test_exit_does_not_hide_hung_cleanup(tmp_path, posix_timer):
    script = tmp_path / "cleanup.py"
    script.write_text(
        f"import sys, pyxel\npyxel.init(8, 8)\n{_HANG}"
        "try:\n"
        "    try:\n"
        "        pyxel.run(lambda: None, lambda: pyxel.cls(1))\n"
        "    finally:\n"
        "        hang()\n"
        "finally:\n"
        "    sys.exit()\n"
    )
    result = _run(
        "run",
        {"script": str(script), "frames": 3, "timeout": 1},
        posix_timer=posix_timer,
    )
    assert result["ok"] is False
    assert result["exit_status"] == "timeout"
    assert result["frame_count"] == 3
    assert "in hang" in result["errors"][0]["traceback"]


@pytest.mark.skipif(not hasattr(signal, "setitimer"), reason="requires a POSIX timer")
@pytest.mark.parametrize("when", [2, "end"])
def test_timeout_in_state_getter_keeps_matching_end_frame(tmp_path, when):
    script = tmp_path / "getter.py"
    script.write_text(
        "import time, pyxel\n"
        "class App:\n"
        "    n = 0\n"
        "    def update(self): self.n += 1\n"
        "    @property\n"
        "    def slow(self): time.sleep(30)\n"
        "app = App()\npyxel.init(8, 8)\n"
        "pyxel.run(app.update, lambda: pyxel.cls(app.n))\n"
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 3,
            "timeout": 1,
            "snapshots": [
                {"kind": "state", "frame": when, "attrs": ["slow"]},
                {"kind": "state", "frame": "end", "attrs": ["n"]},
            ],
        },
    )
    assert result["exit_status"] == "timeout"
    assert result["frame_count"] == 3
    last = result["snapshots"][-1]
    assert last["frame"] == 2 and last["values"] == {"n": 3}
    assert "in slow" in result["errors"][0]["traceback"]


@pytest.mark.parametrize(("fps", "expected_distance"), [(30, 465.0), (60, 116.25)])
def test_cube_gravity_uses_the_game_fps(tmp_path, fps, expected_distance):
    script = tmp_path / "fall.py"
    script.write_text(
        f"""import pyxel
from pyxel.cube import Collider, Node, Vec3
pyxel.init(8, 8, fps={fps})
scene, body = Node(), Node()
body.collider = Collider(mass=1, radius=1, gravity=9, gravity_direction=Vec3(0,-1,0), linear_damp=0)
scene.add_child(body)
def update():
    global distance
    scene.update()
    distance = -body.transform.pos.y
pyxel.run(update, lambda: pyxel.cls(0))
"""
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 30,
            "snapshots": [{"kind": "state", "frame": 29, "attrs": ["distance"]}],
        },
    )
    assert result["ok"], result["errors"]
    # Sum of 30 gravity steps, allowing for the engine's single-precision arithmetic.
    assert result["snapshots"][0]["values"]["distance"] == pytest.approx(
        expected_distance, rel=1e-6
    )


def test_realtime_audio_can_finish_before_run_and_during_update(tmp_path, monkeypatch):
    monkeypatch.setenv("PYXEL_HEADLESS_STEP", "1")
    script = tmp_path / "audio_wait.py"
    script.write_text(
        """import time, pyxel
pyxel.init(8, 8)
pyxel.sounds[0].set("c3", "p", "5", "n", 12)
completed = []
def play_and_wait(stage):
    pyxel.play(0, 0)
    while pyxel.play_pos(0) is not None:
        time.sleep(0.005)
    completed.append(stage)
play_and_wait("intro")
pyxel.run(lambda: play_and_wait("update"), lambda: pyxel.cls(9))
"""
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 1,
            "realtime": True,
            "timeout": 4,
            "snapshots": [
                {"kind": "state", "frame": 0, "attrs": ["completed"]},
                {"kind": "screen_grid", "frame": 0, "bbox": [0, 0, 1, 1]},
            ],
        },
    )
    assert result["ok"], result["errors"]
    state, screen = result["snapshots"]
    assert state["values"]["completed"] == ["intro", "update"]
    assert screen["grid"] == [[9]]


@pytest.mark.parametrize("manual_first", [False, True])
def test_realtime_run_keeps_its_own_update_interval(tmp_path, manual_first):
    script = tmp_path / "first_interval.py"
    prelude = "pyxel.flip()\ntime.sleep(0.1)" if manual_first else ""
    script.write_text(
        f"""import time, pyxel
pyxel.init(8, 8, fps=5)
{prelude}
starts = []
pyxel.run(lambda: starts.append(time.monotonic()), lambda: pyxel.cls(0))
"""
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 3 + int(manual_first),
            "realtime": True,
            "snapshots": [{"kind": "state", "frame": "end", "attrs": ["starts"]}],
        },
    )
    assert result["ok"], result["errors"]
    first, second, third = result["snapshots"][0]["values"]["starts"]
    # Slower CI may run late. A shared manual clock would make the third update early.
    assert second - first >= 0.15 and third - first >= 0.35


@pytest.mark.parametrize("callback", ["update", "draw"])
@pytest.mark.parametrize("budget", [2, 3])
@pytest.mark.parametrize("realtime", [False, True])
def test_flip_inside_callback_observes_each_presentation(
    tmp_path, callback, budget, realtime
):
    import pyxel

    script = tmp_path / "inner_flip.py"
    script.write_text(
        f"""import pyxel
pyxel.init(8, 8, fps=60)
def mark(color):
    global observed
    observed = [pyxel.frame_count, color, pyxel.btnp(pyxel.KEY_A),
                pyxel.btnr(pyxel.KEY_A), pyxel.btnp(pyxel.KEY_B), pyxel.input_text]
    pyxel.cls(color)
def inner_flip():
    if pyxel.frame_count == 1:
        mark(2)
        pyxel.flip()
        print("resumed after flip")
        mark(3)
def update():
    if "{callback}" == "update":
        inner_flip()
def draw():
    if pyxel.frame_count == 0:
        mark(1)
    elif "{callback}" == "draw":
        inner_flip()
pyxel.run(update, draw)
"""
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": budget,
            "realtime": realtime,
            "inputs": [
                {"frame": 1, "buttons": ["KEY_A"], "input_text": "one"},
                {"frame": 2, "buttons": ["KEY_B"]},
            ],
            "snapshots": [
                {"kind": "state", "frames": "all", "attrs": ["observed"]},
                {"kind": "screen_grid", "frames": "all", "bbox": [0, 0, 1, 1]},
                {"kind": "state", "last": 2, "attrs": ["observed"]},
                {"kind": "screen_grid", "last": 2, "bbox": [0, 0, 1, 1]},
                {"kind": "state", "frame": "end", "attrs": ["observed"]},
                {"kind": "screen_grid", "frame": "end", "bbox": [0, 0, 1, 1]},
            ],
        },
    )
    if hasattr(pyxel.pyxel_binding, "_advance_headless_frame"):
        assert result["ok"], result["errors"]
        assert result["frame_count"] == budget
        assert ("resumed after flip" in result["log"]) == (budget == 3)
    else:
        assert not result["ok"] and result["exit_status"] == "invalid"
        assert result["frame_count"] == 1
        error = result["errors"][0]
        assert error["phase"] == "game_loop" and error["frame"] == 1
        assert "flip" in error["message"] and "callback" in error["message"]
        assert "resumed after flip" not in result["log"]

    expected = [
        [0, 1, False, False, False, ""],
        [1, 2, True, False, False, "one"],
        [2, 3, False, True, True, ""],
    ][: result["frame_count"]]
    # The history and end snapshots repeat only completed presentations.
    expected.extend(expected[-2:])
    expected.append(expected[-1])
    states = [s for s in result["snapshots"] if s["kind"] == "state"]
    screens = [s for s in result["snapshots"] if s["kind"] == "screen_grid"]
    expected_frames = [row[0] for row in expected]
    assert [s["frame"] for s in states] == expected_frames
    assert [s["frame"] for s in screens] == expected_frames
    assert [s["values"]["observed"] for s in states] == expected
    assert [s["grid"] for s in screens] == [[[row[1]]] for row in expected]


@pytest.mark.parametrize(
    ("cleanup", "status"),
    [
        ("pyxel.quit()", "ok"),
        ("suppress", "ok"),
        pytest.param(
            "time.sleep(2)",
            "timeout",
            marks=pytest.mark.skipif(
                not hasattr(signal, "setitimer"), reason="requires a POSIX timer"
            ),
        ),
    ],
)
def test_inner_flip_finalizes_end_snapshots_once(tmp_path, cleanup, status):
    import pyxel

    script = tmp_path / "flip_cleanup.py"
    body = (
        "with suppress(BaseException):\n        pyxel.flip()"
        if cleanup == "suppress"
        else f"try:\n        pyxel.flip()\n    finally:\n        {cleanup}"
    )
    script.write_text(
        f"""import time, pyxel
from contextlib import suppress
pyxel.init(8, 8)
def update():
    pyxel.cls(3)
    {body}
def draw():
    raise AssertionError("draw ran after the frame budget was exhausted")
pyxel.run(update, draw)
"""
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 1,
            "timeout": 1,
            "snapshots": [
                {"kind": "screen_grid", "frame": "end", "bbox": [0, 0, 1, 1]}
            ],
        },
    )
    if hasattr(pyxel.pyxel_binding, "_advance_headless_frame"):
        assert result["exit_status"] == status and result["frame_count"] == 1, result
        assert [(s["frame"], s["grid"]) for s in result["snapshots"]] == [(0, [[3]])]
    else:
        assert not result["ok"] and result["frame_count"] == 0
        assert "flip" in result["errors"][0]["message"] and result["snapshots"] == []


def test_simultaneous_key_presses_follow_input_order(tmp_path):
    script = tmp_path / "keys.py"
    script.write_text(
        "import pyxel\n"
        "pyxel.init(8, 8)\n"
        "def update():\n"
        "    global pressed\n"
        "    pressed = ''.join(map(chr, pyxel.input_keys))\n"
        "pyxel.run(update, lambda: pyxel.cls(0))\n"
    )
    result = _run(
        "run",
        {
            "script": str(script),
            "frames": 6,
            "inputs": [
                {"frame": 0, "buttons": ["KEY_C", "KEY_A", "KEY_C", "KEY_B"]},
                {"frame": 1, "buttons": ["KEY_B", "KEY_A", "KEY_C"]},
                {"frame": 2, "buttons": []},
                {"frame": 3, "buttons": ["KEY_B", "KEY_A", "KEY_C"]},
                {"frame": 4, "buttons": ["KEY_D", "KEY_B", "KEY_E"]},
            ],
            "snapshots": [{"kind": "state", "frames": "all", "attrs": ["pressed"]}],
        },
    )
    assert result["ok"], result["errors"]
    pressed = [s["values"]["pressed"] for s in result["snapshots"]]
    assert pressed == ["cab", "", "", "bac", "de", ""]
