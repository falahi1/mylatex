import pytest

from studio.errors import InvalidRequest, InvalidSetting, NotFound
from studio.projects.profiles import (add_main_file, create_profile, delete_profile, duplicate_profile,
                                      follow_rename, get_profile, list_main_files, remove_main_file,
                                      select_profile, update_profile)


@pytest.fixture
def pid(conn):
    conn.execute("INSERT INTO projects (id, path, name, output_slug, created_at, last_opened_at) "
                 "VALUES ('p', 'C:/p', 'p', 'p', 'x', 'x')")
    return "p"


def test_add_main_file_creates_default_profile(conn, pid):
    mf = add_main_file(conn, pid, "main.tex")
    assert mf.rel_path == "main.tex" and mf.detected == "manual"
    (p,) = mf.profiles
    assert (p.name, p.engine, p.bib_mode, p.extra_args, p.job_name, p.timeout_s, p.memory_mb) == \
        ("Default", "auto", "auto", (), None, None, None)
    assert mf.last_profile_id == p.id and p.root_id == mf.id


def test_add_main_file_is_idempotent(conn, pid):
    a = add_main_file(conn, pid, "main.tex", "auto")
    b = add_main_file(conn, pid, "main.tex", "manual")
    assert a == b and b.detected == "auto"
    assert conn.execute("SELECT COUNT(*) FROM build_profiles").fetchone()[0] == 1


def test_profile_name_unique_per_main_file_ignoring_case(conn, pid):
    a, b = add_main_file(conn, pid, "a.tex"), add_main_file(conn, pid, "b.tex")
    create_profile(conn, a.id, name="Final")
    with pytest.raises(InvalidSetting) as e:
        create_profile(conn, a.id, name="FINAL")
    assert e.value.detail == {"field": "name"}
    create_profile(conn, b.id, name="Final")  # another main file may reuse it
    with pytest.raises(InvalidSetting):
        create_profile(conn, a.id, name="default")
    with pytest.raises(InvalidSetting):
        create_profile(conn, a.id, name="")
    with pytest.raises(InvalidSetting):
        create_profile(conn, a.id, name="x" * 41)


def test_job_name_rules(conn, pid):
    a = add_main_file(conn, pid, "a.tex")
    for bad in ("-x", "a/b", "a$b", "x" * 65, "", "a\\b", "a%b"):
        with pytest.raises(InvalidSetting) as e:
            create_profile(conn, a.id, name="n" + str(len(bad)) + bad[:1], job_name=bad)
        assert e.value.detail == {"field": "job_name"}
    p = create_profile(conn, a.id, name="Handout", job_name="handout")
    assert p.job_name == "handout"
    with pytest.raises(InvalidSetting) as e:
        create_profile(conn, a.id, name="Other", job_name="Handout")
    assert e.value.detail == {"field": "job_name"}
    q = create_profile(conn, a.id, name="Third")
    with pytest.raises(InvalidSetting):
        update_profile(conn, q.id, job_name="handout")
    assert update_profile(conn, p.id, job_name="handout").job_name == "handout"  # itself is not a clash
    assert update_profile(conn, p.id, job_name=None).job_name is None


JOB_NAMES_REFUSED = ("Thesis handout", "a(b)", "con", "nul.x", "x.", ".x", "-x", "COM1", "lpt9.tex", "a'b", "a;b",
                     "a=b")
JOB_NAMES_ACCEPTED = ("handout", "thesis-draft", "v1.2", "a_b+c", "console", "com10", "x" * 64)


@pytest.mark.parametrize("bad", JOB_NAMES_REFUSED)
def test_job_name_conservative_rule_refuses(conn, pid, bad):
    """Ruling 14: letters, digits and . _ + - only; no leading - or ., no trailing ., no Windows device name."""
    a = add_main_file(conn, pid, "a.tex")
    with pytest.raises(InvalidSetting) as e:
        create_profile(conn, a.id, name="P", job_name=bad)
    assert e.value.detail == {"field": "job_name"}
    assert e.value.message == ("A job name may use letters, digits and . _ + - (up to 64), "
                               "and can't be a Windows device name.")


@pytest.mark.parametrize("good", JOB_NAMES_ACCEPTED)
def test_job_name_conservative_rule_accepts(conn, pid, good):
    a = add_main_file(conn, pid, "a.tex")
    assert create_profile(conn, a.id, name="P", job_name=good).job_name == good


def test_timeout_and_memory_bounds(conn, pid):
    a = add_main_file(conn, pid, "a.tex")
    for field, bad in (("timeout_s", 9), ("timeout_s", 3601), ("memory_mb", 1023), ("memory_mb", 65537),
                       ("timeout_s", True), ("timeout_s", "60")):
        with pytest.raises(InvalidSetting) as e:
            create_profile(conn, a.id, name="x", **{field: bad})
        assert e.value.detail == {"field": field}
    p = create_profile(conn, a.id, name="ok", timeout_s=10, memory_mb=65536)
    assert (p.timeout_s, p.memory_mb) == (10, 65536)
    p = update_profile(conn, p.id, timeout_s=None, memory_mb=None)
    assert (p.timeout_s, p.memory_mb) == (None, None)


def test_engine_bib_and_extra_args_validation(conn, pid):
    a = add_main_file(conn, pid, "a.tex")
    for field, bad in (("engine", "tex"), ("bib_mode", "x"), ("bib_mode", "biber"), ("extra_args", ["a"] * 17),
                       ("extra_args", "a"), ("extra_args", [1]), ("bogus", 1)):
        with pytest.raises(InvalidSetting) as e:
            create_profile(conn, a.id, name="x", **{field: bad})
        assert e.value.detail == {"field": field}
    p = create_profile(conn, a.id, name="x", engine="xelatex", bib_mode="always", extra_args=["-8bit"])
    assert (p.engine, p.bib_mode, p.extra_args) == ("xelatex", "always", ("-8bit",))
    assert get_profile(conn, p.id) == p


def test_delete_last_profile_refused(conn, pid):
    a = add_main_file(conn, pid, "a.tex")
    with pytest.raises(InvalidRequest):
        delete_profile(conn, a.profiles[0].id)
    second = create_profile(conn, a.id, name="Two")
    delete_profile(conn, second.id)
    assert len(list_main_files(conn, pid)[0].profiles) == 1
    with pytest.raises(NotFound):
        get_profile(conn, second.id)


def test_delete_last_used_profile_repoints_to_oldest(conn, pid):
    a = add_main_file(conn, pid, "a.tex")
    two = create_profile(conn, a.id, name="Two")
    create_profile(conn, a.id, name="Three")
    select_profile(conn, pid, two.id)
    delete_profile(conn, two.id)
    mf = list_main_files(conn, pid)[0]
    assert mf.last_profile_id == a.profiles[0].id


def test_duplicate_names_copy(conn, pid):
    a = add_main_file(conn, pid, "a.tex")
    base = create_profile(conn, a.id, name="Final", engine="xelatex", job_name="final")
    c1 = duplicate_profile(conn, base.id)
    c2 = duplicate_profile(conn, base.id)
    assert (c1.name, c2.name) == ("Final copy", "Final copy 2")
    assert c1.engine == "xelatex" and c1.id != base.id and c1.job_name is None


def test_select_profile_sets_default_root_and_last_profile(conn, pid):
    a, b = add_main_file(conn, pid, "a.tex"), add_main_file(conn, pid, "b.tex")
    extra = create_profile(conn, b.id, name="Two")
    select_profile(conn, pid, extra.id)
    assert conn.execute("SELECT default_root_id FROM projects WHERE id=?", (pid,)).fetchone()[0] == b.id
    assert {m.rel_path: m.last_profile_id for m in list_main_files(conn, pid)} == \
        {"a.tex": a.profiles[0].id, "b.tex": extra.id}
    other = create_profile(conn, a.id, name="Other")
    with pytest.raises(NotFound):
        select_profile(conn, "nope", other.id)


def test_remove_main_file_removes_profiles_and_clears_default(conn, pid):
    a = add_main_file(conn, pid, "a.tex")
    select_profile(conn, pid, a.profiles[0].id)
    remove_main_file(conn, pid, a.id)
    assert list_main_files(conn, pid) == []
    assert conn.execute("SELECT COUNT(*) FROM build_profiles").fetchone()[0] == 0
    assert conn.execute("SELECT default_root_id FROM projects WHERE id=?", (pid,)).fetchone()[0] is None
    with pytest.raises(NotFound):
        remove_main_file(conn, pid, a.id)


def test_follow_rename_file_and_folder(conn, pid):
    add_main_file(conn, pid, "main.tex")
    add_main_file(conn, pid, "ch/a.tex")
    add_main_file(conn, pid, "ch/sub/b.tex")
    add_main_file(conn, pid, "chapters.tex")
    follow_rename(conn, pid, "main.tex", "thesis.tex")
    follow_rename(conn, pid, "ch", "chapters")
    assert [m.rel_path for m in list_main_files(conn, pid)] == \
        ["chapters.tex", "chapters/a.tex", "chapters/sub/b.tex", "thesis.tex"]


def test_follow_rename_onto_a_missing_main_file(conn, pid):
    a, b = add_main_file(conn, pid, "ch/a.tex"), add_main_file(conn, pid, "ch/b.tex")
    dead = add_main_file(conn, pid, "parts/A.tex")
    select_profile(conn, pid, dead.last_profile_id)
    assert follow_rename(conn, pid, "ch", "parts") == 2
    assert {(m.id, m.rel_path) for m in list_main_files(conn, pid)} == {(a.id, "parts/a.tex"), (b.id, "parts/b.tex")}
    assert conn.execute("SELECT default_root_id FROM projects").fetchone()[0] == a.id
    follow_rename(conn, pid, "parts/a.tex", "parts/A.tex")  # only the case changes: its own record stays
    assert {m.rel_path for m in list_main_files(conn, pid)} == {"parts/A.tex", "parts/b.tex"}


def test_extra_args_checked_against_project_trust(conn, pid):
    a = add_main_file(conn, pid, "a.tex")
    conn.execute("UPDATE projects SET trust = 'restricted' WHERE id = ?", (pid,))
    create_profile(conn, a.id, name="ok", extra_args=["-halt-on-error"])
    with pytest.raises(InvalidSetting) as e:
        create_profile(conn, a.id, name="draft", extra_args=["-draftmode"])
    assert e.value.detail == {"field": "extra_args", "arg": "-draftmode"}
    p = create_profile(conn, a.id, name="plain")
    with pytest.raises(InvalidSetting):
        update_profile(conn, p.id, extra_args=["-draftmode"])
    conn.execute("UPDATE projects SET trust = 'trusted' WHERE id = ?", (pid,))
    assert update_profile(conn, p.id, extra_args=["-draftmode"]).extra_args == ("-draftmode",)
    for trust in ("restricted", "trusted", "trusted_shell"):
        conn.execute("UPDATE projects SET trust = ? WHERE id = ?", (trust, pid))
        with pytest.raises(InvalidSetting, match="trust level"):
            update_profile(conn, p.id, extra_args=["-shell-escape"])


def test_duplicate_of_a_long_name_fits_the_limit(conn, pid):
    a = add_main_file(conn, pid, "a.tex")
    src = create_profile(conn, a.id, name="x" * 40)
    first = duplicate_profile(conn, src.id)
    second = duplicate_profile(conn, src.id)
    assert first.name == "x" * 35 + " copy" and second.name == "x" * 33 + " copy 2"
    assert len(first.name) <= 40 and len(second.name) <= 40
