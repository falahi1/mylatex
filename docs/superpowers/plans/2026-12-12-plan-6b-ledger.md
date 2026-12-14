# Plan 6b ledger: browser tests, kill tests and the two parked items

Plan: `docs/superpowers/plans/2026-12-12-plan-6b-browser-and-kill-tests.md`. Specs: `docs/superpowers/specs/2026-12-11-plan-6-release-checks-design.md` (section 7.2 and the "Window" row of section 5) and `docs/superpowers/specs/2026-12-12-plan-6b-parked-items-design.md`.
Branch `worktree-plan-6b-browser` (public branch `plan-6b-browser`), base `a8f4ef9`. Fast-set baseline 1669 passed; at the end 1706 passed with `-m "not tex and not browser"`, 25 browser tests passed, frontend 429 of 429.

Plan 6b adds real-browser tests of the interface (journeys, window sizes, kill and restore) run here and as a job in `checks.yml`, a bounded retry for the project rename, and builds of non-ANSI-named projects on drives without 8.3 names.

## What was built

- Task 1: `_rename_retrying` in `registry.py`. Retries on `PermissionError` only, waits 0.05, 0.1, 0.2, 0.4 and 0.75 s, then today's `output_locked` or `folder_locked`. Used for the output rename, the folder rename and both undo renames.
- Task 2: `backend/studio/build/links.py`. When `unreachable_by_perl` fires, the build runs through an ASCII junction in a `links` folder beside `builds` (same ASCII, owner-only ProgramData rule). The junction lives for one build, its target is read back and must be exactly the project folder, it is removed on every exit path and swept at start-up, and no delete ever enters it. A non-ANSI subfolder inside the project still gives today's `path_not_reachable`, with no link left behind.
- Task 3: the harness. Helpers moved from `test_flow.py` into `tests/backend/realserver.py`; `tests/backend/ui/conftest.py` with `Studio`, `Edge`, `edge_factory`, `edge_pids`, `kill_edge`, `pick_folder`, `editor_text` and `snapshot`; the `browser` marker. Each test launches its own Edge with a fresh profile and kills only processes whose command line holds that profile folder. Dev-only dependency `playwright==1.66.0` (it brought greenlet 3.5.6, MIT AND PSF-2.0, and a bundled Node driver, MIT).
- Task 4: window-size tests at 1024x768 and 1366x768, scale 1.0, 1.25 and 1.5, plus `ui.scale` 150 at both sizes at scale 1.0 (`ui/layout.py`, `ui/test_window_sizes.py`). The fixture holds 24 projects so the list scrolls with a draft row below the fold. Interface fixes below.
- Task 5: journeys J1 to J5 in `ui/test_journeys.py`. J3 (a missing package, installed from the app's question) runs only with `--run-miktex-install`.
- Task 6: kill tests in `ui/test_kill.py`: kill the browser, the backend, or both while typing, and report the typing lost. The kill lands at the worst point of the draft send cycle (just before the next forced send, timed from the last observed draft PUT). `MAX_WAIT_MS` (5000) and `IDLE_MS` (1000) in `frontend/src/drafts/sender.ts` are unchanged.
- Task 7: `ui/test_restore.py`, every row of the restore table (user-workflow design, section 6.5) through the interface.
- Task 8: the `browser` job in `checks.yml` (`full-suite` leaves browser tests out), the `unreliable` marker and its `not unreliable` expressions removed, wrapper tests, and the replay scripts.
- Task 9: this ledger and the project status.

## Task 1 outcome

- Trials on this laptop: `test_rename_case_only` 0 failures of 200, `test_rename_reverts_output_when_folder_locked` 0 of 200, the whole file (both tests included) 0 of 30.
- The quarantine is lifted: `unreliable` is gone from both tests, and its marker definition and its `-m` use in `checks.yml` were removed in Task 8.
- The cause of the earlier failure (a just-created folder held by antivirus or the indexer) was never reproduced. The retry is a guess at it, bounded to about 1.5 s, and a lock held past that still gives `folder_locked`, with the output folder back in place and the row unchanged (tested). Cost if wrong: a real rename bug stays hidden.

## Measured typing loss

The limit is 6.0 s. Every run prints one line, for example `Typing lost when killed: browser 4.8 s, both 4.9 s, backend 0.0 s (limit 6.0 s)`.

| Where | Browser killed | Both killed | Backend killed |
|---|---|---|---|
| This laptop | 4.8 to 5.0 s | 4.9 to 5.0 s | 0.0 s |
| GitHub runner, cloud runs 1 and 2 | 4.9 s | 4.9 s | 0.0 s |
| GitHub runner, cloud runs 3 to 5 | not read (the job log needs a sign-in) | not read | not read |
| This laptop, after the three-key change (3 runs) | 4.8 s, 4.8 s, 4.8 s | 4.8 s, 4.8 s, 4.8 s | 0.0 s |

- These are worst-case figures by design, not typical ones (ruling in Task 6): about 5 s is the draft sender's `MAX_WAIT_MS`. A first version killed at seeded random points, which always fell just after a send and so measured only the low end (0.7 to 1.0 s); it was replaced.
- Final fix pass: the kill now lands three keys (0.3 s) before the forced send instead of two, so the figure reads about 0.1 s lower than before. The margin of 0.1 to 0.2 s could flake on a loaded runner, and the `browser` job gates releases: `release.yml` calls `checks.yml` as a reusable workflow and the publish job needs all of it.
- The backend scenario asserts a loss of exactly 0.0 s, with a bounded poll of the backend's draft (review fix; before it only asserted at most 6.0 s).
- The browser scenario aborts the window's `/api` requests at the kill point, because Edge takes about 1 s to die.

## J3

J3 ran once on the maintainer's laptop, with the maintainer's approval, with `--run-miktex-install`: 1 passed in 23 s. It installed the `cancel` package there, and that package stays installed (`kpsewhich` with the installer off finds `cancel.sty`). Before that, the implementer ran a throwaway check up to the app's Install question and pressed Cancel, installing nothing. J3 has never run in the cloud and never will (it needs the approval).

## App bugs found and fixed

Found by the browser tests locally:

| Bug | Commit |
|---|---|
| The project list overflowed by 1 px (the Re-check button in the status bar), and the pin button was cut by 4 px. | `4105134` |
| Menus opened off the bottom edge near the window's bottom, and were mispositioned at `ui.scale` 150 (now opened above when needed, with the zoom corrected). | `4105134` |
| The Settings screen's hidden label escaped its area. | `4105134` |
| A missing-folder row hid "Remove from list…"; the project list's header ran past the right edge at a 683 px layout; the editor banner wrapped one letter per line at 683x512 with the files panel open. Fixed by the user's three decisions (below). | `4105134` |
| A project row's visually hidden label (position absolute) escaped the list's scroll area, so the window could scroll with a long list; Escape closing the files drawer dropped focus to the page. | `3156e18` |

Found only on the runner (two app bugs, two test waits and one test race, each fixed and covered by a test):

1. The interface's `.mjs` and `.js` files were served with the type from the Windows registry, so on the runner the PDF.js module worker failed ("The PDF could not be shown") and every test that needs the PDF failed. Any Windows machine with such a registry entry would never have shown a PDF. Fixed with a fixed asset type table (`.js` and `.mjs` as `text/javascript`, `.css`, `.svg`, `.woff`, `.woff2`, and `text/html` for the index) in `_LateStaticFiles.file_response`. Commit `e341c81`.
2. A folder made by an elevated (administrator) MyLaTeX is owned by Administrators, the token's default owner, not by the user, so the new `links` folder was refused as "not the user's" and 16 backend tests failed. `_is_ours` now also accepts the token's default owner (`winacl.default_owner_sid`). A folder owned by another non-administrator user is still refused. The ProgramData fallback was unaffected, because it sets the owner explicitly. Commits `206f6f5` and `5cf9693` (the real, unpatched test now asserts `_is_ours`).
3. Test-only waits that were too short on the runner: the Delete dialog's file count ("Counting files…", now 30 s, `d0aa73f`) and the first screen of the window-size check (30 s, `cead475`). The app shows "Unsaved work…" before the project list while it checks for unsaved work, so the first screen can be slow. The failure now also shows the page's address and first 800 characters of text.
4. A test race in `tests/backend/test_routes_builds.py` (older than Plan 6b): `wait_build` returned as soon as the build's row was terminal, but the build manager lets the build go only after `_run_one` returns, so a clean right after it could get 409 instead of 204. `wait_build` now also waits until the manager holds the build neither as current nor queued. Shown red then green with a 0.3 s delay added after `_run_one` (three clean tests failed before the fix). Commits `1ab9c26` and `9358cf3`. Other test files were not checked for the same race.

## User decisions (2026-12-12)

- Missing-folder row: shows "Folder not found" (shrinking with an ellipsis) and one Locate… button at every size; "Remove from list…" stays in the row's menu.
- Project list header at narrow widths: the search box shrinks from 280 px to about 160 px; below the narrow-window width (1080 px, `frontend/src/screens/narrow.ts`), Open folder… and New project show only their icons, with names as tooltips and accessible names.
- Editor at narrow widths: the files panel overlays the editor like a drawer and closes after a file is picked.
- Junction lifetime: for one build only.
- J3: run once on the maintainer's laptop (above).

## Findings about the design

- The design said a junction cannot point at a network share. That was wrong: Windows makes one, and it passes the read-back, but nothing can be opened through it. So a share is now refused before a link is made, and a non-ANSI project on a share gets today's `path_not_reachable` message instead of an infrastructure error (commit `ad5eb28`, with a check that the link and the project folder are the same folder).
- FAT and exFAT: not verified. No such drive was tested (the controller asked the maintainer about a USB stick; none was tried). The no-8.3 drive test (`MYLATEX_TEST_NO83_DIR`) skips on this laptop, which has no drive without 8.3 names, and runs in the cloud on D:.
- At a 683 px layout width, project names are cut to one letter by the "Restricted" badges. Not a fault under the plan's rules.

## Runner facts

- Windows runner (`windows-latest`) with Edge installed; the runner's Edge version was not read (the job log needs a sign-in), so it is not recorded here.
- Job times in green run 3: build 1 min, browser 11 min, full-suite 23 min, smoke jobs 4 to 6 min. In run 1 the browser job took 6 min 22 s before it was stopped by the PDF failure.
- The runner user is an administrator, which exposed bug 2 above.

## Cloud runs

- Run 1, `49027330357` (public `4f59c92`): build and all six smoke jobs green; browser job failed 11 of 25 (the PDF module worker, bug 1; one window-size combination also timed out on the Delete dialog's file count); full-suite failed 16 tests (the elevated owner, bug 2).
- Run 2, `49135933012` (public `6ad7b70`): build, full-suite and all six smoke jobs green; browser job failed 1 of 25 (window size 1024x768 at 1.5, `ui.scale` 100: 0 project rows within 5 s right after page load, the first-screen wait, bug 3).
- Run 3, `49140261672` (public `6399b4b`), branch `plan-6b-browser`: all green. https://github.com/falahi1/mylatex/actions/runs/49140261672
- Run 4, `49145684313`, after the final fix pass: browser job green (the three-key change); full-suite failed 1 test, `test_clean_during_a_running_build_is_refused_and_touches_nothing` (409 instead of 204, the test race, item 4 above).
- Run 5, `49150078236` (public `4193f46`, the same tree as the merged branch less this ledger update): all green; build 1 min, browser 9 min, full-suite 20 min. https://github.com/falahi1/mylatex/actions/runs/49150078236

## Plan notes

- Branch name: the worktree branch is `worktree-plan-6b-browser`; the public branch in the replay scripts stays `plan-6b-browser`.
- `test_unit_typing_loss` lives in `tests/backend/ui` and so carries the `browser` marker although it needs no browser; it runs with the kill tests (browser job) and not in the fast set.
- Plain `pytest -q` does not exclude `browser` (the default `addopts` is unchanged), so it needs Edge. The fast set excludes it explicitly.
- The backend-kill test overwrites the real Windows clipboard on the machine it runs on.
- The frontend run once showed one failing test (unidentified) in a first run of three; the other two runs passed 429 of 429. Frontend unit tests sometimes hit their 5 s timeout under load on this laptop (SettingsScreen, ConflictView; pre-existing).
- Replay scripts: private commits reached the public repository through six replay scripts (12 commits, then 4, 1, 3, 2, and this ledger update).

## Deferred minor findings (triaged at the final whole-branch review: all left as follow-up, except the Task 6 worst-point margin, which was fixed)

Task 1
- The "held briefly" tests release the lock at 0.3 s, and the first retry that can succeed is at 0.35 s; the 0.75 s retry still covers a late timer. Only the output rename path is exercised by the no-retry test (the helper is shared).

Task 2
- Two backends of one user with non-ASCII `--data-dir` share the ProgramData `links` folder; one's start-up sweep can break the other's running build (no data loss; the builds fallback shares the same way).
- The "still unreachable" message names the part from the original working folder, not from the linked one (in `manager.py`, where the "still unreachable" message is made).
- No tests for `paths.links` being None in `_prepare`, an end-to-end mismatch giving `infrastructure_error`, or the cancel path.
- An extended-length local path (`\\?\C:\...`) is refused as a network path (the network check in `make_link`, `links.py`); the result is today's message.

Task 3
- The `studio` fixture starts the server in `Studio.__init__`; a failure after `start_server` returns leaks the server.
- A `launch_persistent_context` that raises leaves a half-launched Edge unswept.
- `_end` ignores taskkill's result; `edge_pids` (about 0.7 s) is polled every 0.2 s (slow only).
- `edge_pids` with `check=True` can mask the original failure during teardown if the process query hiccups.
- The default `addopts` does not exclude `browser` (see Plan notes).

Task 4
- `layout_faults` misses an ellipsis-hidden button inside its own clipping cell, transform/filter/contain containing blocks, and clip-path or `contain: paint` clippers.
- The Menu zoom correction (`Menu.tsx` near line 102) has no unit test.
- A menu taller than the window still runs past the bottom (no max-height or scroll); "neither fits" and right-to-left conversion are untested; a menu's position goes stale on resize while open (pre-existing).
- The drawer's Escape guards (menu open, dialog open, rename input) are untested.
- The narrow-width `ResizeObserver` logic is duplicated (`ProjectList.tsx`, `EditorScreen.tsx`), and the fake observer helper is copied into three test files.
- Icon-only buttons' `title` tooltip does not show on keyboard focus (their accessible names are fine).
- The `focusOnOpen` ref is never cleared after a failed or slow open, or when another file is shown first (`EditorScreen.tsx` near lines 242 to 250).
- Escape (a window listener) moves focus to Files even when focus was elsewhere while the drawer was open (`EditorScreen.tsx` near line 256).

Task 5
- J1's "no trust question" is one instant check; a late dialog could slip past.
- J2's row match is the group `chapters/one.tex` plus `\b14\b.*Undefined control sequence`, looser than the literal `chapters/one.tex:14`.
- J2's "frames > 0" could flake if a build finished within one animation frame.
- J3 cannot see a native MiKTeX window and relies on the synchronous install and the dialog count; the dependencies of the third candidate package (dashrule) are unconfirmed.

Task 6
- Fixed in the final fix pass: the worst-point margin (`KILL_AFTER_SEND_S`) was two keys early, about 0.1 to 0.2 s, and could flake now that the `browser` job gates releases; it is now three keys early (about 0.3 s). Option not taken: derive the first send time from the PUT body's content length.
- "None survived" counts from the first character (understates by at most 0.1 s).
- The CRLF normalisation of the clipboard could hide an app regression to `\r\n` (it needs a comment).
- A scenario that fails before `_measure` prints no figure (could print "not measured").
- Poll diagnostics: the first read comes after 200 ms, a non-JSON error raises, and `next()` has no default.

Task 7
- The equal-draft "silently" check happens at one instant (`test_restore.py` near lines 111 to 113); a backend backstop exists.
- `editor_text` is read without waiting near lines 155 and 171 (a latent flake).
- A hard-coded `"abcdefghij"` (near line 112); one-shot restore checks in `_no_dialog_or_error` (near lines 79 to 83); the unchanged-file row does not check that the disk is unchanged.

Task 8 and the cloud fixes
- Extensions outside the fixed asset table (`.json`, `.wasm`, `.map`, `.ico`) still take the registry type; none is served today.
- The replay script breaks on a path argument containing a closing parenthesis (`echo %PUB%` inside `if` blocks), and a failed replay leaves a half-built branch (the failure message gives the reset hint only after the base is known).
- No text check in `test_wrappers.py` for `MYLATEX_TEST_NO83_DIR` or the Edge step.
- The default-owner case is tested through `build_root` but not through `usable_build_folder` or `make_link` (covered once the real test calls `_is_ours`, which it now does).

## Open follow-ups

- A `links` folder created by an elevated run is owned by Administrators and is refused by later non-elevated runs. Non-ANSI projects on drives without 8.3 names then fall back to today's `path_not_reachable`. No data is lost. Fixed after the merge (2026-12-13, commits `25cc5e3`, `33ce909` and the one after them): in the user's own `data\links` only, a real folder owned by BUILTIN\Administrators is made the user's alone (`winacl.make_owner_only`: owner and access list) before use, at a build and at the start-up sweep, also when the run is elevated; any other owner is still refused. The ProgramData fallback is never adopted: the review found that another user could move an Administrators-owned folder there and keep a handle open on it, which outlives a change of its access list. Start-up already refuses such a folder there. Not verified on a real machine: a run that is not elevated changing such a folder in its own app-data folder (it relies on the full control the user inherits there).

## Accepted

- The typing-loss figures are worst-case measurements, about 5 s; the 6.0 s limit leaves about 1 s of margin.
- FAT and exFAT are unverified.
- The 1024x768 and 1366x768 windows are tested at scale 1.0, 1.25 and 1.5 and `ui.scale` 150; other sizes are not.
