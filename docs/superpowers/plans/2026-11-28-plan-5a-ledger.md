# SDD ledger — plan: docs/superpowers/plans/2026-11-28-plan-5a-installable-app.md

Spec (binding): docs/superpowers/specs/2026-11-28-agent-integration-design.md (Part A: §3, §5, §9, §10); interface design 2026-11-08 for UI rules.
Worktree: .claude/worktrees/plan-5a-installable, branch plan-5a-installable, base main ad6da1c.
Go-ahead: user "Approve, subagent-driven" then "Yes, start Plan 5a" (2026-11-28): covers committing design+plan to main, the worktree, setuptools. Merge only on the user's word.

## Pre-flight scan

| Pair / task | Shared file or interface | Finding |
|---|---|---|
| T1 / T2 | backend/studio/cli.py | T1 skeleton (--version, --help), T2 open behaviour. Sequential, OK |
| T3 / T4 / T5 | settings.py, General.tsx | Sequential edits; each adds its own keys/rows. OK |
| T3 / T4 | build root | T4 consumes T3's root; OK |
| T4 self | "open_projects from the session/watch state" | Not defined precisely; see ruling |
| T1 self | version from metadata "mylatex" | Breaks if the name falls back to mylatex-studio; see ruling |
| T2 self | pythonw path | `pythonw.exe` beside sys.executable exists in both the repo .venv and a pipx venv [A: confirm in T1's wheel check] |
| T3 self | Delete/Rename/New project copy | consistent with spec §5.2 (build files are internal) |
| T5 self | notify() from Plan 4b, cancel route | both exist on main. OK |
| T6 self | manual run needs the user | controller step |

Rulings:
- Ruling: "open in a window" for cleanup = projects with an active file watcher (WatchManager, started by POST /projects/open) or a live session window entry — the backend's own notion of an entered project — cost if wrong: a project open in a stale window could be cleared (only build files; rebuilt on next compile).
- Ruling: `studio.__version__` reads the metadata of the distribution named in pyproject (`mylatex`, or `mylatex-studio` if that fallback is used), falling back to pyproject.toml's version from source — cost if wrong: none.

Models: implementers sonnet (T2, T3 opus: cross-cutting); reviewers sonnet; final review opus.

## Progress
Task 1: dispatched (base ad6da1c, implementer ad976ab9e01dff51b, sonnet)
Task 1: implementer DONE, commit 3dd5f40; fast set 1197 passed 1 skipped; PyPI 'mylatex' free (404). Extra: app_version() uses studio.__version__. Concerns: stale backend/studio/web shadows frontend/dist from source; worktree .venv not editable-installed.
Task 1: review ✅ spec, Approved. ⚠️ wheel check: in the report (wheel built, contains studio/web/index.html, mylatex --version in a throwaway venv).
Task 1: minor (deferred): stale backend/studio/web shadows frontend/dist from source (build_package.py could clean up after the wheel); _default_frontend_dir alias; editable-install version stale until reinstall; setup.cmd pip failure reported as a dependencies failure; build_package picks newest wheel by mtime
Task 1: complete (commits ad6da1c..3dd5f40, review clean)
Task 2: dispatched (base 3dd5f40, implementer a082fcf2c42550dc3, opus)
Task 2: implementer DONE, commit 18c95a2; frontend 324, fast set 1207 passed 1 failed (test_clean_during_a_running_build_is_refused_and_touches_nothing — passes alone 3/3, untouched code; flaky). Spawn lives in instance.start_backend; old subfolder-refusal registry test replaced (spec 6.1); ?open= stays in URL; detached pythonw -m studio relies on editable install (manual check).
Task 2: review ❌ (one gap), Needs fixes. Important: start_backend has no handling for a missing pythonw.exe (traceback). Risks a (?open= security), b (open_project callers), d (window flow) OK.
Task 2: minor (deferred): ?open= left in URL after open; file path reported as "folder doesn't exist"; import order in instance.py; no ?open= tests for overlap/missing folder
Task 2: fix round 1/5 (2 addressed, 0 open; commits 18c95a2..9d4b0ff)
Task 2: minor (deferred): cli catches all OSError on spawn (a permission error would be reported as a missing pythonw)
Task 2: complete (commits 3dd5f40..9d4b0ff, review clean)
Task 3: dispatched (base 9d4b0ff, opus)
Task 3: implementer DONE, commit d45b632; frontend 330, fast set 1235 passed 1 skipped. ACL via ctypes winacl.py. Deviations: build_root -> Path|None; reasons 'not ascii'/'too long'/'not yours'/'not available'; banner dismissal persisted. Concerns: user-set output_root=old Compiled PDFs gets marked folders deleted on forget; TOCTOU on ProgramData; non-ASCII account untested on real account; .gitignore 'build/' (Task 1) hides backend/studio/build files.
Task 3: review ❌, Needs fixes (opus). Important: (1) a pre-upgrade stored general.output_root becomes the Build folder and forget/delete plain-delete its marked folders — against §5.2 "left alone"; banner suppressed for that case; (2) .gitignore `build/` (Task 1) matches backend/studio/build/ (new source files silently ignored).
Task 3: Ruling: one-time migration on the first start of this version (marker file in data dir): a stored global general.output_root is removed (so the new build root applies), and its old folder is treated like `<program>\Compiled PDFs` — left alone and named by the old_output_folder banner (detail path = that folder) — spec §5.2 protects earlier PDFs and §9 says the setting is replaced — cost if wrong: a user who deliberately chose a build folder before has to choose it again (the banner tells them where the old one is).
Task 3: minor (deferred): fallback note shown every time not once; no frontend wording for build_folder_unset; banner-order test doesn't dismiss the first banner; _same_path false "not yours" for 8.3/subst PROGRAMDATA; config imports private _MAX_OUT; old_output_folder splits a constants block
Task 3: fix round 1/5 (5 addressed, 0 open; commits d45b632..6d36db9). Old folder remembered in <data>\build-root-migrated (config.migrated_output_root, legacy_output_folders).
Task 3: Ruling: carry to Task 4 — cleanup excludes legacy_output_folders, and choosing a Build folder that overlaps a legacy folder is refused by the setting's validation ("That folder holds PDFs from an earlier version; choose another.") — closes the delete/prepare_output gap the re-review found — cost if wrong: a user can't reuse the old folder as the build folder.
Task 3: minor (deferred): marker written but setting delete fails → no rerun; app.py `old_output =old_output_folder(` spacing; routes_builds import order
Task 3: complete (commits 9d4b0ff..6d36db9, review clean)
Task 4: dispatched (base 6d36db9, sonnet)
Task 4: implementer DONE, commit e94d73e; fast set 1257 passed 1 skipped, frontend 332. Concerns: no UI for build.keep_days/max_mb; size(root=) for custom folder; clearing under run_if_no_build; orphan previews not cleaned; sparse-file size test.
Task 4: review ❌, Needs fixes. Important: no Settings UI for build.keep_days / build.max_mb (§5.2 "adjustable in Settings > General"). Confirmed for the round: a just-built project not open in a window can lose its fresh build to the post-build cleanup (Plan 5b agent builds with no window make this real); orphan-removal race with a project registered mid-clean; ⚠️ after-build hook reached on every worker exit path.
Task 4: minor (deferred): manager lock held during rmtree (latency only); orphan preview dirs not cleaned; skipped post-build run not retried
Task 4: fix round 1/5 (4 addressed, 0 open; commits e94d73e..bc33377). Implementer ran one python text-replace via Bash (edit only, no pytest/TeX).
Task 4: minor (deferred): after-build Thread.start() unguarded in the worker finally (thread exhaustion only); cancel test timing-based; small window after the orphan re-check
Task 4: complete (commits 6d36db9..bc33377, review clean)
Task 5: dispatched (base bc33377, sonnet)
Task 5: implementer DONE, commit 93abe5b; fast set 1276 passed 1 skipped, frontend 340. Concerns: SettingRow overrideWith prop; project override can't say 'project folder' over a custom global folder; Save PDF always shown (disabled before good build); Save-as cancel on PDF pane unmount; locked-file test relies on os.replace.
Task 5: review ✅ spec, Approved. ⚠️ download.ts imports: build passed after deletion (none left); save_picker bundled (setuptools packages.find includes all of studio).
Task 5: minor (deferred): any PermissionError reported as file_locked ("open in another program"); missing-folder message says "Choose another in Settings" even for the project folder; project override can't pick "project folder" over a custom all-projects folder except by typing its path; backslash root stem edge case (shared with open-pdf); PdfPane unmount posts cancel in folder mode too
Task 5: complete (commits bc33377..93abe5b, review clean)
Final review + audit/wheel check dispatched in parallel (opus).
Final review (opus): With fixes. No Critical. Important: (1) _only_owned_folders true for empty folders → cleanup/orphan pass deletes empty user folders in a user-chosen Build folder; (2) installed app doesn't know the source folder's old Compiled PDFs (paths.root = <venv>\Lib): no banner, and that folder can be chosen as Build folder and cleaned; (3) missing tkinter → dialogs fail with no next step; (4) build_package.py leaves backend/studio/web (shadows frontend/dist) and build/ (stale wheels). Minors worth the wave: setuptools >=77 for SPDX licence; ?open= left in URL; DialogBusy names the requested not the open dialog.
Final: Ruling: (a) removal requires the slug folder itself to carry the marker (no "only owned folders" pass for empty trees); (b) a Build folder that is an existing non-empty folder is refused ("Choose an empty folder or a new one; Studio deletes old build files in it."); (c) legacy output roots are also derived from stored build records on the first start of this version (parents of recorded output/log paths outside the new build root) and kept in the migration record, and every source-folder run records its program folder there too — protects pipx-first upgrades — cost if wrong: an empty-folder requirement for the Build folder setting.
Clean-install check + audit (opus): package check FAIL — P0: wheel lacks studio/db/migrations/*.sql → clean install stops with "no such table: builds". Steps 1-3, 5, 6 passed (after patching SQL into the scratch venv). Audit 17/20, P0/P1 none; P2: Clear gives no feedback; old-PDFs banner returns after Dismiss until restart; input borders <3:1; Rename preview strikethrough only. "Ask" Save-as untested (real dialog).
Final fix wave dispatched (base 93abe5b, opus): final-fix-brief.md P0, I1-I5, m1-m5. Audit P2s input-border contrast and Rename strikethrough → status open items.
Final fix wave: DONE_WITH_CONCERNS, commits d7e4b23 9a44207 a4de9f4 12fed9e fd056c5; frontend 342 (one SettingsScreen test failed once under load, reruns pass); clean install PASSES (wheel has migrations; app/status 200). I3 not done: build records hold no output/log paths (only pdf_preview_path in data\previews), so old Compiled PDFs can't be derived.
Final: parked — I3 (installed app can't locate the source folder's old Compiled PDFs) — Ruling: the deletion risk is closed by I2 (an existing non-empty folder can't become the Build folder, and cleanup only removes marked slug folders); only the banner is missing for pipx-first upgrades; tell the user where their old PDFs are — cost if wrong: a pipx-first upgrader isn't told where old PDFs are (nothing is deleted).
Final fix wave re-review (opus): P0, I1, I2, I4, I5, m1-m5 ADDRESSED; I3 parked; no new Critical/Important (commits 93abe5b..fd056c5).
Final: minor (deferred): Build-folder content check unguarded for an unlistable folder (500); a previously used Build folder with only Studio's marked folders is refused on switching back; "Nothing to clear" reason shown also when the cache is empty; packaging test needs a git checkout
Manual run with the user (2026-11-28): pipx install of the wheel on the laptop, mylatex in a copy of a project, compile, Save PDF ask + always, Build files size + Clear, rerun mylatex — user: "everything works".
