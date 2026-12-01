import io
import logging
import os

import pytest

from studio.errors import FileLocked, FileTooLarge, TrashUnavailable
from studio.files import upload

PNG = b"\x89PNG-new"


@pytest.fixture
def pid(client, project):
    return client.post("/api/v1/projects/open", json={"path": str(project)}).json()["id"]


@pytest.fixture
def trashed(monkeypatch):
    """Patch send2trash as upload imports it; the real Recycle Bin is never touched (the file is removed)."""
    calls = []

    def fake(p):
        calls.append(p)
        os.remove(p)
    monkeypatch.setattr(upload, "send2trash", fake)
    return calls


def put(client, pid, path, data=PNG, on_clash="ask"):
    return client.put(f"/api/v1/projects/{pid}/upload", params={"path": path, "on_clash": on_clash},
                      content=data, headers={"content-type": "application/octet-stream"})


def no_temp_files(root):
    return [p for p in root.rglob("*") if p.name.endswith(".studio-tmp")] == []


def test_upload_new_file(client, pid, project):
    (project / "figures").mkdir()
    r = put(client, pid, "figures/a.png")
    assert r.status_code == 201 and r.json() == {"path": "figures/a.png", "outcome": "written"}
    assert (project / "figures" / "a.png").read_bytes() == PNG and no_temp_files(project)


def test_upload_parent_missing_and_folder_target(client, pid, project):
    assert put(client, pid, "nope/a.png").status_code == 404
    (project / "dir").mkdir()
    r = put(client, pid, "dir", on_clash="replace")
    assert r.status_code == 409 and r.json()["code"] == "target_exists"


def test_clash_ask_is_409_and_untouched(client, pid, project):
    (project / "a.png").write_bytes(b"old")
    r = put(client, pid, "a.png")
    assert r.status_code == 409 and r.json()["code"] == "target_exists" and r.json()["detail"] == {"path": "a.png"}
    assert (project / "a.png").read_bytes() == b"old" and no_temp_files(project)


def test_clash_skip(client, pid, project):
    (project / "a.png").write_bytes(b"old")
    r = put(client, pid, "a.png", on_clash="skip")
    assert r.status_code == 200 and r.json() == {"path": "a.png", "outcome": "skipped"}
    assert (project / "a.png").read_bytes() == b"old" and no_temp_files(project)


def test_clash_keep_both_names(client, pid, project):
    (project / "a.png").write_bytes(b"old")
    r1 = put(client, pid, "a.png", b"one", "keep_both")
    r2 = put(client, pid, "a.png", b"two", "keep_both")
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["path"] == "a (2).png" and r2.json()["path"] == "a (3).png"
    assert (project / "a.png").read_bytes() == b"old"
    assert (project / "a (2).png").read_bytes() == b"one" and (project / "a (3).png").read_bytes() == b"two"


def test_replace_text_goes_to_history(client, pid, project, trashed):
    (project / "refs.bib").write_bytes(b"@old{}\n")
    r = put(client, pid, "refs.bib", b"@new{}\n", "replace")
    assert r.status_code == 201 and r.json() == {"path": "refs.bib", "outcome": "replaced"}
    assert (project / "refs.bib").read_bytes() == b"@new{}\n"
    entries = client.get(f"/api/v1/projects/{pid}/history", params={"path": "refs.bib"}).json()
    assert [e["reason"] for e in entries] == ["before_upload"]
    assert client.get(f"/api/v1/projects/{pid}/history/{entries[0]['id']}").json()["content"] == "@old{}\n"
    assert trashed == [] and no_temp_files(project)


def test_replace_binary_goes_to_recycle_bin(client, pid, project, trashed):
    (project / "a.png").write_bytes(b"old")
    r = put(client, pid, "a.png", on_clash="replace")
    assert r.status_code == 201 and r.json()["outcome"] == "replaced"
    # The old file is renamed aside in the same folder and that copy goes to the Recycle Bin.
    assert len(trashed) == 1 and trashed[0].endswith(".studio-old")
    assert os.path.dirname(trashed[0]).lower() == str(project).lower()
    assert (project / "a.png").read_bytes() == PNG and no_temp_files(project)
    assert [p.name for p in project.iterdir() if p.name.endswith(".studio-old")] == []


def test_replace_binary_without_recycle_bin_changes_nothing(client, pid, project, trashed, monkeypatch):
    (project / "a.png").write_bytes(b"old")
    monkeypatch.setattr(upload, "_drive_type", lambda p: 4)  # DRIVE_REMOTE
    r = put(client, pid, "a.png", on_clash="replace")
    assert r.status_code == 409 and r.json()["code"] == "trash_unavailable"
    assert (project / "a.png").read_bytes() == b"old" and trashed == [] and no_temp_files(project)


def test_replace_locked_text_target_keeps_original(client, pid, project, share_lock):
    lock, release = share_lock
    (project / "refs.bib").write_bytes(b"@old{}\n")
    lock(project / "refs.bib")
    r = put(client, pid, "refs.bib", b"@new{}\n", "replace")
    release()
    assert r.status_code == 423 and r.json()["code"] == "file_locked"
    assert (project / "refs.bib").read_bytes() == b"@old{}\n" and no_temp_files(project)


def test_replace_locked_binary_target_keeps_original(client, pid, project, share_lock, monkeypatch):
    lock, release = share_lock
    (project / "a.png").write_bytes(b"old")

    def locked(path):
        raise PermissionError(13, "in use")
    monkeypatch.setattr(upload, "send2trash", locked)
    lock(project / "a.png")
    r = put(client, pid, "a.png", on_clash="replace")
    release()
    assert r.status_code == 423 and r.json()["code"] == "file_locked"
    assert (project / "a.png").read_bytes() == b"old" and no_temp_files(project)


def test_upload_too_large(client, pid, project, monkeypatch):
    monkeypatch.setattr(upload, "MAX_UPLOAD_BYTES", 10)
    r = put(client, pid, "big.png", b"x" * 11)
    assert r.status_code == 413 and r.json()["code"] == "file_too_large"
    assert not (project / "big.png").exists() and no_temp_files(project)


def test_write_upload_enforces_limit_itself(conn, paths, project, monkeypatch):
    monkeypatch.setattr(upload, "MAX_UPLOAD_BYTES", 10)
    with pytest.raises(FileTooLarge):
        upload.write_upload(conn, paths, "p", project, "big.png", io.BytesIO(b"x" * 11), "ask")
    assert no_temp_files(project) and not (project / "big.png").exists()


def test_upload_outside_project_refused(client, pid, project):
    r = put(client, pid, "../x")
    assert r.status_code == 400 and r.json()["code"] == "path_outside_project"
    assert not (project.parent / "x").exists()


def test_bad_on_clash_value_is_refused(client, pid):
    r = put(client, pid, "a.png", on_clash="overwrite")
    assert r.status_code == 422 and r.json()["code"] == "invalid_request"


class _CreatesTargetOnRead(io.BytesIO):
    """A source stream that makes the target appear while its bytes are being copied."""
    def __init__(self, target, data):
        super().__init__(data)
        self.target = target

    def read(self, *args):
        if not self.target.exists():
            self.target.write_bytes(b"old")
        return super().read(*args)


def test_replace_recheck_refuses_when_no_recycle_bin(conn, paths, project, trashed, monkeypatch):
    monkeypatch.setattr(upload, "_drive_type", lambda p: 4)  # DRIVE_REMOTE
    target = project / "a.png"
    with pytest.raises(TrashUnavailable):
        upload.write_upload(conn, paths, "p", project, "a.png", _CreatesTargetOnRead(target, PNG), "replace")
    assert target.read_bytes() == b"old" and trashed == [] and no_temp_files(project)


def test_replace_binary_failure_restores_original(conn, paths, project, trashed, monkeypatch):
    (project / "a.png").write_bytes(b"old")
    real = upload._replace_with_retry

    def failing(src, dst):
        if str(src).endswith(".studio-tmp"):
            raise FileLocked("a.png is locked by another program", {"reason": "locked"})
        real(src, dst)
    monkeypatch.setattr(upload, "_replace_with_retry", failing)
    with pytest.raises(FileLocked):
        upload.write_upload(conn, paths, "p", project, "a.png", io.BytesIO(PNG), "replace")
    assert (project / "a.png").read_bytes() == b"old" and trashed == [] and no_temp_files(project)
    assert [p.name for p in project.iterdir() if p.name.endswith(".studio-old")] == []


def test_replace_binary_trash_failure_keeps_aside_copy(conn, paths, project, monkeypatch, caplog):
    (project / "a.png").write_bytes(b"old")

    def broken(p):
        raise OSError(5, "no recycle bin")
    monkeypatch.setattr(upload, "send2trash", broken)
    with caplog.at_level(logging.WARNING, logger="studio.files.upload"):
        result = upload.write_upload(conn, paths, "p", project, "a.png", io.BytesIO(PNG), "replace")
    assert result.outcome == "replaced" and (project / "a.png").read_bytes() == PNG
    aside = [p for p in project.iterdir() if p.name.endswith(".studio-old")]
    assert len(aside) == 1 and aside[0].read_bytes() == b"old" and no_temp_files(project)
    assert "Recycle Bin" in caplog.text