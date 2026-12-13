"""Detect changes between consecutive completed frames, with bounded context."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from PIL import Image

from pyxel_mcp.contracts import MAX_INLINE_IMAGES

from .snapshot_kinds import state

_MAX_EVENTS = 12
_MAX_WINDOWS = MAX_INLINE_IMAGES // 3
_MAX_PIXELS = 1024 * 1024


@dataclass
class Sample:
    frame: int
    values: dict
    missing: dict[str, str]

    def result(self) -> dict:
        return {
            "frame": self.frame,
            "values": {k: state._serialize_value(v) for k, v in self.values.items()},
        }


def _different(a, b) -> bool:
    # Compare plain scalars only. Keep False, 0 and 0.0 distinct. Repeated NaNs
    # are stable, but a change from a float NaN to the string "nan" still counts.
    if type(a) is not type(b):
        return True
    if type(a) is float and math.isnan(a):
        return not math.isnan(b)
    return a != b


class ChangeHistory:
    def __init__(self, request: dict):
        self.on = list(dict.fromkeys(request["on"]))
        self.paths = list(dict.fromkeys(self.on + request["attrs"]))
        self.pattern = request.get("output_pattern")
        self.inline = request["inline"]
        self.first: Sample | None = None
        self.last: Sample | None = None
        self.count = 0
        self.events: list[dict] = []
        self.unavailable: Counter[str] = Counter()
        self.reasons: dict[str, str] = {}
        self.previous: Image.Image | None = None
        self.images: dict[int, Image.Image] = {}
        self.follow = False
        self.oversize = False

    def needs_image(self, width: int, height: int) -> bool:
        if not self.pattern or self.oversize:
            return False
        if width * height > _MAX_PIXELS:
            self.oversize = True
            return False
        return self.count < _MAX_WINDOWS or self.follow

    def read(self, frame: int, app: object | None, module: object) -> Sample:
        values, missing = {}, {}
        for path in self.paths:
            target = module if app is None or path.startswith("__main__.") else app
            value, reason = state.stored_scalar(target, path.removeprefix("__main__."))
            if reason is None:
                values[path] = value
            else:
                missing[path] = reason
        return Sample(frame, values, missing)

    def commit(self, current: Sample, image: Image.Image | None) -> None:
        """Only frozen values are consulted in this part of the frame commit."""
        self.unavailable.update(current.missing.keys())
        self.reasons.update(current.missing)
        if self.first is None:
            self.first = current
        before = {}
        if self.last is not None:
            before = {
                k: self.last.values[k]
                for k in self.on
                if k in self.last.values
                and k in current.values
                and _different(self.last.values[k], current.values[k])
            }
        if self.follow and image is not None:
            self.images[current.frame] = image
        self.follow = False
        if before:
            self.count += 1
            if self.count <= _MAX_EVENTS:
                self.events.append(
                    {
                        **current.result(),
                        "before": {
                            k: state._serialize_value(v) for k, v in before.items()
                        },
                    }
                )
            if (
                self.count <= _MAX_WINDOWS
                and image is not None
                and self.previous is not None
            ):
                self.images[current.frame - 1] = self.previous
                self.images[current.frame] = image
                self.follow = True
        self.previous = image if self.count < _MAX_WINDOWS else None
        self.last = current

    def result(self) -> dict:
        assert self.first is not None and self.last is not None
        warnings = [
            f"{k}: {reason} (last unavailable reading)"
            for k, reason in self.reasons.items()
        ]
        if self.oversize:
            warnings.append(
                f"Change images skipped above {_MAX_PIXELS} pixels per frame."
            )
        elif self.pattern:
            if self.count > _MAX_WINDOWS:
                warnings.append(f"Only the first {_MAX_WINDOWS} changes select images.")
            if self.follow:
                warnings.append("No completed frame after the final captured change.")
        return {
            "kind": "changes",
            "on": self.on,
            "first": self.first.result(),
            "last": self.last.result(),
            "count": self.count,
            "events": self.events,
            "omitted": self.count - len(self.events),
            "unavailable_frames": dict(self.unavailable),
            "images": [],
            "warnings": warnings,
        }
