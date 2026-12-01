"""Parse BibTeX and Biber `.blg` logs into Problems."""
import re

from studio.diagnostics.problems import Problem

_BIBTEX_LOC = re.compile(r"^(?P<msg>.*?)---line (?P<line>\d+) of file (?P<file>.+?)\s*$")
_BIBTEX_MISSING = re.compile(r"^Warning--I didn't find a database entry for \"(?P<key>[^\"]*)\"")
_BIBTEX_WARNING = re.compile(r"^Warning--(?P<msg>.+?)\s*$")
_BIBER_LINE = re.compile(r"^\[\d+\]\s+\S+>\s+(?P<level>ERROR|WARN)\s+-\s+(?P<msg>.*?)\s*$")
_BIBER_MISSING = re.compile(r"I didn't find a database entry for '(?P<key>.*)' \(section")
_BIBER_TEMP = re.compile(r"^(BibTeX subsystem:)\s+\S.*?\.utf8,\s*")
_BIBER_SOURCE = re.compile(r"INFO - Found BibTeX data source '(?P<name>.+)'\s*$")
_BIBER_SUBSYSTEM_LINE = re.compile(r"^(BibTeX subsystem:) line (?P<line>\d+), ")
_BIBTEX_ERROR_COUNT = re.compile(r"^\(There (?:was|were) (?P<n>\d+) error messages?\)")
_BIBTEX_NO_STYLE = re.compile(r"I couldn't open style file (?P<file>\S+\.bst)$")
_BIBTEX_UNLOCATED = re.compile(r"^(I couldn't open .*|I found no .*)$")
# A \bibliography with no \cite yet: BibTeX counts it as an error, but the document is fine.
_BIBTEX_NO_CITATION = re.compile(r"^I found no \\citation commands")


def _missing(key: str, excerpt: str) -> Problem:
    return Problem("warning", "undefined_citation", None, None,
                   f'No bibliography entry for "{key}"', excerpt, {"key": key})


def _parse_bibtex(lines: list[str]) -> list[Problem]:
    problems: list[Problem] = []
    no_citation = 0
    for i, line in enumerate(lines):
        if m := _BIBTEX_MISSING.match(line):
            problems.append(_missing(m["key"], line))
        elif m := _BIBTEX_LOC.match(line):
            # BibTeX prints the offending text on the lines that follow. Some errors put their text on
            # the line before the location ("I couldn't open database file ..." / "---line 4 of file main.aux").
            excerpt = "\n".join(lines[i:i + 4])
            msg = m["msg"].strip()
            if not msg and i > 0:
                msg, excerpt = lines[i - 1].strip(), "\n".join(lines[i - 1:i + 4])
            if style := _BIBTEX_NO_STYLE.match(msg):  # a style MiKTeX may be able to install
                problems.append(Problem("error", "missing_package", m["file"], int(m["line"]), msg, excerpt,
                                        {"file": style["file"]}))
                continue
            problems.append(Problem("error", "bib_error", m["file"], int(m["line"]),
                                    msg or "BibTeX reported an error", excerpt))
        elif _BIBTEX_NO_CITATION.match(line):
            problems.append(Problem("warning", "bib_warning", None, None, line.strip(), line))
            no_citation += 1
        elif m := _BIBTEX_WARNING.match(line):
            problems.append(Problem("warning", "bib_warning", None, None, m["msg"], line))
    # Errors that carry no file and line must not vanish: BibTeX counts them.
    declared = next((int(m["n"]) for ln in lines if (m := _BIBTEX_ERROR_COUNT.match(ln))), 0) - no_citation
    # A missing style is followed by its own "I found no style file" error, which says nothing more.
    no_style = any(p.category == "missing_package" for p in problems)
    if no_style and any(ln.startswith("I found no style file") for ln in lines):
        declared -= 1
    if declared > sum(p.severity == "error" for p in problems):
        known = {p.message for p in problems if p.severity == "error"}
        text = next((m.group(1) for ln in lines
                     if (m := _BIBTEX_UNLOCATED.match(ln)) and not _BIBTEX_NO_CITATION.match(ln)
                     and m.group(1).strip() not in known
                     and not (no_style and ln.startswith("I found no style file"))), None)
        text = text or f"BibTeX reported {declared} error message(s) that could not be read from the log"
        problems.append(Problem("error", "bib_error", None, None, text, text))
    return problems


def _parse_biber(lines: list[str]) -> list[Problem]:
    problems: list[Problem] = []
    sources = [m["name"] for ln in lines if (m := _BIBER_SOURCE.search(ln))]
    for line in lines:
        m = _BIBER_LINE.match(line)
        if not m:
            continue
        if m["level"] == "ERROR":
            # The temp file path is noise and holds the user's home directory.
            msg = _BIBER_TEMP.sub(r"\1 ", m["msg"])
            excerpt = f"ERROR - {msg}"
            file, num = None, None
            loc = _BIBER_SUBSYSTEM_LINE.match(msg)
            if loc and len(sources) == 1:
                # Biber's temp file is a copy of its one source, so the line number carries over.
                file, num = sources[0], int(loc["line"])
                msg = _BIBER_SUBSYSTEM_LINE.sub(r"\1 ", msg)
            problems.append(Problem("error", "bib_error", file, num, msg, excerpt))
        elif k := _BIBER_MISSING.search(m["msg"]):
            problems.append(_missing(k["key"], line))
        else:
            problems.append(Problem("warning", "bib_warning", None, None, m["msg"], line))
    return problems


def parse_blg(text: str) -> list[Problem]:
    lines = text.replace("\r\n", "\n").split("\n")
    if any(_BIBER_LINE.match(ln) or "INFO - This is Biber" in ln for ln in lines):
        return _parse_biber(lines)
    return _parse_bibtex(lines)
