"""Browser-session routes the agent bridge relies on: windows say what they show and answer the agent's
requests (Plan 5b). The session cookie applies, not the agent token."""
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Query, Request
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse, Response

from studio.agent import changes
from studio.api.security import api_router, get_conn
from studio.files.pathguard import canonical_rel
from studio.projects.registry import get_project

router = api_router("/api/v1/agent-ui")

_Id = Annotated[str, PathParam(min_length=1, max_length=64)]


class _Active(BaseModel):
    project_id: str
    path: str | None = None  # the active tab
    open_paths: list[str] = Field(default_factory=list, max_length=1000)  # every open tab


class _Answer(BaseModel):
    model_config = ConfigDict(extra="allow")  # what else an answer carries depends on the request kind
    window_id: str


@router.post("/windows/{window_id}/active", status_code=204)
def window_active(window_id: _Id, body: _Active, request: Request,
                  conn: Annotated[sqlite3.Connection, Depends(get_conn)]) -> Response:
    project = get_project(conn, body.project_id)
    root = Path(project.path)
    path = None if body.path is None else canonical_rel(root, body.path)
    open_paths = tuple(canonical_rel(root, p) for p in body.open_paths)
    request.app.state.live.announce(window_id, project.id, path, open_paths)
    return Response(status_code=204)


@router.delete("/windows/{window_id}", status_code=204)
def window_left(window_id: _Id, project_id: Annotated[str, Query(min_length=1, max_length=64)],
                request: Request) -> Response:
    """The window left the project: its files are no longer open there."""
    request.app.state.live.drop(window_id, project_id)
    return Response(status_code=204)


@router.post("/requests/{request_id}/answer", status_code=204)
def request_answer(request_id: _Id, body: _Answer, request: Request) -> Response:
    # 409 when nothing took the answer (too late, unknown, or another tab of the same window answered first):
    # a window that applied an edit then takes it back, as nothing records it.
    if not request.app.state.live.answer(request_id, body.window_id, body.model_dump(exclude={"window_id"})):
        return JSONResponse({"accepted": False}, status_code=409)
    return Response(status_code=204)


# ---------------------------------------------------------------- pending agent changes (spec 6.5)

Conn = Annotated[sqlite3.Connection, Depends(get_conn)]


@router.get("/{project_id}/changes")
def pending_changes(project_id: _Id, conn: Conn) -> list[dict]:
    get_project(conn, project_id)  # 404 for an unknown project
    return [asdict(c) for c in changes.list_pending(conn, project_id)]


@router.post("/changes/{change_id}/keep")
def keep_change(change_id: _Id, request: Request, conn: Conn) -> dict:
    return {"state": changes.keep(conn, request.app.state.hub, change_id).state}


@router.post("/changes/{change_id}/undo")
def undo_change(change_id: _Id, request: Request, conn: Conn) -> dict:
    state = request.app.state
    return {"state": changes.undo(conn, state.paths, state.live, state.hub, change_id).state}


@router.post("/{project_id}/keep-all")
def keep_all(project_id: _Id, request: Request, conn: Conn) -> dict:
    get_project(conn, project_id)
    return {"kept": changes.keep_all(conn, request.app.state.hub, project_id)}


@router.post("/{project_id}/undo-all")
def undo_all(project_id: _Id, request: Request, conn: Conn) -> dict:
    state = request.app.state
    undone, skipped = changes.undo_all(conn, state.paths, state.live, state.hub, project_id)
    return {"undone": undone, "skipped": skipped}
