import os
import subprocess
import sys
import time
import webbrowser

from studio import instance
from studio.instance import acquire_lock, open_window, read_instance, write_instance
from test_flow import server_env, start_server, stop_server


def test_second_lock_in_same_process_is_refused(tmp_path):
    fd = acquire_lock(tmp_path / "instance.lock")
    assert fd is not None
    assert acquire_lock(tmp_path / "instance.lock") is None
    os.close(fd)
    assert acquire_lock(tmp_path / "instance.lock") is not None


def test_read_instance_tolerates_garbage(tmp_path):
    (tmp_path / "instance.json").write_text("{nope")
    assert read_instance(tmp_path / "instance.json") is None


def test_open_window_falls_back_to_default_browser(monkeypatch):
    monkeypatch.setattr(instance, "find_edge", lambda: None)
    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    open_window("http://127.0.0.1:1/?token=x")
    assert opened == ["http://127.0.0.1:1/?token=x"]


def test_probe_ignores_a_configured_proxy(monkeypatch):
    import http.server
    import threading

    class Redirect(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

        def log_message(self, *args):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        for var in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")  # nothing listens there
        assert instance.probe(instance.InstanceInfo(srv.server_address[1], "x", 1))
    finally:
        srv.shutdown()
        srv.server_close()


def test_two_launches_share_one_backend(tmp_path):
    first, url1 = start_server(tmp_path / "app", data_dir=tmp_path / "data")
    try:
        r = subprocess.run([sys.executable, "-m", "studio", "--root", str(tmp_path / "app"),
                            "--data-dir", str(tmp_path / "data")],
                           env=server_env(), capture_output=True, text=True, timeout=30)
        assert r.returncode == 0
        assert r.stdout.strip().split(": ", 1)[1] == url1
    finally:
        stop_server(first)


def test_stale_instance_file_is_replaced(tmp_path):
    (tmp_path / "data").mkdir()
    write_instance(tmp_path / "data" / "instance.json", 1, "dead", 999999)  # no lock held
    p, url = start_server(tmp_path / "app", data_dir=tmp_path / "data")
    try:
        # The URL is printed before the lifespan startup rewrites the file, so wait (bounded) for it.
        deadline = time.monotonic() + 10
        info = read_instance(tmp_path / "data" / "instance.json")
        while info.token == "dead" and time.monotonic() < deadline:
            time.sleep(0.1)
            info = read_instance(tmp_path / "data" / "instance.json")
        assert info.token in url
    finally:
        stop_server(p)
