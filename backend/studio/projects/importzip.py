"""Importing a ZIP as a new Restricted project (spec 5.4): unpacked beside its destination, then renamed into place.

Until then everything is in one folder named `.mylatex-import-<8 hex>`, noted in `<data>/imports/<8 hex>.json` before
it is made. Only such a folder is ever deleted here, and only `_remove_folder` deletes."""
import copy
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import stat
import time
import zipfile
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from studio.config import AppPaths
from studio.errors import (DiskFull, FileLocked, FileOperationFailed, ImportCancelled, NoTexFiles, TargetExists,
                           ZipRefused)
from studio.files.atomic import RETRY_DELAYS_S, _is_disk_full, atomic_write_bytes
from studio.files.drafts import adopt_orphan_drafts
from studio.files.move import _length
from studio.files.pathguard import is_absolute_with_drive, resolve_in_project
from studio.projects.overlap import overlaps
from studio.projects.registry import Project, _register, _rename_retrying, check_new_folder
from studio.projects.zipcheck import MAX_FOLDER_PATH, ZipLimits, ZipPlan, _refuse, check_zip, open_zip

log = logging.getLogger(__name__)

_CHUNK = 1024 * 1024
_PREFIX = ".mylatex-import-"
_KEY = re.compile(r"[0-9a-f]{8}")
_ERROR_FILENAME_EXCED_RANGE = 206
_ERRORS_OF_LONG_PATHS = (3, 123)  # ERROR_PATH_NOT_FOUND, ERROR_INVALID_NAME: also have other causes

# Keys of the imports this process is doing: the sweep at startup runs beside the first requests.
_running: set[str] = set()


@contextmanager
def _typed_errors() -> Iterator[None]:
    """What Windows and the database raise becomes an answer that says so."""
    try:
        yield
    except sqlite3.Error as exc:
        log.exception("an imported project could not be registered")
        raise FileOperationFailed("The project could not be added to the project list") from exc
    except OSError as exc:
        if _is_disk_full(exc):
            raise DiskFull("Not enough disk space to import the ZIP") from exc
        if isinstance(exc, PermissionError):
            raise FileLocked("The folder is locked or not writable", {"reason": "locked"}) from exc
        log.exception("a ZIP import failed")
        raise FileOperationFailed("The ZIP could not be imported", {"errno": exc.errno}) from exc


@_typed_errors()
def check_target(conn: sqlite3.Connection, paths: AppPaths, parent: Path, name: str) -> Path:
    """The folder the import will make, by its real path. An existing one is refused, even if it is empty."""
    folder = check_new_folder(conn, paths, parent, name)
    folder = folder.parent.resolve() / name
    if os.path.lexists(folder):
        raise TargetExists("A folder with this name already exists", {"path": str(folder)})
    return folder


@_typed_errors()
def import_zip(conn: sqlite3.Connection, paths: AppPaths, source: BinaryIO, parent: Path, name: str, *,
               confirm_no_tex: bool, cancelled: Callable[[], bool], progress: Callable[[int, int], None],
               limits: ZipLimits = ZipLimits()) -> tuple[Project, str | None]:
    """Import the ZIP in `source` as the project `name` in `parent`: all of it or nothing. Returns the project and an
    example of a file name that may have been read wrongly. `progress` gets the bytes unpacked and their total;
    `cancelled` is asked before each chunk, and no longer once the folder has its final name."""
    folder = check_target(conn, paths, parent, name)
    notes = paths.data / "imports"
    while True:
        key = secrets.token_hex(4)
        temp, note = folder.parent / (_PREFIX + key), notes / f"{key}.json"
        if not os.path.lexists(temp) and not os.path.lexists(note):
            break
    _stop_if(cancelled)
    with open_zip(source, limits) as zf:
        _stop_if(cancelled)
        plan = check_zip(zf, max(_length(temp), _length(folder)), limits, free_bytes=_free_bytes(folder.parent))
        _stop_if(cancelled)
        if not plan.has_tex and not confirm_no_tex:
            raise NoTexFiles("This ZIP has no .tex files", {"path": str(folder)})
        folder.parent.mkdir(parents=True, exist_ok=True)  # may be missing only if it is the default folder
        notes.mkdir(exist_ok=True)
        made = False
        _running.add(key)
        try:
            atomic_write_bytes(note, json.dumps({"path": str(temp)}).encode("utf-8"))
            _make_folder(temp)
            made = True
            identity = os.lstat(temp)
            _unpack(zf, plan, temp, limits, cancelled, progress)
            check_target(conn, paths, parent, name)  # again: the rules may have come to refuse it meanwhile
            _stop_if(cancelled)
            try:
                _rename_retrying(temp, folder)  # fails if the name exists, whatever has it
            except FileExistsError:
                raise TargetExists("A folder with this name already exists", {"path": str(folder)}) from None
            try:
                project = _register(conn, folder, name, "restricted")
            except BaseException:
                _take_back(conn, folder, temp, identity)
                raise
        except BaseException:
            if made:
                _remove_noted(temp, note)
            else:  # whatever has that name is not this import's
                _drop_note(note)
            raise
        finally:
            _running.discard(key)
    _drop_note(note)
    try:
        adopt_orphan_drafts(conn, paths, project.id, folder)
    except Exception:  # the project is complete; the drafts stay where they are
        log.exception("the drafts of an earlier project in %s could not be adopted", folder)
    return project, plan.guessed_name


def _stop_if(cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise ImportCancelled("The import was cancelled")


def _free_bytes(folder: Path) -> int:
    """The free space on the folder's drive; the folder itself may be missing."""
    return shutil.disk_usage(next((p for p in (folder, *folder.parents) if p.is_dir()), folder)).free


# ---- Unpacking ----------------------------------------------------------------------------------

def _is_too_long(exc: OSError, path: Path) -> bool:
    return exc.winerror == _ERROR_FILENAME_EXCED_RANGE or (
        exc.winerror in _ERRORS_OF_LONG_PATHS and _length(path) > MAX_FOLDER_PATH)


def _too_long(entries: list[str]) -> ZipRefused:
    return _refuse("path_too_long", "The ZIP holds a path that is too long", entries)


def _make_folder(temp: Path) -> None:
    try:
        os.mkdir(temp)
    except OSError as exc:
        if _is_too_long(exc, temp):
            raise _too_long([]) from exc
        raise


@contextmanager
def _creating(rel: str, path: Path) -> Iterator[None]:
    try:
        yield
    except OSError as exc:
        # Such as a name that is the 8.3 short name of another. For a file where a folder is, it is a PermissionError.
        if isinstance(exc, FileExistsError) or (isinstance(exc, PermissionError) and os.path.lexists(path)):
            raise _refuse("duplicate", "The ZIP holds names that Windows can't tell apart", [rel]) from exc
        if _is_too_long(exc, path):
            raise _too_long([rel]) from exc
        raise


def _unpack(zf: zipfile.ZipFile, plan: ZipPlan, folder: Path, limits: ZipLimits, cancelled: Callable[[], bool],
            progress: Callable[[int, int], None]) -> None:
    """Write what the plan lists into `folder`, holding the bytes that really come out against the limits and the
    declared sizes."""
    progress(0, plan.total_bytes)
    for rel in plan.folders:
        _stop_if(cancelled)
        target = resolve_in_project(folder, rel)
        with _creating(rel, target):
            os.mkdir(target)
    total = 0
    for entry in plan.files:
        declared, packed = entry.info.file_size, entry.info.compress_size
        info = copy.copy(entry.info)
        info.file_size = 1 << 62  # zipfile stops at this size: with the declared one it would hide any further data
        target = resolve_in_project(folder, entry.rel)
        with _creating(entry.rel, target):
            out = open(target, "xb")
        size = 0
        try:
            with out, zf.open(info) as data:
                while True:
                    _stop_if(cancelled)
                    chunk = data.read(_CHUNK)  # empty only at the end, where zipfile has compared the checksum
                    if not chunk:
                        break
                    size += len(chunk)
                    total += len(chunk)
                    if size > limits.file_bytes:
                        raise _refuse("file_too_large", "The ZIP holds a file that is too large", [entry.rel],
                                      limits.file_bytes)
                    if total > limits.total_bytes:
                        raise _refuse("too_large", "The ZIP's contents are too large", limit=limits.total_bytes)
                    if size > limits.ratio_from_bytes and size > limits.ratio * packed:
                        raise _refuse("ratio", "The ZIP holds a file that is packed suspiciously tightly",
                                      [entry.rel], limits.ratio)
                    if size > declared:
                        break
                    out.write(chunk)
                    progress(total, plan.total_bytes)
        except (zipfile.BadZipFile, zlib.error, EOFError) as exc:
            raise _refuse("damaged", "The ZIP is damaged", [entry.rel]) from exc
        if size != declared:
            raise _refuse("damaged", "The ZIP is damaged", [entry.rel])


# ---- Cleaning up --------------------------------------------------------------------------------

def _take_back(conn: sqlite3.Connection, folder: Path, temp: Path, identity: os.stat_result) -> None:
    """Registering failed: give the folder its temporary name again, to be deleted under that. It keeps its final
    name if it isn't certainly the one this import made, or if a project is registered there after all."""
    try:
        if identity.st_ino and os.path.samestat(identity, os.lstat(folder)) and not any(
                overlaps(folder, row["path"]) for row in conn.execute("SELECT path FROM projects")):
            _rename_retrying(folder, temp)
            return
    except (OSError, sqlite3.Error):
        log.exception("an imported folder could not be taken back")
    log.warning("the import failed, but %s was left in place", folder)


def _remove_folder(folder: Path) -> bool:
    """Delete an import's temporary folder, without the Recycle Bin. True if it is gone; False if it is still there,
    isn't a folder of ours (a file, a link or a junction) or is on a drive that is missing. Links and junctions in it
    are removed as links, never followed (shutil.rmtree)."""
    if not (folder.name.startswith(_PREFIX) and _KEY.fullmatch(folder.name.removeprefix(_PREFIX))):
        return False
    for wait_s in (*RETRY_DELAYS_S, None):
        try:
            found = os.lstat(folder)
        except FileNotFoundError:
            return os.path.exists(folder.anchor)
        if not stat.S_ISDIR(found.st_mode) or os.path.isjunction(folder):
            return False
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.lexists(folder):
            return True
        if wait_s is not None:
            time.sleep(wait_s)  # held briefly, by an antivirus or the indexer
    return False


def _remove_noted(folder: Path, note: Path) -> None:
    """The note stays as long as the folder does, so that the next start tries again. Never raises."""
    try:
        if _remove_folder(folder):
            _drop_note(note)
            return
    except OSError:
        log.exception("deleting an import's temporary folder failed")
    log.warning("the temporary folder %s of an import was not deleted", folder)


def _drop_note(note: Path) -> None:
    try:
        note.unlink(missing_ok=True)
    except OSError:  # harmless: it names a folder that doesn't exist
        log.warning("could not remove the note %s", note.name, exc_info=True)


def _noted_folder(note: Path) -> Path | None:
    """The folder a note names, if the note is one of ours and names its own folder."""
    if not _KEY.fullmatch(note.stem):
        return None
    try:
        path = json.loads(note.read_bytes())["path"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None
    if not isinstance(path, str) or "\0" in path or not is_absolute_with_drive(path):
        return None
    folder = Path(path)
    return folder if folder.name == _PREFIX + note.stem else None


def sweep_imports(paths: AppPaths) -> None:
    """At startup: delete the noted folders that a crash left. The instance lock (instance.py) means that no other
    backend uses this data folder, so a noted folder is a leftover unless an import of this process has it."""
    for note in sorted((paths.data / "imports").glob("*.json")):
        if note.stem in _running:  # before the note is read: a finished import has removed it by now
            continue
        folder = _noted_folder(note)
        if folder is not None:
            _remove_noted(folder, note)
        elif os.path.lexists(note):
            log.warning("the import note %s is damaged or not ours; ignored", note.name)
