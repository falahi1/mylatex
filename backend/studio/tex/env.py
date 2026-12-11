"""MiKTeX status, and the two operations allowed to turn the MiKTeX installer on."""
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from studio.errors import PackageFileNotAllowed, PackageInstallFailed, TexNotFound
from studio.tex.invoke import clean_env, kpsewhich_argv, run_tool

TOOLS = ("latexmk", "pdflatex", "xelatex", "lualatex", "bibtex", "biber", "synctex", "kpsewhich", "miktex", "perl")
_NO_VERSION_RUN = ("kpsewhich", "miktex")
_REQUIRED = ("latexmk", "pdflatex", "kpsewhich", "perl")
INSTALLABLE_EXTENSIONS = ("sty", "cls", "def", "bst", "bbx", "cbx", "dbx", "lbx", "fd", "ldf", "clo", "lua")
_INSTALLABLE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*\.(" + "|".join(INSTALLABLE_EXTENSIONS) + ")$")
_MAX_NAME = 255  # the longest file name Windows allows
_INSTALL_LOCK = threading.Lock()  # one install at a time: MiKTeX does not take two
_DB_MISSING = "package database files have not been installed"
AUTO_INSTALL_TIMEOUT_S = 5.0  # the read takes about 0.4 s [T]
AUTO_INSTALL_CACHE_S = 60.0
_AUTO_INSTALL_VALUES = {"0": "never", "1": "always", "2": "ask"}  # MiKTeX's [MPM]AutoInstall
_monotonic = time.monotonic
_auto_cache: dict[str | None, tuple[float, str]] = {}  # bin_dir -> (time read, value)
_auto_lock = threading.Lock()


@dataclass
class ToolInfo:
    path: str | None
    version: str | None


@dataclass
class TexStatus:
    tools: dict[str, ToolInfo]
    package_db_ok: bool | None
    ready: bool
    auto_install: str = "unknown"  # MiKTeX's on-the-fly package installation: never, ask, always or unknown


def find_tool(name: str, env: dict[str, str]) -> str | None:
    """The tool on env's PATH only. shutil.which tries the working folder first on Windows, as the
    system does for a program started by bare name; the app's working folder is not a TeX folder."""
    path = env.get("PATH")
    found = shutil.which(name, path=path)
    if found is None or os.path.normcase(os.path.abspath(os.path.dirname(found))) != os.path.normcase(os.getcwd()):
        return found
    dirs = [d for d in (path or "").split(os.pathsep) if d]
    if any(os.path.normcase(os.path.abspath(d)) == os.path.normcase(os.getcwd()) for d in dirs):
        return os.path.abspath(found)  # the working folder is on PATH: the user's choice
    for d in dirs:  # a name with a folder is not searched for on PATH, or in the working folder
        if (hit := shutil.which(os.path.join(d, name))) is not None:
            return hit
    return None


def clear_auto_install_cache() -> None:
    with _auto_lock:
        _auto_cache.clear()


def auto_install_setting(bin_dir: str | None = None) -> str:
    """MiKTeX's on-the-fly package installation, "never", "ask", "always" or "unknown", read only with
    `initexmf --show-config-value=[MPM]AutoInstall`. pdfLaTeX and XeLaTeX start miktex-maketfm for a missing
    font without an installer flag, so this global setting is all that stops an install there [T]. A failed
    or timed-out read is "unknown". Cached for AUTO_INSTALL_CACHE_S. Never writes the setting."""
    with _auto_lock:
        hit = _auto_cache.get(bin_dir)
        if hit and _monotonic() - hit[0] < AUTO_INSTALL_CACHE_S:
            return hit[1]
    value = "unknown"
    env = clean_env(bin_dir)
    initexmf = find_tool("initexmf", env)
    if initexmf:
        try:
            result = run_tool([initexmf, "--disable-installer", "--show-config-value=[MPM]AutoInstall"],
                              AUTO_INSTALL_TIMEOUT_S, env)
            if result.returncode == 0 and not result.timed_out:
                # initexmf says "security risk: running with elevated privileges" on stderr when it runs as an
                # administrator, and the merged output does not fix the order: the value is the last line that
                # is one of the known values.
                known = [ln.strip() for ln in result.output.splitlines() if ln.strip() in _AUTO_INSTALL_VALUES]
                value = _AUTO_INSTALL_VALUES[known[-1]] if known else "unknown"
        except OSError:
            pass
    with _auto_lock:
        _auto_cache[bin_dir] = (_monotonic(), value)
    return value


def tex_status(bin_dir: str | None = None) -> TexStatus:
    env = clean_env(bin_dir)
    tools = {}
    for name in TOOLS:
        path = find_tool(name, env)
        version = None
        if path and name not in _NO_VERSION_RUN:
            lines = [ln.strip() for ln in run_tool([path, "--version"], 30, env).output.splitlines() if ln.strip()]
            version = lines[0] if lines else None  # perl --version starts with a blank line
        tools[name] = ToolInfo(path, version)
    package_db_ok = None
    if tools["miktex"].path:
        out = run_tool([tools["miktex"].path, "--disable-installer", "packages", "list"], 120, env).output
        package_db_ok = _DB_MISSING not in out.lower()
    return TexStatus(tools, package_db_ok, all(tools[n].path for n in _REQUIRED), auto_install_setting(bin_dir))


def require_tex(bin_dir: str | None = None, engine: str | None = None) -> None:
    """Look the required tools, and the engine's if given, up on PATH. Starts no process: tex_status
    takes about 8 s [T]."""
    env = clean_env(bin_dir)
    needed = _REQUIRED if engine is None or engine in _REQUIRED else (*_REQUIRED, engine)
    missing = [n for n in needed if not find_tool(n, env)]
    if missing:
        raise TexNotFound("TeX tools not found: " + ", ".join(missing), {"missing": missing})


def refresh_package_database(bin_dir: str | None = None) -> None:
    env = clean_env(bin_dir)
    miktex = find_tool("miktex", env)
    if not miktex:
        raise TexNotFound("miktex not found", {"missing": ["miktex"]})
    try:
        result = run_tool([miktex, "packages", "update-package-database"], 300, env, allow_installer=True)
    except OSError as e:
        raise PackageInstallFailed("MiKTeX could not be started", {"error": e.strerror or str(e)}) from e
    if result.returncode != 0:
        raise PackageInstallFailed("Updating the package database failed",
                                   {"output": result.output[-2000:], "timed_out": result.timed_out})


def install_for_file(file: str, bin_dir: str | None = None) -> str:
    """Ask MiKTeX to install whatever owns `file`; returns the installed file's path.

    Only plain package file names are accepted: a generic name can make MiKTeX install a wrong file.
    """
    if len(file) > _MAX_NAME or not _INSTALLABLE.fullmatch(file):
        raise PackageFileNotAllowed("This file name cannot be installed automatically", {"file": file})
    env = clean_env(bin_dir)
    kpsewhich = find_tool("kpsewhich", env)
    if not kpsewhich:
        raise TexNotFound("kpsewhich not found", {"missing": ["kpsewhich"]})
    argv = kpsewhich_argv(file, enable_installer=True)
    argv[0] = kpsewhich
    with _INSTALL_LOCK:
        try:
            result = run_tool(argv, 300, env, allow_installer=True)
        except OSError as e:
            raise PackageInstallFailed("MiKTeX could not be started", {"file": file, "error": e.strerror or str(e)}) from e
    lines = result.output.strip().splitlines()
    last = lines[-1].strip() if lines else ""
    if not last or not Path(last).is_file():
        raise PackageInstallFailed("MiKTeX could not install this file",
                                   {"file": file, "timed_out": result.timed_out})
    return last
