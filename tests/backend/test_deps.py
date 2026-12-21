import os
import subprocess
import sys

import pytest

from studio.analysis.deps import read_fls_inputs, static_inputs, unused_files
from studio.build.store import create_build, save_inputs, set_status
from studio.projects.profiles import add_main_file


def write(root, name, text="x\n"):
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8")


def fls(tmp_path, lines):
    f = tmp_path / "main.fls"
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f


# ---- read_fls_inputs --------------------------------------------------------------------------

def test_fls_relative_and_absolute_inside_the_project(tmp_path):
    proj = tmp_path / "proj"
    for n in ("main.tex", "ch/one.tex", "fig/a.pdf", "src/main2.tex", "src/shared.tex"):
        write(proj, n)
    f = fls(tmp_path, [
        f"PWD {proj}", "INPUT main.tex", "INPUT ./ch/one.tex",
        "OUTPUT main.pdf", "INPUT " + str(proj / "fig" / "a.pdf").replace("\\", "/"),
        "INPUT C:/Program Files/MiKTeX/tex/latex/base/article.cls",
    ])
    got = read_fls_inputs(f, project_root=proj, link=None, cwd=proj)
    assert got == {"main.tex", "ch/one.tex", "fig/a.pdf"}


def test_fls_relative_to_a_subfolder_cwd(tmp_path):
    proj = tmp_path / "proj"
    write(proj, "src/main.tex")
    write(proj, "src/ch.tex")
    f = fls(tmp_path, ["INPUT main.tex", "INPUT ch.tex", "INPUT ../shared.tex"])
    got = read_fls_inputs(f, project_root=proj, link=None, cwd=proj / "src")
    assert {"src/main.tex", "src/ch.tex", "shared.tex"} <= got


def test_fls_through_a_link_maps_to_project_paths(tmp_path):
    proj = tmp_path / "日本" / "proj"
    write(proj, "ch/one.tex")
    link = tmp_path / "linkdir"
    if os.name != "nt":
        pytest.skip("junctions are Windows only")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(proj)], check=True, capture_output=True)
    try:
        f = fls(tmp_path, [f"INPUT {link}/ch/one.tex".replace("\\", "/"), "INPUT ch/one.tex"])
        got = read_fls_inputs(f, project_root=proj, link=link, cwd=link)
        assert got == {"ch/one.tex"}
    finally:
        os.rmdir(link)


def test_fls_short_8_3_path_maps_to_the_long_name(tmp_path):
    if os.name != "nt":
        pytest.skip("8.3 names are Windows only")
    import ctypes
    proj = tmp_path / "A Long Folder Name" / "proj"
    write(proj, "ch/one.tex")
    buf = ctypes.create_unicode_buffer(1024)
    n = ctypes.windll.kernel32.GetShortPathNameW(str(proj / "ch" / "one.tex"), buf, 1024)
    if not n or "~" not in buf.value:
        pytest.skip("no 8.3 names on this volume")
    f = fls(tmp_path, [f"INPUT {buf.value}".replace("\\", "/")])
    assert read_fls_inputs(f, project_root=proj, link=None, cwd=proj) == {"ch/one.tex"}


def test_fls_in_a_non_ansi_folder(tmp_path):
    proj = tmp_path / "Réport 日本"
    write(proj, "ch/one.tex")
    f = fls(tmp_path, ["INPUT " + str(proj / "ch" / "one.tex").replace("\\", "/")])
    assert read_fls_inputs(f, project_root=proj, link=None, cwd=proj) == {"ch/one.tex"}


def test_unreadable_fls_gives_an_empty_set(tmp_path):
    assert read_fls_inputs(tmp_path / "missing.fls", project_root=tmp_path, link=None, cwd=tmp_path) == set()
    assert read_fls_inputs(tmp_path, project_root=tmp_path, link=None, cwd=tmp_path) == set()


# ---- static_inputs ----------------------------------------------------------------------------

def test_static_inputs_follow_inputs_graphics_and_bibliographies(tmp_path):
    write(tmp_path, "main.tex", "\\input{ch/one}\\includegraphics[width=3cm]{fig/plot}\\bibliography{refs,more}\n"
                                "\\addbibresource{x.bib}\n% \\input{ch/commented}\n")
    write(tmp_path, "ch/one.tex", "\\includegraphics{fig/pic.png}\\input{two.tex}\n")
    write(tmp_path, "ch/two.tex")
    write(tmp_path, "fig/plot.pdf")
    write(tmp_path, "fig/pic.png")
    for n in ("refs.bib", "more.bib", "x.bib", "ch/commented.tex", "stray.txt"):
        write(tmp_path, n)
    assert static_inputs(tmp_path, "main.tex") == {
        "main.tex", "ch/one.tex", "fig/plot.pdf", "fig/pic.png", "refs.bib", "more.bib", "x.bib"}


def test_static_inputs_of_a_missing_root_is_empty(tmp_path):
    assert static_inputs(tmp_path, "main.tex") == set()


# ---- unused_files -----------------------------------------------------------------------------

@pytest.fixture
def proj(conn, tmp_path):
    folder = tmp_path / "p"
    folder.mkdir()
    conn.execute("INSERT INTO projects (id, path, name, output_slug, created_at, last_opened_at) "
                 "VALUES ('p', ?, 'p', 'p', '2026-11-01T00:00:00+00:00', '2026-11-01T00:00:00+00:00')", (str(folder),))
    return folder


def built(conn, build_id, main, inputs, status="succeeded", finished="2026-11-02T00:00:00+00:00"):
    prof = main.profiles[0]
    create_build(conn, build_id, "p", main.rel_path, "pdflatex", root_id=main.id, profile_id=prof.id)
    set_status(conn, build_id, status, finished_at=finished)
    if inputs is not None:
        save_inputs(conn, build_id, inputs)


def test_unused_files_over_two_main_files(conn, proj):
    for n in ("a.tex", "b.tex", "ch/shared.tex", "fig/b.pdf", "fig/old.png", "old.bib", "notes.txt",
              "main.aux", ".hidden", "ch/.cache"):
        write(proj, n)
    a, b = add_main_file(conn, "p", "a.tex"), add_main_file(conn, "p", "b.tex")
    built(conn, "b1", a, {"a.tex", "ch/shared.tex"})
    built(conn, "b2", b, {"b.tex", "ch/shared.tex", "fig/b.pdf"})
    out = unused_files(conn, "p")
    assert out.unused == ["fig/old.png", "notes.txt", "old.bib"]
    assert out.estimated_for == []
    assert sorted(x["root"] for x in out.last_builds) == ["a.tex", "b.tex"]
    assert out.last_builds[0]["profile_name"] == "Default" and out.last_builds[0]["finished_at"]


def test_never_built_main_file_counts_its_static_inputs_and_is_estimated(conn, proj):
    write(proj, "a.tex", "\\input{ch/x}")
    write(proj, "ch/x.tex")
    write(proj, "other.tex")
    add_main_file(conn, "p", "a.tex")
    out = unused_files(conn, "p")
    assert out.unused == ["other.tex"] and out.estimated_for == ["a.tex"] and out.last_builds == []


def test_failed_or_empty_builds_do_not_count(conn, proj):
    write(proj, "a.tex", "\\input{ch/x}")
    write(proj, "ch/x.tex")
    a = add_main_file(conn, "p", "a.tex")
    built(conn, "bad", a, {"a.tex"}, status="failed")
    assert unused_files(conn, "p").estimated_for == ["a.tex"]
    built(conn, "empty", a, set(), finished="2026-11-03T00:00:00+00:00")
    out = unused_files(conn, "p")
    assert out.estimated_for == ["a.tex"] and out.unused == []


def test_newest_successful_build_wins(conn, proj):
    for n in ("a.tex", "old.tex", "new.tex"):
        write(proj, n)
    a = add_main_file(conn, "p", "a.tex")
    built(conn, "b1", a, {"a.tex", "old.tex"}, finished="2026-11-02T00:00:00+00:00")
    built(conn, "b2", a, {"a.tex", "new.tex"}, finished="2026-11-03T00:00:00+00:00")
    assert unused_files(conn, "p").unused == ["old.tex"]


def test_no_main_files_lists_nothing(conn, proj):
    write(proj, "notes.txt")
    out = unused_files(conn, "p")
    assert out.unused == [] and out.estimated_for == [] and out.last_builds == []
