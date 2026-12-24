"""Moving files and folders inside a project (spec 5.2). `plan_move` works out what would happen and changes nothing;
`apply_move` does it, and undoes everything if a step fails.

Paths are project-relative with `/`, and those of a plan are the ones before the move unless said otherwise."""
import hashlib
import json
import logging
import os
import posixpath
import re
import sqlite3
import sys
import uuid
from collections.abc import Callable, Container, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path
from typing import Literal

from send2trash import send2trash

from studio.agent.changes import Change, _locate, list_pending
from studio.analysis.refs import (PACKAGE_SUFFIXES, STYLE_SUFFIXES, Edit, PathPlan, Source, apply_edits, moved_path,
                                  plan_updates)
from studio.analysis.roots import detect_roots
from studio.config import AppPaths
from studio.errors import (FileLocked, FileOperationFailed, InvalidRequest, MoveChanged, MoveIncomplete, NotFound,
                           StudioError, TrashUnavailable)
from studio.files import movenote
from studio.files.atomic import SIDE_NAME_LENGTH, atomic_write_bytes, hash_bytes, side_name
from studio.files.classify import classify
from studio.files.cloud import is_cloud_only
from studio.files.drafts import _file as _draft_file
from studio.files.drafts import Draft, draft_checker, list_drafts, move_draft, undo_move_draft
from studio.files.history import record
from studio.files.ops import _DRIVE_FIXED, TreeNode, _drive_type, build_tree
from studio.files.pathguard import canonical_rel, path_mover, resolve_in_project, validate_name
from studio.files.save import _read_bytes_with_retry, _save_lock, _with_lock_retry, read_text, recent_writes
from studio.files.textcodec import _decode_bytes, encode
from studio.files.upload import _ASIDE_SUFFIX, _free_name
from studio.projects.profiles import _tx, follow_rename, list_main_files
from studio.projects.registry import Project, _rename_retrying
from studio.session import move_session_paths

log = logging.getLogger(__name__)
MAX_FULL_PATH = 259  # Windows' MAX_PATH of 260 less its ending null; not every TeX tool handles longer paths

OnClash = Literal["replace", "keep_both", "skip"]


@dataclass(frozen=True)
class Item:
    src: str
    dst: str  # the full new path


@dataclass(frozen=True)
class Clash:
    """An item whose new name is taken and for which the user has not chosen yet."""
    src: str
    dst: str
    can_replace: bool
    why_not: str | None


@dataclass(frozen=True)
class Block:
    code: Literal["unsaved", "window_silent", "agent_change", "build", "path_too_long", "link", "read_only"]
    path: str | None
    only_updates: bool  # the move itself is possible, without the path updates


@dataclass(frozen=True)
class MovePlan:
    items: tuple[Item, ...]  # what moves: without skipped items, open clashes and links
    replaced: frozenset[str]  # the files that give way, as they are spelled on disk
    clashes: tuple[Clash, ...]
    blocked: tuple[Block, ...]
    paths: PathPlan  # offsets are into the text `read_text` gives
    hashes: dict[str, str]  # of each file to be edited or replaced
    cloud_only: tuple[str, ...]  # files not searched for paths, because reading would download them
    unread: tuple[str, ...]  # files not searched either: locked, too large or not text
    moved_styles: tuple[str, ...]  # moved .sty and .cls files: lines that load them are not checked
    token: str  # stands for all of the above that decides what is written; not for `blocked`, `unread` or mentions


@dataclass(frozen=True)
class MoveResult:
    moves: tuple[Item, ...]
    edited: tuple[tuple[str, str], ...]  # (new path, hash) of each file whose lines were changed
    main_files_moved: bool
    # (path, where it is now) of each replaced file that could not be sent to the Recycle Bin or deleted
    kept_aside: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class _InUse:
    """Paths the app holds work for, by `_key`."""
    main_files: frozenset[str]
    unsaved: frozenset[str]
    drafts: frozenset[str]
    agent: frozenset[str]
    has_draft: Callable[[str], bool]  # also true of a draft file that can't be read


def _key(rel: str) -> str:
    return os.path.normcase(rel)  # Windows ignores case; also makes every separator the same


def _keys(rels: Iterable[str]) -> frozenset[str]:
    return frozenset(map(_key, rels))


def _within(key: str, folder: str) -> bool:
    """Whether the path is `folder` or below it (both as `_key` gives them)."""
    return key == folder or key.startswith(folder + os.sep)


def _owner(key: str, items: Container[str]) -> str | None:
    """The one of `items` that takes the path along: itself, or the nearest folder above it (all by `_key`)."""
    while key and key not in items:
        key = key.rpartition(os.sep)[0]
    return key or None


# ---- What moves, and where to -----------------------------------------------------------------

def _clean(rel: str) -> str:
    """The path without `.` and `..`, checked before anything is looked up on disk."""
    norm = posixpath.normpath(rel.replace("\\", "/"))
    for part in norm.split("/"):
        validate_name(part)
    return norm


def _through_link(root: Path, rel: str) -> bool:
    here = root
    for part in rel.split("/"):
        here /= part
        if here.is_symlink() or here.is_junction():
            return True
    return False


def _long_name(root: Path, rel: str) -> str:
    """The path in the spelling on disk if it uses an 8.3 short name, else as it is, its case included."""
    if not os.path.lexists(root / rel) or _through_link(root, rel):
        return rel
    real = canonical_rel(root, rel)
    return real if _key(real) != _key(rel) else rel


def _selected(root: Path, wanted: list[Item]) -> tuple[list[Item], list[Block]]:
    """The items that move, in the spelling on disk, and the links among them, which can't."""
    cleaned = [Item(_clean(i.src), _clean(i.dst)) for i in wanted]
    if len({_key(posixpath.dirname(i.dst)) for i in cleaned}) > 1:
        raise InvalidRequest("Items can only be moved to one folder at a time")
    folder = posixpath.dirname(cleaned[0].dst) if cleaned else ""
    if _through_link(root, folder):
        return [], [Block("link", folder, False)]
    folder = folder and canonical_rel(root, folder)
    found: dict[str, Item] = {}
    links: dict[str, Block] = {}
    for item in cleaned:
        if _through_link(root, item.src):
            links[_key(item.src)] = Block("link", item.src, False)
            continue
        src = resolve_in_project(root, item.src, must_exist=True).relative_to(root).as_posix()
        placed = Item(src, _long_name(root, posixpath.join(folder, posixpath.basename(item.dst))))
        if found.setdefault(_key(src), placed) != placed:
            raise InvalidRequest("An item can only be moved to one place", {"path": src})
    items = []
    for key, item in found.items():
        if _owner(os.path.dirname(key), found):
            continue  # it goes along with its folder
        if _key(item.dst) != key and _within(_key(item.dst), key) and (root / item.src).is_dir():
            raise InvalidRequest("A folder cannot be moved into itself", {"path": item.dst})
        items.append(item)
    if folder and not (root / folder).is_dir():
        raise NotFound("Folder not found", {"path": folder})
    # A link inside a selected folder is reported with that folder.
    return ([i for i in items if i.src != i.dst],
            [block for key, block in links.items() if not _owner(os.path.dirname(key), found)])


def _needs_missing_bin(path: Path) -> bool:
    """Whether the file, once replaced, belongs in the Recycle Bin (text goes to History) but its drive has none."""
    return classify(path.name) != "source" and _drive_type(path) != _DRIVE_FIXED


def _why_not_replace(root: Path, item: Item, in_use: _InUse, moving: frozenset[str]) -> str | None:
    """Why the file at the item's new path can't be replaced; None if it can."""
    target, key = root / item.dst, _key(item.dst)
    if not os.path.lexists(target):
        return "A deleted file with this name still has unsaved work."
    if target.is_dir() or target.is_symlink() or target.is_junction():
        return "A folder or link can't be replaced."
    if (root / item.src).is_dir():
        return "A folder can't replace a file."
    if key in moving:
        return "The file with this name is being moved too."
    if key in in_use.main_files:  # the project's own only, not every file that could be one
        return "It is a main file."
    if key in in_use.unsaved:
        return "It has unsaved edits."
    if key in in_use.drafts or in_use.has_draft(item.dst):
        return "It has unsaved work from an earlier session."
    if key in in_use.agent:
        return "It has a change by an agent that is waiting for you."
    if is_cloud_only(target):  # neither its History entry nor its hash can be made without downloading it
        return "It is only in OneDrive, not on this computer."
    if _needs_missing_bin(target):
        return "This drive has no Recycle Bin to keep the old file in."
    return None


def _contents(root: Path, src: str, drafts: Iterable[str]) -> list[str]:
    """What the item takes along, as endings of its path: itself, and below a folder every file and draft."""
    own, top = _key(src), root / src
    below = [os.path.join(folder, name)[len(str(top)):] for folder, _, names in os.walk(top) for name in names]
    return ["", *below, *(held[len(own):] for held in drafts if held != own and _within(held, own))]


def _settle_clashes(root: Path, items: list[Item], on_clash: dict[str, OnClash],
                    in_use: _InUse) -> tuple[list[Item], frozenset[str], list[Clash]]:
    """(the items that move, the files they replace, the clashes still to be decided)."""
    choices = {_key(_long_name(root, _clean(src))): choice for src, choice in on_clash.items()}
    moving, wanted = _keys(i.src for i in items), _keys(i.dst for i in items)
    settled: list[Item] = []
    replaced: set[str] = set()
    clashes: list[Clash] = []
    claimed: set[str] = set()  # new names of the items so far
    contents: dict[str, list[str]] = {}

    def taken(dst: str, src: str) -> bool:
        key, own = _key(dst), _key(src)
        if key == own:  # only the case of its name changes
            return False
        if src not in contents:
            contents[src] = _contents(root, src, in_use.drafts)
        return os.path.lexists(root / dst) or any(
            _within(held, key) and not _within(held, own) for held in in_use.drafts | in_use.unsaved) or any(
            in_use.has_draft(dst + ending) for ending in contents[src])

    for item in items:
        second = _key(item.dst) in claimed
        if second or taken(item.dst, item.src):
            choice = choices.get(_key(item.src))
            if choice == "skip":
                continue
            if choice == "keep_both":
                def in_the_way(path: Path) -> bool:
                    rel = path.relative_to(root).as_posix()
                    return _key(rel) in wanted | claimed or taken(rel, item.src)
                free = _free_name(root / item.dst, in_the_way, folder=(root / item.src).is_dir())
                item = Item(item.src, free.relative_to(root).as_posix())
                if item.src == item.dst:
                    continue  # the free name is the one it has
            else:
                why_not = ("Another selected item has the same name." if second
                           else _why_not_replace(root, item, in_use, moving))
                if choice is None:
                    clashes.append(Clash(item.src, item.dst, why_not is None, why_not))
                    claimed.add(_key(item.dst))
                    continue
                if why_not:
                    raise InvalidRequest(f"{item.dst} can't be replaced. {why_not}", {"path": item.dst})
                replaced.add(canonical_rel(root, item.dst))
        claimed.add(_key(item.dst))
        settled.append(item)
    return settled, frozenset(replaced), clashes


# ---- Reading the project ----------------------------------------------------------------------

def _files(root: Path) -> tuple[frozenset[str], list[str]]:
    """(every file of the project, every link), hidden folders included. A link to a file is in both; what a
    linked folder holds is left out."""
    found: list[str] = []
    links: list[str] = []

    def walk(node: TreeNode) -> None:
        for child in node.children or []:
            if child.kind == "dir":
                walk(child)
                continue
            if child.kind == "link":
                links.append(child.path)
            if child.kind == "file" or (root / child.path).is_file():
                found.append(child.path)

    walk(build_tree(root, limit=sys.maxsize)[0])
    return frozenset(found), sorted(links)


def _draft_error(path: str | None, exc: Exception) -> StudioError:
    """Why the draft of `path` can't be used; None if it is not known whose draft it is."""
    whose = posixpath.basename(path) if path else "a file in this project"
    known = {"path": path} if path else {}
    if isinstance(exc, (PermissionError, FileLocked)):
        return FileLocked(f"The unsaved work of {whose} is locked by another program", {"reason": "locked", **known})
    return FileOperationFailed(f"The unsaved work of {whose} can't be read or moved", known)


def _list_drafts(paths: AppPaths, project: Project, root: Path,
                 moves: Iterable[tuple[str, str]] = ()) -> list[Draft]:
    """The project's drafts, or an error if one can't be read now. `moves` are those already made on disk."""
    try:
        return list_drafts(paths, project.id, strict=True)
    except OSError as exc:
        old_path = path_mover((new, old) for old, new in moves)
        path = next((old for old in map(old_path, sorted(_files(root)[0]))
                     if _draft_file(paths, project.id, old) == Path(exc.filename or "")), None)
        raise _draft_error(path, exc) from exc


def _read_sources(root: Path, files: Iterable[str]) -> tuple[dict[str, Source], dict[str, str], list[str], list[str]]:
    """(texts, their files' hashes, cloud-only files, unreadable files) of the files searched for paths. The text is
    `read_text(root, path).content`: line ends as LF, no BOM."""
    sources: dict[str, Source] = {}
    hashes: dict[str, str] = {}
    cloud_only: list[str] = []
    unread: list[str] = []
    for rel in files:
        if not rel.lower().endswith((".tex", *STYLE_SUFFIXES)):
            continue
        if is_cloud_only(root / rel):
            cloud_only.append(rel)
            continue
        if (root / rel).is_symlink():
            continue  # its text belongs to another file
        try:
            text = read_text(root, rel)
        except (StudioError, OSError):
            unread.append(rel)
            continue
        sources[rel] = Source(text.content, text.encoding)
        hashes[rel] = text.hash
    return sources, hashes, sorted(cloud_only), sorted(unread)


def _digest(path: Path) -> str:
    """The same as `hash_bytes` of its content, without holding a large file in memory."""
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _hash_file(root: Path, rel: str) -> str:
    """The hash of a file that is to be replaced."""
    try:
        return _with_lock_retry(root / rel, _digest, rel)
    except FileNotFoundError:
        raise NotFound("File not found", {"path": rel}) from None


# ---- Blocks -----------------------------------------------------------------------------------

def _length(path: Path) -> int:
    return len(str(path).encode("utf-16-le")) // 2  # as Windows counts


def _move_blocks(root: Path, by_src: dict[str, Item], moved: dict[str, str], links: list[str],
                 unsaved: frozenset[str]) -> list[Block]:
    """What stops the move itself; of the paths that get too long, the longest of each item. `moved`: each moved
    path with the key in `by_src` of the item that takes it along. `links`: every link of the project; one in a
    moved folder stops it, since paths through the link can't be followed."""
    blocks = [Block("unsaved", path.replace("\\", "/"), False) for path in sorted(unsaved)
              if _owner(_key(path), by_src)]
    blocks += [Block("link", link, False) for link in links if _owner(_key(link), by_src)]
    longest: dict[str, tuple[int, str]] = {}
    for path, owner in moved.items():
        new = _length(root / moved_path(path, [(by_src[owner].src, by_src[owner].dst)]))
        if new > MAX_FULL_PATH and new > _length(root / path):  # one that is too long already may keep its length
            longest[owner] = max(longest.get(owner, (0, "")), (new, path))
    return blocks + [Block("path_too_long", path, False) for _, path in longest.values()]


def _side_blocks(root: Path, replaced: Iterable[str], edited: Iterable[str],
                 moves: list[tuple[str, str]]) -> list[Block]:
    """Files beside which the short-lived file does not fit that a replacement or an edit needs."""
    def fits(rel: str) -> bool:
        return _length((root / rel).parent) + 1 + SIDE_NAME_LENGTH <= MAX_FULL_PATH
    move = path_mover(moves)
    return ([Block("path_too_long", path, False) for path in sorted(replaced) if not fits(path)]
            + [Block("path_too_long", path, True) for path in dict.fromkeys(edited) if not fits(move(path))])


def _undo_lost(text: str, edits: list[Edit], change: Change) -> bool:
    """Whether the agent's block, found in `text` now, would not be found in its place after the edits: one of
    them is inside it, or makes another line the same as it."""
    at = _locate(text, change)
    if at is None:
        return False  # it can't be undone as it is
    shifted = at + sum(len(e.new_name) - (e.end - e.start) for e in edits if e.end <= at)
    return _locate(apply_edits(text, edits), change) != shifted


def _update_blocks(root: Path, edits: tuple[Edit, ...], sources: dict[str, Source], in_use: _InUse,
                   pending: list[Change], moved_unsaved: frozenset[str]) -> list[Block]:
    """What stops only the path updates. `moved_unsaved`: unsaved files that already stop the move."""
    by_file: dict[str, list[Edit]] = {}
    for edit in edits:
        by_file.setdefault(edit.path, []).append(edit)
    blocks = []
    for path, own in by_file.items():
        key = _key(path)
        if key in in_use.unsaved | in_use.drafts and key not in moved_unsaved:
            blocks.append(Block("unsaved", path, True))
        if any(_key(c.path) == key and _undo_lost(sources[path].text, own, c) for c in pending):
            blocks.append(Block("agent_change", path, True))
        if not os.access(root / path, os.W_OK):
            blocks.append(Block("read_only", path, True))
    return blocks


# ---- The plan ---------------------------------------------------------------------------------

def _token(items: list[Item], replaced: frozenset[str], edits: tuple[Edit, ...], hashes: dict[str, str]) -> str:
    decided = {"items": sorted((i.src, i.dst) for i in items), "replaced": sorted(replaced),
               "edits": [asdict(e) for e in edits], "hashes": hashes}
    return hashlib.sha256(json.dumps(decided, sort_keys=True).encode("ascii")).hexdigest()


def plan_move(conn: sqlite3.Connection, paths: AppPaths, project: Project, items: list[Item],
              on_clash: dict[str, OnClash], unsaved: frozenset[str] = frozenset(), silent: bool = False,
              building: bool = False) -> MovePlan:
    """What moving `items` would do. `on_clash` holds the user's choices by the item's old path; `unsaved` the
    paths open windows report, `silent` whether one did not answer, `building` whether a build runs or waits.

    An item with an open clash is left out of the rest of the plan until the user has chosen."""
    root = Path(project.path).resolve()
    selected, blocked = _selected(root, items)
    pending = list_pending(conn, project.id)
    main_files = [m.rel_path for m in list_main_files(conn, project.id)]
    in_use = _InUse(_keys(main_files), _keys(unsaved), _keys(d.rel_path for d in _list_drafts(paths, project, root)),
                    _keys(c.path for c in pending), draft_checker(paths, project.id))
    moving, replaced, clashes = _settle_clashes(root, selected, on_clash, in_use)
    if silent:
        blocked.append(Block("window_silent", None, False))
    if building:
        blocked.append(Block("build", None, False))

    path_plan, hashes = PathPlan((), (), 0), {}
    cloud_only: list[str] = []
    unread: list[str] = []
    styles: list[str] = []
    if moving:
        files, links = _files(root)
        sources, source_hashes, cloud_only, unread = _read_sources(root, files)
        detected = [c.rel_path for c in detect_roots(root, skip=frozenset(cloud_only))]
        path_plan = plan_updates(sources, files, list(dict.fromkeys(main_files + detected)),
                                 [(i.src, i.dst) for i in moving], replaced)
        hashes = {e.path: source_hashes[e.path] for e in path_plan.edits}
        hashes.update((path, _hash_file(root, path)) for path in replaced)
        by_src = {_key(i.src): i for i in moving}
        moved = {path: owner for path in [*(i.src for i in moving), *files] if (owner := _owner(_key(path), by_src))}
        styles = sorted(path for path in moved if path in files and path.lower().endswith(PACKAGE_SUFFIXES))
        stops = _move_blocks(root, by_src, moved, links, unsaved)
        blocked += stops
        blocked += _side_blocks(root, replaced, (e.path for e in path_plan.edits), [(i.src, i.dst) for i in moving])
        blocked += _update_blocks(root, path_plan.edits, sources, in_use, pending,
                                  _keys(b.path for b in stops if b.code == "unsaved"))
    return MovePlan(tuple(moving), replaced, tuple(clashes), tuple(blocked), path_plan, hashes, tuple(cloud_only),
                    tuple(unread), tuple(styles), _token(moving, replaced, path_plan.edits, hashes))


# ---- Moving -----------------------------------------------------------------------------------

@contextmanager
def _naming(root: Path, path: str, new: str | None = None) -> Iterator[None]:
    """Turn what goes wrong with the file or folder, or with its move to `new`, into an error that names it."""
    try:
        yield
    except (FileNotFoundError, FileExistsError) as exc:
        if isinstance(exc, FileExistsError) or not os.path.lexists(root / path):
            raise _changed(path) from exc
        if new is not None and os.path.lexists(root / new):
            raise _changed(path) from exc
        if new is not None and not (root / new).parent.is_dir():
            raise NotFound("Folder not found", {"path": posixpath.dirname(new)}) from exc
        # Windows also says "not found" of a name that does not fit, which another preview would not change.
        raise FileOperationFailed(f"{posixpath.basename(path)} could not be moved or changed", {"path": path}) from exc
    except (PermissionError, FileLocked) as exc:
        raise FileLocked(f"{posixpath.basename(path)} is locked by another program",
                         {"reason": "locked", "path": path}) from exc
    except (OSError, FileOperationFailed) as exc:
        raise FileOperationFailed(f"{posixpath.basename(path)} could not be moved or changed", {"path": path}) from exc


@contextmanager
def _naming_draft(path: str) -> Iterator[None]:
    try:
        yield
    except (OSError, FileLocked, FileOperationFailed) as exc:
        raise _draft_error(path, exc) from exc


def _identity(path: Path) -> tuple[int, int]:
    info = os.lstat(path)
    return info.st_dev, info.st_ino


def _signature(path: Path) -> tuple[int, ...]:
    """Changes when the file is written to or replaced."""
    info = os.lstat(path)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _is_at(root: Path, rel: str, itself: tuple[int, int]) -> bool:
    """Whether that very file or folder is there, in this spelling."""
    try:
        return _identity(root / rel) == itself and posixpath.basename(rel) in os.listdir((root / rel).parent)
    except FileNotFoundError:
        return False


def _changed(path: str) -> MoveChanged:
    return MoveChanged(f"{posixpath.basename(path)} has changed since the preview", {"path": path})


def _read_expected(root: Path, rel: str, expected: str) -> bytes:
    """The file's content, if it still has the hash it was planned with."""
    with _naming(root, rel):
        data = _read_bytes_with_retry(root / rel, rel)
    if hash_bytes(data) != expected:
        raise _changed(rel)
    return data


def _aside_name(root: Path, rel: str) -> str:
    """Where the replaced file is set aside: under a name that shows in the Recycle Bin which file it was, if that
    fits, else under the short one that `_side_blocks` made sure of."""
    folder, name = posixpath.split(rel)
    short = side_name(_ASIDE_SUFFIX)
    long = posixpath.join(folder, f".{name}{short}")
    return long if _length(root / long) <= MAX_FULL_PATH else posixpath.join(folder, short)


def _read_session(paths: AppPaths) -> bytes | None:
    """The stored window sessions; None if there are none, or if they can't be read, which is no reason to refuse a
    move: the next start then doesn't find the moved files' tabs."""
    try:
        return _read_bytes_with_retry(paths.session_file)
    except FileNotFoundError:
        return None
    except (OSError, StudioError):
        log.warning("could not read the session file; its tabs do not follow the move", exc_info=True)
        return None


def _write(root: Path, rel: str, data: bytes) -> None:
    with _naming(root, rel):
        recent_writes.note(root / rel, hash_bytes(data))
        atomic_write_bytes(root / rel, data)


def _edited(data: bytes, edits: list[Edit]) -> bytes:
    """The file's bytes with only the names in `edits` changed: every line keeps its own ending."""
    raw, encoding = _decode_bytes(data)
    lines = apply_edits(raw.replace("\r\n", "\n"), edits).split("\n")
    ends = [*re.findall(r"\r?\n", raw), ""]
    return encode("".join(line + end for line, end in zip(lines, ends, strict=True)), encoding, "lf")


def follow_move(conn: sqlite3.Connection, project_id: str, moves: list[tuple[str, str]]) -> bool:
    """Point all the database keeps about these files and folders at their new paths; whether a main file moved."""
    # Rows already at a new path, such as the history of a replaced file, take the new spelling of its name.
    move = path_mover([*((dst, dst) for _, dst in moves), *moves])
    own, builds = "project_id = ?", "build_id IN (SELECT id FROM builds WHERE project_id = ?)"
    with _tx(conn):
        main_file = sum(follow_rename(conn, project_id, src, dst) for src, dst in moves) > 0
        for update, column, scope in (("history_entries", "rel_path", own), ("agent_changes", "rel_path", own),
                                      ("build_inputs", "rel_path", builds), ("problems", "file", builds)):
            rows = conn.execute(f"SELECT DISTINCT {column} FROM {update} WHERE {scope} AND {column} IS NOT NULL",
                                (project_id,)).fetchall()
            # A build may have used both the moved file and the one it replaces: one row is left.
            conn.executemany(f"UPDATE OR REPLACE {update} SET {column} = ? WHERE {scope} AND {column} = ?",
                             [(move(old), project_id, old) for (old,) in rows if move(old) != old])
    return main_file


class _Undo:
    """The reverse of each step begun so far."""

    def __init__(self) -> None:
        self._steps: list[tuple[Callable[[], object], str, str | None, bool]] = []

    def add(self, reverse: Callable[[], object], path: str = "", now: str | None = None, draft: bool = False) -> None:
        """`path` is what the step changes, by its old path, and `now` where the step puts it, if elsewhere. The step
        without a path is the one for the stored window sessions."""
        self._steps.append((reverse, path, now, draft))

    def run(self) -> dict[str, object] | None:
        """Reverse everything, last step first. Returns what could not be put back, as `MoveIncomplete` tells it."""
        failed = []
        for step in reversed(self._steps):
            try:
                step[0]()
            except BaseException:  # whatever stops one step, the others are still undone
                log.exception("could not undo a step of a move: %s", step[1] or "stored window sessions")
                failed.append(step)
        if not failed:
            return None
        # A changed file whose text could not be put back may also be in a place that could not be undone.
        where = path_mover((path, now) for _, path, now, draft in failed if now and not draft)
        files = {path: where(path) for _, path, _, draft in reversed(failed) if path and not draft}
        return {"files": [{"path": path, "now": now} for path, now in files.items()],
                "tabs": any(not path for _, path, _, _ in failed),
                "drafts": [{"path": path, "now": now} for _, path, now, draft in reversed(failed) if draft and now]}


def _forget_entries(conn: sqlite3.Connection, project_id: str, last: int, blobs: list[Path]) -> None:
    """Take back the move's history entries, which are those after row `last` (the save lock keeps others out), and
    those of their files that did not exist before."""
    try:
        conn.execute("DELETE FROM history_entries WHERE project_id = ? AND reason = 'before_move' AND rowid > ?",
                     (project_id, last))
        for blob in blobs:
            if not conn.execute("SELECT 1 FROM history_entries WHERE project_id = ? AND content_hash = ? LIMIT 1",
                                (project_id, blob.name)).fetchone():
                blob.unlink(missing_ok=True)
    except (OSError, sqlite3.Error):  # an entry too many does no harm
        log.exception("could not remove the history entries of an undone move")


def _discard(root: Path, asides: dict[str, str]) -> tuple[tuple[str, str], ...]:
    """Remove the replaced files (old path: where it is set aside). The move stands whatever happens here. Returns
    those that are still there."""
    kept = []
    for path, aside in asides.items():
        try:
            if classify(path) == "source":
                (root / aside).unlink()  # its text is in History
            else:
                send2trash(str(root / aside))
        except Exception as exc:
            log.warning("could not remove the replaced file %s; it is kept as %s (%s)", path, aside, exc)
            kept.append((path, aside))
    return tuple(kept)


def apply_move(conn: sqlite3.Connection, paths: AppPaths, project: Project, plan: MovePlan,
               update_paths: bool) -> MoveResult:
    """Carry out the plan, with its path updates if `update_paths`. If a step fails, everything done so far is undone
    and the error is raised; `MoveIncomplete` says where the files are that could not be put back.

    The caller has checked that the plan is current and that nothing blocks it. No rename overwrites a file: on
    Windows `Path.rename` fails if the new name is taken."""
    root = Path(project.path).resolve()
    edits: dict[str, list[Edit]] = {}
    for edit in plan.paths.edits if update_paths else ():
        edits.setdefault(edit.path, []).append(edit)
    replaced = sorted(plan.replaced)
    sources = [path for path in replaced if classify(path) == "source"]
    for path in replaced:
        if _needs_missing_bin(root / path):
            raise TrashUnavailable("Recycle Bin is not available on this drive", {"path": path})
    moves = [(item.src, item.dst) for item in plan.items]
    move = path_mover(moves)
    undo = _Undo()
    new_blobs: list[Path] = []
    asides = {path: _aside_name(root, path) for path in replaced}
    edited: list[tuple[str, str]] = []
    unmoved: set[str] = set()  # new paths of renames that failed
    refused: set[str] = set()  # files whose edit failed: at most an interrupted one was written

    def rename(src: str, dst: str) -> None:
        with _naming(root, src, dst):
            itself = _identity(root / src)
            undo.add(lambda: rename_back(src, dst, itself), src, dst)
            try:
                _rename_retrying(root / src, root / dst)
            except BaseException:
                unmoved.add(dst)
                raise

    def rename_back(src: str, dst: str, itself: tuple[int, int]) -> None:
        # A rename that failed and did not put the item at its new place never happened: what is at either place now
        # is another program's. After one that did happen the item may have a new identity, as an edited file has.
        if _is_at(root, src, itself) or (dst in unmoved and not _is_at(root, dst, itself)):
            return
        with _naming(root, dst, src):
            _rename_retrying(root / dst, root / src)

    def restore(rel: str, unwritten: tuple[int, ...], ours: str, before: bytes) -> None:
        try:
            if _signature(root / rel) == unwritten:
                return
            with _naming(root, rel):
                now = _read_bytes_with_retry(root / rel, rel)
            if now == before:
                return
            if hash_bytes(now) != ours:  # another program's newer text is not overwritten
                raise _changed(rel)
        except (OSError, StudioError):
            if rel in refused:  # whatever has become of the file, it was not our edit
                return
            raise
        _write(root, rel, before)

    def restore_session(before: bytes) -> None:
        if _read_bytes_with_retry(paths.session_file) != before:
            atomic_write_bytes(paths.session_file, before)

    def committed() -> bool:
        try:
            return (not conn.in_transaction and conn.execute(
                "SELECT 1 FROM finished_moves WHERE id = ?", (marker,)).fetchone() is not None)
        except sqlite3.Error:
            return False

    marker = uuid.uuid4().hex  # rolled back or committed with the rest, so it tells which of the two happened
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS finished_moves (id TEXT)")
    with _save_lock, movenote.noted(paths, marker, project.name, moves, list(asides.values())):
        last_entry = conn.execute("SELECT coalesce(max(rowid), 0) FROM history_entries").fetchone()[0]
        try:
            # The reverse of each step is registered before the step, and does nothing if the step did not happen.
            for path in [*edits, *sources]:
                data = _read_expected(root, path, plan.hashes[path])
                blob = paths.history / project.id / plan.hashes[path]
                if not blob.exists():
                    new_blobs.append(blob)
                record(conn, paths, project.id, path, data, "before_move")
            for path in replaced:
                rename(path, asides[path])
                with _naming(root, path):  # checked once nothing can open it by its name any more
                    if _with_lock_retry(root / asides[path], _digest) != plan.hashes[path]:
                        raise _changed(path)
            for src, dst in moves:
                rename(src, dst)
            for path, own in edits.items():
                new = move(path)
                before = _read_expected(root, new, plan.hashes[path])
                after = _edited(before, own)
                undo.add(partial(restore, new, _signature(root / new), hash_bytes(after), before), path)
                try:
                    _write(root, new, after)
                except BaseException:
                    refused.add(new)
                    raise
                edited.append((new, hash_bytes(after)))
            with _tx(conn):  # rolled back by any failure up to its commit, which comes last
                conn.execute("INSERT INTO finished_moves VALUES (?)", (marker,))
                main_files_moved = follow_move(conn, project.id, moves)
                for draft in _list_drafts(paths, project, root, moves):
                    old = draft.rel_path
                    if (new := move(old)) != old:
                        undo.add(partial(undo_move_draft, paths, project.id, draft, new), old, new, draft=True)
                        with _naming_draft(old):
                            move_draft(paths, project.id, old, new)
                if (stored := _read_session(paths)) is not None:
                    undo.add(partial(restore_session, stored))
                    move_session_paths(paths, project.id, moves, stored)
        except BaseException as exc:
            if not committed():
                if left := undo.run():  # history entries stay: one may hold the only copy of a file's old text
                    raise MoveIncomplete("The move failed and could not be undone completely", left) from exc
                _forget_entries(conn, project.id, last_entry, new_blobs)
                if isinstance(exc, OSError):
                    raise FileOperationFailed("The files could not be moved", {"errno": exc.errno}) from exc
                raise
            log.warning("a move was committed, then something failed; it stands", exc_info=exc)
        kept_aside = _discard(root, asides)
    return MoveResult(plan.items, tuple(edited), main_files_moved, kept_aside)
