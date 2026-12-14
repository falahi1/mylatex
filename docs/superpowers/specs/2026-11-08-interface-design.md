# Local LaTeX Studio: Interface Design (Plan 4)

**Status:** Draft for your review. Every decision below was agreed screen by screen on 2026-11-07 and 2026-11-08 with HTML mockups. No product code has changed.
**Date:** 2026-11-08
**Builds on:** `2026-11-01-local-latex-studio-design.md` (the blueprint, Deliverables D and E) and `2026-11-07-user-workflow-design.md` (the workflow). Where this document differs from them, this document wins; each difference is listed in section 17.
**Next step:** your review of this document, then `superpowers:writing-plans` for Plan 4a and Plan 4b, which still need your go-ahead.

Evidence tags: **[T]** checked on this laptop, in the code or in a rendered mockup; **[A]** a proposal or assumption to verify during the plan.

---

## 1. Scope and split

One interface, built in two plans. Plan 4a gives a usable daily loop; Plan 4b adds the rest of the workflow.

| Plan 4a: core loop | Plan 4b: recovery and management |
|---|---|
| App shell, tokens, themes, fonts, icons | Unsaved work screen |
| Project list, New project, Open folder and its checks | Draft restore for folder-missing projects (after Locate…) |
| Editor: tree, tabs, CodeMirror, markers | File history list, view and restore |
| Compile controls, build states, Stop | Rename, Duplicate, Remove from list, Delete |
| PDF preview | Settings screen, all sections |
| Problems, Build log | Banner gallery beyond 4a's (section 12) |
| Drafts sender, session save and restore, all draft restore cases, conflict and deleted-file views | Add files (drag from Explorer, Add files…, clash choice) |
| Backend-down banner, crash-restore notice, TeX-missing banner | Close confirmation polish, notices for other projects |

Plan 4a ends with you using the app on a real document. The conflict view is in 4a because a save can meet a conflict from the first day, and the draft restore cases share it.

## 2. Principles

The blueprint's D.1 principles stand, with three additions from the mockup rounds:

1. The document stays visible: a failed build keeps the last good PDF.
2. Every failure says what to do next, with at most one action per message.
3. Keyboard first: every action has a shortcut or a menu entry, and focus is always visible.
4. Dense but calm: a developer tool, not a website.
5. State is always visible: saved, building, restricted, connected.
6. **New:** reassure, don't alarm. Unsaved work is protected by drafts, so the interface says "draft kept" rather than warning.
7. **New:** the interface never claims more than the backend does. A message names a cause only when the diagnostics know it.
8. **New:** every size, font and theme is the user's to change (section 4.3).

## 3. Mockups

All rounds were reviewed in the brainstorming companion. The files live in `.superpowers/brainstorm/1280-1794084974/content/`, which is git-ignored, so this document is written to stand on its own.

| Screen | Final mockup | Decision |
|---|---|---|
| Editor | `editor-graphite-v6.html` | Approved after the Impeccable critique and its five fixes |
| Project list | `project-list-v1.html`, layout A | Chosen over B (list + details) |
| Project dialogs | `project-dialogs-v1.html` | Approved |
| Recovery | `recovery-v1.html` | Approved |
| Settings, banners | `settings-banners-v1.html` | Approved |

Rejected along the way: palettes Paper, Instrument, Slate & Teal, Frost, Sand & Forest, Indigo, Oxford; a full-width bottom panel; project list layout B.

## 4. Visual system

### 4.1 Colour: Graphite

Neutral cool greys with one blue accent. Every value below is a CSS custom property with a light and a dark value. Contrast was measured in the rendered editor mockup [T]: every text pair listed passes WCAG AA (4.5:1) in both themes.

| Token | Light | Dark | Use |
|---|---|---|---|
| `bg-app` | `#f3f4f6` | `#181a1e` | Window ground |
| `bg-panel` | `#f7f8fa` | `#1f2226` | Top bar, tree, tabs, panels, status bar |
| `bg-editor` | `#ffffff` | `#1b1d21` | Editor, inputs, dialogs' fields |
| `bg-elevated` | `#ffffff` | `#24282e` | Dialogs, menus, notices |
| `bg-pdf` | `#e9ebee` | `#15171a` | Behind the PDF page |
| `bg-hover` | `#eceef2` | `#292d33` | Hover |
| `bg-selected` | `#dde7fb` | `#26344d` | Selected row, tab, problem |
| `text-selection` | `#c8dafc` | `#2c4775` | `::selection` |
| `border-subtle` | `#e1e4e8` | `#30343a` | Hairlines, dividers |
| `border-strong` | `#cdd2d8` | `#40454d` | Inputs, buttons, chips |
| `text-primary` | `#1f2328` | `#e3e6ea` | Body text |
| `text-secondary` | `#59636e` | `#9aa2ad` | Labels, paths, counts |
| `text-tertiary` | `#5f6670` | `#959da8` | Line numbers, comments, dimmed leftovers (AA, not decorative) |
| `accent` | `#2563eb` | `#2f6be0` | Compile and other primary buttons (white label: 5.17 / 4.88) |
| `accent-hover` | `#1d4fd8` | `#2a60c9` | Primary button hover (white label) |
| `accent-bar` | `#2563eb` | `#3b7bf6` | Active tab bar, divider hover |
| `text-on-accent` | `#ffffff` | `#ffffff` | Label on accent and error-strong |
| `accent-text` | `#1d4fd8` | `#7aa7ff` | Links, actions in rows |
| `focus` | `#2563eb` | `#7aa7ff` | Focus ring |
| `error` / `error-bg` | `#c62828` / `#fdecec` | `#f7837a` / `#3a1f22` | Always with an icon |
| `error-strong` | `#b42318` | `#a8261d` | Backend-down bar (white text) |
| `warning` / `warning-bg` | `#955800` / `#fdf3e2` | `#d9a441` / `#33291a` | Always with an icon |
| `success` | `#167232` | `#57c27a` | Always with an icon |
| `info` / `info-bg` | `#1d4fd8` / `#eaf1fe` | `#7aa7ff` / `#1e2b42` | Notices |
| `diff-add` / `diff-del` | `#e6f4ea` / `#fdecec` | `#1d3324` / `#3a1f22` | Conflict view |
| Syntax: command, argument, math, comment | `#1d4fd8`, `#7a3e9d`, `#0f7b6c`, `#5f6670` | `#7aa7ff`, `#d2a8ff`, `#56d4bc`, `#959da8` | Editor |

Rules:
- Status colour is never the only signal: every error, warning, success and info carries an icon and text.
- No thick coloured side borders on banners or rows (Impeccable's craft rule); status uses a tinted background and an icon.
- Text selection, the caret, scrollbars and the focus ring are themed from these tokens.
- The PDF page stays white in the dark theme; it is the document.

### 4.2 Type

| Use | Font | Size |
|---|---|---|
| Interface | IBM Plex Sans 400 and 600 | 12 px; 12.5 px in dialog bodies; 13 px for the app and project names in headers; 15 px for screen and dialog titles |
| Code, paths, file:line | IBM Plex Mono 400 | 13 px in the editor, 12 px elsewhere |
| Meta labels only (section headers, shortcut hints, badges, counts) | IBM Plex Sans | 11 to 11.5 px, never body text |

- No italic in code: Plex Mono italic is not loaded, so comments differ by colour only.
- Numbers in tables, counts and line numbers use tabular figures.

### 4.3 User-adjustable appearance

All of these are settings (section 11) and apply to every window at once:

| Setting | Choices | Shortcut | Backend key |
|---|---|---|---|
| Theme | Match Windows, Light, Dark | ☾ / ☀ in the top bar | `editor.theme` (exists [T]) |
| Interface font | IBM Plex Sans (default), Source Sans 3, Atkinson Hyperlegible Next, Inter, Segoe UI Variable, Open Sans, Roboto, Calibri, Other installed font… | none | `ui.font` (**new**) |
| Interface size | 90 % to 150 % | Ctrl +, Ctrl −, Ctrl 0 | `ui.scale` (**new**) |
| Code font | IBM Plex Mono (default), JetBrains Mono, Source Code Pro, Consolas, Ubuntu Mono, Lucida Console, Other installed font… | none | `editor.font` (exists; default changes from "Cascadia Code" to "IBM Plex Mono") |
| Code size | 8 to 40 px | Ctrl + mouse wheel in the editor | `editor.font_size` (exists) |

- **Bundled fonts:** the seven free fonts above (Plex Sans, Source Sans 3, Atkinson Hyperlegible Next, Inter, Plex Mono, JetBrains Mono, Source Code Pro) ship inside the built interface as woff2, regular and semibold, Latin subset, about 1 MB in total [A]. They are all under the SIL Open Font Licence; each is recorded in `docs/LICENCES.md`. Nothing is fetched from the internet.
- **Installed fonts** are used by name. "Other installed font…" takes any name; if the font isn't installed, the app falls back to the default and says so under the field.
- Cascadia Code is not installed on this laptop [T], which is why the old default fell back to Consolas.

### 4.4 Spacing, sizes, shape

- 4 px grid: 4, 8, 12, 16, 24.
- Heights: top bar 40 px, tab and panel header 32 px, row 24 px, project row 36 px, status bar 24 px, buttons 28 to 30 px.
- Radius: 3 px small controls, 4 px buttons, 6 px menus and notes, 8 px dialogs.
- Dividers are 1 px lines with a 7 px grab area.

### 4.5 Icons and motion

- Icons: Lucide (ISC licence), 16 px, stroke 1.75, through `lucide-react`. No unicode or emoji as icons.
- Motion: 100 to 150 ms for panels and feedback only; a 2 px progress line while building; spinners stop and the progress line becomes static when Windows asks for reduced motion.

## 5. Windows and navigation

- **One project per window**, as the workflow says. A window shows one of four screens: Project list, Editor, Settings, Unsaved work.
- The editor's top bar has **All projects** (home icon), and its project name opens a switcher listing recent projects.
- Settings and Unsaved work open in place of the current screen; **Back** or Esc returns.
- The window title is `<Project> · Local LaTeX Studio`, or `Local LaTeX Studio` on the project list.

## 6. Editor screen

### 6.1 Layout

```
┌ top bar ────────────────────────────────────────────────────────────────────────┐
├ tree │ tabs                                  │ PDF toolbar                       │
│      │ editor                                │                                   │
│      │                                       │ PDF (full height)                 │
│      ├ Problems │ Build log │ History  ✖ ⚠ ⓘ │                                   │
│      │ problems list                         │                                   │
├ status bar ─────────────────────────────────────────────────────────────────────┤
```

- The bottom panel sits **under the editor only**; the PDF runs the full height on the right.
- Starting sizes: tree 200 px, PDF 42 % of the window, bottom panel about 4 rows (104 px).
- **When a build fails** the bottom panel opens to about 6 rows (196 px), unless you have dragged it to a size of your own, which is kept.
- **Every divider** can be dragged, moved with the arrow keys when focused (16 px a step), and reset with a double-click. Sizes and which panels are shown are saved per window in the session (backend change, section 16).
- Ctrl+B shows or hides the tree; Ctrl+J shows or hides the bottom panel. A files button in the top bar does the same as Ctrl+B.

### 6.2 Top bar

Left to right: All projects · files toggle · project name ▾ · divider · **Main** report.tex ▾ · engine ▾ · **Compile** split button · (while building: **Stop** and "pdfLaTeX · pass 2 of 3") · space · **Restricted** badge when restricted · save badge · ☾/☀ · Settings.

- **Compile** (Ctrl+Enter) saves every modified file, then builds the main file, whichever tab is active. Its ▾ opens Clean build and Compile settings.
- While building, Compile becomes **Stop** (Ctrl+Shift+.).
- **Save badge:** "1 unsaved · draft kept" with a tooltip explaining drafts; "All saved" with a check when nothing is unsaved.
- **Restricted badge** opens the trust dialog. A bar under the tabs says "Restricted project: its latexmkrc isn't run and shell escape is off. Review and trust…".
- Long project names truncate with an ellipsis; Compile never moves off screen.

### 6.3 File tree

- Rows for folders and files, with type icons: main file (star and "main"), `.tex`, `.bib`, `.cls`/`.sty`, images, folders.
- Unsaved files show a dot. Leftovers from other editors are shown in `text-tertiary` with "leftover" and a tooltip; they are never deleted automatically.
- Context menu: Open, Set as main file, Rename, Delete, Copy path, Show in Explorer. New file and New folder in the header.
- ARIA `tree` and `treeitem` roles; arrow keys move, Enter opens.

### 6.4 Tabs and editor

- Tabs show the file name, a dot when unsaved, and the parent folder when two open files share a name. Tabs scroll sideways when they overflow.
- CodeMirror 6 with the MIT `stex` mode from `@codemirror/legacy-modes`.
- Problem markers: a gutter dot (error) or triangle (warning), a wavy underline on the reported line, and a light line tint for errors. Markers belong to the build that produced them; after an edit above a marker, markers follow the text through CodeMirror's position mapping until the next build replaces them [A].
- Find and replace: Ctrl+F, Ctrl+H (CodeMirror's search panel, themed).

### 6.5 Build states

| State | Top bar | PDF pane | Bottom panel | Status bar |
|---|---|---|---|---|
| Never built | Compile | "No PDF yet. Press Ctrl+Enter to compile report.tex." Page controls hidden | "No builds yet. Press Ctrl+Enter to compile report.tex." | Not built yet |
| Building | Stop, pass indicator, 2 px progress line | Previous PDF stays, still usable | Build log opens and streams | Building · pdfLaTeX pass 2 of 3 · 3 s · Stop |
| Built | Compile | PDF refreshes, keeping page and zoom | "No errors or warnings · built at 14:09 in 3.1 s", or the warnings | ✓ Built at 14:09 in 3.1 s · 42 pages |
| Failed | Compile | Last good PDF stays, with the strip below | Opens to about 6 rows on Problems | ✖ Failed at 14:07 in 2.4 s · 1 error |

**The failure strip** above the PDF: "**Last build failed** at 14:07. Showing the last good build, from 14:02." with **Go to error (F8)**. It is a `role="status"` region. With no good build at all, the PDF pane shows the failure summary and the first error instead.

### 6.6 Problems panel

- Header: Problems, Build log, History tabs; on Problems, three filter toggles with counts (errors, warnings, info). Info is off by default.
- Problems are grouped by file; inside a group a row shows only the line number.
- Each row: icon, line, message (one line, ellipsis, full text in a tooltip), **at most one action**, and a chevron that expands the raw log lines.
- Overfull and underfull boxes go in a collapsed "Typesetting · N" group at the end, because a long report can have hundreds.
- Problems in generated files have no line and no jump; the location is in the log lines.
- Click or Enter on a row jumps to the file and line. F8 and Shift+F8 move through problems from anywhere.
- Empty states: "No errors or warnings · built at HH:MM in N s"; "No builds yet…".

**Row actions** are limited to what the diagnostics know [T]:

| Category | Action |
|---|---|
| `missing_package` | Install (asks first, then rebuilds) |
| `undefined_citation`, `missing_bib` | Open the project's `.bib` file (or a list when there are several) |
| `latexmkrc_not_run`, `shell_escape_blocked` | Review and trust… |
| `locked_output` | Retry |
| Package database missing | Refresh |
| A build stopped by the time limit | Raise limit… (opens the project's time limit setting) |
| Everything else | No action; the row jumps to the line |

The mockup's "Add `\usepackage{siunitx}`" and "Did you mean `fig:stress`?" are **not** in Plan 4: the backend doesn't produce those suggestions. They are listed under deferred items (section 19).

### 6.7 PDF pane

- PDF.js (`pdfjs-dist`, Apache-2.0); the PDF is always shown through PDF.js, as Plan 1 requires.
- Toolbar: previous, page field "3 / 42", next · zoom out, zoom field (Fit width, Fit page or a percentage), zoom in, Fit width, Fit page · space · **Download** · **Open in reader**.
  - **Download** saves a copy where you choose (browser download of the build's PDF) [A: the backend serves the PDF inline; the plan checks a download name].
  - **Open in reader** opens the real PDF in your default PDF program.
- Reload after a build keeps the page and zoom.
- Below about 1180 px of window width, Download and Open in reader become icon buttons with tooltips.

### 6.8 Status bar

Build result (section 6.5) · engine and TeX version · space · line and column · encoding and line endings. While the backend is down: "Disconnected · reconnecting…".

### 6.9 Narrow windows

The minimum is a 1280 px window [A, from the blueprint]; zoom makes the effective width smaller, so the layout degrades in this order:

| Window width | Change |
|---|---|
| ≤ 1180 px | PDF toolbar labels become icons; the Compile shortcut hint hides |
| ≤ 1080 px | The tree hides (the files button or Ctrl+B brings it back); the pass label and "draft kept" text hide |

No button text wraps; long names truncate.

## 7. Project list

Layout A, a dense table.

- **Header:** app name · search (Ctrl+F) · space · **Unsaved work** with a count · **Open folder…** (Ctrl+O) · **New project** (Ctrl+N, primary) · ☾/☀ · Settings.
- **Sections:** Pinned, then Recent.
- **Columns:** pin · name · folder · main file · last build · opened · ⋯.
  - Long folder paths are cut from the left, so the project folder stays visible.
  - Last build: ✓ Built · 2 days ago / ✖ Failed · 14:07 / – Never built.
  - Badges after the name: unsaved dot, **Restricted**.
- **Missing folder row:** "Folder not found · 2 unsaved drafts kept" with **Locate…** and **Remove from list…** in the row.
- **⋯ menu:** Open in new window, Pin or Unpin · Show folder in Explorer, Open output folder · Rename… (F2), Duplicate · Remove from list… ("Your files stay…"), **Delete project…** (red, "Moves the folder and its PDFs to the Recycle Bin").
- Keyboard: arrows move, Enter opens, Shift+Enter opens in a new window.
- **Status bar:** "TeX ready: MiKTeX 25.3 · latexmk 4.86a · Perl 5.38 · Biber 2.20" with **Re-check**, and the project count. While the check runs: "Checking TeX…".
- **Empty state:** "No projects yet. A project is a folder with your .tex files…", with New project and Open folder…, and the default folder named.

## 8. Project dialogs

All dialogs: title, body, buttons on the right; Esc and the × close; Enter confirms where it is safe; focus is trapped inside and returns to where it was. Destructive buttons are never the default: they are outlined red and say what happens.

| Dialog | Content |
|---|---|
| **New project** | Name; Location (default folder, **Change…**) with a preview of the folder and PDF folder it creates; Start with: **Blank**, **Article** (`main.tex` linked to `references.bib`, a `figures` folder), **Copy of a project…** (created beside the original); Create project |
| **Open folder: choosing** | "Choose a folder in the Windows dialog", a hint that it may be behind the window, and a paste-a-path box. Note: the folder stays where it is and starts Restricted |
| **No .tex files** | "This folder has no .tex files…" · Choose another folder · Open anyway |
| **Overlaps a project** | "Can't open this folder", naming the projects inside or around it · Choose another folder |
| **Choose main file** | Candidates with the detector's reasons (top level, named after the folder, not included by another file, has its own `\documentclass`), the Restricted note · Open project |
| **Rename** | New name; a before/after of the folder, the PDF folder and the name in the app; "drafts and history come along; if anything is locked, nothing changes" |
| **Rename refused** | "Nothing was renamed", naming the locked file and what to do; Rename waits while a build runs |
| **Remove from list** | "Your files stay where they are…"; with unsaved drafts, a warning naming the files and a checkbox "Discard the unsaved draft and remove" that enables the button; **Open project** as a way out |
| **Delete** | The project folder with file count and size, and its PDF folder, both "go to the Recycle Bin"; Cancel is the default; **Move to Recycle Bin**. With drafts, the same checkbox as Remove |

**Duplicate** has no dialog: it copies to "*name* copy" beside the original and selects the new row.

## 9. Recovery

Drafts are written as the workflow says (1 s after a pause, at least every 5 s, immediately on tab or project switch, blur and close).

| Case (backend `drafts/check` action) | Interface |
|---|---|
| `restore` | Restored silently; the file shows a dot |
| `drop` | Nothing shown |
| `conflict` | The tab reads "needs a decision". The editor shows a header ("results.tex changed outside the app; your draft is from 14:09, the file was changed at 14:20…") with **Keep mine** (your text on top of the new file, as unsaved edits), **Take the file**, **Save mine as a copy…**, and a side-by-side view of your draft and the file with changed lines highlighted (`@codemirror/merge`, MIT). Nothing is overwritten until you choose |
| `file_deleted` | "old_appendix.tex no longer exists", your text shown, **Recreate the file**, **Save as…**, **Discard draft…** |
| `folder_missing` | The project shows "Folder not found · N unsaved drafts kept"; restore continues after Locate… |

- **Crash restore notice** (info bar under the top bar, dismissible): "The app didn't close properly last time. Your unsaved work has been restored: 2 files, marked with a dot."
- **File history:** the History tab lists the versions saved before each Ctrl+S (and before a file was replaced on import), grouped by day, with size. Choosing one opens it read-only in the editor: "Viewing results.tex as saved before today 13:40" with **Restore this version**, **Copy text**, **Back to current**. Restoring saves it as a new version, so it can be undone. Kept 90 days or 500 MB per project. Comparing a version with the current file stays Phase 2.
- **Unsaved work** screen (from the project list): drafts of every project, grouped by project, each row with the file, time, what will happen ("Restores when you open the project", "File changed since; you'll choose which to keep", "Kept until the folder is found", "Its project was removed from the list") and actions (Open project, Locate folder…, Open this folder, Copy text, Discard…).
- **Backend down:** a red bar, `role="alert"`, that can't be dismissed: "Lost contact with the app. Your edits are still in this window, so don't close it. Saving and compiling are paused. Start the app again with Start Studio.cmd; this window reconnects by itself." Compile and Save are disabled; closing the window asks for confirmation through the browser's standard prompt, which can't be styled.

## 10. Add files (Plan 4b)

Dragging files from Explorer onto the tree, or **Add files…**, copies them into the folder they were dropped on. A name clash asks once per batch: **Replace**, **Keep both** (`figure (2).png`) or **Skip**, with "apply to all". A replaced text file goes to history; any other replaced file goes to the Recycle Bin (exists [T]).

## 11. Settings

Opens in place of the current screen; Back or Esc returns.

- **Header:** Back · Settings · search · scope switch: **All projects** / **This project: <name>** (only when a project is open).
- **Sections:** Appearance, General, Editor, Compile, Preview, TeX, About and logs.
- **Every setting** shows its source: **Default**; **Changed** with Reset; **This project** with "Reset to <value>"; or "All projects: <value>" with **Override** for one a project can change but hasn't.
- **Appearance:** section 4.3, with a live preview.
- **General:** default project folder, output folder (`general.*`).
- **Editor:** tab width, wrap, save files automatically (off: "edits are kept as drafts and written on Ctrl+S or Compile").
- **Compile:** default engine, time limit, memory limit, compile automatically.
- **Preview:** default zoom.
- **TeX:** each tool with "needed" where it applies, version and location; "Install missing packages on the fly" read from MiKTeX and shown read-only (must be Never); package list with Refresh; TeX folder override (`tex.bin_dir`); **Re-check** with the time of the last check. The app never changes MiKTeX's settings.
- **This project:** main file (with the `% !TEX root` note), engine (with the `% !TEX program` note), trust (Restricted / Trusted / + shell escape, with a plain warning that shell escape lets the document run programs), and the overridable settings.
- **About and logs:** version, app data folder, **Show log**.

## 12. Banners and notices

Banners sit across the top of the window, under the top bar, one at a time in this order of priority; each has at most one action.

| Banner | Kind | Action | Plan |
|---|---|---|---|
| Lost contact with the app… | Red, not dismissible | none (reconnects itself) | 4a |
| Can't compile: Perl not found. latexmk needs it. Install Strawberry Perl, then press Re-check. You can keep editing. | Error | Re-check | 4a |
| MiKTeX may install packages during a build… set "Install missing packages on-the-fly" to Never. | Warning, dismissible until restart | How to | 4a |
| MiKTeX's package list is missing… | Warning | Refresh | 4b |
| Can't store recovery copies: the disk is full… | Error | none | 4a |
| The app didn't close properly last time… | Info, dismissible | none | 4a |
| The project list was restored from a backup… | Info, dismissible | none | 4b |
| An old data folder was found in the app's code folder… | Warning | Show folder | 4b |

**Notices** (bottom right, fade after 6 s unless they have a button, also announced politely to screen readers): a build finished in a project not shown ("CV built in 2.8 s", "Lab_Notes_2025 failed to build: 1 error") with **Switch to it**. A notice with a button stays until it is closed or its button is used (Plan 7).

## 13. Keyboard

| Action | Shortcut |
|---|---|
| Compile | Ctrl+Enter |
| Stop build | Ctrl+Shift+. |
| Save | Ctrl+S |
| Next / previous problem | F8 / Shift+F8 |
| Toggle tree / bottom panel | Ctrl+B / Ctrl+J |
| Quick open file / command palette | Ctrl+P / Ctrl+Shift+P |
| Find / replace | Ctrl+F / Ctrl+H (search in the project list) |
| New project / Open folder | Ctrl+N / Ctrl+O (project list) |
| Rename project | F2 (project list) |
| Interface size | Ctrl + / Ctrl − / Ctrl 0 |
| Code size | Ctrl + mouse wheel in the editor |
| Back, close dialog or menu | Esc |

Tooltips show the shortcut for every control that has one.

## 14. Accessibility

Checked with the Vercel web-design-guidelines skill after each UI task, and with Impeccable `audit` at the end of each plan.

- WCAG AA contrast for all text (section 4.1), checked by a unit test that computes every text/background token pair in both themes.
- Visible focus on everything: a 2 px `focus` outline, offset 1 px (inset on rows and tabs).
- Real buttons, links and inputs; ARIA `tree`, `tablist`/`tab`, `menu`, `dialog` with `aria-modal`, `switch`, `separator` (with arrow-key resizing).
- Icons that carry meaning have text or a label; decorative icons are hidden from screen readers.
- The failure strip is `role="status"`; the backend-down bar is `role="alert"`; notices are polite live regions.
- The unsaved state is announced in text ("unsaved, draft kept"), not only as a dot.
- Reduced motion honoured. Usable at 200 % zoom by the narrow-window rules.

## 15. Frontend architecture

### 15.1 Stack

React and TypeScript with Vite; CodeMirror 6 (`@codemirror/legacy-modes` for `stex`, `@codemirror/merge` for conflicts); `pdfjs-dist`; `react-resizable-panels` (keyboard resizing included [A]); Zustand; CSS Modules with the tokens as custom properties; `lucide-react`; fonts from the `@fontsource` packages, self-hosted. Every licence is checked at install and recorded in `docs/LICENCES.md`. The built files are served by the backend, which fits the existing content security policy (`'self'` scripts and fonts, `blob:` workers for PDF.js) [T].

### 15.2 Units

| Unit | Does | Depends on |
|---|---|---|
| `api` | Typed REST calls, error mapping to the backend's codes | fetch (no form posts, per Plan 1) |
| `events` | One WebSocket per window, typed events, reconnect with back-off, connection state | `api` |
| `connection` store | Connected, reconnecting or down; drives the red bar and disables Save and Compile | `events` |
| `projects` store | Project list, pins, open project, roots, trust | `api`, `events` |
| `editor` store | Tabs, active tab, CodeMirror states, unsaved flags, base hashes | `api` |
| `drafts` sender | The timing rules of section 9; never blocks typing | `editor`, `api` |
| `session` | Writes window, tabs, cursor, scroll and layout on change (not per keystroke); restores at start | `api` |
| `build` store | Build state, passes, log stream, problems, last good PDF | `events`, `api` |
| `settings` store | Resolved settings with sources; applies appearance as CSS variables | `api`, `events` |
| Components | Screens and pieces of sections 6 to 12 | stores |

### 15.3 Data flow

- Typing updates the editor store; the drafts sender writes `PUT /draft` on its timer; Ctrl+S calls `PUT file` with the base hash; a conflict response opens the conflict view.
- Compile calls `files/save-all` then `POST builds`; `build.*` events drive the state table of 6.5; on finish, problems and the PDF are fetched.
- `file.changed` for an open tab with no unsaved edits reloads it silently; with unsaved edits, the tab is marked and Ctrl+S will hit the conflict view.
- Text sent to the backend uses LF only; tabs, drafts and history use the canonical path the API returns (Plan 1 contracts).

## 16. Backend changes in Plan 4

All small; they go in Plan 4a unless marked.

1. Settings `ui.font` (string, default "IBM Plex Sans") and `ui.scale` (90 to 150, default 100), global only.
2. `editor.font` default becomes "IBM Plex Mono".
3. A `settings.changed` event after any settings write, so every window repaints.
4. `WindowState` in `session.json` gains an optional `layout`: tree width and visibility, PDF width, bottom panel height and visibility.
5. A download name for the build's PDF [A: check what `GET /builds/{id}/pdf` sends now].
6. Plan 4b: whatever the Add files and rename-in-tree flows find missing; none known today.

## 17. Changes to earlier documents

| Earlier | Now |
|---|---|
| D.3: bottom panel spans the editor and the PDF | Under the editor only; the PDF runs the full height |
| D.3 top bar | Adds the files toggle, Stop with the pass, the save badge "draft kept", ☾/☀ |
| D.5 and workflow 5.1: "Build failed. Showing 14:02." / "Showing the build from HH:MM; this build failed" | "Last build failed at 14:07. Showing the last good build, from 14:02." with Go to error (F8) |
| D.6 action table | Limited to section 6.6; suggestions the backend can't make are deferred |
| D.7 Settings sections | Adds Appearance and About and logs; project overrides through a scope switch |
| D.9 type: Segoe UI Variable 12 and 13 px, Cascadia Code or Consolas 13 px | IBM Plex Sans and Plex Mono, all user-adjustable |
| D.9 tokens | The Graphite values of section 4.1, with the AA fixes |
| D.2 Import ZIP button | Removed (ZIP import is deferred to Stage 2) |
| Workflow: "Rename, Duplicate, Delete" all as dialogs | Duplicate is instant, with no dialog |

## 18. Testing

- **Unit (Vitest):** stores, the drafts timing rules (fake timers), path and size formatting, the token contrast test.
- **Components (React Testing Library):** the build-state table of 6.5, Problems grouping and filters, dialogs' enable/disable rules, settings sources.
- **Against the real backend:** a small set of end-to-end checks for open, edit, save, compile, fail, fix (Playwright arrives in Plan 5 with the kill tests).
- **After each UI task:** the web-design-guidelines check; at the end of each plan, Impeccable `audit` and `polish` on the built screens. No `/impeccable init`, no live mode.

## 19. Deferred and open

- **Open:** the "four Problems-list improvements" from your report test (workflow section 10) aren't written down anywhere in the repository. If you recall them, they slot into section 6.6.
- **Deferred (Phase 2 or 3):** quick-fix suggestions such as "Add `\usepackage{siunitx}`" or "Did you mean `fig:stress`"; comparing a history version with the current file; SyncTeX jumps between source and PDF; a document outline; page and word counts; moving files inside the tree.
- **Before Stage 2, as before:** MiKTeX in a spaced path, OneDrive folders, the autocomplete data licence.
