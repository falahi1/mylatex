from datetime import datetime, timedelta, timezone

import pytest

from studio.build.cache import _trim_previews, clean, size
from studio.build.outputs import MARKER
from studio.build.store import create_build, get_build, set_status
from studio.config import BUILD_ROOT_MIGRATED
from studio.db import connect
from studio.errors import InvalidSetting
from studio.projects.settings import update_settings

from conftest import insert_project

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
MB = 1024 * 1024


def _opened(conn, pid, days_ago):
    conn.execute("UPDATE projects SET last_opened_at = ? WHERE id = ?",
                 ((NOW - timedelta(days=days_ago)).isoformat(), pid))


def _build_folder(paths, slug, nbytes=1000, mark=True):
    d = paths.output_root / slug
    d.mkdir(parents=True)
    if mark:
        (d / MARKER).write_bytes(b"")
    with open(d / "main.pdf", "wb") as f:
        f.truncate(nbytes)  # logical size only: a 60 MB test file costs nothing
    return d


def _previews(conn, paths, pid, names):
    """Builds b<name> with a stored preview each, oldest first."""
    d = paths.previews / pid
    d.mkdir(parents=True, exist_ok=True)
    for n in names:
        create_build(conn, f"{pid}-{n}", pid, "main.tex", "pdflatex")
        (d / f"{pid}-{n}.pdf").write_bytes(b"%PDF")
        set_status(conn, f"{pid}-{n}", "succeeded", pdf_preview_path=str(d / f"{pid}-{n}.pdf"))
    return d


def _clean(conn, paths, **kw):
    kw.setdefault("busy", set())
    kw.setdefault("open_projects", set())
    return clean(conn, paths, now=NOW, **kw)


def test_cleanup_removes_orphan_slugs(conn, paths):
    gone = _build_folder(paths, "gone", 5000)
    foreign = _build_folder(paths, "foreign", 10, mark=False)  # not Studio's: marker-guarded
    freed = _clean(conn, paths)
    assert not gone.exists() and foreign.exists()
    assert freed >= 5000


def test_cleanup_and_clear_keep_empty_folders_studio_did_not_mark(conn, paths):
    """A user-chosen Build folder may hold the user's own empty folders: only Studio's marked ones go."""
    empty = paths.output_root / "empty"
    empty.mkdir(parents=True)
    tree = paths.output_root / "tree"
    (tree / "a" / "b").mkdir(parents=True)
    (tree / "c").mkdir()
    nested = _build_folder(paths, "nested", mark=False)  # slug/sub built first: only sub/ carries the marker
    (nested / "main.pdf").unlink()
    (nested / "sub").mkdir()
    (nested / "sub" / MARKER).write_bytes(b"")
    insert_project(conn, "tree")  # a project's slug that holds only unmarked empty folders
    _opened(conn, "tree", 400)
    _clean(conn, paths)
    _clean(conn, paths, everything=True)
    assert empty.is_dir() and (tree / "a" / "b").is_dir() and (tree / "c").is_dir()
    assert not nested.exists()  # a slug folder holding only Studio's marked folders still goes


def test_cleanup_clears_projects_older_than_keep_days(conn, paths):
    for pid in ("old", "fresh"):
        insert_project(conn, pid)
        _build_folder(paths, pid)
        _previews(conn, paths, pid, ["1", "2"])
    _opened(conn, "old", 40)
    _opened(conn, "fresh", 1)
    freed = _clean(conn, paths)
    assert not (paths.output_root / "old").exists() and (paths.output_root / "fresh").exists()
    assert freed > 1000
    # the last good preview of a cleared project is kept, the older copy goes
    assert sorted(f.name for f in (paths.previews / "old").iterdir()) == ["old-2.pdf"]
    assert get_build(conn, "old-2").pdf_preview_path and get_build(conn, "old-1").pdf_preview_path is None
    assert len(list((paths.previews / "fresh").iterdir())) == 2


def test_cleanup_enforces_size_cap_oldest_first(conn, paths):
    update_settings(conn, paths, {"build.max_mb": 100})
    for pid, days in (("a", 5), ("b", 3), ("c", 1)):
        insert_project(conn, pid)
        _build_folder(paths, pid, 60 * MB)
        _opened(conn, pid, days)
    assert size(paths) >= 180 * MB
    _clean(conn, paths)
    assert [p.name for p in paths.output_root.iterdir()] == ["c"]  # a, then b, until under 100 MB
    assert size(paths) <= 100 * MB


def test_cleanup_skips_busy_and_open_projects(conn, paths):
    for pid in ("busy", "open", "idle"):
        insert_project(conn, pid)
        _build_folder(paths, pid)
        _opened(conn, pid, 40)
    _clean(conn, paths, busy={"busy"}, open_projects={"open"})
    assert sorted(p.name for p in paths.output_root.iterdir()) == ["busy", "open"]


def test_cleanup_never_touches_history_drafts_or_project_folders(conn, paths, tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "main.tex").write_text("x")
    insert_project(conn, "p")
    conn.execute("UPDATE projects SET path = ? WHERE id = 'p'", (str(proj),))
    _opened(conn, "p", 40)
    _build_folder(paths, "p")
    kept = [paths.history / "h.txt", paths.drafts / "d.txt", proj / "main.tex"]
    for f in kept[:2]:
        f.write_text("keep")
    _clean(conn, paths, everything=True)
    assert not (paths.output_root / "p").exists()
    assert all(f.is_file() for f in kept)


def test_clear_everything_spares_busy_and_open(conn, paths):
    for pid in ("busy", "open", "idle"):
        insert_project(conn, pid)
        _build_folder(paths, pid)
        _opened(conn, pid, 0)  # recent: only everything=True clears them
    assert _clean(conn, paths) == 0
    freed = _clean(conn, paths, busy={"busy"}, open_projects={"open"}, everything=True)
    assert sorted(p.name for p in paths.output_root.iterdir()) == ["busy", "open"]
    assert freed >= 1000


def test_cleanup_never_touches_the_folders_of_earlier_versions(conn, paths):
    old = _build_folder(paths, "oldpdfs", 700)  # a marked folder inside the build root ...
    (paths.data / BUILD_ROOT_MIGRATED).write_text(str(old), encoding="utf-8")  # ... that an earlier version used
    insert_project(conn, "p")
    _build_folder(paths, "p")
    _clean(conn, paths, everything=True)
    assert (old / "main.pdf").is_file() and not (paths.output_root / "p").exists()
    # and when the whole build root is such a folder, nothing is removed
    (paths.data / BUILD_ROOT_MIGRATED).write_text(str(paths.output_root), encoding="utf-8")
    insert_project(conn, "q")
    _build_folder(paths, "q")
    assert _clean(conn, paths, everything=True) == 0 and (paths.output_root / "q").exists()


def test_the_build_folder_setting_refuses_a_folder_of_earlier_versions(conn, paths, tmp_path):
    old = tmp_path / "old pdfs"
    (old / "sub").mkdir(parents=True)
    (paths.data / BUILD_ROOT_MIGRATED).write_text(str(old), encoding="utf-8")
    for bad in (old, old / "sub", paths.root / "Compiled PDFs"):
        with pytest.raises(InvalidSetting, match="holds PDFs from an earlier version; choose another"):
            update_settings(conn, paths, {"general.output_root": str(bad)})
    update_settings(conn, paths, {"general.output_root": str(tmp_path / "fine")})


def test_a_busy_project_is_not_cleared_even_if_a_build_starts_meanwhile(conn, paths):
    """The guard runs each clearing under the build manager's lock; a Conflict means it was busy."""
    from studio.errors import Conflict
    insert_project(conn, "p")
    _build_folder(paths, "p")

    def guard(_pid, _fn):
        raise Conflict("busy", {})

    assert _clean(conn, paths, everything=True, guard=guard) == 0 and (paths.output_root / "p").exists()


def test_an_orphan_that_got_a_project_meanwhile_is_not_removed(conn, paths, monkeypatch):
    """A project registered (and built) between listing the build folders and removing the orphans keeps its folder."""
    import studio.build.cache as cache
    mine = _build_folder(paths, "late", 300)
    real = cache._orphan_slugs

    def listing_then_a_project_appears(root, known):
        found = real(root, known)
        insert_project(conn, "late")  # output_slug "late"
        return found

    monkeypatch.setattr(cache, "_orphan_slugs", listing_then_a_project_appears)
    assert _clean(conn, paths) == 0 and (mine / "main.pdf").is_file()


def test_the_post_build_cleanup_spares_the_project_that_just_built(app, conn, paths):
    """With no window open (an agent built), a project over keep_days must keep its folder and its preview."""
    insert_project(conn, "p")
    insert_project(conn, "other")
    for pid in ("p", "other"):
        _build_folder(paths, pid)
        _previews(conn, paths, pid, ["1", "2"])
        _opened(conn, pid, 400)
    app.state.builds.after_build("p")  # what the worker calls when a build of p finished
    assert (paths.output_root / "p").is_dir() and len(list((paths.previews / "p").iterdir())) == 2
    assert not (paths.output_root / "other").exists()  # others are cleaned as before
    assert [f.name for f in (paths.previews / "other").iterdir()] == ["other-2.pdf"]


def test_a_cleared_project_keeps_a_preview_of_its_last_good_build(conn, paths):
    insert_project(conn, "p")
    _build_folder(paths, "p")
    _previews(conn, paths, "p", ["1"])
    _opened(conn, "p", 400)
    _clean(conn, paths)
    assert [f.name for f in (paths.previews / "p").iterdir()] == ["p-1.pdf"] and get_build(conn, "p-1").pdf_preview_path


def test_trim_previews_keeps_the_kept_previews_synctex_copy(conn, paths):
    insert_project(conn, "p")
    folder = _previews(conn, paths, "p", ["a", "b"])  # b is the newest build's
    for n in ("a", "b"):
        (folder / f"p-{n}.synctex.gz").write_bytes(b"sync")
    _trim_previews(conn, paths, "p")
    assert {f.name for f in folder.iterdir()} == {"p-b.pdf", "p-b.synctex.gz"}


def test_cache_routes(client, paths):
    c = connect(paths.db_file)
    try:
        insert_project(c, "p")
    finally:
        c.close()
    _build_folder(paths, "p", 4096)
    got = client.get("/api/v1/builds/cache").json()
    assert got["bytes"] >= 4096 and got["folder"] == str(paths.output_root) and got["fallback_reason"] is None
    assert client.post("/api/v1/builds/cache/clear").json()["freed"] >= 4096
    assert not (paths.output_root / "p").exists()
    assert client.get("/api/v1/builds/cache").json()["bytes"] == 0
