"""screen_image snapshot — PNG capture."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image

from ..pixels import rgb_image


def current_screen() -> Image.Image:
    """Return the current pyxel.screen as an RGB PIL image.

    Reads the palette indices straight from `pyxel.screen.data_ptr()` and maps
    them through `pyxel.colors`, so video capture never touches the disk.
    """
    import numpy as np
    import pyxel

    w, h = pyxel.width, pyxel.height
    arr = np.frombuffer(
        pyxel.screen.data_ptr(),
        dtype=np.uint8,
        count=w * h,
    ).reshape((h, w))

    return rgb_image(arr)


def capture(
    snapshot: dict[str, Any], *, image: Image.Image | None = None
) -> dict[str, Any]:
    """Save pyxel.screen as a PNG with an integer scale.

    A saved image preserves a completed frame if a later draw is interrupted.
    """
    import pyxel

    out_path = Path(snapshot["output"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    scale = int(snapshot.get("scale", 1))

    if image is None and snapshot.get("inline"):
        image = current_screen()
    if image is None:
        pyxel.screen.save(str(out_path), scale)
        size = [pyxel.width * scale, pyxel.height * scale]
    else:
        size = [image.width * scale, image.height * scale]
        if scale != 1:
            image = image.resize(tuple(size), resample=Image.Resampling.NEAREST)
        image.save(out_path, format="PNG")

    return {
        "frame": snapshot["frame"],
        "kind": "screen_image",
        "path": str(out_path.resolve()),
        "size": size,
        # The server embeds flagged PNGs as image content after the run.
        "inline": bool(snapshot.get("inline", False)),
    }
