"""Merge log and bibliography problems, and classify a build's result."""
import re
from dataclasses import replace
from typing import Literal

from studio.diagnostics.problems import Problem

_CITATION_KEY = re.compile(r"Citation [`'](.*)' (?:on page|undefined)")


def _cite_key(p: Problem) -> str | None:
    if p.detail and p.detail.get("key"):
        return p.detail["key"]
    m = _CITATION_KEY.match(p.message)
    return m.group(1) if m else None


def merge_problems(log: list[Problem], blg: list[Problem]) -> list[Problem]:
    """Combine both lists; a missing citation named by both is kept once, with the better location."""
    log_cites = {k: p for p in log if p.category == "undefined_citation" and (k := _cite_key(p))}
    out = list(log)
    for p in blg:
        k = _cite_key(p) if p.category == "undefined_citation" else None
        mate = log_cites.get(k) if k else None
        if mate is None:
            out.append(p)
        elif mate.file is None and p.file is not None:
            out[out.index(mate)] = log_cites[k] = p  # the .blg one has the better location
        elif mate.detail is None and p.detail:
            # the citation action needs the key; log_cites must follow the replacement
            out[out.index(mate)] = log_cites[k] = replace(mate, detail=p.detail)
    # Every row, not only the last one per key, carries the key the citation action needs.
    return [replace(p, detail={**(p.detail or {}), "key": k})
            if p.category == "undefined_citation" and not (p.detail or {}).get("key") and (k := _cite_key(p))
            else p for p in out]


def counts(problems: list[Problem]) -> tuple[int, int]:
    """(errors, warnings)."""
    return (sum(p.severity == "error" for p in problems),
            sum(p.severity == "warning" for p in problems))


def classify(problems: list[Problem], pdf_exists: bool) -> Literal["succeeded", "succeeded_with_warnings", "failed"]:
    if not pdf_exists or any(p.severity == "error" for p in problems):
        return "failed"
    if any(p.severity == "warning" and p.category != "overfull" for p in problems):
        return "succeeded_with_warnings"
    return "succeeded"
