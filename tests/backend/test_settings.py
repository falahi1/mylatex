import pytest

from studio.errors import InvalidSetting
from studio.projects.settings import resolve_settings, update_settings


def test_defaults_report_default_source(conn, paths):
    s = resolve_settings(conn, paths)
    assert s["compile.timeout_s"].value == 120 and s["compile.timeout_s"].source == "default"
    assert s["general.output_root"].value == str(paths.output_root)


def test_precedence_default_global_project(conn, paths):
    update_settings(conn, paths, {"compile.timeout_s": 200})
    assert resolve_settings(conn, paths)["compile.timeout_s"].source == "global"
    update_settings(conn, paths, {"compile.timeout_s": 300}, "p1")
    s = resolve_settings(conn, paths, "p1")["compile.timeout_s"]
    assert (s.value, s.source) == (300, "project")
    assert resolve_settings(conn, paths)["compile.timeout_s"].value == 200


def test_none_clears_override(conn, paths):
    update_settings(conn, paths, {"compile.timeout_s": 200})
    update_settings(conn, paths, {"compile.timeout_s": None})
    assert resolve_settings(conn, paths)["compile.timeout_s"].source == "default"


@pytest.mark.parametrize("key,value", [
    ("nope", 1), ("compile.timeout_s", 1), ("compile.timeout_s", "x"),
    ("compile.default_engine", "tectonic"), ("general.output_root", "relative\\path"),
    ("general.output_root", "C:\\Compiled PDFs é"),
])
def test_invalid_values_rejected(conn, paths, key, value):
    with pytest.raises(InvalidSetting):
        update_settings(conn, paths, {key: value})


def test_invalid_batch_applies_nothing(conn, paths):
    with pytest.raises(InvalidSetting):
        update_settings(conn, paths, {"editor.font_size": 20, "nope": 1})
    assert resolve_settings(conn, paths)["editor.font_size"].value == 13


def test_global_only_key_refused_for_project(conn, paths):
    with pytest.raises(InvalidSetting):
        update_settings(conn, paths, {"general.output_root": "C:\\x"}, "p1")


def test_output_root_with_space_allowed(conn, paths):
    v = "C:\\Users\\someone\\Desktop\\mylatex_studio\\Compiled PDFs"
    update_settings(conn, paths, {"general.output_root": v})
    assert resolve_settings(conn, paths)["general.output_root"].value == v


def test_corrupt_stored_value_falls_back_with_warning(conn, paths):
    conn.execute("insert into settings(scope,key,value_json) values('global','editor.font_size','\"huge\"')")
    s = resolve_settings(conn, paths)["editor.font_size"]
    assert (s.value, s.source, s.warning) == (13, "default", "stored_value_invalid")

def test_memory_floor_is_1024_mb(conn, paths):
    # pdfLaTeX commits about 246 MiB, XeLaTeX about 393 MiB and LuaLaTeX about 200 MiB at start-up [T].
    with pytest.raises(InvalidSetting):
        update_settings(conn, paths, {"compile.memory_mb": 1023})
    update_settings(conn, paths, {"compile.memory_mb": 1024})
    assert resolve_settings(conn, paths)["compile.memory_mb"].value == 1024


def test_build_limits_have_defaults_ranges_and_are_global_only(conn, paths):
    s = resolve_settings(conn, paths)
    assert (s["build.keep_days"].value, s["build.max_mb"].value) == (30, 2048)
    for key, bad in (("build.keep_days", 0), ("build.keep_days", 366), ("build.max_mb", 99), ("build.max_mb", 100001)):
        with pytest.raises(InvalidSetting):
            update_settings(conn, paths, {key: bad})
    update_settings(conn, paths, {"build.keep_days": 1, "build.max_mb": 100000})
    assert (resolve_settings(conn, paths)["build.keep_days"].value, resolve_settings(conn, paths)["build.max_mb"].value) == (1, 100000)
    with pytest.raises(InvalidSetting):
        update_settings(conn, paths, {"build.keep_days": 5}, "p1")


def test_project_override_stored_under_project_id(conn, paths):
    update_settings(conn, paths, {"compile.timeout_s": 300}, "p1")
    rows = conn.execute("select scope from settings where key='compile.timeout_s'").fetchall()
    assert [r['scope'] for r in rows] == ['p1']


def test_output_root_refuses_registered_project_overlap_and_drive_root(conn, paths, tmp_path):
    from studio.projects.registry import open_project
    proj = tmp_path / "proj"; (proj / "sub").mkdir(parents=True)
    open_project(conn, paths, proj, confirm_no_tex=True)
    for bad in (proj, proj / "sub", tmp_path, "C:\\"):
        with pytest.raises(InvalidSetting):
            update_settings(conn, paths, {"general.output_root": str(bad)})
    update_settings(conn, paths, {"general.output_root": str(tmp_path / "elsewhere")})
    assert resolve_settings(conn, paths)["general.output_root"].value == str(tmp_path / "elsewhere")

def test_output_root_refuses_an_existing_folder_with_content(conn, paths, tmp_path):
    """Cleanup deletes old build files in the Build folder, so it must start empty (or be new)."""
    full = tmp_path / "full"
    full.mkdir()
    (full / "notes.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(InvalidSetting, match="Choose an empty folder or a new one; MyLaTeX deletes old build files in it."):
        update_settings(conn, paths, {"general.output_root": str(full)})
    assert (full / "notes.txt").is_file()
    (tmp_path / "empty").mkdir()
    update_settings(conn, paths, {"general.output_root": str(tmp_path / "empty")})  # empty: fine
    update_settings(conn, paths, {"general.output_root": str(tmp_path / "new")})  # does not exist yet: fine
    # the Build folder in use may hold build files: choosing it again is fine
    (tmp_path / "new").mkdir()
    (tmp_path / "new" / "slug").mkdir()
    update_settings(conn, paths, {"general.output_root": str(tmp_path / "new")})
    paths.output_root.mkdir(parents=True, exist_ok=True)
    (paths.output_root / "slug").mkdir(exist_ok=True)
    update_settings(conn, paths, {"general.output_root": str(paths.output_root)})  # back to the default
