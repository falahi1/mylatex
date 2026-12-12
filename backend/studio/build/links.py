"""The directory junction one build of a project goes through when Perl cannot reach the project folder.

latexmk (Perl) reads its working folder through the ANSI code page; a folder named outside it, on a drive
without 8.3 short names, is reached through `links\\<project id>`, an ASCII path. A link is a door into the
user's project: it is only ever removed as a link (os.rmdir on the junction), never entered.
"""
import _winapi
import logging
import os
from pathlib import Path

from studio.config import _is_ours

log = logging.getLogger(__name__)


def make_link(links: Path, name: str, target: Path) -> Path:
    """A junction `links / name` to `target`, read back and checked. OSError when it can't be made (the folder
    `links` is not a real folder of this user's, an entry of that name is not a junction, or the filesystem
    refuses); RuntimeError, with the link removed, when it does not point at `target`."""
    links = Path(links)
    links.mkdir(exist_ok=True)
    if not _is_ours(links):
        raise OSError(f"The links folder is not a folder of this user's: {links}")
    link = links / name
    if os.path.isjunction(link):
        remove_link(link)  # a leftover of a build the app did not finish
    _winapi.CreateJunction(str(target), str(link))
    points_at = os.readlink(link).removeprefix("\\\\?\\")
    if os.path.normcase(points_at) != os.path.normcase(os.path.abspath(target)):
        remove_link(link)
        raise RuntimeError(f"The link {link} points at {points_at}, not at {target}")
    return link


def remove_link(link: Path) -> None:
    """Remove the junction itself, never what it points at. Anything else is logged and left; a junction that
    can't be removed now is swept at the next start."""
    if not os.path.isjunction(link):
        log.warning("%s is not a link; left alone", link)
        return
    try:
        os.rmdir(link)
    except OSError:
        log.warning("could not remove the link %s", link, exc_info=True)


def sweep_links(links: Path | None) -> None:
    """Remove every link left in `links` (none survives a restart: each lives for one build)."""
    if links is None or not os.path.lexists(links):
        return
    if not _is_ours(Path(links)):  # a links folder that is itself a link is not entered
        log.warning("the links folder %s is not a folder of this user's; not swept", links)
        return
    try:
        entries = list(Path(links).iterdir())
    except OSError:
        log.warning("could not read the links folder %s", links, exc_info=True)
        return
    for entry in entries:
        remove_link(entry)
