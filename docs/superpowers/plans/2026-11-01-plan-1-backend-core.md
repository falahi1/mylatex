# Plan 1: Backend Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A tested Python backend that registers LaTeX folders as projects and reads and writes their files safely over an authenticated localhost API, with no compiling yet.

**Architecture:** One FastAPI process bound to `127.0.0.1`. Pure service modules under `studio.files`, `studio.projects` and `studio.analysis` hold all logic; `studio.api` only routes, authenticates and validates. SQLite is an index only, and documents stay in ordinary folders.

**Tech Stack:** Python 3.14, FastAPI 0.162.0, Uvicorn 0.54.0, websockets 17.4, watchfiles 1.3.0, Send2Trash 2.1.0, built-in `sqlite3`, pytest 9.2.0, httpx 0.28.1.

**Spec:** `docs/superpowers/specs/2026-11-01-local-latex-studio-design.md`. Sections C.5, C.6, F.1, F.2 and F.4 bind this plan.

## Before execution: needs your approval

This folder isn't a git repository, and the worktree and review tooling require one. With your consent, run once before Task 1, from the project root:

```bash
git init -b main
```

```bash
git add docs
```

```bash
git commit -m "docs: add Local LaTeX Studio spec and Plan 1"
```

Remaining Phase 0 items (U2, U3, U5 to U8) concern compiling or later features, and don't block this plan.

## Global Constraints

- Run all commands from the project root, in PowerShell, using `.venv\Scripts\python`. Never run tests from Git Bash.
- Pin these exact versions: `fastapi==0.162.0`, `uvicorn==0.54.0`, `websockets==17.4`, `watchfiles==1.3.0`, `Send2Trash==2.1.0`, dev `pytest==9.2.0`, `httpx==0.28.1`.
- SQLAlchemy, Tailwind and any other unlisted dependency are out of scope.
- This plan must not invoke any TeX tool, including `kpsewhich` (it can open a blocking MiKTeX dialog).
- Tests touch only pytest's `tmp_path`. They never touch your LaTeX folders, or `Compiled PDFs\` and `data\` in the real app folder.
- A save never partly applies: the target is either fully replaced or unchanged.
- No code path permanently deletes a file in a project. Deletion is Recycle Bin or refusal. The one exception is outside the app's control: on a fixed drive with its Recycle Bin disabled, or for a file over the bin's size limit, Windows itself may delete permanently (spec C.6, Known limitations).
- The app never writes into a project folder except for a save or file action requested through the API.
- All API errors have the JSON body `{"code": str, "message": str, "detail": object | null}`.
- All timestamps are ISO 8601 UTC strings.
- Service functions that write to SQLite commit before returning, so a history row is durable before the file it protects is replaced.
- Hashes are lowercase hex SHA-256 of the file's raw bytes.
- Every commit message ends with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

Most likely first. Each has a pinned test in the task named.

1. A file deleted on disk while its tab is open: saving must return a conflict with `disk_hash: null`, not silently recreate the file (Task 5).
2. A read-only file: saving must report `file_locked` with reason `read_only`, leave the file unchanged and keep the draft (Task 5).
3. A file in Windows-1252, then the user types `Ω`: saving must return `unencodable` and leave the file untouched rather than convert it or write `?` (Task 5).
4. An HTML or SVG file inside a downloaded project, served to the preview: its scripts must not run on the app's origin, where they could use the session (Task 12).
5. Opening the app folder, a folder inside it, or a drive root as a project: must be refused, since builds would otherwise write output inside a source tree (Task 8).

---

## File structure

```
pyproject.toml                       Pinned dependencies, pytest configuration
.gitignore                           Compiled PDFs/, data/, .venv/, .superpowers/, __pycache__/
docs/LICENCES.md                     Dependency licence record
backend/studio/
  __main__.py                        Entry point: free port, token, uvicorn on 127.0.0.1
  config.py                          AppPaths
  errors.py                          StudioError hierarchy with stable codes
  db/__init__.py                     connect, migrate
  db/migrations/0001_initial.sql     projects, root_files, settings, history_entries
  files/pathguard.py                 Resolve and validate relative paths
  files/classify.py                  source, asset or generated
  files/textcodec.py                 Encoding and line-ending detection, round trip
  files/atomic.py                    Atomic byte writes with lock retries
  files/history.py                   Local history blobs, rows, pruning
  files/drafts.py                    Unsaved-text journal
  files/save.py                      Read text, and the save protocol
  files/ops.py                       Create, rename, trash, tree
  files/watcher.py                   External change detection
  analysis/roots.py                  Root-file detection and include scan
  projects/registry.py               Project records, slugs
  projects/settings.py               Layered settings with value sources
  api/app.py                         create_app, error handlers
  api/security.py                    Host, Origin and session checks, headers
  api/events.py                      EventHub and /ws
  api/routes_projects.py             Project, root and settings routes
  api/routes_files.py                File and draft routes
tests/backend/                       One test module per source module, plus conftest.py
```

Spec additions made while planning, already written into the spec: draft routes in F.2, and `unencodable` in F.4. Added after the final review: a Recycle Bin item in C.6 Known limitations, and "Notes for Plan 2 and Plan 3" after Phase 1 in Deliverable I.

Decisions this plan pins, which the spec left open [A]:

| Decision | Value |
|---|---|
| Lock retry | 3 attempts in total, waiting 0.1 s then 0.5 s |
| History limits | 90 days, 500 MiB per project; the newest entry per file is always kept |
| Text size limit | 50 MiB, then `file_too_large` |
| Root scan bounds | Depth 4, 2,000 `.tex` files, first 64 KiB of each |
| Tree limit | 20,000 entries, then `truncated: true` |
| Watched projects | The 5 most recently opened |
| `.bbl` | Always `source` in a project tree, since builds never write there |
| Unknown extensions | `asset` |

---

### Task 1: Project scaffold, errors, and database

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `backend/studio/__init__.py`, `backend/studio/config.py`, `backend/studio/errors.py`, `backend/studio/db/__init__.py`, `backend/studio/db/migrations/0001_initial.sql`
- Test: `tests/backend/conftest.py`, `tests/backend/test_db.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `AppPaths` frozen dataclass with `root, data, output_root, drafts, history, logs, db_file: Path`; `default_paths(root: Path) -> AppPaths` with `output_root = root / "Compiled PDFs"`, `data = root / "data"`, and `drafts`, `history`, `logs`, `db_file = data / "app.db"` beneath it. `ensure_dirs(paths: AppPaths) -> None`.
  - `StudioError(Exception)` with class attributes `code: str`, `status: int`, and init `(message: str, detail: dict | None = None)`.
  - Subclasses, as `name (status, code)`: `PathOutsideProject (400, path_outside_project)`, `NotFound (404, not_found)`, `Conflict (409, conflict)`, `TargetExists (409, target_exists)`, `HasDrafts (409, has_drafts)`, `FileTooLarge (413, file_too_large)`, `NotText (415, not_text)`, `Unencodable (422, unencodable)`, `FileLocked (423, file_locked)`, `TrashUnavailable (409, trash_unavailable)`, `TrashFailed (500, trash_failed)`, `DiskFull (507, disk_full)`, `ProjectPathNotAllowed (400, project_path_not_allowed)`, `InvalidSetting (400, invalid_setting)`, `InvalidRequest (400, invalid_request)`, `ProjectMissing (404, project_missing)`.
  - `connect(db_file: Path) -> sqlite3.Connection`: `row_factory = sqlite3.Row`, `PRAGMA foreign_keys = ON`, `check_same_thread=False`.
  - `migrate(conn, migrations_dir: Path = <package migrations>) -> int`: returns the resulting `PRAGMA user_version`.
- Fixtures in `conftest.py`, used by every later task: `paths(tmp_path) -> AppPaths` (root `tmp_path/"app"`, dirs ensured), `conn(paths)` (migrated), `project(tmp_path) -> Path` (`tmp_path/"proj"` containing `main.tex` with bytes `b"hello\n"`).

`pyproject.toml` sets `[tool.pytest.ini_options] pythonpath = ["backend"]`, `testpaths = ["tests/backend"]`, registers marker `recycle_bin`, and sets `addopts = "-m 'not recycle_bin'"`, so the one test touching the real Recycle Bin stays out of default runs. Schema for `0001_initial.sql` is `projects`, `root_files`, `settings` and `history_entries` exactly as in spec F.1, with `root_files.project_id` and `history_entries.project_id` `ON DELETE CASCADE`, `projects.default_root_id` `ON DELETE SET NULL`, `root_files.profile_id` as plain nullable TEXT, `projects.path` `COLLATE NOCASE`, and index `history_entries(project_id, rel_path, created_at)`. The `builds` tables arrive in Plan 2's migration `0002`.

- [ ] **Step 1: Create the environment and confirm the dry-run result on real code**

Run: `python -m venv .venv`, then `.venv\Scripts\python -m pip install fastapi==0.162.0 uvicorn==0.54.0 websockets==17.4 watchfiles==1.3.0 Send2Trash==2.1.0 pytest==9.2.0 httpx==0.28.1`, then `.venv\Scripts\python -c "import fastapi, uvicorn, watchfiles, send2trash, websockets, pydantic_core; print(pydantic_core.__version__)"`
Expected: prints `2.50.2`. If install or import fails on Python 3.14, stop and use Python 3.13, per spec U1.

- [ ] **Step 2: Write the failing tests**

```python
def test_migrate_fresh_creates_tables(conn):
    names = {r["name"] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert {"projects", "root_files", "settings", "history_entries"} <= names
    assert conn.execute("pragma user_version").fetchone()[0] == 1

def test_migrate_is_idempotent(conn):
    assert migrate(conn) == 1

def test_migrate_applies_only_newer_scripts(tmp_path):
    d = tmp_path / "m"; d.mkdir()
    (d / "0001_a.sql").write_text("create table a(x);")
    c = connect(tmp_path / "t.db"); assert migrate(c, d) == 1
    (d / "0002_b.sql").write_text("create table b(x);")
    assert migrate(c, d) == 2
    assert c.execute("select count(*) from sqlite_master where name in ('a','b')").fetchone()[0] == 2

def test_failed_migration_rolls_back(tmp_path):
    d = tmp_path / "m"; d.mkdir()
    (d / "0001_bad.sql").write_text("create table ok(x); not valid sql;")
    c = connect(tmp_path / "t.db")
    with pytest.raises(sqlite3.Error): migrate(c, d)
    assert c.execute("pragma user_version").fetchone()[0] == 0
    assert c.execute("select count(*) from sqlite_master where name='ok'").fetchone()[0] == 0

def test_foreign_keys_enabled(conn):
    assert conn.execute("pragma foreign_keys").fetchone()[0] == 1

def test_errors_carry_codes():
    e = Conflict("x", {"disk_hash": None})
    assert (e.code, e.status, e.detail) == ("conflict", 409, {"disk_hash": None})
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_db.py -v`
Expected: FAIL on import of `studio.db`.

- [ ] **Step 4: Implement `config.py`, `errors.py`, `db/__init__.py` and the SQL**

`migrate` runs each `NNNN_*.sql` above the current version inside one explicit transaction, parsed with `sqlite3.complete_statement`, because `executescript` commits first and would break the rollback test. Create `.gitignore` with the entries in File structure.

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_db.py -v`
Expected: all PASS.

- [ ] **Step 6: Commit** with message `feat: add project scaffold, errors and database migrations`.

---

### Task 2: Path guard

**Files:**
- Create: `backend/studio/files/__init__.py`, `backend/studio/files/pathguard.py`
- Test: `tests/backend/test_pathguard.py`

**Interfaces:**
- Consumes: `PathOutsideProject`, `NotFound`.
- Produces: `resolve_in_project(project_root: Path, rel_path: str, must_exist: bool = False) -> Path`, returning the absolute resolved path; `validate_name(name: str) -> None`, raising `PathOutsideProject` for a single unsafe path component.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("bad", [
    "", ".", "..", "../x", "a/../../x", "C:/x", "C:\\x", "C:x", "\\\\srv\\s\\x", "/x", "\\x",
    "a:b.tex", "main.tex:evil", "CON", "con.tex", "NUL", "aux.tex", "COM1", "LPT9.txt",
    "name.", "name ", "dir./x", "a\x00b", "a<b", "a>b", 'a"b', "a|b", "a?b", "a*b",
])
def test_rejects_unsafe(project, bad):
    with pytest.raises(PathOutsideProject): resolve_in_project(project, bad)

def test_accepts_nested_spaces_and_unicode(project):
    p = resolve_in_project(project, "My Chapters/Réport one.tex")
    assert p == project.resolve() / "My Chapters" / "Réport one.tex"

def test_backslash_and_slash_equivalent(project):
    assert resolve_in_project(project, "a\\b.tex") == resolve_in_project(project, "a/b.tex")

def test_inner_dotdot_inside_project_is_allowed(project):
    assert resolve_in_project(project, "a/../main.tex") == project.resolve() / "main.tex"

def test_must_exist(project):
    assert resolve_in_project(project, "main.tex", must_exist=True).exists()
    with pytest.raises(NotFound): resolve_in_project(project, "nope.tex", must_exist=True)

def test_junction_escape_rejected(project, tmp_path):
    outside = tmp_path / "outside"; outside.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(project / "link"), str(outside)], check=True, capture_output=True)
    with pytest.raises(PathOutsideProject): resolve_in_project(project, "link/secret.txt")

def test_project_path_comparison_ignores_case(project):
    assert resolve_in_project(Path(str(project).upper()), "main.tex").name.lower() == "main.tex"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_pathguard.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `resolve_in_project` and `validate_name`**

Normalise `\` to `/`, then reject absolute, drive and UNC forms before touching the filesystem. Validate every component, except `..`, by `validate_name`: reserved stems `CON PRN AUX NUL COM1-9 LPT1-9` regardless of extension and case, any of `<>:"|?*` or control characters, and trailing dot or space. Resolve with `Path.resolve(strict=False)`, and compare using `os.path.normcase` with `is_relative_to`, requiring the result differ from the root.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_pathguard.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit** with message `feat: add project path guard`.

---

### Task 3: File classification and text round trip

**Files:**
- Create: `backend/studio/files/classify.py`, `backend/studio/files/textcodec.py`
- Test: `tests/backend/test_classify.py`, `tests/backend/test_textcodec.py`

**Interfaces:**
- Consumes: `NotText`, `Unencodable`.
- Produces:
  - `classify(rel_path: str) -> Literal["source", "asset", "generated"]`.
  - `Encoding = Literal["utf-8", "utf-8-sig", "utf-16-le", "utf-16-be", "cp1252", "latin-1"]`, `Eol = Literal["lf", "crlf"]`.
  - `DecodedText` dataclass: `text: str` (always with `\n` line endings), `encoding: Encoding`, `eol: Eol`, `warnings: list[str]`.
  - `decode(data: bytes) -> DecodedText`, `encode(text: str, encoding: Encoding, eol: Eol) -> bytes`.

Source: `.tex .cls .sty .bib .bst .def .cfg .ltx .dtx .bbl`. Generated: `.aux .log .toc .lof .lot .out .fls .fdb_latexmk .synctex.gz .synctex .bcf .blg .run.xml .xdv .nav .snm .vrb .idx .ilg .ind`. Compare case-insensitively, and match the compound suffixes.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("name,cls", [
    ("main.tex", "source"), ("custom.CLS", "source"), ("x.sty", "source"), ("refs.bib", "source"),
    ("bibliography.bbl", "source"), ("main.aux", "generated"), ("main.synctex.gz", "generated"),
    ("main.run.xml", "generated"), ("fig.png", "asset"), ("fig.pdf", "asset"), ("notes.txt", "asset"),
])
def test_classify(name, cls): assert classify(name) == cls

ROUND_TRIPS = [
    b"a\nb\n", b"a\r\nb\r\n", b"\xef\xbb\xbfa\r\nb", "é\n".encode("utf-8"),
    "é\r\n".encode("cp1252"), b"\xff\xfea\x00\n\x00", b"\xfe\xff\x00a\x00\n",
    b"\x81\x8d\n", b"", b"no newline",
]
@pytest.mark.parametrize("data", ROUND_TRIPS)
def test_round_trip_is_byte_identical(data):
    d = decode(data)
    assert encode(d.text, d.encoding, d.eol) == data

def test_text_is_normalised_to_lf():
    assert decode(b"a\r\nb\r\n").text == "a\nb\n"

@pytest.mark.parametrize("data,enc", [
    (b"a", "utf-8"), (b"\xef\xbb\xbfa", "utf-8-sig"), (b"\xff\xfea\x00", "utf-16-le"),
    (b"\xfe\xff\x00a", "utf-16-be"), ("é".encode("cp1252"), "cp1252"), (b"\x81", "latin-1"),
])
def test_encoding_detection(data, enc): assert decode(data).encoding == enc

def test_non_utf8_warns():
    assert "non_utf8" in decode("é".encode("cp1252")).warnings
    assert decode("é".encode("utf-8")).warnings == []

def test_mixed_eol_warns_and_uses_dominant():
    d = decode(b"a\r\nb\r\nc\n")
    assert d.eol == "crlf" and "mixed_eol" in d.warnings

def test_binary_rejected():
    with pytest.raises(NotText): decode(b"%PDF-1.5\x00\x01")

def test_unencodable_reports_position():
    with pytest.raises(Unencodable) as e: encode("abΩ", "cp1252", "lf")
    assert e.value.detail == {"position": 2}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_classify.py tests\backend\test_textcodec.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement both modules**

Decode order: BOMs, then a NUL check (`NotText`), then strict UTF-8, strict cp1252, latin-1. For UTF-16, decode with the BOM removed, and raise `NotText` if the decoded text contains NUL. `encode` writes the BOM back for `utf-16-le` and `utf-16-be`. Lines without any newline default to `lf`. Only `\r\n` is treated as CRLF; a lone `\r` stays in the text.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_classify.py tests\backend\test_textcodec.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit** with message `feat: add file classification and byte-exact text round trip`.

---

### Task 4: Atomic write, local history and drafts

**Files:**
- Create: `backend/studio/files/atomic.py`, `backend/studio/files/history.py`, `backend/studio/files/drafts.py`
- Test: `tests/backend/test_atomic.py`, `tests/backend/test_history.py`, `tests/backend/test_drafts.py`

**Interfaces:**
- Consumes: `AppPaths`, `FileLocked`, `DiskFull`, `connect`, `migrate`.
- Produces:
  - `TMP_SUFFIX = ".studio-tmp"`, `hash_bytes(data: bytes) -> str`, `atomic_write_bytes(target: Path, data: bytes) -> None`, `RETRY_DELAYS_S = (0.1, 0.5)`.
  - `record(conn, paths: AppPaths, project_id: str, rel_path: str, data: bytes, reason: str) -> str` returning the history ID; `prune(conn, paths, project_id, max_age_days=90, max_bytes=500*1024*1024) -> int` returning rows removed.
  - `Draft` dataclass: `rel_path, content, base_hash: str | None, encoding, eol, saved_at`. `write_draft(paths, project_id, draft: Draft) -> None`, `clear_draft(paths, project_id, rel_path) -> None`, `list_drafts(paths, project_id) -> list[Draft]`, `clear_all_drafts(paths, project_id) -> None`.

Blobs live at `paths.history / project_id / <hash>`, deduplicated by content. Drafts live at `paths.drafts / project_id / <sha256 of rel_path>.json`, written with `atomic_write_bytes`.

- [ ] **Step 1: Write the failing tests**

```python
def test_atomic_replaces_and_leaves_no_temp(tmp_path):
    t = tmp_path / "f.tex"; t.write_bytes(b"old")
    atomic_write_bytes(t, b"new")
    assert t.read_bytes() == b"new" and [p.name for p in tmp_path.iterdir()] == ["f.tex"]

def test_crash_before_replace_keeps_original(tmp_path, monkeypatch):
    t = tmp_path / "f.tex"; t.write_bytes(b"old")
    monkeypatch.setattr("studio.files.atomic.os.fsync", raise_(OSError("boom")))
    with pytest.raises(OSError): atomic_write_bytes(t, b"new")
    assert t.read_bytes() == b"old" and [p.name for p in tmp_path.iterdir()] == ["f.tex"]

def test_lock_then_success_retries(tmp_path, monkeypatch):
    t = tmp_path / "f.tex"; t.write_bytes(b"old")
    real, calls = os.replace, []
    def flaky(a, b):
        calls.append(1)
        if len(calls) == 1: raise PermissionError(13, "locked")
        real(a, b)
    monkeypatch.setattr("studio.files.atomic.os.replace", flaky)
    atomic_write_bytes(t, b"new")
    assert t.read_bytes() == b"new" and len(calls) == 2

def test_persistent_lock_raises_file_locked_and_keeps_original(tmp_path, monkeypatch):
    t = tmp_path / "f.tex"; t.write_bytes(b"old")
    monkeypatch.setattr("studio.files.atomic.os.replace", raise_(PermissionError(13, "locked")))
    with pytest.raises(FileLocked): atomic_write_bytes(t, b"new")
    assert t.read_bytes() == b"old" and [p.name for p in tmp_path.iterdir()] == ["f.tex"]

def test_disk_full_maps_to_disk_full(tmp_path, monkeypatch):
    monkeypatch.setattr("studio.files.atomic.os.fsync", raise_(OSError(errno.ENOSPC, "full")))
    with pytest.raises(DiskFull): atomic_write_bytes(tmp_path / "f.tex", b"x")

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

def test_draft_round_trip_and_clear(paths):
    d = Draft("ch/é.tex", "text", "abc", "utf-8", "lf", "2026-11-01T00:00:00+00:00")
    write_draft(paths, "p1", d)
    assert list_drafts(paths, "p1") == [d]
    clear_draft(paths, "p1", "ch/é.tex")
    assert list_drafts(paths, "p1") == []

def test_corrupt_draft_is_skipped_not_fatal(paths):
    write_draft(paths, "p1", Draft("a.tex", "t", None, "utf-8", "lf", "2026-11-01T00:00:00+00:00"))
    next((paths.drafts / "p1").iterdir()).write_text("{not json")
    assert list_drafts(paths, "p1") == []
```

`raise_(exc)` and `insert_project(conn, id)` are helpers added to `conftest.py`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_atomic.py tests\backend\test_history.py tests\backend\test_drafts.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement the three modules**

`atomic_write_bytes`: temp named `.<name>.<uuid4hex>.studio-tmp` in the target's folder; write, flush, `os.fsync`, then `os.replace`, retrying `PermissionError` per `RETRY_DELAYS_S`; delete the temp in `finally`. Map `errno.ENOSPC` and `winerror` 39 or 112 to `DiskFull`. `prune` keeps the newest row per `rel_path`, removes rows past the age limit, then oldest rows until total size fits, and deletes blobs no row references.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_atomic.py tests\backend\test_history.py tests\backend\test_drafts.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit** with message `feat: add atomic writes, local history and draft journal`.

---

### Task 5: Read and save protocol

**Files:**
- Create: `backend/studio/files/save.py`
- Test: `tests/backend/test_save.py`

**Interfaces:**
- Consumes: `resolve_in_project`, `decode`, `encode`, `atomic_write_bytes`, `hash_bytes`, `record`, `prune`, `clear_draft`.
- Produces:
  - `MAX_TEXT_BYTES = 50 * 1024 * 1024`.
  - `TextFile` dataclass: `rel_path, content, hash, encoding, eol, warnings`. `read_text(project_root: Path, rel_path: str) -> TextFile`.
  - `SaveResult` dataclass: `hash: str`, `history_id: str | None`.
  - `save_text(conn, paths, project_id, project_root, rel_path, content, base_hash: str | None, encoding, eol) -> SaveResult`.
  - `recent_writes`, a module-level `RecentWrites`: `note(path: Path, hash: str)`, `was_own(path: Path, hash: str) -> bool` (entries expire after 10 s). Task 11 uses it.

The order in `save_text` is the spec's C.5 protocol: guard path; encode (so `unencodable` writes nothing); then under one module-level `threading.Lock`: read current bytes, compare, read-only check, record history, `recent_writes.note`, atomic write. After the lock: `clear_draft`, `prune`.

- [ ] **Step 1: Write the failing tests**

```python
def save(conn, paths, project, rel, text, base, enc="utf-8", eol="lf"):
    return save_text(conn, paths, "p1", project, rel, text, base, enc, eol)

def test_read_returns_raw_byte_hash(project):
    f = read_text(project, "main.tex")
    assert f.content == "hello\n" and f.hash == hash_bytes(b"hello\n")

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
    with pytest.raises(Conflict) as e: save(conn, paths, project, "main.tex", "mine\n", hash_bytes(b"hello\n"))
    assert e.value.detail == {"disk_hash": hash_bytes(b"external\n")}
    assert (project / "main.tex").read_bytes() == b"external\n"

def test_file_deleted_on_disk_conflicts_and_is_not_recreated(conn, paths, project):
    h = hash_bytes(b"hello\n"); (project / "main.tex").unlink()
    with pytest.raises(Conflict) as e: save(conn, paths, project, "main.tex", "mine\n", h)
    assert e.value.detail == {"disk_hash": None} and not (project / "main.tex").exists()

def test_null_base_hash_creates_new_file_without_history(conn, paths, project):
    r = save(conn, paths, project, "new.tex", "x\n", None)
    assert (project / "new.tex").read_bytes() == b"x\n" and r.history_id is None

def test_null_base_hash_refuses_existing_file(conn, paths, project):
    with pytest.raises(Conflict): save(conn, paths, project, "main.tex", "x\n", None)

def test_read_only_file_reports_and_keeps_content_and_draft(conn, paths, project):
    write_draft(paths, "p1", Draft("main.tex", "mine\n", hash_bytes(b"hello\n"), "utf-8", "lf", "2026-11-01T00:00:00+00:00"))
    os.chmod(project / "main.tex", stat.S_IREAD)
    try:
        with pytest.raises(FileLocked) as e: save(conn, paths, project, "main.tex", "mine\n", hash_bytes(b"hello\n"))
        assert e.value.detail == {"reason": "read_only"}
        assert (project / "main.tex").read_bytes() == b"hello\n" and list_drafts(paths, "p1")
    finally:
        os.chmod(project / "main.tex", stat.S_IWRITE)

def test_unencodable_writes_nothing(conn, paths, project):
    raw = "é\n".encode("cp1252"); (project / "w.tex").write_bytes(raw)
    with pytest.raises(Unencodable): save(conn, paths, project, "w.tex", "Ω\n", hash_bytes(raw), "cp1252", "lf")
    assert (project / "w.tex").read_bytes() == raw
    assert conn.execute("select count(*) from history_entries").fetchone()[0] == 0

def test_save_without_changes_is_byte_identical_for_crlf_bom(conn, paths, project):
    raw = b"\xef\xbb\xbfa\r\nb\r\n"; (project / "c.tex").write_bytes(raw)
    f = read_text(project, "c.tex")
    save(conn, paths, project, "c.tex", f.content, f.hash, f.encoding, f.eol)
    assert (project / "c.tex").read_bytes() == raw

def test_save_clears_draft(conn, paths, project):
    write_draft(paths, "p1", Draft("main.tex", "x", None, "utf-8", "lf", "2026-11-01T00:00:00+00:00"))
    save(conn, paths, project, "main.tex", "x\n", hash_bytes(b"hello\n"))
    assert list_drafts(paths, "p1") == []

def test_concurrent_saves_one_wins(conn, paths, project):
    h = hash_bytes(b"hello\n"); results = []
    def run(text):
        try: results.append(("ok", save(connect(paths.db_file), paths, project, "main.tex", text, h)))
        except Conflict: results.append(("conflict", None))
    ts = [threading.Thread(target=run, args=(t,)) for t in ("a\n", "b\n")]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sorted(r[0] for r in results) == ["conflict", "ok"]

def test_read_too_large_and_binary(project):
    (project / "big.tex").write_bytes(b"x" * (MAX_TEXT_BYTES + 1))
    with pytest.raises(FileTooLarge): read_text(project, "big.tex")
    (project / "b.pdf").write_bytes(b"%PDF\x00")
    with pytest.raises(NotText): read_text(project, "b.pdf")

def test_save_outside_project_rejected(conn, paths, project):
    with pytest.raises(PathOutsideProject): save(conn, paths, project, "../x.tex", "x", None)
```

`test_save.py` has an autouse fixture calling `insert_project(conn, "p1")`, so foreign keys hold. `insert_project` commits, so the threads in the concurrency test can see the row.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_save.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `read_text`, `save_text` and `RecentWrites` in `backend/studio/files/save.py`**

Read-only detection: `not os.access(target, os.W_OK)`, raising `FileLocked("...", {"reason": "read_only"})` before history is recorded. Save never creates missing parent folders. A missing parent gives `NotFound`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_save.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit** with message `feat: add read and save protocol with conflict detection`.

---

### Task 6: File operations and tree

**Files:**
- Create: `backend/studio/files/ops.py`
- Test: `tests/backend/test_ops.py`

**Interfaces:**
- Consumes: `resolve_in_project`, `classify`, `TMP_SUFFIX`, `TargetExists`, `NotFound`, `TrashFailed`, `TrashUnavailable`.
- Produces:
  - `create_entry(project_root, rel_path, kind: Literal["file", "folder"]) -> None`.
  - `rename_entry(project_root, src: str, dst: str) -> None`.
  - `trash_entries(project_root, rel_paths: list[str]) -> None`.
  - `TreeNode` dataclass: `name, path, kind: Literal["file", "dir", "link"], file_class: str | None, size: int | None, children: list[TreeNode] | None`. `build_tree(project_root, limit=20000) -> tuple[TreeNode, bool]`, where the bool is `truncated`.

- [ ] **Step 1: Write the failing tests**

```python
def test_create_file_and_folder(project):
    create_entry(project, "ch", "folder"); create_entry(project, "ch/one.tex", "file")
    assert (project / "ch").is_dir() and (project / "ch/one.tex").read_bytes() == b""

def test_create_refuses_existing(project):
    with pytest.raises(TargetExists): create_entry(project, "main.tex", "file")
    assert (project / "main.tex").read_bytes() == b"hello\n"

def test_rename_refuses_existing_target(project):
    (project / "b.tex").write_bytes(b"b")
    with pytest.raises(TargetExists): rename_entry(project, "main.tex", "b.tex")
    assert (project / "b.tex").read_bytes() == b"b" and (project / "main.tex").exists()

def test_case_only_rename_changes_case(project):
    rename_entry(project, "main.tex", "Main.tex")
    assert "Main.tex" in os.listdir(project)
    assert (project / "Main.tex").read_bytes() == b"hello\n"

def test_rename_missing_source(project):
    with pytest.raises(NotFound): rename_entry(project, "no.tex", "x.tex")

def test_trash_failure_keeps_file(project, monkeypatch):
    monkeypatch.setattr("studio.files.ops.send2trash", raise_(OSError("no bin")))
    with pytest.raises(TrashFailed): trash_entries(project, ["main.tex"])
    assert (project / "main.tex").exists()

def test_trash_refused_on_non_fixed_drive_without_calling_send2trash(project, monkeypatch):
    monkeypatch.setattr("studio.files.ops._drive_type", lambda p: 4)
    monkeypatch.setattr("studio.files.ops.send2trash", raise_(AssertionError("must not be called")))
    with pytest.raises(TrashUnavailable): trash_entries(project, ["main.tex"])
    assert (project / "main.tex").exists()

def test_trash_validates_all_paths_before_any_deletion(project, monkeypatch):
    called = []; monkeypatch.setattr("studio.files.ops.send2trash", lambda p: called.append(p))
    with pytest.raises(PathOutsideProject): trash_entries(project, ["main.tex", "../x"])
    assert called == []

@pytest.mark.recycle_bin
def test_real_recycle_bin(project):
    trash_entries(project, ["main.tex"])
    assert not (project / "main.tex").exists()

def test_tree_shape_and_order(project):
    (project / "z").mkdir(); (project / "a.pdf").write_bytes(b"x"); (project / "main.aux").write_bytes(b"x")
    root, truncated = build_tree(project)
    assert [c.name for c in root.children] == ["z", "a.pdf", "main.aux", "main.tex"] and not truncated
    assert {c.name: c.file_class for c in root.children}["main.aux"] == "generated"

def test_tree_hides_temp_files(project):
    (project / ".main.tex.abc.studio-tmp").write_bytes(b"x")
    assert ".main.tex.abc.studio-tmp" not in [c.name for c in build_tree(project)[0].children]

def test_tree_does_not_follow_junctions(project, tmp_path):
    (project / "d").mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(project / "d" / "loop"), str(project)], check=True, capture_output=True)
    root, _ = build_tree(project)
    d = next(c for c in root.children if c.name == "d")
    assert d.children[0].kind == "link" and d.children[0].children is None

def test_tree_truncates_at_limit(project):
    for i in range(5): (project / f"{i}.tex").write_bytes(b"")
    assert build_tree(project, limit=3)[1] is True
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_ops.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `ops.py`**

`create_entry` uses exclusive open (`"xb"`) and `mkdir(exist_ok=False)`. `rename_entry` allows an existing target only when `os.path.samefile` says it's the same file (case change). `trash_entries` guards every path first, then checks `_drive_type(path)`, a thin wrapper on `ctypes.windll.kernel32.GetDriveTypeW`, where anything other than `3` (fixed disk) raises `TrashUnavailable`, because Windows can permanently delete on volumes with no Recycle Bin. Junctions are detected with `Path.is_junction()` or `is_symlink()`, and aren't followed. Sort directories first, then case-insensitively by name.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_ops.py -v`
Expected: all PASS.

- [ ] **Step 5: Run the real Recycle Bin test once**

Run: `.venv\Scripts\python -m pytest tests\backend\test_ops.py -v -m recycle_bin`
Expected: PASS. It leaves one small `main.tex` in your Recycle Bin. This is the only test that does.

- [ ] **Step 6: Commit** with message `feat: add file operations and project tree`.

---

### Task 7: Root detection

**Files:**
- Create: `backend/studio/analysis/__init__.py`, `backend/studio/analysis/roots.py`
- Test: `tests/backend/test_roots.py`

**Interfaces:**
- Consumes: `decode`, `NotText`.
- Produces:
  - `scan_inputs(text: str) -> list[str]`: arguments of uncommented `\input`, `\include`, `\subfile`.
  - `RootCandidate` dataclass: `rel_path: str`, `score: int`, `reasons: list[str]`.
  - `detect_roots(project_root: Path) -> list[RootCandidate]`, highest score first, ties by path.
  - `choose_root(candidates: list[RootCandidate]) -> str | None`: the path if there's exactly one; otherwise `None`.

Scoring: `main.tex` at the top +100 (reason `named_main`); stem equals folder name +50 (`named_after_folder`); not included by another scanned file +20 (`not_included`); top-level +5 (`top_level`). Bounds: depth 4, 2,000 `.tex` files, first 64 KiB of each. Skip hidden folders and junctions.

- [ ] **Step 1: Write the failing tests**

```python
def test_scan_inputs_ignores_comments_and_escapes():
    t = "\\input{a}\n% \\input{b}\n100\\% \\include{c}\n\\input {d.tex}\n\\subfile{e}\n"
    assert scan_inputs(t) == ["a", "c", "d.tex", "e"]

def write(root, name, text): (root / name).parent.mkdir(parents=True, exist_ok=True); (root / name).write_text(text, encoding="utf-8")

def test_single_root_is_chosen(tmp_path):
    write(tmp_path, "report.tex", "\\documentclass{article}")
    write(tmp_path, "ch/one.tex", "text")
    assert choose_root(detect_roots(tmp_path)) == "report.tex"

def test_multiple_roots_need_a_choice_with_main_first(tmp_path):
    write(tmp_path, "main.tex", "\\documentclass{article}")
    write(tmp_path, "supplementary.tex", "\\documentclass{article}")
    c = detect_roots(tmp_path)
    assert c[0].rel_path == "main.tex" and "named_main" in c[0].reasons
    assert choose_root(c) is None

def test_no_root(tmp_path):
    write(tmp_path, "notes.tex", "just text")
    assert detect_roots(tmp_path) == [] and choose_root([]) is None

def test_commented_documentclass_is_not_a_root(tmp_path):
    write(tmp_path, "x.tex", "% \\documentclass{article}\n")
    assert detect_roots(tmp_path) == []

def test_included_file_scores_lower(tmp_path):
    write(tmp_path, "a.tex", "\\documentclass{article}\n\\input{b}")
    write(tmp_path, "b.tex", "\\documentclass{article}")
    c = {x.rel_path: x for x in detect_roots(tmp_path)}
    assert "not_included" in c["a.tex"].reasons and "not_included" not in c["b.tex"].reasons

def test_non_utf8_and_deep_files(tmp_path):
    (tmp_path / "w.tex").write_bytes("\\documentclass{article} é".encode("cp1252"))
    write(tmp_path, "a/b/c/d/e/deep.tex", "\\documentclass{article}")
    assert [c.rel_path for c in detect_roots(tmp_path)] == ["w.tex"]

def test_binary_tex_file_is_skipped(tmp_path):
    (tmp_path / "bad.tex").write_bytes(b"\\documentclass\x00")
    assert detect_roots(tmp_path) == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_roots.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `roots.py`**

Strip comments per line first, treating `%` as a comment unless preceded by a single backslash. Use regexes over the stripped text. Paths are returned with `/`. A scanned `\input{b}` counts as including `b.tex` or `b`, resolved against both the including file's folder and the project root.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_roots.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit** with message `feat: add root file detection`.

---

### Task 8: Project registry

**Files:**
- Create: `backend/studio/projects/__init__.py`, `backend/studio/projects/registry.py`
- Test: `tests/backend/test_registry.py`

**Interfaces:**
- Consumes: `AppPaths`, `validate_name`, `detect_roots`, `choose_root`, `clear_all_drafts`, `list_drafts`, `resolve_in_project`, `ProjectPathNotAllowed`, `PathOutsideProject`, `NotFound`, `TargetExists`, `HasDrafts`.
- Produces:
  - `Project` dataclass: `id, path, name, output_slug, trust, default_root: str | None, pinned: bool, created_at, last_opened_at, missing: bool`.
  - `make_slug(name: str, taken: set[str]) -> str`.
  - `open_project(conn, paths, folder: Path) -> Project`.
  - `create_project(conn, paths, parent: Path, name: str, skeleton: Literal["blank", "default"]) -> Project`.
  - `get_project(conn, project_id) -> Project`, `list_projects(conn, query: str | None = None, pinned: bool | None = None) -> list[Project]`.
  - `update_project(conn, project_id, *, name=None, pinned=None, trust=None, default_root=None) -> Project`.
  - `relink_project(conn, paths, project_id, new_path: Path) -> Project`.
  - `forget_project(conn, paths, project_id, discard_drafts: bool = False) -> None`.

Rules:

- `open_project` is read-only towards the folder. New projects are `restricted`; an existing registration returns the same ID and updates `last_opened_at`. Roots are stored via `detect_roots`, `detected = 'auto'`, and `default_root` is `choose_root`.
- `create_project` makes `parent/name` with `mkdir(exist_ok=False)`, `trust = "trusted"`. The `default` skeleton writes `main.tex` as these bytes, with `\n` endings: `\documentclass{article}`, `\begin{document}`, `Hello.`, `\end{document}`, each on its own line.
- `update_project` with `default_root` not yet in `root_files` inserts it with `detected = 'manual'`, after `resolve_in_project(..., must_exist=True)`. Renaming changes only the display name; the folder and `output_slug` stay.
- `make_slug`: NFKD, drop non-ASCII, map characters outside `A-Za-z0-9 _-` to `_`, collapse runs, strip spaces and dots at the ends, use `project` if empty, append `_` to a reserved Windows name, and resolve case-insensitive clashes as `-2`, `-3`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("name,expected", [
    ("Engineering_Report", "Engineering_Report"), ("Rapport Été", "Rapport Ete"), ("日本語", "project"),
    ("a/b:c", "a_b_c"), ("CON", "CON_"), ("name. ", "name"),
])
def test_make_slug(name, expected): assert make_slug(name, set()) == expected

def test_make_slug_collision_ignores_case():
    assert make_slug("CV", {"cv"}) == "CV-2"
    assert make_slug("CV", {"cv", "CV-2"}) == "CV-3"

def snapshot(folder): return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}

def test_open_does_not_modify_folder_and_starts_restricted(conn, paths, project):
    (project / "main.tex").write_text("\\documentclass{article}")
    before = snapshot(project)
    p = open_project(conn, paths, project)
    assert snapshot(project) == before and p.trust == "restricted" and p.default_root == "main.tex"

def test_open_twice_same_record_even_with_different_case(conn, paths, project):
    a = open_project(conn, paths, project)
    b = open_project(conn, paths, Path(str(project).upper()))
    assert a.id == b.id and len(list_projects(conn)) == 1

def test_open_missing_folder(conn, paths, tmp_path):
    with pytest.raises(NotFound): open_project(conn, paths, tmp_path / "nope")

@pytest.mark.parametrize("pick", ["app", "output", "inside_data", "parent_of_app", "drive"])
def test_refuses_folders_that_overlap_the_app(conn, paths, pick):
    paths.output_root.mkdir(parents=True, exist_ok=True)
    folder = {"app": paths.root, "output": paths.output_root, "inside_data": paths.history,
              "parent_of_app": paths.root.parent, "drive": Path(paths.root.anchor)}[pick]
    with pytest.raises(ProjectPathNotAllowed): open_project(conn, paths, folder)

def test_two_folders_same_name_get_distinct_slugs(conn, paths, tmp_path):
    a = tmp_path / "x" / "CV"; b = tmp_path / "y" / "CV"; a.mkdir(parents=True); b.mkdir(parents=True)
    assert open_project(conn, paths, a).output_slug == "CV"
    assert open_project(conn, paths, b).output_slug == "CV-2"

def test_create_default_skeleton_is_trusted(conn, paths, tmp_path):
    p = create_project(conn, paths, tmp_path, "Report", "default")
    assert p.trust == "trusted" and p.default_root == "main.tex"
    assert (tmp_path / "Report" / "main.tex").read_bytes() == b"\\documentclass{article}\n\\begin{document}\nHello.\n\\end{document}\n"

def test_create_refuses_existing_folder_and_bad_names(conn, paths, tmp_path):
    (tmp_path / "Report").mkdir()
    with pytest.raises(TargetExists): create_project(conn, paths, tmp_path, "Report", "blank")
    with pytest.raises(PathOutsideProject): create_project(conn, paths, tmp_path, "CON", "blank")

def test_rename_keeps_folder_and_slug(conn, paths, project):
    p = open_project(conn, paths, project)
    q = update_project(conn, p.id, name="New Name")
    assert q.name == "New Name" and q.output_slug == p.output_slug and q.path == p.path

def test_pin_and_search(conn, paths, project):
    p = open_project(conn, paths, project); update_project(conn, p.id, pinned=True)
    assert [x.id for x in list_projects(conn, pinned=True)] == [p.id]
    assert list_projects(conn, query="zzz") == [] and list_projects(conn, query=p.name[:2].upper())

def test_manual_root_without_documentclass(conn, paths, project):
    (project / "supplementary.tex").write_text("text")
    p = open_project(conn, paths, project)
    assert update_project(conn, p.id, default_root="supplementary.tex").default_root == "supplementary.tex"
    with pytest.raises(NotFound): update_project(conn, p.id, default_root="nope.tex")

def test_missing_folder_is_flagged_then_relinked(conn, paths, project, tmp_path):
    p = open_project(conn, paths, project)
    moved = tmp_path / "moved"; project.rename(moved)
    assert get_project(conn, p.id).missing is True
    q = relink_project(conn, paths, p.id, moved)
    assert q.id == p.id and q.missing is False and q.output_slug == p.output_slug

def test_relink_refuses_folder_already_registered(conn, paths, project, tmp_path):
    other = tmp_path / "other"; other.mkdir()
    p = open_project(conn, paths, project); open_project(conn, paths, other)
    with pytest.raises(TargetExists): relink_project(conn, paths, p.id, other)

def test_forget_leaves_files_and_guards_drafts(conn, paths, project):
    p = open_project(conn, paths, project)
    write_draft(paths, p.id, Draft("main.tex", "x", None, "utf-8", "lf", "2026-11-01T00:00:00+00:00"))
    with pytest.raises(HasDrafts): forget_project(conn, paths, p.id)
    forget_project(conn, paths, p.id, discard_drafts=True)
    assert (project / "main.tex").exists() and list_projects(conn) == []
    assert not (paths.history / p.id).exists()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_registry.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `registry.py`**

Overlap check: compare resolved, `normcase` paths and refuse a folder that equals, contains, or sits inside `paths.root`, plus any drive root. `missing` is computed on each read with `Path.is_dir()`. `list_projects` orders pinned first, then `last_opened_at` descending; `query` is a case-insensitive substring of name or path.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_registry.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit** with message `feat: add project registry and ASCII output slugs`.

---

### Task 9: Settings

**Files:**
- Create: `backend/studio/projects/settings.py`
- Test: `tests/backend/test_settings.py`

**Interfaces:**
- Consumes: `AppPaths`, `InvalidSetting`.
- Produces:
  - `SettingValue` dataclass: `value`, `source: Literal["default", "global", "project"]`, `warning: str | None`.
  - `resolve_settings(conn, paths, project_id: str | None = None) -> dict[str, SettingValue]`.
  - `update_settings(conn, paths, changes: dict, project_id: str | None = None) -> None`. A `None` value clears the override.

| Key | Default | Type | Project override |
|---|---|---|---|
| `general.default_project_dir` | `~\Documents\LaTeX` | absolute path | No |
| `general.output_root` | `paths.output_root` | absolute ASCII path | No |
| `editor.font` | `Cascadia Code` | string | No |
| `editor.font_size` | 13 | int, 8 to 40 | Yes |
| `editor.theme` | `system` | `system`, `light`, `dark` | No |
| `editor.tab_width` | 2 | int, 1 to 8 | Yes |
| `editor.wrap` | true | bool | Yes |
| `editor.autosave` | false | bool | Yes |
| `compile.default_engine` | `pdflatex` | `pdflatex`, `xelatex`, `lualatex` | Yes |
| `compile.timeout_s` | 120 | int, 10 to 3600 | Yes |
| `compile.memory_mb` | 4096 | int, 256 to 65536 | Yes |
| `compile.auto_compile` | false | bool | Yes |
| `preview.default_zoom` | `fit-width` | `fit-width`, `fit-page`, or int 25 to 400 | Yes |
| `tex.bin_dir` | null | absolute path or null | No |

- [ ] **Step 1: Write the failing tests**

```python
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
    with pytest.raises(InvalidSetting): update_settings(conn, paths, {key: value})

def test_invalid_batch_applies_nothing(conn, paths):
    with pytest.raises(InvalidSetting): update_settings(conn, paths, {"editor.font_size": 20, "nope": 1})
    assert resolve_settings(conn, paths)["editor.font_size"].value == 13

def test_global_only_key_refused_for_project(conn, paths):
    with pytest.raises(InvalidSetting): update_settings(conn, paths, {"general.output_root": "C:\\x"}, "p1")

def test_output_root_with_space_allowed(conn, paths):
    v = "C:\\Users\\someone\\Desktop\\mylatex_studio\\Compiled PDFs"
    update_settings(conn, paths, {"general.output_root": v})
    assert resolve_settings(conn, paths)["general.output_root"].value == v

def test_corrupt_stored_value_falls_back_with_warning(conn, paths):
    conn.execute("insert into settings(scope,key,value_json) values('global','editor.font_size','\"huge\"')")
    s = resolve_settings(conn, paths)["editor.font_size"]
    assert (s.value, s.source, s.warning) == (13, "default", "stored_value_invalid")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_settings.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `settings.py`**

Validate with one `pydantic.TypeAdapter` per key built from the table. The non-ASCII rule on `general.output_root` exists because Biber fails on a non-ASCII output path (spec Appendix).

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_settings.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit** with message `feat: add layered settings with value sources`.

---

### Task 10: App shell, security and events

**Files:**
- Create: `backend/studio/api/__init__.py`, `backend/studio/api/app.py`, `backend/studio/api/security.py`, `backend/studio/api/events.py`
- Test: `tests/backend/test_security.py`, `tests/backend/test_events.py`

**Interfaces:**
- Consumes: `AppPaths`, `ensure_dirs`, `connect`, `migrate`, `StudioError`.
- Produces:
  - `create_app(paths: AppPaths, token: str, port: int) -> FastAPI`. Sets `app.state.paths`, `.hub`, `.port`, and `docs_url=None, redoc_url=None, openapi_url=None`.
  - `get_conn(request) -> Iterator[sqlite3.Connection]`, a dependency yielding one connection per request and closing it afterwards.
  - `require_session`, the FastAPI dependency for every `/api/v1` router. `api_router(prefix: str) -> APIRouter` applies it.
  - `check_host(host: str | None, port: int) -> bool`, `check_origin(origin: str | None, port: int) -> bool`.
  - `SESSION_COOKIE = "studio_session"`.
  - `EventHub`: `publish(type: str, payload: dict) -> None` (thread-safe), `subscribe() -> Subscription`. Event JSON is `{"type", "ts", "seq", **payload}`.

Pinned response headers on every HTTP response:

```
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; worker-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'
X-Content-Type-Options: nosniff
Referrer-Policy: no-referrer
```

- [ ] **Step 1: Write the failing tests**

Add to `conftest.py`: `app(paths)` = `create_app(paths, "T0KEN", 8765)`; `client(app)` = a `TestClient(app, base_url="http://127.0.0.1:8765")` already exchanged via `GET /?token=T0KEN`; `anon(app)` = the same with no cookie. Test routes come from a small `/api/v1/ping` route, declared only in tests via `api_router`.

```python
def test_token_exchange_sets_strict_httponly_cookie_and_cleans_url(anon):
    r = anon.get("/?token=T0KEN", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    c = r.headers["set-cookie"]
    assert "studio_session=" in c and "httponly" in c.lower() and "samesite=strict" in c.lower()
    assert "T0KEN" not in c

def test_wrong_token_refused(anon):
    assert anon.get("/?token=WRONG", follow_redirects=False).status_code == 403

def test_api_requires_session(anon, client):
    r = anon.get("/api/v1/ping")
    assert r.status_code == 401 and r.json()["code"] == "unauthorized"
    assert client.get("/api/v1/ping").status_code == 200

@pytest.mark.parametrize("host", ["evil.com", "127.0.0.1:9999", "127.0.0.1.evil.com:8765", "localhost.evil.com:8765", "0.0.0.0:8765"])
def test_bad_host_refused_even_with_session(client, host):
    r = client.get("/api/v1/ping", headers={"host": host})
    assert r.status_code == 400 and r.json()["code"] == "bad_host"

@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765"])
def test_good_hosts_allowed(client, host):
    assert client.get("/api/v1/ping", headers={"host": host}).status_code == 200

def test_cross_origin_write_refused(client):
    r = client.post("/api/v1/ping", headers={"origin": "https://evil.com"})
    assert r.status_code == 403 and r.json()["code"] == "bad_origin"

def test_same_origin_write_allowed(client):
    assert client.post("/api/v1/ping", headers={"origin": "http://127.0.0.1:8765"}).status_code == 200

def test_no_cors_headers_for_foreign_origin(client):
    assert "access-control-allow-origin" not in client.get("/api/v1/ping", headers={"origin": "https://evil.com"}).headers

def test_security_headers_present(client):
    h = client.get("/api/v1/ping").headers
    assert "script-src 'self'" in h["content-security-policy"] and h["x-content-type-options"] == "nosniff"

def test_docs_and_schema_not_exposed(anon):
    for path in ("/docs", "/redoc", "/openapi.json"): assert anon.get(path).status_code in (401, 404)

def test_studio_error_shape(client):
    r = client.get("/api/v1/raise-conflict")
    assert r.status_code == 409 and r.json() == {"code": "conflict", "message": "x", "detail": {"disk_hash": None}}

def test_validation_error_shape(client):
    r = client.post("/api/v1/needs-body", json={"wrong": 1})
    assert r.status_code == 422 and r.json()["code"] == "invalid_request"

def test_unhandled_error_shape_has_no_traceback(app):
    c = TestClient(app, base_url="http://127.0.0.1:8765", raise_server_exceptions=False)
    c.get("/?token=T0KEN")
    r = c.get("/api/v1/boom")
    assert r.status_code == 500 and r.json()["code"] == "internal_error" and "Traceback" not in r.text
```

```python
GOOD = {"origin": "http://127.0.0.1:8765"}

def test_ws_receives_events_with_seq(client, app):
    with client.websocket_connect("/ws", headers=GOOD) as ws:
        app.state.hub.publish("file.tree_changed", {"project_id": "p1"})
        app.state.hub.publish("file.tree_changed", {"project_id": "p2"})
        a, b = ws.receive_json(), ws.receive_json()
    assert a["type"] == "file.tree_changed" and a["project_id"] == "p1" and "ts" in a
    assert b["seq"] == a["seq"] + 1

@pytest.mark.parametrize("headers", [
    {"origin": "https://evil.com"}, {}, {"origin": "http://127.0.0.1:9999"},
    {"origin": "http://127.0.0.1:8765", "host": "evil.com"},
])
def test_ws_refuses_bad_origin_or_host_with_valid_cookie(client, headers):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers=headers): pass

def test_ws_refuses_without_session(anon):
    with pytest.raises(WebSocketDisconnect):
        with anon.websocket_connect("/ws", headers=GOOD): pass

def test_publish_from_another_thread(client, app):
    with client.websocket_connect("/ws", headers=GOOD) as ws:
        threading.Thread(target=app.state.hub.publish, args=("t.x", {})).start()
        assert ws.receive_json()["type"] == "t.x"

def test_publish_with_no_subscribers_is_harmless(app):
    app.state.hub.publish("t.x", {})
```

The `/api/v1/raise-conflict`, `needs-body`, `boom` and `ping` routes live in a test-only router included by the `app` fixture.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_security.py tests\backend\test_events.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `security.py`, `events.py` and `app.py`**

Host and Origin checks run in a pure ASGI middleware for `http` scope. It sets the CSP header only if the response hasn't set one, so Task 12's `raw` route can override it. **The WebSocket route repeats the Host, Origin and session checks inside its own handler before `accept()`**, because HTTP middleware doesn't cover the upgrade (spec C.6). Reject WebSockets with no Origin. Compare secrets with `secrets.compare_digest`. The session cookie value is a separate `secrets.token_urlsafe(32)`, never the launch token. `GET /` with a session returns plain text `Local LaTeX Studio backend is running.`; Plan 3 replaces it. A subscriber queue holds 1,000 events; on overflow, close that socket, since clients refetch on reconnect (spec F.3). Publish with `loop.call_soon_threadsafe`. Subscribe before calling `accept()`, so no event published straight after connecting is lost.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_security.py tests\backend\test_events.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit** with message `feat: add authenticated app shell and event socket`.

---

### Task 11: File watcher

**Files:**
- Create: `backend/studio/files/watcher.py`
- Test: `tests/backend/test_watcher.py`

**Interfaces:**
- Consumes: `recent_writes`, `hash_bytes`, `TMP_SUFFIX`, `EventHub.publish`, `classify`.
- Produces: `WatchManager(hub: EventHub, max_projects: int = 5)` with `ensure(project_id: str, root: Path) -> None`, `stop(project_id: str) -> None`, `stop_all() -> None`, `watched() -> list[str]`.

Events follow spec F.3: `file.changed {project_id, path, hash, change}`, where `change` is `added`, `modified` or `deleted` and `hash` is null if deleted; `file.tree_changed {project_id}` on add or delete; `project.missing {project_id}`, once, when the root folder stops existing.

- [ ] **Step 1: Write the failing tests**

Add helper `wait_for(hub, predicate, timeout=10)`, returning the first matching event from a fake `hub` that records `(type, payload)` tuples in `hub.events`. Use real files in `tmp_path`. The native watcher starts asynchronously, so `ensure` doesn't guarantee readiness: the helper `started(m)`, a 0.5 s sleep, goes straight after every `ensure` that precedes a file change, including those below where it's omitted for brevity.

```python
def test_external_edit_emits_changed_with_hash(project, hub):
    m = WatchManager(hub); m.ensure("p1", project)
    (project / "main.tex").write_bytes(b"external\n")
    e = wait_for(hub, lambda e: e[0] == "file.changed" and e[1]["path"] == "main.tex")
    assert e[1]["hash"] == hash_bytes(b"external\n")
    m.stop_all()

def test_own_write_is_ignored(project, hub):
    m = WatchManager(hub); m.ensure("p1", project)
    recent_writes.note(project / "main.tex", hash_bytes(b"mine\n"))
    (project / "main.tex").write_bytes(b"mine\n")
    (project / "marker.tex").write_bytes(b"m")
    wait_for(hub, lambda e: e[0] == "file.changed" and e[1]["path"] == "marker.tex")
    assert not [e for e in hub.events if e[0] == "file.changed" and e[1]["path"] == "main.tex"]
    m.stop_all()

def test_temp_files_are_ignored(project, hub):
    m = WatchManager(hub); m.ensure("p1", project)
    (project / ".x.abc.studio-tmp").write_bytes(b"x"); (project / "marker.tex").write_bytes(b"m")
    wait_for(hub, lambda e: e[0] == "file.changed" and e[1]["path"] == "marker.tex")
    assert not [e for e in hub.events if "studio-tmp" in str(e[1].get("path"))]
    m.stop_all()

def test_add_and_delete_emit_tree_changed(project, hub):
    m = WatchManager(hub); m.ensure("p1", project)
    (project / "new.tex").write_bytes(b"x")
    wait_for(hub, lambda e: e[0] == "file.tree_changed")
    hub.events.clear()
    (project / "new.tex").unlink()
    e = wait_for(hub, lambda e: e[0] == "file.changed" and e[1]["change"] == "deleted")
    assert e[1]["hash"] is None
    m.stop_all()

def test_watched_root_can_be_renamed_and_reports_missing_once(project, hub, tmp_path):
    m = WatchManager(hub); m.ensure("p1", project); started(m)
    project.rename(tmp_path / "moved")
    wait_for(hub, lambda e: e[0] == "project.missing", timeout=15)
    time.sleep(3)
    assert len([e for e in hub.events if e[0] == "project.missing"]) == 1
    m.stop_all()

def test_limit_evicts_oldest(tmp_path, hub):
    m = WatchManager(hub, max_projects=2)
    for n in "abc":
        (tmp_path / n).mkdir(); m.ensure(n, tmp_path / n)
    assert m.watched() == ["b", "c"]
    m.stop_all()

def test_stop_all_ends_threads(project, hub):
    before = threading.active_count()
    m = WatchManager(hub); m.ensure("p1", project); m.stop_all()
    time.sleep(0.5)
    assert threading.active_count() <= before
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_watcher.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `WatchManager`**

One daemon thread per project looping over `watchfiles.watch(root, stop_event=..., rust_timeout=2000, yield_on_timeout=True, debounce=300)`. Each wake, check `root.is_dir()`, so a missing folder is reported even without events. If the rename test shows Windows refusing to rename a watched folder, stop and use `superpowers:systematic-debugging`: a watcher that blocks you from renaming your own folder breaks the spec's ownership promise, and the fix may be polling with `force_polling=True`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_watcher.py -v`
Expected: all PASS, with no intermittent failures across 3 consecutive runs.

- [ ] **Step 5: Commit** with message `feat: add external file change watcher`.

---

### Task 12: REST routes

**Files:**
- Create: `backend/studio/api/routes_projects.py`, `backend/studio/api/routes_files.py`
- Modify: `backend/studio/api/app.py` to include both routers, hold a `WatchManager` in `app.state.watch`, and stop it in the lifespan shutdown
- Test: `tests/backend/test_routes_projects.py`, `tests/backend/test_routes_files.py`

**Interfaces:**
- Consumes: every service from Tasks 2 to 11.
- Produces these routes under `/api/v1`, exactly as in spec F.2 and F.4. No business logic in handlers.

| Route | Calls | Success |
|---|---|---|
| `GET /projects?query=&pinned=` | `list_projects` | 200 list |
| `POST /projects/open` `{path}` | `open_project`, `watch.ensure` | 200 project |
| `POST /projects` `{parent_path, name, skeleton}` | `create_project`, `watch.ensure` | 201 project |
| `GET /projects/{id}` | `get_project` | 200 project |
| `PATCH /projects/{id}` `{name?, pinned?, trust?, default_root?}` | `update_project` | 200 project |
| `POST /projects/{id}/relink` `{new_path}` | `relink_project`, `watch.ensure` | 200 project |
| `DELETE /projects/{id}?mode=forget&discard_drafts=` | `forget_project`, `watch.stop` | 204 |
| `GET /projects/{id}/analysis/roots` | `detect_roots` | 200 list |
| `GET`, `PATCH /settings` and `/projects/{id}/settings` | `resolve_settings`, `update_settings` | 200 map |
| `GET /projects/{id}/tree` | `build_tree` | 200 `{root, truncated}` |
| `GET /projects/{id}/file?path=` | `read_text` | 200 text file |
| `GET /projects/{id}/raw?path=` | `resolve_in_project` | 200 bytes |
| `PUT /projects/{id}/file` | `save_text` | 200 `{hash, history_id}` |
| `POST /projects/{id}/file/create` `{path, kind}` | `create_entry` | 201 |
| `POST /projects/{id}/file/rename` `{from, to}` | `rename_entry` | 200 |
| `POST /projects/{id}/file/trash` `{paths}` | `trash_entries` | 200 |
| `GET /projects/{id}/drafts` | `list_drafts` | 200 list |
| `PUT /projects/{id}/draft` | `write_draft` | 204 |
| `DELETE /projects/{id}/draft?path=` | `clear_draft` | 204 |

`DELETE /projects/{id}` without `mode=forget` returns 400 `invalid_request`. `/projects/{id}/trash` and `import-zip` are Phase 2 and absent here. Any project route on a project with `missing: true`, other than get, patch, relink and delete, returns 404 `project_missing`. `Project` JSON has the fields of the dataclass, plus `roots: list[str]`.

The `raw` route serves project assets, and project content is untrusted. It sets `X-Content-Type-Options: nosniff` and `Content-Security-Policy: sandbox; default-src 'none'`, overriding the app CSP, and `Content-Disposition: attachment` unless the extension is `.pdf .png .jpg .jpeg .gif .webp`. HTML and SVG are therefore never rendered as a page on the app's origin.

- [ ] **Step 1: Write the failing tests**

```python
def test_open_get_list_flow(client, project):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    assert client.get(f"/api/v1/projects/{p['id']}").json()["path"] == p["path"]
    assert [x["id"] for x in client.get("/api/v1/projects").json()] == [p["id"]]

def test_open_refuses_app_folder_with_code(client, paths):
    r = client.post("/api/v1/projects/open", json={"path": str(paths.root)})
    assert r.status_code == 400 and r.json()["code"] == "project_path_not_allowed"

def test_create_returns_201_trusted(client, tmp_path):
    r = client.post("/api/v1/projects", json={"parent_path": str(tmp_path), "name": "R", "skeleton": "default"})
    assert r.status_code == 201 and r.json()["trust"] == "trusted"

def test_delete_requires_forget_mode_and_leaves_files(client, project):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    assert client.delete(f"/api/v1/projects/{p['id']}").status_code == 400
    assert client.delete(f"/api/v1/projects/{p['id']}?mode=forget").status_code == 204
    assert (project / "main.tex").exists()

def test_unknown_project_is_404(client):
    r = client.get("/api/v1/projects/nope")
    assert r.status_code == 404 and r.json()["code"] == "not_found"

def test_settings_report_sources(client):
    assert client.patch("/api/v1/settings", json={"compile.timeout_s": 200}).status_code == 200
    assert client.get("/api/v1/settings").json()["compile.timeout_s"] == {"value": 200, "source": "global", "warning": None}

def test_invalid_setting_is_400(client):
    assert client.patch("/api/v1/settings", json={"nope": 1}).json()["code"] == "invalid_setting"

def test_missing_project_routes_return_project_missing(client, project, tmp_path):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    client.app.state.watch.stop_all(); project.rename(tmp_path / "moved")
    r = client.get(f"/api/v1/projects/{p['id']}/tree")
    assert r.status_code == 404 and r.json()["code"] == "project_missing"
```

```python
@pytest.fixture
def pid(client, project): return client.post("/api/v1/projects/open", json={"path": str(project)}).json()["id"]

def test_read_save_read(client, pid, project):
    f = client.get(f"/api/v1/projects/{pid}/file", params={"path": "main.tex"}).json()
    r = client.put(f"/api/v1/projects/{pid}/file", json={"path": "main.tex", "content": "new\n", "base_hash": f["hash"], "encoding": f["encoding"], "eol": f["eol"]})
    assert r.status_code == 200 and (project / "main.tex").read_bytes() == b"new\n"

def test_conflict_status_and_body(client, pid, project):
    r = client.put(f"/api/v1/projects/{pid}/file", json={"path": "main.tex", "content": "x", "base_hash": "0" * 64, "encoding": "utf-8", "eol": "lf"})
    assert r.status_code == 409 and r.json()["code"] == "conflict" and r.json()["detail"]["disk_hash"]

def test_traversal_refused_on_every_file_route(client, pid):
    base = f"/api/v1/projects/{pid}"
    for r in (client.get(f"{base}/file", params={"path": "../x"}),
              client.get(f"{base}/raw", params={"path": "../x"}),
              client.put(f"{base}/file", json={"path": "../x", "content": "", "base_hash": None, "encoding": "utf-8", "eol": "lf"}),
              client.post(f"{base}/file/create", json={"path": "../x", "kind": "file"}),
              client.post(f"{base}/file/rename", json={"from": "main.tex", "to": "../x"}),
              client.post(f"{base}/file/trash", json={"paths": ["../x"]})):
        assert r.status_code == 400 and r.json()["code"] == "path_outside_project"

def test_unknown_encoding_rejected(client, pid):
    r = client.put(f"/api/v1/projects/{pid}/file", json={"path": "a.tex", "content": "", "base_hash": None, "encoding": "ebcdic", "eol": "lf"})
    assert r.status_code == 422 and r.json()["code"] == "invalid_request"

@pytest.mark.parametrize("name,body", [("evil.html", b"<script>x</script>"), ("evil.svg", b"<svg onload='x'/>")])
def test_active_content_cannot_run_on_app_origin(client, pid, project, name, body):
    (project / name).write_bytes(body)
    r = client.get(f"/api/v1/projects/{pid}/raw", params={"path": name})
    assert r.headers["content-security-policy"] == "sandbox; default-src 'none'"
    assert r.headers["content-disposition"].startswith("attachment")
    assert r.headers["x-content-type-options"] == "nosniff"

def test_pdf_is_inline_with_range_support(client, pid, project):
    (project / "f.pdf").write_bytes(b"%PDF-1.5 0123456789")
    r = client.get(f"/api/v1/projects/{pid}/raw", params={"path": "f.pdf"}, headers={"range": "bytes=0-4"})
    assert r.status_code == 206 and r.content == b"%PDF-" and "attachment" not in r.headers.get("content-disposition", "")

def test_draft_routes(client, pid):
    b = f"/api/v1/projects/{pid}"
    assert client.put(f"{b}/draft", json={"path": "main.tex", "content": "x", "base_hash": None, "encoding": "utf-8", "eol": "lf"}).status_code == 204
    assert client.get(f"{b}/drafts").json()[0]["content"] == "x"
    assert client.delete(f"{b}/draft", params={"path": "main.tex"}).status_code == 204
    assert client.get(f"{b}/drafts").json() == []

def test_tree_route(client, pid):
    t = client.get(f"/api/v1/projects/{pid}/tree").json()
    assert t["truncated"] is False and t["root"]["children"][0]["name"] == "main.tex"

def test_session_required_on_all_routes(app, anon):
    for route in app.routes:
        if getattr(route, "path", "").startswith("/api/v1/") and "ping" not in route.path:
            method = sorted(route.methods - {"HEAD", "OPTIONS"})[0]
            path = route.path.replace("{id}", "x")
            assert anon.request(method, path).status_code == 401, route.path
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_routes_projects.py tests\backend\test_routes_files.py -v`
Expected: FAIL with 404s on the routes.

- [ ] **Step 3: Implement both route modules**

Define Pydantic request and response models here. `encoding` uses `Encoding`, `eol` uses `Eol`. Use `FileResponse` for `raw` (byte ranges per Starlette docs), with handlers as plain `def` so FastAPI runs them in its thread pool. Field `from` in the rename body uses `Field(alias="from")`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_routes_projects.py tests\backend\test_routes_files.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit** with message `feat: add project, settings, file and draft routes`.

---

### Task 13: Entry point, licence record and full-suite check

**Files:**
- Create: `backend/studio/__main__.py`, `docs/LICENCES.md`
- Test: `tests/backend/test_main.py`, `tests/backend/test_licences.py`

**Interfaces:**
- Consumes: `create_app`, `default_paths`, `ensure_dirs`.
- Produces: `python -m studio --root <dir> [--port N]`, printing exactly one line `Local LaTeX Studio: http://127.0.0.1:<port>/?token=<token>`. Constant `BIND_HOST = "127.0.0.1"`. `--root` defaults to the repository root. Port `0` or omitted picks a free port. Calls `uvicorn.run(app, host=BIND_HOST, port=port, log_level="warning", loop="asyncio")` without `reload`, since reload mode would select a loop that can't start the subprocesses Plan 2 needs (spec C.4). Lock files and browser launch are Plan 4. Logging goes to a `RotatingFileHandler` at `data\logs\studio.log` (1 MiB, 3 backups), and must never include file contents or the token (spec C.8).

`docs/LICENCES.md` is a table with columns: Package, Version, Licence, How it's used. It lists each direct dependency in `pyproject.toml`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.fixture
def server(tmp_path):
    env = dict(os.environ, PYTHONPATH="backend")
    p = subprocess.Popen([sys.executable, "-m", "studio", "--root", str(tmp_path)], env=env, stdout=subprocess.PIPE, text=True)
    url = p.stdout.readline().split(": ", 1)[1].strip()
    yield url
    p.terminate(); p.wait(timeout=10)

def test_real_server_full_flow(server, tmp_path):
    base = server.split("/?")[0]
    with httpx.Client(follow_redirects=True) as c:
        wait_until_up(c, server)
        project = tmp_path / "proj"; project.mkdir(); (project / "main.tex").write_bytes(b"hello\n")
        p = c.post(f"{base}/api/v1/projects/open", json={"path": str(project)}).json()
        f = c.get(f"{base}/api/v1/projects/{p['id']}/file", params={"path": "main.tex"}).json()
        assert c.put(f"{base}/api/v1/projects/{p['id']}/file", json={"path": "main.tex", "content": "new\n", "base_hash": f["hash"], "encoding": "utf-8", "eol": "lf"}).status_code == 200
    assert (project / "main.tex").read_bytes() == b"new\n"

def test_server_listens_on_loopback_only(server):
    port = int(server.split(":")[2].split("/")[0])
    ip = socket.gethostbyname(socket.gethostname())
    if ip.startswith("127."): pytest.skip("no non-loopback address")
    with pytest.raises(OSError):
        socket.create_connection((ip, port), timeout=2)

def test_app_data_and_log_go_under_root_and_log_omits_token(server, tmp_path):
    with httpx.Client(follow_redirects=True) as c: wait_until_up(c, server)
    assert (tmp_path / "data" / "app.db").exists()
    log = tmp_path / "data" / "logs" / "studio.log"
    assert log.exists() and server.split("token=")[1] not in log.read_text(encoding="utf-8")

def test_every_direct_dependency_has_a_licence_row():
    deps = re.findall(r'"([A-Za-z0-9_-]+)==', Path("pyproject.toml").read_text())
    record = Path("docs/LICENCES.md").read_text(encoding="utf-8").lower()
    assert deps and [d for d in deps if f"| {d.lower()} " not in record] == []
```

`wait_until_up(client, url)` retries `GET url` for up to 10 s.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_main.py tests\backend\test_licences.py -v`
Expected: FAIL (no `studio.__main__`, no licence record).

- [ ] **Step 3: Implement `__main__.py` and write `docs/LICENCES.md`**

Read each licence from `importlib.metadata` in the virtual environment, rather than copying from the spec. Flush stdout after the URL line.

- [ ] **Step 4: Run the full suite**

Run: `.venv\Scripts\python -m pytest -v`
Expected: all PASS, `recycle_bin` deselected, no warnings about unclosed connections.

- [ ] **Step 5: Confirm no TeX tool or real folder was touched**

Run: `git status --short`
Expected: only files listed in this plan. `Compiled PDFs\` and `data\` don't exist in the project folder.

- [ ] **Step 6: Commit** with message `feat: add server entry point and licence record`.

---

## Plan acceptance

From the spec's Plan 1 table:

| Spec item | Task |
|---|---|
| Auth, Host and Origin checks | 10 |
| SQLite and migrations | 1 |
| Project registry | 8 |
| Path guard | 2 |
| File read and classification | 3, 5 |
| Atomic save, conflict, history, drafts, fault injection | 4, 5 |
| Create, rename, Recycle Bin | 6 |
| File watcher | 11 |
| Root detection | 7 |
| Settings backend for Plan 3 (FR-S1) | 9 |
| REST routes, entry point, app log, licence record | 12, 13 |

**Done when:** the full suite passes on this laptop, the final whole-branch review is clean, and `python -m studio` runs against a temporary root. This plan delivers no UI and no compiling.
