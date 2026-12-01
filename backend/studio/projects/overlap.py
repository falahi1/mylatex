"""Shared folder-overlap rule: builds never write into a source tree (spec C.5)."""
import os
from pathlib import Path


def norm(p: Path | str) -> Path:
    return Path(os.path.normcase(str(Path(p).resolve())))


def is_drive_root(p: Path | str) -> bool:
    n = norm(p)
    return n == Path(n.anchor)


def overlaps(a: Path | str, b: Path | str) -> bool:
    """True if the folders are equal or one contains the other."""
    na, nb = norm(a), norm(b)
    return na == nb or na.is_relative_to(nb) or nb.is_relative_to(na)
