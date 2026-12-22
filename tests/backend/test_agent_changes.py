import pytest
from fastapi.testclient import TestClient

from studio.files.history import list_entries, read_entry

TOKEN_HEADER = "X-Studio-Agent-Token"
UI = "/api/v1/agent-ui"
READ_AGAIN = "The text has changed. Read the file again."
DRAFT_WAITS = ("This file has unsaved work in MyLaTeX that hasn't been restored. "
               "Ask the user to open the project first.")
BLOCK_CHANGED = "This part has changed since. Its old text is under Show old."
UNDO_DRAFT_WAITS = "This file has unsaved work in MyLaTeX that hasn't been restored. Open the project first."
CREATED_CHANGED = "This file has changed since it was created. Nothing was undone."


@pytest.fixture
def agent(app):
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        c.headers[TOKEN_HEADER] = app.state.agent_key
        yield c


@pytest.fixture
def pid(client, project):
    (project / "main.tex").write_bytes(b"a\nb\nc\n")
    return client.post("/api/v1/projects/open", json={"path": str(project)}).json()["id"]


def open_session(agent, project, client_name):
    r = agent.post("/api/v1/agent/sessions", json={"client_name": client_name, "cwd": str(project)})
    assert r.status_code == 200, r.text
    return r.json()["session_id"]


@pytest.fixture
def sid(agent, pid, project):
    return open_session(agent, project, "claude")


@pytest.fixture
def events(app, monkeypatch):
    seen = []
    real = app.state.hub.publish

    def publish(kind, payload):
        real(kind, payload)
        seen.append((kind, payload))

    monkeypatch.setattr(app.state.hub, "publish", publish)
    return seen


def edit(agent, sid, old, new, path="main.tex", reason="tidy"):
    r = agent.post(f"/api/v1/agent/{sid}/edit", json={"path": path, "old": old, "new": new, "reason": reason})
    assert r.status_code == 200, r.text
    return r.json()


def create(agent, sid, path, text, reason="new file"):
    r = agent.post(f"/api/v1/agent/{sid}/create", json={"path": path, "text": text, "reason": reason})
    assert r.status_code == 200, r.text
    return r.json()


def pending(client, pid):
    r = client.get(f"{UI}/{pid}/changes")
    assert r.status_code == 200, r.text
    return r.json()


def put_draft(client, pid, path, content):
    r = client.put(f"/api/v1/projects/{pid}/draft", json={"path": path, "content": content, "base_hash": None,
                                                           "encoding": "utf-8", "eol": "lf"})
    assert r.status_code == 204


def user_save(client, pid, content, path="main.tex"):
    h = client.get(f"/api/v1/projects/{pid}/file", params={"path": path}).json()["hash"]
    r = client.put(f"/api/v1/projects/{pid}/file", json={"path": path, "content": content, "base_hash": h,
                                                          "encoding": "utf-8", "eol": "lf"})
    assert r.status_code == 200, r.text


def test_edit_closed_file_applies_and_records_history(client, agent, sid, pid, project, conn, paths, events):
    r = edit(agent, sid, "b\n", "B1\nB2\n", reason="split b")
    assert r["applied"] is True and r["change_id"]
    assert (project / "main.tex").read_bytes() == b"a\nB1\nB2\nc\n"
    [entry] = list_entries(conn, pid, "main.tex")
    assert read_entry(conn, paths, pid, entry.id)[1] == b"a\nb\nc\n"  # the previous text, in History
    change_events = [p for k, p in events if k == "agent.change"]
    assert change_events == [{"change_id": r["change_id"], "project_id": pid, "path": "main.tex",
                              "label": "Claude", "colour": "agent-claude", "reason": "split b",
                              "start_line": 2, "end_line": 3}]
    [c] = pending(client, pid)
    assert c["id"] == r["change_id"] and c["path"] == "main.tex" and c["state"] == "pending"
    assert (c["before_text"], c["after_text"], c["start_line"], c["end_line"]) == ("b\n", "B1\nB2\n", 2, 3)
    assert (c["label"], c["colour"], c["reason"]) == ("Claude", "agent-claude", "split b")
    text = agent.get(f"/api/v1/agent/{sid}/pending").json()["text"]
    assert text == f"main.tex 2–3 · split b ({r['change_id']})"


def test_edit_keeps_encoding_and_line_endings(agent, sid, project):
    (project / "main.tex").write_bytes("a\r\nb\u00e9\r\nc\r\n".encode("cp1252"))
    assert edit(agent, sid, "b\u00e9\n", "B\u00e9\r\n")["applied"] is True
    assert (project / "main.tex").read_bytes() == "a\r\nB\u00e9\r\nc\r\n".encode("cp1252")


@pytest.mark.parametrize("old", ["zzz", "\n", "x"])
def test_edit_old_text_missing_or_twice_refused(agent, sid, project, conn, pid, client, old):
    (project / "main.tex").write_bytes(b"x\nx\ny\n")
    assert edit(agent, sid, old, "Q") == {"applied": False, "message": READ_AGAIN}
    assert (project / "main.tex").read_bytes() == b"x\nx\ny\n"
    assert list_entries(conn, pid, "main.tex") == [] and pending(client, pid) == []


def test_second_agent_edit_on_changed_text_is_refused(client, agent, sid, pid, project):
    codex = open_session(agent, project, "codex")
    first = edit(agent, sid, "b\n", "B\n", reason="claude's")
    assert edit(agent, codex, "b\n", "bee\n") == {"applied": False, "message": READ_AGAIN}
    second = edit(agent, codex, "c\n", "C\n", reason="codex's")
    assert second["applied"] is True
    assert (project / "main.tex").read_bytes() == b"a\nB\nC\n"
    rows = {c["id"]: (c["label"], c["colour"], c["reason"]) for c in pending(client, pid)}
    assert rows == {first["change_id"]: ("Claude", "agent-claude", "claude's"),
                    second["change_id"]: ("Codex", "agent-codex", "codex's")}
    # each session lists only its own pending changes
    assert first["change_id"] in agent.get(f"/api/v1/agent/{sid}/pending").json()["text"]
    assert first["change_id"] not in agent.get(f"/api/v1/agent/{codex}/pending").json()["text"]


def test_edit_refused_when_draft_waits(client, agent, sid, pid, project, conn):
    put_draft(client, pid, "main.tex", "a\nb\nc\nunsaved\n")
    assert edit(agent, sid, "b\n", "B\n") == {"applied": False, "message": DRAFT_WAITS}
    assert (project / "main.tex").read_bytes() == b"a\nb\nc\n"
    assert [d["path"] for d in client.get(f"/api/v1/projects/{pid}/drafts").json()] == ["main.tex"]
    assert list_entries(conn, pid, "main.tex") == [] and pending(client, pid) == []


@pytest.mark.parametrize("path", ["../x.tex", "C:/Windows/x.tex"])
def test_edit_and_create_refuse_paths_outside_project(agent, sid, path):
    for kind, body in (("edit", {"old": "a", "new": "b"}), ("create", {"text": "x"})):
        r = agent.post(f"/api/v1/agent/{sid}/{kind}", json={"path": path, "reason": "r", **body})
        assert r.status_code == 400 and r.json()["code"] == "path_outside_project"


def test_edit_with_a_lone_surrogate_is_422(agent, sid, project, client, pid):
    body = '{"path": "main.tex", "old": "b", "new": "\\ud800", "reason": "r"}'
    r = agent.post(f"/api/v1/agent/{sid}/edit", content=body, headers={"Content-Type": "application/json"})
    assert r.status_code == 422
    assert (project / "main.tex").read_bytes() == b"a\nb\nc\n" and pending(client, pid) == []


def test_create_refuses_existing(client, agent, sid, pid, project, events):
    for path in ("main.tex", "MAIN.TEX"):
        r = create(agent, sid, path, "x\n")
        assert r["applied"] is False and "already exists" in r["message"]
    assert (project / "main.tex").read_bytes() == b"a\nb\nc\n"
    put_draft(client, pid, "draft-only.tex", "typed\n")  # a new file a window has but has not saved
    assert create(agent, sid, "draft-only.tex", "x\n")["applied"] is False
    for path in ("pic.png", "main.aux", "tool.exe"):
        r = create(agent, sid, path, "x\n")
        assert r["applied"] is False and "text files" in r["message"]
        assert not (project / path).exists()
    r = create(agent, sid, "refs.bib", "@book{a,}\n", reason="add refs")
    assert r["applied"] is True
    assert (project / "refs.bib").read_bytes() == b"@book{a,}\n"
    assert [p for k, p in events if k == "agent.change"][-1]["path"] == "refs.bib"
    [c] = pending(client, pid)
    assert (c["path"], c["before_text"], c["after_text"], c["start_line"], c["end_line"]) == \
        ("refs.bib", "", "@book{a,}\n", 1, 1)
    assert create(agent, sid, "refs.bib", "again\n")["applied"] is False


def test_keep_and_undo_closed_file(client, agent, sid, pid, project, conn, paths, events):
    kept = edit(agent, sid, "a\n", "A\n")["change_id"]
    undone = edit(agent, sid, "c\n", "C1\nC2\n")["change_id"]
    r = client.post(f"{UI}/changes/{kept}/keep")
    assert r.status_code == 200 and r.json()["state"] == "kept"
    assert ("agent.change_kept", {"change_id": kept, "project_id": pid, "path": "main.tex"}) in events
    assert [c["id"] for c in pending(client, pid)] == [undone]
    r = client.post(f"{UI}/changes/{undone}/undo")
    assert r.status_code == 200 and r.json()["state"] == "undone"
    assert (project / "main.tex").read_bytes() == b"A\nb\nc\n"
    assert ("agent.change_undone", {"change_id": undone, "project_id": pid, "path": "main.tex"}) in events
    assert pending(client, pid) == []
    # History keeps the agent's version too
    saved = [read_entry(conn, paths, pid, e.id)[1] for e in list_entries(conn, pid, "main.tex")]
    assert b"A\nb\nC1\nC2\n" in saved
    for action in ("keep", "undo"):
        assert client.post(f"{UI}/changes/{undone}/{action}").status_code == 409
    assert client.post(f"{UI}/changes/nope/keep").status_code == 404
    assert agent.get(f"/api/v1/agent/{sid}/pending").json()["text"] == "No pending changes."


def test_keep_all_and_undo_all(client, agent, sid, pid, project):
    edit(agent, sid, "a\n", "A\n")
    edit(agent, sid, "b\n", "B\n")
    r = client.post(f"{UI}/{pid}/keep-all")
    assert r.status_code == 200 and len(r.json()["kept"]) == 2 and pending(client, pid) == []
    first = edit(agent, sid, "A\nB\n", "AB\n")["change_id"]  # then a change over the first change's text
    second = edit(agent, sid, "AB\n", "ab\n")["change_id"]
    third = edit(agent, sid, "c\n", "C\n")["change_id"]
    user_save(client, pid, "ab\nC!\n")  # the user changed the third block
    r = client.post(f"{UI}/{pid}/undo-all")
    assert r.status_code == 200
    body = r.json()
    assert body["undone"] == [second, first]  # newest first, so each block's text matches again
    assert body["skipped"] == [{"change_id": third, "path": "main.tex", "message": BLOCK_CHANGED}]
    assert (project / "main.tex").read_bytes() == b"A\nB\nC!\n"
    assert [c["id"] for c in pending(client, pid)] == [third]


def test_undo_after_save_restores_previous_text(client, agent, sid, pid, project):
    change = edit(agent, sid, "b\n", "B1\nB2\n")["change_id"]
    user_save(client, pid, "top\na\nB1\nB2\nc\nend\n")  # the user saved more text around the block
    r = client.post(f"{UI}/changes/{change}/undo")
    assert r.status_code == 200, r.text
    assert (project / "main.tex").read_bytes() == b"top\na\nb\nc\nend\n"


def test_undo_refused_when_block_changed(client, agent, sid, pid, project):
    change = edit(agent, sid, "b\n", "B1\nB2\n")["change_id"]
    user_save(client, pid, "a\nB1 edited\nB2\nc\n")
    r = client.post(f"{UI}/changes/{change}/undo")
    assert r.status_code == 409 and r.json()["code"] == "block_changed"
    assert r.json()["message"] == BLOCK_CHANGED
    assert (project / "main.tex").read_bytes() == b"a\nB1 edited\nB2\nc\n"
    [c] = pending(client, pid)  # still listed, with its old text for Show old
    assert c["before_text"] == "b\n"


def test_undo_of_deleted_text_puts_it_back(client, agent, sid, pid, project):
    change = edit(agent, sid, "b\n", "")["change_id"]
    assert (project / "main.tex").read_bytes() == b"a\nc\n"
    assert client.post(f"{UI}/changes/{change}/undo").status_code == 200
    assert (project / "main.tex").read_bytes() == b"a\nb\nc\n"


def test_undo_waits_for_the_window_when_file_has_a_draft(client, agent, sid, pid, project):
    change = edit(agent, sid, "b\n", "B\n")["change_id"]
    put_draft(client, pid, "main.tex", "a\nB\nc\ntyping\n")
    r = client.post(f"{UI}/changes/{change}/undo")
    assert r.status_code == 409 and r.json()["code"] == "has_drafts"
    assert r.json()["message"] == UNDO_DRAFT_WAITS
    assert (project / "main.tex").read_bytes() == b"a\nB\nc\n"  # the draft is never overwritten
    assert [d["path"] for d in client.get(f"/api/v1/projects/{pid}/drafts").json()] == ["main.tex"]
    # open in a window (a background tab included): the window undoes it, see test_agent_window_edits.py


def test_draft_stored_during_an_agent_write_survives(client, agent, sid, pid, project, paths, monkeypatch):
    from studio.agent import changes
    from studio.files.drafts import Draft, list_drafts, write_draft
    real = changes.save_text

    def draft_arrives_first(conn, paths_, project_id, *args, **kwargs):
        write_draft(paths_, project_id, Draft("main.tex", "typed just now\n", None, "utf-8", "lf", "t"))
        return real(conn, paths_, project_id, *args, **kwargs)

    monkeypatch.setattr(changes, "save_text", draft_arrives_first)
    assert edit(agent, sid, "b\n", "B\n")["applied"] is True
    assert [d.content for d in list_drafts(paths, pid)] == ["typed just now\n"]


def test_undo_does_not_clear_a_draft_stored_during_its_write(client, agent, sid, pid, project, paths, monkeypatch):
    from studio.agent import changes
    from studio.files.drafts import Draft, list_drafts, write_draft
    change = edit(agent, sid, "b\n", "B\n")["change_id"]
    real = changes.save_text

    def draft_arrives_first(conn, paths_, project_id, *args, **kwargs):
        write_draft(paths_, project_id, Draft("main.tex", "typed just now\n", None, "utf-8", "lf", "t"))
        return real(conn, paths_, project_id, *args, **kwargs)

    monkeypatch.setattr(changes, "save_text", draft_arrives_first)
    assert client.post(f"{UI}/changes/{change}/undo").status_code == 200
    assert (project / "main.tex").read_bytes() == b"a\nb\nc\n"
    assert [d.content for d in list_drafts(paths, pid)] == ["typed just now\n"]


def test_undo_finds_the_agents_block_after_lines_shift(client, agent, sid, pid, project):
    (project / "main.tex").write_bytes(b"a\n}\nb\nz\n")
    change = edit(agent, sid, "z\n", "}\n")["change_id"]  # two "}" lines now; the agent's is the second
    user_save(client, pid, "new 1\nnew 2\na\n}\nb\n}\n")
    assert client.post(f"{UI}/changes/{change}/undo").status_code == 200
    assert (project / "main.tex").read_bytes() == b"new 1\nnew 2\na\n}\nb\nz\n"


@pytest.mark.parametrize("users", [
    b"a\n}\n}\nb\n}\n",  # the user added another copy of the block: which one is the agent's is unknown
    b"a\n}\nb\n",  # the agent's block was deleted; an identical line of the user's remains
])
def test_undo_refused_when_the_block_is_ambiguous(client, agent, sid, pid, project, users):
    (project / "main.tex").write_bytes(b"a\n}\nb\nz\n")
    change = edit(agent, sid, "z\n", "}\n")["change_id"]
    user_save(client, pid, users.decode())
    r = client.post(f"{UI}/changes/{change}/undo")
    assert r.status_code == 409 and r.json()["message"] == BLOCK_CHANGED
    assert (project / "main.tex").read_bytes() == users


def test_undo_never_matches_inside_a_line(client, agent, sid, pid, project):
    (project / "main.tex").write_bytes(b"abc\nx\n")
    change = edit(agent, sid, "x\n", "c\n")["change_id"]
    user_save(client, pid, "abc\n")  # the agent's line is gone; "c\n" still ends "abc\n"
    r = client.post(f"{UI}/changes/{change}/undo")
    assert r.status_code == 409 and r.json()["code"] == "block_changed"
    assert (project / "main.tex").read_bytes() == b"abc\n"


def test_edit_inside_a_line_marks_the_whole_line(client, agent, sid, pid, project):
    (project / "main.tex").write_bytes(b"one two three\n")
    change = edit(agent, sid, "two", "2")["change_id"]
    [c] = pending(client, pid)
    assert (c["before_text"], c["after_text"]) == ("one two three\n", "one 2 three\n")
    assert client.post(f"{UI}/changes/{change}/undo").status_code == 200
    assert (project / "main.tex").read_bytes() == b"one two three\n"


@pytest.fixture
def bin_(monkeypatch):
    import os
    trashed = []

    def send2trash(path):
        trashed.append(path)
        os.remove(path)

    monkeypatch.setattr("studio.files.ops.send2trash", send2trash)
    return trashed


def test_undo_of_a_created_file_sends_it_to_the_recycle_bin(client, agent, sid, pid, project, bin_):
    change = create(agent, sid, "refs.bib", "@book{a,}\n")["change_id"]
    assert client.post(f"{UI}/changes/{change}/undo").status_code == 200
    assert not (project / "refs.bib").exists() and len(bin_) == 1 and bin_[0].endswith("refs.bib")


def test_undo_of_a_created_file_refused_once_changed(client, agent, sid, pid, project, bin_):
    change = create(agent, sid, "refs.bib", "@book{a,}\n")["change_id"]
    user_save(client, pid, "@book{a,}\n@book{b,}\n", path="refs.bib")
    r = client.post(f"{UI}/changes/{change}/undo")
    assert r.status_code == 409 and r.json()["message"] == CREATED_CHANGED
    assert (project / "refs.bib").read_bytes() == b"@book{a,}\n@book{b,}\n" and bin_ == []


def test_create_in_a_missing_folder_says_so(client, agent, sid, pid, project):
    assert create(agent, sid, "nope/refs.bib", "x\n") == {
        "applied": False, "message": "That folder doesn't exist. Agents can only create files in existing folders."}
    assert not (project / "nope").exists() and pending(client, pid) == []


def test_changes_since_leaves_out_the_sessions_own_edits(client, agent, sid, pid, project):
    agent.get(f"/api/v1/agent/{sid}/changes")
    edit(agent, sid, "b\n", "B\n")
    create(agent, sid, "refs.bib", "@book{a,}\n")
    assert agent.get(f"/api/v1/agent/{sid}/changes").json()["text"] == "No changes."
    # The user's own change around an agent edit is still reported; the agent's is not.
    (project / "main.tex").write_bytes(b"a\nB\nc\nuser\n")
    edit(agent, sid, "a\n", "A\n")
    text = agent.get(f"/api/v1/agent/{sid}/changes").json()["text"]
    assert "user" in text and "   1| A" not in text
    # Another session sees the first one's edits.
    codex = open_session(agent, project, "codex")
    agent.get(f"/api/v1/agent/{codex}/changes")
    edit(agent, sid, "c\n", "C\n")
    assert "   3| C" in agent.get(f"/api/v1/agent/{codex}/changes").json()["text"]


def test_a_failed_registration_leaves_no_session_and_no_count(pid, project, app, monkeypatch):
    from studio.agent import tools

    def boom(*a, **k):
        raise RuntimeError("snapshot failed")
    monkeypatch.setattr(tools, "snapshot_project", boom)
    with TestClient(app, base_url="http://127.0.0.1:8765", raise_server_exceptions=False) as c:
        c.headers[TOKEN_HEADER] = app.state.agent_key
        r = c.post("/api/v1/agent/sessions", json={"client_name": "claude", "cwd": str(project)})
    assert r.status_code == 500
    assert app.state.agent_sessions.active(pid) == [] and app.state.lifecycle._agents == 0


def test_pending_changes_survive_restart(client, agent, sid, pid, paths):
    change = edit(agent, sid, "b\n", "B\n")["change_id"]
    from studio.api.app import create_app
    again = create_app(paths, "T0KEN2", 8765, check_tex_on_start=False)
    with TestClient(again, base_url="http://127.0.0.1:8765") as c:
        c.get("/?token=T0KEN2")
        r = c.get(f"{UI}/{pid}/changes")
        assert r.status_code == 200 and [x["id"] for x in r.json()] == [change]
        assert c.post(f"{UI}/changes/{change}/undo").status_code == 200


def test_agent_ui_routes_need_session_cookie(anon, agent, sid, pid, app):
    change = edit(agent, sid, "b\n", "B\n")["change_id"]
    routes = [("GET", f"{UI}/{pid}/changes"), ("POST", f"{UI}/changes/{change}/keep"),
              ("POST", f"{UI}/changes/{change}/undo"), ("POST", f"{UI}/{pid}/keep-all"),
              ("POST", f"{UI}/{pid}/undo-all")]
    for method, path in routes:
        assert anon.request(method, path).status_code == 401
        assert anon.request(method, path, headers={TOKEN_HEADER: app.state.agent_key}).status_code == 401
    assert agent.get(f"/api/v1/agent/{sid}/pending").status_code == 200


def test_two_additions_before_the_same_line_are_kept_and_undone_separately(client, agent, sid, pid, project):
    first = edit(agent, sid, "c\n", "First\nc\n")["change_id"]
    second = edit(agent, sid, "c\n", "Second\nc\n")["change_id"]
    assert [(c["before_text"], c["after_text"], c["start_line"], c["end_line"]) for c in pending(client, pid)] == [
        ("", "First\n", 3, 3), ("", "Second\n", 4, 4)]  # the line both edits name is in neither
    assert client.post(f"{UI}/changes/{first}/undo").status_code == 200
    assert (project / "main.tex").read_bytes() == b"a\nb\nSecond\nc\n"
    assert client.post(f"{UI}/changes/{second}/undo").status_code == 200  # never taken for a created file
    assert (project / "main.tex").read_bytes() == b"a\nb\nc\n"


def test_undo_of_an_addition_refused_once_changed_names_no_old_text(client, agent, sid, pid, project):
    change = edit(agent, sid, "c\n", "New\nc\n")["change_id"]
    user_save(client, pid, "a\nb\nNew!\nc\n")
    r = client.post(f"{UI}/changes/{change}/undo")
    assert r.status_code == 409 and r.json()["code"] == "block_changed"
    assert r.json()["message"] == "This part has changed since it was added. Nothing was undone."
    assert (project / "main.tex").read_bytes() == b"a\nb\nNew!\nc\n"
