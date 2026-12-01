import pytest

from studio.agent.sessions import AgentSessions, label_and_colour
from studio.errors import NotFound
from studio.lifecycle import Lifecycle
from studio.projects.registry import open_project


@pytest.fixture
def clock():
    t = [0.0]

    def now():
        return t[0]
    now.t = t
    return now


@pytest.fixture
def opened(conn, paths, project):
    return open_project(conn, paths, project)


def test_register_matches_project_and_subfolder(conn, opened, project, clock):
    sessions = AgentSessions(clock=clock)
    (project / "Sub" / "deeper").mkdir(parents=True)
    a = sessions.register("claude-code", str(project), conn)
    b = sessions.register("claude-code", str(project / "Sub" / "deeper"), conn)
    c = sessions.register(None, str(project).upper(), conn)  # case-insensitive
    d = sessions.register(None, str(project / "Sub" / ".." / "Sub"), conn)  # normalised
    assert {a.project_id, b.project_id, c.project_id, d.project_id} == {opened.id}
    assert len({a.id, b.id, c.id, d.id}) == 4
    assert [s.id for s in sessions.active(opened.id)] == [a.id, b.id, c.id, d.id]


def test_register_does_not_match_a_sibling_with_the_same_prefix(conn, opened, project, clock):
    sibling = project.parent / (project.name + "2")
    sibling.mkdir()
    with pytest.raises(NotFound):
        AgentSessions(clock=clock).register(None, str(sibling), conn)


def test_register_unknown_folder_message(conn, tmp_path, clock):
    with pytest.raises(NotFound) as e:
        AgentSessions(clock=clock).register(None, str(tmp_path), conn)
    assert e.value.message == "This folder isn't a MyLaTeX project. Run `mylatex` in it first."
    assert e.value.status == 404


@pytest.mark.parametrize("name,label,colour", [
    ("claude-code", "Claude", "agent-claude"),
    ("CLAUDE", "Claude", "agent-claude"),
    ("Codex CLI", "Codex", "agent-codex"),
    ("gemini-cli", "Gemini", "agent-gemini"),
    ("Cursor", "Cursor", "agent-other"),
    (None, "AI agent", "agent-other"),
    ("", "AI agent", "agent-other"),
    ("   ", "AI agent", "agent-other"),
    ("mcp", "AI agent", "agent-other"),  # the MCP SDK's default client name says nothing
    ("MCP", "AI agent", "agent-other"),
])
def test_labels_and_colours(name, label, colour):
    assert label_and_colour(name) == (label, colour)


def test_session_carries_label_colour_and_client_name(conn, opened, project, clock):
    s = AgentSessions(clock=clock).register("gemini-cli", str(project), conn)
    assert (s.label, s.colour, s.client_name, s.last_seen) == ("Gemini", "agent-gemini", "gemini-cli", 0.0)


def test_session_expires_after_30s(conn, opened, project, clock):
    sessions = AgentSessions(clock=clock)
    s = sessions.register(None, str(project), conn)
    clock.t[0] = 29.9
    assert sessions.expire(clock()) == []
    sessions.ping(s.id)  # last_seen = 29.9
    clock.t[0] = 59.8
    assert sessions.expire(clock()) == []
    clock.t[0] = 59.95
    assert sessions.expire(clock()) == [s.id]
    assert sessions.active(opened.id) == []
    with pytest.raises(NotFound):
        sessions.ping(s.id)


def test_ping_of_a_session_past_its_time_is_404_even_before_the_sweep(conn, opened, project, clock):
    sessions = AgentSessions(clock=clock)
    s = sessions.register(None, str(project), conn)
    clock.t[0] = 31
    with pytest.raises(NotFound):
        sessions.ping(s.id)


def test_close_returns_the_session_once(conn, opened, project, clock):
    sessions = AgentSessions(clock=clock)
    s = sessions.register(None, str(project), conn)
    assert sessions.close(s.id) is s
    assert sessions.close(s.id) is None


def test_agent_session_keeps_backend_alive():
    t = [0.0]
    lc = Lifecycle(60, clock=lambda: t[0])
    assert not lc.should_exit(False)  # nothing ever connected
    lc.agent_connected()  # no window at all
    t[0] = 1000
    assert not lc.should_exit(False)
    lc.agent_disconnected()
    assert not lc.should_exit(False)  # grace counts from the disconnect
    t[0] = 1059.9
    assert not lc.should_exit(False)
    t[0] = 1060
    assert lc.should_exit(False)


def test_a_window_alone_still_exits_and_agent_blocks_it():
    t = [0.0]
    lc = Lifecycle(60, clock=lambda: t[0])
    lc.window_opened()
    lc.agent_connected()
    lc.window_closed()
    t[0] = 500
    assert not lc.should_exit(False)
    lc.agent_disconnected()
    t[0] = 560
    assert lc.should_exit(False)


def test_expired_agent_is_closed_by_the_sweep(app, anon, client, project, clock):
    from studio.api.app import sweep_agents
    app.state.agent_sessions = AgentSessions(clock=clock)
    pid = client.post("/api/v1/projects/open", json={"path": str(project)}).json()["id"]
    r = anon.post("/api/v1/agent/sessions", json={"client_name": "claude", "cwd": str(project)},
                  headers={"X-Studio-Agent-Token": app.state.agent_key})
    sid = r.json()["session_id"]
    events = []
    app.state.hub.publish = lambda t, p: events.append((t, p))
    assert app.state.lifecycle._agents == 1
    sweep_agents(app)  # not yet
    assert app.state.lifecycle._agents == 1 and events == []
    clock.t[0] = 31
    sweep_agents(app)
    assert app.state.lifecycle._agents == 0
    assert events == [("agent.disconnected", {"project_id": pid, "session_id": sid,
                                              "label": "Claude", "colour": "agent-claude"})]
    sweep_agents(app)  # nothing left to close
    assert len(events) == 1
