"""Explanations and the engine suggestion on real MiKTeX builds (installer off, in pytest's tmp_path).

Each fixture under fixtures/errors/ is built and must give a problem with its explanation id. The ones that do
not depend on the engine are built with all three engines. unicode_char needs pdfLaTeX (the other engines read
the character), and unicode-math is not installed in every MiKTeX, so its cases are skipped without it.
"""
import subprocess
from pathlib import Path

import pytest

from studio.diagnostics.explain import actions_for, explain
from studio.projects.profiles import list_main_files, update_profile
from studio.projects.registry import open_project

from test_build_integration import build, mgr, project_with  # noqa: F401 (fixtures)

pytestmark = pytest.mark.tex

ERRORS = Path(__file__).parent / "fixtures" / "errors"
ENGINES = ("pdflatex", "xelatex", "lualatex")
EVERY_ENGINE = {"undefined_command", "math_outside_math", "unbalanced_braces", "missing_package", "missing_file"}
EXPLANATION_ID = {"fontspec": "needs_xetex_or_luatex"}  # the other fixtures are named by their id


def _installed(sty):
    out = subprocess.run(["kpsewhich", "--miktex-disable-installer", sty], capture_output=True, text=True, timeout=60).stdout.strip()
    return bool(out)


def _cases():
    cases = []
    for f in sorted(ERRORS.glob("*.tex")):
        if f.stem == "unicode-math":
            continue
        for engine in (ENGINES if f.stem in EVERY_ENGINE else ("pdflatex",)):
            cases.append(pytest.param(f, engine, id=f"{f.stem}-{engine}"))
    return cases


def test_there_is_a_fixture_for_each_of_the_20_ids():
    stems = {EXPLANATION_ID.get(f.stem, f.stem) for f in ERRORS.glob("*.tex") if f.stem != "unicode-math"}
    assert len(stems) == 20


@pytest.mark.parametrize("fixture, engine", _cases())
def test_a_fixture_yields_its_explanation(fixture, engine, project_with, build):
    folder = project_with(files={"main.tex": fixture.read_text(encoding="utf-8")})
    row, ps = build(folder, engine=engine)
    assert row.status == "failed" or fixture.stem in ("unicode_char",)
    ids = [e.id for p in ps if (e := explain(p.category, p.message))]
    assert EXPLANATION_ID.get(fixture.stem, fixture.stem) in ids, [(p.category, p.message) for p in ps]


@pytest.mark.parametrize("package", ["fontspec", "unicode-math"])
@pytest.mark.parametrize("engine", ["xelatex", "lualatex"])
def test_fontspec_switch_then_builds(package, engine, project_with, build, conn, paths):
    if not _installed(f"{package}.sty"):
        pytest.skip(f"{package}.sty is not installed in this MiKTeX")
    text = (ERRORS / f"{package}.tex").read_text(encoding="utf-8")
    folder = project_with(files={"main.tex": text})
    proj = open_project(conn, paths, folder)
    profile = list_main_files(conn, proj.id)[0].profiles[0]
    update_profile(conn, profile.id, engine="pdflatex")
    row, ps = build(folder, profile_id=profile.id)
    assert row.status == "failed"
    problem = next(p for p in ps if p.category == "engine_unsupported")
    assert problem.detail == {"package": package}
    assert actions_for(problem, "pdflatex", "restricted") == [
        {"kind": "use_engine", "engine": "xelatex"}, {"kind": "use_engine", "engine": "lualatex"}]
    update_profile(conn, profile.id, engine=engine)
    row, ps = build(folder, profile_id=profile.id)
    assert row.status in ("succeeded", "succeeded_with_warnings"), [(p.category, p.message) for p in ps]
