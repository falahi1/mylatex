"""Build and problem rows. Every function commits before it returns."""
import json
import sqlite3
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from pathlib import Path

from studio.config import AppPaths
from studio.diagnostics.problems import Problem

MAX_PROBLEMS = 2000
_SEVERITY_RANK = {"error": 0, "warning": 1, "info": 2}
ACTIVE = ("queued", "preparing", "running", "parsing")
TERMINAL = ("succeeded", "succeeded_with_warnings", "failed", "cancelled", "timed_out")
_FIELDS = ("failure_code", "exit_code", "started_at", "finished_at", "pdf_preview_path",
           "error_count", "warning_count")


@dataclass
class BuildRow:
    id: str
    project_id: str
    root: str
    engine: str
    status: str
    failure_code: str | None
    exit_code: int | None
    created_at: str
    started_at: str | None
    finished_at: str | None
    pdf_preview_path: str | None
    error_count: int
    warning_count: int


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row(r: sqlite3.Row) -> BuildRow:
    # Columns added by migration 0004 (root_id, profile_id, ...) are read by the later profile tasks.
    return BuildRow(**{f.name: r[f.name] for f in fields(BuildRow)})


def create_build(conn: sqlite3.Connection, id: str, project_id: str, root: str, engine: str) -> BuildRow:
    conn.execute("INSERT INTO builds (id, project_id, root, engine, status, created_at) "
                 "VALUES (?, ?, ?, ?, 'queued', ?)", (id, project_id, root, engine, _now()))
    return get_build(conn, id)


def set_status(conn: sqlite3.Connection, id: str, status: str, **fields) -> None:
    unknown = set(fields) - set(_FIELDS)
    if unknown:
        raise ValueError(f"Unknown build fields: {sorted(unknown)}")
    if status == "running":
        fields.setdefault("started_at", _now())
    elif status in TERMINAL:
        fields.setdefault("finished_at", _now())
    cols = ["status = ?", *(f"{k} = ?" for k in fields)]
    conn.execute(f"UPDATE builds SET {', '.join(cols)} WHERE id = ?", (status, *fields.values(), id))


def get_build(conn: sqlite3.Connection, id: str) -> BuildRow | None:
    r = conn.execute("SELECT * FROM builds WHERE id = ?", (id,)).fetchone()
    return _row(r) if r else None


def list_builds(conn: sqlite3.Connection, project_id: str, limit: int = 50) -> list[BuildRow]:
    rows = conn.execute("SELECT * FROM builds WHERE project_id = ? "
                        "ORDER BY created_at DESC, rowid DESC LIMIT ?", (project_id, limit)).fetchall()
    return [_row(r) for r in rows]


def save_problems(conn: sqlite3.Connection, id: str, problems: list[Problem]) -> None:
    """Store at most MAX_PROBLEMS: errors first, then warnings, then info, each in log order."""
    ordered = sorted(problems, key=lambda p: _SEVERITY_RANK.get(p.severity, len(_SEVERITY_RANK)))
    rows = [(id, p.severity, p.category, p.file, p.line, p.message, p.raw_excerpt,
             None if p.detail is None else json.dumps(p.detail))
            for p in ordered[:MAX_PROBLEMS]]
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DELETE FROM problems WHERE build_id = ?", (id,))
        conn.executemany("INSERT INTO problems (build_id, severity, category, file, line, message, "
                         "raw_excerpt, detail_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def get_problems(conn: sqlite3.Connection, id: str) -> list[Problem]:
    rows = conn.execute("SELECT * FROM problems WHERE build_id = ? ORDER BY id", (id,)).fetchall()
    return [Problem(r["severity"], r["category"], r["file"], r["line"], r["message"], r["raw_excerpt"],
                    _detail(r["detail_json"]))
            for r in rows]


def _detail(text: str | None) -> dict | None:
    """The stored detail, or None if it is absent, not JSON or not an object."""
    if text is None:
        return None
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def mark_interrupted(conn: sqlite3.Connection) -> int:
    """After a restart no build is still running: fail every one that was not finished."""
    marks = ",".join("?" * len(ACTIVE))
    cur = conn.execute(f"UPDATE builds SET status = 'failed', failure_code = 'interrupted', "
                       f"finished_at = ? WHERE status IN ({marks})", (_now(), *ACTIVE))
    return cur.rowcount


def synctex_path_for(preview: Path) -> Path:
    """The SyncTeX data stored beside a preview PDF: same folder and stem, `.synctex.gz`."""
    return preview.with_suffix(".synctex.gz")


def _delete_preview(paths: AppPaths, path: str | None) -> None:
    if not path:
        return
    p = Path(path)
    try:  # never delete outside the previews folder, whatever the row says
        if p.resolve().is_relative_to(paths.previews.resolve()):
            p.unlink(missing_ok=True)
            synctex_path_for(p).unlink(missing_ok=True)
    except OSError:
        pass


def prune_builds(conn: sqlite3.Connection, paths: AppPaths, project_id: str,
                 keep: int = 50, keep_previews: int = 1) -> None:
    """Keep the newest `keep` builds, and the previews of the newest `keep_previews` builds that have one:
    by default one, which is the latest build's if it succeeded, else the last good build's (spec 5.2)."""
    rows = conn.execute("SELECT id, pdf_preview_path FROM builds WHERE project_id = ? "
                        "ORDER BY created_at DESC, rowid DESC", (project_id,)).fetchall()
    doomed = rows[keep:]
    kept_with_preview = [r for r in rows[:keep] if r["pdf_preview_path"]]
    stale = kept_with_preview[keep_previews:]
    for r in [*doomed, *stale]:
        _delete_preview(paths, r["pdf_preview_path"])
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.executemany("DELETE FROM builds WHERE id = ?", [(r["id"],) for r in doomed])
        conn.executemany("UPDATE builds SET pdf_preview_path = NULL WHERE id = ?",
                         [(r["id"],) for r in stale])
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
