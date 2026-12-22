# pyxel-mcp

**Let AI agents play, watch, and measure [Pyxel](https://kitao.dev/pyxel/) games.** pyxel-mcp is an MCP server that runs a Pyxel script headlessly, feeds it scheduled input, stops when a condition holds, and hands back the facts: screenshots, pixel grids, game state, assets, audio, and frame diffs.

[![PyPI](https://img.shields.io/pypi/v/pyxel-mcp)](https://pypi.org/project/pyxel-mcp/)
[![Python](https://img.shields.io/pypi/pyversions/pyxel-mcp)](https://pypi.org/project/pyxel-mcp/)
[![Tests](https://img.shields.io/github/actions/workflow/status/kitao/pyxel-mcp/test.yml?branch=main&label=tests)](https://github.com/kitao/pyxel-mcp/actions/workflows/test.yml)
[![License](https://img.shields.io/pypi/l/pyxel-mcp)](https://github.com/kitao/pyxel-mcp/blob/main/LICENSE)
[![MCP Registry](https://img.shields.io/badge/MCP_Registry-io.github.kitao%2Fpyxel--mcp-blue)](https://registry.modelcontextprotocol.io)

<p align="center">
  <img src="https://raw.githubusercontent.com/kitao/pyxel-mcp/main/docs/platformer.gif" width="256" alt="Pyxel's bundled platformer example driven headlessly with right held and three scheduled jumps">
  <img src="https://raw.githubusercontent.com/kitao/pyxel-mcp/main/docs/platformer-frame.png" width="384" alt="Frame 80 of the same run at scale 3, returned inline as image content">
</p>
<p align="center"><sub>Both images come from one <code>run</code> call against Pyxel's bundled <code>10_platformer.py</code>: 150 frames, right held from frame 0, jumps scheduled at frames 25, 70, and 110, a <code>video</code> snapshot, and an inline <code>screen_image</code> snapshot.</sub></p>

## Try it

After installing, ask your MCP client to run a bundled game:

> Use pyxel_info to find 10_platformer. Hold KEY_RIGHT for 30 frames and show me the first and last frames.

The agent can request both screenshots with one snapshot,
`{"kind": "screen_image", "frames": [0, 29], "inline": true}`.
To see what happened just before the player went back to the start, try
[the example below](#example).

## Install

> Version 1.8.2 is not on PyPI yet. Until it is released, use `pyxel-mcp` in place of `pyxel-mcp>=1.8.2` in the commands below.

Register the stdio server with your client:

```bash
claude mcp add --scope user pyxel -- uvx --from "pyxel-mcp>=1.8.2" pyxel-mcp
```

```bash
codex mcp add pyxel -- uvx --from "pyxel-mcp>=1.8.2" pyxel-mcp
```

```bash
gemini mcp add pyxel uvx --from "pyxel-mcp>=1.8.2" pyxel-mcp
```

For Cursor (`~/.cursor/mcp.json`), a project-scoped Claude Code `.mcp.json`, or any other client that reads the common JSON format, add:

```json
{
  "mcpServers": {
    "pyxel": {
      "command": "uvx",
      "args": ["--from", "pyxel-mcp>=1.8.2", "pyxel-mcp"]
    }
  }
}
```

VS Code uses `.vscode/mcp.json` with a top-level `servers` key and `"type": "stdio"`; Codex CLI can also be configured in `~/.codex/config.toml` as `[mcp_servers.pyxel]`. Run `uvx --from "pyxel-mcp>=1.8.2" pyxel-mcp install` to print every variant.

Claude Code users can instead install the [pyxel-skill](https://github.com/kitao/pyxel-skill) plugin, which registers this server together with the skill that teaches agents how to use it:

```bash
claude plugin marketplace add kitao/pyxel-skill && claude plugin install pyxel@pyxel-skill
```

Restart the client after changing its configuration. The server writes this diagnostic to stderr:

```text
[pyxel-mcp] starting - 9 tools
```

Python 3.11+ is required, and Pyxel >= 3.0.8 is installed as a dependency. Script tools execute local Python in subprocesses to isolate Pyxel state, but they do not sandbox untrusted code. See [SECURITY.md](https://github.com/kitao/pyxel-mcp/blob/main/SECURITY.md).

## Tools

Pass a local file path as `script`. The four asset readers also accept a `.pyxres` file directly, including its sibling palette if present. This lets an agent inspect editor assets before a game exists.

| Tool | Returns |
|---|---|
| `lookup_api` | Installed Pyxel and Cube declarations, overloads, class members and available documentation. Use a name such as `Image.set` or `cube.Vec3.lerp`, `cube` for Cube's classes, or part of a name. Exact names also list same-named APIs, such as `Image.blt` for `blt`. |
| `validate` | Syntax errors and recognizable Pyxel code patterns, without executing. |
| `run` | Scheduled input, logs, line traces, state changes and snapshots of state, screens, pixel grids or video from `run()`, `show()` or a manual `flip()` loop. |
| `pyxel_info` | Installed versions, default clock, frame stepping support, Pyxel and Cube type stub paths, bundled examples and resource URIs. |
| `read_palette` | Palette colors and image-bank indices in use. |
| `read_image` | Image-bank pixels and an optional PNG render. |
| `read_tilemap` | Tile coordinates, source bank, usage counts, bounds, and an optional PNG. Set `bbox: [x, y, w, h]` in tiles for a specific selection. Up to 4,096 selected cells are returned as a grid. |
| `read_audio` | A sound or music WAV at its full length (up to 60 seconds; endless loops render 10), with duration, peak amplitude, and tracker fields. Set `inline: true` to receive WAV audio in the reply (up to 4 MiB). |
| `diff_frames` | Pixel differences between two PNG files. |

Every tool declares input and output schemas. A result includes `ok` and `errors`, with unsuccessful observations flagged as MCP tool errors. Syntax issues appear under `issues`. Inspect `log` for game output, shortened to its first and last 32 KB when longer, and `warnings` for capture details.

Game scripts run in their own directory with their enclosing resources available. With `pyxel.run()` the MCP drives update and draw. With `pyxel.show()` it observes the displayed image. In manual loops each call to `pyxel.flip()` completes a frame. The frame budget, stop condition, and snapshots apply to all three forms. An explicit `pyxel.quit()` or `pyxel.reset()` ends the run and retains the last completed frame. `sys.exit()` does the same, and a non-zero status or a message is reported as an error. When the harness handles a timeout, it returns completed frames and their snapshots, with a traceback showing where an interrupted Python callback stopped.

By default, `run` skips real-time waits and preserves the game's FPS for Cube physics. Audio advances with each presented frame, including a `pyxel.flip()` inside an update or draw callback. Use `realtime: true` when a script waits for audio to finish between frames or relies on elapsed wall time. To use real time for every request, set `PYXEL_HEADLESS_STEP=0` in the MCP server environment.

Check `pyxel_info.default_clock` before a long run and `run.clock` for the clock used. With `realtime`, allow more than 20 seconds for 600 frames at 30 FPS.

Use `inline: true` to see a screen or asset PNG or hear a WAV in a compatible client. For screenshots, omit paths with `frame`, `last`, or a list of up to 12 frame indices. The reply includes temporary paths for follow-up tools and embeds up to 12 PNGs in total. Range strings require an explicit `output_pattern`.

### Pyxel Cube

Pyxel 3 adds software-rendered 3D through `pyxel.cube`. Use the same `run` tool,
scheduled inputs, and screen snapshots to observe Cube programs. `pyxel_info`
includes Cube examples such as `cube/c01_hello_cube`; pass an example's `path`
to `run` so its bundled assets resolve correctly. Read its source through
`pyxel://examples/cube/c01_hello_cube`.

`stubs_path` and `cube_stubs_path` point to the API type stubs installed with
Pyxel. The [Pyxel API reference](https://kitao.dev/pyxel/api-reference/) and
[Cube API reference](https://kitao.dev/pyxel/api-reference/cube/) provide full
descriptions. State snapshots can inspect explicit numeric paths such as
`scene.camera.transform.pos.x`; whole Cube objects are returned as text
representations. The asset readers continue to inspect image banks, tilemaps,
and audio; they do not export a Cube scene or mesh.

When updating older projects, Pyxel 3 no longer accepts the old MML syntax or
pre-2.0 resource files. See the
[current MML commands](https://kitao.dev/pyxel/mml-studio/mml-commands).

## Example

In `10_platformer`, a collision sends the player back to the start before the game draws the next screen. Use the path from `pyxel_info`. Hold right, jump on frame 25, and keep the three frames ending when the player returns to x = 0.

```json
{
  "script": "/absolute/path/10_platformer.py",
  "frames": 120,
  "random_seed": 7,
  "inputs": [
    {"frame": 0, "buttons": ["KEY_RIGHT"]},
    {"frame": 25, "buttons": ["KEY_RIGHT", "KEY_SPACE"]},
    {"frame": 26, "buttons": ["KEY_RIGHT"]}
  ],
  "until": "__main__.player.x == 0",
  "snapshots": [
    {"kind": "state", "last": 3, "attrs": ["__main__.player.x", "__main__.player.y"]},
    {"kind": "screen_image", "last": 3, "scale": 3, "inline": true}
  ]
}
```

With the example in Pyxel 3.0.8, this returns frames 54, 55, and 56. The player's x coordinate goes from 106 to 108 to 0. Try jumping on frame 45 instead, releasing space on frame 46, and compare `until_met`. If the condition never matches, `last` still returns the final frames.

Use `last` (1–12) for a short history of completed frames. It reads stored state without evaluating properties. Use `frame: "end"` to read a property once on normal completion. State paths start on the bound update object. Use `__main__.` for script globals. Check `until_unresolved_frames` and `log` if an expected condition never fired.

Use the same `random_seed` (0–4294967295) to compare replays. It seeds Python’s `random`, Pyxel random numbers and `pyxel.noise`. A game can set its own seeds. Wall time and independent generators can still affect the outcome.

Button and axis sets persist until replaced. Mouse wheel deltas, input text, and dropped files apply on the scheduled frame only. Use distinct absolute output paths for artifacts you name.

### Did the score change and reset?

For a game with a `score` field, play a round and retry in one run. Include this entry in `snapshots`.

```json
{"kind":"changes","on":["score"],"inline":true}
```

Compare `before` and `values` in each event. The summary counts all observed transitions between consecutive completed frames, lists the first 12 and includes pictures around the first four. Check `unavailable_frames` for gaps. Omit `inline` to collect values alone. For a full clip, set `fps` to `"game"` on a video snapshot to match the game's speed.

### What happened before the reset?

The screen shows where the player reappeared. To see where the collision happened, replace the `until` field above with the `trace` field below. In Pyxel 3.0.8, line 242 of `10_platformer.py` calls `game_over()` inside the enemy loop. Check the line in your installed example if you use a different version.

```json
{
  "trace": [
    {"line": 242, "attrs": ["player.x", "player.y", "enemy.x", "enemy.y"], "stop": true}
  ]
}
```

The first event in `trace[0].events` gives the positions just before the call. The final state snapshot gives the position after the reset.

| Frame | Observation | Player | Enemy |
|---|---|---|---|
| 55 | Completed frame | (108, 112) | |
| 56 | Before `game_over()` | (110, 112) | (114, 112) |
| 56 | Completed frame | (0, 0) | |

Trace paths follow the code at that line. Here `enemy` is a local variable and `player` is a global. In a method, use `self.score` to inspect the score. Omit `stop` to continue playing and count repeated hits. The script stays unchanged.

## Resources

- `pyxel://run-snapshots-schema` — line traces, snapshots, frame selectors, inputs and stopping rules.
- `pyxel://validation-patterns` — categories reported by `validate`.
- `pyxel://palette/default` — default palette table.
- `pyxel://examples/{name}` — source for a top-level example bundled with the installed Pyxel package.
- `pyxel://examples/cube/{name}` — source for a bundled Pyxel Cube example.

Discover examples with `pyxel_info`. Append its returned `name` to
`pyxel://examples/` to read the source, or pass its `path` to `run`.

## Update

Restart the client and check `pyxel_info`. Pyxel 3.0.8 or later supports fast headless runs. The default clock is `step` unless you requested real time.

If an older registration still launches a previously installed `uv` tool, use the [server command above](#install) in that registration. Refreshing the download cache alone leaves installed tools unchanged.

## Troubleshooting

- If tools do not appear, look for the `starting - 9 tools` diagnostic and restart the client.
- If `run` fails, inspect `errors`, `exit_status`, and `log`.
- If `run` times out, inspect the traceback when available. Increase `timeout` for longer observations. A callback blocked in native code, such as a long `time.sleep()` on Windows, can require terminating the subprocess, which discards its observations.
- If a script needs another package, add it to the server command, for example `uvx --with <package> --from "pyxel-mcp>=1.8.2" pyxel-mcp`, and restart the client. Scripts run in the server's Python environment, not in the game's own virtual environment.
- If a script cannot find an asset, check the path relative to the script file, not to the client's working directory.
- If a validation category is unfamiliar, read `pyxel://validation-patterns`.

## Related

- [Pyxel](https://kitao.dev/pyxel/) — the retro game engine this server observes.
- [pyxel-skill](https://github.com/kitao/pyxel-skill) — the Agent Skill that turns these tools into a build-and-verify workflow.
- [CHANGELOG.md](https://github.com/kitao/pyxel-mcp/blob/main/CHANGELOG.md) — what changed in each release.

## MCP Registry

`mcp-name: io.github.kitao/pyxel-mcp`

## License

MIT — see [LICENSE](https://github.com/kitao/pyxel-mcp/blob/main/LICENSE).
