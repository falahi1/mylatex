"""Single-instance support: lock file, instance.json, probing a running backend, opening the app window."""
import json
import msvcrt
import os
import subprocess
import sys
import urllib.error
import urllib.request
import webbrowser
from urllib.parse import quote
import winreg
from dataclasses import dataclass
from pathlib import Path

from studio.files.atomic import atomic_write_bytes

INSTANCE_WAIT_S = 10.0
_EDGE_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"


@dataclass(frozen=True)
class InstanceInfo:
    port: int
    token: str
    pid: int


def acquire_lock(lock_file: Path) -> int | None:
    """Take an exclusive lock on the first byte; the fd must stay open for the life of the process."""
    fd = os.open(lock_file, os.O_RDWR | os.O_CREAT)
    try:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    except OSError:
        os.close(fd)
        return None
    return fd


def write_instance(instance_file: Path, port: int, token: str, pid: int) -> None:
    data = json.dumps({"port": port, "token": token, "pid": pid}).encode("utf-8")
    atomic_write_bytes(instance_file, data)


def read_instance(instance_file: Path) -> InstanceInfo | None:
    try:
        raw = json.loads(Path(instance_file).read_text(encoding="utf-8"))
        port, token, pid = raw["port"], raw["token"], raw["pid"]
        if not (isinstance(port, int) and isinstance(token, str) and isinstance(pid, int)):
            return None
        return InstanceInfo(port, token, pid)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def window_url(port: int, token: str, folder: str | None) -> str:
    """The launch URL; with a folder, the window opens it as a project (`open` is percent-encoded UTF-8)."""
    url = f"http://127.0.0.1:{port}/?token={token}"
    return f"{url}&open={quote(folder, safe='')}" if folder else url


def start_backend(folder: str | None, window: bool = True) -> None:
    """Start the backend in the background, with no console, detached from the caller; it opens the window on
    folder (or attaches to a backend that is still starting). Returns at once.

    window=False (the agent bridge): no window, and the backend leaves the caller's job object when the job
    allows it, so it outlives an MCP client that kills the bridge's process tree."""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    args = [str(pythonw), "-m", "studio"] + (["--open", "--folder", folder] if window else [])
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP

    def spawn(creationflags: int) -> None:
        subprocess.Popen(args, creationflags=creationflags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True)
    if window:
        spawn(flags)
        return
    try:
        spawn(flags | subprocess.CREATE_BREAKAWAY_FROM_JOB)
    except PermissionError:  # a job without JOB_OBJECT_LIMIT_BREAKAWAY_OK refuses the breakaway
        spawn(flags)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def probe(info: InstanceInfo, timeout_s: float = 2.0) -> bool:
    """True only if the launch URL answers 303 (the token redirect), i.e. our backend is serving."""
    # ProxyHandler({}): a system proxy must never intercept the loopback probe.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    try:
        opener.open(f"http://127.0.0.1:{info.port}/?token={info.token}", timeout=timeout_s).close()
    except urllib.error.HTTPError as e:
        return e.code == 303
    except (OSError, ValueError):
        return False
    return False


def find_edge() -> str | None:
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _EDGE_KEY) as key:
            value, _ = winreg.QueryValueEx(key, "")
            if value and Path(value).is_file():
                return str(value)
    except OSError:
        pass
    for var in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(var)
        if base:
            candidate = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if candidate.is_file():
                return str(candidate)
    return None


def open_window(url: str) -> None:
    edge = find_edge()
    if edge:
        subprocess.Popen([edge, f"--app={url}"])
    else:
        webbrowser.open(url)
