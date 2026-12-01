# Plan 5a: Installable App, Build Folder and Save PDF — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Studio installs with `pipx install mylatex`, opens the current folder with `mylatex`, builds into a hidden size-limited folder in app data, and saves PDFs only through **Save PDF** (ask each time, or always one folder).

**Architecture:** The `studio` package becomes a normal installable package with the built interface as package data and a `mylatex` console command that starts or attaches to the existing single-instance backend and opens a window on a folder. The existing `general.output_root` machinery is kept but its default moves into app data (relabelled "Build folder") with an ASCII fallback; a new cache module enforces the keep/size rules; a new Save-as dialog child and a `save-pdf` route replace the browser download.

**Tech Stack:** Python 3.13+, FastAPI, setuptools (build backend, MIT), tkinter (save dialog, as the existing folder dialog), React/TypeScript/Vite, Vitest, pytest.

**Spec:** `docs/superpowers/specs/2026-11-28-agent-integration-design.md` (Part A: sections 3, 5, 9, 10). Earlier binding specs: `2026-11-08-interface-design.md`, `2026-11-07-user-workflow-design.md`.

**Plan numbering:** this is Plan 5a. Plan 5b (agent bridge and review) and Plan 5c (wrappers and publishing) follow with their own plans. The old "Plan 5, integration and crash tests" becomes Plan 6.

## Before execution: needs your approval

Create the worktree `.claude/worktrees/plan-5a-installable` from `main`. Task 1 adds `setuptools` as the build backend (build-time only, MIT); no runtime dependency is added.

## Global Constraints

- Windows and MiKTeX only; Windows-specific code stays in `studio.tex`, `studio.build`, `studio.dialogs`, `studio.instance` (spec §3).
- Commands run from the worktree root in PowerShell, never Git Bash. Backend: `.venv\Scripts\python -m pytest -q -m "not tex"` (about 12 real TeX runs are expected). Frontend: `npm --prefix frontend test -- --run`; build `npm --prefix frontend run build`.
- Never change MiKTeX settings, never install into MiKTeX. Tests never touch the real `%LOCALAPPDATA%\LocalLaTeXStudio`, real LaTeX folders, real Explorer windows or real dialogs (dialog children are replaced in tests).
- The localhost security model is not loosened: Host and Origin checks, CSP, the session cookie, the launch token used only for `/?token=`.
- Build-folder paths must be absolute ASCII (latexmk/Perl and Biber break on non-ASCII [T]) and within `outputs.py`'s `_MAX_OUT = 200`.
- Running from the source folder keeps working: `setup.cmd`, `Start Studio.cmd`.
- Copy on screen uses the spec's wording where it gives it; otherwise plain, one action per message (interface design §2).
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Add files by explicit path.
- After each UI task: run the `web-design-guidelines` skill on the changed `frontend/src` files. No `/impeccable init`, no live mode.

## Review Focus

1. `mylatex` in a folder whose path has a space or a non-ASCII character (e.g. `D:\My Thesis\Kapitel ü`): the project opens; only the build folder needs ASCII (Task 2, `test_cli_open_folder_with_space_and_umlaut`).
2. `mylatex` while the backend runs with no window open: a window opens on that folder and no second backend starts (Task 2, `test_cli_attaches_to_running_backend`).
3. Save PDF before any successful build, or while the first build runs: the button is disabled with "Nothing to save yet. Compile first." (Task 5, `save pdf disabled before a good build`).
4. Cleanup while a build runs or while a project is open in a window: that project's build files are never removed (Task 4, `test_cleanup_skips_busy_and_open_projects`).
5. "Always save to" a folder that no longer exists (deleted, unplugged drive): nothing is saved, the message names the folder and points to Settings (Task 5, `test_save_pdf_missing_folder`).

---

## File structure

```
pyproject.toml                                  Modify: build-system, packages, package data, [project.scripts] mylatex, name/version
backend/studio/cli.py                           Create: `mylatex` command (open folder, --version, --help); later Plan 5b adds `mcp`
backend/studio/__main__.py                      Modify: --folder; drop --root default to the program folder only; pass folder to the window URL
backend/studio/instance.py                      Modify: window URL with ?open=
backend/studio/api/app.py                       Modify: frontend dir lookup (package data first); keep ?open= through the token redirect; notices
backend/studio/config.py                        Modify: build root in app data with ASCII fallback
backend/studio/build/cache.py                   Create: size, cleanup rules
backend/studio/dialogs/save_picker.py           Create: child program, native Save as
backend/studio/dialogs/__init__.py              Modify: pick_save_path()
backend/studio/api/routes_builds.py             Modify: POST /builds/{id}/save-pdf; GET /builds/cache; POST /builds/cache/clear
backend/studio/projects/settings.py             Modify: pdf.save_mode, pdf.save_folder, build.keep_days, build.max_mb; output_root default
backend/studio/projects/registry.py             Modify: subfolder opens the containing project; forget/delete remove build files
scripts/build_package.py                        Create: build the interface, copy it into the package, build the wheel
setup.cmd                                       Modify: editable install so `mylatex` exists in .venv
.gitignore                                      Modify: backend/studio/web/
frontend/src/App.tsx, restore.ts                Modify: ?open=<folder>
frontend/src/screens/editor/PdfPane.tsx         Modify: Save PDF
frontend/src/pdf/download.ts                    Delete (replaced by the route)
frontend/src/screens/settings/sections/General.tsx  Modify: Build folder, build files size + Clear, Saving PDFs
frontend/src/screens/projects/NewProjectDialog.tsx, ManageDialogs.tsx  Modify: drop/reword PDF-folder lines
tests/backend/test_cli.py, test_build_cache.py, test_save_pdf.py, test_packaging.py   Create
```

---

### Task 1: Installable package and the `mylatex` command skeleton

**Files:**
- Modify: `pyproject.toml`, `.gitignore`, `setup.cmd`, `backend/studio/api/app.py` (`DEFAULT_FRONTEND_DIR`)
- Create: `backend/studio/cli.py`, `scripts/build_package.py`, `tests/backend/test_packaging.py`

**Interfaces:**
- Produces: `studio.cli.main(argv: list[str] | None = None) -> int`; console script `mylatex = "studio.cli:main"`; `studio.api.app.frontend_dir() -> Path` (package `studio/web` if it has `index.html`, else repo `frontend/dist`); `studio.__version__: str` read from package metadata (`importlib.metadata.version("mylatex")`, falling back to the `pyproject.toml` version when run from source).

- [ ] **Step 1: Failing tests** in `tests/backend/test_packaging.py`:
  - `test_frontend_dir_prefers_package_web(tmp_path, monkeypatch)`: with a fake package dir containing `web/index.html`, `frontend_dir()` returns it; without it, returns the repo `frontend/dist`.
  - `test_cli_version(capsys)`: `main(["--version"])` returns 0 and prints `mylatex <version>`.
  - `test_cli_help(capsys)`: `main(["--help"])` exits 0 and mentions `mylatex [folder]`.
  - `test_pyproject_declares_mylatex_script()`: parse `pyproject.toml` (tomllib): `project.name == "mylatex"`, `project.scripts["mylatex"] == "studio.cli:main"`, `project.license` is MIT, and `backend/studio/web/**` is package data.
- [ ] **Step 2: Run; fail.** `.venv\Scripts\python -m pytest -q tests/backend/test_packaging.py`
- [ ] **Step 3: Implement.**
  - `pyproject.toml`: `[build-system] requires = ["setuptools>=75"]`, `build-backend = "setuptools.build_meta"`; name `mylatex` (if the name is taken on PyPI at execution time, use `mylatex-studio` and record it in the ledger); MIT licence; `[tool.setuptools.packages.find] where = ["backend"]`; package data `studio = ["web/**/*"]`; `[project.scripts] mylatex = "studio.cli:main"`.
  - `scripts/build_package.py`: runs `npm --prefix frontend run build`, replaces `backend/studio/web/` with `frontend/dist/`, then `python -m pip wheel . --no-deps -w dist/`. Prints the wheel path.
  - `.gitignore`: `backend/studio/web/`, `dist/`, `build/`, `*.egg-info/`.
  - `setup.cmd`: after the dependencies, `".venv\Scripts\python.exe" -m pip install -e . --no-deps`, with the same `%errorlevel% neq 0` check style.
  - `cli.py`: argparse with `folder` (optional, default `.`), `--version`; the open behaviour itself is Task 2 (for now an unknown action returns 2).
- [ ] **Step 4: Run; pass.** Same command, then the backend fast set once.
- [ ] **Step 5: Manual check (recorded in the report):** `python scripts\build_package.py`; create a throwaway venv in the scratchpad; `pip install <wheel>`; `<venv>\Scripts\mylatex --version`; confirm the wheel contains `studio/web/index.html`.
- [ ] **Step 6: Commit** (`feat: installable package and mylatex command`).

---

### Task 2: `mylatex [folder]` opens a project

**Files:**
- Modify: `backend/studio/cli.py`, `backend/studio/__main__.py`, `backend/studio/instance.py`, `backend/studio/api/app.py` (index route), `backend/studio/projects/registry.py` (`open_project`), `frontend/src/App.tsx`, `frontend/src/restore.ts`
- Test: `tests/backend/test_cli.py`, `tests/backend/test_registry.py` (existing file: add tests), `frontend/src/restore.test.tsx` (or the existing App/restore tests)

**Interfaces:**
- Consumes: Task 1 `studio.cli.main`.
- Produces: `studio.__main__` accepts `--folder <path>`; `studio.instance.window_url(port: int, token: str, folder: str | None) -> str` (`http://127.0.0.1:<port>/?token=<t>&open=<url-quoted folder>`); index route redirects `/?token=…&open=X` to `/?open=X` (cookie set as today); frontend: a window loaded with `?open=<folder>` runs the existing open-folder flow for that path (the same code path as the Open folder dialog's paste-a-path box) and enters the project.
- `registry.open_project(conn, paths, folder)`: a folder **inside** a registered project's folder now returns that project (spec §6.1 "my call"); a folder that would contain another project is still refused as today.

- [ ] **Step 1: Failing tests:**
  - `test_cli_starts_backend_detached(monkeypatch, tmp_path)`: with no running instance (fake `read_instance` → None), `main([str(folder)])` spawns `[<pythonw next to sys.executable>, "-m", "studio", "--open", "--folder", <abs folder>]` with `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` (the spawn is replaced by a recorder) and returns 0 at once.
  - `test_cli_attaches_to_running_backend(monkeypatch, tmp_path)`: with a live instance (fake `probe` → True), no process is spawned and `open_window` is called with `window_url(port, token, folder)`.
  - `test_cli_open_folder_with_space_and_umlaut(...)`: the folder `D:\My Thesis\Kapitel ü` reaches the URL correctly quoted and decodes back unchanged.
  - `test_cli_missing_folder(capsys)`: `main(["D:\\nope"])` returns 2 and prints "This folder doesn't exist: D:\nope".
  - `test_index_keeps_open_param(make_client)`: `GET /?token=<t>&open=C%3A%5Cx` → 303 to `/?open=C%3A%5Cx`.
  - `test_open_subfolder_returns_containing_project(conn, paths, tmp_path)` and `test_open_folder_around_project_still_refused(...)`.
  - Frontend: `?open= runs the open-folder flow and enters the project`; `?open= with no .tex files shows the existing "This folder has no .tex files…" choice`.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement** per the Interfaces block. `__main__._attach_to_running` and the start path both build the URL with `window_url`. The CLI never imports FastAPI (fast start).
- [ ] **Step 4: Run; pass.** Focused files, then both suites once.
- [ ] **Step 5: Commit** (`feat: mylatex opens a folder as a project`).

---

### Task 3: Build folder in app data

**Files:**
- Modify: `backend/studio/config.py`, `backend/studio/projects/settings.py`, `backend/studio/projects/registry.py`, `backend/studio/api/app.py` (notices), `backend/studio/__main__.py` (`--root`), `frontend/src/screens/settings/sections/General.tsx`, `frontend/src/screens/projects/NewProjectDialog.tsx`, `frontend/src/screens/projects/ManageDialogs.tsx`, `frontend/src/screens/AppBanners.tsx`
- Test: `tests/backend/test_config.py` (existing or new), `tests/backend/test_registry.py`, frontend tests of the changed dialogs and banners

**Interfaces:**
- Produces: `studio.config.build_root(data: Path) -> tuple[Path, str | None]` → the build root and, when the fallback was used, a reason string; `AppPaths.output_root` (name kept) is that root; `general.output_root` keeps its key and validation (absolute ASCII, no overlap with projects, not a drive root) with the new default; notice code `old_output_folder` with `detail {path}` when `<program folder>\Compiled PDFs` exists and has content.
- Build root: `%LOCALAPPDATA%\LocalLaTeXStudio\builds` when that path is ASCII and short enough for `_MAX_OUT`; else `C:\ProgramData\LocalLaTeXStudio\builds\<first 12 hex of sha256(user SID)>`, created with an owner-only ACL (current user full control, inheritance removed); refused (reason "not yours") if it exists and its owner isn't the current user, or it is a junction/link — then the build root is unset and Settings asks for a Build folder.
- Forget and delete: remove the project's build folder (plain delete through `outputs.py`'s guarded `_remove`, only under the build root and only with the `.studio-output` marker [T]), instead of sending it to the Recycle Bin.

- [ ] **Step 1: Failing tests:**
  - `test_build_root_ascii_app_data(tmp_path)`; `test_build_root_non_ascii_falls_back(tmp_path, monkeypatch)` (fake ProgramData root in tmp, fake SID); `test_build_root_refuses_foreign_owner(...)` (owner check replaced by a seam); `test_build_root_refuses_junction(...)`.
  - `test_output_root_default_is_build_root(conn, paths)`.
  - `test_forget_removes_build_files(...)`, `test_delete_removes_build_files_not_to_recycle_bin(...)` (Recycle Bin seam records nothing for the build folder).
  - `test_old_output_folder_notice(...)`: present only when the folder exists with content.
  - Frontend: General shows "Build folder" with the path and, for the fallback, "Build files are kept in <path>, because your user folder name has characters LaTeX tools can't use."; New project no longer previews a PDF folder; Rename no longer lists a PDF folder before/after; Delete says "Its build files are cleared." instead of a Recycle Bin PDF-folder line; the `old_output_folder` banner reads "PDFs from earlier versions are still in <path>. New builds are kept inside the app; use Save PDF to put a copy where you want." with **Show folder** (through the existing `_open_path` seam, path from the notice only), dismissible, info kind, placed after the start-up notices in the banner order.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.** `--root` stays only as a hidden option for tests and the source-folder run (it now means "program folder", used for the old-data and old-output notices).
- [ ] **Step 4: Run; pass.** Both suites once.
- [ ] **Step 5: Commit** (`feat: build files in the app-data folder`).

---

### Task 4: Build-file cleanup

**Files:**
- Create: `backend/studio/build/cache.py`, `tests/backend/test_build_cache.py`
- Modify: `backend/studio/projects/settings.py`, `backend/studio/build/manager.py` (run after a build), `backend/studio/api/app.py` (run at start-up, in a thread), `backend/studio/api/routes_builds.py`, `frontend/src/screens/settings/sections/General.tsx`

**Interfaces:**
- Consumes: Task 3 build root.
- Produces:
  - settings `build.keep_days` (int 1–365, default 30, global) and `build.max_mb` (int 100–100000, default 2048, global);
  - `cache.size(paths) -> int` (bytes under the build root plus `paths.previews`);
  - `cache.clean(conn, paths, *, now: datetime, busy: set[str], open_projects: set[str], everything: bool = False) -> int` (bytes freed). Rules in order: build folders of slugs with no project row are removed (marker-guarded); projects whose `last_opened_at` is older than `keep_days` are cleared; then while the total exceeds `max_mb`, the least recently opened project is cleared. A project in `busy` (build queued or running) or `open_projects` (open in a window, from the session/watch state) is never cleared. "Cleared" = its build folder and its preview copies, except the last good PDF preview of a project that is kept. `everything=True` (Clear build files) clears all projects not busy or open.
  - routes `GET /builds/cache` → `{bytes: int, folder: str, fallback_reason: str | null}` and `POST /builds/cache/clear` → `{freed: int}`, both under the authenticated router (add them to `API_ROUTES` in `tests/backend/test_routes_files.py`).
- Prune per project: keep only the latest build's files and the last good PDF preview (today `prune_builds` keeps 5 previews [T]: change `keep_previews` to the latest plus the last good).

- [ ] **Step 1: Failing tests:** `test_cleanup_removes_orphan_slugs`, `test_cleanup_clears_projects_older_than_keep_days`, `test_cleanup_enforces_size_cap_oldest_first`, `test_cleanup_skips_busy_and_open_projects`, `test_cleanup_never_touches_history_drafts_or_project_folders`, `test_clear_everything_spares_busy_and_open`, `test_cache_routes`, `test_prune_keeps_latest_and_last_good_preview`. Frontend: General shows "Build files: 340 MB" (formatted with the existing `formatBytes`) and **Clear build files**, which calls the route and updates the size; failures show the error under the row.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.** Cleanup runs in a background thread at start-up and after each finished build; it takes the build manager's busy set at call time.
- [ ] **Step 4: Run; pass.** Both suites once.
- [ ] **Step 5: Commit** (`feat: limit and clear build files`).

---

### Task 5: Save PDF

**Files:**
- Create: `backend/studio/dialogs/save_picker.py`, `tests/backend/test_save_pdf.py`
- Modify: `backend/studio/dialogs/__init__.py`, `backend/studio/api/routes_builds.py`, `backend/studio/projects/settings.py`, `frontend/src/screens/editor/PdfPane.tsx`, `frontend/src/screens/settings/sections/General.tsx`
- Delete: `frontend/src/pdf/download.ts` (and its test, if any)

**Interfaces:**
- Produces:
  - settings `pdf.save_mode` (`"ask" | "folder"`, default `"ask"`, project override allowed) and `pdf.save_folder` (absolute path or `null`, default `null` = the project folder, project override allowed);
  - `dialogs.pick_save_path(initial_dir: str, suggested_name: str, title: str) -> str | None` (one dialog at a time like `pick_folder`; `DialogBusy` when busy; cancellable by the existing `POST /dialog/folder/cancel` path — rename that handler's internals to cancel whichever dialog is open, keeping the route);
  - `POST /builds/{id}/save-pdf` → `200 {saved: str}` | `200 {cancelled: true}` | errors `no_pdf` (no successful build), `file_locked` (detail `{path}`), `not_found` with message "The folder <path> no longer exists. Choose another in Settings > General > Saving PDFs." (always-folder missing). The file name is `<main file stem>.pdf` (the existing `open-pdf` naming [T]).
- "ask": dialog opens in the project folder (or the always-folder if set) with the suggested name; Windows asks about replacing. "folder": write to `pdf.save_folder` or the project folder, replacing an existing file, and the window shows a notice "Saved thesis.pdf to <folder>." (Task 6 notices of Plan 4b, `notify`).

- [ ] **Step 1: Failing tests:** `test_save_pdf_ask_uses_dialog_in_project_folder` (dialog seam records initial dir and name), `test_save_pdf_ask_cancelled`, `test_save_pdf_folder_mode_project_folder`, `test_save_pdf_folder_mode_custom_folder`, `test_save_pdf_project_override`, `test_save_pdf_missing_folder`, `test_save_pdf_locked_file` (open the target with an exclusive lock in the test), `test_save_pdf_no_good_build`, route added to `API_ROUTES`. Frontend: `save pdf disabled before a good build` (title "Nothing to save yet. Compile first."), `save pdf shows the saved notice`, `save pdf locked shows "Nothing was saved: thesis.pdf is open in another program. Close it, then Save PDF again."`, `settings: Saving PDFs mode and folder with project override`.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.** `save_picker.py` mirrors `folder_picker.py` with `filedialog.asksaveasfilename(defaultextension=".pdf", filetypes=[("PDF", "*.pdf")], initialdir=…, initialfile=…, confirmoverwrite=True)`. The copy is written atomically (`atomic_write_bytes` or copy to a temp file then replace) so a crash never leaves half a PDF.
- [ ] **Step 4: Run; pass.** Both suites once.
- [ ] **Step 5: Commit** (`feat: save PDF where you choose`).

---

### Task 6: Whole checks and status

- [ ] **Step 1:** Frontend tests and build pass; backend fast set passes.
- [ ] **Step 2:** Wheel check as in Task 1 Step 5, plus: in the throwaway venv, `mylatex <throwaway folder with a main.tex>` with `--data-dir`-equivalent isolation (set `LOCALAPPDATA` to a scratch folder for that process) opens a window; compile once; Save PDF in both modes; Clear build files. Record the results.
- [ ] **Step 3:** Impeccable `audit` on the changed screens (General settings, PDF toolbar, the changed dialogs, the new banner), throwaway data only; fix P0 and P1; list the rest.
- [ ] **Step 4:** With the user's go-ahead, a manual run: `pipx install` of the built wheel on this laptop, `mylatex` in a copy of a real project, compile, Save PDF both ways, restart, Clear build files.
- [ ] **Step 5:** Update `docs/superpowers/project-status.md` (Plan 5a, the new build-folder location, the plan renumbering) and `docs/LICENCES.md` (setuptools, build-time); commit (`docs: Plan 5a status`).
