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


def _job(wf, name):
    """The text of one top-level job, up to the next job."""
    m = re.search(rf"^  {name}:\n((?:    .*\n|\n)*)", wf, re.M)
    assert m, f"no job {name}"
    return m.group(1)


def test_release_workflow_uses_trusted_publishing():
    # PyYAML is not a project dependency, so check the text.
    wf = _text(".github/workflows/release.yml")
    assert re.search(r"^on:\n  release:\n    types: \[published\]", wf, re.M)
    assert re.search(r"^    permissions:\n      id-token: write$", wf, re.M)
    assert re.search(r"^      contents: read$", wf, re.M)  # checkout fails on a private repository without it
    assert re.search(r"^    environment: pypi$", wf, re.M)
    assert "pypa/gh-action-pypi-publish@release/v1" in wf and "packages-dir: dist/" in wf
    assert "password" not in wf.lower() and "secrets." not in wf


def test_release_publishes_the_checked_wheel():
    wf = _text(".github/workflows/release.yml")
    m = re.search(r"^  (\w+):\n    uses: \./\.github/workflows/checks\.yml$", wf, re.M)
    assert m, "release.yml must call checks.yml"
    publish = _job(wf, "publish")
    assert re.search(rf"^    needs: {m.group(1)}$", publish, re.M)
    assert re.search(r"actions/download-artifact@\S+\n\s+with:\n\s+name: wheel\n\s+path: dist/", publish)
    for s in ("npm ci", "build_package.py", "setup-node"):
        assert s not in wf, f"release.yml must not build: {s}"


def test_publish_runs_only_for_a_release_event():
    publish = _job(_text(".github/workflows/release.yml"), "publish")
    assert re.search(r"^    if: github\.event_name == 'release'$", publish, re.M)


def test_checks_workflow_builds_one_wheel():
    wf = _text(".github/workflows/checks.yml")
    assert re.search(r"^\s+name: wheel$", wf, re.M) and "actions/upload-artifact" in wf
    assert "build_package.py" in _job(wf, "build")
    assert wf.count("build_package.py") == 1


def test_checks_workflow_has_a_browser_job():
    browser = _job(_text(".github/workflows/checks.yml"), "browser")
    assert re.search(r"^      - uses: \./\.github/actions/miktex$", browser, re.M)
    assert re.search(r"python -m pytest .*-m \"browser", browser)


def test_full_suite_leaves_out_browser_tests():
    full = _job(_text(".github/workflows/checks.yml"), "full-suite")
    lines = [line for line in full.splitlines() if "python -m pytest" in line]
    assert len(lines) == 1, lines
    assert "not browser" in lines[0]


def test_workflows_have_no_tabs():
    files = [p for p in (REPO / ".github").rglob("*") if p.is_file()]
    assert files
    assert [str(p.relative_to(REPO)) for p in files if b"\t" in p.read_bytes()] == []
