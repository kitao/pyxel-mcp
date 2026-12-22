"""Tests for the pyxel-mcp CLI install and serve subcommands."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pytest
from PIL import Image

from pyxel_mcp import cli, server

ROOT = Path(__file__).resolve().parents[2]


def test_install_snippet_constant_is_valid_json():
    """The internal snippet constant parses cleanly as JSON."""
    parsed = json.loads(cli._INSTALL_SNIPPET)
    assert parsed["mcpServers"]["pyxel"]["command"] == "uvx"
    assert parsed["mcpServers"]["pyxel"]["args"] == [
        "--from",
        "pyxel-mcp>=1.8.2",
        "pyxel-mcp",
    ]


def test_registry_metadata_matches_project_version():
    """MCP registry metadata should not drift from the Python package."""
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    project_version = re.search(
        r'^version = "([^"]+)"$', pyproject, re.MULTILINE
    ).group(1)
    project_name = re.search(r'^name = "([^"]+)"$', pyproject, re.MULTILINE).group(1)
    registry = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))

    assert registry["version"] == project_version
    assert len(registry["packages"]) == 1
    assert registry["packages"][0]["identifier"] == project_name
    assert registry["packages"][0]["version"] == project_version
    assert registry["packages"][0]["transport"]["type"] == "stdio"


def test_listing_icon_matches_the_served_file():
    """The Registry and MCP clients show the icon published from docs/."""
    (icon,) = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))["icons"]
    (served,) = server.mcp.icons
    assert served.model_dump(by_alias=True, exclude_none=True) == icon

    prefix = "https://raw.githubusercontent.com/kitao/pyxel-mcp/main/"
    assert icon["src"].startswith(prefix)
    with Image.open(ROOT / icon["src"].removeprefix(prefix)) as image:
        assert Image.MIME[image.format] == icon["mimeType"]
        assert [f"{image.width}x{image.height}"] == icon["sizes"]


def test_latest_changelog_version_matches_project():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    latest_version = re.search(r"^## ([^\n]+)$", changelog, re.MULTILINE).group(1)
    assert latest_version == project["version"]


def test_depends_on_mcp_sdk_2():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"mcp>=2.0.0,<3.0.0"' in pyproject


def test_public_descriptions_preserve_observation_boundary():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    parser = cli._build_parser()

    assert "observe Pyxel programs" in pyproject
    assert "verify, and iterate" not in pyproject
    assert parser.description == "MCP server for Pyxel - headless observation tools."


def test_python_requirement_matches_pyxel_dependency():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'requires-python = ">=3.11"' in pyproject
    assert '"Programming Language :: Python :: 3.10"' not in pyproject


def test_install_output_contains_snippet_text(capsys):
    """install output should embed the snippet so users can copy it directly."""
    rc = cli.main(["install"])
    assert rc == 0
    out = capsys.readouterr().out
    assert '"command": "uvx"' in out
    assert '"args": ["--from", "pyxel-mcp>=1.8.2", "pyxel-mcp"]' in out
    assert '"mcpServers"' in out
    assert "pyxel_info" in out
    assert "read_animation" not in out


def test_install_lists_verified_client_commands_and_paths(capsys):
    """Every client line must match that client's documented setup."""
    cli.main(["install"])
    out = capsys.readouterr().out
    server = 'uvx --from "pyxel-mcp>=1.8.2" pyxel-mcp'
    assert f'claude mcp add --scope user pyxel "--" {server}' in out
    assert f"codex mcp add pyxel -- {server}" in out
    assert f"gemini mcp add --scope user pyxel {server}" in out
    assert ".mcp.json" in out
    assert "~/.cursor/mcp.json" in out
    assert "~/.codex/config.toml" in out and "[mcp_servers.pyxel]" in out
    assert ".vscode/mcp.json" in out and '"servers"' in out
    assert "~/.claude/.mcp.json" not in out
    assert "~/.codex/mcp.json" not in out


def test_install_does_not_mention_skill_distribution(capsys):
    cli.main(["install"])
    out = capsys.readouterr().out.lower()
    assert "publish-skill" not in out
    assert "skill" not in out


def test_publish_skill_command_is_not_available(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["publish-skill", "somewhere"])
    assert excinfo.value.code != 0
    err = capsys.readouterr().err.lower()
    assert "invalid choice" in err


def test_no_args_is_serve_default(monkeypatch):
    """`pyxel-mcp` with no subcommand should invoke server.main()."""
    called = {"yes": False}

    def fake_server_main():
        called["yes"] = True

    import pyxel_mcp.server

    monkeypatch.setattr(pyxel_mcp.server, "main", fake_server_main)
    cli.main([])
    assert called["yes"] is True


def test_serve_subcommand_invokes_server(monkeypatch):
    called = {"yes": False}

    def fake_server_main():
        called["yes"] = True

    import pyxel_mcp.server

    monkeypatch.setattr(pyxel_mcp.server, "main", fake_server_main)
    cli.main(["serve"])
    assert called["yes"] is True


def test_readme_contains_cli_install_snippet_verbatim():
    """README and CLI must not drift; the CLI constant is the single source."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert cli._INSTALL_SNIPPET in readme
    for _, command in cli._CLIENT_COMMANDS:
        assert command in readme
