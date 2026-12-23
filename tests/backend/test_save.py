import os
import stat
import threading
from pathlib import Path

import pytest

from conftest import insert_project
from studio.db import connect
from studio.errors import (Conflict, FileLocked, FileTooLarge, NotFound, NotText,
                           PathOutsideProject, TargetExists, Unencodable)
from studio.files import save as save_module
from studio.files.atomic import hash_bytes
from studio.files.drafts import Draft, list_drafts, write_draft
from studio.files.save import (MAX_TEXT_BYTES, ConflictInfo, SaveItem, read_text, recent_writes, save_all,
                               save_text)


@pytest.fixture(autouse=True)
def _project_row(conn):
    insert_project(conn, "p1")


def save(conn, paths, project, rel, text, base, enc="utf-8", eol="lf"):
    return save_text(conn, paths, "p1", project, rel, text, base, enc, eol)


def test_read_returns_raw_byte_hash(project):
    f = read_text(project, "main.tex")
    assert f.content == "hello\n" and f.hash == hash_bytes(b"hello\n")


@pytest.mark.parametrize("step", ["stat", "read"])
def test_file_that_vanishes_while_it_is_read_is_not_found(project, monkeypatch, step):
    target = project / "main.tex"

    def gone(real):
        def wrapper(path, *args, **kwargs):
            if path == target:
                target.unlink(missing_ok=True)
            return real(path, *args, **kwargs)
        return wrapper
    if step == "read":
        monkeypatch.setattr(save_module, "_read_bytes_with_retry", gone(save_module._read_bytes_with_retry))
    else:
        monkeypatch.setattr(Path, "is_dir", gone(Path.is_dir))
    with pytest.raises(NotFound) as e:
        read_text(project, "main.tex")
    assert e.value.detail == {"path": "main.tex"}


def test_save_replaces_and_returns_new_hash(conn, paths, project):
    r = save(conn, paths, project, "main.tex", "new\n", hash_bytes(b"hello\n"))
    assert (project / "main.tex").read_bytes() == b"new\n" and r.hash == hash_bytes(b"new\n")


def test_history_holds_previous_version(conn, paths, project):
    r = save(conn, paths, project, "main.tex", "new\n", hash_bytes(b"hello\n"))
    row = conn.execute("select * from history_entries where id=?", (r.history_id,)).fetchone()
    assert (paths.history / "p1" / row["content_hash"]).read_bytes() == b"hello\n"
    assert row["reason"] == "before_save"


def test_stale_base_hash_conflicts_and_writes_nothing(conn, paths, project):
    (project / "main.tex").write_bytes(b"external\n")
    with pytest.raises(Conflict) as e:
        save(conn, paths, project, "main.tex", "mine\n", hash_bytes(b"hello\n"))
    assert e.value.detail == {"disk_hash": hash_bytes(b"external\n")}
    assert (project / "main.tex").read_bytes() == b"external\n"


def test_file_deleted_on_disk_conflicts_and_is_not_recreated(conn, paths, project):
    h = hash_bytes(b"hello\n")
    (project / "main.tex").unlink()
    with pytest.raises(Conflict) as e:
        save(conn, paths, project, "main.tex", "mine\n", h)
    assert e.value.detail == {"disk_hash": None} and not (project / "main.tex").exists()


def test_null_base_hash_creates_new_file_without_history(conn, paths, project):
    r = save(conn, paths, project, "new.tex", "x\n", None)
    assert (project / "new.tex").read_bytes() == b"x\n" and r.history_id is None


def test_null_base_hash_refuses_existing_file(conn, paths, project):
    with pytest.raises(Conflict):
        save(conn, paths, project, "main.tex", "x\n", None)


def test_missing_parent_folder_is_not_created(conn, paths, project):
    with pytest.raises(NotFound):
        save(conn, paths, project, "sub/new.tex", "x\n", None)
    assert not (project / "sub").exists()


def test_read_only_file_reports_and_keeps_content_and_draft(conn, paths, project):
    write_draft(paths, "p1", Draft("main.tex", "mine\n", hash_bytes(b"hello\n"), "utf-8", "lf", "2026-11-01T00:00:00+00:00"))
    os.chmod(project / "main.tex", stat.S_IREAD)
    try:
        with pytest.raises(FileLocked) as e:
            save(conn, paths, project, "main.tex", "mine\n", hash_bytes(b"hello\n"))
        assert e.value.detail == {"reason": "read_only"}
        assert (project / "main.tex").read_bytes() == b"hello\n" and list_drafts(paths, "p1")
        assert conn.execute("select count(*) from history_entries").fetchone()[0] == 0
    finally:
        os.chmod(project / "main.tex", stat.S_IWRITE)


def test_unencodable_writes_nothing(conn, paths, project):
    raw = "é\n".encode("cp1252")
    (project / "w.tex").write_bytes(raw)
    with pytest.raises(Unencodable):
        save(conn, paths, project, "w.tex", "Ω\n", hash_bytes(raw), "cp1252", "lf")
    assert (project / "w.tex").read_bytes() == raw
    assert conn.execute("select count(*) from history_entries").fetchone()[0] == 0


def test_save_without_changes_is_byte_identical_for_crlf_bom(conn, paths, project):
    raw = b"\xef\xbb\xbfa\r\nb\r\n"
    (project / "c.tex").write_bytes(raw)
    f = read_text(project, "c.tex")
    save(conn, paths, project, "c.tex", f.content, f.hash, f.encoding, f.eol)
    assert (project / "c.tex").read_bytes() == raw


def test_save_clears_draft(conn, paths, project):
    write_draft(paths, "p1", Draft("main.tex", "x", None, "utf-8", "lf", "2026-11-01T00:00:00+00:00"))
    save(conn, paths, project, "main.tex", "x\n", hash_bytes(b"hello\n"))
    assert list_drafts(paths, "p1") == []


def test_concurrent_saves_one_wins(conn, paths, project):
    h = hash_bytes(b"hello\n")
    results = []

    def run(text):
        c = connect(paths.db_file)
        try:
            results.append(("ok", save(c, paths, project, "main.tex", text, h)))
        except Conflict:
            results.append(("conflict", None))
        finally:
            c.close()

    ts = [threading.Thread(target=run, args=(t,)) for t in ("a\n", "b\n")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(r[0] for r in results) == ["conflict", "ok"]


def test_read_too_large_and_binary(project):
    (project / "big.tex").write_bytes(b"x" * (MAX_TEXT_BYTES + 1))
    with pytest.raises(FileTooLarge):
        read_text(project, "big.tex")
    (project / "b.pdf").write_bytes(b"%PDF\x00")
    with pytest.raises(NotText):
        read_text(project, "b.pdf")


def test_save_outside_project_rejected(conn, paths, project):
    with pytest.raises(PathOutsideProject):
        save(conn, paths, project, "../x.tex", "x", None)


def test_recent_writes_recognises_own_save_then_expires(conn, paths, project, monkeypatch):
    save(conn, paths, project, "main.tex", "new\n", hash_bytes(b"hello\n"))
    target = (project / "main.tex").resolve()
    assert recent_writes.was_own(target, hash_bytes(b"new\n"))
    assert not recent_writes.was_own(target, hash_bytes(b"other\n"))
    import studio.files.save as mod
    real = mod.time.monotonic()
    monkeypatch.setattr(mod.time, "monotonic", lambda: real + 11)
    assert not recent_writes.was_own(target, hash_bytes(b"new\n"))


def test_read_locked_file_reports_file_locked(project, share_lock):
    lock, release = share_lock
    lock(project / "main.tex")
    with pytest.raises(FileLocked) as e:
        read_text(project, "main.tex")
    assert e.value.detail == {"reason": "locked"}
    release()
    assert read_text(project, "main.tex").content == "hello\n"


def test_save_locked_file_reports_file_locked_and_keeps_bytes_and_draft(conn, paths, project, share_lock):
    lock, release = share_lock
    write_draft(paths, "p1", Draft("main.tex", "mine\n", hash_bytes(b"hello\n"), "utf-8", "lf", "2026-11-01T00:00:00+00:00"))
    lock(project / "main.tex")
    with pytest.raises(FileLocked):
        save(conn, paths, project, "main.tex", "mine\n", hash_bytes(b"hello\n"))
    release()
    assert (project / "main.tex").read_bytes() == b"hello\n" and list_drafts(paths, "p1")
    assert conn.execute("select count(*) from history_entries").fetchone()[0] == 0


def test_directory_target(conn, paths, project):
    (project / "d.tex").mkdir()
    with pytest.raises(NotText):
        read_text(project, "d.tex")
    with pytest.raises(TargetExists):
        save(conn, paths, project, "d.tex", "x\n", None)
    assert (project / "d.tex").is_dir()


def test_prune_failure_after_replace_still_returns_result(conn, paths, project, monkeypatch, caplog):
    import sqlite3
    import studio.files.save as mod

    def boom(*a, **k):
        raise sqlite3.OperationalError("boom")

    monkeypatch.setattr(mod, "prune", boom)
    r = save(conn, paths, project, "main.tex", "new\n", hash_bytes(b"hello\n"))
    assert r.hash == hash_bytes(b"new\n") and (project / "main.tex").read_bytes() == b"new\n"
    assert "prune failed" in caplog.text


def test_clear_draft_failure_after_replace_still_returns_result(conn, paths, project, monkeypatch, caplog):
    import studio.files.save as mod

    def boom(*a, **k):
        raise PermissionError("boom")

    monkeypatch.setattr(mod, "clear_draft", boom)
    r = save(conn, paths, project, "main.tex", "new\n", hash_bytes(b"hello\n"))
    assert r.hash == hash_bytes(b"new\n") and "draft cleanup failed" in caplog.text


def test_oversized_save_is_refused_before_anything_is_written(conn, paths, project, monkeypatch):
    import studio.files.save as save_mod
    monkeypatch.setattr(save_mod, "MAX_TEXT_BYTES", 10)
    base = hash_bytes(b"hello\n")
    with pytest.raises(FileTooLarge):
        save(conn, paths, project, "main.tex", "x" * 11, base)
    assert (project / "main.tex").read_bytes() == b"hello\n"
    assert conn.execute("SELECT COUNT(*) FROM history_entries").fetchone()[0] == 0


def _item(path, content, base):
    return SaveItem(path, content, base, "utf-8", "lf")


def test_save_all_writes_nothing_on_precheck_conflict(conn, paths, project):
    (project / "b.tex").write_bytes(b"external\n")
    items = [_item("main.tex", "new\n", hash_bytes(b"hello\n")), _item("b.tex", "mine\n", hash_bytes(b"b0\n"))]
    r = save_all(conn, paths, "p1", project, items)
    assert r.saved == [] and r.conflict == ConflictInfo("b.tex", hash_bytes(b"external\n"))
    assert (project / "main.tex").read_bytes() == b"hello\n" and (project / "b.tex").read_bytes() == b"external\n"


def test_save_all_saves_in_order(conn, paths, project):
    (project / "b.tex").write_bytes(b"b0\n")
    items = [_item("main.tex", "new\n", hash_bytes(b"hello\n")), _item("b.tex", "b1\n", hash_bytes(b"b0\n")),
             _item("c.tex", "c\n", None)]
    r = save_all(conn, paths, "p1", project, items)
    assert r.conflict is None and [s.path for s in r.saved] == ["main.tex", "b.tex", "c.tex"]
    assert r.saved[0].hash == hash_bytes(b"new\n") and r.saved[0].history_id is not None
    assert (project / "b.tex").read_bytes() == b"b1\n" and (project / "c.tex").read_bytes() == b"c\n"


def test_save_all_conflict_midway_returns_what_was_saved(conn, paths, project, monkeypatch):
    (project / "b.tex").write_bytes(b"b0\n")
    items = [_item("main.tex", "new\n", hash_bytes(b"hello\n")), _item("b.tex", "b1\n", hash_bytes(b"b0\n"))]
    real = save_text

    def racing(conn, paths, pid, root, rel, *a):
        if rel == "b.tex":
            (project / "b.tex").write_bytes(b"raced\n")
        return real(conn, paths, pid, root, rel, *a)

    monkeypatch.setattr("studio.files.save.save_text", racing)
    r = save_all(conn, paths, "p1", project, items)
    assert [s.path for s in r.saved] == ["main.tex"] and r.conflict == ConflictInfo("b.tex", hash_bytes(b"raced\n"))


def test_cloud_read_failure_is_cloud_file_unavailable(project, monkeypatch):
    """[T] A cloud-only file read with the OneDrive app closed raises OSError 22 at once."""
    from pathlib import Path
    from studio.errors import CloudFileUnavailable
    from studio.files import save as save_mod

    def boom(self):
        raise OSError(22, "Invalid argument")

    (project / "sub").mkdir()
    (project / "sub" / "chap.tex").write_bytes(b"c")
    monkeypatch.setattr(Path, "read_bytes", boom)
    monkeypatch.setattr(save_mod, "is_cloud_only", lambda p: True)
    with pytest.raises(CloudFileUnavailable) as e:
        read_text(project, "sub/chap.tex")
    assert e.value.detail == {"path": "sub/chap.tex"}  # project-relative, not just the name
    assert str(e.value) == ("chap.tex is only in OneDrive and couldn't be downloaded. "
                            "Start OneDrive or check your connection, then try again.")


def test_save_over_cloud_only_file_reports_relative_path(conn, paths, project, monkeypatch):
    from pathlib import Path
    from studio.errors import CloudFileUnavailable
    from studio.files import save as save_mod

    (project / "sub").mkdir()
    (project / "sub" / "chap.tex").write_bytes(b"c")

    def boom(self):
        raise OSError(22, "Invalid argument")

    monkeypatch.setattr(Path, "read_bytes", boom)
    monkeypatch.setattr(save_mod, "is_cloud_only", lambda p: True)
    with pytest.raises(CloudFileUnavailable) as e:
        save(conn, paths, project, "sub/chap.tex", "new", hash_bytes(b"c"))
    assert e.value.detail == {"path": "sub/chap.tex"}
    monkeypatch.undo()
    assert (project / "sub" / "chap.tex").read_bytes() == b"c"


def test_other_os_errors_unchanged(project, monkeypatch):
    from pathlib import Path
    from studio.errors import CloudFileUnavailable
    from studio.files import save as save_mod

    def boom(self):
        raise OSError(22, "Invalid argument")

    monkeypatch.setattr(Path, "read_bytes", boom)
    monkeypatch.setattr(save_mod, "is_cloud_only", lambda p: False)
    with pytest.raises(OSError) as e:
        read_text(project, "main.tex")
    assert not isinstance(e.value, CloudFileUnavailable)
