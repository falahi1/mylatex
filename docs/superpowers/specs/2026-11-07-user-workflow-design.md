# Local LaTeX Studio: User Workflow Design

**Status:** Draft for your review. Every decision below was agreed section by section on 2026-11-07. No code has changed.
**Date:** 2026-11-07
**Builds on:** `2026-11-01-local-latex-studio-design.md` (the blueprint). Where this document differs from the blueprint, this document wins; each such difference is listed in section 8.
**Next step:** your review of this document, then `superpowers:writing-plans` for Plan 3 (workflow backend), which still needs your go-ahead.

Evidence tags follow the blueprint: **[T]** checked on this laptop or in the code on 2026-11-07, **[A]** a proposal or assumption to verify.

---

## 1. Product direction

**Stage 1, now: a personal application** on your own Windows laptop.

- It uses what you already have: Python 3.14, MiKTeX, Strawberry Perl, Node (Node only to build the interface) and Edge [T].
- Effort goes into the workflow, reliability and recovery. There's no installer or onboarding, and nothing that only matters to other users.
- Two rules still hold, so Stage 2 isn't blocked:
  - **no hard-coded paths;**
  - **your LaTeX projects and your app data both stay out of the code repository**, so a code update can't touch them.
- Where something can be a setting at little cost, it is one.

**Stage 2, later: a public release.** Installer, dependency guidance, onboarding, portable storage, other Windows machines and documentation. It's out of scope here, and the deferred items in section 9 are reviewed before it.

## 2. Where everything lives

| What | Location | Notes |
|---|---|---|
| Application code | `C:\Users\<you>\Desktop\mylatex_studio\` (the repository) | Holds no user data |
| Your projects | Anywhere. New ones default to `Documents\LaTeX\` | The default is the setting `general.default_project_dir` (exists [T]); the folder is created on first use |
| Build output | `mylatex_studio\Compiled PDFs\<Project>\` | Your earlier choice. The setting `general.output_root` exists [T]. Everything in it can be rebuilt |
| App data | `%LOCALAPPDATA%\LocalLaTeXStudio\` | **Changed from `mylatex_studio\data\`**, because `git clean -fdx` deletes git-ignored folders without asking. Holds `app.db` and its backups, `drafts\`, `history\`, `previews\`, `logs\`, `session.json` and the lock file |

No old `data\` folder exists in the repository today [T], so nothing needs moving. If the app ever finds one, it warns and names it.

Your project folders only ever contain your own files: no recovery files, `~` files, `.swp` files, settings files or build output.

## 3. Installation and first launch

### 3.1 What you need

| Need | Purpose | On this laptop |
|---|---|---|
| Python 3.13 or newer | Runs the backend | 3.14, `C:\Python314` [T] |
| The backend's Python packages | Installed into `.venv` in the repository | `setup.cmd` installs them |
| MiKTeX | Engines, BibTeX and Biber, `kpsewhich` | Per-user install; auto-install set to Never [T] |
| Perl | latexmk is a Perl script; MiKTeX doesn't include Perl | Strawberry Perl [T] |
| Node | **Only to build the interface**, never needed to run it | v24.11.1 [T] |
| Edge | The app window | Installed, not on PATH [T]; found by its install path |

### 3.2 Setting up and launching

- **Once, and again after pulling new code:** run `setup.cmd`. It creates `.venv` in the repository, installs the backend, and builds the interface into static files that Python serves.
- **Every day:** double-click `Start Studio.cmd`, or a desktop shortcut to it. No terminal and no typing.

### 3.3 What happens at startup

1. The launcher checks that `.venv` exists. If it doesn't, it shows a message box telling you to run `setup.cmd`.
2. The launcher reads the lock file, which holds the running copy's port and token:
   - if a copy is running, it opens another window on that copy and exits;
   - if the lock is stale because nothing answers, it replaces it.
3. The backend starts with no console window (`pythonw`):
   - it checks it can write its app data, and **refuses to start with a message box if it can't**;
   - it backs up `app.db`, keeping the last 3;
   - it runs database migrations and marks builds cut off by the last shutdown as interrupted (exists [T]);
   - it picks a free port on `127.0.0.1` and makes a new token.
4. It opens an Edge app window (`msedge --app=…`), or the default browser if Edge isn't found.
5. The interface restores the previous session (section 6.4).
6. The toolchain check runs in the background (about 8 s [T]). The result is cached and pushed to the window as an event. Until it arrives, Compile reads "Checking TeX…".

### 3.4 Dependency checks

| Level | Checked | By |
|---|---|---|
| Python and packages | `.venv` exists and imports | The launcher |
| Needed to compile | `latexmk`, `pdflatex`, `kpsewhich`, **Perl (new)** | The backend at startup; a fast check before every build (exists [T]) |
| Needed by some projects | `xelatex`, `lualatex`, `bibtex`, `biber`, `synctex` | When a project's engine or bibliography needs it |
| Configuration | MiKTeX auto-install is Never; package database present | Exists [T]: a warning on each build, and a Refresh offer |

- Tools are found on PATH, with the setting `tex.bin_dir` as an override (exists [T]).
- **Never in the code:** a MiKTeX path, or any change to MiKTeX settings.
- A **Re-check** button repeats the check without restarting the app.

### 3.5 Missing or misconfigured tools

**The app always opens**, so you can edit even when TeX is broken.

| Problem | You see |
|---|---|
| `.venv` missing | A launcher message box pointing to `setup.cmd` |
| A tool needed to compile is missing | Banner, e.g. "Can't compile: Perl not found. Install Strawberry Perl, then press Re-check." Compile is disabled and says why |
| A tool only some projects need is missing | A build problem naming the tool (exists [T]) |
| Auto-install isn't Never | A warning banner with the fix. You change it yourself; the app never does |
| No package database | Banner with a Refresh button (exists [T]) |
| Edge not found | Opens in the default browser |

What a missing Perl actually does to latexmk hasn't been observed yet [A]. Plan 3 checks it before writing the message.

### 3.6 Lifetime

- The backend stops **about 60 s after the last window closes**, unless a build is running or a draft is being written. The 60 s gap means reloading the page or reopening the window doesn't stop it.
- **Quit** in the menu stops it at once, after flushing drafts.
- Either way, it writes the "closed normally" marker.
- Logs go to `logs\studio.log`; Settings has a **Show log** link.

## 4. Projects

### 4.1 The model

A project is **an ordinary folder anywhere on disk plus an entry in the app's list**.

- The app never moves or copies a folder unless you ask.
- Settings, drafts and history live in app data, not in the folder.
- Overlapping the app's own folders or the output folder is refused (exists [T]).

### 4.2 Creating

**New project** asks for a name and a parent folder (the default is filled in), then a starter:

- **Blank:** an empty folder.
- **Article:** `main.tex` with `references.bib` already linked, and an empty `figures\` folder. Today's starter is a 4-line `main.tex` [T].
- **Copy of an existing project:** see Duplicate. This doubles as templates, for example a new CV from your CV project with its `resume.cls`.

New projects are **Trusted** (exists [T]). The main file opens in a tab.

### 4.3 Opening an existing folder

- **Open folder** registers the folder **in place** (exists [T]):
  - it starts **Restricted**: no project `latexmkrc`, shell escape off, and a banner offering Trust;
  - the main file is detected automatically, and the app asks once if there are several candidates (exists [T]).
- **New checks:**
  - a folder with **no `.tex` files** asks "This doesn't look like a LaTeX project. Open anyway?";
  - a folder **inside or containing** a project already in the list is refused, with the reason.
- **Picking a folder:**
  - the backend shows the real Windows folder dialog, using Python's `tkinter` (present [T]);
  - a box for pasting a path is the fallback;
  - risk [A]: the dialog may open behind the app window, so Plan 3 checks this first.
- Opening a ZIP archive is deferred to Stage 2.

### 4.4 Adding files

| How | Behaviour |
|---|---|
| New file or folder in the tree | Exists [T] |
| Drag files from Explorer onto the tree, or **Add files…** | The files are copied into the folder they were dropped on. The browser supplies their contents, and the backend writes them atomically |
| Copy them in with Explorer | The watcher picks them up (exists [T]). **Show project folder in Explorer** is offered |

**Name clash:** you choose **Replace**, **Keep both** (`figure (2).png`) or **Skip**. A replaced text file goes to history; any other replaced file goes to the Recycle Bin.

**How files are shown:** source files and assets are shown differently, and build leftovers from other editors appear dimmed and are never deleted automatically (exists [T]).

### 4.5 Managing projects

| Action | Behaviour |
|---|---|
| Reopen | The app starts on your last projects and tabs (section 6.4). The project list has recent and pinned projects and search (exists [T]) |
| Rename | Renames **the folder on disk, the name in the app, and its `Compiled PDFs` subfolder** together. If something is locked or a build is running, it refuses and nothing changes. Drafts and history survive, because they're keyed by project ID. Today only the name in the app changes [T] |
| Move | Move the folder in Explorer. The project then shows "Folder not found" with **Locate…** (exists [T]). Re-pointing keeps Trusted when you confirm "I moved this project"; today it resets to Restricted [T] |
| Duplicate | Copies the folder to `<name> copy` beside the original, as a new project with its own output folder and no history |
| Remove from list | Your files are untouched. The app's history and drafts for it are erased. Refused while unsaved drafts exist (exists [T]) |
| Delete project | Asks for confirmation, showing the path and the number of files. Then the folder **and** its output folder go to the **Recycle Bin**. If the Recycle Bin fails, nothing is deleted. Refused while unsaved drafts exist |

Rename, Duplicate, Delete and Add files were Phase 2 in the blueprint. They are now Stage 1.

## 5. Writing, saving and compiling

### 5.1 The loop

1. Edit. A dot on the tab means unsaved changes.
2. **Ctrl+S** saves the file safely: conflict check, previous version to history, atomic write (exists [T]).
3. **Ctrl+Enter / Compile:**
   - saves **every modified file in the project**;
   - if any save hits a conflict, the build doesn't start and the conflict is shown;
   - otherwise it builds the project's main file.
4. While building, the status bar shows the current pass and **Cancel**, and typing continues.
5. On finishing:
   - **success:** the PDF refreshes and keeps its page and zoom;
   - **warnings:** a count is shown on Problems;
   - **failure:**
     - Problems opens and the error lines are marked in the editor;
     - **the last good PDF stays visible**, with a strip saying "Showing the build from HH:MM; this build failed";
     - clicking a problem jumps to its file and line.

### 5.2 The main file and engine

- **Compile always builds the project's main file, whichever tab is active.**
- **Choosing it:** a toolbar dropdown, or **Set as main file** in the tree's context menu. It's remembered per project (exists [T]).
- **`% !TEX root` and `% !TEX program`** comments are honoured as defaults. Phase 2 in the blueprint; now Stage 1.
- **Engine:** a per-project setting beside Compile (exists [T]).

### 5.3 Output and PDF

| What | Where |
|---|---|
| PDF, log, aux, SyncTeX | `Compiled PDFs\<Project>\`, with a subfolder if the main file sits in one (exists [T]) |
| Displayed copy | `previews\` in app data, the last 5 per project (exists [T]). Having the real PDF open in Acrobat never affects the viewer |
| Build records and problems | Database, the last 50 builds per project (exists [T]) |

- **PDF actions:** open in your PDF reader, show in Explorer (exists [T]), and save a copy elsewhere.
- **A PDF held open by a reader:** MiKTeX can't overwrite it, so the build fails with "Close the PDF in your reader".

### 5.4 Saving model

- **Explicit Ctrl+S, plus drafts written continuously to app data** (section 6). The file on disk changes only when you decide; history has one entry per real save.
- **Autosave to the file:** a per-project setting, off by default (`editor.autosave` exists [T]).
- **Auto-compile:** also off by default (`compile.auto_compile` exists [T]).

### 5.5 Several projects

- **One project per window.** The project list switches the window to another project.
- **Switching keeps unsaved tabs as drafts without asking.** The project shows a dot in the list, and switching back restores the tabs exactly.
- **Open in new window** puts two projects side by side, both served by the same backend.
- A build keeps running after you switch away; a notice appears when it finishes.
- **Builds run one at a time** across all projects (exists [T]). Compiling the same project again cancels its current build, so the latest always wins (exists [T]).
- **The same file in two windows:** the second save gets a conflict, never an overwrite (exists [T]).

### 5.6 Failures while working

| Situation | Behaviour |
|---|---|
| No main file | "Choose the main file" with a picker |
| A long or stuck build | Cancel; 120 s timeout; 4 GB cap; the whole process tree is killed (exists [T]) |
| Missing package | Problem with an **Install** button, then a rebuild (exists [T]) |
| TeX broken | Compile disabled with the reason |
| A file changed elsewhere while it has unsaved edits | A side-by-side view: **keep mine**, **take theirs**, or **save mine as a copy** |
| A file locked by antivirus or sync | Save retries, then reports; the edits stay as a draft (exists [T]) |

## 6. Unsaved work, crashes and recovery

### 6.1 Goal

- **At most about 5 seconds of typing lost** in any crash, power cut or forced restart.
- **No recovery files in project folders.**
- **Restoring after a crash is the same path as restoring after a normal close**, so it runs every day and a fault in it would be noticed.

### 6.2 Three layers of protection

| Layer | Protects | State |
|---|---|---|
| Your files | Saved work | Exists [T]: writes are atomic and flushed to disk, so a power cut leaves the old or the new file, never half of each |
| Drafts | Unsaved edits | Backend side exists [T], also atomic and flushed. The interface sends them: Plan 4 |
| History | Earlier saved versions | Recording exists [T] (90 days or 500 MB per project). **View and restore are now Stage 1** |

### 6.3 Drafts

- **When the window sends a draft (the tab's full text):**
  - about **1 s after typing pauses**;
  - **at least every 5 s** during continuous typing;
  - immediately on switching tab or project, losing focus, and closing.
- **What each draft records:** the fingerprint of the file version it started from (exists [T]).
- **When it's deleted:** only on save (exists [T]) or **Discard**. **It never expires automatically.**
- **The project's folder path is stored with its drafts**, so they can still be matched to their folder if the database is lost.
- **An Unsaved work view** lists the drafts across all projects.

### 6.4 Session and hot exit

- `session.json` records each window's project, open tabs, active tab, and cursor and scroll positions. It's written atomically when these change, not on every keystroke.
- A marker records whether the last run closed normally.
- **Closing with unsaved edits does not ask "Save changes?".** The next launch reopens the projects and tabs with the unsaved edits restored and marked unsaved.
- After an abnormal end, the same restore runs, with the notice "The app didn't close properly last time. Your unsaved work has been restored."

### 6.5 Restoring each draft

| Draft compared with the file on disk | Action |
|---|---|
| The file hasn't changed since the draft started | Restore silently |
| The draft's text equals the file | Drop the draft silently |
| The file changed elsewhere | Side-by-side view: keep mine / take the file / save mine as a copy |
| The file was deleted | Recreate it or discard, with the text shown |
| The project folder is missing | Keep the drafts; the project shows "Folder not found · unsaved work"; restore continues after Locate… (listing drafts already works without the folder [T]) |
| The draft file is damaged | Skip it and keep it on disk (exists [T]) |

### 6.6 Scenarios

| Scenario | Survives | You see |
|---|---|---|
| Normal close with unsaved edits | Everything | Next launch restores it all |
| The window crashes or is closed; the backend lives | All but the last few seconds | Reopen and everything is restored |
| The backend crashes; the window lives | Everything, still in the window | A red banner saying not to close the window and to restart the app. Saving and compiling pause, and closing the window asks for confirmation |
| Power cut, Windows crash, forced update | All but the last ~5 s | The restore notice, then the normal restore |
| Sleep or hibernate | Everything | The window reconnects on wake |
| Disk full | Earlier drafts | Banner: "Can't store recovery copies: disk full" |
| Updating the app from Git | Everything | App data lives outside the repository |

**Considered and rejected:** a second copy of edits stored in the browser. The port changes on every launch, and the browser keeps storage per address, so the next launch couldn't read the previous copy. It would need a fixed port, and the only case it adds is covered by the banner and the close confirmation.

## 7. How the parts connect

```
Start Studio.cmd ──► backend (Python, one process, 127.0.0.1 only)
                        │
   Edge window(s) ◄─────┤  REST for actions, WebSocket for live events
                        │
                        ├─► project folders ..... reads; writes only on Save and file actions you ask for
                        ├─► Compiled PDFs\ ...... builds only
                        ├─► %LOCALAPPDATA%\LocalLaTeXStudio\  app.db (+3 backups), drafts, history,
                        │                                     previews, session.json, logs, lock
                        ├─► MiKTeX + Perl ....... inside a Windows job object that can kill a whole build
                        └─► Windows folder dialog  on request (tkinter)
```

| Data | Its authority | If lost |
|---|---|---|
| Saved text | The file in the project folder | Builds never write there, so the app can't lose it |
| Unsaved text | Draft files | Unsaved edits lost; drafts are written every 1 to 5 s |
| Earlier versions | History files | Undo across saves lost; current files fine |
| Projects, settings, build records | `app.db` | An inconvenience: restore a backup or reopen folders |
| Open windows and tabs | `session.json` | The app starts on the project list |
| PDFs and aux files | `Compiled PDFs\` | A recompile |

### App-wide failures

| Failure | Behaviour |
|---|---|
| Already running | A new window on the running copy |
| Stale lock | Detected because nothing answers; replaced |
| App data not writable | Refuse to start, with a message box |
| `app.db` damaged | Renamed `app.db.damaged-<timestamp>`; the newest good backup is restored automatically (a fresh database if none is usable) and a notice says so. Decided by the user on 2026-11-07. Drafts are still matched through their recorded folder paths |
| `session.json` damaged | Start on the project list; drafts are offered through Unsaved work |
| Old repository `data\` found | Warn and name it |
| TeX or Perl broken | The app opens; Compile is disabled with the reason |
| No network | Everything except package installs works |
| Path too long | The build refuses with a clear error (exists [T]) |

## 8. Changes to the blueprint

| Blueprint | Now |
|---|---|
| App state in `mylatex_studio\data\` | `%LOCALAPPDATA%\LocalLaTeXStudio\` |
| Backend exits after 30 min with no clients | About 60 s after the last window closes; Quit stops it at once |
| Target user: you only (A.2) | Stage 1 you only; Stage 2 public; design must not block Stage 2 |
| Rename, Duplicate, Delete project (FR-P6) as Phase 2 | Stage 1, plus Add files (dragging in from Explorer). Moving files inside the tree (FR-F3) stays Phase 2 |
| Rename changes the name in the app only | Renames the folder and output folder too |
| `% !TEX` comments (FR-C11) Phase 2 | Stage 1 (the `fontspec` suggestion stays Phase 2) |
| History browse and restore (FR-H2) Phase 2 | Simple per-file view and restore in Stage 1; diff stays Phase 2 |
| Drafts "every few seconds" and offered on restart (C.5, J6) | Exact timing, hot exit, session restore and the per-draft rules of section 6 |
| Re-pointing a moved project resets it to Restricted | Keeps Trusted when you confirm |
| Roadmap Plan 3 interface, Plan 4 integration | Plan 3 workflow backend, Plan 4 interface, Plan 5 integration and crash tests |

## 9. Backend changes (Plan 3)

Sizes are rough [A].

**A. Startup and lifetime (about M)**
1. App data in `%LOCALAPPDATA%\LocalLaTeXStudio\`; warn about an old repository `data\`.
2. Lock file with port and token; stale-lock replacement.
3. `setup.cmd`, `Start Studio.cmd`, Edge app window with fallback, `pythonw`.
4. Stop about 60 s after the last window closes; Quit; "closed normally" marker.
5. Toolchain check at startup, cached and pushed; Perl required; Re-check; observe latexmk without Perl first.

**B. Projects and files (about M)**
6. Windows folder dialog endpoint, with the paste-a-path fallback; check the dialog's window order first.
7. Add files, with Replace / Keep both / Skip.
8. Rename (folder and output folder), Duplicate, Delete to the Recycle Bin.
9. Refuse nested projects; warn on folders with no `.tex`; keep Trusted on confirmed re-pointing; Article starter; create the default folder on first use.

**C. Compiling (about S)**
10. Save-all before Compile, stopping at the first conflict.
11. `% !TEX root` and `% !TEX program`.

**D. Recovery (about M)**
12. `session.json`.
13. The per-draft restore check (section 6.5).
14. Drafts across all projects; the folder path recorded with each project's drafts.
15. File history list, view and restore.
16. Database backups at startup (last 3); damaged-database handling.
17. The backend's stop never starts while a draft is being written.

**Plan 4 (interface)** needs look-and-feel decisions and mockups before it is written. **Plan 5 (integration)** runs your real CV and report end to end, plus kill tests:
- kill the backend, the window, and both, during typing;
- measure the text lost, expecting 5 s or less;
- cover every row of section 6.5.

## 10. Deferred, with reminders

These are reviewed before Stage 2, and you'll be reminded beforehand:

- The four Problems-list improvements from the report test. They may fit Plan 4, since that's where problems are displayed.
- MiKTeX installed in a path with a space.
- Project folders in OneDrive.
- The licence of the autocomplete data, and the project's overall licence.
- Opening ZIP archives.
- A browser-side copy of edits.
- An installer, onboarding, and support for other machines.
