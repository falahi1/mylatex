"""The latexmk command line for one compile, per engine and trust level."""
import ctypes
import os
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from studio.errors import InvalidEngine, RootNameUnsupported, TexNotFound
from studio.files.pathguard import canonical_rel
from studio.tex.env import find_tool
from studio.tex.invoke import clean_env

ENGINES = ("pdflatex", "xelatex", "lualatex")
_ENGINE_FLAG = {"pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}
# The other programs latexmk 4.86a can start for these engines: latexmk.pl's $kpsewhich, $bibtex, $biber,
# $makeindex and $xdvipdfmx, each set to an absolute path with MiKTeX's installer off. MiKTeX programs take
# --miktex-disable-installer [T: makeindex and xdvipdfmx accept it]; bibtex has its own flag. Biber has
# none, and starts kpsewhich itself [T], so the manager looks up its .bib names before the compile.
_LATEXMK_VARS = {  # the arguments after each program's path
    "kpsewhich": "--miktex-disable-installer %S",
    "bibtex": "--disable-installer %O %S",
    "biber": "%O %S",
    "makeindex": "--miktex-disable-installer %O -o %D %S",
    "xdvipdfmx": "--miktex-disable-installer -E -o %D %O %S",
}
TOOLS = ("latexmk", *ENGINES, *_LATEXMK_VARS)
# Programs a build starts by bare name somewhere, so that Windows would run one from the working folder in
# their place: Perl (latexmk's interpreter), "kpsewhich" from Biber [T], and MiKTeX's own programs that the
# engines start [T: MiKTeX's logs show "miktex fontmaps configure" and "miktex-makepk" started by pdflatex].
SHADOWABLE = frozenset({*TOOLS, "perl", "miktex", "miktex-makepk"})
_SHELL_FLAG = {"restricted": "--disable-write18", "trusted": "--restrict-write18",
               "trusted_shell": "--enable-write18"}


def ansi_safe(s: str) -> bool:
    """Whether s survives the ANSI code page, which is how Perl (latexmk) reads and passes on the environment."""
    try:
        s.encode("mbcs")
    except UnicodeEncodeError:
        return False
    return True


def short_path(path: str) -> str:
    """path with every part that has an 8.3 short name shortened (GetShortPathNameW); path itself when Windows
    has none, as on a volume with 8.3 name creation off, and on any failure."""
    try:
        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetShortPathNameW(os.path.abspath(path), buf, len(buf))
    except (AttributeError, OSError):
        return path
    return buf.value if 0 < n < len(buf) else path


def unreachable_by_perl(folder: Path) -> str | None:
    """The name of the first part of folder that Perl (latexmk) cannot reach, or None. Perl reads the working
    folder through the ANSI code page, so a part outside it works only through its 8.3 short name [T: CI, a
    folder named 日本 on a volume with 8.3 names off gave "Cannot chdir back" and no log]."""
    full = os.path.abspath(folder)
    if ansi_safe(full) or ansi_safe(short_path(full)):
        return None
    return next((part for part in Path(full).parts if not ansi_safe(part)), Path(full).name)


# latexmk.pl's $illegal_in_texname: TeX or kpsewhich would expand these in a file name, so latexmk stops.
_LATEXMK_ILLEGAL = frozenset("\x00\t\f\n\r$%\\~\x7f")


def unsupported_root_name(rel_path: str) -> str | None:
    """Why latexmk cannot be given this project-relative root, or None if it can."""
    parts = rel_path.replace("\\", "/").split("/")
    if any(p.startswith("-") for p in parts):
        # latexmk reads such a name as an option [T: "-pdflatex=payload.bat & x.tex" ran payload.bat].
        return 'A root file or folder name starting with "-" would be read by latexmk as an option; rename it'
    if any(c in _LATEXMK_ILLEGAL for c in parts[-1]):
        return "The root file name contains a character latexmk refuses ($ % ~); rename it"
    if not ansi_safe(parts[-1]):
        # latexmk (Perl) turns such a name in its command line into "?", and no log is written [T].
        return ("The root file name has characters latexmk cannot pass on; "
                "rename it to use only characters of the Windows ANSI code page")
    return None


def shadowing_program(project_root: Path, root_rel: str) -> str | None:
    """The first program (.exe or .com) in the project root or the root's folder that is named like one a
    build starts, as a project-relative path, or None."""
    parent = PurePosixPath(root_rel.replace("\\", "/")).parent.as_posix()
    for folder in dict.fromkeys(("", "" if parent == "." else parent)):
        try:
            with os.scandir(Path(project_root) / folder) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            continue
        for e in entries:
            stem, ext = os.path.splitext(e.name)
            if ext.lower() in (".exe", ".com") and stem.lower() in SHADOWABLE and e.is_file():
                return f"{folder}/{e.name}" if folder else e.name
    return None


def _texinputs(project_root: Path, cwd: Path) -> str:
    """The root file's folder, then the project root, as a TeX search path, from a subfolder cwd. The folder
    comes first as in TeX's own default path: with the project root first, building sub/main.tex beside a
    main.tex at the root compiled the root's [T]. Perl turns characters outside the ANSI code page into "?" in
    the environment it hands to the engine [T: a folder named with CJK characters gave "File shared.tex not
    found" on every engine], so such a path is given relative to cwd, in ASCII."""
    root = str(project_root)
    # ";" would end the entry and kpathsea expands "{a,b}" [T: a project named "a;b" did not find its class].
    if ansi_safe(root) and not any(c in root for c in ";{}"):
        return f".;{root};"
    return f".;{os.path.relpath(project_root, cwd)};"


@dataclass
class CompileCommand:
    argv: list[str]
    cwd: Path
    env: dict[str, str]
    out_dir: Path
    job_name: str
    tools: dict[str, str] = field(default_factory=dict)  # tool name -> absolute path


def _tool_paths(names, env: dict[str, str]) -> dict[str, str]:
    """Absolute paths of the tools, looked up on env's PATH as require_tex does. Windows searches a
    program's working folder (the project) before PATH, so a bare name could run a file from the project."""
    found = {n: find_tool(n, env) for n in names}
    missing = [n for n, p in found.items() if not p]
    if missing:
        raise TexNotFound("TeX tools not found: " + ", ".join(missing), {"missing": missing})
    return {n: os.path.abspath(p) for n, p in found.items()}


_CMD_SPECIAL = frozenset(" \t&^%!()")  # cmd.exe would act on these in a command line


def _perl_quote(s: str) -> str:
    """s as a single-quoted Perl string, for latexmk's -e."""
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _perl_command(path: str, args: str) -> str:
    """Perl code for the command line "path args", for latexmk's -e. MiKTeX's latexmk.exe launcher wraps an
    argument holding a space in quotes without escaping the quotes inside it, so Perl got the code cut off
    at the first one [T: a MiKTeX reached through a junction named "Mi KTeX"]. A path that cmd.exe must
    see quoted therefore gets its quotes from chr(34), and no argument holds a literal '"'."""
    if _CMD_SPECIAL & set(path):
        return f"chr(34).{_perl_quote(path)}.chr(34).{_perl_quote(' ' + args)}"
    return _perl_quote(f"{path} {args}")


# latexmk 4.86a has no switch that picks BibTeX or Biber: it runs the one the document asks for (a .bcf from
# biblatex means Biber, \bibdata in the .aux BibTeX). Its $bibtex_use decides whether it runs either:
# -bibtex (2) always, -bibtex- (0) never, and by default (1) only while every .bib file exists [T: latexmk.pl].
# So a profile offers Automatic, Always and None (0005 merged the old BibTeX and Biber modes into Always).
_BIB_SWITCH = {"auto": (), "always": ("-bibtex",), "none": ("-bibtex-",)}
# What profile.check_extra_args lets through, checked again here: an argument goes into Perl and cmd.exe.
_ENGINE_ARG = re.compile(r"--?[A-Za-z0-9][A-Za-z0-9-]*(=[A-Za-z0-9._,:+-]*)?")
# Ruling 14: a job name names the output files and goes into latexmk's command line, so only a conservative set.
_JOB_NAME = re.compile(r"[A-Za-z0-9._+-]{1,64}")
_DEVICE_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def valid_job_name(name: str) -> bool:
    """Letters, digits and . _ + - (1 to 64); not starting with - or ., not ending with ., and its stem (before
    the first .) not a Windows device name."""
    return (isinstance(name, str) and _JOB_NAME.fullmatch(name) is not None and name[0] not in "-."
            and not name.endswith(".") and name.split(".", 1)[0].upper() not in _DEVICE_NAMES)


def build_command(project_root: Path, root_rel: str, engine: str, trust: str, out_dir: Path,
                  bin_dir: str | None = None, *, job_name: str | None = None, bib_mode: str = "auto",
                  extra_args: tuple[str, ...] = ()) -> CompileCommand:
    """Build the compile command. Doesn't check that the project or root file exists. `extra_args` go into the
    engine's command only, never to latexmk; the caller checks them against the trust level."""
    if engine not in ENGINES:
        raise InvalidEngine("Unknown engine", {"engine": engine})
    if trust not in _SHELL_FLAG:
        raise ValueError(f"Unknown trust level: {trust}")
    if bib_mode not in _BIB_SWITCH:
        raise ValueError(f"Unknown bibliography mode: {bib_mode}")
    if bad := [a for a in extra_args if not _ENGINE_ARG.fullmatch(a)]:
        raise ValueError(f"Not an engine option: {bad[0]!r}")
    project_root = Path(project_root)
    rel = PurePosixPath(canonical_rel(project_root, root_rel))
    # Ruling 16: only a job name the profile sets is checked; the main file's own name is not (Ruling 14).
    if job_name is not None and job_name != rel.stem and not valid_job_name(job_name):
        raise ValueError(f"Not a valid job name: {job_name!r}")
    if (why := unsupported_root_name(rel.as_posix())) is not None:
        raise RootNameUnsupported(why, {"root": rel.as_posix()})
    cwd = project_root.joinpath(*rel.parent.parts)
    extra = {"TEXINPUTS": _texinputs(project_root, cwd)} if rel.parent.parts else None
    env = clean_env(bin_dir, extra)
    tools = _tool_paths(("latexmk", engine, *_LATEXMK_VARS), env)
    # lualatex rejects --max-print-line. It alone can be told not to make fonts: pdflatex and xelatex have no
    # such option, so MiKTeX's own setting is their only protection (tex.env.auto_install_setting).
    extra = ["--no-mktex=tfm"] if engine == "lualatex" else ["--max-print-line=10000"]
    engine_args = " ".join(["--disable-installer", *extra, _SHELL_FLAG[trust], *extra_args, "%O", "%S"])
    argv = [tools["latexmk"], _ENGINE_FLAG[engine]]
    if trust == "restricted":
        argv.append("-norc")
    # -g: always build. Without it latexmk skips an up-to-date run, so a Retry builds nothing and a log or
    # .blg from an earlier build would stand in for this build's result.
    argv += ["-f", "-g", "-synctex=1", "-interaction=nonstopmode", "-file-line-error", f"-outdir={out_dir}"]
    if job_name and job_name != rel.stem:  # Ruling 17: the main file's own name is never passed, as before 2c
        argv.append(f"-jobname={job_name}")  # latexmk passes it on to the engine and names its own files by it
    argv += _BIB_SWITCH[bib_mode]
    # -e $pdflatex=... does what -pdflatex=... does (latexmk.pl sets the same variable), but in Perl code,
    # where a path can be quoted without a literal '"'. -e works with -norc: it is code, not an rc file [T].
    argv += ["-e", f"${engine}={_perl_command(tools[engine], engine_args)}"]
    for var, args in _LATEXMK_VARS.items():
        argv += ["-e", f"${var}={_perl_command(tools[var], args)}"]
    argv.append(rel.name)
    return CompileCommand(argv, cwd, env, Path(out_dir), job_name or rel.stem, tools)
