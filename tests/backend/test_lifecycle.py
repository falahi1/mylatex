import time

from fastapi.testclient import TestClient

from studio.api.app import create_app
from studio.lifecycle import Lifecycle, read_previous_exit, write_marker


def test_no_exit_before_any_window():
    t = [0.0]; lc = Lifecycle(60, clock=lambda: t[0]); t[0] = 1000
    assert not lc.should_exit(False)


def test_exit_after_grace_since_last_window_closed():
    t = [0.0]; lc = Lifecycle(60, clock=lambda: t[0])
    lc.window_opened(); lc.window_closed(); t[0] = 59.9
    assert not lc.should_exit(False)
    t[0] = 60.0
    assert lc.should_exit(False)


def test_reopened_window_resets_and_builds_or_work_block_exit():
    t = [0.0]; lc = Lifecycle(60, clock=lambda: t[0])
    lc.window_opened(); lc.window_closed(); t[0] = 100
    assert not lc.should_exit(True)
    with lc.working():
        assert not lc.should_exit(False)
    lc.window_opened(); assert not lc.should_exit(False)


def test_previous_exit_states(paths):
    assert read_previous_exit(paths, db_existed=False) == "first_run"
    assert read_previous_exit(paths, db_existed=True) == "clean"
    write_marker(paths); assert read_previous_exit(paths, db_existed=True) == "unclean"


def test_marker_cleared_on_graceful_shutdown(paths):
    app = create_app(paths, "T0KEN", 8765, check_tex_on_start=False)
    with TestClient(app, base_url="http://127.0.0.1:8765"):
        assert paths.marker_file.exists()
    assert not paths.marker_file.exists()


def test_unclean_exit_reported_after_leftover_marker(paths):
    write_marker(paths)
    app = create_app(paths, "T0KEN", 8765, check_tex_on_start=False)
    assert app.state.previous_exit == "unclean"


def test_watchdog_requests_exit_once_after_last_window_closes(paths):
    called = []
    app = create_app(paths, "T0KEN", 8765, request_exit=lambda: called.append(1), idle_grace_s=0.0,
                     check_tex_on_start=False)
    with TestClient(app, base_url="http://127.0.0.1:8765"):
        app.state.lifecycle.window_opened(); app.state.lifecycle.window_closed()
        deadline = time.monotonic() + 5
        while not called and time.monotonic() < deadline:
            time.sleep(0.05)
        time.sleep(1.3)  # a second tick must not call again
    assert called == [1]


def _wait(cond, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not cond() and time.monotonic() < deadline:
        time.sleep(0.02)
    return cond()


def test_websocket_connection_counts_as_a_window(paths):
    app = create_app(paths, "T0KEN", 8765, idle_grace_s=0.0, check_tex_on_start=False)
    lc = app.state.lifecycle
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        c.get("/?token=T0KEN")
        assert not lc.should_exit(False)  # no window has connected yet
        with c.websocket_connect("ws://127.0.0.1:8765/ws", headers={"origin": "http://127.0.0.1:8765"}):
            assert _wait(lambda: lc._windows == 1)
            assert not lc.should_exit(False)
        assert _wait(lambda: lc._windows == 0)
        assert lc.should_exit(False)
