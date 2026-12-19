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
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from studio.build.manager import project_relative_file

SP_PER_BP = 65781.76  # scaled points per PDF point (65536 * 72.27 / 72), as synctex_parser.c divides by
DEFAULT_UNIT = 8192  # synctex_parser.c's values when the preamble gives none
DEFAULT_MAGNIFICATION = 1000
DEFAULT_OFFSET = 578  # TeX's 1 in origin, in units of 8192 sp
FOLLOWING_LINES = 5  # how many lines on forward looks for a line that made something in the PDF
CACHE_BUILDS = 8  # parsed builds kept in memory (SyncTexCache)
_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:/|/)")
_RECORD = re.compile(rb"(\d+),(\d+)(?:,-?\d+)?:(-?\d+),(-?\d+|=)(?::(-?\d+)(?:,(-?\d+),(-?\d+))?)?")
_BOXES = "[(hv"
_POINTS = "kg$xr"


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


@dataclass(slots=True, eq=False)
class _Rec:
    kind: str
    tag: int
    line: int
    page: int
    depth: int  # boxes open around the record
    x: float  # left, or the point
    y: float  # baseline, or the point
    w: float = 0.0
    ht: float = 0.0
    dp: float = 0.0
    children: list["_Rec"] | None = None  # for hboxes and vboxes
    box: "_Rec | None" = None  # the record itself for an hbox, else the innermost hbox around it

    def is_box(self) -> bool:
        return self.kind in _BOXES

    def contains(self, x: float, y: float) -> bool:
        return (min(self.x, self.x + self.w) <= x <= max(self.x, self.x + self.w)
                and self.y - self.ht <= y <= self.y + self.dp)

    def distance(self, x: float, y: float) -> float:
        if not self.is_box():
            return ((self.x - x) ** 2 + (self.y - y) ** 2) ** 0.5
        dx = max(min(self.x, self.x + self.w) - x, 0.0, x - max(self.x, self.x + self.w))
        dy = max(self.y - self.ht - y, 0.0, y - self.y - self.dp)
        return (dx * dx + dy * dy) ** 0.5

    def start(self) -> float:
        """Where the record starts: a kern's h is where it ends [T]."""
        return min(self.x, self.x - self.w) if self.kind == "k" else self.x

    def rect(self) -> Box:
        return Box(min(self.x, self.x + self.w), self.y - self.ht, abs(self.w), self.ht + self.dp)


def _real(path: str) -> str:
    return os.path.realpath(path).replace("\\", "/")


def map_input(raw: str, *, project_root: Path, link: Path | None, out_dir: Path) -> tuple[str, str]:
    """An `Input:` path as (project-relative path, "project"), or (file name, "generated") for a file in the
    build's output folder, or (file name, "outside"). A path through the build's link is the same path in the
    project; the link need not exist any more."""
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
    in_out = _real(rel).lower().startswith(_real(str(out_dir)).rstrip("/").lower() + "/")
    return name, "generated" if in_out else "outside"


def _parse(data: bytes) -> tuple[dict[int, str], dict[int, list[_Rec]]]:
    """The Input table (tag to path as written) and the records of each page. ValueError when damaged."""
    lines = data.split(b"\n")
    if not lines[0].startswith(b"SyncTeX Version:"):
        raise ValueError("not a SyncTeX file")
    inputs: dict[int, str] = {}
    pages: dict[int, list[_Rec]] = {}
    pre = {b"Unit": DEFAULT_UNIT, b"Magnification": DEFAULT_MAGNIFICATION,
           b"X Offset": DEFAULT_OFFSET, b"Y Offset": DEFAULT_OFFSET}
    unit = x_off = y_off = 0.0
    content = ended = False
    page: int | None = None
    stack: list[_Rec] = []
    last_v = 0
    for line in lines[1:]:
        line = line.rstrip(b"\r")
        if line.startswith(b"Input:"):
            _, tag, path = line.split(b":", 2)
            inputs[int(tag)] = path.decode("utf-8", errors="replace")
        elif not content:
            key, _, value = line.partition(b":")
            if key in pre:
                pre[key] = int(value)
            elif line == b"Content:":
                content = True
                if pre[b"Unit"] <= 0 or pre[b"Magnification"] <= 0:
                    raise ValueError("a unit or magnification that is not positive")
                unit = pre[b"Unit"] * pre[b"Magnification"] / 1000 / SP_PER_BP
                x_off = pre[b"X Offset"] * pre[b"Unit"] / SP_PER_BP
                y_off = pre[b"Y Offset"] * pre[b"Unit"] / SP_PER_BP
        elif line.startswith(b"Postamble:"):
            ended = True
            break
        elif not line:
            continue
        elif line[:1] == b"{":
            if page is not None:
                raise ValueError("a page inside a page")
            page = int(line[1:])
            pages.setdefault(page, [])
        elif line[:1] == b"}":
            if page is None or stack:
                raise ValueError("a page closed with boxes open")
            page = None
        elif line[:1] in (b"]", b")"):
            if not stack or stack[-1].kind != ("[" if line[:1] == b"]" else "("):
                raise ValueError("a box closed that was not open")
            stack.pop()
        elif (kind := chr(line[0])) in _BOXES or kind in _POINTS:
            m = _RECORD.fullmatch(line, 1)
            if m is None or page is None or (kind in _BOXES and m[7] is None):
                raise ValueError(f"a damaged record: {line[:40]!r}")
            v = last_v if m[4] == b"=" else int(m[4])
            last_v = v
            rec = _Rec(kind, int(m[1]), int(m[2]), page, len(stack), int(m[3]) * unit + x_off, v * unit + y_off)
            if m[5] is not None:
                rec.w = int(m[5]) * unit
            if m[7] is not None:
                rec.ht, rec.dp = int(m[6]) * unit, int(m[7]) * unit
            hbox = next((r for r in reversed(stack) if r.kind == "("), None)
            rec.box = rec if kind == "(" else hbox
            if stack:
                stack[-1].children.append(rec)
            pages[page].append(rec)
            if kind in "[(":
                rec.children = []
                stack.append(rec)
        # Other lines ("!" byte counts, forms) say nothing about places.
    if not ended or page is not None:
        raise ValueError("truncated")
    return inputs, pages


class SyncTex:
    """One build's SyncTeX data, its inputs mapped to project files once."""

    def __init__(self, inputs: dict[int, tuple[str, str]], pages: dict[int, list[_Rec]]):
        self._inputs = inputs
        self._pages = pages
        self._by_line: dict[tuple[int, int], list[_Rec]] = {}
        for recs in pages.values():
            for r in recs:
                if r.box is not None:
                    self._by_line.setdefault((r.tag, r.line), []).append(r)

    @classmethod
    def load(cls, path: Path, *, project_root: Path, link: Path | None, out_dir: Path) -> "SyncTex":
        """Parse `path`. SyncTexUnreadable for a missing, damaged or truncated file."""
        try:
            with gzip.open(path, "rb") as f:
                data = f.read()
            raw_inputs, pages = _parse(data)
        except (OSError, EOFError, zlib.error, ValueError) as e:  # gzip.BadGzipFile is an OSError
            raise SyncTexUnreadable(f"The SyncTeX file can't be read: {e}") from e
        inputs = {tag: map_input(raw, project_root=project_root, link=link, out_dir=out_dir)
                  for tag, raw in raw_inputs.items()}
        return cls(inputs, pages)

    def _source(self, rec: _Rec) -> Source | None:
        if rec.tag not in self._inputs:
            return None
        file, kind = self._inputs[rec.tag]
        return Source(file, rec.line, kind)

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
        hboxes = [r for r in recs if r.kind == "("]
        if not hboxes:
            return self._source(min(recs, key=lambda r: r.distance(x, y)))
        inside = [r for r in hboxes if r.contains(x, y)]
        if inside:
            box = max(reversed(inside), key=lambda r: r.depth)  # the last of the deepest
        else:
            box = min(hboxes, key=lambda r: (r.distance(x, y), -r.depth))
        children = [r for r in box.children if r.kind != "x"] or box.children
        if any(r.kind == "g" for r in children):
            children = [r for r in children if r.kind == "g" or r.is_box()]
        if children:
            left = [r for r in children if r.start() <= x]
            box = left[-1] if left else min(children, key=lambda r: r.start())
        return self._source(box)

    def forward(self, file: str, line: int) -> tuple[int, list[Box]] | None:
        """The page and boxes of a project file's line (any case), or of the next line that has some, at most
        FOLLOWING_LINES on. The lowest page wins; the boxes are the hboxes around that line's records there. A line's
        hboxes and `x` records count only when it has no others: they carry the line that ended the paragraph [T],
        so a blank line after a paragraph would otherwise take every line of it; it takes the closing glue's."""
        want = file.replace("\\", "/").lower()
        tags = [t for t, (p, kind) in self._inputs.items() if kind == "project" and p.lower() == want]
        for n in range(line, line + FOLLOWING_LINES + 1):
            recs = [r for t in tags for r in self._by_line.get((t, n), ())]
            recs = [r for r in recs if r.kind not in "(x"] or recs
            if recs:
                first = min(r.page for r in recs)
                return first, list(dict.fromkeys(r.box.rect() for r in recs if r.page == first))
        return None


class SyncTexCache:
    """The parsed SyncTeX data of the CACHE_BUILDS builds used last, by key (a build id). Safe across threads:
    routes run in the thread pool. A load runs outside the lock, so one slow parse does not hold up the jumps
    of other builds; two threads that miss the same key at once may both parse it, and one result is kept."""

    def __init__(self, size: int = CACHE_BUILDS):
        self._size = size
        self._lock = threading.Lock()
        self._items: OrderedDict[Hashable, SyncTex] = OrderedDict()

    def get(self, key: Hashable, load: Callable[[], SyncTex]) -> SyncTex:
        """The held value for `key`, else `load()`, held unless it raises."""
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key]
        value = load()
        with self._lock:
            self._items[key] = value
            self._items.move_to_end(key)
            while len(self._items) > self._size:
                self._items.popitem(last=False)
        return value

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)
