"""Read a build's SyncTeX data once and answer jumps between the source and the PDF from memory.

The data is `<job>.synctex.gz` as the engines write it (format version 1, as MiKTeX's `synctex_parser.c`
reads it). Each page holds records: hboxes `(`...`)`, vboxes `[`...`]`, void boxes `h`/`v`, and the points
kern `k`, glue `g`, math `$`, current `x` (and rule `r`), each with an input tag, a line and a position.
Answers are in PDF points from the page's top-left, the units MiKTeX's `synctex` tool reports [T].
"""
import gzip
import os
import re
import threading
import zlib
from collections import OrderedDict
from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from studio.build.manager import project_relative_file

SP_PER_BP = 65781.76  # scaled points per PDF point (65536 * 72.27 / 72), as synctex_parser.c divides by
DEFAULT_UNIT = 8192  # synctex_parser.c's values when the preamble gives none
DEFAULT_MAGNIFICATION = 1000
DEFAULT_OFFSET = 578  # TeX's 1 in origin, in units of 8192 sp
FOLLOWING_LINES = 5  # how many lines on forward looks for a line that made something in the PDF
CACHE_PROJECTS = 8  # projects whose newest build's parsed data is kept in memory (SyncTexCache)
_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:/|/)")
# A record after its kind: tag,line[,column]:h,v[:W[,H,D]]. At most 15 digits a number, far more than TeX writes
# (2^30 sp has 10), so every number fits a float.
_RECORD = re.compile(rb"(\d{1,15}),(\d{1,15})(?:,-?\d{1,15})?:(-?\d{1,15}),(-?\d{1,15}|=)"
                     rb"(?::(-?\d{1,15})(?:,(-?\d{1,15}),(-?\d{1,15}))?)?")
_BOXES = "[(hv"
_POINTS = "kg$xr"
_KINDS = {ord(c): c for c in _BOXES + _POINTS}  # a record line's first byte: its kind
# The patterns below run over the whole content, each line after its "\n": a literal first character lets the
# regex engine skip ahead, about twice as fast as ^ with re.M [T].
_TAIL = rb"(?:,-?\d{1,15})?:-?\d{1,15},(?:-?\d{1,15}|=)"  # _RECORD after tag,line, without its groups
_KEYS = re.compile(  # "tag,line" of each record line, or b"" for one that does not match the format
    rb"\n(?:(?:[\[(hv](?=\d{1,15},\d{1,15}" + _TAIL + rb":-?\d{1,15},-?\d{1,15},-?\d{1,15}\n)"  # a box: W,H,D
    rb"|[kg$xr](?=\d{1,15},\d{1,15}" + _TAIL + rb"(?::-?\d{1,15}(?:,-?\d{1,15},-?\d{1,15})?)?\n))(\d+,\d+)"
    rb"|[\[(hvkg$xr])")
_ANY_RECORD = re.compile(rb"\n[\[(hvkg$xr]")
_STRUCTURE = re.compile(rb"\n(?:([{}])(\d+)(?=\n)|([\[\]()]))")  # pages open and close; boxes open and close
_CONTENT = re.compile(rb"^Content:$", re.M)
_INPUT = re.compile(rb"\nInput:(\d+):([^\n]*)")


class SyncTexUnreadable(Exception):
    """The SyncTeX file is missing, damaged or truncated."""


@dataclass(frozen=True)
class Box:
    """A rectangle in PDF points from the page's top-left; y is its top."""
    x: float
    y: float
    w: float
    h: float


@dataclass(frozen=True)
class Source:
    """A place in an input: `file` is project-relative with / for a project file, else the file name only."""
    file: str
    line: int
    kind: Literal["project", "generated", "outside"]


# A record is a plain tuple, read with these indexes: (kind, tag, line, page, depth: boxes open around it, x: left
# or the point, y: baseline or the point, w, ht, dp, children: a list for hboxes and vboxes else None, box). `box`
# is where in its page's records the hbox is: the record's own index for an hbox, else the innermost hbox around it.
# Plain tuples and an index, not objects pointing at each other [T, a dense 200-page build, 280 000 records]: a
# point's tuple holds no container, so the cycle collector stops tracking it, and a dropped build has no reference
# cycles and is freed at once. With objects, the collector's passes held later jumps up for 30 to 190 ms.
KIND, TAG, LINE, PAGE, DEPTH, X, Y, W, HT, DP, CHILDREN, BOX = range(12)
_Rec = tuple


def _is_box(r: _Rec) -> bool:
    return r[KIND] in _BOXES


def _contains(r: _Rec, x: float, y: float) -> bool:
    return min(r[X], r[X] + r[W]) <= x <= max(r[X], r[X] + r[W]) and r[Y] - r[HT] <= y <= r[Y] + r[DP]


def _distance(r: _Rec, x: float, y: float) -> float:
    if not _is_box(r):
        return ((r[X] - x) ** 2 + (r[Y] - y) ** 2) ** 0.5
    dx = max(min(r[X], r[X] + r[W]) - x, 0.0, x - max(r[X], r[X] + r[W]))
    dy = max(r[Y] - r[HT] - y, 0.0, y - r[Y] - r[DP])
    return (dx * dx + dy * dy) ** 0.5


def _start(r: _Rec) -> float:
    """Where the record starts: a kern's h is where it ends [T]."""
    return min(r[X], r[X] - r[W]) if r[KIND] == "k" else r[X]


def _rect(r: _Rec) -> Box:
    return Box(min(r[X], r[X] + r[W]), r[Y] - r[HT], abs(r[W]), r[HT] + r[DP])


def _real(path: str) -> str:
    return os.path.realpath(path).replace("\\", "/")


def map_input(raw: str, *, project_root: Path, link: Path | None, out_dir: Path | None) -> tuple[str, str]:
    """An `Input:` path as (project-relative path, "project"), or (file name, "generated") for a file in the
    build's output folder, or (file name, "outside"). A path through the build's link is the same path in the
    project; the link need not exist any more. With no output folder (`out_dir` None) nothing is generated."""
    path = raw.replace("\\", "/")
    if path[:8].lower() == "//?/unc/":
        path = "/" + path[7:]  # \\?\UNC\server\share is \\server\share
    path = path.removeprefix("//?/")
    if path.startswith("//") and not str(project_root).replace("\\", "/").startswith("//"):
        # A share path can't be in a project on a drive; resolving it would wait on the network [T: about 10 s].
        return path.rstrip("/").rsplit("/", 1)[-1], "outside"
    if link is not None and _ABSOLUTE.match(path):
        full, base = _real(path), _real(str(link)).rstrip("/") + "/"
        if full.lower().startswith(base.lower()):
            path = str(project_root).replace("\\", "/").rstrip("/") + "/" + full[len(base):]
    rel = project_relative_file(path, "", project_root)
    name = rel.rstrip("/").rsplit("/", 1)[-1]
    if not _ABSOLUTE.match(rel):
        return (name, "outside") if ".." in rel.split("/") else (rel, "project")
    in_out = out_dir is not None and _real(rel).lower().startswith(_real(str(out_dir)).rstrip("/").lower() + "/")
    return name, "generated" if in_out else "outside"


def _numbers(pre: dict[bytes, int]) -> tuple[float, float, float]:
    """(unit, x offset, y offset) in PDF points from the preamble's values. ValueError when not positive."""
    if pre[b"Unit"] <= 0 or pre[b"Magnification"] <= 0:
        raise ValueError("a unit or magnification that is not positive")
    return (pre[b"Unit"] * pre[b"Magnification"] / 1000 / SP_PER_BP, pre[b"X Offset"] * pre[b"Unit"] / SP_PER_BP,
            pre[b"Y Offset"] * pre[b"Unit"] / SP_PER_BP)


@dataclass
class _Index:
    """What `_index` finds: the Input table (tag to path as written), the content, the page spans in
    file order (page, start, end), and for each (tag, line) the pages that have a record of it."""
    inputs: dict[int, str]
    content: bytes
    scale: tuple[float, float, float]
    spans: list[tuple[int, int, int]]
    pages_of: dict[tuple[int, int], list[int]]


def _index(data: bytes) -> _Index:
    """Check the whole file and index it without building its records: every record line must match the format,
    boxes must nest and pages must close. ValueError when damaged or truncated. The checks run as regular
    expressions over the whole text: on a dense 200-page file (283 000 records) this takes about 0.4 s where a
    record by record parse took 2.1 s [T]. Each page's records are built when a jump first needs them
    (SyncTex._page), in about 6 ms."""
    if b"\r" in data:
        data = data.replace(b"\r\n", b"\n")
    if not data.startswith(b"SyncTeX Version:"):
        raise ValueError("not a SyncTeX file")
    head = _CONTENT.search(data)
    post = -1 if head is None else data.find(b"\nPostamble:", head.end())
    if post < 0:
        raise ValueError("truncated")
    pre = {b"Unit": DEFAULT_UNIT, b"Magnification": DEFAULT_MAGNIFICATION,
           b"X Offset": DEFAULT_OFFSET, b"Y Offset": DEFAULT_OFFSET}
    for line in data[:head.start()].split(b"\n")[1:]:
        key, _, value = line.partition(b":")
        if key in pre:
            pre[key] = int(value)
    scale = _numbers(pre)
    inputs = {int(tag): path.decode("utf-8", errors="replace") for tag, path in _INPUT.findall(data, 0, post)}
    content = data[head.end():post + 1]  # each line after its "\n", the last one's "\n" included
    spans: list[tuple[int, int, int]] = []
    stack: list[bytes] = []
    page, start, gap = None, 0, 0  # the open page, where its records start, where the text between pages starts
    for m in _STRUCTURE.finditer(content):
        c = m[1] or m[3]
        if c == b"{":
            if page is not None:
                raise ValueError("a page inside a page")
            if _ANY_RECORD.search(content, gap, m.start()):
                raise ValueError("a record outside a page")
            page, start = int(m[2]), m.end()
        elif c == b"}":
            if page is None or stack:
                raise ValueError("a page closed with boxes open")
            spans.append((page, start, m.start()))
            page, gap = None, m.end()
        elif page is None:
            raise ValueError("a box outside a page")
        elif c == b"[" or c == b"(":
            stack.append(c)
        elif not stack or stack.pop() != (b"[" if c == b"]" else b"("):
            raise ValueError("a box closed that was not open")
    if page is not None:
        raise ValueError("truncated")
    if _ANY_RECORD.search(content, gap):
        raise ValueError("a record outside a page")
    pages_of: dict[tuple[int, int], list[int]] = {}
    for page, start, end in spans:
        keys = set(_KEYS.findall(content, start, end + 1))  # the span's last line with its "\n"
        if b"" in keys:
            raise ValueError(f"a damaged record on page {page}")
        for key in keys:
            tag, line = key.split(b",")
            pages_of.setdefault((int(tag), int(line)), []).append(page)
    return _Index(inputs, content, scale, spans, pages_of)


def _parse_span(content: bytes, start: int, end: int, page: int, scale: tuple[float, float, float],
                last_v: Callable[[], int], recs: list[_Rec]) -> int | None:
    """Add the records of one page span (checked by `_index`) to `recs`, the page's; the last v written in it.
    `last_v()` gives the v before the span, for a first record whose v is `=` (the same as the record before)."""
    unit, x_off, y_off = scale
    fullmatch = _RECORD.fullmatch
    kinds = _KINDS
    stack: list[_Rec] = []  # the open boxes
    hboxes: list[int | None] = []  # the innermost hbox around each open box
    hbox: int | None = None  # the innermost open hbox, as its index in recs
    children: list[_Rec] | None = None  # the innermost open box's
    v_now: int | None = None
    for line in content[start:end].split(b"\n"):
        if not line:
            continue
        kind = kinds.get(line[0])
        if kind is not None:
            tag, num, h, v, w, ht, dp = fullmatch(line, 1).groups()
            if v == b"=":
                v_now = last_v() if v_now is None else v_now
            else:
                v_now = int(v)
            opens = kind == "(" or kind == "["
            own = [] if opens else None
            if kind == "(":
                hboxes.append(hbox)
                hbox = len(recs)  # this record's index
            elif opens:
                hboxes.append(hbox)
            rec = (kind, int(tag), int(num), page, len(stack), int(h) * unit + x_off, v_now * unit + y_off,
                   0.0 if w is None else int(w) * unit, 0.0 if dp is None else int(ht) * unit,
                   0.0 if dp is None else int(dp) * unit, own, hbox)
            if children is not None:
                children.append(rec)
            recs.append(rec)
            if opens:
                children = own
                stack.append(rec)
        elif line[0] == 0x5D or line[0] == 0x29:  # ] or )
            stack.pop()
            hbox = hboxes.pop()
            children = stack[-1][CHILDREN] if stack else None
        # Other lines ("!" byte counts, forms, Input) say nothing about places.
    return v_now


class _Pages(Mapping):
    """The records of each page, by page number, built when first asked for."""

    def __init__(self, st: "SyncTex"):
        self._st = st

    def __getitem__(self, page: int) -> list[_Rec]:
        if page not in self._st._spans_of:
            raise KeyError(page)
        return self._st._page(page)[0]

    def __iter__(self):
        return iter(self._st._spans_of)

    def __len__(self) -> int:
        return len(self._st._spans_of)


class SyncTex:
    """One build's SyncTeX data, its inputs mapped to project files once. Its pages' records are built on the
    first jump that needs them and then kept; safe across threads (the routes share one SyncTex)."""

    def __init__(self, inputs: dict[int, tuple[str, str]], index: _Index):
        self._inputs = inputs
        self._index = index
        self._spans_of: dict[int, list[int]] = {}  # page number to its spans (one, unless the file repeats it)
        for i, (page, _, _) in enumerate(index.spans):
            self._spans_of.setdefault(page, []).append(i)
        self._built: dict[int, tuple[list[_Rec], dict[tuple[int, int], list[_Rec]]]] = {}
        self._end_v: dict[int, int | None] = {}  # by span: the last v written in it
        self._lock = threading.RLock()

    @property
    def _pages(self) -> _Pages:
        return _Pages(self)  # made on each use: a SyncTex holding one would be a reference cycle

    @classmethod
    def load(cls, path: Path, *, project_root: Path, link: Path | None, out_dir: Path | None) -> "SyncTex":
        """Read and check `path`. SyncTexUnreadable for a missing, damaged or truncated file."""
        try:
            with gzip.open(path, "rb") as f:
                data = f.read()
            index = _index(data)
        # gzip.BadGzipFile is an OSError; a number too large for a float is an OverflowError (an ArithmeticError).
        except (OSError, EOFError, zlib.error, ValueError, ArithmeticError) as e:
            raise SyncTexUnreadable(f"The SyncTeX file can't be read: {e}") from e
        inputs = {tag: map_input(raw, project_root=project_root, link=link, out_dir=out_dir)
                  for tag, raw in index.inputs.items()}
        return cls(inputs, index)

    def _v_before(self, span: int) -> int:
        """The last v written before a span (0 before the first)."""
        # Build the earlier spans in order, so each finds the one before it already built: building them from
        # the back would recurse once per page, and a crafted file of many "=" pages would exhaust the stack.
        for i in range(span):
            if i not in self._end_v:
                self._page(self._index.spans[i][0])
        for i in range(span - 1, -1, -1):
            if self._end_v[i] is not None:
                return self._end_v[i]
        return 0

    def _page(self, page: int) -> tuple[list[_Rec], dict[tuple[int, int], list[_Rec]]]:
        """A page's records, and those inside an hbox (or that are one) by (tag, line)."""
        built = self._built.get(page)
        if built is not None:
            return built
        with self._lock:
            if page in self._built:
                return self._built[page]
            recs: list[_Rec] = []
            for i in self._spans_of.get(page, ()):
                _, start, end = self._index.spans[i]
                self._end_v[i] = _parse_span(self._index.content, start, end, page, self._index.scale,
                                             lambda i=i: self._v_before(i), recs)
            by_line: dict[tuple[int, int], list[_Rec]] = {}
            for r in recs:
                if r[BOX] is not None:
                    by_line.setdefault((r[TAG], r[LINE]), []).append(r)
            self._built[page] = recs, by_line
            return recs, by_line

    def _source(self, rec: _Rec) -> Source | None:
        if rec[TAG] not in self._inputs:
            return None
        file, kind = self._inputs[rec[TAG]]
        return Source(file, rec[LINE], kind)

    def reverse(self, page: int, x: float, y: float) -> Source | None:
        """The source under a point of a page: the innermost hbox containing the point, or else the nearest hbox,
        then its last child starting at or left of the point, else its first child. A line's hbox, the `x` record
        at a line's start and the kern closing a paragraph carry the line that ended the paragraph, not that of the
        text [T]; skipping `x` records and taking the child to the left gives the tool's answer on every point
        of a text line of the fixture [T]. In a line with glue, only glue and boxes are used: LuaTeX gives its
        font kerns and math records a place far from the words (the \\include that ended the page) [T]. A line
        without glue keeps its kerns: XeTeX writes the spaces between words as kerns [T]. A point off text (a
        margin, the space below the last line) takes the nearest line's hbox, where `synctex edit` gives answers
        such as the \\documentclass line [T]."""
        recs = self._pages.get(page)
        if not recs:
            return None
        hboxes = [r for r in recs if r[KIND] == "("]
        if not hboxes:
            return self._source(min(recs, key=lambda r: _distance(r, x, y)))
        inside = [r for r in hboxes if _contains(r, x, y)]
        if inside:
            box = max(reversed(inside), key=lambda r: r[DEPTH])  # the last of the deepest
        else:
            box = min(hboxes, key=lambda r: (_distance(r, x, y), -r[DEPTH]))
        children = [r for r in box[CHILDREN] if r[KIND] != "x"] or box[CHILDREN]
        if any(r[KIND] == "g" for r in children):
            children = [r for r in children if r[KIND] == "g" or _is_box(r)]
        if children:
            left = [r for r in children if _start(r) <= x]
            box = left[-1] if left else min(children, key=_start)
        return self._source(box)

    def forward(self, file: str, line: int) -> tuple[int, list[Box]] | None:
        """The page and boxes of a project file's line (any case), or of the next line that has some, at most
        FOLLOWING_LINES on. The lowest page wins; the boxes are the hboxes around that line's records there. A line's
        hboxes and `x` records count only when it has no others: they carry the line that ended the paragraph [T],
        so a blank line after a paragraph would otherwise take every line of it; it takes the closing glue's."""
        want = file.replace("\\", "/").lower()
        tags = [t for t, (p, kind) in self._inputs.items() if kind == "project" and p.lower() == want]
        for n in range(line, line + FOLLOWING_LINES + 1):
            first = None  # the lowest page with a record of the line, kept in case none has others
            for page in sorted({p for t in tags for p in self._index.pages_of.get((t, n), ())}):
                all_recs, by_line = self._page(page)
                recs = [r for t in tags for r in by_line.get((t, n), ())]
                others = [r for r in recs if r[KIND] not in "(x"]
                if others:
                    return page, list(dict.fromkeys(_rect(all_recs[r[BOX]]) for r in others))
                if recs and first is None:
                    first = page, [_rect(all_recs[r[BOX]]) for r in recs]
            if first is not None:
                return first[0], list(dict.fromkeys(first[1]))
        return None


class SyncTexCache:
    """The parsed SyncTeX data of one build per project (spec 5.2: the newest, the only one whose preview is
    kept), for the CACHE_PROJECTS projects jumped in last. Loading another build of a project replaces the one
    held for it. Safe across threads: routes run in the thread pool. A load runs outside the lock, so one slow
    parse does not hold up the jumps of other builds; two threads that miss at once may both parse, and the
    result stored last is kept."""

    def __init__(self, size: int = CACHE_PROJECTS):
        self._size = size
        self._lock = threading.Lock()
        self._items: OrderedDict[Hashable, tuple[Hashable, SyncTex]] = OrderedDict()

    def get(self, project: Hashable, build: Hashable, load: Callable[[], SyncTex]) -> SyncTex:
        """The value held for `build` of `project`, else `load()`, held in place of the project's other build
        unless it raises."""
        with self._lock:
            held = self._items.get(project)
            if held is not None and held[0] == build:
                self._items.move_to_end(project)
                return held[1]
        value = load()
        with self._lock:
            self._items[project] = (build, value)
            self._items.move_to_end(project)
            while len(self._items) > self._size:
                self._items.popitem(last=False)
        return value

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)
