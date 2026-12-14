import hashlib
import os
import subprocess

import pytest

from studio.build import winacl
from studio.config import _is_ours, build_root, default_paths, ensure_dirs
from studio.projects.settings import resolve_settings

SID = "S-1-5-21-1000-2000-3000-1001"
HASH = hashlib.sha256(SID.encode("utf-8")).hexdigest()[:12]
DEFAULT_OWNER = "S-1-5-32-544"  # BUILTIN\Administrators: the default owner of an elevated process's new folders


@pytest.fixture
def fake_acl(tmp_path, monkeypatch):
    """A fake ProgramData and Windows user: records which folders were made owner-only."""
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "programdata"))
    made: list = []
    owners: dict = {}
    monkeypatch.setattr(winacl, "current_user_sid", lambda: SID)
    monkeypatch.setattr(winacl, "default_owner_sid", lambda: DEFAULT_OWNER)
    monkeypatch.setattr(winacl, "make_owner_only", made.append)
    monkeypatch.setattr(winacl, "owner_sid", lambda p: owners.get(os.path.normcase(str(p)), SID))
    return made, owners


def test_build_root_ascii_app_data(tmp_path, fake_acl):
    made, _ = fake_acl
    data = tmp_path / "LocalLaTeXStudio"  # a short ASCII path, as %LOCALAPPDATA% usually is
    assert build_root(data) == (data / "builds", None)
    assert made == [] and not (tmp_path / "programdata").exists()


def test_build_root_non_ascii_falls_back(tmp_path, fake_acl):
    made, _ = fake_acl
    data = tmp_path / "Zoë" / "AppData" / "Local" / "LocalLaTeXStudio"
    root, reason = build_root(data)
    expected = tmp_path / "programdata" / "LocalLaTeXStudio" / "builds" / HASH
    assert root == expected and reason == "not ascii"
    assert expected.is_dir() and made == [expected]
    assert str(root).isascii()


def test_build_root_too_long_falls_back(tmp_path, fake_acl):
    data = tmp_path / ("x" * 150) / "LocalLaTeXStudio"
    root, reason = build_root(data)
    assert root == tmp_path / "programdata" / "LocalLaTeXStudio" / "builds" / HASH and reason == "too long"


def test_build_root_fallback_kept_when_it_is_already_ours(tmp_path, fake_acl):
    made, _ = fake_acl
    existing = tmp_path / "programdata" / "LocalLaTeXStudio" / "builds" / HASH
    existing.mkdir(parents=True)
    assert build_root(tmp_path / "Zoë") == (existing, "not ascii")
    assert made == [existing]  # made owner-only again: an inherited DACL left on it is closed


def test_build_root_fallback_owned_by_the_default_owner_is_ours(tmp_path, fake_acl):
    # An elevated MyLaTeX (as on GitHub's runner) makes folders owned by its token's default owner, not its user.
    made, owners = fake_acl
    existing = tmp_path / "programdata" / "LocalLaTeXStudio" / "builds" / HASH
    existing.mkdir(parents=True)
    owners[os.path.normcase(str(existing))] = DEFAULT_OWNER
    assert build_root(tmp_path / "Zoë") == (existing, "not ascii")
    assert made == [existing]


def test_build_root_refuses_foreign_owner(tmp_path, fake_acl):
    # A third SID: neither the user nor the token's default owner.
    made, owners = fake_acl
    existing = tmp_path / "programdata" / "LocalLaTeXStudio" / "builds" / HASH
    existing.mkdir(parents=True)
    (existing / "theirs.txt").write_bytes(b"keep")
    owners[os.path.normcase(str(existing))] = "S-1-5-21-9-9-9-500"
    assert build_root(tmp_path / "Zoë") == (None, "not yours")
    assert made == [] and (existing / "theirs.txt").read_bytes() == b"keep"


def _junction(link, target):
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


def test_build_root_refuses_junction(tmp_path, fake_acl):
    made, _ = fake_acl
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    parent = tmp_path / "programdata" / "LocalLaTeXStudio" / "builds"
    parent.mkdir(parents=True)
    _junction(parent / HASH, elsewhere)
    assert build_root(tmp_path / "Zoë") == (None, "not yours")
    assert made == [] and list(elsewhere.iterdir()) == []


def test_build_root_refuses_a_junction_above_it(tmp_path, fake_acl):
    made, _ = fake_acl
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (tmp_path / "programdata").mkdir()
    _junction(tmp_path / "programdata" / "LocalLaTeXStudio", elsewhere)
    assert build_root(tmp_path / "Zoë") == (None, "not yours")
    assert made == [] and not (elsewhere / "builds" / HASH).exists()


def test_paths_carry_the_build_root_and_its_reason(tmp_path, fake_acl):
    p = default_paths(tmp_path / "app", tmp_path / "Zoë")
    assert p.output_root == tmp_path / "programdata" / "LocalLaTeXStudio" / "builds" / HASH
    assert p.build_root_reason == "not ascii"
    unset = default_paths(tmp_path / "app", tmp_path / "data")
    assert unset.output_root == tmp_path / "data" / "builds" and unset.build_root_reason is None


def test_output_root_default_is_build_root(conn, paths):
    assert paths.output_root == paths.data / "builds"
    assert resolve_settings(conn, paths)["general.output_root"].value == str(paths.data / "builds")


def test_unset_build_root_has_no_default_and_ensure_dirs_skips_it(tmp_path, fake_acl):
    made, owners = fake_acl
    existing = tmp_path / "programdata" / "LocalLaTeXStudio" / "builds" / HASH
    existing.mkdir(parents=True)
    owners[os.path.normcase(str(existing))] = "S-1-5-21-9-9-9-500"
    p = default_paths(tmp_path / "app", tmp_path / "Zoë")
    assert p.output_root is None and p.build_root_reason == "not yours"
    ensure_dirs(p)  # must not fail on the unset root
    from studio.db import connect, migrate
    c = connect(p.db_file)
    try:
        migrate(c)
        assert resolve_settings(c, p)["general.output_root"].value is None
    finally:
        c.close()


def test_the_fallback_is_checked_again_before_each_use(tmp_path, fake_acl):
    from studio.config import usable_build_folder
    from studio.errors import BuildFolderUnset
    _, owners = fake_acl
    p = default_paths(tmp_path / "app", tmp_path / "Zoë")
    root = p.output_root
    assert usable_build_folder(p, str(root)) == root
    owners[os.path.normcase(str(root))] = "S-1-5-21-9-9-9-500"  # taken over after start-up
    with pytest.raises(BuildFolderUnset) as e:
        usable_build_folder(p, str(root))
    assert e.value.detail["reason"] == "not yours"
    owners.clear()
    root.rmdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _junction(root, elsewhere)  # swapped for a junction after start-up
    with pytest.raises(BuildFolderUnset):
        usable_build_folder(p, str(root))
    assert usable_build_folder(p, str(tmp_path / "chosen")) == tmp_path / "chosen"  # a chosen folder: as it is
    with pytest.raises(BuildFolderUnset):
        usable_build_folder(p, None)


def test_forget_leaves_build_files_when_the_fallback_is_no_longer_yours(tmp_path, fake_acl):
    from studio.build.outputs import MARKER
    from studio.db import connect, migrate
    from studio.projects.registry import forget_project, open_project
    _, owners = fake_acl
    p = default_paths(tmp_path / "app", tmp_path / "Zoë")
    ensure_dirs(p)
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "main.tex").write_bytes(b"x")
    c = connect(p.db_file)
    try:
        migrate(c)
        q = open_project(c, p, proj)
        out = p.output_root / q.output_slug
        out.mkdir()
        (out / MARKER).write_text("pdflatex\n", encoding="utf-8")
        owners[os.path.normcase(str(p.output_root))] = "S-1-5-21-9-9-9-500"
        forget_project(c, p, q.id)
    finally:
        c.close()
    assert (out / MARKER).is_file()


def test_a_folder_this_process_makes_is_owned_by_it_for_real(tmp_path):
    """The real win32 calls: a plain mkdir is owned by the user or, when elevated, the token's default owner."""
    d = tmp_path / "made"
    d.mkdir()
    assert winacl.owner_sid(d) in (winacl.current_user_sid(), winacl.default_owner_sid())
    assert _is_ours(d)


def test_take_ownership_for_real(tmp_path):
    d = tmp_path / "taken"
    d.mkdir()
    winacl.take_ownership(d)
    assert winacl.owner_sid(d) == winacl.current_user_sid()


def test_make_owner_only_for_real(tmp_path):
    """The real win32 calls: the folder is owned by this user, who alone has access, and nothing is inherited."""
    d = tmp_path / "owned"
    d.mkdir()
    winacl.make_owner_only(d)
    assert winacl.owner_sid(d) == winacl.current_user_sid()
    out = subprocess.run(["icacls", str(d)], capture_output=True, text=True, check=True).stdout
    aces = [line for line in out.splitlines()[:-1] if ":(" in line]
    assert len(aces) == 1 and "(OI)(CI)(F)" in aces[0] and "(I)" not in out
