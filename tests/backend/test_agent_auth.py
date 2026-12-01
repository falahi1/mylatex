import pytest
from fastapi.testclient import TestClient

from studio.config import load_agent_key

TOKEN_HEADER = "X-Studio-Agent-Token"

# Every route under the agent prefix, as (method, path template). Agent routes use the agent token, not the
# session cookie, so they are not in test_routes_files.API_ROUTES.
AGENT_ROUTES = [
    ("POST", "/api/v1/agent/sessions"),
    ("POST", "/api/v1/agent/sessions/{sid}/ping"),
    ("DELETE", "/api/v1/agent/sessions/{sid}"),
    ("GET", "/api/v1/agent/{sid}/project"),
    ("GET", "/api/v1/agent/{sid}/read"),
    ("GET", "/api/v1/agent/{sid}/search"),
    ("GET", "/api/v1/agent/{sid}/changes"),
    ("GET", "/api/v1/agent/{sid}/problems"),
    ("GET", "/api/v1/agent/{sid}/log"),
    ("POST", "/api/v1/agent/{sid}/edit"),
    ("POST", "/api/v1/agent/{sid}/create"),
    ("GET", "/api/v1/agent/{sid}/pending"),
    ("POST", "/api/v1/agent/{sid}/compile"),
]


def test_agent_key_created_and_reused(paths):
    key = load_agent_key(paths)
    assert len(key) >= 43 and paths.agent_key_file.name == "agent.key"
    assert paths.agent_key_file.read_text(encoding="ascii").strip() == key
    assert load_agent_key(paths) == key


@pytest.mark.parametrize("stored", [None, "", "not a key!", "short"])
def test_agent_key_regenerated_when_missing_or_malformed(paths, stored):
    if stored is not None:
        paths.agent_key_file.write_text(stored, encoding="ascii")
    key = load_agent_key(paths)
    assert len(key) >= 43 and paths.agent_key_file.read_text(encoding="ascii").strip() == key


def test_agent_key_never_equals_token_or_session_key(paths):
    from studio.config import load_session_key
    session = load_session_key(paths, "T0KEN")
    paths.agent_key_file.write_text(session, encoding="ascii")
    assert load_agent_key(paths, "T0KEN", session) != session
    paths.agent_key_file.write_text("T" * 43, encoding="ascii")
    assert load_agent_key(paths, "T" * 43, session) != "T" * 43


@pytest.fixture
def agent_key(app):
    return app.state.agent_key


@pytest.fixture
def agent(app, agent_key):
    """A client with the agent token and no cookie."""
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        c.headers[TOKEN_HEADER] = agent_key
        yield c


@pytest.mark.parametrize("method,path", AGENT_ROUTES)
def test_agent_route_needs_token(anon, method, path):
    r = anon.request(method, path.replace("{sid}", "x"), json={"cwd": "C:/x"})
    assert r.status_code == 401 and r.json()["code"] == "unauthorized"
    r = anon.request(method, path.replace("{sid}", "x"), json={"cwd": "C:/x"}, headers={TOKEN_HEADER: "wrong"})
    assert r.status_code == 401


@pytest.mark.parametrize("method,path", AGENT_ROUTES)
def test_agent_route_refuses_origin(agent, method, path):
    for origin in ("http://127.0.0.1:8765", "http://evil.example"):
        r = agent.request(method, path.replace("{sid}", "x"), json={"cwd": "C:/x"}, headers={"Origin": origin})
        assert r.status_code == 403 and r.json()["code"] == "bad_origin"


def test_agent_route_refuses_origin_on_get(app, agent):
    from studio.agent.auth import agent_router
    probe = agent_router("/api/v1/agent-probe")  # the real routes have no GET yet; the rule is the router's

    @probe.get("/x")
    def x():
        return {"ok": True}

    app.include_router(probe)
    assert agent.get("/api/v1/agent-probe/x").status_code == 200
    r = agent.get("/api/v1/agent-probe/x", headers={"Origin": "http://127.0.0.1:8765"})
    assert r.status_code == 403 and r.json()["code"] == "bad_origin"


@pytest.mark.parametrize("method,path", AGENT_ROUTES)
def test_agent_route_refuses_session_cookie_only(client, method, path):
    assert client.cookies.get("studio_session")
    r = client.request(method, path.replace("{sid}", "x"), json={"cwd": "C:/x"})
    assert r.status_code == 401


def test_browser_route_refuses_agent_token_only(anon, agent_key):
    r = anon.get("/api/v1/projects", headers={TOKEN_HEADER: agent_key})
    assert r.status_code == 401


def test_agent_routes_are_the_documented_ones(app):
    actual = {(m.upper(), p) for p, ops in app.openapi()["paths"].items()
              if p.startswith("/api/v1/agent/") for m in ops}  # agent-ui: test_routes_files.API_ROUTES
    assert actual == set(AGENT_ROUTES)


def test_agent_key_is_distinct_from_launch_token_and_session_key(app):
    assert app.state.agent_key not in ("T0KEN", app.state.session_value)


def test_session_routes_end_to_end(agent, client, project):
    pid = client.post("/api/v1/projects/open", json={"path": str(project)}).json()["id"]
    r = agent.post("/api/v1/agent/sessions", json={"client_name": "Claude Code", "cwd": str(project / "sub")})
    assert r.status_code == 200
    body = r.json()
    assert body["project_id"] == pid and body["label"] == "Claude" and body["colour"] == "agent-claude"
    assert body["project_name"] == project.name
    sid = body["session_id"]
    assert agent.post(f"/api/v1/agent/sessions/{sid}/ping").status_code == 204
    assert agent.delete(f"/api/v1/agent/sessions/{sid}").status_code == 204
    assert agent.post(f"/api/v1/agent/sessions/{sid}/ping").status_code == 404


def test_unknown_folder_is_404_with_message(agent, tmp_path):
    r = agent.post("/api/v1/agent/sessions", json={"client_name": None, "cwd": str(tmp_path)})
    assert r.status_code == 404
    assert r.json()["message"] == "This folder isn't a MyLaTeX project. Run `mylatex` in it first."


def test_connect_and_disconnect_events_and_lifecycle(app, agent, client, project):
    client.post("/api/v1/projects/open", json={"path": str(project)})
    events = []
    real = app.state.hub.publish
    app.state.hub.publish = lambda t, p: (events.append((t, p)), real(t, p))
    sid = agent.post("/api/v1/agent/sessions", json={"client_name": "codex", "cwd": str(project)}).json()["session_id"]
    assert app.state.lifecycle.should_exit(False) is False
    agent.delete(f"/api/v1/agent/sessions/{sid}")
    assert [t for t, _ in events] == ["agent.connected", "agent.disconnected"]
    assert events[0][1] == {"project_id": events[1][1]["project_id"], "session_id": sid,
                            "label": "Codex", "colour": "agent-codex"}
    assert app.state.lifecycle._agents == 0
    agent.delete(f"/api/v1/agent/sessions/{sid}")  # a second close changes nothing
    assert app.state.lifecycle._agents == 0 and len(events) == 2
