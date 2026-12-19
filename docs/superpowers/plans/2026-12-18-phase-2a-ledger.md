# Phase 2a ledger: source and PDF

Plan: `docs/superpowers/plans/2026-12-18-phase-2a-source-and-pdf.md`. Design: `docs/superpowers/specs/2026-12-18-phase-2a-source-and-pdf-design.md` (SyncTeX jumps), and section 12 of `docs/superpowers/specs/2026-12-14-plan-7-tidy-up-design.md` (PDF search).
Branch `worktree-phase-2a-source-and-pdf`, base `2614f37` (the plan's own docs commit on `main`). Baselines before Task 1: fast set 1762 passed, 2 skipped, 154 deselected (7 min 22 s, a fresh worktree venv); frontend 461 passed (Plan 7's final count).

Phase 2a adds three things to the editor and the PDF pane: Ctrl+click on the PDF opens the source line it comes from (the line flashes for 1 s); Ctrl+Alt+J or the **Show in PDF** button draws a box round the cursor's line in the PDF (it fades after about 2 s); the PDF can be searched (a Search button or Ctrl+F in the PDF pane, "N of M", Enter and Shift+Enter, Esc). No new packages and the CSP is unchanged.

Status: built and reviewed task by task (a clean review for every task, after one fix round for Tasks 2, 4, 5 and 6). Not merged. The whole-branch review is pending (below). Final counts on the tree before this ledger: fast set 1795 passed, 2 skipped, 172 deselected (7 min 15 s), frontend 520 passed (54 files, about 126 s), browser 30 passed in 12 min 32 s (J1 to J7 except the opt-in J3 and the opt-in tests, the window sizes with 3 new cases, and the kill and restore tests; typing lost when killed: browser 4.8 s, both 4.8 s, backend 0.0 s, limit 6.0 s), build clean.

## What was built

- Task 1: a successful build keeps `<build id>.synctex.gz` beside its stored preview PDF (`synctex_path_for(preview)` in `build/store.py`). It is deleted with the preview and kept when previews are trimmed. A failed copy is logged and the build still succeeds.
- Task 2: `backend/studio/build/synctex.py`, a parser of the SyncTeX file with no external tool at run time. `SyncTex.load`, `reverse(page, x, y)` and `forward(file, line)`; `map_input` turns each recorded input path into a project file, a file outside the project, or a generated file (in the build's output folder). A damaged or truncated file raises `SyncTexUnreadable`.
- Task 3: the routes `POST /api/v1/builds/{id}/synctex/forward` and `.../reverse`, and a locked LRU cache of at most 8 parsed builds. Errors `no_synctex` and `not_in_pdf` (404). Checked against MiKTeX's own `synctex` tool for pdfLaTeX, XeLaTeX and LuaLaTeX (below).
- Task 4: the viewer turns a click into a PDF point (`pointAt`) and draws boxes (`showBoxes`, class `.syncBox`) over a page, in percent of the page, with no pointer events, redrawn after a zoom or a page being drawn again; under reduced motion the box shows without a fade and then goes.
- Task 5: Ctrl+click in the PDF calls `toSource` and opens the file at the line (`goTo(path, line, {flash: true})`); the line is marked for 1 s (class `.cm-flashLine`), fading, or static under reduced motion. A Ctrl+click that moves more than 4 px is a drag, not a jump. Notices for outside, generated, gone-from-project, no-source and old builds.
- Task 6: **Show in PDF** (toolbar button, palette entry, Ctrl+Alt+J) asks the PDF pane to box the cursor line (`toPdf`). Tooltip "Show the cursor's line in the PDF (Ctrl+Alt+J). Ctrl+click the PDF to go to the source."
- Task 7: PDF search. `pdf/search.ts` (NFKC, case-folded, whitespace-insensitive matching across items and not across pages), `PdfSearch.tsx` in the toolbar, highlights drawn with the CSS Custom Highlight API over the text layer's own text nodes (`::highlight(pdf-search)` and `pdf-search-current`), re-run after a rebuild. The viewer's duplicated top-edge page loop became `followTop()`.
- Task 8: journey J7, the layout checks, one CSS fix, the status and this ledger.

## Rulings

Before Task 1 and during the work (the controller's, with the cost if wrong):

1. Task 3's route tests build their project in `tmp_path` from the fixture sources and rewrite the fixture's `Input:` paths to that folder, because `open_project` needs a real folder. Cost if wrong: test setup only.
2. The cache is an LRU of 8 parsed builds, not "the newest build of each open project" (spec 5.2): it meets the intent (only recent builds held, memory bounded). Cost if wrong: a little more memory per open project.
3. Task 2's reverse rule differs from the plan's ("the child nearest the point"): it takes the last child at or left of the point, skipping `x` records, else the first. The plan's rule gave the wrong file right of a line's end (the closing kern is tagged with the line that ended the paragraph). The new rule matched the tool on every on-text point of a 150-point grid.
4. Off-text reverse (a margin, the space below the last line) keeps the nearest line's hbox rather than the tool's own answer, which names lines like `\documentclass`; the spec's anti-goal is a wrong file. Spec 5.2 was amended to say so and a test pins it.
5. The oracle's printed allowance (below) and forward on blank lines are accepted: spec section 6 says any other difference is listed here with its cause. Disagreements on text are 0 on every engine.
6. After `showBoxes` the toolbar shows the page at the view's top edge, as when scrolling by hand, not necessarily the box's page. Cost if wrong: the page field can read one page before a box centred low on a short view.
7. No disabled "Compile first" button. The PDF toolbar is drawn only once a PDF exists (the empty pane says "Press Ctrl+Enter to compile"), so Show in PDF is absent until then and Ctrl+Alt+J does nothing. The spec's "No PDF yet" row was amended in Task 8. Cost if wrong: the user cannot discover the button before the first build.
8. A new query (not only a rebuild) starts at the first match at or after the page in view, and leading and trailing spaces in the query are ignored: both as browsers' find does, and section 12 is silent. Cost if wrong: a new search starts mid-document instead of at match 1.
9. (Task 8) J7 makes its "outside the project" text with `\input{../outside}`, a file beside the project folder, not with a click on a page header "from article.cls": TeX tags the boxes of the page header and number with the main file's line current when the output routine ran (a click on the footer gave `main.tex` 10 in MiKTeX's own `synctex edit`), so no click reaches `article.cls` in a normal document. The notice's copy is the same.
10. (Task 8) Only the search field's "This PDF has no searchable text" message may wrap onto a second line (`.countLong`; the short counts stay on one line), because at 1024x768 with the interface scale at 150 % the field overflowed the window by up to 85 px and the document scrolled sideways.

## Oracle results (Task 3)

`tests/backend/test_synctex_real.py` (marker `tex`, 6.5 to 7.7 min) builds a project with `src/main.tex` as root, `\input{shared}` from the project root, `\include{chapters/one}`, a justified paragraph over 6 lines, inline math, a display, an `\fbox` with an `\mbox`, a bibliography, with each engine, and compares the parser with the real `synctex` tool on a 12 pt grid over every page (10452 points per engine), 8 calls at a time. Reverse is called on on-text points only (inside an hbox whose direct children include glue, kern, `x`, math or rule records); the parser must give one of the tool's answers (the tool gives two, left record first, between records of two lines).

| Engine | on text | compared (tool named a project file) | tool gave two answers | tool off the line (listed) | differ |
|---|---|---|---|---|---|
| pdflatex | 396 | 340 | 5 | 1 | 0 |
| xelatex | 396 | 340 | 7 | 1 | 0 |
| lualatex | 480 | 424 | 112 | 19 | 0 |

Allowed differences ("tool off the line": none of the tool's answers is a line whose words are on the clicked line, and ours is):

- pdflatex and xelatex, the first word of the line after a display: the tool joins the line box's file (`main.tex`, from the `\include` that ended the paragraph) with the children's line, and names a blank line. Ours names the line with the words.
- lualatex, beside an integral under its limits: the tool names the blank line that ended the paragraph; ours the line with the integral.
- lualatex, one point in a word: the tool names `main.tex` 6 from an `x` record LuaTeX put after a font kern; ours the word's line.
- lualatex, 17 points in the empty right part of the last line: the tool gives `main.tex` 6 and `main.tex` 7 (a line no record on that line carries); ours the paragraph's line, as pdfTeX gives the last word's line there.

Forward, every line of every project file the build read, where the tool answers (19 per engine): lines with text must match (same page, overlapping box): 0 differ on every engine. Blank lines make no text, so a difference there is listed: pdflatex and xelatex differ on `shared.tex:6` (the tool shows the next paragraph's line, ours the paragraph's last line, which is also what the tool gives on LuaTeX), lualatex none.

Parser faults the oracle found, fixed with unit tests (each failed with the old rule put back): LuaTeX's font kerns, math and `x` records are tagged with the `\include` line (the wrong file); XeTeX writes the spaces between words as kerns whose h is where they end (the wrong line); forward on a blank line after a paragraph took every line of the paragraph.

Non-ANSI project paths (`Réport`, `日本`) with all three engines (6 builds): every project input maps back, `article.cls` is outside and `main.bbl` is generated.

## Timings

- 200-page pdflatex document (`test_jumps_are_fast_on_200_pages`): first load and reverse 136, 188 and 160 ms over three runs (limit 1 s); reverse at most 0.06 ms and forward at most 0.08 ms over 100 calls each (limit 50 ms).
- The real oracle file: 6.5 to 7.7 min, about 100 s per engine (the build and about 420 tool calls at about 1.5 s each, 8 at a time) and about 80 s for the six non-ANSI builds. Opt-in with the `tex` marker, so it is not in the fast set.
- The `synctex` tool hung once in about 1300 calls made 8 at a time (Task 3 report's own count) (a pytest run was going at the same time); `_tool` retries a timed-out call once with a 30 s timeout.
- Journey J7 (one build, then the steps in light and in dark, with screenshots): about 34 s. The three new window-size cases: about 45 s together.

## Checks made

- Test first where the plan said so. Tasks 4 and 6 have no red capture (the implementer wrote the code first, as the task reports say); Tasks 1, 2, 3, 5 and 7 captured red runs, and every parser fix has a test that fails with the old rule put back.
- Task 2 checked the parser's conversion and boxes against the tool on the fixture (width within 2.3e-5 pt, the tool computes in single precision), reverse on a 150-point grid and forward on five lines. The fixture's `Input:` paths were rewritten and the gzip checked for a user name or temp path.
- Task 5's flash keyframes were printed from the mounted style text in jsdom (global, unscoped, matching the class rules) and a test asserts them.
- Task 7 tested the highlight mapping against pdf.js's real `TextLayer` (spans, empty items and `<br>` after an end-of-line item), not only a fake.
- Task 8 looked at the three highlight colours in real Edge in both themes (below), ran J7 in both themes, and ran the layout rules (Plan 6b's `layout_faults`) on the toolbar with Show in PDF and Search at 1024x768 and 1366x768, at 100, 125 and 150 % scaling and at 150 % interface scale, with the field open showing "No matches", and with the field open on a PDF with no text. The last case failed at 1024x768 with the interface at 150 % before the CSS fix (the document scrolled sideways by 85 px, three controls outside the window) and passes after it.
- Journey J7 (real Edge, a two-file project plus a file outside it, in `tmp_path`): Ctrl+click on "Zulu" (from `chapters/one.tex` line 3) makes that tab active, puts the cursor on Ln 3 and flashes that line for about 1 s; the cursor on `main.tex` line 5, then on line 13 (page 2), with Ctrl+Alt+J draws one `.syncBox` on page 1, then page 2, over that line's words and removes it after 1 to 4 s (limits of the test; 2 s by design); Ctrl+click on a word of the outside file shows "This part of the PDF comes from outside.tex, outside the project." and opens no tab; Ctrl+F in the PDF pane and "kestrel lantern" (a phrase a `\\` splits over two lines) gives "1 of 1" with one current highlight range; a double-click on a word still copies it with the field open; Esc closes the field and clears the highlights; the project folder is unchanged.

### The colours in a real browser (never seen before Task 8)

Screenshots of each state in light and dark (kept in the pytest temp folder, not committed):

- Source-line flash (the accent at 25 % over the editor background): a pale blue band across the line in light, a dark navy band in dark. The text stays fully legible. In dark the band is only slightly lighter than the editor background, so it is visible but subtle, and the fade makes it more so after the first 0.3 s.
- PDF box (yellow fill at 35 % with an amber outline): clearly visible on the white page in both themes (the sheet is white in dark mode), and the page text under it stays readable.
- Search highlights (yellow at 40 %, the current match orange at 60 %): both highlighted words of the match are clearly visible, over black text on white, in both themes; the text stays legible. With one match the "current" colour is the only one seen; the weaker colour for the other matches was not looked at.

## Deferred minor findings

All left as follow-up unless marked. Items marked "recommend" were suggested for the final fix wave by the reviewer or the controller.

Task 1
- A partial `.synctex.gz` left by a failed copy is not unlinked.
- A stale `<job>.synctex.gz` from an earlier build could be copied if this run's write failed (no stamp check like the PDF's `before`).
- `test_a_failed_build_stores_no_synctex` is weak (failed builds store no preview anyway); no test for forgotten-during-copy cleanup.

Task 2
- `synctex.py` imports `project_relative_file` from `manager.py`; if `manager.py` ever imports `synctex.py`, move the helper to a shared module.
- `_ABSOLUTE` duplicates `manager._DRIVE_OR_ROOT`.
- A project root given in `\\?\UNC\` form would label its own files "outside" (roots are normally plain).
- `Magnification` and `Offset` overrides after the preamble are ignored (the engines here write none).

Task 3 (the first two recommended)
- Parser fix 1 drops all kern and math records in lines with glue on every engine; on pdfTeX a click on inline math at the start of a source line goes to the previous line (still one of the tool's answers). Fix: drop only kern or math whose (tag, line) matches no glue on that line, and add an oracle line with math at a source line's start.
- The oracle allowance is uncapped: assert per-engine upper bounds (for example 2, 2 and 25) or the allowed points.
- On a cache miss the route recomputes the output folder from the current settings; a changed or cleared build-folder setting gives `build_folder_unset` or `output_not_owned` from a jump, or a `.bbl` as outside. No route-level test of kind "generated" on a real build.
- The speed test times the parser, not the route (the route adds a database lookup and two `resolve`/`is_file`).
- The cache is keyed by build id; a moved project keeps the old mapping until the build leaves the cache.
- The `synctex` tool hung once (above): known flake.
- The real test reads parser internals (`_pages`, `_inputs`, `_Rec.children`).

Task 4
- Percent positioning assumes every page has page 1's size (an older viewer limit).
- (Fixed in Task 7) `showBoxes` duplicated the scroll handler's top-edge page loop.

Task 5
- The stale-error path of `toSource`'s latest-answer counter has no test of its own (symmetrical code).
- The reduced-motion check is made when the flash starts, not live.
- The notice for a generated file is chosen by the `.bbl` extension.

Task 6
- Show in PDF uses the buffer's cursor line while the PDF is from the last build; the spec accepts "a few lines off" after edits.
- Ctrl+Alt+J fires inside text fields (harmless; it reads the active tab).
- The plan's Task 6 tests mention a disabled "Compile first" button; the button is absent instead (Ruling 7).

Task 7 (the first four recommended)
- After a rebuild, Next and Enter act on the old PDF's matches until the re-read finishes: clear `found` when `loads` changes.
- A pending debounce survives Enter-as-next: clear the timer in `go` and on Enter.
- A field opened before the first load finishes says "This PDF has no searchable text": treat no document as not read yet.
- `searching` stays true when `hasPdf` goes false, so reopening steals focus.
- `pageTexts` fetches every page at once, competing with rendering on big PDFs.
- With the field open, every rebuild may scroll to the first match at or after the page in view (section 12 says so); observe in daily use.
- Words hyphenated at a line end are not found as one word; no horizontal scroll to a match at high zoom.
- `viewer.ts` is 579 lines (475 before): a later split (selection port, boxes and matches) could help.

Task 8
- J7 reads the highlight registry (`CSS.highlights`), which is Chromium's; Edge is the target.
- The colours were looked at once, in one headless Edge at 1366x768; none is checked by a test.
- Rotated (landscape) pages: the text layer has no rotation rules, and boxes and highlights assume page 1's size (Plan 7's follow-up, unchanged).

## Open follow-ups

- The whole-branch review, then a fix wave for the items marked "recommend".
- The release check (`scripts/release_check.py`) and the release follow `docs/releasing.md`, after the user approves the merge. The oracle (`-m tex tests/backend/test_synctex_real.py`) is not part of the fast set and should be run once more before a release.
- Merging and every push are the user's.

## Final review

pending
