"""An agent compiles the project: windows save first, always Restricted, a short reply (spec 6.2, 6.3, 6.4)."""
import pytest

from studio.api import routes_agent

# Fixtures and helpers shared with the window-edit tests.
from test_agent_window_edits import Windows, agent, announce, sid, windows  # noqa: F401
from test_routes_builds import FakeBuild, wait_build

RESTRICTED_NOTE = "Built as Restricted; this project's own build settings were not used."


@pytest.fixture
def pid(client, project):
    (project / "main.tex").write_text("\\documentclass{article}\\begin{document}Hello\\end{document}\n")
    return client.post("/api/v1/projects/open", json={"path": str(project)}).json()["id"]


@pytest.fixture
def fake(app, monkeypatch):
    monkeypatch.setattr("studio.build.manager.require_tex", lambda *a, **k: None)
    f = FakeBuild()
    app.state.builds.runner = f
    return f


def compile_(agent, sid):
    r = agent.post(f"/api/v1/agent/{sid}/compile")
    assert r.status_code == 200, r.text
    return r.json()["text"]


def test_agent_compile_is_restricted_even_when_trusted(agent, client, pid, sid, fake):
    assert client.patch(f"/api/v1/projects/{pid}", json={"trust": "trusted_shell"}).status_code == 200
    text = compile_(agent, sid)
    argv = fake.calls[-1].argv
    assert "-norc" in argv and any("--disable-write18" in a for a in argv)
    assert text.startswith("Built in ") and text.endswith(RESTRICTED_NOTE)
    # The user's own Compile keeps the project's trust.
    r = client.post(f"/api/v1/projects/{pid}/builds", json={})
    assert r.status_code == 202
    wait_build(client, r.json()["build_id"])
    argv = fake.calls[-1].argv
    assert "-norc" not in argv and any("--enable-write18" in a for a in argv)


def test_agent_build_in_a_trusted_project_says_why_latexmkrc_was_not_used(agent, client, pid, sid, fake, project):
    (project / "latexmkrc").write_text("$pdf_mode = 1;\n")
    assert client.patch(f"/api/v1/projects/{pid}", json={"trust": "trusted"}).status_code == 200
    compile_(agent, sid)
    text = agent.get(f"/api/v1/agent/{sid}/problems").json()["text"]
    assert "This build ran as Restricted because an AI agent started it, so latexmkrc wasn't used." in text
    assert "Trust it to use it" not in text


def test_agent_compile_in_a_restricted_project_adds_no_note(agent, pid, sid, fake):
    text = compile_(agent, sid)
    assert text.startswith("Built in ") and "Restricted" not in text
    assert text.split("\n")[0].endswith(" s · 0 errors · 0 warnings")


def test_agent_compile_saves_open_windows_first(client, agent, pid, sid, fake, windows, app):
    announce(client, "w1", pid, "main.tex", ["main.tex"])
    seen_calls = []
    windows.reply = lambda kind, payload: (seen_calls.append(len(fake.calls)) or {"saved": True})
    compile_(agent, sid)
    kinds = [k for k, _ in windows.requests]
    assert kinds == ["agent.save_request"]
    payload = windows.requests[0][1]
    assert payload["window_ids"] == ["w1"] and payload["project_id"] == pid and payload["label"]
    assert seen_calls == [0]  # no build had started when the window was asked
    assert len(fake.calls) == 1


def test_agent_compile_waits_for_user_decision(client, agent, pid, sid, fake, windows):
    announce(client, "w1", pid, "main.tex", ["main.tex"])
    windows.reply = lambda kind, payload: {"needs_decision": "main.tex"}
    assert compile_(agent, sid) == "Waiting for the user: main.tex needs a decision"
    assert fake.calls == []


def test_agent_compile_stops_when_a_window_cannot_save(client, agent, pid, sid, fake, windows):
    announce(client, "w1", pid, "main.tex", ["main.tex"])
    windows.reply = lambda kind, payload: {"save_failed": "The file is locked."}
    assert compile_(agent, sid) == "Not built: a window could not save (The file is locked.)"
    assert fake.calls == []


def test_agent_compile_proceeds_when_a_window_does_not_answer(client, agent, pid, sid, fake, windows, monkeypatch):
    monkeypatch.setattr(routes_agent, "SAVE_TIMEOUT_S", 0.2)
    announce(client, "w1", pid, "main.tex", ["main.tex"])
    text = compile_(agent, sid)  # windows.reply is None: nobody answers
    assert len(fake.calls) == 1
    assert "Some open windows didn't answer; their unsaved edits weren't included." in text


def test_agent_compile_reply_is_short(agent, pid, sid, fake):
    fake.write_pdf = False
    fake.log = "".join(f"main.tex:{i}: Undefined control sequence {'x' * 400}.\nl.{i} \\x\n" for i in range(1, 80))
    text = compile_(agent, sid)
    assert len(text) <= 1500
    assert text.startswith("Failed · ") and "main.tex:1 " in text.split("\n")[1]


def test_agent_compile_reports_a_clean_failure_count(agent, pid, sid, fake):
    fake.write_pdf = False
    fake.log = "main.tex:3: Undefined control sequence.\nl.3 \\x\n"
    lines = compile_(agent, sid).split("\n")
    assert lines[0] == "Failed · 1 error"
    assert lines[1].startswith("main.tex:3 ")
