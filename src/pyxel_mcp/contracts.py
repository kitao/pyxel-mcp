"""Typed public contracts for pyxel-mcp tools."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

NonEmptyStr = Annotated[str, Field(min_length=1)]
NonNegativeInt = Annotated[int, Field(strict=True, ge=0)]
PositiveInt = Annotated[int, Field(strict=True, gt=0)]
RandomSeed = Annotated[
    int,
    Field(
        strict=True,
        ge=0,
        le=2**32 - 1,
        description="Seed Python random, Pyxel random and Perlin noise before the script runs.",
    ),
]
AxisValue = Annotated[float, Field(ge=-1, le=1)]
MAX_INLINE_IMAGES = 12
FrameClock = Literal["step", "realtime"]


class _InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _ResultModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InputEvent(_InputModel):
    frame: NonNegativeInt
    buttons: list[NonEmptyStr] | None = None
    axes: dict[str, AxisValue] | None = None
    mouse_pos: tuple[int, int] | None = None
    mouse_wheel: tuple[int, int] | None = Field(
        default=None, description="Horizontal and vertical wheel deltas for this frame."
    )
    input_text: str | None = Field(
        default=None, description="Text entered on this frame."
    )
    dropped_files: list[str] | None = Field(
        default=None, description="File names delivered on this frame."
    )


SnapshotFrame = NonNegativeInt | Literal["end"]
SnapshotFrames = list[NonNegativeInt] | NonEmptyStr


class _TimedSnapshot(_InputModel):
    frame: SnapshotFrame | None = Field(
        default=None,
        description="Zero-based frame, or 'end' for the last completed frame.",
    )
    frames: SnapshotFrames | None = Field(
        default=None,
        description="Frame indices, 'all', or a half-open range such as '0:60:5'.",
    )
    last: int | None = Field(
        default=None,
        strict=True,
        ge=1,
        le=MAX_INLINE_IMAGES,
        description=(
            "Keep the last N completed frames, including the frame matching until. "
            "State history reads stored data only. Choose one of frame, frames, last."
        ),
    )

    @model_validator(mode="after")
    def _one_frame_selector(self):
        if sum(s is not None for s in (self.frame, self.frames, self.last)) != 1:
            raise ValueError("set exactly one of `frame`, `frames`, or `last`")
        return self


class StateSnapshotRequest(_TimedSnapshot):
    kind: Literal["state"]
    attrs: list[NonEmptyStr] | None = Field(
        default=None,
        description="Paths on the update object, or __main__.player.x for a script global. Omit for top-level scalars.",
    )


class ScreenGridSnapshotRequest(_TimedSnapshot):
    kind: Literal["screen_grid"]
    bbox: tuple[NonNegativeInt, NonNegativeInt, PositiveInt, PositiveInt] | None = None


class ScreenImageSnapshotRequest(_TimedSnapshot):
    kind: Literal["screen_image"]
    output: NonEmptyStr | None = None
    output_pattern: NonEmptyStr | None = None
    scale: PositiveInt = 1
    inline: bool = Field(
        default=False,
        strict=True,
        description=(
            "Return PNG content. Omit paths for a single frame, last N, or a list "
            "of up to 12 indices. Range strings require output_pattern."
        ),
    )

    @model_validator(mode="after")
    def _matching_output(self):
        if self.output is not None and self.output_pattern is not None:
            raise ValueError("set only one of `output` or `output_pattern`")
        if self.frame is not None and self.output_pattern is not None:
            raise ValueError(
                "single-frame screen_image uses `output`, not `output_pattern`"
            )
        if self.frame is None and self.output is not None:
            raise ValueError(
                "multi-frame screen_image uses `output_pattern`, not `output`"
            )
        selected = self.output or self.output_pattern
        if selected is None and not self.inline:
            raise ValueError(
                "screen_image requires `output`, `output_pattern` for several "
                "frames, or inline=true"
            )
        if (
            selected is None
            and self.frames is not None
            and (isinstance(self.frames, str) or len(self.frames) > MAX_INLINE_IMAGES)
        ):
            raise ValueError(
                f"range strings and lists longer than {MAX_INLINE_IMAGES} need `output_pattern`"
            )
        if selected and not selected.endswith(".png"):
            raise ValueError("screen_image output must end with `.png`")
        return self


class VideoSnapshotRequest(_InputModel):
    kind: Literal["video"]
    start_frame: NonNegativeInt
    end_frame: PositiveInt
    fps: PositiveInt | Literal["game"] = Field(
        default=30, description="Playback FPS. Use 'game' to match pyxel.init."
    )
    output: NonEmptyStr
    scale: PositiveInt = 1

    @model_validator(mode="after")
    def _ordered_frames(self):
        if self.start_frame >= self.end_frame:
            raise ValueError("`start_frame` must be less than `end_frame`")
        return self


def _check_stored_paths(paths: list[str]) -> None:
    for path in paths:
        for part in path.split("."):
            name, bracket, index = part.partition("[")
            if not name.isidentifier() or (
                bracket and not (index.endswith("]") and index[:-1].isdecimal())
            ):
                raise ValueError(
                    "use names, dots and non-negative indices, e.g. items[0].x"
                )


StoredPath = Annotated[str, Field(min_length=1, max_length=160)]


class ChangesSnapshotRequest(_InputModel):
    kind: Literal["changes"]
    on: list[StoredPath] = Field(
        min_length=1,
        max_length=12,
        description="Stored scalar paths to compare on consecutive completed frames, e.g. score or __main__.scene.",
    )
    attrs: list[StoredPath] = Field(
        default_factory=list,
        max_length=12,
        description="Extra stored scalars to record without triggering a change.",
    )
    inline: bool = Field(
        default=False,
        strict=True,
        description="Include the frames before, at and after the first four changes.",
    )
    output_pattern: NonEmptyStr | None = Field(
        default=None,
        description="Optional absolute PNG path with {frame} to save change images.",
    )

    @model_validator(mode="after")
    def _check_request(self):
        _check_stored_paths(self.on + self.attrs)
        if self.output_pattern is not None and not self.output_pattern.endswith(".png"):
            raise ValueError("changes output_pattern must end with .png")
        return self


SnapshotRequest = Annotated[
    StateSnapshotRequest
    | ScreenGridSnapshotRequest
    | ScreenImageSnapshotRequest
    | ChangesSnapshotRequest
    | VideoSnapshotRequest,
    Field(discriminator="kind"),
]


class TracePoint(_InputModel):
    line: PositiveInt = Field(
        description="One-based executable line in the main script."
    )
    attrs: list[StoredPath] = Field(
        default_factory=list,
        max_length=12,
        description=(
            "Stored scalars before the line runs. Use local names such as self.score "
            "or enemy.x, or script globals such as player.y. Omit to count and locate hits."
        ),
    )
    last: int = Field(
        default=12,
        strict=True,
        ge=1,
        le=12,
        description="Keep the last N hits on this line, including repeats within a frame.",
    )
    stop: bool = Field(
        default=False,
        strict=True,
        description="Stop after completing the first frame that reaches this line.",
    )

    @model_validator(mode="after")
    def _check_paths(self):
        _check_stored_paths(self.attrs)
        return self


TracePoints = Annotated[
    list[TracePoint],
    Field(
        max_length=8,
        description="Observe selected lines during play without editing the script.",
    ),
]


class RunRequest(_InputModel):
    """Subprocess payload using the public scalar, input, and snapshot contracts."""

    script: NonEmptyStr
    frames: PositiveInt
    inputs: list[InputEvent] = Field(default_factory=list)
    snapshots: list[SnapshotRequest] = Field(default_factory=list)
    random_seed: RandomSeed | None = None
    timeout: PositiveInt = 10
    realtime: bool = False
    stall_window_frames: PositiveInt | None = None
    until: NonEmptyStr | None = None
    trace: TracePoints = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_observations(self):
        if sum(s.kind == "changes" for s in self.snapshots) > 1:
            raise ValueError("combine watched paths in one changes snapshot")
        if len({point.line for point in self.trace}) != len(self.trace):
            raise ValueError("combine trace attrs for the same line into one entry")
        return self


class AudioTarget(_InputModel):
    sound: int | None = Field(default=None, ge=0)
    music: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _one_target(self):
        if (self.sound is None) == (self.music is None):
            raise ValueError("set exactly one of `sound` or `music`")
        return self


class ToolErrorRecord(_ResultModel):
    phase: str
    message: str
    path: str | None = None
    frame: int | None = None
    traceback: str | None = None


class Region(_ResultModel):
    x: int
    y: int
    w: int
    h: int


class ObservationResult(_ResultModel):
    ok: bool
    errors: list[ToolErrorRecord]


class StateSnapshotResult(_ResultModel):
    kind: Literal["state"]
    frame: int
    values: dict[str, JsonValue]
    warnings: list[str]


class ScreenGridSnapshotResult(_ResultModel):
    kind: Literal["screen_grid"]
    frame: int
    region: Region
    grid: list[list[int]]
    warnings: list[str]


class ScreenImageSnapshotResult(_ResultModel):
    kind: Literal["screen_image"]
    frame: int
    path: str
    size: tuple[int, int]
    inline: bool = False


class VideoSnapshotResult(_ResultModel):
    kind: Literal["video"]
    path: str
    format: Literal["gif", "mp4"]
    frames_encoded: int
    duration_seconds: float
    warnings: list[str]


Scalar = bool | int | float | str | None


class ChangeSample(_ResultModel):
    frame: int
    values: dict[str, Scalar]


class ChangeEvent(ChangeSample):
    before: dict[str, Scalar] = Field(
        description="Previous values of just the paths that changed."
    )


class ChangesSnapshotResult(_ResultModel):
    kind: Literal["changes"]
    on: list[str]
    first: ChangeSample
    last: ChangeSample
    count: int
    events: list[ChangeEvent]
    omitted: int
    unavailable_frames: dict[str, int]
    images: list[ScreenImageSnapshotResult]
    warnings: list[str]


SnapshotResult = Annotated[
    StateSnapshotResult
    | ScreenGridSnapshotResult
    | ScreenImageSnapshotResult
    | ChangesSnapshotResult
    | VideoSnapshotResult,
    Field(discriminator="kind"),
]


class TraceEvent(_ResultModel):
    order: int = Field(description="Zero-based hit order across all traced lines.")
    frame: int
    completed: bool = Field(description="Whether this frame reached presentation.")
    function: str
    values: dict[str, Scalar]
    unavailable: dict[str, str]


class TraceResult(_ResultModel):
    line: int
    hits: int = Field(description="Total hits, including any earlier events discarded.")
    events: list[TraceEvent]


class RunResult(ObservationResult):
    snapshots: list[SnapshotResult]
    trace: list[TraceResult] = Field(default_factory=list)
    exit_status: Literal["ok", "crashed", "timeout", "stalled", "invalid"] = Field(
        description=(
            "ok includes reaching the frame budget, matching until, or an explicit "
            "pyxel.quit(), pyxel.reset() or sys.exit(). A timeout handled in the harness "
            "keeps the frames completed before the limit. Cleanup failures and a non-zero "
            "sys.exit() are reported as crashed."
        )
    )
    frame_count: int = Field(
        description="Number of completed frames, counting callback draws and explicit pyxel.flip() presentations."
    )
    elapsed_seconds: float
    log: str = Field(
        description=(
            "Output printed by the script and [pyxel-mcp] notices, then output written "
            "directly by native code or child processes. Each part keeps its first and "
            "last 32 KB."
        )
    )
    seeded: bool
    clock: FrameClock | None = Field(
        default=None,
        description="Actual headless frame clock, or null before initialization.",
    )
    until_unresolved_frames: int = Field(
        default=0,
        description="Frames where until referenced a missing name or attribute.",
    )
    until_met: bool | None = Field(
        default=None,
        description=(
            "True once `until` held, False when it was evaluated without ever "
            "holding, None when it was never evaluated."
        ),
    )


class ValidationIssue(_ResultModel):
    severity: Literal["error", "warning", "info"]
    line: int
    col: int | None
    category: str
    message: str


class ValidateResult(ObservationResult):
    issues: list[ValidationIssue] = Field(default_factory=list)


class ExampleInfo(_ResultModel):
    name: str
    path: str
    description: str | None = None


class PyxelInfoResult(ObservationResult):
    pyxel_mcp_version: str | None = None
    pyxel_version: str | None = None
    python_version: str | None = None
    headless_frame_stepping: bool | None = None
    default_clock: FrameClock | None = None
    stubs_path: str | None = None
    cube_stubs_path: str | None = None
    examples: list[ExampleInfo] = Field(default_factory=list)
    resources: dict[str, str] = Field(default_factory=dict)


class ApiResult(ObservationResult):
    name: str | None = None
    declarations: list[str] = Field(default_factory=list)
    members: list[str] = Field(default_factory=list)
    matches: list[str] = Field(default_factory=list)
    match_count: int = 0


class PaletteResult(ObservationResult):
    colors: dict[int, str] = Field(default_factory=dict)
    extended_palette: bool | None = None
    palette_size: int | None = None
    used_indices: list[int] = Field(default_factory=list)


class ImageResult(ObservationResult):
    image_index: int | None = None
    bank_size: tuple[int, int] | None = None
    region: Region | None = None
    pixels: list[list[int]] | None = None
    color_count: dict[int, int] = Field(default_factory=dict)
    rendered: str | None = None


class TilemapResult(ObservationResult):
    tilemap_index: int | None = None
    sampled_region: Region | None = None
    size: tuple[int, int] | None = None
    imgsrc: int | None = None
    tiles: list[list[list[int]]] | None = None
    usage: dict[str, int] = Field(default_factory=dict)
    region: Region | None = None
    zero_tile_used: bool | None = None
    zero_tile_nonempty: bool | None = None
    rendered: str | None = None


class AudioNote(_ResultModel):
    frame: int
    note: str
    tone: str
    volume: int
    effect: str


class AudioResult(ObservationResult):
    path: str | None = None
    duration_seconds: float | None = None
    sample_rate: int | None = None
    channels: int | None = None
    peak_amplitude: float | None = None
    notes: list[AudioNote] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DiffFramesResult(ObservationResult):
    identical: bool | None = None
    size_match: bool | None = None
    size_a: tuple[int, int] | None = None
    size_b: tuple[int, int] | None = None
    changed_pixels: int | None = None
    total_pixels: int | None = None
    ratio: float | None = None
    region: Region | None = None
    warnings: list[str] = Field(default_factory=list)
