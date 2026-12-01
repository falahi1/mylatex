import sqlite3

import pytest
from fastapi.testclient import TestClient


def test_token_exchange_sets_strict_httponly_cookie_and_cleans_url(anon):
    r = anon.get("/?token=T0KEN", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    c = r.headers["set-cookie"]
    assert "studio_session=" in c and "httponly" in c.lower() and "samesite=strict" in c.lower()
    assert "T0KEN" not in c


def test_wrong_token_refused(anon):
    assert anon.get("/?token=WRONG", follow_redirects=False).status_code == 403


def test_root_with_session_says_running(client):
    r = client.get("/")
    # the body (built interface or the setup hint) is covered in test_frontend_serving.py
    assert r.status_code == 200


def test_api_requires_session(anon, client):
    r = anon.get("/api/v1/ping")
    assert r.status_code == 401 and r.json()["code"] == "unauthorized"
    assert client.get("/api/v1/ping").status_code == 200


@pytest.mark.parametrize("host", ["evil.com", "127.0.0.1:9999", "127.0.0.1.evil.com:8765", "localhost.evil.com:8765", "0.0.0.0:8765"])
def test_bad_host_refused_even_with_session(client, host):
    r = client.get("/api/v1/ping", headers={"host": host})
    assert r.status_code == 400 and r.json()["code"] == "bad_host"


@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765"])
def test_good_hosts_allowed(client, host):
    assert client.get("/api/v1/ping", headers={"host": host}).status_code == 200


def test_cross_origin_write_refused(client):
    r = client.post("/api/v1/ping", headers={"origin": "https://evil.com"})
    assert r.status_code == 403 and r.json()["code"] == "bad_origin"


def test_same_origin_write_allowed(client):
    assert client.post("/api/v1/ping", headers={"origin": "http://127.0.0.1:8765"}).status_code == 200


def test_no_cors_headers_for_foreign_origin(client):
    assert "access-control-allow-origin" not in client.get("/api/v1/ping", headers={"origin": "https://evil.com"}).headers


PINNED_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; worker-src 'self' blob:; connect-src 'self'; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)


def test_security_headers_present(client):
    h = client.get("/api/v1/ping").headers
    assert h["content-security-policy"] == PINNED_CSP
    assert h["x-content-type-options"] == "nosniff"
    assert h["referrer-policy"] == "no-referrer"


def test_docs_and_schema_not_exposed(anon):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert anon.get(path).status_code in (401, 404)


def test_studio_error_shape(client):
    r = client.get("/api/v1/raise-conflict")
    assert r.status_code == 409 and r.json() == {"code": "conflict", "message": "x", "detail": {"disk_hash": None}}


def test_validation_error_shape(client):
    r = client.post("/api/v1/needs-body", json={"wrong": 1})
    body = r.json()
    assert r.status_code == 422 and body["code"] == "invalid_request"
    assert isinstance(body["detail"], dict) and body["detail"]["errors"]
    for e in body["detail"]["errors"]:
        assert set(e) == {"loc", "msg", "type"}
    assert "input" not in r.text


def test_validation_error_does_not_echo_input(client):
    r = client.post("/api/v1/needs-body", json={"name": 5, "secret": "hunter2"})
    assert r.status_code == 422 and "hunter2" not in r.text


def _assert_envelope(r, status, code):
    assert r.status_code == status
    body = r.json()
    assert set(body) == {"code", "message", "detail"} and body["code"] == code
    assert isinstance(body["message"], str)


def test_unknown_route_uses_envelope(client):
    _assert_envelope(client.get("/api/v1/nope"), 404, "not_found")


def test_wrong_method_uses_envelope(client):
    r = client.delete("/api/v1/ping")
    _assert_envelope(r, 405, "method_not_allowed")
    assert "allow" in r.headers


def test_unparseable_body_uses_envelope(client):
    r = client.post("/api/v1/needs-body", content=b"\xff\xfe{", headers={"content-type": "application/json"})
    _assert_envelope(r, 400, "invalid_request")


def test_get_conn_closes_connection_after_request(client, app):
    assert client.get("/api/v1/conn").status_code == 200
    with pytest.raises(sqlite3.ProgrammingError):
        app.state.seen_conn.execute("SELECT 1")


def test_unhandled_error_shape_has_no_traceback(app):
    with TestClient(app, base_url="http://127.0.0.1:8765", raise_server_exceptions=False) as c:
        c.get("/?token=T0KEN")
        r = c.get("/api/v1/boom")
    assert r.status_code == 500 and r.json()["code"] == "internal_error" and "Traceback" not in r.text
