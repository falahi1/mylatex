"""When the app stops itself, and the clean-exit marker (user workflow design)."""
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Literal

from studio.config import AppPaths
from studio.files.atomic import atomic_write_bytes


class Lifecycle:
    """Tracks connected windows and in-flight work. Thread-safe: routes run in worker threads."""

    def __init__(self, grace_s: float = 60.0, clock: Callable[[], float] = time.monotonic):
        self.grace_s = grace_s
        self._clock = clock
        self._lock = threading.Lock()
        self._windows = 0
        self._ever_opened = False
        self._last_closed = 0.0
        self._work = 0
        self._agents = 0

    def agent_connected(self) -> None:
        """An agent session keeps the backend alive like a window does, even with no window open (spec 6.1)."""
        with self._lock:
            self._agents += 1
            self._ever_opened = True

    def agent_disconnected(self) -> None:
        with self._lock:
            self._agents = max(0, self._agents - 1)
            self._last_closed = self._clock()

    def window_opened(self) -> None:
        with self._lock:
            self._windows += 1
            self._ever_opened = True

    def window_closed(self) -> None:
        with self._lock:
            self._windows = max(0, self._windows - 1)
            self._last_closed = self._clock()

    @contextmanager
    def working(self) -> Iterator[None]:
        with self._lock:
            self._work += 1
        try:
            yield
        finally:
            with self._lock:
                self._work -= 1

    def should_exit(self, builds_busy: bool) -> bool:
        with self._lock:
            return (self._ever_opened and self._windows == 0 and self._agents == 0 and self._work == 0
                    and not builds_busy
                    and self._clock() - self._last_closed >= self.grace_s)


def read_previous_exit(paths: AppPaths, db_existed: bool) -> Literal["clean", "unclean", "first_run"]:
    if paths.marker_file.exists():
        return "unclean"
    return "clean" if db_existed else "first_run"


def write_marker(paths: AppPaths) -> None:
    atomic_write_bytes(paths.marker_file, b"running\n")


def clear_marker(paths: AppPaths) -> None:
    paths.marker_file.unlink(missing_ok=True)
