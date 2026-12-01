"""Save PDF (spec 5.3): the dialog is replaced by a seam, every folder is under tmp_path."""
import pytest

from studio.build.store import create_build, set_status
from studio.db import connect

API = "/api/v1"
PDF = b"%PDF-1.5 fake"


@pytest.fixture
def pid(client, project):
    return client.post(f"{API}/projects/open", json={"path": str(project)}).json()["id"]


@pytest.fixture
def good_build(client, pid, paths):
    """A succeeded build "b1" with a stored PDF copy (the preview). No TeX runs."""
    preview = paths.previews / pid / "b1.pdf"
    preview.parent.mkdir(parents=True)
    preview.write_bytes(PDF)
    conn = connect(paths.db_file)
    try:
        create_build(conn, "b1", pid, "main.tex", "pdflatex")
        set_status(conn, "b1", "succeeded", pdf_preview_path=str(preview))
    finally:
        conn.close()
    return "b1"


@pytest.fixture
def dialog(monkeypatch):
    """Replaces the Save-as dialog: records (initial_dir, name, title) and answers `.answer`."""
    class Seam:
        answer = None
        calls: list = []

        def __call__(self, initial_dir, suggested_name, title):
            self.calls.append((initial_dir, suggested_name, title))
            return self.answer

    seam = Seam()
    seam.calls = []
    monkeypatch.setattr("studio.dialogs.pick_save_path", seam)
    return seam


def _save(client, build="b1"):
    return client.post(f"{API}/builds/{build}/save-pdf")


def test_save_pdf_ask_uses_dialog_in_project_folder(client, pid, project, good_build, dialog, tmp_path):
    target = tmp_path / "elsewhere" / "chosen.pdf"
    target.parent.mkdir()
    dialog.answer = str(target)
    r = _save(client)
    assert r.status_code == 200 and r.json() == {"saved": str(target)}
    assert dialog.calls[0][:2] == (str(project), "main.pdf")
    assert target.read_bytes() == PDF


def test_save_pdf_ask_opens_in_the_always_folder_when_one_is_set(client, pid, good_build, dialog, tmp_path):
    folder = tmp_path / "pdfs"
    folder.mkdir()
    client.patch(f"{API}/settings", json={"pdf.save_folder": str(folder)})
    dialog.answer = None
    _save(client)
    assert dialog.calls[0][0] == str(folder)


def test_save_pdf_ask_cancelled(client, pid, project, good_build, dialog):
    dialog.answer = None
    r = _save(client)
    assert r.status_code == 200 and r.json() == {"cancelled": True}
    assert [p.name for p in project.iterdir()] == ["main.tex"]


def test_save_pdf_folder_mode_project_folder(client, pid, project, good_build, dialog):
    client.patch(f"{API}/settings", json={"pdf.save_mode": "folder"})
    r = _save(client)
    assert r.status_code == 200 and r.json() == {"saved": str(project / "main.pdf")}
    assert (project / "main.pdf").read_bytes() == PDF
    assert dialog.calls == []  # no dialog


def test_save_pdf_folder_mode_custom_folder_replaces_existing(client, pid, project, good_build, dialog, tmp_path):
    folder = tmp_path / "pdfs"
    folder.mkdir()
    (folder / "main.pdf").write_bytes(b"old")
    client.patch(f"{API}/settings", json={"pdf.save_mode": "folder", "pdf.save_folder": str(folder)})
    r = _save(client)
    assert r.json() == {"saved": str(folder / "main.pdf")}
    assert (folder / "main.pdf").read_bytes() == PDF
    assert not (project / "main.pdf").exists()
    assert [p.name for p in folder.iterdir()] == ["main.pdf"]  # no temp file left


def test_save_pdf_project_override(client, pid, project, good_build, dialog, tmp_path):
    other = tmp_path / "mine"
    other.mkdir()
    client.patch(f"{API}/settings", json={"pdf.save_mode": "folder"})
    client.patch(f"{API}/projects/{pid}/settings", json={"pdf.save_folder": str(other)})
    assert _save(client).json() == {"saved": str(other / "main.pdf")}
    client.patch(f"{API}/projects/{pid}/settings", json={"pdf.save_mode": "ask", "pdf.save_folder": None})
    dialog.answer = None
    assert _save(client).json() == {"cancelled": True}
    assert dialog.calls[0][0] == str(project)


def test_save_pdf_missing_folder(client, pid, good_build, dialog, tmp_path):
    gone = tmp_path / "gone"
    client.patch(f"{API}/settings", json={"pdf.save_mode": "folder", "pdf.save_folder": str(gone)})
    r = _save(client)
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert r.json()["message"] == f"The folder {gone} no longer exists. Choose another in Settings > General > Saving PDFs."
    assert not gone.exists()


def test_save_pdf_locked_file(client, pid, good_build, dialog, tmp_path):
    target = tmp_path / "pdfs" / "main.pdf"
    target.parent.mkdir()
    target.write_bytes(b"old")
    client.patch(f"{API}/settings", json={"pdf.save_mode": "folder", "pdf.save_folder": str(target.parent)})
    with open(target, "rb"):  # a reader holds the file: Windows refuses to replace it
        r = _save(client)
    assert r.status_code == 423 and r.json()["code"] == "file_locked"
    assert r.json()["detail"] == {"path": str(target)}
    assert r.json()["message"] == "Nothing was saved: main.pdf is open in another program. Close it, then Save PDF again."
    assert target.read_bytes() == b"old"
    assert [p.name for p in target.parent.iterdir()] == ["main.pdf"]


def test_save_pdf_no_good_build(client, pid, dialog, paths):
    conn = connect(paths.db_file)
    try:
        create_build(conn, "bad", pid, "main.tex", "pdflatex")
        set_status(conn, "bad", "failed")
    finally:
        conn.close()
    r = _save(client, "bad")
    assert r.status_code == 404 and r.json()["code"] == "no_pdf"
    assert dialog.calls == []
    assert _save(client, "nope").status_code == 404


def test_save_pdf_settings_defaults_and_validation(client, pid):
    s = client.get(f"{API}/settings").json()
    assert (s["pdf.save_mode"]["value"], s["pdf.save_folder"]["value"]) == ("ask", None)
    assert s["pdf.save_mode"]["project_override"] and s["pdf.save_folder"]["project_override"]
    for bad in ({"pdf.save_mode": "always"}, {"pdf.save_folder": "relative\\dir"}):
        r = client.patch(f"{API}/settings", json=bad)
        assert r.status_code == 400 and r.json()["code"] == "invalid_setting"


def test_save_pdf_without_tkinter_says_what_to_do(client, pid, good_build, monkeypatch):
    import subprocess

    class NoTk:
        returncode = 0

        def __init__(self, *a, **k):
            pass

        def communicate(self):
            return '{"error": "no_tkinter"}\n', ""

        def poll(self):
            return 0

    monkeypatch.setattr(subprocess, "Popen", NoTk)
    r = _save(client)
    assert r.json()["code"] == "no_tkinter"
    assert r.json()["message"].endswith("or set Saving PDFs to \"Always save to one folder\".")
