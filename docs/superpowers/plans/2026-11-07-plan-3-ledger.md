# SDD ledger — plan: docs/superpowers/plans/2026-11-07-plan-3-workflow-backend.md

Spec: docs/superpowers/specs/2026-11-07-user-workflow-design.md (binding) + 2026-11-01 blueprint.
Worktree: .claude/worktrees/plan-3-workflow-backend, branch worktree-plan-3-workflow-backend, started at b3e1e3e (main).
User approved plan + subagent-driven on 2026-11-07 and said "Start Plan 3 now" (covers docs commit b3e1e3e and worktree).

## Pre-flight scan

| Pair / task | Produces vs consumes | Finding |
|---|---|---|
| T1 → T3, T13 | `start_server(root, data_dir=None)`, `_env` helper in test_flow.py | T1 test_main also needs the env helper: Ruling below |
| T2 → T4 | T2 sets `app.state.notices`; T4 route reads it | consistent (plan fixed before commit) |
| T2 → T13 | backup after migrate on every start | T13 relies on first-start backup predating the project: consistent |
| T3 → T4 | T3 switches to `uvicorn.Server`; T4 `request_exit` sets `should_exit` | consistent |
| T4 → T5 | `check_tex_on_start` kwarg added T4 (no-op), used T5; conftest `app` fixture passes False from T4 | consistent |
| T4 ↔ T6, T7, T10 | `routes_app.py` created T4, extended T6/T7/T10 | consistent order |
| T1, T6, T8, T9 ↔ registry.py | `_check_folder_allowed` gains data overlap (T1) then project overlap + `exclude_id` (T8); T9 calls with exclude_id; T6 adds adopt call in `_register` | consistent |
| T6 → T9 | `record_project` used by rename | consistent |
| T6 → T13 | `project.info` written on draft PUT; `all_drafts` known=False | consistent |
| T4, T6, T7, T11, T12 ↔ routes_files.py | each adds routes; T4 wraps put_draft in `working()`, T6 adds record_project in same route | consistent; implementers must keep both |
| T4, T12 ↔ manager.py | `busy()` (T4), engine precedence (T12) | independent |
| T1, T8, T10 ↔ errors.py | AppDataNotWritable, NoTexFiles, DialogBusy | independent |
| T1 self | tests vs code: `default_paths(root, data)`, `check_writable`, exit 2 | agrees |
| T2 self | agrees |
| T3 self | agrees; Step 4 runs setup.cmd against existing .venv (network pip) |
| T4 self | agrees |
| T5 self | Step 1 probe runs latexmk --version with Perl hidden; AutoInstall Never, no file lookup: allowed |
| T6 self | agrees |
| T7 self | agrees |
| T8 self | may require edits of existing tests that open overlapping folders: plan says report each |
| T9 self | one recycle_bin test run once with --run-recycle-bin (plan-approved; leaves a temp folder in the user's Recycle Bin, to report) |
| T10 self | agrees |
| T11 self | agrees |
| T12 self | agrees |
| T13 self | agrees |

Ruling: the subprocess env helper lives in tests/backend/test_flow.py as `server_env()` and test_main/test_instance import it (the plan names it `_env`; a leading underscore can't be imported cleanly across test modules) — cosmetic — costs a rename if wrong.

## Progress
Task 1: dispatched (BASE b3e1e3e, implementer sonnet)
Baseline (fast set at b3e1e3e, run while Task 1 implementer was editing): 942 passed, 1 skipped, 1 failed — test_tex_guard parse SyntaxError, most likely from a half-written file during Task 1 edits; Task 1's own fast-set run must show it passing
Task 1: implementer DONE_WITH_CONCERNS (4a0b521; fast set 949 passed — so the baseline tex_guard failure was the concurrent-edit artifact). Concerns: --open MessageBox untested (by design); trailer kept as Opus 5.5 per constraints. Session restarted after this; resuming at Task 1 review.
Task 1: minor (deferred): __main__ default_data_dir()/resolve outside try (KeyError if LOCALAPPDATA unset)
Task 1: minor (deferred): unwritable message blames data folder even if root/output creation failed
Task 1: minor (deferred): --open MessageBox branch untested (could monkeypatch ctypes.windll)
Task 1: complete (commits b3e1e3e..4a0b521, review clean)
Task 2: dispatched (BASE 4a0b521, implementer sonnet)
Task 2: implementer DONE_WITH_CONCERNS (68b0db5; 7 tests, fast set 956 passed). Concern was only the trailer (Opus 5.5 is correct per session attribution). Review dispatched.
Task 2: minor (deferred): backup failure (disk full/locked) aborts startup; should log + backup_failed notice
Task 2: minor (deferred): failed backup may leave a partial app-*.db counting toward keep; write temp then rename
Task 2: minor (deferred): microsecond backup names could collide; reset notice and -wal/-shm move untested
Task 2: complete (commits 4a0b521..68b0db5, review clean)
Task 3: dispatched (BASE 68b0db5, implementer sonnet)
Task 3: implementer DONE_WITH_CONCERNS (140e58b). setup.cmd ran OK (exit 0). Concerns: tex_guard allow-set gained instance.py (Popen for Edge only); two brief tests adjusted (create data/ first; wait for lifespan to rewrite instance.json); unit tests green on first run (TDD order).
Ruling: instance.py may import subprocess (allow-listed in test_tex_guard) because it launches only Edge, never a TeX tool — the guard's purpose is TeX processes — costs a weaker guard if instance.py ever grows a TeX call.
Task 3: minor (deferred): probe uses default ProxyHandler (system proxy could intercept 127.0.0.1) — use ProxyHandler({})
Task 3: minor (deferred): no direct test that a crashed holder's lock doesn't block (Task 13 hard-kill+restart covers it)
Task 3: minor (deferred): window thread gives up silently after 30 s; open_window exception unreported under pythonw
Task 3: complete (commits 68b0db5..140e58b, review clean)
Task 4: dispatched (BASE 140e58b, implementer sonnet)
Task 4: implementer DONE_WITH_CONCERNS (d2ceeb6; 12 new tests; fast set 972+1 fail fixed (route table), re-ran subset 77 passed). Concerns: ws window_opened/closed and __main__ wiring untested.
Task 4: review Needs fixes — Important: ws window_opened/closed untested. Sent fix round 1 (plus atomic marker write per constraint, await cancelled watchdog).
Task 4: minor (deferred): __main__ wiring and Quit-to-process-exit untested (Task 13 flow covers)
Task 4: fix round 1/5 (3 addressed, 0 open; commits d2ceeb6..1d4798c)
Task 4: minor (deferred): awaiting the watchdog re-raises a non-cancel exception and would skip shutdown cleanup (marker left → false unclean)
Task 4: complete (commits 140e58b..1d4798c, review clean)
Task 5: dispatched (BASE 1d4798c, implementer sonnet)
Task 5: implementer DONE (2d4a64d; fast 980 passed; real MiKTeX test_tex_env+test_build_real 73 passed).
Task 5 probe: latexmk --version without Perl on PATH -> exit 1, stderr 'MiKTeX could not find the script engine perl which is required to execute latexmk' with a remedy line. Clear; spec message unchanged.
Task 5: minor (deferred): GET during startup check starts a duplicate 120 s check; add in-flight guard
Task 5: minor (deferred): failed startup check publishes nothing; cache not invalidated on tex.bin_dir change (Re-check by design)
Task 5: complete (commits 1d4798c..2d4a64d, review clean)
Task 6: dispatched (BASE 2d4a64d, implementer sonnet)
Ruling: an adopted orphan draft that collides with an existing draft is kept as '<hash>.json.orphan' (not '.orphan.json' as the plan says), because list_drafts globs *.json and would list it as a live draft — keeps it on disk unlisted — costs a manual recovery step if wrong.
Task 6: implementer DONE_WITH_CONCERNS (9693d59; fast 996 passed). No RED evidence (impl before tests). Adoption called from open_project/create_project after _register.
Ruling: a draft whose text can't be encoded is still 'restore' when the disk file is unchanged (Unencodable only skips the drop test) — the edits return to the editor and the save will then report the encoding problem; nothing is lost — costs a confusing save error if wrong.
Task 6: review Needs fixes — Important: repeated orphan collision overwrites earlier .orphan copy (unsaved text loss). Fix round 1 sent with: free orphan names, guard adoption errors, marker failure must not block draft, ensure_ascii project.info, missing tests, style.
Ruling: put_draft logs and continues if record_project fails, then writes the draft (the plan orders marker-before-draft without saying what a marker failure does) — saving the user's text outranks the marker — costs an unmatched draft after a later database loss if wrong.
Task 6: minor (deferred): drop-check vs concurrent put_draft race can clear a newer draft (narrow window); conflict has no reason field; project_name not type-checked; leftover orphan folder loses its marker when it holds a subfolder; TDD red step skipped
Task 6: fix round 1/5 (5 addressed, 1 open — test style misplaced; plus hardening: keep orphan project.info after a failed move, guard unlink/record_project; commits 9693d59..95df7ce). Round 2 sent.
Task 6: fix round 2/5 (3 addressed, 0 open; commits 95df7ce..5e85b7f)
Task 6: minor (deferred): drafts.py one blank line before clear_all_drafts (pre-existing)
Task 6: complete (commits 2d4a64d..5e85b7f, review clean)
Task 7: dispatched (BASE 5e85b7f, implementer sonnet)
Session restarted mid-Task 7 (partial uncommitted work in tree); resumed the same implementer.
Task 7: implementer DONE_WITH_CONCERNS (74e5629; covering 95 passed; fast 1023 passed, 1 failed: test_routes_builds::test_create_app_starts_no_thread_but_the_lifespan_does).
Controller check: that test fails deterministically when its file runs, both at HEAD and at 5e85b7f (pre-Task-7, exported tree) — not caused by Task 7. Likely Task 5's new test in the same file leaks a 'read' thread. Reopened as a Task 5 finding; fix dispatched to the Task 5 implementer in parallel with the read-only Task 7 review.
Task 7: minor (deferred): load_session lets OSError (PermissionError, replace failure) through → GET /session 500; catch, log, return None
Task 7: minor (deferred): chunked session PUT read fully before size check; malformed content-length int()
Task 7: complete (commits 5e85b7f..74e5629, review clean)
Task 5 follow-up: 17f94eb — root cause: two older lifespan tests called create_app with default check_tex_on_start=True, starting the real tex-check (real MiKTeX processes, installer off) that outlived the test. Fix passes False. Fast 1024 passed. Re-review dispatched.
Task 8: dispatched (BASE 17f94eb, implementer sonnet)
Task 5 follow-up: re-review clean (74e5629..17f94eb).
Task 5: minor (deferred): lifespan tex-check daemon thread never joined at shutdown (can outlive app/test)
Task 8: implementer DONE (e3caf2e; fast 1034 passed). Existing tests changed only to confirm no-tex folders.
Task 8: minor (deferred): create_project mkdir runs every call; default-dir comparison not resolve()d (junction edge); no route test for overlaps_project 400
Task 8: complete (commits 17f94eb..e3caf2e, review clean)
Task 9: dispatched (BASE e3caf2e, implementer sonnet). Told NOT to run the real Recycle Bin test: the user was promised a check-in before it.
Task 9: implementer DONE_WITH_CONCERNS (7cd1274; 18 new tests; fast 1052 passed). recycle_bin test written, not run (deselected). No RED capture.
Task 9: review Needs fixes — Important: leftover output folder blocks rename with false output_locked. Fix round 1 sent (+ live guard on rename, best-effort record_project, log undo failures, watcher-path assert).
Ruling: a duplicate is named after its folder ('<folder> copy'), not the display name — after Section 2's rename-moves-folder rule the two match; folder name is what Windows shows — costs a differently named copy if a project was renamed via PATCH only.
Controller check: run_if_no_build refuses running and queued builds of the project (manager.py:360-368), so the rename contract holds.
Task 9: minor (deferred): send2trash import placement; private _drive_type/_DRIVE_FIXED imported from ops — make a public helper; no test that history survives rename
Task 9: fix round 1/5 (5 addressed, 0 open; commits 7cd1274..41aec88)
Task 9: minor (deferred): other OSError from output rename now a 500 (race only)
Task 9: complete (commits e3caf2e..41aec88, review clean) — PENDING: the real Recycle Bin test (test_delete_sends_folder_and_output_to_recycle_bin, --run-recycle-bin) awaits the user's approval; ask at the end.
Task 10: dispatched (BASE 41aec88, implementer sonnet)
Ruling: studio/dialogs/__init__.py may import subprocess (added to test_tex_guard's allow-set) because it starts only the Python tkinter picker child, never TeX — costs a weaker guard if that module ever grows a TeX call.
Task 10: implementer DONE (99cb14f; 10 tests; fast 1069 passed).
Task 10: minor (deferred): pass --title=/--initial= as single argv items (leading '-' breaks argparse); stderr tail in failure detail; OSError branch untested
Task 10: complete (commits 41aec88..99cb14f, review clean)
Task 11: dispatched (BASE 99cb14f, implementer sonnet)
Task 11: implementer DONE_WITH_CONCERNS (9e68093; 14 tests; fast 1084 passed). No RED run. Notes: trash-then-replace window for non-source replace; external create race; private helper imports.
Ruling: on upload Replace, 'text file goes to history' means classify()=='source' (.tex/.cls/.sty/.bib…); .txt/.csv/.md data files go to the Recycle Bin instead — the brief says source and the old copy stays recoverable either way — costs one extra Recycle Bin restore step for data files if wrong.
Task 11: minor (deferred, FINAL REVIEW SHOULD FIX): replace race re-trashes a target that appeared mid-copy without re-checking the Recycle Bin drive (permanent-delete risk on a no-bin drive)
Task 11: minor (deferred): upload replace never prunes history; trash-then-replace window leaves neither file if replace fails; replace-time lock untested; redundant _finalize_lock; import order
Task 11: complete (commits 99cb14f..9e68093, review clean)
Task 12: dispatched (BASE 9e68093, implementer sonnet)
Task 12: implementer DONE_WITH_CONCERNS (c4f8158; fast 1097 passed). Incident: implementer first ran the fast set (not tex) from Git Bash, breaking the PowerShell-only rule. Controller checked MiKTeX logs: the newest installs are the user-approved float/placeins at 12:58Z today; nothing installed since. No harm; to disclose to the user.
Task 12: review Needs fixes — Important: magic program read from unvalidated request root before the path guard (escape/UNC/device). Fix round 1 sent (+ public read_prefix, small tests).
Task 12: minor (deferred): save_all loses the saved list on a non-Conflict error mid-way (brief-mandated; frontend must re-sync hashes); duplicate items conflict on 2nd save; magic-root cycle drops both; lone-CR files
Task 12: fix round 1/5 (3 addressed, 0 open; commits c4f8158..5ff4f41)
Task 12: minor (deferred): test_build_manager import order
Task 12: complete (commits 9e68093..5ff4f41, review clean)
Task 13: dispatched (BASE 5ff4f41, implementer sonnet)
Task 13: implementer DONE (8eb950c; e2e flow passes; FULL SUITE 1211 passed, 1 skipped, 3 deselected in 11:16). Trailer wrong (Sonnet 5.5 instead of Opus 5.5) — to fix.
Task 13: minor (deferred): e2e test doesn't assert draft path or note old session project_id; loose 200/204; status says Done + not merged
Task 13: note: commit 8eb950c has trailer 'Claude Sonnet 5.5' instead of 'Claude Opus 5.5' (fixable only by rewriting history, e.g. a squash at merge)
Task 13: complete (commits 5ff4f41..8eb950c, review clean)
Final review: dispatched (b3e1e3e..HEAD, opus)
Final review: With fixes. Important: upload Replace re-check permanent-delete race; proctrace reads redirected LOCALAPPDATA so MiKTeX-log security evidence is empty; startup failures invisible under pythonw (backup fatal). Fix wave (final-fixes.md, 11 items incl. recommended: proxy, safer replace order, drop race, duplicate cleanup/live guard, watchdog, relaunch retry, delete order) dispatched (BASE 8eb950c, opus).
Ruling: damaged database is auto-restored from the newest good backup with a notice (spec section 9 says 'offer') — no window exists at startup to ask; the damaged file is kept — costs one user-visible restore choice if wrong; flagged for the user.
Fix wave: DONE (931e058; covering 300 passed; fast 1111 passed; test_build_security 24 passed x2, MiKTeX-log evidence now non-empty). Choices: no warning field (aside .studio-old left on trash failure, logged); drop race → conflict; to_thread for busy; startup failure exit code 4.
Fix wave: re-review clean (8eb950c..931e058), all 11 addressed.
Final: minor (deferred): external create between aside-rename and replace can be overwritten; restore imports drafts._file; leftover backup .studio-tmp never cleaned; _setup_logging before the startup try.
Full suite re-run on 931e058 started (controller).
Full suite on 931e058: 1222 passed, 1 skipped, 3 deselected in 12:42. Plan 3 complete; awaiting the user's merge choice and decisions.
