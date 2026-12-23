import hashlib
import json
import logging
import os
import shutil
import sqlite3
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import get_args

from studio.config import AppPaths
from studio.errors import TargetExists, Unencodable
from studio.files.atomic import atomic_write_bytes
from studio.files.textcodec import Encoding, Eol


log = logging.getLogger(__name__)
_ENCODINGS, _EOLS = get_args(Encoding), get_args(Eol)


@dataclass
class Draft:
    rel_path: str
    content: str
    base_hash: str | None
    encoding: str
    eol: str
    saved_at: str


def _dir(paths: AppPaths, project_id: str) -> Path:
    return paths.drafts / project_id


def _file(paths: AppPaths, project_id: str, rel_path: str) -> Path:
    # normcase: Windows treats `Case.tex` and `case.tex` as one file, so they share one draft,
    # including after a case-only rename.
    key = os.path.normcase(rel_path).encode("utf-8")
    return _dir(paths, project_id) / (hashlib.sha256(key).hexdigest() + ".json")


def write_draft(paths: AppPaths, project_id: str, draft: Draft) -> None:
    f = _file(paths, project_id, draft.rel_path)
    f.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.dumps(asdict(draft), ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        raise Unencodable("The draft contains characters that cannot be stored") from None
    atomic_write_bytes(f, data)


def clear_draft(paths: AppPaths, project_id: str, rel_path: str) -> None:
    _file(paths, project_id, rel_path).unlink(missing_ok=True)


def move_draft(paths: AppPaths, project_id: str, src: str, dst: str) -> None:
    """The draft of `src`, if there is one, becomes the draft of `dst`. Never overwrites another draft."""
    old, new = _file(paths, project_id, src), _file(paths, project_id, dst)
    if new != old and new.exists():
        raise TargetExists("A draft with that name exists", {"path": dst})
    try:
        draft = Draft(**json.loads(old.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return
    write_draft(paths, project_id, replace(draft, rel_path=dst))
    if new != old:
        try:
            old.unlink(missing_ok=True)
        except OSError:
            new.unlink(missing_ok=True)
            raise


def _storable(s: object) -> bool:
    """A string UTF-8 can carry: an escaped lone surrogate in a damaged file can't be sent to a client."""
    if not isinstance(s, str):
        return False
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _valid(d: Draft) -> bool:
    return (_storable(d.rel_path) and _storable(d.content)
            and (d.base_hash is None or _storable(d.base_hash))
            and d.encoding in _ENCODINGS and d.eol in _EOLS and _storable(d.saved_at))


def list_drafts(paths: AppPaths, project_id: str) -> list[Draft]:
    d = _dir(paths, project_id)
    if not d.is_dir():
        return []
    drafts = []
    for f in d.glob("*.json"):
        try:
            draft = Draft(**json.loads(f.read_text(encoding="utf-8")))
        except (ValueError, TypeError, OSError, RecursionError):  # corrupt draft: skip, never fatal
            log.warning("skipping unreadable draft file %s", f.name)
            continue
        if not _valid(draft):
            log.warning("skipping malformed draft file %s", f.name)  # kept on disk for recovery
            continue
        drafts.append(draft)
    return sorted(drafts, key=lambda x: x.rel_path)

def clear_all_drafts(paths: AppPaths, project_id: str) -> None:
    shutil.rmtree(_dir(paths, project_id), ignore_errors=True)


_INFO = "project.info"


@dataclass
class DraftSummary:
    project_id: str
    project_name: str
    project_path: str
    known: bool
    path: str
    saved_at: str


def record_project(paths: AppPaths, project_id: str, project_path: str, name: str) -> None:
    """Note which folder a drafts directory belongs to, so its drafts survive a forgotten project."""
    f = _dir(paths, project_id) / _INFO
    data = json.dumps({"project_id": project_id, "path": project_path, "name": name},
                      ensure_ascii=True).encode("ascii")
    try:
        if f.read_bytes() == data:
            return
    except OSError:
        pass
    f.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(f, data)


def _read_info(d: Path) -> dict | None:
    try:
        info = json.loads((d / _INFO).read_text(encoding="utf-8"))
    except (ValueError, OSError, RecursionError):
        return None
    if not isinstance(info, dict) or not isinstance(info.get("path"), str):
        return None
    return info


def _same_folder(a: str, b: str) -> bool:
    try:
        return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))
    except (OSError, ValueError, RuntimeError):  # damaged project.info path: no match, never fatal
        return False


def _free_orphan_name(dest: Path) -> Path:
    """`<name>.orphan`, then `.orphan2`, `.orphan3`, ...: never overwrite an earlier copy."""
    n, cand = 1, dest.with_name(dest.name + ".orphan")
    while cand.exists():
        n += 1
        cand = dest.with_name(f"{dest.name}.orphan{n}")
    return cand


def _known_ids(conn: sqlite3.Connection) -> set[str]:
    return {r["id"] for r in conn.execute("SELECT id FROM projects")}


def adopt_orphan_drafts(conn: sqlite3.Connection, paths: AppPaths, project_id: str, folder: Path) -> int:
    """Move drafts left by a forgotten project at the same folder into this project. Returns drafts moved."""
    if not paths.drafts.is_dir():
        return 0
    known = _known_ids(conn)
    target = _dir(paths, project_id)
    moved = 0
    for orphan in sorted(paths.drafts.iterdir()):
        if orphan.name == project_id or orphan.name in known or not orphan.is_dir():
            continue
        info = _read_info(orphan)
        if info is None or not _same_folder(info["path"], str(folder)):
            continue
        target.mkdir(parents=True, exist_ok=True)
        failed = False
        for f in sorted(orphan.iterdir()):
            if f.name == _INFO or not f.is_file():
                continue
            dest = target / f.name
            clash = dest.exists()
            if clash:  # the new project's own draft wins; keep the orphan's beside it, unlisted
                dest = _free_orphan_name(dest)
            try:
                os.replace(f, dest)
            except OSError:
                log.warning("could not move orphan draft file %s; left in place", f.name)
                failed = True
                continue
            moved += f.suffix == ".json" and not clash
        if failed:  # keep project.info so the leftover folder can be adopted later
            continue
        try:
            (orphan / _INFO).unlink(missing_ok=True)
            orphan.rmdir()
        except OSError:
            log.warning("orphan drafts folder %s not removed after adoption", orphan.name)
    if moved:
        row = conn.execute("SELECT name FROM projects WHERE id = ?", (project_id,)).fetchone()
        try:
            record_project(paths, project_id, str(folder), row["name"] if row else Path(folder).name)
        except OSError:
            log.warning("could not record project info for drafts of %s", project_id)
    return moved


def all_drafts(conn: sqlite3.Connection, paths: AppPaths) -> list[DraftSummary]:
    if not paths.drafts.is_dir():
        return []
    projects = {r["id"]: r for r in conn.execute("SELECT id, name, path FROM projects")}
    out = []
    for d in sorted(paths.drafts.iterdir()):
        if not d.is_dir():
            continue
        drafts = list_drafts(paths, d.name)
        if not drafts:
            continue
        row = projects.get(d.name)
        if row is not None:
            name, path = row["name"], row["path"]
        else:
            info = _read_info(d) or {}
            name, path = info.get("name", d.name), info.get("path", "")
        out += [DraftSummary(d.name, name, path, row is not None, x.rel_path, x.saved_at) for x in drafts]
    return out
