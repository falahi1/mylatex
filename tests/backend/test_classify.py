import pytest

from studio.files.classify import classify


@pytest.mark.parametrize("name,cls", [
    ("main.tex", "source"), ("custom.CLS", "source"), ("x.sty", "source"), ("refs.bib", "source"),
    ("bibliography.bbl", "source"), ("main.aux", "generated"), ("main.synctex.gz", "generated"),
    ("main.run.xml", "generated"), ("fig.png", "asset"), ("fig.pdf", "asset"), ("notes.txt", "asset"),
])
def test_classify(name, cls):
    assert classify(name) == cls
