from pathlib import Path

import pytest

from studio.build.store import create_build, set_status
from studio.db import connect

API = "/api/v1"


@pytest.fixture
def pid(client, project):
    return client.post(f"{API}/projects/open", json={"path": str(project)}).json()["id"]


@pytest.fixture
def events(app, monkeypatch):
    """Every (type, payload) the app publishes on its hub."""
    seen = []
    real = app.state.hub.publish
    monkeypatch.setattr(app.state.hub, "publish",
                        lambda type, payload: (seen.append((type, payload)), real(type, payload))[1])
    return seen


@pytest.fixture
def opened(monkeypatch):
    """Replaces the Explorer / default-program seam; nothing real is opened."""
    calls = []
    monkeypatch.setattr("studio.api.routes_builds._open_folder", calls.append)
    return calls


@pytest.fixture
def built_project(client, pid, paths):
    """A project with a fake succeeded build row and a dummy PDF at its output path. No TeX runs."""
    slug = client.get(f"{API}/projects/{pid}").json()["output_slug"]
    conn = connect(paths.db_file)
    try:
        create_build(conn, "b1", pid, "main.tex", "pdflatex")
        set_status(conn, "b1", "succeeded")
    finally:
        conn.close()
    out_dir = paths.output_root / slug
    out_dir.mkdir(parents=True)
    pdf = out_dir / "main.pdf"
    pdf.write_bytes(b"%PDF-1.5 fake")
    return pid, pdf


def test_ui_settings_defaults_and_bounds(client):
    s = client.get(f"{API}/settings").json()
    assert s["ui.font"]["value"] == "IBM Plex Sans"
    assert s["ui.scale"]["value"] == 100
    assert s["editor.font"]["value"] == "IBM Plex Mono"
    for bad in (151, 89):
        r = client.patch(f"{API}/settings", json={"ui.scale": bad})
        assert r.status_code == 400 and r.json()["code"] == "invalid_setting"
    assert client.patch(f"{API}/settings", json={"ui.scale": 150}).status_code == 200
    assert client.patch(f"{API}/settings", json={"ui.scale": 90}).status_code == 200


def test_ui_settings_not_project_overridable(client, pid):
    for key, value in (("ui.font", "Inter"), ("ui.scale", 110)):
        r = client.patch(f"{API}/projects/{pid}/settings", json={key: value})
        assert r.status_code == 400 and r.json()["code"] == "invalid_setting"


def test_settings_patch_publishes_settings_changed(client, pid, events):
    client.patch(f"{API}/settings", json={"ui.scale": 110})
    assert [e for e in events if e[0] == "settings.changed"] == [("settings.changed", {"project_id": None})]
    events.clear()
    client.patch(f"{API}/projects/{pid}/settings", json={"editor.font_size": 15})
    assert [e for e in events if e[0] == "settings.changed"] == [("settings.changed", {"project_id": pid})]
    events.clear()
    client.patch(f"{API}/settings", json={"ui.scale": 500})  # refused: nothing published
    assert [e for e in events if e[0] == "settings.changed"] == []


LAYOUT = {"tree_px": 240, "tree_visible": False, "pdf_px": 500, "bottom_px": 180,
          "bottom_visible": True, "bottom_user_set": True}


def test_session_layout_round_trips(client, paths):
    window = {"project_id": "p1", "tabs": [], "active_tab": None}
    assert client.put(f"{API}/session", json={"windows": [{**window, "layout": LAYOUT}]}).status_code == 204
    assert client.get(f"{API}/session").json()["session"]["windows"][0]["layout"] == LAYOUT
    # an older session file has no layout
    paths.session_file.write_text('{"windows": [{"project_id": "p1", "tabs": [], "active_tab": null}]}')
    assert client.get(f"{API}/session").json()["session"]["windows"][0]["layout"] is None
    # negative sizes are refused
    bad = {**LAYOUT, "tree_px": -1}
    assert client.put(f"{API}/session", json={"windows": [{**window, "layout": bad}]}).status_code == 422


def test_session_partial_layout_gets_interface_defaults(client):
    window = {"project_id": "p1", "tabs": [], "active_tab": None, "layout": {}}
    assert client.put(f"{API}/session", json={"windows": [window]}).status_code == 204
    assert client.get(f"{API}/session").json()["session"]["windows"][0]["layout"] == {
        "tree_px": 200, "tree_visible": True, "pdf_px": 0, "bottom_px": 104,
        "bottom_visible": True, "bottom_user_set": False}


def test_open_pdf_refuses_root_outside_output(client, built_project, opened, paths):
    pid, _ = built_project
    conn = connect(paths.db_file)
    try:
        create_build(conn, "b2", pid, "../x/main.tex", "pdflatex")
        set_status(conn, "b2", "succeeded")
    finally:
        conn.close()
    r = client.post(f"{API}/builds/b2/open-pdf")
    assert r.status_code == 409 and r.json()["code"] == "output_not_owned"
    assert opened == []


def test_reveal_project_opens_its_folder(client, pid, project, opened):
    assert client.post(f"{API}/projects/{pid}/reveal").status_code == 204
    assert [str(p) for p in opened] == [str(project)]


def test_open_pdf_opens_output_pdf(client, built_project, opened):
    _, pdf = built_project
    assert client.post(f"{API}/builds/b1/open-pdf").status_code == 204
    assert opened == [pdf]


def test_open_pdf_missing_file_404(client, built_project, opened):
    _, pdf = built_project
    pdf.unlink()
    r = client.post(f"{API}/builds/b1/open-pdf")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert r.json()["message"] == "The PDF of this build no longer exists"
    assert opened == []
    assert client.post(f"{API}/builds/nope/open-pdf").status_code == 404


def _changed(events):
    return [e for e in events if e[0] == "projects.changed"]


def test_project_changes_publish_projects_changed(client, project, tmp_path, monkeypatch, events):
    """Every window reloads its list (and leaves a removed or deleted project) on projects.changed."""
    from studio.projects import registry
    pid = client.post(f"{API}/projects/open", json={"path": str(project)}).json()["id"]
    events.clear()

    assert client.patch(f"{API}/projects/{pid}", json={"pinned": True}).status_code == 200
    assert _changed(events) == [("projects.changed", {"project_id": pid, "kind": "updated"})]
    events.clear()
    assert client.patch(f"{API}/projects/{pid}", json={"trust": "bogus"}).status_code == 422  # refused: nothing
    assert _changed(events) == []

    assert client.post(f"{API}/projects/{pid}/rename", json={"name": "renamed"}).status_code == 200
    assert _changed(events) == [("projects.changed", {"project_id": pid, "kind": "renamed"})]
    events.clear()

    r = client.post(f"{API}/projects/{pid}/duplicate")
    assert r.status_code == 201
    copy = r.json()["id"]
    assert _changed(events) == [("projects.changed", {"project_id": copy, "kind": "duplicated"})]
    events.clear()

    renamed = Path(client.get(f"{API}/projects/{pid}").json()["path"])
    client.app.state.watch.stop_all()
    renamed.rename(tmp_path / "moved")
    assert client.post(f"{API}/projects/{pid}/relink", json={"new_path": str(tmp_path / "moved")}).status_code == 200
    assert _changed(events) == [("projects.changed", {"project_id": pid, "kind": "relinked"})]
    events.clear()

    assert client.delete(f"{API}/projects/{copy}?mode=forget").status_code == 204
    assert _changed(events) == [("projects.changed", {"project_id": copy, "kind": "removed"})]
    events.clear()

    monkeypatch.setattr(registry, "send2trash", lambda path: None)
    assert client.delete(f"{API}/projects/{pid}?mode=delete").status_code == 204
    assert _changed(events) == [("projects.changed", {"project_id": pid, "kind": "deleted"})]
    events.clear()
    assert client.delete(f"{API}/projects/{pid}?mode=forget").status_code == 404  # unknown now: nothing
    assert _changed(events) == []
