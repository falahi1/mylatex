"""Limits on the hidden build folder (spec 5.2): size, and cleaning up what no project needs any more.

Cleaning deletes only inside the build folder (through outputs.remove_project_output, which removes a folder
only when Studio marked it) and the preview copies of finished builds. Never saved PDFs, history, drafts or
a project folder, never a folder an earlier version used for PDFs, never a project that is building or open.
"""
import logging
import os
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from studio.build.outputs import remove_project_output
from studio.build.store import synctex_path_for
from studio.config import AppPaths, legacy_output_folders, usable_build_folder
from studio.errors import BuildFolderUnset, Conflict, StudioError
from studio.projects.overlap import norm, overlaps
from studio.projects.settings import resolve_settings

log = logging.getLogger(__name__)
MB = 1024 * 1024  # 1024-based, as the interface shows sizes


def _tree_bytes(folder: Path) -> int:
    """Bytes of the regular files under folder. Links and junctions are not followed."""
    total = 0
    try:
        with os.scandir(folder) as entries:
            for e in entries:
                try:
                    if e.is_symlink() or e.is_junction():
                        continue
                    if e.is_dir(follow_symlinks=False):
                        total += _tree_bytes(Path(e.path))
                    elif e.is_file(follow_symlinks=False):
                        total += e.stat(follow_symlinks=False).st_size
                except OSError:
                    continue
    except OSError:
        pass
    return total


def build_folder(conn, paths: AppPaths) -> Path | None:
    """The Build folder in use, or None when there is none or it can no longer be used (checked each time)."""
    try:
        return usable_build_folder(paths, resolve_settings(conn, paths)["general.output_root"].value)
    except BuildFolderUnset:
        return None


def size(paths: AppPaths, root: Path | None = None) -> int:
    """Bytes under the build folder (`root`, default the build root) plus the preview copies."""
    root = paths.output_root if root is None else root
    return (0 if root is None else _tree_bytes(root)) + _tree_bytes(paths.previews)


def _project_bytes(paths: AppPaths, root: Path, pid: str, slug: str) -> int:
    return _tree_bytes(root / slug) + _tree_bytes(paths.previews / pid)


def _trim_previews(conn, paths: AppPaths, pid: str) -> None:
    """Delete the project's preview copies except the last good one (the newest build's that still exists)."""
    folder = paths.previews / pid
    previews_root = norm(paths.previews)
    keep: tuple[str, Path] | None = None  # its SyncTeX copy is kept too
    for r in conn.execute("SELECT id, pdf_preview_path FROM builds WHERE project_id = ? AND pdf_preview_path "
                          "IS NOT NULL ORDER BY created_at DESC, rowid DESC", (pid,)):
        p = Path(r["pdf_preview_path"])
        if p.is_file() and norm(p).is_relative_to(previews_root):
            keep = (r["id"], norm(p))
            break
    try:
        files = [f for f in folder.iterdir() if f.is_file() and not f.is_symlink()]
    except OSError:
        files = []
    for f in files:
        if keep is None or norm(f) not in (keep[1], norm(synctex_path_for(keep[1]))):
            try:
                f.unlink()
            except OSError:  # held open by a viewer: the next pass finds it again
                pass
    conn.execute("UPDATE builds SET pdf_preview_path = NULL WHERE project_id = ? AND pdf_preview_path IS NOT "
                 "NULL AND id IS NOT ?", (pid, None if keep is None else keep[0]))
    try:
        folder.rmdir()  # only if nothing is left
    except OSError:
        pass


def _opened_at(text: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _orphan_slugs(root: Path, known: set[str]) -> list[str]:
    try:
        return sorted(c.name for c in root.iterdir() if c.is_dir() and c.name not in known)
    except OSError:
        return []


def clean(conn, paths: AppPaths, *, now: datetime, busy: set[str], open_projects: set[str],
          everything: bool = False, guard: Callable[[str, Callable[[], Any]], Any] | None = None) -> int:
    """Clean the build folder; returns the bytes freed. In order: build folders of slugs no project has;
    projects not opened for build.keep_days; then, while the total is over build.max_mb, the least recently
    opened project. A project in `busy` or `open_projects` is never cleared. `everything` clears every project
    that isn't (Clear build files). Clearing a project removes its build folder and its preview copies except
    the last good one. `guard(project_id, fn)` runs a clearing under the build manager's lock; it raises
    Conflict when a build of that project is queued or running."""
    root = build_folder(conn, paths)
    if root is None:
        return 0
    guard = guard or (lambda _pid, fn: fn())
    settings = resolve_settings(conn, paths)
    keep_for = timedelta(days=settings["build.keep_days"].value)
    cap = settings["build.max_mb"].value * MB
    legacy = legacy_output_folders(paths)

    def protected(folder: Path) -> bool:
        return any(overlaps(folder, old) for old in legacy)

    projects = conn.execute("SELECT id, output_slug, last_opened_at FROM projects "
                            "ORDER BY last_opened_at, rowid").fetchall()
    freed = 0

    def remove(slug: str) -> None:
        try:
            remove_project_output(root, slug)
        except (StudioError, OSError):
            log.exception("could not remove the build files of %s", slug)

    # 1. Build folders no project has any more.
    known = {r["output_slug"] for r in projects}
    for name in _orphan_slugs(root, known):
        # A project may have been registered since the list was read: look again right before removing.
        if protected(root / name) or conn.execute("SELECT 1 FROM projects WHERE output_slug = ?", (name,)).fetchone():
            continue
        before = _tree_bytes(root / name)
        remove(name)
        freed += before - _tree_bytes(root / name)

    def clear(r) -> int:
        if protected(root / r["output_slug"]):
            return 0

        def work() -> int:
            before = _project_bytes(paths, root, r["id"], r["output_slug"])
            remove(r["output_slug"])
            _trim_previews(conn, paths, r["id"])
            return before - _project_bytes(paths, root, r["id"], r["output_slug"])

        try:
            return guard(r["id"], work)
        except Conflict:  # a build of it was queued meanwhile
            return 0

    candidates = [r for r in projects if r["id"] not in busy and r["id"] not in open_projects]
    if everything:
        return freed + sum(clear(r) for r in candidates)
    # 2. Projects not opened for keep_days.
    rest = []
    for r in candidates:
        opened = _opened_at(r["last_opened_at"])
        if opened is not None and now - opened > keep_for:
            freed += clear(r)
        else:
            rest.append(r)
    # 3. The least recently opened, while the total is over the cap.
    total = size(paths, root)
    for r in rest:  # already oldest first
        if total <= cap:
            break
        n = clear(r)
        freed, total = freed + n, total - n
    return freed
