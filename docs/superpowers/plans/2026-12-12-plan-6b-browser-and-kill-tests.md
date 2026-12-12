# Plan 6b: Browser Tests, Kill Tests and the Two Parked Items — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Real-browser tests of the interface (journeys, window sizes, kill and restore), run here and as a job in `checks.yml`, plus a retrying project rename and builds of non-ANSI-named projects on drives without 8.3 names.

**Architecture:** pytest tests in `tests/backend/ui/` start a real backend (the helpers from `test_flow.py`, moved into `tests/backend/realserver.py`) and drive the installed Microsoft Edge through Playwright's sync API, with one Edge instance and temporary profile per test. The native folder dialog is replaced in the browser by routing `POST /api/v1/dialog/folder`, so the app needs no test hook. A `browser` marker separates these tests. In CI they run in a new `browser` job; `full-suite` leaves them out. The rename retry is a helper in `registry.py`. The junction is made by a new `backend/studio/build/links.py` and used by the build manager only when `unreachable_by_perl` fires.

**Tech Stack:** Python 3.14 (3.13 supported), pytest 9.2.0, `playwright==1.66.0` (dev only, `channel="msedge"`, no browser download), React/Vite frontend already built into `frontend/dist`, GitHub Actions `windows-latest`.

**Spec:** `docs/superpowers/specs/2026-12-11-plan-6-release-checks-design.md` (section 7.2 and the "Window" row of section 5) and `docs/superpowers/specs/2026-12-12-plan-6b-parked-items-design.md` (approved 2026-12-12). Restore table: `docs/superpowers/specs/2026-11-07-user-workflow-design.md` section 6.5. Journeys: `docs/superpowers/specs/2026-11-01-local-latex-studio-design.md` appendix A.6.

## Global Constraints

- Every test launches its own Edge (`launch_persistent_context` with a fresh `user_data_dir` under `tmp_path`, `channel="msedge"`, headless) and kills only processes whose command line contains that folder. Never the user's Edge.
- Window sizes are the inner size. Windows scaling is Playwright's `device_scale_factor`: viewport = `(round(w / s), round(h / s))` for `s` in 1.0, 1.25, 1.5 and `(w, h)` in (1024, 768), (1366, 768). MyLaTeX's `ui.scale` = 150 is tested at both sizes at `s` = 1.0.
- A PDF toolbar that wraps onto two rows passes. Nothing may lie outside the window or be clipped.
- Typing loss above 6.0 s fails. Every run prints the measured figure for each kill scenario. `MAX_WAIT_MS` (5000) and `IDLE_MS` (1000) in `frontend/src/drafts/sender.ts` are not changed.
- J3 runs only with `--run-miktex-install`, only on this laptop, and only with the user's approval of that run (it installs a real package into their MiKTeX).
- Rename retry: `PermissionError` only, waits `(0.05, 0.1, 0.2, 0.4, 0.75)` s, then today's `output_locked` / `folder_locked`.
- Junction: made only when `unreachable_by_perl` fires; lives for one build (user decision 2026-12-12); `links` beside `builds` under the same ASCII and owner-only ProgramData rule; target read back and required to be exactly the project folder; removed on every exit path and swept at start-up; never entered by any delete.
- Project rules: pytest, builds and npm only from PowerShell, never Git Bash. No change to this laptop's MiKTeX or its settings (J3 aside, as above). Tests never touch the user's own folders. Commit and merge only when the user says so.
- Work in a worktree on branch `plan-6b-browser`. Use the main repository's `.venv` from the worktree root (`pythonpath = backend` makes the worktree's code win) and build the frontend in the worktree (`npm ci --prefix frontend`, `npm --prefix frontend run build`) before any browser test.
- Pushes are the user's. The worktree cannot write to `mylatex-public`: write a replay `.cmd` (base..HEAD as `git diff --binary`, then `git apply --index` and a commit per private commit with the same message under the public identity, never `git am` or cherry-pick) and stop. Before every push request, re-read the workflow YAML: no tabs, only documented expression functions (no `substring`), every TeX lookup with the installer off.
- Do not change `.github/actions/miktex/action.yml` (its hash is in the MiKTeX cache key).
- `docs/superpowers` is public: no personal paths or names in plans, ledgers or workflows.

## Review Focus

1. **The kill helper hits the user's own Edge.** Task 3 `test_kill_edge_kills_only_its_own_instance` starts two instances with different profiles, kills one, and asserts the other still answers.
2. **A delete follows a junction into the user's project.** Task 2 `test_no_cleanup_enters_a_link` puts a canary file in a link's target and runs every app-data delete path; the canary survives.
3. **CodeMirror changes typed text (auto-pairs, indentation), so a correct restore fails the prefix check.** Task 6 types only lowercase letters and spaces, and asserts the editor holds exactly the typed text just before each kill.
4. **The retry hides a real lock.** Task 1 `test_rename_held_past_the_budget_is_folder_locked` holds the folder for longer than the budget: `folder_locked`, the output folder back in place, the row unchanged.
5. **A non-ANSI folder inside the project (the root file in a subfolder named 日本).** The link to the project root doesn't help there. Task 2 `test_non_ansi_subfolder_still_not_reachable` expects today's `path_not_reachable` and no link left behind.

---

### Task 1: Rename retries a briefly held folder

**Files:**
- Modify: `backend/studio/projects/registry.py` (`rename_project`, around lines 334-389)
- Modify: `tests/backend/test_project_ops.py`

**Interfaces:**
- Produces: `RENAME_WAITS_S: tuple[float, ...] = (0.05, 0.1, 0.2, 0.4, 0.75)` and `_rename_retrying(src: Path, dst: Path) -> None` in `registry.py`. It retries `src.rename(dst)` on `PermissionError` after each wait in turn, then raises the last `PermissionError`. Any other `OSError` is raised at once. `rename_project` uses it for the output rename, the folder rename and both undo renames.

- [ ] **Step 1: Write the failing tests** in `test_project_ops.py`, using the existing `share_lock` fixture (`lock(path)`, `release()`):
  - `test_rename_succeeds_when_folder_is_held_briefly`: `lock(tmp_path / "Old" / "main.tex")`, `threading.Timer(0.3, release).start()`, then `rename_project(..., "New")` returns a project named `New`, the folder `New` exists and `Old` doesn't.
  - `test_rename_succeeds_when_output_is_held_briefly`: the same, holding a file inside the output folder (`out / "main.pdf"` from `make`).
  - `test_rename_held_past_the_budget_is_folder_locked`: lock without release; `FileLocked` with `detail == {"reason": "folder_locked"}`; the output folder is back; `get_project(conn, p.id) == p`.
  - `test_rename_retries_only_permission_errors(monkeypatch)`: `Path.rename` patched to raise `FileNotFoundError`, `registry.time.sleep` patched to record calls; the error propagates and no sleep was recorded.
  - `test_rename_waits_follow_the_budget(monkeypatch)`: `Path.rename` always raises `PermissionError`; recorded sleeps for the first rename equal `list(RENAME_WAITS_S)`.
- [ ] **Step 2: Run them.** `.venv\Scripts\python -m pytest -q tests/backend/test_project_ops.py -k "held or retries or waits"`. Expected: FAIL.
- [ ] **Step 3: Implement `_rename_retrying` and use it in `rename_project`.** Error mapping stays as today.
- [ ] **Step 4: Run the file.** `.venv\Scripts\python -m pytest -q tests/backend/test_project_ops.py -m "not unreliable"`. Expected: PASS.
- [ ] **Step 5: The un-quarantine trials, in PowerShell.**
  - `1..200 | % { .venv\Scripts\python -m pytest -q -p no:cacheprovider tests/backend/test_project_ops.py::test_rename_case_only }`
  - The same for `test_rename_reverts_output_when_folder_locked`.
  - `1..30 | % { .venv\Scripts\python -m pytest -q -p no:cacheprovider -m "" tests/backend/test_project_ops.py }` (`-m ""` keeps the quarantined tests in).
  - Count failures. Zero: remove `@pytest.mark.unreliable` from both tests (keep the marker in `pyproject.toml` if anything else uses it, else remove it there and from both `-m` expressions in `checks.yml` in Task 8). Any failure: keep both marked, note the count and error for the ledger.
- [ ] **Step 6: Commit.** `fix: rename retries a folder held briefly by antivirus or the indexer`.

### Task 2: Build non-ANSI-named projects through a junction

**Files:**
- Create: `backend/studio/build/links.py`
- Modify: `backend/studio/config.py` (`AppPaths.links`, `link_root`)
- Modify: `backend/studio/build/manager.py` (`_Prepared`, `_prepare`, `_run_one`)
- Modify: `backend/studio/api/app.py` (start-up sweep, beside the other start-up steps around line 140)
- Test: `tests/backend/test_build_links.py`

**Interfaces:**
- Produces in `config.py`: `link_root(data: Path) -> tuple[Path | None, str | None]`, the same rule as `build_root` with the folder name `links` (`data\links`, else `%PROGRAMDATA%\LocalLaTeXStudio\links\<12 hex of sha256(user SID)>`, owner-only, refused when it is a link or not this user's). `AppPaths.links: Path | None`, set where `output_root` is set.
- Produces in `links.py`:
  - `make_link(links: Path, name: str, target: Path) -> Path`: creates `links` if missing (refused, `OSError`, when it is not a real folder of this user's), removes a leftover junction named `name`, creates a directory junction `links / name` to `target` (`_winapi.CreateJunction`), reads it back (`os.readlink`, `\\?\` prefix stripped) and compares with `os.path.normcase(os.path.abspath(target))`. Mismatch: removes the link and raises `RuntimeError` (the build then fails as `infrastructure_error`). A failed creation raises `OSError`.
  - `remove_link(link: Path) -> None`: `os.rmdir(link)` only when `os.path.isjunction(link)`; anything else is logged and left.
  - `sweep_links(links: Path | None) -> None`: `remove_link` on every entry; a missing folder is fine.
- Produces in `manager.py`: `_Prepared.link: Path | None = None`.

What `_prepare` does when `unreachable_by_perl(cmd.cwd)` fires:
1. If `paths.links` is None, or `make_link(paths.links, project.id, project_root)` raises `OSError`: today's `path_not_reachable` problem, unchanged.
2. Otherwise rebuild the command with `build_command(link, ...)` (same root, engine, trust, `out_dir`). If `unreachable_by_perl(cmd.cwd)` still fires (a non-ANSI subfolder inside the project), remove the link and return today's problem.
3. Otherwise carry `link` in `_Prepared`. `_run_one` removes it in a `finally` on every exit path, including a blocked or failed preparation.

Paths in problems: `project_relative_file` already resolves names with `realpath`, which follows a junction. The tests below prove an absolute link path maps to the project file; change `_parse` only if they fail.

- [ ] **Step 1: Write the unit tests** (no MiKTeX):
  - `test_make_link_points_at_the_target(tmp_path)`: the link is a junction and `os.path.realpath(link) == os.path.realpath(target)`.
  - `test_make_link_replaces_a_leftover_junction(tmp_path)`.
  - `test_make_link_refuses_a_links_folder_that_is_a_junction(tmp_path)`: `OSError`.
  - `test_make_link_mismatch_removes_the_link(tmp_path, monkeypatch)`: `os.readlink` patched to return another path; `RuntimeError`, no entry left.
  - `test_remove_and_sweep_leave_non_links_alone(tmp_path)`: a real folder in `links` survives the sweep; junctions are gone; their targets keep their files.
  - `test_no_cleanup_enters_a_link(conn, paths, tmp_path)`: a canary folder with `canary.txt`; a junction to it placed inside the project's history folder, previews folder, drafts folder and build output folder; then `forget_project`, `remove_project_output` and `sweep_links`. `canary.txt` still exists after each.
  - `test_link_root_follows_the_build_root_rule(tmp_path, monkeypatch)`: ASCII data gives `data\links`; a non-ASCII data folder gives the ProgramData path ending `links\<12 hex>`.
  - `test_startup_sweeps_leftover_links`: a junction in `paths.links` before `create_app` starts is gone after start-up.
- [ ] **Step 2: Run them.** `.venv\Scripts\python -m pytest -q tests/backend/test_build_links.py`. Expected: FAIL.
- [ ] **Step 3: Implement `link_root`, `AppPaths.links`, `links.py`, the start-up sweep and the manager change.**
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Write the real-build tests**, marked `tex`, skipped on CJK ANSI code pages as the existing Japanese-name tests are:
  - `test_non_ansi_project_builds_through_a_link(monkeypatch, ...)`: a project folder `日本` on C: with `main.tex` inputting `chapters/one.tex`, which has an undefined control sequence on line 3. `studio.build.command.short_path` patched to return its argument, so the folder counts as unreachable. Build with pdfLaTeX. Expected: a PDF in the build folder; a problem with file `chapters/one.tex`, line 3; no entry left in `paths.links`.
  - `test_non_ansi_subfolder_still_not_reachable(monkeypatch, ...)`: an ASCII project with the root at `日本/main.tex`, same patch. Expected: `path_not_reachable`, no entry left in `paths.links`.
  - `test_non_ansi_project_builds_on_a_drive_without_short_names` (parametrized: pdflatex, xelatex, lualatex × bibtex, biber): skipped unless `MYLATEX_TEST_NO83_DIR` is set. Creates `<dir>\日本 <engine> <tool>` with one citation and builds it, no patch. Expected: built, no problems of severity error, no entry left in `paths.links`. Runs in the cloud (Task 8), where D: has no 8.3 names.
- [ ] **Step 6: Run them.** `.venv\Scripts\python -m pytest -q tests/backend/test_build_links.py`. Expected: PASS (the drive test skipped here).
- [ ] **Step 7: Ask the user** whether a FAT32 or exFAT USB stick is at hand for a by-hand check (make a `日本` project on it, open it in a dev copy of MyLaTeX with `--data-dir` in a temp folder, build). If not, the ledger records the FAT/exFAT case as unverified; a failed link already falls back to today's message.
- [ ] **Step 8: Commit.** `feat: build projects with non-ANSI folder names through a junction for one build`.

### Task 3: Browser test harness

**Files:**
- Create: `tests/backend/realserver.py` (moved from `test_flow.py`: `server_env`, `start_server`, `stop_server`, `signed_in_client`, the timeouts)
- Modify: `tests/backend/test_flow.py` (imports from `realserver`)
- Create: `tests/backend/ui/conftest.py`, `tests/backend/ui/test_harness.py`
- Modify: `pyproject.toml` (dev extra `playwright==1.66.0`; marker `browser: drives a real Edge through Playwright`)
- Modify: `docs/LICENCES.md` (a dev-only table: playwright and what it pulls in, versions and licences from `importlib.metadata`)

**Interfaces** (fixtures and helpers in `tests/backend/ui/conftest.py`; every test in `tests/backend/ui` gets the `browser` marker through `pytest_collection_modifyitems` in that conftest):
- `class Studio` with `root: Path`, `data: Path`, `url: str` (session-bearing), `base: str`, `kill() -> None` (hard kill, as `stop_server`), `restart() -> None` (same root and data; the backend reuses `last_port.txt`, so an open window reconnects), `client() -> httpx.Client` (signed in). Fixture `studio(tmp_path) -> Studio`, stopped at teardown.
- `class Edge` with `profile: Path`, `context`, `page`, `kill() -> None`, `close() -> None`. Fixture `edge_factory` returning `open_edge(url: str, width: int = 1366, height: int = 768, scale: float = 1.0) -> Edge`. It uses `sync_playwright().chromium.launch_persistent_context(str(profile), channel="msedge", headless=True, viewport={"width": round(width / scale), "height": round(height / scale)}, device_scale_factor=scale, permissions=["clipboard-read", "clipboard-write"])` and opens `url`. Every Edge is closed at teardown.
- `edge_pids(profile: Path) -> list[int]`: lists `msedge.exe` processes through `powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Select ProcessId,CommandLine | ConvertTo-Json"` and keeps those whose command line contains `str(profile)`.
- `kill_edge(profile: Path) -> int`: `taskkill /PID <pid> /T /F` for each of `edge_pids(profile)`, returns how many. Asserts at least one. `Edge.kill()` calls it.
- `pick_folder(page, path: Path) -> None`: `page.route("**/api/v1/dialog/folder", ...)` fulfilled with `{"path": str(path)}`.
- `editor_text(page) -> str`: the `innerText` of each `.cm-content .cm-line`, joined with `"\n"`.
- `snapshot(folder: Path) -> dict[str, str]` (relative path to SHA-256), as in `scripts/ci/smoke.py`.

- [ ] **Step 1: Install the dependency.** Add `playwright==1.66.0` to the `dev` extra, then `.venv\Scripts\python -m pip install playwright==1.66.0`. Record in `docs/LICENCES.md` each package it added, with version and licence.
- [ ] **Step 2: Move the helpers to `realserver.py`.** Run `.venv\Scripts\python -m pytest -q tests/backend/test_flow.py`. Expected: PASS.
- [ ] **Step 3: Write `test_harness.py`:**
  - `test_edge_opens_the_app(studio, edge_factory)`: the page title is `MyLaTeX` and the project list's New project button is visible.
  - `test_kill_edge_kills_only_its_own_instance(studio, edge_factory)`: two Edges A and B; `A.kill()`; then `B.page.title()` still answers, `edge_pids(A.profile) == []` and `edge_pids(B.profile)` is not empty.
  - `test_pick_folder_opens_a_project(studio, edge_factory, tmp_path)`: a folder with `main.tex`; `pick_folder`; click Open folder; the editor shows `main.tex` and `editor_text` equals its content.
- [ ] **Step 4: Implement the conftest.** Run `.venv\Scripts\python -m pytest -q tests/backend/ui/test_harness.py`. Expected: PASS. If Playwright cannot start `msedge` here, stop and report: spec assumption [A] fails.
- [ ] **Step 5: Commit.** `test: Playwright and Edge harness for browser tests`.

### Task 4: Window sizes, and the project list's 1 px overflow

**Files:**
- Create: `tests/backend/ui/layout.py`, `tests/backend/ui/test_window_sizes.py`
- Modify: `frontend/src/screens/projects/ProjectList.module.css` (or the file the test points at)

**Interfaces:**
- Produces: `layout_faults(page) -> list[str]` in `layout.py`, one line per fault, from one `page.evaluate` script:
  - the document scrolls: `scrollWidth > innerWidth` or `scrollHeight > innerHeight`;
  - a visible `button`, `a[href]`, `input`, `select`, `textarea`, `[role=menu]`, `[role=menuitem]`, `[role=tab]` or `[role=dialog]` whose rectangle reaches outside `[0, innerWidth] × [0, innerHeight]` by more than 0.5 px;
  - such an element cut off by an ancestor whose `overflow` is not `visible` and which does not scroll (an ancestor that scrolls may hide it legitimately).
  - Each line names the element (role or tag, and its accessible name or text, first 40 characters) and the distance in px.

The combinations (module constant `COMBOS`): the six `(w, h, s)` with `ui.scale` 100, plus `(1024, 768, 1.0)` and `(1366, 768, 1.0)` with `ui.scale` 150, set through `PATCH /api/v1/settings` before the page opens. One test per combination: `test_nothing_outside_the_window[<w>x<h>@<s>-ui<scale>]`, marked `tex`.

At each combination, with 8 projects in the list (one with a missing folder) and a built project that has the Problems actions menu: an undefined citation in a project with two `.bib` files gives the "Open .bib file" menu (`frontend/src/problems.ts`, `undefined_citation`):
1. Project list: `layout_faults == []`; then open each visible `[aria-haspopup=menu]` trigger (including the last row's, nearest the bottom edge), assert `layout_faults == []`, press Escape.
2. The dialogs New project, Rename, Delete (from a row's menu), then Escape.
3. Editor of the built project, with the PDF shown, the Problems panel open and a file open: the same check and every menu trigger (Project, Main file, Engine, Compile options, file tree, problem actions); Command palette and Quick open.
4. Settings screen and Unsaved work screen.

- [ ] **Step 1: Write `layout.py` and the test.**
- [ ] **Step 2: Run it.** `.venv\Scripts\python -m pytest -q tests/backend/ui/test_window_sizes.py`. Expected: FAIL with the project list's 1 px overflow, and possibly more.
- [ ] **Step 3: Fix the 1 px overflow** at its source in the CSS. Any other fault: fix it if it is a menu, popover or clipped control; a PDF toolbar on two rows is not a fault. A fix that needs a design change: stop and ask the user.
- [ ] **Step 4: Rebuild the frontend and run it again.** `npm --prefix frontend run build`, then the test. Expected: PASS. Run `npm --prefix frontend test -- --run`. Expected: PASS.
- [ ] **Step 5: Commit.** `fix: project list no longer overflows by 1 px; test menus and popovers at every window size`.

### Task 5: Journeys J1–J5

**Files:**
- Create: `tests/backend/ui/test_journeys.py`

All marked `tex`. Projects are made from text in the test, under `tmp_path`.

- [ ] **Step 1: Write the tests:**
  - `test_j1_open_and_build`: folder `Engineering_Report` with `report.tex` (using `\documentclass{university}`) and `university.cls`. Open it with `pick_folder`. No trust question shows. Ctrl+Enter. The PDF pane shows a page canvas; `report.pdf` exists under `<data>\builds`; `snapshot(project)` is unchanged.
  - `test_j2_fix_an_error`: `main.tex` inputs `chapters/one.tex`, which has `\foo` on line 14. Build: Problems shows `chapters/one.tex:14` with "Undefined control sequence". Click the row: the editor shows `one.tex` with the cursor on line 14 (the status bar's line). Replace `\foo`, Ctrl+S, Ctrl+Enter: the build succeeds. The PDF canvas from the first good build is visible during and after the failed build (build once without the error first).
  - `test_j3_install_a_missing_package`, marked `miktex_install` (opt-in): a document using a package that `kpsewhich --miktex-disable-installer` can't find (the test skips with the package name if it is installed). Build: the problem has an Install action. Click it and approve: the build reruns and succeeds. No dialog other than the app's appears.
  - `test_j4_external_edit_while_unsaved`: type in `main.tex` without saving; write different text to disk. The conflict view offers keep mine, take theirs and save a copy. Save a copy: a new file holds the typed text, `main.tex` on disk holds the external text, and nothing was overwritten.
  - `test_j5_downloaded_project`: a folder with `latexmkrc` holding `$pdflatex = 'echo';`. It opens as Restricted. Build: it succeeds (the rc file was not run), and the banner or problem says the `latexmkrc` was not run and offers Trust this project; clicking it opens the trust dialog.
- [ ] **Step 2: Run them.** `.venv\Scripts\python -m pytest -q tests/backend/ui/test_journeys.py`. Expected: PASS (J3 deselected). A failure that shows an app bug: fix it with a regression test, as in Plan 6a.
- [ ] **Step 3: Ask the user** whether to run J3 now (`--run-miktex-install -m miktex_install`). Run it only with their yes; record the outcome.
- [ ] **Step 4: Commit.** `test: journeys J1 to J5 in a real browser`.

### Task 6: Kill tests and the typing-loss figure (J6)

**Files:**
- Create: `tests/backend/ui/test_kill.py`
- Modify: `tests/backend/ui/conftest.py` (the report)

**Interfaces:**
- Produces in `test_kill.py`: `type_steadily(page, seconds: float, rate_hz: float = 10.0) -> list[tuple[str, float]]` (each character and the `time.monotonic()` after it was typed; the text cycles `"abcdefghij klmnopqrst "`), and `typing_loss(typed: list[tuple[str, float]], restored: str, before: str) -> float`: asserts `restored` is `before` plus a prefix of the typed text; returns 0.0 when all of it survived, else the time of the last typed character minus the time of the last surviving one (or of the start, when none survived).
- Produces in the conftest: `record_typing_loss(scenario: str, seconds: float)`; `pytest_terminal_summary` prints `Typing lost when killed: <scenario> <x.x> s, ... (limit 6.0 s)`, and appends the same line to the file named by `GITHUB_STEP_SUMMARY` when that is set.
- Kill points come from `random.Random(6)`: between 8 and 18 s of typing.

- [ ] **Step 1: Write the tests.** Each opens a project with `main.tex` (`before` = its text), clicks at its end, types, asserts `editor_text == before + typed` right before the kill, then:
  - `test_unit_typing_loss`: no browser; prefix, full survival and non-prefix cases of `typing_loss`.
  - `test_kill_browser_while_typing`: `edge.kill()`. A new Edge on `studio.url`: the editor shows `main.tex` restored and marked unsaved. Loss ≤ 6.0; recorded as `browser`.
  - `test_kill_both_while_typing` (J6): `edge.kill()` and `studio.kill()` together; `studio.restart()`; a new Edge on the new URL. The notice "The app didn't close properly last time. Your unsaved work has been restored." shows; the text is restored and marked unsaved. Loss ≤ 6.0; recorded as `both`.
  - `test_kill_backend_while_typing`: `studio.kill()`, keep typing for 2 s. The red banner shows "Lost contact with the app"; after up to 35 s, Copy unsaved text appears; clicking it puts exactly `"=== main.tex ===\n" + before + typed + "\n"` on the clipboard (`navigator.clipboard.readText()`). `page.close(run_before_unload=True)` raises a `beforeunload` dialog; dismiss it and the page stays open. `studio.restart()`: the banner goes. Wait 2 s, close the Edge normally, open a new one: the restored text gives the loss (expected 0.0); recorded as `backend`.
- [ ] **Step 2: Run them.** `.venv\Scripts\python -m pytest -q tests/backend/ui/test_kill.py -rA`. Expected: PASS and the summary line with three figures. A loss above 6 s is a real finding: stop and report it to the user with the figures, without changing the send interval.
- [ ] **Step 3: Commit.** `test: kill the backend, the browser or both while typing; report the typing lost`.

### Task 7: Every row of the restore table

**Files:**
- Create: `tests/backend/ui/test_restore.py`

Each test: open a project, type a known text into `main.tex`, wait 2 s (past `IDLE_MS`, so the draft is stored), kill the Edge, change the disk as the row says, open a new Edge.

- [ ] **Step 1: Write the tests:**
  - `test_restore_unchanged_file`: disk unchanged. The typed text is in the editor, marked unsaved, with no dialog.
  - `test_restore_draft_equal_to_file`: disk set to exactly the draft's text. The editor shows it, not marked unsaved; the Unsaved work screen lists nothing for the project.
  - `test_restore_file_changed_elsewhere`: disk set to other text. The side-by-side view offers keep mine, take the file and save mine as a copy. Keep mine, then Ctrl+S: the disk holds the typed text.
  - `test_restore_file_deleted`: `main.tex` deleted. The view shows the typed text with Recreate and Discard. Recreate: the file is back on disk with the typed text.
  - `test_restore_folder_missing_then_locate`: the project folder renamed. The project list shows "Folder not found · unsaved work". Locate with `pick_folder` on the new path: the project opens and the typed text is restored.
  - `test_restore_damaged_draft`: the draft file in `<data>` overwritten with bytes that aren't a valid draft (find its path in `backend/studio/files/drafts.py`). The editor shows the disk text with no error dialog; the damaged draft file is still on disk, byte for byte.
- [ ] **Step 2: Run them.** `.venv\Scripts\python -m pytest -q tests/backend/ui/test_restore.py`. Expected: PASS. An app bug: fix with a regression test.
- [ ] **Step 3: Commit.** `test: every row of the restore table through the interface`.

### Task 8: The browser job in the cloud

**Files:**
- Modify: `.github/workflows/checks.yml`
- Modify: `tests/backend/test_wrappers.py`
- Create (git-ignored, for the user): the replay script `.superpowers\sdd\replay-plan-6b.cmd`

**The `browser` job:** `runs-on: windows-latest`, `timeout-minutes: 40`, `shell: pwsh`. Steps: checkout, Python 3.14, Node 22, `./.github/actions/miktex`, a step that fails with a clear message unless `${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe` exists and prints its version, the same install step as `full-suite`, then `python -m pytest -q -rA -m "browser and not unreliable" --basetemp "C:\pb"`.
**`full-suite`:** `-m "not unreliable and not browser"`, and the Backend tests step gets `env: MYLATEX_TEST_NO83_DIR: 'D:\mylatex-no83'` (created by the test) for Task 2's drive test. If Task 1 removed the `unreliable` marker everywhere, drop `not unreliable` from both expressions.

- [ ] **Step 1: Write the failing tests** in `test_wrappers.py` (text checks, as the existing ones):
  - `test_checks_workflow_has_a_browser_job`: a job `browser:` that uses `./.github/actions/miktex` and runs pytest with `-m "browser`.
  - `test_full_suite_leaves_out_browser_tests`: the full-suite pytest line holds `not browser`.
  - `test_workflows_have_no_tabs`: no `\t` in any file under `.github/`.
- [ ] **Step 2: Run them.** Expected: FAIL. Then edit `checks.yml`. Expected: PASS.
- [ ] **Step 3: Run the whole fast set**, `.venv\Scripts\python -m pytest -q -m "not tex"`, and the frontend tests. Expected: PASS.
- [ ] **Step 4: Commit** `ci: browser and kill tests on GitHub's Windows machines`. Write the replay script for branch `plan-6b-browser` in `mylatex-public`. Re-read `checks.yml` against the constraints (no tabs, documented expression functions only, installer off on lookups) and say so. Stop and ask the user to run the script and push.
- [ ] **Step 5: After each push, read the run.** Expected: every job green, with the typing-loss line in the browser job's summary. Record job times and the Edge version in the ledger. Failures: fix, commit, a new replay script, ask again. A job that fails only from MiKTeX's download stall may be re-run once (the action is unchanged, so the cache should be warm; say so if it isn't).

### Task 9: Ledger and project status

**Files:**
- Create: `docs/superpowers/plans/2026-12-12-plan-6b-ledger.md`
- Modify: `docs/superpowers/project-status.md`

- [ ] **Step 1: Write the ledger:** what was built per task; the Task 1 trial counts and whether the quarantine was lifted; the FAT/exFAT outcome; the measured typing loss here and in the cloud; J3's outcome; app bugs found and fixed; runner facts (Edge version, job times); the URL of the green run; parked and deferred findings.
- [ ] **Step 2: Update `project-status.md`:** Plan 6b row and ledger; remove the two parked items and the 1 px overflow from Known open items; the fast set is now `-m "not tex and not browser"`, and how to run the browser tests; "Last updated" date.
- [ ] **Step 3: Commit** `docs: Plan 6b ledger and project status`, write its replay script, and hand back to the user for the merge to `main` in both repositories.
