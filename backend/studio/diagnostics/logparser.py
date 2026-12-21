"""Parse a TeX engine .log into Problems.

Pipeline: truncate -> rejoin wrapped LuaTeX lines -> walk the lines that can matter, tracking the file
stack from parentheses (the idea LaTeX Workshop uses: a "(" that doesn't open a file still pushes, so
its ")" doesn't pop a real file) -> classify each message -> de-duplicate.

Only lines containing one of a few characters or words are looked at (a regex finds them), so a
huge log of plain text is skipped at C speed. Message blocks (an error with its context, a warning
with its continuation lines, an overfull box with its display) are read as a unit and are not
scanned for parentheses, because their text is free-form.

`cwd_name` is accepted for the interface in the plan; paths are returned as the log spells them.
"""
import re

from studio.diagnostics.problems import Problem
from studio.tex.env import INSTALLABLE_EXTENSIONS

_INSTALLABLE = tuple(f".{e}" for e in INSTALLABLE_EXTENSIONS)
MAX_CHARS = 20 * 1024 * 1024
LUA_WRAP_WIDTHS = (79, 80)  # real LuaLaTeX logs wrap file-name lines at 79 and error lines at 80
_MAX_BLOCK_LINES = 40
_CONTEXT_LOOKAHEAD = 12
_EXCERPT_CHARS = 600

_CANDIDATE = re.compile(r"[()!]|Warning|rfull|==>|:\d|Runaway")
_ERR_PREFIX = re.compile(r"(?P<file>(?:[A-Za-z]:)?[^:]*?):(?P<line>\d{1,9}): (?P<msg>.*)")
_PATH_LIKE = re.compile(r"(?:\.{1,2}[\\/]|[A-Za-z]:[\\/]|/)")
_EXTENSION = re.compile(r"\.[A-Za-z][A-Za-z0-9]*$")
_SPACELESS_NAME = re.compile(r"\S+\.[A-Za-z][A-Za-z0-9]*")
# Text after "(" up to the first ".ext" followed by whitespace, ")" or the end of the line. It may hold
# spaces and one level of balanced parentheses ("ch (final)/a(1).tex"). The extension must start with a
# letter, so "version 1.2" is not a file. The length bound keeps the scan of a line linear.
_FILE_NAME = re.compile(r"(?=[^\s\"(\[])(?:[^()]|\([^()]*\)){1,400}?\.[A-Za-z][A-Za-z0-9]*(?=\s|\)|$)")
# What a wrapped continuation can't start with: a file open ("(./x", " (./x"), a message header
# ("LaTeX Warning:", "Package foo Error:"), an error context ("l.3 ") or a path-prefixed error.
_NEW_LINE_START = re.compile(
    r"(?:\s?\((?=\"|\./|\.\./|/|[A-Za-z]:[\\/])"
    r"|(?:LaTeX (?:Font )?|(?:Package|Class) \S+ )(?:Warning|Error|Info)\b"
    r"|l\.\d+(?: |$)"
    r"|(?:\.{1,2}/|[A-Za-z]:[\\/]).*:\d+: )")
_RUNAWAY = re.compile(r"Runaway (?:argument|definition|preamble|text)\?")
_WARNING = re.compile(r"(?:LaTeX (?P<font>Font )?|(?:Package|Class) (?P<pkg>\S+) )Warning: (?P<msg>.*)")
_INFO = re.compile(r"(?:Package|Class) \S+ Info:")
_BOX = re.compile(r"(?:Over|Under)full \\[hv]box ")
_CONTINUATION_LINE = re.compile(r"\([^()/\\\s][^()/\\]*\) {2,}")  # "(foo)" and spaces: \MessageBreak
_CONTINUATION = re.compile(r"\s|" + _CONTINUATION_LINE.pattern)
_PACKAGE_PREFIX = re.compile(r"\([^()/\\\s][^()/\\]*\) *")
_STATS_LINE = re.compile(r" +\d")
_PAREN = re.compile(r"[()]")
# Line numbers have at most 9 digits: longer digit strings aren't line numbers, and int() on
# thousands of digits raises ValueError.
_ON_LINE = re.compile(r"on input line (\d{1,9})(?!\d)")
_CONTEXT_LINE = re.compile(r"l\.(\d{1,9})(?!\d) ?(.*)")
_LAST_MACRO = re.compile(r"(\\[A-Za-z@]+|\\.)\s*$")
_BOX_LINES = re.compile(r"(?:at lines (\d{1,9})(?!\d)--|detected at line (\d{1,9})(?!\d))")
_NOT_FOUND = re.compile(r"File `([^']+)' not found")
_CANT_FIND = re.compile(r"I can't find file `([^']+)'")
_CANT_WRITE = re.compile(r"I can't write on file `([^']+)'?")  # LuaLaTeX may wrap the name past the quote [T]
# fontspec: "...requires either XeTeX or LuaTeX"; unicode-math 0.8r: "Error: Cannot be run with pdftex!" [T]
_NEEDS_XETEX = re.compile(r"(fontspec|unicode-math)\b(?:.*requires either XeTeX or| Error: Cannot be run with pdftex)")
_RUNSYSTEM = re.compile(r"runsystem\((?P<cmd>.*)\)\.\.\.disabled")
_STATS_HEADER = "Here is how much of TeX's memory you used:"
_NO_END = "*** (job aborted, no legal \\end found)"


def _normalise_path(path: str) -> str:
    path = path.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def _begins_new_line(line: str) -> bool:
    """True if `line` can't be the tail of a wrapped line: it is empty or starts a message, an error
    context, a file open or close, or the fatal-error line."""
    return (line == "" or line.startswith(("!", "Overfull", "Underfull", "Runaway", ")"))
            or line.lstrip().startswith("==>") or _NEW_LINE_START.match(line) is not None)


def _rejoin_wrapped(text: str) -> str:
    """Join a physical line of a wrapped width with the next one, repeatedly.

    The width test is on the latest segment, not the joined line, so lines wrapped three or more
    times are rebuilt. A line that is exactly as wide by chance is not joined to what clearly
    starts a new line (see _begins_new_line); statistics lines (" 35i,0n,...") are never joined.
    """
    lines = text.split("\n")
    out, i = [], 0
    while i < len(lines):
        line = seg = lines[i]
        while (len(seg) in LUA_WRAP_WIDTHS and i + 1 < len(lines) and not _STATS_LINE.match(seg)
               and not _begins_new_line(lines[i + 1])):
            i += 1
            seg = lines[i]
            line += seg
        out.append(line)
        i += 1
    return "\n".join(out)


def _open_token(line: str, start: int) -> str | None:
    """The file named after the "(" before `start`, or None if that parenthesis doesn't open a file.

    Quoted names end at the closing quote; others are matched by _FILE_NAME. pdfLaTeX prints files
    below the root without "./" and with spaces and parentheses unquoted ("(chapter (1).tex").
    """
    if line.startswith('"', start):
        end = line.find('"', start + 1)
        token = line[start + 1:end if end >= 0 else len(line)]
        return _normalise_path(token) if token else None
    m = _FILE_NAME.match(line, start)
    return _normalise_path(m.group()) if m else None


def _opens_or_closes_file(line: str) -> bool:
    """A line that starts with a file open or close or a page marker. A "(foo)" and spaces
    MessageBreak continuation is not one. Real file opens have at most one leading space."""
    return line.startswith((")", "[", "(", " (")) and _CONTINUATION_LINE.match(line) is None


def _name_is_believable(m, stack: list[str | None]) -> bool:
    name = m["file"]
    return bool(_PATH_LIKE.match(name) or _normalise_path(name) in stack
                or _SPACELESS_NAME.fullmatch(name) or ("/" in name and _EXTENSION.search(name)))


def _context_confirms(text: str, line_end: int, number: int, stack: list[str | None]) -> bool:
    """True if the first `l.N` line after `line_end` has N == number, looking ahead a few lines and not
    past another message or a file open or close (which would belong to something else)."""
    pos = line_end + 1
    for _ in range(_CONTEXT_LOOKAHEAD):
        if pos >= len(text):
            break
        end = text.find("\n", pos)
        end = len(text) if end < 0 else end
        line = text[pos:end]
        m = _CONTEXT_LINE.match(line)
        if m:
            return int(m.group(1)) == number
        other = _ERR_PREFIX.fullmatch(line)
        if (line.startswith("!") or _WARNING.fullmatch(line) or _BOX.match(line) or _opens_or_closes_file(line)
                or (other and _name_is_believable(other, stack))):
            break
        pos = end + 1
    return False


def _prefix_match(line: str, stack: list[str | None], text: str, line_end: int):
    """Match a `file:line: message` line, if the file part is believable as a file.

    A name that looks like a file, or is an open file, is accepted. Any other name is accepted only
    if the error's own `l.N` context line follows with the same number (TeX prints it for these
    errors; prose almost never has it).
    """
    m = _ERR_PREFIX.fullmatch(line)
    if not m:
        return None
    if _name_is_believable(m, stack) or _context_confirms(text, line_end, int(m["line"]), stack):
        return m
    return None


def _track_parentheses(line: str, stack: list[str | None]) -> None:
    for m in _PAREN.finditer(line):
        if m.group() == ")":
            if stack:
                stack.pop()
        else:
            stack.append(_open_token(line, m.end()))


def _current_file(stack: list[str | None]) -> str | None:
    for entry in reversed(stack):
        if entry is not None:
            return entry
    return None


def _starts_message(line: str, stack, text: str, line_end: int) -> bool:
    return (line.startswith("!") or line.lstrip().startswith("==>") or _WARNING.fullmatch(line) is not None
            or _BOX.match(line) is not None or _RUNAWAY.match(line) is not None
            or _prefix_match(line, stack, text, line_end) is not None)


def _block(text: str, line_end: int, stack, accept) -> tuple[list[str], int]:
    """Lines after the one ending at `line_end` while `accept(line)` holds, stopping at an empty line
    or at the start of the next message."""
    lines, pos = [], line_end + 1
    while pos < len(text) and len(lines) < _MAX_BLOCK_LINES:
        end = text.find("\n", pos)
        end = len(text) if end < 0 else end
        line = text[pos:end]
        if line == "" or line == _STATS_HEADER or _starts_message(line, stack, text, end) or not accept(line):
            break
        lines.append(line)
        pos = end + 1
    return lines, pos


def _error_block(text: str, line_end: int, stack) -> tuple[list[str], int]:
    """The lines that belong to an error: help text, the `l.N` context and its help text.

    LaTeX prints help text before the context for `LaTeX Error:` and after it for primitive errors,
    so one blank line before the context is allowed. A `\\MessageBreak` continuation ("(foo)" and
    spaces) belongs to the error. Reading stops at the next message (including the fatal-error line),
    at a line that opens a file ("(" or " (") or closes one or a page, at TeX's memory statistics,
    at the second blank line before the context, or at the first one after it. A line of spaces is
    blank too, except right after a line of text, where it is the second half of a context pair
    ("<*> main.tex" and the spaces under it).
    """
    lines, pos, seen_context, blank = [], line_end + 1, False, 0
    while pos < len(text) and len(lines) < _MAX_BLOCK_LINES:
        end = text.find("\n", pos)
        end = len(text) if end < 0 else end
        line = text[pos:end]
        if _starts_message(line, stack, text, end):
            break
        if _opens_or_closes_file(line) or line == _STATS_HEADER:
            break
        if line == "" or (not line.strip() and (seen_context or not lines or not lines[-1].strip())):
            blank += 1
            if seen_context or blank > 1:
                break
        else:
            if not seen_context and _CONTEXT_LINE.match(line):
                seen_context = True
                lines.append(line)
                pos = end + 1
                end = text.find("\n", pos)  # the rest of the source line
                end = len(text) if end < 0 else end
                if pos < len(text) and text[pos:end] != "" and not _starts_message(text[pos:end], stack, text, end):
                    lines.append(text[pos:end])
                    pos = end + 1
                continue
        lines.append(line)
        pos = end + 1
    return lines, pos


def _classify_error(msg: str, file: str | None, line: int | None, excerpt: str) -> Problem:
    if "==> Fatal error occurred" in msg:
        return Problem("error", "fatal", file, line, msg.lstrip("= >").strip(), excerpt)
    if (m := _CANT_WRITE.search(msg)):
        name = m.group(1)
        if _PATH_LIKE.match(name) and not name.startswith("./"):
            # MiKTeX refuses \openout outside the working and output folders and prints the same
            # message as for a held file [T]; an absolute or ../ name is that refusal, not a lock.
            return Problem("warning", "write_blocked", file, line, msg, excerpt, {"file": name})
        return Problem("error", "locked_output", file, line, msg, excerpt, {"file": name})
    if (m := _NOT_FOUND.search(msg)):
        name = m.group(1)
        # Every kind of file the install action accepts, so that it can be offered.
        category = "missing_package" if name.lower().endswith(_INSTALLABLE) else "missing_file"
        return Problem("error", category, file, line, msg, excerpt, {"file": name})
    if (m := _CANT_FIND.search(msg)):
        return Problem("error", "missing_file", file, line, msg, excerpt, {"file": m.group(1)})
    if (m := _NEEDS_XETEX.search(msg)):
        return Problem("error", "engine_unsupported", file, line, msg, excerpt, {"package": m.group(1)})
    return Problem("error", "latex_error", file, line, msg, excerpt)


def _context(block: list[str]) -> tuple[int | None, str]:
    """Line number and source text from the first `l.N text` line of an error block."""
    for text in block:
        m = _CONTEXT_LINE.match(text)
        if m:
            return int(m.group(1)), m.group(2)
    return None, ""


def _star_file(block: list[str]) -> str | None:
    """The file named on the "<*>" context line (the command line, so the root file), or None if TeX
    cut the line short ("<*> ...") or it holds something other than a file name."""
    for text in block:
        if text.startswith("<*>"):
            name = text[3:].strip().strip('"')
            if name.startswith("...") or "\\" in name or not _EXTENSION.search(name):
                return None
            return _normalise_path(name)
    return None


def _error(header: str, block: list[str], stack, prefix_match) -> Problem:
    excerpt = "\n".join([header, *block])[:_EXCERPT_CHARS]
    context_line, context_text = _context(block)
    if prefix_match:
        file, line = _normalise_path(prefix_match["file"]), int(prefix_match["line"])
        msg = prefix_match["msg"].strip()
    else:
        file, line = _current_file(stack), context_line
        msg = header[1:].strip() or "Unknown error"
    if msg == "Emergency stop." and _NO_END in block:
        return Problem("error", "missing_end_document", _star_file(block), None,
                       "The file ended before \\end{document}.", excerpt)
    if msg.startswith("Undefined control sequence") and (m := _LAST_MACRO.search(context_text)):
        msg = f"{msg.rstrip('.')}: {m.group(1)}"
    return _classify_error(msg, file, line, excerpt)


def _warning(match, block: list[str], stack, header: str) -> Problem:
    parts = [match["msg"].strip(), *(_PACKAGE_PREFIX.sub("", b.strip(), 1) for b in block)]
    msg = " ".join(p for p in parts if p)
    on_line = _ON_LINE.findall(msg)
    line = int(on_line[-1]) if on_line else None
    excerpt = "\n".join([header, *block])[:_EXCERPT_CHARS]
    file = _current_file(stack)
    if match["font"]:
        return Problem("warning", "font", file, line, msg, excerpt)
    if match["pkg"]:
        return Problem("warning", "package_warning", file, line, msg, excerpt, {"package": match["pkg"]})
    ref = re.match(r"(Reference|Citation) [`']", msg)  # biblatex prints straight quotes [T]
    category = {"Reference": "undefined_reference", "Citation": "undefined_citation"}.get(
        ref.group(1) if ref and "undefined" in msg else "", "latex_warning")
    return Problem("warning", category, file, line, msg, excerpt)


def parse_log(text: str, engine: str, cwd_name: str = "") -> list[Problem]:
    text = text[:MAX_CHARS]
    if "\r" in text:
        text = text.replace("\r\n", "\n")
    if engine == "lualatex":
        text = _rejoin_wrapped(text)

    problems: list[Problem] = []
    seen: set[tuple] = set()
    stack: list[str | None] = []

    def add(p: Problem) -> None:
        key = (p.category, p.file, p.line, p.message)
        if key not in seen:
            seen.add(key)
            problems.append(p)

    consumed = 0  # everything before this offset was read as part of a block
    for m in _CANDIDATE.finditer(text):
        if m.start() < consumed:
            continue
        start = text.rfind("\n", 0, m.start()) + 1
        end = text.find("\n", start)
        end = len(text) if end < 0 else end
        line = text[start:end]
        consumed = end + 1

        prefix = _prefix_match(line, stack, text, end)
        if line.startswith("!") or prefix:
            block, consumed = _error_block(text, end, stack)
            add(_error(line, block, stack, prefix))
        elif (w := _WARNING.fullmatch(line)):
            block, consumed = _block(text, end, stack, lambda l: _CONTINUATION.match(l) is not None)
            add(_warning(w, block, stack, line))
        elif _BOX.match(line):  # Overfull is reported; Underfull is read and ignored
            block, consumed = _block(text, end, stack, lambda _l: True)
            nums = _BOX_LINES.search(line)
            first = next((g for g in nums.groups() if g), None) if nums else None
            if line.startswith("Overfull"):
                add(Problem("warning", "overfull", _current_file(stack), int(first) if first else None,
                            line.strip(), "\n".join([line, *block])[:_EXCERPT_CHARS]))
        elif _RUNAWAY.match(line):
            _, consumed = _block(text, end, stack, lambda _l: True)
        elif line.lstrip().startswith("==> Fatal error occurred"):
            add(_classify_error(line.strip(), _current_file(stack), None, line))
        elif (rs := _RUNSYSTEM.search(line)):  # MiKTeX refused a \write18 command
            add(Problem("warning", "shell_escape_blocked", _current_file(stack), None,
                        f"A shell command was blocked: {rs['cmd']}", line, {"command": rs["cmd"]}))
        elif _INFO.match(line):
            _, consumed = _block(text, end, stack, lambda l: _PACKAGE_PREFIX.match(l) is not None)
        else:
            _track_parentheses(line, stack)
    if any(p.severity == "error" and p.category != "fatal" for p in problems):
        # "Fatal error occurred" only repeats that the build failed when an error already says why.
        problems = [p for p in problems if p.category != "fatal"]
    if any(p.category == "engine_unsupported" for p in problems):
        # TeX stops after this package error, which "Emergency stop." only repeats.
        problems = [p for p in problems if p.message != "Emergency stop."]
    return problems
