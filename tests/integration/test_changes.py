"""Event summaries must describe the same completed frames as ordinary requests."""

import base64
import json
from pathlib import Path
from textwrap import dedent

import pytest
from PIL import Image, ImageSequence

from pyxel_mcp.server import mcp, run
from tests.conftest import structured


def script(tmp_path, body):
    path = tmp_path / "game.py"
    path.write_text("import pyxel\npyxel.init(8, 8, fps=20)\n" + dedent(body))
    return str(path)


async def test_changes_match_state_and_images_without_stopping(tmp_path):
    game = script(
        tmp_path,
        """
        score = 0
        class App:
            def update(self):
                global score
                self.tick = pyxel.frame_count
                if self.tick in (2, 3, 6):
                    score += 1
                self.ready = score > 0
            def draw(self):
                pyxel.colors[1] = self.tick * 256
                pyxel.cls(1)
        app = App()
        pyxel.run(app.update, app.draw)
    """,
    )
    attrs = ["__main__.score", "ready", "tick"]
    payload = {
        "script": game,
        "frames": 9,
        "snapshots": [
            {"kind": "changes", "on": attrs[:2], "attrs": ["tick"], "inline": True},
            {"kind": "state", "frames": "all", "attrs": attrs},
            {"kind": "screen_image", "last": 1, "inline": True},
        ],
    }
    response = await mcp.call_tool("run", payload)
    d = structured(response)
    assert d["ok"] and d["frame_count"] == 9
    *states, end, summary = d["snapshots"]
    assert summary["first"] == {"frame": 0, "values": states[0]["values"]}
    assert summary["last"] == {"frame": 8, "values": states[8]["values"]}
    assert summary["count"] == 3 and summary["omitted"] == 0
    assert [e["frame"] for e in summary["events"]] == [2, 3, 6]
    assert summary["events"][0]["before"] == {"__main__.score": 0, "ready": False}
    for event in summary["events"]:
        assert event["values"] == states[event["frame"]]["values"]
    images = summary["images"]
    assert [s["frame"] for s in images] == list(range(1, 8))
    assert [
        base64.b64decode(b.data) for b in response.content if b.type == "image"
    ] == [Path(s["path"]).read_bytes() for s in [end, *images]]
    for s in images:
        with Image.open(s["path"]) as png:
            assert png.convert("RGB").getpixel((0, 0)) == (0, s["frame"], 0)


def test_gap_in_one_path_does_not_hide_other_changes_or_call_game_code(tmp_path):
    game = script(
        tmp_path,
        """
        class App:
            @property
            def prop(self):
                raise AssertionError("read property")
            def update(self):
                f = pyxel.frame_count
                self.items = [] if f == 1 else [f]
                self.flag = f > 0
                self.label = "x" * 201
            def draw(self):
                pyxel.cls(0)
        app=App()
        pyxel.run(app.update,app.draw)
    """,
    )
    d = structured(
        run(
            game,
            4,
            snapshots=[
                {
                    "kind": "changes",
                    "on": ["items[0]", "flag", "prop"],
                    "attrs": ["label", "missing"],
                }
            ],
        )
    )
    assert d["ok"]
    [s] = d["snapshots"]
    assert [e["frame"] for e in s["events"]] == [1, 3]
    assert s["events"][1]["before"] == {"items[0]": 2}
    assert s["unavailable_frames"] == {
        "items[0]": 1,
        "prop": 4,
        "label": 4,
        "missing": 4,
    }
    assert s["images"] == []


def test_manual_loop_limits_and_overlapping_windows(tmp_path):
    game = script(
        tmp_path,
        """
        for i in range(20):
            pyxel.cls(i%16)
            pyxel.flip()
    """,
    )
    d = structured(
        run(
            game,
            25,
            snapshots=[
                {
                    "kind": "changes",
                    "on": ["i"],
                    "output_pattern": str(tmp_path / "step-{frame}.png"),
                }
            ],
        )
    )
    assert d["ok"]
    [s] = d["snapshots"]
    assert s["count"] == 19 and len(s["events"]) == 12 and s["omitted"] == 7
    assert [i["frame"] for i in s["images"]] == [0, 1, 2, 3, 4, 5]
    assert s["last"]["values"] == {"i": 19}
    assert s["warnings"]


@pytest.mark.parametrize(
    "stop", ["pyxel.quit()", "raise ValueError('oops')", "pyxel.reset()"]
)
def test_interrupt_preserves_only_completed_changes(tmp_path, stop):
    game = script(
        tmp_path,
        f"""
        def update():
            global value
            value = pyxel.frame_count
            if value == 2:
                {stop}
        pyxel.run(update, lambda: pyxel.cls(value))
    """,
    )
    d = structured(
        run(
            game,
            6,
            inputs=[{"frame": 2, "buttons": ["KEY_LEFT"]}, {"frame": 3, "buttons": []}],
            snapshots=[{"kind": "changes", "on": ["value"], "inline": True}],
        )
    )
    assert d["frame_count"] == 2
    [s] = d["snapshots"]
    assert s["count"] == 1 and s["last"]["values"] == {"value": 1}
    assert [i["frame"] for i in s["images"]] == [0, 1]
    assert "No completed frame" in s["warnings"][0]
    assert "1 scheduled input" in d["log"] and "starting at frame 3" in d["log"]


def test_no_change_is_distinct_from_unknown(tmp_path):
    game = script(
        tmp_path,
        """
        score=0
        pyxel.show()
    """,
    )
    [s] = structured(
        run(
            game,
            3,
            snapshots=[{"kind": "changes", "on": ["score", "oops"], "inline": True}],
        )
    )["snapshots"]
    assert s["count"] == 0 and s["images"] == []
    assert s["unavailable_frames"] == {"oops": 3}
    assert s["first"]["values"] == s["last"]["values"] == {"score": 0}


def test_scalar_types_and_nonfinite_numbers(tmp_path):
    game = script(
        tmp_path,
        """
        for value in [False, 0, 0.0, float('nan'), float('nan'), 'nan', None]:
            pyxel.flip()
    """,
    )
    d = structured(run(game, 7, snapshots=[{"kind": "changes", "on": ["value"]}]))
    assert d["ok"]
    json.dumps(d, allow_nan=False)
    [s] = d["snapshots"]
    assert [e["frame"] for e in s["events"]] == [1, 2, 3, 5, 6]


def test_changes_do_not_overwrite_other_snapshots(tmp_path):
    game = script(
        tmp_path,
        """
        for i in range(3):
            pyxel.cls(i)
            pyxel.flip()
    """,
    )
    path = tmp_path / "00000.png"
    d = structured(
        run(
            game,
            3,
            snapshots=[
                {"kind": "screen_image", "frame": 2, "output": str(path)},
                {
                    "kind": "changes",
                    "on": ["i"],
                    "output_pattern": str(tmp_path / "{frame}.png"),
                },
            ],
        )
    )
    assert not d["ok"] and "duplicate" in d["errors"][0]["message"]
    assert d["snapshots"][-1]["count"] == 2
    with Image.open(path) as png:
        assert png.getpixel((0, 0)) == 2 or png.convert("RGB").getpixel((0, 0)) == (
            126,
            32,
            114,
        )


@pytest.mark.parametrize(
    "extra",
    [
        {"on": []},
        {"on": ["p()"]},
        {"on": ["x"] * 13},
        {"on": ["v"], "last": 3},
        {"on": ["x"], "output_pattern": "relative.png"},
        {"on": ["x"], "inline": 1},
    ],
)
def test_invalid_change_requests_do_not_run_script(tmp_path, extra):
    game = script(tmp_path, "raise AssertionError('unexpected execution')")
    d = structured(run(game, 2, snapshots=[{"kind": "changes", **extra}]))
    assert d["exit_status"] == "invalid"


def test_game_fps_and_explicit_playback(tmp_path):
    game = script(
        tmp_path,
        """
        pyxel.run(lambda:None,lambda:pyxel.cls(pyxel.frame_count))
    """,
    )
    video = {"kind": "video", "start_frame": 0, "end_frame": 6}
    d = structured(
        run(
            game,
            6,
            snapshots=[
                {**video, "output": str(tmp_path / "native.gif"), "fps": "game"},
                {**video, "output": str(tmp_path / "default.gif")},
                {"kind": "changes", "on": ["absent"]},
            ],
        )
    )
    summary, native, default = d["snapshots"]
    assert summary["kind"] == "changes"
    assert native["duration_seconds"] == 0.3 and not native["warnings"]
    assert default["duration_seconds"] == 0.2 and "20 fps" in default["warnings"][0]
    with Image.open(native["path"]) as gif:
        assert sum(f.info["duration"] for f in ImageSequence.Iterator(gif)) == 300


@pytest.mark.parametrize("stop", ["until", "trace"])
def test_stop_includes_change_without_advancing_to_take_another_image(tmp_path, stop):
    game = script(
        tmp_path,
        """
        score = 0
        def update():
            global score
            if pyxel.frame_count == 2:
                score += 1
        pyxel.run(update, lambda: pyxel.cls(score))
    """,
    )
    point = next(
        n
        for n, s in enumerate(Path(game).read_text().splitlines(), 1)
        if "score +=" in s
    )
    d = structured(
        run(
            game,
            6,
            until="score == 1" if stop == "until" else None,
            trace=[{"line": point, "attrs": ["score"], "stop": stop == "trace"}],
            inputs=[{"frame": 3, "buttons": ["KEY_UP"]}],
            snapshots=[{"kind": "changes", "on": ["score"], "inline": True}],
        )
    )
    assert d["ok"] and d["frame_count"] == 3
    [summary] = d["snapshots"]
    [event] = summary["events"]
    assert event == {"frame": 2, "before": {"score": 0}, "values": {"score": 1}}
    assert d["trace"][0]["events"][0]["values"] == event["before"]
    assert [image["frame"] for image in summary["images"]] == [1, 2]
    assert summary["warnings"] and "starting at frame 3" in d["log"]


def test_one_change_request_and_valid_patterns_required(tmp_path):
    game = script(tmp_path, "raise AssertionError('unexpected execution')")
    change = {"kind": "changes", "on": ["score"]}
    for requests in (
        [change, change],
        [{**change, "output_pattern": str(tmp_path / "fixed.png")}],
    ):
        assert structured(run(game, 2, snapshots=requests))["exit_status"] == "invalid"


def test_no_completed_frames_emit_no_summary(tmp_path):
    game = script(tmp_path, "pyxel.quit()")
    d = structured(
        run(game, 3, snapshots=[{"kind": "changes", "on": ["score"], "inline": True}])
    )
    assert d["ok"] and d["frame_count"] == 0 and not d["snapshots"]


def test_large_screens_keep_the_values_without_allocating_an_image_history():
    from pyxel_mcp.observe._harnesses._common.changes import ChangeHistory, Sample

    history = ChangeHistory(
        {
            "on": ["score"],
            "attrs": [],
            "inline": True,
            "output_pattern": "/unused-{frame}.png",
        }
    )
    for frame in (0, 1):
        assert not history.needs_image(1025, 1024)
        history.commit(Sample(frame, {"score": frame}, {}), None)
    summary = history.result()
    assert summary["count"] == 1 and not summary["images"]
    assert "pixels" in summary["warnings"][0]
