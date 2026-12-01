"""The agent wrapper files (Claude Code plugin, Gemini extension, registry entry) must agree with each other."""
import json
import re
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ENTRY = {"command": "mylatex", "args": ["mcp"]}


def _json(rel: str) -> dict:
    return json.loads((REPO / rel).read_text(encoding="utf-8"))


def _text(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


def test_versions_agree():
    py = tomllib.loads(_text("pyproject.toml"))["project"]["version"]
    server = _json("server.json")
    versions = {
        py,
        _json(".claude-plugin/plugin.json")["version"],
        _json("gemini-extension.json")["version"],
        server["version"],
        server["packages"][0]["version"],
    }
    assert versions == {py}


def test_one_instruction_text():
    skill = _text("skills/mylatex/SKILL.md")
    m = re.match(r"---\n.*?\n---\n", skill, re.S)
    assert m and "description:" in m.group(0)
    assert skill[m.end():].strip() == _text("GEMINI.md").strip()


def test_mcp_entries_agree():
    assert _json(".mcp.json")["mcpServers"]["mylatex"] == ENTRY
    assert _json("gemini-extension.json")["mcpServers"]["mylatex"] == ENTRY
    assert _json("gemini-extension.json")["contextFileName"] == "GEMINI.md"


def test_marketplace_points_at_plugin():
    market = _json(".claude-plugin/marketplace.json")
    entry = market["plugins"][0]
    assert entry["name"] == _json(".claude-plugin/plugin.json")["name"]
    assert entry["source"] == "./"


def test_registry_name_matches_readme():
    readme = _text("README.md")
    m = re.search(r"<!-- mcp-name: (\S+) -->", readme)
    assert m and _json("server.json")["name"] == m.group(1)


def test_server_description_short():
    assert len(_json("server.json")["description"]) < 100


def test_instruction_text_names_only_real_tools():
    from studio.mcp_bridge import TOOLS
    real = {t.name for t in TOOLS}
    body = _text("GEMINI.md")
    # Words that are in backticks but are arguments, files or commands, not tools.
    not_tools = {"mylatex", "pipx", "start", "end", "latexmkrc"}
    named = set(re.findall(r"`([a-z_]+)`", body)) - not_tools
    assert named == real, "the text must name every tool and nothing else"


def test_release_workflow_uses_trusted_publishing():
    # PyYAML is not a project dependency, so check the text.
    wf = _text(".github/workflows/release.yml")
    assert re.search(r"^on:\n  release:\n    types: \[published\]", wf, re.M)
    assert re.search(r"^    permissions:\n      id-token: write$", wf, re.M)
    assert re.search(r"^      contents: read$", wf, re.M)  # checkout fails on a private repository without it
    assert re.search(r"^    environment: pypi$", wf, re.M)
    assert "actions/setup-node@v4" in wf and "actions/setup-python@v5" in wf
    order = [wf.index(s) for s in (
        "npm ci --prefix frontend",
        "python scripts/build_package.py",
        "pypa/gh-action-pypi-publish@release/v1",
        "packages-dir: dist/",
    )]
    assert order == sorted(order)
    assert "password" not in wf.lower() and "secrets." not in wf
