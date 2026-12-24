import os
import subprocess
import threading
import time
from pathlib import Path

import pytest
from conftest import raise_

from studio.build.command import TOOLS
from studio.build.manager import (
    BuildManager, _aux_has_bibdata, _pdf_is_locked, _unreachable_advice, project_relative_file,
)
from studio.build.outputs import MARKER, output_dir_for
from studio.analysis.roots import read_prefix as prefix_reader
from studio.build.runner import RunOutcome
from studio.build.store import get_build, get_problems
from studio.db import connect
from studio.diagnostics.problems import Problem
from studio.build.profile import Snapshot
from studio.errors import (
    InvalidEngine, InvalidRequest, NoRootFile, NotFound, OutputNotOwned, PathOutsideProject, PathTooLong, ProjectShadowsTool,
    RootNameUnsupported, TexNotFound,
)
from studio.projects.profiles import (
    create_profile, delete_profile, get_profile, list_main_files, remove_main_file, select_profile, update_profile,
)
from studio.projects.registry import get_project, open_project, update_project
from studio.projects.settings import update_settings

DOC = "\\documentclass{article}\\begin{document}Hello\\end{document}\n"
CLEAN_LOG = "This is pdfTeX\nOutput written on main.pdf (1 page).\n"
ERROR_LOG = "main.tex:3: Undefined control sequence.\nl.3 \\x\n"
TERMINAL = {"succeeded", "succeeded_with_warnings", "failed", "cancelled", "timed_out"}
FINISHED_KEYS = {"build_id", "project_id", "status", "failure_code", "error_count", "warning_count",
                 "pdf_url", "duration_ms"}


class FakeHub:
    def __init__(self):
        self.events = []
        self.raises = False
        self.delay = {}  # event type -> seconds to stall before the event is recorded

    def publish(self, type, payload):
        if self.raises:
            raise RuntimeError("hub down")
        time.sleep(self.delay.get(type, 0))
        self.events.append((type, payload))

    def of(self, build_id, type=None):
        return [(t, p) for t, p in list(self.events)
                if p.get("build_id") == build_id and (type is None or t == type)]


class FakeRunner:
    """Stands in for run_build: writes <job>.log and <job>.pdf into cmd.out_dir."""

    def __init__(self):
        self.log = CLEAN_LOG
        self.log_bytes = None
        self.write_log = True
        self.log_as_dir = False  # a log that exists but cannot be read
        self.blg = None
        self.blg_as_dir = False
        self.fdb = None  # text of <job>.fdb_latexmk; None writes none
        self.bcf = None  # text of <job>.bcf this run writes (a biblatex document does, every run)
        self.aux = None  # text of <job>.aux this run writes
        self.write_pdf = True
        self.exit_code = 0
        self.outcome = None
        self.raises = None
        self.block = False
        self.sleep = 0
        self.lines = []
        self.calls = []

    def __call__(self, cmd, timeout_s, memory_mb, on_output, cancel):
        self.calls.append((cmd, timeout_s, memory_mb))
        if self.raises:
            raise self.raises
        while self.block:
            if cancel.is_set():
                return RunOutcome("cancelled", None)
            time.sleep(0.01)
        time.sleep(self.sleep)
        if cancel.is_set():
            return RunOutcome("cancelled", None)
        for line in self.lines:
            on_output(line)
        if self.log_as_dir:
            (cmd.out_dir / f"{cmd.job_name}.log").mkdir(exist_ok=True)
        elif self.write_log:
            (cmd.out_dir / f"{cmd.job_name}.log").write_bytes(
                self.log_bytes if self.log_bytes is not None else self.log.encode())
        if self.blg_as_dir:
            (cmd.out_dir / f"{cmd.job_name}.blg").mkdir(exist_ok=True)
        elif self.blg is not None:
            (cmd.out_dir / f"{cmd.job_name}.blg").write_text(self.blg)
        if self.fdb is not None:
            (cmd.out_dir / f"{cmd.job_name}.fdb_latexmk").write_text(self.fdb)
        if self.bcf is not None:
            (cmd.out_dir / f"{cmd.job_name}.bcf").write_text(self.bcf)
        if self.aux is not None:
            (cmd.out_dir / f"{cmd.job_name}.aux").write_text(self.aux)
        if self.write_pdf:
            try:
                (cmd.out_dir / f"{cmd.job_name}.pdf").write_bytes(b"%PDF-1.5 fake %%EOF")
            except PermissionError:
                pass  # a locked old PDF: latexmk could not replace it either
        return self.outcome or RunOutcome("exited", self.exit_code)


@pytest.fixture
def fake():
    return FakeRunner()


class FakeTree:
    """Stands in for the kpsewhich lookup of bibliography names: these names are in the TeX tree."""

    def __init__(self):
        self.names = {"plain.bst", "zz_tree.bib"}
        self.looked_up = []

    def __call__(self, name, kpsewhich, env):
        self.looked_up.append(name)
        return name in self.names


@pytest.fixture
def tree(monkeypatch):
    t = FakeTree()
    monkeypatch.setattr("studio.build.manager.in_tex_tree", t)
    return t


class FakeSetting:
    """Stands in for the read of MiKTeX's auto-install setting; `order` shows when it was read."""

    def __init__(self):
        self.value = "never"
        self.reads = 0

    def __call__(self, bin_dir=None):
        self.reads += 1
        return self.value


@pytest.fixture
def setting(monkeypatch):
    s = FakeSetting()
    monkeypatch.setattr("studio.build.manager.auto_install_setting", s)
    return s


@pytest.fixture
def mgr(paths, fake, tree, setting, monkeypatch, tmp_path_factory):
    monkeypatch.setattr("studio.build.manager.require_tex", lambda *a, **k: None)
    tools = tmp_path_factory.mktemp("tools")  # stand-ins for the tool lookup: the fake runner starts none
    for name in TOOLS:
        (tools / f"{name}.exe").write_bytes(b"")
    monkeypatch.setenv("PATH", f"{tools};{os.environ.get('PATH', '')}")
    m = BuildManager(paths, FakeHub(), runner=fake)
    m.start()
    yield m
    m.stop()


def _project(conn, paths, tmp_path, name, text=DOC):
    folder = tmp_path / name
    folder.mkdir()
    if text is not None:
        (folder / "main.tex").write_text(text)
    return open_project(conn, paths, folder, confirm_no_tex=text is None)


@pytest.fixture
def proj(conn, paths, tmp_path):
    return _project(conn, paths, tmp_path, "proj")


@pytest.fixture
def other_proj(conn, paths, tmp_path):
    return _project(conn, paths, tmp_path, "other")


@pytest.fixture
def blank_proj(conn, paths, tmp_path):
    return _project(conn, paths, tmp_path, "blank", text=None)


def get(mgr, build_id):
    c = connect(mgr.paths.db_file)
    try:
        return get_build(c, build_id)
    finally:
        c.close()


def problems(mgr, build_id):
    c = connect(mgr.paths.db_file)
    try:
        return get_problems(c, build_id)
    finally:
        c.close()


def wait_status(mgr, build_id, status, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        row = get(mgr, build_id)
        if row.status == status:
            return row
        time.sleep(0.01)
    raise AssertionError(f"build stayed {get(mgr, build_id).status}, wanted {status}")


def wait_finished(mgr, build_id, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        row = get(mgr, build_id)
        if row.status in TERMINAL:
            return row
        time.sleep(0.01)
    raise AssertionError(f"build never finished, status {get(mgr, build_id).status}")


def wait_event(mgr, build_id, type="build.finished", timeout=10):
    """The event is published after the row is committed, so a test that reads events waits for it."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        found = mgr.hub.of(build_id, type)
        if found:
            return found[-1][1]
        time.sleep(0.01)
    raise AssertionError(f"no {type} event for {build_id}")


def run(mgr, proj, root=None, engine=None):
    b = mgr.request_build(proj.id, root, engine)
    row = wait_finished(mgr, b)
    wait_event(mgr, b)
    return row


def write(proj, rel, text):
    p = Path(proj.path) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def out_dir(mgr, proj, root="main.tex"):
    """The build folder of the main file's last-used profile."""
    c = connect(mgr.paths.db_file)
    try:
        profile_id = next(m.last_profile_id for m in list_main_files(c, proj.id) if m.rel_path == root)
    finally:
        c.close()
    return output_dir_for(mgr.paths.output_root, proj.output_slug, root, profile_id)


# ---- the brief's tests -----------------------------------------------------------------------

def test_success_flow_events_and_preview(mgr, proj):
    b = mgr.request_build(proj.id, None, None)
    row = wait_finished(mgr, b)
    wait_event(mgr, b)  # the event follows the commit
    assert row.status == "succeeded" and Path(row.pdf_preview_path).read_bytes().startswith(b"%PDF")
    assert [e[0] for e in mgr.hub.events if e[0].startswith("build.") and e[0] not in ("build.output", "build.pass")] == ["build.queued", "build.started", "build.finished"]


def test_output_and_pass_events(mgr, proj, fake):
    fake.lines = ["hello\n", "Run number 2 of rule 'pdflatex'\n"]
    run(mgr, proj)
    assert any(e[0] == "build.pass" and e[1]["tool"] == "pdflatex" and e[1]["pass"] == 2 for e in mgr.hub.events)
    assert "hello" in "".join(e[1]["chunk"] for e in mgr.hub.events if e[0] == "build.output")


def test_output_is_batched_and_the_last_lines_are_flushed(mgr, proj, fake):
    fake.lines = [f"line {i}\n" for i in range(300)]
    b = mgr.request_build(proj.id, None, None)
    wait_event(mgr, b)
    chunks = [p["chunk"] for _, p in mgr.hub.of(b, "build.output")]
    assert "".join(chunks) == "".join(fake.lines)  # nothing lost, the tail included
    assert len(chunks) <= 5  # 300 lines in a few ms: batched, not one event per line


def test_result_ignores_exit_code_zero_with_unresolved_citation(mgr, proj, fake):
    fake.log = "LaTeX Warning: Citation `k' on page 1 undefined on input line 4.\n"
    fake.exit_code = 0
    b = mgr.request_build(proj.id, None, None)
    row = wait_finished(mgr, b)
    assert row.status == "succeeded_with_warnings"
    assert (row.error_count, row.warning_count) == (0, 1)
    assert Path(row.pdf_preview_path).read_bytes().startswith(b"%PDF")  # a preview with warnings too
    done = wait_event(mgr, b)
    assert (done["status"], done["error_count"], done["warning_count"]) == ("succeeded_with_warnings", 0, 1)


def test_failed_build_keeps_previous_preview_and_stores_none(mgr, proj, fake):
    good = wait_finished(mgr, mgr.request_build(proj.id, None, None))
    fake.log = ERROR_LOG
    bad = wait_finished(mgr, mgr.request_build(proj.id, None, None))
    assert bad.status == "failed" and bad.pdf_preview_path is None and Path(good.pdf_preview_path).exists()


def test_second_request_cancels_the_running_build(mgr, proj, fake):
    fake.block = True
    first = mgr.request_build(proj.id, None, None)
    wait_status(mgr, first, "running")
    second = mgr.request_build(proj.id, None, None)  # sets the first build's cancel before it returns
    fake.block = False
    assert wait_finished(mgr, first).status == "cancelled"
    assert wait_finished(mgr, second).status == "succeeded"


def test_queued_request_is_replaced(mgr, proj, other_proj, fake):
    fake.block = True
    running = mgr.request_build(other_proj.id, None, None)
    wait_status(mgr, running, "running")
    a = mgr.request_build(proj.id, None, None)
    b = mgr.request_build(proj.id, None, None)
    assert get(mgr, a).status == "cancelled" and get(mgr, b).status == "queued"
    done = wait_event(mgr, a)  # a replaced build still gets its build.finished
    assert done["status"] == "cancelled" and set(done) == FINISHED_KEYS and done["pdf_url"] is None
    fake.block = False
    assert wait_finished(mgr, b).status == "succeeded"


def test_cancel_finished_build_is_a_noop(mgr, proj):
    b = mgr.request_build(proj.id, None, None)
    wait_finished(mgr, b)
    mgr.cancel(b)
    assert get(mgr, b).status == "succeeded"


def test_cancel_stops_a_running_build(mgr, proj, fake):
    fake.block = True
    b = mgr.request_build(proj.id, None, None)
    wait_status(mgr, b, "running")
    mgr.cancel(b)
    assert wait_finished(mgr, b).status == "cancelled"


def test_cancel_removes_a_queued_build_and_reports_it(mgr, proj, other_proj, fake):
    fake.block = True
    running = mgr.request_build(other_proj.id, None, None)
    wait_status(mgr, running, "running")
    queued = mgr.request_build(proj.id, None, None)
    mgr.cancel(queued)
    assert get(mgr, queued).status == "cancelled"
    assert wait_event(mgr, queued)["status"] == "cancelled"
    fake.block = False
    wait_finished(mgr, running)
    time.sleep(0.2)
    assert get(mgr, queued).status == "cancelled" and len(fake.calls) == 1  # it never ran


def test_cancel_project_cancels_running_and_queued(mgr, proj, other_proj, fake):
    fake.block = True
    other = mgr.request_build(other_proj.id, None, None)
    wait_status(mgr, other, "running")
    queued = mgr.request_build(proj.id, None, None)
    mgr.cancel_project(proj.id)
    assert get(mgr, queued).status == "cancelled"
    assert get(mgr, other).status == "running"  # another project is left alone
    mgr.cancel_project(other_proj.id)
    assert wait_finished(mgr, other).status == "cancelled"


def test_root_file_name_outside_the_ansi_code_page_is_refused_before_any_build(mgr, conn, paths, tmp_path, fake):
    # Perl (latexmk) turns such a name in argv into "?", so no log would be written [T].
    folder = tmp_path / "jp"
    folder.mkdir()
    (folder / "論文.tex").write_text(DOC)
    p = open_project(conn, paths, folder)
    with pytest.raises(RootNameUnsupported) as e:
        mgr.request_build(p.id, "論文.tex", None)
    assert e.value.code == "root_name_unsupported" and e.value.status == 400
    assert conn.execute("SELECT COUNT(*) FROM builds").fetchone()[0] == 0 and fake.calls == []


# latexmk reads a name starting with "-" as an option [T: "-pdflatex=payload.bat & x.tex" ran payload.bat],
# and refuses $ % ~ \ in a TeX file name (latexmk.pl, $illegal_in_texname).
OPTION_OR_ILLEGAL = ["-pdflatex=payload.bat & x.tex", "-norc.tex", "-pvc.tex", "--help.tex", "50%.tex",
                     "x%O.tex", "%PATH%.tex", "a$b.tex", "a~1.tex", "-sub/main.tex", "ok/-deeper/main.tex"]


@pytest.mark.parametrize("name", OPTION_OR_ILLEGAL)
def test_root_names_latexmk_would_misread_are_refused_before_any_build(mgr, conn, paths, tmp_path, fake, name):
    folder = tmp_path / "names"
    (folder / name).parent.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(DOC)
    p = open_project(conn, paths, folder)
    assert p.default_root is None  # root detection skips a name the build would refuse
    with pytest.raises(RootNameUnsupported) as e:
        mgr.request_build(p.id, name, None)
    assert e.value.code == "root_name_unsupported" and e.value.detail == {"root": name}
    update_project(conn, p.id, default_root=name)  # a saved default root is still refused at build
    with pytest.raises(RootNameUnsupported):
        mgr.request_build(p.id, None, None)
    assert conn.execute("SELECT COUNT(*) FROM builds").fetchone()[0] == 0 and fake.calls == []


@pytest.mark.parametrize("name", OPTION_OR_ILLEGAL)
def test_build_command_refuses_the_same_root_names(tmp_path, name):
    from studio.build.command import build_command
    with pytest.raises(RootNameUnsupported):
        build_command(tmp_path / "p", name, "pdflatex", "restricted", tmp_path / "out")


def test_no_root_and_bad_engine_are_refused_synchronously(mgr, blank_proj, proj):
    with pytest.raises(NoRootFile):
        mgr.request_build(blank_proj.id, None, None)
    with pytest.raises(InvalidEngine):
        mgr.request_build(proj.id, None, "tectonic")


def test_missing_and_non_file_roots_are_refused(mgr, proj):
    (Path(proj.path) / "sub").mkdir()
    with pytest.raises(NotFound):
        mgr.request_build(proj.id, "nothere.tex", None)
    with pytest.raises(NotFound):
        mgr.request_build(proj.id, "sub", None)


def test_manual_root_reached_through_a_junction_is_refused(mgr, proj, tmp_path):
    outside = tmp_path / "outside"; outside.mkdir()
    (outside / "x.tex").write_text(DOC)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(Path(proj.path) / "link"), str(outside)],
                   check=True, capture_output=True)
    with pytest.raises(PathOutsideProject):
        mgr.request_build(proj.id, "link/x.tex", None)


def test_require_tex_is_checked_before_a_build_is_queued(mgr, proj, monkeypatch):
    seen = []
    monkeypatch.setattr("studio.build.manager.require_tex", lambda *a, **k: seen.append(a))
    run(mgr, proj)
    assert len(seen) == 1
    monkeypatch.setattr("studio.build.manager.require_tex", raise_(TexNotFound("no tex", {"missing": ["latexmk"]})))
    with pytest.raises(TexNotFound):
        mgr.request_build(proj.id, None, None)
    c = connect(mgr.paths.db_file)
    try:
        assert c.execute("SELECT COUNT(*) FROM builds").fetchone()[0] == 1  # no row for the refused request
    finally:
        c.close()


def test_the_engine_is_passed_to_require_tex(mgr, proj, monkeypatch):
    seen = []
    monkeypatch.setattr("studio.build.manager.require_tex", lambda *a, **k: seen.append((a, k)))
    run(mgr, proj, engine="lualatex")
    (a, k), = seen
    assert "lualatex" in (*a, *k.values())


def test_a_missing_engine_tool_is_named_and_no_build_is_queued(mgr, proj, monkeypatch):
    from studio.tex.env import require_tex as real
    monkeypatch.setattr("studio.build.manager.require_tex", real)
    monkeypatch.setattr("studio.tex.env.shutil.which",
                        lambda name, path=None: None if name == "xelatex" else "C:/tex/" + name + ".exe")
    with pytest.raises(TexNotFound) as e:
        mgr.request_build(proj.id, None, "xelatex")
    assert e.value.detail == {"missing": ["xelatex"]}
    assert run(mgr, proj, engine="pdflatex").status == "succeeded"  # the other engines are untouched
    c = connect(mgr.paths.db_file)
    try:
        assert c.execute("SELECT COUNT(*) FROM builds").fetchone()[0] == 1
    finally:
        c.close()


def test_request_returns_immediately_even_while_another_build_runs(mgr, proj, other_proj, fake):
    fake.block = True
    first = mgr.request_build(other_proj.id, None, None)
    wait_status(mgr, first, "running")
    t = time.monotonic()
    mgr.request_build(proj.id, None, None)
    assert time.monotonic() - t < 1.0


# ---- what the request chooses ----------------------------------------------------------------

def test_engine_argument_and_settings_default(mgr, proj, fake, conn, paths):
    row = run(mgr, proj)  # default pdflatex
    assert row.engine == "pdflatex" and fake.calls[-1][0].argv[1] == "-pdf"
    row = run(mgr, proj, engine="xelatex")
    assert row.engine == "xelatex" and fake.calls[-1][0].argv[1] == "-xelatex"
    update_settings(conn, paths, {"compile.default_engine": "lualatex"}, proj.id)
    row = run(mgr, proj)
    assert row.engine == "lualatex" and fake.calls[-1][0].argv[1] == "-lualatex"


def test_root_argument_beats_the_default_root(mgr, proj, fake):
    write(proj, "other.tex", DOC)
    row = run(mgr, proj, root="other.tex")
    assert row.root == "other.tex" and fake.calls[-1][0].argv[-1] == "other.tex"
    assert run(mgr, proj).root == "main.tex"


def test_trust_level_reaches_the_command(mgr, proj, fake, conn):
    run(mgr, proj)
    argv = fake.calls[-1][0].argv
    assert "-norc" in argv and any("--disable-write18" in a for a in argv)
    update_project(conn, proj.id, trust="trusted_shell")
    run(mgr, proj)
    argv = fake.calls[-1][0].argv
    assert "-norc" not in argv and any("--enable-write18" in a for a in argv)


def test_limits_come_from_the_project_settings(mgr, proj, fake, conn, paths):
    update_settings(conn, paths, {"compile.timeout_s": 33, "compile.memory_mb": 1777}, proj.id)
    run(mgr, proj)
    assert fake.calls[-1][1:] == (33, 1777)


def test_output_folder_is_prepared_and_owned(mgr, proj, fake):
    run(mgr, proj)
    assert (out_dir(mgr, proj) / MARKER).read_text() == "main\tpdflatex\n"  # the engine of each job
    run(mgr, proj, engine="xelatex")
    assert (out_dir(mgr, proj) / MARKER).read_text() == "main\txelatex\n"


def test_a_foreign_output_folder_is_refused(mgr, proj):
    d = out_dir(mgr, proj)
    d.mkdir(parents=True)
    (d / "someone-elses.txt").write_text("keep")
    row = run(mgr, proj)
    assert (row.status, row.failure_code) == ("failed", OutputNotOwned.code)
    assert (d / "someone-elses.txt").read_text() == "keep"


# ---- classification and failures -------------------------------------------------------------

def test_timeout_and_memory_outcomes(mgr, proj, fake):
    fake.outcome = RunOutcome("timeout", None)
    assert wait_finished(mgr, mgr.request_build(proj.id, None, None)).status == "timed_out"
    fake.outcome = RunOutcome("memory", 1)
    r = wait_finished(mgr, mgr.request_build(proj.id, None, None))
    assert (r.status, r.failure_code) == ("failed", "memory_limit")


@pytest.mark.parametrize("exc", [RuntimeError("x"), OSError("cannot start")])
def test_runner_exception_fails_the_build_and_keeps_the_worker(mgr, proj, fake, exc):
    fake.raises = exc
    b = mgr.request_build(proj.id, None, None)
    r = wait_finished(mgr, b)
    assert (r.status, r.failure_code) == ("failed", "infrastructure_error")
    done = wait_event(mgr, b)
    assert done["status"] == "failed" and set(done) == FINISHED_KEYS and done["pdf_url"] is None
    fake.raises = None
    assert wait_finished(mgr, mgr.request_build(proj.id, None, None)).status == "succeeded"


def test_parser_exception_fails_the_build_and_keeps_the_worker(mgr, proj, monkeypatch):
    from studio.build import manager
    real, calls = manager.parse_log, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("parser bug")
        return real(*a, **k)

    monkeypatch.setattr("studio.build.manager.parse_log", flaky)
    r = run(mgr, proj)
    assert (r.status, r.failure_code) == ("failed", "infrastructure_error")
    assert run(mgr, proj).status == "succeeded"


def test_store_exception_fails_the_build_and_keeps_the_worker(mgr, proj, monkeypatch):
    from studio.build import manager
    real, calls = manager.save_problems, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("db")
        return real(*a, **k)

    monkeypatch.setattr("studio.build.manager.save_problems", flaky)
    r = run(mgr, proj)
    assert (r.status, r.failure_code) == ("failed", "infrastructure_error")
    assert run(mgr, proj).status == "succeeded"


def test_hub_exception_does_not_stop_the_build(mgr, proj):
    mgr.hub.raises = True
    assert wait_finished(mgr, mgr.request_build(proj.id, None, None)).status == "succeeded"
    mgr.hub.raises = False
    assert run(mgr, proj).status == "succeeded"


def test_preview_copy_failure_still_saves_the_problems(mgr, proj, fake, monkeypatch):
    fake.log = "LaTeX Warning: Citation `k' on page 1 undefined on input line 4.\n"
    monkeypatch.setattr("studio.build.manager.shutil.copyfile", raise_(OSError("disk full")))
    r = run(mgr, proj)
    assert (r.status, r.failure_code) == ("failed", "infrastructure_error")
    assert [p.category for p in problems(mgr, r.id)] == ["undefined_citation"]


def test_prune_runs_after_each_build_and_its_failure_is_harmless(mgr, proj, monkeypatch):
    seen = []
    monkeypatch.setattr("studio.build.manager.prune_builds", lambda conn, paths, pid: seen.append(pid))
    run(mgr, proj)
    end = time.monotonic() + 5
    while not seen and time.monotonic() < end:  # prune runs after build.finished
        time.sleep(0.01)
    assert seen == [proj.id]
    monkeypatch.setattr("studio.build.manager.prune_builds", raise_(RuntimeError("prune")))
    assert run(mgr, proj).status == "succeeded"
    assert run(mgr, proj).status == "succeeded"  # the worker is alive


def test_busy_projects_names_the_running_and_queued_ones(mgr, proj, other_proj, fake):
    assert mgr.busy_projects() == set()
    fake.block = True
    first = mgr.request_build(proj.id, None, None)
    wait_status(mgr, first, "running")
    mgr.request_build(other_proj.id, None, None)
    assert mgr.busy_projects() == {proj.id, other_proj.id}
    fake.block = False


def test_after_build_runs_once_the_build_is_over_and_its_failure_is_harmless(mgr, proj):
    calls = []
    mgr.after_build = lambda pid: (calls.append((pid, mgr.busy_projects())), 1 / 0)
    assert run(mgr, proj).status == "succeeded"
    _wait_calls(calls, 1)
    assert calls == [(proj.id, set())]  # names the project that built; the build no longer counts as running
    assert run(mgr, proj).status == "succeeded"  # the worker is alive


def _wait_calls(calls, n):
    end = time.monotonic() + 5
    while len(calls) < n and time.monotonic() < end:
        time.sleep(0.01)


def test_after_build_runs_after_a_failed_a_cancelled_and_a_crashed_build(mgr, proj, fake):
    calls = []
    mgr.after_build = lambda pid: calls.append(pid)
    fake.raises = RuntimeError("runner")  # the worker's exception path
    assert run(mgr, proj).status == "failed"
    _wait_calls(calls, 1)
    fake.raises = None
    fake.block = True  # cancelled while running
    b = mgr.request_build(proj.id, None, None)
    wait_status(mgr, b, "running")
    mgr.cancel(b)
    wait_finished(mgr, b)
    fake.block = False
    _wait_calls(calls, 2)
    fake.outcome = RunOutcome("timeout", None)  # timed out
    assert run(mgr, proj).status == "timed_out"
    _wait_calls(calls, 3)
    assert calls == [proj.id] * 3


def test_path_limit_failure_is_reported_on_the_build(mgr, proj, monkeypatch):
    monkeypatch.setattr("studio.build.manager.check_path_limits", raise_(PathTooLong("x")))
    r = wait_finished(mgr, mgr.request_build(proj.id, None, None))
    assert (r.status, r.failure_code) == ("failed", "path_too_long")


def test_no_build_folder_fails_the_build_and_runs_nothing(mgr, proj, fake):
    import dataclasses
    mgr.paths = dataclasses.replace(mgr.paths, output_root=None, build_root_reason="not yours")
    r = wait_finished(mgr, mgr.request_build(proj.id, None, None))
    assert (r.status, r.failure_code) == ("failed", "build_folder_unset")
    assert fake.calls == []


def test_exit_code_and_reason_are_recorded(mgr, proj, fake):
    fake.exit_code = 12
    fake.log = ERROR_LOG
    r = run(mgr, proj)
    assert (r.status, r.exit_code) == ("failed", 12)
    assert not any(p.category == "tool_exit" for p in problems(mgr, r.id))  # the error explains it


def test_nonzero_exit_with_no_error_is_a_warning_not_a_failure(mgr, proj, fake):
    fake.exit_code = 12
    r = run(mgr, proj)
    ps = problems(mgr, r.id)
    assert r.status == "succeeded_with_warnings" and r.exit_code == 12
    assert [(p.severity, p.category) for p in ps] == [("warning", "tool_exit")] and "12" in ps[0].message


def test_zero_exit_adds_no_tool_exit_warning(mgr, proj):
    assert problems(mgr, run(mgr, proj).id) == []


def test_runner_gets_settings_limits(mgr, proj, fake):
    run(mgr, proj)
    cmd, timeout_s, memory_mb = fake.calls[0]
    assert (timeout_s, memory_mb) == (120, 4096) and cmd.job_name == "main"


# ---- bibliography ----------------------------------------------------------------------------

def test_a_missing_bib_file_stops_the_build_before_the_compile(mgr, proj, fake, tree):
    # Biber starts kpsewhich without an installer-off flag [T], so no name that is in neither the project
    # nor the TeX tree may reach a compile.
    (Path(proj.path) / "main.tex").write_text("\\documentclass{article}\\begin{document}\\bibliography{zz_nope}\\end{document}")
    b = mgr.request_build(proj.id, None, None)
    row = wait_finished(mgr, b)
    assert row.status == "failed" and row.error_count == 1 and fake.calls == []
    assert [(p.severity, p.category, p.file, p.detail) for p in problems(mgr, b)] == [
        ("error", "missing_bib", "main.tex", {"file": "zz_nope.bib"})]
    assert tree.looked_up == ["zz_nope.bib"]  # one lookup per name, after the project


def test_a_missing_bib_with_a_supplied_bbl_is_only_a_warning(mgr, proj, fake, tree):
    # Sources shipped with their .bbl and without the .bib build from the .bbl; latexmk starts neither
    # BibTeX nor Biber while a .bib is missing [T], so nothing looks the name up with the installer on.
    write(proj, "main.tex", "\\documentclass{article}\\begin{document}\\bibliography{zz_nope}\\end{document}")
    write(proj, "main.bbl", "\\begin{thebibliography}{1}\\end{thebibliography}")
    r = run(mgr, proj)
    assert r.status == "succeeded_with_warnings" and len(fake.calls) == 1
    assert [(p.severity, p.category) for p in problems(mgr, r.id)] == [("warning", "missing_bib")]


def test_present_bib_file_does_not_warn(mgr, proj, tree):
    (Path(proj.path) / "refs.bib").write_text("@book{k, author={A B}, title={T}, publisher={P}, year={2020}}\n")
    (Path(proj.path) / "main.tex").write_text("\\documentclass{article}\\begin{document}\\bibliography{refs}\\end{document}")
    assert run(mgr, proj).status == "succeeded"
    assert tree.looked_up == []  # found in the project: no lookup


def test_a_bib_in_the_tex_tree_is_not_missing(mgr, proj, tree):
    write(proj, "main.tex", "\\documentclass{article}\\begin{document}\\bibliography{zz_tree}"
                            "\\addbibresource{zz_tree.bib}\\end{document}")
    assert run(mgr, proj).status == "succeeded" and tree.looked_up == ["zz_tree.bib"]  # once per name


def test_a_bib_written_by_the_document_or_left_in_the_output_folder_is_not_missing(mgr, proj, tree):
    write(proj, "main.tex", "\\documentclass{article}\\begin{filecontents*}[overwrite]{zz_gen.bib}@book{k}"
                            "\\end{filecontents*}\\begin{document}\\bibliography{zz_gen,zz_old}\\end{document}")
    out = out_dir(mgr, proj)
    out.mkdir(parents=True)
    (out / "zz_old.bib").write_text("@book{k}")
    (out / MARKER).write_text("pdflatex")
    assert run(mgr, proj).status == "succeeded" and tree.looked_up == []


def test_a_missing_bibliography_style_is_an_installable_missing_package(mgr, proj, fake, tree):
    write(proj, "main.tex", "\\documentclass{article}\\begin{document}\\bibliographystyle{zz_style}"
                            "\\bibliography{refs}\\end{document}")
    write(proj, "refs.bib", "@book{k}")
    r = run(mgr, proj)
    assert r.status == "failed" and fake.calls == []
    assert [(p.severity, p.category, p.detail) for p in problems(mgr, r.id)] == [
        ("error", "missing_package", {"file": "zz_style.bst"})]
    write(proj, "main.tex", "\\documentclass{article}\\begin{document}\\bibliographystyle{plain}"
                            "\\bibliography{refs}\\end{document}")
    assert run(mgr, proj).status == "succeeded"
    write(proj, "zz_style.bst", "")  # a style next to the root is found there
    write(proj, "main.tex", "\\documentclass{article}\\begin{document}\\bibliographystyle{zz_style}"
                            "\\bibliography{refs}\\end{document}")
    assert run(mgr, proj).status == "succeeded"


def test_bib_is_looked_up_next_to_the_root_file_not_in_the_project_root(mgr, proj, tree):
    write(proj, "src/main.tex", "\\documentclass{article}\\begin{document}\\bibliography{refs}\\end{document}")
    write(proj, "refs.bib", "@book{k}")  # at the project root, where latexmk will not look
    r = run(mgr, proj, root="src/main.tex")
    assert [(p.category, p.file) for p in problems(mgr, r.id)] == [("missing_bib", "src/main.tex")]
    write(proj, "src/refs.bib", "@book{k}")
    assert run(mgr, proj, root="src/main.tex").status == "succeeded"


def test_bib_lookups_are_bounded(mgr, proj, fake, tree):
    names = ",".join(f"zz_n{i}" for i in range(100))
    write(proj, "main.tex", f"\\documentclass{{article}}\\begin{{document}}\\bibliography{{{names}}}\\end{{document}}")
    r = run(mgr, proj)
    assert r.status == "failed" and fake.calls == [] and len(tree.looked_up) <= 32


# ---- programs in the project folder ----------------------------------------------------------

@pytest.mark.parametrize("name", ["pdflatex.exe", "XeLaTeX.EXE", "lualatex.com", "xdvipdfmx.exe", "biber.exe",
                                  "bibtex.exe", "makeindex.exe", "kpsewhich.exe", "perl.exe", "latexmk.exe",
                                  "miktex.exe"])
@pytest.mark.parametrize("where", ["", "src/"])
def test_a_program_named_like_a_tex_tool_refuses_the_build(mgr, conn, proj, fake, name, where):
    # Windows runs a program from the working folder before PATH [T: a sentinel ran as each of these].
    write(proj, "src/main.tex", DOC)
    write(proj, where + name, "MZ")
    with pytest.raises(ProjectShadowsTool) as e:
        mgr.request_build(proj.id, "src/main.tex", None)
    assert e.value.code == "project_shadows_tool" and e.value.detail == {"file": where + name}
    assert conn.execute("SELECT COUNT(*) FROM builds").fetchone()[0] == 0 and fake.calls == []


def test_other_programs_and_tool_names_elsewhere_do_not_refuse(mgr, proj):
    write(proj, "tool.exe", "MZ")
    write(proj, "pdflatex.txt", "")
    write(proj, "other/pdflatex.exe", "MZ")  # neither the project root nor the root's folder
    (Path(proj.path) / "bibtex.exe.d").mkdir()
    assert run(mgr, proj).status == "succeeded"


def test_a_program_added_after_the_request_is_caught_before_the_compile(mgr, proj, other_proj, fake):
    fake.block = True
    first = mgr.request_build(other_proj.id, None, None)
    wait_status(mgr, first, "running")
    b = mgr.request_build(proj.id, None, None)
    write(proj, "biber.exe", "MZ")
    fake.block = False
    row = wait_finished(mgr, b)
    assert (row.status, row.failure_code) == ("failed", "project_shadows_tool")
    assert len(fake.calls) == 1  # only the first build compiled


def test_remote_and_macro_bib_names_do_not_warn(mgr, proj):
    write(proj, "main.tex", "\\documentclass{article}\\usepackage{biblatex}"
          "\\addbibresource[location=remote]{https://example.org/x.bib}"
          "\\bibliography{\\jobname}\\bibliography{#1}\\begin{document}\\end{document}")
    assert run(mgr, proj).status == "succeeded"


def test_bibtex_warning_gives_succeeded_with_warnings(mgr, proj, fake):
    fake.blg = "This is BibTeX, Version 0.99d\nWarning--empty author in k\n(There was 1 warning)\n"
    r = run(mgr, proj)
    assert r.status == "succeeded_with_warnings"


def test_clean_bibtex_log_succeeds(mgr, proj, fake):
    fake.blg = "This is BibTeX, Version 0.99d\nThe style file: plain.bst\nDatabase file #1: refs.bib\n"
    assert run(mgr, proj).status == "succeeded"


# ---- results of an earlier build never stand in for this one (review item 1) ----------------

def test_previous_pdf_file_survives_a_build_that_fails(mgr, proj, fake):
    assert run(mgr, proj).status == "succeeded"
    pdf = out_dir(mgr, proj) / "main.pdf"
    pdf.write_bytes(b"%PDF-1.5 the previous one")
    fake.write_pdf = False
    fake.log = ERROR_LOG
    assert run(mgr, proj).status == "failed"
    assert pdf.read_bytes() == b"%PDF-1.5 the previous one"


def test_previous_pdf_file_survives_a_cancelled_build(mgr, proj, fake):
    assert run(mgr, proj).status == "succeeded"
    pdf = out_dir(mgr, proj) / "main.pdf"
    fake.block = True
    b = mgr.request_build(proj.id, None, None)
    wait_status(mgr, b, "running")
    mgr.cancel(b)
    assert wait_finished(mgr, b).status == "cancelled"
    assert pdf.read_bytes() == b"%PDF-1.5 fake %%EOF"


def test_leftover_pdf_is_not_this_builds_pdf(mgr, proj, fake):
    """A build that writes nothing must not pass on the PDF of the build before it."""
    assert run(mgr, proj).status == "succeeded"
    fake.write_pdf = False
    r = run(mgr, proj)
    assert r.status == "failed" and r.pdf_preview_path is None
    assert any(p.category == "no_pdf" for p in problems(mgr, r.id))


def test_a_pdf_removed_during_the_build_does_not_count(mgr, proj, fake):
    assert run(mgr, proj).status == "succeeded"

    def deletes_the_pdf(cmd, *a):
        res = fake(cmd, *a)
        (cmd.out_dir / "main.pdf").unlink()
        return res

    mgr.runner = deletes_the_pdf
    r = run(mgr, proj)
    assert (r.status, r.failure_code, r.pdf_preview_path) == ("failed", None, None)
    assert any(p.category == "no_pdf" for p in problems(mgr, r.id))


def test_locked_old_pdf_is_not_this_builds_pdf(mgr, proj, fake, paths, share_lock):
    lock, release = share_lock
    assert run(mgr, proj).status == "succeeded"
    pdf = out_dir(mgr, proj) / "main.pdf"
    lock(pdf)  # a viewer holds the old PDF: it cannot be replaced
    r = run(mgr, proj)
    release()
    assert (r.status, r.failure_code, r.pdf_preview_path) == ("failed", None, None)
    assert any(p.category == "no_pdf" for p in problems(mgr, r.id))
    assert run(mgr, proj).status == "succeeded"  # released: the next build writes it again


def test_stale_log_is_not_read_as_this_builds_log(mgr, proj, fake):
    fake.log = ERROR_LOG
    assert run(mgr, proj).status == "failed"
    fake.log = CLEAN_LOG
    fake.write_log = False
    r = run(mgr, proj)
    assert r.status == "failed"
    assert [p.category for p in problems(mgr, r.id)] == ["log_unreadable"]


def test_blg_of_an_earlier_build_is_ignored(mgr, proj, fake):
    fake.blg = "This is BibTeX, Version 0.99d\nWarning--empty author in k\n"
    assert run(mgr, proj).status == "succeeded_with_warnings"
    fake.blg = None  # the document no longer uses a bibliography; the old .blg is still on disk
    assert (out_dir(mgr, proj) / "main.blg").exists()
    r = run(mgr, proj)
    assert r.status == "succeeded" and problems(mgr, r.id) == []


BIBTEX_RULE = '["bibtex main"] 1700000000 "main.aux" "main.bbl" "main" 1700000001 0\n'
BIBER_RULE = '["biber main"] 1700000000 "main.bcf" "main.bbl" "main" 1700000001 0\n'
PDFLATEX_ONLY = '["pdflatex"] 1700000000 "main.tex" "main.pdf" "main" 1700000001 0\n'
WARNING_BLG = "This is BibTeX, Version 0.99d\nWarning--empty author in k\n"


@pytest.mark.parametrize("fdb,counted", [
    (PDFLATEX_ONLY + BIBTEX_RULE, True), (PDFLATEX_ONLY + BIBER_RULE, True),
    (PDFLATEX_ONLY, False),  # latexmk ran the tool on the old .aux, but the document no longer has a rule for it
    ("", False), (None, True),  # no record to read: count the .blg
])
def test_blg_counts_only_while_latexmk_still_has_a_bibliography_rule(mgr, proj, fake, fdb, counted):
    fake.blg, fake.fdb = WARNING_BLG, fdb
    fake.bcf = "<bcf>" if fdb and "biber" in fdb else None  # a biblatex run writes its .bcf
    r = run(mgr, proj)
    assert [p.category for p in problems(mgr, r.id)] == (["bib_warning"] if counted else [])
    assert r.status == ("succeeded_with_warnings" if counted else "succeeded")


BIBER_BLG = {
    "broken": ("[526] Utils.pm:410> ERROR - BibTeX subsystem: refs.bib, line 2, syntax error\n"
               "[526] Biber.pm:136> INFO - ERRORS: 1\n", "bib_error"),
    "missing key": ("[574] Biber.pm:131> WARN - I didn't find a database entry for 'nokey' (section 0)\n"
                    "[526] Biber.pm:136> INFO - WARNINGS: 1\n", "undefined_citation"),
}


@pytest.mark.parametrize("shape", list(BIBER_BLG))
def test_old_biber_blg_is_dropped_though_latexmk_4_90_keeps_the_rule(mgr, proj, fake, shape):
    """latexmk 4.90 leaves ["biber main"] in the .fdb_latexmk after the document stops using biblatex [T: CI]; the
    .bcf is then the old one, not rewritten by this run, so the .blg is the old document's."""
    blg, category = BIBER_BLG[shape]
    fake.blg, fake.fdb = blg, PDFLATEX_ONLY + BIBER_RULE
    fake.bcf = "<old bcf>"
    assert category in [p.category for p in problems(mgr, run(mgr, proj).id)]  # a biblatex document: counted
    fake.bcf = None  # the document no longer uses biblatex: the .bcf stays, untouched
    fake.blg = blg + "\n"  # the tool still ran once on the old files: a new .blg
    r = run(mgr, proj)
    assert problems(mgr, r.id) == [] and r.status == "succeeded"
    fake.bcf = "<new bcf>"  # and a biblatex document again
    assert category in [p.category for p in problems(mgr, run(mgr, proj).id)]


def test_old_bibtex_blg_is_dropped_when_the_aux_has_no_bibdata(mgr, proj, fake):
    fake.blg, fake.fdb = WARNING_BLG, PDFLATEX_ONLY + BIBTEX_RULE
    fake.aux = "\\relax\n\\bibdata{refs}\n"
    assert [p.category for p in problems(mgr, run(mgr, proj).id)] == ["bib_warning"]
    fake.aux = "\\relax\n"
    assert problems(mgr, run(mgr, proj).id) == []
    fake.aux = "\\relax\n\\@input{ch.aux}\n"  # \include: the \bibdata is in the chapter's .aux
    (out_dir(mgr, proj) / "ch.aux").write_text("\\bibdata{refs}\n")
    assert [p.category for p in problems(mgr, run(mgr, proj).id)] == ["bib_warning"]


def test_aux_input_outside_the_output_folder_is_not_read(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    outside = tmp_path / "outside.aux"
    outside.write_text("\\bibdata{refs}\n")
    (out / "main.aux").write_text(f"\\@input{{../outside.aux}}\n\\@input{{{outside}}}\n")
    assert _aux_has_bibdata(out, "main") is False
    (out / "main.aux").write_text("\\@input{inside.aux}\n")  # the same file read from inside is found
    (out / "inside.aux").write_text("\\bibdata{refs}\n")
    assert _aux_has_bibdata(out, "main") is True


def test_aux_input_chain_stops_at_the_file_cap(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "main.aux").write_text("".join(f"\\@input{{a{i}.aux}}\n" for i in range(1, 251)))
    for i in range(1, 251):
        (out / f"a{i}.aux").write_text("\\relax\n")
    (out / "a250.aux").write_text("\\bibdata{refs}\n")  # read early (last in, first out): found
    assert _aux_has_bibdata(out, "main") is True
    (out / "a250.aux").write_text("\\relax\n")
    (out / "a1.aux").write_text("\\bibdata{refs}\n")  # the 250th file: past the cap of 200, never read
    assert _aux_has_bibdata(out, "main") is False


def test_a_non_ansi_folder_with_no_short_name_stops_before_latexmk(mgr, conn, paths, tmp_path, fake, monkeypatch,
                                                                   non_cjk_ansi):
    """Perl reaches a non-ANSI folder only through its 8.3 name; on a volume with 8.3 names off there is none
    [T: CI, drive D:], and latexmk died with "Cannot chdir back" and wrote no log. Here no link can be made either."""
    monkeypatch.setattr("studio.build.command.short_path", lambda path: path)  # no short name: the long path back
    monkeypatch.setattr("studio.build.manager.make_link", raise_(OSError("refused")))
    proj = _project(conn, paths, tmp_path, "日本")
    r = run(mgr, proj)
    ps = problems(mgr, r.id)
    assert r.status == "failed" and fake.calls == []
    assert [p.category for p in ps] == ["path_not_reachable"] and ps[0].severity == "error"
    on_c = os.path.splitdrive(os.path.abspath(tmp_path))[0].upper() == "C:"
    assert ps[0].message == ('The folder "日本" has characters Windows cannot pass to LaTeX on this drive. '
                             + ("Rename the folder using Latin letters." if on_c else
                                "Rename the folder using Latin letters, or move the project to drive C:."))


def test_the_link_is_made_in_the_users_own_links_folder(mgr, conn, paths, tmp_path, fake, monkeypatch, non_cjk_ansi):
    """The manager tells make_link the folder is data\\links (where a folder an elevated run made is adopted)."""
    monkeypatch.setattr("studio.build.command.short_path", lambda path: path)
    asked = []

    def refuse(links, name, target, **kw):
        asked.append((links, kw))
        raise OSError("refused")

    monkeypatch.setattr("studio.build.manager.make_link", refuse)
    run(mgr, _project(conn, paths, tmp_path, "日本"))
    assert asked == [(paths.links, {"in_app_data": True})]


def test_the_advice_to_move_to_drive_c_is_only_for_a_folder_that_is_not_there():
    move = "Rename the folder using Latin letters, or move the project to drive C:."
    assert _unreachable_advice(Path("D:/work/日本")) == move
    assert _unreachable_advice(Path("c:/work/日本")) == "Rename the folder using Latin letters."
    assert _unreachable_advice(Path("C:/work/日本")) == "Rename the folder using Latin letters."


def _idle(mgr, timeout=10):
    """The worker is done with its build, link removal included (build.finished is published before it)."""
    end = time.monotonic() + timeout
    while mgr.busy() and time.monotonic() < end:
        time.sleep(0.01)


def test_a_non_ansi_folder_with_no_short_name_builds_through_a_link(mgr, conn, paths, tmp_path, fake, monkeypatch,
                                                                     non_cjk_ansi):
    monkeypatch.setattr("studio.build.command.short_path", lambda path: path)
    proj = _project(conn, paths, tmp_path, "日本")
    seen = []

    def runner(cmd, *a):
        seen.append((cmd.cwd, os.path.isjunction(cmd.cwd), os.path.realpath(cmd.cwd)))
        return fake(cmd, *a)

    mgr.runner = runner
    r = run(mgr, proj)
    _idle(mgr)
    assert r.status == "succeeded"
    assert seen == [(paths.links / proj.id, True, os.path.realpath(proj.path))]
    assert list(paths.links.iterdir()) == []


def test_a_non_ansi_folder_on_a_network_drive_stops_before_latexmk(mgr, conn, paths, tmp_path, fake, monkeypatch,
                                                                    non_cjk_ansi):
    """No link is made to a network share or drive (nothing opens through one): today's message."""
    monkeypatch.setattr("studio.build.command.short_path", lambda path: path)
    monkeypatch.setattr("studio.build.links._drive_type", lambda p: 4)  # DRIVE_REMOTE
    proj = _project(conn, paths, tmp_path, "日本")
    r = run(mgr, proj)
    _idle(mgr)
    ps = problems(mgr, r.id)
    assert r.status == "failed" and fake.calls == []
    assert [p.category for p in ps] == ["path_not_reachable"] and ps[0].detail == {"folder": "日本"}
    assert not paths.links.exists() or list(paths.links.iterdir()) == []


@pytest.mark.parametrize("stop", ["preflight error", "runner raises"])
def test_the_link_is_removed_when_the_build_stops_early(mgr, conn, paths, tmp_path, fake, monkeypatch, non_cjk_ansi,
                                                         stop):
    monkeypatch.setattr("studio.build.command.short_path", lambda path: path)
    proj = _project(conn, paths, tmp_path, "日本")
    if stop == "preflight error":
        write(proj, "main.tex", "\\documentclass{article}\\begin{document}\\bibliography{nowhere}\\end{document}\n")
    else:
        fake.raises = RuntimeError("worker crash")
    r = run(mgr, proj)
    _idle(mgr)
    assert r.status == "failed"
    assert len(fake.calls) == (0 if stop == "preflight error" else 1)
    assert list(paths.links.iterdir()) == []


def test_a_non_ansi_folder_with_a_short_name_builds(mgr, conn, paths, tmp_path, fake, monkeypatch, non_cjk_ansi):
    monkeypatch.setattr("studio.build.command.short_path", lambda path: path.replace("日本", "78E1~1"))
    proj = _project(conn, paths, tmp_path, "日本")
    r = run(mgr, proj)
    assert r.status == "succeeded" and len(fake.calls) == 1


def test_an_ansi_folder_needs_no_short_name_lookup(mgr, proj, fake, monkeypatch):
    monkeypatch.setattr("studio.build.command.short_path", raise_(AssertionError("looked up")))
    assert run(mgr, proj).status == "succeeded"


LATEXMK_4_90_SUMMARY = [
    "Latexmk: All targets (out/main.pdf) are up-to-date\n",
    "Collected error summary (may duplicate other messages):\n",
    "  biber out/main: Biber errors: See file 'out/main.blg'\n",
    "\n",
    "Latexmk: Errors, so I did not complete making targets\n",
]


def test_latexmk_4_90_exit_for_an_old_bibliography_is_not_reported(mgr, proj, fake):
    """After a bibliography is removed, 4.90 keeps its biber rule and error in the summary and exits 12 [T: CI]."""
    fake.exit_code, fake.lines = 12, LATEXMK_4_90_SUMMARY
    fake.fdb = PDFLATEX_ONLY + BIBER_RULE
    fake.bcf = "<old bcf>"
    assert run(mgr, proj).status == "succeeded_with_warnings"  # a biblatex document: the exit is reported
    fake.bcf = None  # no new .bcf: the document no longer uses biblatex
    r = run(mgr, proj)
    assert r.status == "succeeded" and problems(mgr, r.id) == [] and r.exit_code == 12


def test_a_bibliography_that_left_no_bcf_is_not_active(mgr, proj, fake):
    """latexmk 4.90 may remove the stale .bcf; a build whose .bcf is absent did not use biblatex."""
    fake.exit_code, fake.lines = 12, LATEXMK_4_90_SUMMARY
    fake.fdb, fake.blg = PDFLATEX_ONLY + BIBER_RULE, BIBER_BLG["broken"][0]
    fake.bcf = "<bcf>"
    assert "bib_error" in [p.category for p in problems(mgr, run(mgr, proj).id)]  # active: reported
    fake.bcf = None
    (out_dir(mgr, proj) / "main.bcf").unlink()  # the run (4.90) removed it
    r = run(mgr, proj)
    assert r.status == "succeeded" and problems(mgr, r.id) == []
    fake.bcf = "<bcf>"  # and a biblatex run writes it again
    assert "bib_error" in [p.category for p in problems(mgr, run(mgr, proj).id)]


LEFTOVERS = ("main.bcf", "main.bbl", "main.blg", "main.run.xml")


def _leftovers(mgr, proj):
    """Stale bibliography files in the build folder, and a user's own .bbl in the project folder."""
    out = out_dir(mgr, proj)
    for name in LEFTOVERS:
        (out / name).write_text("old")
    (Path(proj.path) / "main.bbl").write_text("the user's own")
    return out


def _present(out):
    return [n for n in LEFTOVERS if (out / n).exists()]


def test_leftovers_of_a_dropped_bibliography_are_removed_from_the_build_folder_only(mgr, proj, fake):
    assert run(mgr, proj).status == "succeeded"
    out = _leftovers(mgr, proj)
    fake.fdb = PDFLATEX_ONLY  # the record has no bibliography rule: the document no longer uses one
    assert run(mgr, proj).status == "succeeded"
    assert _present(out) == [] and (out / "main.pdf").exists()
    assert (Path(proj.path) / "main.bbl").read_text() == "the user's own"


def test_leftovers_stay_while_the_bibliography_is_active(mgr, proj, fake):
    assert run(mgr, proj).status == "succeeded"
    out = _leftovers(mgr, proj)
    fake.fdb, fake.bcf = PDFLATEX_ONLY + BIBER_RULE, "<new bcf>"  # a biblatex run writes its .bcf
    run(mgr, proj)
    assert sorted(_present(out)) == sorted(LEFTOVERS)


def test_leftovers_stay_when_the_record_cannot_be_read_or_the_build_failed(mgr, proj, fake):
    assert run(mgr, proj).status == "succeeded"
    out = _leftovers(mgr, proj)
    (out / "main.fdb_latexmk").mkdir()  # unreadable record: counts as active
    assert run(mgr, proj).status == "succeeded"
    assert sorted(_present(out)) == sorted(LEFTOVERS)
    (out / "main.fdb_latexmk").rmdir()
    fake.fdb, fake.log = PDFLATEX_ONLY, ERROR_LOG  # a LaTeX error: nothing is cleaned
    assert run(mgr, proj).status == "failed"
    assert sorted(_present(out)) == sorted(LEFTOVERS)


def test_a_leftover_held_open_is_left_and_the_build_still_succeeds(mgr, proj, fake, share_lock):
    lock, release = share_lock
    assert run(mgr, proj).status == "succeeded"
    out = _leftovers(mgr, proj)
    lock(out / "main.bbl")
    fake.fdb = PDFLATEX_ONLY
    try:
        assert run(mgr, proj).status == "succeeded"
        assert _present(out) == ["main.bbl"]
    finally:
        release()


def test_a_non_zero_exit_keeps_tool_exit_unless_the_summary_is_only_an_inactive_bibliography(mgr, proj, fake):
    fake.exit_code, fake.fdb = 12, PDFLATEX_ONLY + BIBER_RULE
    fake.bcf = "<old bcf>"
    run(mgr, proj)
    fake.bcf = None
    for lines in (["Collected error summary (may duplicate other messages):\n",
                   "  biber out/main: Biber errors: See file 'out/main.blg'\n",
                   "  pdflatex: something else\n"],  # another rule in the summary
                  ["Latexmk: Errors, so I did not complete making targets\n"],  # no summary at all
                  []):
        fake.lines = lines
        r = run(mgr, proj)
        assert [p.category for p in problems(mgr, r.id)] == ["tool_exit"], lines
    fake.lines = LATEXMK_4_90_SUMMARY
    fake.fdb = None
    (out_dir(mgr, proj) / "main.fdb_latexmk").unlink()  # no latexmk record to read: the bibliography counts as active
    assert [p.category for p in problems(mgr, run(mgr, proj).id)] == ["tool_exit"]


def test_a_bibtex_only_summary_keeps_tool_exit_while_bibtex_is_active(mgr, proj, fake):
    """The summary names only BibTeX, but this run's .aux holds \\bibdata: the bibliography is in use, so the exit
    is reported."""
    fake.exit_code, fake.fdb = 12, PDFLATEX_ONLY + BIBTEX_RULE
    fake.lines = ["Collected error summary (may duplicate other messages):\n",
                  "  bibtex out/main: Bibtex errors: See file 'out/main.blg'\n"]
    fake.aux = "\\relax\n\\bibdata{refs}\n"
    assert [p.category for p in problems(mgr, run(mgr, proj).id)] == ["tool_exit"]
    fake.aux = "\\relax\n"  # no \bibdata: the old BibTeX rule is inactive and its exit is not reported
    r = run(mgr, proj)
    assert r.status == "succeeded" and problems(mgr, r.id) == []


def test_an_unreadable_latexmk_record_counts_the_blg(mgr, proj, fake):
    assert run(mgr, proj).status == "succeeded"  # creates the output folder
    (out_dir(mgr, proj) / "main.fdb_latexmk").mkdir()
    fake.blg = WARNING_BLG
    assert run(mgr, proj).status == "succeeded_with_warnings"


def test_missing_log_is_an_error_problem_not_success(mgr, proj, fake):
    fake.write_log = False
    b = mgr.request_build(proj.id, None, None)
    r = wait_finished(mgr, b)
    ps = problems(mgr, b)
    assert r.status == "failed" and r.error_count == 1
    assert ps[0].severity == "error" and ps[0].category == "log_unreadable"


def test_a_failure_without_a_log_keeps_the_end_of_the_console_output(mgr, proj, fake):
    # latexmk's console holds the reason [FR-D5, C.8]; about 4 KB of it is kept, in whole lines.
    fake.write_log = False
    fake.lines = [f"filler line {i}\n" for i in range(2000)] + ["Latexmk: the real reason\n"]
    r = run(mgr, proj)
    p = problems(mgr, r.id)[0]
    assert p.category == "log_unreadable" and p.raw_excerpt.endswith("Latexmk: the real reason\n")
    assert 3500 < len(p.raw_excerpt) <= 4096 and p.raw_excerpt.startswith("filler line ")


def test_no_pdf_and_tool_exit_keep_the_console_output_too(mgr, proj, fake):
    fake.lines = ["Latexmk: why there is no pdf\n"]
    fake.write_pdf, fake.exit_code = False, 12
    r = run(mgr, proj)
    assert [(p.category, p.raw_excerpt) for p in problems(mgr, r.id)] == [("no_pdf", "Latexmk: why there is no pdf\n")]
    fake.write_pdf = True
    fake.lines = ["Latexmk: why it exited 12\n"]
    r = run(mgr, proj)
    assert [(p.category, p.raw_excerpt) for p in problems(mgr, r.id)] == [("tool_exit", "Latexmk: why it exited 12\n")]


def test_a_log_held_open_says_so_when_the_console_shows_it(mgr, proj, fake):
    fake.write_log = False
    fake.lines = ["! I can't write on file `C:/out/main.\n", "log'.\n", "Please type another transcript file name\n"]
    r = run(mgr, proj)
    assert [(p.category, p.detail) for p in problems(mgr, r.id)] == [("locked_output", {"file": "main.log"})]
    fake.lines = ["Latexmk: Couldn't read log file 'C:/out/main.log':\n", "  Permission denied\n"]
    r = run(mgr, proj)
    assert [p.category for p in problems(mgr, r.id)] == ["locked_output"]


def test_each_printed_path_is_resolved_once_per_build(mgr, proj, fake, monkeypatch):
    import studio.build.manager as manager
    shared = f"{Path(proj.path)}\\shared.tex"
    fake.log = "".join(f"({shared}\n{shared}:{n}: Undefined control sequence.\nl.{n} \\x{n}\n)\n" for n in range(1, 6))
    calls = []
    real = manager.os.path.realpath
    monkeypatch.setattr(manager.os.path, "realpath", lambda p, *a, **k: calls.append(p) or real(p, *a, **k))
    r = run(mgr, proj)
    assert [p.file for p in problems(mgr, r.id)] == ["shared.tex"] * 5
    assert len([c for c in calls if str(c).replace("\\", "/").endswith("shared.tex")]) == 1


def test_a_problem_in_a_generated_file_has_no_location_to_jump_to(mgr, proj, fake):
    # A bad .bst gives BibTeX errors "---line 3 of file main.aux"; jumping there would 404.
    fake.blg = "This is BibTeX\nI was expecting a `,' or a `}'---line 3 of file main.aux\n"
    fake.log = (CLEAN_LOG + f"({out_dir(mgr, proj)}\\main.toc\n{out_dir(mgr, proj)}\\main.toc:2: Undefined control sequence.\n"
                "l.2 \\x\n)\n")
    r = run(mgr, proj)
    ps = {p.category: p for p in problems(mgr, r.id)}
    assert (ps["bib_error"].file, ps["bib_error"].line) == (None, None) and "main.aux" in ps["bib_error"].raw_excerpt
    assert (ps["latex_error"].file, ps["latex_error"].line) == (None, None)
    assert "main.toc" in ps["latex_error"].raw_excerpt


def test_a_missing_style_in_the_blg_is_an_installable_missing_package(mgr, proj, fake):
    fake.blg = "This is BibTeX\nI couldn't open style file zz_nostyle.bst\n---line 3 of file main.aux\n"
    r = run(mgr, proj)
    assert [(p.category, p.file, p.detail) for p in problems(mgr, r.id)] == [
        ("missing_package", None, {"file": "zz_nostyle.bst"})]


@pytest.mark.parametrize("rc", ["latexmkrc", ".latexmkrc", "src/latexmkrc"])
def test_restricted_mode_says_it_did_not_run_a_latexmkrc(mgr, conn, proj, fake, rc):
    write(proj, "src/main.tex", DOC)
    write(proj, rc, "$pdf_mode = 1;\n")
    r = run(mgr, proj, root="src/main.tex")
    assert r.status == "succeeded" and (r.error_count, r.warning_count) == (0, 0)  # info changes nothing
    assert [(p.severity, p.category, p.detail) for p in problems(mgr, r.id)] == [
        ("info", "latexmkrc_not_run", {"file": rc})]
    update_project(conn, proj.id, trust="trusted")
    assert problems(mgr, run(mgr, proj, root="src/main.tex").id) == []


def test_unreadable_log_and_blg_are_reported(mgr, proj, fake):
    fake.log_as_dir = True
    r = run(mgr, proj)
    assert r.status == "failed" and [p.category for p in problems(mgr, r.id)] == ["log_unreadable"]
    fake.log_as_dir = False
    (out_dir(mgr, proj) / "main.log").rmdir()
    fake.blg_as_dir = True
    r = run(mgr, proj)
    ps = problems(mgr, r.id)
    assert r.status == "succeeded_with_warnings" and [(p.severity, p.category) for p in ps] == [("warning", "blg_unreadable")]


def test_cancelled_and_timed_out_builds_do_not_get_a_false_error(mgr, proj, fake):
    fake.block = True
    b = mgr.request_build(proj.id, None, None)
    wait_status(mgr, b, "running")
    mgr.cancel(b)
    r = wait_finished(mgr, b)
    assert (r.status, r.error_count) == ("cancelled", 0) and problems(mgr, b) == []
    fake.block = False
    fake.outcome = RunOutcome("timeout", None)
    r = run(mgr, proj)
    assert (r.status, r.error_count) == ("timed_out", 0) and problems(mgr, r.id) == []


def test_old_log_of_a_cancelled_build_is_not_reported(mgr, proj, fake):
    fake.log = ERROR_LOG
    assert run(mgr, proj).status == "failed"  # leaves a log with an error on disk
    fake.outcome = RunOutcome("timeout", None)
    fake.write_log = False
    r = run(mgr, proj)
    assert (r.status, r.error_count) == ("timed_out", 0)


def test_a_failed_build_without_a_pdf_reports_no_pdf_and_not_also_tool_exit(mgr, proj, fake):
    fake.write_pdf, fake.exit_code = False, 12
    r = run(mgr, proj)
    assert r.status == "failed" and [p.category for p in problems(mgr, r.id)] == ["no_pdf"]


def _writes_pdf(fake, data):
    def runner(cmd, *a):
        res = fake(cmd, *a)
        (cmd.out_dir / "main.pdf").write_bytes(data)
        return res
    return runner


def test_a_pdf_the_failed_converter_left_cut_off_does_not_count(mgr, proj, fake):
    """xdvipdfmx, stopped by an image it can't include, leaves the start of a PDF; only the console says why."""
    fake.exit_code, fake.lines = 12, ["No output PDF file written.\n"]
    mgr.runner = _writes_pdf(fake, b"%PDF-1.5\n1 0 obj\nendobj\n")
    r = run(mgr, proj)
    assert r.status == "failed" and r.pdf_preview_path is None
    assert [(p.category, p.raw_excerpt) for p in problems(mgr, r.id)] == [("no_pdf", "No output PDF file written.\n")]


def test_a_whole_pdf_and_a_failing_exit_is_still_a_warning(mgr, proj, fake):
    fake.exit_code = 12
    mgr.runner = _writes_pdf(fake, b"%PDF-1.5\n" + b"x" * 5000 + b"\nstartxref\n9\n%%EOF\r\n")
    r = run(mgr, proj)
    assert r.status == "succeeded_with_warnings" and r.pdf_preview_path
    assert [p.category for p in problems(mgr, r.id)] == ["tool_exit"]


def test_locked_old_pdf_with_a_failing_engine_is_locked_output(mgr, proj, fake, share_lock):
    """XeLaTeX: xdvipdfmx cannot open the PDF, and the log says nothing about it."""
    lock, release = share_lock
    assert run(mgr, proj).status == "succeeded"
    pdf = out_dir(mgr, proj) / "main.pdf"
    lock(pdf)
    fake.write_pdf, fake.exit_code = False, 12
    r = run(mgr, proj)
    release()
    ps = problems(mgr, r.id)
    assert r.status == "failed" and [(p.severity, p.category, p.detail) for p in ps] == [
        ("error", "locked_output", {"file": "main.pdf"})]
    fake.write_pdf, fake.exit_code = True, 0
    assert run(mgr, proj).status == "succeeded"  # Retry after release


def test_unlocked_old_pdf_with_a_failing_engine_is_still_no_pdf_and_is_not_changed(mgr, proj, fake):
    assert run(mgr, proj).status == "succeeded"
    pdf = out_dir(mgr, proj) / "main.pdf"
    before = pdf.read_bytes()
    fake.write_pdf, fake.exit_code = False, 12
    r = run(mgr, proj)
    assert [p.category for p in problems(mgr, r.id)] == ["no_pdf"]
    assert pdf.read_bytes() == before  # the probe opens for writing without truncating


def test_a_locked_pdf_and_a_zero_exit_is_not_probed(mgr, proj, fake, share_lock):
    lock, release = share_lock
    assert run(mgr, proj).status == "succeeded"
    lock(out_dir(mgr, proj) / "main.pdf")
    fake.write_pdf = False
    r = run(mgr, proj)
    release()
    assert [p.category for p in problems(mgr, r.id)] == ["no_pdf"]


def test_bad_bytes_in_log_do_not_crash(mgr, proj, fake):
    fake.log_bytes = b"! Undefined control sequence.\nl.3 \xff\xfe\\x\n"
    r = run(mgr, proj)
    assert r.status == "failed" and r.failure_code is None and r.error_count == 1


def test_bad_bytes_in_blg_do_not_crash(mgr, proj, fake):
    def with_bad_blg(cmd, *a):
        res = fake(cmd, *a)
        (cmd.out_dir / "main.blg").write_bytes(b"This is BibTeX\nWarning--bad \xff byte in k\n")
        return res

    mgr.runner = with_bad_blg
    assert run(mgr, proj).status == "succeeded_with_warnings"


# ---- events (review items 4, 5) --------------------------------------------------------------

def test_event_payloads_follow_the_spec(mgr, proj, fake):
    fake.lines = ["hello\n", "Run number 1 of rule 'pdflatex'\n"]
    b = mgr.request_build(proj.id, None, None)
    done = wait_event(mgr, b)
    ev = {t: p for t, p in mgr.hub.of(b)}
    assert set(ev["build.queued"]) == {"build_id", "project_id"}
    assert ev["build.started"] == {"build_id": b, "project_id": proj.id, "engine": "pdflatex", "root": "main.tex"}
    assert set(ev["build.output"]) == {"build_id", "chunk"}
    assert ev["build.pass"] == {"build_id": b, "tool": "pdflatex", "pass": 1}
    assert set(done) == FINISHED_KEYS
    assert done["pdf_url"] == f"/api/v1/builds/{b}/pdf" and done["failure_code"] is None
    assert isinstance(done["duration_ms"], int) and done["duration_ms"] >= 0


def test_finished_event_carries_the_counts(mgr, proj, fake):
    fake.log = ERROR_LOG
    done = wait_event(mgr, mgr.request_build(proj.id, None, None))
    assert (done["error_count"], done["warning_count"]) == (1, 0)


def test_finished_event_reports_the_duration_of_the_build(mgr, proj, fake):
    fake.sleep = 0.3
    done = wait_event(mgr, mgr.request_build(proj.id, None, None))
    assert 250 <= done["duration_ms"] < 5000


def test_finished_event_has_no_pdf_url_without_a_preview(mgr, proj, fake):
    fake.log = ERROR_LOG
    done = wait_event(mgr, mgr.request_build(proj.id, None, None))
    assert set(done) == FINISHED_KEYS and done["pdf_url"] is None and done["status"] == "failed"
    fake.outcome = RunOutcome("memory", 1)
    done = wait_event(mgr, mgr.request_build(proj.id, None, None))
    assert done["failure_code"] == "memory_limit"


def test_queued_event_is_never_overtaken_by_started_or_finished(mgr, proj):
    mgr.hub.delay["build.queued"] = 0.3
    b = mgr.request_build(proj.id, None, None)
    wait_event(mgr, b)
    assert [t for t, _ in mgr.hub.of(b) if t in ("build.queued", "build.started", "build.finished")] == [
        "build.queued", "build.started", "build.finished"]


# ---- paths in problems (review item 7) -------------------------------------------------------

def test_project_relative_file():
    root = Path("C:/Users/me/proj")
    f = project_relative_file
    assert f("chapters/one.tex", "src", root) == "src/chapters/one.tex"
    assert f("./chapters/one.tex", "src", root) == "src/chapters/one.tex"
    assert f("chapters\\one.tex", "src", root) == "src/chapters/one.tex"
    assert f("main.tex", "", root) == "main.tex"
    assert f("../shared.tex", "src", root) == "shared.tex"
    assert f("C:/Users/me/proj/shared.tex", "src", root) == "shared.tex"
    assert f("c:\\users\\ME\\proj\\sub\\a.tex", "src", root) == "sub/a.tex"
    assert f("C:/texlive/tex/latex/base/article.cls", "src", root) == "C:/texlive/tex/latex/base/article.cls"
    assert f("../../outside.tex", "src", root) == "../../outside.tex"  # not in the project: left as printed
    assert f("C:/Users/me/proj-other/a.tex", "", root) == "C:/Users/me/proj-other/a.tex"
    assert f(None, "src", root) is None


def test_project_relative_file_absolute_cases():
    f, root = project_relative_file, Path("C:/proj")
    dotted = "C:/proj/sub/../../other/a.tex"  # leaves the project once the dots are applied
    assert f(dotted, "", root) == dotted
    assert f("C:/proj/sub/../a.tex", "", root) == "a.tex"
    assert f("/abs/x.tex", "src", root) == "/abs/x.tex"  # rooted, so not relative to the root file's folder
    assert f("C:/shared.tex", "", Path("C:/")) == "shared.tex"  # a project at a drive root
    assert f("c:\\sub\\shared.tex", "src", Path("C:\\")) == "sub/shared.tex"
    assert f("D:/x.tex", "", Path("C:/")) == "D:/x.tex"


def test_project_relative_file_through_a_junction(tmp_path):
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], check=True, capture_output=True)
    resolved = str(real.resolve()).replace("\\", "/") + "/a.tex"
    unresolved = str(link).replace("\\", "/") + "/a.tex"
    assert project_relative_file(resolved, "", link) == "a.tex"  # printed with the real path
    assert project_relative_file(unresolved, "", link) == "a.tex"  # printed as the project path


def test_problem_files_are_project_relative_for_a_root_in_a_subfolder(mgr, proj, fake):
    write(proj, "src/main.tex", DOC)
    fake.log = ("(./main.tex (./chapters/one.tex\n./chapters/one.tex:2: Undefined control sequence.\nl.2 \\x\n)\n"
                f"({Path(proj.path)}\\shared.tex\n{Path(proj.path)}\\shared.tex:5: Undefined control sequence.\nl.5 \\y\n)\n"
                "(C:/texlive/tex/base/article.cls\nC:/texlive/tex/base/article.cls:7: Undefined control sequence.\nl.7 \\z\n)\n)\n")
    fake.blg = "This is BibTeX\nI was expecting a `,' or a `}'---line 3 of file refs.bib\n"
    r = run(mgr, proj, root="src/main.tex")
    files = {p.message.split(":")[-1].strip() if p.category == "latex_error" else p.category: p.file
             for p in problems(mgr, r.id)}
    assert files["\\x"] == "src/chapters/one.tex"
    assert files["\\y"] == "shared.tex"
    assert files["\\z"] == "C:/texlive/tex/base/article.cls"
    assert files["bib_error"] == "src/refs.bib"


@pytest.mark.parametrize("star", ["./main.tex", "...ng/folder/main.tex"])
def test_a_missing_end_document_points_at_the_last_line_of_the_file(mgr, proj, fake, star):
    # A name TeX cut short on the "<*>" line falls back to the root file, which is what the line names.
    write(proj, "src/main.tex", "\\documentclass{article}\n\\begin{document}\nHello\n")  # 4 lines, the last empty
    fake.log = (f"(./main.tex\n)\n! Emergency stop.\n<*> {star}\n{' ' * (4 + len(star))}\n"
                "*** (job aborted, no legal \\end found)\n\n!  ==> Fatal error occurred, no output PDF file produced!\n")
    r = run(mgr, proj, root="src/main.tex")
    assert r.status == "failed"
    assert [(p.category, p.file, p.line) for p in problems(mgr, r.id)] == [("missing_end_document", "src/main.tex", 4)]


# ---- queue and lifecycle ---------------------------------------------------------------------

def test_stop_cancels_a_running_build_and_the_queued_ones(paths, proj, other_proj, fake, monkeypatch):
    monkeypatch.setattr("studio.build.manager.require_tex", lambda *a, **k: None)
    m = BuildManager(paths, FakeHub(), runner=fake)
    m.start()
    try:
        fake.block = True
        running = m.request_build(proj.id, None, None)
        wait_status(m, running, "running")
        queued = m.request_build(other_proj.id, None, None)
        t = time.monotonic()
        m.stop()
        assert time.monotonic() - t < 5
        assert get(m, running).status == "cancelled"
        assert get(m, queued).status == "cancelled"
        assert wait_event(m, queued)["status"] == "cancelled"
        assert not any(th.name == "build-worker" and th.is_alive() for th in threading.enumerate())
    finally:
        fake.block = False
        m.stop()


def test_pdf_probe_closes_its_handle(tmp_path):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.5 x")
    assert _pdf_is_locked(pdf) is False
    pdf.rename(tmp_path / "b.pdf")  # fails if the probe left a handle open
    (tmp_path / "b.pdf").unlink()
    assert _pdf_is_locked(tmp_path / "gone.pdf") is False


# ---- MiKTeX auto-install setting ----------------------------------------------------------------------

@pytest.mark.parametrize("value", ["ask", "always", "unknown"])
def test_a_build_warns_once_when_miktex_may_install_on_the_fly(mgr, proj, fake, setting, value):
    setting.value = value
    reads_at_compile = []  # what had been read when the compile started
    orig = type(fake).__call__

    def spy(self, *a, **k):
        reads_at_compile.append(setting.reads)
        return orig(self, *a, **k)

    type(fake).__call__ = spy
    try:
        row = wait_finished(mgr, mgr.request_build(proj.id, None, None))
    finally:
        type(fake).__call__ = orig
    found = [p for p in problems(mgr, row.id) if p.category == "miktex_auto_install_on"]
    assert len(found) == 1 and found[0].severity == "warning"
    assert "Never install missing packages on-the-fly" in found[0].message and "MiKTeX Console" in found[0].message
    assert found[0].detail == {"auto_install": value}
    assert setting.reads == 1 and reads_at_compile == [1]  # read once, before the compile
    assert row.status == "succeeded_with_warnings"


def test_a_build_does_not_warn_when_miktex_is_set_to_never(mgr, proj, setting):
    row = wait_finished(mgr, mgr.request_build(proj.id, None, None))
    assert [p for p in problems(mgr, row.id) if p.category == "miktex_auto_install_on"] == []
    assert row.status == "succeeded" and setting.reads == 1


# ---- the bibliography preflight follows \input and \include ---------------------------------------------

BIB_DOC = "\\documentclass{{article}}\\begin{{document}}{body}\\end{{document}}"


def test_a_bib_named_in_an_input_file_is_checked_too(mgr, proj, fake, tree):
    write(proj, "main.tex", BIB_DOC.format(body="\\input{chap/one}\\include{two}"))
    write(proj, "chap/one.tex", "\\bibliography{zz_nope}")
    write(proj, "two.tex", "\\addbibresource{zz_tree.bib}\\bibliographystyle{zz_style}")
    r = run(mgr, proj)
    assert r.status == "failed" and fake.calls == []
    assert [(p.severity, p.category, p.file, p.detail) for p in problems(mgr, r.id)] == [
        ("error", "missing_bib", "chap/one.tex", {"file": "zz_nope.bib"}),
        ("error", "missing_package", "two.tex", {"file": "zz_style.bst"})]
    assert sorted(tree.looked_up) == ["zz_nope.bib", "zz_style.bst", "zz_tree.bib"]


def test_included_files_are_found_by_name_with_or_without_the_extension_and_relative_to_the_root(mgr, proj, tree):
    write(proj, "src/main.tex", BIB_DOC.format(body="\\input{a.tex}\\input{sub/b}"))
    write(proj, "src/a.tex", "\\bibliography{zz_tree}")
    write(proj, "src/sub/b.tex", "\\bibliography{zz_tree}")
    write(proj, "a.tex", "\\bibliography{zz_nope}")  # the project root's a.tex is not the one latexmk reads
    assert run(mgr, proj, root="src/main.tex").status == "succeeded"


def test_an_input_file_outside_the_project_or_missing_is_not_followed(mgr, proj, tree, tmp_path):
    write(proj, "main.tex", BIB_DOC.format(body="\\input{../secret}\\input{" + (tmp_path / "abs.tex").as_posix()
                                              + "}\\input{missing}\\input{\\jobname}\\input{#1}"))
    (tmp_path / "secret.tex").write_text("\\bibliography{zz_nope}")
    (tmp_path / "abs.tex").write_text("\\bibliography{zz_nope}")
    assert run(mgr, proj).status == "succeeded" and tree.looked_up == []


def test_a_file_that_includes_itself_is_read_once_and_depth_and_count_are_bounded(mgr, proj, tree, monkeypatch):
    from studio.build import manager as m
    reads = []
    real = m._read
    monkeypatch.setattr(m, "_read", lambda p: (reads.append(p), real(p))[1])
    def n():  # the log is read too
        return sum(p.suffix == ".tex" for p in reads)

    write(proj, "main.tex", BIB_DOC.format(body="\\input{loop}"))
    write(proj, "loop.tex", "\\input{loop}\\bibliography{zz_tree}")
    assert run(mgr, proj).status == "succeeded" and n() == 2  # the root and loop.tex
    reads.clear()
    write(proj, "main.tex", BIB_DOC.format(body="\\input{d1}"))
    for i in range(1, 12):
        write(proj, f"d{i}.tex", "\\input{d%d}" % (i + 1))
    write(proj, "d12.tex", "\\bibliography{zz_deep}")  # too deep to be read
    assert run(mgr, proj).status == "succeeded" and n() <= 1 + m.MAX_INPUT_DEPTH
    reads.clear()
    write(proj, "main.tex", BIB_DOC.format(body="".join("\\input{f%d}" % i for i in range(200))))
    for i in range(200):
        write(proj, f"f{i}.tex", "x")
    assert run(mgr, proj).status == "succeeded" and n() <= 1 + m.MAX_INPUT_FILES


@pytest.mark.parametrize("name", ["./x.bib", ".\\x.bib", "../x.bib", "./sub/x"])
def test_a_dot_relative_name_is_never_looked_up_in_the_tex_tree(monkeypatch, tmp_path, name):
    """kpsewhich resolves "./x.bib" against the app's working folder, not the root's folder."""
    from studio.build.manager import in_tex_tree
    (tmp_path / "x.bib").write_text("@book{k}")
    monkeypatch.chdir(tmp_path)

    def found_in_cwd(argv, timeout_s, env):
        from studio.tex.invoke import ToolResult
        return ToolResult(0, str(tmp_path / "x.bib") + "\n", False)

    monkeypatch.setattr("studio.build.manager.run_tool", found_in_cwd)
    assert in_tex_tree(name, "kpsewhich", {}) is False
    assert in_tex_tree("x.bib", "kpsewhich", {}) is True  # a plain name is still looked up


def test_magic_program_beats_the_engine_settings(mgr, proj, fake, conn, paths):
    write(proj, "main.tex", "% !TEX program = xelatex\n" + DOC)
    update_settings(conn, paths, {"compile.default_engine": "pdflatex"})  # global
    row = run(mgr, proj)
    assert row.engine == "xelatex" and fake.calls[-1][0].argv[1] == "-xelatex"
    assert run(mgr, proj, engine="lualatex").engine == "lualatex"  # the request beats the comment
    update_settings(conn, paths, {"compile.default_engine": "lualatex"}, proj.id)
    # Phase 2c (spec 3.1): the setting is only the fallback of an Automatic profile; a fixed engine beats the comment.
    assert run(mgr, proj).engine == "xelatex"
    update_profile(conn, _main(conn, proj).profiles[0].id, engine="lualatex")
    assert run(mgr, proj).engine == "lualatex"


def test_magic_lookup_never_opens_a_root_that_is_refused(mgr, proj, tmp_path, monkeypatch):
    (tmp_path / "outside.tex").write_text("% !TEX program = xelatex\n" + DOC)
    opened = []
    real = prefix_reader

    def spy(path):
        opened.append(path)
        return real(path)

    monkeypatch.setattr("studio.build.manager.read_prefix", spy)
    for root in ("../outside.tex", str(tmp_path / "outside.tex")):
        with pytest.raises(PathOutsideProject):
            mgr.request_build(proj.id, root, None)
    assert opened == []


def test_failed_build_names_cloud_only_inputs(mgr, proj, fake, monkeypatch):
    from studio.files.cloud import unavailable_message
    monkeypatch.setattr("studio.build.manager.unfetched_inputs", lambda root, rel, log: ["chap.tex"])
    fake.write_pdf = False
    r = run(mgr, proj)
    assert r.status == "failed"
    assert Problem("error", "cloud_file_unavailable", "chap.tex", None, unavailable_message("chap.tex")) in problems(mgr, r.id)


def test_timed_out_build_names_cloud_only_inputs(mgr, proj, fake, monkeypatch):
    """R1: every outcome but a cancelled build, not only a finished run."""
    monkeypatch.setattr("studio.build.manager.unfetched_inputs", lambda root, rel, log: ["chap.tex"])
    fake.outcome = RunOutcome("timeout", None)
    fake.write_pdf = False
    r = run(mgr, proj)
    assert r.status == "timed_out"
    assert any(p.category == "cloud_file_unavailable" for p in problems(mgr, r.id))


def test_successful_build_adds_no_cloud_problem(mgr, proj, fake, monkeypatch):
    def never(root, rel, log):
        raise AssertionError("a build with a new PDF and no error does not look for cloud files")

    monkeypatch.setattr("studio.build.manager.unfetched_inputs", never)
    assert run(mgr, proj).status == "succeeded"


def test_failed_build_without_cloud_files_unchanged(mgr, proj, fake, monkeypatch):
    monkeypatch.setattr("studio.build.manager.unfetched_inputs", lambda root, rel, log: [])
    fake.write_pdf = False
    r = run(mgr, proj)
    assert r.status == "failed" and [p.category for p in problems(mgr, r.id)] == ["no_pdf"]


def _cloud_only_names(monkeypatch, *names):
    monkeypatch.setattr("studio.files.cloud.is_cloud_only", lambda path: Path(path).name in names)


def _cloud_problems(mgr, build_id):
    return [p.file for p in problems(mgr, build_id) if p.category == "cloud_file_unavailable"]


def test_failed_build_blames_no_cloud_file_the_log_never_names(mgr, proj, fake, monkeypatch):
    """A build that stops at a missing package never reached chap.tex."""
    write(proj, "main.tex", "\\documentclass{article}\\usepackage{nopackage}\\begin{document}\\input{chap}\\end{document}\n")
    write(proj, "chap.tex", "c")
    _cloud_only_names(monkeypatch, "chap.tex")
    fake.log = "(./main.tex\n! LaTeX Error: File `nopackage.sty' not found.\n"
    fake.write_pdf = False
    r = run(mgr, proj)
    assert r.status == "failed" and _cloud_problems(mgr, r.id) == []


def test_failed_build_blames_a_cloud_file_tex_could_not_find(mgr, proj, fake, monkeypatch):
    write(proj, "main.tex", "\\documentclass{article}\\begin{document}\\input{chap}\\end{document}\n")
    write(proj, "chap.tex", "c")
    _cloud_only_names(monkeypatch, "chap.tex")
    fake.log = "(./main.tex\n! I can't find file `chap'.\n"
    fake.write_pdf = False
    r = run(mgr, proj)
    assert r.status == "failed" and _cloud_problems(mgr, r.id) == ["chap.tex"]


def test_failed_build_blames_a_nested_cloud_input_the_log_names(mgr, proj, fake, monkeypatch):
    write(proj, "main.tex", "\\documentclass{article}\\begin{document}\\input{chap}\\end{document}\n")
    write(proj, "chap.tex", "\\input{parts/deep}")
    write(proj, "parts/deep.tex", "d")
    _cloud_only_names(monkeypatch, "deep.tex")
    fake.log = "(./main.tex (./chap.tex (./parts/deep.tex\n! Emergency stop.\n"
    fake.write_pdf = False
    r = run(mgr, proj)
    assert r.status == "failed" and _cloud_problems(mgr, r.id) == ["parts/deep.tex"]


# ---- profiles (spec 5.2, 5.3, 5.4) ------------------------------------------------------------

def _main(conn, proj, rel="main.tex"):
    return next(m for m in list_main_files(conn, proj.id) if m.rel_path == rel)


def test_request_build_precedence(mgr, proj, conn):
    write(proj, "slides.tex", DOC)
    main = _main(conn, proj)
    default = main.profiles[0]
    final = create_profile(conn, main.id, name="Final", engine="xelatex")
    # 1. profile_id: that profile and its main file
    row = get(mgr, mgr.request_build(proj.id, None, None, profile_id=final.id))
    assert (row.root, row.root_id, row.profile_id, row.engine, row.job_name) == (
        "main.tex", main.id, final.id, "xelatex", "main")
    assert Snapshot.from_json(row.profile_snapshot).profile_name == "Final"
    # 2. root: that main file's last profile
    assert get(mgr, mgr.request_build(proj.id, "main.tex", None)).profile_id == default.id
    select_profile(conn, proj.id, final.id)
    assert get(mgr, mgr.request_build(proj.id, "main.tex", None)).profile_id == final.id
    # 3. a root that is not a main file yet becomes one, with a Default profile, and builds with it
    row = get(mgr, mgr.request_build(proj.id, "slides.tex", None))
    slides = _main(conn, proj, "slides.tex")
    assert [p.name for p in slides.profiles] == ["Default"] and slides.detected == "manual"
    assert (row.root, row.root_id, row.profile_id) == ("slides.tex", slides.id, slides.profiles[0].id)
    assert get_project(conn, proj.id).default_root == "main.tex"  # building it does not select it
    # 4. neither: the selected pair
    row = get(mgr, mgr.request_build(proj.id, None, None))
    assert (row.root, row.profile_id) == ("main.tex", final.id)
    # 5. a root that disagrees with the profile is refused; so is another project's profile
    with pytest.raises(InvalidRequest):
        mgr.request_build(proj.id, "slides.tex", None, profile_id=final.id)
    assert get(mgr, mgr.request_build(proj.id, "MAIN.TEX", None, profile_id=final.id)).profile_id == final.id
    # an unknown profile with no root falls back to the selected pair (ruling 15, test below)
    assert get(mgr, mgr.request_build(proj.id, None, None, profile_id="0" * 32)).profile_id == final.id
    # the engine in the request still wins, for that build only
    row = get(mgr, mgr.request_build(proj.id, None, "lualatex", profile_id=final.id))
    assert row.engine == "lualatex" and get_profile(conn, final.id).engine == "xelatex"


def test_a_stale_profile_falls_back_to_the_selected_pair(mgr, proj, conn):
    """Ruling 15 (after ruling 2): a profile_id that no longer exists builds the selected main file with its
    last profile; with a root given, or with no main file selected, it is still not found."""
    main = _main(conn, proj)
    gone = create_profile(conn, main.id, name="Gone")
    final = create_profile(conn, main.id, name="Final")
    select_profile(conn, proj.id, final.id)
    delete_profile(conn, gone.id)
    row = get(mgr, mgr.request_build(proj.id, None, None, profile_id=gone.id))
    assert (row.root, row.root_id, row.profile_id) == ("main.tex", main.id, final.id)
    with pytest.raises(NotFound):
        mgr.request_build(proj.id, "main.tex", None, profile_id=gone.id)
    conn.execute("UPDATE projects SET default_root_id = NULL WHERE id = ?", (proj.id,))
    with pytest.raises(NotFound):
        mgr.request_build(proj.id, None, None, profile_id=gone.id)


def test_other_projects_profile_is_refused(mgr, proj, other_proj, conn):
    theirs = _main(conn, other_proj).profiles[0]
    with pytest.raises(NotFound):
        mgr.request_build(proj.id, None, None, profile_id=theirs.id)


def test_build_of_a_file_naming_its_root_builds_the_root(mgr, proj, conn):
    write(proj, "chapters/one.tex", "% !TEX root = ../main.tex\nChapter.\n")
    row = get(mgr, mgr.request_build(proj.id, "chapters/one.tex", None))
    assert (row.root, row.profile_id) == ("main.tex", _main(conn, proj).last_profile_id)
    assert [m.rel_path for m in list_main_files(conn, proj.id)] == ["main.tex"]


def test_snapshot_frozen_at_request(mgr, proj, other_proj, conn, fake):
    """Review Focus 1: editing the profile while its build is queued changes nothing for that build."""
    profile = _main(conn, proj).profiles[0]
    update_profile(conn, profile.id, engine="pdflatex", timeout_s=99, extra_args=["-halt-on-error"])
    fake.block = True
    running = mgr.request_build(other_proj.id, None, None)
    wait_status(mgr, running, "running")
    queued = mgr.request_build(proj.id, None, None)
    update_profile(conn, profile.id, engine="lualatex", timeout_s=500, extra_args=[], job_name="later")
    fake.block = False
    row = wait_finished(mgr, queued)
    cmd, timeout_s, _ = fake.calls[-1]
    assert row.status == "succeeded" and row.engine == "pdflatex" and row.job_name == "main"
    assert cmd.argv[1] == "-pdf" and cmd.job_name == "main" and timeout_s == 99
    assert any(a.startswith("$pdflatex=") and "-halt-on-error %O %S" in a for a in cmd.argv)


def test_profile_timeout_memory_and_job_name_reach_the_runner(mgr, proj, conn, fake):
    profile = _main(conn, proj).profiles[0]
    update_profile(conn, profile.id, timeout_s=77, memory_mb=2048, job_name="handout")
    r = run(mgr, proj)
    cmd, timeout_s, memory_mb = fake.calls[-1]
    assert (timeout_s, memory_mb, cmd.job_name, r.job_name) == (77, 2048, "handout", "handout")
    assert "-jobname=handout" in cmd.argv and r.status == "succeeded"
    assert (out_dir(mgr, proj) / "handout.pdf").is_file() and out_dir(mgr, proj).name == f"_p-{profile.id[:8]}"


def test_deleted_selected_profile_falls_back(mgr, proj, conn):
    """Review Focus 2: a stale or missing selected profile falls back; no main file at all is NoRootFile."""
    main = _main(conn, proj)
    final = create_profile(conn, main.id, name="Final")
    select_profile(conn, proj.id, final.id)
    # root_files.profile_id has no foreign key (a column of 0001): a profile deleted behind the app's back leaves it stale.
    conn.execute("DELETE FROM build_profiles WHERE id = ?", (final.id,))
    assert _main(conn, proj).last_profile_id == final.id
    row = get(mgr, mgr.request_build(proj.id, None, None))
    assert row.profile_id == main.profiles[0].id
    conn.execute("UPDATE root_files SET profile_id = NULL WHERE id = ?", (main.id,))  # none remembered
    assert get(mgr, mgr.request_build(proj.id, None, None)).profile_id == main.profiles[0].id
    other = create_profile(conn, main.id, name="Other")
    select_profile(conn, proj.id, other.id)
    delete_profile(conn, other.id)
    assert get(mgr, mgr.request_build(proj.id, None, None)).profile_id == main.profiles[0].id
    remove_main_file(conn, proj.id, main.id)
    with pytest.raises(NoRootFile):
        mgr.request_build(proj.id, None, None)


def test_stored_args_invalid_after_trust_change(mgr, proj, conn, fake):
    update_project(conn, proj.id, trust="trusted")
    profile = _main(conn, proj).profiles[0]
    update_profile(conn, profile.id, extra_args=["-halt-on-error", "-draftmode"])
    update_project(conn, proj.id, trust="restricted")
    r = run(mgr, proj)
    assert r.status == "failed" and r.failure_code == "profile_args_refused" and fake.calls == []
    [p] = problems(mgr, r.id)
    assert (p.severity, p.category, p.detail) == ("error", "profile_args_refused", {"arg": "-draftmode"})
    assert "-draftmode" in p.message
    assert wait_event(mgr, r.id)["failure_code"] == "profile_args_refused"


def test_agent_build_drops_args_its_trust_does_not_allow(mgr, proj, conn, fake):
    update_project(conn, proj.id, trust="trusted")
    update_profile(conn, _main(conn, proj).profiles[0].id, extra_args=["-halt-on-error", "-draftmode"])
    b = mgr.request_build(proj.id, None, None, trust_override="restricted")
    assert wait_finished(mgr, b).status == "succeeded"
    code = next(a for a in fake.calls[-1][0].argv if a.startswith("$pdflatex="))
    assert "-halt-on-error %O %S" in code and "-draftmode" not in code


def test_bib_mode_none_skips_the_bibliography_preflight(mgr, proj, conn, fake, tree):
    write(proj, "main.tex", "\\documentclass{article}\\begin{document}\\bibliography{zz_nope}\\end{document}")
    update_profile(conn, _main(conn, proj).profiles[0].id, bib_mode="none")
    r = run(mgr, proj)
    assert r.status == "succeeded" and tree.looked_up == [] and "-bibtex-" in fake.calls[-1][0].argv


@pytest.mark.parametrize("mode", ["always"])
def test_a_forced_bibliography_run_makes_a_missing_bib_an_error_even_with_a_bbl(mgr, proj, conn, fake, tree, mode):
    # The mode makes latexmk run the tool even while a .bib is missing, and Biber would then look the name
    # up with MiKTeX's installer on: the build stops before the compile.
    write(proj, "main.tex", "\\documentclass{article}\\begin{document}\\bibliography{zz_nope}\\end{document}")
    write(proj, "main.bbl", "\\begin{thebibliography}{1}\\end{thebibliography}")
    update_profile(conn, _main(conn, proj).profiles[0].id, bib_mode=mode)
    r = run(mgr, proj)
    assert r.status == "failed" and fake.calls == []
    assert [(p.severity, p.category) for p in problems(mgr, r.id)] == [("error", "missing_bib")]


def test_two_profiles_build_in_separate_folders(mgr, proj, conn, fake):
    main = _main(conn, proj)
    final = create_profile(conn, main.id, name="Final")
    run(mgr, proj)
    select_profile(conn, proj.id, final.id)
    run(mgr, proj)
    a, b = (c[0].out_dir for c in fake.calls)
    assert a != b and a.parent == b.parent
    assert {a.name, b.name} == {f"_p-{main.profiles[0].id[:8]}", f"_p-{final.id[:8]}"}


def _main_file_count(mgr, proj):
    c = connect(mgr.paths.db_file)
    try:
        return c.execute("SELECT COUNT(*) FROM root_files WHERE project_id = ?", (proj.id,)).fetchone()[0]
    finally:
        c.close()


def _changed_events(mgr, proj):
    return [p for t, p in mgr.hub.events if t == "projects.changed" and p["project_id"] == proj.id]


def test_a_new_main_file_or_default_profile_publishes_main_files_changed(mgr, proj, conn):
    write(proj, "other.tex", DOC)
    before = len(_changed_events(mgr, proj))
    wait_finished(mgr, mgr.request_build(proj.id, "other.tex", None))  # other.tex becomes a main file
    assert _changed_events(mgr, proj)[before:] == [{"project_id": proj.id, "kind": "main_files"}]
    wait_finished(mgr, mgr.request_build(proj.id, "other.tex", None))  # nothing new: nothing published
    assert len(_changed_events(mgr, proj)) == before + 1
    main = next(m for m in list_main_files(conn, proj.id) if m.rel_path == "other.tex")
    conn.execute("DELETE FROM build_profiles WHERE root_id = ?", (main.id,))
    wait_finished(mgr, mgr.request_build(proj.id, "other.tex", None))  # a Default profile is created again
    assert len(_changed_events(mgr, proj)) == before + 2


def test_a_refused_request_leaves_no_main_file_behind(mgr, proj, monkeypatch):
    write(proj, "other.tex", DOC)
    start, events = _main_file_count(mgr, proj), len(_changed_events(mgr, proj))
    monkeypatch.setattr("studio.build.manager.require_tex", raise_(TexNotFound("no tex", {"missing": ["latexmk"]})))
    with pytest.raises(TexNotFound):
        mgr.request_build(proj.id, "other.tex", None)
    assert _main_file_count(mgr, proj) == start
    monkeypatch.setattr("studio.build.manager.require_tex", lambda *a, **k: None)
    with pytest.raises(InvalidEngine):
        mgr.request_build(proj.id, "other.tex", "nonsense")
    assert _main_file_count(mgr, proj) == start
    assert len(_changed_events(mgr, proj)) == events


def test_refused_stored_args_that_fail_the_pattern_do_not_become_an_infrastructure_error(mgr, proj, conn, fake):
    update_project(conn, proj.id, trust="trusted")
    profile = _main(conn, proj).profiles[0]
    conn.execute("UPDATE build_profiles SET extra_args = ? WHERE id = ?", ('["bad arg with spaces"]', profile.id))
    r = run(mgr, proj)
    assert r.status == "failed" and r.failure_code == "profile_args_refused" and fake.calls == []
