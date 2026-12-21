"""Tree, file, raw and draft routes (spec F.2, F.4). Handlers only translate HTTP to service calls."""
import logging
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse, Response

from studio.api.routes_projects import _main_files_changed, live_project
from studio.api.security import api_router, get_conn
from studio.errors import FileTooLarge, NotFound
from studio.files.cloud import conflict_copies
from studio.files.drafts import Draft, clear_draft, list_drafts, record_project, write_draft
from studio.files.history import list_entries, read_entry
from studio.files.ops import TreeNode, build_tree, create_entry, rename_entry, trash_entries
from studio.files.pathguard import canonical_rel, resolve_in_project
from studio.files.restore import check_drafts
from studio.files.save import SaveItem, ensure_readable, read_text, save_all, save_text
from studio.files.textcodec import Encoding, Eol, decode
from studio.files import upload as uploads
from studio.projects.profiles import follow_rename, touches_main_file
from studio.projects.registry import Project, get_project

router = api_router("/api/v1")
log = logging.getLogger(__name__)

# Extensions the browser may show inline. Everything else is a download.
_INLINE_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp"}
# Project content is untrusted: no script or embedding may run on the app's origin.
_RAW_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "sandbox; default-src 'none'",
}

Live = Annotated[Project, Depends(live_project)]


class TextFileOut(BaseModel):
    path: str
    content: str
    hash: str
    encoding: Encoding
    eol: Eol
    warnings: list[str]


class SaveBody(BaseModel):
    path: str
    content: str
    base_hash: str | None
    encoding: Encoding
    eol: Eol


class SaveOut(BaseModel):
    hash: str
    history_id: str | None


class SaveAllBody(BaseModel):
    files: list[SaveBody] = Field(max_length=200)


class SavedFileOut(BaseModel):
    path: str
    hash: str
    history_id: str | None


class ConflictOut(BaseModel):
    path: str
    disk_hash: str | None


class SaveAllOut(BaseModel):
    saved: list[SavedFileOut]
    conflict: ConflictOut | None


class DraftOut(BaseModel):
    path: str
    content: str
    base_hash: str | None
    encoding: Encoding
    eol: Eol
    saved_at: str


class CreateBody(BaseModel):
    path: str
    kind: Literal["file", "folder"]


class RenameBody(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    src: str = Field(alias="from")
    dst: str = Field(alias="to")


class TrashBody(BaseModel):
    paths: list[str]


def _file_paths(node: TreeNode) -> list[str]:
    if node.kind == "file":
        return [node.path]
    return [p for child in node.children or [] for p in _file_paths(child)]


@router.get("/projects/{id}/tree")
def tree(project: Live) -> dict:
    root, truncated = build_tree(Path(project.path))
    return {"root": asdict(root), "truncated": truncated,
            "conflict_copies": [{"copy": c, "original": o} for c, o in conflict_copies(_file_paths(root))]}


@router.get("/projects/{id}/file")
def read_file(project: Live, path: str) -> TextFileOut:
    f = read_text(Path(project.path), path)
    return TextFileOut(path=f.rel_path, content=f.content, hash=f.hash, encoding=f.encoding,
                       eol=f.eol, warnings=f.warnings)


@router.get("/projects/{id}/raw")
def raw(project: Live, path: str) -> FileResponse:
    target = resolve_in_project(Path(project.path), path, must_exist=True)
    if not target.is_file():
        raise NotFound("File not found", {"path": path})
    ensure_readable(target, canonical_rel(Path(project.path), path))  # FileResponse sends headers first, so a lock must be caught here
    if target.suffix.lower() in _INLINE_EXTENSIONS:
        return FileResponse(target, headers=_RAW_HEADERS)
    return FileResponse(target, headers=_RAW_HEADERS, filename=target.name,
                        content_disposition_type="attachment")


@router.put("/projects/{id}/file")
def save_file(project: Live, body: SaveBody, request: Request, conn=Depends(get_conn)) -> SaveOut:
    r = save_text(conn, request.app.state.paths, project.id, Path(project.path), body.path,
                  body.content, body.base_hash, body.encoding, body.eol)
    return SaveOut(hash=r.hash, history_id=r.history_id)


@router.post("/projects/{id}/files/save-all")
def save_all_files(project: Live, body: SaveAllBody, request: Request, conn=Depends(get_conn)) -> SaveAllOut:
    r = save_all(conn, request.app.state.paths, project.id, Path(project.path),
                 [SaveItem(f.path, f.content, f.base_hash, f.encoding, f.eol) for f in body.files])
    return SaveAllOut(saved=[SavedFileOut(**asdict(s)) for s in r.saved],
                      conflict=None if r.conflict is None else ConflictOut(**asdict(r.conflict)))


@router.post("/projects/{id}/file/create", status_code=201)
def create(project: Live, body: CreateBody) -> Response:
    create_entry(Path(project.path), body.path, body.kind)
    return Response(status_code=201)


@router.post("/projects/{id}/file/rename")
def rename(project: Live, body: RenameBody, request: Request, conn=Depends(get_conn)) -> Response:
    root = Path(project.path)
    src = canonical_rel(root, body.src)  # the stored spelling, read before the rename
    rename_entry(root, body.src, body.dst)
    if follow_rename(conn, project.id, src, canonical_rel(root, body.dst)):
        _main_files_changed(request, project.id)  # every window's main-file menu follows the new path
    return Response(status_code=200)


@router.post("/projects/{id}/file/trash")
def trash(project: Live, body: TrashBody, request: Request, conn=Depends(get_conn)) -> Response:
    root = Path(project.path)
    mains = touches_main_file(conn, project.id, [canonical_rel(root, p) for p in body.paths])
    trash_entries(root, body.paths)
    if mains:
        _main_files_changed(request, project.id)  # the menu shows the trashed main file as missing
    return Response(status_code=200)


class UploadOut(BaseModel):
    path: str
    outcome: Literal["written", "replaced", "skipped"]


@router.put("/projects/{id}/upload", status_code=201)
async def upload(project: Live, request: Request, path: str,
                 on_clash: Literal["ask", "replace", "keep_both", "skip"] = "ask",
                 conn=Depends(get_conn)) -> JSONResponse:
    # Spooled body: small uploads stay in memory, large ones go to a temp file. Stop at the limit.
    with tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as body:
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > uploads.MAX_UPLOAD_BYTES:
                raise FileTooLarge("The file is too large to import", {"limit_bytes": uploads.MAX_UPLOAD_BYTES})
            body.write(chunk)
        body.seek(0)
        # get_conn's connection is check_same_thread=False and used by one request only.
        r = await run_in_threadpool(uploads.write_upload, conn, request.app.state.paths, project.id,
                                    Path(project.path), path, body, on_clash)
    return JSONResponse(UploadOut(path=r.path, outcome=r.outcome).model_dump(),
                        status_code=200 if r.outcome == "skipped" else 201)


class HistoryEntryOut(BaseModel):
    id: str
    rel_path: str
    size: int
    created_at: str
    reason: str


class HistoryContentOut(BaseModel):
    content: str
    encoding: Encoding
    eol: Eol
    warnings: list[str]
    created_at: str


class RestoreBody(BaseModel):
    base_hash: str | None


@router.get("/projects/{id}/history")
def history(project: Live, path: str, conn=Depends(get_conn)) -> list[HistoryEntryOut]:
    return [HistoryEntryOut(**asdict(e))
            for e in list_entries(conn, project.id, canonical_rel(Path(project.path), path))]


@router.get("/projects/{id}/history/{entry_id}")
def history_entry(project: Live, entry_id: str, request: Request, conn=Depends(get_conn)) -> HistoryContentOut:
    entry, data = read_entry(conn, request.app.state.paths, project.id, entry_id)
    d = decode(data)
    return HistoryContentOut(content=d.text, encoding=d.encoding, eol=d.eol, warnings=d.warnings,  # type: ignore[arg-type]
                             created_at=entry.created_at)


@router.post("/projects/{id}/history/{entry_id}/restore")
def history_restore(project: Live, entry_id: str, body: RestoreBody, request: Request,
                    conn=Depends(get_conn)) -> SaveOut:
    paths = request.app.state.paths
    entry, data = read_entry(conn, paths, project.id, entry_id)
    d = decode(data)
    r = save_text(conn, paths, project.id, Path(project.path), entry.rel_path, d.text, body.base_hash,
                  d.encoding, d.eol)
    return SaveOut(hash=r.hash, history_id=r.history_id)


@router.get("/projects/{id}/drafts")
def drafts(id: str, request: Request, conn=Depends(get_conn)) -> list[DraftOut]:
    # Not the live guard: when the folder is missing, drafts may be the only copy of the work.
    project = get_project(conn, id)
    return [DraftOut(path=d.rel_path, content=d.content, base_hash=d.base_hash, encoding=d.encoding,  # type: ignore[arg-type]
                     eol=d.eol, saved_at=d.saved_at)  # type: ignore[arg-type]
            for d in list_drafts(request.app.state.paths, project.id)]


@router.put("/projects/{id}/draft", status_code=204)
def put_draft(project: Live, body: SaveBody, request: Request) -> Response:
    with request.app.state.lifecycle.working():
        try:
            record_project(request.app.state.paths, project.id, project.path, project.name)
        except OSError:  # the marker is a convenience; never block saving the draft itself
            log.warning("could not record project info for drafts of %s", project.id)
        write_draft(request.app.state.paths, project.id, Draft(
            canonical_rel(Path(project.path), body.path), body.content, body.base_hash, body.encoding, body.eol,
            datetime.now(timezone.utc).isoformat()))
    return Response(status_code=204)


@router.delete("/projects/{id}/draft", status_code=204)
def delete_draft(project: Live, request: Request, path: str) -> Response:
    clear_draft(request.app.state.paths, project.id, canonical_rel(Path(project.path), path))
    return Response(status_code=204)


class DraftCheckOut(BaseModel):
    path: str
    action: Literal["restore", "drop", "conflict", "file_deleted", "folder_missing"]
    content: str
    base_hash: str | None
    disk_hash: str | None
    encoding: Encoding
    eol: Eol
    saved_at: str


@router.post("/projects/{id}/drafts/check")
def drafts_check(id: str, request: Request, conn=Depends(get_conn)) -> list[DraftCheckOut]:
    # Not the live guard: a missing folder is reported per draft as folder_missing.
    project = get_project(conn, id)
    root = Path(project.path)
    return [DraftCheckOut(**asdict(c))
            for c in check_drafts(request.app.state.paths, project.id, root if root.is_dir() else None)]
