import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from studio.config import AppPaths
from studio.errors import NotFound
from studio.files.atomic import atomic_write_bytes, hash_bytes


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def record(conn: sqlite3.Connection, paths: AppPaths, project_id: str, rel_path: str,
           data: bytes, reason: str) -> str:
    """Store data as a history entry; the row is durable on return (autocommit)."""
    content_hash = hash_bytes(data)
    blob = paths.history / project_id / content_hash
    if not blob.exists():
        blob.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(blob, data)
    entry_id = uuid.uuid4().hex
    conn.execute(
        "INSERT INTO history_entries (id, project_id, rel_path, content_hash, blob_path, size, created_at, reason) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (entry_id, project_id, rel_path, content_hash, str(blob), len(data), _now_iso(), reason),
    )
    return entry_id


@dataclass
class HistoryEntry:
    id: str
    rel_path: str
    size: int
    created_at: str
    reason: str


def _entry(row: sqlite3.Row) -> HistoryEntry:
    return HistoryEntry(row["id"], row["rel_path"], row["size"], row["created_at"], row["reason"])


def list_entries(conn: sqlite3.Connection, project_id: str, rel_path: str) -> list[HistoryEntry]:
    """Entries for one file, newest first."""
    rows = conn.execute(
        "SELECT id, rel_path, size, created_at, reason FROM history_entries "
        "WHERE project_id=? AND rel_path=? ORDER BY created_at DESC, rowid DESC", (project_id, rel_path)).fetchall()
    return [_entry(r) for r in rows]


def read_entry(conn: sqlite3.Connection, paths: AppPaths, project_id: str,
               entry_id: str) -> tuple[HistoryEntry, bytes]:
    row = conn.execute(
        "SELECT id, rel_path, size, created_at, reason, content_hash FROM history_entries "
        "WHERE id=? AND project_id=?", (entry_id, project_id)).fetchone()
    if row is None:
        raise NotFound("History entry not found", {"id": entry_id})
    try:
        data = (paths.history / project_id / row["content_hash"]).read_bytes()
    except FileNotFoundError as exc:
        raise NotFound("The saved copy for this history entry is missing", {"id": entry_id}) from exc
    return _entry(row), data


def prune(conn: sqlite3.Connection, paths: AppPaths, project_id: str,
          max_age_days: int = 90, max_bytes: int = 500 * 1024 * 1024) -> int:
    """Drop old history rows and unreferenced blobs; returns rows removed.

    The newest row per rel_path (ordered by created_at, then rowid) is never removed.
    The size limit sums row sizes, so it is conservative when blobs are shared.
    """
    rows = conn.execute(
        "SELECT rowid AS rid, id, rel_path, content_hash, size, created_at FROM history_entries "
        "WHERE project_id=? ORDER BY created_at, rowid", (project_id,)).fetchall()
    newest = {r["rel_path"]: r["id"] for r in rows}  # later rows overwrite earlier ones
    protected = set(newest.values())
    cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()

    doomed = [r for r in rows if r["id"] not in protected and r["created_at"] < cutoff]
    doomed_ids = {r["id"] for r in doomed}
    total = sum(r["size"] for r in rows if r["id"] not in doomed_ids)
    for r in rows:  # oldest first
        if total <= max_bytes:
            break
        if r["id"] in protected or r["id"] in doomed_ids:
            continue
        doomed.append(r)
        doomed_ids.add(r["id"])
        total -= r["size"]
    if not doomed:
        return 0

    conn.execute("BEGIN")
    try:
        conn.executemany("DELETE FROM history_entries WHERE id=?", [(i,) for i in doomed_ids])
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise

    for h in {r["content_hash"] for r in doomed}:
        still_used = conn.execute(
            "SELECT 1 FROM history_entries WHERE project_id=? AND content_hash=? LIMIT 1",
            (project_id, h)).fetchone()
        if not still_used:
            (paths.history / project_id / h).unlink(missing_ok=True)
    return len(doomed_ids)
