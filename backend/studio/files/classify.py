from typing import Literal

SOURCE_SUFFIXES = (".tex", ".cls", ".sty", ".bib", ".bst", ".def", ".cfg", ".ltx", ".dtx", ".bbl")
GENERATED_SUFFIXES = (
    ".aux", ".log", ".toc", ".lof", ".lot", ".out", ".fls", ".fdb_latexmk", ".synctex.gz",
    ".synctex", ".bcf", ".blg", ".run.xml", ".xdv", ".nav", ".snm", ".vrb", ".idx", ".ilg", ".ind",
)


def classify(rel_path: str) -> Literal["source", "asset", "generated"]:
    name = rel_path.lower()
    if name.endswith(GENERATED_SUFFIXES):
        return "generated"
    if name.endswith(SOURCE_SUFFIXES):
        return "source"
    return "asset"
