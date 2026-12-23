import os
import subprocess

import pytest

from conftest import raise_
from studio.errors import PathOutsideProject, TargetExists, TrashFailed, TrashUnavailable
from studio.files.ops import build_tree, create_entry, trash_entries


def test_create_file_and_folder(project):
    create_entry(project, "ch", "folder"); create_entry(project, "ch/one.tex", "file")
    assert (project / "ch").is_dir() and (project / "ch/one.tex").read_bytes() == b""


def test_create_refuses_existing(project):
    with pytest.raises(TargetExists): create_entry(project, "main.tex", "file")
    assert (project / "main.tex").read_bytes() == b"hello\n"


def test_trash_failure_keeps_file(project, monkeypatch):
    monkeypatch.setattr("studio.files.ops.send2trash", raise_(OSError("no bin")))
    with pytest.raises(TrashFailed): trash_entries(project, ["main.tex"])
    assert (project / "main.tex").exists()


@pytest.mark.parametrize("paths, gone, message", [
    (["main.tex"], [], "Could not move main.tex to the Recycle Bin."),
    (["main.tex", "a.tex"], [], "Could not move main.tex to the Recycle Bin. Nothing was deleted."),
    (["a.tex", "main.tex", "b.tex"], ["a.tex"], "Could not move main.tex to the Recycle Bin. 1 item was already deleted."),
    (["a.tex", "b.tex", "main.tex"], ["a.tex", "b.tex"],
     "Could not move main.tex to the Recycle Bin. 2 items were already deleted."),
])
def test_trash_failure_names_the_item_and_counts_those_already_gone(project, monkeypatch, paths, gone, message):
    for name in ("a.tex", "b.tex"): (project / name).write_bytes(b"x")

    def send(path):
        if path.endswith("main.tex"): raise OSError("in use")
        (project / path).unlink()

    monkeypatch.setattr("studio.files.ops.send2trash", send)
    with pytest.raises(TrashFailed) as e: trash_entries(project, paths)
    assert e.value.message == message
    assert e.value.detail == {"path": "main.tex", "error": "in use", "deleted": gone}


def test_trash_refused_on_non_fixed_drive_without_calling_send2trash(project, monkeypatch):
    monkeypatch.setattr("studio.files.ops._drive_type", lambda p: 4)
    monkeypatch.setattr("studio.files.ops.send2trash", raise_(AssertionError("must not be called")))
    with pytest.raises(TrashUnavailable): trash_entries(project, ["main.tex"])
    assert (project / "main.tex").exists()


def test_trash_validates_all_paths_before_any_deletion(project, monkeypatch):
    called = []; monkeypatch.setattr("studio.files.ops.send2trash", lambda p: called.append(p))
    with pytest.raises(PathOutsideProject): trash_entries(project, ["main.tex", "../x"])
    assert called == []


@pytest.mark.recycle_bin
def test_real_recycle_bin(project):
    trash_entries(project, ["main.tex"])
    assert not (project / "main.tex").exists()


def test_tree_shape_and_order(project):
    (project / "z").mkdir(); (project / "a.pdf").write_bytes(b"x"); (project / "main.aux").write_bytes(b"x")
    root, truncated = build_tree(project)
    assert [c.name for c in root.children] == ["z", "a.pdf", "main.aux", "main.tex"] and not truncated
    assert {c.name: c.file_class for c in root.children}["main.aux"] == "generated"


def test_tree_skips_a_name_that_cannot_be_encoded_and_keeps_the_rest(project):
    (project / "a\ud800.tex").write_bytes(b"x")
    assert [c.name for c in build_tree(project)[0].children] == ["main.tex"]


def test_tree_hides_temp_files(project):
    (project / ".main.tex.abc.studio-tmp").write_bytes(b"x")
    assert ".main.tex.abc.studio-tmp" not in [c.name for c in build_tree(project)[0].children]


def test_tree_does_not_follow_junctions(project, tmp_path):
    (project / "d").mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(project / "d" / "loop"), str(project)], check=True, capture_output=True)
    root, _ = build_tree(project)
    d = next(c for c in root.children if c.name == "d")
    assert d.children[0].kind == "link" and d.children[0].children is None


def test_tree_truncates_at_limit(project):
    for i in range(5): (project / f"{i}.tex").write_bytes(b"")
    assert build_tree(project, limit=3)[1] is True


def test_permission_error_on_create_is_file_locked(project, monkeypatch):
    from studio.errors import FileLocked
    monkeypatch.setattr("studio.files.ops.open", raise_(PermissionError(13, "denied")), raising=False)
    with pytest.raises(FileLocked) as ei: create_entry(project, "new.tex", "file")
    assert ei.value.detail == {"reason": "locked"}


def test_other_oserror_on_create_is_typed(project, monkeypatch):
    import errno
    from studio.errors import FileOperationFailed
    monkeypatch.setattr("studio.files.ops.open", raise_(OSError(errno.EIO, "io")), raising=False)
    with pytest.raises(FileOperationFailed): create_entry(project, "new.tex", "file")


def test_unreadable_subfolder_keeps_its_node_and_flags_it(project, monkeypatch):
    (project / "locked").mkdir(); (project / "locked" / "x.tex").write_bytes(b"x"); (project / "ok").mkdir()
    real = os.scandir
    def scandir(p):
        if os.path.basename(str(p)) == "locked": raise PermissionError(13, "denied")
        return real(p)
    monkeypatch.setattr("studio.files.ops.os.scandir", scandir)
    root, _ = build_tree(project)
    nodes = {c.name: c for c in root.children}
    assert nodes["locked"].children == [] and nodes["locked"].unreadable is True
    assert nodes["ok"].unreadable is False and nodes["main.tex"].unreadable is False


def test_vanished_entry_is_skipped(project, monkeypatch):
    (project / "gone.tex").write_bytes(b"x")
    real = os.scandir
    class Ctx:
        def __init__(self, it): self.it = it
        def __enter__(self): return (self._wrap(e) for e in self.it.__enter__())
        def __exit__(self, *a): return self.it.__exit__(*a)
        @staticmethod
        def _wrap(e):
            if e.name != "gone.tex": return e
            class Gone:
                name, path = e.name, e.path
                def is_symlink(self): return False
                def is_junction(self): return False
                def is_dir(self, **k): raise FileNotFoundError()
                def stat(self, **k): raise FileNotFoundError()
            return Gone()
    monkeypatch.setattr("studio.files.ops.os.scandir", lambda p: Ctx(real(p)))
    root, _ = build_tree(project)
    assert [c.name for c in root.children] == ["main.tex"]