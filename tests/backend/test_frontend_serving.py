import mimetypes

import pytest
from fastapi.testclient import TestClient

from studio.api.app import create_app


def _client(paths, frontend_dir, with_session=True):
    app = create_app(paths, "T0KEN", 8765, check_tex_on_start=False, frontend_dir=frontend_dir)
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    c.__enter__()
    if with_session:
        c.get("/?token=T0KEN")
    return c


@pytest.fixture
def make_client(paths):
    clients = []

    def make(frontend_dir, with_session=True):
        c = _client(paths, frontend_dir, with_session)
        clients.append(c)
        return c

    yield make
    for c in clients:
        c.__exit__(None, None, None)


@pytest.fixture
def built(tmp_path):
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text("<!doctype html><div id=root></html>", encoding="utf-8")
    (d / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    return d


def test_root_serves_index_when_built(make_client, built):
    r = make_client(built).get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "id=root" in r.text
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_root_page_is_rechecked_on_every_load(make_client, built):
    # Without this a browser may reuse a cached index.html after an update and run the old interface.
    r = make_client(built).get("/")
    assert r.headers["cache-control"] == "no-cache"


def test_assets_served(make_client, built):
    r = make_client(built).get("/assets/app.js")
    assert r.status_code == 200
    assert "javascript" in r.headers["content-type"]


def test_favicon_served_without_a_session(make_client, built):
    (built / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    r = make_client(built, with_session=False).get("/favicon.svg")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_favicon_missing_is_404(make_client, built):
    assert make_client(built, with_session=False).get("/favicon.svg").status_code == 404


def test_root_without_build_says_run_setup(make_client, tmp_path):
    r = make_client(tmp_path / "missing").get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert "Run setup.cmd" in r.text


def test_root_without_session_still_401(make_client, built):
    r = make_client(built, with_session=False).get("/")
    assert r.status_code == 401


def test_assets_appear_after_start(make_client, tmp_path):
    # A backend that started before the build existed must serve it once setup.cmd has made it.
    d = tmp_path / "late"
    d.mkdir()
    c = make_client(d)
    assert c.get("/assets/x.js").status_code == 404
    (d / "assets").mkdir()
    (d / "assets" / "x.js").write_text("console.log(2)", encoding="utf-8")
    r = c.get("/assets/x.js")
    assert r.status_code == 200
    assert r.text == "console.log(2)"


def test_assets_still_need_a_valid_host(make_client, built):
    c = make_client(built)
    assert c.get("/assets/app.js", headers={"host": "evil.example"}).status_code == 400


def test_status_ui_build_is_a_hash_of_index_html(make_client, built):
    c = make_client(built)
    first = c.get("/api/v1/app/status").json()["ui_build"]
    assert isinstance(first, str) and 0 < len(first) <= 16
    assert c.get("/api/v1/app/status").json()["ui_build"] == first
    (built / "index.html").write_text("<!doctype html><div id=root2></html>", encoding="utf-8")
    assert c.get("/api/v1/app/status").json()["ui_build"] != first


def test_status_ui_build_null_without_index(make_client, tmp_path):
    c = make_client(tmp_path / "missing")
    assert c.get("/api/v1/app/status").json()["ui_build"] is None


@pytest.mark.parametrize("content", ["", "<!doctype html><div id=root"])
def test_status_ui_build_null_for_a_half_written_index(make_client, built, content):
    (built / "index.html").write_text(content, encoding="utf-8")
    assert make_client(built).get("/api/v1/app/status").json()["ui_build"] is None


@pytest.mark.parametrize("path", ["/assets/../index.html", "/assets/%2e%2e/index.html", "/assets/..%5cindex.html"])
def test_assets_refuse_traversal(make_client, built, path):
    r = make_client(built).get(path)
    assert "id=root" not in r.text
    assert r.status_code in (301, 307, 308, 400, 404) or r.headers["content-type"].startswith("text/plain")


def test_session_survives_a_restart(paths, built):
    a = _client(paths, built)
    cookie = a.cookies.get("studio_session")
    a.__exit__(None, None, None)
    b = _client(paths, built, with_session=False)
    b.cookies.set("studio_session", cookie)
    assert b.get("/api/v1/app/status").status_code == 200
    b.__exit__(None, None, None)


@pytest.mark.parametrize("damage", ["missing", "empty", "garbage"])
def test_damaged_session_key_is_regenerated_and_old_cookies_refused(paths, built, damage):
    a = _client(paths, built)
    cookie = a.cookies.get("studio_session")
    a.__exit__(None, None, None)
    if damage == "missing":
        paths.session_key_file.unlink()
    else:
        paths.session_key_file.write_text("" if damage == "empty" else "not a key!", encoding="ascii")
    b = _client(paths, built, with_session=False)
    b.cookies.set("studio_session", cookie)
    assert b.get("/api/v1/app/status").status_code == 401
    b.cookies.clear()
    b.get("/?token=T0KEN")
    assert b.get("/api/v1/app/status").status_code == 200
    assert paths.session_key_file.read_text(encoding="ascii").strip() == b.cookies.get("studio_session")
    b.__exit__(None, None, None)


def test_session_key_is_not_the_launch_token(paths, built):
    a = _client(paths, built)
    assert a.cookies.get("studio_session") != "T0KEN"
    a.__exit__(None, None, None)
    paths.session_key_file.write_text("T0KEN", encoding="ascii")  # too short to be accepted, and the token
    b = _client(paths, built)
    assert b.cookies.get("studio_session") != "T0KEN"
    b.__exit__(None, None, None)


def test_index_keeps_open_param(make_client, built):
    c = make_client(built, with_session=False)
    r = c.get("/?token=T0KEN&open=C%3A%5Cx", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/?open=C%3A%5Cx"
    assert "set-cookie" in r.headers
    assert c.get(r.headers["location"]).status_code == 200


def test_index_open_param_needs_the_token(make_client, built):
    c = make_client(built, with_session=False)
    r = c.get("/?token=wrong&open=C%3A%5Cx", follow_redirects=False)
    assert r.status_code != 303 and "set-cookie" not in r.headers


# What a Windows registry can do to Python's mimetypes (HKCR\.<ext> "Content Type"): on GitHub's runner the PDF
# worker (.mjs) came back with a type a browser refuses for a module script, so no PDF was ever shown.
_ASSETS = {"app.js": "text/javascript", "pdf.worker.mjs": "text/javascript", "index.css": "text/css",
           "font.woff": "font/woff", "font.woff2": "font/woff2", "icon.svg": "image/svg+xml"}


@pytest.fixture
def wrong_registry_types(monkeypatch):
    mimetypes.init()
    for ext in (".js", ".mjs", ".css", ".woff", ".woff2", ".svg", ".html", ".htm"):
        monkeypatch.setitem(mimetypes.types_map, ext, "text/plain")


@pytest.mark.parametrize("name", list(_ASSETS))
def test_assets_have_their_type_whatever_the_registry_says(make_client, built, wrong_registry_types, name):
    assert mimetypes.guess_type(name)[0] == "text/plain"  # the stand-in registry is in effect
    (built / "assets" / name).write_bytes(b"x")
    r = make_client(built).get(f"/assets/{name}")
    assert r.status_code == 200
    assert r.headers["content-type"].split(";")[0] == _ASSETS[name]


def test_index_is_html_whatever_the_registry_says(make_client, built, wrong_registry_types):
    r = make_client(built).get("/")
    assert r.headers["content-type"].split(";")[0] == "text/html"
