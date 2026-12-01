# Plan 5c: Wrappers, Branding and Publishing — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A stranger can `pipx install mylatex`, see the MyLaTeX banner, and connect Claude Code, Gemini CLI or Codex to it; the public repository is ready for the user to push.

**Architecture:** One pixel-font source (`studio/brand.py`) feeds the terminal banner, the favicon and the README/preview images. Agent wrappers are static files at the repository root (Claude Code plugin + marketplace, Gemini extension, MCP Registry `server.json`) sharing one instruction text. A snapshot script copies the tracked tree into a fresh folder, scans it for personal details and makes the first commit there; the user pushes and publishes.

**Tech Stack:** Python 3.14 (argparse, ANSI escapes), React/Vite static assets, GitHub Actions with PyPI trusted publishing, Microsoft Edge headless for PNG rendering.

**Spec:** `docs/superpowers/specs/2026-11-30-publishing-design.md` (approved 2026-11-30) and Part C of `docs/superpowers/specs/2026-11-28-agent-integration-design.md`.

## Global Constraints

- Public identity: GitHub `falahi1`, repository `https://github.com/falahi1/mylatex`; credit "Fazley Alahi (falahi1)"; licence line `Copyright (c) 2026 Fazley Alahi`; no email anywhere in the public tree (package metadata gives the name only).
- Brand colours: orange `#D97757` (backslash and "My"), white `#F0F2F5` ("LaTeX" on dark), `#1F2328` ("LaTeX" on light), shadow `#2A3140` on dark / `#E4E1DA` on light. No gradient.
- Glyphs: the 5×9 bitmaps below (rows top to bottom; capitals rows 0–6, lowercase x-height rows 2–6, y's tail rows 7–8), drawn bold by scaling ×2 and filling each pixel's 3×3 block, shadow offset (2, 2):
  `\` 10000,10000,01000,00100,00010,00001,00001 (top 0) · `M` 10001,11011,10101,10101,10001,10001,10001 (top 0) · `y` 10001,10001,10001,01111,00001,10001,01110 (top 2) · `L` 10000×6,11111 (top 0) · `a` 01110,00001,01111,10001,01111 (top 2) · `T` 11111,00100×6 (top 0) · `e` 01110,10001,11111,10000,01110 (top 2) · `X` 10001,10001,01010,00100,01010,10001,10001 (top 0). Gaps after each glyph (bold pixels): 5,3,3,3,3,3,3,0.
- MCP server entry everywhere: command `mylatex`, args `["mcp"]`. Server and plugin name `mylatex`; Claude marketplace name `mylatex-marketplace`; MCP Registry name `io.github.falahi1/mylatex`.
- One version (`0.1.0`) in pyproject, plugin.json, gemini-extension.json and server.json; a test keeps them equal.
- `mylatex mcp` never writes to stdout except MCP traffic: no banner there.
- Accounts, pushes, PyPI uploads, directory submissions and posts are the user's actions. Tasks prepare and check; nothing is pushed or published by an agent.
- Project rules: no MiKTeX installs or setting changes; real builds and pytest from PowerShell only; tests never touch the user's own folders.

## Review Focus

1. A terminal narrower than the banner, output redirected to a file, or `NO_COLOR` set: no broken wrapping and no escape codes in files (Task 1 tests `test_banner_falls_back_when_narrow`, `test_no_escape_codes_when_not_a_tty_or_no_color`).
2. `mylatex mcp` stdout stays pure MCP (Task 1 test `test_mcp_prints_no_banner`).
3. The four version strings drifting apart on a release (Task 3 test `test_versions_agree`).
4. A personal detail (email, user path, old handle, private folder names) reaching the public snapshot (Task 5 scan with its own tests).
5. The plugin's MCP server starting in the wrong folder: the bridge picks the project from its working folder, so Claude Code must start it in the session's folder (Task 6 manual check; fall back documented if not).

---

### Task 1: Brand source, terminal banner and favicon

**Files:**
- Create: `backend/studio/brand.py`, `frontend/public/favicon.svg`, `scripts/make_brand.py`, `assets/banner-dark.svg`, `assets/banner-light.svg`
- Modify: `backend/studio/cli.py` (`main`, before opening the window), `frontend/index.html` (favicon link)
- Test: `tests/backend/test_brand.py`, `tests/backend/test_cli.py`

**Interfaces:**
- Produces: `bold_grid() -> list[list[int]]` (−1 empty, else glyph index; includes shadow space); `banner_lines(color: bool) -> list[str]` (half-block rendering, two pixel rows per text line, `▀ ▄ █`, 24-bit ANSI colours when `color`); `banner_width() -> int`; `print_banner(stream, version: str) -> None` (chooses full banner, one-line `MyLaTeX <version>`, or plain text); `svg(theme: Literal["dark","light"], with_background: bool) -> str`; `icon_svg() -> str` (the backslash only, orange on `#0D1117`, rounded square).

- [ ] **Step 1: Write the failing tests.** `test_glyph_grid_matches_constraints` (grid height 21, width `banner_width()`, the y's tail present in rows 14–18 only for glyph 2); `test_banner_lines_use_half_blocks` (every line ≤ `banner_width()` chars once ANSI is stripped, only ` ▀▄█` characters); `test_banner_falls_back_when_narrow` (a fake stream with `isatty()` true and a terminal width of 80 prints exactly one line `MyLaTeX 0.1.0`); `test_no_escape_codes_when_not_a_tty_or_no_color` (non-tty stream, and `NO_COLOR=1`, give no `\x1b`); `test_svg_colours` (dark SVG contains `#D97757` and `#F0F2F5`, light contains `#1F2328`, neither contains `gradient`); in `test_cli.py`, `test_open_prints_banner_to_a_terminal` and `test_mcp_prints_no_banner` (patch `mcp_bridge.main`; captured stdout is empty).
- [ ] **Step 2: Run** `.\.venv\Scripts\python -m pytest -q tests/backend/test_brand.py tests/backend/test_cli.py` (PowerShell). Expected: fail.
- [ ] **Step 3: Implement.** `print_banner` uses `shutil.get_terminal_size().columns`; on Windows enable virtual-terminal processing on the console handle (ctypes `SetConsoleMode` with `0x0004`) before writing colours and fall back to plain text if that fails. `cli.main` calls it for the folder-opening path only (not `--version`, not `mcp`). `scripts/make_brand.py` writes `frontend/public/favicon.svg` (from `icon_svg()`), both `assets/banner-*.svg`, and `assets/social-preview.png` (1280 × 640: the dark banner centred on `#0D1117` with the line "Edit LaTeX with your AI agent, on your own computer" below), rendered by Microsoft Edge headless (`msedge --headless --screenshot=<png> --window-size=1280,640 <html>`; skip with a message if Edge isn't found); `index.html` gets `<link rel="icon" type="image/svg+xml" href="/favicon.svg" />`.
- [ ] **Step 4: Run** the tests; then run `scripts/make_brand.py`, `npx vitest run` and `npx tsc --noEmit` in `frontend`. Expected: pass; the favicon file exists.
- [ ] **Step 5: Commit** `feat: MyLaTeX banner and icon`.

### Task 2: Licence, package metadata and README

**Files:**
- Create: `LICENSE`, `README.md`
- Modify: `pyproject.toml` (`[project]`), `.gitignore` (drop the line for a private test folder), `docs/LICENCES.md` (MyLaTeX itself MIT)
- Test: `tests/backend/test_packaging.py` (exists from Plan 5a; extend)

**Interfaces:**
- Produces: README sections, in order: banner image (`assets/banner-dark.svg`), one-paragraph pitch, demo GIF placeholder (`assets/demo.gif`, added later), Install (MiKTeX with "install missing packages" set to Never or Ask, `pipx install mylatex`), First run (`cd` + `mylatex`), Connect your agent (Claude Code, Gemini CLI, Codex, other MCP apps), What agents can and can't do, Where your PDFs go, Troubleshooting, How this was built, Licence. A line `<!-- mcp-name: io.github.falahi1/mylatex -->` on its own line near the top.

- [ ] **Step 1: Write the failing tests:** `test_licence_is_mit_with_credit` (LICENSE starts `MIT License` and contains `Copyright (c) 2026 Fazley Alahi`); `test_package_metadata` (pyproject has `readme = "README.md"`, `authors = [{ name = "Fazley Alahi" }]`, `[project.urls]` Homepage/Issues on `github.com/falahi1/mylatex`, classifiers include `Operating System :: Microsoft :: Windows` and no `License ::` classifier, since `license = "MIT"` already states it (PEP 639)); `test_readme_carries_registry_line` (exact `mcp-name` line, alone on its line); `test_no_email_in_metadata` (no `@` in pyproject `authors`, README or LICENSE).
- [ ] **Step 2: Run** them. Expected: fail.
- [ ] **Step 3: Write** LICENSE (standard MIT text), README (plain sentences, no personal paths; connection commands exactly as in Task 3's files; "How this was built": designed and directed by Fazley Alahi (falahi1), built with Claude Code through written designs, plans and reviews, with `docs/superpowers/` as the record), and the metadata.
- [ ] **Step 4: Run** the tests and `python scripts/build_package.py`; check the wheel's `METADATA` holds the README and the author name. Expected: pass.
- [ ] **Step 5: Commit** `docs: MIT licence, README and package metadata`.

### Task 3: Agent wrappers

**Files:**
- Create: `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.mcp.json`, `skills/mylatex/SKILL.md`, `gemini-extension.json`, `GEMINI.md`, `server.json`, `docs/agents.md` (Codex, AGENTS.md snippet, local models)
- Test: `tests/backend/test_wrappers.py`

**Interfaces:**
- Consumes: README connection section (Task 2) links to `docs/agents.md`.
- Produces (exact keys from current docs, read 2026-11-30):
  - `plugin.json`: `name` `mylatex`, `version`, `description`, `author` `{ "name": "Fazley Alahi" }`, `homepage`, `repository`, `license` `MIT`, `keywords`.
  - `marketplace.json`: `name` `mylatex-marketplace`, `owner` `{ "name": "Fazley Alahi" }`, `plugins` `[{ "name": "mylatex", "source": "./", "description": … }]`.
  - `.mcp.json`: `{ "mcpServers": { "mylatex": { "command": "mylatex", "args": ["mcp"] } } }`.
  - `SKILL.md`: frontmatter `description` only (when to use: LaTeX work in a folder opened with MyLaTeX); body = the shared instruction text: the loop (read → propose an edit with a reason → compile → read problems), the rules (small edits, no whole-file rewrites, never touch MiKTeX or its settings, the user keeps or undoes each change), and what to say if `mylatex` is missing (`pipx install mylatex`, MiKTeX with installs set to Never or Ask).
  - `GEMINI.md`: the same body text; `gemini-extension.json`: `name`, `version`, `description`, `mcpServers` as above, `contextFileName` `GEMINI.md`.
  - `server.json`: `$schema` `https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json`, `name` `io.github.falahi1/mylatex`, `description` (< 100 characters), `repository` `{ "url": "https://github.com/falahi1/mylatex", "source": "github" }`, `version`, `packages` `[{ "registryType": "pypi", "identifier": "mylatex", "version", "transport": { "type": "stdio" } }]`.
  - `docs/agents.md`: Claude Code (`/plugin marketplace add falahi1/mylatex`, `/plugin install mylatex@mylatex-marketplace`), Gemini (`gemini extensions install https://github.com/falahi1/mylatex`), Codex (`codex mcp add mylatex -- mylatex mcp`, or the `[mcp_servers.mylatex]` table with `command`/`args`; an AGENTS.md snippet with the shared text), other MCP apps (command + args, run in the project folder).

- [ ] **Step 1: Write the failing tests:** `test_versions_agree` (pyproject, plugin.json, gemini-extension.json, server.json and both `packages[0].version`); `test_one_instruction_text` (SKILL.md body after the frontmatter equals GEMINI.md, normalised newlines); `test_mcp_entries_agree` (.mcp.json and gemini-extension.json `mcpServers.mylatex` equal `{"command": "mylatex", "args": ["mcp"]}`); `test_marketplace_points_at_plugin` (entry name equals plugin.json name, source `./`); `test_registry_name_matches_readme` (server.json name equals the README `mcp-name`); `test_server_description_short` (< 100 characters).
- [ ] **Step 2: Run** them. Expected: fail.
- [ ] **Step 3: Write** the files.
- [ ] **Step 4: Run** the tests, then `claude plugin validate --strict .` from the repository root (PowerShell). Expected: tests pass; the validator reports no errors (paste its output in the report).
- [ ] **Step 5: Commit** `feat: Claude Code plugin, Gemini extension, Codex and registry files`.

### Task 4: Release workflow

**Files:**
- Create: `.github/workflows/release.yml`, `docs/releasing.md`
- Test: `tests/backend/test_wrappers.py` (add one test)

- [ ] **Step 1: Write the failing test** `test_release_workflow_uses_trusted_publishing`: the workflow triggers on `release: published`, has job-level `permissions: id-token: write`, `environment: pypi`, sets up Node and Python, runs `python scripts/build_package.py`, then `pypa/gh-action-pypi-publish@release/v1` with `packages-dir: dist/`; no `password` or token secret.
- [ ] **Step 2: Run** it. Expected: fail.
- [ ] **Step 3: Write** the workflow (ubuntu runner; Node LTS for the interface build) and `docs/releasing.md`: the user's one-time steps (PyPI account with 2FA; a pending publisher for project `mylatex`, owner `falahi1`, repository `mylatex`, workflow `release.yml`, environment `pypi`; a GitHub environment `pypi`), the per-release steps (bump the four versions, tag, publish a GitHub release), then `mcp-publisher login github` and `mcp-publisher publish` for the registry, and the Anthropic directory submission at claude.ai/directory/manage after `claude plugin validate --strict .`.
- [ ] **Step 4: Run** the test. Expected: pass.
- [ ] **Step 5: Commit** `ci: release workflow with PyPI trusted publishing`.

### Task 5: Public snapshot

**Files:**
- Create: `scripts/make_public_snapshot.py`
- Test: `tests/backend/test_public_snapshot.py`

**Interfaces:**
- Produces: `scan(root: Path, allowed: dict[str, set[str]]) -> list[tuple[str, int, str]]` (file, line, matched term) and `main(target: Path) -> int`, which exports the tracked tree at `HEAD` with `git archive` into an empty `target`, runs `scan`, stops with the list if anything is found, otherwise `git init`, sets the repository-local `user.name` `Fazley Alahi` and `user.email` to the GitHub no-reply address (`<id>+falahi1@users.noreply.github.com`, id passed with `--github-id`), and makes one commit `Initial public release` with the attribution trailer. It never pushes.
- Terms scanned (case-insensitive): the user's email and its local part, `C:\Users\` and `C:/Users/` followed by anything but `<you>`/`someone`/`%USERPROFILE%`, and the private terms listed one per line in `scripts/snapshot-private-terms.txt`: a git-ignored file the controller writes locally (old handle, private test-folder names, local folder layout), so the terms never enter the public tree. The email is read from the private repository's git config at run time. The name "Fazley Alahi" and `falahi1` are allowed only in LICENSE, README.md, pyproject.toml, `.claude-plugin/*.json`, `docs/**` and `tests/**`. Tests use made-up terms.

- [ ] **Step 1: Write the failing tests** (in `tmp_path` trees): each banned term is reported with file and line; the name outside allowed files is reported; a clean tree gives `[]`; `main` refuses a non-empty target; `main` never calls `git push` (patch `subprocess.run` and assert).
- [ ] **Step 2: Run** them. Expected: fail.
- [ ] **Step 3: Implement**; the email to scan for is read from the private repository's git config at run time, never written into the script.
- [ ] **Step 4: Run** the tests, then run the script from PowerShell into a new folder `mylatex-public` beside the private repository (path given on the command line; the folder must not exist). Expected: scan clean, one local commit, `git log` shows the no-reply address.
- [ ] **Step 5: Commit** `chore: public snapshot script`.

### Task 6: Manual run with the user (controller)

- [ ] Build the wheel; `pipx install --force <wheel>`; in a throwaway sample project (never the user's documents) run `mylatex`: banner in Windows Terminal, one-line title in a narrow window, the icon in the window and tab.
- [ ] Claude Code: `/plugin marketplace add <snapshot folder>`, `/plugin install mylatex@mylatex-marketplace`, restart; confirm the server starts in the session's folder (Review Focus 5) and the skill loads; ask for a small edit and see the change bar. If the server starts elsewhere, document `cd` into the project before starting Claude Code and record it.
- [ ] Gemini CLI and Codex, if the user has them installed: install from the snapshot folder and connect once.
- [ ] The user records the demo GIF on the sample project; it goes in as `assets/demo.gif` (snapshot regenerated).
- [ ] Drafts of the launch posts (r/LaTeX, r/ClaudeAI, Show HN) in `docs/launch-posts.md` in the private repository only, for the user to edit and post.
- [ ] Hand over: the user creates `falahi1/mylatex`, pushes the snapshot, sets up PyPI trusted publishing and publishes the first release, following `docs/releasing.md`.
