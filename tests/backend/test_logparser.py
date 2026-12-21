import json
import textwrap
import time
from pathlib import Path

import pytest

from studio.diagnostics.logparser import parse_log

FIXTURES = Path(__file__).parent / "fixtures" / "logs"
CASES = sorted(FIXTURES.glob("*.log"))


@pytest.mark.parametrize("log", CASES, ids=lambda p: p.stem)
def test_golden_corpus(log):
    case, engine = log.stem.split(".")
    expected = json.loads((FIXTURES / f"{case}.expected.json").read_text(encoding="utf-8"))
    got = [{"severity": p.severity, "category": p.category, "file": p.file, "line": p.line}
           for p in parse_log(log.read_text(encoding="utf-8", errors="replace"), engine)]
    assert got == expected[engine]


def test_corpus_is_complete():
    assert len(CASES) == 42 and len(list(FIXTURES.glob("*.blg"))) == 2


def test_corpus_has_no_personal_or_temp_paths():
    for f in [*FIXTURES.glob("*.log"), *FIXTURES.glob("*.blg"), *FIXTURES.glob("*.json")]:
        text = f.read_text(encoding="utf-8", errors="replace").lower()
        assert "c:\\users\\" not in text and "c:/users/" not in text, f.name
        assert "studio corpus" not in text, f.name


def test_undefined_macro_names_the_macro():
    ps = parse_log("main.tex:3: Undefined control sequence.\nl.3 \\undefinedcmd\n", "pdflatex")
    assert ps[0].category == "latex_error" and ps[0].line == 3 and "\\undefinedcmd" in ps[0].message


def test_missing_package_carries_the_file():
    ps = parse_log("! LaTeX Error: File `natbib.sty' not found.\n", "pdflatex")
    assert (ps[0].category, ps[0].detail) == ("missing_package", {"file": "natbib.sty"})


def test_missing_package_with_line_prefix_and_missing_data_file():
    ps = parse_log("main.tex:2: LaTeX Error: File `x.cls' not found.\n"
                   "./main.tex:5: LaTeX Error: File `fig.png' not found.\n", "pdflatex")
    assert [(p.category, p.file, p.line, p.detail) for p in ps] == [
        ("missing_package", "main.tex", 2, {"file": "x.cls"}),
        ("missing_file", "main.tex", 5, {"file": "fig.png"})]


def test_locked_pdf_is_recognised():
    ps = parse_log("main.tex:4: I can't write on file `main.pdf'.\n", "pdflatex")
    assert ps[0].category == "locked_output" and ps[0].detail == {"file": "main.pdf"}


def test_lualatex_wrapped_path_is_rejoined():
    long = "a_rather_long_directory_name_to_force_log_wrapping/" * 2 + "sub.tex"
    wrapped = "\n".join(textwrap.wrap(f"{long}:2: Undefined control sequence.", 79,
                                      break_long_words=True, break_on_hyphens=False))
    assert parse_log(wrapped + "\n", "lualatex")[0].file == long


def test_unknown_bang_lines_are_kept():
    assert parse_log("! Something nobody has seen.\n", "pdflatex")[0].message == "Something nobody has seen."


def test_duplicates_across_passes_collapse():
    line = "LaTeX Warning: Citation `k' on page 1 undefined on input line 4.\n"
    assert len(parse_log("(./main.tex\n" + line + line + ")\n", "pdflatex")) == 1


def test_parentheses_in_text_do_not_derail_the_file_stack():
    text = ("(./main.tex (./ch/one.tex\nsome (unbalanced text\n"
            "LaTeX Warning: Citation `k' on page 1 undefined on input line 2.\n")
    assert parse_log(text, "pdflatex")[0].file == "ch/one.tex"


def test_error_context_parenthesis_does_not_pop_the_wrong_file():
    text = ("(./main.tex (./a.tex\n./a.tex:2: Undefined control sequence.\n"
            "l.2 text ( \\bad\n               more\n\n)\n"
            "LaTeX Warning: Reference `r' on page 1 undefined on input line 9.\n")
    ps = parse_log(text, "pdflatex")
    assert [(p.file, p.line) for p in ps] == [("a.tex", 2), ("main.tex", 9)]


def test_paths_with_spaces_quoted_or_not():
    plain = "(./main.tex (./sub one/two.tex [1]\nLaTeX Warning: Reference `r' on page 1 undefined on input line 3.\n"
    quoted = '(./main.tex ("./sub one/two.tex"\nLaTeX Warning: Reference `r\' on page 1 undefined on input line 3.\n'
    assert parse_log(plain, "pdflatex")[0].file == "sub one/two.tex"
    assert parse_log(quoted, "lualatex")[0].file == "sub one/two.tex"


def test_windows_paths_are_normalised():
    text = "(.\\ch\\one.tex\nLaTeX Warning: Reference `r' on page 1 undefined on input line 3.\n"
    assert parse_log(text, "pdflatex")[0].file == "ch/one.tex"


def test_package_warning_is_joined_with_line():
    ps = parse_log("(./main.tex\nPackage foo Warning: First part\n(foo)                second part on input line 3.\n\n",
                   "pdflatex")
    assert (ps[0].category, ps[0].line, ps[0].message) == ("package_warning", 3, "First part second part on input line 3.")


def test_font_warning_overfull_and_fatal():
    text = ("(./main.tex\nLaTeX Font Warning: Font shape `OT1/cmr/m/n' undefined\n(Font)              using other.\n\n"
            "Overfull \\hbox (159.00049pt too wide) in paragraph at lines 5--6\n[]\\OT1/cmr/m/n/10 text (x\n\n"
            "Overfull \\hbox (1.0pt too wide) detected at line 8\n\n"
            "main.tex:3:  ==> Fatal error occurred, no output PDF file produced!\n")
    ps = parse_log(text, "pdflatex")
    assert [(p.category, p.line) for p in ps] == [("font", None), ("overfull", 5), ("overfull", 8), ("fatal", 3)]
    assert ps[0].severity == "warning" and ps[3].severity == "error"


def test_underfull_boxes_are_not_reported():
    assert parse_log("Underfull \\hbox (badness 10000) in paragraph at lines 5--6\n\n", "pdflatex") == []


def test_huge_log_is_capped_quickly():
    t = time.time()
    parse_log("x\n" * (30 * 1024 * 1024 // 2), "pdflatex")
    assert time.time() - t < 10


# ---- fix round 1 ----------------------------------------------------------------------------

REF = "LaTeX Warning: Reference `r' on page 1 undefined on input line 9.\n"


def _chunks(s, width):
    return "\n".join(s[i:i + width] for i in range(0, len(s), width))


LONG3 = ("a_rather_long_directory_name_to_force_log_wrapping/another_rather_long_directory_name_for_wrapping/"
         "and_yet_a_third_long_directory_name_to_force_three_segment_wrapping/chapter.tex")


def test_three_segment_wrap_on_an_error_line():
    line = f"./{LONG3}:3: Undefined control sequence."
    assert len(line) > 160
    ps = parse_log(_chunks(line, 80) + "\nl.3 \\bad\n", "lualatex")
    assert (ps[0].file, ps[0].line) == (LONG3, 3)


def test_three_segment_wrap_on_a_file_open_line():
    text = _chunks(f"(./{LONG3}", 79) + "\n" + REF
    assert parse_log(text, "lualatex")[0].file == LONG3


_W79 = "x" * 79
_W80 = "y" * 80
_NEXT_OPEN = "(./aaa.tex"


@pytest.mark.parametrize("first,second,check", [
    ("LaTeX Font Info:" + " " * 63, "./main.tex:3: Undefined control sequence.\nl.3 \\bad", lambda ps: ps[0].line == 3),
    (_W79, "! Something unknown.", lambda ps: ps[0].message == "Something unknown."),
    (_W80, "./main.tex:3: Oops.", lambda ps: ps[0].file == "main.tex"),
    ("(./" + "a" * 72 + ".tex", "./" + "a" * 72 + ".tex:3: Oops.", lambda ps: ps[0].file == "a" * 72 + ".tex"),
    (_W79, REF.strip(), lambda ps: ps[0].category == "undefined_reference"),
    (_W80, "Overfull \\hbox (1pt too wide) detected at line 4", lambda ps: ps[0].category == "overfull"),
    (_W79, "", None),
])
def test_a_real_line_of_wrap_width_does_not_glue_to_the_next(first, second, check):
    assert len(first) in (79, 80)
    if check is None:  # blank line then a message
        check = lambda ps: ps[0].file == "main.tex"  # noqa: E731
        second = "\n./main.tex:3: Oops."
    ps = parse_log(f"(./main.tex\n{first}\n{second}\n", "lualatex")
    assert check(ps)


def test_warning_at_wrap_width_does_not_swallow_the_next_file_open():
    warn = "LaTeX Warning: Reference `" + "k" * 30 + "' on page 1 undefined on input line 4."
    warn = warn.ljust(79, " ") if len(warn) < 79 else warn
    text = f"(./main.tex\n{warn[:79]}\n(./next.tex\n{REF}"
    assert [p.file for p in parse_log(text, "lualatex")] == ["main.tex", "next.tex"]


@pytest.mark.parametrize("line,message", [
    ("!pdfTeX error: pdflatex.exe (file ./fig.pdf): cannot find image file", "pdfTeX error: pdflatex.exe (file ./fig.pdf): cannot find image file"),
    ("!LuaTeX error: unexpected", "LuaTeX error: unexpected"),
    ("!", "Unknown error"),
])
def test_bang_lines_without_a_space_are_kept(line, message):
    ps = parse_log(f"(./main.tex\n{line}\n", "pdflatex")
    assert (ps[0].category, ps[0].message, ps[0].file) == ("latex_error", message, "main.tex")


def test_pdftex_error_ends_at_the_fatal_line():
    # The fatal row itself is dropped because an error is listed.
    ps = parse_log("!pdfTeX error: x (file ./fig.pdf): cannot find image file\n!  ==> Fatal error occurred, no output PDF file produced!\n", "pdflatex")
    assert [p.category for p in ps] == ["latex_error"] and "Fatal" not in ps[0].raw_excerpt


@pytest.mark.parametrize("line,file", [
    ("./ch/intro:3: Undefined control sequence.", "ch/intro"),
    ("./a.markdownfile:3: Oops.", "a.markdownfile"),
])
def test_prefix_without_extension_or_with_a_long_one(line, file):
    ps = parse_log(line + "\n", "pdflatex")
    assert (ps[0].file, ps[0].line) == (file, 3)


def test_prose_that_looks_like_a_prefix_is_not_an_error():
    assert parse_log("See section.2:3: for more\nsee manual.txt:4: for more\n", "pdflatex") == []


def test_prefix_with_spaces_and_parentheses_matches_the_open_file():
    text = "(./main.tex (./chapter (1).tex\nchapter (1).tex:2: Undefined control sequence.\nl.2 \\bad\n\n)\n" + REF
    assert [(p.file, p.line) for p in parse_log(text, "pdflatex")] == [("chapter (1).tex", 2), ("main.tex", 9)]


def test_underfull_display_with_open_parenthesis_does_not_leak():
    text = ("(./main.tex (./a.tex\nUnderfull \\hbox (badness 10000) detected at line 2\n"
            "\\OT1/cmr/m/n/10 Aside (the start of\n\n)\n" + REF)
    ps = parse_log(text, "pdflatex")
    assert [(p.category, p.file) for p in ps] == [("undefined_reference", "main.tex")]


def test_underfull_display_with_stray_close_does_not_pop_a_file():
    text = ("(./main.tex (./a.tex\nUnderfull \\hbox (badness 10000) detected at line 2\n"
            "end of aside) more\n\n! LaTeX Error: File `gone.tex' not found.\n")
    ps = parse_log(text, "pdflatex")
    assert [(p.category, p.file) for p in ps] == [("missing_file", "a.tex")]


@pytest.mark.parametrize("context,after", [
    ("l.3 1) first item\n                 more", "a.tex"),
    ("l.3 ... (open\n               more", "main.tex"),
])
def test_latex_error_context_is_not_scanned(context, after):
    closing = ")\n" if after == "main.tex" else ""
    text = ("(./main.tex (./a.tex\n! LaTeX Error: Something.\n\nSee the LaTeX manual.\n"
            "Type  H <return>  for immediate help.\n ...\n" + context + "\n\n" + closing + REF)
    ps = parse_log(text, "pdflatex")
    assert (ps[0].file, ps[0].line) == ("a.tex", 3)
    assert ps[1].file == after


def test_package_error_context_is_not_scanned():
    text = ("(./main.tex (./a.tex\n! Package foo Error: Broke (badly.\n\nSee the foo package documentation.\n"
            "Type  H <return>  for immediate help.\n ...\nl.2 \\PackageError{foo}{Broke (badly}\n\n)\n" + REF)
    ps = parse_log(text, "pdflatex")
    assert [(p.file, p.line) for p in ps] == [("a.tex", 2), ("main.tex", 9)]


def test_runaway_text_is_not_scanned():
    text = ("(./main.tex (./a.tex\nRunaway argument?\n{abc (def \\par \n! Paragraph ended before \\foo was complete.\n"
            "<to be read again> \n                   \\par \nl.3 \n\n)\n" + REF)
    ps = parse_log(text, "pdflatex")
    assert [(p.file, p.line) for p in ps] == [("a.tex", 3), ("main.tex", 9)]


@pytest.mark.parametrize("opening,file", [
    ("(./ch (final)/a(1).tex", "ch (final)/a(1).tex"),
    ("(./a(1).tex", "a(1).tex"),
    ("(./ch.tex Loading chapter one", "ch.tex"),
    ("(./ch.tex Loading (draft) now", "ch.tex"),
    ("see (the manual, version 1.2", "main.tex"),
    ("and (/or something", "main.tex"),
])
def test_open_file_tokens(opening, file):
    ps = parse_log(f"(./main.tex {opening}\n{REF}", "pdflatex")
    assert ps[0].file == file


def test_parenthesis_heavy_log_is_linear():
    def best_of_3(n):
        log = "(" * (2 * 1024 * 1024 * n) + "\n" + "(a b\n" * (300_000 * n)
        runs = []
        for _ in range(3):
            t = time.perf_counter()
            parse_log(log, "pdflatex")
            runs.append(time.perf_counter() - t)
        return min(runs)

    t_n, t_2n = best_of_3(1), best_of_3(2)
    # A linear parser gives a ratio near 2, a quadratic one near 4.
    assert t_2n / t_n < 3.0


# ---- fix round 2 ----------------------------------------------------------------------------

@pytest.mark.parametrize("opening,name", [
    ("(./main.tex (report.v2", "report.v2 final.tex"),
    ("(./main.tex", "Dr.Smith notes.tex"),
    ("(./main.tex", "report.v2 (1).tex"),
    ("(./main.tex", "my notes.1st"),
    ("(./main.tex", "a(b c.tex"),
    ("(./main.tex", "a)b c.tex"),
    ("(./main.tex", "a ((1)) b.tex"),
    ("(./main.tex", "ch/intro"),
])
def test_prefixed_error_with_odd_name_is_kept_when_the_context_confirms_it(opening, name):
    text = f"{opening}\n{name}:3: Undefined control sequence.\nl.3 \\bad\n"
    ps = parse_log(text, "pdflatex")
    assert [(p.category, p.file, p.line) for p in ps] == [("latex_error", name, 3)]
    assert "\\bad" in ps[0].message


def test_stray_close_before_a_spaced_name_does_not_drop_the_error():
    text = "(./main.tex (my file.tex\nend of aside) more\nmy file.tex:3: Undefined control sequence.\nl.3 \\bad\n"
    assert [(p.file, p.line) for p in parse_log(text, "pdflatex")] == [("my file.tex", 3)]


def test_prefix_needs_the_matching_context_line():
    assert parse_log("See section.2:3: for more\nl.4 text\n", "pdflatex") == []
    assert parse_log("(./main.tex\nmy notes.1st:3: Oops.\n", "pdflatex") == []


@pytest.mark.parametrize("text", [
    "!pdfTeX error: x (file ./fig.pdf): cannot find image file\n==> Fatal error occurred, no output PDF file produced!\n",
    "!pdfTeX error: x (file ./fig.pdf): cannot find image file\n ==> Fatal error occurred, no output PDF file produced!\n",
    "! Foo.\n\n==> Fatal error occurred, no output PDF file produced!\n",
])
def test_an_error_block_ends_at_the_fatal_line(text):
    # The fatal row itself is dropped because an error is listed.
    ps = parse_log("(./main.tex\n" + text, "pdflatex")
    assert [p.category for p in ps] == ["latex_error"] and "Fatal" not in ps[0].raw_excerpt


_WIDE_ERROR = "./" + "d" * 60 + ".tex:3: Undefined control sequence."
_W79 = "x" * 79


@pytest.mark.parametrize("first,second,check", [
    ("./" + "d" * 43 + ".tex:3: Undefined control sequence.",
     "l.3 \\bad", lambda ps: (ps[0].message, ps[0].line) == ("Undefined control sequence: \\bad", 3)),
    ("! " + "u" * 77, "l.3 text", lambda ps: ps[0].line == 3),
    ("Package foo Info: ".ljust(79, "."), ")", lambda ps: ps[0].file == "main.tex"),
    ("Package foo Info: ".ljust(79, "."), ") (./b.tex", lambda ps: ps[0].file == "b.tex"),
    ("Package foo Info: ".ljust(79, "."), " (./b.tex", lambda ps: ps[0].file == "b.tex"),
    (_W79, "==> Fatal error occurred, no output PDF file produced!", lambda ps: ps[0].category == "fatal"),
])
def test_wide_line_is_not_glued_to_context_close_open_or_fatal(first, second, check):
    assert len(first) in (79, 80)
    tail = "\n" + REF if second.startswith((")", " (")) else "\n"
    text = f"(./main.tex (./a.tex\n{first}\n{second}{tail}"
    if second.startswith("l.3"):
        text = f"(./main.tex\n{first}\n{second}\n"
    ps = parse_log(text, "lualatex")
    assert check(ps)


@pytest.mark.parametrize("folder,line", [
    ("LaTeX notes", "LaTeX notes/ch.tex:3: Undefined control sequence."),
    ("Class notes", "Class notes/ch.tex:3: Undefined control sequence."),
    ("Package notes", "Package notes/ch.tex:3: Undefined control sequence."),
])
def test_wrap_before_a_folder_named_like_a_message_is_joined(folder, line):
    head = "./projects/" + "m" * 68  # 79 wide
    assert len(head) == 79
    ps = parse_log(f"{head}\n{line}\nl.3 \\bad\n", "lualatex")
    assert ps[0].file == "projects/" + "m" * 68 + line.split(":")[0]


def test_wrap_before_a_class_named_folder_keeps_the_open_file():
    head = "(./" + "m" * 76
    assert len(head) == 79
    ps = parse_log(f"{head}\nClass notes/ch.tex\n{REF}", "lualatex")
    assert ps[0].file == "m" * 76 + "Class notes/ch.tex"


@pytest.mark.parametrize("context,expected", [
    ("l.2 1) first item", ["a.tex", "a.tex"]),
    ("l.2 ... (open", ["a.tex", "main.tex"]),
])
def test_multiline_package_error_continuation_does_not_end_the_block(context, expected):
    closing = ")\n" if expected[1] == "main.tex" else ""
    text = ("(./main.tex (./a.tex\na.tex:2: Package foo Error: Broke\n(foo)                more.\n\n"
            "See the foo package documentation for explanation.\nType  H <return>  for immediate help.\n ...\n"
            f"{context}\n\n{closing}{REF}")
    ps = parse_log(text, "pdflatex")
    assert [(p.file, p.line) for p in ps] == [("a.tex", 2), (expected[1], 9)]


def test_continuation_with_an_open_parenthesis_is_not_scanned():
    text = ("(./main.tex (./a.tex\na.tex:2: Package foo Error: Broke\n(foo)                (badly.\n\n"
            "See the foo package documentation for explanation.\n ...\nl.2 \\x\n\n)\n" + REF)
    assert [p.file for p in parse_log(text, "pdflatex")] == ["a.tex", "main.tex"]


def test_bang_form_multiline_error_keeps_its_line():
    text = ("(./main.tex (./a.tex\n! Package foo Error: Broke\n(foo)                more.\n\n"
            "See the foo package documentation for explanation.\n ...\nl.2 \\x\n\n")
    ps = parse_log(text, "pdflatex")
    assert (ps[0].file, ps[0].line) == ("a.tex", 2)


@pytest.mark.parametrize("opening", [" (./b.tex", "(./b.tex"])
def test_error_without_context_stops_at_a_file_open(opening):
    text = f"(./main.tex\n! Foo.\n\n{opening}\n{REF}"
    assert [p.file for p in parse_log(text, "pdflatex")] == ["main.tex", "b.tex"]


def test_error_without_context_stops_at_the_second_blank_line():
    text = "(./main.tex\n! Foo.\n\nhelp one\n\nsome (text\n)\n" + REF
    assert [p.file for p in parse_log(text, "pdflatex")] == ["main.tex", "main.tex"]


_OPEN = "(./main.tex (./a.tex\n"
_TAIL = "\n)\n" + REF


@pytest.mark.parametrize("body", [
    "! Missing number, treated as zero.\n<to be read again> \n                   (\nl.3 \\setlength{\\x}{(3pt)}\n   more",
    "./a.tex:3: Missing number, treated as zero.\n<to be read again> \n                   (\nl.3 \\setlength{\\x}{(3pt)}\n   more",
    "! Undefined control sequence.\n<argument> \\bad \n                 (left)\nl.3 \\caption{\\bad (left)}\n   more",
    "./a.tex:3: Undefined control sequence.\n\\foo ->\\bad \n            (x\nl.3 \\foo\n   more",
    "! LaTeX Error: Foo\n               (y) more.\n\nSee the manual.\n ...\nl.3 x\n   more",
])
def test_indented_parenthesis_in_error_context_does_not_end_the_block(body):
    ps = parse_log(_OPEN + body + _TAIL, "pdflatex")
    assert [(p.file, p.line) for p in ps] == [("a.tex", 3), ("main.tex", 9)]
    if "\\foo" in body:
        assert ps[0].message == "Undefined control sequence: \\foo"


_REAL_ERROR = "! Undefined control sequence.\nl.3 \\bad\n\n"


@pytest.mark.parametrize("before", [
    "Dr.Smith notes:3: hello\n",
    "See section.2:3: for more\n",
    "Built at 12:3: hello\n",
])
def test_body_text_before_a_real_error_is_not_validated_by_its_context(before):
    ps = parse_log("(./main.tex\n" + before + _REAL_ERROR, "pdflatex")
    assert [(p.category, p.file, p.line) for p in ps] == [("latex_error", "main.tex", 3)]


def test_lookahead_stops_at_a_file_boundary():
    text = "(./main.tex\nDr.Smith notes:3: hello\n)\n(./b.tex\nb.tex:3: Undefined control sequence.\nl.3 \\bad\n"
    assert [(p.file, p.line) for p in parse_log(text, "pdflatex")] == [("b.tex", 3)]


@pytest.mark.parametrize("text", [
    "a b:" + "9" * 5000 + ": x\n",
    "(./main.tex\na b:3: x\nl." + "9" * 5000 + " y\n",
    "(./main.tex\nmain.tex:" + "9" * 5000 + ": x\n",
    "(./main.tex\nLaTeX Warning: Reference `r' on page 1 undefined on input line " + "9" * 5000 + ".\n",
    "(./main.tex\nOverfull \\hbox (1pt too wide) detected at line " + "9" * 5000 + "\n",
])
def test_very_long_digit_strings_do_not_crash_or_become_line_numbers(text):
    for p in parse_log(text, "pdflatex"):
        assert p.line is None or p.line < 10**9
    assert not [p for p in parse_log(text, "pdflatex") if p.category == "latex_error"]


def test_prefix_form_and_star_form_stop_at_a_file_open():
    for header in ("main.tex:3: Foo.\n<*> main.tex\n", "main.tex:3: Foo.\n"):
        text = f"(./main.tex\n{header}\n (./b.tex\n{REF}"
        assert [p.file for p in parse_log(text, "pdflatex")][-1] == "b.tex"


@pytest.mark.parametrize("quote_open", ["`", "'"])
@pytest.mark.parametrize("what,category", [("Citation", "undefined_citation"), ("Reference", "undefined_reference")])
def test_undefined_citation_and_reference_take_both_quote_forms(quote_open, what, category):
    # biblatex prints straight quotes: "Citation 'nokey' on page 1 undefined" [T]
    text = f"(./main.tex\nLaTeX Warning: {what} {quote_open}nokey' on page 1 undefined on input line 12.\n)\n"
    p = parse_log(text, "pdflatex")[0]
    assert (p.category, p.line) == (category, 12)


# Real pdfLaTeX log text for \input{zz_nodef.def}, a file that is not installed [T].
NO_DEF = ("(./main.tex\n! LaTeX Error: File `zz_nodef.def' not found.\n\nType X to quit or <RETURN> to proceed,\n"
          "or enter new name. (Default extension: def)\n\nEnter file name: \nmain.tex:3: Emergency stop.\n<read *> \n"
          "         \nl.3 \\input{zz_nodef.def}\n                        ^^M\n"
          "*** (cannot \\read from terminal in nonstop modes)\n")


@pytest.mark.parametrize("ext", ["def", "fd", "clo", "ldf", "bbx", "cbx", "lbx", "dbx", "lua", "sty", "cls", "bst"])
def test_every_installable_kind_of_missing_file_is_a_missing_package(ext):
    p = parse_log(NO_DEF.replace("zz_nodef.def", f"zz_nodef.{ext}"), "pdflatex")[0]
    assert (p.category, p.detail) == ("missing_package", {"file": f"zz_nodef.{ext}"})


def test_a_missing_file_of_another_kind_stays_missing_file():
    p = parse_log(NO_DEF.replace("zz_nodef.def", "zz_nodef.tex"), "pdflatex")[0]
    assert p.category == "missing_file"


@pytest.mark.parametrize("engine,name", [
    ("pdflatex", "C:/Users/someone/outside/zz_abs.txt"), ("pdflatex", "../zz_up.txt"),
])
def test_an_openout_refused_by_miktex_is_write_blocked_not_a_lock(engine, name):
    # Real pdfLaTeX log text for \immediate\openout to an absolute path and to ../ in Restricted mode [T].
    text = (f"(./main.tex\n\\f=\\write3\nmain.tex:3: I can't write on file `{name}'.\n"
            "(Press Enter to retry, or Control-C to exit; default file extension is `.tex')\n"
            "Please type another output file name\nmain.tex:3: Emergency stop.\n<to be read again> \n"
            f"l.3 \\immediate\\openout\\f={name}\n")
    p = parse_log(text, engine)[0]
    assert (p.severity, p.category, p.detail) == ("warning", "write_blocked", {"file": name})


def test_a_name_lualatex_wrapped_is_still_write_blocked():
    # Real LuaLaTeX text: the path runs past the line and the closing quote is on the next line [T].
    text = ("(./main.tex\n./main.tex:3: I can't write on file `C:/Users/someone/AppData/Local/Temp/claude/x/scratch\n"
            "pad/outside/zz_abs.txt'.\nl.3 ...side/zz_abs.txt\n")
    p = parse_log(text, "lualatex")[0]
    assert (p.severity, p.category) == ("warning", "write_blocked")


def test_a_locked_output_file_is_still_locked_output():
    text = "(./main.tex\n! I can't write on file `main.pdf'.\n"
    assert parse_log(text, "pdflatex")[0].category == "locked_output"


def test_a_blocked_shell_command_is_a_warning_with_the_command():
    # Real pdfLaTeX log text for \immediate\write18{echo hi} with --disable-write18 [T].
    text = "(./main.tex\nLaTeX Font Info:    ... okay on input line 2.\nrunsystem(echo hi)...disabled.\n\n[1\n\n])\n"
    ps = parse_log(text, "pdflatex")
    assert [(p.severity, p.category, p.file, p.detail) for p in ps] == [
        ("warning", "shell_escape_blocked", "main.tex", {"command": "echo hi"})]


# Real pdfLaTeX log text after \end{document} was deleted (manual run 2026-11-17, file renamed). The line
# after "<*>" and the one before "Here is how much" hold only spaces.
NO_END = ("! Emergency stop.\n<*> ./my_cv.tex\n" + " " * 15 + "\n*** (job aborted, no legal \\end found)\n\n \n"
          "Here is how much of TeX's memory you used:\n 10593 strings out of 473523\n"
          " 72i,12n,79p,629b,497s stack positions out of 10000i,1000n,20000p,200000b,200000s\n\n"
          "!  ==> Fatal error occurred, no output PDF file produced!\n")


def test_a_missing_end_document_is_one_plain_problem_on_the_file_named():
    ps = parse_log(NO_END, "pdflatex")
    assert [(p.severity, p.category, p.file, p.line, p.message) for p in ps] == [
        ("error", "missing_end_document", "my_cv.tex", None, "The file ended before \\end{document}.")]
    assert "no legal \\end found" in ps[0].raw_excerpt
    assert "Here is how much" not in ps[0].raw_excerpt and "strings out of" not in ps[0].raw_excerpt


def test_a_missing_end_document_in_a_whole_log():
    # The clean corpus log up to the page that \end{document} would have shipped, then the main file ends.
    clean = (FIXTURES / "clean.pdflatex.log").read_text(encoding="utf-8")
    text = clean[:clean.index("\n[1\n") + 1] + ")\n" + NO_END.replace("./my_cv.tex", "./main.tex")
    assert [(p.category, p.file, p.line) for p in parse_log(text, "pdflatex")] == [
        ("missing_end_document", "main.tex", None)]


def test_a_quoted_name_on_the_star_line_is_unquoted():
    text = NO_END.replace("<*> ./my_cv.tex", '<*> "./my cv.tex"')
    assert parse_log(text, "pdflatex")[0].file == "my cv.tex"


def test_a_name_cut_short_on_the_star_line_is_not_a_file():
    # TeX shortens a long context line from the left with "...".
    text = NO_END.replace("<*> ./my_cv.tex", "<*> ...ng/folder/my_cv.tex")
    assert [(p.category, p.file) for p in parse_log(text, "pdflatex")] == [("missing_end_document", None)]


@pytest.mark.parametrize("text,excerpt", [
    # After the context: the spaces under "l.3" are its second half; a later line of spaces ends the block.
    ("! Undefined control sequence.\nl.3 \\x\n       \nHelp text.\n   \nNot part of it.\n",
     "! Undefined control sequence.\nl.3 \\x\n       \nHelp text."),
    # Before it: a line of spaces after an empty line is the second blank line.
    ("! Emergency stop.\n<*> ./main.tex\n" + " " * 14 + "\n*** Help.\n\n \nNot part of it.\n",
     "! Emergency stop.\n<*> ./main.tex\n" + " " * 14 + "\n*** Help.\n"),
])
def test_a_line_of_spaces_ends_an_error_block_like_an_empty_one(text, excerpt):
    assert parse_log("(./main.tex\n" + text, "pdflatex")[0].raw_excerpt == excerpt


def test_memory_statistics_are_never_in_an_excerpt():
    text = ("(./main.tex\n! Emergency stop.\n<*> ./main.tex\nHere is how much of TeX's memory you used:\n"
            " 239 strings out of 473523\n")
    assert parse_log(text, "pdflatex")[0].raw_excerpt == "! Emergency stop.\n<*> ./main.tex"


def test_the_fatal_row_is_kept_only_when_no_other_error_is_listed():
    fatal = "!  ==> Fatal error occurred, no output PDF file produced!\n"
    warning = "(./main.tex\nLaTeX Warning: Reference `x' on page 1 undefined on input line 3.\n)\n"
    assert [p.category for p in parse_log(warning + fatal, "pdflatex")] == ["undefined_reference", "fatal"]
    error = "(./main.tex\n./main.tex:3: Undefined control sequence.\nl.3 \\x\n\n)\n"
    assert [p.category for p in parse_log(error + fatal, "pdflatex")] == ["latex_error"]


# pdfLaTeX breaks the error line at 79 characters, here inside the line number.
def _engine_error_log(package: str) -> str:
    first = f"C:\\Program Files\\MiKTeX\\tex/latex/{package}\\{package}.sty:101: Fatal Package {package} Error: The"
    full = f"{first} {package} package requires either XeTeX or"
    wrapped = full[:79] + "\n" + full[79:]
    return ("(main.tex\n" + f"(C:\\Program Files\\MiKTeX\\tex/latex/{package}\\{package}.sty)\n\n" + full + "\n"
            f"({package})                      LuaTeX.\n({package})\n\nType <return> to continue.\n ...\n\n"
            "l.101 \\msg_fatal:nn {" + package + "} {cannot-use-pdftex}\n\n"
            "! Emergency stop.\n<*> main.tex\n\n"
            "!  ==> Fatal error occurred, no output PDF file produced!\n")


@pytest.mark.parametrize("package", ["fontspec", "unicode-math"])
def test_a_package_that_needs_xetex_or_luatex_is_engine_unsupported(package):
    ps = parse_log(_engine_error_log(package), "pdflatex")
    assert [(p.category, p.detail) for p in ps] == [("engine_unsupported", {"package": package})]


def test_unicode_math_under_pdflatex_is_engine_unsupported_as_miktex_prints_it():
    # unicode-math 0.8r's real message under pdfLaTeX [T: MiKTeX, 2026-12-21] differs from fontspec's.
    text = ("(./main.tex\nPackage: unicode-math 2023/08/13 v0.8r Unicode maths in XeLaTeX and LuaLaTeX\n\n\n"
            "! Package unicode-math Error: Cannot be run with pdftex!\n"
            "(unicode-math)                Use XeLaTeX or LuaLaTeX instead.\n\n"
            "Type <return> to continue.\n ...\n\n"
            "l.40 ...ror:nn {unicode-math} {unsupported-engine}\n\n"
            "LaTeX does not know anything more about this error, sorry.\n)\n")
    ps = parse_log(text, "pdflatex")
    assert [(p.category, p.detail) for p in ps] == [("engine_unsupported", {"package": "unicode-math"})]


def test_an_80_character_open_line_in_a_pdflatex_log_keeps_the_next_warning_in_its_file():
    name = "./chapters/" + "c" * (80 - len("(./chapters/.tex") - 0) + ".tex"
    open_line = "(" + name
    assert len(open_line) == 80
    text = f"(./main.tex\n{open_line}\nplain text line\nLaTeX Warning: Reference `k' on page 1 undefined on input line 4.\n"
    ps = parse_log(text, "pdflatex")
    assert [(p.category, p.file) for p in ps] == [("undefined_reference", name[2:])]
