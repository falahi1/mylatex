import gzip
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from studio.api.app import create_app
from studio.build.outputs import MARKER, output_dir_for
from studio.build.runner import RunOutcome
from studio.build.store import create_build, get_build, set_status, synctex_path_for
from studio.db import connect, migrate
from studio.errors import BuildFolderUnset
from studio.projects.profiles import create_profile, list_main_files, select_profile, update_profile

from conftest import insert_project

CLEAN_LOG = "This is pdfTeX\nOutput written on main.pdf (1 page).\n"
ERROR_LOG = "main.tex:3: Undefined control sequence.\nl.3 \\x\n"
TERMINAL = {"succeeded", "succeeded_with_warnings", "failed", "cancelled", "timed_out"}
SANDBOX = "sandbox; default-src 'none'"


class FakeBuild:
    """Replaces the runner: writes <job>.log and <job>.pdf into the output folder, returns exited 0."""

    def __init__(self):
        self.log = CLEAN_LOG
        self.write_pdf = True
        self.synctex: bytes | None = None  # written as <job>.synctex.gz when set
        self.exit_code = 0
        self.block = False
        self.calls = []

    def __call__(self, cmd, timeout_s, memory_mb, on_output, cancel):
        self.calls.append(cmd)
        while self.block:
            if cancel.is_set():
                return RunOutcome("cancelled", None)
            time.sleep(0.01)
        if cancel.is_set():
            return RunOutcome("cancelled", None)
        (cmd.out_dir / f"{cmd.job_name}.log").write_text(self.log)
        if self.write_pdf:
            (cmd.out_dir / f"{cmd.job_name}.pdf").write_bytes(b"%PDF-1.5 fake")
        if self.synctex is not None:
            (cmd.out_dir / f"{cmd.job_name}.synctex.gz").write_bytes(self.synctex)
        return RunOutcome("exited", self.exit_code)


@pytest.fixture
def pid(client, project):
    (project / "main.tex").write_text("\\documentclass{article}\\begin{document}Hello\\end{document}\n")
    return client.post("/api/v1/projects/open", json={"path": str(project)}).json()["id"]


@pytest.fixture
def fake_build(app, monkeypatch):
    monkeypatch.setattr("studio.build.manager.require_tex", lambda *a, **k: None)
    fake = FakeBuild()
    app.state.builds.runner = fake
    return fake


def _held(client, build_id):
    # The row turns terminal inside _run_one, but the worker clears _current only after it returns.
    m = client.app.state.builds
    with m._lock:
        return (m._current is not None and m._current[0] == build_id) or any(e[0] == build_id for e in m._queue)


def wait_build(client, build_id, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        b = client.get(f"/api/v1/builds/{build_id}").json()
        if b["status"] in TERMINAL and not _held(client, build_id):
            return b
        time.sleep(0.02)
    raise AssertionError(f"build never finished or was never let go by the manager: {b}")


def finished_build(client, pid):
    r = client.post(f"/api/v1/projects/{pid}/builds", json={})
    assert r.status_code == 202, r.text
    return wait_build(client, r.json()["build_id"])


def slug_of(client, pid):
    return client.get(f"/api/v1/projects/{pid}").json()["output_slug"]


def out_of(client, pid, root="main.tex"):
    """The build folder of the main file's last-used profile."""
    paths = client.app.state.paths
    c = connect(paths.db_file)
    try:
        profile_id = next(m.last_profile_id for m in list_main_files(c, pid) if m.rel_path == root)
    finally:
        c.close()
    return output_dir_for(paths.output_root, slug_of(client, pid), root, profile_id)


def test_request_returns_202_then_finishes(client, pid, fake_build):
    r = client.post(f"/api/v1/projects/{pid}/builds", json={})
    assert r.status_code == 202
    b = wait_build(client, r.json()["build_id"])
    assert b["status"] == "succeeded" and b["has_pdf"] is True and "pdf_preview_path" not in b


def test_build_body_is_optional_and_engine_and_root_are_used(client, pid, fake_build):
    r = client.post(f"/api/v1/projects/{pid}/builds", json={"root": "MAIN.TEX", "engine": "xelatex"})
    b = wait_build(client, r.json()["build_id"])
    assert (b["root"], b["engine"]) == ("main.tex", "xelatex")
    assert client.post(f"/api/v1/projects/{pid}/builds").status_code == 202


def test_unknown_engine_is_400_and_leaves_no_row(client, pid, fake_build):
    r = client.post(f"/api/v1/projects/{pid}/builds", json={"engine": "word"})
    assert r.status_code == 400 and r.json()["code"] == "invalid_engine"
    assert client.get(f"/api/v1/projects/{pid}/builds").json() == []


def test_builds_list_is_newest_first_and_limited(client, pid, fake_build):
    first = finished_build(client, pid)
    second = finished_build(client, pid)
    ids = [b["id"] for b in client.get(f"/api/v1/projects/{pid}/builds").json()]
    assert ids == [second["id"], first["id"]]
    assert [b["id"] for b in client.get(f"/api/v1/projects/{pid}/builds", params={"limit": 1}).json()] == [second["id"]]
    assert client.get(f"/api/v1/projects/{pid}/builds", params={"limit": 0}).status_code == 422
    assert all("pdf_preview_path" not in b and "has_pdf" in b for b in client.get(f"/api/v1/projects/{pid}/builds").json())


def test_project_routes_report_missing_projects(client, project, pid):
    import shutil
    shutil.rmtree(project)
    r = client.post(f"/api/v1/projects/{pid}/builds", json={})
    assert r.status_code == 404 and r.json()["code"] == "project_missing"
    assert client.get(f"/api/v1/projects/{pid}/builds").json()["code"] == "project_missing"
    assert client.post(f"/api/v1/projects/{pid}/clean").json()["code"] == "project_missing"
    assert client.post(f"/api/v1/projects/{pid}/reveal-output").json()["code"] == "project_missing"
    assert client.get("/api/v1/projects/nope/builds").json()["code"] == "not_found"


def test_pdf_supports_ranges_and_is_sandboxed(client, pid, fake_build):
    b = finished_build(client, pid)
    r = client.get(f"/api/v1/builds/{b['id']}/pdf", headers={"range": "bytes=0-3"})
    assert r.status_code == 206 and r.content == b"%PDF"
    assert r.headers["content-security-policy"] == SANDBOX
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert client.get(f"/api/v1/builds/{b['id']}/pdf").status_code == 200


def test_pdf_is_the_preview_not_the_output_folder(client, pid, fake_build, paths):
    b = finished_build(client, pid)
    (out_of(client, pid) / "main.pdf").write_bytes(b"overwritten by the next engine run")
    assert client.get(f"/api/v1/builds/{b['id']}/pdf").content == b"%PDF-1.5 fake"


def test_pdf_never_serves_a_file_outside_the_previews(client, pid, fake_build, paths, tmp_path):
    b = finished_build(client, pid)
    outside = tmp_path / "secret.pdf"
    outside.write_bytes(b"%PDF secret")
    c = connect(paths.db_file)
    c.execute("UPDATE builds SET pdf_preview_path = ? WHERE id = ?", (str(outside), b["id"]))
    c.close()
    r = client.get(f"/api/v1/builds/{b['id']}/pdf")
    assert r.status_code == 404 and r.json()["code"] == "no_pdf"


def test_failed_build_has_no_pdf(client, pid, fake_build):
    fake_build.log = ERROR_LOG
    b = finished_build(client, pid)
    assert b["has_pdf"] is False
    r = client.get(f"/api/v1/builds/{b['id']}/pdf")
    assert r.status_code == 404 and r.json()["code"] == "no_pdf"


def test_pdf_of_unknown_build_is_build_not_found(client):
    assert client.get("/api/v1/builds/nope/pdf").json()["code"] == "build_not_found"


def test_problems_and_log_routes(client, pid, fake_build):
    fake_build.log = ERROR_LOG
    b = finished_build(client, pid)
    p = client.get(f"/api/v1/builds/{b['id']}/problems").json()
    assert p[0]["category"] == "latex_error" and p[0]["line"] == 3
    assert {"severity", "category", "file", "line", "message", "raw_excerpt", "detail"} <= set(p[0])
    r = client.get(f"/api/v1/builds/{b['id']}/log")
    assert "Undefined control" in r.text and r.headers["content-security-policy"] == SANDBOX
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-type"].startswith("text/plain")


def test_problem_detail_is_returned_and_a_corrupt_row_reads_as_none(client, pid, fake_build, paths):
    b = finished_build(client, pid)
    c = connect(paths.db_file)
    c.execute("INSERT INTO problems (build_id, severity, category, message, detail_json) VALUES (?, 'warning', 'x', 'm', ?)",
              (b["id"], '{"file": "natbib.sty"}'))
    c.execute("INSERT INTO problems (build_id, severity, category, message, detail_json) VALUES (?, 'warning', 'y', 'm', ?)",
              (b["id"], "{not json"))
    c.close()
    p = client.get(f"/api/v1/builds/{b['id']}/problems").json()
    assert [x["detail"] for x in p if x["category"] in ("x", "y")] == [{"file": "natbib.sty"}, None]


def _seed(paths, build_id, category, message="m"):
    c = connect(paths.db_file)
    c.execute("INSERT INTO problems (build_id, severity, category, message) VALUES (?, 'error', ?, ?)",
              (build_id, category, message))
    c.close()


def test_problems_carry_an_explanation_and_actions(client, pid, fake_build, paths):
    b = finished_build(client, pid)
    _seed(paths, b["id"], "latex_error", "Illegal unit of measure (pt inserted).")
    _seed(paths, b["id"], "latex_error", "Package foo Error: Broke")
    _seed(paths, b["id"], "engine_unsupported", "Fatal Package fontspec Error: The fontspec package requires either XeTeX or")
    _seed(paths, b["id"], "shell_escape_blocked", "A shell command was blocked: ls")
    by_msg = {x["message"]: x for x in client.get(f"/api/v1/builds/{b['id']}/problems").json()}
    assert by_msg["Illegal unit of measure (pt inserted)."]["explanation"]["id"] == "bad_unit"
    assert by_msg["Illegal unit of measure (pt inserted)."]["actions"] == []
    assert by_msg["Package foo Error: Broke"]["explanation"] is None
    engine = by_msg["Fatal Package fontspec Error: The fontspec package requires either XeTeX or"]
    assert engine["explanation"]["id"] == "needs_xetex_or_luatex"
    assert [a["engine"] for a in engine["actions"]] == ["xelatex", "lualatex"]  # the build ran with pdflatex
    shell = by_msg["A shell command was blocked: ls"]
    assert shell["actions"] == [{"kind": "allow_shell"}]  # a new project is "trusted", not "trusted_shell"


def test_problem_actions_follow_the_builds_engine_and_the_projects_trust(client, pid, fake_build, paths):
    b = finished_build(client, pid)
    _seed(paths, b["id"], "engine_unsupported", "e")
    _seed(paths, b["id"], "shell_escape_blocked", "s")
    c = connect(paths.db_file)
    c.execute("UPDATE projects SET trust = 'trusted_shell' WHERE id = ?", (pid,))
    c.execute("UPDATE builds SET profile_snapshot = NULL, engine = 'xelatex' WHERE id = ?", (b["id"],))  # before 2c
    c.close()
    p = {x["category"]: x for x in client.get(f"/api/v1/builds/{b['id']}/problems").json()}
    assert p["engine_unsupported"]["actions"] == [] and p["shell_escape_blocked"]["actions"] == []
    c = connect(paths.db_file)
    c.execute("UPDATE builds SET engine = 'pdflatex' WHERE id = ?", (b["id"],))
    c.close()
    p = {x["category"]: x for x in client.get(f"/api/v1/builds/{b['id']}/problems").json()}
    assert len(p["engine_unsupported"]["actions"]) == 2


def test_problems_and_log_of_unknown_build(client):
    assert client.get("/api/v1/builds/nope/problems").json()["code"] == "build_not_found"
    assert client.get("/api/v1/builds/nope/log").json()["code"] == "build_not_found"


def test_log_over_20_mib_returns_its_first_20_mib(client, pid, fake_build, paths):
    b = finished_build(client, pid)
    log = out_of(client, pid) / "main.log"
    log.write_bytes(b"a" * (20 * 1024 * 1024) + b"TAIL")
    r = client.get(f"/api/v1/builds/{b['id']}/log")
    assert len(r.content) == 20 * 1024 * 1024 and b"TAIL" not in r.content


def test_log_missing_is_not_found(client, pid, fake_build, paths):
    b = finished_build(client, pid)
    (out_of(client, pid) / "main.log").unlink()
    assert client.get(f"/api/v1/builds/{b['id']}/log").status_code == 404


def test_log_cannot_leave_the_output_folder(client, paths):
    c = connect(paths.db_file)
    insert_project(c, "p")
    create_build(c, "evil", "p", "../outside/main.tex", "pdflatex")
    c.close()
    r = client.get("/api/v1/builds/evil/log")
    assert r.status_code == 409 and r.json()["code"] == "output_not_owned"


def _junction(link, target):
    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
    if made.returncode != 0:
        pytest.skip("cannot create a junction here")


def test_log_check_refuses_a_path_that_resolves_outside_the_output_folder(tmp_path):
    from studio.api.routes_builds import _log_is_inside
    out, elsewhere = tmp_path / "out", tmp_path / "elsewhere"
    out.mkdir()
    elsewhere.mkdir()
    (elsewhere / "main.log").write_text("secret")
    (out / "main.log").write_text("mine")
    assert _log_is_inside(out / "main.log", out) is True
    _junction(out / "lnk", elsewhere)
    assert (out / "lnk" / "main.log").is_file()  # a plain is_file() check would let this through
    assert _log_is_inside(out / "lnk" / "main.log", out) is False


def test_log_check_refuses_a_file_symlink_to_a_file_outside(tmp_path):
    from studio.api.routes_builds import _log_is_inside
    out = tmp_path / "out"
    out.mkdir()
    (tmp_path / "secret.log").write_text("secret")
    try:
        os.symlink(tmp_path / "secret.log", out / "main.log")
    except OSError:
        pytest.skip("cannot create a symlink without privilege")
    assert _log_is_inside(out / "main.log", out) is False


def test_log_route_refuses_a_root_folder_that_is_a_junction_out(client, pid, fake_build, paths, tmp_path):
    finished_build(client, pid)
    slug = slug_of(client, pid)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "main.log").write_text("secret")
    _junction(paths.output_root / slug / "lnk", elsewhere)
    c = connect(paths.db_file)
    create_build(c, "viajunction", pid, "lnk/main.tex", "pdflatex")
    c.close()
    r = client.get("/api/v1/builds/viajunction/log")
    assert r.status_code == 409 and r.json()["code"] == "output_not_owned" and "secret" not in r.text


def _hostile_slug(client, pid, paths, value):
    c = connect(paths.db_file)
    c.execute("UPDATE projects SET output_slug = ? WHERE id = ?", (value, pid))
    c.close()


def test_reveal_and_clean_refuse_a_slug_that_leaves_the_output_root(client, pid, paths, monkeypatch):
    opened = []
    monkeypatch.setattr("studio.api.routes_builds._open_folder", opened.append)
    evil = paths.output_root.parent / "evil"
    evil.mkdir()
    (evil / MARKER).write_text("pdflatex")
    (evil / "keep.txt").write_text("keep")
    _hostile_slug(client, pid, paths, "../evil")
    for path in ("reveal-output", "clean"):
        r = client.post(f"/api/v1/projects/{pid}/{path}")
        assert r.status_code == 409 and r.json()["code"] == "output_not_owned", path
    assert opened == [] and (evil / "keep.txt").exists()


def test_reveal_and_clean_refuse_a_slug_that_is_a_junction_out(client, pid, paths, monkeypatch, tmp_path):
    opened = []
    monkeypatch.setattr("studio.api.routes_builds._open_folder", opened.append)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / MARKER).write_text("pdflatex")
    (elsewhere / "keep.txt").write_text("keep")
    _junction(paths.output_root / slug_of(client, pid), elsewhere)
    for path in ("reveal-output", "clean"):
        r = client.post(f"/api/v1/projects/{pid}/{path}")
        assert r.status_code == 409 and r.json()["code"] == "output_not_owned", path
    assert opened == [] and (elsewhere / "keep.txt").exists()


def test_unknown_build_404(client):
    assert client.get("/api/v1/builds/nope").json()["code"] == "build_not_found"


def test_no_root_code(client, tmp_path):
    blank = client.post("/api/v1/projects", json={"parent_path": str(tmp_path), "name": "B", "skeleton": "blank"}).json()
    assert client.post(f"/api/v1/projects/{blank['id']}/builds", json={}).json()["code"] == "no_root_file"


def test_tex_missing_gets_503_and_status_still_works(client, pid, monkeypatch):
    monkeypatch.setattr("studio.tex.env.shutil.which", lambda name, path=None: None)
    r = client.post(f"/api/v1/projects/{pid}/builds", json={})
    assert r.status_code == 503 and r.json()["code"] == "tex_not_found"
    assert r.json()["detail"]["missing"]
    assert client.get(f"/api/v1/projects/{pid}/builds").json() == []  # a refused request leaves no row
    s = client.get("/api/v1/tex/status").json()
    assert s["ready"] is False and s["tools"]["latexmk"] == {"path": None, "version": None}


def test_cancel_route(client, pid, fake_build):
    fake_build.block = True
    b = client.post(f"/api/v1/projects/{pid}/builds", json={}).json()["build_id"]
    assert client.post(f"/api/v1/builds/{b}/cancel").status_code == 202
    fake_build.block = False
    assert wait_build(client, b)["status"] == "cancelled"
    assert client.post("/api/v1/builds/nope/cancel").json()["code"] == "build_not_found"


def test_clean_route_only_touches_owned_output(client, pid, paths, fake_build):
    finished_build(client, pid)
    out = out_of(client, pid)
    assert client.post(f"/api/v1/projects/{pid}/clean").status_code == 204
    assert [f.name for f in out.iterdir()] == [MARKER]


def test_clean_with_nothing_built_is_a_noop_and_an_unowned_folder_is_refused(client, pid, paths):
    assert client.post(f"/api/v1/projects/{pid}/clean").status_code == 204
    slug = slug_of(client, pid)
    foreign = paths.output_root / slug
    foreign.mkdir(parents=True)
    (foreign / "mine.txt").write_text("keep")
    r = client.post(f"/api/v1/projects/{pid}/clean")
    assert r.status_code == 409 and r.json()["code"] == "output_not_owned"
    assert (foreign / "mine.txt").exists()


def test_reveal_output_opens_the_output_folder(client, pid, paths, fake_build, monkeypatch):
    opened = []
    monkeypatch.setattr("studio.api.routes_builds._open_folder", opened.append)
    assert client.post(f"/api/v1/projects/{pid}/reveal-output").status_code == 404  # nothing built yet
    finished_build(client, pid)
    assert client.post(f"/api/v1/projects/{pid}/reveal-output").status_code == 204
    assert opened == [paths.output_root / slug_of(client, pid)]


def test_install_refuses_generic_names_through_the_route(client):
    for name in ("references.bib", "../natbib.sty", "natbib", "a b.sty"):
        r = client.post("/api/v1/tex/packages/install", json={"file": name})
        assert r.status_code == 400 and r.json()["code"] == "package_file_not_allowed", name


def test_install_route_success_is_stubbed(client, pid, fake_build, paths, monkeypatch):
    monkeypatch.setattr("studio.api.routes_builds.install_for_file", lambda f, bin_dir=None: "C:/x/natbib.sty")
    seed_problem(paths, finished_build(client, pid)["id"], "missing_package", "natbib.sty")
    assert client.post("/api/v1/tex/packages/install", json={"file": "natbib.sty"}).json() == {"path": "C:/x/natbib.sty"}


def test_refresh_database_route_is_stubbed(client, monkeypatch):
    calls = []
    monkeypatch.setattr("studio.api.routes_builds.refresh_package_database", lambda bin_dir=None: calls.append(bin_dir))
    assert client.post("/api/v1/tex/packages/refresh-database").status_code == 204
    assert calls == [None]


def test_tex_status_shape(client, monkeypatch):
    from studio.tex.env import TexStatus, ToolInfo
    monkeypatch.setattr("studio.api.routes_builds.tex_status",
                        lambda bin_dir=None: TexStatus({"latexmk": ToolInfo("C:/l.exe", "v1")}, True, True, "never"))
    body = client.get("/api/v1/tex/status").json()
    checked_at = body.pop("checked_at")
    assert body == {
        "tools": {"latexmk": {"path": "C:/l.exe", "version": "v1"}}, "package_db_ok": True, "ready": True,
        "auto_install": "never"}
    assert isinstance(checked_at, str)


def test_tex_status_says_when_the_last_check_finished(client, monkeypatch):
    from datetime import datetime, timezone
    from studio.tex.env import TexStatus, ToolInfo
    monkeypatch.setattr("studio.api.routes_builds.tex_status",
                        lambda bin_dir=None: TexStatus({"perl": ToolInfo("C:/p.exe", "v")}, True, True, "never"))
    before = datetime.now(timezone.utc)
    first = datetime.fromisoformat(client.get("/api/v1/tex/status").json()["checked_at"])
    assert before <= first <= datetime.now(timezone.utc)
    assert client.get("/api/v1/tex/status").json()["checked_at"] == first.isoformat()  # cached: same check
    again = datetime.fromisoformat(client.get("/api/v1/tex/status?refresh=true").json()["checked_at"])
    assert again >= first


def test_status_cached_and_refreshed(client, monkeypatch):
    from studio.api import routes_builds
    from studio.tex.env import TexStatus, ToolInfo
    fake = TexStatus({"perl": ToolInfo("C:/p.exe", "v")}, True, True, "never")
    calls = []
    monkeypatch.setattr(routes_builds, "tex_status", lambda b=None: calls.append(1) or fake)
    client.get("/api/v1/tex/status")
    client.get("/api/v1/tex/status")
    assert len(calls) == 1
    client.get("/api/v1/tex/status?refresh=true")
    assert len(calls) == 2


def test_startup_check_publishes_event(paths, monkeypatch):
    import threading
    from fastapi.testclient import TestClient
    from studio.api import routes_builds
    from studio.api.app import create_app
    from studio.tex.env import TexStatus, ToolInfo
    fake = TexStatus({"perl": ToolInfo("C:/p.exe", "v")}, True, True, "never")
    gate = threading.Event()  # holds the check back until the socket is subscribed

    def slow(bin_dir=None):
        assert gate.wait(10)
        return fake

    monkeypatch.setattr(routes_builds, "tex_status", slow)
    app = create_app(paths, "T0KEN", 8765, check_tex_on_start=True)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        c.get("/?token=T0KEN")
        with c.websocket_connect("ws://127.0.0.1:8765/ws", headers={"origin": "http://127.0.0.1:8765"}) as ws:
            gate.set()
            assert read_until(ws, "tex.status")[-1] == "tex.status"
        assert app.state.tex_status == fake


def read_until(ws, stop_type, timeout=10):
    """Event types up to stop_type. receive_json cannot time out, so a daemon thread reads and the test
    fails, instead of hanging, if the event never comes."""
    types, failure = [], []

    def pump():
        try:
            while stop_type not in types:
                types.append(ws.receive_json()["type"])
        except BaseException as e:  # noqa: BLE001 - reported below
            failure.append(e)

    t = threading.Thread(target=pump, daemon=True)
    t.start()
    t.join(timeout)
    assert not t.is_alive() and not failure, f"no {stop_type} within {timeout} s; saw {types} {failure}"
    return types


def test_build_events_reach_the_socket(client, pid, fake_build):
    with client.websocket_connect("ws://127.0.0.1:8765/ws", headers={"origin": "http://127.0.0.1:8765"}) as ws:
        r = client.post(f"/api/v1/projects/{pid}/builds", json={})
        assert r.status_code == 202, r.text
        types = read_until(ws, "build.finished")
    assert types[0] == "build.queued" and "build.started" in types


def test_forget_cancels_builds_and_removes_previews(client, pid, paths, fake_build):
    b = finished_build(client, pid)
    assert (paths.previews / pid).exists()
    assert client.delete(f"/api/v1/projects/{pid}?mode=forget").status_code == 204
    assert not (paths.previews / pid).exists()
    assert client.get(f"/api/v1/builds/{b['id']}").status_code == 404


def test_forget_clears_the_build_files(client, pid, paths, fake_build):
    finished_build(client, pid)
    out = paths.output_root / slug_of(client, pid)
    assert (out_of(client, pid) / "main.pdf").is_file()
    assert client.delete(f"/api/v1/projects/{pid}?mode=forget").status_code == 204
    assert not out.exists()  # spec 5.2: removing a project removes its build files at once


def _slow_runner(gate, entered):
    """A runner that ignores cancel and ends when the gate opens, writing a PDF as it ends."""
    def run(cmd, timeout_s, memory_mb, on_output, cancel):
        entered.set()
        assert gate.wait(10)
        (cmd.out_dir / f"{cmd.job_name}.log").write_text(CLEAN_LOG)
        (cmd.out_dir / f"{cmd.job_name}.pdf").write_bytes(b"%PDF-1.5 late")
        return RunOutcome("exited", 0)
    return run


class RecordingHub:
    def __init__(self):
        self.events = []

    def publish(self, type, payload):
        self.events.append((type, payload))


def test_forget_waits_for_a_running_build_to_end(client, pid, paths, app, monkeypatch):
    monkeypatch.setattr("studio.build.manager.require_tex", lambda *a, **k: None)
    gate, entered = threading.Event(), threading.Event()
    mgr = app.state.builds
    mgr.runner, mgr.hub = _slow_runner(gate, entered), RecordingHub()
    client.post(f"/api/v1/projects/{pid}/builds", json={})
    assert entered.wait(10)
    threading.Timer(0.3, gate.set).start()
    t0 = time.monotonic()
    assert client.delete(f"/api/v1/projects/{pid}?mode=forget").status_code == 204
    waited = time.monotonic() - t0
    assert 0.25 <= waited < 5  # it waited for the build's end, and not for the whole bound
    assert not (paths.previews / pid).exists()
    c = connect(paths.db_file)
    try:
        assert c.execute("SELECT COUNT(*) FROM builds").fetchone()[0] == 0
    finally:
        c.close()
    assert [t for t, _ in mgr.hub.events if t == "build.finished"] == []


def test_a_build_ending_just_after_forget_brings_nothing_back(client, pid, paths, app, monkeypatch):
    monkeypatch.setattr("studio.build.manager.require_tex", lambda *a, **k: None)
    monkeypatch.setattr("studio.build.manager.FORGET_WAIT_S", 0.1)  # forget gives up waiting
    gate, entered = threading.Event(), threading.Event()
    mgr = app.state.builds
    mgr.runner, mgr.hub = _slow_runner(gate, entered), RecordingHub()
    client.post(f"/api/v1/projects/{pid}/builds", json={})
    assert entered.wait(10)
    assert client.delete(f"/api/v1/projects/{pid}?mode=forget").status_code == 204
    gate.set()  # the runner ends after the forget
    mgr.stop()  # joins the worker: the late build has been fully handled
    assert not (paths.previews / pid).exists()
    c = connect(paths.db_file)
    try:
        assert c.execute("SELECT COUNT(*) FROM builds").fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM problems").fetchone()[0] == 0
    finally:
        c.close()
    assert [t for t, _ in mgr.hub.events if t == "build.finished"] == []


def test_refused_forget_leaves_the_project_buildable(client, pid, project, fake_build):
    client.put(f"/api/v1/projects/{pid}/draft", json={"path": "main.tex", "content": "x", "base_hash": None,
                                                      "encoding": "utf-8", "eol": "lf"})
    assert client.delete(f"/api/v1/projects/{pid}?mode=forget").json()["code"] == "has_drafts"
    assert finished_build(client, pid)["status"] == "succeeded"
    # and the results of that build were not dropped as a forgotten project's
    assert client.get(f"/api/v1/projects/{pid}/builds").json()[0]["has_pdf"] is True


def test_restart_marks_running_builds_interrupted(paths):
    c = connect(paths.db_file)
    migrate(c)
    insert_project(c, "p")
    create_build(c, "b", "p", "main.tex", "pdflatex")
    set_status(c, "b", "running")
    c.close()
    with TestClient(create_app(paths, "T", 8765, check_tex_on_start=False), base_url="http://127.0.0.1:8765") as t:
        t.get("/?token=T")
        r = t.get("/api/v1/builds/b").json()
    assert (r["status"], r["failure_code"]) == ("failed", "interrupted")


def test_create_app_starts_no_thread_but_the_lifespan_does(paths):
    before = set(threading.enumerate())
    app = create_app(paths, "T", 8765, check_tex_on_start=False)
    assert set(threading.enumerate()) == before
    with TestClient(app, base_url="http://127.0.0.1:8765"):
        workers = [t for t in set(threading.enumerate()) - before if t.name == "build-worker"]
        assert len(workers) == 1
    assert not workers[0].is_alive()
    assert app.state.builds.hub is app.state.hub

DOC = "\\documentclass{article}\\begin{document}Hello\\end{document}\n"


def build_root(client, pid, root):
    r = client.post(f"/api/v1/projects/{pid}/builds", json={"root": root})
    assert r.status_code == 202, r.text
    return wait_build(client, r.json()["build_id"])


def names(folder):
    return sorted(f.name for f in folder.iterdir())


# ---- clean (items 3, 4, 5) -----------------------------------------------------------------------

def test_clean_a_root_in_a_subfolder(client, pid, project, paths, fake_build):
    (project / "sub").mkdir()
    (project / "sub" / "paper.tex").write_text(DOC)
    build_root(client, pid, "sub/paper.tex")
    sub = out_of(client, pid, "sub/paper.tex")
    assert "paper.pdf" in names(sub)
    assert client.post(f"/api/v1/projects/{pid}/clean").status_code == 204
    assert names(sub) == [MARKER]


def test_clean_a_project_that_built_a_top_level_and_a_subfolder_root(client, pid, project, paths, fake_build):
    (project / "sub").mkdir()
    (project / "sub" / "paper.tex").write_text(DOC)
    slug_dir = paths.output_root / slug_of(client, pid)
    # The subfolder root first: before the B2 fix this order left main.tex refused as output_not_owned.
    assert build_root(client, pid, "sub/paper.tex")["status"] == "succeeded"
    assert build_root(client, pid, "main.tex")["status"] == "succeeded"
    main_out, sub_out = out_of(client, pid), out_of(client, pid, "sub/paper.tex")
    assert "main.pdf" in names(main_out) and "paper.pdf" in names(sub_out)
    assert client.post(f"/api/v1/projects/{pid}/clean").status_code == 204
    left = sorted(p.relative_to(slug_dir).as_posix() for p in slug_dir.rglob("*") if p.is_file())
    assert left == sorted(f"{d.relative_to(slug_dir).as_posix()}/{MARKER}" for d in (main_out, sub_out))  # both gone
    assert build_root(client, pid, "sub/paper.tex")["status"] == "succeeded"  # and nothing is stuck
    assert build_root(client, pid, "main.tex")["status"] == "succeeded"


def test_clean_clears_only_marked_subfolders(client, pid, paths, fake_build):
    finished_build(client, pid)
    slug_dir = paths.output_root / slug_of(client, pid)
    assert not (slug_dir / MARKER).exists()  # the top folder is not marked, so only marked subfolders are cleaned
    (slug_dir / "sub").mkdir()
    (slug_dir / "sub" / MARKER).write_text("pdflatex")
    (slug_dir / "sub" / "junk.aux").write_text("x")
    (slug_dir / "other").mkdir()
    (slug_dir / "other" / "mine.txt").write_text("keep")
    assert client.post(f"/api/v1/projects/{pid}/clean").status_code == 204
    assert names(slug_dir / "sub") == [MARKER] and (slug_dir / "other" / "mine.txt").exists()


def test_clean_during_a_running_build_is_refused_and_touches_nothing(client, pid, paths, fake_build):
    finished_build(client, pid)
    fake_build.block = True
    running = client.post(f"/api/v1/projects/{pid}/builds", json={}).json()["build_id"]
    try:
        r = client.post(f"/api/v1/projects/{pid}/clean")
        assert r.status_code == 409 and r.json()["code"] == "conflict"
        assert r.json()["detail"] == {"build_id": running}
        assert "main.log" in names(out_of(client, pid))
    finally:
        fake_build.block = False
        wait_build(client, running)
    assert client.post(f"/api/v1/projects/{pid}/clean").status_code == 204


def test_clean_with_a_queued_build_is_refused(client, pid, paths, fake_build, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "main.tex").write_text(DOC)
    oid = client.post("/api/v1/projects/open", json={"path": str(other)}).json()["id"]
    finished_build(client, pid)
    fake_build.block = True
    first = client.post(f"/api/v1/projects/{oid}/builds", json={}).json()["build_id"]  # holds the worker
    time.sleep(0.3)
    queued = client.post(f"/api/v1/projects/{pid}/builds", json={}).json()["build_id"]
    try:
        r = client.post(f"/api/v1/projects/{pid}/clean")
        assert r.status_code == 409 and r.json()["detail"] == {"build_id": queued}
    finally:
        fake_build.block = False
        wait_build(client, first)
        wait_build(client, queued)


def test_clean_with_a_locked_file_deletes_the_rest_and_returns_423(client, pid, paths, fake_build, share_lock):
    lock, release = share_lock
    finished_build(client, pid)
    out = out_of(client, pid)
    lock(out / "main.pdf")
    r = client.post(f"/api/v1/projects/{pid}/clean")
    assert r.status_code == 423 and r.json()["code"] == "file_locked"
    assert r.json()["detail"] == {"locked": ["main.pdf"]}
    assert names(out) == [MARKER, "main.pdf"]  # main.log is gone, the marker stays
    release()
    assert client.post(f"/api/v1/projects/{pid}/clean").status_code == 204
    assert names(out) == [MARKER]


def test_clean_maps_other_os_errors_to_file_operation_failed(client, pid, paths, fake_build, monkeypatch):
    finished_build(client, pid)
    real_unlink = os.unlink

    def broken(p, *a, **k):
        if str(p).endswith("main.log"):
            raise OSError(5555, "disk on fire")
        return real_unlink(p, *a, **k)

    monkeypatch.setattr("studio.build.outputs.os.unlink", broken)
    r = client.post(f"/api/v1/projects/{pid}/clean")
    assert r.status_code == 500 and r.json()["code"] == "file_operation_failed"


# ---- forget (items 2, 7) -------------------------------------------------------------------------

def test_refused_forget_with_a_running_build_leaves_the_build_alone(client, pid, fake_build):
    client.put(f"/api/v1/projects/{pid}/draft", json={"path": "main.tex", "content": "x", "base_hash": None,
                                                      "encoding": "utf-8", "eol": "lf"})
    fake_build.block = True
    b = client.post(f"/api/v1/projects/{pid}/builds", json={}).json()["build_id"]
    time.sleep(0.3)
    r = client.delete(f"/api/v1/projects/{pid}?mode=forget")
    assert r.status_code == 409 and r.json()["code"] == "has_drafts"
    assert client.get(f"/api/v1/builds/{b}").json()["status"] in ("queued", "preparing", "running")
    fake_build.block = False
    assert wait_build(client, b)["status"] == "succeeded"  # not cancelled, not stuck


def test_a_second_forget_does_not_let_a_late_build_bring_the_previews_back(client, pid, paths, app, monkeypatch):
    monkeypatch.setattr("studio.build.manager.require_tex", lambda *a, **k: None)
    monkeypatch.setattr("studio.build.manager.FORGET_WAIT_S", 0.1)
    gate, entered = threading.Event(), threading.Event()
    mgr = app.state.builds
    mgr.runner, mgr.hub = _slow_runner(gate, entered), RecordingHub()
    client.post(f"/api/v1/projects/{pid}/builds", json={})
    assert entered.wait(10)
    assert client.delete(f"/api/v1/projects/{pid}?mode=forget").status_code == 204
    assert client.delete(f"/api/v1/projects/{pid}?mode=forget").status_code == 404  # already forgotten
    gate.set()
    mgr.stop()
    assert not (paths.previews / pid).exists()


def test_a_forgotten_projects_running_build_is_recorded_cancelled(app, paths, project, monkeypatch):
    from studio.build.store import get_build
    from studio.projects.registry import open_project
    monkeypatch.setattr("studio.build.manager.require_tex", lambda *a, **k: None)
    (project / "main.tex").write_text(DOC)
    c = connect(paths.db_file)
    p = open_project(c, paths, project)
    gate, entered = threading.Event(), threading.Event()
    mgr = app.state.builds
    mgr.runner = _slow_runner(gate, entered)
    mgr.start()
    b = mgr.request_build(p.id, None, None)
    assert entered.wait(10)
    mgr.forget_project(p.id, 0.1)  # the row stays here: only the manager's part is under test
    gate.set()
    mgr.stop()
    assert get_build(c, b).status == "cancelled"
    c.close()


def test_a_forgotten_project_cannot_be_built(app, paths, project, monkeypatch):
    import sqlite3
    from studio.errors import NotFound
    from studio.projects.registry import open_project
    monkeypatch.setattr("studio.build.manager.require_tex", lambda *a, **k: None)
    (project / "main.tex").write_text(DOC)
    c = connect(paths.db_file)
    p = open_project(c, paths, project)
    c.close()
    mgr = app.state.builds
    mgr.forget_project(p.id)
    with pytest.raises(NotFound):
        mgr.request_build(p.id, None, None)
    mgr.unforget_project(p.id)

    def row_vanished(*a, **k):
        raise sqlite3.IntegrityError("FOREIGN KEY constraint failed")

    monkeypatch.setattr("studio.build.manager.create_build", row_vanished)
    with pytest.raises(NotFound):  # the project row went between the lookup and the insert
        mgr.request_build(p.id, None, None)


def test_forget_cancels_the_running_build_and_removes_the_queued_one(client, pid, paths, fake_build, app, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "main.tex").write_text(DOC)
    oid = client.post("/api/v1/projects/open", json={"path": str(other)}).json()["id"]
    fake_build.block = True
    client.post(f"/api/v1/projects/{pid}/builds", json={})
    time.sleep(0.3)  # the first build holds the worker
    client.post(f"/api/v1/projects/{oid}/builds", json={})  # queued behind it
    t0 = time.monotonic()
    assert client.delete(f"/api/v1/projects/{oid}?mode=forget").status_code == 204
    assert client.delete(f"/api/v1/projects/{pid}?mode=forget").status_code == 204
    assert time.monotonic() - t0 < 5  # the runner honoured the cancel; nothing waited for the bound
    fake_build.block = False
    app.state.builds.stop()
    assert len(fake_build.calls) == 1  # the queued build never ran


# ---- install (item 8) ----------------------------------------------------------------------------

def seed_problem(paths, build_id, category, file):
    import json
    c = connect(paths.db_file)
    c.execute("INSERT INTO problems (build_id, severity, category, message, detail_json) VALUES (?, 'error', ?, 'm', ?)",
              (build_id, category, json.dumps({"file": file})))
    c.close()


def test_install_needs_a_missing_package_problem_that_names_the_file(client, pid, fake_build, paths, monkeypatch):
    started = []
    monkeypatch.setattr("studio.api.routes_builds.install_for_file", lambda f, bin_dir=None: started.append(f) or "C:/x.sty")
    b = finished_build(client, pid)
    for category, file in (("missing_file", "natbib.sty"), ("missing_package", "other.sty")):
        seed_problem(paths, b["id"], category, file)
    r = client.post("/api/v1/tex/packages/install", json={"file": "natbib.sty"})
    assert r.status_code == 400 and r.json()["code"] == "package_file_not_allowed"
    assert started == []  # nothing was started on a refusal
    seed_problem(paths, b["id"], "missing_package", "natbib.sty")
    assert client.post("/api/v1/tex/packages/install", json={"file": "natbib.sty"}).json() == {"path": "C:/x.sty"}
    assert started == ["natbib.sty"]


def test_a_corrupt_problem_row_does_not_break_the_install_check(client, pid, fake_build, paths, monkeypatch):
    monkeypatch.setattr("studio.api.routes_builds.install_for_file", lambda f, bin_dir=None: "C:/x.sty")
    b = finished_build(client, pid)
    c = connect(paths.db_file)
    c.execute("INSERT INTO problems (build_id, severity, category, message, detail_json) "
              "VALUES (?, 'error', 'missing_package', 'm', '{not json')", (b["id"],))
    c.close()
    r = client.post("/api/v1/tex/packages/install", json={"file": "natbib.sty"})
    assert r.status_code == 400 and r.json()["code"] == "package_file_not_allowed"
    seed_problem(paths, b["id"], "missing_package", "natbib.sty")
    assert client.post("/api/v1/tex/packages/install", json={"file": "natbib.sty"}).status_code == 200


def test_install_name_longer_than_255_is_refused_through_the_route(client, pid, fake_build, paths):
    b = finished_build(client, pid)
    name = ("a" * 252) + ".sty"
    seed_problem(paths, b["id"], "missing_package", name)
    r = client.post("/api/v1/tex/packages/install", json={"file": name})
    assert r.status_code == 400 and r.json()["code"] == "package_file_not_allowed"


# ---- SyncTeX jumps (Phase 2a) -----------------------------------------------------------------

SYNCTEX_FIXTURE = Path(__file__).parent / "fixtures" / "synctex" / "two-file"
FIXTURE_ROOT = "C:\\fixture\\two-file"
TWO_TEX_INPUT = "C:\\fixture\\two-file\\ch\\two.tex"


def fixture_synctex(project, two_tex=None):
    """The Task 2 fixture's SyncTeX data with its Input paths moved into `project` (and ch/two.tex to `two_tex`)."""
    text = gzip.decompress((SYNCTEX_FIXTURE / "main.synctex.gz").read_bytes()).decode()
    if two_tex is not None:
        text = text.replace(TWO_TEX_INPUT, str(two_tex))
    return gzip.compress(text.replace(FIXTURE_ROOT, str(project)).encode())


def stored_synctex(paths, build_id):
    c = connect(paths.db_file)
    try:
        return synctex_path_for(Path(get_build(c, build_id).pdf_preview_path))
    finally:
        c.close()


@pytest.fixture
def jump(client, project, fake_build, paths):
    """A finished build of the fixture project, its stored SyncTeX data the fixture's: (project id, build id)."""
    shutil.copyfile(SYNCTEX_FIXTURE / "main.tex", project / "main.tex")
    (project / "ch").mkdir()
    shutil.copyfile(SYNCTEX_FIXTURE / "ch" / "two.tex", project / "ch" / "two.tex")
    pid = client.post("/api/v1/projects/open", json={"path": str(project)}).json()["id"]
    bid = finished_build(client, pid)["id"]
    stored_synctex(paths, bid).write_bytes(fixture_synctex(project))
    return pid, bid


def reverse(client, bid, page=1, x=200, y=250):
    return client.post(f"/api/v1/builds/{bid}/synctex/reverse", json={"page": page, "x": x, "y": y})


def forward(client, bid, file="ch/two.tex", line=1):
    return client.post(f"/api/v1/builds/{bid}/synctex/forward", json={"file": file, "line": line})


def code(r, status):
    assert r.status_code == status, r.text
    return r.json()["code"]


def test_reverse_answers_project_relative(client, jump):
    _, bid = jump
    r = reverse(client, bid)
    assert r.status_code == 200 and r.json() == {"file": "ch/two.tex", "line": 1, "in_project": True, "kind": "project"}
    assert reverse(client, bid, x=150, y=135).json()["file"] == "main.tex"


def test_reverse_outside_sends_only_the_file_name(client, jump, project, paths, tmp_path):
    _, bid = jump
    stored_synctex(paths, bid).write_bytes(fixture_synctex(project, two_tex=tmp_path / "elsewhere" / "two.tex"))
    body = reverse(client, bid).json()
    assert body == {"file": "two.tex", "line": 1, "in_project": False, "kind": "outside"}
    assert "\\" not in body["file"] and ":" not in body["file"]


def test_reverse_on_an_empty_page_is_not_in_pdf(client, jump):
    _, bid = jump
    assert code(reverse(client, bid, page=2), 404) == "not_in_pdf"
    assert reverse(client, bid, page=2).json()["message"] == "Nothing in the PDF for this place"


def test_forward_answers_page_and_boxes(client, jump):
    _, bid = jump
    r = forward(client, bid)
    assert r.status_code == 200
    body = r.json()
    assert body["page"] == 1
    tool = (133.768356, 170.477890 - 8.855677, 343.711060, 8.855677)  # synctex view, see test_synctex.py
    assert any((b["x"], b["y"], b["w"], b["h"]) == pytest.approx(tool, abs=1e-4) for b in body["boxes"])
    assert forward(client, bid, file="CH\\two.tex").json()["page"] == 1


def test_forward_for_a_file_the_build_never_read_is_not_in_pdf(client, jump):
    _, bid = jump
    assert code(forward(client, bid, file="refs.bib"), 404) == "not_in_pdf"
    assert code(forward(client, bid, file="main.tex", line=50), 404) == "not_in_pdf"


def test_forward_refuses_a_path_leaving_the_project(client, jump):
    _, bid = jump
    for file in ("../x.tex", "ch/../../x.tex", "C:/x.tex", "C:x.tex", "/x.tex", "\\\\server\\share\\x.tex"):
        assert code(forward(client, bid, file=file), 400) == "path_outside_project", file


def test_jumps_of_an_unknown_build_are_build_not_found(client):
    assert code(reverse(client, "nope"), 404) == "build_not_found"
    assert code(forward(client, "nope"), 404) == "build_not_found"


def test_no_synctex_file_is_no_synctex(client, jump, fake_build, paths):
    pid, bid = jump
    stored_synctex(paths, bid).unlink()
    assert code(reverse(client, bid), 404) == "no_synctex"
    r = forward(client, bid)
    assert code(r, 404) == "no_synctex"
    assert r.json()["message"] == "Compile again to jump between the source and the PDF"
    fake_build.log = ERROR_LOG  # a failed build has no preview, so no SyncTeX data either
    failed = finished_build(client, pid)
    assert failed["has_pdf"] is False
    assert code(reverse(client, failed["id"]), 404) == "no_synctex"
    assert code(forward(client, failed["id"]), 404) == "no_synctex"


def test_synctex_beside_a_preview_outside_the_previews_is_not_read(client, jump, project, paths, tmp_path):
    _, bid = jump
    outside = tmp_path / "elsewhere" / "x.pdf"
    outside.parent.mkdir()
    outside.write_bytes(b"%PDF outside")
    synctex_path_for(outside).write_bytes(fixture_synctex(project))
    c = connect(paths.db_file)
    c.execute("UPDATE builds SET pdf_preview_path = ? WHERE id = ?", (str(outside), bid))
    c.close()
    assert code(reverse(client, bid), 404) == "no_synctex"


def test_a_damaged_synctex_file_is_no_synctex(client, jump, project, paths):
    _, bid = jump
    path = stored_synctex(paths, bid)
    path.write_bytes(b"garbage, not gzip")
    assert code(reverse(client, bid), 404) == "no_synctex"
    good = fixture_synctex(project)
    path.write_bytes(good[: len(good) // 2])  # a truncated gzip
    assert code(forward(client, bid), 404) == "no_synctex"
    text = gzip.decompress(good)
    for damaged in (text.replace(b"x5,1:10255874,", b"x5,1:" + b"9" * 400 + b","),  # too large for a float
                    text.replace(b"\nUnit:1\n", b"\nUnit:" + b"9" * 400 + b"\n")):
        assert damaged != text
        path.write_bytes(gzip.compress(damaged))
        assert code(reverse(client, bid), 404) == "no_synctex"
        assert code(forward(client, bid), 404) == "no_synctex"
    path.write_bytes(good)  # nothing unreadable was kept: the repaired file is read
    assert reverse(client, bid).status_code == 200


def test_a_file_in_the_output_folder_is_generated(client, jump, project, paths):
    pid, bid = jump
    bbl = out_of(client, pid) / "main.bbl"
    stored_synctex(paths, bid).write_bytes(fixture_synctex(project, two_tex=bbl))
    assert reverse(client, bid).json() == {"file": "main.bbl", "line": 1, "in_project": False, "kind": "generated"}


def test_a_cleared_build_folder_neither_breaks_a_jump_nor_sends_its_path(client, jump, project, paths, monkeypatch):
    pid, bid = jump
    bbl = out_of(client, pid) / "main.bbl"
    stored_synctex(paths, bid).write_bytes(fixture_synctex(project, two_tex=bbl))
    secret = str(paths.output_root)

    def refused(paths, value):
        raise BuildFolderUnset("The build folder is no longer yours", {"reason": "not yours", "path": secret})

    monkeypatch.setattr("studio.api.routes_builds.usable_build_folder", refused)
    r = reverse(client, bid)
    # No output folder to compare with: the generated file is named as outside the project, by its name only.
    assert r.json() == {"file": "main.bbl", "line": 1, "in_project": False, "kind": "outside"}
    f = forward(client, bid, file="main.tex", line=8)
    assert f.status_code == 200 and f.json()["page"] == 1
    for text in (r.text, f.text):
        assert secret not in text and secret.replace("\\", "\\\\") not in text


def test_only_synctex_data_the_run_wrote_is_stored(client, pid, fake_build, paths):
    fake_build.synctex = b"the first run's"
    first = finished_build(client, pid)
    assert stored_synctex(paths, first["id"]).read_bytes() == b"the first run's"
    fake_build.synctex = None  # this run writes none: the first run's file is still in the output folder
    second = finished_build(client, pid)
    assert (out_of(client, pid) / "main.synctex.gz").is_file()
    assert second["has_pdf"] and not stored_synctex(paths, second["id"]).exists()


def test_a_newer_build_s_data_replaces_the_older_build_s_in_memory(client, jump, project, paths):
    pid, bid = jump
    assert reverse(client, bid).status_code == 200
    assert len(client.app.state.synctex) == 1
    newer = finished_build(client, pid)
    stored_synctex(paths, newer["id"]).write_bytes(fixture_synctex(project))
    assert reverse(client, newer["id"]).status_code == 200
    assert len(client.app.state.synctex) == 1  # one project: only its newest build is held


def test_after_the_preview_is_trimmed_the_route_says_no_synctex(client, jump, paths):
    pid, bid = jump
    assert reverse(client, bid).status_code == 200  # parsed and held in memory
    newer = finished_build(client, pid)  # pruning keeps only the newest preview
    assert not stored_synctex(paths, newer["id"]).exists()  # the fake engine writes no SyncTeX data
    assert code(reverse(client, bid), 404) == "no_synctex"
    assert code(forward(client, bid), 404) == "no_synctex"


# ---- profiles (Phase 2c) -------------------------------------------------------------------------

@pytest.fixture
def handout(client, pid, paths):
    """A second profile of main.tex: XeLaTeX, job name `handout`."""
    c = connect(paths.db_file)
    try:
        main = list_main_files(c, pid)[0]
        return main, create_profile(c, main.id, name="Handout", engine="xelatex", job_name="handout")
    finally:
        c.close()


def test_build_with_a_profile_id_reads_its_own_files(client, pid, paths, fake_build, handout, monkeypatch):
    main, profile = handout
    r = client.post(f"/api/v1/projects/{pid}/builds", json={"profile_id": profile.id})
    assert r.status_code == 202
    b = wait_build(client, r.json()["build_id"])
    assert (b["root_id"], b["profile_id"], b["profile_name"], b["job_name"], b["engine"]) == (
        main.id, profile.id, "Handout", "handout", "xelatex")
    assert "profile_snapshot" not in b
    assert client.get(f"/api/v1/projects/{pid}/builds").json()[0]["profile_name"] == "Handout"
    out = output_dir_for(paths.output_root, slug_of(client, pid), "main.tex", profile.id)
    assert out.name == f"_p-{profile.id[:8]}"
    (out / "handout.log").write_text("the handout's log")
    assert client.get(f"/api/v1/builds/{b['id']}/log").text == "the handout's log"
    opened = []
    monkeypatch.setattr("studio.api.routes_builds._open_folder", opened.append)
    assert client.post(f"/api/v1/builds/{b['id']}/open-pdf").status_code == 204 and opened == [out / "handout.pdf"]
    suggested = []
    monkeypatch.setattr("studio.dialogs.pick_save_path", lambda d, name, t: suggested.append(name))
    assert client.post(f"/api/v1/builds/{b['id']}/save-pdf").json() == {"cancelled": True}
    assert suggested == ["handout.pdf"]


def test_build_with_a_profile_and_a_root_that_disagree_is_refused(client, pid, project, fake_build, handout):
    (project / "other.tex").write_text(DOC)
    _, profile = handout
    r = client.post(f"/api/v1/projects/{pid}/builds", json={"profile_id": profile.id, "root": "other.tex"})
    assert r.status_code == 400 and r.json()["code"] == "invalid_request"
    # an unknown profile is not found when a root is given; without one it falls back (ruling 15)
    r = client.post(f"/api/v1/projects/{pid}/builds", json={"profile_id": "nope", "root": "main.tex"})
    assert r.status_code == 404


def test_a_build_from_before_profiles_reads_the_old_folder(client, pid, paths):
    c = connect(paths.db_file)
    try:
        create_build(c, "old", pid, "main.tex", "pdflatex")  # no snapshot: built before profiles
        set_status(c, "old", "succeeded")
    finally:
        c.close()
    b = client.get("/api/v1/builds/old").json()
    assert (b["profile_id"], b["profile_name"], b["job_name"]) == (None, None, "main")
    old = paths.output_root / slug_of(client, pid)
    old.mkdir(parents=True)
    (old / "main.log").write_text("an old build's log")
    assert client.get("/api/v1/builds/old/log").text == "an old build's log"
