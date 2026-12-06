import pytest

from pyxel_mcp.observe._harnesses.tools.validate import run as validate_run
from tests.conftest import SCRIPTS


def test_minimal_script_is_ok():
    result = validate_run({"script": str(SCRIPTS / "minimal.py")})
    assert result["ok"] is True
    assert result["issues"] == []


def test_syntax_error_reported(tmp_path):
    """A script with bad syntax should produce a 'syntax' category error."""
    bad = tmp_path / "syntax_error.py"
    bad.write_text("def foo(:\n    pass\n")
    try:
        result = validate_run({"script": str(bad)})
        assert result["ok"] is False
        assert any(i["category"] == "syntax" for i in result["issues"])
    finally:
        bad.unlink()


def test_missing_colkey_detected():
    result = validate_run({"script": str(SCRIPTS / "anti_missing_colkey.py")})
    cats = [i["category"] for i in result["issues"]]
    assert "anti_pattern.missing_colkey" in cats


def test_update_in_draw_detected():
    result = validate_run({"script": str(SCRIPTS / "anti_update_in_draw.py")})
    cats = [i["category"] for i in result["issues"]]
    assert "anti_pattern.update_in_draw" in cats


def test_tilemap_zero_zero_detected():
    result = validate_run({"script": str(SCRIPTS / "anti_tilemap_zero_zero.py")})
    cats = [i["category"] for i in result["issues"]]
    assert "anti_pattern.tilemap_zero_zero" in cats


def test_tilemap_zero_detection_respects_cell_boundaries_and_whitespace(tmp_path):
    script = tmp_path / "tiles.py"
    script.write_text(
        "import pyxel\n"
        "pyxel.tilemaps[0].set(0, 0, ['0102'])\n"
        "pyxel.tilemaps[0].set(0, 0, ['10000100'])\n"
        "pyxel.tilemaps[0].set(0, 0, ['00 00'])\n"
    )
    result = validate_run({"script": str(script)})
    issues = [
        issue
        for issue in result["issues"]
        if issue["category"] == "anti_pattern.tilemap_zero_zero"
    ]
    assert [issue["line"] for issue in issues] == [4]


def test_ragged_image_set_detected():
    """pyxel.images[N].set() with hex-string rows of differing length raises a
    runtime error. Detector should warn statically."""
    result = validate_run({"script": str(SCRIPTS / "anti_ragged_image_set.py")})
    cats = [i["category"] for i in result["issues"]]
    assert "anti_pattern.ragged_image_set" in cats
    msg = next(
        i["message"]
        for i in result["issues"]
        if i["category"] == "anti_pattern.ragged_image_set"
    )
    # Message should name the offending widths so the agent can fix
    assert "6" in msg and "8" in msg


def test_uniform_image_set_not_flagged(tmp_path):
    """Uniform-width rows must NOT trigger the ragged detector."""
    src = tmp_path / "uniform.py"
    src.write_text(
        "import pyxel\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        pyxel.init(64, 64)\n"
        "        pyxel.images[0].set(0, 0, ['00ff', '00ff', '00ff', '00ff'])\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self): pass\n"
        "    def draw(self):\n"
        "        pyxel.cls(0)\n"
        "App()\n"
    )
    result = validate_run({"script": str(src)})
    cats = [i["category"] for i in result["issues"]]
    assert "anti_pattern.ragged_image_set" not in cats


def test_image_set_with_variable_rows_not_flagged(tmp_path):
    """If rows are variable references (not string constants), don't flag —
    we can't statically check the lengths and a false positive is worse than
    a missed detection here."""
    src = tmp_path / "variable_rows.py"
    src.write_text(
        "import pyxel\n"
        "ROWS = ['00ff', '0ff0']  # could be wrong length but we can't check\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        pyxel.init(64, 64)\n"
        "        pyxel.images[0].set(0, 0, ROWS)\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self): pass\n"
        "    def draw(self):\n"
        "        pyxel.cls(0)\n"
        "App()\n"
    )
    result = validate_run({"script": str(src)})
    cats = [i["category"] for i in result["issues"]]
    assert "anti_pattern.ragged_image_set" not in cats


def test_issues_sorted_by_line_then_severity(tmp_path):
    """Issues sort by line ascending, then severity error > warning > info."""
    src = tmp_path / "mixed_issues.py"
    src.write_text(
        "import pyxel\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        pyxel.init(64,64)\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self): pass\n"
        "    def draw(self):\n"
        "        pyxel.cls(0)\n"
        "        pyxel.blt(0,0,0,0,0,8,8)\n"
        "        pyxel.blt(0,0,0,0,0,8,8)\n"
    )
    try:
        result = validate_run({"script": str(src)})
        lines = [i["line"] for i in result["issues"]]
        assert lines == sorted(lines)
    finally:
        src.unlink()


def test_missing_script_returns_validation_error():
    result = validate_run({"script": "/nonexistent/path.py"})
    assert any(e["phase"] == "validation" for e in result["errors"])


def test_nested_class_in_draw_not_flagged(tmp_path):
    """`self.X = ...` inside a class nested within draw() refers to the inner class's
    self, not the outer App.self — must not trigger update_in_draw.
    """
    src = tmp_path / "draw_with_nested_class.py"
    src.write_text(
        "import pyxel\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        pyxel.init(64,64)\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self): pass\n"
        "    def draw(self):\n"
        "        pyxel.cls(0)\n"
        "        class Helper:\n"
        "            def setup(self):\n"
        "                self.val = 42\n"
    )
    try:
        result = validate_run({"script": str(src)})
        cats = [i["category"] for i in result["issues"]]
        assert "anti_pattern.update_in_draw" not in cats
    finally:
        src.unlink()


def test_non_utf8_script_returns_validation_error(tmp_path):
    """Non-UTF8 bytes in the script should surface as a validation-phase error
    (with path populated), not as a script_import-phase error from main.py's
    catch-all (which would lose the path field).
    """
    bad = tmp_path / "non_utf8.py"
    bad.write_bytes(b"\xff\xfe# bad bytes\n")
    try:
        result = validate_run({"script": str(bad)})
        assert result["ok"] is False
        errs = [e for e in result["errors"] if e["phase"] == "validation"]
        assert errs, f"expected a validation error, got {result['errors']}"
        assert errs[0]["path"] == str(bad)
    finally:
        bad.unlink()


# ---------------------------------------------------------------------------
# New detectors (Task 2.2)
# ---------------------------------------------------------------------------


def test_assets_in_update_detected():
    result = validate_run({"script": str(SCRIPTS / "anti_assets_in_update.py")})
    cats = [i["category"] for i in result["issues"]]
    assert "anti_pattern.assets_in_update" in cats


def test_assets_in_draw_detected(tmp_path):
    """pyxel.images[N].set inside draw() is also flagged."""
    src = tmp_path / "_assets_in_draw_tmp.py"
    src.write_text(
        "import pyxel\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        pyxel.init(64,64)\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self): pass\n"
        "    def draw(self):\n"
        "        pyxel.images[1].set(0, 0, ['0000'])\n"
        "        pyxel.cls(0)\n"
    )
    try:
        result = validate_run({"script": str(src)})
        cats = [i["category"] for i in result["issues"]]
        assert "anti_pattern.assets_in_update" in cats
    finally:
        src.unlink()


def test_assets_in_init_not_flagged(tmp_path):
    """pyxel.images[N].set inside __init__ is the correct place — must not fire."""
    src = tmp_path / "_assets_in_init_tmp.py"
    src.write_text(
        "import pyxel\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        pyxel.init(64,64)\n"
        "        pyxel.images[0].set(0, 0, ['0000'])\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self): pass\n"
        "    def draw(self): pyxel.cls(0)\n"
    )
    try:
        result = validate_run({"script": str(src)})
        cats = [i["category"] for i in result["issues"]]
        assert "anti_pattern.assets_in_update" not in cats
    finally:
        src.unlink()


def test_iter_modify_detected():
    result = validate_run({"script": str(SCRIPTS / "anti_iter_modify.py")})
    cats = [i["category"] for i in result["issues"]]
    assert "anti_pattern.iter_modify" in cats


def test_iter_modify_different_list_not_flagged(tmp_path):
    """`for x in lst_a: lst_b.remove(x)` mutates a different list — must not fire."""
    src = tmp_path / "_iter_modify_diff_tmp.py"
    src.write_text(
        "import pyxel\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        self.src = [1,2,3]\n"
        "        self.dst = [1,2,3]\n"
        "        pyxel.init(64,64)\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self):\n"
        "        for x in self.src:\n"
        "            self.dst.remove(x)\n"
        "    def draw(self): pyxel.cls(0)\n"
    )
    try:
        result = validate_run({"script": str(src)})
        cats = [i["category"] for i in result["issues"]]
        assert "anti_pattern.iter_modify" not in cats
    finally:
        src.unlink()


def test_iter_modify_nested_for_no_duplicate(tmp_path):
    """Nested for over the same list shouldn't double-report a single mutation."""
    src = tmp_path / "_iter_modify_nested_tmp.py"
    src.write_text(
        "import pyxel\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        self.lst = [1,2,3]\n"
        "        pyxel.init(64,64)\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self):\n"
        "        for x in self.lst:\n"
        "            for y in self.lst:\n"
        "                self.lst.remove(y)\n"
        "    def draw(self): pyxel.cls(0)\n"
    )
    try:
        result = validate_run({"script": str(src)})
        iter_issues = [
            i for i in result["issues"] if i["category"] == "anti_pattern.iter_modify"
        ]
        # Inner mutation matches both inner and outer for; with _walk_excluding_scopes
        # we expect each mutation reported once per for that *directly* contains it.
        # Outer `for x` directly contains inner `for y`, which directly contains the
        # remove. So only the inner for sees it directly.
        assert len(iter_issues) == 1
    finally:
        src.unlink()


def test_iter_range_not_flagged(tmp_path):
    """Iterating over range() is safe -- no false positive for iter_modify."""
    src = tmp_path / "_iter_range_tmp.py"
    src.write_text(
        "import pyxel\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        self.items = [1,2,3]\n"
        "        pyxel.init(64,64)\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self):\n"
        "        for i in range(len(self.items)):\n"
        "            self.items.append(i)\n"
        "    def draw(self):\n"
        "        pyxel.cls(0)\n"
    )
    try:
        result = validate_run({"script": str(src)})
        cats = [i["category"] for i in result["issues"]]
        assert "anti_pattern.iter_modify" not in cats
    finally:
        src.unlink()


def test_btn_one_shot_detected():
    result = validate_run({"script": str(SCRIPTS / "anti_btn_one_shot.py")})
    cats = [i["category"] for i in result["issues"]]
    assert "anti_pattern.btn_one_shot" in cats


def test_btnp_not_flagged(tmp_path):
    """pyxel.btnp() is the correct API for one-shot actions -- must not be flagged."""
    src = tmp_path / "_btnp_tmp.py"
    src.write_text(
        "import pyxel\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        pyxel.init(64,64)\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self):\n"
        "        if pyxel.btnp(pyxel.KEY_SPACE):\n"
        "            pyxel.play(3, 0)\n"
        "    def draw(self):\n"
        "        pyxel.cls(0)\n"
    )
    try:
        result = validate_run({"script": str(src)})
        cats = [i["category"] for i in result["issues"]]
        assert "anti_pattern.btn_one_shot" not in cats
    finally:
        src.unlink()


def test_palette_animation_detected():
    result = validate_run({"script": str(SCRIPTS / "anti_palette_animation.py")})
    cats = [i["category"] for i in result["issues"]]
    assert "anti_pattern.palette_animation" in cats


def test_palette_outside_loop_not_flagged(tmp_path):
    """pyxel.colors[N] = X outside a loop (e.g., in __init__) is fine."""
    src = tmp_path / "_palette_init_tmp.py"
    src.write_text(
        "import pyxel\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        pyxel.init(64,64)\n"
        "        pyxel.colors[1] = 0xFF0000\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self): pass\n"
        "    def draw(self):\n"
        "        pyxel.cls(0)\n"
    )
    try:
        result = validate_run({"script": str(src)})
        cats = [i["category"] for i in result["issues"]]
        assert "anti_pattern.palette_animation" not in cats
    finally:
        src.unlink()


def test_cls_missing_detected():
    result = validate_run({"script": str(SCRIPTS / "anti_cls_missing.py")})
    cats = [i["category"] for i in result["issues"]]
    assert "anti_pattern.cls_missing" in cats


def test_cls_present_not_flagged(tmp_path):
    """A draw() that calls cls() before any pixel-emitting API is clean."""
    src = tmp_path / "_cls_present_tmp.py"
    src.write_text(
        "import pyxel\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        pyxel.init(64,64)\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self): pass\n"
        "    def draw(self):\n"
        "        pyxel.cls(0)\n"
        "        pyxel.pset(10, 10, 7)\n"
    )
    try:
        result = validate_run({"script": str(src)})
        cats = [i["category"] for i in result["issues"]]
        assert "anti_pattern.cls_missing" not in cats
    finally:
        src.unlink()


def test_helper_draw_methods_are_not_flagged(tmp_path):
    """Only the callback passed to pyxel.run is checked for a missing cls()."""
    src = tmp_path / "_helper_draw_tmp.py"
    src.write_text(
        "import pyxel\n"
        "class Star:\n"
        "    def draw(self):\n"
        "        pyxel.rect(1, 1, 3, 3, 10)\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        pyxel.init(64,64)\n"
        "        self.star = Star()\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self): pass\n"
        "    def draw(self):\n"
        "        pyxel.cls(0)\n"
        "        self.star.draw()\n"
        "App()\n"
    )
    result = validate_run({"script": str(src)})
    assert "anti_pattern.cls_missing" not in [i["category"] for i in result["issues"]]


def test_delegated_draw_without_any_clear_is_flagged(tmp_path):
    """App.draw hands the frame to a scene that never clears it."""
    src = tmp_path / "_scene_delegation_tmp.py"
    src.write_text(
        "import pyxel\n"
        "class Scene:\n"
        "    def draw(self):\n"
        "        pyxel.rect(0, 0, 8, 8, 7)\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        pyxel.init(64,64)\n"
        "        self.scene = Scene()\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self): pass\n"
        "    def draw(self):\n"
        "        self.scene.draw()\n"
        "App()\n"
    )
    result = validate_run({"script": str(src)})
    issues = [
        i for i in result["issues"] if i["category"] == "anti_pattern.cls_missing"
    ]
    assert [i["line"] for i in issues] == [4]


def test_delegated_draw_that_clears_itself_is_clean(tmp_path):
    src = tmp_path / "_scene_clears_tmp.py"
    src.write_text(
        "import pyxel\n"
        "class Scene:\n"
        "    def draw(self):\n"
        "        pyxel.cls(0)\n"
        "        pyxel.rect(0, 0, 8, 8, 7)\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        pyxel.init(64,64)\n"
        "        self.scene = Scene()\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self): pass\n"
        "    def draw(self):\n"
        "        self.scene.draw()\n"
        "        pyxel.text(0, 0, 'hud', 7)\n"
        "App()\n"
    )
    result = validate_run({"script": str(src)})
    assert "anti_pattern.cls_missing" not in [i["category"] for i in result["issues"]]


def test_nested_class_callback_resolves_to_the_inner_class(tmp_path):
    src = tmp_path / "_nested_class_tmp.py"
    src.write_text(
        "import pyxel\n"
        "class Outer:\n"
        "    def draw(self):\n"
        "        pyxel.cls(0)\n"
        "    class Inner:\n"
        "        def __init__(self):\n"
        "            pyxel.init(64,64)\n"
        "            pyxel.run(self.update, self.draw)\n"
        "        def update(self): pass\n"
        "        def draw(self):\n"
        "            pyxel.rect(0, 0, 8, 8, 7)\n"
        "Outer.Inner()\n"
    )
    result = validate_run({"script": str(src)})
    issues = [
        i for i in result["issues"] if i["category"] == "anti_pattern.cls_missing"
    ]
    assert [i["line"] for i in issues] == [11]


def test_without_pyxel_run_every_draw_is_checked(tmp_path):
    src = tmp_path / "_no_run_tmp.py"
    src.write_text(
        "import pyxel\n"
        "def draw():\n"
        "    pyxel.pset(0, 0, 7)\n"
        "pyxel.init(64,64)\n"
        "while True:\n"
        "    draw()\n"
        "    pyxel.flip()\n"
    )
    result = validate_run({"script": str(src)})
    issues = [
        i for i in result["issues"] if i["category"] == "anti_pattern.cls_missing"
    ]
    assert [i["line"] for i in issues] == [3]


def test_named_draw_callback_is_checked(tmp_path):
    """A module-level draw passed to pyxel.run is still checked."""
    src = tmp_path / "_named_draw_tmp.py"
    src.write_text(
        "import pyxel\n"
        "def update(): pass\n"
        "def render():\n"
        "    pyxel.pset(0, 0, 7)\n"
        "    pyxel.cls(0)\n"
        "pyxel.init(64,64)\n"
        "pyxel.run(update, render)\n"
    )
    result = validate_run({"script": str(src)})
    issues = [
        i for i in result["issues"] if i["category"] == "anti_pattern.cls_missing"
    ]
    assert [i["line"] for i in issues] == [4]


def test_degree_radian_mix_detected():
    result = validate_run({"script": str(SCRIPTS / "anti_degree_radian_mix.py")})
    cats = [i["category"] for i in result["issues"]]
    assert "anti_pattern.degree_radian_mix" in cats


def test_only_math_sin_not_flagged(tmp_path):
    """Using only math.sin (no pyxel.sin/cos) should not trigger degree_radian_mix."""
    src = tmp_path / "_math_only_tmp.py"
    src.write_text(
        "import pyxel, math\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        pyxel.init(64,64)\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self): pass\n"
        "    def draw(self):\n"
        "        pyxel.cls(0)\n"
        "        x = int(math.sin(0.5) * 10)\n"
        "        pyxel.pset(x, 10, 7)\n"
    )
    try:
        result = validate_run({"script": str(src)})
        cats = [i["category"] for i in result["issues"]]
        assert "anti_pattern.degree_radian_mix" not in cats
    finally:
        src.unlink()


def test_issues_sorted_with_severity_tiebreak():
    """When two issues share a line, error sorts before warning."""
    # Construct a script where syntax error and a warning land at the same line.
    # We cannot have both simultaneously (syntax error prevents AST analysis),
    # so instead verify the sort key with a synthetic issue list.
    from pyxel_mcp.observe._harnesses.tools.validate import _SEVERITY_ORDER, _make_issue

    issues = [
        _make_issue("warning", 5, 0, "anti_pattern.missing_colkey", "warn"),
        _make_issue("error", 5, 0, "syntax", "err"),
        _make_issue("info", 5, 0, "anti_pattern.btn_one_shot", "info"),
    ]
    issues.sort(key=lambda i: (i["line"], _SEVERITY_ORDER.get(i["severity"], 99)))
    assert [i["severity"] for i in issues] == ["error", "warning", "info"]


@pytest.mark.parametrize(
    "source",
    [b'# coding: latin-1\ntitle = "caf\xe9"\n', b'\xef\xbb\xbftitle = "hello"\n'],
)
def test_python_source_encodings_are_accepted(tmp_path, source):
    script = tmp_path / "encoded.py"
    script.write_bytes(source)

    result = validate_run({"script": str(script)})

    assert result["ok"] is True
    assert result["errors"] == []
    assert result["issues"] == []


@pytest.mark.parametrize("source", ["return 1", "break", "continue", "await f()"])
def test_contextually_invalid_python_is_a_syntax_error(tmp_path, source):
    script = tmp_path / "invalid_context.py"
    script.write_text(source)

    result = validate_run({"script": str(script)})

    assert result["ok"] is False
    assert result["errors"] == []
    assert result["issues"][0]["category"] == "syntax"
    assert result["issues"][0]["line"] == 1


def test_palette_rebinding_and_whitespace_in_pixel_rows(tmp_path):
    script = tmp_path / "palette.py"
    script.write_text(
        "import pyxel\npyxel.colors = [0, 1]\npyxel.colors[:] = [0, 1]\n"
        "pyxel.images[0].set(0, 0, data=['01  2', '012'])\n"
        "pyxel.images[0].set(0, 0, data=['01', '012'])\n"
        "pyxel.blt(*args, **kwargs)\n"
    )
    issues = validate_run({"script": str(script)})["issues"]
    assert [(i["line"], i["category"]) for i in issues] == [
        (2, "anti_pattern.palette_assignment"),
        (5, "anti_pattern.ragged_image_set"),
    ]


def _categories(tmp_path, source: str) -> list[tuple[int, str]]:
    script = tmp_path / "game.py"
    script.write_text(source)
    return [
        (i["line"], i["category"])
        for i in validate_run({"script": str(script)})["issues"]
    ]


@pytest.mark.parametrize(
    "api", ["elli(1, 1, 4, 4, 7)", "fill(0, 0, 7)", "ellib(1, 1, 4, 4, 7)"]
)
def test_cls_missing_covers_pyxel_3_drawing_apis(tmp_path, api):
    source = (
        "import pyxel\npyxel.init(16, 16)\n"
        f"def draw():\n    pyxel.{api}\n"
        "pyxel.run(lambda: None, draw)\n"
    )
    assert (4, "anti_pattern.cls_missing") in _categories(tmp_path, source)


@pytest.mark.parametrize(
    "blit",
    [
        "pyxel.blt(0, 0, 1, 0, 0, pyxel.width, pyxel.height)",
        "pyxel.blt(0, 0, 1, 0, 0, w=160, h=120, colkey=None)",
        "pyxel.blt(0, 0, 1, 0, 0, 160, 120)",
        "pyxel.bltm(0, 0, 0, 0, 0, 256, 128)",
    ],
)
def test_full_screen_opaque_blit_counts_as_clear(tmp_path, blit):
    source = (
        "import pyxel\n"
        "class App:\n"
        "    def __init__(self):\n"
        "        pyxel.init(height=120, width=160)\n"
        "        pyxel.run(self.update, self.draw)\n"
        "    def update(self):\n"
        "        pass\n"
        "    def draw(self):\n"
        f"        {blit}\n"
        "        pyxel.text(4, 4, 'HI', 7)\n"
    )
    assert _categories(tmp_path, source) == []


@pytest.mark.parametrize(
    "blit",
    [
        "pyxel.blt(0, 0, self.img, 0, 0, self.img.width, self.img.height)",
        "pyxel.blt(0, 0, 0, 0, 0, 160, 120, scale=0.5)",
        "pyxel.blt(0, 0, 0, 0, 0, 16, 16)",
        "pyxel.blt(0, 0, 1, 0, 0, pyxel.width, pyxel.height, 0)",
        "pyxel.blt(8, 0, 1, 0, 0, pyxel.width, pyxel.height)",
    ],
)
def test_partial_or_transparent_blit_is_not_a_clear(tmp_path, blit):
    source = (
        "import pyxel\npyxel.init(height=120, width=160)\n"
        f"def draw():\n    {blit}\n"
        "pyxel.run(lambda: None, draw)\n"
    )
    assert (4, "anti_pattern.cls_missing") in _categories(tmp_path, source)


def test_pyxel_atan2_counts_as_degree_api(tmp_path):
    source = "import math\nimport pyxel\na = pyxel.atan2(1, 1)\nb = math.cos(a)\n"
    found = _categories(tmp_path, source)
    assert (3, "anti_pattern.degree_radian_mix") in found
    assert (4, "anti_pattern.degree_radian_mix") in found


def test_btn_play_behind_its_own_condition_is_not_flagged(tmp_path):
    source = (
        "import pyxel\nlocked = []\n"
        "def update():\n"
        "    if pyxel.btn(pyxel.MOUSE_BUTTON_LEFT):\n"
        "        for i in range(3):\n"
        "            if i not in locked:\n"
        "                locked.append(i)\n"
        "                pyxel.play(0, 0)\n"
        "    if pyxel.btn(pyxel.KEY_SPACE):\n"
        "        for i in range(3):\n"
        "            pyxel.play(0, 1)\n"
    )
    assert _categories(tmp_path, source) == [(9, "anti_pattern.btn_one_shot")]
