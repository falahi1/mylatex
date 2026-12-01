"""Windows Job Object wrapper: time-limit, memory-limit and kill a process with all its children.

The child starts suspended, is assigned to a kill-on-close job, then resumed, so it can
never run (or spawn children) outside the job. Killing latexmk alone leaves pdflatex
running; terminating the job does not.
"""
from __future__ import annotations

import ctypes
import subprocess
from ctypes import wintypes
from pathlib import Path
from typing import IO

CREATE_SUSPENDED = 0x00000004
CREATE_NO_WINDOW = 0x08000000
JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JobObjectExtendedLimitInformation = 9
MEMORY_HIT_FRACTION = 0.95  # [A] assumed threshold for "limit reached"


class _BASIC(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IO(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint64) for n in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class _EXTENDED(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BASIC),
        ("IoInfo", _IO),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_ntdll = ctypes.WinDLL("ntdll")

_k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
_k32.CreateJobObjectW.restype = wintypes.HANDLE
_k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
_k32.SetInformationJobObject.restype = wintypes.BOOL
_k32.QueryInformationJobObject.argtypes = [
    wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
_k32.QueryInformationJobObject.restype = wintypes.BOOL
_k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
_k32.AssignProcessToJobObject.restype = wintypes.BOOL
_k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
_k32.TerminateJobObject.restype = wintypes.BOOL
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.CloseHandle.restype = wintypes.BOOL
_ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
_ntdll.NtResumeProcess.restype = ctypes.c_long  # NTSTATUS


class JobProcess:
    def __init__(self, proc: subprocess.Popen, job: int, memory_limit_bytes: int):
        self._proc = proc
        self._job: int | None = job
        self._limit = memory_limit_bytes
        self._peak = 0
        self.pid: int = proc.pid
        self.stdout: IO[str] = proc.stdout  # type: ignore[assignment]

    @classmethod
    def start(cls, argv: list[str], cwd: Path, env: dict[str, str], memory_mb: int) -> JobProcess:
        limit = memory_mb * 1024 * 1024
        job = _k32.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            info = _EXTENDED()
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_JOB_MEMORY
            info.JobMemoryLimit = limit
            if not _k32.SetInformationJobObject(job, JobObjectExtendedLimitInformation,
                                                ctypes.byref(info), ctypes.sizeof(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            proc = subprocess.Popen(
                argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                creationflags=CREATE_SUSPENDED | CREATE_NO_WINDOW)
        except BaseException:
            _k32.CloseHandle(job)
            raise
        handle = wintypes.HANDLE(int(proc._handle))  # type: ignore[attr-defined]
        if not _k32.AssignProcessToJobObject(job, handle):
            err = ctypes.get_last_error()
            proc.kill()  # unassigned, it could outlive its timeout
            proc.wait()
            proc.stdout.close()
            _k32.CloseHandle(job)
            raise OSError(err, f"AssignProcessToJobObject failed: {ctypes.FormatError(err)}")
        status = _ntdll.NtResumeProcess(handle)
        if status != 0:
            _k32.TerminateJobObject(job, 1)
            proc.wait()
            proc.stdout.close()
            _k32.CloseHandle(job)
            raise OSError(0, f"NtResumeProcess failed: NTSTATUS {status & 0xFFFFFFFF:#x}")
        return cls(proc, job, limit)

    def wait(self, timeout_s: float | None) -> int | None:
        try:
            return self._proc.wait(timeout_s)
        except subprocess.TimeoutExpired:
            return None

    def kill_tree(self) -> None:
        if self._job is not None:
            _k32.TerminateJobObject(self._job, 1)

    def _query_peak(self) -> int:
        if self._job is None:
            return self._peak
        info = _EXTENDED()
        if _k32.QueryInformationJobObject(self._job, JobObjectExtendedLimitInformation,
                                          ctypes.byref(info), ctypes.sizeof(info), None):
            self._peak = max(self._peak, info.PeakJobMemoryUsed)
        return self._peak

    def peak_memory_bytes(self) -> int:
        return self._query_peak()

    def memory_limit_hit(self) -> bool:
        return self._query_peak() >= MEMORY_HIT_FRACTION * self._limit

    def close(self) -> None:
        if self._job is not None:
            self._query_peak()
            _k32.TerminateJobObject(self._job, 1)
            _k32.CloseHandle(self._job)  # KILL_ON_JOB_CLOSE as the backstop
            self._job = None
        self._proc.wait()
        if self.stdout and not self.stdout.closed:
            self.stdout.close()

    def __enter__(self) -> JobProcess:
        return self

    def __exit__(self, *exc) -> None:
        self.close()
