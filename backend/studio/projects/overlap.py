"""Shared folder-overlap rule: builds never write into a source tree (spec C.5)."""
import os
from pathlib import Path


def norm(p: Path | str) -> Path:
    return Path(os.path.normcase(str(Path(p).resolve())))


def is_drive_root(p: Path | str) -> bool:
    n = norm(p)
    return n == Path(n.anchor)


def _identity(p: Path) -> tuple[int, int] | None:
    try:
        st = os.stat(p)
    except (OSError, ValueError):
        return None
    return (st.st_dev, st.st_ino) if st.st_ino else None


def _holds(outer: Path, inner: Path) -> bool:
    """Whether `inner`, or a folder it lies in, is the very folder `outer`, whatever their names."""
    wanted = _identity(outer)
    return wanted is not None and any(_identity(p) == wanted for p in (inner, *inner.parents))


def overlaps(a: Path | str, b: Path | str) -> bool:
    """True if the folders are equal or one contains the other."""
    na, nb = norm(a), norm(b)
    if na == nb or na.is_relative_to(nb) or nb.is_relative_to(na):
        return True
    # On one drive the names decide. A folder can also be reached through a share, as \\localhost\C$\x.
    return na.anchor != nb.anchor and (_holds(na, nb) or _holds(nb, na))
