import os
import threading
import time

import pytest

from studio.files.atomic import hash_bytes
from studio.files.save import recent_writes
from studio.files.watcher import WatchManager


class FakeHub:
    def __init__(self):
        self.events = []

    def publish(self, type, payload):
        self.events.append((type, payload))


@pytest.fixture
def hub():
    return FakeHub()


def wait_for(hub, predicate, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for e in list(hub.events):
            if predicate(e):
                return e
        time.sleep(0.05)
    raise AssertionError(f"timed out; events so far: {hub.events}")


def started(m):
    time.sleep(0.5)  # the native watcher starts asynchronously


def test_external_edit_emits_changed_with_hash(project, hub):
    m = WatchManager(hub); m.ensure("p1", project); started(m)
    (project / "main.tex").write_bytes(b"external\n")
    e = wait_for(hub, lambda e: e[0] == "file.changed" and e[1]["path"] == "main.tex")
    assert e[1]["hash"] == hash_bytes(b"external\n")
    assert e[1]["project_id"] == "p1" and e[1]["change"] == "modified"
    m.stop_all()


def test_own_write_is_ignored(project, hub):
    m = WatchManager(hub); m.ensure("p1", project); started(m)
    recent_writes.note((project / "main.tex").resolve(), hash_bytes(b"mine\n"))
    (project / "main.tex").write_bytes(b"mine\n")
    (project / "marker.tex").write_bytes(b"m")
    wait_for(hub, lambda e: e[0] == "file.changed" and e[1]["path"] == "marker.tex")
    assert not [e for e in hub.events if e[0] == "file.changed" and e[1]["path"] == "main.tex"]
    m.stop_all()


def test_temp_files_are_ignored(project, hub):
    m = WatchManager(hub); m.ensure("p1", project); started(m)
    (project / ".x.abc.studio-tmp").write_bytes(b"x"); (project / "marker.tex").write_bytes(b"m")
    wait_for(hub, lambda e: e[0] == "file.changed" and e[1]["path"] == "marker.tex")
    assert not [e for e in hub.events if "studio-tmp" in str(e[1].get("path"))]
    m.stop_all()


def test_add_and_delete_emit_tree_changed(project, hub):
    m = WatchManager(hub); m.ensure("p1", project); started(m)
    (project / "new.tex").write_bytes(b"x")
    wait_for(hub, lambda e: e[0] == "file.tree_changed")
    hub.events.clear()
    (project / "new.tex").unlink()
    e = wait_for(hub, lambda e: e[0] == "file.changed" and e[1]["change"] == "deleted")
    assert e[1]["hash"] is None
    wait_for(hub, lambda e: e[0] == "file.tree_changed")
    m.stop_all()


def test_watched_root_can_be_renamed_and_reports_missing_once(project, hub, tmp_path):
    m = WatchManager(hub); m.ensure("p1", project); started(m)
    project.rename(tmp_path / "moved")
    wait_for(hub, lambda e: e[0] == "project.missing", timeout=15)
    time.sleep(3)
    assert len([e for e in hub.events if e[0] == "project.missing"]) == 1
    m.stop_all()


def test_watcher_recovers_after_a_file_with_an_undecodable_name(project, hub):
    m = WatchManager(hub); m.ensure("p1", project); started(m)
    (project / "a\ud800.tex").write_bytes(b"x")  # the Rust watcher raises when it sees this name
    time.sleep(3)
    (project / "after.tex").write_bytes(b"x")
    wait_for(hub, lambda e: e[0] == "file.changed" and e[1]["path"] == "after.tex", timeout=15)
    m.stop_all()


def test_limit_evicts_oldest(tmp_path, hub):
    m = WatchManager(hub, max_projects=2)
    for n in "abc":
        (tmp_path / n).mkdir(); m.ensure(n, tmp_path / n)
    assert m.watched() == ["b", "c"]
    m.stop_all()


def test_stop_all_ends_threads(project, hub):
    before = threading.active_count()
    m = WatchManager(hub); m.ensure("p1", project); m.stop_all()
    time.sleep(0.5)
    assert threading.active_count() <= before

def _bounded_marker(project, hub):
    """Modify a pre-existing file after the earlier change settled; its event bounds the wait."""
    time.sleep(1.0)  # well past the 300 ms debounce
    (project / "marker.tex").write_bytes(b"changed")
    wait_for(hub, lambda e: e[0] == "file.changed" and e[1]["path"] == "marker.tex")


def _events_for(hub, path):
    return [e for e in hub.events if e[0] == "file.changed" and e[1]["path"] == path]


def test_real_save_text_emits_no_event_and_no_tree_change(project, hub, conn, paths):
    from conftest import insert_project
    from studio.files.save import save_text
    insert_project(conn, "p1")
    (project / "marker.tex").write_bytes(b"m")
    m = WatchManager(hub); m.ensure("p1", project); started(m)
    save_text(conn, paths, "p1", project, "main.tex", "saved by app\n", hash_bytes(b"hello\n"), "utf-8", "lf")
    _bounded_marker(project, hub)
    m.stop_all()
    assert _events_for(hub, "main.tex") == []
    assert not [e for e in hub.events if e[0] == "file.tree_changed"]


def _handler(project, hub):
    """A _Watch without its thread, so _handle can be fed a batch directly."""
    from studio.files.watcher import _Watch
    w = _Watch.__new__(_Watch)
    w.root, w._hub, w._project_id = project, hub, "p1"
    return w


def _forbid_read(monkeypatch, cloud_path):
    from pathlib import Path
    real = Path.read_bytes

    def guarded(self):
        assert self != cloud_path, "cloud-only file was read"
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", guarded)


def test_freeing_up_space_publishes_nothing(project, hub, monkeypatch):
    from watchfiles import Change
    cloud = project / "chap.tex"
    cloud.write_bytes(b"x")
    monkeypatch.setattr("studio.files.watcher.is_cloud_only", lambda p: p == cloud)
    _forbid_read(monkeypatch, cloud)
    _handler(project, hub)._handle({(Change.modified, str(cloud))})
    assert hub.events == []


def test_cloud_only_add_still_refreshes_tree(project, hub, monkeypatch):
    from watchfiles import Change
    cloud = project / "chap.tex"
    cloud.write_bytes(b"x")
    monkeypatch.setattr("studio.files.watcher.is_cloud_only", lambda p: p == cloud)
    _forbid_read(monkeypatch, cloud)
    _handler(project, hub)._handle({(Change.added, str(cloud))})
    assert hub.events == [("file.tree_changed", {"project_id": "p1"})]


def test_external_replace_is_modified_not_deleted(project, hub, tmp_path):
    (project / "marker.tex").write_bytes(b"m")
    m = WatchManager(hub); m.ensure("p1", project); started(m)
    src = tmp_path / "elsewhere.tmp"
    src.write_bytes(b"replaced externally\n")
    os.replace(src, project / "main.tex")
    e = wait_for(hub, lambda e: e[0] == "file.changed" and e[1]["path"] == "main.tex")
    _bounded_marker(project, hub)
    m.stop_all()
    assert e[1]["change"] == "modified" and e[1]["hash"] == hash_bytes(b"replaced externally\n")
    assert [x[1]["change"] for x in _events_for(hub, "main.tex")] == ["modified"]
    assert not [x for x in hub.events if x[0] == "file.tree_changed"]
