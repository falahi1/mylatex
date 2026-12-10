"""The one place that starts TeX tools. Other modules must not import subprocess for TeX."""
import ntpath
import os
import subprocess
import threading
from dataclasses import dataclass

DRAIN_S = 2.0  # how long to wait for output and exit after the tool is killed

_STRIPPED_VARS = ("MSYSTEM", "MSYS", "MSYS2_PATH_TYPE", "MINGW_PREFIX", "CHERE_INVOKING",
                  "TEXINPUTS", "BIBINPUTS", "BSTINPUTS")
_POSIX_RUNTIMES = ("msys-2.0.dll", "cygwin1.dll")


class InstallerNotDisabled(RuntimeError):
    """A TeX tool was about to start with MiKTeX's installer possibly on: a bug in the caller."""


@dataclass
class ToolResult:
    returncode: int | None
    output: str
    timed_out: bool


def _posix_perl_dir(folder: str) -> bool:
    """Whether folder holds a Perl built on the MSYS or Cygwin runtime, as Git Bash's usr\\bin does. The
    runtime alone is not enough: an installer had left cygwin1.dll in System32 [T]."""
    return os.path.isfile(os.path.join(folder, "perl.exe")) and any(
        os.path.isfile(os.path.join(folder, dll)) for dll in _POSIX_RUNTIMES)


def clean_env(bin_dir: str | None = None, extra: dict[str, str] | None = None) -> dict[str, str]:
    """os.environ without MSYS and TeX search-path variables or MSYS and Cygwin Perl folders on PATH,
    bin_dir first on PATH, then extra. latexmk.exe starts the first perl on PATH, and an MSYS Perl runs
    latexmk's commands through /bin/sh, which drops the backslashes of the engine's path: no build writes a
    log [T: pytest started from Git Bash]."""
    env = {k: v for k, v in os.environ.items() if k.upper() not in _STRIPPED_VARS}
    if "PATH" in env:
        env["PATH"] = os.pathsep.join(d for d in env["PATH"].split(os.pathsep)
                                      if not (d and _posix_perl_dir(d)))
    if bin_dir:
        env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    if extra:
        env.update(extra)
    return env


def kpsewhich_argv(file: str, enable_installer: bool = False) -> list[str]:
    flag = "--miktex-enable-installer" if enable_installer else "--miktex-disable-installer"
    return ["kpsewhich", flag, file]


# Each TeX tool and the argument that turns MiKTeX's installer off for it. None: never through run_tool,
# since only latexmk starts it (Biber has no such flag; latexmk runs under the build runner).
_INSTALLER_OFF = {
    "pdflatex": "--disable-installer", "xelatex": "--disable-installer", "lualatex": "--disable-installer",
    "bibtex": "--disable-installer", "miktex": "--disable-installer", "initexmf": "--disable-installer",
    "kpsewhich": "--miktex-disable-installer", "makeindex": "--miktex-disable-installer",
    "xdvipdfmx": "--miktex-disable-installer", "synctex": "--miktex-disable-installer",
    "biber": None, "latexmk": None,
}


_ENABLE_FLAGS = ("--enable-installer", "--miktex-enable-installer")
_DISABLE_FLAGS = ("--disable-installer", "--miktex-disable-installer")


def _program(argv0: str) -> str:
    """The lower-case program name of argv[0], without folder or extension. Windows ignores trailing dots
    and spaces in a file name, so "pdflatex." and "pdflatex.exe." start pdflatex.exe."""
    name = ntpath.basename(str(argv0)).rstrip(" .")
    return ntpath.splitext(name)[0].lower().rstrip(" .")


def check_installer_off(argv: list[str]) -> None:
    """Raise InstallerNotDisabled unless argv starts no TeX tool, or one with its installer-off flag and no
    installer-on flag. A lone --version looks nothing up. Every other MiKTeX program (miktex-maketfm,
    miktex-makepk and the like) needs one of the two spellings of the flag."""
    tool = _program(argv[0]) if argv else ""
    miktex_helper = tool.startswith("miktex-")
    if (tool not in _INSTALLER_OFF and not miktex_helper) or list(argv[1:]) == ["--version"]:
        return
    args = list(argv[1:])
    if any(a in args for a in _ENABLE_FLAGS):
        raise InstallerNotDisabled(f"{tool} was given a flag that turns MiKTeX's package installer on")
    flag = None if miktex_helper else _INSTALLER_OFF[tool]
    ok = any(a in args for a in _DISABLE_FLAGS) if miktex_helper else flag is not None and flag in args
    if not ok:
        raise InstallerNotDisabled(f"{tool} would start with MiKTeX's package installer possibly on")

def run_tool(argv: list[str], timeout_s: float, env: dict[str, str], allow_installer: bool = False) -> ToolResult:
    """Run argv with stdin closed and stderr merged; on timeout kill the whole process tree.

    A TeX tool must carry its installer-off flag (check_installer_off), unless allow_installer: only
    install_for_file and refresh_package_database pass that.

    Output is read on a daemon thread so that no wait here depends on the pipe closing: a grandchild
    outside the tree that holds the pipe cannot keep this call past its timeout (plus DRAIN_S). Such a
    reader is abandoned, and the pipe is closed on yet another daemon thread because closing under a
    blocked reader can block too.
    """
    if not allow_installer:
        check_installer_off(argv)
    proc = subprocess.Popen(
        argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
    )
    chunks: list[str] = []

    def read() -> None:
        try:
            for line in proc.stdout:
                chunks.append(line)
        except (OSError, ValueError):
            pass

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(timeout_s)
    timed_out = reader.is_alive()
    if not timed_out:
        try:
            proc.wait(DRAIN_S)  # the pipe is closed, so the tool is ending
        except subprocess.TimeoutExpired:
            timed_out = True
    if timed_out:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        reader.join(DRAIN_S)
        try:
            proc.wait(DRAIN_S)
        except subprocess.TimeoutExpired:
            pass
        if reader.is_alive():
            threading.Thread(target=proc.stdout.close, daemon=True).start()
    return ToolResult(proc.returncode, "".join(chunks), timed_out)
