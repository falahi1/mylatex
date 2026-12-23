"""Import a file into a project, with Replace / Keep both / Skip when the name is taken.

Never loses an existing file: the new bytes are fully written to a temp file first, the old bytes
go to history (text) or, after the swap, the Recycle Bin (anything else).
"""
import logging
import os
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Literal

from send2trash import send2trash

from studio.errors import (DiskFull, FileLocked, FileOperationFailed, FileTooLarge, NotFound, TargetExists,
                           TrashUnavailable)
from studio.files.atomic import TMP_SUFFIX, _is_disk_full, _replace_with_retry
from studio.files.classify import classify
from studio.files.history import record
from studio.files.ops import _DRIVE_FIXED, _drive_type
from studio.files.pathguard import canonical_rel, resolve_in_project, validate_name
from studio.files.save import _read_bytes_with_retry, _save_lock

MAX_UPLOAD_BYTES = 512 * 1024 * 1024
_CHUNK = 1024 * 1024
_ASIDE_SUFFIX = ".studio-old"

log = logging.getLogger(__name__)
# Serialises the exists-check and the final replace between uploads (and saves) in this process.
_finalize_lock = threading.Lock()

OnClash = Literal["ask", "replace", "keep_both", "skip"]


@dataclass
class UploadResult:
    path: str
    outcome: Literal["written", "replaced", "skipped"]


def _free_name(target: Path, taken: Callable[[Path], bool] = Path.exists, folder: bool = False) -> Path:
    stem, suffix = (target.name, "") if folder else (target.stem, target.suffix)  # a folder has no extension
    n = 2
    while True:
        candidate = target.with_name(f"{stem} ({n}){suffix}")
        validate_name(candidate.name)
        if not taken(candidate):
            return candidate
        n += 1


def _copy_to_temp(source: BinaryIO, tmp: Path) -> None:
    total = 0
    with open(tmp, "xb") as f:
        while chunk := source.read(_CHUNK):
            total += len(chunk)
            if total > MAX_UPLOAD_BYTES:
                raise FileTooLarge("The file is too large to import", {"limit_bytes": MAX_UPLOAD_BYTES})
            f.write(chunk)
        f.flush()
        os.fsync(f.fileno())


def _replace_non_source(tmp: Path, target: Path) -> None:
    """Swap tmp into target so that one of the two files always exists under a known name.

    The old file is renamed aside in the same folder, the new bytes take its name, and only then does
    the aside copy go to the Recycle Bin. If the swap fails the aside copy is renamed back. If only the
    Recycle Bin step fails, the aside copy stays in the folder and the failure is logged.
    """
    aside = target.with_name(f".{uuid.uuid4().hex}{_ASIDE_SUFFIX}")
    try:
        _replace_with_retry(target, aside)
    except FileLocked as exc:
        raise FileLocked(f"{target.name} is locked by another program", {"reason": "locked"}) from exc
    except OSError as exc:
        raise FileOperationFailed("The file could not be written", {"errno": exc.errno}) from exc
    try:
        _replace_with_retry(tmp, target)
    except BaseException as exc:
        try:
            os.replace(aside, target)
        except OSError:
            log.error("could not restore %s from %s", target.name, aside.name)
        if isinstance(exc, OSError):
            raise FileOperationFailed("The file could not be written", {"errno": exc.errno}) from exc
        raise
    try:
        send2trash(str(aside))
    except OSError as exc:
        log.warning("could not move the old copy of %s to the Recycle Bin; it is kept as %s (%s)",
                    target.name, aside.name, exc)


def write_upload(conn, paths, project_id: str, project_root: Path, rel_path: str, source: BinaryIO,
                 on_clash: OnClash) -> UploadResult:
    target = resolve_in_project(project_root, rel_path)
    validate_name(target.name)
    if not target.parent.is_dir():
        raise NotFound("Parent folder not found", {"path": rel_path})
    if target.is_dir():
        raise TargetExists("A folder with that name exists", {"path": rel_path})

    # Cheap decisions first, before any bytes are copied.
    if target.exists():
        if on_clash == "ask":
            raise TargetExists("A file with that name exists", {"path": rel_path})
        if on_clash == "skip":
            return UploadResult(canonical_rel(project_root, rel_path), "skipped")
        if on_clash == "replace" and classify(target.name) != "source" and _drive_type(target) != _DRIVE_FIXED:
            raise TrashUnavailable("Recycle Bin is not available on this drive", {"path": rel_path})

    # Same-folder temp with a short name, as in atomic.py (a long filename would overflow 255 characters).
    tmp = target.with_name(f".{uuid.uuid4().hex}{TMP_SUFFIX}")
    try:
        try:
            _copy_to_temp(source, tmp)
        except OSError as exc:
            if _is_disk_full(exc):
                raise DiskFull("Not enough disk space to import the file") from exc
            if isinstance(exc, PermissionError):
                raise FileLocked("The folder is locked or not writable", {"reason": "locked"}) from exc
            raise FileOperationFailed("The file could not be written", {"errno": exc.errno}) from exc

        with _save_lock, _finalize_lock:
            outcome: Literal["written", "replaced"] = "written"
            dest = target
            if target.exists():  # re-check: it may have appeared (or vanished) while copying
                if on_clash == "ask":
                    raise TargetExists("A file with that name exists", {"path": rel_path})
                if on_clash == "skip":
                    return UploadResult(canonical_rel(project_root, rel_path), "skipped")
                if on_clash == "keep_both":
                    dest = _free_name(target)
                else:
                    outcome = "replaced"
                    if classify(target.name) == "source":
                        old = _read_bytes_with_retry(target, canonical_rel(project_root, rel_path))  # FileLocked if another program holds it
                        record(conn, paths, project_id, canonical_rel(project_root, rel_path), old,
                               "before_upload")
                    else:
                        if _drive_type(target) != _DRIVE_FIXED:  # it appeared while copying
                            raise TrashUnavailable("Recycle Bin is not available on this drive", {"path": rel_path})
                        _replace_non_source(tmp, target)
                        return UploadResult(_rel_of(project_root, target.resolve()), outcome)
            try:
                _replace_with_retry(tmp, dest)  # FileLocked on a lock; original intact
            except OSError as exc:
                raise FileOperationFailed("The file could not be written", {"errno": exc.errno}) from exc
            return UploadResult(_rel_of(project_root, dest.resolve()), outcome)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            log.warning("could not remove temporary file %s", tmp.name)


def _rel_of(project_root: Path, path: Path) -> str:
    return os.path.relpath(path, Path(project_root).resolve()).replace("\\", "/")
