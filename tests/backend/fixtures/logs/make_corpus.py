r"""Regenerate the golden log corpus with real MiKTeX (installer off).

Run from the worktree root in PowerShell:
    .venv\Scripts\python tests\backend\fixtures\logs\make_corpus.py [case ...]

Each case is compiled in a temp folder (whose name contains a space) with the command from
studio.build.command.build_command, run through studio.tex.invoke.run_tool. The log is written as
<case>.<engine>.log with the temp folder replaced by <TMP>. The *.expected.json files are written by
hand from the sources below; this script never writes them.

Line numbers matter: expected.json refers to them. Edit a source here and you must re-check them.
"""
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / "backend"))
from studio.build.command import ENGINES, build_command  # noqa: E402
from studio.tex.invoke import run_tool  # noqa: E402

TIMEOUT_S = 300
LUA_WIDTHS = (79, 80)  # LuaTeX wraps file names at 79 columns and error lines at 80, as the real logs show

LONG_A = "a_rather_long_directory_name_to_force_log_wrapping"
LONG_B = "another_rather_long_directory_name_for_wrapping"
LONG_C = "and_yet_a_third_long_directory_name_to_force_three_segment_wrapping"

HEAD = "\\documentclass{article}\n\\begin{document}\n"
TAIL = "\\end{document}\n"

# case -> {path relative to the project root: content}. main.tex is always the root.
CASES: dict[str, dict[str, str]] = {
    "clean": {
        "main.tex": HEAD + "Hello, world.\n" + TAIL,
    },
    "undefined_macro": {  # error: <LONG_A>/<LONG_B>/chapter.tex line 3
        "main.tex": HEAD + "Before the include.\n"
                    f"\\include{{{LONG_A}/{LONG_B}/chapter}}\n"
                    "After the include.\n" + TAIL,
        f"{LONG_A}/{LONG_B}/chapter.tex": "\\section{Chapter}\nSome text.\n\\undefinedcmd\nMore text.\n",
    },
    "missing_package": {  # error: main.tex line 2
        "main.tex": "\\documentclass{article}\n\\usepackage{nonexistentpkg}\n\\begin{document}\nHi.\n" + TAIL,
    },
    "refs_and_cites": {  # \ref warning on line 3, \cite warning on line 4
        "main.tex": HEAD + "See Section~\\ref{sec:nolabel}.\nAs shown by \\cite{nokey}.\n" + TAIL,
    },
    "overfull": {  # hbox in vertical mode ends on line 5; paragraph starts on line 7
        "main.tex": HEAD + "Text before.\n\n\\hbox to 10pt{\\rule{100pt}{1pt}}\n\n"
                    "Words words \\mbox{\\rule{500pt}{1pt}} words\nmore words.\n\n" + TAIL,
    },
    "package_warning": {  # \PackageWarning on line 3 with a (foo) continuation line
        "main.tex": HEAD + "\\PackageWarning{foo}{First line of the warning\\MessageBreak "
                    "second line of the warning}\n" + TAIL,
    },
    # Underfull display with an unbalanced "(" in an \input file (not reported);
    # \ref warnings: sub/a.tex line 4, main.tex line 5.
    "underfull_paren": {
        "main.tex": HEAD + "Intro.\n\\input{sub/a}\nBack in main: \\ref{inmain}.\n" + TAIL,
        "sub/a.tex": "\\par\n\\hbox to 300pt{Aside (the start of}\n\\par\nSee~\\ref{ina}.\n",
    },
    # \PackageError whose context line has an unbalanced "(": error b.tex line 2, then \ref warnings
    # b.tex line 3 and main.tex line 4.
    "package_error": {
        "main.tex": HEAD + "\\input{b}\nBack: \\ref{inmain}.\n" + TAIL,
        "b.tex": "Start of b.\n\\PackageError{foo}{Broke (badly}{Try again}\nAfter~\\ref{inb}.\n",
    },
    # \PackageError with a \MessageBreak continuation holding "(": error d.tex line 2, then \ref
    # warnings d.tex line 3 and main.tex line 4.
    "package_error_break": {
        "main.tex": HEAD + "\\input{d}\nBack: \\ref{inmain}.\n" + TAIL,
        "d.tex": "Start of d.\n\\PackageError{foo}{Broke\\MessageBreak more (badly}{Some help}\nAfter~\\ref{ind}.\n",
    },
    # Undefined macro inside a macro whose argument starts with "(": the second context line is
    # indented and holds a "(". Error e.tex line 2, then \ref warnings e.tex line 3 and main.tex line 4.
    "indented_paren": {
        "main.tex": HEAD + "\\input{e}\nBack: \\ref{inmain}.\n" + TAIL,
        "e.tex": "\\newcommand{\\foo}[1]{#1}\n\\foo{\\bad (left}\nAfter~\\ref{ine}.\n",
    },
    # Runaway argument with "(" in the runaway text, in c.tex: error c.tex line 3 (the blank line that
    # ends the paragraph); \ref warnings c.tex line 4 and main.tex line 4.
    "runaway": {
        "main.tex": HEAD + "\\input{c}\nBack: \\ref{inmain}.\n" + TAIL,
        "c.tex": "\\newcommand*{\\foo}[1]{#1}\n\\foo{abc (def\n\nNext~\\ref{inc}.\n",
    },
    # Path long enough for three LuaLaTeX segments: error LONG3 line 3, \ref warning LONG3 line 4.
    "long_path": {
        "main.tex": HEAD + f"\\input{{{LONG_A}/{LONG_B}/{LONG_C}/chapter}}\n" + TAIL,
        f"{LONG_A}/{LONG_B}/{LONG_C}/chapter.tex": "\\section{Chapter}\nSome text.\n\\undefinedcmd\nSee~\\ref{inlong}.\n",
    },
    # File names with parentheses: ch (final)/a(1).tex has a \ref warning on line 2; chapter (1).tex
    # has an error on line 2; main.tex has a \ref warning on line 5.
    "paren_filename": {
        "main.tex": HEAD + "\\input{\"ch (final)/a(1)\"}\n\\input{\"chapter (1)\"}\nBack: \\ref{inmain}.\n" + TAIL,
        "ch (final)/a(1).tex": "In a.\nSee~\\ref{ina}.\n",
        "chapter (1).tex": "In chapter.\n\\undefinedcmd\n",
    },
    "nested_inputs": {  # error in the third-level file line 2; \ref warning back in main.tex line 5
        "main.tex": HEAD + "Level one text.\n\\input{sub one/second}\nAfter the inputs: \\ref{lost}.\n" + TAIL,
        "sub one/second.tex": "Second level.\n\\input{sub one/sub two/third}\nBack in second.\n",
        "sub one/sub two/third.tex": "Third level start.\n"
                                     "Text with an open parenthesis ( before \\badmacro and more text.\n"
                                     "Third level end.\n",
    },
}

BROKEN_BIB = "@article{good,\n  author = {A. Author}\n  title = {Missing comma above},\n  year = {2020}\n}\n"
BIB_CASES: dict[str, dict[str, str]] = {  # pdfLaTeX only; the .blg is the fixture
    "bibtex_broken": {
        "main.tex": HEAD + "Cite \\cite{good}.\n\\bibliographystyle{plain}\n\\bibliography{refs}\n" + TAIL,
        "refs.bib": BROKEN_BIB,
    },
    "biber_broken": {
        "main.tex": "\\documentclass{article}\n\\usepackage[backend=biber]{biblatex}\n"
                    "\\addbibresource{refs.bib}\n\\begin{document}\nCite \\cite{good}.\n"
                    "\\printbibliography\n" + TAIL,
        "refs.bib": BROKEN_BIB,
    },
}


def _scrub(text: str, base: Path, pad: bool) -> str:
    """Replace the temp folder with <TMP> and the home folder with <HOME>.

    MiKTeX mixes slash styles inside one path, so either slash is accepted between folder names.
    With pad=True the replacement keeps the matched length (filled with "_"), so LuaTeX's
    character-count wrapping stays as it was.
    """
    for folder, label in ((base, "<TMP>"), (Path.home(), "<HOME>")):  # temp is under home: first
        names = [p.rstrip("\\/") for p in folder.resolve().parts]
        rx = re.compile(r"[\\/]".join(re.escape(n) for n in names), re.IGNORECASE)
        text = rx.sub((lambda m: label.ljust(len(m.group(0)), "_")) if pad else label, text)
    return text


def sanitise(text: str, base: Path, engine: str) -> str:
    """Scrub paths. For LuaLaTeX, scrub the logical lines (wrapped paths too), then restore the breaks."""
    text = text.replace("\r\n", "\n")
    if engine != "lualatex":
        return _scrub(text, base, pad=False)
    lines = text.split("\n")
    wrapped = [len(l) in LUA_WIDTHS for l in lines]
    joined, breaks = "", []
    for i, (line, w) in enumerate(zip(lines, wrapped)):
        joined += line
        if i == len(lines) - 1:
            break
        if w:
            breaks.append(len(joined))
        else:
            joined += "\n"
    joined = _scrub(joined, base, pad=True)
    for pos in reversed(breaks):
        joined = joined[:pos] + "\n" + joined[pos:]
    return joined


def compile_case(base: Path, name: str, files: dict[str, str], engine: str) -> Path:
    # Short folder names keep the long-path case under Windows' 260-character limit.
    work = base / f"w{len(list(base.iterdir()))}"
    proj, out = work / "p", work / "o"
    for rel, content in files.items():
        p = proj / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content.encode("utf-8"))
    out.mkdir(parents=True)
    # \include writes <dir>/<file>.aux under the output folder, which must already have <dir>.
    for rel in files:
        if rel.endswith(".tex") and "/" in rel:
            (out / Path(rel).parent).mkdir(parents=True, exist_ok=True)
    cmd = build_command(proj, "main.tex", engine, "restricted", out)
    here = os.getcwd()
    os.chdir(cmd.cwd)  # run_tool has no cwd argument; this script is single-threaded
    try:
        res = run_tool(cmd.argv, TIMEOUT_S, cmd.env)
    finally:
        os.chdir(here)  # otherwise the temp folder can't be removed
    if res.timed_out:
        raise SystemExit(f"{name}.{engine}: timed out")
    print(f"{name}.{engine}: exit {res.returncode}")
    if not (out / "main.log").exists():
        raise SystemExit(f"{name}.{engine}: no main.log\n{res.output[-2000:]}")
    return out


def main(only: list[str]) -> None:
    base = Path(tempfile.mkdtemp(prefix="sc "))
    try:
        for name, files in CASES.items():
            if only and name not in only:
                continue
            for engine in ENGINES:
                out = compile_case(base, name, files, engine)
                log = (out / "main.log").read_text(encoding="utf-8", errors="replace")
                (HERE / f"{name}.{engine}.log").write_bytes(sanitise(log, base, engine).encode("utf-8"))
        for name, files in BIB_CASES.items():
            if only and name not in only:
                continue
            out = compile_case(base, name, files, "pdflatex")
            blg = (out / "main.blg").read_text(encoding="utf-8", errors="replace")
            (HERE / f"{name}.pdflatex.blg").write_bytes(sanitise(blg, base, "pdflatex").encode("utf-8"))
    finally:
        shutil.rmtree(base, ignore_errors=True)
    leftovers = [p.name for p in HERE.glob("*.log") if re.search(r"Temp[\\/]sc ", p.read_text(encoding="utf-8"))]
    if leftovers:
        raise SystemExit(f"temp path not replaced in: {leftovers}")


if __name__ == "__main__":
    main(sys.argv[1:])
