"""OneDrive "online-only" files (spec: OneDrive-synced project folders)."""
import os
import posixpath
import re
from collections.abc import Iterable
from pathlib import Path

# FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS: set on a cloud-only file; reading it downloads it [T].
RECALL_ON_DATA_ACCESS = 0x400000


def is_cloud_only(path: Path) -> bool:
    """True when reading `path` would download it. Never opens or reads the file.

    A stat that fails, or a platform without st_file_attributes, means not cloud-only.
    """
    try:
        attrs = getattr(os.stat(path), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attrs & RECALL_ON_DATA_ACCESS)


def unavailable_message(name: str) -> str:
    return (
        f"{name} is only in OneDrive and couldn't be downloaded. "
        "Start OneDrive or check your connection, then try again."
    )


_SOURCE_SUFFIXES = (".tex", ".bib", ".cls", ".sty")
_MAX_SOURCES = 20000  # files looked at, as the project tree caps its walk


def _named_in_log(rel: str, root_rel: str, absolute: str, log: str) -> bool:
    """The log names the file by its path as TeX writes it, relative to the root's folder (latexmk runs
    there): opened, `(./sub/chap.tex` or `(../shared/x.tex`; not found, ``File `sub/chap.tex' not found``;
    or, without the .tex TeX added, ``I can't find file `sub/chap'``. Its absolute path (as a .blg may
    write it) counts too. No word character, dot, dash or slash may come just before or after, so
    `old/chap.tex` is not `chap.tex` and `mychap.tex` is not `chap.tex`. `log` is lower-case with
    forward slashes. A path that TeX's 79-column wrapping splits is missed: the file is then not blamed.
    """
    path = posixpath.relpath(rel, posixpath.dirname(root_rel) or ".").lower()
    named = rf"(?<![\w./\\-])(?:\./)?{re.escape(path)}(?![\w./-])|(?<![\w./-]){re.escape(absolute)}(?![\w./-])"
    if re.search(named, log):
        return True
    return path.endswith(".tex") and re.search(
        rf"i can't find file `(?:\./)?{re.escape(path[:-4])}'", log) is not None


def _cloud_only_sources(project_root: Path) -> list[str]:
    """Project-relative paths of the cloud-only .tex, .bib, .cls and .sty files, at any depth.
    Only stats files; skips hidden folders, links and junctions."""
    found: list[str] = []
    seen = 0
    for dirpath, dirnames, filenames in os.walk(project_root):
        here = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and not (here / d).is_symlink()
                             and not os.path.isjunction(here / d))
        for name in sorted(filenames):
            seen += 1
            if seen > _MAX_SOURCES:
                return found
            if name.lower().endswith(_SOURCE_SUFFIXES) and is_cloud_only(here / name):
                found.append((here / name).relative_to(project_root).as_posix())
    return found


def unfetched_inputs(project_root: Path, root_rel: str, log_text: str) -> list[str]:
    """Project-relative paths of the cloud-only source files a failed build tried to read.

    With OneDrive running, TeX downloads what it reads, so a file still cloud-only after the build was
    either not fetched or never reached; only the files `log_text` names count (see _named_in_log), so a
    build that stopped at a missing package blames no chapter. A cloud-only root always counts: the
    compile had to start from it. Candidates are all the project's .tex, .bib, .cls and .sty files,
    nested inputs included. No project file is opened or read.
    """
    found = [root_rel] if is_cloud_only(project_root / root_rel) else []
    log = log_text.replace("\\", "/").lower()
    base = os.path.abspath(project_root).replace("\\", "/").lower()
    for rel in _cloud_only_sources(project_root):
        if rel != root_rel and _named_in_log(rel, root_rel, f"{base}/{rel.lower()}", log):
            found.append(rel)
    return found


def conflict_copies(rel_paths: Iterable[str], computer: str | None = None) -> list[tuple[str, str]]:
    """`(copy, original)` pairs among project-relative POSIX paths, sorted by copy.

    OneDrive keeps both versions of a clashing edit and names the other one `<stem>-<COMPUTERNAME>.<ext>`
    (or `...-<n>.<ext>`), compared without regard to case. It counts only when `<stem>.<ext>` is in the
    same folder. An unset, empty or all-digit computer name gives no copies: Windows has no all-digit
    computer names, so `chapter-1.tex` must never match.
    """
    if computer is None:
        computer = os.environ.get("COMPUTERNAME", "")
    if not computer or computer.isdigit():
        return []
    paths = set(rel_paths)
    pattern = re.compile(rf"^(?P<stem>.+)-{re.escape(computer)}(?:-\d+)?(?P<ext>\.[^.]+)$", re.IGNORECASE)
    pairs = []
    for rel in paths:
        folder, _, name = rel.rpartition("/")
        m = pattern.match(name)
        if m is None:
            continue
        original = f"{folder}/{m['stem']}{m['ext']}" if folder else m["stem"] + m["ext"]
        if original in paths:
            pairs.append((rel, original))
    return sorted(pairs)
