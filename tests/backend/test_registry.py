import os
import subprocess
from pathlib import Path

import pytest

from studio.config import default_paths, ensure_dirs
from studio.errors import (HasDrafts, InvalidSetting, NoTexFiles, NotFound, PathOutsideProject, ProjectPathNotAllowed,
                           TargetExists)
from studio.files.drafts import Draft, write_draft
from studio.projects.registry import (
    create_project, forget_project, get_project, list_projects, make_slug,
    open_project, relink_project, update_project,
)


@pytest.mark.parametrize("name,expected", [
    ("Engineering_Report", "Engineering_Report"), ("Rapport Été", "Rapport Ete"), ("日本語", "project"),
    ("a/b:c", "a_b_c"), ("CON", "CON_"), ("name. ", "name"),
])
def test_make_slug(name, expected): assert make_slug(name, set()) == expected


def test_make_slug_collision_ignores_case():
    assert make_slug("CV", {"cv"}) == "CV-2"
    assert make_slug("CV", {"cv", "CV-2"}) == "CV-3"


def snapshot(folder): return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_registering_takes_the_write_lock_up_front(conn, paths, project):
    """Plan 2 adds the build worker as a second writer: a deferred BEGIN could fail with "database is
    locked" when it upgrades, so registering starts with BEGIN IMMEDIATE."""
    from studio.projects import registry
    sql = []

    class Recording:
        def __init__(self, c): self._c = c
        def execute(self, q, *a): sql.append(q.strip().split()[0:2]); return self._c.execute(q, *a)
        def __getattr__(self, n): return getattr(self._c, n)

    registry._register(Recording(conn), project, "proj", "restricted")
    assert [s for s in sql if s[0].upper() == "BEGIN"] == [["BEGIN", "IMMEDIATE"]]


def test_open_does_not_modify_folder_and_starts_restricted(conn, paths, project):
    (project / "main.tex").write_text("\\documentclass{article}")
    before = snapshot(project)
    p = open_project(conn, paths, project)
    assert snapshot(project) == before and p.trust == "restricted" and p.default_root == "main.tex"


def test_open_twice_same_record_even_with_different_case(conn, paths, project):
    a = open_project(conn, paths, project)
    b = open_project(conn, paths, Path(str(project).upper()))
    assert a.id == b.id and len(list_projects(conn)) == 1


def test_open_missing_folder(conn, paths, tmp_path):
    with pytest.raises(NotFound): open_project(conn, paths, tmp_path / "nope")


@pytest.mark.parametrize("pick", ["app", "output", "inside_data", "parent_of_app", "drive"])
def test_refuses_folders_that_overlap_the_app(conn, paths, pick):
    paths.output_root.mkdir(parents=True, exist_ok=True)
    folder = {"app": paths.root, "output": paths.output_root, "inside_data": paths.history,
              "parent_of_app": paths.root.parent, "drive": Path(paths.root.anchor)}[pick]
    with pytest.raises(ProjectPathNotAllowed): open_project(conn, paths, folder)


def test_open_refuses_folder_inside_data_dir(conn, tmp_path):
    p = default_paths(tmp_path / "app", tmp_path / "data")
    ensure_dirs(p)
    (p.data / "inner").mkdir()
    with pytest.raises(ProjectPathNotAllowed):
        open_project(conn, p, p.data / "inner")


def test_two_folders_same_name_get_distinct_slugs(conn, paths, tmp_path):
    a = tmp_path / "x" / "CV"; b = tmp_path / "y" / "CV"; a.mkdir(parents=True); b.mkdir(parents=True)
    assert open_project(conn, paths, a, confirm_no_tex=True).output_slug == "CV"
    assert open_project(conn, paths, b, confirm_no_tex=True).output_slug == "CV-2"


def test_create_default_skeleton_is_trusted(conn, paths, tmp_path):
    p = create_project(conn, paths, tmp_path, "Report", "default")
    assert p.trust == "trusted" and p.default_root == "main.tex"
    assert (tmp_path / "Report" / "main.tex").read_bytes() == b"\\documentclass{article}\n\\begin{document}\nHello.\n\\end{document}\n"


def test_create_refuses_existing_folder_and_bad_names(conn, paths, tmp_path):
    (tmp_path / "Report").mkdir()
    with pytest.raises(TargetExists): create_project(conn, paths, tmp_path, "Report", "blank")
    with pytest.raises(PathOutsideProject): create_project(conn, paths, tmp_path, "CON", "blank")


def test_rename_keeps_folder_and_slug(conn, paths, project):
    p = open_project(conn, paths, project)
    q = update_project(conn, p.id, name="New Name")
    assert q.name == "New Name" and q.output_slug == p.output_slug and q.path == p.path


def test_pin_and_search(conn, paths, project):
    p = open_project(conn, paths, project); update_project(conn, p.id, pinned=True)
    assert [x.id for x in list_projects(conn, pinned=True)] == [p.id]
    assert list_projects(conn, query="zzz") == [] and list_projects(conn, query=p.name[:2].upper())


def test_manual_root_without_documentclass(conn, paths, project):
    (project / "supplementary.tex").write_text("text")
    p = open_project(conn, paths, project)
    assert update_project(conn, p.id, default_root="supplementary.tex").default_root == "supplementary.tex"
    with pytest.raises(NotFound): update_project(conn, p.id, default_root="nope.tex")


def test_missing_folder_is_flagged_then_relinked(conn, paths, project, tmp_path):
    p = open_project(conn, paths, project)
    moved = tmp_path / "moved"; project.rename(moved)
    assert get_project(conn, p.id).missing is True
    q = relink_project(conn, paths, p.id, moved)
    assert q.id == p.id and q.missing is False and q.output_slug == p.output_slug


def test_relink_refuses_folder_already_registered(conn, paths, project, tmp_path):
    other = tmp_path / "other"; other.mkdir()
    p = open_project(conn, paths, project); open_project(conn, paths, other, confirm_no_tex=True)
    with pytest.raises(TargetExists): relink_project(conn, paths, p.id, other)


def test_forget_leaves_files_and_guards_drafts(conn, paths, project):
    p = open_project(conn, paths, project)
    write_draft(paths, p.id, Draft("main.tex", "x", None, "utf-8", "lf", "2026-11-01T00:00:00+00:00"))
    with pytest.raises(HasDrafts): forget_project(conn, paths, p.id)
    forget_project(conn, paths, p.id, discard_drafts=True)
    assert (project / "main.tex").exists() and list_projects(conn) == []
    assert not (paths.history / p.id).exists()


def test_forget_removes_project_settings_only(conn, paths, project):
    from studio.projects.settings import update_settings
    p = open_project(conn, paths, project)
    update_settings(conn, paths, {"compile.timeout_s": 300}, p.id)
    update_settings(conn, paths, {"compile.timeout_s": 200})
    forget_project(conn, paths, p.id)
    assert [r['scope'] for r in conn.execute('select scope from settings')] == ['global']


@pytest.mark.parametrize("bad", ["", ".", "C:", "sub\\dir", "/x"])
def test_open_create_relink_refuse_relative_or_driveless_paths(conn, paths, project, bad):
    p = open_project(conn, paths, project)
    with pytest.raises(ProjectPathNotAllowed): open_project(conn, paths, Path(bad))
    with pytest.raises(ProjectPathNotAllowed): create_project(conn, paths, Path(bad), "X", "blank")
    with pytest.raises(ProjectPathNotAllowed): relink_project(conn, paths, p.id, Path(bad))
    assert get_project(conn, p.id).path == p.path


def test_open_create_relink_refuse_configured_output_root(conn, paths, project, tmp_path):
    from studio.projects.settings import update_settings
    out = tmp_path / "myout"; out.mkdir()
    update_settings(conn, paths, {"general.output_root": str(out)})  # a Build folder must start empty
    (out / "inner").mkdir()
    p = open_project(conn, paths, project)
    with pytest.raises(ProjectPathNotAllowed): open_project(conn, paths, out)
    with pytest.raises(ProjectPathNotAllowed): open_project(conn, paths, out / "inner")
    with pytest.raises(ProjectPathNotAllowed): open_project(conn, paths, tmp_path)  # contains it
    with pytest.raises(ProjectPathNotAllowed): create_project(conn, paths, out, "New", "blank")
    with pytest.raises(ProjectPathNotAllowed): relink_project(conn, paths, p.id, out / "inner")
    assert not (out / "New").exists()


def test_relink_resets_trust_and_redetects_roots(conn, paths, project, tmp_path):
    (project / "main.tex").write_text("\\documentclass{article}")
    (project / "extra.tex").write_text("text")
    p = open_project(conn, paths, project)
    update_project(conn, p.id, trust="trusted_shell", default_root="extra.tex")
    new = tmp_path / "new"; new.mkdir()
    (new / "other.tex").write_text("\\documentclass{article}")
    (new / "latexmkrc").write_text("# hostile")
    q = relink_project(conn, paths, p.id, new)
    assert q.trust == "restricted"
    roots = [r["rel_path"] for r in conn.execute("SELECT rel_path FROM root_files WHERE project_id=?", (p.id,))]
    assert roots == ["other.tex"] and q.default_root == "other.tex"


def test_relink_keeps_manual_root_that_still_exists_and_clears_dead_default(conn, paths, project, tmp_path):
    (project / "manual.tex").write_text("text"); (project / "gone.tex").write_text("text")
    p = open_project(conn, paths, project)
    update_project(conn, p.id, default_root="gone.tex")
    update_project(conn, p.id, default_root="manual.tex")
    new = tmp_path / "new"; new.mkdir(); (new / "manual.tex").write_text("text")
    q = relink_project(conn, paths, p.id, new)
    roots = [r["rel_path"] for r in conn.execute("SELECT rel_path FROM root_files WHERE project_id=?", (p.id,))]
    assert roots == ["manual.tex"] and q.default_root == "manual.tex"
    new2 = tmp_path / "new2"; new2.mkdir()
    r = relink_project(conn, paths, p.id, new2)
    assert r.default_root is None
    assert conn.execute("SELECT COUNT(*) FROM root_files WHERE project_id=?", (p.id,)).fetchone()[0] == 0


ARTICLE_TEX = (
    "\\documentclass[11pt]{article}\n\\usepackage{graphicx}\n\\graphicspath{{figures/}}\n\n"
    "\\title{Title}\n\\author{Author}\n\\date{\\today}\n\n\\begin{document}\n\\maketitle\n\n"
    "\\section{Introduction}\nText with a citation~\\cite{example}.\n\n"
    "\\bibliographystyle{plain}\n\\bibliography{references}\n\\end{document}\n")
ARTICLE_BIB = ("@book{example,\n  author    = {A. Author},\n  title     = {An Example Book},\n"
               "  publisher = {Publisher},\n  year      = {2026}\n}\n")


def _tex_dir(p):
    p.mkdir(parents=True, exist_ok=True)
    (p / "a.tex").write_text("x")
    return p


def test_open_subfolder_returns_containing_project(conn, paths, tmp_path):
    """Spec 6.1 (my call): `mylatex` in a subfolder of a registered project opens that project."""
    a = _tex_dir(tmp_path / "A")
    p = open_project(conn, paths, a)
    sub = a / "chapters" / "one"
    sub.mkdir(parents=True)  # no .tex files of its own: it is still the project
    q = open_project(conn, paths, Path(str(sub).upper()))
    assert q.id == p.id and q.path == p.path and len(list_projects(conn)) == 1


@pytest.mark.parametrize("prefix", ["\\\\?\\", "\\\\.\\", "//?/"])
def test_device_paths_are_refused(conn, paths, project, tmp_path, prefix):
    """`\\\\?\\C:\\x` is C:\\x under a name the comparisons with other folders don't know."""
    from studio.projects.settings import update_settings
    other = Path(prefix + str(_tex_dir(tmp_path / "other")))
    p = open_project(conn, paths, project)
    for go in (lambda: open_project(conn, paths, other), lambda: relink_project(conn, paths, p.id, other),
               lambda: create_project(conn, paths, other, "new", "blank")):
        with pytest.raises(ProjectPathNotAllowed, match="must be absolute"):
            go()
    with pytest.raises(InvalidSetting):
        update_settings(conn, paths, {"general.output_root": str(other)})


def test_a_folder_reached_through_a_share_is_the_same_folder(conn, paths, project, tmp_path):
    def share(p):
        return Path(f"\\\\localhost\\{str(p)[0]}$" + str(p)[2:])
    if not share(tmp_path).is_dir():
        pytest.skip("the drive's own share can't be opened here")
    p = open_project(conn, paths, project)
    with pytest.raises(ProjectPathNotAllowed) as e:
        open_project(conn, paths, share(project))
    assert e.value.detail["project_id"] == p.id
    with pytest.raises(ProjectPathNotAllowed, match="another project"):
        create_project(conn, paths, share(project), "inner", "blank")
    with pytest.raises(ProjectPathNotAllowed, match="app's own folders"):
        open_project(conn, paths, share(_tex_dir(paths.data / "x")))
    free = open_project(conn, paths, share(_tex_dir(tmp_path / "free")))  # shares themselves are fine
    assert free.path.startswith("\\\\localhost")


def test_open_folder_around_project_still_refused(conn, paths, tmp_path):
    p = open_project(conn, paths, _tex_dir(tmp_path / "A" / "sub"))
    with pytest.raises(ProjectPathNotAllowed) as e:
        open_project(conn, paths, tmp_path / "A")
    assert e.value.detail["reason"] == "overlaps_project" and e.value.detail["project_id"] == p.id


def test_create_inside_a_project_is_refused(conn, paths, tmp_path):
    open_project(conn, paths, _tex_dir(tmp_path / "A"))
    with pytest.raises(ProjectPathNotAllowed): create_project(conn, paths, tmp_path / "A", "inner", "blank")


def test_relink_into_another_project_is_refused_but_own_subfolder_is_allowed(conn, paths, tmp_path):
    a = open_project(conn, paths, _tex_dir(tmp_path / "A"))
    b = open_project(conn, paths, _tex_dir(tmp_path / "B"))
    with pytest.raises(ProjectPathNotAllowed): relink_project(conn, paths, b.id, _tex_dir(tmp_path / "A" / "s"))
    assert relink_project(conn, paths, a.id, _tex_dir(tmp_path / "A" / "s")).path.endswith("s")


def test_reopen_same_folder_still_returns_project(conn, paths, tmp_path):
    a = _tex_dir(tmp_path / "A")
    p = open_project(conn, paths, a)
    assert open_project(conn, paths, a).id == p.id


def test_open_without_tex_needs_confirmation(conn, paths, tmp_path):
    (tmp_path / "docs").mkdir()
    with pytest.raises(NoTexFiles):
        open_project(conn, paths, tmp_path / "docs")
    assert open_project(conn, paths, tmp_path / "docs", confirm_no_tex=True).trust == "restricted"


def test_relink_same_project_keeps_trust(conn, paths, tmp_path):
    p = open_project(conn, paths, _tex_dir(tmp_path / "A"))
    update_project(conn, p.id, trust="trusted")
    assert relink_project(conn, paths, p.id, _tex_dir(tmp_path / "B"), same_project=True).trust == "trusted"
    assert relink_project(conn, paths, p.id, _tex_dir(tmp_path / "C")).trust == "restricted"


def test_article_starter_files(conn, paths, tmp_path):
    p = create_project(conn, paths, tmp_path, "Paper", "article")
    assert (Path(p.path) / "figures").is_dir()
    assert b"\\bibliography{references}" in (Path(p.path) / "main.tex").read_bytes()
    assert (Path(p.path) / "main.tex").read_bytes() == ARTICLE_TEX.encode()
    assert (Path(p.path) / "references.bib").read_bytes() == ARTICLE_BIB.encode()
    assert p.default_root == "main.tex"


def test_default_project_dir_created_on_first_use(conn, paths, tmp_path):
    from studio.projects.settings import update_settings
    default = tmp_path / "LaTeX"
    update_settings(conn, paths, {"general.default_project_dir": str(default)})
    p = create_project(conn, paths, default, "Paper", "blank")
    assert default.is_dir() and Path(p.path) == (default / "Paper").resolve()


def test_other_missing_parent_is_not_found(conn, paths, tmp_path):
    from studio.projects.settings import update_settings
    update_settings(conn, paths, {"general.default_project_dir": str(tmp_path / "LaTeX")})
    with pytest.raises(NotFound): create_project(conn, paths, tmp_path / "elsewhere", "Paper", "blank")
    assert not (tmp_path / "elsewhere").exists()


def _built(paths, slug, *, top=True):
    """A build folder as Studio leaves it: marked at the top, or only in a subfolder (a root in sub/)."""
    from studio.build.outputs import MARKER
    out = paths.output_root / slug
    marked = out if top else out / "sub"
    marked.mkdir(parents=True)
    (marked / MARKER).write_text("pdflatex\n", encoding="utf-8")
    (marked / "main.pdf").write_bytes(b"%PDF")
    (marked / "main.aux").write_bytes(b"aux")
    return out


def _junction(link, target):
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


@pytest.mark.parametrize("top", [True, False])
def test_forget_removes_build_files(conn, paths, project, top):
    p = open_project(conn, paths, project)
    out = _built(paths, p.output_slug, top=top)
    other = _built(paths, "Other")
    forget_project(conn, paths, p.id)
    assert not out.exists()
    assert other.is_dir() and (project / "main.tex").exists()


def test_forget_leaves_a_build_folder_studio_does_not_own(conn, paths, project):
    p = open_project(conn, paths, project)
    out = paths.output_root / p.output_slug
    out.mkdir(parents=True)
    (out / "mine.pdf").write_bytes(b"keep")  # no marker
    forget_project(conn, paths, p.id)
    assert (out / "mine.pdf").read_bytes() == b"keep"


def test_forget_never_follows_a_link_out_of_the_build_folder(conn, paths, project, tmp_path):
    p = open_project(conn, paths, project)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.txt").write_bytes(b"keep")
    out = _built(paths, p.output_slug)
    _junction(out / "lnk", elsewhere)
    forget_project(conn, paths, p.id)
    assert not out.exists() and (elsewhere / "keep.txt").read_bytes() == b"keep"


def test_forget_with_the_slug_folder_a_junction_removes_nothing_there(conn, paths, project, tmp_path):
    from studio.build.outputs import MARKER
    p = open_project(conn, paths, project)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / MARKER).write_text("pdflatex\n", encoding="utf-8")
    (elsewhere / "keep.txt").write_bytes(b"keep")
    paths.output_root.mkdir(parents=True, exist_ok=True)
    _junction(paths.output_root / p.output_slug, elsewhere)
    forget_project(conn, paths, p.id)
    assert (elsewhere / "keep.txt").read_bytes() == b"keep"


def test_delete_removes_build_files_not_to_recycle_bin(conn, paths, project, monkeypatch):
    from studio.projects import registry
    trashed = []
    monkeypatch.setattr(registry, "send2trash", trashed.append)
    # The build folder's drive has no Recycle Bin: delete must not ask about it.
    monkeypatch.setattr(registry, "_drive_type", lambda path: 3 if os.path.normcase(str(path)).startswith(
        os.path.normcase(str(project))) else 4)
    p = open_project(conn, paths, project)
    out = _built(paths, p.output_slug)
    registry.check_trash_available(conn, paths, p.id)
    registry.trash_project_folders(conn, paths, p.id)
    forget_project(conn, paths, p.id)
    assert trashed == [str(project)]
    assert not out.exists()

def test_register_adds_only_the_chosen_root(conn, paths, tmp_path):
    from studio.projects.profiles import list_main_files
    one = tmp_path / "one"; one.mkdir()
    (one / "main.tex").write_text("\\documentclass{article}")
    (one / "notes.txt").write_text("not a candidate")
    p = open_project(conn, paths, one)
    mfs = list_main_files(conn, p.id)
    assert [m.rel_path for m in mfs] == ["main.tex"] and p.default_root == "main.tex"
    assert [pr.name for pr in mfs[0].profiles] == ["Default"] and mfs[0].last_profile_id == mfs[0].profiles[0].id
    two = tmp_path / "two"; two.mkdir()  # choose_root answers only for a single candidate (even with a main.tex)
    (two / "main.tex").write_text("\\documentclass{article}")
    (two / "a.tex").write_text("\\documentclass{article}")
    (two / "b.tex").write_text("\\documentclass{article}")
    q = open_project(conn, paths, two)
    assert list_main_files(conn, q.id) == [] and q.default_root is None


def test_relink_keeps_rows_whose_file_exists(conn, paths, project, tmp_path):
    from studio.projects.profiles import create_profile, list_main_files
    (project / "main.tex").write_text("\\documentclass{article}")
    (project / "manual.tex").write_text("text"); (project / "gone.tex").write_text("text")
    (project / "other.tex").write_text("\\documentclass{article}")
    p = open_project(conn, paths, project)
    update_project(conn, p.id, default_root="manual.tex")
    update_project(conn, p.id, default_root="gone.tex")
    update_project(conn, p.id, default_root="main.tex")
    before = {m.rel_path: m for m in list_main_files(conn, p.id)}
    assert set(before) == {"main.tex", "manual.tex", "gone.tex"}
    create_profile(conn, before["manual.tex"].id, name="Draft")
    new = tmp_path / "new"; new.mkdir()
    for n in ("main.tex", "manual.tex", "other.tex"):
        (new / n).write_text("\\documentclass{article}")
    q = relink_project(conn, paths, p.id, new)
    after = {m.rel_path: m for m in list_main_files(conn, p.id)}
    assert set(after) == {"main.tex", "manual.tex"}  # gone.tex removed, other.tex not added
    assert after["main.tex"] == before["main.tex"] and after["manual.tex"].profiles[1].name == "Draft"
    assert after["manual.tex"].id == before["manual.tex"].id and q.default_root == "main.tex"
