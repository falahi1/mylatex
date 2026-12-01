"""Run one compile: stream output, enforce timeout and memory limit, honour cancel."""
from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from studio.build.command import CompileCommand
from studio.build.jobobject import JobProcess

FONT_CACHE_TIMEOUT_S = 900  # [A] assumed upper bound for building the luaotfload font cache
_FONT_CACHE_MARKER = "can take several minutes"  # [T] luaotfload's message
_POLL_S = 0.1
# Bibliography rules read "Run number 1 of rule 'biber C:/path/main'": keep the first word only.
_PASS_RE = re.compile(r"Run number (\d+) of rule '(\S+)[^']*'")
READER_JOIN_S = 3.0  # how long to wait for the reader after the process tree is dead, then abandon it
MAX_LINE_CHARS = 1 << 20  # a line without a newline is delivered in chunks of at most this size


@dataclass
class RunOutcome:
    reason: Literal["exited", "timeout", "memory", "cancelled"]
    exit_code: int | None


def parse_pass(line: str) -> tuple[str, int] | None:
    """(tool, pass number) from latexmk's "Run number N of rule 'tool'", else None."""
    m = _PASS_RE.match(line)
    return (m.group(2), int(m.group(1))) if m else None


def run_build(cmd: CompileCommand, timeout_s: float, memory_mb: int,
              on_output: Callable[[str], None], cancel: threading.Event) -> RunOutcome:
    """Run the compile to the end, a timeout or a cancel and kill the whole process tree.

    Start failures (missing tool, bad cwd, Job Object errors) raise OSError with nothing left running;
    the caller reports them as infrastructure errors. A reader that does not finish within
    READER_JOIN_S of the kill (blocked callback, pipe held outside the job) is abandoned, not awaited.
    """
    if cancel.is_set():
        return RunOutcome("cancelled", None)
    proc = JobProcess.start(cmd.argv, cmd.cwd, cmd.env, memory_mb)
    deadline = [time.monotonic() + timeout_s]
    extended = [False]
    stop = threading.Event()

    def read() -> None:
        def next_line() -> str:
            try:
                return proc.stdout.readline(MAX_LINE_CHARS)
            except ValueError:  # abandoned reader, pipe closed under it
                return ""

        for line in iter(next_line, ""):
            if stop.is_set():
                return
            if _FONT_CACHE_MARKER in line and not extended[0]:
                extended[0] = True
                # never shorten a longer user timeout
                deadline[0] = max(deadline[0], time.monotonic() + FONT_CACHE_TIMEOUT_S)
            try:
                on_output(line)
            except Exception:
                pass  # a broken consumer must not stop the drain, or the child blocks on a full pipe

    reader = threading.Thread(target=read, name="build-output", daemon=True)
    try:
        reader.start()
        while True:
            code = proc.wait(_POLL_S)
            if code is not None:
                reason = "exited"
                break
            if cancel.is_set():
                reason, code = "cancelled", None
                break
            if time.monotonic() >= deadline[0]:
                reason, code = "timeout", None
                break
        proc.kill_tree()  # also ends children still holding the pipe, so the reader reaches EOF
        reader.join(READER_JOIN_S)
        if reason == "exited" and code != 0 and proc.memory_limit_hit():
            reason = "memory"
        return RunOutcome(reason, code)
    finally:
        proc.kill_tree()
        stop.set()
        if reader.is_alive():
            reader.join(READER_JOIN_S)
        if reader.is_alive():
            # Closing the pipe waits for the reader's buffer lock, so it would block here as well. Let a
            # daemon thread do it; the one handle lives until the reader ends.
            threading.Thread(target=proc.close, name="build-close", daemon=True).start()
        else:
            proc.close()
