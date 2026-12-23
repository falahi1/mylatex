"""Real builds before and after a move with its path updates, and the lookup rules the updates rest on (spec 5.3).

The installer is off in every command (build_command). Everything runs in pytest's tmp_path."""
import time
import zlib
from pathlib import Path

import pytest

from studio.build.manager import BuildManager
from studio.build.outputs import output_dir_for
from studio.build.store import get_build, get_problems
from studio.db import connect
from studio.files.move import Item, apply_move, plan_move
from studio.files.pathguard import path_mover
from studio.projects.profiles import list_main_files
from studio.projects.registry import open_project

pytestmark = pytest.mark.tex

ENGINES = ("pdflatex", "xelatex", "lualatex")
TERMINAL = {"succeeded", "succeeded_with_warnings", "failed", "cancelled", "timed_out"}
BIB = "@book{k, author={A B}, title={T}, publisher={P}, year={2020}}\n"


class Hub:
    def publish(self, type, payload):
        pass


def png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return len(data).to_bytes(4) + kind + data + zlib.crc32(kind + data).to_bytes(4)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", (1).to_bytes(4) * 2 + bytes([8, 0, 0, 0, 0]))
            + chunk(b"IDAT", zlib.compress(b"\0\0")) + chunk(b"IEND", b""))


def pdf() -> bytes:
    """One empty page, 20 by 20 points."""
    out, starts = b"%PDF-1.4\n", []
    for n, body in enumerate((b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                              b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 20 20]/Resources<<>>/Contents 4 0 R>>",
                              b"<</Length 0>>stream\n\nendstream"), 1):
        starts.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (n, body)
    table = b"".join(b"%010d 00000 n \n" % start for start in starts)
    return (out + b"xref\n0 5\n0000000000 65535 f \n" + table
            + b"trailer<</Size 5/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % len(out))


def doc(body: str, preamble: str = "") -> str:
    return f"\\documentclass{{article}}\n{preamble}\\begin{{document}}\n{body}\n\\end{{document}}\n"


@pytest.fixture
def mgr(paths):
    m = BuildManager(paths, Hub())  # the real runner and the real require_tex
    m.start()
    yield m
    m.stop()


@pytest.fixture
def make(conn, paths, tmp_path):
    def go(files: dict[str, str | bytes]):
        folder = tmp_path / "thesis"
        for rel, data in files.items():
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (folder / rel).write_bytes(data if isinstance(data, bytes) else data.encode())
        return open_project(conn, paths, folder)
    return go


class Built:
    """A finished build: the project files it read (from its .fls), its log and its PDF."""

    def __init__(self, conn, mgr, project, root: str, engine: str) -> None:
        build = mgr.request_build(project.id, root, engine)
        end = time.monotonic() + 240
        while (row := get_build(conn, build)).status not in TERMINAL:
            if time.monotonic() > end:
                mgr.cancel(build)
                raise AssertionError("the build took too long")
            time.sleep(0.1)
        problems = [(p.severity, p.category, p.file, p.line, p.message) for p in get_problems(conn, build)]
        if missing := [p for p in problems if p[1] == "missing_package"]:
            pytest.skip(f"a package is not installed: {missing}")
        main = next(m for m in list_main_files(conn, project.id) if m.rel_path == root)
        out = output_dir_for(mgr.paths.output_root, project.output_slug, root, main.last_profile_id)
        self.status, self.problems = row.status, problems
        self.log = (out / f"{Path(root).stem}.log").read_text(encoding="utf-8", errors="replace")
        self.pdf = out / f"{Path(root).stem}.pdf"
        self.inputs = {r[0] for r in conn.execute("SELECT rel_path FROM build_inputs WHERE build_id = ?", (build,))}


@pytest.fixture
def compile_(conn, mgr):
    def go(project, root: str = "main.tex", engine: str = "pdflatex") -> Built:
        built = Built(conn, mgr, project, root, engine)
        assert (built.status, built.problems) == ("succeeded", []), built.problems
        return built
    return go


@pytest.fixture
def move_all(conn, paths):
    def go(project, *items: tuple[str, str]) -> None:
        plan = plan_move(conn, paths, project, [Item(*i) for i in items], {})
        assert not plan.clashes and not plan.blocked and not plan.paths.unfixable
        apply_move(conn, paths, project, plan, True)
    return go


# ---- Move and update, then build again ----------------------------------------------------------

@pytest.mark.parametrize("engine", ENGINES)
def test_moved_chapters_and_images_build_again(compile_, make, move_all, engine):
    project = make({
        "main.tex": doc("\\include{one}\n\\input{two}\n\\includegraphics{photo}\n\\cite{k}\n"
                        "\\bibliographystyle{plain}\n\\bibliography{refs}",
                        "\\usepackage{graphicx}\n\\graphicspath{{images/}}\n"),
        "one.tex": "\\typeout{CHAPTER ONE}One \\includegraphics{plot}\n",
        "two.tex": "\\typeout{CHAPTER TWO}Two \\includegraphics{images/drawing.pdf}\n",
        "images/plot.png": png(), "images/drawing.pdf": pdf(), "photo.png": png(), "refs.bib": BIB,
        "chapters/notes.txt": "", "media/notes.txt": ""})
    first = compile_(project, engine=engine)
    assert {"main.tex", "one.tex", "two.tex", "images/plot.png", "images/drawing.pdf", "photo.png"} <= first.inputs
    chapters = [("one.tex", "chapters/one.tex"), ("two.tex", "chapters/two.tex")]
    media = [("images", "media/images"), ("photo.png", "media/photo.png")]
    move_all(project, *chapters)
    move_all(project, *media)
    again = compile_(project, engine=engine)
    assert again.inputs == set(map(path_mover(chapters + media), first.inputs))
    assert "CHAPTER ONE" in again.log and "CHAPTER TWO" in again.log


@pytest.mark.parametrize("engine", ENGINES)
def test_moved_main_file_builds_again_with_biber(compile_, make, move_all, engine):
    project = make({
        "main.tex": doc("\\include{ch/one}\n\\input{two}\n\\cite{k}\n\\printbibliography",
                        "\\usepackage[backend=biber]{biblatex}\n\\addbibresource{refs.bib}\n"),
        "ch/one.tex": "\\typeout{CHAPTER ONE}One\n", "two.tex": "\\typeout{CHAPTER TWO}Two\n", "refs.bib": BIB,
        "src/notes.txt": ""})
    first = compile_(project, engine=engine)
    move_all(project, ("main.tex", "src/main.tex"))
    text = (Path(project.path) / "src/main.tex").read_text()
    assert "\\addbibresource{../refs.bib}" in text
    again = compile_(project, "src/main.tex", engine)  # an undefined citation would be a problem
    assert again.inputs == set(map(path_mover([("main.tex", "src/main.tex")]), first.inputs))
    assert "CHAPTER ONE" in again.log and "CHAPTER TWO" in again.log


def test_includeonly_and_include_move_together(compile_, make, move_all):
    r"""LaTeX compares the two texts: if only one were updated, the chapter would silently be left out."""
    def chapter(word: str) -> str:
        return f"\\texttt{{{word}}}\n"
    project = make({
        "main.tex": doc("\\include{one}\n\\include{two}",
                        "\\pdfcompresslevel=0 \\pdfobjcompresslevel=0\n\\includeonly{one}\n"),
        "one.tex": chapter("ZEBRA"), "two.tex": chapter("GIRAFFE"), "chapters/notes.txt": ""})
    first = compile_(project)
    assert b"ZEBRA" in first.pdf.read_bytes() and b"GIRAFFE" not in first.pdf.read_bytes()
    move_all(project, ("one.tex", "chapters/one.tex"), ("two.tex", "chapters/two.tex"))
    text = (Path(project.path) / "main.tex").read_text()
    assert "\\includeonly{chapters/one}" in text and "\\include{chapters/one}" in text
    again = compile_(project)
    assert b"ZEBRA" in again.pdf.read_bytes() and b"GIRAFFE" not in again.pdf.read_bytes()


# ---- The lookup rules ---------------------------------------------------------------------------

def test_input_through_the_parent_folder(compile_, make):
    project = make({"src/main.tex": doc("\\input{../x}"), "x.tex": "\\typeout{FOUND X}X\n"})
    built = compile_(project, "src/main.tex")
    assert "FOUND X" in built.log and "x.tex" in built.inputs


def test_include_from_the_project_root(compile_, make):
    project = make({"src/main.tex": doc("\\include{ch/deep/x}"), "ch/deep/x.tex": "\\typeout{FOUND X}X\n"})
    built = compile_(project, "src/main.tex")
    assert "FOUND X" in built.log and "ch/deep/x.tex" in built.inputs


def test_an_image_is_looked_for_one_extension_at_a_time(compile_, make):
    r"""A .pdf in a \graphicspath folder comes before a .png beside the main file."""
    project = make({"main.tex": doc("\\includegraphics{plot}", "\\usepackage{graphicx}\n\\graphicspath{{figures/}}\n"),
                    "plot.png": png(), "figures/plot.pdf": pdf()})
    built = compile_(project)
    assert "figures/plot.pdf" in built.inputs and "plot.png" not in built.inputs


@pytest.mark.parametrize("main, body, files, found", [
    ("main.tex", r"\input{one}", ("one", "one.tex"), "one.tex"),
    ("src/main.tex", r"\input{one}", ("src/one", "one.tex"), "one.tex"),
    ("src/main.tex", r"\input{one}", ("one", "src/one.tex"), "src/one.tex"),
    ("src/main.tex", r"\input{one}", ("one",), "one"),
    ("main.tex", r"\input{one.tikz}", ("one.tikz", "one.tikz.tex"), "one.tikz.tex"),
    ("src/main.tex", r"\input{one.tex}", ("src/one.tex",), "src/one.tex"),
    ("src/main.tex", r"\input{one.tex}", ("one.tex",), "one.tex"),
    ("src/main.tex", r"\include{one}", ("src/one", "one.tex"), "one.tex"),
])
def test_tex_extension_is_tried_in_every_folder_before_the_bare_name(compile_, make, main, body, files, found):
    project = make({main: doc(body), **{f: f"\\typeout{{FOUND <{f}>}}x\n" for f in files}})
    built = compile_(project, main)
    assert built.log.count("FOUND <") == 1 and f"FOUND <{found}>" in built.log
    assert built.inputs == {main, found}
