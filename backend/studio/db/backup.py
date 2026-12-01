import contextlib
import os
import shutil
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from studio.files.atomic import TMP_SUFFIX

_STAMP = "%Y%m%dT%H%M%S%fZ"


def _now() -> str:
    return datetime.now(UTC).strftime(_STAMP)


def _backups(backups_dir: Path) -> list[Path]:
    """Backup files, newest first (the UTC stamp sorts lexicographically)."""
    return sorted(backups_dir.glob("app-*.db"), reverse=True)


def backup_database(db_file: Path, backups_dir: Path, keep: int = 3) -> Path | None:
    if not db_file.exists():
        return None
    backups_dir.mkdir(parents=True, exist_ok=True)
    target = backups_dir / f"app-{_now()}.db"
    # Written under a temp name that _backups never matches, then renamed: a partial copy never counts.
    tmp = backups_dir / f".{uuid.uuid4().hex}{TMP_SUFFIX}"
    try:
        src = sqlite3.connect(db_file)
        try:
            dst = sqlite3.connect(tmp)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    for old in _backups(backups_dir)[keep:]:
        old.unlink(missing_ok=True)
    return target


def database_ok(db_file: Path) -> bool:
    try:
        conn = sqlite3.connect(db_file)
        try:
            row = conn.execute("PRAGMA quick_check").fetchone()
        finally:
            conn.close()
    except sqlite3.DatabaseError:
        return False
    return row is not None and row[0] == "ok"


def recover_database(db_file: Path, backups_dir: Path) -> Literal["ok", "missing", "restored", "reset"]:
    if not db_file.exists():
        return "missing"
    if database_ok(db_file):
        return "ok"
    stamp = _now()
    damaged = db_file.with_name(f"{db_file.name}.damaged-{stamp}")
    db_file.replace(damaged)
    for suffix in ("-wal", "-shm"):  # stale journals must not follow a restored file
        side = db_file.with_name(db_file.name + suffix)
        if side.exists():
            side.replace(damaged.with_name(damaged.name + suffix))
    for backup in _backups(backups_dir) if backups_dir.is_dir() else []:
        if not database_ok(backup):
            continue
        shutil.copyfile(backup, db_file)
        if database_ok(db_file):
            return "restored"
        with contextlib.suppress(OSError):
            db_file.unlink()
    return "reset"
