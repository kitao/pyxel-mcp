"""Tests for run() — dynamic execution driver."""

import random
import signal
import sys

import pytest

from pyxel_mcp.observe._harnesses.tools import run as driver
from pyxel_mcp.observe._harnesses.tools.run import run as run_tool
from tests.conftest import SCRIPTS


def test_minimal_script_completes():
    result = run_tool({"script": str(SCRIPTS / "minimal.py"), "frames": 3})
    assert result["exit_status"] == "ok"
    assert result["frame_count"] == 3
    assert result["errors"] == []


def test_timeout_during_callback_shutdown_keeps_completed_observations(
    tmp_path, monkeypatch
):
    script = tmp_path / "shutdown.py"
    script.write_text(
        "import pyxel\n"
        "pyxel.init(8, 8)\n"
        "n = 0\n"
        "def update():\n"
        "    global n\n"
        "    n += 1\n"
        "    if n == 3: pyxel.quit()\n"
        "pyxel.run(update, lambda: pyxel.cls(n))\n"
    )
    # Deliver the deadline exactly as the loop starts finalizing. Real timers
    # can land here too, but the timing window is only a few instructions.
    timer = type(driver._deadline_alarm(0))
    disarm = timer.disarm

    def interrupt(alarm):
        if isinstance(sys.exception(), driver.QuitRequested):
            raise driver._DeadlineExceeded
        disarm(alarm)

    monkeypatch.setattr(timer, "disarm", interrupt)
    result = run_tool(
        {
            "script": str(script),
            "frames": 10,
            "snapshots": [
                {"kind": "state", "last": 2, "attrs": ["n"]},
                {"kind": "state", "frame": "end", "attrs": ["n"]},
            ],
        }
    )
    assert result["exit_status"] == "timeout" and result["frame_count"] == 2
    assert [s["values"]["n"] for s in result["snapshots"]] == [1, 2, 2]


@pytest.mark.parametrize("timer", [driver._DeadlineAlarm, driver._DeadlineWatchdog])
def test_deadline_at_the_very_end_keeps_the_result(tmp_path, monkeypatch, timer):
    if timer is driver._DeadlineAlarm and not hasattr(signal, "setitimer"):
        pytest.skip("requires a POSIX timer")
    script = tmp_path / "loop.py"
    script.write_text(
        "import pyxel\npyxel.init(8, 8)\n"
        "for n in range(3):\n    pyxel.cls(n)\n    pyxel.flip()\n"
    )
    disarm = timer.disarm
    fired = []

    def interrupt(alarm):
        # The script has returned. Its deadline arrives before the timer stops.
        if not fired:
            fired.append(True)
            raise driver._DeadlineExceeded
        disarm(alarm)

    monkeypatch.setattr(timer, "disarm", interrupt)
    monkeypatch.setattr(driver, "_deadline_alarm", timer)

    result = run_tool({"script": str(script), "frames": 10})

    assert fired
    assert result["exit_status"] == "timeout"
    assert result["frame_count"] == 3


def test_random_seed_seeds():
    result = run_tool(
        {"script": str(SCRIPTS / "minimal.py"), "frames": 1, "random_seed": 42}
    )
    assert result["seeded"] is True


def test_random_seed_default_is_unseeded():
    result = run_tool({"script": str(SCRIPTS / "minimal.py"), "frames": 1})
    assert result["seeded"] is False


def test_random_seed_seeds_python_stdlib_random():
    """random_seed must seed Python's stdlib random module — user scripts
    routinely call random.randint / random.choice for spawn timing and
    particle scatter. Without seeding stdlib random, two runs with the
    same random_seed would diverge.
    """
    args = {
        "script": str(SCRIPTS / "python_random_user.py"),
        "frames": 5,
        "random_seed": 42,
        "snapshots": [{"frame": 4, "kind": "state", "attrs": ["samples"]}],
    }
    r1 = run_tool(args)
    r2 = run_tool(args)
    assert r1["exit_status"] == "ok" and r2["exit_status"] == "ok"
    v1 = r1["snapshots"][0]["values"]["samples"]
    v2 = r2["snapshots"][0]["values"]["samples"]
    assert v1 == v2, f"stdlib random not seeded: run-1 {v1} != run-2 {v2}"
    assert len(v1) == 5


def test_random_seed_controls_rngs_during_app_initialization():
    """The tool seed must win before module and App initialization consume either RNG."""
    import pyxel

    def observe(ambient_seed):
        random.seed(ambient_seed)
        if pyxel.width > 0:
            pyxel.rseed(ambient_seed)
        result = run_tool(
            {
                "script": str(SCRIPTS / "import_time_random.py"),
                "frames": 1,
                "random_seed": 2468,
                "snapshots": [
                    {
                        "frame": 0,
                        "kind": "state",
                        "attrs": [
                            "module_stdlib_value",
                            "module_pyxel_value",
                            "stdlib_value",
                            "pyxel_value",
                        ],
                    }
                ],
            }
        )
        assert result["exit_status"] == "ok"
        return result["snapshots"][0]["values"]

    first = observe(11)
    second = observe(97)

    assert first == second


def test_noise_seed_before_and_after_init_and_game_override(tmp_path):
    import pyxel

    game = tmp_path / "noise.py"
    source = (
        "import pyxel\n"
        "early = pyxel.noise(0.25, 0.5, 0.75)\n"
        "pyxel.init(8, 8)\n"
        "late = pyxel.noise(0.25, 0.5, 0.75)\n"
        "pyxel.show()\n"
    )
    game.write_text(source)

    def read(seed):
        pyxel.nseed(37)
        d = run_tool(
            {
                "script": str(game),
                "frames": 1,
                "random_seed": seed,
                "snapshots": [
                    {"kind": "state", "frame": 0, "attrs": ["early", "late"]}
                ],
            }
        )
        assert d["ok"], d["errors"]
        return d["snapshots"][0]["values"]

    def expected(seed):
        pyxel.nseed(seed)
        value = pyxel.noise(0.25, 0.5, 0.75)
        return {"early": value, "late": value}

    assert read(None) == expected(37)
    for seed in [0, 77, 2**32 - 1]:
        assert read(seed) == expected(seed)
    game.write_text(source.replace("early =", "pyxel.nseed(88)\nearly ="))
    assert read(77) == expected(88)


def test_random_seed_overflow_rejected_before_running_game(tmp_path):
    game = tmp_path / "unused.py"
    game.write_text("raise AssertionError('game should not run')")
    result = run_tool({"script": str(game), "frames": 1, "random_seed": 2**32})
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"
    assert "random_seed" in result["errors"][0]["message"]


def test_frames_zero_is_validation_error():
    result = run_tool({"script": str(SCRIPTS / "minimal.py"), "frames": 0})
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


def test_init_crash_reports_script_import():
    result = run_tool({"script": str(SCRIPTS / "crashing_init.py"), "frames": 1})
    assert result["exit_status"] == "crashed"
    assert result["errors"][0]["phase"] == "script_import"


def test_update_crash_reports_game_loop_with_frame():
    result = run_tool({"script": str(SCRIPTS / "crashing_update.py"), "frames": 30})
    assert result["exit_status"] == "crashed"
    assert result["errors"][0]["phase"] == "game_loop"
    assert result["errors"][0]["frame"] == 5
    assert result["frame_count"] == 5


def test_missing_asset_reports_asset_load():
    result = run_tool({"script": str(SCRIPTS / "missing_asset.py"), "frames": 1})
    assert result["exit_status"] == "crashed"
    assert result["errors"][0]["phase"] == "asset_load"


def test_no_pyxel_run_reports_script_import():
    """Script that calls pyxel.init but never pyxel.run should crash via
    RunNotCalledError → script_import phase."""
    result = run_tool({"script": str(SCRIPTS / "no_pyxel_run.py"), "frames": 1})
    assert result["exit_status"] == "crashed"
    assert result["errors"][0]["phase"] == "script_import"


def test_no_main_guard_script_runs():
    """Script that instantiates App() at top level (no `__main__` guard) should
    still load and complete normally."""
    result = run_tool({"script": str(SCRIPTS / "no_main_guard.py"), "frames": 2})
    assert result["exit_status"] == "ok"
    assert result["frame_count"] == 2


def test_crash_at_first_frame():
    """update() raising on the very first call must report frame=0,
    frame_count=0, exit_status=crashed."""
    result = run_tool({"script": str(SCRIPTS / "crashing_first_frame.py"), "frames": 5})
    assert result["exit_status"] == "crashed"
    assert result["frame_count"] == 0
    assert result["errors"][0]["phase"] == "game_loop"
    assert result["errors"][0]["frame"] == 0


def test_negative_random_seed_is_validation_error():
    """random_seed must be non-negative int."""
    result = run_tool(
        {"script": str(SCRIPTS / "minimal.py"), "frames": 1, "random_seed": -1}
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


def test_timeout_default_is_10():
    """Default timeout should be 10 (informational only — enforcement is at server)."""
    result = run_tool({"script": str(SCRIPTS / "minimal.py"), "frames": 1})
    assert result["exit_status"] == "ok"


def test_timeout_must_be_positive():
    result = run_tool(
        {"script": str(SCRIPTS / "minimal.py"), "frames": 1, "timeout": 0}
    )
    assert result["exit_status"] == "invalid"
    assert "timeout" in result["errors"][0]["message"].lower()


def test_log_captures_print_output():
    result = run_tool({"script": str(SCRIPTS / "printing.py"), "frames": 3})
    assert "init message" in result["log"]
    assert "update at frame 0" in result["log"]
    assert "update at frame 2" in result["log"]


def test_log_empty_when_no_print():
    """Script that never prints must produce an empty log string."""
    result = run_tool({"script": str(SCRIPTS / "minimal.py"), "frames": 3})
    assert result["log"] == ""


def test_log_includes_stderr():
    """Script that writes to sys.stderr must have that text in log."""
    result = run_tool({"script": str(SCRIPTS / "stderr_printing.py"), "frames": 1})
    assert "stderr message" in result["log"]


# --- Inputs ---


def _mouse_simulation_supported() -> bool:
    """Check whether Pyxel exposes either set_mouse_pos or mutable mouse_x/y."""
    import pyxel

    if hasattr(pyxel, "set_mouse_pos"):
        return True
    try:
        pyxel.mouse_x = 0  # type: ignore[attr-defined]
        return True
    except (AttributeError, TypeError):
        return False


def test_inputs_drive_state():
    result = run_tool(
        {
            "script": str(SCRIPTS / "btn_responder.py"),
            "frames": 10,
            "inputs": [{"frame": 0, "buttons": ["KEY_RIGHT"]}],
            "snapshots": [{"frame": 9, "kind": "state", "attrs": ["x"]}],
        }
    )
    # Right held for 10 frames → x should be 10 (one increment per update)
    assert result["exit_status"] == "ok"
    assert result["errors"] == []
    assert result["snapshots"][0]["values"]["x"] == 10


def test_btnp_only_on_press_edge():
    result = run_tool(
        {
            "script": str(SCRIPTS / "btnp_responder.py"),
            "frames": 20,
            "inputs": [
                {"frame": 0, "buttons": ["KEY_SPACE"]},
                {"frame": 3, "buttons": []},
                {"frame": 6, "buttons": ["KEY_SPACE"]},
                {"frame": 10, "buttons": []},
            ],
            "snapshots": [{"frame": 19, "kind": "state", "attrs": ["jumps"]}],
        }
    )
    # Two press edges → jumps == 2
    assert result["exit_status"] == "ok"
    assert result["errors"] == []
    assert result["snapshots"][0]["values"]["jumps"] == 2


def test_input_release_stops_movement():
    result = run_tool(
        {
            "script": str(SCRIPTS / "btn_responder.py"),
            "frames": 10,
            "inputs": [
                {"frame": 0, "buttons": ["KEY_RIGHT"]},
                {"frame": 5, "buttons": []},
            ],
            "snapshots": [{"frame": 9, "kind": "state", "attrs": ["x"]}],
        }
    )
    # x should increment for frames 0-4 (5 increments), held at 5 onwards
    assert result["exit_status"] == "ok"
    assert result["errors"] == []
    assert result["snapshots"][0]["values"]["x"] == 5


def test_axes_input():
    result = run_tool(
        {
            "script": str(SCRIPTS / "axes_responder.py"),
            "frames": 5,
            "inputs": [{"frame": 2, "axes": {"GAMEPAD1_AXIS_LEFTX": 0.5}}],
            "snapshots": [{"frame": 4, "kind": "state", "attrs": ["last_x_axis"]}],
        }
    )
    # Verify the script saw the axis value (modulo Pyxel's internal int range)
    assert result["exit_status"] == "ok"
    assert result["errors"] == []
    assert result["snapshots"][0]["values"]["last_x_axis"] != 0


@pytest.mark.skipif(
    not _mouse_simulation_supported(), reason="Pyxel version lacks mouse simulation API"
)
def test_mouse_pos_input():
    result = run_tool(
        {
            "script": str(SCRIPTS / "mouse_responder.py"),
            "frames": 3,
            "inputs": [{"frame": 0, "mouse_pos": [42, 17]}],
            "snapshots": [{"frame": 2, "kind": "state", "attrs": ["last_x", "last_y"]}],
        }
    )
    assert result["exit_status"] == "ok"
    assert result["errors"] == []
    assert result["snapshots"][0]["values"]["last_x"] == 42
    assert result["snapshots"][0]["values"]["last_y"] == 17


# --- Snapshot integration tests ---


def test_run_with_screen_image_snapshot(tmp_path):
    out = tmp_path / "f2.png"
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [{"frame": 2, "kind": "screen_image", "output": str(out)}],
        }
    )
    assert result["exit_status"] == "ok"
    assert len(result["snapshots"]) == 1
    assert result["snapshots"][0]["frame"] == 2
    assert result["snapshots"][0]["kind"] == "screen_image"
    assert out.exists()


def _patch_callback_presentation(monkeypatch, replacement):
    import pyxel

    if hasattr(pyxel.pyxel_binding, "_advance_headless_frame"):
        monkeypatch.setattr(pyxel.pyxel_binding, "_advance_headless_frame", replacement)
    else:
        monkeypatch.setattr(pyxel, "flip", replacement)


def test_screen_snapshot_is_captured_before_flip(monkeypatch, tmp_path):

    from pyxel_mcp.observe._harnesses.tools import run as run_module

    events = []

    def capture(snapshot):
        events.append("capture")
        return {
            "frame": snapshot["frame"],
            "kind": "screen_image",
            "path": snapshot["output"],
            "size": [1, 1],
        }

    _patch_callback_presentation(monkeypatch, lambda: events.append("flip"))
    monkeypatch.setattr(run_module._si_kind, "capture", capture)

    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 2,
            "snapshots": [
                {
                    "frame": 0,
                    "kind": "screen_image",
                    "output": str(tmp_path / "frame.png"),
                }
            ],
        }
    )

    assert result["exit_status"] == "ok"
    assert events.index("capture") < events.index("flip")


def test_end_snapshot_keeps_the_last_drawn_frame_before_flip(monkeypatch, tmp_path):
    from pyxel_mcp.observe._harnesses.tools import run as run_module

    events = []

    def capture(snapshot, *, image=None):
        events.append("capture")
        assert image is not None
        return {
            "frame": snapshot["frame"],
            "kind": "screen_image",
            "path": snapshot["output"],
            "size": [1, 1],
        }

    _patch_callback_presentation(monkeypatch, lambda: events.append("flip"))
    monkeypatch.setattr(run_module._si_kind, "capture", capture)

    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 2,
            "snapshots": [
                {
                    "frame": "end",
                    "kind": "screen_image",
                    "output": str(tmp_path / "end.png"),
                }
            ],
        }
    )

    assert result["exit_status"] == "ok"
    assert events == ["flip", "capture"]


def test_flip_failure_keeps_the_completed_frame_and_snapshot(monkeypatch):
    def fail_flip():
        raise RuntimeError("flip failed")

    _patch_callback_presentation(monkeypatch, fail_flip)

    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 2,
            "snapshots": [{"frame": 0, "kind": "state"}],
        }
    )

    assert result["exit_status"] == "crashed"
    assert result["frame_count"] == 1
    assert [snap["frame"] for snap in result["snapshots"]] == [0]
    assert result["errors"][0]["frame"] == 0


def test_snapshot_failure_returns_a_complete_run_result(monkeypatch, tmp_path):
    from pyxel_mcp.observe._harnesses.tools import run as run_module

    def fail_capture(_snapshot):
        raise OSError("snapshot failed")

    monkeypatch.setattr(run_module._si_kind, "capture", fail_capture)

    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 1,
            "snapshots": [
                {
                    "frame": 0,
                    "kind": "screen_image",
                    "output": str(tmp_path / "frame.png"),
                }
            ],
        }
    )

    assert result["exit_status"] == "crashed"
    assert result["frame_count"] == 1
    assert result["snapshots"] == []
    assert result["errors"][0]["phase"] == "artifact"
    assert result["errors"][0]["frame"] == 0


def test_video_encode_failure_returns_a_complete_run_result(monkeypatch, tmp_path):
    from pyxel_mcp.observe._harnesses._common.snapshot_kinds import video

    def fail_encode(_self):
        raise OSError("encode failed")

    monkeypatch.setattr(video.VideoAccumulator, "encode", fail_encode)

    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 1,
            "snapshots": [
                {
                    "kind": "video",
                    "start_frame": 0,
                    "end_frame": 1,
                    "output": str(tmp_path / "play.gif"),
                }
            ],
        }
    )

    assert result["exit_status"] == "crashed"
    assert result["frame_count"] == 1
    assert result["errors"][0]["phase"] == "artifact"


def test_run_with_screen_grid_snapshot():
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 3,
            "snapshots": [{"frame": 1, "kind": "screen_grid"}],
        }
    )
    snap = result["snapshots"][0]
    assert snap["kind"] == "screen_grid"
    assert "grid" in snap


def test_run_with_state_snapshot():
    """stateful_app.App.update increments counter each frame.
    After 5 frames (f=0..4), update is called 5 times → counter == 5."""
    result = run_tool(
        {
            "script": str(SCRIPTS / "stateful_app.py"),
            "frames": 5,
            "snapshots": [{"frame": 4, "kind": "state", "attrs": ["counter"]}],
        }
    )
    assert result["snapshots"][0]["values"]["counter"] == 5


def test_run_with_video_snapshot(tmp_path):
    out = tmp_path / "play.gif"
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 10,
            "snapshots": [
                {
                    "kind": "video",
                    "start_frame": 0,
                    "end_frame": 10,
                    "fps": 30,
                    "output": str(out),
                }
            ],
        }
    )
    assert out.exists()
    snap = result["snapshots"][0]
    assert snap["kind"] == "video"
    assert snap["frames_encoded"] == 10


def test_invalid_snapshot_kind_is_validation_error():
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 1,
            "snapshots": [{"frame": 0, "kind": "bogus"}],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


# --- Multi-frame snapshots ---


def test_multi_frame_screen_image(tmp_path):
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 10,
            "snapshots": [
                {
                    "frames": "0:10:2",
                    "kind": "screen_image",
                    "output_pattern": str(tmp_path / "f-{frame}.png"),
                }
            ],
        }
    )
    assert result["exit_status"] == "ok"
    assert result["errors"] == []
    assert len(result["snapshots"]) == 5
    for r in result["snapshots"]:
        assert (tmp_path / f"f-{r['frame']:05d}.png").exists()


def test_multi_frame_state():
    result = run_tool(
        {
            "script": str(SCRIPTS / "stateful_app.py"),
            "frames": 5,
            "snapshots": [{"frames": [1, 3], "kind": "state", "attrs": ["counter"]}],
        }
    )
    assert result["exit_status"] == "ok"
    assert result["errors"] == []
    assert len(result["snapshots"]) == 2
    assert result["snapshots"][0]["frame"] == 1
    assert result["snapshots"][1]["frame"] == 3


def test_explicit_list_dedupe_warning():
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 10,
            "snapshots": [{"frames": [3, 1, 3], "kind": "state"}],
        }
    )
    assert result["exit_status"] == "ok"
    assert result["errors"] == []
    # Dedupe + sort → [1, 3]
    assert len(result["snapshots"]) == 2
    # Warning must appear in log
    assert "sorted" in result["log"].lower()


def test_frame_and_frames_conflict_is_validation_error():
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [{"frame": 1, "frames": [2, 3], "kind": "state"}],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


def test_output_and_output_pattern_conflict_is_validation_error(tmp_path):
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [
                {
                    "frames": [1, 2],
                    "kind": "screen_image",
                    "output": str(tmp_path / "f.png"),
                    "output_pattern": str(tmp_path / "f-{frame}.png"),
                }
            ],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


def test_single_frame_with_output_pattern_is_validation_error(tmp_path):
    """Single-frame mode requires `output`, not `output_pattern`."""
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [
                {
                    "frame": 1,
                    "kind": "screen_image",
                    "output_pattern": str(tmp_path / "f-{frame}.png"),
                }
            ],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


def test_single_frame_screen_image_without_output_is_validation_error():
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [{"frame": 1, "kind": "screen_image"}],
        }
    )
    assert result["ok"] is False
    assert result["exit_status"] == "invalid"
    assert result["snapshots"] == []
    assert result["errors"][0]["phase"] == "validation"
    assert "output" in result["errors"][0]["message"]


def test_single_frame_screen_image_output_must_be_absolute():
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [{"frame": 1, "kind": "screen_image", "output": "frame.png"}],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"
    assert "absolute" in result["errors"][0]["message"]


def test_single_frame_screen_image_output_rejects_unexpanded_home():
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [
                {"frame": 1, "kind": "screen_image", "output": "~/frame.png"}
            ],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"
    assert "absolute" in result["errors"][0]["message"]


@pytest.mark.parametrize("extension", ["jpg", "PNG"])
def test_single_frame_screen_image_output_requires_png(tmp_path, extension):
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 1,
            "snapshots": [
                {
                    "frame": 0,
                    "kind": "screen_image",
                    "output": str(tmp_path / f"frame.{extension}"),
                }
            ],
        }
    )

    assert result["exit_status"] == "invalid"
    assert ".png" in result["errors"][0]["message"]


def test_multi_frame_screen_image_output_pattern_requires_png(tmp_path):
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 1,
            "snapshots": [
                {
                    "frames": [0],
                    "kind": "screen_image",
                    "output_pattern": str(tmp_path / "frame-{frame}.jpg"),
                }
            ],
        }
    )

    assert result["exit_status"] == "invalid"
    assert ".png" in result["errors"][0]["message"]


def test_video_with_frames_is_validation_error(tmp_path):
    out = tmp_path / "play.gif"
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [
                {
                    "kind": "video",
                    "frames": [0, 1, 2],
                    "output": str(out),
                }
            ],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"
    assert "frames" in result["errors"][0]["message"].lower()


def test_multi_frame_screen_image_without_output_pattern_is_validation_error():
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [{"frames": [0, 1], "kind": "screen_image"}],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


def test_output_pattern_missing_frame_token_is_validation_error(tmp_path):
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [
                {
                    "frames": [0, 1],
                    "kind": "screen_image",
                    "output_pattern": str(tmp_path / "no-token.png"),
                }
            ],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


def test_output_pattern_zero_padded(tmp_path):
    """Resolved filenames use 5-digit zero-padded {frame}."""
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [
                {
                    "frames": [3],
                    "kind": "screen_image",
                    "output_pattern": str(tmp_path / "f-{frame}.png"),
                }
            ],
        }
    )
    assert result["exit_status"] == "ok"
    assert result["errors"] == []
    # Path should be f-00003.png, not f-3.png
    assert (tmp_path / "f-00003.png").exists()
    assert not (tmp_path / "f-3.png").exists()


def test_output_pattern_unrecognized_token_validation_error(tmp_path):
    """Format specifiers like {frame:03d} are rejected."""
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 10,
            "snapshots": [
                {
                    "frames": [0],
                    "kind": "screen_image",
                    "output_pattern": str(tmp_path / "f-{frame:03d}.png"),
                }
            ],
        }
    )
    assert result["exit_status"] == "invalid"


def test_output_pattern_unknown_token_validation_error(tmp_path):
    """Unknown tokens like {foo} are rejected."""
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [
                {
                    "frames": [0],
                    "kind": "screen_image",
                    "output_pattern": str(tmp_path / "f-{frame}-{foo}.png"),
                }
            ],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


def test_script_output_is_retained_verbatim_in_log():
    result = run_tool({"script": str(SCRIPTS / "assert_passing.py"), "frames": 5})
    assert result["exit_status"] == "ok"
    assert result["errors"] == []
    assert "ASSERT PASS: midpoint_reached" in result["log"]
    assert "assertions" not in result


# --- Frame-bounds validation tests ---


def test_snapshot_frame_out_of_bounds_is_validation_error():
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [{"frame": 99, "kind": "state"}],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


def test_snapshot_negative_frame_is_validation_error():
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [{"frame": -1, "kind": "state"}],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


def test_snapshot_frame_at_last_valid_index_passes():
    """frame == frames - 1 must be accepted (last valid index)."""
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [{"frame": 4, "kind": "state"}],
        }
    )
    assert result["exit_status"] == "ok"


def test_snapshot_frame_equal_to_frames_is_validation_error():
    """frame == frames is out of range (0-based, strictly < frames)."""
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [{"frame": 5, "kind": "state"}],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


def test_video_end_frame_exceeds_run_frames(tmp_path):
    out = tmp_path / "play.gif"
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [
                {
                    "kind": "video",
                    "start_frame": 0,
                    "end_frame": 99,
                    "fps": 30,
                    "output": str(out),
                }
            ],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


def test_video_start_geq_end_is_validation_error(tmp_path):
    out = tmp_path / "play.gif"
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [
                {
                    "kind": "video",
                    "start_frame": 3,
                    "end_frame": 3,
                    "fps": 30,
                    "output": str(out),
                }
            ],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


def test_video_negative_start_frame_is_validation_error(tmp_path):
    """start_frame < 0 must be rejected."""
    out = tmp_path / "play.gif"
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [
                {
                    "kind": "video",
                    "start_frame": -1,
                    "end_frame": 5,
                    "fps": 30,
                    "output": str(out),
                }
            ],
        }
    )
    assert result["exit_status"] == "invalid"
    assert result["errors"][0]["phase"] == "validation"


def test_video_full_range_passes(tmp_path):
    """start_frame=0, end_frame=frames must pass (end_frame <= frames is allowed)."""
    out = tmp_path / "play.gif"
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 5,
            "snapshots": [
                {
                    "kind": "video",
                    "start_frame": 0,
                    "end_frame": 5,
                    "fps": 30,
                    "output": str(out),
                }
            ],
        }
    )
    assert result["exit_status"] == "ok"


def test_screen_image_inline_flag_is_echoed_and_validated(tmp_path):
    flagged = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 2,
            "snapshots": [
                {"kind": "screen_image", "frame": 0, "output": str(tmp_path / "a.png")},
                {
                    "kind": "screen_image",
                    "frame": 1,
                    "output": str(tmp_path / "b.png"),
                    "inline": True,
                },
            ],
        }
    )
    assert [snap["inline"] for snap in flagged["snapshots"]] == [False, True]

    rejected = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 1,
            "snapshots": [
                {
                    "kind": "screen_image",
                    "frame": 0,
                    "output": str(tmp_path / "c.png"),
                    "inline": "yes",
                },
            ],
        }
    )
    assert rejected["exit_status"] == "invalid"
    assert "inline" in rejected["errors"][0]["message"]


def test_input_after_budget_is_reported_without_invalidating_a_shorter_replay():
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 2,
            "inputs": [{"frame": 2, "buttons": ["KEY_RIGHT"]}],
        }
    )
    assert result["ok"]
    assert "outside the frame budget" in result["log"] and "frame 2" in result["log"]


def test_video_fallback_cannot_overwrite_a_gif(tmp_path, monkeypatch):
    from pyxel_mcp.observe._harnesses._common.snapshot_kinds import video

    monkeypatch.setattr(video, "_ffmpeg_available", lambda: False)
    result = run_tool(
        {
            "script": str(SCRIPTS / "minimal.py"),
            "frames": 2,
            "snapshots": [
                {
                    "kind": "video",
                    "start_frame": 0,
                    "end_frame": 2,
                    "output": str(tmp_path / name),
                }
                for name in ("test.mp4", "test.gif")
            ],
        }
    )
    assert result["exit_status"] == "invalid"
    assert not list(tmp_path.iterdir())
