"""GET and DELETE /drafts/{id}: one project's drafts for any draft folder, including orphans and missing folders."""
import shutil
from datetime import datetime, timezone

import pytest

from studio.files.drafts import Draft, record_project, write_draft

ORPHAN = "a" * 32


def _draft(paths, pid, rel, content="mine\n"):
    write_draft(paths, pid, Draft(rel, content, None, "utf-8", "lf", datetime.now(timezone.utc).isoformat()))


@pytest.fixture
def pid(client, project):
    return client.post("/api/v1/projects/open", json={"path": str(project)}).json()["id"]


def test_orphan_drafts_can_be_read_and_deleted(client, paths):
    _draft(paths, ORPHAN, "a.tex", "orphan text\n")
    _draft(paths, ORPHAN, "b.tex")
    record_project(paths, ORPHAN, "D:/old/folder", "old")
    got = client.get(f"/api/v1/drafts/{ORPHAN}").json()
    assert [d["path"] for d in got] == ["a.tex", "b.tex"]
    assert got[0]["content"] == "orphan text\n"
    assert set(got[0]) == {"path", "content", "base_hash", "encoding", "eol", "saved_at"}
    assert client.delete(f"/api/v1/drafts/{ORPHAN}", params={"path": "a.tex"}).status_code == 204
    assert [d["path"] for d in client.get(f"/api/v1/drafts/{ORPHAN}").json()] == ["b.tex"]


def test_draft_of_a_project_with_a_missing_folder_can_be_deleted(client, pid, project, paths):
    _draft(paths, pid, "main.tex")
    shutil.rmtree(project)
    assert client.delete(f"/api/v1/drafts/{pid}", params={"path": "main.tex"}).status_code == 204
    assert client.get(f"/api/v1/drafts/{pid}").status_code == 404  # nothing left


def test_unknown_path_or_unknown_id_is_404(client, paths):
    _draft(paths, ORPHAN, "a.tex")
    r = client.delete(f"/api/v1/drafts/{ORPHAN}", params={"path": "nope.tex"})
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert client.delete(f"/api/v1/drafts/{'b' * 32}", params={"path": "a.tex"}).status_code == 404
    assert client.get(f"/api/v1/drafts/{'b' * 32}").status_code == 404
    assert [d["path"] for d in client.get(f"/api/v1/drafts/{ORPHAN}").json()] == ["a.tex"]


@pytest.mark.parametrize("bad", ["..", "%2e%2e", "a" * 31, "A" * 32, "..%5Cdata", "x.y", "a" * 32 + "%2F.."])
def test_ids_that_are_not_project_ids_are_refused(client, paths, bad):
    (paths.drafts.parent / "secret").mkdir(exist_ok=True)
    assert client.get(f"/api/v1/drafts/{bad}").status_code in (404, 400)
    assert client.delete(f"/api/v1/drafts/{bad}", params={"path": "a.tex"}).status_code in (404, 400)
    assert (paths.drafts.parent / "secret").is_dir()


def test_path_is_matched_exactly_not_used_as_a_file_name(client, paths):
    _draft(paths, ORPHAN, "a.tex")
    for path in ("../a.tex", r"..\a.tex", "A.TEX ", "", "sub/../a.tex"):
        r = client.delete(f"/api/v1/drafts/{ORPHAN}", params={"path": path})
        assert r.status_code == 404, path
    assert len(client.get(f"/api/v1/drafts/{ORPHAN}").json()) == 1
