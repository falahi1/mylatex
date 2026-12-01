from pathlib import Path

from studio.diagnostics.blg import parse_blg

LOGS = Path(__file__).parent / "fixtures" / "logs"
BIBTEX = ('Database file #1: refs.bib\nIllegal end of database file---line 4 of file refs.bib\n'
          'Warning--I didn\'t find a database entry for "nokey"\n(There was 1 error message)\n')
BIBER = ("[526] Utils.pm:410> ERROR - BibTeX subsystem: C:\\Temp\\biber_tmp_jD6G\\8fe4_1.utf8, line 3, syntax error\n"
         "[574] Biber.pm:131> WARN - I didn't find a database entry for 'missingkey' (section 0)\n"
         "[526] Biber.pm:136> INFO - ERRORS: 1\n")


def test_bibtex_syntax_error_has_file_and_line():
    e = next(p for p in parse_blg(BIBTEX) if p.severity == "error")
    assert (e.category, e.file, e.line) == ("bib_error", "refs.bib", 4)


def test_bibtex_missing_entry():
    p = next(p for p in parse_blg(BIBTEX) if p.category == "undefined_citation")
    assert p.severity == "warning" and "nokey" in p.message and p.detail == {"key": "nokey"}


def test_biber_error_hides_the_temp_path():
    e = next(p for p in parse_blg(BIBER) if p.severity == "error")
    assert e.category == "bib_error" and "biber_tmp" not in e.message and "line 3" in e.message
    assert "biber_tmp" not in e.raw_excerpt


def test_biber_missing_entry():
    ps = parse_blg(BIBER)
    p = next(p for p in ps if p.category == "undefined_citation")
    assert "missingkey" in p.message and p.detail == {"key": "missingkey"}
    assert len([x for x in ps if x.severity == "error"]) == 1  # the INFO - ERRORS: 1 summary is not a problem


def test_saved_bibtex_log():
    ps = parse_blg((LOGS / "bibtex_broken.pdflatex.blg").read_text(encoding="utf-8"))
    errs = [p for p in ps if p.severity == "error"]
    assert [(p.category, p.file, p.line) for p in errs] == [("bib_error", "refs.bib", 3)]
    assert "expecting" in errs[0].message
    assert sorted(p.message for p in ps if p.severity == "warning") == [
        "empty journal in good", "empty title in good", "empty year in good"]


def test_saved_biber_log():
    ps = parse_blg((LOGS / "biber_broken.pdflatex.blg").read_text(encoding="utf-8"))
    assert len(ps) == 1
    e = ps[0]
    assert (e.severity, e.category) == ("error", "bib_error")
    assert "biber_tmp" not in e.message and "AppData" not in e.message
    assert e.message.startswith("BibTeX subsystem: syntax error")


def test_saved_biber_log_locates_the_error_in_the_single_source():
    e = parse_blg((LOGS / "biber_broken.pdflatex.blg").read_text(encoding="utf-8"))[0]
    assert (e.file, e.line) == ("refs.bib", 3)
    assert "line 3" not in e.message
    assert "line 3" in e.raw_excerpt and "biber_tmp" not in e.raw_excerpt and "AppData" not in e.raw_excerpt


def test_biber_with_two_sources_leaves_the_location_empty():
    text = ("[1] bibtex.pm:1> INFO - Found BibTeX data source 'a.bib'\n"
            "[2] bibtex.pm:1> INFO - Found BibTeX data source 'b.bib'\n" + BIBER)
    e = next(p for p in parse_blg(text) if p.severity == "error")
    assert (e.file, e.line) == (None, None) and "line 3" in e.message and "biber_tmp" not in e.message


# Hand-written from real BibTeX texts; no saved log covers these.
def test_bibtex_error_without_location_is_not_dropped():
    text = "The style file: plain.bst\nI couldn't open database file x.bib\n(There was 1 error message)\n"
    es = [p for p in parse_blg(text) if p.severity == "error"]
    assert len(es) == 1 and es[0].category == "bib_error" and (es[0].file, es[0].line) == (None, None)
    assert "x.bib" in es[0].message


def test_bibtex_no_bibdata_error_is_not_dropped():
    text = "I found no \\bibdata command---while reading file main.aux\n(There was 1 error message)\n"
    es = [p for p in parse_blg(text) if p.severity == "error"]
    assert len(es) == 1 and "bibdata" in es[0].message


def test_bibtex_unmatched_error_count_gets_a_generic_error():
    es = [p for p in parse_blg("Something odd\n(There were 2 error messages)\n") if p.severity == "error"]
    assert len(es) == 1 and "2" in es[0].message


def test_bibtex_located_error_is_not_doubled_by_the_count():
    assert len([p for p in parse_blg(BIBTEX) if p.severity == "error"]) == 1


def test_apostrophe_in_biber_key():
    text = "[1] Biber.pm:1> WARN - I didn't find a database entry for 'it's' (section 0)\n"
    assert parse_blg(text)[0].detail == {"key": "it's"}


# Real BibTeX texts, from BibTeX 0.99d runs through MiKTeX.
NO_CITATION = ("The style file: plain.bst\nI found no \\citation commands---while reading file main.aux\n"
               "Database file #1: refs.bib\n(There was 1 error message)\n")
BAD_DATABASE = ("The style file: plain.bst\nI couldn't open database file ../refs.bib\n"
                "---line 4 of file main.aux\n : \\bibdata{../refs\n :                 }\n"
                "I'm skipping whatever remains of this command\n"
                "I found no database files---while reading file main.aux\n(There were 2 error messages)\n")


def test_bibliography_without_a_citation_yet_is_a_warning_not_an_error():
    ps = parse_blg(NO_CITATION)
    assert [(p.severity, p.category) for p in ps] == [("warning", "bib_warning")]
    assert "citation" in ps[0].message


def test_no_bibstyle_and_no_bibdata_stay_errors():
    for what in ("bibstyle", "bibdata"):
        text = f"I found no \\{what} command---while reading file main.aux\n(There was 1 error message)\n"
        es = [p for p in parse_blg(text) if p.severity == "error"]
        assert len(es) == 1 and what in es[0].message


def test_no_citation_next_to_a_real_unlocated_error_keeps_that_error():
    text = ("I couldn't open database file x.bib\nI found no \\citation commands---while reading file main.aux\n"
            "(There were 2 error messages)\n")
    es = [p for p in parse_blg(text) if p.severity == "error"]
    assert len(es) == 1 and "x.bib" in es[0].message


def test_error_located_in_the_aux_file_keeps_the_text_of_the_line_before():
    ps = parse_blg(BAD_DATABASE)
    es = [p for p in ps if p.severity == "error"]
    assert [(e.file, e.line) for e in es] == [("main.aux", 4), (None, None)]
    assert es[0].message == "I couldn't open database file ../refs.bib"
    assert "database files" in es[1].message  # the second error is its own text, not a copy of the first
    assert all(p.message.strip() for p in ps)


def test_citation_text_is_not_used_as_the_message_of_an_unlocated_error():
    text = (r"I found no \citation commands---while reading file main.aux" "\n"
            "I couldn't open database file x.bib\n(There were 2 error messages)\n")
    es = [p for p in parse_blg(text) if p.severity == "error"]
    assert len(es) == 1 and es[0].message == "I couldn't open database file x.bib"


def test_located_error_on_the_first_line_still_has_a_message():
    ps = parse_blg("---line 4 of file main.aux\n(There was 1 error message)\n")
    es = [p for p in ps if p.severity == "error"]
    assert [(e.file, e.line) for e in es] == [("main.aux", 4)] and es[0].message.strip()


# Real BibTeX output for \bibliographystyle{zz_nostyle}, a style that is not installed [T].
NO_STYLE_BLG = """This is BibTeX, Version 0.99d
The top-level auxiliary file: main.aux
I couldn't open style file zz_nostyle.bst
---line 3 of file main.aux
 : \\bibstyle{zz_nostyle
 :                     }
I'm skipping whatever remains of this command
I found no style file---while reading file main.aux
You've used 1 entry,
(There were 2 error messages)
"""


def test_a_missing_style_is_an_installable_missing_package():
    ps = parse_blg(NO_STYLE_BLG)
    assert [(p.severity, p.category, p.detail) for p in ps] == [("error", "missing_package", {"file": "zz_nostyle.bst"})]