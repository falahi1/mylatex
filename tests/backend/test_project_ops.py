import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from studio.errors import FileLocked, TargetExists
from studio.files.drafts import Draft, list_drafts, record_project, write_draft
from studio.projects import registry
from studio.projects.registry import (
    RENAME_WAITS_S, create_project, duplicate_project, get_project, project_stats, rename_project,
)


def make(conn, paths, tmp_path, name="Old"):
    p = create_project(conn, paths, tmp_path, name, "default")
    out = paths.output_root / p.output_slug
    out.mkdir(parents=True)
    (out / "main.pdf").write_bytes(b"%PDF")
    return p, out


def test_rename_moves_folder_output_and_keeps_drafts(conn, paths, tmp_path):
    p, _ = make(conn, paths, tmp_path)
    write_draft(paths, p.id, Draft("main.tex", "x", None, "utf-8", "lf", "2026-11-01T00:00:00+00:00"))
    record_project(paths, p.id, p.path, p.name)
    drafts_before = list_drafts(paths, p.id)
    q = rename_project(conn, paths, p.id, "New")
    assert (tmp_path / "New" / "main.tex").exists() and not (tmp_path / "Old").exists()
    assert (paths.output_root / "New" / "main.pdf").exists() and not (paths.output_root / "Old").exists()
    assert q.name == "New" and q.output_slug == "New" and q.path == str(tmp_path / "New")
    assert list_drafts(paths, p.id) == drafts_before
    assert str(tmp_path / "New").replace("\\", "\\\\") in (paths.drafts / p.id / "project.info").read_text()


def test_rename_refused_when_output_locked_changes_nothing(conn, paths, tmp_path, share_lock):
    lock, _release = share_lock
    p, out = make(conn, paths, tmp_path)
    lock(out / "main.pdf")
    with pytest.raises(FileLocked) as e:
        rename_project(conn, paths, p.id, "New")
    assert e.value.detail == {"reason": "output_locked"}
    assert (tmp_path / "Old").is_dir() and not (tmp_path / "New").exists() and out.is_dir()
    assert get_project(conn, p.id) == p


def test_rename_reverts_output_when_folder_locked(conn, paths, tmp_path, share_lock):
    lock, _release = share_lock
    p, out = make(conn, paths, tmp_path)
    lock(tmp_path / "Old" / "main.tex")
    with pytest.raises(FileLocked) as e:
        rename_project(conn, paths, p.id, "New")
    assert e.value.detail == {"reason": "folder_locked"}
    assert out.is_dir() and not (paths.output_root / "New").exists()
    assert get_project(conn, p.id) == p


def test_rename_succeeds_when_folder_is_held_briefly(conn, paths, tmp_path, share_lock):
    lock, release = share_lock
    p, _ = make(conn, paths, tmp_path)
    lock(tmp_path / "Old" / "main.tex")
    threading.Timer(0.3, release).start()
    q = rename_project(conn, paths, p.id, "New")
    assert q.name == "New" and (tmp_path / "New").is_dir() and not (tmp_path / "Old").exists()


def test_rename_succeeds_when_output_is_held_briefly(conn, paths, tmp_path, share_lock):
    lock, release = share_lock
    p, out = make(conn, paths, tmp_path)
    lock(out / "main.pdf")
    threading.Timer(0.3, release).start()
    q = rename_project(conn, paths, p.id, "New")
    assert q.name == "New" and (tmp_path / "New").is_dir() and not (tmp_path / "Old").exists()
    assert (paths.output_root / "New" / "main.pdf").exists() and not out.exists()


def test_rename_held_past_the_budget_is_folder_locked(conn, paths, tmp_path, share_lock):
    lock, _release = share_lock
    p, out = make(conn, paths, tmp_path)
    lock(tmp_path / "Old" / "main.tex")
    with pytest.raises(FileLocked) as e:
        rename_project(conn, paths, p.id, "New")
    assert e.value.detail == {"reason": "folder_locked"}
    assert out.is_dir() and not (paths.output_root / "New").exists()
    assert get_project(conn, p.id) == p


def test_rename_retries_only_permission_errors(conn, paths, tmp_path, monkeypatch):
    p, _ = make(conn, paths, tmp_path)
    sleeps = []

    def fail(self, target):
        raise FileNotFoundError("gone")

    monkeypatch.setattr(Path, "rename", fail)
    monkeypatch.setattr(registry.time, "sleep", sleeps.append)
    with pytest.raises(FileNotFoundError):
        rename_project(conn, paths, p.id, "New")
    assert sleeps == []


def test_rename_waits_follow_the_budget(conn, paths, tmp_path, monkeypatch):
    p, _ = make(conn, paths, tmp_path)
    sleeps = []

    def fail(self, target):
        raise PermissionError("held")

    monkeypatch.setattr(Path, "rename", fail)
    monkeypatch.setattr(registry.time, "sleep", sleeps.append)
    with pytest.raises(FileLocked):
        rename_project(conn, paths, p.id, "New")
    assert sleeps == list(RENAME_WAITS_S)


def test_rename_to_existing_folder_is_target_exists(conn, paths, tmp_path):
    p, _ = make(conn, paths, tmp_path)
    (tmp_path / "New").mkdir()
    with pytest.raises(TargetExists):
        rename_project(conn, paths, p.id, "New")
    assert (tmp_path / "Old").is_dir()


def test_rename_avoids_leftover_output_folder(conn, paths, tmp_path):
    p, out = make(conn, paths, tmp_path)
    leftover = paths.output_root / "New"
    leftover.mkdir()
    (leftover / "old.pdf").write_bytes(b"x")
    q = rename_project(conn, paths, p.id, "New")
    assert q.output_slug == "New-2" and (paths.output_root / "New-2" / "main.pdf").exists()
    assert [f.name for f in leftover.iterdir()] == ["old.pdf"] and not out.exists()


def test_rename_case_only(conn, paths, tmp_path):
    p, _ = make(conn, paths, tmp_path, "paper")
    q = rename_project(conn, paths, p.id, "Paper")
    assert [x.name for x in tmp_path.iterdir() if x.name.lower() == "paper"] == ["Paper"]
    assert [x.name for x in paths.output_root.iterdir()] == ["Paper"]
    assert q.name == "Paper" and q.path == str(tmp_path / "Paper")


def test_duplicate_names_and_contents(conn, paths, tmp_path):
    p = create_project(conn, paths, tmp_path, "CV", "article")
    (tmp_path / "CV" / "figures" / "a.txt").write_bytes(b"a")
    c1 = duplicate_project(conn, paths, p.id)
    c2 = duplicate_project(conn, paths, p.id)
    assert (tmp_path / "CV copy").is_dir() and (tmp_path / "CV copy 2").is_dir()
    assert c1.name == "CV copy" and c2.name == "CV copy 2"
    assert c1.id != p.id and c1.trust == p.trust == "trusted" and c1.default_root == p.default_root
    for rel in ("main.tex", "references.bib", "figures/a.txt"):
        assert (tmp_path / "CV copy" / rel).read_bytes() == (tmp_path / "CV" / rel).read_bytes()
    assert list_drafts(paths, c1.id) == []


def test_duplicate_copies_project_settings(conn, paths, tmp_path):
    p = create_project(conn, paths, tmp_path, "CV", "default")
    conn.execute("INSERT INTO settings (scope, key, value_json) VALUES (?, 'build.engine', '\"xelatex\"')", (p.id,))
    c = duplicate_project(conn, paths, p.id)
    row = conn.execute("SELECT value_json FROM settings WHERE scope = ? AND key = 'build.engine'", (c.id,)).fetchone()
    assert row["value_json"] == '"xelatex"'


def test_duplicate_failure_trashes_partial_copy(conn, paths, tmp_path, monkeypatch):
    p = create_project(conn, paths, tmp_path, "CV", "default")
    trashed = []
    monkeypatch.setattr(registry, "send2trash", trashed.append)

    def broken(src, dst, **kw):
        Path(dst).mkdir()
        raise OSError("disk")
    monkeypatch.setattr(shutil, "copytree", broken)
    with pytest.raises(OSError):
        duplicate_project(conn, paths, p.id)
    assert trashed == [str(tmp_path / "CV copy")]


def test_duplicate_target_appearing_is_target_exists_and_trashes_nothing(conn, paths, tmp_path, monkeypatch):
    p = create_project(conn, paths, tmp_path, "CV", "default")
    trashed = []
    monkeypatch.setattr(registry, "send2trash", trashed.append)

    def raced(src, dst, **kw):
        Path(dst).mkdir()  # someone else created the folder after the name was chosen
        (Path(dst) / "theirs.txt").write_bytes(b"keep")
        raise FileExistsError(183, "Cannot create a file when that file already exists", str(dst))
    monkeypatch.setattr(shutil, "copytree", raced)
    with pytest.raises(TargetExists):
        duplicate_project(conn, paths, p.id)
    assert trashed == [] and (tmp_path / "CV copy" / "theirs.txt").read_bytes() == b"keep"


def test_project_stats_counts_files_not_links(tmp_path):
    root = tmp_path / "r"
    (root / "sub").mkdir(parents=True)
    (root / "a.tex").write_bytes(b"12345")
    (root / "sub" / "b.tex").write_bytes(b"123")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "big.bin").write_bytes(b"x" * 1000)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "junc"), str(outside)], check=True,
                   capture_output=True)
    assert project_stats(root) == {"file_count": 2, "total_bytes": 8}
