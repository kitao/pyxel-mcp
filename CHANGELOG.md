# Change Log

## 1.8.2

- Require Pyxel 3.0.8 or later so headless runs skip real-time waits by default while keeping the game's FPS, Cube physics and audio in sync.
- Start on Windows with a non-UTF-8 code page, such as Japanese.
- Treat `sys.exit()` like `pyxel.quit()`, with a failure status as an error.
- Return results when a game leaves threads or child processes running.
- Shorten long output in `run.log` to its first and last 32 KB.
- Support `sys.stdout.reconfigure()` and `faulthandler` in scripts.
- Interrupt endless Python loops on Windows and keep completed frames.
- Return the error when its message contains undecodable text.
- Explain how to add a package missing from the server environment.
- Compare transparency in `diff_frames`.
- Add a server icon and support Python 3.15.

## 1.8.1

- Apply `random_seed` to `pyxel.noise` as well as Python and Pyxel random numbers. A game can still set its own noise seed.
- Reject `random_seed` values outside 0–4294967295 before starting the game and report the accepted range in the tool schema.

## 1.8.0

- Track changes to stored values such as scores and lives throughout a run with `changes`. Report missing readings and optionally capture the frames before, at and after the first four changes.
- Preserve the order of simultaneous presses in `pyxel.input_keys` and report scheduled input left pending when a run ends early.
- Set video playback to the game's FPS with `"fps": "game"`. Warn when the chosen playback rate differs from the game.
- Clarify when drawing without `pyxel.cls()` can leave pixels from a previous frame.

## 1.7.0

- Inspect selected locals and globals just before a script line runs with `run.trace`. Count hits and optionally stop after drawing the first frame that reaches the line.
- Capture the last 1–12 completed frames of state, pixel grids and screenshots in one run. Keep this history even if the next frame fails.
- Request inline screenshots by frame list or history length without naming files. Reduce PNG response sizes while preserving pixels.
- Preserve the game's FPS for simulation and Cube physics. Use frame stepping when available, report the active clock, and support real-time playback for games that wait for audio.
- Count explicit `flip()` calls inside callbacks on engines with frame stepping. Report unsupported nested presentations on older engines.
- Keep completed snapshots when a timeout interrupts game-loop shutdown.
- Report unresolved stop conditions, skip empty stall signals, and catch mismatched input kinds and conflicting artifact paths.

## 1.6.0

- Stop on `pyxel.reset()` instead of re-executing the harness process
- Return completed frames and end snapshots when `run` times out
- Point timeout tracebacks at the script line that was running
- Disable Pyxel's native screencast buffer during observation to reduce memory use on long runs
- Treat full-screen opaque blits as clears in `cls_missing`
- Check `elli`, `ellib`, `fill`, `blt3d`, and `bltm3d` in `cls_missing`
- Count `pyxel.atan2` as a degree-based API in `degree_radian_mix`
- Skip `btn_one_shot` for `pyxel.play()` behind its own condition
- List same-named APIs and module members in `lookup_api`
- Rank partial `lookup_api` matches by name closeness
- Render finite sounds and music at full length, up to 60 seconds
- Describe bundled examples from their `# desc:` headers

## 1.5.0

- Require Pyxel 3.0.3. Look up Pyxel and Cube signatures, class members, and available documentation with `lookup_api`.
- Observe `pyxel.show()` and manual `pyxel.flip()` loops with the same frame budget, input, and snapshots as `pyxel.run()`. Schedule text, wheel movement, and dropped files. Inspect module-level state from class-based games with `__main__` in snapshots and stop conditions.
- Open `.pyxres` files directly with the four asset readers. Select a tilemap rectangle in tiles and optionally receive WAV audio in the MCP response.
- Render short palettes consistently across screenshots, video, and asset previews. Detect stalls only when consecutive frames have matching observations.
- Check image rows with Pyxel’s whitespace rules and flag palette assignments that shadow the engine palette. Report intentional drawing choices as informational findings.
- Report unsuccessful observations through the MCP error flag and advertise the side effects of executing a trusted local script.

Clients upgrading from 1.4.0 should accept the new `sampled_region` field in
`read_tilemap` results. Calls returning `ok: false` now also set MCP's
`isError: true`. The structured result still includes the tool's diagnostics.

## 1.4.0

- Require Pyxel 3.0.1 or newer and document Pyxel Cube observation and Pyxel 3
  migration notes.
- Discover bundled Cube examples and expose their source through
  `pyxel://examples/cube/{name}`.
- Report the installed Cube API type stub in `pyxel_info.cube_stubs_path`.
- Refresh the Pyxel dependency as well as the server in the documented update command.

## 1.3.2

- Point Pyxel links in the README and package metadata to the official website
  at https://kitao.dev/pyxel/.

## 1.3.1

- Drive callbacks inside the script's `pyxel.run()` call so surrounding resources
  stay open during observation, and inspect read-tool assets at that same checkpoint.
- Treat `pyxel.quit()` as an orderly stop, retaining completed frames and capturing
  `end` snapshots from the last completed frame; report cleanup errors separately.
- Preserve normal Python `__main__`, dataclass, pickle, and source-encoding behavior
  when loading scripts, and accept positional `pyxel.init` arguments.
- Reset released gamepad axes and resolve App attributes inside nested `until`
  expressions such as generators, comprehensions, and lambdas.
- Keep harness results separate from script diagnostics, including JSON printed
  at interpreter exit, and preserve non-UTF-8 native output in the log.
- Keep state snapshots valid JSON for non-finite floats and unusual NumPy arrays,
  and avoid silently merging non-string dictionary keys.
- Use a tilemap's actual source Image, report empty out-of-screen grid regions,
  and discover the installed Pyxel type stub correctly.
- Match audio metadata to Pyxel's repeating tone, volume, and effect sequences;
  retain measured MML/PCM amplitude and bound infinite sound renders to 10 seconds.
- Preserve GIF timing, pad odd-sized MP4 frames, and skip video ranges not reached
  before the run stops instead of returning a placeholder or crashing.
- Validate Python source encodings and contextual syntax errors, and inspect
  tilemap source coordinates at tile boundaries.
- Repair README links and images on PyPI, clarify seeded reproducibility, and run
  CI checks before tag-driven package publication.

## 1.3.0

- Resolve relative asset paths from the script directory in script tools
- Migrate to MCP Python SDK 2.x (`MCPServer`) and require `mcp>=2.0.0,<3.0.0`
- Add `inline` to screen_image, read_image, and read_tilemap for image content
- Let a single inline frame omit its path; the PNG lands in a temp directory
- Cap inline images at 12 per call and report skipped ones in a text note
- Normalise every reply through its result model and send compact JSON text
- Report `until_met` as `null` whenever `until` was never evaluated
- Check `cls_missing` on `pyxel.run` callbacks and the draws they delegate to
- Mark every tool `openWorldHint: false`; all work is local
- Advertise server `title`, `version`, and `websiteUrl`
- Count startup tools through the public listing instead of a private field
- Rewrite `pyxel-mcp install` with verified commands for five MCP clients
- Document multi-client installation and inline images in the README
- Add ruff lint and format checks to CI
- Add a tag-driven release workflow for PyPI and the MCP Registry
- Add Dependabot plus issue and pull request templates

## 1.2.0

- BREAKING: reduce the public surface from nine tools to eight by removing
  `read_animation`; use `read_image` and `diff_frames` for explicit comparisons.
- BREAKING: remove the `layout` snapshot kind and stdout `ASSERT PASS|FAIL`
  parsing from `run`.
- BREAKING: remove subjective palette, image, and tilemap quality fields; the
  observation tools now return direct measurements only.
- BREAKING: replace live documentation resources with three local resources
  and one installed-example template.
- Declare typed input and output schemas from Pydantic contracts for all tools.
- Separate MCP registration, public contracts, and subprocess dispatch.
- Seed stdlib and Pyxel randomness before module initialization, and capture
  completed draws before presentation advances the frame.
- Return structured `artifact` failures for snapshot and video output, require
  `.png` screen-image paths, and define snapshot results in chronological order.
- Require the stable MCP Python SDK 1.27 or newer while remaining below 2.0.
- Align the declared Python requirement with Pyxel at Python 3.11 or newer.
- Rewrite agent instructions and public documentation around the smaller
  factual contract.

## 1.1.0

- Add `until` parameter to `run` for condition-based stopping
- Add `until_met` field to run results
- Add `"end"` frame token to state/screen_image/screen_grid/layout snapshots
- Add `title` and unified safety annotations to all 9 tools
- Declare `used_indices` and `co_located_pairs` in read_palette output
- Warn when a music target hits the fixed 10-second render window
- Document that `script` parameters take file paths, not source strings
- Document `exit_status` values and live-fetched doc resources
- Remove dangling spec section references from docstrings
- Drop deprecated license classifier per PEP 639
- Rewrite README with quick start, badges, and security notes
- Add CI workflow, SECURITY.md, and CONTRIBUTING.md

## 1.0.0

- Bump package and server metadata to 1.0.0.
- Bump minimum Pyxel dependency to 2.9.6.
- Mark package classifier as Production/Stable.
- Keep the public MCP surface to 9 observation tools: `run`, `validate`,
  `pyxel_info`, `read_palette`, `read_image`, `read_animation`,
  `read_tilemap`, `read_audio`, and `diff_frames`.
- Add tool-specific structured output schemas for all 9 MCP tools while
  preserving common `ok` / `errors` fields.
- Standardize `run` dispatch failures so timeout, subprocess failure,
  invalid JSON, and empty payload all return a full RunResult-shaped payload.
- Treat `exit_status == "stalled"` as `ok: false`, matching the public
  contract that `run.ok` means the requested frame budget completed.
- Add `ragged_image_set` to the static anti-pattern detector set and
  document exact `anti_pattern.*` resource categories.
- Improve state snapshot not-found warnings for common mistakes such as
  `self.` prefixes and inline expressions.
- Document absolute path requirements and `state.attrs` path syntax in the
  run snapshot schema resource.
- Keep pyxel-mcp scoped to MCP observation tools and resources; workflow
  guidance lives in the separate pyxel-skill repository.
- Add `pyxel-mcp install` and `pyxel-mcp serve`.
- Remove workflow publishing, workflow resources, and related wheel packaging.
- Remove obsolete internal planning material from the public tree and ignore
  future scratch directories.
- Replace DK-specific smoke fixtures with neutral route-navigation smoke coverage.
- Add stale public-content guards for docs, CLI output, and resource contracts.

## 0.11.0

- Add top-level `ok: bool` to every tool response for uniform error checks
- Rename `screen_grid` snapshot output `bbox` to `region` (dict shape)
- Rename `inspect_tilemap` output `bounding_box` to `region`
- Standardize region geometry as `{x, y, w, h}` dict across all tools
- Keep `screen_grid` input field `bbox: [x, y, w, h]` (list, ergonomic)
- Extract `run_to_preloop` context manager for script-loading inspect tools
- Replace `_TOOLS` decorator dispatch with a 9-line lazy-built dict
- BREAKING: agents reading `snapshot["bbox"]` must rename to `snapshot["region"]`
- BREAKING: agents reading `result["bounding_box"]` from inspect_tilemap must rename to `result["region"]`

## 0.10.0

- Redesign tool surface from 16 to 9 tools
- Add `run` primitive with scheduled inputs and 5 snapshot kinds
- Support `screen_image`, `screen_grid`, `state`, `layout`, `video` snapshots
- Support multi-frame snapshots via list or range string syntax
- Parse `ASSERT PASS|FAIL` lines from stdout into structured assertions
- Add `inspect_palette` with WCAG contrast and 3-layer hierarchy
- Add `inspect_image` for image bank region pixel analysis
- Add `inspect_animation` with cross-region Jaccard metrics
- Add `inspect_tilemap` with (0,0)-tile trap detection
- Add `compare_frames` for pixel-wise PNG diff
- Replace `validate_script` with `validate` (10 anti-pattern detectors)
- Read subprocess JSON payload from stdin instead of argv
- Inject `random_seed` at pre-loop checkpoint for deterministic runs
- Unify error shape across all tools as `errors: list[ToolError]`
- Bump Pyxel minimum version to 2.9.4
- Trim instructions.md and migrate design knowledge to pyxel-skill
- Add `pyxel://run-snapshots-schema` MCP resource
- Add Python 3.14 classifier
- Override Pyxel internal fps in headless harness for fast-forward runs
- Filter inspect_palette contrast warnings to co-located pixel pairs
- Restore _resources registration: 7 URIs (api-reference, user-guide, mml-commands, pyxres-format, palette/default, examples/<name>, run-snapshots-schema) all live
- Seed Python stdlib random in addition to pyxel.rseed for full run determinism
- Remove phantom `stall_detection` parameter (was never wired to harness)
- Expand `run` docstring with inline snapshot/input grammar (was 1 line)
- Document `run` result fields (ok, log, seeded, errors) in instructions
- Document log-read enforcement under clean exit_status in instructions
- Document `compare_frames` mid-bundle dead-time detection pattern
- Document multimodal `screen_image` frame review pattern
- Resolve tilemap.imgsrc when assigned via `tm.image=Image` (no longer crashes)
- Add `verdict` field to inspect_palette and inspect_image responses
- Add `pyxel://anti-patterns` MCP resource (8th URI)
- Implement `stall_window_frames` opt-in stall detection on run
- Vectorize palette/image/animation/tilemap analyzers via numpy data_ptr reads
- Drop PNG disk round-trip in run video frame capture
- Vectorize screen_grid and layout snapshot kinds

## 0.9.2

- Add update notifications in pyxel_info for pyxel-mcp and pyxel
- Use marker prefix for harness JSON to prevent user print misdetection
- Extract run_harness_raw helper to reduce subprocess duplication
- Unify state_harness with patch_game_loop via on_run callback
- Make pyxel_info async to avoid blocking on version check
- Rename frames→frame parameter for single-frame tools
- Fix duplicate pyxel.run() warning when found in draw()
- Add inspect_animation and capture_frames to workflow instructions
- Clarify MML vs set() volume scale difference in instructions
- Add format_palette_report and analyze_wav tests
- Add integration marker to Pyxel-dependent tests

## 0.9.1

- Bump Pyxel minimum version to 2.8.9
- Replace monkey-patched input simulation with native set_btn/set_mouse_pos API
- Remove manual flip counters; use Pyxel's frame_count in headless flip path
- Add pre_update callback to patch_game_loop for input injection timing

## 0.9.0

- Split server.py into focused modules (_errors, _palette, _audio, _format, _validate, _subprocess)
- Extract instructions to external Markdown file loaded at startup
- Accelerate WAV frequency analysis ~50-100x with numpy FFT autocorrelation
- Add numpy as direct dependency
- Add inspect_animation tool for sprite sheet consistency checking
- Enhance inspect_sprite with outline detection, pillow shading, material hints
- Enhance inspect_palette with WCAG 2.0 contrast and 3-layer color hierarchy analysis
- Enhance inspect_layout with font height auto-estimation and grid alignment check
- Expand validate_script anti-patterns: blt without colkey, list mutation, run outside init
- Add unified output format with Analysis/Suggestions sections across all inspection tools
- Unify harness boilerplate via _headless.py helpers (setup_harness, patch_game_loop)
- Decompose layout_harness analysis into testable functions
- Add comprehensive test suite (174 tests covering all modules)

## 0.8.3

- Bump Pyxel minimum version to 2.8.8 (Tilemap u16 type change)
- Document headless mouse simulation as shadow attributes

## 0.8.2

- Fix Pyxel minimum version: require >=2.8.7 for screenshot(filename) API

## 0.8.1

- Add Beyond Defaults section documenting extensible resources
- Remove fixed upper-bound clamps on tool index parameters
- Support extended palette (16+ colors) in hex grid output
- Fix tilemap imgsrc serialization for custom Image instances
- Remove unused variables in _suggest_role
- Update example range from 01-18 to 01-19

## 0.8.0

- Optimize headless execution with fps override for near-instant captures
- Switch screenshot capture from pyxel.screen.save() to pyxel.screenshot()
- Change default scale from 2 to 1 to reduce image token usage
- Unify screen pixel reads to pyxel.pget() public API
- Add missing sys.stdout.flush() to audio and sprite harnesses
- Align README tool descriptions with server.py docstrings
- Upgrade Pyxel compatibility to 2.8.7

## 0.7.7

- Add pyxres-format.md to Pyxel Reference URLs

## 0.7.6

- Added SDL_AUDIODRIVER=dummy to suppress audio during headless execution
- Extracted common headless init and script execution into _headless.py

## 0.7.5

- Replaced inline API docs with references to official Pyxel docs
- Switched reference URLs from kitao.github.io JSON to GitHub docs/ markdown
- Added user guide URL to Pyxel Reference section

## 0.7.4

- Updated reference URLs from wasm/ to web/ path

## 0.7.3

- Bumped minimum Pyxel version to 2.8.0
- Added blt3d/bltm3d (Mode-7 perspective) to instructions
- Fixed harness hang caused by quit() no longer force-exiting in 2.8.0

## 0.7.2

- Added gen_bgm preset and instrumentation details to instructions

## 0.7.1

- Trimmed SE cookbook, genre palettes, and redundant constant tables
- Removed sprite templates to encourage original designs per game
- Added layout entries to quality checklist
- Changed layout guidance to derive screen size from content, not fixed dimensions
- Added ⚠ warnings for margin asymmetry, imbalance, and empty quadrants
- Enhanced inspect_layout with vertical balance, margins, quadrants, and center of mass

## 0.7.0

- Bumped minimum Pyxel version to 2.7.11
- Added headless init to audio and sprite harnesses
- Added music rendering support to render_audio
- Switched all harnesses from turbo mode to native headless mode

## 0.6.0

- Strengthened quality checklist with sprite/level/audio items
- Added decorative element patterns (torch flames, dripping water)
- Added genre background recipes (castle, forest, space)
- Added enemy design patterns (patrol, chase, sine float, swoop)
- Added level design principles (zone structure, pacing, enemy placement)
- Added guidance to mix gen_bgm with hand-written MML
- Added MML composition guide with genre mood table
- Added sprite design process with min animation frame requirements
- Documented tilemap (0,0) default trap and imgsrc property
- Added stdout capture (print output) to text-based tools
- Added multi-frame timeline support to inspect_state
- Added inspect_bank tool for image bank visualization
- Added inspect_tilemap tool for tilemap data inspection
- Added inspect_palette tool for color usage analysis
- Added compare_frames tool for visual regression testing
- Added inspect_screen tool for compact color grid capture
- Added validate_script tool for pre-run syntax and anti-pattern checks

## 0.5.0

- Fixed turbo-mode draw skipping in capture harnesses
- Added error hints for common Pyxel mistakes
- Added inspect_state tool for game state debugging
- Added play_and_capture tool for input simulation testing

## 0.4.2

- Fixed harness chdir for scripts using relative asset paths

## 0.4.1

- Strengthened Tilemap.collide() guidance over hand-rolled collision loops
- Added scene-specific gen_bgm pattern with per-scene preset/seed switching
- Added state-based Animator class pattern for multi-state character animation

## 0.4.0

- Fixed GRAVITY inconsistency between Game Patterns and Game Feel Constants
- Fixed tilemap bltm example size mismatch (128x128 → 32x24)
- Added genre color palettes (space, forest, dungeon, castle, underwater, Game Boy)
- Added game feel constants (platformer physics, variable jump, coyote time, knockback, shooter, puzzle, hitbox, camera)
- Added sound effects cookbook with 10 copy-paste SE definitions
- Added 8 ready-to-use 8x8 sprite templates (ship, character, slime, coin, heart, skull, shield, sword)
- Added pixel art rules (3-color-per-material, outlines, size guidelines, anti-patterns)
- Split Visual Design Guide into Background Design / Title Screen Design / Visual Feedback
- Moved Parallax Scrolling → Background Design section
- Moved Screen Shake + Hitstop → Visual Feedback section
- Merged Common Mistakes + Game Polish Checklist → Quality Checklist (reference-based)
- Merged Screen Layout + Text Layout → Screen & Text Layout
- Merged Color Palette + Color Hierarchy + Genre Palettes → Color Palette & Hierarchy
- Restructured instructions: deduplicated content, reorganized 24→23 sections with logical grouping

## 0.3.1

- Based on analysis of 142 Pyxel user examples
- Improved game polish checklist with background art, color hierarchy, and HUD guidance
- Enhanced common mistakes table with visual design anti-patterns
- Added visual design guide to instructions (background tiers, color hierarchy, title screen design, visual feedback patterns)

## 0.3.0

- Removed unused variable in frames_harness.py
- Added uv.lock to .gitignore
- Added turbo mode to harnesses (FPS override + draw skip for non-target frames)
- Added venv execution guidance for letting users play games
- Added SE design guidance (use square wave, volume 5-7, cover all core actions)
- Added game polish checklist (BGM, SE, title screen, game over, controls)
- Added screen layout guidelines (center main play area, vertical/horizontal centering)
- Added coordinate system documentation
- Added tool output interpretation guide
- Added error recovery guidance for each tool
- Added game patterns (platformer, shooter, scene management)
- Added animation timing guide with frame count recommendations
- Added common mistakes table to instructions

## 0.2.1

- Added .mcp.json for local development with Claude Code

## 0.2.0

- Fixed error messages to suggest pyxel-mcp instead of pyxel
- Overhauled MCP server instructions with comprehensive Pyxel API guide

## 0.1.11

- Added pyxel as a package dependency for seamless installation via uvx and pipx

## 0.1.10

- Restored mcp-name in README for MCP Registry verification

## 0.1.9

- Enhanced tilemap documentation with multi-row examples
- Updated README with MCP Registry as the primary setup path
- Removed CLAUDE.md (no longer needed as a separate file)
- Moved development guide from CLAUDE.md into MCP server instructions

## 0.1.8

- Added title and websiteUrl to MCP Registry metadata

## 0.1.7

- Added missing parameters to CLAUDE.md tool signatures
- Added fallback for sound.total_sec() in audio harness
- Added error handling for WAV analysis in render_audio
- Fixed screenshot timing to capture after draw instead of update

## 0.1.6

- Added PyPI metadata for discoverability

## 0.1.5

- Enhanced render_audio with musical analysis
- Added capture_frames tool for multi-frame screenshots
- Added inspect_layout tool for analyzing text positioning
- Added inspect_sprite tool for reading sprite pixel data

## 0.1.4

- Unified description text across project files
- Moved WAV analysis to a background thread
- Added safe stderr decoding and truncation
- Added parameter validation for all tool inputs
- Avoided importing Pyxel in the server process
- Prevented zombie processes on subprocess timeout

## 0.1.3

- Pinned mcp dependency to <2.0.0
- Added Pyxel installation check to run_and_capture and render_audio

## 0.1.2

- Added MCP Registry metadata

## 0.1.0

- Initial release with run_and_capture, render_audio, and pyxel_info tools
