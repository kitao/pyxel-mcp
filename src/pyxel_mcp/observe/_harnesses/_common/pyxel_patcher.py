"""Headless Pyxel + run-intercept."""

from __future__ import annotations

import contextlib
import inspect
import operator
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pyxel_mcp.contracts import FrameClock


class RunNotCalledError(RuntimeError):
    """Script did not invoke pyxel.run during import."""


class ObservationFinished(BaseException):
    """The requested observation completed inside the script's pyxel.run call."""


class QuitRequested(BaseException):
    """The script requested an orderly end without terminating the harness."""


# Stop requests the harness turns into an orderly end of observation.
# pyxel.reset() would otherwise re-execute the harness process itself.
STOP_CALLS = ("pyxel.quit()", "pyxel.reset()")


def headless_step() -> Callable[[], None] | None:
    import pyxel

    step = getattr(pyxel.pyxel_binding, "_advance_headless_frame", None)
    return step if callable(step) else None


def frame_clock(
    step: Callable[[], None] | None, *, realtime: bool = False
) -> FrameClock:
    if step is None or realtime or os.getenv("PYXEL_HEADLESS_STEP", "1") != "1":
        return "realtime"
    return "step"


@dataclass
class PreLoopState:
    """Captured at the pre-loop checkpoint."""

    update_callback: Callable | None = None
    draw_callback: Callable | None = None
    app_instance: object | None = None  # update_callback.__self__ if bound; else None
    run_called: bool = False
    advance_headless_frame: Callable[[], None] | None = None
    clock: FrameClock | None = None
    game_fps: int = 30
    realtime_fps: int | None = None
    quit_requested: bool = False
    stop_call: str = STOP_CALLS[0]  # which call requested the stop
    process: int = field(default_factory=os.getpid)

    def request_exit(self, exc: SystemExit) -> str | None:
        """Treat sys.exit() like pyxel.quit(). Return a message if it reports failure."""
        if os.getpid() != self.process:
            raise exc  # A forked helper ends on its own. Only the game reports.
        self.quit_requested = True
        self.stop_call = "sys.exit()"
        if exc.code is None or exc.code == 0:
            return None
        if isinstance(exc.code, int):
            return f"script exited with status {exc.code}"
        return f"script exited: {exc.code}"

    def stop_notice(self, frames: int) -> str:
        notice = (
            f"script called {self.stop_call}; "
            f"stopped after {frames} completed frame(s)."
        )
        if self.stop_call == "pyxel.reset()":
            notice += " The restart is not emulated."
        return notice

    def require_run_called(self) -> None:
        if not self.run_called:
            raise RunNotCalledError(
                "script did not call pyxel.run, pyxel.show, or pyxel.flip"
            )


@contextlib.contextmanager
def headless_pyxel(
    *,
    random_seed: int | None = None,
    on_run: Callable[[PreLoopState], None] | None = None,
    on_flip: Callable[[PreLoopState], None] | None = None,
    on_init: Callable[[], None] | None = None,
    realtime: bool = False,
):
    """Context manager: sets SDL headless, intercepts pyxel.run, restores on exit.

    Yields a PreLoopState that the caller fills via the script's pyxel.run call.
    When on_run is provided, execute it synchronously at that call site and
    then raise ObservationFinished to stop the surrounding script. This keeps
    resources surrounding pyxel.run alive while the observation runs. Without
    on_run, only capture callbacks for callers that drive them separately.
    pyxel.quit and pyxel.reset raise QuitRequested instead of terminating or
    re-executing the process.

    pyxel.init is also patched to inject headless=True and silently skip
    re-initialization when Pyxel is already initialized (width > 0). An
    optional RNG seed is applied before script import and again after init,
    because initialization may reset Pyxel's RNG. Re-init is relevant only in
    test processes that share Pyxel state; production calls use subprocesses.
    """
    import pyxel

    state = PreLoopState(advance_headless_frame=headless_step())

    if random_seed is not None:
        pyxel.rseed(random_seed)
        # Noise has its own generator. It survives init, so a game's explicit
        # nseed before init must still take precedence.
        pyxel.nseed(random_seed)

    def _capture_run(update, draw, *args, **kwargs):
        if state.quit_requested:
            raise QuitRequested
        if on_run is not None and state.run_called:
            raise RuntimeError(
                "recursive or repeated pyxel.run calls are not supported"
            )
        state.update_callback = update
        state.draw_callback = draw
        state.app_instance = getattr(update, "__self__", None)
        state.run_called = True
        if on_run is not None:
            on_run(state)
            raise ObservationFinished

    def _stop_requester(call: str) -> Callable[[], None]:
        def request_stop():
            state.quit_requested = True
            state.stop_call = call
            raise QuitRequested

        return request_stop

    def _idle():
        pass

    def _show():
        # Pyxel.show retains the screen as an image and redraws it every frame.
        image = pyxel.Image(pyxel.width, pyxel.height)
        image.blt(0, 0, pyxel.screen, 0, 0, image.width, image.height)
        _capture_run(
            _idle, lambda: pyxel.blt(0, 0, image, 0, 0, image.width, image.height)
        )

    def _flip():
        if state.quit_requested:
            raise QuitRequested
        if on_flip is not None:
            on_flip(state)
        elif state.run_called:
            saved_flip()
        else:
            # Asset readers stop at the first presented frame.
            _capture_run(_idle, _idle)

    saved_show = pyxel.show
    saved_flip = pyxel.flip
    saved_run = pyxel.run
    saved_init = pyxel.init
    saved_quit = pyxel.quit
    saved_reset = pyxel.reset
    saved_video_env = os.environ.get("SDL_VIDEODRIVER")
    saved_audio_env = os.environ.get("SDL_AUDIODRIVER")
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["SDL_AUDIODRIVER"] = "dummy"

    def _headless_init(*args, **kwargs):
        # Skip if already initialized; safe because each production invocation
        # runs in a fresh subprocess — only test processes share module state.
        if pyxel.width > 0:
            if random_seed is not None:
                pyxel.rseed(random_seed)
            if on_init is not None:
                on_init()
            return
        # Bind before overriding so positional fps/headless arguments do not
        # conflict with injected keyword arguments.
        init_args = inspect.signature(saved_init).bind(*args, **kwargs)
        init_args.arguments["headless"] = True
        # Video snapshots handle recording; retain the game's own FPS for simulation.
        init_args.arguments["capture_sec"] = 0
        # pyxel.init chdirs to the directory of the file that called it. Seen
        # from Pyxel that file is this wrapper, so redo the move for the real
        # caller, exactly where `python game.py` would have ended up.
        caller_dir = os.path.dirname(sys._getframe(1).f_code.co_filename) or "."
        # Select the audio clock before native init opens its device.
        step_env = "PYXEL_HEADLESS_STEP"
        previous_step = os.environ.get(step_env)
        clock = "0" if realtime else os.environ.get(step_env, "1")
        mode = frame_clock(state.advance_headless_frame, realtime=realtime)
        use_realtime = on_flip is not None and mode == "realtime"
        fps = init_args.arguments.get("fps")
        if on_flip is not None and fps is not None:
            # Share one conversion with native init, including integer-like objects.
            fps = init_args.arguments["fps"] = operator.index(fps)
        set_clock = on_flip is not None and clock != previous_step
        if set_clock:
            os.environ[step_env] = clock
        try:
            saved_init(*init_args.args, **init_args.kwargs)
        finally:
            if set_clock:
                if previous_step is None:
                    os.environ.pop(step_env, None)
                else:
                    os.environ[step_env] = previous_step
            os.chdir(caller_dir)
        state.clock = mode
        if on_flip is not None and fps is not None:
            state.game_fps = fps
        if use_realtime:
            state.realtime_fps = state.game_fps
        if random_seed is not None:
            pyxel.rseed(random_seed)

        if on_init is not None:
            on_init()

    if on_run is not None:
        pyxel.show = _show
        pyxel.flip = _flip
    pyxel.init = _headless_init
    pyxel.run = _capture_run
    pyxel.quit = _stop_requester(STOP_CALLS[0])
    pyxel.reset = _stop_requester(STOP_CALLS[1])
    try:
        yield state
    finally:
        pyxel.show = saved_show
        pyxel.flip = saved_flip
        pyxel.run = saved_run
        pyxel.init = saved_init
        pyxel.quit = saved_quit
        pyxel.reset = saved_reset
        if saved_video_env is None:
            os.environ.pop("SDL_VIDEODRIVER", None)
        else:
            os.environ["SDL_VIDEODRIVER"] = saved_video_env
        if saved_audio_env is None:
            os.environ.pop("SDL_AUDIODRIVER", None)
        else:
            os.environ["SDL_AUDIODRIVER"] = saved_audio_env
