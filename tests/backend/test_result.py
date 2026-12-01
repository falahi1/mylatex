import pytest

from studio.diagnostics.problems import Problem
from studio.diagnostics.result import classify, counts, merge_problems


def test_merge_collapses_the_same_missing_citation():
    log = [Problem("warning", "undefined_citation", "main.tex", 4, "Citation `nokey' undefined", detail={"key": "nokey"})]
    blg = [Problem("warning", "undefined_citation", None, None, "No entry for nokey", detail={"key": "nokey"})]
    merged = merge_problems(log, blg)
    assert len(merged) == 1 and merged[0].file == "main.tex"


def test_merge_matches_real_log_message_without_detail():
    log = [Problem("warning", "undefined_citation", "main.tex", 4, "Citation `nokey' on page 1 undefined on input line 4.")]
    blg = [Problem("warning", "undefined_citation", None, None, "x", detail={"key": "nokey"})]
    merged = merge_problems(log, blg)
    assert len(merged) == 1 and (merged[0].file, merged[0].message) == (log[0].file, log[0].message)


def test_merge_keeps_other_problems():
    log = [Problem("warning", "undefined_citation", "main.tex", 4, "Citation `a' undefined")]
    blg = [Problem("warning", "undefined_citation", None, None, "x", detail={"key": "b"}),
           Problem("error", "bib_error", "refs.bib", 3, "y")]
    assert len(merge_problems(log, blg)) == 3


def test_merge_prefers_blg_when_it_has_the_better_location():
    log = [Problem("warning", "undefined_citation", None, None, "Citation `a' undefined")]
    blg = [Problem("warning", "undefined_citation", "refs.bib", 2, "x", detail={"key": "a"})]
    assert merge_problems(log, blg) == blg


W =Problem("warning", "undefined_citation", "m", 1, "x")
E = Problem("error", "latex_error", "m", 1, "x")
O = Problem("warning", "overfull", "m", 1, "x")


@pytest.mark.parametrize("problems,pdf,expected", [
    ([], True, "succeeded"), ([O], True, "succeeded"), ([W], True, "succeeded_with_warnings"),
    ([E], True, "failed"), ([], False, "failed"), ([W, O], True, "succeeded_with_warnings"),
])
def test_classify(problems, pdf, expected):
    assert classify(problems, pdf) == expected


def test_counts():
    assert counts([E, W, O]) == (1, 2)


def test_bib_warning_makes_succeeded_with_warnings():
    B = Problem("warning", "bib_warning", None, None, "empty title in good")
    assert classify([B], True) == "succeeded_with_warnings"
    assert counts([B]) == (0, 1)


def test_merge_with_apostrophe_keys():
    log = [Problem("warning", "undefined_citation", "main.tex", 4, "Citation `o'brien' on page 1 undefined on input line 4."),
           Problem("warning", "undefined_citation", "main.tex", 5, "Citation `it' on page 1 undefined on input line 5.")]
    blg = [Problem("warning", "undefined_citation", None, None, "x", detail={"key": "o'brien"}),
           Problem("warning", "undefined_citation", None, None, "x", detail={"key": "it's"})]
    merged = merge_problems(log, blg)
    assert [(p.file, p.message) for p in merged[:2]] == [(p.file, p.message) for p in log]
    assert len(merged) == 3 and merged[2].detail == {"key": "it's"}


def test_merge_matches_straight_quote_citation_from_biblatex():
    log = [Problem("warning", "undefined_citation", None, None, "Citation 'nokey' on page 1 undefined on input line 4.")]
    blg = [Problem("warning", "undefined_citation", "refs.bib", 2, "x", detail={"key": "nokey"})]
    assert merge_problems(log, blg) == blg


def test_merge_with_apostrophe_keys_in_straight_quotes():
    log = [Problem("warning", "undefined_citation", "main.tex", 4, "Citation 'o'brien' on page 1 undefined on input line 4.")]
    blg = [Problem("warning", "undefined_citation", None, None, "x", detail={"key": "o'brien"})]
    merged = merge_problems(log, blg)
    assert len(merged) == 1 and (merged[0].file, merged[0].message) == (log[0].file, log[0].message)


def test_merge_copies_the_blg_detail_onto_the_log_row_that_has_none():
    log = [Problem("warning", "undefined_citation", "main.tex", 4, "Citation `nokey' on page 1 undefined on input line 4.")]
    blg = [Problem("warning", "undefined_citation", None, None, "x", detail={"key": "nokey"})]
    merged = merge_problems(log, blg)
    assert len(merged) == 1 and merged[0].detail == {"key": "nokey"}
    assert (merged[0].file, merged[0].line, merged[0].message) == ("main.tex", 4, log[0].message)
    assert log[0].detail is None  # the input is not changed


def test_merge_keeps_the_log_detail_when_it_has_one():
    log = [Problem("warning", "undefined_citation", "main.tex", 4, "m", detail={"key": "a", "other": 1})]
    blg = [Problem("warning", "undefined_citation", None, None, "x", detail={"key": "a"})]
    assert merge_problems(log, blg)[0].detail == {"key": "a", "other": 1}


def test_every_citation_row_carries_its_key_for_the_citation_action():
    log = [Problem("warning", "undefined_citation", "main.tex", n, f"Citation `k' on page 1 undefined on input line {n}.")
           for n in (4, 9)]
    for blg in ([], [Problem("warning", "undefined_citation", None, None, "x", detail={"key": "k"})]):
        merged = merge_problems(log, blg)
        assert [(p.line, p.detail) for p in merged] == [(4, {"key": "k"}), (9, {"key": "k"})]
    assert all(p.detail is None for p in log)  # the input is not changed


def test_merge_with_two_blg_rows_for_one_missing_key_keeps_one_row_with_the_detail():
    log = [Problem("warning", "undefined_citation", "main.tex", 4, "Citation `k' on page 1 undefined on input line 4.")]
    blg = [Problem("warning", "undefined_citation", None, None, "x", detail={"key": "k"}) for _ in range(2)]
    merged = merge_problems(log, blg)
    assert len(merged) == 1 and merged[0].detail == {"key": "k"} and merged[0].file == "main.tex"
    assert log[0].detail is None and len(blg) == 2  # nothing mutated
