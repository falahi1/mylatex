# Phase 2d: Files (design)

Date: 2026-12-23. Status: approved by the user (2026-12-23). Behaviour marked "(decided with the user)" was settled on 2026-12-23; calls marked "(Claude's call)" are for the user to check.

Part of Phase 2 as split in `2026-12-18-phase-2-split-design.md`. Covers FR-P7 (import ZIP archives safely) and FR-F3 (move, drag and drop, multi-select) of `2026-11-01-local-latex-studio-design.md`, its ZIP rules (C.6), journey J5, risk R18, and the Phase 2 acceptance row "Malicious ZIP corpus rejected".

## 1. Intent

Projects arrive as ZIPs (Overleaf, a journal template, a co-author) and grow untidy. Today a ZIP has to be unpacked in Explorer first, with no safety checks, and files can only be reorganised one Rename at a time or outside the app. Either way the `\input` and `\includegraphics` lines that name a moved file break, and its History is left behind under the old name.

2d opens a ZIP safely as a new Restricted project, and moves one or many files in the tree by mouse or keyboard without losing work or, where the app can tell, breaking the build.

## 2. Goals, non-goals, anti-goals

Goals:
- Select several items in the tree and move them, with the mouse or only the keyboard.
- A move offers to update the paths that name the moved files.
- Everything the app keeps about a file follows it: tabs, history, leftover drafts, pending agent changes, main file and profiles, unused marks.
- A failed move is undone. A failed or cancelled import leaves nothing behind.
- A malicious ZIP is refused before any of its content is written.

Non-goals:
- Dependency view (FR-F4), project-wide search (FR-F5), anything from 2b or 2e.
- Recovery of a move cut short by a crash or power cut (section 4). Since 2026-12-24 the next start names such a move in a banner.
- Merging two folders; copying inside the tree; moving between projects; dragging out to Explorer; an Undo button for a completed move.
- A move tool for agents.
- Formats other than ZIP; exporting ZIPs; opening a ZIP by dropping it on the project list. A ZIP dropped on the file tree is still copied in as a file, as today.

Anti-goals (a failure even if it technically works):
- A user's file is lost or overwritten without a History entry or a Recycle Bin copy.
- A `.tex` file is changed without the user seeing the exact change first.
- A path is "updated" to name a different file, or a build that worked before breaks because of an update.
- A ZIP writes outside its new folder, or opens as Trusted.
- Something dragging can do that the keyboard cannot.

## 3. What the user sees and does

### 3.1 Selecting several items (decided with the user)

- Ctrl+click adds or removes an item; Shift+click selects the visible range. A plain click selects one item and opens it, as today.
- Keyboard: Shift+Up/Down extends, Ctrl+Up/Down moves the focus without selecting, Ctrl+Space toggles, Ctrl+A selects every visible item, Escape returns to one item.
- The tree declares `aria-multiselectable`, each row has `aria-selected`, and changes in the number selected are announced.
- (Claude's call) Right-clicking a selected item acts on the whole selection; right-clicking another item selects it first. With several items selected the menu offers **Move to…**, **Delete** and **Copy path**; the one-item commands (Open, Rename, Set as main file and the rest) are disabled. Delete still asks once, naming the count.
- (Claude's call) If a folder and something inside it are both selected, the folder counts once.

### 3.2 Moving (decided with the user)

- **Drag** a selected item to a folder: the whole selection moves. Dropping on a file means its folder; dropping on the empty area means the project's top folder. The target is highlighted with the label "Move to figures/". Resting on a closed folder for 0.8 s opens it (Claude's call). Escape cancels.
- **Dragging in from Explorer still copies**, with the label "Copy to figures/". The two are told apart by the drag's own data type, never by position or a modifier key.
- **Move to…** in the right-click menu opens a searchable folder list (the existing Picker), including the top folder. It does everything dragging does, and its result is announced to screen readers.
- A folder is never offered itself or a folder inside it, and cannot be dropped there. Links cannot be moved or used as targets.
- Dropping items where they already are does nothing.

If no path breaks and no name clashes, the move happens at once. Otherwise one dialog shows everything before anything changes:

```
Move 2 items to figures/

3 lines name these files:
 main.tex:14   \includegraphics{plot}
            →  \includegraphics{figures/plot}
 ...
Paths built by macros can't be checked.

[Move and update]  [Move only]  [Cancel]
```

- **Move and update** moves the files and changes exactly the lines shown. **Move only** changes no text. (decided with the user)
- Lines the app can see will break but cannot safely rewrite are listed separately, each with its reason (section 5.3).
- If nothing needs the dialog but something could not be checked (a macro-built path, a cloud-only `.tex` file, a moved `.sty` or `.cls`), the notice after the move says so in one line (Claude's call).

### 3.3 Name clashes (decided with the user)

- Files: **Replace**, **Keep both** (`plot (2).png`) or **Skip**, with "Apply to all remaining clashes", as when adding files. The choice comes before the path preview, because it changes the new names.
- A folder whose name is taken, or a file whose name is taken by a folder: **Keep both** or **Skip** only. Folders are never merged.
- (Claude's call) Two selected items with the same name from different folders also clash; the second one asks.
- A replaced text file goes to History, any other to the Recycle Bin, as when adding files.
- (Claude's call) Replace is unavailable for a main file, and for a file with unsaved edits, a draft or pending agent changes; the dialog says why. Keep both and Skip remain.
- (Claude's call) A name with no file but with a leftover draft (its file was deleted while it had unsaved work) counts as taken: **Keep both** or **Skip** only, so neither draft is lost.

### 3.4 When a move is refused

Nothing moves, and the message names the file:

| Case | What happens |
|---|---|
| Unsaved edits in a moved file, in any window (decided with the user) | "Save chapter1.tex first, then move." Tabs closed with their unsaved edits kept count too |
| Another MyLaTeX window does not answer when asked about unsaved edits (Claude's call) | "Another MyLaTeX window isn't responding. Close it or try again." |
| Unsaved edits or a draft in a file whose lines would change | Same message for **Move and update**; **Move only** stays available |
| An agent's pending change covers a line that would change (Claude's call) | "Keep or undo the agent's change in main.tex first"; **Move only** stays available |
| A build is running or queued (decided with the user) | "Wait for the build to finish, or stop it." |
| A file is locked by another program (decided with the user) | Short retries, then everything is undone |
| The new path is too long (decided with the user) | Refused before moving. Limit: 259 characters for any moved file's full path, Windows' `MAX_PATH` of 260 less its ending null. Applied even where Windows long paths are on, since not every TeX tool handles them (assumption). An item whose path gets shorter is always allowed |
| Something changed since the preview | The preview is worked out again and shown again |

If undoing also fails, a dialog that stays open lists where each affected file now is.

**OneDrive cloud-only files** move without being downloaded, and a cloud-only `.tex` file is not read to look for paths; the user is told which ones (decided with the user).

### 3.5 What follows a file

| Kept by the app | After the move |
|---|---|
| Open tabs, recently closed tabs and stored window sessions | Follow in every window, with cursor and scroll position. Never shown as deleted |
| History | Follows. If a file was replaced, both histories are listed under the name, by date |
| Leftover draft of a file no window has open | Follows |
| Pending agent changes | Follow; Keep and Undo still work |
| Main file and its profiles, selection | Follow (exists for rename today) |
| "Unused" marks | Follow (`build_inputs` rows) |
| Problems of finished builds | Follow, so clicking one opens the file at its new place (Claude's call) |
| Tabs of files whose paths were updated | Reload quietly with the new lines, not marked as another program's changes (Claude's call); the old text is in History |
| The PDF already shown | Stays. Jumps between PDF and source for a moved file work again after the next compile (Claude's call) |

**Rename uses the same operation (decided with the user).** This fixes today's gap where a renamed file leaves its history and pending agent changes behind. Rename therefore also offers to update paths, with the same dialog titled "Rename" (Claude's call). Renaming to a taken name is refused, as today.

### 3.6 Importing a ZIP

All of section 3.6 is Claude's call, within the main spec's rules, except where the spec is named.

**Import ZIP…** sits beside Open folder and New project on the project list, and in its empty state. It opens the browser's file chooser for one `.zip`, then:

```
Import ZIP

File      thesis-main.zip  (14.2 MB)
Name      [ thesis-main            ]
Location  [ …\Documents\LaTeX      ] [Change…]

The project opens as Restricted: it can't run shell
commands or its own latexmkrc until you trust it.

[Cancel]  [Import]
```

- The name starts as the ZIP's own name. The location starts as the default project folder. An existing folder of that name is never used, even if empty: the name field says to choose another.
- Progress shows "Uploading", then "Unpacking". **Cancel** works through both. Once the finished folder takes its final name the import is complete and Cancel is no longer offered.
- If everything in the ZIP is inside one top-level folder, that folder is dropped and its contents become the project. Only one level is dropped.
- `__MACOSX/`, `.DS_Store` and `Thumbs.db` are left out. Everything else is kept, including dot-files.
- The project then opens as Open folder does: one main file is chosen automatically, several ask, none asks "This ZIP has no .tex files. Import anyway?" (asked before unpacking). A `latexmkrc` shows the usual Restricted banner (J5).
- The ZIP itself is never changed or deleted, and ZIPs inside it are left packed.

**A ZIP is refused as a whole** if any entry breaks a rule; no entry is quietly skipped or renamed. The message says what is wrong and names up to 10 entries:

| Rule | Limit or check |
|---|---|
| ZIP size | 512 MiB (the existing limit for one added file) |
| Total unpacked size | 2 GiB (assumption) |
| One unpacked file | 512 MiB (matches the limit for one added file) |
| Entries, folders included | 20,000 (the file tree's existing limit) |
| Compression ratio | Over 200:1 for any file larger than 10 MiB unpacked (assumption: text rarely passes 20:1, blank images can pass 100:1) |
| Paths (spec) | Absolute, drive or network paths, `..`, and any name the app's own name rules refuse: reserved device names, `: * ? " < > \|`, control characters, ending in a dot or space |
| Links and special files (spec) | Any entry that is not an ordinary file or folder |
| Encrypted entries (spec) | Any |
| Compression method | Anything but stored or deflate |
| Clashing names | Two entries with the same name, names differing only in case (Windows cannot hold both), or a file used as a folder |
| Path length | Over 259 characters once in place; the message suggests a shorter name or location |
| Damage | Bad structure, wrong checksum, overlapping entries, sizes that differ from those declared |
| Disk space | Less free space than the unpacked total plus 100 MiB (assumption) |

**Names that are not marked as UTF-8:** read as UTF-8 if the bytes are valid UTF-8, otherwise as the ZIP standard's old default (code page 437). In the second case a notice after import says some names may look wrong and gives an example.

## 4. Approaches

**Broken paths: offer to update them (chosen by the user, 2026-12-23).** Rejected: only listing the affected lines, which never edits text but means many manual edits when a figures folder moves.

**How a move is built: one backend operation (chosen by the user, 2026-12-23).** It checks everything first, then does it all, and undoes everything on a failure. Its known weak spot is a crash or power cut mid-move, which can leave it half done. Rejected: the same plus a recovery record on disk, which closes that gap at the cost of recovery code that is hard to test; and calling today's rename once per file from the tree, the least to build, which stops halfway on a failure and works out path updates against a half-moved project.

**ZIP: check, unpack to a temporary folder beside the destination, rename into place (one sensible way, shown to the user).** Rejected: unpacking straight into the final folder, which cannot promise a clean result after a failure or cancel. The temporary folder is beside the destination, not in the system temp folder, so that the last step is one rename on the same drive.

**ZIP by browser upload, not a native file dialog (Claude's call).** It reuses the Add files upload path and needs no new dialog process.

## 5. How it is built

### 5.1 API

- `POST /projects/{id}/files/move/preview` `{items: [{from, to}], on_clash: {from: "replace" | "keep_both" | "skip"}}`. `to` is the full new path, so rename is a one-item move. Returns `{clashes, edits: [{path, line, before, after}], unfixable: [{path, line, text, reason}], unchecked: {macro_paths, cloud_only, unread, moved_styles, mentions: [{path, line, text}]}, blocked, token}`. It changes nothing. `blocked` separates reasons that stop any move from those that stop only the updates.
- `POST /projects/{id}/files/move` with the same body plus `update_paths` and `token`. The token stands for the resolved plan and the content hash of every file to be edited. If either no longer matches, the answer is a conflict and the frontend previews again. Unresolved clashes are refused.
- `POST /projects/{id}/file/rename` stays, implemented as a one-item move without path updates.
- `POST /projects/import-zip` (reserved in the main spec) takes the ZIP as a raw streamed body, like the upload route, with name, location, an import id and `confirm_no_tex` as parameters. Name, location and overlap rules are checked before the body is read. A cancel route takes the import id; a dropped connection cancels too. Progress is an event carrying the import id.
- New event `files.moved` `{project_id, moves: [{from, to}], edited: [{path, hash}]}`, published after success. `edited` lets a window reload those files itself, because the watcher stays silent about the app's own writes.

### 5.2 The move operation

First, every open window of the project is asked for its unsaved paths, open or kept after closing (section 3.4), before any lock is taken. The rest runs inside `run_if_no_build` and the save lock, so no build or save overlaps it. Order:

1. Check every item, clash, limit and hash again.
2. Record History for each file to be edited or, if text, replaced (reason `before_move`).
3. Rename replaced files aside, then rename each item into place, with the retry waits `_rename_retrying` uses.
4. Write the path edits at the files' new locations, through the atomic write, keeping encoding and line endings.
5. In one database transaction, update `root_files`, `history_entries`, `agent_changes`, `build_inputs` and `problems.file`; rename the draft files (the path is in both the file name and the JSON) and the stored session tabs; commit.
6. Send replaced non-text files to the Recycle Bin. If only this fails, the move stands and the file set aside is kept and named in a notice, as uploads do.
7. Publish `files.moved` and, if a main file moved, `projects.changed`.

A failure in steps 2 to 5 reverses the steps already done, in reverse order; edited files get their exact original bytes back.

- **Unsaved edits** are what the windows report, by a request and answer as agent edits use (`LiveWindows.request`, 3 s limit). Drafts alone are not enough: they lag typing by up to 5 s. A draft no window reports is a leftover and follows its file. If typing starts in the instant between the answer and the move, `retarget` carries that unsaved tab, text included, to the new path.
- **Case-only renames** keep working, for files and folders.
- **Watcher:** a move also appears as deleted and added events, in any order relative to `files.moved`. A window that already marked a tab as deleted puts it right when `files.moved` arrives. The window doing the move and the others use the same `retarget`.
- Moves need a location on the same drive; a target reached through a link is refused.

### 5.3 Finding and updating paths

A reference needs an update when it **found a project file before the move and would find a different file, or none, after it**. That one rule covers a moved chapter and a moved main file. After **Replace**, a line that already named the replaced file now finds the new one; that is what Replace is for, so it is not listed (Claude's call).

- **Searched:** every `.tex` file in the project, whole file, comments ignored, and so is text that is only shown, where it is properly closed: `\verb`, `\lstinline` and `\mintinline`, and the environments `verbatim`, `verbatim*`, `Verbatim`, `lstlisting`, `minted` and `comment` (unless the project defines a `comment` environment of its own): `\input{}`, `\include{}`, `\includeonly{}` (written exactly like the matching `\include`), `\subfile{}`, `\includegraphics{}`, `\bibliography{}`, `\addbibresource{}`, each `\graphicspath` folder, and `% !TEX root`. The existing scanners give names only; the new code also needs each name's position, and shares their patterns.
- **How a name is looked up:** as the build does. `\input`, `\include`, `\subfile` and images: the main file's folder, then the project root, then, for images, each `\graphicspath` folder; an image named without its extension is tried one extension at a time over all those places, as graphicx does. Bibliography files and styles: **the main file's folder only**; the build never sets `BIBINPUTS`, so a `.bib` in the project root is not found from a main file in a subfolder. Extensions are those `static_inputs` tries. (`static_inputs` itself also looks for `.bib` files at the project root; it is left as it is.) `% !TEX root` is relative to its own file. The main files considered are the project's main files plus detected ones. A file that none of them reaches is checked against its own folder and the project root.
- **`\graphicspath` first:** if one of its folders moves with everything in it, that entry is updated, and images are then looked up with the updated entry. A bare `\includegraphics{plot}` therefore stays bare.
- **New text:** relative to the main file's folder, `/` separators, an omitted extension stays omitted. A target outside the main file's folder uses `../`, except `\include`, which uses the path from the project root (the build searches there, and `\include` cannot write its `.aux` through `../`).
- Every new name is looked up again under the rule above before it is offered. If it does not find exactly the moved file, for every main file that uses the line, it is listed as not fixable.
- **Not fixable, listed with a reason:** two main files need different text; the new path holds a character TeX treats specially (`% # $ & ~ ^ { }`); `\bibliography` would need `../`, which BibTeX refuses (a known limit in the main spec; `\addbibresource` is rewritten, as Biber accepts it); a `\bibliographystyle` that no longer finds a project `.bst`; and any line in a `.sty`, `.cls`, `.tikz` or `.pgf` file, which are searched for the same commands but never edited (Claude's call: templates name logos this way).
- **Not checked, only mentioned:** names holding a backslash, `#`, quotes or braces; `\input` without braces, and any listed command whose argument can't be read; `\import`, `\lstinputlisting`, `\includepdf` and other commands; `\usepackage` and `\documentclass` naming a moved `.sty` or `.cls`.
- **Lines that name a moved file in any other way** (`\addplot table {data/x.dat}`, `\csvreader`, a quoted name) are mentioned with file and line, not called broken and not edited: the name with its extension, and any folders written before it must fit the end of the file's old path. Not repeated: a line listed above, a reference that still works, and a name that finds the same file after the move. Such lines alone don't open the dialog; the notice after the move names up to five and counts the rest.

### 5.4 The import

1. Stream the body to a temporary file, stopping at the size limit.
2. Read the ZIP's index only, and check every rule in section 3.6. The entry count is checked before the index is loaded. Names are checked as stored in the ZIP, before Python's `zipfile` cleans them: `\` counts as a separator, and a null character is refused.
3. Create `.mylatex-import-<random>` in the chosen location and note it in app data.
4. Unpack each file, counting the bytes actually written against the per-file, total and ratio limits, and checking for cancel between chunks. Declared sizes are never trusted. Paths go through the app's own path guard; `extractall` is not used.
5. Rename the folder to its final name (refused if that name has appeared meanwhile), register it as Restricted and remove the note. If registering fails, the folder is deleted.

On a failure or cancel the temporary folder is deleted, not sent to the Recycle Bin: it holds only what this import wrote. At startup, noted folders left by a crash are deleted, only if the name matches the pattern and the folder is not a link. The import counts as work in progress, so the backend does not stop during it. Only one import runs at a time.

### 5.5 Frontend

- `FileTree.tsx`: the selection becomes a set with an anchor and a focused row. A drag carries the app's own data type.
- The clash dialog of `AddFiles.tsx` and `Picker.tsx` are reused. New: the move preview dialog and the import dialog; the main-file step of `OpenFolderFlow.tsx` is reused after an import.
- `editor.ts` `retarget` is driven by `files.moved` in every window.

## 6. Checks

- **Move, backend:** one file, a folder, several items; the refusals in 3.4; each clash choice; case-only rename; nested selection. After each, history, draft, agent Keep and Undo, main file with profiles, and unused marks are right at the new path.
- **Other windows:** unsaved typing not yet in a draft, a tab closed with edits kept, and a window that does not answer each refuse the move; a leftover draft at the destination name is never overwritten or inherited.
- **Undo:** a failure is forced at each step of 5.2; the project's files (names and bytes), database rows and drafts are then identical to before. One case uses a real file lock. One case makes the undo fail and checks the list shown.
- **Paths:** fixtures for each command in 5.3, a moved main file, a main file in a subfolder, two main files sharing a chapter, a main file moved away from its `.bib` and `.bst` (with `\bibliography` and with `\addbibresource`), a logo named in a `.cls`, a replaced image that is in use, `\graphicspath`, commented lines, spaces, UTF-8 and Latin-1 files with CRLF. Each not-fixable case is listed and unchanged.
- **Paths, real builds** (marker `tex`): a fixture with chapters, images and a bibliography is built, reorganised with Move and update, and built again with pdfLaTeX, XeLaTeX and LuaLaTeX. The build succeeds and the `.fls` names the same files at their new paths.
- **Rename regression:** a renamed file keeps its history and pending agent changes.
- **ZIP corpus**, made by test code and not committed as files: one ZIP or more per row of the table in 3.6, plus `..\`, mixed separators, a null in a name, a symlink followed by a file written through it, a header that understates its size, a highly compressed file, overlapping entries, and a truncated file. Each is refused with its own reason; nothing exists in or outside the location afterwards.
- **ZIP limits:** just under each limit passes and just over fails, with limits lowered in tests so that no large file is written.
- **ZIP accepted:** a single top folder, none, macOS extras, UTF-8 names without the mark, code page 437 names, an empty folder, a `latexmkrc` (opens Restricted). Unpacked bytes equal the originals.
- **ZIP cleanup:** cancel while uploading and while unpacking, a full disk (simulated), a killed backend followed by a restart: no folder and no project remain.
- **Frontend unit tests:** selection by mouse and keyboard, ARIA states, move against copy by drag type, the dialogs, `files.moved` before and after a deleted event.
- **Browser journeys** (real Edge): J9, select two files, move them once by drag and once by keyboard only, accept the path updates, compile; a second window's tab follows. J10, import a ZIP with a `latexmkrc`, see Restricted, compile. Window-size checks cover the new button and dialogs.
- **OneDrive:** moving a cloud-only file does not download it. This is an assumption until the opt-in OneDrive test, on a throwaway folder and with the user's approval, shows it.
- `scripts/release_check.py`, run by the user, before the release.

## 7. Left to the builder

- Module and function names, the token's form, how progress and cancel are carried, and the exact wording of messages, within the rules above.
- How the multi-selection, drop label and dialogs are drawn, within the existing design tokens.
- Splitting the work so that moving and importing, which share almost nothing, can be built and reviewed separately.

## 8. Constraints

- No new packages: Python's `zipfile` and the existing frontend libraries are enough. No database migration is expected.
- Tests use throwaway fixture projects, never the user's LaTeX folders. Nothing is installed into MiKTeX and its settings are never changed.
- Compiles are never run from Git Bash; Python tests run from PowerShell.
- File APIs take project-relative paths only; the import's location follows the rules New project already uses.
- Committed files contain no Windows user name or real user path.
- Each stage needs the user's go-ahead; commits and merges, this document included, only when the user says so.
