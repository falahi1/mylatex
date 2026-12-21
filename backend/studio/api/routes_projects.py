"""Project, settings and analysis routes (spec F.2). Handlers only translate HTTP to service calls."""
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Body, Depends, Request
from pydantic import BaseModel
from starlette.responses import Response

from studio.analysis.deps import unused_files
from studio.analysis.roots import detect_roots
from studio.api.security import api_router, get_conn
from studio.build.command import unsupported_root_name
from studio.build.profile import resolve
from studio.errors import InvalidRequest, NotFound, ProjectMissing, RootNameUnsupported
from studio.files.pathguard import canonical_rel, resolve_in_project
from studio.projects.profiles import (
    MainFile, Profile, add_main_file, create_profile, delete_profile, duplicate_profile, get_profile, list_main_files,
    remove_main_file, select_profile, update_profile,
)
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
    main_files: list["MainFileOut"]
    selected: "SelectedOut | None"


class ProfileOut(BaseModel):
    id: str
    name: str
    engine: str
    bib_mode: str
    extra_args: list[str]
    job_name: str | None
    timeout_s: int | None
    memory_mb: int | None
    resolved_engine: str


class MainFileOut(BaseModel):
    id: str
    rel_path: str
    detected: str
    missing: bool
    profile_id: str | None
    profiles: list[ProfileOut]


class SelectedOut(BaseModel):
    root_id: str
    profile_id: str | None


ProjectOut.model_rebuild()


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
    selected_profile_id: str | None = None


class MainFileBody(BaseModel):
    rel_path: str


class ProfileBody(BaseModel):
    """Every field is checked by studio.projects.profiles, which reports it as invalid_setting with the field's name;
    only the fields the request carries are applied."""
    name: Any = None
    engine: Any = None
    bib_mode: Any = None
    extra_args: Any = None
    job_name: Any = None
    timeout_s: Any = None
    memory_mb: Any = None


class RenameBody(BaseModel):
    name: str


class RelinkBody(BaseModel):
    new_path: str
    same_project: bool = False


def _profile_out(profile: Profile, rel: str, root_path: Path, settings: dict) -> ProfileOut:
    return ProfileOut(id=profile.id, name=profile.name, engine=profile.engine, bib_mode=profile.bib_mode,
                      extra_args=list(profile.extra_args), job_name=profile.job_name, timeout_s=profile.timeout_s,
                      memory_mb=profile.memory_mb,
                      resolved_engine=resolve(profile, rel, root_path, settings).engine)


def _main_file_out(project_path: str, main: MainFile, settings: dict) -> MainFileOut:
    root_path = Path(project_path) / main.rel_path
    try:
        missing = not root_path.is_file()
    except OSError:
        missing = True
    return MainFileOut(id=main.id, rel_path=main.rel_path, detected=main.detected, missing=missing,
                       profile_id=main.last_profile_id,
                       profiles=[_profile_out(pr, main.rel_path, root_path, settings) for pr in main.profiles])


def project_out(conn: sqlite3.Connection, p: Project, paths) -> ProjectOut:
    settings = resolve_settings(conn, paths, p.id)
    mains = list_main_files(conn, p.id)
    chosen = next((m for m in mains if m.rel_path == p.default_root), None) if p.default_root else None
    return ProjectOut(**asdict(p), roots=[m.rel_path for m in mains],
                      main_files=[_main_file_out(p.path, m, settings) for m in mains],
                      selected=None if chosen is None else SelectedOut(root_id=chosen.id,
                                                                       profile_id=chosen.last_profile_id))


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
def list_(request: Request, query: str | None = None, pinned: bool | None = None,
          conn=Depends(get_conn)) -> list[ProjectOut]:
    return [project_out(conn, p, request.app.state.paths) for p in list_projects(conn, query, pinned)]


@router.post("/projects/open")
def open_(body: OpenBody, request: Request, conn=Depends(get_conn)) -> ProjectOut:
    p = open_project(conn, request.app.state.paths, Path(body.path), body.confirm_no_tex)
    request.app.state.watch.ensure(p.id, Path(p.path))
    return project_out(conn, p, request.app.state.paths)


@router.post("/projects", status_code=201)
def create(body: CreateBody, request: Request, conn=Depends(get_conn)) -> ProjectOut:
    p = create_project(conn, request.app.state.paths, Path(body.parent_path), body.name, body.skeleton)
    request.app.state.watch.ensure(p.id, Path(p.path))
    return project_out(conn, p, request.app.state.paths)


@router.get("/projects/{id}")
def get(id: str, request: Request, conn=Depends(get_conn)) -> ProjectOut:
    return project_out(conn, get_project(conn, id), request.app.state.paths)


@router.patch("/projects/{id}")
def patch(id: str, body: PatchBody, request: Request, conn=Depends(get_conn)) -> ProjectOut:
    if body.selected_profile_id is not None:
        # First: a profile that is not this project's is a 404 before anything else is applied.
        select_profile(conn, id, body.selected_profile_id)
    p = update_project(conn, id, name=body.name, pinned=body.pinned, trust=body.trust, default_root=body.default_root)
    if body.selected_profile_id is not None:
        _main_files_changed(request, id)
    _changed(request, p.id, "updated")
    return project_out(conn, p, request.app.state.paths)


@router.post("/projects/{id}/relink")
def relink(id: str, body: RelinkBody, request: Request, conn=Depends(get_conn)) -> ProjectOut:
    p = relink_project(conn, request.app.state.paths, id, Path(body.new_path), body.same_project)
    request.app.state.watch.ensure(p.id, Path(p.path))
    _changed(request, p.id, "relinked")
    return project_out(conn, p, request.app.state.paths)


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
    return project_out(conn, p, request.app.state.paths)


@router.post("/projects/{id}/duplicate", status_code=201)
def duplicate(request: Request, project: Annotated[Project, Depends(live_project)],
              conn=Depends(get_conn)) -> ProjectOut:
    p = duplicate_project(conn, request.app.state.paths, project.id)
    request.app.state.watch.ensure(p.id, Path(p.path))
    _changed(request, p.id, "duplicated")
    return project_out(conn, p, request.app.state.paths)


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


def _main_files_changed(request: Request, project_id: str) -> None:
    _changed(request, project_id, "main_files")


def _root_context(conn: sqlite3.Connection, request: Request, root_id: str) -> tuple[Project, MainFile, dict]:
    row = conn.execute("SELECT project_id FROM root_files WHERE id = ?", (root_id,)).fetchone()
    if row is None:
        raise NotFound("Main file not found", {"root_id": root_id})
    project = get_project(conn, row["project_id"])
    main = next(m for m in list_main_files(conn, project.id) if m.id == root_id)
    return project, main, resolve_settings(conn, request.app.state.paths, project.id)


def _profile_response(conn: sqlite3.Connection, request: Request, profile: Profile) -> tuple[ProfileOut, str]:
    project, main, settings = _root_context(conn, request, profile.root_id)
    return _profile_out(profile, main.rel_path, Path(project.path) / main.rel_path, settings), project.id


@router.post("/projects/{id}/roots", status_code=201)
def add_root(body: MainFileBody, request: Request, project: Annotated[Project, Depends(live_project)],
             conn=Depends(get_conn)) -> MainFileOut:
    target = resolve_in_project(Path(project.path), body.rel_path, must_exist=True)
    if not target.is_file():
        raise NotFound("A main file must be a file", {"path": body.rel_path})
    rel = canonical_rel(Path(project.path), body.rel_path)
    if (why := unsupported_root_name(rel)) is not None:
        raise RootNameUnsupported(why, {"root": rel})
    known = any(m.rel_path == rel for m in list_main_files(conn, project.id))
    main = add_main_file(conn, project.id, rel)
    if not known:
        _main_files_changed(request, project.id)
    return _main_file_out(project.path, main, resolve_settings(conn, request.app.state.paths, project.id))


@router.delete("/projects/{id}/roots/{root_id}", status_code=204)
def remove_root(id: str, root_id: str, request: Request, conn=Depends(get_conn)) -> Response:
    remove_main_file(conn, id, root_id)
    _main_files_changed(request, id)
    return Response(status_code=204)


@router.post("/roots/{root_id}/profiles", status_code=201)
def add_profile(root_id: str, body: ProfileBody, request: Request, conn=Depends(get_conn)) -> ProfileOut:
    profile = create_profile(conn, root_id, **body.model_dump(exclude_unset=True))
    out, project_id = _profile_response(conn, request, profile)
    _main_files_changed(request, project_id)
    return out


@router.patch("/profiles/{profile_id}")
def patch_profile(profile_id: str, body: ProfileBody, request: Request, conn=Depends(get_conn)) -> ProfileOut:
    profile = update_profile(conn, profile_id, **body.model_dump(exclude_unset=True))
    out, project_id = _profile_response(conn, request, profile)
    _main_files_changed(request, project_id)
    return out


@router.post("/profiles/{profile_id}/duplicate", status_code=201)
def copy_profile(profile_id: str, request: Request, conn=Depends(get_conn)) -> ProfileOut:
    profile = duplicate_profile(conn, profile_id)
    out, project_id = _profile_response(conn, request, profile)
    _main_files_changed(request, project_id)
    return out


@router.delete("/profiles/{profile_id}", status_code=204)
def remove_profile(profile_id: str, request: Request, conn=Depends(get_conn)) -> Response:
    root_id = get_profile(conn, profile_id).root_id
    project, _, _ = _root_context(conn, request, root_id)
    delete_profile(conn, profile_id)
    _main_files_changed(request, project.id)
    return Response(status_code=204)


@router.get("/projects/{id}/analysis/roots")
def roots(project: Annotated[Project, Depends(live_project)]) -> list[dict]:
    return [asdict(c) for c in detect_roots(Path(project.path))]


@router.get("/projects/{id}/analysis/dependencies")
def dependencies(project: Annotated[Project, Depends(live_project)], conn=Depends(get_conn)) -> dict:
    return asdict(unused_files(conn, project.id))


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
