# Plan 7: Tidy-up Before Phase 2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the open items still real on 2026-12-14 that the user could notice, and add text selection and copying to the PDF pane.

**Architecture:** Mostly small, independent changes in the React frontend (`frontend/src`), one new backend route (`POST /projects/{id}/watch`), and a pdf.js `TextLayer` added to our own canvas viewer (`frontend/src/pdf/viewer.ts`). No new packages.

**Tech Stack:** Python 3.14, FastAPI, pytest; React 19, TypeScript, Zustand, Vitest 5.1, jsdom; pdfjs-dist 6.5.438; Playwright with real Edge for browser tests.

**Spec:** `docs/superpowers/specs/2026-12-14-plan-7-tidy-up-design.md` (sections 6 to 9 bind this plan; sections 11 and 12 are parked for Phase 2 and are **not** built). Interface spec: `docs/superpowers/specs/2026-11-08-interface-design.md`.

## Global Constraints

- Run pytest, npm and anything that builds **only from PowerShell, never Git Bash.**
- Never change MiKTeX or its settings. TeX lookups always run with the installer off. Never pass `--run-miktex-install`. Tests never touch the user's real LaTeX folders. Do not run `--run-recycle-bin` or `--run-onedrive`.
- Commit only on the plan's branch `plan-7-tidy-up`, in a worktree. Merging and every push are the user's. The worktree cannot write to `mylatex-public`: at the end, write a replay `.cmd` (as in Plans 6b and 6c: `git diff --binary` per private commit, `git apply --index`, a commit with the same message under the public identity) and stop.
- `docs/superpowers` is public: no personal paths, names or emails in anything written there.
- Use the main repository's `.venv` from the worktree root. Run `npm ci --prefix frontend` once in the worktree first.
- Fast set: `<main repo>\.venv\Scripts\python -m pytest -q -m "not tex and not browser"`. Baseline before Plan 7: 1759 passed, 2 skipped. Frontend: `npm --prefix frontend test -- --run`, baseline 429 passed. Record the real baselines in the ledger.
- No new packages (frontend or backend). The CSP is unchanged.
- Every user-visible string below is exact copy: use it verbatim.
- Match the surrounding style: short doc comments that say why, plain messages, existing test helpers (`mockApi`, fixtures in `frontend/src/test/`, `client`/`project` fixtures in pytest).
- Not in this plan (parked by the user for Phase 2): keeping typing when another window removes the project (design section 11), and PDF search (design section 12). Item 8 of the design was found already fixed: build nothing for it.

## Review Focus

1. **A reconnect after a backend restart, for a project that still exists:** the watcher starts again, "last opened" does not change, and file changes made meanwhile still arrive. Test in Task 1.
2. **Draft retries while the backend is down, and after it answers again:** no sends while down (as now); after reconnecting, the wait is back to 1 s and pending text goes at once. Test in Task 2.
3. **A PDF of a few hundred pages:** pages far from the view release their text layer with their canvas. Test in Task 6.
4. **Text selection in dark mode:** the page stays white and the selection is visible; copying gives the word. Test in Task 6 (browser).
5. **Zoom during a render:** the place is kept and no page is drawn twice. Test in Task 5.

---

## File structure

- Backend: `backend/studio/api/routes_projects.py` (new route); test `tests/backend/test_routes_projects.py`.
- Stores: `frontend/src/stores/projects.ts` (reconnect, TeX error), `frontend/src/drafts/sender.ts` (back-off).
- Components: `frontend/src/components/Dialog.tsx` (`closable`), `frontend/src/components/Menu.tsx` and `Menu.module.css` (`disabled`, `title`, max height).
- Screens: `screens/projects/ProjectList.tsx`, `screens/settings/sections/Tex.tsx`, `screens/settings/SettingRow.tsx`, `screens/editor/ProblemsPanel.tsx`, `screens/editor/TopBar.tsx`, `screens/editor/HistoryTab.tsx`, `screens/editor/Tabs.tsx`, `screens/Notices.tsx`.
- PDF: `frontend/src/pdf/viewer.ts`, new `frontend/src/pdf/textLayer.css`.
- Browser test: `tests/backend/ui/test_journeys.py` (new J6).
- Docs: `docs/LICENCES.md`, interface spec section 12, `docs/superpowers/project-status.md`, new ledger `docs/superpowers/plans/2026-12-14-plan-7-ledger.md`.

### Task 1: A removed project stays removed (item 2)

**Files:**
- Modify: `backend/studio/api/routes_projects.py`, `frontend/src/stores/projects.ts`
- Test: `tests/backend/test_routes_projects.py`, `frontend/src/stores/projects.test.ts`

**Interfaces:**
- Produces: `POST /api/v1/projects/{id}/watch` → 204. Unknown id: 404 `not_found` (as `get_project` raises). Folder missing: 404 `project_missing` (use `live_project`). Calls `request.app.state.watch.ensure(p.id, Path(p.path))` and nothing else: it never changes the database (no `last_opened_at` bump, no registration).

- [ ] **Step 1: Write the failing backend tests**

```python
def test_watch_restarts_the_watcher_without_touching_the_project(client, project):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    client.app.state.watch.stop_all()
    before = client.get(f"/api/v1/projects/{p['id']}").json()
    assert client.post(f"/api/v1/projects/{p['id']}/watch").status_code == 204
    assert p["id"] in client.app.state.watch.watched()
    assert client.get(f"/api/v1/projects/{p['id']}").json() == before


def test_watch_unknown_project_is_404_and_registers_nothing(client, project):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    assert client.delete(f"/api/v1/projects/{p['id']}?mode=forget").status_code == 204
    r = client.post(f"/api/v1/projects/{p['id']}/watch")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert client.get("/api/v1/projects").json() == []
```

- [ ] **Step 2: Run them to see them fail.** `…\python -m pytest -q tests/backend/test_routes_projects.py -k watch`. Expected: FAIL (404 or 405 for the route).

- [ ] **Step 3: Add the route** in `routes_projects.py`, next to `/projects/{id}/relink`, taking `project: Annotated[Project, Depends(live_project)]`.

- [ ] **Step 4: Change the reconnect subscription** in `stores/projects.ts` (the one that posts `/projects/open` after a reconnect) to `api.post(`/projects/${p.id}/watch`)`. On an `ApiError` with `code === "not_found"`, call the existing `leaveGone(p.id, "removed")`. Other errors are ignored, as now.

- [ ] **Step 5: Frontend tests** in `projects.test.ts`:
  - `"projects store: a reconnect re-watches the open project by id and never posts /projects/open"`. Set `current: "p1"` and the list, mock `"POST /projects/p1/watch": undefined`, take the connection down then back. Assert the calls include `POST /projects/p1/watch` and not `POST /projects/open`.
  - `"projects store: a reconnect that finds the open project gone leaves it with the removed banner"`. Mock the watch with a 404 `not_found` response. After the reconnect, assert `current` is null and `useAppNotices.getState().gone` is `"This project was removed from the list in another window."`.

- [ ] **Step 6: Run** the two test files (pytest command above, and `npm --prefix frontend test -- --run src/stores/projects.test.ts`). Expected: PASS.

- [ ] **Step 7: Commit:** `fix: a reconnect re-watches the open project by id, so a removed project never comes back`.

### Task 2: Draft retries back off (item 3)

**Files:**
- Modify: `frontend/src/drafts/sender.ts`
- Test: `frontend/src/drafts/sender.test.ts`

**Interfaces:**
- Produces: `export const RETRY_MS: readonly number[] = [1000, 2000, 4000, 8000, 16000, 30000]`. It replaces today's `RETRY_MS = 1000` and is exported for tests. The k-th consecutive failure of a path waits `RETRY_MS[min(k-1, 5)]`. Every later failure waits 30 s.

- [ ] **Step 1: Write the failing tests** with fake timers and a `put` that rejects a set number of times:
  - `"draft sender: failed sends back off 1, 2, 4, 8, 16 then 30 s"`. Advance the timers and assert the `put` call count at 1000, 3000, 7000, 15000, 31000 and 61000 ms after the first failure: 2, 3, 4, 5, 6, 7 calls.
  - `"draft sender: a success resets the wait to 1 s"`. Fail three times, succeed once, then fail again. The next retry comes after 1000 ms.
  - `"draft sender: a new edit resets the wait"`. After three failures, call `edited()`. The send follows the normal timing (1 s idle).
  - `"draft sender: reconnecting sends pending text at once and resets the wait"`. Set the connection down and fail a few times, then bring it back. Pending text is sent immediately, and a following failure waits 1000 ms.

- [ ] **Step 2: Run** `npm --prefix frontend test -- --run src/drafts/sender.test.ts`. Expected: the new tests FAIL.

- [ ] **Step 3: Implement.** Add a `failures` count to `Entry`. Increment it on each failure. Reset it to 0 on success, in `edited()`, and in the reconnect flush. `schedule(path, e, RETRY_MS[Math.min(e.failures - 1, RETRY_MS.length - 1)])` replaces `schedule(path, e, RETRY_MS)`. Update the doc comment on `RETRY_MS`.

- [ ] **Step 4: Run** the file again. Expected: PASS, including the existing sender tests. Fix any test that imported the old number by using `RETRY_MS[0]`.

- [ ] **Step 5: Commit:** `fix: failed draft sends back off up to 30 s instead of retrying every second forever`.

### Task 3: A failed TeX check says so (item 5)

**Files:**
- Modify: `frontend/src/stores/projects.ts`, `frontend/src/screens/projects/ProjectList.tsx`, `frontend/src/screens/settings/sections/Tex.tsx`
- Test: `frontend/src/stores/projects.test.ts`, `frontend/src/screens/projects/ProjectList.test.tsx`, `frontend/src/screens/settings/SettingsScreen.test.tsx`

**Interfaces:**
- Produces: a new `texError: string | null` in the projects store, initially `null`. `loadTex` and `recheckTex` set it to the error's message (`messageOf`-style: `ApiError`/`Error` message, else `"Something went wrong."`) when the request fails, and to `null` when one succeeds. They still re-throw, as callers already `catch`.

- [ ] **Step 1: Write the failing tests:**
  - store: `"projects store: a failed TeX check records its message and a later success clears it"`.
  - ProjectList: `"project list: a failed TeX check says Couldn't check TeX, and Re-check stays enabled"`. Mock `GET /tex/status` to fail with message `"Network error"`. Assert the status text is `Couldn't check TeX`, its `title` is `Network error`, and the Re-check button is enabled.
  - Settings › TeX: `"settings: TeX section says Couldn't check TeX when the check failed"`. The text is `Couldn't check TeX: Network error`.

- [ ] **Step 2: Run** the three files. Expected: the new tests FAIL.

- [ ] **Step 3: Implement.**
  - ProjectList's status span shows `Checking TeX…` only while `texChecking`, or while `!tex && !texError`. When there is no status and `texError` is set, it shows `Couldn't check TeX` with `title={texError}`.
  - `Tex.tsx`: where it returns `Checking TeX…` for `!tex`, return `Couldn't check TeX: <texError>` when `texError` is set and nothing is checking.
  - Add `texError: null` to the store's initial state and to the test `beforeEach` resets that list every field.

- [ ] **Step 4: Run** the three files. Expected: PASS.

- [ ] **Step 5: Commit:** `fix: a failed TeX check says so instead of "Checking TeX…" forever`.

### Task 4: A package install can't be cancelled halfway (item 6)

**Files:**
- Modify: `frontend/src/components/Dialog.tsx`, `frontend/src/screens/editor/ProblemsPanel.tsx`
- Test: `frontend/src/components/Dialog.test.tsx`, `frontend/src/screens/editor/ProblemsPanel.test.tsx`

**Interfaces:**
- Produces: a `Dialog` prop `closable?: boolean`, default `true`. When `false`, the header's Close button is not rendered and Esc does nothing. Focus still stays trapped in the dialog.

- [ ] **Step 1: Write the failing tests:**
  - Dialog: `"dialog: closable false hides Close and ignores Esc"`. `onClose` is not called on Esc, and there is no button named `Close`.
  - ProblemsPanel: `"problems: while a package installs, the dialog can't be closed and says it is installing"`.
    - Make `POST /tex/packages/install` a promise the test resolves itself.
    - Click Install. Assert the text `Installing siunitx.sty…, this can take a minute`, that no `Cancel` button exists, and that Esc leaves the dialog open.
    - Resolve the promise. Assert the dialog closes and a compile starts (`POST /projects/p1/builds`).
  - Keep the existing test that Cancel works before Install is pressed.

- [ ] **Step 2: Run** both files. Expected: the new tests FAIL.

- [ ] **Step 3: Implement.**
  - `Dialog`: when `closable` is false, skip the Close button and return early from the Esc branch.
  - `ProblemsPanel`'s install dialog: `closable={!install.busy}`, and `onClose` ignores calls while busy.
  - While busy, the footer has only the Install button, disabled, and the body shows `Installing ${install.file}…, this can take a minute`.

- [ ] **Step 4: Run** both files. Expected: PASS.

- [ ] **Step 5: Commit:** `fix: the package install dialog stays open until the install ends`.

### Task 5: PDF zoom and resize keep the place (item 4, second half)

**Files:**
- Modify: `frontend/src/pdf/viewer.ts`
- Test: `frontend/src/pdf/viewer.test.ts`

**Interfaces:**
- Consumes: today's `scrollToPage(n)`.
- Produces: a private `anchor()` that returns `{ page, fraction }`, where `fraction` is the share of that page's height above the view's top edge (0 to 1). It also produces `restore({ page, fraction })`, which sets `scrollTop` so the same point is at the top again. `setZoom` and the fit-zoom `ResizeObserver` call `anchor()` before `layout()` and `restore()` after it, instead of `scrollToPage(page)`. `setPage` and `load` keep `scrollToPage`.

- [ ] **Step 1: Write the failing tests** with the same jsdom geometry stubs as the existing "releases pages" test (page n at `(n - 1) * height`, scaled by the zoom):
  - `"pdf viewer keeps the point at the top of the view when zooming"`. Scroll to 40 % down page 5 at 100 %, then zoom to 200 %. `scrollTop` puts 40 % of page 5 at the top, within 2 px.
  - `"pdf viewer keeps the place when a fit zoom follows a resize"`. The same check, with the resize callback triggered.
  - `"pdf viewer: zooming during a render draws each page once"` (Review Focus 5). Make `render()` return a task whose promise the test resolves. Zoom while page 1 renders, then resolve. Assert the rendered page 1 has exactly one canvas, and that the cancelled task's `cancel` was called once.

- [ ] **Step 2: Run** `npm --prefix frontend test -- --run src/pdf/viewer.test.ts`. Expected: the first two FAIL.

- [ ] **Step 3: Implement** `anchor()` and `restore()` from the page elements' `offsetTop` and `offsetHeight` (the gap included as `scrollToPage` does). Set `programmaticTop` after the restore, as `scrollToPage` does, so the scroll handler doesn't change `page`.

- [ ] **Step 4: Run** the file. Expected: PASS, including the existing viewer tests.

- [ ] **Step 5: Commit:** `fix: zooming or resizing the PDF keeps the same place on the page`.

### Task 6: Select and copy text in the PDF (design 6.2)

**Files:**
- Modify: `frontend/src/pdf/viewer.ts`, `docs/LICENCES.md`
- Create: `frontend/src/pdf/textLayer.css`
- Test: `frontend/src/pdf/viewer.test.ts`, `tests/backend/ui/test_journeys.py`

**Interfaces:**
- Consumes: pdfjs-dist 6.5 `TextLayer` (`new TextLayer({ textContentSource, container, viewport })`, `.render(): Promise`, `.cancel()`), and `page.streamTextContent()` or `page.getTextContent()`.
- Produces: each rendered page element holds its canvas, then a `div.textLayer` sized to the page. `release(n)` and `clearRendered()` cancel and remove the text layer with the canvas. A page whose text layer fails to render keeps its canvas (selection just isn't offered there). The viewer's doc comment no longer says there is no text layer.

- [ ] **Step 1: Write the failing unit tests.** Extend the `vi.mock("pdfjs-dist")` in `viewer.test.ts`. Add a fake `TextLayer` class that records constructions and cancels and appends one span. Add `getTextContent`/`streamTextContent` to the fake page.
  - `"pdf viewer gives each rendered page a text layer over its canvas"`. `[data-page="1"] .textLayer` exists after the canvas, with the same size as the page element.
  - `"pdf viewer releases a page's text layer with its canvas"` (Review Focus 3). Using the 100-page geometry of the existing release test, scroll to page 81. Page 1 has no `.textLayer`, and fewer than 15 text layers exist in the whole document.
  - `"pdf viewer: a text layer that fails keeps the page's canvas"`.
  - `"pdf viewer: zooming rebuilds the text layers at the new scale"`. The newest `TextLayer` was made with the zoomed viewport's width.

- [ ] **Step 2: Run** the file. Expected: the new tests FAIL.

- [ ] **Step 3: Implement.**
  - After the canvas render succeeds, and still in the same generation, create a `div` with class `textLayer`, append it to the page element, and render a `TextLayer` into it. Use the CSS-pixel viewport (`p.getViewport({ scale: s })`), not the device-pixel one.
  - Set `--scale-factor` and `--total-scale-factor` to `s` on the page element, which pdf.js's CSS needs.
  - The page element is `position: relative`.
  - Keep text layers in a map by page next to `tasks`, so `release` and `clearRendered` can cancel them.

- [ ] **Step 4: Add `textLayer.css`.** Import it in `viewer.ts`. Copy only the `.textLayer` rules from `frontend/node_modules/pdfjs-dist/web/pdf_viewer.css`, from `.textLayer {` through its `::selection` rules, without the `.highlight` rules (PDF search is parked). Flatten the CSS nesting if the build warns. Keep the page sheet white in dark mode as today. A header comment names the source file, the version (6.5.438) and the licence (Apache-2.0).

- [ ] **Step 5: Record the copied CSS** in `docs/LICENCES.md`, in the existing `pdfjs-dist` row: "includes the text-layer rules of `web/pdf_viewer.css`".

- [ ] **Step 6: Run** the viewer tests and the CSP test (`npm --prefix frontend test -- --run src/pdf`), then the whole frontend suite and `npm --prefix frontend run build`. Expected: PASS, and a clean build.

- [ ] **Step 7: Browser test J6** in `test_journeys.py`: `test_j6_select_and_copy_pdf_text(studio, edge_factory, tmp_path)`.
  - Write a one-page article with the body `Selectable words in the PDF.`, then open and compile it (the `_open`/`_compile` helpers, expecting `Built at`).
  - Double-click the word `Selectable` in `[aria-label='PDF pages'] .textLayer`, press Control+C, and read the clipboard the way `tests/backend/ui/test_kill.py` reads it. It equals `Selectable`.
  - Switch to dark appearance (Settings › Appearance or the theme toggle). Check that the page element's background is still white (`rgb(255, 255, 255)`), and that double-click plus Control+C still gives `Selectable` (Review Focus 4).
  - Run it once from PowerShell: `…\python -m pytest -q -m browser tests/backend/ui/test_journeys.py -k j6`. It needs MiKTeX (a normal build, no installs). Expected: PASS.

- [ ] **Step 8: Commit:** `feat: text in the PDF pane can be selected and copied`.

### Task 7: Menus: a scrolling tall menu, and Compile options paused while disconnected (items 7 and 9)

**Files:**
- Modify: `frontend/src/components/Menu.tsx`, `frontend/src/components/Menu.module.css`, `frontend/src/screens/editor/TopBar.tsx`
- Test: `frontend/src/components/Menu.test.tsx`, `frontend/src/screens/editor/EditorScreen.test.tsx` (or the existing TopBar test home)

**Interfaces:**
- Produces: `Menu` props `disabled?: boolean` (passed to the trigger button) and `triggerTitle?: string` (the trigger's `title`). The open menu has `max-height: calc(100vh - 8px)` (in zoomed units, divided by the CSS zoom as `show()` does) and `overflow-y: auto`. Arrow-key focus calls `scrollIntoView({ block: "nearest" })` on the focused item.

- [ ] **Step 1: Write the failing tests:**
  - `"menu: a disabled trigger can't open the menu"`.
  - `"menu: the open menu is limited to the window's height and scrolls"`. Check the inline or computed `max-height` and `overflow-y: auto`. Check that ArrowDown calls `scrollIntoView` on the newly focused item (spy on `HTMLElement.prototype.scrollIntoView`).
  - `"top bar: Compile options is disabled with the paused tooltip while disconnected"`. With the connection `down`, the `Compile options` button is disabled and its title is `Saving and compiling are paused while the app reconnects.`.

- [ ] **Step 2: Run** the files. Expected: FAIL.

- [ ] **Step 3: Implement.** In `TopBar.tsx`, pass `disabled={down}` and `triggerTitle={down ? PAUSED : undefined}` to the Compile options `Menu`.

- [ ] **Step 4: Run** the files, then the Plan 6b window-size test once, since menu geometry changed: `…\python -m pytest -q -m browser tests/backend/ui/test_window_sizes.py`. Expected: PASS.

- [ ] **Step 5: Commit:** `fix: tall menus scroll inside the window, and Compile options pauses while disconnected`.

### Task 8: History seconds, the changed-outside tooltip, and notices with a button (items 10, 13 and 14)

**Files:**
- Modify: `frontend/src/screens/editor/HistoryTab.tsx`, `frontend/src/screens/editor/Tabs.tsx`, `frontend/src/screens/Notices.tsx`, `docs/superpowers/specs/2026-11-08-interface-design.md` (section 12, the Notices line)
- Test: `frontend/src/screens/editor/History.test.tsx`, `frontend/src/screens/editor/Tabs.test.tsx`, `frontend/src/screens/Notices.test.tsx`

**Interfaces:**
- Produces:
  - In `HistoryTab.tsx`, `clock(t, withSeconds)`. A version shows seconds when the version listed just before or just after it, in the same day group, has the same hour and minute.
  - In `Notices.tsx`, a notice that has an `action` behaves as `persistent`: no fade, and a Close button.

- [ ] **Step 1: Write the failing tests:**
  - `"history: versions saved in the same minute show seconds; others show hours and minutes"`. Three entries: 13:40:05, 13:40:52, 13:12:00. The texts are `13:40:52`, `13:40:05`, `13:12`.
  - `"tabs: a file changed outside the app has a tooltip on its warning icon"`. The element with title `Changed outside the app` exists in the tab, and the hidden text `changed outside the app` is still there.
  - `"notices: a notice with a button stays until closed"`. Using fake timers, advance by `NOTICE_MS * 2`. The notice is still there, with buttons `Switch to it` and `Close`. Clicking Close removes it.
  - `"notices: a notice without a button still fades after 6 s"`. This is the existing behaviour; keep or adapt the current test.

- [ ] **Step 2: Run** the three files. Expected: the new tests FAIL.

- [ ] **Step 3: Implement.**
  - In `Tabs.tsx`, the `TriangleAlert`'s wrapper gets `title="Changed outside the app"`.
  - In `Notices.tsx`, use `const sticky = item.persistent || item.action !== undefined` wherever `item.persistent` is read.
  - In interface spec section 12, change the Notices line to "Notices (bottom right, fade after 6 s unless they have a button, also announced politely to screen readers)". Add one sentence: "A notice with a button stays until it is closed or its button is used (Plan 7)."

- [ ] **Step 4: Run** the three files. Expected: PASS.

- [ ] **Step 5: Commit:** `fix: History shows seconds within a minute, the changed-outside icon has a tooltip, notices with a button stay`.

### Task 9: Duplicate is announced, and setting errors survive tabbing (items 11 and 12)

**Files:**
- Modify: `frontend/src/screens/projects/ProjectList.tsx`, `frontend/src/screens/settings/SettingRow.tsx`
- Test: `frontend/src/screens/projects/ProjectList.test.tsx`, `frontend/src/screens/settings/SettingsScreen.test.tsx`

**Interfaces:**
- Produces:
  - In `SettingRow`, the control's own validation message and the store error are kept apart: `invalid` (set by `onInvalid`) and `error` (set by `run`). The row shows `invalid ?? error`. `onInvalid(null)` clears only `invalid`. `run` clears both.
  - In `ProjectList`, a visually hidden polite live region (`role="status"`, the existing `srOnly` style pattern) holds the last announcement.

- [ ] **Step 1: Write the failing tests:**
  - `"project list: Duplicate announces the copy and focuses its row"`. After Duplicate of `Thesis` returns `Thesis (copy)`, the live region's text is `Duplicated as Thesis (copy)`, and `document.activeElement` is the `tr` of the new id.
  - `"settings: tabbing out of an unchanged field keeps the row's store error"`. A `PATCH /settings` that fails with message `Disk full`. After focusing the field and leaving it unchanged, `Disk full` is still shown.
  - `"settings: fixing an out-of-range number clears only its own message"`. This is the existing behaviour; keep or adapt the test.

- [ ] **Step 2: Run** both files. Expected: the new tests FAIL.

- [ ] **Step 3: Implement.** In `ProjectList.duplicate`, after `setSelectedId(made.id)`, set the announcement to `Duplicated as ${made.name}`. Focus the new row once it renders, with the same query `moveSelection` uses: `tr[data-id="…"]`, in an effect or after the state update settles.

- [ ] **Step 4: Run** both files. Expected: PASS.

- [ ] **Step 5: Commit:** `fix: Duplicate is announced and focused; leaving an unchanged setting keeps its error`.

### Task 10: Look at the two items in the running app (design section 7)

**Files:**
- Possibly modify: `frontend/src/screens/editor/EditorScreen.tsx` (bottom panel default) or `PdfPane.module.css`, only if a fault is found
- Test: `tests/backend/ui/test_window_sizes.py` only if a fault is found and fixed

- [ ] **Step 1: Look at the app.** Start Studio from the worktree with a throwaway data folder (`PYTHONPATH=backend`, `python -m studio --data-dir <tmp> --root <tmp project>`), on a temporary project that has a saved history (save `main.tex` three times). In Edge at 1024x768 and 1366x768, light theme, `ui.scale` 100:
  - Open the History tab at the default bottom-panel height and count the whole version rows visible.
  - Look at the PDF toolbar after a build.
  - Take screenshots into the plan's git-ignored workspace.

- [ ] **Step 2: Judge by these rules.**
  - **History:** a fault is fewer than 2 whole version rows visible under one day heading at the default height. If it is a fault, the fix is only for the History tab: when the History tab is chosen and the panel is at its default (`bottom_user_set` false), the panel opens at `FAILED_BOTTOM_PX` (196 px), as a failed build already does. Write a test for that in `EditorScreen.test.tsx`.
  - **PDF toolbar:** wrapping onto two rows is allowed. A fault is a control that is clipped, overlapped, or outside the pane (the Plan 6b `layout_faults` rules). The window-size test already checks this. If it passes and the screenshots show no overlap, nothing changes.

- [ ] **Step 3: Record the outcome in the ledger**, with the counts and what was or was not changed. If a fix was made, run the touched test files and commit: `fix: the History tab opens the bottom panel tall enough for its versions`.

### Task 11: Status page, ledger and replay

**Files:**
- Modify: `docs/superpowers/project-status.md`
- Create: `docs/superpowers/plans/2026-12-14-plan-7-ledger.md`

- [ ] **Step 1: Status page.** Make the changes in design section 6.5.
  - Drop the items found fixed on 2026-12-14, the stale entries, and what this plan fixed. Item 8 (outside change in an agent block) is also dropped, as already fixed.
  - Keep item 1 as an open item, marked "parked for Phase 2, design in the Plan 7 design section 11". Add "PDF search: parked for Phase 2, design in the Plan 7 design section 12".
  - Add the Plan 7 rows (built on branch `plan-7-tidy-up`, test counts) and the ledger row. Update "Last updated" and the frontend test count under "Running the code".

- [ ] **Step 2: Ledger.** What was built, rulings, commits, checks made (baselines and final counts), the Task 10 outcome, the final review and its fixes, deferred minors.

- [ ] **Step 3: Full checks before handing over.**
  - The fast set and the frontend suite.
  - `npm --prefix frontend run build`.
  - The browser tests: `-m browser`, without `--run-miktex-install`.
  
  Record the counts. The user runs `scripts/release_check.py` themselves before the merge.

- [ ] **Step 4: Commit:** `docs: Plan 7 ledger and project status`.

- [ ] **Step 5: Replay script.** Write `replay-plan-7.cmd` into the plan's git-ignored workspace. It replays every Plan 7 commit onto a `plan-7-tidy-up` branch in `mylatex-public`, as in Plan 6c. Try it on a throwaway clone of `mylatex-public`. Then stop: merging and pushing are the user's.
