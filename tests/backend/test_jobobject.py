import ctypes
import os
import sys
import time
from ctypes import wintypes

from studio.build.jobobject import JobProcess

CHILD = "import subprocess,sys,time; p=subprocess.Popen([sys.executable,'-c','import time;print(flush=True);time.sleep(60)']); print(p.pid,flush=True); time.sleep(60)"

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_k32.GetExitCodeProcess.restype = wintypes.BOOL
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.CloseHandle.restype = wintypes.BOOL


def _alive(pid):
    h = _k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = wintypes.DWORD()
    _k32.GetExitCodeProcess(h, ctypes.byref(code))
    _k32.CloseHandle(h)
    return code.value == 259  # STILL_ACTIVE


def test_runs_and_returns_exit_code(tmp_path):
    with JobProcess.start([sys.executable, "-c", "print('hi'); raise SystemExit(3)"], tmp_path, dict(os.environ), 512) as p:
        assert p.stdout.read().strip() == "hi"
        assert p.wait(20) == 3


def test_wait_times_out(tmp_path):
    with JobProcess.start([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, dict(os.environ), 512) as p:
        assert p.wait(0.2) is None


def test_kill_tree_kills_grandchildren(tmp_path):
    with JobProcess.start([sys.executable, "-c", CHILD], tmp_path, dict(os.environ), 512) as p:
        grandchild = int(p.stdout.readline())
        assert _alive(grandchild)
        p.kill_tree()
        p.wait(10)
        time.sleep(0.5)
        assert not _alive(grandchild)


def test_close_kills_whatever_is_left(tmp_path):
    p = JobProcess.start([sys.executable, "-c", CHILD], tmp_path, dict(os.environ), 512)
    grandchild = int(p.stdout.readline())
    p.close()
    time.sleep(0.5)
    assert not _alive(grandchild)


def test_memory_limit_stops_allocation_and_is_reported(tmp_path):
    code = "b = bytearray(600*1024*1024); print('alloc' + 'ated', flush=True)"  # split so the traceback's echo of this line can't match
    with JobProcess.start([sys.executable, "-c", code], tmp_path, dict(os.environ), 256) as p:
        assert "allocated" not in p.stdout.read()
        assert p.wait(30) != 0
        assert p.memory_limit_hit()
