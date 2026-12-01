import json
import subprocess
import threading

import pytest

from studio import dialogs
from studio.dialogs import pick_folder
from studio.dialogs.folder_picker import format_result
from studio.errors import DialogBusy, FileOperationFailed


class _FakePopen:
    """Stands in for the picker child: communicate() answers at once, or waits until kill() when `hold` is set."""

    def __init__(self, stdout="", returncode=0, calls=None, hold=None):
        self._stdout, self._code, self._calls, self._hold = stdout, returncode, calls, hold
        self.returncode = None
        self.killed = False

    def __call__(self, *args, **kwargs):
        if self._calls is not None:
            self._calls.append((args, kwargs))
        return self

    def communicate(self):
        if self._hold is not None:
            self._hold.wait(5)
        if self.killed:
            self.returncode = 1
            return "", ""
        self.returncode = self._code
        return self._stdout, ""

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True
        if self._hold is not None:
            self._hold.set()


def _child(stdout="", returncode=0, calls=None):
    return _FakePopen(stdout, returncode, calls)


def test_format_result():
    assert json.loads(format_result("C:/Users/a/LaTeX")) == {"path": "C:\\Users\\a\\LaTeX"}
    assert json.loads(format_result("")) == {"path": None}
    assert json.loads(format_result(())) == {"path": None}


def test_pick_folder_parses_child_output(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", _child('{"path": "C:\\\\x"}\n'))
    assert pick_folder(None, "t") == "C:\\x"


def test_pick_folder_passes_title_initial_and_backend_pythonpath(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "Popen", _child('{"path": null}\n', calls=calls))
    assert pick_folder("C:\\start", "Pick") is None
    cmd = calls[0][0][0]
    assert cmd[1:3] == ["-m", "studio.dialogs.folder_picker"]
    assert cmd[cmd.index("--title") + 1] == "Pick" and cmd[cmd.index("--initial") + 1] == "C:\\start"
    assert calls[0][1]["env"]["PYTHONPATH"] == str(dialogs._BACKEND)
    assert "timeout" not in calls[0][1]


@pytest.mark.parametrize("stdout,code", [("", 0), ("not json\n", 0), ('{"path": 3}\n', 0), ('{"path": null}\n', 1)])
def test_pick_folder_failure(monkeypatch, stdout, code):
    monkeypatch.setattr(subprocess, "Popen", _child(stdout, code))
    with pytest.raises(FileOperationFailed):
        pick_folder(None, "t")
    assert dialogs._lock.acquire(blocking=False)  # lock released after a failure
    dialogs._lock.release()


def test_second_dialog_is_busy(client, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", _child('{"path": null}\n'))
    with dialogs._lock:
        r = client.post("/api/v1/dialog/folder", json={})
        with pytest.raises(DialogBusy):
            pick_folder(None, "t")
    assert r.status_code == 409 and r.json()["code"] == "dialog_busy"


def test_route_returns_null_on_cancel(client, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", _child('{"path": null}\n'))
    r = client.post("/api/v1/dialog/folder", json={"initial": None})
    assert r.status_code == 200 and r.json() == {"path": None}


def test_route_returns_chosen_path(client, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", _child('{"path": "C:\\\\Users\\\\a"}\n'))
    r = client.post("/api/v1/dialog/folder", json={"initial": "C:\\", "title": "T"})
    assert r.json() == {"path": "C:\\Users\\a"}


def test_cancel_closes_the_open_dialog_and_it_answers_null(client, monkeypatch):
    hold = threading.Event()
    child = _FakePopen('{"path": "C:\\\\late"}\n', hold=hold)
    monkeypatch.setattr(subprocess, "Popen", child)
    answers = []
    waiting = threading.Thread(target=lambda: answers.append(pick_folder(None, "t")))
    waiting.start()
    for _ in range(100):
        if dialogs._current is child:
            break
        threading.Event().wait(0.01)
    r = client.post("/api/v1/dialog/folder/cancel")
    waiting.join(5)
    assert r.status_code == 204
    assert child.killed and answers == [None]
    assert dialogs._lock.acquire(blocking=False)  # the next dialog can open
    dialogs._lock.release()


def test_pick_save_path_passes_arguments_and_parses_the_answer(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "Popen", _child('{"path": "D:\\\\out\\\\a.pdf"}\n', calls=calls))
    assert dialogs.pick_save_path("C:\\proj", "main.pdf", "Save PDF") == "D:\\out\\a.pdf"
    cmd = calls[0][0][0]
    assert cmd[1:3] == ["-m", "studio.dialogs.save_picker"]
    assert [cmd[cmd.index(f) + 1] for f in ("--title", "--initial-dir", "--name")] == ["Save PDF", "C:\\proj", "main.pdf"]
    assert calls[0][1]["creationflags"] == subprocess.CREATE_NO_WINDOW


def test_pick_save_path_cancel_answer_is_none(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", _child('{"path": null}\n'))
    assert dialogs.pick_save_path("C:\\proj", "main.pdf", "t") is None


def test_save_dialog_is_busy_while_another_is_open(monkeypatch):
    with dialogs._lock:
        with pytest.raises(DialogBusy):
            dialogs.pick_save_path("C:\\proj", "main.pdf", "t")


def test_cancel_route_closes_a_save_dialog_too(client, monkeypatch):
    hold = threading.Event()
    child = _FakePopen('{"path": "C:\\\\late.pdf"}\n', hold=hold)
    monkeypatch.setattr(subprocess, "Popen", child)
    answers = []
    waiting = threading.Thread(target=lambda: answers.append(dialogs.pick_save_path("C:\\p", "a.pdf", "t")))
    waiting.start()
    for _ in range(100):
        if dialogs._current is child:
            break
        threading.Event().wait(0.01)
    assert client.post("/api/v1/dialog/folder/cancel").status_code == 204
    waiting.join(5)
    assert child.killed and answers == [None]


def test_cancel_with_no_dialog_open_does_nothing(client, monkeypatch):
    assert client.post("/api/v1/dialog/folder/cancel").status_code == 204
    monkeypatch.setattr(subprocess, "Popen", _child('{"path": "C:\\\\x"}\n'))
    assert pick_folder(None, "t") == "C:\\x"  # an earlier cancel doesn't close the next dialog


NO_TK_START = "This Python has no Tk, so MyLaTeX can't show Windows dialogs. Reinstall Python with \"tcl/tk and IDLE\" ticked, "


@pytest.mark.parametrize("module,args", [
    ("studio.dialogs.folder_picker", ["--title", "t"]),
    ("studio.dialogs.save_picker", ["--title", "t", "--initial-dir", "C:\\", "--name", "a.pdf"]),
])
def test_a_child_without_tkinter_says_so(module, args):
    """The real child, run with tkinter made unimportable: no dialog can open, it answers no_tkinter."""
    import sys
    code = ("import runpy, sys; sys.modules['tkinter'] = None; "
            f"sys.argv = ['x', *{args!r}]; runpy.run_module({module!r}, run_name='__main__')")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30,
                          env={**__import__("os").environ, "PYTHONPATH": str(dialogs._BACKEND)})
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout.strip().splitlines()[-1]) == {"error": "no_tkinter"}


def test_folder_route_without_tkinter_points_to_pasting_a_path(client, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", _child('{"error": "no_tkinter"}\n'))
    r = client.post("/api/v1/dialog/folder", json={})
    assert r.json()["code"] == "no_tkinter"
    assert r.json()["message"] == NO_TK_START + "or paste the folder path."


def test_save_dialog_without_tkinter_points_to_always_save(monkeypatch):
    from studio.errors import DialogUnavailable
    monkeypatch.setattr(subprocess, "Popen", _child('{"error": "no_tkinter"}\n'))
    with pytest.raises(DialogUnavailable) as exc:
        dialogs.pick_save_path("C:\\proj", "main.pdf", "Save PDF")
    assert exc.value.message == NO_TK_START + "or set Saving PDFs to \"Always save to one folder\"."


def test_busy_message_names_the_dialog_that_is_open(monkeypatch):
    hold = threading.Event()
    child = _FakePopen('{"path": null}\n', hold=hold)
    monkeypatch.setattr(subprocess, "Popen", child)
    waiting = threading.Thread(target=lambda: dialogs.pick_save_path("C:\\p", "a.pdf", "t"))
    waiting.start()
    for _ in range(100):
        if dialogs._current is child:
            break
        threading.Event().wait(0.01)
    try:
        with pytest.raises(DialogBusy, match="A save dialog is already open"):
            pick_folder(None, "t")
    finally:
        dialogs.cancel_dialog()
        waiting.join(5)
