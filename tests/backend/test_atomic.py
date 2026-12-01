import errno
import os

import pytest

from conftest import raise_
from studio.errors import DiskFull, FileLocked, FileOperationFailed
from studio.files.atomic import atomic_write_bytes


def test_atomic_replaces_and_leaves_no_temp(tmp_path):
    t = tmp_path / "f.tex"; t.write_bytes(b"old")
    atomic_write_bytes(t, b"new")
    assert t.read_bytes() == b"new" and [p.name for p in tmp_path.iterdir()] == ["f.tex"]


def test_crash_before_replace_keeps_original(tmp_path, monkeypatch):
    t = tmp_path / "f.tex"; t.write_bytes(b"old")
    monkeypatch.setattr("studio.files.atomic.os.fsync", raise_(OSError("boom")))
    with pytest.raises(FileOperationFailed): atomic_write_bytes(t, b"new")
    assert t.read_bytes() == b"old" and [p.name for p in tmp_path.iterdir()] == ["f.tex"]


def test_lock_then_success_retries(tmp_path, monkeypatch):
    t = tmp_path / "f.tex"; t.write_bytes(b"old")
    real, calls = os.replace, []
    def flaky(a, b):
        calls.append(1)
        if len(calls) == 1: raise PermissionError(13, "locked")
        real(a, b)
    monkeypatch.setattr("studio.files.atomic.os.replace", flaky)
    atomic_write_bytes(t, b"new")
    assert t.read_bytes() == b"new" and len(calls) == 2


def test_persistent_lock_raises_file_locked_and_keeps_original(tmp_path, monkeypatch):
    t = tmp_path / "f.tex"; t.write_bytes(b"old")
    monkeypatch.setattr("studio.files.atomic.os.replace", raise_(PermissionError(13, "locked")))
    with pytest.raises(FileLocked): atomic_write_bytes(t, b"new")
    assert t.read_bytes() == b"old" and [p.name for p in tmp_path.iterdir()] == ["f.tex"]


def test_disk_full_maps_to_disk_full(tmp_path, monkeypatch):
    monkeypatch.setattr("studio.files.atomic.os.fsync", raise_(OSError(errno.ENOSPC, "full")))
    with pytest.raises(DiskFull): atomic_write_bytes(tmp_path / "f.tex", b"x")


@pytest.mark.parametrize("winerror", [39, 112])
def test_windows_disk_full_codes_map_to_disk_full(tmp_path, monkeypatch, winerror):
    monkeypatch.setattr("studio.files.atomic.os.fsync", raise_(OSError(0, "full", None, winerror)))
    with pytest.raises(DiskFull): atomic_write_bytes(tmp_path / "f.tex", b"x")


def test_permission_error_on_temp_creation_is_file_locked_with_reason(tmp_path, monkeypatch):
    monkeypatch.setattr("studio.files.atomic.open", raise_(PermissionError(13, "denied")), raising=False)
    with pytest.raises(FileLocked) as ei: atomic_write_bytes(tmp_path / "f.tex", b"x")
    assert ei.value.detail == {"reason": "locked"}


def test_persistent_replace_lock_carries_reason(tmp_path, monkeypatch):
    t = tmp_path / "f.tex"; t.write_bytes(b"old")
    monkeypatch.setattr("studio.files.atomic.os.replace", raise_(PermissionError(13, "locked")))
    with pytest.raises(FileLocked) as ei: atomic_write_bytes(t, b"new")
    assert ei.value.detail == {"reason": "locked"}


def test_other_oserror_becomes_typed_error_without_content(tmp_path, monkeypatch):
    monkeypatch.setattr("studio.files.atomic.os.fsync", raise_(OSError(errno.EIO, "io error")))
    with pytest.raises(FileOperationFailed) as ei: atomic_write_bytes(tmp_path / "f.tex", b"SECRET-CONTENT")
    assert "SECRET" not in str(ei.value) and ei.value.status == 500 and ei.value.code == "file_operation_failed"


def test_cleanup_failure_does_not_mask_the_original_error(tmp_path, monkeypatch):
    from pathlib import Path
    monkeypatch.setattr("studio.files.atomic.os.fsync", raise_(OSError(errno.ENOSPC, "full")))
    monkeypatch.setattr(Path, "unlink", raise_(PermissionError(13, "cannot clean up")))
    with pytest.raises(DiskFull): atomic_write_bytes(tmp_path / "f.tex", b"x")


def test_temp_name_does_not_grow_with_the_target_name(tmp_path, monkeypatch):
    from studio.files.atomic import TMP_SUFFIX
    seen = []
    real = os.replace
    monkeypatch.setattr("studio.files.atomic.os.replace", lambda a, b: (seen.append(os.path.basename(a)), real(a, b)))
    atomic_write_bytes(tmp_path / ("n" * 200 + ".tex"), b"x")
    assert seen[0].endswith(TMP_SUFFIX) and len(seen[0]) < 60