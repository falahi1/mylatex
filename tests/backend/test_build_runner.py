import os
import re
import subprocess
import sys
import threading
import time

import pytest

from studio.build import runner
from studio.build.command import CompileCommand
from studio.build.runner import parse_pass, run_build


def command(tmp_path, code):
    return CompileCommand([sys.executable, "-c", code], tmp_path, dict(os.environ), tmp_path, "main")


def test_streams_output_and_returns_exit_code(tmp_path):
    lines = []
    o = run_build(command(tmp_path, "print('a',flush=True); print('b',flush=True); raise SystemExit(2)"), 30, 512, lines.append, threading.Event())
    assert (o.reason, o.exit_code) == ("exited", 2) and [l.strip() for l in lines] == ["a", "b"]


def test_timeout_kills_process(tmp_path):
    t = time.time()
    o = run_build(command(tmp_path, "import time; time.sleep(60)"), 1, 512, lambda l: None, threading.Event())
    assert o.reason == "timeout" and time.time() - t < 15


def test_cancel_kills_process(tmp_path):
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    t = time.time()
    o = run_build(command(tmp_path, "import time; time.sleep(60)"), 30, 512, lambda l: None, cancel)
    assert o.reason == "cancelled" and time.time() - t < 15


def test_font_cache_message_extends_the_timeout(tmp_path):
    code = "import time; print('luaotfload | db : This can take several minutes; please be patient.', flush=True); time.sleep(5); print('done', flush=True)"
    lines = []
    o = run_build(command(tmp_path, code), 3, 512, lines.append, threading.Event())
    assert o.reason == "exited" and any("done" in l for l in lines)


def test_memory_is_reported(tmp_path):
    o = run_build(command(tmp_path, "b = bytearray(600*1024*1024)"), 30, 256, lambda l: None, threading.Event())
    assert o.reason == "memory"


def test_output_callback_error_does_not_leak_the_process(tmp_path):
    def boom(line):
        raise RuntimeError("x")
    # about 2 MB, far more than the pipe buffer: if the drain stopped, the child would block until the timeout
    code = "for i in range(50000): print('y'*40)"
    t = time.time()
    o = run_build(command(tmp_path, code), 10, 512, boom, threading.Event())
    assert o.reason == "exited" and time.time() - t < 8


def test_parse_pass():
    assert parse_pass("Run number 2 of rule 'pdflatex'") == ("pdflatex", 2)
    assert parse_pass("hello") is None


@pytest.mark.parametrize("line,expected", [
    ("Run number 1 of rule 'pdflatex'", ("pdflatex", 1)),
    ("Run number 3 of rule 'xelatex'", ("xelatex", 3)),
    ("Run number 2 of rule 'lualatex'", ("lualatex", 2)),
    ("Run number 1 of rule 'biber C:/work/out_biber/main'", ("biber", 1)),
    ("Run number 1 of rule 'bibtex C:/work/out bibtex/main'", ("bibtex", 1)),
    ("Run number 1 of rule 'biber C:/work/it's here/main'", ("biber", 1)),
    ("main.tex:3: Run number 9 of rule 'fake'", None),
])
def test_parse_pass_real_shapes(line, expected):
    assert parse_pass(line) == expected


def test_font_cache_message_extends_only_once(tmp_path, monkeypatch):
    # extension patched to 3 s: the first message moves the 2 s deadline to ~3 s, a second one at 1 s
    # (if honoured) would move it to ~4 s; the child sleeps until 20 s, so either way it times out,
    # but only an ignored second message gives a total under 3.8 s
    monkeypatch.setattr(runner, "FONT_CACHE_TIMEOUT_S", 3)
    msg = "print('This can take several minutes', flush=True)"
    code = f"import time; {msg}; time.sleep(1.5); {msg}; time.sleep(20)"
    t = time.time()
    o = run_build(command(tmp_path, code), 2, 512, lambda l: None, threading.Event())
    assert o.reason == "timeout" and time.time() - t < 4.3


def test_font_cache_message_never_shortens_a_longer_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "FONT_CACHE_TIMEOUT_S", 1)
    code = "import time; print('can take several minutes', flush=True); time.sleep(4); print('done', flush=True)"
    lines = []
    o = run_build(command(tmp_path, code), 60, 512, lines.append, threading.Event())
    assert o.reason == "exited" and any("done" in l for l in lines)


def test_high_peak_with_exit_zero_is_not_memory(tmp_path, monkeypatch):
    monkeypatch.setattr("studio.build.jobobject.JobProcess.memory_limit_hit", lambda self: True)
    o = run_build(command(tmp_path, "print('ok')"), 30, 512, lambda l: None, threading.Event())
    assert (o.reason, o.exit_code) == ("exited", 0)


def test_failed_run_with_high_peak_is_memory(tmp_path, monkeypatch):
    monkeypatch.setattr("studio.build.jobobject.JobProcess.memory_limit_hit", lambda self: True)
    o = run_build(command(tmp_path, "raise SystemExit(1)"), 30, 512, lambda l: None, threading.Event())
    assert o.reason == "memory"


def _alive(pid):
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
    return str(pid) in out


def test_grandchild_holding_the_pipe_after_parent_exit(tmp_path):
    code = ("import subprocess, sys, os, time\n"
            "subprocess.Popen([sys.executable, '-c', 'import os,time; print(\"GC\", os.getpid(), flush=True); time.sleep(60)'],"
            " stdout=sys.stdout, stderr=sys.stderr)\n"
            "time.sleep(1.5)\n")
    lines = []
    t = time.time()
    o = run_build(command(tmp_path, code), 30, 512, lines.append, threading.Event())
    assert o.reason == "exited" and time.time() - t < 15
    pid = int(next(re.search(r"GC (\d+)", l).group(1) for l in lines if "GC" in l))
    time.sleep(0.3)
    assert not _alive(pid)


def test_non_utf8_output_is_replaced(tmp_path):
    lines = []
    code = "import sys; sys.stdout.buffer.write(b'caf\\xe9 ok\\n'); sys.stdout.flush()"
    o = run_build(command(tmp_path, code), 30, 512, lines.append, threading.Event())
    assert o.reason == "exited" and lines == ["caf\ufffd ok\n"]


def test_start_failure_raises_and_leaks_nothing(tmp_path):
    cmd = CompileCommand(["definitely-not-a-real-tool-xyz"], tmp_path, dict(os.environ), tmp_path, "main")
    before = threading.active_count()
    with pytest.raises(OSError):
        run_build(cmd, 30, 512, lambda l: None, threading.Event())
    assert threading.active_count() == before


def test_cancel_already_set_does_not_start_the_process(tmp_path):
    marker = tmp_path / "ran.txt"
    cancel = threading.Event()
    cancel.set()
    code = f"open(r'{marker}', 'w').close()"
    o = run_build(command(tmp_path, code), 30, 512, lambda l: None, cancel)
    time.sleep(0.5)
    assert (o.reason, o.exit_code) == ("cancelled", None) and not marker.exists()


def test_overlong_line_is_delivered_in_bounded_chunks(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "MAX_LINE_CHARS", 1000)
    lines = []
    o = run_build(command(tmp_path, "print('z' * 5000)"), 30, 512, lines.append, threading.Event())
    assert o.reason == "exited" and max(len(l) for l in lines) <= 1000 and sum(len(l) for l in lines) == 5001


def test_blocking_callback_does_not_defeat_the_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "READER_JOIN_S", 1)
    release = threading.Event()
    threading.Timer(10, release.set).start()  # safety net so a regression fails instead of hanging
    t = time.time()
    try:
        o = run_build(command(tmp_path, "print('x', flush=True); import time; time.sleep(60)"), 1, 512,
                      lambda l: release.wait(), threading.Event())
        elapsed = time.time() - t
    finally:
        release.set()
    assert o.reason == "timeout" and elapsed < 6


def test_slow_callback_does_not_defeat_cancel(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "READER_JOIN_S", 1)
    cancel = threading.Event()
    threading.Timer(1.0, cancel.set).start()
    code = "import sys, time\nfor i in range(100000): print(i)\nsys.stdout.flush()\ntime.sleep(60)"
    t = time.time()
    o = run_build(command(tmp_path, code), 60, 512, lambda l: time.sleep(0.02), cancel)
    assert o.reason == "cancelled" and time.time() - t < 8


def test_pipe_handle_held_outside_the_job_does_not_hang(tmp_path, monkeypatch):
    """A process outside the job holds a duplicate of the pipe's write end, so the reader can't reach EOF."""
    monkeypatch.setattr(runner, "READER_JOIN_S", 1)
    helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                              creationflags=subprocess.CREATE_NO_WINDOW)
    dup = ("import ctypes, msvcrt\nfrom ctypes import wintypes as w\n"
           "k = ctypes.WinDLL('kernel32', use_last_error=True)\n"
           "k.OpenProcess.restype = w.HANDLE\nk.GetCurrentProcess.restype = w.HANDLE\n"
           "k.DuplicateHandle.argtypes = [w.HANDLE, w.HANDLE, w.HANDLE, ctypes.POINTER(w.HANDLE), w.DWORD, w.BOOL, w.DWORD]\n"
           f"t = k.OpenProcess(0x40, False, {helper.pid})\nout = w.HANDLE()\n"
           "k.DuplicateHandle(k.GetCurrentProcess(), msvcrt.get_osfhandle(1), t, ctypes.byref(out), 0, False, 2)\n"
           "print('dup', flush=True)\n")
    result = {}

    def go():
        t = time.time()
        result["o"] = run_build(command(tmp_path, dup), 30, 512, lambda l: None, threading.Event())
        result["dt"] = time.time() - t

    th = threading.Thread(target=go, daemon=True)
    try:
        th.start()
        th.join(10)
        assert not th.is_alive(), "run_build hung on a pipe held outside the job"
        assert result["o"].reason == "exited" and result["dt"] < 8
    finally:
        helper.kill()
        helper.wait()
        th.join(10)
