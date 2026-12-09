"""Agent sessions: one per connected AI-agent tool, matched to a registered project by its working folder."""
import os
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from studio.errors import NotFound
from studio.projects.overlap import norm, overlaps

EXPIRY_S = 30.0  # without a ping; the bridge pings every 10 s
MAX_LABEL = 40  # characters of an unknown client's name shown in the interface
NOT_A_PROJECT = "This folder isn't a MyLaTeX project. Run `mylatex` in it first."
PICK_A_PROJECT = ("This folder isn't a MyLaTeX project, but it holds these projects:\n{}\n"
                  "Call use_project with the one the user is working on.")
NOT_REACHABLE = "That folder isn't a MyLaTeX project in this session's folder."

# (substring of the lowercased client name, label, colour token); first match wins
_KNOWN = (("claude", "Claude", "agent-claude"), ("codex", "Codex", "agent-codex"),
          ("gemini", "Gemini", "agent-gemini"))


def label_and_colour(client_name: str | None) -> tuple[str, str]:
    name = "".join(c for c in (client_name or "") if c.isprintable()).strip()  # no control characters
    if name.lower() == "mcp":  # the MCP SDK's default client name: it says nothing about the agent
        name = ""
    for needle, label, colour in _KNOWN:
        if needle in name.lower():
            return label, colour
    return (name[:MAX_LABEL], "agent-other") if name else ("AI agent", "agent-other")


@dataclass
class AgentSession:
    id: str
    project_id: str
    label: str
    colour: str
    client_name: str | None
    last_seen: float
    # What `changes` reports against: the live text of each file this session last saw (see tools.py).
    snapshots: dict[str, str] = field(default_factory=dict)
    cursor: int = 0


class AgentSessions:
    """Thread-safe: routes run in worker threads, the expiry sweep in the event loop's thread."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions: dict[str, AgentSession] = {}

    def register(self, client_name: str | None, cwd: str, conn: sqlite3.Connection,
                 folder: str | None = None) -> AgentSession:
        """The session of the project that holds `folder` (default: cwd). Only a project that holds cwd or lies
        inside it can be reached, never one beside the folder the agent started in. Raises NotFound otherwise."""
        here = norm(cwd)
        target = here if folder is None else norm(folder)
        reachable = [r for r in conn.execute("SELECT id, path FROM projects") if overlaps(here, r["path"])]
        row = next((r for r in reachable if target.is_relative_to(norm(r["path"]))), None)
        if row is None:
            below = sorted(os.path.relpath(r["path"], here) for r in reachable
                           if norm(r["path"]) != here and norm(r["path"]).is_relative_to(here))
            listed = "\n".join(f"- {p}" for p in below)
            if folder is None:
                raise NotFound(PICK_A_PROJECT.format(listed) if below else NOT_A_PROJECT, {"cwd": cwd})
            raise NotFound(f"{NOT_REACHABLE} Projects here:\n{listed}" if below else NOT_REACHABLE,
                           {"cwd": cwd, "folder": folder})
        label, colour = label_and_colour(client_name)
        session = AgentSession(uuid.uuid4().hex, row["id"], label, colour, client_name, self._clock())
        with self._lock:
            self._sessions[session.id] = session
        return session

    def ping(self, sid: str) -> None:
        with self._lock:
            session = self._sessions.get(sid)
            now = self._clock()
            if session is None or now - session.last_seen >= EXPIRY_S:
                raise NotFound("This agent session has ended")
            session.last_seen = now

    def get(self, sid: str) -> AgentSession:
        """The live session; raises NotFound when it is unknown, closed or expired."""
        with self._lock:
            session = self._sessions.get(sid)
            if session is None or self._clock() - session.last_seen >= EXPIRY_S:
                raise NotFound("This agent session has ended")
            return session

    def close(self, sid: str) -> AgentSession | None:
        """The session that was closed, or None when it was already gone."""
        with self._lock:
            return self._sessions.pop(sid, None)

    def expire_sessions(self, now: float | None = None) -> list[AgentSession]:
        with self._lock:
            now = self._clock() if now is None else now
            gone = [s for s in self._sessions.values() if now - s.last_seen >= EXPIRY_S]
            for s in gone:
                del self._sessions[s.id]
        return gone

    def expire(self, now: float) -> list[str]:
        return [s.id for s in self.expire_sessions(now)]

    def active(self, project_id: str) -> list[AgentSession]:
        with self._lock:
            return [s for s in self._sessions.values() if s.project_id == project_id]
