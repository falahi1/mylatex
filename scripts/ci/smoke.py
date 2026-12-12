"""Smoke test for an installed MyLaTeX (cloud CI, Windows). It drives the app as an agent app does: through the
`mylatex mcp` stdio bridge, then through the backend's HTTP API.

    python scripts/ci/smoke.py --work <folder> --expect-version <X.Y.Z> [--expect-no-perl]
                                [--expect-build-root {appdata,programdata}]

Every check runs even after one fails: one line per check (`ok  <check>` or `FAIL <check>: <detail>`), exit 0 when
all passed and 1 otherwise. The backend the bridge starts is always stopped at the end.

This script tests the installed app, so it never imports `studio`. Standard library, `mcp` and `httpx` only.
"""
import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from mcp import ClientSession, StdioServerParameters, stdio_client
from mcp.types import Implementation

ENGINES = ("pdflatex", "xelatex", "lualatex")
BIB_TOOLS = ("bibtex", "biber")
OLD_LINE, NEW_LINE = "Hello from the smoke test.", "Hello again from the smoke test."
HTTP_TIMEOUT_S = 30
MCP_TIMEOUT_S = 300  # a first xelatex/lualatex build can build the font cache
QUIT_WAIT_S = 20
SUBPROCESS_TIMEOUT_S = 15  # for tasklist and taskkill
ERR_TAIL_LINES = 20  # of the first bridge's stderr, shown when the backend doesn't start
FAIL_DETAIL_CHARS = 600
ERR_DETAIL_CHARS = 4000
ANNOTATION_CHARS = 900

BIB = ("@book{knuth,\n  author = {Donald E. Knuth},\n  title = {The {TeX}book},\n  publisher = {Addison-Wesley},\n"
       "  year = {1984}\n}\n")


# ---------------------------------------------------------------- projects and snapshots

def _main_tex(engine: str, tool: str) -> str:
    head = f"% !TEX program = {engine}\n\\documentclass{{article}}\n"
    if tool == "bibtex":
        return (head + "\\begin{document}\n" + OLD_LINE + " \\cite{knuth}\n\n"
                "\\bibliographystyle{plain}\n\\bibliography{refs}\n\\end{document}\n")
    return (head + "\\usepackage[backend=biber]{biblatex}\n\\addbibresource{refs.bib}\n\\begin{document}\n"
            + OLD_LINE + " \\cite{knuth}\n\n\\printbibliography\n\\end{document}\n")


def make_projects(work: Path, no_perl: bool = False) -> list[Path]:
    """One project per engine and bibliography tool, in folders named `<engine> <tool>` (a space in the name).
    With no_perl, only `pdflatex bibtex`."""
    pairs = [("pdflatex", "bibtex")] if no_perl else [(e, t) for e in ENGINES for t in BIB_TOOLS]
    folders = []
    for engine, tool in pairs:
        folder = Path(work) / f"{engine} {tool}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "main.tex").write_text(_main_tex(engine, tool), encoding="utf-8", newline="\n")
        (folder / "refs.bib").write_text(BIB, encoding="utf-8", newline="\n")
        folders.append(folder)
    return folders


def snapshot(folder: Path) -> dict[str, str]:
    """Relative path (with /) to the SHA-256 of every file under folder."""
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def data_dir() -> Path:
    return Path(os.environ["LOCALAPPDATA"]) / "LocalLaTeXStudio"


def build_roots(only: str | None = None) -> list[Path]:
    """The build folders to look in: both, or with only="appdata" / "programdata", just that one."""
    programdata = Path(os.environ.get("PROGRAMDATA") or r"C:\ProgramData")
    roots = {"appdata": data_dir() / "builds", "programdata": programdata / "LocalLaTeXStudio" / "builds"}
    return list(roots.values()) if only is None else [roots[only]]


def read_instance() -> dict | None:
    try:
        return json.loads((data_dir() / "instance.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def pdfs_since(start: float, only: str | None = None) -> set[Path]:
    return {p for root in build_roots(only) if root.is_dir()
            for p in root.rglob("main.pdf") if p.stat().st_mtime >= start}


# ---------------------------------------------------------------- MCP

def tail_of(path: Path, lines: int = ERR_TAIL_LINES) -> str:
    """The last lines of a text file, joined with ' | ' ('' when it is missing or empty)."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return " | ".join([line.strip() for line in text.splitlines() if line.strip()][-lines:])


@asynccontextmanager
async def mcp_session(mylatex: str, cwd: Path, errlog_path: Path | None = None):
    """What an agent app starts: `mylatex mcp` in the folder, with the full environment. The bridge's stderr goes to
    errlog_path, or is dropped."""
    params = StdioServerParameters(command=mylatex, args=["mcp"], cwd=str(cwd), env=dict(os.environ))
    with open(errlog_path or os.devnull, "w", encoding="utf-8") as errlog:
        async with stdio_client(params, errlog=errlog) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=MCP_TIMEOUT_S,
                                     client_info=Implementation(name="claude-code", version="1.0")) as session:
                await session.initialize()
                yield session


def text_of(result) -> str:
    return "\n".join(c.text for c in result.content if hasattr(c, "text"))


async def drive_project(mylatex: str, folder: Path) -> dict:
    """The agent's calls on one project; returns their replies."""
    out = {}
    async with mcp_session(mylatex, folder) as s:
        for name, args in (("project_info", {}), ("read_file", {"path": "main.tex"}),
                           ("propose_edit", {"path": "main.tex", "old": OLD_LINE, "new": NEW_LINE,
                                             "reason": "smoke test"}),
                           ("compile", {}), ("problems", {}), ("build_log", {})):
            result = await s.call_tool(name, args)
            out[name] = (bool(result.is_error), text_of(result))
    return out


# ---------------------------------------------------------------- the checks

def annotation(check: str, detail: str) -> str:
    """A GitHub Actions error annotation for a failed check, on one line (`::error` data escapes %, CR and LF)."""
    text = f"{check}: {' '.join(str(detail).split())[:ANNOTATION_CHARS]}"
    return "::error title=smoke::" + text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


class Report:
    def __init__(self):
        self.failed = 0

    def ok(self, check: str) -> None:
        print(f"ok  {check}", flush=True)

    def fail(self, check: str, detail: str, limit: int = FAIL_DETAIL_CHARS) -> None:
        self.failed += 1
        print(f"FAIL {check}: {' '.join(str(detail).split())[:limit]}", flush=True)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(annotation(check, detail), flush=True)

    async def run(self, check: str, fn, *args, limit: int = FAIL_DETAIL_CHARS):
        """Run fn (a function or a coroutine function); report ok when it returns None, or FAIL with its message
        (or the exception). True when it passed."""
        try:
            problem = fn(*args)
            if asyncio.iscoroutine(problem):
                problem = await problem
        except Exception as e:  # a check that can't run is a failed check, and the rest carry on
            self.fail(check, f"{type(e).__name__}: {e}", limit)
            return False
        if problem:
            self.fail(check, problem, limit)
            return False
        self.ok(check)
        return True


def check_version(mylatex: str | None, expected: str) -> str | None:
    if mylatex is None:
        return "`mylatex` is not on PATH"
    out = subprocess.run([mylatex, "--version"], capture_output=True, text=True, timeout=60)
    got = (out.stdout or out.stderr).strip()
    return None if got == f"mylatex {expected}" else f"expected 'mylatex {expected}', got {got!r}"


async def check_start_backend(session, errlog_path: Path) -> str | None:
    result = await session.call_tool("project_info", {})
    if not result.is_error:
        return f"project_info in an unregistered folder gave no error: {text_of(result)[:200]}"
    if read_instance() is None:
        return f"no instance.json in {data_dir()}; bridge stderr: {tail_of(errlog_path) or '(empty)'}"
    return None


def sign_in() -> tuple[httpx.Client, str]:
    info = read_instance()
    if info is None:
        raise RuntimeError("no instance.json")
    base = f"http://127.0.0.1:{info['port']}"
    client = httpx.Client(follow_redirects=True, timeout=HTTP_TIMEOUT_S)
    deadline = time.monotonic() + 20
    while True:
        try:
            client.get(f"{base}/?token={info['token']}")
            break
        except httpx.TransportError:
            if time.monotonic() > deadline:
                client.close()
                raise
            time.sleep(0.2)
    if not client.cookies:
        client.close()
        raise RuntimeError("no session cookie was issued")
    return client, base


def check_register(client: httpx.Client, base: str, folder: Path) -> str | None:
    r = client.post(f"{base}/api/v1/projects/open", json={"path": str(folder)})
    return None if r.status_code == 200 else f"HTTP {r.status_code}: {r.text[:300]}"


async def check_project(mylatex: str, folder: Path, start: float, seen_pdfs: set[Path], no_perl: bool,
                        build_root: str | None = None) -> str | None:
    before = snapshot(folder)
    replies = await drive_project(mylatex, folder)
    problems = []
    for name in ("project_info", "read_file", "propose_edit"):
        is_error, text = replies[name]
        if is_error:
            problems.append(f"{name} failed: {text[:200]}")
    built, compile_text = replies["compile"][1].startswith("Built"), replies["compile"][1]
    if no_perl:
        everything = compile_text + "\n" + replies["problems"][1]
        if built:
            problems.append(f"compile succeeded with no Perl on PATH: {compile_text[:200]}")
        elif "perl" not in everything.lower():
            problems.append(f"the compile reply and problems don't mention perl: {compile_text[:300]}")
        return "; ".join(problems) or None
    if not built:
        problems.append(f"compile reply doesn't start with 'Built': {compile_text[:300]}")
        problems.append(f"problems: {replies['problems'][1][:300]}")
        problems.append(f"build_log: {replies['build_log'][1][:600]}")
    else:
        new_pdfs = pdfs_since(start, build_root) - seen_pdfs
        if not new_pdfs:
            where = f"the {build_root} build folder" if build_root else "the build folders"
            problems.append(f"no new main.pdf under {where}")
        seen_pdfs |= new_pdfs
    after = snapshot(folder)
    changed = sorted(k for k in before.keys() & after.keys() if before[k] != after[k])
    added, removed = sorted(after.keys() - before.keys()), sorted(before.keys() - after.keys())
    if changed != ["main.tex"] or added or removed:
        problems.append(f"project files: changed {changed}, added {added}, removed {removed}")
    return "; ".join(problems) or None


# ---------------------------------------------------------------- stopping the backend

def _alive(pid: int) -> bool:
    """Whether the process exists; a tasklist that doesn't answer in time counts as alive."""
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True,
                             text=True, timeout=SUBPROCESS_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return True
    return f'"{pid}"' in out.stdout


def stop_backend(client: httpx.Client | None, base: str | None, pid: int) -> str | None:
    """Quit the backend with this pid, wait, then kill its tree. None when it has exited, else what went wrong."""
    if client is not None and base is not None:
        try:
            client.post(f"{base}/api/v1/app/quit")
        except httpx.HTTPError:
            pass
    deadline = time.monotonic() + QUIT_WAIT_S
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.2)
    if _alive(pid):
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                           timeout=SUBPROCESS_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            return f"the backend (pid {pid}) didn't quit within {QUIT_WAIT_S} s and taskkill timed out"
        time.sleep(1)
        return f"the backend (pid {pid}) didn't quit within {QUIT_WAIT_S} s and was killed"
    return None


# ---------------------------------------------------------------- main

async def run_checks(args, report: Report) -> None:
    start = time.time() - 2  # file times can be coarser than the clock
    mylatex = shutil.which("mylatex")
    client = base = None
    stopped = False
    backend_pid: int | None = None
    session_failed = False  # the first session never started: "start backend" has already said so
    errlog_dir = Path(tempfile.mkdtemp(prefix="smoke-"))
    errlog_path = errlog_dir / "bridge-stderr.txt"

    def stop() -> None:
        nonlocal stopped
        if not stopped:
            stopped = True
            pid = backend_pid
            if pid is None and (info := read_instance()) is not None:  # a start check that failed may still have
                pid = int(info["pid"])                                 # left a running backend
            if pid is None:
                if not session_failed:
                    report.fail("stop backend", "no backend pid was known (no instance.json), "
                                "so no backend was stopped")
                return
            note = stop_backend(client, base, pid)
            report.fail("stop backend", note) if note else report.ok(f"stop backend (pid {pid} exited)")

    try:
        await report.run("version", check_version, mylatex, args.expect_version)
        if mylatex is None:
            return
        args.work.mkdir(parents=True, exist_ok=True)
        projects = make_projects(args.work, no_perl=args.expect_no_perl)
        # The SDK's stdio client keeps what it starts in a job that ends with the session, and the backend
        # starts inside it when the job refuses breakaway. So this first session stays open to the end.
        try:
            async with mcp_session(mylatex, args.work, errlog_path) as first:
                try:
                    started = await report.run("start backend", check_start_backend, first, errlog_path,
                                               limit=ERR_DETAIL_CHARS)
                    info = read_instance()  # whether or not the check passed: a backend may be running
                    if info is not None:
                        backend_pid = int(info["pid"])
                    if started and info is not None:
                        try:
                            client, base = sign_in()
                            report.ok("sign in")
                        except Exception as e:
                            report.fail("sign in", f"{type(e).__name__}: {e}")
                    else:
                        report.fail("sign in", "the backend didn't start")
                    seen_pdfs: set[Path] = set()
                    for folder in projects:
                        if client is None:
                            report.fail(f"register {folder.name}", "not signed in")
                            report.fail(f"project {folder.name}", "not registered")
                        elif await report.run(f"register {folder.name}", check_register, client, base, folder):
                            await report.run(f"project {folder.name}", check_project, mylatex, folder, start,
                                             seen_pdfs, args.expect_no_perl, args.expect_build_root)
                        else:
                            report.fail(f"project {folder.name}", "not registered")
                finally:
                    stop()  # while the first session is still open
        except Exception as e:  # the first session itself could not start
            session_failed = True
            report.fail("start backend",
                        f"{type(e).__name__}: {e}; bridge stderr: {tail_of(errlog_path) or '(empty)'}",
                        ERR_DETAIL_CHARS)
    finally:
        stop()
        if client is not None:
            client.close()
        shutil.rmtree(errlog_dir, ignore_errors=True)


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Smoke test for an installed MyLaTeX")
    ap.add_argument("--work", required=True, type=Path, help="folder to make the test projects in")
    ap.add_argument("--expect-version", required=True)
    ap.add_argument("--expect-no-perl", action="store_true", help="Perl is not on PATH: a build must say so")
    ap.add_argument("--expect-build-root", choices=("appdata", "programdata"),
                    help="the new main.pdf must be under this build folder only")
    return ap.parse_args(argv)


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # a CI pipe is cp1252; a detail may not be
    args = parse_args(argv)
    report = Report()
    asyncio.run(run_checks(args, report))
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
