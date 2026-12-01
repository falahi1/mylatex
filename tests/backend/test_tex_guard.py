import ast
import subprocess
import sys
from pathlib import Path

import pytest

STUDIO = Path(__file__).resolve().parents[2] / "backend" / "studio"


def _modules_using_subprocess() -> set[str]:
    """Paths (relative to backend/studio) of modules that import subprocess."""
    found = set()
    for py in STUDIO.rglob("*.py"):
        for node in ast.walk(ast.parse(py.read_text(encoding="utf-8-sig"))):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            if any(n == "subprocess" or n.startswith("subprocess.") for n in names):
                found.add(py.relative_to(STUDIO).as_posix())
    return found


def test_guard_refuses_an_engine_without_the_flag():
    with pytest.raises(AssertionError):
        subprocess.Popen(["pdflatex", "x.tex"])


def test_guard_refuses_kpsewhich_without_the_flag():
    with pytest.raises(AssertionError):
        subprocess.Popen(["kpsewhich", "natbib.sty"])


def test_guard_refuses_direct_bibtex_and_latexmk_without_the_flag():
    with pytest.raises(AssertionError):
        subprocess.Popen(["bibtex", "main"])
    with pytest.raises(AssertionError):
        subprocess.Popen(["latexmk", "-pdf", "main.tex"])
    with pytest.raises(AssertionError):
        subprocess.Popen(["latexmk", "-pdflatex=pdflatex %O %S", "main.tex"])


def test_guard_refuses_latexmk_unless_every_program_it_starts_has_the_installer_off():
    engine = "-pdflatex=pdflatex --disable-installer %O %S"
    with pytest.raises(AssertionError):
        subprocess.Popen(["latexmk", engine, "main.tex"])  # its kpsewhich and bibtex would have it on
    with pytest.raises(AssertionError):
        subprocess.Popen(["miktex", "packages", "list"])
    with pytest.raises(AssertionError):
        subprocess.Popen(["makeindex", "x.idx"])


def test_guard_lets_version_checks_and_other_programs_through():
    # A missing directory makes the start fail with FileNotFoundError, which proves the guard let it pass.
    with pytest.raises(FileNotFoundError):
        subprocess.Popen(["no-such-dir\\pdflatex", "--version"])
    subprocess.run([sys.executable, "-c", "pass"], check=True)


def test_no_other_module_starts_tex_directly():
    # instance.py only launches the Edge app window; dialogs/__init__.py only starts the Python
    # folder-picker child. Neither starts a TeX program.
    assert _modules_using_subprocess() <= {"tex/invoke.py", "build/jobobject.py", "instance.py",
                                           "dialogs/__init__.py"}
