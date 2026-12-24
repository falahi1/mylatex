"""Real MiKTeX through the manager, build_command and run_build, in pytest's tmp_path.

The installer is off in every command (build_command). Each test builds a few times, so these are slow.
"""
import ctypes
import hashlib
import time
from ctypes import wintypes
from pathlib import Path

import pytest
from test_move_real import pdf

from studio.build.manager import BuildManager
from studio.build.outputs import MARKER, clean_project_output, output_dir_for
from studio.build.store import get_build, get_problems
from studio.db import connect
from studio.projects.profiles import list_main_files
from studio.projects.registry import open_project

pytestmark = pytest.mark.tex

TERMINAL = {"succeeded", "succeeded_with_warnings", "failed", "cancelled", "timed_out"}
DOC = "\\documentclass{article}\n\\begin{document}\nHello\n\\end{document}\n"
ERR_DOC = "\\documentclass{article}\n\\begin{document}\n\\undefinedthing\n\\end{document}\n"
BIBTEX_DOC = ("\\documentclass{article}\n\\begin{document}\nA \\cite{k}.\n"
              "\\bibliographystyle{plain}\n\\bibliography{refs}\n\\end{document}\n")
BIBER_DOC = ("\\documentclass{article}\n\\usepackage[backend=biber]{biblatex}\n\\addbibresource{refs.bib}\n"
             "\\begin{document}\nA \\cite{%s}.\n\\printbibliography\n\\end{document}\n")
BROKEN_BIB = "@book{k, title={T}\n@oops\n"
WARNING_BIB = "@book{k, title={T}}\n"  # no author, publisher or year: BibTeX warns
GOOD_BIB = "@book{k, author={A B}, title={T}, publisher={P}, year={2020}}\n"

CASES = [
    ("pdflatex clean", "pdflatex", {"main.tex": DOC}, "succeeded"),
    ("xelatex clean", "xelatex", {"main.tex": DOC}, "succeeded"),
    ("lualatex clean", "lualatex", {"main.tex": DOC}, "succeeded"),
    ("pdflatex error", "pdflatex", {"main.tex": ERR_DOC}, "failed"),
    ("xelatex error", "xelatex", {"main.tex": ERR_DOC}, "failed"),
    ("bibtex broken bib", "pdflatex", {"main.tex": BIBTEX_DOC, "refs.bib": BROKEN_BIB}, "failed"),
    ("biber broken bib", "pdflatex", {"main.tex": BIBER_DOC % "k", "refs.bib": BROKEN_BIB}, "failed"),
    ("bibtex warnings", "pdflatex", {"main.tex": BIBTEX_DOC, "refs.bib": WARNING_BIB}, "succeeded_with_warnings"),
    ("biber missing key", "pdflatex", {"main.tex": BIBER_DOC % "nokey", "refs.bib": GOOD_BIB}, "succeeded_with_warnings"),
]


class Hub:
    def __init__(self):
        self.events = []

    def publish(self, type, payload):
        self.events.append((type, payload))


@pytest.fixture
def mgr(paths):
    m = BuildManager(paths, Hub())  # the real runner and the real require_tex
    m.start()
    yield m
    m.stop()


@pytest.fixture
def make_project(conn, paths, tmp_path):
    count = []

    def make(files, name=None):
        folder = tmp_path / (name or f"proj{len(count)}")
        count.append(1)
        folder.mkdir()
        for rel, text in files.items():
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (folder / rel).write_text(text, encoding="utf-8")
        return open_project(conn, paths, folder)

    return make


@pytest.fixture
def read_lock():
    """lock(path) holds a file open the way a PDF reader does: others may read it, nobody may write."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    handles = []

    def lock(path):
        h = k32.CreateFileW(str(path), 0x80000000, 1, None, 3, 0x80, None)  # GENERIC_READ, FILE_SHARE_READ
        assert h != wintypes.HANDLE(-1).value, ctypes.get_last_error()
        handles.append(h)

    def release():
        while handles:
            k32.CloseHandle(handles.pop())

    yield lock, release
    release()


def build(mgr, proj, engine=None, root=None, timeout=240):
    b = mgr.request_build(proj.id, root, engine)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        c = connect(mgr.paths.db_file)
        try:
            row = get_build(c, b)
            if row.status in TERMINAL:
                return row, get_problems(c, b)
        finally:
            c.close()
        time.sleep(0.1)
    mgr.cancel(b)
    raise AssertionError("the build took more than %d s" % timeout)


def summary(row, ps):
    return row.status, [(p.severity, p.category, p.file, p.line, p.message) for p in ps]


BIB_FILES = ("main.bcf", "main.bbl", "main.blg", "main.aux")


def out_snapshot(mgr, proj):
    """Presence, mtime and size of the bibliography-related files in the output folder."""
    out = out_of(mgr, proj)
    snap = {}
    for name in BIB_FILES:
        try:
            st = (out / name).stat()
            snap[name] = (st.st_mtime_ns, st.st_size)
        except OSError:
            snap[name] = None
    return snap


def removed_diag(mgr, proj, row, ps, before=None):
    """Prints, for a build after a bibliography was removed: the problems with the latexmk console the app kept, the
    bibliography files before and after, each signal `_bib_rule_active` reads and its result, and what the parser
    found in latexmk's "Collected error summary"."""
    from studio.build.manager import _aux_has_bibdata, _bib_rule_active, _summary_names_only_bibliography
    out = out_of(mgr, proj)
    after = out_snapshot(mgr, proj)
    fdb = out / "main.fdb_latexmk"
    fdb_text = fdb.read_text(encoding="utf-8", errors="replace") if fdb.is_file() else None
    console = next((p.raw_excerpt for p in ps if p.raw_excerpt and "latexmk" in p.raw_excerpt.lower()), "")
    lines = console.splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.startswith("Collected error summary")), None)
    entries = []
    for ln in lines[start + 1:] if start is not None else []:
        if not ln.strip() or ln.startswith("Latexmk:"):
            break
        entries.append(ln)
    bcf_before = before.get("main.bcf") if before else None
    report = [
        f"status: {row.status}, exit code: {getattr(row, 'exit_code', None)}",
        f"problems: {summary(row, ps)}",
        f"bibliography files before: {before}", f"bibliography files after:  {after}",
        f"output folder: {sorted(f.name for f in out.iterdir()) if out.is_dir() else None}",
        f"fdb rules: {[ln for ln in (fdb_text or '').splitlines() if ln.startswith('[')]}",
        f"signals: bcf before={bcf_before} after={after.get('main.bcf')} (unchanged or absent = inactive); "
        f"aux has bibdata={_aux_has_bibdata(out, 'main')}",
        f"_bib_rule_active(bcf_before) = {_bib_rule_active(out, 'main', bcf_before)}",
        f"summary found: {start is not None}; entries: {entries}; only bibliography: {_summary_names_only_bibliography(console)}",
        "--- latexmk console the app kept:", console[-3000:] or "(none kept)",
        "--- main.fdb_latexmk:", (fdb_text or "(none)")[:3000],
    ]
    text = "\n".join(str(r) for r in report)
    print(text)


def tree_hash(folder):
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


@pytest.mark.parametrize("label,engine,files,expected", CASES, ids=[c[0] for c in CASES])
def test_rebuild_without_edits_gives_the_same_result(mgr, make_project, label, engine, files, expected):
    proj = make_project(files)
    before = tree_hash(proj.path)
    first = build(mgr, proj, engine)
    second = build(mgr, proj, engine)
    assert first[0].status == expected, summary(*first)
    assert summary(*second) == summary(*first)
    assert (second[0].pdf_preview_path is not None) == (expected != "failed")
    assert tree_hash(proj.path) == before  # a compile never writes into the project


def test_an_image_the_converter_refuses_fails_the_build(mgr, make_project):
    """XeLaTeX itself accepts this image (a page without /Contents); xdvipdfmx then stops and leaves half a PDF."""
    proj = make_project({"main.tex": "\\documentclass{article}\n\\usepackage{graphicx}\n\\begin{document}\nHi\n"
                                     "\\includegraphics{p.pdf}\n\\end{document}\n"})
    (Path(proj.path) / "p.pdf").write_bytes(pdf().replace(b"/Contents 4 0 R", b" " * 15))
    row, ps = build(mgr, proj, "xelatex")
    assert row.status == "failed" and row.pdf_preview_path is None, summary(row, ps)
    assert [p.category for p in ps] == ["no_pdf"], summary(row, ps)
    assert "No output PDF file written" in ps[0].raw_excerpt


def test_biblatex_undefined_citation_is_classified(mgr, make_project):
    proj = make_project({"main.tex": BIBER_DOC % "nokey", "refs.bib": GOOD_BIB})
    row, ps = build(mgr, proj)
    assert row.status == "succeeded_with_warnings"
    assert [p.category for p in ps if "nokey" in p.message] == ["undefined_citation"]


@pytest.mark.parametrize("engine", ["pdflatex", "xelatex", "lualatex"])
@pytest.mark.parametrize("mode", ["read sharing", "share mode 0"])
def test_locked_pdf_fails_with_locked_output_and_a_retry_after_release_succeeds(
        mgr, make_project, read_lock, share_lock, engine, mode):
    lock, release = read_lock if mode == "read sharing" else share_lock
    proj = make_project({"main.tex": DOC})
    assert build(mgr, proj, engine)[0].status == "succeeded"
    pdf = out_of(mgr, proj) / "main.pdf"
    lock(pdf)
    row, ps = build(mgr, proj, engine)
    release()
    assert row.status == "failed", summary(row, ps)
    assert [p.category for p in ps if p.category in ("locked_output", "no_pdf")] == ["locked_output"], summary(row, ps)
    assert row.pdf_preview_path is None
    row, ps = build(mgr, proj, engine)  # Retry with no edit
    assert row.status == "succeeded" and ps == [], summary(row, ps)


def out_of(mgr, proj, root="main.tex"):
    """The build folder of the main file's last-used profile."""
    c = connect(mgr.paths.db_file)
    try:
        profile_id = next(m.last_profile_id for m in list_main_files(c, proj.id) if m.rel_path == root)
    finally:
        c.close()
    return output_dir_for(mgr.paths.output_root, proj.output_slug, root, profile_id)


def test_an_engine_switch_keeps_a_pdf_held_by_a_reader_and_reports_the_lock(mgr, make_project, read_lock):
    """Reviewer's probe [T]: this gave failed, infrastructure_error, no problems, and most output deleted."""
    lock, release = read_lock
    proj = make_project({"main.tex": DOC})
    assert build(mgr, proj, "pdflatex")[0].status == "succeeded"
    pdf = out_of(mgr, proj) / "main.pdf"
    lock(pdf)
    for _ in range(2):  # a Retry while the reader still holds it reports the same
        row, ps = build(mgr, proj, "xelatex")
        assert (row.status, row.failure_code) == ("failed", None), summary(row, ps)
        assert [p.detail for p in ps if p.category == "locked_output"] == [{"file": "main.pdf"}], summary(row, ps)
        assert pdf.exists()
    release()
    assert build(mgr, proj, "xelatex")[0].status == "succeeded"


def test_an_engine_switch_with_an_aux_file_held_open_deletes_nothing(mgr, make_project, share_lock):
    lock, release = share_lock
    proj = make_project({"main.tex": DOC})
    assert build(mgr, proj, "pdflatex")[0].status == "succeeded"
    out = out_of(mgr, proj)
    before = sorted(p.name for p in out.iterdir())
    lock(out / "main.aux")
    row, ps = build(mgr, proj, "lualatex")
    release()
    assert row.status == "failed" and [(p.category, p.detail) for p in ps] == [("locked_output", {"file": "main.aux"})]
    assert sorted(p.name for p in out.iterdir()) == before
    assert build(mgr, proj, "lualatex")[0].status == "succeeded"


def test_a_log_held_open_is_reported_as_locked(mgr, make_project, share_lock):
    lock, release = share_lock
    proj = make_project({"main.tex": DOC})
    assert build(mgr, proj)[0].status == "succeeded"
    lock(out_of(mgr, proj) / "main.log")
    row, ps = build(mgr, proj)
    release()
    assert row.status == "failed", summary(row, ps)
    assert [(p.category, p.detail) for p in ps if p.category in ("locked_output", "log_unreadable")] == [
        ("locked_output", {"file": "main.log"})], summary(row, ps)
    assert "main" in ps[0].raw_excerpt  # the console text that says so is kept


def test_a_top_level_root_after_a_subfolder_root_builds_and_clean_leaves_nothing_stuck(mgr, make_project):
    proj = make_project({"sub/main.tex": DOC, "main.tex": DOC})
    assert build(mgr, proj, root="sub/main.tex")[0].status == "succeeded"
    assert build(mgr, proj, root="main.tex")[0].status == "succeeded"
    slug = mgr.paths.output_root / proj.output_slug
    clean_project_output(slug)
    left = sorted(p.relative_to(slug).as_posix() for p in slug.rglob("*") if p.is_file())
    # Each profile folder keeps only its marker: the subfolder's output went with the top-level folder's.
    assert left == sorted(f"{out_of(mgr, proj, r).relative_to(slug).as_posix()}/{MARKER}" for r in ("main.tex", "sub/main.tex"))
    assert build(mgr, proj, root="sub/main.tex")[0].status == "succeeded"
    assert build(mgr, proj, root="main.tex")[0].status == "succeeded"


def test_a_subfolder_root_after_an_include_from_that_subfolder_builds(mgr, make_project):
    proj = make_project({"main.tex": INCLUDE_DOC.replace("{ch}", "{sub/x}"), "sub/x.tex": "Included.\n",
                         "sub/main2.tex": DOC})
    assert build(mgr, proj, root="main.tex")[0].status == "succeeded"
    assert (out_of(mgr, proj) / "sub" / "x.aux").exists()  # TeX made sub/ in the output folder
    row, ps = build(mgr, proj, root="sub/main2.tex")
    assert row.status == "succeeded", summary(row, ps)


def test_an_engine_switch_for_one_root_leaves_another_roots_output(mgr, make_project):
    proj = make_project({"a.tex": DOC, "b.tex": DOC})
    assert build(mgr, proj, root="a.tex")[0].status == "succeeded"
    assert build(mgr, proj, root="b.tex")[0].status == "succeeded"
    assert build(mgr, proj, "xelatex", root="a.tex")[0].status == "succeeded"
    assert (out_of(mgr, proj, "b.tex") / "b.pdf").exists() and (out_of(mgr, proj, "b.tex") / "b.aux").exists()
    assert (out_of(mgr, proj, "a.tex") / "a.pdf").exists()


def test_the_stored_preview_survives_a_failed_build(mgr, make_project):
    """The engine owns main.pdf in the output folder and may overwrite it; the stored preview is the copy
    that stays."""
    proj = make_project({"main.tex": DOC})
    good, _ = build(mgr, proj)
    kept = Path(good.pdf_preview_path).read_bytes()
    (Path(proj.path) / "main.tex").write_text(ERR_DOC, encoding="utf-8")
    bad, ps = build(mgr, proj)
    assert bad.status == "failed" and any(p.category == "latex_error" and p.line == 3 for p in ps)
    assert bad.pdf_preview_path is None and Path(good.pdf_preview_path).read_bytes() == kept


NO_BIB = "\\documentclass{article}\n\\begin{document}\nA.\n\\end{document}\n"
BIBTEX_NO_CITE = ("\\documentclass{article}\n\\begin{document}\nHello.\n"
                  "\\bibliographystyle{plain}\n\\bibliography{refs}\n\\end{document}\n")
INCLUDE_DOC = "\\documentclass{article}\n\\begin{document}\n\\include{ch}\n\\end{document}\n"
INCLUDE_CH = "A \\cite{k}.\n\\bibliographystyle{plain}\n\\bibliography{refs}\n"

# After the bibliography is removed, latexmk -g still runs the tool once on the old .aux, so that build's
# .blg is new but is the old document's. (first build, build after the removal)
REMOVED = [
    ("bibtex warnings", {"main.tex": BIBTEX_DOC, "refs.bib": WARNING_BIB}, "succeeded_with_warnings", "succeeded", []),
    ("bibtex broken", {"main.tex": BIBTEX_DOC, "refs.bib": BROKEN_BIB}, "failed", "succeeded", []),
    ("biber broken", {"main.tex": BIBER_DOC % "k", "refs.bib": BROKEN_BIB}, "failed", "succeeded", []),
    ("biber missing key", {"main.tex": BIBER_DOC % "nokey", "refs.bib": GOOD_BIB}, "succeeded_with_warnings", "succeeded", []),
]


BIB_CATEGORIES = {"bib_error", "bib_warning", "undefined_citation", "missing_bib"}


@pytest.mark.parametrize("label,files,first,after,categories", REMOVED, ids=[r[0] for r in REMOVED])
def test_old_blg_problems_are_gone_when_the_bibliography_is_removed(mgr, make_project, label, files, first,
                                                                    after, categories):
    proj = make_project(files)
    row, ps = build(mgr, proj)
    assert row.status == first, summary(row, ps)
    (Path(proj.path) / "main.tex").write_text(NO_BIB, encoding="utf-8")
    before = out_snapshot(mgr, proj)
    row, ps = build(mgr, proj)  # the build right after the removal
    got = [p.category for p in ps]
    ok = not set(got) & BIB_CATEGORIES and row.status == after and got == categories
    # latexmk still exits non-zero for the old tool (4.86a once, 4.90 on every build [T]); that is not reported
    if not ok:
        removed_diag(mgr, proj, row, ps, before)  # prints the full diagnostics
    assert ok, summary(row, ps)
    before = out_snapshot(mgr, proj)
    row, ps = build(mgr, proj)
    ok = row.status == "succeeded" and ps == []
    if not ok:
        removed_diag(mgr, proj, row, ps, before)  # prints the full diagnostics
    assert ok, summary(row, ps)


def test_a_good_bib_that_becomes_broken_is_reported(mgr, make_project):
    proj = make_project({"main.tex": BIBTEX_DOC, "refs.bib": GOOD_BIB})
    assert build(mgr, proj)[0].status == "succeeded"
    (Path(proj.path) / "refs.bib").write_text(BROKEN_BIB, encoding="utf-8")
    row, ps = build(mgr, proj)
    assert row.status == "failed" and any(p.category == "bib_error" for p in ps), summary(row, ps)


def test_a_broken_bib_in_an_included_file_is_reported_on_every_build(mgr, make_project):
    proj = make_project({"main.tex": INCLUDE_DOC, "ch.tex": INCLUDE_CH, "refs.bib": BROKEN_BIB})
    first = build(mgr, proj)
    second = build(mgr, proj)
    assert first[0].status == "failed" and any(p.category == "bib_error" for p in first[1]), summary(*first)
    assert summary(*second) == summary(*first)


def test_a_broken_bib_next_to_a_root_in_a_subfolder_is_reported_on_every_build(mgr, make_project):
    proj = make_project({"src/main.tex": BIBTEX_DOC, "src/refs.bib": BROKEN_BIB})
    first = build(mgr, proj, root="src/main.tex")
    second = build(mgr, proj, root="src/main.tex")
    assert first[0].status == "failed", summary(*first)
    assert {p.file for p in first[1] if p.category == "bib_error"} == {"src/refs.bib"}, summary(*first)
    assert summary(*second) == summary(*first)


def test_a_bibliography_with_no_citation_yet_is_a_warning_not_a_failure(mgr, make_project):
    proj = make_project({"main.tex": BIBTEX_NO_CITE, "refs.bib": GOOD_BIB})
    row, ps = build(mgr, proj)
    assert row.status == "succeeded_with_warnings" and row.pdf_preview_path is not None, summary(row, ps)
    assert not any(p.severity == "error" for p in ps), summary(row, ps)
    assert any(p.category == "bib_warning" and "citation" in p.message for p in ps), summary(row, ps)


def test_a_database_outside_the_root_folder_gives_a_bib_error_with_text(mgr, make_project):
    proj = make_project({"src/main.tex": BIBTEX_DOC.replace("{refs}", "{../refs}"), "refs.bib": GOOD_BIB})
    row, ps = build(mgr, proj, root="src/main.tex")
    errors = [p for p in ps if p.category == "bib_error"]
    assert row.status == "failed" and errors, summary(row, ps)
    assert all(p.message.strip() for p in ps), summary(row, ps)
    assert any("../refs" in p.message for p in errors), summary(row, ps)


def test_problem_files_are_project_relative_for_a_root_in_a_subfolder(mgr, make_project):
    proj = make_project({
        "src/main.tex": "\\documentclass{article}\n\\begin{document}\n\\input{shared}\n\\include{chapters/one}\n"
                        "\\input{local}\n\\end{document}\n",
        "shared.tex": "shared\n\\undefinedshared\n",  # found through TEXINPUTS, in the project root
        "src/local.tex": "local\n\\undefinedlocal\n",
        "src/chapters/one.tex": "chapter\n\\undefinedone\n",
    })
    before = tree_hash(proj.path)
    row, ps = build(mgr, proj, root="src/main.tex")
    found = {p.message.rsplit("\\", 1)[-1]: p.file for p in ps if p.category == "latex_error"}
    assert found == {"undefinedshared": "shared.tex", "undefinedlocal": "src/local.tex",
                     "undefinedone": "src/chapters/one.tex"}, summary(row, ps)
    assert tree_hash(proj.path) == before



def test_the_same_missing_key_in_two_biber_sections_is_one_warning(mgr, make_project):
    section = "\\begin{refsection}A \\cite{nokey}\\printbibliography\\end{refsection}"  # both on one line, so the log names the key once
    doc = ("\\documentclass{article}\n\\usepackage[backend=biber]{biblatex}\n\\addbibresource{refs.bib}\n"
           "\\begin{document}\n" + section + section + "\n\\end{document}\n")
    proj = make_project({"main.tex": doc, "refs.bib": GOOD_BIB})
    row, ps = build(mgr, proj)
    assert row.status == "succeeded_with_warnings" and row.failure_code is None, summary(row, ps)
    cites = [p for p in ps if p.category == "undefined_citation"]
    assert len(cites) == 1 and cites[0].detail == {"key": "nokey"}, summary(row, ps)
