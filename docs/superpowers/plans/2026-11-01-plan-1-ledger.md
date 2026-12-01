# SDD ledger — plan: docs/superpowers/plans/2026-11-01-plan-1-backend-core.md

Spec: docs/superpowers/specs/2026-11-01-local-latex-studio-design.md
Worktree: C:\Users\<you>\Desktop\mylatex_studio\.claude\worktrees\plan-1-backend-core
Branch: worktree-plan-1-backend-core, branched from main at 079b3ec
User authorised start and git init on 2026-11-01; chose subagent-driven and a separate worktree.

## Pre-flight scan

### Task pairs sharing a file or interface

| Pair | Produces vs consumes | Finding |
|---|---|---|
| 1 → all | conftest fixtures `paths`, `conn`, `project`; AppPaths; StudioError classes | OK. `conn` must close at teardown (see R3) |
| 1 → 4,5 | `connect`, `migrate`, `insert_project` helper defined in Task 4 | OK |
| 2 → 5,6,8,12 | `resolve_in_project(root, rel, must_exist)` | OK, signatures agree |
| 2 → 8 | `validate_name` raising PathOutsideProject; Task 8 test expects PathOutsideProject for name CON | OK |
| 3 → 5,7 | `decode`, `encode`, `Encoding`, `Eol`, NotText | OK |
| 3 → 6 | `classify(rel_path)` | OK |
| 4 → 5 | `atomic_write_bytes`, `hash_bytes`, `record`, `prune`, `clear_draft` | OK |
| 4 → 6 | `TMP_SUFFIX` hidden from tree | OK |
| 4 → 8 | `clear_all_drafts`, `list_drafts`, `write_draft`, `Draft` | OK |
| 5 → 11 | `recent_writes.note`, `was_own` | OK |
| 5 → 12 | `read_text`, `save_text`, TextFile, SaveResult | OK |
| 6 → 12 | `create_entry`, `rename_entry`, `trash_entries`, `build_tree` | OK |
| 7 → 8 | `detect_roots`, `choose_root` | OK |
| 7 → 12 | `detect_roots` route | OK |
| 8 → 12 | Project fields plus `roots`, update, relink, forget | OK |
| 9 → 12 | `resolve_settings`, `update_settings`; route JSON `{value, source, warning}` | OK |
| 10 → 11 | EventHub.publish | OK |
| 10 → 12 | `api_router`, `get_conn`, CSP left alone if already set, Task 12 modifies app.py | OK |
| 10 → 13 | `create_app(paths, token, port)` | OK |
| 11 → 12 | WatchManager `ensure`, `stop`, `stop_all`, `app.state.watch` | OK |

### Each task's internal agreement

| Task | Finding |
|---|---|
| 1 | Agrees. `.gitignore` list omits `.claude/`, which would show as untracked in the main checkout: R1 |
| 2 | Agrees. Tests match the stated rules |
| 3 | Agrees. Mixed EOL deliberately excluded from byte-identical list |
| 4 | Agrees. Prune tests need a stable newest-entry order within one timestamp: R2 |
| 5 | Agrees. Concurrency test opens connections it doesn't close: R3 |
| 6 | Step 5 uses the real Recycle Bin against the "tests touch only tmp_path" constraint: R4 |
| 7 | Agrees. Depth 4 excludes a/b/c/d/e/deep.tex as the test expects |
| 8 | Agrees |
| 9 | Agrees |
| 10 | WebSocket tests as written use a relative `/ws`; Starlette's TestClient may send Host `testserver` and no cookie for that URL, failing the good case: R5 |
| 11 | `started(m)` helper is stated in prose and omitted from most test snippets, deliberately. Agrees |
| 12 | Agrees |
| 13 | Agrees. Reads token from stdout, as specified |

### Rulings before execution

- R1 Ruling: Task 1's `.gitignore` also lists `.claude/` — the harness keeps worktrees under `.claude/worktrees/` in the main checkout, and they must never be committed — cost if wrong: one harmless ignore line.
- R2 Ruling: "newest" in `prune` means ordered by `created_at` then `rowid` — timestamps can tie within a test or a fast save — cost if wrong: an older same-timestamp copy is kept instead, which is safe.
- R3 Ruling: the `conn` fixture closes at teardown, and test code closes any connection it opens, including in the concurrency test — Python 3.13+ reports unclosed sqlite3 connections as ResourceWarning, and the plan requires clean output — cost if wrong: none.
- R4 Ruling: Task 6 Step 5 stands — the plan discloses it to the user, who approved the plan; it's excluded from default runs — cost if wrong: one small file in the user's Recycle Bin.
- R5 Ruling: the WebSocket tests may use an absolute URL such as `ws://127.0.0.1:8765/ws`, or whatever else makes the TestClient send the intended Host and cookie; the assertions and headers stay as written, and the handler's checks must not be weakened to suit the client — the test's intent binds, not its URL spelling — cost if wrong: a test fixture adjustment.

## Tasks

Task 1: minor (deferred): db/__init__.py:120-122 ROLLBACK in except can mask the original error if a script ends its own transaction
Task 1: minor (deferred): connect uses isolation_level=None (autocommit); multi-statement services need explicit BEGIN for atomicity
Task 1: complete (commits 079b3ec..50c38ed, review clean)
Task 2: minor (deferred): pathguard.py:29-30 reserved list lacks CONIN$, CONOUT$ and superscript COM/LPT names
Task 2: minor (deferred): test_pathguard.py no tests for "CON .tex", link/../x, a//b, trailing slash; "dir/" is rejected, so later callers mustn't pass trailing slashes
Task 2: complete (commits 50c38ed..e0d32e7, review clean)
Task 3: minor (deferred): textcodec.py:61-62,82-83 UTF-8 BOM followed by invalid UTF-8 raises NotText rather than opening with non_utf8
Task 3: minor (deferred): textcodec.py:93 EOL tie picks lf, untested; no test of a mixed-EOL file saving with dominant EOL
Task 3: complete (commits e0d32e7..b60e6fd, review clean)
Task 4: minor (deferred): atomic.py:48-52 temp cleanup catches only FileNotFoundError; a PermissionError could mask FileLocked or DiskFull
Task 4: minor (deferred): atomic.py:18-19 winerror 39 and 112 branch untested
Task 4: minor (deferred): history.py:70-72 blob unlink can raise after rows are deleted, leaving an orphan blob
Task 4: minor (deferred): drafts.py:52 rmtree(ignore_errors=True) can silently leave drafts behind
Task 4: minor (deferred): Task 4's new .py files begin with a UTF-8 BOM; strip for consistency
Task 4: complete (commits b60e6fd..3c57111, review clean)
Task 5: Ruling: prune runs inside _save_lock, overriding the plan's "after the lock" order — spec F.4 guarantee 3 binds (previous content is in history before an overwrite), and a forced interleave lost it — cost if wrong: slightly longer lock hold on save.
Task 5: Ruling: after the replace succeeds, clear_draft and prune failures are logged and don't fail the save; save to a directory path raises TargetExists, read of a directory raises NotText — the review's finding left these error choices open — cost if wrong: a stale draft or unpruned history, and a slightly odd error code for an unusual request.
Task 5: minor (deferred): save.py:104,108 raw rel_path is the history and draft key; non-canonical spellings like sub/../main.tex or backslashes miss the draft and split history
Task 5: minor (deferred): save.py:104 each failed attempt on a locked file adds a history row
Task 5: minor (deferred): test_save.py:110-126 concurrency test checks only outcome labels
Task 5: minor (deferred): RecentWrites._key normcases but doesn't resolve; Task 11 must pass resolved paths
Task 5: fix round 1/5 (3 addressed, 0 open — locked read, housekeeping failures, prune under lock; commits 10019a2..c9c8567)
Task 5: minor (deferred): retries on a locked file hold _save_lock for up to about 0.6 s, so other saves queue
Task 5: complete (commits 3c57111..c9c8567, review clean)
Task 6: Ruling: the drive-type check stands as the Recycle Bin guard, and the residual risk is reported to the user as a known limitation rather than blocking — Windows can still delete permanently on a fixed drive with its bin disabled or for a file over the bin's size limit, and neither Send2Trash nor the plan offers a simple check — cost if wrong: a file the user chose to delete skips the Recycle Bin in those configurations.
Task 6: minor (deferred): ops.py:52 dst whose last part is .. gives TargetExists rather than PathOutsideProject
Task 6: minor (deferred): ops.py:55-60,38-46 PermissionError, NotADirectoryError and other OSError stay unmapped, so a folder renamed into itself gives a 500
Task 6: minor (deferred): ops.py:68-77 duplicate or nested paths in one trash request aren't de-duplicated; batch not atomic
Task 6: minor (deferred): ops.py:101-117 an unreadable subfolder or file removed mid-scan aborts the whole tree
Task 6: minor (deferred): test_ops.py:200 unused tmp_path; no tests for missing parent, trashing a folder, case-only folder rename
Task 6: complete (commits c9c8567..dc70554, review clean)
Task 7: minor (deferred): roots.py:117 main.tex match is case-sensitive though Windows paths aren't
Task 7: minor (deferred): roots.py:99,61 comments stripped twice
Task 7: minor (deferred): test_roots.py no tests for hidden or junction skip, file cap, named_after_folder, or includes resolved against the including file's folder
Task 7: complete (commits dc70554..c06fc63, review clean)
Task 8: minor (deferred): registry.py:225-230 relink keeps trust and doesn't re-detect roots, though the new folder may differ — security-relevant, triage at final review
Task 8: minor (deferred): registry.py:198-199 default_root stored non-canonically for ./main.tex or a/../main.tex
Task 8: minor (deferred): registry.py:176-182 a failed registration leaves the created folder behind, so a retry gets TargetExists
Task 8: minor (deferred): registry.py:195-196 trust unvalidated at service level, raw IntegrityError; API must validate; empty name accepted
Task 8: minor (deferred): registry.py:239-241 row deleted before drafts cleared; registry.py:69 dead split; slug length unbounded
Task 8: complete (commits c06fc63..38d1d8a, review clean)
Task 9: fix round 1/5 (2 addressed, 0 open — scope uses project ID, forget clears settings; commits 5bca08e..aea976e)
Task 9: minor (deferred): settings.py:119-127 warning from an invalid global value is lost when a project value overrides it; untested: project-scope corrupt fallback, tex.bin_dir, default_zoom union, rollback
Task 9: complete (commits 38d1d8a..aea976e, review clean)
Task 10: Ruling: add tests for thread-safe publish, overflow, get_conn close and the exact CSP, beyond the plan's list — the plan requires those behaviours, and mutations showed no test could fail on them — cost if wrong: a few extra tests.
Task 10: Ruling: wrap invalid_request detail as {"errors": [...]} without echoing input values, and filter only the StarletteDeprecationWarning about the pinned httpx — the global constraint says detail is object or null, and the plan requires clean output with those pins — cost if wrong: a filter hides one known warning.
Task 10: minor (deferred): events.py:57-62,67 payload isn't validated at publish; non-JSON payload kills subscribers' sockets; payload keys can overwrite envelope keys
Task 10: minor (deferred): app.py:81,86-88 any client frame ends the handler with no close frame
Task 10: minor (deferred): app.py:96-97 broad silent except (WebSocketDisconnect, RuntimeError)
Task 10: minor (deferred): app.py:91 overflow closes with 1008; 1013 would be clearer for Plan 3
Task 10: minor (deferred): body parsing runs before require_session, so malformed anonymous bodies get 422 rather than 401
Task 10: minor (deferred): security.py:75 get_conn annotated bare Iterator; WS tests have no timeout, so a lost event hangs the suite
Task 10: note for Plan 3: writes must use fetch or XHR, not HTML form POSTs (Origin null is refused); launch token stays reusable for the process lifetime
Task 10: fix round 1/5 (3 addressed, 0 open — error envelope, failing tests for named requirements, narrow warning filter; commits 27fc4f2..7bb660a)
Task 10: complete (commits aea976e..7bb660a, review clean)
Task 11: minor (deferred): watcher.py:119-129,143-145 dead watch entries stay in _watches and count against max_projects, so a vanished project can evict a live watch
Task 11: minor (deferred): watcher.py:126,128 ensure joins for up to 5 s under the lock
Task 11: minor (deferred): watcher.py:68-71 an exception in a batch while the root exists kills the watch until the next ensure
Task 11: minor (deferred): watcher.py:100-102 an atomic save reported as added emits a spurious tree_changed; watcher.py:87-88 deleted directories appear as file.changed deleted, so the frontend must tolerate it
Task 11: complete (commits 7bb660a..9c8ffb6, review clean)
Task 12: Ruling: replace the plan's route-walking session test with an explicit (method, path) table of all routes plus a count check — under pinned FastAPI 0.162.0 app.routes holds included-router objects with no path, so the plan's loop checks nothing — cost if wrong: the table must be extended when routes are added, which the count check enforces.
Task 12: minor (deferred): routes_projects.py:50,54,67 empty or relative paths accepted; {path: ""} registered the server's cwd — triage at final review
Task 12: minor (deferred): routes_files.py:138-139,147-148 drafts keyed on raw path; MAIN.TEX and sub/../main.tex make separate drafts, which block forget — triage at final review with Task 5's same finding
Task 12: minor (deferred): routes_files.py:60-61,131-133 one draft with a bad encoding makes GET /drafts return 500, blocking recovery — triage at final review
Task 12: minor (deferred): routes_projects.py:71 SQL in the api layer; move to registry.list_roots
Task 12: minor (deferred): test_routes_projects.py:71-76 missing-project test covers only /tree; no tests for other inline types, 206 headers, route-level trash, lifespan watch stop
Task 12: minor (deferred): routes_files.py:99-101 Range failures (416, 400) bypass the error envelope
Task 12: minor (deferred): routes_files.py:71 populate_by_name makes undocumented {src, dst} work; empty pinned= gives 422; 5000-character path gives 500 from unmapped OSError in ops.py and save.py; Live annotation duplicated
Task 12: note for Plan 3: any PDF shown from raw must go through PDF.js, since Chromium's viewer may refuse under the sandbox CSP
Note: commit trailers say Opus 5.5 per the plan's constraint, though Sonnet subagents wrote most code; tell the user at the end.
Task 12: fix round 1/5 (2 addressed, 0 open — real session route test, 423 for locked raw; commits 55a066f..ead8683)
Task 12: complete (commits 9c8ffb6..ead8683, review clean)
Task 13: Ruling: the real-server test's project lives outside the server's --root, changing the plan's test — the plan placed it inside, which the overlap rule correctly refuses — cost if wrong: none, assertions unchanged.
Task 13: fix round 1/5 (1 addressed, 0 open — log handlers survive uvicorn start; commits ab9b56f..5e227c7)
Task 13: minor (deferred): __main__.py:20-23 free-port bind-and-release race; a failed bind exits after the URL line printed
Task 13: complete (commits ead8683..5e227c7, review clean)
All 13 tasks complete. Final whole-branch review next: MERGE_BASE 079b3ec, HEAD 5e227c7.
Final review: With fixes. 1 Critical, 7 Important, 10 Minor. 262 passed. Full findings: final-fix-brief.md (fix issues 1-8 plus 9-12 of the minors). Other deferred minors stay deferred per the reviewer's triage.
Final: Ruling: relink resets trust to restricted, re-detects auto roots, keeps surviving manual roots, clears a dead default — spec C.6 makes opened folders Restricted, and a relink can point at a different folder — cost if wrong: one extra click to re-trust after a real move.
Final: Ruling: temp file name shortened to .<uuid4hex>.studio-tmp, deviating from the plan — the plan's pattern overflowed 255 characters and blocked saving files with long names — cost if wrong: a stray temp file no longer names its source.
Final: Ruling: GET /drafts works on a missing project, overriding the plan's route rule — drafts may then be the only copy of the work — cost if wrong: none.
Final: Ruling: WebSocket overflow closes with 1013, not 1008 — 1008 is also the auth refusal — cost if wrong: none, no client exists yet.
Final: Ruling: declined items stay as they are, with no change: nested projects allowed; session cookie shared across 127.0.0.1 ports; launch token reusable for the process lifetime; atomic replace drops hidden attributes and custom ACLs and breaks hard links; client encoding field can convert a file on save; mixed EOL normalises to dominant — spec or plan pins each, or none has an integrity effect in Plan 1 — cost if wrong: small, each is recorded for the user or later plans.
Final: Ruling: forget still erases local history, as the plan's test pins, and this goes to the user as a decision — F.2 says "Remove from list only", so a person might expect history to survive — cost if wrong: history for a forgotten project is gone.
Final fix wave: commits 5e227c7..68ae370; scoped re-review: Issues 1-3, 5-9, 11, 12, flow test and docs ADDRESSED; Issue 1 confirmed by probe; Issue 4 and item 10 have residuals; one new Important.
Final: parked — DELETE /draft is a 204 no-op after a case-only rename (routes_files.py:149), leaving a draft that blocks forget — Ruling: real, surfaced to the user at finish rather than a second fix wave, since no later task builds on it yet and forget with discard_drafts is an escape — cost if wrong: discarding every draft in that project to forget it.
Final: parked — Issue 4 residual, a draft file with an escaped lone surrogate or deeply nested JSON still makes GET /drafts 500 — Ruling: real but needs a corrupted file, surfaced to the user — cost if wrong: drafts unreachable until the bad file is removed.
Final: parked — Item 10 residual, a surrogate in path on PUT /draft gives 500; same root as the out-of-scope finding that a surrogate filename kills the watcher and PUT /file gives 500 after writing — Ruling: real, unlikely from a browser client, surfaced to the user; rejecting surrogates in validate_name closes all three — cost if wrong: a watcher stops until the next open.
Final: minor (deferred): watcher.py:89-96,103 a sibling-temp replace by another program gives a spurious deleted and tree_changed for the temp; watcher.py:91 split batch could give false added
Final: minor (deferred): registry.py:229 relink keeps a manual root's old case, and one reached through a junction out of the folder; refuse before Plan 2 builds from it
Final: minor (deferred): registry.py:2 unused import os; unrequested blank-line and trailing-newline changes in the fix wave
Final: minor (deferred): registry.py:162-166, drafts.py:39, history.py:19 mkdir OSError still unmapped; spec F.2 and F.4 don't mention file_operation_failed or TreeNode.unreadable
After merge: the three parked defects were fixed at the user's request, on this branch, with 317 passing, uncommitted pending the user's say. This also closes Task 11's "batch exception kills watch". Remaining limit: a file another program names with a lone surrogate doesn't appear in the tree.
Final: Ruling: the Recycle Bin limitation goes into spec C.6 and to the user directly — the plan's "no code path permanently deletes" isn't strictly true on a fixed drive with its bin disabled or for an over-size file — cost if wrong: as stated.
