import pytest
from fastapi.testclient import TestClient

from studio.api.app import create_app
from studio.config import default_paths, ensure_dirs


def test_quit_calls_request_exit(paths):
    called = []
    app = create_app(paths, "T0KEN", 8765, request_exit=lambda: called.append(1), check_tex_on_start=False)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        c.get("/?token=T0KEN")
        assert c.post("/api/v1/app/quit").status_code == 202
    assert called == [1]


def test_quit_without_request_exit_still_202(client):
    assert client.post("/api/v1/app/quit").status_code == 202


def test_status_first_run(client, paths):
    body = client.get("/api/v1/app/status").json()
    assert body["previous_exit"] == "first_run"
    assert body["notices"] == []
    assert body["data_dir"] == str(paths.data)


def test_status_reports_old_data_folder(tmp_path):
    root = tmp_path / "root"
    (root / "data").mkdir(parents=True)
    paths = default_paths(root, tmp_path / "elsewhere")
    ensure_dirs(paths)
    app = create_app(paths, "T0KEN", 8765, check_tex_on_start=False)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        c.get("/?token=T0KEN")
        notices = c.get("/api/v1/app/status").json()["notices"]
    old = [n for n in notices if n["code"] == "old_data_folder"]
    assert len(old) == 1 and old[0]["detail"] == {"path": str(root / "data")}


def _old_output_notices(root, data):
    paths = default_paths(root, data)
    ensure_dirs(paths)
    app = create_app(paths, "T0KEN", 8765, check_tex_on_start=False)
    return [n for n in app.state.notices if n["code"] == "old_output_folder"]


def test_old_output_folder_notice(tmp_path):
    root, data = tmp_path / "root", tmp_path / "data"
    old = root / "Compiled PDFs"
    assert _old_output_notices(root, data) == []
    assert not old.exists()  # nothing is written next to the program any more
    old.mkdir(parents=True)
    assert _old_output_notices(root, data) == []  # empty: nothing to point to
    (old / "Thesis").mkdir()
    (old / "Thesis" / "main.pdf").write_bytes(b"%PDF")
    found = _old_output_notices(root, data)
    assert len(found) == 1 and found[0]["detail"] == {"path": str(old)}
    assert found[0]["message"] == (f"PDFs from earlier versions are still in {old}. New builds are kept inside the "
                                   "app; use Save PDF to put a copy where you want.")


def _stored_by_an_earlier_version(paths, folder):
    """A database as an earlier version left it: general.output_root stored, no migration marker yet."""
    import json
    from studio.db import connect, migrate
    c = connect(paths.db_file)
    try:
        migrate(c)
        c.execute("INSERT INTO settings (scope, key, value_json) VALUES ('global', 'general.output_root', ?)",
                  (json.dumps(str(folder)),))
    finally:
        c.close()


def _setting(paths):
    from studio.db import connect
    from studio.projects.settings import resolve_settings
    c = connect(paths.db_file)
    try:
        return resolve_settings(c, paths)["general.output_root"]
    finally:
        c.close()


@pytest.mark.parametrize("where", ["program_folder", "elsewhere"])
def test_a_stored_output_folder_is_migrated_once_and_named_by_the_notice(tmp_path, where):
    from studio.build.outputs import MARKER
    from studio.db import connect
    from studio.projects.registry import forget_project, open_project
    from studio.projects.settings import update_settings
    root, data = tmp_path / "root", tmp_path / "data"
    old = root / "Compiled PDFs" if where == "program_folder" else tmp_path / "MyPDFs"
    (root / "Compiled PDFs" / "Other").mkdir(parents=True)  # both exist: the stored one is named
    paths = default_paths(root, data)
    ensure_dirs(paths)
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "main.tex").write_bytes(b"x")
    _stored_by_an_earlier_version(paths, old)
    c = connect(paths.db_file)
    try:
        slug = open_project(c, paths, proj).output_slug
    finally:
        c.close()
    kept = old / slug  # the last PDF an earlier version built there
    kept.mkdir(parents=True)
    (kept / MARKER).write_text("pdflatex\n", encoding="utf-8")
    (kept / "main.pdf").write_bytes(b"%PDF")

    found = _old_output_notices(root, data)
    assert [n["detail"] for n in found] == [{"path": str(old)}]
    s = _setting(paths)
    assert (s.value, s.source) == (str(paths.output_root), "default")  # the new build root applies

    c = connect(paths.db_file)
    try:
        forget_project(c, paths, open_project(c, paths, proj).id)
        assert (kept / "main.pdf").read_bytes() == b"%PDF"  # never deleted after the migration
        update_settings(c, paths, {"general.output_root": str(tmp_path / "Chosen")})
    finally:
        c.close()
    _old_output_notices(root, data)  # a second start: the chosen Build folder stays
    assert _setting(paths).value == str(tmp_path / "Chosen")


def test_the_migration_without_a_stored_folder_changes_nothing(tmp_path):
    root, data = tmp_path / "root", tmp_path / "data"
    assert _old_output_notices(root, data) == []
    paths = default_paths(root, data)
    assert (paths.data / "build-root-migrated").read_text(encoding="utf-8") == ""
    assert _setting(paths).source == "default"


def test_old_output_folder_notice_dismissed_stays_dismissed(tmp_path):
    root, data = tmp_path / "root", tmp_path / "data"
    (root / "Compiled PDFs" / "Thesis").mkdir(parents=True)
    paths = default_paths(root, data)
    ensure_dirs(paths)
    app = create_app(paths, "T0KEN", 8765, check_tex_on_start=False)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        c.get("/?token=T0KEN")
        codes = lambda: [n["code"] for n in c.get("/api/v1/app/status").json()["notices"]]  # noqa: E731
        assert "old_output_folder" in codes()
        assert c.post("/api/v1/app/dismiss-old-output-folder").status_code == 204
        assert "old_output_folder" not in codes()  # a reload or a new window doesn't bring it back
    assert _old_output_notices(root, data) == []


def test_status_reports_the_build_root_reason(client):
    assert client.get("/api/v1/app/status").json()["build_root_reason"] is None


def test_no_old_data_notice_when_data_is_root_data(tmp_path):
    paths = default_paths(tmp_path / "root", tmp_path / "root" / "data")
    ensure_dirs(paths)
    app = create_app(paths, "T0KEN", 8765, check_tex_on_start=False)
    assert not [n for n in app.state.notices if n["code"] == "old_data_folder"]
