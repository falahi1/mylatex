import os
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path

from studio.analysis.magic import read_magic
from studio.build.command import unsupported_root_name
from studio.errors import NotText
from studio.files.textcodec import decode

MAX_DEPTH = 4  # subfolders below the project root
MAX_FILES = 2000
MAX_BYTES = 64 * 1024

INPUT_RE = re.compile(r"\\(?:input|include|subfile)(?![A-Za-z])\s*\{([^}]*)\}")
GRAPHICS_RE = re.compile(r"\\includegraphics\*?\s*(?:<[^<>{}]*>\s*)?(?:\[[^\]]*\]\s*)*\{([^}]*)\}")
_DOCCLASS_RE = re.compile(r"\\documentclass(?![A-Za-z])")
BIBLIOGRAPHY_RE = re.compile(r"\\bibliography(?![A-Za-z])\s*\{([^}]*)\}")
ADDBIBRESOURCE_RE = re.compile(r"\\addbibresource(?![A-Za-z])\s*(?:\[[^\]]*\]\s*)?\{([^}]*)\}")
BIBSTYLE_RE = re.compile(r"\\bibliographystyle(?![A-Za-z])\s*\{([^}]*)\}")
_FILECONTENTS_RE = re.compile(r"\\begin\s*\{filecontents\*?\}\s*(?:\[[^\]]*\])?\s*\{([^}]*)\}")


@dataclass
class RootCandidate:
    rel_path: str
    score: int
    reasons: list[str] = field(default_factory=list)


def _strip_comments(text: str) -> str:
    out = []
    for line in text.split("\n"):
        for i, ch in enumerate(line):
            if ch != "%":
                continue
            backslashes = len(line[:i]) - len(line[:i].rstrip("\\"))
            if backslashes % 2 == 0:  # an odd run means \% (escaped)
                line = line[:i]
                break
        out.append(line)
    return "\n".join(out)


def scan_inputs(text: str) -> list[str]:
    return [m.strip() for m in INPUT_RE.findall(_strip_comments(text))]


def scan_graphics(text: str) -> list[str]:
    r"""Names from `\includegraphics[...]{name}`, as written; comments ignored."""
    return [n for m in GRAPHICS_RE.findall(_strip_comments(text)) if (n := m.strip())]


def scan_bib_resources(text: str) -> list[str]:
    r"""Names from `\bibliography{a,b}` and `\addbibresource{a.bib}`, as written; comments ignored."""
    text = _strip_comments(text)
    names = [n.strip() for m in BIBLIOGRAPHY_RE.findall(text) for n in m.split(",")]
    names += [m.strip() for m in ADDBIBRESOURCE_RE.findall(text)]
    return [n for n in names if n]


def scan_bib_styles(text: str) -> list[str]:
    r"""Names from `\bibliographystyle{x}`, as written; comments ignored."""
    return [n for m in BIBSTYLE_RE.findall(_strip_comments(text)) if (n := m.strip())]


def scan_filecontents(text: str) -> list[str]:
    r"""Files a `filecontents` environment writes when the document is compiled; comments ignored."""
    return [n for m in _FILECONTENTS_RE.findall(_strip_comments(text)) if (n := m.strip())]


def _tex_files(project_root: Path) -> list[str]:
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(project_root):
        here = Path(dirpath)
        rel_dir = here.relative_to(project_root)
        depth = len(rel_dir.parts)
        dirnames[:] = sorted(
            d for d in dirnames
            if not d.startswith(".")
            and not (here / d).is_symlink()
            and not os.path.isjunction(here / d)
            and depth < MAX_DEPTH
        )
        for name in sorted(filenames):
            if name.lower().endswith(".tex"):
                found.append((rel_dir / name).as_posix())
                if len(found) >= MAX_FILES:
                    return found
    return found


def read_prefix(path: Path) -> str | None:
    try:
        with open(path, "rb") as fh:
            data = fh.read(MAX_BYTES)
        return decode(data).text
    except (OSError, NotText):
        return None


def detect_roots(project_root: Path, skip: frozenset[str] = frozenset()) -> list[RootCandidate]:
    """`skip`: project-relative files not to open."""
    texts: dict[str, str] = {}
    magic_roots: dict[str, str | None] = {}
    from studio.files.cloud import conflict_copies  # here: cloud.py imports this module
    tex_files = _tex_files(project_root)
    copies = {copy for copy, _original in conflict_copies(tex_files)}  # OneDrive's other version of a file is not a second root
    for rel in tex_files:
        if rel in copies or rel in skip:
            continue
        text = read_prefix(project_root / rel)
        if text is not None:
            texts[rel] = _strip_comments(text)
            magic_roots[rel] = read_magic(text).root  # from the raw text: magic lines are comments

    included: set[str] = set()
    for rel, text in texts.items():
        base = posixpath.dirname(rel)
        for arg in scan_inputs(text):
            for folder in (base, ""):
                for name in (arg, arg + ".tex"):
                    target = posixpath.normpath(posixpath.join(folder, name))
                    if target in texts and target != rel:
                        included.add(target)

    named_by_magic: set[str] = set()  # targets of a magic root; files that name one are children, not roots
    children: set[str] = set()
    for rel, magic_root in magic_roots.items():
        if magic_root is None:
            continue
        target = posixpath.normpath(posixpath.join(posixpath.dirname(rel), magic_root.replace("\\", "/")))
        if not target.lower().endswith(".tex"):
            target += ".tex"
        if target in texts and target != rel:
            named_by_magic.add(target)
            children.add(rel)

    folder_name = project_root.name.casefold()
    candidates: list[RootCandidate] = []
    for rel, text in texts.items():
        if rel in children or not _DOCCLASS_RE.search(text) or unsupported_root_name(rel) is not None:  # the build would refuse it
            continue
        score, reasons = 0, []
        if rel == "main.tex":
            score += 100
            reasons.append("named_main")
        if posixpath.splitext(posixpath.basename(rel))[0].casefold() == folder_name:
            score += 50
            reasons.append("named_after_folder")
        if rel in named_by_magic:
            score += 200
            reasons.append("named_by_magic_root")
        if rel not in included:
            score += 20
            reasons.append("not_included")
        if "/" not in rel:
            score += 5
            reasons.append("top_level")
        candidates.append(RootCandidate(rel, score, reasons))
    return sorted(candidates, key=lambda c: (-c.score, c.rel_path))


def choose_root(candidates: list[RootCandidate]) -> str | None:
    return candidates[0].rel_path if len(candidates) == 1 else None