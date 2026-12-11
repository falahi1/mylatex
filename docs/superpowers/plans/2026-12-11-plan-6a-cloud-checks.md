# Plan 6a: Cloud Checks Before Every Release — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean GitHub Windows machines install the exact wheel that will go to PyPI, prove it works across the setups in spec section 5 (except window sizes, which are Plan 6b), and block the upload when anything fails.

**Architecture:** A reusable workflow `checks.yml` builds the wheel once and uploads it as the artifact `wheel`. Smoke jobs install that file with pipx, in different shells and setups, and drive it with `scripts/ci/smoke.py`. The smoke script uses the MCP client the way an agent app does and checks the builds and the source folders. A full-suite job runs the backend and frontend tests from source. `release.yml` calls `checks.yml`, and its publish job uploads the same artifact only after every check passes.

**Tech Stack:** GitHub Actions (`windows-latest`, `ubuntu-latest`), a composite action for MiKTeX, Python 3.13 and 3.14, pipx, `mcp==2.3.0` and `httpx==0.28.1` (both already pinned in `pyproject.toml`), pytest.

**Spec:** `docs/superpowers/specs/2026-12-11-plan-6-release-checks-design.md` (approved 2026-12-11). Plan 6 is split into three plans: **6a cloud checks (this plan)**, **6b browser tests** (journeys J1–J6, window sizes, kill tests; adds a job to `checks.yml`), **6c local pre-release check** (real projects compared against the last release). Each is written after the previous one is merged.

## Global Constraints

- The wheel the publish job uploads is the artifact `wheel` built in the same workflow run. No job builds a second wheel for upload.
- A failed check means no upload. A bad version still gets a new number (`docs/releasing.md`, "If the workflow fails").
- Free GitHub-hosted runners only. The whole gate should finish in roughly 30 minutes wall time.
- MiKTeX on runners is installed per-user, unattended, with "install missing packages" set to Never (`[MPM]AutoInstall=0`), from a pinned installer version checked by SHA-256.
- Known timing-sensitive tests are made reliable or kept out of the gate, never retried blindly (spec section 4).
- **Pushing is the user's action.** Every push to `mylatex-public` (the branch `plan-6a-checks` while iterating, and later `main`) needs the user's go-ahead in chat. The implementer prepares the commit in `mylatex-public` and stops to ask. Commits reach `mylatex-public` by the replay in the memory note "Public snapshot and release flow": `git diff | git apply` and a new commit with the same message, under the public identity. Never `git am` or cherry-pick.
- Project rules: no change to this laptop's MiKTeX or its settings; real builds and pytest only from PowerShell, never Git Bash; tests never touch the user's own folders; commit and merge only when the user says so.
- `docs/superpowers` is public. Plans, ledgers and workflow files name no personal paths.

## Review Focus

1. **The Git Bash job doesn't actually put MSYS Perl first on PATH.** Then it would pass whatever the app does. Task 5 runs the gate against PyPI's 0.1.2 and expects the Git Bash job to fail and the others to pass.
2. **A path with a space and an accented letter** in the work folder and app data. Task 2's end-to-end test uses `Thèse 1` as a project folder name. Task 3's accented job sets app data under such a path, which forces the build folder onto the ProgramData fallback.
3. **A backend left running after a failed smoke run.** It would hold files and hang the job. Task 2 test `test_smoke_stops_the_backend_after_a_failure` asserts that the backend's process has exited.
4. **A published file that differs from the tested one.** Task 4 test `test_release_publishes_the_checked_wheel` asserts that `release.yml` has no build step, calls `checks.yml`, and downloads the artifact `wheel`.
5. **A manual run against a PyPI version (Task 5) that publishes something.** Publishing exists only in `release.yml`, behind `if: github.event_name == 'release'`. Task 4 asserts this.

---

### Task 1: Make the two unreliable tests reliable

**Files:**
- Modify: `tests/backend/test_logparser.py:268-271`
- Modify: `tests/backend/test_project_ops.py:76-81` and, if the cause is in app code, `backend/studio/projects/ops.py` (or wherever `rename_project` lives)
- Modify: `pyproject.toml` (a marker, only if quarantine is needed)

- [ ] **Step 1: Rewrite `test_parenthesis_heavy_log_is_linear` as a ratio test.** Time `parse_log` on the current input at size N and at size 2N. Take the minimum of 3 runs for each size, using `time.perf_counter`. Assert `t_2n / t_n < 3.0`: a linear parser gives about 2, a quadratic one about 4. Remove the absolute 10 s limit.
- [ ] **Step 2: Prove the new test still catches a quadratic parser.** Temporarily make the parenthesis scan quadratic, for example by rescanning the stack on each `(`. Run `.venv\Scripts\python -m pytest -q tests/backend/test_logparser.py::test_parenthesis_heavy_log_is_linear`. Expected: FAIL. Revert the change. Expected: PASS.
- [ ] **Step 3: Reproduce the `test_rename_case_only` flake.** Run it 100 times in PowerShell: `1..100 | % { .venv\Scripts\python -m pytest -q -p no:cacheprovider tests/backend/test_project_ops.py::test_rename_case_only }`. Record the failure count and the error.
- [ ] **Step 4: Fix it, or quarantine it.**
  - If the cause is in app code (for example a sharing violation on a case-only rename that isn't retried), fix it with a test that reproduces it.
  - If the cause is only the test environment, add the marker `unreliable: excluded from the cloud gate, see the Plan 6a ledger` to `pyproject.toml`, mark the test with it, and record the reason in the ledger.
  - Run the 100 runs again. Expected: 0 failures (fix) or the marker applied (quarantine).
- [ ] **Step 5: Commit.** `test: make the log-parser timing test and the case-only rename test reliable`.

### Task 2: The smoke script

**Files:**
- Create: `scripts/ci/smoke.py`
- Test: `tests/backend/test_smoke_script.py`

**Interfaces:**
- Produces, for Task 3: the command `python scripts/ci/smoke.py --work <folder> --expect-version <X.Y.Z> [--expect-no-perl]`. It exits 0 when every check passes and 1 otherwise, and prints one line per check (`ok  <check>` or `FAIL <check>: <detail>`).
- It must not import `studio`: it tests the installed app. Allowed imports: the standard library, `mcp` and `httpx`.
- Functions the tests use:
  - `make_projects(work: Path) -> list[Path]`
  - `snapshot(folder: Path) -> dict[str, str]` (relative path to SHA-256)
  - `data_dir() -> Path` (`%LOCALAPPDATA%\LocalLaTeXStudio`)
  - `main(argv: list[str]) -> int`

What `main` does, in order:
1. `mylatex --version` prints `mylatex <expected version>`. The command is found with `shutil.which("mylatex")`; if it is missing, fail with a clear message.
2. `make_projects(work)` creates one project per engine (`pdflatex`, `xelatex`, `lualatex`) and bibliography tool (`bibtex`, `biber`): six folders named `<engine> <tool>`, with a space in the name.
   - Each `main.tex` starts with `% !TEX program = <engine>`, holds the line `Hello from the smoke test.`, and cites one entry in `refs.bib`.
   - BibTeX projects use `\bibliographystyle{plain}` and `\bibliography{refs}`.
   - Biber projects use `biblatex` with `backend=biber`, `\addbibresource{refs.bib}` and `\printbibliography`.
   - With `--expect-no-perl`, it creates only `pdflatex bibtex`.
3. Start the backend the way an agent does: open an MCP session with `mylatex mcp` in `work` (not a project yet) and call `project_info`. Expected: an error, and `data_dir()\instance.json` now exists.
   - Every MCP session uses `StdioServerParameters(command=<which mylatex>, args=["mcp"], cwd=<folder>, env=dict(os.environ))`. The full environment is passed, as agent apps pass it; the SDK's default environment is a short allowlist.
4. Sign in with the token from `instance.json`, as `signed_in_client` does in `tests/backend/test_flow.py`. Then register each project with `POST /api/v1/projects/open {"path": <folder>}`, which is what the window does.
5. For each project: take a `snapshot`, then in an MCP session in that folder call:
   - `project_info`, `read_file main.tex`;
   - `propose_edit` (`Hello from the smoke test.` to `Hello again from the smoke test.`, reason `smoke test`);
   - `compile`, then `problems` and `build_log`.

   Pass when:
   - the compile reply starts with `Built`;
   - a new `main.pdf` exists under `data_dir()\builds` or `%PROGRAMDATA%\LocalLaTeXStudio\builds`, modified after the run started;
   - a new `snapshot` differs from the first only in `main.tex`, with no files added or removed.
6. With `--expect-no-perl`: pass when the compile reply does not start with `Built` and the compile reply or `problems` mentions `perl` (case-insensitive). If the app gives no such text, fix the bridge's compile reply in `backend/studio/mcp_bridge.py` so it names the missing Perl. Add a test for that in `tests/backend/test_mcp_bridge.py`.
7. In a `finally`: `POST /api/v1/app/quit` and wait up to 20 s for the backend's process (`pid` in `instance.json`) to exit. If it is still running, `taskkill /PID <pid> /T /F`.

- [ ] **Step 1: Write the unit tests.**
  - `test_make_projects_covers_every_engine_and_tool(tmp_path)`: six folders. Each `main.tex` holds its `% !TEX program` line, and the biblatex/biber or bibliographystyle/bibtex pair matches the folder name.
  - `test_make_projects_no_perl_makes_one(tmp_path)`.
  - `test_snapshot_detects_change_add_and_remove(tmp_path)`.
  - `test_smoke_does_not_import_studio()`: the script's source has no `import studio` or `from studio`.
- [ ] **Step 2: Run them.** `.venv\Scripts\python -m pytest -q tests/backend/test_smoke_script.py`. Expected: FAIL (no module).
- [ ] **Step 3: Implement `scripts/ci/smoke.py` as specified above.** Load it in tests with `importlib.util.spec_from_file_location`.
- [ ] **Step 4: Run the unit tests.** Expected: PASS.
- [ ] **Step 5: Write the end-to-end tests, marked `tex`.** Each runs the script as a subprocess, with the dev venv's `Scripts` folder first on PATH (so `mylatex` is the editable install), `LOCALAPPDATA` and `PROGRAMDATA` isolated by conftest, and `--work tmp_path / "Thèse 1"`.
  - `test_smoke_passes_against_the_dev_install`: exit 0, and every output line starts with `ok`.
  - `test_smoke_stops_the_backend_after_a_failure`: pass `--expect-version 0.0.0`. Expected: exit 1, and no `pythonw.exe` from the isolated app data still running. Check through the `pid` in `instance.json` with `tasklist`, as `_alive` does in `test_mcp_bridge.py`.
  - `test_smoke_no_perl_reports_perl`: PATH has no folder holding `perl.exe`. Build it from the current PATH: drop every folder containing `perl.exe` and keep the MiKTeX folder. Run with `--expect-no-perl`. Expected: exit 0.
- [ ] **Step 6: Run them.** `.venv\Scripts\python -m pytest -q tests/backend/test_smoke_script.py`. Expected: PASS (about 2–3 minutes, six real builds).
- [ ] **Step 7: Commit.** `test: smoke script that drives an installed MyLaTeX like an agent app`.

### Task 3: MiKTeX action and the checks workflow

**Files:**
- Create: `.github/actions/miktex/action.yml`
- Create: `.github/workflows/checks.yml`

**Interfaces:**
- Consumes: `scripts/ci/smoke.py` (Task 2).
- Produces, for Task 4: `checks.yml` callable with `workflow_call`. Its job `build` uploads the artifact `wheel`, holding exactly one `mylatex-*.whl`. Its `workflow_dispatch` input `pypi_version` (default empty) makes `build` download that version from PyPI instead of building.

**The MiKTeX action** (input `install-dir`, default empty, meaning the installer's per-user default):
- Download the pinned MiKTeX basic installer, check its SHA-256, and install unattended for the current user only (into `install-dir` when given).
- Add the `bin` folder to `GITHUB_PATH`.
- Run `initexmf --set-config-value=[MPM]AutoInstall=0` and update the package database.
- Install the packages the smoke projects and the test suite need: at least `latexmk`, `biber` and `biblatex`, plus whatever Step 5 finds missing.
  - Never install the package that `test_missing_package_named_with_no_dialog` relies on being absent.
- Print `latexmk -v`, `biber --version`, `perl -v` and `initexmf --report`.

**The jobs in `checks.yml`** (triggers: push to any branch, pull_request, `workflow_dispatch` with `pypi_version`, `workflow_call`; `fail-fast: false`):

| Job | Runner | Shell | Python | Setup |
|---|---|---|---|---|
| `build` | ubuntu-latest | bash | 3.13 | `npm ci --prefix frontend`, `python scripts/build_package.py`; or `pip download mylatex==<pypi_version> --no-deps -d dist` |
| `smoke-pwsh` | windows-latest | pwsh | 3.14 | default |
| `smoke-cmd` | windows-latest | cmd | 3.14 | default |
| `smoke-bash` | windows-latest | bash (Git Bash) | 3.14 | default; MSYS Perl stays first on PATH, as Git Bash leaves it |
| `smoke-py313` | windows-latest | pwsh | 3.13 | default, plus a second smoke step with every `perl.exe` folder removed from PATH and `--expect-no-perl` |
| `smoke-spaced-miktex` | windows-latest | pwsh | 3.14 | MiKTeX `install-dir` with a space, for example `$RUNNER_TEMP\Mi KTeX` |
| `smoke-accented` | windows-latest | pwsh | 3.14 | Before MiKTeX is installed, a step writes `LOCALAPPDATA=C:\MyLaTeX Tëst\AppData\Local` to `GITHUB_ENV`, so app data and builds take the ProgramData fallback. Work folder `C:\MyLaTeX Tëst\Projects` |
| `full-suite` | windows-latest | pwsh | 3.14 | Node 22; `python scripts/install_deps.py --dev`; `pip install -e . --no-deps`; `npm ci --prefix frontend`; `npm --prefix frontend run build`; `python -m pytest -q -m "not unreliable" --basetemp "$env:RUNNER_TEMP\pt"`; `npm --prefix frontend test -- --run` |

Each smoke job:
1. downloads `wheel`;
2. runs the MiKTeX action;
3. runs `python -m pip install pipx mcp==2.3.0 httpx==0.28.1`;
4. runs `pipx install --python <python> <the wheel>`;
5. runs `python scripts/ci/smoke.py --work "<work>\smoke projects" --expect-version <version from the wheel's file name>` in the job's shell.

A step's `shell` can't come from the matrix reliably, so use one step per shell with `if:`. The default work folder is `$RUNNER_TEMP`.

- [ ] **Step 1: Write the action and the workflow as specified.** Commit in the private worktree: `ci: checks workflow with smoke jobs and the full suite on Windows`.
- [ ] **Step 2: Replay to `mylatex-public` on branch `plan-6a-checks`, then stop and ask the user to approve the push.**
- [ ] **Step 3: After the user pushes, read the run.**
  - Expected: `build` and all six smoke jobs pass.
  - The `full-suite` failures are the input to Step 5.
  - Record each job's time, and the MiKTeX install time, in the ledger.
- [ ] **Step 4: Fix failures in smoke jobs.** A failure that shows a real app bug on a setup gets a fix and a regression test in the private repo, as for 0.1.3. A failure in the workflow itself gets a workflow fix. Each round: commit, replay, ask the user to push, read the run.
- [ ] **Step 5: Get `full-suite` to pass.**
  - Add missing MiKTeX packages to the action.
  - A test that assumes this laptop (for example a path under `C:\Users\<name>`) gets fixed to use `tmp_path`.
  - If the job runs well over 30 minutes, split the backend run into two jobs, `-m tex` and `-m "not tex"`.
  - Add a MiKTeX cache keyed on the installer version only if the install takes over 8 minutes.
- [ ] **Step 6: Verify.** One run on `plan-6a-checks` with every job green. Write the run's URL and total time in the ledger.

### Task 4: Gate the release on the checks

**Files:**
- Modify: `.github/workflows/release.yml`
- Modify: `tests/backend/test_wrappers.py:71-87` (`test_release_workflow_uses_trusted_publishing`)
- Modify: `docs/releasing.md`

**Interfaces:**
- Consumes: `checks.yml` and its artifact `wheel` (Task 3).

- [ ] **Step 1: Write the failing tests in `tests/backend/test_wrappers.py`.** PyYAML is not a dependency, so they check text, as the existing test does.
  - `test_release_publishes_the_checked_wheel`:
    - `release.yml` has a job using `./.github/workflows/checks.yml`.
    - The publish job has `needs:` naming that job.
    - It uses `actions/download-artifact` with `name: wheel` and `path: dist/`.
    - It contains none of `npm ci`, `build_package.py` or `setup-node`.
  - `test_publish_runs_only_for_a_release_event`: the publish job holds `if: github.event_name == 'release'`.
  - Keep from the existing test: `on: release: types: [published]`, `id-token: write`, `contents: read`, `environment: pypi`, `pypa/gh-action-pypi-publish@release/v1`, `packages-dir: dist/`, and no `password` or `secrets.`. Drop the build-order assertions, which now belong to `checks.yml`.
  - `test_checks_workflow_builds_one_wheel`: `checks.yml` uploads an artifact named `wheel`, and only its `build` job runs `build_package.py`.
- [ ] **Step 2: Run them.** `.venv\Scripts\python -m pytest -q tests/backend/test_wrappers.py`. Expected: the new tests FAIL.
- [ ] **Step 3: Rewrite `release.yml`.**
  - Job `checks: uses: ./.github/workflows/checks.yml`.
  - Job `publish` with `needs: checks`, `if: github.event_name == 'release'`, `runs-on: ubuntu-latest`, `environment: pypi` and the same permissions. It downloads the artifact `wheel` into `dist/`, then runs the PyPI publish action.
  - Add `workflow_dispatch` so the chain can be tried without a release; the `if` keeps publish from running then.
- [ ] **Step 4: Run the tests again.** Expected: PASS.
- [ ] **Step 5: Update `docs/releasing.md`.**
  - Step 2 of "Each release": the cloud checks must be green on the commit being released (link to the Actions tab).
  - Step 4: publishing the release runs the checks again, and the upload happens only if they pass, which takes about 30 minutes.
  - "If the workflow fails": a failed check uploads nothing. Fix it, then publish a new release for a new tag; or, if no upload happened, delete the release and tag and publish them again on the fixed commit.
- [ ] **Step 6: Commit, replay to `plan-6a-checks` and ask the user to push.** Then the user runs `release.yml` by hand from the Actions tab (`workflow_dispatch`). Expected: `checks` passes and `publish` is skipped.
- [ ] **Step 7: Commit message:** `ci: publish only the wheel that passed the checks`.

### Task 5: Prove the gate catches a known bug, and record it

**Files:**
- Create: `docs/superpowers/plans/2026-12-11-plan-6a-ledger.md`
- Modify: `docs/superpowers/project-status.md`

- [ ] **Step 1: Ask the user to run `checks.yml` from the Actions tab on `plan-6a-checks` with `pypi_version` = `0.1.2`.** That release has the Git Bash Perl bug that 0.1.3 fixed.
  - Expected: `smoke-bash` FAILS, with a compile that wrote no log. Every other smoke job passes. `full-suite` runs from source and is not affected.
  - If `smoke-bash` passes, the Git Bash job doesn't reproduce the setup. Find out why (for example, MSYS Perl isn't first on PATH in the step's shell), fix the job and run again.
- [ ] **Step 2: Write the ledger.**
  - The runner facts found: whether Edge, Git Bash's Perl and Strawberry Perl are present, the MiKTeX installer version and install time, the job times.
  - The outcome of Task 1 (fixed or quarantined, and why).
  - The URLs of the green run and of the 0.1.2 run.
  - Any app bugs found and fixed.
- [ ] **Step 3: Bring `project-status.md` up to date.**
  - Plan 5c and the releases 0.1.0–0.1.3, with the public repo, PyPI, the MCP Registry and `use_project`.
  - Plan 6a with its ledger.
  - Plan 6 split into 6a, 6b and 6c.
  - Change the "Last updated" date.
- [ ] **Step 4: Commit.** `docs: Plan 6a ledger and project status`.
- [ ] **Step 5: Hand back to the user** for the merge to `main` in both repositories and the push of `main` to `mylatex-public`.
