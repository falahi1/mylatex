"""Output folders under the build root: ownership marker, stale-file clearing, path limits."""
import ctypes
import hashlib
import os
import re
import stat
import unicodedata
from ctypes import wintypes
from pathlib import Path

from studio.errors import FileLocked, FileOperationFailed, OutputNotOwned, PathTooLong

MARKER = ".studio-output"
_MAX_CWD = 250
_MAX_OUT = 200


def _ascii_segment(name: str) -> str:
    """A folder name safe for latexmk and Biber: unchanged if ASCII, else an ASCII slug plus a short hash of
    the original, so "章" and "節" cannot collide. Perl turns non-ANSI argv characters into "?" and Biber
    fails on a non-ASCII output path [T]."""
    if name.isascii():
        return name
    base = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    base = re.sub(r"[^A-Za-z0-9 _-]+", "_", base).strip(" ._") or "folder"
    return f"{base}-{hashlib.sha256(name.encode('utf-8')).hexdigest()[:6]}"


_PROFILE_ID = re.compile(r"[0-9A-Za-z]{8}")


def output_dir_for(output_root: Path, slug: str, root_rel: str, profile_id: str | None) -> Path:
    """`<root>/<slug>/<root folder parts>/_p-<first 8 of the profile id>` (spec 5.3): each profile builds in a
    folder of its own, named by id so a renamed profile keeps its files. The root's folder parts come first, so
    a TeX \\include subfolder (below the profile folder) cannot clash with it. profile_id None is the folder of
    a build recorded before profiles, and the project's top folder for root "main.tex"."""
    parts = root_rel.replace("\\", "/").split("/")[:-1]
    if any(":" in part for part in parts) or root_rel.replace("\\", "/").startswith("/"):
        raise OutputNotOwned("Output folder would leave the output root",
                             {"slug": slug, "root": root_rel})
    parent = Path(*(_ascii_segment(p) for p in parts))
    if profile_id is not None:
        if not _PROFILE_ID.fullmatch(profile_id[:8]):
            raise OutputNotOwned("Not a profile id", {"slug": slug, "root": root_rel})
        parent = parent / f"_p-{profile_id[:8]}"
    out_dir = Path(output_root) / slug / parent
    n_root = os.path.normcase(str(Path(output_root).resolve()))
    n_out = os.path.normcase(str(out_dir.resolve()))
    if n_out == n_root or not Path(n_out).is_relative_to(n_root):
        raise OutputNotOwned("Output folder would leave the output root",
                             {"slug": slug, "root": root_rel})
    return out_dir


def _is_link(p: Path) -> bool:
    """True for symlinks and junctions, which must be unlinked, never followed."""
    return p.is_symlink() or p.is_junction()


def _remove(p: Path, failed: list | None = None) -> None:
    """Delete p. With `failed`, an OSError is recorded there as (path, error) and the rest goes on."""
    try:
        if _is_link(p):
            if p.is_dir():
                os.rmdir(p)
            else:
                os.unlink(p)
        elif p.is_dir():
            before = 0 if failed is None else len(failed)
            for child in list(p.iterdir()):
                _remove(child, failed)
            if failed is None or len(failed) == before:  # a folder with an undeleted child stays
                os.rmdir(p)
        else:
            os.chmod(p, stat.S_IWRITE)
            os.unlink(p)
    except OSError as e:
        if failed is None:
            raise
        failed.append((p, e))


def _clear(out_dir: Path, failed: list | None = None) -> None:
    for child in list(out_dir.iterdir()):
        if child.name != MARKER:
            _remove(child, failed)


def _locked(e: OSError) -> bool:
    return isinstance(e, PermissionError) or getattr(e, "winerror", None) in (5, 32, 33)


def _raise_failures(failed: list) -> None:
    """Locked files give 423 file_locked, which a user can fix by closing the viewer; anything else 500."""
    if not failed:
        return
    locked = [p.name for p, e in failed if _locked(e)]
    if locked:
        raise FileLocked("Some output files are open in another program", {"locked": locked})
    raise FileOperationFailed("Some output files could not be deleted",
                              {"failed": [p.name for p, _ in failed]})


def _marked(folder: Path) -> bool:
    marker = folder / MARKER
    return not _is_link(folder) and folder.is_dir() and marker.is_file() and not _is_link(marker)


def _require_owned(out_dir: Path) -> None:
    if not _marked(out_dir):
        raise OutputNotOwned("Output folder is not managed by MyLaTeX", {"path": str(out_dir)})


def _only_owned_folders(folder: Path) -> bool:
    """Whether everything in folder is an output folder of Studio's, or a folder holding only such ones:
    building `sub/main.tex` first leaves the project's folder holding just `sub`."""
    for child in folder.iterdir():
        if _is_link(child) or not child.is_dir() or not (_marked(child) or _only_owned_folders(child)):
            return False
    return True


def _holds_only_marked_folders(folder: Path) -> bool:
    """Like _only_owned_folders, but an empty folder doesn't count: something below must carry the marker.
    Removal uses this, so the user's own empty folders in a chosen Build folder are never deleted."""
    children = list(folder.iterdir())
    return bool(children) and all(
        not _is_link(c) and c.is_dir() and (_marked(c) or _holds_only_marked_folders(c)) for c in children)


def _owned_by_ancestor(out_dir: Path, owner_root: Path | None) -> bool:
    """Whether a folder above out_dir, up to owner_root, is marked: TeX itself creates `sub/` for
    `\\include{sub/x}` inside an output folder."""
    if owner_root is None:
        return False
    top = Path(os.path.normcase(str(Path(owner_root).resolve())))
    for parent in Path(out_dir).parents:
        if not Path(os.path.normcase(str(parent.resolve()))).is_relative_to(top):
            return False
        if _marked(parent):
            return True
    return False


# What a job leaves beside its PDF: <job>.<one of these>. The PDF stays on an engine change; the stored
# preview is a copy, and a reader may hold this one.
_JOB_AUX = frozenset({
    "aux", "fls", "fdb_latexmk", "log", "bbl", "bcf", "blg", "run.xml", "toc", "lof", "lot", "out", "xdv", "dvi",
    "idx", "ind", "ilg", "synctex", "synctex.gz", "synctex(busy)", "nav", "snm", "vrb", "loa", "glo", "gls", "glg",
    "ist", "brf", "thm",
})


def _engines(marker: Path) -> tuple[str | None, dict[str, str]]:
    """(engine of a marker written before engines were kept per job, {job: engine})."""
    default, jobs = None, {}
    for line in marker.read_text(encoding="utf-8").splitlines():
        if "\t" in line:
            job, engine = line.split("\t", 1)
            jobs[job] = engine.strip()
        elif line.strip():
            default = line.strip()
    return default, jobs


def _write_engines(marker: Path, default: str | None, jobs: dict[str, str]) -> None:
    lines = ([default] if default else []) + [f"{j}\t{e}" for j, e in sorted(jobs.items())]
    marker.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _job_files(out_dir: Path, job: str) -> list[Path]:
    """The job's own aux files: <job>.<aux extension> in out_dir, and the .aux files its .fls says it
    wrote below out_dir (for \\include). Links are returned to be unlinked, never followed."""
    prefix = job.lower() + "."
    found = [c for c in out_dir.iterdir()
             if c.name.lower().startswith(prefix) and c.name[len(prefix):].lower() in _JOB_AUX
             and (_is_link(c) or c.is_file())]
    try:
        fls = (out_dir / f"{job}.fls").read_text(encoding="utf-8", errors="replace")
    except OSError:
        fls = ""
    pwd = next((ln[4:].strip() for ln in fls.splitlines() if ln.startswith("PWD ")), str(out_dir))
    top = os.path.normcase(str(out_dir.resolve())) + os.sep
    for line in fls.splitlines():
        if line.startswith("OUTPUT ") and line.lower().endswith(".aux"):
            p = Path(os.path.join(pwd, line[7:].strip()))
            if (os.path.normcase(str(p.parent.resolve())) + os.sep).startswith(top) and p not in found \
                    and (_is_link(p) or p.is_file()) and not _is_link(p.parent):
                found.append(p)
    return found


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateFileW.restype = wintypes.HANDLE
_k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                             wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_DELETE, _SHARE_ALL, _OPEN_EXISTING = 0x00010000, 0x7, 3
_OPEN_REPARSE_POINT_AND_BACKUP = 0x00200000 | 0x02000000
_INVALID = wintypes.HANDLE(-1).value


def _held_open(p: Path) -> bool:
    """Whether another program holds p so that it cannot be deleted (a sharing or lock violation)."""
    h = _k32.CreateFileW(str(p), _DELETE, _SHARE_ALL, None, _OPEN_EXISTING, _OPEN_REPARSE_POINT_AND_BACKUP, None)
    if h == _INVALID:
        return ctypes.get_last_error() in (32, 33)
    _k32.CloseHandle(h)
    return False


def prepare_output(out_dir: Path, engine: str, job: str = "main", owner_root: Path | None = None) -> None:
    """Make out_dir Studio's output folder for this job. On an engine change, clear only the job's aux
    files, never its PDF; if one is held open, raise FileLocked and delete nothing. Ownership: the folder
    is marked, or a folder above it up to owner_root is, or it holds nothing but Studio's own folders."""
    out_dir = Path(out_dir)
    if _is_link(out_dir):
        raise OutputNotOwned("Output folder is a link", {"path": str(out_dir)})
    out_dir.mkdir(parents=True, exist_ok=True)
    marker = out_dir / MARKER
    default, jobs = None, {}
    if not marker.exists():
        if not (_owned_by_ancestor(out_dir, owner_root) or _only_owned_folders(out_dir)):
            raise OutputNotOwned("Output folder is not empty and not managed by MyLaTeX",
                                 {"path": str(out_dir)})
    else:
        _require_owned(out_dir)
        default, jobs = _engines(marker)
        previous = jobs.get(job, default)
        if previous is not None and previous != engine:
            stale = _job_files(out_dir, job)
            held = [p for p in stale if not _is_link(p) and _held_open(p)]
            if held:
                raise FileLocked("An output file is open in another program",
                                 {"locked": [p.name for p in held], "file": held[0].name})
            failed: list = []
            for p in stale:
                _remove(p, failed)
            _raise_failures(failed)
    jobs[job] = engine
    _write_engines(marker, default, jobs)


BIB_LEFTOVERS = (".bcf", ".bbl", ".blg", ".run.xml")


def remove_bibliography_leftovers(out_dir: Path, job: str) -> list[Path]:
    """Delete the job's .bcf, .bbl, .blg and .run.xml from Studio's own output folder, only there: a document that
    no longer uses a bibliography tool leaves them behind, and latexmk 4.90 runs Biber on a stale .bcf on every
    build [T: CI]. Returns the files it could not delete (held open or refused); never raises for those."""
    out_dir = Path(out_dir)
    if not _marked(out_dir):
        return []
    left: list[Path] = []
    for ext in BIB_LEFTOVERS:
        p = out_dir / f"{job}{ext}"
        if _is_link(p) or not p.is_file():
            continue
        if _held_open(p):
            left.append(p)
            continue
        failed: list = []
        _remove(p, failed)
        left.extend(path for path, _ in failed)
    return left


def clean_output(out_dir: Path) -> None:
    out_dir = Path(out_dir)
    _require_owned(out_dir)
    failed: list = []
    _clear(out_dir, failed)
    _raise_failures(failed)


def _owned_folders(folder: Path) -> list[Path]:
    """The outermost folders at or under `folder` that carry the marker. Links are never entered."""
    if _is_link(folder):
        return []
    marker = folder / MARKER
    if marker.is_file() and not _is_link(marker):
        return [folder]
    found: list[Path] = []
    for child in sorted(folder.iterdir()):
        if child.is_dir():
            found += _owned_folders(child)
    return found


def clean_project_output(slug_dir: Path) -> None:
    """Clear every owned output folder under a project's folder: each root has its own, so a root in
    a subfolder is cleaned too. Refuses if there is none, so a folder Studio does not own is untouched."""
    slug_dir = Path(slug_dir)
    owned = _owned_folders(slug_dir)
    if not owned:
        raise OutputNotOwned("Output folder is not managed by MyLaTeX", {"path": str(slug_dir)})
    failed: list = []
    for folder in owned:
        _clear(folder, failed)
    _raise_failures(failed)


def remove_project_output(output_root: Path, slug: str) -> None:
    """Delete a project's build folder for good (spec 5.2: removing or deleting a project clears it). Only a
    folder directly under the build root that Studio owns: marked, or holding nothing but its marked folders
    (at least one; an empty or unmarked tree of folders is not Studio's).
    Links inside are unlinked, never followed. Anything that can't be deleted stays and is reported."""
    slug_dir = Path(output_root) / slug
    if (_is_link(slug_dir) or not slug_dir.is_dir()
            or os.path.normcase(str(slug_dir.resolve().parent)) != os.path.normcase(str(Path(output_root).resolve()))
            or not (_marked(slug_dir) or _holds_only_marked_folders(slug_dir))):
        return
    failed: list = []
    _remove(slug_dir, failed)
    _raise_failures(failed)


def check_path_limits(cwd: Path, out_dir: Path) -> None:
    if len(str(cwd)) > _MAX_CWD:
        raise PathTooLong("Project path is too long to compile", {"path": str(cwd), "limit": _MAX_CWD})
    if len(str(out_dir)) > _MAX_OUT:
        raise PathTooLong("Output path is too long", {"path": str(out_dir), "limit": _MAX_OUT})
