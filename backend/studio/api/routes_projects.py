"""Project, settings and analysis routes (spec F.2). Handlers only translate HTTP to service calls."""
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Body, Depends, Request
from pydantic import BaseModel
from starlette.responses import Response

from studio.analysis.roots import detect_roots
from studio.api.security import api_router, get_conn
from studio.errors import InvalidRequest, ProjectMissing
from studio.projects.registry import (
    Project,
    check_forget_allowed,
    check_trash_available,
    create_project,
    duplicate_project,
    forget_project,
    get_project,
    list_projects,
    open_project,
    project_stats,
    relink_project,
    rename_project,
    trash_project_folders,
    update_project,
)
from studio.projects.settings import project_overridable, resolve_settings, update_settings

router = api_router("/api/v1")


class ProjectOut(BaseModel):
    id: str
    path: str
    name: str
    output_slug: str
    trust: str
    default_root: str | None
    pinned: bool
    created_at: str
    last_opened_at: str
    missing: bool
    roots: list[str]


class SettingOut(BaseModel):
    value: Any
    source: Literal["default", "global", "project"]
    warning: str | None
    project_override: bool


class OpenBody(BaseModel):
    path: str
    confirm_no_tex: bool = False


class CreateBody(BaseModel):
    parent_path: str
    name: str
    skeleton: Literal["blank", "default", "article"]


class PatchBody(BaseModel):
    name: str | None = None
    pinned: bool | None = None
    trust: Literal["restricted", "trusted", "trusted_shell"] | None = None
    default_root: str | None = None


class RenameBody(BaseModel):
    name: str


class RelinkBody(BaseModel):
    new_path: str
    same_project: bool = False


def project_out(conn: sqlite3.Connection, p: Project) -> ProjectOut:
    rows = conn.execute("SELECT rel_path FROM root_files WHERE project_id = ? ORDER BY rel_path", (p.id,))
    return ProjectOut(**asdict(p), roots=[r["rel_path"] for r in rows])


def live_project(id: str, conn=Depends(get_conn)) -> Project:
    """Dependency: the project, or 404 not_found / 404 project_missing."""
    p = get_project(conn, id)
    if p.missing:
        raise ProjectMissing("Project folder is missing", {"project_id": id})
    return p


def _changed(request: Request, project_id: str, kind: str) -> None:
    """Tells every window that the project list changed, so each reloads it (and leaves a project that went)."""
    request.app.state.hub.publish("projects.changed", {"project_id": project_id, "kind": kind})


def _settings_out(conn, request: Request, project_id: str | None) -> dict[str, SettingOut]:
    resolved = resolve_settings(conn, request.app.state.paths, project_id)
    return {k: SettingOut(**asdict(v), project_override=project_overridable(k)) for k, v in resolved.items()}


@router.get("/projects")
def list_(query: str | None = None, pinned: bool | None = None, conn=Depends(get_conn)) -> list[ProjectOut]:
    return [project_out(conn, p) for p in list_projects(conn, query, pinned)]


@router.post("/projects/open")
def open_(body: OpenBody, request: Request, conn=Depends(get_conn)) -> ProjectOut:
    p = open_project(conn, request.app.state.paths, Path(body.path), body.confirm_no_tex)
    request.app.state.watch.ensure(p.id, Path(p.path))
    return project_out(conn, p)


@router.post("/projects", status_code=201)
def create(body: CreateBody, request: Request, conn=Depends(get_conn)) -> ProjectOut:
    p = create_project(conn, request.app.state.paths, Path(body.parent_path), body.name, body.skeleton)
    request.app.state.watch.ensure(p.id, Path(p.path))
    return project_out(conn, p)


@router.get("/projects/{id}")
def get(id: str, conn=Depends(get_conn)) -> ProjectOut:
    return project_out(conn, get_project(conn, id))


@router.patch("/projects/{id}")
def patch(id: str, body: PatchBody, request: Request, conn=Depends(get_conn)) -> ProjectOut:
    p = update_project(conn, id, name=body.name, pinned=body.pinned, trust=body.trust, default_root=body.default_root)
    _changed(request, p.id, "updated")
    return project_out(conn, p)


@router.post("/projects/{id}/relink")
def relink(id: str, body: RelinkBody, request: Request, conn=Depends(get_conn)) -> ProjectOut:
    p = relink_project(conn, request.app.state.paths, id, Path(body.new_path), body.same_project)
    request.app.state.watch.ensure(p.id, Path(p.path))
    _changed(request, p.id, "relinked")
    return project_out(conn, p)


@router.post("/projects/{id}/watch", status_code=204)
def watch(request: Request, project: Annotated[Project, Depends(live_project)]) -> Response:
    """Starts watching a project that is already listed. A restarted backend watches nothing, and a window that
    reconnects must not use /projects/open for this: that would list a project another window just removed."""
    request.app.state.watch.ensure(project.id, Path(project.path))
    return Response(status_code=204)


@router.post("/projects/{id}/rename")
def rename(body: RenameBody, request: Request, project: Annotated[Project, Depends(live_project)],
           conn=Depends(get_conn)) -> ProjectOut:
    id = project.id
    watch, paths = request.app.state.watch, request.app.state.paths

    def do_rename() -> Project:
        old_path = project.path
        watch.stop(id)  # an open watch handle would keep Windows from renaming the folder
        try:
            p = rename_project(conn, paths, id, body.name)
        except BaseException:
            watch.ensure(id, Path(old_path))
            raise
        watch.ensure(id, Path(p.path))
        return p

    p = request.app.state.builds.run_if_no_build(id, do_rename)
    _changed(request, p.id, "renamed")
    return project_out(conn, p)


@router.post("/projects/{id}/duplicate", status_code=201)
def duplicate(request: Request, project: Annotated[Project, Depends(live_project)],
              conn=Depends(get_conn)) -> ProjectOut:
    p = duplicate_project(conn, request.app.state.paths, project.id)
    request.app.state.watch.ensure(p.id, Path(p.path))
    _changed(request, p.id, "duplicated")
    return project_out(conn, p)


@router.get("/projects/{id}/stats")
def stats(project: Annotated[Project, Depends(live_project)]) -> dict:
    return project_stats(Path(project.path))


@router.delete("/projects/{id}", status_code=204)
def forget(id: str, request: Request, mode: str | None = None, discard_drafts: bool = False,
           conn=Depends(get_conn)) -> Response:
    if mode not in ("forget", "delete"):
        raise InvalidRequest("mode=forget or mode=delete is required", {"mode": mode})
    paths, builds, watch = request.app.state.paths, request.app.state.builds, request.app.state.watch
    # A refusal (unknown project, unsaved drafts, no Recycle Bin) must change nothing, so it comes before
    # the builds are touched. After a successful forget the project is unknown, so a repeat stops here and
    # cannot clear the manager's flag while a late build is still running.
    check_forget_allowed(conn, paths, id, discard_drafts)
    if mode == "delete":
        check_trash_available(conn, paths, id)
        path = get_project(conn, id).path
    builds.forget_project(id)  # cancels and waits for the project's running build
    try:
        if mode == "delete":
            watch.stop(id)  # an open watch handle would keep Windows from moving the folder
            try:
                trash_project_folders(conn, paths, id)
            except BaseException:
                watch.ensure(id, Path(path))
                raise
        forget_project(conn, paths, id, discard_drafts)
    except BaseException:
        builds.unforget_project(id)  # the operation really failed: the project stays and keeps building
        raise
    watch.stop(id)
    _changed(request, id, "deleted" if mode == "delete" else "removed")
    return Response(status_code=204)


@router.get("/projects/{id}/analysis/roots")
def roots(project: Annotated[Project, Depends(live_project)]) -> list[dict]:
    return [asdict(c) for c in detect_roots(Path(project.path))]


@router.get("/settings")
def get_global_settings(request: Request, conn=Depends(get_conn)) -> dict[str, SettingOut]:
    return _settings_out(conn, request, None)


@router.patch("/settings")
def patch_global_settings(request: Request, changes: Annotated[dict[str, Any], Body()],
                          conn=Depends(get_conn)) -> dict[str, SettingOut]:
    update_settings(conn, request.app.state.paths, changes)
    request.app.state.hub.publish("settings.changed", {"project_id": None})
    return _settings_out(conn, request, None)


@router.get("/projects/{id}/settings")
def get_project_settings(request: Request, project: Annotated[Project, Depends(live_project)],
                         conn=Depends(get_conn)) -> dict[str, SettingOut]:
    return _settings_out(conn, request, project.id)


@router.patch("/projects/{id}/settings")
def patch_project_settings(request: Request, changes: Annotated[dict[str, Any], Body()],
                           project: Annotated[Project, Depends(live_project)],
                           conn=Depends(get_conn)) -> dict[str, SettingOut]:
    update_settings(conn, request.app.state.paths, changes, project.id)
    request.app.state.hub.publish("settings.changed", {"project_id": project.id})
    return _settings_out(conn, request, project.id)
