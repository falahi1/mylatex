r"""Which `\input`, `\includegraphics` and similar lines a move of files breaks, and their new text (spec 5.3).
No disk access: the caller gives the texts and the list of files. Paths are project-relative with `/`."""
import posixpath
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from itertools import groupby
from typing import Literal

from studio.analysis.deps import GRAPHIC_SUFFIXES
from studio.analysis.magic import _MAGIC_RE, MAGIC_LINES
from studio.analysis.roots import ADDBIBRESOURCE_RE, BIBLIOGRAPHY_RE, BIBSTYLE_RE, GRAPHICS_RE, INPUT_RE

RefKind = Literal["input", "include", "subfile", "graphics", "graphicspath", "bibliography", "addbibresource",
                  "bibstyle", "magic_root"]

MAX_COMMAND = 4096  # characters from the backslash to the closing brace; bounds the work on a hostile line
MAX_MAGIC_LINE = 1024
STYLE_SUFFIXES = (".sty", ".cls", ".tikz", ".pgf")
PACKAGE_SUFFIXES = (".sty", ".cls")  # loaded by name, so taken to be used by every main file
SPECIAL = "%#$&~^{}"

# Group 1: a list of plain folders. Group 2: the start of one that has braces inside a name, `{{\dir{}/}}`.
_GRAPHICSPATH_RE = re.compile(r"\\graphicspath\s*\{\s*(?:((?:\{[^{}]*\}\s*)*)\}|(\{[^}]*))")
_COMMANDS: dict[str, tuple[RefKind, re.Pattern[str]]] = {
    "input": ("input", INPUT_RE),
    "include": ("include", INPUT_RE),
    "subfile": ("subfile", INPUT_RE),
    "includegraphics": ("graphics", GRAPHICS_RE),
    "graphicspath": ("graphicspath", _GRAPHICSPATH_RE),
    "bibliography": ("bibliography", BIBLIOGRAPHY_RE),
    "addbibresource": ("addbibresource", ADDBIBRESOURCE_RE),
    "bibliographystyle": ("bibstyle", BIBSTYLE_RE),
}
# One of the commands, or any other escaped character, so that `\\input` and `\%` are read as TeX reads them.
_COMMAND_RE = re.compile(rf"\\(?:({'|'.join(_COMMANDS)})(?![A-Za-z])|.)", re.DOTALL)
_COMMENT_RE = re.compile(r"\\.|%[^\n]*", re.DOTALL)

_FIXED_SUFFIX = {"include": ".tex", "bibliography": ".bib", "bibstyle": ".bst", "magic_root": ".tex"}
_BIB_KINDS = ("bibliography", "addbibresource", "bibstyle")


@dataclass(frozen=True)
class Ref:
    kind: RefKind
    name: str
    start: int  # text[start:end] is the name
    end: int
    line: int


@dataclass(frozen=True)
class Source:
    text: str
    encoding: str


@dataclass(frozen=True)
class Edit:
    path: str  # before the move
    line: int
    before: str  # the whole line, stripped
    after: str  # the same with every edit of that line made
    start: int
    end: int
    new_name: str


@dataclass(frozen=True)
class Unfixable:
    path: str
    line: int
    text: str
    reason: str


@dataclass(frozen=True)
class PathPlan:
    edits: tuple[Edit, ...]
    unfixable: tuple[Unfixable, ...]
    macro_paths: int  # names not checked: they hold a macro, a parameter, quotes or braces


# ---- Finding references -----------------------------------------------------------------------

def _blank_comments(text: str) -> str:
    return _COMMENT_RE.sub(lambda m: m[0] if m[0][0] == "\\" else " " * len(m[0]), text)


def _names(kind: RefKind, m: re.Match[str]) -> Iterable[tuple[str, int]]:
    """Each name in the command's argument with its position, spaces around it left out."""
    if m.lastindex == 2:
        parts = [(m[2], m.start(2))]
    elif kind == "graphicspath":
        parts = [(p[1], m.start(1) + p.start(1)) for p in re.finditer(r"\{([^{}]*)\}", m[1])]
    elif kind == "bibliography":
        parts, at = [], m.start(1)
        for part in m[1].split(","):
            parts.append((part, at))
            at += len(part) + 1
    else:
        parts = [(m[1], m.start(1))]
    for part, at in parts:
        if name := part.strip():
            yield name, at + len(part) - len(part.lstrip())


def _magic_root(text: str) -> tuple[str, int] | None:
    at = 0
    for line in text.split("\n", MAGIC_LINES)[:MAGIC_LINES]:
        m = _MAGIC_RE.match(line) if len(line) <= MAX_MAGIC_LINE else None
        if m is not None and m[1].lower() == "root":  # the first one decides, as in read_magic
            return (m[2], at + m.start(2)) if m[2] else None
        at += len(line) + 1
    return None


def find_refs(text: str) -> list[Ref]:
    """Every reference in `text`, in order. Comments are blanked, not removed, so positions hold."""
    found: dict[int, tuple[RefKind, str]] = {}  # by position: nested commands can share one argument
    if magic := _magic_root(text):
        found[magic[1]] = ("magic_root", magic[0])
    argument = range(0)
    blanked = _blank_comments(text)
    for command in _COMMAND_RE.finditer(blanked):
        at, limit = command.start(), command.start() + MAX_COMMAND
        if command[1] is None or at in argument or blanked.find("}", at, limit) == -1:
            continue
        kind, pattern = _COMMANDS[command[1]]
        if m := pattern.match(blanked, at, limit):
            argument = range(m.start(m.lastindex), m.end())
            found.update({start: (kind, name) for name, start in _names(kind, m)})
    refs, line, counted = [], 1, 0
    for at, (kind, name) in sorted(found.items()):
        line += text.count("\n", counted, at)
        counted = at
        refs.append(Ref(kind, name, at, at + len(name), line))
    return refs


# ---- Moving paths -----------------------------------------------------------------------------

def _move_map(moves: Iterable[tuple[str, str]]) -> dict[str, str]:
    return {old.casefold(): new for old, new in moves}


def _moved(path: str, moves: dict[str, str]) -> str:
    parts = path.split("/")
    for n in range(len(parts), 0, -1):
        new = moves.get("/".join(parts[:n]).casefold())
        if new is not None:
            return "/".join([new, *parts[n:]])
    return path


def moved_path(path: str, moves: list[tuple[str, str]]) -> str:
    """Where `path` is after `moves`; a moved folder takes everything below it along. Case is ignored."""
    return _moved(path, _move_map(moves))


# ---- Looking names up as the build does -------------------------------------------------------

@dataclass(frozen=True)
class _Tree:
    """The project's files and folders by case-folded path; the values are in the disk's case."""
    files: dict[str, str]
    folders: dict[str, str]


@dataclass(frozen=True)
class _View:
    """Where names are looked up: from the folder of a main file, or of a file that no main file reaches."""
    tree: _Tree
    folder: str
    from_main: bool
    graphicspath: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Hit:
    path: str
    suffix: str  # what the lookup added to the name
    from_root: bool  # found from the project root, not from the view's folder


@dataclass
class _Context:
    before: _View
    after: _View
    with_folders: list[str] = field(default_factory=list)  # files whose \graphicspath applies


def _tree(files: Iterable[str], folders: Iterable[str] = ()) -> _Tree:
    by_key = {f.casefold(): f for f in files}
    dirs = {"": "", **{d.casefold(): d for d in folders}}
    for f in by_key.values():
        d = posixpath.dirname(f)
        while d.casefold() not in dirs:
            dirs[d.casefold()] = d
            d = posixpath.dirname(d)
    return _Tree(by_key, dirs)


def _suffixes(kind: RefKind, name: str) -> tuple[str, ...]:
    if fixed := _FIXED_SUFFIX.get(kind):
        return ("",) if name.lower().endswith(fixed) else (fixed,)
    if kind in ("input", "subfile"):
        return ("",) if name.lower().endswith(".tex") else ("", ".tex")
    return {"graphics": ("", *GRAPHIC_SUFFIXES), "addbibresource": ("", ".bib")}.get(kind, ("",))


def _lookup(view: _View, kind: RefKind, name: str) -> _Hit | None:
    """The project file (for `graphicspath`, folder) that `name` finds, or None."""
    if kind == "magic_root":
        name = name.replace("\\", "/")
    known = view.tree.folders if kind == "graphicspath" else view.tree.files
    # The build sets no BIBINPUTS, so bibliography files are not searched for in the project root.
    beside_only = kind == "magic_root" or (view.from_main and kind in _BIB_KINDS)
    for prefix in ("", *view.graphicspath) if kind == "graphics" else ("",):
        full = prefix + name
        # TeX does not search for ./x and ../x either: they mean the main file's folder.
        folders = (view.folder,) if beside_only or full.startswith(("./", "../")) else (view.folder, "")
        for folder in dict.fromkeys(folders):
            for suffix in _suffixes(kind, name):
                path = posixpath.normpath(posixpath.join(folder, full + suffix))
                hit = known.get("" if path == "." else path.casefold())
                if hit is not None:
                    return _Hit(hit, suffix, folder != view.folder)
    return None


# ---- Planning ---------------------------------------------------------------------------------

def _uncheckable(ref: Ref) -> bool:
    """The name holds a macro, a parameter, quotes or braces, so which file it finds is not known."""
    return '"' in ref.name or (ref.kind != "magic_root" and any(c in ref.name for c in "\\#{"))


def _reach(main: str, packages: list[str], view: _View, refs: dict[str, list[Ref]],
           by_key: dict[str, str]) -> list[str]:
    r"""The main file, the packages, and all they name with `\input`, `\include` or `\subfile`, to any depth."""
    reached: dict[str, None] = {}
    waiting = [*packages, main]
    while waiting:
        here = waiting.pop()
        if here in reached:
            continue
        reached[here] = None
        for ref in refs[here]:
            if ref.kind in ("input", "include", "subfile") and (hit := _lookup(view, ref.kind, ref.name)):
                path = by_key.get(hit.path.casefold())
                if path is not None and path not in reached:
                    waiting.append(path)
    return list(reached)


def _new_text(ref: Ref, target: str, folder: str) -> str:
    text = posixpath.relpath("/" + target, "/" + folder)
    if ref.kind == "include" and text.startswith("../"):
        return target  # \include can't write its .aux through ../, but finds files from the project root
    return text + "/" if ref.kind == "graphicspath" and ref.name.endswith("/") else text


def _candidates(ref: Ref, wanted: list[tuple[_Context, _Hit, str]]) -> Iterable[str]:
    """Names to try, best first: without the extension if it was left out, then with it."""
    places = [(context.after.folder, path) for context, _, path in wanted] + [("", path) for _, _, path in wanted]
    context, hit, _ = wanted[0]
    if hit.from_root and not context.after.from_main:
        places.reverse()  # the main file is not known: stay relative to the folder that worked
    for short in (True, False) if any(hit.suffix for _, hit, _ in wanted) else (False,):
        for folder, path in dict.fromkeys(places):
            yield _new_text(ref, posixpath.splitext(path)[0] if short else path, folder)


def _problem(ref: Ref, new: str, encoding: str) -> str | None:
    """Why `new`, which finds the right file, still can't be written; None if it can."""
    special = " ".join(c for c in SPECIAL if c in new)
    if special and ref.kind != "magic_root":  # that one is a comment, which TeX does not read
        return f"The new path contains {special}, which TeX treats specially."
    if ref.kind == "bibliography":
        if new.startswith("../"):
            return "BibTeX can't read a bibliography file outside the main file's folder."
        if "," in new or " " in new:
            return "\\bibliography can't name a path with a space or comma."
    try:
        new.encode(encoding)
    except UnicodeEncodeError:
        return f"This file's encoding ({encoding}) can't hold the new path."
    return None


def _plan_ref(ref: Ref, path: str, encoding: str, contexts: list[_Context], moves: dict[str, str],
              gone: set[str]) -> tuple[str | None, str | None]:
    """(new name, None), (None, why it can't be fixed), or (None, None) if the reference still works."""
    wanted = []
    for context in contexts:
        if hit := _lookup(context.before, ref.kind, ref.name):
            wanted.append((context, hit, hit.path if hit.path.casefold() in gone else _moved(hit.path, moves)))

    def works(name: str) -> bool:
        return all((found := _lookup(context.after, ref.kind, name)) and found.path.casefold() == want.casefold()
                   for context, _, want in wanted)

    if works(ref.name):  # also when no main file found it before: it was already broken
        return None, None
    if path.lower().endswith(STYLE_SUFFIXES):
        return None, "This is a style or drawing file, which is never changed automatically."
    if ref.kind == "bibstyle":
        return None, "The bibliography style (.bst) would no longer be found."
    new = next((name for name in _candidates(ref, wanted) if works(name)), None)
    if new is None:
        return None, ("The main files that use this line need different paths." if len(wanted) > 1
                      else "This command can't name the file at its new place.")
    problem = _problem(ref, new, encoding)
    return (None, problem) if problem else (new, None)


def _contexts(refs: dict[str, list[Ref]], mains: list[str], before: _Tree, after: _Tree,
              moves: dict[str, str]) -> dict[str, list[_Context]]:
    """For each source, the main files that reach it; a file none reaches is looked up from its own folder.
    Every main file is taken to load every .sty and .cls file, and their image folders count for every source."""
    by_key = {path.casefold(): path for path in refs}
    used_by: dict[str, list[_Context]] = {path: [] for path in refs}
    packages = [path for path in refs if path.lower().endswith(PACKAGE_SUFFIXES)]

    def add(start: str, from_main: bool) -> None:
        old = _View(before, posixpath.dirname(start), from_main)
        reached = _reach(start, packages, old, refs, by_key) if from_main else [start]
        with_folders = list(dict.fromkeys([*reached, *packages]))
        old = replace(old, graphicspath=tuple(dict.fromkeys(
            ref.name for path in with_folders for ref in refs[path] if ref.kind == "graphicspath")))
        context = _Context(old, _View(after, posixpath.dirname(_moved(start, moves)), from_main), with_folders)
        for path in reached:
            used_by[path].append(context)

    for main in dict.fromkeys(by_key[m.casefold()] for m in mains if m.casefold() in by_key):
        add(main, True)
    for path in [p for p, contexts in used_by.items() if not contexts]:
        add(path, False)
    return used_by


def plan_updates(sources: dict[str, Source], files: frozenset[str], mains: list[str], moves: list[tuple[str, str]],
                 replaced: frozenset[str]) -> PathPlan:
    """The references that `moves` breaks: those that found a project file and would now find another, or none.
    `replaced` holds the destinations whose old file goes; a line naming one of those is meant to find the new
    file, so it is left out."""
    move_map = _move_map(moves)
    gone = {path.casefold() for path in replaced}
    before = _tree(files)
    after = _tree((_moved(f, move_map) for f in files if f.casefold() not in gone),
                  (_moved(d, move_map) for d in before.folders.values()))  # a folder left empty still exists
    every = {path: find_refs(sources[path].text) for path in sorted(sources)}
    refs = {path: [ref for ref in found if not _uncheckable(ref)] for path, found in every.items()}
    contexts = _contexts(refs, mains, before, after, move_map)

    results: dict[tuple[str, int], tuple[str | None, str | None]] = {}

    def settle(path: str, ref: Ref) -> None:
        used_by = contexts[path]
        if ref.kind == "magic_root":  # relative to its own file, whatever the main file
            used_by = [_Context(_View(before, posixpath.dirname(path), False),
                                _View(after, posixpath.dirname(_moved(path, move_map)), False))]
        results[path, ref.start] = _plan_ref(ref, path, sources[path].encoding, used_by, move_map, gone)

    # \graphicspath first: images are looked up with its updated entries.
    for path, found in refs.items():
        for ref in found:
            if ref.kind == "graphicspath":
                settle(path, ref)
    for context in {id(c): c for used_by in contexts.values() for c in used_by}.values():
        context.after = replace(context.after, graphicspath=tuple(dict.fromkeys(
            results[path, ref.start][0] or ref.name
            for path in context.with_folders for ref in refs[path] if ref.kind == "graphicspath")))
    for path, found in refs.items():
        for ref in found:
            if ref.kind != "graphicspath":
                settle(path, ref)

    edits: list[Edit] = []
    unfixable: list[Unfixable] = []
    for path, found in refs.items():
        if path.casefold() in gone:
            continue  # this file is replaced, and its lines go with it
        text = sources[path].text
        for line, group in groupby(found, key=lambda ref: ref.line):
            planned = [(ref, *results[path, ref.start]) for ref in group]
            if not any(new or reason for _, new, reason in planned):
                continue
            start = text.rfind("\n", 0, planned[0][0].start) + 1
            end = text.find("\n", start)
            whole = text[start:end if end != -1 else len(text)]
            changes = [(ref.start - start, ref.end - start, new) for ref, new, _ in planned if new]
            before_line, after_line = whole.strip(), _replace_spans(whole, changes).strip()
            edits += [Edit(path, line, before_line, after_line, ref.start, ref.end, new)
                      for ref, new, _ in planned if new]
            unfixable += [Unfixable(path, line, before_line, reason)
                          for reason in dict.fromkeys(reason for _, _, reason in planned if reason)]
    return PathPlan(tuple(edits), tuple(unfixable),
                    sum(len(found) - len(refs[path]) for path, found in every.items()))


def _replace_spans(text: str, changes: list[tuple[int, int, str]]) -> str:
    out, at = [], 0
    for start, end, new in sorted(changes):
        out += [text[at:start], new]
        at = end
    return "".join([*out, text[at:]])


def apply_edits(text: str, edits: list[Edit]) -> str:
    """`text` with each edit's name replaced; the edits are those planned for this text."""
    return _replace_spans(text, [(e.start, e.end, e.new_name) for e in edits])
