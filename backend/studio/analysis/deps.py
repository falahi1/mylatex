"""Which project files a build used (from latexmk's .fls), and which files no main file uses (spec 3.5, 5.3)."""
import os
import posixpath
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from studio.analysis.roots import MAX_FILES, scan_bib_resources, scan_graphics, scan_inputs
from studio.files.classify import classify
from studio.files.ops import build_tree
from studio.files.textcodec import decode
from studio.errors import NotText
from studio.projects.profiles import list_main_files
from studio.projects.registry import get_project

GRAPHIC_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".eps")
_SUCCESS = ("succeeded", "succeeded_with_warnings")


@dataclass
class DepsOut:
    unused: list[str] = field(default_factory=list)
    estimated_for: list[str] = field(default_factory=list)
    last_builds: list[dict] = field(default_factory=list)


def read_fls_inputs(fls: Path, *, project_root: Path, link: Path | None, cwd: Path) -> set[str]:
    """Project-relative paths of the `INPUT` lines of a latexmk .fls that lie inside the project. A relative path
    is relative to `cwd` (where latexmk ran, possibly through `link`); the mapping of absolute, linked and 8.3
    paths is the SyncTeX one. Unreadable: an empty set."""
    from studio.build.manager import _DRIVE_OR_ROOT  # here: manager imports this module
    from studio.build.synctex import map_input
    try:
        text = Path(fls).read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return set()
    base = str(cwd).replace("\\", "/").rstrip("/")
    found: set[str] = set()
    for line in text.splitlines():
        if not line.startswith("INPUT "):
            continue
        raw = line[6:].strip().replace("\\", "/")
        if not raw:
            continue
        if not _DRIVE_OR_ROOT.match(raw):
            raw = posixpath.normpath(f"{base}/{raw}")
        try:
            rel, kind = map_input(raw, project_root=project_root, link=link, out_dir=None)
        except OSError:
            continue
        if kind == "project":
            found.add(rel)
    return found


def _read_text(path: Path) -> str | None:
    try:
        return decode(path.read_bytes()).text
    except (OSError, NotText):
        return None


def static_inputs(project_root: Path, root_rel: str) -> set[str]:
    r"""The root file and what it names with `\input`, `\include`, `\subfile`, `\includegraphics`, `\bibliography`
    and `\addbibresource`, found next to the including file's main file or at the project root, to
    MAX_INPUT_DEPTH levels. Only files inside the project that exist."""
    from studio.build.manager import MAX_INPUT_DEPTH
    base = Path(project_root).resolve()
    root_folder = posixpath.dirname(root_rel)
    found: set[str] = set()
    tex_seen: set[str] = set()

    def locate(name: str, suffixes: tuple[str, ...]) -> str | None:
        if not name or "\\" in name or "#" in name or "://" in name or os.path.isabs(name) or ":" in name:
            return None
        for folder in dict.fromkeys((root_folder, "")):
            for cand in (name, *(name + s for s in suffixes)):
                try:
                    path = (base / folder / cand).resolve()
                    if path.is_relative_to(base) and path.is_file():
                        return path.relative_to(base).as_posix()
                except (OSError, ValueError):
                    continue
        return None

    frontier = []
    if (base / root_rel).is_file():
        found.add(root_rel)
        tex_seen.add(root_rel)
        frontier.append(root_rel)
    for _ in range(MAX_INPUT_DEPTH + 1):  # the root's own names, then each level below it
        following = []
        for rel in frontier:
            text = _read_text(base / rel)
            if text is None:
                continue
            for name in scan_inputs(text):
                hit = locate(name, (".tex",)) if not name.lower().endswith(".tex") else locate(name, ())
                if hit and hit not in found:
                    found.add(hit)
                if hit and hit.lower().endswith(".tex") and hit not in tex_seen and len(tex_seen) < MAX_FILES:
                    tex_seen.add(hit)
                    following.append(hit)
            for name in scan_graphics(text):
                if hit := locate(name, GRAPHIC_SUFFIXES):
                    found.add(hit)
            for name in scan_bib_resources(text):
                if hit := locate(name, (".bib",)):
                    found.add(hit)
        frontier = following
    return found


def _files(node) -> list[str]:
    out = []
    for child in node.children or []:
        if child.kind == "file":
            out.append(child.path)
        elif child.kind == "dir":
            out.extend(_files(child))
    return out


def unused_files(conn: sqlite3.Connection, project_id: str) -> DepsOut:
    """Project files that no main file uses: the union, over main files, of the files of each profile's newest
    successful build. A main file with no such build (or with none recorded) is estimated from its source."""
    project = get_project(conn, project_id)
    mains = list_main_files(conn, project_id)
    out = DepsOut()
    if not mains:
        return out
    root = Path(project.path)
    used: set[str] = set()
    for main in mains:
        inputs: set[str] = set()
        for profile in main.profiles:
            row = conn.execute(
                "SELECT id, finished_at FROM builds WHERE profile_id = ? AND status IN (?, ?) "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1", (profile.id, *_SUCCESS)).fetchone()
            if row is None:
                continue
            out.last_builds.append({"root": main.rel_path, "profile_name": profile.name,
                                    "finished_at": row["finished_at"]})
            inputs.update(r["rel_path"] for r in conn.execute(
                "SELECT rel_path FROM build_inputs WHERE build_id = ?", (row["id"],)))
        if not inputs:
            out.estimated_for.append(main.rel_path)
            inputs = static_inputs(root, main.rel_path)
        used.update(inputs)
    used_keys = {u.casefold() for u in used}
    main_keys = {m.rel_path.casefold() for m in mains}
    tree, _ = build_tree(root)
    out.unused = sorted(
        rel for rel in _files(tree)
        if rel.casefold() not in used_keys and rel.casefold() not in main_keys
        and classify(rel) != "generated" and not any(part.startswith(".") for part in rel.split("/")))
    return out
