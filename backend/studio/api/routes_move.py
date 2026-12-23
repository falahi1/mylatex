"""Previewing and making a file move (spec 5.1, 5.2), and the rename that is a move of one item."""
import logging
import os
import posixpath
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from studio.agent import changes
from studio.api.routes_projects import _main_files_changed, live_project
from studio.api.security import api_router, get_conn
from studio.errors import (FileLocked, FileOperationFailed, MoveBlocked, MoveChanged, MoveIncomplete, NotFound,
                           TargetExists)
from studio.files.move import Block, Item, MovePlan, MoveResult, OnClash, _clean, apply_move, plan_move
from studio.projects.registry import Project

router = api_router("/api/v1")
log = logging.getLogger(__name__)

MAX_ITEMS = 1000

Live = Annotated[Project, Depends(live_project)]
Conn = Annotated[sqlite3.Connection, Depends(get_conn)]

_BLOCKED = {
    "unsaved": "Save {name} first, then move.",
    "window_silent": "Another MyLaTeX window isn't responding. Close it or try again.",
    "agent_change": "Keep or undo the agent's change in {name} first",
    "build": "Wait for the build to finish, or stop it.",
    "path_too_long": "The new path of {name} would be too long.",
    "link": "{name} is a link. Links can't be moved, and nothing can be moved through them.",
    "read_only": "{name} is read-only, so its lines can't be updated.",
}


class MoveItem(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    src: str = Field(alias="from")
    dst: str = Field(alias="to")


class PreviewBody(BaseModel):
    items: list[MoveItem] = Field(min_length=1, max_length=MAX_ITEMS)
    on_clash: dict[str, OnClash] = Field(default_factory=dict, max_length=MAX_ITEMS)


class MoveBody(PreviewBody):
    update_paths: bool
    token: str


class ClashOut(MoveItem):
    can_replace: bool
    why_not: str | None


class EditOut(BaseModel):
    path: str
    line: int
    before: str
    after: str


class UnfixableOut(BaseModel):
    path: str
    line: int
    text: str
    reason: str


class MentionOut(BaseModel):
    path: str
    line: int
    text: str


class UncheckedOut(BaseModel):
    macro_paths: int
    cloud_only: list[str]
    unread: list[str]
    moved_styles: list[str]
    mentions: list[MentionOut]


class BlockOut(BaseModel):
    code: str
    path: str | None
    only_updates: bool


class PreviewOut(BaseModel):
    items: list[MoveItem]
    clashes: list[ClashOut]
    edits: list[EditOut]
    unfixable: list[UnfixableOut]
    unchecked: UncheckedOut
    blocked: list[BlockOut]
    token: str


class EditedOut(BaseModel):
    path: str
    hash: str


class KeptOut(BaseModel):
    path: str
    now: str


class MoveOut(BaseModel):
    moves: list[MoveItem]
    edited: list[EditedOut]
    kept_aside: list[KeptOut]
    unchecked: UncheckedOut


def _unchecked(plan: MovePlan) -> UncheckedOut:
    return UncheckedOut(macro_paths=plan.paths.macro_paths, cloud_only=list(plan.cloud_only),
                        unread=list(plan.unread), moved_styles=list(plan.moved_styles),
                        mentions=[MentionOut(**asdict(m)) for m in plan.paths.mentions])


def _items(body: PreviewBody) -> list[Item]:
    """The items asked for; a path that can't be in a project is refused here, before anything else is done."""
    return [Item(_clean(i.src), _clean(i.dst)) for i in body.items]


def _ask_windows(request: Request, project_id: str) -> tuple[frozenset[str], bool]:
    """(the unsaved paths the project's open windows report, whether one of them gave no usable answer)."""
    live = request.app.state.live
    windows = live.windows_for(project_id)
    answers = live.request(project_id, "unsaved", {"project_id": project_id}, windows, changes.WINDOW_TIMEOUT_S)
    unsaved: set[str] = set()
    silent = False
    for window in windows:
        reported = answers.get(window, {}).get("unsaved")
        if isinstance(reported, list) and all(isinstance(path, str) for path in reported):
            unsaved.update(reported)
        else:
            silent = True
    return frozenset(unsaved), silent


@contextmanager
def _typed_errors() -> Iterator[None]:
    """What the services leave as it is becomes an answer that says so; by then a failed move has been undone."""
    try:
        yield
    except (sqlite3.Error, OSError) as exc:
        log.exception("a file move failed")
        raise FileOperationFailed("The files could not be moved. Nothing was changed.") from exc


def _refuse_blocked(blocked: tuple[Block, ...], update_paths: bool) -> None:
    applying = [b for b in blocked if update_paths or not b.only_updates]
    if applying:
        first = applying[0]
        raise MoveBlocked(_BLOCKED[first.code].format(name=posixpath.basename(first.path or "")),
                          {"blocked": [asdict(b) for b in applying]})


def _move(request: Request, conn: sqlite3.Connection, project: Project, make_plan: Callable[[], MovePlan],
          check: Callable[[MovePlan], None], update_paths: bool) -> tuple[MovePlan, MoveResult]:
    """Plan and carry out a move with no build in between, then tell every window. `check` refuses a plan that is
    not what was asked for. `apply_move` takes the save lock itself."""
    state = request.app.state

    def run() -> tuple[MovePlan, MoveResult]:
        plan = make_plan()
        _refuse_blocked(plan.blocked, update_paths)
        check(plan)
        return plan, apply_move(conn, state.paths, project, plan, update_paths)

    try:
        with state.lifecycle.working(), _typed_errors():
            plan, result = state.builds.run_if_no_build(project.id, run)
    except MoveIncomplete:
        state.hub.publish("file.tree_changed", {"project_id": project.id})  # some files are in other places now
        raise
    if result.moves:
        state.hub.publish("files.moved", {
            "project_id": project.id, "moves": [{"from": i.src, "to": i.dst} for i in result.moves],
            "edited": [{"path": path, "hash": hash} for path, hash in result.edited]})
    if result.main_files_moved:
        _main_files_changed(request, project.id)
    return plan, result


@router.post("/projects/{id}/files/move/preview")
def preview_move(project: Live, body: PreviewBody, request: Request, conn: Conn) -> PreviewOut:
    items = _items(body)
    unsaved, silent = _ask_windows(request, project.id)
    building = project.id in request.app.state.builds.busy_projects()
    with _typed_errors():
        plan = plan_move(conn, request.app.state.paths, project, items, body.on_clash, unsaved, silent, building)
    return PreviewOut(
        items=[MoveItem(src=i.src, dst=i.dst) for i in plan.items],
        clashes=[ClashOut(**asdict(c)) for c in plan.clashes],
        edits=[EditOut(path=e.path, line=e.line, before=e.before, after=e.after) for e in plan.paths.edits],
        unfixable=[UnfixableOut(**asdict(u)) for u in plan.paths.unfixable],
        unchecked=_unchecked(plan), blocked=[BlockOut(**asdict(b)) for b in plan.blocked], token=plan.token)


@router.post("/projects/{id}/files/move")
def move_files(project: Live, body: MoveBody, request: Request, conn: Conn) -> MoveOut:
    items = _items(body)
    unsaved, silent = _ask_windows(request, project.id)  # before the build lock: an answer can take seconds

    def check(plan: MovePlan) -> None:
        if plan.token != body.token:
            raise MoveChanged("Something has changed since the preview")
        if plan.clashes:
            raise TargetExists("Target already exists", {"path": plan.clashes[0].dst})

    plan, result = _move(
        request, conn, project,
        lambda: plan_move(conn, request.app.state.paths, project, items, body.on_clash, unsaved, silent),
        check, body.update_paths)
    return MoveOut(moves=[MoveItem(src=i.src, dst=i.dst) for i in result.moves],
                   edited=[EditedOut(path=path, hash=hash) for path, hash in result.edited],
                   kept_aside=[KeptOut(path=path, now=now) for path, now in result.kept_aside],
                   unchecked=_unchecked(plan))


def rename_one(request: Request, conn: sqlite3.Connection, project: Project, src: str, dst: str) -> None:
    """Rename or move one item without path updates. The windows are not asked: an open unsaved file can be renamed.
    There was no preview, so its errors are those of a plain rename."""
    root = Path(project.path)

    def check(plan: MovePlan) -> None:
        for clash in plan.clashes:
            taken = os.path.lexists(root / clash.dst)  # else by the unsaved work of a deleted file
            raise TargetExists("Target already exists" if taken else clash.why_not, {"path": dst})

    try:
        _move(request, conn, project, lambda: plan_move(conn, request.app.state.paths, project, [Item(src, dst)], {}),
              check, update_paths=False)
    except FileLocked as exc:
        raise FileLocked(exc.message, {"reason": "locked"}) from exc
    except MoveChanged as exc:  # another program was faster
        if os.path.lexists(root / src):
            raise TargetExists("Target already exists", {"path": dst}) from exc
        raise NotFound("File not found", {"path": src}) from exc
