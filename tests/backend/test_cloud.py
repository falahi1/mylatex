import os
from pathlib import Path
from types import SimpleNamespace

from studio.files import cloud
from studio.files.cloud import (
    RECALL_ON_DATA_ACCESS, conflict_copies, is_cloud_only, unavailable_message, unfetched_inputs,
)


def test_is_cloud_only_reads_the_recall_attribute(monkeypatch, tmp_path):
    assert RECALL_ON_DATA_ACCESS == 0x400000
    p = tmp_path / "chap.tex"
    monkeypatch.setattr(os, "stat", lambda path: SimpleNamespace(st_file_attributes=0x500020))
    assert is_cloud_only(p) is True
    monkeypatch.setattr(os, "stat", lambda path: SimpleNamespace(st_file_attributes=0x20))
    assert is_cloud_only(p) is False


def test_is_cloud_only_false_when_stat_fails(tmp_path):
    assert is_cloud_only(tmp_path / "missing.tex") is False


def test_is_cloud_only_false_without_file_attributes(monkeypatch, tmp_path):
    monkeypatch.setattr(os, "stat", lambda path: SimpleNamespace())  # non-Windows stat result
    assert is_cloud_only(tmp_path / "x.tex") is False


def test_unavailable_message():
    assert unavailable_message("chap.tex") == (
        "chap.tex is only in OneDrive and couldn't be downloaded. "
        "Start OneDrive or check your connection, then try again."
    )
    assert cloud.RECALL_ON_DATA_ACCESS == 0x400000


def _cloud_only(monkeypatch, *names):
    real = os.stat

    def fake_stat(path, *a, **k):
        if Path(path).name in names:
            return SimpleNamespace(st_file_attributes=0x400020)
        return real(path, *a, **k)

    monkeypatch.setattr(os, "stat", fake_stat)


def _project(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "main.tex").write_text("\\input{chap}\n\\include{sub/two}\n", encoding="utf-8")
    (tmp_path / "chap.tex").write_text("\\input{sub/deep}", encoding="utf-8")
    (tmp_path / "sub" / "two.tex").write_text("t", encoding="utf-8")
    (tmp_path / "sub" / "deep.tex").write_text("d", encoding="utf-8")
    return tmp_path


MISSING_PACKAGE_LOG = (
    "This is pdfTeX\n(./main.tex\nLaTeX2e <2024-06-01>\n"
    "! LaTeX Error: File `nopackage.sty' not found.\n"
)


def test_unfetched_inputs_ignores_files_the_log_never_names(monkeypatch, tmp_path):
    """A build that stops at a missing package never reached chap.tex: it is not to blame."""
    root = _project(tmp_path)
    _cloud_only(monkeypatch, "chap.tex")
    assert unfetched_inputs(root, "main.tex", MISSING_PACKAGE_LOG) == []


def test_unfetched_inputs_names_a_file_opened_in_the_log(monkeypatch, tmp_path):
    root = _project(tmp_path)
    _cloud_only(monkeypatch, "chap.tex")
    assert unfetched_inputs(root, "main.tex", "(./main.tex (./chap.tex\n! Emergency stop.") == ["chap.tex"]


def test_unfetched_inputs_names_a_file_tex_could_not_find(monkeypatch, tmp_path):
    root = _project(tmp_path)
    _cloud_only(monkeypatch, "chap.tex", "two.tex")
    log = "(./main.tex\n! LaTeX Error: File `chap.tex' not found.\n"
    assert unfetched_inputs(root, "main.tex", log) == ["chap.tex"]
    log = "(./main.tex\n! I can't find file `chap'.\n"
    assert unfetched_inputs(root, "main.tex", log) == ["chap.tex"]
    log = "(./main.tex\n! I can't find file `sub/two'.\n"
    assert unfetched_inputs(root, "main.tex", log) == ["sub/two.tex"]


def test_unfetched_inputs_reports_a_nested_input_the_log_names(monkeypatch, tmp_path):
    root = _project(tmp_path)
    _cloud_only(monkeypatch, "deep.tex")
    log = "(./main.tex (./chap.tex\n! LaTeX Error: File `sub/deep.tex' not found.\n"
    assert unfetched_inputs(root, "main.tex", log) == ["sub/deep.tex"]


def test_unfetched_inputs_does_not_match_a_longer_name(monkeypatch, tmp_path):
    root = _project(tmp_path)
    _cloud_only(monkeypatch, "chap.tex")
    assert unfetched_inputs(root, "main.tex", "(./main.tex (./mychap.tex (./chap.tex.bak") == []


def _cloud_only_paths(monkeypatch, root, *rels):
    """Marks files cloud-only by their path in the project, so same-named files elsewhere are not."""
    real = os.stat
    marked = {os.path.normcase(str(root / r)) for r in rels}

    def fake_stat(path, *a, **k):
        if os.path.normcase(str(path)) in marked:
            return SimpleNamespace(st_file_attributes=0x400020)
        return real(path, *a, **k)

    monkeypatch.setattr(os, "stat", fake_stat)


def test_unfetched_inputs_same_name_in_another_folder_is_not_blamed(monkeypatch, tmp_path):
    root = _project(tmp_path)
    (root / "old").mkdir()
    (root / "old" / "main.tex").write_text("old", encoding="utf-8")
    (root / "old" / "chap.tex").write_text("old", encoding="utf-8")
    _cloud_only_paths(monkeypatch, root, "old/main.tex", "old/chap.tex")
    assert unfetched_inputs(root, "main.tex", "(./main.tex (./chap.tex\n! Emergency stop.") == []


def test_unfetched_inputs_blames_the_path_tex_opened(monkeypatch, tmp_path):
    root = _project(tmp_path)
    (root / "sub" / "chap.tex").write_text("s", encoding="utf-8")
    _cloud_only_paths(monkeypatch, root, "sub/chap.tex")
    assert unfetched_inputs(root, "main.tex", "(./main.tex (./sub/chap.tex\n! Emergency stop.") == ["sub/chap.tex"]
    assert unfetched_inputs(root, "main.tex", "(./main.tex (./chap.tex\n! Emergency stop.") == []


def test_unfetched_inputs_paths_are_relative_to_the_root_folder(monkeypatch, tmp_path):
    root = _project(tmp_path)
    (root / "thesis").mkdir()
    (root / "thesis" / "main.tex").write_text("\\input{chap}", encoding="utf-8")
    (root / "thesis" / "chap.tex").write_text("t", encoding="utf-8")
    _cloud_only_paths(monkeypatch, root, "thesis/chap.tex", "chap.tex")
    log = "(./main.tex (./chap.tex\n! Emergency stop."
    assert unfetched_inputs(root, "thesis/main.tex", log) == ["thesis/chap.tex"]
    assert unfetched_inputs(root, "thesis/main.tex", "(./main.tex (../chap.tex\n") == ["chap.tex"]


def test_unfetched_inputs_ignores_references_and_labels(monkeypatch, tmp_path):
    root = _project(tmp_path)
    (root / "intro.tex").write_text("i", encoding="utf-8")
    _cloud_only_paths(monkeypatch, root, "intro.tex")
    log = ("(./main.tex\nLaTeX Warning: Reference `intro' on page 1 undefined on input line 3.\n"
           "LaTeX Warning: Label `intro' multiply defined.\n")
    assert unfetched_inputs(root, "main.tex", log) == []
    assert unfetched_inputs(root, "main.tex", "(./main.tex\n! I can't find file `intro'.\n") == ["intro.tex"]


def test_unfetched_inputs_empty_when_nothing_is_cloud_only(tmp_path):
    assert unfetched_inputs(_project(tmp_path), "main.tex", "(./main.tex (./chap.tex") == []


def test_unfetched_inputs_cloud_only_root_counts_and_nothing_is_read(monkeypatch, tmp_path):
    root = _project(tmp_path)
    _cloud_only(monkeypatch, "main.tex", "chap.tex")

    def no_read(self, *a, **k):
        raise AssertionError("no project file is read")

    monkeypatch.setattr(Path, "read_bytes", no_read)
    monkeypatch.setattr(Path, "read_text", no_read)
    assert unfetched_inputs(root, "main.tex", "") == ["main.tex"]  # a build with no log still started from it
    assert unfetched_inputs(root, "main.tex", "(./chap.tex") == ["main.tex", "chap.tex"]


def test_conflict_copy_pairs():
    paths = ["main.tex", "main-LAPTOP7.tex", "sub/a.bib", "sub/a-laptop7-2.bib"]
    assert conflict_copies(paths, computer="LAPTOP7") == [
        ("main-LAPTOP7.tex", "main.tex"), ("sub/a-laptop7-2.bib", "sub/a.bib"),
    ]


def test_copy_without_original_is_not_a_copy():
    assert conflict_copies(["x-LAPTOP7.tex"], computer="LAPTOP7") == []


def test_ordinary_suffixes_are_not_copies():
    paths = ["chapter.tex", "chapter-1.tex"]
    assert conflict_copies(paths, computer="LAPTOP7") == []
    assert conflict_copies(paths, computer="1") == []  # Windows has no all-digit computer names
    assert conflict_copies(["a.tex", "a--1.tex"], computer="") == []


def test_computer_defaults_to_the_environment(monkeypatch):
    paths = ["a.tex", "a-PC9.tex"]
    monkeypatch.setenv("COMPUTERNAME", "pc9")
    assert conflict_copies(paths) == [("a-PC9.tex", "a.tex")]
    monkeypatch.delenv("COMPUTERNAME")
    assert conflict_copies(paths) == []
