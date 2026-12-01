# OneDrive-Synced Project Folders Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** "Free up space" sticks in open projects, a file OneDrive can't fetch gives a clear message, and OneDrive conflict copies are explained, comparable and removable.

**Architecture:** One new backend module, `studio/files/cloud.py`, holds the cloud-only check, the message and the conflict-copy rule. The watcher, the read path, the build's problem list, root detection and the tree route call it. The frontend maps the new error code, and shows one notice per conflict copy, with a Compare dialog built on the existing `Merge` view.

**Tech Stack:** Python 3.14, FastAPI, watchfiles, pytest; React 19, TypeScript, Zustand, CodeMirror 6 (`@codemirror/merge`), Vitest.

**Spec:** `docs/superpowers/specs/2026-11-30-onedrive-design.md` (approved 2026-11-30)

## Global Constraints

- Cloud-only means `os.stat(p).st_file_attributes & 0x400000` (`FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS`); a stat that fails, or no `st_file_attributes`, means not cloud-only.
- Nothing MyLaTeX does on its own may read a cloud-only file. Reading happens only when the user opens or builds.
- Message, exact (`{name}` is the file name, not the path): `{name} is only in OneDrive and couldn't be downloaded. Start OneDrive or check your connection, then try again.`
- New error: `CloudFileUnavailable`, code `cloud_file_unavailable`, status 503, detail `{"path": rel_path}`.
- Conflict copy: `<stem>-<COMPUTERNAME>.<ext>` or `<stem>-<COMPUTERNAME>-<n>.<ext>` (n = digits), with `<stem>.<ext>` in the same folder, COMPUTERNAME from `os.environ["COMPUTERNAME"]`, compared without regard to case. Unset, empty or all-digit COMPUTERNAME: no copies.
- A conflict copy goes to the Recycle Bin only on the user's click, through the existing `POST /projects/{id}/file/trash`.
- No change to lock retries (`RETRY_DELAYS_S`) and no change to OneDrive settings.
- Project rules: tests never touch the user's LaTeX folders; real-TeX and real-OneDrive runs only from PowerShell; no MiKTeX installs or setting changes; interface copy and patterns follow the Plan 4 interface rules (memory `plan4-ui-design`).

## Review Focus

1. A file freed up while it is open in a tab with unsaved edits: the tab keeps its text and shows no "changed by another program" mark (Task 1 test `test_freeing_up_space_publishes_nothing`).
2. A cloud-only file deleted or added (OneDrive pulling a new file from another device): the tree still refreshes (Task 1 test `test_cloud_only_add_still_refreshes_tree`).
3. An ordinary name like `chapter-1.tex` next to `chapter.tex` is never a conflict copy, even when the computer is named `1` (Task 3 test `test_ordinary_suffixes_are_not_copies`).
4. A failed build whose inputs are all on the device gets no OneDrive problem; a successful build never gets one (Task 2 tests).
5. A non-cloud `OSError` while reading (`EINVAL` on an ordinary file) still behaves as today (Task 2 test `test_other_os_errors_unchanged`).

---

### Task 1: Cloud-only check and the watcher

**Files:**
- Create: `backend/studio/files/cloud.py`
- Modify: `backend/studio/files/watcher.py` (`_handle`, around the `path.read_bytes()` call)
- Test: `tests/backend/test_cloud.py`, `tests/backend/test_watcher.py`

**Interfaces:**
- Produces: `RECALL_ON_DATA_ACCESS = 0x400000`; `is_cloud_only(path: Path) -> bool`; `unavailable_message(name: str) -> str` (the exact message above).

- [ ] **Step 1: Write the failing tests.** In `test_cloud.py`: `test_is_cloud_only_reads_the_recall_attribute`, which monkeypatches `os.stat` to return an object with `st_file_attributes = 0x500020` (true) and `0x20` (false); `test_is_cloud_only_false_when_stat_fails` (a missing path gives false); `test_unavailable_message`, asserting the exact string for `"chap.tex"`. In `test_watcher.py`, using the existing watcher test helpers, with `studio.files.watcher.is_cloud_only` patched to return true for one path:
  - `test_freeing_up_space_publishes_nothing`: a `modified` change on the cloud-only file publishes no `file.changed` and never calls `read_bytes` (patch `Path.read_bytes` to fail the test if it is called for that path).
  - `test_cloud_only_add_still_refreshes_tree`: an `added` change on a cloud-only file publishes `file.tree_changed` and does not read it.
- [ ] **Step 2: Run** `.\.venv\Scripts\python -m pytest -q tests/backend/test_cloud.py tests/backend/test_watcher.py` (PowerShell). Expected: the new tests fail (import error / read called).
- [ ] **Step 3: Implement** `cloud.py`, and in `_handle`, before the read: if `path.exists()` and `is_cloud_only(path)`, set `tree_changed` when `seen` holds `added` or `deleted`, then `continue`.
- [ ] **Step 4: Run** the same command. Expected: all pass.
- [ ] **Step 5: Commit** `feat(onedrive): the watcher never downloads cloud-only files`.

### Task 2: Clear message when OneDrive can't fetch a file

**Files:**
- Modify: `backend/studio/errors.py` (add `CloudFileUnavailable` after `FileLocked`)
- Modify: `backend/studio/files/save.py` (`_with_lock_retry`)
- Modify: `backend/studio/files/cloud.py` (add `unfetched_inputs`)
- Modify: `backend/studio/build/manager.py` (`_run_one`, after `problems = self._parse(...)` and the `no_pdf`/`tool_exit` block)
- Modify: `frontend/src/stores/editor.ts` (`open`, the `catch` near line 245)
- Test: `tests/backend/test_save.py` (or the existing read/save test file), `tests/backend/test_cloud.py`, `tests/backend/test_build_manager.py`, `frontend/src/stores/editor.test.ts`

**Interfaces:**
- Consumes: `is_cloud_only`, `unavailable_message` (Task 1).
- Produces: `CloudFileUnavailable`; `unfetched_inputs(project_root: Path, root_rel: str) -> list[str]`, which returns project-relative POSIX paths: the root, plus each `scan_inputs` name in the root's text (when readable), resolved from the root's folder with `.tex` added when the name has no suffix, keeping only files that exist inside the project and are cloud-only. Order: root first, then input order, no duplicates.

- [ ] **Step 1: Write the failing tests.**
  - Read path: `test_cloud_read_failure_is_cloud_file_unavailable`: `Path.read_bytes` raises `OSError(22, "Invalid argument")` and `is_cloud_only` is true. `read_text` raises `CloudFileUnavailable` with `detail == {"path": "chap.tex"}` and the exact message.
  - `test_other_os_errors_unchanged`: the same `OSError` with `is_cloud_only` false propagates as `OSError`, not as `CloudFileUnavailable`.
  - `unfetched_inputs`: `main.tex` reads `\input{chap}` and `\include{sub/two}`; with `chap.tex` cloud-only it returns `["chap.tex"]`; with nothing cloud-only it returns `[]`; with the root cloud-only and unreadable it returns `["main.tex"]`.
  - Build manager, with the existing fake runner: `test_failed_build_names_cloud_only_inputs` (a failed build with `unfetched_inputs` patched to `["chap.tex"]` has a problem `Problem("error", "cloud_file_unavailable", "chap.tex", None, <message>)`); `test_successful_build_adds_no_cloud_problem` (a PDF is produced, so the patch is never consulted); `test_failed_build_without_cloud_files_unchanged`.
  - Frontend: opening a file whose read rejects with `ApiError` code `cloud_file_unavailable` sets the error to exactly `Couldn't open chap.tex: it's only in OneDrive and couldn't be downloaded. Start OneDrive or check your connection, then try again.`
- [ ] **Step 2: Run** the backend tests (PowerShell) and `npx vitest run src/stores/editor.test.ts` in `frontend`. Expected: the new tests fail.
- [ ] **Step 3: Implement.**
  - `_with_lock_retry` catches `OSError` that is not `PermissionError` and not `FileNotFoundError`. If `is_cloud_only(target)`, it raises `CloudFileUnavailable(unavailable_message(target.name), {"path": target.name})`; otherwise it re-raises unchanged. `read_text` then sets `detail["path"]` to the project-relative path: catch and re-raise with `rel_path`.
  - In `_run_one`, when the build has an error, or no new PDF, append one problem per `unfetched_inputs(prep.project_root, prep.root)` entry, with `message=unavailable_message(Path(f).name)`.
  - In `editor.ts`, map `cloud_file_unavailable` to the `why` text in Step 1.
- [ ] **Step 4: Run** the same commands. Expected: all pass.
- [ ] **Step 5: Commit** `feat(onedrive): say when OneDrive can't fetch a file`.

### Task 3: Recognise conflict copies (backend)

**Files:**
- Modify: `backend/studio/files/cloud.py` (add `conflict_copies`)
- Modify: `backend/studio/analysis/roots.py` (`detect_roots`: skip copies)
- Modify: `backend/studio/api/routes_files.py` (`tree`: add `conflict_copies` to the response)
- Modify: `frontend/src/api/types.ts` (`TreeOut.conflict_copies`)
- Test: `tests/backend/test_cloud.py`, `tests/backend/test_roots.py`, `tests/backend/test_routes_files.py` (or the existing tree-route test file)

**Interfaces:**
- Produces: `conflict_copies(rel_paths: Iterable[str], computer: str | None = None) -> list[tuple[str, str]]`, which returns `(copy, original)` project-relative POSIX pairs sorted by copy. `computer=None` reads `os.environ.get("COMPUTERNAME", "")`. The tree response gains `"conflict_copies": [{"copy": str, "original": str}]`; `TreeOut` gains `conflict_copies: { copy: string; original: string }[]`.

- [ ] **Step 1: Write the failing tests.**
  - `test_conflict_copy_pairs`: paths `main.tex`, `main-LAPTOP7.tex`, `sub/a.bib`, `sub/a-laptop7-2.bib` with `computer="LAPTOP7"` give `[("main-LAPTOP7.tex", "main.tex"), ("sub/a-laptop7-2.bib", "sub/a.bib")]`.
  - `test_copy_without_original_is_not_a_copy`: `x-LAPTOP7.tex` alone gives `[]`.
  - `test_ordinary_suffixes_are_not_copies`: `chapter.tex` and `chapter-1.tex` give `[]` with `computer="LAPTOP7"`, and also with `computer="1"`: Windows doesn't allow all-digit computer names, so an all-digit or empty `computer` gives no copies at all.
  - `test_detect_roots_skips_conflict_copies` (COMPUTERNAME monkeypatched): `main.tex` and `main-LAPTOP7.tex` both hold `\documentclass`; `detect_roots` returns only `main.tex`, and `choose_root` picks it.
  - The tree route test: the response's `conflict_copies` equals `[{"copy": "main-LAPTOP7.tex", "original": "main.tex"}]`.
- [ ] **Step 2: Run** them (PowerShell). Expected: fail.
- [ ] **Step 3: Implement** with one regex per call, built from `re.escape(computer)`: `^(?P<stem>.+)-<computer>(?:-\d+)?(?P<ext>\.[^.]+)$`, case-insensitive, and the original checked in the same set of paths. The tree route collects file paths from the built tree.
- [ ] **Step 4: Run** them. Expected: pass.
- [ ] **Step 5: Commit** `feat(onedrive): recognise OneDrive conflict copies`.

### Task 4: Conflict-copy notice and Compare (frontend)

**Files:**
- Create: `frontend/src/screens/editor/ConflictCopies.tsx`, `frontend/src/screens/editor/ConflictCopies.test.tsx`
- Modify: `frontend/src/screens/editor/ConflictView.tsx` (export `Merge`; add optional `diskLabel?: string`, default `` `${name} on disk` ``)
- Modify: `frontend/src/screens/editor/EditorScreen.tsx` (render `<ConflictCopies>` with the other editor banners, after the build notice)

**Interfaces:**
- Consumes: `TreeOut.conflict_copies` (Task 3); `Merge` from `ConflictView.tsx`; `Banner`, `Dialog`, `Button`; `api.get('/projects/{id}/raw' or '/file')` for both texts; `POST /projects/{id}/file/trash` with `{ paths: [copy] }`.
- Produces: `ConflictCopies({ projectId, copies, onTrashed }: { projectId: string; copies: { copy: string; original: string }[]; onTrashed: () => void })`.

- [ ] **Step 1: Write the failing tests** in `ConflictCopies.test.tsx`, with the existing `mockApi`:
  - One copy renders a banner (kind `warning`) reading exactly `OneDrive kept a conflicting copy of main.tex (main-LAPTOP7.tex).`, with a `Compare…` button and a Dismiss button.
  - Dismiss hides that banner for the rest of the session, and the other copies' banners stay.
  - `Compare…` opens a dialog titled `Compare main.tex with OneDrive's copy` that shows both texts, read-only, and has the buttons `Move copy to Recycle Bin` and `Close`.
  - `Move copy to Recycle Bin` posts `{ paths: ["main-LAPTOP7.tex"] }` to the trash route, closes the dialog and calls `onTrashed`. A failure shows the API message inside the dialog and keeps it open.
- [ ] **Step 2: Run** `npx vitest run src/screens/editor/ConflictCopies.test.tsx` in `frontend`. Expected: fail.
- [ ] **Step 3: Implement.** In `EditorScreen`, pass the tree's `conflict_copies`; `onTrashed` calls the tree's `reload`. Merge labels: `mineLabel="OneDrive's copy"`, `diskLabel={original}`.
- [ ] **Step 4: Run** the test, then the whole frontend suite (`npx vitest run`) and `npx tsc --noEmit`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(onedrive): notice and compare for conflict copies`.

### Task 5: Real OneDrive check and docs

**Files:**
- Create: `tests/backend/test_onedrive_real.py` (marker `onedrive`, registered in `pyproject.toml` markers and excluded in `addopts` like `recycle_bin`)
- Modify: `docs/superpowers/project-status.md` (OneDrive and the three earlier pre-publish fixes recorded as done)

- [ ] **Step 1: Write the opt-in test** `test_watcher_leaves_freed_up_file_cloud_only`. It skips unless `%OneDrive%` is set and the OneDrive app is running. It creates `%OneDrive%\mylatex-test-<random>` with one file, waits up to 90 s for `attrib +U -P` to make it cloud-only, runs the real `WatchManager` on the folder for 8 s, then asserts the file is still cloud-only. It sends the folder to the Recycle Bin in a `finally`.
- [ ] **Step 2: Run it** from PowerShell with `-m onedrive`. Expected: pass. Before Task 1 it would fail, as found on 2026-11-30.
- [ ] **Step 3: Run the full suites** (PowerShell): `.\.venv\Scripts\python -m pytest -q tests/backend`, and `npx vitest run` in `frontend`. Expected: all pass.
- [ ] **Step 4: Update `project-status.md`** and commit `docs: OneDrive folders done`.
