"""Path guard: every file operation resolves its target through here."""
import ntpath
import os
import re
from collections.abc import Callable, Iterable
from pathlib import Path

from studio.errors import NotFound, PathOutsideProject

_RESERVED = {"CON", "PRN", "AUX", "NUL",
             *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
# Lone surrogates can reach here from JSON and Windows accepts them, but such a name can't be
# encoded as UTF-8, and the file watcher can't decode it.
_BAD_CHARS = re.compile(r'[<>:"|?*\x00-\x1f/\\\ud800-\udfff]')


def is_absolute_with_drive(v: str) -> bool:
    r"""The one rule for user-supplied folder paths: absolute and carrying a drive (`C:` is not). Not a device path
    (`\\?\C:\x`, `\\.\C:\x`): that is a second name for a folder, and TeX tools can't be relied on to take it."""
    return (ntpath.isabs(v) and bool(ntpath.splitdrive(v)[0])
            and not v.replace("/", "\\").startswith(("\\\\?\\", "\\\\.\\")))


def validate_name(name: str) -> None:
    """Raise PathOutsideProject if `name` is not a safe single path component."""
    if name in ("", ".", ".."):
        raise PathOutsideProject("Invalid name", {"name": name})
    if _BAD_CHARS.search(name):
        raise PathOutsideProject("Name contains forbidden characters", {"name": name})
    if name.endswith((".", " ")):
        raise PathOutsideProject("Name ends with a dot or space", {"name": name})
    if name.split(".")[0].rstrip().upper() in _RESERVED:
        raise PathOutsideProject("Reserved device name", {"name": name})


def resolve_in_project(project_root: Path, rel_path: str, must_exist: bool = False) -> Path:
    """Resolve `rel_path` inside `project_root`; return the absolute resolved path."""
    norm = rel_path.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        raise PathOutsideProject("Absolute paths are not allowed", {"path": rel_path})
    for part in norm.split("/"):
        if part != "..":
            validate_name(part)
    root = Path(project_root).resolve()
    target = (root / norm).resolve(strict=False)
    n_target, n_root = os.path.normcase(str(target)), os.path.normcase(str(root))
    if n_target == n_root or not Path(n_target).is_relative_to(n_root):
        raise PathOutsideProject("Path escapes the project", {"path": rel_path})
    if must_exist and not target.exists():
        raise NotFound("File not found", {"path": rel_path})
    return target


def canonical_rel(project_root: Path, rel_path: str) -> str:
    """The one spelling of a project-relative path: resolved, on-disk case, POSIX separators.

    Drafts, history and default roots are keyed on this, so `MAIN.TEX` and `sub/../main.tex`
    are the same file as `main.tex`.
    """
    target = resolve_in_project(project_root, rel_path)
    return os.path.relpath(target, Path(project_root).resolve()).replace("\\", "/")


def path_mover(moves: Iterable[tuple[str, str]]) -> Callable[[str], str]:
    """A function giving where a project-relative path is after `moves`, each (old path, new path). A moved folder
    takes everything below it along; a path that no move covers comes back as it is. Case is ignored as Windows
    does it."""
    by_key = {os.path.normcase(old): new for old, new in moves}

    def move(rel: str) -> str:
        parts = rel.replace("\\", "/").split("/")
        for n in range(len(parts), 0, -1):
            new = by_key.get(os.path.normcase("/".join(parts[:n])))
            if new is not None:
                return "/".join([new, *parts[n:]])
        return rel

    return move
