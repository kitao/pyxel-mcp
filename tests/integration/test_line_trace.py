"""Observe game code between presentations through the public run tool."""

import signal
from textwrap import dedent

import pytest

from pyxel_mcp.server import mcp, run
from tests.conftest import structured


def game(tmp_path, source):
    script = tmp_path / "game.py"
    text = dedent(source).strip() + "\n"
    script.write_text(text)
    return str(script), lambda mark: next(
        i for i, line in enumerate(text.splitlines(), 1) if mark in line
    )


async def test_trace_captures_collision_before_reset_and_finishes_the_frame(tmp_path):
    script, line = game(
        tmp_path,
        """
        import pyxel
        enemies = [6, 12]
        x = 15
        class App:
            def __init__(self):
                self.x = 0
                pyxel.init(8,8)
                pyxel.run(self.update, self.draw)
            def update(self):
                x = self.x + 2
                for enemy in enemies:
                    if x == enemy:
                        x = 0
                self.x = x
            def draw(self):
                pyxel.cls(self.x)
        App()
    """,
    )
    where = line("    x = 0")
    reply = await mcp.call_tool(
        "run",
        {
            "script": script,
            "frames": 50,
            "until": "x == 42",
            "trace": [
                {
                    "line": where,
                    "stop": True,
                    "attrs": ["x", "self.x", "enemy", "enemies[1]", "__main__.x"],
                }
            ],
            "snapshots": [
                {"kind": "state", "last": 2, "attrs": ["x"]},
                {"kind": "screen_image", "last": 2, "inline": True},
            ],
        },
    )
    d = structured(reply)
    assert d["ok"] and d["frame_count"] == 3 and d["until_met"] is False
    assert d["trace"] == [
        {
            "line": where,
            "hits": 1,
            "events": [
                {
                    "order": 0,
                    "frame": 2,
                    "function": "App.update",
                    "completed": True,
                    "values": {
                        "x": 6,
                        "self.x": 4,
                        "enemy": 6,
                        "enemies[1]": 12,
                        "__main__.x": 15,
                    },
                    "unavailable": {},
                }
            ],
        }
    ]
    assert [s["values"] for s in d["snapshots"] if s["kind"] == "state"] == [
        {"x": 4},
        {"x": 0},
    ]
    assert len([c for c in reply.content if c.type == "image"]) == 2


@pytest.mark.parametrize(
    "stop,status",
    [
        ("pyxel.quit()", "ok"),
        ("pyxel.reset()", "ok"),
        ("raise ValueError('oops')", "crashed"),
        pytest.param(
            "while True: pass",
            "timeout",
            marks=pytest.mark.skipif(
                not hasattr(signal, "setitimer"), reason="requires a POSIX timer"
            ),
        ),
    ],
)
def test_trace_keeps_interruptions_separate_from_completed_frames(
    tmp_path, stop, status
):
    script, line = game(
        tmp_path,
        f"""
        import pyxel
        pyxel.init(8,8)
        def update():
            if pyxel.frame_count == 2:
                lost = 9
                {stop}
        pyxel.run(update, lambda: pyxel.cls(1))
    """,
    )
    result = structured(
        run(
            script,
            8,
            timeout=1 if status == "timeout" else 5,
            trace=[{"line": line(stop), "attrs": ["lost"], "stop": True, "last": 1}],
            snapshots=[{"kind": "screen_grid", "last": 1, "bbox": [0, 0, 1, 1]}],
        )
    )
    assert result["exit_status"] == status and result["frame_count"] == 2
    assert result["snapshots"][0]["frame"] == 1
    (event,) = result["trace"][0]["events"]
    assert event["values"] == {"lost": 9}
    assert event["frame"] == 2 and not event["completed"]


def test_trace_skips_getters_unrequested_values_and_observation_calls(tmp_path):
    script, line = game(
        tmp_path,
        """
        import pyxel
        class Bomb:
            def __repr__(self): raise AssertionError()
            def __getitem__(self, key): raise AssertionError()
        class App:
            def __init__(self):
                self.bomb = Bomb()
                self.items = [None, True, float("inf")]
                self.score = 0
                pyxel.init(8,8)
                pyxel.run(self.update, self.draw)
            def update(self):
                extra = "omitted"
                huge = 10 ** 5000
                self.score += 1
            def draw(self):
                pyxel.cls(self.score)
            @property
            def getter(self):
                return self.score
        App()
    """,
    )
    d = structured(
        run(
            script,
            5,
            until="getter == 2",
            trace=[
                {
                    "line": line("self.score +="),
                    "attrs": [
                        "self.getter",
                        "self.bomb",
                        "self.bomb[0]",
                        "self.items[0]",
                        "self.items[1]",
                        "self.items[2]",
                        "self.items[9]",
                        "huge",
                        "self.score",
                        "missing",
                    ],
                },
                {"line": line("return self.score"), "stop": True},
            ],
            snapshots=[{"kind": "state", "frame": 0, "attrs": ["getter"]}],
        )
    )
    assert d["ok"] and d["frame_count"] == 2 and d["until_met"]
    traced, getter = d["trace"]
    assert getter["hits"] == 0 and not getter["events"]
    assert traced["hits"] == 2
    event = traced["events"][0]
    assert event["values"] == {
        "self.score": 0,
        "self.items[0]": None,
        "self.items[1]": True,
        "self.items[2]": "inf",
    }
    assert set(event["unavailable"]) == {
        "self.getter",
        "self.bomb",
        "self.bomb[0]",
        "missing",
        "self.items[9]",
        "huge",
    }


def test_trace_skips_pre_init_calls_and_imported_code(tmp_path):
    script, line = game(
        tmp_path,
        """
        import pyxel, helper
        def change(v):
            return v + 1
        change(10)
        pyxel.init(8,8)
        def update():
            helper.change(20)
            change(30)
        pyxel.run(update, lambda: pyxel.cls(1))
    """,
    )
    (tmp_path / "helper.py").write_text("\ndef change(v):\n    return v+1\n")
    d = structured(run(script, 4, trace=[{"line": line("return v"), "attrs": ["v"]}]))
    assert d["ok"] and d["trace"][0]["hits"] == 4
    assert [e["values"] for e in d["trace"][0]["events"]] == [{"v": 30}] * 4


def test_trace_rejects_a_comment_and_does_not_execute_or_create_outputs(tmp_path):
    script, line = game(
        tmp_path,
        """
        raise AssertionError("must not run")
        # an inactive line
    """,
    )
    d = structured(
        run(
            script,
            3,
            trace=[{"line": line("#")}],
            snapshots=[{"kind": "screen_image", "inline": True, "frame": 0}],
        )
    )
    assert d["exit_status"] == "invalid" and d["errors"][0]["phase"] == "validation"
    assert "2" in d["errors"][0]["message"]
    assert d["snapshots"] == []


def test_trace_never_reads_a_custom_namespace_or_unbound_local(tmp_path):
    script, line = game(
        tmp_path,
        """
        import pyxel
        pyxel.init(8,8)
        value = 17
        class Namespace(dict):
            def __contains__(self, key):
                raise AssertionError("custom membership")
            def __getitem__(self, key):
                if key == "value":
                    raise AssertionError("custom read")
                return super().__getitem__(key)
        class Meta(type):
            @classmethod
            def __prepare__(cls, *args):
                return Namespace()
        def update():
            class Sample(metaclass=Meta):
                value = 2
                other = 3
            value = 4
        pyxel.run(update, lambda: pyxel.cls(1))
    """,
    )
    attrs = ["value", "__main__.value"]
    d = structured(
        run(
            script,
            1,
            trace=[
                {"line": line("other = 3"), "attrs": attrs},
                {"line": line("value = 4"), "attrs": attrs},
            ],
        )
    )
    assert d["ok"], d["errors"]
    for point in d["trace"]:
        (event,) = point["events"]
        assert event["values"] == {"__main__.value": 17}
        assert "value" in event["unavailable"]


def test_trace_retains_only_the_latest_events_per_line(tmp_path):
    script, line = game(
        tmp_path,
        """
        import pyxel
        pyxel.init(8,8)
        def update():
            for number in range(200):
                current = number
        pyxel.run(update, lambda: pyxel.cls(1))
    """,
    )
    d = structured(
        run(script, 3, trace=[{"line": line("current"), "attrs": ["number"]}])
    )
    assert d["ok"]
    (point,) = d["trace"]
    assert point["hits"] == 600
    assert [e["order"] for e in point["events"]] == list(range(588, 600))
    assert [e["values"]["number"] for e in point["events"]] == list(range(188, 200))
