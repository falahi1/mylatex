"""End-to-end: a real `python -m studio` process, real HTTP and a real WebSocket client.

Every wait is bounded, so a regression fails the test instead of hanging it.
"""
import contextlib
import os
import queue
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

from studio.files.atomic import hash_bytes

STARTUP_TIMEOUT_S = 20
EVENT_TIMEOUT_S = 10
HTTP_TIMEOUT_S = 10
SETTLE_S = 1.0  # well past the watcher's 300 ms debounce


def server_env():
    """Environment for a server subprocess (LOCALAPPDATA is already isolated by the autouse fixture)."""
    return dict(os.environ, PYTHONPATH="backend")


def start_server(root, data_dir=None):
    """Start the server on a free port; return (process, session-bearing URL). Data defaults to root/data."""
    env = server_env()
    data_dir = data_dir if data_dir is not None else Path(root) / "data"
    p = subprocess.Popen([sys.executable, "-m", "studio", "--root", str(root), "--data-dir", str(data_dir)],
                         env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    lines = queue.Queue()
    threading.Thread(target=lambda: lines.put(p.stdout.readline()), daemon=True).start()
    try:
        line = lines.get(timeout=STARTUP_TIMEOUT_S)
    except queue.Empty:
        stop_server(p)
        raise AssertionError(f"server printed no URL within {STARTUP_TIMEOUT_S} s")
    if ": " not in line:
        stop_server(p)
        raise AssertionError(f"server exited or printed no URL line: {line!r}")
    return p, line.split(": ", 1)[1].strip()


def stop_server(p):
    """Hard-kill (like a crash) and reap."""
    p.kill()
    try:
        p.wait(timeout=10)
    finally:
        if p.stdout:
            p.stdout.close()


def signed_in_client(url):
    c = httpx.Client(follow_redirects=True, timeout=HTTP_TIMEOUT_S)
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while True:
        try:
            c.get(url)
            break
        except httpx.TransportError:
            if time.monotonic() > deadline:
                c.close()
                raise
            time.sleep(0.1)
    assert c.cookies, "no session cookie was issued"
    return c, url.split("/?")[0]


class Events:
    """Collects WebSocket events on a thread; waits are bounded."""

    def __init__(self, base, client):
        cookie = "; ".join(f"{k}={v}" for k, v in client.cookies.items())
        self._cm = connect(base.replace("http://", "ws://") + "/ws", origin=base,
                           additional_headers={"Cookie": cookie}, open_timeout=EVENT_TIMEOUT_S)
        self._ws = self._cm.__enter__()
        self.items = []
        self._lock = threading.Lock()
        self._closing = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        import json
        while not self._closing:
            try:
                msg = self._ws.recv(timeout=0.5)
            except TimeoutError:
                continue
            except ConnectionClosed:
                return
            with self._lock:
                self.items.append(json.loads(msg))

    def snapshot(self):
        with self._lock:
            return list(self.items)

    def wait_for(self, predicate, what):
        deadline = time.monotonic() + EVENT_TIMEOUT_S
        while time.monotonic() < deadline:
            for e in self.snapshot():
                if predicate(e):
                    return e
            time.sleep(0.05)
        raise AssertionError(f"timed out waiting for {what}; events so far: {self.snapshot()}")

    def close(self):
        self._closing = True
        self._cm.__exit__(None, None, None)
        self._thread.join(timeout=5)


def changed(path, **fields):
    return lambda e: e["type"] == "file.changed" and e["path"] == path and all(e[k] == v for k, v in fields.items())


@contextmanager
def running(root):
    p, url = start_server(root)
    client = None
    try:
        client, base = signed_in_client(url)
        yield client, base
    finally:
        if client:
            client.close()
        stop_server(p)


def body(content, base_hash, path="main.tex"):
    return {"path": path, "content": content, "base_hash": base_hash, "encoding": "utf-8", "eol": "lf"}


def test_full_flow_across_a_server_restart(tmp_path):
    root = tmp_path / "root"
    project = tmp_path / "proj"  # outside the server's --root
    project.mkdir()
    (project / "main.tex").write_bytes(b"hello\n")
    (project / "marker.tex").write_bytes(b"m")  # exists up front, so touching it is not a tree change
    api = "/api/v1"

    with running(root) as (c, base):
        # open
        p = c.post(f"{base}{api}/projects/open", json={"path": str(project)}).json()
        pid, pr = p["id"], f"{base}{api}/projects/{p['id']}"
        assert p["trust"] == "restricted"
        events = Events(base, c)
        try:
            time.sleep(1.0)  # the native watcher starts asynchronously

            # read
            f = c.get(f"{pr}/file", params={"path": "main.tex"}).json()
            assert f["content"] == "hello\n"

            # own save: no file.changed for that path, no tree change
            r = c.put(f"{pr}/file", json=body("saved by the app\n", f["hash"]))
            assert r.status_code == 200
            h_own = r.json()["hash"]
            assert h_own == hash_bytes(b"saved by the app\n")
            time.sleep(SETTLE_S)
            (project / "marker.tex").write_bytes(b"marker 1")
            events.wait_for(changed("marker.tex"), "the marker event after the own save")
            assert not [e for e in events.snapshot() if e.get("path") == "main.tex"], events.snapshot()

            # external in-place edit: modified, with the right hash
            (project / "main.tex").write_bytes(b"edited in place\n")
            e = events.wait_for(changed("main.tex", hash=hash_bytes(b"edited in place\n")), "in-place edit")
            assert e["change"] == "modified"

            # external replace: modified, never deleted
            elsewhere = tmp_path / "elsewhere.tmp"
            elsewhere.write_bytes(b"replaced\n")
            os.replace(elsewhere, project / "main.tex")
            h_replaced = hash_bytes(b"replaced\n")
            e = events.wait_for(changed("main.tex", hash=h_replaced), "replace")
            assert e["change"] == "modified"
            time.sleep(SETTLE_S)
            (project / "marker.tex").write_bytes(b"marker 2")
            events.wait_for(changed("marker.tex", hash=hash_bytes(b"marker 2")), "the marker event after the replace")
            seen = events.snapshot()
            assert not [x for x in seen if x.get("path") == "main.tex" and x.get("change") == "deleted"], seen
            assert not [x for x in seen if x["type"] == "file.tree_changed"], seen
        finally:
            events.close()

        # conflict: 409, disk unchanged, draft kept
        assert c.put(f"{pr}/draft", json=body("unsaved work\n", h_replaced)).status_code == 204
        r = c.put(f"{pr}/file", json=body("stale write\n", h_own))
        assert r.status_code == 409 and r.json()["code"] == "conflict"
        assert r.json()["detail"]["disk_hash"] == h_replaced
        assert (project / "main.tex").read_bytes() == b"replaced\n"
        assert [d["content"] for d in c.get(f"{pr}/drafts").json()] == ["unsaved work\n"]

    # the server is gone (killed); start a new one on the same root
    with running(root) as (c, base):
        pr = f"{base}{api}/projects/{pid}"
        assert c.post(f"{base}{api}/projects/open", json={"path": str(project)}).json()["id"] == pid
        drafts = c.get(f"{pr}/drafts").json()
        assert [d["content"] for d in drafts] == ["unsaved work\n"] and drafts[0]["base_hash"] == h_replaced
        d = drafts[0]
        r = c.put(f"{pr}/file", json=body(d["content"], d["base_hash"], d["path"]))
        assert r.status_code == 200
        assert (project / "main.tex").read_bytes() == b"unsaved work\n"
        assert c.get(f"{pr}/drafts").json() == []

        # relink resets trust to restricted
        assert c.patch(pr, json={"trust": "trusted_shell"}).json()["trust"] == "trusted_shell"
        other = tmp_path / "other"
        other.mkdir()
        (other / "latexmkrc").write_bytes(b"# would run code\n")
        (other / "doc.tex").write_bytes(b"\\documentclass{article}\n")
        r = c.post(f"{pr}/relink", json={"new_path": str(other)})
        assert r.status_code == 200 and r.json()["trust"] == "restricted"
        assert r.json()["default_root"] == "doc.tex"


def test_crash_and_restore_flow(tmp_path):
    root = tmp_path / "app"
    data = tmp_path / "data"
    project = tmp_path / "proj"
    project.mkdir()
    (project / "main.tex").write_bytes(b"hello\n")
    api = "/api/v1"
    tab = {"path": "main.tex", "line": 3, "column": 2, "scroll_top": 40}
    session = {"windows": [{"project_id": "x", "tabs": [tab], "active_tab": "main.tex"}]}

    # 1. first start: the backup is taken before any project exists
    p, url = start_server(root, data)
    try:
        c, base = signed_in_client(url)
        with contextlib.closing(c):
            pid = c.post(f"{base}{api}/projects/open", json={"path": str(project)}).json()["id"]
            session["windows"][0]["project_id"] = pid
            f = c.get(f"{base}{api}/projects/{pid}/file", params={"path": "main.tex"}).json()
            r = c.put(f"{base}{api}/projects/{pid}/draft", json=body("unsaved edit", f["hash"]))
            assert r.status_code == 204
            assert c.put(f"{base}{api}/session", json=session).status_code in (200, 204)
    finally:
        stop_server(p)  # 2. hard kill

    # 3. damage the database
    (data / "app.db").write_bytes(b"this is not a database" * 100)

    # 4. restart: restored from the backup, previous exit unclean
    p, url = start_server(root, data)
    try:
        c, base = signed_in_client(url)
        with contextlib.closing(c):
            status = c.get(f"{base}{api}/app/status").json()
            assert status["previous_exit"] == "unclean"
            assert "database_restored" in [n["code"] for n in status["notices"]]
            assert c.get(f"{base}{api}/session").json()["session"]["windows"][0]["tabs"] == [tab]

            # 5. the backup predates the project, so the draft is orphaned until the folder is reopened
            drafts = c.get(f"{base}{api}/drafts").json()
            assert len(drafts) == 1 and drafts[0]["known"] is False
            assert Path(drafts[0]["project_path"]) == project
            new_id = c.post(f"{base}{api}/projects/open", json={"path": str(project)}).json()["id"]
            items = c.post(f"{base}{api}/projects/{new_id}/drafts/check").json()
            assert len(items) == 1 and items[0]["action"] == "restore" and items[0]["content"] == "unsaved edit"

            # 6. graceful quit
            assert c.post(f"{base}{api}/app/quit").status_code == 202
        assert p.wait(timeout=20) == 0
    finally:
        stop_server(p)

    # 7. the next start sees a clean exit
    p, url = start_server(root, data)
    try:
        c, base = signed_in_client(url)
        with contextlib.closing(c):
            assert c.get(f"{base}{api}/app/status").json()["previous_exit"] == "clean"
    finally:
        stop_server(p)
