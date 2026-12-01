"""File operations and project tree. Deletion is Recycle Bin or refusal, never permanent."""
import ctypes
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from send2trash import send2trash

from studio.errors import (FileLocked, FileOperationFailed, InvalidRequest, NotFound, TargetExists,
                           TrashFailed, TrashUnavailable)
from studio.files.atomic import TMP_SUFFIX
from studio.files.classify import classify
from studio.files.pathguard import resolve_in_project

log = logging.getLogger(__name__)

_DRIVE_FIXED = 3  # GetDriveTypeW: DRIVE_FIXED


def norm_path(p: Path) -> str:
    return os.path.normcase(str(p))


def _map_oserror(exc: OSError, rel_path: str):
    """Write-path OSErrors become typed errors (spec: 423 for locks), never a bare 500."""
    if isinstance(exc, PermissionError):
        return FileLocked("The file or folder is locked or not writable", {"reason": "locked"})
    return FileOperationFailed("The operation failed", {"path": rel_path, "errno": exc.errno})


def create_entry(project_root: Path, rel_path: str, kind: Literal["file", "folder"]) -> None:
    target = resolve_in_project(project_root, rel_path)
    try:
        if kind == "folder":
            target.mkdir(exist_ok=False)
        else:
            with open(target, "xb"):
                pass
    except FileExistsError:
        raise TargetExists("Target already exists", {"path": rel_path}) from None
    except FileNotFoundError:
        raise NotFound("Parent folder not found", {"path": rel_path}) from None
    except OSError as exc:
        raise _map_oserror(exc, rel_path) from exc


def rename_entry(project_root: Path, src: str, dst: str) -> None:
    source = resolve_in_project(project_root, src, must_exist=True)
    # resolve() adopts the on-disk case of an existing file; keep the requested case.
    target = resolve_in_project(project_root, dst).parent / dst.replace("\\", "/").split("/")[-1]
    if target.exists() and not os.path.samefile(source, target):
        raise TargetExists("Target already exists", {"path": dst})
    src_n, dst_n = Path(norm_path(source)), Path(norm_path(target))
    if source.is_dir() and dst_n != src_n and dst_n.is_relative_to(src_n):
        raise InvalidRequest("A folder cannot be moved into itself", {"path": dst})
    try:
        os.rename(source, target)
    except FileExistsError:
        raise TargetExists("Target already exists", {"path": dst}) from None
    except FileNotFoundError:
        raise NotFound("Parent folder not found", {"path": dst}) from None
    except OSError as exc:
        raise _map_oserror(exc, dst) from exc


def _drive_type(path: Path) -> int:
    drive = os.path.splitdrive(str(path))[0]
    return ctypes.windll.kernel32.GetDriveTypeW(drive + "\\")


def trash_entries(project_root: Path, rel_paths: list[str]) -> None:
    targets = [resolve_in_project(project_root, p, must_exist=True) for p in rel_paths]
    for rel, target in zip(rel_paths, targets):
        if _drive_type(target) != _DRIVE_FIXED:
            raise TrashUnavailable("Recycle Bin is not available on this drive", {"path": rel})
    for rel, target in zip(rel_paths, targets):
        try:
            send2trash(str(target))
        except OSError as exc:
            raise TrashFailed("Could not move to the Recycle Bin", {"path": rel, "error": str(exc)}) from exc


@dataclass
class TreeNode:
    name: str
    path: str
    kind: Literal["file", "dir", "link"]
    file_class: str | None = None
    size: int | None = None
    children: "list[TreeNode] | None" = None
    unreadable: bool = False


def _is_link(entry: os.DirEntry) -> bool:
    return entry.is_symlink() or entry.is_junction()


def build_tree(project_root: Path, limit: int = 20000) -> tuple[TreeNode, bool]:
    """Walk the project. An unreadable folder keeps its node (unreadable=True); a vanished entry is skipped."""
    root = Path(project_root).resolve()
    count = 0
    truncated = False

    def classify_entry(e: os.DirEntry):
        """(kind, size) or None if the entry vanished, cannot be inspected, or cannot be sent."""
        try:
            e.name.encode("utf-8")  # another program can create a name no JSON response can carry
        except UnicodeEncodeError:
            log.warning("skipping a file with an undecodable name in the project tree")
            return None
        try:
            if _is_link(e):
                return "link", None
            if e.is_dir(follow_symlinks=False):
                return "dir", None
            return "file", e.stat(follow_symlinks=False).st_size
        except OSError:
            return None

    def walk(directory: Path, rel: str) -> tuple[list[TreeNode], bool]:
        nonlocal count, truncated
        try:
            with os.scandir(directory) as it:
                entries = [(e, c) for e in it if not e.name.endswith(TMP_SUFFIX)
                           if (c := classify_entry(e)) is not None]
        except OSError:
            return [], False
        entries.sort(key=lambda ec: (ec[1][0] != "dir", ec[0].name.lower()))
        nodes: list[TreeNode] = []
        for e, (kind, size) in entries:
            if count >= limit:
                truncated = True
                break
            count += 1
            child_rel = f"{rel}/{e.name}" if rel else e.name
            if kind == "link":
                nodes.append(TreeNode(e.name, child_rel, "link"))
            elif kind == "dir":
                children, readable = walk(Path(e.path), child_rel)
                nodes.append(TreeNode(e.name, child_rel, "dir", children=children, unreadable=not readable))
            else:
                nodes.append(TreeNode(e.name, child_rel, "file", classify(child_rel), size))
        return nodes, True

    children, readable = walk(root, "")
    return TreeNode(root.name, "", "dir", children=children, unreadable=not readable), truncated