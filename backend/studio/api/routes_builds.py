"""Build, log, PDF, output and TeX routes (spec F.2). Handlers only translate HTTP to service calls.

Routes are plain `def` so they run in the thread pool: tex_status takes seconds and the install and
refresh operations up to 300 s, and none of them may block the event loop or the WebSocket.
"""
import os
import re
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from fastapi import Depends, Query, Request
from pydantic import BaseModel
from starlette.responses import FileResponse, PlainTextResponse, Response

from studio.api.routes_projects import live_project
from studio.api.security import api_router, get_conn
from studio.build import cache
from studio.build.outputs import clean_project_output, output_dir_for
from studio.config import usable_build_folder
from studio.diagnostics.explain import actions_for, explain
from studio.build.store import BuildRow, get_build, get_problems, list_builds, snapshot_of, synctex_path_for
from studio.build.synctex import SyncTex, SyncTexUnreadable
from studio import dialogs
from studio.errors import (BuildNotFound, FileLocked, FileOperationFailed, NoPdf, NoSynctex, NotFound, NotInPdf,
                           OutputNotOwned, PackageFileNotAllowed, PathOutsideProject, StudioError)
from studio.files.atomic import atomic_write_bytes
from studio.projects.registry import Project, get_project
from studio.projects.settings import resolve_settings
from studio.tex.env import TexStatus, install_for_file, refresh_package_database, tex_status

router = api_router("/api/v1")

Live = Annotated[Project, Depends(live_project)]

MAX_LOG_BYTES = 20 * 1024 * 1024
# Build output is untrusted: no script or embedding may run on the app's origin.
_SANDBOX_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "sandbox; default-src 'none'",
}
_PDF_HEADERS = {**_SANDBOX_HEADERS, "Cache-Control": "private, max-age=31536000, immutable"}
_NOT_RELATIVE = re.compile(r"^(?:[A-Za-z]:|/)")  # a drive, a root or a share, once \\ is /


class BuildBody(BaseModel):
    root: str | None = None
    engine: str | None = None
    profile_id: str | None = None


class InstallBody(BaseModel):
    file: str


class ForwardBody(BaseModel):
    file: str  # project-relative
    line: int  # 1-based


class ReverseBody(BaseModel):
    page: int  # 1-based
    x: float  # PDF points from the page's top-left
    y: float


class BoxOut(BaseModel):
    x: float
    y: float
    w: float
    h: float


class ForwardOut(BaseModel):
    page: int
    boxes: list[BoxOut]


class ReverseOut(BaseModel):
    file: str  # project-relative when in_project, else the file name only
    line: int
    in_project: bool
    kind: Literal["project", "generated", "outside"]


class BuildOut(BaseModel):
    id: str
    project_id: str
    root: str
    engine: str
    status: str
    failure_code: str | None
    exit_code: int | None
    created_at: str
    started_at: str | None
    finished_at: str | None
    error_count: int
    warning_count: int
    has_pdf: bool
    root_id: str | None
    profile_id: str | None
    profile_name: str | None  # as it was when the build was requested; None for a build from before profiles
    job_name: str


class ProblemOut(BaseModel):
    severity: str
    category: str
    file: str | None
    line: int | None
    message: str
    raw_excerpt: str
    detail: dict | None
    explanation: "ExplanationOut | None" = None
    actions: list[dict] = []


class ExplanationOut(BaseModel):
    id: str
    text: str


def _open_folder(path: Path) -> None:
    os.startfile(path)  # Windows only; tests replace this


def _in_previews(request: Request, p: Path) -> bool:
    """Whether p is a file that really lies in the previews folder."""
    try:
        return p.is_file() and p.resolve().is_relative_to(request.app.state.paths.previews.resolve())
    except OSError:
        return False


def _preview(request: Request, build: BuildRow) -> Path | None:
    """The build's stored PDF copy, or None. Never a path outside the previews folder."""
    if not build.pdf_preview_path:
        return None
    p = Path(build.pdf_preview_path)
    return p if _in_previews(request, p) else None


def _build_out(request: Request, build: BuildRow) -> BuildOut:
    fields = asdict(build)
    del fields["pdf_preview_path"]  # a filesystem path is never sent to the client
    del fields["profile_snapshot"]
    snap = snapshot_of(build)
    return BuildOut(**fields, has_pdf=_preview(request, build) is not None,
                    profile_name=None if snap is None else snap.profile_name)


def job_name_of(build: BuildRow) -> str:
    """The name of the build's PDF, log and SyncTeX file: its job name (the main file's name unless a profile
    set one)."""
    return build.job_name or PurePosixPath(build.root).stem


def _find_build(conn: sqlite3.Connection, id: str) -> BuildRow:
    build = get_build(conn, id)
    if build is None:
        raise BuildNotFound("Build not found", {"build_id": id})
    return build


def _bin_dir(conn: sqlite3.Connection, request: Request) -> str | None:
    return resolve_settings(conn, request.app.state.paths)["tex.bin_dir"].value


def _log_is_inside(path: Path, out_dir: Path) -> bool:
    """Whether path is a regular file that really lies in out_dir: a link is never followed out."""
    try:
        return (path.is_file() and not path.is_symlink() and not path.is_junction()
                and path.resolve().is_relative_to(out_dir.resolve()))
    except OSError:
        return False


def _output_dir(conn: sqlite3.Connection, request: Request, project: Project, root: str = "main.tex",
                profile_id: str | None = None) -> Path:
    """The build folder of `root` and the profile; with neither, the project's own top folder."""
    paths = request.app.state.paths
    output_root = usable_build_folder(paths, resolve_settings(conn, paths)["general.output_root"].value)
    out_dir = output_dir_for(output_root, project.output_slug, root, profile_id)
    # output_dir_for only keeps the folder under the output root; this keeps it under the project's own.
    mine = os.path.normcase(str((output_root / project.output_slug).resolve()))
    if not Path(os.path.normcase(str(out_dir.resolve()))).is_relative_to(mine):
        raise OutputNotOwned("Output folder would leave the project's output folder", {"root": root})
    return out_dir


def build_output_dir(conn: sqlite3.Connection, request: Request, project: Project, build: BuildRow) -> Path:
    """The folder the build ran in: its profile's, as the snapshot recorded it (the profile may since be gone);
    for a build from before profiles, the main file's own."""
    snap = snapshot_of(build)
    return _output_dir(conn, request, project, build.root, None if snap is None else snap.profile_id)


@router.post("/projects/{id}/builds", status_code=202)
def request_build(project: Live, request: Request, body: BuildBody | None = None) -> dict:
    body = body or BuildBody()
    return {"build_id": request.app.state.builds.request_build(project.id, body.root, body.engine,
                                                               profile_id=body.profile_id)}


@router.get("/projects/{id}/builds")
def builds(project: Live, request: Request, limit: Annotated[int, Query(ge=1, le=200)] = 50,
           conn=Depends(get_conn)) -> list[BuildOut]:
    return [_build_out(request, b) for b in list_builds(conn, project.id, limit)]


@router.get("/builds/cache")  # before /builds/{id}
def build_cache(request: Request, conn=Depends(get_conn)) -> dict:
    paths = request.app.state.paths
    folder = cache.build_folder(conn, paths)
    return {"bytes": cache.size(paths, folder), "folder": "" if folder is None else str(folder),
            "fallback_reason": paths.build_root_reason}


@router.post("/builds/cache/clear")
def clear_build_cache(request: Request) -> dict:
    """Clear build files (spec 5.2): every project's, except one that is building or open in a window."""
    return {"freed": request.app.state.cleanup(everything=True)}


@router.get("/builds/{id}")
def build(id: str, request: Request, conn=Depends(get_conn)) -> BuildOut:
    return _build_out(request, _find_build(conn, id))


@router.post("/builds/{id}/cancel", status_code=202)
def cancel(id: str, request: Request, conn=Depends(get_conn)) -> Response:
    _find_build(conn, id)
    request.app.state.builds.cancel(id)
    return Response(status_code=202)


@router.get("/builds/{id}/problems")
def problems(id: str, conn=Depends(get_conn)) -> list[ProblemOut]:
    b = _find_build(conn, id)
    snap = snapshot_of(b)
    engine = snap.engine if snap else b.engine  # a build from before profiles has no snapshot
    trust = get_project(conn, b.project_id).trust
    out = []
    for p in get_problems(conn, id):
        e = explain(p.category, p.message)
        out.append(ProblemOut(**asdict(p), explanation=None if e is None else asdict(e),
                              actions=actions_for(p, engine, trust)))
    return out


@router.get("/builds/{id}/log")
def log(id: str, request: Request, conn=Depends(get_conn)) -> Response:
    b = _find_build(conn, id)
    project = get_project(conn, b.project_id)
    out_dir = build_output_dir(conn, request, project, b)  # refuses a root that leaves the output folder
    path = out_dir / f"{job_name_of(b)}.log"
    if not _log_is_inside(path, out_dir):
        raise NotFound("No log for this build", {"build_id": id})
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_LOG_BYTES)
    except OSError as e:
        raise FileOperationFailed("The log could not be read", {"build_id": id}) from e
    return PlainTextResponse(data.decode("utf-8", errors="replace"), headers=_SANDBOX_HEADERS)


@router.get("/builds/{id}/pdf")
def pdf(id: str, request: Request, conn=Depends(get_conn)) -> FileResponse:
    preview = _preview(request, _find_build(conn, id))
    if preview is None:
        raise NoPdf("This build has no PDF", {"build_id": id})
    return FileResponse(preview, media_type="application/pdf", headers=_PDF_HEADERS)


@router.post("/projects/{id}/clean", status_code=204)
def clean(project: Live, request: Request, conn=Depends(get_conn)) -> Response:
    out_dir = _output_dir(conn, request, project)
    if out_dir.exists():  # nothing built yet: nothing to clean
        # Under the manager's lock, so no build can start between the check and the deletion.
        request.app.state.builds.run_if_no_build(project.id, lambda: clean_project_output(out_dir))
    return Response(status_code=204)


@router.post("/projects/{id}/reveal-output", status_code=204)
def reveal_output(project: Live, request: Request, conn=Depends(get_conn)) -> Response:
    out_dir = _output_dir(conn, request, project)
    if not out_dir.is_dir():
        raise NotFound("Nothing has been built yet", {"project_id": project.id})
    _open_folder(out_dir)
    return Response(status_code=204)


@router.post("/projects/{id}/reveal", status_code=204)
def reveal_project(project: Live) -> Response:
    _open_folder(Path(project.path))
    return Response(status_code=204)


@router.post("/builds/{id}/open-pdf", status_code=204)
def open_pdf(id: str, request: Request, conn=Depends(get_conn)) -> Response:
    b = _find_build(conn, id)
    out_dir = build_output_dir(conn, request, get_project(conn, b.project_id), b)
    path = out_dir / f"{job_name_of(b)}.pdf"
    if not _log_is_inside(path, out_dir):
        raise NotFound("The PDF of this build no longer exists", {"build_id": id})
    _open_folder(path)  # same seam: os.startfile opens a file with its default program
    return Response(status_code=204)


@router.post("/builds/{id}/save-pdf")
def save_pdf(id: str, request: Request, conn=Depends(get_conn)) -> dict:
    """Save the build's PDF (the one the preview shows) where the user's settings say (spec 5.3)."""
    b = _find_build(conn, id)
    preview = _preview(request, b)
    if preview is None:
        raise NoPdf("This build has no PDF", {"build_id": id})
    project = get_project(conn, b.project_id)
    settings = resolve_settings(conn, request.app.state.paths, project.id)
    name = f"{job_name_of(b)}.pdf"
    always = settings["pdf.save_folder"].value
    if settings["pdf.save_mode"].value == "folder":
        folder = Path(always or project.path)
        if not folder.is_dir():
            raise NotFound(f"The folder {folder} no longer exists. Choose another in Settings > General > Saving PDFs.",
                           {"path": str(folder)})
        target = folder / name
    else:
        initial = Path(always) if always and Path(always).is_dir() else Path(project.path)
        chosen = dialogs.pick_save_path(str(initial), name, "Save PDF")
        if chosen is None:
            return {"cancelled": True}
        target = Path(chosen)
    try:
        data = preview.read_bytes()
    except OSError as e:
        raise FileOperationFailed("The PDF of this build could not be read", {"build_id": id}) from e
    try:
        atomic_write_bytes(target, data)
    except FileLocked as e:
        raise FileLocked(f"Nothing was saved: {target.name} is open in another program. Close it, then Save PDF again.",
                         {"path": str(target)}) from e
    return {"saved": str(target)}


def _synctex(conn: sqlite3.Connection, request: Request, b: BuildRow) -> SyncTex:
    """The build's SyncTeX data, parsed once and then answered from memory (app.state.synctex). NoSynctex when the
    build stored none, its preview was trimmed, or the file is damaged. The file is looked for on every jump, so
    a trimmed build is refused even while its parsed data is still held."""
    preview = _preview(request, b)
    path = None if preview is None else synctex_path_for(preview)
    if path is None or not _in_previews(request, path):
        raise NoSynctex("Compile again to jump between the source and the PDF", {"build_id": b.id})

    def load() -> SyncTex:
        project = get_project(conn, b.project_id)
        links = request.app.state.paths.links
        link = None if links is None else links / project.id  # the build's link, if it went through one
        try:  # from the current settings: a cleared or refused build folder leaves no file "generated"
            out_dir = build_output_dir(conn, request, project, b)
        except StudioError:  # its detail can hold a full path, which a jump never sends to the browser
            out_dir = None
        return SyncTex.load(path, project_root=Path(project.path), link=link, out_dir=out_dir)

    try:
        return request.app.state.synctex.get(b.project_id, b.id, load)
    except SyncTexUnreadable as e:
        raise NoSynctex("Compile again to jump between the source and the PDF", {"build_id": b.id}) from e


@router.post("/builds/{id}/synctex/forward")
def synctex_forward(id: str, body: ForwardBody, request: Request, conn=Depends(get_conn)) -> ForwardOut:
    """Where a source line is in the build's PDF (spec 5.3)."""
    b = _find_build(conn, id)
    norm = body.file.replace("\\", "/")
    if _NOT_RELATIVE.match(norm) or ".." in norm.split("/"):
        raise PathOutsideProject("The file is not in the project", {"file": body.file[:255]})
    found = _synctex(conn, request, b).forward(norm, body.line)
    if found is None:
        raise NotInPdf("Nothing in the PDF for this place", {"build_id": id})
    page, boxes = found
    return ForwardOut(page=page, boxes=[BoxOut(**asdict(box)) for box in boxes])


@router.post("/builds/{id}/synctex/reverse")
def synctex_reverse(id: str, body: ReverseBody, request: Request, conn=Depends(get_conn)) -> ReverseOut:
    """The source line under a point of the build's PDF (spec 5.3)."""
    source = _synctex(conn, request, _find_build(conn, id)).reverse(body.page, body.x, body.y)
    if source is None:
        raise NotInPdf("Nothing in the PDF for this place", {"build_id": id})
    return ReverseOut(file=source.file, line=source.line, in_project=source.kind == "project", kind=source.kind)


def _tex_out(app) -> dict:
    """The cached status, with when its check finished (ISO time, UTC)."""
    return {**asdict(app.state.tex_status), "checked_at": app.state.tex_checked_at}


def refresh_tex_status(app, bin_dir: str | None) -> TexStatus:
    """Compute the toolchain status, cache it on the app and publish it as `tex.status`."""
    status = tex_status(bin_dir)
    app.state.tex_status = status
    app.state.tex_checked_at = datetime.now(timezone.utc).isoformat()
    app.state.hub.publish("tex.status", _tex_out(app))
    return status


@router.get("/tex/status")
def status(request: Request, refresh: bool = False, conn=Depends(get_conn)) -> dict:
    if request.app.state.tex_status is None or refresh:
        refresh_tex_status(request.app, _bin_dir(conn, request))
    return _tex_out(request.app)


@router.post("/tex/packages/install")
def install(body: InstallBody, request: Request, conn=Depends(get_conn)) -> dict:
    # Installing into MiKTeX needs the user's approval, which the UI asks for when it offers a file that
    # a build named. Only such a file is accepted; anything else starts no process.
    # A corrupt detail_json row must not fail the query: SQLite does not promise to short-circuit AND.
    named = conn.execute("SELECT 1 FROM problems WHERE category = 'missing_package' AND CASE WHEN "
                         "json_valid(detail_json) THEN json_extract(detail_json, '$.file') END = ? LIMIT 1",
                         (body.file,)).fetchone()
    if named is None:
        raise PackageFileNotAllowed("No build reported this file as a missing package", {"file": body.file[:255]})
    return {"path": install_for_file(body.file, _bin_dir(conn, request))}


@router.post("/tex/packages/refresh-database", status_code=204)
def refresh_database(request: Request, conn=Depends(get_conn)) -> Response:
    refresh_package_database(_bin_dir(conn, request))
    return Response(status_code=204)
