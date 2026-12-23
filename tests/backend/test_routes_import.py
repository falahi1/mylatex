import asyncio
import json
import threading
import time
from urllib.parse import urlencode

import pytest
from zipcorpus import E, build, names

from studio.api.security import SESSION_COOKIE
from studio.errors import DiskFull
from studio.files import upload
from studio.projects import importzip

URL = "/api/v1/projects/import-zip"
TEX = b"\\documentclass{article}\n"
SIMPLE = build(E("main.tex", TEX), E("figures/plot.png", b"\x89PNG" * 500))
WAIT_S = 10


@pytest.fixture
def place(tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    return folder


def params(place, name="thesis", import_id="id-1", **more):
    return {"parent_path": str(place), "name": name, "import_id": import_id, **more}


@pytest.fixture
def post(client, place):
    def go(data=SIMPLE, **kw):
        return client.post(URL, params=params(place, **kw), content=data)
    return go


# ---- A plain import -----------------------------------------------------------------------------

def test_import_answers_with_the_project(client, post, place, app):
    r = post()
    assert r.status_code == 201 and set(r.json()) == {"project", "guessed_name"}
    project = r.json()["project"]
    assert (project["name"], project["trust"], project["default_root"]) == ("thesis", "restricted", "main.tex")
    assert project == client.get(f"/api/v1/projects/{project['id']}").json() and r.json()["guessed_name"] is None
    assert (place / "thesis" / "figures" / "plot.png").read_bytes() == b"\x89PNG" * 500
    assert app.state.watch.watched() == [project["id"]]


def test_no_tex_files_then_confirmed(post, place):
    r = post(names("a.txt"))
    assert r.status_code == 409 and r.json()["code"] == "no_tex_files" and list(place.iterdir()) == []
    assert post(names("a.txt"), confirm_no_tex=True).status_code == 201


def test_each_failure_frees_the_slot(post, place, monkeypatch):
    (place / "there").mkdir()
    refused = post(b"not a zip")
    assert refused.status_code == 422 and refused.json()["code"] == "zip_refused"
    assert refused.json()["detail"] == {"reason": "not_a_zip", "entries": [], "limit": None}
    assert post(name="there").json()["code"] == "target_exists"
    with monkeypatch.context() as m:
        m.setattr(importzip, "_unpack", _raises(DiskFull("full")))
        assert post().status_code == 507
        m.setattr(importzip, "_unpack", _raises(RuntimeError("secret")))
        r = post()
        assert r.status_code == 500 and "secret" not in r.text
        m.setattr(upload, "MAX_UPLOAD_BYTES", 10)
        assert post().status_code == 413
    assert [p.name for p in place.iterdir()] == ["there"]
    assert post().status_code == 201


def _raises(exc):
    def raiser(*args, **kwargs):
        raise exc
    return raiser


def test_a_full_temp_drive(post, monkeypatch):
    from studio.api import routes_import

    class Full(routes_import.tempfile.SpooledTemporaryFile):
        def write(self, data):
            raise OSError(28, "full")
    monkeypatch.setattr(routes_import.tempfile, "SpooledTemporaryFile", Full)
    r = post()
    assert r.status_code == 507 and r.json()["code"] == "disk_full"


@pytest.mark.parametrize("import_id", ["", "a" * 65, "a b", "a\n", "../x", "é"])
def test_import_id_is_checked(client, post, import_id):
    r = post(import_id=import_id)
    assert r.status_code == 422 and r.json()["code"] == "invalid_request"


def test_cancel_of_an_unknown_or_finished_import(client, post):
    assert client.post(f"{URL}/nothing/cancel").status_code == 204
    assert post(import_id="mine").status_code == 201
    assert client.post(f"{URL}/mine/cancel").status_code == 204
    assert client.post(f"{URL}/{'a' * 65}/cancel").status_code == 422
    assert post(import_id="mine", name="again").status_code == 201  # an old cancel doesn't stop a new import


def test_protected_like_the_other_routes(anon, client, place):
    for path in (URL, f"{URL}/id-1/cancel"):
        assert refused(client, path, place, {"origin": "http://evil.example"}) == (403, "bad_origin")
        assert refused(client, path, place, {"host": "evil.example"}) == (400, "bad_host")
        client.cookies.clear()
        assert refused(client, path, place, {}) == (401, "unauthorized")
        client.get("/?token=T0KEN")
    assert list(place.iterdir()) == []


def refused(client, path, place, headers):
    r = client.post(path, params=params(place), content=SIMPLE, headers=headers)
    return r.status_code, r.json()["code"]


# ---- With control over each part of the request -------------------------------------------------

class Call:
    """One request to the app, whose body is sent and whose connection is dropped as the test says."""

    def __init__(self, app, path, query=None, method="POST"):
        self.app, self.sent, self.status, self.body = app, asyncio.Queue(), None, b""
        self.asked = 0  # how often the app waited for the client
        self.scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "path": path,
            "raw_path": path.encode(), "root_path": "", "scheme": "http",
            "query_string": urlencode(query or {}).encode(), "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 8765),
            "headers": [(b"host", b"127.0.0.1:8765"),
                        (b"cookie", f"{SESSION_COOKIE}={app.state.session_value}".encode())]}
        self.task = asyncio.create_task(app(self.scope, self._receive, self._send))

    async def _receive(self):
        self.asked += 1
        return await self.sent.get()

    async def _send(self, message):
        self.status = message.get("status", self.status)
        self.body += message.get("body", b"")

    def chunk(self, data, more=False):
        self.sent.put_nowait({"type": "http.request", "body": data, "more_body": more})

    def drop(self):
        self.sent.put_nowait({"type": "http.disconnect"})

    async def answer(self):
        await asyncio.wait_for(self.task, WAIT_S)
        return self.status, json.loads(self.body) if self.body else None


async def simple(app, path, method="POST"):
    call = Call(app, path, method=method)
    call.chunk(b"")
    return await call.answer()


async def until(condition):
    deadline = time.monotonic() + WAIT_S
    while not condition():
        assert time.monotonic() < deadline
        await asyncio.sleep(0.005)


class Gate:
    """Holds a function of the import in its worker thread until the test opens it."""

    def __init__(self):
        self.reached, self.open = threading.Event(), threading.Event()

    def hold(self):
        self.reached.set()
        assert self.open.wait(WAIT_S)

    async def wait(self):
        assert await asyncio.to_thread(self.reached.wait, WAIT_S)


@pytest.fixture
def gate():
    g = Gate()
    yield g
    g.open.set()


@pytest.fixture
def events(app, monkeypatch):
    seen = []
    monkeypatch.setattr(app.state.hub, "publish", lambda kind, payload: seen.append((kind, payload)))
    return seen


def held(monkeypatch, gate, stage):
    """Stop the import inside its check, or with its folder made and the first file unpacked."""
    if stage == "check":
        real_check = importzip.check_zip

        def check(*args, **kwargs):
            gate.hold()
            return real_check(*args, **kwargs)
        monkeypatch.setattr(importzip, "check_zip", check)
    else:
        real = importzip._unpack

        def unpack(zf, plan, folder, limits, cancelled, progress):
            def after(done, total):
                progress(done, total)
                if done:
                    gate.hold()
            real(zf, plan, folder, limits, cancelled, after)
        monkeypatch.setattr(importzip, "_unpack", unpack)


async def works_again(app, place):
    """The slot is free, nothing counts as work any more, and an import succeeds."""
    assert app.state.lifecycle._work == 0
    call = Call(app, URL, params(place, "after"))
    call.chunk(SIMPLE)
    assert (await call.answer())[0] == 201
    app.state.watch.stop_all()


@pytest.mark.parametrize("more, code", [
    ({"name": "nul"}, "path_outside_project"), ({"name": "there"}, "target_exists"),
    ({"parent_path": "work"}, "project_path_not_allowed"), ({"parent_path": "C:\\no\\such\\folder"}, "not_found")])
def test_bad_name_or_location_refused_before_the_body_is_read(app, place, more, code):
    (place / "there").mkdir()

    async def go():
        call = Call(app, URL, params(place) | more)
        _, answer = await call.answer()  # no part of the body was sent
        assert answer["code"] == code and call.asked == 0
        await works_again(app, place)
    asyncio.run(go())


def test_body_over_the_limit(app, place, monkeypatch):
    monkeypatch.setattr(upload, "MAX_UPLOAD_BYTES", 10)

    async def go():
        call = Call(app, URL, params(place))
        call.chunk(b"x" * 6, more=True)
        call.chunk(b"x" * 5, more=True)  # and the rest is not waited for
        status, answer = await call.answer()
        assert (status, answer["code"], answer["detail"]) == (413, "file_too_large", {"limit_bytes": 10})
    asyncio.run(go())
    assert list(place.iterdir()) == []


@pytest.mark.parametrize("how", ["cancel", "drop"])
def test_stopped_during_the_upload(app, place, how):
    async def go():
        call = Call(app, URL, params(place))
        call.chunk(SIMPLE[:50], more=True)
        await until(lambda: call.asked == 2)
        assert app.state.lifecycle._work == 1  # the backend doesn't stop itself meanwhile
        if how == "cancel":
            assert (await simple(app, f"{URL}/id-1/cancel"))[0] == 204
            call.chunk(SIMPLE[50:60], more=True)
        else:
            call.drop()
        status, answer = await call.answer()
        assert (status, answer["code"]) == (409, "import_cancelled") and list(place.iterdir()) == []
        await works_again(app, place)
    asyncio.run(go())


@pytest.mark.parametrize("how", ["cancel", "drop", "shutdown"])
@pytest.mark.parametrize("stage", ["check", "unpacking"])
def test_stopped_while_working(app, place, monkeypatch, gate, stage, how):
    held(monkeypatch, gate, stage)

    async def go():
        call = Call(app, URL, params(place))
        call.chunk(SIMPLE)
        await gate.wait()
        assert app.state.lifecycle._work == 1 and len(list(place.iterdir())) == (stage == "unpacking")
        if how == "cancel":
            assert (await simple(app, f"{URL}/id-1/cancel"))[0] == 204
        elif how == "drop":
            call.drop()
            await until(lambda: app.state.imports._running[1].is_set())
        else:  # uvicorn cancels the task; asyncio.run may do so again
            for _ in range(2):
                call.task.cancel()
                await asyncio.sleep(0.02)
            assert not call.task.done() and app.state.imports._running is not None  # the thread is still at work
        gate.open.set()
        if how == "shutdown":
            with pytest.raises(asyncio.CancelledError):
                await call.answer()
        else:
            status, answer = await call.answer()
            assert (status, answer["code"]) == (409, "import_cancelled")
        assert list(place.iterdir()) == [] and list((app.state.paths.data / "imports").glob("*")) == []
        await works_again(app, place)
    asyncio.run(go())


def test_cancel_of_another_id_changes_nothing(app, place, monkeypatch, gate):
    held(monkeypatch, gate, "unpacking")

    async def go():
        call = Call(app, URL, params(place))
        call.chunk(SIMPLE)
        await gate.wait()
        assert (await simple(app, f"{URL}/id-2/cancel"))[0] == 204
        gate.open.set()
        assert (await call.answer())[0] == 201
        app.state.watch.stop_all()
    asyncio.run(go())


def test_a_second_import_is_refused_and_the_backend_answers_meanwhile(app, place, monkeypatch, gate):
    held(monkeypatch, gate, "check")

    async def go():
        first = Call(app, URL, params(place))
        first.chunk(SIMPLE)
        await gate.wait()
        assert (await simple(app, "/api/v1/ping", "GET"))[0] == 200
        second = Call(app, URL, params(place, "other", "id-1"))  # even with the same id
        status, answer = await second.answer()
        assert (status, answer["code"]) == (409, "import_busy") and second.asked == 0
        gate.open.set()
        assert (await first.answer())[0] == 201  # the refused one didn't free or stop it
        await works_again(app, place)
    asyncio.run(go())


def test_progress_events(app, place, monkeypatch, events):
    from studio.api import routes_import
    monkeypatch.setattr(importzip, "_CHUNK", 10)
    now = [100.0]

    def clock():
        now[0] += 0.05
        return now[0]
    monkeypatch.setattr(routes_import, "monotonic", clock)

    async def go():
        call = Call(app, URL, params(place, import_id="abc"))
        call.chunk(SIMPLE)
        assert (await call.answer())[0] == 201
        app.state.watch.stop_all()
    asyncio.run(go())
    total = len(TEX) + 2000
    seen = [payload for kind, payload in events if kind == "import.progress"]
    calls = 1 + 3 + 200  # the start, and 24 and 2000 bytes in tens
    assert seen[0] == {"import_id": "abc", "done_bytes": 0, "total_bytes": total}
    assert calls // 5 <= len(seen) <= calls // 4 + 1  # every 0.2 s of this clock
    done = [payload["done_bytes"] for payload in seen]
    assert done == sorted(set(done)) and done[-1] <= total


def test_startup_sweeps_what_a_crash_left(app, place):
    from fastapi.testclient import TestClient
    folder = place / ".mylatex-import-0123abcd"
    folder.mkdir()
    note = app.state.paths.data / "imports" / "0123abcd.json"
    note.parent.mkdir()
    note.write_text(json.dumps({"path": str(folder)}), encoding="utf-8")
    with TestClient(app, base_url="http://127.0.0.1:8765"):
        deadline = time.monotonic() + WAIT_S
        while note.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
    assert not folder.exists() and not note.exists()
