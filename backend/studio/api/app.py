import asyncio
import contextlib
import logging
import os
import re
import secrets
import sqlite3
import threading
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request, WebSocket
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import FileResponse, PlainTextResponse, RedirectResponse
from starlette.staticfiles import NotModifiedResponse, StaticFiles
from starlette.websockets import WebSocketDisconnect

from studio.agent.live import LiveWindows
from studio.agent.sessions import AgentSessions
from studio.api import (routes_agent, routes_agent_ui, routes_app, routes_builds, routes_files, routes_import,
                        routes_move, routes_projects)
from studio.api.events import EventHub
from studio.api.security import (
    SESSION_COOKIE,
    BadToken,
    SecurityMiddleware,
    Unauthorized,
    check_host,
    check_origin,
    error_response,
    session_valid,
)
from studio.build import cache
from studio.build.links import sweep_links
from studio.build.manager import BuildManager
from studio.build.store import mark_interrupted
from studio.build.synctex import SyncTexCache
from studio.config import (AppPaths, ensure_dirs, legacy_output_folders, links_in_app_data, load_agent_key,
                           load_session_key)
from studio.db import connect, migrate
from studio.db.backup import backup_database, recover_database
from studio.errors import StudioError
from studio.files import movenote
from studio.files.watcher import WatchManager
from studio.instance import write_instance
from studio.lifecycle import Lifecycle, clear_marker, read_previous_exit, write_marker
from studio.projects.importzip import sweep_imports
from studio.projects.overlap import overlaps
from studio.projects.settings import migrate_build_root, resolve_settings
from studio.session import load_session

log = logging.getLogger(__name__)
WS_POLICY_VIOLATION = 1008  # auth refusal
WS_TRY_AGAIN_LATER = 1013  # queue overflow: reconnect and refetch
_WINDOW_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_HTTP_CODES = {400: "invalid_request", 404: "not_found", 405: "method_not_allowed"}


# The interface's own file types, fixed: Python's mimetypes also reads the Windows registry, which can map .mjs or
# .js to a type a browser refuses for a module script (the PDF worker then never loads).
_ASSET_TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
                ".woff": "font/woff", ".woff2": "font/woff2"}


class _LateStaticFiles(StaticFiles):
    """Starlette checks that the folder exists on every request; here it may appear after start-up (404 until then)."""

    async def check_config(self) -> None:
        # Skipping the check is what makes a missing folder answer 404 instead of failing the request.
        pass

    def file_response(self, full_path, stat_result, scope, status_code=200):
        # Starlette's own, with the media type taken from _ASSET_TYPES before the registry-fed guess.
        media_type = _ASSET_TYPES.get(Path(full_path).suffix.lower())
        response = FileResponse(full_path, status_code=status_code, stat_result=stat_result, media_type=media_type)
        if self.is_not_modified(response.headers, Headers(scope=scope)):
            return NotModifiedResponse(response.headers)
        return response


WATCHDOG_INTERVAL_S = 1.0
_PACKAGE_DIR = Path(__file__).resolve().parents[1]


def old_output_folder(paths: AppPaths, output_root: str | None) -> Path | None:
    """Spec 5.2: the folder of earlier versions' PDFs for the notice: the output folder they had stored, else
    the program folder's `Compiled PDFs`; the first that holds anything and isn't where builds go now. None
    once the notice was dismissed. It is left alone: it may hold PDFs the user relies on."""
    if (paths.data / routes_app.OLD_OUTPUT_DISMISSED).exists():
        return None
    for old in legacy_output_folders(paths):
        if output_root is not None and overlaps(old, output_root):
            continue
        try:
            if old.is_dir() and any(old.iterdir()):
                return old
        except OSError:
            continue
    return None
_SOURCE_FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"


def frontend_dir() -> Path:
    """The built interface: inside the installed package, else the source folder's frontend/dist."""
    packaged = _PACKAGE_DIR / "web"
    return packaged if (packaged / "index.html").is_file() else _SOURCE_FRONTEND_DIST


_default_frontend_dir = frontend_dir  # create_app's frontend_dir parameter shadows the function name


def sweep_agents(app: FastAPI) -> None:
    """Close the agent sessions that stopped pinging: tell the windows and let the backend idle out."""
    for s in app.state.agent_sessions.expire_sessions():
        app.state.lifecycle.agent_disconnected()
        app.state.hub.publish("agent.disconnected", routes_agent.event_payload(s))


def create_app(paths: AppPaths, token: str, port: int, *, request_exit: Callable[[], None] | None = None,
               idle_grace_s: float = 60.0, check_tex_on_start: bool = True,
               frontend_dir: Path | None = None) -> FastAPI:
    frontend_dir = _default_frontend_dir() if frontend_dir is None else Path(frontend_dir)
    db_existed = paths.db_file.exists()  # before recovery or migration can create it
    ensure_dirs(paths)
    previous_exit = read_previous_exit(paths, db_existed)
    lifecycle = Lifecycle(idle_grace_s)
    notices: list[dict] = []
    old_data = paths.root / "data"
    if old_data.exists() and os.path.normcase(os.path.abspath(old_data)) != os.path.normcase(
            os.path.abspath(paths.data)):
        notices.append({
            "code": "old_data_folder",
            "message": "An old data folder was found next to the program. The app now keeps its data elsewhere.",
            "detail": {"path": str(old_data)},
        })
    recovery = recover_database(paths.db_file, paths.backups)
    if recovery == "restored":
        notices.append({
            "code": "database_restored",
            "message": "The database was damaged and has been restored from the latest good backup.",
            "detail": None,
        })
    elif recovery == "reset":
        notices.append({
            "code": "database_reset",
            "message": "The database was damaged and no usable backup existed, so a fresh one was created.",
            "detail": None,
        })
    if cut_short := movenote.read_all(paths):
        notices.append({
            "code": "unfinished_move",
            "message": "The app stopped while it was moving files, so the move may be half done.",
            "detail": {"moves": [{"id": id, **move.model_dump()} for id, move in cut_short.items()]},
        })
    conn = connect(paths.db_file)
    try:
        migrate(conn)
        mark_interrupted(conn)  # no build survives a restart
        sweep_links(paths.links, in_app_data=links_in_app_data(paths))  # nor the link one went through
        try:
            migrate_build_root(conn, paths)
        except (OSError, StudioError):
            log.exception("the build folder migration failed; it runs again at the next start")
        old_output =old_output_folder(paths, resolve_settings(conn, paths)["general.output_root"].value)
    finally:
        conn.close()
    if old_output is not None:
        notices.append({
            "code": "old_output_folder",
            "message": f"PDFs from earlier versions are still in {old_output}. New builds are kept inside the app; "
                       "use Save PDF to put a copy where you want.",
            "detail": {"path": str(old_output)},
        })
    try:
        backup_database(paths.db_file, paths.backups)
    except (OSError, sqlite3.Error):
        log.exception("the startup database backup failed")
        notices.append({
            "code": "backup_failed",
            "message": "The database could not be backed up at startup. The app works, but has no fresh backup.",
            "detail": None,
        })

    hub = EventHub()
    watch = WatchManager(hub)
    builds = BuildManager(paths, hub)  # its worker thread starts in the lifespan

    async def watchdog() -> None:
        while True:
            await asyncio.sleep(WATCHDOG_INTERVAL_S)
            sweep_agents(app)  # before the exit check: an expired agent counts as gone
            busy = await asyncio.to_thread(builds.busy)  # the manager lock must not block the event loop
            if lifecycle.should_exit(busy):
                if request_exit is not None:
                    request_exit()
                return  # ask once

    def check_tex() -> None:
        try:
            c = connect(paths.db_file)
            try:
                bin_dir = resolve_settings(c, paths)["tex.bin_dir"].value
            finally:
                c.close()
            routes_builds.refresh_tex_status(app, bin_dir)
        except Exception:
            log.exception("the startup toolchain check failed")

    cleanup_lock = threading.Lock()

    def open_projects() -> set[str]:
        """Projects open in a window: watched (POST /projects/open) or in the session's windows."""
        ids = set(watch.watched())
        try:
            session = load_session(paths)
        except OSError:
            session = None
        return ids | {w.project_id for w in session.windows} if session else ids

    def run_cleanup(everything: bool = False, wait: bool = True, spare: frozenset[str] = frozenset()) -> int:
        """Clean the build folder (build/cache.py) and return the bytes freed. The busy and open sets are
        taken now; each clearing runs under the build manager's lock, so no build of that project can start
        in between. `spare` projects are treated as open (the one that just built). Without `wait`, a run
        already going is enough and this returns 0."""
        if not cleanup_lock.acquire(blocking=wait):
            return 0
        try:
            def guard(project_id: str, fn):
                return builds.run_if_no_build(project_id, fn)

            c = connect(paths.db_file)
            try:
                return cache.clean(c, paths, now=datetime.now(timezone.utc), busy=builds.busy_projects(),
                                   open_projects=open_projects() | spare, everything=everything, guard=guard)
            finally:
                c.close()
        finally:
            cleanup_lock.release()

    def cleanup_quietly(just_built: str | None = None) -> None:
        """At start-up and after a build. The project that just built counts as in use: with no window open
        (an agent built it) it must not lose the folder it built in."""
        try:
            run_cleanup(wait=False, spare=frozenset() if just_built is None else frozenset({just_built}))
        except Exception:
            log.exception("cleaning the build files failed")

    builds.after_build = cleanup_quietly

    def sweep_quietly() -> None:
        try:
            sweep_imports(paths)
        except Exception:
            log.exception("deleting what an unfinished import left failed")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        write_marker(paths)
        builds.start()
        threading.Thread(target=cleanup_quietly, name="build-cleanup", daemon=True).start()
        threading.Thread(target=sweep_quietly, name="import-sweep", daemon=True).start()
        if check_tex_on_start:
            threading.Thread(target=check_tex, name="tex-check", daemon=True).start()
        write_instance(paths.instance_file, port, token, os.getpid())
        dog = asyncio.create_task(watchdog())
        yield
        dog.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await dog
        builds.stop()
        watch.stop_all()
        paths.instance_file.unlink(missing_ok=True)
        clear_marker(paths)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.paths = paths
    app.state.port = port
    app.state.notices = notices
    app.state.lifecycle = lifecycle
    app.state.previous_exit = previous_exit
    app.state.request_exit = request_exit
    app.state.hub = hub
    app.state.watch = watch
    app.state.builds = builds
    app.state.synctex = SyncTexCache()  # parsed SyncTeX data of each project's newest build jumped in
    app.state.cleanup = run_cleanup
    app.state.tex_status = None  # TexStatus once the first check has run
    app.state.tex_checked_at = None  # ISO time the last check finished
    app.state.session_value = load_session_key(paths, token)  # stored, never the launch token
    app.state.agent_key = load_agent_key(paths, token, app.state.session_value)  # stored, equal to neither
    app.state.agent_sessions = AgentSessions()
    app.state.live = LiveWindows(hub)
    app.state.imports = routes_import.RunningImport()
    app.add_middleware(SecurityMiddleware, port=port)
    app.include_router(routes_agent.router)
    app.include_router(routes_agent_ui.router)
    app.include_router(routes_projects.router)
    app.include_router(routes_files.router)
    app.include_router(routes_import.router)
    app.include_router(routes_move.router)
    app.include_router(routes_builds.router)
    app.include_router(routes_app.router)
    app.state.frontend_dir = frontend_dir
    # Mounted even when the folder is missing now (404 until it exists): a build made after start-up is served.
    app.mount("/assets", _LateStaticFiles(directory=frontend_dir / "assets", check_dir=False), name="assets")

    @app.exception_handler(StudioError)
    async def studio_error(request: Request, exc: StudioError):
        return error_response(exc.status, exc.code, exc.message, exc.detail)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Keep location, message and type only: "input"/"ctx" would echo request data.
        errors = [{"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
        return error_response(422, "invalid_request", "Request validation failed", {"errors": jsonable_encoder(errors)})

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        code = _HTTP_CODES.get(exc.status_code, "http_error")
        resp = error_response(exc.status_code, code, str(exc.detail))
        if exc.headers:
            resp.headers.update(exc.headers)
        return resp

    @app.get("/")
    async def index(request: Request):
        supplied = request.query_params.get("token")
        if supplied is not None:
            if not secrets.compare_digest(supplied.encode(), token.encode()):
                raise BadToken("Invalid launch token")
            # `mylatex <folder>`: the folder to open survives the redirect; the token does not.
            folder = request.query_params.get("open")
            resp = RedirectResponse(f"/?open={quote(folder, safe='')}" if folder else "/", status_code=303)
            resp.set_cookie(
                SESSION_COOKIE, app.state.session_value, httponly=True, samesite="strict", path="/"
            )
            return resp
        if not session_valid(request.cookies, app.state.session_value):
            raise Unauthorized("Missing or invalid session")
        index_file = frontend_dir / "index.html"
        if index_file.is_file():
            # Re-checked on every load, so a window opened after an update gets the new interface.
            return FileResponse(index_file, media_type="text/html", headers={"Cache-Control": "no-cache"})
        return PlainTextResponse("The interface isn't built. Run setup.cmd.")

    @app.get("/favicon.svg")
    async def favicon():
        # Public on purpose: the browser asks for it without the session, and it is only the app's icon.
        icon_file = frontend_dir / "favicon.svg"
        if not icon_file.is_file():
            raise StarletteHTTPException(404, "Not found")
        return FileResponse(icon_file, media_type="image/svg+xml")

    @app.websocket("/ws")
    async def ws_endpoint(websocket: WebSocket):
        # HTTP middleware does not run on the upgrade, so every check is repeated here.
        origin = websocket.headers.get("origin")
        if (
            not check_host(websocket.headers.get("host"), port)
            or origin is None
            or not check_origin(origin, port)
            or not session_valid(websocket.cookies, app.state.session_value)
        ):
            await websocket.close(code=WS_POLICY_VIOLATION)
            return
        # The window's id (sessionStorage): its agent registry entry goes when its last socket closes.
        window_id = websocket.query_params.get("window")
        if window_id is not None and not _WINDOW_ID.fullmatch(window_id):
            window_id = None
        sub = app.state.hub.subscribe()  # before accept(): nothing published after connect is lost
        opened = False
        try:
            await websocket.accept()
            lifecycle.window_opened()
            opened = True
            if window_id is not None:
                app.state.live.socket_opened(window_id)
            disconnect = asyncio.ensure_future(websocket.receive())
            try:
                while True:
                    nxt = asyncio.ensure_future(sub.get())
                    done, _ = await asyncio.wait({nxt, disconnect}, return_when=asyncio.FIRST_COMPLETED)
                    if disconnect in done:
                        nxt.cancel()
                        return
                    event = nxt.result()
                    if event is None:  # queue overflow: client refetches on reconnect
                        await websocket.close(code=WS_TRY_AGAIN_LATER)
                        return
                    await websocket.send_json(event)
            finally:
                disconnect.cancel()
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            if opened:
                lifecycle.window_closed()
                if window_id is not None:
                    app.state.live.socket_closed(window_id)
            sub.close()

    return app
