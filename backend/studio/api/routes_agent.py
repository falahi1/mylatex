"""Routes for AI-agent tools (spec 6.2): the agent token, never the session cookie."""
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Query, Request
from pydantic import BaseModel, Field, field_validator
from starlette.responses import Response

from studio.agent import changes as pending_changes
from studio.agent import tools
from studio.agent.auth import agent_router
from studio.agent.sessions import AgentSession
from studio.api.routes_builds import MAX_LOG_BYTES, _log_is_inside, build_output_dir, job_name_of
from studio.api.security import get_conn
from studio.build.profile import allowed_for
from studio.build.store import TERMINAL, get_build, get_problems, list_builds, snapshot_of
from studio.errors import FileOperationFailed, NotFound, ProjectMissing
from studio.projects.registry import Project, get_project

router = agent_router("/api/v1/agent")


class _NewSession(BaseModel):
    client_name: str | None = None
    cwd: str = Field(min_length=1)
    folder: str | None = Field(default=None, min_length=1)  # use_project's choice; None: the project of cwd

    @field_validator("cwd", "folder")
    @classmethod
    def _no_nul(cls, v: str | None, info) -> str | None:
        if v is not None and "\x00" in v:
            raise ValueError(f"{info.field_name} must not contain a NUL character")
        return v


def event_payload(session) -> dict:
    return {"project_id": session.project_id, "session_id": session.id,
            "label": session.label, "colour": session.colour}


@router.post("/sessions")
def open_session(body: _NewSession, request: Request, conn: Annotated[sqlite3.Connection, Depends(get_conn)]):
    state = request.app.state
    session = state.agent_sessions.register(body.client_name, body.cwd, conn, body.folder)
    try:
        project = get_project(conn, session.project_id)
        tools.snapshot_project(session, project, state.paths)  # what `changes` reports against
        state.hub.publish("agent.connected", event_payload(session))
    except BaseException:
        state.agent_sessions.close(session.id)  # never counted: its expiry must not count it gone
        raise
    state.lifecycle.agent_connected()
    return {"session_id": session.id, "project_id": session.project_id,
            "project_name": project.name,
            "label": session.label, "colour": session.colour}


@router.post("/sessions/{sid}/ping", status_code=204)
def ping_session(sid: str, request: Request):
    request.app.state.agent_sessions.ping(sid)
    return Response(status_code=204)


@router.delete("/sessions/{sid}", status_code=204)
def close_session(sid: str, request: Request):
    state = request.app.state
    session = state.agent_sessions.close(sid)
    if session is not None:  # a second close, or one after expiry, changes nothing
        state.lifecycle.agent_disconnected()
        state.hub.publish("agent.disconnected", event_payload(session))
    return Response(status_code=204)


@dataclass
class _Ctx:
    session: AgentSession
    project: Project


def _ctx(sid: str, request: Request, conn: Annotated[sqlite3.Connection, Depends(get_conn)]) -> _Ctx:
    """Every tool route acts on the project of its session."""
    session = request.app.state.agent_sessions.get(sid)
    project = get_project(conn, session.project_id)
    if project.missing:
        raise ProjectMissing("Project folder is missing", {"project_id": project.id})
    return _Ctx(session, project)


Ctx = Annotated[_Ctx, Depends(_ctx)]
Conn = Annotated[sqlite3.Connection, Depends(get_conn)]


@router.get("/{sid}/project")
def project_info(ctx: Ctx, request: Request, conn: Conn) -> dict:
    return {"text": tools.project_info(ctx.project, conn, request.app.state.paths)}


@router.get("/{sid}/read")
def read(ctx: Ctx, request: Request, path: str, start: Annotated[int, Query(ge=1)] = 1,
         end: Annotated[int | None, Query(ge=1)] = None) -> dict:
    state = request.app.state
    return {"text": tools.read_file(ctx.session, ctx.project, state.paths, state.live, path, start, end)}


@router.get("/{sid}/search")
def search(ctx: Ctx, request: Request, q: Annotated[str, Query(min_length=1, max_length=200)]) -> dict:
    return {"text": tools.search(ctx.project, request.app.state.paths, q)}


@router.get("/{sid}/changes")
def changes(ctx: Ctx, request: Request, since: Annotated[int | None, Query(ge=0)] = None) -> dict:
    text, cursor = tools.changes(ctx.session, ctx.project, request.app.state.paths, since)
    return {"text": text, "cursor": cursor}


class _Text(BaseModel):
    path: str = Field(min_length=1)
    reason: str = Field(max_length=500)

    @field_validator("*")
    @classmethod
    def _utf8(cls, v: str) -> str:
        try:
            v.encode("utf-8")  # a lone surrogate from JSON can't be stored or written
        except UnicodeEncodeError:
            raise ValueError("text must be valid Unicode") from None
        return v


class _Edit(_Text):
    old: str = Field(min_length=1)
    new: str


class _Create(_Text):
    text: str


@router.post("/{sid}/edit")
def edit(ctx: Ctx, body: _Edit, request: Request, conn: Conn) -> dict:
    state = request.app.state
    return pending_changes.apply_edit(conn, state.paths, state.live, state.hub, ctx.session, ctx.project,
                              body.path, body.old, body.new, body.reason)


@router.post("/{sid}/create")
def create(ctx: Ctx, body: _Create, request: Request, conn: Conn) -> dict:
    state = request.app.state
    return pending_changes.create_file(conn, state.paths, state.hub, ctx.session, ctx.project,
                               body.path, body.text, body.reason)


@router.get("/{sid}/pending")
def pending(ctx: Ctx, conn: Conn) -> dict:
    own = pending_changes.list_pending(conn, ctx.project.id, ctx.session.id)
    return {"text": pending_changes.pending_text(own)}


@router.get("/{sid}/problems")
def problems(ctx: Ctx, conn: Conn) -> dict:
    latest = list_builds(conn, ctx.project.id, 1)
    if not latest:
        return {"text": "No build yet."}
    return {"text": tools.problems_text(latest[0], get_problems(conn, latest[0].id))}


SAVE_TIMEOUT_S = 10.0  # how long a compile waits for the open windows to save
BUILD_WAIT_MARGIN_S = 30.0  # beyond the project's own time limit (queueing, parsing)
BUILD_POLL_S = 0.1
RESTRICTED_NOTE = "Built as Restricted; this project's own build settings were not used."
UNANSWERED_NOTE = "Some open windows didn't answer; their unsaved edits weren't included."


@router.post("/{sid}/compile")
def compile_project(ctx: Ctx, request: Request, conn: Conn) -> dict:
    """Spec 6.3: the open windows save as Compile does, then the build runs, always Restricted (spec 6.2)."""
    state = request.app.state
    project, session = ctx.project, ctx.session
    notes: list[str] = []
    asked = state.live.windows_for(project.id)
    if asked:
        answers = state.live.request(project.id, "save", {"project_id": project.id, "label": session.label},
                                     asked, SAVE_TIMEOUT_S)
        for answer in answers.values():
            if isinstance(answer.get("needs_decision"), str):
                return {"text": f"Waiting for the user: {answer['needs_decision']} needs a decision"}
            if isinstance(answer.get("save_failed"), str):
                return {"text": f"Not built: a window could not save ({' '.join(answer['save_failed'].split())[:300]})"}
        if len(answers) < len(asked):
            notes.append(UNANSWERED_NOTE)
    build_id = state.builds.request_build(project.id, None, None, trust_override="restricted")
    queued = get_build(conn, build_id)
    if queued is None:  # the project was forgotten at once
        return {"text": "The build was cancelled."}
    snap = snapshot_of(queued)  # the profile's time limit, as the build runs with it
    limit_s = snap.timeout_s + BUILD_WAIT_MARGIN_S
    _, dropped = allowed_for(snap.extra_args, "restricted")  # what the manager left out of this build
    deadline = time.monotonic() + limit_s
    while True:
        build = get_build(conn, build_id)
        if build is None or build.status in TERMINAL:
            break
        if time.monotonic() >= deadline:
            return {"text": f"Still building after {limit_s:.0f} s. Use problems later for the result."}
        time.sleep(BUILD_POLL_S)
    if build is None:
        return {"text": "The build was cancelled."}
    if dropped:
        notes.append(f"Left out for this build: {', '.join(dropped)} (not allowed in agent builds)")
    if project.trust != "restricted":
        notes.append(RESTRICTED_NOTE)
    return {"text": tools.compile_reply(build, get_problems(conn, build_id), tuple(notes))}


@router.get("/{sid}/log")
def log(ctx: Ctx, request: Request, conn: Conn,
        around: Annotated[str, Query(pattern=r"^(tail|\d{1,9})$")] = "tail") -> dict:
    latest = list_builds(conn, ctx.project.id, 1)
    if not latest:
        return {"text": "No build yet."}
    b = latest[0]
    out_dir = build_output_dir(conn, request, ctx.project, b)
    path = out_dir / f"{job_name_of(b)}.log"
    if not _log_is_inside(path, out_dir):
        raise NotFound("No log for this build", {"build_id": b.id})
    try:
        data, first_line = _read_log(path, around == "tail")
    except OSError as e:
        raise FileOperationFailed("The log could not be read", {"build_id": b.id}) from e
    return {"text": tools.log_window(path.name, data.decode("utf-8", errors="replace"), around, first_line)}


def _read_log(path: Path, tail: bool) -> tuple[bytes, int]:
    """(log bytes, number of the first line in them). A tail of a log over MAX_LOG_BYTES reads its end, whole
    lines only; the lines before it are counted, not kept."""
    with open(path, "rb") as f:
        size = f.seek(0, 2)
        if not tail or size <= MAX_LOG_BYTES:
            f.seek(0)
            return f.read(MAX_LOG_BYTES), 1
        skipped = size - MAX_LOG_BYTES
        f.seek(0)
        newlines = 0
        while skipped > 0:
            chunk = f.read(min(1 << 20, skipped))
            newlines += chunk.count(b"\n")
            skipped -= len(chunk)
        data = f.read()
    cut = data.find(b"\n") + 1  # drop the partial first line; it holds one newline, counted here
    return data[cut:], newlines + 2 if cut else newlines + 1
