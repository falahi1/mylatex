"""Local pre-release check for MyLaTeX: run it from PowerShell on the maintainer's laptop before tagging a release.

    .venv/Scripts/python scripts/release_check.py [--public <folder>]

It checks its preconditions, compares this commit's tree with `mylatex-public`'s HEAD, runs the test parts as child
processes and prints one report. Standard library only; it never imports `studio` at module level.
"""
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_PUBLIC = REPO.parent / "mylatex-public"
GIT_TIMEOUT_S = 30
PORCELAIN_LINES_SHOWN = 10
KILL_TIMEOUT_S = 15
TYPING_PREFIX = "Typing lost when killed:"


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


# ---------------------------------------------------------------- the parts

@dataclass
class Part:
    name: str
    command: list[str]
    junit: Path | None


@dataclass
class JunitResult:
    tests: int
    failures: int
    errors: int
    skipped: int
    failed: list[str]
    skip_message: str = field(default="", compare=False)  # the skip reason, when exactly one test skipped


class Interrupted(Exception):
    """Ctrl+C during a part; `.outcome` is that part's FAIL "interrupted"."""

    def __init__(self, outcome: Outcome):
        super().__init__(outcome.name)
        self.outcome = outcome


def build_parts(python: str, npm: str, logdir: Path, miktex_install: bool) -> list[Part]:
    extra = ["--run-miktex-install"] if miktex_install else []
    return [
        Part("interface build", [npm, "--prefix", "frontend", "run", "build"], None),
        Part("frontend tests", [npm, "--prefix", "frontend", "test", "--", "--run", "--reporter=default",
                                "--reporter=junit", f"--outputFile.junit={logdir / 'frontend.xml'}"],
             logdir / "frontend.xml"),
        Part("backend tests", [python, "-m", "pytest", "-q", "-m", "not browser and not onedrive",
                               "--run-recycle-bin", f"--junitxml={logdir / 'backend.xml'}", *extra],
             logdir / "backend.xml"),
        Part("browser tests", [python, "-m", "pytest", "-q", "-m", "browser",
                               f"--junitxml={logdir / 'browser.xml'}", *extra], logdir / "browser.xml"),
        Part("OneDrive test", [python, "-m", "pytest", "-q", "-m", "onedrive", "--run-onedrive",
                               f"--junitxml={logdir / 'onedrive.xml'}"], logdir / "onedrive.xml"),
    ]


def read_junit(path: Path) -> JunitResult | None:
    """Sum the JUnit XML's test suites; None when the file is missing or not valid XML."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    total = {key: 0 for key in ("tests", "failures", "errors", "skipped")}
    for suite in suites:
        for key in total:
            total[key] += int(float(suite.get(key, 0)))
    failed, skip_messages = [], []
    for case in root.iter("testcase"):
        if case.find("failure") is not None or case.find("error") is not None:
            failed.append(f"{case.get('classname', '')}::{case.get('name', '')}")
        skip = case.find("skipped")
        if skip is not None:
            skip_messages.append(skip.get("message", ""))
    message = skip_messages[0] if total["skipped"] == 1 and len(skip_messages) == 1 else ""
    return JunitResult(total["tests"], total["failures"], total["errors"], total["skipped"], failed, message)


def judge(part: Part, exit_code: int, seconds: float, result: JunitResult | None) -> Outcome:
    if part.junit is None:
        if exit_code == 0:
            return Outcome(part.name, "PASS", seconds)
        return Outcome(part.name, "FAIL", seconds, note=f"exit code {exit_code}")
    if result is None:
        return Outcome(part.name, "FAIL", seconds, note="no results file")
    bad = result.failures + result.errors
    passed = result.tests - bad - result.skipped
    counts = ", ".join(f"{n} {word}" for n, word in ((passed, "passed"), (bad, "failed"),
                                                     (result.skipped, "skipped")) if n > 0)
    if exit_code in (0, 5) and (exit_code == 5 or result.tests == result.skipped):
        return Outcome(part.name, "SKIP", seconds, counts, note=result.skip_message)
    if exit_code == 0 and bad == 0:
        return Outcome(part.name, "PASS", seconds, counts)
    return Outcome(part.name, "FAIL", seconds, counts, list(result.failed),
                   note="" if result.failed else f"exit code {exit_code}")


def _kill_tree(pid: int) -> None:
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=KILL_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        pass


def run_part(part: Part, log_file: Path, popen=subprocess.Popen, kill_tree=_kill_tree) -> tuple[Outcome, str]:
    """Run one part, copying its output to the console and `log_file`; returns its outcome and the whole output."""
    started = time.monotonic()
    lines: list[str] = []
    if part.junit is not None:
        part.junit.unlink(missing_ok=True)  # a stale file from an earlier run must not be read as this run's
    proc = popen(part.command, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        with open(log_file, "w", encoding="utf-8") as log:
            for raw in proc.stdout:
                line = raw.decode("utf-8", errors="replace")
                lines.append(line)
                log.write(line)
                log.flush()
                sys.stdout.write(line)
                sys.stdout.flush()
        exit_code = proc.wait()
    except KeyboardInterrupt:
        kill_tree(proc.pid)
        try:
            proc.wait(timeout=KILL_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError):
            pass
        raise Interrupted(Outcome(part.name, "FAIL", time.monotonic() - started, note="interrupted")) from None
    finally:
        close = getattr(proc.stdout, "close", None)
        if close:
            close()
    seconds = time.monotonic() - started
    result = read_junit(part.junit) if part.junit is not None else None
    return judge(part, exit_code, seconds, result), "".join(lines)


def typing_loss(output: str) -> str | None:
    found = [line.strip() for line in output.splitlines() if line.startswith(TYPING_PREFIX)]
    return found[-1] if found else None


# ---------------------------------------------------------------- the report

def _duration(seconds: float) -> str:
    whole = round(seconds)
    return f"{whole // 60} min {whole % 60} s" if whole >= 60 else f"{whole} s"


def format_report(header: list[str], outcomes: list[Outcome], typing: str | None, miktex_install: bool,
                  total_s: float, logdir: Path) -> str:
    lines = list(header)
    for o in outcomes:
        row = f"{o.status}  {o.name:<20}{o.counts:<24}{round(o.seconds):>6} s"
        lines.append(row + (f"   {o.note}" if o.note else ""))
        lines.extend(f"        {name}" for name in o.failed)
    if any(o.name == "browser tests" and o.status != "SKIP" for o in outcomes):
        lines.append(typing if typing else f"{TYPING_PREFIX} not measured")
    lines.append("Package-install tests: included" if miktex_install else
                 "Package-install tests: not run (add --run-miktex-install to include them)")
    result = "FAIL" if any(o.status == "FAIL" for o in outcomes) else "PASS"
    lines.append(f"Total {_duration(total_s)}. Result: {result}")
    lines.append(f"Full output: {logdir}")
    return "\n".join(lines)
