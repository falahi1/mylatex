import _winapi
import errno
import io
import json
import os
import struct
import zipfile
import zlib
from pathlib import Path

import pytest
from zipcorpus import BAD, LOW, E, build, names

from studio.errors import (DiskFull, FileLocked, FileOperationFailed, ImportCancelled, NoTexFiles, NotFound,
                           PathOutsideProject, ProjectPathNotAllowed, TargetExists, ZipRefused)
from studio.files.drafts import Draft, record_project, write_draft
from studio.projects import importzip
from studio.projects.importzip import import_zip, sweep_imports
from studio.projects.registry import create_project, get_project, list_projects, open_project
from studio.projects.zipcheck import ZipLimits

TEX = b"\\documentclass{article}\n"
SIMPLE = build(E("main.tex", TEX), E("figures/plot.png", b"\x89PNG" * 500, method=8))


@pytest.fixture
def place(tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "mine.txt").write_bytes(b"mine")
    return folder


@pytest.fixture
def run(conn, paths, place):
    def go(data, name="thesis", parent=place, *, confirm_no_tex=False, cancelled=lambda: False,
           progress=lambda done, total: None, limits=ZipLimits()):
        return import_zip(conn, paths, io.BytesIO(data), parent, name, confirm_no_tex=confirm_no_tex,
                          cancelled=cancelled, progress=progress, limits=limits)
    return go


def beside(place):
    """Everything in the location, and the names in the folder above it."""
    return (sorted((str(p.relative_to(place)), p.read_bytes() if p.is_file() else None) for p in place.rglob("*")),
            sorted(p.name for p in place.parent.iterdir()))


def notes(paths):
    folder = paths.data / "imports"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


@pytest.fixture
def nothing_left(conn, paths, place):
    """The test must leave the location as it was, and no project and no note."""
    before = beside(place)
    yield
    assert beside(place) == before and notes(paths) == [] and list_projects(conn) == []


def temp_folder(place):
    return next(p for p in place.iterdir() if p.name.startswith(".mylatex-import-"))


# ---- A good import ------------------------------------------------------------------------------

def test_import_gives_the_same_bytes(run, conn, paths, place):
    big = os.urandom(3 * 1024 * 1024 + 7)
    p, guessed = run(build(E("top/main.tex", TEX), E("top/empty/"), E("top/a/b/data.bin", big, method=8),
                           E("top/.latexmkrc", b"# rc"), E("top/none.txt"), E("top/nothing.txt", method=8),
                           E("__MACOSX/top/._main.tex", b"x"), E("top/inner.zip", SIMPLE)))
    root = place / "thesis"
    found = {q.relative_to(root).as_posix(): q.read_bytes() if q.is_file() else None for q in root.rglob("*")}
    assert found == {"main.tex": TEX, "empty": None, "a": None, "a/b": None, "a/b/data.bin": big,
                     ".latexmkrc": b"# rc", "none.txt": b"", "nothing.txt": b"", "inner.zip": SIMPLE}
    assert (p.path, p.name, p.trust, p.default_root) == (str(root.resolve()), "thesis", "restricted", "main.tex")
    assert guessed is None and get_project(conn, p.id) == p
    assert notes(paths) == [] and sorted(q.name for q in place.iterdir()) == ["mine.txt", "thesis"]


def test_several_main_files_give_none(run):
    p, _ = run(build(E("a.tex", TEX), E("b.tex", TEX)))
    assert p.default_root is None


def test_guessed_name_is_passed_on(run):
    assert run(build(E("main.tex", TEX), E(b"caf\x82.txt", b"x")))[1] == "café.txt"


def test_progress_counts_the_real_bytes(run, monkeypatch):
    monkeypatch.setattr(importzip, "_CHUNK", 1000)
    seen = []
    run(SIMPLE, progress=lambda *a: seen.append(a))
    total = len(TEX) + 2000
    assert seen == [(0, total), (len(TEX), total), (len(TEX) + 1000, total), (total, total)]


def test_drafts_of_a_project_that_was_there_are_adopted(run, conn, paths, place):
    record_project(paths, "gone", str(place.resolve() / "thesis"), "thesis")
    write_draft(paths, "gone", Draft("main.tex", "unsaved", None, "utf-8", "lf", "2026-12-01T00:00:00+00:00"))
    p, _ = run(SIMPLE)
    assert not (paths.drafts / "gone").exists() and any((paths.drafts / p.id).iterdir())


def test_a_draft_that_cannot_be_adopted_does_not_undo_the_import(run, conn, place, monkeypatch):
    monkeypatch.setattr(importzip, "adopt_orphan_drafts", _raises(OSError(5, "no")))
    p, _ = run(SIMPLE)
    assert list_projects(conn) == [p] and (place / "thesis" / "main.tex").is_file()


def test_default_location_is_made_when_missing(run, conn, paths, tmp_path):
    from studio.projects.settings import update_settings
    default = tmp_path / "docs" / "LaTeX"
    update_settings(conn, paths, {"general.default_project_dir": str(default)})
    with pytest.raises(NoTexFiles):
        run(names("a.txt"), parent=default)
    assert not default.parent.exists()
    run(SIMPLE, parent=default)
    assert (default / "thesis" / "main.tex").is_file()


# ---- Refused before anything is written ---------------------------------------------------------

def test_no_tex_asks_first(run, conn, paths, place):
    before = beside(place)
    with pytest.raises(NoTexFiles):
        run(names("notes.txt"))
    assert beside(place) == before and notes(paths) == [] and list_projects(conn) == []
    p, _ = run(names("notes.txt"), confirm_no_tex=True)
    assert p.default_root is None and (place / "thesis" / "notes.txt").is_file()


@pytest.mark.parametrize("make", [lambda p: p.mkdir(), lambda p: p.write_bytes(b"mine")], ids=["folder", "file"])
def test_existing_name_refused(run, conn, paths, place, make):
    make(place / "Thesis")
    before = beside(place)
    with pytest.raises(TargetExists):
        run(SIMPLE)
    assert beside(place) == before and notes(paths) == [] and list_projects(conn) == []


@pytest.mark.parametrize("case", BAD)
def test_corpus_leaves_nothing(run, nothing_left, case):
    make, reason = BAD[case]
    with pytest.raises(ZipRefused) as e:
        run(make(), limits=LOW.get(case, ZipLimits()), confirm_no_tex=True)
    assert e.value.detail["reason"] == reason


def test_disk_space_of_the_target_drive_is_checked(run, nothing_left, monkeypatch, place):
    asked = []

    def usage(path):
        asked.append(Path(path))
        return importzip.shutil._ntuple_diskusage(10**12, 10**12, 5)
    monkeypatch.setattr(importzip.shutil, "disk_usage", usage)
    with pytest.raises(ZipRefused) as e:
        run(SIMPLE)
    assert e.value.detail["reason"] == "disk_space" and asked == [place.resolve()]


def test_location_rules(run, conn, paths, place, tmp_path):
    outer = create_project(conn, paths, tmp_path, "outer", "blank")
    before = beside(place)
    for parent, name, error in [(Path("work"), "x", ProjectPathNotAllowed), (paths.data, "x", ProjectPathNotAllowed),
                                (Path(outer.path), "x", ProjectPathNotAllowed), (tmp_path / "none", "x", NotFound),
                                (place, "a/b", PathOutsideProject), (place, "nul", PathOutsideProject)]:
        with pytest.raises(error):
            run(SIMPLE, name, parent)
        with pytest.raises(error):
            create_project(conn, paths, parent, name, "blank")
    assert beside(place) == before and list(Path(outer.path).iterdir()) == [] and len(list_projects(conn)) == 1


# ---- Failures while unpacking -------------------------------------------------------------------

def _raises(exc):
    def raiser(*args, **kwargs):
        raise exc
    return raiser


# lie.bin unpacks to 5000 bytes.
def _understated(size=10, **limits):
    data = build(E("main.tex", TEX), E("lie.bin", os.urandom(5000), method=8, size=size))
    return data, ZipLimits(**limits)


@pytest.mark.parametrize("limits, reason", [
    ({"file_bytes": 1000}, "file_too_large"), ({"total_bytes": 1000}, "too_large"),
    ({"ratio": 0, "ratio_from_bytes": 1000}, "ratio"), ({}, "damaged")])
def test_lying_sizes_stop_at_the_real_count(run, nothing_left, place, monkeypatch, limits, reason):
    monkeypatch.setattr(importzip, "_CHUNK", 100)
    written = []
    monkeypatch.setattr(importzip, "_remove_folder", _then(
        importzip._remove_folder, lambda folder: written.extend(p.stat().st_size for p in folder.rglob("lie.bin"))))
    if reason == "damaged":  # the first chunk past the declared size is not written
        data, low = _understated(size=250)
    else:  # so that the limit, not the declared size, is what stops it
        data, low = _understated(size=900, **limits)
        monkeypatch.setattr(importzip, "check_zip", _declaring(5000))
    with pytest.raises(ZipRefused) as e:
        run(data, limits=low)
    assert e.value.detail["reason"] == reason
    assert written == [{"damaged": 200, "too_large": 900}.get(reason, 1000)]


def _then(real, first):
    def both(folder, *args):
        first(folder)
        return real(folder, *args)
    return both


def _declaring(size):
    """check_zip, after which the last entry declares `size`: only the limits are left to stop it."""
    real = importzip.check_zip

    def check(*args, **kwargs):
        plan = real(*args, **kwargs)
        plan.files[-1].info.file_size = size
        return plan
    return check


def test_understated_size_with_a_fitting_checksum_is_damaged(run, nothing_left):
    content = os.urandom(5000)
    data = build(E("main.tex", TEX), E("lie.bin", content, method=8, size=10))
    data = data.replace(struct.pack("<L", zlib.crc32(content)), struct.pack("<L", zlib.crc32(content[:10])))
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert zf.read("lie.bin") == content[:10]  # ZipFile alone notices nothing
    with pytest.raises(ZipRefused) as e:
        run(data)
    assert e.value.detail == {"reason": "damaged", "entries": ["lie.bin"], "limit": None}


def test_overstated_size_is_damaged(run, nothing_left):
    with pytest.raises(ZipRefused) as e:
        run(build(E("main.tex", TEX), E("lie.bin", bytes(50), method=8, size=60)))
    assert e.value.detail == {"reason": "damaged", "entries": ["lie.bin"], "limit": None}


def test_wrong_checksum_leaves_nothing(run, nothing_left):
    data = build(E("main.tex", TEX), E("a.bin", b"right content"))
    with pytest.raises(ZipRefused) as e:
        run(data.replace(b"right content", b"wrong content"))
    assert e.value.detail == {"reason": "damaged", "entries": ["a.bin"], "limit": None}


def test_broken_deflate_data_is_damaged(run, nothing_left):
    good = build(E("main.tex", TEX), E("a.bin", os.urandom(1000), method=8))
    at = good.index(b"a.bin") + 5
    with pytest.raises(ZipRefused) as e:
        run(good[:at] + b"\xff" * 20 + good[at + 20:])
    assert e.value.detail["reason"] == "damaged"


def test_cancel_while_unpacking(run, nothing_left, place, monkeypatch):
    monkeypatch.setattr(importzip, "_CHUNK", 100)
    seen = []

    def progress(done, total):
        if done > len(TEX):
            assert temp_folder(place).is_dir()
            seen.append(done)
    with pytest.raises(ImportCancelled):
        run(SIMPLE, cancelled=lambda: bool(seen), progress=progress)
    assert len(seen) == 1  # no further chunk


@pytest.mark.parametrize("function", ["open_zip", "check_zip"])
def test_cancel_while_checking(run, nothing_left, monkeypatch, function):
    state = []
    real = getattr(importzip, function)

    def checked(*args, **kwargs):
        result = real(*args, **kwargs)
        state.append(1)
        return result
    monkeypatch.setattr(importzip, function, checked)
    monkeypatch.setattr(importzip.os, "mkdir", lambda *a: pytest.fail("a folder was made"))
    with pytest.raises(ImportCancelled):
        run(SIMPLE, cancelled=lambda: bool(state))


def test_cancel_just_before_the_rename(run, nothing_left, monkeypatch):
    unpacked = []
    monkeypatch.setattr(importzip, "_unpack", _after(importzip._unpack, lambda: unpacked.append(1)))
    with pytest.raises(ImportCancelled):
        run(SIMPLE, cancelled=lambda: bool(unpacked))


def _after(real, then):
    def both(*args, **kwargs):
        result = real(*args, **kwargs)
        then()
        return result
    return both


@pytest.mark.parametrize("exc, error", [
    (OSError(errno.ENOSPC, "full"), DiskFull), (PermissionError(13, "in use"), FileLocked),
    (OSError(errno.EIO, "broken"), FileOperationFailed)])
def test_disk_full_while_unpacking(run, nothing_left, monkeypatch, exc, error):
    class Full(io.FileIO):
        def write(self, data):
            raise exc
    monkeypatch.setattr(importzip, "open", lambda path, mode: Full(path, "x"), raising=False)
    with pytest.raises(error):
        run(SIMPLE)


@pytest.mark.parametrize("make", [lambda p: p.mkdir(), lambda p: p.write_bytes(b"theirs")], ids=["folder", "file"])
@pytest.mark.parametrize("moment", ["while unpacking", "just before the rename"])
def test_name_taken_while_unpacking(run, conn, paths, place, monkeypatch, make, moment):
    theirs = place / "thesis"
    if moment == "while unpacking":
        monkeypatch.setattr(importzip, "_unpack", _after(importzip._unpack, lambda: make(theirs)))
    else:
        real = importzip._rename_retrying

        def rename(src, dst):
            make(theirs)
            real(src, dst)
        monkeypatch.setattr(importzip, "_rename_retrying", rename)
    with pytest.raises(TargetExists):
        run(SIMPLE)
    assert sorted(p.name for p in place.iterdir()) == ["mine.txt", "thesis"]
    assert theirs.read_bytes() == b"theirs" if theirs.is_file() else list(theirs.iterdir()) == []
    assert notes(paths) == [] and list_projects(conn) == []


def test_location_that_became_a_project_meanwhile(run, conn, paths, place, monkeypatch):
    monkeypatch.setattr(importzip, "_unpack", _after(
        importzip._unpack, lambda: open_project(conn, paths, place, confirm_no_tex=True)))
    with pytest.raises(ProjectPathNotAllowed):
        run(SIMPLE)
    assert [p.name for p in place.iterdir()] == ["mine.txt"] and notes(paths) == []


@pytest.mark.parametrize("kind", ["file", "folder", "file where a folder is"])
def test_a_name_that_exists_already_refuses_the_import(run, nothing_left, monkeypatch, kind):
    """As when an entry is named like the 8.3 short name of another."""
    real = importzip.resolve_in_project
    if kind == "file":
        data, other, same = names("main.tex", "LONGFI~1.TEX"), "LONGFI~1.TEX", "main.tex"
    elif kind == "folder":
        data, other, same = names("a/main.tex", "b/x.tex"), "b", "a"
    else:
        data, other, same = names("longname/main.tex", "LONGNA~1"), "LONGNA~1", "longname"
    monkeypatch.setattr(importzip, "resolve_in_project",
                        lambda root, rel: real(root, same if rel == other else rel))
    with pytest.raises(ZipRefused) as e:
        run(data)
    assert e.value.detail == {"reason": "duplicate", "entries": [other], "limit": None}


@pytest.mark.parametrize("at", ["temporary folder", "folder", "file"])
def test_a_path_windows_finds_too_long(run, nothing_left, monkeypatch, at):
    too_long = OSError(errno.ENOENT, "too long", "x", 206)
    if at == "file":
        monkeypatch.setattr(importzip, "open", _raises(too_long), raising=False)
    else:
        real = os.mkdir
        start = ".mylatex" if at == "temporary folder" else "figures"
        monkeypatch.setattr(importzip.os, "mkdir", lambda path, *a: _raises(too_long)()
                            if Path(path).name.startswith(start) else real(path, *a))
    with pytest.raises(ZipRefused) as e:
        run(SIMPLE)
    assert e.value.detail["reason"] == "path_too_long"
    assert e.value.detail["entries"] == {"temporary folder": [], "folder": ["figures"], "file": ["main.tex"]}[at]


def test_the_longer_of_the_two_folder_names_counts(run, nothing_left, place, monkeypatch):
    seen = []
    real = importzip.check_zip

    def check(zf, longest_base, *args, **kwargs):
        seen.append(longest_base)
        return real(zf, longest_base, *args, **kwargs)
    monkeypatch.setattr(importzip, "check_zip", check)
    for name in ("t", "t" * 60):
        with pytest.raises(NoTexFiles):
            run(names("a.txt"), name)
    base = len(str(place.resolve())) + 1
    assert seen == [base + len(".mylatex-import-") + 8, base + 60]


# ---- Registering fails --------------------------------------------------------------------------

def test_register_fails(run, nothing_left, monkeypatch):
    monkeypatch.setattr(importzip, "_register", _raises(importzip.sqlite3.OperationalError("locked")))
    with pytest.raises(FileOperationFailed):
        run(SIMPLE)


def _swap(place):
    os.rename(place / "thesis", place / "moved")
    (place / "thesis").mkdir()
    (place / "thesis" / "theirs.txt").write_bytes(b"theirs")


def test_register_fails_and_the_folder_is_another_now(run, conn, place, monkeypatch):
    def register(*args):
        _swap(place)
        raise RuntimeError("no")
    monkeypatch.setattr(importzip, "_register", register)
    with pytest.raises(RuntimeError):
        run(SIMPLE)
    assert (place / "thesis" / "theirs.txt").read_bytes() == b"theirs" and (place / "moved" / "main.tex").is_file()


def test_register_fails_but_a_project_is_there(run, conn, paths, place, monkeypatch):
    def register(c, folder, name, trust):
        open_project(conn, paths, folder)  # as another window would
        return importzip_register(c, folder, name, trust)
    importzip_register = importzip._register
    monkeypatch.setattr(importzip, "_register", register)
    with pytest.raises(FileOperationFailed):
        run(SIMPLE)
    assert (place / "thesis" / "main.tex").is_file() and len(list_projects(conn)) == 1 and notes(paths) == []


# ---- Cleaning up --------------------------------------------------------------------------------

def leftover(paths, folder, key="0123abcd"):
    """A note for `folder`, as a crashed import leaves it."""
    (paths.data / "imports").mkdir(exist_ok=True)
    (paths.data / "imports" / f"{key}.json").write_text(json.dumps({"path": str(folder)}), encoding="utf-8")


def filled(folder):
    (folder / "sub").mkdir(parents=True)
    (folder / "sub" / "a.tex").write_bytes(b"x")
    return folder


def test_note_is_there_before_the_folder(run, paths, place, monkeypatch):
    real, seen = os.mkdir, []

    def mkdir(path, *args):
        if Path(path).name.startswith(".mylatex"):
            note = paths.data / "imports" / f"{Path(path).name[-8:]}.json"
            seen.append(json.loads(note.read_text(encoding="utf-8")) == {"path": str(path)})
        real(path, *args)
    monkeypatch.setattr(importzip.os, "mkdir", mkdir)
    run(SIMPLE)
    assert seen == [True]


def test_sweep_removes_noted_folder(paths, place):
    before = beside(place)
    leftover(paths, filled(place / ".mylatex-import-0123abcd"))
    leftover(paths, place / ".mylatex-import-0123abce", "0123abce")  # never made, or renamed already
    sweep_imports(paths)
    assert beside(place) == before and notes(paths) == []


def test_sweep_without_any_import(paths):
    sweep_imports(paths)
    assert notes(paths) == []


@pytest.mark.parametrize("name, key", [
    ("thesis", "0123abcd"), (".mylatex-import-0123abcd", "0123abce"), (".mylatex-import-0123ABCD", "0123abcd"),
    (".mylatex-import-0123abcd2", "0123abcd"), (".mylatex-import-0123abcd ", "0123abcd"),
    (".mylatex-import-0123abcd", "0123ABCD"), (".mylatex-import-", ""), (".mylatex-import-0123abcd", "x0123abcd")])
def test_sweep_leaves_a_name_that_does_not_match(paths, place, name, key):
    folder = filled(place / name.strip())
    leftover(paths, f"{place}\\{name}", key)
    sweep_imports(paths)
    assert (folder / "sub" / "a.tex").is_file()


@pytest.mark.parametrize("content", [
    b"", b"{", b"\xff\xfe", b"[]", b"null", b"{}", b'{"path": 5}', b'{"path": null}', b'{"path": ""}',
    b'{"path": ".mylatex-import-0123abcd"}', b'{"path": "\\u0000/.mylatex-import-0123abcd"}', b"[" * 100_000])
def test_sweep_leaves_what_a_damaged_note_names(paths, place, monkeypatch, content):
    folder = filled(place / ".mylatex-import-0123abcd")
    monkeypatch.chdir(place)
    (paths.data / "imports").mkdir()
    (paths.data / "imports" / "0123abcd.json").write_bytes(content)
    leftover(paths, filled(place / ".mylatex-import-0123abce"), "0123abce")
    sweep_imports(paths)
    assert (folder / "sub" / "a.tex").is_file()
    assert not (place / ".mylatex-import-0123abce").exists()  # the next one is still done


def test_sweep_leaves_others(paths, place, tmp_path):
    unnoted = filled(place / ".mylatex-import-aaaaaaaa")
    target = filled(tmp_path / "precious")
    link = place / ".mylatex-import-0123abcd"
    _winapi.CreateJunction(str(target), str(link))
    leftover(paths, link)
    a_file = place / ".mylatex-import-0123abce"
    a_file.write_bytes(b"x")
    leftover(paths, a_file, "0123abce")
    drive = next(f"{d}:\\" for d in "QXYZWVUTSRPONMLKJIHGFE" if not os.path.exists(f"{d}:\\"))
    leftover(paths, f"{drive}work\\.mylatex-import-0123abcf", "0123abcf")
    sweep_imports(paths)
    assert (unnoted / "sub" / "a.tex").is_file() and (target / "sub" / "a.tex").is_file()
    assert os.path.isjunction(link) and a_file.is_file()
    assert "0123abcf.json" in notes(paths)  # the drive may come back


def test_links_inside_are_not_followed(paths, place, tmp_path):
    target = filled(tmp_path / "precious")
    folder = filled(place / ".mylatex-import-0123abcd")
    _winapi.CreateJunction(str(target), str(folder / "sub" / "link"))
    leftover(paths, folder)
    sweep_imports(paths)
    assert not folder.exists() and (target / "sub" / "a.tex").is_file() and notes(paths) == []


def test_sweep_leaves_the_folder_of_a_running_import(run, paths, place):
    def progress(done, total):
        sweep_imports(paths)
        assert temp_folder(place).is_dir()
    run(SIMPLE, progress=progress)
    assert (place / "thesis" / "main.tex").is_file()


def test_a_folder_that_cannot_be_deleted_keeps_its_note(run, paths, place, monkeypatch, share_lock):
    lock, release = share_lock
    monkeypatch.setattr(importzip, "RETRY_DELAYS_S", ())

    def progress(done, total):
        if done > len(TEX):  # main.tex is written and closed
            lock(temp_folder(place) / "main.tex")
            raise ImportCancelled("stop")
    with pytest.raises(ImportCancelled):
        run(SIMPLE, progress=progress)
    folder = temp_folder(place)
    assert notes(paths) == [f"{folder.name[-8:]}.json"]
    sweep_imports(paths)
    assert folder.exists() and len(notes(paths)) == 1
    release()
    sweep_imports(paths)
    assert not folder.exists() and notes(paths) == []


def test_a_folder_that_was_there_already_is_not_deleted(run, paths, place, monkeypatch):
    """The random name is taken between the look and the making."""
    real = os.mkdir

    def mkdir(path, *args):
        if Path(path).name.startswith(".mylatex"):
            real(path, *args)
            (Path(path) / "theirs.txt").write_bytes(b"theirs")
        real(path, *args)
    monkeypatch.setattr(importzip.os, "mkdir", mkdir)
    with pytest.raises(FileOperationFailed):
        run(SIMPLE)
    assert (temp_folder(place) / "theirs.txt").is_file() and notes(paths) == []
