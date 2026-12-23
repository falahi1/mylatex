"""Pending changes made by AI agents (spec 6.3, 6.5), and agent edits: on disk for a file no window has open, else
by the window where that file's tab was most recently active, in its live buffer.

A disk change is recorded before it is applied, so Undo is always possible; a window's change counts once the
window says it applied it (the window keeps the previous text in the meantime). Records live in the app database, so
they survive a restart. A disk write goes through `save_text`, so History keeps the text before it (and,
after an Undo, the agent's version too). A block is whole lines, without the unchanged
ones the edit named around it; Undo finds it again by its text, as the
same one of the same number of whole-line copies it was when applied, else refuses (nothing is guessed).
Agent writes leave the file's draft alone: only the user's own save clears it."""
import os
import re
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from studio.agent.live import LiveWindows
from studio.agent.sessions import AgentSession
from studio.agent.tools import is_agent_text_path, remember, remember_edit
from studio.config import AppPaths
from studio.errors import BlockChanged, Conflict, HasDrafts, NotFound, ProjectMissing, StudioError
from studio.files.drafts import list_drafts
from studio.files.ops import trash_entries
from studio.files.pathguard import canonical_rel, resolve_in_project
from studio.files.save import read_text, save_text
from studio.projects.registry import Project, get_project

READ_AGAIN = "The text has changed. Read the file again."
DRAFT_WAITS = ("This file has unsaved work in MyLaTeX that hasn't been restored. "
               "Ask the user to open the project first.")
UNDO_DRAFT_WAITS = "This file has unsaved work in MyLaTeX that hasn't been restored. Open the project first."
BLOCK_CHANGED = "This part has changed since. Its old text is under Show old."
ADDED_CHANGED = "This part has changed since it was added. Nothing was undone."
CREATED_CHANGED = "This file has changed since it was created. Nothing was undone."
ALREADY_EXISTS = "That file already exists. Change it with an edit instead."
TEXT_ONLY = "Agents can create text files only, such as .tex, .bib, .sty, .txt or .md."
NO_FOLDER = "That folder doesn't exist. Agents can only create files in existing folders."
WAITS_FOR_USER = ("This file is waiting for the user's decision in MyLaTeX. "
                  "Try again after the user has dealt with it.")
MAX_REASON = 200
WINDOW_TIMEOUT_S = 3.0  # spec 6.3: no answer from the window counts as "read again"

_lock = threading.Lock()  # one check-then-write at a time, so two agents can't both match the same text


@dataclass
class Change:
    id: str
    project_id: str
    path: str
    session_id: str
    label: str
    colour: str
    reason: str
    created_at: str
    before_text: str
    after_text: str
    start_line: int
    end_line: int
    occurrences: int  # whole-line copies of after_text in the file when applied
    occurrence: int  # which of them (0-based) is this block
    state: str
    created: bool = False  # the agent created the file


_COLUMNS = ("id, project_id, rel_path, session_id, label, colour, reason, created_at, before_text, after_text, "
            "start_line, end_line, occurrences, occurrence, state, created")


def _from_row(r: sqlite3.Row) -> Change:
    return Change(r["id"], r["project_id"], r["rel_path"], r["session_id"], r["label"], r["colour"], r["reason"],
                  r["created_at"], r["before_text"], r["after_text"], r["start_line"], r["end_line"],
                  r["occurrences"], r["occurrence"], r["state"], bool(r["created"]))


def _insert(conn: sqlite3.Connection, c: Change) -> None:
    conn.execute(f"INSERT INTO agent_changes ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (c.id, c.project_id, c.path, c.session_id, c.label, c.colour, c.reason, c.created_at,
                  c.before_text, c.after_text, c.start_line, c.end_line, c.occurrences, c.occurrence, c.state, c.created))


def _set_state(conn: sqlite3.Connection, change_id: str, state: str) -> None:
    conn.execute("UPDATE agent_changes SET state = ? WHERE id = ?", (state, change_id))


def get_change(conn: sqlite3.Connection, change_id: str) -> Change:
    row = conn.execute(f"SELECT {_COLUMNS} FROM agent_changes WHERE id = ?", (change_id,)).fetchone()
    if row is None:
        raise NotFound("Change not found", {"change_id": change_id})
    return _from_row(row)


def list_pending(conn: sqlite3.Connection, project_id: str, session_id: str | None = None) -> list[Change]:
    """Oldest first."""
    sql = f"SELECT {_COLUMNS} FROM agent_changes WHERE project_id = ? AND state = 'pending'"
    args: list[str] = [project_id]
    if session_id is not None:
        sql += " AND session_id = ?"
        args.append(session_id)
    return [_from_row(r) for r in conn.execute(sql + " ORDER BY rowid", args)]


def pending_text(changes: list[Change]) -> str:
    if not changes:
        return "No pending changes."
    return "\n".join(f"{c.path} {c.start_line}–{c.end_line} · {c.reason} ({c.id})" for c in changes)


# ---------------------------------------------------------------- helpers

def _refused(message: str) -> dict:
    return {"applied": False, "message": message}


def _norm(text: str) -> str:
    return text.replace("\r\n", "\n")  # the file's own line endings are kept by save_text


def _one_line(reason: str) -> str:
    return " ".join(reason.split())[:MAX_REASON]


def _occurs_once(text: str, part: str) -> bool:
    i = text.find(part)
    return i >= 0 and text.find(part, i + 1) < 0  # overlapping matches count too


def _has_draft(paths: AppPaths, project_id: str, rel: str) -> bool:
    key = os.path.normcase(rel)
    return any(os.path.normcase(d.rel_path) == key for d in list_drafts(paths, project_id))


def _line_span(text: str, at: int, length: int) -> tuple[int, int]:
    """First and last line of text[at:at+length]; an empty block is on one line."""
    first = text.count("\n", 0, at) + 1
    return first, first + text[at:at + length][:-1].count("\n")


def _block(result: str, at: int, old: str, new: str) -> tuple[str, str, int]:
    """(text before, text after, where the block starts in `result`): the whole lines the replacement
    touches. A deletion's block is the rest of its line (the line before, at the very end of the file)."""
    start = result.rfind("\n", 0, at) + 1
    end = at + len(new)
    if not new.endswith("\n"):
        nl = result.find("\n", end)
        end = len(result) if nl < 0 else nl + 1
    if start == end and at:  # a deletion at the very end, after a final newline
        start = result.rfind("\n", 0, at - 1) + 1
    return result[start:at] + old + result[at + len(new):end], result[start:end], start


def _line_hits(text: str, part: str) -> list[int]:
    """Where `part` occurs as whole lines: starting at a line start and ending at a line end."""
    if not part:
        return [0] if not text else []
    hits = []
    i = text.find(part)
    while i >= 0:
        end = i + len(part)
        if (i == 0 or text[i - 1] == "\n") and (part.endswith("\n") or end == len(text) or text[end] == "\n"):
            hits.append(i)
        i = text.find(part, i + 1)
    return hits


def _trim(result: str, before: str, after: str, start: int) -> tuple[str, str, int]:
    """The block without the unchanged lines at its top and bottom (agents name them to say where), so that two edits
    around the same line don't share it. A deletion keeps one line to be found by; a rest that is not unique in the
    file keeps them all."""
    if before == after:
        return before, after, start
    b, a = ([x for x in re.split(r"(?<=\n)", s) if x] for s in (before, after))
    n = min(len(a), len(b))
    top = bottom = 0
    while top < n and a[top] == b[top]:
        top += 1
    while bottom < n - top and a[-1 - bottom] == b[-1 - bottom]:
        bottom += 1
    if top + bottom == len(a):
        if bottom:
            bottom -= 1
        else:
            top -= 1
    rest = "".join(a[top:len(a) - bottom])
    if len(_line_hits(result, rest)) != 1:
        return before, after, start
    return "".join(b[top:len(b) - bottom]), rest, start + len("".join(a[:top]))


def _locate(text: str, c: Change) -> int | None:
    """Where the block is now: the same copy of after_text among as many copies as when it was applied."""
    hits = _line_hits(text, c.after_text)
    return hits[c.occurrence] if len(hits) == c.occurrences else None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _event(c: Change) -> dict:
    return {"change_id": c.id, "project_id": c.project_id, "path": c.path, "label": c.label, "colour": c.colour,
            "reason": c.reason, "start_line": c.start_line, "end_line": c.end_line}


def _new_change(session: AgentSession, project: Project, rel: str, reason: str, before: str, after: str,
                result: str, start: int, created: bool = False) -> Change:
    """A change whose block `after` starts at offset `start` of the file's new text `result`."""
    first, last = _line_span(result, start, len(after))
    hits = _line_hits(result, after)
    return Change(uuid.uuid4().hex, project.id, rel, session.id, session.label, session.colour, _one_line(reason),
                  _now(), before, after, first, last, len(hits), hits.index(start), "pending", created)


def _record_and_save(conn, paths: AppPaths, project: Project, change: Change, content: str,
                     base_hash: str | None, encoding: str, eol: str) -> bool:
    """Record the change, then write the file. False (and no record) when the file changed meanwhile."""
    _insert(conn, change)
    try:
        save_text(conn, paths, project.id, Path(project.path), change.path, content, base_hash, encoding, eol,
                  keep_draft=True)
    except Conflict:
        conn.execute("DELETE FROM agent_changes WHERE id = ?", (change.id,))
        return False
    except BaseException:
        conn.execute("DELETE FROM agent_changes WHERE id = ?", (change.id,))
        raise
    return True


# ---------------------------------------------------------------- agent edits

def _window_block(answer: dict | None) -> tuple[str, str, int, int, int, int] | None:
    """The block a window says it applied: (before, after, start line, end line, copies, which copy); None when it
    didn't apply the edit, or its answer doesn't describe a block."""
    if not answer or answer.get("applied") is not True:
        return None
    before, after = answer.get("before_text"), answer.get("after_text")
    numbers = [answer.get(k) for k in ("start_line", "end_line", "occurrences", "occurrence")]
    if not isinstance(before, str) or not isinstance(after, str):
        return None
    if not all(isinstance(n, int) and not isinstance(n, bool) for n in numbers):
        return None
    first, last, copies, which = numbers
    if not (1 <= first <= last and 0 <= which < copies):
        return None
    return before, after, first, last, copies, which


def _edit_in_window(conn: sqlite3.Connection, live: LiveWindows, hub, session: AgentSession, project: Project,
                    rel: str, window: str, old: str, new: str, reason: str) -> dict:
    """The window checks the match against its live buffer and applies it as an unsaved edit (spec 6.3); the
    change is pending only once it says it did.

    Its row is there before the window is asked, as an undone one, because a move of the file brings the paths of all
    rows up to date in its own transaction: the change is then at the right path whenever the move comes."""
    change_id = uuid.uuid4().hex
    reason = _one_line(reason)
    with _lock:
        _insert(conn, Change(change_id, project.id, rel, session.id, session.label, session.colour, reason, _now(),
                             "", "", 1, 1, 1, 0, "undone"))
    block = None
    try:
        answers = live.request(project.id, "edit", {
            "project_id": project.id, "path": rel, "old": old, "new": new, "change_id": change_id,
            "label": session.label, "colour": session.colour, "reason": reason,
        }, [window], WINDOW_TIMEOUT_S)
        answer = answers.get(window)
        block = _window_block(answer)
    finally:
        if block is None:
            with _lock:
                conn.execute("DELETE FROM agent_changes WHERE id = ?", (change_id,))
    if block is None:
        # A tab in conflict, deleted or unchecked waits for the user: reading again would not help.
        return _refused(WAITS_FOR_USER if (answer or {}).get("needs_decision") is True else READ_AGAIN)
    with _lock:
        conn.execute("UPDATE agent_changes SET before_text = ?, after_text = ?, start_line = ?, end_line = ?, "
                     "occurrences = ?, occurrence = ?, state = 'pending' WHERE id = ?", (*block, change_id))
        change = get_change(conn, change_id)
    remember_edit(session, rel, old, new)
    hub.publish("agent.change", _event(change))
    return {"applied": True, "change_id": change.id}


def apply_edit(conn: sqlite3.Connection, paths: AppPaths, live: LiveWindows, hub, session: AgentSession,
               project: Project, path: str, old: str, new: str, reason: str) -> dict:
    """Replace the one occurrence of `old`: in the window that has the file open, else on disk (spec 6.3)."""
    root = Path(project.path)
    rel = canonical_rel(root, path)  # refuses a path outside the project
    old, new = _norm(old), _norm(new)
    window = live.most_recent_window(project.id, rel)
    if window is not None:  # a draft of this file is that window's own unsaved text
        return _edit_in_window(conn, live, hub, session, project, rel, window, old, new, reason)
    with _lock:
        if _has_draft(paths, project.id, rel):
            return _refused(DRAFT_WAITS)
        f = read_text(root, rel)
        if not old or not _occurs_once(f.content, old):
            return _refused(READ_AGAIN)
        at = f.content.find(old)
        result = f.content[:at] + new + f.content[at + len(old):]
        before, after, start = _trim(result, *_block(result, at, old, new))
        change = _new_change(session, project, rel, reason, before, after, result, start)
        if not _record_and_save(conn, paths, project, change, result, f.hash, f.encoding, f.eol):
            return _refused(READ_AGAIN)
    remember_edit(session, rel, old, new, result)
    hub.publish("agent.change", _event(change))
    return {"applied": True, "change_id": change.id}


def create_file(conn: sqlite3.Connection, paths: AppPaths, hub, session: AgentSession, project: Project,
                path: str, text: str, reason: str) -> dict:
    root = Path(project.path)
    rel = canonical_rel(root, path)
    if not is_agent_text_path(rel):
        return _refused(TEXT_ONLY)
    text = _norm(text)
    with _lock:
        target = resolve_in_project(root, rel)
        if target.exists() or _has_draft(paths, project.id, rel):
            return _refused(ALREADY_EXISTS)
        if not target.parent.is_dir():
            return _refused(NO_FOLDER)
        change = _new_change(session, project, rel, reason, "", text, text, 0, created=True)
        if not _record_and_save(conn, paths, project, change, text, None, "utf-8", "lf"):
            return _refused(ALREADY_EXISTS)  # it appeared meanwhile
    remember(session, rel, text)
    hub.publish("agent.change", _event(change))
    return {"applied": True, "change_id": change.id}


# ---------------------------------------------------------------- keep and undo (the user's)

def _resolved(hub, c: Change, state: str) -> None:
    hub.publish(f"agent.change_{state}", {"change_id": c.id, "project_id": c.project_id, "path": c.path})


def keep(conn: sqlite3.Connection, hub, change_id: str) -> Change:
    with _lock:
        c = get_change(conn, change_id)
        if c.state == "undone":
            raise Conflict("This change was undone", {"state": c.state})
        if c.state == "kept":
            return c
        _set_state(conn, c.id, "kept")
        c.state = "kept"
    _resolved(hub, c, "kept")
    return c


def keep_all(conn: sqlite3.Connection, hub, project_id: str) -> list[str]:
    with _lock:
        changes = list_pending(conn, project_id)
        for c in changes:
            _set_state(conn, c.id, "kept")
    for c in changes:
        _resolved(hub, c, "kept")
    return [c.id for c in changes]


def _changed(c: Change) -> BlockChanged:
    """Undo's refusal: a created file and added lines have no old text to show."""
    message = CREATED_CHANGED if c.created else BLOCK_CHANGED if c.before_text else ADDED_CHANGED
    return BlockChanged(message, {"change_id": c.id})


def _undo_in_window(live: LiveWindows, project: Project, c: Change, window: str) -> None:
    """The window puts the previous text back in its buffer when the block still matches. For a created file it
    checks that its tab is clean and holds exactly the agent's text, and closes the tab."""
    answers = live.request(project.id, "undo", {
        "project_id": project.id, "path": c.path, "change_id": c.id, "before_text": c.before_text,
        "after_text": c.after_text, "occurrences": c.occurrences, "occurrence": c.occurrence,
        "create": c.created,
    }, [window], WINDOW_TIMEOUT_S)
    if (answers.get(window) or {}).get("applied") is not True:
        raise _changed(c)


def _undo_on_disk(conn: sqlite3.Connection, paths: AppPaths, project: Project, c: Change) -> None:
    """Put the block's previous text back on disk (a file the agent created goes to the Recycle Bin). Caller holds
    the lock."""
    if _has_draft(paths, project.id, c.path):  # the draft's text is newer than the disk
        raise HasDrafts(UNDO_DRAFT_WAITS, {"path": c.path})
    root = Path(project.path)
    try:
        f = read_text(root, c.path)
    except NotFound:
        raise _changed(c) from None
    if c.created:
        if f.content != c.after_text:
            raise _changed(c)
        trash_entries(root, [c.path])
    else:
        at = _locate(f.content, c)
        if at is None:
            raise _changed(c)
        restored = f.content[:at] + c.before_text + f.content[at + len(c.after_text):]
        try:
            save_text(conn, paths, project.id, root, c.path, restored, f.hash, f.encoding, f.eol, keep_draft=True)
        except Conflict:
            raise _changed(c) from None
    _set_state(conn, c.id, "undone")
    c.state = "undone"


def _undo(conn: sqlite3.Connection, paths: AppPaths, live: LiveWindows, project: Project, change_id: str) -> Change:
    """Put the block's previous text back: in the window that has the file open, else on disk. The window exchange
    (up to WINDOW_TIMEOUT_S) runs outside the lock; disk writes and state changes run under it."""
    if project.missing:
        raise ProjectMissing("Project folder is missing", {"project_id": project.id})
    with _lock:
        c = get_change(conn, change_id)
        if c.state != "pending":
            raise Conflict(f"This change was already {c.state}", {"state": c.state})
        window = live.most_recent_window(project.id, c.path)  # the window's text is newer than the disk
        if window is None:
            _undo_on_disk(conn, paths, project, c)
            return c
    _undo_in_window(live, project, c, window)
    with _lock:  # the window has put the text back: the change is undone, whatever happened to it meanwhile
        if c.created:
            _undo_on_disk(conn, paths, project, c)
        else:
            _set_state(conn, c.id, "undone")
            c.state = "undone"
    return c


def undo(conn: sqlite3.Connection, paths: AppPaths, live: LiveWindows, hub, change_id: str) -> Change:
    c = _undo(conn, paths, live, get_project(conn, get_change(conn, change_id).project_id), change_id)
    _resolved(hub, c, "undone")
    return c


def undo_all(conn: sqlite3.Connection, paths: AppPaths, live: LiveWindows, hub,
             project_id: str) -> tuple[list[str], list[dict]]:
    """Newest first, so each block's text is the one its change left. (undone ids, skipped with why)."""
    undone, skipped = [], []
    project = get_project(conn, project_id)
    with _lock:
        todo = list(reversed(list_pending(conn, project_id)))
    for c in todo:
        try:
            undone.append(_undo(conn, paths, live, project, c.id))
        except Conflict:
            continue  # kept or undone meanwhile
        except StudioError as e:
            skipped.append({"change_id": c.id, "path": c.path, "message": e.message})
    for c in undone:
        _resolved(hub, c, "undone")
    return [c.id for c in undone], skipped
