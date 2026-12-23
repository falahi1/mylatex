import posixpath
import random
import re
import time

import pytest

from studio.analysis.refs import Edit, Mention, Source, apply_edits, find_refs, moved_path, plan_updates


def plan(texts, moves, extra=(), mains=("main.tex",), replaced=(), encoding="utf-8"):
    """The plan for a project of `texts` (path: source) and `extra` files without a source."""
    sources = {path: Source(text, encoding) for path, text in texts.items()}
    files = frozenset(texts) | frozenset(extra)
    return plan_updates(sources, files, list(mains), list(moves), frozenset(replaced))


def outcome(texts, moves, extra=(), **kw):
    """({(path, name before): new name}, [reason])"""
    got = plan(texts, moves, extra, **kw)
    edits = {(e.path, texts[e.path][e.start:e.end]): e.new_name for e in got.edits}
    assert len(edits) == len(got.edits)
    return edits, [u.reason for u in got.unfixable]


# ---- find_refs --------------------------------------------------------------------------------

def test_find_refs_kinds_names_and_spans():
    text = ("% !TEX root = ../main.tex\n"
            "\\input{ one }\\include{two}\\subfile{three}\n"
            "\\graphicspath{{a/} {b/}}\n"
            "\\includegraphics*[width=1cm][x]{plot}\n"
            "\\bibliography{r1, % not, these\n r2}\n"
            "\\addbibresource[label=x]{r3.bib}\\bibliographystyle{mine}\n")
    refs = find_refs(text)
    assert [(r.kind, r.name, r.line) for r in refs] == [
        ("magic_root", "../main.tex", 1), ("input", "one", 2), ("include", "two", 2), ("subfile", "three", 2),
        ("graphicspath", "a/", 3), ("graphicspath", "b/", 3), ("graphics", "plot", 4),
        ("bibliography", "r1", 5), ("bibliography", "r2", 6), ("addbibresource", "r3.bib", 7),
        ("bibstyle", "mine", 7)]
    assert all(text[r.start:r.end] == r.name for r in refs)


def test_find_refs_skips_empty_names_other_commands_and_escaped_backslashes():
    assert find_refs(r"\input{} \bibliography{,} \inputs{a} \\input{b} \includeonly{}") == []


def test_find_refs_reads_each_name_once_when_commands_are_nested():
    text = r"\includegraphics[\includegraphics[a]{plot} \input{a\input{b} \input{c}"
    assert [(r.kind, r.name) for r in find_refs(text)] == [
        ("graphics", "plot"), ("input", r"a\input{b"), ("input", "c")]


def test_only_the_first_magic_root_near_the_top_counts():
    assert [r.name for r in find_refs("% !TeX root = a.tex\n% !TeX root = b.tex\n")] == ["a.tex"]
    assert find_refs("\n" * 20 + "% !TeX root = a.tex\n") == []


def test_commented_reference_ignored():
    texts = {"main.tex": "% \\input{one}\n\\\\% \\input{one}\n"}
    assert outcome(texts, [("one.tex", "ch/one.tex")], ["one.tex"]) == ({}, [])


def test_escaped_percent_is_not_a_comment():
    texts = {"main.tex": "5\\% \\input{one}"}
    assert outcome(texts, [("one.tex", "ch/one.tex")], ["one.tex"]) == ({("main.tex", "one"): "ch/one"}, [])


@pytest.mark.parametrize("piece", [
    r"\includegraphics[", r"\includegraphics[a]", r"\input{", r"\graphicspath{{a}   ", r"\%", "\\", "%", " ",
    r"\bibliography{a,", r"\input{a}", "\\bibliography{a," * 200 + "}", "\\includegraphics[" * 200 + "]{a}",
    "\\addbibresource" + " " * 4000 + "}", "\\input ", "\\documentclass[", "\\newcommand" + " " * 60 + "\\input",
    r"\begin{verbatim}", r"\verb|a", r"\lstinline{", r"\lstinline[", r"\mintinline{a}{", r"\mintinline[a"])
def test_long_hostile_lines_are_read_quickly(piece):
    text = "% !TEX root = a" + " " * 200_000 + "b\n" + piece * (400_000 // len(piece))
    start = time.perf_counter()
    find_refs(text)
    assert time.perf_counter() - start < 3  # a scan that grows with the square of the length takes far longer


# ---- moved_path and apply_edits ---------------------------------------------------------------

@pytest.mark.parametrize("path, want", [
    ("figures/a/b.png", "img/a/b.png"), ("Figures/b.png", "img/b.png"), ("figures", "img"),
    ("figures2/b.png", "figures2/b.png"), ("one.tex", "ch/one.tex"), ("other.tex", "other.tex")])
def test_moved_path(path, want):
    assert moved_path(path, [("figures", "img"), ("one.tex", "ch/one.tex")]) == want


def test_apply_edits_changes_only_the_names():
    text = "a\n  \\input{one} é \\includegraphics[width=1cm]{plot} % one plot\nb\n"
    moves = [("one.tex", "ch/one.tex"), ("plot.png", "fig/plot.png")]
    got = plan({"main.tex": text}, moves, ["one.tex", "plot.png"])
    after = "\\input{ch/one} é \\includegraphics[width=1cm]{fig/plot} % one plot"
    assert apply_edits(text, list(reversed(got.edits))) == f"a\n  {after}\nb\n"
    assert got.edits[0] == Edit("main.tex", 2, text.split("\n")[1].strip(), after, 11, 14, "ch/one")
    assert got.edits[1].after == after


# ---- plan_updates -----------------------------------------------------------------------------

@pytest.mark.parametrize("src, files, moves, want", [
    (r"\includegraphics[width=1cm]{plot}", ["plot.png"], [("plot.png", "figures/plot.png")], "figures/plot"),
    (r"\includegraphics{plot.png}", ["plot.png"], [("plot.png", "figures/plot.png")], "figures/plot.png"),
    (r"\includegraphics<1->[width=1cm]{figures/plot}", ["figures/plot.png"], [("figures", "img")], "img/plot"),
    (r"\includegraphics{Figures/Plot}", ["figures/plot.png"], [("figures", "img")], "img/plot"),
    (r"\input{ch/one}", ["ch/one.tex"], [("ch", "parts/ch")], "parts/ch/one"),
    (r"\include{one}", ["one.tex"], [("one.tex", "ch/one.tex")], "ch/one"),
    (r"\bibliography{a,refs}", ["a.bib", "refs.bib"], [("refs.bib", "bib/refs.bib")], "bib/refs"),
    (r"\addbibresource{refs.bib}", ["refs.bib"], [("refs.bib", "bib/refs.bib")], "bib/refs.bib"),
    (r"\input{one}", ["one.tex"], [("one.tex", "one.txt")], "one.txt"),
    (r"\includegraphics{my plot}", ["my plot.png"], [("my plot.png", "my figs/my plot.png")], "my figs/my plot"),
])
def test_reference_from_main_is_updated(src, files, moves, want):
    got = plan({"main.tex": src}, moves, files)
    assert [e.new_name for e in got.edits] == [want]
    assert got.unfixable == () and got.macro_paths == 0


def test_nothing_to_do_for_other_files_broken_names_and_case_only_renames():
    texts = {"main.tex": r"\input{one}\input{missing}\includegraphics{plot}"}
    assert outcome(texts, [("plot.png", "Plot.png"), ("x.txt", "missing.txt")],
                   ["one.tex", "plot.png", "x.txt"]) == ({}, [])


def test_moved_chapter_keeps_its_own_inputs():
    texts = {"main.tex": r"\input{ch/one}", "ch/one.tex": r"\input{ch/two}", "ch/two.tex": ""}
    assert outcome(texts, [("ch/one.tex", "parts/one.tex")]) == ({("main.tex", "ch/one"): "parts/one"}, [])


def test_moved_main_file_updates_what_it_names():
    texts = {"main.tex": r"\input{ch/one}\includegraphics{fig/a}\addbibresource{refs.bib}\bibliography{refs}"
                         r"\bibliographystyle{mine}\bibliographystyle{plain}", "ch/one.tex": ""}
    edits, reasons = outcome(texts, [("main.tex", "src/main.tex")], ["fig/a.png", "refs.bib", "mine.bst"])
    assert edits == {("main.tex", "refs.bib"): "../refs.bib"}
    assert len(reasons) == 2 and "BibTeX" in reasons[0] and ".bst" in reasons[1]


def test_name_starting_with_a_dot_is_found_from_the_main_folder_only():
    # kpathsea and MiKTeX do not search TEXINPUTS for ./x or ../x, so the project root does not help here.
    texts = {"main.tex": r"\graphicspath{{./fig/}}\input{./ch/one}\includegraphics{a}", "ch/one.tex": ""}
    assert outcome(texts, [("main.tex", "src/main.tex")], ["fig/a.png"]) == (
        {("main.tex", "./fig/"): "../fig/", ("main.tex", "./ch/one"): "../ch/one"}, [])


def test_main_in_subfolder_target_outside():
    texts = {"src/main.tex": r"\input{one}", "src/one.tex": ""}
    moves = [("src/one.tex", "shared/one.tex")]
    assert outcome(texts, moves, mains=["src/main.tex"]) == ({("src/main.tex", "one"): "../shared/one"}, [])
    texts["src/main.tex"] = r"\include{one}"
    assert outcome(texts, moves, mains=["src/main.tex"]) == ({("src/main.tex", "one"): "shared/one"}, [])


def test_graphicspath_entry_follows_its_folder():
    texts = {"main.tex": r"\graphicspath{{figures/}}\includegraphics{plot}"}
    assert outcome(texts, [("figures", "assets/figures")], ["figures/plot.png"]) == (
        {("main.tex", "figures/"): "assets/figures/"}, [])


def test_image_moved_out_of_graphicspath_folder():
    texts = {"main.tex": r"\graphicspath{{figures/}}\includegraphics{plot}"}
    for others in ([], ["figures/b.png"]):  # the entry stays, even when its folder is left empty
        assert outcome(texts, [("figures/plot.png", "old/plot.png")], ["figures/plot.png", *others]) == (
            {("main.tex", "plot"): "old/plot"}, [])


def test_magic_root_is_relative_to_its_own_file():
    texts = {"main.tex": r"\input{ch/one}", "ch/one.tex": "% !TEX root = ../main.tex\n"}
    assert outcome(texts, [("ch/one.tex", "parts/deep/one.tex")]) == (
        {("main.tex", "ch/one"): "parts/deep/one", ("ch/one.tex", "../main.tex"): "../../main.tex"}, [])


def test_magic_root_with_a_backslash_is_a_path():
    texts = {"main.tex": "", "ch/one.tex": "% !TEX root = ..\\main\n"}
    assert outcome(texts, [("main.tex", "a & b/main.tex")]) == (
        {("ch/one.tex", "..\\main"): "../a & b/main"}, [])  # a comment: TeX never reads the &


def test_other_file_would_be_found():
    texts = {"main.tex": r"\includegraphics{plot}"}
    assert outcome(texts, [("plot.pdf", "figures/plot.pdf")], ["plot.pdf", "plot.png"]) == (
        {("main.tex", "plot"): "figures/plot"}, [])


def test_extension_written_out_when_the_short_name_is_ambiguous():
    texts = {"main.tex": r"\includegraphics{plot}"}
    assert outcome(texts, [("plot.png", "figures/plot.png")], ["plot.png", "figures/plot.pdf"]) == (
        {("main.tex", "plot"): "figures/plot.png"}, [])


def test_replaced_file_is_not_listed():
    texts = {"main.tex": r"\includegraphics{figures/plot}\includegraphics{new/plot}"}
    assert outcome(texts, [("new/plot.png", "figures/plot.png")], ["new/plot.png", "figures/plot.png"],
                   replaced=["figures/plot.png"]) == ({("main.tex", "new/plot"): "figures/plot"}, [])


def test_lines_of_a_replaced_file_are_not_listed():
    texts = {"main.tex": r"\input{one}", "one.tex": r"\includegraphics{plot}", "new/one.tex": ""}
    assert outcome(texts, [("new/one.tex", "one.tex"), ("plot.png", "fig/plot.png")], ["plot.png"],
                   replaced=["one.tex"]) == ({}, [])


def test_image_extension_is_tried_in_every_folder_before_the_next():
    texts = {"main.tex": r"\graphicspath{{figures/}}\includegraphics{plot}"}
    images = ["plot.png", "figures/plot.pdf"]
    assert outcome(texts, [("plot.png", "old/plot.png")], images) == ({}, [])
    assert outcome(texts, [("figures/plot.pdf", "old/plot.pdf")], images) == (
        {("main.tex", "plot"): "old/plot"}, [])


@pytest.mark.parametrize("command", ["input", "subfile"])
@pytest.mark.parametrize("bare, main", [("one", "main.tex"), ("src/one", "src/main.tex")])
def test_input_tries_the_tex_extension_in_every_folder_first(command, bare, main):
    texts = {main: f"\\{command}{{one}}"}
    edited = {(main, "one"): posixpath.relpath("ch/one", posixpath.dirname(main) or ".")}
    files = [bare, "one.tex", "ch/x"]
    assert outcome(texts, [("one.tex", "ch/one.tex")], files, mains=[main]) == (edited, [])
    assert outcome(texts, [(bare, "ch/one")], files, mains=[main]) == ({}, [])
    assert outcome(texts, [(bare, "ch/one")], [bare, "ch/x"], mains=[main]) == (edited, [])


def test_input_of_another_extension_tries_tex_first():
    texts, files = {"main.tex": r"\input{a.tikz}"}, ["a.tikz", "a.tikz.tex"]
    assert outcome(texts, [("a.tikz.tex", "ch/a.tikz.tex")], files) == ({("main.tex", "a.tikz"): "ch/a.tikz"}, [])
    assert outcome(texts, [("a.tikz", "ch/a.tikz")], files) == ({}, [])


def test_input_with_the_extension_written_finds_only_that_file():
    texts = {"src/main.tex": r"\input{one.tex}"}
    for old in ("one.tex", "src/one.tex"):
        assert outcome(texts, [(old, "ch/one.tex")], [old, "src/one"], mains=["src/main.tex"]) == (
            {("src/main.tex", "one.tex"): "../ch/one.tex"}, [])


def test_include_always_means_the_tex_file():
    texts = {"src/main.tex": r"\include{one}"}
    files = ["src/one", "one.tex"]
    assert outcome(texts, [("src/one", "ch/one")], files, mains=["src/main.tex"]) == ({}, [])
    assert outcome(texts, [("one.tex", "ch/one.tex")], files, mains=["src/main.tex"]) == (
        {("src/main.tex", "one"): "ch/one"}, [])


def test_file_without_an_extension_does_not_hide_the_image():
    texts = {"main.tex": r"\includegraphics{plot}"}
    assert outcome(texts, [("plot.png", "figures/plot.png")], ["plot", "plot.png"]) == (
        {("main.tex", "plot"): "figures/plot"}, [])


def test_includeonly_is_written_like_the_include():
    texts = {"main.tex": "\\includeonly{ch/one, ch/two}\n\\include{ch/one}\\include{ch/two.tex}"}
    got = plan(texts, [("ch", "parts")], ["ch/one.tex", "ch/two.tex"])
    assert apply_edits(texts["main.tex"], list(got.edits)) == (
        "\\includeonly{parts/one, parts/two.tex}\n\\include{parts/one}\\include{parts/two.tex}")
    assert got.unfixable == () and got.macro_paths == 0


def test_includeonly_is_unfixable_when_the_include_is():
    texts = {"main.tex": r"\includeonly{one}\input{list}", "list.tex": r"\include{one}"}
    edits, reasons = outcome(texts, [("one.tex", "a&b/one.tex")], ["one.tex"])
    assert edits == {} and len(reasons) == 2 and all("&" in r for r in reasons)


def test_includeonly_follows_an_include_in_a_file_no_main_reaches():
    texts = {"src/main.tex": r"\includeonly{ch/one}\input parts", "src/parts.tex": r"\include{ch/one}"}
    assert outcome(texts, [("ch/one.tex", "src/p/one.tex")], ["ch/one.tex"], mains=["src/main.tex"]) == (
        {("src/main.tex", "ch/one"): "src/p/one", ("src/parts.tex", "ch/one"): "src/p/one"}, [])


def test_includeonly_is_unfixable_when_its_include_is_not_edited():
    texts = {"src/main.tex": r"\includeonly{ch/one}\input l/parts", "src/l/parts.tex": r"\include{ch/one}"}
    edits, reasons = outcome(texts, [("src/ch", "src/p")], ["src/ch/one.tex"], mains=["src/main.tex"])
    assert edits == {} and len(reasons) == 1 and r"\include" in reasons[0]


def test_includeonly_is_unfixable_when_its_includes_differ():
    texts = {"src/main.tex": r"\includeonly{ch/one}\input parts", "src/parts.tex": r"\include{ch/one}",
             "src/l/parts.tex": r"\include{ch/one}"}
    edits, reasons = outcome(texts, [("src/ch", "src/p")], ["src/ch/one.tex"], mains=["src/main.tex"])
    assert edits == {("src/parts.tex", "ch/one"): "p/one"}
    assert len(reasons) == 1 and "different" in reasons[0]


TWO_MAINS = ["src/main.tex", "other.tex"]


def test_includeonly_follows_an_include_that_only_another_main_is_seen_to_reach():
    texts = {"src/main.tex": r"\includeonly{ch/one}\input ../parts", "other.tex": r"\input{parts}",
             "parts.tex": r"\include{ch/one}"}
    assert outcome(texts, [("ch/one.tex", "src/p/one.tex")], ["ch/one.tex"], mains=TWO_MAINS) == (
        {("src/main.tex", "ch/one"): "src/p/one", ("parts.tex", "ch/one"): "src/p/one"}, [])


def test_includeonly_that_needs_no_edit_is_listed_when_its_include_changes():
    texts = {"src/main.tex": r"\includeonly{ch/one}\input ../parts", "other.tex": r"\input{parts}",
             "parts.tex": r"\include{ch/one}"}
    got = plan(texts, [("ch", "p")], ["ch/one.tex", "src/ch/one.tex"], mains=TWO_MAINS)
    assert [(e.path, e.new_name) for e in got.edits] == [("parts.tex", "p/one")]
    assert [u.path for u in got.unfixable] == ["src/main.tex"]


def test_includeonly_in_a_file_a_main_may_load_unseen_is_listed_when_the_includes_differ():
    texts = {"pre.tex": r"\includeonly{ch/one}", "other.tex": r"\input{pre}\include{ch/one}",
             "src/main.tex": r"\input ../pre \include{ch/one}"}
    got = plan(texts, [("ch/one.tex", "src/p/one.tex")], ["ch/one.tex"], mains=TWO_MAINS)
    assert [(e.path, e.new_name) for e in got.edits] == [("other.tex", "src/p/one"), ("src/main.tex", "p/one")]
    assert [u.path for u in got.unfixable] == ["pre.tex"]


@pytest.mark.parametrize("load", [
    r"\import{../lib/}{pre}", r"\InputIfFileExists{../lib/pre}{}{}", r"\def\input@path{{../lib/}}\input{pre}",
    r"\makeatletter\@input{../lib/pre}", r"\makeatletter\@@input ../lib/pre ",
    r"\makeatletter\@input@{../lib/pre}",
    r"\subfileinclude{../lib/pre}", r"\includestandalone{../lib/pre}", r"\loadglsentries{../lib/pre}",
    r"\ExplSyntaxOn\file_input:n{../lib/pre}", r"\documentclass[../lib/pre]{subfiles}"])
@pytest.mark.parametrize("in_style", [False, True])
def test_includeonly_is_listed_when_a_main_loads_it_in_a_way_that_is_not_followed(load, in_style):
    texts = {"lib/pre.tex": r"\includeonly{ch/one}", "other.tex": r"\input{lib/pre}\include{ch/one}",
             "ch/one.tex": "", "src/main.tex": load + r"\include{ch/one}"}
    if in_style:
        texts["t.sty"], texts["src/main.tex"] = load, r"\include{ch/one}"
    got = plan(texts, [("ch/one.tex", "src/p/one.tex")], mains=TWO_MAINS)
    assert [(e.path, e.new_name) for e in got.edits] == [("other.tex", "src/p/one"), ("src/main.tex", "p/one")]
    assert [u.path for u in got.unfixable] == ["lib/pre.tex"] and got.macro_paths == 1


def test_main_file_that_was_not_read_may_load_anything():
    # b/x.tex is reached by no main file we can read, and its own ch/one stays where it is.
    texts = {"pre.tex": r"\includeonly{ch/one}", "other.tex": r"\input{pre}\include{ch/one}", "ch/one.tex": "",
             "b/x.tex": r"\include{ch/one}", "b/ch/one.tex": ""}
    moves = [("ch/one.tex", "src/p/one.tex")]
    assert plan(texts, moves, mains=["other.tex"]).unfixable == ()
    got = plan(texts, moves, ["src/main.tex"], mains=TWO_MAINS)
    assert [u.path for u in got.unfixable] == ["pre.tex"]


@pytest.mark.parametrize("style", ["src/t.cls", "t.sty"])
def test_style_file_that_was_not_read_may_load_anything(style):
    texts = {"pre.tex": r"\includeonly{ch/one}", "other.tex": r"\input{pre}\include{ch/one}", "ch/one.tex": "",
             "src/main.tex": r"\documentclass{t}\include{ch/one}"}
    moves = [("ch/one.tex", "src/p/one.tex")]
    assert plan(texts, moves, mains=TWO_MAINS).unfixable == ()
    got = plan(texts, moves, [style], mains=TWO_MAINS)
    assert [(e.path, e.new_name) for e in got.edits] == [("other.tex", "src/p/one"), ("src/main.tex", "p/one")]
    assert [u.path for u in got.unfixable] == ["pre.tex"]


def test_subfile_may_load_files_from_its_own_folder():
    # The subfiles package reads \input{pre} in lib/sub.tex from lib/, which is not followed.
    texts = {"lib/pre.tex": r"\includeonly{ch/one}", "other.tex": r"\input{lib/pre}\include{ch/one}",
             "ch/one.tex": "", "lib/sub.tex": r"\input{pre}",
             "src/main.tex": r"\subfile{../lib/sub}\include{ch/one}"}
    got = plan(texts, [("ch/one.tex", "src/p/one.tex")], mains=TWO_MAINS)
    assert [u.path for u in got.unfixable] == ["lib/pre.tex"]


def test_included_pdf_does_not_widen_the_includeonly_comparison():
    line = r"\includeonly{ch/one}\include{ch/one}\includepdf{a.pdf}"
    texts = {"a/main.tex": line, "b/main.tex": line, "a/ch/one.tex": "", "b/ch/one.tex": ""}
    got = plan(texts, [("a/ch", "a/p")], mains=["a/main.tex", "b/main.tex"])
    assert len(got.edits) == 2 and got.unfixable == () and got.macro_paths == 2


@pytest.mark.parametrize("command", [
    "lstinputlisting", "includepdf", "includesvg", "verbatiminput", "inputminted"])
def test_other_commands_that_name_files_are_counted(command):
    text = (rf"\{command}{{ch/a}} \{command}*[x=1]{{ch/a}} \newcommand{{\{command}}}{{x}}"
            rf" \renewcommand\{command}{{x}} \let\old\{command} \{command}x{{ch/a}}")
    got = plan({"main.tex": text}, [("ch", "parts")], ["ch/a"])
    assert got.macro_paths == 2 and got.edits == () and got.unfixable == ()


def test_loaded_file_without_a_readable_text_counts_as_an_unseen_load():
    # list.tex is in the project but was not read (cloud-only, say): it may load anything.
    texts = {"src/main.tex": r"\includeonly{ch/one}\include{ch/one}\input{../list}",
             "b/x.tex": r"\include{ch/one}"}
    got = plan(texts, [("ch/one.tex", "src/p/one.tex")], ["ch/one.tex", "list.tex"], mains=["src/main.tex"])
    assert [u.path for u in got.unfixable] == ["src/main.tex"]


def test_independent_mains_with_the_same_chapter_name_are_not_listed():
    line = r"\includeonly{ch/one}\include{ch/one}"
    texts = {"a/main.tex": line, "b/main.tex": line, "a/ch/one.tex": "", "b/ch/one.tex": ""}
    got = plan(texts, [("a/ch", "a/p")], mains=["a/main.tex", "b/main.tex"])
    assert [(e.path, e.new_name) for e in got.edits] == [("a/main.tex", "p/one")] * 2 and got.unfixable == ()


def _loaded(texts, files, main):
    r"""What TeX loads from `main`, written apart from the code under test. It reads `\input x` and `\import`."""
    seen, waiting = [], [main]
    while waiting:
        path = waiting.pop()
        if path in seen or path not in texts:
            continue
        seen.append(path)
        text = re.sub(r"\\import\{([^}]*)\}\{", r"\\input{\1", texts[path])
        for name in re.findall(r"\\(?:input|include)(?:\{| )([^}\n]+)", text):
            for folder in (posixpath.dirname(main),) if name.startswith("../") else (posixpath.dirname(main), ""):
                target = posixpath.normpath(posixpath.join(folder, name.removesuffix(".tex") + ".tex"))
                if target in files:
                    waiting.append(target)
                    break
    return seen


def _random_project(rng):
    chapters = ["ch/one", "ch/two", "../ch/one", "ch/one.tex"]
    texts = {}
    for path in ["main.tex", "other.tex", "src/main.tex", "pre.tex", "parts.tex", "src/parts.tex", "l/parts.tex"]:
        if rng.random() < 0.7:
            lines = []
            for _ in range(rng.randint(1, 4)):
                kind = rng.choice(["includeonly", "include", "include", "input", "input"])
                if kind == "input":
                    name = rng.choice(["pre", "parts", "../pre", "../parts", "l/parts"])
                    folder, _, last = name.rpartition("/")
                    unread = [rf"\input {name}", rf"\import{{{folder and folder + '/'}}}{{{last}}}"]
                    lines.append(rng.choice(unread) if rng.random() < 0.3 else rf"\input{{{name}}}")
                else:
                    lines.append(rf"\{kind}{{{rng.choice(chapters)}}}")
            texts[path] = "\n".join(lines) + "\n"
    files = {*texts, *(f for f in ("ch/one.tex", "ch/two.tex", "src/ch/one.tex") if rng.random() < 0.7)}
    for path in files - set(texts):
        if rng.random() < 0.9:
            texts[path] = "text\n"
    possible = [(old, new) for old, new in [
        ("ch/one.tex", "src/p/one.tex"), ("ch", "p"), ("src/ch", "src/p"), ("src/ch/one.tex", "one.tex"),
        ("parts.tex", "src/q/parts.tex"), ("src/main.tex", "deep/er/main.tex"), ("main.tex", "src/moved.tex"),
    ] if any(f == old or f.startswith(old + "/") for f in files)]
    mains = [m for m in ("main.tex", "other.tex", "src/main.tex") if m in texts]
    if not possible or not mains:
        return None
    return texts, files, rng.sample(mains, min(len(mains), rng.randint(1, 2))), [rng.choice(possible)]


def test_random_projects_never_leave_an_unlisted_includeonly_mismatch():
    rng = random.Random(20261223)
    checked = edited = 0
    for _ in range(4000):
        project = _random_project(rng)
        if project is None:
            continue
        texts, files, mains, moves = project
        got = plan(texts, moves, files, mains=mains)
        new = {(e.path, e.start): e.new_name for e in got.edits}
        listed = {(u.path, u.line) for u in got.unfixable}
        for main in mains:
            refs = [(path, ref) for path in _loaded(texts, files, main) for ref in find_refs(texts[path])]
            for path, only in refs:
                for other, include in refs:
                    if (only.kind, include.kind) != ("includeonly", "include"):
                        continue
                    if only.name.removesuffix(".tex") != include.name.removesuffix(".tex"):
                        continue
                    checked += 1
                    edited += (path, only.start) in new
                    after = [new.get((p, r.start), r.name).removesuffix(".tex") for p, r in
                             ((path, only), (other, include))]
                    assert after[0] == after[1] or (path, only.line) in listed, (texts, mains, moves, got)
    assert checked > 500 and edited > 100  # the projects do exercise the rule


def test_includeonly_in_a_style_file_is_listed_when_only_the_include_changes():
    texts = {"src/main.tex": r"\input l/parts", "t.cls": r"\includeonly{x/one}",
             "src/l/parts.tex": r"\include{x/one}"}
    got = plan(texts, [("src/l/x", "src/l/y")], ["src/l/x/one.tex"], mains=["src/main.tex"])
    assert [(e.path, e.new_name) for e in got.edits] == [("src/l/parts.tex", "y/one")]
    assert [u.path for u in got.unfixable] == ["t.cls"]


def test_many_includeonly_names_are_planned_quickly():
    text = r"\includeonly{one}\include{one}" * 10_000
    start = time.perf_counter()
    got = plan({"main.tex": text}, [("one.tex", "ch/one.tex")], ["one.tex"])
    assert time.perf_counter() - start < 5  # comparing every pair takes minutes
    assert len(got.edits) == 20_000 and got.unfixable == ()


def test_comma_in_includeonly_unfixable():
    texts = {"main.tex": r"\includeonly{one}\include{one}"}
    edits, reasons = outcome(texts, [("one.tex", "a,b/one.tex")], ["one.tex"])
    assert edits == {("main.tex", "one"): "a,b/one"} and len(reasons) == 1 and "comma" in reasons[0]


def test_two_mains_needing_different_text_is_unfixable():
    texts = {"a/main.tex": r"\input{shared/pre}", "b/main.tex": r"\input{shared/pre}",
             "shared/pre.tex": r"\includegraphics{plot}"}
    edits, reasons = outcome(texts, [("a/plot.png", "a/fig/plot.png")], ["a/plot.png", "b/plot.png"],
                             mains=["a/main.tex", "b/main.tex"])
    assert edits == {} and len(reasons) == 1 and "main files" in reasons[0]


def test_two_mains_agreeing_is_one_edit():
    texts = {"main.tex": r"\input{shared/pre}", "src/main.tex": r"\input{shared/pre}",
             "shared/pre.tex": r"\includegraphics{fig/a}"}
    assert outcome(texts, [("fig", "img")], ["fig/a.png"], mains=["src/main.tex", "main.tex"]) == (
        {("shared/pre.tex", "fig/a"): "img/a"}, [])


@pytest.mark.parametrize("char", list("%#$&~^{}"))
def test_special_characters_unfixable(char):
    texts = {"main.tex": r"\includegraphics{plot}"}
    edits, reasons = outcome(texts, [("plot.png", f"a{char}b/plot.png")], ["plot.png"])
    assert edits == {} and len(reasons) == 1 and char in reasons[0]


@pytest.mark.parametrize("folder", ["my bib", "a,b"])
def test_space_or_comma_in_bibliography_unfixable(folder):
    moves = [("refs.bib", f"{folder}/refs.bib")]
    edits, reasons = outcome({"main.tex": r"\bibliography{refs}"}, moves, ["refs.bib"])
    assert edits == {} and len(reasons) == 1 and "comma" in reasons[0]
    assert outcome({"main.tex": r"\addbibresource{refs.bib}"}, moves, ["refs.bib"]) == (
        {("main.tex", "refs.bib"): f"{folder}/refs.bib"}, [])


@pytest.mark.parametrize("src, name, new", [
    (r"\include{one}", "one.tex", "one.txt"), (r"\bibliography{refs}", "refs.bib", "refs.txt")])
def test_command_that_fixes_the_extension_cannot_name_another(src, name, new):
    edits, reasons = outcome({"main.tex": src}, [(name, new)], [name])
    assert edits == {} and len(reasons) == 1


def test_name_the_encoding_cannot_hold_is_unfixable():
    texts = {"main.tex": r"\includegraphics{plot}"}
    moves = [("plot.png", "图/plot.png")]
    edits, reasons = outcome(texts, moves, ["plot.png"], encoding="latin-1")
    assert edits == {} and len(reasons) == 1 and "latin-1" in reasons[0]
    assert outcome(texts, moves, ["plot.png"]) == ({("main.tex", "plot"): "图/plot"}, [])


def test_style_files_are_listed_never_edited():
    texts = {"main.tex": r"\input{d.tikz}", "t.cls": "\n \\includegraphics{logo}", "d.tikz": r"\input{data}"}
    got = plan(texts, [("logo.pdf", "img/logo.pdf"), ("data.tex", "img/data.tex")], ["logo.pdf", "data.tex"])
    assert got.edits == ()
    assert [(u.path, u.line, u.text) for u in got.unfixable] == [
        ("d.tikz", 1, r"\input{data}"), ("t.cls", 2, r"\includegraphics{logo}")]
    assert all("style" in u.reason for u in got.unfixable)


def test_macro_names_are_counted_not_guessed():
    got = plan({"main.tex": r"\input{\dir/x}\input{#1}"}, [("x.tex", "a/x.tex")], ["x.tex"])
    assert got.macro_paths == 2 and got.edits == () and got.unfixable == ()


@pytest.mark.parametrize("src", [
    r'\includegraphics{"plot"}', r'\includegraphics{"plot".png}', r"\includegraphics{{plot}.png}",
    r'\input{"plot"}', r'\graphicspath{{"fig/"}}', r"\graphicspath{{{fig}/}}", r"\graphicspath{{\dir{}/}}",
    '% !TEX root = "plot.tex"'])
def test_quoted_and_braced_names_are_counted_not_updated(src):
    got = plan({"main.tex": src}, [("plot.png", "a/plot.png"), ("plot.tex", "a/plot.tex"), ("fig", "img")],
               ["plot.png", "plot.tex", "fig/b.png"])
    assert got.macro_paths == 1 and got.edits == () and got.unfixable == ()


@pytest.mark.parametrize("src", [
    r"\input ch/one", r"\input\dir/one", r"\input", r"\includegraphics[alt={see [1] here}]{figures/plot}",
    r"\includegraphics[alt={a]{b}]{figures/plot}", r"\includegraphics[alt={" + "x" * 5000 + "}]{figures/plot}",
    r"\bibliography{" + ",".join(f"reference{i}" for i in range(600)) + "}", r"\graphicspath{figures/}",
    "% !TEX root = ch/one" + " " * 2000 + ".tex", "\\input{ch/%\none}", "\\bibliography{a,r%\nefs}",
    r"\newcommand{\inp}{\input}\inp{ch/one}", r"\newcommand{\fig}{\includegraphics}\fig{figures/plot}",
    r"\import{ch/}{one}", r"\import*{ch/}{one}", r"\subimport{ch/}{one}", r"\includefrom{ch/}{one}",
    r"\subincludefrom{ch/}{one}", r"\inputfrom{ch/}{one}", r"\subinputfrom*{ch/}{one}",
    r"\InputIfFileExists{ch/one}{}{}", r"\@input{ch/one}", r"\subfileinclude{ch/one}", r"\@@input ch/one ",
    r"\@input@{ch/one}", r"\includestandalone[width=1cm]{ch/one}", r"\loadglsentries{ch/one}",
    r"\file_input:n {ch/one}", r"\documentclass[ch/one]{subfiles}"])
def test_command_that_cannot_be_read_is_counted(src):
    got = plan({"main.tex": src + "\n"}, [("ch", "parts"), ("figures", "img"), ("refs.bib", "bib/refs.bib")],
               ["ch/one.tex", "figures/plot.png", "refs.bib"])
    assert got.macro_paths == (0 if src == r"\input" else 1) and got.edits == () and got.unfixable == ()


@pytest.mark.parametrize("src", [
    r"\newcommand{\input}[1]{x}", r"\renewcommand\input[1]{x}", r"\renewcommand*{\input}{x}", r"\def\input#1{x}",
    r"\RenewDocumentCommand\includegraphics{sO{}m}{x}", r"\let\oldinput\input \let\old=\include x",
    r"\newcommand{\subfileinclude}{x}", r"\def\@input#1{x}", r"\documentclass[ch/one]{article}",
    r"\newcommand{\import}[2]{x}", r"\renewcommand\import{x}", r"\let\old\import", r"\def\InputIfFileExists#1{x}",
    r"\newcommand{\input}", r"\renewcommand{\input}", r"\NewCommandCopy{\old}{\input}",
    r"\let\input\oldinput", r"\input{}", r"\includegraphics[width=1cm]{}", r"\let\Ginput@path\input@path"])
def test_definitions_and_empty_names_are_not_counted(src):
    got = plan({"main.tex": src + "\n"}, [("a.tex", "b/a.tex")], ["a.tex"])
    assert got.macro_paths == 0 and got.edits == () and got.unfixable == ()


@pytest.mark.parametrize("src", [
    r"\makeatletter\def\input@path{{ch/}{figures/}}", r"\providecommand{\input@path}{{ch/}}",
    r"\let\input@path\mypath", r"\g@addto@macro\input@path{{ch/}}"])
def test_input_path_definition_is_counted_once(src):
    assert plan({"main.tex": src}, [("ch", "parts")], ["ch/one.tex"]).macro_paths == 1


def test_braced_graphicspath_list_is_still_read_as_folders():
    got = plan({"main.tex": r"\graphicspath{ {a/} {b/} }"}, [("a", "x/a"), ("b", "x/b")], ["a/1.png", "b/2.png"])
    assert [e.new_name for e in got.edits] == ["x/a/", "x/b/"] and got.macro_paths == 0


@pytest.mark.parametrize("style", ["t.cls", "styles/t.sty"])
@pytest.mark.parametrize("folder", ["", "src/"])
def test_image_moved_out_of_a_folder_named_in_a_style_file(style, folder):
    texts = {f"{folder}main.tex": r"\input{one}", f"{folder}one.tex": r"\includegraphics{plot}",
             style: r"\graphicspath{{figures/}}"}
    images = [f"{folder}figures/plot.png", f"{folder}figures/b.png"]
    assert outcome(texts, [(images[0], f"{folder}old/plot.png")], images, mains=[f"{folder}main.tex"]) == (
        {(f"{folder}one.tex", "plot"): "old/plot"}, [])


@pytest.mark.parametrize("style", ["t.cls", "styles/t.sty"])
@pytest.mark.parametrize("folder", ["", "src/"])
def test_folder_named_in_a_style_file_moves(style, folder):
    texts = {f"{folder}main.tex": r"\includegraphics{plot}", style: r"\graphicspath{{figures/}}"}
    got = plan(texts, [(f"{folder}figures", f"{folder}assets/figures")], [f"{folder}figures/plot.png"],
               mains=[f"{folder}main.tex"])
    assert [(e.path, e.new_name) for e in got.edits] == [(f"{folder}main.tex", "assets/figures/plot")]
    assert [(u.path, u.text) for u in got.unfixable] == [(style, r"\graphicspath{{figures/}}")]


def test_style_file_names_are_looked_up_from_the_main_file():
    texts = {"src/main.tex": "", "t.cls": r"\includegraphics{logo}"}
    got = plan(texts, [("src/logo.pdf", "src/img/logo.pdf")], ["src/logo.pdf"], mains=["src/main.tex"])
    assert got.edits == () and [u.path for u in got.unfixable] == ["t.cls"]


def test_style_file_folder_counts_for_a_file_no_main_reaches():
    texts = {"main.tex": r"\input{\dir/one}", "ch/one.tex": r"\includegraphics{plot}",
             "t.cls": r"\graphicspath{{figures/}}"}
    assert outcome(texts, [("figures/plot.png", "old/plot.png")], ["figures/plot.png"]) == (
        {("ch/one.tex", "plot"): "old/plot"}, [])


@pytest.mark.parametrize("folder", ["", "src/"])
def test_main_file_image_folders_count_for_a_file_no_main_reaches(folder):
    texts = {f"{folder}main.tex": r"\graphicspath{{figures/}}\input ch/one",
             f"{folder}ch/one.tex": r"\includegraphics{plot}"}
    got = plan(texts, [(f"{folder}figures/plot.png", f"{folder}old/plot.png")], [f"{folder}figures/plot.png"],
               mains=[f"{folder}main.tex"])
    # From the project root, which is searched whatever the main file is.
    assert [(e.path, e.new_name) for e in got.edits] == [(f"{folder}ch/one.tex", f"{folder}old/plot")]
    assert got.unfixable == () and got.macro_paths == 1


def test_reference_five_inputs_deep_is_updated():
    # From its own folder the last file finds nothing: only following the inputs from src/main.tex does.
    texts = {"src/main.tex": r"\input{c/1}", **{f"src/c/{i}.tex": rf"\input{{c/{i + 1}}}" for i in range(1, 5)},
             "src/c/5.tex": r"\includegraphics{plot}"}
    assert outcome(texts, [("src/plot.png", "src/fig/plot.png")], ["src/plot.png"], mains=["src/main.tex"]) == (
        {("src/c/5.tex", "plot"): "fig/plot"}, [])


def test_inputs_that_loop_end():
    texts = {"main.tex": r"\input{a}", "a.tex": r"\input{b}", "b.tex": r"\input{a}\input{main}"}
    assert outcome(texts, [("a.tex", "c/a.tex")]) == ({("main.tex", "a"): "c/a", ("b.tex", "a"): "c/a"}, [])


def test_file_no_main_reaches():
    texts = {"main.tex": "", "ch/one.tex": r"\input{two}\includegraphics{fig/a}\addbibresource{refs.bib}",
             "ch/two.tex": ""}
    moves = [("ch/two.tex", "ch/x/two.tex"), ("fig", "img"), ("refs.bib", "bib/refs.bib")]
    assert outcome(texts, moves, ["fig/a.png", "refs.bib"]) == ({
        ("ch/one.tex", "two"): "x/two",  # found beside the file: stays relative to it
        ("ch/one.tex", "fig/a"): "img/a",  # found from the project root: stays relative to that
        ("ch/one.tex", "refs.bib"): "bib/refs.bib"}, [])


# ---- Names compared as Windows does ---------------------------------------------------------------

@pytest.mark.parametrize("moved, other", [("strasse", "straße"), ("straße", "strasse"), ("fi", "ﬁ")])
def test_names_that_windows_tells_apart_are_two_files(moved, other):
    texts = {"main.tex": rf"\input{{{other}}}\input{{{moved}}}", f"{moved}.tex": "", f"{other}.tex": ""}
    assert outcome(texts, [(f"{moved}.tex", f"ch/{moved}.tex")]) == ({("main.tex", moved): f"ch/{moved}"}, [])
    assert moved_path(f"{other}/a.tex", [(moved, "x")]) == f"{other}/a.tex"


@pytest.mark.parametrize("written, name", [("ÉCRAN", "écran"), ("ДОМ", "дом")])
def test_names_that_differ_only_in_case_are_one_file(written, name):
    texts = {"main.tex": rf"\input{{{written}}}", f"{name}.tex": ""}
    assert outcome(texts, [(f"{name}.tex", f"ch/{name}.tex")]) == ({("main.tex", written): f"ch/{name}"}, [])


# ---- Text that is only shown ----------------------------------------------------------------------

@pytest.mark.parametrize("shown", [
    r"\verb|\input{one}|", r"\verb*+\input{one}+", r"\verb|%|", r"\lstinline|\input{one}|",
    r"\lstinline[language=TeX]!\input{one}!", r"\lstinline{\input{one}}", r"\mintinline{latex}|\input{one}|",
    r"\mintinline[bgcolor=x]{latex}{\input{one}}",
    *(rf"\begin{{{e}}}" + "\n% \\input{one}\n\\input{one} one.tex\n" + rf"\end{{{e}}}"
      for e in ("verbatim", "verbatim*", "Verbatim", "lstlisting", "minted", "comment"))])
def test_shown_text_is_skipped_and_what_follows_is_read(shown):
    text = f"a\n{shown} \\input{{one}}\n"
    got = plan({"main.tex": text}, [("one.tex", "ch/one.tex")], ["one.tex"])
    assert apply_edits(text, got.edits) == f"a\n{shown} \\input{{ch/one}}\n"
    assert len(got.edits) == 1 and got.unfixable == () and got.mentions == () and got.macro_paths == 0
    assert got.edits[0].line == 2 + shown.count("\n")


@pytest.mark.parametrize("before", [
    r"\verb|", "\\verb|\n|", r"\\verb|", r"\verbatiminput", r"\let\old\verb", r"\newcommand{\v}{\verb}",
    r"\newcommand{\v}{\lstinline[a]}", r"\lstinline{", r"\mintinline{latex}{", r"% \begin{verbatim}" + "\n",
    r"\begin{verbatim}", r"\begin{verbatim} \end{verbatim*}", r"\begin{itemize}", r"\\begin{comment}"])
@pytest.mark.parametrize("after", ["", "\n\\end{itemize}"])
def test_text_that_is_not_closed_is_still_read(before, after):
    text = f"{before}\\input{{one}}{after}"
    assert apply_edits(text, plan({"main.tex": text}, [("one.tex", "ch/one.tex")], ["one.tex"]).edits) == (
        f"{before}\\input{{ch/one}}{after}")


def test_begin_and_end_in_definitions_hide_nothing():
    text = r"\def\b{\begin{verbatim}}\input{one}\def\e{\end{verbatim}}"
    edits, _ = outcome({"main.tex": text}, [("one.tex", "ch/one.tex")], ["one.tex"])
    assert edits == {("main.tex", "one"): "ch/one"}


@pytest.mark.parametrize("definition", [
    r"\newenvironment{comment}{\itshape}{}", r"\newtheorem{comment}{Comment}", r"\includecomment{comment}",
    r"\newtcolorbox[auto counter]{comment}{}", r"\NewDocumentEnvironment{comment}{m}{}{}"])
def test_comment_environment_of_the_projects_own_is_read(definition):
    texts = {"main.tex": "\\input{pre}\\begin{comment}\\input{one}\\end{comment}", "pre.tex": definition}
    assert outcome(texts, [("one.tex", "ch/one.tex")], ["one.tex"]) == ({("main.tex", "one"): "ch/one"}, [])


# ---- Mentions -------------------------------------------------------------------------------------

@pytest.mark.parametrize("line", [
    r"\addplot table {data/x.dat};", r"\addplot table[x=a, y=b] {data/x.dat};", r"\csvreader{data/x.dat}{}{\a}",
    r"\lstinputlisting{data/x.dat}", r"\import{data/}{x.dat}", r"\addplot table {Data/X.DAT};", r"\foo{./data/x.dat}",
    r"\foo{../data/x.dat}", r"\foo{\dir/x.dat}", r"\foo{\dir/data/x.dat}", r"\foo{{\dir}/x.dat}", r'\foo{"data/x.dat"}',
    r'\includegraphics{"data/x.dat"}', "see data/x.dat.", r"file=data/x.dat,", r"\input data/x.dat", r"Data~x.dat"])
def test_other_line_that_names_a_moved_file_is_mentioned(line):
    got = plan({"main.tex": f"a\n  {line}\n"}, [("data", "in/data")], ["data/x.dat"])
    assert got.mentions == (Mention("main.tex", 2, line),)
    assert got.edits == () and got.unfixable == ()


@pytest.mark.parametrize("line", [
    r"\foo{other/x.dat}", r"\foo{mydata/x.dat}", r"\foo{my-data/x.dat}", r"\foo{/home/data/x.dat}", r"\foo{ax.dat}",
    r"\foo{a.x.dat}", r"\foo{x.data}", r"\foo{x.dat.bak}", r"\foo{x.dat/y}", r"\foo{data/x}", r"\foo{data}",
    r"% \foo{data/x.dat}", r"\verb|data/x.dat|", r"\foo{data/y.dat}", r"\foo{\other data/y.dat}"])
def test_line_that_names_no_moved_file_is_not_mentioned(line):
    assert plan({"main.tex": line}, [("data/x.dat", "in/x.dat")], ["data/x.dat", "data/y.dat"]).mentions == ()


@pytest.mark.parametrize("name", ["plot (2).png", "my data, new.dat", "İ é.dat", "a[1]=b.dat"])
def test_mentioned_name_may_hold_any_character(name):
    line = rf"\foo{{my dir/{name}}}"
    assert plan({"main.tex": line}, [("my dir", "x")], [f"my dir/{name}"]).mentions == (Mention("main.tex", 1, line),)


def test_line_already_listed_or_still_right_is_not_mentioned():
    main = ("\\includegraphics{a.png} \\foo{a.png}\n"  # an edit
            "\\bibliographystyle{mine} \\foo{mine.bst}\n"  # can't be updated
            "\\graphicspath{{pics/}}\\includegraphics{b.png}\n"  # still found
            "\\foo{b.png}\\foo{b.png}\n")  # mentioned once
    got = plan({"main.tex": main}, [("a.png", "x/a.png"), ("mine.bst", "x/mine.bst"), ("b.png", "pics/b.png")],
               ["a.png", "mine.bst", "b.png"])
    assert [e.line for e in got.edits] == [1] and [u.line for u in got.unfixable] == [2]
    assert got.mentions == (Mention("main.tex", 4, r"\foo{b.png}\foo{b.png}"),)


def test_name_that_finds_its_file_after_the_move_is_not_mentioned():
    texts = {"paper/main.tex": "\\foo{data/x.dat}\n\\foo{x.dat}"}
    assert plan(texts, [("paper", "old/paper")], ["paper/data/x.dat"], mains=["paper/main.tex"]).mentions == (
        Mention("paper/main.tex", 2, r"\foo{x.dat}"),)
    assert plan({"main.tex": r"\foo{x.dat}"}, [("x.dat", "X.dat")], ["x.dat"]).mentions == ()


def test_name_of_an_unmoved_file_hides_no_mention():
    texts = {"main.tex": r"\import{data/}{x.dat}"}
    assert len(plan(texts, [("data", "in")], ["x.dat", "data/x.dat"]).mentions) == 1


def test_replaced_file_mentions_nothing():
    texts = {"main.tex": "", "a.tex": "", "ch/a.tex": r"\foo{x.dat}"}
    assert plan(texts, [("a.tex", "ch/a.tex"), ("x.dat", "ch/x.dat")], ["x.dat"], replaced=["ch/a.tex"]).mentions == ()


def test_many_moved_files_and_lines_are_searched_quickly():
    files = [f"data/{i}/x.dat" for i in range(10_000)] + [f"data/{'n' * (i % 60)}{i}.dat" for i in range(10_000)]
    text = "".join(f"\\foo{{data/{i}.dat}} \\foo{{none/{i}/x.dat}}\n" for i in range(20_000, 40_000))
    start = time.perf_counter()
    got = plan({"main.tex": text + r"\foo{data/7/x.dat}"}, [("data", "in")], files)
    assert time.perf_counter() - start < 5  # files times lines is 400 million
    assert [m.line for m in got.mentions] == [20_001]
