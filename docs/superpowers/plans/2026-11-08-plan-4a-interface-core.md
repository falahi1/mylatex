# Plan 4a: Interface Core Loop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A usable daily loop in the Edge window: pick or create a project, edit with tabs, drafts protecting every keystroke, compile, read the PDF, fix problems, and recover after a crash, in the Graphite design.

**Architecture:** A React and TypeScript single-page app in `frontend/`, built by Vite into `frontend/dist`, served by the existing FastAPI backend behind its session cookie. State lives in small Zustand stores fed by one REST client and one WebSocket per window. A handful of narrow backend additions support it (Task 2).

**Tech Stack:** Node 24 (build only), Vite, React, TypeScript, Vitest with React Testing Library and jsdom, CodeMirror 6 (`@codemirror/legacy-modes` stex, `@codemirror/merge`), `pdfjs-dist`, `react-resizable-panels`, Zustand, `lucide-react`, `@fontsource` font packages. Backend unchanged: Python 3.14, FastAPI.

**Spec:** `docs/superpowers/specs/2026-11-08-interface-design.md` (binding), on top of `2026-11-07-user-workflow-design.md` and the blueprint `2026-11-01-local-latex-studio-design.md`. Section numbers below (§) refer to the interface spec. Mockups: `.superpowers/brainstorm/1280-1794084974/content/` (git-ignored; the spec stands alone). Current state: `docs/superpowers/project-status.md`.

## Before execution: needs your approval

1. Commit the approved spec and this plan (and Plan 4b) to `main`:

```bash
git add docs/superpowers/specs/2026-11-08-interface-design.md docs/superpowers/plans/2026-11-08-plan-4a-interface-core.md docs/superpowers/plans/2026-11-08-plan-4b-interface-recovery-management.md
```

```bash
git commit -m "docs: add interface design and Plans 4a and 4b"
```

2. Create the worktree `.claude/worktrees/plan-4a-interface` from `main`, with a `.venv` made by `setup.cmd`.
3. Task 1 downloads the npm packages listed in its Files block from the npm registry into `frontend/node_modules` (git-ignored). Nothing is installed globally, into MiKTeX or into Windows.

## Global Constraints

- Commands run from the worktree root in PowerShell. Backend tests: `.venv\Scripts\python -m pytest -q -m "not tex"`. Frontend tests: `npm --prefix frontend test -- --run`. Never run TeX or tests from Git Bash.
- npm packages are added with `--save-exact`; each new package's licence is checked at install and added to `docs/LICENCES.md` (name, version, licence). Only MIT, ISC, Apache-2.0, BSD or SIL OFL are allowed without asking.
- Nothing is fetched from the internet at run time: fonts, icons and the PDF.js worker are bundled. The existing CSP (`default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; worker-src 'self' blob:; connect-src 'self'`) must not be loosened.
- Writes use `fetch` with JSON bodies (no HTML form posts). Text sent to `PUT file` and `PUT draft` is LF only. Tabs, drafts and history are keyed by the canonical path the API returns.
- `POST /projects/open` is called when a window enters a project, including on session restore.
- Colours only through the CSS custom properties of §4.1; no hex values in components. Icons only from `lucide-react`. No unicode glyphs as icons.
- Every interactive element is a real `button`, `a` or `input` (or has the ARIA role of §14) and shows the `focus` ring.
- Wording on screen is the spec's wording where the spec gives it (quoted strings in §6 to §12).
- Tests never touch the real `%LOCALAPPDATA%\LocalLaTeXStudio`, real LaTeX folders, real Explorer windows or real dialogs (backend fixtures already ensure this; frontend tests mock `fetch` and `WebSocket`).
- After each UI task: run the `web-design-guidelines` skill on the task's changed `frontend/src` files and fix what it finds before the commit. No `/impeccable init`, no Impeccable live mode.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Add files by explicit path.

## Review Focus

Most likely first. Each is pinned by the named test.

1. Typing without a pause for 30 s: a draft is sent at least every 5 s, never two at once, and the last text is sent on blur (Task 8, `drafts sender: continuous typing sends every 5 s, one in flight`).
2. The backend is killed while typing: the red bar appears within 3 s, Save and Compile are disabled, typing still works, and on reconnect the bar goes and the pending draft is sent (Task 4, `connection: down after failed pings, recovers on reconnect`; Task 8, `drafts sender: flushes after reconnect`).
3. A file changes on disk while its tab has unsaved edits, then Ctrl+S: the conflict view opens and nothing is overwritten (Task 9, `save conflict opens conflict view, file untouched`).
4. Compile pressed again while a build runs: the window shows one build (the new one), never two states at once (Task 10, `build store: a newer build replaces the running one`).
5. A rebuild while reading page 37 at 150 %: the new PDF opens on page 37 at 150 %; if it now has fewer pages, on its last page (Task 12, `pdf pane keeps page and zoom across reloads`).

---

## File structure

```
backend/studio/api/app.py                 Modify: "/" serves frontend/dist/index.html; /assets static; fallback text when not built
backend/studio/projects/settings.py       Modify: ui.font, ui.scale; editor.font default "IBM Plex Mono"
backend/studio/api/routes_projects.py     Modify: settings.changed event; POST /projects/{id}/reveal
backend/studio/api/routes_builds.py       Modify: POST /builds/{id}/open-pdf
backend/studio/session.py                 Modify: WindowState.layout (optional)
tests/backend/test_frontend_serving.py    Create
tests/backend/test_plan4_backend.py       Create

frontend/package.json, package-lock.json, vite.config.ts, tsconfig.json, index.html, src/test/setup.ts
frontend/src/main.tsx                      Entry: fonts, tokens, <App/>
frontend/src/App.tsx                       Screen switch: projects | editor (settings, unsaved: Plan 4b)
frontend/src/theme/tokens.css              §4.1 custom properties, light and .dark
frontend/src/theme/tokens.ts               Same values as data, for the contrast test
frontend/src/theme/contrast.test.ts
frontend/src/theme/appearance.ts           applyAppearance(settings) → CSS variables, theme class
frontend/src/theme/fonts.ts                @fontsource imports, FONT_CHOICES
frontend/src/api/types.ts                  Types mirroring the backend responses used here
frontend/src/api/client.ts                 api.get/put/post/del; ApiError
frontend/src/api/events.ts                 EventSocket: typed events, reconnect
frontend/src/stores/connection.ts          connected | reconnecting | down
frontend/src/stores/settings.ts            resolved settings, applies appearance
frontend/src/stores/projects.ts            list, pins, current project, tex status
frontend/src/stores/session.ts             load, save (debounced), layout
frontend/src/stores/editor.ts              tabs, contents, base hashes, unsaved, cursor
frontend/src/stores/build.ts               build state machine of §6.5, problems, pdf url
frontend/src/drafts/sender.ts              draft timing of §9
frontend/src/components/                   Button.tsx, Dialog.tsx, Menu.tsx, Banner.tsx, Notice.tsx, Kbd.tsx (+ .module.css)
frontend/src/screens/projects/             ProjectList.tsx, ProjectRow.tsx, NewProjectDialog.tsx, OpenFolderFlow.tsx
frontend/src/screens/editor/               EditorScreen.tsx, TopBar.tsx, FileTree.tsx, Tabs.tsx, CodeEditor.tsx,
                                           latex.ts (stex + markers), ProblemsPanel.tsx, BuildLog.tsx, PdfPane.tsx,
                                           StatusBar.tsx, ConflictView.tsx, DeletedFileView.tsx, keys.ts
```

Each `*.tsx` has a sibling `*.test.tsx` where a task names tests.

---

### Task 1: Frontend scaffold, served by the backend

**Files:**
- Create: `frontend/` with Vite's `react-ts` template trimmed to `index.html`, `src/main.tsx`, `src/App.tsx`, `vite.config.ts`, `tsconfig.json`, `src/test/setup.ts`
- Modify: `backend/studio/api/app.py`, `.gitignore` (add `frontend/node_modules/`, `frontend/dist/`)
- Modify: `docs/LICENCES.md`
- Test: `tests/backend/test_frontend_serving.py`, `frontend/src/App.test.tsx`

**Interfaces:**
- Produces: `npm --prefix frontend run build` writes `frontend/dist/index.html` and `frontend/dist/assets/*`; `npm --prefix frontend test -- --run` runs Vitest (jsdom, `@testing-library/jest-dom` in setup).
- Produces: `create_app(..., frontend_dir: Path | None = None)`; default `<repo>/frontend/dist`.

Packages (all `--save-exact`): runtime `react react-dom zustand lucide-react @codemirror/state @codemirror/view @codemirror/commands @codemirror/search @codemirror/language @codemirror/legacy-modes @codemirror/merge pdfjs-dist react-resizable-panels @fontsource/ibm-plex-sans @fontsource/ibm-plex-mono @fontsource/source-sans-3 @fontsource/atkinson-hyperlegible-next @fontsource/inter @fontsource/jetbrains-mono @fontsource/source-code-pro`; dev `vite @vitejs/plugin-react typescript vitest jsdom @testing-library/react @testing-library/jest-dom @testing-library/user-event @types/react @types/react-dom`.

- [ ] **Step 1: Write the failing backend tests**

```python
def test_root_serves_index_when_built(client_with_session, tmp_path): ...
    # frontend_dir=tmp_path with index.html "<!doctype html><div id=root>"
    # GET / with the session cookie → 200, text/html, body contains 'id=root', CSP header present
def test_assets_served(client_with_session, tmp_path): ...   # /assets/app.js → 200, application/javascript
def test_root_without_build_says_run_setup(client_with_session, tmp_path): ...
    # frontend_dir missing → 200 text/plain containing "Run setup.cmd"
def test_root_without_session_still_401(client, tmp_path): ...
```

Use the existing session-cookie fixtures from `tests/backend/conftest.py`.

- [ ] **Step 2: Run them; expect failures** — `.venv\Scripts\python -m pytest -q tests/backend/test_frontend_serving.py`
- [ ] **Step 3: Implement.** In `create_app`, `index` returns `FileResponse(frontend_dir / "index.html")` when it exists, otherwise the plain-text message "The interface isn't built. Run setup.cmd."; mount `StaticFiles(directory=frontend_dir / "assets")` at `/assets` only when that folder exists. The token redirect and session check stay as they are.
- [ ] **Step 4: Scaffold `frontend/`**, install the packages above, set `vite.config.ts` `build.outDir = "dist"`, `base = "/"`, and `test: { environment: "jsdom", setupFiles: "src/test/setup.ts" }`. `App.test.tsx`: `renders the app root` (renders `<App/>`, finds role `main`).
- [ ] **Step 5: Verify:** backend tests pass; `npm --prefix frontend test -- --run` passes; `npm --prefix frontend run build` succeeds; `setup.cmd` (which already builds the frontend when `frontend/package.json` exists) completes.
- [ ] **Step 6: Add every package to `docs/LICENCES.md`, then commit** (`feat: frontend scaffold served by the backend`).

---

### Task 2: Backend additions for the interface

**Files:**
- Modify: `backend/studio/projects/settings.py`, `backend/studio/api/routes_projects.py`, `backend/studio/api/routes_builds.py`, `backend/studio/session.py`
- Test: `tests/backend/test_plan4_backend.py`

**Interfaces:**
- Produces: settings `ui.font` (str, default `"IBM Plex Sans"`, global only), `ui.scale` (int 90–150, default 100, global only); `editor.font` default `"IBM Plex Mono"`.
- Produces: event `settings.changed` `{"project_id": str | None}` after every successful `PATCH /settings` or `PATCH /projects/{id}/settings`.
- Produces: `WindowState.layout: Layout | None` with `Layout = {tree_px: int ≥ 0, tree_visible: bool, pdf_px: int ≥ 0, bottom_px: int ≥ 0, bottom_visible: bool, bottom_user_set: bool}` (all with defaults, so older sessions load).
- Produces: `POST /projects/{id}/reveal` → 204, opens the project folder in Explorer (via the existing `_open_folder` seam); `POST /builds/{id}/open-pdf` → 204, opens `<output dir>/<job>.pdf` of that build with the default program; 404 `not_found` "The PDF of this build no longer exists" when the file is gone.

- [ ] **Step 1: Write failing tests**

```python
def test_ui_settings_defaults_and_bounds(client): ...       # GET /settings: ui.font "IBM Plex Sans", ui.scale 100, editor.font "IBM Plex Mono"; PATCH ui.scale 151 → 422-style invalid_setting
def test_ui_settings_not_project_overridable(client, project): ...  # PATCH /projects/{id}/settings {"ui.font": "Inter"} → invalid_setting
def test_settings_patch_publishes_settings_changed(client, events): ...  # one event, project_id None; project patch → project_id
def test_session_layout_round_trips(client): ...            # PUT /session with layout, GET returns it; old sessions without layout still load
def test_reveal_project_opens_its_folder(client, project, opened): ...   # opened == [project.path]
def test_open_pdf_opens_output_pdf(client, built_project, opened): ...   # opened == [<Compiled PDFs>\<slug>\main.pdf]
def test_open_pdf_missing_file_404(client, built_project): ...
```

`opened` monkeypatches `routes_builds._open_folder` (and the new `os.startfile` call site behind the same seam). `built_project` stores a fake succeeded build row and writes a dummy PDF at the output path; no TeX runs.

- [ ] **Step 2: Run; expect failures.**
- [ ] **Step 3: Implement** the settings specs in `_SPECS` (project_override `False` for both `ui.*`), publish `settings.changed` from both PATCH routes after the write commits, add `Layout` to `session.py`, and the two endpoints (open-pdf derives the path with `_output_dir(conn, request, project, build.root)` and `Path(build.root).stem + ".pdf"`; it refuses paths outside the project's output folder exactly as `_output_dir` does).
- [ ] **Step 4: Run the new tests and the fast set; all pass.**
- [ ] **Step 5: Commit** (`feat: settings, layout and open endpoints for the interface`).

---

### Task 3: Tokens, themes, fonts and appearance

**Files:**
- Create: `frontend/src/theme/tokens.css`, `tokens.ts`, `contrast.test.ts`, `appearance.ts`, `appearance.test.ts`, `fonts.ts`; `frontend/src/components/Button.tsx`, `Kbd.tsx` (+ CSS modules)
- Modify: `frontend/src/main.tsx`

**Interfaces:**
- Produces: `TOKENS: Record<"light" | "dark", Record<TokenName, string>>` with every token of §4.1; `tokens.css` defines the same names as `--bg-app` etc. on `:root` and `:root.dark`.
- Produces: `applyAppearance(a: {theme: "system" | "light" | "dark"; uiFont: string; uiScale: number; codeFont: string; codeSize: number}, root = document.documentElement): void` — sets `--font-ui`, `--font-code`, `--code-size`, `zoom` on `root` from `uiScale/100`, toggles `.dark` (system follows `matchMedia("(prefers-color-scheme: dark)")` and listens for changes).
- Produces: `FONT_CHOICES = {ui: string[], code: string[]}` in the order of §4.3; `fontStack(name, kind)` returns `'"<name>", <fallback>'` with fallback `"IBM Plex Sans", sans-serif` or `"IBM Plex Mono", monospace`.
- Produces: `<Button variant="primary" | "default" | "danger" | "ghost" size="sm" | "md">`, `<Kbd>`.

- [ ] **Step 1: Write failing tests**
  - `contrast: every text pair passes AA in both themes` — for each theme, assert `ratio(fg, bg) >= 4.5` for: text-primary, text-secondary, text-tertiary, accent-text, error, warning, success, info on each of bg-app, bg-panel, bg-editor, bg-elevated, bg-selected; `#ffffff` on accent; `#ffffff` on error-strong; text-primary on error-bg, warning-bg, info-bg. `ratio` is the WCAG relative-luminance formula, implemented in the test file.
  - `appearance: system theme follows prefers-color-scheme and its changes`.
  - `appearance: unknown font name falls back to the default stack` (a name not in `FONT_CHOICES` is still used first, with the fallback after it).
- [ ] **Step 2: Run; expect failures.**
- [ ] **Step 3: Implement** with the exact §4.1 values; `fonts.ts` imports weights 400 and 600 (Latin) of the seven bundled families (Plex Mono 400 only is enough for code; include 600 for headers in Mono-styled labels only if used); base styles: `::selection`, caret, scrollbars and `:focus-visible` from tokens; `prefers-reduced-motion` disables animations globally.
- [ ] **Step 4: Run tests; pass. Build; check the bundle has no external URLs** (`Select-String -Path frontend\dist\assets\*.css -Pattern "https?://"` → no matches).
- [ ] **Step 5: Commit** (`feat: Graphite tokens, themes, fonts and appearance`).

---

### Task 4: API client, events and connection state

**Files:**
- Create: `frontend/src/api/types.ts`, `client.ts`, `client.test.ts`, `events.ts`, `events.test.ts`; `frontend/src/stores/connection.ts`, `connection.test.ts`, `settings.ts`; `frontend/src/components/Banner.tsx`

**Interfaces:**
- Produces: `class ApiError extends Error { status: number; code: string; detail: unknown }`; `api.get<T>(path)`, `api.post<T>(path, body?)`, `api.put<T>(path, body)`, `api.patch<T>(path, body)`, `api.del(path)`; paths are relative to `/api/v1`. Network failure throws `ApiError` with `code: "network"` and status 0, and calls `connection.reportFailure()`.
- Produces: `type StudioEvent` union for `build.queued | build.started | build.pass | build.output | build.finished | file.changed | file.tree_changed | project.missing | tex.status | settings.changed` with the payloads the backend publishes (`build.finished`: `build_id, project_id, status, failure_code, error_count, warning_count, pdf_url, duration_ms`).
- Produces: `events.subscribe(type, handler): () => void`; one socket at `/ws`; reconnect delays 0.5, 1, 2, 4, 5, 5… s.
- Produces: `useConnection` store `{state: "connected" | "reconnecting" | "down", reportFailure(), reportSuccess()}`; `down` after the socket is closed and two `GET /app/status` pings 1 s apart fail (≤ 3 s total); `connected` on the next successful open.
- Produces: `useSettings` store `{values: Record<string, {value, source}>, load(), patch(key, value)}`; on load and on `settings.changed` it reloads and calls `applyAppearance`.
- Produces: `<Banner kind="error" | "warning" | "info" | "down" action?={label, onClick} onDismiss?>` (`role="alert"` for down and error, `role="status"` otherwise).

- [ ] **Step 1: Failing tests:** `client: error body maps to ApiError code/message/detail`; `client: network failure reports to connection`; `events: dispatches by type and reconnects with back-off` (mock WebSocket, fake timers); `connection: down after failed pings, recovers on reconnect`.
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass.**
- [ ] **Step 5: Render the down bar from `App` when `state === "down"`, with the exact copy of §9 ("Lost contact with the app. …"); add a `beforeunload` handler that asks only while down. Test: `app shows the down bar and asks before closing only while down`.**
- [ ] **Step 6: Commit** (`feat: API client, live events and connection state`).

---

### Task 5: Project list

**Files:**
- Create: `frontend/src/stores/projects.ts` (+ test), `frontend/src/screens/projects/ProjectList.tsx`, `ProjectRow.tsx` (+ tests), `frontend/src/components/Menu.tsx`
- Modify: `frontend/src/App.tsx`

**Interfaces:**
- Consumes: `api`, `events`, `useSettings`, `Banner`, `Button`.
- Produces: `useProjects` store `{projects: ProjectOut[], tex: TexStatus | null, load(), pin(id, on), openInWindow(id, newWindow: boolean), current: string | null}`; `openInWindow(id, false)` calls `POST /projects/open` then switches the screen to the editor; `true` calls `window.open("/?project=<id>")` and the new window opens that project.
- Produces: `<Menu items={[{label, icon, onSelect, danger?, hint?, kbd?}|"separator"]}>` with `role="menu"`, arrow keys, Esc, focus return.

Layout and copy: §7. Plan 4a's ⋯ menu has Open in new window, Pin/Unpin, Show folder in Explorer (`POST /projects/{id}/reveal`), Open output folder (`POST /projects/{id}/reveal-output`). Rename, Duplicate, Remove and Delete arrive in Plan 4b. The header's Unsaved work button arrives in 4b.

- [ ] **Step 1: Failing tests:**
  - `project list: pinned then recent, sorted by last opened`
  - `project list: long path is truncated from the left` (the rendered element has `direction: rtl` with a `bdi` child holding the full path, and a `title` with the full path)
  - `project list: missing folder row shows Locate and Remove` ("Folder not found" plus "N unsaved drafts kept" when drafts exist; Locate… calls `POST /dialog/folder` then `POST /projects/{id}/relink` with `same_project: true` after a confirm "Is this the same project, moved?")
  - `project list: Enter opens, Shift+Enter opens in a new window`
  - `project list: search filters by name and path`
  - `project list: Ctrl+N opens New project, Ctrl+O starts Open folder, Ctrl+F focuses search`
  - `project list: empty state copy and buttons`
  - `project list: TeX status bar shows ready, checking, or the missing tool with Re-check` (Re-check → `GET /tex/status?refresh=true`, which takes about 8 s, so the bar shows "Checking TeX…" meanwhile)
  - `project list: TeX banner "Can't compile: Perl not found…" when a required tool is missing`
  - `banner: auto-install warning when tex.status auto_install is not "never"; How to explains the MiKTeX Console setting; dismissible until restart` (shown on every screen, §12 copy)
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass. Step 5: web-design-guidelines on changed files; fix.**
- [ ] **Step 6: Commit** (`feat: project list`).

---

### Task 6: New project and Open folder

**Files:**
- Create: `frontend/src/components/Dialog.tsx` (+ test), `frontend/src/screens/projects/NewProjectDialog.tsx`, `OpenFolderFlow.tsx` (+ tests)

**Interfaces:**
- Produces: `<Dialog title open onClose initialFocus? footer>` — `role="dialog"`, `aria-modal`, `aria-labelledby`, focus trap, Esc and × close, focus returns to the opener.
- Consumes: `POST /projects` `{parent_path, name, skeleton: "blank" | "article"}`; `POST /dialog/folder`; `POST /projects/open` `{path, confirm_no_tex}`; `GET /projects/{id}/analysis/roots`; `PATCH /projects/{id}` `{default_root}`; `POST /projects/{id}/duplicate` then `POST /projects/{id}/rename` for "Copy of a project…".

Copy and layout: §8 rows New project, Open folder: choosing, No .tex files, Overlaps a project, Choose main file.

- [ ] **Step 1: Failing tests:**
  - `dialog: traps focus, Esc closes, focus returns to opener`
  - `new project: preview shows folder and PDF folder; Create sends skeleton "article" by default`
  - `new project: name clash error from the backend shows under the Name field and keeps the dialog open`
  - `new project: copy of a project duplicates then renames, and the location field is disabled ("beside the original")`
  - `open folder: shows the waiting state while the Windows dialog is open; Cancel in Windows returns to the list`
  - `open folder: pasted path opens without the Windows dialog`
  - `open folder: no-tex error asks, Open anyway retries with confirm_no_tex`
  - `open folder: overlap error names the projects and offers Choose another folder`
  - `open folder: several main candidates show the chooser with reasons; the choice is saved as default_root`
- [ ] **Step 2: Run; fail. Step 3: Implement** (map backend error codes to the cases; read the codes from `backend/studio/errors.py` and `registry.py`, do not invent them). **Step 4: Run; pass. Step 5: web-design-guidelines; fix.**
- [ ] **Step 6: Commit** (`feat: new project and open folder`).

---

### Task 7: Editor layout, top bar, file tree and status bar

**Files:**
- Create: `frontend/src/stores/session.ts` (+ test), `frontend/src/screens/editor/EditorScreen.tsx`, `TopBar.tsx`, `FileTree.tsx`, `StatusBar.tsx`, `keys.ts` (+ tests)

**Interfaces:**
- Consumes: `react-resizable-panels`, `useProjects`, `api` (`GET /projects/{id}/tree`), `events` (`file.tree_changed`, `project.missing`).
- Produces: `useSession` store `{load(): Promise<Session | null>, setWindow(state: WindowState): void}`; writes `PUT /session` at most once per 2 s and immediately on `pagehide` (with `keepalive: true`); never on keystrokes.
- Produces: `layout` defaults `{tree_px: 200, tree_visible: true, pdf_px: 0 /* 0 means 42 % */, bottom_px: 104, bottom_visible: true, bottom_user_set: false}`; dragging the bottom divider sets `bottom_user_set: true`.
- Produces: top bar controls: project switcher (recent projects, then All projects), main file dropdown (`GET /projects/{id}/analysis/roots`, `PATCH /projects/{id}` `default_root`), engine dropdown (`PATCH /projects/{id}/settings` `compile.default_engine`), and `<TrustDialog project>` opened by the Restricted badge and bar (`PATCH /projects/{id}` `trust`: Restricted, Trusted, Trusted with shell escape, with the §11 warning).
- Produces: `<QuickOpen>` (Ctrl+P: filter the project's files by name, Enter opens) and `<CommandPalette>` (Ctrl+Shift+P: Compile, Stop, Save, Save all, Toggle files, Toggle bottom panel, Go to next problem, All projects, Switch theme; each shows its shortcut). Both use `<Dialog>` from Task 6.
- Produces: `document.title` = `<Project> · Local LaTeX Studio`, or `Local LaTeX Studio` on the project list.
- Produces: `registerKeys(map: Record<string, () => void>)` in `keys.ts`, with the §13 bindings Ctrl+B, Ctrl+J, Ctrl+Enter, Ctrl+Shift+., Ctrl+S, F8, Shift+F8, Ctrl+P, Ctrl+Shift+P, and Ctrl+= / Ctrl+- / Ctrl+0 (patch `ui.scale` in steps of 10 between 90 and 150; Ctrl+0 → 100).

Layout, top bar order, tree rows and context menu, status bar: §6.1 to §6.3 and §6.8; narrow rules: §6.9 (CSS container queries on the editor screen root). Tree header: New file and New folder (inline name, `POST file/create`). Tree context menu in 4a: Open, Set as main file (`PATCH /projects/{id}` `default_root`), Copy path, Show in Explorer. Rename and Delete of files in the tree use the existing file routes and are included here: Rename (inline edit, `POST file/rename`), Delete (confirm, `POST file/trash`).

- [ ] **Step 1: Failing tests:**
  - `editor layout: tree, editor with bottom panel, PDF full height` (DOM order and the bottom panel inside the centre column)
  - `editor layout: Ctrl+B and Ctrl+J toggle and are saved in the session layout`
  - `editor layout: dividers move with arrow keys` (the separator has `role="separator"`, ArrowRight grows the tree by 16 px)
  - `editor layout: restores sizes from the session`
  - `top bar: Compile shows Ctrl+Enter; save badge reads "1 unsaved · draft kept" or "All saved"`
  - `top bar: Restricted badge and bar appear for a restricted project`
  - `file tree: main file marked, leftovers dimmed with tooltip, unsaved dot`
  - `file tree: Set as main file patches default_root`
  - `session: writes at most once per 2 s and on pagehide`
  - `top bar: main file and engine dropdowns patch the project; the trust dialog warns about shell escape`
  - `keys: Ctrl+P opens quick open, Ctrl+Shift+P the palette, Ctrl+= and Ctrl+0 change ui.scale within 90–150`
  - `window title follows the project`
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass. Step 5: web-design-guidelines; fix.**
- [ ] **Step 6: Commit** (`feat: editor layout, top bar, tree and status bar`).

---

### Task 8: Tabs, CodeMirror, saving and drafts

**Files:**
- Create: `frontend/src/stores/editor.ts` (+ test), `frontend/src/drafts/sender.ts` (+ test), `frontend/src/screens/editor/Tabs.tsx`, `CodeEditor.tsx`, `latex.ts` (+ tests)

**Interfaces:**
- Consumes: `GET /projects/{id}/file?path=` → `{content, hash, encoding, eol, ...}`; `PUT /projects/{id}/file` `{path, content, base_hash, encoding, eol}` → `{hash, history_id}` or 409 `conflict`; `PUT /projects/{id}/draft` (same body shape); `DELETE /projects/{id}/draft?path=`.
- Produces: `useEditor` store `{tabs: Tab[], active: string | null, open(path), close(path), setText(path, text), save(path): Promise<"saved" | "conflict">, saveAll(): Promise<"saved" | "conflict">, markers: Record<path, Marker[]>}` with `Tab = {path, text, baseHash, encoding, eol, unsaved: boolean, state: "normal" | "conflict" | "deleted", cursor: {line, column}, scrollTop}`.
- Produces: `createDraftSender({put: (path, text) => Promise<void>, now?}): {edited(path), flush(path?), dispose()}` — timing of §9: 1 s after the last edit; while edits keep coming, no later than 5 s after the first unsent edit; `flush()` immediately on tab switch, project switch, window blur and `pagehide` (`keepalive`). One request per path in flight; a newer edit during a request is sent when it returns. Failed sends retry on the next tick and after reconnect.
- Produces: `latexExtensions(): Extension[]` (stex, line numbers, search, history, theme from CSS variables, `Ctrl+wheel` → `editor.font_size` patch) and `setMarkers(view, markers: {line, severity, message}[])` (gutter dot or triangle, wavy underline, error line tint; mapped through edits).

- [ ] **Step 1: Failing tests:**
  - `drafts sender: sends 1 s after typing stops`
  - `drafts sender: continuous typing sends every 5 s, one in flight`
  - `drafts sender: flush on blur, tab switch and pagehide`
  - `drafts sender: flushes after reconnect`
  - `editor: Ctrl+S saves LF text with the base hash, clears the dot and the draft`
  - `editor: saving a file with CRLF keeps eol "crlf" in the request` (the editor text itself is LF)
  - `editor: file.changed for a clean tab reloads it silently; for an unsaved tab marks it`
  - `editor: two files named main.tex show their parent folders in the tabs`
  - `latex: markers follow inserted lines above them`
  - `editor: Ctrl+wheel changes the code size setting`
  - `drafts sender: disk_full (507) shows the banner "Can't store recovery copies: the disk is full…" with the time of the last stored draft; it clears after the next successful draft`
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass. Step 5: web-design-guidelines; fix.**
- [ ] **Step 6: Commit** (`feat: tabs, editor, saving and drafts`).

---

### Task 9: Session restore, draft restore, conflict and deleted-file views

**Files:**
- Create: `frontend/src/screens/editor/ConflictView.tsx`, `DeletedFileView.tsx` (+ tests), `frontend/src/restore.ts` (+ test)
- Modify: `frontend/src/App.tsx`, `frontend/src/stores/editor.ts`

**Interfaces:**
- Consumes: `GET /app/status` (`previous_exit`, `notices`); `GET /session`; `POST /projects/{id}/drafts/check` → `[{path, action: "restore" | "drop" | "conflict" | "file_deleted" | "folder_missing", content, base_hash, disk_hash, encoding, eol, saved_at}]`; `@codemirror/merge` `MergeView`.
- Produces: `restoreWindow(): Promise<void>` — on start: read the session for this window (the first window takes `windows[0]`; a window opened with `?project=` takes that project), `POST /projects/open`, open the tabs, run the drafts check, apply each action, restore cursor and scroll, show the crash notice when `previous_exit` is abnormal and anything was restored.
- Produces: tab `state: "conflict"` renders `ConflictView` (header copy of §9, **Keep mine** → tab text = draft, base hash = disk hash, unsaved; **Take the file** → discard draft, load disk; **Save mine as a copy…** → asks a name, default `<stem> (draft).<ext>`, saves it as a new file, then takes the file); `state: "deleted"` renders `DeletedFileView` (**Recreate the file** → save to the same path with `base_hash: null`; **Save as…**; **Discard draft…** with a confirm).

- [ ] **Step 1: Failing tests:**
  - `restore: restore action reopens the text as unsaved with a dot`
  - `restore: drop action deletes nothing and shows nothing`
  - `restore: conflict opens the conflict view with draft and disk side by side`
  - `save conflict opens conflict view, file untouched` (409 from `PUT file` → no further PUT until a choice)
  - `conflict: keep mine, take the file, save mine as a copy`
  - `restore: file_deleted opens the deleted view; Recreate saves with base_hash null`
  - `restore: crash notice copy, dismissible, only after an abnormal exit with restored drafts`
  - `restore: a window opened with ?project= opens that project, not the session's first window`
  - `restore: damaged or missing session starts on the project list`
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass. Step 5: web-design-guidelines; fix.**
- [ ] **Step 6: Commit** (`feat: session and draft restore with conflict views`).

---

### Task 10: Compile, build states and the build log

**Files:**
- Create: `frontend/src/stores/build.ts` (+ test), `frontend/src/screens/editor/BuildLog.tsx` (+ test)
- Modify: `TopBar.tsx`, `StatusBar.tsx`, `EditorScreen.tsx`

**Interfaces:**
- Consumes: `POST /projects/{id}/files/save-all` (via `useEditor.saveAll()`), `POST /projects/{id}/builds` → `{build_id}`, `POST /builds/{id}/cancel`, `GET /projects/{id}/builds` (latest), `GET /builds/{id}/problems`, `GET /builds/{id}/log`; events `build.*`.
- Produces: `useBuild` store per project `{state: "never" | "building" | "built" | "failed", buildId, pass: {tool, n} | null, startedAt, finished: {at, durationMs, errors, warnings, pages?} | null, lastGoodPdfUrl: string | null, lastGoodAt: string | null, log: string, problems: Problem[], compile(), stop()}`.
- Rules: `compile()` calls `saveAll()` first and stops on `"conflict"`; a `build.queued`/`build.started` for a newer build of the same project replaces the current one; `build.finished` with `cancelled` returns to the previous state; `failed` keeps `lastGoodPdfUrl`; on start the store loads the latest build so a reopened project shows its last state.

Compile's ▾ menu has Clean build (`POST /projects/{id}/clean`, refused with a message while a build runs) and, once Plan 4b lands, Compile settings.

UI: the §6.5 table (top bar Compile ↔ Stop with "pdfLaTeX · pass N of M" when the pass total is known, otherwise "pass N"; 2 px progress line; Build log tab streams `build.output`; status bar copy). Bottom panel grows to 196 px on failure unless the user has set a size (the layout's `bottom_user_set` flag from Task 2).

- [ ] **Step 1: Failing tests:**
  - `build store: compile saves all first and stops on conflict`
  - `build store: a newer build replaces the running one`
  - `build store: failed keeps the last good PDF`
  - `build store: cancelled returns to the previous state`
  - `build ui: states never, building, built, failed show the §6.5 copy in top bar and status bar`
  - `build ui: Stop sends cancel; Ctrl+Shift+. does too`
  - `build ui: Clean build calls clean and reports a refusal while building`
  - `build ui: the bottom panel opens to about 6 rows on failure unless resized by the user`
  - `build log: streams output and shows the stored log after the build`
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass. Step 5: web-design-guidelines; fix.**
- [ ] **Step 6: Commit** (`feat: compile, build states and build log`).

---

### Task 11: Problems panel and editor markers

**Files:**
- Create: `frontend/src/screens/editor/ProblemsPanel.tsx` (+ test), `frontend/src/problems.ts` (+ test)
- Modify: `CodeEditor.tsx`, `EditorScreen.tsx`

**Interfaces:**
- Consumes: `Problem = {severity, category, file, line, message, raw_excerpt, detail}`; `POST /tex/packages/install` `{file}`; `POST /tex/packages/refresh-database`; `PATCH /projects/{id}` `{trust}`.
- Produces: `groupProblems(problems): {file: string | null, items: Problem[]}[]` with the "Typesetting" group (category `overfull`, collapsed) last and file groups in order of first error; `rowAction(problem, project): {label, run} | null` per the §6.6 action table (only those categories); `nextProblem(current, direction)`.

- [ ] **Step 1: Failing tests:**
  - `problems: grouped by file, typesetting last and collapsed with its count`
  - `problems: 500 overfull warnings render one collapsed group, not 500 rows`
  - `problems: filters with counts; info off by default`
  - `problems: row shows only the line inside its file group; long messages ellipsised with the full text in title`
  - `problems: actions only for the §6.6 categories` (missing_package → Install asks "Install the package that provides natbib.sty?" then rebuilds; undefined_citation → opens the only .bib, or a list when several; latexmkrc_not_run → trust dialog; others → none)
  - `problems: a problem in a generated file has no jump and shows its log lines`
  - `problems: Enter and click jump to file and line; F8 and Shift+F8 cycle`
  - `problems: empty states copy`
  - `markers: set from the latest build for open files, cleared on the next build start`
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass. Step 5: web-design-guidelines; fix.**
- [ ] **Step 6: Commit** (`feat: problems panel and markers`).

---

### Task 12: PDF pane

**Files:**
- Create: `frontend/src/screens/editor/PdfPane.tsx` (+ test), `frontend/src/pdf/viewer.ts` (+ test)

**Interfaces:**
- Consumes: `pdfjs-dist` with its worker bundled by Vite (`new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url)`); `useBuild.lastGoodPdfUrl`; `POST /builds/{id}/open-pdf`.
- Produces: `createViewer(container): {load(url): Promise<void>, page: number, pages: number, zoom: "fit-width" | "fit-page" | number, setPage(n), setZoom(z)}`; `load` keeps page and zoom, clamping the page to the new page count.

UI: §6.7 toolbar and states; failure strip copy and **Go to error (F8)**; "No PDF yet…" empty state; **Download** uses `window.showSaveFilePicker` with the suggested name `<root stem>.pdf` and falls back to an `<a download>` click when the picker isn't available; **Open in reader** calls the open-pdf endpoint and shows its error text in a notice when the file is gone.

- [ ] **Step 1: Failing tests** (pdf.js mocked at the `getDocument` boundary):
  - `pdf pane keeps page and zoom across reloads`
  - `pdf pane clamps to the last page when the new PDF is shorter`
  - `pdf pane: failure strip copy, Go to error jumps to the first error`
  - `pdf pane: no PDF yet hides page controls`
  - `pdf pane: download uses the save picker with the root's name, falls back to a link`
  - `pdf pane: toolbar labels become icons below 1180 px` (container query class present)
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass. Step 5: web-design-guidelines; fix.**
- [ ] **Step 6: Commit** (`feat: PDF pane`).

---

### Task 13: Whole-app checks and real use

**Files:**
- Modify: `docs/superpowers/project-status.md`, `docs/LICENCES.md` (complete)

- [ ] **Step 1: Run everything:** `npm --prefix frontend test -- --run` and `npm --prefix frontend run build` pass; `.venv\Scripts\python -m pytest -q -m "not tex"` passes.
- [ ] **Step 2: Impeccable `audit`** on the built screens (project list, editor in all four build states, dialogs, conflict view), report only; fix P0 and P1 findings; list the rest in the ledger.
- [ ] **Step 3: Manual run with the user's go-ahead:** start with `Start Studio.cmd`, open a copy of a real project (never the original folder), compile, introduce an error, fix it, kill the backend from Task Manager while typing and confirm the red bar, restart and confirm the restore. Record what was seen.
- [ ] **Step 4: Update `project-status.md`** (Plan 4a state, how to run the frontend tests, the open items).
- [ ] **Step 5: Commit** (`docs: Plan 4a status`).
