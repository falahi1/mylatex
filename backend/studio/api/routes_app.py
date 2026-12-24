"""App-level routes: status for the window, Quit."""
import hashlib
import os
import re
from dataclasses import asdict
from pathlib import Path

from fastapi import Depends, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError
from starlette.background import BackgroundTask
from starlette.responses import Response

import studio
from studio.api.security import api_router, get_conn
from studio.dialogs import cancel_dialog, pick_folder
from studio.api.routes_files import DraftOut
from studio.errors import FileTooLarge, NotFound, StudioError
from studio.files import movenote
from studio.files.atomic import atomic_write_bytes
from studio.files.drafts import all_drafts, clear_draft, list_drafts
from studio.session import SESSION_MAX_BYTES, Session, load_session, save_session

router = api_router("/api/v1")

def app_version() -> str:
    return studio.__version__  # package metadata, or pyproject.toml when run from source


def _open_path(path: Path) -> None:
    os.startfile(path)  # Windows only; tests replace this


def ui_build(frontend_dir: Path) -> str | None:
    """A short hash of the built index.html (its asset names change with every build), None when there is none."""
    try:
        data = (frontend_dir / "index.html").read_bytes()
    except OSError:
        return None
    if b"</html>" not in data:
        return None  # empty or half written: a build in progress is not a new interface yet
    return hashlib.sha256(data).hexdigest()[:12]


@router.get("/app/status")
def app_status(request: Request) -> dict:
    state = request.app.state
    return {"previous_exit": state.previous_exit, "notices": state.notices, "data_dir": str(state.paths.data),
            "version": app_version(), "ui_build": ui_build(state.frontend_dir),
            "build_root_reason": state.paths.build_root_reason}


@router.post("/app/open-log", status_code=204)
def open_log(request: Request) -> Response:
    log = request.app.state.paths.logs / "studio.log"
    if not log.is_file():
        raise NotFound("There is no log yet", {"path": str(log)})
    _open_path(log)  # opens with the default program for .log files
    return Response(status_code=204)


@router.post("/app/open-data-dir", status_code=204)
def open_data_dir(request: Request) -> Response:
    _open_path(request.app.state.paths.data)
    return Response(status_code=204)


@router.post("/app/open-old-data-dir", status_code=204)
def open_old_data_dir(request: Request) -> Response:
    """Opens the folder named by the start-up notice, never a path the client sends."""
    notice = next((n for n in request.app.state.notices if n["code"] == "old_data_folder"), None)
    if notice is None:
        raise NotFound("There is no old data folder notice")
    old = Path(notice["detail"]["path"])
    gone = NotFound("The old data folder no longer exists.", {"path": str(old)})
    if not old.is_dir():  # moved or deleted after start-up
        raise gone
    try:
        _open_path(old)
    except OSError:
        raise gone from None
    return Response(status_code=204)


OLD_OUTPUT_DISMISSED = "old-output-notice-dismissed"  # in the data folder: the notice is not shown again


@router.post("/app/open-old-output-dir", status_code=204)
def open_old_output_dir(request: Request) -> Response:
    """Opens the folder of earlier PDFs named by the start-up notice, never a path the client sends."""
    notice = next((n for n in request.app.state.notices if n["code"] == "old_output_folder"), None)
    if notice is None:
        raise NotFound("There is no notice about earlier PDFs")
    old = Path(notice["detail"]["path"])
    gone = NotFound("The folder of earlier PDFs no longer exists.", {"path": str(old)})
    if not old.is_dir():  # moved or deleted after start-up
        raise gone
    try:
        _open_path(old)
    except OSError:
        raise gone from None
    return Response(status_code=204)


@router.post("/app/dismiss-old-output-folder", status_code=204)
def dismiss_old_output_folder(request: Request) -> Response:
    """Spec 5.2: the notice about earlier PDFs shows until it is dismissed once: from now on, not only from the
    next start."""
    state = request.app.state
    state.notices = [n for n in state.notices if n["code"] != "old_output_folder"]
    try:
        atomic_write_bytes(request.app.state.paths.data / OLD_OUTPUT_DISMISSED, b"")
    except (OSError, StudioError):
        pass  # the notice comes back at the next start: no harm
    return Response(status_code=204)


@router.post("/app/dismiss-unfinished-move", status_code=204)
def dismiss_unfinished_move(request: Request) -> Response:
    """Forgets only the moves the notice names: the note of a move running now stays."""
    state = request.app.state
    for notice in (n for n in state.notices if n["code"] == "unfinished_move"):
        for move in notice["detail"]["moves"]:
            movenote.drop(state.paths, move["id"])
    state.notices = [n for n in state.notices if n["code"] != "unfinished_move"]
    return Response(status_code=204)


@router.post("/app/quit", status_code=202)
def app_quit(request: Request) -> Response:
    # Background task: the 202 is sent before the server is asked to stop.
    request_exit = request.app.state.request_exit
    return Response(status_code=202, background=BackgroundTask(request_exit) if request_exit else None)


@router.get("/session")
def get_session(request: Request) -> dict:
    s = load_session(request.app.state.paths)
    return {"session": s.model_dump() if s else None}


@router.put("/session", status_code=204)
async def put_session(request: Request) -> Response:
    too_large = FileTooLarge("Session is too large", {"max_bytes": SESSION_MAX_BYTES})
    if int(request.headers.get("content-length") or 0) > SESSION_MAX_BYTES:
        raise too_large
    body = await request.body()
    if len(body) > SESSION_MAX_BYTES:
        raise too_large
    try:
        session = Session.model_validate_json(body)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc
    save_session(request.app.state.paths, session)
    return Response(status_code=204)


class FolderDialogBody(BaseModel):
    initial: str | None = None
    title: str = "Choose a folder"


@router.post("/dialog/folder")
def dialog_folder(body: FolderDialogBody) -> dict:
    return {"path": pick_folder(body.initial, body.title)}


@router.post("/dialog/folder/cancel", status_code=204)
def dialog_folder_cancel() -> Response:
    """Closes whichever dialog is open (folder or Save as; its request answers null), e.g. when the window closes."""
    cancel_dialog()
    return Response(status_code=204)


@router.get("/drafts")
def drafts_overview(request: Request, conn=Depends(get_conn)) -> list[dict]:
    return [asdict(d) for d in all_drafts(conn, request.app.state.paths)]


# Project ids are uuid4().hex. Anything else is not a draft folder name, so it never reaches the file system.
_PROJECT_ID = re.compile(r"[0-9a-f]{32}")


def _drafts_of(request: Request, id: str):
    """The stored drafts of any draft folder: a project, one whose folder is gone, or an orphan."""
    found = list_drafts(request.app.state.paths, id) if _PROJECT_ID.fullmatch(id) else []
    if not found:
        raise NotFound("No drafts for this project")
    return found


@router.get("/drafts/{id}")
def drafts_of(id: str, request: Request) -> list[DraftOut]:
    return [DraftOut(path=d.rel_path, content=d.content, base_hash=d.base_hash, encoding=d.encoding,  # type: ignore[arg-type]
                     eol=d.eol, saved_at=d.saved_at)  # type: ignore[arg-type]
            for d in _drafts_of(request, id)]


@router.delete("/drafts/{id}", status_code=204)
def discard_draft(id: str, path: str, request: Request) -> Response:
    # `path` only selects among the stored drafts; the file name comes from the stored rel_path.
    match = next((d for d in _drafts_of(request, id) if d.rel_path == path), None)
    if match is None:
        raise NotFound("No such draft")
    clear_draft(request.app.state.paths, id, match.rel_path)
    return Response(status_code=204)
