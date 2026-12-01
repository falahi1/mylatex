"""Native dialogs, each shown by a short-lived child process so the server's event loop never blocks."""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from studio.errors import DialogBusy, DialogUnavailable, FileOperationFailed

_BACKEND = Path(__file__).resolve().parents[2]
_lock = threading.Lock()
# The open dialog's child, so the window can close it (POST /dialog/folder/cancel).
_state = threading.Lock()
_current: "subprocess.Popen | None" = None
_cancelled = False
_open_what = ""  # the kind of the dialog that is open, for the busy message

_NO_TK = ("This Python has no Tk, so MyLaTeX can't show Windows dialogs. "
          "Reinstall Python with \"tcl/tk and IDLE\" ticked, or {instead}.")


def _run_dialog(module: str, args: list[str], what: str, no_tk_instead: str) -> str | None:
    """Run one dialog child (`module` prints {"path": str | null}, or {"error": "no_tkinter"}); None when
    cancelled (in Windows or by cancel_dialog). `no_tk_instead` is the way round a missing Tk."""
    global _current, _cancelled, _open_what
    if not _lock.acquire(blocking=False):
        raise DialogBusy(f"A {_open_what or what} dialog is already open")
    try:
        _open_what = what
        with _state:
            _cancelled = False
        cmd = [sys.executable, "-m", module, *args]
        env = {**os.environ, "PYTHONPATH": str(_BACKEND)}
        try:
            child = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                     encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError as exc:
            raise FileOperationFailed(f"The {what} dialog could not be started") from exc
        with _state:
            _current = child
            if _cancelled:  # cancelled while the child was starting
                child.kill()
        try:
            stdout, _ = child.communicate()
        finally:
            with _state:
                _current = None
                cancelled = _cancelled
        if cancelled:
            return None
        if child.returncode != 0:
            raise FileOperationFailed(f"The {what} dialog failed", {"exit_code": child.returncode})
        try:
            answer = json.loads(stdout.strip().splitlines()[-1])
            if answer.get("error") == "no_tkinter":
                raise DialogUnavailable(_NO_TK.format(instead=no_tk_instead), {"dialog": what})
            path = answer["path"]
            if path is not None and not isinstance(path, str):
                raise TypeError
        except (IndexError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise FileOperationFailed(f"The {what} dialog gave an unreadable answer") from exc
        return path
    finally:
        _open_what = ""
        _lock.release()


def pick_folder(initial: str | None, title: str) -> str | None:
    """Show the folder dialog and return the chosen path, or None when cancelled."""
    return _run_dialog("studio.dialogs.folder_picker", ["--title", title, *(["--initial", initial] if initial else [])],
                       "folder", "paste the folder path")


def pick_save_path(initial_dir: str, suggested_name: str, title: str) -> str | None:
    """Show the Save-as dialog (Windows asks about replacing) and return the chosen path, or None when cancelled."""
    return _run_dialog("studio.dialogs.save_picker",
                       ["--title", title, "--initial-dir", initial_dir, "--name", suggested_name], "save",
                       "set Saving PDFs to \"Always save to one folder\"")


def cancel_dialog() -> None:
    """Close the dialog that is open, if any; its call then returns None. Nothing happens otherwise."""
    global _cancelled
    with _state:
        if not _lock.locked():
            return
        _cancelled = True
        if _current is not None and _current.poll() is None:
            _current.kill()
