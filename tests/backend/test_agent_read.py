import threading

import pytest
from fastapi.testclient import TestClient

from studio.agent import tools
from studio.agent.live import LiveWindows
from studio.build.store import create_build, save_problems, set_status
from studio.db import connect
from studio.diagnostics.problems import Problem

TOKEN_HEADER = "X-Studio-Agent-Token"
UI = "/api/v1/agent-ui"


@pytest.fixture
def agent(app):
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        c.headers[TOKEN_HEADER] = app.state.agent_key
        yield c


@pytest.fixture
def pid(client, project):
    return client.post("/api/v1/projects/open", json={"path": str(project)}).json()["id"]


@pytest.fixture
def sid(agent, pid, project):
    return agent.post("/api/v1/agent/sessions", json={"client_name": "claude", "cwd": str(project)}).json()["session_id"]


def url(sid, name):
    return f"/api/v1/agent/{sid}/{name}"


def numbered(n, word="line"):
    return "".join(f"{word} {i}\n" for i in range(1, n + 1))


def put_draft(client, pid, path, content):
    r = client.put(f"/api/v1/projects/{pid}/draft", json={"path": path, "content": content, "base_hash": None,
                                                           "encoding": "utf-8", "eol": "lf"})
    assert r.status_code == 204


def announce(client, window, pid, path=None):
    r = client.post(f"{UI}/windows/{window}/active", json={"project_id": pid, "path": path})
    assert r.status_code == 204, r.text


@pytest.fixture
def fast_flush(monkeypatch):
    monkeypatch.setattr(tools, "FLUSH_TIMEOUT_S", 0.05)


# ---------------------------------------------------------------- project

def test_project_info_lists_text_files_and_folders_only(agent, sid, project):
    (project / "sub").mkdir()
    (project / "sub" / "a.tex").write_text("abc")
    (project / "pic.png").write_bytes(b"\x89PNG\x00")
    (project / "main.aux").write_text("x")
    text = agent.get(url(sid, "project")).json()["text"]
    assert project.name in text and "pdflatex" in text and "restricted" in text
    assert "main.tex 6" in text and "sub/" in text and "sub/a.tex 3" in text
    assert "pic.png" not in text and "main.aux" not in text


# ---------------------------------------------------------------- read

def test_read_returns_draft_when_window_has_unsaved_text(client, agent, sid, pid, fast_flush):
    put_draft(client, pid, "main.tex", "unsaved\n")
    # no window is open: the draft is still the latest text, but nobody is editing it
    text = agent.get(url(sid, "read"), params={"path": "main.tex"}).json()["text"]
    assert text.splitlines()[0] == "main.tex lines 1–1 of 1 (draft waiting to be restored)"
    assert "   1| unsaved" in text
    announce(client, "w1", pid, "main.tex")
    text = agent.get(url(sid, "read"), params={"path": "main.tex"}).json()["text"]
    assert text.splitlines()[0] == "main.tex lines 1–1 of 1 (unsaved text in MyLaTeX)" and "unsaved" in text
    client.delete(f"/api/v1/projects/{pid}/draft", params={"path": "main.tex"})
    text = agent.get(url(sid, "read"), params={"path": "main.tex"}).json()["text"]
    assert text.splitlines()[0] == "main.tex lines 1–1 of 1 (saved)" and "   1| hello" in text


def test_read_line_range_and_cap(agent, sid, project):
    (project / "big.tex").write_text(numbered(812))
    lines = agent.get(url(sid, "read"), params={"path": "big.tex"}).json()["text"].splitlines()
    assert lines[0] == "big.tex lines 1–400 of 812 (saved)" and len(lines) == 401
    assert lines[1] == "   1| line 1" and lines[-1] == " 400| line 400"
    lines = agent.get(url(sid, "read"), params={"path": "big.tex", "start": 41, "end": 43}).json()["text"].splitlines()
    assert lines == ["big.tex lines 41–43 of 812 (saved)", "  41| line 41", "  42| line 42", "  43| line 43"]
    lines = agent.get(url(sid, "read"), params={"path": "big.tex", "start": 801, "end": 5000}).json()["text"].splitlines()
    assert lines[0] == "big.tex lines 801–812 of 812 (saved)" and len(lines) == 13
    lines = agent.get(url(sid, "read"), params={"path": "big.tex", "start": 2, "end": 5000}).json()["text"].splitlines()
    assert lines[0] == "big.tex lines 2–401 of 812 (saved)" and len(lines) == 401
    past = agent.get(url(sid, "read"), params={"path": "big.tex", "start": 900}).json()["text"]
    assert "812 lines" in past and "line 9" not in past


def test_read_flushes_windows_first(client, agent, sid, pid, app, monkeypatch):
    announce(client, "w1", pid, "main.tex")
    events = []
    real = app.state.hub.publish

    def publish(kind, payload):
        real(kind, payload)
        events.append((kind, payload))
        if kind == "agent.flush_request":
            def window():  # the window sends its draft with the existing draft PUT, then answers
                put_draft(client, pid, "main.tex", "typed a moment ago\n")
                client.post(f"{UI}/requests/{payload['request_id']}/answer", json={"window_id": "w1"})
            threading.Thread(target=window, daemon=True).start()

    monkeypatch.setattr(app.state.hub, "publish", publish)
    text = agent.get(url(sid, "read"), params={"path": "main.tex"}).json()["text"]
    assert "typed a moment ago" in text and "(unsaved text in MyLaTeX)" in text
    kind, payload = events[0]
    assert kind == "agent.flush_request" and payload["window_ids"] == ["w1"] and payload["path"] == "main.tex"


def test_read_does_not_wait_without_a_window(agent, sid, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("no window is open, nothing to wait for")
    monkeypatch.setattr(LiveWindows, "request", boom)
    assert agent.get(url(sid, "read"), params={"path": "main.tex"}).status_code == 200


@pytest.mark.parametrize("path", ["../x.tex", "..\\x.tex", "C:/Windows/win.ini", "/etc/passwd", "sub/../../x"])
def test_read_refuses_paths_outside_project(agent, sid, path):
    r = agent.get(url(sid, "read"), params={"path": path})
    assert r.status_code == 400 and r.json()["code"] == "path_outside_project"


def test_read_missing_binary_and_unknown_session(agent, sid, project):
    assert agent.get(url(sid, "read"), params={"path": "nope.tex"}).status_code == 404
    (project / "b.png").write_bytes(b"\x89PNG\x00\x01")
    assert agent.get(url(sid, "read"), params={"path": "b.png"}).json()["code"] == "not_text"
    assert agent.get(url("nope", "read"), params={"path": "main.tex"}).status_code == 404


# ---------------------------------------------------------------- search

def test_search_hits_and_cap(agent, sid, project):
    (project / "a.tex").write_text("Needle one\nnothing\nneedle two\n")
    (project / "many.tex").write_text("needle\n" * 150)
    (project / "b.png").write_bytes(b"needle\x00\x01")
    r = agent.get(url(sid, "search"), params={"q": "needle"}).json()["text"].splitlines()
    assert "a.tex:1: Needle one" in r and "a.tex:3: needle two" in r
    hits = [x for x in r if ":" in x and "needle" in x.lower()]
    assert len(hits) == 100 and not any("b.png" in x for x in r)
    assert r[-1].startswith("…") and "more" in r[-1]
    assert agent.get(url(sid, "search"), params={"q": "zzzz"}).json()["text"] == "No matches."


def test_search_is_plain_text_never_a_regex(agent, sid, project):
    import time
    (project / "evil.tex").write_text("a" * 300 + "b\n" + "price (a+)+$ and ^x.*\n")
    t0 = time.monotonic()
    got = agent.get(url(sid, "search"), params={"q": "(a+)+$"}).json()["text"]
    assert time.monotonic() - t0 < 2 and got == "evil.tex:2: price (a+)+$ and ^x.*"
    assert agent.get(url(sid, "search"), params={"q": "ne+dle", "regex": "true"}).json()["text"] == "No matches."  # regex is ignored
    assert agent.get(url(sid, "search"), params={"q": "^X.*"}).json()["text"] == "evil.tex:2: price (a+)+$ and ^x.*"


def test_search_sees_unsaved_draft_text(client, agent, sid, pid):
    put_draft(client, pid, "main.tex", "only in the draft\n")
    assert agent.get(url(sid, "search"), params={"q": "only in"}).json()["text"] == "main.tex:1: only in the draft"


def test_read_returns_long_lines_whole_and_marks_a_cut(agent, sid, project):
    para = "word " * 66 + "end."  # 334 characters: one paragraph per line is common in LaTeX
    huge = "x" * 4000 + "TAIL" + "y" * 996  # 5000 characters
    (project / "long.tex").write_text(f"{para}\n{huge}\nlast\n")
    lines = agent.get(url(sid, "read"), params={"path": "long.tex"}).json()["text"].splitlines()
    assert lines[0] == "long.tex lines 1–3 of 3 (saved)"
    assert lines[1] == f"   1| {para}"
    assert lines[2] == f"   2| {'x' * 4000}… (+1000 characters; read a narrower range or search)"
    assert lines[3] == "   3| last"


def test_read_stops_at_the_total_character_cap(agent, sid, project):
    (project / "wide.tex").write_text(("z" * 3000 + "\n") * 100)  # 300 000 characters in 100 lines
    text = agent.get(url(sid, "read"), params={"path": "wide.tex"}).json()["text"]
    lines = text.splitlines()
    assert len(text) <= tools.MAX_READ_CHARS + 200
    shown = len(lines) - 2
    assert 0 < shown < 100
    assert lines[0] == f"wide.tex lines 1–{shown} of 100 (saved)"
    assert lines[-1] == f"… more lines: read from line {shown + 1}"
    more = agent.get(url(sid, "read"), params={"path": "wide.tex", "start": shown + 1}).json()["text"]
    assert more.splitlines()[0].startswith(f"wide.tex lines {shown + 1}–")


def test_search_matches_the_whole_line_and_shows_the_hit(agent, sid, project):
    line = "a" * 400 + "the hidden phrase" + "b" * 600
    (project / "para.tex").write_text(f"short line\n{line}\n")
    got = agent.get(url(sid, "search"), params={"q": "Hidden Phrase"}).json()["text"]
    assert got.startswith("para.tex:2: …") and got.endswith("…")
    shown = got.removeprefix("para.tex:2: ").strip("…")
    assert "the hidden phrase" in shown and len(shown) <= 120


# ---------------------------------------------------------------- changes

def test_changes_since_returns_only_changed_lines(agent, sid, project):
    body = numbered(100)
    (project / "doc.tex").write_text(body)
    # session was registered before doc.tex existed: it is new
    first = agent.get(url(sid, "changes")).json()
    assert "doc.tex" in first["text"] and "new file" in first["text"]
    cursor = first["cursor"]
    again = agent.get(url(sid, "changes"), params={"since": cursor}).json()
    assert again["text"] == "No changes." and again["cursor"] != cursor
    (project / "doc.tex").write_text(body.replace("line 50\n", "CHANGED fifty\n").replace("line 51\n", "") + "tail\n")
    got = agent.get(url(sid, "changes"), params={"since": again["cursor"]}).json()
    text = got["text"]
    assert "doc.tex" in text and "CHANGED fifty" in text and "tail" in text
    assert "line 10" not in text and "line 99" not in text and "main.tex" not in text
    assert "  50| CHANGED fifty" in text
    assert agent.get(url(sid, "changes"), params={"since": got["cursor"]}).json()["text"] == "No changes."


def test_changes_report_deleted_and_read_resets_baseline(agent, sid, project):
    agent.get(url(sid, "changes"))
    (project / "main.tex").write_text("changed by someone\n")
    agent.get(url(sid, "read"), params={"path": "main.tex"})  # the agent has now seen that text
    assert agent.get(url(sid, "changes")).json()["text"] == "No changes."
    (project / "main.tex").unlink()
    assert "main.tex deleted" in agent.get(url(sid, "changes")).json()["text"]


def test_changes_diff_is_capped(agent, sid, project):
    agent.get(url(sid, "changes"))
    (project / "huge.tex").write_text(numbered(500, "added"))
    text = agent.get(url(sid, "changes")).json()["text"].splitlines()
    assert len(text) <= 201 and text[-1].startswith("…")


def test_changes_snapshot_memory_is_bounded(agent, sid, project, app):
    (project / "big.tex").write_text("x" * (tools.MAX_SNAPSHOT_FILE_BYTES + 1))
    s = app.state.agent_sessions.get(sid)
    from studio.projects.registry import get_project
    c = connect(app.state.paths.db_file)
    try:
        tools.snapshot_project(s, get_project(c, s.project_id), app.state.paths)
    finally:
        c.close()
    assert "big.tex" not in s.snapshots and "main.tex" in s.snapshots


# ---------------------------------------------------------------- problems and log

def make_build(app, pid, problems=(), log=None):
    c = connect(app.state.paths.db_file)
    try:
        create_build(c, "b1", pid, "main.tex", "pdflatex")
        set_status(c, "b1", "failed", error_count=len(problems))
        save_problems(c, "b1", list(problems))
        slug = c.execute("SELECT output_slug FROM projects WHERE id = ?", (pid,)).fetchone()[0]
    finally:
        c.close()
    if log is not None:
        out = app.state.paths.output_root / slug
        out.mkdir(parents=True, exist_ok=True)
        (out / "main.log").write_text(log)


def test_problems_compact(agent, sid, pid, app):
    assert agent.get(url(sid, "problems")).json()["text"] == "No build yet."
    probs = [Problem("error", "undefined_cs", "main.tex", i, f"Undefined control sequence {i}.\nl.{i} \\x")
             for i in range(1, 61)] + [Problem("warning", "overfull", None, None, "Overfull hbox")]
    make_build(app, pid, probs)
    lines = agent.get(url(sid, "problems")).json()["text"].splitlines()
    assert lines[0].startswith("Build failed") and lines[1] == "main.tex:1 error Undefined control sequence 1. l.1 \\x"
    assert len(lines) == 1 + 50 + 1 and lines[-1] == "… and 11 more"


def test_problems_without_file_or_line(agent, sid, pid, app):
    make_build(app, pid, [Problem("warning", "general", None, None, "Overfull hbox"),
                          Problem("error", "x", "a.tex", None, "Boom")])
    lines = agent.get(url(sid, "problems")).json()["text"].splitlines()
    assert "a.tex error Boom" in lines and "- warning Overfull hbox" in lines and not lines[-1].startswith("…")


def test_log_tail_bounded(agent, sid, pid, app):
    assert agent.get(url(sid, "log")).json()["text"] == "No build yet."
    make_build(app, pid, [], log=numbered(300, "log"))
    lines = agent.get(url(sid, "log")).json()["text"].splitlines()
    assert lines[0] == "main.log lines 181–300 of 300" and len(lines) == 121 and lines[-1].endswith("log 300")
    lines = agent.get(url(sid, "log"), params={"around": "150"}).json()["text"].splitlines()
    assert lines[0] == "main.log lines 90–209 of 300" and len(lines) == 121 and any(x.endswith("log 150") for x in lines)
    lines = agent.get(url(sid, "log"), params={"around": "3"}).json()["text"].splitlines()
    assert lines[0] == "main.log lines 1–120 of 300"
    assert agent.get(url(sid, "log"), params={"around": "x"}).status_code == 422


def test_log_missing_is_not_found(agent, sid, pid, app):
    make_build(app, pid, [])
    assert agent.get(url(sid, "log")).status_code == 404


# ---------------------------------------------------------------- window registry (ruling 1)

@pytest.fixture
def clock():
    t = [0.0]

    def now():
        return t[0]
    now.t = t
    return now


class Hub:
    def __init__(self):
        self.events = []

    def publish(self, kind, payload):
        self.events.append((kind, payload))


def test_windows_for_and_most_recent_window(clock):
    live = LiveWindows(Hub(), clock)
    live.announce("a", "p1", "main.tex")
    clock.t[0] = 1
    live.announce("b", "p1", "main.tex")
    live.announce("c", "p2", "main.tex")
    assert sorted(live.windows_for("p1")) == ["a", "b"] and live.windows_for("p3") == []
    assert live.most_recent_window("p1", "main.tex") == "b"
    clock.t[0] = 2
    live.announce("a", "p1", "main.tex")  # the later announcement wins
    assert live.most_recent_window("p1", "MAIN.TEX") == "a"
    live.announce("a", "p1", None)
    assert live.most_recent_window("p1", "main.tex") == "b" and live.most_recent_window("p1", "x.tex") is None
    live.announce("b", "p2", None)  # a window that moves to another project leaves the first
    assert live.windows_for("p1") == ["a"]


def test_most_recent_window_prefers_the_active_tab_then_background_tabs(clock):
    live = LiveWindows(Hub(), clock)
    live.announce("a", "p1", "main.tex", ("main.tex", "ch1.tex"))
    clock.t[0] = 1
    live.announce("b", "p1", "other.tex", ("CH1.TEX", "main.tex"))
    assert live.most_recent_window("p1", "main.tex") == "a"  # active in a, though b announced later
    assert live.most_recent_window("p1", "ch1.tex") == "b"  # background in both: the latest
    assert live.most_recent_window("p1", "other.tex") == "b"
    assert live.most_recent_window("p2", "ch1.tex") is None and live.most_recent_window("p1", "x.tex") is None
    live.announce("a", "p1", None)  # a closed its tabs
    assert live.most_recent_window("p1", "main.tex") == "b"


def test_window_route_canonicalises_open_paths(client, pid, app):
    r = client.post(f"{UI}/windows/w1/active", json={"project_id": pid, "path": None, "open_paths": ["MAIN.TEX"]})
    assert r.status_code == 204
    assert app.state.live.most_recent_window(pid, "main.tex") == "w1"
    r = client.post(f"{UI}/windows/w1/active", json={"project_id": pid, "path": None, "open_paths": ["../x"]})
    assert r.status_code == 400 and r.json()["code"] == "path_outside_project"


def test_window_dropped_after_60_s_without_announcement(clock):
    live = LiveWindows(Hub(), clock)
    live.announce("a", "p1", "main.tex")
    clock.t[0] = 59.9
    live.announce("b", "p1", "main.tex")
    assert sorted(live.windows_for("p1")) == ["a", "b"]
    clock.t[0] = 60.0
    assert live.windows_for("p1") == ["b"] and live.most_recent_window("p1", "main.tex") == "b"
    live.drop("b")
    assert live.windows_for("p1") == []


def test_window_with_an_open_socket_never_times_out(clock):
    """A minimised window's timers run about once a minute: its open socket is what says it is alive."""
    live = LiveWindows(Hub(), clock)
    live.socket_opened("a")
    live.announce("a", "p1", "main.tex")
    live.announce("b", "p1", "main.tex")  # no socket: the timer applies
    clock.t[0] = 600.0
    assert live.windows_for("p1") == ["a"] and live.most_recent_window("p1", "main.tex") == "a"
    live.socket_closed("a")
    assert live.windows_for("p1") == []


def test_request_collects_answers_and_times_out(clock):
    hub = Hub()
    live = LiveWindows(hub, clock)

    def answer_when_published():
        while not hub.events:
            pass
        kind, payload = hub.events[0]
        live.answer(payload["request_id"], "a", {"n": 1})
        live.answer(payload["request_id"], "zzz", {"n": 9})  # not asked: ignored

    t = threading.Thread(target=answer_when_published)
    t.start()
    got = live.request("p1", "flush", {"path": "main.tex"}, ["a", "b"], 0.3)
    t.join()
    assert got == {"a": {"n": 1}}  # b never answered: what arrived by the timeout
    kind, payload = hub.events[0]
    assert kind == "agent.flush_request" and payload["window_ids"] == ["a", "b"] and payload["path"] == "main.tex"
    assert live.answer("late", "a", {}) is False  # nothing waits any more


def test_request_returns_early_when_all_answered():
    import time
    hub = Hub()
    live = LiveWindows(hub)
    threading.Timer(0.05, lambda: live.answer(hub.events[0][1]["request_id"], "a", {})).start()
    t0 = time.monotonic()
    assert live.request("p", "flush", {}, ["a"], 5.0) == {"a": {}}
    assert time.monotonic() - t0 < 2.0


def test_window_routes(client, pid, app):
    announce(client, "w9", pid, "main.tex")
    assert app.state.live.windows_for(pid) == ["w9"] and app.state.live.most_recent_window(pid, "main.tex") == "w9"
    assert client.post(f"{UI}/windows/w9/active", json={"project_id": "nope", "path": None}).status_code == 404
    r = client.post(f"{UI}/windows/w9/active", json={"project_id": pid, "path": "../x"})
    assert r.status_code == 400 and r.json()["code"] == "path_outside_project"
    r = client.post(f"{UI}/requests/unknown/answer", json={"window_id": "w9"})
    assert r.status_code == 409 and r.json() == {"accepted": False}  # nothing waits: the window takes back its edit


def test_answer_route_delivers_extra_fields(client, app):
    live = app.state.live
    got = {}
    t = threading.Thread(target=lambda: got.update(live.request("p", "ask", {}, ["w"], 2.0)))
    # publish happens inside request(); find its id through the hub
    seen = threading.Event()
    real = app.state.hub.publish
    ids = []

    def publish(kind, payload):
        real(kind, payload)
        ids.append(payload["request_id"])
        seen.set()
    app.state.hub.publish = publish
    t.start()
    assert seen.wait(2)
    r = client.post(f"{UI}/requests/{ids[0]}/answer", json={"window_id": "w", "ok": True, "n": 3})
    assert r.status_code == 204
    t.join()
    assert got == {"w": {"ok": True, "n": 3}}


# ---------------------------------------------------------------- Task 1 review items (ruling 3)

def test_label_capped_and_control_characters_stripped():
    from studio.agent.sessions import label_and_colour
    label, colour = label_and_colour("my\x1b[31m tool\nname\x00" + "x" * 100)
    assert len(label) == 40 and not any(ord(c) < 32 or ord(c) == 127 for c in label) and label.startswith("my[31m toolname")
    assert colour == "agent-other"
    assert label_and_colour("\x00\x01 ") == ("AI agent", "agent-other")
    assert label_and_colour("Claude\x00 Code")[0] == "Claude"


@pytest.mark.parametrize("cwd", ["", "C:/proj\x00/x", "\x00"])
def test_bad_cwd_is_422_not_500(agent, cwd):
    r = agent.post("/api/v1/agent/sessions", json={"client_name": None, "cwd": cwd})
    assert r.status_code == 422 and r.json()["code"] == "invalid_request"


# ---------------------------------------------------------------- fix round 1

def test_changes_no_false_deleted_for_read_files_that_are_not_tracked_text(client, agent, sid, pid, project, fast_flush):
    (project / "x.aux").write_text("aux text\n")
    (project / "pic.svg").write_text("<svg/>\n")
    put_draft(client, pid, "draft_only.tex", "only a window has this\n")
    for p in ("x.aux", "pic.svg", "draft_only.tex"):
        assert agent.get(url(sid, "read"), params={"path": p}).status_code == 200
    assert agent.get(url(sid, "changes")).json()["text"] == "No changes."
    (project / "x.aux").write_text("aux changed\n")  # still followed
    assert "aux changed" in agent.get(url(sid, "changes")).json()["text"]
    (project / "x.aux").unlink()
    assert "x.aux deleted" in agent.get(url(sid, "changes")).json()["text"]


def test_changes_of_a_rewritten_repetitive_file_is_quick_and_summarised(agent, sid, project):
    import time
    (project / "rep.tex").write_text("same\n" * 10000)
    agent.get(url(sid, "changes"))
    (project / "rep.tex").write_text("other\n" * 10000)
    t0 = time.monotonic()
    text = agent.get(url(sid, "changes")).json()["text"]
    assert time.monotonic() - t0 < 5
    assert text == "rep.tex: rewritten (10000 lines changed), read it again"


def test_changes_small_edit_inside_a_big_file_keeps_line_numbers(agent, sid, project):
    (project / "big.tex").write_text(numbered(3000))
    agent.get(url(sid, "changes"))
    (project / "big.tex").write_text(numbered(3000).replace("line 2000\n", "EDITED\n"))
    assert agent.get(url(sid, "changes")).json()["text"].splitlines() == [
        "big.tex", "~ lines 2000–2000 changed (was 1 lines)", "2000| EDITED".rjust(11)]


def test_log_tail_of_a_log_over_the_cap_reads_its_end(agent, sid, pid, app, monkeypatch):
    monkeypatch.setattr("studio.api.routes_agent.MAX_LOG_BYTES", 300)
    make_build(app, pid, [], log=numbered(300, "log"))
    lines = agent.get(url(sid, "log")).json()["text"].splitlines()
    assert lines[0].endswith("of 300") and lines[-1] == " 300| log 300"
    first = int(lines[0].split()[2].split("–")[0])
    assert lines[1] == f"{first:>4}| log {first}" and first > 200


def test_search_includes_draft_only_files(client, agent, sid, pid):
    put_draft(client, pid, "new.tex", "needle in unsaved file\n")
    assert agent.get(url(sid, "search"), params={"q": "needle"}).json()["text"] == "new.tex:1: needle in unsaved file"


def test_request_payload_cannot_override_reserved_keys():
    hub = Hub()
    LiveWindows(hub).request("p", "flush", {"request_id": "evil", "window_ids": ["z"]}, ["a"], 0.01)
    payload = hub.events[0][1]
    assert payload["request_id"] != "evil" and payload["window_ids"] == ["a"]


# ---------------------------------------------------------------- fix round 2

def test_changes_does_not_clobber_a_read_made_while_it_ran(agent, sid, project, app, monkeypatch):
    session = app.state.agent_sessions.get(sid)
    (project / "main.tex").write_text("changed on disk\n")
    real = tools._current_texts

    def with_read_in_between(*a, **k):
        result = real(*a, **k)  # the snapshot was taken before this; the read lands before the store
        tools.remember(session, "main.tex", "what the read saw\n")
        return result

    monkeypatch.setattr(tools, "_current_texts", with_read_in_between)
    assert "changed on disk" in agent.get(url(sid, "changes")).json()["text"]
    assert session.snapshots["main.tex"] == "what the read saw\n"


def test_followed_files_obey_the_size_cap(agent, sid, project, monkeypatch):
    (project / "x.aux").write_text("small\n")
    assert agent.get(url(sid, "read"), params={"path": "x.aux"}).status_code == 200
    (project / "x.aux").write_text("y" * (tools.MAX_SNAPSHOT_FILE_BYTES + 1))
    reads = []
    real = tools.read_text
    monkeypatch.setattr(tools, "read_text", lambda root, rel: (reads.append(rel), real(root, rel))[1])
    assert "x.aux is too large to follow" in agent.get(url(sid, "changes")).json()["text"]
    assert "x.aux" not in reads


# ---------------------------------------------------------------- OneDrive cloud-only files

def _cloud_only(monkeypatch, *names):
    """Marks files cloud-only by name and records every disk read the tools make."""
    from pathlib import Path
    monkeypatch.setattr(tools, "is_cloud_only", lambda path: Path(path).name in names)
    reads = []
    real = tools.read_text
    monkeypatch.setattr(tools, "read_text", lambda root, rel: (reads.append(rel), real(root, rel))[1])
    return reads


def _snapshot(app, sid):
    from studio.projects.registry import get_project
    s = app.state.agent_sessions.get(sid)
    c = connect(app.state.paths.db_file)
    try:
        tools.snapshot_project(s, get_project(c, s.project_id), app.state.paths)
    finally:
        c.close()
    return s.snapshots


def test_snapshot_skips_cloud_only_files(agent, sid, project, app, monkeypatch):
    (project / "chap.tex").write_text("in the cloud\n")
    reads = _cloud_only(monkeypatch, "chap.tex")
    snapshots = _snapshot(app, sid)
    assert "chap.tex" not in snapshots and "main.tex" in snapshots and "chap.tex" not in reads


def test_snapshot_uses_the_draft_of_a_cloud_only_file(client, agent, sid, pid, project, app, monkeypatch):
    (project / "chap.tex").write_text("in the cloud\n")
    put_draft(client, pid, "chap.tex", "the draft\n")
    reads = _cloud_only(monkeypatch, "chap.tex")
    assert _snapshot(app, sid)["chap.tex"] == "the draft\n" and "chap.tex" not in reads


def test_search_skips_cloud_only_files_and_says_so(agent, sid, project, monkeypatch):
    (project / "chap.tex").write_text("needle\n")
    (project / "other.tex").write_text("needle\n")
    (project / "here.tex").write_text("needle here\n")
    reads = _cloud_only(monkeypatch, "chap.tex")
    text = agent.get(url(sid, "search"), params={"q": "needle"}).json()["text"]
    assert text == "here.tex:1: needle here\nother.tex:1: needle\n1 file only in OneDrive was not searched."
    assert "chap.tex" not in reads
    _cloud_only(monkeypatch, "chap.tex", "other.tex", "here.tex")
    text = agent.get(url(sid, "search"), params={"q": "needle"}).json()["text"]
    assert text == "No matches.\n3 files only in OneDrive were not searched."


def test_changes_does_not_follow_a_file_now_only_in_onedrive(agent, sid, project, monkeypatch):
    (project / "chap.tex").write_text("seen\n")
    assert agent.get(url(sid, "read"), params={"path": "chap.tex"}).status_code == 200  # the agent asked
    reads = _cloud_only(monkeypatch, "chap.tex")
    text = agent.get(url(sid, "changes")).json()["text"]
    assert "chap.tex is only in OneDrive, not followed." in text and "too large" not in text
    assert "chap.tex" not in reads
