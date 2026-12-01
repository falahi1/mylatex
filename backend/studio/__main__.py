import argparse
import logging
import secrets
import socket
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

import uvicorn

from studio.api.app import create_app
from studio.config import check_writable, default_data_dir, default_paths, ensure_dirs
from studio.errors import AppDataNotWritable, StudioError
from studio.files.atomic import atomic_write_bytes
from studio.instance import INSTANCE_WAIT_S, acquire_lock, open_window, probe, read_instance, window_url

BIND_HOST = "127.0.0.1"
LOG_MAX_BYTES = 1024 * 1024
LOG_BACKUPS = 3
GRACEFUL_SHUTDOWN_S = 15
OPEN_WAIT_S = 30.0  # how long to wait for the server to accept connections before giving up on the window
REPO_ROOT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((BIND_HOST, 0))
        return s.getsockname()[1]


def _port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((BIND_HOST, port))
        except OSError:
            return False
    return True


def choose_port(port_file: Path) -> int:
    """The last run's port when it is free, so a window left open reconnects after a restart; else a free port.
    The choice is stored for the next start."""
    try:
        last = int(port_file.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        last = 0
    port = last if 0 < last < 65536 and _port_is_free(last) else _free_port()
    try:
        atomic_write_bytes(port_file, str(port).encode("ascii"))
    except (OSError, StudioError):  # atomic_write_bytes raises FileLocked, DiskFull, ...
        logging.getLogger("studio").warning("could not store the port for the next start")
    return port


def _setup_logging(log_file: Path) -> None:
    # Messages must never carry file contents or the launch token (spec C.8).
    handler = RotatingFileHandler(log_file, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    for name in ("studio", "uvicorn"):
        lg = logging.getLogger(name)
        lg.setLevel(logging.INFO if name == "studio" else logging.WARNING)
        lg.addHandler(handler)


def uvicorn_kwargs(port: int) -> dict:
    # No reload: reload mode selects a loop that cannot start subprocesses (spec C.4).
    # log_config=None keeps our file handler: uvicorn's default config would replace it.
    # Level WARNING keeps access lines (which contain ?token=) out of the log.
    # timeout_graceful_shutdown: must outlast BuildManager.stop (10 s), which the lifespan runs after
    # uvicorn has waited for open requests; without it a stuck route holds the shutdown for ever.
    return dict(host=BIND_HOST, port=port, log_level="warning", loop="asyncio", log_config=None,
                timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="studio")
    # Hidden, for tests and the source-folder run: the program folder, only read for the notices about the
    # data and Compiled PDFs folders earlier versions kept there. Builds go to the app data (config.build_root).
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help=argparse.SUPPRESS)
    parser.add_argument("--data-dir", type=Path, default=None,
                        help="app data folder (default %%LOCALAPPDATA%%\\LocalLaTeXStudio)")
    parser.add_argument("--port", type=int, default=0, help="0: the last run's port if free, else a free port")
    parser.add_argument("--open", action="store_true", help="GUI mode: report failures in a message box")
    parser.add_argument("--folder", default=None, help="with --open: the folder the window opens as a project")
    args = parser.parse_args(argv)

    data_dir = args.data_dir if args.data_dir is not None else default_data_dir()
    paths = default_paths(args.root.resolve(), data_dir.resolve())
    try:
        ensure_dirs(paths)
        check_writable(paths)
    except (OSError, AppDataNotWritable):
        text = f"MyLaTeX cannot write its data folder: {paths.data}"
        print(text, file=sys.stderr, flush=True)
        if args.open:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "MyLaTeX", 0x10)
        sys.exit(2)
    lock_fd = acquire_lock(paths.lock_file)  # held until the process exits
    if lock_fd is None:
        lock_fd = _attach_to_running(paths, args.open, args.folder)  # does not touch the database
        if lock_fd is None:
            return
    _setup_logging(paths.logs / "studio.log")
    port = args.port or choose_port(paths.port_file)
    token = secrets.token_urlsafe(32)
    holder: list[uvicorn.Server] = []  # the app is built before the server that it asks to stop
    try:
        app = create_app(paths, token, port, request_exit=lambda: setattr(holder[0], "should_exit", True))
        logging.getLogger("studio").info("starting on %s:%d", BIND_HOST, port)
        url = window_url(port, token, args.folder)
        print(f"MyLaTeX: {url}", flush=True)
        server = uvicorn.Server(uvicorn.Config(app, **uvicorn_kwargs(port)))
        holder.append(server)
        if args.open:
            threading.Thread(target=_open_when_started, args=(server, url), daemon=True).start()
        server.run()
    except Exception:
        # Under pythonw there is no console: the log and the message box are the only trace.
        logging.getLogger("studio").exception("the backend failed")
        text = f"MyLaTeX stopped because of an error. Details are in {paths.logs / 'studio.log'}"
        print(text, file=sys.stderr, flush=True)
        if args.open:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "MyLaTeX", 0x10)
        sys.exit(4)


def _open_when_started(server: uvicorn.Server, url: str) -> None:
    deadline = time.monotonic() + OPEN_WAIT_S
    while not server.started:
        if time.monotonic() > deadline:
            return
        time.sleep(0.1)
    open_window(url)


def _attach_to_running(paths, open_it: bool, folder: str | None = None) -> int | None:
    """Another process owns the lock: report its URL (opening a window on request) and return None.
    If that process exits meanwhile and the lock becomes free, return the lock fd to start normally."""
    deadline = time.monotonic() + INSTANCE_WAIT_S
    while True:
        info = read_instance(paths.instance_file)
        if info is not None and probe(info):
            url = window_url(info.port, info.token, folder)
            print(f"MyLaTeX: {url}", flush=True)
            if open_it:
                open_window(url)
            return None
        lock_fd = acquire_lock(paths.lock_file)  # the old instance may have finished shutting down
        if lock_fd is not None:
            return lock_fd
        if time.monotonic() > deadline:
            break
        time.sleep(0.2)
    text = "MyLaTeX is already starting or running but did not answer."
    print(text, file=sys.stderr, flush=True)
    if open_it:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "MyLaTeX", 0x10)
    sys.exit(3)


if __name__ == "__main__":
    main(sys.argv[1:])
