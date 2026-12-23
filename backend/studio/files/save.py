"""Read and save protocol (spec C.5): conflict detection, history, atomic replace."""
import logging
import os
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from studio.config import AppPaths
from studio.errors import CloudFileUnavailable, Conflict, FileLocked, FileTooLarge, NotFound, NotText, TargetExists
from studio.files.atomic import RETRY_DELAYS_S, atomic_write_bytes, hash_bytes
from studio.files.cloud import is_cloud_only, unavailable_message
from studio.files.drafts import clear_draft
from studio.files.history import prune, record
from studio.files.pathguard import canonical_rel, resolve_in_project
from studio.files.textcodec import decode, encode

MAX_TEXT_BYTES = 50 * 1024 * 1024
_RECENT_TTL_S = 10.0

_save_lock = threading.Lock()
log = logging.getLogger(__name__)


@dataclass
class TextFile:
    rel_path: str
    content: str
    hash: str
    encoding: str
    eol: str
    warnings: list[str] = field(default_factory=list)


@dataclass
class SaveResult:
    hash: str
    history_id: str | None


class RecentWrites:
    """Remembers (path, hash) of the app's own writes so the watcher can ignore them."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[tuple[str, str], float] = {}

    @staticmethod
    def _key(path: Path, hash: str) -> tuple[str, str]:
        return os.path.normcase(str(path)), hash

    def note(self, path: Path, hash: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._items = {k: t for k, t in self._items.items() if now - t < _RECENT_TTL_S}
            self._items[self._key(path, hash)] = now

    def was_own(self, path: Path, hash: str) -> bool:
        now = time.monotonic()
        with self._lock:
            t = self._items.get(self._key(path, hash))
            return t is not None and now - t < _RECENT_TTL_S


recent_writes = RecentWrites()


def _with_lock_retry(target: Path, action, rel_path: str | None = None):
    """Run action(target), retrying briefly on PermissionError (antivirus/sync locks), else FileLocked."""
    for delay in (*RETRY_DELAYS_S, None):
        try:
            return action(target)
        except PermissionError as exc:
            if delay is None:
                raise FileLocked(f"{target.name} is locked by another program",
                                 {"reason": "locked"}) from exc
            time.sleep(delay)
        except FileNotFoundError:
            raise
        except OSError as exc:
            # [T] A cloud-only file read while the OneDrive app is closed fails at once with errno 22.
            if is_cloud_only(target):
                raise CloudFileUnavailable(unavailable_message(target.name), {"path": rel_path or target.name}) from exc
            raise
    raise AssertionError("unreachable")


def _read_bytes_with_retry(target: Path, rel_path: str | None = None) -> bytes:
    return _with_lock_retry(target, Path.read_bytes, rel_path)


def ensure_readable(target: Path, rel_path: str | None = None) -> None:
    """Raise FileLocked if target stays unreadable after the usual retries."""
    _with_lock_retry(target, lambda p: p.open("rb").close(), rel_path)


def read_text(project_root: Path, rel_path: str) -> TextFile:
    target = resolve_in_project(project_root, rel_path, must_exist=True)
    if target.is_dir():
        raise NotText("A folder is not a text file", {"path": rel_path})
    try:
        if target.stat().st_size > MAX_TEXT_BYTES:
            raise FileTooLarge("File is too large to open as text", {"path": rel_path})
        data = _read_bytes_with_retry(target, canonical_rel(project_root, rel_path))
    except FileNotFoundError:  # it went after the check above
        raise NotFound("File not found", {"path": rel_path}) from None
    if len(data) > MAX_TEXT_BYTES:
        raise FileTooLarge("File is too large to open as text", {"path": rel_path})
    decoded = decode(data)
    return TextFile(canonical_rel(project_root, rel_path), decoded.text, hash_bytes(data), decoded.encoding,
                    decoded.eol, decoded.warnings)


def _read_current(target: Path, rel_path: str) -> bytes | None:
    if target.is_dir():
        raise TargetExists("A folder with that name exists", {"path": target.name})
    try:
        return _read_bytes_with_retry(target, rel_path)
    except FileNotFoundError:
        return None


def save_text(conn: sqlite3.Connection, paths: AppPaths, project_id: str, project_root: Path,
              rel_path: str, content: str, base_hash: str | None,
              encoding: str, eol: str, keep_draft: bool = False) -> SaveResult:
    """keep_draft: a write that is not the user's own save (an agent's) leaves the file's draft alone."""
    target = resolve_in_project(project_root, rel_path)
    rel_path = canonical_rel(project_root, rel_path)  # history and draft key: one spelling per file
    data = encode(content, encoding, eol)  # raises Unencodable before anything is touched
    if len(data) > MAX_TEXT_BYTES:  # a file we could save but never reopen is a trap
        raise FileTooLarge("Content is too large to save as text", {"path": rel_path})
    new_hash = hash_bytes(data)

    with _save_lock:
        current = _read_current(target, rel_path)
        disk_hash = None if current is None else hash_bytes(current)
        if disk_hash != base_hash:
            raise Conflict("File changed on disk", {"disk_hash": disk_hash})
        history_id = None
        if current is None:
            if not target.parent.is_dir():
                raise NotFound("Parent folder not found", {"path": rel_path})
        else:
            if not os.access(target, os.W_OK):
                raise FileLocked(f"{target.name} is read-only", {"reason": "read_only"})
            history_id = record(conn, paths, project_id, rel_path, current, "before_save")
        recent_writes.note(target, new_hash)
        atomic_write_bytes(target, data)
        # The file is saved. Housekeeping failures must not report the save as failed.
        # prune runs inside the lock so it cannot delete a blob record() is about to reuse.
        try:
            prune(conn, paths, project_id)
        except (OSError, sqlite3.Error):
            log.exception("history prune failed after save of %s", rel_path)

    if keep_draft:
        return SaveResult(new_hash, history_id)
    try:
        clear_draft(paths, project_id, rel_path)
    except OSError:
        log.exception("draft cleanup failed after save of %s", rel_path)
    return SaveResult(new_hash, history_id)


@dataclass
class SaveItem:
    path: str
    content: str
    base_hash: str | None
    encoding: str
    eol: str


@dataclass
class SavedFile:
    path: str
    hash: str
    history_id: str | None


@dataclass
class ConflictInfo:
    path: str
    disk_hash: str | None


@dataclass
class SaveAllResult:
    saved: list[SavedFile]
    conflict: ConflictInfo | None


def save_all(conn: sqlite3.Connection, paths: AppPaths, project_id: str, project_root: Path,
             items: list[SaveItem]) -> SaveAllResult:
    """Save several files in order. If any base_hash is stale nothing is written; a conflict that
    appears mid-way stops the run and reports what was already saved."""
    for item in items:
        target = resolve_in_project(project_root, item.path)
        current = _read_current(target, canonical_rel(project_root, item.path))
        disk_hash = None if current is None else hash_bytes(current)
        if disk_hash != item.base_hash:
            return SaveAllResult([], ConflictInfo(canonical_rel(project_root, item.path), disk_hash))
    saved: list[SavedFile] = []
    for item in items:
        try:
            r = save_text(conn, paths, project_id, project_root, item.path, item.content, item.base_hash,
                          item.encoding, item.eol)
        except Conflict as exc:
            return SaveAllResult(saved, ConflictInfo(canonical_rel(project_root, item.path),
                                                     exc.detail["disk_hash"]))
        saved.append(SavedFile(canonical_rel(project_root, item.path), r.hash, r.history_id))
    return SaveAllResult(saved, None)
