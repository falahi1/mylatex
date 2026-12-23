"""The routes that preview and make a move, asking the windows, and the rename that uses them (spec 3.4, 5.1, 5.2)."""
import os
import sqlite3
import time

import pytest
from conftest import raise_
from test_agent_window_edits import Windows, announce, windows  # noqa: F401
from test_move_apply import put, recycled  # noqa: F401

from studio.agent import changes
from studio.agent.changes import Change, _insert
from studio.files import move
from studio.files.atomic import hash_bytes
from studio.files.drafts import Draft, _file, write_draft
from studio.files.history import list_entries, record
from studio.projects import registry
from studio.projects.profiles import add_main_file, list_main_files

MAIN = b"\\documentclass{article}\n\\begin{document}\n\\input{ch/one}\n\\includegraphics{plot}\n\\end{document}\n"
ONE = ("ch/one.tex", "parts/one.tex")
PLOT = ("plot.png", "parts/plot.png")
NOTHING_UNCHECKED = {"macro_paths": 0, "cloud_only": [], "unread": [], "moved_styles": [], "mentions": []}


@pytest.fixture
def root(project):
    put(project, "main.tex", MAIN)
    put(project, "ch/one.tex", b"one\n")
    put(project, "plot.png", b"plot")
    (project / "parts").mkdir()
    return project


@pytest.fixture
def pid(client, root):
    id = client.post("/api/v1/projects/open", json={"path": str(root)}).json()["id"]
    client.app.state.watch.stop(id)  # the events below are then only those the routes publish
    return id


@pytest.fixture
def events(app, monkeypatch, windows, pid):  # noqa: F811
    """What is published from here on, as (kind, payload)."""
    seen = []
    inner = app.state.hub.publish

    def publish(kind, payload):
        seen.append((kind, payload))
        inner(kind, payload)
    monkeypatch.setattr(app.state.hub, "publish", publish)
    return seen


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(changes, "WINDOW_TIMEOUT_S", 0.2)


def body(*items, on_clash=None, **more) -> dict:
    return {"items": [{"from": src, "to": dst} for src, dst in items], "on_clash": on_clash or {}, **more}


def preview(client, pid, *items, on_clash=None) -> dict:
    r = client.post(f"/api/v1/projects/{pid}/files/move/preview", json=body(*items, on_clash=on_clash))
    assert r.status_code == 200, r.text
    return r.json()


def post_move(client, pid, *items, token, on_clash=None, update=True):
    return client.post(f"/api/v1/projects/{pid}/files/move",
                       json=body(*items, on_clash=on_clash, update_paths=update, token=token))


def rename(client, pid, src, dst):
    return client.post(f"/api/v1/projects/{pid}/file/rename", json={"from": src, "to": dst})


def files(root) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def error(r) -> tuple[int, str]:
    return r.status_code, r.json()["code"]


# ---- Preview ----------------------------------------------------------------------------------

def test_preview_changes_nothing(client, pid, root, conn, events):
    put(root, "parts/plot.png", b"old plot")
    put(root, "macro.tex", b"\\input{\\folder/x}\n")
    put(root, "logo.sty", b"\\includegraphics{ch/logo}\n")
    put(root, "ch/logo.png")
    before = files(root)
    p = preview(client, pid, ONE, PLOT, ("ch/logo.png", "parts/logo.png"))
    assert p["items"] == [{"from": s, "to": d} for s, d in (ONE, ("ch/logo.png", "parts/logo.png"))]
    assert p["clashes"] == [{"from": "plot.png", "to": "parts/plot.png", "can_replace": True, "why_not": None}]
    assert p["edits"] == [{"path": "main.tex", "line": 3, "before": "\\input{ch/one}", "after": "\\input{parts/one}"}]
    (unfixable,) = p["unfixable"]
    assert unfixable.pop("reason") and unfixable == {"path": "logo.sty", "line": 1,
                                                     "text": "\\includegraphics{ch/logo}"}
    assert p["unchecked"] == {**NOTHING_UNCHECKED, "macro_paths": 1}
    assert p["blocked"] == [] and p["token"]
    assert set(p) == {"items", "clashes", "edits", "unfixable", "unchecked", "blocked", "token"}
    assert files(root) == before and events == []
    assert conn.execute("SELECT COUNT(*) FROM history_entries").fetchone()[0] == 0


# ---- Moving -----------------------------------------------------------------------------------

def test_move_then_event(client, pid, root, conn, events):
    r = post_move(client, pid, ONE, PLOT, token=preview(client, pid, ONE, PLOT)["token"])
    assert r.status_code == 200, r.text
    text = MAIN.replace(b"ch/one", b"parts/one").replace(b"{plot}", b"{parts/plot}")
    done = {"moves": [{"from": s, "to": d} for s, d in (ONE, PLOT)],
            "edited": [{"path": "main.tex", "hash": hash_bytes(text)}]}
    assert r.json() == {**done, "kept_aside": [], "unchecked": NOTHING_UNCHECKED}
    assert files(root) == {"main.tex": text, "parts/one.tex": b"one\n", "parts/plot.png": b"plot"}
    assert events == [("files.moved", {"project_id": pid, **done})]  # no main file moved


def test_line_that_only_names_a_moved_file_is_mentioned(client, pid, root):
    put(root, "main.tex", MAIN + b"% data/x.dat\n  \\addplot table {data/x.dat};\n")
    put(root, "data/x.dat")
    item = ("data/x.dat", "parts/x.dat")
    p = preview(client, pid, item)
    want = {**NOTHING_UNCHECKED,
            "mentions": [{"path": "main.tex", "line": 7, "text": "\\addplot table {data/x.dat};"}]}
    assert p["edits"] == [] and p["unfixable"] == [] and p["unchecked"] == want
    assert post_move(client, pid, item, token=p["token"]).json()["unchecked"] == want


def test_moved_main_file_publishes_both_events(client, pid, conn, events):
    add_main_file(conn, pid, "main.tex")
    item = ("main.tex", "parts/main.tex")
    assert post_move(client, pid, item, token=preview(client, pid, item)["token"], update=False).status_code == 200
    assert [kind for kind, _ in events] == ["files.moved", "projects.changed"]
    assert events[1][1] == {"project_id": pid, "kind": "main_files"}


def test_replaced_file_kept_aside_is_named(client, pid, root, monkeypatch):
    put(root, "parts/plot.png", b"old plot")
    choice = {"plot.png": "replace"}
    monkeypatch.setattr(move, "send2trash", raise_(OSError("no")))
    r = post_move(client, pid, PLOT, on_clash=choice, token=preview(client, pid, PLOT, on_clash=choice)["token"])
    (kept,) = r.json()["kept_aside"]
    assert kept["path"] == "parts/plot.png" and (root / kept["now"]).read_bytes() == b"old plot"


def test_nothing_left_to_move_publishes_nothing(client, pid, root, events):
    put(root, "parts/plot.png")
    choice = {"plot.png": "skip"}
    r = post_move(client, pid, PLOT, on_clash=choice, token=preview(client, pid, PLOT, on_clash=choice)["token"])
    assert r.status_code == 200 and r.json()["moves"] == [] and events == []


# ---- Refusals ---------------------------------------------------------------------------------

@pytest.mark.parametrize("change", [
    lambda root: put(root, "main.tex", MAIN + b"% more\n"),
    lambda root: put(root, "parts/one.tex", b"appeared"),
    lambda root: put(root, "other.tex", b"\\documentclass{article}\\input{ch/one}\n")],
    ids=["edited file", "new clash", "new line to edit"])
def test_changed_file_after_preview_is_move_changed(client, pid, root, events, change):
    token = preview(client, pid, ONE)["token"]
    change(root)
    before = files(root)
    assert error(post_move(client, pid, ONE, token=token)) == (409, "move_changed")
    assert files(root) == before and events == []


@pytest.mark.parametrize("gone", ["ch/one.tex", "parts"])
def test_item_gone_after_preview(client, pid, root, events, gone):
    token = preview(client, pid, PLOT, ONE)["token"]
    (root / gone).rmdir() if gone == "parts" else (root / gone).unlink()
    before = files(root)
    r = post_move(client, pid, PLOT, ONE, token=token)
    assert error(r) == (404, "not_found") and r.json()["detail"] == {"path": gone}
    assert files(root) == before and events == []


def test_unresolved_clash_refused(client, pid, root, events):
    put(root, "parts/plot.png", b"old plot")
    before = files(root)
    r = post_move(client, pid, PLOT, ONE, token=preview(client, pid, PLOT, ONE)["token"])
    assert error(r) == (409, "target_exists")
    assert r.json()["detail"] == {"path": "parts/plot.png"}
    assert files(root) == before and events == []


def test_blocked_move_refused(client, pid, root, conn, events):
    add = Change("c1", pid, "main.tex", "s", "Agent", "blue", "tidy", "2026-12-23T00:00:00+00:00", "old\n",
                 "\\input{ch/one}\n", 3, 3, 1, 0, "pending")
    _insert(conn, add)
    p = preview(client, pid, ONE)
    block = {"code": "agent_change", "path": "main.tex", "only_updates": True}
    assert p["blocked"] == [block]
    before = files(root)
    for token in (p["token"], "stale"):  # a block is told whatever the token says
        r = post_move(client, pid, ONE, token=token)
        assert error(r) == (409, "move_blocked") and r.json()["detail"] == {"blocked": [block]}
        assert r.json()["message"] == "Keep or undo the agent's change in main.tex first"
    assert files(root) == before and events == []
    assert post_move(client, pid, ONE, token=p["token"], update=False).status_code == 200
    assert files(root) == {"main.tex": MAIN, "parts/one.tex": b"one\n", "plot.png": b"plot"}


def test_block_that_appears_after_the_preview(client, pid, root, paths):
    """The token does not stand for blocks."""
    token = preview(client, pid, ONE)["token"]
    write_draft(paths, pid, Draft("main.tex", "typed", None, "utf-8", "lf", "2026-12-23T00:00:00+00:00"))
    r = post_move(client, pid, ONE, token=token)
    assert error(r) == (409, "move_blocked") and r.json()["message"] == "Save main.tex first, then move."


def test_build_running(app, client, pid, root, monkeypatch, events):
    before = files(root)
    with monkeypatch.context() as m:
        m.setattr(app.state.builds, "_current", ("b1", pid))
        p = preview(client, pid, ONE)
        assert p["blocked"] == [{"code": "build", "path": None, "only_updates": False}]
        r = post_move(client, pid, ONE, token=p["token"])
        assert error(r) == (409, "conflict") and r.json()["detail"] == {"build_id": "b1"}
        assert error(rename(client, pid, *ONE)) == (409, "conflict")
    assert files(root) == before and events == []
    assert post_move(client, pid, ONE, token=p["token"]).status_code == 200


@pytest.mark.parametrize("bad", ["../x.tex", "ch/../../x.tex", "/x.tex", "C:/x.tex", "C:x.tex", "\\\\host\\share\\x",
                                 "parts/NUL.tex", "parts/a:b", "", "."])
@pytest.mark.parametrize("end", ["from", "to"])
def test_paths_outside_the_project_refused(client, pid, root, windows, bad, end):  # noqa: F811
    announce(client, "w1", pid, "main.tex")
    before = files(root)
    item = (bad, "parts/x.tex") if end == "from" else ("plot.png", bad)
    refused = (400, "path_outside_project")
    assert error(client.post(f"/api/v1/projects/{pid}/files/move/preview", json=body(PLOT, item))) == refused
    assert error(post_move(client, pid, PLOT, item, token="x")) == refused
    assert files(root) == before and windows.requests == []  # refused before anything else


def test_number_of_items_is_limited(client, pid):
    url = f"/api/v1/projects/{pid}/files/move/preview"
    assert error(client.post(url, json=body(*[ONE] * 1001))) == (422, "invalid_request")
    assert error(client.post(url, json=body())) == (422, "invalid_request")


# ---- Asking the windows -----------------------------------------------------------------------

def test_window_reports_unsaved(client, pid, root, windows):  # noqa: F811
    announce(client, "w1", pid, "main.tex")
    windows.reply = lambda kind, p: {"unsaved": ["ch/one.tex"]}
    p = preview(client, pid, ONE)
    ((kind, request),) = windows.requests
    assert kind == "agent.unsaved_request"
    assert request["project_id"] == pid and request["window_ids"] == ["w1"]
    assert p["blocked"] == [{"code": "unsaved", "path": "ch/one.tex", "only_updates": False}]
    before = files(root)
    r = post_move(client, pid, ONE, token=p["token"], update=False)
    assert error(r) == (409, "move_blocked") and r.json()["message"] == "Save one.tex first, then move."
    assert files(root) == before
    windows.reply = lambda kind, p: {"unsaved": []}
    assert post_move(client, pid, ONE, token=p["token"]).status_code == 200


def test_no_window_no_wait(client, pid, windows, monkeypatch):  # noqa: F811
    monkeypatch.setattr(changes, "WINDOW_TIMEOUT_S", 60.0)
    started = time.monotonic()
    assert post_move(client, pid, ONE, token=preview(client, pid, ONE)["token"]).status_code == 200
    assert windows.requests == [] and time.monotonic() - started < 30


@pytest.mark.parametrize("answer", [None, {}, {"unsaved": "main.tex"}, {"unsaved": [1]}],
                         ids=["silent", "empty", "no list", "no paths"])
def test_silent_window_blocks(client, pid, root, windows, fast, answer):  # noqa: F811
    announce(client, "w1", pid, "main.tex")
    windows.reply = lambda kind, p: answer
    p = preview(client, pid, ONE)
    assert p["blocked"] == [{"code": "window_silent", "path": None, "only_updates": False}]
    before = files(root)
    r = post_move(client, pid, ONE, token=p["token"], update=False)
    assert error(r) == (409, "move_blocked")
    assert r.json()["message"] == "Another MyLaTeX window isn't responding. Close it or try again."
    assert files(root) == before


def test_windows_are_asked_before_the_build_lock(app, client, pid, windows):  # noqa: F811
    """A window answers while the move waits for it, and builds go on meanwhile."""
    announce(client, "w1", pid, "main.tex")
    held = []

    def reply(kind, payload):
        lock = app.state.builds._lock
        held.append(not lock.acquire(timeout=1))
        if not held[-1]:
            lock.release()
        return {"unsaved": []}
    windows.reply = reply
    windows.delay = 0.1
    assert post_move(client, pid, ONE, token=preview(client, pid, ONE)["token"]).status_code == 200
    assert held == [False, False] and windows.statuses == [204, 204]


def test_the_app_stays_open_during_a_move(app, client, pid, monkeypatch):
    working = []
    real = move.follow_move
    monkeypatch.setattr(move, "follow_move", lambda *a: working.append(app.state.lifecycle._work) or real(*a))
    assert post_move(client, pid, ONE, token=preview(client, pid, ONE)["token"]).status_code == 200
    assert working == [1] and app.state.lifecycle._work == 0


# ---- Failures ---------------------------------------------------------------------------------

def test_locked_file_is_named(client, pid, root, events, monkeypatch, share_lock):
    monkeypatch.setattr(registry, "RENAME_WAITS_S", ())
    token = preview(client, pid, PLOT)["token"]
    lock, release = share_lock
    lock(root / "plot.png")
    r = post_move(client, pid, PLOT, token=token)
    release()
    assert error(r) == (423, "file_locked") and r.json()["detail"] == {"reason": "locked", "path": "plot.png"}
    assert (root / "plot.png").exists() and events == []


@pytest.mark.parametrize("exc", [sqlite3.OperationalError("database is locked"), OSError(5, "injected")])
@pytest.mark.parametrize("step", ["follow_move", "list_pending"], ids=["moving", "planning"])
def test_unexpected_failure_is_a_typed_error(client, pid, root, events, monkeypatch, exc, step):
    before = files(root)
    token = preview(client, pid, ONE)["token"]
    monkeypatch.setattr(move, step, raise_(exc))
    assert error(post_move(client, pid, ONE, token=token)) == (500, "file_operation_failed")
    assert error(rename(client, pid, *ONE)) == (500, "file_operation_failed")
    if step == "list_pending":
        r = client.post(f"/api/v1/projects/{pid}/files/move/preview", json=body(ONE))
        assert error(r) == (500, "file_operation_failed")
    assert files(root) == before and events == []


def test_incomplete_undo_is_told_and_refreshes_the_tree(client, pid, root, events, monkeypatch):
    token = preview(client, pid, ONE)["token"]

    def fail(*args):
        put(root, "ch/one.tex", b"someone else's")  # the old place is taken
        raise OSError(5, "injected")
    monkeypatch.setattr(move, "follow_move", fail)
    r = post_move(client, pid, ONE, token=token)
    assert error(r) == (500, "move_incomplete")
    assert r.json()["detail"] == {"files": [{"path": "ch/one.tex", "now": "parts/one.tex"}], "drafts": [],
                                  "tabs": False}
    assert events == [("file.tree_changed", {"project_id": pid})]


# ---- Rename -----------------------------------------------------------------------------------

def test_rename_keeps_history_and_agent_changes(client, pid, root, conn, paths, events):
    record(conn, paths, pid, "ch/one.tex", b"earlier", "before_save")
    _insert(conn, Change("c1", pid, "ch/one.tex", "s", "Agent", "blue", "tidy", "2026-12-23T00:00:00+00:00",
                         "old\n", "one\n", 1, 1, 1, 0, "pending"))
    r = rename(client, pid, "ch", "chapters")
    assert r.status_code == 200 and r.content == b""
    assert len(list_entries(conn, pid, "chapters/one.tex")) == 1
    assert [c.path for c in changes.list_pending(conn, pid)] == ["chapters/one.tex"]
    assert (root / "main.tex").read_bytes() == MAIN  # no path updates
    assert events == [("files.moved", {"project_id": pid, "moves": [{"from": "ch", "to": "chapters"}], "edited": []})]


def test_rename_does_not_ask_the_windows(client, pid, root, windows, fast):  # noqa: F811
    announce(client, "w1", pid, "ch/one.tex")
    assert rename(client, pid, *ONE).status_code == 200
    assert windows.requests == [] and (root / "parts/one.tex").exists()


def test_rename_to_its_own_name_publishes_nothing(client, pid, events):
    assert rename(client, pid, "plot.png", "plot.png").status_code == 200
    assert events == []


def test_rename_of_a_main_file_moves_its_record(client, pid, root, conn, events):
    add_main_file(conn, pid, "main.tex")
    assert rename(client, pid, "main.tex", "Main.tex").status_code == 200
    assert "Main.tex" in os.listdir(root) and (root / "Main.tex").read_bytes() == MAIN
    assert [m.rel_path for m in list_main_files(conn, pid)] == ["Main.tex"]
    assert [kind for kind, _ in events] == ["files.moved", "projects.changed"]


def test_rename_errors_stay_as_they_were(client, pid, root, events, monkeypatch):
    before = files(root)
    for src, dst, want in (("plot.png", "main.tex", (409, "target_exists")), ("gone", "x", (404, "not_found")),
                           ("plot.png", "nowhere/plot.png", (404, "not_found")),
                           ("ch", "ch/ch", (400, "invalid_request")),
                           ("plot.png", "../plot.png", (400, "path_outside_project"))):
        assert error(rename(client, pid, src, dst)) == want
    assert rename(client, pid, "plot.png", "main.tex").json()["detail"] == {"path": "main.tex"}
    monkeypatch.setattr(move, "_rename_retrying", raise_(OSError(5, "injected")))
    assert error(rename(client, pid, "plot.png", "b.png")) == (500, "file_operation_failed")
    assert files(root) == before and events == []


@pytest.mark.parametrize("target, want", [("plot.png", (404, "not_found")), ("parts/plot.png", (409, "target_exists"))])
def test_rename_overtaken_by_another_program(client, pid, root, monkeypatch, target, want):
    """`move_changed` is an answer to a preview, which a rename has none of."""
    real = move._rename_retrying

    def overtaken(src, dst):
        put(root, target, b"newer") if target != "plot.png" else os.unlink(src)
        real(src, dst)
    monkeypatch.setattr(move, "_rename_retrying", overtaken)
    assert error(rename(client, pid, *PLOT)) == want


def test_rename_onto_a_deleted_files_unsaved_work(client, pid, root, paths):
    write_draft(paths, pid, Draft("parts/one.tex", "typed", None, "utf-8", "lf", "2026-12-23T00:00:00+00:00"))
    r = rename(client, pid, *ONE)
    assert error(r) == (409, "target_exists") and "unsaved work" in r.json()["message"]
    assert _file(paths, pid, "parts/one.tex").exists() and (root / "ch/one.tex").exists()


def test_rename_too_long_is_refused(client, pid, root):
    r = rename(client, pid, "plot.png", "p" * 250 + ".png")
    assert error(r) == (409, "move_blocked") and "plot.png" in r.json()["message"]
    assert (root / "plot.png").exists()
