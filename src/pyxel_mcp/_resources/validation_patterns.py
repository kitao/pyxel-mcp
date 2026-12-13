"""Reference table for the static checks reported by validate."""

from __future__ import annotations

# (category, severity, rationale, fix) per detector.
# Order mirrors `_DETECTORS` in validate.py for easy cross-reference.
_ROWS: list[tuple[str, str, str, str]] = [
    (
        "anti_pattern.missing_colkey",
        "info",
        "This blit draws all source colors. Full-screen backdrop blits from (0, 0) are not flagged.",
        "Pass a transparent color index when the sprite needs one.",
    ),
    (
        "anti_pattern.update_in_draw",
        "warning",
        "Mutating self.X inside draw() couples logic to render cadence and breaks frame skip.",
        "Move the assignment to update(); draw() should be a pure function of state.",
    ),
    (
        "anti_pattern.tilemap_zero_zero",
        "info",
        "Uninitialized tilemap cells also reference source tile (0, 0).",
        "Inspect the source tile if unexpected pixels repeat across the map.",
    ),
    (
        "anti_pattern.assets_in_update",
        "warning",
        "Calling images[N].set/load or tilemaps[N].set inside update()/draw() reloads assets every frame.",
        "Move asset loading to __init__ or a one-shot setup helper called before pyxel.run().",
    ),
    (
        "anti_pattern.iter_modify",
        "warning",
        "Calling .append/.remove/.pop/.insert/.clear/.extend on a list while iterating it skips or doubles entries.",
        "Iterate a copy (for x in lst[:]:) or collect indices to remove and apply after the loop.",
    ),
    (
        "anti_pattern.btn_one_shot",
        "info",
        "pyxel.btn(K) re-fires every frame the key is held — an unguarded pyxel.play() inside `if pyxel.btn(...)` retriggers the SE per frame. Calls behind their own condition are not flagged.",
        "Use pyxel.btnp(K) for one-shot triggers (sounds, scene transitions, jumps).",
    ),
    (
        "anti_pattern.palette_assignment",
        "warning",
        "Assigning pyxel.colors shadows the module attribute.",
        "Use pyxel.colors[:] = palette to replace the engine palette.",
    ),
    (
        "anti_pattern.palette_animation",
        "info",
        "Changing a display color affects every pixel using that index.",
        "Use colors for palette animation and pal() for per-draw remapping.",
    ),
    (
        "anti_pattern.cls_missing",
        "warning",
        "The draw callback passed to pyxel.run, or a draw method it delegates to before clearing, calls a pixel-emitting API (blt, bltm, blt3d, bltm3d, pset, line, rect, rectb, circ, circb, elli, ellib, tri, trib, fill, text) before pyxel.cls(), so pixels from the preceding frame may remain. No change is needed for an intentional trail or a complete repaint. An opaque blt/bltm from (0, 0) spanning the screen counts as the clear. Draw methods reached only after the clear are not checked.",
        "Make pyxel.cls(BG) or a full-screen backdrop blit the first drawing statement of the callback, or of the draw method it hands the frame to (assignments, conditional returns, and pal/dither calls may precede it).",
    ),
    (
        "anti_pattern.degree_radian_mix",
        "info",
        "Pyxel trigonometry (sin, cos, atan2) uses degrees; math uses radians.",
        "Pick one convention per module; if you need both, convert explicitly with math.radians/degrees at the boundary.",
    ),
    (
        "anti_pattern.ragged_image_set",
        "warning",
        "Image.set() requires equal pixel counts after ASCII whitespace is removed.",
        "Make every string row in the image data the same length before passing it to images[N].set().",
    ),
]


_HEADER = "# Pyxel Validation Patterns"

_PREAMBLE = (
    "Each row corresponds to one detector category in the `validate` tool's "
    "output. The `severity` column maps to the `severity` field of each "
    "issue dict; rationale and fix are agent-facing context not present in "
    "the per-issue payload (which only carries `severity`, `line`, `col`, "
    "`category`, and a short `message`).\n"
)

_TABLE_HEAD = (
    "| Category | Severity | Rationale | Fix |\n"
    "|----------|----------|-----------|-----|"
)


def _format_table() -> str:
    lines = [_HEADER, "", _PREAMBLE, _TABLE_HEAD]
    for cat, sev, rationale, fix in _ROWS:
        # Pipe characters in cell content would break the table; escape them.
        cells = [
            cat,
            sev,
            rationale.replace("|", "\\|"),
            fix.replace("|", "\\|"),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def register(mcp):
    @mcp.resource(
        "pyxel://validation-patterns",
        name="Pyxel Validation Patterns",
        description=(
            "Catalog of anti-pattern categories the `validate` tool detects, "
            "with severity, rationale, and canonical fix per category."
        ),
        mime_type="text/markdown",
    )
    def _read() -> str:
        return _format_table()
