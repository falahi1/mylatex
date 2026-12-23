"""Session record: which projects and tabs were open, so the next start can offer to reopen them."""
import logging
import os
from datetime import datetime, timezone

from pydantic import BaseModel, Field, ValidationError

from studio.config import AppPaths
from studio.files.atomic import atomic_write_bytes
from studio.files.pathguard import path_mover

log = logging.getLogger(__name__)

SESSION_MAX_BYTES = 1048576


class TabState(BaseModel):
    path: str
    line: int = Field(ge=1)
    column: int = Field(ge=1)
    scroll_top: float = Field(ge=0)


class Layout(BaseModel):
    tree_px: int = Field(default=200, ge=0)
    tree_visible: bool = True
    pdf_px: int = Field(default=0, ge=0)  # 0 means 42 % of the width
    bottom_px: int = Field(default=104, ge=0)
    bottom_visible: bool = True
    bottom_user_set: bool = False


class WindowState(BaseModel):
    project_id: str
    tabs: list[TabState] = Field(max_length=100)
    active_tab: str | None
    layout: Layout | None = None


class Session(BaseModel):
    windows: list[WindowState] = Field(max_length=20)


def load_session(paths: AppPaths) -> Session | None:
    try:
        raw = paths.session_file.read_bytes()
    except FileNotFoundError:
        return None
    try:
        return Session.model_validate_json(raw)
    except ValidationError:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        aside = paths.session_file.with_name(f"{paths.session_file.name}.damaged-{stamp}")
        log.warning("session file is damaged; moved to %s", aside.name)
        paths.session_file.replace(aside)
        return None


def save_session(paths: AppPaths, s: Session) -> None:
    atomic_write_bytes(paths.session_file, s.model_dump_json().encode("utf-8"))


def move_session_paths(paths: AppPaths, project_id: str, moves: list[tuple[str, str]]) -> bytes | None:
    """Point the project's stored tabs at the new paths. Returns the file's previous bytes, or None if it was not
    changed. A damaged file is left for `load_session`."""
    try:
        before = paths.session_file.read_bytes()
        session = Session.model_validate_json(before)
    except (FileNotFoundError, ValidationError):
        return None
    move = path_mover(moves)
    changed = False
    for window in session.windows:
        if window.project_id != project_id:
            continue
        new_paths = [move(tab.path) for tab in window.tabs]
        arrived = {os.path.normcase(new) for tab, new in zip(window.tabs, new_paths) if new != tab.path}
        if arrived:
            # A tab already at the new path showed the file that was replaced.
            window.tabs = [tab.model_copy(update={"path": new}) for tab, new in zip(window.tabs, new_paths)
                           if new != tab.path or os.path.normcase(new) not in arrived]
        active = window.active_tab and move(window.active_tab)
        changed = changed or bool(arrived) or active != window.active_tab
        window.active_tab = active
    if not changed:
        return None
    save_session(paths, session)
    return before
