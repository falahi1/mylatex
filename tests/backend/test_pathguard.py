import subprocess
from pathlib import Path

import pytest

from studio.errors import NotFound, PathOutsideProject
from studio.files.pathguard import resolve_in_project


@pytest.mark.parametrize("bad", [
    "", ".", "..", "../x", "a/../../x", "C:/x", "C:\\x", "C:x", "\\\\srv\\s\\x", "/x", "\\x",
    "a:b.tex", "main.tex:evil", "CON", "con.tex", "NUL", "aux.tex", "COM1", "LPT9.txt",
    "name.", "name ", "dir./x", "a\x00b", "a<b", "a>b", 'a"b', "a|b", "a?b", "a*b", "a\ud800b.tex",
])
def test_rejects_unsafe(project, bad):
    with pytest.raises(PathOutsideProject):
        resolve_in_project(project, bad)


def test_accepts_nested_spaces_and_unicode(project):
    p = resolve_in_project(project, "My Chapters/Réport one.tex")
    assert p == project.resolve() / "My Chapters" / "Réport one.tex"


def test_backslash_and_slash_equivalent(project):
    assert resolve_in_project(project, "a\\b.tex") == resolve_in_project(project, "a/b.tex")


def test_inner_dotdot_inside_project_is_allowed(project):
    assert resolve_in_project(project, "a/../main.tex") == project.resolve() / "main.tex"


def test_must_exist(project):
    assert resolve_in_project(project, "main.tex", must_exist=True).exists()
    with pytest.raises(NotFound):
        resolve_in_project(project, "nope.tex", must_exist=True)


def test_junction_escape_rejected(project, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(project / "link"), str(outside)], check=True, capture_output=True)
    with pytest.raises(PathOutsideProject):
        resolve_in_project(project, "link/secret.txt")


def test_project_path_comparison_ignores_case(project):
    assert resolve_in_project(Path(str(project).upper()), "main.tex").name.lower() == "main.tex"


@pytest.mark.parametrize("spelling", ["main.tex", "MAIN.TEX", "sub/../main.tex", "sub\\..\\main.tex"])
def test_canonical_rel_is_one_spelling_with_on_disk_case(project, spelling):
    from studio.files.pathguard import canonical_rel
    (project / "sub").mkdir()
    assert canonical_rel(project, spelling) == "main.tex"


def test_canonical_rel_uses_posix_separators_and_still_guards(project):
    from studio.files.pathguard import canonical_rel
    (project / "Sub").mkdir(); (project / "Sub" / "a.tex").write_bytes(b"x")
    assert canonical_rel(project, "sub\\A.TEX") == "Sub/a.tex"
    with pytest.raises(PathOutsideProject):
        canonical_rel(project, "../x")