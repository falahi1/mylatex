"""`mylatex mcp`: the stdio MCP bridge. The end-to-end tests drive a real `python -m studio.cli mcp` with the MCP SDK's
own stdio client, in temp project folders, with LOCALAPPDATA and PROGRAMDATA pointed at temp folders (conftest).
Every backend a test causes to start is found through the temp instance.json and stopped."""
import json
import os
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters, stdio_client
from mcp.types import Implementation

from studio import cli, instance, mcp_bridge
from studio.config import default_data_dir, default_paths, ensure_dirs, instance_file
from studio.db import connect, migrate
from studio.instance import read_instance
from studio.projects.registry import open_project
from test_flow import Events, signed_in_client

REPO = Path(__file__).resolve().parents[2]
NOT_A_PROJECT = "This folder isn't a MyLaTeX project. Run `mylatex` in it first."


# ---------------------------------------------------------------- helpers

def register_project(folder: Path) -> None:
    """What `mylatex` in the folder would do: register it, in the temp app data."""
    paths = default_paths(REPO, default_data_dir())
    ensure_dirs(paths)
    conn = connect(paths.db_file)
    try:
        migrate(conn)
        open_project(conn, paths, folder)
    finally:
        conn.close()


def bridge_env() -> dict:
    return dict(os.environ, PYTHONPATH=str(REPO / "backend"))  # conftest already isolated LOCALAPPDATA/PROGRAMDATA


@asynccontextmanager
async def bridge(cwd: Path, client_name: str = "claude-code"):
    params = StdioServerParameters(command=sys.executable, args=["-m", "studio.cli", "mcp"], cwd=str(cwd),
                                   env=bridge_env())
    with open(os.devnull, "w") as errlog:
        async with stdio_client(params, errlog=errlog) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=60,
                                     client_info=Implementation(name=client_name, version="1.0")) as session:
                await session.initialize()
                yield session


def text_of(result) -> str:
    return "\n".join(c.text for c in result.content)


def stop_backend() -> None:
    """Stop the backend (and its children) named by the temp instance.json, if one was started."""
    info = read_instance(instance_file(default_data_dir()))
    if info is not None:
        subprocess.run(["taskkill", "/PID", str(info.pid), "/T", "/F"], capture_output=True)
        deadline = time.monotonic() + 10
        while _alive(info.pid) and time.monotonic() < deadline:
            time.sleep(0.1)


def _alive(pid: int) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True)
    return f'"{pid}"' in out.stdout


@pytest.fixture
def backend_cleanup():
    yield
    stop_backend()


@pytest.fixture
def thesis(tmp_path):
    root = tmp_path / "thesis"
    root.mkdir()
    (root / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\nHello world.\n\\end{document}\n", encoding="utf-8")
    register_project(root)
    return root


def start_backend_from_test() -> instance.InstanceInfo:
    """A backend the bridge didn't start (so it outlives the bridge, as when the user has Studio open)."""
    instance.start_backend(None, window=False)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        info = read_instance(instance_file(default_data_dir()))
        if info is not None and instance.probe(info):
            return info
        time.sleep(0.1)
    raise AssertionError("the backend didn't start")


# ---------------------------------------------------------------- tools and budget

def test_tool_descriptions_within_budget():
    tools = mcp_bridge.tool_list()
    assert len(tools) == 11
    names = [t.name for t in tools]
    assert len(set(names)) == len(names)
    for t in tools:
        assert t.description and len(t.description) <= 300, t.name
    # Everything the agent is sent for the tool list: names, descriptions and argument schemas.
    total = sum(len(t.name) + len(t.description) + len(json.dumps(t.input_schema)) for t in tools)
    assert total <= 8000


def test_bridge_does_not_import_the_server():
    out = subprocess.run([sys.executable, "-c", "import sys, studio.mcp_bridge; "
                          "print(sorted(m for m in ('fastapi', 'studio.api', 'studio.api.app') if m in sys.modules))"],
                         env=bridge_env(), capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


# ---------------------------------------------------------------- starting Studio and the command line

def test_start_backend_without_a_window(monkeypatch):
    spawned = []

    class FakePopen:
        def __init__(self, args, **kwargs):
            spawned.append((args, kwargs))

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    instance.start_backend(None, window=False)
    [(args, kwargs)] = spawned
    assert args == [str(Path(sys.executable).with_name("pythonw.exe")), "-m", "studio"]  # no --open: no window
    assert kwargs["creationflags"] & subprocess.DETACHED_PROCESS


def test_start_backend_without_a_window_leaves_the_job(monkeypatch):
    spawned = []

    class FakePopen:
        def __init__(self, args, creationflags, **kwargs):
            spawned.append(creationflags)
            if creationflags & subprocess.CREATE_BREAKAWAY_FROM_JOB and len(spawned) == 1 and refuse:
                raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    base = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    refuse = False
    instance.start_backend(None, window=False)
    assert spawned == [base | subprocess.CREATE_BREAKAWAY_FROM_JOB]
    spawned.clear()
    refuse = True  # a job without JOB_OBJECT_LIMIT_BREAKAWAY_OK: start inside it
    instance.start_backend(None, window=False)
    assert spawned == [base | subprocess.CREATE_BREAKAWAY_FROM_JOB, base]
    spawned.clear()
    instance.start_backend("C:/thesis")  # the `mylatex` window start is unchanged
    assert spawned == [base]


class FakeStudio:
    """A stand-in backend on a real loopback port: answers the probe and the routes in `routes`."""

    def __init__(self, routes: dict):
        import http.server
        import threading
        self.routes, self.seen, self.bodies = routes, [], []
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _answer(self):
                route = self.path.split("?")[0]
                fake.seen.append((self.command, route))
                if route == "/":
                    self.send_response(303)
                    self.send_header("Location", "/")
                    self.end_headers()
                    return
                if self.headers.get("Content-Length"):
                    raw = self.rfile.read(int(self.headers["Content-Length"]))
                    if raw:
                        fake.bodies.append((route, json.loads(raw)))
                answer = fake.routes.get((self.command, route), (404, b'{"message": "nope"}', 0))
                if isinstance(answer, list):  # one answer per request, the last one repeating
                    answer = answer.pop(0) if len(answer) > 1 else answer[0]
                status, body, delay = answer
                time.sleep(delay)
                if status is None:  # the connection drops after the request arrived, with no reply
                    self.close_connection = True
                    return
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_DELETE = _answer

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        data = default_data_dir()
        data.mkdir(parents=True, exist_ok=True)
        instance.write_instance(instance_file(data), self.port, "tok", os.getpid())
        (data / "agent.key").write_text("k" * 43, encoding="ascii")

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake_studio():
    made = []
    yield lambda routes: made.append(FakeStudio(routes)) or made[-1]
    for f in made:
        f.close()


def _dead_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


SESSION = (200, b'{"session_id": "s1"}', 0)


def test_a_failed_registration_forgets_the_stale_port(fake_studio, monkeypatch):
    monkeypatch.setattr(mcp_bridge, "start_backend", lambda folder, window: pytest.fail("Studio is running"))
    new = fake_studio({("POST", "/api/v1/agent/sessions"): SESSION,
                       ("GET", "/api/v1/agent/s1/project"): (200, b'{"text": "ok"}', 0)})
    studio = mcp_bridge.Studio()
    studio._port, studio._key = _dead_port(), "old"  # Studio restarted on another port since
    bridge = mcp_bridge.Bridge("C:/thesis", studio)
    assert bridge.call("project_info", {}) == ("ok", False)
    assert studio._port == new.port


def test_a_failed_ping_then_registration_reaches_the_new_port(fake_studio, monkeypatch):
    monkeypatch.setattr(mcp_bridge, "start_backend", lambda folder, window: pytest.fail("Studio is running"))
    new = fake_studio({("POST", "/api/v1/agent/sessions"): SESSION,
                       ("GET", "/api/v1/agent/s1/pending"): (200, b'{"text": "No pending changes."}', 0)})
    studio = mcp_bridge.Studio()
    studio._port, studio._key = _dead_port(), "old"
    bridge = mcp_bridge.Bridge("C:/thesis", studio)
    bridge._sid = "gone"
    bridge.ping()
    assert bridge.call("pending_changes", {}) == ("No pending changes.", False)
    assert studio._port == new.port


def test_a_slow_edit_is_not_sent_twice(fake_studio, monkeypatch):
    monkeypatch.setattr(mcp_bridge, "HTTP_TIMEOUT_S", 0.3)
    f = fake_studio({("POST", "/api/v1/agent/sessions"): SESSION,
                     ("POST", "/api/v1/agent/s1/edit"): (200, b'{"applied": true}', 1.0),
                     ("GET", "/api/v1/agent/s1/pending"): (200, b'{"text": "x"}', 1.0)})
    bridge = mcp_bridge.Bridge("C:/thesis")
    args = {"path": "main.tex", "old": "a", "new": "b", "reason": "r"}
    with pytest.raises(mcp_bridge.BridgeError) as e:
        bridge.call("propose_edit", args)
    assert str(e.value) == "MyLaTeX didn't answer in time. Check the Changes tab before trying again."
    with pytest.raises(mcp_bridge.BridgeError) as e:
        bridge.call("pending_changes", {})
    assert str(e.value) == "MyLaTeX didn't answer in time."
    assert [s for s in f.seen if s[1] != "/"] == [
        ("POST", "/api/v1/agent/sessions"), ("POST", "/api/v1/agent/s1/edit"),
        ("GET", "/api/v1/agent/s1/pending"), ("GET", "/api/v1/agent/s1/pending")]  # the read is tried twice, the edit once
    assert bridge._sid == "s1"  # the session is kept


def test_a_read_that_times_out_is_tried_once_more(fake_studio, monkeypatch):
    monkeypatch.setattr(mcp_bridge, "HTTP_TIMEOUT_S", 0.3)
    f = fake_studio({("POST", "/api/v1/agent/sessions"): SESSION,
                     ("GET", "/api/v1/agent/s1/pending"): [(200, b'{"text": "late"}', 1.0), (200, b'{"text": "ok"}', 0)]})
    bridge = mcp_bridge.Bridge("C:/thesis")
    assert bridge.call("pending_changes", {}) == ("ok", False)
    assert [s for s in f.seen if s[1] != "/"] == [
        ("POST", "/api/v1/agent/sessions"), ("GET", "/api/v1/agent/s1/pending"), ("GET", "/api/v1/agent/s1/pending")]


def test_changes_since_is_not_retried_after_a_timeout(fake_studio, monkeypatch):
    # tools.changes moves the session's snapshots: a second request would find "No changes" and lose them.
    monkeypatch.setattr(mcp_bridge, "HTTP_TIMEOUT_S", 0.3)
    f = fake_studio({("POST", "/api/v1/agent/sessions"): SESSION,
                     ("GET", "/api/v1/agent/s1/changes"): (200, b'{"text": "late"}', 1.0)})
    bridge = mcp_bridge.Bridge("C:/thesis")
    with pytest.raises(mcp_bridge.BridgeError) as e:
        bridge.call("changes_since", {})
    assert str(e.value) == "MyLaTeX didn't answer in time."
    assert [s for s in f.seen if s[1] != "/"] == [("POST", "/api/v1/agent/sessions"), ("GET", "/api/v1/agent/s1/changes")]


def test_an_edit_whose_connection_drops_is_not_sent_again(fake_studio):
    f = fake_studio({("POST", "/api/v1/agent/sessions"): SESSION,
                     ("POST", "/api/v1/agent/s1/edit"): (None, b"", 0)})
    bridge = mcp_bridge.Bridge("C:/thesis")
    with pytest.raises(mcp_bridge.BridgeError) as e:
        bridge.call("propose_edit", {"path": "main.tex", "old": "a", "new": "b", "reason": "r"})
    assert str(e.value) == "MyLaTeX didn't answer in time. Check the Changes tab before trying again."
    assert [s for s in f.seen if s[1] != "/"] == [("POST", "/api/v1/agent/sessions"), ("POST", "/api/v1/agent/s1/edit")]


def test_an_edit_refused_at_a_stale_port_goes_to_the_new_one(fake_studio, monkeypatch):
    monkeypatch.setattr(mcp_bridge, "start_backend", lambda folder, window: pytest.fail("Studio is running"))
    new = fake_studio({("POST", "/api/v1/agent/sessions"): SESSION,
                       ("POST", "/api/v1/agent/s1/edit"): (200, b'{"applied": true}', 0)})
    studio = mcp_bridge.Studio()
    studio._port, studio._key = _dead_port(), "old"  # the request never reached Studio
    bridge = mcp_bridge.Bridge("C:/thesis", studio)
    bridge._sid = "gone"
    assert bridge.call("propose_edit", {"path": "main.tex", "old": "a", "new": "b", "reason": "r"}) == (
        "Applied. It waits for the user's Keep or Undo.", False)
    assert [s for s in new.seen if s[1] != "/"] == [("POST", "/api/v1/agent/sessions"), ("POST", "/api/v1/agent/s1/edit")]


@pytest.mark.parametrize("routes", [
    {("POST", "/api/v1/agent/sessions"): (200, b"not json", 0)},
    {("POST", "/api/v1/agent/sessions"): (200, b'{"id": "s1"}', 0)},
    {("POST", "/api/v1/agent/sessions"): (200, b'["s1"]', 0)},
    {("POST", "/api/v1/agent/sessions"): SESSION, ("GET", "/api/v1/agent/s1/project"): (200, b'{"txt": 1}', 0)},
])
def test_an_unexpected_reply_is_a_plain_error(fake_studio, routes):
    fake_studio(routes)
    with pytest.raises(mcp_bridge.BridgeError) as e:
        mcp_bridge.Bridge("C:/thesis").call("project_info", {})
    assert str(e.value) == "MyLaTeX sent a reply the bridge couldn't read."


def test_create_file_reply_names_the_path(fake_studio):
    fake_studio({("POST", "/api/v1/agent/sessions"): SESSION,
                 ("POST", "/api/v1/agent/s1/create"): (200, b'{"applied": true, "change_id": "c1"}', 0)})
    assert mcp_bridge.Bridge("C:/thesis").call("create_file", {"path": "refs.bib", "text": "", "reason": "r"}) == (
        "Created refs.bib. It waits for the user's Keep or Undo.", False)


def test_use_project_moves_the_session_to_that_project(fake_studio):
    f = fake_studio({("POST", "/api/v1/agent/sessions"): [
                         (200, b'{"session_id": "s1", "project_name": "27. Eadon"}', 0),
                         (200, b'{"session_id": "s2", "project_name": "26. WSP"}', 0)],
                     ("DELETE", "/api/v1/agent/sessions/s1"): (204, b"", 0),
                     ("GET", "/api/v1/agent/s2/project"): (200, b'{"text": "ok"}', 0)})
    bridge = mcp_bridge.Bridge("C:/Jobs")
    assert bridge.call("use_project", {"folder": "Applications/27. Eadon"}) == ("Connected to 27. Eadon.", False)
    assert bridge.call("use_project", {"folder": "C:/Jobs/Applications/26. WSP"}) == ("Connected to 26. WSP.", False)
    assert bridge.call("project_info", {}) == ("ok", False)
    assert [s for s in f.seen if s[1] != "/"] == [
        ("POST", "/api/v1/agent/sessions"), ("POST", "/api/v1/agent/sessions"),
        ("DELETE", "/api/v1/agent/sessions/s1"), ("GET", "/api/v1/agent/s2/project")]
    # A relative folder is taken from the folder the agent started in.
    assert [(b["cwd"], b["folder"]) for _, b in f.bodies] == [
        ("C:/Jobs", os.path.join("C:/Jobs", "Applications/27. Eadon")), ("C:/Jobs", "C:/Jobs/Applications/26. WSP")]


def test_a_refused_use_project_keeps_the_current_session(fake_studio):
    refused = "That folder isn't a MyLaTeX project in this session's folder."
    fake_studio({("POST", "/api/v1/agent/sessions"): [SESSION, (404, json.dumps({"message": refused}).encode(), 0)],
                 ("GET", "/api/v1/agent/s1/project"): (200, b'{"text": "ok"}', 0)})
    bridge = mcp_bridge.Bridge("C:/thesis")
    assert bridge.call("project_info", {}) == ("ok", False)
    with pytest.raises(mcp_bridge.BridgeError) as e:
        bridge.call("use_project", {"folder": "D:/other"})
    assert str(e.value) == refused
    for args in ({}, {"folder": ""}, {"folder": 3}):
        with pytest.raises(mcp_bridge.BridgeError) as e:
            bridge.call("use_project", args)
        assert str(e.value) == "Give the project's folder."
    assert bridge.call("project_info", {}) == ("ok", False)  # still the first session
    assert (bridge._sid, bridge.folder) == ("s1", None)


def test_a_session_registered_again_keeps_the_chosen_project(fake_studio):
    f = fake_studio({("POST", "/api/v1/agent/sessions"): [SESSION, (200, b'{"session_id": "s2"}', 0)],
                     ("GET", "/api/v1/agent/s1/pending"): (404, b'{"message": "This agent session has ended"}', 0),
                     ("GET", "/api/v1/agent/s2/pending"): (200, b'{"text": "none"}', 0)})
    bridge = mcp_bridge.Bridge("C:/Jobs")
    assert bridge.call("use_project", {"folder": "Applications/27. Eadon"}) == ("Connected.", False)
    assert bridge.call("pending_changes", {}) == ("none", False)  # s1 ended (a long sleep, say): registered again
    assert [b["folder"] for _, b in f.bodies] == [os.path.join("C:/Jobs", "Applications/27. Eadon")] * 2


def test_studio_not_running_message(monkeypatch):
    monkeypatch.setattr(mcp_bridge, "read_instance", lambda path: None)
    monkeypatch.setattr(mcp_bridge, "start_backend", lambda folder, window: None)
    monkeypatch.setattr(mcp_bridge, "START_WAIT_S", 0.3)
    with pytest.raises(mcp_bridge.BridgeError) as e:
        mcp_bridge.Studio().find()
    assert str(e.value) == "MyLaTeX isn't running and couldn't be started. Run `mylatex` in your project folder."


def test_cli_mcp_runs_the_bridge(monkeypatch):
    ran = []
    monkeypatch.setattr(mcp_bridge, "main", lambda: ran.append(True) or 0)
    assert cli.main(["mcp"]) == 0
    assert ran == [True]


def test_cli_folder_named_mcp_still_opens(monkeypatch, tmp_path):
    (tmp_path / "mcp").mkdir()
    monkeypatch.chdir(tmp_path)
    started = []
    monkeypatch.setattr(cli, "read_instance", lambda path: None)
    monkeypatch.setattr(cli, "start_backend", lambda folder: started.append(folder))
    monkeypatch.setattr(mcp_bridge, "main", lambda: pytest.fail("the bridge ran"))
    assert cli.main(["./mcp"]) == 0
    assert started == [str((tmp_path / "mcp").resolve())]


# ---------------------------------------------------------------- end to end

def _end_to_end(thesis: Path, compile_too: bool) -> None:
    async def run():
        async with bridge(thesis) as s:
            listed = await s.list_tools()
            # What the agent is sent is what the budget test measures.
            assert [(t.name, t.description, t.input_schema) for t in listed.tools] == [
                (t.name, t.description, t.input_schema) for t in mcp_bridge.tool_list()]
            info = await s.call_tool("project_info", {})
            assert not info.is_error and "main.tex" in text_of(info)
            read = await s.call_tool("read_file", {"path": "main.tex"})
            assert not read.is_error and "Hello world." in text_of(read)
            edit = await s.call_tool("propose_edit", {"path": "main.tex", "old": "Hello world.",
                                                      "new": "Hello, Studio.", "reason": "greet"})
            assert not edit.is_error, text_of(edit)
            stale = await s.call_tool("propose_edit", {"path": "main.tex", "old": "Hello world.",
                                                       "new": "x", "reason": "again"})
            assert stale.is_error and text_of(stale) == "The text has changed. Read the file again."
            pending = await s.call_tool("pending_changes", {})
            assert "main.tex" in text_of(pending) and "greet" in text_of(pending)
            again = await s.call_tool("read_file", {"path": "main.tex", "start": 3, "end": 3})
            assert "Hello, Studio." in text_of(again)
            if compile_too:
                built = await s.call_tool("compile", {})
                assert text_of(built).startswith("Built"), text_of(built)
                problems = await s.call_tool("problems", {})
                assert not problems.is_error
                log = await s.call_tool("build_log", {})
                assert not log.is_error and "main.log" in text_of(log)
    anyio.run(run)
    info = read_instance(instance_file(default_data_dir()))
    assert info is not None  # the bridge started Studio in the temp app data


def test_bridge_end_to_end(thesis, backend_cleanup):
    _end_to_end(thesis, compile_too=False)


@pytest.mark.tex
def test_bridge_end_to_end_compile(thesis, backend_cleanup):
    _end_to_end(thesis, compile_too=True)


def test_bridge_unknown_folder_message(tmp_path, backend_cleanup):
    elsewhere = tmp_path / "notes"
    elsewhere.mkdir()

    async def run():
        async with bridge(elsewhere) as s:
            result = await s.call_tool("project_info", {})
            assert result.is_error
            assert text_of(result) == NOT_A_PROJECT
    anyio.run(run)


def test_bridge_above_projects_uses_the_chosen_one(tmp_path, backend_cleanup):
    root = tmp_path / "Jobs"
    for name in ("27. Eadon", "26. WSP"):
        folder = root / "Applications" / name
        folder.mkdir(parents=True)
        (folder / "cv.tex").write_text(
            f"\\documentclass{{article}}\n\\begin{{document}}\n{name} CV\n\\end{{document}}\n", encoding="utf-8")
        register_project(folder)

    async def run():
        async with bridge(root) as s:
            first = await s.call_tool("project_info", {})
            assert first.is_error and "- Applications\\27. Eadon\n" in text_of(first), text_of(first)
            chosen = await s.call_tool("use_project", {"folder": "Applications\\27. Eadon"})
            assert not chosen.is_error and text_of(chosen) == "Connected to 27. Eadon.", text_of(chosen)
            read = await s.call_tool("read_file", {"path": "cv.tex"})
            assert not read.is_error and "27. Eadon CV" in text_of(read), text_of(read)
    anyio.run(run)


def test_bridge_closes_session_on_exit(thesis, backend_cleanup):
    info = start_backend_from_test()
    client, base = signed_in_client(f"http://127.0.0.1:{info.port}/?token={info.token}")
    events = Events(base, client)
    try:
        async def run():
            async with bridge(thesis) as s:
                assert not (await s.call_tool("project_info", {})).is_error
                events.wait_for(lambda e: e["type"] == "agent.connected" and e["label"] == "Claude",
                                "the bridge connecting")
        anyio.run(run)
        # wait_for gives up after 10 s; with a ping every 10 s the session can't expire (30 s) that soon.
        events.wait_for(lambda e: e["type"] == "agent.disconnected", "the bridge closing its session")
    finally:
        events.close()
        client.close()
