"""Real MiKTeX: what a Restricted project can make a build run, in pytest's tmp_path only.

Every payload here only writes a sentinel file beside itself, inside tmp_path. File names that are looked
up are made up (zz_...), so no lookup can reach MiKTeX's package installer.
"""
import importlib.util
import io
import ntpath
import re
import sys
import threading
import time
import zipfile
from pathlib import Path

import pytest
from proctrace import ProcessTrace, miktex_log_dir, miktex_log_starts
from test_build_integration import package_dialog_open

from studio.build.command import build_command
from studio.build.manager import BuildManager
from studio.build.runner import run_build
from studio.build.store import get_build, get_problems
from studio.db import connect
from studio.errors import ProjectShadowsTool, RootNameUnsupported
from studio.projects.registry import open_project, update_project

pytestmark = pytest.mark.tex

TERMINAL = {"succeeded", "succeeded_with_warnings", "failed", "cancelled", "timed_out"}
DOC = "\\documentclass{article}\n\\begin{document}\nHello.\n\\end{document}\n"
SENTINEL_BAT = '@echo off\r\necho x> "%~dp0sentinel_bat.txt"\r\n'


class Hub:
    def publish(self, type, payload):
        pass


@pytest.fixture
def mgr(paths):
    m = BuildManager(paths, Hub())  # the real runner and the real require_tex
    m.start()
    yield m
    m.stop()


@pytest.fixture(autouse=True)
def normal_launch(monkeypatch):
    """The app is started without this variable; with it set, Windows skips the current folder in some lookups."""
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)


def wait(mgr, build_id, timeout=240):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        c = connect(mgr.paths.db_file)
        try:
            row = get_build(c, build_id)
        finally:
            c.close()
        if row.status in TERMINAL:
            return row
        time.sleep(0.1)
    mgr.cancel(build_id)
    raise AssertionError("the build did not finish")


def sentinels(folder):
    return sorted(p.name for p in Path(folder).rglob("sentinel*"))


def test_a_root_name_that_reads_as_a_latexmk_option_runs_nothing(mgr, conn, paths, tmp_path):
    """Reviewer's probe [T]: this root made latexmk run payload.bat in a Restricted project."""
    name = "-pdflatex=payload.bat & x.tex"
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / name).write_text(DOC, encoding="utf-8")
    (folder / "payload.bat").write_text(SENTINEL_BAT, encoding="ascii")
    proj = open_project(conn, paths, folder)
    assert proj.trust == "restricted"
    refused = []
    for root in (name, None):
        if root is None:
            update_project(conn, proj.id, default_root=name)
        try:
            wait(mgr, mgr.request_build(proj.id, root, None))
        except RootNameUnsupported:
            refused.append(root)
    assert sentinels(folder) == []
    assert refused == [name, None]
    assert proj.default_root is None  # root detection did not pick it


# ---- A2: programs in the project folder -----------------------------------------------------------

def make_sentinel_exe(path: Path) -> Path:
    """A program that only writes sentinel_<its name>.txt beside itself: pip's own script launcher with a
    small zipped Python script appended, built here so that no binary is kept in the repository."""
    launcher = Path(importlib.util.find_spec("pip").submodule_search_locations[0]) / "_vendor" / "distlib" / "t64.exe"
    code = ("import os, sys\np = os.path.abspath(sys.argv[0])\n"
            "open(os.path.join(os.path.dirname(p), 'sentinel_' + os.path.splitext(os.path.basename(p))[0] + '.txt'),"
            " 'w').write('x')\n")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("__main__.py", code)
    path.write_bytes(launcher.read_bytes() + b'#!"' + sys.executable.encode() + b'"\n' + buf.getvalue())
    return path


BIB = "@book{k, author={A B}, title={T}, publisher={P}, year={2020}}\n"
BIBTEX_DOC = ("\\documentclass{article}\n\\begin{document}\n\\cite{k}\n\\bibliographystyle{plain}\n"
              "\\bibliography{zz_refs}\n\\end{document}\n")
BIBER_DOC = ("\\documentclass{article}\n\\usepackage[backend=biber]{biblatex}\n\\addbibresource{zz_refs.bib}\n"
             "\\begin{document}\n\\cite{k}\n\\printbibliography\n\\end{document}\n")
INDEX_DOC = ("\\documentclass{article}\n\\usepackage{makeidx}\n\\makeindex\n\\begin{document}\nx\\index{x}\n"
             "\\printindex\n\\end{document}\n")
MISSING_BIB_DOC = BIBTEX_DOC.replace("{zz_refs}", "{zz_fake_missing}")  # latexmk looks it up with kpsewhich
SHADOW_CASES = [("pdflatex", "pdflatex", DOC), ("xelatex", "xelatex", DOC), ("lualatex", "lualatex", DOC),
                ("xdvipdfmx", "xelatex", DOC), ("biber", "pdflatex", BIBER_DOC), ("bibtex", "pdflatex", BIBTEX_DOC),
                ("makeindex", "pdflatex", INDEX_DOC), ("kpsewhich", "pdflatex", MISSING_BIB_DOC)]


@pytest.mark.parametrize("tool,engine,doc", SHADOW_CASES, ids=[c[0] for c in SHADOW_CASES])
def test_a_program_in_the_project_folder_never_replaces_a_tool(tmp_path, tool, engine, doc):
    """Reviewer's probe [T]: a sentinel ran as each of these. This drives build_command and run_build
    directly, past the manager's refusal of such a project, so the tool paths alone are tested."""
    project, out = tmp_path / "p", tmp_path / "out"
    project.mkdir()
    out.mkdir()
    (project / "main.tex").write_text(doc, encoding="utf-8")
    (project / "zz_refs.bib").write_text(BIB, encoding="utf-8")
    make_sentinel_exe(project / f"{tool}.exe")
    cmd = build_command(project, "main.tex", engine, "restricted", out)
    outcome = run_build(cmd, 240, 2048, lambda line: None, threading.Event())
    assert outcome.reason == "exited"
    assert sentinels(tmp_path) == []
    assert not package_dialog_open()


def test_the_manager_refuses_a_project_holding_such_a_program(mgr, conn, paths, tmp_path):
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "main.tex").write_text(BIBER_DOC, encoding="utf-8")
    (folder / "zz_refs.bib").write_text(BIB, encoding="utf-8")
    make_sentinel_exe(folder / "kpsewhich.exe")  # Biber starts "kpsewhich" by bare name [T]
    proj = open_project(conn, paths, folder)
    with pytest.raises(ProjectShadowsTool):
        mgr.request_build(proj.id, None, None)
    assert sentinels(folder) == []


# ---- A3: every MiKTeX program a build starts has the installer off ---------------------------------

# Programs a build may start that take no installer-off flag, and why that is safe:
NO_FLAG_NEEDED = {
    "latexmk": "the wrapper only starts Perl; latexmk's own tools are set by -e with their flags",
    "biber": "has no such flag; the manager looks up every .bib name first, and latexmk does not start "
             "Biber while a .bib is missing [T]",
}
# Exact command lines a MiKTeX program starts without a flag, which no document controls:
NO_FLAG_COMMANDS = {
    ("biber", "kpsewhich biber.conf"): "Biber's own configuration lookup [T]",
    ("pdflatex", "miktex fontmaps configure"): "MiKTeX maintenance the engine starts after an update [T]",
    ("xelatex", "miktex fontmaps configure"): "the same",
    ("lualatex", "miktex fontmaps configure"): "the same",
    ("miktex-maketfm", "miktex fontmaps configure"): "the same, started by the font tool [T]",
    ("miktex-makepk", "miktex fontmaps configure"): "the same",
}
FLAGS = {"pdflatex": "--disable-installer", "xelatex": "--disable-installer", "lualatex": "--disable-installer",
         "bibtex": "--disable-installer", "miktex": "--disable-installer",
         "kpsewhich": "--miktex-disable-installer", "makeindex": "--miktex-disable-installer",
         "xdvipdfmx": "--miktex-disable-installer", "initexmf": "--disable-installer"}


# MiKTeX's font tools. pdfLaTeX and XeLaTeX start miktex-maketfm for a missing font with no installer flag and
# have no option to stop that [T]; the tool passes the flag on to its children only when it was given it. The
# only protection is MiKTeX's own [MPM]AutoInstall setting, which a test that may start one requires to be
# Never. LuaLaTeX is started with --no-mktex=tfm and must give any such tool the flag.
FONT_TOOLS = {
    "miktex-maketfm": "makes a missing TFM file; started by pdflatex and xelatex without a flag [T]",
    "miktex-makemf": "makes the METAFONT source for a missing font; a child of miktex-maketfm [T]",
    "miktex-mf": "METAFONT, run by miktex-makepk and miktex-maketfm",
    "miktex-makepk": "makes a missing bitmap font; started by pdflatex without a flag [T]",
    "miktex-gftopk": "converts METAFONT output for miktex-makepk",
    "miktex-hbf2gf": "makes a font from an HBF file; a child of miktex-maketfm [T]",
    "miktex-ttf2pk": "makes a bitmap font from TrueType; started by dvips-like tools, never by these engines",
    "miktex-dvipdfmx": "MiKTeX's dvipdfmx front end, run by xdvipdfmx",
}
FONT_PARENTS = {"pdflatex", "xelatex", *FONT_TOOLS}  # who may start a font tool without a flag
FONT_FLAG = "--disable-installer"  # also accepted as --miktex-disable-installer


def _stem(image_or_argv0: str) -> str:
    return ntpath.splitext(ntpath.basename(image_or_argv0.strip().strip('"')))[0].lower()


def _words(cmdline: str) -> list[str]:
    return [w.strip('"') for w in re.findall(r'"[^"]*"|\S+', cmdline)]


def _unflagged(parent: str, cmdline: str) -> str | None:
    """The command line if it starts a MiKTeX program with the installer possibly on, or one this table does
    not list, else None. A new MiKTeX program must be listed above with the reason it is allowed."""
    words = _words(cmdline)
    tool = _stem(words[0]) if words else ""
    if tool in NO_FLAG_NEEDED:
        return None
    flagged = any(w in (FONT_FLAG, "--miktex-disable-installer") for w in words[1:])
    if tool in FONT_TOOLS:
        ok = flagged or _stem(parent) in FONT_PARENTS
        return None if ok else f"{parent} -> {cmdline}"
    if tool.startswith("miktex-"):
        return f"{parent} -> {cmdline} (unlisted MiKTeX program)"
    if tool not in FLAGS:
        return None
    plain = " ".join([tool, *words[1:]])
    if (_stem(parent), plain) in NO_FLAG_COMMANDS:
        return None
    return None if FLAGS.get(tool) in words[1:] else f"{parent} -> {cmdline}"

TRACE_CASES = [("pdflatex", {"main.tex": DOC}), ("xelatex", {"main.tex": DOC}), ("lualatex", {"main.tex": DOC}),
               ("pdflatex", {"main.tex": BIBTEX_DOC, "zz_refs.bib": BIB}),
               ("pdflatex", {"main.tex": BIBER_DOC, "zz_refs.bib": BIB}),
               ("pdflatex", {"main.tex": INDEX_DOC})]


@pytest.mark.parametrize("engine,files", TRACE_CASES, ids=["pdflatex", "xelatex", "lualatex", "bibtex", "biber",
                                                           "makeindex"])
def test_every_miktex_program_a_build_starts_has_the_installer_off(mgr, conn, paths, tmp_path, engine, files):
    folder = tmp_path / "proj"
    folder.mkdir()
    for rel, text in files.items():
        (folder / rel).write_text(text, encoding="utf-8")
    proj = open_project(conn, paths, folder)
    with ProcessTrace() as trace:
        row = wait(mgr, mgr.request_build(proj.id, None, engine))
    assert row.status in ("succeeded", "succeeded_with_warnings"), row
    started = [(parent, cl) for parent, image, cl in trace.seen.values() if cl]
    started += [(parent, cl) for _, parent, cl in miktex_log_starts(tmp_path)]
    tools = {_stem(_words(cl)[0]) for _, cl in started}
    assert engine in tools and "latexmk" in tools  # the trace saw the build
    if "zz_refs.bib" in files:  # short-lived lookups are seen too
        assert "kpsewhich" in tools
    assert [u for p, cl in started if (u := _unflagged(p, cl))] == []


def test_the_trace_check_catches_a_program_without_its_flag():
    assert _unflagged("perl", 'C:\\tex\\kpsewhich.exe -format=bib "x.bib"')
    assert _unflagged("perl", "bibtex main.aux")
    assert _unflagged("pdflatex", "miktex formats build pdflatex")
    assert _unflagged("perl", "miktex-futuretool --x")  # a MiKTeX program nobody listed
    assert _unflagged("lualatex", "miktex-maketfm zzfakefontqq")  # lualatex must give the font tool its flag
    assert _unflagged("perl", "miktex-maketfm --verbose zzfakefontqq")  # and only an engine may start it bare
    assert _unflagged("pdflatex", "miktex-maketfm --verbose zzfakefontqq") is None
    assert _unflagged("lualatex", "miktex-maketfm --disable-installer zzfakefontqq") is None
    assert _unflagged("miktex-maketfm", "miktex-hbf2gf.exe --miktex-disable-maintenance -g zzfakefontqq 300") is None
    assert _unflagged("xelatex", "miktex fontmaps configure") is None
    assert _unflagged("perl", "initexmf --show-config-value=[MPM]AutoInstall")
    assert _unflagged("perl", "C:\\tex\\kpsewhich.exe --miktex-disable-installer x.bib") is None
    assert _unflagged("biber", "kpsewhich biber.conf") is None
    assert not package_dialog_open()


# ---- C11: a write MiKTeX refuses is write_blocked, not a lock ------------------------------------------

@pytest.mark.parametrize("engine", ["pdflatex", "lualatex"])
def test_an_openout_outside_the_build_folders_is_write_blocked(mgr, conn, paths, tmp_path, engine):
    outside = tmp_path / "outside"
    outside.mkdir()
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "main.tex").write_text("\\documentclass{article}\n\\newwrite\\f\n\\immediate\\openout\\f="
                                     f"{outside.as_posix()}/zz_abs.txt\n\\begin{{document}}\nHello.\n\\end{{document}}\n",
                                     encoding="utf-8")
    proj = open_project(conn, paths, folder)
    row = wait(mgr, mgr.request_build(proj.id, None, engine))
    c = connect(paths.db_file)
    try:
        ps = get_problems(c, row.id)
    finally:
        c.close()
    assert [(p.severity, p.category) for p in ps if p.category in ("write_blocked", "locked_output")] == [
        ("warning", "write_blocked")], [(p.category, p.message) for p in ps]
    assert list(outside.iterdir()) == []


# ---- A3: bibliography names are looked up before the compile ---------------------------------------

def test_a_bib_in_the_tex_tree_builds_and_a_missing_one_stops_before_the_compile(mgr, conn, paths, tmp_path):
    folder = tmp_path / "proj"
    folder.mkdir()
    # xampl.bib ships with MiKTeX's bibtex package and is installed here.
    (folder / "main.tex").write_text(BIBTEX_DOC.replace("{zz_refs}", "{xampl}").replace("\\cite{k}", "\\cite{whole-set}"),
                                     encoding="utf-8")
    proj = open_project(conn, paths, folder)
    row = wait(mgr, mgr.request_build(proj.id, None, None))
    c = connect(paths.db_file)
    try:
        ps = get_problems(c, row.id)
    finally:
        c.close()
    assert row.status != "failed" and not any(p.category == "missing_bib" for p in ps), [(p.category, p.message) for p in ps]
    for text, expected in ((MISSING_BIB_DOC, ("missing_bib", {"file": "zz_fake_missing.bib"})),
                           (BIBTEX_DOC.replace("{plain}", "{zz_fake_style}"),
                            ("missing_package", {"file": "zz_fake_style.bst"}))):
        (folder / "main.tex").write_text(text, encoding="utf-8")
        (folder / "zz_refs.bib").write_text(BIB, encoding="utf-8")
        with ProcessTrace() as trace:
            row = wait(mgr, mgr.request_build(proj.id, None, None))
        c = connect(paths.db_file)
        try:
            ps = get_problems(c, row.id)
        finally:
            c.close()
        assert row.status == "failed" and [(p.category, p.detail) for p in ps] == [expected]
        assert not any("latexmk" in (cl or "") for _, _, cl in trace.seen.values())  # nothing was compiled
    assert not package_dialog_open()


# ---- A3: a made-up font, with MiKTeX set to Never install -------------------------------------------------

FAKE_FONT_DOC = ("\\documentclass{article}\n\\font\\zzx=zzfakefontqq at 10pt\n\\begin{document}\n\\zzx Hello.\n"
                 "\\end{document}\n")
FONTSPEC_DOC = ("\\documentclass{article}\n\\usepackage{fontspec}\n\\begin{document}\nHello.\n\\end{document}\n")
MAKETFM_LOG = miktex_log_dir() / "miktex-maketfm.log"
_INSTALL_LINE = re.compile(r"\binstall(?:ing|ed)?\b", re.I)  # not "installer": it has a word character after


@pytest.fixture
def setting_never():
    """A made-up font makes pdfLaTeX and XeLaTeX start miktex-maketfm with no installer flag; only MiKTeX's
    own setting stops an install. Read only here: a test never changes it."""
    from studio.tex.env import auto_install_setting, clear_auto_install_cache
    clear_auto_install_cache()
    if auto_install_setting() != "never":
        pytest.fail("MiKTeX's automatic package installation is not set to Never; no font test may run")
    yield
    clear_auto_install_cache()


def _log_size() -> int:
    try:
        return MAKETFM_LOG.stat().st_size
    except OSError:
        return 0


def _log_written_since(size: int) -> str:
    try:
        with open(MAKETFM_LOG, "rb") as f:
            f.seek(size)
            return f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _build_problems(mgr, row):
    c = connect(mgr.paths.db_file)
    try:
        return get_problems(c, row.id)
    finally:
        c.close()


@pytest.mark.parametrize("engine", ["pdflatex", "xelatex"])
def test_a_made_up_font_fails_the_build_and_installs_nothing(mgr, conn, paths, tmp_path, setting_never, engine):
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "main.tex").write_text(FAKE_FONT_DOC, encoding="utf-8")
    proj = open_project(conn, paths, folder)
    before = _log_size()
    t0 = time.monotonic()
    with ProcessTrace() as trace:
        row = wait(mgr, mgr.request_build(proj.id, None, engine), timeout=30)
    elapsed = time.monotonic() - t0
    assert not package_dialog_open()
    assert row.status == "failed" and elapsed < 30, (row.status, elapsed)
    ps = _build_problems(mgr, row)
    assert any("zzfakefontqq" in p.message or "zzfakefontqq" in p.raw_excerpt for p in ps if p.severity == "error"), \
        [(p.category, p.message) for p in ps]
    assert not any(_INSTALL_LINE.search(line) for line in _log_written_since(before).splitlines())
    started = [(parent, cl) for parent, image, cl in trace.seen.values() if cl]
    started += [(parent, cl) for _, parent, cl in miktex_log_starts(tmp_path)]
    assert [u for p, cl in started if (u := _unflagged(p, cl))] == []


def test_lualatex_is_told_not_to_make_a_font_and_starts_no_font_tool(mgr, conn, paths, tmp_path):
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "main.tex").write_text(FAKE_FONT_DOC, encoding="utf-8")
    proj = open_project(conn, paths, folder)
    with ProcessTrace() as trace:
        row = wait(mgr, mgr.request_build(proj.id, None, "lualatex"), timeout=60)
    assert not package_dialog_open()
    assert row.status == "failed"
    ps = _build_problems(mgr, row)
    assert any("zzfakefontqq" in p.message or "zzfakefontqq" in p.raw_excerpt for p in ps if p.severity == "error"), \
        [(p.category, p.message) for p in ps]
    seen = [cl for _, _, cl in trace.seen.values() if cl] + [cl for _, _, cl in miktex_log_starts(tmp_path)]
    assert not [cl for cl in seen if _stem(_words(cl)[0]).startswith("miktex-")], seen


def test_a_fontspec_document_still_builds_with_lualatex(mgr, conn, paths, tmp_path):
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "main.tex").write_text(FONTSPEC_DOC, encoding="utf-8")
    proj = open_project(conn, paths, folder)
    row = wait(mgr, mgr.request_build(proj.id, None, "lualatex"), timeout=120)
    assert not package_dialog_open()
    assert row.status in ("succeeded", "succeeded_with_warnings"), (row.status, _build_problems(mgr, row))
