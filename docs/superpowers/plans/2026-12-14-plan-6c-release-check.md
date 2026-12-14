# Plan 6c: Local Pre-release Check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One command, `.venv\Scripts\python scripts\release_check.py`, that runs on the maintainer's laptop before tagging a release: the full suite against this laptop's MiKTeX plus the opt-in tests, with a short report.

**Architecture:** A single standard-library Python script in `scripts/`. It checks preconditions, compares its commit's tree with `mylatex-public`'s HEAD, then runs five parts as child processes (interface build, frontend tests, backend tests, browser tests, OneDrive test), copying their output to the console and to a log folder in the temp folder, reads each test part's JUnit XML, and prints one report.

**Tech Stack:** Python 3.14 standard library (`subprocess`, `xml.etree.ElementTree`, `tomllib`, `importlib.metadata`, `dataclasses`), pytest, Vitest 5.1, npm, git.

**Spec:** `docs/superpowers/specs/2026-12-11-plan-6-release-checks-design.md`, section 7.3 as revised 2026-12-14 (option C: no real-project check, no pipx installs). Read it before starting.

## Global Constraints

- Run pytest and anything that builds **only from PowerShell, never Git Bash.** The Bash tool is Git Bash: use the PowerShell tool for every pytest, npm and script run.
- Never change MiKTeX or its settings. The script only *reads* the auto-install setting (`studio.tex.env.auto_install_setting`, which runs `initexmf` with `--disable-installer`).
- Never touch the user's real LaTeX folders. The script opens no project of the user's.
- Package-install tests run only when `--run-miktex-install` is passed for that run. Never pass it yourself; only the user does, in their own run.
- The Recycle Bin and OneDrive tests leave items in the user's real Recycle Bin and touch their real OneDrive. **Do not run the script's backend or OneDrive parts, or `--run-recycle-bin` / `--run-onedrive`, during implementation.** The first real run is the user's, with the controller, before merging. Unit tests use fake child commands.
- Commit only on the plan's branch; merging and every push are the user's. The worktree cannot write to `mylatex-public`: write a replay `.cmd` (as in Plan 6b: `git diff --binary` per private commit, `git apply --index`, a commit with the same message under the public identity; never `git am` or cherry-pick) and stop.
- `docs/superpowers` is public: no personal paths, names or emails in anything written there.
- Work in a worktree on branch `plan-6c-release-check`. Use the main repository's `.venv` from the worktree root (`pythonpath = backend` makes the worktree's code win). Run `npm ci --prefix frontend` once in the worktree before anything that needs the frontend.
- Fast set: `<main repo>\.venv\Scripts\python -m pytest -q -m "not tex and not browser"`. Baseline at the start of Plan 6c: 1706 passed (Plan 6b's figure); record the real baseline in the ledger.
- No new dependencies. Match the style of `scripts/ci/smoke.py` (short docstring header, sections marked with `# ----`, plain messages).

## Review Focus

1. **A test run that writes no JUnit file** (collection error, crash, pytest killed): the part is FAIL with the note "no results file", and the script carries on to the next part. Test in Task 2.
2. **A part where nothing ran** (OneDrive not running, so its only test skips; pytest exit code 5, no tests collected): SKIP, not PASS or FAIL, and the run's exit code stays 0. Test in Task 2.
3. **Ctrl+C during a long part:** the running child's process tree is killed, the report printed so far shows that part as FAIL "interrupted", later parts are not started, exit code 130. Test in Task 2.
4. **Child output not valid in the console's code page** (Vitest's ✓ and ×, a test name with 日本): decoded as UTF-8 with `errors="replace"`, and `sys.stdout` reconfigured to UTF-8 as `smoke.py` does; the script never crashes on output. Test in Task 2.
5. **`mylatex-public` missing, not a git repository, or at a different tree:** the tree part is FAIL with a plain message naming which, and every other part still runs. Test in Task 1.

---

## File structure

- Create `scripts/release_check.py`: the whole check (preconditions, tree comparison, parts, report, `main`).
- Create `tests/backend/test_release_check.py`: unit tests, loading the script with `importlib.util.spec_from_file_location` as `tests/backend/test_smoke_script.py` does. Fast set; no MiKTeX, no browser, no real git calls except on a throwaway repository made in `tmp_path`.
- Modify `docs/releasing.md`: the required step.
- Create `docs/superpowers/plans/2026-12-14-plan-6c-ledger.md`; modify `docs/superpowers/project-status.md`.

### Task 1: Preconditions and the tree comparison

**Files:**
- Create: `scripts/release_check.py`
- Test: `tests/backend/test_release_check.py`

**Interfaces:**
- Produces (in `scripts/release_check.py`):
  - `REPO: Path` (the script's repository root, `Path(__file__).resolve().parents[1]`); `DEFAULT_PUBLIC = REPO.parent / "mylatex-public"`.
  - `@dataclass class Outcome: name: str; status: str; seconds: float; counts: str = ""; failed: list[str] = field(default_factory=list); note: str = ""` with `status` one of `"PASS"`, `"FAIL"`, `"SKIP"`.
  - `refusals(env: Mapping[str, str], porcelain: str, installed_version: str | None, project_version: str, auto_install: str) -> list[str]`: the reasons not to start, empty when it may start.
  - `git_tree(repo: Path) -> str | None`: `git -C <repo> rev-parse HEAD^{tree}`, `None` on any failure (missing folder, not a repository, git missing, non-zero exit).
  - `compare_trees(private_tree: str | None, public_dir: Path, public_tree: str | None) -> Outcome`: the part named `"same tree as public"`.

- [ ] **Step 1: Write the failing tests**

```python
def test_refuses_git_bash():
    r = rc.refusals({"MSYSTEM": "MINGW64"}, "", "0.1.4", "0.1.4", "never")
    assert len(r) == 1 and "PowerShell" in r[0]

def test_refuses_uncommitted_changes():
    r = rc.refusals({}, " M backend/studio/cli.py\n?? scratch.txt\n", "0.1.4", "0.1.4", "never")
    assert len(r) == 1 and "uncommitted" in r[0] and "scratch.txt" in r[0]

def test_refuses_stale_installed_version():
    r = rc.refusals({}, "", "0.1.3", "0.1.4", "never")
    assert len(r) == 1 and "pip install -e . --no-deps" in r[0]

@pytest.mark.parametrize("setting", ["ask", "always", "unknown"])
def test_refuses_auto_install_other_than_never(setting):
    r = rc.refusals({}, "", "0.1.4", "0.1.4", setting)
    assert len(r) == 1 and setting in r[0] and "Never" in r[0] and "never changes" in r[0]

def test_all_refusals_are_listed_together():
    assert len(rc.refusals({"MSYSTEM": "MSYS"}, "?? x\n", None, "0.1.4", "ask")) == 4

def test_no_refusal_when_all_is_well():
    assert rc.refusals({}, "", "0.1.4", "0.1.4", "never") == []

def test_git_tree_of_a_real_repo_and_of_a_plain_folder(tmp_path):
    # make a one-commit repository in tmp_path/repo with subprocess git (identity passed with -c)
    ...
    assert re.fullmatch(r"[0-9a-f]{40}", rc.git_tree(repo))
    assert rc.git_tree(tmp_path / "plain") is None
    assert rc.git_tree(tmp_path / "missing") is None

def test_compare_trees_same():
    o = rc.compare_trees("a" * 40, Path("pub"), "a" * 40)
    assert o.status == "PASS" and o.name == "same tree as public"

def test_compare_trees_different_names_both():
    o = rc.compare_trees("a" * 40, Path("pub"), "b" * 40)
    assert o.status == "FAIL" and "a" * 12 in o.note and "b" * 12 in o.note

def test_compare_trees_public_unreadable():
    o = rc.compare_trees("a" * 40, Path("pub"), None)
    assert o.status == "FAIL" and "pub" in o.note and "--public" in o.note
```

- [ ] **Step 2: Run them (PowerShell) and see them fail**

Run: `<venv>\Scripts\python -m pytest -q tests/backend/test_release_check.py`
Expected: FAIL (the script does not exist).

- [ ] **Step 3: Implement** `Outcome`, `refusals`, `git_tree` and `compare_trees`. Messages (exact wording is the implementer's, but each must name the fix):
  - Git Bash (`MSYSTEM` set): run it from PowerShell; builds misbehave under Git Bash on this laptop.
  - Uncommitted changes: list up to 10 porcelain lines; commit or stash them, so the report describes a commit.
  - `installed_version != project_version` (including `None`): the virtual environment's MyLaTeX is `<installed>` but `pyproject.toml` says `<project>`; run `.venv\Scripts\python -m pip install -e . --no-deps`.
  - Auto-install not `"never"`: MiKTeX's "Install missing packages on-the-fly" is `<value>`; set it to Never in MiKTeX Console; this script never changes it.
  - Tree differs: both trees, first 12 characters; mirror this commit to `mylatex-public` first. Unreadable: the folder, and that `--public <folder>` names another.
  - `git_tree` runs git with a 30 s timeout and `capture_output=True`.

- [ ] **Step 4: Run the tests** (as Step 2). Expected: all pass.

- [ ] **Step 5: Commit** `feat: release check preconditions and the tree comparison`.

### Task 2: Parts, results and the report

**Files:**
- Modify: `scripts/release_check.py`
- Test: `tests/backend/test_release_check.py`

**Interfaces:**
- Consumes: `Outcome` (Task 1).
- Produces:
  - `@dataclass class Part: name: str; command: list[str]; junit: Path | None`.
  - `build_parts(python: str, npm: str, logdir: Path, miktex_install: bool) -> list[Part]`, in this order, with these exact names and commands (`cwd` is `REPO` for all):

    | name | command |
    |---|---|
    | `interface build` | `[npm, "--prefix", "frontend", "run", "build"]` |
    | `frontend tests` | `[npm, "--prefix", "frontend", "test", "--", "--run", "--reporter=default", "--reporter=junit", f"--outputFile.junit={logdir/'frontend.xml'}"]` |
    | `backend tests` | `[python, "-m", "pytest", "-q", "-m", "not browser and not onedrive", "--run-recycle-bin", f"--junitxml={logdir/'backend.xml'}"]` |
    | `browser tests` | `[python, "-m", "pytest", "-q", "-m", "browser", f"--junitxml={logdir/'browser.xml'}"]` |
    | `OneDrive test` | `[python, "-m", "pytest", "-q", "-m", "onedrive", "--run-onedrive", f"--junitxml={logdir/'onedrive.xml'}"]` |

    With `miktex_install`, `"--run-miktex-install"` is appended to the backend and browser commands (J3 is a browser test). `junit` is `None` for the interface build.
  - `@dataclass class JunitResult: tests: int; failures: int; errors: int; skipped: int; failed: list[str]`.
  - `read_junit(path: Path) -> JunitResult | None`: sums every `<testsuite>` (root `<testsuites>` or a single `<testsuite>`); `failed` holds `classname::name` of each `<testcase>` with a `<failure>` or `<error>` child; `None` when the file is missing or not valid XML.
  - `judge(part: Part, exit_code: int, seconds: float, result: JunitResult | None) -> Outcome`: the rules below.
  - `run_part(part: Part, log_file: Path, popen=subprocess.Popen) -> tuple[Outcome, str]`: runs the command, copies each output line to the console and to `log_file` (UTF-8), returns the outcome and the whole output. stderr is merged into stdout.
  - `typing_loss(output: str) -> str | None`: the last line starting `Typing lost when killed:`.
  - `format_report(header: list[str], outcomes: list[Outcome], typing: str | None, miktex_install: bool, total_s: float, logdir: Path) -> str`.

**The rules in `judge`:**
- `junit is None`: PASS on exit code 0, else FAIL with `exit code N`.
- `result is None`: FAIL, note `no results file`.
- Exit code 5, or `tests == skipped`: SKIP; for a single skipped test the note is that test's skip message when the XML has one.
- Exit code 0 and no failures or errors: PASS. Anything else: FAIL, with `failed` from the result (and `exit code N` as the note if the result lists no failure).
- `counts` reads like `1702 passed, 1 failed, 3 skipped` (passed = tests − failures − errors − skipped; errors count as failed).

**The report** (layout fixed; widths the implementer's):

```
MyLaTeX release check 0.1.4
Commit b71a450  tree 59a42cfd7b08  public tree 59a42cfd7b08
PASS  same tree as public                          0 s
PASS  interface build                             41 s
PASS  frontend tests    429 passed               152 s
FAIL  backend tests     1702 passed, 1 failed    1090 s
        tests.backend.test_x::test_y
PASS  browser tests     25 passed                600 s
SKIP  OneDrive test     1 skipped                  5 s   OneDrive isn't running
Typing lost when killed: browser 4.8 s, both 4.8 s, backend 0.0 s (limit 6.0 s)
Package-install tests: not run (add --run-miktex-install to include them)
Total 31 min 8 s. Result: FAIL
Full output: <logdir>
```

When the browser part ran but printed no typing-loss line the line reads `Typing lost when killed: not measured`; when it did not run the line is left out. With `miktex_install` the package line reads `Package-install tests: included`. `Result:` is `PASS` when no outcome is FAIL.

- [ ] **Step 1: Write the failing tests**
  - `test_build_parts_commands`: the five names in order; the backend command contains `-m`, `not browser and not onedrive`, `--run-recycle-bin` and not `--run-miktex-install`; the browser command has `-m browser`; the OneDrive command has `--run-onedrive`; with `miktex_install=True` exactly the backend and browser commands gain `--run-miktex-install`.
  - `test_read_junit_pytest_and_vitest_shapes`: a pytest-style file (`<testsuites><testsuite tests="3" failures="1" errors="0" skipped="1">` with a failing `<testcase classname="tests.backend.test_a" name="test_b">`) gives `JunitResult(3, 1, 0, 1, ["tests.backend.test_a::test_b"])`; a Vitest-style file with two `<testsuite>` elements is summed.
  - `test_read_junit_missing_or_broken(tmp_path)`: missing file and `"<testsuites"` both give `None`.
  - `test_judge_no_results_file` (Review Focus 1): `judge(part_with_junit, 1, 3.0, None)` is FAIL, note `no results file`.
  - `test_judge_all_skipped_and_exit_5` (Review Focus 2): `JunitResult(1, 0, 0, 1, [])` with exit 0 is SKIP; exit code 5 with `JunitResult(0, 0, 0, 0, [])` is SKIP.
  - `test_judge_pass_and_fail`: exit 0 with no failures is PASS and `counts == "3 passed"`; exit 1 with one failure is FAIL with that test in `failed`; exit 1 with `JunitResult(3, 0, 0, 0, [])` is FAIL with note `exit code 1`.
  - `test_run_part_tees_and_decodes(tmp_path, capsys)` (Review Focus 4): the part's command is `[sys.executable, "-c", <prints "ok ✓ 日本" as UTF-8 bytes to stdout.buffer, then a cp1252-invalid byte b"\x81", exits 0>]`; the log file and the returned output contain `ok ✓ 日本`, the captured console output contains it, and nothing raises.
  - `test_run_part_interrupted(tmp_path)` (Review Focus 3): a fake `popen` whose `stdout` iteration raises `KeyboardInterrupt`; `run_part` kills the child tree (assert the fake recorded a `taskkill /T /F /PID <pid>` call through an injectable `kill_tree`), and re-raises `Interrupted(outcome)` where `outcome.status == "FAIL"` and `outcome.note == "interrupted"`. Define `class Interrupted(Exception)` carrying `.outcome`.
  - `test_typing_loss_line`: picks the last matching line; `None` without one.
  - `test_report_layout`: `format_report` with the outcomes in the example above contains each of its lines' key text (`FAIL  backend tests`, the failed test name indented, `SKIP  OneDrive test`, the typing line, the package line, `Result: FAIL`, the log folder); with every outcome PASS or SKIP it says `Result: PASS`; with the browser outcome absent there is no typing line; with it present and `typing=None` the line says `not measured`.

- [ ] **Step 2: Run them and see them fail** (PowerShell, as in Task 1).

- [ ] **Step 3: Implement** the interfaces above. `run_part` uses `popen(command, cwd=REPO, stdout=PIPE, stderr=STDOUT)` in binary mode and decodes each line with `errors="replace"`; `kill_tree(pid)` runs `taskkill /PID <pid> /T /F` with a 15 s timeout (signature `run_part(part, log_file, popen=subprocess.Popen, kill_tree=_kill_tree)`).

- [ ] **Step 4: Run the tests.** Expected: all pass.

- [ ] **Step 5: Commit** `feat: release check parts and report`.

### Task 3: `main`, and the release steps

**Files:**
- Modify: `scripts/release_check.py`, `docs/releasing.md`
- Test: `tests/backend/test_release_check.py`

**Interfaces:**
- Consumes: everything from Tasks 1 and 2.
- Produces: `main(argv: list[str], *, gather=_gather, run=run_part) -> int` and `parse_args(argv) -> argparse.Namespace` with `--public PATH` (default `DEFAULT_PUBLIC`) and `--run-miktex-install`. `_gather()` returns the real inputs of `refusals` (`os.environ`, `git status --porcelain`, `importlib.metadata.version("mylatex")` or `None`, `pyproject.toml`'s version via `tomllib`, and `auto_install_setting()` imported from `studio.tex.env` after putting `REPO / "backend"` first on `sys.path`) plus `npm = shutil.which("npm")`.

**What `main` does:**
1. `sys.stdout.reconfigure(encoding="utf-8", errors="replace")`.
2. Refusals: print each and return 2. `npm` missing is also a refusal (install Node.js and run `npm ci --prefix frontend`).
3. Make `logdir = Path(tempfile.gettempdir()) / f"mylatex-release-check-{YYYYmmdd-HHMMSS}"`. It is kept after the run.
4. Print the header lines (version, commit short hash, both trees), then `compare_trees`.
5. Run the parts in order. If `interface build` failed, the browser part is not run and is reported SKIP with note `the interface build failed`. On `Interrupted`: add its outcome, print the report, return 130.
6. Print `format_report(...)` (typing line from the browser part's output); return 1 if any outcome is FAIL, else 0.

- [ ] **Step 1: Write the failing tests** (fake `gather` and a fake `run` that records part names and returns chosen outcomes; no real child runs):
  - `test_main_refuses_with_exit_2(capsys)`: a gather with `MSYSTEM` set returns 2, prints the PowerShell message, and `run` was never called.
  - `test_main_runs_all_parts_in_order`: all PASS gives exit 0 and the five part names in order.
  - `test_main_failed_interface_build_skips_browser`: `run` returns FAIL for `interface build`; `browser tests` is never run, the report has `SKIP  browser tests` with `the interface build failed`, exit 1.
  - `test_main_skip_is_not_failure`: OneDrive SKIP, all else PASS, gives exit 0.
  - `test_main_interrupted_prints_report_and_returns_130(capsys)`: `run` raises `Interrupted` during `backend tests`; later parts are not run, output contains `FAIL  backend tests` and `interrupted`, exit 130.
  - `test_main_passes_miktex_install_on`: with `--run-miktex-install` the backend and browser parts given to `run` carry the flag, and the report says `Package-install tests: included`.

- [ ] **Step 2: Run them and see them fail.**

- [ ] **Step 3: Implement** `parse_args`, `_gather` and `main`, and `if __name__ == "__main__": sys.exit(main(sys.argv[1:]))`.

- [ ] **Step 4: Run the tests**, then the fast set. Expected: all pass; fast set = baseline + the new tests.

- [ ] **Step 5: Smoke the real refusals without running any part.** In PowerShell, from the worktree with one untracked scratch file present: `<venv>\Scripts\python scripts\release_check.py`. Expected: exit 2 and the uncommitted-changes message naming that file (reading the auto-install setting is allowed: it only reads). Delete the file. Never run the script with a clean tree: that starts the real parts, which only the user's run may do.

- [ ] **Step 6: `docs/releasing.md`.** Replace steps 2 and 3 of "Each release" with these four steps and renumber the rest:

  > 2. Run the tests, then commit the bump in the private repository and mirror it to `mylatex-public`. The two trees must be identical.
  > 3. Push `main` first and let its checks finish, so the cached MiKTeX is warm: GitHub lets a release tag use caches made on `main`. A cold cache still works but downloads packages, and MiKTeX's downloader can stall. The cloud checks must be green on the commit you release: see the Checks runs at https://github.com/falahi1/mylatex/actions .
  > 4. **Run the local check (required).** In PowerShell, in the private repository at the commit you mirrored: `.venv\Scripts\python scripts\release_check.py`. It takes about 35 to 40 minutes and runs the full suite against this computer's MiKTeX, the real Recycle Bin test and the real OneDrive test; add `--run-miktex-install` only if you approve installing a real package into MiKTeX for this run. Tag only when it prints `Result: PASS` and its tree equals the public tree. It refuses to start from Git Bash, with uncommitted changes, or when MiKTeX's auto-install isn't Never.
  > 5. Tag the commit in `mylatex-public`, for example `git tag v0.1.0` and `git push origin v0.1.0`.

- [ ] **Step 7: Commit** `feat: release_check.py runs the local pre-release check; releasing.md requires it`.

### Task 4: Ledger, status and the public replay

**Files:**
- Create: `docs/superpowers/plans/2026-12-14-plan-6c-ledger.md`
- Modify: `docs/superpowers/project-status.md`
- Create (git-ignored, for the user): `.superpowers\sdd\replay-plan-6c.cmd`

- [ ] **Step 1: Ledger** in the shape of the Plan 6b ledger: what was built, the fast-set baseline and final count, rulings made during the work, deferred findings. Leave a "First real run" section to fill after the user's run.
- [ ] **Step 2: Project status:** the Plan 6c row ("built on branch `plan-6c-release-check`, awaiting the user's full run"), and in "Running the code" one line on the release check.
- [ ] **Step 3: Commit** `docs: Plan 6c ledger and project status`.
- [ ] **Step 4: Replay script** for public branch `plan-6c-release-check` (every commit of this plan, Plan 6b's method). It creates the branch in `mylatex-public` and checks it out, so the public HEAD tree equals the worktree's for the user's run. Stop and hand back to the user: they run the replay, then the full check with the controller. No push is needed for the local run.

## After the plan (the user and the controller, not a subagent)

1. Final whole-branch review.
2. The user's full run in PowerShell from the worktree, with the public branch checked out: `<main repo>\.venv\Scripts\python scripts\release_check.py --public <the mylatex-public folder>` (from a worktree the default sibling folder is wrong; the user decides on `--run-miktex-install`). Fix what it finds; record the report (no personal paths) in the ledger.
3. Merge on the user's word. At merge time the user pushes only `main`.
