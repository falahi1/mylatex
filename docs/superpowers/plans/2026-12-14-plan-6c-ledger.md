# Plan 6c ledger: the local pre-release check

Plan: `docs/superpowers/plans/2026-12-14-plan-6c-release-check.md`. Spec: `docs/superpowers/specs/2026-12-11-plan-6-release-checks-design.md`, section 7.3 as revised on 2026-12-14.
Branch `plan-6c-release-check` (public branch of the same name), base `eade41a`. Fast-set baseline 1717 passed, 2 skipped, 153 deselected, before Plan 6c's tests; after Task 3, 1755 passed, 2 skipped with `-m "not tex and not browser"` (38 new tests in `tests/backend/test_release_check.py`; 1717 + 38 = 1755). The plan's own baseline figure (1706) was Plan 6b's and is out of date.

Plan 6c adds one command, `.venv\Scripts\python scripts\release_check.py`, run from PowerShell on the maintainer's laptop before tagging a release. It runs what the cloud cannot: the whole suite against this laptop's MiKTeX, and the opt-in tests that touch real things.

Status: built, reviewed, and run in full once by the maintainer (PASS, below). The script's backend and OneDrive parts were never run during the work, because they use the real Recycle Bin and the real OneDrive. Fast set after the final fix wave: 1759 passed, 2 skipped.

## What was built

- Task 1: preconditions and the tree comparison. `refusals` stops the check with exit code 2 when it runs under Git Bash, when the repository has uncommitted changes, or when MiKTeX's auto-install setting is not Never; it also checks that the installed package version matches the project's. `git_tree` reads the tree of a repository's HEAD (30 s limit, `None` on any failure). `compare_trees` fails the tree part with a message that says which problem it is: `mylatex-public` missing, not a git repository, unreadable, or at a different tree.
- Task 2: the five parts (interface build, frontend tests, backend tests, browser tests, OneDrive test), `run_part`, `read_junit`, `judge` and `format_report`. Each part runs as a child process, its output is copied to the console and to a log file, and the JUnit file of a test part decides pass, fail or skipped. Ctrl+C kills the child's whole process tree and the part shows as FAIL "interrupted". Child output is decoded as UTF-8 with `errors="replace"`. The typing-loss line from the kill tests is picked out of the browser part's output.
- Task 3: `main` and the release steps. Options `--public <folder>` and `--run-miktex-install` (the flag is the approval for that run's package-install tests, as before). The tree comparison runs first, then the parts in order. A failed part does not stop later ones, except that a failed interface build skips the browser tests. Exit code 0 when nothing failed, 1 when a part failed, 2 when a precondition refused, 130 after Ctrl+C. The report prints the commit and its tree hash, one line per part, the names of failed tests, the typing-loss line, the total time and the folder with the full logs (in the temp folder; nothing is written into the repository). `docs/releasing.md` now makes the check a required step after mirroring and before tagging (nine steps; the later "only after" reference was renumbered).
- Task 4: this ledger and the project status.

## Decisions made before the work (user, 2026-12-14, brainstorming)

- Option C: no real-project check. The cloud checks already install and test the release wheel on clean machines, and the user did not want their own projects in the check now.
- Because of that, no pipx installs of the new and the last release are made locally.
- The check runs in the private repository, which has the virtual environment and the frontend packages, and compares its commit's tree with `mylatex-public`'s HEAD. This works because the mirror keeps the two trees identical.

## Rulings during the work

Before Task 1 (a scan of the plan for places where tasks disagreed):

- A: `_gather(public) -> dict` returns the keys `env`, `porcelain`, `installed_version`, `project_version`, `auto_install`, `npm`, `commit` (short hash), `private_tree` and `public_tree`. `main(argv, *, gather=_gather, run=run_part)`, so tests fake both and make no real git calls. Cost if wrong: a rename in Task 3 only.
- B: the fake `run` returns `(Outcome, output_text)`, like `run_part`; `main` passes `log_file = logdir / "<part slug>.log"`. Cost if wrong: test rework.
- C: `run_part(part, log_file, popen=subprocess.Popen, kill_tree=_kill_tree)`. It reads the JUnit file, judges it and measures the seconds itself. Cost if wrong: none beyond Task 2.

At the Task 2 review (two Important findings, both fixed in `f603b4a`):

- The skip rule. The plan said a part is skipped when pytest exits 5 or the only test skipped. The spec says a skipped part is one where nothing ran, not a crashed one. So the rule is now: skipped only when the exit code is 0 or 5, and (it is 5 or every test skipped); any other exit code is FAIL. Cost if wrong: a part that truly skipped everything but exited non-zero shows FAIL, which is visible and safe.
- The stale results file. `run_part` deletes the part's JUnit file before launching, so an old file from an earlier run can never be read as this run's result, whatever `main` does. Cost if wrong: none.

At Task 4:

- The public replay script is written after the final review and its fix wave, so it covers every commit of the branch (including the docs commit `f8b8dc1`). A script written now would miss the fix wave.

## Commits

| Commit | Content |
|---|---|
| `f8b8dc1` | Plan 6c design revision (option C) and plan |
| `1f89a36` | Task 1: preconditions and the tree comparison |
| `f8a89c4` | Task 2: parts and report |
| `f603b4a` | Task 2 fix: a crashed part is never skipped, no stale results file |
| `7d174c4` | Task 3: `release_check.py` runs the check; `releasing.md` requires it |
| `42ca8ef` | Task 4: this ledger and the project status |
| `5023030` | Final-review fixes (below) |

## Final whole-branch review

Verdict: ready to merge with fixes. The reviewer checked the real integration points with cheap runs, none of which touched the Recycle Bin, OneDrive or MiKTeX:

- The real frontend command, through `npm.CMD` and `run_part`, limited to one test file: Vitest 5.1 wrote the JUnit file at the given path, and the part came out PASS.
- `--collect-only` for each pytest part: the command line's `-m` replaces the one in `addopts`; the backend part collects 1882 tests including both Recycle Bin tests and no package-install test; the browser part 25 (26 with `--run-miktex-install`, the extra one is J3); the OneDrive part 1.
- The typing-loss line is printed under `-q`, at the start of a line.
- `_kill_tree` ends the whole `cmd.exe` and node tree of an npm part.
- The private and public `main` trees were identical.

Fixed in `5023030` (one fix wave, re-reviewed):

- Important: Ctrl+C during the interface build or the frontend tests hung. Node exited, but `cmd.exe` (running `npm.CMD`) waited at its "Terminate batch job (Y/N)?" prompt on the console's input, so the script never saw the end of the output and never killed the tree. The children now get no console input (`stdin=DEVNULL`); the reviewer reproduced the hang and saw the fix end the part 0.2 s after Ctrl+C.
- Important: the pytest logs had doubled line ends (`\r\r\n`). The log file is now written with `newline=""`.
- Child output that is not UTF-8 (Python children write the ANSI code page in a normal PowerShell) is decoded with the computer's own code page instead of showing replacement characters.
- The spec's anti-goal no longer mentions the real-project list.
- The tree comparison's result is printed at once after the header, so a mismatch can be stopped and mirrored before the 35-minute run.

## Checks made

- Each task was written test first and shown red, then green: 12 tests after Task 1, 28 after Task 2 and its fix (the stale-file test was red before the fix), 38 after Task 3, all passing with warnings treated as errors.
- Each task passed its review; Task 2's first review needed one fix round (above), and Tasks 1 and 3 were clean.
- A refusal smoke test in Task 3: with an untracked scratch file present, the script printed "The check did not start:", listed the file and exited 2 without running any part. The scratch file was deleted.
- Fast set after Task 3: 1755 passed, 2 skipped, 153 deselected, in about 8 minutes.
- Not run, on purpose: the script's backend and OneDrive parts, and anything with `--run-recycle-bin`, `--run-onedrive` or `--run-miktex-install`. The unit tests use fake child commands.
- Not yet checked: the whole script end to end, on this laptop, against the real tree comparison. That is the first real run.

## First real run

Run by the maintainer on 2026-12-14, from PowerShell in the plan's worktree, with `mylatex-public` on the replayed branch `plan-6c-release-check`. Commit `3ea2d2c`, tree `ca855907e3c2` on both sides. Without `--run-miktex-install`. Result: PASS in 37 min 34 s.

| Part | Result | Time |
|---|---|---|
| same tree as public | PASS | 0 s |
| interface build | PASS | 6 s |
| frontend tests | PASS, 429 passed | 171 s |
| backend tests | PASS, 1878 passed, 8 skipped | 1565 s |
| browser tests | PASS, 25 passed | 496 s |
| OneDrive test | SKIP: the OneDrive app was not running | 16 s |

- Typing lost when killed: browser 4.8 s, both 4.8 s, backend 0.0 s (limit 6.0 s), the same as Plan 6b's figures.
- The backend part ran the real Recycle Bin test, which left its two temporary folders in the maintainer's Recycle Bin, as expected.
- The tree row printed at once after the header, and the report was clear enough to act on without opening the logs.
- The frontend part printed the known harmless stderr lines (the PDF.js "legacy build" warning, "Could not save the window layout" in tests without a backend, one caught CodeMirror range error in a marks test); all 429 tests passed.
- Not covered by this run: the real OneDrive test (skipped) and the package-install tests (not asked for).

## Deferred minor findings

Triaged at the final whole-branch review: all left as follow-up, except the log line ends (Task 2, fixed in `5023030`). Added there: a Ctrl+C outside `run_part` (at the moment a child starts, while reading JUnit, between parts) gives a traceback with no report; on the console (not in the log) a line from a Python child can still show a doubled line end.

Task 1
- `git -C` on a plain folder inside another repository returns that repository's tree. The fix is to check `--show-toplevel`.
- The stale-version message reads "is None" when the package is not installed.
- Untested: `private_tree` being `None`, more than 10 uncommitted lines, and the text of the mismatch fix.
- The test repository's commit does not set `-c commit.gpgsign=false`.

Task 2
- (Fixed in `5023030`.) The log file was opened without `newline=""`, so line ends became `\r\r\n`.
- An exception other than `KeyboardInterrupt` inside the output loop leaves the child running (no kill).
- A second Ctrl+C during the wait after the kill escapes as a bare traceback.
- The `proc.wait()` interrupt path is untested.
- `int(float(attr))` raises `ValueError` on a malformed JUnit attribute, and it is not caught.
- The counts column is not truncated.

Task 3
- `_git_out` uses `check=True`, so a git failure gives a traceback and exit code 1 instead of a plain refusal.
- Importing `studio` writes `__pycache__` under `backend/` (git-ignored; `sys.dont_write_bytecode` would avoid it).
- Ctrl+C during `_gather` gives a traceback.
- Two runs started in the same second would use the same log folder name.

## Open follow-ups

- The real OneDrive test was skipped in the first run (OneDrive not running); the 0.1.4 release check should run with OneDrive running.
- Merging and every push are the user's.
