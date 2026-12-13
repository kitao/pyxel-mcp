"""Retain completed frames until the stop frame is known."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any

from PIL import Image

from .error_capture import ErrorPhase, make_error
from .snapshot_kinds import screen_grid, screen_image, state


@dataclass
class Capture:
    request: dict
    data: Any
    error: dict | None = None


class DeferredSnapshots:
    """One bounded queue per selector. Images at the same frame share RGB data."""

    def __init__(self, requests: list[dict]):
        self._buffers = [(s, deque(maxlen=s.get("last", 1))) for s in requests]

    def capture(
        self, frame: int, app: object | None, module: object, image: Image.Image | None
    ) -> list[Capture]:
        current = []
        for request, _ in self._buffers:
            snap = {**request, "frame": frame}
            kind = snap["kind"]
            try:
                if kind == "screen_image":
                    if image is None:
                        image = screen_image.current_screen()
                    data = image
                elif kind == "screen_grid":
                    data = screen_grid.capture(snap)
                else:
                    data = state.capture(
                        snap, app_instance=app, module=module, stored_only=True
                    )
                current.append(Capture(snap, data))
            except Exception as exc:
                # Discard an earlier error if this frame falls out of the window.
                error = make_error(
                    ErrorPhase.ARTIFACT,
                    f"{kind} deferred snapshot failed: {exc}",
                    path=snap.get("output"),
                    frame=frame,
                    capture_traceback=True,
                )
                current.append(Capture(snap, None, error))
        return current

    def commit(self, current: list[Capture]) -> None:
        for (_, buffer), item in zip(self._buffers, current, strict=True):
            buffer.append(item)

    def selected(self, *, include_end: bool) -> list[Capture]:
        # A stable sort preserves caller order when selectors overlap.
        return sorted(
            (
                item
                for snap, buffer in self._buffers
                if include_end or "last" in snap
                for item in buffer
            ),
            key=lambda item: item.request["frame"],
        )
