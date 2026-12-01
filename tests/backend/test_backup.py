import sqlite3

import pytest

from studio.db import backup, connect, migrate
from studio.db.backup import backup_database, database_ok, recover_database


def _make_db(db, value=None):
    c = connect(db)
    migrate(c)
    if value is not None:
        c.execute("INSERT INTO settings VALUES ('global','k',?)", (value,))
    c.close()


def test_backup_keeps_newest_three(tmp_path):
    db = tmp_path / "app.db"
    _make_db(db)
    for _ in range(5):
        backup_database(db, tmp_path / "b")
    assert len(list((tmp_path / "b").glob("app-*.db"))) == 3


def test_missing_database_reports_missing_and_makes_no_backup(tmp_path):
    assert recover_database(tmp_path / "app.db", tmp_path / "b") == "missing"
    assert backup_database(tmp_path / "app.db", tmp_path / "b") is None


def test_healthy_database_reports_ok(tmp_path):
    db = tmp_path / "app.db"
    _make_db(db)
    assert recover_database(db, tmp_path / "b") == "ok"


def test_garbage_database_restored_from_backup(tmp_path):
    db = tmp_path / "app.db"
    _make_db(db, "1")
    backup_database(db, tmp_path / "b")
    db.write_bytes(b"not a database" * 100)
    assert recover_database(db, tmp_path / "b") == "restored"
    assert database_ok(db)
    assert list(tmp_path.glob("app.db.damaged-*"))
    c = connect(db)
    try:
        assert c.execute("SELECT value_json FROM settings").fetchone()[0] == "1"
    finally:
        c.close()


def test_garbage_database_without_backup_is_reset(tmp_path):
    db = tmp_path / "app.db"
    db.write_bytes(b"\x00" * 4096 + b"garbage" * 100)
    assert recover_database(db, tmp_path / "b") == "reset"
    assert not db.exists() and list(tmp_path.glob("app.db.damaged-*"))


def test_create_app_backs_up_and_reports_recovery(tmp_path):
    from studio.api.app import create_app
    from studio.config import default_paths

    paths = default_paths(tmp_path)
    app = create_app(paths, "t", 1)
    assert app.state.notices == []
    assert len(list(paths.backups.glob("app-*.db"))) == 1
    paths.db_file.write_bytes(b"not a database" * 100)
    app = create_app(paths, "t", 1)
    assert [n["code"] for n in app.state.notices] == ["database_restored"]


def test_damaged_backup_is_skipped(tmp_path):
    db = tmp_path / "app.db"
    _make_db(db, "old")
    backups = tmp_path / "b"
    backups.mkdir()
    # Explicit names so ordering never depends on clock resolution.
    backup_database(db, backups).rename(backups / "app-20000101T000000000000Z.db")
    (backups / "app-20990101T000000000000Z.db").write_bytes(b"garbage" * 100)
    db.write_bytes(b"not a database" * 100)
    assert recover_database(db, backups) == "restored"
    c = connect(db)
    try:
        assert c.execute("SELECT value_json FROM settings").fetchone()[0] == "old"
    finally:
        c.close()


def test_backup_failure_still_starts_the_app_with_a_notice(tmp_path, monkeypatch):
    from studio.api import app as app_module
    from studio.config import default_paths

    def broken(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(app_module, "backup_database", broken)
    app = app_module.create_app(default_paths(tmp_path), "t", 1)
    assert [n["code"] for n in app.state.notices] == ["backup_failed"]


def test_a_failing_backup_leaves_no_partial_file(tmp_path, monkeypatch):
    db = tmp_path / "app.db"
    _make_db(db)
    backups = tmp_path / "b"
    real_connect = sqlite3.connect

    class HalfBackup:
        """Source connection whose backup writes part of the copy and then fails."""
        def __init__(self, conn):
            self.conn = conn

        def backup(self, dst):
            dst.execute("CREATE TABLE partial (x)")
            dst.commit()
            raise sqlite3.OperationalError("disk I/O error")

        def close(self):
            self.conn.close()

    def fake_connect(path, *a, **k):
        conn = real_connect(path, *a, **k)
        return HalfBackup(conn) if str(path) == str(db) else conn
    monkeypatch.setattr(backup.sqlite3, "connect", fake_connect)
    with pytest.raises(sqlite3.OperationalError):
        backup_database(db, backups)
    assert list(backups.iterdir()) == []