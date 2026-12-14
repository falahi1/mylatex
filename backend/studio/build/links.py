"""The directory junction one build of a project goes through when Perl cannot reach the project folder.

latexmk (Perl) reads its working folder through the ANSI code page; a folder named outside it, on a drive
without 8.3 short names, is reached through `links\\<project id>`, an ASCII path. A link is a door into the
user's project: it is only ever removed as a link (os.rmdir on the junction), never entered.
"""
import _winapi
import logging
import os
from pathlib import Path

from studio.build import winacl
from studio.config import _is_ours, _is_real_folder
from studio.files.ops import _drive_type

log = logging.getLogger(__name__)

_DRIVE_REMOTE = 4  # GetDriveTypeW: DRIVE_REMOTE


def make_link(links: Path, name: str, target: Path, *, in_app_data: bool = False) -> Path:
    """A junction `links / name` to `target`, read back and checked. OSError when it can't be made (a target on
    a network share or drive, the folder `links` not a real folder of this user's, an entry of that name that
    is not a junction, a filesystem that refuses, or a target that can't be reached through the link);
    RuntimeError when it does not point at `target`. Whatever fails after the link is made removes it.
    in_app_data: `links` is the user's own data\\links, not the shared ProgramData fallback (see _own)."""
    full = os.path.abspath(target)
    # Windows makes a junction to a share it can reach, but nothing can be opened through it [T: WinError 123].
    if full.startswith("\\\\") or _drive_type(Path(full)) == _DRIVE_REMOTE:
        raise OSError(f"A link cannot reach a folder on a network share: {target}")
    links = Path(links)
    links.mkdir(exist_ok=True)
    if not _own(links, in_app_data):
        raise OSError(f"The links folder is not a folder of this user's: {links}")
    link = links / name
    if os.path.isjunction(link):
        remove_link(link)  # a leftover of a build the app did not finish
    _winapi.CreateJunction(str(target), str(link))
    try:
        points_at = os.readlink(link).removeprefix("\\\\?\\")
        if os.path.normcase(points_at) != os.path.normcase(full):
            raise RuntimeError(f"The link {link} points at {points_at}, not at {target}")
        if not os.path.samefile(link, target):
            raise OSError(f"The link {link} does not reach {target}")
    except BaseException:
        remove_link(link)
        raise
    return link


def _own(links: Path, in_app_data: bool) -> bool:
    """`links` is a real folder of this user's (config._is_ours). In the user's own data\\links (in_app_data),
    a real folder owned by BUILTIN\\Administrators, as one an elevated run makes, is first made the user's alone
    (winacl.make_owner_only), whether or not this run is elevated, so that a later run that is not elevated can
    use it: only the user and administrators can write there. Never in the shared ProgramData fallback, where
    another user could have moved such a folder into place and kept a handle that outlives the change; start-up
    refuses it there too. Any other owner is refused. OSError when Windows refuses the change."""
    if in_app_data and _is_real_folder(links) and winacl.owner_sid(links) == winacl.ADMINISTRATORS:
        winacl.make_owner_only(links)
    return _is_ours(links)  # checked again: refuses a folder swapped for a link meanwhile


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


def sweep_links(links: Path | None, *, in_app_data: bool = False) -> None:
    """Remove every link left in `links` (none survives a restart: each lives for one build)."""
    if links is None or not os.path.lexists(links):
        return
    try:
        ours = _own(Path(links), in_app_data)
    except OSError:
        log.warning("could not make the links folder %s the user's", links, exc_info=True)
        ours = False
    if not ours:  # a links folder that is itself a link, or another user's, is not entered
        log.warning("the links folder %s is not a folder of this user's; not swept", links)
        return
    try:
        entries = list(Path(links).iterdir())
    except OSError:
        log.warning("could not read the links folder %s", links, exc_info=True)
        return
    for entry in entries:
        remove_link(entry)
