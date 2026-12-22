# Pyxel MCP

Use the installed Pyxel runtime to inspect its API, run a trusted game, and examine its assets. Call `pyxel_info` for the default clock, runtime version and paths to runnable examples.

## Tools

- `lookup_api` returns declarations from the installed Pyxel and Cube stubs. Try `Image.blt`, `cube.Node`, or a partial name such as `raycast`.
- `validate` checks Python syntax and reports Pyxel code patterns without executing the script.
- `run` observes callbacks, static screens, and manual flip loops. Set `frames` as a budget. A `screen_image` with `frame: "end"` and `inline: true` returns the last completed frame as a PNG. Use a `screen_grid` with a small `bbox` for exact pixel indices. Choose one of `frame`, `frames` or `last` for each state, image or grid. Inline PNGs need no path with a single frame, a list of up to 12 indices, or `last`.
- `read_palette`, `read_image`, `read_tilemap`, and `read_audio` accept either a trusted script or a .pyxres file in the `script` field. For scripts, assets are inspected at the first run, show, or flip. For .pyxres files, Pyxel loads the resource and its matching .pyxpal. Image regions use pixels and tilemap regions use tiles.
- `diff_frames` compares two saved PNGs and reports the changed pixel count and bounds.

## Contract

Each run starts a fresh process. Pass a local file path in `script` and absolute paths for output files. Game scripts execute with the server's permissions. Results carry `ok` and `errors`. Check `issues` for validation findings, and `exit_status` and `log` for a run.

Frames start at 0. Scheduled button sets, axis maps and mouse positions persist until replaced. Text input, wheel deltas and dropped files apply for one frame. Use `random_seed` (0–4294967295) to seed Python’s `random`, Pyxel random numbers and Perlin noise. Scripts can override these seeds. Independent generators and wall time can still vary. Use `until` to stop at an event. Pair `{"kind":"state","last":3,"attrs":["score"]}` with `{"kind":"screen_image","last":3,"inline":true}` for the lead-up and the matching frame. History reads stored values only. Check `until_met` and `until_unresolved_frames` to distinguish a match, a miss and missing names. State paths and conditions start from the bound update object's attributes or the script's globals. Use `__main__.player.x` to reach script globals explicitly, including from class-based games. Cube attributes can be read by component, for example `scene.camera.transform.pos.x`.

To follow a score through several awards and a retry, use `{"kind":"changes","on":["score"],"inline":true}`. Check `events`, `unavailable_frames`, `omitted` and `images`. Omit `inline` for values alone. The first frame sets the baseline.

For values that change before drawing, pass `trace` to `run`, for example `[{"line":42,"attrs":["self.score","enemy.x"],"stop":true}]`. Select an executable line in the main script, counting from 1. Trace paths start with local or global names as written in the code. Each event records selected scalars before that line runs. With `stop`, the game finishes the matching frame. Check `hits`, `events` and each event's `completed` flag.

The game's FPS is preserved. For a video at that speed, set `fps: "game"` (the playback default is 30). With a `realtime` clock, allow at least the duration of the game plus startup time in `timeout`. Use `realtime: true` for scripts waiting for audio between frames.

A script's `pyxel.quit()`, `sys.exit()` or `pyxel.reset()` ends the run and preserves completed frames; a reset is not replayed. With manual loops each `flip()` completes a frame. On timeout, inspect the completed frames, `"end"` snapshots and traceback when available. A forced subprocess termination returns no observations. Cleanup errors are reported with the observations already taken. Use `inline: true` for PNG previews or rendered WAV audio. The result also gives a local path.

## Resources

- `pyxel://run-snapshots-schema` documents traces, frame selectors, inputs, snapshot formats, limits, and script lifecycle.
- `pyxel://validation-patterns` explains validation categories.
- `pyxel://palette/default` lists installed palette constants and RGB values.
- `pyxel://examples/{name}` and `pyxel://examples/cube/{name}` serve bundled example source. Append the name from `pyxel_info` to `pyxel://examples/`. Pass the returned file path to `run` to include the example's local assets.
