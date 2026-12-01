import logging
import queue
import socket
import subprocess
import sys
import threading
import time

import httpx
import pytest
import uvicorn

from studio.config import default_data_dir, default_paths
from test_flow import server_env

STARTUP_TIMEOUT_S = 20


def wait_until_up(client, url, timeout_s=10):
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            return client.get(url)
        except httpx.TransportError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.1)


@pytest.fixture
def server(tmp_path):
    p = subprocess.Popen(
        [sys.executable, "-m", "studio", "--root", str(tmp_path), "--data-dir", str(tmp_path / "data")],
        env=server_env(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    lines = queue.Queue()
    threading.Thread(target=lambda: lines.put(p.stdout.readline()), daemon=True).start()
    try:
        try:
            line = lines.get(timeout=STARTUP_TIMEOUT_S)
        except queue.Empty:
            pytest.fail(f"server printed no URL within {STARTUP_TIMEOUT_S} s")
        if ": " not in line:
            pytest.fail(f"server exited or printed no URL line (exit code {p.poll()}): {line!r}")
        yield line.split(": ", 1)[1].strip()
    finally:
        p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=10)
        p.stdout.close()


def test_real_server_full_flow(server, tmp_path_factory):
    base = server.split("/?")[0]
    with httpx.Client(follow_redirects=True) as c:
        wait_until_up(c, server)
        # Outside the server's --root: a project inside it is refused (overlaps data\).
        project = tmp_path_factory.mktemp("proj")
        (project / "main.tex").write_bytes(b"hello\n")
        p = c.post(f"{base}/api/v1/projects/open", json={"path": str(project)}).json()
        f = c.get(f"{base}/api/v1/projects/{p['id']}/file", params={"path": "main.tex"}).json()
        assert c.put(
            f"{base}/api/v1/projects/{p['id']}/file",
            json={"path": "main.tex", "content": "new\n", "base_hash": f["hash"], "encoding": "utf-8", "eol": "lf"},
        ).status_code == 200
    assert (project / "main.tex").read_bytes() == b"new\n"


def test_server_listens_on_loopback_only(server):
    port = int(server.split(":")[2].split("/")[0])
    ip = socket.gethostbyname(socket.gethostname())
    if ip.startswith("127."):
        pytest.skip("no non-loopback address")
    with pytest.raises(OSError):
        socket.create_connection((ip, port), timeout=2)


def test_app_data_and_log_go_under_data_dir_and_log_omits_token(server, tmp_path):
    with httpx.Client(follow_redirects=True) as c:
        wait_until_up(c, server)
    assert (tmp_path / "data" / "app.db").exists()
    log = tmp_path / "data" / "logs" / "studio.log"
    assert log.exists() and "token=" not in log.read_text(encoding="utf-8")


@pytest.fixture
def clean_loggers():
    names = ("studio", "uvicorn", "uvicorn.error", "uvicorn.access", "uvicorn.asgi")
    saved = {n: (logging.getLogger(n).handlers[:], logging.getLogger(n).level,
                 logging.getLogger(n).propagate, logging.getLogger(n).disabled) for n in names}
    yield
    for n, (handlers, level, propagate, disabled) in saved.items():
        lg = logging.getLogger(n)
        for h in lg.handlers:
            if h not in handlers:
                h.close()
        lg.handlers[:] = handlers
        lg.setLevel(level)
        lg.propagate = propagate
        lg.disabled = disabled


def test_uvicorn_and_studio_errors_reach_log_and_access_lines_do_not(tmp_path, clean_loggers):
    from fastapi import FastAPI
    from studio.__main__ import _setup_logging, uvicorn_kwargs

    log = tmp_path / "studio.log"
    _setup_logging(log)
    uvicorn.Config(FastAPI(), **uvicorn_kwargs(8765))  # applies uvicorn's logging setup
    logging.getLogger("uvicorn.error").error("uvicorn-marker")
    logging.getLogger("studio.files.save").error("studio-marker")
    logging.getLogger("uvicorn.access").info("GET /?token=secret-marker")
    for lg in (logging.getLogger("studio"), logging.getLogger("uvicorn")):
        for h in lg.handlers:
            h.flush()
    text = log.read_text(encoding="utf-8")
    assert "uvicorn-marker" in text and "studio-marker" in text
    assert logging.getLogger("uvicorn.access").getEffectiveLevel() >= logging.WARNING
    assert "secret-marker" not in text


def test_graceful_shutdown_outlasts_the_build_managers_stop():
    from studio.__main__ import uvicorn_kwargs
    from studio.build.manager import STOP_JOIN_S
    assert uvicorn_kwargs(8765)["timeout_graceful_shutdown"] > STOP_JOIN_S


def test_default_data_dir_is_under_localappdata(tmp_path):
    assert default_data_dir() == tmp_path / "localappdata" / "LocalLaTeXStudio"


def test_paths_split_root_and_data(tmp_path):
    p = default_paths(tmp_path / "app", tmp_path / "data")
    assert p.output_root == tmp_path / "data" / "builds"
    assert p.db_file == tmp_path / "data" / "app.db"
    assert p.drafts == tmp_path / "data" / "drafts"
    assert p.backups == tmp_path / "data" / "backups"
    assert p.session_file == tmp_path / "data" / "session.json"
    assert p.marker_file == tmp_path / "data" / "running.marker"
    assert p.lock_file == tmp_path / "data" / "instance.lock"
    assert p.instance_file == tmp_path / "data" / "instance.json"
    assert p.port_file == tmp_path / "data" / "last_port.txt"


def test_ensure_dirs_creates_backups_but_not_the_file_paths(tmp_path):
    from studio.config import ensure_dirs
    p = default_paths(tmp_path / "app", tmp_path / "data")
    ensure_dirs(p)
    assert p.backups.is_dir()
    assert not any(f.exists() for f in (p.session_file, p.marker_file, p.lock_file, p.instance_file, p.port_file))


def test_unwritable_data_dir_exits_2_with_message(tmp_path):
    blocker = tmp_path / "blocked"
    blocker.write_text("x")  # a file where the folder should be
    r = subprocess.run([sys.executable, "-m", "studio", "--root", str(tmp_path / "app"),
                        "--data-dir", str(blocker / "sub")],
                       env=server_env(), capture_output=True, text=True, timeout=30)
    assert r.returncode == 2
    assert "cannot write" in r.stderr.lower()


def test_check_writable_raises_when_the_probe_cannot_be_written(tmp_path, monkeypatch):
    from studio import config
    from studio.errors import AppDataNotWritable
    p = default_paths(tmp_path / "app", tmp_path / "data")
    config.ensure_dirs(p)
    config.check_writable(p)  # fine on a normal folder
    assert not (p.data / ".write-probe").exists()
    monkeypatch.setattr(config, "atomic_write_bytes", lambda *a: (_ for _ in ()).throw(PermissionError("no")))
    with pytest.raises(AppDataNotWritable) as e:
        config.check_writable(p)
    assert e.value.code == "app_data_not_writable" and e.value.status == 500


def test_a_startup_error_is_logged_and_exits_non_zero(tmp_path, clean_loggers, monkeypatch, capsys):
    import os
    from studio import __main__ as entry

    def broken(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(entry, "create_app", broken)
    fds = []

    def fake_lock(path):
        fds.append(os.open(path, os.O_RDWR | os.O_CREAT))
        return fds[-1]
    monkeypatch.setattr(entry, "acquire_lock", fake_lock)
    try:
        with pytest.raises(SystemExit) as e:
            entry.main(["--root", str(tmp_path / "app"), "--data-dir", str(tmp_path / "data")])
    finally:
        for fd in fds:
            os.close(fd)
    assert e.value.code == 4
    for h in logging.getLogger("studio").handlers:
        h.flush()
    log = (tmp_path / "data" / "logs" / "studio.log").read_text(encoding="utf-8")
    assert "the backend failed" in log and "RuntimeError: boom" in log
    assert "stopped because of an error" in capsys.readouterr().err


def test_attach_starts_normally_when_the_old_instance_releases_the_lock(tmp_path, monkeypatch):
    import os
    from studio import __main__ as entry
    from studio.instance import acquire_lock

    paths = default_paths(tmp_path / "app", tmp_path / "data")
    paths.data.mkdir(parents=True)
    held = acquire_lock(paths.lock_file)
    assert held is not None
    monkeypatch.setattr(entry, "read_instance", lambda f: None)  # the old instance is shutting down
    threading.Timer(0.5, os.close, (held,)).start()
    fd = entry._attach_to_running(paths, False)
    try:
        assert fd is not None
    finally:
        if fd is not None:
            os.close(fd)


def test_choose_port_reuses_the_last_runs_port_when_it_is_free(tmp_path, monkeypatch):
    from studio import __main__ as entry
    port_file = tmp_path / "last_port.txt"
    port_file.write_text("51234", encoding="ascii")
    asked = []
    monkeypatch.setattr(entry, "_port_is_free", lambda p: asked.append(p) or True)
    monkeypatch.setattr(entry, "_free_port", lambda: pytest.fail("a stored free port must be reused"))
    assert entry.choose_port(port_file) == 51234
    assert asked == [51234]
    assert port_file.read_text(encoding="ascii") == "51234"


def test_choose_port_falls_back_to_a_free_port_when_the_stored_one_is_taken(tmp_path, monkeypatch):
    from studio import __main__ as entry
    port_file = tmp_path / "last_port.txt"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        busy = taken.getsockname()[1]
        port_file.write_text(str(busy), encoding="ascii")
        assert entry._port_is_free(busy) is False
        monkeypatch.setattr(entry, "_free_port", lambda: 52345)
        assert entry.choose_port(port_file) == 52345
    assert port_file.read_text(encoding="ascii") == "52345"  # the next start tries the new one


@pytest.mark.parametrize("stored", [None, "", "not a port", "0", "70000"])
def test_choose_port_picks_a_free_port_without_a_usable_stored_one(tmp_path, monkeypatch, stored):
    from studio import __main__ as entry
    port_file = tmp_path / "last_port.txt"
    if stored is not None:
        port_file.write_text(stored, encoding="ascii")
    monkeypatch.setattr(entry, "_port_is_free", lambda p: pytest.fail("no stored port to try"))
    monkeypatch.setattr(entry, "_free_port", lambda: 53456)
    assert entry.choose_port(port_file) == 53456
    assert port_file.read_text(encoding="ascii") == "53456"


def test_choose_port_starts_when_the_port_file_is_a_folder(tmp_path, monkeypatch, caplog):
    from studio import __main__ as entry
    port_file = tmp_path / "last_port.txt"
    port_file.mkdir()
    monkeypatch.setattr(entry, "_free_port", lambda: 53456)
    with caplog.at_level(logging.WARNING, logger="studio"):
        assert entry.choose_port(port_file) == 53456
    assert "could not store the port" in caplog.text


@pytest.mark.parametrize("error", ["FileLocked", "DiskFull", "FileOperationFailed"])
def test_choose_port_starts_when_the_port_file_cannot_be_written(tmp_path, monkeypatch, caplog, error):
    from studio import __main__ as entry
    from studio import errors
    monkeypatch.setattr(entry, "_free_port", lambda: 53456)
    monkeypatch.setattr(entry, "atomic_write_bytes", lambda *a: (_ for _ in ()).throw(getattr(errors, error)("no")))
    with caplog.at_level(logging.WARNING, logger="studio"):
        assert entry.choose_port(tmp_path / "last_port.txt") == 53456
    assert "could not store the port" in caplog.text


@pytest.mark.parametrize("error", ["FileLocked", "DiskFull", "FileOperationFailed"])
def test_check_writable_turns_a_write_error_into_app_data_not_writable(tmp_path, monkeypatch, error):
    from studio import config, errors
    p = default_paths(tmp_path / "app", tmp_path / "data")
    config.ensure_dirs(p)
    monkeypatch.setattr(config, "atomic_write_bytes", lambda *a: (_ for _ in ()).throw(getattr(errors, error)("no")))
    with pytest.raises(errors.AppDataNotWritable):
        config.check_writable(p)


def _start_port(tmp_path, monkeypatch, argv):
    """Runs main up to create_app and answers the port it was given; nothing listens."""
    import os
    from studio import __main__ as entry
    seen = []

    def stop(paths, token, port, **kwargs):
        seen.append(port)
        raise RuntimeError("stop here")
    monkeypatch.setattr(entry, "create_app", stop)
    fds = []

    def fake_lock(path):
        fds.append(os.open(path, os.O_RDWR | os.O_CREAT))
        return fds[-1]
    monkeypatch.setattr(entry, "acquire_lock", fake_lock)
    try:
        with pytest.raises(SystemExit):
            entry.main(["--root", str(tmp_path / "app"), "--data-dir", str(tmp_path / "data"), *argv])
    finally:
        for fd in fds:
            os.close(fd)
    return seen[0]


def test_main_starts_on_the_stored_port_and_port_flag_overrides_it(tmp_path, monkeypatch, clean_loggers):
    from studio import __main__ as entry
    (tmp_path / "data").mkdir()
    port_file = default_paths(tmp_path / "app", tmp_path / "data").port_file
    assert port_file.parent == tmp_path / "data"
    port_file.write_text("54567", encoding="ascii")
    monkeypatch.setattr(entry, "_port_is_free", lambda p: True)
    assert _start_port(tmp_path, monkeypatch, []) == 54567
    assert _start_port(tmp_path, monkeypatch, ["--port", "55678"]) == 55678
    assert port_file.read_text(encoding="ascii") == "54567"  # --port is not remembered
