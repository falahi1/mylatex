# Plan 5b: Agent Bridge and Review in the Editor — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** AI agents (Claude Code, Codex, Gemini CLI, MCP-capable local-model apps) connect through `mylatex mcp`, read the live project, propose edits that show in the editor as marked blocks with Keep/Undo and in a Changes tab, and compile (always Restricted).

**Architecture:** A stdio MCP server (`mylatex mcp`, MCP Python SDK) is a thin client of new agent routes under `/api/v1/agent`, authenticated by an agent token from the app-data folder. The backend owns agent sessions and pending-change records (a new table). Edits to files open in a window are applied by that window through a request/answer exchange (backend event → window → HTTP answer); edits to files not open are applied by the backend on disk with the previous text in History.

**Tech Stack:** Python 3.13+, FastAPI, MCP Python SDK (`mcp`, pinned at install; latest seen 2.3.0 [A: confirm licence MIT and the stdio server API at install]), React/TypeScript, CodeMirror 6 decorations, Vitest, pytest.

**Spec:** `docs/superpowers/specs/2026-11-28-agent-integration-design.md` Part B (§6.1–§6.7), §2 anti-goals, §10. Interface rules: `2026-11-08-interface-design.md` (§4.1 tokens and AA test, §6.6 bottom panel, §12 notices, §14).

## Before execution: needs your approval

Create the worktree `.claude/worktrees/plan-5b-agent-bridge` from `main`. Task 8 adds the runtime dependency `mcp` (and whatever it pulls in), each licence checked and recorded in `docs/LICENCES.md`; a non-permissive licence stops the task for your decision.

## Global Constraints

- Windows and MiKTeX only; commands from the worktree root in PowerShell, never Git Bash. Backend `.venv\Scripts\python -m pytest -q -m "not tex"`; frontend `npm --prefix frontend test -- --run`; build `npm --prefix frontend run build`.
- Never change MiKTeX settings or install into MiKTeX. Tests never touch the real `%LOCALAPPDATA%\LocalLaTeXStudio`, real LaTeX folders, real windows or dialogs.
- Agent routes: prefix `/api/v1/agent`; header `X-Studio-Agent-Token`; a request with an `Origin` header is refused (403 `bad_origin`); the session cookie is not accepted there and the agent token is not accepted on browser routes; the existing Host check applies (spec §6.2).
- Agent compiles always run with `restricted` trust, whatever the project's trust (spec §6.2, user decision).
- Agents never: delete or rename files or projects, change trust or settings, install packages, open dialogs, touch app data, or reach paths outside the matched project (existing path rules).
- Edits are exact-text replacements; the old text must occur exactly once in the live text, else "The text has changed. Read the file again." (spec §6.3).
- Logs never contain file contents or tokens.
- Token budget (spec §6.4): all tool descriptions together ≤ 8000 characters; a compile reply ≤ 1500 characters; `read` returns at most 400 lines per call; the log tail at most 120 lines.
- Colours only through CSS custom properties; agent colours pass the existing AA contrast test in both themes; colour is never the only signal (the agent's name always shows).
- Copy uses the spec's wording where it gives it.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Add files by explicit path. After each UI task run the `web-design-guidelines` skill on the changed `frontend/src` files.

## Review Focus

1. An agent edits a file the user is typing in (unsaved text in a window): the edit lands in the buffer as a marked block; no conflict view, nothing written to disk behind the user (Task 4, `agent edit applies to the live buffer of a dirty tab`).
2. Two agents at once (Claude and Codex) change the same file: each block keeps its own agent label and colour; an edit whose old text overlaps the other's change is refused with "read again" (Task 3, `test_second_agent_edit_on_changed_text_is_refused`; Task 4, `two agents' blocks keep their own labels`).
3. An agent edits a file whose tab is closed but has a stored draft: refused with the spec's message; reading it returns the draft text and says so (Task 3, `test_edit_refused_when_draft_waits`).
4. The bridge starts Studio with no window: the backend stays up while the bridge is connected and exits on the usual grace once it disconnects (Task 1, `test_agent_session_keeps_backend_alive`).
5. Undo after the user saved and compiled: the block's previous text comes back exactly (Task 3, `test_undo_after_save_restores_previous_text`; Task 4, `undo after save restores the block`).

---

## File structure

```
backend/studio/agent/__init__.py
backend/studio/agent/auth.py            Create: agent token file, header dependency, Origin refusal
backend/studio/agent/sessions.py        Create: AgentSessions (register, ping, expire), labels and colours, project matching
backend/studio/agent/changes.py         Create: pending-change records (table agent_changes), apply-on-disk, keep, undo
backend/studio/agent/live.py            Create: live text (draft or disk), window requests and answers
backend/studio/agent/tools.py           Create: read, search, changes-since, problems, log tail, compile summaries (compact text)
backend/studio/api/routes_agent.py      Create: /api/v1/agent/* (agent token) and /api/v1/agent-ui/* (browser session: answers, keep/undo, list)
backend/studio/db/migrations/0003_agent_changes.sql   Create
backend/studio/lifecycle.py             Modify: agent sessions count like windows
backend/studio/api/app.py               Modify: wire agent state, expiry task
backend/studio/mcp_bridge.py            Create: `mylatex mcp` (MCP stdio server over the agent routes)
backend/studio/cli.py                   Modify: `mcp` subcommand
frontend/src/agent/requests.ts          Create: handle agent.* events, answer requests
frontend/src/agent/marks.ts             Create: CodeMirror extension: gutter edge, tint, bar widget
frontend/src/screens/editor/ChangesTab.tsx (+ test)    Create
frontend/src/screens/editor/AgentPresence.tsx          Create
frontend/src/theme/tokens.ts, tokens.css               Modify: agent colours
tests/backend/test_agent_*.py, tests/backend/test_mcp_bridge.py   Create
```

---

### Task 1: Agent token, sessions and project matching

**Files:** Create `backend/studio/agent/auth.py`, `agent/sessions.py`, `api/routes_agent.py` (first routes); modify `lifecycle.py`, `api/app.py`, `config.py` (`agent_key_file`); tests `tests/backend/test_agent_auth.py`, `test_agent_sessions.py`.

**Interfaces:**
- Produces:
  - `config.AppPaths.agent_key_file` = `data / "agent.key"`; `auth.load_agent_key(paths) -> str` (same rules as `load_session_key`: 43+ url-safe chars, regenerated when missing or malformed, never equal to the launch token or the session key).
  - `auth.require_agent(request)` FastAPI dependency: header `X-Studio-Agent-Token` compared with `secrets.compare_digest`; any `Origin` header → 403 `bad_origin`; missing/wrong token → 401 `unauthorized`. `agent_router()` like `api_router`.
  - `sessions.AgentSessions` with `register(client_name: str | None, cwd: str, conn) -> AgentSession`, `ping(sid) -> None` (404 when expired), `close(sid)`, `expire(now) -> list[str]`, `active(project_id) -> list[AgentSession]`; `AgentSession{id, project_id, label, colour, client_name, last_seen}`. Expiry after **30 s** without a ping; the bridge pings every **10 s**.
  - Labels and colours: client name containing (case-insensitive) `claude` → label "Claude", colour token `agent-claude`; `codex` → "Codex", `agent-codex`; `gemini` → "Gemini", `agent-gemini`; any other non-empty name → that name, `agent-other`; none → "AI agent", `agent-other`.
  - Project matching: `cwd` equal to a registered project's folder or inside it (case-insensitive, normalised); none → 404 with "This folder isn't a Studio project. Run `mylatex` in it first."
  - Routes: `POST /api/v1/agent/sessions {client_name, cwd}` → `{session_id, project_id, project_name, label, colour}`; `POST /api/v1/agent/sessions/{sid}/ping`; `DELETE /api/v1/agent/sessions/{sid}`. Events `agent.connected` / `agent.disconnected` `{project_id, session_id, label, colour}`.
  - `Lifecycle.agent_connected()` / `agent_disconnected()`; `should_exit` also requires no agent sessions; an agent session counts as "ever opened" (spec §6.1 keep-alive ruling).
- [ ] **Step 1: Failing tests:** `test_agent_key_created_and_reused`, `test_agent_key_never_equals_token_or_session_key`, `test_agent_route_needs_token`, `test_agent_route_refuses_origin`, `test_agent_route_refuses_session_cookie_only`, `test_browser_route_refuses_agent_token_only`, `test_register_matches_project_and_subfolder`, `test_register_unknown_folder_message`, `test_labels_and_colours`, `test_session_expires_after_30s` (fake clock), `test_agent_session_keeps_backend_alive` (Lifecycle with fake clock: no window, one agent → no exit; agent gone → exit after grace), routes in `API_ROUTES`-style table for the agent prefix with their own auth test.
- [ ] **Step 2: Run; fail. Step 3: Implement. Step 4: Run; pass** (focused, then the fast set once).
- [ ] **Step 5: Commit** (`feat: agent token, sessions and project matching`).

---

### Task 2: Reading tools

**Files:** Create `agent/live.py` (read side), `agent/tools.py`; modify `routes_agent.py`; tests `test_agent_read.py`.

**Interfaces:**
- Consumes: Task 1 sessions (every route takes `session_id` and acts on its project).
- Produces routes (all `agent_router`), replies as compact text in a JSON field `text` unless stated:
  - `GET /agent/{sid}/project` → name, main file, engine, trust, and the file list (`path size` per line, text files and folders only; no contents).
  - `GET /agent/{sid}/read?path=&start=&end=` → numbered lines (`  41| text`), at most 400; first line states `results.tex lines 1–400 of 812 (unsaved text in Studio)` or `(saved)` or `(draft waiting to be restored)`. Live text = the open window's latest draft if one exists, else disk. Before reading, `live.flush_windows(project_id, path)` publishes `agent.flush_request` and waits up to **1 s** for windows to send their drafts (the existing draft PUT); no window → no wait.
  - `GET /agent/{sid}/search?q=&regex=false` → up to 100 `file:line: text` hits across text files.
  - `GET /agent/{sid}/changes?since=<cursor>` → changed line ranges per file since the cursor (per session, starting at registration), plus a new cursor; at most 200 lines of diff.
  - `GET /agent/{sid}/problems` → `file:line severity message` per problem of the latest build, at most 50, then "… and N more".
  - `GET /agent/{sid}/log?around=<line>|tail` → at most 120 lines of the latest build log.
- [ ] **Step 1: Failing tests:** `test_read_returns_draft_when_window_has_unsaved_text`, `test_read_line_range_and_cap`, `test_read_flushes_windows_first` (a fake window answers the flush), `test_read_refuses_paths_outside_project`, `test_search_hits_and_cap`, `test_changes_since_returns_only_changed_lines`, `test_problems_compact`, `test_log_tail_bounded`.
- [ ] **Step 2–4: fail, implement, pass. Step 5: Commit** (`feat: agent reading tools`).

---

### Task 3: Pending changes and edits to files that aren't open

**Files:** Create `agent/changes.py`, `db/migrations/0003_agent_changes.sql`; modify `routes_agent.py`; tests `test_agent_changes.py`.

**Interfaces:**
- Produces:
  - Table `agent_changes(id TEXT PK, project_id, rel_path, session_id, label, colour, reason TEXT, created_at, before_text TEXT, after_text TEXT, start_line INT, end_line INT, state TEXT CHECK(state IN ('pending','kept','undone')))`.
  - `POST /agent/{sid}/edit {path, old, new, reason}` and `POST /agent/{sid}/create {path, text, reason}` → `{applied: true, change_id}` or `{applied: false, message}`. Rules (spec §6.3):
    - file open in a window → hand over to Task 4's window request (this task returns 409 `window_needed` until Task 4 lands; Task 4 replaces it);
    - file not open and no stored draft → check `old` occurs exactly once on disk; record the change; write through `save_text` with the disk hash as base (which records the previous text in History); publish `agent.change` `{change_id, project_id, path, label, colour, reason, start_line, end_line}`;
    - stored draft but not open → refused: "This file has unsaved work in Studio that hasn't been restored. Ask the user to open the project first.";
    - `create` refuses an existing path; only text extensions the project already treats as text.
  - Browser-session routes (`api_router`): `GET /api/v1/agent-ui/{project_id}/changes` (pending list), `POST /api/v1/agent-ui/changes/{id}/keep`, `POST /api/v1/agent-ui/changes/{id}/undo` → for a closed file: writes `before_text` back over exactly the block if the block's current text still equals `after_text`, else 409 with "This part has changed since. Its old text is under Show old." ; `POST /api/v1/agent-ui/{project_id}/keep-all`, `/undo-all`.
  - `GET /agent/{sid}/pending` → the session's own pending changes (one line each).
- [ ] **Step 1: Failing tests:** `test_edit_closed_file_applies_and_records_history`, `test_edit_old_text_missing_or_twice_refused`, `test_second_agent_edit_on_changed_text_is_refused`, `test_edit_refused_when_draft_waits`, `test_create_refuses_existing`, `test_keep_and_undo_closed_file`, `test_undo_after_save_restores_previous_text`, `test_undo_refused_when_block_changed`, `test_pending_changes_survive_restart` (new app on the same data dir lists them), `test_agent_ui_routes_need_session_cookie`.
- [ ] **Step 2–4. Step 5: Commit** (`feat: agent edits to closed files and pending changes`).

---

### Task 4: Edits in open windows and the change bars

**Files:** Modify `agent/live.py`, `routes_agent.py`; create `frontend/src/agent/requests.ts`, `frontend/src/agent/marks.ts`, `frontend/src/screens/editor/AgentPresence.tsx`; modify `stores/editor.ts` (minimal hooks), `screens/editor/CodeEditor.tsx`, `TopBar.tsx` or the tab bar, `theme/tokens.ts`/`tokens.css`; tests `frontend/src/agent/*.test.ts(x)`, `tests/backend/test_agent_window_edits.py`.

**Interfaces:**
- Consumes: Task 3 records; the existing session writer (each window's active tab and update time) to pick the window.
- Produces:
  - Backend: `live.request_window_edit(project_id, path, change) -> Answer` publishes `agent.edit_request {request_id, window_id, path, old, new, change_id, label, colour, reason}` to the window whose tab for that path was most recently active (from the session); waits up to **3 s** for `POST /api/v1/agent-ui/requests/{request_id}/answer {applied: bool, start_line?, end_line?}`; no answer → "read again". The change record is stored only when applied.
  - Frontend `requests.ts`: on `agent.edit_request` for this window, find `old` exactly once in the tab's live buffer; apply as an ordinary edit (unsaved, drafts send as usual); answer. Add a `pending` mark for the range.
  - `marks.ts`: a CodeMirror extension (StateField of pending blocks, mapped through edits): gutter edge and line tint in the agent's colour; a block widget above with "<label> rewrote N lines · HH:MM · <reason>" and **Keep**, **Undo**, **Show old** (old text read-only under the bar). Typing inside a block marks it kept (POST keep). Undo in a window restores `before_text` in the buffer when the block's text still equals `after_text`, else the spec message.
  - `AgentPresence.tsx`: tab-bar label "<label> is editing <file>, line <n>" in the agent's colour while `agent.*` activity was seen in the last **5 s**.
  - Tokens `agent-claude`, `agent-codex`, `agent-gemini`, `agent-other` (light and dark), added to the AA contrast test as text on `bg-editor` and as tint backgrounds behind `text-primary`.
- [ ] **Step 1: Failing tests:** backend `test_edit_open_file_goes_to_most_recent_window`, `test_window_no_answer_means_read_again`; frontend `agent edit applies to the live buffer of a dirty tab`, `edit not found once answers not applied`, `block shows bar with label, time, reason, Keep/Undo/Show old`, `typing inside a block keeps it`, `undo after save restores the block`, `two agents' blocks keep their own labels`, `presence label appears and fades`, `agent colour tokens pass AA`.
- [ ] **Step 2–4. Step 5: web-design-guidelines. Step 6: Commit** (`feat: agent edits in open windows, marked in the editor`).

---

### Task 5: Changes tab

**Files:** Create `screens/editor/ChangesTab.tsx` (+ test); modify `EditorScreen.tsx` (bottom panel tabs).

**Interfaces:** Consumes Task 3's `agent-ui` routes and Task 4's events. Produces a **Changes (N)** tab beside Problems, Build log, History, shown once an agent has connected to this project in this run (`agent.connected` seen or pending changes exist); rows grouped by file: agent chip, `results.tex 40–41 · <reason>`, **Keep**, **Undo**, click jumps to the block; header **Keep all**, **Undo all** (Undo all asks first: "Undo all N changes by AI agents? Your own edits stay."; Cancel focused).

- [ ] **Step 1: Failing tests:** `changes tab hidden without an agent`, `lists pending changes grouped by file`, `keep and undo from the tab update the editor marks`, `undo all asks first`, `jump to a change`.
- [ ] **Step 2–4. Step 5: web-design-guidelines. Step 6: Commit** (`feat: changes tab`).

---

### Task 6: Agent compile

**Files:** Modify `routes_agent.py`, `agent/live.py`, `build/manager.py` (trust override), `frontend/src/agent/requests.ts`; tests `test_agent_compile.py`, frontend request test.

**Interfaces:**
- `BuildManager.request_build(project_id, root, engine, *, trust_override: str | None = None)`; agent compiles pass `"restricted"`.
- `POST /agent/{sid}/compile` → publishes `agent.save_request` to every window with this project; each window runs its normal save-all (as Compile does) and answers; a window answering `needs_decision: "<file>"` → reply "Waiting for the user: <file> needs a decision" and no build. Then builds, waits up to the project's time limit, and replies (≤ 1500 chars): `Built in 2.8 s · 0 errors · 3 warnings` or `Failed · 2 errors` plus the top problems as `file:line message`; when the project's trust isn't restricted, the reply adds "Built as Restricted; this project's own build settings were not used."
- The window shows the notice "<label> started a build" (`notify`).
- [ ] **Step 1: Failing tests:** `test_agent_compile_is_restricted_even_when_trusted`, `test_agent_compile_saves_open_windows_first`, `test_agent_compile_waits_for_user_decision`, `test_agent_compile_reply_is_short`, frontend `save request runs save-all and answers`, `agent build notice`.
- [ ] **Step 2–4. Step 5: Commit** (`feat: agent compile, always restricted`).

---

### Task 7: Changed by another program

**Files:** Modify `frontend/src/stores/editorDisk.ts` (file.changed for a clean tab), `agent/marks.ts`; tests in the editor disk tests.

**Interfaces:** when `file.changed` arrives for an open tab with no unsaved edits and the change isn't Studio's own write, the tab reloads as today **and** marks the changed line ranges (a line diff of old buffer vs new text) as a block labelled **"Changed by another program"** (colour `agent-other`) with Keep and Undo; Undo puts the old buffer text back as an unsaved edit. Not open, or dirty: unchanged behaviour (spec §6.6).

- [ ] **Step 1: Failing tests:** `outside change to a clean tab is marked`, `undo of an outside change restores the old text as unsaved`, `outside change to a dirty tab still opens the conflict view`.
- [ ] **Step 2–4. Step 5: Commit** (`feat: mark changes made by other programs`).

---

### Task 8: The bridge, `mylatex mcp`

**Files:** Create `backend/studio/mcp_bridge.py`, `tests/backend/test_mcp_bridge.py`; modify `cli.py`, `pyproject.toml` (dependency `mcp==<pinned>`), `docs/LICENCES.md`, `scripts/install_deps.py` if it pins separately.

**Interfaces:**
- `mylatex mcp`: reads `instance.json`; if no live backend, starts one with no window (`instance.start_backend(None)` variant without `--open`) and waits up to 15 s; reads `agent.key`; registers a session with the MCP client's name from the handshake and the process's current folder; pings every 10 s; closes the session on exit.
- Tools (names are the builder's; behaviour fixed by Tasks 2–6): project info, read, search, changes since, propose edit (`path, old, new, reason`), create file, compile, problems, log tail, pending changes. Each tool description is one or two sentences.
- [ ] **Step 1: Failing tests:** `test_tool_descriptions_within_budget` (sum ≤ 8000 chars), `test_bridge_end_to_end` — a scripted MCP client (the SDK's client over stdio) starts `python -m studio.cli mcp` in a temp project folder with `LOCALAPPDATA`/`PROGRAMDATA` pointed at temp folders, lists tools, reads `main.tex`, proposes an edit, gets a pending change, compiles (marked `tex` if it runs MiKTeX — keep a non-TeX variant that stops before compile in the fast set); `test_bridge_unknown_folder_message`; `test_bridge_closes_session_on_exit`.
- [ ] **Step 2–4. Step 5: Commit** (`feat: mylatex mcp bridge`).

---

### Task 9: Whole checks and status

- [ ] **Step 1:** Both suites and the build pass; the clean-install check from Plan 5a (wheel, fresh venv, start, `/app/status`) plus `mylatex mcp` listing its tools from the fresh install.
- [ ] **Step 2:** Impeccable `audit` on the change bars, the Changes tab and the presence label (throwaway data); fix P0 and P1; list the rest.
- [ ] **Step 3:** With your go-ahead, a manual run: `claude mcp add mylatex -- mylatex mcp` in a copy of a real project; ask Claude to fix a deliberate error and improve a paragraph; Keep one change, Undo another, Undo all; also one other agent if installed.
- [ ] **Step 4:** Update `docs/superpowers/project-status.md`; commit (`docs: Plan 5b status`).
