"""Plain-language explanations for common errors, and the actions a problem can offer.

The texts are this project's own. A message is matched on the wording as logparser produces it
(for example, "LaTeX Error: " is kept and a long message is rejoined but may stop where TeX's own
message continues on a "(package)" line).
"""
import re
from dataclasses import dataclass

from studio.diagnostics.problems import Problem


@dataclass(frozen=True)
class Explanation:
    id: str
    text: str


def _re(*patterns: str) -> re.Pattern:
    return re.compile("|".join(patterns))


# (id, text, pattern for a latex_error message or None when the id is chosen by category).
_ENTRIES: tuple[tuple[str, str, re.Pattern | None], ...] = (
    ("undefined_command",
     "TeX met a command it doesn't know. Check its spelling, or load the package that defines it in the preamble.",
     _re(r"Undefined control sequence")),
    ("math_outside_math",
     "Something that only works in maths, such as `_`, `^` or a Greek letter, appears in ordinary text. "
     "Put it between `$ … $`, or write `\\_` for a plain underscore.",
     _re(r"Missing \$ inserted")),
    ("unbalanced_braces",
     "The `{` and `}` on or before this line don't pair up. Look for one that was left out or added by mistake.",
     _re(r"Missing \} inserted", r"Extra \}, or forgotten \$", r"Too many \}'s")),
    ("too_many_columns",
     "A row of this table has more `&` than the table has columns. Remove one, or add a column to the column "
     "specification.",
     _re(r"Extra alignment tab has been changed to \\cr")),
    ("stray_ampersand",
     "An `&` appears outside a table or aligned equation. Write `\\&` to print an ampersand.",
     _re(r"Misplaced alignment tab character &")),
    ("missing_package",
     "A package, class or style file this document needs isn't installed. Install it with the button, then compile "
     "again.",
     None),
    ("missing_file",
     "A file named here can't be found. Check the name and the folder, relative to the main file.",
     None),
    ("unknown_environment",
     "This `\\begin{…}` names an environment that doesn't exist. Check its spelling, or load the package that "
     "provides it.",
     _re(r"Environment .+ undefined")),
    ("mismatched_end",
     "An environment is closed with the wrong name, or one inside it was never closed. Match each `\\begin` with "
     "its `\\end`.",
     _re(r"\\begin\{.*\} on input line \d+ ended by \\end")),
    ("nothing_to_end",
     "A `\\\\` line break comes where no line has started, often at the start of a paragraph or after a blank "
     "line. Remove it, or use a blank line or `\\vspace` for space.",
     _re(r"There's no line here to end")),
    ("missing_begin_document",
     "Text or a command that prints something appears before `\\begin{document}`. Move it below that line, or "
     "check that the preamble has no stray characters.",
     _re(r"Missing \\begin\{document\}")),
    ("option_clash",
     "This package is loaded twice with different options, possibly once by the class or another package. Load "
     "it once, with all the options together.",
     _re(r"Option clash for package")),
    ("missing_number",
     "A command expected a number or a length here and got something else. Check the value given to it.",
     _re(r"Missing number, treated as zero")),
    ("bad_unit",
     "A length is missing its unit or has one TeX doesn't know. Write it with a unit such as `pt`, `cm`, `mm` "
     "or `em`.",
     _re(r"Illegal unit of measure")),
    ("runaway_argument",
     "A command's argument runs on into a blank line, usually because a `}` is missing. Close the argument "
     "before the paragraph ends.",
     _re(r"Paragraph ended before .+ was complete", r"Runaway argument\?")),
    ("already_defined",
     "This document, or a package it loads, defines a command that already exists. Rename yours, or use "
     "`\\renewcommand` if you mean to replace it.",
     _re(r"Command .+ already defined")),
    ("preamble_only",
     "This command must come before `\\begin{document}`. Move it into the preamble.",
     _re(r"Can be used only in preamble")),
    ("float_misplaced",
     "A figure or table sits inside something that can't hold it, such as a box, a footnote or another float. "
     "Move it out to the main text.",
     _re(r"Not in outer par mode", r"Float\(s\) lost")),
    # The log breaks this message after the code point; "not set up for use with LaTeX" is on the next line.
    ("unicode_char",
     "This character can't be printed with pdfLaTeX's fonts. Use the LaTeX command for it, or build with XeLaTeX "
     "or LuaLaTeX.",
     _re(r"Unicode character .+ not set up for use with LaTeX", r"Unicode character .+ \(U\+[0-9A-Fa-f]{4,6}\)")),
    ("needs_xetex_or_luatex",
     "This document uses system fonts, which pdfLaTeX cannot load. Build it with XeLaTeX or LuaLaTeX.",
     None),
)
_BY_CATEGORY = {"missing_package": "missing_package", "missing_file": "missing_file",
                "engine_unsupported": "needs_xetex_or_luatex"}
_BY_ID = {e[0]: Explanation(e[0], e[1]) for e in _ENTRIES}


def explain(category: str, message: str) -> Explanation | None:
    """The explanation for a problem of this category and message, or None when there is none."""
    if category in _BY_CATEGORY:
        return _BY_ID[_BY_CATEGORY[category]]
    if category != "latex_error":
        return None
    for id, _text, pattern in _ENTRIES:
        if pattern is not None and pattern.search(message):
            return _BY_ID[id]
    return None


def actions_for(problem: Problem, build_engine: str, trust: str) -> list[dict]:
    """What the user can do about a problem in one click. `build_engine` is the engine the build ran with."""
    if problem.category == "engine_unsupported" and build_engine == "pdflatex":
        return [{"kind": "use_engine", "engine": "xelatex"}, {"kind": "use_engine", "engine": "lualatex"}]
    if problem.category == "shell_escape_blocked" and trust != "trusted_shell":
        return [{"kind": "allow_shell"}]
    return []
