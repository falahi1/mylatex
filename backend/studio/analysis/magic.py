"""`% !TEX root = ...` and `% !TEX program = ...` comments at the top of a .tex file."""
import re
from dataclasses import dataclass

MAGIC_LINES = 20
_PROGRAMS = {"pdflatex", "xelatex", "lualatex"}
_MAGIC_RE = re.compile(r"^\s*%\s*!\s*TeX\s+(?:TS-)?(root|program)\s*=\s*(.*?)\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Magic:
    root: str | None
    program: str | None


def read_magic(text: str) -> Magic:
    first: dict[str, str] = {}  # the first match of each key decides, even if its value is then unusable
    for line in text.split("\n")[:MAGIC_LINES]:
        m = _MAGIC_RE.match(line)
        if m is not None:
            first.setdefault(m.group(1).lower(), m.group(2))
    program = first.get("program", "").lower()
    return Magic(first.get("root") or None, program if program in _PROGRAMS else None)
