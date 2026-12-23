"""Agent edits to files open in a window: the window applies them to its live buffer (spec 6.3, Plan 5b Task 4)."""
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from studio.agent import changes
from studio.agent.changes import _block, _line_hits, _line_span, _locate, _trim

TOKEN_HEADER = "X-Studio-Agent-Token"
UI = "/api/v1/agent-ui"
READ_AGAIN = "The text has changed. Read the file again."
BLOCK_CHANGED = "This part has changed since. Its old text is under Show old."
CASES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "agent" / "anchor.cases.json"


@pytest.fixture
def agent(app):
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        c.headers[TOKEN_HEADER] = app.state.agent_key
        yield c


@pytest.fixture
def pid(client, project):
    (project / "main.tex").write_bytes(b"a\nb\nc\n")
    return client.post("/api/v1/projects/open", json={"path": str(project)}).json()["id"]


@pytest.fixture
def sid(agent, pid, project):
    r = agent.post("/api/v1/agent/sessions", json={"client_name": "claude", "cwd": str(project)})
    assert r.status_code == 200, r.text
    return r.json()["session_id"]


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(changes, "WINDOW_TIMEOUT_S", 0.2)


def announce(client, window, pid, path, open_paths=()):
    r = client.post(f"{UI}/windows/{window}/active",
                    json={"project_id": pid, "path": path, "open_paths": list(open_paths)})
    assert r.status_code == 204, r.text


def pending(client, pid):
    return client.get(f"{UI}/{pid}/changes").json()


class Windows:
    """Plays the browser windows: records the requests and answers them with `reply(kind, payload)`."""

    def __init__(self, app, client, monkeypatch):
        self.requests: list[tuple[str, dict]] = []
        self.reply = None
        self.delay = 0.0  # seconds before the window answers
        self.statuses: list[int] = []  # what the answer route said
        real = app.state.hub.publish

        def publish(kind, payload):
            real(kind, payload)
            if not kind.endswith("_request"):
                return
            self.requests.append((kind, payload))
            answer = self.reply(kind, payload) if self.reply else None
            if answer is None:
                return
            body = {"window_id": payload["window_ids"][0], **answer}

            def window():
                time.sleep(self.delay)
                self.statuses.append(client.post(f"{UI}/requests/{payload['request_id']}/answer", json=body).status_code)
            threading.Thread(target=window, daemon=True).start()

        monkeypatch.setattr(app.state.hub, "publish", publish)


@pytest.fixture
def windows(app, client, monkeypatch):
    return Windows(app, client, monkeypatch)


@pytest.fixture
def events(app, monkeypatch, windows):
    seen = []
    inner = app.state.hub.publish

    def publish(kind, payload):
        inner(kind, payload)
        seen.append((kind, payload))

    monkeypatch.setattr(app.state.hub, "publish", publish)
    return seen


APPLIED = {"applied": True, "before_text": "b\n", "after_text": "B1\nB2\n", "start_line": 2, "end_line": 3,
           "occurrences": 1, "occurrence": 0}


def edit(agent, sid, old="b\n", new="B1\nB2\n", path="main.tex", reason="split b"):
    r = agent.post(f"/api/v1/agent/{sid}/edit", json={"path": path, "old": old, "new": new, "reason": reason})
    assert r.status_code == 200, r.text
    return r.json()


def test_edit_open_file_goes_to_most_recent_window(client, agent, sid, pid, project, windows, events, conn):
    announce(client, "w1", pid, "main.tex")
    time.sleep(0.01)
    announce(client, "w2", pid, "other.tex", ["main.tex"])  # newer, but only a background tab
    time.sleep(0.01)
    announce(client, "w3", pid, "main.tex")  # the most recent window showing it
    windows.reply = lambda kind, p: APPLIED
    r = edit(agent, sid, old="b\r\n")  # line endings as the agent sent them: the window's buffer is LF
    assert r["applied"] is True
    [(kind, req)] = windows.requests
    assert kind == "agent.edit_request" and req["window_ids"] == ["w3"]
    assert {k: req[k] for k in ("project_id", "path", "old", "new", "change_id", "label", "colour", "reason")} == {
        "project_id": pid, "path": "main.tex", "old": "b\n", "new": "B1\nB2\n", "change_id": r["change_id"],
        "label": "Claude", "colour": "agent-claude", "reason": "split b"}
    assert (project / "main.tex").read_bytes() == b"a\nb\nc\n"  # the window holds the text; the disk is untouched
    [c] = pending(client, pid)
    assert c["id"] == r["change_id"]
    assert (c["before_text"], c["after_text"], c["start_line"], c["end_line"], c["occurrences"], c["occurrence"]) == \
        ("b\n", "B1\nB2\n", 2, 3, 1, 0)
    assert ("agent.change", {"change_id": r["change_id"], "project_id": pid, "path": "main.tex", "label": "Claude",
                             "colour": "agent-claude", "reason": "split b", "start_line": 2, "end_line": 3}) in events


def test_file_moved_while_its_window_applies_an_edit(client, agent, sid, pid, project, windows, events):
    """The move finds no record of the change yet; Undo must still find the file."""
    def reply(kind, payload):
        r = client.post(f"/api/v1/projects/{pid}/file/rename", json={"from": "main.tex", "to": "new.tex"})
        assert r.status_code == 200, r.text
        return {**APPLIED, "path": "../evil.tex"}  # an answer says nothing about where the change is
    announce(client, "w1", pid, "main.tex")
    windows.reply = reply
    r = edit(agent, sid)
    assert r["applied"] is True
    assert [(c["id"], c["path"]) for c in pending(client, pid)] == [(r["change_id"], "new.tex")]
    assert [p["path"] for kind, p in events if kind == "agent.change"] == ["new.tex"]
    client.delete(f"{UI}/windows/w1")
    (project / "new.tex").write_bytes(b"a\nB1\nB2\nc\n")
    assert client.post(f"{UI}/changes/{r['change_id']}/undo").status_code == 200
    assert (project / "new.tex").read_bytes() == b"a\nb\nc\n" and not (project / "main.tex").exists()


@pytest.mark.parametrize("answer", [None, {"applied": False}])
def test_edit_that_a_window_did_not_apply_leaves_no_row(client, agent, sid, pid, windows, fast, conn, answer):
    seen = []

    def reply(kind, payload):
        id = payload["change_id"]
        seen.append([client.post(f"{UI}/changes/{id}/{what}").status_code for what in ("keep", "undo")])
        assert pending(client, pid) == []
        return answer
    announce(client, "w1", pid, "main.tex")
    windows.reply = reply
    assert edit(agent, sid)["applied"] is False
    assert seen == [[409, 409]]  # there is no change until the window has made it
    assert conn.execute("SELECT COUNT(*) FROM agent_changes").fetchone()[0] == 0


def test_window_no_answer_means_read_again(client, agent, sid, pid, project, windows, events, fast):
    announce(client, "w1", pid, "main.tex")
    assert edit(agent, sid) == {"applied": False, "message": READ_AGAIN}
    assert len(windows.requests) == 1
    assert pending(client, pid) == [] and not [k for k, _ in events if k == "agent.change"]
    assert (project / "main.tex").read_bytes() == b"a\nb\nc\n"


def test_late_answer_is_refused_and_nothing_recorded(client, agent, sid, pid, project, windows, events, fast):
    announce(client, "w1", pid, "main.tex")
    windows.reply = lambda kind, p: APPLIED
    windows.delay = 0.5  # after the 0.2 s the backend waits
    assert edit(agent, sid) == {"applied": False, "message": READ_AGAIN}
    deadline = time.monotonic() + 5
    while not windows.statuses and time.monotonic() < deadline:
        time.sleep(0.02)
    assert windows.statuses == [409]  # the window is told, and takes its edit back
    assert pending(client, pid) == [] and not [k for k, _ in events if k == "agent.change"]


class _Hub:
    def __init__(self):
        self.events = []
        self.on_publish = None

    def publish(self, kind, payload):
        self.events.append((kind, payload))
        if self.on_publish:
            self.on_publish(payload)


@pytest.mark.parametrize("first,second,taken", [
    ({"applied": False}, {"applied": True, "n": 2}, [True, True]),  # the tab that applied it wins
    ({"applied": True, "n": 1}, {"applied": False}, [True, False]),
    ({"applied": True, "n": 1}, {"applied": True, "n": 2}, [True, False]),  # the second tab must take its edit back
])
def test_two_answers_from_one_window_id(first, second, taken):
    from studio.agent.live import LiveWindows
    hub = _Hub()
    live = LiveWindows(hub)
    got = []
    hub.on_publish = lambda p: got.extend([live.answer(p["request_id"], "w", first),
                                           live.answer(p["request_id"], "w", second)])
    answers = live.request("p", "edit", {}, ["w"], 1.0)
    assert got == taken
    assert answers["w"]["applied"] is True


def test_window_leaving_the_project_is_forgotten(client, agent, sid, pid, project, windows):
    announce(client, "w1", pid, "main.tex")
    assert client.delete(f"{UI}/windows/w1", params={"project_id": "other"}).status_code == 204
    assert client.app.state.live.most_recent_window(pid, "main.tex") == "w1"  # it shows another project now
    assert client.delete(f"{UI}/windows/w1", params={"project_id": pid}).status_code == 204
    assert edit(agent, sid)["applied"] is True  # no window has it open: on disk
    assert windows.requests == []
    assert (project / "main.tex").read_bytes() == b"a\nB1\nB2\nc\n"


def test_undo_all_does_not_hold_the_lock_during_window_requests(client, agent, sid, pid, windows):
    announce(client, "w1", pid, "main.tex")
    windows.reply = lambda kind, p: APPLIED
    change = edit(agent, sid)["change_id"]
    seen_free = []

    def reply(kind, p):
        seen_free.append(changes._lock.acquire(blocking=False))
        if seen_free[-1]:
            changes._lock.release()
        return {"applied": True}
    windows.reply = reply
    r = client.post(f"{UI}/{pid}/undo-all")
    assert r.status_code == 200 and r.json() == {"undone": [change], "skipped": []}
    assert seen_free == [True]


@pytest.mark.parametrize("answer", [
    {"applied": False},
    {"applied": True},  # no block
    {**APPLIED, "occurrence": 1},  # not one of the copies
    {**APPLIED, "start_line": 0},
    {**APPLIED, "after_text": 5},
])
def test_window_not_applied_or_malformed_means_read_again(client, agent, sid, pid, windows, fast, answer):
    announce(client, "w1", pid, "main.tex")
    windows.reply = lambda kind, p: answer
    assert edit(agent, sid) == {"applied": False, "message": READ_AGAIN}
    assert pending(client, pid) == []


def test_edit_with_a_draft_goes_to_the_open_window(client, agent, sid, pid, windows):
    """The draft is that window's own unsaved text: the window decides, not the 'hasn't been restored' refusal."""
    client.put(f"/api/v1/projects/{pid}/draft", json={"path": "main.tex", "content": "a\nb\nc\ntyping\n",
                                                      "base_hash": None, "encoding": "utf-8", "eol": "lf"})
    announce(client, "w1", pid, None, ["MAIN.TEX"])
    windows.reply = lambda kind, p: APPLIED
    assert edit(agent, sid)["applied"] is True


def test_undo_in_a_window_goes_to_the_window(client, agent, sid, pid, project, windows, events):
    announce(client, "w1", pid, "main.tex")
    windows.reply = lambda kind, p: APPLIED
    change = edit(agent, sid)["change_id"]
    windows.reply = lambda kind, p: {"applied": True}
    r = client.post(f"{UI}/changes/{change}/undo")
    assert r.status_code == 200 and r.json()["state"] == "undone"
    kind, req = windows.requests[-1]
    assert kind == "agent.undo_request" and req["window_ids"] == ["w1"]
    assert {k: req[k] for k in ("project_id", "path", "change_id", "before_text", "after_text", "occurrences",
                                "occurrence", "create")} == {
        "project_id": pid, "path": "main.tex", "change_id": change, "before_text": "b\n", "after_text": "B1\nB2\n",
        "occurrences": 1, "occurrence": 0, "create": False}
    assert ("agent.change_undone", {"change_id": change, "project_id": pid, "path": "main.tex"}) in events
    assert pending(client, pid) == [] and (project / "main.tex").read_bytes() == b"a\nb\nc\n"


@pytest.mark.parametrize("answer", [{"applied": False}, None])
def test_undo_in_a_window_refused_or_unanswered(client, agent, sid, pid, windows, fast, answer):
    announce(client, "w1", pid, "main.tex")
    windows.reply = lambda kind, p: APPLIED
    change = edit(agent, sid)["change_id"]
    windows.reply = lambda kind, p: answer
    r = client.post(f"{UI}/changes/{change}/undo")
    assert r.status_code == 409 and r.json()["code"] == "block_changed"
    assert r.json()["message"] == BLOCK_CHANGED
    assert [c["id"] for c in pending(client, pid)] == [change]


def test_undo_of_a_created_file_open_in_a_window(client, agent, sid, pid, project, windows, monkeypatch):
    trashed = []
    monkeypatch.setattr("studio.files.ops.send2trash", lambda p: (trashed.append(p), Path(p).unlink()))
    r = agent.post(f"/api/v1/agent/{sid}/create", json={"path": "refs.bib", "text": "@book{a,}\n", "reason": "r"})
    change = r.json()["change_id"]
    announce(client, "w1", pid, "refs.bib")
    windows.reply = lambda kind, p: {"applied": True}  # the window had it clean and closed its tab
    assert client.post(f"{UI}/changes/{change}/undo").status_code == 200
    assert windows.requests[-1][1]["create"] is True
    assert not (project / "refs.bib").exists() and len(trashed) == 1


def test_undo_of_a_created_file_refused_by_the_window_says_why(client, agent, sid, pid, project, windows, fast):
    r = agent.post(f"/api/v1/agent/{sid}/create", json={"path": "refs.bib", "text": "@book{a,}\n", "reason": "r"})
    change = r.json()["change_id"]
    announce(client, "w1", pid, "refs.bib")
    windows.reply = lambda kind, p: {"applied": False}  # the user typed in it
    r = client.post(f"{UI}/changes/{change}/undo")
    assert r.status_code == 409
    assert r.json()["message"] == "This file has changed since it was created. Nothing was undone."


def test_a_tab_waiting_for_the_users_decision_is_not_read_again(client, agent, sid, pid, windows, fast):
    announce(client, "w1", pid, "main.tex")
    windows.reply = lambda kind, p: {"applied": False, "needs_decision": True}  # conflict, deleted or unchecked
    assert edit(agent, sid) == {"applied": False, "message": (
        "This file is waiting for the user's decision in MyLaTeX. Try again after the user has dealt with it.")}
    assert pending(client, pid) == []


def test_changes_since_leaves_out_the_sessions_own_window_edit(client, agent, sid, pid, windows):
    agent.get(f"/api/v1/agent/{sid}/changes")
    announce(client, "w1", pid, "main.tex")
    windows.reply = lambda kind, p: APPLIED
    assert edit(agent, sid)["applied"] is True
    # The window's buffer now holds the agent's text; its draft says so.
    client.put(f"/api/v1/projects/{pid}/draft", json={"path": "main.tex", "content": "a\nB1\nB2\nc\n",
                                                      "base_hash": None, "encoding": "utf-8", "eol": "lf"})
    assert agent.get(f"/api/v1/agent/{sid}/changes").json()["text"] == "No changes."


def test_websocket_close_drops_its_window(client, app, pid):
    live = app.state.live
    with client.websocket_connect("ws://127.0.0.1:8765/ws?window=w7", headers={"origin": "http://127.0.0.1:8765"}):
        announce(client, "w7", pid, "main.tex")
        assert live.windows_for(pid) == ["w7"]
        # a reload: the new socket of the same window opens before the old one closes
        with client.websocket_connect("ws://127.0.0.1:8765/ws?window=w7",
                                      headers={"origin": "http://127.0.0.1:8765"}):
            pass
        time.sleep(0.1)
        assert live.windows_for(pid) == ["w7"]
    deadline = time.monotonic() + 5
    while live.windows_for(pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert live.windows_for(pid) == []


def test_websocket_window_id_is_bounded(client):
    with client.websocket_connect("ws://127.0.0.1:8765/ws?window=" + "x" * 65,
                                  headers={"origin": "http://127.0.0.1:8765"}) as ws:
        ws.close()  # a bad id is ignored, the socket still works


def test_anchor_cases_shared_with_the_window():
    """The window mirrors these rules in TypeScript (frontend/src/agent/anchor.ts) and runs the same cases."""
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    for c in cases["lineHits"]:
        assert _line_hits(c["text"], c["part"]) == c["hits"], c
    for c in cases["edits"]:
        at = c["text"].find(c["old"])
        result = c["text"][:at] + c["new"] + c["text"][at + len(c["old"]):]
        assert (result, at) == (c["result"], c["at"])
        before, after, start = _block(result, at, c["old"], c["new"])
        assert (before, after, start) == (c["before"], c["after"], c["start"]), c
        assert _line_span(result, start, len(after)) == (c["startLine"], c["endLine"])
        hits = _line_hits(result, after)
        assert (len(hits), hits.index(start)) == (c["occurrences"], c["occurrence"])
    for c in cases["trims"]:
        assert list(_trim(c["result"], c["before"], c["after"], c["start"])) == c["trimmed"], c
    for c in cases["locate"]:
        change = SimpleNamespace(after_text=c["after"], occurrences=c["occurrences"], occurrence=c["occurrence"])
        assert _locate(c["text"], change) == c["at"], c
