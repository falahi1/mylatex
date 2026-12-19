# Phase 2a: Source and PDF (design)

Date: 2026-12-18. Status: behaviour approved by the user (2026-12-18); the how-it-is-built calls below are Claude's, for the user to check at plan review.

Part of Phase 2 as split in `2026-12-18-phase-2-split-design.md`.

## 1. Intent

While writing, the user moves between the source and the PDF by scrolling both panes by hand. 2a removes that: a click in the PDF opens the source line that made it, a command in the editor shows the cursor's line in the PDF, and a search field finds text in the PDF. It covers FR-V4 (roadmap: "Click in PDF lands on the right line; out-of-project targets labelled; forward search highlights in PDF, for all three engines") and PDF search (Plan 7 design, section 12).

## 2. Goals, non-goals, anti-goals

Goals:
- Jumps both ways for pdfLaTeX, XeLaTeX and LuaLaTeX, with a root file in a subfolder, `\input` and `\include` from other folders, and project folders with spaces or non-ANSI names.
- Each jump feels immediate: the answer arrives well under the time a click takes to register as slow (target in section 6).
- PDF search as designed in the Plan 7 design, section 12.

Non-goals:
- The PDF following the cursor automatically while typing.
- Jumps for agents (no new MCP tool).
- Opening files outside the project (MiKTeX class files, the generated `.bbl`).
- Thumbnails, full-screen, a document outline (Phase 3).

Anti-goals (a failure even if it technically works):
- Ctrl+click or the new controls break text selection and copying in the PDF (Plan 7, journey J6).
- A jump opens a path outside the project in an editor tab, or leaks a filesystem path to the browser beyond a file's name.
- A jump lands in the wrong file. Landing a line or two off after edits made since the build is acceptable; the wrong file is not.

## 3. What the user sees and does (approved 2026-12-18)

**PDF to source.** Ctrl+click anywhere on a PDF page. The file that made that spot opens in a tab (or comes to the front), the cursor goes to the start of the line, the line is scrolled into the middle of the editor and flashes for about one second. A plain click or drag still selects text; Ctrl+click never starts a selection.

**Source to PDF.** Ctrl+Alt+J in the editor, or the new **Show in PDF** button in the PDF toolbar. The PDF scrolls so the cursor's line is in view and draws a soft box around it, which fades after about two seconds.

```
 PDF toolbar:  [◀] 3 / 12 [▶]  [−] 100% [+]  [Fit width] [Fit page]  [⌖ Show in PDF] [🔍] ...
                                                                       new             new (search)
```

The Show in PDF button's tooltip names both gestures: "Show the cursor's line in the PDF (Ctrl+Alt+J). Ctrl+click the PDF to go to the source."

**Cases:**

| Case | What happens |
|---|---|
| The spot comes from a file outside the project, such as a MiKTeX class | Notice: "This part of the PDF comes from article.cls, outside the project." Nothing opens |
| The spot comes from the generated `.bbl` | Notice: "This part of the PDF comes from main.bbl, which the build makes from your bibliography." Nothing opens |
| The spot comes from another generated file (an index, a table of contents) | Notice: "This part of the PDF comes from main.ind, which the build makes." Nothing opens |
| The spot has no source at all (an empty margin of a page with no text) | Notice: "No source line for this spot." |
| The spot's file is no longer in the project | Notice: "two.tex is no longer in the project." |
| Edits since the last build | The jump uses the build whose PDF is showing; it may land a few lines off. No warning |
| The last build failed | Jumps use the PDF that is showing (the last good build) |
| No PDF yet | The PDF toolbar, and so Show in PDF, appears only once a PDF exists (the empty pane says to compile); Ctrl+Alt+J does nothing |
| The cursor's line makes nothing in the PDF (preamble, a comment, a file the root does not use) | Notice: "This line isn't in the PDF." |
| The PDF showing comes from a build made before 2a | Notice: "Compile again to jump between the source and the PDF." |

**PDF search.** Exactly as the Plan 7 design, section 12: search button and field in the toolbar, Ctrl+F when focus is in the PDF pane, match count, Enter / Shift+Enter, Esc, case- and whitespace-insensitive matching with NFKC ligatures, highlights on rendered pages, "This PDF has no searchable text", search re-run after a rebuild, and the narrow-toolbar rules.

## 4. Approaches for computing jumps (Claude's call)

Measured on this laptop on 2026-12-18, on a throwaway two-file document in the scratchpad: MiKTeX's `synctex` command-line tool answers both directions correctly, but each call takes **440 to 550 ms**, almost all of it MiKTeX start-up. It also needs the input path exactly as the build recorded it (a relative or bare name returns nothing, as Phase 0 found).

- **A. Call the `synctex` tool for every jump** (the main spec's C.2 "synctex wrapper"). Least code and the reference algorithm, but every Ctrl+click waits about half a second, and the recorded paths (through a build link or an 8.3 name) must be fed back exactly.
- **B. Read the SyncTeX file in the backend (chosen).** Parse `<job>.synctex.gz` in Python once per build and answer jumps from memory. Each jump costs milliseconds, and the file table is mapped to project paths once. The cost is a parser to write and keep right; the `synctex` tool becomes the test oracle that checks it.
- **C. Read the SyncTeX file in the browser.** As fast as B, but the browser would need the absolute paths in the file table, which the app never sends (anti-goal), and the mapping to project paths lives in the backend already.

B replaces the main spec's "wraps the CLI" component; the spec's F.2 endpoints are kept with the changes in section 5.3.

## 5. How it is built

### 5.1 Keeping the SyncTeX data with the PDF shown

The PDF the window shows is the build's stored preview copy (`previews/<project id>/<build id>.pdf`), not the engine's file, which the next build overwrites. The SyncTeX data must match that copy:

- When a build succeeds and its preview is stored (`BuildManager`, where the preview is copied today), `<job>.synctex.gz` from the output folder is copied beside it as `<build id>.synctex.gz`. A build without one (a missing or failed write) still succeeds; jumps then say "Compile again…".
- The copy is trimmed with its preview (`build/store.py` keeps the newest preview; `build/cache.py` counts and clears previews). Forgetting a project removes both.
- XeLaTeX writes `.synctex.gz` beside the final PDF through `xdvipdfmx`; the fixture tests confirm all three engines leave one in the output folder under the job name.

### 5.2 The parser and the path mapping

A new backend module (for example `studio/build/synctex.py`, the builder's call) parses a `.synctex.gz` into, per page, the boxes with their input tag, line and rectangle in PDF points measured from the page's top-left (the units the `synctex` tool reports: its `Unit`, `Magnification` and offsets applied). It answers:

- `reverse(page, x, y) -> (input tag, line)`: a point on a line of text lands where `synctex edit` puts it; a point off text (a margin, the space below the last line) takes the nearest line's hbox, since the tool's answers there (such as the `\documentclass` line) are worse for users.
- `forward(input tags, line) -> (page, boxes)`: the boxes for that line; if the line has none, the nearest following line in the same file that has some, at most five lines on; otherwise "not in the PDF".

The file is read and checked once per build; each page's boxes are built on the first jump that needs them. The result is cached in memory for one build per project, the newest one jumped in (the only build whose preview is kept), and dropped when a newer build of that project is jumped in; at most 8 projects are held, the ones jumped in last.

Each `Input:` path is mapped to a project-relative path once:
- Through the build link: a path under the link a build used (`links\<project id>`, see `build/links.py`) is the same path under the project folder. The link is gone after the build, so the mapping must not depend on it existing.
- 8.3 short names and absolute paths inside the project: as `project_relative_file` in `build/manager.py` already does for log paths.
- Anything else is outside: kept as its file name only, with a kind: `generated` when it is in the build output folder (the `.bbl`), `outside` otherwise.

Port the algorithm from an existing permissive implementation if one fits (LaTeX Workshop's SyncTeX reader is MIT; check the file's own licence header before porting, and record it in `docs/LICENCES.md`). Otherwise write it from the SyncTeX file format.

### 5.3 API

Both under `/api/v1`, browser routes (cookie), as in spec F.2, with these changes:

| Method | Path | Body | Answer |
|---|---|---|---|
| POST | `/builds/{id}/synctex/forward` | `{file, line}` (project-relative, 1-based line; the spec's `column` is dropped: the engines record none, as the tool's `Column:-1` shows) | `{page, boxes: [{x, y, w, h}]}` in PDF points from the page's top-left |
| POST | `/builds/{id}/synctex/reverse` | `{page, x, y}` | `{file, line, in_project, kind}`; `file` is project-relative when `in_project`, otherwise the file name only; `kind` is `project`, `generated` or `outside` |

Errors use the existing error shape: `not_in_pdf` (forward found nothing), `no_synctex` (the build has no stored data), the existing build-not-found, and a refusal for a `file` that leaves the project.

### 5.4 Frontend

- **Viewer** (`frontend/src/pdf/viewer.ts`): a way to turn a mouse event into `{page, x, y}` in PDF points, and `showBoxes(page, boxes)`, which scrolls the first box to the middle of the view and draws the boxes in an overlay that fades after about 2 s (no animation under `prefers-reduced-motion`; the box just goes). The overlay takes no pointer events and sits so text selection still works. It must survive the page being re-rendered (zoom, scrolling away and back) for its 2 s.
- **Ctrl+click**: on `mousedown` with Ctrl over a page, prevent the default so no selection starts; on the click, call reverse for the build whose PDF is showing (its id is in the PDF's URL, as `buildIdOf` in `PdfPane.tsx` reads it), then open the file at the line the way the Problems panel's `goToProblem` does, and flash the line (no animation under reduced motion).
- **Show in PDF**: the toolbar button and `Ctrl+Alt+J` (free in `keys.ts`; Ctrl+J is taken) send the active tab's file and the cursor's line. Below about 1180 px it becomes an icon button with a tooltip, following the Plan 6b layout rules.
- **Notices** use the existing bottom-right notices.
- **PDF search**: Plan 7 design, section 12.

## 6. Checks

- **Parser against the tool** (marker `tex`): fixture projects built with each engine: a root in a subfolder, `\input` and `\include` from another folder, a bibliography (so a `.bbl`), a class from MiKTeX. For a grid of points on every page, reverse gives the same file and line as `synctex edit` on every point that lies on a line of body text; for every source line that makes text, forward gives the same page and a box overlapping the tool's. Any other difference is listed in the ledger with its cause.
- **Paths:** a project with a non-ANSI folder name built through the link, and through an 8.3 name where the drive has them, maps every input back into the project; MiKTeX files come back as `outside`, the `.bbl` as `generated`; a `file` with `..` is refused.
- **Speed:** on a generated 200-page fixture, the first jump of a build answers in under 1 s and later jumps in under 50 ms at the backend (measured in the test, reported in the ledger).
- **Storage:** the SyncTeX copy is written beside a stored preview, never for a failed build, trimmed with the preview and removed with a forgotten project.
- **Frontend unit tests** (jsdom): point conversion at several zooms, Ctrl+click never starting a selection, the notices for each case, the button's disabled state.
- **Browser journey J7** (real Edge): Ctrl+click on a heading opens the right file at the right line; Ctrl+Alt+J draws a box on the right page; text selection and copy (J6) still work; PDF search finds a word across a line break. The Plan 6b layout checks pass with the new button, and with the search field open at 1024x768 and 1366x768.
- Release check (`scripts/release_check.py`) before the release.

## 7. Left to the builder

- Module and function names, the cache's exact shape, how the overlay and the line flash are drawn.
- Porting versus writing the parser (section 5.2), with the licence recorded if ported.
- Exact choice of the reverse algorithm where the tool's behaviour is unclear, as long as the oracle test in section 6 passes.

## 8. Constraints

- Tests use throwaway fixture projects, never the user's LaTeX folders. Builds in tests use the existing installer-off rules; nothing is installed into MiKTeX.
- No filesystem path beyond a file's name reaches the browser.
- Compiles are never run from Git Bash.
- Known limitation carried over: rotated (landscape) pages have no rotation rules in the text layer (Plan 7); jumps on them may be misplaced and are not fixed in 2a.
