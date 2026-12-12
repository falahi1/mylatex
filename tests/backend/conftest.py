import re
import subprocess
from pathlib import Path

import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel

from studio.config import AppPaths, default_paths, ensure_dirs
from studio.db import connect, migrate


_OPT_IN = {"miktex_install": "--run-miktex-install", "recycle_bin": "--run-recycle-bin",
           "onedrive": "--run-onedrive"}


def pytest_addoption(parser):
    parser.addoption("--run-miktex-install", action="store_true",
                     help="also run tests that install a real MiKTeX package")
    parser.addoption("--run-recycle-bin", action="store_true",
                     help="also run tests that use the real Windows Recycle Bin")
    parser.addoption("--run-onedrive", action="store_true",
                     help="also run the test that creates a throwaway folder in the real OneDrive")


def pytest_collection_modifyitems(config, items):
    """Tests that install a package or use the real Recycle Bin run only when asked for by option, whatever
    -m says: `pytest -m "not tex"` replaces addopts and would otherwise select them."""
    keep, dropped = [], []
    for item in items:
        if any(item.get_closest_marker(m) and not config.getoption(opt) for m, opt in _OPT_IN.items()):
            dropped.append(item)
        else:
            keep.append(item)
    if dropped:
        config.hook.pytest_deselected(items=dropped)
        items[:] = keep


@pytest.fixture(autouse=True)
def isolated_localappdata(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "programdata"))  # the build-folder fallback (spec 5.2)


@pytest.fixture
def paths(tmp_path) -> AppPaths:
    p = default_paths(tmp_path / "app")
    ensure_dirs(p)
    return p


@pytest.fixture
def conn(paths):
    c = connect(paths.db_file)
    migrate(c)
    yield c
    c.close()


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "main.tex").write_bytes(b"hello\n")
    return root


@pytest.fixture
def non_cjk_ansi():
    """Skip a test that needs 日本 to be outside the ANSI code page (it is inside on code pages 932, 936, 949,
    950 and 65001)."""
    try:
        "日本".encode("mbcs")
    except UnicodeEncodeError:
        return
    pytest.skip("the ANSI code page can encode 日本, so Perl reaches such a folder")


def raise_(exc):
    def _raiser(*args, **kwargs):
        raise exc
    return _raiser


def insert_project(conn, id):
    conn.execute(
        "INSERT INTO projects (id, path, name, output_slug, created_at, last_opened_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (id, f"C:/proj/{id}", id, id, "2026-11-01T00:00:00+00:00", "2026-11-01T00:00:00+00:00"),
    )
    return id


@pytest.fixture
def share_lock():
    """lock(path) holds a file open with share mode 0; release() frees it (also at teardown)."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    handles = []

    def lock(path):
        h = k32.CreateFileW(str(path), 0x80000000, 0, None, 3, 0x80, None)  # GENERIC_READ, OPEN_EXISTING
        assert h != wintypes.HANDLE(-1).value, ctypes.get_last_error()
        handles.append(h)

    def release():
        while handles:
            k32.CloseHandle(handles.pop())

    yield lock, release
    release()


class _Body(BaseModel):
    name: str


def _test_router():
    from studio.api.security import api_router, get_conn
    from studio.errors import Conflict

    router = api_router("/api/v1")

    @router.get("/ping")
    @router.post("/ping")
    def ping():
        return {"ok": True}

    @router.get("/raise-conflict")
    def raise_conflict():
        raise Conflict("x", {"disk_hash": None})

    @router.post("/needs-body")
    def needs_body(body: _Body):
        return {"name": body.name}

    @router.get("/conn")
    def conn_route(request: Request, c=Depends(get_conn)):
        c.execute("SELECT 1")
        request.app.state.seen_conn = c
        return {"ok": True}

    @router.get("/boom")
    def boom():
        raise RuntimeError("secret internals")

    return router


@pytest.fixture
def app(paths):
    from studio.api.app import create_app

    a = create_app(paths, "T0KEN", 8765, check_tex_on_start=False)
    a.include_router(_test_router())
    return a


@pytest.fixture
def anon(app):
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        yield c


@pytest.fixture
def client(app):
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        c.get("/?token=T0KEN")
        yield c


_ENGINES = {"pdflatex", "xelatex", "lualatex"}
_BIB_TOOLS = {"bibtex", "biber"}
_MIKTEX_APPS = {"makeindex", "xdvipdfmx", "synctex"}
_LATEXMK_VARS = [("$kpsewhich", "--miktex-disable-installer"), ("$bibtex", "--disable-installer"),
                 ("$makeindex", "--miktex-disable-installer"), ("$xdvipdfmx", "--miktex-disable-installer")]


def _check_tex_argv(argv, allow_install):
    """Raise AssertionError if argv would start a TeX tool with MiKTeX's installer possibly on."""
    if isinstance(argv, (str, bytes, Path)):
        argv = str(argv).split()
    argv = [str(a) for a in argv]
    if not argv:
        return
    tool = Path(argv[0]).stem.lower()
    if tool not in _ENGINES | _BIB_TOOLS | _MIKTEX_APPS | {"kpsewhich", "latexmk", "miktex"}:
        return
    if argv[1:] == ["--version"]:  # ruling R1: a lone --version never looks up a file
        return
    if tool in _ENGINES:
        ok = "--disable-installer" in argv
    elif tool in _BIB_TOOLS:
        ok = False  # only latexmk starts these
    elif tool == "kpsewhich":
        ok = allow_install or "--miktex-disable-installer" in argv
    elif tool == "miktex":
        ok = allow_install or "--disable-installer" in argv
    elif tool in _MIKTEX_APPS:
        ok = "--miktex-disable-installer" in argv
    else:  # latexmk passes the flag to the engine inside -pdflatex=... or -e $pdflatex=... (and xelatex,
        # lualatex), and to the other MiKTeX programs it starts through -e $kpsewhich=... and the like
        ok = (any(re.match(r"-\w+=|\$(pdf|xe|lua)latex=", a) and "--disable-installer" in a for a in argv[1:])
              and all(any(a.startswith(f"{var}=") and flag in a for a in argv[1:]) for var, flag in _LATEXMK_VARS))
    assert ok, f"TeX tool started without disabling the MiKTeX installer: {argv}"


@pytest.fixture(autouse=True)
def tex_installer_guard(request, monkeypatch):
    """Fail any test that starts a TeX tool without turning the MiKTeX installer off."""
    allow_install = request.node.get_closest_marker("miktex_install") is not None
    real_popen = subprocess.Popen

    class GuardedPopen(real_popen):
        def __init__(self, args, *a, **kw):
            _check_tex_argv(args, allow_install)
            super().__init__(args, *a, **kw)

    monkeypatch.setattr(subprocess, "Popen", GuardedPopen)
