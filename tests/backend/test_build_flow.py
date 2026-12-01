"""End-to-end build flow: a real `python -m studio` process, real HTTP, a real WebSocket client and real
MiKTeX, with the project outside the server's --root. Every wait is bounded.
"""
import time

import pytest
from test_build_integration import EngineWatch, package_dialog_open, tree_hash
from test_flow import Events, body, running

pytestmark = pytest.mark.tex

API = "/api/v1"
BUILD_WAIT_S = 180
DOC = "\\documentclass{article}\n\\begin{document}\nHello.\n\\end{document}\n"
ERR_DOC = "\\documentclass{article}\n\\begin{document}\nHello.\n\\undefinedthing\n\\end{document}\n"
RUNAWAY = "\\documentclass{article}\n\\begin{document}\n\\loop\\iftrue\\repeat\n\\end{document}\n"


def wait_event(events, predicate, what, timeout_s=BUILD_WAIT_S):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        for e in events.snapshot():
            if predicate(e):
                return e
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what}; events so far: {events.snapshot()}")


def finished(build_id):
    return lambda e: e["type"] == "build.finished" and e["build_id"] == build_id


def start_build(c, base, pid):
    r = c.post(f"{base}{API}/projects/{pid}/builds")
    assert r.status_code == 202, r.text
    return r.json()["build_id"]


def test_build_flow_open_build_fail_cancel_and_restart(tmp_path):
    root = tmp_path / "root"
    project = tmp_path / "proj"  # outside the server's --root
    project.mkdir()
    (project / "main.tex").write_text(DOC, encoding="utf-8")

    with running(root) as (c, base):
        p = c.post(f"{base}{API}/projects/open", json={"path": str(project)}).json()
        pid, pr = p["id"], f"{base}{API}/projects/{p['id']}"
        events = Events(base, c)
        try:
            # build: started, a pass, finished, over the socket
            b1 = start_build(c, base, pid)
            fin = wait_event(events, finished(b1), "the first build to finish")
            types = [e["type"] for e in events.snapshot() if e.get("build_id") == b1]
            assert types[0] == "build.queued" and "build.started" in types and types[-1] == "build.finished", types
            assert any(e["type"] == "build.pass" and e["tool"] == "pdflatex" and e["pass"] == 1
                       for e in events.snapshot() if e.get("build_id") == b1)
            assert fin["status"] == "succeeded" and fin["pdf_url"] == f"{API}/builds/{b1}/pdf"

            # the PDF is served
            pdf1 = c.get(f"{base}{fin['pdf_url']}")
            assert pdf1.status_code == 200 and pdf1.content.startswith(b"%PDF")

            # an edit that introduces an error: failed, and the problem is on the right line
            f = c.get(f"{pr}/file", params={"path": "main.tex"}).json()
            assert c.put(f"{pr}/file", json=body(ERR_DOC, f["hash"])).status_code == 200
            b2 = start_build(c, base, pid)
            fin2 = wait_event(events, finished(b2), "the second build to finish")
            assert fin2["status"] == "failed" and fin2["pdf_url"] is None
            problems = c.get(f"{base}{API}/builds/{b2}/problems").json()
            err = next(x for x in problems if x["category"] == "latex_error")
            assert err["file"] == "main.tex" and err["line"] == 4, problems
            # the previous PDF still serves
            again = c.get(f"{base}{fin['pdf_url']}")
            assert again.status_code == 200 and again.content == pdf1.content

            # cancel a long build through the API: no engine process is left
            f = c.get(f"{pr}/file", params={"path": "main.tex"}).json()
            assert c.put(f"{pr}/file", json=body(RUNAWAY, f["hash"])).status_code == 200
            source_hash = tree_hash(project)  # from here on only builds touch the project
            with EngineWatch() as w:
                b3 = start_build(c, base, pid)
                w.wait_for_engine()
                assert c.post(f"{base}{API}/builds/{b3}/cancel").status_code == 202
                fin3 = wait_event(events, finished(b3), "the cancelled build to finish", 60)
            assert fin3["status"] == "cancelled"
            assert not w.survivors(), f"engine processes still running: {w.survivors()}"
            assert c.get(f"{base}{API}/builds/{b3}").json()["status"] == "cancelled"

            # kill the server in the middle of a build
            with EngineWatch() as w2:
                b4 = start_build(c, base, pid)
                w2.wait_for_engine()
                killed_build = b4
        finally:
            events.close()
    # `running` has now killed the server like a crash; its Job Object takes the engine with it
    try:
        assert w2.seen, "no engine process was ever seen"
        assert not w2.survivors(), f"engine processes still running: {w2.survivors()}"
    finally:
        w2.kill_seen()

    with running(root) as (c, base):
        row = c.get(f"{base}{API}/builds/{killed_build}").json()
        assert row["status"] == "failed" and row["failure_code"] == "interrupted", row
    assert tree_hash(project) == source_hash, "a compile wrote into the project folder"
    assert not package_dialog_open()
