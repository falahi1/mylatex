# Plan 6: Release Checks on Other Setups, and Crash Tests

Date 2026-12-11. Status: draft for the user's review.

## 1. Why

MyLaTeX is public: people install it with `pipx install mylatex` or through an agent plugin, on Windows machines that are not this laptop. Releases 0.1.1 to 0.1.3 each fixed a bug that only showed on a setup the tests never ran on:

- a menu opened near the window's left edge went off-screen (0.1.2);
- builds started from Git Bash used MSYS Perl, which broke every build (0.1.3).

Today nothing runs the tests before a release. `release.yml` builds the wheel on Ubuntu and uploads it to PyPI. The backend and frontend suites run only on this laptop, by hand.

The user's goal for Plan 6: **a release that works here also works on other setups.** The user also chose to keep the crash work planned earlier for this plan (user workflow design, section 9: kill tests and the real-project run), so Plan 6 has two parts.

## 2. Goals

1. **Cloud checks.** On every push to `mylatex-public` and before every PyPI upload, clean Windows machines install the exact wheel that will be uploaded and prove it works across the setups in section 5. A failing check stops the upload.
2. **Crash and kill tests.** Kill the backend, the browser window, or both while typing in the real interface; measure the text lost; restore through the interface. Goal from the workflow design 6.1: at most about 5 s of typing lost.
3. **Interface journeys.** J1 to J6 from the original spec (appendix A.6), updated to the current app, run in a real browser against a real backend.
4. **Local pre-release check.** One command on this laptop runs what can't run in the cloud: the user's real projects, built from copies, with the originals proven unchanged; and the opt-in tests (package install, Recycle Bin, OneDrive).
5. **Release steps updated.** `docs/releasing.md` gains the local check before tagging and states that the cloud checks gate the upload.

## 3. Non-goals

- macOS, Linux or TeX Live. The app is Windows and MiKTeX only.
- Running Claude Code, Gemini CLI or Codex in the cloud. The checks talk to `mylatex mcp` over stdio as those apps do, with the official MCP client; the apps themselves stay a manual check.
- A real power cut. A hard process kill is the closest the tests can get; the atomic, flushed writes already cover the disk side.
- New app features. Plan 6 fixes bugs it finds, but adds no behaviour beyond what the tests need (for example a test hook, if one is needed).

## 4. Anti-goals

- **Touching the user's real LaTeX folders, MiKTeX or its settings.** The local check works on copies, hashes the originals before and after, and refuses to run if a copy would land inside an original.
- **Putting the user's documents or paths anywhere public.** The real-project list lives outside the repository; nothing the check writes into the repository names them. `docs/superpowers` is mirrored to the public repo, so this document names no paths either.
- **A gate people learn to bypass.** A flaky cloud check that blocks releases is worse than none. Known timing-sensitive tests (`test_parenthesis_heavy_log_is_linear`, the occasionally flaky `test_rename_case_only`) are made reliable or kept out of the gate, never retried blindly.

## 5. Setups the cloud checks cover

| Dimension | Values | Why |
|---|---|---|
| Shell the app is started from | PowerShell, cmd, Git Bash | The Git Bash Perl bug; PATH and quoting differ per shell |
| Python | 3.13, 3.14 | Both are supported in `pyproject.toml` |
| Install | the release wheel through `pipx` on a machine with nothing from development | Catches files missing from the wheel and dependencies only present here |
| MiKTeX | per-user install with "install missing packages" set to Never; one job with MiKTeX in a path with a space | Default user setup; the spaced-path fix |
| Perl | the runner's Strawberry Perl; MSYS Perl first on PATH (Git Bash); no Perl at all | Wrong Perl and missing Perl both happen on real machines |
| Paths | app data and a project folder with a space and an accented letter | Biber fails on non-ASCII output paths; the build folder has an ASCII fallback that needs proving |
| Window | 1024x768 and 1366x768, at 100 %, 125 % and 150 % scaling | Menus, popovers and toolbars must stay inside the window |
| Agent bridge | `mylatex mcp` started by an MCP client: list tools, read, propose an edit, compile | What every agent app does first |

## 6. Approaches considered

| Approach | Gain | Cost |
|---|---|---|
| A. Cloud only, on GitHub's Windows runners | Clean machine every run; automatic | Can't use the user's real projects without uploading them; problems show only after mirroring |
| B. This laptop only, faking other setups | Everything stays private | Never a clean machine; Windows 11 Home has no Windows Sandbox or Hyper-V, so a clean machine means installing VirtualBox |
| **C. Hybrid (chosen by the user)** | Each check runs where it is reliable; documents never leave the laptop | Two places to maintain |

## 7. Design

### 7.1 Cloud checks (`mylatex-public`, GitHub Actions)

- **One wheel.** A build job makes the wheel once (as `release.yml` does now) and stores it as an artifact. Every test job installs that file; the publish job uploads that same file. What was tested is what ships.
- **One workflow file reused.** A checks workflow runs on push to `main` and on pull requests, and `release.yml` calls it and makes the publish job depend on it. A failed check means no upload; the existing rule stands that a bad version gets a new number.
- **Jobs.**
  - *Full suite:* one Windows job runs the backend suite including real-MiKTeX tests, the frontend unit tests, the browser journeys and the kill tests (section 7.2).
  - *Setup matrix:* one job per row combination that matters (shell × Python, plus the spaced MiKTeX path, the no-Perl case and the accented path). Each installs the wheel with pipx from that shell, starts `mylatex` headless, opens a sample project, builds it with pdfLaTeX, XeLaTeX and LuaLaTeX with BibTeX and Biber, checks a PDF appeared and the source folder is unchanged, and runs the MCP client check. The no-Perl job instead expects the app's Perl-missing message.
- **MiKTeX on the runner:** installed per-user each run, auto-install set to Never, packages the sample projects need installed up front. Whether to cache it is the builder's call.
- **Where the workflow lives:** written in the private repo under `.github/workflows/` and mirrored like any other file (the private repo has no remote, so the cloud checks first see a change when it is mirrored).

### 7.2 Browser tests: journeys, window sizes and kill tests

- **Tooling (my call):** Playwright for Python under pytest, beside `tests/backend/test_flow.py`, whose real-server helpers they reuse. Playwright drives the installed Microsoft Edge (`channel="msedge"`), so no browser download is needed here or on the runner. It is a test-only dependency, added to `docs/LICENCES.md`.
- **Own browser only.** Every test launches its own Edge instance with a temporary profile and kills only that instance's processes, never the user's Edge.
- **Journeys J1 to J6**, updated to today's app: output goes to the build folder in app data, not `Compiled PDFs`. J3 (installing a missing package) stays opt-in behind `--run-miktex-install` and runs only locally.
- **Window sizes (my calls):** the sizes are the window's inner size. Windows display scaling is emulated with Playwright's device scale factor, so 1024x768 at 150 % gives a viewport of about 683x512 CSS pixels; the app's own `ui.scale` is tested separately at its maximum (150). At each combination, open every menu and popover the interface has and assert each lies fully inside the window, and that no control is off-screen or clipped. A toolbar that wraps onto a second row passes: making the PDF toolbar fit on one row is a look-and-feel change outside Plan 6 (open audit item). The project list's 1 px overflow (open audit item) is fixed in Plan 6, since the check would otherwise fail.
- **Kill tests (my call: they use temporary projects, so they run in the cloud as well as locally).**
  - Kill the backend, the browser, or both, with a hard kill, while Playwright types at a steady rate and records when each character was typed.
  - Restart, let the interface restore, and compute the loss as the time between the last character typed and the last character that survived. The restored text must be exactly a prefix of what was typed.
  - **Limit (user decision 2026-12-11):** a test fails above 6 s and every run reports the measured figure. The goal stays "about 5 s" (workflow design 6.1); the extra second covers a draft send that was in flight when the kill landed, since the window sends at least every 5 s (`MAX_WAIT_MS` in `frontend/src/drafts/sender.ts`). The send interval is not changed.
  - Backend killed with the window alive: the red banner shows, **Copy unsaved text** returns everything typed, and closing asks for confirmation.
  - Every row of the restore table (workflow design 6.5) through the interface: unchanged file, draft equal to file, file changed elsewhere, file deleted, folder missing then Locate, damaged draft.

### 7.3 Local pre-release check (this laptop)

- **One command** (for example `python scripts/release_check.py`) that:
  1. builds the wheel and installs it, and the latest PyPI release, into throwaway pipx homes, separate from the user's installed MyLaTeX;
  2. runs the full suite, including real-MiKTeX tests and the opt-in Recycle Bin and OneDrive tests (the package-install test only with the user's approval each time, as today);
  3. runs the real-project check below;
  4. prints a short report: pass or fail per part, the measured typing loss, and time taken.
- **Real-project check.** A list of the user's project folders lives in a file outside the repository (my call: `release-check.json` in the app-data folder; the script explains how to create it when missing). For each project: hash every file in the original, copy it to a temporary folder, open and build the copy with the installed wheel through the same interface the user uses, hash the original again and require it unchanged.
  - **"Builds the same as the last release" (user decision 2026-12-11):** each copy is built twice, once with the latest release from PyPI and once with the new wheel, each in its own throwaway pipx home. The check passes when both builds succeed, or fail, the same way: same engine, same page count, same set of problems and warnings. Any difference is listed in the report. Because both builds use the same copy, edits to the real project between releases never cause a failure. The cost is about twice the build time.
- **Where it runs (my call):** in `mylatex-public`, at the commit about to be tagged, because releases are built from that repository and the private repo is mirrored into it by hand. The script lives in `scripts/` in both repositories like any other file.
- The local check is a required step in `docs/releasing.md`, before tagging.

## 8. Constraints

- The user's working agreements (project-status.md) apply: their go-ahead before implementation, commit and merge only when they say so, nothing installed into their MiKTeX without approval, their LaTeX folders untouched.
- Tests that need a short temp path keep it; the runner's default temp path must be checked against `path_too_long`.
- Compiles never run from Git Bash on this laptop (MiKTeX's per-user install misbehaves there). The Git Bash job in the cloud is the place that case is tested.
- Free GitHub-hosted runners for public repositories; no paid runners.

## 9. Left to the builder

- Exact job list and how the matrix is cut to keep the gate under roughly 30 minutes.
- How MiKTeX is installed on the runner, and whether it is cached.
- How headless start works (an existing flag, or one added for tests only).
- The sample projects used in the cloud (built from the existing fixtures).
- Splitting Plan 6 into sub-plans (for example 6a cloud checks, 6b browser and kill tests, 6c local check).

## 10. Assumptions to verify early

- [A] GitHub's Windows runners include Edge, Git Bash and Strawberry Perl.
- [A] MiKTeX's per-user install runs unattended on a runner in a reasonable time.
- [A] Playwright's `msedge` channel works with the installed Edge on this laptop and on the runner.
- [A] A test-only way exists to start `mylatex` without opening a window (the CLI opens Edge with `--app=` by default).
