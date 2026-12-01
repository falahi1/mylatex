# Plan 2: Build and Diagnostics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Compile a project with any engine and bibliography tool through the existing API, with safe process control, output in `Compiled PDFs`, and errors traced to source lines.

**Architecture:** A single `BuildManager` runs one build at a time on a worker thread, starting latexmk inside a Windows Job Object. Pure parsers turn logs into structured problems, and the result is judged from those problems, not the exit code. Every TeX invocation goes through one module that disables MiKTeX's installer.

**Tech Stack:** Python 3.14, the Plan 1 stack, `ctypes` for Job Objects, MiKTeX 25.3, latexmk 4.86a, Biber 2.20. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-11-01-local-latex-studio-design.md`. Sections C.4, C.6, C.8, F.1, F.2, F.3, F.5 and D.6 bind this plan. Current state and machine facts are in `docs/superpowers/project-status.md`.

## Before execution: needs your approval

1. Commit the docs to `main`, so the worktree starts from them:

```bash
git add docs/superpowers
```

```bash
git commit -m "docs: add Plan 2, project status and Plan 1 ledger"
```

2. Task 2 Step 6 installs one real package (`natbib`) through the planned flow, once, to close spec item U5. Your approval is needed. If you decline, that step is skipped and the Install button stays unverified.

## Global Constraints

- Run all commands from the worktree root, in PowerShell, using `.venv\Scripts\python`. Never run tests or TeX from Git Bash.
- No new dependencies. Pins in `pyproject.toml` stay as they are.
- Every commit message ends with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Every TeX process goes through `studio.tex.invoke`**, except the compile itself: `studio.build.command` builds the latexmk command and `studio.build.jobobject` starts it in a Job Object. No other module builds a TeX command or calls `subprocess` for one.
- **The MiKTeX installer is off for every process**, except `install_for_file` and `refresh_package_database`. Never set `BIBINPUTS`, and never change MiKTeX's global settings.
- A compile never writes to a project folder. Tests prove it by hashing the source tree before and after.
- Tests touch only pytest's `tmp_path`. No real LaTeX folder, `Compiled PDFs\` or `data\` in the app folder.
- Tests that install packages carry the `miktex_install` marker and are excluded by default.
- Test fixtures use only packages already installed: `article`, `report`, `graphicx`, `biblatex`, `fontspec`, `logreq`. A missing package fails the test with no install.
- All API errors have the JSON body `{"code": str, "message": str, "detail": object | null}`.
- Timestamps are ISO 8601 UTC strings. Service functions that write to SQLite commit before returning; `connect` is in autocommit mode, so multi-statement writes use explicit `BEGIN IMMEDIATE`.
- Write source files as UTF-8 without a BOM.
- Run git as plain, separate commands from the worktree. Add files by explicit path.

## Review Focus

Most likely first. Each has a pinned test in the task named.

1. The PDF is open in Acrobat or another reader: the build reports `main.pdf` is locked with a retry, and the preview keeps the last good PDF (Task 10).
2. A root file with a space in its name, such as `my report.tex`: it builds, or gives a clear error, and never a confusing failure (Task 10).
3. Pressing Compile twice quickly: the first build is cancelled, no process is left behind, and the result reflects the newest request (Task 8).
4. MiKTeX isn't installed or isn't on PATH: `/tex/status` reports it, a build request gets `tex_not_found`, and nothing crashes (Tasks 2, 9).
5. A supplied `bibliography.bbl`, or `main.bbl` with no `.bib`: it's never overwritten, and citations still resolve (Task 10).

---

## File structure

```
backend/studio/db/migrations/0002_builds.sql   builds and problems tables
backend/studio/config.py                       Modify: add previews path
backend/studio/errors.py                       Modify: new error classes
backend/studio/tex/invoke.py                   The one place TeX argv and environments are built
backend/studio/tex/env.py                      Tool detection, status, package database, install
backend/studio/build/jobobject.py              Windows Job Object wrapper
backend/studio/build/command.py                Compile command per engine and trust level
backend/studio/build/outputs.py                Output folder rules, marker, clean, path limits
backend/studio/build/runner.py                 Run one process: streaming, timeout, cancel, memory
backend/studio/build/store.py                  builds and problems rows
backend/studio/build/manager.py                Queue, lifecycle, events, previews
backend/studio/diagnostics/problems.py         Problem dataclass and categories
backend/studio/diagnostics/logparser.py        .log parsing
backend/studio/diagnostics/blg.py              .blg parsing, BibTeX and Biber
backend/studio/diagnostics/result.py           Result classification
backend/studio/api/routes_builds.py            Build and TeX routes
tests/backend/fixtures/logs/                   Golden corpus: real logs and expected problems
```

Spec updates already written while planning: `-f` in the standard command; `TEXINPUTS` for roots in subfolders; closed items U3 and U6, and long paths in U7; build request and install body in F.2.

Decisions this plan pins [A]:

| Decision | Value |
|---|---|
| Path limits | Working folder 250 characters, output folder 200 |
| Build concurrency | One at a time across all projects |
| Install allowlist | `.sty .cls .def .bst .bbx .cbx .dbx .lbx .fd .ldf .clo .lua` |
| Install and refresh timeout | 300 s |
| Font-cache timeout | 900 s, once luaotfload's "can take several minutes" line appears |
| Output event batching | 100 ms |
| Log parse cap | First 20 MiB |
| Stored problems per build | 2,000 |
| Retention | 50 builds per project, 5 preview PDFs |
| Build request root | A relative path, not a `root_files` ID |
| `build_profiles` table | Waits for Phase 2 |

---

### Task 1: Migration, paths and errors

**Files:**
- Create: `backend/studio/db/migrations/0002_builds.sql`
- Modify: `backend/studio/config.py`, `backend/studio/errors.py`, `pyproject.toml`
- Test: `tests/backend/test_db.py`

**Interfaces:**
- Consumes: `migrate`, `AppPaths`.
- Produces:
  - `AppPaths.previews: Path` (`data / "previews"`), created by `ensure_dirs`.
  - New errors, as `name (status, code)`: `NoRootFile (400, no_root_file)`, `PathTooLong (400, path_too_long)`, `InvalidEngine (400, invalid_engine)`, `TexNotFound (503, tex_not_found)`, `OutputNotOwned (409, output_not_owned)`, `BuildNotFound (404, build_not_found)`, `NoPdf (404, no_pdf)`, `PackageInstallFailed (502, package_install_failed)`, `PackageFileNotAllowed (400, package_file_not_allowed)`.

Schema, per spec F.1 with the plan's decisions: `builds(id TEXT PK, project_id TEXT NOT NULL REFERENCES projects ON DELETE CASCADE, root TEXT NOT NULL, engine TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('queued','preparing','running','parsing','succeeded','succeeded_with_warnings','failed','cancelled','timed_out')), failure_code TEXT, exit_code INTEGER, created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT, pdf_preview_path TEXT, error_count INTEGER NOT NULL DEFAULT 0, warning_count INTEGER NOT NULL DEFAULT 0)`, and `problems(id INTEGER PK AUTOINCREMENT, build_id TEXT NOT NULL REFERENCES builds ON DELETE CASCADE, severity TEXT NOT NULL CHECK(severity IN ('error','warning','info')), category TEXT NOT NULL, file TEXT, line INTEGER, message TEXT NOT NULL, raw_excerpt TEXT NOT NULL DEFAULT '', detail_json TEXT)`. Indexes: `builds(project_id, created_at)`, `problems(build_id)`.

`pyproject.toml`: add markers `tex: runs real MiKTeX` and `miktex_install: installs a real package`, and extend `addopts` to `-m 'not recycle_bin and not miktex_install'`.

- [ ] **Step 1: Create the environment**

Run: `python -m venv .venv`, then `.venv\Scripts\python -m pip install fastapi==0.162.0 uvicorn==0.54.0 websockets==17.4 watchfiles==1.3.0 Send2Trash==2.1.0 pytest==9.2.0 httpx==0.28.1`
Then: `.venv\Scripts\python -m pytest -q`
Expected: 317 passed, 1 deselected.

- [ ] **Step 2: Write the failing tests**

```python
def test_migration_2_adds_build_tables(conn):
    assert conn.execute("pragma user_version").fetchone()[0] == 2
    names = {r["name"] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert {"builds", "problems"} <= names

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
```

Update `test_migrate_fresh_creates_tables` and `test_migrate_is_idempotent` from Plan 1 to expect version 2.

- [ ] **Step 3: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_db.py -v`
Expected: FAIL on `user_version`.

- [ ] **Step 4: Implement the migration, path and errors**

- [ ] **Step 5: Run the full suite**

Run: `.venv\Scripts\python -m pytest -q`
Expected: all pass.

- [ ] **Step 6: Commit** with message `feat: add build tables, previews path and build errors`.

---

### Task 2: TeX invocation and environment

**Files:**
- Create: `backend/studio/tex/__init__.py`, `backend/studio/tex/invoke.py`, `backend/studio/tex/env.py`
- Modify: `tests/backend/conftest.py`
- Test: `tests/backend/test_tex_invoke.py`, `tests/backend/test_tex_env.py`, `tests/backend/test_tex_guard.py`

**Interfaces:**
- Consumes: errors from Task 1.
- Produces:
  - In `invoke.py`: `clean_env(bin_dir: str | None = None, extra: dict[str, str] | None = None) -> dict[str, str]`; `kpsewhich_argv(file: str, enable_installer: bool = False) -> list[str]`; `run_tool(argv: list[str], timeout_s: float, env: dict[str, str]) -> ToolResult`, with `ToolResult` a dataclass of `returncode: int | None, output: str, timed_out: bool`.
  - In `env.py`: `ToolInfo` dataclass `path: str | None, version: str | None`. `TexStatus` dataclass `tools: dict[str, ToolInfo], package_db_ok: bool | None, ready: bool`. `tex_status(bin_dir: str | None = None) -> TexStatus`. `require_tex(bin_dir=None) -> None`, raising `TexNotFound`. `refresh_package_database(bin_dir=None) -> None`. `install_for_file(file: str, bin_dir=None) -> str`, returning the installed file's path.

`clean_env` copies `os.environ`, removes `MSYSTEM`, `MSYS`, `MSYS2_PATH_TYPE`, `MINGW_PREFIX`, `CHERE_INVOKING`, `TEXINPUTS`, `BIBINPUTS`, `BSTINPUTS`, prepends `bin_dir` to `PATH`, then applies `extra`. `run_tool` uses `stdin=DEVNULL`, merged stderr, `encoding="utf-8", errors="replace"`, `creationflags=CREATE_NO_WINDOW`, and on timeout kills with `taskkill /T /F`.

Tools checked: `latexmk pdflatex xelatex lualatex bibtex biber synctex kpsewhich miktex`. `ready` means `latexmk`, `pdflatex` and `kpsewhich` were found. Version is the first output line of `--version`, except `kpsewhich` and `miktex`, which aren't run for a version. `package_db_ok` is `False` if `miktex packages list` prints `package database files have not been installed` [T], `None` if `miktex` isn't found.

The test-suite guard is an autouse fixture in `conftest.py`, wrapping `subprocess.Popen`. For `argv[0]` stem in `pdflatex xelatex lualatex`, it fails the test unless `--disable-installer` is present. `bibtex` and `biber` are only ever started by latexmk, so a direct call fails too, unless the argument is `--version`. For `kpsewhich`, it requires `--miktex-disable-installer` unless the test has marker `miktex_install`. For `latexmk`, it requires `--disable-installer` inside the `-<engine>=` argument.

- [ ] **Step 1: Write the failing tests**

```python
# test_tex_invoke.py
def test_clean_env_strips_msys_and_search_paths(monkeypatch):
    for k in ("MSYSTEM", "TEXINPUTS", "BIBINPUTS"):
        monkeypatch.setenv(k, "x")
    env = clean_env()
    assert not {"MSYSTEM", "TEXINPUTS", "BIBINPUTS"} & set(env)

def test_clean_env_prepends_bin_dir_and_applies_extra():
    env = clean_env("C:\\tex\\bin", {"TEXINPUTS": "C:\\p;"})
    assert env["PATH"].startswith("C:\\tex\\bin;") and env["TEXINPUTS"] == "C:\\p;"

def test_kpsewhich_disables_installer_by_default():
    assert kpsewhich_argv("a.sty") == ["kpsewhich", "--miktex-disable-installer", "a.sty"]
    assert kpsewhich_argv("a.sty", enable_installer=True) == ["kpsewhich", "--miktex-enable-installer", "a.sty"]

def test_run_tool_captures_output_and_times_out():
    r = run_tool([sys.executable, "-c", "print('hi')"], 20, dict(os.environ))
    assert (r.returncode, r.output.strip(), r.timed_out) == (0, "hi", False)
    r = run_tool([sys.executable, "-c", "import time; time.sleep(30)"], 1, dict(os.environ))
    assert r.timed_out is True

# test_tex_env.py
@pytest.mark.tex
def test_status_on_this_machine():
    s = tex_status()
    assert s.ready and s.tools["latexmk"].version and s.tools["biber"].path

def test_status_when_nothing_is_installed(monkeypatch):
    monkeypatch.setattr("studio.tex.env.shutil.which", lambda name, path=None: None)
    s = tex_status()
    assert s.ready is False and s.package_db_ok is None and s.tools["latexmk"].path is None
    with pytest.raises(TexNotFound):
        require_tex()

def test_missing_package_database_is_reported(monkeypatch):
    monkeypatch.setattr("studio.tex.env.run_tool", lambda *a, **k: ToolResult(1, "Sorry, but: The package database files have not been installed.", False))
    assert tex_status().package_db_ok is False

@pytest.mark.parametrize("bad", ["../x.sty", "a b.sty", "x.tex", "x.exe", "references.bib", "", "a/b.sty", "x.sty;calc"])
def test_install_refuses_names_outside_the_allowlist(bad):
    with pytest.raises(PackageFileNotAllowed):
        install_for_file(bad)

def test_install_reports_failure_when_file_is_still_missing(monkeypatch):
    monkeypatch.setattr("studio.tex.env.run_tool", lambda *a, **k: ToolResult(1, "", False))
    with pytest.raises(PackageInstallFailed):
        install_for_file("nope.sty")

# test_tex_guard.py
def test_guard_refuses_an_engine_without_the_flag():
    with pytest.raises(AssertionError):
        subprocess.Popen(["pdflatex", "x.tex"])

def test_guard_refuses_kpsewhich_without_the_flag():
    with pytest.raises(AssertionError):
        subprocess.Popen(["kpsewhich", "natbib.sty"])

def test_no_other_module_starts_tex_directly():
    # Scans backend/studio with ast: subprocess use is allowed only in tex/invoke.py and build/jobobject.py.
    assert _modules_using_subprocess() <= {"tex/invoke.py", "build/jobobject.py"}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_tex_invoke.py tests\backend\test_tex_env.py tests\backend\test_tex_guard.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `invoke.py`, `env.py` and the guard**

`install_for_file` checks `^[A-Za-z0-9][A-Za-z0-9_-]*\.(sty|cls|def|bst|bbx|cbx|dbx|lbx|fd|ldf|clo|lua)$`, runs `kpsewhich_argv(file, enable_installer=True)` with a 300 s timeout, and raises `PackageInstallFailed` with `{"file": file}` unless the output's last line is an existing path. The allowlist matters: asking for a generic name is how MiKTeX silently supplied a wrong `References.bib` (spec Appendix). `refresh_package_database` runs `miktex packages update-package-database` with a 300 s timeout.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_tex_invoke.py tests\backend\test_tex_env.py tests\backend\test_tex_guard.py -v`
Expected: all PASS, with no MiKTeX dialog. Confirm by checking no window titled `Package Installation` exists afterwards.

- [ ] **Step 5: Commit** with message `feat: add guarded TeX invocation and environment status`.

- [ ] **Step 6: Verify the install flow once, only with the user's approval**

```python
@pytest.mark.miktex_install
def test_install_flow_installs_the_owning_package():
    path = install_for_file("natbib.sty")
    assert pathlib.Path(path).name == "natbib.sty"
    assert run_tool(kpsewhich_argv("natbib.sty"), 30, clean_env()).returncode == 0
```

Run: `.venv\Scripts\python -m pytest tests\backend\test_tex_env.py -m miktex_install -v`
Expected: PASS, no dialog appears, and MiKTeX's log shows only `natbib` installed. Record the result in spec item U5. If approval wasn't given, or it fails, record that, leave the test in place, and report it; a dialog appearing is a blocker to report.

---

### Task 3: Job Object

**Files:**
- Create: `backend/studio/build/__init__.py`, `backend/studio/build/jobobject.py`
- Test: `tests/backend/test_jobobject.py`

**Interfaces:**
- Consumes: nothing from the project.
- Produces: `JobProcess` with `start(argv: list[str], cwd: Path, env: dict[str, str], memory_mb: int) -> JobProcess` (classmethod); `stdout` (text stream); `pid: int`; `wait(timeout_s: float | None) -> int | None` returning the exit code or `None` on timeout; `kill_tree() -> None`; `peak_memory_bytes() -> int`; `memory_limit_hit() -> bool`; `close() -> None`. It's a context manager; closing kills anything left.

Start the process suspended, assign it to a job with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_JOB_MEMORY`, then resume with `NtResumeProcess` [T]. If assignment fails, kill the process and raise `OSError`, because an unassigned process could outlive its timeout. Declare `argtypes` and `restype` for every `ctypes` call, since handles are 64-bit. `CREATE_NO_WINDOW` as well as `CREATE_SUSPENDED`. `memory_limit_hit` is true when peak job memory reaches 95% of the limit [A].

- [ ] **Step 1: Write the failing tests**

```python
CHILD = "import subprocess,sys,time; p=subprocess.Popen([sys.executable,'-c','import time;print(flush=True);time.sleep(60)']); print(p.pid,flush=True); time.sleep(60)"

def _alive(pid):
    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    code = wintypes.DWORD()
    ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(h)
    return code.value == 259

def test_runs_and_returns_exit_code(tmp_path):
    with JobProcess.start([sys.executable, "-c", "print('hi'); raise SystemExit(3)"], tmp_path, dict(os.environ), 512) as p:
        assert p.stdout.read().strip() == "hi"
        assert p.wait(20) == 3

def test_wait_times_out(tmp_path):
    with JobProcess.start([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, dict(os.environ), 512) as p:
        assert p.wait(0.2) is None

def test_kill_tree_kills_grandchildren(tmp_path):
    with JobProcess.start([sys.executable, "-c", CHILD], tmp_path, dict(os.environ), 512) as p:
        grandchild = int(p.stdout.readline())
        assert _alive(grandchild)
        p.kill_tree()
        p.wait(10)
        time.sleep(0.5)
        assert not _alive(grandchild)

def test_close_kills_whatever_is_left(tmp_path):
    p = JobProcess.start([sys.executable, "-c", CHILD], tmp_path, dict(os.environ), 512)
    grandchild = int(p.stdout.readline())
    p.close()
    time.sleep(0.5)
    assert not _alive(grandchild)

def test_memory_limit_stops_allocation_and_is_reported(tmp_path):
    code = "b = bytearray(600*1024*1024); print('allocated', flush=True)"
    with JobProcess.start([sys.executable, "-c", code], tmp_path, dict(os.environ), 256) as p:
        assert "allocated" not in p.stdout.read()
        assert p.wait(30) != 0
        assert p.memory_limit_hit()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_jobobject.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `backend/studio/build/jobobject.py`**

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_jobobject.py -v`
Expected: all PASS. The memory test is the first real check of the memory cap, which the spec marks untested; report the result. If `memory_limit_hit` can't be made reliable, stop and report it.

- [ ] **Step 5: Commit** with message `feat: add Windows Job Object process wrapper`.

---

### Task 4: Compile command and output folders

**Files:**
- Create: `backend/studio/build/command.py`, `backend/studio/build/outputs.py`
- Test: `tests/backend/test_build_command.py`, `tests/backend/test_build_outputs.py`

**Interfaces:**
- Consumes: `clean_env`, `resolve_in_project`, `canonical_rel`, errors from Task 1.
- Produces:
  - `ENGINES = ("pdflatex", "xelatex", "lualatex")`.
  - `CompileCommand` dataclass: `argv: list[str], cwd: Path, env: dict[str, str], out_dir: Path, job_name: str`.
  - `build_command(project_root: Path, root_rel: str, engine: str, trust: str, out_dir: Path, bin_dir: str | None = None) -> CompileCommand`.
  - `output_dir_for(output_root: Path, slug: str, root_rel: str) -> Path`.
  - `prepare_output(out_dir: Path, engine: str) -> None`, `clean_output(out_dir: Path) -> None`, `check_path_limits(cwd: Path, out_dir: Path) -> None`.
  - `MARKER = ".studio-output"`.

Command per spec C.4:

| Part | Value |
|---|---|
| Common | `latexmk <engine flag> -f -g -synctex=1 -interaction=nonstopmode -file-line-error -outdir=<abs out_dir> <root file name>` |
| Engine flag | `-pdf`, `-xelatex`, `-lualatex` |
| Engine command | `-<engine>=<engine> --disable-installer <width> <shell> %O %S` |
| `<width>` | `--max-print-line=10000` for `pdflatex` and `xelatex`; nothing for `lualatex`, which rejects it [T] |
| `restricted` | adds `-norc`; `<shell>` is `--disable-write18` |
| `trusted` | no `-norc`; `--restrict-write18` |
| `trusted_shell` | no `-norc`; `--enable-write18` |
| `cwd` | the root file's folder |
| `TEXINPUTS` | `<project root>;` only when the root is in a subfolder [T] |

`output_dir_for` is `output_root / slug`, plus the root's folder for a root in a subfolder. `prepare_output` creates the folder, refuses with `OutputNotOwned` if it's non-empty with no marker, writes the marker, and if the engine differs from the one recorded in the marker, removes everything else in the folder (stale aux breaks builds) before recording the new engine. `clean_output` does the same removal, keeps the marker, and raises `OutputNotOwned` without a marker. `check_path_limits` raises `PathTooLong` for `cwd` over 250 or `out_dir` over 200 characters [T for the thresholds' region].

- [ ] **Step 1: Write the failing tests**

```python
def cmd(tmp_path, root="main.tex", engine="pdflatex", trust="restricted"):
    return build_command(tmp_path / "proj", root, engine, trust, tmp_path / "out")

def test_restricted_pdflatex_matches_the_spec(tmp_path):
    c = cmd(tmp_path)
    assert c.argv[:3] == ["latexmk", "-pdf", "-norc"] and "-f" in c.argv
    assert "-pdflatex=pdflatex --disable-installer --max-print-line=10000 --disable-write18 %O %S" in c.argv
    assert f"-outdir={tmp_path / 'out'}" in c.argv and c.argv[-1] == "main.tex"
    assert c.cwd == tmp_path / "proj" and "TEXINPUTS" not in c.env

def test_lualatex_has_no_width_flag(tmp_path):
    c = cmd(tmp_path, engine="lualatex")
    arg = next(a for a in c.argv if a.startswith("-lualatex="))
    assert "--max-print-line" not in arg and "--disable-installer" in arg

@pytest.mark.parametrize("trust,norc,shell", [("restricted", True, "--disable-write18"), ("trusted", False, "--restrict-write18"), ("trusted_shell", False, "--enable-write18")])
def test_trust_levels(tmp_path, trust, norc, shell):
    c = cmd(tmp_path, trust=trust)
    assert ("-norc" in c.argv) is norc and any(shell in a for a in c.argv)

def test_root_in_subfolder_runs_there_with_texinputs(tmp_path):
    c = cmd(tmp_path, root="src/main.tex")
    assert c.cwd == tmp_path / "proj" / "src" and c.argv[-1] == "main.tex"
    assert c.env["TEXINPUTS"] == f"{tmp_path / 'proj'};"

def test_bibinputs_is_never_set(tmp_path, monkeypatch):
    monkeypatch.setenv("BIBINPUTS", "x")
    assert "BIBINPUTS" not in cmd(tmp_path).env

def test_unknown_engine_and_escaping_root_refused(tmp_path):
    with pytest.raises(InvalidEngine):
        cmd(tmp_path, engine="tectonic")
    with pytest.raises(PathOutsideProject):
        cmd(tmp_path, root="../x.tex")

def test_output_dir_mirrors_subfolder_roots(tmp_path):
    assert output_dir_for(tmp_path, "CV", "main.tex") == tmp_path / "CV"
    assert output_dir_for(tmp_path, "CV", "a/main.tex") == tmp_path / "CV" / "a"

def test_prepare_refuses_a_folder_it_does_not_own(tmp_path):
    (tmp_path / "out").mkdir(); (tmp_path / "out" / "mine.txt").write_text("x")
    with pytest.raises(OutputNotOwned):
        prepare_output(tmp_path / "out", "pdflatex")
    assert (tmp_path / "out" / "mine.txt").exists()

def test_engine_change_clears_stale_files_only_on_change(tmp_path):
    o = tmp_path / "out"
    prepare_output(o, "pdflatex"); (o / "main.aux").write_text("x")
    prepare_output(o, "pdflatex")
    assert (o / "main.aux").exists()
    prepare_output(o, "xelatex")
    assert not (o / "main.aux").exists() and (o / MARKER).exists()

def test_clean_keeps_marker_and_refuses_unowned(tmp_path):
    o = tmp_path / "out"
    prepare_output(o, "pdflatex"); (o / "sub").mkdir(); (o / "sub" / "x").write_text("x")
    clean_output(o)
    assert [p.name for p in o.iterdir()] == [MARKER]
    u = tmp_path / "other"; u.mkdir(); (u / "x").write_text("x")
    with pytest.raises(OutputNotOwned):
        clean_output(u)
    assert (u / "x").exists()

def test_path_limits(tmp_path):
    check_path_limits(pathlib.Path("C:/" + "a" * 247), pathlib.Path("C:/" + "b" * 197))
    with pytest.raises(PathTooLong):
        check_path_limits(pathlib.Path("C:/" + "a" * 248), pathlib.Path("C:/x"))
    with pytest.raises(PathTooLong):
        check_path_limits(pathlib.Path("C:/x"), pathlib.Path("C:/" + "b" * 198))
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_build_command.py tests\backend\test_build_outputs.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `command.py` and `outputs.py`**

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_build_command.py tests\backend\test_build_outputs.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit** with message `feat: add compile command and output folder rules`.

---

### Task 5: Log parser and golden corpus

**Files:**
- Create: `backend/studio/diagnostics/__init__.py`, `backend/studio/diagnostics/problems.py`, `backend/studio/diagnostics/logparser.py`, `tests/backend/fixtures/logs/make_corpus.py`, `tests/backend/fixtures/logs/<case>.<engine>.log`, `tests/backend/fixtures/logs/<case>.expected.json`
- Test: `tests/backend/test_logparser.py`

**Interfaces:**
- Consumes: nothing; the parser is pure text in, data out.
- Produces:
  - `Problem` dataclass: `severity: Literal["error","warning","info"], category: str, file: str | None, line: int | None, message: str, raw_excerpt: str = ""`, with `detail: dict | None = None` for machine use (for example `{"file": "natbib.sty"}`).
  - `parse_log(text: str, engine: str, cwd_name: str = "") -> list[Problem]`.
  - Categories from the log: `latex_error`, `missing_package` (any file kind the install action accepts), `missing_file`, `undefined_reference`, `undefined_citation`, `locked_output`, `write_blocked` (MiKTeX refused an `\openout`; warning), `shell_escape_blocked` (`runsystem(...)...disabled`; warning, `detail.command`), `font`, `overfull`, `package_warning`, `latex_warning`, `fatal`. From the `.blg`: `bib_error`, `bib_warning`, `undefined_citation`, and `missing_package` for a missing `.bst`. From the manager: `missing_bib`, `missing_package` for a `.bst` found nowhere (both before the compile), `latexmkrc_not_run` (info, Restricted), `miktex_auto_install_on` (warning, when MiKTeX's auto-install setting is not Never), `log_unreadable`, `blg_unreadable`, `no_pdf`, `tool_exit`, and `locked_output` for a held output or log file.

Pipeline, per spec C.8: truncate at 20 MiB → rejoin lines wrapped at exactly 79 characters when `engine == "lualatex"` → track the file stack from parentheses, as LaTeX Workshop does → match patterns → de-duplicate on (category, file, line, message) → unknown `!` lines become `latex_error`, never dropped.

Pinned patterns, all observed [T]:

| Log text | Result |
|---|---|
| `main.tex:3: Undefined control sequence.` | error, `latex_error`, file and line from the prefix; message includes the macro from the following `l.3 \undefinedcmd` line |
| `` ! LaTeX Error: File `x.sty' not found. `` or the `file:line:` form | error, `missing_package`, `detail {"file": "x.sty"}`, for `.sty .cls`; `missing_file` otherwise |
| `` LaTeX Warning: Reference `nolabel' on page 1 undefined on input line 4. `` | warning, `undefined_reference`, file from the stack, line 4 |
| `` LaTeX Warning: Citation `nokey' on page 1 undefined on input line 4. `` | warning, `undefined_citation`, file from the stack, line 4 |
| `Overfull \hbox (159.00049pt too wide) detected at line 5` or `in paragraph at lines 5--6` | warning, `overfull`, first line number |
| `` main.tex:4: I can't write on file `main.pdf'. `` | error, `locked_output`, `detail {"file": "main.pdf"}` |
| `Package foo Warning: text` with `(foo)` continuation lines | warning, `package_warning`, joined text; `on input line N` gives the line |
| `LaTeX Font Warning:` | warning, `font` |
| `==> Fatal error occurred, no output PDF file produced!` | error, `fatal` |

Paths normalise to `/`, drop a leading `./`, and are relative to the root's folder as the log spells them. Files outside the project keep their absolute spelling, and the manager labels them.

`make_corpus.py` is a script that builds the fixture documents in a temp folder with real MiKTeX (through `build_command`, with the installer off), and writes each log with temp paths replaced by `<TMP>`. Cases: `clean`, `undefined_macro` (error in an `\include`d file under a deep folder, so wrapping occurs), `missing_package`, `refs_and_cites`, `overfull`, `package_warning` (a `\PackageWarning` with a continuation line), `nested_inputs` (an error in a third-level `\input`, and a parenthesis in body text), for all three engines. It also runs `bibtex_broken` and `biber_broken` once each with pdfLaTeX and saves their `.blg` files for Task 6. Hand-check each `expected.json` against the real source lines, and commit logs and expected lists.

- [ ] **Step 1: Write the corpus script, and generate logs**

Run: `.venv\Scripts\python tests\backend\fixtures\logs\make_corpus.py`
Expected: 21 `.log` files and 2 `.blg` files, no dialog.

- [ ] **Step 2: Write the expected lists by hand and the failing tests**

```python
CASES = sorted(FIXTURES.glob("*.log"))

@pytest.mark.parametrize("log", CASES, ids=lambda p: p.stem)
def test_golden_corpus(log):
    case, engine = log.stem.split(".")
    expected = json.loads((FIXTURES / f"{case}.expected.json").read_text(encoding="utf-8"))
    got = [{"severity": p.severity, "category": p.category, "file": p.file, "line": p.line}
           for p in parse_log(log.read_text(encoding="utf-8", errors="replace"), engine)]
    assert got == expected[engine]

def test_undefined_macro_names_the_macro():
    ps = parse_log("main.tex:3: Undefined control sequence.\nl.3 \\undefinedcmd\n", "pdflatex")
    assert ps[0].category == "latex_error" and ps[0].line == 3 and "\\undefinedcmd" in ps[0].message

def test_missing_package_carries_the_file():
    ps = parse_log("! LaTeX Error: File `natbib.sty' not found.\n", "pdflatex")
    assert (ps[0].category, ps[0].detail) == ("missing_package", {"file": "natbib.sty"})

def test_locked_pdf_is_recognised():
    ps = parse_log("main.tex:4: I can't write on file `main.pdf'.\n", "pdflatex")
    assert ps[0].category == "locked_output"

def test_lualatex_wrapped_path_is_rejoined():
    long = "a_rather_long_directory_name_to_force_log_wrapping/" * 2 + "sub.tex"
    wrapped = "\n".join(textwrap.wrap(f"{long}:2: Undefined control sequence.", 79, break_long_words=True, break_on_hyphens=False))
    assert parse_log(wrapped + "\n", "lualatex")[0].file == long

def test_unknown_bang_lines_are_kept():
    assert parse_log("! Something nobody has seen.\n", "pdflatex")[0].message == "Something nobody has seen."

def test_duplicates_across_passes_collapse():
    line = "LaTeX Warning: Citation `k' on page 1 undefined on input line 4.\n"
    assert len(parse_log("(./main.tex\n" + line + line + ")\n", "pdflatex")) == 1

def test_parentheses_in_text_do_not_derail_the_file_stack():
    text = "(./main.tex (./ch/one.tex\nsome (unbalanced text\nLaTeX Warning: Citation `k' on page 1 undefined on input line 2.\n"
    assert parse_log(text, "pdflatex")[0].file == "ch/one.tex"

def test_huge_log_is_capped_quickly():
    t = time.time()
    parse_log("x\n" * (30 * 1024 * 1024 // 2), "pdflatex")
    assert time.time() - t < 10
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_logparser.py -v`
Expected: FAIL on import.

- [ ] **Step 4: Implement `problems.py` and `logparser.py`**

Read how LaTeX Workshop's `src/parse/parser/latexlog.ts` tracks its file stack (MIT) before writing yours, and keep its idea of counting non-path parentheses. Record in the report which LuaLaTeX wrap width the real logs show; if it isn't 79, use what they show.

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_logparser.py -v`
Expected: all PASS.

- [ ] **Step 6: Commit** with message `feat: add LaTeX log parser with golden corpus`.

---

### Task 6: Bibliography parsing and result classification

**Files:**
- Create: `backend/studio/diagnostics/blg.py`, `backend/studio/diagnostics/result.py`
- Test: `tests/backend/test_blg.py`, `tests/backend/test_result.py`

**Interfaces:**
- Consumes: `Problem`.
- Produces: `parse_blg(text: str) -> list[Problem]`; `merge_problems(log: list[Problem], blg: list[Problem]) -> list[Problem]`; `classify(problems: list[Problem], pdf_exists: bool) -> Literal["succeeded", "succeeded_with_warnings", "failed"]`; `counts(problems) -> tuple[int, int]`, giving (errors, warnings).

Rules, spec C.4: `failed` if any error, or no PDF; `succeeded_with_warnings` if a PDF exists and there's any warning, including with exit code 0 [T]; otherwise `succeeded`. `overfull` warnings count as warnings for the count but don't change `succeeded` to `succeeded_with_warnings`, since a large report nearly always has them. The exit code isn't an input.

`merge_problems` drops a `.log` `undefined_citation` when the `.blg` names the same key as not found, and keeps the one with the better location, so a citation isn't reported twice.

- [ ] **Step 1: Write the failing tests**

```python
BIBTEX = 'Database file #1: refs.bib\nIllegal end of database file---line 4 of file refs.bib\nWarning--I didn\'t find a database entry for "nokey"\n(There was 1 error message)\n'
BIBER = "[526] Utils.pm:410> ERROR - BibTeX subsystem: C:\\Temp\\biber_tmp_jD6G\\8fe4_1.utf8, line 3, syntax error\n[574] Biber.pm:131> WARN - I didn't find a database entry for 'missingkey' (section 0)\n[526] Biber.pm:136> INFO - ERRORS: 1\n"

def test_bibtex_syntax_error_has_file_and_line():
    ps = parse_blg(BIBTEX)
    e = next(p for p in ps if p.severity == "error")
    assert (e.category, e.file, e.line) == ("bib_error", "refs.bib", 4)

def test_bibtex_missing_entry():
    p = next(p for p in parse_blg(BIBTEX) if p.category == "undefined_citation")
    assert p.severity == "warning" and "nokey" in p.message

def test_biber_error_hides_the_temp_path():
    e = next(p for p in parse_blg(BIBER) if p.severity == "error")
    assert e.category == "bib_error" and "biber_tmp" not in e.message and "line 3" in e.message

def test_biber_missing_entry():
    assert any(p.category == "undefined_citation" and "missingkey" in p.message for p in parse_blg(BIBER))

def test_merge_collapses_the_same_missing_citation():
    log = [Problem("warning", "undefined_citation", "main.tex", 4, "Citation `nokey' undefined", detail={"key": "nokey"})]
    blg = [Problem("warning", "undefined_citation", None, None, "No entry for nokey", detail={"key": "nokey"})]
    merged = merge_problems(log, blg)
    assert len(merged) == 1 and merged[0].file == "main.tex"

W = Problem("warning", "undefined_citation", "m", 1, "x")
E = Problem("error", "latex_error", "m", 1, "x")
O = Problem("warning", "overfull", "m", 1, "x")

@pytest.mark.parametrize("problems,pdf,expected", [
    ([], True, "succeeded"), ([O], True, "succeeded"), ([W], True, "succeeded_with_warnings"),
    ([E], True, "failed"), ([], False, "failed"), ([W, O], True, "succeeded_with_warnings"),
])
def test_classify(problems, pdf, expected):
    assert classify(problems, pdf) == expected

def test_counts():
    assert counts([E, W, O]) == (1, 2)
```

Compare these strings with the saved `bibtex_broken` and `biber_broken` `.blg` files, adjust the fixtures to match the real text if they differ, and add a test that parses each saved file.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_blg.py tests\backend\test_result.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `blg.py` and `result.py`**

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_blg.py tests\backend\test_result.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit** with message `feat: add bibliography parsing and result classification`.

---

### Task 7: Build runner

**Files:**
- Create: `backend/studio/build/runner.py`
- Test: `tests/backend/test_build_runner.py`

**Interfaces:**
- Consumes: `JobProcess`, `CompileCommand`.
- Produces:
  - `RunOutcome` dataclass: `reason: Literal["exited", "timeout", "memory", "cancelled"], exit_code: int | None`.
  - `run_build(cmd: CompileCommand, timeout_s: float, memory_mb: int, on_output: Callable[[str], None], cancel: threading.Event) -> RunOutcome`.
  - `parse_pass(line: str) -> tuple[str, int] | None`, returning (tool, pass number).
  - `FONT_CACHE_TIMEOUT_S = 900`.

A reader thread streams lines to `on_output`. The main loop polls every 100 ms for exit, cancel and timeout. On cancel or timeout, it calls `kill_tree` and joins the reader. When a line contains `can take several minutes` (luaotfload's font-cache message [T]), the deadline moves to `FONT_CACHE_TIMEOUT_S` from then, once only. `memory` is reported when the process failed and `memory_limit_hit()` is true. `parse_pass` matches latexmk's `Run number N of rule 'tool'`; verify against real output, and if latexmk 4.86a prints a different form, match that instead and say so in the report.

- [ ] **Step 1: Write the failing tests**

```python
def command(tmp_path, code):
    return CompileCommand([sys.executable, "-c", code], tmp_path, dict(os.environ), tmp_path, "main")

def test_streams_output_and_returns_exit_code(tmp_path):
    lines = []
    o = run_build(command(tmp_path, "print('a',flush=True); print('b',flush=True); raise SystemExit(2)"), 30, 512, lines.append, threading.Event())
    assert (o.reason, o.exit_code) == ("exited", 2) and [l.strip() for l in lines] == ["a", "b"]

def test_timeout_kills_process(tmp_path):
    t = time.time()
    o = run_build(command(tmp_path, "import time; time.sleep(60)"), 1, 512, lambda l: None, threading.Event())
    assert o.reason == "timeout" and time.time() - t < 15

def test_cancel_kills_process(tmp_path):
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    o = run_build(command(tmp_path, "import time; time.sleep(60)"), 30, 512, lambda l: None, cancel)
    assert o.reason == "cancelled"

def test_font_cache_message_extends_the_timeout(tmp_path):
    code = "import time; print('luaotfload | db : This can take several minutes; please be patient.', flush=True); time.sleep(3); print('done', flush=True)"
    lines = []
    o = run_build(command(tmp_path, code), 1, 512, lines.append, threading.Event())
    assert o.reason == "exited" and any("done" in l for l in lines)

def test_memory_is_reported(tmp_path):
    o = run_build(command(tmp_path, "b = bytearray(600*1024*1024)"), 30, 256, lambda l: None, threading.Event())
    assert o.reason == "memory"

def test_output_callback_error_does_not_leak_the_process(tmp_path):
    def boom(line):
        raise RuntimeError("x")
    o = run_build(command(tmp_path, "print('a',flush=True)"), 30, 512, boom, threading.Event())
    assert o.reason == "exited"

def test_parse_pass():
    assert parse_pass("Run number 2 of rule 'pdflatex'") == ("pdflatex", 2)
    assert parse_pass("hello") is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_build_runner.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `runner.py`**

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python -m pytest tests\backend\test_build_runner.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit** with message `feat: add build runner with timeout, cancel and memory handling`.

---

### Task 8: Build store and manager

**Files:**
- Create: `backend/studio/build/store.py`, `backend/studio/build/manager.py`
- Modify: `backend/studio/analysis/roots.py` for `scan_bib_resources`
- Test: `tests/backend/test_build_store.py`, `tests/backend/test_build_manager.py`

**Interfaces:**
- Consumes: everything from Tasks 2 to 7; `get_project`, `resolve_settings`, `EventHub.publish`, `connect`, `scan_inputs`.
- Produces:
  - In `store.py`: `BuildRow` dataclass mirroring the table; `create_build`, `set_status(conn, id, status, **fields)`, `get_build`, `list_builds(conn, project_id, limit=50)`, `save_problems(conn, id, problems)` capped at 2,000, `get_problems`, `mark_interrupted(conn) -> int`, `prune_builds(conn, paths, project_id, keep=50, keep_previews=5)`.
  - In `manager.py`: `BuildManager(paths: AppPaths, hub: EventHub, runner=run_build)` with `start() -> None`, `request_build(project_id: str, root: str | None, engine: str | None) -> str`, `cancel(build_id: str) -> None`, `cancel_project(project_id: str) -> None`, `stop() -> None`.
  - In `roots.py`: `scan_bib_resources(text: str) -> list[str]`, for `\bibliography{a,b}` and `\addbibresource{a.bib}`, ignoring comments.

Lifecycle per spec C.4 and F.5:

1. `request_build` resolves the root (argument, then `default_root`, else `NoRootFile`), validates the engine (argument, then `compile.default_engine`), checks the root with `resolve_in_project(must_exist=True)` so a junction-reached manual root is refused, calls `require_tex`, writes a `queued` row and publishes `build.queued`. Any queued build for the project is marked `cancelled`, and a running one is cancelled. It returns immediately.
2. One worker thread takes builds in order. For each: `preparing` (read trust and settings, `output_dir_for`, `check_path_limits`, `prepare_output`, `build_command`, and a bibliography preflight that adds a `missing_bib` warning for each named file not found relative to the root's folder), then `running` with `build.started`.
3. `on_output` buffers and publishes `build.output` at most every 100 ms, and publishes `build.pass` from `parse_pass`.
4. `parsing`: read `<job>.log` and `<job>.blg` from the output folder, `parse_log`, `parse_blg`, `merge_problems`, then `classify`. `RunOutcome` `timeout` gives `timed_out`, `cancelled` gives `cancelled`, `memory` gives `failed` with `failure_code = "memory_limit"`.
5. On `succeeded` or `succeeded_with_warnings`, copy `<job>.pdf` to `paths.previews/<project_id>/<build_id>.pdf`, and store it. Then `build.finished`, then `prune_builds`.
6. Any exception in the worker marks the build `failed`, with `failure_code` = the `StudioError.code`, or `infrastructure_error`, logs it, and keeps the worker alive.

Each stage uses its own connection from `connect(paths.db_file)`, opened and closed in the worker. `stop` cancels what's running and joins with a bound.

- [ ] **Step 1: Write the failing tests**

Tests inject a fake runner that writes `main.log` and `main.pdf` into `cmd.out_dir` and returns a `RunOutcome`, and a `FakeHub`, exposed as `mgr.hub`. `require_tex` is patched to do nothing. Define in the test module: fixtures `mgr`, `proj`, `other_proj`, `blank_proj` and `fake`, whose attributes `log`, `exit_code`, `outcome`, `raises` and `block` drive the runner; and bounded helpers `wait_finished`, `wait_status`, `get` and `problems`.

```python
def test_success_flow_events_and_preview(mgr, proj):
    b = mgr.request_build(proj.id, None, None)
    row = wait_finished(mgr, b)
    assert row.status == "succeeded" and Path(row.pdf_preview_path).read_bytes().startswith(b"%PDF")
    assert [e[0] for e in mgr.hub.events if e[0].startswith("build.") and e[0] not in ("build.output", "build.pass")] == ["build.queued", "build.started", "build.finished"]

def test_result_ignores_exit_code_zero_with_unresolved_citation(mgr, proj, fake):
    fake.log = "LaTeX Warning: Citation `k' on page 1 undefined on input line 4.\n"
    fake.exit_code = 0
    assert wait_finished(mgr, mgr.request_build(proj.id, None, None)).status == "succeeded_with_warnings"

def test_failed_build_keeps_previous_preview_and_stores_none(mgr, proj, fake):
    good = wait_finished(mgr, mgr.request_build(proj.id, None, None))
    fake.log = "main.tex:3: Undefined control sequence.\nl.3 \\x\n"
    bad = wait_finished(mgr, mgr.request_build(proj.id, None, None))
    assert bad.status == "failed" and bad.pdf_preview_path is None and Path(good.pdf_preview_path).exists()

def test_second_request_cancels_the_running_build(mgr, proj, fake):
    fake.block = True
    first = mgr.request_build(proj.id, None, None)
    wait_status(mgr, first, "running")
    fake.block = False
    second = mgr.request_build(proj.id, None, None)
    assert wait_finished(mgr, first).status == "cancelled"
    assert wait_finished(mgr, second).status == "succeeded"

def test_queued_request_is_replaced(mgr, proj, other_proj, fake):
    fake.block = True
    running = mgr.request_build(other_proj.id, None, None)
    wait_status(mgr, running, "running")
    a = mgr.request_build(proj.id, None, None)
    b = mgr.request_build(proj.id, None, None)
    assert get(mgr, a).status == "cancelled" and get(mgr, b).status == "queued"
    fake.block = False
    assert wait_finished(mgr, b).status == "succeeded"

def test_cancel_finished_build_is_a_noop(mgr, proj):
    b = mgr.request_build(proj.id, None, None)
    wait_finished(mgr, b)
    mgr.cancel(b)
    assert get(mgr, b).status == "succeeded"

def test_no_root_and_bad_engine_are_refused_synchronously(mgr, blank_proj, proj):
    with pytest.raises(NoRootFile):
        mgr.request_build(blank_proj.id, None, None)
    with pytest.raises(InvalidEngine):
        mgr.request_build(proj.id, None, "tectonic")

def test_timeout_and_memory_outcomes(mgr, proj, fake):
    fake.outcome = RunOutcome("timeout", None)
    assert wait_finished(mgr, mgr.request_build(proj.id, None, None)).status == "timed_out"
    fake.outcome = RunOutcome("memory", 1)
    r = wait_finished(mgr, mgr.request_build(proj.id, None, None))
    assert (r.status, r.failure_code) == ("failed", "memory_limit")

def test_runner_exception_fails_the_build_and_keeps_the_worker(mgr, proj, fake):
    fake.raises = RuntimeError("x")
    r = wait_finished(mgr, mgr.request_build(proj.id, None, None))
    assert (r.status, r.failure_code) == ("failed", "infrastructure_error")
    fake.raises = None
    assert wait_finished(mgr, mgr.request_build(proj.id, None, None)).status == "succeeded"

def test_path_limit_failure_is_reported_on_the_build(mgr, proj, monkeypatch):
    monkeypatch.setattr("studio.build.manager.check_path_limits", raise_(PathTooLong("x")))
    r = wait_finished(mgr, mgr.request_build(proj.id, None, None))
    assert (r.status, r.failure_code) == ("failed", "path_too_long")

def test_missing_bib_file_warns(mgr, proj, fake):
    (Path(proj.path) / "main.tex").write_text("\\documentclass{article}\\begin{document}\\bibliography{nope}\\end{document}")
    b = mgr.request_build(proj.id, None, None)
    assert wait_finished(mgr, b).status == "succeeded_with_warnings"
    assert any(p.category == "missing_bib" for p in problems(mgr, b))

def test_mark_interrupted_on_restart(conn, paths):
    insert_project(conn, "p")
    create_build(conn, "b", "p", "main.tex", "pdflatex")
    set_status(conn, "b", "running")
    assert mark_interrupted(conn) == 1
    r = get_build(conn, "b")
    assert (r.status, r.failure_code) == ("failed", "interrupted")

def test_prune_keeps_recent_builds_and_previews(conn, paths):
    insert_project(conn, "p")
    d = paths.previews / "p"; d.mkdir(parents=True)
    for i in range(7):
        create_build(conn, f"b{i}", "p", "main.tex", "pdflatex")
        (d / f"b{i}.pdf").write_bytes(b"%PDF")
        set_status(conn, f"b{i}", "succeeded", pdf_preview_path=str(d / f"b{i}.pdf"))
    prune_builds(conn, paths, "p", keep=6, keep_previews=5)
    assert sorted(b.id for b in list_builds(conn, "p")) == [f"b{i}" for i in range(1, 7)]
    assert sorted(f.stem for f in d.iterdir()) == [f"b{i}" for i in range(2, 7)]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_build_store.py tests\backend\test_build_manager.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `store.py`, `scan_bib_resources` and `manager.py`**

- [ ] **Step 4: Run tests to verify they pass, 3 times**

Run: `.venv\Scripts\python -m pytest tests\backend\test_build_store.py tests\backend\test_build_manager.py -v`
Expected: all PASS on 3 consecutive runs, as these tests use threads.

- [ ] **Step 5: Commit** with message `feat: add build store and manager`.

---

### Task 9: Build and TeX routes

**Files:**
- Create: `backend/studio/api/routes_builds.py`
- Modify: `backend/studio/api/app.py`, `backend/studio/api/routes_projects.py`, `backend/studio/projects/registry.py`, `tests/backend/test_routes_files.py` (its route table)
- Test: `tests/backend/test_routes_builds.py`

**Interfaces:**
- Consumes: `BuildManager`, store functions, `tex_status`, `install_for_file`, `refresh_package_database`, `clean_output`, `output_dir_for`.
- Produces these routes under `/api/v1`, plus `app.state.builds`:

| Route | Calls | Success |
|---|---|---|
| `POST /projects/{id}/builds` `{root?, engine?}` | `request_build` | 202 `{build_id}` |
| `GET /projects/{id}/builds?limit=` | `list_builds` | 200 list |
| `GET /builds/{id}` | `get_build` | 200 build, with `has_pdf` and never a filesystem path |
| `POST /builds/{id}/cancel` | `cancel` | 202 |
| `GET /builds/{id}/problems` | `get_problems` | 200 list |
| `GET /builds/{id}/log` | reads the job's log | 200 `text/plain` |
| `GET /builds/{id}/pdf` | `FileResponse` | 200 or 206 |
| `POST /projects/{id}/clean` | `clean_output` | 204 |
| `POST /projects/{id}/reveal-output` | opens Explorer | 204 |
| `GET /tex/status` | `tex_status` | 200 |
| `POST /tex/packages/install` `{file}` | `install_for_file` | 200 `{path}` |
| `POST /tex/packages/refresh-database` | `refresh_package_database` | 204 |

Rules:

- `create_app` creates the `BuildManager`, runs `mark_interrupted`, starts it, and stops it in the lifespan shutdown, before the watcher stops.
- `/pdf` returns `NoPdf` if there's no preview, with `Cache-Control: private, max-age=31536000, immutable`, `X-Content-Type-Options: nosniff`, and `Content-Security-Policy: sandbox; default-src 'none'` as for `raw`.
- `/log` returns `Content-Security-Policy: sandbox; default-src 'none'` and `nosniff`. It reads `output_dir_for(output_root, slug, build.root) / <root stem>.log`, so it can't read elsewhere; only the newest build's log exists on disk, and older builds show that file too. A log over 20 MiB returns its first 20 MiB.
- `forget` in `routes_projects.py` calls `cancel_project` first. `forget_project` also removes `paths.previews/<id>`. The `Compiled PDFs` folder stays, since it's output the user owns.
- `reveal-output` uses `os.startfile` behind a small function tests can patch.
- A missing project gets `project_missing` on project routes, as in Plan 1 (`live_project`).
- Install and refresh run in the request's worker thread with their 300 s timeouts.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.fixture
def fake_build(app, monkeypatch):
    """Replaces the runner: writes main.log and main.pdf, returns exited 0."""
    ...

def test_request_returns_202_then_finishes(client, pid, fake_build):
    r = client.post(f"/api/v1/projects/{pid}/builds", json={})
    assert r.status_code == 202
    b = wait_build(client, r.json()["build_id"])
    assert b["status"] == "succeeded" and b["has_pdf"] is True and "pdf_preview_path" not in b

def test_pdf_supports_ranges_and_is_sandboxed(client, pid, fake_build):
    b = finished_build(client, pid)
    r = client.get(f"/api/v1/builds/{b['id']}/pdf", headers={"range": "bytes=0-3"})
    assert r.status_code == 206 and r.content == b"%PDF"
    assert r.headers["content-security-policy"] == "sandbox; default-src 'none'"
    assert "immutable" in r.headers["cache-control"]

def test_failed_build_has_no_pdf(client, pid, fake_build):
    fake_build.log = "main.tex:3: Undefined control sequence.\nl.3 \\x\n"
    b = finished_build(client, pid)
    r = client.get(f"/api/v1/builds/{b['id']}/pdf")
    assert r.status_code == 404 and r.json()["code"] == "no_pdf"

def test_problems_and_log_routes(client, pid, fake_build):
    fake_build.log = "main.tex:3: Undefined control sequence.\nl.3 \\x\n"
    b = finished_build(client, pid)
    p = client.get(f"/api/v1/builds/{b['id']}/problems").json()
    assert p[0]["category"] == "latex_error" and p[0]["line"] == 3
    r = client.get(f"/api/v1/builds/{b['id']}/log")
    assert "Undefined control" in r.text and r.headers["content-security-policy"] == "sandbox; default-src 'none'"

def test_unknown_build_404(client):
    assert client.get("/api/v1/builds/nope").json()["code"] == "build_not_found"

def test_no_root_code(client, tmp_path):
    blank = client.post("/api/v1/projects", json={"parent_path": str(tmp_path), "name": "B", "skeleton": "blank"}).json()
    assert client.post(f"/api/v1/projects/{blank['id']}/builds", json={}).json()["code"] == "no_root_file"

def test_tex_missing_gets_503_and_status_still_works(client, pid, monkeypatch):
    monkeypatch.setattr("studio.tex.env.shutil.which", lambda name, path=None: None)
    r = client.post(f"/api/v1/projects/{pid}/builds", json={})
    assert r.status_code == 503 and r.json()["code"] == "tex_not_found"
    assert client.get("/api/v1/tex/status").json()["ready"] is False

def test_cancel_route(client, pid, fake_build):
    fake_build.block = True
    b = client.post(f"/api/v1/projects/{pid}/builds", json={}).json()["build_id"]
    assert client.post(f"/api/v1/builds/{b}/cancel").status_code == 202
    fake_build.block = False
    assert wait_build(client, b)["status"] == "cancelled"

def test_clean_route_only_touches_owned_output(client, pid, paths, fake_build):
    finished_build(client, pid)
    slug = client.get(f"/api/v1/projects/{pid}").json()["output_slug"]
    assert client.post(f"/api/v1/projects/{pid}/clean").status_code == 204
    assert [f.name for f in (paths.output_root / slug).iterdir()] == [MARKER]

def test_install_refuses_generic_names_through_the_route(client):
    r = client.post("/api/v1/tex/packages/install", json={"file": "references.bib"})
    assert r.status_code == 400 and r.json()["code"] == "package_file_not_allowed"

def test_install_route_success_is_stubbed(client, monkeypatch):
    monkeypatch.setattr("studio.api.routes_builds.install_for_file", lambda f, bin_dir=None: "C:/x/natbib.sty")
    assert client.post("/api/v1/tex/packages/install", json={"file": "natbib.sty"}).json() == {"path": "C:/x/natbib.sty"}

def test_build_events_reach_the_socket(client, pid, fake_build):
    with client.websocket_connect("ws://127.0.0.1:8765/ws", headers={"origin": "http://127.0.0.1:8765"}) as ws:
        client.post(f"/api/v1/projects/{pid}/builds", json={})
        types = []
        while "build.finished" not in types:
            types.append(ws.receive_json()["type"])
    assert types[0] == "build.queued" and "build.started" in types

def test_forget_cancels_builds_and_removes_previews(client, pid, paths, fake_build):
    b = finished_build(client, pid)
    assert (paths.previews / pid).exists()
    assert client.delete(f"/api/v1/projects/{pid}?mode=forget").status_code == 204
    assert not (paths.previews / pid).exists()
    assert client.get(f"/api/v1/builds/{b['id']}").status_code == 404

def test_restart_marks_running_builds_interrupted(paths):
    c = connect(paths.db_file); migrate(c)
    insert_project(c, "p"); create_build(c, "b", "p", "main.tex", "pdflatex"); set_status(c, "b", "running"); c.close()
    with TestClient(create_app(paths, "T", 8765), base_url="http://127.0.0.1:8765") as t:
        t.get("/?token=T")
        r = t.get("/api/v1/builds/b").json()
    assert (r["status"], r["failure_code"]) == ("failed", "interrupted")
```

Write the `fake_build` fixture in full, with the same attributes as Task 8's fake, plus helpers `wait_build` and `finished_build`. Add the 12 new routes to `API_ROUTES` in `test_routes_files.py`, so the session check covers them and `test_route_table_matches_app` stays exact.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests\backend\test_routes_builds.py -v`
Expected: FAIL with 404s on the routes.

- [ ] **Step 3: Implement the routes and wiring**

- [ ] **Step 4: Run tests to verify they pass, then the full suite**

Run: `.venv\Scripts\python -m pytest tests\backend\test_routes_builds.py -v`, then `.venv\Scripts\python -m pytest -q`
Expected: all PASS.

- [ ] **Step 5: Commit** with message `feat: add build and TeX status routes`.

---

### Task 10: Real-compile integration and end-to-end flow

**Files:**
- Create: `tests/backend/test_build_integration.py`, `tests/backend/test_build_flow.py`
- Modify: `docs/LICENCES.md` only if a licence was added (none should be), spec item U5 per Task 2
- Test: the two files above

**Interfaces:**
- Consumes: the running app, with the real runner and real MiKTeX. Every test here carries `@pytest.mark.tex`.

- [ ] **Step 1: Write the integration tests**

A `build` fixture runs `BuildManager` on a temp project with the real runner, returns the finished row with an added `out_dir`, plus its problems, and asserts the source tree's hashes are unchanged for every test below, except where noted. `project_with(...)` writes a project from fixed keyword options into a temp folder and returns its path; `edit`, `package_dialog_open` and `engine_pids` are small local helpers.

```python
@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("bib", ["bibtex", "biber"])
def test_matrix(build, engine, bib):
    r, ps = build(project_with(bib=bib, cls=True, include=True, name="My Réport"), engine=engine)
    assert r.status == "succeeded" and r.pdf_preview_path

@pytest.mark.parametrize("engine", ENGINES)
def test_error_in_an_included_file_points_at_it(build, engine):
    r, ps = build(project_with(error_in="chapters/one.tex", line=2), engine=engine)
    e = next(p for p in ps if p.category == "latex_error")
    assert r.status == "failed" and e.file.endswith("chapters/one.tex") and e.line == 2

def test_error_does_not_stop_the_bibliography(build):
    r, ps = build(project_with(bib="bibtex", cite="k", error_in="main.tex", line=4))
    assert not [p for p in ps if p.category == "undefined_citation"]

def test_unresolved_citation_is_warnings_not_success(build):
    r, ps = build(project_with(bib="bibtex", cite="nokey"))
    assert r.status == "succeeded_with_warnings" and [p for p in ps if p.category == "undefined_citation"]

def test_broken_bib_is_reported_for_both_tools(build):
    for bib in ("bibtex", "biber"):
        r, ps = build(project_with(bib=bib, broken_bib=True))
        assert any(p.category == "bib_error" for p in ps)

def test_missing_package_named_with_no_dialog(build):
    r, ps = build(project_with(usepackage="doesnotexistpkg"))
    p = next(p for p in ps if p.category == "missing_package")
    assert r.status == "failed" and p.detail == {"file": "doesnotexistpkg.sty"}
    assert not package_dialog_open()

def test_output_goes_to_the_output_folder_and_source_is_clean(build):
    r, _ = build(project_with(include=True))
    assert (r.out_dir / "main.pdf").exists() and (r.out_dir / "chapters" / "one.aux").exists()

def test_root_in_subfolder_finds_class_at_project_root(build):
    r, _ = build(project_with(root="src/main.tex", cls=True))
    assert r.status == "succeeded"

def test_root_file_name_with_a_space(build):
    r, _ = build(project_with(root="my report.tex"))
    assert r.status == "succeeded" or r.failure_code == "root_name_unsupported"

def test_supplied_bbl_with_no_bib_survives_and_resolves(build):
    r, ps = build(project_with(cite="x", supplied_bbl=True))
    assert r.status == "succeeded"

def test_locked_pdf_reports_and_keeps_last_good_preview(build, share_lock_write):
    project = project_with()
    good, _ = build(project)
    share_lock_write(good.out_dir / "main.pdf")
    edit(project, "main.tex", "changed")
    bad, ps = build(project)
    assert bad.status == "failed" and any(p.category == "locked_output" for p in ps)
    assert Path(good.pdf_preview_path).exists()

def test_restricted_blocks_latexmkrc_and_trusted_runs_it(build):
    project = project_with(latexmkrc="open(my $f,'>','rc_ran.txt');close $f;")
    build(project, trust="restricted")
    assert not (project / "rc_ran.txt").exists()

def test_restricted_blocks_shell_escape(build):
    project = project_with(body="\\immediate\\write18{echo x> shell_ran.txt}")
    build(project, trust="restricted")
    assert not any(project.rglob("shell_ran.txt"))

def test_runaway_is_killed_with_no_orphan(build):
    before = engine_pids()
    r, _ = build(project_with(body="\\loop\\iftrue\\repeat"), timeout_s=5)
    time.sleep(1)
    assert r.status == "timed_out" and engine_pids() == before

def test_engine_switch_clears_stale_aux(build):
    project = project_with(include=True)
    assert build(project, engine="pdflatex")[0].status == "succeeded"
    assert build(project, engine="lualatex")[0].status == "succeeded"
```

`test_restricted_blocks_latexmkrc_and_trusted_runs_it` must also confirm a trusted project runs it; because that writes into the project, assert the file appears in that one test's temp project, and skip the source-hash check there. `share_lock_write` opens the file with `GENERIC_READ` and `FILE_SHARE_READ` only, as PDF readers do; the existing `share_lock` fixture uses share mode 0, which would also block the copy.

If a root name with a space fails with a confusing error, map that to a clear `failure_code = "root_name_unsupported"` in the manager's parse stage, and say so in the report.

- [ ] **Step 2: Run them and fix what they reveal**

Run: `.venv\Scripts\python -m pytest tests\backend\test_build_integration.py -v`
Expected: all PASS with no MiKTeX dialog. A failure here means production code needs fixing: use `superpowers:systematic-debugging`, and fix production code rather than weakening a test. New golden logs from a real failure go in the corpus.

- [ ] **Step 3: Write the end-to-end flow test**

`test_build_flow.py` runs a real `python -m studio --root <tmp>` process and a real `websockets` client, as `test_flow.py` does, with a project outside the root and bounded waits, and covers: open; build; `build.started`, `build.pass` if supported, `build.finished` over the socket; PDF fetched and starts with `%PDF`; edit introducing an error; build `failed`; `/problems` has the right line; the previous PDF URL still serves; cancel a long build through the API, with no engine process left; kill the server mid-build, restart, and the old build reads `failed` with `failure_code = "interrupted"`, with no engine process left.

- [ ] **Step 4: Run the full suite, 3 runs of the threaded tests**

Run: `.venv\Scripts\python -m pytest -q`, then `.venv\Scripts\python -m pytest tests\backend\test_build_manager.py tests\backend\test_build_flow.py -q` 3 times.
Expected: all PASS, no warnings, no dialog, no flakiness. Report the time the full suite now takes.

- [ ] **Step 5: Commit** with message `test: add real-compile integration and end-to-end build flow`.

---

## Plan acceptance

From the spec's Plan 2 table:

| Spec item | Task |
|---|---|
| `tex_env` detection and status | 2 |
| Job Object runner | 3, 7 |
| Build manager and lifecycle | 8 |
| Output folder rules | 4 |
| Log parser and golden corpus | 5 |
| BibTeX and Biber diagnostics | 6 |
| Result classification | 6 |
| Missing-package and package-database flows | 2, 9 |
| Trust levels | 4, 10 |
| Integration matrix | 10 |
| Routes, F.2 build and TeX rows | 9 |

**Done when:** the full suite passes on this laptop with real MiKTeX, source folders are provably untouched by every compile, no MiKTeX dialog can appear, the final whole-branch review is clean, and you can compile a real project through the API. This plan still delivers no UI: that's Plan 3.
