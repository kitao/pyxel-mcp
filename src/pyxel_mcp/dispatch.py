"""Subprocess boundary shared by all MCP tools."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import IO, Any, Literal

from pyxel_mcp.contracts import RunResult
from pyxel_mcp.observe._harnesses._common.error_capture import ErrorPhase, make_error
from pyxel_mcp.observe._harnesses._common.output_log import OutputLog

_POLL_SECONDS = 0.005
_SHUTDOWN_SECONDS = 1.0
_DRAIN_SECONDS = 0.2
_READ_BYTES = 64 * 1024


def _error(phase: ErrorPhase, message: str) -> dict[str, Any]:
    return {"ok": False, "errors": [make_error(phase, message)]}


def _run_error(
    phase: ErrorPhase,
    message: str,
    *,
    exit_status: Literal["crashed", "timeout", "invalid"] = "crashed",
    elapsed_seconds: float = 0.0,
    log: str = "",
) -> dict[str, Any]:
    return {
        "ok": False,
        "snapshots": [],
        "exit_status": exit_status,
        "frame_count": 0,
        "elapsed_seconds": elapsed_seconds,
        "log": log,
        "seeded": False,
        "until_met": None,
        "errors": [make_error(phase, message)],
    }


def _join_log(current: str, diagnostic: str) -> str:
    if not current:
        return diagnostic
    if not diagnostic:
        return current
    return f"{current.rstrip()}\n{diagnostic.lstrip()}"


_RUN_RESULT_FIELDS = {
    name for name, field in RunResult.model_fields.items() if field.is_required()
}


def _normalize_run_result(result: dict[str, Any]) -> dict[str, Any]:
    """Keep the public RunResult shape intact across unexpected subprocess failures."""
    if _RUN_RESULT_FIELDS <= result.keys():
        return result

    normalized = _run_error(
        ErrorPhase.SCRIPT_IMPORT,
        "subprocess returned an incomplete run result",
    )
    errors = result.get("errors")
    if isinstance(errors, list) and errors:
        normalized["errors"] = errors
    return normalized


class _OutputReader(threading.Thread):
    """Drain one output pipe, keeping the beginning and the end.

    Helper processes started by a game inherit the pipe and can outlive it, so
    reading until the pipe closes could wait forever.
    """

    def __init__(self, pipe: IO[bytes]):
        super().__init__(daemon=True)
        self._pipe = pipe
        self._log = OutputLog()
        self._finished = False
        self.start()

    def run(self) -> None:
        # Closing the pipe here also ends helpers that would keep writing.
        with self._pipe:
            while (data := self._pipe.read(_READ_BYTES)) and not self._finished:
                self._log.append(data)

    def finish(self, timeout: float = 0) -> str:
        self.join(timeout)
        self._finished = True
        return self._log.text().replace("\r\n", "\n").replace("\r", "\n")


def _exit_reason(returncode: int) -> str:
    """Name the signal behind a negative code, e.g. SIGSEGV for a native crash."""
    try:
        return f"{returncode} ({signal.Signals(-returncode).name})"
    except ValueError:
        return str(returncode)


def _execute(
    cmd: list[str],
    payload: str,
    env: dict[str, str],
    timeout: float,
    result_path: Path,
) -> subprocess.CompletedProcess[str]:
    """Run the harness, waiting for that process alone and only until it is done.

    Once the result exists, threads, exit handlers and finalizers left behind by
    the game get a moment to finish instead of the rest of the timeout.
    """
    stdin = result_path.with_name("stdin")
    stdin.write_text(payload, encoding="utf-8")
    with stdin.open("rb") as source:
        proc = subprocess.Popen(
            cmd,
            stdin=source,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            bufsize=0,
        )
    readers = []
    deadline = time.monotonic() + timeout
    finished = False
    try:
        readers = [_OutputReader(proc.stdout), _OutputReader(proc.stderr)]
        while proc.poll() is None:
            if not finished and result_path.exists():
                finished = True
                deadline = time.monotonic() + _SHUTDOWN_SECONDS
            elif time.monotonic() >= deadline:
                if finished:
                    break
                raise subprocess.TimeoutExpired(cmd, timeout)
            time.sleep(_POLL_SECONDS)
        returncode = proc.returncode or 0
    finally:
        proc.kill()  # No effect once the process has exited.
        proc.wait()
        output = [reader.finish(_DRAIN_SECONDS) for reader in readers]
    return subprocess.CompletedProcess(cmd, returncode, *output)


def dispatch(
    subcommand: str, payload: dict[str, Any], timeout: int = 60
) -> dict[str, Any]:
    cmd = [sys.executable, "-m", "pyxel_mcp.observe._harnesses.main", subcommand]
    try:
        # On Windows a helper process left behind by the game can keep files
        # open here. Failing to delete them must not replace a finished result.
        with tempfile.TemporaryDirectory(
            prefix="pyxel-mcp-dispatch-", ignore_cleanup_errors=True
        ) as temp_root:
            # User code and native libraries may write anything to stdout,
            # including JSON from atexit handlers after the tool has finished.
            # Keep the result on a separate channel rather than guessing which
            # line of the script's output belongs to the harness.
            result_path = Path(temp_root) / "result.json"
            cmd.extend(["--result-file", str(result_path)])
            env = os.environ.copy()
            env.update({"TMPDIR": temp_root, "TMP": temp_root, "TEMP": temp_root})
            proc = _execute(cmd, json.dumps(payload), env, timeout, result_path)
            result_text = (
                result_path.read_text(encoding="utf-8") if result_path.is_file() else ""
            )
    except subprocess.TimeoutExpired:
        message = f"subprocess timed out after {timeout}s"
        if subcommand == "run":
            return _run_error(
                ErrorPhase.GAME_LOOP,
                message,
                exit_status="timeout",
                elapsed_seconds=float(timeout),
            )
        return _error(ErrorPhase.GAME_LOOP, message)
    except OSError as exc:
        message = f"could not execute subprocess: {exc}"
        if subcommand == "run":
            return _run_error(ErrorPhase.SCRIPT_IMPORT, message)
        return _error(ErrorPhase.SCRIPT_IMPORT, message)

    if proc.returncode != 0:
        message = f"subprocess exited {_exit_reason(proc.returncode)}: {proc.stderr}"
        if subcommand == "run":
            return _run_error(ErrorPhase.SCRIPT_IMPORT, message, log=proc.stderr)
        return _error(ErrorPhase.SCRIPT_IMPORT, message)

    try:
        result = json.loads(result_text) if result_text.strip() else {}
    except json.JSONDecodeError as exc:
        message = f"subprocess returned invalid JSON: {exc}: {result_text[-500:]}"
        if subcommand == "run":
            return _run_error(ErrorPhase.SCRIPT_IMPORT, message, log=proc.stdout)
        return _error(ErrorPhase.SCRIPT_IMPORT, message)

    if not isinstance(result, dict):
        message = "subprocess JSON payload must be a JSON object"
        if subcommand == "run":
            return _run_error(ErrorPhase.SCRIPT_IMPORT, message, log=proc.stdout)
        return _error(ErrorPhase.SCRIPT_IMPORT, message)

    if not result:
        message = "subprocess returned no JSON payload"
        if subcommand == "run":
            return _run_error(ErrorPhase.SCRIPT_IMPORT, message, log=proc.stdout)
        return _error(ErrorPhase.SCRIPT_IMPORT, message)

    if subcommand == "run":
        result = _normalize_run_result(result)
    if "ok" not in result and "errors" in result:
        result["ok"] = not result["errors"]
    if subcommand == "run":
        result["log"] = _join_log(result.get("log", ""), proc.stderr)
        result["log"] = _join_log(result["log"], proc.stdout)
    return result
