# MyLaTeX: Project Status

Last updated 2026-12-19. Read this first when resuming work.

## Where things stand

| Item | State |
|---|---|
| Spec | Approved: `docs/superpowers/specs/2026-11-01-local-latex-studio-design.md` |
| Plan 1, backend core | Merged to `main` at `070792a`; 317 tests pass, 1 excluded |
| Plan 1 ledger | `docs/superpowers/plans/2026-11-01-plan-1-ledger.md`: rulings and every deferred finding |
| Plan 2, build and diagnostics | Merged to `main` on 2026-11-02 and squashed into one commit; the ledger's commit hashes refer to the pre-squash history. 1054 tests pass, 1 skipped, about 18 minutes |
| Plan 2 ledger | `docs/superpowers/plans/2026-11-01-plan-2-ledger.md`: rulings, deferred findings, the follow-up list and two install incidents |
| Plan 3, workflow backend | Merged to `main` on 2026-11-07 and squashed into one commit; the ledger's commit hashes refer to the pre-squash history. 1222 tests pass, 1 skipped, 3 deselected (opt-in), about 13 minutes. Design: `docs/superpowers/specs/2026-11-07-user-workflow-design.md` |
| Plan 3 ledger | `docs/superpowers/plans/2026-11-07-plan-3-ledger.md`: rulings, deferred findings and the final-review fix wave |
| Real Recycle Bin test | Run with the user's approval on 2026-11-07: `test_delete_sends_folder_and_output_to_recycle_bin` passed; both temporary `proj` folders (project and its output) are in the user's Recycle Bin |
| Damaged database | The user decided on 2026-11-07 to keep the automatic restore of the newest good backup, with a notice |
| Interface spec | Approved: `docs/superpowers/specs/2026-11-08-interface-design.md` (Plan 4a core loop, Plan 4b recovery and management) |
| Plan 4a, interface core | Merged to `main` on 2026-11-18 and squashed into one commit; the ledger's commit hashes refer to the pre-squash history on branch `plan-4a-interface`. 13 tasks, a final review, one fix wave, the manual run with the user (2026-11-17) and four fixes from it. Frontend 216 tests; backend fast set 1155 passed, 1 skipped |
| Plan 4a ledger | `docs/superpowers/plans/2026-11-08-plan-4a-ledger.md`: rulings, deferred findings, the manual run and its fixes |
| Plan 4b, recovery and management | Merged to `main` on 2026-11-21 and squashed into one commit; the ledger's commit hashes refer to the pre-squash history on branch `plan-4b-interface`. 7 tasks plus Task 6b (added), a final review and one fix wave, all reviewed; the manual run with the user (2026-11-21, on a copy of a project) passed. Frontend 322 tests; backend fast set 1191 passed, 1 skipped (one timing test, `test_parenthesis_heavy_log_is_linear`, can fail under CPU load and passes alone) |
| Plan 4b ledger | `docs/superpowers/plans/2026-11-08-plan-4b-ledger.md`: rulings, the user's session decision, deferred and parked findings |
| Agent integration design | Approved 2026-11-28: `docs/superpowers/specs/2026-11-28-agent-integration-design.md` (Part A installable app and PDF saving, Part B agent bridge and review, Part C wrappers and publishing) |
| Plan 5a, installable app | Merged to `main` on 2026-11-28 (`e4edaa0`) and squashed into one commit: 5 tasks, whole-app checks, a final review and one fix wave, all reviewed; a clean `pip install` of the wheel starts; the manual run with the user (`pipx install` on this laptop) passed. Frontend 342 tests; backend fast set 1287 passed, 1 skipped |
| Plan 5a ledger | `docs/superpowers/plans/2026-11-28-plan-5a-ledger.md`: rulings, deferred and parked findings |
| Plan 5b, agent bridge | Built on branch `plan-5b-agent-bridge` (2026-11-29): 8 tasks, whole-branch checks, a clean-install check of `mylatex mcp`, a final review and one fix wave, all reviewed; the manual run with the user (Claude Code on a copy of a project) passed. Frontend 407 tests; backend fast set 1498 passed, 1 skipped |
| Plan 5b ledger | `docs/superpowers/plans/2026-11-29-plan-5b-ledger.md`: rulings, the user's licence decision (PSF, MIT-0), deferred and parked findings |
| Plan 5c, publishing | Done on `main` (`e450054`): Claude Code plugin, Gemini CLI extension, Codex note, MIT licence, README, public snapshot flow and `release.yml`. The public repo is `falahi1/mylatex`; the MCP Registry entry is published |
| Releases | 0.1.0 (Plan 5c), 0.1.1 (`use_project` tool for agents started above several projects), 0.1.2 (menus stay inside the window), 0.1.3 (builds started from Git Bash no longer use MSYS Perl), 0.1.4 (2026-12-14: the app fixes and interface fixes found by Plan 6, and the first release through the cloud checks and the local release check), 0.1.5 (2026-12-15), 0.2.0 (2026-12-19: Phase 2a, jumps between source and PDF and PDF search; minor bump for the first Phase 2 feature). All on PyPI as `mylatex` and in the MCP Registry |
| Plan 6, release checks | Design: `docs/superpowers/specs/2026-12-11-plan-6-release-checks-design.md`. Split into 6a, 6b and 6c |
| Plan 6a, cloud checks | Merged to `main` in both repositories on 2026-12-12 (fast-forward, the plan's commits kept) and pushed to `mylatex-public`: `checks.yml` (build, six smoke jobs, full suite on GitHub's Windows machines), `scripts/ci/smoke.py`, a cached provisioned MiKTeX, and `release.yml` publishing only the wheel that passed. It found and fixed six real app bugs. Fast set 1660 passed. After the merge, a by-hand run against 0.1.2 failed only `smoke-bash` (the Git Bash Perl bug), and a by-hand `release.yml` run passed every check and skipped publishing (see the ledger) |
| Plan 6a ledger | `docs/superpowers/plans/2026-12-11-plan-6a-ledger.md`: runner facts, rulings, the app bugs found, CI lessons, the user's caching decision, parked and deferred findings |
| Plan 6b, browser and kill tests | Merged to `main` in both repositories on 2026-12-13 (fast-forward, the plan's commits kept): real-Edge journeys J1 to J5 (J3 opt-in), window sizes, kill and restore tests, a `browser` job in `checks.yml`, a retrying project rename, and builds of non-ANSI-named projects through a one-build junction. Typing lost when killed: 4.8 to 5.0 s (browser or both), 0.0 s (backend), limit 6.0 s. It found and fixed interface layout faults, two app bugs seen only on the runner (the asset MIME type, the elevated folder owner), two test waits that were too short there, and an older race in a build test's wait. Cloud run all green: https://github.com/falahi1/mylatex/actions/runs/49150078236. Fast set 1706 passed; frontend 429 |
| Plan 6b ledger | `docs/superpowers/plans/2026-12-12-plan-6b-ledger.md`: what was built, trial counts, typing-loss figures, J3, app bugs, user decisions, cloud runs and the deferred minors still to triage |
| Plan 6c, local pre-release check | Merged to `main` in both repositories on 2026-12-14 (fast-forward, the plan's commits kept): `scripts/release_check.py` and its tests, and `docs/releasing.md` now requires it before tagging. Fast set 1759 passed. First full run by the user before the merge passed in 37.5 min (OneDrive test skipped: OneDrive not running); the run for 0.1.4 passed with every part run (frontend 429, backend 1878 passed and 8 skipped, browser 25, OneDrive 1) |
| Plan 6c ledger | `docs/superpowers/plans/2026-12-14-plan-6c-ledger.md`: what was built, rulings, checks made, the final review and its fixes, the first real run and the deferred minors (all follow-up) |
| Plan 7, tidy-up before Phase 2 | Merged to `main` in both repositories on 2026-12-14 (fast-forward, the plan's commits kept): 11 tasks, a final review and one fix wave, all reviewed. A reconnect re-watches the project by id (`POST /projects/{id}/watch`) so a removed project never comes back; draft retries back off to 30 s; a failed TeX check says so; the package install dialog stays open until the install ends; PDF zoom keeps the place; PDF text can be selected and copied (journey J6); tall menus scroll; the interface fixes for items 9 to 14. Parked for Phase 2 by the user: typing lost when another window removes the project, and PDF search. Fast set 1762 passed, 2 skipped; frontend 461 tests; browser 26 passed; build clean. The release check before the merge passed in 33.8 min (frontend 461, backend 1881 passed and 8 skipped, browser 26; OneDrive test skipped: OneDrive not running) |
| Plan 7 ledger | `docs/superpowers/plans/2026-12-14-plan-7-ledger.md`: what was built, rulings, checks made, the Task 10 outcome, the final review and its fix wave, and the deferred minors (all follow-up) |
| Phase 2a, source and PDF | Merged to `main` and released as 0.2.0 on 2026-12-19; built on branch `worktree-phase-2a-source-and-pdf` (2026-12-18, base `2614f37`): 8 tasks, each reviewed (one fix round for Tasks 2, 4, 5 and 6); then a whole-branch review (With fixes) and one fix wave (a damaged file's oversized number gave a 500; the SyncTeX cache holds one build per project; the file is checked and indexed whole and pages built on first use, first jump on a dense 200-page file about 0.4 s against 2.1 s; route jumps tidied; stale matches after a rebuild cleared). Ctrl+click in the PDF opens the source line (1 s flash); Ctrl+Alt+J or the Show in PDF button boxes the cursor's line (fades in about 2 s); PDF search (Search button or Ctrl+F in the PDF pane, "N of M"). SyncTeX data is kept beside each stored PDF and parsed in the backend, checked against MiKTeX's `synctex` for pdfLaTeX, XeLaTeX and LuaLaTeX (0 differences on text). Journey J7 and the window-size checks added. Fast set 1802 passed, 2 skipped; frontend 521 tests; real SyncTeX suite 10 passed; browser 30 passed before the fix wave, J7 after it; build clean |
| Phase 2 order | Decided by the user on 2026-12-19: 2c (builds and errors) next, then 2d (files), then 2e (editor language). **2b (never lose work: autosave, auto-compile, Plan 7 section 11, History diff) is not done**; the user decides at the end of Phase 2 whether to do it. See `docs/superpowers/specs/2026-12-18-phase-2-split-design.md` |
| Phase 2c, builds and errors | Merged to `main` on 2026-12-20 and released as 0.3.0 on 2026-12-21; built on branch `worktree-phase-2c-builds-and-errors` (base `0e775c8`): 10 tasks, each reviewed (one fix round for Tasks 2, 6, 8 and 9), then a whole-branch review with one fix wave (Rulings 14 to 17). Design `docs/superpowers/specs/2026-12-19-phase-2c-builds-and-errors-design.md`, plan `docs/superpowers/plans/2026-12-19-phase-2c-builds-and-errors.md`. Main files with named build profiles (engine, bibliography mode, extra arguments with a Restricted allow list, job name, limits) picked from the top bar's Main file › Profile control and edited in a dialog, each build from a profile snapshot in its own folder; the PDF pane, Problems and the log follow the selection; Use XeLaTeX or LuaLaTeX on a fontspec failure, with Undo; explanations for 20 errors; unused files marked in the tree. To raise with the user: latexmk cannot choose BibTeX or Biber (both modes mean "always run"), and unicode-math is not installed. Both settled in Phase 2c.1. Journey J8 and the window-size checks of the new control added. Fast set 2050 passed, 2 skipped; 2c `tex` tests 113 passed, 2 skipped; frontend 569 tests; browser 39 passed (J3 opt-in); build clean. Ledger: `docs/superpowers/plans/2026-12-19-phase-2c-ledger.md` |
| Phase 2c.1, 2c follow-ups | Decided by the user on 2026-12-21, on `main`, released as 0.3.1 on 2026-12-21. (1) The Bibliography choice is Automatic, Always or None: latexmk cannot choose BibTeX or Biber (the document does), so the two old modes, which both meant "always run", became one; migration 0005 rebuilds `build_profiles` (its CHECK changes), keeps every build's `profile_id` and rewrites stored snapshots. (2) unicode-math installed in MiKTeX with the two packages it needs to build (`lm-math` for XeLaTeX, `lualatex-math` for LuaLaTeX), approved by the user. Its real pdfLaTeX message ("Cannot be run with pdftex!") differed from the hand-built excerpt, so Use XeLaTeX or LuaLaTeX did not show for it; the parser now knows it, with a test from the real log. (3) A main file added or deleted by another program (an agent's shell, Explorer) now refreshes the Main file menu's missing mark (`file.tree_changed` re-reads the project). (4) The originality of the 20 explanations in `diagnostics/explain.py` is for the user to check. Checks: fast set 2051 passed, 2 skipped; `tex` unicode-math, bibliography-mode and two-profile builds 21 passed, no skips; frontend 570 (5 timeouts under load in untouched files, which passed when rerun alone); build clean |
| Phase 2a ledger | `docs/superpowers/plans/2026-12-18-phase-2a-ledger.md`: what was built, rulings, oracle results and allowed differences, timings, checks made, the colours as seen in Edge and the deferred minors and the final review with its fix wave |

The backend compiles projects and reports problems over HTTP and WebSocket, and covers the daily workflow (below). The Plan 4a interface gives the daily loop in the browser, and Plan 4b adds recovery and management (below).

## Plan 3 (workflow backend)

- App data (database, backups, drafts, settings) now lives in `%LOCALAPPDATA%\LocalLaTeXStudio`; `--data-dir` overrides it. Tests point `LOCALAPPDATA` at a temp folder.
- `setup.cmd` prepares the environment; `Start Studio.cmd` starts the app.
- New endpoints under `/api/v1`: `GET /app/status` (previous exit, notices, data dir), `POST /app/quit`, `GET/PUT /session`, `GET /drafts` (all projects, including orphans), `POST /projects/{id}/drafts/check`, `PUT /projects/{id}/draft`, file import with Replace, Keep both or Skip, and a native folder dialog (child process). Compile honours `% !TEX root` and `% !TEX program`, with save-all before compiling.
- Startup order: database recovery (a damaged `app.db` is renamed and the newest good backup restored, notice `database_restored`), then migrate, then backup. Drafts of projects unknown to the restored database are adopted when the folder is opened again. `tests/backend/test_flow.py::test_crash_and_restore_flow` covers this with real server processes.
- Perl probe: latexmk without Perl exits 1 with MiKTeX's message "could not find the script engine 'perl'".
- Open manual checks: (1) the folder dialog appears in front of the Edge window; (2) the real Recycle Bin test for project delete (`--run-recycle-bin`), awaiting the user's approval.

## Plan 4a (interface core)

- React and TypeScript with Vite in `frontend/`; the backend serves the built `frontend/dist` with the existing CSP. CodeMirror 6, PDF.js, Zustand, Lucide icons and bundled fonts; every package and licence is in `docs/LICENCES.md`.
- Built: app shell with the Graphite tokens in light and dark (an AA contrast test covers every text pair), project list with New project, Open folder and their checks, editor with file tree, tabs, saving and drafts, session and draft restore with the conflict and deleted-file views, compile with the four build states, Stop and the build log, Problems with filters, actions and editor markers, and the PDF pane. Backend additions: `ui.font`, `ui.scale`, the `settings.changed` event, window layout in the session, `POST /builds/{id}/open-pdf` for Open in reader, and `POST /dialog/folder/cancel`. The backend starts on the last run's port (`last_port.txt` in app data) when it is free, so a window left open reconnects after a restart; otherwise it picks a free port, and `--port` overrides both. After 30 s out of contact the red bar offers **Copy unsaved text**.
- Throwaway audit (2026-11-13, Impeccable `audit` on a temp data folder and two temp projects, 1400x900 and 1024x768, light and dark): 15/20 before fixes; P0 none; two P1 fixed (Compile's shortcut hint contrast; the Windows folder dialog left open after the app's dialog closed). Four P2 and five P3 remain open (P2s under Known open items).
- Manual run with the user (2026-11-17, on a copy of a real project): compile, break and fix, the red bar after killing the backend, **Copy unsaved text**, and restart with restore all worked. Fixes from it: long lines wrap (`editor.wrap`, on by default, applied live); a missing `\end{document}` is one plain problem at the end of the root file, excerpts stop before TeX's memory statistics, and the "Fatal error occurred" row is dropped when another error is listed; an unwritable port file no longer stops start-up; the start page is sent with `Cache-Control: no-cache`, because Edge had kept running a cached copy of the old interface after an update.

## Plan 4b (recovery and management)

- Built: project Rename, Duplicate, Remove from list and Delete (Recycle Bin, drafts checkbox); the Unsaved work screen (Copy text and Discard on every row, including orphan and missing-folder drafts); file history (History tab, read-only view, Restore); the Settings screen (all sections, All projects / This project scope, project-resolved editor values; autosave and auto-compile shown as "Not available yet", Phase 2); remaining banners and bottom-right notices; Add files from Explorer (one clash question per batch, failures listed until closed); an "updated, Reload" banner that waits for drafts before reloading.
- Backend additions: `GET /drafts/{project_id}`, `DELETE /drafts/{project_id}?path=`, `POST /app/open-log`, `POST /app/open-data-dir`, `POST /app/open-old-data-dir`, `version` and `ui_build` in `/app/status`, `checked_at` in TeX status, `project_override` on each setting, a `projects.changed` event, and `/assets` served even when the interface is built after start-up.
- **Session across restarts (user decision 2026-11-19):** the session secret is kept in `session.key` in the app-data folder, so a window left open reconnects after a backend restart. Trade-off accepted: a stolen cookie keeps working across restarts until that file is deleted.
- Throwaway audit (2026-11-19, Impeccable `audit`, temp data folder and projects): 14/20; P0 none; both P1 fixed (unsaved dot clipped at 1024 px; focus lost after screen changes). Eight P2 and six P3 remain (P2s under Known open items).

## Plan 5b (agent bridge)

- AI agents connect with `mylatex mcp` (a stdio MCP server on the official `mcp` SDK, 2.3.0). In Claude Code: `claude mcp add mylatex -- mylatex mcp` in the project folder. Ten tools: project info, read, search (plain text), changes since, propose edit (exact text), create file, compile, problems, build log, pending changes; descriptions about 800 characters in total.
- Agent routes under `/api/v1/agent` take only the agent token (`agent.key` in app data), refuse any Origin header and never the cookie; browser routes never take the token. Agent compiles always run Restricted.
- Edits to closed files go to disk with the previous text in History; edits to a file open in any tab of any window go to that window's buffer. Every change is recorded (`agent_changes` table), shown as a coloured block with a bar (agent, time, reason, Keep, Undo, Show old) and listed in the **Changes** tab; Undo restores exactly the agent's block or refuses. Changes made by other programs to a clean open tab are marked "Changed by another program".
- **Licence decision (user, 2026-11-29):** PSF (pywin32) and MIT-0 (cffi), pulled in by the SDK, are accepted.

## OneDrive folders (branch `onedrive-folders`, 2026-11-30)

- Done: projects inside a OneDrive folder now work. Three behaviours:
  - The watcher skips a cloud-only ("Free up space") file instead of reading it, so it is no longer downloaded straight back. Only an added or deleted file still changes the tree.
  - When OneDrive can't fetch a file, the message says the file couldn't be downloaded, with its project-relative path.
  - OneDrive conflict copies (a file renamed with the computer's name) are recognised; a notice says so and offers Compare.
- Real check: `tests/backend/test_onedrive_real.py` (marker `onedrive`, excluded by default) creates a throwaway `mylatex-test-<hex>` folder in `%OneDrive%`, frees up a file with `attrib +U -P`, runs the real watcher for 8 s and asserts the file is still cloud-only; the folder goes to the Recycle Bin afterwards. It skips when OneDrive isn't set or running. Run it with `-m onedrive --run-onedrive`. It passed with the guard in place and failed with the guard removed.

## Working agreements with the user

- Implementation of each plan needs their explicit go-ahead. Approving a spec or plan doesn't authorise the next stage.
- Workflow: `superpowers:writing-plans`, their review, then `superpowers:subagent-driven-development` in a separate worktree. They chose subagent-driven for Plan 1 and said to start Plan 2 the same way.
- Commit or merge only when they say so. They approve merges to `main` at the end.
- Installing anything into their MiKTeX needs their approval first.
- Their LaTeX folders must not be touched by tests or tools.

## Decisions they made

- Build a custom app they own, rather than configure VS Code.
- The app's name is MyLaTeX (decided 2026-11-30); `mylatex` is the command and the package. Internal names (the `studio` Python package, `LocalLaTeXStudio` app-data folder) are unchanged.
- Might open-source later: permissive core, with AGPL or GPL parts behind removable boundaries, and a licence record at `docs/LICENCES.md`.
- Build output never goes into a LaTeX project. Since Plan 5a (decided 2026-11-28) builds go to a hidden, size-limited folder in app data (`%LOCALAPPDATA%\LocalLaTeXStudio\builds`, or an owner-only ASCII fallback under ProgramData), and **Save PDF** puts copies where the user chooses (ask each time, or always one folder). Before that, output went to `<program folder>\Compiled PDFs\<Project>\`; that folder is left alone and named by a banner.
- Cloud checks cache a provisioned MiKTeX (decided 2026-12-12), because MiKTeX's own downloader stalls on some runner VMs. Push `main` before a release so the cache is warm.
- Python and FastAPI backend with a React frontend, in one process at localhost.
- Forgetting a project erases its local history and settings in the app, and never touches its files.

## Running the code

- `setup.cmd` creates `.venv` in the repository root and builds the frontend; Studio runs from `main`. The old plan worktrees were removed on 2026-11-19 (their branches are kept), and their git-ignored working notes are in `.superpowers\sdd\`. The tests need a short temp path; a long `--basetemp` makes some fail with `path_too_long`.
- Python 3.14; pinned packages are in `pyproject.toml`.
- Test: `<venv>\Scripts\python -m pytest -q` from the repository root, in PowerShell, never Git Bash.
- Fast set, without real MiKTeX or a browser: `<venv>\Scripts\python -m pytest -q -m "not tex and not browser"`. Tests that install a package, use the real Recycle Bin or create a folder in the real OneDrive run only with `--run-miktex-install`, `--run-recycle-bin` or `--run-onedrive`, whatever `-m` says.
- Browser tests (Plan 6b; need the installed Microsoft Edge and a built frontend): build the frontend first, then from PowerShell `<venv>\Scripts\python -m pytest -q -m browser`. Each test starts its own Edge with a temporary profile and prints the typing lost for each kill scenario. J6 (Plan 7) selects and copies PDF text, also in dark mode. J7 (Phase 2a) jumps between the source and the PDF and searches the PDF. J3 (installs a real package into MiKTeX) is left out unless you add `--run-miktex-install`.
- Release check (Plan 6c), before tagging a release: `.venv\Scripts\python scripts\release_check.py` from PowerShell; see `docs/releasing.md`.
- Serve: set `PYTHONPATH=backend`, then `python -m studio --root <dir>`. `--data-dir <folder>` keeps a trial run away from the real `%LOCALAPPDATA%\LocalLaTeXStudio`.
- Frontend, from the repository root in PowerShell: tests `npm --prefix frontend test -- --run` (461 tests on `main`, about 200 s; 521 tests on the Phase 2a branch); build `npm --prefix frontend run build` (type check, then `frontend/dist`, which the backend serves). Rebuild after a frontend change before serving.

## Facts about this laptop that the build code depends on

Tested on 2026-11-01. MiKTeX 25.3 per-user install, latexmk 4.86a, Biber 2.20. Full evidence is in the spec's appendix.

- **Never run TeX lookups without disabling the installer.** Use `--disable-installer` on engines and `--miktex-disable-installer` on `kpsewhich`. Until 2026-11-02 `[MPM]AutoInstall` was 2 (ask), which opened a blocking dialog even for `kpsewhich natbib.sty`.
- **The user set MiKTeX auto-install to Never on 2026-11-02**, after a review build installed `fontname`: pdfLaTeX and XeLaTeX start `miktex-maketfm` for a missing font without passing on `--disable-installer`, and no per-run switch exists. With Never, a missing font fails in a few seconds with no dialog. The app warns on every build if the setting isn't Never; never change it from code.
- MiKTeX's `latexmk.exe` launcher strips literal `"` from its arguments, so a tool path with a space breaks the build unless it is passed through latexmk's `-e` code (done on `main`). This laptop's MiKTeX path has no space.
- **Never run compiles from Git Bash.** Under it, BibTeX couldn't find the project's bibliography, and MiKTeX installed an unrelated package to supply a same-named file.
- Standard compile command: spec section C.4. All three engines with both bibliography tools pass.
- `--max-print-line=10000` works for pdfLaTeX and XeLaTeX. LuaLaTeX rejects it and wraps lines.
- Biber fails if the output path has a non-ASCII character; a space is fine.
- latexmk's exit code 0 doesn't mean citations resolved. Never set `BIBINPUTS`.
- Killing latexmk orphans the engine, so kill through a Job Object.
- Project `latexmkrc` runs as Perl unless `-norc` is passed.
- `miktex packages remove` needs `--package-id-file`.
- Plan 1 tests, and once a Plan 2 run, left a small `main.tex` in the user's Recycle Bin, disclosed to them.
- `fontname` was installed by a Plan 2 review build on 2026-11-02; keeping or removing it is the user's call.

## Known open items

- Plan 2 follow-ups: the rest of the list is at the end of the Plan 2 ledger. (The spaced MiKTeX path item is fixed on `main`: every tool path goes through latexmk's `-e` code.)
- OneDrive: no open item; the manual and real checks are recorded above.
- Deferred Plan 1 findings: see the ledger. Relevant to Plan 2: `registry.py:229` relink keeps a manual root reached through a junction; refuse it before building from it.
- Roadmap renumbered again (2026-11-28): Plans 5a, 5b, 5c are the installable app, the agent bridge and publishing; integration and crash tests are Plan 6.
- Plan 6 split (2026-12-12) into 6a cloud checks, 6b browser and kill tests, 6c local check.
- Plan 6a: deferred minors are in the Plan 6a ledger. (Its two parked items, the rename retry and non-ANSI builds on drives without 8.3 names, were done in Plan 6b.)
- Plan 6b: FAT and exFAT drives were not tested for the non-ANSI junction; the deferred minors (triaged at the final review, all left as follow-up) are in the Plan 6b ledger. Fixed after the merge (2026-12-13): a `links` folder made by an elevated run (owned by Administrators) is now taken over by the user before use instead of being refused. The `browser` job now gates releases (`release.yml` runs `checks.yml`).
- Plan 6c: during a long part the release check's screen moves only once per full line of pytest dots, and its log file is written in blocks, so a running check can look stuck for minutes. The deferred minors are in the Plan 6c ledger.
- Plan 5b open items: `mylatex mcp` takes about 3 s to start (the SDK imports a web server); under agent apps built on the Python MCP SDK, a Studio the bridge started stops when the agent quits (Claude Code, Gemini CLI unaffected). The rest are in the Plan 5b ledger.
- Plan 5a open items: an installed (pipx) copy can't find the source folder's old `Compiled PDFs` (build records hold no output paths), so pipx-first upgraders get no "earlier PDFs" banner (nothing is deleted there); the Save-as "ask" mode was checked only in the manual run. The rest of the deferred minor findings are in the Plan 5a ledger.
- Installing: `scripts\build_package.py` builds the wheel into `dist\`; `pipx install <wheel>` gives the `mylatex` command. pipx was installed for the user's Python on 2026-11-28 with their approval, and 0.1.4 from PyPI is installed with it on this laptop (2026-12-14).
- Phase 0 checks still open: the real-project test set (the rest of the spec's table is closed).
- Plan 4a audit leftovers (P2): the PDF toolbar wraps onto two rows at normal window sizes (checked again in Plan 7: nothing clipped or overlapping, allowed by the Plan 6b rules, no change).
- Spec section "Notes for Plan 2 and Plan 3" lists contracts later plans must honour.
- From the Plan 4a manual run: the missing-`\end{document}` wording is confirmed only for pdfLaTeX. (The new-version reload and the project override of `editor.wrap` were done in Plan 4b.) The rest of the deferred minor findings are in the Plan 4a ledger.
- Typing lost when another window removes or deletes the project: removing or deleting a project in one window while typing in it in another can lose up to about 5 s of unsent typing in that window. Parked for Phase 2, design in the Plan 7 design section 11 (`docs/superpowers/specs/2026-12-14-plan-7-tidy-up-design.md`). It belongs to sub-plan 2b, which is set aside until the end of Phase 2 (2026-12-19), so the gap stays open until then.
- PDF search: done in Phase 2a (merged, released in 0.2.0 on 2026-12-19). Selecting and copying PDF text is done (Plan 7).
- Plan 4b audit leftovers: the Delete dialog wording (the audit that criticised it was not kept, so nothing to act on). The rest of the audit's P2s were fixed in Plan 7; full list in the Plan 4b ledger and audit.
- Plan 4b deferred minors: see the Plan 4b ledger (focus after Restore this version; create and open don't publish `projects.changed`; dismissed notices stay dismissed until reload; and the per-task lists).
- Plan 7: the deferred minors, grouped by task, are in the Plan 7 ledger (all follow-up). Rotated (landscape) PDF pages: the text layer has no rotation rules, so a selection on them can be misplaced.
- The documented fast set (`-m "not tex and not browser"`) still starts real latexmk/pdflatex runs (about 12, seen 2026-11-18), so it is not free of MiKTeX.
