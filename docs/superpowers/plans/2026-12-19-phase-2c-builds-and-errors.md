# Phase 2c: Builds and errors Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Several main files per project, each with named build profiles picked in one click and built into their own folders; a one-click engine switch when `fontspec` fails under pdfLaTeX; plain-language explanations for 20 common errors; unused project files marked in the file tree.

**Architecture:** A new migration adds `build_profiles`, profile columns on `builds` and a `build_inputs` table; `root_files` rows become exactly the main files. A build resolves its profile into a JSON snapshot at request time and runs from the snapshot, in a per-profile output folder, with an optional job name. Problems are explained at read time from a backend catalogue. Each successful build saves its project-relative inputs from the `.fls`; a route returns the files no main file uses.

**Tech Stack:** Python 3.14, FastAPI, SQLite, pytest (backend); React, TypeScript, Zustand, Vitest with jsdom (frontend); Playwright with real Edge (journeys).

**Spec:** `docs/superpowers/specs/2026-12-19-phase-2c-builds-and-errors-design.md`. Read it whole before starting; section numbers below refer to it.

## Global Constraints

- Tests use throwaway projects under pytest's temp folder, never the user's LaTeX folders. Nothing is installed into MiKTeX and MiKTeX settings are never changed; every TeX tool runs with its installer-off flag.
- Run Python tests and compiles from PowerShell, never Git Bash: `.venv\Scripts\python -m pytest -q <test path>`. Frontend: `npm --prefix frontend test -- --run <file>`; build: `npm --prefix frontend run build`.
- No filesystem path beyond project-relative paths (with `/`) and file names reaches the browser.
- Committed files contain no Windows user name or real user path (the repository is mirrored publicly).
- Explanation texts: the app's own words (section 5.5), never copied or paraphrased from Overleaf, LaTeX Workshop, TeXstudio or any other source. Use exactly the texts in Task 6.
- Copy, exactly:
  - Empty PDF pane after a switch: "Compile {main file name} to see it." and, when the main file has more than one profile, "Compile {main file name} ({profile name}) to see it."
  - fontspec notice: "The {profile name} profile now uses {XeLaTeX|LuaLaTeX}." with an **Undo** button.
  - Refused shell flag: "Shell commands are set by the project's trust level."
  - Problem action for minted: **Allow shell commands for this project**.
  - Unused mark tooltip: "No main file uses this file (last builds: {name} {HH:MM}, …)"; estimated: "estimated: {name} has not been built yet".
  - Menu section: "Other documents found".
- Profile bounds: name 1 to 40 characters, unique per main file ignoring case; job name at most 64 characters, the `unsupported_root_name` rules, no `/` or `\`, unique per main file ignoring case; timeout 10 to 3600 s and memory 1024 to 65536 MB or empty (inherit); at most 16 extra arguments.
- Commit after each task with the message given; end every commit message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **A profile edited while its build is queued or running**: the build uses the snapshot taken at request time; the edit applies to the next build. Test in Task 3.
2. **The selected profile deleted in another window** (or its main file removed) while this window still shows it: Compile falls back to the main file's remaining last profile, or, with no main file, the existing "no root file" error; never a 500. Test in Task 3 (backend) and Task 7 (menu refresh on `projects.changed`).
3. **A main file renamed or moved into another folder in the app**: its profiles, selection and build history stay; its new output folder is used next build; dependency marks recompute. Test in Task 1.
4. **A job name equal to another main file's stem in the same folder** (`slides.tex` with job `main`, beside `main.tex`): both would write `main.pdf` into one folder. They don't, because each profile has its own folder; the test proves the two PDFs differ. Test in Task 3.
5. **An `.fls` with paths through the build link, an 8.3 name, or a non-ANSI project folder**: inputs map back to the right project files, so nothing used is marked unused. Test in Task 5.

---

### Task 1: Migration, main files and profile storage

**Files:**
- Create: `backend/studio/db/migrations/0004_profiles.sql`
- Create: `backend/studio/projects/profiles.py`
- Modify: `backend/studio/projects/registry.py` (`_register`, `relink_project`, `update_project`)
- Modify: `backend/studio/api/routes_files.py` (`rename`: follow main files)
- Test: `tests/backend/test_db.py`, `tests/backend/test_profiles.py` (new), `tests/backend/test_registry.py`, `tests/backend/test_routes_files.py`

**Interfaces:**
- Produces, in `backend/studio/projects/profiles.py`:
  - `@dataclass(frozen=True) class Profile: id: str; root_id: str; name: str; engine: Literal["auto","pdflatex","xelatex","lualatex"]; bib_mode: Literal["auto","bibtex","biber","none"]; extra_args: tuple[str, ...]; job_name: str | None; timeout_s: int | None; memory_mb: int | None`
  - `@dataclass(frozen=True) class MainFile: id: str; rel_path: str; detected: str; last_profile_id: str | None; profiles: tuple[Profile, ...]`
  - `list_main_files(conn, project_id: str) -> list[MainFile]` (ordered by `rel_path`, profiles by `created_at`)
  - `add_main_file(conn, project_id: str, rel_path: str, detected: Literal["auto","manual"] = "manual") -> MainFile` (idempotent: an existing row is returned; a new one gets a Default profile set as last used)
  - `remove_main_file(conn, project_id: str, root_id: str) -> None`
  - `create_profile(conn, root_id: str, **fields) -> Profile`, `update_profile(conn, profile_id: str, **fields) -> Profile`, `duplicate_profile(conn, profile_id: str) -> Profile` (name "{name} copy", then "{name} copy 2", …), `delete_profile(conn, profile_id: str) -> None` (raises `InvalidRequest` for a main file's last profile), `get_profile(conn, profile_id) -> Profile` (raises `NotFound`)
  - `select_profile(conn, project_id: str, profile_id: str) -> None`: sets `projects.default_root_id` to the profile's main file and that row's `profile_id` to it.
  - `follow_rename(conn, project_id: str, src: str, dst: str) -> None`: rewrites `root_files.rel_path` for `src` itself and for every row under `src/` when `src` is a folder.
  - Field validation (name, job name, timeout, memory) raises `InvalidSetting` with `{"field": name}`; extra arguments are validated by Task 2's `check_extra_args`, called here with the project's trust.

- [ ] **Step 1: Write the failing tests**

`test_db.py`:
```python
def test_0004_migrates_a_0_2_0_database(tmp_path):
    # build a db at user_version 3 with: project A (setting compile.default_engine = "xelatex" in its scope),
    # rows main.tex (default, auto), fig/tikz.tex (auto, no builds), slides.tex (auto, one build row with root "slides.tex"),
    # notes.tex (manual); project B with main.tex (default) and no engine override
    migrate(conn)
    assert rels(A) == ["main.tex", "notes.tex", "slides.tex"]          # fig/tikz.tex dropped
    assert all(p.engine == "xelatex" and p.name == "Default" for p in profiles(A))
    assert [p.engine for p in profiles(B)] == ["auto"]
    assert all(mf.last_profile_id == mf.profiles[0].id for mf in list_main_files(conn, A))
    assert conn.execute("SELECT job_name FROM builds").fetchone()[0] == "slides"
```
`test_profiles.py`: `test_add_main_file_creates_default_profile`, `test_add_main_file_is_idempotent`, `test_profile_name_unique_per_main_file_ignoring_case`, `test_job_name_rules` (refuses `-x`, `a/b`, `a$b`, 65 characters, a duplicate in the same main file; accepts `handout`), `test_timeout_and_memory_bounds` (9 and 3601 refused, `None` accepted), `test_delete_last_profile_refused`, `test_duplicate_names_copy`, `test_select_profile_sets_default_root_and_last_profile`, `test_remove_main_file_removes_profiles_and_clears_default`, `test_follow_rename_file_and_folder`.

`test_registry.py`: `test_register_adds_only_the_chosen_root` (two candidates with `main.tex`: one row, `main.tex`, with a Default profile; two candidates without a preferred one: no rows), `test_relink_keeps_rows_whose_file_exists` (auto and manual rows keep ids and profiles; a row whose file is gone is removed; no new rows for other candidates).

`test_routes_files.py`: `test_renaming_a_main_file_keeps_its_profiles` (rename `main.tex` → `thesis.tex` and folder `ch` → `chapters` holding a main file; profiles and default follow).

- [ ] **Step 2: Run them and see them fail**

Run: `.venv\Scripts\python -m pytest -q tests/backend/test_db.py tests/backend/test_profiles.py tests/backend/test_registry.py tests/backend/test_routes_files.py`
Expected: FAIL (no table `build_profiles`, no module `studio.projects.profiles`).

- [ ] **Step 3: Write `0004_profiles.sql`**

Creates `build_profiles` (section 5.1 columns; `UNIQUE (root_id, name COLLATE NOCASE)`; CHECKs for `engine` and `bib_mode`), `build_inputs (build_id TEXT NOT NULL REFERENCES builds(id) ON DELETE CASCADE, rel_path TEXT NOT NULL, PRIMARY KEY (build_id, rel_path))`; adds to `builds`: `root_id TEXT REFERENCES root_files(id) ON DELETE SET NULL`, `profile_id TEXT REFERENCES build_profiles(id) ON DELETE SET NULL`, `profile_snapshot TEXT`, `job_name TEXT NOT NULL DEFAULT ''`. Then, in order: delete `auto` rows that are not a default root and match no `builds.root`; insert a Default profile per remaining row (`lower(hex(randomblob(16)))` ids; engine `coalesce(json_extract(s.value_json, '$'), 'auto')` from the project-scope `compile.default_engine` setting, restricted to the three engine names); set `root_files.profile_id`; back-fill `builds.job_name` with the root's stem (the text after the last `/`, before the last `.`) and `builds.root_id` by `rel_path`. `root_files.profile_id` gets no FK change in SQLite; `delete_profile` and `remove_main_file` keep it consistent.

- [ ] **Step 4: Implement `profiles.py` and the registry and rename changes**

`_register` inserts one row (`add_main_file(..., "auto")`) for `choose_root(candidates)` when it returns one. `relink_project` stops deleting `auto` rows: it deletes only rows whose file is missing and inserts nothing for other candidates; the default falls back to `choose_root` only when the old default is gone (adding that row). `update_project(default_root=...)` calls `add_main_file` and `select_profile` with that main file's last profile. `rename` calls `follow_rename` after `rename_entry` succeeds.

- [ ] **Step 5: Run the tests and see them pass**

Same command, then the whole fast set: `.venv\Scripts\python -m pytest -q -m "not tex and not browser"`.
Expected: PASS. Fix any existing test that relied on every candidate being a `root_files` row (for example `test_routes_projects.py` line 13 still sees `["main.tex"]`).

- [ ] **Step 6: Commit**

`git commit -m "feat: main files and build profiles in the database"`

---

### Task 2: Profile resolution, extra arguments and job names

**Files:**
- Create: `backend/studio/build/profile.py`
- Test: `tests/backend/test_build_profile.py` (new)

**Interfaces:**
- Consumes: `Profile` (Task 1); `read_magic`, `read_prefix`; `resolve_settings`.
- Produces, in `backend/studio/build/profile.py`:
  - `SHELL_FLAGS: frozenset[str]`, `REFUSED: frozenset[str]` (option names without dashes or value), `RESTRICTED_ALLOWED: frozenset[str]` (starting set `halt-on-error`, `8bit`, `src-specials`; the builder may add options with no file, process or system effect, each with a test, listed in the ledger).
  - `check_extra_args(args: list[str], trust: str) -> None`: raises `InvalidSetting("…", {"field": "extra_args", "arg": a})`; the shell-flag message is the Global Constraints copy.
  - `allowed_for(args: tuple[str, ...], trust: str) -> tuple[tuple[str, ...], tuple[str, ...]]`: (kept, dropped), for the agent's Restricted builds.
  - `@dataclass(frozen=True) class Snapshot: profile_id: str | None; profile_name: str; engine: str; bib_mode: str; extra_args: tuple[str, ...]; job_name: str; timeout_s: int; memory_mb: int` with `to_json() -> str` and `from_json(s: str) -> Snapshot`.
  - `resolve(profile: Profile | None, root_rel: str, root_path: Path, settings: dict[str, SettingValue], engine_override: str | None = None) -> Snapshot`: engine `engine_override`, else the profile's fixed engine, else the root's `% !TEX program`, else `settings["compile.default_engine"].value`; `job_name` the profile's or the root's stem; timeout and memory the profile's or the settings'; `profile=None` gives name "Default" with all defaults.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("arg", ["-shell-escape", "--shell-escape", "-enable-write18", "-no-shell-escape",
                                 "-shell-restricted", "-restrict-write18", "-disable-write18"])
def test_shell_flags_refused_at_every_trust(arg):
    for trust in ("restricted", "trusted", "trusted_shell"):
        with pytest.raises(InvalidSetting, match="trust level"): check_extra_args([arg], trust)

@pytest.mark.parametrize("arg", ["-output-directory=x", "-aux-directory=x", "-jobname=x", "-interaction=batchmode",
    "-synctex=0", "-enable-installer", "-include-directory=x", "-ini", "-fmt=x", "-cnf-line=x", "-recorder",
    "-e", "-r", "-pdflatex=x", "a b", "-x\"y", "-x/y", "-x$y", "-x%y", "-x&y", "-x|y", "plain"])
def test_refused_or_malformed(arg): ...  # refused at "trusted_shell"
def test_restricted_allows_only_its_list():  # "-halt-on-error" ok; "-draftmode", "-translate-file=cp" refused
def test_trusted_accepts_pattern_matching_unlisted_option():  # "-draftmode" ok at "trusted"
def test_at_most_16_args(): ...
def test_allowed_for_drops_non_restricted(): assert allowed_for(("-halt-on-error", "-draftmode"), "restricted") == (("-halt-on-error",), ("-draftmode",))
def test_resolve_engine_order(tmp_path):
    # auto + "% !TEX program = xelatex" -> xelatex; auto, no comment, project setting lualatex -> lualatex;
    # fixed pdflatex + comment xelatex -> pdflatex; engine_override wins over all
def test_resolve_job_name_and_limits(): ...  # job "handout"; None -> "thesis"; timeout None -> settings value
def test_snapshot_round_trip(): ...
```

- [ ] **Step 2: Run them and see them fail**

Run: `.venv\Scripts\python -m pytest -q tests/backend/test_build_profile.py`
Expected: FAIL (no module).

- [ ] **Step 3: Implement `profile.py`**

Pattern for every argument: `^--?[A-Za-z][A-Za-z0-9-]*(=[A-Za-z0-9._,:+-]*)?$`. An option's name is the text between the dashes and `=`. `REFUSED` also covers every option `build_command` already passes to the engine (`disable-installer`, `max-print-line`, `no-mktex`, the write18 flags).

- [ ] **Step 4: Run the tests and see them pass**

Same command. Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat: resolve a build profile into a snapshot, with argument and job name checks"`

---

### Task 3: Builds run from the profile snapshot

**Files:**
- Modify: `backend/studio/build/store.py` (`create_build`, `BuildRow`, `prune_builds`)
- Modify: `backend/studio/build/manager.py` (`request_build`, `_prepare`, `_run_prepared`, every `.stem` of the root)
- Modify: `backend/studio/build/outputs.py` (`output_dir_for`)
- Modify: `backend/studio/build/command.py` (`build_command`)
- Modify: `backend/studio/api/routes_builds.py` (`BuildBody`, `BuildOut`, `_output_dir`, log, PDF and SyncTeX routes)
- Modify: `backend/studio/api/routes_agent.py` (compile wait limit, dropped arguments in the reply)
- Modify: `backend/studio/agent/tools.py` (`project_info` shows "Main file: thesis.tex (Final, XeLaTeX)")
- Test: `tests/backend/test_build_outputs.py`, `tests/backend/test_build_command.py`, `tests/backend/test_build_manager.py`, `tests/backend/test_routes_builds.py`, `tests/backend/test_agent_compile.py`, `tests/backend/test_build_integration.py` (marker `tex`)

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces:
  - `output_dir_for(output_root: Path, slug: str, root_rel: str, profile_id: str) -> Path` → `<root>/<slug>/<root folder parts>/_p-<profile_id[:8]>`.
  - `build_command(..., job_name: str | None = None, bib_mode: str = "auto", extra_args: tuple[str, ...] = ())`; `CompileCommand.job_name` is `job_name or rel.stem`.
  - `BuildManager.request_build(project_id, root, engine, *, profile_id: str | None = None, trust_override=None) -> str` (precedence in section 5.2).
  - `BuildRow` gains `root_id`, `profile_id`, `profile_snapshot: str | None`, `job_name: str`; `create_build(conn, id, project_id, root, engine, *, root_id, profile_id, snapshot: Snapshot)`.
  - `BuildOut` gains `root_id`, `profile_id`, `profile_name`, `job_name`.

- [ ] **Step 1: Write the failing tests**

- `test_build_outputs.py`: `test_output_dir_per_profile` (`thesis/main.tex`, profile `abcdef0123…` → `…/slug/thesis/_p-abcdef01`); an `\include{sub/x}` folder below it stays owned.
- `test_build_command.py`: `test_job_name_passed` (`-jobname=handout` in argv, `job_name == "handout"`); `test_extra_args_only_inside_engine_command` (the `$pdflatex=` `-e` string holds `-halt-on-error` before `%O %S`; argv has no other new item); `test_bib_mode_switches` (each mode's latexmk switch present; `auto` adds none).
- `test_build_manager.py`: `test_request_build_precedence` (profile_id; root → last profile; root not a main file → added with Default; neither → selected pair; `root` disagreeing with `profile_id` → `InvalidRequest`); `test_snapshot_frozen_at_request` (Review Focus 1: update the profile after `request_build`, `_prepare` uses the old engine); `test_deleted_selected_profile_falls_back` (Review Focus 2); `test_stored_args_invalid_after_trust_change` (build fails with `failure_code == "profile_args_refused"` and a problem naming the argument).
- `test_routes_builds.py`: `POST /projects/{id}/builds {"profile_id": …}` → 202; `GET /builds/{id}` has `profile_name` and `job_name`; log and PDF routes read `<job_name>.log` / `.pdf` from the profile folder; Save PDF suggests `<job_name>.pdf`.
- `test_agent_compile.py`: `test_agent_compile_drops_non_restricted_args` (Trusted project, profile `-draftmode`: build runs without it; reply contains "Left out for this build: -draftmode (not allowed in agent builds)"); `test_agent_wait_uses_profile_timeout`.
- `test_build_integration.py` (marker `tex`): `test_switching_profiles_never_reuses_build_files` (profiles A pdfLaTeX + BibTeX and B XeLaTeX + Biber on one main file with a `.bib`; build A, B, A, B; each log names its engine and tool, no "File … ended" or "rerun" warning caused by foreign aux, each build's folder is its own); `test_job_name_handout` (beamer source with `\ifthenelse{\equal{\jobname}{handout}}{…}{…}`: `handout.pdf` made, SyncTeX forward works on the build, problems point at the source); `test_two_main_files_same_folder_and_same_name_elsewhere`; Review Focus 4 (`slides.tex` with job `main` beside `main.tex`: two PDFs, different content); `test_bib_modes` (parametrized engine × mode on a fixture with a `.bib`: `none` runs no bibliography tool, `bibtex`/`biber` run the tool, `auto` as today); `test_magic_comments_with_profiles` (FR-C11: `% !TEX program = xelatex` with an Automatic profile builds with XeLaTeX; a fixed pdfLaTeX profile wins over it; a build requested from a file with `% !TEX root = ../main.tex` builds `main.tex` with `main.tex`'s last profile).

- [ ] **Step 2: Run them and see them fail**

Run: `.venv\Scripts\python -m pytest -q tests/backend/test_build_outputs.py tests/backend/test_build_command.py tests/backend/test_build_manager.py tests/backend/test_routes_builds.py tests/backend/test_agent_compile.py`, then `.venv\Scripts\python -m pytest -q -m tex tests/backend/test_build_integration.py -k "profile or job_name or main_files or bib_modes"`
Expected: FAIL.

- [ ] **Step 3: Implement**

`request_build` resolves the profile and stores `Snapshot.to_json()`; `_prepare` and `_run_prepared` read only the snapshot (engine, job name, args, bib mode, timeout, memory); `prepare_output` gets the job name; the bibliography pre-flight is skipped for `none`. Replace every `PurePosixPath(...root).stem` that names a build file with the build's `job_name` (`routes_builds.py` lines 218, 265, 281 and the SyncTeX load; `manager.py`). Bibliography switches: latexmk's `-bibtex` (always run when the document needs it), `-bibtex-` (never), and for `biber` vs `bibtex` whatever latexmk 4.86a honours (`$bibtex_use`, the `.bcf` rule); prove each with the integration test and record the switches and any limit (for example that latexmk picks the tool from the document's backend) in the ledger. `prune_builds` also keeps, beyond `keep`, each profile's newest successful build (`build_inputs` stays with it). The agent reply line is added to `compile_reply`'s notes.

- [ ] **Step 4: Run the tests and see them pass**

Same commands, then the fast set. Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat: builds run from a profile snapshot in their own folder, with job names and bibliography modes"`

---

### Task 4: Main-file and profile routes

**Files:**
- Modify: `backend/studio/api/routes_projects.py` (`ProjectOut`, `PatchBody`, new routes)
- Test: `tests/backend/test_routes_projects.py`

**Interfaces:**
- Consumes: Task 1, Task 2's `resolve` (for `resolved_engine`).
- Produces (all browser routes, cookie):
  - `ProjectOut` keeps `roots: list[str]` (now the main files' paths) and adds `main_files: list[MainFileOut]` and `selected: {root_id, profile_id} | null`. `MainFileOut = {id, rel_path, detected, missing, profile_id, profiles: [ProfileOut]}`; `ProfileOut = {id, name, engine, bib_mode, extra_args, job_name, timeout_s, memory_mb, resolved_engine}`.
  - `POST /projects/{id}/roots {rel_path}` → `MainFileOut`, 201; `DELETE /projects/{id}/roots/{root_id}` → 204.
  - `POST /roots/{root_id}/profiles {name, engine?, bib_mode?, extra_args?, job_name?, timeout_s?, memory_mb?}` → `ProfileOut`, 201; `PATCH /profiles/{id}` (same fields) → `ProfileOut`; `DELETE /profiles/{id}` → 204; `POST /profiles/{id}/duplicate` → `ProfileOut`, 201.
  - `PATCH /projects/{id}` adds `selected_profile_id`.
  - Every change publishes `projects.changed` with `kind: "main_files"`.
  - Errors use the existing shape: `invalid_setting` with `{field, arg?}` (422), `not_found`, `invalid_request` for the last profile.

- [ ] **Step 1: Write the failing tests**

Cover each route's success and error cases above; `resolved_engine` for an Automatic profile on a file with `% !TEX program = lualatex` is `lualatex`; `missing` is true after the file is deleted on disk; a profile of another project's main file is `not_found` through this project's routes; `projects.changed` published once per change.

- [ ] **Step 2: Run them and see them fail**

Run: `.venv\Scripts\python -m pytest -q tests/backend/test_routes_projects.py`
Expected: FAIL.

- [ ] **Step 3: Implement the routes**

- [ ] **Step 4: Run them and see them pass**

Same command, then the fast set. Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat: routes for main files and build profiles"`

---

### Task 5: Dependencies from the `.fls`

**Files:**
- Create: `backend/studio/analysis/deps.py`
- Modify: `backend/studio/analysis/roots.py` (static scan of graphics)
- Modify: `backend/studio/build/manager.py` (save inputs after a successful build)
- Modify: `backend/studio/api/routes_projects.py` (`GET /projects/{id}/analysis/dependencies`)
- Test: `tests/backend/test_deps.py` (new), `tests/backend/test_roots.py`, `tests/backend/test_build_integration.py` (marker `tex`)

**Interfaces:**
- Produces:
  - `scan_graphics(text: str) -> list[str]` in `roots.py` (`\includegraphics[…]{…}`, comments stripped).
  - `read_fls_inputs(fls: Path, *, project_root: Path, link: Path | None, cwd: Path) -> set[str]` in `deps.py`: project-relative paths of `INPUT` lines inside the project, mapped as `project_relative_file` and the SyncTeX `map_input` do (link, 8.3, absolute). Unreadable → `set()`.
  - `static_inputs(project_root: Path, root_rel: str) -> set[str]`: the root and what `\input`, `\include`, `\subfile`, `\includegraphics` (trying the name as given, then `.pdf .png .jpg .jpeg .eps`), `\bibliography` and `\addbibresource` name, followed to `MAX_INPUT_DEPTH`.
  - `unused_files(conn, project_id: str) -> DepsOut` where `DepsOut = {unused: list[str], estimated_for: list[str], last_builds: [{root, profile_name, finished_at}]}`; "used" = union over main files of each profile's newest successful build's `build_inputs`; a main file with no such build (or whose inputs are empty) uses `static_inputs` and is listed in `estimated_for`. Candidates for "unused": every file in the project tree except main files, files classified generated, and names starting with `.`. No main files → `unused` empty.

- [ ] **Step 1: Write the failing tests**

- `test_deps.py` (no TeX): `read_fls_inputs` on a hand-written `.fls` with a link path, an 8.3 path (`tmp_path` short name if the volume has one, else skipped), an absolute path inside the project, a MiKTeX path (dropped), a non-ANSI folder; `static_inputs` follows `\input{ch/one}` → `ch/one.tex`, `\includegraphics{fig/plot}` → `fig/plot.pdf`; `unused_files` over hand-made `build_inputs`: two main files sharing `ch/shared.tex`, a figure used by one, `fig/old.png`, `old.bib`, `notes.txt` → `unused == ["fig/old.png", "notes.txt", "old.bib"]`; a never-built main file → its static inputs count and it is in `estimated_for`; generated and dot files never listed.
- `test_build_integration.py`: `test_successful_build_saves_inputs` (computed `\input{\chapterdir/x}` is in `build_inputs`, not in `static_inputs`); `test_inputs_survive_clean` (after `POST /projects/{id}/clean`, the route still answers the same); `test_failed_build_saves_no_inputs`. Review Focus 5: the non-ANSI project built through the link maps every input.

- [ ] **Step 2: Run them and see them fail**

Run: `.venv\Scripts\python -m pytest -q tests/backend/test_deps.py tests/backend/test_roots.py`, then `.venv\Scripts\python -m pytest -q -m tex tests/backend/test_build_integration.py -k inputs`
Expected: FAIL.

- [ ] **Step 3: Implement**

The manager reads `<out_dir>/<job_name>.fls` after a successful build, before the build is recorded, and writes `build_inputs` in the same transaction as the final status.

- [ ] **Step 4: Run them and see them pass**

Same commands. Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat: each build saves the project files it used; the dependencies route lists unused files"`

---

### Task 6: fontspec detection and error explanations

**Files:**
- Create: `backend/studio/diagnostics/explain.py`
- Modify: `backend/studio/diagnostics/logparser.py` (`_classify_error`: `engine_unsupported`)
- Modify: `backend/studio/api/routes_builds.py` (`ProblemOut` gains `explanation` and `actions`)
- Create: `tests/backend/fixtures/errors/<id>.tex` (one per entry)
- Test: `tests/backend/test_explain.py` (new), `tests/backend/test_logparser.py`, `tests/backend/test_explain_real.py` (new, marker `tex`)

**Interfaces:**
- Produces:
  - `explain(category: str, message: str) -> Explanation | None` with `@dataclass(frozen=True) class Explanation: id: str; text: str`.
  - `actions_for(problem: Problem, build_engine: str, trust: str) -> list[dict]`: `[{"kind": "use_engine", "engine": "xelatex"}, {"kind": "use_engine", "engine": "lualatex"}]` for `engine_unsupported` when the build's snapshot engine is `pdflatex`; `[{"kind": "allow_shell"}]` for `shell_escape_blocked` when the project is not `trusted_shell`; else `[]`.
  - Category `engine_unsupported`, `detail={"package": "fontspec" | "unicode-math"}`, for the "requires either XeTeX or LuaTeX" error of either package (and its "Fatal Package … Error" form).

- [ ] **Step 1: Write the failing tests**

- `test_logparser.py`: a pdfLaTeX log excerpt with fontspec's fatal error → one problem, `engine_unsupported`, `{"package": "fontspec"}`, and no duplicate "Fatal error occurred" row; same for `unicode-math`.
- `test_explain.py`: for each catalogue id, a message as the parser produces it (from the table below) gets that id and only that id; 30 messages taken from the existing log fixtures that are none of these get `None`; every text is one or two sentences and at most 240 characters.
- `test_explain_real.py` (marker `tex`): `test_fontspec_switch_then_builds` (parametrized `fontspec` and `unicode-math` × XeLaTeX and LuaLaTeX: the pdfLaTeX build gives `engine_unsupported` with both actions; after `update_profile(engine=…)` the next build succeeds); each fixture under `fixtures/errors/` built with pdfLaTeX (and XeLaTeX and LuaLaTeX for ids 1, 2, 3, 6, 7, 19) yields a problem with that explanation id.

- [ ] **Step 2: Run them and see them fail**

Run: `.venv\Scripts\python -m pytest -q tests/backend/test_explain.py tests/backend/test_logparser.py`, then `.venv\Scripts\python -m pytest -q -m tex tests/backend/test_explain_real.py`
Expected: FAIL.

- [ ] **Step 3: Implement the catalogue with exactly these texts**

| id | Matches | Text |
|---|---|---|
| `undefined_command` | `Undefined control sequence` | "TeX met a command it doesn't know. Check its spelling, or load the package that defines it in the preamble." |
| `math_outside_math` | `Missing $ inserted` | "Something that only works in maths, such as `_`, `^` or a Greek letter, appears in ordinary text. Put it between `$ … $`, or write `\_` for a plain underscore." |
| `unbalanced_braces` | `Missing } inserted`, `Extra }, or forgotten $`, `Too many }'s` | "The `{` and `}` on or before this line don't pair up. Look for one that was left out or added by mistake." |
| `too_many_columns` | `Extra alignment tab has been changed to \cr` | "A row of this table has more `&` than the table has columns. Remove one, or add a column to the column specification." |
| `stray_ampersand` | `Misplaced alignment tab character &` | "An `&` appears outside a table or aligned equation. Write `\&` to print an ampersand." |
| `missing_package` | category `missing_package` | "A package or class this document loads isn't installed. Install it with the button, then compile again." |
| `missing_file` | category `missing_file` | "A file named here can't be found. Check the name and the folder, relative to the main file." |
| `unknown_environment` | `Environment … undefined` | "This `\begin{…}` names an environment that doesn't exist. Check its spelling, or load the package that provides it." |
| `mismatched_end` | `\begin{…} on input line … ended by \end{…}` | "An environment is closed with the wrong name, or one inside it was never closed. Match each `\begin` with its `\end`." |
| `nothing_to_end` | `There's no line here to end` | "A `\\` line break comes where no line has started, often at the start of a paragraph or after a blank line. Remove it, or use a blank line or `\vspace` for space." |
| `missing_begin_document` | `Missing \begin{document}` | "Text or a command that prints something appears before `\begin{document}`. Move it below that line, or check that the preamble has no stray characters." |
| `option_clash` | `Option clash for package` | "This package is loaded twice with different options, possibly once by the class or another package. Load it once, with all the options together." |
| `missing_number` | `Missing number, treated as zero` | "A command expected a number or a length here and got something else. Check the value given to it." |
| `bad_unit` | `Illegal unit of measure` | "A length is missing its unit or has one TeX doesn't know. Write it with a unit such as `pt`, `cm`, `mm` or `em`." |
| `runaway_argument` | `Paragraph ended before … was complete`, `Runaway argument?` | "A command's argument runs on into a blank line, usually because a `}` is missing. Close the argument before the paragraph ends." |
| `already_defined` | `Command … already defined` | "This document, or a package it loads, defines a command that already exists. Rename yours, or use `\renewcommand` if you mean to replace it." |
| `preamble_only` | `Can be used only in preamble` | "This command must come before `\begin{document}`. Move it into the preamble." |
| `float_misplaced` | `Not in outer par mode`, `Float(s) lost` | "A figure or table sits inside something that can't hold it, such as a box, a footnote or another float. Move it out to the main text." |
| `unicode_char` | `Unicode character … not set up for use with LaTeX` | "This character can't be printed with pdfLaTeX's fonts. Use the LaTeX command for it, or build with XeLaTeX or LuaLaTeX." |
| `needs_xetex_or_luatex` | category `engine_unsupported` | "This document uses system fonts, which pdfLaTeX cannot load. Build it with XeLaTeX or LuaLaTeX." |

`GET /builds/{id}/problems` fills `explanation` from `explain` and `actions` from `actions_for` with the build's snapshot engine (or its `engine` column for builds made before 2c) and the project's trust.

- [ ] **Step 4: Run them and see them pass**

Same commands. Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat: plain-language explanations for 20 common errors, and the fontspec engine suggestion"`

---

### Task 7: Main file › profile control and the profiles dialog

**Files:**
- Create: `frontend/src/screens/editor/MainFileMenu.tsx`, `frontend/src/screens/editor/ProfilesDialog.tsx`, `ProfilesDialog.module.css`
- Modify: `frontend/src/api/types.ts`, `frontend/src/stores/projects.ts`, `frontend/src/screens/editor/TopBar.tsx`, `useEngine.ts`, `StatusBar.tsx`, `FileTree.tsx` (Set as main file), `frontend/src/screens/projects/OpenFolderFlow.tsx`, `frontend/src/screens/settings/sections/Compile.tsx`
- Test: `MainFileMenu.test.tsx`, `ProfilesDialog.test.tsx` (new), `TopBar` cases in `BuildUi.test.tsx`, `OpenFolderFlow` cases in its test file

**Interfaces:**
- Consumes: Task 4's routes and types.
- Produces: `useSelection(projectId) -> { mainFile: MainFileOut | null; profile: ProfileOut | null; select(profileId: string): Promise<void> }` in `stores/projects.ts`; `useEngine(projectId)` now returns `{ engine: EngineId }` from `profile.resolved_engine` (no setter); `Compile` passes `profile_id` to `POST /projects/{id}/builds`.

- [ ] **Step 1: Write the failing tests**

- Menu: **Add main file…** opens the quick-open picker filtered to `.tex` files and adds and selects the pick; lists main files with their profiles and resolved engine summary ("XeLaTeX · Biber", "pdfLaTeX · job handout"); a profile click calls `PATCH /projects/{id}` with `selected_profile_id`; a main-file name click selects its last profile; "Other documents found" lists detected candidates that aren't main files (at most 8) and a click adds then selects; a missing main file shows "missing" with Remove; below 1180 px the trigger shows only the profile name, with the main file in its tooltip.
- Dialog: New, Duplicate, Rename, Delete (disabled for the last), Remove from main files; field errors from a 422 `invalid_setting` appear under the named field (the shell-flag copy under Extra arguments); blank timeout and memory send `null`.
- A `projects.changed` event with `kind: "main_files"` refreshes the menu (Review Focus 2).
- OpenFolderFlow: several candidates and no main file → the existing "which is the main file?" prompt, filled from `/analysis/roots`.
- Settings Compile section labels `compile.default_engine` "Engine for Automatic profiles"; the top bar has no Engine menu.

- [ ] **Step 2: Run them and see them fail**

Run: `npm --prefix frontend test -- --run src/screens/editor/MainFileMenu.test.tsx src/screens/editor/ProfilesDialog.test.tsx src/screens/editor/BuildUi.test.tsx src/screens/projects`
Expected: FAIL.

- [ ] **Step 3: Implement**

Build the menu on the existing `Picker`; the dialog on the existing dialog components and tokens.

- [ ] **Step 4: Run them and see them pass**

Same command, then the whole frontend suite: `npm --prefix frontend test -- --run`. Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat: pick main file and profile in one click; edit profiles in a dialog"`

---

### Task 8: The PDF pane follows the selection; explanations and actions in Problems

**Files:**
- Modify: `frontend/src/stores/build.ts`, `frontend/src/screens/editor/PdfPane.tsx`, `frontend/src/screens/editor/ProblemsPanel.tsx`, `ProblemsPanel.module.css`, `frontend/src/screens/editor/BuildLog.tsx`
- Test: `frontend/src/stores/build.test.ts`, `PdfPane.test.tsx`, `ProblemsPanel.test.tsx`

**Interfaces:**
- Consumes: Task 3's `BuildOut` fields, Task 6's `explanation` and `actions`, Task 7's `useSelection`.
- Produces: the build store keys `latest` and `lastGood` by `(root_id, profile_id)`; `PdfPane`, Problems and the log show the selected pair only.

- [ ] **Step 1: Write the failing tests**

- Build store: with builds of (thesis, Final) and (slides, Default), selecting slides shows its latest build or, if its preview was trimmed, `lastGoodPdfUrl: null`; a `build.finished` for another pair doesn't replace the shown one.
- PDF pane: empty state copy for one profile and for several (Global Constraints).
- Problems: the explanation text under the message (muted), the raw excerpt toggle unchanged; `use_engine` buttons patch the build's profile engine, start a compile, and show the notice with Undo; Undo patches the previous engine value back (`auto` or the fixed one) and does not compile; `allow_shell` opens the trust dialog; problems with no explanation look as before.

- [ ] **Step 2: Run them and see them fail**

Run: `npm --prefix frontend test -- --run src/stores/build.test.ts src/screens/editor/PdfPane.test.tsx src/screens/editor/ProblemsPanel.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run them and see them pass**

Same command, then the whole frontend suite. Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat: the PDF pane follows the selected main file and profile; Problems explain errors and offer the engine switch"`

---

### Task 9: Unused files in the file tree

**Files:**
- Modify: `frontend/src/screens/editor/FileTree.tsx`, `FileTree.module.css`, `frontend/src/api/types.ts`
- Test: `frontend/src/screens/editor/FileTree.test.tsx`

**Interfaces:**
- Consumes: Task 5's `GET /projects/{id}/analysis/dependencies`.

- [ ] **Step 1: Write the failing tests**

Unused files dimmed with the "unused" mark and the tooltip copy; a folder whose files are all unused is marked, one with a used file isn't; "estimated" wording when `estimated_for` is not empty; **Hide unused** in the tree header menu hides marked rows and folders that become empty; the marks refresh on `build.finished` and on tree changes; no marks when the project has no main file.

- [ ] **Step 2: Run them and see them fail**

Run: `npm --prefix frontend test -- --run src/screens/editor/FileTree.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run them and see them pass**

Same command, then the whole frontend suite. Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat: mark files no main file uses in the file tree"`

---

### Task 10: Journey J8, layout checks, status and ledger

**Files:**
- Modify: `tests/backend/ui/test_journeys.py` (J8), `tests/backend/ui/test_window_sizes.py`
- Modify: `docs/superpowers/project-status.md`
- Create: `docs/superpowers/plans/2026-12-19-phase-2c-ledger.md`

- [ ] **Step 1: Write J8** (real Edge, a project in `tmp_path` with `thesis.tex` using `fontspec` under an Automatic profile, `slides.tex`, a shared chapter and `notes.txt`)

```python
def test_j8_main_files_profiles_and_errors(studio, edge_factory, tmp_path):
    # compile thesis.tex -> fontspec problem with its explanation; Use XeLaTeX -> notice, build succeeds, PDF shows
    # add slides.tex from "Other documents found" -> PDF pane shows "Compile slides.tex to see it."; compile -> PDF
    # switch back to thesis.tex -> empty state again (one preview per project)
    # notes.txt shows the unused mark; the shared chapter does not
```
Window sizes: the Main file › Profile control at 1024x768 and 1366x768 passes the existing layout rules, with a long main-file name and profile name.

- [ ] **Step 2: Build the frontend and run the browser tests**

Run: `npm --prefix frontend run build`, then `.venv\Scripts\python -m pytest -q -m browser tests/backend/ui`
Expected: PASS, J1 to J8 (J3 opt-in) and the window sizes.

- [ ] **Step 3: Run the fast set, the 2c `tex` tests and the frontend suite**

Run: `.venv\Scripts\python -m pytest -q -m "not tex and not browser"`, `.venv\Scripts\python -m pytest -q -m tex tests/backend/test_build_integration.py tests/backend/test_explain_real.py` and `npm --prefix frontend test -- --run`
Expected: PASS; record the counts.

- [ ] **Step 4: Update the status and write the ledger**

`project-status.md`: a "Phase 2c, builds and errors" row (branch, tasks, counts); the ledger: what was built, the bibliography switches and their limits, the Restricted allow list, rulings, deferred findings.

- [ ] **Step 5: Commit**

`git commit -m "test: journey J8 and layout checks for profiles; docs: 2c status and ledger"`

The release check (`scripts/release_check.py`) and the release follow `docs/releasing.md`, after the user approves the merge.
