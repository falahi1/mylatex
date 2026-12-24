import pytest


@pytest.fixture
def pid(client, project): return client.post("/api/v1/projects/open", json={"path": str(project)}).json()["id"]


def test_read_save_read(client, pid, project):
    f = client.get(f"/api/v1/projects/{pid}/file", params={"path": "main.tex"}).json()
    r = client.put(f"/api/v1/projects/{pid}/file", json={"path": "main.tex", "content": "new\n", "base_hash": f["hash"], "encoding": f["encoding"], "eol": f["eol"]})
    assert r.status_code == 200 and (project / "main.tex").read_bytes() == b"new\n"
    assert set(r.json()) == {"hash", "history_id"} and r.json()["history_id"]


def test_conflict_status_and_body(client, pid, project):
    r = client.put(f"/api/v1/projects/{pid}/file", json={"path": "main.tex", "content": "x", "base_hash": "0" * 64, "encoding": "utf-8", "eol": "lf"})
    assert r.status_code == 409 and r.json()["code"] == "conflict" and r.json()["detail"]["disk_hash"]


def test_traversal_refused_on_every_file_route(client, pid):
    base = f"/api/v1/projects/{pid}"
    for r in (client.get(f"{base}/file", params={"path": "../x"}),
              client.get(f"{base}/raw", params={"path": "../x"}),
              client.put(f"{base}/file", json={"path": "../x", "content": "", "base_hash": None, "encoding": "utf-8", "eol": "lf"}),
              client.post(f"{base}/file/create", json={"path": "../x", "kind": "file"}),
              client.post(f"{base}/file/rename", json={"from": "main.tex", "to": "../x"}),
              client.post(f"{base}/file/trash", json={"paths": ["../x"]})):
        assert r.status_code == 400 and r.json()["code"] == "path_outside_project"


def test_unknown_encoding_rejected(client, pid):
    r = client.put(f"/api/v1/projects/{pid}/file", json={"path": "a.tex", "content": "", "base_hash": None, "encoding": "ebcdic", "eol": "lf"})
    assert r.status_code == 422 and r.json()["code"] == "invalid_request"


def _raw_json(client, method, url, text):
    """Send text as a JSON body as is: httpx's json= can't carry a JSON-escaped lone surrogate."""
    return client.request(method, url, content=text, headers={"content-type": "application/json"})


def test_lone_surrogate_path_is_refused_and_writes_nothing(client, pid, project):
    base = f"/api/v1/projects/{pid}"
    before = sorted(p.name for p in project.iterdir())
    bad = r'"a\ud800.tex"'
    save_body = '{"path": %s, "content": "x", "base_hash": null, "encoding": "utf-8", "eol": "lf"}' % bad
    for r in (_raw_json(client, "PUT", f"{base}/file", save_body),
              _raw_json(client, "PUT", f"{base}/draft", save_body),
              _raw_json(client, "POST", f"{base}/file/create", '{"path": %s, "kind": "file"}' % bad),
              _raw_json(client, "POST", f"{base}/file/rename", '{"from": "main.tex", "to": %s}' % bad),
              _raw_json(client, "POST", f"{base}/file/trash", '{"paths": [%s]}' % bad)):
        assert r.status_code == 400 and r.json()["code"] == "path_outside_project"
    assert sorted(p.name for p in project.iterdir()) == before
    assert client.get(f"{base}/drafts").json() == []


def test_lone_surrogate_in_a_project_path_gets_the_error_envelope(client):
    r = _raw_json(client, "POST", "/api/v1/projects/open", r'{"path": "C:\\nope\ud800"}')
    assert r.status_code == 404 and r.json()["code"] == "not_found"


def test_tree_route_survives_a_file_with_an_undecodable_name(client, pid, project):
    (project / "a\ud800.tex").write_bytes(b"x")
    r = client.get(f"/api/v1/projects/{pid}/tree")
    assert r.status_code == 200 and [c["name"] for c in r.json()["root"]["children"]] == ["main.tex"]


def test_drafts_route_survives_corrupt_draft_files(client, pid, paths):
    import json
    base = f"/api/v1/projects/{pid}"
    assert client.put(f"{base}/draft", json={"path": "main.tex", "content": "good", "base_hash": None, "encoding": "utf-8", "eol": "lf"}).status_code == 204
    d = paths.drafts / pid
    good = json.loads(next(d.iterdir()).read_text(encoding="utf-8"))
    (d / "surrogate.json").write_text(json.dumps({**good, "content": "\ud800"}), encoding="utf-8")
    (d / "deep.json").write_text("[" * 200_000, encoding="utf-8")
    r = client.get(f"{base}/drafts")
    assert r.status_code == 200 and [x["content"] for x in r.json()] == ["good"]


def _draft_then_case_rename(client, base):
    assert client.put(f"{base}/draft", json={"path": "main.tex", "content": "draft", "base_hash": None, "encoding": "utf-8", "eol": "lf"}).status_code == 204
    assert client.post(f"{base}/file/rename", json={"from": "main.tex", "to": "Main.tex"}).status_code == 200


@pytest.mark.parametrize("spelling", ["main.tex", "Main.tex"])
def test_draft_can_be_deleted_after_case_only_rename(client, pid, spelling):
    base = f"/api/v1/projects/{pid}"
    _draft_then_case_rename(client, base)
    assert client.delete(f"{base}/draft", params={"path": spelling}).status_code == 204
    assert client.get(f"{base}/drafts").json() == []
    assert client.delete(f"/api/v1/projects/{pid}?mode=forget").status_code == 204


def test_save_clears_draft_after_case_only_rename(client, pid):
    base = f"/api/v1/projects/{pid}"
    _draft_then_case_rename(client, base)
    f = client.get(f"{base}/file", params={"path": "Main.tex"}).json()
    assert client.put(f"{base}/file", json={"path": "Main.tex", "content": "new\n", "base_hash": f["hash"], "encoding": f["encoding"], "eol": f["eol"]}).status_code == 200
    assert client.get(f"{base}/drafts").json() == []


def test_create_and_rename(client, pid, project):
    base = f"/api/v1/projects/{pid}"
    assert client.post(f"{base}/file/create", json={"path": "a.tex", "kind": "file"}).status_code == 201
    assert (project / "a.tex").exists()
    assert client.post(f"{base}/file/create", json={"path": "a.tex", "kind": "file"}).status_code == 409
    assert client.post(f"{base}/file/rename", json={"from": "a.tex", "to": "b.tex"}).status_code == 200
    assert (project / "b.tex").exists() and not (project / "a.tex").exists()


@pytest.mark.parametrize("name,body", [("evil.html", b"<script>x</script>"), ("evil.svg", b"<svg onload='x'/>")])
def test_active_content_cannot_run_on_app_origin(client, pid, project, name, body):
    (project / name).write_bytes(body)
    r = client.get(f"/api/v1/projects/{pid}/raw", params={"path": name})
    assert r.headers["content-security-policy"] == "sandbox; default-src 'none'"
    assert r.headers["content-disposition"].startswith("attachment")
    assert r.headers["x-content-type-options"] == "nosniff"


def test_pdf_is_inline_with_range_support(client, pid, project):
    (project / "f.pdf").write_bytes(b"%PDF-1.5 0123456789")
    r = client.get(f"/api/v1/projects/{pid}/raw", params={"path": "f.pdf"}, headers={"range": "bytes=0-4"})
    assert r.status_code == 206 and r.content == b"%PDF-" and "attachment" not in r.headers.get("content-disposition", "")


def test_draft_routes(client, pid):
    b = f"/api/v1/projects/{pid}"
    assert client.put(f"{b}/draft", json={"path": "main.tex", "content": "x", "base_hash": None, "encoding": "utf-8", "eol": "lf"}).status_code == 204
    assert client.get(f"{b}/drafts").json()[0]["content"] == "x"
    assert client.delete(f"{b}/draft", params={"path": "main.tex"}).status_code == 204
    assert client.get(f"{b}/drafts").json() == []


def test_tree_route(client, pid):
    t = client.get(f"/api/v1/projects/{pid}/tree").json()
    assert t["truncated"] is False and t["root"]["children"][0]["name"] == "main.tex"


def test_tree_route_lists_conflict_copies(client, pid, project, monkeypatch):
    monkeypatch.setenv("COMPUTERNAME", "LAPTOP7")
    (project / "main.tex").write_text("x", encoding="utf-8")
    (project / "main-LAPTOP7.tex").write_text("y", encoding="utf-8")
    t = client.get(f"/api/v1/projects/{pid}/tree").json()
    assert t["conflict_copies"] == [{"copy": "main-LAPTOP7.tex", "original": "main.tex"}]


def test_raw_locked_file_is_423(client, pid, project, share_lock):
    lock, _release = share_lock
    (project / "locked.pdf").write_bytes(b"%PDF-1.5")
    lock(project / "locked.pdf")
    r = client.get(f"/api/v1/projects/{pid}/raw", params={"path": "locked.pdf"})
    assert r.status_code == 423 and r.json()["code"] == "file_locked"


# Every route of the brief's table (spec F.2/F.4), as (method, path template).
API_ROUTES = [
    ("GET", "/api/v1/projects"),
    ("POST", "/api/v1/projects/open"),
    ("POST", "/api/v1/projects"),
    ("GET", "/api/v1/projects/{id}"),
    ("POST", "/api/v1/projects/import-zip"),
    ("POST", "/api/v1/projects/import-zip/{import_id}/cancel"),
    ("PATCH", "/api/v1/projects/{id}"),
    ("POST", "/api/v1/projects/{id}/relink"),
    ("POST", "/api/v1/projects/{id}/rename"),
    ("POST", "/api/v1/projects/{id}/duplicate"),
    ("POST", "/api/v1/projects/{id}/watch"),
    ("GET", "/api/v1/projects/{id}/stats"),
    ("POST", "/api/v1/projects/{id}/roots"),
    ("DELETE", "/api/v1/projects/{id}/roots/{root_id}"),
    ("POST", "/api/v1/roots/{root_id}/profiles"),
    ("PATCH", "/api/v1/profiles/{profile_id}"),
    ("POST", "/api/v1/profiles/{profile_id}/duplicate"),
    ("DELETE", "/api/v1/profiles/{profile_id}"),
    ("DELETE", "/api/v1/projects/{id}"),
    ("GET", "/api/v1/projects/{id}/analysis/roots"),
    ("GET", "/api/v1/projects/{id}/analysis/dependencies"),
    ("GET", "/api/v1/settings"),
    ("PATCH", "/api/v1/settings"),
    ("GET", "/api/v1/projects/{id}/settings"),
    ("PATCH", "/api/v1/projects/{id}/settings"),
    ("GET", "/api/v1/projects/{id}/tree"),
    ("GET", "/api/v1/projects/{id}/file"),
    ("GET", "/api/v1/projects/{id}/raw"),
    ("PUT", "/api/v1/projects/{id}/file"),
    ("POST", "/api/v1/projects/{id}/files/save-all"),
    ("POST", "/api/v1/projects/{id}/files/move/preview"),
    ("POST", "/api/v1/projects/{id}/files/move"),
    ("PUT", "/api/v1/projects/{id}/upload"),
    ("POST", "/api/v1/projects/{id}/file/create"),
    ("POST", "/api/v1/projects/{id}/file/rename"),
    ("POST", "/api/v1/projects/{id}/file/trash"),
    ("GET", "/api/v1/projects/{id}/history"),
    ("GET", "/api/v1/projects/{id}/history/{entry_id}"),
    ("POST", "/api/v1/projects/{id}/history/{entry_id}/restore"),
    ("GET", "/api/v1/projects/{id}/drafts"),
    ("POST", "/api/v1/projects/{id}/drafts/check"),
    ("GET", "/api/v1/drafts"),
    ("GET", "/api/v1/drafts/{id}"),
    ("DELETE", "/api/v1/drafts/{id}"),
    ("PUT", "/api/v1/projects/{id}/draft"),
    ("DELETE", "/api/v1/projects/{id}/draft"),
    ("POST", "/api/v1/projects/{id}/builds"),
    ("GET", "/api/v1/projects/{id}/builds"),
    ("GET", "/api/v1/builds/cache"),
    ("POST", "/api/v1/builds/cache/clear"),
    ("GET", "/api/v1/builds/{id}"),
    ("POST", "/api/v1/builds/{id}/cancel"),
    ("GET", "/api/v1/builds/{id}/problems"),
    ("GET", "/api/v1/builds/{id}/log"),
    ("GET", "/api/v1/builds/{id}/pdf"),
    ("POST", "/api/v1/projects/{id}/clean"),
    ("POST", "/api/v1/projects/{id}/reveal-output"),
    ("POST", "/api/v1/projects/{id}/reveal"),
    ("POST", "/api/v1/builds/{id}/open-pdf"),
    ("POST", "/api/v1/builds/{id}/save-pdf"),
    ("POST", "/api/v1/builds/{id}/synctex/forward"),
    ("POST", "/api/v1/builds/{id}/synctex/reverse"),
    ("GET", "/api/v1/tex/status"),
    ("POST", "/api/v1/tex/packages/install"),
    ("POST", "/api/v1/tex/packages/refresh-database"),
    ("GET", "/api/v1/app/status"),
    ("POST", "/api/v1/app/quit"),
    ("POST", "/api/v1/app/open-log"),
    ("POST", "/api/v1/app/open-data-dir"),
    ("POST", "/api/v1/app/open-old-data-dir"),
    ("POST", "/api/v1/app/open-old-output-dir"),
    ("POST", "/api/v1/app/dismiss-old-output-folder"),
    ("POST", "/api/v1/app/dismiss-unfinished-move"),
    ("GET", "/api/v1/session"),
    ("PUT", "/api/v1/session"),
    ("POST", "/api/v1/dialog/folder"),
    ("POST", "/api/v1/dialog/folder/cancel"),
    ("POST", "/api/v1/agent-ui/windows/{window_id}/active"),
    ("DELETE", "/api/v1/agent-ui/windows/{window_id}"),
    ("POST", "/api/v1/agent-ui/requests/{request_id}/answer"),
    ("GET", "/api/v1/agent-ui/{project_id}/changes"),
    ("POST", "/api/v1/agent-ui/changes/{change_id}/keep"),
    ("POST", "/api/v1/agent-ui/changes/{change_id}/undo"),
    ("POST", "/api/v1/agent-ui/{project_id}/keep-all"),
    ("POST", "/api/v1/agent-ui/{project_id}/undo-all"),
]
# Routes the `app` fixture in conftest.py adds for other tests; not part of the API.
TEST_ONLY_PATHS = {"/api/v1/ping", "/api/v1/raise-conflict", "/api/v1/needs-body",
                   "/api/v1/conn", "/api/v1/boom"}


def test_route_table_matches_app(app):
    """Fails when a route is added to or removed from the app without updating API_ROUTES."""
    actual = {(m.upper(), p) for p, ops in app.openapi()["paths"].items()
              if p.startswith("/api/v1/") and not p.startswith("/api/v1/agent/")  # test_agent_auth.AGENT_ROUTES
              and p not in TEST_ONLY_PATHS for m in ops}
    assert actual == set(API_ROUTES)


@pytest.mark.parametrize("method,path", API_ROUTES)
def test_session_required_on_all_routes(anon, method, path):
    assert anon.request(method, path.replace("{id}", "x")).status_code == 401


SPELLINGS = ["main.tex", "MAIN.TEX", "sub/../main.tex", "sub\\..\\main.tex"]


def _draft_body(path, content="x", base_hash=None):
    return {"path": path, "content": content, "base_hash": base_hash, "encoding": "utf-8", "eol": "lf"}


def test_four_spellings_make_one_draft_one_history_key_and_save_clears_it(client, pid, project, conn):
    (project / "sub").mkdir()
    b = f"/api/v1/projects/{pid}"
    for s in SPELLINGS:
        assert client.put(f"{b}/draft", json=_draft_body(s)).status_code == 204
    drafts = client.get(f"{b}/drafts").json()
    assert [d["path"] for d in drafts] == ["main.tex"]
    h = client.get(f"{b}/file", params={"path": "MAIN.TEX"}).json()
    assert h["path"] == "main.tex"
    for i, s in enumerate(SPELLINGS):
        r = client.put(f"{b}/file", json=_draft_body(s, f"v{i}\n", h["hash"]))
        assert r.status_code == 200, r.text
        h = {"hash": r.json()["hash"]}
    assert client.get(f"{b}/drafts").json() == []
    keys = {r["rel_path"] for r in conn.execute("SELECT rel_path FROM history_entries WHERE project_id=?", (pid,))}
    assert keys == {"main.tex"}


def test_delete_draft_accepts_any_spelling(client, pid):
    b = f"/api/v1/projects/{pid}"
    client.put(f"{b}/draft", json=_draft_body("main.tex"))
    assert client.delete(f"{b}/draft", params={"path": "MAIN.TEX"}).status_code == 204
    assert client.get(f"{b}/drafts").json() == []


def test_default_root_is_canonical_and_must_be_a_file(client, pid, project):
    (project / "sub").mkdir()
    b = f"/api/v1/projects/{pid}"
    for s in ("MAIN.TEX", "sub/../main.tex"):
        r = client.patch(b, json={"default_root": s})
        assert r.status_code == 200 and r.json()["default_root"] == "main.tex"
    r = client.patch(b, json={"default_root": "sub"})
    assert r.status_code == 404 and r.json()["code"] == "not_found"


def test_bad_draft_does_not_break_the_list(client, pid, paths):
    import json
    b = f"/api/v1/projects/{pid}"
    client.put(f"{b}/draft", json=_draft_body("main.tex", "good"))
    d = paths.drafts / pid
    for i, bad in enumerate([{"encoding": "ebcdic"}, {"content": None}, {"eol": "cr"}, {"base_hash": 5},
                             {"rel_path": 7}, {"saved_at": None}]):
        good = {"rel_path": f"bad{i}.tex", "content": "c", "base_hash": None, "encoding": "utf-8",
                "eol": "lf", "saved_at": "2026-11-01T00:00:00+00:00"}
        (d / f"bad{i}.json").write_text(json.dumps({**good, **bad}), encoding="utf-8")
    r = client.get(f"{b}/drafts")
    assert r.status_code == 200 and [x["content"] for x in r.json()] == ["good"]
    assert len(list(d.glob("*.json"))) == 7  # bad drafts are skipped, never deleted


def test_drafts_listed_when_project_folder_is_missing(client, pid, project, tmp_path):
    b = f"/api/v1/projects/{pid}"
    client.put(f"{b}/draft", json=_draft_body("main.tex", "only copy"))
    client.app.state.watch.stop_all(); project.rename(tmp_path / "moved")
    r = client.get(f"{b}/drafts")
    assert r.status_code == 200 and r.json()[0]["content"] == "only copy"


def test_draft_with_lone_surrogate_is_422_unencodable(client, pid):
    raw = '{"path": "main.tex", "content": "bad \\ud800 text", "base_hash": null, "encoding": "utf-8", "eol": "lf"}'
    r = client.put(f"/api/v1/projects/{pid}/draft", content=raw, headers={"content-type": "application/json"})
    assert r.status_code == 422 and r.json()["code"] == "unencodable"

def _save(client, pid, **kw):
    body = {"path": "main.tex", "content": "x", "base_hash": None, "encoding": "utf-8", "eol": "lf", **kw}
    return client.put(f"/api/v1/projects/{pid}/file", json=body)


def test_save_to_new_file_with_base_hash_is_409_with_null_disk_hash(client, pid):
    r = _save(client, pid, path="new.tex", base_hash="0" * 64)
    assert r.status_code == 409 and r.json()["code"] == "conflict" and r.json()["detail"] == {"disk_hash": None}


def test_unencodable_save_is_422(client, pid, project):
    h = client.get(f"/api/v1/projects/{pid}/file", params={"path": "main.tex"}).json()["hash"]
    r = _save(client, pid, content="日本", base_hash=h, encoding="latin-1")
    assert r.status_code == 422 and r.json()["code"] == "unencodable"
    assert (project / "main.tex").read_bytes() == b"hello\n"


def test_locked_target_save_create_rename_are_423_with_reason(client, pid, project, share_lock, monkeypatch):
    lock, _ = share_lock
    b = f"/api/v1/projects/{pid}"
    h = client.get(f"{b}/file", params={"path": "main.tex"}).json()["hash"]
    lock(project / "main.tex")
    r = client.post(f"{b}/file/rename", json={"from": "main.tex", "to": "b.tex"})
    assert r.status_code == 423 and r.json()["detail"] == {"reason": "locked"}
    monkeypatch.setattr("studio.files.atomic.open", lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "d")), raising=False)
    r = _save(client, pid, base_hash=h)
    assert r.status_code == 423 and r.json()["detail"] == {"reason": "locked"}
    monkeypatch.setattr("studio.files.ops.open", lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "d")), raising=False)
    r = client.post(f"{b}/file/create", json={"path": "n.tex", "kind": "file"})
    assert r.status_code == 423


def test_unmapped_oserror_is_typed_500_without_content(client, pid, monkeypatch):
    import errno
    h = client.get(f"/api/v1/projects/{pid}/file", params={"path": "main.tex"}).json()["hash"]
    monkeypatch.setattr("studio.files.atomic.os.fsync", lambda fd: (_ for _ in ()).throw(OSError(errno.EIO, "io")))
    r = _save(client, pid, content="TOP-SECRET", base_hash=h)
    assert r.status_code == 500 and r.json()["code"] == "file_operation_failed"
    assert "TOP-SECRET" not in r.text


def test_drafts_check_and_overview_routes(client, pid, project):
    h = client.get(f"/api/v1/projects/{pid}/file", params={"path": "main.tex"}).json()["hash"]
    body = {"path": "main.tex", "content": "edited\n", "base_hash": h, "encoding": "utf-8", "eol": "lf"}
    assert client.put(f"/api/v1/projects/{pid}/draft", json=body).status_code == 204
    [c] = client.post(f"/api/v1/projects/{pid}/drafts/check").json()
    assert c["action"] == "restore" and c["content"] == "edited\n" and c["disk_hash"] == h
    [d] = client.get("/api/v1/drafts").json()
    assert (d["project_id"], d["known"], d["path"]) == (pid, True, "main.tex")
    (project / "main.tex").write_bytes(b"edited\n")
    assert client.post(f"/api/v1/projects/{pid}/drafts/check").json()[0]["action"] == "drop"
    assert client.get("/api/v1/drafts").json() == []


def test_put_draft_still_writes_when_recording_project_info_fails(client, pid, monkeypatch):
    def boom(*a, **k):
        raise OSError("locked")
    monkeypatch.setattr("studio.api.routes_files.record_project", boom)
    body = {"path": "main.tex", "content": "edited\n", "base_hash": None, "encoding": "utf-8", "eol": "lf"}
    assert client.put(f"/api/v1/projects/{pid}/draft", json=body).status_code == 204
    assert [x["content"] for x in client.get(f"/api/v1/projects/{pid}/drafts").json()] == ["edited\n"]


def _put(client, pid, content, base_hash, path="main.tex"):
    r = client.put(f"/api/v1/projects/{pid}/file", json=_draft_body(path, content, base_hash))
    assert r.status_code == 200, r.text
    return r.json()["hash"]


def test_history_restore_round_trip(client, pid, project):
    b = f"/api/v1/projects/{pid}"
    h0 = client.get(f"{b}/file", params={"path": "main.tex"}).json()["hash"]
    h1 = _put(client, pid, "v1\n", h0)
    h2 = _put(client, pid, "v2\n", h1)
    entries = client.get(f"{b}/history", params={"path": "MAIN.TEX"}).json()
    assert len(entries) == 2 and set(entries[0]) == {"id", "rel_path", "size", "created_at", "reason"}
    v1_entry = entries[0]  # newest first: the entry holding v1
    v = client.get(f"{b}/history/{v1_entry['id']}").json()
    assert v["content"] == "v1\n" and v["encoding"] == "utf-8" and v["eol"] == "lf"
    assert set(v) == {"content", "encoding", "eol", "warnings", "created_at"}
    r = client.post(f"{b}/history/{v1_entry['id']}/restore", json={"base_hash": h2})
    assert r.status_code == 200 and r.json()["history_id"]
    assert (project / "main.tex").read_bytes() == b"v1\n"
    listed = client.get(f"{b}/history", params={"path": "main.tex"}).json()
    assert "v2\n" in [client.get(f"{b}/history/{e['id']}").json()["content"] for e in listed]


def test_history_restore_conflict_when_file_changed(client, pid, project):
    b = f"/api/v1/projects/{pid}"
    h0 = client.get(f"{b}/file", params={"path": "main.tex"}).json()["hash"]
    _put(client, pid, "v1\n", h0)
    entry = client.get(f"{b}/history", params={"path": "main.tex"}).json()[0]
    r = client.post(f"{b}/history/{entry['id']}/restore", json={"base_hash": "0" * 64})
    assert r.status_code == 409 and r.json()["code"] == "conflict"
    assert (project / "main.tex").read_bytes() == b"v1\n"


def test_history_unknown_entry_is_404(client, pid):
    b = f"/api/v1/projects/{pid}"
    assert client.get(f"{b}/history/nope").status_code == 404
    assert client.post(f"{b}/history/nope/restore", json={"base_hash": None}).status_code == 404


def test_history_binary_entry_is_415(client, pid, conn, paths):
    from studio.files.history import record
    e = record(conn, paths, pid, "x.bin", b"\x00\x01\x02", "before_save")
    b = f"/api/v1/projects/{pid}"
    r = client.get(f"{b}/history/{e}")
    assert r.status_code == 415 and r.json()["code"] == "not_text"
    assert client.post(f"{b}/history/{e}/restore", json={"base_hash": None}).status_code == 415


def test_save_all_route_saves_and_reports_a_conflict(client, pid, project):
    b = f"/api/v1/projects/{pid}/files/save-all"
    h = client.get(f"/api/v1/projects/{pid}/file", params={"path": "main.tex"}).json()["hash"]
    r = client.post(b, json={"files": [_draft_body("main.tex", "new", h), _draft_body("n.tex", "n")]})
    assert r.status_code == 200 and r.json()["conflict"] is None
    assert [s["path"] for s in r.json()["saved"]] == ["main.tex", "n.tex"]
    r = client.post(b, json={"files": [_draft_body("main.tex", "again", h)]})
    assert r.status_code == 200 and r.json()["saved"] == [] and r.json()["conflict"]["path"] == "main.tex"


def test_save_all_route_accepts_at_most_200_files(client, pid):
    b = f"/api/v1/projects/{pid}/files/save-all"
    assert client.post(b, json={"files": [_draft_body("x.tex")] * 201}).status_code == 422


def test_renaming_a_main_file_keeps_its_profiles(client, pid, project, conn):
    base = f"/api/v1/projects/{pid}"
    (project / "ch").mkdir()
    (project / "ch" / "a.tex").write_text("\\documentclass{article}")
    from studio.projects.profiles import add_main_file, create_profile, list_main_files, select_profile
    
    mf = add_main_file(conn, pid, "main.tex")
    sub = add_main_file(conn, pid, "ch/a.tex")
    extra = create_profile(conn, mf.id, name="Draft")
    select_profile(conn, pid, extra.id)
    assert client.post(f"{base}/file/rename", json={"from": "main.tex", "to": "thesis.tex"}).status_code == 200
    assert client.post(f"{base}/file/rename", json={"from": "ch", "to": "chapters"}).status_code == 200
    got = {m.rel_path: m for m in list_main_files(conn, pid)}
    assert set(got) == {"thesis.tex", "chapters/a.tex"}
    assert got["thesis.tex"].id == mf.id and [p.name for p in got["thesis.tex"].profiles] == ["Default", "Draft"]
    assert got["chapters/a.tex"].id == sub.id
    assert client.get(f"/api/v1/projects/{pid}").json()["default_root"] == "thesis.tex"


@pytest.fixture
def changes(app, monkeypatch):
    seen = []
    real = app.state.hub.publish

    def publish(kind, payload):
        real(kind, payload)
        if kind == "projects.changed":
            seen.append(payload)

    monkeypatch.setattr(app.state.hub, "publish", publish)
    return seen


def test_renaming_a_main_file_or_its_folder_publishes_main_files_changed(client, pid, project, conn, changes):
    from studio.projects.profiles import add_main_file
    base = f"/api/v1/projects/{pid}"
    (project / "ch").mkdir()
    (project / "ch" / "a.tex").write_text("\\documentclass{article}")
    (project / "notes.txt").write_text("x")
    add_main_file(conn, pid, "main.tex")
    add_main_file(conn, pid, "ch/a.tex")
    assert client.post(f"{base}/file/rename", json={"from": "notes.txt", "to": "n.txt"}).status_code == 200
    assert changes == []
    assert client.post(f"{base}/file/rename", json={"from": "main.tex", "to": "thesis.tex"}).status_code == 200
    assert changes == [{"project_id": pid, "kind": "main_files"}]
    assert client.post(f"{base}/file/rename", json={"from": "ch", "to": "chapters"}).status_code == 200
    assert changes == [{"project_id": pid, "kind": "main_files"}] * 2


def test_trashing_a_main_file_or_its_folder_publishes_main_files_changed(client, pid, project, conn, changes,
                                                                         monkeypatch):
    from pathlib import Path
    from studio.projects.profiles import add_main_file
    monkeypatch.setattr("studio.files.ops.send2trash", lambda p: Path(p).unlink() if Path(p).is_file()
                        else __import__("shutil").rmtree(p))
    base = f"/api/v1/projects/{pid}"
    (project / "ch").mkdir()
    (project / "ch" / "a.tex").write_text("\\documentclass{article}")
    (project / "notes.txt").write_text("x")
    add_main_file(conn, pid, "main.tex")
    add_main_file(conn, pid, "ch/a.tex")
    assert client.post(f"{base}/file/trash", json={"paths": ["notes.txt"]}).status_code == 200
    assert changes == []
    assert client.post(f"{base}/file/trash", json={"paths": ["Main.tex"]}).status_code == 200
    assert changes == [{"project_id": pid, "kind": "main_files"}]
    assert client.post(f"{base}/file/trash", json={"paths": ["ch"]}).status_code == 200
    assert changes == [{"project_id": pid, "kind": "main_files"}] * 2
    missing = {m["rel_path"]: m["missing"] for m in client.get(base).json()["main_files"]}
    assert missing == {"main.tex": True, "ch/a.tex": True}


def test_a_partly_failed_trash_publishes_main_files_changed_only_if_a_main_file_went(client, pid, project, conn, changes,
                                                                                   monkeypatch):
    from pathlib import Path
    from studio.projects.profiles import add_main_file

    def send(path):
        if path.endswith("stuck.txt"): raise OSError("in use")
        Path(path).unlink()

    monkeypatch.setattr("studio.files.ops.send2trash", send)
    url = f"/api/v1/projects/{pid}/file/trash"
    (project / "stuck.txt").write_text("x")
    add_main_file(conn, pid, "main.tex")
    r = client.post(url, json={"paths": ["stuck.txt", "main.tex"]})
    assert r.status_code == 500 and r.json()["code"] == "trash_failed" and changes == []
    r = client.post(url, json={"paths": ["main.tex", "stuck.txt"]})
    assert r.status_code == 500 and r.json()["code"] == "trash_failed"
    assert r.json()["message"] == "Could not move stuck.txt to the Recycle Bin. 1 item was already deleted."
    assert changes == [{"project_id": pid, "kind": "main_files"}]
