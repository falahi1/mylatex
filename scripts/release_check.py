"""Local pre-release check for MyLaTeX: run it from PowerShell on the maintainer's laptop before tagging a release.

    .venv/Scripts/python scripts/release_check.py [--public <folder>]

It checks its preconditions, compares this commit's tree with `mylatex-public`'s HEAD, runs the test parts as child
processes and prints one report. Standard library only; it never imports `studio` at module level.
"""
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_PUBLIC = REPO.parent / "mylatex-public"
GIT_TIMEOUT_S = 30
PORCELAIN_LINES_SHOWN = 10


@dataclass
class Outcome:
    name: str
    status: str  # "PASS", "FAIL" or "SKIP"
    seconds: float
    counts: str = ""
    failed: list[str] = field(default_factory=list)
    note: str = ""


# ---------------------------------------------------------------- preconditions

def refusals(env: Mapping[str, str], porcelain: str, installed_version: str | None, project_version: str,
             auto_install: str) -> list[str]:
    """The reasons not to start, all of them; empty when the check may start."""
    reasons = []
    if env.get("MSYSTEM"):
        reasons.append("This is Git Bash. Run the check from PowerShell: builds misbehave under Git Bash on this "
                       "laptop.")
    lines = [line for line in porcelain.splitlines() if line.strip()]
    if lines:
        shown = "\n".join("    " + line for line in lines[:PORCELAIN_LINES_SHOWN])
        more = f"\n    ... and {len(lines) - PORCELAIN_LINES_SHOWN} more" if len(lines) > PORCELAIN_LINES_SHOWN else ""
        reasons.append("There are uncommitted changes. Commit or stash them, so the report describes a commit:\n"
                       + shown + more)
    if installed_version != project_version:
        reasons.append(f"The virtual environment's MyLaTeX is {installed_version}, but pyproject.toml says "
                       f"{project_version}. Run: .venv\\Scripts\\python -m pip install -e . --no-deps")
    if auto_install != "never":
        reasons.append(f"MiKTeX's \"Install missing packages on-the-fly\" is {auto_install!r}. Set it to Never in "
                       "MiKTeX Console; this script never changes it.")
    return reasons


# ---------------------------------------------------------------- the tree comparison

def git_tree(repo: Path) -> str | None:
    """The tree hash of the repository's HEAD, or None on any failure."""
    try:
        done = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"], capture_output=True,
                              text=True, timeout=GIT_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return None
    out = done.stdout.strip()
    return out if done.returncode == 0 and out else None


def compare_trees(private_tree: str | None, public_dir: Path, public_tree: str | None) -> Outcome:
    name = "same tree as public"
    if private_tree is None:
        return Outcome(name, "FAIL", 0.0, note="Could not read this repository's tree.")
    if public_tree is None:
        return Outcome(name, "FAIL", 0.0, note=f"{public_dir} is missing or is not a git repository. "
                       "Pass --public <folder> if mylatex-public is somewhere else.")
    if private_tree != public_tree:
        return Outcome(name, "FAIL", 0.0, note=f"This commit's tree is {private_tree[:12]} but mylatex-public's is "
                       f"{public_tree[:12]}. Mirror this commit to mylatex-public first.")
    return Outcome(name, "PASS", 0.0)
