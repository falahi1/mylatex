# Phase 2d: Files Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move one or many files in the tree by mouse or keyboard, with the paths that name them updated on the user's yes and everything the app keeps about them following; and import a ZIP safely as a new Restricted project.

**Architecture:** Part A (Tasks 1 to 7): a pure module works out which references a move breaks and their new text; one backend operation plans a move, then applies it with an undo list; a `files.moved` event makes every window follow. Part B (Tasks 8 to 10): a ZIP is checked from its index alone, unpacked to a temporary folder beside its destination while counting real bytes, and renamed into place. The parts share no code and can be reviewed separately. Task 11 checks both in the real app.

**Tech Stack:** Python 3.14 (standard `zipfile`), FastAPI, SQLite, pytest; React, TypeScript, Zustand, Vitest with jsdom; Playwright with real Edge. No new packages, no database migration.

**Spec:** `docs/superpowers/specs/2026-12-23-phase-2d-files-design.md`. Read it whole before starting; section numbers below refer to it.

## Global Constraints

- Tests use throwaway projects under pytest's temp folder, never the user's LaTeX folders. Nothing is installed into MiKTeX and its settings are never changed.
- Run Python tests and compiles from PowerShell, never Git Bash: `.venv\Scripts\python -m pytest -q <path>`. Fast set: `.venv\Scripts\python -m pytest -q -m "not tex and not browser"`. Frontend: `npm --prefix frontend test -- --run <file>`; build: `npm --prefix frontend run build`.
- Never pass `--run-recycle-bin` or `--run-onedrive` without the user's approval. Tests that reach `send2trash` monkeypatch it, as `test_ops.py` and `test_upload.py` do.
- Committed files contain no Windows user name or real user path (the repository is mirrored publicly).
- Full-path limit for a moved or unpacked file: 259 characters, whatever the Windows long-path setting.
- ZIP limits: ZIP 512 MiB (`MAX_UPLOAD_BYTES`); one unpacked file 512 MiB; total unpacked 2 GiB; 20,000 entries, implied folders included; ratio over 200:1 refused for a file over 10 MiB unpacked; free space at least the unpacked total plus 100 MiB. Limits are fields of one object so that tests lower them.
- Copy, exactly:
  - Move dialog: title "Move {n} items to {folder}/" ("Move {name} to {folder}/" for one; "the project's top folder" for the root), or "Rename {name}"; heading "{n} lines name these files:" ("1 line names these files:"); "Paths built by macros can't be checked."; buttons **Move and update**, **Move only**, **Cancel** (for a rename **Rename and update**, **Rename only**, **Cancel**).
  - Drop label: "Move to {folder}/" and "Copy to {folder}/".
  - Refusals: "Save {name} first, then move." ("…, then rename."), "Keep or undo the agent's change in {name} first", "Wait for the build to finish, or stop it.", "Another MyLaTeX window isn't responding. Close it or try again."
  - Import dialog: title "Import ZIP"; note "The project opens as Restricted: it can't run shell commands or its own latexmkrc until you trust it."; stages "Uploading…" and "Unpacking…"; no-TeX title "This ZIP has no .tex files. Import anyway?".
- Commit after each task with the message given; end every commit message with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. Work on the worktree's branch only; nothing is merged or pushed without the user's word.

## Review Focus

1. **A main file moved onto the path of a main file that was deleted outside the app** (its row and profiles are kept, and `root_files` allows one row per path): the move succeeds, the moved file keeps its own profiles, and the dead row goes. Test in Task 3.
2. **A moved file's new name that the naming file's encoding can't hold** (a Latin-1 `main.tex` and a folder named `图`): the line is listed as not fixable; the file is never re-encoded or damaged. Test in Task 1.
3. **A name in different case from the file** (`\includegraphics{Figures/Plot}` for `figures/plot.png`, which Windows finds): the line is recognised as naming the file and is updated. Test in Task 1.
4. **A selected item deleted or renamed by another program between the preview and the yes:** the move is refused with the new state shown, nothing half-moved, never a 500. Test in Task 4.
5. **A ZIP path that fits at its final place but not inside the longer temporary folder name:** the check uses the longer of the two, so unpacking never fails halfway. Test in Task 8.

---

## Part A: Moving

### Task 1: Which references a move breaks

**Files:**
- Create: `backend/studio/analysis/refs.py`
- Modify: `backend/studio/analysis/roots.py` (make the command patterns importable; behaviour unchanged)
- Test: `tests/backend/test_refs.py` (new)

**Interfaces:**
- Consumes: the regular expressions in `roots.py`; `GRAPHIC_SUFFIXES` (`deps.py`); `MAGIC_LINES` (`magic.py`).
- Produces, all pure (no disk access), paths project-relative with `/`:
  - `RefKind = Literal["input", "include", "subfile", "graphics", "graphicspath", "bibliography", "addbibresource", "bibstyle", "magic_root"]`
  - `@dataclass(frozen=True) class Ref: kind: RefKind; name: str; start: int; end: int; line: int`. `start:end` is the name's span in the text; `\bibliography{a,b}` gives two refs, `\graphicspath{{a/}{b/}}` one per folder.
  - `find_refs(text: str) -> list[Ref]`: comments are blanked with spaces, not removed, so offsets hold.
  - `@dataclass(frozen=True) class Source: text: str; encoding: str`
  - `@dataclass(frozen=True) class Edit: path: str; line: int; before: str; after: str; start: int; end: int; new_name: str`. `path` is the file's path **before** the move; `before` and `after` are whole lines, stripped.
  - `@dataclass(frozen=True) class Unfixable: path: str; line: int; text: str; reason: str`
  - `@dataclass(frozen=True) class PathPlan: edits: tuple[Edit, ...]; unfixable: tuple[Unfixable, ...]; macro_paths: int`
  - `plan_updates(sources: dict[str, Source], files: frozenset[str], mains: list[str], moves: list[tuple[str, str]], replaced: frozenset[str]) -> PathPlan`. `sources` holds every readable `.tex`, `.sty`, `.cls`, `.tikz` and `.pgf` file; `moves` holds items (a folder item stands for everything below it); `replaced` holds destination paths whose old file goes.
  - `apply_edits(text: str, edits: list[Edit]) -> str`
  - `moved_path(path: str, moves: list[tuple[str, str]]) -> str` (unchanged when no item covers it; ignores case)

- [ ] **Step 1: Write the failing tests**

A helper builds `sources` and `files` from a dict and returns `{(path, before_name): new_name}` plus the unfixable reasons.

```python
@pytest.mark.parametrize("src, files, moves, want", [
    (r"\includegraphics[width=1cm]{plot}", ["plot.png"], [("plot.png", "figures/plot.png")], "figures/plot"),
    (r"\includegraphics{plot.png}", ["plot.png"], [("plot.png", "figures/plot.png")], "figures/plot.png"),
    (r"\includegraphics{Figures/Plot}", ["figures/plot.png"], [("figures", "img")], "img/plot"),
    (r"\input{ch/one}", ["ch/one.tex"], [("ch", "parts/ch")], "parts/ch/one"),
    (r"\include{one}", ["one.tex"], [("one.tex", "ch/one.tex")], "ch/one"),
    (r"\bibliography{a,refs}", ["a.bib", "refs.bib"], [("refs.bib", "bib/refs.bib")], "bib/refs"),
    (r"\addbibresource{refs.bib}", ["refs.bib"], [("refs.bib", "bib/refs.bib")], "bib/refs.bib"),
    (r"\input{one}", ["one.tex"], [("one.tex", "one.txt")], "one.txt"),
])
def test_reference_from_main_is_updated(src, files, moves, want): ...
```

Named tests, each asserting the exact new name or reason:
- `test_moved_chapter_keeps_its_own_inputs`: `ch/one.tex` with `\input{ch/two}` moves to `parts/one.tex`; only `main.tex` changes.
- `test_moved_main_file_updates_what_it_names`: `main.tex` → `src/main.tex`: `\input{ch/one}` and `\includegraphics{fig/a}` need no change (the build also searches the project root); `\addbibresource{refs.bib}` → `../refs.bib`; `\bibliography{refs}` and `\bibliographystyle{mine}` (with `mine.bst` in the project) are unfixable; `\bibliographystyle{plain}` is ignored.
- `test_main_in_subfolder_target_outside`: `src/main.tex`, `src/one.tex` → `shared/one.tex`: `\input{one}` → `../shared/one`, `\include{one}` → `shared/one`.
- `test_graphicspath_entry_follows_its_folder`: `\graphicspath{{figures/}}` and `\includegraphics{plot}`, `figures` → `assets/figures`: one edit, `assets/figures/`; the image line is untouched.
- `test_image_moved_out_of_graphicspath_folder`: `figures/plot.png` → `old/plot.png`: `\includegraphics{plot}` → `old/plot`.
- `test_magic_root_is_relative_to_its_own_file`: `ch/one.tex` with `% !TEX root = ../main.tex` → `parts/deep/one.tex`: `../../main.tex`.
- `test_other_file_would_be_found`: `plot.pdf` moves away while `plot.png` stays: the line now finds the wrong file, so it is still an edit, `figures/plot`.
- `test_extension_written_out_when_the_short_name_is_ambiguous`: `plot.png` moves into `figures/`, which already holds `plot.pdf`: `figures/plot.png`.
- `test_replaced_file_is_not_listed`: `new/plot.png` replaces `figures/plot.png`; `\includegraphics{figures/plot}` gives nothing, `\includegraphics{new/plot}` → `figures/plot`.
- `test_two_mains_needing_different_text_is_unfixable`; `test_two_mains_agreeing_is_one_edit`.
- `test_special_characters_unfixable` (each of `% # $ & ~ ^ { }`); `test_space_or_comma_in_bibliography_unfixable`.
- `test_name_the_encoding_cannot_hold_is_unfixable` (Latin-1 source, target folder `图`).
- `test_style_files_are_listed_never_edited` (a logo named in `t.cls`, a file in `d.tikz`).
- `test_commented_reference_ignored`; `test_escaped_percent_is_not_a_comment`.
- `test_macro_names_are_counted_not_guessed`: `\input{\dir/x}` and `\input{#1}` give `macro_paths == 2`.
- `test_reference_five_inputs_deep_is_updated`; `test_inputs_that_loop_end`.
- `test_file_no_main_reaches`: looked up from its own folder, then the project root.
- `test_apply_edits_changes_only_the_names`: two edits on one line; everything else is identical.

- [ ] **Step 2: Run them and see them fail**

Run: `.venv\Scripts\python -m pytest -q tests/backend/test_refs.py`
Expected: FAIL, no module `studio.analysis.refs`.

- [ ] **Step 3: Implement `refs.py`**

The rule for each reference, in each main file that reaches its file:

```
hit      = lookup(name, files before the move)          # None: it was already broken, ignore
expected = hit if hit in replaced else moved_path(hit)
if lookup(name, files after the move, from the main file's new folder) != expected:
    the reference needs new text that looks up to `expected` in every such main file, else it is unfixable
```

- Lookup order and extensions are section 5.3's: bibliography files and styles from the main file's folder only; the rest from that folder, then the project root; images then through each `\graphicspath` folder. Compare case-folded; write names in the disk's case.
- Which files a main reaches: follow `input`, `include` and `subfile` references before the move, to any depth, visiting each file once (`MAX_INPUT_DEPTH` is 3 and would miss deeper chapters).
- Update `graphicspath` refs first and look images up with the updated entries. An entry keeps its trailing `/`.
- New text: relative to the main file's new folder, `../` allowed except for `include` (project-root path) and `bibliography` (unfixable). Try without the extension if it was omitted, then with it; the first that looks up to `expected` wins.

- [ ] **Step 4: Run the tests and see them pass**

Same command, then `tests/backend/test_roots.py tests/backend/test_deps.py`. Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat: work out which references a file move breaks"`

---

### Task 2: Planning a move

**Files:**
- Create: `backend/studio/files/move.py`
- Modify: `backend/studio/errors.py`
- Test: `tests/backend/test_move_plan.py` (new)

**Interfaces:**
- Consumes: Task 1; `resolve_in_project`, `canonical_rel`, `validate_name`; `build_tree`; `is_cloud_only`; `decode`; `list_drafts`; `list_pending` (`agent/changes.py`); `list_main_files`, `detect_roots`; `classify`; `_free_name` (`upload.py`).
- Produces, in `move.py`:
  - `MAX_FULL_PATH = 259`
  - `OnClash = Literal["replace", "keep_both", "skip"]`
  - `@dataclass(frozen=True) class Item: src: str; dst: str`
  - `@dataclass(frozen=True) class Clash: src: str; dst: str; can_replace: bool; why_not: str | None`
  - `@dataclass(frozen=True) class Block: code: Literal["unsaved", "window_silent", "agent_change", "build", "path_too_long", "link", "read_only"]; path: str | None; only_updates: bool`
  - `@dataclass(frozen=True) class MovePlan: items: tuple[Item, ...]; replaced: frozenset[str]; clashes: tuple[Clash, ...]; blocked: tuple[Block, ...]; paths: PathPlan; hashes: dict[str, str]; cloud_only: tuple[str, ...]; moved_styles: tuple[str, ...]; token: str`. `hashes` covers every file to be edited or replaced.
  - `plan_move(conn, paths: AppPaths, project: Project, items: list[Item], on_clash: dict[str, OnClash], unsaved: frozenset[str] = frozenset(), silent: bool = False, building: bool = False) -> MovePlan`
- In `errors.py`: `MoveChanged` (`move_changed`, 409), `MoveBlocked` (`move_blocked`, 409), `MoveIncomplete` (`move_incomplete`, 500).

- [ ] **Step 1: Write the failing tests**

- `test_items_inside_a_selected_folder_are_dropped`; `test_item_already_there_is_dropped` (an empty plan is valid).
- `test_items_must_share_one_destination_folder`: `InvalidRequest` when two items go to different folders.
- `test_folder_into_itself_refused` (also a deeper folder, and with different case): `InvalidRequest`.
- `test_case_only_rename_is_not_a_clash` (file and folder).
- `test_clash_file`: `Clash(..., can_replace=True)`; `replace` puts the target in `replaced`; `keep_both` gives `plot (2).png`; `skip` drops the item.
- `test_clash_folder_and_mixed_cannot_replace`; `replace` for them raises `InvalidRequest`.
- `test_two_items_with_the_same_name_clash`: the second one, and `keep_both` avoids both names.
- `test_cannot_replace` for a main file, an unsaved file, a file with a draft and one with a pending agent change: `why_not` names the reason.
- `test_leftover_draft_at_destination_is_a_clash`: no file there, `can_replace=False`; also a draft below a moved folder's destination.
- `test_unsaved_moved_file_blocks` (also inside a moved folder): `only_updates=False`.
- `test_unsaved_or_drafted_file_to_edit_blocks_updates_only`; `test_leftover_draft_of_moved_file_does_not_block`.
- `test_agent_change_over_an_edited_line_blocks_updates_only`; a pending change elsewhere in that file does not block. Place the change with `_locate`.
- `test_path_limit`: a file inside a moved folder reaching 259 passes and 260 blocks; an already longer path that gets shorter passes.
- `test_links_blocked`: a junction as an item, and as the destination folder.
- `test_cloud_only_tex_is_not_read`: with `is_cloud_only` patched true for one file and `Path.read_bytes` patched to fail on it, the plan lists it in `cloud_only`.
- `test_unreadable_or_binary_tex_is_skipped`: no exception.
- `test_token_changes_with_content_and_choices`; the same inputs give the same token.

- [ ] **Step 2: Run them and see them fail**

Run: `.venv\Scripts\python -m pytest -q tests/backend/test_move_plan.py`. Expected: FAIL, no module.

- [ ] **Step 3: Implement `plan_move`**

It writes nothing. The token is the SHA-256 of a sorted JSON of the final items, `replaced`, the edits and `hashes`. Main files are `list_main_files` plus `detect_roots`. A pending clash leaves its item out of the path plan, so the preview after the user's choice is the real one.

- [ ] **Step 4: Run the tests and see them pass**, then the fast set.

- [ ] **Step 5: Commit**

`git commit -m "feat: plan a file move with its clashes, blocks and path updates"`

---

### Task 3: Applying a move, with undo

**Files:**
- Modify: `backend/studio/files/move.py`, `backend/studio/projects/profiles.py` (`follow_rename`), `backend/studio/files/drafts.py`, `backend/studio/session.py`
- Test: `tests/backend/test_move_apply.py` (new), `tests/backend/test_move_real.py` (new, marker `tex`), `tests/backend/test_profiles.py`

**Interfaces:**
- Consumes: Task 2; `record`; `_save_lock`, `recent_writes`; `atomic_write_bytes`; `encode`; `_rename_retrying` (`registry.py`); `_tx` (`profiles.py`).
- Produces:
  - `@dataclass(frozen=True) class MoveResult: moves: tuple[Item, ...]; edited: tuple[tuple[str, str], ...]; main_files_moved: bool; kept_aside: tuple[str, ...]`. `edited` is (new path, hash).
  - `apply_move(conn, paths: AppPaths, project: Project, plan: MovePlan, update_paths: bool) -> MoveResult`
  - `follow_move(conn, project_id: str, src: str, dst: str) -> bool` in `move.py`: moves the rows of `root_files` (through `follow_rename`), `history_entries`, `agent_changes`, `build_inputs` (`UPDATE OR REPLACE`) and `problems.file` (this project's builds), for a file or a folder; true when a main file moved.
  - `move_draft(paths, project_id: str, src: str, dst: str) -> None` in `drafts.py`; refuses to overwrite.
  - `move_session_paths(paths, project_id: str, moves: list[tuple[str, str]]) -> bytes | None` in `session.py`; returns the previous file bytes for undo.

- [ ] **Step 1: Write the failing tests**

`test_move_apply.py`, with a `state(project, conn, paths)` helper returning every file's bytes, every row of the five tables, the drafts and the session file:
- `test_move_file_everything_follows`: `ch/one.tex` with two history entries, a leftover draft, a pending agent change, a build input, a stored problem and a session tab moves to `parts/one.tex`; each is found at the new path and none at the old; the agent change can be undone there with `changes.undo`.
- `test_move_folder_everything_follows`: the same, one level down.
- `test_moved_main_file_keeps_id_profiles_and_selection`.
- `test_move_onto_path_of_a_missing_main_file`: Review Focus 1.
- `test_update_paths_writes_exactly_the_edits`: a CRLF Latin-1 file with a byte-exact expected result; a `before_move` history entry holds the old bytes; the new hash is in `recent_writes`.
- `test_edited_file_that_also_moves`: the edit lands at the new path.
- `test_move_only_changes_no_text`.
- `test_replace_source_goes_to_history` and `test_replace_other_goes_to_recycle_bin` (patched `send2trash`); a failing Recycle Bin keeps the move and names the file in `kept_aside`.
- `test_case_only_rename_file_and_folder`.
- `test_failure_at_each_step_restores_everything`: parametrised over a failure injected in history recording, setting aside, the 2nd of 3 renames, the 2nd edit, the database update, the draft move and the session write; `state()` afterwards equals `state()` before, except for added `before_move` history rows, which are removed too.
- `test_locked_file_undoes_the_move` (`share_lock` on the 2nd item): `FileLocked` naming that file, and `state()` unchanged.
- `test_failed_undo_says_where_files_are`: `MoveIncomplete` with `detail["files"] == [{"path": old, "now": new}]`.

`test_move_real.py` (`@pytest.mark.tex`, parametrised over the three engines): a project with `main.tex`, two chapters, `\graphicspath`, images and `refs.bib` builds; the chapters and images are moved with updates; it builds again; the `.fls` inputs equal the first build's, mapped by `moved_path`. A second case moves `main.tex` into `src/` with `\addbibresource`, using Biber.

- [ ] **Step 2: Run them and see them fail**

Run: `.venv\Scripts\python -m pytest -q tests/backend/test_move_apply.py tests/backend/test_profiles.py`. Expected: FAIL, no `apply_move`.

- [ ] **Step 3: Implement**

Order as in section 5.2, under `_save_lock`. Each step pushes its reverse onto a list before the next starts; on any exception the list runs backwards, collecting its own failures. The database changes stay in one open transaction that commits after the draft and session files are written. Replaced source files, whose bytes are in History, are deleted from their aside name at the end; others go to the Recycle Bin. `follow_rename` first deletes a `root_files` row at the destination whose file is missing, when a main file moves onto it.

- [ ] **Step 4: Run the tests and see them pass**

Same command; then the fast set; then `.venv\Scripts\python -m pytest -q -m tex tests/backend/test_move_real.py`. Expected: PASS. If `../` in `\input` or a project-root `\include` does not build, stop and report it: section 5.3 depends on both.

- [ ] **Step 5: Commit**

`git commit -m "feat: apply a file move as one operation that undoes itself on failure"`

---

### Task 4: Move routes and asking the windows

**Files:**
- Create: `backend/studio/api/routes_move.py`
- Modify: `backend/studio/api/app.py` (router), `backend/studio/api/routes_files.py` (`rename` becomes a one-item move)
- Test: `tests/backend/test_routes_move.py` (new), `tests/backend/test_routes_files.py`

**Interfaces:**
- Consumes: Tasks 2 and 3; `LiveWindows.windows_for`, `LiveWindows.request`; `BuildManager.run_if_no_build`, `busy_projects`; `_main_files_changed`; `lifecycle.working()`.
- Produces:
  - `POST /projects/{id}/files/move/preview` `{items: [{from, to}], on_clash: {<from>: "replace"|"keep_both"|"skip"}}` → `{items, clashes: [{from, to, can_replace, why_not}], edits: [{path, line, before, after}], unfixable: [{path, line, text, reason}], unchecked: {macro_paths, cloud_only, moved_styles}, blocked: [{code, path, only_updates}], token}`
  - `POST /projects/{id}/files/move`, the same body plus `update_paths: bool, token: str` → `{moves: [{from, to}], edited: [{path, hash}], kept_aside: [..], unchecked}`
  - `POST /projects/{id}/file/rename`: body and 200 answer unchanged.
  - Event `files.moved` `{project_id, moves: [{from, to}], edited: [{path, hash}]}`
  - Request to windows: `LiveWindows.request(project_id, "unsaved", {"project_id": id}, windows, WINDOW_TIMEOUT_S)`, published as `agent.unsaved_request`; the answer is `{unsaved: [path]}`.

- [ ] **Step 1: Write the failing tests**

- `test_preview_changes_nothing`; `test_move_then_event` (one `files.moved`, `projects.changed` only when a main file moved).
- `test_changed_file_after_preview_is_move_changed` (409 `move_changed`); `test_item_gone_after_preview`: a 4xx typed error, and nothing moved (Review Focus 4).
- `test_unresolved_clash_refused`; `test_blocked_move_refused` (409 `move_blocked`, `detail.blocked`); a block with `only_updates` lets `update_paths: false` through.
- `test_build_running`: the preview lists `build`; the move answers 409 `conflict`.
- `test_window_reports_unsaved` and `test_silent_window_blocks`: fake windows as in `test_agent_window_edits.py`; no window means no wait.
- `test_windows_are_asked_before_the_build_lock`: a window's answer route works while the move waits for it.
- `test_rename_keeps_history_and_agent_changes` (today's gap); the existing rename tests still pass.
- `test_paths_outside_the_project_refused` (`..`, absolute, reserved names) for `from` and `to`.

- [ ] **Step 2: Run them and see them fail.** Run: `.venv\Scripts\python -m pytest -q tests/backend/test_routes_move.py tests/backend/test_routes_files.py`

- [ ] **Step 3: Implement.** The move route asks the windows, then inside `run_if_no_build` plans again, compares the token and applies.

- [ ] **Step 4: Run the tests and see them pass**, then the fast set.

- [ ] **Step 5: Commit**

`git commit -m "feat: routes for previewing and making a move; rename keeps history"`

---

### Task 5: Every window follows a move

**Files:**
- Create: `frontend/src/stores/editorMoves.ts`, `frontend/src/stores/editorMoves.test.ts`
- Modify: `frontend/src/stores/editor.ts` (`retarget`), `frontend/src/agent/requests.ts`, `frontend/src/agent/store.ts`, `frontend/src/stores/build.ts`, `frontend/src/api/types.ts`
- Test: also `frontend/src/stores/editor.test.ts`

**Interfaces:**
- Consumes: the event and window request of Task 4.
- Produces: `files.moved` and `agent.unsaved_request` in `StudioEvent`; types `MovePreview`, `MoveResult` matching Task 4; `retarget(from, to)` now moves unsaved tabs too; `useAgent.getState().retargetOutside(from, to)`.

- [ ] **Step 1: Write the failing tests**

- `files.moved retargets clean, unsaved and kept closed tabs`: text, cursor and scroll kept; `active` follows. This replaces "never unsaved ones" in `editor.test.ts`.
- `an unsaved tab's draft goes to the new path`: the pending draft of the old path is dropped, one is sent for the new path, and the old path's draft is deleted.
- `a deleted event before files.moved is put right` and `a deleted event after it changes nothing`.
- `an edited file's clean tab reloads with no outside marks`; `one with unsaved typing is marked as changed on disk`.
- `another project's move is ignored`.
- `problems shown for the moved file open it at its new path`.
- `the unsaved request is answered with open and kept closed unsaved paths`; `a request for other windows is not answered`.
- `pending agent changes are read again after a move`.

- [ ] **Step 2: Run them and see them fail.** Run: `npm --prefix frontend test -- --run src/stores src/agent`

- [ ] **Step 3: Implement.** `editorMoves.ts` subscribes once, as `editorDisk.ts` does.

- [ ] **Step 4: Run the tests and see them pass**, then the whole frontend suite.

- [ ] **Step 5: Commit**

`git commit -m "feat: open tabs, drafts and agent marks follow a moved file in every window"`

---

### Task 6: Selecting several items

**Files:**
- Create: `frontend/src/screens/editor/useTreeSelection.ts`, `frontend/src/screens/editor/useTreeSelection.test.ts`
- Modify: `frontend/src/screens/editor/FileTree.tsx`, `FileTree.module.css`, `frontend/src/components/Menu.tsx`
- Test: `frontend/src/screens/editor/FileTree.test.tsx`, `frontend/src/components/Menu.test.tsx`

**Interfaces:**
- Produces: `useTreeSelection(visible: string[])` → `{selected: ReadonlySet<string>; focused: string | null; pick(path, {ctrl?, shift?}); focus(path); extend(delta: 1 | -1); moveFocus(delta: 1 | -1); toggleFocused(); all(); one(path); rename(from, to)}`; `topItems(paths: Iterable<string>): string[]`, which drops anything inside another selected folder.

- [ ] **Step 1: Write the failing tests**

- Hook: click, Ctrl+click on and off, Shift+click range from the anchor in both directions, Shift+arrows growing and shrinking, Ctrl+arrows then Ctrl+Space, Ctrl+A, Escape; a path that leaves the tree leaves the selection.
- Tree: `aria-multiselectable="true"`; `aria-selected` on each selected row; one row with `tabIndex=0`; "3 items selected" in a `role="status"` region; Ctrl+click does not open a file; a plain click does.
- Right-click on a selected row keeps the selection, on another selects that one; with several, Open, Rename, Set as main file and Show in Explorer are disabled, **Delete** posts every top item in one `paths` list after a dialog titled "Delete 3 items?", and **Copy path** copies one path per line.
- The existing FileTree tests pass unchanged.

- [ ] **Step 2: Run them and see them fail.** Run: `npm --prefix frontend test -- --run src/screens/editor/FileTree.test.tsx src/screens/editor/useTreeSelection.test.ts`

- [ ] **Step 3: Implement** (`Menu` disables only the whole menu today: add a `disabled` flag to `MenuItem`, with `aria-disabled` and a test in `Menu.test.tsx`).

- [ ] **Step 4: Run the tests and see them pass.**

- [ ] **Step 5: Commit**

`git commit -m "feat: select several items in the file tree"`

---

### Task 7: Moving in the tree

**Files:**
- Create: `frontend/src/screens/editor/MoveFiles.tsx`, `MoveFiles.module.css`, `MoveFiles.test.tsx`
- Modify: `frontend/src/screens/editor/FileTree.tsx`, `FileTree.module.css`, `AddFiles.tsx` (export `ClashDialog` with a `canReplace` flag and `whyNot` text)
- Test: `FileTree.test.tsx`, `AddFiles.test.tsx`

**Interfaces:**
- Consumes: Tasks 4 to 6; `Picker`; `notify`.
- Produces: `useMoveFiles(projectId: string, reload: () => Promise<void>)` → `{move(paths: string[], folder: string): Promise<void>; rename(path: string, to: string): Promise<void>; busy: boolean; dialog: ReactNode}`; `MOVE_TYPE = "application/x-mylatex-paths"`.

- [ ] **Step 1: Write the failing tests**

- `a move with nothing to ask posts preview then move` and shows no dialog.
- `clashes are asked one at a time, then previewed again`, with "Apply to all remaining clashes"; Replace is absent when `can_replace` is false and the reason shows.
- `the preview dialog lists each line` with path, line number, before and after; **Move and update** sends `update_paths: true`, **Move only** `false`, **Cancel** sends nothing. Not-fixable lines are in their own list with reasons.
- `a block on updates only disables Move and update and says why`; `any other block shows its message and no move button`; each refusal's exact text.
- `move_changed previews again`; `move_incomplete shows a dialog listing where each file is, which stays until closed`.
- `the notice names what could not be checked`, only when the dialog was not needed.
- Drag: a row's drag carries `MOVE_TYPE`; over a folder the label reads "Move to figures/" and `dropEffect` is `move`; Explorer files still read "Copy to figures/", use `copy` and upload; a folder and the folders inside it refuse the drag; the empty area means the top folder; a closed folder opens after 800 ms; a drag from another project's window is refused.
- Keyboard: **Move to…** opens the Picker titled "Move to…" with the top folder first and without the selected folders or anything inside them; choosing moves; the result is announced; focus lands on the moved item.
- F2 rename goes through `useMoveFiles().rename` with the dialog titled "Rename one.tex"; a taken name shows the existing error in place.

- [ ] **Step 2: Run them and see them fail.** Run: `npm --prefix frontend test -- --run src/screens/editor`

- [ ] **Step 3: Implement.** `MOVE_TYPE`'s data is JSON `{project_id, paths}`. During a drag the browser hides the data, so the dragged paths are also kept in a module variable for the "not into itself" check. Remove `FileTree`'s own `rename` request, its unsaved check and its `retarget` call; the `files.moved` event does that work.

- [ ] **Step 4: Run the tests and see them pass**, then the whole frontend suite and `npm --prefix frontend run build`.

- [ ] **Step 5: Commit**

`git commit -m "feat: move files in the tree by drag or Move to…, with path updates"`

---

## Part B: Importing a ZIP

### Task 8: Checking a ZIP

**Files:**
- Create: `backend/studio/projects/zipcheck.py`
- Create: `tests/backend/zipcorpus.py` (builds the corpus; no ZIP is committed)
- Modify: `backend/studio/errors.py` (`ZipRefused`: `zip_refused`, 422)
- Test: `tests/backend/test_zipcheck.py` (new)

**Interfaces:**
- Produces, in `zipcheck.py`:
  - `@dataclass(frozen=True) class ZipLimits: zip_bytes = 512 * MiB; file_bytes = 512 * MiB; total_bytes = 2 * GiB; entries = 20_000; ratio = 200; ratio_from_bytes = 10 * MiB; spare_bytes = 100 * MiB; index_bytes = 64 * MiB; path_chars = 259`
  - `@dataclass(frozen=True) class ZipFileEntry: info: zipfile.ZipInfo; rel: str`
  - `@dataclass(frozen=True) class ZipPlan: files: tuple[ZipFileEntry, ...]; folders: tuple[str, ...]; total_bytes: int; has_tex: bool; guessed_name: str | None`. `rel` is after the single top folder is dropped; `guessed_name` is an example of a name read as code page 437.
  - `check_zip(zf: zipfile.ZipFile, longest_base: int, limits: ZipLimits = ZipLimits()) -> ZipPlan`
  - `open_zip(f: BinaryIO, limits: ZipLimits = ZipLimits()) -> zipfile.ZipFile`: refuses on the end record's entry count or index size before the index is loaded, and turns every `zipfile` and decoding error into `ZipRefused`.
  - `ZipRefused.detail = {"reason": <code>, "entries": [up to 10 names], "limit": int | None}`, with codes `not_a_zip`, `damaged`, `too_large`, `too_many`, `file_too_large`, `ratio`, `bad_path`, `bad_name`, `link`, `encrypted`, `method`, `duplicate`, `path_too_long`, `disk_space`.

- [ ] **Step 1: Write the corpus and the failing tests**

`zipcorpus.py`: `BAD: dict[str, tuple[Callable[[], bytes], str]]`, case name → (builder, expected code); fields Python won't write are patched into the bytes.

| Code | Cases |
|---|---|
| `bad_path` | `/etc/x`, `C:/x`, `C:x`, `\\srv\share\x`, `../x`, `a/../../x`, `..\x`, `a\..\..\x`, `a//b`, `./x` |
| `bad_name` | `aux.tex`, `a/NUL`, `com1.log`, `x:stream`, `a?.tex`, `a.`, `a `, `dir /x`, a null in the name, a control character |
| `link` | a symlink entry; a symlink followed by a file "inside" it; a device entry; a Windows reparse attribute |
| `encrypted` | the ordinary flag bit; the strong-encryption bit |
| `method` | bzip2, LZMA, an unknown number |
| `duplicate` | `a.tex` twice; `Fig.png` and `fig.png`; `Dir/a` and `dir/b`; `a` and `a/b` |
| `ratio` | 11 MiB of zeros, deflated |
| `too_large`, `file_too_large`, `too_many`, `path_too_long`, `disk_space` | one just over each, with lowered limits |
| `damaged` | overlapping entries; a truncated file; an index larger than the file; a UTF-8 flag on invalid bytes |
| `not_a_zip` | an empty file; a PDF header; random bytes |

Tests:
- `test_corpus_refused[...]`: the expected code and the offending name.
- `test_just_under_each_limit_passes`.
- `test_entry_count_is_refused_before_the_index_is_read` (`ZipFile` patched to fail if constructed).
- `test_longest_base_decides_path_length`: Review Focus 5.
- `test_single_top_folder_dropped`: one level only; with `__MACOSX/` beside it; not when a file sits beside the folder; a ZIP holding only one folder with one file.
- `test_extras_left_out`: `__MACOSX/…`, `.DS_Store`, `Thumbs.db` at any depth; `.latexmkrc` and `.gitignore` kept; a bad path inside `__MACOSX` still refuses the ZIP.
- `test_names`: UTF-8 flagged; UTF-8 without the flag; code page 437 (`guessed_name` set); the Unicode path extra field (0x7075) used when its checksum matches; ASCII never sets `guessed_name`.
- `test_backslash_separators_are_folders`: `a\b.tex` → `a/b.tex`.
- `test_at_most_ten_names_listed`.

- [ ] **Step 2: Run them and see them fail.** Run: `.venv\Scripts\python -m pytest -q tests/backend/test_zipcheck.py`

- [ ] **Step 3: Implement.** Names come from `ZipInfo.orig_filename` (before Python cuts at a null or changes separators), each part through `validate_name`. Overlap: sort by `header_offset`; an entry's header and data must end by the next one's start. Rules run in the table's order in section 3.6 and the first broken rule reports all its offenders.

- [ ] **Step 4: Run the tests and see them pass.**

- [ ] **Step 5: Commit**

`git commit -m "feat: check a ZIP against a malicious corpus before anything is unpacked"`

---

### Task 9: Unpacking and the import route

**Files:**
- Create: `backend/studio/projects/importzip.py`, `backend/studio/api/routes_import.py`
- Modify: `backend/studio/projects/registry.py` (extract the parent and name checks of `create_project` as `check_new_folder(conn, paths, parent: Path, name: str) -> Path`; no behaviour change), `backend/studio/api/app.py` (router, `app.state.imports`, sweep at startup), `backend/studio/errors.py` (`ImportCancelled`: `import_cancelled`, 409; `ImportBusy`: `import_busy`, 409)
- Test: `tests/backend/test_importzip.py`, `tests/backend/test_routes_import.py` (new)

**Interfaces:**
- Consumes: Task 8; `_register`, `_rename_retrying`, `adopt_orphan_drafts`; `lifecycle.working()`; `watch.ensure`; `project_out`.
- Produces:
  - `import_zip(conn, paths: AppPaths, source: BinaryIO, parent: Path, name: str, *, confirm_no_tex: bool, cancelled: Callable[[], bool], progress: Callable[[int, int], None], limits: ZipLimits = ZipLimits()) -> tuple[Project, str | None]` (the project and `guessed_name`)
  - `sweep_imports(paths: AppPaths) -> None`
  - `POST /projects/import-zip?parent_path&name&import_id&confirm_no_tex=false`, raw body → 201 `{project: ProjectOut, guessed_name}`; `POST /projects/import-zip/{import_id}/cancel` → 204
  - Event `import.progress` `{import_id, done_bytes, total_bytes}`, at most 5 a second.

- [ ] **Step 1: Write the failing tests**

`test_importzip.py`, where `beside()` lists the location's entries:
- `test_import_gives_the_same_bytes`, including an empty folder; trust `restricted`; one candidate becomes the main file, several give none.
- `test_no_tex_asks_first`: `NoTexFiles` with nothing written; with `confirm_no_tex` it imports.
- `test_existing_name_refused` (also an empty folder, and a file); `test_name_taken_while_unpacking`: refused, and the other folder is untouched.
- `test_corpus_leaves_nothing[...]`: every `BAD` case; `beside()` and the folder above are unchanged and no project is registered.
- `test_lying_sizes_stop_at_the_real_count`: understated declared sizes stop at the limits, by bytes written.
- `test_wrong_checksum_leaves_nothing`.
- `test_cancel_while_unpacking`, `test_disk_full_while_unpacking` (a patched write raising `ENOSPC` → `DiskFull`), `test_register_fails`: nothing left.
- `test_sweep_removes_noted_folder`; `test_sweep_leaves_others`: a folder that isn't noted, a noted path whose name doesn't match, a junction, a missing drive.
- `test_location_rules`: a relative path, the app's own folders and a folder inside another project are refused as for `create_project`.

`test_routes_import.py`: bad name or location refused before the body is read; a body over the limit gives 413; cancel during upload and during unpacking; a second import gives 409 `import_busy`; the slot is free again after each failure; progress events; the watcher is started.

- [ ] **Step 2: Run them and see them fail.** Run: `.venv\Scripts\python -m pytest -q tests/backend/test_importzip.py tests/backend/test_routes_import.py`

- [ ] **Step 3: Implement**

The temporary folder is `.mylatex-import-<8 hex>` and its note is `<data>/imports/<8 hex>.json`, written before the folder is made. `longest_base` is the longer of the temporary and final folder paths. Each file is copied in 1 MiB chunks, checking its own size, the total, the ratio and `cancelled` per chunk, and created with mode `xb` through `resolve_in_project`. The upload spools to a temporary file as `upload` does. A dropped connection sets the same cancel flag as the route.

- [ ] **Step 4: Run the tests and see them pass**, then `test_registry.py` and the fast set.

- [ ] **Step 5: Commit**

`git commit -m "feat: import a ZIP as a new Restricted project"`

---

### Task 10: The Import ZIP dialog

**Files:**
- Create: `frontend/src/screens/projects/ImportZipDialog.tsx`, `ImportZipDialog.test.tsx`, `frontend/src/screens/projects/MainFileStep.tsx` (the `main` stage moved out of `OpenFolderFlow.tsx`, unchanged in look and wording)
- Modify: `OpenFolderFlow.tsx`, `ProjectList.tsx`, `frontend/src/App.tsx`, `frontend/src/api/client.ts`, `frontend/src/api/types.ts`
- Test: `ProjectList.test.tsx`, `ProjectDialogs.test.tsx`

**Interfaces:**
- Consumes: Task 9.
- Produces: `api.postFile<T>(path, file: Blob, signal?: AbortSignal)`; `<ImportZipDialog file onClose onOpened />`; `ProjectList` prop `onImportZip: (file: File) => void`; `<MainFileStep project candidates onClose onOpened />`.

- [ ] **Step 1: Write the failing tests**

- **Import ZIP…** shows in the header (icon only when narrow, with its `aria-label`) and in the empty state; it opens a file input with `accept=".zip"`; choosing the same file twice works.
- The name starts as the file name without `.zip`, with characters Windows refuses replaced by `_`; the location starts as the default project folder; the Restricted note shows.
- Import posts the file with the encoded parameters; "Uploading…" then "Unpacking…" with the percentage from `import.progress`; another import's events are ignored.
- Cancel while running calls the cancel route and aborts, and the dialog closes; Escape does the same.
- `target_exists` and a refused name show under the Name field; `no_tex_files` shows the no-TeX question, and **Import anyway** sends the file again with `confirm_no_tex=true`.
- `zip_refused` shows one plain sentence per reason code and lists the names; an unknown code shows the backend's message.
- One main file opens the project; several show `MainFileStep`; a `guessed_name` gives a notice.
- The existing OpenFolderFlow tests pass unchanged.

- [ ] **Step 2: Run them and see them fail.** Run: `npm --prefix frontend test -- --run src/screens/projects`

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the tests and see them pass**, then the whole frontend suite and the build.

- [ ] **Step 5: Commit**

`git commit -m "feat: Import ZIP on the project list"`

---

### Task 11: The real app, and the documents

**Files:**
- Modify: `tests/backend/ui/test_journeys.py`, `test_window_sizes.py`, `tests/backend/test_onedrive_real.py`, `docs/superpowers/project-status.md`, `README.md` (one line each for moving and Import ZIP)
- Create: `docs/superpowers/plans/2026-12-23-phase-2d-ledger.md` (kept from Task 1 on; finished here)

- [ ] **Step 1: Write the journeys**

```python
def test_j9_move_files_and_update_paths(studio, edge_factory, tmp_path):
    # main.tex inputs one and two, and shows plot.png; a second window has one.tex open
    # Ctrl+click one.tex and two.tex, drag onto chapters/ -> the dialog lists 2 lines -> Move and update
    # main.tex on disk holds \input{chapters/one}; the second window's tab is still open, not "deleted"
    # keyboard only: focus plot.png, open its menu, Move to..., type "fig", Enter, Move and update
    # compile -> "Built at"; the PDF shows both chapters

def test_j10_import_a_zip(studio, edge_factory, tmp_path):
    # a ZIP with one top folder, main.tex and a latexmkrc; set the file input; Import
    # the editor opens, the trust control says Restricted, the latexmkrc banner shows, the build succeeds
    # a ZIP holding ../evil.tex -> the refusal names it; nothing beside the location
```

Window sizes: the project list with the new button, the import dialog and the move dialog with 30 long lines pass `layout_faults` at every size in the file.

`test_kill.py`'s way of ending the backend is reused for one test: kill it while unpacking, start it again, and no temporary folder and no project remain.

- [ ] **Step 2: Build the frontend and run the browser tests**

Run: `npm --prefix frontend run build`, then `.venv\Scripts\python -m pytest -q -m browser tests/backend/ui`
Expected: PASS, J1 to J10 (J3 opt-in), the kill tests and the window sizes.

- [ ] **Step 3: Write, but do not run, the OneDrive test**

`test_moving_a_cloud_only_file_keeps_it_cloud_only` (marker `onedrive`, throwaway folder): free up a file, move it with `apply_move`, and assert that `is_cloud_only` is still true. Ask the user before running it with `--run-onedrive`. If it fails, report it: section 3.4 promises otherwise.

- [ ] **Step 4: Run everything once more**

The fast set; `.venv\Scripts\python -m pytest -q -m tex tests/backend/test_move_real.py tests/backend/test_build_integration.py`; the frontend suite. Record the counts in the ledger.

- [ ] **Step 5: Update the status and finish the ledger**

`project-status.md`: a "Phase 2d, files" row (branch, tasks, counts). The ledger: what was built, rulings, deferred findings, the assumed limits (2 GiB, 200:1, 100 MiB) and whether the OneDrive test has run.

- [ ] **Step 6: Commit**

`git commit -m "test: journeys J9 and J10, layout and kill checks; docs: 2d status and ledger"`

The whole-branch review follows. The merge, `scripts/release_check.py` (run by the user) and the release wait for the user's word and follow `docs/releasing.md`.
