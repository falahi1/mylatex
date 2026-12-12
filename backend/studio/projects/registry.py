"""Project registry: an index of ordinary project folders. Folders are never owned by it."""
import logging
import os
import re
import shutil
import sqlite3
import time
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from studio.analysis.roots import _tex_files, choose_root, detect_roots
from studio.build.outputs import remove_project_output
from studio.config import AppPaths, legacy_output_folders, usable_build_folder
from send2trash import send2trash

from studio.errors import (FileLocked, HasDrafts, NoTexFiles, NotFound, ProjectPathNotAllowed, StudioError,
                           TargetExists, TrashFailed, TrashUnavailable)
from studio.files.drafts import adopt_orphan_drafts, clear_all_drafts, list_drafts, record_project
from studio.files.ops import _DRIVE_FIXED, _drive_type
from studio.files.pathguard import canonical_rel, is_absolute_with_drive, resolve_in_project, validate_name
from studio.projects.overlap import is_drive_root, norm, overlaps
from studio.projects.settings import resolve_settings

log = logging.getLogger(__name__)

_RESERVED = {"CON", "PRN", "AUX", "NUL",
             *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_SLUG_BAD = re.compile(r"[^A-Za-z0-9 _-]")
_SKELETON = b"\\documentclass{article}\n\\begin{document}\nHello.\n\\end{document}\n"
_ARTICLE_TEX = (
    b"\\documentclass[11pt]{article}\n\\usepackage{graphicx}\n\\graphicspath{{figures/}}\n\n"
    b"\\title{Title}\n\\author{Author}\n\\date{\\today}\n\n\\begin{document}\n\\maketitle\n\n"
    b"\\section{Introduction}\nText with a citation~\\cite{example}.\n\n"
    b"\\bibliographystyle{plain}\n\\bibliography{references}\n\\end{document}\n")
_ARTICLE_BIB = (b"@book{example,\n  author    = {A. Author},\n  title     = {An Example Book},\n"
                b"  publisher = {Publisher},\n  year      = {2026}\n}\n")


@dataclass
class Project:
    id: str
    path: str
    name: str
    output_slug: str
    trust: str
    default_root: str | None
    pinned: bool
    created_at: str
    last_opened_at: str
    missing: bool


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def make_slug(name: str, taken: set[str]) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    slug = _SLUG_BAD.sub("_", ascii_name.strip(" ."))
    slug = re.sub(r"_+", "_", slug)
    slug = re.sub(r" +", " ", slug).strip(" .") or "project"
    if slug.split(".")[0].upper() in _RESERVED:
        slug += "_"
    taken_folded = {t.casefold() for t in taken}
    candidate, n = slug, 1
    while candidate.casefold() in taken_folded:
        n += 1
        candidate = f"{slug}-{n}"
    return candidate


def _require_absolute(folder: Path) -> None:
    if not is_absolute_with_drive(str(folder)):
        raise ProjectPathNotAllowed("The folder path must be absolute and include a drive",
                                    {"path": str(folder)})


def _check_folder_allowed(conn: sqlite3.Connection, paths: AppPaths, folder: Path,
                          exclude_id: str | None = None) -> None:
    """Refuse the app's own folders, the configured output folder, drive roots and any folder that
    contains or lies inside another registered project (except exclude_id)."""
    output_root = resolve_settings(conn, paths)["general.output_root"].value
    if (is_drive_root(folder) or overlaps(folder, paths.root) or overlaps(folder, paths.data)
            or (output_root is not None and overlaps(folder, output_root))):
        raise ProjectPathNotAllowed("This folder overlaps the app's own folders", {"path": str(folder)})
    for row in conn.execute("SELECT id, path FROM projects WHERE id IS NOT ?", (exclude_id,)):
        if overlaps(folder, row["path"]):
            raise ProjectPathNotAllowed("This folder overlaps another project",
                                        {"path": str(folder), "reason": "overlaps_project",
                                         "project_id": row["id"]})


def _row_to_project(conn: sqlite3.Connection, row: sqlite3.Row) -> Project:
    root = None
    if row["default_root_id"]:
        r = conn.execute("SELECT rel_path FROM root_files WHERE id = ?", (row["default_root_id"],)).fetchone()
        root = r["rel_path"] if r else None
    return Project(
        id=row["id"], path=row["path"], name=row["name"], output_slug=row["output_slug"],
        trust=row["trust"], default_root=root, pinned=bool(row["pinned"]),
        created_at=row["created_at"], last_opened_at=row["last_opened_at"],
        missing=not Path(row["path"]).is_dir(),
    )


def get_project(conn: sqlite3.Connection, project_id: str) -> Project:
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise NotFound("Project not found", {"project_id": project_id})
    return _row_to_project(conn, row)


def list_projects(conn: sqlite3.Connection, query: str | None = None,
                  pinned: bool | None = None) -> list[Project]:
    sql, args = "SELECT * FROM projects", []
    if pinned is not None:
        sql += " WHERE pinned = ?"
        args.append(int(pinned))
    sql += " ORDER BY pinned DESC, last_opened_at DESC, rowid DESC"
    projects = [_row_to_project(conn, r) for r in conn.execute(sql, args).fetchall()]
    if query:
        q = query.casefold()
        projects = [p for p in projects if q in p.name.casefold() or q in p.path.casefold()]
    return projects


def _register(conn: sqlite3.Connection, folder: Path, name: str, trust: str) -> Project:
    """Insert the project and its auto-detected roots atomically."""
    candidates = detect_roots(folder)
    default = choose_root(candidates)
    project_id, now = uuid.uuid4().hex, _now()
    conn.execute("BEGIN IMMEDIATE")  # the build worker writes too: take the write lock before reading
    try:
        taken = {r["output_slug"] for r in conn.execute("SELECT output_slug FROM projects")}
        slug = make_slug(name, taken)
        conn.execute(
            "INSERT INTO projects (id, path, name, output_slug, trust, created_at, last_opened_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (project_id, str(folder), name, slug, trust, now, now),
        )
        default_id = None
        for c in candidates:
            root_id = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO root_files (id, project_id, rel_path, detected) VALUES (?, ?, ?, 'auto')",
                (root_id, project_id, c.rel_path),
            )
            if c.rel_path == default:
                default_id = root_id
        if default_id:
            conn.execute("UPDATE projects SET default_root_id = ? WHERE id = ?", (default_id, project_id))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return get_project(conn, project_id)


def open_project(conn: sqlite3.Connection, paths: AppPaths, folder: Path,
                 confirm_no_tex: bool = False) -> Project:
    folder = Path(folder)
    _require_absolute(folder)
    if not folder.is_dir():
        raise NotFound("Folder not found", {"path": str(folder)})
    resolved = folder.resolve()
    row = conn.execute("SELECT id FROM projects WHERE path = ?", (str(resolved),)).fetchone()
    if row is None:
        # Spec 6.1 (my call): a folder inside a registered project opens that project.
        row = next((r for r in conn.execute("SELECT id, path FROM projects")
                    if norm(resolved).is_relative_to(norm(r["path"]))), None)
    _check_folder_allowed(conn, paths, folder, exclude_id=row["id"] if row else None)
    if row:
        conn.execute("UPDATE projects SET last_opened_at = ? WHERE id = ?", (_now(), row["id"]))
        return get_project(conn, row["id"])
    if not confirm_no_tex and not _tex_files(resolved):
        raise NoTexFiles("This folder has no .tex files", {"path": str(resolved)})
    project = _register(conn, resolved, resolved.name, "restricted")
    adopt_orphan_drafts(conn, paths, project.id, resolved)
    return project


def create_project(conn: sqlite3.Connection, paths: AppPaths, parent: Path, name: str,
                   skeleton: Literal["blank", "default", "article"]) -> Project:
    validate_name(name)
    parent = Path(parent)
    _require_absolute(parent)
    if not parent.is_dir():
        default_dir = resolve_settings(conn, paths)["general.default_project_dir"].value
        if os.path.normcase(os.path.abspath(parent)) != os.path.normcase(os.path.abspath(default_dir)):
            raise NotFound("Parent folder not found", {"path": str(parent)})
    folder = parent / name
    _check_folder_allowed(conn, paths, folder)
    try:
        parent.mkdir(parents=True, exist_ok=True)  # only reached for an existing parent or the default folder
        folder.mkdir(exist_ok=False)
    except FileExistsError:
        raise TargetExists("A folder with this name already exists", {"path": str(folder)}) from None
    if skeleton == "default":
        (folder / "main.tex").write_bytes(_SKELETON)
    elif skeleton == "article":
        (folder / "main.tex").write_bytes(_ARTICLE_TEX)
        (folder / "references.bib").write_bytes(_ARTICLE_BIB)
        (folder / "figures").mkdir()
    project = _register(conn, folder.resolve(), name, "trusted")
    adopt_orphan_drafts(conn, paths, project.id, folder.resolve())
    return project


def update_project(conn: sqlite3.Connection, project_id: str, *, name: str | None = None,
                   pinned: bool | None = None, trust: str | None = None,
                   default_root: str | None = None) -> Project:
    project = get_project(conn, project_id)
    conn.execute("BEGIN")
    try:
        if name is not None:
            conn.execute("UPDATE projects SET name = ? WHERE id = ?", (name, project_id))
        if pinned is not None:
            conn.execute("UPDATE projects SET pinned = ? WHERE id = ?", (int(pinned), project_id))
        if trust is not None:
            conn.execute("UPDATE projects SET trust = ? WHERE id = ?", (trust, project_id))
        if default_root is not None:
            target = resolve_in_project(Path(project.path), default_root, must_exist=True)
            if not target.is_file():
                raise NotFound("A root file must be a file", {"path": default_root})
            rel = canonical_rel(Path(project.path), default_root)
            row = conn.execute("SELECT id FROM root_files WHERE project_id = ? AND rel_path = ?",
                               (project_id, rel)).fetchone()
            if row:
                root_id = row["id"]
            else:
                root_id = uuid.uuid4().hex
                conn.execute(
                    "INSERT INTO root_files (id, project_id, rel_path, detected) VALUES (?, ?, ?, 'manual')",
                    (root_id, project_id, rel),
                )
            conn.execute("UPDATE projects SET default_root_id = ? WHERE id = ?", (root_id, project_id))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return get_project(conn, project_id)


def relink_project(conn: sqlite3.Connection, paths: AppPaths, project_id: str, new_path: Path,
                   same_project: bool = False) -> Project:
    get_project(conn, project_id)
    new_path = Path(new_path)
    _require_absolute(new_path)
    if not new_path.is_dir():
        raise NotFound("Folder not found", {"path": str(new_path)})
    resolved = new_path.resolve()
    clash = conn.execute("SELECT id FROM projects WHERE path = ? AND id != ?",
                         (str(resolved), project_id)).fetchone()
    if clash:
        raise TargetExists("Another project already uses this folder", {"project_id": clash["id"]})
    _check_folder_allowed(conn, paths, new_path, exclude_id=project_id)
    # A different folder is a different trust decision (back to Restricted unless the user says it is the
    # same project moved), roots re-detected
    # (manual roots survive only if the file exists there), and a dead default is dropped.
    old = conn.execute("SELECT r.rel_path FROM projects p JOIN root_files r ON r.id = p.default_root_id "
                       "WHERE p.id = ?", (project_id,)).fetchone()
    old_default = old["rel_path"] if old else None
    candidates = detect_roots(resolved)
    conn.execute("BEGIN")
    try:
        conn.execute("UPDATE projects SET path = ?, default_root_id = NULL WHERE id = ?", (str(resolved), project_id))
        if not same_project:
            conn.execute("UPDATE projects SET trust = 'restricted' WHERE id = ?", (project_id,))
        for r in conn.execute("SELECT id, rel_path, detected FROM root_files WHERE project_id = ?",
                              (project_id,)).fetchall():
            if r["detected"] == "auto" or not (resolved / r["rel_path"]).is_file():
                conn.execute("DELETE FROM root_files WHERE id = ?", (r["id"],))
        kept = {r["rel_path"]: r["id"] for r in conn.execute(
            "SELECT id, rel_path FROM root_files WHERE project_id = ?", (project_id,))}
        for c in candidates:
            if c.rel_path not in kept:
                kept[c.rel_path] = uuid.uuid4().hex
                conn.execute("INSERT INTO root_files (id, project_id, rel_path, detected) VALUES (?, ?, ?, 'auto')",
                             (kept[c.rel_path], project_id, c.rel_path))
        default = old_default if old_default in kept else choose_root(candidates)
        if default in kept:
            conn.execute("UPDATE projects SET default_root_id = ? WHERE id = ?", (kept[default], project_id))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return get_project(conn, project_id)


def check_forget_allowed(conn: sqlite3.Connection, paths: AppPaths, project_id: str,
                        discard_drafts: bool = False) -> None:
    """Raise NotFound or HasDrafts if forget_project would refuse; changes nothing."""
    get_project(conn, project_id)
    drafts = list_drafts(paths, project_id)
    if drafts and not discard_drafts:
        raise HasDrafts("Project has unsaved drafts", {"count": len(drafts)})


def forget_project(conn: sqlite3.Connection, paths: AppPaths, project_id: str,
                   discard_drafts: bool = False) -> None:
    check_forget_allowed(conn, paths, project_id, discard_drafts)
    out = _output_dir(conn, paths, get_project(conn, project_id).output_slug)  # read before the row goes
    conn.execute("BEGIN")
    try:
        conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))  # cascades to roots and history rows
        conn.execute("DELETE FROM settings WHERE scope = ?", (project_id,))  # no FK on settings.scope
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    clear_all_drafts(paths, project_id)
    shutil.rmtree(paths.history / project_id, ignore_errors=True)  # app data only; never the project folder
    shutil.rmtree(paths.previews / project_id, ignore_errors=True)  # PDF previews
    if out is not None and not any(overlaps(out, old) for old in legacy_output_folders(paths)):
        try:  # build files: deleted, never to the Recycle Bin; never in a folder of earlier versions' PDFs
            remove_project_output(usable_build_folder(paths, str(out.parent)), out.name)
        except (StudioError, OSError):
            log.warning("Some build files of %s could not be deleted", project_id)


def _output_dir(conn: sqlite3.Connection, paths: AppPaths, slug: str) -> Path | None:
    """The project's build folder; None when there is no build root (spec 5.2)."""
    root = resolve_settings(conn, paths)["general.output_root"].value
    return None if root is None else Path(root) / slug


def _same_folder(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


RENAME_WAITS_S: tuple[float, ...] = (0.05, 0.1, 0.2, 0.4, 0.75)


def _rename_retrying(src: Path, dst: Path) -> None:
    """src.rename(dst), retried after each wait when the folder is held briefly (antivirus, indexer)."""
    for wait_s in RENAME_WAITS_S:
        try:
            src.rename(dst)
            return
        except PermissionError:
            time.sleep(wait_s)
    src.rename(dst)


def rename_project(conn: sqlite3.Connection, paths: AppPaths, project_id: str, new_name: str) -> Project:
    """Rename the project folder, its output folder and its registry row: all of it or nothing."""
    project = get_project(conn, project_id)
    validate_name(new_name)
    old_folder = Path(project.path)
    new_folder = old_folder.parent / new_name
    if new_folder.exists() and not _same_folder(old_folder, new_folder):
        raise TargetExists("A folder with this name already exists", {"path": str(new_folder)})
    _check_folder_allowed(conn, paths, new_folder, exclude_id=project_id)
    taken = {r["output_slug"] for r in conn.execute("SELECT output_slug FROM projects WHERE id != ?", (project_id,))}
    old_out = _output_dir(conn, paths, project.output_slug)
    if old_out is not None and old_out.parent.is_dir():  # leftover output must not be renamed onto
        taken |= {d.name for d in old_out.parent.iterdir() if d.name.casefold() != project.output_slug.casefold()}
    new_slug = make_slug(new_name, taken)
    new_out = _output_dir(conn, paths, new_slug)
    out_moved = old_out is not None and old_out.is_dir() and old_out.name != new_out.name
    if out_moved:
        try:
            _rename_retrying(old_out, new_out)
        except PermissionError as exc:
            raise FileLocked("The output folder is in use", {"reason": "output_locked"}) from exc

    def revert_output() -> None:
        if out_moved:
            try:
                _rename_retrying(new_out, old_out)
            except OSError:
                log.exception("Could not undo the output folder rename %s -> %s", new_out, old_out)

    try:
        _rename_retrying(old_folder, new_folder)
    except OSError as exc:
        revert_output()
        raise FileLocked("The project folder is in use", {"reason": "folder_locked"}) from exc
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("UPDATE projects SET path = ?, name = ?, output_slug = ? WHERE id = ?",
                         (str(new_folder), new_name, new_slug, project_id))
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    except BaseException:
        try:
            _rename_retrying(new_folder, old_folder)
        except OSError:
            log.exception("Could not undo the project folder rename %s -> %s", new_folder, old_folder)
        revert_output()
        raise
    if (paths.drafts / project_id).exists():
        try:
            record_project(paths, project_id, str(new_folder), new_name)
        except OSError:
            log.exception("Could not refresh the drafts marker for %s", project_id)
    return get_project(conn, project_id)


def _skip_junctions(directory: str, names: list[str]) -> list[str]:
    return [n for n in names if os.path.isjunction(os.path.join(directory, n))]


def _trash(path: Path) -> None:
    try:
        send2trash(str(path))
    except OSError as exc:
        raise TrashFailed("Could not move to the Recycle Bin", {"path": str(path), "error": str(exc)}) from exc


def duplicate_project(conn: sqlite3.Connection, paths: AppPaths, project_id: str) -> Project:
    """Copy the project folder next to the original and register the copy (trust, default root and
    project settings copied; no history, no drafts)."""
    project = get_project(conn, project_id)
    src = Path(project.path)
    base = f"{src.name} copy"
    dst, n = src.parent / base, 1
    while dst.exists():
        n += 1
        dst = src.parent / f"{base} {n}"
    _check_folder_allowed(conn, paths, dst)
    try:
        shutil.copytree(src, dst, symlinks=True, ignore=_skip_junctions)
    except FileExistsError:  # dst appeared after the name was chosen: not ours, so never trash it
        raise TargetExists("A folder with this name already exists", {"path": str(dst)}) from None
    except BaseException:
        if dst.exists():
            try:
                _trash(dst)
            except TrashFailed:
                pass
        raise
    copy = None
    try:
        copy = _register(conn, dst.resolve(), dst.name, project.trust)
        if project.default_root and (dst / project.default_root).is_file():
            update_project(conn, copy.id, default_root=project.default_root)
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("INSERT INTO settings (scope, key, value_json) "
                         "SELECT ?, key, value_json FROM settings WHERE scope = ?", (copy.id, project_id))
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    except BaseException:
        if copy is not None:
            forget_project(conn, paths, copy.id, discard_drafts=True)
        try:
            _trash(dst)
        except TrashFailed:
            pass
        raise
    return get_project(conn, copy.id)


def project_stats(project_root: Path) -> dict:
    """File count and total bytes under project_root; links and junctions are neither followed nor counted."""
    count = total = 0
    stack = [str(project_root)]
    while stack:
        with os.scandir(stack.pop()) as it:
            for e in it:
                if e.is_symlink() or os.path.isjunction(e.path):
                    continue
                if e.is_dir(follow_symlinks=False):
                    stack.append(e.path)
                elif e.is_file(follow_symlinks=False):
                    count += 1
                    total += e.stat(follow_symlinks=False).st_size
    return {"file_count": count, "total_bytes": total}


def _existing_folders(conn: sqlite3.Connection, paths: AppPaths, project: Project) -> list[Path]:
    # Only the project folder: its build files are deleted by forget_project, not sent to the Recycle Bin.
    return [f for f in (Path(project.path),) if f.is_dir()]


def check_trash_available(conn: sqlite3.Connection, paths: AppPaths, project_id: str) -> None:
    """Raise TrashUnavailable if the folder delete_project would trash is on a drive without a Recycle Bin."""
    for f in _existing_folders(conn, paths, get_project(conn, project_id)):
        if _drive_type(f) != _DRIVE_FIXED:
            raise TrashUnavailable("Recycle Bin is not available on this drive", {"path": str(f)})


def trash_project_folders(conn: sqlite3.Connection, paths: AppPaths, project_id: str) -> None:
    """Send the project folder to the Recycle Bin (skipped when it is missing)."""
    for f in _existing_folders(conn, paths, get_project(conn, project_id)):
        _trash(f)
