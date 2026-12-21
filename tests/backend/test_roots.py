from studio.analysis.roots import (
    choose_root, detect_roots, scan_bib_resources, scan_bib_styles, scan_filecontents, scan_inputs,
)


def test_scan_inputs_ignores_comments_and_escapes():
    t = "\\input{a}\n% \\input{b}\n100\\% \\include{c}\n\\input {d.tex}\n\\subfile{e}\n"
    assert scan_inputs(t) == ["a", "c", "d.tex", "e"]


def write(root, name, text): (root / name).parent.mkdir(parents=True, exist_ok=True); (root / name).write_text(text, encoding="utf-8")


def test_single_root_is_chosen(tmp_path):
    write(tmp_path, "report.tex", "\\documentclass{article}")
    write(tmp_path, "ch/one.tex", "text")
    assert choose_root(detect_roots(tmp_path)) == "report.tex"


def test_multiple_roots_need_a_choice_with_main_first(tmp_path):
    write(tmp_path, "main.tex", "\\documentclass{article}")
    write(tmp_path, "supplementary.tex", "\\documentclass{article}")
    c = detect_roots(tmp_path)
    assert c[0].rel_path == "main.tex" and "named_main" in c[0].reasons
    assert choose_root(c) is None


def test_no_root(tmp_path):
    write(tmp_path, "notes.tex", "just text")
    assert detect_roots(tmp_path) == [] and choose_root([]) is None


def test_commented_documentclass_is_not_a_root(tmp_path):
    write(tmp_path, "x.tex", "% \\documentclass{article}\n")
    assert detect_roots(tmp_path) == []


def test_included_file_scores_lower(tmp_path):
    write(tmp_path, "a.tex", "\\documentclass{article}\n\\input{b}")
    write(tmp_path, "b.tex", "\\documentclass{article}")
    c = {x.rel_path: x for x in detect_roots(tmp_path)}
    assert "not_included" in c["a.tex"].reasons and "not_included" not in c["b.tex"].reasons


def test_non_utf8_and_deep_files(tmp_path):
    (tmp_path / "w.tex").write_bytes("\\documentclass{article} é".encode("cp1252"))
    write(tmp_path, "a/b/c/d/e/deep.tex", "\\documentclass{article}")
    assert [c.rel_path for c in detect_roots(tmp_path)] == ["w.tex"]


def test_binary_tex_file_is_skipped(tmp_path):
    (tmp_path / "bad.tex").write_bytes(b"\\documentclass\x00")
    assert detect_roots(tmp_path) == []


def test_names_the_build_would_refuse_are_not_roots(tmp_path):
    for name in ("-pdflatex=payload.bat & x.tex", "--help.tex", "50%.tex", "a$b.tex", "a~1.tex", "-sub/x.tex",
                 "論文.tex"):
        write(tmp_path, name, "\\documentclass{article}")
    write(tmp_path, "good.tex", "\\documentclass{article}")
    assert [c.rel_path for c in detect_roots(tmp_path)] == ["good.tex"]


def test_scan_bib_resources():
    text = ("\\bibliography{a, b/c}\n% \\bibliography{ignored}\n\\addbibresource{x.bib}\n"
            "\\addbibresource[location=local]{y.bib} 50\\% \\bibliographystyle{plain}\n")
    assert scan_bib_resources(text) == ["a", "b/c", "x.bib", "y.bib"]


def test_scan_bib_styles_and_filecontents():
    text = ("\\bibliographystyle{plain}\n% \\bibliographystyle{ignored}\n\\bibliographystyle {zz.bst}\n"
            "\\begin{filecontents*}[overwrite]{gen.bib}\n@book{k}\n\\end{filecontents*}\n"
            "\\begin{filecontents}{other.tex}x\\end{filecontents}\n% \\begin{filecontents}{no.bib}\n")
    assert scan_bib_styles(text) == ["plain", "zz.bst"]
    assert scan_filecontents(text) == ["gen.bib", "other.tex"]



def test_child_with_magic_root_not_a_candidate(tmp_path):
    doc = "\\documentclass{article}\n"
    write(tmp_path, "report.tex", doc)
    write(tmp_path, "other.tex", doc)
    write(tmp_path, "chapters/one.tex", "% !TEX root = ../report.tex\n" + doc)
    found = {c.rel_path: c for c in detect_roots(tmp_path)}
    assert set(found) == {"report.tex", "other.tex"}
    assert "named_by_magic_root" in found["report.tex"].reasons
    assert found["report.tex"].score == found["other.tex"].score + 200


def test_magic_root_to_missing_or_escaping_target_is_ignored(tmp_path):
    doc = "\\documentclass{article}\n"
    write(tmp_path, "a.tex", "% !TEX root = nothere.tex\n" + doc)
    write(tmp_path, "b.tex", "% !TEX root = ../../x.tex\n" + doc)
    assert {c.rel_path for c in detect_roots(tmp_path)} == {"a.tex", "b.tex"}


def test_magic_root_without_suffix_and_with_backslashes_resolves_and_outranks_main(tmp_path):
    doc = "\\documentclass{article}\n"
    write(tmp_path, "main.tex", doc)
    write(tmp_path, "paper/report.tex", doc)
    write(tmp_path, "paper/sec/one.tex", "% !TEX root = ..\\report\n" + doc)
    found = detect_roots(tmp_path)
    assert [c.rel_path for c in found] == ["paper/report.tex", "main.tex"]
    assert "named_by_magic_root" in found[0].reasons


def test_detect_roots_skips_conflict_copies(tmp_path, monkeypatch):
    monkeypatch.setenv("COMPUTERNAME", "LAPTOP7")
    write(tmp_path, "main.tex", "\\documentclass{article}")
    write(tmp_path, "main-LAPTOP7.tex", "\\documentclass{article}")
    assert [c.rel_path for c in detect_roots(tmp_path)] == ["main.tex"]
    assert choose_root(detect_roots(tmp_path)) == "main.tex"


def test_scan_graphics_ignores_comments_and_reads_options():
    from studio.analysis.roots import scan_graphics
    t = ("\\includegraphics{a}\n% \\includegraphics{b}\n\\includegraphics[width=.5\\textwidth]{fig/c.png}\n"
         "\\includegraphics*[trim={0 0 1 1},clip] {d}\n")
    assert scan_graphics(t) == ["a", "fig/c.png", "d"]
