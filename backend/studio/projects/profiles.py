"""Main files (root_files rows) and their build profiles (spec 3.1, 5.1)."""
import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from studio.build.command import valid_job_name
from studio.build.profile import check_extra_args
from studio.errors import InvalidRequest, InvalidSetting, NotFound

Engine = Literal["auto", "pdflatex", "xelatex", "lualatex"]
BibMode = Literal["auto", "always", "none"]

_ENGINES = ("auto", "pdflatex", "xelatex", "lualatex")
_BIB_MODES = ("auto", "always", "none")
_TIMEOUT_S = (10, 3600)      # same bounds as the compile.timeout_s setting
_MEMORY_MB = (1024, 65536)   # same bounds as the compile.memory_mb setting
_MAX_EXTRA_ARGS = 16
_NAME_MAX = 40
_FIELDS = ("name", "engine", "bib_mode", "extra_args", "job_name", "timeout_s", "memory_mb")


@dataclass(frozen=True)
class Profile:
    id: str
    root_id: str
    name: str
    engine: Engine
    bib_mode: BibMode
    extra_args: tuple[str, ...]
    job_name: str | None
    timeout_s: int | None
    memory_mb: int | None


@dataclass(frozen=True)
class MainFile:
    id: str
    rel_path: str
    detected: str
    last_profile_id: str | None
    profiles: tuple[Profile, ...]


@contextmanager
def _tx(conn: sqlite3.Connection):
    """One transaction; joins the caller's when one is open."""
    if conn.in_transaction:
        yield
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _profile(row: sqlite3.Row) -> Profile:
    try:
        args = json.loads(row["extra_args"])
    except ValueError:
        args = []
    if not (isinstance(args, list) and all(isinstance(a, str) for a in args)):
        args = []
    return Profile(row["id"], row["root_id"], row["name"], row["engine"], row["bib_mode"], tuple(args),
                   row["job_name"], row["timeout_s"], row["memory_mb"])


def _bad(field: str, message: str) -> InvalidSetting:
    return InvalidSetting(message, {"field": field})


def _bounded_int(field: str, value, lo: int, hi: int) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise _bad(field, f"Must be a whole number from {lo} to {hi}, or blank")
    return value


def _trust_of(conn: sqlite3.Connection, root_id: str) -> str:
    row = conn.execute("SELECT p.trust FROM root_files r JOIN projects p ON p.id = r.project_id WHERE r.id = ?",
                       (root_id,)).fetchone()
    return row["trust"]


def _validate(conn: sqlite3.Connection, root_id: str, own_id: str | None, f: dict) -> dict:
    """Check the fields present in f; return them in database form."""
    out: dict = {}
    for field, value in f.items():
        if field == "name":
            if not isinstance(value, str) or not 1 <= len(value.strip()) <= _NAME_MAX:
                raise _bad(field, "A profile name is 1 to 40 characters")
            value = value.strip()
            clash = conn.execute("SELECT 1 FROM build_profiles WHERE root_id = ? AND name = ? COLLATE NOCASE "
                                 "AND id IS NOT ?", (root_id, value, own_id)).fetchone()
            if clash:
                raise _bad(field, "This main file already has a profile with that name")
        elif field == "engine":
            if value not in _ENGINES:
                raise _bad(field, "Unknown engine")
        elif field == "bib_mode":
            if value not in _BIB_MODES:
                raise _bad(field, "Unknown bibliography mode")
        elif field == "extra_args":
            if (not isinstance(value, (list, tuple)) or len(value) > _MAX_EXTRA_ARGS
                    or not all(isinstance(a, str) for a in value)):
                raise _bad(field, f"Extra arguments are a list of at most {_MAX_EXTRA_ARGS} strings")
            check_extra_args(list(value), _trust_of(conn, root_id))
            value = json.dumps(list(value))
        elif field == "job_name":
            if value is not None:
                if not valid_job_name(value):
                    raise _bad(field, "A job name may use letters, digits and . _ + - (up to 64), "
                                      "and can't be a Windows device name.")
                clash = conn.execute("SELECT 1 FROM build_profiles WHERE root_id = ? AND job_name = ? "
                                     "COLLATE NOCASE AND id IS NOT ?", (root_id, value, own_id)).fetchone()
                if clash:
                    raise _bad(field, "Another profile of this main file already uses that job name")
        elif field == "timeout_s":
            value = _bounded_int(field, value, *_TIMEOUT_S)
        elif field == "memory_mb":
            value = _bounded_int(field, value, *_MEMORY_MB)
        else:
            raise _bad(field, "Unknown profile field")
        out[field] = value
    return out


def _profiles_of(conn: sqlite3.Connection, root_id: str) -> tuple[Profile, ...]:
    rows = conn.execute("SELECT * FROM build_profiles WHERE root_id = ? ORDER BY created_at, rowid", (root_id,))
    return tuple(_profile(r) for r in rows)


def _main_file(conn: sqlite3.Connection, row: sqlite3.Row) -> MainFile:
    return MainFile(row["id"], row["rel_path"], row["detected"], row["profile_id"], _profiles_of(conn, row["id"]))


def list_main_files(conn: sqlite3.Connection, project_id: str) -> list[MainFile]:
    rows = conn.execute("SELECT * FROM root_files WHERE project_id = ? ORDER BY rel_path", (project_id,)).fetchall()
    return [_main_file(conn, r) for r in rows]


def add_main_file(conn: sqlite3.Connection, project_id: str, rel_path: str,
                  detected: Literal["auto", "manual"] = "manual") -> MainFile:
    with _tx(conn):
        row = conn.execute("SELECT * FROM root_files WHERE project_id = ? AND rel_path = ?",
                           (project_id, rel_path)).fetchone()
        if row is None:
            root_id = uuid.uuid4().hex
            conn.execute("INSERT INTO root_files (id, project_id, rel_path, detected) VALUES (?, ?, ?, ?)",
                         (root_id, project_id, rel_path, detected))
            profile = create_profile(conn, root_id, name="Default")
            conn.execute("UPDATE root_files SET profile_id = ? WHERE id = ?", (profile.id, root_id))
            row = conn.execute("SELECT * FROM root_files WHERE id = ?", (root_id,)).fetchone()
        return _main_file(conn, row)


def remove_main_file(conn: sqlite3.Connection, project_id: str, root_id: str) -> None:
    with _tx(conn):
        # Profiles go with the row; projects.default_root_id and builds.root_id fall back to NULL.
        if conn.execute("DELETE FROM root_files WHERE id = ? AND project_id = ?", (root_id, project_id)).rowcount == 0:
            raise NotFound("Main file not found", {"root_id": root_id})


def get_profile(conn: sqlite3.Connection, profile_id: str) -> Profile:
    row = conn.execute("SELECT * FROM build_profiles WHERE id = ?", (profile_id,)).fetchone()
    if row is None:
        raise NotFound("Profile not found", {"profile_id": profile_id})
    return _profile(row)


def create_profile(conn: sqlite3.Connection, root_id: str, **fields) -> Profile:
    if "name" not in fields:
        raise _bad("name", "A profile needs a name")
    if conn.execute("SELECT 1 FROM root_files WHERE id = ?", (root_id,)).fetchone() is None:
        raise NotFound("Main file not found", {"root_id": root_id})
    with _tx(conn):
        v = {"engine": "auto", "bib_mode": "auto", "extra_args": "[]", "job_name": None,
             "timeout_s": None, "memory_mb": None}
        v.update(_validate(conn, root_id, None, fields))
        profile_id = uuid.uuid4().hex
        conn.execute("INSERT INTO build_profiles (id, root_id, name, engine, bib_mode, extra_args, job_name, "
                     "timeout_s, memory_mb, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (profile_id, root_id, v["name"], v["engine"], v["bib_mode"], v["extra_args"],
                      v["job_name"], v["timeout_s"], v["memory_mb"], _now()))
        return get_profile(conn, profile_id)


def update_profile(conn: sqlite3.Connection, profile_id: str, **fields) -> Profile:
    current = get_profile(conn, profile_id)
    with _tx(conn):
        v = _validate(conn, current.root_id, profile_id, fields)
        if v:
            conn.execute(f"UPDATE build_profiles SET {', '.join(f'{k} = ?' for k in v)} WHERE id = ?",
                         (*v.values(), profile_id))
        return get_profile(conn, profile_id)


def duplicate_profile(conn: sqlite3.Connection, profile_id: str) -> Profile:
    src = get_profile(conn, profile_id)
    with _tx(conn):
        def candidate(n: int) -> str:
            suffix = " copy" if n == 1 else f" copy {n}"
            return src.name[:_NAME_MAX - len(suffix)].rstrip() + suffix  # the whole name fits the limit

        n = 1
        name = candidate(n)
        while conn.execute("SELECT 1 FROM build_profiles WHERE root_id = ? AND name = ? COLLATE NOCASE",
                           (src.root_id, name)).fetchone():
            n += 1
            name = candidate(n)
        # The job name stays with the original: two profiles of a main file may not share one.
        return create_profile(conn, src.root_id, name=name, engine=src.engine, bib_mode=src.bib_mode,
                              extra_args=src.extra_args, timeout_s=src.timeout_s, memory_mb=src.memory_mb)


def delete_profile(conn: sqlite3.Connection, profile_id: str) -> None:
    profile = get_profile(conn, profile_id)
    with _tx(conn):
        remaining = [p for p in _profiles_of(conn, profile.root_id) if p.id != profile_id]
        if not remaining:
            raise InvalidRequest("A main file keeps at least one profile", {"profile_id": profile_id})
        conn.execute("DELETE FROM build_profiles WHERE id = ?", (profile_id,))
        conn.execute("UPDATE root_files SET profile_id = ? WHERE id = ? AND profile_id = ?",
                     (remaining[0].id, profile.root_id, profile_id))


def select_profile(conn: sqlite3.Connection, project_id: str, profile_id: str) -> None:
    row = conn.execute("SELECT p.root_id FROM build_profiles p JOIN root_files r ON r.id = p.root_id "
                       "WHERE p.id = ? AND r.project_id = ?", (profile_id, project_id)).fetchone()
    if row is None:
        raise NotFound("Profile not found", {"profile_id": profile_id})
    with _tx(conn):
        conn.execute("UPDATE root_files SET profile_id = ? WHERE id = ?", (profile_id, row["root_id"]))
        conn.execute("UPDATE projects SET default_root_id = ? WHERE id = ?", (row["root_id"], project_id))


def follow_rename(conn: sqlite3.Connection, project_id: str, src: str, dst: str) -> int:
    """A file or folder was renamed: point the main files under it at the new path. Returns how many moved.

    A main file already recorded at a new path is one whose file was deleted outside the app: its record goes, and
    if it was the selected one, the main file that takes its place is selected."""
    src, dst = src.strip("/"), dst.strip("/")
    with _tx(conn):
        moving = conn.execute("SELECT id, rel_path FROM root_files WHERE project_id = ? AND "
                              "(rel_path = ? COLLATE NOCASE OR substr(rel_path, 1, ?) = ? || '/' COLLATE NOCASE)",
                              (project_id, src, len(src) + 1, src)).fetchall()
        own = {r["id"] for r in moving}
        for r in moving:
            for dead in conn.execute("SELECT id FROM root_files WHERE project_id = ? AND rel_path = ? COLLATE NOCASE",
                                     (project_id, dst + r["rel_path"][len(src):])).fetchall():
                if dead["id"] not in own:
                    conn.execute("UPDATE projects SET default_root_id = ? WHERE id = ? AND default_root_id = ?",
                                 (r["id"], project_id, dead["id"]))
                    conn.execute("DELETE FROM root_files WHERE id = ?", (dead["id"],))
        n = conn.execute("UPDATE root_files SET rel_path = ? WHERE project_id = ? AND rel_path = ? COLLATE NOCASE",
                         (dst, project_id, src)).rowcount
        # substr offset is 1-based: keep what follows "src/".
        n += conn.execute("UPDATE root_files SET rel_path = ? || substr(rel_path, ?) "
                          "WHERE project_id = ? AND substr(rel_path, 1, ?) = ? || '/' COLLATE NOCASE",
                          (dst + "/", len(src) + 2, project_id, len(src) + 1, src)).rowcount
    return n


def touches_main_file(conn: sqlite3.Connection, project_id: str, rel_paths: list[str]) -> bool:
    """Whether any of these paths is a main file or a folder holding one."""
    for rel in rel_paths:
        rel = rel.strip("/")
        if conn.execute("SELECT 1 FROM root_files WHERE project_id = ? AND (rel_path = ? COLLATE NOCASE "
                        "OR substr(rel_path, 1, ?) = ? || '/' COLLATE NOCASE)",
                        (project_id, rel, len(rel) + 1, rel)).fetchone():
            return True
    return False
