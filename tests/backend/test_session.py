import pytest
from pydantic import ValidationError

from studio.session import Session, TabState, WindowState, load_session, save_session


def _session():
    return Session(windows=[WindowState(project_id="p", tabs=[TabState(path="main.tex", line=3, column=1, scroll_top=0)],
                                        active_tab="main.tex")])


def test_session_round_trip(paths):
    s = _session()
    save_session(paths, s)
    assert load_session(paths) == s


def test_missing_session_is_none(paths):
    assert load_session(paths) is None


def test_damaged_session_is_set_aside(paths):
    paths.session_file.write_text("{bad")
    assert load_session(paths) is None
    assert list(paths.data.glob("session.json.damaged-*"))
    assert not paths.session_file.exists()


def test_invalid_session_is_set_aside(paths):
    paths.session_file.write_text('{"windows": [{"project_id": "p", "tabs": [{"path": "a", "line": 0, "column": 1, "scroll_top": 0}], "active_tab": null}]}')
    assert load_session(paths) is None
    assert list(paths.data.glob("session.json.damaged-*"))


def test_limits():
    with pytest.raises(ValidationError):
        Session(windows=[WindowState(project_id="p", tabs=[], active_tab=None)] * 21)
    with pytest.raises(ValidationError):
        WindowState(project_id="p", tabs=[TabState(path="a", line=1, column=1, scroll_top=0)] * 101, active_tab=None)


def test_session_get_put(client):
    assert client.get("/api/v1/session").json() == {"session": None}
    body = _session().model_dump()
    assert client.put("/api/v1/session", json=body).status_code == 204
    assert client.get("/api/v1/session").json() == {"session": body}


def test_session_put_invalid_is_422(client):
    r = client.put("/api/v1/session", json={"windows": [{"project_id": "p", "tabs": [], "active_tab": None}] * 21})
    assert r.status_code == 422


def test_session_put_too_large_is_413(client, paths):
    pad = "x" * 1_100_000
    r = client.put("/api/v1/session", json={"windows": [], "pad": pad})
    assert r.status_code == 413 and r.json()["code"] == "file_too_large"
    assert not paths.session_file.exists()
