# Local LaTeX Studio: Installable App, PDF Saving, and AI Agent Integration

**Status:** Draft for your review.
**Date:** 2026-11-28
**Builds on:** the blueprint (`2026-11-01-local-latex-studio-design.md`), the workflow design (`2026-11-07-user-workflow-design.md`) and the interface design (`2026-11-08-interface-design.md`). Where this document differs from them, this document wins; the differences are listed in section 9.
**Next step:** your review, then `superpowers:writing-plans`, one plan per part (A, B, C). Each plan needs your go-ahead.

Evidence tags: **[T]** checked in the code or on this laptop; **[A]** an assumption to verify when the plan is written.

---

## 1. Intent

Today Local LaTeX Studio is a program you run from its own source folder on your laptop. The goal is a tool strangers can find online, install with one command, and use in two ways:

1. **On its own:** in `cmd`, `cd` into a folder, type `mylatex`, and Studio opens that folder as a project: edit, compile, preview, save the PDF.
2. **With an AI agent:** point Claude Code (or Codex, Gemini CLI, or a local model through an MCP-capable app) at the same folder. The agent reads the document as it is in Studio right now, including unsaved typing, proposes changes, compiles and reads the errors. Its changes show in the editor, marked with who made them, and wait for the user's **Keep** or **Undo**.

It is advertised as a Claude Code plugin, but works the same with the other agents.

**Why:** in the user's own final-year project, the agents were set up and helpful, but working with them on LaTeX meant editing files blind to what the editor showed, and reading long logs. Studio already knows the live text, the problems and the build state; giving agents that view, and giving the user a clear review of what the agent changed, is the improvement.

## 2. Goals, non-goals, anti-goals

**Goals**
- `pipx install mylatex` on Windows, then `mylatex` in any folder.
- Studio works fully without any agent; the agent part is dormant until an agent connects.
- One agent bridge (`mylatex mcp`, an MCP server over stdio) used identically by Claude Code, Codex, Gemini CLI and MCP-capable local-model apps.
- Agent edits are reviewable per change (bar above each block) and all together (Changes tab), with Keep and Undo, and attributed to the agent that made them.
- Low token use by design (section 6.4).
- Builds no longer write next to the program: a hidden, size-limited build folder in app data, and an explicit **Save PDF** with "ask each time" or "always this folder".

**Non-goals (this design)**
- Mac and Linux (later; section 8 keeps the door open).
- A Windows installer (`.exe`, later, after Mac and Linux).
- Reference and bibliography management (a later project the user raised; not designed here).
- Agents installing TeX packages, changing MiKTeX settings, changing trust, or deleting files.
- Real-time multi-user collaboration between people.

**Anti-goals (failure even if it works)**
- An agent change that silently lands in the user's text with no mark, or that can't be undone.
- The user's unsaved typing lost or overwritten because an agent edited the same file.
- A new way into Studio that a web page or another local user could use.
- Agent tools so verbose that a normal session costs noticeably more tokens than the agent editing files itself.
- Anything that breaks running from the source folder (`Start Studio.cmd`), which is how the project is developed.

## 3. Constraints

- **Windows and MiKTeX only for now**, with every MiKTeX- and Windows-specific piece behind the existing toolchain boundary (`studio.tex`, `studio.build`, `studio.dialogs`, `studio.instance`) so Mac and Linux can be added there later.
- **Existing safety rules stand:** never run TeX from Git Bash; never change MiKTeX settings; tests never touch real `%LOCALAPPDATA%\LocalLaTeXStudio` or real LaTeX folders; the localhost security model (Host, Origin, CSP, session cookie) is not loosened.
- **ASCII build paths [T]:** latexmk/Perl turns non-ANSI arguments into `?` and Biber fails on a non-ASCII output path, which is why `general.output_root` must be absolute ASCII today (`_AbsAscii` in `settings.py`). The new build folder lives under `%LOCALAPPDATA%`, which contains the Windows user name. If that path is not ASCII, Studio must use a fallback (section 5.2).
- **Path length [T]:** `outputs.py` limits the output path (`_MAX_OUT = 200`). The new location must stay within it.
- **Python:** `requires-python >= 3.13` [T]; pipx uses the user's own Python. Node is never needed by users: the built interface ships inside the package.
- **Licences:** every new dependency follows the existing rule (MIT, ISC, Apache-2.0, BSD, OFL without asking) and is recorded in `docs/LICENCES.md`. The MCP Python SDK (`mcp`) is MIT [A: confirm version and licence at install].

## 4. Approaches considered

### 4.1 Agent connection (picked: A)

| | Approach | Trade-off |
|---|---|---|
| **A (picked)** | **Bridge process.** The agent starts `mylatex mcp` (stdio MCP server). The bridge finds or starts the running Studio and calls new agent routes on the backend with its own token. | Most backend work. Works with every MCP client the same way; sees unsaved text; per-agent attribution; no new network door. |
| B | MCP server inside the backend at `http://127.0.0.1:<port>/mcp`. | No extra process, but the port changes between runs (agent configs break), some clients and local-model apps can't use URL servers, and it is a new network entry point to secure. |
| C | No MCP: agents edit files on disk and run `mylatex compile` / `mylatex problems`. | Least work and works with any shell-capable agent, but no unsaved text, no attribution ("another program"), no reason line, and conflicts when the user is typing in that file. |

The user picked A. C's handling of outside edits is kept as a safety net (section 6.6), because agents will sometimes write files directly.

### 4.2 Install (picked: B)

| | Approach | Trade-off |
|---|---|---|
| A | One Windows installer, Python bundled. | Easiest for users; hardest to build and sign. **Later**, after Mac and Linux. |
| **B (picked)** | `pipx install mylatex`, built interface inside the package. | One line for anyone using these agents; simple to publish. Needs Python and MiKTeX. |
| C | Clone the source and run `setup.cmd`. | Nothing new to build; needs Node too; most steps. Stays as the developer path. |

### 4.3 Where build output goes (picked: hidden build folder + Save PDF)

Considered: `Documents\MyLatex\Compiled PDFs`, a `build` folder inside each project, a hidden app-data folder. The user chose: compile into a hidden app-data folder (the preview reads from it), and an explicit **Save PDF** that works like a browser download. A copy next to the `.tex` that updates on every build was considered and rejected by the user: the hidden folder already serves the preview, and Save PDF covers handing the file out.

## 5. Part A: an installable app on its own

### 5.1 Package and command

- The Python package becomes properly installable (a build backend in `pyproject.toml`, the `studio` package importable without `PYTHONPATH=backend`). Distribution name **`mylatex`** [A: check the name is free on PyPI; fall back to `mylatex-studio`]. The built `frontend/dist` is included as package data; `DEFAULT_FRONTEND_DIR` (today `parents[3] / "frontend" / "dist"`, `api/app.py` [T]) finds it inside the installed package, and still finds `frontend/dist` when run from the source folder.
- The native-dialog child processes today set `PYTHONPATH` to the backend folder (`dialogs/folder_picker.py`, `_BACKEND` [T]); they must also work from an installed package.
- One console command, **`mylatex`**:
  - `mylatex` — open the current folder as a project.
  - `mylatex <folder>` — open that folder.
  - `mylatex mcp` — the agent bridge (Part B).
  - `mylatex --version`, `mylatex --help`.
- `mylatex` starts the backend if none is running (the existing single-instance lock and `instance.json` [T]), or attaches to the running one, then opens a Studio window on that folder. Opening a folder follows today's Open folder rules unchanged: registered folders open as they are; a new folder is registered **Restricted**; no `.tex` files → the existing "This folder has no .tex files… Open anyway" choice; overlap with another project → the existing refusal. The command returns to the prompt at once (the backend keeps running in the background, as with `Start Studio.cmd`).
- The `--root` "folder holding Compiled PDFs" argument goes away; nothing is written next to the program any more.
- Running from the source folder stays: `setup.cmd` and `Start Studio.cmd` keep working, and `setup.cmd` also makes `mylatex` available inside the repo's `.venv` (an editable install) so the developer uses the same command.
- The window is still Edge in app mode (`open_window`, `instance.py` [T]).

### 5.2 Build folder (hidden) and its cleanup

- Each project builds into `%LOCALAPPDATA%\LocalLaTeXStudio\builds\<slug>\` (the current `<slug>` and `output_dir_for` rules [T], with the root moved). The preview copy already lives in app data (`paths.previews` [T]); it stays.
- **Non-ASCII fallback:** if the app-data path is not ASCII (or the resulting path would exceed the length limit), Studio uses `C:\ProgramData\LocalLaTeXStudio\builds\<user hash>\` [A: confirm a per-user ASCII location that is writable without admin rights; ProgramData subfolders created by the user are writable by that user] (**my call:** created with an owner-only ACL; if the folder already exists and isn't owned by the current user, or is a junction or link, Studio refuses it and asks the user to choose a Build folder) and says so once in Settings > General ("Build files are kept in …, because your user folder name has characters LaTeX tools can't use"). A **Build folder** setting lets the user pick another absolute ASCII folder.
- **What's kept per project:** the latest build's files and the last good PDF (so the preview still shows after a failed build). Older PDFs are not kept.
- **Cleanup rules** (the numbers are the builder's defaults, adjustable in Settings > General):
  - removing or deleting a project removes its build files at once;
  - a project not opened for **30 days** has its build files cleared (the next compile rebuilds them);
  - a total cap of **2 GB**, clearing the least recently opened projects first;
  - Settings > General shows "Build files: 340 MB" with **Clear build files**.
  - Cleanup never touches saved PDFs, history or drafts, and never a project folder. It runs at start-up and after builds, in the background, never during a running build of that project.
- **Upgrade from today's layout:** existing `Compiled PDFs\<Project>\` folders next to the program are left alone (they may hold PDFs the user relies on). The first start of the new version shows a dismissible info banner once: "PDFs from earlier versions are still in <path>. New builds are kept inside the app; use Save PDF to put a copy where you want." with **Show folder**.

### 5.3 Save PDF

- **Save PDF** replaces today's PDF-toolbar Download (which uses the browser's save picker, `pdf/download.ts` [T]; the browser picker can't open in the project folder). Save PDF goes through the backend:
  - **Ask where to save each time** (default): a native Windows "Save as" dialog opens in the project folder with the suggested name (`<main file>.pdf`); the user may go anywhere. Built like the existing folder dialog: a short-lived child process, one at a time, cancellable when the window closes (`dialogs/folder_picker.py` [T]).
  - **Always save to one folder:** no dialog; the PDF is written there. The folder is either **the project folder** (the default choice of this mode) or a folder the user picks.
  - Saving over an existing file of the same name: in "ask" mode the Windows dialog asks; in "always" mode the existing PDF is replaced (it is a PDF the user saved there before; the build remains in the build folder) [A: the builder may add a one-line notice "Replaced thesis.pdf"].
  - A file locked by a PDF reader: "Nothing was saved: thesis.pdf is open in another program. Close it, then Save PDF again." (the existing `file_locked` handling).
- **Settings > General > Saving PDFs:** the mode and the folder; **This project** can override both (like the other overridable settings).
- **Open in reader** (existing) opens the build-folder PDF.
- The saved copy only changes when the user presses Save PDF.

## 6. Part B: the agent bridge and review in the editor

### 6.1 How it fits together

```
agent (Claude Code / Codex / Gemini CLI / local-model app)
   │ stdio, MCP
   ▼
mylatex mcp  (bridge process, started by the agent, one per agent session)
   │ HTTP to 127.0.0.1:<port>, agent token in a header
   ▼
Studio backend  ── events ──►  Studio window(s): change bars, Changes tab, "Claude is editing…"
```

- The bridge reads `instance.json` to find the port. If Studio isn't running, it starts it (in the background, no window) and waits for it.
- **Which project:** the agent's working folder (the bridge's current directory) is matched to a registered project (that folder or the project containing it). If none matches, tools answer "This folder isn't a Studio project. Run `mylatex` in it first." — the bridge never registers folders itself.
- **Subfolders (my call):** `mylatex` started in a subfolder of a registered project opens that project, matching the bridge. Today's overlap refusal still applies to opening a *new* folder that would sit inside or around another project.
- **Keeping the backend alive (my call):** today the backend exits 60 s after the last window closes, and never exits if no window ever opened (`Lifecycle` [T]). A connected bridge now counts like an open window: the backend stays up while any bridge is connected, and exits on the usual grace once no window and no bridge remain. The bridge never opens a window itself; edits made with no window open go to disk with their marks and show when the user opens the project.
- **Identity:** the MCP client name from the MCP handshake (e.g. Claude Code, Codex, Gemini CLI) becomes the agent label and picks its colour; an unknown client shows its own name; no name → "AI agent".

### 6.2 Security

- Agent routes live under their own prefix (e.g. `/api/v1/agent/…`), separate from the browser routes.
- They require an **agent token** sent in a header (not a cookie), stored in the app-data folder next to the session key (user-only, like `session.key` [T]); the bridge reads it. A request with an `Origin` header is refused, so a web page can't use these routes. The existing Host check applies.
- The browser's session cookie is not accepted on agent routes, and the agent token is not accepted on browser routes.
- **Agent compiles always run Restricted (your decision, 2026-11-28):** a build started by an agent uses Restricted flags (no project `latexmkrc`, no shell escape) whatever the project's trust setting, because an agent could otherwise write a `latexmkrc` or a `\write18` line and run it before the user has reviewed the change. The user's own Compile keeps using the project's trust. In a project that needs `latexmkrc` or shell escape, the compile tool's reply says so plainly ("Built as Restricted; this project's own build settings were not used"), so the agent can ask the user to compile.
- Agents can only reach the project matched in 6.1, only paths inside it (the existing path rules), and never: delete, rename projects, change trust or settings, install packages, open dialogs, or touch app data.
- Logs never contain file contents or tokens (existing rule).

### 6.3 Tools

About ten tools, each with a short description. Names are the builder's; the behaviour is fixed:

| Tool | Does | Returns (kept short) |
|---|---|---|
| project info | Project name, main file, engine, file list | paths and sizes, not contents |
| read | Live text of a file (unsaved typing included), optionally a line range | text with line numbers |
| search | Find a phrase or pattern in the project's text files | `file:line` with the line |
| changes since | What changed (by the user or anyone) since the agent last looked | changed lines only |
| propose edit | Replace an exact piece of text with new text, with a one-line reason | applied / "the text has changed, read again" |
| create file | A new text file (e.g. `.bib`, a chapter) | path |
| compile | Start a build and wait for it (bounded) | status, time, counts, top problems as `file:line message` |
| problems | Problems of the latest build | `file:line severity message` |
| log tail | The end of the build log, or the part around a line | a bounded excerpt |
| pending changes | The agent's own changes still waiting for Keep/Undo | list |

- **Live text** comes from the window's drafts (already sent within about 1 s of a pause, at most 5 s while typing [T: `IDLE_MS`, `MAX_WAIT_MS`]), else from disk. For an agent read to be current, the backend may ask open windows to flush their drafts first and wait briefly [A: up to about 1 s].
- **Edits are exact-text replacements** ("replace this with that"), never whole-file rewrites. If the old text isn't found exactly once in the live text, the edit is refused with "read again"; nothing is guessed.
- Binary files (images) are not created or changed by agents in this design.
- **Where an edit is applied, and who checks it (my call):**
  - If the file is open in one or more windows, the backend sends the edit to **one** window: the one where that file's tab was most recently active. That window checks the exact-text match against its live buffer, applies it as an unsaved edit, and answers the backend (applied / "read again"). The other windows see it through the usual draft and save path. This needs a request-and-answer message over the WebSocket, which today only carries events from the backend [T]. No answer within a few seconds counts as "read again".
  - If the file is not open anywhere and has no stored draft, the backend checks the match against disk and writes the file (previous text into History first).
  - **If the file has a stored draft but is not open** (unsaved work waiting to be restored), the edit is refused: "This file has unsaved work in Studio that hasn't been restored. Ask the user to open the project first." Reads of such a file return the draft text and say so.
- **Compile by an agent (my call):** behaves exactly like the user's Compile: it saves every open file first (Studio's Compile always does), then builds. The window shows "Claude started a build", so a save of the user's typing is never silent. If a tab needs a decision (conflict view), the tool returns "Waiting for the user: results.tex needs a decision" and doesn't build.

### 6.4 Token budget

- Nothing is pushed to the agent; it pulls.
- Tool descriptions together stay around 1–2k tokens; the skill (Part C) stays short.
- Reads take line ranges; "changes since" returns only changed lines; compile returns a summary with the top problems; the log is a bounded excerpt on request; the PDF is never sent.
- A test fixes the size of the tool descriptions and of typical replies (e.g. compile summary under a set number of characters) so they can't quietly grow.

### 6.5 What the user sees (A + C, chosen in the mockups)

- **While an agent works:** a label in the editor's tab bar in the agent's colour, e.g. "Claude is editing results.tex, line 41"; it goes after a few seconds without agent activity.
- **Each change:** the changed lines get a coloured edge in the gutter and a light tint; a bar above the block: agent label, "rewrote 2 lines · 14:32", the agent's reason, **Keep**, **Undo**, **Show old** (shows the previous text read-only below the bar; not there for added lines, which replaced nothing). The unchanged lines an agent names around its edit are not part of the change (since 0.3.2), so two edits next to the same line are kept and undone separately; two changes that do share a line each have their own bar.
- **Changes tab** beside Problems, Build log and History: every pending agent change in this project, grouped by file, each with Keep and Undo and a jump to it; **Keep all** and **Undo all**. The tab is hidden until an agent has connected to this project.
- **Agent colours:** a small fixed palette added to the Graphite tokens (section 4.1 of the interface design), checked by the existing AA contrast test in both themes; colour is never the only signal (the label always shows the agent's name).

**Rules for pending changes**
- A proposed change is applied straight away to the live text, so the user sees it and **Compile uses it**. If the file is open in a window, the change becomes an unsaved edit in that tab (saved by Ctrl+S or Compile, as usual); if not, it is written to disk.
- Before a change is applied, the previous text is kept (History for disk writes; the change record for unsaved edits), so **Undo is always possible**, also after a compile or a save.
- **Keep** removes the mark. **Undo** puts back exactly the previous text of that block.
- If the user types inside a pending block, that block counts as **kept** (it is theirs now). Undo on a block whose surroundings changed still works if the block's own text is untouched; otherwise Undo is refused with a plain message and the old text stays visible under **Show old** to copy.
- Pending changes survive closing the window and restarting Studio (stored in app data with the project), and are listed in the Changes tab until kept or undone.
- An agent edit to a file the user is typing in at that moment is applied to the live buffer (never to disk behind the user's back), so it never causes the conflict view.

### 6.6 Edits from outside (safety net)

When a file changes on disk without going through Studio (an agent that edited directly, another editor), and the file is open in a tab with no unsaved edits, the change is shown the same way with the label **"Changed by another program"**, Keep and Undo. Studio has the previous text only in that open tab: History keeps the text from *before* each save, not the saved text itself (`save.py`, `before_save` [T]). So, **my call:** Undo is offered only for files open in a clean tab; a change to a file that isn't open is simply picked up as today, with no mark. With unsaved edits, today's conflict view applies unchanged. (Keeping a copy of every saved version so that unopened files could be undone too would double History's storage; it can come later if needed.)

### 6.7 Without an agent

No bridge runs, no agent token is used, the Changes tab is hidden, and nothing in the window mentions agents.

## 7. Part C: wrappers and publishing

- **Claude Code plugin** (the advertised entry point), in the public repository:
  - an MCP server entry that runs `mylatex mcp`;
  - a short skill: when it applies (LaTeX work in a Studio project), the working loop (read → propose edit with a reason → compile → read problems), the rules (no whole-file rewrites, never touch MiKTeX, the user decides with Keep/Undo), and how to tell the user to install Studio if `mylatex` is missing (`pipx install mylatex`, MiKTeX with "install missing packages" set to Never);
  - a marketplace file so users can add the repository and install the plugin [A: current Claude Code plugin and marketplace file format at plan time].
- **Gemini CLI extension** with the same MCP entry and the skill's text as its context file [A: current extension format].
- **Codex:** a documented `config.toml` entry for `mylatex mcp`, and an `AGENTS.md` snippet with the skill's text [A: current Codex MCP config format].
- **Local models:** documented for MCP-capable apps; the short tool list is part of what makes small models usable.
- **Before publishing** (from the deferred list):
  - builds with MiKTeX in a path with spaces (the Plan 2 follow-up);
  - OneDrive-synced project folders;
  - the autocomplete data licence;
  - **a fresh public repository (your decision):** its history starts from a clean snapshot of the code, so the Plan 2 commit `620e2a4` with your name never goes public; this private repository and its history stay as they are. The snapshot is checked for personal details (name, email, user paths) before the first push;
  - **licence: MIT (your decision)**, in the repository, the package metadata and the plugin and extension manifests; new dependencies still follow the existing licence rule;
  - a README for strangers: install, first run, connecting each agent, what agents can and can't do.

## 8. Later, and how this design keeps the door open

- **Mac and Linux:** the toolchain (TeX Live, Skim/Okular or the built-in preview), the native dialogs, the window opener and the build-folder location are the platform parts; everything in Part B is platform-neutral.
- **Windows installer** after Mac and Linux.
- **Reference management** (the user's final-year pain): its own design later; the agent tools above give it a base (search, `.bib` edits).
- **Autosave and auto-compile** remain Phase 2.

## 9. Changes to earlier documents

| Earlier | Now |
|---|---|
| Blueprint and workflow: all build output in `<program folder>\Compiled PDFs\<Project>\` | Build files in a hidden, size-limited folder in app data; **Save PDF** puts copies where the user chooses |
| `general.output_root` setting | Replaced by the build-folder setting and the Saving PDFs settings |
| Interface design §6.7: PDF toolbar **Download** | **Save PDF** (ask each time / always this folder) |
| Run from the source folder only | `pipx install mylatex` and the `mylatex` command; the source folder still works |
| Interface design bottom panel: Problems, Build log, History | Adds **Changes** (shown once an agent has connected) |

## 10. Testing

- Package: build the wheel, install it into a clean temporary virtual environment, check `mylatex --version`, that the interface is served from inside the package, and that the dialogs start [A: in CI-like scratch folders only].
- Build folder: location rules (ASCII and fallback), cleanup (removed project, 30 days, size cap, never during a build), upgrade banner.
- Save PDF: both modes, project override, locked file, cancel.
- Agent routes: an agent compile is Restricted even in a Trusted or shell-escape project; token required; cookie refused; `Origin` refused; paths outside the project refused; project matching; exact-text edits (found once / not found / found twice); pending changes survive restart; Undo after save and after compile; typing inside a pending block keeps it; edit to an open dirty file goes to the buffer, never the disk.
- Bridge: a real `mylatex mcp` process driven by a scripted MCP client in tests (starts Studio with a temp data folder, matches the project, runs the tools); token-budget test (6.4).
- Interface: change bars, Changes tab (hidden without an agent), presence label, colours AA in both themes; keyboard access to Keep/Undo.
- A manual run with the user: Claude Code on a copy of a real project, plus one other agent.

## 11. Left to the builder

Tool names; file layout of the bridge; exact agent-colour values (within the AA test); the presence label's timeout; where pending-change records are stored; the cleanup schedule details; the exact Save-as dialog implementation; the wording of messages not quoted above (following the interface design's rules: plain, one action per message).
