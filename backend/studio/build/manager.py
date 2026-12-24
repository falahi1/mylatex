"""Queue, run and classify compiles. One worker thread runs one build at a time."""
import logging
import os
import posixpath
import re
import shutil
import sqlite3
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from studio.analysis.deps import read_fls_inputs
from studio.analysis.magic import read_magic
from studio.analysis.roots import read_prefix, scan_bib_resources, scan_bib_styles, scan_filecontents, scan_inputs
from studio.build.command import (
    ENGINES, CompileCommand, build_command, shadowing_program, unreachable_by_perl, unsupported_root_name,
)
from studio.build.links import make_link, remove_link
from studio.build.outputs import check_path_limits, output_dir_for, prepare_output, remove_bibliography_leftovers
from studio.build.profile import Snapshot, allowed_for, check_extra_args, resolve
from studio.build.runner import RunOutcome, parse_pass, run_build
from studio.build.store import (
    create_build, get_build, prune_builds, save_inputs, save_problems, set_status, snapshot_of,
    synctex_path_for,
)
from studio.config import AppPaths, links_in_app_data, usable_build_folder
from studio.db import connect
from studio.diagnostics.blg import parse_blg
from studio.diagnostics.logparser import parse_log
from studio.diagnostics.problems import Problem
from studio.diagnostics.result import classify, counts, merge_problems
from studio.errors import (
    Conflict, FileLocked, InvalidEngine, InvalidRequest, InvalidSetting, NoRootFile, NotFound, ProjectShadowsTool,
    RootNameUnsupported, StudioError,
)
from studio.files.cloud import unavailable_message, unfetched_inputs
from studio.files.pathguard import canonical_rel, resolve_in_project
from studio.projects.profiles import MainFile, Profile, add_main_file, create_profile, get_profile, list_main_files
from studio.projects.registry import Project, get_project
from studio.projects.settings import resolve_settings
from studio.tex.env import auto_install_setting, require_tex
from studio.tex.invoke import kpsewhich_argv, run_tool

log = logging.getLogger(__name__)

OUTPUT_FLUSH_S = 0.1
CONSOLE_TAIL_CHARS = 4096  # how much of latexmk's console output a problem without a log keeps
STOP_JOIN_S = 10.0
FORGET_WAIT_S = 15.0  # how long forgetting a project waits for its running build to end
MAX_LOOKUPS = 32  # bibliography names looked up in the TeX tree per build; any further ones are not checked
LOOKUP_TIMEOUT_S = 10.0
MAX_INPUT_DEPTH = 3  # \input and \include levels below the root file whose bibliography names are checked
MAX_INPUT_FILES = 50  # files read for that, the root not counted
_DOT_RELATIVE = re.compile(r"^\.{1,2}[\\/]")
_DRIVE_OR_ROOT = re.compile(r"^(?:[A-Za-z]:/|/)")


def project_relative_file(name: str | None, root_folder: str, project_root: Path,
                          cache: dict | None = None) -> str | None:
    """A file name as a log prints it, as a project-relative path with forward slashes.

    A relative name is relative to the root file's folder (`root_folder`, project-relative). An absolute
    name inside the project, which is how a file found through TEXINPUTS in the project root is
    printed [T], is made relative to the project. Anything outside the project is left as printed.
    With `cache`, each distinct name is resolved once.
    """
    if name is None:
        return None
    if cache is not None:
        if name not in cache:
            cache[name] = project_relative_file(name, root_folder, project_root)
        return cache[name]
    s = name.replace("\\", "/")
    if _DRIVE_OR_ROOT.match(s):
        # realpath also turns an 8.3 short name, which MiKTeX prints for a non-ANSI folder, into the long one.
        full = os.path.realpath(s).replace("\\", "/")
        for base in {str(project_root), str(Path(project_root).resolve())}:
            prefix = os.path.normpath(base).replace("\\", "/").rstrip("/") + "/"  # a drive root ends in /
            if full.lower().startswith(prefix.lower()):  # Windows paths ignore case
                return full[len(prefix):]
        return s
    joined = posixpath.normpath(posixpath.join(root_folder, s))
    return s if joined == ".." or joined.startswith("../") else joined


class _Output:
    """Buffers compile output and publishes it at most every OUTPUT_FLUSH_S."""

    def __init__(self, manager: "BuildManager", build_id: str):
        self._manager, self._build_id = manager, build_id
        self._buf: list[str] = []
        self._last = 0.0
        self._tail: deque[str] = deque()  # the last CONSOLE_TAIL_CHARS or so of the output, in whole lines
        self._tail_chars = 0

    def __call__(self, line: str) -> None:
        if (p := parse_pass(line)) is not None:
            self._manager._publish("build.pass", {"build_id": self._build_id, "tool": p[0], "pass": p[1]})
        self._tail.append(line[-CONSOLE_TAIL_CHARS:])
        self._tail_chars += len(self._tail[-1])
        while self._tail_chars > CONSOLE_TAIL_CHARS and len(self._tail) > 1:
            self._tail_chars -= len(self._tail.popleft())
        self._buf.append(line)
        if time.monotonic() - self._last >= OUTPUT_FLUSH_S:
            self.flush()

    def tail(self) -> str:
        return "".join(self._tail)

    def flush(self) -> None:
        if self._buf:
            chunk, self._buf = "".join(self._buf), []
            self._manager._publish("build.output", {"build_id": self._build_id, "chunk": chunk})
        self._last = time.monotonic()


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _unreachable_advice(folder: Path) -> str:
    """What to do about a folder Perl cannot reach: off drive C: moving there is an option (8.3 names are on
    there); on C: only a rename helps."""
    if os.path.splitdrive(os.path.abspath(folder))[0].upper() == "C:":
        return "Rename the folder using Latin letters."
    return "Rename the folder using Latin letters, or move the project to drive C:."


def _line_count(project_root: Path, rel: str) -> int | None:
    """The number of lines the editor shows for a project file (the last one may be empty), or None
    if it is not a readable file in the project."""
    try:
        return resolve_in_project(project_root, rel, must_exist=True).read_bytes().count(b"\n") + 1
    except (OSError, StudioError):
        return None


_AUX_INPUT = re.compile(r"\\@input\{([^}]*)\}")
_MAX_AUX_FILES = 200


def _aux_has_bibdata(out_dir: Path, job_name: str) -> bool | None:
    """Whether the job's .aux, or an .aux it pulls in (\\include writes its own), holds \\bibdata; None when
    the .aux cannot be read."""
    todo, seen = [f"{job_name}.aux"], set()
    while todo and len(seen) < _MAX_AUX_FILES:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        try:
            text = (out_dir / name).read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            if name == f"{job_name}.aux":
                return None
            continue
        if "\\bibdata{" in text:
            return True
        todo += [n for n in _AUX_INPUT.findall(text)
                 if n.lower().endswith(".aux") and not os.path.isabs(n) and ".." not in n.replace("\\", "/").split("/")]
    return False


def _bib_rule_active(out_dir: Path, job_name: str, bcf_before: tuple[int, int] | None = None) -> bool:
    """Whether this run's document still uses a bibliography tool, so that the .blg is its. latexmk runs the
    tool first on the old .aux, so after a bibliography is removed the .blg is new once more but is the old
    document's. Two signals, each used only when it can be read; without a readable record, assume it is.
    1. latexmk's record: older latexmk drops the BibTeX or Biber rule once the document has none; latexmk 4.90
       keeps it [T: CI], so the record alone is not enough.
    2. The run itself: a biblatex document rewrites its .bcf on every run (an absent .bcf counts as not used), and
       a BibTeX document's .aux holds \\bibdata. The old files stay on disk when the document stops using them.
    A run that a LaTeX error stopped before it wrote the .bcf (or \\bibdata) therefore hides that run's Biber or
    BibTeX problems until the LaTeX error is fixed; the LaTeX error itself is reported."""
    try:
        text = (out_dir / f"{job_name}.fdb_latexmk").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return True
    tools = set(re.findall(r'^\["(bibtex|biber) ', text, re.M))
    if not tools:
        return False
    if "biber" in tools:
        bcf = _stamp(out_dir / f"{job_name}.bcf")
        if bcf is None or bcf == bcf_before:
            tools.discard("biber")  # no .bcf, or not written by this run: this run's LaTeX pass did not use biblatex
    if "bibtex" in tools and _aux_has_bibdata(out_dir, job_name) is False:
        tools.discard("bibtex")
    return bool(tools)


_BIB_SUMMARY_LINE = re.compile(r"^\s+(?:biber|bibtex)\b", re.I)


def _summary_names_only_bibliography(console: str) -> bool:
    """Whether latexmk's "Collected error summary" lists only BibTeX or Biber rules. latexmk 4.90 keeps a
    bibliography rule, and its old error, after the document stops using one, and exits 12 on every build [T: CI]."""
    lines = console.splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.startswith("Collected error summary")), None)
    if start is None:
        return False
    entries = []
    for ln in lines[start + 1:]:
        if not ln.strip() or ln.startswith("Latexmk:"):
            break
        entries.append(ln)
    return bool(entries) and all(_BIB_SUMMARY_LINE.match(ln) for ln in entries)


def _pdf_is_locked(pdf: Path) -> bool:
    """Whether a program holds the PDF so that it cannot be written. Opens it without truncating."""
    try:
        os.close(os.open(pdf, os.O_WRONLY))
    except PermissionError:
        return True
    except OSError:
        return False
    return False


def _pdf_is_cut_off(pdf: Path) -> bool:
    """Whether the end marker is missing, which readers look for in the last 1024 bytes: a program that stopped in
    the middle, such as xdvipdfmx at an image it can't include, leaves the start of a PDF [T]."""
    try:
        with open(pdf, "rb") as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - 1024))
            return b"%%EOF" not in f.read()
    except OSError:
        return False  # not known; storing the preview then says what is wrong


def _stamp(path: Path) -> tuple[int, int] | None:
    """(mtime_ns, size) of a file, or None if it is absent. A file counts as written by a build only
    if its stamp changed during the run."""
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


_GENERATED = (".aux", ".toc", ".bbl", ".lof", ".lot", ".out", ".fls", ".fdb_latexmk")


def _is_generated(file: str, out_dir: Path) -> bool:
    """Whether a problem's file is one the build writes, not a source the user can open."""
    if file.lower().endswith(_GENERATED):
        return True
    if not _DRIVE_OR_ROOT.match(file):
        return False
    try:
        return Path(os.path.realpath(file)).is_relative_to(Path(os.path.realpath(out_dir)))
    except (OSError, ValueError):
        return False


def _log_locked_in(console: str, log_name: str) -> bool:
    """Whether the console says the log could not be written or read because another program holds it.
    The engine wraps the message across lines [T], so they are joined first."""
    joined = console.replace("\r", "").replace("\n", "")
    name = re.escape(log_name)
    return (re.search(r"I can't write on file `[^']*" + name + "'", joined) is not None
            or re.search(r"Couldn't read log file '[^']*" + name + r"':\s*Permission denied", joined) is not None)


def _latexmkrc_not_run(project_root: Path, root_rel: str, by_agent: bool = False) -> list[Problem]:
    """An info problem for each latexmk configuration file that Restricted mode (-norc) does not run.
    `by_agent`: the project is trusted but an AI agent started this build, which always runs Restricted."""
    why = ("This build ran as Restricted because an AI agent started it, so {rel} wasn't used." if by_agent
           else "{rel} was not run: the project is Restricted. Trust it to use it.")
    parent = PurePosixPath(root_rel).parent.as_posix()
    found = []
    for folder in dict.fromkeys(("", "" if parent == "." else parent)):
        for name in ("latexmkrc", ".latexmkrc"):
            rel = f"{folder}/{name}" if folder else name
            if (project_root / rel).is_file():
                found.append(Problem("info", "latexmkrc_not_run", rel, None,
                                     why.format(rel=rel),
                                     detail={"file": rel}))
    return found


def _auto_install_problem(setting: str) -> list[Problem]:
    """One warning unless MiKTeX is set to never install packages on the fly: pdfLaTeX and XeLaTeX start
    miktex-maketfm for a missing font without an installer flag, so only this setting stops an install [T]."""
    if setting == "never":
        return []
    state = ("could not be read" if setting == "unknown" else
             "is on" if setting == "always" else "is set to ask")
    return [Problem("warning", "miktex_auto_install_on", None, None,
                    f"MiKTeX's automatic package installation {state}, so a missing font can open MiKTeX's "
                    "install dialog or install a package. In MiKTeX Console, set Settings > General > "
                    "\"Never install missing packages on-the-fly\".",
                    detail={"auto_install": setting})]


def _refuse_shadowing(project_root: Path, root_rel: str) -> None:
    if (prog := shadowing_program(project_root, root_rel)) is not None:
        raise ProjectShadowsTool(f"The project holds {prog}, which Windows could run in place of a TeX tool; "
                                 "remove or rename it to build", {"file": prog})


def in_tex_tree(name: str, kpsewhich: str, env: dict[str, str]) -> bool:
    """Whether kpsewhich, with MiKTeX's installer off, finds `name` in the TeX tree: it printed the path
    of a file that exists. Exit code and timeout are not used: once [T] a lookup that printed the path
    and exited 0 still came back as not found. A lookup that cannot run counts as not found. A name relative
    to the current folder ("./x.bib") is not looked up: kpsewhich would judge it against the app's working
    folder, and the manager has already looked in the root's folder."""
    if _DOT_RELATIVE.match(name):
        return False
    argv = kpsewhich_argv(name)
    argv[0] = kpsewhich
    try:
        result = run_tool(argv, LOOKUP_TIMEOUT_S, env)
    except OSError:
        log.warning("kpsewhich could not be started for %s", name, exc_info=True)
        return False
    found = any(line.strip() and Path(line.strip()).is_file() for line in result.output.splitlines())
    if not found and (result.returncode != 1 or result.timed_out):
        log.warning("kpsewhich lookup of %s: exit %s, timed out %s, output %r", name, result.returncode,
                    result.timed_out, result.output[:300])
    return found


def _magic_root(project_root: Path, rel: str) -> str | None:
    """The project file a `% !TEX root` comment at the top of `rel` names, or None (no comment, or a target that
    is not a file in the project)."""
    named = read_magic(read_prefix(project_root / rel) or "").root
    if not named:
        return None
    target = posixpath.normpath(posixpath.join(posixpath.dirname(rel), named.replace("\\", "/")))
    if not target.lower().endswith(".tex"):
        target += ".tex"
    try:
        if not resolve_in_project(project_root, target, must_exist=True).is_file():
            return None
        return canonical_rel(project_root, target)
    except StudioError:
        return None


def _profile_for(main: MainFile | None) -> Profile | None:
    """The main file's last-used profile; if that is gone, its first one; None for a main file that is not stored
    yet or has none (the caller then creates a Default one, spec 5.2, ruling 2: never an error)."""
    if main is None:
        return None
    by_id = {p.id: p for p in main.profiles}
    if main.last_profile_id in by_id:
        return by_id[main.last_profile_id]
    return main.profiles[0] if main.profiles else None


def _check_root(project: Project, rel: str) -> tuple[str, Path]:
    """(canonical project-relative path, file) of a root to build, or the error that refuses it."""
    target = resolve_in_project(Path(project.path), rel, must_exist=True)
    if not target.is_file():
        raise NotFound("A root file must be a file", {"path": rel})
    rel = canonical_rel(Path(project.path), rel)
    if (why := unsupported_root_name(rel)) is not None:
        raise RootNameUnsupported(why, {"root": rel})
    _refuse_shadowing(Path(project.path), rel)
    return rel, target


def _main_and_profile(conn, project: Project, root: str | None,
                      profile_id: str | None) -> tuple[MainFile | None, Profile | None, str, Path]:
    """What a build request builds (spec 5.2), without writing anything: `profile_id` is that profile and its
    main file (a `root` that names another file is refused); else `root` is that main file with its last
    profile (a file that is not yet a main file becomes one; a file whose `% !TEX root` names another builds
    that one); else the selected main file with its last profile. A `profile_id` that no longer exists, with no
    `root`, falls back to that selected pair (ruling 15). Returns (main file or None when it is not stored yet,
    profile or None when it has none, its path, the file)."""
    mains = list_main_files(conn, project.id)
    if profile_id is not None:
        try:
            profile = get_profile(conn, profile_id)
        except NotFound:
            selected = next((m for m in mains if m.rel_path == project.default_root), None)
            if root is not None or selected is None:
                raise
            rel, target = _check_root(project, selected.rel_path)
            return selected, _profile_for(selected), rel, target
        main = next((m for m in mains if m.id == profile.root_id), None)
        if main is None:  # another project's profile
            raise NotFound("Profile not found", {"profile_id": profile_id})
        rel, target = _check_root(project, main.rel_path)
        if root is not None and canonical_rel(Path(project.path), root) != rel:
            raise InvalidRequest("The profile belongs to another main file", {"root": root, "profile_id": profile_id})
        return main, profile, rel, target
    if root is not None:
        rel, target = _check_root(project, root)
        if (named := _magic_root(Path(project.path), rel)) is not None and named != rel:
            rel, target = _check_root(project, named)
        main = next((m for m in mains if m.rel_path == rel), None)
        return main, _profile_for(main), rel, target
    main = next((m for m in mains if m.rel_path == project.default_root), None) if project.default_root else None
    if main is None:
        raise NoRootFile("This project has no root file", {"project_id": project.id})
    rel, target = _check_root(project, main.rel_path)
    return main, _profile_for(main), rel, target


@dataclass
class _Prepared:
    cmd: CompileCommand
    settings: dict
    engine: str
    root: str
    project_root: Path
    preflight: list[Problem]
    before: dict  # extension -> stamp of the output file before the run
    link: Path | None = None  # the junction this build goes through (build/links.py); removed when it ends
    snapshot: Snapshot | None = None  # the profile values the build runs with
    failure_code: str | None = None  # the build's failure code when the preflight stops it


class BuildManager:
    def __init__(self, paths: AppPaths, hub, runner=run_build):
        self.paths = paths
        self.hub = hub
        self.runner = runner
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._queue: deque[tuple[str, str]] = deque()  # (build_id, project_id)
        self._current: tuple[str, str] | None = None
        self._cancels: dict[str, threading.Event] = {}
        self._t0: dict[str, float] = {}
        self._trust_override: dict[str, str] = {}  # build_id -> trust level that replaces the project's
        self._thread: threading.Thread | None = None
        self._stopping = False
        self._forgotten: set[str] = set()  # projects whose builds must leave no result
        self.after_build: Callable[[str], None] | None = None  # (project_id) on its own thread after each build

    # ---- public API -------------------------------------------------------------------------

    def start(self) -> None:
        with self._lock:
            if self._thread is not None:
                return
            self._stopping = False
            self._thread = threading.Thread(target=self._work, name="build-worker", daemon=True)
            self._thread.start()

    def busy(self) -> bool:
        """A build is running or queued."""
        with self._lock:
            return self._current is not None or bool(self._queue)

    def busy_projects(self) -> set[str]:
        """The projects with a build running or queued."""
        with self._lock:
            ids = {project_id for _, project_id in self._queue}
            if self._current is not None:
                ids.add(self._current[1])
            return ids

    def stop(self) -> None:
        with self._lock:
            self._stopping = True
            try:
                conn = connect(self.paths.db_file)
                try:
                    for build_id, _ in list(self._queue):
                        self._cancel_locked(build_id, conn)
                finally:
                    conn.close()
            except Exception:
                log.exception("could not cancel the queued builds")
            for ev in self._cancels.values():
                ev.set()
            self._wake.notify_all()
            thread = self._thread
        if thread is not None:
            thread.join(STOP_JOIN_S)
        self._thread = None

    def request_build(self, project_id: str, root: str | None, engine: str | None, *,
                      profile_id: str | None = None, trust_override: str | None = None) -> str:
        """Queue a build of a main file with one of its profiles (precedence: _main_and_profile). The profile is
        resolved now and stored with the build as its snapshot, so editing the profile while the build waits
        changes nothing for it. `engine` overrides the profile's for this build only. `trust_override` runs
        this build at that trust level whatever the project's (an agent's compile is always "restricted");
        the project's own setting is untouched."""
        conn = connect(self.paths.db_file)
        try:
            self._refuse_if_forgotten(project_id)
            project = get_project(conn, project_id)
            settings = resolve_settings(conn, self.paths, project_id)
            if engine is not None and engine not in ENGINES:
                raise InvalidEngine("Unknown engine", {"engine": engine})
            main, profile, chosen, target = _main_and_profile(conn, project, root, profile_id)
            # A Default profile resolves like a new one, so the checks run before anything is written: a refused
            # request leaves no main file or profile behind.
            snapshot = resolve(profile, chosen, target, settings, engine)  # only a validated root is opened
            if snapshot.engine not in ENGINES:
                raise InvalidEngine("Unknown engine", {"engine": snapshot.engine})
            engine = snapshot.engine
            require_tex(settings["tex.bin_dir"].value, engine)
            if main is None or profile is None:
                if main is None:
                    main = add_main_file(conn, project_id, chosen)
                    profile = _profile_for(main)
                if profile is None:
                    profile = create_profile(conn, main.id, name="Default")
                    conn.execute("UPDATE root_files SET profile_id = ? WHERE id = ?", (profile.id, main.id))
                snapshot = resolve(profile, chosen, target, settings, engine)
                self._publish("projects.changed", {"project_id": project_id, "kind": "main_files"})
            build_id = uuid.uuid4().hex
            with self._lock:
                if project_id in self._forgotten:  # the flag is set under this lock
                    raise NotFound("Project not found", {"project_id": project_id})
                self._cancel_project_locked(project_id, conn)
                try:
                    create_build(conn, build_id, project_id, chosen, engine, root_id=main.id,
                                 profile_id=profile.id, snapshot=snapshot)
                except sqlite3.IntegrityError:  # the project row went between the lookup and the insert
                    raise NotFound("Project not found", {"project_id": project_id}) from None
                self._cancels[build_id] = threading.Event()
                if trust_override is not None:
                    self._trust_override[build_id] = trust_override
                self._queue.append((build_id, project_id))
                # Published before the worker can take the build, so build.queued is always first.
                self._publish("build.queued", {"build_id": build_id, "project_id": project_id})
                self._wake.notify_all()
        finally:
            conn.close()
        return build_id

    def cancel(self, build_id: str) -> None:
        with self._lock:
            conn = connect(self.paths.db_file)
            try:
                self._cancel_locked(build_id, conn)
            finally:
                conn.close()

    def cancel_project(self, project_id: str) -> None:
        with self._lock:
            conn = connect(self.paths.db_file)
            try:
                self._cancel_project_locked(project_id, conn)
            finally:
                conn.close()

    def forget_project(self, project_id: str, wait_s: float | None = None) -> None:
        """Cancel the project's builds and wait, up to wait_s, for its running build to end. From here
        on a build of this project records and publishes nothing and stores no preview, so one that
        outlasts the wait cannot bring back what forgetting removes. unforget_project undoes this."""
        wait_s = FORGET_WAIT_S if wait_s is None else wait_s
        with self._lock:
            self._forgotten.add(project_id)
            conn = connect(self.paths.db_file)
            try:
                self._cancel_project_locked(project_id, conn)
            finally:
                conn.close()
            self._wake.wait_for(lambda: not (self._current and self._current[1] == project_id), wait_s)

    def unforget_project(self, project_id: str) -> None:
        """The forget was refused: the project's builds record results again."""
        with self._lock:
            self._forgotten.discard(project_id)

    def _refuse_if_forgotten(self, project_id: str) -> None:
        if self._is_forgotten(project_id):
            raise NotFound("Project not found", {"project_id": project_id})

    def run_if_no_build(self, project_id: str, fn):
        """Run fn() while the project has no running or queued build, and hold the worker back until it
        returns. Raises Conflict naming the build otherwise."""
        with self._lock:
            busy = next((b for b, p in self._queue if p == project_id), None)
            if busy is None and self._current and self._current[1] == project_id:
                busy = self._current[0]
            if busy is not None:
                raise Conflict("A build of this project is running or queued", {"build_id": busy})
            return fn()

    def _is_forgotten(self, project_id: str) -> bool:
        with self._lock:
            return project_id in self._forgotten

    # ---- cancel (caller holds the lock) -----------------------------------------------------

    def _cancel_project_locked(self, project_id: str, conn) -> None:
        ids = [b for b, p in self._queue if p == project_id]
        if self._current and self._current[1] == project_id:
            ids.append(self._current[0])
        for b in ids:
            self._cancel_locked(b, conn)

    def _cancel_locked(self, build_id: str, conn) -> None:
        queued = next((e for e in self._queue if e[0] == build_id), None)
        if queued is not None:
            self._queue.remove(queued)
            self._cancels.pop(build_id, None)
            self._trust_override.pop(build_id, None)
            set_status(conn, build_id, "cancelled")
            self._publish("build.finished", self._finished(build_id, queued[1], "cancelled", None, 0, 0, None))
        elif self._current and self._current[0] == build_id:
            self._cancels[build_id].set()  # the worker records the outcome
        # anything else is finished or unknown: nothing to do

    # ---- events -----------------------------------------------------------------------------

    def _publish(self, type: str, payload: dict) -> None:
        try:
            self.hub.publish(type, payload)
        except Exception:
            log.exception("publishing %s failed", type)

    def _finished(self, build_id: str, project_id: str, status: str, failure_code: str | None,
                  errors: int, warnings: int, preview: str | None) -> dict:
        t0 = self._t0.get(build_id)
        return {"build_id": build_id, "project_id": project_id, "status": status,
                "failure_code": failure_code, "error_count": errors, "warning_count": warnings,
                "pdf_url": f"/api/v1/builds/{build_id}/pdf" if preview else None,
                "duration_ms": 0 if t0 is None else int((time.monotonic() - t0) * 1000)}

    # ---- worker -----------------------------------------------------------------------------

    def _work(self) -> None:
        while True:
            with self._lock:
                while not self._queue and not self._stopping:
                    self._wake.wait()
                if self._stopping:
                    return
                self._current = self._queue.popleft()
                build_id, project_id = self._current
                cancel = self._cancels[build_id]
            try:
                self._run_one(build_id, project_id, cancel)
            except BaseException as e:  # nothing may kill the worker
                log.exception("build %s failed", build_id)
                self._fail(build_id, project_id, e)
            finally:
                with self._lock:
                    self._current = None
                    self._cancels.pop(build_id, None)
                    self._t0.pop(build_id, None)
                    self._trust_override.pop(build_id, None)
                    self._wake.notify_all()  # forget_project waits for this
                self._after_build_in_thread(project_id)  # on every exit path: success, failure, cancel, crash

    def _after_build_in_thread(self, project_id: str) -> None:
        """Run `after_build(project_id)` (build-file cleanup) on a thread of its own: it never delays the next build."""
        hook = self.after_build
        if hook is None or self._stopping:
            return

        def run_hook() -> None:
            try:
                hook(project_id)
            except Exception:
                log.exception("the after-build hook failed")

        threading.Thread(target=run_hook, name="after-build", daemon=True).start()

    def _fail(self, build_id: str, project_id: str, exc: BaseException) -> None:
        if self._is_forgotten(project_id):
            return
        code = exc.code if isinstance(exc, StudioError) else "infrastructure_error"
        try:
            conn = connect(self.paths.db_file)
            try:
                set_status(conn, build_id, "failed", failure_code=code)
            finally:
                conn.close()
        except Exception:
            log.exception("could not record the failure of build %s", build_id)
        self._publish("build.finished", self._finished(build_id, project_id, "failed", code, 0, 0, None))

    def _db_step(self, fn):
        """Run fn(conn) on a connection of its own, opened and closed here in the worker."""
        conn = connect(self.paths.db_file)
        try:
            return fn(conn)
        finally:
            conn.close()

    def _prepare(self, build_id: str, project_id: str) -> _Prepared:
        def read(conn):
            project = get_project(conn, project_id)
            build = get_build(conn, build_id)
            settings = resolve_settings(conn, self.paths, project_id)
            set_status(conn, build_id, "preparing")
            return project, build, settings

        project, build, settings = self._db_step(read)
        project_root = Path(project.path)
        _refuse_shadowing(project_root, build.root)  # again: a program may have appeared since the request
        # Only the snapshot, never the live profile: a profile edited or deleted since the request changes nothing.
        snap = snapshot_of(build) or resolve(None, build.root, project_root / build.root, settings, build.engine)
        cwd = project_root.joinpath(*PurePosixPath(build.root).parent.parts)
        output_root = usable_build_folder(self.paths, settings["general.output_root"].value)
        out_dir = output_dir_for(output_root, project.output_slug, build.root, snap.profile_id)
        check_path_limits(cwd, out_dir)
        with self._lock:
            overridden = build_id in self._trust_override
            trust = self._trust_override.get(build_id, project.trust)
        # The stored arguments again, at this build's trust (a trust change may have made one invalid). An agent's
        # build leaves out what its trust does not allow (routes_agent says which); any other build stops.
        extra_args, refused = snap.extra_args, None
        if overridden:
            extra_args, _ = allowed_for(snap.extra_args, trust)
        else:
            try:
                check_extra_args(list(snap.extra_args), trust)
            except InvalidSetting as e:
                extra_args = ()  # the build stops here; the command is built only for the record
                arg = (e.detail or {}).get("arg")
                refused = Problem("error", "profile_args_refused", None, None,
                                  f"The {snap.profile_name} profile's extra argument {arg} can't be used: {e.message}"
                                  if arg else f"The {snap.profile_name} profile's extra arguments can't be used: "
                                  f"{e.message}", detail={"arg": arg} if arg else None)

        def command(root: Path) -> CompileCommand:
            return build_command(root, build.root, snap.engine, trust, out_dir, settings["tex.bin_dir"].value,
                                 job_name=snap.job_name, bib_mode=snap.bib_mode, extra_args=extra_args)

        cmd = command(project_root)
        if refused is not None:
            return _Prepared(cmd, settings, snap.engine, build.root, project_root, [refused], {},
                             snapshot=snap, failure_code="profile_args_refused")
        link = None
        try:
            if (part := unreachable_by_perl(cmd.cwd)) is not None:
                # Perl gets the project through a junction with an ASCII path, for this build only.
                if self.paths.links is not None:
                    try:
                        link = make_link(self.paths.links, project_id, project_root,
                                         in_app_data=links_in_app_data(self.paths))
                    except OSError:  # refused for a network share; a filesystem that refuses; links not ours
                        log.warning("no link could be made to %s", project_root, exc_info=True)
                linked = None if link is None else command(link)
                if linked is None or unreachable_by_perl(linked.cwd) is not None:  # a non-ANSI folder inside
                    if link is not None:
                        remove_link(link)
                        link = None
                    blocked = [Problem("error", "path_not_reachable", None, None,
                                       f'The folder "{part}" has characters Windows cannot pass to LaTeX on this '
                                       'drive. ' + _unreachable_advice(cmd.cwd),
                                       detail={"folder": part})]
                    return _Prepared(cmd, settings, snap.engine, build.root, project_root, blocked, {},
                                     snapshot=snap)
                cmd = linked
            try:
                prepare_output(out_dir, snap.engine, cmd.job_name, output_root / project.output_slug)
            except FileLocked as e:  # an aux file to clear for the engine change is held open: nothing deleted
                name = e.detail["file"]
                locked = [Problem("error", "locked_output", None, None,
                                  f"{name} is open in another program; close it and build again",
                                  detail={"file": name})]
                return _Prepared(cmd, settings, snap.engine, build.root, project_root, locked, {}, link, snap)
            # Nothing is deleted here. The engine owns main.pdf in the output folder and a failed or
            # cancelled build may overwrite it; the stored preview is what always survives. latexmk -g
            # rewrites the PDF and log on every real build, so a file whose stamp is unchanged after the
            # run is not this build's.
            before = {ext: _stamp(out_dir / f"{cmd.job_name}{ext}")
                      for ext in (".pdf", ".log", ".blg", ".bcf", ".synctex.gz")}
            # A profile that never runs a bibliography tool needs no check of the names it would read.
            preflight = [] if snap.bib_mode == "none" else self._bib_preflight(project_root, build.root, cmd,
                                                                               snap.bib_mode)
            if trust == "restricted":
                preflight += _latexmkrc_not_run(project_root, build.root, by_agent=project.trust != "restricted")
            return _Prepared(cmd, settings, snap.engine, build.root, project_root, preflight, before, link, snap)
        except BaseException:  # _run_one never gets the link to remove
            if link is not None:
                remove_link(link)
            raise

    @staticmethod
    def _tex_sources(project_root: Path, root_rel: str, cwd: Path) -> list[tuple[str, str]]:
        r"""(project-relative path, text) of the root file and the files it \input s or \include s, found
        relative to the root's folder as latexmk runs there, to MAX_INPUT_DEPTH levels and MAX_INPUT_FILES
        files. A path that leaves the project (.., an absolute path, a link) is not followed."""
        try:
            base = project_root.resolve()
            root_path = (project_root / root_rel).resolve()
            texts = [(root_rel, _read(root_path))]
        except OSError:
            return []
        seen = {os.path.normcase(str(root_path))}
        frontier = texts[:]
        for _ in range(MAX_INPUT_DEPTH):
            following = []
            for _, text in frontier:
                for arg in scan_inputs(text):
                    if not arg or "\\" in arg or "#" in arg or "://" in arg or _DRIVE_OR_ROOT.match(arg):
                        continue  # a macro such as \jobname or #1, a URL, or an absolute path
                    for cand in ((arg,) if arg.lower().endswith(".tex") else (arg + ".tex", arg)):
                        try:
                            path = (cwd / cand).resolve()
                            if not path.is_relative_to(base) or not path.is_file():
                                continue
                            key = os.path.normcase(str(path))
                            if key in seen:
                                break
                            if len(texts) > MAX_INPUT_FILES:
                                return texts
                            seen.add(key)
                            rel, content = path.relative_to(base).as_posix(), _read(path)
                        except (OSError, ValueError):
                            continue
                        texts.append((rel, content))
                        following.append((rel, content))
                        break
            frontier = following
        return texts

    @staticmethod
    def _bib_preflight(project_root: Path, root_rel: str, cmd: CompileCommand, bib_mode: str = "auto") -> list[Problem]:
        """An error for each bibliography (.bib) or style (.bst) the root file, or a file it inputs or
        includes, names that is in neither the project nor the TeX tree. Biber starts kpsewhich without an
        installer-off flag [T], so such a name must not reach a compile. Found in the project means next to
        the root, in the output folder (BibTeX runs there), or written by a filecontents environment."""
        wanted = []  # (kind, name as written, file names it may stand for, the file that names it)
        generated: set[str] = set()
        for source, text in BuildManager._tex_sources(project_root, root_rel, cmd.cwd):
            for name in scan_bib_resources(text):
                wanted.append(("bib", name, [name] if name.lower().endswith(".bib") else [name + ".bib", name], source))
            for name in scan_bib_styles(text):
                wanted.append(("bst", name, [name if name.lower().endswith(".bst") else name + ".bst"], source))
            generated.update(scan_filecontents(text))
        problems, looked_up, reported = [], {}, set()
        for kind, name, files, source in wanted:
            if "://" in name or "\\" in name or "#" in name:  # a URL, or a macro such as \jobname or #1
                continue
            if any(f in generated or (cmd.cwd / f).is_file() or (cmd.out_dir / f).is_file() for f in files):
                continue
            file = files[0]
            if file not in looked_up:
                if len(looked_up) >= MAX_LOOKUPS:
                    continue
                looked_up[file] = in_tex_tree(file, cmd.tools["kpsewhich"], cmd.env)
            if looked_up[file] or file in reported:
                continue
            reported.add(file)
            if kind == "bib":
                # Sources shipped with their .bbl build from it: latexmk starts neither BibTeX nor Biber
                # while a .bib is missing [T], so this one stays a warning. Not with a profile that makes
                # latexmk run the tool whatever is missing (-bibtex): Biber would then look the name up.
                shipped = bib_mode == "auto" and (cmd.cwd / f"{cmd.job_name}.bbl").is_file()
                severity = "warning" if shipped else "error"
                problems.append(Problem(severity, "missing_bib", source, None,
                                        f"Bibliography file not found: {name}", detail={"file": file}))
            else:  # a style MiKTeX may be able to install
                problems.append(Problem("error", "missing_package", source, None,
                                        f"Bibliography style not found: {file}", detail={"file": file}))
        return problems

    def _run_one(self, build_id: str, project_id: str, cancel: threading.Event) -> None:
        self._t0[build_id] = time.monotonic()
        prep = self._prepare(build_id, project_id)
        try:
            self._run_prepared(build_id, project_id, cancel, prep)
        finally:
            if prep.link is not None:
                remove_link(prep.link)  # on every exit path: success, failure, cancel, crash

    def _run_prepared(self, build_id: str, project_id: str, cancel: threading.Event, prep: _Prepared) -> None:
        cmd, settings = prep.cmd, prep.settings
        prep.preflight[:0] = _auto_install_problem(auto_install_setting(settings["tex.bin_dir"].value))
        if any(p.severity == "error" for p in prep.preflight):  # stopped before the compile
            self._record(build_id, project_id, prep.preflight, "failed", prep.failure_code, None, None)
            return
        self._db_step(lambda c: set_status(c, build_id, "running"))
        self._publish("build.started", {"build_id": build_id, "project_id": project_id,
                                        "engine": prep.engine, "root": prep.root})

        out = _Output(self, build_id)
        try:
            snap = prep.snapshot
            outcome = self.runner(cmd, snap.timeout_s if snap else settings["compile.timeout_s"].value,
                                  snap.memory_mb if snap else settings["compile.memory_mb"].value, out, cancel)
        finally:
            out.flush()
        if self._is_forgotten(project_id):
            # The row may already be gone, and then this updates nothing; if forgetting is still
            # under way or was refused, the build must not be left looking active.
            self._db_step(lambda c: set_status(c, build_id, "cancelled"))
            return

        self._db_step(lambda c: set_status(c, build_id, "parsing"))
        console = out.tail()  # the reason for a failure without a usable log is often only here (FR-D5)
        problems, log_text = self._parse(prep, outcome, console)
        pdf = cmd.out_dir / f"{cmd.job_name}.pdf"
        pdf_exists = pdf.is_file() and _stamp(pdf) != prep.before[".pdf"]
        if pdf_exists and outcome.exit_code and _pdf_is_cut_off(pdf):
            pdf_exists = False
        if outcome.reason == "exited":
            # XeLaTeX's xdvipdfmx cannot write a locked PDF and says so only on the console, not in the log.
            if (pdf.is_file() and not pdf_exists and outcome.exit_code
                    and not any(p.category == "locked_output" for p in problems) and _pdf_is_locked(pdf)):
                problems.append(Problem("error", "locked_output", None, None,
                                        f"{pdf.name} is open in another program and cannot be replaced",
                                        detail={"file": pdf.name}))
            has_error = any(p.severity == "error" for p in problems)
            if not pdf_exists and not has_error:
                problems.append(Problem("error", "no_pdf", None, None,
                                        "The build finished without producing a PDF", console))
                has_error = True
            # latexmk 4.90 keeps exiting non-zero for the old bibliography's error after the document stops
            # using one; that is not this build's.
            bib_inactive = not _bib_rule_active(cmd.out_dir, cmd.job_name, prep.before[".bcf"])
            old_bib_exit = _summary_names_only_bibliography(console) and bib_inactive
            if outcome.exit_code and not has_error and not old_bib_exit:  # BibTeX warnings can exit non-zero
                problems.append(Problem("warning", "tool_exit", None, None,
                                        f"latexmk exited with code {outcome.exit_code} but reported no error",
                                        console))
            # The document no longer uses a bibliography tool and this build was clean: its old .bcf, .bbl and
            # .blg in the build folder would be run or read again by latexmk 4.90. An unreadable record counts
            # as active (bib_inactive is False), so nothing is deleted then.
            if bib_inactive and pdf_exists and not has_error:
                for left in remove_bibliography_leftovers(cmd.out_dir, cmd.job_name):
                    log.warning("could not remove %s from the build folder", left)
        if outcome.reason != "cancelled" and (not pdf_exists or any(p.severity == "error" for p in problems)):
            # A file OneDrive could not fetch reads as a missing input or an empty file in the log;
            # one the log never names was not reached and is not to blame.
            problems.extend(
                Problem("error", "cloud_file_unavailable", f, None, unavailable_message(PurePosixPath(f).name))
                for f in unfetched_inputs(prep.project_root, prep.root, log_text))

        failure_code = None
        if outcome.reason == "timeout":
            status = "timed_out"
        elif outcome.reason == "cancelled":
            status = "cancelled"
        elif outcome.reason == "memory":
            status, failure_code = "failed", "memory_limit"
        else:
            status = classify(problems, pdf_exists)

        preview, inputs = None, None
        if status in ("succeeded", "succeeded_with_warnings"):
            dest = self.paths.previews / project_id / f"{build_id}.pdf"
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(pdf, dest)
            except BaseException:
                try:  # the user still gets the diagnostics of a build whose preview could not be stored
                    self._db_step(lambda c: save_problems(c, build_id, problems))
                except Exception:
                    log.exception("could not save the problems of build %s", build_id)
                raise
            synctex = cmd.out_dir / f"{cmd.job_name}.synctex.gz"
            # The jump between source and PDF needs it; the build does not. An unchanged one is an older run's.
            if synctex.is_file() and _stamp(synctex) != prep.before[".synctex.gz"]:
                try:
                    shutil.copyfile(synctex, synctex_path_for(dest))
                except OSError:
                    log.warning("could not store the SyncTeX data of build %s", build_id, exc_info=True)
            if self._is_forgotten(project_id):  # forgotten while the PDF was being copied
                dest.unlink(missing_ok=True)
                synctex_path_for(dest).unlink(missing_ok=True)
                try:
                    dest.parent.rmdir()
                except OSError:
                    pass
                return
            preview = str(dest)
            inputs = read_fls_inputs(cmd.out_dir / f"{cmd.job_name}.fls", project_root=prep.project_root,
                                     link=prep.link, cwd=cmd.cwd)
        self._record(build_id, project_id, problems, status, failure_code, outcome.exit_code, preview, inputs)

    def _record(self, build_id: str, project_id: str, problems: list[Problem], status: str,
                failure_code: str | None, exit_code: int | None, preview: str | None,
                inputs: set[str] | None = None) -> None:
        """Store the result (and, for a successful build, the project files it used), publish build.finished
        and prune old builds."""
        if self._is_forgotten(project_id):
            self._db_step(lambda c: set_status(c, build_id, "cancelled"))
            return
        errors, warnings = counts(problems)

        def finish(conn):
            save_problems(conn, build_id, problems)
            conn.execute("BEGIN IMMEDIATE")  # the inputs and the final status together
            try:
                if inputs is not None:
                    save_inputs(conn, build_id, inputs)
                set_status(conn, build_id, status, failure_code=failure_code, exit_code=exit_code,
                           pdf_preview_path=preview, error_count=errors, warning_count=warnings)
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise

        self._db_step(finish)
        self._publish("build.finished",
                      self._finished(build_id, project_id, status, failure_code, errors, warnings, preview))
        try:
            self._db_step(lambda c: prune_builds(c, self.paths, project_id))
        except Exception:
            log.exception("pruning builds of %s failed", project_id)

    @staticmethod
    def _parse(prep: _Prepared, outcome: RunOutcome, console: str = "") -> tuple[list[Problem], str]:
        """The build's problems, and the text of this run's .log and .blg ("" for one it did not write)."""
        cmd = prep.cmd
        root_folder = PurePosixPath(prep.root).parent.as_posix()
        root_folder = "" if root_folder == "." else root_folder
        log_path = cmd.out_dir / f"{cmd.job_name}.log"
        log_problems: list[Problem] = []
        log_text = blg_text = ""
        stamp = _stamp(log_path)
        if stamp is not None and stamp != prep.before[".log"]:
            try:
                log_text = _read(log_path)
                log_problems = parse_log(log_text, prep.engine, cmd.cwd.name)
            except OSError as e:
                log_problems = [Problem("error", "log_unreadable", None, None,
                                        f"The build log ({log_path.name}) could not be read: {e.strerror or e}",
                                        console)]
        elif outcome.reason == "exited":
            # A finished run that left no new log must never read as a clean build. A cancelled or
            # timed-out one may not have got that far, and an old log is not its result.
            if _log_locked_in(console, log_path.name):
                log_problems = [Problem("error", "locked_output", None, None,
                                        f"{log_path.name} is open in another program and cannot be written",
                                        console, {"file": log_path.name})]
            else:
                log_problems = [Problem("error", "log_unreadable", None, None,
                                        f"The build wrote no log ({log_path.name})", console)]
        blg_problems: list[Problem] = []
        blg_path = cmd.out_dir / f"{cmd.job_name}.blg"
        stamp = _stamp(blg_path)
        if (stamp is not None and stamp != prep.before[".blg"]  # an unchanged .blg is an old build's
                and _bib_rule_active(cmd.out_dir, cmd.job_name, prep.before[".bcf"])):
            try:
                blg_text = _read(blg_path)
                blg_problems = parse_blg(blg_text)
            except OSError as e:
                blg_problems = [Problem("warning", "blg_unreadable", None, None,
                                        f"The bibliography log could not be read: {e.strerror or e}")]
        resolved: dict = {}  # a log names one file in many problems: realpath once per name
        for p in (*log_problems, *blg_problems):
            p.file = project_relative_file(p.file, root_folder, prep.project_root, resolved)
            if p.file is not None and _is_generated(p.file, cmd.out_dir):
                # A jump to main.aux would 404: the location is kept as text only.
                where = f"{p.file}:{p.line}" if p.line is not None else p.file
                if where not in p.raw_excerpt and p.file not in p.raw_excerpt:
                    p.raw_excerpt = f"{where}\n{p.raw_excerpt}" if p.raw_excerpt else where
                p.file, p.line = None, None
        for p in log_problems:
            if p.category == "missing_end_document":
                # The log names the root file (or cuts its name short); the place to fix is its last line.
                p.file = p.file or prep.root
                p.line = _line_count(prep.project_root, p.file)
        return [*prep.preflight, *merge_problems(log_problems, blg_problems)], f"{log_text}\n{blg_text}"
