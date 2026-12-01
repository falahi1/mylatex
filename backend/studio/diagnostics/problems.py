"""The shape of one diagnostic, shared by the log parser and the bibliography parsers."""
from dataclasses import dataclass
from typing import Literal


@dataclass
class Problem:
    severity: Literal["error", "warning", "info"]
    category: str
    file: str | None
    line: int | None
    message: str
    raw_excerpt: str = ""
    detail: dict | None = None
