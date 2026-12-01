# SDD ledger — plan: docs/superpowers/plans/2026-11-29-plan-5b-agent-bridge.md

Spec (binding): docs/superpowers/specs/2026-11-28-agent-integration-design.md Part B (§6), §2 anti-goals, §10; interface design 2026-11-08 for UI rules.
Worktree: .claude/worktrees/plan-5b-agent-bridge, branch plan-5b-agent-bridge, base main d3602a1.
Go-ahead: user "Approve and start" (2026-11-29): covers committing the plan, the worktree, and adding `mcp` (licence checked; non-permissive stops for the user). Merge only on the user's word.

## Pre-flight scan

| Pair / task | Shared file or interface | Finding |
|---|---|---|
| T2 / T4 / T6 | windows that hold a project/file | T4 picks "the window where the tab was most recently active" from the session; the session has no per-window activity times. See ruling (window registry) |
| T2 / T4 | flush request and answers | T2 needs a request/answer mechanism before T4's frontend exists. See ruling |
| T3 / T4 | edit to an open file | T3 returns 409 window_needed until T4 replaces it — explicit in the plan. OK |
| T3 / T5 | agent-ui routes | T5 consumes T3's list/keep/undo/keep-all/undo-all. OK |
| T4 / T7 | marks.ts | T7 extends T4's extension with a "Changed by another program" block kind. OK |
| T6 / build manager | trust override | additive keyword. OK |
| T8 / all | agent routes | the bridge maps tools 1:1 onto T1–T6 routes. OK |
| T1 self | session expiry + lifecycle | OK |
| T8 self | MCP SDK API | version 2.x API unknown here; implementer confirms at install |
| T9 self | manual run needs the user | controller step |

Rulings:
- Ruling: T2 adds a window registry in `agent/live.py`: windows announce `POST /api/v1/agent-ui/windows/{window_id}/active {project_id, path|null}` (browser session) when they enter a project and when their active tab changes; unregistered on WebSocket close or after 60 s silence; T4 adds the frontend call (using the existing sessionStorage window id). "Most recently active window for a path" = the latest announcement naming that path — the session file has no activity times — cost if wrong: one extra small route.
- Ruling: T2 builds the generic request/answer mechanism (`live.request(project_id, kind, payload, window_ids, timeout) -> answers`, route `POST /api/v1/agent-ui/requests/{request_id}/answer`), used by T2's flush, T4's edits and T6's saves; until T4's frontend exists no window answers, so reads proceed after the timeout only when windows are registered (none are before T4) — cost if wrong: none.

Models: T1, T2, T5, T6, T7 sonnet; T3, T4, T8 opus; reviewers sonnet (opus for T3, T4, T8 and the final review).

## Progress
Task 1: dispatched (base d3602a1, implementer afd83736705488d9b, sonnet)
Task 1: implementer DONE, commit 4d5a0b5; fast set 1327 passed 1 skipped. Notes: load_agent_key(paths, *forbidden); route-table test excludes /api/v1/agent (own AGENT_ROUTES + auth tests); Origin-on-GET via probe router; process slip: heredoc + sed edits in Bash (no pytest/TeX); sessions of a forgotten project stay until expiry.
Task 1: review ✅ spec, Approved. config.py heredoc/sed hunk clean (pure insertion, ASCII, no CR).
Task 1: Ruling: carry two T1 minors into Task 2 (it touches routes_agent): cap the agent label at 40 characters with control characters stripped, and answer bad cwd input (empty, NUL) with 422 not 500 — the label is broadcast to windows — cost if wrong: none.
Task 1: minor (deferred): cwd matching takes the first containing project not the longest; agent_connected before get_project/publish; expire() test-only duplicate; probe router left on the shared app fixture
Task 1: complete (commits d3602a1..4d5a0b5, review clean)
Task 2: dispatched (base 4d5a0b5, sonnet)
Task 2: implementer DONE, commit 334a2d8; fast set 1378 passed 1 skipped. Notes: two route schemes (/agent/{sid}/read vs /agent/sessions/{sid}/ping); windows drop after 60 s without announce (Task 4 needs a heartbeat); live.request project_id unused; changes snapshots text files ≤256 KiB (16 MiB total) at registration; invalid regex → 400.
Task 2: review ❌ quality, Needs fixes. Important: (1) changes reports "deleted" for read-but-untracked files (remember stores files outside text_files / draft-only); (2) global _changes_lock held while SequenceMatcher(autojunk=False) diffs — can be quadratic, blocks all sessions. Route schemes: style only.
Task 2: minor (deferred): snapshot left when registration fails after register; unreadable shown as "too large to follow"; concurrent read/changes can lose a snapshot update; stale windows cost reads 1 s; request payload keys can override request_id/window_ids
Task 2 fix: DONE, commit ff26435; fast set 1384 passed 1 skipped (PowerShell). Process slip: focused pytest of agent test files run from Git Bash once (disclose; check whether they start TeX); fix tests written after the fixes.
Task 2: fix round 1/5 (4 addressed, 1 open — search regex catastrophic backtracking can freeze the backend (re holds the GIL); commits 334a2d8..ff26435). Minor: snapshot store clobbers a concurrent read; followed extra files read whole each changes call.
Task 2: Ruling: search becomes plain-text only (case-insensitive substring); the `regex` option is removed — Python's re can't be time-limited in-process and a pattern from an agent must never freeze Studio; agents can still read files — cost if wrong: agents lose regex search (could return later with a guarded engine).
Task 2: fix round 2/5 (3 addressed, 0 open; commits ff26435..db7d602)
Task 2: minor (deferred): identity-based staleness check in changes (interned "" edge); search timing test isn't a perf guard; large drafts read from memory regardless of cap
Task 2: complete (commits 4d5a0b5..db7d602, review clean)
Task 3: dispatched (base db7d602, opus)
Task 3: implementer DONE, commit 8ae7a21; fast set 1422 passed 1 skipped. Concerns: "open" = active tab, background dirty tab refused with the draft wording; draft PUT racing the agent disk write could be cleared by save_text; Undo of an agent-created file leaves an empty file; undo on a closed file with a draft → 409 window_needed; delete-edits widen the block to the whole line; _TEXT_EXTRA private import.
Task 3: Ruling: Undo of an agent-created file sends it to the Recycle Bin through the existing trash helper (the user pressed Undo; it stays recoverable); agents themselves still never delete — spec §6.5 "Undo puts back exactly the previous text" (before = no file) — cost if wrong: a file the user wanted kept goes to the Recycle Bin (restorable).
Task 3: review ❌ (opus), Needs fixes. Important: (1) Undo of a create leaves an empty file (ruling unmet); (2) Undo locates the block by text only — can rewrite the user's text in the wrong place when after_text repeats or the agent's block is gone (probe confirmed); (3) draft PUT racing an agent write gets cleared by save_text's clear_draft; (4) "open" = only the active tab: background tabs (unflushed typing; clean tabs not refreshed since the watcher skips own writes) unprotected.
Task 3: Ruling: windows announce all their open tab paths (`open_paths`) with the active one; "open in a window" = any window holding the path; most_recent_window prefers the window whose active tab it is, else the latest announcer holding it; backend part now, frontend calls in Task 4 — closes (4) without a separate refresh path, since agents then never write to disk under any open tab — cost if wrong: slightly larger announce payloads.
Task 3: Ruling: Undo anchors the agent's block: at apply time record how many times after_text occurs in the resulting text and which occurrence (index) is the agent's, plus require blocks to start at a line start; on Undo require the same count and use the same occurrence, else refuse (BlockChanged) — §6.5 "Undo puts back exactly the previous text of that block"; refusing beats guessing — cost if wrong: some Undos are refused after unrelated edits that duplicate the block's text (Show old still offers the text).
Task 3: Ruling: agent writes (apply and undo) pass save_text a flag to skip clear_draft (they only write when no draft exists) — closes the draft race — cost if wrong: none.
Task 3: fix round 1/5 (5 addressed, 0 open; commits 8ae7a21..b28fbf5). save_text keyword is keep_draft (default False).
Task 3: minor (deferred): Show old can look truncated when new ends with \n but old ended mid-line (Undo exact); create-Undo trashes outside _save_lock (tiny window, recoverable); no Recycle Bin drive → create Undo impossible (stays pending)
Task 3: Ruling: carry to Task 4 — windows re-announce (active path + open_paths) every 20 s as a heartbeat and on every tab open/close/switch, and the backend drops a window on its WebSocket close — the 60 s TTL otherwise treats a silent open window as closed and agents could write under its buffer — cost if wrong: a tiny periodic request per window.
Task 3: complete (commits db7d602..b28fbf5, review clean)
Task 4: dispatched (base b28fbf5, opus)
Task 4: implementer DONE, commits 411ef9f eea5ddd 62b5649; frontend 365, fast set 1447 passed 1 skipped. Concerns: a window answer arriving after the 3 s timeout leaves the edit applied and marked with no record (Keep 404, Undo refused); Escape+Tab to bar buttons untested in jsdom; follow() minimal-diff changes disk-reload application (cursor/marks kept); window_needed removed.
Task 4: review ❌ (opus), Needs fixes. Important: (1) late/overwritten window answer leaves an applied, marked edit with no record (Keep 404, Undo refused, agent told "read again" — duplicate edits); reachable via duplicate-tab window ids; (2) leaving a project doesn't clear the window's registration for 60 s (agent edits to closed files wrongly refused). Anchoring mirror exact (shared cases), follow() safe, WS id checked after security, AA covers tokens.
Task 4: minor (deferred): undo_all holds changes._lock across window requests (3N s stall); reconnect gap (file counts as closed until re-announce); keep() drops the mark when the POST fails; presence driven only by agent.change; Ctrl+Z in a block keeps it (untested); contrast test greps marks.ts source; Tabs.tsx re-indentation noise; _edit_in_window skips project.missing
Task 4: fix round 1/5 (4 addressed, 0 open; commits 62b5649..8cb28ad). Implementer used a stash for RED (stash list empty afterwards; diff clean per re-review).
Task 4: minor (deferred): DELETE on unmount vs announce on same-project remount are unordered (window dropped until next heartbeat; self-healing); window-undo finalises "undone" even if kept meanwhile; create undone in window + disk failure leaves change pending; no concurrency test for double undo
Task 4: complete (commits b28fbf5..8cb28ad, review clean)
Task 5: dispatched (base 8cb28ad, sonnet)
Task 5: implementer DONE, commit f61af5c; frontend 375 (restore.test Recreate flaked once under load). Store gained connected, keepAll, undoAll; agent.connected event type.
Task 5: review ✅ spec, Approved. ⚠️ response shapes checked by controller: backend keep-all {kept}, undo-all {undone, skipped} (routes_agent_ui.py:87,94) match store.ts:118,129.
Task 5: minor (deferred): dialog count live (may undo more than shown); no in-flight guard on Keep all; skipped notice always says "text has changed"; brittle textContent assertion; bottom tabs have no arrow keys (pre-existing)
Task 5: complete (commits 8cb28ad..f61af5c, review clean)
Task 6: dispatched (base f61af5c, sonnet)
Task 6: implementer DONE_WITH_CONCERNS, commit 9b5eb47; fast set 1465 passed 1 skipped; frontend 379 passed 1 FAILED: restore.test.tsx 'file_deleted … Recreate saves with base_hash null' fails 3/3 in full runs, passes alone (also flaked once in Task 5). Added answer shape {save_failed}; unanswered windows → build proceeds with a note; notice from the save request; web-design-guidelines skipped (no markup).
Task 6: review ✅ spec, Needs fixes (red suite). Override correct (flags + latexmkrc branch), user's Compile unchanged, reply capped, bounded wait. Investigation: restore.test "Recreate" passes 3/3 on main d3602a1 and 3/3 on eea5ddd (Task 4 mid); fails on this head (baseHash "ha", neither null nor "h-new" — something rewrites the tab); load-sensitive failures begin at Task 4 ("agent edit applies to the live buffer of a dirty tab" 3/3 at eea5ddd). Cause not determined.
Task 6: minor (deferred): two tabs one window id — first answer wins (decision can be lost); unanswered windows not named; save_request project_id unchecked
Task 6 fix round 1: commit 8ea04f0; frontend 3/3 green (381), fast set 1466 passed 1 skipped. Root cause: DELETE on unmount (8cb28ad) hit real fetch after unstub → connection reconnecting → next test reconnect → checkDisk re-read rewrote a just-saved tab (real product bug: a stale checkDisk read could overwrite a saved tab's baseHash) — fixed in editorDisk.ts (drop stale answer if baseHash changed or save in flight).
Task 6: fix round 1/5 (4 addressed, 0 open; commits 9b5eb47..8ea04f0). Real product bug found and fixed on the way: a stale checkDisk read could overwrite a just-saved tab's baseHash.
Task 6: minor (deferred): ~30 test files unstub globals before cleanup() (a global afterEach ordering would fix all); file.changed skipped during a save has no retry after the save (pre-existing)
Task 6: complete (commits f61af5c..8ea04f0, review clean)
Task 7: dispatched (base 8ea04f0, sonnet)
Task 7: implementer DONE, commit 4898300; frontend 388. Outside blocks client-only, not in the Changes tab. Process: Python replace script for store.ts edits; code before tests (RED recorded by disabling the hook); web-design-guidelines manual only; closed-tab outside marks persist until leaving the project.
Task 7: review ❌, Needs fixes. Important: (1) pure line insertions get no mark (before_text "" hits the created-file branch in syncAgentBlocks); (2) overlapping/touching outside blocks (EOF deletion + another hunk; a second outside save over marked lines) unhandled, untested. No false marks for own saves/history/drafts/reconnect; store.ts script hunks clean.
Task 7: minor (deferred): another Studio window's save may be marked "another program" on a checkDisk re-read; editorDisk → agent/store import (cycle note); missing no-mark tests (own save, history restore, reconnect, draft); LCS cap untested
Task 7: fix round 1/5 (3 addressed, 0 open; commits 4898300..f95e9ef). Implementer again appended tests with a shell heredoc (test hunks clean).
Task 7: minor (deferred): outside change dropped when it overlaps an agent block — user isn't told (consider a notice); a second outside save discards earlier non-overlapping outside marks (by design); variable shadowing in syncAgentBlocks
Task 7: complete (commits 8ea04f0..f95e9ef, review clean)
Task 8: dispatched (base f95e9ef, opus)
Task 8: BLOCKED on the licence rule — mcp 2.3.0 needs pywin32 (PSF licence) on Windows, and cffi is MIT-0; everything else MIT/BSD/Apache. Trial install removed; no commits. Asking the user.
Task 8: USER DECISION (2026-11-29): accept PSF (pywin32) and MIT-0 (cffi) licences; use the official mcp SDK. Allowed licence list for this plan: MIT, ISC, Apache-2.0, BSD, SIL OFL, PSF, MIT-0.
Task 8: implementer DONE, commit d3c58c8; fast set 1475 passed 1 skipped; tex e2e passed separately. mcp 2.3.0 + 16 transitive pinned/recorded. Concerns: SDK imports pull uvicorn (bridge start ~3.3 s); under Python-SDK clients the job object kills a Studio the bridge started when the bridge exits (breakaway refused), Node clients allow breakaway.
Task 8: review ❌ (opus), Needs fixes. Important: stale Studio port never dropped when registration fails (_session() outside the try) → bridge stuck on "Studio isn't running" after a Studio restart. Token safety clean; tool→route mapping correct; descriptions 810 chars (2614 total); breakaway fallback clean; startup 3.3 s acceptable (no cheap fix in this SDK).
Task 8: minor (deferred): budget test reads tool_list() not the running server; breakaway/PermissionError path untested; anyio used but not a direct pin; LICENCES row says sse-starlette unused; e2e cleanup gap when start times out; Codex CLI is Rust (job handling unknown)
Task 8: fix round 1/5 (7 addressed, 0 open; commits d3c58c8..e1996d9). anyio 4.16.0 (MIT) pinned.
Task 8: minor (deferred): Studio that can't start → up to 2× the 15 s wait per call; reset mid-POST still resent (could double-apply); GET timeouts not retried (safe to retry)
Task 8: complete (commits f95e9ef..e1996d9, review clean)
Task 9: final review + clean-install/audit dispatched in parallel (opus).
Final review (opus): With fixes. No Critical, no path loses unsaved text. Important: (1) read/search silently cut lines at 300 chars (one-paragraph-per-line LaTeX → agent loops on "read again"); (2) window liveness only a 60 s timer (throttled minimised window dropped though its socket is open) → agent disk write under a clean open tab, unseen (watcher skips own writes). Fix-before-merge minors: POST resent after reset (double-apply); session lifecycle count on failed registration; "read again" loop for tabs in conflict/deleted/unchecked; plus cheap: changes_since reports own edits; agent block arriving over an outside mark; keep() on an unconfirmed id; created-file undo wording; create in missing folder wording; undo-to-buffer for a clean tab leaves disk.
Clean install + bridge + audit (opus): all A steps PASS (wheel 1.36 MB, mcp 2.3.0; read/edit/Keep/Undo/compile through the installed bridge; bridge exits within 4 s). 10 tools, descriptions 810 chars. Audit 16/20, P0/P1 none; P2: focus drops after Keep/Undo/Undo all; bottom panel ~72 px cuts Changes rows; "Undo all 1 changes". Label "mcp" = SDK default client name.
Final fix wave dispatched (base e1996d9, opus): final-fix-brief.md I1-I2, M1-M3, m1-m6.
Final fix wave: DONE, commits 4ead54f c245b23 a6a3d1c; frontend 407, fast set 1498 passed 1 skipped, tex bridge e2e passed.
Final fix wave re-review (opus): all 13 ADDRESSED, no new Critical/Important (commits e1996d9..a6a3d1c).
Final: parked — ChangesTab focus jump: after a refused Undo or failed Keep from the tab, `after.current` stays set, so a later resolution of that change (typing in the block, the editor bar's Keep, another window) moves focus into the Changes tab mid-typing — Ruling: minor, no second fix wave; listed for the user and fixed with the manual-run findings if they want — cost if wrong: focus jumps once in that rare sequence.
Final: deferred: read_file description doesn't mention the 60 000-char cap (output says what to do); sticky Changes head can cover the first focused row when scrolled.
Manual run with the user (2026-11-29): pipx reinstall of the 5b wheel; claude mcp add mylatex -- mylatex mcp (local scope) in a copy of a project; Claude Code compiled, fixed an error, edited a paragraph; Keep, Undo, Show old, Undo all — user: "Everything works". Merge awaits the user's word.
