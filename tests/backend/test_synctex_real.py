"""SyncTex on real builds (spec 6): checked against MiKTeX's own `synctex` tool, its path mapping on non-ANSI
project folders, and its speed on 200 pages. Builds run in pytest's tmp_path with the installer off."""
import gzip
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from studio.build.command import ENGINES
from studio.build.store import synctex_path_for
from studio.build.synctex import CHILDREN, DEPTH, KIND, LINE, TAG, W, X, Box, SyncTex, _contains, map_input
from studio.tex.invoke import clean_env, run_tool

from test_build_integration import build, mgr, project_with  # noqa: F401 (fixtures)

pytestmark = pytest.mark.tex

GRID_PT = 12
PAGE_W_PT, PAGE_H_PT = 612, 792  # US letter, article's default
TOOL_TIMEOUT_S = 30
TOOL_THREADS = 8  # the tool takes about 0.5 s a call
_INPUT = re.compile(r"^Input:(\d+):(.*)$", re.M)
_TEXT_RECORDS = "gkx$r"  # what a line of text holds besides boxes

# A paragraph that wraps over several justified lines, written over several source lines, with inline math and
# boxes nested in a line; display math and another paragraph in the included chapter.
SHARED = ("Shared text opens a paragraph long enough to wrap over several lines of the page, so that jumps\n"
          "are checked on lines in the middle of a justified paragraph and not only on lines of their own.\n"
          "It has inline math such as $a^2 + b^2 = c^2$ and $\\int_0^1 x\\,dx = \\frac{1}{2}$ in the running\n"
          "text, and a nested box, \\fbox{a framed \\mbox{inner box} here}, between ordinary words that carry\n"
          "on for a while longer so that the paragraph needs one more line at its end.\n"
          "\n"
          "A second paragraph, short.\n")
ONE = ("Chapter one has a paragraph of its own that is long enough to wrap over more than one line, with\n"
       "words enough to make the second line of the paragraph reach well across the page width.\n"
       "\\[ E = mc^2 \\]\n"
       "After the display the paragraph carries on with $x + y$ and ends here.\n")


def _tool(*args: str) -> str:
    # One call in about a thousand, with eight running at once, hung with no output [T]: it is tried once more.
    for _ in range(2):
        r = run_tool(["synctex", "--miktex-disable-installer", *args], TOOL_TIMEOUT_S, clean_env())
        if not r.timed_out:
            break
    assert not r.timed_out and r.returncode == 0, r.output
    return r.output


def tool_edit(pdf: Path, page: int, x: float, y: float) -> list[tuple[str, int]]:
    """`synctex edit`'s answers for a point: (Input as written, line). It gives two when the point lies between
    two records of different lines, the one on the left first."""
    out = _tool("edit", "-o", f"{page}:{x}:{y}:{pdf}")
    return [(i, int(n)) for i, n in re.findall(r"^Input:(.*?)\r?\n^Line:(-?\d+)", out, re.M)]


def tool_view(pdf: Path, raw_input: str, line: int) -> list[tuple[int, Box]]:
    """`synctex view`'s answers for a source line: (page, box) in PDF points from the page's top-left."""
    out = _tool("view", "-i", f"{line}:0:{raw_input}", "-o", str(pdf))
    found = []
    for block in out.split("Output:")[1:]:
        f = dict(re.findall(r"^(\w+):(.*?)\r?$", block, re.M))
        h, v, w, ht = (float(f[k]) for k in ("h", "v", "W", "H"))
        found.append((int(f["Page"]), Box(h, v - ht, w, ht)))
    return found


def overlaps(a: Box, b: Box) -> bool:
    # Touching counts: the tool gives a box of height 0 for some lines (a rule, an empty line).
    return a.x <= b.x + b.w and b.x <= a.x + a.w and a.y <= b.y + b.h and b.y <= a.y + a.h


def raw_inputs(path: Path) -> dict[int, str]:
    """The Input paths of a SyncTeX file as written, by tag."""
    text = gzip.decompress(path.read_bytes()).decode("utf-8", "replace")
    return {int(t): p.rstrip("\r") for t, p in _INPUT.findall(text)}


def stored(row, paths, project: Path):
    """The stored preview, its SyncTeX file, and the keywords SyncTex.load takes for this build."""
    pdf = Path(row.pdf_preview_path)
    kw = dict(project_root=project, link=None if paths.links is None else paths.links / row.project_id,
              out_dir=row.out_dir)
    return pdf, synctex_path_for(pdf), kw


def on_text(st: SyncTex, page: int, x: float, y: float) -> bool:
    """Whether the point lies inside the hbox of a line of text (one that holds glue, kerns, glyphs or math)."""
    return any(r[KIND] == "(" and _contains(r, x, y) and any(c[KIND] in _TEXT_RECORDS for c in r[CHILDREN])
               for r in st._pages[page])


def words_of_line(st: SyncTex, page: int, x: float, y: float) -> set[tuple[str, int]]:
    """The (file, line) of the spaces between words on the text line under the point: its glue, or its kerns where
    it has no glue (XeTeX), in nested boxes too, but not the glue or kern closing the line at its right edge."""
    line = min((r for r in st._pages[page] if r[KIND] == "(" and _contains(r, x, y)), key=lambda r: r[DEPTH])
    recs, todo = [], list(line[CHILDREN])
    while todo:
        r = todo.pop()
        recs.append(r)
        todo.extend(r[CHILDREN] or ())
    kind = "g" if any(r[KIND] == "g" for r in recs) else "k"
    right = line[X] + line[W] - 1e-3
    return {(st._inputs[r[TAG]][0], r[LINE]) for r in recs if r[KIND] == kind and r[X] < right}


@pytest.mark.parametrize("engine", ENGINES)
def test_parser_agrees_with_the_tool(build, project_with, engine, paths):
    project = project_with(root="src/main.tex", include=True, bib="bibtex", body="\\input{shared}",
                           files={"shared.tex": SHARED, "chapters/one.tex": ONE})
    row, ps = build(project, engine=engine)
    assert row.status == "succeeded", (row.status, [(p.category, p.message) for p in ps])
    pdf, path, kw = stored(row, paths, project)
    st = SyncTex.load(path, **kw)

    # Reverse: every grid point on a line of text.
    points = [(page, x, y) for page in sorted(st._pages)
              for x in range(0, PAGE_W_PT + 1, GRID_PT) for y in range(0, PAGE_H_PT + 1, GRID_PT)]
    text_points = [p for p in points if on_text(st, *p)]
    with ThreadPoolExecutor(TOOL_THREADS) as pool:
        answers = list(pool.map(lambda p: tool_edit(pdf, *p), text_points))
    # The tool gives two answers for a point between records of two lines: the parser must give one of them. Where
    # the tool names no line whose words are on the clicked line (a file and line built from the line box's tag and
    # its children's lines, LuaTeX's tags on kerns and closing glue, the blank line that ended the paragraph [T]),
    # the parser must name one that is; such points are listed, not failed.
    compared, two, allowed, differ = 0, 0, [], []
    for (page, x, y), answer in zip(text_points, answers):
        theirs = [(*map_input(raw, **kw), line) for raw, line in answer]
        if not any(kind == "project" for _, kind, _ in theirs):
            continue
        compared += 1
        two += len(set(theirs)) > 1
        mine = st.reverse(page, x, y)
        if mine is not None and (mine.file, mine.kind, mine.line) in theirs:
            continue
        words = words_of_line(st, page, x, y)
        if mine is not None and (mine.file, mine.line) in words and not {(f, n) for f, _, n in theirs} & words:
            allowed.append(((page, x, y), theirs, mine))
        else:
            differ.append(((page, x, y), theirs, mine))
    print(f"\n[{engine}] reverse: {len(points)} grid points, {len(text_points)} on text, {compared} compared "
          f"(the tool answered a project file; {two} with two answers), {len(allowed)} where the tool names no "
          f"line of the clicked words, {len(differ)} differ")
    for kind, rows in (("tool off the line", allowed), ("differs", differ)):
        for d in rows:
            print(f"  {kind} at {d[0]}: tool {[(f, n) for f, _, n in d[1]]}, parser {d[2]}")

    # Forward: every line of every project file the build read that the tool answers. A blank line makes no text
    # (spec 6): for one that ends a paragraph the tool shows the next paragraph (pdfTeX, XeTeX) or the paragraph's
    # last line (LuaTeX) [T], the parser always the last line; a difference there is listed, not failed.
    queries = []
    for raw in raw_inputs(path).values():
        rel, kind = map_input(raw, **kw)
        if kind == "project":
            text = (project / rel).read_text(encoding="utf-8").splitlines()
            queries += [(raw, rel, n, not text[n - 1].strip()) for n in range(1, len(text) + 1)]
    with ThreadPoolExecutor(TOOL_THREADS) as pool:
        views = list(pool.map(lambda q: tool_view(pdf, q[0], q[2]), queries))
    tool_says, blank_differs, mine_differs = 0, [], []
    for (raw, rel, line, blank), theirs in zip(queries, views):
        if not theirs:
            continue
        tool_says += 1
        mine = st.forward(rel, line)
        page = min(p for p, _ in theirs)
        if mine is None or mine[0] != page or not any(
                overlaps(a, b) for a in mine[1] for p, b in theirs if p == page):
            (blank_differs if blank else mine_differs).append((rel, line, theirs, mine))
    print(f"[{engine}] forward: {tool_says} source lines the tool answers, {len(blank_differs)} blank lines differ, "
          f"{len(mine_differs)} lines with text differ")
    for kind, rows in (("blank line", blank_differs), ("differs", mine_differs)):
        for d in rows:
            print(f"  {kind} {d[0]}:{d[1]}: tool {d[2]}, parser {d[3]}")

    assert compared > 100, "too few points on text to say anything"
    assert tool_says > 10
    assert differ == [] and mine_differs == []


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("name", ["Réport", "日本"])
def test_a_non_ansi_project_maps_every_input_back(build, project_with, name, engine, paths):
    project = project_with(name=name, root="src/main.tex", include=True, bib="bibtex", body="\\input{shared}",
                           files={"shared.tex": "Shared text.\n"})
    row, ps = build(project, engine=engine)
    assert row.status == "succeeded", (row.status, [(p.category, p.message) for p in ps])
    _, path, kw = stored(row, paths, project)
    mapped = {map_input(raw, **kw) for raw in raw_inputs(path).values()}
    assert {f for f, kind in mapped if kind == "project"} == {"src/main.tex", "shared.tex", "chapters/one.tex"}, mapped
    assert ("article.cls", "outside") in mapped and ("main.bbl", "generated") in mapped, mapped
    assert {kind for _, kind in mapped} <= {"project", "generated", "outside"}
    st = SyncTex.load(path, **kw)
    assert st.forward("shared.tex", 1) is not None and st.forward("chapters/one.tex", 1) is not None


_WORDS = ("the of results method data model energy flow pressure boundary layer thesis chapter measured value "
          "between shows that which with error mesh time step solution analysis section figure table compared "
          "against reference equation given small large mean wall surface heat transfer rate velocity profile "
          "experiment sample test case limit order magnitude").split()


def thesis_text(paragraphs: int) -> str:
    """Body text as a thesis has it: full pages of justified paragraphs of 5 to 9 source lines (about 80
    characters each), some inline math, and a section every 8 paragraphs."""
    rng = random.Random(0)
    out = []
    for p in range(paragraphs):
        if p % 8 == 0:
            out.append(f"\\section{{Section {p // 8 + 1}}}")
        for n in range(rng.randint(5, 9)):
            words = " ".join(rng.choice(_WORDS) for _ in range(13))
            out.append(f"{words} $x_{{{n}}} + y$" if n == 2 else words)
        out.append("")
    return "\n".join(out) + "\n"


def test_jumps_are_fast_on_200_pages(build, project_with, paths, client):
    pages = thesis_text(1020)
    project = project_with(body="\\input{pages}", files={"pages.tex": pages})
    row, ps = build(project)
    assert row.status == "succeeded", (row.status, [(p.category, p.message) for p in ps])
    _, path, kw = stored(row, paths, project)

    t0 = time.perf_counter()
    st = SyncTex.load(path, **kw)
    first = st.reverse(100, 200, 140)
    first_s = time.perf_counter() - t0
    assert first is not None and first.kind == "project"
    n_pages = len(st._pages)
    assert n_pages >= 200

    rng = random.Random(0)
    n_lines = pages.count("\n")
    reverse_s, forward_s = [], []
    for _ in range(100):
        page, x, y = rng.randint(1, n_pages), rng.uniform(0, PAGE_W_PT), rng.uniform(0, PAGE_H_PT)
        t = time.perf_counter()
        assert st.reverse(page, x, y) is not None
        reverse_s.append(time.perf_counter() - t)
    for _ in range(100):
        line = rng.randint(1, n_lines)
        t = time.perf_counter()
        assert st.forward("pages.tex", line) is not None
        forward_s.append(time.perf_counter() - t)

    # The route end to end (database lookup, file checks, parse on the first jump), as the browser calls it.
    def jump(i):
        if i % 2:
            return client.post(f"/api/v1/builds/{row.id}/synctex/forward",
                               json={"file": "pages.tex", "line": rng.randint(1, n_lines)})
        return client.post(f"/api/v1/builds/{row.id}/synctex/reverse",
                           json={"page": rng.randint(1, n_pages), "x": 200, "y": rng.uniform(80, 700)})

    t0 = time.perf_counter()
    assert jump(0).status_code == 200
    route_first_s = time.perf_counter() - t0
    route_s = []
    for i in range(1, 101):
        t = time.perf_counter()
        assert jump(i).status_code == 200
        route_s.append(time.perf_counter() - t)

    reverse_p95, forward_p95, route_p95 = (sorted(s)[94] for s in (reverse_s, forward_s, route_s))
    size_mb = len(gzip.decompress(path.read_bytes())) / 2**20
    print(f"\n{n_pages} pages, {n_lines} source lines, SyncTeX text {size_mb:.1f} MB: parser first load + reverse "
          f"{first_s * 1000:.0f} ms; reverse p95 {reverse_p95 * 1000:.2f} ms, max {max(reverse_s) * 1000:.2f} ms, "
          f"mean {sum(reverse_s) * 10:.3f} ms; "
          f"forward p95 {forward_p95 * 1000:.2f} ms, max {max(forward_s) * 1000:.2f} ms, "
          f"mean {sum(forward_s) * 10:.3f} ms; route first "
          f"{route_first_s * 1000:.0f} ms, later p95 {route_p95 * 1000:.1f} ms, max {max(route_s) * 1000:.1f} ms, "
          f"mean {sum(route_s) * 10:.1f} ms")
    assert first_s < 1.0 and route_first_s < 1.0
    # One slow jump in a hundred is most likely the machine, not the code (a full release check once measured
    # 655 ms with a mean of 11 ms), so all three are held to 50 ms at the 95th percentile, and their max is printed.
    assert reverse_p95 < 0.05 and forward_p95 < 0.05 and route_p95 < 0.05
