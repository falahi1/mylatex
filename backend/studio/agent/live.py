"""What the open browser windows are doing, and a way to ask them something (Plan 5b).

A window announces the project it shows, its active tab and its other open tabs; it is dropped when its last event
socket closes, or (with no socket open) after WINDOW_TTL_S without an announcement. `request` publishes `agent.<kind>_request` and waits for the windows' answers. Thread-safe:
routes run in worker threads."""
import os
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

WINDOW_TTL_S = 60.0


@dataclass
class _Window:
    project_id: str
    path: str | None  # the active tab
    open_keys: frozenset[str]  # every open tab, active included (normcased)
    seen: float


@dataclass
class _Pending:
    expected: frozenset[str]
    answers: dict[str, dict]
    done: threading.Event


def _key(path: str) -> str:
    return os.path.normcase(path)


class LiveWindows:
    def __init__(self, hub, clock: Callable[[], float] = time.monotonic):
        self._hub = hub
        self._clock = clock
        self._lock = threading.Lock()
        self._windows: dict[str, _Window] = {}
        self._pending: dict[str, _Pending] = {}
        self._sockets: dict[str, int] = {}  # open event sockets per window

    def _sweep(self) -> None:  # caller holds the lock
        """The timer only applies to a window without an open socket: a minimised window's timers run about once
        a minute, so its announcements can be late while its socket says it is there."""
        now = self._clock()
        for wid in [w for w, v in self._windows.items()
                    if now - v.seen >= WINDOW_TTL_S and self._sockets.get(w, 0) <= 0]:
            del self._windows[wid]

    def announce(self, window_id: str, project_id: str, path: str | None, open_paths: tuple[str, ...] = ()) -> None:
        keys = frozenset(_key(p) for p in (*open_paths, *([path] if path is not None else [])))
        with self._lock:
            self._sweep()
            self._windows[window_id] = _Window(project_id, path, keys, self._clock())

    def drop(self, window_id: str, project_id: str | None = None) -> None:
        """Forget the window; with `project_id`, only while it still shows that project (a window that has
        moved on to another project keeps its newer entry)."""
        with self._lock:
            w = self._windows.get(window_id)
            if w is not None and (project_id is None or w.project_id == project_id):
                del self._windows[window_id]

    def socket_opened(self, window_id: str) -> None:
        with self._lock:
            self._sockets[window_id] = self._sockets.get(window_id, 0) + 1

    def socket_closed(self, window_id: str) -> None:
        """The window goes with its last socket: a reload opens the new one before the old one closes."""
        with self._lock:
            left = self._sockets.get(window_id, 0) - 1
            if left > 0:
                self._sockets[window_id] = left
                return
            self._sockets.pop(window_id, None)
            self._windows.pop(window_id, None)

    def windows_for(self, project_id: str) -> list[str]:
        with self._lock:
            self._sweep()
            return [w for w, v in self._windows.items() if v.project_id == project_id]

    def most_recent_window(self, project_id: str, path: str) -> str | None:
        """The latest window whose active tab is this path, else the latest window that has it open in a
        background tab; None when no window has it open."""
        key = _key(path)
        with self._lock:
            self._sweep()
            here = [(w, v) for w, v in self._windows.items() if v.project_id == project_id]
            active = [(v.seen, w) for w, v in here if v.path is not None and _key(v.path) == key]
            background = [(v.seen, w) for w, v in here if key in v.open_keys]
        named = active or background
        return max(named)[1] if named else None

    def request(self, project_id: str, kind: str, payload: dict, window_ids: list[str],
                timeout_s: float) -> dict[str, dict]:
        """Ask the windows and return the answers that arrived by the timeout, by window id."""
        request_id = uuid.uuid4().hex
        if not window_ids:
            return {}
        pending = _Pending(frozenset(window_ids), {}, threading.Event())
        with self._lock:
            self._pending[request_id] = pending
        try:
            self._hub.publish(f"agent.{kind}_request",
                              {**payload, "request_id": request_id, "window_ids": list(window_ids)})
            pending.done.wait(timeout_s)
        finally:
            with self._lock:
                self._pending.pop(request_id, None)
        return dict(pending.answers)

    def answer(self, request_id: str, window_id: str, data: dict) -> bool:
        """False when nothing takes this answer: late, unknown, from a window not asked, or a second answer from
        the same window id (two tabs share one) when the first was already taken. A later `applied: true`
        replaces an earlier answer that wasn't; otherwise the first answer stands."""
        with self._lock:
            pending = self._pending.get(request_id)
            if pending is None or window_id not in pending.expected:
                return False
            earlier = pending.answers.get(window_id)
            if earlier is not None and (earlier.get("applied") is True or data.get("applied") is not True):
                return False
            pending.answers[window_id] = data
            if len(pending.answers) == len(pending.expected):
                pending.done.set()
            return True
