"""Build profiles at build time: extra-argument checks and the snapshot a build runs with (spec 3.2, 5.4)."""
import json
import re
from dataclasses import asdict, dataclass, fields
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from studio.analysis.magic import read_magic
from studio.analysis.roots import read_prefix
from studio.errors import InvalidSetting
from studio.projects.settings import SettingValue

if TYPE_CHECKING:
    from studio.projects.profiles import Profile

# The spec pattern starts the name with a letter; a digit is also allowed so that -8bit, which the spec lists, passes.
_ARG_RE = re.compile(r"^--?([A-Za-z0-9][A-Za-z0-9-]*)(=[A-Za-z0-9._,:+-]*)?$")
MAX_ARGS = 16

# Set by the project's trust level; refused in an argument at every level.
SHELL_FLAGS = frozenset({"shell-escape", "enable-write18", "disable-write18", "restrict-write18",
                         "no-shell-escape", "shell-restricted"})
# Refused at every level: the app sets them (see build_command), or they redirect files, load code or
# are options of latexmk rather than of the engine.
REFUSED = frozenset({
    "output-directory", "aux-directory", "include-directory", "jobname", "interaction", "synctex",
    "enable-installer", "disable-installer", "max-print-line", "no-mktex", "ini", "fmt", "cnf-line",
    "recorder", "e", "r", "pdflatex", "xelatex", "lualatex", "latex", "pdf", "xdvipdfmx", "outdir", "auxdir",
    "norc", "f", "g", "file-line-error", "no-file-line-error", "output-format", "output-driver",
})
# Engine options with no file, process or system effect, the only ones a Restricted project accepts.
RESTRICTED_ALLOWED = frozenset({"halt-on-error", "8bit", "src-specials"})

_SHELL_MESSAGE = "Shell commands are set by the project's trust level."


def _bad(message: str, arg: str) -> InvalidSetting:
    return InvalidSetting(message, {"field": "extra_args", "arg": arg})


def _name(arg: str) -> str | None:
    m = _ARG_RE.fullmatch(arg)  # not match: "$" would let a trailing newline through
    return m.group(1).lower() if m else None


def _names_option(name: str, options: frozenset[str]) -> bool:
    """Whether name is one of the options or, as getopt_long accepts, an abbreviation of one."""
    return name in options or (len(name) >= 2 and any(o.startswith(name) for o in options))


def check_extra_args(args: list[str], trust: str) -> None:
    if len(args) > MAX_ARGS:
        raise InvalidSetting(f"At most {MAX_ARGS} extra arguments", {"field": "extra_args"})
    for a in args:
        name = _name(a)
        if name is None:
            raise _bad(f"{a!r} is not an engine option: use letters, digits and - . _ , : + only, "
                       "as in -halt-on-error or -name=value", a)
        if _names_option(name, SHELL_FLAGS):
            raise _bad(_SHELL_MESSAGE, a)
        if _names_option(name, REFUSED):
            raise _bad(f"-{name} is set by the app or by another profile field and cannot be given here", a)
        if trust == "restricted" and name not in RESTRICTED_ALLOWED:
            raise _bad(f"-{name} is not allowed in a Restricted project; "
                       f"allowed: {', '.join('-' + n for n in sorted(RESTRICTED_ALLOWED))}", a)


def allowed_for(args: tuple[str, ...], trust: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(kept, dropped): the arguments a build at this trust level may use, and those it must leave out."""
    kept, dropped = [], []
    for a in args:
        try:
            check_extra_args([a], trust)
            kept.append(a)
        except InvalidSetting:
            dropped.append(a)
    return tuple(kept), tuple(dropped)


@dataclass(frozen=True)
class Snapshot:
    profile_id: str | None
    profile_name: str
    engine: str
    bib_mode: str
    extra_args: tuple[str, ...]
    job_name: str
    timeout_s: int
    memory_mb: int

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, s: str) -> "Snapshot":
        d = json.loads(s)
        known = {f.name for f in fields(cls)}  # a key this version doesn't know is ignored
        d = {k: v for k, v in d.items() if k in known}
        d["extra_args"] = tuple(d["extra_args"])
        return cls(**d)


def resolve(profile: "Profile | None", root_rel: str, root_path: Path, settings: dict[str, SettingValue],
            engine_override: str | None = None) -> Snapshot:
    engine = engine_override
    if not engine and profile is not None and profile.engine != "auto":
        engine = profile.engine
    if not engine:
        text = read_prefix(Path(root_path))
        engine = (read_magic(text).program if text is not None else None) or settings["compile.default_engine"].value
    stem = PurePosixPath(root_rel.replace("\\", "/")).stem
    if profile is None:
        return Snapshot(None, "Default", engine, "auto", (), stem,
                        settings["compile.timeout_s"].value, settings["compile.memory_mb"].value)
    return Snapshot(profile.id, profile.name, engine, profile.bib_mode, tuple(profile.extra_args),
                    profile.job_name or stem,
                    profile.timeout_s if profile.timeout_s is not None else settings["compile.timeout_s"].value,
                    profile.memory_mb if profile.memory_mb is not None else settings["compile.memory_mb"].value)
