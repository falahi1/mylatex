"""Opt-in check against the real OneDrive app (run with `--run-onedrive -m onedrive`).

It creates a throwaway folder inside the user's OneDrive, so it is never part of the default run.
"""
import os
import secrets
import subprocess
import time
import warnings
from pathlib import Path

import pytest

from studio.files.cloud import is_cloud_only
from studio.files.ops import trash_entries
from studio.files.watcher import WatchManager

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


def test_watcher_leaves_freed_up_file_cloud_only():
    root = os.environ.get("OneDrive")
    if not root or not Path(root).is_dir():
        pytest.skip("%OneDrive% is not set")
    if not _onedrive_running():
        pytest.skip("the OneDrive app is not running")
    root = Path(root)
    folder = root / f"mylatex-test-{secrets.token_hex(4)}"
    target = folder / "note.tex"
    manager = WatchManager(FakeHub())
    try:
        folder.mkdir()
        target.write_text("hello\n", encoding="utf-8")
        manager.ensure("onedrive-test", folder)
        time.sleep(0.5)  # the native watcher starts asynchronously
        # [T] attrib +U -P frees the file up (cloud-only) about a second after it has been uploaded,
        # so retry while the upload is still pending.
        deadline = time.monotonic() + 90
        while not is_cloud_only(target):
            if time.monotonic() > deadline:
                pytest.fail("OneDrive did not make the file cloud-only within 90 s")
            subprocess.run(["attrib", "+U", "-P", str(target)], capture_output=True, timeout=30)
            time.sleep(1)
        # [T] Without the guard a watcher that read the changed file downloaded it back within about 2 s.
        time.sleep(8)
        assert is_cloud_only(target), "the watcher downloaded the freed-up file"
    finally:
        manager.stop_all()
        if folder.exists():
            try:
                trash_entries(root, [folder.name])
            except Exception as exc:  # don't mask the test's own outcome
                warnings.warn(f"could not recycle {folder}: {exc}; remove it by hand")
