"""The junction a build of a non-ANSI-named project goes through (spec: Plan 6b parked items, section 2)."""
import _winapi
import hashlib
import os
import time
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import raise_

from studio.build import winacl
from studio.build.links import make_link, remove_link, sweep_links
from studio.build.manager import BuildManager, project_relative_file
from studio.build.outputs import output_dir_for, prepare_output, remove_project_output
from studio.build.store import get_build, get_problems
from studio.config import link_root, links_in_app_data
from studio.db import connect
from studio.files.drafts import Draft, write_draft
from studio.projects.registry import forget_project, open_project


def _junction(link, target):
    _winapi.CreateJunction(str(target), str(link))


def _folder_with(path: Path, name: str = "keep.txt") -> Path:
    path.mkdir(parents=True)
    (path / name).write_text("keep")
    return path


def test_make_link_points_at_the_target(tmp_path):
    target = _folder_with(tmp_path / "proj")
    link = make_link(tmp_path / "links", "p1", target)
    assert link == tmp_path / "links" / "p1"
    assert os.path.isjunction(link)
    assert os.path.realpath(link) == os.path.realpath(target)


def test_a_file_named_through_the_link_maps_to_the_project(tmp_path):
    """A log names a file found through TEXINPUTS by its absolute path, here the link's: it is the project's file."""
    target = tmp_path / "proj"
    (target / "chapters").mkdir(parents=True)
    (target / "chapters" / "one.tex").write_text("x")
    link = make_link(tmp_path / "links", "p1", target)
    assert project_relative_file(str(link / "chapters" / "one.tex"), "", target) == "chapters/one.tex"
    assert project_relative_file(str(link / "chapters" / "one.tex").replace("\\", "/"), "", target) == "chapters/one.tex"


def test_make_link_replaces_a_leftover_junction(tmp_path):
    old = _folder_with(tmp_path / "old")
    target = _folder_with(tmp_path / "proj")
    (tmp_path / "links").mkdir()
    _junction(tmp_path / "links" / "p1", old)
    link = make_link(tmp_path / "links", "p1", target)
    assert os.path.realpath(link) == os.path.realpath(target)
    assert (old / "keep.txt").read_text() == "keep"


def test_make_link_leaves_a_leftover_folder_and_fails(tmp_path):
    """An entry of that name that is not a junction is never removed: no link, and the build keeps today's message."""
    target = _folder_with(tmp_path / "proj")
    left = _folder_with(tmp_path / "links" / "p1")
    with pytest.raises(OSError):
        make_link(tmp_path / "links", "p1", target)
    assert (left / "keep.txt").read_text() == "keep" and not os.path.isjunction(left)


def test_make_link_refuses_a_links_folder_that_is_a_junction(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    target = _folder_with(tmp_path / "proj")
    _junction(tmp_path / "links", elsewhere)
    with pytest.raises(OSError):
        make_link(tmp_path / "links", "p1", target)
    assert list(elsewhere.iterdir()) == []


def test_make_link_mismatch_removes_the_link(tmp_path, monkeypatch):
    target = _folder_with(tmp_path / "proj")
    monkeypatch.setattr(os, "readlink", lambda p: "\\\\?\\" + str(tmp_path / "other"))
    with pytest.raises(RuntimeError):
        make_link(tmp_path / "links", "p1", target)
    assert list((tmp_path / "links").iterdir()) == []
    assert (target / "keep.txt").read_text() == "keep"


def test_make_link_refuses_a_unc_target(tmp_path):
    """Windows makes a junction to a reachable share, but nothing opens through it: refused before any link."""
    with pytest.raises(OSError):
        make_link(tmp_path / "links", "p1", Path("\\\\localhost\\C$\\nowhere"))
    assert not (tmp_path / "links").exists()


def test_make_link_refuses_a_network_drive(tmp_path, monkeypatch):
    target = _folder_with(tmp_path / "proj")
    monkeypatch.setattr("studio.build.links._drive_type", lambda p: 4)  # DRIVE_REMOTE, as for a mapped drive
    with pytest.raises(OSError):
        make_link(tmp_path / "links", "p1", target)
    assert not (tmp_path / "links").exists()


@pytest.mark.parametrize("failure", ["samefile raises", "samefile false", "readlink raises"])
def test_make_link_removes_the_link_when_a_check_fails(tmp_path, monkeypatch, failure):
    target = _folder_with(tmp_path / "proj")
    if failure == "samefile raises":
        monkeypatch.setattr(os.path, "samefile", raise_(OSError(22, "The filename is not valid")))
    elif failure == "samefile false":
        monkeypatch.setattr(os.path, "samefile", lambda a, b: False)
    else:
        monkeypatch.setattr(os, "readlink", raise_(OSError(5, "Access is denied")))
    with pytest.raises(OSError):
        make_link(tmp_path / "links", "p1", target)
    assert list((tmp_path / "links").iterdir()) == []
    assert (target / "keep.txt").read_text() == "keep"


USER, OTHER = "S-1-5-21-1-2-3-1001", "S-1-5-21-1-2-3-1002"


@pytest.fixture
def owners(monkeypatch):
    """Faked owners by path (the current user's unless set); make_owner_only is recorded and makes USER the owner.
    Not elevated unless the test says so (default_owner_sid)."""
    table, taken = {}, []

    def owner_only(p):
        taken.append(Path(p))
        table[os.path.normcase(str(p))] = USER

    monkeypatch.setattr(winacl, "current_user_sid", lambda: USER)
    monkeypatch.setattr(winacl, "default_owner_sid", lambda: USER)
    monkeypatch.setattr(winacl, "owner_sid", lambda p: table.get(os.path.normcase(str(p)), USER))
    monkeypatch.setattr(winacl, "make_owner_only", owner_only)
    return lambda p, sid: table.__setitem__(os.path.normcase(str(p)), sid), taken


@pytest.mark.parametrize("elevated", [False, True])
def test_make_link_makes_an_administrators_folder_the_users(tmp_path, owners, monkeypatch, elevated):
    """A links folder an elevated run made becomes the user's alone, also when this run is elevated, so that a
    later run that is not can use it."""
    set_owner, taken = owners
    if elevated:
        monkeypatch.setattr(winacl, "default_owner_sid", lambda: winacl.ADMINISTRATORS)
    (tmp_path / "links").mkdir()
    set_owner(tmp_path / "links", winacl.ADMINISTRATORS)
    target = _folder_with(tmp_path / "proj")
    link = make_link(tmp_path / "links", "p1", target, in_app_data=True)
    assert taken == [tmp_path / "links"]
    assert os.path.realpath(link) == os.path.realpath(target)


def test_make_link_still_refuses_a_links_folder_another_user_owns(tmp_path, owners):
    set_owner, taken = owners
    (tmp_path / "links").mkdir()
    set_owner(tmp_path / "links", OTHER)
    target = _folder_with(tmp_path / "proj")
    with pytest.raises(OSError):
        make_link(tmp_path / "links", "p1", target, in_app_data=True)
    assert taken == [] and list((tmp_path / "links").iterdir()) == []


def test_make_link_fails_as_today_when_windows_refuses_the_change(tmp_path, owners, monkeypatch):
    set_owner, _ = owners
    (tmp_path / "links").mkdir()
    set_owner(tmp_path / "links", winacl.ADMINISTRATORS)
    monkeypatch.setattr(winacl, "make_owner_only", raise_(OSError(5, "Access is denied")))
    target = _folder_with(tmp_path / "proj")
    with pytest.raises(OSError):
        make_link(tmp_path / "links", "p1", target, in_app_data=True)
    assert list((tmp_path / "links").iterdir()) == []


def test_make_link_never_changes_a_links_folder_that_is_a_junction(tmp_path, owners):
    set_owner, taken = owners
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _junction(tmp_path / "links", elsewhere)
    set_owner(tmp_path / "links", winacl.ADMINISTRATORS)
    with pytest.raises(OSError):
        make_link(tmp_path / "links", "p1", _folder_with(tmp_path / "proj"), in_app_data=True)
    assert taken == [] and list(elsewhere.iterdir()) == []


def test_sweep_makes_an_administrators_folder_the_users_and_sweeps_it(tmp_path, owners):
    set_owner, taken = owners
    target = _folder_with(tmp_path / "proj")
    (tmp_path / "links").mkdir()
    _junction(tmp_path / "links" / "p1", target)
    set_owner(tmp_path / "links", winacl.ADMINISTRATORS)
    sweep_links(tmp_path / "links", in_app_data=True)
    assert taken == [tmp_path / "links"] and list((tmp_path / "links").iterdir()) == []
    assert (target / "keep.txt").read_text() == "keep"


@pytest.mark.parametrize("case", ["another user's", "change refused"])
def test_sweep_leaves_a_links_folder_it_cannot_make_the_users(tmp_path, owners, monkeypatch, case):
    """Nothing is removed and nothing escapes: the sweep runs at start-up."""
    set_owner, taken = owners
    target = _folder_with(tmp_path / "proj")
    (tmp_path / "links").mkdir()
    _junction(tmp_path / "links" / "p1", target)
    if case == "another user's":
        set_owner(tmp_path / "links", OTHER)
    else:
        set_owner(tmp_path / "links", winacl.ADMINISTRATORS)
        monkeypatch.setattr(winacl, "make_owner_only", raise_(OSError(5, "Access is denied")))
    sweep_links(tmp_path / "links", in_app_data=True)
    assert os.path.isjunction(tmp_path / "links" / "p1")
    assert (target / "keep.txt").read_text() == "keep"
    if case == "another user's":
        assert taken == []


def test_the_programdata_fallback_is_never_adopted(tmp_path, owners):
    """There another user could have moved an Administrators-owned folder into place and kept a handle on it:
    refused at a build and not swept, as start-up refuses it."""
    set_owner, taken = owners
    target = _folder_with(tmp_path / "proj")
    (tmp_path / "links").mkdir()
    _junction(tmp_path / "links" / "old", target)
    set_owner(tmp_path / "links", winacl.ADMINISTRATORS)
    with pytest.raises(OSError):
        make_link(tmp_path / "links", "p1", target)
    sweep_links(tmp_path / "links")
    assert taken == [] and sorted(p.name for p in (tmp_path / "links").iterdir()) == ["old"]


def test_a_links_folder_made_elevated_is_the_users_for_real(tmp_path):
    if winacl.default_owner_sid() == winacl.current_user_sid():
        pytest.skip("runs only elevated (the cloud runner is); here new folders are already the user's")
    make_link(tmp_path / "links", "p1", _folder_with(tmp_path / "proj"), in_app_data=True)
    assert winacl.owner_sid(tmp_path / "links") == winacl.current_user_sid()

def test_remove_and_sweep_leave_non_links_alone(tmp_path):
    links = tmp_path / "links"
    t1, t2 = _folder_with(tmp_path / "t1"), _folder_with(tmp_path / "t2")
    real = _folder_with(links / "real")
    _junction(links / "j1", t1)
    _junction(links / "j2", t2)
    remove_link(real)  # not a junction: left
    assert (real / "keep.txt").exists()
    remove_link(links / "j1")
    assert not os.path.lexists(links / "j1")
    sweep_links(links)
    assert sorted(p.name for p in links.iterdir()) == ["real"] and (real / "keep.txt").exists()
    assert (t1 / "keep.txt").exists() and (t2 / "keep.txt").exists()
    sweep_links(tmp_path / "missing")  # a missing folder is fine
    sweep_links(None)


def test_no_cleanup_enters_a_link(conn, paths, tmp_path):
    canary = _folder_with(tmp_path / "canary", "canary.txt")
    folder = _folder_with(tmp_path / "proj", "main.tex")
    proj = open_project(conn, paths, folder)
    write_draft(paths, proj.id, Draft("main.tex", "x", None, "utf-8", "lf", "2026-12-12T00:00:00+00:00"))
    out = output_dir_for(paths.output_root, proj.output_slug, "main.tex", None)
    prepare_output(out, "pdflatex", "main", paths.output_root / proj.output_slug)
    app_data = [paths.history / proj.id, paths.previews / proj.id, paths.drafts / proj.id, out]
    for d in app_data:
        d.mkdir(parents=True, exist_ok=True)
        _junction(d / "link", canary)
    forget_project(conn, paths, proj.id, discard_drafts=True)
    assert (canary / "canary.txt").read_text() == "keep"
    assert [d for d in app_data if os.path.lexists(d)] == []  # each delete ran

    other = output_dir_for(paths.output_root, "other", "main.tex", None)
    prepare_output(other, "pdflatex", "main", paths.output_root / "other")
    _junction(other / "link", canary)
    remove_project_output(paths.output_root, "other")
    assert (canary / "canary.txt").read_text() == "keep" and not os.path.lexists(other)

    paths.links.mkdir(parents=True, exist_ok=True)
    _junction(paths.links / proj.id, canary)
    sweep_links(paths.links)
    assert (canary / "canary.txt").read_text() == "keep" and list(paths.links.iterdir()) == []


def test_link_root_follows_the_build_root_rule(tmp_path):
    data = tmp_path / "LocalLaTeXStudio"
    assert link_root(data) == (data / "links", None)
    folder, reason = link_root(tmp_path / "Zoë" / "LocalLaTeXStudio")
    sid_hash = hashlib.sha256(winacl.current_user_sid().encode("utf-8")).hexdigest()[:12]
    assert reason == "not ascii"
    assert folder == tmp_path / "programdata" / "LocalLaTeXStudio" / "links" / sid_hash and folder.is_dir()


def test_paths_carry_the_link_root(paths):
    assert paths.links == paths.data / "links" and links_in_app_data(paths)
    assert not links_in_app_data(replace(paths, links=paths.data.parent / "programdata" / "links" / "0123456789ab"))
    assert not links_in_app_data(replace(paths, links=None))


def test_startup_sweeps_leftover_links(paths, tmp_path):
    from studio.api.app import create_app

    target = _folder_with(tmp_path / "proj")
    paths.links.mkdir(parents=True)
    _junction(paths.links / "p1", target)
    create_app(paths, "T0KEN", 8765, check_tex_on_start=False)
    assert not os.path.lexists(paths.links / "p1")
    assert (target / "keep.txt").read_text() == "keep"


def test_startup_adopts_and_sweeps_a_links_folder_an_elevated_run_left(paths, tmp_path, owners):
    from studio.api.app import create_app

    set_owner, taken = owners
    target = _folder_with(tmp_path / "proj")
    paths.links.mkdir(parents=True)
    _junction(paths.links / "p1", target)
    set_owner(paths.links, winacl.ADMINISTRATORS)
    create_app(paths, "T0KEN", 8765, check_tex_on_start=False)
    assert taken == [paths.links] and not os.path.lexists(paths.links / "p1")
    assert (target / "keep.txt").read_text() == "keep"


# ---- real MiKTeX (the installer is off in every command: build_command) ----------------------------------

TERMINAL = {"succeeded", "succeeded_with_warnings", "failed", "cancelled", "timed_out"}


class _Hub:
    def publish(self, type, payload):
        pass


@pytest.fixture
def real_mgr(paths):
    m = BuildManager(paths, _Hub())  # the real runner and the real require_tex
    m.start()
    yield m
    m.stop()


def _project(conn, paths, folder: Path, files: dict):
    for rel, text in files.items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text, encoding="utf-8")
    return open_project(conn, paths, folder)


def _build(mgr, proj, engine=None, root=None, timeout=240):
    """The finished build and its problems, once the worker is idle (the link is removed after build.finished)."""
    b = mgr.request_build(proj.id, root, engine)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        c = connect(mgr.paths.db_file)
        try:
            row = get_build(c, b)
            if row.status in TERMINAL and not mgr.busy():
                return row, get_problems(c, b)
        finally:
            c.close()
        time.sleep(0.1)
    mgr.cancel(b)
    raise AssertionError("the build took more than %d s" % timeout)


def _links_left(paths) -> list:
    return list(paths.links.iterdir()) if paths.links.exists() else []


@pytest.mark.tex
def test_non_ansi_project_builds_through_a_link(monkeypatch, conn, paths, tmp_path, real_mgr, non_cjk_ansi):
    monkeypatch.setattr("studio.build.command.short_path", lambda path: path)  # as on a drive without 8.3 names
    proj = _project(conn, paths, tmp_path / "日本", {
        "main.tex": "\\documentclass{article}\n\\begin{document}\n\\input{chapters/one}\n\\end{document}\n",
        "chapters/one.tex": "First line.\n\nSecond \\undefinedthing line.\n",
    })
    row, ps = _build(real_mgr, proj, "pdflatex")
    out = output_dir_for(paths.output_root, proj.output_slug, "main.tex", row.profile_id)
    assert (out / "main.pdf").is_file()
    assert [(p.file, p.line) for p in ps if p.severity == "error"] == [("chapters/one.tex", 3)]
    assert "\\undefinedthing" in next(p.message for p in ps if p.severity == "error")
    assert _links_left(paths) == []


@pytest.mark.tex
def test_non_ansi_subfolder_still_not_reachable(monkeypatch, conn, paths, tmp_path, real_mgr, non_cjk_ansi):
    monkeypatch.setattr("studio.build.command.short_path", lambda path: path)
    proj = _project(conn, paths, tmp_path / "proj", {
        "日本/main.tex": "\\documentclass{article}\n\\begin{document}\nHello\n\\end{document}\n"})
    row, ps = _build(real_mgr, proj, "pdflatex", "日本/main.tex")
    assert row.status == "failed" and [p.category for p in ps] == ["path_not_reachable"]
    assert ps[0].detail == {"folder": "日本"}
    assert _links_left(paths) == []


BIBTEX_DOC = ("\\documentclass{article}\n\\begin{document}\nA \\cite{k}.\n"
              "\\bibliographystyle{plain}\n\\bibliography{refs}\n\\end{document}\n")
BIBER_DOC = ("\\documentclass{article}\n\\usepackage[backend=biber]{biblatex}\n\\addbibresource{refs.bib}\n"
             "\\begin{document}\nA \\cite{k}.\n\\printbibliography\n\\end{document}\n")
GOOD_BIB = "@book{k, author={A B}, title={T}, publisher={P}, year={2020}}\n"


@pytest.mark.tex
@pytest.mark.skipif(not os.environ.get("MYLATEX_TEST_NO83_DIR"),
                    reason="needs MYLATEX_TEST_NO83_DIR, a folder on a drive without 8.3 short names (CI)")
@pytest.mark.parametrize("tool", ["bibtex", "biber"])
@pytest.mark.parametrize("engine", ["pdflatex", "xelatex", "lualatex"])
def test_non_ansi_project_builds_on_a_drive_without_short_names(conn, paths, real_mgr, non_cjk_ansi, engine, tool):
    folder = Path(os.environ["MYLATEX_TEST_NO83_DIR"]) / f"日本 {engine} {tool}"
    folder.mkdir(parents=True, exist_ok=True)
    proj = _project(conn, paths, folder, {"main.tex": BIBTEX_DOC if tool == "bibtex" else BIBER_DOC,
                                          "refs.bib": GOOD_BIB})
    row, ps = _build(real_mgr, proj, engine)
    assert row.status in ("succeeded", "succeeded_with_warnings"), [(p.category, p.message) for p in ps]
    assert [p for p in ps if p.severity == "error"] == []
    assert _links_left(paths) == []
