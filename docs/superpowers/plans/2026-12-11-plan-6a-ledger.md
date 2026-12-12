# Plan 6a ledger: cloud checks

Plan: `docs/superpowers/plans/2026-12-11-plan-6a-cloud-checks.md`. Spec: `docs/superpowers/specs/2026-12-11-plan-6-release-checks-design.md`.
Branch `worktree-plan-6a-checks`, base `b0594ad` (version 0.1.3). Fast-set baseline 1629 passed; at the end 1657 passed.

Plan 6a adds `checks.yml` (build, smoke jobs and the full suite on GitHub's Windows machines), a smoke script that drives an installed MyLaTeX like an agent app, and a `release.yml` that uploads to PyPI only the wheel that passed the checks.

## What was built

- Task 1: the log-parser timing test is now a ratio test (clean ratios 1.86 to 2.14 over 10 runs, threshold 3.0). Two rename tests are quarantined with the `unreliable` marker, see Task 1 below.
- Task 2: `scripts/ci/smoke.py` (installed wheel, real MiKTeX, one line per check, stops the backend on every exit path).
- Task 3: `checks.yml`, the `.github/actions/miktex` action, `scripts/ci/`, and the app fixes below.
- Task 4: `release.yml` calls the checks and publishes the same wheel; `docs/releasing.md` updated.
- Task 5: this ledger and the project status.

## Runner facts

Found from the runs (Windows runners):

- MiKTeX 25.12 from the basic installer (per-user install, `--private`); latexmk 4.90 (this laptop has 4.86a); Biber 2.21; MiKTeX-pdfTeX 4.23.
- Strawberry Perl 5.42 is on PATH. Git Bash's MSYS Perl (`C:\Program Files\Git\usr\bin\perl.exe`) is also on PATH (the diagnostics showed both). The Git Bash job exists to put MSYS Perl in front of latexmk in bash steps; that it reproduces the 0.1.2 bug is proved only by the pending 0.1.2 run below.
- ANSI code page 1252, the same as this laptop. 8.3 short names are on for C: and off for D:. Edge was not checked (the browser tests of Plan 6b will need it). The runner user is an administrator, so every `initexmf` call prints "security risk: running with elevated privileges" on stderr.
- The installer ignores a moved `%LOCALAPPDATA%`, so MiKTeX always lands under the runner's real profile.
- MiKTeX install time: the installer step took 75 s (run 8, smoke-pwsh) and 57 s (run 11, smoke-spaced-miktex); the whole action took about 1 min 21 s in run 2, before any warm-up existed.
- Job times (run 13): full-suite 25.8 min (the first fully green backend and frontend), smoke 5.9 to 7.7 min, build 0.3 min. Backend tests alone took 13 to 17 min on C: in runs 5 to 12 (17m05, 16m04, 16m32, 13m13). Job limits: build 10, smoke 20, full-suite 45 minutes.

## Task 1 outcome

- The log-parser timing test became a ratio test; it is stable, but about 25 s instead of 5 s. Worth watching in the cloud gate's time.
- `test_rename_case_only` failed on 0 of 100 isolated runs here and `test_rename_reverts_output_when_folder_locked` failed once in 15 whole-file runs (`output_locked`). Both are quarantined with `unreliable` (excluded from the gate) and no app change was made. The cause is suspected to be antivirus or the Windows indexer holding a just-created folder; it was not reproduced. Cost if wrong: a real rename bug stays hidden from CI.

## Real app bugs the runner found

Each one is fixed on this branch and covered by tests:

| Bug | Commits |
|---|---|
| An elevated `initexmf` adds a "security risk" line to its output, so the reader of MiKTeX's auto-install setting rejected it and every build warned (and some failed). Any user running as administrator hit it. The reader now takes the last line that is a known value, and the CI action reads stdout only because the order of merged streams is not guaranteed. | `692cdca`, `4a12492` |
| A non-ANSI project folder (for example Japanese) on a drive with no 8.3 short name: Perl reaches such a folder only through its short name, so the build wrote no log. The app now fails early with `path_not_reachable` and a plain message. | `f76ce3d` |
| latexmk 4.90 keeps the Biber rule in `main.fdb_latexmk` after biblatex is removed, so stale Biber and BibTeX problems stayed. Whether the bibliography step is active is now decided from the current run. | `f76ce3d` |
| After that, latexmk 4.90 kept exiting with 12 and the app showed a lasting "exited with code 12 but reported no error" warning. It is suppressed only when latexmk reports no error of its own, its summary names only bibliography rules and the bibliography is inactive. | `2eaa7c0` |
| A run that wrote no `.bcf` still counted as using biblatex. An absent `.bcf` now means the bibliography is inactive. | `868672e` |
| The leftover `.bcf` in the build folder made latexmk 4.90 run Biber again after the bibliography was dropped. The job's stale `.bcf`, `.bbl`, `.blg` and `.run.xml` are now deleted from the app's build folder (never from the project) through the existing safe-delete path. | `43470a6` |

## CI lessons

- MiKTeX's own downloader stalls on some runner VMs (about 25 s per attempt, on every mirror) while plain HTTPS to the same hosts works. It hit a different job in most runs, so no fixed job was at fault. A local-repository fallback was rejected by MiKTeX ("Not a package repository").
- Never run a lookup without the installer switched off: a `kpsewhich` without `--miktex-disable-installer` on a fresh install waits on an install prompt, and one run hung for 30 minutes (run 8). Every lookup now disables the installer, runs under a per-command timeout and starts with AutoInstall set to 0.
- Package ids must be real: `biber` is not a MiKTeX package (`biber-windows-x64` is). The old loop had ignored the error. An unknown id now fails at once, and only network failures move to the next mirror. The pinned mirror list (three CTAN copies, tried in order) exists because random mirrors timed out.
- Hand-installed packages were not picked up: files copied into MiKTeX's root, or a root registered with an elevated `initexmf --register-root`, left `latexmk -v` failing. Healthy runs had relied on MiKTeX fetching `latexmk` on the fly.
- Smaller things: an unquoted `: ` in a YAML plain scalar made `checks.yml` invalid (run 1); the installer download once timed out and the retry options did not retry a connection failure, so the installer is cached and re-checked by hash every time; `substring` is not an expression function in action metadata, so the cache key is computed in a PowerShell step; a step after a failed action must not run.
- **User decision (2026-12-12): cache a provisioned MiKTeX.** The fetch-it-by-hand paths kept failing and the alternative was to accept reruns. The action now provisions MiKTeX once by the path run 13 proved (install, fetch what is missing, a warm-up build with AutoInstall 1, so MiKTeX may fetch packages on the fly, then AutoInstall set back to 0 and a second warm-up at 0 to verify), saves the install root and MiKTeX's user data and configuration to the actions cache, and saves only after every check has passed. On a hit it restores them and re-proves them with the same checks and a warm-up at AutoInstall 0. The key is the MiKTeX version, the installer hash, the install directory and a hash of the action file. Each key is about 174 MB, and the installer still runs each time (it works offline). In run 17 the key was computed and the first caches were saved; cmd and bash stalled while provisioning on that cold run.
- Cache scope: GitHub lets a release tag read caches made on `main`, so `main` should be pushed, and its checks finished, before a release. `docs/releasing.md` says so.

## After the merge (2026-12-12)

`workflow_dispatch` is offered only for workflows on the default branch, so these two runs happened after the branch was merged to `main` in the public repository. Both came out as expected.

1. `checks.yml` by hand with `pypi_version` = `0.1.2`, the release that has the Git Bash Perl bug that 0.1.3 fixed: `smoke-bash` failed, every one of its six projects with "The build wrote no log (main.log)", and every other job passed. The gate catches the bug it was built for.
   - https://github.com/falahi1/mylatex/actions/runs/48928483666
2. `release.yml` by hand: every check passed and the publish job was skipped, so nothing was uploaded.
   - https://github.com/falahi1/mylatex/actions/runs/48928547513

Green runs: the last branch run (every job, 15 min 42 s, MiKTeX from the cache) https://github.com/falahi1/mylatex/actions/runs/48916654998 and the first run on `main` https://github.com/falahi1/mylatex/actions/runs/48920712368, which also saved the MiKTeX caches for release tags.

## Parked for the user

- `rename_project` may fail briefly when antivirus or the indexer holds a just-created folder (`registry.py` output rename, then the folder rename). A short bounded retry on `PermissionError` could fix it for real users. Suspected, not reproduced; the two rename tests stay quarantined until then.
- Building projects with a non-ANSI folder name on drives without 8.3 names (for example a second drive or a USB stick) could work through an ASCII junction or `subst`. Today the app stops early and says why.

## Deferred minor findings: fixed afterwards

- `5796fc9` smoke script: the stop check follows the backend's pid and says ok only when it has exited (or says plainly that no pid was known); `tasklist` and `taskkill` have a timeout; the bridge-stderr folder is removed; indentation and long lines tidied. The tests read the pid from the stop line.
- `c68afd9` app: the `path_not_reachable` message advises moving to drive C: only when the folder is not already there; `_bib_rule_active` documents the hidden-problem rule; tests for `_aux_has_bibdata` (`..`, absolute path, 200-file cap) and for BibTeX-active `tool_exit`; the Japanese-name unit tests skip on CJK ANSI code pages.
- `e531d85` CI: the warm-up looks for `latexmk.log` in the per-user and the common log folders; no sleep after the last failed attempt; `mpm --set-repository` is checked; `checks.yml` no longer runs on tag pushes.

The other three earlier findings were already fixed during Plan 6a: the bridge's stderr tail in the start-backend failure (`27a2193`), the auto-install reader taking the value whatever order `initexmf` prints (`4a12492`), and the absent-`.bcf` test (`868672e`, `test_a_bibliography_that_left_no_bcf_is_not_active`).

## Accepted

- Bibliography problems stay hidden behind a fatal LaTeX error until it is fixed (by ruling; the LaTeX error is reported).
- The ratio test takes about 25 s.
- Parallel jobs may print cache-save warnings.
