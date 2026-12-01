from studio.files.atomic import hash_bytes
from studio.files.drafts import Draft, list_drafts, write_draft
from studio.files.restore import check_drafts

NOW = "2026-11-07T00:00:00+00:00"


def _draft(content, base, rel="main.tex"):
    return Draft(rel, content, base, "utf-8", "lf", NOW)


def test_check_restores_when_disk_unchanged(paths, project):
    write_draft(paths, "p1", _draft("edited\n", hash_bytes(b"hello\n")))
    [c] = check_drafts(paths, "p1", project)
    assert (c.action, c.content, c.disk_hash) == ("restore", "edited\n", hash_bytes(b"hello\n"))
    assert len(list_drafts(paths, "p1")) == 1


def test_check_drops_draft_equal_to_disk(paths, project):
    data = (project / "main.tex").read_bytes()
    write_draft(paths, "p1", Draft("main.tex", data.decode(), "stale", "utf-8", "lf", NOW))
    [c] = check_drafts(paths, "p1", project)
    assert c.action == "drop"
    assert list_drafts(paths, "p1") == []


def test_check_conflict_when_changed_elsewhere(paths, project):
    write_draft(paths, "p1", _draft("mine\n", hash_bytes(b"old\n")))
    [c] = check_drafts(paths, "p1", project)
    assert c.action == "conflict" and c.disk_hash == hash_bytes(b"hello\n")
    assert len(list_drafts(paths, "p1")) == 1


def test_check_file_deleted(paths, project):
    write_draft(paths, "p1", _draft("mine\n", hash_bytes(b"hello\n"), "gone.tex"))
    [c] = check_drafts(paths, "p1", project)
    assert c.action == "file_deleted" and c.disk_hash is None


def test_check_new_file_draft_restores(paths, project):
    write_draft(paths, "p1", _draft("new\n", None, "new.tex"))
    [c] = check_drafts(paths, "p1", project)
    assert c.action == "restore"


def test_check_unencodable_draft_is_conflict_not_drop(paths, project):
    write_draft(paths, "p1", Draft("main.tex", "\u4e2d", hash_bytes(b"other"), "cp1252", "lf", NOW))
    [c] = check_drafts(paths, "p1", project)
    assert c.action == "conflict"


def test_check_folder_missing_keeps_drafts(paths, tmp_path):
    write_draft(paths, "p1", _draft("mine\n", None))
    for root in (None, tmp_path / "nope"):
        [c] = check_drafts(paths, "p1", root)
        assert c.action == "folder_missing"
    assert len(list_drafts(paths, "p1")) == 1


def test_check_locked_file_is_conflict(paths, project, monkeypatch):
    from studio.errors import FileLocked
    from studio.files import restore
    write_draft(paths, "p1", _draft("mine\n", hash_bytes(b"hello\n")))
    def locked(_):
        raise FileLocked("locked", {"reason": "locked"})
    monkeypatch.setattr(restore, "_read_bytes_with_retry", locked)
    [c] = check_drafts(paths, "p1", project)
    assert c.action == "conflict" and len(list_drafts(paths, "p1")) == 1


def test_unencodable_draft_with_unchanged_disk_restores(paths, project):
    write_draft(paths, "p1", Draft("main.tex", "\u4e2d", hash_bytes(b"hello\n"), "cp1252", "lf", NOW))
    [c] = check_drafts(paths, "p1", project)
    assert c.action == "restore"
    assert len(list_drafts(paths, "p1")) == 1


def test_a_newer_draft_written_during_the_check_is_not_dropped(paths, project, monkeypatch):
    from studio.files import restore
    data = (project / "main.tex").read_bytes()
    write_draft(paths, "p1", Draft("main.tex", data.decode(), "stale", "utf-8", "lf", NOW))
    real_encode = restore.encode

    def encode_then_newer_draft(*args):
        out = real_encode(*args)
        write_draft(paths, "p1", Draft("main.tex", "newer\n", "stale", "utf-8", "lf", NOW))
        return out
    monkeypatch.setattr(restore, "encode", encode_then_newer_draft)
    [c] = check_drafts(paths, "p1", project)
    assert c.action == "conflict"
    assert [d.content for d in list_drafts(paths, "p1")] == ["newer\n"]