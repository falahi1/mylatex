# Phase 2c ledger: builds and errors

Plan: `docs/superpowers/plans/2026-12-19-phase-2c-builds-and-errors.md`. Design: `docs/superpowers/specs/2026-12-19-phase-2c-builds-and-errors-design.md`.
Branch `worktree-phase-2c-builds-and-errors`, base `0e775c8`.

Phase 2c adds four things. A project can have several main files, each with named build profiles (engine, bibliography mode, extra engine arguments, job name, time and memory limits), picked in one click from the top bar's **Main file › Profile** control and edited in a profiles dialog; each build runs from a snapshot of its profile in its own output folder. A pdfLaTeX build that fails because the document loads `fontspec` (or `unicode-math`) offers **Use XeLaTeX** and **Use LuaLaTeX**, which fix the profile's engine, compile and offer Undo. 20 common errors get a plain-language explanation under the problem. The file tree marks the files no main file uses ("unused", with Hide unused).

Status: built and reviewed task by task (10 tasks; a clean review for every task, after one fix round for Tasks 2, 6, 8 and 9). The whole-branch review asked for three important and five minor fixes; all but M2 (recorded as a deviation) were fixed in one wave (Final review, below). Not merged. Counts on the tree of Task 10: fast set 2010 passed, 2 skipped, 243 deselected (7 min 54 s); `-m tex tests/backend/test_build_integration.py tests/backend/test_explain_real.py` 113 passed, 2 skipped (unicode-math; 7 min 50 s); frontend 569 passed (56 files, about 83 s); browser 39 passed, 1 deselected (the opt-in J3) in 11 min 54 s (J1 to J8, the window sizes with 8 new cases, the kill and restore tests; typing lost when killed: browser 4.8 s, both 4.8 s, backend 0.0 s, limit 6.0 s); build clean.

## What was built

- Task 1: migration `0004_profiles.sql` (tables `build_profiles` and `build_inputs`, new `builds` columns `root_id`, `profile_id`, `profile_snapshot`, `job_name`; every existing main file gets a Default profile whose engine is the project's `compile.default_engine`; the last-used profile per main file; job names and `root_id` back-filled). `backend/studio/projects/profiles.py`: main files and profiles (add, remove, list, create, update, duplicate, delete, select). Registering a folder with one candidate document makes it the main file; with several it adds none and the "Which file is the main file?" prompt stays (Ruling 3). Renaming a main file follows it.
- Task 2: `backend/studio/build/profile.py`: `check_extra_args`, `allowed_for`, `Snapshot` and `resolve` (precedence: a fixed profile engine, then a `% !TEX program` comment, then the project's engine setting for an Automatic profile). Extra arguments: at most 16, each `-name` or `-name=value` from a small character set (a digit may start the name, Ruling 4), matched whole so a trailing newline fails, and an abbreviation of a refused option is refused too.
  - Refused at every trust level: the shell flags (`shell-escape`, `enable-write18`, `disable-write18`, `restrict-write18`, `no-shell-escape`, `shell-restricted`: "Shell commands are set by the project's trust level"), and the options the app sets or that redirect files or load code (`output-directory`, `aux-directory`, `include-directory`, `jobname`, `interaction`, `synctex`, `enable-installer`, `disable-installer`, `max-print-line`, `no-mktex`, `ini`, `fmt`, `cnf-line`, `recorder`, latexmk's own `e`, `r`, `pdflatex`, `xelatex`, `lualatex`, `latex`, `pdf`, `xdvipdfmx`, `outdir`, `auxdir`, `norc`, `f`, `g`, `file-line-error`, `no-file-line-error`, `output-format`, `output-driver`).
  - **Restricted allow list:** a Restricted project accepts only `-halt-on-error`, `-8bit` and `-src-specials` (engine options with no file, process or system effect). An agent's build, which always runs Restricted, drops the others and says which in its reply.
- Task 3: builds run from the profile snapshot stored at request time, in their own folder (`<slug>/<root folder>/_p-<profile id[:8]>`), with `-jobname`, the extra arguments inside latexmk's `-e $<engine>=` string, and the bibliography switches (below). The trust level is checked again when a build starts: a refused argument fails the build with `profile_args_refused` and a problem naming the argument and the profile. A requested root that is not a main file yet is added with a Default profile, not selected. A missing or deleted last-used profile falls back to the main file's oldest profile, never a 500 (Ruling 2). Pruning keeps each profile's newest successful build. Agents' `project_info` shows `Main file: main.tex (Final, XeLaTeX)`. A pre-existing bug fixed (Ruling 6): `TEXINPUTS` is now `.;<root>;`, so `sub/main.tex` no longer compiled the root's `main.tex`.
- Task 4: routes `POST /projects/{id}/roots`, `DELETE /projects/{id}/roots/{root_id}`, `POST /roots/{root_id}/profiles`, `PATCH` and `DELETE /profiles/{id}`, `POST /profiles/{id}/duplicate`, and `selected_profile_id` in `PATCH /projects/{id}`; `ProjectOut` gains `main_files` (each profile with its resolved engine) and `selected`. Every main-file or profile change publishes `projects.changed` with kind `main_files` (Rulings 7 and 9). A bad field answers 400 `invalid_setting` with the field's name (Ruling 8).
- Task 5: after a successful build the manager reads latexmk's `.fls` and saves the project files the build read (`build_inputs`, in the same transaction as the final status). `backend/studio/analysis/deps.py` and `GET /projects/{id}/analysis/dependencies`: the files no main file uses, from each profile's newest successful build, or estimated from the source (`\input`, `\include`, `\subfile`, `\includegraphics`, `\bibliography`, `\addbibresource`) for a main file never built. Generated files and dot-folders are never listed.
- Task 6: `backend/studio/diagnostics/explain.py`: 20 explanations (each checked against a real MiKTeX build in `tests/backend/test_explain_real.py`), and the actions a problem offers: `use_engine` (XeLaTeX, LuaLaTeX) for `engine_unsupported` on a pdfLaTeX build, `allow_shell` for a blocked shell command when the project is not trusted with shell. The log parser has a new category `engine_unsupported` (`fontspec` or `unicode-math` needs XeTeX or LuaTeX). `ProblemOut` gains `explanation` and `actions`.
- Task 7: the **Main file › Profile** control (`MainFileMenu.tsx`): each main file (a click selects its last profile), its profiles indented with a summary ("XeLaTeX · Biber"), a check on the selected one, a missing main file with Remove, up to 8 "Other documents found" (read when the menu opens), Edit profiles… and Add main file…. Below 1180 px the main-file part hides and only the profile name shows. `ProfilesDialog.tsx`: the profile list (New, Duplicate, Rename, Delete; the last profile cannot be deleted) and its form (Name, Engine, Bibliography with the Ruling 5 note, Extra arguments, Job name, Time limit, Memory limit), field errors under their field, Remove from main files. Compile builds the selected profile; the Engine menu is gone (the status bar shows the profile's resolved engine). Settings label `compile.default_engine` "Engine for Automatic profiles".
- Task 8: the build store keeps one view per (main file, profile): the PDF pane, Problems and the Build log follow the selection; a never-built selection says "Compile slides.tex to see it." (with the profile's name when the main file has several). One preview per project: a new PDF clears the others. A running build stays project-level (Ruling 13): Stop always reaches it and the top bar says "Building slides.tex (Handout)…" when it is another pair's. Problems show the explanation under the message and the backend's actions: Use XeLaTeX or LuaLaTeX patches the engine of the profile the build used, compiles, and shows "The Default profile now uses XeLaTeX." with Undo (restores the previous value, does not compile); "Allow shell commands for this project" opens the trust dialog. The profiles dialog asks before dropping unsaved edits (Ruling 12).
- Task 9: the file tree marks unused files (dimmed, an "unused" tag, a tooltip with the newest build time per main file or "estimated: X has not been built yet"), and a folder whose files are all unused; File tree options › Hide unused hides them. The marks refresh on a tree change, a finished build and a main-file change. Folder rule: a folder is marked unused only when every file in it is unused; a folder holding unused files plus a generated file (a leftover) is neither marked nor hidden, because the generated file is never counted as unused.
- Task 10: journey J8 in real Edge, the layout checks of the new control with long names, the window-size test's menu names brought up to date (the Engine menu and "Main file: …" trigger were replaced in Task 7, so the existing walk failed on them), the status and this ledger.

## Bibliography switches and their limit (Ruling 5, to raise with the user)

latexmk 4.86a has no switch that chooses BibTeX or Biber: the document decides (a `.bcf` means Biber, `\bibdata` in the `.aux` means BibTeX). `$bibtex_use` decides only whether the tool runs. So the four stored modes mean:

| Mode | latexmk switch | Effect |
|---|---|---|
| Automatic | none | the tool runs while every `.bib` exists (latexmk's default) |
| BibTeX | `-bibtex` | always run the bibliography tool; the document picks which |
| Biber | `-bibtex` | the same as BibTeX |
| None | `-bibtex-` | never run it; citations stay undefined (`succeeded_with_warnings`) |

BibTeX and Biber differ from Automatic only when a `.bib` is missing, and the pre-flight stops that case first (an error in those modes, since Biber would look the name up with MiKTeX's installer on). The dialog says "latexmk picks BibTeX or Biber from the document; both choices make it always run." Proved by `test_bib_modes` on all three engines (the `.blg` names the tool the document asked for; with None there is no `.blg`). **For the user:** the two could be merged into one "Always" choice; a follow-up could add an info problem when the profile names one tool and the document used the other. Cost if left: a label that promises more than latexmk can do.

## unicode-math is not installed (Ruling 10, to raise with the user)

`unicode-math.sty` is not in this laptop's MiKTeX. Its real-build cases (`test_fontspec_switch_then_builds[unicode-math-*]`) skip, and the parser is covered by a hand-built log excerpt of the same shape as the real fontspec one. If the real unicode-math message differs, the Use XeLaTeX button would not show for it. Installing it needs the user's approval (never done by a test run).

## Rulings

Made by the controller before and during the work, with the cost if wrong:

1. Task 1 validates `extra_args` only as a list of at most 16 strings; Task 2 wires `check_extra_args(args, project trust)` into creating and updating a profile, with a test (Task 2 consumes Task 1's `Profile`, so it can't come first). Cost: one extra wiring step in Task 2.
2. `delete_profile` re-points the main file's last-used profile to its oldest remaining profile when the deleted one was last used; a build request with a stale or missing profile falls back to the main file's last profile (spec Review Focus 2: a fallback, never a 500). Cost: a different profile than expected is built once, visible in the menu.
3. Registering a folder with several candidates (even one named `main.tex`) adds no main file and keeps the "which is the main file?" prompt: `choose_root` answers only for a single candidate, as the spec says; the plan's test expectation was wrong. Cost: one prompt on opening a multi-document folder.
4. Argument option names may start with a digit (`-8bit`): the plan's own allow list needs it; the spec pattern's letter-first rule was an oversight. Cost: none found; digits can't carry shell metacharacters.
5. latexmk 4.86a cannot force Biber or BibTeX: `bibtex` and `biber` both mean "always run the bibliography tool" (`-bibtex`), `none` is `-bibtex-`. The spec's four stored values are kept and the dialog explains it. To raise with the user (above). Cost: a relabel.
6. Task 3's `TEXINPUTS` change to `.;<root>;` (a subfolder `main.tex` was compiling the root's `main.tex`) is accepted as an in-scope fix of a pre-existing bug that per-profile builds exposed.
7. Carried into Task 4: (a) a build request that adds a main file or a Default profile publishes `projects.changed` (kind `main_files`); (b) the TeX and engine checks run before the main file is added, so a refused request leaves nothing behind; (c) on `profile_args_refused` the command is built with no extra arguments, so a hand-edited bad argument can't become an infrastructure error.
8. `invalid_setting` stays HTTP 400 (the app's existing mapping), not the plan's 422; the dialog reads field errors by code. Cost: none.
9. Carried into Task 5: `PATCH /projects/{id}` checks and applies `selected_profile_id` before other fields (no partial apply on a 404), and a selection publishes kind `main_files`.
10. `unicode-math` is not installed: its real-build cases skip and the parser is covered by a hand-built excerpt; installing needs the user's approval. Cost: the real message shape may differ and the button not show for it.
11. Explanation id 19 (`unicode_char`) is tested on pdfLaTeX only: XeLaTeX and LuaLaTeX read the character and raise nothing. Cost: none.
12. Carried into Task 8: the profiles dialog asks ("Discard changes to {name}?") before switching profile, New, Duplicate or Delete drops unsaved form edits.
13. Task 8's fix may edit the top bar and status bar: "a build is running" stays project-level (Stop always reaches it, the text names the other pair); only the PDF, Problems and the log follow the selection. The backend's one-build-per-project rule makes hiding a running build lose work.
14. Job names (final review I3) follow a conservative rule instead of the spec's "the characters a main-file name may have": a job name matches `^[A-Za-z0-9._+-]{1,64}$`, does not start with `-` or `.`, does not end with `.`, and its stem (before the first `.`) is not a Windows device name (CON, PRN, AUX, NUL, COM1 to COM9, LPT1 to LPT9, any case). The message under the field: "A job name may use letters, digits and . _ + - (up to 64), and can't be a Windows device name." `build_command` checks it again (ValueError, like `_ENGINE_ARG`). Spaces, brackets, quotes, `;`, `=`, trailing dots and device names were never tried on a real build. Cost: a user who wanted a space in a job name types `-` or `_`.
    - Default job names (the main file's own name, used when the profile sets none) are not checked (Ruling 16): `build_command` checks only a job name that differs from the main file's stem, so `my report.tex` still builds.
    - Nor are they passed (Ruling 17): `-jobname=` goes on the command line only for a job name that differs from the main file's stem, as before 2c, so a file name such as `a&b.tex` never reaches the engine's command line through `-jobname`.
15. A build request naming a profile that no longer exists, with no `root`, builds the selected main file with its last profile (final review M1, following Ruling 2). With a `root` given, or with no main file selected, it stays 404 `not_found`; another project's profile stays 404 too. Cost: a stale window builds the selected pair once, which the menu shows.

## Deviations

- `root_files.profile_id` (the last-used profile) has no foreign key (final review M2): SQLite cannot add one with `ALTER TABLE`, and rebuilding `root_files` in 0004 was not worth it. It stays consistent in the app: `delete_profile` re-points it to the oldest remaining profile, `remove_main_file` deletes the row, and a stale id (a profile deleted outside the app) falls back (Ruling 2).

## Checks made

- Test first where the plan said so. RED runs were captured for Tasks 1, 3, 4, 5, 6 (the parser change), 7, 8 (first round) and 9. Task 2 wrote the code before the first run; Task 6's `test_explain.py` came after `explain.py`; Task 8's fix round and Task 5's `tex` tests were red by reasoning only.
- Real MiKTeX builds (marker `tex`), per task: Task 3 23 passed (switching profiles A pdfLaTeX+BibTeX and B XeLaTeX+Biber back and forth, a job-name handout, two main files, 18 bibliography-mode cases, magic comments, the slugged folder) and 23 passed, 6 skipped of the older subfolder, shared-file and link tests after the `TEXINPUTS` change; Task 5 5 passed (inputs saved including a computed `\input`, kept after Clean, none for a failed build, a non-ANSI path through a link); Task 6 33 passed, 2 skipped (unicode-math) in `test_explain_real.py` (each of the 20 explanations from a real build; ids 1, 2, 3, 6 and 7 on all three engines).
- Fast set after the tasks (as their reports give it): Task 1 1819 passed, 2 skipped; Task 2 1859 passed and 1 failed (`test_missing_folder_is_flagged_then_relinked`, WinError 5 on a rename; passed on a rerun); Task 3 1907 passed, 2 skipped; Task 4 1919 passed and 1 failed (the route-table list, updated; rerun passed); Task 5 1942 passed and 1 failed (the same list, updated; rerun passed); Task 6 2009 passed, 2 skipped; Task 8 2010 passed, 2 skipped.
- Frontend suite after each frontend task: Task 7 546; Task 8 558, then 561 after its fix round; Task 9 567 (56 files).
- Journey J8 (real Edge, a project in `tmp_path` with `thesis.tex` loading `fontspec`, `slides.tex`, a chapter both `\input` and `notes.txt`): opening asks which is the main file (`thesis.tex` chosen); the first build, pdfLaTeX under the Automatic profile, fails; the fontspec problem shows its explanation, Use XeLaTeX and Use LuaLaTeX; Use XeLaTeX shows "… profile now uses XeLaTeX." with Undo, rebuilds and the PDF shows; `slides.tex` from "Other documents found" becomes a main file and is selected, and the PDF pane says "Compile slides.tex to see it."; compiling it shows its PDF; back on `thesis.tex` the pane says "Compile thesis.tex to see it." (one preview per project); `notes.txt` is marked unused and `chapters/shared.tex` is not; the project folder is unchanged. About 25 s.
- Window sizes: the Main file › Profile control with a 49-character main-file name, a 40-character profile name (the longest allowed), a second profile and a long "Other documents found" entry passes the layout rules (`tests/backend/ui/layout.py`) at 1024x768 and 1366x768, at 100, 125 and 150 % scaling and at 150 % interface scale (8 cases): the editor, the open menu and the profiles dialog.
- The window-size cases alone (19, the 8 new among them): 19 passed in about 5 min.

## Deferred minor findings

All left as follow-up.

Task 1
- `duplicate_profile` names could exceed 40 characters (fixed in Task 2).
- `get_profile` and the root check run before the transaction (harmless).
- A rename whose `follow_rename` then fails diverges (low risk).
- Style: PEP 8 blank lines and semicolons in `test_registry.py`, trailing whitespace in `test_routes_files.py`, import order in `registry.py`.
- `follow_rename` with a folder differing only in case is untested.

Task 2
- `engine_override` and `profile.engine` are not validated.
- `Snapshot.from_json` raises TypeError on unknown keys (no version field). Fixed in the final review (M5).
- `_trust_of` raises TypeError on a missing root.
- No separate RED run.

Task 3
- `_profile_for` duplicates `add_main_file`'s logic outside one transaction.
- `_ENGINE_ARG` duplicates `profile._ARG_RE`.
- The agent's "Left out" note is recomputed with a hard-coded "restricted".
- A `profile_id` together with a disagreeing root ignores the `% !TEX root` comment.
- `project_info` duplicates the fallback.
- `manager.py` grew by 177 lines (the resolution helpers could move).
- Style nits.
- A job name with a space is untested on a real build. Settled in the final review: refused (Ruling 14).
- The agent timeout test uses a negative margin.
- Bibliography mode None deletes an old `.bbl` from an earlier Automatic run (unspecified).
- `root_files.profile_id` has no foreign key (a profile deleted outside the app leaves a stale id; handled). Recorded as a deviation (above).

Task 4
- `project_out` re-reads magic comments per profile.
- `_root_context` calls `next()` without a default.
- `ProfileBody` ignores unknown fields.
- The once-per-change event is only partly tested.

Task 5
- `last_builds` lists an estimated main file's empty-inputs build.
- `PATCH` can keep a selection if `update_project` then fails.
- `deps._files` may duplicate a tree walk.
- `static_inputs` docstring wording.
- The `tex` tests were not run RED.
- The 8.3 test skips on volumes without short names.

Task 6
- The fixture-derived messages cover only 20 of the 30 (the rest hand-written).
- The real-build test hard-codes the engine in `actions_for`.
- `ExplanationOut` forward reference.
- `id` shadowed in `explain.py`.
- A stale "pdfLaTeX breaks at 79" comment in `tests/backend/test_logparser.py`.

Task 7
- Delete then a failed refresh leaves a stale list.
- `readFound` responses are not ordered (a slow answer can overwrite a newer one).
- `useSelection().select` is unused. Removed in the final review (M4).
- The menu's profile rows do not summarise extra arguments or limits.
- A missing main file's row is a menu item that does nothing.
- The narrow layout was checked only by a stylesheet regex (J8's window sizes now cover the control at 1024 and 1366 px).

Task 8
- A failed lookup pins a build to the then-selected pair.
- The ProblemsPanel agent-build test uses a store state the app can't reach.
- The per-pair views and lookups grow during a session.
- Switching to a pair whose last build failed can open Problems.
- Builds from before 2c give "Compile X to see it" rather than "No PDF yet". Addressed in the final review (I2): 0004 now back-fills `builds.profile_id`, so an old build pairs with its main file and Default profile.
- The explanation's indent was not checked visually (J8 shows it but asserts only the text).
- Build events carry no pair, so the store looks up each build it didn't start (`GET /builds/{id}`).
- The `useRunning` selector reads the project id through `getState` (harmless).

Task 9
- A folder holding unused files and a generated file is not marked or hidden (the rule above).

## Open follow-ups

- Raise with the user: the bibliography-mode limit (Ruling 5) and unicode-math not installed (Ruling 10). Both settled by the user on 2026-12-21 in Phase 2c.1 (see `docs/superpowers/project-status.md`): BibTeX and Biber became one Always mode, and unicode-math was installed, which showed its real pdfLaTeX message differs from the hand-built excerpt.
- The release check (`scripts/release_check.py`) and the release follow `docs/releasing.md`, after the user approves the merge.
- Merging and every push are the user's.

## Final review

Verdict: ready to merge after I1 to I3. All findings below were fixed in one wave on top of `570b55a`, except M2 (a deviation, above).

Important:
- I1. Renaming a main file or its folder left every window's menu stale (the main file showed as missing, and its Remove deleted the profiles the rename kept). Fixed: `follow_rename` returns how many main files moved, and `POST /file/rename` publishes `projects.changed` (kind `main_files`) when any did; `POST /file/trash` does the same when a trashed path is a main file or a folder holding one (`touches_main_file`), so `missing` refreshes. Route tests for both.
- I2. After upgrading, every existing project's PDF pane and Problems stayed blank until a recompile: 0004 back-filled `builds.root_id` but not `builds.profile_id`, and the frontend pairs a build by both. Fixed: 0004 sets `builds.profile_id` from the main file's (Default) profile; `profile_snapshot` stays NULL, so the old output folder is still read. `test_0004_migrates_a_0_2_0_database` asserts it.
- I3. Job names accepted spaces, brackets, quotes, `;`, `=`, trailing dots and Windows device names, none tried on a real build. Fixed by Ruling 14, checked in `profiles._validate` and again in `build_command` (`valid_job_name` in `build/command.py`). Tests: "Thesis handout", "a(b)", "con", "nul.x", "x.", ".x", "-x" (and more) refused; "handout", "thesis-draft", "v1.2", "a_b+c" accepted.

Minor:
- M1. A build request with a profile that no longer exists was a 404, against Ruling 2. Fixed by Ruling 15 in `manager._main_and_profile`.
- M2. `root_files.profile_id` has no foreign key: recorded as a deviation (above), not changed.
- M3. The missing-package explanation also lands on the preflight's "Bibliography style not found" (.bst). Fixed: "A package, class or style file this document needs isn't installed. Install it with the button, then compile again." (id `missing_package` kept).
- M4. `useSelection().select` was unused: removed (`useSelection` returns the main file and profile).
- M5. `Snapshot.from_json` raised TypeError on a key it did not know: it now keeps only the dataclass's fields.

Triage: everything else in the review and in "Deferred minor findings" stays deferred.

Checks after the fixes: fast set 2045 passed, 2 skipped, 243 deselected (5 min 48 s); `-m tex` `test_build_integration.py -k job_name` 1 passed and `test_explain_real.py -k missing_package` 3 passed; frontend 569 passed; build clean. The browser suite was not rerun (no markup changed).
