"""Observe a bounded sequence on both sides of the subprocess boundary."""

import base64
from pathlib import Path
from textwrap import dedent

import pytest
from PIL import Image

from pyxel_mcp.server import mcp, pyxel_info, run
from tests.conftest import SCRIPTS, structured


def game(tmp_path, source):
    path = tmp_path / "game.py"
    path.write_text(dedent(source))
    return str(path)


async def test_history_matches_explicit_frames_and_keeps_their_palettes(tmp_path):
    script = game(
        tmp_path,
        """
        import pyxel
        pyxel.init(8, 8)
        history = []
        def update():
            history.append(pyxel.frame_count)
        def draw():
            pyxel.colors[1] = 0x100000 * len(history)
            pyxel.cls(1)
        pyxel.run(update, draw)
    """,
    )
    result = await mcp.call_tool(
        "run",
        {
            "script": script,
            "frames": 30,
            "until": "len(history) == 5",
            "snapshots": [
                {"kind": "screen_image", "frames": [2, 3, 4], "inline": True},
                {"kind": "state", "last": 3, "attrs": ["history"]},
                {"kind": "screen_image", "last": 3, "inline": True},
                {"kind": "screen_grid", "last": 2, "bbox": [0, 0, 1, 1]},
                {"kind": "state", "frame": "end", "attrs": ["history"]},
            ],
        },
    )
    d = structured(result)
    assert d["ok"] and d["frame_count"] == 5 and d["until_met"]
    snaps = d["snapshots"]
    assert [(s["frame"], s["kind"]) for s in snaps[3:]] == [
        (2, "state"),
        (2, "screen_image"),
        (3, "state"),
        (3, "screen_image"),
        (3, "screen_grid"),
        (4, "state"),
        (4, "screen_image"),
        (4, "screen_grid"),
        (4, "state"),
    ]
    pngs = [Path(s["path"]) for s in snaps if s["kind"] == "screen_image"]
    assert len(set(pngs)) == 6
    assert [base64.b64decode(b.data) for b in result.content if b.type == "image"] == [
        p.read_bytes() for p in pngs
    ]
    for i, p in enumerate(pngs):
        with Image.open(p) as image:
            assert image.convert("RGB").getpixel((0, 0)) == ((3 + i % 3) * 16, 0, 0)
    for s in snaps:
        if s["kind"] == "state":
            assert s["values"]["history"] == list(range(s["frame"] + 1))
        if s["kind"] == "screen_grid":
            assert s["grid"] == [[1]]


@pytest.mark.parametrize(
    "stop", ["pyxel.quit()", "pyxel.reset()", "raise ValueError('oops')"]
)
def test_history_excludes_incomplete_draw_and_does_not_run_properties(tmp_path, stop):
    script = game(
        tmp_path,
        f"""
        import pyxel
        class App:
            def __init__(self):
                pyxel.init(8,8)
                self.count = self.reads = 0
                pyxel.run(self.update, self.draw)
            def update(self): self.count += 1
            @property
            def noisy(self):
                self.reads += 1
                return 42
            def draw(self):
                pyxel.cls(self.count)
                if self.count == 3: {stop}
        App()
    """,
    )
    d = structured(
        run(
            script=script,
            frames=6,
            snapshots=[
                {"kind": "state", "last": 5, "attrs": ["noisy", "reads", "count"]},
                {"kind": "screen_grid", "last": 5, "bbox": [0, 0, 1, 1]},
                {
                    "kind": "screen_image",
                    "last": 5,
                    "output_pattern": str(tmp_path / "p-{frame}.png"),
                    "scale": 2,
                },
            ],
        )
    )
    assert d["exit_status"] == ("crashed" if stop.startswith("raise") else "ok")
    assert d["frame_count"] == 2
    assert len(d["snapshots"]) == 6
    assert sorted(p.name for p in tmp_path.glob("*.png")) == [
        "p-00000.png",
        "p-00001.png",
    ]
    for i in range(2):
        state, grid, image = d["snapshots"][3 * i : 3 * i + 3]
        assert state["values"] == {"reads": 0, "count": i + 1}
        assert "history" in state["warnings"][0]
        assert grid["grid"] == [[i + 1]]
        assert image["size"] == [16, 16]


def test_manual_history_and_first_frame_quit(tmp_path):
    script = game(
        tmp_path,
        """
        import pyxel
        pyxel.init(8,8)
        for i in range(6):
            if pyxel.btnp(pyxel.KEY_Q): pyxel.quit()
            pyxel.cls(i)
            pyxel.flip()
    """,
    )
    snapshots = [{"kind": "state", "last": 2, "attrs": ["i"]}]
    d = structured(run(script=script, frames=20, snapshots=snapshots))
    assert [s["values"] for s in d["snapshots"]] == [{"i": 4}, {"i": 5}]
    zero = structured(
        run(
            script=script,
            frames=20,
            snapshots=snapshots,
            inputs=[{"frame": 0, "buttons": ["KEY_Q"]}],
        )
    )
    assert zero["ok"] and zero["frame_count"] == 0 and not zero["snapshots"]


def test_stall_can_watch_history_without_returning_every_frame():
    d = structured(
        run(
            script=str(SCRIPTS / "freezing_after_30.py"),
            frames=60,
            stall_window_frames=4,
            snapshots=[{"kind": "state", "last": 2, "attrs": ["frozen_value"]}],
        )
    )
    assert d["exit_status"] == "stalled"
    assert [s["frame"] for s in d["snapshots"]] == [31, 32]


@pytest.mark.parametrize(
    "snap",
    [
        {"kind": "state", "frames": "all"},
        {"kind": "state", "last": 2, "attrs": ["bad"]},
        {"kind": "screen_grid", "frames": "all", "bbox": [64, 0, 1, 1]},
        {"kind": "state", "frames": "all", "attrs": []},
    ],
)
def test_empty_observations_cannot_establish_a_stall(snap):
    d = structured(
        run(
            script=str(SCRIPTS / "minimal.py"),
            frames=4,
            stall_window_frames=2,
            snapshots=[
                snap,
                {"kind": "screen_grid", "frames": "all", "bbox": [0, 0, 1, 1]},
            ],
        )
    )
    assert d["ok"] and d["frame_count"] == 4
    assert d["log"].count("no usable stall signal") == 1


def test_undefined_condition_has_a_distinct_count_and_a_global_hint(tmp_path):
    script = game(
        tmp_path,
        """
        import pyxel
        score = 12
        class App:
            def update(self): pass
        pyxel.init(8,8)
        pyxel.run(App().update, lambda: pyxel.cls(0))
    """,
    )
    d = structured(
        run(
            script=script,
            frames=4,
            until="score > 1",
            snapshots=[{"kind": "state", "last": 1, "attrs": ["score"]}],
        )
    )
    assert d["until_met"] is False and d["until_unresolved_frames"] == 4
    assert "__main__.score" in d["log"]
    assert "__main__.score" in d["snapshots"][0]["warnings"][0]
    late = structured(
        run(script=str(SCRIPTS / "late_attr.py"), frames=5, until="goal_reached")
    )
    assert late["until_met"] and late["until_unresolved_frames"] == 2
    resolved = structured(run(script=script, frames=4, until="__main__.score > 42"))
    assert resolved["until_met"] is False and not resolved["until_unresolved_frames"]


@pytest.mark.parametrize("override", [None, "0", "1"])
def test_frame_clock_discovery_and_run_override(override, monkeypatch):
    if override is None:
        monkeypatch.delenv("PYXEL_HEADLESS_STEP", raising=False)
    else:
        monkeypatch.setenv("PYXEL_HEADLESS_STEP", override)
    info = structured(pyxel_info())
    assert info["headless_frame_stepping"] is True
    mode = "realtime" if override == "0" else "step"
    assert info["default_clock"] == mode
    script = str(SCRIPTS / "minimal.py")
    # At 30 FPS, 600 frames would exceed the default 10-second timeout.
    frames = 600 if override is None else 1
    result = structured(run(script=script, frames=frames))
    assert result["clock"] == mode
    assert result["exit_status"] == "ok"
    assert result["frame_count"] == frames
    assert (
        structured(run(script=script, frames=1, realtime=True))["clock"] == "realtime"
    )


def test_realtime_timeout_explains_the_game_fps(tmp_path):
    script = game(
        tmp_path,
        """
        import pyxel
        pyxel.init(8,8,fps=5)
        pyxel.run(lambda:None,lambda:pyxel.cls(0))
    """,
    )
    d = structured(
        run(
            script=script,
            frames=100,
            realtime=True,
            timeout=1,
            snapshots=[{"kind": "screen_grid", "last": 2, "bbox": [0, 0, 1, 1]}],
        )
    )
    assert d["clock"] == "realtime" and d["exit_status"] == "timeout"
    assert "5 FPS" in d["errors"][0]["message"] and "20s" in d["errors"][0]["message"]
    assert [s["frame"] for s in d["snapshots"]] == [
        d["frame_count"] - 2,
        d["frame_count"] - 1,
    ]
