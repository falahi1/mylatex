"""Record the command line of every process descended from this one, by polling, for tests.

A Toolhelp snapshot gives each process's parent id; NtQueryInformationProcess (ProcessCommandLineInformation)
gives its command line. Polling every few milliseconds sees MiKTeX programs, which run for tens of
milliseconds at least. A process that has already ended when it is first seen is missed, so a test also
reads MiKTeX's own logs (miktex_log_starts), which name every MiKTeX program, its parent and its command line.
"""
import ctypes
import os
import re
import threading
import time
from ctypes import wintypes
from pathlib import Path

# Captured at import (test collection), before the autouse fixture points LOCALAPPDATA at tmp_path.
_REAL_LOCALAPPDATA = os.environ.get("LOCALAPPDATA", "")
_TH32CS_SNAPPROCESS = 0x2
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_ProcessCommandLineInformation = 60


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                ("szExeFile", ctypes.c_wchar * 260)]


class _UNICODE_STRING(ctypes.Structure):
    _fields_ = [("Length", ctypes.c_ushort), ("MaximumLength", ctypes.c_ushort), ("Buffer", ctypes.c_void_p)]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_nt = ctypes.WinDLL("ntdll")
_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
_k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
_k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_nt.NtQueryInformationProcess.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG,
                                          ctypes.POINTER(wintypes.ULONG)]
_nt.NtQueryInformationProcess.restype = ctypes.c_long


def snapshot() -> dict[int, tuple[int, str]]:
    """pid -> (parent pid, image name) of every process now running."""
    h = _k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    out = {}
    try:
        e = _PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(e)
        ok = _k32.Process32FirstW(h, ctypes.byref(e))
        while ok:
            out[e.th32ProcessID] = (e.th32ParentProcessID, e.szExeFile)
            ok = _k32.Process32NextW(h, ctypes.byref(e))
    finally:
        _k32.CloseHandle(h)
    return out


def command_line(pid: int) -> str | None:
    h = _k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        size = wintypes.ULONG(0)
        _nt.NtQueryInformationProcess(h, _ProcessCommandLineInformation, None, 0, ctypes.byref(size))
        if not size.value:
            return None
        buf = ctypes.create_string_buffer(size.value)
        if _nt.NtQueryInformationProcess(h, _ProcessCommandLineInformation, buf, size, ctypes.byref(size)) != 0:
            return None
        us = _UNICODE_STRING.from_buffer(buf)
        return ctypes.wstring_at(us.Buffer, us.Length // 2)
    finally:
        _k32.CloseHandle(h)


def descendants(procs: dict[int, tuple[int, str]], root: int) -> set[int]:
    found, frontier = set(), {root}
    while frontier:
        frontier = {pid for pid, (ppid, _) in procs.items() if ppid in frontier and pid not in found} - {root}
        found |= frontier
    return found


class ProcessTrace:
    """with ProcessTrace() as t: ... ; t.seen maps pid -> (parent image, image, command line)."""

    def __init__(self, interval_s: float = 0.002):
        self.root = os.getpid()
        self.interval_s = interval_s
        self.seen: dict[int, tuple[str, str, str | None]] = {}
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.is_set():
            procs = snapshot()
            for pid in descendants(procs, self.root):
                if pid not in self.seen:
                    ppid, image = procs[pid]
                    parent = procs.get(ppid, (0, "?"))[1]
                    self.seen[pid] = (parent, image, command_line(pid))
            time.sleep(self.interval_s)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(5)


_LOG_START = re.compile(r"^(?P<time>\S+ \S+)Z INFO  (?P<prog>\S+) - this process \((?P<pid>\d+)\) started by "
                        r"(?P<parent>\S+) in directory (?P<dir>.*?) with command line: (?P<cmd>.*)$")


def miktex_log_dir() -> Path:
    return Path(_REAL_LOCALAPPDATA) / "MiKTeX" / "miktex" / "log"


def miktex_log_starts(under: Path) -> list[tuple[str, str, str]]:
    """(program, parent, command line) for each MiKTeX program its logs say was started in a folder under
    `under`. Only reads the logs."""
    under_s = os.path.normcase(str(Path(under).resolve()))
    found = []
    for log in sorted(miktex_log_dir().glob("*.log*")):
        try:
            text = log.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            m = _LOG_START.match(line)
            if m and os.path.normcase(m["dir"]).startswith(under_s):
                found.append((m["prog"], m["parent"], m["cmd"]))
    return found
