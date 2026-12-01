from conftest import insert_project
from studio.files.atomic import hash_bytes
from studio.files.history import prune, record


def test_history_records_and_dedupes(conn, paths):
    pid = insert_project(conn, "p1")
    a = record(conn, paths, pid, "a.tex", b"v1", "before_save")
    b = record(conn, paths, pid, "a.tex", b"v1", "before_save")
    assert a != b
    assert len(list((paths.history / pid).iterdir())) == 1
    row = conn.execute("select * from history_entries where id=?", (a,)).fetchone()
    assert row["content_hash"] == hash_bytes(b"v1") and row["size"] == 2


def test_prune_keeps_newest_and_removes_unreferenced_blobs(conn, paths):
    pid = insert_project(conn, "p1")
    old = record(conn, paths, pid, "a.tex", b"old", "before_save")
    new = record(conn, paths, pid, "a.tex", b"new", "before_save")
    conn.execute("update history_entries set created_at='2000-01-01T00:00:00+00:00' where id=?", (old,))
    assert prune(conn, paths, pid) == 1
    assert not (paths.history / pid / hash_bytes(b"old")).exists()
    assert (paths.history / pid / hash_bytes(b"new")).exists()


def test_prune_never_removes_only_copy_even_if_old(conn, paths):
    pid = insert_project(conn, "p1")
    only = record(conn, paths, pid, "a.tex", b"x", "before_save")
    conn.execute("update history_entries set created_at='2000-01-01T00:00:00+00:00' where id=?", (only,))
    assert prune(conn, paths, pid) == 0


def test_prune_enforces_size_limit(conn, paths):
    pid = insert_project(conn, "p1")
    for i in range(3): record(conn, paths, pid, "a.tex", bytes([i]) * 10, "before_save")
    assert prune(conn, paths, pid, max_bytes=15) == 2


def test_prune_keeps_blob_still_referenced_by_surviving_row(conn, paths):
    pid = insert_project(conn, "p1")
    old = record(conn, paths, pid, "a.tex", b"same", "before_save")
    record(conn, paths, pid, "b.tex", b"same", "before_save")
    conn.execute("update history_entries set created_at='2000-01-01T00:00:00+00:00' where id=?", (old,))
    record(conn, paths, pid, "a.tex", b"newer", "before_save")
    assert prune(conn, paths, pid) == 1
    assert (paths.history / pid / hash_bytes(b"same")).exists()


def test_list_entries_newest_first_and_scoped(conn, paths):
    from studio.files.history import list_entries
    pid = insert_project(conn, "p1")
    other = insert_project(conn, "p2")
    a = record(conn, paths, pid, "a.tex", b"v1", "before_save")
    b = record(conn, paths, pid, "a.tex", b"v2", "before_save")
    record(conn, paths, pid, "b.tex", b"x", "before_save")
    record(conn, paths, other, "a.tex", b"y", "before_save")
    got = list_entries(conn, pid, "a.tex")
    assert [e.id for e in got] == [b, a]
    assert got[0].size == 2 and got[0].reason == "before_save" and got[0].rel_path == "a.tex"


def test_read_entry_returns_bytes(conn, paths):
    from studio.files.history import read_entry
    pid = insert_project(conn, "p1")
    a = record(conn, paths, pid, "a.tex", b"v1", "before_save")
    entry, data = read_entry(conn, paths, pid, a)
    assert data == b"v1" and entry.id == a


def test_history_entry_with_missing_blob_is_404(conn, paths):
    import pytest
    from studio.errors import NotFound
    from studio.files.history import read_entry
    pid = insert_project(conn, "p1")
    a = record(conn, paths, pid, "a.tex", b"v1", "before_save")
    (paths.history / pid / hash_bytes(b"v1")).unlink()
    with pytest.raises(NotFound):
        read_entry(conn, paths, pid, a)


def test_read_entry_of_another_project_or_unknown_is_404(conn, paths):
    import pytest
    from studio.errors import NotFound
    from studio.files.history import read_entry
    pid = insert_project(conn, "p1")
    other = insert_project(conn, "p2")
    a = record(conn, paths, pid, "a.tex", b"v1", "before_save")
    with pytest.raises(NotFound):
        read_entry(conn, paths, other, a)
    with pytest.raises(NotFound):
        read_entry(conn, paths, pid, "nope")
