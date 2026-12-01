# SDD ledger — plan: docs/superpowers/plans/2026-11-01-plan-2-build-and-diagnostics.md

Spec: docs/superpowers/specs/2026-11-01-local-latex-studio-design.md
Worktree: C:\Users\<user>\Desktop\mylatex_studio\.claude\worktrees\plan-2-build-and-diagnostics
Branch: worktree-plan-2-build-and-diagnostics, from main at a3f6467
User approved on 2026-11-01: starting Plan 2, subagent-driven, separate worktree, the docs commit, and the one natbib install in Task 2 Step 6.

## Pre-flight scan

### Task pairs sharing a file or interface

| Pair | Produces vs consumes | Finding |
|---|---|---|
| 1 → 2,4,8,9 | error classes; `AppPaths.previews`; migration | OK |
| 2 → 4,5 | `clean_env`, `run_tool` | OK |
| 2 → 8,9 | `require_tex`, `tex_status`, `install_for_file`, `refresh_package_database` | OK |
| 2 guard → 2,3,5,10 | guard fixture vs `--version` calls in `tex_status` and real latexmk | Guard as written would refuse `latexmk --version`: R1 |
| 3 → 7 | `JobProcess` API | OK |
| 4 → 7 | `CompileCommand(argv, cwd, env, out_dir, job_name)` positional in Task 7 tests | Agrees |
| 4 → 5 | `build_command` used by `make_corpus.py` | OK |
| 4 → 8,9 | `output_dir_for`, `prepare_output`, `clean_output`, `check_path_limits`, `MARKER` | OK |
| 5 → 6,8 | `Problem`, `parse_log`; categories extended by 6 and 8 | OK, noted in plan |
| 6 → 8 | `parse_blg`, `merge_problems`, `classify`, `counts` | OK |
| 7 → 8 | `run_build`, `RunOutcome`, `parse_pass` | OK |
| 8 → 9 | `BuildManager`, store functions | Task 9's fake needs to replace the runner on a manager create_app built: R2 |
| 9 → existing | `API_ROUTES`, `forget`, `forget_project`, lifespan | Manager thread vs fixtures: R3 |
| 10 → all | real runner | OK |

### Each task's internal agreement

| Task | Finding |
|---|---|
| 1 | Agrees. Plan 1 tests expecting version 1 are named for updating |
| 2 | Guard text and tests agree after R1 |
| 3 | Agrees |
| 4 | `build_command` tests use a project folder that doesn't exist: R4 |
| 5 | Agrees. `test_huge_log_is_capped_quickly` needs a fast line loop; review loop is the net |
| 6 | Agrees |
| 7 | Agrees |
| 8 | Agrees. Helper fixtures are named in the plan |
| 9 | Agrees after R2, R3 |
| 10 | Agrees. Trusted latexmkrc test is the named exception to source hashing |

### Rulings before execution

- R1 Ruling: the guard exempts any tool called with only `--version` — tex_status must read versions, and `--version` looks nothing up [T] — cost if wrong: none.
- R2 Ruling: `BuildManager` exposes a public, assignable `runner` attribute, and `manager.hub` — Task 9's fixture must swap the runner on the manager create_app built — cost if wrong: a slightly wider interface.
- R3 Ruling: `create_app` runs `mark_interrupted` at creation and starts the manager's worker in the lifespan startup, stopping it on shutdown, instead of starting it in create_app — tests build apps without a lifespan, and a thread started there would leak — cost if wrong: none; a server always runs the lifespan.
- R4 Ruling: `build_command` doesn't check that the project or root exists; the manager checks with must_exist — the plan's unit tests call it with no folder on disk — cost if wrong: none.

## Tasks

Task 1: Ruling: commit trailers keep "Claude Opus 5.5", as the plan's constraint says, though Sonnet subagents write most code; the user is told at the end — the plan they approved names it — cost if wrong: an attribution line.
Task 1: minor (deferred): test_db.py blank-line style; 0002_builds.sql no trailing newline; severity CHECK untested
Task 1: complete (commits a3f6467..bf78b1e, review clean)
Task 2: U5 closed: natbib installed once via kpsewhich with the installer enabled, no dialog, log shows one package.
Task 2: minor (deferred): conftest.py:251 bare assert in guard; string args and executable= not inspected; no positive-path or xelatex, lualatex, biber guard tests
Task 2: minor (deferred): invoke.py:153 run_tool accepts any argv, so installer rule is enforced only by the test guard; consider a runtime check
Task 2: minor (deferred): env.py:75 package_db_ok True when the list command timed out or failed; invoke.py:166 communicate with no timeout after taskkill; tex_status lets OSError out
Task 2: minor (deferred): test_tex_env.py:295,306 depend on MiKTeX being installed but carry no tex marker; refresh_package_database untested
Task 2: complete (commits bf78b1e..a0666e2, review clean)
Task 3: Ruling: the memory test's child code splits 'alloc'+'ated', changing the plan's test — the traceback echoes the source line, so the plan's assertion failed even though the cap worked — cost if wrong: none.
Task 3: note: the two commits for this task are wip commits the user asked for mid-task; the plan's commit message wasn't used. Memory cap tested with a Python child only; Task 10's TeX run doesn't exercise it.
Task 3: minor (deferred): jobobject.py:150 close() wait has no timeout, and :134 kill_tree ignores TerminateJobObject's result; could hang only if termination silently fails
Task 3: minor (deferred): jobobject.py:112 private Popen._handle; narrow KeyboardInterrupt window; assignment and resume failure paths untested; memory_limit_hit heuristic reports a hit for a job peaking at 95% and exiting 0, so consumers must also check failure
Task 3: complete (commits a0666e2..4abac97, review clean)
Task 4: fix round 1/5 (2 addressed, 0 open — output_dir_for containment, raw string in test; commits e68be5d..8c88da2)
Task 4: minor (deferred): outputs.py:122 out_dir existing as a file raises FileExistsError; dangling directory symlink unlink may fail; _is_link checks only the final component; unknown trust raises bare ValueError, so callers validate first
Task 4: complete (commits 4abac97..8c88da2, review clean)
Task 5: Ruling: a missing package's line stays null rather than guessed, waiving NFR-8 for that one category for now, and the user is told — the log gives no source line, only a later Emergency stop line; the manager could scan \usepackage later — cost if wrong: the user finds the \usepackage line by hand.
Task 5: minor (deferred): logparser.py:149,131 macro name comes from the l.N line, wrong when the name is inside an expansion; golden test compares four fields only; make_corpus.py:26 duplicates LUA_WRAP_WIDTHS
Task 5: note for Task 8: implementer reports \include{dir/f} needs dir inside the output folder; latexmk created it in earlier tests [T]; Task 10 test_output_goes_to_the_output_folder checks it
Task 5: fix round 1/5 (5 of 6 groups addressed, finding 4b open, 6 new; commits 0437aa7..008be30); findings for round 2 in task-5-findings-2.md
Task 5: Ruling: a bare name with a space, or with no extension, counts as an error line if its block has l.N with the same N — otherwise real errors vanish under -file-line-error, while plain \typeout text rarely has l.N — cost if wrong: an odd false error when \typeout text is followed by an l.N with that number.
Task 5: minor (deferred): logparser.py:31 dotted folder with a space files warnings under the short name; :104,:120-123 linear in stack depth on adversarial input; existing odd false errors (tab-led Lua traceback, see a/b.c:3:, www.example.com:8080:, [1] ./a.tex:3:); backslash path after a width-79 line; unbalanced prose becomes a file (cost of accepted bare-name deviation)
Task 5: fix round 2/5 (6 of 6 addressed, 1 Important and 3 Minor new; commits 008be30..249f858); findings for round 3 in task-5-findings-3.md
Task 5: Ruling: the width 79/80 guard on a next line starting ) stays, though it breaks a real wrap with ) exactly at the boundary — a wide line followed by ) is far more common — cost if wrong: a wrong file name or a popped file on that one column.
Task 5: Ruling: an error message with its own empty line before the standard blank loses its l.N — it needs \GenericError{} with an empty prefix or ^^J^^J, and no corpus log has it — cost if wrong: that error shows no line number.
Task 5: minor (deferred): adversarial 20 MiB of a b:3: x lines takes 72 s at 1354796, was 9.6 s at 008be30, still linear, no real log has them; l.N over 12 lines after an odd-named error line, and File ended with a parent-file l.N, stay dropped
Task 5: fix round 3/5 (4 of 4 addressed, no new Critical or Important; commits 249f858..1354796)
Task 5: minor (deferred): logparser.py:135 an odd-named error is lost if its block has a rare line that looks like a stop (column-0 help line in parens, one-space (foo) line, active ( or [); :112 a file open with 2+ leading spaces no longer stops a block with no l.N; :264 macro comes only from the l.N text, so the real indented_paren error says just "Undefined control sequence." though the log names \bad; :221-225 rest-of-line rule swallows any next line; make_corpus.py:78 comment says the argument starts with (, it is \bad (left; odd-named second error isn't a lookahead stop
Task 5: note: 39+3 corpus logs pass; the ! form of multi-line errors is covered by unit tests only, because compiles use -file-line-error
Task 5: complete (commits 8c88da2..1354796, review clean)
Task 6: Ruling: bib_warning stays as a warning and makes a build succeeded_with_warnings, and it joins the plan's category list — a missing field shows in the printed references, unlike an overfull box — cost if wrong: builds with incomplete .bib entries always show a warning state.
Task 6: Ruling: BibTeX errors with no location are reported as a bib_error with null file and line, using the log's error count, raising the reviewer's Minor to Important — a bibliography that failed must not look clean — cost if wrong: one extra generic problem.
Task 6: note for Task 8: pdf_exists must mean a PDF written by this build, not a leftover; a missing or unreadable .log must become an error problem; read .blg and .log with errors="replace"; test_matrix expects succeeded for BibTeX projects, so its .bib entry must be complete (bib_warning)
Task 6: minor (deferred): result.py:106-107 location branch unreachable from real input; two .blg entries for one key with no log entry stay duplicated; BibTeX warnings with a location on the next line get none
Task 6: fix round 1/5 (4 of 4 addressed; commits 28a9cf4..450de75)
Task 6: note: Biber temp line = .bib line is inferred from one fixture; the two unlocated BibTeX error texts have no saved real log
Task 6: complete (commits 1354796..450de75, review clean)
Task 7: Ruling: the font-cache marker extends only, max(deadline, now+900), changing the plan's wording — the plan's form cuts a user's 3600 s timeout to 900 s — cost if wrong: none.
Task 7: Ruling: the plan-mandated callback-error test changes to print about 2 MB — as written it passes with the try/except removed — cost if wrong: none.
Task 7: Ruling: the constraint "no other module builds a TeX command or calls subprocess" is read to allow build/command.py and build/jobobject.py, which the plan mandates — the literal wording contradicts the plan — cost if wrong: none; reword at finish.
Task 7: minor (deferred): \typeout text identical to latexmk's Run number line shows in the pass label; callback SystemExit not caught, callback errors not logged; memory heuristic reports memory for an ordinary failed build at 95%+ peak (brief's rule)
Task 7: note for Task 8: run_build raises on start failure, so catch as infrastructure_error. Note for Task 10: no real TeX run has hit the job memory limit; confirm latexmk exits non-zero then.
Task 7: fix round 1/5 (7 of 7 addressed; commits a77847b..8d2bf7c)
Task 7: minor (deferred): no test detects removing the kill on cancel, because JobProcess.close() also terminates the job, and no test asserts the child is dead after cancel or timeout; Task 10's real cancel test may cover this. If the reader is still busy 3 s after exit it drops remaining lines (a few KB; results come from log files). An abandoned reader keeps one handle until it ends.
Task 7: complete (commits 450de75..8d2bf7c, review clean)
Task 8: Ruling: every compile gets latexmk -g, changing Task 4's command and spec C.4 — without it a no-edit rebuild skips the tools, so results were false and Retry after a locked PDF couldn't work — cost if wrong: the bibliography tool reruns on each build (2 to 3.4 s for a no-edit rebuild).
Task 8: Ruling: .pdf, .log and .blg are never deleted before a run; a (mtime_ns, size) stamp decides what counts as this build's — the user's previous PDF must survive a failed or cancelled build — cost if wrong: a rewrite with identical time and size counts as not written, which fails safe.
Task 8: Ruling: a non-zero exit with no error problem adds a warning, tool_exit, not a failure — BibTeX warnings can exit non-zero — cost if wrong: a real tool failure shows as succeeded_with_warnings if the PDF did change.
Task 8: Ruling: detail_json goes into 0002_builds.sql directly, and into spec F.1 and the plan — the migration never shipped, and FR-D3 needs the file name — cost if wrong: none.
Task 8: Ruling: a memory cap gives failed with memory_limit as the brief says, and spec C.4's diagram is corrected from timed_out — more informative for the reader — cost if wrong: one status label.
Task 8: Ruling: the undefined-citation fix for straight quotes touches logparser.py and result.py in this task — found by a real Biber run here — cost if wrong: none.
Task 8: minor (deferred): no timer flush, so a stuck compile's last lines wait until the run ends; no chunk size cap; _cancel_locked removes from memory before the DB write, _fail may not write, cancel+create and finish aren't one transaction, against the letter of the constraint; prune orphan on locked preview, files deleted before the transaction, guard checks previews root; TeX-tree .bib gives false missing_bib; stop clears _thread after a timed-out join; request before start stays queued; output_dir_for mirrors non-ASCII subfolders and Biber fails on them
Task 8: fix round 1/5 (11 of 12 addressed, item 1 open in 3 parts; commits 16f17d1..ca166fa); findings for round 2 in task-8-findings-2.md
Task 8: Ruling: -g stays despite Biber's cost (one-word edit on 12 pages 2.60 to 6.15 s; BibTeX 2.47 to 3.01 s; no bibliography tool unchanged) and the user is told — a build that always really builds is the one proven correct on the real table, and the user ranks document integrity above convenience — cost if wrong: slower Biber builds; a later two-phase run could recover it.
Task 8: Ruling, correcting the earlier one: the preview always survives; main.pdf in the output folder is the engine's file and a failed or cancelled build may overwrite it, and the user is told, because I said otherwise earlier — pdflatex writes it directly (11737 to 501 bytes on cancel) — cost if wrong: a broken main.pdf in the output folder until the next good build.
Task 8: Ruling: a .blg counts only if <job>.fdb_latexmk still has a bibtex or biber rule; unreadable fdb counts it — fixes the false failure after a bibliography is removed — cost if wrong: an unusual fdb hides a real bibliography error, though tool_exit still shows.
Task 8: Ruling: BibTeX's "I found no \citation commands" is a bib_warning — my Task 6 fallback made it fail the build for people starting a document — cost if wrong: none.
Task 8: minor (deferred): locked .blg while a good .bib is newly broken gives succeeded from a stale .bbl; locked .log says wrote no log; main.pdf not restored from the preview after failure; biblatex with no \addbibresource says rerun Biber on every build
Task 8: known limit: CJK project folder with a subfolder root gives File shared.tex not found on all engines (Réport works), cause not traced, conflicts with NFR-9; tell the user and name it for the final review
Task 8: fix round 2/5 (10 of 10 addressed, 1 Important new; commits ca166fa..5c194da)
Task 8: minor (deferred): blank Warning-- and empty Biber WARN/ERROR lines give an empty message, no real tool prints them; a read-only PDF under XeLaTeX would be labelled as open in another program (inferred); three merge tests compare file and message only; stamp-unchanged guard on the lock probe untested
Task 8: fix round 3/5 (2 of 2 addressed, no new Critical or Important; commits 5c194da..adac7ec)
Task 8: complete (commits 8d2bf7c..adac7ec, review clean)
Task 8: for the final fix wave: result.py:20 only the last log row per key gets detail["key"], so \cite{nokey} on two lines leaves the earlier row with None and D.6's action lacks the key; give every undefined_citation row the key from _cite_key. test_blg.py:135 non-raw "\c" gives a SyntaxWarning. test_build_real.py stray blank line.
Task 8: note: the one pytest warning in the suite is StarletteDeprecationWarning from fastapi.testclient about httpx, a dependency matter; pins stay. Full suite now takes about 420 s, because of 19 real-TeX tests.
Task 8: note for Task 10: test_supplied_bbl_with_no_bib_survives_and_resolves asserts succeeded, but if project_with writes \bibliography{...} the real result is succeeded_with_warnings from missing_bib
Task 9: Ruling: e35c747's trailer stays "Claude Sonnet 5.5", and later commits use Opus per the constraint; subagents' harness notes name their own model, so the user is told trailers don't reflect who wrote what — rewriting history for this adds risk, and a squash is promised anyway — cost if wrong: one attribution line.
Task 9: Ruling: /clean refuses with 409 conflict and {build_id} while a build runs or is queued, checked under the manager's lock — the spec names no code, and a clean during a build corrupted it in probes — cost if wrong: the user waits or cancels first.
Task 9: Ruling: a locked file during /clean: delete the rest, then 423 file_locked with the locked names — R9 rates this lock as likely, and partial progress is fine for build output — cost if wrong: none.
Task 9: Ruling: install refuses a file no stored missing_package problem names — F.2 says "the missing file a build named" and the user requires approval for installs — cost if wrong: an install needs a fresh build naming the file first.
Task 9: Ruling: the plan-mandated WebSocket test changes to check the POST and bound its wait — as written it can hang forever, the real cause of the 400 s stall — cost if wrong: none.
Task 9: minor (deferred): junction to a sibling in the output root served by /log, and dead is_junction at routes_builds.py:154; /pdf bad-range responses aren't JSON, HEAD gives 405; /log of an older or never-run build shows the newest log unlabelled (brief's rule); no single-instance guard, a second launch marks a live build interrupted; request after stop stays queued; /tex/status 8.4 s uncached, Plan 3 must not poll it; mutant survivors: watcher stopped before builds, _fail silent branch, forgotten check alone
Task 9: fix round 1/5 (8 of 8 addressed, no new Critical or Important; commits e35c747..08b118c)
Task 9: for the final fix wave: routes_builds.py:207-209 corrupt detail_json makes every install request 500, guard with json_valid; no test puts a marked junction inside the output folder (_is_link in _owned_folders survives a mutant); test_clean_a_project_that_built_a_top_level_and_a_subfolder_root is partly vacuous
Task 9: minor (deferred): run_tool relies on GC to close stdout on the normal path; install gate is global across projects and old builds; forget_project failing after its DELETE commits unforgets a removed row; clean's atomicity under the lock isn't covered by a deterministic test; lock is held for the clean's length (2 s clean, cancel_project waited 1.7 s); refresh_package_database lets OSError become 500; file-symlink test skipped here without privilege
Task 9: complete (commits adac7ec..08b118c, review clean)
Task 10: Ruling: compile.memory_mb floor is 1024 MB, default stays 4096 — measured peak commit is 393 MiB for XeLaTeX, 246.5 for pdfTeX, and 256 or 320 MB broke clean XeLaTeX builds, while the spec names no floor — cost if wrong: a user can't set a lower cap.
Task 10: Ruling: non-ASCII output subfolder segments become an ASCII slug plus a short stable hash — Perl mangles CJK argv and Biber fails on a non-ASCII output path — cost if wrong: an output subfolder's name doesn't match its source folder's name.
Task 10: Ruling: TEXINPUTS becomes an ASCII relative path when the project path fails strict mbcs encoding — Strawberry Perl rewrites non-ANSI environment text to ?, closing the CJK known limit — cost if wrong: machine-dependent choice, a CJK-locale machine takes the absolute path, not tested here.
Task 10: minor (deferred): duplicate fixtures and overlapping real tests across test_build_real.py and test_build_integration.py; EngineWatch.seen counts a user's own concurrent compile; .bib in the project root doesn't resolve from a subfolder root, same for ASCII and CJK (spec limit)
Task 10: fix round 1/5 (4 of 4 addressed, no new Critical or Important; commits 3ff82ec..8672f49)
Task 10: Ruling: a root file name outside the ANSI code page is refused with root_name_unsupported (400) before a row or compile — all engines fail on it through latexmk's Perl, with no fix short of renaming — cost if wrong: the user renames the file; the name can still be saved as default_root and auto-detected, and the refusal comes at build.
Task 10: for the final fix wave: test_build_integration.py EngineWatch.kill_seen can kill a user's own concurrent TeX process during a test, kill only pids descended from the test's process; manager.py:~116 realpath costs 1 to 1.7 ms per absolute path, cache per distinct name in _parse
Task 10: minor (deferred): stored memory_mb below the floor reads as the default 4096 with stored_value_invalid; old raw-name output folders orphaned, Plan 2 never shipped
Task 10: note: a reviewer left a pytest basetemp folder C:\t outside the temp area, 1958 items (folders a, b, c, m, p dated 2026-11-02), and its removal was refused; not empty, as that reviewer implied. Tell the user
Task 10: complete (commits 08b118c..8672f49, review clean)
Final review: 3 Critical (root name starting with - runs commands in Restricted; tool exes in the project folder replace real tools; processes latexmk starts bypass installer off), 7 Important, minors; fix wave in final-findings.md
Final: Ruling: root_name_unsupported also covers a leading - in any path segment and latexmk's forbidden $ % ~ \, and root detection skips such names — they're option injection or rejected by latexmk — cost if wrong: the user renames a file.
Final: Ruling: latexmk gets absolute paths for every tool through -<engine>= and -e, and a build is refused with project_shadows_tool if the root's folder or the project root holds an exe named like a tool — Windows searches the working folder before PATH — cost if wrong: a project that ships its own tool exe can't build.
Final: Ruling: every MiKTeX program latexmk starts gets its installer-off flag through -e; for Biber, or anything untraceable, a preflight looks up each \bibliography, \addbibresource and \bibliographystyle name with the installer off and stops the build with missing_bib if it's found nowhere — the spec's blocking-dialog case was reachable — cost if wrong: a build that would have produced a PDF without a bibliography stops early.
Final: Ruling: severity info latexmkrc_not_run and warning shell_escape_blocked tell the user what Restricted blocked — D.6, C.6 and J5 need the signal and no task owned it — cost if wrong: one extra info line.
Final: Ruling: miktex_install and recycle_bin tests are skipped unless an explicit option is given, whatever -m says — pytest -m "not tex" collected a real install and the real Recycle Bin — cost if wrong: none.
Final: fix wave done (commits 8672f49..c866131: aa896bb A, 3e310aa B, f94dbe3 C, 61d44e5 D, c866131 B follow-up); report final-fix-report.md
Final: INCIDENT, tell the user: before B7 landed, the fix-wave agent ran -m "not tex", which ran the miktex_install test (kpsewhich --miktex-enable-installer natbib.sty; natbib was already installed, exit 0, nothing installed, no dialog) and the real Recycle Bin test, which left a pytest temp main.tex ("hello") in the user's Recycle Bin.
Final: note: Biber starts kpsewhich biber.conf with no installer flag, and engines start miktex fontmaps configure and miktex-makepk with none; latexmk can't change these, so the trace test allows them. xdvipdfmx accepts any --miktex-* option silently, so its flag can't be proven. C10: --safer stops Lua writes but breaks fontspec, so Restricted LuaLaTeX can write into the project folder (spec limit).
Final: re-review of the fix wave: A1, A2, B1-B7, C1-C12, D addressed in code (many not re-run on real TeX); A3 NOT closed.
Final: INCIDENT 2, tell the user, STOPPED: the re-reviewer's Restricted builds with a made-up font (\font\x=zzfakefontqq) made pdflatex and xelatex start miktex-maketfm with no installer flag (lualatex passes one). 3 builds hung to the 120 s timeout 2026-11-02 11:30-11:36Z, most likely in the Package Installation dialog; at 11:36:49Z miktex-maketfm.log shows "installing package fontname", 24 files, 0.13 MB, then fontmaps configure. Unknown whether someone clicked Install. At 11:42 no TeX process and no MiKTeX window remained. Any missing TFM reaches this, so it's real use, not only hostile input.
Final: open, needs the user: how to test a fix for maketfm safely (any probe risks the dialog); whether to keep or remove fontname; whether the user sets MiKTeX AutoInstall to never themselves.
Final: minor open: _cmd_path quotes only spaces, so a MiKTeX path with & breaks under cmd.exe; -e silently overrides a trusted latexmkrc's $makeindex, $bibtex etc., undocumented; find_tool searches the app's working folder first; check_installer_off misses trailing-dot and unlisted MiKTeX programs; preflight reads only the root file, so \addbibresource in an \input preamble is unchecked; in_tex_tree judges ./x.bib against the app's working folder
Final: 2026-11-02, checked with the user at the desk: pdflatex and xelatex --help list no no-mktex option (only lualatex has --no-mktex=FMT); miktex-maketfm itself accepts --disable-installer, but the engines don't pass it on; MiKTeX's manual (miktex.ini, envvars) documents no per-process switch or environment override for auto-install or TFM generation. [MPM]AutoInstall reads 2 (ask). No probe run: with "ask" it would only reproduce the dialog. Asked the user to set auto-install to Never in MiKTeX Console; then one supervised fake-font probe.
Final: the user set MiKTeX auto-install to Never (initexmf reads 0). Supervised probe: made-up font fails in 2.5 s (pdflatex) and 4.4 s (xelatex), "Metric (TFM) file not found", no dialog, no install; no install line in MiKTeX logs after 11:36:51Z.
Final: Ruling: a second, small fix round after the one fix wave, because A3 stayed open as a Critical and a real install happened — the skill's single wave assumed residuals could be parked, and this one can't — cost if wrong: one more agent run.
Final: Ruling: the app reads [MPM]AutoInstall read-only, and while it isn't Never each build gets a warning miktex_auto_install_on — the engines can't be told per run, so the user's global setting is the only guard — cost if wrong: a permanent warning for a user who keeps Ask.
Final: residual fixes 37db553 (9af888f..37db553); full suite at head 1054 passed, 1 skipped, 2 deselected, 1055 s; re-review: all addressed except quoting.
Final: Ruling: park the spaced-MiKTeX-path bug as the first follow-up, not a merge blocker — MiKTeX's latexmk.exe launcher strips literal quotes, so every build fails when the MiKTeX path has a space (C:\Program Files, a username with a space); this laptop's path C:\Users\<user>\AppData\Local\Programs\MiKTeX has none, the bug predates the fix wave, and the reviewer verified a fix (-e with qq{\x22...\x22}) — cost if wrong: the app can't build on a machine with a spaced MiKTeX path until the follow-up lands.
Final: follow-up list: the qq{\x22} quoting fix with a real spaced-junction build; docs: C.4 <bin> sentence, --no-mktex=tfm in the flag table, step 2 preflight scope (depth 3, 50 files), -e override sentence in C.4, plan line 173 TexStatus auto_install; preflight reads \input files with no size cap (240 MB took 24.7 s); trace guard ignores unlisted MiKTeX programs without a miktex- prefix, weak ttf2pk and dvipdfmx reasons; preflight ignores the project-root TEXINPUTS fallback; a hung setting read delays the worker up to 5.2 s, uncancellable; check_installer_off misses --enable-installer=yes and single-dash forms with a disable flag present; LuaLaTeX made-up font build takes about 30 s, cause unknown, no install
Task 8: note for Task 9: routes use def, not async def; app.state.builds per plan, implementer called it build_manager; forget must handle a build finishing just after cancel_project, which recreated the preview folder and published succeeded for a deleted build
