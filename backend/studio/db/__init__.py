import re
import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_NAME = re.compile(r"^(\d{4})_.*\.sql$")


def connect(db_file: Path) -> sqlite3.Connection:
    # isolation_level=None: no implicit transactions, so migrate controls BEGIN/COMMIT.
    conn = sqlite3.connect(db_file, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _statements(script: str):
    buf = ""
    for line in script.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            yield buf
            buf = ""
    if buf.strip():
        yield buf


def migrate(conn: sqlite3.Connection, migrations_dir: Path = MIGRATIONS_DIR) -> int:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    scripts = sorted(
        (int(m.group(1)), p)
        for p in Path(migrations_dir).glob("*.sql")
        if (m := _NAME.match(p.name))
    )
    for number, path in scripts:
        if number <= version:
            continue
        conn.execute("BEGIN")
        try:
            for stmt in _statements(path.read_text(encoding="utf-8")):
                conn.execute(stmt)
            conn.execute(f"PRAGMA user_version = {number}")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        version = number
    return version
