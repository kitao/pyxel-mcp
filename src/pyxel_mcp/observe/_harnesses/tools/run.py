"""run(script, frames, ...) — dynamic execution driver."""

from __future__ import annotations

import re
import signal
import sys
import threading
import time
import traceback as _tb
from collections import defaultdict
from pathlib import Path
from typing import Any

from pydantic import ValidationError as ModelValidationError

from pyxel_mcp.contracts import RunRequest
from pyxel_mcp.observe._harnesses._common import output_log
from pyxel_mcp.observe._harnesses._common.artifact_path import (
    OutputFiles,
    absolute_path_error,
)
from pyxel_mcp.observe._harnesses._common.changes import ChangeHistory
from pyxel_mcp.observe._harnesses._common.deferred_snapshots import DeferredSnapshots
from pyxel_mcp.observe._harnesses._common.error_capture import (
    ErrorPhase,
    make_error,
    make_validation_error,
)
from pyxel_mcp.observe._harnesses._common.input_scheduler import (
    InputScheduler,
    ValidationError,
)
from pyxel_mcp.observe._harnesses._common.line_trace import LineTrace, TraceError
from pyxel_mcp.observe._harnesses._common.pyxel_patcher import (
    ObservationFinished,
    PreLoopState,
    QuitRequested,
    RunNotCalledError,
    headless_pyxel,
)
from pyxel_mcp.observe._harnesses._common.range_parser import (
    RangeError,
)
from pyxel_mcp.observe._harnesses._common.range_parser import (
    resolve_frames as _resolve_frames,
)
from pyxel_mcp.observe._harnesses._common.script_loader import (
    describe_failure,
    load_script_module,
    resolve_script_path,
)
from pyxel_mcp.observe._harnesses._common.snapshot_kinds import (
    screen_grid as _sg_kind,
)
from pyxel_mcp.observe._harnesses._common.snapshot_kinds import (
    screen_image as _si_kind,
)
from pyxel_mcp.observe._harnesses._common.snapshot_kinds import (
    state as _state_kind,
)
from pyxel_mcp.observe._harnesses._common.snapshot_kinds import (
    video as _video_kind,
)
from pyxel_mcp.observe._harnesses._common.until_condition import (
    UntilCondition,
    UntilError,
)


class _ValidationFailed(Exception):
    """Raised internally when payload validation fails; carries the error dict."""

    def __init__(self, err: dict):
        self.err = err


class _DeadlineExceeded(BaseException):
    """The run reached its timeout while script code was executing."""


def _interrupting_deadline(exc: BaseException | None) -> _DeadlineExceeded | None:
    """Find the timeout even if script cleanup replaced it with a quit or an exit."""
    while exc is not None and not isinstance(exc, _DeadlineExceeded):
        exc = exc.__context__
    return exc


def _deadline_traceback() -> str | None:
    """Format where script code was interrupted, without the harness's own frames."""
    exc = _interrupting_deadline(sys.exception())
    if exc is None:
        return None
    frames = [
        frame
        for frame in _tb.extract_tb(exc.__traceback__)
        if not (frame.filename == __file__ and frame.name == "_expire")
        and frame.filename != output_log.__file__
    ]
    return (
        "Traceback (most recent call last):\n"
        + "".join(_tb.format_list(frames))
        + "Interrupted here when the timeout expired.\n"
    )


class _DeadlineAlarm:
    """Interrupt script code that is still running when the timeout expires.

    A hung update, draw, or import would otherwise only end when the server
    kills the process, losing every observation taken so far. Outside the main
    thread only frame boundaries are checked.
    """

    def __init__(self, deadline: float):
        self._armed = False
        self._deadline = deadline

    def _expire(self, signum, frame):
        if self._armed:
            raise _DeadlineExceeded

    def arm(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            return
        signal.signal(signal.SIGALRM, self._expire)
        self._armed = True
        signal.setitimer(
            signal.ITIMER_REAL, max(self._deadline - time.monotonic(), 0.001)
        )

    def disarm(self) -> None:
        # Clear the flag first so a signal already pending cannot raise. Keep the
        # handler, since that signal would end the process by default.
        if not self._armed:
            return
        self._armed = False
        signal.setitimer(signal.ITIMER_REAL, 0)


def _set_async_exception(thread_id: int, exception: type[BaseException] | None) -> None:
    import ctypes

    ctypes.pythonapi.PyThreadState_SetAsyncExc(
        ctypes.c_ulong(thread_id), exception and ctypes.py_object(exception)
    )


class _DeadlineWatchdog:
    """The same interrupt for Windows, which has no SIGALRM.

    A thread raises the exception in the main thread between two bytecodes. It
    cannot interrupt a blocking native call such as a long time.sleep().
    """

    def __init__(self, deadline: float):
        self._armed = False
        self._deadline = deadline
        self._main: int | None = None
        # Held while checking the flag and raising, so that disarm() can
        # withdraw an exception that has not reached the main thread yet.
        # Reentrant, because that exception can also arrive inside disarm().
        self._raising = threading.RLock()

    def _watch(self, thread_id: int) -> None:
        time.sleep(max(self._deadline - time.monotonic(), 0))
        while True:
            with self._raising:
                if self._armed:
                    self._armed = False
                    _set_async_exception(thread_id, _DeadlineExceeded)
            time.sleep(0.01)

    def arm(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            return
        self._armed = True
        if self._main is None:
            self._main = threading.get_ident()
            threading.Thread(
                target=self._watch, args=(self._main,), daemon=True
            ).start()

    def disarm(self) -> None:
        self._armed = False
        if self._main is not None:
            with self._raising:
                _set_async_exception(self._main, None)


def _deadline_alarm(deadline: float) -> _DeadlineAlarm | _DeadlineWatchdog:
    if hasattr(signal, "setitimer"):
        return _DeadlineAlarm(deadline)
    return _DeadlineWatchdog(deadline)


def _empty_result(*, exit_status: str = "ok", errors: list | None = None) -> dict:
    errs = errors or []
    return {
        "ok": _is_ok(exit_status, errs),
        "snapshots": [],
        "trace": [],
        "exit_status": exit_status,
        "frame_count": 0,
        "elapsed_seconds": 0.0,
        "log": "",
        "seeded": False,
        "until_met": None,
        "clock": None,
        "until_unresolved_frames": 0,
        "errors": errs,
    }


def _is_ok(exit_status: str, errors: list) -> bool:
    """Successful completion includes the frame cap, until, and explicit quit."""
    return len(errors) == 0 and exit_status == "ok"


def _substitute_output_pattern(pattern: str, frame: int) -> str:
    """Replace {frame} with 5-digit zero-padded integer; reject other tokens.

    Raises ValueError for format specifiers ({frame:03d}) or unknown tokens ({foo}).
    """
    if re.search(r"\{[^}]*:[^}]*\}", pattern):
        raise ValueError(
            "output_pattern: format specifiers like {frame:03d} not supported"
        )
    if "{frame}" not in pattern:
        raise ValueError(f"output_pattern must contain literal {{frame}}: {pattern!r}")
    other = re.search(r"\{(?!frame\b)[^}]+\}", pattern)
    if other:
        raise ValueError(f"output_pattern: unknown token {other.group(0)}")
    return pattern.replace("{frame}", f"{frame:05d}")


def _expand_multi_frame_snapshots(
    snaps: list[dict],
    total_frames: int,
) -> tuple[list[dict], list[str]]:
    """Expand any multi-frame snapshot (using `frames`) into N single-frame dicts.

    Returns (expanded_snaps, pending_warnings).
    Raises _ValidationFailed if any snapshot has structural errors.
    """
    expanded: list[dict] = []
    warnings: list[str] = []

    for i, snap in enumerate(snaps):
        kind = snap["kind"]
        if "output_pattern" in snap:
            try:
                _substitute_output_pattern(snap["output_pattern"], 0)
            except ValueError as exc:
                raise _ValidationFailed(make_validation_error(str(exc))) from exc

        if "frames" not in snap:
            expanded.append(snap)
            continue

        # Resolve frames list
        try:
            resolved, was_normalized = _resolve_frames(
                snap["frames"], total_frames=total_frames
            )
        except RangeError as e:
            raise _ValidationFailed(
                make_validation_error(f"`snapshots[{i}].frames` error: {e}")
            )

        if was_normalized:
            warnings.append(
                f"snapshots[{i}]: frames list was sorted and/or deduplicated"
            )

        # Build one derived snapshot per resolved frame
        for f in resolved:
            derived = {
                k: v for k, v in snap.items() if k not in ("frames", "output_pattern")
            }
            derived["frame"] = f
            if kind == "screen_image":
                derived["output"] = _substitute_output_pattern(
                    snap["output_pattern"], f
                )
            expanded.append(derived)

    return expanded, warnings


def _validate(payload: dict[str, Any]) -> tuple[Any, ...]:
    """Apply the shared input contract, then resolve runtime-dependent values."""
    try:
        request = RunRequest.model_validate(payload)
    except ModelValidationError as exc:
        raise _ValidationFailed(make_validation_error(str(exc))) from exc

    try:
        path = resolve_script_path(request.script)
    except FileNotFoundError as exc:
        raise _ValidationFailed(
            make_validation_error(str(exc), path=request.script)
        ) from exc

    until_condition = None
    if request.until is not None:
        try:
            if not request.until.strip():
                raise ValueError("`until` must be a non-empty expression")
            until_condition = UntilCondition(request.until)
        except (SyntaxError, ValueError) as exc:
            raise _ValidationFailed(make_validation_error(str(exc))) from exc

    raw_snapshots = [snap.model_dump(exclude_none=True) for snap in request.snapshots]
    for i, snap in enumerate(raw_snapshots):
        output_field = (
            "output_pattern"
            if "frames" in snap or "last" in snap or snap["kind"] == "changes"
            else "output"
        )
        if snap["kind"] in ("screen_image", "video") or (
            snap["kind"] == "changes" and (snap["inline"] or "output_pattern" in snap)
        ):
            error = absolute_path_error(
                snap.get(output_field), f"snapshots[{i}].{output_field}"
            )
            if error:
                raise _ValidationFailed(make_validation_error(error))
        if snap["kind"] == "video":
            if Path(snap["output"]).suffix.lower() not in (".gif", ".mp4"):
                raise _ValidationFailed(
                    make_validation_error("video output extension must be .gif or .mp4")
                )
            if snap["end_frame"] > request.frames:
                raise _ValidationFailed(
                    make_validation_error(
                        f"video end_frame must be <= frames ({request.frames})"
                    )
                )
        elif isinstance(snap.get("frame"), int) and snap["frame"] >= request.frames:
            raise _ValidationFailed(
                make_validation_error(
                    f"snapshot frame must be < frames ({request.frames})"
                )
            )

    snapshots, warnings = _expand_multi_frame_snapshots(raw_snapshots, request.frames)
    planned = OutputFiles()
    patterns = OutputFiles()
    try:
        for snap in snapshots:
            if snap["kind"] == "video":
                planned.reserve(_video_kind.output_path(Path(snap["output"])))
            elif "output_pattern" in snap:
                # History and change images depend on the actual run.
                patterns.reserve(Path(snap["output_pattern"]))
            elif snap["kind"] == "screen_image":
                planned.reserve(Path(snap["output"]))
    except (OSError, RuntimeError, ValueError) as exc:
        raise _ValidationFailed(make_validation_error(str(exc))) from exc

    late_inputs = [
        event.frame for event in request.inputs if event.frame >= request.frames
    ]
    if late_inputs:
        warnings.append(
            f"{len(late_inputs)} input event(s) outside the frame budget "
            f"[0, {request.frames}) will be ignored, starting at frame {min(late_inputs)}"
        )
    try:
        scheduler = InputScheduler(request.inputs)
    except ValidationError as exc:
        raise _ValidationFailed(make_validation_error(str(exc))) from exc

    return path, request, snapshots, scheduler, warnings, until_condition


def _is_asset_load_error(tb_text: str) -> bool:
    """Classify a traceback as an asset-load failure by its message.

    Pyxel raises a plain Exception reading "Failed to open file '<path>'";
    Python's FileNotFoundError and "could not open" are accepted as well. A
    script raising a custom error with the same words is misclassified, so
    revisit this if Pyxel ever exposes a typed asset error.
    """
    lower = tb_text.lower()
    return (
        "filenotfounderror" in lower
        or "could not open" in lower
        or "failed to open file" in lower
    )


def _signal(snap: dict, result: dict | None) -> tuple | None:
    """Missing readings cannot establish a stall, even alongside a static HUD."""
    if result is None:
        return None
    if snap["kind"] == "screen_grid":
        region = result["region"]
        if region["w"] and region["h"]:
            return ("screen_grid", region, result["grid"])
    else:
        values = result["values"]
        if values and all(name in values for name in snap.get("attrs", ())):
            return ("state", snap.get("attrs"), values)
    return None


def run(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute a Pyxel script for a fixed number of frames and return a RunResult.

    Validates the payload, loads the script inside a headless Pyxel context,
    and drives update/draw inside the intercepted pyxel.run() call, preserving
    the script's active stack and resources throughout observation.
    Errors are caught per-phase and reported in the `errors` list rather than
    raised, so callers always receive a well-formed result dict.

    The result includes `ok: bool` — True iff `len(errors) == 0` AND
    `exit_status == "ok"`. A stalled or timed-out run still returns diagnostic
    data, but `ok` is false because the requested frame budget was not reached.
    """
    try:
        path, request, snapshots, scheduler, pending_warnings, until_condition = (
            _validate(payload)
        )
    except _ValidationFailed as vf:
        return _empty_result(exit_status="invalid", errors=[vf.err])

    started = time.monotonic()
    deadline = started + request.timeout
    stall_window = request.stall_window_frames
    alarm = _deadline_alarm(deadline)
    errors: list[dict] = []
    seeded = False
    frame_count = 0
    exit_status = "ok"
    # Stays None until `until` has actually been evaluated once.
    until_met: bool | None = None

    # Pre-loop: split snapshots into per-frame captures vs. video accumulators.
    video_accumulators: list[_video_kind.VideoAccumulator] = []
    single_frame_snaps: list[dict] = []
    for snap in snapshots:
        if snap["kind"] == "video":
            try:
                video_accumulators.append(_video_kind.VideoAccumulator(snap))
            except Exception as e:
                return _empty_result(
                    exit_status="crashed",
                    errors=[
                        make_error(
                            ErrorPhase.ARTIFACT,
                            f"video setup failed: {e}",
                            path=snap.get("output"),
                            capture_traceback=True,
                        )
                    ],
                )
        else:
            single_frame_snaps.append(snap)
    snapshot_results: list[dict] = []

    by_frame = defaultdict(list)
    deferred_requests = []
    changes = None
    for snap in single_frame_snaps:
        if snap["kind"] == "changes":
            changes = ChangeHistory(snap)
        elif "last" in snap or snap.get("frame") == "end":
            deferred_requests.append(snap)
        else:
            by_frame[snap["frame"]].append(snap)
    deferred = DeferredSnapshots(deferred_requests)
    outputs = OutputFiles()
    log = output_log.OutputLog()
    stall_active = stall_window is not None and any(
        s["kind"] in ("state", "screen_grid") and s.get("frame") != "end"
        for s in single_frame_snaps
    )
    previous_signal = None
    unchanged_frames = 0
    warned_empty_signal = False

    import pyxel

    present = pyxel.flip
    prepared_frame = None
    finished = False
    recording = False
    callback_time = None

    def trace_frame() -> int | None:
        if recording or finished or state.quit_requested:
            return None
        return prepared_frame

    trace = LineTrace(request.trace, trace_frame) if request.trace else None

    def prepare_frame(f: int) -> None:
        nonlocal prepared_frame
        if prepared_frame != f:
            pyxel.frame_count = f
            scheduler.advance_to_frame(f)
            scheduler.apply_to_pyxel()
            prepared_frame = f

    def finish_frame(state: PreLoopState) -> bool:
        """Record one completed frame. Return whether another frame is needed."""
        nonlocal frame_count, exit_status, until_met, warned_empty_signal
        nonlocal previous_signal, unchanged_frames
        f = frame_count
        imported_module = sys.modules["__main__"]
        until_target = (
            state.app_instance if state.app_instance is not None else imported_module
        )
        # Video frame accumulation
        img = None
        active_videos = [
            v for v in video_accumulators if v.start_frame <= f < v.end_frame
        ]
        capture_change = changes is not None and changes.needs_image(
            pyxel.width, pyxel.height
        )
        if active_videos or capture_change:
            try:
                img = _si_kind.current_screen()
                for accum in active_videos:
                    accum.add_frame(f, img)
            except Exception as e:
                frame_count += 1
                errors.append(
                    make_error(
                        ErrorPhase.ARTIFACT,
                        f"screen capture failed: {e}",
                        frame=f,
                        capture_traceback=True,
                    )
                )
                exit_status = "crashed"
                return False

        # A later callback may change state or pixels before it exits.
        current = deferred.capture(f, state.app_instance, imported_module, img)
        sample = (
            changes.read(f, state.app_instance, imported_module) if changes else None
        )
        if current or sample:
            # A timeout must not advance only some queues or leave frame_count
            # behind them. All reads of game data happen with the alarm armed.
            alarm.disarm()
            deferred.commit(current)
            if changes and sample:
                changes.commit(sample, img if capture_change else None)
        frame_count += 1
        if current or sample:
            alarm.arm()

        # Single-frame snapshot dispatch
        stall_signal = []
        if stall_active:
            for item in current:
                if "last" in item.request and item.request["kind"] != "screen_image":
                    stall_signal.append(_signal(item.request, item.data))
        for snap in by_frame.get(f, ()):
            kind = snap["kind"]
            try:
                if kind == "screen_image":
                    snapshot_results.append(
                        outputs.write(Path(snap["output"]), _si_kind.capture, snap)
                    )
                elif kind == "screen_grid":
                    res = _sg_kind.capture(snap)
                    snapshot_results.append(res)
                    if stall_active:
                        stall_signal.append(_signal(snap, res))
                elif kind == "state":
                    res = _state_kind.capture(
                        snap,
                        app_instance=state.app_instance,
                        module=imported_module,
                    )
                    snapshot_results.append(res)
                    if stall_active:
                        stall_signal.append(_signal(snap, res))
            except (Exception, QuitRequested, SystemExit) as e:
                message = describe_interruption(e, "the observation")
                errors.append(
                    make_error(
                        ErrorPhase.ARTIFACT,
                        f"{kind} snapshot failed: {message}",
                        path=snap.get("output"),
                        frame=f,
                        capture_traceback=True,
                    )
                )
                exit_status = "crashed"
                return False

        # Until condition: evaluated after the frame completes, so
        # the stop frame's draw and snapshots are already done.
        if until_condition is not None:
            try:
                met = until_condition.evaluate(until_target, module=imported_module)
            except (UntilError, QuitRequested, SystemExit) as e:
                message = describe_interruption(e, "until evaluation")
                errors.append(
                    make_error(
                        ErrorPhase.UNTIL,
                        message,
                        frame=f,
                    )
                )
                exit_status = "crashed"
                return False
            if until_condition.pending_warning:
                log.note(f"warning: {until_condition.pending_warning}")
                until_condition.pending_warning = None
            until_met = met
            if met:
                return False

        if trace and trace.stop:
            return False

        if stall_active:
            if None in stall_signal:
                if not warned_empty_signal:
                    log.note(
                        f"warning: no usable stall signal at frame {f}. "
                        "Check state attrs and screen_grid bounds. Empty observations "
                        "break the sequence."
                    )
                    warned_empty_signal = True
                stall_signal = []
            # All observations must match on consecutive frames. A static HUD
            # alone cannot establish a stall while the game state advances.
            unchanged_frames = (
                unchanged_frames + 1
                if stall_signal and stall_signal == previous_signal
                else 1
            )
            previous_signal = stall_signal
            if stall_signal and unchanged_frames >= stall_window:
                exit_status = "stalled"
                return False

        if frame_count >= request.frames:
            return False
        if time.monotonic() >= deadline:
            exit_status = "timeout"
            errors.append(timeout_error(ErrorPhase.GAME_LOOP, frame=frame_count))
            return False
        return True

    def describe_interruption(exc: BaseException, observation: str) -> str:
        if isinstance(exc, SystemExit):
            state.request_exit(exc)
        if isinstance(exc, (QuitRequested, SystemExit)):
            return f"{state.stop_call} interrupted {observation}"
        return str(exc)

    def timeout_error(phase: ErrorPhase, *, frame: int | None) -> dict:
        frames, timeout = request.frames, request.timeout
        message = (
            f"run reached its {timeout}s timeout; returning observations from "
            f"{frame_count} completed frame(s)"
        )
        if state.realtime_fps and frames / state.realtime_fps >= timeout:
            message += (
                f". At {state.realtime_fps} FPS in real time, allow more than "
                f"{frames / state.realtime_fps:g}s for {frames} frames"
            )
        error = make_error(
            phase,
            message,
            path=str(path) if phase == ErrorPhase.SCRIPT_IMPORT else None,
            frame=frame,
        )
        error["traceback"] = _deadline_traceback()
        return error

    def finish_observation(
        state: PreLoopState, *, stored_only: bool = False, unwinding_script: bool = True
    ) -> None:
        nonlocal exit_status, finished
        if finished:
            return
        # An alarm arriving before disarm must leave the frozen results
        # available for the outer timeout handler to finalize.
        alarm.disarm()
        finished = True
        # History is already frozen. Only a regular "end" snapshot may
        # evaluate user code, and only before the script stack unwinds.
        for item in deferred.selected(include_end=exit_status != "crashed"):
            resolved, captured, error = item.request, item.data, item.error
            ordinary_state = (
                resolved["kind"] == "state"
                and "last" not in resolved
                and not stored_only
            )
            if error is not None and not ordinary_state:
                errors.append(error)
                exit_status = "crashed"
                break
            try:
                if ordinary_state:
                    try:
                        alarm.arm()
                        captured = _state_kind.capture(
                            resolved,
                            app_instance=state.app_instance,
                            module=sys.modules["__main__"],
                        )
                    except _DeadlineExceeded:
                        # A property getter can itself exhaust the budget.
                        exit_status = "timeout"
                        errors.append(
                            timeout_error(ErrorPhase.GAME_LOOP, frame=frame_count)
                        )
                        stored_only = True
                        if error is not None:
                            errors.append(error)
                            break
                    finally:
                        alarm.disarm()
                    snapshot_results.append(captured)
                elif resolved["kind"] == "screen_image":
                    if "last" in resolved:
                        resolved["output"] = _substitute_output_pattern(
                            resolved["output_pattern"], resolved["frame"]
                        )
                    snapshot_results.append(
                        outputs.write(
                            Path(resolved["output"]),
                            _si_kind.capture,
                            resolved,
                            image=captured,
                        )
                    )
                else:
                    snapshot_results.append(captured)
            except (Exception, QuitRequested, SystemExit) as exc:
                message = describe_interruption(exc, "the observation")
                errors.append(
                    make_error(
                        ErrorPhase.ARTIFACT,
                        f"{resolved['kind']} deferred snapshot failed: {message}",
                        path=resolved.get("output"),
                        frame=resolved["frame"],
                        capture_traceback=True,
                    )
                )
                exit_status = "crashed"
                break

        if unwinding_script and exit_status != "timeout":
            # Script-owned finally/with blocks may still run during unwinding.
            alarm.arm()

    def complete_presentation(state: PreLoopState, *, explicit_flip: bool) -> None:
        nonlocal exit_status, recording, callback_time
        callback_present = state.advance_headless_frame
        if recording:
            raise RuntimeError(
                "pyxel.flip() cannot present a frame while evaluating an observation"
            )
        if finished:
            raise ObservationFinished
        if explicit_flip and state.run_called and callback_present is None:
            exit_status = "invalid"
            errors.append(
                make_error(
                    ErrorPhase.GAME_LOOP,
                    "This Pyxel version cannot observe pyxel.flip() inside a run callback. "
                    "Use a Pyxel build with headless frame stepping to observe this script.",
                    frame=frame_count,
                )
            )
            finish_observation(state, stored_only=True)
            raise ObservationFinished
        recording = True
        try:
            if not finish_frame(state):
                finish_observation(state, stored_only=exit_status == "timeout")
                raise ObservationFinished
        finally:
            recording = False

        if not explicit_flip and callback_time is not None:
            # Native run() starts immediately and waits for the next scheduled
            # callback. Explicit flip() has its own, independent SDL deadline.
            interval = 1 / state.realtime_fps
            now = time.monotonic()
            periods = max(1, int((now - callback_time) / interval) + 1)
            callback_time += periods * interval
            if callback_time >= deadline:
                # No more callbacks can start. Let the clock enforce this
                # deadline once, without a second interrupt during shutdown.
                alarm.disarm()
                time.sleep(max(0, deadline - now))
                raise _DeadlineExceeded
            time.sleep(max(0, callback_time - now))
        try:
            if explicit_flip or callback_present is None:
                present()
            else:
                callback_present()
            prepare_frame(frame_count)
        except Exception as exc:
            exit_status = "crashed"
            errors.append(
                make_error(
                    ErrorPhase.GAME_LOOP,
                    str(exc),
                    frame=frame_count - 1,
                    capture_traceback=True,
                )
            )
            finish_observation(state, stored_only=True)
            raise ObservationFinished from exc

    def record_stop(exc: QuitRequested | SystemExit | _DeadlineExceeded) -> None:
        """Report why the script stopped before the observation was complete."""
        nonlocal exit_status
        started = bool(frame_count or state.run_called)
        if _interrupting_deadline(exc):
            alarm.disarm()
            exit_status = "timeout"
            errors.append(
                timeout_error(
                    ErrorPhase.GAME_LOOP if started else ErrorPhase.SCRIPT_IMPORT,
                    frame=frame_count if started else None,
                )
            )
            return
        if isinstance(exc, QuitRequested):
            log.note(state.stop_notice(frame_count))
            return

        failure = state.request_exit(exc)
        if finished:
            # The observation is complete. A launcher may turn the internal
            # stop signal into its own exit status.
            if failure:
                log.note(f"{failure} after the observation.")
            return
        if started and failure is None:
            log.note(state.stop_notice(frame_count))
            return
        message = failure or "script exited"
        if not started:
            message += " before calling pyxel.run, pyxel.show, or pyxel.flip"
        errors.append(
            make_error(
                ErrorPhase.GAME_LOOP if started else ErrorPhase.SCRIPT_IMPORT,
                message,
                path=None if started else str(path),
                frame=frame_count if started else None,
                capture_traceback=True,
            )
        )
        exit_status = "crashed"

    def observe_run(state: PreLoopState) -> None:
        nonlocal exit_status, callback_time
        if finished:
            raise ObservationFinished
        try:
            prepare_frame(frame_count)
            if state.realtime_fps is not None:
                callback_time = time.monotonic()
            while True:
                state.update_callback()
                if finished:
                    raise ObservationFinished
                if state.quit_requested:
                    raise QuitRequested
                state.draw_callback()
                if state.quit_requested:
                    raise QuitRequested
                complete_presentation(state, explicit_flip=False)
        except (QuitRequested, SystemExit, _DeadlineExceeded) as exc:
            # Interrupted mid-frame: only the last completed frame is reliable.
            record_stop(exc)
            finish_observation(state, stored_only=True)
            return
        except Exception as exc:
            errors.append(
                make_error(
                    ErrorPhase.GAME_LOOP,
                    describe_failure(exc),
                    frame=frame_count,
                    capture_traceback=True,
                )
            )
            exit_status = "crashed"
        finish_observation(state, stored_only=exit_status == "timeout")

    def observe_flip(state: PreLoopState) -> None:
        complete_presentation(state, explicit_flip=True)

    # Run the driver on the script's pyxel.run() stack. The patcher stops script
    # execution after observation, so post-run statements cannot alter the run.
    with (
        headless_pyxel(
            random_seed=request.random_seed,
            on_run=observe_run,
            on_flip=observe_flip,
            on_init=lambda: prepare_frame(0),
            realtime=request.realtime,
        ) as state,
        log.capture(),
    ):
        for warning in pending_warnings:
            log.note(f"warning: {warning}")
        if stall_window is not None and not stall_active:
            log.note(
                "warning: stall_window_frames is set but no "
                "`state` or `screen_grid` snapshot is scheduled; "
                "stall detection has no signal to compare and is disabled."
            )
        if request.random_seed is not None:
            import random as _random

            _random.seed(request.random_seed)
            seeded = True

        try:
            try:
                alarm.arm()
                load_script_module(path, watch=trace.watch if trace else None)
            finally:
                # The deadline can still arrive on entry to disarm(). Handle it
                # below like any other, not as a failure of the harness.
                alarm.disarm()
        except TraceError as exc:
            errors.append(make_validation_error(str(exc), path=str(path)))
            exit_status = "invalid"
        except ObservationFinished:
            pass
        except (QuitRequested, SystemExit, _DeadlineExceeded) as exc:
            # Import-time code, a manual flip loop or enclosing cleanup ended.
            record_stop(exc)
        except Exception as exc:
            if state.run_called or finished:
                phase = ErrorPhase.SCRIPT_EXIT
                message = f"script cleanup failed: {exc}"
            elif frame_count:
                phase = ErrorPhase.GAME_LOOP
                message = describe_failure(exc)
            elif isinstance(exc, FileNotFoundError) or _is_asset_load_error(
                _tb.format_exc()
            ):
                phase = ErrorPhase.ASSET_LOAD
                message = str(exc)
            else:
                phase = ErrorPhase.SCRIPT_IMPORT
                message = describe_failure(exc)
            errors.append(
                make_error(
                    phase,
                    message,
                    path=str(path),
                    frame=frame_count if phase == ErrorPhase.GAME_LOOP else None,
                    capture_traceback=True,
                )
            )
            exit_status = "crashed"

        if frame_count and not finished:
            # A finite flip loop returned, or a deadline interrupted the
            # callback driver itself. Only frozen observations are safe here.
            finish_observation(state, stored_only=True, unwinding_script=False)
        if not frame_count and not errors and not state.quit_requested:
            try:
                state.require_run_called()
            except RunNotCalledError as exc:
                errors.append(make_error(ErrorPhase.SCRIPT_IMPORT, str(exc)))
                exit_status = "crashed"

        if changes and changes.last is not None:
            summary = changes.result()
            snapshot_results.append(summary)
            for frame, image in changes.images.items():
                output = _substitute_output_pattern(changes.pattern, frame)
                snap = {"frame": frame, "output": output, "inline": changes.inline}
                try:
                    summary["images"].append(
                        outputs.write(Path(output), _si_kind.capture, snap, image=image)
                    )
                except Exception as exc:
                    errors.append(
                        make_error(
                            ErrorPhase.ARTIFACT,
                            f"change image failed: {exc}",
                            path=output,
                            frame=frame,
                            capture_traceback=True,
                        )
                    )
                    exit_status = "crashed"
                    break

        # Post-loop: encode all video accumulators (partial videos are useful for debugging)
        for accum in video_accumulators:
            if not accum.frames:
                accum.close()
                log.note(
                    "warning: video skipped because the run ended "
                    "before any frames in its capture range were recorded: "
                    f"{accum.requested_output}"
                )
                continue
            try:
                accum.match_fps(state.game_fps)
                snapshot_results.append(outputs.write(accum.output, accum.encode))
            except Exception as e:
                accum.close()
                errors.append(
                    make_error(
                        ErrorPhase.ARTIFACT,
                        f"video encode failed: {e}",
                        path=str(accum.requested_output),
                        frame=frame_count - 1 if frame_count else None,
                        capture_traceback=True,
                    )
                )
                exit_status = "crashed"

        pending = [
            e["frame"]
            for e in scheduler.events
            if (prepared_frame is None or e["frame"] > prepared_frame)
            and e["frame"] < request.frames
        ]
        if pending:
            log.note(
                f"run ended before {len(pending)} scheduled input event(s) "
                f"could be applied, starting at frame {pending[0]}."
            )

    elapsed = time.monotonic() - started
    return {
        "ok": _is_ok(exit_status, errors),
        "snapshots": snapshot_results,
        "trace": trace.results(frame_count) if trace else [],
        "exit_status": exit_status,
        "frame_count": frame_count,
        "elapsed_seconds": elapsed,
        "log": log.text(),
        "seeded": seeded,
        "until_met": until_met,
        "until_unresolved_frames": until_condition.unresolved_frames
        if until_condition
        else 0,
        "clock": state.clock,
        "errors": errors,
    }
