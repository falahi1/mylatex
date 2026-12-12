"""A real `python -m studio` process for end-to-end tests: start it, sign a client in, kill it.

Every wait is bounded, so a regression fails the test instead of hanging it.
"""
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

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
