# Local LaTeX Studio: Design Blueprint

**Status:** Approved by you on 2026-11-01. No application code exists; implementation needs your separate authorisation.
**Date:** 2026-11-01
**Next step:** `superpowers:writing-plans`, starting with Plan 1 (see Deliverable I).

## How to read this document

Every claim about a tool's behaviour carries an evidence tag, so you can see what has actually been proven.

| Tag | Meaning |
|---|---|
| **[T]** | Tested on this laptop on 2026-11-01 (MiKTeX 25.3, latexmk 4.86a, Biber 2.20, Python 3.14.0, Node 24.11.1, Windows 11, i7-10510U, 15.8 GB RAM). Tests were throwaway compiles, not application code. |
| **[D]** | Stated in the project's own documentation or repository. |
| **[S]** | From a secondary source, such as a forum thread or blog. Re-check before relying on it. |
| **[A]** | Assumption or proposed value, to be tuned. |
| **[U]** | Unverified. A check is scheduled in Deliverable I. |

### Confirmed decisions

| # | Decision | Decided by |
|---|---|---|
| 1 | Build a custom app, as a tool you own, despite VS Code + LaTeX Workshop covering much of it | You |
| 2 | Might be open-sourced later: permissive core, with AGPL or GPL parts swappable and a licence record kept from day one | You |
| 3 | All build output goes to `C:\Users\<you>\Desktop\mylatex_studio\Compiled PDFs\<Project>\`: PDF, log, aux and SyncTeX together | You |
| 4 | Approach A: Python backend, React frontend, single modular program at localhost | You |
| 5 | Sections 1 to 3 of the design (architecture, integrity and security, interface and MVP scope) | You |

### Proposed defaults you can still overrule

These were decided by me while drafting and are part of what you are reviewing:

- Ctrl+S saves explicitly; autosave and auto-compile are opt-in settings.
- App state lives in `mylatex_studio\data\`, so no hidden files appear in your LaTeX folders.
- New projects default to a `Documents\LaTeX\` parent folder, which doesn't exist yet and would be created on first use.
- CSS Modules with design tokens instead of Tailwind.
- 120 s compile timeout, 4 GB memory cap.

### Unresolved items

None of these block approval. Each is a scheduled check in Phase 0.

| ID | Item | Status | If it fails |
|---|---|---|---|
| U1 | ~~FastAPI's Rust dependency `pydantic-core` has a Python 3.14 Windows wheel~~ | **Closed:** a pip dry run resolved binary wheels for every backend package on Python 3.14, including `pydantic_core-2.50.2-cp314-cp314-win_amd64` [T]. Running them is verified in Plan 1, Task 1 | Use a Python 3.13 virtual environment |
| U2 | Licence of LaTeX Workshop's autocomplete data: the repo is MIT, but `data/packages/` is generated from TeXstudio's CWL files, and TeXstudio is GPL-3.0 [D] | [U] | Treat that data as GPL and keep it swappable, or generate from CTAN or TeX sources |
| U3 | ~~Root file in a subfolder importing a class from the project root~~ | **Closed:** with the working folder at the root file's folder the class isn't found, and setting `TEXINPUTS=<project root>;` fixes it, while sibling `\include` and bibliography lookups still work [T] | Not applicable |
| U4 | ~~Biber and BibTeX with XeLaTeX and LuaLaTeX; `\include` with those engines~~ | **Closed:** all six combinations passed with the standard command [T] | Not applicable |
| U5 | Mapping a missing file to its MiKTeX package, and the install command | [U] The MiKTeX tools offer no lookup from a file to its package [T]. Plan 2 asks `kpsewhich --miktex-enable-installer <file>` to install what owns the file, and verifies that once, with your approval. **Closed:** with your approval, `kpsewhich --miktex-enable-installer natbib.sty` installed exactly one package, `natbib` (0.50 MB from the Oxford CTAN mirror), in about 6 s, printed the installed path, and opened no Package Installation window [T]. MiKTeX's own log shows a single `installing package natbib triggered by tex/latex/natbib/natbib.sty`; later lookups with the installer disabled find the file | Show the file name and instructions instead of a button |
| U6 | ~~Whether a lock on `main.pdf` produces a recognisable error~~ | **Closed:** a handle without write sharing, as PDF readers hold, gives ``I can't write on file `main.pdf'`` [T, simulated rather than with Acrobat itself] | Not applicable |
| U7 | Paths over 260 characters, and OneDrive-synced folders | **Long paths closed:** a working folder of 258 characters compiled and 270 can't start a process; an output folder of 240 worked and 260 failed, even with Windows long paths enabled [T], so builds refuse over-long paths with a clear error. **OneDrive still unverified:** your Documents folder isn't redirected, but a OneDrive folder exists | Warn at project open |
| U8 | Your real projects as a test set: please supply a CV and a report if you're willing | Needs you | Synthetic fixtures only, which is weaker |

---

# Deliverable A: Product Requirements Document

## A.1 Vision

A local, offline LaTeX workspace that gives the single-window edit, compile and preview flow of Overleaf, while your documents stay ordinary folders that any other tool can open.

**What it is:** a focused LaTeX IDE for one person. It takes Overleaf's flow, VS Code's panel and keyboard habits, and TeXstudio's LaTeX awareness.
**What it isn't:** an Overleaf clone, a collaboration server, a general code editor, or a document store. It doesn't reimplement any TeX engine or pass runner.

## A.2 Target user

One person on one Windows laptop: you. Technical reports, engineering documents, academic papers and CVs, often with custom classes and packages, several source files and bibliographies. Comfortable with LaTeX, and needing clear errors rather than hand-holding.

## A.3 Core problems

1. Overleaf needs an account and a network connection, and holds your files on someone else's server.
2. Desktop editors work, but don't give that single focused flow out of the box.
3. In-tree builds clutter source folders and can destroy files. A hand-edited `main.bbl` was overwritten in testing [T].
4. LaTeX errors are hard to trace because logs wrap paths and bury messages [T].
5. Local compile failures are often silent. latexmk returned 0 with unresolved citations [T], and MiKTeX silently installed and used an unrelated file with the same name as the project's bibliography [T].

## A.4 Functional requirements

Phase numbers refer to Deliverable I.

**Projects**

| ID | Requirement | Phase |
|---|---|---|
| FR-P1 | Open an existing folder as a project without modifying it | 1 |
| FR-P2 | Create a project in a chosen location, blank or from the default skeleton | 1 |
| FR-P3 | Recent projects, pin, search, and view metadata | 1 |
| FR-P4 | Detect and set the root file; remember the choice per project | 1 |
| FR-P5 | Re-link a project whose folder moved | 1 |
| FR-P6 | Rename and duplicate projects; delete with confirmation via the Recycle Bin | 2 |
| FR-P7 | Import ZIP archives safely | 2 |
| FR-P8 | Organise projects into groups (app-side labels; folders don't move) | 4 |

**File explorer**

| ID | Requirement | Phase |
|---|---|---|
| FR-F1 | Nested tree with icons, create, rename, delete, and context menu | 1 |
| FR-F2 | Visual distinction between source, asset and generated files | 1 |
| FR-F3 | Move, drag and drop, multi-select | 2 |
| FR-F4 | Dependency view: which files the root actually uses, and which are unused | 2 |
| FR-F5 | Project-wide file search | 3 |

**Editor**

| ID | Requirement | Phase |
|---|---|---|
| FR-E1 | LaTeX highlighting, line numbers, bracket matching, auto-indent | 1 |
| FR-E2 | Tabs, unsaved indicators, find and replace in file, core shortcuts | 1 |
| FR-E3 | Font size, light and dark themes | 1 |
| FR-E4 | Code folding and snippets | 2 |
| FR-E5 | Autocomplete: commands, environments, `\ref` labels, `\cite` keys, file paths | 2 |
| FR-E6 | Package-aware completion | 3 |
| FR-E7 | Split editors, command palette, project-wide replace | 3 |

**Compilation**

| ID | Requirement | Phase |
|---|---|---|
| FR-C1 | pdfLaTeX, XeLaTeX, LuaLaTeX via latexmk | 1 |
| FR-C2 | BibTeX and Biber, automatically through latexmk | 1 |
| FR-C3 | Custom `.cls` and `.sty`, `\input`, `\include`, relative paths | 1 |
| FR-C4 | Compile on button or Ctrl+Enter; live output; cancel | 1 |
| FR-C5 | Timeout and memory cap; whole-process-tree termination | 1 |
| FR-C6 | Build output in `Compiled PDFs\<Project>\`; never in the source folder | 1 |
| FR-C7 | Clean build for a project | 1 |
| FR-C8 | Named profiles per root file with custom arguments | 2 |
| FR-C9 | Auto-compile on save (opt-in) | 2 |
| FR-C10 | Batch compile | 4 |
| FR-C11 | Honour `% !TEX root` and `% !TEX program` comments as defaults, and suggest XeLaTeX or LuaLaTeX when a pdfLaTeX build fails on `fontspec` | 2 |

**PDF preview**

| ID | Requirement | Phase |
|---|---|---|
| FR-V1 | Refresh after a successful build, keeping page position | 1 |
| FR-V2 | Zoom, fit-width, fit-page, page navigation | 1 |
| FR-V3 | Manual refresh, download a copy, open externally, reveal in folder | 1 |
| FR-V4 | Source-to-PDF and PDF-to-source navigation | 2 |
| FR-V5 | Thumbnails, search in PDF, full-screen | 3 |

**Diagnostics**

| ID | Requirement | Phase |
|---|---|---|
| FR-D1 | Errors, warnings and info with file and line, click to jump | 1 |
| FR-D2 | Editor markers on error lines | 1 |
| FR-D3 | Missing packages named, with an Install action | 1 |
| FR-D4 | Unresolved references and citations; bibliography errors from `.blg` | 1 |
| FR-D5 | Full raw log always available | 1 |
| FR-D6 | Plain-language explanations for common errors | 2 |

**Settings**

| ID | Requirement | Phase |
|---|---|---|
| FR-S1 | Global settings with project overrides: engine, timeout, theme, font, TeX path | 1 |
| FR-S2 | Autosave, auto-compile | 2 |
| FR-S3 | Custom keyboard shortcuts | 4 |

**History and templates**

| ID | Requirement | Phase |
|---|---|---|
| FR-H1 | Copy the previous version to local history before every overwrite | 1 |
| FR-H2 | Browse, diff and restore local history | 2 |
| FR-H3 | Git status view | 4 |
| FR-T1 | Multi-file templates preserving directory structure | 4 |

## A.5 Non-functional requirements

Targets are proposed [A] and are verified in the phases shown.

| ID | Requirement | Target |
|---|---|---|
| NFR-1 | Offline | Every feature except package install works with no network |
| NFR-2 | Integrity | No crash, conflict or build may lose or alter source content (see C.5) |
| NFR-3 | UI responsiveness | Typing stays responsive during a compile; no frame blocked by a build |
| NFR-4 | Build overhead | Under 500 ms added on top of latexmk's own time |
| NFR-5 | Startup | Under 5 s from launch to a usable screen |
| NFR-6 | Large project | 500 files and a 10,000-line file stay usable |
| NFR-7 | Local-only | Listens on `127.0.0.1` only; every request authenticated |
| NFR-8 | Diagnostics accuracy | Correct file and line for every error in the log test set |
| NFR-9 | Paths | Spaces and non-ASCII in project paths work [T]; output names are made ASCII |
| NFR-10 | Maintainability | Backend modules testable alone; each has a stated interface |

For scale, measured on this laptop for a small project [T]: a fresh build took 6 s (pdfLaTeX with BibTeX) to 17 s (LuaLaTeX with Biber), and a no-change rerun took about 1 s. These are single runs, not benchmarks.

## A.6 User journeys

**J1: Open an existing report.** Open Folder → choose `Engineering_Report` → the app finds `report.tex` and notes `university.cls`, so nothing asks for trust yet → press Ctrl+Enter → the PDF appears, and the output is in `Compiled PDFs\Engineering_Report\` while the source folder is unchanged.

**J2: Fix an error.** Compile fails → the Problems panel shows `chapters/one.tex:14 Undefined control sequence` → click to jump → fix and press Ctrl+S, then Ctrl+Enter. The last good PDF stayed visible throughout.

**J3: Missing package.** Compile fails → "Package `natbib` isn't installed" with an Install button → you approve → it installs and the build reruns. No dialog ever blocks a build.

**J4: External edit.** You edit in another program while the tab has unsaved changes → the app shows a conflict with a diff → keep mine, take theirs, or save a copy. Nothing is overwritten silently.

**J5: Downloaded project.** Open a downloaded folder containing `latexmkrc` → it opens as Restricted → compile runs with `-norc` and shell escape off → a banner explains what was blocked and offers Trust this project. From Phase 2, ZIP import follows the same path, after extracting to a new folder.

**J6: Crash.** The laptop loses power with unsaved edits → on restart, the app offers the draft with a diff against the file on disk.

## A.7 MVP boundary

**In:** Phase 1 as listed in Deliverable I.
**Out, later:** SyncTeX, profiles, ZIP import, autocomplete, split editors, templates, Git view, packaging.
**Out, not planned:** real-time collaboration, accounts, cloud sync, AI features, mobile layout, WYSIWYG editing, Tectonic.

---

# Deliverable B: Competitive Analysis

| Product | Licence | Architecture | Strengths | Weaknesses for this project | Verdict |
|---|---|---|---|---|---|
| Overleaf CE | AGPL-3.0 [D] | Docker, multi-service, Mongo and Redis [D][S] | The reference experience | Needs Docker (not installed here [T]); "all users trusted"; no compile sandbox in CE [D]; no official Windows statement found | **Study the UX; don't run it** |
| VS Code + LaTeX Workshop | MIT [D] | Electron extension | Build-on-save, SyncTeX, log parser, completions [D] | General-purpose UI; less focused | **The real alternative. Reuse its ideas and MIT code** |
| TeXstudio | GPL-3.0 [D] | Qt desktop app, inferred from its build files | Complete features, live checks [D] | No embedding route documented; GPL | **Inspiration only** |
| Texmaker | GPL; exact version varies by source [S] | Qt desktop [S] | Integrated PDF viewer, simple [S] | Not browser-based; official licence page not checked | **Not reused** |
| TeXworks | GPL-2.0 or later [D] | Qt, Poppler [D] | Simple TeX-aware editor with PDF viewer, for casual users [D] | Deliberately minimal; not browser-based | **Not reused** |
| Compile services (Overleaf CLSI) | AGPL-3.0, via Overleaf repo [D] | JSON web API; sandboxing uses Docker sibling containers [D] | A clean compile API shape, with a per-project output model [D] | Docker socket, cloud-oriented; no Windows mention [D] | **Borrow the API idea; don't run it** |
| Tectonic | MIT [D] | XeTeX-derived engine [D] | Self-contained; SyncTeX flag; shell escape off by default [D] | LuaLaTeX support not confirmed; different package model | **Exclude; may become an optional engine** |
| TeXlyre | AGPL-3.0 [D] | Browser and WebAssembly engines [D] | Local-first; real folders via File System Access; collaboration [D] | Browser storage model; external TeX needs a companion app [D] | **Inspiration; closest philosophy** |
| TexLite | AGPL-3.0 [D] | One Node process, SQLite, latexmk with host TeX [D] | Very close architecture; states it's "not a compiler sandbox" [D] | Early-stage; Windows not mentioned; own data directory rather than your folders [D] | **Useful validation; not reused** |
| TeXbrain | Young project [S] | WebAssembly pdfTeX in browser [S] | No install | pdfTeX only [S] | **Not suitable** |
| CodeMirror 6 | MIT [D] | Modular, viewport rendering [D] | Lightweight and extensible | No first-party LaTeX package [S] | **Integrate** |
| Monaco | MIT [D] | Generated from VS Code [D] | IDE features | Heavy [S]; no mobile; no LaTeX mention [D] | **Rejected in favour of CodeMirror** |
| PDF.js | Apache-2.0 [D] | JS with worker | Standard, active | Some viewer features need assembling | **Integrate** |
| TeXLab | GPL-3.0 [D] | Rust language server, Windows binaries [D] | Cross-file features, dependency detection [D] | GPL, so separate process only | **Optional in Phase 3** |

## Reuse classification

| Class | Items |
|---|---|
| **Reuse an existing tool, as an external process** | latexmk, pdfLaTeX, XeLaTeX, LuaLaTeX, BibTeX, Biber, `synctex`, MiKTeX CLI. TeXLab later. |
| **Integrate a library** | CodeMirror 6, `@codemirror/legacy-modes`, PDF.js, React, `react-resizable-panels`, FastAPI, `watchfiles`, `Send2Trash` |
| **Adapt by licence** | LaTeX Workshop's log-parsing approach, MIT [D]; its completion data, pending U2 |
| **Build, as a custom component** | Project registry, safe file operations, app shell, Problems panel, build manager, trust flow |
| **Build, as a new subsystem** | Log parser adapted for this pipeline (includes LuaLaTeX line unwrapping) |

## What to improve on

- **Overleaf:** real folders, no account, and the app keeps working offline.
- **VS Code:** one purpose, and integrity and trust that are visible by default.
- **All of them:** plain-language missing-package handling, success judged from logs, no silent installs.

## What to avoid

- Multi-service deployments (Overleaf).
- Trusting exit codes, or wrapped paths in logs [T].
- MiKTeX's on-the-fly install during a compile [T].
- Project-local code running on open or compile without consent [T].

---

# Deliverable C: System Architecture

## C.1 Overview

```mermaid
flowchart LR
  subgraph Browser["Browser or Edge app window"]
    UI[React shell] --- ED[CodeMirror 6] --- PV[PDF.js]
  end
  UI <-->|"REST + WebSocket, token"| API
  subgraph Backend["Python backend, one process"]
    API[API layer] --> PRJ[projects + SQLite]
    API --> FS[files: safe ops, watcher, path guard]
    API --> ANA[analysis: roots, dependencies]
    API --> BLD[build manager]
    BLD --> DG[diagnostics parser]
    BLD --> ENV[tex_env: detect, packages]
    API --> SYN[synctex wrapper]
  end
  BLD -->|"Job Object"| TEX["latexmk, engine, BibTeX or Biber"]
  FS <--> SRC[("Your LaTeX folders")]
  TEX -.reads.-> SRC
  TEX --> OUT[("Compiled PDFs/Project")]
  BLD --> DATA[("data: previews, history, drafts, app.db")]
  PRJ --> DATA
  FS --> DATA
```

**Style:** modular monolith. Microservices would add deployment, networking and failure modes for no benefit with one user.

## C.2 Components

| Module | Responsibility | Depends on |
|---|---|---|
| `api` | HTTP and WebSocket routes, auth, validation. No business logic. | All services |
| `projects` | Registry, recents, pins, settings resolution | `db` |
| `files` | Path guard, atomic save, conflict check, Recycle Bin, classification, watcher | `db`, `watchfiles`, `Send2Trash` |
| `analysis` | Root detection, static scan of `\input` and `\include`, `.fls` reading | `files` |
| `build` | Queue, job lifecycle, Job Object, streaming, preview copies | `tex_env`, `diagnostics` |
| `diagnostics` | Pure function from log text to structured problems. No I/O besides reading given files. | Nothing |
| `synctex` | Wraps the CLI, normalises paths | `tex_env` |
| `tex_env` | Finds tools, reports versions, checks the package database, installs packages on approval | Nothing |
| `db` | SQLite connection and migrations | Python `sqlite3` |
| Frontend `shell` | Layout, panels, themes, palette | React |
| Frontend `editor` | CodeMirror setup, tabs, markers | CodeMirror |
| Frontend `preview` | PDF.js viewer, toolbar | PDF.js |
| Frontend `problems` | Problems panel, log view, history | API client |
| Frontend `api-client` | Typed REST and WebSocket client | Generated from OpenAPI |

## C.3 Communication

- **REST** for commands and queries, under `/api/v1`.
- **WebSocket** at `/ws` for one-way events: build progress, file changes, status. No commands over the socket, so all authorisation stays in one place.
- **PDF** over HTTP. `FileResponse` supports byte ranges in current Starlette [D].
- **Types:** the frontend client is generated from FastAPI's OpenAPI output, keeping the two toolchains in step.

## C.4 Compilation lifecycle

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> preparing
  queued --> cancelled: replaced by newer request, or cancelled
  preparing --> running
  preparing --> failed: preflight failure (refused name or program, missing .bib or .bst, held aux file)
  preparing --> cancelled: cancelled before the run starts, or the project was forgotten
  running --> parsing: process exited
  running --> cancelled: user cancelled, tree killed
  running --> timed_out: timeout, tree killed
  running --> failed: memory cap (failure_code memory_limit), tree killed
  running --> cancelled: the project was forgotten during the run
  parsing --> succeeded
  parsing --> succeeded_with_warnings
  parsing --> failed
  succeeded --> [*]
  succeeded_with_warnings --> [*]
  failed --> [*]
  cancelled --> [*]
  timed_out --> [*]
```

**Steps:**

1. **Queued.** One active build per project. A new request replaces anything queued and cancels any running build, so only the newest edit is built. Globally, one build runs at a time by default [A], since the laptop has 4 cores.
2. **Preparing.** Save open tabs (the user pressed Compile, so this is expected). Resolve the root, profile and output folder. Refuse a root name latexmk would misread, and a project holding a program named like a build tool (`root_name_unsupported`, `project_shadows_tool`, C.8). Confirm the output folder is app-owned: it carries the marker, or a folder above it in the project's output folder does (TeX makes `sub/` for `\include{sub/x}`), or it holds nothing but app-owned folders (a subfolder root built first). If this job's engine changed, clear only that job's aux files (`<job>.aux`, `.log`, `.fls`, `.bbl` and the like, plus the included `.aux` files its `.fls` lists), never its PDF and never another job's files, so stale `.aux` doesn't break the build [A]; the marker keeps each job's engine. If one of those files is held open, nothing is deleted and the build fails with `locked_output` naming it. Look up every `.bib` and `.bst` the root names: next to the root, in the output folder, written by a `filecontents` environment, or with `kpsewhich --miktex-disable-installer` (one lookup per name, at most 32, 10 s each). One found nowhere stops the build before the compile: `missing_bib`, or `missing_package` for a style, so it can be installed. With a supplied `<job>.bbl`, a missing `.bib` is only a warning. In Restricted mode, a `latexmkrc` or `.latexmkrc` at the project root or beside the root is reported as `latexmkrc_not_run` (info). Read MiKTeX's `[MPM]AutoInstall` setting once, read-only (`initexmf --disable-installer --show-config-value=[MPM]AutoInstall`, about 0.4 s, 5 s limit, cached for 60 s). Anything but `0` (Never) adds one warning, `miktex_auto_install_on`, to the build: a missing font can open MiKTeX's install dialog or install a package, and the user should set "Never install missing packages on-the-fly" in MiKTeX Console. A failed or timed-out read counts as unknown, and warns the same way.
3. **Running.** Start latexmk through a worker thread and `subprocess.Popen`, not `asyncio.create_subprocess_exec`, because uvicorn's Windows reload mode uses a selector loop that can't start subprocesses [S]. The process starts suspended, joins a Job Object with kill-on-close, then resumes [T].
4. **Parsing.** Read the `.log`, `.blg` and latexmk output, and produce structured problems.
5. **Classification** (the result never relies on exit code alone):

| Result | Conditions |
|---|---|
| `succeeded` | PDF produced, no errors, no unresolved references |
| `succeeded_with_warnings` | PDF produced, no fatal errors; warnings or unresolved references, including where latexmk returned 0 [T] |
| `failed` | Fatal errors, or no PDF. A partial PDF may exist [T], but it isn't shown by default |

6. **Publish.** On any result with a good PDF, copy it to `data\previews\<project>\<build>.pdf` (the last 5 are kept [A]), then notify the frontend.

### Standard command

Conceptually, for pdfLaTeX:

```
cwd = folder of the root file
<bin>\latexmk.exe -pdf -norc -f -g -synctex=1 -interaction=nonstopmode -file-line-error
        "-pdflatex=<bin>\pdflatex.exe --disable-installer --max-print-line=10000 --disable-write18 %O %S"
        -outdir=<absolute Compiled PDFs\Project>
        -e "$kpsewhich='<bin>\kpsewhich.exe --miktex-disable-installer %S'"
        -e "$bibtex='<bin>\bibtex.exe --disable-installer %O %S'"
        -e "$biber='<bin>\biber.exe %O %S'"
        -e "$makeindex='<bin>\makeindex.exe --miktex-disable-installer %O -o %D %S'"
        -e "$xdvipdfmx='<bin>\xdvipdfmx.exe --miktex-disable-installer -E -o %D %O %S'"
        main.tex
```

`<bin>` is each tool's absolute path, looked up on the build's `PATH` as `require_tex` does (quoted if it has a space; a missing tool is `tex_not_found`). Windows runs a program from the working folder, the project, before `PATH`: with bare names a program named `pdflatex.exe`, `xelatex.exe`, `lualatex.exe`, `xdvipdfmx.exe`, `biber.exe` or `kpsewhich.exe` in a Restricted project ran in place of the real one [T]. The `-e` settings work with `-norc` [T], and give every MiKTeX program latexmk starts the installer off: latexmk's own `kpsewhich` calls ran without the flag before [T]. Biber takes no such flag and starts `kpsewhich biber.conf` by bare name itself [T]; latexmk starts no Biber while a `.bib` is missing [T], and the preflight above stops a build whose `.bib` is found nowhere. The engines start MiKTeX's own `miktex` (fontmaps, formats) and `miktex-makepk` [T, MiKTeX's logs]; a project holding a program named like any of these, or `perl` or `latexmk`, is refused.

| Flag | Why | Evidence |
|---|---|---|
| `-norc` | Stops project `latexmkrc` running Perl. Removed once trusted. | [T] |
| `-f` | Keeps going after a LaTeX error. Without it, the bibliography never runs after an error, so real citations also appear undefined | [T] |
| `-g` | Always builds. Without it, latexmk skips an up-to-date run: a no-edit rebuild then reused a stale `.log` or `.blg` and reported a false result (a broken `.bib` as `succeeded`), and a Retry after closing a PDF viewer built nothing. Cost, measured on a 12-page document: a one-word edit goes from 2.60 to 6.15 s with Biber and from 2.47 to 3.01 s with BibTeX, and is unchanged without a bibliography tool. A no-edit rebuild takes one engine pass plus the tool | [T] |
| `--disable-installer` | Prevents the blocking dialog and silent wrong-file installs | [T] |
| `--max-print-line=10000` | Stops path truncation. pdfLaTeX and XeLaTeX only: **LuaLaTeX rejects it** | [T] |
| `--disable-write18` | No shell escape when untrusted. Trusted uses `--restrict-write18` | [D], restricted default [T] |
| `-outdir` absolute | Out-of-tree; latexmk creates subfolders for `\include` | [T] |
| `-synctex=1` | Navigation data, written beside the PDF | [T] |

Each engine's flag set lives in `studio.build.command` (`build_command`). Tools called directly go through `studio.tex.invoke.run_tool`, which refuses to start a TeX tool without its installer-off flag (`--disable-installer` for the engines, `bibtex` and `miktex`; `--miktex-disable-installer` for `kpsewhich`, `makeindex`, `xdvipdfmx` and `synctex`), except for `install_for_file` and `refresh_package_database`; a lone `--version` is allowed [T].

A root file in a subfolder runs from its own folder with `TEXINPUTS=<project root>;` set, so a class at the project root is found [T].

**Never set:** `BIBINPUTS`, because forcing it made latexmk skip BibTeX and return 0 [T]. Never run from Git Bash or an MSYS environment, where BibTeX failed to find the project's file [T]. The app starts with a clean environment and strips MSYS variables.

### Output folder rules

- Base: `output_root` setting, default `C:\Users\<you>\Desktop\mylatex_studio\Compiled PDFs`.
- Project folder: ASCII slug of the project name, because **Biber failed with a non-ASCII output path** [T]. A space works [T]. Clashes become `CV-2`. The slug is stored in the database so renames don't orphan output.
- A root file in a subfolder mirrors that path, so `a/main.tex` and `b/main.tex` don't collide. Two top-level roots use their own job names. A subfolder name that is not plain ASCII becomes an ASCII slug plus a short hash of the original (`Réport` -> `Report-3fa9c1`, `章` -> `folder-8d21ab`), so `章` and `節` cannot collide; ASCII names are unchanged. Reason [T]: Perl (which runs latexmk) turns CJK in its command line into `?`, so `-outdir` could not be created, and Biber fails on a non-ASCII output path.
- Limits found by real runs [T]: (1) Perl also rewrites non-ANSI characters in the environment, so for a project path outside the Windows ANSI code page the root-folder `TEXINPUTS` entry is given as an ASCII path relative to the working folder. (2) A root file whose own name is outside the ANSI code page (`論文.tex`) writes no log on any engine, and is refused with `root_name_unsupported`. (3) `\include{章/f}` in an ASCII project works: TeX creates the folder in the output folder itself. (4) A `.bib` in the project root is not found from a root in a subfolder; `BIBINPUTS` stays unset by rule, and the preflight's `missing_bib` error says so before the compile. (5) The memory cap setting has a floor of 1024 MB: start-up commit is about 246 MiB for pdfLaTeX, 393 MiB for XeLaTeX and 200 MiB for LuaLaTeX [T], and a lower cap fails clean builds or mislabels errors as `memory_limit`.
- Each app-created folder holds a marker file. Clean Build refuses to delete anything from a folder without it, and only ever deletes inside that folder.

## C.5 File handling and integrity

**Invariant:** a compile never writes to a LaTeX folder [T for the tested layouts]. The app writes there only for saves and file actions you request.

**Save protocol:**

1. Client sends content plus the `base_hash` of the version it opened.
2. Server compares against the file on disk. A mismatch returns `409 Conflict`; nothing is written.
3. Copy the current version to local history.
4. Write a temporary file in the same folder, flush it, and atomically replace the target (`os.replace`).
5. On `PermissionError`, retry briefly (3 attempts, 100 to 500 ms [A]) for antivirus or sync locks, then report the failure without losing the draft.
6. Encoding and line endings are preserved per file: detect on open, keep on save. Non-UTF-8 opens with a warning and is never silently converted.

**External changes:** `watchfiles` (Rust `notify`, batched [D]) watches open projects. The app's own writes are recognised by hash and ignored. A clean tab reloads with a notice; a tab with unsaved edits shows a conflict. If a project's watch is dropped or overflows [U], the app rehashes open files on the next focus.

**Drafts:** unsaved tab contents are journalled to `data\drafts\` every few seconds [A], deleted on save, and offered with a diff on restart.

**Deletion:** Recycle Bin only, using `Send2Trash` (Windows supported [D]). If it fails, refuse rather than permanently delete.

**Classification:**

| Class | Rule |
|---|---|
| Source | `.tex .cls .sty .bib .bst .def .cfg .ltx .dtx` |
| Asset | Images, PDFs and other binary files |
| Generated | Known extensions such as `.aux .log .toc .fls .fdb_latexmk .synctex.gz`, shown dimmed. Never auto-deleted |
| `.bbl` | **Treated as source** unless produced by this app, which protects supplied files [T]. Out-of-tree builds leave them untouched |

**Root detection:** scan `.tex` files in the project (bounded depth and size [A]) for `\documentclass`. Prefer `main.tex`, then files named after the folder, then files not `\input` by another. One candidate is selected silently; several prompt once, and the answer is remembered. `.tex` files with no `\documentclass`, such as `supplementary.tex`, can still be set by hand.

**Dependencies:** the recorder file `main.fls` from a real build gives actual inputs [T for presence], and the static scan is used before the first build. The `.fls` is authoritative because `\input` paths can be computed by macros.

## C.6 Security

**Threat model:** the owner is trusted, but documents, archives and websites visited in the same browser are not. Compiling is treated as running code.

### Localhost hardening

| Control | Detail |
|---|---|
| Bind | `127.0.0.1` only, never `0.0.0.0` |
| Launch token | Random per launch, in the launch URL; swapped for an `HttpOnly`, `SameSite=Strict` cookie, then removed from the URL |
| Host allowlist | Only `127.0.0.1:<port>` and `localhost:<port>`, which defeats DNS rebinding [S] |
| WebSocket | Origin and token checked **inside the handler**, because HTTP middleware doesn't run on the upgrade. CVE-2026-53869 was exactly this bug in a FastAPI local server [S] |
| CORS | None configured; cross-origin use stays blocked |
| CSP | Same-origin scripts only, no remote content |

### Filesystem

- Every path is resolved and must stay inside the project root.
- Reject symlink or junction escapes, Windows alternate data streams (`:`), reserved names (`CON`, `NUL` and others), and trailing dots or spaces.
- Each file API takes `project_id` plus a relative path, never an absolute path.

### Trust levels

| Level | `latexmkrc` | Shell escape | How it's set |
|---|---|---|---|
| **Restricted** (default for opened folders and ZIPs) | Blocked | Off | Default |
| **Trusted** (default for folders created in the app) | Allowed | MiKTeX restricted list | One click, when needed |
| **Trusted + shell escape** | Allowed | Full | Explicit per-project switch with a warning |

When a restricted build fails because of a blocked feature, or a `latexmkrc` is present, a banner says what's blocked and why.

### Resource limits

Job Object kill-on-close [T for the kill, D for the limit flags], memory cap via `JOB_OBJECT_LIMIT_JOB_MEMORY` [D, untested], timeout, and a cap on retained log size [A]. A killed latexmk alone leaves the engine running [T], so all termination goes through the job.

### ZIP import

Reject absolute paths, `..`, reserved names, symlinks and encrypted entries. Enforce limits on total size, file count and compression ratio [A]. Extract to a new empty folder, and mark it Restricted.

### Known limitations

- **TeX can read outside the project** [T]. `AllowUnsafeInputFiles` is a global MiKTeX setting, and the app won't change your global settings. A malicious document could copy a file you can read into its PDF. Mitigation: treat untrusted documents accordingly; evaluate a Windows sandbox in Phase 5.
- **There's no OS sandbox in the MVP.** Restricted mode reduces risk but doesn't eliminate it.
- **pdfLaTeX and XeLaTeX font generation honours only MiKTeX's global auto-install setting** [T, 2026-11-02]. For a font with no TFM file, both engines start `miktex-maketfm` without an installer flag (the log shows `miktex-maketfm --verbose <font>`), and a review build installed a real package this way. They have no option to stop font generation, `miktex-maketfm --disable-installer` exists but the engines don't pass it, and MiKTeX documents no per-process switch or environment override. With `[MPM]AutoInstall` set to Never (`initexmf --show-config-value=[MPM]AutoInstall` prints `0`), a made-up font fails in 2.5 s (pdfLaTeX) and 4.4 s (XeLaTeX) with "Metric (TFM) file not found", no dialog and no install. The app therefore reads the setting before every build and warns (`miktex_auto_install_on`) when it isn't Never; it never writes it. LuaLaTeX gets `--no-mktex=tfm` and starts no font tool.
- **`-e` overrides a trusted project's `latexmkrc` for the tool variables.** `$kpsewhich`, `$bibtex`, `$biber`, `$makeindex` and `$xdvipdfmx` are set on the command line at every trust level, so a Trusted project's `latexmkrc` cannot change them. This is intended: the tool paths and the installer flags are fixed at every trust level.
- **Restricted LuaLaTeX can write with Lua** [T]. `\directlua{io.open('f','w')}` wrote `f` into the project folder (the working folder), against C.5's invariant. LuaTeX's `--safer` blocks it, but luaotfload then refuses to run ("luaotfload can't run with option --safer") and every `fontspec` document fails [T], so it is not used.
- **`\bibliography{../refs}` from a root in a subfolder** fails with BibTeX, which runs in the output folder and won't open a `../` database [T]; it works with Biber.
- **A slug reused after Forget inherits the old output folder.** A new project that gets a forgotten project's slug finds its marked folder and builds into it.
- **The Recycle Bin guard only refuses non-fixed drives.** Windows can still delete permanently on a fixed drive whose Recycle Bin is disabled, or for a file larger than the bin's size limit. The app can't detect either before the call, so "Recycle Bin or refusal" holds only where the bin is active.

## C.7 PDF delivery

`GET .../builds/{id}/pdf` serves the immutable preview copy with range support [D]. Because the file never changes, the browser can cache it, and external locks on `main.pdf` don't affect it. PDF.js reloads and restores page and zoom. Viewer components: `pdfjs-dist` core plus its viewer module. Which features sit in the reusable module versus the full viewer is [U], and is checked in Phase 1 before the toolbar is built.

## C.8 Error handling

| Layer | Approach |
|---|---|
| API | Typed error body: `{code, message, detail}`. Stable codes such as `conflict`, `path_outside_project`, `no_root_file`, `root_name_unsupported`, `project_shadows_tool` |
| Refused builds | `root_name_unsupported` (400, `{root}`): a file or folder name in the root's path starts with `-` (latexmk reads it as an option [T]), the file name holds a character latexmk refuses (`$ % ~ \` and control characters, `latexmk.pl`'s `$illegal_in_texname`), or it is outside the ANSI code page. `project_shadows_tool` (400, `{file}`): the project root or the root's folder holds a `.exe` or `.com` named like a program a build starts (the engines, `latexmk`, `perl`, `kpsewhich`, `bibtex`, `biber`, `makeindex`, `xdvipdfmx`, `miktex`, `miktex-makepk`). Both are refused before a build row; a saved default root or a program that appears later fails the build with that `failure_code` |
| Builds | LaTeX failures are normal results, not exceptions. Infrastructure failures use a separate `infrastructure_error` code |
| Frontend | Inline where the problem is; toasts only for transient information. No failure is silent |
| Logging | Rotating app log at `data\logs\`, excluding file contents |
| Crash recovery | Interrupted builds are marked `failed` on restart; drafts are offered |

### Log parser design

Log parsing is one of this project's hard problems. Simple regular expressions fail on the wrapped paths seen in testing [T].

Pipeline: normalise → rejoin wrapped lines → track the file stack by matching parentheses, as LaTeX Workshop does [D] → match message patterns → attach file and line → de-duplicate across passes → classify.

- **Line-prefixed errors first:** `-file-line-error` output is the main signal, and with wide lines it's reliable [T].
- **LuaLaTeX:** still wraps [T], so the rejoin step is required. It uses the known width and the file stack, and is tested against LuaLaTeX logs.
- **Paths resolve against the build's cwd.** Files outside the project are labelled, not linked.
- **Unknown messages are shown, never dropped.** The raw log is always available.
- **Bibliography:** parse `.blg` from both BibTeX and Biber, whose formats differ [T].
- **Missing packages:** ``File `x.sty' not found`` [T], for every file kind the install action accepts (`.sty`, `.cls`, `.def`, `.fd`, `.clo`, `.ldf`, `.bbx`, `.cbx`, `.dbx`, `.lbx`, `.lua`, `.bst`), and BibTeX's ``I couldn't open style file x.bst`` [T].
- **Refusals that look like locks:** MiKTeX refuses an `\openout` outside the working and output folders with the same ``I can't write on file`` message as for a held file [T]; an absolute or `../` name is `write_blocked`, anything else `locked_output`.
- **Testing:** a golden corpus of real logs per engine, each with an expected problem list.

## C.9 Database

Holds index data only. Deleting it loses recents, pins and settings, but never documents. See Deliverable F.

## C.10 Configuration

Precedence, lowest to highest: built-in defaults → global → project → build profile. Stored in SQLite and validated on read; an invalid value falls back with a warning.

## C.11 Startup and shutdown

**Startup:**

1. Launcher (`start-studio`, in Phase 5 possibly a wrapper) checks a lock file in `data\`. If an instance is running, open a tab on it.
2. Pick a free port on `127.0.0.1`, and generate the token.
3. Run migrations and start the server.
4. Detect TeX tools in the background. The UI opens regardless, showing a setup screen if anything is missing, or if MiKTeX's package database is missing [T], with an offer to refresh it.
5. Open Edge in app mode, falling back to the default browser.

**Shutdown:** Quit is in the menu; otherwise the backend exits after 30 minutes with no connected clients and no running builds [A]. Cancels builds, flushes drafts, and closes Job Objects, which kills any remaining compile processes [T]. If the backend crashes, the same kill-on-close behaviour applies to its handle [D].

## C.12 On-disk layout

```
C:\Users\<you>\Desktop\mylatex_studio\
├── backend\  frontend\  docs\  tests\     (application, once authorised)
├── Compiled PDFs\                         (your chosen output)
│   └── Engineering_Report\
│       ├── report.pdf  report.log  report.aux  report.synctex.gz ...
│       └── chapters\one.aux
└── data\                                  (app state, git-ignored)
    ├── app.db  logs\  drafts\  history\  previews\

C:\Users\<you>\Documents\LaTeX\            (your projects, never touched by builds)
    └── Engineering_Report\  report.tex  university.cls  chapters\  references.bib
```

`Compiled PDFs\` and `data\` are git-ignored. Paths are settings, so moving the app is a settings change.

---

# Deliverable D: UX and UI Specification

## D.1 Principles

1. **The document stays visible:** failed builds don't blank the preview.
2. **Every failure says what to do next.**
3. **Keyboard first:** every action has a shortcut or a palette entry.
4. **Dense but calm:** a developer tool, not a website. No cards, hero sections or decorative gradients.
5. **State is always visible:** saved, building, restricted.

## D.2 Project dashboard

```
┌ Local LaTeX Studio                                                    ⚙  ☾ ┐
│ [🔍 Search projects…]            [+ New] [📂 Open Folder] [⇪ Import ZIP]     │
│                                                                             │
│ PINNED                                                                      │
│ ★ Engineering_Report   …\LaTeX\Engineering_Report   report.tex   2 h ago  ✓ │
│ ★ CV                   …\LaTeX\CV                   main.tex     1 d ago  ✓ │
│ RECENT                                                                      │
│   Cover_Letter         …\LaTeX\Cover_Letter         letter.tex   3 d ago  ✖ │
│   Paper_Draft ⚠ Folder not found                         [Re-link] [Remove] │
│                                                                             │
│ TeX: MiKTeX 25.3 · latexmk 4.86a · Biber 2.20                               │
└─────────────────────────────────────────────────────────────────────────────┘
```

Empty state: a short sentence, plus Open Folder and New Project buttons.
Row menu: Pin, Open output folder, Reveal, Rename, Remove from list (leaves files alone), Delete (Recycle Bin, with confirmation).

## D.3 Editor screen

```
┌ ◂ Report ▾ │ main.tex ▾ │ pdfLaTeX ▾ │ ▶ Compile ▾ ■ │ ● Saved │ ⚠ Restricted │ ⚙ ┐
├──────────┬───────────────────────────────┬───────────────────────────────────┤
│ FILES  + │ main.tex ● │ one.tex │ refs.bib │ ◀ 3/42 ▶  − 110% + ⇔ ▯ ⤢ ⬇ ↗ ⟳  │
│ ★main.tex│  12 \section{Results}         │                                   │
│ ▾chapters│  13 Text \cite{knuth}         │                                   │
│  one.tex │ ✖14 \badcommand               │        PDF.js preview             │
│ ▸figures │  15                           │                                   │
│ university.cls                           │                                   │
│ references.bib                           │ ⚠ Showing last good build (14:02) │
├──────────┴───────────────────────────────┴───────────────────────────────────┤
│ Problems ✖2 ⚠3 │ Build log │ History                   Failed in 2.4 s  ⟳    │
│ ✖ chapters/one.tex:14  Undefined control sequence \badcommand                │
│ ⚠ main.tex:40          Citation `smith2020` not found in references.bib      │
└──────────────────────────────────────────────────────────────────────────────┘
```

| Region | Behaviour |
|---|---|
| Top bar | Back to dashboard, project, root, engine, Compile with a menu (Clean Build, Compile Settings), Stop while building, save state, trust badge, settings |
| Left | File tree, resizable, collapsible (Ctrl+B) |
| Centre | Tabs and editor, with markers and unsaved dots |
| Right | PDF toolbar and preview, resizable, collapsible |
| Bottom | Problems, Build log, History; opens automatically on failure, resizable, collapsible (Ctrl+J) |

Minimum width is a 13-inch laptop, about 1280 px [A]. Below that, the tree collapses first.

## D.4 File explorer

```
FILES                       [+📄][+📁][⟳]
★ main.tex                   root file
▾ chapters/
    one.tex            ●     unsaved
▸ figures/
  university.cls       ⛭     class
  custom.sty           ⛭     package
  references.bib       📚    bibliography
  bibliography.bbl     📚    supplied bibliography
  old_notes.tex        ⦸     not used by the root (after build)
```

Right-click: Open, Set as Root, Rename, Delete, Copy Path, Reveal in Explorer. Phase 2 adds move, drag and drop, and multi-select. Generated files appear dimmed.

## D.5 PDF preview

Toolbar: page field, prev and next, zoom, fit-width, fit-page, full-screen (Phase 3), open externally, reveal, reload.
States:

| State | Display |
|---|---|
| No build yet | "Press Ctrl+Enter to compile" |
| Building | Thin progress line; the previous PDF stays interactive |
| Failed | Last good PDF with a banner: "Build failed. Showing 14:02." with a View Problems link |
| No PDF ever | The failure summary and the first error |

## D.6 Diagnostics panel

Grouped by file, with counts. Each row: icon, `file:line`, plain message; click jumps; expand shows the raw log excerpt. A problem located in a generated file (`.aux`, `.toc` and the like, or anything in the output folder) has no file or line, so nothing to jump to; the location is in the excerpt. A failure without a usable log (`log_unreadable`, `no_pdf`, `tool_exit`) keeps the last 4 KB of latexmk's console output as its excerpt.

Categories: `latex_error`, `missing_package`, `missing_file`, `missing_bib`, `undefined_reference`, `undefined_citation`, `locked_output`, `write_blocked`, `shell_escape_blocked`, `latexmkrc_not_run`, `miktex_auto_install_on`, `font`, `overfull`, `package_warning`, `latex_warning`, `fatal`, `bib_error`, `bib_warning`, `log_unreadable`, `blg_unreadable`, `no_pdf`, `tool_exit`. `info` problems never change a build's status. Filter: errors, warnings, info. Typesetting warnings (overfull boxes) sit in their own collapsed group, because a large report can have hundreds.

Action messages:

| Situation | Message | Action |
|---|---|---|
| Missing package | Package `natbib` isn't installed | Install |
| Package database missing | MiKTeX's package list isn't installed | Refresh |
| Blocked `latexmkrc` (`latexmkrc_not_run`, info, `detail.file`) | This project's `latexmkrc` wasn't run | Trust project |
| MiKTeX may install on the fly (`miktex_auto_install_on`, warning, `detail.auto_install`) | A missing font can open MiKTeX's install dialog or install a package | None; set "Never install missing packages on-the-fly" in MiKTeX Console |
| Blocked shell command (`shell_escape_blocked`, warning, `detail.command`) | A shell command was blocked: `...` | Trust project with shell escape |
| Blocked write (`write_blocked`, warning, `detail.file`) | MiKTeX refused to write a file outside the build folders | None |
| Citation | Citation `x` not found in `refs.bib` | Open `refs.bib` |
| Locked PDF | `main.pdf` is open in another program | Retry |
| Timeout | Stopped after 120 s | Raise limit, Retry |

## D.7 Settings

A two-pane screen with a search box at the top. Each setting shows where its value comes from (default, global, project).

| Section | Settings |
|---|---|
| General | Default project folder, output folder |
| Editor | Font, size, theme, tab width, wrap |
| Compile | Default engine, timeout, memory cap, auto-compile |
| Preview | Default zoom, refresh behaviour |
| TeX | Detected paths, versions, Refresh package list |
| Shortcuts | Phase 4 |
| Project tab | Root, engine, profiles, trust level, overrides |

## D.8 Shortcuts

| Action | Shortcut |
|---|---|
| Compile | Ctrl+Enter |
| Stop build | Ctrl+Shift+. |
| Save | Ctrl+S |
| Quick open file | Ctrl+P (app window only; a browser tab keeps it for printing) |
| Command palette | Ctrl+Shift+P |
| Toggle tree | Ctrl+B |
| Toggle bottom panel | Ctrl+J |
| Next or previous problem | F8, Shift+F8 |
| Find, replace | Ctrl+F, Ctrl+H |

Some browser-reserved shortcuts, such as Ctrl+W and Ctrl+T, can't be reliably captured in a normal tab, which is the reason for the Edge app-window default.

## D.9 Design system

**Tokens** are CSS custom properties, with light and dark values for every colour.

| Category | Tokens |
|---|---|
| Surfaces | `bg-app`, `bg-panel`, `bg-elevated`, `bg-hover`, `bg-selected` |
| Text | `text-primary`, `text-secondary`, `text-disabled` |
| Lines | `border-subtle`, `border-strong` |
| Accent | `accent`, one restrained blue, for focus and primary action |
| Status | `error`, `warning`, `success`, `info`, always paired with an icon |
| Spacing | 4 px grid: 4, 8, 12, 16, 24 |
| Radius | 2, 4, 6 px |
| Type | UI: system font (Segoe UI Variable) 12 and 13 px. Code: Cascadia Code or Consolas 13 px |
| Sizes | Row 24 px, toolbar 32 px, top bar 40 px, tab 32 px |
| Icons | Lucide, 16 px (licence to confirm at install) |
| Motion | 100 to 150 ms, for panels and feedback only; honours reduced-motion |

**Components:** Button (primary, default, ghost, icon), Tab, TreeRow, MenuItem, Toast, Banner, Dialog, Field, Select, Tooltip, Badge, SplitHandle, Spinner, ProgressLine, EmptyState.

**Behaviour rules:**

- Visible keyboard focus on everything.
- Destructive actions are never primary and always state what happens.
- Loading longer than 200 ms shows a progress hint. Skeletons aren't used; the existing content stays visible.
- Colour contrast meets WCAG AA.
- Accessibility: tree and tabs use proper ARIA roles.

---

# Deliverable E: Technical Stack Recommendation

## E.1 Backend

| Criterion | **Python + FastAPI** | Node + Fastify | Rust + Axum |
|---|---|---|---|
| Windows process control | Tested Job Object via `ctypes` [T] | Needs native add-on or `taskkill` | Excellent |
| Fit with existing skills | Strong | Moderate | Toolchain not installed [T] |
| Dev complexity | Low | Low | High |
| Packaging | PyInstaller or similar; antivirus false positives possible [A] | Node bundling | Single binary |
| Long-term | Good | Good | Good |
| **Verdict** | **Selected** | Viable | Overkill |

Details: FastAPI, Uvicorn, Pydantic, `watchfiles` (MIT [D]), `Send2Trash` (BSD-3 [D]), built-in `sqlite3`. **SQLAlchemy is not needed**: a handful of tables, simple queries and plain migration scripts.

## E.2 Editor

| Criterion | **CodeMirror 6** | Monaco |
|---|---|---|
| Licence | MIT [D] | MIT [D] |
| Weight | About 1.3 MB vs about 5 MB gzipped in one real app [S] | Heavier |
| LaTeX | Legacy `stex` mode, MIT [D]; Overleaf's Lezer grammar exists, AGPL [D] | No LaTeX mentioned; would need a Monarch tokeniser [D] |
| Custom UI | Decorations, facets, view plugins [D] | Good but more opinionated |
| Precedent | Overleaf's own grammar targets it [D] | VS Code |
| Multi-tab | Separate state objects are cheap [D] | Model system is good |
| **Verdict** | **Selected** | Rejected |

**Language plan:**

- **Phase 1:** `@codemirror/legacy-modes` `stex`, MIT [D].
- **Phase 2 onward:** behind one `LanguagePack` interface. Options include `codemirror-lang-latex` (AGPL-3.0-or-later, built on Overleaf's grammar [D]), or writing a permissive grammar.

## E.3 Frontend

React and TypeScript, built with Vite. `react-resizable-panels` (MIT [D]). PDF.js via `pdfjs-dist` (Apache-2.0; needs Node 22.13+ or 24+ to build [D], and Node 24 is installed [T]). CSS Modules with design tokens, which gives a dense custom UI with fewer dependencies than Tailwind. State with Zustand [A]. Each dependency's licence gets checked at install.

## E.4 Desktop shell

| Option | Assessment |
|---|---|
| **Browser or Edge app window** | **Selected for Phases 1 to 4.** No extra toolchain; offline; app window frees Ctrl+P and similar [A] |
| Tauri | Small [S], but needs Rust, which isn't installed [T], and a Python sidecar. Evaluate in Phase 5 |
| Electron | About 96 MB minimum [S]; bundles Chromium. Fallback in Phase 5 |
| pywebview | Keeps everything in Python. Not researched here. Evaluate in Phase 5 |

## E.5 TeX toolchain

| Option | Assessment |
|---|---|
| **MiKTeX + latexmk** | **Selected.** Installed, and tested end to end [T] |
| TeX Live | Designed for via `tex_env`; not tested until Phase 5 |
| Tectonic | Excluded (see Deliverable B) |

latexmk orchestrates passes, including BibTeX and Biber [D][T]. Writing a custom pass runner would duplicate it.

## E.6 Testing

pytest (backend), Vitest (frontend units), Playwright (end-to-end). LaTeX integration tests use real MiKTeX, with fixtures in version control.

## E.7 Licence record

`docs/LICENCES.md`, listing each dependency's name, licence and how it's linked. Phase 1 CI fails on an unrecorded licence. GPL and AGPL parts appear only in these forms:

| Component | Licence | Boundary |
|---|---|---|
| TeXLab | GPL-3.0 | Separate process, optional |
| AGPL LaTeX grammar, if adopted | AGPL | Behind `LanguagePack`, removable |
| LaTeX Workshop package data | Pending U2 | Data files, replaceable |

This is engineering guidance rather than legal advice.

---

# Deliverable F: Data and API Design

## F.1 Database schema

SQLite at `data\app.db`.

**`projects`**

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT PK | UUID |
| `path` | TEXT UNIQUE | Absolute folder |
| `name` | TEXT | Display name |
| `output_slug` | TEXT UNIQUE | ASCII output folder name |
| `trust` | TEXT | `restricted`, `trusted`, `trusted_shell` |
| `default_root_id` | TEXT FK | |
| `pinned` | INTEGER | 0 or 1 |
| `group_name` | TEXT NULL | Phase 4 |
| `created_at`, `last_opened_at` | TEXT | ISO 8601 UTC |

**`root_files`**: `id`, `project_id`, `rel_path`, `profile_id`, `detected` (auto or manual). Unique on (`project_id`, `rel_path`).

**`build_profiles`**

| Column | Notes |
|---|---|
| `id`, `project_id`, `name` | |
| `engine` | `pdflatex`, `xelatex`, `lualatex` |
| `bib_mode` | `auto`, `bibtex`, `biber`, `none`. `auto` lets latexmk decide [D] |
| `extra_args` | JSON array, validated against a blocklist for restricted projects |
| `timeout_s`, `memory_mb` | NULL means inherit |

**`builds`**

| Column | Notes |
|---|---|
| `id` | TEXT PK, UUID hex |
| `project_id` | TEXT FK to `projects`, `ON DELETE CASCADE` |
| `root`, `engine` | TEXT: the project-relative root and the engine, as built. Profiles, and a `root_id` and `profile_snapshot`, arrive in Phase 2 |
| `status` | TEXT, lifecycle state: `queued`, `preparing`, `running`, `parsing`, `succeeded`, `succeeded_with_warnings`, `failed`, `cancelled`, `timed_out` (CHECK) |
| `failure_code` | TEXT NULL: why a failed build failed when no problem says so (`memory_limit`, an error code such as `project_shadows_tool`, or `infrastructure_error`) |
| `exit_code` | INTEGER NULL |
| `created_at`, `started_at`, `finished_at` | TEXT, ISO 8601 UTC; `created_at` NOT NULL |
| `pdf_preview_path` | TEXT NULL, the stored copy under `data\previews` |
| `error_count`, `warning_count` | INTEGER, default 0 |

**`problems`**: `id` (INTEGER PK), `build_id` (FK, `ON DELETE CASCADE`), `severity` (`error`, `warning`, `info`; CHECK), `category`, `file`, `line`, `message`, `raw_excerpt` (default `''`), `detail_json` (JSON object for machine use, such as `{"file": "natbib.sty"}`, or NULL).

**`settings`**: `scope` (`global` or project ID), `key`, `value_json`. Primary key (`scope`, `key`).

**`history_entries`**: `id`, `project_id`, `rel_path`, `content_hash`, `blob_path`, `size`, `created_at`, `reason`.

Indexes: `builds(project_id, created_at)`, `problems(build_id)`, `history_entries(project_id, rel_path, created_at)`. Migrations are numbered SQL scripts tracked by `PRAGMA user_version`.

## F.2 REST API

Base path `/api/v1`. All routes need the session cookie.

**Projects**

| Method | Path | Purpose |
|---|---|---|
| GET | `/projects?query=&pinned=` | List |
| POST | `/projects/open` | `{path}`: register a folder |
| POST | `/projects` | `{parent_path, name, skeleton}`: create |
| GET | `/projects/{id}` | Metadata, roots, trust |
| PATCH | `/projects/{id}` | Name, pin, default root, trust |
| POST | `/projects/{id}/relink` | `{new_path}` |
| DELETE | `/projects/{id}?mode=forget` | Remove from the list and erase the app's local history and settings for the project. The project's folder and files aren't touched |
| POST | `/projects/{id}/trash` | Move folder to Recycle Bin; needs `{confirm_name}` |
| POST | `/projects/import-zip` | Phase 2 |
| POST | `/projects/{id}/duplicate` | Phase 2 |

**Files**

| Method | Path | Purpose |
|---|---|---|
| GET | `/projects/{id}/tree` | Tree with classifications |
| GET | `/projects/{id}/file?path=` | Content, `hash`, `encoding`, `eol` |
| GET | `/projects/{id}/raw?path=` | Binary assets |
| PUT | `/projects/{id}/file` | Save (see F.4) |
| POST | `/projects/{id}/file/create` | `{path, kind}` |
| POST | `/projects/{id}/file/rename` | `{from, to}` |
| POST | `/projects/{id}/file/trash` | `{paths}` |
| GET | `/projects/{id}/drafts` | List recoverable drafts |
| PUT | `/projects/{id}/draft` | `{path, content, base_hash, encoding, eol}`: journal unsaved text |
| DELETE | `/projects/{id}/draft?path=` | Discard a draft |
| GET | `/projects/{id}/history?path=` | Phase 2 |
| POST | `/projects/{id}/history/{entry}/restore` | Phase 2 |

**Builds**

| Method | Path | Purpose |
|---|---|---|
| POST | `/projects/{id}/builds` | `{root?, engine?}`, as a relative path and an engine name, defaulting to the project's: returns `{build_id}`, 202. `profile_id` arrives with profiles in Phase 2 |
| GET | `/projects/{id}/builds?limit=` | History |
| GET | `/builds/{id}` | Status and counts |
| POST | `/builds/{id}/cancel` | Cancel |
| GET | `/builds/{id}/problems` | Structured problems |
| GET | `/builds/{id}/log` | Raw log |
| GET | `/builds/{id}/pdf` | Immutable PDF, range-capable |
| POST | `/projects/{id}/clean` | Clear the project's output folders (one per root, subfolders included; only marked folders). 409 `conflict` with `{build_id}` while the project has a running or queued build; 423 `file_locked` with `{locked: [names]}` after deleting everything else if a file is open elsewhere |
| POST | `/projects/{id}/reveal-output` | Open in Explorer |

**Other**

| Method | Path | Purpose |
|---|---|---|
| GET | `/projects/{id}/analysis/roots` | Candidates |
| GET | `/projects/{id}/analysis/dependencies` | Phase 2 |
| POST | `/builds/{id}/synctex/forward` | `{file, line, column}` → `{page, x, y}`; Phase 2 |
| POST | `/builds/{id}/synctex/reverse` | `{page, x, y}` → `{file, line, in_project}`; Phase 2 |
| GET, PATCH | `/settings` and `/projects/{id}/settings` | Settings with source of each value |
| GET | `/tex/status` | Tools, versions, package database state |
| POST | `/tex/packages/install` | `{file}`, the missing file a build named; user-approved only. Refused (`package_file_not_allowed`) unless a stored `missing_package` problem has `detail.file` equal to the name; one install runs at a time |
| POST | `/tex/packages/refresh-database` | Refresh the package list |
| POST | `/app/quit` | Shut down |

## F.3 WebSocket events

Server to client only. Each event has `type`, `ts`, `seq`. On reconnect, the client re-fetches state, so missed events are harmless.

| Event | Payload |
|---|---|
| `build.queued` | `build_id`, `project_id` |
| `build.started` | `build_id`, `project_id`, `engine`, `root` |
| `build.output` | `build_id`, `chunk`: batched at most every 100 ms [A] |
| `build.pass` | `build_id`, `tool`, `pass`: parsed from latexmk output |
| `build.finished` | `build_id`, `project_id`, `status`, `failure_code`, `error_count`, `warning_count`, `pdf_url` (null without a preview), `duration_ms` |
| `file.changed` | `project_id`, `path`, `hash`, `change` |
| `file.tree_changed` | `project_id` |
| `project.missing` | `project_id` |
| `tex.status_changed` | Current status. Not published yet: Plan 3 owns it |
| `app.shutting_down` | Reason |

## F.4 File operation contracts

**Save: `PUT /projects/{id}/file`**

Request: `{path, content, base_hash, encoding, eol}`. Use `base_hash: null` only for a new file.

| Response | Meaning |
|---|---|
| 200 `{hash, history_id}` | Saved |
| 400 `path_outside_project` | Path guard rejection |
| 409 `conflict` `{disk_hash}` | Disk differs from `base_hash`, or the file is gone (`disk_hash` null); nothing written |
| 422 `unencodable` `{position}` | Text can't be represented in the file's encoding; nothing written |
| 423 `file_locked` | Still locked after retries; nothing written, draft retained |
| 507 `disk_full` | Nothing written |

**Guarantees for all write operations:**

1. Paths validated before any I/O.
2. Atomic, or the target stays unchanged.
3. Previous content is in local history before an overwrite.
4. No operation overwrites an existing target unless the request says so. Rename and create return 409 when the target exists.
5. Case-only renames are handled explicitly, because Windows paths are case-insensitive.
6. Delete uses the Recycle Bin or fails. It never permanently deletes.

## F.5 Build job lifecycle

See C.4 for states. Contract:

- `POST /builds` returns immediately with a `build_id`. Only `build.finished` or `GET /builds/{id}` declares the outcome.
- Cancelling is idempotent, and a finished build's cancel is a no-op.
- At most one running build per project. A second POST while running cancels the current one and queues the new one, because the newest edit is what you want.
- A build row is written before the process starts. On restart, any non-terminal row becomes `failed` with `interrupted`.
- Retention: last 50 builds per project in the database, last 5 preview PDFs [A].

---

# Deliverable G: Risk Register

Likelihood (L) and impact (I) are scored from 1 to 5, as judgements [A]. Score = L × I.

| ID | Type | Risk | L | I | Score | Mitigation | Evidence |
|---|---|---|---|---|---|---|---|
| R1 | Technical | Log parsing misattributes file or line, especially LuaLaTeX | 4 | 4 | 16 | Golden log corpus per engine; raw log always shown; unknowns surfaced | Wrap issue [T] |
| R2 | Security | Malicious project runs code or exfiltrates files | 2 | 5 | 10 | Trust levels; `-norc`; shell escape off; Phase 5 sandbox evaluation; stated limitation | `latexmkrc`, file read [T] |
| R3 | Integrity | Save bug loses user content | 2 | 5 | 10 | Atomic save, hash check, local history, drafts, fault-injection tests | Design |
| R4 | Technical | MiKTeX dialog hangs a build | 2 | 4 | 8 | `--disable-installer` everywhere; test that scans all tool calls and fails on any unlisted MiKTeX program; job timeout. pdfLaTeX and XeLaTeX font generation (`miktex-maketfm`) honours only MiKTeX's global `[MPM]AutoInstall` setting [T]: the app reads it before each build and warns unless it is Never | Observed [T] |
| R5 | Integrity | MiKTeX silently supplies a wrong file with a matching name | 2 | 4 | 8 | No on-the-fly installs (for pdfLaTeX and XeLaTeX fonts, only while MiKTeX's auto-install setting is Never; see C.6); preflight warns when a file named by `\bibliography` or `\addbibresource` isn't in the project, because `.blg` records only the name [T] | Observed [T] |
| R6 | Technical | latexmk returns success with an incomplete document | 4 | 3 | 12 | Classification from logs | Observed [T] |
| R7 | Technical | Non-ASCII paths break tools | 3 | 3 | 9 | ASCII output slugs; test matrix; warn on unsupported combinations | Biber failure [T] |
| R8 | Technical | Stale aux corrupts a build after an engine or package change | 3 | 3 | 9 | Auto-clear on engine change; Clean Build; offer it on specific errors | [A] |
| R9 | Technical | External lock on `main.pdf` fails builds | 4 | 2 | 8 | Preview uses private copy; clear message and retry | U6 |
| R10 | Technical | Antivirus or sync locks files during save | 3 | 3 | 9 | Retry, then fail safely, keeping draft | [A] |
| R11 | Technical | File watcher misses events | 3 | 3 | 9 | Hash check at save is the real protection; rehash on focus | Design |
| R12 | Technical | Python 3.14 wheels unavailable | 2 | 2 | 4 | Check U1; fall back to 3.13 | [U] |
| R13 | Technical | Root in subfolder cannot find class at project root | 3 | 3 | 9 | Check U3 in Phase 0 | [U] |
| R14 | Technical | Biber behaves differently under XeLaTeX or LuaLaTeX | 1 | 3 | 3 | Keep the combination in the integration matrix | All six passed [T] |
| R15 | Technical | SyncTeX points at a generated file or a wrong path | 4 | 2 | 8 | Normalise paths; label out-of-project results | Mixed separators, `.bbl` [T] |
| R16 | Security | DNS rebinding or cross-site WebSocket attack | 2 | 4 | 8 | Host allowlist, token, Origin check inside handler | CVE [S] |
| R17 | Security | Path traversal or junction escape via API | 2 | 4 | 8 | Path guard with tests | Design |
| R18 | Security | Malicious ZIP | 2 | 4 | 8 | Validation, limits, Restricted default | Design |
| R19 | Operational | MiKTeX update changes behaviour | 3 | 3 | 9 | Integration tests against the real install; `tex_env` version reporting | Package database was missing [T] |
| R20 | Operational | Missing package needs network while offline | 3 | 2 | 6 | Clear message naming the package; never hang | [T] |
| R21 | Operational | Project moved or renamed externally | 3 | 2 | 6 | Re-link flow | Design |
| R22 | Operational | Output folder deleted or moved | 2 | 2 | 4 | Recreated on next build; the source is unaffected | Design |
| R23 | Operational | Build output grows large over time | 3 | 1 | 3 | Output only holds the latest; show size; Clean Build | [A] |
| R24 | Usability | Browser shortcuts conflict | 4 | 2 | 8 | Edge app window default; alternative bindings in a tab | [A] |
| R25 | Usability | Explicit save surprises Overleaf habits | 2 | 2 | 4 | Clear indicator; autosave setting | Decision |
| R26 | Usability | Trust prompts annoy or get clicked blindly | 3 | 2 | 6 | Prompt only when needed; say exactly what's enabled | Design |
| R27 | Usability | Overfull box noise buries real errors | 4 | 2 | 8 | Separate collapsed group | Design |
| R28 | Project | Scope creep delays a usable MVP | 4 | 4 | 16 | Phase gates; Deliverable A's exclusions; use the app on real work after Phase 1 | Judgement |
| R29 | Project | VS Code stays good enough and the project stalls | 3 | 3 | 9 | Each phase delivers something usable; you can stop at any phase | You chose to build |
| R30 | Legal | Adopted dependency's licence blocks open-sourcing | 2 | 3 | 6 | Licence record and boundaries from day one | U2 |
| R31 | Technical | LuaLaTeX's first font-cache build outlasts the timeout | 3 | 3 | 9 | Detect luaotfload's "can take several minutes" message, show it, and don't apply the normal timeout to that run | Message seen [T] |
| R32 | Technical | Fonts or Unicode behave differently per engine, for example `fontspec` under pdfLaTeX or missing system fonts | 4 | 2 | 8 | Plain-language font errors; engine suggestion (FR-C11); test fixtures with non-Latin text | [A] |
| R33 | Integrity | Same file edited in two tabs or windows | 2 | 3 | 6 | Hash check at save produces a conflict rather than an overwrite | Design |
| R34 | Technical | Large document makes the PDF or editor slow | 3 | 2 | 6 | Editor renders only the viewport [D]; PDF.js renders per page; measured against NFR-6 | [A] |

**Top priorities:** R1 and R28 (16), then R6 (12), then R2 and R3 (10).

---

# Deliverable H: Superpowers Development Strategy

## H.1 Skills inspected

These are the skills actually available. I read `brainstorming`, `writing-plans` and `subagent-driven-development` in full, and read the opening sections of the rest. Skills are re-read when invoked, so the current version always applies.

| Skill | When | How this project uses it |
|---|---|---|
| `using-superpowers` | Every session | Skill check before acting |
| `brainstorming` | New subsystem or scope change | Used for this blueprint. New scope re-enters here. Its hard gate requires an approved spec, then a reviewed plan |
| `writing-plans` | After spec approval | One plan per sub-project (below), with Global Constraints and Review Focus, each task carrying an Interfaces block |
| `using-git-worktrees` | Start of each plan's execution | Isolated workspace. **Needs `git init` first: this folder isn't a repository.** Requires your consent |
| `subagent-driven-development` | Plan execution, recommended | Fresh implementer and reviewer per task, a ledger, up to 5 fix rounds, and a final whole-branch review |
| `executing-plans` | Alternative for mechanical plans | Inline execution with TDD, a ledger and one final review. Cheaper, with no per-task review |
| `test-driven-development` | Every feature and fix | Red, green, refactor. No production code before a failing test. Exceptions, such as config, need your agreement |
| `systematic-debugging` | Any failure | Root cause before fix. Especially for LaTeX and Windows behaviours |
| `verification-before-completion` | Before any completion claim | Run the command, read the output, then claim. Matches your rule that code that runs isn't necessarily correct |
| `requesting-code-review` | After major features, before merge | Reviewer with a prepared package |
| `receiving-code-review` | When feedback arrives | Verify against the code before acting; push back with reasons |
| `dispatching-parallel-agents` | Multiple unrelated failures | Only for independent problems; never parallel implementers on shared files |
| `finishing-a-development-branch` | When a plan is complete | Tests must be green, then you choose how to integrate |

Other available skills are relevant only in passing: `engineering:testing-strategy` for test planning; `engineering:architecture` for new ADRs. `diagnosing-superpowers` and `writing-skills` aren't part of the normal flow.

## H.2 Workflow

```mermaid
flowchart TD
  A[brainstorming: this spec] --> B{You approve the spec?}
  B -->|changes| A
  B -->|yes| C[writing-plans: Plan 1]
  C --> D{You review plan and pick execution}
  D --> E[using-git-worktrees]
  E --> F[subagent-driven-development]
  F --> G["Per task: test-driven-development, then task review"]
  G --> H[Final branch review]
  H --> I[verification-before-completion]
  I --> J[finishing-a-development-branch]
  J --> K{More plans in this phase?}
  K -->|yes| C
  K -->|no| L[Phase gate: you use it on real work]
  L --> M{Scope changes?}
  M -->|yes| A
  M -->|no| C
  G -.failure.-> S[systematic-debugging]
  S -.-> G
```

Your ten-step process maps as follows:

| Your step | Skill or artefact |
|---|---|
| 1. Brainstorm and clarify | `brainstorming` (done) |
| 2. Explore alternatives | `brainstorming` approaches (done) |
| 3. Agree product spec | Deliverable A, your review |
| 4. Design architecture | Deliverables C, E, F |
| 5. Implementation plan | `writing-plans` |
| 6. Independently testable tasks | Task sizing rules in `writing-plans` |
| 7. TDD | `test-driven-development` |
| 8. Review each subsystem | `subagent-driven-development` task reviews, `requesting-code-review` |
| 9. Integrate | Plan boundaries and `finishing-a-development-branch` |
| 10. Test the application | Playwright, real-project corpus, `verification-before-completion` |

## H.3 Conventions

- **Spec authority:** this file binds. A conflict with a plan resolves in favour of the spec, and a recorded ruling.
- **Stop conditions:** per the skill, execution stops only for destructive operations, security-sensitive actions, external side effects, or a plan too broken to proceed. Anything touching your real LaTeX folders counts as one.
- **Test isolation:** tests only touch temporary folders, and always disable the MiKTeX installer. A test harness guard fails the suite if a compile runs without it.
- **Global Constraints** for every plan come from this spec: the standard flags in C.4, the save protocol in C.5, the output path, and the licence rule in E.7.
- **Model use:** chosen per the skills' guidance; the final whole-branch review on the most capable model.

---

# Deliverable I: Implementation Roadmap

Sizes are relative (S, M, L, XL), not dates [A]. Each phase ends with a usable app and a go or no-go decision by you.

## Dependency overview

```mermaid
flowchart LR
  P0[Phase 0: Feasibility] --> P1A[Plan 1: Backend core]
  P1A --> P1B[Plan 2: Build + diagnostics]
  P1A --> P1C[Plan 3: Frontend shell]
  P1B --> P1D[Plan 4: Integration + hardening]
  P1C --> P1D
  P1D --> P2[Phase 2]
  P2 --> P3[Phase 3]
  P2 --> P4[Phase 4]
  P3 --> P5[Phase 5]
  P4 --> P5
```

Plans 2 and 3 can run in either order once Plan 1 is done, and Plan 3 can use a stub API.

## Phase 0: Feasibility (size S, mostly done)

**Objective:** close the remaining unknowns before committing to code.

| Task | Verify |
|---|---|
| Root in a subfolder with class at root (U3) | Compile a fixture; PDF produced |
| Missing-file to package mapping and install command (U5) | Install a small package through the planned flow, with your approval |
| Acrobat lock error text, if Acrobat is available (U6) | Capture the message |
| Long paths and OneDrive-synced folders (U7) | Compile a fixture, or document the limit |
| LaTeX Workshop data licence (U2) | Decision recorded |
| Collect test projects (U8) | CV and report copied to a test area, with your approval |
| PDF.js module contents | Confirm which viewer features are reusable |
| `git init`, with consent | Repository with `.gitignore` and this spec |

**Done:** every U item has a result written into this spec.

## Phase 1: MVP (size XL)

**Objective:** you can open a real project, edit, compile with any engine, trace errors and preview the PDF, without risk to your files.

**Dependencies:** Phase 0.

**Main challenges:** log parsing, process control, save integrity, keeping the PDF preview smooth during rebuilds.

### Plan 1: Backend core (L)

| Task | Verify |
|---|---|
| App skeleton, auth, Host and Origin checks | Requests without token, with bad Host, or with bad WebSocket Origin are rejected |
| SQLite and migrations | Fresh and upgrade paths tested |
| Project registry | Open, list, pin, re-link |
| Path guard | Table of traversal, junction, stream and reserved-name cases |
| File read and classification | Encoding and EOL detected; `.bbl` rule |
| Atomic save, conflict check, history, drafts | Fault injection: interrupted write leaves the original intact; 409 on hash mismatch; history contains the old content |
| File create, rename, Recycle Bin | No overwrite without consent; Recycle Bin failure means refusal |
| File watcher | External edit event; own writes ignored |
| Root detection | Single, multiple and none |

### Plan 2: Build and diagnostics (L)

| Task | Verify |
|---|---|
| `tex_env` detection and status | Works, and reports missing tools and missing package database |
| Job Object runner | Kills the whole tree; killing the parent alone would orphan the engine, as in testing |
| Build manager and lifecycle | Queue, replace, cancel, timeout, crash recovery |
| Output folder rules | ASCII slugs, collisions, marker file, clean refuses unmarked folder |
| Log parser and golden corpus | Expected problems per engine, including LuaLaTeX wrapping |
| BibTeX and Biber diagnostics | `.blg` parsing for both |
| Result classification | Unresolved citation with exit 0 is `succeeded_with_warnings` |
| Missing-package and package-database flows | No dialog can appear; install only on approval |
| Trust levels | `latexmkrc` not run when restricted; run when trusted |
| Integration matrix | Three engines × BibTeX, Biber × paths with spaces and accents |

### Plan 3: Frontend shell (L)

| Task | Verify |
|---|---|
| Vite, React, tokens, themes, API client generation | Build works; light and dark render |
| Dashboard | Recents, pins, search, states |
| Panels and layout persistence | Resize, collapse, restore |
| File tree | Render, operations, keyboard |
| Editor and tabs | Highlighting, unsaved state, find and replace, shortcuts |
| Save and conflict UI | Conflict diff; draft restore |
| PDF preview | Reload keeps position; zoom and fit |
| Problems panel, log view, editor markers | Click to jump; states from D.6 |
| Compile controls and live output | Build events drive the UI |
| Settings | Value source shown |

### Plan 4: Integration and hardening (M)

| Task | Verify |
|---|---|
| Launcher, single instance, shutdown | Startup under 5 s; no orphan processes after quit |
| End-to-end journeys J1 to J6 | Playwright with real MiKTeX |
| Real-project corpus | Your projects compile identically to your current workflow, with source folders unchanged, checked by hash |
| Security pass | `security-review` against C.6 |
| Performance | NFR targets measured and reported |
| Licence record | Complete |

**Phase 1 acceptance:**

1. J1 to J6 pass end to end.
2. Each listed project builds with the correct engine, and its source folder's hashes are identical before and after.
3. No MiKTeX dialog can appear; a test proves that all tool invocations carry the flags.
4. All errors in the log corpus show the correct file and line.
5. You use it on a real document for at least a week and agree to continue.

**Testing:** unit tests for pure modules (parser, path guard, classifier); integration tests with real LaTeX; fault injection for save; Playwright for journeys.

### Notes for Plan 2 and Plan 3

Facts about the Plan 1 backend that later plans must respect:

- Text sent to `PUT file` must use LF only. The server applies `eol` when it writes.
- Call `POST /projects/open` when entering a project, including when restoring tabs. The watcher doesn't run otherwise.
- Use the canonical path the API returns (on-disk case, `/` separators) as the key for tabs, drafts and history.
- Renaming a file moves neither its draft nor `default_root`. Plan 3 must handle both.
- The app's own create and rename still emit `file.changed` and `file.tree_changed` events.
- Writes must use fetch or XHR. HTML form POSTs are not supported.
- Any PDF served from `raw` must be displayed through PDF.js.
- `python -m studio` needs `PYTHONPATH=backend` until Plan 4's launcher exists.

## Phase 2: Full LaTeX workflow (size L)

**Objective:** navigate between source and PDF, and handle complex projects with several root files and build configurations.
**Dependencies:** Phase 1.
**Challenges:** SyncTeX coordinates in PDF.js; correct dependency analysis; completion data licensing.

| Deliverable | Acceptance |
|---|---|
| SyncTeX both ways | Click in PDF lands on the right line; out-of-project targets labelled; forward search highlights in PDF, for all three engines |
| Multiple roots and named profiles | Switch root and engine without stale state |
| Dependency view | Used and unused files correct against `.fls` |
| Local history UI | Diff and restore |
| Folding, snippets, autocomplete | Labels, citations and file paths from the project; commands from data |
| Plain-language explanations | Top 20 common errors covered |
| ZIP import, project rename, duplicate, move, drag and drop, multi-select | Malicious ZIP corpus rejected |
| Auto-compile and autosave settings | Debounced; never compiles a half-saved state |
| Magic comments and engine suggestion (FR-C11) | Fixtures select the right root and engine |

**Testing:** coordinate tests with known fixtures; malicious ZIP corpus; completion unit tests.

## Phase 3: Advanced editing (size M)

**Objective:** make long editing sessions on large documents fast and keyboard-driven.
**Dependencies:** Phase 2.
**Challenges:** large-project search speed; keeping a split view consistent.
**Testing:** Playwright for split views and the palette; performance measured against NFR-6; the full suite run with and without TeXLab.

| Deliverable | Acceptance |
|---|---|
| Split editors | Same file in two panes stays in sync |
| Command palette, quick open | All commands reachable |
| Project-wide search and replace | Fast at NFR-6; replace goes through history |
| Thumbnails, PDF search, full-screen | Work on a 200-page PDF |
| Optional TeXLab | App works unchanged without it |
| Package-aware completion | Completes for packages actually loaded |

## Phase 4: Personal productivity (size M)

**Objective:** start new documents quickly and manage many projects.
**Dependencies:** Phase 2.
**Challenges:** template parameters without building a template language.
**Testing:** every starter template compiled in CI with its intended engine; template copying checked by comparing directory trees; Git view tested on temporary repositories.

| Deliverable | Acceptance |
|---|---|
| Template system | Copies full directory structure; fills name and title placeholders |
| Starter templates | CV, engineering report, dissertation, paper, specification, lab report, cover letter, proposal, documentation; each compiles in CI |
| Project groups, metadata | Search by group |
| Git status view | Read-only status and diff first |
| Batch compile | Queue with per-project results |
| Custom shortcuts | Conflicts detected |

## Phase 5: Packaging and optimisation (size M to L)

**Objective:** install and run it like a normal Windows application, if that turns out to be worthwhile.
**Dependencies:** Phases 3 and 4 as chosen.
**Challenges:** antivirus false positives on bundled Python; WebView2 availability.
**Testing:** installer run on a clean Windows user account; offline start with networking disabled; integration matrix repeated on TeX Live; backup and restore round trip.

| Deliverable | Acceptance |
|---|---|
| Decide wrapper: none, pywebview, Tauri or Electron | ADR written after a small prototype |
| Installer | Clean install on a fresh Windows user; offline start |
| TeX Live support | Integration matrix passes |
| Sandbox evaluation | ADR on AppContainer or similar |
| Backup and restore of `data\` | Round trip tested |
| User documentation | Covers setup and trust |

## Definition of done (every task)

1. Test written first and seen to fail, then pass.
2. Full relevant suite green, with the output read rather than assumed.
3. Reviewed against this spec.
4. No new unrecorded dependency licence.
5. Integrity invariants unaffected, or newly tested.
6. Behaviour claims re-verified on this machine, not inferred from documentation.

---

# Deliverable J: Architecture Decision Record

**ADR-001: Local LaTeX Studio foundation.**
**Status:** Proposed, pending your approval of this document.

**Context.** One user, Windows, offline. Documents must stay normal folders. Must handle custom classes, multi-file projects, three engines and two bibliography tools. VS Code + LaTeX Workshop is a capable alternative, but you chose to build a focused tool you own, and may open-source it.

**Decision.**

- **Build** a browser-based LaTeX workspace, served locally by one Python process.
- **Stack:** FastAPI and SQLite backend; React, TypeScript, CodeMirror 6 and PDF.js frontend; latexmk with MiKTeX for compilation.
- **Output:** always out of tree, in `mylatex_studio\Compiled PDFs\<Project>\`.
- **Safety:** compilation is treated as running code, with installs disabled during builds, Job Object control, trust levels, and judging success from logs.
- **Licensing:** permissive core; GPL and AGPL only behind removable boundaries.

**Why.**

1. Each risky assumption was tested on this machine: separate build folders protect sources; MiKTeX's dialog and silent installs had to be designed out; exit codes can't be trusted; `latexmkrc` runs code; killing latexmk orphans the engine.
2. Python makes the hard parts simple, and the Job Object approach already works.
3. latexmk avoids rebuilding pass orchestration, and CodeMirror and PDF.js avoid rebuilding the editor and viewer.
4. A modular monolith keeps one deployable unit for one user.

**The MVP contains** project opening, file tree, tabbed editor, safe saving with conflict detection and drafts, all three engines with BibTeX and Biber, process control, a Problems panel with source navigation, a PDF preview, the trust model and the missing-package flow.

**Deliberately postponed:** SyncTeX (Phase 2), profiles, ZIP import, autocomplete (Phase 2), split editors, palette, thumbnails (Phase 3), templates, Git view (Phase 4), desktop packaging, TeX Live, sandboxing (Phase 5).

**Rejected:** running Overleaf CE (Docker, trust model); Theia or VS Code as a base (too much framework, less yours); Tectonic as the main engine (LuaLaTeX unconfirmed); Monaco (heavier, no LaTeX advantage); microservices; SQLAlchemy; in-tree builds (proven unsafe).

**Consequences.**

- Two toolchains to maintain, reduced by generating API types.
- Tied to MiKTeX behaviour until Phase 5; integration tests catch changes.
- No OS sandbox initially, and TeX can read files outside a project. This is stated plainly in the UI docs.
- The project competes with a good free alternative, so each phase has to be worth using in its own right.

---

# Appendix: Test Evidence

All tests ran on 2026-11-01 from throwaway folders in the session scratchpad, except where noted.

| Test | Result |
|---|---|
| **Standard command (C.4), all six combinations:** pdfLaTeX, XeLaTeX, LuaLaTeX × BibTeX, Biber, with `\include` in a subfolder, shell escape disabled, output under a `Compiled PDFs` path | **All passed:** exit 0, citations resolved, SyncTeX produced, source tree unchanged. 6.2 s to 17.2 s |
| pdfLaTeX, custom `.cls` and `.sty`, `\include` in subfolder, `\input`, BibTeX, spaces and accents in project and output paths | Success; citations resolved; source tree unchanged |
| Rerun with no changes | About 1 s |
| Supplied `main.bbl`, no `.bib`, out-of-tree | Citation resolved, source `.bbl` unchanged |
| Hand-edited `main.bbl` with `.bib` present, in-tree | **Overwritten** |
| Biber, output path with a space | Success, citations resolved |
| Biber, output path with `é` | **Failed**, exit 12 |
| Biber, project path with `é`, plain output path | Success; missing key reported, with exit 0 |
| XeLaTeX and LuaLaTeX via latexmk with fontspec | Success, SyncTeX produced. LuaLaTeX only succeeded after the package index refresh and first font-cache build; the exact cause of the earlier failure wasn't established |
| `--max-print-line=10000` | pdfLaTeX and XeLaTeX honour it; **LuaLaTeX rejects it** and wraps |
| Default line width on a deep path | Path truncated in the `file:line` error |
| Missing package, installer disabled | Clear ``File `x.sty' not found``, exit 12, no dialog |
| `kpsewhich` on a missing package, default settings | **Blocking GUI dialog** |
| `kpsewhich --miktex-disable-installer` | No dialog |
| `MIKTEX_MPM_AUTOINSTALL=0` environment variable | Doesn't override the setting |
| Run under Git Bash | BibTeX couldn't find the project's bibliography; MiKTeX installed `feupphdteses` because it contains `References.bib`, and BibTeX used that wrong file; latexmk exit 0. Whether a dialog was answered is unknown |
| `BIBINPUTS` forced to project folder | latexmk skipped BibTeX, with exit 0 and no bibliography |
| SyncTeX forward | Needs absolute paths; relative returned nothing |
| SyncTeX reverse | Works; mixed `/` and `\` in paths; can point at generated `.bbl` |
| Project `latexmkrc` | **Executed** by default; not with `-norc` |
| Absolute `\input` outside project | **Allowed** |
| `\openout` to `../` | Refused |
| `\write18{echo}` | Blocked in restricted mode |
| Killing latexmk only | **Engine kept running** |
| Job Object with kill-on-close | Whole tree terminated |

**MiKTeX configuration found:** `[MPM]AutoInstall=2`, `ShellCommandMode=Restricted`, `AllowUnsafeInputFiles=true`, `AllowUnsafeOutputFiles=false`.

**Changes made to this laptop during planning:** MiKTeX's package database was refreshed and `logreq` installed, both with your approval. `feupphdteses` and `minted` were installed by accident and removed with your approval. MiKTeX's settings weren't changed.

**Not tested:** Job Object memory limit, PDF.js integration, `watchfiles` behaviour under load, any application code, Windows long paths, OneDrive behaviour.

# Sources

Accessed 2026-11-01.

**Editors and tools:** [Overleaf](https://github.com/overleaf/overleaf) · [Overleaf software requirements](https://docs.overleaf.com/on-premises/getting-started/requirements/software-requirements) · [Overleaf CLSI](https://github.com/overleaf/overleaf/tree/main/services/clsi) · [LaTeX Workshop](https://github.com/James-Yu/LaTeX-Workshop) · [TeXstudio](https://github.com/texstudio-org/texstudio) · [TeXworks](https://github.com/TeXworks/texworks) · [Texmaker](https://en.wikipedia.org/wiki/Texmaker) · [Texmaker metadata, Debian](https://appstream.debian.org/sid/main/metainfo/texmaker.html) · [TeXlyre](https://github.com/TeXlyre/texlyre) · [TexLite](https://github.com/SWUFE-DB-Group/TexLite) · [TeXbrain coverage](https://runtimewire.com/article/texbrain-local-pdftex-git-browser-braian-plaku) · [Tectonic](https://github.com/tectonic-typesetting/tectonic) · [Tectonic compile docs](https://docs.rs/crate/tectonic/0.17.0/source/docs/src/v2cli/compile.md) · [TeXLab](https://github.com/latex-lsp/texlab)

**TeX:** [latexmk manual](https://www.mankier.com/1/latexmk) · [MiKTeX pdfTeX options](https://docs.miktex.org/manual/miktex-pdftex.html) · [latexmk BIBINPUTS discussion](https://www.tug.org/pipermail/tex-live/2018-May/041624.html)

**Frontend:** [CodeMirror guide](https://codemirror.net/docs/guide/) · [Monaco](https://github.com/microsoft/monaco-editor) · [Replit editor comparison](https://blog.repl.it/codemirror) · [codemirror-lang-latex](https://github.com/texlyre/codemirror-lang-latex) · [Overleaf LaTeX grammar](https://raw.githubusercontent.com/overleaf/overleaf/main/services/web/frontend/js/features/source-editor/lezer-latex/latex.grammar) · [PDF.js](https://github.com/mozilla/pdf.js) · [legacy-modes on npm](https://registry.npmjs.org/@codemirror/legacy-modes/latest) · [pdfjs-dist on npm](https://registry.npmjs.org/pdfjs-dist/latest) · [react-resizable-panels on npm](https://registry.npmjs.org/react-resizable-panels/latest)

**Backend and platform:** [Starlette responses](https://starlette.dev/responses/) · [watchfiles](https://watchfiles.helpmanual.io/) · [Send2Trash](https://pypi.org/pypi/Send2Trash/json) · [uvicorn loop discussion](https://github.com/Kludex/uvicorn/pull/1257) · [Windows Job Objects](https://learn.microsoft.com/nl-nl/windows/win32/procthread/job-objects) · [Tauri vs Electron figures](https://www.youngju.dev/transcribe/culture/2026-05-14-tauri-2-rust-webview-desktop-mobile-electron-alternative-deep-dive-2026)

**Security:** [VS Code Workspace Trust](https://code.visualstudio.com/docs/editing/workspaces/workspace-trust) · [CVE-2026-53869](https://www.sentinelone.com/vulnerability-database/cve-2026-53869/)
