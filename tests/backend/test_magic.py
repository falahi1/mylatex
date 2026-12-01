from studio.analysis.magic import MAGIC_LINES, Magic, read_magic


def test_read_magic():
    m = read_magic("% !TEX root = ../report.tex\n%!TeX TS-program = XeLaTeX\n")
    assert m == Magic(root="../report.tex", program="xelatex")


def test_first_match_of_each_key_wins():
    m = read_magic("% !TEX root = a.tex\n% !TEX root = b.tex\n% !TEX program = pdflatex\n% !TEX program = xelatex\n")
    assert m == Magic(root="a.tex", program="pdflatex")


def test_magic_after_line_20_ignored():
    text = "\n" * MAGIC_LINES + "% !TEX root = a.tex\n"
    assert read_magic(text) == Magic(root=None, program=None)
    assert read_magic("\n" * (MAGIC_LINES - 1) + "% !TEX root = a.tex\n").root == "a.tex"


def test_unknown_program_ignored():
    assert read_magic("% !TEX program = context\n").program is None
