"""Carrying out a planned move (spec 5.2): everything follows, and any failure puts everything back."""
import os
import sqlite3
import threading
from dataclasses import replace
from pathlib import Path

import pytest

from studio.agent import changes
from studio.agent.changes import Change, _insert
from studio.build.store import create_build, save_inputs, save_problems
from studio.diagnostics.problems import Problem
from studio.errors import (FileLocked, FileOperationFailed, MoveChanged, MoveIncomplete, NotFound, TargetExists,
                           TrashUnavailable)
from studio.files import drafts, move
from studio.files.atomic import atomic_write_bytes, hash_bytes
from studio.files.drafts import Draft, _file, list_drafts, move_draft, undo_move_draft, write_draft
from studio.files.history import list_entries, read_entry, record
from studio.files.move import Item, apply_move, plan_move
from studio.files.pathguard import path_mover
from studio.files.save import recent_writes
from studio.projects import registry
from studio.projects.profiles import add_main_file, create_profile, list_main_files, select_profile
from studio.projects.registry import get_project, open_project
from studio.session import Session, TabState, WindowState, load_session, move_session_paths, save_session

MAIN = "\\documentclass{article}\n\\begin{document}\n\\input{ch/one}\n\\includegraphics{plot}\n\\end{document}\n"
TABLES = ("projects", "root_files", "build_profiles", "history_entries", "agent_changes", "build_inputs", "problems")


class NoWindows:
    def most_recent_window(self, project_id, path):
        return None


class Hub:
    def publish(self, type, payload):
        pass


@pytest.fixture(autouse=True)
def recycled(monkeypatch):
    """What was sent to the Recycle Bin, as (name, content); the file is really gone afterwards."""
    sent = []

    def send(path):
        sent.append((Path(path).name, Path(path).read_bytes()))
        os.unlink(path)
    monkeypatch.setattr(move, "send2trash", send)
    return sent


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "thesis"
    put(folder, "main.tex", MAIN.encode())
    put(folder, "ch/one.tex", b"new\ntext\n")
    put(folder, "ch/deep/two.tex", b"new\ntwo\n")
    put(folder, "plot.png", b"new plot")
    for name in ("parts", "figures"):
        (folder / name).mkdir()
    return folder


@pytest.fixture
def project(conn, paths, root):
    return open_project(conn, paths, root)


@pytest.fixture
def run(conn, paths, project):
    def go(*items, on_clash=None, update=True):
        plan = plan_move(conn, paths, project, [Item(*i) for i in items], on_clash or {})
        assert not plan.clashes and not plan.blocked
        return apply_move(conn, paths, project, plan, update)
    return go


def put(root: Path, rel: str, data: bytes = b"x") -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_bytes(data)


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def keep_work(conn, paths, project, rel: str) -> None:
    """History, a leftover draft, a pending agent change, a build input, a problem and a tab for the file."""
    for text in (b"v1", b"v2"):
        record(conn, paths, project.id, rel, text, "before_save")
    write_draft(paths, project.id, Draft(rel, "unsaved é", None, "utf-8", "lf", "2026-12-23T00:00:00+00:00"))
    _insert(conn, Change(f"c-{rel}", project.id, rel, "s", "Agent", "blue", "tidy", "2026-12-23T00:00:00+00:00",
                         "old\n", "new\n", 1, 1, 1, 0, "pending"))
    build = f"b-{rel}"
    create_build(conn, build, project.id, "main.tex", "pdflatex")
    save_inputs(conn, build, ["main.tex", rel])
    save_problems(conn, build, [Problem("error", "other", rel, 3, "x"), Problem("error", "other", None, None, "y")])
    session = load_session(paths) or Session(windows=[])
    session.windows.append(WindowState(project_id=project.id, active_tab=rel, tabs=[
        TabState(path="main.tex", line=1, column=1, scroll_top=0),
        TabState(path=rel, line=7, column=3, scroll_top=40)]))
    session.windows.append(WindowState(project_id="another", active_tab=rel, tabs=[
        TabState(path=rel, line=1, column=1, scroll_top=0)]))
    save_session(paths, session)


def held(conn, paths, project, rel: str) -> dict:
    """What `keep_work` made, as found under this path now."""
    def count(sql: str) -> int:
        return conn.execute(f"SELECT COUNT(*) FROM {sql} = ?", (rel,)).fetchone()[0]
    windows = [w for w in load_session(paths).windows if w.project_id == project.id]
    return {"history": len(list_entries(conn, project.id, rel)),
            "drafts": [d.content for d in list_drafts(paths, project.id) if d.rel_path == rel],
            "changes": count("agent_changes WHERE rel_path"), "inputs": count("build_inputs WHERE rel_path"),
            "problems": count("problems WHERE file"),
            "tabs": [(t.line, t.column, t.scroll_top) for w in windows for t in w.tabs if t.path == rel],
            "active": sum(w.active_tab == rel for w in windows)}


ALL = {"history": 2, "drafts": ["unsaved é"], "changes": 1, "inputs": 1, "problems": 1, "tabs": [(7, 3, 40)],
       "active": 1}
NONE = {"history": 0, "drafts": [], "changes": 0, "inputs": 0, "problems": 0, "tabs": [], "active": 0}


def state(project, conn, paths) -> dict:
    root = Path(project.path)

    def files(folder: Path) -> dict:
        return {p.relative_to(folder).as_posix(): p.read_bytes() if p.is_file() else None for p in folder.rglob("*")}
    return {"files": files(root), "drafts": files(paths.drafts), "session": paths.session_file.read_bytes(),
            "history": {k: v for k, v in files(paths.history).items() if v is not None},
            **{t: sorted(map(repr, map(tuple, conn.execute(f"SELECT rowid, * FROM {t}")))) for t in TABLES}}


def fail_on(monkeypatch, target, name: str, call: int, exc: BaseException, after: bool = False) -> None:
    """The `call`-th call of target.name raises; with `after`, once it has done its work. Later calls work."""
    real, calls = getattr(target, name), []

    def wrapper(*args, **kwargs):
        calls.append(1)
        if len(calls) != call:
            return real(*args, **kwargs)
        if after:
            real(*args, **kwargs)
        raise exc
    monkeypatch.setattr(target, name, wrapper)


def raise_(exc: BaseException):
    def raiser(*args, **kwargs):
        raise exc
    return raiser


# ---- What follows -----------------------------------------------------------------------------

@pytest.mark.parametrize("item, old, new", [
    (("ch/one.tex", "parts/one.tex"), "ch/one.tex", "parts/one.tex"),
    (("ch", "parts/ch"), "ch/deep/two.tex", "parts/ch/deep/two.tex")], ids=["file", "folder"])
def test_everything_follows(run, conn, paths, project, root, item, old, new):
    keep_work(conn, paths, project, old)
    keep_work(conn, paths, project, "ch-other.tex")  # starts like the folder
    result = run(item)
    assert result.moves == (Item(*item),) and not result.main_files_moved and result.kept_aside == ()
    assert held(conn, paths, project, old) == NONE
    assert held(conn, paths, project, new) == ALL
    assert held(conn, paths, project, "ch-other.tex") == ALL
    assert [w.active_tab for w in load_session(paths).windows if w.project_id == "another"] == [old, "ch-other.tex"]
    assert not (root / old).exists() and (root / new).read_bytes().startswith(b"new\n")

    _file(paths, project.id, new).unlink()  # a draft would stop the undo
    changes.undo(conn, paths, NoWindows(), Hub(), f"c-{old}")
    assert (root / new).read_bytes().startswith(b"old\n")


def test_rows_of_another_project_stay(run, conn, paths, project, tmp_path):
    put(tmp_path, "other/ch/one.tex")
    other = open_project(conn, paths, tmp_path / "other")
    keep_work(conn, paths, other, "ch/one.tex")
    before = held(conn, paths, other, "ch/one.tex")
    run(("ch/one.tex", "parts/one.tex"))
    assert held(conn, paths, other, "ch/one.tex") == before


def test_moved_main_file_keeps_id_profiles_and_selection(run, conn, project):
    main, = list_main_files(conn, project.id)
    final = create_profile(conn, main.id, name="Final", engine="xelatex")
    select_profile(conn, project.id, final.id)
    before, = list_main_files(conn, project.id)
    assert run(("main.tex", "parts/main.tex")).main_files_moved
    after, = list_main_files(conn, project.id)
    assert after.rel_path == "parts/main.tex"
    assert (after.id, after.profiles, after.last_profile_id) == (before.id, before.profiles, final.id)
    assert get_project(conn, project.id).default_root == "parts/main.tex"


@pytest.mark.parametrize("selected", ["moved", "missing"])
def test_move_onto_path_of_a_missing_main_file(run, conn, project, selected):
    missing = add_main_file(conn, project.id, "parts/Main.tex")
    moved = next(m for m in list_main_files(conn, project.id) if m.rel_path == "main.tex")
    profile = create_profile(conn, moved.id, name="Mine")
    select_profile(conn, project.id, profile.id if selected == "moved" else missing.last_profile_id)
    assert run(("main.tex", "parts/main.tex")).main_files_moved
    left, = list_main_files(conn, project.id)
    assert (left.id, left.rel_path) == (moved.id, "parts/main.tex")
    assert [p.name for p in left.profiles] == ["Default", "Mine"]
    assert get_project(conn, project.id).default_root == "parts/main.tex"


def test_many_items_at_once(run, root):
    result = run(("plot.png", "parts/plot.png"), ("ch", "parts/ch"), update=False)
    assert len(result.moves) == 2 and names(root / "parts") == ["ch", "plot.png"]


# ---- Path updates -----------------------------------------------------------------------------

def test_update_paths_writes_exactly_the_edits(run, conn, paths, project, root):
    old = MAIN.replace("\\input", "% caf\xe9\n\\input").replace("\n", "\r\n").encode("cp1252")
    put(root, "main.tex", old)
    result = run(("ch/one.tex", "parts/one.tex"), ("plot.png", "parts/plot.png"))
    want = old.replace(b"{ch/one}", b"{parts/one}").replace(b"{plot}", b"{parts/plot}")
    assert want.count(b"parts/") == 2 and (root / "main.tex").read_bytes() == want
    assert result.edited == (("main.tex", hash_bytes(want)),)
    entry, = list_entries(conn, project.id, "main.tex")
    assert entry.reason == "before_move" and read_entry(conn, paths, project.id, entry.id)[1] == old
    assert recent_writes.was_own(root / "main.tex", hash_bytes(want))


@pytest.mark.parametrize("encode", [
    lambda t: b"\xef\xbb\xbf" + t.encode(), lambda t: b"\xff\xfe" + t.encode("utf-16-le"),
    lambda t: t.replace("\n", "\r\n", 2).encode() + b"\r\r\nend\r"], ids=["bom", "utf-16", "mixed line ends"])
def test_the_rest_of_the_file_keeps_its_bytes(run, root, encode):
    put(root, "main.tex", encode(MAIN))
    run(("ch/one.tex", "parts/one.tex"))
    assert (root / "main.tex").read_bytes() == encode(MAIN.replace("{ch/one}", "{parts/one}"))


def test_edited_file_that_also_moves(run, conn, project, root):
    put(root, "ch/one.tex", b"\\input{ch/deep/two}\n")
    result = run(("ch", "parts/ch"))
    assert (root / "parts/ch/one.tex").read_bytes() == b"\\input{parts/ch/deep/two}\n"
    assert not (root / "ch").exists()
    assert sorted(path for path, _ in result.edited) == ["main.tex", "parts/ch/one.tex"]
    assert [e.reason for e in list_entries(conn, project.id, "parts/ch/one.tex")] == ["before_move"]


def test_move_only_changes_no_text(run, conn, root):
    result = run(("ch/one.tex", "parts/one.tex"), update=False)
    assert result.edited == () and (root / "main.tex").read_bytes() == MAIN.encode()
    assert conn.execute("SELECT COUNT(*) FROM history_entries").fetchone()[0] == 0


# ---- Replacing --------------------------------------------------------------------------------

def test_replace_source_goes_to_history(run, conn, paths, project, root, recycled):
    put(root, "parts/One.tex", b"replaced")
    record(conn, paths, project.id, "parts/One.tex", b"older", "before_save")
    record(conn, paths, project.id, "ch/one.tex", b"moved", "before_save")
    result = run(("ch/one.tex", "parts/one.tex"), on_clash={"ch/one.tex": "replace"})
    assert result.kept_aside == () and recycled == []
    assert names(root / "parts") == ["one.tex"] and (root / "parts/one.tex").read_bytes() == b"new\ntext\n"
    found = [read_entry(conn, paths, project.id, e.id)[1] for e in list_entries(conn, project.id, "parts/one.tex")]
    assert found == [b"replaced", b"moved", b"older"]  # both files' histories, by date


def test_replace_other_goes_to_recycle_bin(run, conn, root, recycled):
    put(root, "parts/plot.png", b"replaced")
    assert run(("plot.png", "parts/plot.png"), on_clash={"plot.png": "replace"}).kept_aside == ()
    assert [data for _, data in recycled] == [b"replaced"]
    assert names(root / "parts") == ["plot.png"] and (root / "parts/plot.png").read_bytes() == b"new plot"


@pytest.mark.parametrize("name", ["plot.png", "one.tex"])
def test_replaced_file_that_cannot_be_removed_is_kept(run, monkeypatch, root, name):
    src = {"plot.png": "plot.png", "one.tex": "ch/one.tex"}[name]
    put(root, f"parts/{name}", b"replaced")

    def fail(*args, **kwargs):
        raise OSError("no")
    monkeypatch.setattr(move, "send2trash", fail)
    monkeypatch.setattr(Path, "unlink", lambda self, missing_ok=False, real=Path.unlink:
                        fail() if self.name.endswith(".studio-old") else real(self, missing_ok))
    result = run((src, f"parts/{name}"), on_clash={src: "replace"})
    (path, aside), = result.kept_aside
    assert path == f"parts/{name}" and (root / aside).read_bytes() == b"replaced"
    assert not (root / src).exists() and (root / "parts" / name).read_bytes() != b"replaced"


def test_replaced_file_can_be_recognised_in_the_recycle_bin(run, root, recycled):
    folder = root / "parts"
    room = move.MAX_FULL_PATH - len(str(folder)) - 1
    # A dot, the name, a dot, 12 digits and the ending; one character more leaves room for the short form only.
    fits, too_long = "a" * (room - 29) + ".png", "b" * (room - 28) + ".png"
    for name in ("plot.png", fits, too_long):
        put(root, name, b"new")
        put(folder, name, b"replaced")
        run((name, f"parts/{name}"), on_clash={name: "replace"})
    for (sent, data), start in zip(recycled, (".plot.png.", f".{fits}.", "."), strict=True):
        assert data == b"replaced" and sent.startswith(start) and sent.endswith(".studio-old")
    assert len(recycled[1][0]) == room and len(recycled[2][0]) == 24
    assert names(folder) == sorted(["plot.png", fits, too_long])


def test_replace_needs_a_recycle_bin(monkeypatch, conn, paths, project, root):
    keep_work(conn, paths, project, "ch/one.tex")
    put(root, "parts/plot.png", b"replaced")
    before = state(project, conn, paths)
    plan = plan_move(conn, paths, project, [Item("plot.png", "parts/plot.png")], {"plot.png": "replace"})
    monkeypatch.setattr(move, "_drive_type", lambda p: 4)
    with pytest.raises(TrashUnavailable):
        apply_move(conn, paths, project, plan, True)
    assert state(project, conn, paths) == before


def test_tab_of_a_replaced_file_gives_way(run, paths, project, root):
    put(root, "parts/one.tex", b"replaced")
    tabs = [TabState(path=p, line=n, column=1, scroll_top=0) for n, p in enumerate(["parts/one.tex", "ch/one.tex"], 1)]
    save_session(paths, Session(windows=[WindowState(project_id=project.id, tabs=tabs, active_tab="ch/one.tex")]))
    run(("ch/one.tex", "parts/one.tex"), on_clash={"ch/one.tex": "replace"})
    window, = load_session(paths).windows
    assert [(t.path, t.line) for t in window.tabs] == [("parts/one.tex", 2)] and window.active_tab == "parts/one.tex"


def test_build_that_used_both_files_keeps_one_input(run, conn, paths, project, root):
    put(root, "parts/plot.png", b"replaced")
    keep_work(conn, paths, project, "plot.png")
    save_inputs(conn, "b-plot.png", ["plot.png", "parts/plot.png"])
    run(("plot.png", "parts/plot.png"), on_clash={"plot.png": "replace"})
    assert [r[0] for r in conn.execute("SELECT rel_path FROM build_inputs")] == ["parts/plot.png"]


# ---- Names ------------------------------------------------------------------------------------

@pytest.mark.parametrize("item, old, new", [
    (("ch/one.tex", "ch/One.tex"), "ch/one.tex", "ch/One.tex"),
    (("ch", "CH"), "ch/deep/two.tex", "CH/deep/two.tex")], ids=["file", "folder"])
def test_case_only_rename(run, conn, paths, project, root, item, old, new):
    keep_work(conn, paths, project, old)
    run(item)
    assert held(conn, paths, project, old) == NONE and held(conn, paths, project, new) == ALL
    assert Path(item[1]).name in names((root / item[1]).parent)


def test_path_mover_tells_names_apart_as_windows_does():
    move_path = path_mover([("Stra\xdfe", "a"), ("\xc9t\xe9.tex", "b.tex")])
    assert [move_path(p) for p in ("stra\xdfe/X.tex", "strasse/x.tex", "stra\xdfe2", "\xe9T\xc9.tex")] == \
        ["a/X.tex", "strasse/x.tex", "stra\xdfe2", "b.tex"]


def test_renames_never_overwrite(conn, paths, project, root):
    """`plan_move` allows no swap or chain; one made by hand fails and is undone."""
    keep_work(conn, paths, project, "ch/one.tex")
    put(root, "ch/b.tex", b"b")
    before = state(project, conn, paths)
    plan = plan_move(conn, paths, project, [Item("ch/one.tex", "parts/one.tex")], {})
    for last in ("ch/one.tex", "ch/c.tex"):
        items = Item("ch/one.tex", "ch/b.tex"), Item("ch/b.tex", last)
        with pytest.raises(MoveChanged):
            apply_move(conn, paths, project, replace(plan, items=items), False)
        assert state(project, conn, paths) == before


# ---- Undo -------------------------------------------------------------------------------------

@pytest.fixture
def busy(conn, paths, project, root):
    """Three items that move, two edited files, a replaced text file and a replaced image, and work kept for them."""
    put(root, "main.tex", MAIN.replace("\n", "\r\n").encode())
    put(root, "appendix.tex", b"\\input{ch/one}\n\\includegraphics{plot}\n")
    put(root, "note.tex", b"note")
    put(root, "parts/note.tex", b"replaced note")
    put(root, "parts/plot.png", b"replaced plot")
    for rel in ("ch/one.tex", "ch/deep/two.tex", "plot.png"):
        keep_work(conn, paths, project, rel)
    add_main_file(conn, project.id, "ch/one.tex")
    add_main_file(conn, project.id, "parts/ch/one.tex")  # its file is missing
    items = [Item("note.tex", "parts/note.tex"), Item("ch", "parts/ch"), Item("plot.png", "parts/plot.png")]
    plan = plan_move(conn, paths, project, items, {"note.tex": "replace", "plot.png": "replace"})
    assert len({e.path for e in plan.paths.edits}) == 2 and len(plan.replaced) == 2 and not plan.blocked
    return plan


def test_the_undo_scenario_works_without_a_failure(conn, paths, project, root, busy, recycled):
    result = apply_move(conn, paths, project, busy, True)
    assert result.main_files_moved and len(result.edited) == 2 and [d for _, d in recycled] == [b"replaced plot"]
    assert names(root / "parts") == ["ch", "note.tex", "plot.png"]


STEPS = {
    "first history entry": ("record", 1), "third history entry": ("record", 3),
    "first set aside": ("_rename_retrying", 1), "second set aside": ("_rename_retrying", 2),
    "check of a file set aside": ("_with_lock_retry", 2),
    "first rename": ("_rename_retrying", 3), "second rename": ("_rename_retrying", 4),
    "third rename": ("_rename_retrying", 5),
    "first edit": ("atomic_write_bytes", 1), "second edit": ("atomic_write_bytes", 2),
    "main files": ("follow_rename", 3), "database": ("follow_move", 1),
    "listing the drafts": ("list_drafts", 1),
    "first draft": ("move_draft", 1), "third draft": ("move_draft", 3),
    "session": ("move_session_paths", 1),
}


@pytest.mark.parametrize("error", [OSError(5, "injected"), KeyboardInterrupt()], ids=["error", "interrupt"])
@pytest.mark.parametrize("after", [False, True], ids=["before its work", "after its work"])
@pytest.mark.parametrize("step", STEPS)
def test_failure_at_each_step_restores_everything(monkeypatch, conn, paths, project, busy, recycled, step, after,
                                                  error):
    before = state(project, conn, paths)
    fail_on(monkeypatch, move, *STEPS[step], error, after)
    with pytest.raises(FileOperationFailed if isinstance(error, OSError) else KeyboardInterrupt):
        apply_move(conn, paths, project, busy, True)
    assert state(project, conn, paths) == before
    assert recycled == [] and not conn.in_transaction


@pytest.mark.parametrize("item", [("ch/one.tex", "ch/One.tex"), ("ch", "CH")], ids=["file", "folder"])
@pytest.mark.parametrize("after", [False, True])
def test_failed_case_only_rename_restores_everything(monkeypatch, conn, paths, project, item, after):
    keep_work(conn, paths, project, "ch/one.tex")
    plan = plan_move(conn, paths, project, [Item(*item)], {})
    before = state(project, conn, paths)
    for step in ("_rename_retrying", "move_draft", "move_session_paths"):
        with monkeypatch.context() as m:
            fail_on(m, move, step, 1, KeyboardInterrupt(), after)
            with pytest.raises(KeyboardInterrupt):
                apply_move(conn, paths, project, plan, True)
        assert state(project, conn, paths) == before


@pytest.mark.parametrize("step", ["unlink", "atomic_write_bytes"])
def test_draft_move_interrupted_halfway_is_undone(monkeypatch, conn, paths, project, step):
    keep_work(conn, paths, project, "ch/one.tex")
    plan = plan_move(conn, paths, project, [Item("ch/one.tex", "parts/one.tex")], {})
    before = state(project, conn, paths)
    if step == "unlink":  # the draft has been written under its new name
        old, real = _file(paths, project.id, "ch/one.tex"), Path.unlink

        def unlink(self, missing_ok=False):
            if self == old:
                raise KeyboardInterrupt
            real(self, missing_ok)
        monkeypatch.setattr(Path, "unlink", unlink)
    else:
        fail_on(monkeypatch, drafts, step, 1, KeyboardInterrupt(), after=True)
    with pytest.raises(KeyboardInterrupt):
        apply_move(conn, paths, project, plan, False)
    assert state(project, conn, paths) == before


def test_refused_history_entry_restores_everything(conn, paths, project, busy):
    """The entry's file is written before the database refuses its row."""
    before = state(project, conn, paths)
    conn.execute("CREATE TEMP TRIGGER refuse BEFORE INSERT ON history_entries "
                 "WHEN (SELECT COUNT(*) FROM history_entries WHERE reason = 'before_move') = 2 "
                 "BEGIN SELECT RAISE(ABORT, 'injected'); END")
    with pytest.raises(sqlite3.IntegrityError):
        apply_move(conn, paths, project, busy, True)
    assert state(project, conn, paths) == before


class FailingCommit:
    """The connection, but committing the transaction raises: `error` once it is done, else before."""

    def __init__(self, conn, error=None):
        self._conn, self._error = conn, error

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def execute(self, sql, *args):
        if sql == "COMMIT" and self._error:
            self._conn.execute(sql)
            raise self._error
        if sql == "COMMIT":
            raise sqlite3.OperationalError("disk I/O error")
        return self._conn.execute(sql, *args)


def test_failed_commit_restores_everything(conn, paths, project, busy):
    before = state(project, conn, paths)
    with pytest.raises(sqlite3.OperationalError):
        apply_move(FailingCommit(conn), paths, project, busy, True)
    assert state(project, conn, paths) == before and not conn.in_transaction


@pytest.mark.parametrize("error", [OSError(5, "injected"), KeyboardInterrupt()], ids=["error", "interrupt"])
def test_what_is_committed_stands(conn, paths, project, root, busy, recycled, error):
    """Undoing the files then would part them from their rows."""
    assert apply_move(FailingCommit(conn, error), paths, project, busy, True).main_files_moved
    assert names(root / "parts") == ["ch", "note.tex", "plot.png"] and len(recycled) == 1
    assert held(conn, paths, project, "parts/ch/deep/two.tex") == ALL


def test_locked_draft_undoes_the_move(conn, paths, project, busy, share_lock):
    before = state(project, conn, paths)
    lock, release = share_lock
    lock(_file(paths, project.id, "ch/one.tex"))
    with pytest.raises(FileLocked) as e:
        apply_move(conn, paths, project, busy, True)
    release()
    assert e.value.detail == {"reason": "locked", "path": "ch/one.tex"}
    assert "unsaved work of one.tex" in e.value.message and ".json" not in e.value.message
    assert state(project, conn, paths) == before


def test_damaged_draft_is_left_alone(run, paths, project):
    damaged = _file(paths, project.id, "ch/one.tex")
    damaged.parent.mkdir(parents=True, exist_ok=True)
    damaged.write_bytes(b"{damaged")
    run(("ch/one.tex", "parts/one.tex"))
    assert damaged.read_bytes() == b"{damaged"


@pytest.mark.parametrize("name, step", [("plot.png", "_rename_retrying"), ("main.tex", "atomic_write_bytes")])
def test_name_that_does_not_fit_is_not_called_a_change(monkeypatch, conn, paths, project, name, step):
    """Windows answers "not found" for a path that is too long; another preview would change nothing."""
    keep_work(conn, paths, project, "plot.png")
    plan = plan_move(conn, paths, project, [Item("plot.png", "parts/plot.png")], {})
    before = state(project, conn, paths)
    fail_on(monkeypatch, move, step, 1, FileNotFoundError(2, "injected"))
    with pytest.raises(FileOperationFailed) as e:
        apply_move(conn, paths, project, plan, True)
    assert e.value.detail["path"] == name and name in e.value.message
    assert state(project, conn, paths) == before


def test_locked_file_undoes_the_move(monkeypatch, conn, paths, project, root, busy, share_lock):
    monkeypatch.setattr(registry, "RENAME_WAITS_S", (0.01,))
    before = state(project, conn, paths)
    lock, release = share_lock
    lock(root / "plot.png")
    with pytest.raises(FileLocked) as e:
        apply_move(conn, paths, project, busy, True)
    release()
    assert e.value.detail["path"] == "plot.png" and "plot.png" in e.value.message
    assert state(project, conn, paths) == before


@pytest.mark.parametrize("changed", ["main.tex", "appendix.tex", "parts/note.tex", "parts/plot.png"])
def test_file_changed_since_the_plan(conn, paths, project, root, busy, changed):
    put(root, changed, b"changed meanwhile")
    before = state(project, conn, paths)
    with pytest.raises(MoveChanged) as e:
        apply_move(conn, paths, project, busy, True)
    assert e.value.detail == {"path": changed}
    assert state(project, conn, paths) == before


def test_file_changed_just_before_its_edit(monkeypatch, conn, paths, project, root, busy):
    before = state(project, conn, paths)
    real = move._rename_retrying

    def rename(src, dst):
        real(src, dst)
        if src.name == "plot.png" and dst.parent.name == "parts":
            put(root, "main.tex", b"newer")
    monkeypatch.setattr(move, "_rename_retrying", rename)
    with pytest.raises(MoveChanged):
        apply_move(conn, paths, project, busy, True)
    before["files"]["main.tex"] = b"newer"  # the other program's text stays
    assert state(project, conn, paths) == before


@pytest.mark.parametrize("gone", ["item", "folder", "taken"])
def test_items_changed_since_the_plan(conn, paths, project, root, gone):
    keep_work(conn, paths, project, "ch/one.tex")
    plan = plan_move(conn, paths, project, [Item("plot.png", "parts/plot.png"), Item("ch", "parts/ch")], {})
    if gone == "item":
        (root / "plot.png").unlink()
    elif gone == "folder":
        (root / "parts").rmdir()
    else:
        put(root, "parts/ch", b"appeared")
    before = state(project, conn, paths)
    with pytest.raises(NotFound if gone == "folder" else MoveChanged):
        apply_move(conn, paths, project, plan, True)
    assert state(project, conn, paths) == before


@pytest.mark.parametrize("item", [("plot.png", "parts/plot.png"), ("plot.png", "Plot.png")], ids=["move", "case"])
def test_rename_that_never_happened_needs_no_undo(monkeypatch, conn, paths, project, root, item):
    """Another program replaced the file and still holds it: it is where it was."""
    keep_work(conn, paths, project, "ch/one.tex")
    plan = plan_move(conn, paths, project, [Item(*item)], {})
    before = state(project, conn, paths)

    def rename(src, dst):
        put(root, "newer.png", b"newer")
        os.replace(root / "newer.png", src)
        raise PermissionError(13, "held")
    monkeypatch.setattr(move, "_rename_retrying", rename)
    with pytest.raises(FileLocked) as e:
        apply_move(conn, paths, project, plan, False)
    assert e.value.detail["path"] == "plot.png"
    before["files"]["plot.png"] = b"newer"
    assert state(project, conn, paths) == before


def test_moved_file_that_is_lost_is_told_though_another_took_its_old_name(monkeypatch, conn, paths, project, root):
    plan = plan_move(conn, paths, project, [Item("plot.png", "parts/plot.png")], {})

    def fail(*args):
        (root / "parts/plot.png").unlink()
        put(root, "plot.png", b"another program's")
        raise OSError(5, "injected")
    monkeypatch.setattr(move, "follow_move", fail)
    with pytest.raises(MoveIncomplete) as e:
        apply_move(conn, paths, project, plan, False)
    assert [f["path"] for f in e.value.detail["files"]] == ["plot.png"]
    assert (root / "plot.png").read_bytes() == b"another program's"


@pytest.mark.parametrize("source", ["gone", "replaced"])
def test_undo_leaves_another_programs_file_at_the_new_name(monkeypatch, conn, paths, project, root, source):
    keep_work(conn, paths, project, "ch/one.tex")
    plan = plan_move(conn, paths, project, [Item("plot.png", "parts/plot.png")], {})
    before = state(project, conn, paths)
    real = move._rename_retrying

    def rename(src, dst):
        if src == root / "plot.png":
            put(root, "parts/plot.png", b"another program's")
            src.unlink()
            if source == "replaced":
                put(root, "plot.png", b"newer")
        real(src, dst)
    monkeypatch.setattr(move, "_rename_retrying", rename)
    with pytest.raises(MoveChanged) as e:
        apply_move(conn, paths, project, plan, False)
    assert e.value.detail == {"path": "plot.png"}
    before["files"]["parts/plot.png"] = b"another program's"
    del before["files"]["plot.png"]
    if source == "replaced":
        before["files"]["plot.png"] = b"newer"
    assert state(project, conn, paths) == before


def test_undo_of_an_interrupted_rename_leaves_another_programs_file(monkeypatch, conn, paths, project, root):
    plan = plan_move(conn, paths, project, [Item("plot.png", "parts/plot.png")], {})

    def rename(src, dst):
        put(root, "parts/plot.png", b"another program's")
        src.unlink()
        raise KeyboardInterrupt
    monkeypatch.setattr(move, "_rename_retrying", rename)
    with pytest.raises(KeyboardInterrupt):
        apply_move(conn, paths, project, plan, False)
    assert (root / "parts/plot.png").read_bytes() == b"another program's" and not (root / "plot.png").exists()


@pytest.mark.parametrize("lost", [False, True], ids=["never set aside", "set aside, then lost"])
def test_undo_of_setting_a_file_aside_goes_by_what_happened(monkeypatch, conn, paths, project, root, lost):
    """Another program puts a file at the replaced file's name, before or after that one was set aside."""
    put(root, "parts/plot.png", b"replaced")
    plan = plan_move(conn, paths, project, [Item("plot.png", "parts/plot.png")], {"plot.png": "replace"})
    real, asides = move._rename_retrying, []

    def rename(src, dst):
        if dst.name.endswith(".studio-old"):
            asides.append(dst)
            if not lost:
                put(root, "newer.png", b"newer")
                os.replace(root / "newer.png", src)
                raise PermissionError(13, "held")
        elif src == root / "plot.png":
            asides[0].unlink()
            put(root, "parts/plot.png", b"newer")
        real(src, dst)
    monkeypatch.setattr(move, "_rename_retrying", rename)
    with pytest.raises(MoveIncomplete if lost else FileLocked) as e:
        apply_move(conn, paths, project, plan, False)
    if lost:
        assert [f["path"] for f in e.value.detail["files"]] == ["parts/plot.png"]
    else:
        assert e.value.detail["path"] == "parts/plot.png"
    assert (root / "plot.png").read_bytes() == b"new plot" and names(root / "parts") == ["plot.png"]
    assert (root / "parts/plot.png").read_bytes() == b"newer"


def test_edited_file_that_moved_is_put_back(monkeypatch, conn, paths, project, root):
    """Its text was written anew, so it is no longer the file that was renamed."""
    put(root, "ch/one.tex", b"\\input{ch/deep/two}\n")
    keep_work(conn, paths, project, "ch/one.tex")
    items = [Item("ch/one.tex", "parts/one.tex"), Item("ch/deep/two.tex", "parts/two.tex")]
    plan = plan_move(conn, paths, project, items, {})
    assert "ch/one.tex" in {e.path for e in plan.paths.edits}
    before = state(project, conn, paths)
    monkeypatch.setattr(move, "follow_move", raise_(OSError(5, "injected")))
    with pytest.raises(FileOperationFailed):
        apply_move(conn, paths, project, plan, True)
    assert state(project, conn, paths) == before


def test_item_deleted_just_before_its_rename(monkeypatch, conn, paths, project, root):
    keep_work(conn, paths, project, "ch/one.tex")
    plan = plan_move(conn, paths, project, [Item("ch", "parts/ch"), Item("plot.png", "parts/plot.png")], {})
    before = state(project, conn, paths)
    real = move._rename_retrying

    def rename(src, dst):
        if src.name == "plot.png":
            src.unlink()
        real(src, dst)
    monkeypatch.setattr(move, "_rename_retrying", rename)
    with pytest.raises(MoveChanged) as e:
        apply_move(conn, paths, project, plan, False)
    assert e.value.detail == {"path": "plot.png"}
    del before["files"]["plot.png"]
    assert state(project, conn, paths) == before


def test_moved_item_that_is_nowhere_is_told(monkeypatch, conn, paths, project, root):
    """Its rename did happen, so that it can't be put back is not kept quiet."""
    plan = plan_move(conn, paths, project, [Item("plot.png", "parts/plot.png")], {})

    def fail(*args):
        (root / "parts/plot.png").unlink()
        raise OSError(5, "injected")
    monkeypatch.setattr(move, "follow_move", fail)
    with pytest.raises(MoveIncomplete) as e:
        apply_move(conn, paths, project, plan, False)
    assert [f["path"] for f in e.value.detail["files"]] == ["plot.png"]


@pytest.mark.parametrize("then", ["readable", "locked", "gone"])
def test_edit_that_was_never_written_needs_no_undo(monkeypatch, conn, paths, project, root, share_lock, then):
    """Another program changed the file while the write was refused: its text stays, and is not called unrestored."""
    plan = plan_move(conn, paths, project, [Item("ch/one.tex", "parts/one.tex")], {})
    lock, release = share_lock

    def write(path, data):
        put(root, "main.tex", b"newer")
        if then == "locked":
            lock(root / "main.tex")
        elif then == "gone":
            (root / "main.tex").unlink()
        raise FileLocked("main.tex is locked by another program", {"reason": "locked"})
    monkeypatch.setattr(move, "atomic_write_bytes", write)
    with pytest.raises(FileLocked) as e:
        apply_move(conn, paths, project, plan, True)
    release()
    assert e.value.detail["path"] == "main.tex"
    assert (root / "ch/one.tex").exists() and names(root / "parts") == []
    assert (root / "main.tex").exists() == (then != "gone")
    if then != "gone":
        assert (root / "main.tex").read_bytes() == b"newer"


def test_interrupted_edit_of_a_file_that_changed_needs_no_undo(monkeypatch, conn, paths, project, root):
    plan = plan_move(conn, paths, project, [Item("ch/one.tex", "parts/one.tex")], {})

    def write(path, data):
        put(root, "main.tex", b"newer")
        raise KeyboardInterrupt
    monkeypatch.setattr(move, "atomic_write_bytes", write)
    with pytest.raises(KeyboardInterrupt):
        apply_move(conn, paths, project, plan, True)
    assert (root / "main.tex").read_bytes() == b"newer" and (root / "ch/one.tex").exists()


def test_draft_that_cannot_be_written_is_named(monkeypatch, conn, paths, project):
    keep_work(conn, paths, project, "ch/one.tex")
    plan = plan_move(conn, paths, project, [Item("ch/one.tex", "parts/one.tex")], {})
    before = state(project, conn, paths)
    fail_on(monkeypatch, drafts, "atomic_write_bytes", 1,
            FileOperationFailed("The file could not be written", {"errno": 5}))
    with pytest.raises(FileOperationFailed) as e:
        apply_move(conn, paths, project, plan, True)
    assert e.value.detail == {"path": "ch/one.tex"} and "one.tex" in e.value.message
    assert state(project, conn, paths) == before


def test_failed_undo_says_where_files_are(monkeypatch, conn, paths, project, root):
    monkeypatch.setattr(registry, "RENAME_WAITS_S", ())
    plan = plan_move(conn, paths, project, [Item("ch/one.tex", "parts/one.tex")], {})

    def fail(*args):
        put(root, "ch/one.tex", b"someone else's")  # the old place is taken
        raise OSError(5, "injected")
    monkeypatch.setattr(move, "follow_move", fail)
    with pytest.raises(MoveIncomplete) as e:
        apply_move(conn, paths, project, plan, True)
    assert e.value.detail["files"] == [{"path": "ch/one.tex", "now": "parts/one.tex"}]
    assert (root / "ch/one.tex").read_bytes() == b"someone else's"
    assert (root / "parts/one.tex").read_bytes() == b"new\ntext\n"
    assert (root / "main.tex").read_bytes() == MAIN.encode()  # the rest is undone


def test_failed_undo_of_an_edit_keeps_its_old_text_in_history(monkeypatch, conn, paths, project, root):
    put(root, "ch/one.tex", b"\\input{ch/deep/two}\n")
    plan = plan_move(conn, paths, project, [Item("ch", "parts/ch")], {})

    def fail(*args):
        put(root, "parts/ch/one.tex", b"newer")  # by another program, after the edit
        raise OSError(5, "injected")
    monkeypatch.setattr(move, "follow_move", fail)
    with pytest.raises(MoveIncomplete) as e:
        apply_move(conn, paths, project, plan, True)
    assert e.value.detail["files"] == [{"path": "ch/one.tex", "now": "ch/one.tex"}]
    assert (root / "ch/one.tex").read_bytes() == b"newer" and not (root / "parts/ch").exists()
    entry, = list_entries(conn, project.id, "ch/one.tex")
    assert read_entry(conn, paths, project.id, entry.id)[1] == b"\\input{ch/deep/two}\n"


@pytest.mark.parametrize("error", [OSError(5, "injected"), KeyboardInterrupt()], ids=["error", "interrupt"])
def test_failed_undo_of_a_draft_names_it(monkeypatch, conn, paths, project, root, error):
    keep_work(conn, paths, project, "ch/one.tex")
    plan = plan_move(conn, paths, project, [Item("ch/one.tex", "parts/one.tex")], {})
    monkeypatch.setattr(move, "undo_move_draft", raise_(error))
    fail_on(monkeypatch, move, "move_session_paths", 1, OSError(5, "injected"))
    with pytest.raises(MoveIncomplete) as e:
        apply_move(conn, paths, project, plan, True)
    assert e.value.detail == {"files": [], "tabs": False,
                              "drafts": [{"path": "ch/one.tex", "now": "parts/one.tex"}]}
    assert (root / "ch/one.tex").exists() and (root / "main.tex").read_bytes() == MAIN.encode()  # the rest is undone


def test_failed_undo_of_the_tabs_is_told(monkeypatch, conn, paths, project, root):
    keep_work(conn, paths, project, "ch/one.tex")
    plan = plan_move(conn, paths, project, [Item("ch/one.tex", "parts/one.tex")], {})
    monkeypatch.setattr(move, "atomic_write_bytes", raise_(OSError(5, "injected")))
    with pytest.raises(MoveIncomplete) as e:
        apply_move(FailingCommit(conn), paths, project, plan, False)
    assert e.value.detail == {"files": [], "drafts": [], "tabs": True}
    assert (root / "ch/one.tex").exists() and held(conn, paths, project, "ch/one.tex")["drafts"] == ["unsaved é"]


class LockingCommit(FailingCommit):
    """Another program holds the session file for a moment as the commit fails."""

    def __init__(self, conn, hold):
        super().__init__(conn)
        self._hold = hold

    def execute(self, sql, *args):
        if sql == "COMMIT":
            self._hold()
        return super().execute(sql, *args)


@pytest.fixture
def hold_session(paths, share_lock):
    lock, release = share_lock

    def hold(seconds=None):
        lock(paths.session_file)
        if seconds:
            threading.Timer(seconds, release).start()
    hold.release = release
    return hold


def test_tabs_follow_when_the_session_file_is_busy_for_a_moment(run, conn, paths, project, hold_session):
    keep_work(conn, paths, project, "ch/one.tex")
    hold_session(0.2)
    run(("ch/one.tex", "parts/one.tex"))
    assert held(conn, paths, project, "parts/one.tex") == ALL


def test_session_file_that_stays_busy_does_not_stop_the_move(run, conn, paths, project, hold_session, caplog):
    keep_work(conn, paths, project, "ch/one.tex")
    before = paths.session_file.read_bytes()
    hold_session()
    run(("ch/one.tex", "parts/one.tex"))
    hold_session.release()
    assert paths.session_file.read_bytes() == before and "session" in caplog.text
    assert held(conn, paths, project, "parts/one.tex") == {**ALL, "tabs": [], "active": 0}


@pytest.mark.parametrize("busy_from", ["start", "commit"])
def test_undo_with_a_busy_session_file(conn, paths, project, hold_session, busy_from):
    keep_work(conn, paths, project, "ch/one.tex")
    plan = plan_move(conn, paths, project, [Item("ch/one.tex", "parts/one.tex")], {})
    before = state(project, conn, paths)
    failing = LockingCommit(conn, lambda: hold_session(0.2)) if busy_from == "commit" else FailingCommit(conn)
    if busy_from == "start":
        hold_session()
    with pytest.raises(sqlite3.OperationalError):
        apply_move(failing, paths, project, plan, True)
    hold_session.release()
    assert state(project, conn, paths) == before


# ---- Drafts and the session file ----------------------------------------------------------------

def test_move_draft_never_overwrites(paths):
    for rel in ("a.tex", "b.tex"):
        write_draft(paths, "p", Draft(rel, rel, None, "utf-8", "lf", "2026-12-23T00:00:00+00:00"))
    with pytest.raises(TargetExists):
        move_draft(paths, "p", "a.tex", "b.tex")
    assert [(d.rel_path, d.content) for d in list_drafts(paths, "p")] == [("a.tex", "a.tex"), ("b.tex", "b.tex")]
    move_draft(paths, "p", "a.tex", "c.tex")
    move_draft(paths, "p", "gone.tex", "d.tex")
    assert [(d.rel_path, d.content) for d in list_drafts(paths, "p")] == [("b.tex", "b.tex"), ("c.tex", "a.tex")]


def test_move_draft_that_cannot_be_removed_leaves_one(monkeypatch, paths):
    write_draft(paths, "p", Draft("a.tex", "a", None, "utf-8", "lf", "2026-12-23T00:00:00+00:00"))
    old, real = _file(paths, "p", "a.tex"), Path.unlink
    monkeypatch.setattr(Path, "unlink", lambda self, missing_ok=False:
                        raise_(PermissionError(13, "held"))() if self == old else real(self, missing_ok))
    with pytest.raises(PermissionError):
        move_draft(paths, "p", "a.tex", "b.tex")
    assert [d.rel_path for d in list_drafts(paths, "p")] == ["a.tex"]


def test_undo_move_draft_keeps_newer_and_other_drafts(paths):
    def texts():
        return {d.rel_path: d.content for d in list_drafts(paths, "p")}
    first = Draft("a.tex", "first", None, "utf-8", "lf", "2026-12-23T00:00:00+00:00")
    write_draft(paths, "p", first)
    write_draft(paths, "p", replace(first, rel_path="b.tex", content="another"))
    undo_move_draft(paths, "p", first, "b.tex")  # the move was refused: b.tex is not ours
    assert texts() == {"a.tex": "first", "b.tex": "another"}
    move_draft(paths, "p", "a.tex", "c.tex")
    write_draft(paths, "p", replace(first, content="newer"))
    with pytest.raises(TargetExists):
        undo_move_draft(paths, "p", first, "c.tex")
    assert texts() == {"a.tex": "newer", "b.tex": "another", "c.tex": "first"}


def test_list_drafts_strict(paths, share_lock):
    for rel in ("a.tex", "b.tex"):
        write_draft(paths, "p", Draft(rel, rel, None, "utf-8", "lf", "2026-12-23T00:00:00+00:00"))
    _file(paths, "p", "b.tex").write_bytes(b"{damaged")
    assert [d.rel_path for d in list_drafts(paths, "p", strict=True)] == ["a.tex"]
    lock, _ = share_lock
    lock(_file(paths, "p", "a.tex"))
    assert list_drafts(paths, "p") == []
    with pytest.raises(PermissionError) as e:
        list_drafts(paths, "p", strict=True)
    assert Path(e.value.filename) == _file(paths, "p", "a.tex")


def test_move_session_paths(paths):
    moves = [("ch", "parts/ch")]
    for data in (b"damaged", b'{"windows": [ {"project_id": "p", "tabs": [], "active_tab": null}]}'):
        atomic_write_bytes(paths.session_file, data)
        move_session_paths(paths, "p", moves, data)
        assert paths.session_file.read_bytes() == data  # not even rewritten
    window = WindowState(project_id="p", active_tab="CH/a.tex", tabs=[])
    save_session(paths, Session(windows=[window]))
    move_session_paths(paths, "p", moves, paths.session_file.read_bytes())
    assert load_session(paths).windows[0].active_tab == "parts/ch/a.tex"
