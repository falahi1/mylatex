"""The agent's reading tools (spec 6.3, 6.4): compact text replies, bounded in lines.

"Live text" of a file is the open window's latest draft when one exists, else the file on disk."""
import difflib
import os
import threading
from datetime import datetime
from pathlib import Path

from studio.agent.live import LiveWindows
from studio.agent.sessions import AgentSession
from studio.build.profile import resolve
from studio.config import AppPaths
from studio.errors import InvalidRequest, NotFound, StudioError
from studio.files.classify import classify
from studio.files.cloud import is_cloud_only
from studio.files.drafts import list_drafts
from studio.files.ops import TreeNode, build_tree
from studio.files.pathguard import canonical_rel
from studio.files.save import read_text
from studio.projects.profiles import list_main_files
from studio.projects.registry import Project
from studio.projects.settings import resolve_settings

FLUSH_TIMEOUT_S = 1.0  # how long `read` waits for windows to send their unsaved text
MAX_READ_LINES = 400
MAX_SEARCH_HITS = 100
MAX_DIFF_LINES = 200
MAX_PROBLEMS = 50
MAX_LOG_LINES = 120
MAX_FILE_LIST_LINES = 300
MAX_LINE_CHARS = 300  # a longer line of a diff, log or problem is cut
# `read` shows whole lines (one paragraph per line is common in LaTeX) up to this, and stops at the total.
MAX_READ_LINE_CHARS = 4000
MAX_READ_CHARS = 60_000
SEARCH_CONTEXT_CHARS = 120  # of a long line, `search` shows this much around the hit
MAX_SEARCH_FILE_BYTES = 1024 * 1024
MAX_DIFF_WORK_LINES = 4000  # lines of one file's changed middle that are diffed; more is summarised
# `changes` keeps the text of each project text file up to this size, and of every file the session read
# (up to the same size), 16 MiB in all; a bigger file is not tracked.
MAX_SNAPSHOT_FILE_BYTES = 256 * 1024
MAX_SNAPSHOT_TOTAL_BYTES = 16 * 1024 * 1024
# Text files besides the TeX sources (files/classify.py "source"); generated files are never listed.
_TEXT_EXTRA = (".txt", ".md", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".ini", ".xml")

_changes_lock = threading.Lock()


def _key(path: str) -> str:
    return os.path.normcase(path)


def _lines(text: str) -> list[str]:
    """Editor lines: split on \\n only, the final newline does not start another line."""
    lines = text.replace("\r\n", "\n").split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def _numbered(lines: list[str], first: int) -> list[str]:
    return [f"{n:>4}| {line[:MAX_LINE_CHARS]}" for n, line in enumerate(lines, first)]


def _is_text(node: TreeNode) -> bool:
    return node.kind == "file" and (node.file_class == "source" or (
        node.file_class == "asset" and node.path.lower().endswith(_TEXT_EXTRA)))


def is_agent_text_path(rel: str) -> bool:
    """A path the agent tools treat as text (by name only): TeX sources and the extra text kinds."""
    kind = classify(rel)
    return kind == "source" or (kind == "asset" and rel.lower().endswith(_TEXT_EXTRA))


def _walk(node: TreeNode):
    for child in node.children or []:
        yield child
        if child.kind == "dir":
            yield from _walk(child)


def text_files(project: Project) -> list[TreeNode]:
    root, _ = build_tree(Path(project.path))
    return [n for n in _walk(root) if _is_text(n)]


def _drafts(paths: AppPaths, project: Project) -> dict[str, str]:
    return {_key(d.rel_path): d.content.replace("\r\n", "\n") for d in list_drafts(paths, project.id)}


def _live_text(project: Project, rel: str, drafts: dict[str, str]) -> str | None:
    """The live text, or None when the file cannot be read as text."""
    if (draft := drafts.get(_key(rel))) is not None:
        return draft
    try:
        return read_text(Path(project.path), rel).content
    except (StudioError, OSError):
        return None


# ---------------------------------------------------------------- project

_ENGINE_NAMES = {"pdflatex": "pdfLaTeX", "xelatex": "XeLaTeX", "lualatex": "LuaLaTeX"}


def project_info(project: Project, conn, paths: AppPaths) -> str:
    settings = resolve_settings(conn, paths, project.id)
    main_file, engine = "none set", settings["compile.default_engine"].value
    main = next((m for m in list_main_files(conn, project.id) if m.rel_path == project.default_root), None)
    if main is not None:  # the selected main file and profile, as BuildManager.request_build chooses them
        by_id = {p.id: p for p in main.profiles}
        profile = by_id.get(main.last_profile_id) or (main.profiles[0] if main.profiles else None)
        try:
            engine = resolve(profile, main.rel_path, Path(project.path) / main.rel_path, settings).engine
        except (OSError, ValueError):
            pass
        name = profile.name if profile is not None else "Default"
        main_file = f"{main.rel_path} ({name}, {_ENGINE_NAMES.get(engine, engine)})"
    root, _ = build_tree(Path(project.path))
    entries = [f"{n.path}/" if n.kind == "dir" else f"{n.path} {n.size}"
               for n in _walk(root) if n.kind == "dir" or _is_text(n)]
    shown = entries[:MAX_FILE_LIST_LINES]
    if len(entries) > len(shown):
        shown.append(f"… and {len(entries) - len(shown)} more")
    return "\n".join([f"Project: {project.name}", f"Main file: {main_file}",
                      f"Engine: {engine}", f"Trust: {project.trust}", "Files:", *shown])


# ---------------------------------------------------------------- read

def remember(session: AgentSession, rel: str, text: str) -> None:
    """The session has now seen this text: `changes` reports against it from here."""
    size = len(text.encode("utf-8", errors="replace"))
    with _changes_lock:
        session.snapshots.pop(rel, None)
        total = sum(len(t) for t in session.snapshots.values())
        if size <= MAX_SNAPSHOT_FILE_BYTES and total + len(text) <= MAX_SNAPSHOT_TOTAL_BYTES:
            session.snapshots[rel] = text


def remember_edit(session: AgentSession, rel: str, old: str, new: str, result: str | None = None) -> None:
    """The session's own edit is not news to it: `changes` reports against its text with `old` replaced. When the
    text it last saw doesn't hold `old` exactly once, `result` (the file's whole new text, if known) is taken."""
    with _changes_lock:
        seen = session.snapshots.get(rel)
    at = -1 if seen is None else seen.find(old)
    if seen is not None and at >= 0 and seen.find(old, at + 1) < 0:
        remember(session, rel, seen[:at] + new + seen[at + len(old):])
    elif result is not None:
        remember(session, rel, result)


def read_file(session: AgentSession, project: Project, paths: AppPaths, live: LiveWindows,
              path: str, start: int, end: int | None) -> str:
    root = Path(project.path)
    rel = canonical_rel(root, path)  # refuses a path outside the project
    windows = live.windows_for(project.id)
    if windows:
        live.request(project.id, "flush", {"path": rel}, windows, FLUSH_TIMEOUT_S)
    draft = _drafts(paths, project).get(_key(rel))
    try:
        disk = read_text(root, rel).content
    except NotFound:
        if draft is None:
            raise
        disk = None
    text = disk if draft is None else draft
    if draft is None or draft == disk:
        status = "saved"
    else:
        status = "unsaved text in MyLaTeX" if windows else "draft waiting to be restored"
    lines = _lines(text)
    total = len(lines)
    remember(session, rel, text)
    if total == 0:
        return f"{rel} is empty ({status})"
    if start > total:
        return f"{rel} has only {total} lines ({status})"
    stop = min(total, start + MAX_READ_LINES - 1, end if end is not None else total)
    if stop < start:
        raise InvalidRequest("end is before start", {"start": start, "end": end})
    rows: list[str] = []
    size = 0
    for n in range(start, stop + 1):
        line = lines[n - 1]
        if len(line) > MAX_READ_LINE_CHARS:
            line = (f"{line[:MAX_READ_LINE_CHARS]}… (+{len(line) - MAX_READ_LINE_CHARS} characters; "
                    "read a narrower range or search)")
        row = f"{n:>4}| {line}"
        if rows and size + len(row) + 1 > MAX_READ_CHARS:
            break
        rows.append(row)
        size += len(row) + 1
    shown = start + len(rows) - 1
    more = [f"… more lines: read from line {shown + 1}"] if shown < stop else []
    return "\n".join([f"{rel} lines {start}–{shown} of {total} ({status})", *rows, *more])


# ---------------------------------------------------------------- search

def _around(line: str, at: int, length: int) -> str:
    """The line, or of a long one SEARCH_CONTEXT_CHARS around the hit at `at`, with … where it is cut."""
    if len(line) <= SEARCH_CONTEXT_CHARS:
        return line.strip()
    first = max(0, min(at - max(0, SEARCH_CONTEXT_CHARS - length) // 2, len(line) - SEARCH_CONTEXT_CHARS))
    last = first + SEARCH_CONTEXT_CHARS
    return f"{'…' if first else ''}{line[first:last]}{'…' if last < len(line) else ''}"


def search(project: Project, paths: AppPaths, query: str) -> str:
    """Case-insensitive substring match. Never a regular expression: one can hold the interpreter for
    good on a long line."""
    needle = query.lower()
    drafts = _drafts(paths, project)
    hits: list[str] = []
    more = False
    files = {n.path: n.size for n in text_files(project)}
    for d in list_drafts(paths, project.id):  # a file only a window has (not saved yet) is searched too
        if d.rel_path not in files and not (Path(project.path) / d.rel_path).exists():
            files[d.rel_path] = None
    # The agent named no file: a cloud-only one is not downloaded for it (spec Global Constraint).
    cloud = {rel for rel in files if _key(rel) not in drafts and is_cloud_only(Path(project.path) / rel)}
    for rel, size in sorted(files.items()):
        if rel in cloud or (size is not None and size > MAX_SEARCH_FILE_BYTES):
            continue
        text = _live_text(project, rel, drafts)
        for n, line in enumerate(_lines(text or ""), 1):
            at = line.lower().find(needle)
            if at >= 0:
                if len(hits) == MAX_SEARCH_HITS:
                    more = True
                    break
                hits.append(f"{rel}:{n}: {_around(line, at, len(needle))}")
        if more:
            break
    out = hits or ["No matches."]
    if more:
        out.append("… more matches not shown, narrow the search")
    if cloud:
        out.append("1 file only in OneDrive was not searched." if len(cloud) == 1
                   else f"{len(cloud)} files only in OneDrive were not searched.")
    return "\n".join(out)


# ---------------------------------------------------------------- changes

def _current_texts(project: Project, paths: AppPaths,
                   extra: tuple[str, ...] = ()) -> tuple[dict[str, str], set[str]]:
    """(the live text of each trackable file, every tracked file that still exists). `extra` are files the
    session read that are not project text files (a .aux, an .svg, a draft with no file on disk yet).
    A cloud-only file without a draft has no text here: reading it would download it."""
    drafts = _drafts(paths, project)
    nodes = sorted(text_files(project), key=lambda n: n.path)
    sizes = {n.path: n.size for n in nodes}
    present = set(sizes)
    for rel in extra:
        if rel in sizes:
            continue
        try:
            sizes[rel] = (Path(project.path) / rel).stat().st_size  # so the size cap applies to these too
        except OSError:
            if _key(rel) not in drafts:
                continue  # gone
            sizes[rel] = None  # a draft with no file yet
        present.add(rel)
    texts: dict[str, str] = {}
    total = 0
    for rel, size in sorted(sizes.items()):
        if _key(rel) not in drafts and (
                (size is not None and size > MAX_SNAPSHOT_FILE_BYTES) or is_cloud_only(Path(project.path) / rel)):
            continue  # a cloud-only file is never downloaded for a snapshot the agent did not ask for
        text = _live_text(project, rel, drafts)
        if text is None or len(text.encode("utf-8", errors="replace")) > MAX_SNAPSHOT_FILE_BYTES:
            continue
        if total + len(text) > MAX_SNAPSHOT_TOTAL_BYTES:
            continue
        texts[rel] = text
        total += len(text)
    return texts, present


def snapshot_project(session: AgentSession, project: Project, paths: AppPaths) -> None:
    """At registration: what `changes` reports against."""
    texts, _ = _current_texts(project, paths)
    with _changes_lock:
        session.snapshots = texts


def _file_diff(rel: str, old: str | None, new: str) -> list[str]:
    if old is None:
        lines = _lines(new)
        return [f"{rel} new file ({len(lines)} lines)", *_numbered(lines, 1)]
    a, b = _lines(old), _lines(new)
    head = 0  # the common first and last lines are skipped: most edits touch a small middle
    while head < min(len(a), len(b)) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < min(len(a), len(b)) - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    a, b = a[head:len(a) - tail], b[head:len(b) - tail]
    if len(a) + len(b) > MAX_DIFF_WORK_LINES:  # SequenceMatcher is quadratic on repetitive lines
        return [f"{rel}: rewritten ({max(len(a), len(b))} lines changed), read it again"]
    out: list[str] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        j1, j2 = j1 + head, j2 + head
        if tag == "delete":
            out.append(f"- {i2 - i1} line(s) removed after line {j1}")
            continue
        out.append(f"{'+' if tag == 'insert' else '~'} lines {j1 + 1}–{j2} "
                   f"{'added' if tag == 'insert' else f'changed (was {i2 - i1} lines)'}")
        out += _numbered(b[j1 - head:j2 - head], j1 + 1)
    return [rel, *out] if out else []


def changes(session: AgentSession, project: Project, paths: AppPaths, since: int | None) -> tuple[str, int]:
    """(the changed line ranges since the session's last look, the new cursor). The cursor counts the
    calls: a `since` that is not the latest one still gets everything since the last call."""
    with _changes_lock:
        old = dict(session.snapshots)  # the strings are shared, not copied
    current, present = _current_texts(project, paths, tuple(old))
    out: list[str] = []
    for rel in sorted(set(old) | set(current)):  # diffing runs outside the lock
        if rel not in current:
            if rel not in present:
                out.append(f"{rel} deleted")
            elif is_cloud_only(Path(project.path) / rel):
                out.append(f"{rel} is only in OneDrive, not followed.")
            else:
                out.append(f"{rel} is too large to follow")
        elif rel not in old:
            out += _file_diff(rel, None, current[rel])
        elif old[rel] != current[rel]:
            out += _file_diff(rel, old[rel], current[rel])
    with _changes_lock:
        stale = since is not None and since != session.cursor
        # A `read` that ran since the snapshot was taken is newer than anything computed here: keep it.
        current.update({rel: text for rel, text in session.snapshots.items() if old.get(rel) is not text})
        session.snapshots = current
        session.cursor += 1
        cursor = session.cursor
    if len(out) > MAX_DIFF_LINES:
        out = [*out[:MAX_DIFF_LINES], "… more changes not shown, read the files"]
    text = "\n".join(out) if out else "No changes."
    if stale:
        text = f"(that cursor was not the latest: showing the changes since your last check)\n{text}"
    return text, cursor


# ---------------------------------------------------------------- problems and log

def problems_text(build, problems: list) -> str:
    head = (f"Build {build.status} ({build.root}, {build.engine}): "
            f"{build.error_count} errors, {build.warning_count} warnings")
    rows = []
    for p in problems[:MAX_PROBLEMS]:
        where = "-" if p.file is None else p.file if p.line is None else f"{p.file}:{p.line}"
        rows.append(f"{where} {p.severity} {' '.join(p.message.split())[:MAX_LINE_CHARS]}")
    if len(problems) > MAX_PROBLEMS:
        rows.append(f"… and {len(problems) - MAX_PROBLEMS} more")
    return "\n".join([head, *rows])


MAX_COMPILE_REPLY_CHARS = 1500  # spec 6.4
MAX_COMPILE_PROBLEMS = 8


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def compile_reply(build, problems: list, notes: tuple[str, ...] = ()) -> str:
    """The compile tool's reply: a status line, then the top problems (the store lists errors first) as
    `file:line message`, then `notes`, all within MAX_COMPILE_REPLY_CHARS (the problems give way)."""
    errors, warnings = _plural(build.error_count, "error"), _plural(build.warning_count, "warning")
    if build.status in ("succeeded", "succeeded_with_warnings"):
        seconds = ""
        if build.started_at and build.finished_at:
            took = datetime.fromisoformat(build.finished_at) - datetime.fromisoformat(build.started_at)
            seconds = f" in {took.total_seconds():.1f} s"
        head = f"Built{seconds} · {errors} · {warnings}"
    elif build.status == "timed_out":
        head = f"Timed out · {errors}"
    elif build.status == "cancelled":
        head = "Cancelled"
    else:
        head = f"Failed · {errors}"
    rows = []
    for p in problems[:MAX_COMPILE_PROBLEMS]:
        where = "-" if p.file is None else p.file if p.line is None else f"{p.file}:{p.line}"
        rows.append(f"{where} {' '.join(p.message.split())[:MAX_LINE_CHARS]}")
    if len(problems) > MAX_COMPILE_PROBLEMS:
        rows.append(f"… and {len(problems) - MAX_COMPILE_PROBLEMS} more (use problems)")
    tail = "".join(f"\n{n}" for n in notes)
    text = "\n".join([head, *rows])
    room = MAX_COMPILE_REPLY_CHARS - len(tail)
    return (text if len(text) <= room else text[:room - 1] + "…") + tail


def log_window(name: str, text: str, around: str, first_line: int = 1) -> str:
    """`text` holds the log from line `first_line` on (the head of a big log is not needed for a tail)."""
    lines = _lines(text)
    total = first_line - 1 + len(lines)
    if not lines:
        return f"{name} is empty"
    if around == "tail":
        start = max(first_line, total - MAX_LOG_LINES + 1)
    else:
        start = max(first_line, int(around) - MAX_LOG_LINES // 2)
    stop = min(total, start + MAX_LOG_LINES - 1)
    start = max(first_line, stop - MAX_LOG_LINES + 1)
    return "\n".join([f"{name} lines {start}–{stop} of {total}",
                      *_numbered(lines[start - first_line:stop - first_line + 1], start)])
