"""Opt-in, bounded observations of the main script before a line runs."""

from __future__ import annotations

import sys
import threading
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from inspect import CO_OPTIMIZED
from types import CodeType, FrameType

from pyxel_mcp.contracts import TracePoint
from pyxel_mcp.observe._harnesses._common.snapshot_kinds.state import trace_scalar


class TraceError(ValueError):
    """The requested lines cannot be observed."""


def _code_objects(code: CodeType) -> Iterator[CodeType]:
    yield code
    for item in code.co_consts:
        if type(item) is CodeType:
            yield from _code_objects(item)


def _read(frame: FrameType, attrs: list[str]) -> tuple[dict, dict]:
    values, unavailable = {}, {}
    if not attrs:
        return values, unavailable
    local = frame.f_locals
    code = frame.f_code
    # Function locals can be an interpreter proxy. Class bodies, on the
    # other hand, may use an arbitrary mapping supplied by __prepare__.
    custom_locals = type(local) is not dict and not code.co_flags & CO_OPTIMIZED
    for path in attrs:
        root, _, tail = path.removeprefix("__main__.").partition(".")
        name = root.partition("[")[0]
        if path.startswith("__main__."):
            scope = frame.f_globals
        elif custom_locals:
            unavailable[path] = "requires dynamic access"
            continue
        elif (
            name in local
            or name in code.co_varnames
            or name in code.co_cellvars
            or name in code.co_freevars
        ):
            # A not-yet-bound local must never expose a same-named global.
            scope = local
        else:
            scope = frame.f_globals
        if name not in scope:
            unavailable[path] = "not found"
            continue
        value, reason = trace_scalar(scope[name], root, tail)
        if reason is None:
            values[path] = value
        else:
            unavailable[path] = reason
    return values, unavailable


class LineTrace:
    def __init__(self, points: list[TracePoint], frame: Callable[[], int | None]):
        self.points = {p.line: p for p in points}
        self.frame = frame
        self.hits = {p.line: 0 for p in points}
        self.events = {p.line: deque(maxlen=p.last) for p in points}
        self.order = 0
        self.stop = False

    def results(self, completed: int) -> list[dict]:
        return [
            {
                "line": line,
                "hits": self.hits[line],
                "events": [
                    {**event, "completed": event["frame"] < completed}
                    for event in self.events[line]
                ],
            }
            for line in self.points
        ]

    def _hit(self, frame: FrameType, point: TracePoint) -> None:
        index = self.frame()
        if index is None:
            return
        values, unavailable = _read(frame, point.attrs)
        self.events[point.line].append(
            {
                "order": self.order,
                "frame": index,
                "function": frame.f_code.co_qualname,
                "values": values,
                "unavailable": unavailable,
            }
        )
        self.order += 1
        self.hits[point.line] += 1
        self.stop |= point.stop

    @contextmanager
    def watch(self, script: CodeType) -> Iterator[None]:
        # Compile only once. A line inside a nested function can belong to
        # several code objects, none of which need to be called to validate it.
        selected = []
        missing = set(self.points)
        for code in _code_objects(script):
            lines = {line for _, _, line in code.co_lines() if line in self.points}
            if lines:
                selected.append(code)
                missing.difference_update(lines)
        if missing:
            numbers = ", ".join(map(str, sorted(missing)))
            raise TraceError(
                f"trace needs executable lines in the main script. Check line(s) {numbers}"
            )

        observe = self._monitor if hasattr(sys, "monitoring") else self._trace
        with observe(selected):
            yield

    @contextmanager
    def _monitor(self, selected: list[CodeType]) -> Iterator[None]:
        # Python 3.12+. Instrument only matching code, and retire callbacks
        # for unrelated lines as soon as the interpreter encounters them.
        monitor = sys.monitoring
        owner = threading.get_ident()

        def on_line(code, line):
            point = self.points.get(line)
            if point is None:
                return monitor.DISABLE
            if threading.get_ident() == owner:
                self._hit(sys._getframe(1), point)

        tool = next(
            (i for i in (3, 4, 0, 1, 2, 5) if monitor.get_tool(i) is None), None
        )
        if tool is None:
            raise TraceError("no free Python monitoring tool for trace")
        monitor.use_tool_id(tool, "pyxel-mcp")
        try:
            monitor.register_callback(tool, monitor.events.LINE, on_line)
            for code in selected:
                monitor.set_local_events(tool, code, monitor.events.LINE)
            yield
        finally:
            for code in selected:
                monitor.set_local_events(tool, code, 0)
            monitor.register_callback(tool, monitor.events.LINE, None)
            monitor.free_tool_id(tool)

    @contextmanager
    def _trace(self, selected: list[CodeType]) -> Iterator[None]:
        # Python 3.11. Limit line callbacks to the same compiled script.
        if sys.gettrace() is not None:
            raise TraceError("another Python tracer is already active")
        active = {id(code) for code in selected}

        def on_call(frame, event, arg):
            return on_line if id(frame.f_code) in active else None

        def on_line(frame, event, arg):
            if event == "line" and (point := self.points.get(frame.f_lineno)):
                self._hit(frame, point)
            return on_line

        sys.settrace(on_call)
        try:
            yield
        finally:
            sys.settrace(None)
