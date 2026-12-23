"""Opt-in checks against the real OneDrive app (run with `--run-onedrive -m onedrive`).

Each creates a throwaway folder inside the user's OneDrive, so they are never part of the default run.
"""
import os
import secrets
import subprocess
import time
import warnings
from pathlib import Path

import pytest

from studio.files.cloud import is_cloud_only
from studio.files.move import Item, apply_move, plan_move
from studio.files.ops import trash_entries
from studio.files.watcher import WatchManager
from studio.projects.registry import open_project

pytestmark = pytest.mark.onedrive


class FakeHub:
    def __init__(self):
        self.events = []

    def publish(self, type, payload):
        self.events.append((type, payload))


def _onedrive_running() -> bool:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq OneDrive.exe", "/NH"],
                         capture_output=True, text=True, timeout=30).stdout
    return "OneDrive.exe" in out


def _onedrive() -> Path:
    root = os.environ.get("OneDrive")
    if not root or not Path(root).is_dir():
        pytest.skip("%OneDrive% is not set")
    if not _onedrive_running():
        pytest.skip("the OneDrive app is not running")
    return Path(root)


def _free_up(target: Path) -> None:
    # [T] attrib +U -P frees the file up (cloud-only) about a second after it has been uploaded,
    # so retry while the upload is still pending.
    deadline = time.monotonic() + 90
    while not is_cloud_only(target):
        if time.monotonic() > deadline:
            pytest.fail("OneDrive did not make the file cloud-only within 90 s")
        subprocess.run(["attrib", "+U", "-P", str(target)], capture_output=True, timeout=30)
        time.sleep(1)


def _recycle(root: Path, folder: Path) -> None:
    if folder.exists():
        try:
            trash_entries(root, [folder.name])
        except Exception as exc:  # don't mask the test's own outcome
            warnings.warn(f"could not recycle {folder}: {exc}; remove it by hand")


def test_watcher_leaves_freed_up_file_cloud_only():
    root = _onedrive()
    folder = root / f"mylatex-test-{secrets.token_hex(4)}"
    target = folder / "note.tex"
    manager = WatchManager(FakeHub())
    try:
        folder.mkdir()
        target.write_text("hello\n", encoding="utf-8")
        manager.ensure("onedrive-test", folder)
        time.sleep(0.5)  # the native watcher starts asynchronously
        _free_up(target)
        # [T] Without the guard a watcher that read the changed file downloaded it back within about 2 s.
        time.sleep(8)
        assert is_cloud_only(target), "the watcher downloaded the freed-up file"
    finally:
        manager.stop_all()
        _recycle(root, folder)


def test_moving_a_cloud_only_file_keeps_it_cloud_only(conn, paths):
    """Section 3.4 of the Phase 2d design: a cloud-only file moves without being downloaded, and is not searched."""
    root = _onedrive()
    folder = root / f"mylatex-test-{secrets.token_hex(4)}"
    try:
        (folder / "chapters").mkdir(parents=True)
        (folder / "main.tex").write_text("\\documentclass{article}\n\\begin{document}\n\\input{note}\n"
                                         "\\end{document}\n", encoding="utf-8")
        (folder / "note.tex").write_text("hello\n", encoding="utf-8")
        project = open_project(conn, paths, folder)
        _free_up(folder / "note.tex")
        plan = plan_move(conn, paths, project, [Item("note.tex", "chapters/note.tex")], {})
        assert plan.cloud_only == ("note.tex",) and not plan.blocked
        assert is_cloud_only(folder / "note.tex"), "planning the move downloaded the file"
        apply_move(conn, paths, project, plan, True)
        assert is_cloud_only(folder / "chapters" / "note.tex"), "the move itself downloaded the file"
        assert "\\input{chapters/note}" in (folder / "main.tex").read_text(encoding="utf-8")
        assert not (folder / "note.tex").exists()
        time.sleep(8)  # a download that the move set off would be there by now (see above)
        assert is_cloud_only(folder / "chapters" / "note.tex"), "the file was downloaded after the move"
    finally:
        _recycle(root, folder)
