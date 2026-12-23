r"""Which `\input`, `\includegraphics` and similar lines a move of files breaks, and their new text (spec 5.3).
No disk access: the caller gives the texts and the list of files. Paths are project-relative with `/`."""
import os
import posixpath
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from itertools import groupby, product
from typing import Literal

from studio.analysis.deps import GRAPHIC_SUFFIXES
from studio.analysis.magic import _MAGIC_RE, MAGIC_LINES
from studio.analysis.roots import ADDBIBRESOURCE_RE, BIBLIOGRAPHY_RE, BIBSTYLE_RE, GRAPHICS_RE, INPUT_RE

RefKind = Literal["input", "include", "includeonly", "subfile", "graphics", "graphicspath", "bibliography",
                  "addbibresource", "bibstyle", "magic_root", "other"]

MAX_COMMAND = 4096  # characters from the backslash to the closing brace; bounds the work on a hostile line
MAX_MAGIC_LINE = 1024
STYLE_SUFFIXES = (".sty", ".cls", ".tikz", ".pgf")
PACKAGE_SUFFIXES = (".sty", ".cls")  # loaded by name, so taken to be used by every main file
SPECIAL = "%#$&~^{}"
NEED_DIFFERENT = "The main files that use this line need different paths."
STYLE_REASON = "This is a style or drawing file, which is never changed automatically."

# Group 1: a list of plain folders. Group 2: the start of one that has braces inside a name, `{{\dir{}/}}`.
_GRAPHICSPATH_RE = re.compile(r"\\graphicspath\s*\{\s*(?:((?:\{[^{}]*\}\s*)*)\}|(\{[^}]*))")
_INCLUDEONLY_RE = re.compile(r"\\includeonly\s*\{([^}]*)\}")
_COMMANDS: dict[str, tuple[RefKind, re.Pattern[str]]] = {
    "input": ("input", INPUT_RE),
    "include": ("include", INPUT_RE),
    "includeonly": ("includeonly", _INCLUDEONLY_RE),
    "subfile": ("subfile", INPUT_RE),
    "includegraphics": ("graphics", GRAPHICS_RE),
    "graphicspath": ("graphicspath", _GRAPHICSPATH_RE),
    "bibliography": ("bibliography", BIBLIOGRAPHY_RE),
    "addbibresource": ("addbibresource", ADDBIBRESOURCE_RE),
    "bibliographystyle": ("bibstyle", BIBSTYLE_RE),
}
# Not read, only counted: these load LaTeX files that are then not followed, and the others load no LaTeX.
_UNREAD: dict[str, RefKind] = {
    **dict.fromkeys(("import", "subimport", "includefrom", "subincludefrom", "inputfrom", "subinputfrom",
                     "InputIfFileExists", "@input", "@@input", "@input@", "subfileinclude", "includestandalone",
                     "loadglsentries", "file_input:n"), "input"),
    **dict.fromkeys(("lstinputlisting", "includepdf", "includesvg", "verbatiminput", "inputminted"), "other"),
}
# One of the commands, or any other escaped character, so that `\\input` and `\%` are read as TeX reads them.
_COMMAND_RE = re.compile(
    rf"\\(?:({'|'.join([*_COMMANDS, *_UNREAD])}|input@path|documentclass)(?![A-Za-z@])|.)", re.DOTALL)
# What TeX does not run: comments, and text that is only shown, if it is closed (on the same line for the short forms).
# A character that may follow the bare command in a definition or in running text is not taken for a delimiter.
_DELIMITED = r"(?P<{0}>[^\sA-Za-z*{{}}\[\]\\%#])[^\n]{{0,1000}}?(?P={0})"
_BRACED = r"\{(?:[^{}\n]|\{[^{}\n]{0,1000}\}){0,1000}\}"
_OPTIONS = r"(?:\[[^\]\n]{0,1000}\])?"
_HIDDEN_RE = re.compile(
    rf"%[^\n]*|\\verb\*?{_DELIMITED.format('a')}"
    rf"|\\lstinline{_OPTIONS}(?:{_DELIMITED.format('b')}|{_BRACED})"
    rf"|\\mintinline{_OPTIONS}\{{[^{{}}\n]{{0,100}}\}}(?:{_DELIMITED.format('c')}|{_BRACED})"
    r"|\\begin\{(?P<env>verbatim\*?|Verbatim|lstlisting|minted|comment)\}(?![ \t]*\})|\\.", re.DOTALL)
# A `comment` environment of the project's own, such as \newtheorem{comment}{Comment}, whose text is not left out.
_OWN_COMMENT_RE = re.compile(r"\\(?!(?:begin|end|usepackage|RequirePackage|excludecomment)\b)[A-Za-z]+\*?\s*"
                             r"(?:\[[^\]]{0,200}\]\s*)?\{comment\}")

# A chapter of the subfiles package, compiled on its own, loads the preamble of the file in the brackets.
_SUBFILES_CLASS_RE = re.compile(r"\\documentclass\s*\[[^\]]*\]\s*\{\s*subfiles\s*\}")
_SPACE_RE = re.compile(r"\s*")
_MAGIC_ROOT_START_RE = re.compile(r"\s*%\s*!\s*TeX\s+(?:TS-)?root\s*=", re.IGNORECASE)
# What stands before a command that is being defined, or copied under another name, rather than used.
_DEFINED_RE = re.compile(r"\\(?:(?:re)?newcommand|providecommand|DeclareRobustCommand|[egx]?def|let|g@addto@macro"
                         r"|(?:New|Renew|Provide|Declare)(?:Expandable)?DocumentCommand)$")
_COPIED_RE = re.compile(r"\\(?:let|LetLtxMacro|(?:New|Renew|Declare)CommandCopy)\s*\{?\s*\\[A-Za-z@]+\s*\}?\s*=?$")
_LOOK_BACK = 80

_FIXED_SUFFIX = {"include": ".tex", "includeonly": ".tex", "bibliography": ".bib", "bibstyle": ".bst",
                 "magic_root": ".tex"}
_LOADS = ("input", "include", "subfile")
_BIB_KINDS = ("bibliography", "addbibresource", "bibstyle")

_SUFFIX_RE = re.compile(r"\.\w+\b(?![\w/-]|\.\w)")  # the end of a file name
# What stands before a path: nothing that belongs to a longer name. `macro`: a folder that a macro gives.
_PATH_START_RE = re.compile(r"(?:^|[^\w./\\-]|(?P<macro>(?:\}|\\[A-Za-z@]+)/))(?P<up>(?:\.\.?/)*)\Z")


def _key(path: str) -> str:
    """Equal for two paths that Windows takes for the same; each character stays in its place."""
    return os.path.normcase(path).replace("\\", "/")


@dataclass(frozen=True)
class Ref:
    kind: RefKind
    name: str
    start: int  # text[start:end] is the name
    end: int
    line: int
    unread: bool = False  # the command's argument can't be read; the name is then the command itself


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
class Mention:
    """A line that names a moved file in a way that is not understood, so nothing is known of what becomes of it."""
    path: str
    line: int
    text: str


@dataclass(frozen=True)
class PathPlan:
    edits: tuple[Edit, ...]
    unfixable: tuple[Unfixable, ...]
    macro_paths: int  # names and commands that could not be checked
    mentions: tuple[Mention, ...] = ()  # lines not listed above


# ---- Finding references -----------------------------------------------------------------------

def _blank_hidden(text: str, own_comment: bool = False) -> str:
    """The text with spaces for all that TeX does not run. `own_comment`: `comment` is an ordinary environment here."""
    out, at, copied = [], 0, 0
    not_closed = {"comment"} if own_comment else set()
    while m := _HIDDEN_RE.search(text, at):
        at = m.end()
        if env := m["env"]:
            end = -1 if env in not_closed else text.find(f"\\end{{{env}}}", at)
            if end == -1:
                not_closed.add(env)
                continue
            at = end
        elif m[0][0] == "\\" and len(m[0]) == 2:
            continue
        out += [text[copied:m.start()], re.sub(r"[^\n]", " ", text[m.start():at])]
        copied = at
    return "".join([*out, text[copied:]])


def _names(kind: RefKind, m: re.Match[str]) -> Iterable[tuple[str, int]]:
    """Each name in the command's argument with its position, spaces around it left out."""
    if m.lastindex == 2:
        parts = [(m[2], m.start(2))]
    elif kind == "graphicspath":
        parts = [(p[1], m.start(1) + p.start(1)) for p in re.finditer(r"\{([^{}]*)\}", m[1])]
    elif kind in ("bibliography", "includeonly"):
        parts, at = [], m.start(1)
        for part in m[1].split(","):
            parts.append((part, at))
            at += len(part) + 1
    else:
        parts = [(m[1], m.start(1))]
    for part, at in parts:
        if name := part.strip():
            yield name, at + len(part) - len(part.lstrip())


def _magic_root(text: str) -> tuple[int, str, bool] | None:
    """The position and name of the `% !TEX root` that counts, and whether it can't be read."""
    at = 0
    for line in text.split("\n", MAGIC_LINES)[:MAGIC_LINES]:
        if len(line) > MAX_MAGIC_LINE:
            if m := _MAGIC_ROOT_START_RE.match(line):
                return at, m[0], True
        elif (m := _MAGIC_RE.match(line)) and m[1].lower() == "root":  # the first one decides, as in read_magic
            return (at + m.start(2), m[2], False) if m[2] else None
        at += len(line) + 1
    return None


def _match(pattern: re.Pattern[str], text: str, at: int) -> re.Match[str] | None:
    """The command at `at` with its argument, or None if it can't be read."""
    limit = at + MAX_COMMAND
    m = pattern.match(text, at, limit) if text.find("}", at, limit) != -1 else None
    # Braces that don't pair up before the argument mean that a `]` inside them was taken for the options' end.
    if m and text.count("{", at, m.start(m.lastindex)) - 1 == text.count("}", at, m.start(m.lastindex)):
        return m
    return None


def find_refs(text: str, blanked: str | None = None) -> list[Ref]:
    """Every reference in `text`, in order. Comments and shown text are blanked, not removed, so positions hold;
    `blanked` is the text after that, if the caller has it."""
    found: dict[int, tuple[RefKind, str, bool]] = {}  # by position: nested commands can share one argument
    if magic := _magic_root(text):
        found[magic[0]] = ("magic_root", *magic[1:])
    argument = range(0)
    if blanked is None:
        blanked = _blank_hidden(text)
    for command in _COMMAND_RE.finditer(blanked):
        at = command.start()
        if command[1] is None or at in argument:
            continue
        before = blanked[max(0, at - _LOOK_BACK):at].rstrip(" \t\n{*")
        defined = _DEFINED_RE.search(before) is not None
        if command[1] == "input@path":
            if defined:  # \input then searches folders that are not known here
                found[at] = ("input", command[0], True)
            continue
        if defined or _COPIED_RE.search(before) or _SPACE_RE.match(blanked, command.end()).end() == len(blanked):
            continue  # not used here, only named
        if command[1] == "documentclass":
            if _SUBFILES_CLASS_RE.match(blanked, at, at + MAX_COMMAND):
                found[at] = ("input", command[0], True)
            continue
        if command[1] in _UNREAD:
            found[at] = (_UNREAD[command[1]], command[0], True)
            continue
        kind, pattern = _COMMANDS[command[1]]
        if m := _match(pattern, blanked, at):
            argument = range(m.start(m.lastindex), m.end())
            found.update({start: (kind, name, False) for name, start in _names(kind, m)})
        else:
            found[at] = (kind, command[0], True)
    refs, line, counted = [], 1, 0
    for at, (kind, name, unread) in sorted(found.items()):
        line += text.count("\n", counted, at)
        counted = at
        refs.append(Ref(kind, name, at, at + len(name), line, unread))
    return refs


# ---- Moving paths -----------------------------------------------------------------------------

def _move_map(moves: Iterable[tuple[str, str]]) -> dict[str, str]:
    return {_key(old): new for old, new in moves}


def _moved(path: str, moves: dict[str, str]) -> str:
    parts = path.split("/")
    for n in range(len(parts), 0, -1):
        new = moves.get(_key("/".join(parts[:n])))
        if new is not None:
            return "/".join([new, *parts[n:]])
    return path


def moved_path(path: str, moves: list[tuple[str, str]]) -> str:
    """Where `path` is after `moves`; a moved folder takes everything below it along. Case is ignored."""
    return _moved(path, _move_map(moves))


# ---- Looking names up as the build does -------------------------------------------------------

@dataclass(frozen=True)
class _Tree:
    """The project's files and folders by `_key`; the values are in the disk's case."""
    files: dict[str, str]
    folders: dict[str, str]


@dataclass(frozen=True)
class _View:
    """Where names are looked up: from the folder of a main file, or of a file that no main file reaches."""
    tree: _Tree
    folder: str
    from_main: bool
    graphicspath: tuple[tuple[str, str], ...] = ()  # (folder it is relative to, entry)


@dataclass(frozen=True)
class _Hit:
    path: str
    suffix: str  # what the lookup added to the name
    from_root: bool  # found from another folder than the view's, in most cases the project root


@dataclass
class _Context:
    before: _View
    after: _View
    image_folders: list[tuple[str, str, Ref]]  # each \graphicspath entry: the main file, the file it is in, itself
    files: frozenset[str] | None  # the files known to be loaded together; None if no main file reaches this one
    all_seen: bool = True  # every file loaded is known and could be read


def _tree(files: Iterable[str], folders: Iterable[str] = ()) -> _Tree:
    by_key = {_key(f): f for f in files}
    dirs = {"": "", **{_key(d): d for d in folders}}
    for f in by_key.values():
        d = posixpath.dirname(f)
        while (key := _key(d)) not in dirs:
            dirs[key] = d
            d = posixpath.dirname(d)
    return _Tree(by_key, dirs)


def _suffixes(kind: RefKind, name: str) -> tuple[str, ...]:
    if fixed := _FIXED_SUFFIX.get(kind):
        return ("",) if name.lower().endswith(fixed) else (fixed,)
    if kind in ("input", "subfile"):
        return ("",) if name.lower().endswith(".tex") else (".tex", "")
    if kind == "graphics":  # graphicx tries a name as it stands first only if it has an extension
        return ("", *GRAPHIC_SUFFIXES) if name.lower().endswith(GRAPHIC_SUFFIXES) else (*GRAPHIC_SUFFIXES, "")
    return ("", ".bib") if kind == "addbibresource" else ("",)


def _lookup(view: _View, kind: RefKind, name: str) -> _Hit | None:
    """The project file (for `graphicspath`, folder) that `name` finds, or None."""
    if kind == "magic_root":
        name = name.replace("\\", "/")
    known = view.tree.folders if kind == "graphicspath" else view.tree.files
    # The build sets no BIBINPUTS, so bibliography files are not searched for in the project root.
    beside_only = kind == "magic_root" or (view.from_main and kind in _BIB_KINDS)
    bases = [(view.folder, ""), *(view.graphicspath if kind == "graphics" else ())]
    # TeX does not search for ./x and ../x either: they mean the main file's folder.
    places = [(folder, prefix + name) for base, prefix in bases for folder in dict.fromkeys(
        (base,) if beside_only or (prefix + name).startswith(("./", "../")) else (base, ""))]
    suffixes = _suffixes(kind, name)
    if kind in ("graphics", "input", "subfile"):  # one extension is looked for everywhere before the next
        tries = ((place, suffix) for suffix, place in product(suffixes, places))
    else:
        tries = product(places, suffixes)
    for (folder, full), suffix in tries:
        path = posixpath.normpath(posixpath.join(folder, full + suffix))
        hit = known.get("" if path == "." else _key(path))
        if hit is not None:
            return _Hit(hit, suffix, folder != view.folder)
    return None


# ---- Planning ---------------------------------------------------------------------------------

def _uncheckable(ref: Ref) -> bool:
    """Which file it names is not known: unreadable, or with a macro, parameter, quote, brace or new line."""
    return ref.unread or '"' in ref.name or (ref.kind != "magic_root" and any(c in ref.name for c in "\\#{\n"))


def _reach(main: str, packages: list[str], view: _View, refs: dict[str, list[Ref]],
           by_key: dict[str, str]) -> tuple[list[str], bool]:
    r"""The main file, the packages, and all they name with `\input`, `\include` or `\subfile`, to any depth; and
    whether that is known to be all, so that each project file so named has a text here."""
    reached: dict[str, None] = {}
    waiting, all_read = [*packages, main], True
    subfiles = beside = False
    while waiting:
        here = waiting.pop()
        if here in reached:
            continue
        reached[here] = None
        own = replace(view, folder=posixpath.dirname(here))
        for ref in refs[here]:
            subfiles = subfiles or ref.kind == "subfile"
            if ref.kind in _LOADS and (near := _lookup(own, ref.kind, ref.name)) and not near.from_root:
                beside = beside or near != _lookup(view, ref.kind, ref.name)
            if ref.kind in _LOADS and (hit := _lookup(view, ref.kind, ref.name)):
                path = by_key.get(_key(hit.path))
                if path is None:
                    all_read = False
                elif path not in reached:
                    waiting.append(path)
    # \subfile makes names in its file relative to that file's own folder, which is not followed.
    return list(reached), all_read and not (subfiles and beside)


def _without_tex(name: str) -> str:
    return name[:-4] if name.lower().endswith(".tex") else name


def _new_text(ref: Ref, target: str, folder: str) -> str:
    text = posixpath.relpath("/" + target, "/" + folder)
    if ref.kind in ("include", "includeonly") and text.startswith("../"):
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
    if ref.kind == "includeonly" and "," in new:
        return "\\includeonly can't name a path with a comma."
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
            wanted.append((context, hit, hit.path if _key(hit.path) in gone else _moved(hit.path, moves)))

    def works(name: str) -> bool:
        return all((found := _lookup(context.after, ref.kind, name)) and _key(found.path) == _key(want)
                   for context, _, want in wanted)

    if works(ref.name):  # also when no main file found it before: it was already broken
        return None, None
    if path.lower().endswith(STYLE_SUFFIXES):
        return None, STYLE_REASON
    if ref.kind == "bibstyle":
        return None, "The bibliography style (.bst) would no longer be found."
    new = next((name for name in _candidates(ref, wanted) if works(name)), None)
    if new is None:
        return None, (NEED_DIFFERENT if len(wanted) > 1
                      else "This command can't name the file at its new place.")
    problem = _problem(ref, new, encoding)
    return (None, problem) if problem else (new, None)


def _contexts(refs: dict[str, list[Ref]], unclear: set[str], mains: list[str], before: _Tree, after: _Tree,
              moves: dict[str, str]) -> dict[str, list[_Context]]:
    """For each source, the main files that reach it; a file none reaches is looked up from its own folder.
    `unclear` are the sources that load files in a way that is not followed.
    Every main file is taken to load every .sty and .cls file, and their image folders count for every source."""
    by_key = {_key(path): path for path in refs}
    used_by: dict[str, list[_Context]] = {path: [] for path in refs}
    packages = [path for path in refs if path.lower().endswith(PACKAGE_SUFFIXES)]

    def image_folders(owner: str, paths: Iterable[str]) -> list[tuple[str, str, Ref]]:
        return [(owner, path, ref) for path in paths for ref in refs[path] if ref.kind == "graphicspath"]

    def view(tree: _Tree, start: str, from_main: bool) -> _View:
        return _View(tree, posixpath.dirname(start), from_main)

    from_mains: list[tuple[str, str, Ref]] = []
    for main in dict.fromkeys(by_key[_key(m)] for m in mains if _key(m) in by_key):
        reached, all_read = _reach(main, packages, view(before, main, True), refs, by_key)
        context = _Context(view(before, main, True), view(after, _moved(main, moves), True),
                           image_folders(main, reached), frozenset(reached),
                           all_read and unclear.isdisjoint(reached))
        from_mains += context.image_folders
        for path in reached:
            used_by[path].append(context)
    for path in [p for p, contexts in used_by.items() if not contexts]:
        # Some main file may still use it, through a name that can't be read, so their image folders count here.
        others = from_mains or image_folders(path, packages)
        used_by[path].append(_Context(view(before, path, False), view(after, _moved(path, moves), False),
                                      image_folders(path, [path]) + others, None))
    for context in {id(c): c for contexts in used_by.values() for c in contexts}.values():
        context.before = replace(context.before, graphicspath=tuple(dict.fromkeys(
            (posixpath.dirname(owner), ref.name) for owner, _, ref in context.image_folders)))
    return used_by


def plan_updates(sources: dict[str, Source], files: frozenset[str], mains: list[str], moves: list[tuple[str, str]],
                 replaced: frozenset[str]) -> PathPlan:
    """The references that `moves` breaks: those that found a project file and would now find another, or none.
    `replaced` holds the destinations whose old file goes; a line naming one of those is meant to find the new
    file, so it is left out. Lines that name a moved file in another way are mentioned."""
    move_map = _move_map(moves)
    gone = {_key(path) for path in replaced}
    before = _tree(files)
    after = _tree((_moved(f, move_map) for f in files if _key(f) not in gone),
                  (_moved(d, move_map) for d in before.folders.values()))  # a folder left empty still exists
    own_comment = any(_OWN_COMMENT_RE.search(source.text) for source in sources.values())
    blanked = {path: _blank_hidden(sources[path].text, own_comment) for path in sorted(sources)}
    every = {path: find_refs(sources[path].text, blanked[path]) for path in blanked}
    refs = {path: [ref for ref in found if not _uncheckable(ref)] for path, found in every.items()}
    unclear = {path for path, found in every.items() if any(r.kind in _LOADS and _uncheckable(r) for r in found)}
    contexts = _contexts(refs, unclear, mains, before, after, move_map)

    results: dict[tuple[str, int], tuple[str | None, str | None]] = {}
    includes: dict[str, list[tuple[str, Ref]]] = {}
    for path, found in refs.items():
        for ref in found:
            if ref.kind == "include" and _key(path) not in gone:
                includes.setdefault(_without_tex(ref.name), []).append((path, ref))

    texts = {_key(path) for path in sources}
    unread = {path for path in before.files if path not in texts}
    all_seen = (all(c.all_seen for used_by in contexts.values() for c in used_by)
                and unread.isdisjoint(_key(m) for m in mains)
                and not any(path.endswith(PACKAGE_SUFFIXES) for path in unread))
    matched: dict[tuple[str, frozenset[int] | None], set[tuple[str | None, str | None]]] = {}

    def include_results(name: str, used_by: list[_Context]) -> set[tuple[str | None, str | None]]:
        r"""What became of the `\include`s of `name` that may be compiled with these main files: a main file's own
        if everything it loads is known, else all in the project. Worked out once for each name and main files."""
        everywhere = not all_seen or any(c.files is None for c in used_by)
        key = name, None if everywhere else frozenset(id(c) for c in used_by)
        if key not in matched:
            named = includes.get(name, [])
            use = named if everywhere else [
                pair for c in used_by for pair in [n for n in named if n[0] in c.files] or named]
            matched[key] = {results[path, ref.start] for path, ref in use}
        return matched[key]

    def settle(path: str, ref: Ref) -> tuple[str | None, str | None]:
        encoding, used_by = sources[path].encoding, contexts[path]
        if ref.kind == "magic_root":  # relative to its own file, whatever the main file
            used_by = [_Context(_View(before, posixpath.dirname(path), False),
                                _View(after, posixpath.dirname(_moved(path, move_map)), False), [], None)]
        own = _plan_ref(ref, path, encoding, used_by, move_map, gone)
        if ref.kind != "includeonly":
            return own
        # LaTeX compares the two texts and leaves the chapter out if they differ, so this one gets its \include's.
        same = include_results(_without_tex(ref.name), used_by)
        if not same:
            return own
        if reason := next((reason for _, reason in sorted(same, key=str) if reason), None):
            return None, f"A matching \\include can't be updated. {reason}"
        if len({new and _without_tex(new) for new, _ in same}) > 1:
            return None, "The \\include lines that match this name need different paths."
        new = min((new for new, _ in same if new), key=len, default=None)  # with and without .tex are the same
        if new is None:
            return own if own == (None, None) else (None, "The matching \\include would keep its old path.")
        if own == (None, None):
            return None, "The matching \\include gets a new path, but this line finds its file without one."
        problem = STYLE_REASON if path.lower().endswith(STYLE_SUFFIXES) else _problem(ref, new, encoding)
        return (None, problem) if problem else (new, None)

    def settle_all(wanted: Callable[[str], bool]) -> None:
        for path, found in refs.items():
            for ref in found:
                if wanted(ref.kind):
                    results[path, ref.start] = settle(path, ref)

    settle_all(lambda kind: kind == "graphicspath")  # first: images are looked up with its updated entries
    for context in {id(c): c for used_by in contexts.values() for c in used_by}.values():
        context.after = replace(context.after, graphicspath=tuple(dict.fromkeys(
            (posixpath.dirname(_moved(owner, move_map)), results[path, ref.start][0] or ref.name)
            for owner, path, ref in context.image_folders)))
    settle_all(lambda kind: kind not in ("graphicspath", "includeonly"))
    settle_all(lambda kind: kind == "includeonly")

    edits: list[Edit] = []
    unfixable: list[Unfixable] = []
    mentions: list[Mention] = []
    names_moved = _moved_finder(files, move_map)
    for path, found in refs.items():
        if _key(path) in gone:
            continue  # this file is replaced, and its lines go with it
        text = sources[path].text
        listed: set[int] = set()
        for line, group in groupby(found, key=lambda ref: ref.line):
            planned = [(ref, *results[path, ref.start]) for ref in group]
            if not any(new or reason for _, new, reason in planned):
                continue
            listed.add(line)
            start = text.rfind("\n", 0, planned[0][0].start) + 1
            end = text.find("\n", start)
            whole = text[start:end if end != -1 else len(text)]
            changes = [(ref.start - start, ref.end - start, new) for ref, new, _ in planned if new]
            before_line, after_line = whole.strip(), _replace_spans(whole, changes).strip()
            edits += [Edit(path, line, before_line, after_line, ref.start, ref.end, new)
                      for ref, new, _ in planned if new]
            unfixable += [Unfixable(path, line, before_line, reason)
                          for reason in dict.fromkeys(reason for _, _, reason in planned if reason)]
        others = _replace_spans(blanked[path], [(r.start, r.end, " " * (r.end - r.start)) for r in found])
        named = [n for n, line in enumerate(others.split("\n"))
                 if n + 1 not in listed and names_moved(line, contexts[path])]
        if named:
            lines = text.split("\n")
            mentions += [Mention(path, n + 1, lines[n].strip()) for n in named]
    return PathPlan(tuple(edits), tuple(unfixable),
                    sum(len(found) - len(refs[path]) for path, found in every.items()), tuple(mentions))


def _moved_finder(files: Iterable[str], moves: dict[str, str]) -> Callable[[str, list[_Context]], bool]:
    """A function telling whether a line names a moved file, by its name with extension and any folders before it, in
    a way that finds it no more. It looks up each possible length of a name, so its time does not grow with the
    number of files."""
    moved = {key for f in files if (key := _key(f)) != _key(_moved(f, moves))}
    endings: set[str] = set()  # of the moved paths, each from the start of a name on
    lengths: dict[str, set[int]] = {}  # by extension
    for path in moved:
        if suffix := posixpath.splitext(path)[1]:
            parts = path.split("/")
            own = {"/".join(parts[n:]) for n in range(len(parts))}
            endings |= own
            lengths.setdefault(suffix, set()).update(map(len, own))

    def still_found(name: str, contexts: list[_Context]) -> bool:
        hits = [(c, hit) for c in contexts if (hit := _lookup(c.before, "other", name)) and _key(hit.path) in moved]
        return bool(hits) and all((now := _lookup(c.after, "other", name)) and
                                  _key(now.path) == _key(_moved(hit.path, moves)) for c, hit in hits)

    def names_moved(line: str, contexts: list[_Context]) -> bool:
        key = None
        for m in _SUFFIX_RE.finditer(line):
            for length in lengths.get(_key(m[0]), ()):
                key = key or _key(line)
                at = m.end() - length
                if at >= 0 and key[at:m.end()] in endings and (
                        start := _PATH_START_RE.search(line, max(0, at - _LOOK_BACK), at)):
                    if start["macro"] or not still_found(line[start.start("up"):m.end()], contexts):
                        return True
        return False
    return names_moved


def _replace_spans(text: str, changes: list[tuple[int, int, str]]) -> str:
    out, at = [], 0
    for start, end, new in sorted(changes):
        out += [text[at:start], new]
        at = end
    return "".join([*out, text[at:]])


def apply_edits(text: str, edits: list[Edit]) -> str:
    """`text` with each edit's name replaced; the edits are those planned for this text."""
    return _replace_spans(text, [(e.start, e.end, e.new_name) for e in edits])
