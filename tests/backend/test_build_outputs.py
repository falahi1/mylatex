import os
import pathlib

import pytest

from studio.build.outputs import (
    MARKER, check_path_limits, clean_output, clean_project_output, output_dir_for, prepare_output,
)
from studio.errors import FileLocked, OutputNotOwned, PathTooLong


def test_output_dir_mirrors_subfolder_roots(tmp_path):
    assert output_dir_for(tmp_path, "CV", "main.tex", None) == tmp_path / "CV"
    assert output_dir_for(tmp_path, "CV", "a/main.tex", None) == tmp_path / "CV" / "a"


def test_non_ascii_subfolders_become_an_ascii_slug_with_a_stable_hash(tmp_path):
    # Perl (latexmk) turns CJK in argv into "?", and Biber fails on a non-ASCII output path (spec C.4).
    a = output_dir_for(tmp_path, "CV", "Réport/main.tex", None)
    assert a.parent == tmp_path / "CV" and a.name.startswith("Report-") and a.name.isascii()
    assert output_dir_for(tmp_path, "CV", "Réport/main.tex", None) == a  # stable
    kanji = output_dir_for(tmp_path, "CV", "章/main.tex", None)
    other = output_dir_for(tmp_path, "CV", "節/main.tex", None)
    assert kanji != other and kanji.name.isascii() and other.name.isascii()
    assert output_dir_for(tmp_path, "CV", "a/章/b/main.tex", None).parts[-3] == "a"
    assert output_dir_for(tmp_path, "CV", "a/章/b/main.tex", None).name == "b"


def test_ascii_subfolders_keep_their_names(tmp_path):
    assert output_dir_for(tmp_path, "CV", "My Chapters/main.tex", None) == tmp_path / "CV" / "My Chapters"


def test_prepare_refuses_a_folder_it_does_not_own(tmp_path):
    (tmp_path / "out").mkdir(); (tmp_path / "out" / "mine.txt").write_text("x")
    with pytest.raises(OutputNotOwned):
        prepare_output(tmp_path / "out", "pdflatex")
    assert (tmp_path / "out" / "mine.txt").exists()


def test_engine_change_clears_stale_files_only_on_change(tmp_path):
    o = tmp_path / "out"
    prepare_output(o, "pdflatex"); (o / "main.aux").write_text("x")
    prepare_output(o, "pdflatex")
    assert (o / "main.aux").exists()
    prepare_output(o, "xelatex")
    assert not (o / "main.aux").exists() and (o / MARKER).exists()


def test_clean_keeps_marker_and_refuses_unowned(tmp_path):
    o = tmp_path / "out"
    prepare_output(o, "pdflatex"); (o / "sub").mkdir(); (o / "sub" / "x").write_text("x")
    clean_output(o)
    assert [p.name for p in o.iterdir()] == [MARKER]
    u = tmp_path / "other"; u.mkdir(); (u / "x").write_text("x")
    with pytest.raises(OutputNotOwned):
        clean_output(u)
    assert (u / "x").exists()


def test_path_limits(tmp_path):
    check_path_limits(pathlib.Path("C:/" + "a" * 247), pathlib.Path("C:/" + "b" * 197))
    with pytest.raises(PathTooLong):
        check_path_limits(pathlib.Path("C:/" + "a" * 248), pathlib.Path("C:/x"))
    with pytest.raises(PathTooLong):
        check_path_limits(pathlib.Path("C:/x"), pathlib.Path("C:/" + "b" * 198))


def _junction(target, link):
    import _winapi
    _winapi.CreateJunction(str(target), str(link))


def test_clean_does_not_follow_a_junction_out_of_the_folder(tmp_path):
    outside = tmp_path / "outside"; outside.mkdir(); (outside / "precious.txt").write_text("keep")
    o = tmp_path / "out"
    prepare_output(o, "pdflatex")
    _junction(outside, o / "link")
    (o / "real").mkdir(); _junction(outside, o / "real" / "nested")
    clean_output(o)
    assert (outside / "precious.txt").read_text() == "keep"
    assert [p.name for p in o.iterdir()] == [MARKER]


def test_engine_change_does_not_follow_a_junction(tmp_path):
    outside = tmp_path / "outside"; outside.mkdir(); (outside / "precious.txt").write_text("keep")
    o = tmp_path / "out"
    prepare_output(o, "pdflatex")
    _junction(outside, o / "main.toc")  # named like one of the job's files
    prepare_output(o, "lualatex")
    assert (outside / "precious.txt").exists() and not os.path.lexists(o / "main.toc")


def _files(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def test_engine_change_clears_only_that_jobs_aux_files_and_never_its_pdf(tmp_path):
    o = tmp_path / "out"
    prepare_output(o, "pdflatex", "a")
    prepare_output(o, "pdflatex", "b")
    (o / "sub").mkdir()
    for name in ("a.aux", "a.log", "a.synctex.gz", "a.fdb_latexmk", "a.pdf", "b.aux", "b.pdf", "a.b.aux",
                 "sub/x.aux", "sub/y.aux", "notes.txt"):
        (o / name).write_text("x")
    (o / "a.fls").write_text(f"PWD {tmp_path / 'proj'}\nINPUT a.tex\nOUTPUT {o / 'a.aux'}\nOUTPUT {o / 'sub' / 'x.aux'}\n"
                             f"OUTPUT {tmp_path / 'elsewhere.aux'}\n")
    (tmp_path / "elsewhere.aux").write_text("keep")
    prepare_output(o, "xelatex", "a")
    assert _files(o) == [MARKER, "a.b.aux", "a.pdf", "b.aux", "b.pdf", "notes.txt", "sub/y.aux"]
    assert (tmp_path / "elsewhere.aux").exists()
    prepare_output(o, "pdflatex", "b")  # b's engine is its own: unchanged, nothing cleared
    assert (o / "b.aux").exists()


def test_a_held_aux_file_stops_the_clear_and_nothing_is_deleted(tmp_path, share_lock):
    lock, release = share_lock
    o = tmp_path / "out"
    prepare_output(o, "pdflatex")
    for name in ("main.aux", "main.log", "main.toc"):
        (o / name).write_text("x")
    lock(o / "main.toc")
    with pytest.raises(FileLocked) as e:
        prepare_output(o, "xelatex")
    release()
    assert e.value.detail["file"] == "main.toc"
    assert _files(o) == [MARKER, "main.aux", "main.log", "main.toc"]
    prepare_output(o, "xelatex")  # once released, the clear goes ahead
    assert _files(o) == [MARKER]


def test_a_marker_from_before_per_job_engines_still_counts(tmp_path):
    o = tmp_path / "out"
    o.mkdir()
    (o / MARKER).write_text("pdflatex")
    (o / "main.aux").write_text("x")
    prepare_output(o, "pdflatex")
    assert (o / "main.aux").exists()
    prepare_output(o, "lualatex")
    assert not (o / "main.aux").exists()


def test_a_folder_holding_only_studio_folders_or_below_a_marked_one_is_owned(tmp_path):
    slug = tmp_path / "slug"
    prepare_output(slug / "sub", "pdflatex", "main", slug)  # built sub/main.tex first
    prepare_output(slug, "pdflatex", "main", slug)  # then main.tex: the slug folder holds only sub/
    (slug / "inc").mkdir()
    (slug / "inc" / "x.aux").write_text("x")  # TeX made it for \include{inc/x}
    prepare_output(slug / "inc", "pdflatex", "main2", slug)
    other = tmp_path / "other"
    (other / "deep").mkdir(parents=True)
    (other / "deep" / "mine.txt").write_text("x")
    with pytest.raises(OutputNotOwned):
        prepare_output(other, "pdflatex", "main", other)
    with pytest.raises(OutputNotOwned):
        prepare_output(other / "deep", "pdflatex", "main", other)
    assert (other / "deep" / "mine.txt").exists()


def test_project_clean_never_enters_a_junction_to_a_marked_folder(tmp_path):
    from studio.build.outputs import clean_project_output
    outside = tmp_path / "outside"; outside.mkdir()
    (outside / MARKER).write_text("pdflatex"); (outside / "precious.txt").write_text("keep")
    slug = tmp_path / "slug"
    prepare_output(slug / "real", "pdflatex", "main", slug)  # the slug folder itself is not marked
    (slug / "real" / "main.aux").write_text("x")
    _junction(outside, slug / "link")  # a link to a folder that carries a marker
    clean_project_output(slug)
    assert (outside / "precious.txt").read_text() == "keep"
    assert not (slug / "real" / "main.aux").exists()


def test_a_junction_as_the_output_folder_is_refused(tmp_path):
    outside = tmp_path / "outside"; outside.mkdir()
    (outside / MARKER).write_text("pdflatex"); (outside / "precious.txt").write_text("keep")
    o = tmp_path / "out"
    _junction(outside, o)
    with pytest.raises(OutputNotOwned):
        clean_output(o)
    with pytest.raises(OutputNotOwned):
        prepare_output(o, "xelatex")
    assert (outside / "precious.txt").exists()


@pytest.mark.parametrize("slug,root_rel", [
    ("CV", "../../x.tex"), ("CV", "C:/x/main.tex"), ("CV", "a/../../main.tex"),
    ("C:/elsewhere", "main.tex"), ("..", "main.tex"), ("", "main.tex"), (".", "main.tex"),
])
def test_output_dir_for_refuses_escapes_and_creates_nothing(tmp_path, slug, root_rel):
    root = tmp_path / "root"; root.mkdir()
    before = sorted(p.name for p in tmp_path.iterdir())
    with pytest.raises(OutputNotOwned):
        output_dir_for(root, slug, root_rel, None)
    assert sorted(p.name for p in tmp_path.iterdir()) == before and not any(root.iterdir())


PROFILE_ID = "abcdef0123456789abcdef0123456789"


def test_output_dir_per_profile(tmp_path):
    out = output_dir_for(tmp_path, "slug", "thesis/main.tex", PROFILE_ID)
    assert out == tmp_path / "slug" / "thesis" / "_p-abcdef01"
    assert output_dir_for(tmp_path, "slug", "main.tex", PROFILE_ID) == tmp_path / "slug" / "_p-abcdef01"
    assert output_dir_for(tmp_path, "slug", "main.tex", "0123456789abcdef") != out.parent / "_p-abcdef01"
    prepare_output(out, "pdflatex", "main", tmp_path / "slug")
    # TeX itself makes sub/ for \include{sub/x}: below the profile folder, it is owned through it.
    (out / "sub").mkdir()
    (out / "sub" / "x.aux").write_text("x")
    prepare_output(out / "sub", "pdflatex", "x", tmp_path / "slug")
    clean_project_output(tmp_path / "slug")
    assert not (out / "sub" / "x.aux").exists() and (out / MARKER).exists()


@pytest.mark.parametrize("profile_id", ["../evil00", "abc", "ab/cdefgh", ""])
def test_output_dir_refuses_a_profile_id_that_is_not_an_id(tmp_path, profile_id):
    with pytest.raises(OutputNotOwned):
        output_dir_for(tmp_path, "slug", "main.tex", profile_id)
