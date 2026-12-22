import sqlite3

import pytest

from studio.db import connect, migrate
from studio.errors import Conflict


def test_migrate_fresh_creates_tables(conn):
    names = {r["name"] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert {"projects", "root_files", "settings", "history_entries"} <= names
    assert conn.execute("pragma user_version").fetchone()[0] == 6


def test_migrate_is_idempotent(conn):
    assert migrate(conn) == 6


def test_migrate_applies_only_newer_scripts(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    (d / "0001_a.sql").write_text("create table a(x);")
    c = connect(tmp_path / "t.db")
    try:
        assert migrate(c, d) == 1
        (d / "0002_b.sql").write_text("create table b(x);")
        assert migrate(c, d) == 2
        assert c.execute("select count(*) from sqlite_master where name in ('a','b')").fetchone()[0] == 2
    finally:
        c.close()


def test_failed_migration_rolls_back(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    (d / "0001_bad.sql").write_text("create table ok(x); not valid sql;")
    c = connect(tmp_path / "t.db")
    try:
        with pytest.raises(sqlite3.Error):
            migrate(c, d)
        assert c.execute("pragma user_version").fetchone()[0] == 0
        assert c.execute("select count(*) from sqlite_master where name='ok'").fetchone()[0] == 0
    finally:
        c.close()


def test_foreign_keys_enabled(conn):
    assert conn.execute("pragma foreign_keys").fetchone()[0] == 1


def test_errors_carry_codes():
    e = Conflict("x", {"disk_hash": None})
    assert (e.code, e.status, e.detail) == ("conflict", 409, {"disk_hash": None})

def test_migration_2_adds_build_tables(conn):
    names = {r["name"] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert {"builds", "problems"} <= names


def test_migration_3_adds_agent_changes(conn):
    conn.execute("insert into projects (id,path,name,output_slug,created_at,last_opened_at) values ('p','C:/p','p','p','t','t')")
    row = ("c", "p", "a.tex", "s", "Claude", "agent-claude", "r", "t", "old", "new", 1, 1, 1, 0)
    sql = ("insert into agent_changes (id,project_id,rel_path,session_id,label,colour,reason,created_at,"
           "before_text,after_text,start_line,end_line,occurrences,occurrence,state) "
           "values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql, (*row, "maybe"))
    conn.execute(sql, (*row, "pending"))
    conn.execute("delete from projects where id='p'")
    assert conn.execute("select count(*) from agent_changes").fetchone()[0] == 0


def test_deleting_a_project_cascades_to_builds_and_problems(conn):
    conn.execute("insert into projects (id,path,name,output_slug,created_at,last_opened_at) values ('p','C:/p','p','p','t','t')")
    conn.execute("insert into builds (id,project_id,root,engine,status,created_at) values ('b','p','main.tex','pdflatex','queued','t')")
    conn.execute("insert into problems (build_id,severity,category,message) values ('b','error','latex_error','m')")
    conn.execute("delete from projects where id='p'")
    assert conn.execute("select count(*) from problems").fetchone()[0] == 0


def test_bad_status_rejected(conn):
    conn.execute("insert into projects (id,path,name,output_slug,created_at,last_opened_at) values ('p','C:/p','p','p','t','t')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("insert into builds (id,project_id,root,engine,status,created_at) values ('b','p','m','pdflatex','nope','t')")


def test_previews_path_created(paths):
    assert paths.previews == paths.data / "previews" and paths.previews.is_dir()


@pytest.mark.parametrize("name,status,code", [
    ("NoRootFile", 400, "no_root_file"),
    ("PathTooLong", 400, "path_too_long"),
    ("InvalidEngine", 400, "invalid_engine"),
    ("TexNotFound", 503, "tex_not_found"),
    ("OutputNotOwned", 409, "output_not_owned"),
    ("BuildNotFound", 404, "build_not_found"),
    ("NoPdf", 404, "no_pdf"),
    ("PackageInstallFailed", 502, "package_install_failed"),
    ("PackageFileNotAllowed", 400, "package_file_not_allowed"),
])
def test_build_errors_carry_codes(name, status, code):
    import studio.errors as errors
    e = getattr(errors, name)("m")
    assert (e.status, e.code) == (status, code)


def test_0004_migrates_a_0_2_0_database(tmp_path):
    import shutil
    from studio.db import MIGRATIONS_DIR
    from studio.projects.profiles import list_main_files
    old = tmp_path / "m"
    old.mkdir()
    for f in MIGRATIONS_DIR.glob("000[123]_*.sql"):
        shutil.copy(f, old / f.name)
    conn = connect(tmp_path / "t.db")
    try:
        assert migrate(conn, old) == 3
        for pid in ("A", "B"):
            conn.execute("INSERT INTO projects (id, path, name, output_slug, created_at, last_opened_at) "
                         "VALUES (?, ?, ?, ?, 'x', 'x')", (pid, f"C:/p{pid}", pid, pid))
        rows = [("a-main", "A", "main.tex", "auto"), ("a-tikz", "A", "fig/tikz.tex", "auto"),
                ("a-slides", "A", "slides.tex", "auto"), ("a-notes", "A", "notes.tex", "manual"),
                ("b-main", "B", "main.tex", "auto")]
        for i, p, rel, det in rows:
            conn.execute("INSERT INTO root_files (id, project_id, rel_path, detected) VALUES (?, ?, ?, ?)",
                         (i, p, rel, det))
        conn.execute("UPDATE projects SET default_root_id='a-main' WHERE id='A'")
        conn.execute("UPDATE projects SET default_root_id='b-main' WHERE id='B'")
        conn.execute("INSERT INTO settings VALUES ('A', 'compile.default_engine', '\"xelatex\"')")
        conn.execute("INSERT INTO builds (id, project_id, root, engine, status, created_at) "
                     "VALUES ('b1', 'A', 'slides.tex', 'pdflatex', 'succeeded', 'x')")
        conn.execute("INSERT INTO builds (id, project_id, root, engine, status, created_at) "
                     "VALUES ('b2', 'A', 'sub/Deep.name.tex', 'pdflatex', 'failed', 'x')")
        assert migrate(conn) == 6
        a, b = list_main_files(conn, "A"), list_main_files(conn, "B")
        assert [m.rel_path for m in a] == ["main.tex", "notes.tex", "slides.tex"]
        assert all(p.engine == "xelatex" and p.name == "Default" for m in a for p in m.profiles)
        assert [p.engine for m in b for p in m.profiles] == ["auto"]
        assert all(m.last_profile_id == m.profiles[0].id for m in a)
        jobs = dict(conn.execute("SELECT id, job_name FROM builds").fetchall())
        assert jobs == {"b1": "slides", "b2": "Deep.name"}
        assert conn.execute("SELECT root_id FROM builds WHERE id='b1'").fetchone()[0] == "a-slides"
        slides = next(m for m in a if m.id == "a-slides")
        assert conn.execute("SELECT profile_id, profile_snapshot FROM builds WHERE id='b1'").fetchone()[:] == (
            slides.profiles[0].id, None)  # the PDF pane pairs a build by (root_id, profile_id)
        assert conn.execute("SELECT root_id, profile_id FROM builds WHERE id='b2'").fetchone()[:] == (None, None)
    finally:
        conn.close()


def test_0005_merges_bibtex_and_biber_into_always_and_keeps_build_links(tmp_path):
    import json
    import shutil
    from studio.db import MIGRATIONS_DIR
    old = tmp_path / "m"
    old.mkdir()
    for f in MIGRATIONS_DIR.glob("000[1234]_*.sql"):
        shutil.copy(f, old / f.name)
    conn = connect(tmp_path / "t.db")
    try:
        assert migrate(conn, old) == 4
        conn.execute("INSERT INTO projects (id, path, name, output_slug, created_at, last_opened_at) "
                     "VALUES ('A', 'C:/pA', 'A', 'A', 'x', 'x')")
        conn.execute("INSERT INTO root_files (id, project_id, rel_path, detected) VALUES ('r', 'A', 'main.tex', 'manual')")
        for pid, mode in (("p1", "auto"), ("p2", "bibtex"), ("p3", "biber"), ("p4", "none")):
            conn.execute("INSERT INTO build_profiles (id, root_id, name, bib_mode, created_at) VALUES (?, 'r', ?, ?, 'x')",
                         (pid, pid, mode))
        conn.execute("UPDATE root_files SET profile_id = 'p3' WHERE id = 'r'")
        snap = json.dumps({"profile_id": "p3", "bib_mode": "biber"})
        conn.execute("INSERT INTO builds (id, project_id, root, engine, status, created_at, root_id, profile_id, "
                     "profile_snapshot) VALUES ('b1', 'A', 'main.tex', 'pdflatex', 'succeeded', 'x', 'r', 'p3', ?)", (snap,))
        assert migrate(conn) == 6
        modes = dict(conn.execute("SELECT id, bib_mode FROM build_profiles").fetchall())
        assert modes == {"p1": "auto", "p2": "always", "p3": "always", "p4": "none"}
        row = conn.execute("SELECT profile_id, profile_snapshot FROM builds WHERE id = 'b1'").fetchone()
        assert row[0] == "p3"  # rebuilding the table must not null the build's profile link
        assert json.loads(row[1])["bib_mode"] == "always"
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE build_profiles SET bib_mode = 'biber' WHERE id = 'p1'")
        conn.execute("DELETE FROM root_files WHERE id = 'r'")  # the cascade from root_files still works
        assert conn.execute("SELECT count(*) FROM build_profiles").fetchone()[0] == 0
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_0006_marks_the_changes_that_created_a_file(tmp_path):
    import shutil
    from studio.db import MIGRATIONS_DIR
    old = tmp_path / "m"
    old.mkdir()
    for f in MIGRATIONS_DIR.glob("000[12345]_*.sql"):
        shutil.copy(f, old / f.name)
    conn = connect(tmp_path / "t.db")
    try:
        assert migrate(conn, old) == 5
        conn.execute("INSERT INTO projects (id, path, name, output_slug, created_at, last_opened_at) "
                     "VALUES ('A', 'C:/pA', 'A', 'A', 'x', 'x')")
        for i, before in (("made", ""), ("edited", "b\n")):
            conn.execute("INSERT INTO agent_changes VALUES (?, 'A', 'main.tex', 's', 'Claude', 'agent-claude', '', 'x', "
                         "?, 'B\n', 1, 1, 1, 0, 'pending')", (i, before))
        assert migrate(conn) == 6
        assert dict(conn.execute("SELECT id, created FROM agent_changes").fetchall()) == {"made": 1, "edited": 0}
    finally:
        conn.close()
