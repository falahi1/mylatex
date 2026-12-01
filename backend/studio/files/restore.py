"""Decide what to do with each saved draft when a project is opened (crash recovery).

A draft is never dropped unless its text equals the file on disk; anything doubtful is a conflict.
"""
import json
from dataclasses import dataclass
from pathlib import Path

from studio.config import AppPaths
from studio.errors import Unencodable
from studio.files.atomic import hash_bytes
from studio.files.drafts import Draft, _file, clear_draft, list_drafts
from studio.files.pathguard import resolve_in_project
from studio.files.save import _read_bytes_with_retry
from studio.files.textcodec import encode


@dataclass
class DraftCheck:
    path: str
    action: str  # restore | drop | conflict | file_deleted | folder_missing
    content: str
    base_hash: str | None
    disk_hash: str | None
    encoding: str
    eol: str
    saved_at: str


def _disk_bytes(root: Path, rel_path: str) -> tuple[bool, bytes | None]:
    """(readable, bytes); bytes None means the file does not exist. Unreadable means conflict."""
    try:
        target = resolve_in_project(root, rel_path)
        if target.is_dir():
            return False, None
        return True, _read_bytes_with_retry(target)
    except FileNotFoundError:
        return True, None
    except Exception:  # locked, unreadable or rejected by the path guard: never drop on doubt
        return False, None


def _draft_unchanged(paths: AppPaths, project_id: str, d: Draft) -> bool:
    """The draft file still holds exactly the draft that was compared (re-read just before clearing)."""
    try:
        return Draft(**json.loads(_file(paths, project_id, d.rel_path).read_text(encoding="utf-8"))) == d
    except (ValueError, TypeError, OSError, RecursionError):
        return False


def check_drafts(paths: AppPaths, project_id: str, project_root: Path | None) -> list[DraftCheck]:
    drafts = list_drafts(paths, project_id)
    missing = project_root is None or not Path(project_root).is_dir()
    out = []
    for d in drafts:
        def make(action: str, disk_hash: str | None = None) -> DraftCheck:
            return DraftCheck(d.rel_path, action, d.content, d.base_hash, disk_hash,
                              d.encoding, d.eol, d.saved_at)
        if missing:
            out.append(make("folder_missing"))
            continue
        readable, data = _disk_bytes(Path(project_root), d.rel_path)
        if not readable:
            out.append(make("conflict"))
            continue
        disk_hash = hash_bytes(data) if data is not None else None
        if data is not None:
            try:
                if hash_bytes(encode(d.content, d.encoding, d.eol)) == disk_hash:  # type: ignore[arg-type]
                    if not _draft_unchanged(paths, project_id, d):  # a newer draft arrived: keep it
                        out.append(make("conflict", disk_hash))
                        continue
                    clear_draft(paths, project_id, d.rel_path)
                    out.append(make("drop", disk_hash))
                    continue
            except Unencodable:
                pass  # cannot equal the disk file; fall through to the base-hash rules
        if disk_hash == d.base_hash:
            out.append(make("restore", disk_hash))
        elif data is None:
            out.append(make("file_deleted"))
        else:
            out.append(make("conflict", disk_hash))
    return out
