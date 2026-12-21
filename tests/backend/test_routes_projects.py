import pytest


def test_open_get_list_flow(client, project):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    assert client.get(f"/api/v1/projects/{p['id']}").json()["path"] == p["path"]
    assert [x["id"] for x in client.get("/api/v1/projects").json()] == [p["id"]]


def test_project_json_has_roots(client, project):
    (project / "main.tex").write_bytes(b"\\documentclass{article}\n")
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    assert p["roots"] == ["main.tex"] and p["default_root"] == "main.tex" and p["missing"] is False
    assert client.get(f"/api/v1/projects/{p['id']}/analysis/roots").json()[0]["rel_path"] == "main.tex"


def test_open_refuses_app_folder_with_code(client, paths):
    r = client.post("/api/v1/projects/open", json={"path": str(paths.root)})
    assert r.status_code == 400 and r.json()["code"] == "project_path_not_allowed"


def test_create_returns_201_trusted(client, tmp_path):
    r = client.post("/api/v1/projects", json={"parent_path": str(tmp_path), "name": "R", "skeleton": "default"})
    assert r.status_code == 201 and r.json()["trust"] == "trusted"


def test_patch_project_and_trust_validation(client, project):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    r = client.patch(f"/api/v1/projects/{p['id']}", json={"pinned": True, "trust": "trusted"})
    assert r.status_code == 200 and r.json()["pinned"] is True and r.json()["trust"] == "trusted"
    r = client.patch(f"/api/v1/projects/{p['id']}", json={"trust": "bogus"})
    assert r.status_code == 422 and r.json()["code"] == "invalid_request"


def test_relink(client, project, tmp_path):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    client.app.state.watch.stop_all()
    project.rename(tmp_path / "moved")
    r = client.post(f"/api/v1/projects/{p['id']}/relink", json={"new_path": str(tmp_path / "moved")})
    assert r.status_code == 200 and r.json()["missing"] is False
    assert p["id"] in client.app.state.watch.watched()


def test_delete_requires_forget_mode_and_leaves_files(client, project):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    assert client.delete(f"/api/v1/projects/{p['id']}").status_code == 400
    assert client.delete(f"/api/v1/projects/{p['id']}?mode=forget").status_code == 204
    assert (project / "main.tex").exists()
    assert p["id"] not in client.app.state.watch.watched()


def test_unknown_project_is_404(client):
    r = client.get("/api/v1/projects/nope")
    assert r.status_code == 404 and r.json()["code"] == "not_found"


def test_settings_report_sources(client):
    assert client.patch("/api/v1/settings", json={"compile.timeout_s": 200}).status_code == 200
    assert client.get("/api/v1/settings").json()["compile.timeout_s"] == {"value": 200, "source": "global", "warning": None,
                                                                             "project_override": True}


def test_project_settings_override(client, project):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    url = f"/api/v1/projects/{p['id']}/settings"
    assert client.patch(url, json={"editor.font_size": 20}).status_code == 200
    assert client.get(url).json()["editor.font_size"]["source"] == "project"
    assert client.get("/api/v1/settings").json()["editor.font_size"]["source"] == "default"


def test_invalid_setting_is_400(client):
    assert client.patch("/api/v1/settings", json={"nope": 1}).json()["code"] == "invalid_setting"


def test_missing_project_routes_return_project_missing(client, project, tmp_path):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    client.app.state.watch.stop_all(); project.rename(tmp_path / "moved")
    r = client.get(f"/api/v1/projects/{p['id']}/tree")
    assert r.status_code == 404 and r.json()["code"] == "project_missing"
    assert client.get(f"/api/v1/projects/{p['id']}").json()["missing"] is True


def test_empty_and_relative_paths_are_refused(client, project):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    for bad in ("", "."):
        r = client.post("/api/v1/projects/open", json={"path": bad})
        assert r.status_code == 400 and r.json()["code"] == "project_path_not_allowed"
        r = client.post(f"/api/v1/projects/{p['id']}/relink", json={"new_path": bad})
        assert r.status_code == 400
        r = client.post("/api/v1/projects", json={"parent_path": bad, "name": "R", "skeleton": "blank"})
        assert r.status_code == 400
    assert client.get(f"/api/v1/projects/{p['id']}").json()["path"] == p["path"]


def test_open_without_tex_is_409_until_confirmed(client, tmp_path):
    (tmp_path / "docs").mkdir()
    r = client.post("/api/v1/projects/open", json={"path": str(tmp_path / "docs")})
    assert r.status_code == 409 and r.json()["code"] == "no_tex_files"
    r = client.post("/api/v1/projects/open", json={"path": str(tmp_path / "docs"), "confirm_no_tex": True})
    assert r.status_code == 200


def test_relink_same_project_keeps_trust_and_article_skeleton(client, project, tmp_path):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    client.patch(f"/api/v1/projects/{p['id']}", json={"trust": "trusted"})
    new = tmp_path / "moved"; new.mkdir()
    r = client.post(f"/api/v1/projects/{p['id']}/relink", json={"new_path": str(new), "same_project": True})
    assert r.json()["trust"] == "trusted"
    a = client.post("/api/v1/projects", json={"parent_path": str(tmp_path), "name": "Paper", "skeleton": "article"})
    assert a.status_code == 201 and "main.tex" in a.json()["roots"]


def _open_with_output(client, project, paths):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    from studio.build.outputs import MARKER
    out = paths.output_root / p["output_slug"]
    out.mkdir(parents=True)
    (out / MARKER).write_text("pdflatex\n", encoding="utf-8")
    (out / "main.pdf").write_bytes(b"%PDF")
    return p, out


def test_rename_route_and_watcher(client, project, paths):
    p, _ = _open_with_output(client, project, paths)
    r = client.post(f"/api/v1/projects/{p['id']}/rename", json={"name": "renamed"})
    assert r.status_code == 200 and r.json()["name"] == "renamed"
    assert (project.parent / "renamed" / "main.tex").exists()
    assert p["id"] in client.app.state.watch.watched()
    assert client.app.state.watch._watches[p["id"]].root == (project.parent / "renamed").resolve()


def test_rename_missing_folder_is_project_missing(client, project):
    import shutil
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    client.app.state.watch.stop_all()
    shutil.rmtree(project)
    r = client.post(f"/api/v1/projects/{p['id']}/rename", json={"name": "renamed"})
    assert r.status_code == 404 and r.json()["code"] == "project_missing"


def test_rename_during_build_is_409(client, project, monkeypatch):
    from studio.errors import Conflict
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()

    def busy(project_id, fn):
        raise Conflict("A build of this project is running or queued", {"build_id": "b1"})
    monkeypatch.setattr(client.app.state.builds, "run_if_no_build", busy)
    r = client.post(f"/api/v1/projects/{p['id']}/rename", json={"name": "renamed"})
    assert r.status_code == 409 and r.json()["code"] == "conflict"
    assert project.is_dir()


def test_duplicate_and_stats_routes(client, project):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    r = client.post(f"/api/v1/projects/{p['id']}/duplicate")
    assert r.status_code == 201 and r.json()["name"] == "proj copy"
    assert client.get(f"/api/v1/projects/{p['id']}/stats").json() == {"file_count": 1, "total_bytes": 6}


@pytest.mark.recycle_bin
def test_delete_sends_folder_to_recycle_bin_and_clears_build_files(client, project, paths):
    p, out = _open_with_output(client, project, paths)
    assert client.delete(f"/api/v1/projects/{p['id']}?mode=delete").status_code == 204
    assert not project.exists() and not out.exists()
    assert client.get(f"/api/v1/projects/{p['id']}").status_code == 404


def test_duplicate_missing_folder_is_project_missing(client, project):
    import shutil
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    client.app.state.watch.stop_all()
    shutil.rmtree(project)
    r = client.post(f"/api/v1/projects/{p['id']}/duplicate")
    assert r.status_code == 404 and r.json()["code"] == "project_missing"
    assert not (project.parent / "proj copy").exists()


def test_delete_trashes_the_folder_clears_build_files_and_forgets(client, project, paths, monkeypatch):
    from studio.projects import registry
    p, out = _open_with_output(client, project, paths)
    calls = []
    monkeypatch.setattr(registry, "send2trash", calls.append)
    assert client.delete(f"/api/v1/projects/{p['id']}?mode=delete").status_code == 204
    assert calls == [str(project)] and not out.exists()  # build files are deleted, not sent to the Recycle Bin
    assert client.get(f"/api/v1/projects/{p['id']}").status_code == 404
    assert p["id"] not in client.app.state.watch.watched()


def test_delete_skips_missing_folders_and_still_forgets(client, project, paths, monkeypatch):
    import shutil
    from studio.projects import registry
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    client.app.state.watch.stop_all()
    shutil.rmtree(project)
    calls = []
    monkeypatch.setattr(registry, "send2trash", calls.append)
    assert client.delete(f"/api/v1/projects/{p['id']}?mode=delete").status_code == 204
    assert calls == []


def test_delete_refused_with_drafts(client, project, paths, monkeypatch):
    from studio.files.drafts import Draft, write_draft
    from studio.projects import registry
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    write_draft(paths, p["id"], Draft("main.tex", "x", None, "utf-8", "lf", "2026-11-01T00:00:00+00:00"))
    calls = []
    monkeypatch.setattr(registry, "send2trash", calls.append)
    r = client.delete(f"/api/v1/projects/{p['id']}?mode=delete")
    assert r.status_code == 409 and r.json()["code"] == "has_drafts"
    assert project.is_dir() and calls == []
    assert client.delete(f"/api/v1/projects/{p['id']}?mode=delete&discard_drafts=true").status_code == 204


def test_delete_refused_on_drive_without_recycle_bin(client, project, paths, monkeypatch):
    from studio.projects import registry
    p, out = _open_with_output(client, project, paths)
    calls = []
    monkeypatch.setattr(registry, "send2trash", calls.append)
    monkeypatch.setattr(registry, "_drive_type", lambda path: 4)  # network drive
    r = client.delete(f"/api/v1/projects/{p['id']}?mode=delete")
    assert r.status_code == 409 and r.json()["code"] == "trash_unavailable"
    assert project.is_dir() and out.is_dir() and calls == []
    assert client.get(f"/api/v1/projects/{p['id']}").status_code == 200


def test_delete_trash_failure_keeps_project_registered(client, project, paths, monkeypatch):
    from studio.projects import registry
    p, out = _open_with_output(client, project, paths)

    def fail(path):
        raise OSError("bin broke")
    monkeypatch.setattr(registry, "send2trash", fail)
    r = client.delete(f"/api/v1/projects/{p['id']}?mode=delete")
    assert r.status_code == 500 and r.json()["code"] == "trash_failed"
    assert client.get(f"/api/v1/projects/{p['id']}").status_code == 200
    assert p["id"] in client.app.state.watch.watched()


def test_watch_restarts_the_watcher_without_touching_the_project(client, project):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    client.app.state.watch.stop_all()
    before = client.get(f"/api/v1/projects/{p['id']}").json()
    assert client.post(f"/api/v1/projects/{p['id']}/watch").status_code == 204
    assert p["id"] in client.app.state.watch.watched()
    assert client.get(f"/api/v1/projects/{p['id']}").json() == before


def test_watch_unknown_project_is_404_and_registers_nothing(client, project):
    p = client.post("/api/v1/projects/open", json={"path": str(project)}).json()
    assert client.delete(f"/api/v1/projects/{p['id']}?mode=forget").status_code == 204
    r = client.post(f"/api/v1/projects/{p['id']}/watch")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert client.get("/api/v1/projects").json() == []


# ---- main files and build profiles ----------------------------------------------------------

API = "/api/v1"


@pytest.fixture
def events(client, monkeypatch):
    seen = []
    real = client.app.state.hub.publish
    monkeypatch.setattr(client.app.state.hub, "publish", lambda t, p: (seen.append((t, p)), real(t, p))[1])
    return seen


def _open(client, project):
    (project / "main.tex").write_bytes(b"\\documentclass{article}\n")
    return client.post(f"{API}/projects/open", json={"path": str(project)}).json()


def _main_events(events, pid):
    return [e for e in events if e == ("projects.changed", {"project_id": pid, "kind": "main_files"})]


def test_project_json_has_main_files_selected_and_resolved_engine(client, project):
    (project / "main.tex").write_bytes(b"% !TEX program = lualatex\n\\documentclass{article}\n")
    p = client.post(f"{API}/projects/open", json={"path": str(project)}).json()
    [mf] = p["main_files"]
    assert mf["rel_path"] == "main.tex" and mf["missing"] is False and mf["detected"] in ("auto", "manual")
    [pr] = mf["profiles"]
    assert set(pr) == {"id", "name", "engine", "bib_mode", "extra_args", "job_name", "timeout_s", "memory_mb",
                       "resolved_engine"}
    assert pr["engine"] == "auto" and pr["resolved_engine"] == "lualatex"
    assert mf["profile_id"] == pr["id"]
    assert p["selected"] == {"root_id": mf["id"], "profile_id": pr["id"]}
    assert p["roots"] == ["main.tex"]


def test_selected_is_null_without_a_main_file(client, tmp_path):
    folder = tmp_path / "blank"
    folder.mkdir()
    p = client.post(f"{API}/projects/open", json={"path": str(folder), "confirm_no_tex": True}).json()
    assert p["selected"] is None and p["main_files"] == [] and p["roots"] == []


def test_main_file_is_missing_after_the_file_is_deleted(client, project):
    p = _open(client, project)
    (project / "main.tex").unlink()
    [mf] = client.get(f"{API}/projects/{p['id']}").json()["main_files"]
    assert mf["missing"] is True


def test_add_and_remove_main_file(client, project, events):
    p = _open(client, project)
    (project / "slides.tex").write_bytes(b"\\documentclass{beamer}\n")
    r = client.post(f"{API}/projects/{p['id']}/roots", json={"rel_path": "slides.tex"})
    assert r.status_code == 201
    body = r.json()
    assert body["rel_path"] == "slides.tex" and len(body["profiles"]) == 1 and body["profiles"][0]["name"] == "Default"
    assert len(_main_events(events, p["id"])) == 1
    assert client.get(f"{API}/projects/{p['id']}").json()["roots"] == ["main.tex", "slides.tex"]
    assert client.delete(f"{API}/projects/{p['id']}/roots/{body['id']}").status_code == 204
    assert len(_main_events(events, p["id"])) == 2
    assert client.get(f"{API}/projects/{p['id']}").json()["roots"] == ["main.tex"]


def test_add_main_file_errors(client, project):
    p = _open(client, project)
    (project / "sub").mkdir()
    r = client.post(f"{API}/projects/{p['id']}/roots", json={"rel_path": "nope.tex"})
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert client.post(f"{API}/projects/{p['id']}/roots", json={"rel_path": "sub"}).json()["code"] == "not_found"
    assert client.post(f"{API}/projects/{p['id']}/roots", json={"rel_path": "../x.tex"}).status_code in (400, 403)
    assert client.post(f"{API}/projects/nope/roots", json={"rel_path": "main.tex"}).status_code == 404


def test_remove_main_file_of_another_project_is_not_found(client, project, tmp_path):
    p = _open(client, project)
    other = tmp_path / "other"
    other.mkdir()
    (other / "main.tex").write_bytes(b"\\documentclass{article}\n")
    q = client.post(f"{API}/projects/open", json={"path": str(other)}).json()
    r = client.delete(f"{API}/projects/{p['id']}/roots/{q['main_files'][0]['id']}")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert len(client.get(f"{API}/projects/{q['id']}").json()["main_files"]) == 1


def test_profile_create_patch_duplicate_delete(client, project, events):
    p = _open(client, project)
    root = p["main_files"][0]["id"]
    r = client.post(f"{API}/roots/{root}/profiles", json={"name": "Final", "engine": "xelatex", "bib_mode": "always",
                                                          "extra_args": ["-halt-on-error"], "job_name": "final",
                                                          "timeout_s": 60, "memory_mb": 2048})
    assert r.status_code == 201
    pr = r.json()
    assert (pr["name"], pr["engine"], pr["bib_mode"], pr["extra_args"], pr["job_name"], pr["timeout_s"],
            pr["memory_mb"], pr["resolved_engine"]) == ("Final", "xelatex", "always", ["-halt-on-error"], "final",
                                                        60, 2048, "xelatex")
    assert len(_main_events(events, p["id"])) == 1
    r = client.patch(f"{API}/profiles/{pr['id']}", json={"engine": "auto", "job_name": None, "name": "Final 2"})
    assert r.status_code == 200 and r.json()["name"] == "Final 2" and r.json()["job_name"] is None
    assert r.json()["extra_args"] == ["-halt-on-error"]  # not sent, so unchanged
    assert r.json()["resolved_engine"] == "pdflatex"
    assert len(_main_events(events, p["id"])) == 2
    r = client.post(f"{API}/profiles/{pr['id']}/duplicate")
    assert r.status_code == 201 and r.json()["name"] == "Final 2 copy" and r.json()["id"] != pr["id"]
    assert len(_main_events(events, p["id"])) == 3
    assert client.delete(f"{API}/profiles/{r.json()['id']}").status_code == 204
    assert len(_main_events(events, p["id"])) == 4
    assert [x["name"] for x in client.get(f"{API}/projects/{p['id']}").json()["main_files"][0]["profiles"]] == [
        "Default", "Final 2"]


def test_profile_validation_errors_name_the_field(client, project, events):
    p = _open(client, project)
    root = p["main_files"][0]["id"]
    r = client.post(f"{API}/roots/{root}/profiles", json={"name": "A", "engine": "nope"})
    assert r.status_code in (400, 422) and r.json()["code"] == "invalid_setting"
    assert r.json()["detail"]["field"] == "engine"
    r = client.post(f"{API}/roots/{root}/profiles", json={"name": "A", "extra_args": ["-shell-escape"]})
    assert r.json()["code"] == "invalid_setting" and r.json()["detail"]["field"] == "extra_args"
    assert r.json()["detail"]["arg"] == "-shell-escape"
    r = client.post(f"{API}/roots/{root}/profiles", json={"engine": "xelatex"})
    assert r.json()["code"] == "invalid_setting" and r.json()["detail"]["field"] == "name"
    r = client.post(f"{API}/roots/{root}/profiles", json={"name": "Default"})  # duplicate name
    assert r.json()["detail"]["field"] == "name"
    pid = p["main_files"][0]["profiles"][0]["id"]
    assert client.patch(f"{API}/profiles/{pid}", json={"timeout_s": 1}).json()["detail"]["field"] == "timeout_s"
    assert _main_events(events, p["id"]) == []  # nothing changed, nothing published


def test_profile_not_found_and_last_profile(client, project, events):
    p = _open(client, project)
    pid = p["main_files"][0]["profiles"][0]["id"]
    assert client.post(f"{API}/roots/nope/profiles", json={"name": "x"}).json()["code"] == "not_found"
    assert client.patch(f"{API}/profiles/nope", json={"name": "x"}).status_code == 404
    assert client.post(f"{API}/profiles/nope/duplicate").status_code == 404
    assert client.delete(f"{API}/profiles/nope").status_code == 404
    r = client.delete(f"{API}/profiles/{pid}")
    assert r.status_code == 400 and r.json()["code"] == "invalid_request"
    assert _main_events(events, p["id"]) == []


def test_patch_selected_profile_id(client, project, tmp_path):
    p = _open(client, project)
    root = p["main_files"][0]["id"]
    second = client.post(f"{API}/roots/{root}/profiles", json={"name": "Second"}).json()
    r = client.patch(f"{API}/projects/{p['id']}", json={"selected_profile_id": second["id"]})
    assert r.status_code == 200
    assert r.json()["selected"] == {"root_id": root, "profile_id": second["id"]}
    other = tmp_path / "other"
    other.mkdir()
    (other / "main.tex").write_bytes(b"\\documentclass{article}\n")
    q = client.post(f"{API}/projects/open", json={"path": str(other)}).json()
    foreign = q["main_files"][0]["profiles"][0]["id"]
    r = client.patch(f"{API}/projects/{p['id']}", json={"selected_profile_id": foreign})
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert client.get(f"{API}/projects/{p['id']}").json()["selected"]["profile_id"] == second["id"]


def test_patch_with_a_foreign_profile_applies_nothing(client, project, tmp_path, events):
    p = _open(client, project)
    other = tmp_path / "other"
    other.mkdir()
    (other / "main.tex").write_bytes(b"\\documentclass{article}\n")
    foreign = client.post(f"{API}/projects/open", json={"path": str(other)}).json()["main_files"][0]["profiles"][0]["id"]
    r = client.patch(f"{API}/projects/{p['id']}", json={"name": "Renamed", "pinned": True,
                                                       "selected_profile_id": foreign})
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    after = client.get(f"{API}/projects/{p['id']}").json()
    assert after["name"] == p["name"] and after["pinned"] == p["pinned"]
    assert _main_events(events, p["id"]) == []


def test_selecting_a_profile_publishes_main_files(client, project, events):
    p = _open(client, project)
    root = p["main_files"][0]["id"]
    second = client.post(f"{API}/roots/{root}/profiles", json={"name": "Second"}).json()
    before = len(_main_events(events, p["id"]))
    assert client.patch(f"{API}/projects/{p['id']}", json={"selected_profile_id": second["id"]}).status_code == 200
    assert len(_main_events(events, p["id"])) == before + 1
    assert client.patch(f"{API}/projects/{p['id']}", json={"name": "Else"}).status_code == 200
    assert len(_main_events(events, p["id"])) == before + 1  # a rename alone is not a main-files change


def test_dependencies_route_lists_unused_files(client, project):
    (project / "main.tex").write_bytes(b"\\documentclass{article}\\input{ch}\n")
    (project / "ch.tex").write_bytes(b"x\n")
    (project / "notes.txt").write_bytes(b"x\n")
    p = client.post(f"{API}/projects/open", json={"path": str(project)}).json()
    body = client.get(f"{API}/projects/{p['id']}/analysis/dependencies").json()
    assert body["unused"] == ["notes.txt"] and body["estimated_for"] == ["main.tex"] and body["last_builds"] == []
