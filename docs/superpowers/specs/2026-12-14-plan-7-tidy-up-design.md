# Plan 7: Tidy-up before Phase 2 (design)

Date: 2026-12-14. Status: draft for the user's approval.

## 1. Intent

Phase 1 (Plans 1 to 6) is done and 0.1.4 is released. Before Phase 2 starts, the user wants the open items they could notice in daily use fixed, so Phase 2 builds on a clean base. On 2026-12-14 every open item from the project status and the plan ledgers was checked against the code. Fourteen were still real, eight had been fixed along the way, and two could not be judged from the code. This plan fixes thirteen of the fourteen, and adds one feature the user asked to include: selecting and copying text in the PDF. On 2026-12-14 the user parked two things for Phase 2: the fourteenth item (item 1, typing lost when another window removes the project) and searching the PDF. Sections 11 and 12 keep what was worked out for them.

Who it is for: the user, editing their own LaTeX projects, sometimes in two windows, sometimes with an agent.

## 2. Goals

1. A project removed from the list never comes back by itself.
2. The PDF's text can be selected and copied.
3. Every other item in section 6 behaves as described there.
4. The two items not judged from the code (section 7) are looked at in the running app and fixed if they are faults.
5. The project status lists only open items that are really open.

## 3. Non-goals

- Item 1, typing lost when another window removes or deletes the open project: parked for Phase 2 (section 11).
- Searching the PDF: parked for Phase 2 (section 12).
- Anything else in Phase 2: SyncTeX, autocomplete, autosave, History diff, ZIP import.
- Clickable links inside the PDF.
- The roughly 150 code-level minor findings in the plan ledgers (untested branches, tidy-ups), except where a fix here touches them anyway.
- The Delete dialog wording: the audit that criticised it was not kept, so there is nothing to act on.

## 4. Anti-goals

- A fix that can lose text in a new way. Any doubt resolves towards keeping text as unsaved work.
- A real "cancel" for a MiKTeX package install. Stopping MiKTeX's package manager mid-install could leave its package database inconsistent. The user's MiKTeX must never be harmed.
- A new frontend package. Text selection uses `pdfjs-dist`, already a dependency.
- Breaking Plan 6b's layout, browser and kill tests.

## 5. Constraints

- Tests run from PowerShell only, never Git Bash. Never change the user's MiKTeX or its settings. TeX lookups always run with the installer off. Tests never touch the user's real LaTeX folders.
- Commit, merge and every push are the user's call. The public repository is updated by a replay script the user runs.
- `docs/superpowers` is public: no personal paths, names or emails.
- The CSP stays as it is (`worker-src 'self' blob:`; no inline `<style>` or `style` attributes from server HTML). Styles that pdf.js sets through the DOM (`element.style`) are allowed, as the viewer already does.
- `docs/LICENCES.md` records any CSS copied from `pdfjs-dist` (Apache-2.0).

## 6. The changes

Numbers are those of the 2026-12-14 check, so they can be traced.

### 6.1 A removed project stays removed (item 2)

After a reconnect, the window today calls `POST /projects/open` with the folder path. That bumps "last opened" and can register a removed project again if the removal event was missed. The change: a new `POST /projects/{id}/watch` restarts the watcher for a project the backend still knows, and answers `not_found` for an unknown id. The reconnect uses it. On `not_found` the window treats the project as removed (today's `leaveGone` path, "removed" wording).

### 6.2 PDF text: select and copy (item 4, first half)

Approach (user's choice, 2026-12-14): **add a text layer (and later search) to our own viewer** (`pdf/viewer.ts`). The alternative considered was to switch to pdf.js's ready-made viewer component, which brings links as well. It was rejected because it replaces the viewer wholesale, needs CSP work and reopens the Plan 6b tests.

- **Text layer.** Each rendered page gets a pdf.js `TextLayer` over its canvas, built from `page.getTextContent()`. It is released with the canvas when the page is released. Selecting with the mouse and copying with Ctrl+C work as in a browser's PDF view. The text is transparent; only the selection colour shows. The CSS that pdf.js needs for its text layer (from `pdf_viewer.css`) goes into our own stylesheet, recorded in `docs/LICENCES.md`.

### 6.3 Errors and retries (items 3, 5 and 6)

- **Item 3, draft retries.** A failed draft send is retried after 1 s, then 2, 4, 8 and 16 s, then every 30 s. Any successful send, a new edit or a reconnect resets the wait to 1 s. Nothing else changes in the draft timing (spec 9: 1 s after the last edit, 5 s at most).
- **Item 5, TeX check.** When the TeX status request fails, the project list's status bar and Settings › TeX say "Couldn't check TeX" with the error's message as a tooltip, instead of "Checking TeX…" forever. **Re-check** stays available.
- **Item 6, package install.** While a package installs, the dialog shows "Installing <file>…, this can take a minute". It has no Cancel button, and Esc and the backdrop do nothing. It closes when the install ends, then compiles as now on success, or shows the notice as now on failure. Before the install starts, Cancel works as now.

### 6.4 Small interface fixes (items 4 second half, and 7 to 14)

- **Item 4, PDF zoom and resize keep the place.** Zooming, or a fit zoom following a pane resize, keeps the same point of the same page at the top of the view, not the top of the page. This uses the fraction of the page above the view's top edge before the change.
- **Item 7, tall menus.** A menu taller than the window gets a maximum height (the window minus the 4 px edges) and scrolls. Arrow keys scroll the focused item into view.
- **Item 8, outside change in an agent block.** Found already fixed while planning: `syncAgentBlocks` (`agent/marks.ts`) already shows a notice when an outside change lands on an agent's pending block. Nothing to build.
- **Item 9, disconnected.** The Compile options menu trigger is disabled while the backend is down, with the same "paused" tooltip as Compile.
- **Item 10, History times.** In the History tab, a version whose minute matches the version next to it shows seconds (HH:MM:SS). Others keep HH:MM.
- **Item 11, Duplicate.** After a Duplicate, a polite live region announces "Duplicated as <name>". The new row is selected (as now) and takes focus.
- **Item 12, setting errors.** Leaving an unchanged field clears only that field's own validation message. An error from storing the setting stays until the next store attempt or Reset.
- **Item 13, changed outside.** The tab's warning icon gets the tooltip "Changed outside the app". The hidden screen-reader text stays.
- **Item 14, notices with a button.** A notice that has a button, such as **Switch to it**, stays until it is closed or its button is used. It gets a close button. Notices without a button fade after 6 s as now. Interface spec section 12 is updated to say so.

### 6.5 Status page

`docs/superpowers/project-status.md`:
- Drop the open items found fixed on 2026-12-14: drafts on a failed load, the Changes-tab focus jump, the input borders, the Rename preview, the locked settings, the linked settings hints, the frontend test clean-up order and the timing test.
- Drop the stale entries: "Before publishing", "Squash Plan 2's commits", and "Phase 0 checks" except the real-project test set.
- Drop what this plan fixes, and add the Plan 7 rows.
- Keep item 1 (typing lost when another window removes the project) as an open item, marked "parked for Phase 2, design in the Plan 7 design section 11".

## 7. To look at in the running app

These two could not be judged from the code. The builder looks at them in Edge, at 1024x768 and 1366x768, light theme. A fault is fixed in this plan; anything else is recorded as checked.

- The History panel at its default height: it was reported to show about 1.5 rows.
- The PDF toolbar wrapping onto two rows at those sizes. Wrapping is allowed by design, but a clipped or overlapping control is a fault under the Plan 6b layout rules.

## 8. Testing

- Unit and component tests (Vitest, pytest) for each change in section 6. In particular:
  - `POST /projects/{id}/watch` for a known and an unknown id, and a reconnect after a missed removal;
  - the retry waits;
  - the text layer is made with its page and released with it;
  - the zoom anchor.
- One new real-Edge browser test, in the style of Plan 6b's journeys. Compile a small project, select a word in the PDF and check the clipboard, also in dark mode.
- The fast set, the frontend tests, and the release check (`scripts/release_check.py`) before the merge.

## 9. Review Focus (inputs the tests should not miss)

1. A reconnect after the backend restarted, for a project that still exists: the watcher starts again, "last opened" does not change, and file changes made meanwhile still arrive.
2. Draft retries while the backend is down (no sends, as now) and after it answers again: the wait goes back to 1 s and pending text goes at once.
3. A PDF of a few hundred pages: scrolling stays smooth with text layers, and pages far from the view release their text layer as they release their canvas.
4. Text selection across a page boundary and in dark mode (the page stays white, and the selection is visible).
5. Zoom by Ctrl + wheel during a render: the place is kept, and no page is drawn twice.

## 10. Left to the builder

- Task order and split.

## 11. Parked for Phase 2: typing kept when another window removes the project (item 1)

Parked by the user on 2026-12-14. Recorded here so Phase 2 can start from it.

The problem: Remove and Delete are refused while the project has stored drafts (unless the dialog's "discard drafts" box is ticked). But a window still typing has 1 to 5 s of text it has not sent yet. Once the project is forgotten, `PUT /projects/{id}/draft` answers 404 and that text is lost. It needs typing in one window while removing the project in another.

Approach chosen (user, 2026-12-14): **keep the late typing**. The alternative considered was to ask every window to flush first and refuse the removal if drafts appear. It was rejected as slower, and a window that does not answer leaves the gap open. The design as worked out, including the builder check's two questions:

- When a project is forgotten (Remove or Delete), the backend remembers its id, folder path and name for **10 minutes**, in memory only. A restart forgets them, which is acceptable: a window that loses the backend keeps its text pending and its red bar offers **Copy unsaved text**.
- In that time, `PUT /projects/{id}/draft` for that id stores the draft as an **orphan draft**: the same storage and project-info marker that orphan drafts use today (`files/drafts.py`). The Unsaved work screen already lists those with "Its project was removed from the list", **Copy text** and **Discard…**. Opening the same folder again adopts them (`adopt_orphan_drafts`).
- This holds even if the removing window ticked "discard drafts": that discarded the drafts stored at that moment, not typing that arrived later.
- **The same folder opened again within the 10 minutes** (it gets a new project id). A late draft for the forgotten id is written into the new project's drafts when that project has no draft for the same file. If it has one, the late draft stays a separate orphan in Unsaved work, listed with Copy text and Discard. A late draft is never hidden as an unlisted `.orphan` file. (Design call, 2026-12-14: the new project's draft was typed after the removal, so it stays the project's draft.)
- The window that had the project open (`leaveGone` in `stores/projects.ts`) flushes its drafts as now.
  - **If every pending draft was stored,** it goes back to the list. If the flush sent any text, its banner reads "This project was removed from the list in another window. Your last changes are kept in Unsaved work." The deleted case is worded the same way. If nothing was pending, the banner is unchanged.
  - **If any pending draft could not be stored** (the flush failed or timed out, or the backend no longer accepts drafts for the id, after the 10 minutes or after a restart), the window does not leave the project. It stays on the editor, read-only, with an error banner: "This project was removed in another window, and your last changes couldn't be kept." The banner offers **Copy unsaved text** (the same copy the down bar uses) and **Back to the list**. Back to the list asks first while text is unsent. (Design call, 2026-12-14: anti-goal 1.)
- **Retries end for a forgotten project.** A draft send answered with `not_found` is not retried (section 6.3's back-off is for other failures). The text stays pending in the window, and the window takes the path above.

## 12. Parked for Phase 2: searching the PDF

Parked by the user on 2026-12-14. It builds on section 6.2's text layer. The design as worked out:

- **Search field.** The PDF toolbar gains a search button. It opens a search field in the toolbar with a match count ("3 of 12", "No matches") and previous/next buttons. Ctrl+F opens it when focus is in the PDF pane. In the editor, Ctrl+F stays the editor's own search.
  - Enter goes to the next match and Shift+Enter to the previous one, wrapping round. Esc closes the field and clears the highlights.
  - Matching ignores case. Runs of whitespace and line breaks count as one space. Ligatures are matched as their letters (fi, fl, ff), by Unicode NFKC normalisation of both the query and the text. A match may run across text items and line ends within a page, but not across pages.
  - The current match is scrolled into view and highlighted more strongly than the others. Matches are highlighted on pages that are rendered. A page rendered later shows its highlights when it appears.
  - The text of all pages is read once per loaded PDF, when the field first opens, and kept until the next load.
  - A PDF with no text (a scanned page) says "This PDF has no searchable text".
  - After a rebuild, the field stays open and the search runs again on the new PDF. The current match becomes the first one at or after the page the view is on.
- **Narrow toolbar.** The search button follows the existing rules: below about 1180 px of window width, toolbar buttons become icon buttons with tooltips. The open field may take the toolbar's spare width. The Plan 6b layout checks must pass with the field open at 1024x768 and 1366x768.
- Typing in the field stays responsive in a PDF of a few hundred pages: the search runs on Enter or after a short pause, not on every key.
- Left to the builder: how highlights are drawn (for example the CSS Custom Highlight API over the text layer's text nodes, or marked spans), as long as text selection still works and jsdom tests can check which ranges are marked.
