# Plan 3: Workflow Backend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the backend everything the agreed user workflow needs before any interface exists: safe app-data location, one-click start and stop, startup checks including Perl, project rename/duplicate/delete and file import, compile save-all and `% !TEX` comments, and crash recovery (session, draft restore check, history restore, database backups).

**Architecture:** Additions to the existing FastAPI modular monolith. New small modules (`instance`, `lifecycle`, `session`, `db.backup`, `dialogs`, `files.upload`, `files.restore`, `analysis.magic`) each own one concern; existing modules gain narrowly scoped functions. The launcher is `python -m studio` itself, guarded by an OS file lock, so there is one process and no separate launcher program.

**Tech Stack:** Python 3.14, FastAPI 0.162, uvicorn 0.54, SQLite, `msvcrt` file locks, `tkinter` (stdlib) in a child process for the folder dialog, `urllib` for the instance probe. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-11-07-user-workflow-design.md` (binding; section 9 lists the 17 changes) on top of `docs/superpowers/specs/2026-11-01-local-latex-studio-design.md`. Current state and machine facts: `docs/superpowers/project-status.md`.

## Before execution: needs your approval

1. Commit the approved workflow spec and this plan to `main`:

```bash
git add docs/superpowers/specs/2026-11-07-user-workflow-design.md docs/superpowers/plans/2026-11-07-plan-3-workflow-backend.md
```

```bash
git commit -m "docs: add user workflow design and Plan 3"
```

2. Create the worktree `.claude/worktrees/plan-3-workflow-backend` from `main` and a `.venv` in it with the pinned packages (`fastapi==0.162.0 uvicorn==0.54.0 websockets==17.4 watchfiles==1.3.0 Send2Trash==2.1.0 pytest==9.2.0 httpx==0.28.1`). Task 3 later adds `setup.cmd`, which does the same.

Nothing in this plan installs MiKTeX packages or changes MiKTeX settings.

## Global Constraints

- Run all commands from the worktree root, in PowerShell, with `.venv\Scripts\python`. Never run tests or TeX from Git Bash.
- No new dependencies; pins in `pyproject.toml` unchanged. `httpx` is test-only: runtime code uses `urllib`.
- **Tests never touch the real `%LOCALAPPDATA%\LocalLaTeXStudio`, the real `Compiled PDFs\`, any real LaTeX folder, a real browser window or a real dialog.** Task 1 adds an autouse fixture that points `LOCALAPPDATA` at `tmp_path`; window opening and the folder dialog are always monkeypatched.
- Every TeX process still goes through `studio.tex.invoke` with the installer off (the existing `tex_installer_guard` fixture enforces it). Perl is not a TeX tool.
- User files are deleted only to the Recycle Bin (`send2trash`), never permanently; if the Recycle Bin is unavailable, refuse. Files the app itself created inside its own data folder may be removed normally.
- A compile never writes to a project folder; no app file (marker, draft, setting) is ever written into a project folder.
- All API errors keep the body `{"code": str, "message": str, "detail": object | null}`. New error classes go in `studio/errors.py`.
- Timestamps are ISO 8601 UTC. Writes of app data files use `studio.files.atomic.atomic_write_bytes`.
- Multi-statement SQLite writes use explicit `BEGIN IMMEDIATE` (connection is autocommit).
- Source files UTF-8 without BOM. Run git as plain separate commands; add files by explicit path.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Fast set: `.venv\Scripts\python -m pytest -q -m "not tex"`. Full suite (about 18 min): `.venv\Scripts\python -m pytest -q`.

## Review Focus

Most likely first. Each has a pinned test in the task named.

1. Double-clicking Start twice quickly: exactly one backend runs and the second launch reports the first one's URL (Task 3, `test_two_launches_share_one_backend`).
2. Renaming a project while its PDF is open in a reader: nothing is renamed, the error says the output is locked, and the project still works (Task 9, `test_rename_refused_when_output_locked_changes_nothing`).
3. A draft PUT that lands just after a save, leaving a draft identical to the file: the restore check drops it instead of reporting a conflict (Task 6, `test_check_drops_draft_equal_to_disk`).
4. Replacing an imported file that another program holds open: the upload fails cleanly and the original file is intact (Task 11, `test_replace_locked_target_keeps_original`).
5. `app.db` overwritten with garbage (or truncated by a crash): the app starts from the newest good backup, reports it, and drafts remain listed (Task 2, `test_garbage_database_restored_from_backup`; Task 13 end to end).

---

## File structure

```
backend/studio/config.py                 Modify: AppPaths gains data/backups/session/marker paths; default_paths(root, data)
backend/studio/__main__.py               Modify: --data-dir, --open, lock, writability check, uvicorn.Server handle
backend/studio/instance.py               Create: single-instance lock, instance.json, probe, window opening
backend/studio/lifecycle.py              Create: window/work tracking, idle-exit decision, clean-exit marker
backend/studio/session.py                Create: session.json model, load/save
backend/studio/db/backup.py              Create: backups, damaged-database recovery
backend/studio/dialogs/__init__.py       Create: pick_folder service (runs the child process)
backend/studio/dialogs/folder_picker.py  Create: tkinter child program
backend/studio/files/upload.py           Create: write imported files with clash handling
backend/studio/files/restore.py          Create: per-draft restore check
backend/studio/files/drafts.py           Modify: project.info marker, orphan adoption, all-drafts listing
backend/studio/files/history.py          Modify: list and read entries
backend/studio/files/save.py             Modify: save_all
backend/studio/analysis/magic.py         Create: % !TEX root / program
backend/studio/analysis/roots.py         Modify: honour % !TEX root in detection
backend/studio/projects/registry.py      Modify: nesting rule, no-tex check, relink keep-trust, article starter,
                                                 default folder, rename/duplicate/delete
backend/studio/build/manager.py          Modify: busy(), % !TEX program engine default
backend/studio/tex/env.py                Modify: Perl, first non-empty version line
backend/studio/api/app.py                Modify: create_app options, lifespan tasks, status/quit/session/drafts/dialog routes
backend/studio/api/routes_app.py         Create: app status, quit, session, all-drafts, folder dialog
backend/studio/api/routes_files.py       Modify: upload, save-all, drafts check, history, project.info on draft PUT
backend/studio/api/routes_projects.py    Modify: rename, duplicate, delete mode, stats, open/relink flags
backend/studio/api/routes_builds.py      Modify: cached /tex/status with refresh
backend/studio/errors.py                 Modify: new errors
scripts/install_deps.py                  Create: pip-installs pyproject dependencies (+ dev with --dev)
setup.cmd, Start Studio.cmd              Create
```

Decisions this plan pins [A] (the spec leaves them open):

- **Damaged database:** recovery is automatic (newest backup passing `PRAGMA quick_check`, else a fresh database) and reported as a notice; the interface shows it. The spec says "offer"; offering before any window exists is impossible, so the backend restores and the notice explains. The damaged file is kept as `app.db.damaged-<timestamp>`.
- **Idle exit** only applies after at least one window has connected, so the backend never stops on its own before Plan 4's interface exists.
- **Upload limit** 512 MiB per file; **session.json** body limit 1 MiB; **save-all** at most 200 files.
- **`% !TEX program` precedence:** request engine > project-level engine setting > `% !TEX program` in the root file > global setting > default.
- **Duplicated project** keeps the source's trust level and project-scope settings; it gets no history and no drafts.

---

### Task 1: App data outside the repository

**Files:**
- Modify: `backend/studio/config.py`, `backend/studio/__main__.py`, `backend/studio/projects/registry.py` (`_check_folder_allowed`)
- Test: `tests/backend/conftest.py`, `tests/backend/test_main.py`, `tests/backend/test_registry.py`, `tests/backend/test_flow.py` (server helper)

**Interfaces:**
- Produces: `default_paths(root: Path, data: Path | None = None) -> AppPaths` (data defaults to `root / "data"`, used by tests only); `AppPaths` new fields `backups = data/"backups"`, `session_file = data/"session.json"`, `marker_file = data/"running.marker"`, `lock_file = data/"instance.lock"`, `instance_file = data/"instance.json"`; `default_data_dir() -> Path` = `Path(os.environ["LOCALAPPDATA"]) / "LocalLaTeXStudio"`; `check_writable(paths: AppPaths) -> None` raises `AppDataNotWritable` (new error, code `app_data_not_writable`, 500); CLI flags `--data-dir PATH` (default `default_data_dir()`), `--open` (GUI mode).
- `ensure_dirs` creates the new folders too. `output_root` stays `root / "Compiled PDFs"`.

- [ ] **Step 1: Write the failing tests**

```python
# conftest.py: autouse, before every test
@pytest.fixture(autouse=True)
def isolated_localappdata(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))

# test_main.py
def test_default_data_dir_is_under_localappdata(tmp_path):
    assert default_data_dir() == tmp_path / "localappdata" / "LocalLaTeXStudio"

def test_paths_split_root_and_data(tmp_path):
    p = default_paths(tmp_path / "app", tmp_path / "data")
    assert p.output_root == tmp_path / "app" / "Compiled PDFs"
    assert p.db_file == tmp_path / "data" / "app.db"
    assert p.drafts == tmp_path / "data" / "drafts"
    assert p.backups == tmp_path / "data" / "backups"

def test_unwritable_data_dir_exits_2_with_message(tmp_path):
    blocker = tmp_path / "blocked"; blocker.write_text("x")  # a file where the folder should be
    r = subprocess.run([sys.executable, "-m", "studio", "--root", str(tmp_path / "app"),
                        "--data-dir", str(blocker / "sub")], env=_env(tmp_path), capture_output=True, text=True, timeout=30)
    assert r.returncode == 2
    assert "cannot write" in r.stderr.lower()

# test_registry.py
def test_open_refuses_folder_inside_data_dir(conn, tmp_path):
    p = default_paths(tmp_path / "app", tmp_path / "data"); ensure_dirs(p)
    (p.data / "inner").mkdir()
    with pytest.raises(ProjectPathNotAllowed):
        open_project(conn, p, p.data / "inner")
```

Update the existing `test_app_data_and_log_go_under_root_and_log_omits_token` to pass `--data-dir` and assert the log is under the data dir. `start_server(root, data_dir=None)` in `test_flow.py` passes `--data-dir` (default `root / "data"`). Add a shared helper `_env(tmp_path=None) -> dict` (a copy of `os.environ` with `PYTHONPATH=backend`; `LOCALAPPDATA` is already isolated by the fixture) and use it for every server subprocess.

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv\Scripts\python -m pytest -q tests/backend/test_main.py tests/backend/test_registry.py`
Expected: FAIL (`default_data_dir` not defined; unexpected keyword).

- [ ] **Step 3: Implement**

`check_writable` writes and deletes `data/.write-probe` via `atomic_write_bytes`; on `OSError` raise `AppDataNotWritable`. In `__main__.main`, call `ensure_dirs` + `check_writable` inside `try`; on failure print `Local LaTeX Studio cannot write its data folder: <path>` to stderr, and with `--open` also show `ctypes.windll.user32.MessageBoxW(None, text, "Local LaTeX Studio", 0x10)`; exit code 2. `_check_folder_allowed` also refuses overlap with `paths.data`.

- [ ] **Step 4: Run the fast set**

Run: `.venv\Scripts\python -m pytest -q -m "not tex"`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/studio/config.py backend/studio/__main__.py backend/studio/errors.py backend/studio/projects/registry.py tests/backend/conftest.py tests/backend/test_main.py tests/backend/test_registry.py tests/backend/test_flow.py
```

```bash
git commit -m "feat: keep app data in LOCALAPPDATA, outside the repository"
```

---

### Task 2: Database backups and damaged-database recovery

**Files:**
- Create: `backend/studio/db/backup.py`
- Modify: `backend/studio/api/app.py` (`create_app` startup)
- Test: `tests/backend/test_backup.py`

**Interfaces:**
- Produces: `backup_database(db_file: Path, backups_dir: Path, keep: int = 3) -> Path | None` (sqlite3 backup API; file name `app-<UTC %Y%m%dT%H%M%S%fZ>.db`; returns None when `db_file` doesn't exist; deletes all but the newest `keep`); `database_ok(db_file: Path) -> bool` (`PRAGMA quick_check` returns `ok`; any `sqlite3.DatabaseError` → False); `recover_database(db_file: Path, backups_dir: Path) -> Literal["ok", "missing", "restored", "reset"]`.
- `create_app` order: `recover_database` → `connect`/`migrate` → `backup_database` (after migrating, so the very first launch also leaves a backup). `create_app` sets `app.state.notices: list[dict]` (items `{"code", "message", "detail"}`; Task 4 adds the route that reads it); a result of `restored` or `reset` appends a notice with code `database_restored` or `database_reset`.

- [ ] **Step 1: Write the failing tests**

```python
def test_backup_keeps_newest_three(tmp_path):
    db = tmp_path / "app.db"; c = connect(db); migrate(c); c.close()
    for _ in range(5):
        backup_database(db, tmp_path / "b")
    assert len(list((tmp_path / "b").glob("app-*.db"))) == 3

def test_missing_database_reports_missing_and_makes_no_backup(tmp_path):
    assert recover_database(tmp_path / "app.db", tmp_path / "b") == "missing"
    assert backup_database(tmp_path / "app.db", tmp_path / "b") is None

def test_garbage_database_restored_from_backup(tmp_path):
    db = tmp_path / "app.db"; c = connect(db); migrate(c)
    c.execute("INSERT INTO settings VALUES ('global','k','1')"); c.close()
    backup_database(db, tmp_path / "b")
    db.write_bytes(b"not a database" * 100)
    assert recover_database(db, tmp_path / "b") == "restored"
    assert database_ok(db)
    assert list(tmp_path.glob("app.db.damaged-*"))
    assert connect(db).execute("SELECT value_json FROM settings").fetchone()[0] == "1"

def test_garbage_database_without_backup_is_reset(tmp_path):
    db = tmp_path / "app.db"; db.write_bytes(b"\x00" * 4096)
    assert recover_database(db, tmp_path / "b") == "reset"
    assert not db.exists() and list(tmp_path.glob("app.db.damaged-*"))

def test_damaged_backup_is_skipped(tmp_path): ...  # newest backup garbage, older good → restored from older
```

- [ ] **Step 2: Run to verify failure** — `.venv\Scripts\python -m pytest -q tests/backend/test_backup.py` → FAIL (module missing).
- [ ] **Step 3: Implement `studio/db/backup.py` and wire it into `create_app`.** "Reset" means the damaged file is renamed and no `app.db` remains; `migrate` then creates a fresh one.
- [ ] **Step 4: Run** the new tests and the fast set → PASS.
- [ ] **Step 5: Commit** `feat: back up the database at startup and recover a damaged one`.

---

### Task 3: Single instance, launcher scripts and the app window

**Files:**
- Create: `backend/studio/instance.py`, `scripts/install_deps.py`, `setup.cmd`, `Start Studio.cmd`
- Modify: `backend/studio/__main__.py`
- Test: `tests/backend/test_instance.py`

**Interfaces:**
- Produces:
  - `acquire_lock(lock_file: Path) -> int | None` — opens the file and takes `msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)`; returns the fd (held for the process's life) or None if another process holds it.
  - `write_instance(instance_file: Path, port: int, token: str, pid: int) -> None` (atomic JSON); `read_instance(instance_file: Path) -> InstanceInfo | None` (`InstanceInfo(port: int, token: str, pid: int)`; None if missing or unreadable).
  - `probe(info: InstanceInfo, timeout_s: float = 2.0) -> bool` — `GET http://127.0.0.1:{port}/?token={token}` with redirects disabled; True only on HTTP 303.
  - `find_edge() -> str | None` — registry `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe` default value, then `%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe`, then `%ProgramFiles%\...`.
  - `open_window(url: str) -> None` — `subprocess.Popen([edge, f"--app={url}"])` if Edge found, else `webbrowser.open(url)`.
  - Constants `INSTANCE_WAIT_S = 10.0`.
- `__main__` flow: acquire the lock. If held by another process: wait up to `INSTANCE_WAIT_S` for a readable `instance.json` that `probe`s True; then print `Local LaTeX Studio: <url>` (same line format as today), call `open_window` only with `--open`, exit 0. If it never probes True, print an error and exit 3. If this process got the lock: start as today; `instance.json` is written in the lifespan startup (after migrations) and deleted at graceful shutdown; with `--open`, `open_window` runs once the server is accepting (`uvicorn.Server.started`).
- `scripts/install_deps.py [--dev]` reads `pyproject.toml` with `tomllib` and runs `sys.executable -m pip install <deps>` (adds the `dev` extra with `--dev`).
- `setup.cmd`: `python -m venv .venv` if missing; `.venv\Scripts\python scripts\install_deps.py --dev`; if `frontend\package.json` exists, `npm ci` and `npm run build` in `frontend`. Stops with a clear message on any failure.
- `Start Studio.cmd`: if `.venv\Scripts\pythonw.exe` is missing, show a message box (`powershell -NoProfile -Command "Add-Type -AssemblyName PresentationFramework; [System.Windows.MessageBox]::Show('Run setup.cmd first.','Local LaTeX Studio')"`) and exit; else `set PYTHONPATH=%~dp0backend` and `start "" "%~dp0.venv\Scripts\pythonw.exe" -m studio --open --root "%~dp0."`.

- [ ] **Step 1: Write the failing tests**

```python
def test_second_lock_in_same_process_is_refused(tmp_path):
    fd = acquire_lock(tmp_path / "instance.lock")
    assert fd is not None
    assert acquire_lock(tmp_path / "instance.lock") is None
    os.close(fd)
    assert acquire_lock(tmp_path / "instance.lock") is not None

def test_read_instance_tolerates_garbage(tmp_path):
    (tmp_path / "instance.json").write_text("{nope")
    assert read_instance(tmp_path / "instance.json") is None

def test_open_window_falls_back_to_default_browser(monkeypatch):
    monkeypatch.setattr(instance, "find_edge", lambda: None)
    opened = []; monkeypatch.setattr(webbrowser, "open", opened.append)
    open_window("http://127.0.0.1:1/?token=x")
    assert opened == ["http://127.0.0.1:1/?token=x"]

def test_two_launches_share_one_backend(tmp_path):
    first, url1 = start_server(tmp_path / "app", data_dir=tmp_path / "data")   # helper from test_flow
    try:
        r = subprocess.run([sys.executable, "-m", "studio", "--root", str(tmp_path / "app"),
                            "--data-dir", str(tmp_path / "data")], env=_env(), capture_output=True, text=True, timeout=30)
        assert r.returncode == 0
        assert r.stdout.strip().split(": ", 1)[1] == url1
    finally:
        stop_server(first)

def test_stale_instance_file_is_replaced(tmp_path):
    write_instance(tmp_path / "data" / "instance.json", 1, "dead", 999999)  # no lock held
    p, url = start_server(tmp_path / "app", data_dir=tmp_path / "data")
    try:
        assert read_instance(tmp_path / "data" / "instance.json").token in url
    finally:
        stop_server(p)
```

- [ ] **Step 2: Run to verify failure** — `.venv\Scripts\python -m pytest -q tests/backend/test_instance.py` → FAIL.
- [ ] **Step 3: Implement** `instance.py`, the `__main__` flow (switch from `uvicorn.run` to `uvicorn.Server(uvicorn.Config(app, **uvicorn_kwargs(port)))` so later tasks can request exit), and the three scripts. No test opens a real window: `--open` is never passed in tests.
- [ ] **Step 4: Run** the new tests and the fast set → PASS. Then run `setup.cmd` once in the worktree and confirm it completes against the existing `.venv` (report its output; don't run `Start Studio.cmd`).
- [ ] **Step 5: Commit** `feat: single-instance launch, setup and start scripts, app window`.

---

### Task 4: Lifetime, Quit, clean-exit marker and app status

**Files:**
- Create: `backend/studio/lifecycle.py`, `backend/studio/api/routes_app.py`
- Modify: `backend/studio/api/app.py`, `backend/studio/build/manager.py` (`busy`), `backend/studio/api/routes_files.py` (draft PUT), `backend/studio/__main__.py`
- Test: `tests/backend/test_lifecycle.py`, `tests/backend/test_routes_app.py`

**Interfaces:**
- Produces:
  - `class Lifecycle(grace_s: float = 60.0, clock: Callable[[], float] = time.monotonic)` with `window_opened()`, `window_closed()`, `working()` (context manager counting in-flight work), and `should_exit(builds_busy: bool) -> bool`: True only if a window has ever connected, none is connected now, no work is in flight, `builds_busy` is False, and at least `grace_s` has passed since the last window closed.
  - `read_previous_exit(paths: AppPaths, db_existed: bool) -> Literal["clean", "unclean", "first_run"]` (marker present → unclean; else db existed → clean; else first_run); `write_marker(paths)`; `clear_marker(paths)`.
  - `BuildManager.busy() -> bool` — a build running or queued.
  - `create_app(paths, token, port, *, request_exit: Callable[[], None] | None = None, idle_grace_s: float = 60.0, check_tex_on_start: bool = True)`. `check_tex_on_start` is accepted here and does nothing until Task 5. New state: `app.state.lifecycle`, `app.state.previous_exit` (`app.state.notices` exists from Task 2).
  - Lifespan: write the marker at start; a watchdog task checks `should_exit(builds.busy())` every 1 s and calls `request_exit`; at graceful end, clear the marker (after `builds.stop()`).
  - Routes (`routes_app.py`, prefix `/api/v1`): `GET /app/status` → `{"previous_exit": str, "notices": list, "data_dir": str}`; `POST /app/quit` → 202, then `request_exit()`.
  - `ws_endpoint` calls `window_opened()` after accept and `window_closed()` in `finally`. `put_draft` runs inside `lifecycle.working()`.
  - Notice `old_data_folder` (detail `{"path": ...}`) when `paths.root / "data"` exists and differs from `paths.data`.
  - In `__main__`, `request_exit` sets `server.should_exit = True`.

- [ ] **Step 1: Write the failing tests**

```python
def test_no_exit_before_any_window():
    t = [0.0]; lc = Lifecycle(60, clock=lambda: t[0]); t[0] = 1000
    assert not lc.should_exit(False)

def test_exit_after_grace_since_last_window_closed():
    t = [0.0]; lc = Lifecycle(60, clock=lambda: t[0])
    lc.window_opened(); lc.window_closed(); t[0] = 59.9
    assert not lc.should_exit(False)
    t[0] = 60.0
    assert lc.should_exit(False)

def test_reopened_window_resets_and_builds_or_work_block_exit():
    t = [0.0]; lc = Lifecycle(60, clock=lambda: t[0])
    lc.window_opened(); lc.window_closed(); t[0] = 100
    assert not lc.should_exit(True)
    with lc.working():
        assert not lc.should_exit(False)
    lc.window_opened(); assert not lc.should_exit(False)

def test_previous_exit_states(paths):
    assert read_previous_exit(paths, db_existed=False) == "first_run"
    assert read_previous_exit(paths, db_existed=True) == "clean"
    write_marker(paths); assert read_previous_exit(paths, db_existed=True) == "unclean"

def test_quit_calls_request_exit(paths):
    called = []
    app = create_app(paths, "T0KEN", 8765, request_exit=lambda: called.append(1), check_tex_on_start=False)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        c.get("/?token=T0KEN")
        assert c.post("/api/v1/app/quit").status_code == 202
    assert called == [1]

def test_status_reports_old_data_folder(tmp_path): ...  # root/data exists, data elsewhere → notice code "old_data_folder"
def test_marker_cleared_on_graceful_shutdown(paths): ...  # after TestClient exits, marker_file absent
```

The `app` fixture in `conftest.py` passes `check_tex_on_start=False`.

- [ ] **Step 2: Run to verify failure** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new tests and the fast set → PASS.
- [ ] **Step 5: Commit** `feat: stop after the last window closes, Quit, clean-exit marker, app status`.

---

### Task 5: Toolchain check at startup, with Perl

**Files:**
- Modify: `backend/studio/tex/env.py`, `backend/studio/api/routes_builds.py`, `backend/studio/api/app.py`
- Test: `tests/backend/test_tex_env.py`, `tests/backend/test_routes_builds.py`

**Interfaces:**
- `TOOLS` gains `"perl"`; `_REQUIRED` becomes `("latexmk", "pdflatex", "kpsewhich", "perl")`. Version is the **first non-empty** output line (`perl --version` starts with a blank line).
- `app.state.tex_status: TexStatus | None`. With `check_tex_on_start=True`, the lifespan starts a daemon thread that computes `tex_status(bin_dir)`, stores it, and publishes event `tex.status` with `asdict(status)`.
- `GET /api/v1/tex/status?refresh=false` returns the cached status, computing (and caching and publishing) it only when absent or `refresh=true`.

- [ ] **Step 1: Probe (record, don't fix):** in PowerShell, with Strawberry removed from `PATH` for that one command, run `latexmk --version` (MiKTeX auto-install is Never; `--version` looks nothing up). Write the exact output and exit code to the ledger; the missing-Perl status message in the spec stays as written unless the probe shows something misleading.
- [ ] **Step 2: Write the failing tests**

```python
def test_perl_is_required(monkeypatch):
    monkeypatch.setattr(env, "find_tool", lambda n, e: None if n == "perl" else f"C:/x/{n}.exe")
    with pytest.raises(TexNotFound) as e:
        require_tex()
    assert e.value.detail == {"missing": ["perl"]}

def test_version_is_first_nonempty_line(monkeypatch): ...  # run_tool output "\nThis is perl 5, version 40\n" → "This is perl 5, version 40"

def test_status_cached_and_refreshed(client, monkeypatch):
    calls = []
    monkeypatch.setattr(routes_builds, "tex_status", lambda b=None: calls.append(1) or FAKE_STATUS)
    client.get("/api/v1/tex/status"); client.get("/api/v1/tex/status")
    assert len(calls) == 1
    client.get("/api/v1/tex/status?refresh=true")
    assert len(calls) == 2

def test_startup_check_publishes_event(paths, monkeypatch): ...  # check_tex_on_start=True with tex_status patched; WS receives "tex.status"
```

- [ ] **Step 3: Run to verify failure** → FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run** the new tests and `.venv\Scripts\python -m pytest -q tests/backend/test_tex_env.py tests/backend/test_build_real.py` (real MiKTeX, Perl present) → PASS.
- [ ] **Step 6: Commit** `feat: check the toolchain at startup, require Perl, cache /tex/status`.

---

### Task 6: Drafts index, orphan adoption and the restore check

**Files:**
- Create: `backend/studio/files/restore.py`
- Modify: `backend/studio/files/drafts.py`, `backend/studio/projects/registry.py` (`_register`), `backend/studio/api/routes_files.py`, `backend/studio/api/routes_app.py`
- Test: `tests/backend/test_drafts.py`, `tests/backend/test_restore.py`, `tests/backend/test_routes_files.py`

**Interfaces:**
- `drafts.py`:
  - `record_project(paths, project_id: str, project_path: str, name: str) -> None` — writes `drafts/<id>/project.info` (JSON `{"project_id", "path", "name"}`) atomically, only when content differs. The `.info` name keeps it out of `list_drafts`'s `*.json` glob.
  - `adopt_orphan_drafts(conn, paths, project_id: str, folder: Path) -> int` — for each `drafts/<other>/project.info` whose `<other>` isn't in `projects` and whose `path` matches `folder` (normcase, resolved), move its draft files into `drafts/<project_id>/` (an existing file there wins; the orphan's copy is kept as `<name>.orphan.json`), rewrite `project.info`, remove the empty orphan folder; returns drafts moved.
  - `all_drafts(conn, paths) -> list[DraftSummary]` with `DraftSummary(project_id, project_name, project_path, known: bool, path, saved_at)`; unknown projects take name and path from `project.info`.
- `put_draft` calls `record_project` before `write_draft`. `_register` calls `adopt_orphan_drafts` after insert.
- `restore.py`: `check_drafts(paths, project_id: str, project_root: Path | None) -> list[DraftCheck]`, `DraftCheck(path, action, content, base_hash, disk_hash, encoding, eol, saved_at)`, action in `"restore" | "drop" | "conflict" | "file_deleted" | "folder_missing"`:

| Condition | action |
|---|---|
| `project_root` None or not a dir | `folder_missing` (nothing cleared) |
| draft encoded (`textcodec.encode` with its encoding/eol) hashes to the disk hash | `drop` (draft cleared) |
| disk hash == `base_hash` (including both None) | `restore` |
| file missing, `base_hash` not None | `file_deleted` |
| otherwise (including `Unencodable`) | `conflict` |

- Routes: `POST /api/v1/projects/{id}/drafts/check` (not the live guard; `project_root` None when missing) → list; `GET /api/v1/drafts` → all drafts.

- [ ] **Step 1: Write the failing tests**

```python
def test_check_restores_when_disk_unchanged(paths, project): ...        # base_hash = hash(main.tex) → "restore"
def test_check_drops_draft_equal_to_disk(paths, project):
    data = (project / "main.tex").read_bytes()
    write_draft(paths, "p1", Draft("main.tex", data.decode(), "stale", "utf-8", "lf", NOW))
    [c] = check_drafts(paths, "p1", project)
    assert c.action == "drop"
    assert list_drafts(paths, "p1") == []
def test_check_conflict_when_changed_elsewhere(paths, project): ...     # base = old hash, disk edited, draft different → "conflict"
def test_check_file_deleted(paths, project): ...                       # base set, file removed → "file_deleted"
def test_check_folder_missing_keeps_drafts(paths): ...                 # project_root None → "folder_missing", drafts still listed
def test_project_info_not_listed_as_draft(paths): ...
def test_orphan_drafts_adopted_on_reopen(conn, paths, tmp_path):
    folder = tmp_path / "proj"; folder.mkdir(); (folder / "main.tex").write_text("x")
    record_project(paths, "dead", str(folder.resolve()), "proj")
    write_draft(paths, "dead", Draft("main.tex", "unsaved", None, "utf-8", "lf", NOW))
    p = open_project(conn, paths, folder)
    assert [d.content for d in list_drafts(paths, p.id)] == ["unsaved"]
    assert not (paths.drafts / "dead").exists()
def test_all_drafts_lists_orphans_as_unknown(conn, paths, tmp_path): ...
```

- [ ] **Step 2: Run to verify failure** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new tests and the fast set → PASS.
- [ ] **Step 5: Commit** `feat: draft restore check, project marker and orphan adoption`.

---

### Task 7: Session record and file history view/restore

**Files:**
- Create: `backend/studio/session.py`
- Modify: `backend/studio/files/history.py`, `backend/studio/api/routes_app.py`, `backend/studio/api/routes_files.py`
- Test: `tests/backend/test_session.py`, `tests/backend/test_history.py`, `tests/backend/test_routes_files.py`

**Interfaces:**
- `session.py`: pydantic models `TabState(path: str, line: int ≥ 1, column: int ≥ 1, scroll_top: float ≥ 0)`, `WindowState(project_id: str, tabs: list[TabState] (≤ 100), active_tab: str | None)`, `Session(windows: list[WindowState] (≤ 20))`; `load_session(paths) -> Session | None` (missing → None; unparsable or invalid → renamed `session.json.damaged-<ts>`, logged, None); `save_session(paths, s: Session) -> None` (atomic).
- Routes: `GET /api/v1/session` → `{"session": Session | null}`; `PUT /api/v1/session` → 204; body over `SESSION_MAX_BYTES = 1048576` → 413 `file_too_large`.
- `history.py`: `list_entries(conn, project_id, rel_path) -> list[HistoryEntry]` newest first, `HistoryEntry(id, rel_path, size, created_at, reason)`; `read_entry(conn, paths, project_id, entry_id) -> tuple[HistoryEntry, bytes]` (NotFound when row or blob is missing).
- Routes: `GET /api/v1/projects/{id}/history?path=` → list; `GET /api/v1/projects/{id}/history/{entry_id}` → `{"content", "encoding", "eol", "warnings", "created_at"}` (decoded with `textcodec.decode`; binary → 415 `not_text`); `POST /api/v1/projects/{id}/history/{entry_id}/restore` body `{"base_hash": str | null}` → `SaveOut`, implemented with `save_text` using the entry's decoded content, encoding and eol, so the current version goes to history first and a conflict is detected.

- [ ] **Step 1: Write the failing tests**

```python
def test_session_round_trip(paths):
    s = Session(windows=[WindowState(project_id="p", tabs=[TabState(path="main.tex", line=3, column=1, scroll_top=0)], active_tab="main.tex")])
    save_session(paths, s); assert load_session(paths) == s
def test_damaged_session_is_set_aside(paths):
    paths.session_file.write_text("{bad"); assert load_session(paths) is None
    assert list(paths.data.glob("session.json.damaged-*"))
def test_session_put_too_large_is_413(client): ...
def test_history_restore_round_trip(client, opened_project): ...
    # save v1 → save v2 → list shows v1 entry → restore it with base_hash=hash(v2) → file is v1, and v2 is now in history
def test_history_restore_conflict_when_file_changed(client, opened_project): ...  # wrong base_hash → 409 conflict, file unchanged
def test_history_entry_with_missing_blob_is_404(conn, paths): ...
```

- [ ] **Step 2: Run to verify failure** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new tests and the fast set → PASS.
- [ ] **Step 5: Commit** `feat: session record and file history view and restore`.

---

### Task 8: Project rules: nesting, no-tex check, relink trust, Article starter, default folder

**Files:**
- Modify: `backend/studio/projects/registry.py`, `backend/studio/api/routes_projects.py`, `backend/studio/errors.py`
- Test: `tests/backend/test_registry.py`, `tests/backend/test_routes_projects.py`

**Interfaces:**
- `_check_folder_allowed(conn, paths, folder, exclude_id: str | None = None)` also refuses overlap (either direction) with any registered project other than `exclude_id`: `ProjectPathNotAllowed` with detail `{"path", "reason": "overlaps_project", "project_id"}`. Re-opening the exact same folder still returns the existing project (checked before this rule).
- `open_project(conn, paths, folder, confirm_no_tex: bool = False)`: if `analysis.roots._tex_files(folder)` is empty and not confirmed → `NoTexFiles` (new, code `no_tex_files`, 409). `OpenBody` gains `confirm_no_tex: bool = False`.
- `relink_project(..., same_project: bool = False)`: keeps the current trust when True. `RelinkBody` gains `same_project: bool = False`.
- `create_project` skeleton literal becomes `"blank" | "default" | "article"`; if `parent` doesn't exist **and** equals the resolved `general.default_project_dir` setting, it is created (`mkdir(parents=True)`); any other missing parent stays `NotFound`.
- Article starter, exact bytes (LF line endings), files `main.tex`, `references.bib`, folder `figures\`:

```latex
\documentclass[11pt]{article}
\usepackage{graphicx}
\graphicspath{{figures/}}

\title{Title}
\author{Author}
\date{\today}

\begin{document}
\maketitle

\section{Introduction}
Text with a citation~\cite{example}.

\bibliographystyle{plain}
\bibliography{references}
\end{document}
```

```bibtex
@book{example,
  author    = {A. Author},
  title     = {An Example Book},
  publisher = {Publisher},
  year      = {2026}
}
```

- [ ] **Step 1: Write the failing tests**

```python
def test_open_refuses_folder_inside_a_project(conn, paths, tmp_path): ...     # open A, then A/sub → reason overlaps_project
def test_open_refuses_folder_containing_a_project(conn, paths, tmp_path): ... # open A/sub, then A → refused
def test_reopen_same_folder_still_returns_project(conn, paths, tmp_path): ...
def test_open_without_tex_needs_confirmation(conn, paths, tmp_path):
    (tmp_path / "docs").mkdir()
    with pytest.raises(NoTexFiles):
        open_project(conn, paths, tmp_path / "docs")
    assert open_project(conn, paths, tmp_path / "docs", confirm_no_tex=True).trust == "restricted"
def test_relink_same_project_keeps_trust(conn, paths, tmp_path): ...
def test_article_starter_files(conn, paths, tmp_path):
    p = create_project(conn, paths, tmp_path, "Paper", "article")
    assert (Path(p.path) / "figures").is_dir()
    assert b"\\bibliography{references}" in (Path(p.path) / "main.tex").read_bytes()
    assert p.default_root == "main.tex"
def test_default_project_dir_created_on_first_use(conn, paths, tmp_path): ...  # setting → tmp/LaTeX (absent) → created
def test_other_missing_parent_is_not_found(conn, paths, tmp_path): ...
```

- [ ] **Step 2: Run to verify failure** → FAIL.
- [ ] **Step 3: Implement.** Existing tests that open two overlapping folders must be updated deliberately; list each such change in the report.
- [ ] **Step 4: Run** the fast set → PASS.
- [ ] **Step 5: Commit** `feat: refuse nested projects, confirm folders without .tex, Article starter`.

---

### Task 9: Rename, duplicate and delete projects

**Files:**
- Modify: `backend/studio/projects/registry.py`, `backend/studio/api/routes_projects.py`
- Test: `tests/backend/test_project_ops.py`, `tests/backend/test_routes_projects.py`

**Interfaces:**
- `rename_project(conn, paths, project_id: str, new_name: str) -> Project`:
  1. `validate_name`; the target folder `parent / new_name` must not exist (a case-only change of the same folder is allowed) and must pass `_check_folder_allowed(..., exclude_id=project_id)`;
  2. rename the output folder `<output_root>/<old slug>` → `<output_root>/<new slug>` (`make_slug`, own slug excluded from `taken`) if it exists; `PermissionError` → `FileLocked` with detail `{"reason": "output_locked"}` and **nothing changes**;
  3. rename the project folder; on failure, revert step 2 and raise `FileLocked` (`{"reason": "folder_locked"}`);
  4. one transaction updates `path`, `name`, `output_slug`;
  5. `record_project` refreshes `project.info` if the drafts folder exists.
- Route `POST /api/v1/projects/{id}/rename` body `{"name": str}` runs inside `builds.run_if_no_build(id, ...)` (existing; a running or queued build → 409 `conflict`), stops the watcher before and re-ensures it after.
- `duplicate_project(conn, paths, project_id: str) -> Project`: target `<name> copy`, then `<name> copy 2`, `copy 3`…; `shutil.copytree(src, dst, symlinks=True, ignore=<skip junctions>)`; on failure the partial copy goes to the Recycle Bin and the error is re-raised; registers the copy with the source's trust, default root, and project-scope settings copied; no history, no drafts. Route `POST /api/v1/projects/{id}/duplicate` → 201 `ProjectOut`.
- `project_stats(project_root: Path) -> dict` → `{"file_count": int, "total_bytes": int}` (links not followed). Route `GET /api/v1/projects/{id}/stats`.
- `DELETE /api/v1/projects/{id}?mode=delete&discard_drafts=false`: drafts present and not discarded → 409 `has_drafts`; Recycle Bin unavailable for the folder's drive → 409 `trash_unavailable` before anything changes; then `builds.forget_project`, send the output folder (if any) to the Recycle Bin (failure → `TrashFailed`, nothing else changed), then the project folder (failure → `TrashFailed`; the project stays registered), then `forget_project`. `mode=forget` is unchanged.

- [ ] **Step 1: Write the failing tests**

```python
def test_rename_moves_folder_output_and_keeps_drafts(conn, paths, tmp_path): ...
    # project "Old" with output folder and a draft → rename "New": folder New exists, Old gone,
    # output <root>/New exists, project.name == "New", list_drafts unchanged, project.info path updated
def test_rename_refused_when_output_locked_changes_nothing(conn, paths, tmp_path, share_lock):
    # output/Old/main.pdf held open with share mode 0 → FileLocked reason output_locked;
    # project folder still "Old", db row unchanged
def test_rename_to_existing_folder_is_target_exists(conn, paths, tmp_path): ...
def test_rename_case_only(conn, paths, tmp_path): ...                # "paper" → "Paper"
def test_rename_during_build_is_409(client, ...): ...                 # run_if_no_build busy → 409 conflict
def test_duplicate_names_and_contents(conn, paths, tmp_path): ...     # "CV copy", then "CV copy 2"; files equal; new id; same trust
@pytest.mark.recycle_bin
def test_delete_sends_folder_and_output_to_recycle_bin(client, ...): ...
def test_delete_refused_with_drafts(client, ...): ...                  # 409 has_drafts, folder untouched
def test_delete_refused_on_drive_without_recycle_bin(client, monkeypatch, ...): ...  # _drive_type patched → 409, nothing changed
```

- [ ] **Step 2: Run to verify failure** → FAIL.
- [ ] **Step 3: Implement.** Tests other than the `recycle_bin`-marked one patch `send2trash` (record calls; never touch the real bin).
- [ ] **Step 4: Run** the fast set, then once with `--run-recycle-bin` for `test_delete_sends_folder_and_output_to_recycle_bin` only → PASS. Report what it left in the Recycle Bin (a temporary test folder).
- [ ] **Step 5: Commit** `feat: rename, duplicate and delete projects`.

---

### Task 10: Windows folder dialog

**Files:**
- Create: `backend/studio/dialogs/__init__.py`, `backend/studio/dialogs/folder_picker.py`
- Modify: `backend/studio/api/routes_app.py`, `backend/studio/errors.py`
- Test: `tests/backend/test_dialogs.py`

**Interfaces:**
- `folder_picker.py` (`python -m studio.dialogs.folder_picker --title T [--initial DIR]`): hidden Tk root with `attributes("-topmost", True)`, `filedialog.askdirectory(parent=root, title=T, initialdir=DIR, mustexist=True)`, prints one JSON line `{"path": <Windows-style path> | null}` via `format_result(selected: str) -> str` (empty string or `()` → null; `/` → `\`).
- `pick_folder(initial: str | None, title: str) -> str | None` runs that program with `sys.executable`, `PYTHONPATH` set to the `backend` folder, no timeout; only one at a time (module lock, non-blocking) → `DialogBusy` (new, code `dialog_busy`, 409); a non-zero exit or unparsable output → `FileOperationFailed`.
- Route `POST /api/v1/dialog/folder` body `{"initial": str | null, "title": str = "Choose a folder"}` → `{"path": str | null}`; a plain `def` route (thread pool), so the event loop never blocks.

- [ ] **Step 1: Write the failing tests**

```python
def test_format_result():
    assert json.loads(format_result("C:/Users/a/LaTeX")) == {"path": "C:\\Users\\a\\LaTeX"}
    assert json.loads(format_result("")) == {"path": None}

def test_pick_folder_parses_child_output(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: CompletedProcess(a, 0, '{"path": "C:\\\\x"}\n', ""))
    assert pick_folder(None, "t") == "C:\\x"

def test_second_dialog_is_busy(client, monkeypatch): ...   # hold dialogs._lock → 409 dialog_busy
def test_route_returns_null_on_cancel(client, monkeypatch): ...
```

- [ ] **Step 2: Run to verify failure** → FAIL.
- [ ] **Step 3: Implement.** No test starts the real child program. Whether the dialog appears in front of the Edge window is checked by you in Plan 5.
- [ ] **Step 4: Run** the new tests → PASS.
- [ ] **Step 5: Commit** `feat: native folder dialog through a child process`.

---

### Task 11: Adding files with clash handling

**Files:**
- Create: `backend/studio/files/upload.py`
- Modify: `backend/studio/api/routes_files.py`
- Test: `tests/backend/test_upload.py`

**Interfaces:**
- `write_upload(conn, paths, project_id: str, project_root: Path, rel_path: str, source: BinaryIO, on_clash: Literal["ask", "replace", "keep_both", "skip"]) -> UploadResult`, `UploadResult(path: str, outcome: Literal["written", "replaced", "skipped"])`. Constant `MAX_UPLOAD_BYTES = 512 * 1024 * 1024`.
  - Path through `resolve_in_project` and the final name through `validate_name`; parent missing → `NotFound`; target is a folder → `TargetExists`.
  - Copy `source` to `.<uuid>.studio-tmp` in the target folder (flush + fsync), counting bytes; over the limit → remove the temp file, `FileTooLarge`.
  - Target exists: `ask` → `TargetExists` (detail `{"path"}`), nothing written; `skip` → `skipped`; `keep_both` → first free `stem (n).ext`, n = 2, 3, …; `replace` → if `classify(target) == "source"`, record the old bytes with `history.record(..., reason="before_upload")`; otherwise send the old file to the Recycle Bin (unavailable → `TrashUnavailable`, nothing changed); then `os.replace` via the existing retry (`FileLocked` on a lock, temp removed, original intact).
- Route `PUT /api/v1/projects/{id}/upload?path=&on_clash=ask` with the raw request body (`application/octet-stream`): stream `request.stream()` into a `tempfile.SpooledTemporaryFile(max_size=8 MiB)`, stopping at the limit, then call `write_upload` in the thread pool → `{"path", "outcome"}`, status 201 for written or replaced, 200 for skipped.

- [ ] **Step 1: Write the failing tests**

```python
def test_upload_new_file(client, opened_project): ...                      # PUT figures/a.png → 201, bytes equal
def test_clash_ask_is_409_and_untouched(...): ...
def test_clash_keep_both_names(...): ...                                    # a.png exists → "a (2).png", then "a (3).png"
def test_replace_text_goes_to_history(...): ...                             # refs.bib replaced; history has old content
def test_replace_binary_goes_to_recycle_bin(..., monkeypatch): ...          # send2trash patched, called with old path
def test_replace_locked_target_keeps_original(..., share_lock): ...         # 423 file_locked; original bytes intact; no *.studio-tmp left
def test_upload_too_large(monkeypatch, ...): ...                            # MAX_UPLOAD_BYTES patched to 10 → 413; no temp file left
def test_upload_outside_project_refused(...): ...                           # path ../x → 400 path_outside_project
```

- [ ] **Step 2: Run to verify failure** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new tests and the fast set → PASS.
- [ ] **Step 5: Commit** `feat: import files into a project with Replace, Keep both or Skip`.

---

### Task 12: `% !TEX` comments and save-all

**Files:**
- Create: `backend/studio/analysis/magic.py`
- Modify: `backend/studio/analysis/roots.py`, `backend/studio/build/manager.py` (`request_build`), `backend/studio/files/save.py`, `backend/studio/api/routes_files.py`
- Test: `tests/backend/test_magic.py`, `tests/backend/test_roots.py`, `tests/backend/test_build_manager.py`, `tests/backend/test_save.py`

**Interfaces:**
- `magic.py`: `MAGIC_LINES = 20`; `read_magic(text: str) -> Magic`, `Magic(root: str | None, program: str | None)`; pattern per line, case-insensitive: `^\s*%\s*!\s*TeX\s+(?:TS-)?(root|program)\s*=\s*(.*?)\s*$`, first 20 lines only, first match of each key wins; `program` lower-cased and kept only if in `{"pdflatex", "xelatex", "lualatex"}`.
- `detect_roots`: a file whose magic root resolves (relative to the file's folder, `.tex` appended if missing, normalised) to a different `.tex` file in the project is not a candidate; that target gets `+200` and reason `named_by_magic_root`.
- `request_build`: engine precedence is request engine > project-level `compile.default_engine` (source `project`) > the root file's `% !TEX program` > global/default.
- `save.py`: `save_all(conn, paths, project_id, project_root, items: list[SaveItem]) -> SaveAllResult`, `SaveItem(path, content, base_hash, encoding, eol)`, `SaveAllResult(saved: list[SavedFile], conflict: ConflictInfo | None)`, `SavedFile(path, hash, history_id)`, `ConflictInfo(path, disk_hash)`. It first checks every `base_hash` against disk; any mismatch → returns `saved=[]` with that conflict and writes nothing. It then calls `save_text` in order; a `Conflict` mid-way stops and returns what was saved plus the conflict. Other errors propagate.
- Route `POST /api/v1/projects/{id}/files/save-all` body `{"files": [SaveBody]}` (at most 200, else 422) → 200 with the result.

- [ ] **Step 1: Write the failing tests**

```python
def test_read_magic():
    m = read_magic("% !TEX root = ../report.tex\n%!TeX TS-program = XeLaTeX\n")
    assert m == Magic(root="../report.tex", program="xelatex")
def test_magic_after_line_20_ignored(): ...
def test_unknown_program_ignored(): ...                           # "% !TEX program = context" → None
def test_child_with_magic_root_not_a_candidate(tmp_path): ...     # chapters/one.tex has \documentclass and magic root ../report.tex
def test_magic_program_beats_global_not_project(...): ...         # global pdflatex + magic xelatex → xelatex; project setting lualatex → lualatex
def test_save_all_writes_nothing_on_precheck_conflict(conn, paths, project): ...
def test_save_all_saves_in_order(conn, paths, project): ...
```

- [ ] **Step 2: Run to verify failure** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new tests and the fast set → PASS.
- [ ] **Step 5: Commit** `feat: honour % !TEX root and program, save all before compile`.

---

### Task 13: End-to-end recovery flow, full suite and status

**Files:**
- Modify: `tests/backend/test_flow.py`, `docs/superpowers/project-status.md`
- Test: `tests/backend/test_flow.py`

**Interfaces:**
- Consumes everything above through the real HTTP API of `python -m studio --root <tmp>/app --data-dir <tmp>/data` (never `--open`).

- [ ] **Step 1: Write the failing test `test_crash_and_restore_flow`**

The test runs the full sequence against real server processes:
1. Start the server. Its startup backup is taken before any project exists. Open a project (`main.tex`), PUT a draft `"unsaved edit"` with the file's hash as `base_hash`, and PUT a session with one tab.
2. **Hard-kill** the server (`stop_server`).
3. Overwrite `app.db` with garbage bytes.
4. Start again. Then check:
   - `GET /app/status` has `previous_exit == "unclean"` and a notice `database_restored`;
   - `GET /session` returns the tab.
5. The restored backup predates the project, so it's unknown. Check:
   - `GET /drafts` lists the draft with `known == false` and the project's folder path;
   - re-opening the folder adopts it;
   - `POST /projects/{new id}/drafts/check` returns one item with action `restore` and content `"unsaved edit"`.

   This proves the design's damaged-database safeguard.
6. `POST /app/quit`. The process exits by itself within 20 s.
7. Start again: `previous_exit == "clean"`.

- [ ] **Step 2: Run it** — `.venv\Scripts\python -m pytest -q tests/backend/test_flow.py::test_crash_and_restore_flow` → PASS (all pieces exist). If it fails, fix the owning task's code and say so in the report.
- [ ] **Step 3: Run the full suite** — `.venv\Scripts\python -m pytest -q` → all pass (report counts and duration).
- [ ] **Step 4: Update `docs/superpowers/project-status.md`** for Plan 3. Cover:
  - the new app data location;
  - the start and setup scripts;
  - the new endpoints;
  - the renumbered roadmap (Plan 4 interface, Plan 5 integration);
  - the Perl probe result;
  - the open manual check that the folder dialog appears in front of the window.
- [ ] **Step 5: Commit** `test: end-to-end crash and restore flow; update project status`.
