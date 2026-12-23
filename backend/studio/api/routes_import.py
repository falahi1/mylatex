"""Importing a ZIP as a new project, and cancelling that (spec 3.6, 5.4)."""
import asyncio
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from time import monotonic
from typing import Annotated

from fastapi import Depends, Query, Request
from fastapi import Path as PathParam
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect
from starlette.responses import Response

from studio.api.routes_projects import ProjectOut, project_out
from studio.api.security import api_router, get_conn
from studio.errors import DiskFull, FileTooLarge, ImportBusy, ImportCancelled
from studio.files import upload as uploads
from studio.files.atomic import _is_disk_full
from studio.projects.importzip import check_target, import_zip

router = api_router("/api/v1")

PROGRESS_INTERVAL_S = 0.2
_IMPORT_ID = r"^[A-Za-z0-9_-]{1,64}$"


class RunningImport:
    """The one import that may run at a time, and the flag that stops it."""

    def __init__(self):
        self._lock = threading.Lock()
        self._running: tuple[str, threading.Event] | None = None

    @contextmanager
    def start(self, import_id: str) -> Iterator[threading.Event]:
        cancel = threading.Event()
        with self._lock:
            if self._running is not None:
                raise ImportBusy("Another ZIP is being imported")
            self._running = import_id, cancel
        try:
            yield cancel
        finally:
            with self._lock:
                self._running = None

    def cancel(self, import_id: str) -> None:
        with self._lock:
            if self._running is not None and self._running[0] == import_id:
                self._running[1].set()


class ImportOut(BaseModel):
    project: ProjectOut
    guessed_name: str | None


async def _receive_body(request: Request, body, cancel: threading.Event) -> None:
    """Spool the body as the upload route does, stopping at the limit."""
    total = 0
    try:
        async for chunk in request.stream():
            if cancel.is_set():
                break
            total += len(chunk)
            if total > uploads.MAX_UPLOAD_BYTES:
                raise FileTooLarge("The ZIP file is too large", {"limit_bytes": uploads.MAX_UPLOAD_BYTES})
            body.write(chunk)
        body.seek(0)
    except ClientDisconnect:
        cancel.set()
    except OSError as exc:
        if _is_disk_full(exc):
            raise DiskFull("Not enough disk space for the uploaded ZIP") from exc
        raise
    if cancel.is_set():
        raise ImportCancelled("The import was cancelled")


async def _cancel_when_dropped(request: Request, cancel: threading.Event) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass
    cancel.set()


async def _wait_for(job: asyncio.Future, cancel: threading.Event) -> ImportOut:
    """The result of the import in its thread. If this task is cancelled (the backend stops), the import is told to
    stop and still waited for: it uses the request's file and database connection."""
    stopped = False
    while not job.done():
        try:
            await asyncio.wait({job})
        except asyncio.CancelledError:
            stopped = True
            cancel.set()
    if stopped:
        job.exception()  # looked at, so that asyncio doesn't report it as missed
        raise asyncio.CancelledError
    return job.result()


@router.post("/projects/import-zip", status_code=201)
async def import_(request: Request, parent_path: str, name: str,
                  import_id: Annotated[str, Query(pattern=_IMPORT_ID)], confirm_no_tex: bool = False,
                  conn=Depends(get_conn)) -> ImportOut:
    state, parent = request.app.state, Path(parent_path)
    await run_in_threadpool(check_target, conn, state.paths, parent, name)  # before the body is read
    sent_at = float("-inf")

    def progress(done: int, total: int) -> None:
        nonlocal sent_at
        now = monotonic()
        if now - sent_at >= PROGRESS_INTERVAL_S:
            sent_at = now
            state.hub.publish("import.progress", {"import_id": import_id, "done_bytes": done, "total_bytes": total})

    with (state.imports.start(import_id) as cancel, state.lifecycle.working(),
          tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as body):
        await _receive_body(request, body, cancel)

        def work() -> ImportOut:
            p, guessed = import_zip(conn, state.paths, body, parent, name, confirm_no_tex=confirm_no_tex,
                                    cancelled=cancel.is_set, progress=progress)
            state.watch.ensure(p.id, Path(p.path))
            return ImportOut(project=project_out(conn, p, state.paths), guessed_name=guessed)

        # Not run_in_threadpool: cancelling that gives up on the thread while it is still at work.
        job = asyncio.get_running_loop().run_in_executor(None, work)
        dropped = asyncio.create_task(_cancel_when_dropped(request, cancel))
        try:
            return await _wait_for(job, cancel)
        finally:
            dropped.cancel()


@router.post("/projects/import-zip/{import_id}/cancel", status_code=204)
async def cancel_import(import_id: Annotated[str, PathParam(pattern=_IMPORT_ID)], request: Request) -> Response:
    """Asks a running import to stop. One that isn't running, or has its final folder already, is left as it is."""
    request.app.state.imports.cancel(import_id)
    return Response(status_code=204)
