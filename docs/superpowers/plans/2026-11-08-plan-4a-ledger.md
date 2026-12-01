# SDD ledger — plan: docs/superpowers/plans/2026-11-08-plan-4a-interface-core.md

Spec: docs/superpowers/specs/2026-11-08-interface-design.md (binding). Worktree .claude/worktrees/plan-4a-interface, branch plan-4a-interface from main 0de4ee7. User approved start 2026-11-08 ("Yes, start Plan 4a"): commit docs (0de4ee7), worktree, npm download in Task 1.

## Pre-flight scan

| Pair / task | Produces vs consumes | Finding |
|---|---|---|
| T1 / T2 | T1 app.py create_app(frontend_dir); T2 settings.py, routes_*, session.py | No shared code; both add backend tests. OK |
| T3 / T4 | applyAppearance({theme, uiFont, uiScale, codeFont, codeSize}) vs settings store mapping keys editor.theme, ui.font, ui.scale, editor.font, editor.font_size | Consistent; T4 maps keys. OK |
| T4 / T5 | Banner, api, events, useSettings | OK |
| T5 / T6 | T5 Locate needs a confirm dialog; Dialog component is produced only in T6 | CONFLICT → Ruling 1 |
| T5 / T7 | Menu (T5) reused for tree context menu (T7) | OK |
| T6 / T7 | Dialog (T6) used by QuickOpen, CommandPalette, TrustDialog (T7) | OK (order) |
| T2 / T7 / T10 | Layout incl. bottom_user_set (T2) vs session layout defaults (T7) vs failure auto-grow (T10) | Consistent |
| T4 / T8 | connection store reconnect vs drafts sender "flushes after reconnect" | OK |
| T5 / T9 | T5 openInWindow enters a project without drafts check; T9 restoreWindow runs the check only at startup | GAP → Ruling 2 |
| T8 / T9 / T10 | useEditor.save/saveAll, Tab.state conflict|deleted | Consistent |
| T8 / T11 | setMarkers(view, markers) vs markers set from build | Consistent |
| T10 / T11 / T12 | useBuild problems, lastGoodPdfUrl; nextProblem used by Go to error | OK (order) |
| T1 | scaffold + backend serving; tests consistent with files | OK |
| T2 | tests name endpoints/keys the step implements | OK |
| T3 | contrast test pairs match tokens in §4.1 | OK |
| T4 | down-bar step 5 test named | OK |
| T5 | Unsaved work button and manage items explicitly deferred to 4b | OK |
| T6 | error codes to be read from errors.py, not invented | OK |
| T7 | trust dialog, quick open, palette use Dialog from T6 | OK |
| T8 | disk_full banner test; Banner from T4 | OK |
| T9 | uses @codemirror/merge (installed T1) | OK |
| T10 | Clean build route exists (POST /projects/{id}/clean) | OK |
| T11 | install/trust actions; trust dialog from T7 | OK |
| T12 | pdf.js worker path is version-dependent | Implementer checks actual path; no ruling needed |
| T13 | manual run needs the user's go-ahead | Stop point (outside-worktree side effect) |

Ruling 1: Dialog.tsx (with its focus-trap/Esc test) is created in Task 5 instead of Task 6; Task 6 consumes it — Task 5's Locate confirm needs a dialog and the Global Constraints forbid native prompts as UI — cost if wrong: Task 6's brief lists a file that already exists; its implementer extends rather than creates it.
Ruling 2: Task 9 adds `enterProject(id)` in restore.ts (POST /projects/open, drafts check, apply actions) and Task 5's openInWindow(id, false) is rewired to call it in Task 9; restoreWindow uses it too — spec §9 / workflow 5.5: switching projects restores drafts exactly — cost if wrong: one extra call path to test.

## Progress
Baseline (main 0de4ee7, fast set): 1111 passed, 1 skipped, 114 deselected, 163 s
Task 1: dispatched (BASE 0de4ee7, implementer sonnet)
Task 1: Ruling: accept build-only transitive licences (lightningcss MPL-2.0 via vite 8; lru-cache BlueOak-1.0.0, @csstools MIT-0, mdn-data CC0) and record them in LICENCES.md — nothing of them ships in frontend/dist, MPL is file-level, the others are permissive; the plan's 'without asking' list was written for shipped packages — cost if wrong: user wants a vite major without lightningcss; swap vite and rebuild. Report to user at finish.
Task 1: minor (deferred): test_security root test weakened to status-only (assert content-type to keep signal); no test for /assets without a session; package.json one line, stray blank lines in tsconfig/App.test
Task 1: ⚠️ resolved: SecurityMiddleware is app-level ASGI middleware, so /assets and FileResponse get Host checks and headers
Task 1: complete (commits 0de4ee7..5df2811, review clean)
Task 2: dispatched (BASE 5df2811, implementer sonnet)
Task 2: review approved; controller confirmed gap: Layout defaults (0/False) differ from Task 7 defaults (200/104/True) → fix round 1 sent with an OutputNotOwned open-pdf test
Task 2: minor (deferred): ui.scale out of range returns 400 invalid_setting (existing convention, brief said 422-style); project-override test passed before implementation (unknown key gives the same code)
Task 2: fix round 1/5 (2 addressed, 0 open; commits 2603da2..764f29c)
Task 2: minor (deferred): open-pdf refusal test hits output_dir_for's own check; the project-folder check (root inside output root but outside the project's folder, e.g. ../slug2/x/main.tex) is untested
Task 2: complete (commits 5df2811..764f29c, review clean)
Task 3: dispatched (BASE 764f29c, implementer sonnet)
Controller check: fast set at 2603da2: 1125 passed, 1 skipped, 114 deselected
Task 3: Ruling: spec §4.1 values failed AA for 5 pairs (tertiary/warning/success on bg-selected light; tertiary on bg-elevated and bg-selected dark); adjust those tokens minimally (light tertiary #5f6670, warning #955800, success #167232; dark tertiary #959da8) and update spec §4.1 — spec §14 binds AA for all text, exceptions would contradict it — cost if wrong: tertiary text is barely lighter than secondary, so dimmed leftovers read less dimmed
Task 3: Ruling: primary hover gets a new token accent-hover (light #1d4fd8, dark #2a60c9) added to spec §4.1 — white on #3b7bf6 failed AA — cost if wrong: one extra token
Task 3: Ruling: contrast test extended to syntax-* on bg-editor/diff-add/diff-del and text tokens on bg-hover; syntax not tested on bg-selected/text-selection (never placed there / transient) — cost if wrong: selected syntax text below AA during a selection
Task 3: minor (deferred): tokens.css header says generated though hand-kept; vite css include regex is broad; caret uses accent (3.3:1 dark); main.tsx hard-codes default appearance until settings wiring (Task 4)
Task 3: fix round 1/5 (3 addressed, 0 open; commits 5bab2eb..37d5c35)
Task 3: minor (deferred): accent-bar dark is 3.93 against white — never put text-on-accent on it; long lines in tokens.ts
Task 3: complete (commits 764f29c..37d5c35, review clean)
Task 4: dispatched (BASE 37d5c35, implementer sonnet)
Task 4: note for later tasks: events don't refetch on reconnect; each store must refetch its state on connection 'connected' after a drop (Tasks 5, 8, 10)
Task 4: ⚠️ resolved: text-on-accent on error-strong is in Task 3's contrast test; no ESLint configured
Task 4: minor (deferred): connection.ts finally clears `checking` for superseded checks; API-only failure with failed pings and open socket stays `reconnecting` (call reportSuccess on API success); events onopen/onmessage not guarded for stale sockets; non-object JSON or a throwing handler breaks dispatch; settings not reloaded on reconnect; settings.changed wiring untested; Banner children inside <p>
Task 4: complete (commits 37d5c35..635826b, review clean)
Task 5: dispatched (BASE 635826b, implementer sonnet; carries Ruling 1 Dialog, reconnect refetch)
Task 5: review approved; controller-confirmed gap: §7 header lacks the ☾/☀ toggle → fix round 1 (ThemeToggle component, reused in Task 7)
Task 5: Ruling: the Settings button is left out of 4a; Plan 4b adds it with the Settings screen — a button to nowhere is worse than none — cost if wrong: no settings entry point until 4b (theme is the only appearance control in 4a)
Task 5: Ruling: missing-folder rows show only Locate… in 4a; Remove from list… arrives in 4b with its drafts-gated dialog — cost if wrong: a missing project can't be removed until 4b
Task 5: ⚠️ resolved: all CSS variables used are defined (base.css); GET /projects/{id} exists; web-design-guidelines ran (report); Ctrl+N/O need the Edge --app window [A, check in Task 13]
Task 5: minor (deferred): load() replaces lastBuild wholesale (race with build.finished); "Checking TeX…" forever if loadTex fails; aria-selected on <tr> without grid role; pin button toggles label and aria-pressed together; Dialog focus return after Locate falls to body; Menu Tab doesn't refocus trigger, fixed position doesn't follow scroll; whole-store subscription re-renders; fixtures.ts unescaped backslash; ?project= errors swallowed; MiKTeX version not available from backend
Task 5: fix round 1/5 (1 addressed, 1 new open — ThemeToggle doesn't follow OS theme change on system; commits 3c6581b..cffd676)
Task 5: fix round 2/5 (1 addressed, 1 open — test PATCH mock contradicts request; commits cffd676..ed56265)
Task 5: fix round 3/5 (1 addressed, 0 open; commits ed56265..97656ae)
Task 5: minor (deferred): ThemeToggle swallows patch failures silently
Task 5: complete (commits 635826b..97656ae, review clean)
Task 6: dispatched (BASE 97656ae, implementer sonnet)
Task 6: Ruling: spec §8's "has its own \documentclass" reason isn't shown — the backend's root detector has no such reason code — cost if wrong: one less hint in the main-file chooser
Task 6: ⚠️ resolved: ProjectOut has default_root and roots; /dialog/folder accepts {initial, title}, returns {path}
Task 6: minor (deferred): duplicate-step target_exists shown under Name (misleading); cancelling after a failed rename leaves "<name> copy" registered; path_outside_project as "invalid name" unverified; closing OpenFolderFlow mid-request still opens the project; pasted path while the Windows dialog is pending leaves it open (next pick waits on dialog_busy); errors.ts folderName unused; one inline style; RED phase skipped (reviewer judged assertions specific); Cancel in main-file chooser leaves the project registered (backend registers on open)
Task 6: complete (commits 97656ae..6444ac1, review clean)
Task 7: dispatched (BASE 6444ac1, implementer sonnet)
Task 7: note for Task 8: move the Restricted bar under the tabs (spec §6.2); for Task 10: Compile ▾ menu (Clean build) not built yet
Task 7: Ruling: one session entry per window via sessionStorage `studio.windowProject` (replace the entry on project switch); failed session PUT logs a warning — the 20-window cap made saving fail silently; Task 9 builds on it — cost if wrong: Task 9 reworks the keying
Task 7: Ruling: custom px Splitter replaces react-resizable-panels (v4 is percent-based, no 16 px step); remove the dependency and its LICENCES entry; spec §15.1 mention superseded — cost if wrong: re-add a library later
Task 7: fix round 1 sent (3 Important: tree narrow by viewport not scaled width; session entries pile up past cap; shortcuts leak to browser in modals; + editable-target guard, dependency removal)
Task 7: minor (deferred): registerKeys effect without deps re-registers every render; session load() can overwrite a pending throttled write; keepalive URL hardcoded; clampPdf/restored sizes not clamped, splitter aria-valuemax missing, userSelect stuck if unmounted mid-drag; roots not refetched on tree change and roots[0] shown as if set; quick open filters on full path; switchTheme duplicates ThemeToggle logic; Set as main file only for .tex; Show in Explorer opens project folder (no per-file route)
Task 7: fix round 1/5 (4 addressed, 0 open; commits 0728cdf..ac7112b)
Task 7: Ruling (corrects round-1 ruling): Ctrl+B/J guard applies to input/textarea only, not contenteditable — CodeMirror is contenteditable, so the toggles would die while editing — cost if wrong: none known
Task 7: fix round 2 sent (narrow key guard; dedupe session entries by project_id)
Task 7: minor (deferred): duplicated browser tab shares sessionStorage window id; keepalive path warns only on network rejection, not non-2xx
Task 7: fix round 2/5 (2 addressed, 0 open; commits ac7112b..dbe4cef)
Task 7: minor (deferred): contenteditable key test doesn't discriminate in jsdom (no isContentEditable); legacy duplicate session entries for other projects survive load; displaced window keeps showing its project with no entry (Task 9 multi-window rules)
Task 7: complete (commits 6444ac1..dbe4cef, review clean)
Task 8: dispatched (BASE dbe4cef, implementer opus)
Task 8: implementer stopped by usage limit mid-RED (uncommitted drafts/, editor.test.ts, mockApi.ts); resumed same agent
Task 8: note for Task 9: session tabs not written yet (Task 9 writes and restores them); closing an unsaved tab keeps its draft; Tab.diskChanged field marks file.changed on unsaved tabs; sender API is edited(path, text) + discard(path)
Task 8: Ruling: open(path) restores from the closed-tab snapshot, else from the stored draft (unsaved if draft.base_hash = disk hash, else state conflict) — closing+reopening lost unbounded edits — cost if wrong: one extra GET /drafts per file open
Task 8: Ruling: Tab indents (indentWithTab) with "Escape then Tab" described for screen readers — CodeMirror's built-in escape covers the focus-trap concern — cost if wrong: none known
Task 8: fix round 1 sent (C1 reopen loses drafts; I1 save gate not exclusive; I2 requeue after discard; I3 Tab indent; verify Ctrl+Enter doesn't insert a line; M2 closed hash)
Task 8: note for Task 9: in-session project re-entry must run the drafts check (not only startup); save/saveAll can throw (down, network, locked) — Task 10 compile must catch
Task 8: minor (deferred): keepalive limit counted in chars not bytes, shared budget, in-flight path at pagehide only marks due; failed drafts retry every 1 s forever (no back-off); Tabs re-render per keystroke; unsaved stays true after undo to saved text; diskFull banner persists across projects
Task 8: fix round 1/5 (6 addressed, 0 open; commits 12521cc..2602696)
Task 8: minor (deferred, carry to Task 9): drafts GET failure opens the tab clean (next keystroke overwrites a stored draft) — should refuse or retry instead; reused closed copy skips the disk-hash check; reopen right after leave/re-enter can race the leave flush; each open fetches all project drafts; draft equal to disk stays stored; saveAll refuses while any dirty tab is in conflict (blocks Compile until the conflict view)
Task 8: minor (deferred): stores/editor.ts 345 lines (split save/saveAll later)
Task 8: complete (commits dbe4cef..2602696, review clean)
Task 9: dispatched (BASE 2602696, implementer opus; carries Ruling 2, session tabs, Task 8 carry-overs a-c)
Task 9: Ruling: conflict header omits the disk-change time ("…changed outside the app") — GET file returns no mtime; adding it is a backend change outside this task — cost if wrong: one less fact in the header; small backend addition later
Task 9: Ruling: start-up reopens only windows[0]; other saved windows' projects aren't reopened as windows (they keep their drafts and dots) — opening extra windows at start-up is popup-blocked/surprising — cost if wrong: a second window must be reopened by hand
Task 9: ⚠️ resolved: sender.discard waits for an in-flight draft PUT (Task 8 re-review confirmed)
Task 9: fix round 1 sent (I1 banner slot under the top bar; included M2 unchecked tab stuck on deleted file, M4 Discard on a clean deleted tab — recovery dead-ends)
Task 9: minor (deferred): conflict view's disk side not refreshed on later file.changed; session tabs dropped on transient read errors (keep unchecked except 404); scroll lost behind the conflict view; merge theme override order and restored scrollTop need a browser check; diff-add/del contrast behind syntax colours unmeasured; OpenFolderFlow + App double POST /projects/open (pre-existing); switcher lists only the current project until the list loads
Task 9: fix round 1/5 (3 addressed, 0 open; commits 6c4bcc2..2e8a198)
Task 9: minor (deferred): EditorScreen returns null while project loads, so a down bar can't show in that moment; project list shows two Re-check buttons when TeX is broken (banner + footer)
Task 9: complete (commits 2602696..2e8a198, review clean)
Task 10: dispatched (BASE 2e8a198, implementer sonnet)
Task 10: implementer stopped by the user (uncommitted work left in place); paused awaiting the user
Task 10: previous implementer couldn't be resumed; fresh implementer (sonnet) dispatched to continue from the uncommitted work, per the user's 'Resume Task 10'
Task 10: ⚠️ resolved: clean's refusal is Conflict code "conflict" (manager.py:378); build.finished fields match _finished (checked in planning)
Task 10: fix round 1 sent (I1 reconnect wipes the running build's log/timer; include cancel restore leaves log/problems empty; settle raw fetch → api client)
Task 10: minor (deferred): reopening a project whose last build failed keeps 104 px (growth only on live transition); 196 px growth not persisted; log string copy per chunk (bounded 2 MB); no in-flight guard on double Compile (backend replaces); late started for an older build could replace a newer queued one (backend serial, unlikely); bottom tabs lack arrow-key navigation; failed status omits "· N errors" when 0
Task 10: fix round 1/5 (3 addressed, 0 open; commits 94d1315..75f24af); both new tests discriminate against 94d1315
Task 10: minor (deferred): a failed log fetch now reports to the connection store (can flip to reconnecting); after a cancel buildId stays the cancelled build's id
Task 10: complete (commits 2e8a198..75f24af, review clean)
Task 11: dispatched (BASE 75f24af, implementer sonnet)
Task 11: Ruling: no "Raise limit…" action — a timeout is a build status (timed_out) with no problem row to carry it; the status/notice says it stopped — cost if wrong: the user finds the time limit in Settings (4b)
Task 11: Ruling: no Refresh row in Problems — a missing package database is a TeX status shown by the existing banner, not a problem — cost if wrong: none (banner offers Refresh in 4b)
Task 11: Ruling: overfull/underfull boxes are not editor markers (only the collapsed Typesetting group) — hundreds of underlines would bury real errors — cost if wrong: typesetting issues aren't visible in the gutter
Task 11: fix round 1 sent (I1 jump uses raw path: case mismatch and non-project files jumpable; include failed-with-no-problems copy pointing to the Build log)
Task 11: minor (deferred): a jump to a tab showing a conflict/deleted/unchecked view stays queued until shown; Cancel during a busy install closes the dialog but the request continues and compiles; O(n²) grouping copy; stale marker keys after rename; F8 restarts after a new build; component tests written after the component
Task 11: fix round 1/5 (2 addressed, 0 open; commits a84be72..0b71c78); new tests discriminate (by reading)
Task 11: minor (deferred): useProblemsUi.files not cleared on unmount (one stale frame on project switch)
Task 11: complete (commits 75f24af..0b71c78, review clean)
Task 12: dispatched (BASE 0b71c78, implementer sonnet)
Task 12: checked: repo blobs are CRLF throughout (consistent); no whole-file churn; no mojibake in committed files
Task 12: fix round 1 sent (I1 canvases never released; include save picker before fetch, loading-task destroy on error, notice cleared and polite)
Task 12: minor (deferred): resize/zoom scroll to the top of the current page (offset lost) and splitter drag re-renders every frame (debounce); no text layer (no selection or search in the PDF — tell the user); CSS-source regex test is weak
Task 12: fix round 1/5 (4 addressed, 0 open; commits 5f3c71c..22d76f3)
Task 12: minor (deferred): a fast scroll-back during a cancelled render can render a page twice; suggested download name always from default_root (build's own root not kept); ProblemsPanel "500 overfull warnings" test timed out once under full-suite load (flaky; passes alone)
Task 12: complete (commits 0b71c78..22d76f3, review clean)
Task 13: part A dispatched (BASE 22d76f3, opus): suites, flaky test, Impeccable audit on throwaway data, status + licences; part B (manual real-project run) waits for the user
Task 13: part A complete (commits 22d76f3..91acd05, review clean); audit 15/20, P1×2 fixed (Compile hint contrast; Windows folder dialog left open → POST /dialog/folder/cancel), P2×4 and P3×5 listed in status; LICENCES.md covers all 30 packages (controller check)
Task 13: minor (deferred): _cancelled reset race in dialogs (µs window); cancel test wait loop doesn't assert; contrast guard test reads CSS source by relative path; a cancel from one window can close another window's dialog
Task 13: part B (manual run on a copy of a real project) pending the user's go-ahead
Final review: dispatched (opus) over 0de4ee7..91acd05
Final review: ready after fixes — 1 Critical (restart = new port, old window never reconnects though the bar promises it), 4 Important (second window wipes session entries; closed unsaved tabs hidden from badge and skipped by saveAll/Compile; Compile silent when a tab needs a decision; renaming an open file strands its tab/draft)
Final: Ruling: backend reuses the previous port when free (stored in app data), else a free port; the down bar adds "Copy unsaved text" after 30 s down; reconnect → drafts flush (existing) — keeps the §9 promise and gives a rescue path — cost if wrong: a fixed-ish port can clash with another program (falls back)
Final: Ruling (overturns Task 7 ruling): window identity is a sessionStorage id cleared when the window has an opener or ?project=; every session write re-GETs and replaces only this window's entry — sessionStorage is cloned by window.open and whole-list PUTs clobbered other windows — cost if wrong: one extra GET per session write
Final: Ruling: closed tabs with unsaved edits count in the badge and tree dots and are included in saveAll — "All saved" must be true — cost if wrong: none
Final: Ruling: Compile blocked by a tab needing a decision shows a notice naming it and activates that tab — cost if wrong: none
Final: Ruling: tree rename/move is refused while the file (or anything under a folder) has unsaved edits ("Save it first"); clean open tabs are retargeted to the new path — backend rename doesn't move drafts — cost if wrong: one extra step for the user
Final: fix wave includes minors: auto-install dismissal in a store (until restart); event handlers isolated with try/catch; pdf.js getDocument isEvalSupported:false
Final: fix-wave agent stopped by usage limit before any commit (WIP in config.py, test_main.py); resumed same agent
Final: fix wave done (commits 91acd05..975a604, 8 commits); pdf.js isEvalSupported not in v6.5 → guard test instead; unchecked tabs never block Compile
Final: re-review: findings 2-5 and minors ADDRESSED; finding 1 behaviour correct but NEW Important: choose_port catches only OSError, atomic_write raises StudioError (FileLocked/DiskFull) → start-up crash with no message when the port file can't be written. Residual — surfaced to the user (no second fix wave)
Final: minor (residual): session GET-merge-PUT not atomic across windows (ms window); pagehide keepalive merges a stale GET; saveAll from a closed copy can race a reopen (false conflict, no loss); edit during an in-flight rename stays at the old path; csp guard regex misses some eval forms; check_writable also catches only OSError (pre-existing); reconnect relies on a new launch window refreshing the cookie

## Task 13 part B — manual run (2026-11-17, user, a copy of the user's CV project)
- Steps 1–3 OK (user reached step 4).
- Step 4 (deleted \end{document}): build failed as expected, but the Problems panel was weak. Reproduced with logparser on the same log fragment:
  - M1 headline is "Emergency stop." with no file or line, so F8/jump has nowhere to go; the cause ("*** (job aborted, no legal \end found)") is only inside the excerpt. Want: a plain message ("The file ended before \end{document}") on the main file.
  - M2 the excerpt runs on into TeX's memory statistics, because the block reader's blank-line test is `line == ""` and these lines are whitespace-only.
  - M3 a second row "Fatal error occurred, no output PDF file produced!" repeats the failure when a real error is already listed.
  - Overfull \hbox at line 29 is a real warning in the user's CV, not a bug.
- Build output lands in <root>/Compiled PDFs/ (git-ignored) — fine.
- Steps 5–7: user reports everything worked (fix + rebuild, red bar on killed backend, Copy unsaved text, restart and restore).
- User request from the run: long lines scroll off to the right; wants Overleaf-style soft wrapping (visual only). Not in the spec; awaiting the user's choice.
- Manual-run fix round (2026-11-18): b7736ff wrap (editor.wrap live, ConflictView too), 833bb9e missing_end_document (last line filled in BuildManager._parse; whitespace-only line ends a block after a blank/context; excerpts stop at TeX memory stats; fatal row dropped when another log error is listed), 80730e3 choose_port/check_writable catch (OSError, StudioError). Review: no Critical/Important. Frontend 216 pass; backend fast set 1154 pass, 1 skip (implementer); non-TeX subset re-run by me 346 pass. dist rebuilt.
  - Deferred minors for 4b: project override of editor.wrap ignored (reads global store, like font_size); no test for the memory-stats stop in _block; _NO_END exact match, lualatex/xelatex wording unconfirmed; message can mislead when verbatim/\iffalse swallows \end{document} (consider "...was reached"); scroll offset after a hidden tab's wrap toggle; spec category list lacks missing_end_document; 80730e3 subject says "(final re-review)".
  - Process note told to user: the documented fast set (-m "not tex") still launches real latexmk/pdflatex (~12 runs, from PowerShell); one aborted full-suite start from Git Bash, no TeX process seen.
- 2026-11-18 user re-check: "long line doesn't wrap". Fresh windows (my pane, narrow and 1600 px) wrap fine. Root cause: "/" served index.html with ETag/Last-Modified but no Cache-Control, so Edge reused a heuristically fresh cached index.html + old bundle (Edge cache held only the 14 Nov bundle, no editor.wrap code). Fix 4b88361: Cache-Control: no-cache on index.html, test in test_frontend_serving.py. User needs one Ctrl+Shift+R (or the stale entry to expire) after restarting the backend. Plan 4b idea: open windows notice a new version and reload after flushing drafts.
- 2026-11-18 user confirmed: long lines wrap after restart + Ctrl+Shift+R. Missing-\end{document} message not yet confirmed by the user in the app.
