"""Real MiKTeX through BuildManager and the whole backend, in pytest's tmp_path.

The `build` fixture proves, by hashing, that a compile writes nothing into the project folder. The
MiKTeX installer is off in every command. Fixtures use only installed packages (article, report,
graphicx, biblatex, fontspec, logreq); a missing package fails the test and installs nothing.
"""
import csv
import ctypes
import hashlib
import os
import re
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path

import pytest
from proctrace import descendants, snapshot

from studio.build.command import ENGINES
from studio.build.manager import BuildManager
from studio.build.outputs import output_dir_for
from studio.build.runner import run_build
from studio.build.store import get_build, get_problems, synctex_path_for
from studio.db import connect
from studio.errors import RootNameUnsupported
from studio.projects.profiles import create_profile, list_main_files, select_profile
from studio.projects.registry import open_project, update_project
from studio.projects.settings import update_settings

pytestmark = pytest.mark.tex

TERMINAL = {"succeeded", "succeeded_with_warnings", "failed", "cancelled", "timed_out"}
BUILD_WAIT_S = 240
GOOD_BIB = "@book{k, author={A B}, title={T}, publisher={P}, year={2020}}\n"
BROKEN_BIB = "@book{k, title={T}\n@oops\n"
CLS = "\\ProvidesClass{mycls}\n\\LoadClass{article}\n"
ENGINE_IMAGES = {"latexmk.exe", "pdflatex.exe", "xelatex.exe", "lualatex.exe", "bibtex.exe", "biber.exe"}


# ---- helpers ---------------------------------------------------------------------------------

def _put(lines, n, text):
    while len(lines) < n:
        lines.append("")
    lines[n - 1] = text


def edit(project, rel, text):
    """Append a comment line to a project file, so the source differs."""
    with open(Path(project) / rel, "a", encoding="utf-8") as f:
        f.write(f"\n% {text}\n")


def tree_hash(folder):
    """Hash of every file and the set of folders: a new empty folder is a write too."""
    out = {}
    for p in sorted(Path(folder).rglob("*")):
        rel = str(p.relative_to(folder))
        out[rel] = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "<dir>"
    return out


def _processes():
    o = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL).stdout
    return {int(r[1]): r[0].lower() for r in csv.reader(o.splitlines()) if len(r) > 1}


def engine_pids():
    """Process ids of TeX tools (latexmk, the engines, the bibliography tools) now running."""
    return {pid for pid, name in _processes().items() if name in ENGINE_IMAGES}


class EngineWatch:
    """Samples engine_pids() while a build runs and remembers every new one."""

    def __init__(self):
        self.before = engine_pids()
        self.seen = set()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.is_set():
            # Only this test's own processes, checked by parent id while the parent still runs: a TeX
            # process the user started is never seen, so never killed.
            mine = descendants(snapshot(), os.getpid())
            self.seen |= (engine_pids() - self.before) & mine
            self._stop.wait(0.2)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(5)
        if exc[0] is not None:  # the test is failing: do not leave a spinning engine behind
            self.kill_seen()

    def kill_seen(self):
        """Backstop for a failing test: kill, by pid, any engine process this watch saw that still runs.
        `seen` holds only descendants of this test process."""
        for pid in self.seen & engine_pids():
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def wait_for_engine(self, timeout_s=60.0):
        """Block until a pdflatex process has been seen, so a cancel or kill really hits a running engine."""
        end = time.monotonic() + timeout_s
        while not any(name == "pdflatex.exe" for pid, name in _processes().items() if pid in set(self.seen)):
            assert time.monotonic() < end, "the engine never started"
            time.sleep(0.2)

    def survivors(self, wait_s=5.0):
        """Pids of the engine processes this watch saw that still run after up to wait_s."""
        end = time.monotonic() + wait_s
        while True:
            alive = self.seen & engine_pids()
            if not alive or time.monotonic() > end:
                return alive
            time.sleep(0.2)


def package_dialog_open():
    """Whether a MiKTeX 'Package Installation' window is open on the desktop."""
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    titles = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        buf = ctypes.create_unicode_buffer(256)
        u32.GetWindowTextW(hwnd, buf, 256)
        titles.append(buf.value)
        return True

    u32.EnumWindows(proc(each), 0)
    return any("Package Installation" in t for t in titles)


# ---- fixtures --------------------------------------------------------------------------------

@pytest.fixture
def project_with(tmp_path):
    """project_with(**options) writes a project into a fresh temp folder and returns its path.

    main.tex has fixed lines: 1 preamble, 2 begin, 3 text (and the citation), 4 error slot, 5 body,
    6 include, 7 bibliography commands, 8 end. A class `mycls` and `chapters/one.tex` are written on request.
    """
    count = []

    def make(*, name="proj", root="main.tex", bib=None, cls=False, include=False, cite=None, error_in=None,
             line=None, broken_bib=False, usepackage=None, body="", latexmkrc=None, supplied_bbl=False,
             files=None):
        folder = tmp_path / "projects" / str(len(count)) / name
        count.append(1)
        folder.mkdir(parents=True)
        if supplied_bbl:
            bib, cite = "bibtex", cite or "x"
        if bib and cite is None:
            cite = "k"
        pre = "\\documentclass{mycls}" if cls else "\\documentclass{article}"
        if usepackage:
            pre += f"\\usepackage{{{usepackage}}}"
        if bib == "biber":
            pre += "\\usepackage[backend=biber]{biblatex}\\addbibresource{refs.bib}"
        main = [pre, "\\begin{document}", "Hello." + (f" \\cite{{{cite}}}." if cite else "")]
        _put(main, 5, body)
        if include:
            _put(main, 6, "\\include{chapters/one}")
        if bib == "bibtex":  # a supplied .bbl comes without its .bib: a made-up name, never looked up for real
            _put(main, 7, "\\bibliographystyle{plain}\\bibliography{%s}" % ("zz_absent_refs" if supplied_bbl else "refs"))
        elif bib == "biber":
            _put(main, 7, "\\printbibliography")
        _put(main, 8, "\\end{document}")
        docs = {root: main}
        one = ["Chapter one.", ""]
        if include:
            docs["chapters/one.tex"] = one
        if error_in:
            target = docs.setdefault(error_in, [])
            _put(target, line, "\\undefinedthing")
        for rel, text in docs.items():
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (folder / rel).write_text("\n".join(text) + "\n", encoding="utf-8")
        if cls:
            (folder / "mycls.cls").write_text(CLS, encoding="utf-8")
        if bib and not supplied_bbl:
            (folder / Path(root).parent / "refs.bib").write_text(BROKEN_BIB if broken_bib else GOOD_BIB, encoding="utf-8")
        if supplied_bbl:
            (folder / Path(root).with_suffix(".bbl")).write_text(
                "\\begin{thebibliography}{1}\n\\bibitem{x} A.~B. Title. 2020.\n\\end{thebibliography}\n",
                encoding="utf-8")
        if latexmkrc:
            (folder / "latexmkrc").write_text(latexmkrc, encoding="utf-8")
        for rel, text in (files or {}).items():
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (folder / rel).write_text(text, encoding="utf-8")
        return folder

    return make


@pytest.fixture
def mgr(paths):
    class Hub:
        def publish(self, type, payload):
            pass

    m = BuildManager(paths, Hub())  # the real runner and the real require_tex
    m.start()
    yield m
    m.stop()


@pytest.fixture
def build(mgr, conn, paths):
    """build(project, engine=None, root=None, trust="restricted", timeout_s=None, memory_mb=None, limit_mb=None,
    check=True) runs one build and returns (row with out_dir, problems). Unless check=False it asserts that the
    project folder is byte-for-byte unchanged afterwards."""

    def run(project, engine=None, root=None, trust="restricted", timeout_s=None, memory_mb=None, limit_mb=None,
            check=True, profile_id=None):
        proj = open_project(conn, paths, Path(project))
        if proj.trust != trust:
            update_project(conn, proj.id, trust=trust)
        if memory_mb is not None:
            update_settings(conn, paths, {"compile.memory_mb": memory_mb}, proj.id)
        # The settings have floors (10 s, 1024 MB): a shorter timeout or a lower cap goes to the runner directly.
        mgr.runner = lambda cmd, t, m, out, cancel: run_build(
            cmd, timeout_s or t, limit_mb or m, out, cancel)
        before = tree_hash(project)
        build_id = mgr.request_build(proj.id, root, engine, profile_id=profile_id)
        end = time.monotonic() + BUILD_WAIT_S
        row = None
        while time.monotonic() < end:
            c = connect(paths.db_file)
            try:
                row = get_build(c, build_id)
                if row.status in TERMINAL:
                    ps = get_problems(c, build_id)
                    break
            finally:
                c.close()
            time.sleep(0.1)
        else:
            mgr.cancel(build_id)
            raise AssertionError(f"the build took more than {BUILD_WAIT_S} s")
        row.out_dir = output_dir_for(paths.output_root, proj.output_slug, row.root, row.profile_id)
        if check:
            assert tree_hash(project) == before, "the compile wrote into the project folder"
        assert not package_dialog_open(), "a MiKTeX Package Installation window is open"
        return row, ps

    return run


@pytest.fixture
def share_lock_write():
    """lock(path) opens the file with GENERIC_READ and FILE_SHARE_READ only, as a PDF reader does."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    handles = []

    def lock(path):
        h = k32.CreateFileW(str(path), 0x80000000, 1, None, 3, 0x80, None)
        assert h != wintypes.HANDLE(-1).value, ctypes.get_last_error()
        handles.append(h)

    yield lock
    while handles:
        k32.CloseHandle(handles.pop())


# ---- tests -----------------------------------------------------------------------------------

@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("bib", ["bibtex", "biber"])
def test_matrix(build, project_with, engine, bib):
    r, ps = build(project_with(bib=bib, cls=True, include=True, name="My Réport"), engine=engine)
    assert r.status == "succeeded" and r.pdf_preview_path, (r.status, [(p.category, p.message) for p in ps])


@pytest.mark.parametrize("engine", ENGINES)
def test_error_in_an_included_file_points_at_it(build, project_with, engine):
    r, ps = build(project_with(include=True, error_in="chapters/one.tex", line=2), engine=engine)
    e = next(p for p in ps if p.category == "latex_error")
    assert r.status == "failed" and e.file.endswith("chapters/one.tex") and e.line == 2


def test_error_does_not_stop_the_bibliography(build, project_with):
    r, ps = build(project_with(bib="bibtex", cite="k", error_in="main.tex", line=4))
    assert r.status == "failed" and any(p.category == "latex_error" for p in ps)
    assert not [p for p in ps if p.category == "undefined_citation"]


def test_unresolved_citation_is_warnings_not_success(build, project_with):
    r, ps = build(project_with(bib="bibtex", cite="nokey"))
    assert r.status == "succeeded_with_warnings" and [p for p in ps if p.category == "undefined_citation"]


def test_broken_bib_is_reported_for_both_tools(build, project_with):
    for bib in ("bibtex", "biber"):
        r, ps = build(project_with(bib=bib, broken_bib=True))
        assert any(p.category == "bib_error" for p in ps), (bib, [(p.category, p.message) for p in ps])


def test_missing_package_named_with_no_dialog(build, project_with):
    r, ps = build(project_with(usepackage="doesnotexistpkg"))
    p = next(p for p in ps if p.category == "missing_package")
    assert r.status == "failed" and p.detail == {"file": "doesnotexistpkg.sty"}
    assert not package_dialog_open()


def test_output_goes_to_the_output_folder_and_source_is_clean(build, project_with):
    r, _ = build(project_with(include=True))  # the fixture also proves the source is unchanged
    assert (r.out_dir / "main.pdf").exists() and (r.out_dir / "chapters" / "one.aux").exists()


def test_root_in_subfolder_finds_class_at_project_root(build, project_with):
    r, ps = build(project_with(root="src/main.tex", cls=True))
    assert r.status == "succeeded", [(p.category, p.message) for p in ps]


def test_root_file_name_with_a_space(build, project_with):
    r, ps = build(project_with(root="my report.tex"))
    assert r.status == "succeeded", (r.status, r.failure_code, [(p.category, p.message) for p in ps])


def test_supplied_bbl_with_no_bib_survives_and_resolves(build, project_with):
    project = project_with(cite="x", supplied_bbl=True)
    r, ps = build(project)
    # \bibliography{zz_absent_refs} names a file that does not exist; with a supplied main.bbl that is a
    # warning, not a stop (latexmk runs no BibTeX or Biber while a .bib is missing [T]). The citation itself
    # must resolve from the supplied main.bbl.
    assert r.status == "succeeded_with_warnings", (r.status, [(p.category, p.message) for p in ps])
    assert [p.category for p in ps] == ["missing_bib"]
    assert (project / "main.bbl").exists()


def test_locked_pdf_reports_and_keeps_last_good_preview(build, project_with, share_lock_write):
    project = project_with()
    good, _ = build(project)
    share_lock_write(good.out_dir / "main.pdf")
    edit(project, "main.tex", "changed")
    bad, ps = build(project)
    assert bad.status == "failed" and any(p.category == "locked_output" for p in ps)
    assert Path(good.pdf_preview_path).exists()


def test_restricted_blocks_latexmkrc_and_trusted_runs_it(build, project_with):
    rc = "open(my $f,'>','rc_ran.txt');close $f;"
    restricted = project_with(latexmkrc=rc)
    build(restricted, trust="restricted")
    assert not (restricted / "rc_ran.txt").exists()
    trusted = project_with(latexmkrc=rc)  # the rc writes into the project: no source hash here
    build(trusted, trust="trusted", check=False)
    assert (trusted / "rc_ran.txt").exists()


def test_restricted_blocks_shell_escape(build, project_with):
    project = project_with(body="\\immediate\\write18{echo x> shell_ran.txt}")
    build(project, trust="restricted")
    assert not any(project.rglob("shell_ran.txt"))


def test_trusted_shell_runs_shell_escape_as_a_control(build, project_with):
    project = project_with(body="\\immediate\\write18{echo x> shell_ran.txt}")
    build(project, trust="trusted_shell", check=False)
    assert any(project.rglob("shell_ran.txt"))


def test_runaway_is_killed_with_no_orphan(build, project_with):
    with EngineWatch() as w:
        r, _ = build(project_with(body="\\loop\\iftrue\\repeat"), timeout_s=10)
        assert r.status == "timed_out"
        assert w.seen, "no engine process was ever seen: the test proves nothing"
        assert not w.survivors(), f"engine processes still running: {w.survivors()}"


def test_engine_switch_clears_the_jobs_own_aux_and_nothing_else(build, project_with):
    # Per job (final review B2): the job's .aux files, including those its .fls lists for \include, go;
    # a file the job did not write is not its to delete.
    project = project_with(include=True)
    first, _ = build(project, engine="pdflatex")
    assert first.status == "succeeded"
    one = first.out_dir / "chapters" / "one.aux"
    one.write_text("\\relax\n\\undefinedstale\n", encoding="utf-8")  # a stale aux that would break the build
    other = first.out_dir / "chapters" / "not_this_job.aux"
    other.write_text("another job's", encoding="utf-8")
    second, ps = build(project, engine="lualatex")
    assert second.status == "succeeded", [(p.category, p.message) for p in ps]
    assert "undefinedstale" not in one.read_text(encoding="utf-8") and other.exists()


def test_cancel_kills_the_engine_by_pid(mgr, conn, paths, project_with):
    project = project_with(body="\\loop\\iftrue\\repeat")
    proj = open_project(conn, paths, project)
    before = tree_hash(project)

    def status(b):
        c = connect(paths.db_file)
        try:
            return get_build(c, b).status
        finally:
            c.close()

    with EngineWatch() as w:
        b = mgr.request_build(proj.id, None, None)
        w.wait_for_engine()
        mgr.cancel(b)
        end = time.monotonic() + 60
        while status(b) not in TERMINAL:
            assert time.monotonic() < end, "the cancel did not end the build"
            time.sleep(0.2)
        assert status(b) == "cancelled"
        assert not w.survivors(), f"engine processes still running: {w.survivors()}"
    assert tree_hash(project) == before, "the compile wrote into the project folder"


def test_memory_limit_ends_the_build_failed_with_memory_limit(build, project_with):
    """LuaTeX's Lua allocator has no limit of its own, so it can reach the job cap; pdfTeX stops at its own
    main-memory capacity (5 000 000 words) first [T]. pdfTeX also commits about 246 MB at start-up [T], so
    at the 256 MB floor any failing pdfLaTeX build would read as memory_limit; LuaTeX starts at about 200 MB."""
    body = "\\directlua{local t={} for i=1,1e9 do t[i]=string.rep('x',1024)..i end}"
    r, ps = build(project_with(body=body), engine="lualatex", limit_mb=256)
    assert r.status == "failed" and r.failure_code == "memory_limit", (r.status, r.failure_code, r.exit_code)
    assert r.exit_code not in (0, None)


@pytest.mark.parametrize("name", ["a;b", "x{b,c}"])
def test_root_in_subfolder_finds_the_class_when_the_project_path_has_a_search_path_character(
        build, project_with, name):
    """Reviewer's probe [T]: a project named "a;b" did not find mycls.cls at its root from src/main.tex."""
    r, ps = build(project_with(name=name, root="src/main.tex", cls=True))
    assert r.status == "succeeded", (r.status, [(p.category, p.message) for p in ps])


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("name", ["Réport", "日本"])
def test_root_in_subfolder_finds_a_file_at_the_project_root(build, project_with, engine, name):
    project = project_with(name=name, root="src/main.tex", body="\\input{shared}",
                           files={"shared.tex": "Shared text.\n"})
    r, ps = build(project, engine=engine)
    assert r.status == "succeeded", (r.status, [(p.category, p.message) for p in ps])


@pytest.mark.parametrize("engine", ENGINES)
def test_error_in_a_shared_file_under_a_non_ansi_project_is_project_relative(build, project_with, engine):
    """MiKTeX prints an 8.3 short path for the file found through TEXINPUTS; the problem must still be
    project-relative, as it is for an ASCII project."""
    project = project_with(name="日本", root="src/main.tex", body="\\input{shared}",
                           files={"shared.tex": "Shared text.\n\\undefinedthing\n"})
    r, ps = build(project, engine=engine)
    e = next(p for p in ps if p.category == "latex_error")
    assert r.status == "failed" and e.file == "shared.tex" and e.line == 2, [(p.category, p.file, p.line) for p in ps]


@pytest.mark.parametrize("engine", ENGINES)
def test_clean_build_succeeds_at_the_memory_floor(build, project_with, engine):
    """The setting's floor must leave room for the engine's own start-up commit (XeLaTeX about 393 MiB)."""
    r, ps = build(project_with(), engine=engine, memory_mb=1024)
    assert r.status == "succeeded" and r.failure_code is None, (r.status, r.failure_code)


@pytest.mark.parametrize("engine", ENGINES)
def test_a_successful_build_keeps_its_synctex_beside_the_preview(build, project_with, engine, conn, paths):
    r, ps = build(project_with(include=True), engine=engine)
    preview = Path(get_build(conn, r.id).pdf_preview_path)
    assert synctex_path_for(preview).is_file()


def test_a_failed_build_stores_no_synctex(build, project_with, paths):
    r, ps = build(project_with(error_in="main.tex", line=4))
    assert r.status == "failed" and not list(paths.previews.rglob("*.synctex.gz"))


@pytest.mark.parametrize("engine", ENGINES)
def test_root_in_a_non_ascii_subfolder_builds(build, project_with, engine):
    project = project_with(root="章/main.tex", cls=True)
    r, ps = build(project, engine=engine)
    assert r.status == "succeeded", (r.status, r.failure_code, [(p.category, p.message) for p in ps])
    assert str(r.out_dir).isascii()
    assert (r.out_dir / "main.pdf").exists()


@pytest.mark.parametrize("bib", ["bibtex", "biber"])
def test_root_in_an_accented_subfolder_resolves_the_bibliography(build, project_with, bib):
    r, ps = build(project_with(root="Réport/main.tex", bib=bib))
    assert r.status == "succeeded", (r.status, [(p.category, p.message) for p in ps])
    assert str(r.out_dir).isascii() and (r.out_dir / "main.pdf").exists()


def test_log_and_clean_find_the_slugged_output_folder(client, project_with, paths):
    project = project_with(root="章/main.tex")
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    bid = client.post(f"/api/v1/projects/{p['id']}/builds").json()["build_id"]
    end = time.monotonic() + BUILD_WAIT_S
    while client.get(f"/api/v1/builds/{bid}").json()["status"] not in TERMINAL:
        assert time.monotonic() < end, "the build did not finish"
        time.sleep(0.2)
    assert client.get(f"/api/v1/builds/{bid}").json()["status"] == "succeeded"
    assert "This is" in client.get(f"/api/v1/builds/{bid}/log").text
    out_dir = output_dir_for(paths.output_root, p["output_slug"], "章/main.tex",
                             client.get(f"/api/v1/builds/{bid}").json()["profile_id"])
    assert (out_dir / "main.pdf").exists()
    assert client.post(f"/api/v1/projects/{p['id']}/clean").status_code == 204
    assert not (out_dir / "main.pdf").exists()

def test_non_ansi_root_file_name_is_refused_with_a_clear_error(mgr, conn, paths, project_with):
    """Real run [T]: latexmk wrote no log for 論文.tex on any engine, so it is refused before a compile."""
    proj = open_project(conn, paths, project_with(root="論文.tex"))
    assert proj.default_root is None  # root detection skips a name the build would refuse
    update_project(conn, proj.id, default_root="論文.tex")
    with pytest.raises(RootNameUnsupported):
        mgr.request_build(proj.id, None, None)


@pytest.mark.parametrize("engine", ENGINES)
def test_include_from_a_non_ascii_folder_in_an_ascii_project_builds(build, project_with, engine):
    """Real run [T]: TeX itself creates 章/ in the output folder, so this works on every engine."""
    project = project_with(body="\\include{章/f}", files={"章/f.tex": "Included.\n"})
    r, ps = build(project, engine=engine)
    assert r.status == "succeeded", (r.status, [(p.category, p.message) for p in ps])
    assert (r.out_dir / "章" / "f.aux").exists()

# ---- profiles: own build folders, job names, bibliography modes, magic comments (Phase 2c) -----

def main_of(conn, paths, project, rel="main.tex"):
    """The main file `rel` of the project at `project` (opened if need be), made one if it is not yet."""
    from studio.projects.profiles import add_main_file
    proj = open_project(conn, paths, Path(project))
    return proj, add_main_file(conn, proj.id, rel)


def log_of(row):
    return (row.out_dir / f"{row.job_name}.log").read_text(encoding="utf-8", errors="replace")


def written(row):
    """(PDF file name, pages) from the log's "Output written on ..." line."""
    m = re.search(r"Output written on (.+?) \((\d+) pages?", log_of(row).replace("\n", ""))
    assert m, log_of(row)[-2000:]
    return Path(m.group(1)).name, int(m.group(2))


def blg_of(row):
    p = row.out_dir / f"{row.job_name}.blg"
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else None


SWITCHING_MAIN = r"""\documentclass{article}
\usepackage{iftex}
\ifXeTeX\usepackage[backend=biber]{biblatex}\addbibresource{refs.bib}\fi
\begin{document}
Hello \cite{k}.
\ifXeTeX\printbibliography\else\bibliographystyle{plain}\bibliography{refs}\fi
\end{document}
"""


def test_switching_profiles_never_reuses_build_files(build, project_with, conn, paths):
    project = project_with(files={"main.tex": SWITCHING_MAIN, "refs.bib": GOOD_BIB})
    _, main = main_of(conn, paths, project)
    a = create_profile(conn, main.id, name="A", engine="pdflatex", bib_mode="always")
    b = create_profile(conn, main.id, name="B", engine="xelatex", bib_mode="always")
    folders = {}
    for profile, engine_banner, tool in [(a, "This is pdfTeX", "BibTeX"), (b, "This is XeTeX", "biber"),
                                         (a, "This is pdfTeX", "BibTeX"), (b, "This is XeTeX", "biber")]:
        edit(project, "main.tex", f"build with {profile.name}")
        r, ps = build(project, profile_id=profile.id)
        assert r.status == "succeeded", (profile.name, r.status, [(p.category, p.message) for p in ps])
        log = log_of(r)
        assert log.startswith(engine_banner) and tool.lower() in (blg_of(r) or "").lower(), profile.name
        assert "Rerun" not in log and "ended by" not in log and "File `main.aux' ended" not in log
        folders.setdefault(profile.id, set()).add(r.out_dir)
    assert all(len(f) == 1 for f in folders.values())  # each profile always builds in the same folder
    fa, fb = (next(iter(folders[p.id])) for p in (a, b))
    assert fa != fb and fa.name == f"_p-{a.id[:8]}" and fb.name == f"_p-{b.id[:8]}"
    assert not (fa / "main.bcf").exists() and (fb / "main.bcf").exists()  # no Biber file in BibTeX's folder


HANDOUT_MAIN = r"""\RequirePackage{ifthen}
\documentclass{article}
\newcommand{\layout}{\ifthenelse{\equal{\jobname}{\detokenize{handout}}}{Handout layout.}{Slides layout.\newpage Second page.}}
\begin{document}
\layout
%s
\end{document}
"""


def test_job_name_handout(build, project_with, conn, paths, client):
    """A \\jobname test in the source (the beamer handout trick; beamer itself is not installed here, so an
    article stands in): job `handout` gets the handout layout, and its log, problems and SyncTeX are its own."""
    project = project_with(files={"main.tex": HANDOUT_MAIN % "% nothing here"})
    _, main = main_of(conn, paths, project)
    handout = create_profile(conn, main.id, name="Handout", job_name="handout")
    r, ps = build(project, profile_id=handout.id)
    assert r.status == "succeeded", (r.status, [(p.category, p.message) for p in ps])
    assert r.job_name == "handout" and (r.out_dir / "handout.pdf").is_file() and not (r.out_dir / "main.pdf").exists()
    assert written(r) == ("handout.pdf", 1)
    assert synctex_path_for(Path(r.pdf_preview_path)).is_file()
    fwd = client.post(f"/api/v1/builds/{r.id}/synctex/forward", json={"file": "main.tex", "line": 5})
    assert fwd.status_code == 200 and fwd.json()["page"] == 1
    assert "handout.pdf (1 page" in client.get(f"/api/v1/builds/{r.id}/log").text.replace("\n", "")
    plain, _ = build(project)  # the Default profile: job main, the slides layout
    assert written(plain) == ("main.pdf", 2) and plain.out_dir != r.out_dir
    (project / "main.tex").write_text(HANDOUT_MAIN % "\\undefinedinsource", encoding="utf-8")
    bad, ps = build(project, profile_id=handout.id)
    e = next(p for p in ps if p.category == "latex_error")
    assert bad.status == "failed" and (e.file, e.line) == ("main.tex", 6)  # the source, not handout.*


def test_two_main_files_same_folder_and_same_name_elsewhere(build, project_with, conn, paths):
    doc = "\\documentclass{article}\\begin{document}%s\\end{document}\n"
    project = project_with(files={"main.tex": doc % "Main.", "slides.tex": doc % "Slides.\\newpage Two.",
                                  "sub/main.tex": doc % "Sub.\\newpage Two.\\newpage Three."})
    rows = {rel: build(project, root=rel)[0] for rel in ("main.tex", "slides.tex", "sub/main.tex")}
    assert all(r.status == "succeeded" for r in rows.values()), {k: r.status for k, r in rows.items()}
    assert len({r.out_dir for r in rows.values()}) == 3
    assert [written(rows[rel])[1] for rel in ("main.tex", "slides.tex", "sub/main.tex")] == [1, 2, 3]
    # Review Focus 4: slides.tex with job name "main", beside main.tex: two main.pdf files, each its own.
    _, slides = main_of(conn, paths, project, "slides.tex")
    as_main = create_profile(conn, slides.id, name="As main", job_name="main")
    r, _ = build(project, profile_id=as_main.id)
    again, _ = build(project, root="main.tex")
    assert r.status == again.status == "succeeded" and r.out_dir != again.out_dir
    assert written(r) == ("main.pdf", 2) and written(again) == ("main.pdf", 1)
    assert (r.out_dir / "main.pdf").read_bytes() != (again.out_dir / "main.pdf").read_bytes()


BIBTEX_DOC = ("\\documentclass{article}\\begin{document}Hello \\cite{k}.\n"
              "\\bibliographystyle{plain}\\bibliography{refs}\\end{document}\n")
BIBER_DOC = ("\\documentclass{article}\\usepackage[backend=biber]{biblatex}\\addbibresource{refs.bib}\n"
             "\\begin{document}Hello \\cite{k}.\\printbibliography\\end{document}\n")


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("mode,doc,tool", [
    ("auto", BIBTEX_DOC, "BibTeX"), ("auto", BIBER_DOC, "biber"), ("always", BIBTEX_DOC, "BibTeX"),
    ("always", BIBER_DOC, "biber"), ("none", BIBTEX_DOC, None), ("none", BIBER_DOC, None),
])
def test_bib_modes(build, project_with, conn, paths, engine, mode, doc, tool):
    project = project_with(files={"main.tex": doc, "refs.bib": GOOD_BIB})
    _, main = main_of(conn, paths, project)
    profile = create_profile(conn, main.id, name="P", engine=engine, bib_mode=mode)
    r, ps = build(project, profile_id=profile.id)
    if tool is None:  # no bibliography tool ran: no .blg, and the citation stays undefined
        assert blg_of(r) is None and r.status == "succeeded_with_warnings", (r.status, [p.category for p in ps])
        assert any(p.category == "undefined_citation" for p in ps)
    else:
        assert r.status == "succeeded", (r.status, [(p.category, p.message) for p in ps])
        assert tool.lower() in blg_of(r).lower()


def test_magic_comments_with_profiles(build, project_with, conn, paths):
    project = project_with(files={
        "main.tex": "% !TEX program = xelatex\n\\documentclass{article}\\begin{document}\\input{chapters/one}\\end{document}\n",
        "chapters/one.tex": "% !TEX root = ../main.tex\nChapter one.\n"})
    proj, main = main_of(conn, paths, project)
    auto, _ = build(project)  # the Default profile is Automatic: the comment decides
    assert auto.engine == "xelatex" and log_of(auto).startswith("This is XeTeX")
    fixed = create_profile(conn, main.id, name="Fixed", engine="pdflatex")
    r, _ = build(project, profile_id=fixed.id)  # a fixed engine wins over the comment
    assert r.engine == "pdflatex" and log_of(r).startswith("This is pdfTeX")
    select_profile(conn, proj.id, fixed.id)
    r, _ = build(project, root="chapters/one.tex")  # % !TEX root: main.tex, with its last profile
    assert (r.root, r.profile_id, r.engine) == ("main.tex", fixed.id, "pdflatex")
    assert [m.rel_path for m in list_main_files(conn, proj.id)] == ["main.tex"]


# ---- build_inputs ----------------------------------------------------------------------------

def _inputs(paths, build_id):
    c = connect(paths.db_file)
    try:
        return {r["rel_path"] for r in c.execute("SELECT rel_path FROM build_inputs WHERE build_id = ?", (build_id,))}
    finally:
        c.close()


def test_successful_build_saves_inputs(build, project_with, paths):
    """A computed name (\\chapterdir/x) is in the .fls but cannot be found by reading the source."""
    from studio.analysis.deps import static_inputs
    project = project_with(
        body="\\def\\chapterdir{chapters}\\input{\\chapterdir/x}", files={"chapters/x.tex": "Computed.\n"})
    r, ps = build(project)
    assert r.status == "succeeded", (r.status, [(p.category, p.message) for p in ps])
    got = _inputs(paths, r.id)
    assert {"main.tex", "chapters/x.tex"} <= got
    assert "chapters/x.tex" not in static_inputs(project, "main.tex")


def test_inputs_survive_clean(client, project_with):
    project = project_with(body="\\input{extra}", files={"extra.tex": "E.\n", "unused.txt": "u\n"})
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    bid = client.post(f"/api/v1/projects/{p['id']}/builds").json()["build_id"]
    end = time.monotonic() + BUILD_WAIT_S
    while client.get(f"/api/v1/builds/{bid}").json()["status"] not in TERMINAL:
        assert time.monotonic() < end, "the build did not finish"
        time.sleep(0.2)
    assert client.get(f"/api/v1/builds/{bid}").json()["status"] == "succeeded"
    url = f"/api/v1/projects/{p['id']}/analysis/dependencies"
    before = client.get(url).json()
    assert before["unused"] == ["unused.txt"] and before["estimated_for"] == [] and len(before["last_builds"]) == 1
    assert client.post(f"/api/v1/projects/{p['id']}/clean").status_code == 204
    assert client.get(url).json() == before


def test_failed_build_saves_no_inputs(build, project_with, paths):
    r, ps = build(project_with(error_in="main.tex", line=4))
    assert r.status == "failed" and _inputs(paths, r.id) == set()


@pytest.mark.parametrize("name", ["Réport", "日本"])
def test_non_ansi_project_maps_every_input_through_the_link(build, project_with, paths, name):
    """Review focus 5: the build runs through an ASCII junction; its .fls paths map back to the project."""
    project = project_with(name=name, root="src/main.tex", body="\\input{shared}\\input{loc}",
                           files={"shared.tex": "S.\n", "src/loc.tex": "L.\n"})
    r, ps = build(project)
    assert r.status == "succeeded", (r.status, [(p.category, p.message) for p in ps])
    assert {"src/main.tex", "shared.tex", "src/loc.tex"} <= _inputs(paths, r.id)
