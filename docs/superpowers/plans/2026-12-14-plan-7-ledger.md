# Plan 7 ledger: tidy-up before Phase 2

Plan: `docs/superpowers/plans/2026-12-14-plan-7-tidy-up.md`. Design: `docs/superpowers/specs/2026-12-14-plan-7-tidy-up-design.md` (sections 6 to 9 built; sections 11 and 12 parked for Phase 2, not built).
Branch `plan-7-tidy-up`, base `44f6153` (the plan's own docs commit). Baselines before Task 1: fast set 1759 passed, 2 skipped, 153 deselected (8 min 27 s); frontend 429 passed in 51 files.

Plan 7 fixes the open items still real on 2026-12-14 that the user could notice in daily use, and adds selecting and copying text in the PDF pane. No new packages, the CSP unchanged.

Status: built, reviewed task by task, a final whole-branch review and one fix wave (all re-reviewed). Final counts: fast set 1762 passed and 2 skipped, frontend 461 passed, browser 26 passed, build clean (below). The user runs `scripts/release_check.py` before merging.

## What was built

- Task 1: a reconnect restarts the watcher with the new `POST /projects/{id}/watch` (unknown id answers `not_found`), so "last opened" does not change and a removed project is never registered again. On `not_found` the window treats the project as removed.
- Task 2: failed draft sends back off 1, 2, 4, 8 and 16 s, then every 30 s; a successful send, a new edit or a reconnect resets the wait to 1 s.
- Task 3: a failed TeX status request says "Couldn't check TeX" (message as a tooltip in the status bar, inline in Settings > TeX; the package list row too) instead of "Checking TeX..." forever.
- Task 4: the package install dialog stays open while it installs ("Installing <file>..."), with no Cancel, and Esc and the backdrop do nothing. Focus stays in the dialog when the clicked button becomes disabled.
- Task 5: zooming or a fit zoom after a resize keeps the same point of the same page at the top of the view, and no page is drawn twice during a render.
- Task 6: the PDF's text can be selected and copied: a pdf.js `TextLayer` over each canvas, released with it. The page stays white in dark mode and the selection shows. Needs `frontend/src/pdf/textLayer.css` (from `pdfjs-dist`, recorded in `docs/LICENCES.md`) and journey J6 in real Edge.
- Task 7: a menu taller than the window scrolls inside it, and the Compile options trigger is disabled with the "paused" tooltip while the backend is down.
- Task 8: History shows seconds for versions in the same minute; the changed-outside icon has the tooltip "Changed outside the app"; a notice with a button stays until it is closed or its button is used, and has a close button (interface spec section 12 updated).
- Task 9: Duplicate is announced ("Duplicated as <name>") and focused; leaving an unchanged setting clears only its own validation message.
- Task 10: the two look-at-it items (below).
- Task 11: this ledger, the project status, the full checks and the replay script.

## Decisions made before and during the work (user, 2026-12-14)

- Item 1 (typing lost when another window removes or deletes the open project) is parked for Phase 2. Design: section 11 of the design.
- PDF search is parked for Phase 2. Design: section 12 of the design. Section 6.2's text layer is what it will build on.
- Item 8 (an outside change landing on an agent's pending block) was found already fixed while planning (`syncAgentBlocks` already shows a notice). Nothing built for it.
- Text selection and copying go into our own viewer (`pdf/viewer.ts`), not pdf.js's ready-made viewer component.

## Rulings during the work

Before Task 1 (a scan of the plan for places where tasks disagreed):

- Ruling: T6 browser test switches to dark with the existing theme toggle button, not Settings — cheaper, same effect — cost if wrong: one locator.
- Ruling: T1 projects.test helper for a 404 uses the existing mockApi Response form (as SettingsScreen.test does with `new Response(...)`) — cost if wrong: none.

At the Task 5 review:

- Ruling: fix the test (same-node assertion, proven by removing the guard) — the spec's Review Focus 5 wants a real check — cost if wrong: none. (The plan's "draws each page once" test could not fail, because `replaceChildren` replaces the node.) Also asked: a consecutive-zoom test, and cleanup into `afterEach`.

At the final review:

- Ruling: Settings > TeX keeps the error message inline (design said tooltip) — inline is clearer on a settings page and the status bar keeps the tooltip — cost if wrong: one line of markup.
- Ruling: rotated-page text layer ([data-main-rotation] rules) and page-1-size boxes stay follow-up — older limitation, rare in the user's documents — cost if wrong: misplaced selection on landscape pages.

## Commits

The branch has 18 commits after the plan's own docs commit, plus two from Task 11. Hashes are the private branch's; the Task 11 rows have none here because a commit cannot name its own hash.

| Commit | Content |
|---|---|
| `44f6153` | Plan 7 design and plan |
| `13307da` | Task 1: a reconnect re-watches the open project by id, so a removed project never comes back |
| `2c36645` | Task 2: failed draft sends back off up to 30 s instead of retrying every second forever |
| `6e874c5` | Task 3: a failed TeX check says so instead of "Checking TeX..." forever |
| `6c60b36` | Task 3 fix: the TeX package list row also says when the TeX check failed |
| `649f0d6` | Task 4: the package install dialog stays open until the install ends |
| `59445d7` | Task 4 fix: focus stays in the package install dialog while it installs |
| `930e850` | Task 5: zooming or resizing the PDF keeps the same place on the page |
| `86021ef` | Task 5 fix: the PDF zoom tests catch a stale render and pin consecutive zooms |
| `1c9f812` | Task 6: text in the PDF pane can be selected and copied |
| `c2d2a6a` | Task 7: tall menus scroll inside the window; Compile options pauses while disconnected |
| `4ad6007` | Task 8: History seconds, changed-outside tooltip, notices with a button stay |
| `32c8133` | Task 8 fix: using a notice's button also closes it |
| `1975e98` | Task 9: Duplicate is announced and focused; an unchanged setting keeps its error |
| `bcc48b2` | Task 10: the History tab opens the bottom panel tall enough for its versions |
| `f5c7e18` | Final-review fix: a drag over empty space in the PDF no longer selects to the page's start or end |
| `c05b2ad` | Final-review fix: a dialog takes the focus back only from a disabled control in it or the page body |
| `26bea39` | Final-review fix: two flaky tests wait for the Skip focus and the trust PATCH |
| `9343e86` | Final-review fix: a duplicated project the search hid is not focused later |
| (Task 11) | test: the route table lists POST /projects/{id}/watch |
| (Task 11) | docs: Plan 7 ledger and project status |

## Task 10: the two things to look at in the running app

Looked at in real Edge at 1024x768 and 1366x768, light theme, on a throwaway project in a temporary data folder.

- History panel at its default height: 0 whole version rows were visible at both sizes (the first was cut off). A fault under the design's rule (fewer than 2 whole rows under a day heading). Fixed in `bcc48b2`: choosing History while the user has not sized the panel opens it at 196 px (not marked as user-set; a user-set size is kept). After: 4 whole rows at both sizes.
- PDF toolbar: at 1024 px it wraps onto two rows (page navigation and zoom, then the open-in-new-window button). Allowed by the design; nothing clipped, overlapping or outside the pane, `layout_faults` empty, `test_window_sizes` 8 passed. No change.

## Final whole-branch review

Opus reviewer over `44f6153..bcc48b2`. Verdict: ready to merge with fixes.

- Important: drag selection could jump without pdf.js's `endOfContent` and `.selecting` handling, and was untested across a page boundary. Fixed in `f5c7e18`: the `endOfContent` div, the `.selecting` class and the selection listeners were ported by hand (the ready-made `TextLayerBuilder` needs `globalThis.pdfjsLib` and the whole viewer module). J6 grew four real mouse-drag steps, including across the page boundary; the step into a line gap failed before the port and passes after.
- Minor, fixed in `f5c7e18`: the dead inline layer width and height (pdf.js overwrites them); a synchronous throw from the text layer constructor dropped the page from the rendered set and redrew it on every scroll pass.
- Minor, fixed in `c05b2ad`: the Dialog focus guard was broader than needed; it now takes focus back only from a disabled control in the dialog or the page body.
- Minor, fixed in `26bea39`: the AddFiles Skip-focus test and the Settings trust test were races in the tests, not in the Dialog (they failed once under load); they now wait.
- Minor, fixed in `9343e86`: a stale `focusId` in the project list could focus a duplicated project that a search had hidden.
- Left as follow-up (see the rulings): rotated pages and page-1-size boxes in the text layer; Settings > TeX shows the message inline, not as a tooltip.

Fix-wave re-review (opus): all six addressed, no new breakage, no listener leak. Copy normalisation is not needed, because `streamTextContent` normalises in the worker, so ligatures copy as letters. Follow-ups from it: the older-Chromium end-block branch is untested; `selectionchange` is covered only by J6.

## Checks made

- Each task was written test first where the plan said so, and reviewed. Tasks 3, 4, 5 and 8 each needed one fix round; Tasks 1, 2, 6, 7, 9 and 10 were clean. Task 1's frontend red state was not observed (the implementer changed the code first); Task 4's fix round had no red step.
- Task 5's "draws each page once" test was made able to fail (same-node assertion) and proven against a removed guard.
- Task 10 looked at the real layout in Edge (above). J6 and the window-size tests ran in real Edge.
- Run on the final tree (commit before this ledger), one after another, in PowerShell, without `--run-miktex-install`, `--run-recycle-bin` or `--run-onedrive`:

| Check | Baseline | Final |
|---|---|---|
| Fast set `-m "not tex and not browser"` | 1759 passed, 2 skipped, 153 deselected | 1762 passed, 2 skipped, 154 deselected (8 min 6 s). The first full run gave 1760 passed, 1 failed: see below |
| Frontend `npm --prefix frontend test -- --run` | 429 passed (51 files) | 461 passed (51 files), about 195 s. The first full run gave 460 passed, 1 failed (test not identified, output was cut); the repeat run, alone, passed all 461 |
| `npm --prefix frontend run build` | n/a | Clean (type check, then Vite build) |
| Browser `-m browser` | 25 (Plan 6c's run) | 26 passed (J6 is the new one), 10 min; typing lost when killed: browser 4.8 s, both 4.8 s, backend 0.0 s (limit 6.0 s) |

- A real miss found by this task: 	est_route_table_matches_app failed on the first fast run, because Task 1's new route POST /projects/{id}/watch was not in API_ROUTES in 	ests/backend/test_routes_files.py (that table also drives the cookie-required checks). Added in a separate commit (	est: the route table lists POST /projects/{id}/watch); the file and 	est_agent_auth.py then passed (161), and the whole fast set was run again: 1762 passed (1 more test, the new route's auth check).
- Under load, the AddFiles Skip-focus test and the Settings trust-choices test each failed once; both passed alone, and `26bea39` made them wait.
- Not run, on purpose: `scripts/release_check.py`, the Recycle Bin and OneDrive tests and the package-install tests.

## Deferred minor findings

All left as follow-up. Items marked fixed were fixed in the final-review fix wave and are not open.

Task 1
- The unknown-id route test passes without the route (another test proves the route).
- The "not.toContain" assertion before the reconnect is near-vacuous.

Task 2
- No test for `discard()` during a back-off.
- `failures++` after `discard()` is stale but unreachable in practice.

Task 3
- There is a second `messageOf` in `stores/projects.ts` (the store must not import a screen).
- The "Something went wrong." fallback is untested (unreachable through `ApiError`).
- Hook order in `Tex.tsx`.
- The package list row shows no error detail (the Tools row does).

Task 4
- The Dialog focus effect has no dependency array (guarded, harmless).
- Stacked dialogs have no focus coordination (older; check whether Ctrl+P and Ctrl+Shift+P are guarded while a dialog is open).
- Esc calls `preventDefault` with `closable` false: intended.

Task 6
- (Fixed) The dead inline layer width and height, and its unit test.
- (Fixed) A synchronous throw from the text layer constructor.
- The J6 dark-mode step copies "words", not "Selectable".
- The fake `getTextContent` is unused.

Task 7
- The `scrollIntoView` stub is not restored in `afterEach`.
- Zoom division is untested in jsdom.
- The disabled trigger's title tooltip may not show in some browsers.
- A menu already open when the connection drops stays usable.
- `overflow-y` is inline, not in `Menu.module.css`.

Task 8
- The notice's focused state is now effectively dead.
- A long `sameMinute` line in `HistoryTab`.
- `Tabs.module.css` has an `inline-flex` outside the plan's file list (justified).
- A synchronous throw from a notice action leaves the notice open (the real action is async).
- An inline duplicate of the close filter.
- Focus still holds fading notices, though the comment says pointer only.

Task 9
- (Fixed) `focusId` can go stale if a search hides the copy.
- A stale store error reappears after an out-of-range value is undone (arguably right, untested).
- The announcement is never cleared.

Task 10
- A History click before the session is restored may be overwritten.
- No assertion that the 196 px height stays after leaving History.

Final review
- Rotated (landscape) pages: no `[data-main-rotation]` rules in the text layer; page-1-size boxes.
- The older-Chromium `endOfContent` branch is untested; `selectionchange` is covered only by J6.
- Settings > TeX shows the message inline, not as a tooltip.

## Open follow-ups

- Phase 2 items parked by the user: typing kept when another window removes the project (design section 11) and PDF search (design section 12).
- The user runs `scripts/release_check.py` before merging, and before tagging the next release.
- Merging and every push are the user's. The public repository is updated with the replay script, which makes branch `plan-7-tidy-up` in `mylatex-public` without pushing.
