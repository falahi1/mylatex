# Plan 4b: Interface Recovery and Management Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete the interface: project Rename, Duplicate, Remove and Delete; the Unsaved work screen; file history; the Settings screen; adding files from Explorer; and the remaining banners and notices.

**Architecture:** Builds on Plan 4a's frontend (`frontend/src`), stores and components without changing their interfaces. One small backend addition (Task 4).

**Tech Stack:** As Plan 4a. No new npm packages expected; any addition follows Plan 4a's licence rule.

**Spec:** `docs/superpowers/specs/2026-11-08-interface-design.md` (binding). Prerequisite: Plan 4a merged to `main`.

## Before execution: needs your approval

Create the worktree `.claude/worktrees/plan-4b-interface` from `main` after Plan 4a is merged.

## Global Constraints

Plan 4a's Global Constraints apply unchanged. In addition:
- Destructive buttons are never the default and always say what happens (§8). Deletions go to the Recycle Bin through the backend only.
- Delete and Remove from list never discard drafts unless the user ticks the checkbox (`discard_drafts=true`).

## Review Focus

Most likely first. Each is pinned by the named test.

1. Renaming a project whose PDF is open in a reader: "Nothing was renamed" with the locked file named; the project keeps working (Task 1, `rename refused keeps the dialog open with the locked file named`).
2. Deleting a project that has unsaved drafts: the button stays disabled until the checkbox is ticked, and nothing is sent before (Task 1, `delete with drafts needs the discard checkbox`).
3. Dropping 20 files where 5 clash: one question with "apply to all", and the summary counts written, replaced and skipped (Task 5, `add files: one clash question for the batch`).
4. Restoring an old version while the file has unsaved edits: the app asks first, and the unsaved edits are kept as a draft until the user decides (Task 3, `history restore with unsaved edits asks first`).
5. Typing an interface font that isn't installed: the app keeps the default and says so under the field (Task 4, `settings: unknown installed font falls back and says so`).

---

## File structure

```
frontend/src/screens/projects/ProjectRow.tsx           Modify: Rename, Duplicate, Remove, Delete menu items
frontend/src/screens/projects/ManageDialogs.tsx        Create: Rename, Remove, Delete dialogs (+ test)
frontend/src/screens/unsaved/UnsavedWork.tsx           Create (+ test)
frontend/src/screens/editor/HistoryTab.tsx             Create (+ test)
frontend/src/screens/editor/HistoryView.tsx            Create (+ test)
frontend/src/screens/settings/SettingsScreen.tsx       Create: shell, nav, search, scope switch (+ test)
frontend/src/screens/settings/sections/*.tsx           Create: Appearance, General, Editor, Compile, Preview, Tex, Project, About
frontend/src/screens/settings/fontCheck.ts             Create: isFontAvailable(name) (+ test)
frontend/src/screens/editor/AddFiles.tsx               Create: drop target, Add files…, clash dialog (+ test)
frontend/src/components/Notices.tsx                    Create: bottom-right notices (+ test)
frontend/src/App.tsx                                   Modify: settings and unsaved screens, remaining banners
backend/studio/api/routes_app.py                       Modify: POST /app/open-log, POST /app/open-data-dir
tests/backend/test_app_open_routes.py                  Create
```

---

### Task 1: Rename, Duplicate, Remove from list, Delete

**Files:** `ProjectRow.tsx`, `ManageDialogs.tsx` (+ test); `ProjectList.tsx` (F2)

**Interfaces:**
- Consumes: `POST /projects/{id}/rename` `{name}` (errors `file_locked` with the locked path in `detail`, `conflict` while a build runs, `target_exists`); `POST /projects/{id}/duplicate`; `GET /projects/{id}/stats` → `{file_count, total_bytes}`; `GET /projects/{id}/drafts`; `DELETE /projects/{id}?mode=forget|delete&discard_drafts=` (errors `has_drafts`, `trash_unavailable`, `file_locked`). Check the exact codes in `backend/studio/errors.py` before mapping them.
- Produces: `<RenameDialog project onDone>`, `<RemoveDialog project onDone>`, `<DeleteDialog project onDone>`; menu items in §7's order; F2 opens Rename for the selected row.

Copy: §8 rows Rename, Rename refused, Remove from list, Delete. Duplicate has no dialog: it calls duplicate, reloads the list and selects the new row.

- [ ] **Step 1: Failing tests:**
  - `rename: before/after preview of folder, PDF folder and name`
  - `rename refused keeps the dialog open with the locked file named` ("Nothing was renamed…")
  - `rename while building: says it waits for the build or Stop`
  - `duplicate: no dialog, new row selected`
  - `remove: "Your files stay where they are"; with drafts the button is disabled until the checkbox is ticked`
  - `delete with drafts needs the discard checkbox`
  - `delete: shows path, file count and size; Cancel is focused; trash_unavailable shows "Nothing was deleted"`
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass. Step 5: web-design-guidelines; fix.**
- [ ] **Step 6: Commit** (`feat: rename, duplicate, remove and delete projects`).

---

### Task 2: Unsaved work screen and restore after Locate

**Files:** `UnsavedWork.tsx` (+ test); `ProjectList.tsx` (header button with count); `restore.ts` (Plan 4a) for Locate

**Interfaces:**
- Consumes: `GET /drafts` (all projects, including orphans and missing folders); `POST /projects/{id}/drafts/check` for status lines; `DELETE /projects/{id}/draft?path=`; `POST /dialog/folder`, `POST /projects/{id}/relink`; `POST /projects/open` for an orphan's recorded folder.
- Produces: `<UnsavedWork onBack>` screen (§9 copy: status lines and actions per row); `Unsaved work N` button in the project list header (hidden at 0).

- [ ] **Step 1: Failing tests:**
  - `unsaved work: grouped by project with the four status lines`
  - `unsaved work: Discard asks, then deletes only that draft`
  - `unsaved work: Copy text copies the draft`
  - `unsaved work: orphan drafts offer "Open this folder", which registers the recorded folder`
  - `locate: after relinking a missing project, its drafts go through the restore check`
  - `project list: Unsaved work count matches the drafts and hides at 0`
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass. Step 5: web-design-guidelines; fix.**
- [ ] **Step 6: Commit** (`feat: unsaved work screen`).

---

### Task 3: File history

**Files:** `HistoryTab.tsx`, `HistoryView.tsx` (+ tests); `EditorScreen.tsx`, `stores/editor.ts`

**Interfaces:**
- Consumes: `GET /projects/{id}/history?path=` → `[{id, rel_path, size, created_at, reason}]` newest first; `GET /projects/{id}/history/{entry}` → `{content, encoding, eol, warnings, created_at}`; `POST /projects/{id}/history/{entry}/restore` `{base_hash}` → `{hash, history_id}` (409 `conflict` when the file changed).
- Produces: the History tab lists versions of the active file grouped by day ("Today", "Yesterday", dates), with time and size, and the current file at the top; choosing one sets tab `state: "history"` with `{entryId}`, rendered read-only by `HistoryView` with the §9 header and Restore this version, Copy text, Back to current.

- [ ] **Step 1: Failing tests:**
  - `history: versions grouped by day with size, newest first`
  - `history: viewing a version is read-only with the header copy`
  - `history: restore saves with the current base hash and refreshes the tab`
  - `history restore with unsaved edits asks first` ("Your unsaved edits stay as a draft…": Restore anyway keeps the draft; Cancel does nothing)
  - `history: restore conflict opens the conflict view`
  - `history: empty state for a file with no saved versions`
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass. Step 5: web-design-guidelines; fix.**
- [ ] **Step 6: Commit** (`feat: file history`).

---

### Task 4: Settings screen

**Files:** `SettingsScreen.tsx`, `sections/*.tsx`, `fontCheck.ts` (+ tests); `App.tsx`; backend `routes_app.py`, `tests/backend/test_app_open_routes.py`

**Interfaces:**
- Consumes: `GET/PATCH /settings`, `GET/PATCH /projects/{id}/settings` (each value `{value, source: "default" | "global" | "project", warning?}`; a project PATCH with `null` removes the override); `GET /tex/status?refresh=true`; `POST /tex/packages/refresh-database`; `PATCH /projects/{id}` `{trust, default_root}`.
- Produces backend: `POST /app/open-log` (opens `logs\studio.log`, 404 when absent) and `POST /app/open-data-dir`, both through a `_open_path` seam that tests replace.
- Produces: `<SettingsScreen scope="all" | "project" onBack>`; `isFontAvailable(name): boolean` (compares rendered text widths of the name with two generic fallbacks).

Layout and copy: §11; sections and their settings keys:

| Section | Keys / content |
|---|---|
| Appearance | `editor.theme`, `ui.font`, `ui.scale`, `editor.font`, `editor.font_size`, live preview |
| General | `general.default_project_dir`, `general.output_root` |
| Editor | `editor.tab_width`, `editor.wrap`, `editor.autosave` |
| Compile | `compile.default_engine`, `compile.timeout_s`, `compile.memory_mb`, `compile.auto_compile` |
| Preview | `preview.default_zoom` |
| TeX | tools table, auto-install (read only), package list + Refresh, `tex.bin_dir`, Re-check |
| This project | main file, engine, trust, and every key with `project_override` |
| About and logs | version, data folder (Open), Show log |

- [ ] **Step 1: Failing tests:**
  - backend `test_open_log_and_data_dir` (seam records the paths; missing log → 404)
  - `settings: every setting shows its source; Reset sends the default; Override and Reset to <value> in project scope`
  - `settings: search filters settings across sections`
  - `settings: Esc and Back return to the previous screen`
  - `settings: appearance changes apply at once and in other windows (settings.changed)`
  - `settings: unknown installed font falls back and says so`
  - `settings: TeX page shows tools, auto-install read only, Re-check shows the time of the last check`
  - `settings: trust choices with the shell escape warning`
  - `compile menu: Compile settings opens Settings in This project scope at Compile`
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass. Step 5: web-design-guidelines; fix.**
- [ ] **Step 6: Commit** (`feat: settings screen`).

---

### Task 5: Add files

**Files:** `AddFiles.tsx` (+ test); `FileTree.tsx` (drop target, header button)

**Interfaces:**
- Consumes: `PUT /projects/{id}/upload?path=<rel>&on_clash=ask|replace|keep_both|skip` with the raw file body → `{path, outcome: "written" | "replaced" | "skipped"}`; with `ask`, a clash returns the clash error (check the code in `errors.py`, expected `target_exists`).
- Produces: dropping files from Explorer on a folder row (or the tree's empty area for the project root) uploads into that folder; **Add files…** opens the browser file picker; one clash dialog per batch: Replace, Keep both, Skip, with "Apply to all remaining clashes"; a notice summarises "N added, N replaced, N skipped".

- [ ] **Step 1: Failing tests:**
  - `add files: drop on a folder uploads into it`
  - `add files: one clash question for the batch` (with apply to all)
  - `add files: too-large file shows the limit and continues with the rest`
  - `add files: summary notice counts`
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass. Step 5: web-design-guidelines; fix.**
- [ ] **Step 6: Commit** (`feat: add files from Explorer`).

---

### Task 6: Remaining banners and notices

**Files:** `Notices.tsx` (+ test); `App.tsx`

**Interfaces:**
- Consumes: `GET /app/status` `notices[]` with codes `database_restored`, `database_reset`, `backup_failed`, `old_data_folder` (detail `{path}`); `tex.status` `package_db_ok`; `build.finished` for projects not shown in this window.
- Produces: banners of §12 marked 4b, one at a time by priority; notices bottom right that fade after 6 s (paused on hover and focus), `aria-live="polite"`, with **Switch to it**.

- [ ] **Step 1: Failing tests:**
  - `banners: package list missing offers Refresh`
  - `banners: database_restored and database_reset copy, dismissible`
  - `banners: old data folder offers Show folder`
  - `banners: only the highest-priority banner shows`
  - `notices: a build finishing in another project shows a notice with Switch to it; none for this window's project`
  - `notices: fade after 6 s, not while hovered or focused`
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass. Step 5: web-design-guidelines; fix.**
- [ ] **Step 6: Commit** (`feat: remaining banners and notices`).

---

### Task 7: Whole-app checks

- [ ] **Step 1:** Frontend tests and build pass; backend fast set passes.
- [ ] **Step 2:** Impeccable `audit`, then `polish`, on every screen (report first; fix P0 and P1; list the rest in the ledger). No init, no live mode.
- [ ] **Step 3:** With the user's go-ahead, a manual pass on a copy of a real project: rename, duplicate, delete the copy (Recycle Bin), add files, restore a history version, change appearance settings in two windows.
- [ ] **Step 4:** Update `docs/superpowers/project-status.md`; commit (`docs: Plan 4b status`).
