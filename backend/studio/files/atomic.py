import errno
import hashlib
import logging
import os
import time
import uuid
from pathlib import Path

from studio.errors import DiskFull, FileLocked, FileOperationFailed

log = logging.getLogger(__name__)
TMP_SUFFIX = ".studio-tmp"
SIDE_NAME_LENGTH = 24  # of the name of a temporary or set-aside file, see `side_name`
RETRY_DELAYS_S = (0.1, 0.5)
_DISK_FULL_WINERRORS = (39, 112)  # ERROR_HANDLE_DISK_FULL, ERROR_DISK_FULL


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def side_name(suffix: str) -> str:
    """A free name for a file kept beside another for a moment. It is short, and does not grow with the other's
    name, so that it fits where that one does; 48 random bits keep it unique."""
    return f".{uuid.uuid4().hex[:12]}{suffix}"


def _is_disk_full(exc: OSError) -> bool:
    return exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) in _DISK_FULL_WINERRORS


def _replace_with_retry(tmp: Path, target: Path) -> None:
    for delay in RETRY_DELAYS_S:
        try:
            os.replace(tmp, target)
            return
        except PermissionError:
            time.sleep(delay)
    try:
        os.replace(tmp, target)
    except PermissionError as exc:
        raise FileLocked(f"{target.name} is locked by another program", {"reason": "locked"}) from exc


def atomic_write_bytes(target: Path, data: bytes) -> None:
    """Replace target with data, or leave target unchanged."""
    target = Path(target)
    tmp = target.with_name(side_name(TMP_SUFFIX))
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        _replace_with_retry(tmp, target)
    except OSError as exc:
        if _is_disk_full(exc):
            raise DiskFull("Not enough disk space to save") from exc
        if isinstance(exc, PermissionError):
            raise FileLocked(f"{target.name} cannot be written (locked or not permitted)",
                             {"reason": "locked"}) from exc
        raise FileOperationFailed("The file could not be written", {"errno": exc.errno}) from exc
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        except OSError:  # never mask the original error with a cleanup failure
            log.warning("could not remove temporary file %s", tmp.name)
