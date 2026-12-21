# Phase 2c: Builds and errors (design)

Date: 2026-12-19. Status: approved by the user (2026-12-19). Behaviour decided with the user on 2026-12-19; calls marked "(Claude's call)" are for the user to check.

Part of Phase 2 as split in `2026-12-18-phase-2-split-design.md`. Covers FR-C8, the `fontspec` part of FR-C11, FR-D6 and FR-F4 of `2026-11-01-local-latex-studio-design.md`, risk R32, and the Phase 2 acceptance rows "Multiple roots and named profiles: switch root and engine without stale state", "Plain-language explanations: top 20 common errors covered", "Dependency view: used and unused files correct against `.fls`" and "Magic comments and engine suggestion (FR-C11): fixtures select the right root and engine".

## 1. Intent

Real projects hold more than one document (a thesis and its slides) and build one document more than one way (draft and final, slides and a beamer handout). Today the app has one main-file menu and one engine for the whole project: switching documents means re-picking the engine by hand, and nothing keeps two ways of building the same file apart. When a build fails, the Problems panel shows TeX's own words, which a non-expert often cannot act on. Before sharing a project the user wants to see which files no document uses.

2c gives each main file its own named build profiles chosen in one click, suggests the right engine when `fontspec` fails under pdfLaTeX, explains the 20 most common errors in plain words beside the raw message, and marks unused files in the file tree.

## 2. Goals, non-goals, anti-goals

Goals:
- Several main files per project, each with one or more named profiles (engine, bibliography mode, extra engine arguments, job name, timeout, memory). The top bar picks main file and profile in one click; each main file remembers the profile last used.
- Switching main file or profile never reuses another profile's build files, and never shows another document's PDF as if it were this one's.
- A pdfLaTeX build that fails on `fontspec` (or `unicode-math`) offers XeLaTeX or LuaLaTeX; one click switches the profile, compiles, and offers Undo.
- Plain-language explanations, in the app's own words, for 20 common errors, beside the raw message.
- The file tree marks project files that no main file uses, for tidying before sharing.

Non-goals:
- Batch compile of every main file (FR-C10, Phase 4).
- Profiles for agents: the agent's `compile` builds the main file with its current profile, at Restricted trust as today; no MCP tool to list or choose profiles. Explanations are not added to agent tool output (Claude's call: agents read TeX's messages fine, and tool output stays short).
- Deleting or moving unused files for the user.
- Editing `% !TEX` comments from the app.
- Profiles that travel with the project (no file written into the project).

Anti-goals (a failure even if it technically works):
- A Restricted project gains a way to run shell commands, write outside its folders, or pass latexmk code through profile arguments.
- A file one main file uses is marked unused because another main file does not use it.
- Explanation text copied or closely paraphrased from Overleaf (AGPL), LaTeX Workshop or TeXstudio (GPL-derived), or any other source. The core may be open-sourced under a permissive licence.
- The PDF pane shows slides.pdf while thesis.tex and its profile are selected.
- A profile change silently alters an existing saved profile, except the fontspec action, which says so and offers Undo.

## 3. What the user sees and does

### 3.1 Main files and profiles (decided with the user)

The top bar's Main file and Engine menus become one split control:

```
 [ thesis.tex › Final ▾ ]  [▶ Compile  Ctrl+Enter]
      ┌──────────────────────────────────┐
      │ thesis.tex                        │
      │   ✓ Final        XeLaTeX · Biber  │
      │     Draft        XeLaTeX · Biber  │
      │ slides.tex                        │
      │     Default      pdfLaTeX         │
      │     Handout      pdfLaTeX · job handout │
      │ ───────────────────────────────── │
      │ Other documents found             │
      │     figures/plot.tex              │
      │ ───────────────────────────────── │
      │ Edit profiles…                    │
      │ Add main file…                    │
      └──────────────────────────────────┘
```

- **Main files are only the ones the user chose or built (decided with the user).** The menu lists them with their profiles. Files the app detects (`\documentclass`, not included elsewhere, as `detect_roots` finds them when the menu opens) that are not main files are listed under **Other documents found**, at most 8, with no profiles. Choosing or building one makes it a main file with a Default profile. Detected files never count for the unused-file view.

- One click on a profile row selects that main file and profile (and remembers it as the main file's last profile). Clicking a main file's name selects it with its last-used profile.
- **Edit profiles…** opens a dialog for the selected main file (Claude's call: a dialog, not a Settings section, because profiles belong to one main file): a list of its profiles with New, Duplicate, Rename, Delete (not the last one), and a form: name, engine (**Automatic** or pdfLaTeX, XeLaTeX, LuaLaTeX), bibliography (Automatic, BibTeX, Biber, None), extra arguments, job name, timeout and memory (blank = inherit from project or global settings). The dialog also has **Remove from main files** for the main file.
- **Add main file…** opens the existing quick-open picker filtered to `.tex` files; the tree's existing "Set as main file" item also adds one (and selects it).
- **Automatic engine:** the main file's `% !TEX program` comment, otherwise the project's `compile.default_engine` (default pdfLaTeX). A fixed engine wins over the comment.
- A new main file gets one profile, **Default**: engine Automatic, bibliography Automatic, no extra arguments, no job name, timeout and memory inherited.
- **Existing projects** (migration): each known main file gets a Default profile. If the project has a project-level `compile.default_engine` override (set through today's Engine menu), the Default profiles get that engine fixed, so builds don't change; otherwise Automatic.
- The status bar's engine label shows the engine the selected profile resolves to.
- Settings precedence, lowest to highest: built-in defaults, global, project, build profile (spec C.8 / settings). `compile.default_engine` stays in Settings as the fallback for Automatic.

**Switching** main file or profile:
- The PDF pane shows the newest successful build of the selected main file and profile whose preview still exists. Only one preview is kept per project (unchanged), so after a switch the pane usually says **"Compile slides.tex to see it."** (profile switch: "Compile thesis.tex (Draft) to see it."). Problems and the build log follow the same rule: they show the selected pair's latest build, or nothing.
- Each profile builds into its own output folder (section 5.3), so no aux file, `.bbl` or PDF of one profile is read by another.

### 3.2 Extra arguments and job name (decided with the user)

- **Extra arguments** are passed to the engine (not to latexmk). Shell-escape flags are refused in the field, with the reason: "Shell commands are set by the project's trust level." Section 5.4 lists what is accepted.
- When a build reports `shell_escape_blocked` (minted and the like), the problem row gets **Allow shell commands for this project**, which opens the existing trust dialog.
- **Job name:** blank means the main file's name. Set (for example `handout`), the build runs with that job name, so `\jobname` is `handout`, and the PDF, log, SyncTeX and `.fls` take that name; Save PDF suggests `handout.pdf`. Allowed: the characters a main-file name may have today (`unsupported_root_name` rules), no folder separators, at most 64 characters. Two profiles of one main file may not share a job name (they have separate folders anyway, but it keeps Save PDF names distinct; Claude's call).

### 3.3 The fontspec suggestion (decided with the user)

A pdfLaTeX build fails with fontspec's (or unicode-math's) "requires either XeTeX or LuaTeX" error. That problem row shows:

```
 ✖ main.tex  The fontspec package requires either XeTeX or LuaTeX.
   This document uses system fonts, which pdfLaTeX cannot load. Build it with XeLaTeX or LuaLaTeX.
   [Use XeLaTeX]  [Use LuaLaTeX]   ▸ raw log
```

- **Use XeLaTeX** sets the profile's engine to XeLaTeX (fixed), compiles, and shows a notice: "The Final profile now uses XeLaTeX. [Undo]". Undo restores the previous engine value (Automatic or the fixed one) and does not compile.
- A fixed engine wins over `% !TEX program = pdflatex`, so no comment needs editing.
- An agent's build that fails this way shows the same buttons in the window; they act on the profile the build used.

### 3.4 Explanations (FR-D6)

Each problem that matches a catalogue entry shows one or two plain sentences under its message, in the muted text style, saying what it means and what usually fixes it. The raw message stays as the row's title and the raw excerpt stays behind its toggle. Unmatched problems look as today.

The 20 entries (Claude's call, from common experience; the user may swap entries at review):

| # | Matches (TeX's message) |
|---|---|
| 1 | `Undefined control sequence` |
| 2 | `Missing $ inserted` |
| 3 | `Missing } inserted`, `Extra }, or forgotten $`, `Too many }'s` |
| 4 | `Extra alignment tab has been changed to \cr` |
| 5 | `Misplaced alignment tab character &` |
| 6 | `File '….sty' / '….cls' not found` (missing package; the Install action stays) |
| 7 | `File '…' not found`, `I can't find file` (missing project file or image) |
| 8 | `Environment … undefined` |
| 9 | `\begin{…} on input line … ended by \end{…}` |
| 10 | `There's no line here to end` |
| 11 | `Missing \begin{document}` |
| 12 | `Option clash for package …` |
| 13 | `Missing number, treated as zero` |
| 14 | `Illegal unit of measure` |
| 15 | `Paragraph ended before … was complete`, `Runaway argument?` |
| 16 | `Command … already defined` |
| 17 | `Can be used only in preamble` |
| 18 | `Not in outer par mode`, `Float(s) lost` |
| 19 | `Unicode character … not set up for use with LaTeX` |
| 20 | `fontspec`/`unicode-math` requires XeTeX or LuaTeX (section 3.3) |

`missing_end_document` already has a plain message and is left as it is. Undefined references and citations (warnings) already read plainly; not in the 20.

### 3.5 Unused files in the tree (decided with the user)

- "Used" is the union of each profile's latest successful build of each main file (a Handout profile may use files the Final one doesn't; Claude's call).
- A project file that **no main file used** in its last successful build is shown with a small "unused" mark and dimmed name; its tooltip says "No main file uses this file (last builds: thesis.tex 14:02, slides.tex 13:40)". A folder whose files are all unused carries the mark too.
- A main file never built successfully falls back to the static `\input`/`\include`/`\includegraphics`/`\bibliography` scan; marks that rely on it say "estimated: slides.tex has not been built yet".
- Main files themselves, generated files (already dimmed), and dot-files are never marked. Everything else in the project can be (`.tex`, `.sty`, `.cls`, `.bib`, images, `notes.txt`).
- A tree filter **Hide unused** (in the tree's header menu) hides marked files.
- No mark at all when the project has no main file.
- Nothing is ever deleted or moved for the user.

## 4. Approaches

**Data model (chosen by the user, 2026-12-19): the spec's.** New `build_profiles` table; `root_files` keeps its rows and gains the last-used profile; `builds` gains `root_id`, `profile_id`, `profile_snapshot` and `job_name`; a `build_inputs` table holds each build's used project files. Rejected: profiles as JSON in the `settings` table (no foreign key to the main file, renames and relinks patch JSON by hand, against spec F.1); profiles in a file in the project (the app would write into LaTeX folders, and the file would itself clutter the tidy-before-sharing view).

**Profiles attach to main files (user).** Rejected: project-wide profiles combined with any main file (allows pairs that make no sense).

**PDF on switch: clear the pane (user).** Rejected: keeping one preview per main file and profile (more disk, more trimming rules), and leaving the old document's PDF showing (misleading).

**fontspec: switch the profile with an Undo notice (user).** Rejected: build once without saving (the next Compile fails again), and asking in a dialog first (an extra click for the only sensible answer).

**Shell escape through trust, not arguments (Claude's call, accepted by the user).** One switch per project keeps the Restricted guarantees and the agent's Restricted builds intact.

**Explanations matched in the backend, at read time (Claude's call).** A catalogue in the backend (pattern, id, text) is applied when problems are served, so improving the wording or adding an entry also explains old builds, and the stored problems are unchanged. Rejected: matching in the frontend (a second copy of the patterns next to the parser that knows the message shapes); storing the explanation with each problem (frozen text).

**Dependencies stored per build in the database (Claude's call).** The `.fls` is read once when the build finishes and the project-relative inputs are saved, because the `.fls` disappears on an engine change, Clean build files and the 30-day trim. Rejected: reading the `.fls` on demand.

## 5. How it is built

### 5.1 Database (migration `0004`)

`build_profiles`:

| Column | Notes |
|---|---|
| `id` | TEXT PK, UUID |
| `root_id` | TEXT FK `root_files(id)` `ON DELETE CASCADE` |
| `name` | TEXT, 1 to 40 characters, unique per `root_id` (case-insensitive) |
| `engine` | `auto`, `pdflatex`, `xelatex`, `lualatex` |
| `bib_mode` | `auto`, `bibtex`, `biber`, `none` |
| `extra_args` | JSON array of strings, validated on write and on read (section 5.4) |
| `job_name` | TEXT NULL (NULL = the main file's stem) |
| `timeout_s`, `memory_mb` | INTEGER NULL = inherit; same bounds as the settings |
| `created_at` | TEXT |

The spec's `project_id` column on profiles is replaced by `root_id` (profiles belong to a main file; the project follows from it). `root_files.profile_id` (unused today) becomes the main file's last-used profile, FK `ON DELETE SET NULL`. `builds` gains `root_id` (FK `ON DELETE SET NULL`), `profile_id` (FK `ON DELETE SET NULL`), `profile_snapshot` (JSON of the resolved values the build used: engine as built, bib mode, extra args, job name, timeout, memory, profile name) and `job_name` (TEXT NOT NULL, back-filled with the root's stem). `build_inputs`: `build_id` (FK `ON DELETE CASCADE`), `rel_path`; primary key both.

`root_files` rows are exactly the main files. Today registration and relink insert an `auto` row for every detected candidate; 2c inserts a row only for the chosen root (`choose_root`'s single answer, or the user's pick when several prompt) and for any file the user chooses or builds. The migration keeps rows that are the project's default root, are `manual`, or whose `rel_path` matches a stored build's `root`; it deletes the other `auto` rows (they hold nothing). It then creates a Default profile for every kept row, sets it as last used, and fixes its engine from the project's `compile.default_engine` override where one exists (section 3.1).

**Main-file rows follow renames (Claude's call, a gap today).** Renaming a file or folder in the app updates the matching `root_files.rel_path` values (today the main file is left pointing at the old name). A main file renamed or deleted outside the app keeps its row and profiles; the menu shows it as missing with Remove. **Relink keeps rows whose file still exists (Claude's call, a change):** today `relink_project` deletes every `auto` row and recreates them with new ids, which would lose every profile and selection on a moved project. 2c keeps any row (auto or manual) whose file exists in the new folder, with its id and profiles, and removes only rows whose file is gone.

**Agent builds (Claude's call).** The agent's `compile` builds the selected pair at Restricted trust, as today. If that profile's extra arguments include one outside the Restricted allow list (allowed because the project is Trusted), the agent's build drops those arguments, and its reply says which were dropped and why; the profile is unchanged. The agent's wait limit uses the profile's resolved timeout, not `compile.timeout_s` (`routes_agent.py`).

**Pruning keeps dependency data (Claude's call).** `prune_builds` keeps the newest 50 builds per project, as today, plus each profile's latest successful build, so the unused-file view never falls back to "estimated" for a main file that was built.

### 5.2 API

- `GET /projects/{id}` adds `roots: [{id, rel_path, detected, missing, profile_id, profiles: [{id, name, engine, bib_mode, extra_args, job_name, timeout_s, memory_mb, resolved_engine}]}]` and `selected: {root_id, profile_id}` (the default root and its last profile). `resolved_engine` applies Automatic.
- `POST /projects/{id}/roots` `{rel_path}` adds a main file (manual) with a Default profile; `DELETE /projects/{id}/roots/{root_id}` removes it with its profiles (allowed for the last one: a project may have no main file, as today).
- `POST /roots/{root_id}/profiles`, `PATCH /profiles/{id}`, `DELETE /profiles/{id}` (refused for a main file's last profile), `POST /profiles/{id}/duplicate`.
- `PATCH /projects/{id}` keeps `default_root` and adds `selected_profile_id`; selecting a profile sets the default root to its main file and the main file's last profile to it.
- `POST /projects/{id}/builds` gains `profile_id`. Precedence: `profile_id` given → that profile and its main file (a `root` that disagrees is refused); else `root` given → that main file's last profile (a root not yet a main file is added as one, with a Default profile, and built with it); else the selected pair. `engine` in the body still overrides for that build only (tests use it; the agent bridge passes neither root nor engine, so it builds the selected pair).
- `GET /projects/{id}/builds` and `GET /builds/{id}` add `root_id`, `profile_id`, `profile_name`, `job_name`.
- `GET /builds/{id}/problems` adds `explanation: {id, text} | null` and `actions` for the fontspec and shell-escape cases (`{kind: "use_engine", engine}`, `{kind: "allow_shell"}`).
- `GET /projects/{id}/analysis/dependencies` (spec F.2) returns `{unused: [rel_path], estimated_for: [root rel_path], last_builds: [{root, profile_name, finished_at}]}`.
- Events: `projects.changed` (existing) is published after profile and main-file changes, so other windows update their menus.

### 5.3 Builds

- `BuildManager.request_build` resolves the profile as above and stores `root_id`, `profile_id`, `profile_snapshot`, `job_name`. `_prepare` reads the snapshot, not the live profile, so editing a profile while a build is queued changes nothing for that build.
- **Output folder per profile:** `output_dir_for` gains the profile: `<slug>/<root folder parts>/<profile folder>/`, where the profile folder is `_p-<first 8 hex of profile id>` (Claude's call: id-based so renaming a profile keeps its build files; the `_p-` prefix cannot clash with a TeX `\include` subfolder because the root's own folder parts come first and include folders appear below the profile folder). `prepare_output`'s ownership marker and per-job engine record work unchanged inside that folder. Clean build files and the size/age trim cover the new level.
- **Job name:** `build_command` takes `job_name` and passes `-jobname=<name>` to latexmk; `CompileCommand.job_name` and every place that derives `<stem>.log`, `.pdf`, `.fls`, `.synctex.gz` from `PurePosixPath(root).stem` (`routes_builds.py`, `manager.py`, SyncTeX loading) uses the build's `job_name` instead.
- **Bibliography mode:** `auto` is today's behaviour; `bibtex`, `biber` and `none` are set through latexmk options or `-e` code (`$bibtex_use`, latexmk's `-bibtex`/`-bibtex-`); the exact switches are the builder's, each proved by a fixture test per engine [T], and the existing bibliography pre-flight follows the mode (`none` skips it).
- **Timeout and memory** from the snapshot, falling back to settings.
- **Dependencies:** after a successful build, read `<job>.fls` (`INPUT` lines), map each path to a project-relative path with the same rules as `project_relative_file` and the SyncTeX mapping (through the build link, 8.3 names, absolute paths inside the project), keep only those inside the project, and write them to `build_inputs`. An unreadable `.fls` leaves the build's inputs empty and the dependency answer treats that main file as not built (estimated).

### 5.4 Extra arguments (Claude's call)

Arguments are inserted into the engine's command string (before `%O %S`), never into latexmk's argument list, so no latexmk option (`-e`, `-r`, `-pdflatex=`) can be given. Each argument must match `^--?[A-Za-z][A-Za-z0-9-]*(=[A-Za-z0-9._,:+-]*)?$` (no spaces, quotes, slashes, `$`, `%`, `&`, `|`), and at most 16 arguments.

- Refused at every trust level, with a reason: shell flags (`-shell-escape`, `-enable-write18`, `-disable-write18`, `-restrict-write18`, `-no-shell-escape`, `-shell-restricted`), `-output-directory`, `-aux-directory`, `-jobname` (use the field), `-interaction`, `-synctex`, `-enable-installer`, `-include-directory`, `-ini`, `-fmt`, `-cnf-line`, `-recorder` and anything the app already passes.
- Restricted projects accept only an allow list of engine options with no file or system effect, starting from `-halt-on-error`, `-8bit` and `-src-specials`. Not on it: `-draftmode` (no PDF) and `-translate-file` (reads a file). Trusted projects accept anything that passes the pattern and the refused list. The builder fixes the exact allow list, with a test per refused and accepted option, and records it in the ledger.
- Validation runs when a profile is saved (error under the field) and again when a build starts (a stored value made invalid by a trust change stops the build with `profile_args_refused`, naming the argument).

### 5.5 Problems and explanations

- `studio/diagnostics/explain.py`: the catalogue (id, matcher on category and message, text). Matchers use the messages the log parser produces, for pdfLaTeX, XeLaTeX and LuaLaTeX (LuaLaTeX wraps differently; the parser already rejoins lines).
- **fontspec:** the parser classifies fontspec's and unicode-math's engine error as category `engine_unsupported` with `detail: {package}`; when the build's engine is pdfLaTeX, the served problem carries `actions: [{use_engine: xelatex}, {use_engine: lualatex}]`. The fatal-error duplicate row is dropped as for other errors.
- **Wording rules:** our own words, written from what the error means, not from any other tool's text; second person, present tense, no jargon beyond the command named in the message; one or two sentences; what it means, then what usually fixes it. Each text is reviewed against the anti-goal at plan review (the user reads all 20).
- The frontend's Problems panel shows `explanation.text` under the message and renders `actions` as buttons (fontspec: patch the profile, compile, show the Undo notice; shell: open the trust dialog).

### 5.6 Frontend

- Top bar: the split Main file › Profile control replaces the Main file and Engine menus (Picker-based menu, the existing layout rules; below about 1180 px it shortens to the profile name with the main file in the tooltip, per the Plan 6b layout rules).
- `useEngine` becomes the selected profile's resolved engine; the Settings Compile section keeps `compile.default_engine` labelled "Engine for Automatic profiles".
- Profiles dialog as in 3.1, with the argument validation message from the backend.
- Build store: `lastGood` is per (root, profile); the PDF pane, Problems and log show the selected pair's builds only, with the "Compile … to see it" empty state.
- File tree: the unused mark, tooltip and Hide unused filter, refreshed on `build.finished` and on tree changes.

## 6. Checks

- **Migration:** a copy of a database from 0.2.0 with two projects (one with a project engine override, one without) migrates; every main file has a Default profile with the right engine; builds back-filled with `job_name`.
- **Switching without stale state** (marker `tex`): one fixture main file with profiles A (pdfLaTeX, BibTeX) and B (XeLaTeX, Biber): build A, B, A, B; each build's log shows the expected engine and bibliography tool, no warning from leftover aux, and the PDF of each differs as expected. Two main files in one folder, and two with the same name in different folders, build independently.
- **Job name:** the beamer handout fixture (`\jobname` test in the source) builds `handout.pdf` with the handout layout; log, problems, SyncTeX jumps and Save PDF work for that build.
- **Bibliography modes:** each mode with each engine on a fixture with a `.bib` [T].
- **Arguments:** every refused option is refused at save and at build; Restricted accepts only its list; no argument can reach latexmk's own options (a test that `-e` and `-pdflatex=` are refused and that the built command line holds the extra arguments only inside the engine's command string).
- **fontspec:** pdfLaTeX fixtures using `fontspec` and `unicode-math` give `engine_unsupported` with the actions on all of them; the action switches the profile and the next build succeeds with XeLaTeX and with LuaLaTeX; Undo restores the previous value, including Automatic. Magic comment fixtures (FR-C11): `% !TEX program = xelatex` with an Automatic profile builds with XeLaTeX; a fixed profile engine wins over the comment; `% !TEX root` still selects the root.
- **Explanations:** for each catalogue entry a fixture `.tex` that triggers it, built with pdfLaTeX (and XeLaTeX and LuaLaTeX where the message differs), gets that explanation and no other; a set of real logs from the existing parser fixtures gets no false match.
- **Dependencies:** a fixture project with two main files, a shared chapter, a figure only one uses, an unused figure, an unused `.bib` and a `notes.txt`: the unused list is exactly the unused files; a computed `\input{\chapterdir/x}` is caught from the `.fls` but not the static scan; after Clean build files the marks remain; a never-built main file makes the marks "estimated".
- **Renames:** renaming a main file or its folder in the app keeps its profiles and selection.
- **Frontend unit tests:** the menu (select, remembered profile), the dialog's validation messages, the empty PDF state on switch, explanation and action rendering, the Undo notice, the unused marks and filter.
- **Browser journey J8** (real Edge): add a second main file, switch between two profiles and see the PDF pane clear and refill; trigger the fontspec error and use the button; see an unused file marked. The Plan 6b layout checks pass with the new control at 1024x768 and 1366x768.
- Release check (`scripts/release_check.py`) before the release.

## 7. Left to the builder

- Module and function names; the exact latexmk switches for bibliography modes (proved by tests); the exact Restricted allow list within section 5.4's rules; how the menu and the tree mark are drawn within the existing design tokens.
- The wording of the 20 explanations, under section 5.5's rules, for the user's review.

## 8. Constraints

- Tests use throwaway fixture projects, never the user's LaTeX folders. Builds use the installer-off rules; nothing is installed into MiKTeX, and MiKTeX settings are never changed.
- Compiles are never run from Git Bash; Python tests run from PowerShell.
- No filesystem path beyond project-relative paths and file names reaches the browser.
- Committed files contain no Windows user name or real user path.
- Each stage needs the user's go-ahead; commits and merges only when the user says so.
