import tomllib
from pathlib import Path


def test_open_log_and_data_dir(client, paths, monkeypatch):
    opened = []
    monkeypatch.setattr("studio.api.routes_app._open_path", opened.append)
    log = paths.logs / "studio.log"
    assert not log.exists()
    r = client.post("/api/v1/app/open-log")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert opened == []

    log.write_text("started\n", encoding="utf-8")
    assert client.post("/api/v1/app/open-log").status_code == 204
    assert client.post("/api/v1/app/open-data-dir").status_code == 204
    assert opened == [log, paths.data]


def test_status_reports_the_app_version(client):
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    expected = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
    assert client.get("/api/v1/app/status").json()["version"] == expected


def test_settings_say_which_keys_a_project_can_override(client):
    body = client.get("/api/v1/settings").json()
    assert body["editor.wrap"]["project_override"] is True
    assert body["compile.timeout_s"]["project_override"] is True
    assert body["ui.font"]["project_override"] is False
    assert body["tex.bin_dir"]["project_override"] is False


def test_open_old_data_dir_opens_only_the_noticed_folder(client, app, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr("studio.api.routes_app._open_path", opened.append)
    app.state.notices = []
    r = client.post("/api/v1/app/open-old-data-dir")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert opened == []

    old = tmp_path / "old-data"
    app.state.notices = [{"code": "old_data_folder", "message": "m", "detail": {"path": str(old)}}]
    r = client.post("/api/v1/app/open-old-data-dir", json={"path": "D:/elsewhere"})
    assert r.status_code == 404 and r.json()["message"] == "The old data folder no longer exists."
    assert opened == []  # the folder was deleted after start-up
    old.mkdir()
    assert client.post("/api/v1/app/open-old-data-dir", json={"path": "D:/elsewhere"}).status_code == 204
    assert opened == [old]


def test_open_old_output_dir_opens_only_the_noticed_folder(client, app, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr("studio.api.routes_app._open_path", opened.append)
    app.state.notices = []
    r = client.post("/api/v1/app/open-old-output-dir")
    assert r.status_code == 404 and r.json()["code"] == "not_found"

    old = tmp_path / "Compiled PDFs"
    app.state.notices = [{"code": "old_output_folder", "message": "m", "detail": {"path": str(old)}}]
    r = client.post("/api/v1/app/open-old-output-dir", json={"path": "D:/elsewhere"})
    assert r.status_code == 404 and r.json()["message"] == "The folder of earlier PDFs no longer exists."
    old.mkdir()
    assert client.post("/api/v1/app/open-old-output-dir", json={"path": "D:/elsewhere"}).status_code == 204
    assert opened == [old]


def test_open_old_data_dir_gone_is_404_with_a_message(client, app, tmp_path, monkeypatch):
    def fail(path):
        raise FileNotFoundError(2, "The system cannot find the file specified", str(path))
    monkeypatch.setattr("studio.api.routes_app._open_path", fail)
    old = tmp_path / "old-data"
    app.state.notices = [{"code": "old_data_folder", "message": "m", "detail": {"path": str(old)}}]
    r = client.post("/api/v1/app/open-old-data-dir")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert r.json()["message"] == "The old data folder no longer exists."
    old.mkdir()  # there, but Windows can't open it: the same answer, not a 500
    r = client.post("/api/v1/app/open-old-data-dir")
    assert r.status_code == 404 and r.json()["message"] == "The old data folder no longer exists."
