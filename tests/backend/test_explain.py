from pathlib import Path

import pytest

from studio.diagnostics.explain import actions_for, explain
from studio.diagnostics.logparser import parse_log
from studio.diagnostics.problems import Problem

# (id, category, the message as logparser produces it from a real build; see tests/backend/test_explain_real.py)
SAMPLES = [
    ("undefined_command", "latex_error", "Undefined control sequence: \\undefinedthing"),
    ("undefined_command", "latex_error", "Undefined control sequence."),
    ("math_outside_math", "latex_error", "Missing $ inserted."),
    ("unbalanced_braces", "latex_error", "Missing } inserted."),
    ("unbalanced_braces", "latex_error", "Extra }, or forgotten $."),
    ("unbalanced_braces", "latex_error", "Too many }'s."),
    ("too_many_columns", "latex_error", "Extra alignment tab has been changed to \\cr."),
    ("stray_ampersand", "latex_error", "Misplaced alignment tab character &."),
    ("missing_package", "missing_package", "LaTeX Error: File `nopackagehere.sty' not found."),
    ("missing_file", "missing_file", "LaTeX Error: File `nofilehere.tex' not found."),
    ("unknown_environment", "latex_error", "LaTeX Error: Environment nonexistentenv undefined."),
    ("mismatched_end", "latex_error", "LaTeX Error: \\begin{itemize} on input line 4 ended by \\end{enumerate}."),
    ("nothing_to_end", "latex_error", "LaTeX Error: There's no line here to end."),
    ("missing_begin_document", "latex_error", "LaTeX Error: Missing \\begin{document}."),
    ("option_clash", "latex_error", "LaTeX Error: Option clash for package inputenc."),
    ("missing_number", "latex_error", "Missing number, treated as zero."),
    ("bad_unit", "latex_error", "Illegal unit of measure (pt inserted)."),
    ("runaway_argument", "latex_error", "Paragraph ended before \\foo was complete."),
    ("runaway_argument", "latex_error", "Runaway argument?"),
    ("already_defined", "latex_error", "LaTeX Error: Command \\section already defined."),
    ("preamble_only", "latex_error", "LaTeX Error: Can be used only in preamble."),
    ("float_misplaced", "latex_error", "LaTeX Error: Not in outer par mode."),
    ("float_misplaced", "latex_error", "LaTeX Error: Float(s) lost."),
    ("unicode_char", "latex_error", "LaTeX Error: Unicode character \u224d (U+224D)"),
    ("unicode_char", "latex_error", "LaTeX Error: Unicode character \u224d (U+224D) not set up for use with LaTeX."),
    ("needs_xetex_or_luatex", "engine_unsupported",
     "Fatal Package fontspec Error: The fontspec package requires either XeTeX or"),
]
IDS = sorted({s[0] for s in SAMPLES})

# Messages that are none of the 20.
OTHERS = [
    ("latex_error", "Package foo Error: Broke"),
    ("latex_error", "Emergency stop."),
    ("latex_error", "File ended while scanning use of \\emph ."),
    ("latex_error", "LaTeX Error: Unknown option `foo' for package `bar'."),
    ("latex_error", "LaTeX Error: Something's wrong--perhaps a missing \\item."),
    ("latex_error", "Double superscript."),
    ("latex_error", "Display math should end with $$."),
    ("latex_error", "Package babel Error: Unknown language `xx'."),
    ("latex_error", "Use of \\foo doesn't match its definition."),
    ("latex_error", "Misplaced \\noalign."),
    ("latex_error", "Too many unprocessed floats."),
    ("fatal", "Fatal error occurred, no output PDF file produced!"),
    ("latex_warning", "Undefined control sequence in a comment."),
    ("package_warning", "inputenc package ignored with utf8 based engines."),
    ("font", "Font shape `OT1/cmr/m/n' undefined."),
    ("undefined_reference", "Reference `lost' on page 1 undefined on input line 5."),
    ("undefined_citation", "Citation `nokey' on page 1 undefined on input line 4."),
    ("overfull", "Overfull \\hbox (90.0pt too wide) detected at line 5"),
    ("shell_escape_blocked", "A shell command was blocked: ls"),
    ("locked_output", "I can't write on file `main.pdf'."),
]


def _fixture_messages():
    out = []
    for f in sorted((Path(__file__).parent / "fixtures" / "logs").glob("*.log")):
        engine = f.stem.split(".")[1]
        for p in parse_log(f.read_text(encoding="utf-8", errors="replace"), engine):
            if p.category not in ("missing_package", "missing_file") and not p.message.startswith(("Undefined control", "Paragraph ended")):
                out.append((p.category, p.message))
    return list(dict.fromkeys(out))


@pytest.mark.parametrize("id, category, message", SAMPLES)
def test_each_message_gets_its_id(id, category, message):
    assert explain(category, message).id == id


def test_all_20_ids_are_covered_by_a_sample():
    assert len(IDS) == 20


@pytest.mark.parametrize("category, message", [(c, m) for _i, c, m in SAMPLES])
def test_only_one_entry_matches_a_message(category, message):
    from studio.diagnostics import explain as mod
    hits = [id for id, _t, pattern in mod._ENTRIES if pattern is not None and pattern.search(message)]
    assert len(hits) <= 1


def test_30_other_messages_get_none():
    others = OTHERS + _fixture_messages()
    assert len(set(others)) >= 30
    for category, message in others:
        assert explain(category, message) is None, (category, message)


def test_every_text_is_one_or_two_sentences_of_at_most_240_characters():
    import re
    for id in IDS:
        text = explain(*next((c, m) for i, c, m in SAMPLES if i == id)).text
        assert len(text) <= 240, id
        assert 1 <= len(re.findall(r"[.!?](?:\s|$)", text)) <= 2, id


def test_texts_are_the_catalogue_texts():
    assert explain("latex_error", "Illegal unit of measure (pt inserted).").text == (
        "A length is missing its unit or has one TeX doesn't know. Write it with a unit such as `pt`, `cm`, `mm` "
        "or `em`.")
    assert explain("missing_file", "x").text == (
        "A file named here can't be found. Check the name and the folder, relative to the main file.")


def _problem(category):
    return Problem("error", category, None, None, "m")


def test_engine_unsupported_offers_both_engines_when_built_with_pdflatex():
    assert actions_for(_problem("engine_unsupported"), "pdflatex", "trusted") == [
        {"kind": "use_engine", "engine": "xelatex"}, {"kind": "use_engine", "engine": "lualatex"}]
    assert actions_for(_problem("engine_unsupported"), "xelatex", "trusted") == []


@pytest.mark.parametrize("trust, expected", [("restricted", [{"kind": "allow_shell"}]),
                                             ("trusted", [{"kind": "allow_shell"}]), ("trusted_shell", [])])
def test_shell_escape_blocked_offers_allow_shell_unless_already_allowed(trust, expected):
    assert actions_for(_problem("shell_escape_blocked"), "pdflatex", trust) == expected


def test_other_problems_have_no_actions():
    assert actions_for(_problem("latex_error"), "pdflatex", "trusted") == []


def test_missing_package_text_also_fits_a_missing_bibliography_style():
    """The preflight's "Bibliography style not found" is a missing_package problem too (final review M3)."""
    text = ("A package, class or style file this document needs isn't installed. Install it with the button, "
            "then compile again.")
    assert explain("missing_package", "LaTeX Error: File `nopackagehere.sty' not found.").text == text
    assert explain("missing_package", "Bibliography style not found: plainnat.bst").text == text
