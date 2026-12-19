# Phase 2: How it is split (design)

Date: 2026-12-18. Status: awaiting the user's approval.

## Intent

Phase 1 (Plans 1 to 7) is done and 0.1.5 is released. Phase 2, the full LaTeX workflow, is too large for one plan (size L in the main spec's roadmap). It is split into sub-plans so that each one is designed, built, released and used before the next, the way Plan 6 was split into 6a, 6b and 6c.

## Scope

The Phase 2 table in `2026-11-01-local-latex-studio-design.md` (roadmap, "Phase 2: Full LaTeX workflow"), minus what Stage 1 already did (project rename and duplicate, history browse and restore, `% !TEX` comments), plus the two items the user parked for Phase 2 on 2026-12-14 (Plan 7 design, sections 11 and 12).

Not in Phase 2: everything in Phase 3 and later except PDF search, which the user moved in.

## Approaches considered

- **By area of the app (chosen by the user, 2026-12-18).** Each sub-plan touches one part of the code, is released alone, and the riskiest part goes last.
- Backend first, then the interface, as in Plans 3 and 4. Rejected: nothing usable until the end, and backend work designed before the user sees any of it.
- Quickest wins first. Rejected: the biggest daily gain (SyncTeX) comes late, and small plans mix unrelated code.

## The sub-plans, in order

| Sub-plan | Contents | Why together |
|---|---|---|
| **2a Source and PDF** | SyncTeX both ways (FR-V4); PDF search (Plan 7 design section 12) | Both build on the PDF pane and Plan 7's text layer |
| **2b Never lose work** | Autosave and auto-compile (FR-S2, FR-C9); typing kept when another window removes the project (Plan 7 design section 11); History diff (FR-H2) | All go through saving and drafts; auto-compile must never build a half-saved state |
| **2c Builds and errors** | Several roots and named profiles (FR-C8); the `fontspec` engine suggestion (FR-C11); plain-language explanations for the top 20 errors (FR-D6); dependency view against `.fls` (FR-F4) | All in build and diagnostics code; profiles are the one change to stored data |
| **2d Files** | ZIP import with the malicious-ZIP corpus (FR-P7, spec C.6); move, drag and drop, multi-select in the tree (FR-F3) | The file tree and file safety |
| **2e Editor language** | Folding and snippets (FR-E4); autocomplete of commands, environments, labels, citations and file paths (FR-E5) | Riskiest; needs the user's licence decision first |

2a goes first because it is the biggest gain in daily writing. 2b to 2d may be reordered by the user when each is started. 2e goes last.

**Order as of 2026-12-19 (user's decision, after 2a was released as 0.2.0):** 2c, then 2d, then 2e. 2b is not done and is set aside: drafts already keep typing safe, and Compile saves every open file first, so autosave and auto-compile matter less than first thought. At the end of Phase 2 the user decides whether to do 2b at all. Until then the Plan 7 section 11 gap stays open (up to about 5 s of typing lost when another window removes the project), and History has no diff.

## What the code already gives each sub-plan

- 2a: every build already passes `-synctex=1` and keeps `<job>.synctex.gz` beside the PDF in the build folder (`build/command.py`, `build/outputs.py`); `synctex` is a known MiKTeX tool (`tex/env.py`). No change to how builds run is needed.
- 2b: `editor.autosave` and `compile.auto_compile` exist as per-project settings (`projects/settings.py`) and are shown as "Not available yet". Orphan drafts and the Unsaved work screen already exist for section 11's design.
- 2c: `.fls` is kept beside the PDF. Profiles are new: the main spec says build records gain `root_id` and `profile_snapshot`, and `POST /projects/{id}/builds` gains `profile_id` (spec F.1, F.2).
- 2d: the main spec reserves `POST /projects/import-zip` and gives the ZIP rules (C.6): reject absolute paths, `..`, reserved names, symlinks and encrypted entries; limit total size, file count and compression ratio; extract to a new empty folder, opened as Restricted (journey J5).
- 2e: the editor uses the MIT `stex` legacy mode (`frontend/src/screens/editor/latex.ts`).

## Decisions left open

- **2e, for the user before 2e is designed:** the grammar (Overleaf's `codemirror-lang-latex`, AGPL-3.0, kept behind the `LanguagePack` boundary, or a permissive grammar written for the app) and where command completion data comes from (unresolved item U2: LaTeX Workshop's data derives from GPL TeXstudio files). Both bear on the plan to open-source a permissive core.
- Each sub-plan's own design settles its details, through the usual flow: design, the user's approval, plan, the user's go-ahead, subagent-driven build in a worktree, ledger, release check, release.

## Constraints (unchanged working agreements)

- Each plan's implementation needs the user's explicit go-ahead; commits and merges only when the user says so.
- Tests and tools never touch the user's LaTeX folders; installing into MiKTeX needs the user's approval.
- Each sub-plan ends with `scripts/release_check.py` passing before a release.
