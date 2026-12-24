"""The note kept while a move runs, and the start-up notice about a move that was cut short."""
import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from test_move_apply import put

from studio.api.app import create_app
from studio.errors import FileOperationFailed, MoveIncomplete
from studio.files import move, movenote
from studio.files.move import Item, apply_move, plan_move
from studio.projects.registry import open_project

ITEMS = [Item("a.png", "figures/a.png"), Item("b.png", "figures/b.png")]

# Moves the two files and dies, as in a crash, right after the first of them is in its new place.
KILLED = """
import os, sys
from pathlib import Path
from studio.config import default_paths
from studio.db import connect
from studio.files import move
from studio.projects.registry import open_project
paths = default_paths(Path(sys.argv[1]))
conn = connect(paths.db_file)
project = open_project(conn, paths, Path(sys.argv[2]))
plan = move.plan_move(conn, paths, project, [move.Item("a.png", "figures/a.png"), move.Item("b.png", "figures/b.png")],
                      {"figures/a.png": "replace", "a.png": "replace"})
assert not plan.clashes and plan.replaced
rename = move._rename_retrying
def dying(src, dst):
    rename(src, dst)
    if Path(src).name == "a.png" and Path(src).parent.name != "figures":
        os._exit(9)
move._rename_retrying = dying
move.apply_move(conn, paths, project, plan, True)
"""


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "thesis"
    put(folder, "main.tex", b"\\documentclass{article}\n")
    put(folder, "a.png", b"a")
    put(folder, "b.png", b"b")
    (folder / "figures").mkdir()
    return folder


@pytest.fixture
def project(conn, paths, root):
    return open_project(conn, paths, root)


def notes(paths):
    return list((paths.data / "moves").glob("*"))


def unfinished(app):
    return [n for n in app.state.notices if n["code"] == "unfinished_move"]


def start(paths):
    return create_app(paths, "T0KEN", 8765, check_tex_on_start=False)


def test_a_killed_move_is_named_at_the_next_start_until_dismissed(conn, paths, project, root):
    put(root, "figures/a.png", b"old")
    done = subprocess.run([sys.executable, "-c", KILLED, str(paths.root), str(root)], capture_output=True, text=True,
                          timeout=60)
    assert done.returncode == 9, done.stderr
    assert (root / "figures/a.png").read_bytes() == b"a" and (root / "b.png").exists()  # really half done

    app = start(paths)
    notice, = unfinished(app)
    cut, = notice["detail"]["moves"]
    assert cut["project"] == project.name
    assert cut["items"] == [("a.png", "figures/a.png"), ("b.png", "figures/b.png")]
    aside, = cut["aside"]
    assert (root / aside).read_bytes() == b"old"

    assert unfinished(start(paths))  # it is not lost by a second start
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        c.get("/?token=T0KEN")
        codes = lambda: [n["code"] for n in c.get("/api/v1/app/status").json()["notices"]]  # noqa: E731
        assert "unfinished_move" in codes()
        movenote.write(paths, "later", "Other", [("x", "y")], [])  # a move running now keeps its note
        assert c.post("/api/v1/app/dismiss-unfinished-move").status_code == 204
        assert "unfinished_move" not in codes()
    assert [n.name for n in notes(paths)] == ["later.json"]


def test_the_note_is_there_before_the_first_file_moves_and_gone_after(conn, paths, project, monkeypatch):
    seen = []
    rename = move._rename_retrying

    def watching(src, dst):
        seen.append(len(notes(paths)))
        rename(src, dst)
    monkeypatch.setattr(move, "_rename_retrying", watching)
    apply_move(conn, paths, project, plan_move(conn, paths, project, ITEMS, {}), True)
    assert seen == [1, 1]
    assert notes(paths) == [] and unfinished(start(paths)) == []


@pytest.mark.parametrize("undo_works", [True, False])
def test_a_failed_move_leaves_no_note(conn, paths, project, monkeypatch, undo_works):
    """It was undone, or the user has been told what could not be."""
    rename, calls = move._rename_retrying, []

    def failing(src, dst):
        calls.append(src)
        if len(calls) == 2 or (len(calls) > 2 and not undo_works):
            raise OSError("no")
        rename(src, dst)
    monkeypatch.setattr(move, "_rename_retrying", failing)
    with pytest.raises(FileOperationFailed if undo_works else MoveIncomplete):
        apply_move(conn, paths, project, plan_move(conn, paths, project, ITEMS, {}), True)
    assert notes(paths) == []


def test_a_note_that_cannot_be_written_does_not_stop_the_move(conn, paths, project, root):
    (paths.data / "moves").write_bytes(b"in the way")
    apply_move(conn, paths, project, plan_move(conn, paths, project, ITEMS, {}), True)
    assert (root / "figures/b.png").exists()


@pytest.mark.parametrize("data", [b"", b"[]", b"\xff", json.dumps({"project": 1, "items": [], "aside": []}).encode()])
def test_a_damaged_note_is_ignored(paths, data):
    (paths.data / "moves").mkdir()
    (paths.data / "moves" / "x.json").write_bytes(data)
    assert unfinished(start(paths)) == []
