# Run Snapshot Schema

Use `run.snapshots` for completed frames and `run.trace` for values that may change before drawing. A single call can include both.

`snapshots` is a `list[dict]` — each dict is one snapshot entry. The entry
must include `"kind"` plus kind-specific fields described below.

## Output paths — always absolute

Snapshot fields that name output files (`output` for `screen_image` /
`video`, `output_pattern` for multi-frame `screen_image` or `changes`) **must be
absolute paths**. Relative paths and unexpanded `~` paths are validation
errors. Use distinct destinations for each artifact, including expanded patterns and GIF fallbacks. Construct paths with `os.path.abspath(...)`,
`pathlib.Path(...).resolve()`, or an already-expanded absolute temp path.

---

## Choosing frames

For `screen_image`, `screen_grid` and `state`, choose exactly one selector.

| Selector | Captures |
|---|---|
| `"frame": 0` | The first completed frame |
| `"frame": "end"` | The final completed frame, with access to properties on normal completion |
| `"frames": [0, 7, 15]` | Known frame indices |
| `"frames": "0:60:5"` | Every fifth frame up to but excluding 60 |
| `"last": 3` | The final three completed frames, including the one that satisfied `until` |

Use `last` for events whose timing is unknown. For example, inspect the lead-up to the first point scored in a game with a `score` attribute.

```json
{
  "until": "score >= 1",
  "snapshots": [
    {"kind": "state", "last": 3, "attrs": ["score"]},
    {"kind": "screen_image", "last": 3, "inline": true}
  ]
}
```

Each `last` request retains 1–12 completed frames in memory. A short run returns only the frames that completed. A missed condition still gives the tail of the run. This also works on a handled timeout, quit, reset, stall or game-loop exception. An interrupted draw is excluded. A forced process termination loses all observations.

History captures stored values on every frame. Properties, custom indexing and other dynamic values are omitted with warnings. Request individual frames to evaluate them. Keep grid regions and state selections small. Only selected PNGs are written. You can use `output_pattern` to name them.

## Observing a line during play

Find an executable line in the main script, counting from 1. Pick a statement inside the branch of interest. For example, if line 93 adds points, this captures the score before and after the award.

```json
{
  "trace": [{"line": 93, "attrs": ["self.score", "kind"], "stop": true}],
  "snapshots": [{"kind": "state", "last": 2, "attrs": ["score"]}]
}
```

- Supply up to 8 distinct lines. Each records Python line events on the game thread after `pyxel.init()`. The script is compiled once. A line missing from the compiled script's line table produces a validation error before execution. A valid line may receive zero hits. Loops and multiline expressions can produce multiple events within one frame.
- `attrs` selects up to 12 paths of up to 160 characters each. Use names from the current function, including `self`, or script globals. Prefix a global with `__main__.` to bypass a local of the same name. A path may include stored fields and a non-negative index per name, as in `self.enemies[0].x`. Omit `attrs` to collect locations only.
- Values are plain Python numbers, booleans, strings or `None`. Strings are limited to 200 characters and integers to 512 bits. Non-finite floats become strings. Missing values, properties, custom indexing and unsupported types are listed in `unavailable`. Request only the fields needed for the observation.
- Each line has its own `last` limit of 1–12 events (default 12). Results in `trace` follow request order. Each entry contains `line`, total `hits` and retained `events`. Use the zero-based `order` to compare events across lines. An event includes the zero-based `frame`, function name, `values` before the line executes, and `completed`. A hit followed by a quit, timeout or exception before presentation has `completed: false` and no corresponding completed snapshot.
- `stop: true` stops after the frame containing the first hit. Later events on that frame are still observed. The optional `until` expression is evaluated on each completed frame and can independently end the run. Only that expression affects `until_met`.

Tracing is optional and can add overhead, especially on Python 3.11 and in tight loops. It observes the main script only. Imported files, background threads and property calls made to evaluate snapshots or conditions are outside its scope.

## Snapshot Kinds (5)

### 1. screen_image

Saves a PNG screenshot of the Pyxel screen at a given frame.

**Input — single-frame:**
```json
{
  "kind": "screen_image",
  "frame": <int>,
  "output": "<absolute path>.png",
  "scale": 1,
  "inline": false
}
```

**Input — multi-frame:**
```json
{
  "kind": "screen_image",
  "frames": <list[int] | range-string>,
  "output_pattern": "<absolute path>/{frame}_screen.png",
  "scale": 1,
  "inline": false
}
```

- `scale`: integer zoom factor; nearest-neighbor only (no smoothing). Default `1`.
- `inline`: when `true`, the captured PNG is also returned as image content in
  the `run` result, so the model sees the frame without a separate file read.
  With `frame`, `last`, or a list of up to 12 indices, you may omit the path.
  The server saves these PNGs under a fresh `pyxel-mcp-inline-*` temporary
  directory. Returned paths work with `diff_frames`. Range strings, including
  `"all"`, always require an explicit `output_pattern`. At most 12 PNGs are
  embedded per call. Extra images stay on disk with a text notice.
  Pair `inline` with `scale` 2 to 4 for legibility.
- `output` and `output_pattern` are mutually exclusive (validation error if both present).
- Both output forms must end with `.png`.
- `output_pattern` must contain `{frame}` — substituted as a 5-digit zero-padded integer
  (e.g. frame 3 → `00003`).
- When specifying a path, use `output` with `frame` and `output_pattern` with `frames` or `last`.

**Output per frame:**
```json
{
  "kind": "screen_image",
  "frame": <int>,
  "path": "<absolute-path>.png",
  "size": [<width>, <height>],
  "inline": false
}
```

- `inline` echoes the request flag, including for images above the embedding limit.

---

### 2. screen_grid

Returns the screen as a 2-D grid of palette indices, row-major.
Useful for verifying exact pixel-level state without image files.

**Input — single-frame:**
```json
{
  "kind": "screen_grid",
  "frame": <int>,
  "bbox": [x, y, w, h]
}
```

**Input — multi-frame:**
```json
{
  "kind": "screen_grid",
  "frames": <list[int] | range-string>,
  "bbox": [x, y, w, h]
}
```

- `bbox`: `[x, y, w, h]` — pixel rectangle to capture. `null` or omitted → full screen.

**Output per frame:**
```json
{
  "kind": "screen_grid",
  "frame": <int>,
  "region": {"x": <int>, "y": <int>, "w": <int>, "h": <int>},
  "grid": [[<palette-index>, ...], ...]
}
```

- `grid`: list of rows, each row a list of palette indices 0–255. Extended
  palettes can use indices above the default 0–15 range.
- Input field `bbox` (list `[x, y, w, h]`) is preserved for ergonomic call
  sites; output emits `region` (dict `{x, y, w, h}`), matching the shape used
  by `read_image`, `read_tilemap`, and `diff_frames` so consumers can
  read region geometry uniformly across tools.
- `region` in output reflects the actual region captured (full screen dimensions if input `bbox` was null).

---

### 3. state

Reads attribute values from the running `App` instance. Useful for verifying
game logic (scores, positions, flags) without image comparison.

**Input — single-frame:**
```json
{
  "kind": "state",
  "frame": <int>,
  "attrs": ["player.x", "score", "hazards[0].y"]
}
```

**Input — multi-frame:**
```json
{
  "kind": "state",
  "frames": <list[int] | range-string>,
  "attrs": ["player.x", "score"]
}
```

**Output per frame:**
```json
{
  "kind": "state",
  "frame": <int>,
  "values": {"player.x": 64, "score": 100},
  "warnings": []
}
```

**Attr path syntax:**
- Dotted: `"player.x"` resolves to `app.player.x`
- Indexed: `"hazards[0].y"` resolves to `app.hazards[0].y`
- Combinations: `"enemies[2].pos.x"` resolves to `app.enemies[2].pos.x`
- Do not include `self.`: paths resolve against the App instance, so write
  `player.x`, not `self.player.x`.
- No calls or expressions such as `len(hazards)`: expose the value as an
  attribute first (`self.n_hazards = len(self.hazards)` in `update`).
  Both mistakes are reported in the snapshot's `warnings` with a hint.
- `attrs: null` (or omit key): returns the App's top-level scalar primitives only
  (int, float, str, bool, None). Lists, dicts, and custom objects are skipped.
- `attrs: []` (explicit empty list): returns `values: {}` (reads nothing).
- Aggregate functions such as `len(...)` are NOT supported.

**Value serialization rules:**
- Primitive types (int, finite float, str, bool, None): passed through as-is.
- Non-finite floats are represented by the strings `"nan"`, `"inf"`, and `"-inf"`
  so the result remains valid JSON.
- Lists of primitives and string-keyed dicts of primitives: serialized as JSON.
  Dicts with non-string keys use `repr()` to avoid losing entries when keys
  such as `1` and `"1"` would become the same JSON key.
- Custom objects: `repr()` result, truncated to 200 characters with `<truncated>` appended.
- NumPy boolean, integer, float, and Unicode arrays: converted to nested Python
  lists, with non-finite floats represented as above. Other array dtypes
  (including complex and object) use the same truncated `repr()` fallback.

---

### 4. video

Encodes a frame range to GIF or MP4. A video does not
accept `frames` or `last`. Use `start_frame`/`end_frame` instead.

**Input:**
```json
{
  "kind": "video",
  "start_frame": 0,
  "end_frame": 60,
  "fps": 30,
  "output": "<absolute path>.gif",
  "scale": 1
}
```

- `start_frame`: first frame to include (inclusive). Must be >= 0.
- `end_frame`: last frame (exclusive). Must be <= `frames` (the `run` `frames` parameter).
- `start_frame` must be strictly less than `end_frame`.
- `fps` sets playback speed. Pass `"game"` for the FPS from `pyxel.init`, or a positive integer. The default is 30. A different playback speed produces a warning and leaves simulation timing unchanged.
- `output`: file path; extension determines format — `.gif` or `.mp4`.
- `scale`: integer zoom factor; nearest-neighbor only. Default `1`.
- `frames` range syntax NOT accepted for video — use `start_frame`/`end_frame` only.

**Output:**
```json
{
  "kind": "video",
  "path": "<absolute-path>",
  "format": "gif",
  "frames_encoded": 60,
  "duration_seconds": 2.0,
  "warnings": []
}
```

**Encoding details:**
- `.gif`: frame durations are rounded to GIF's 10 ms units using cumulative
  timestamps, preserving the requested total duration within 5 ms. Playback
  above 100 fps is limited to 100 fps with a warning. `duration_seconds`
  reports the encoded duration.
- `.mp4`: ffmpeg invoked via subprocess. Odd screen dimensions are padded on
  the right or bottom with black pixels to support the video format, with a warning.
- **ffmpeg fallback**: if ffmpeg is unavailable, the harness rewrites `path` to `.gif`,
  sets `format: "gif"`, and appends a warning to `warnings`.

---

### 5. changes

Find several transitions without choosing frame numbers or stopping play. For example, watch a score increase and return to zero on retry. Put one entry like this in `snapshots`.

```json
{"kind":"changes","on":["score"],"attrs":["lives"],"inline":true}
```

- Choose 1–12 stored scalar paths for `on` and up to 12 optional context paths for `attrs`. Context alone never triggers an event. Use the same roots as `state`, including `__main__.score` for a script global. Each path allows up to 160 characters, dots and non-negative indices such as `items[0].x`. Properties and custom indexing are skipped. Plain numbers, booleans, strings up to 200 characters and `None` are supported. Integers must fit in 512 bits.
- The first completed frame sets the baseline. Each later completed frame with at least one changed watched value counts once. A type change counts too. Comparisons require two adjacent readings for the same path. Check `unavailable_frames` for counts per path and `warnings` for reasons. Other paths are still compared.
- `first` and `last` contain a frame number and its available `values`. The result gives the total `count`, the first 12 `events` and the number `omitted`. Each event adds `before` with the previous values of the paths that changed. A field that changes and changes back within one frame needs a line trace.
- By default only values are returned. Set `inline: true` or supply an absolute `output_pattern` ending in `.png` with literal `{frame}` for screenshots. The result's `images` list contains ordinary screen image entries before, at and after each of the first four changes. Overlapping frames appear once. Images use native resolution up to 1,048,576 pixels per frame and share the call's limit of 12 inline PNGs.
- No extra frames run for an image. A change on the last frame has no following image. No completed frames means no summary. Use at most one `changes` request per run. It takes no frame selectors and contributes no stall signal.

---

## Multi-Frame Syntax

Use `frames` (instead of `frame`) to capture multiple frames in a single snapshot entry.
Applies to: `screen_image`, `screen_grid`, `state`.
Video uses `start_frame` and `end_frame`. Change detection samples all completed frames.

### Range-string grammar

```
range  := "all" | num ":" num [ ":" num ]
num    := non-negative integer (no sign, no whitespace)
```

| Form | Meaning |
|------|---------|
| `"all"` | Equivalent to `"0:frames"` (all game frames) |
| `"start:end"` | Half-open interval `range(start, end)` |
| `"start:end:step"` | Explicit step, equivalent to `range(start, end, step)` |

**Valid examples:**
- `"0:10"` → frames 0–9
- `"5:20:3"` → frames 5, 8, 11, 14, 17
- `"all"` → every frame the game ran

**Not supported (validation error):**
- `":10"` (open-ended start)
- `"100:"` (open-ended end)
- `":"` (fully open)

**Constraints:**
- `start >= 0`
- `end <= frames` (the `run` `frames` parameter)
- `start < end`
- `step >= 1`

### frames as a list

`frames` may also be a plain list of integers:
```json
{ "kind": "state", "frames": [0, 5, 10, 29], "attrs": ["score"] }
```

List normalization: the harness sorts ascending and deduplicates. A warning is
appended if either operation changed the list.

## Frame-Bounds Validation

Every resolved frame index must satisfy:

```
0 <= frame < frames
```

where `frames` is the `run` tool's `frames` parameter (total frame count).

These bounds apply to snapshots with frame selectors.
- Single-frame: the `frame` value is checked directly.
- Multi-frame: every element of the resolved list is checked.
- Video: `start_frame >= 0`, `end_frame <= frames`, `start_frame < end_frame`.

Out-of-bounds frames are validation errors returned in `errors` — the run
aborts before executing.

---

## Result Ordering

Per-frame snapshot results appear in chronological frame order. Requests for the
same frame retain their input order. Deferred `last` and `"end"` snapshots follow per-frame results, sorted by
frame and then request order. The optional `changes` summary follows. Video results come last in request order.
Overlapping requests return separate entries.

**Example:** if `snapshots` is:
```json
[
  { "kind": "state", "frames": "0:3", "attrs": ["score"] },
  { "kind": "screen_image", "frame": 5, "output": "/tmp/end.png" }
]
```
The result list contains state@0, state@1, state@2, then screen_image@5.

## The `"end"` frame token

`state`, `screen_image`, and `screen_grid` accept `"frame": "end"`.
The snapshot represents the last completed frame, whether the run stopped at
the `frames` cap, an `until` match, a trace stop, stall detection, the `timeout`, or
`pyxel.quit()` / `pyxel.reset()`.
Pixels and directly stored state values are retained after each completed
update/draw pair, keeping only the most recent frame. This excludes changes
from a later frame interrupted by a quit, reset, or timeout.

At the frame cap, an `until` match, a trace stop, or a detected stall, state attributes
are evaluated once at the end, so requesting a
property or `cached_property` does not evaluate it during earlier frames.
After a quit, reset, or timeout, only the retained values are
returned: attributes requiring a property getter,
custom indexing, or custom representation are omitted with a warning. They
cannot be recovered from the preceding frame without running user code early.
If no frame completed, no `"end"` snapshot is returned. Game-loop crashes skip
`"end"` snapshots. The result reports the concrete frame number, not `"end"`.

`"end"` is valid only in the single `frame` field — not inside `frames` lists
or ranges, and not for `video`.

Combine with `run(until=...)` to capture the moment a condition first holds:

```json
{
  "until": "score >= 1",
  "snapshots": [
    {"kind": "state", "frame": "end", "attrs": ["score"]},
    {"kind": "screen_image", "frame": "end", "output": "/tmp/goal.png"}
  ]
}
```

State paths and `until` expressions use the bound update object, or the script module for a free function. Use `__main__.player.x` to access script globals explicitly in either form. The `until` expression runs after each completed frame. Undefined names count as "not yet satisfied" (warned once in `log`). `until_unresolved_frames` counts how many evaluations encountered a missing name or attribute, even if the value became available later.
The run result reports `until_met` and the reached `frame_count`:

| `until_met` | Meaning |
|---|---|
| `true` | The condition held and the run stopped at that frame. |
| `false` | The condition was evaluated at least once and never held before the run ended (cap, crash, stall, or timeout). |
| `null` | It was never evaluated: no `until`, an invalid payload, or a crash or timeout before the first frame completed. |

## Scheduled input

Each entry in `inputs` has a zero-based `frame`. Check `log` for events beyond the budget and for scheduled inputs still pending when a run ends early. An input can be applied even if the frame is interrupted before drawing finishes. Use key, mouse button or gamepad button constants for `buttons` and gamepad axis constants for `axes`. A supplied `buttons` list or `axes` map replaces the previous set. An empty list or map releases it. Newly pressed keys appear in `pyxel.input_keys` in the order given in `buttons`. Repeated entries count once and held keys do not fire again. Mouse positions persist. The following event delivers text, scroll deltas (horizontal, vertical), and a file list for frame 2 only.

```json
{"frame": 2, "input_text": "こんにちは", "mouse_wheel": [0, -1], "dropped_files": ["level.tmx"]}
```

`stall_window_frames` counts consecutive frames with identical selected state and grid observations. Schedule those snapshots on each frame of interest, or use `last` to compare every frame while returning just the last few. An `"end"` snapshot supplies no stall signal. A gap, an empty state or grid, or a missing selected attribute breaks the sequence.

## Script lifecycle

Static screens shown with `pyxel.show()` use the same frame budget. In a manual loop, each `pyxel.flip()` completes a frame, including the first drawing before the first flip. Inputs are available before drawing. A finite loop can end before the budget. If it quits or returns between flips, end snapshots use the last presented frame.

A `pyxel.flip()` inside an update or draw callback counts as a separate presentation. Before the call returns, the next frame's input is available.

Read `pyxel_info.headless_frame_stepping` for engine support and `pyxel_info.default_clock` for the server default. A run reports the actual `clock` (`step` or `realtime`), or `null` if unavailable. With `step`, audio advances with frames. Set `realtime: true` if the script relies on wall-clock timers or waits for a sound to finish before presenting another frame. A video snapshot's `fps` controls playback of the encoded file.

`run` drives callbacks synchronously inside the script's first `pyxel.run()`
call. Enclosing `with` blocks and function-local resources stay active during
observation. When observation finishes, script execution stops at that call;
statements following it and later sequential `pyxel.run()` calls are not
executed. Enclosing `finally` and context-manager cleanup then run. A recursive
`pyxel.run()` call is an explicit error.

Stopping uses internal `BaseException` signals. Scripts or context-manager
cleanup that suppress these signals are unsupported and may execute post-run code.

`pyxel.quit()` is an orderly stop with `exit_status: "ok"`, `ok: true`, and a
notice in `log`. `pyxel.reset()` stops the run the same way; the restart is not
replayed, so schedule a new `run` to observe the game from the beginning. `frame_count` counts completed callback frames and explicit presentations. A quit
before the first completed frame returns zero frames and no snapshots, and
`until_met` stays `null` if the condition was never evaluated. Snapshots and
video from completed frames are retained.

`sys.exit()` with no status or `0` stops the run like `pyxel.quit()`. Another
status or a message gives `exit_status: "crashed"` with the exit reason in
`errors`, keeping the frames completed before it. Exiting before
`pyxel.run()`, `show()` or `flip()` is a `script_import` error. A script that
exits while a timeout unwinds it is still reported as `timeout`.

`timeout` limits script execution. If it expires between frames, or while
`update`, `draw`, import-time code, or a manual loop is still running, the run
stops with `exit_status: "timeout"` and `ok: false`. Completed frames, their
snapshots, `"end"` snapshots, and partial videos are kept. The error's
`traceback` shows where script code was interrupted, which locates an infinite
loop. Code blocked in a native call may not be interruptible, notably a long
`time.sleep()` on Windows. If the parent must terminate an unresponsive
subprocess, the timeout result has no observations or script traceback.

`log` holds what the script prints to stdout and stderr, along with notices
starting with `[pyxel-mcp]`. Long output keeps the first and last 32 KB and
states how many bytes were omitted between them. Output written directly by
native code or child processes comes last, with the same limit for stderr and
stdout.

Threads and exit handlers still running after the observation get about one
second to finish. Processes started by the script do not delay the result, and
their inherited output pipes close once it returns.

Pyxel's own screen recording buffer is disabled during observation, so a
script's `pyxel.screencast()` writes nothing; use a `video` snapshot instead.

An exception during enclosing cleanup changes the result to `ok: false`,
`exit_status: "crashed"`, and an error with `phase: "script_exit"`. Observations
completed before that cleanup error remain available, including already
captured `"end"` snapshots.

The four asset readers load a `.pyxres` file directly or inspect a script at its first run, show, or flip. With callbacks the reader stops before update/draw.
Quitting before that checkpoint is a `script_import` error for these readers,
because no pre-loop observation was possible.
