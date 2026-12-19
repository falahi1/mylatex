# Phase 2a: Source and PDF Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ctrl+click in the PDF opens the source line; Ctrl+Alt+J or **Show in PDF** boxes the cursor's line in the PDF; a search field finds text in the PDF.

**Architecture:** Each successful build keeps `<build id>.synctex.gz` beside its stored preview PDF. A backend module parses it once per build (cached), maps its input paths to project-relative paths, and answers two routes. The frontend turns clicks into PDF points, calls the routes, opens files through the editor's existing jump, and draws boxes and search highlights in the viewer.

**Tech Stack:** Python 3.14, FastAPI, pytest (backend); React, TypeScript, Zustand, CodeMirror 6, pdfjs-dist, Vitest with jsdom (frontend); Playwright with real Edge (journeys).

**Spec:** `docs/superpowers/specs/2026-12-18-phase-2a-source-and-pdf-design.md`. PDF search is specified in `docs/superpowers/specs/2026-12-14-plan-7-tidy-up-design.md`, section 12. Read both.

## Global Constraints

- Tests use throwaway projects under pytest's temp folder, never the user's LaTeX folders. Nothing is installed into MiKTeX; every TeX tool runs with its installer-off flag (`--miktex-disable-installer` for `synctex`), through `studio.tex.invoke.run_tool` in app code.
- Run Python tests and compiles from PowerShell, never Git Bash: `.venv\Scripts\python -m pytest -q <test path>`. Frontend: `npm --prefix frontend test -- --run <file>`; build: `npm --prefix frontend run build`.
- No filesystem path beyond a file's name reaches the browser. Project files travel as project-relative paths with `/`.
- Notice copy, exactly:
  - "This part of the PDF comes from {name}, outside the project."
  - "This part of the PDF comes from {name}, which the build makes from your bibliography." (for a `.bbl`)
  - "This part of the PDF comes from {name}, which the build makes." (other generated files)
  - "{name} is no longer in the project."
  - "No source line for this spot."
  - "This line isn't in the PDF."
  - "Compile again to jump between the source and the PDF."
- Show in PDF: tooltip "Show the cursor's line in the PDF (Ctrl+Alt+J). Ctrl+click the PDF to go to the source."; the PDF toolbar, and so the button, appears only once a PDF exists (the empty pane says "Press Ctrl+Enter to compile"), and Ctrl+Alt+J does nothing without one (ledger Ruling 7).
- The source line flashes for about 1 s; the PDF box fades after about 2 s. Under `prefers-reduced-motion: reduce` there is no animation: the highlight shows, then goes.
- Text selection and copying in the PDF (journey J6) must keep working.
- Commit after each task with the message given; end every commit message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **A damaged or truncated `.synctex.gz`** (disk full during the copy, a file edited by hand): both routes answer `no_synctex`, never a 500. Test in Task 3.
2. **A Ctrl+drag in the PDF** (the user holds Ctrl and moves the mouse more than a few pixels): no jump, and no selection. Test in Task 5.
3. **Case differences between the tab's path and the recorded path** (`Chapters/One.tex` open, `chapters/one.tex` recorded, as Windows allows): forward still finds the line. Test in Task 2.
4. **The preview trimmed between showing the PDF and the click** (a newer build of another root replaced it): the route answers `no_synctex` and the user sees the "Compile again…" notice, not an error. Test in Task 3.
5. **Show in PDF on a file the build never read** (a `.bib`, an image, a `.tex` the root does not include): "This line isn't in the PDF." Test in Task 3 (route) and Task 6 (notice).

---

### Task 1: Keep the SyncTeX data with the stored preview

**Files:**
- Modify: `backend/studio/build/manager.py` (where the preview is copied, about line 805)
- Modify: `backend/studio/build/store.py` (`_delete_preview`)
- Modify: `backend/studio/build/cache.py` (`_trim_previews`)
- Test: `tests/backend/test_build_store.py`, `tests/backend/test_build_cache.py`, `tests/backend/test_build_integration.py`

**Interfaces:**
- Produces: `synctex_path_for(preview: Path) -> Path` in `backend/studio/build/store.py`: the preview's sibling `<build id>.synctex.gz` (same folder, same stem).

- [ ] **Step 1: Write the failing tests**

In `test_build_store.py`:
```python
def test_pruning_a_preview_deletes_its_synctex_copy(conn, paths, ...):
    # two builds with previews and synctex copies; prune_builds(keep_previews=1)
    assert not synctex_path_for(old_preview).exists() and synctex_path_for(new_preview).exists()
```
In `test_build_cache.py`:
```python
def test_trim_previews_keeps_the_kept_previews_synctex_copy(...):
    # previews/<pid>/ holds a.pdf, a.synctex.gz, b.pdf, b.synctex.gz; b is the newest build's
    assert {f.name for f in folder.iterdir()} == {"b.pdf", "b.synctex.gz"}
```
In `test_build_integration.py` (marker `tex`, reuse `build` and `project_with`):
```python
@pytest.mark.parametrize("engine", ENGINES)
def test_a_successful_build_keeps_its_synctex_beside_the_preview(build, project_with, engine, conn, paths):
    r, ps = build(project_with(include=True), engine=engine)
    preview = Path(get_build(conn, r.id).pdf_preview_path)
    assert synctex_path_for(preview).is_file()

def test_a_failed_build_stores_no_synctex(build, project_with, paths):
    r, ps = build(project_with(error_in="main.tex", line=4))
    assert r.status == "failed" and not list((paths.previews).rglob("*.synctex.gz"))
```

- [ ] **Step 2: Run them and see them fail**

Run: `.venv\Scripts\python -m pytest -q tests/backend/test_build_store.py tests/backend/test_build_cache.py -k synctex` then `.venv\Scripts\python -m pytest -q tests/backend/test_build_integration.py -k synctex`
Expected: FAIL (`synctex_path_for` not defined).

- [ ] **Step 3: Implement**

`synctex_path_for` in `store.py`. In `manager.py`, after the PDF is copied to `dest`, copy `out_dir / f"{job}.synctex.gz"` to `synctex_path_for(dest)` when it exists; a failure to copy it is logged and the build still succeeds. Remove it alongside the PDF in the "forgotten while the PDF was being copied" branch. `_delete_preview` also unlinks `synctex_path_for(p)` (same previews-folder guard). `_trim_previews` keeps the kept preview's sibling. (Forgetting a project already removes the whole `previews/<pid>` folder.)

- [ ] **Step 4: Run the tests and see them pass**

Same commands. Expected: PASS for all three engines.

- [ ] **Step 5: Commit**

`git commit -m "feat: a successful build keeps its SyncTeX data beside the stored PDF"`

---

### Task 2: The SyncTeX parser and path mapping

**Files:**
- Create: `backend/studio/build/synctex.py`
- Create: `tests/backend/fixtures/synctex/two-file/main.tex`, `ch/two.tex`, `main.synctex.gz`
- Test: `tests/backend/test_synctex.py`

**Interfaces:**
- Produces, in `backend/studio/build/synctex.py`:
  - `@dataclass(frozen=True) class Box: x: float; y: float; w: float; h: float` (PDF points, from the page's top-left; `y` is the box's top).
  - `@dataclass(frozen=True) class Source: file: str; line: int; kind: Literal["project", "generated", "outside"]` (`file` project-relative with `/` for `project`, else the file name only).
  - `class SyncTex` with `@classmethod load(path: Path, *, project_root: Path, link: Path | None, out_dir: Path) -> SyncTex` (raises `SyncTexUnreadable` for a missing, damaged or truncated file), `reverse(page: int, x: float, y: float) -> Source | None`, `forward(file: str, line: int) -> tuple[int, list[Box]] | None`.
  - `class SyncTexUnreadable(Exception)`.
  - `map_input(raw: str, *, project_root: Path, link: Path | None, out_dir: Path) -> tuple[str, str]` returning `(path or name, kind)`.

- [ ] **Step 1: Make the fixture**

Write exactly these sources, then build in PowerShell from a temp copy: `pdflatex --disable-installer -synctex=1 -interaction=nonstopmode -output-directory=<out> main.tex` (working folder: the copy). Rewrite the `Input:` lines of the resulting `main.synctex.gz` so the project files read `C:\fixture\two-file\main.tex` and `C:\fixture\two-file\ch\two.tex` (leave the MiKTeX paths), gzip it back, and commit it with the sources.

`main.tex`:
```latex
\documentclass{article}
\begin{document}
\section{Intro}
First paragraph line one.
Second line of the first paragraph.

\input{ch/two}
\end{document}
```
`ch/two.tex`:
```latex
Text in chapter two, on its own line.
Another sentence here.
```
Reference answers measured with MiKTeX's `synctex` 1.5 on this source on 2026-12-18: `edit -o 1:200:250` gives `ch/two.tex` line 1; `edit -o 1:150:135` gives `main.tex` line 3; `view -i 1:0:ch/two.tex` gives page 1, h 133.768356, v 170.477890, W 343.711060, H 8.855677.

- [ ] **Step 2: Write the failing tests** (`tests/backend/test_synctex.py`, no TeX needed)

```python
ROOT = Path(r"C:\fixture\two-file")
def load(): return SyncTex.load(FIXTURE / "main.synctex.gz", project_root=ROOT, link=None, out_dir=Path(r"C:\out"))

def test_reverse_lands_on_the_tool_s_lines():
    assert load().reverse(1, 200, 250) == Source("ch/two.tex", 1, "project")
    assert load().reverse(1, 150, 135) == Source("main.tex", 3, "project")

def test_forward_box_matches_the_tool():
    page, boxes = load().forward("ch/two.tex", 1)
    assert page == 1
    assert any(overlaps(b, Box(133.768356, 170.477890 - 8.855677, 343.711060, 8.855677)) for b in boxes)

def test_forward_ignores_case():
    assert load().forward("CH/Two.tex", 1)[0] == 1

def test_forward_moves_to_a_following_line_at_most_five_on_and_no_further():
    assert load().forward("main.tex", 1) == load().forward("main.tex", 3)  # nothing on 1 and 2; 3 is the heading
    assert load().forward("main.tex", 9) is None   # past the end: nothing within five lines
    assert load().forward("refs.bib", 1) is None

def test_map_input_cases(tmp_path):
    # link path -> project; 8.3 / absolute inside -> project-relative; out_dir file -> ("main.bbl", "generated");
    # MiKTeX file -> ("article.cls", "outside"); "\\\\?\\" prefix stripped; mixed separators accepted
def test_damaged_and_truncated_files_raise_unreadable(tmp_path): ...
```
`overlaps(a, b)`: the rectangles intersect. If the fixture turns out to record line 1 or 2 of `main.tex`, use the first line it does not record for the first assertion, and say so in the commit.

- [ ] **Step 3: Run them and see them fail**

Run: `.venv\Scripts\python -m pytest -q tests/backend/test_synctex.py`
Expected: FAIL (module missing).

- [ ] **Step 4: Implement `backend/studio/build/synctex.py`**

Read the gzip text once; keep the `Input:` table (tag to mapped path and kind) and per page the records (hbox `(`…`)`, vbox `[`…`]`, void boxes `h`/`v`, kern `k`, glue `g`, math `$`, `x` current) with tag, line, position and size. Convert units as MiKTeX's `synctex_parser.c` does (`Unit`, `Magnification`, `X Offset`, `Y Offset`, TeX's 1 in origin) so numbers equal the tool's; the fixture test is the check. Reverse: the innermost hbox containing the point, then its child nearest the point; if no box contains it, the nearest box on the page; `None` for a page with no records. Forward: the records of that file (any tag mapping to it, case-insensitively) and line, else the next line up to `line + 5`; the lowest page wins; boxes are the enclosing hboxes of those records on that page, without duplicates.
`map_input`: strip `\\?\`; a path under `link` becomes the same path under `project_root`; then `project_relative_file(raw, "", project_root)` from `build/manager.py` for 8.3 and absolute paths; a file inside `out_dir` is `generated`; anything else is `outside`; a result containing `..` is `outside`.
Porting is allowed: if LaTeX Workshop's SyncTeX reader is used, check its file's licence header is MIT and add it to `docs/LICENCES.md` in the existing format.

- [ ] **Step 5: Run the tests and see them pass**

Same command. Expected: PASS.

- [ ] **Step 6: Commit**

`git commit -m "feat: read SyncTeX data and map its inputs to project files"`

---

### Task 3: The jump routes, the cache and the oracle check

**Files:**
- Modify: `backend/studio/api/routes_builds.py`
- Modify: `backend/studio/errors.py`
- Modify: `backend/studio/api/app.py` (cache on `app.state`)
- Test: `tests/backend/test_routes_builds.py`, `tests/backend/test_synctex_real.py` (marker `tex`)

**Interfaces:**
- Consumes: `SyncTex`, `Source`, `Box`, `SyncTexUnreadable` (Task 2); `synctex_path_for` (Task 1).
- Produces:
  - `POST /api/v1/builds/{id}/synctex/forward` body `{file: str, line: int}` → `{page: int, boxes: [{x, y, w, h}]}`.
  - `POST /api/v1/builds/{id}/synctex/reverse` body `{page: int, x: float, y: float}` → `{file: str, line: int, in_project: bool, kind: "project" | "generated" | "outside"}`.
  - Errors: `NoSynctex` (`code "no_synctex"`, 404), `NotInPdf` (`code "not_in_pdf"`, 404), existing `BuildNotFound`, existing `PathOutsideProject` (400) for a `file` with `..`, a drive or a leading `/`.
  - `app.state.synctex`: keeps the parsed `SyncTex` of at most 8 builds, newest used kept; thread-safe (routes run in the thread pool).

- [ ] **Step 1: Write the failing route tests** (fake build as the file's existing `fake_build` does; place the Task 2 fixture as the build's `synctex_path_for(preview)`, with the project root the fixture's)

```python
def test_reverse_answers_project_relative(client, ...):
    r = client.post(f"/api/v1/builds/{bid}/synctex/reverse", json={"page": 1, "x": 200, "y": 250})
    assert r.json() == {"file": "ch/two.tex", "line": 1, "in_project": True, "kind": "project"}
def test_reverse_outside_sends_only_the_file_name(...)   # no "\\" or ":" in "file"
def test_reverse_on_an_empty_page_is_not_in_pdf(...)
def test_forward_answers_page_and_boxes(...)
def test_forward_for_a_file_the_build_never_read_is_not_in_pdf(...)   # "refs.bib"
def test_forward_refuses_a_path_leaving_the_project(...)             # "../x.tex", "C:/x.tex" -> 400
def test_no_synctex_file_is_no_synctex(...)                          # removed, and a build with no preview
def test_a_damaged_synctex_file_is_no_synctex(...)                   # garbage bytes, and a truncated gzip
def test_after_the_preview_is_trimmed_the_route_says_no_synctex(...) # prune_builds with a newer build
```

- [ ] **Step 2: Run them and see them fail**

Run: `.venv\Scripts\python -m pytest -q tests/backend/test_routes_builds.py -k synctex`
Expected: FAIL (404 for the unknown routes).

- [ ] **Step 3: Implement**

Routes as plain `def` like the others. `link` is `paths.links / project.id` when `paths.links` is set, else `None`; `out_dir` from `_output_dir(conn, request, project, b.root)`. Load through `app.state.synctex`, turning `SyncTexUnreadable` and a missing file into `NoSynctex`. Messages: `NoSynctex("Compile again to jump between the source and the PDF")`, `NotInPdf("Nothing in the PDF for this place")`.

- [ ] **Step 4: Run the route tests and see them pass**

Same command. Expected: PASS.

- [ ] **Step 5: Write the real checks** (`tests/backend/test_synctex_real.py`, `pytestmark = pytest.mark.tex`, reuse the `build` and `project_with` fixtures by importing them from `test_build_integration` or moving them to `conftest.py` if import does not work)

```python
@pytest.mark.parametrize("engine", ENGINES)
def test_parser_agrees_with_the_tool(build, project_with, engine, ...):
    # project_with(root="src/main.tex", include=True, bib="bibtex", body="\\input{shared}", files={"shared.tex": ...})
    # Grid every 12 pt over each page: wherever the tool's `synctex edit` answer is a project file and the point
    # lies inside an hbox of a body text line, SyncTex.reverse gives the same file and line. For every source line
    # the tool's `synctex view` answers, forward gives the same page and a box overlapping the tool's.
    # Run the tool through studio.tex.invoke.run_tool on the stored preview copy.
@pytest.mark.parametrize("name", ["Réport", "日本"])
def test_a_non_ansi_project_maps_every_input_back(build, project_with, name, ...):
    # every Input of the stored file maps to kind "project", "generated" or "outside"; the project's own .tex files
    # are all "project" with the right relative path; article.cls is "outside"; the .bbl is "generated"
def test_jumps_are_fast_on_200_pages(build, project_with, ...):
    # 200 pages (\section and a paragraph per page, \newpage); first SyncTex.load + reverse under 1 s,
    # then 100 reverse and 100 forward calls each under 50 ms; print the timings for the ledger
```

- [ ] **Step 6: Run the real checks**

Run: `.venv\Scripts\python -m pytest -q -m tex tests/backend/test_synctex_real.py -s`
Expected: PASS; record each difference from the tool that is allowed (off body text) and the timings in the ledger.

- [ ] **Step 7: Commit**

`git commit -m "feat: SyncTeX jump routes, checked against MiKTeX's synctex"`

---

### Task 4: Viewer points and boxes

**Files:**
- Modify: `frontend/src/pdf/viewer.ts`
- Modify: `frontend/src/pdf/textLayer.css` (or a new `frontend/src/pdf/sync.css`)
- Modify: `frontend/src/api/types.ts`
- Test: `frontend/src/pdf/viewer.test.ts`

**Interfaces:**
- Produces, on `Viewer`:
  - `pointAt(clientX: number, clientY: number): { page: number; x: number; y: number } | null` (PDF points from the page's top-left; `null` outside every page).
  - `showBoxes(page: number, boxes: SyncBox[]): void` (scrolls the first box to the middle of the view; overlay fades after 2 s; kept across re-renders until then).
- Produces, in `api/types.ts`: `SyncBox { x: number; y: number; w: number; h: number }`, `ForwardOut { page: number; boxes: SyncBox[] }`, `ReverseOut { file: string; line: number; in_project: boolean; kind: "project" | "generated" | "outside" }`.

- [ ] **Step 1: Write the failing tests**

```ts
it("pointAt gives PDF points at 50, 100 and 200 % and fit width")  // a click at a known offset inside page 2
it("pointAt is null in the gap between pages")
it("showBoxes scrolls the box's page into view and draws one overlay per box")
it("the overlay takes no pointer events and is gone after 2 s")    // fake timers
it("the overlay comes back when its page is re-rendered within the 2 s")  // setZoom while shown
it("under reduced motion the overlay has no animation")
```

- [ ] **Step 2: Run them and see them fail**

Run: `npm --prefix frontend test -- --run src/pdf/viewer.test.ts`
Expected: FAIL (`pointAt` not a function).

- [ ] **Step 3: Implement** in `viewer.ts` using the existing `scale()`, page elements and `GAP_PX`. The overlay sits in the page element above the canvas with `pointer-events: none`; it must not change the text layer's selection behaviour.

- [ ] **Step 4: Run the tests and see them pass**

Same command, then the whole viewer and PDF pane tests: `npm --prefix frontend test -- --run src/pdf src/screens/editor/PdfPane.test.tsx`. Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat: the PDF viewer turns clicks into PDF points and shows SyncTeX boxes"`

---

### Task 5: Ctrl+click to the source, with the line flash

**Files:**
- Create: `frontend/src/pdf/synctex.ts`
- Modify: `frontend/src/screens/editor/PdfPane.tsx`
- Modify: `frontend/src/stores/editor.ts` (`goTo`, `jump`)
- Modify: `frontend/src/screens/editor/CodeEditor.tsx` (`applyJump`)
- Test: `frontend/src/pdf/synctex.test.ts`, `frontend/src/screens/editor/PdfPane.test.tsx`, `frontend/src/stores/editor.test.ts`

**Interfaces:**
- Consumes: `Viewer.pointAt` (Task 4); the reverse route (Task 3); `notify` from `screens/Notices.tsx`; `useProblemsUi.getState().files` (the project's files).
- Produces:
  - `toSource(buildId: string, page: number, x: number, y: number): Promise<void>` in `pdf/synctex.ts`: calls reverse; for `kind "project"` and a file still in the project, `useEditor.getState().goTo(file, line, { flash: true })`; otherwise the matching notice from Global Constraints; `no_synctex` → its notice; `not_in_pdf` → "No source line for this spot."
  - `goTo(path: string, line: number, opts?: { flash?: boolean }): Promise<void>`; `jump: { path; line; flash?: boolean } | null`.

- [ ] **Step 1: Write the failing tests**

```ts
// synctex.test.ts (api mocked)
it("a project answer opens the file at the line with a flash")
it("an outside answer notifies 'This part of the PDF comes from article.cls, outside the project.'")
it("a .bbl answer notifies the bibliography wording; another generated file the plain one")
it("a file no longer in the project notifies '{name} is no longer in the project.'")
it("no_synctex notifies 'Compile again to jump between the source and the PDF.'")
it("not_in_pdf notifies 'No source line for this spot.'")
// PdfPane.test.tsx
it("Ctrl+mousedown on a page prevents the default, so no selection starts")
it("Ctrl+click calls toSource with the build id of the PDF shown and the point")
it("a Ctrl+drag of more than 4 px makes no jump")
it("a plain click makes no jump")
// editor.test.ts / CodeEditor
it("a jump with flash marks the line for about 1 s, and without animation under reduced motion")
```

- [ ] **Step 2: Run them and see them fail**

Run: `npm --prefix frontend test -- --run src/pdf/synctex.test.ts src/screens/editor/PdfPane.test.tsx src/stores/editor.test.ts`
Expected: FAIL.

- [ ] **Step 3: Implement**

The build id comes from the PDF URL (`buildIdOf` in `PdfPane.tsx`). The flash is a CodeMirror line decoration added by `applyJump` and removed after 1000 ms.

- [ ] **Step 4: Run the tests and see them pass**

Same command, then the whole frontend suite: `npm --prefix frontend test -- --run`. Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat: Ctrl+click in the PDF opens the source line"`

---

### Task 6: Show in PDF (button and Ctrl+Alt+J)

**Files:**
- Modify: `frontend/src/pdf/synctex.ts`
- Modify: `frontend/src/screens/editor/PdfPane.tsx`
- Modify: `frontend/src/screens/editor/EditorScreen.tsx` (key and palette entry)
- Modify: `frontend/src/screens/editor/keys.ts` (`SHORTCUTS.showInPdf: "Ctrl+Alt+J"`)
- Test: `frontend/src/pdf/synctex.test.ts`, `frontend/src/screens/editor/PdfPane.test.tsx`, `frontend/src/screens/editor/EditorScreen.test.tsx`

**Interfaces:**
- Consumes: `Viewer.showBoxes` (Task 4); the forward route (Task 3); the active tab and its `cursor.line` from `useEditor`.
- Produces: `toPdf(buildId: string, file: string, line: number, viewer: Viewer): Promise<void>` in `pdf/synctex.ts`; a way for `EditorScreen` to ask the PDF pane to show the cursor (the builder's choice: a small store or an event, as the pane already owns the viewer).

- [ ] **Step 1: Write the failing tests**

```ts
it("toPdf shows the boxes on the page the route gives")
it("not_in_pdf notifies 'This line isn't in the PDF.'")
it("no_synctex notifies the Compile again wording")
it("the button has the tooltip from the spec, and is disabled with 'Compile first' when no PDF is shown")
it("Ctrl+Alt+J sends the active tab's path and cursor line")
it("Ctrl+Alt+J does nothing when no PDF is shown")
it("below the narrow width the button is an icon button with the same tooltip")
it("the palette lists 'Show in PDF' with Ctrl+Alt+J")
```

- [ ] **Step 2: Run them and see them fail**

Run: `npm --prefix frontend test -- --run src/pdf/synctex.test.ts src/screens/editor/PdfPane.test.tsx src/screens/editor/EditorScreen.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement** the button after Fit page with a crosshair icon from Lucide (already a dependency), following the toolbar's existing wide/icon pattern (`styles.wide`, `styles.icon`).

- [ ] **Step 4: Run the tests and see them pass**

Same command, then `npm --prefix frontend test -- --run`. Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat: Show in PDF puts a box round the cursor's line"`

---

### Task 7: PDF search

**Files:**
- Create: `frontend/src/pdf/search.ts`
- Create: `frontend/src/screens/editor/PdfSearch.tsx` (and its CSS module)
- Modify: `frontend/src/pdf/viewer.ts`, `frontend/src/screens/editor/PdfPane.tsx`
- Test: `frontend/src/pdf/search.test.ts`, `frontend/src/screens/editor/PdfSearch.test.tsx`, `frontend/src/pdf/viewer.test.ts`

**Interfaces:**
- Produces:
  - `findMatches(pages: string[][], query: string): Match[]` in `pdf/search.ts`, where `pages[p][i]` is the text of item `i` on page `p + 1` and `Match = { page: number; start: { item: number; offset: number }; end: { item: number; offset: number } }`. NFKC on both sides, case ignored, runs of whitespace and line breaks as one space, matches across items and line ends within a page, never across pages.
  - On `Viewer`: `pageTexts(): Promise<string[][]>` (read once per loaded PDF, kept until the next `load`), `setMatches(matches: Match[], current: number): void` (highlights on rendered pages, and on pages rendered later; the current one stronger and scrolled into view), `clearMatches(): void`.

- [ ] **Step 1: Write the failing tests**

```ts
// search.test.ts
it("ignores case and treats runs of whitespace and line breaks as one space")
it("matches 'fi' against the ligature 'ﬁ' (NFKC)")
it("matches across two items on one page, never across pages")
// PdfSearch.test.tsx and PdfPane
it("Ctrl+F with focus in the PDF pane opens the field; in the editor it does not")
it("shows '3 of 12' and 'No matches'")
it("Enter goes to the next match and Shift+Enter to the previous, wrapping round")
it("Esc closes the field and clears the highlights")
it("runs on Enter or after a short pause, not on every key")
it("a PDF with no text says 'This PDF has no searchable text'")
it("after a rebuild the field stays open and the current match is the first at or after the page in view")
// viewer.test.ts
it("highlights are drawn on a page rendered after setMatches, and text selection still works over them")
```

- [ ] **Step 2: Run them and see them fail**

Run: `npm --prefix frontend test -- --run src/pdf src/screens/editor/PdfSearch.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement.** How highlights are drawn is the builder's choice (CSS Custom Highlight API over the text layer's text nodes, or marked spans), provided jsdom tests can check which ranges are marked. The search button follows the toolbar's wide/icon rules; the open field may take the toolbar's spare width.

- [ ] **Step 4: Run the tests and see them pass**

Same command, then `npm --prefix frontend test -- --run`. Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat: search the PDF"`

---

### Task 8: Journey J7, layout checks and status

**Files:**
- Modify: `tests/backend/ui/test_journeys.py` (add J7)
- Modify: `tests/backend/ui/test_window_sizes.py` (Show in PDF button; search field open)
- Modify: `docs/superpowers/project-status.md`
- Create: `docs/superpowers/plans/2026-12-18-phase-2a-ledger.md`

- [ ] **Step 1: Write J7** (real Edge, a two-file project in `tmp_path`, as J6 does)

```python
def test_j7_jump_between_source_and_pdf(studio, edge_factory, tmp_path):
    # compile; Ctrl+click on the heading made by chapters/one.tex -> that tab active, cursor on its line
    # put the cursor on a line of main.tex; Ctrl+Alt+J -> an overlay box on the right page, gone after about 2 s
    # Ctrl+click on the page header (from article.cls) -> the outside notice
    # plain drag over a word still copies it (J6's _copy_word)
    # Ctrl+F in the PDF pane, search a phrase that wraps a line -> "1 of 1"; Esc clears
```
Add to the window-size checks: the toolbar with the new button, and with the search field open at 1024x768 and 1366x768, passes the existing layout rules.

- [ ] **Step 2: Build the frontend and run them**

Run: `npm --prefix frontend run build`, then `.venv\Scripts\python -m pytest -q -m browser tests/backend/ui`
Expected: PASS, J1 to J7 (J3 opt-in) and the window sizes.

- [ ] **Step 3: Run the fast set and the whole frontend suite**

Run: `.venv\Scripts\python -m pytest -q -m "not tex and not browser"` and `npm --prefix frontend test -- --run`
Expected: PASS; record the counts.

- [ ] **Step 4: Update the status and write the ledger**

Add a "Phase 2a, source and PDF" row to `project-status.md` (and the 0.1.5 release, which the table lacks), and write the ledger: what was built, the oracle differences allowed, the timings, rulings, deferred findings.

- [ ] **Step 5: Commit**

`git commit -m "test: journey J7 and layout checks for SyncTeX and PDF search; docs: 2a status and ledger"`

The release check (`scripts/release_check.py`) and the release itself follow `docs/releasing.md`, after the user approves the merge.
