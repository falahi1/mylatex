"""A note in app data while a move runs, so that the next start can say that a crash or power cut stopped it.

It undoes nothing: it tells the user where to look."""
import logging
from collections.abc import Iterator
from contextlib import contextmanager

from pydantic import BaseModel

from studio.config import AppPaths
from studio.errors import StudioError
from studio.files.atomic import atomic_write_bytes

log = logging.getLogger(__name__)
_FOLDER = "moves"  # in the data folder: one <id>.json for each move under way or cut short


class Unfinished(BaseModel):
    project: str  # its name
    items: list[tuple[str, str]]
    aside: list[str]  # where the files it replaces are set aside


def write(paths: AppPaths, id: str, project: str, items: list[tuple[str, str]], aside: list[str]) -> None:
    """Never raises: a move goes ahead without its note."""
    try:
        (paths.data / _FOLDER).mkdir(exist_ok=True)
        note = Unfinished(project=project, items=items, aside=aside)
        atomic_write_bytes(paths.data / _FOLDER / f"{id}.json", note.model_dump_json().encode("utf-8"))
    except (OSError, StudioError, ValueError):  # ValueError: a file name that is not valid Unicode
        log.warning("could not note a move; nothing will say so if it is cut short", exc_info=True)


def drop(paths: AppPaths, id: str) -> None:
    try:
        (paths.data / _FOLDER / f"{id}.json").unlink(missing_ok=True)
    except OSError:  # the next start then names a move that had ended
        log.warning("could not remove the note of a move", exc_info=True)


@contextmanager
def noted(paths: AppPaths, id: str, project: str, items: list[tuple[str, str]], aside: list[str]) -> Iterator[None]:
    """Keeps the note while the block runs. It stays only if the app is killed: any other end of a move, a failed undo
    included, is told to the user as it happens."""
    write(paths, id, project, items, aside)
    try:
        yield
    finally:
        drop(paths, id)


def read_all(paths: AppPaths) -> dict[str, Unfinished]:
    """The moves that were cut short, by id. Only right at start-up, before a move can run."""
    found = {}
    for note in sorted((paths.data / _FOLDER).glob("*.json")):
        try:
            found[note.stem] = Unfinished.model_validate_json(note.read_bytes())
        except (OSError, ValueError):
            log.warning("the move note %s is damaged; ignored", note.name)
    return found
