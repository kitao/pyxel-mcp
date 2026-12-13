"""Validation rules of the public input contracts."""

import pytest
from pydantic import ValidationError

from pyxel_mcp.contracts import ScreenImageSnapshotRequest


def test_screen_image_can_omit_paths_for_bounded_inline_requests():
    with pytest.raises(ValidationError, match="inline=true"):
        ScreenImageSnapshotRequest(kind="screen_image", frame=0)
    with pytest.raises(ValidationError, match="output_pattern"):
        ScreenImageSnapshotRequest(kind="screen_image", frames="all", inline=True)
    with pytest.raises(ValidationError, match="output_pattern"):
        ScreenImageSnapshotRequest(
            kind="screen_image", frames=list(range(13)), inline=True
        )
    for selector in ({"last": 12}, {"frames": list(range(12))}):
        assert (
            ScreenImageSnapshotRequest(
                kind="screen_image", inline=True, **selector
            ).output_pattern
            is None
        )

    inline = ScreenImageSnapshotRequest(kind="screen_image", frame="end", inline=True)
    assert inline.output is None


def test_screen_image_rejects_mismatched_path_fields():
    with pytest.raises(ValidationError, match="only one"):
        ScreenImageSnapshotRequest(
            kind="screen_image", frame=0, output="/a.png", output_pattern="/{frame}.png"
        )
    with pytest.raises(ValidationError, match="not `output_pattern`"):
        ScreenImageSnapshotRequest(
            kind="screen_image", frame=0, output_pattern="/{frame}.png"
        )
    with pytest.raises(ValidationError, match="not `output`"):
        ScreenImageSnapshotRequest(kind="screen_image", frames=[0, 1], output="/a.png")
    with pytest.raises(ValidationError, match=".png"):
        ScreenImageSnapshotRequest(kind="screen_image", frame=0, output="/a.jpg")


def test_screen_image_still_accepts_explicit_paths_with_inline():
    request = ScreenImageSnapshotRequest(
        kind="screen_image", frame=3, output="/tmp/x.png", inline=True, scale=2
    )
    assert request.model_dump(exclude_none=True) == {
        "kind": "screen_image",
        "frame": 3,
        "output": "/tmp/x.png",
        "scale": 2,
        "inline": True,
    }


@pytest.mark.parametrize("bad", [0, True, 13, -1, "2"])
def test_last_is_a_bounded_count(bad):
    with pytest.raises(ValidationError):
        ScreenImageSnapshotRequest(kind="screen_image", last=bad, inline=True)


@pytest.mark.parametrize("extra", [{"frame": 1}, {"frames": [1]}, {"output": "/x.png"}])
def test_last_is_a_multi_frame_selector(extra):
    with pytest.raises(ValidationError):
        ScreenImageSnapshotRequest(kind="screen_image", last=2, inline=True, **extra)


@pytest.mark.parametrize(
    "point",
    [
        {"line": 0},
        {"line": True},
        {"line": 1, "last": 13},
        {"line": 1, "stop": 1},
        {"line": 1, "attrs": ["x"] * 13},
        {"line": 1, "attrs": ["y()"]},
        {"line": 1, "attrs": ["items[-1]"]},
        {"line": 1, "attrs": ["x + 1"]},
        {"line": 1, "attrs": ["self..x"]},
    ],
)
def test_trace_requires_positive_lines_and_bounded_stored_paths(point):
    from pyxel_mcp.contracts import TracePoint

    with pytest.raises(ValidationError):
        TracePoint.model_validate(point)
