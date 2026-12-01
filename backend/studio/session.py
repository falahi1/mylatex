"""Session record: which projects and tabs were open, so the next start can offer to reopen them."""
import logging
from datetime import datetime, timezone

from pydantic import BaseModel, Field, ValidationError

from studio.config import AppPaths
from studio.files.atomic import atomic_write_bytes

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
