import gzip
from pathlib import Path

import pytest

from studio.build.command import short_path
from studio.build.synctex import Box, Source, SyncTex, SyncTexUnreadable, map_input

FIXTURE = Path(__file__).parent / "fixtures" / "synctex" / "two-file"
ROOT = Path(r"C:\fixture\two-file")


def load():
    return SyncTex.load(FIXTURE / "main.synctex.gz", project_root=ROOT, link=None, out_dir=Path(r"C:\out"))


def overlaps(a: Box, b: Box) -> bool:
    return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h


# Reference answers: MiKTeX's synctex 1.5 on this source, 2026-12-18 (see the Task 2 brief).

def test_reverse_lands_on_the_tool_s_lines():
    assert load().reverse(1, 200, 250) == Source("ch/two.tex", 1, "project")
    assert load().reverse(1, 150, 135) == Source("main.tex", 3, "project")


def test_reverse_inside_a_line_gives_its_text_not_the_line_box_s_own_tag():
    # The line of ch/two.tex is an hbox recorded as main.tex line 8; the words inside it are ch/two.tex line 1.
    assert load().reverse(1, 300, 166) == Source("ch/two.tex", 1, "project")
    assert load().reverse(1, 200, 154) == Source("main.tex", 4, "project")


def test_reverse_takes_the_record_left_of_the_point_as_the_tool_does():
    # Measured with synctex edit on 2026-12-18. Right of the last word the paragraph's closing kern (main.tex
    # line 8) is nearest, but the tool answers the last word's line; before the first word, the word after.
    assert load().reverse(1, 450, 166) == Source("ch/two.tex", 2, "project")
    assert load().reverse(1, 140, 155) == Source("main.tex", 4, "project")


def test_reverse_off_text_takes_the_nearest_line():
    # Left margin beside the ch/two.tex line: the tool says main.tex 1 (\documentclass); the nearest line is better.
    assert load().reverse(1, 60, 162) == Source("ch/two.tex", 1, "project")


def test_reverse_on_a_page_without_records_is_none():
    assert load().reverse(2, 100, 100) is None


def test_forward_box_matches_the_tool():
    page, boxes = load().forward("ch/two.tex", 1)
    assert page == 1
    assert any(overlaps(b, Box(133.768356, 170.477890 - 8.855677, 343.711060, 8.855677)) for b in boxes)
    assert len(boxes) == len(set(boxes))


def test_forward_box_is_in_pdf_points_from_the_top_left():
    _, boxes = load().forward("ch/two.tex", 1)
    b = next(b for b in boxes if overlaps(b, Box(200, 165, 1, 1)))
    # The tool works in single precision: its W is 343.711060, the exact 22609920 sp is 343.711083 pt.
    assert (b.x, b.y, b.w, b.h) == pytest.approx((133.768356, 170.477890 - 8.855677, 343.711060, 8.855677), abs=1e-4)


def test_forward_ignores_case():
    assert load().forward("CH/Two.tex", 1)[0] == 1


def test_forward_moves_to_a_following_line_at_most_five_on_and_no_further():
    assert load().forward("main.tex", 1) == load().forward("main.tex", 3)  # nothing on 1 and 2; 3 is the heading
    assert load().forward("main.tex", 9) is None   # past the end: nothing within five lines
    assert load().forward("refs.bib", 1) is None


def _synthetic(path: Path, preamble: str = "Magnification:1000\nUnit:1\nX Offset:0\nY Offset:0\n") -> Path:
    """A one-page SyncTeX file whose only text is main.tex line 7."""
    text = ("SyncTeX Version:1\nInput:1:C:\\fixture\\two-file\\main.tex\nOutput:pdf\n" + preamble +
            "Content:\n{1\n[1,7:4736286,46220574:26673152,41484288,0\n(1,7:8799518,10000000:22609920,455111,127431\n"
            "g1,7:9000000,10000000\n)\n]\n}1\nPostamble:\nCount:3\nPost scriptum:\n")
    path.write_bytes(gzip.compress(text.encode()))
    return path


def test_forward_looks_exactly_five_lines_on(tmp_path):
    s = SyncTex.load(_synthetic(tmp_path / "s.synctex.gz"), project_root=ROOT, link=None, out_dir=Path(r"C:\out"))
    assert s.forward("main.tex", 2)[0] == 1  # line 7 is five on
    assert s.forward("main.tex", 1) is None  # six on: too far


def test_map_input_cases(tmp_path):
    project = tmp_path / "Long Project Folder"
    (project / "ch").mkdir(parents=True)
    (project / "ch" / "two.tex").write_text("x")
    out = tmp_path / "out"
    out.mkdir()
    link = tmp_path / "links" / "p1"  # never made: the link is gone once the build ends
    kw = dict(project_root=project, link=link, out_dir=out)

    assert map_input(f"{link}\\ch\\two.tex", **kw) == ("ch/two.tex", "project")
    assert map_input(f"{str(link).upper()}\\main.tex", **kw) == ("main.tex", "project")
    assert map_input(f"{project}\\ch\\two.tex", **kw) == ("ch/two.tex", "project")
    assert map_input(f"\\\\?\\{project}\\ch\\two.tex", **kw) == ("ch/two.tex", "project")
    assert map_input(f"{project}/ch\\two.tex", **kw) == ("ch/two.tex", "project")
    short = short_path(str(project / "ch" / "two.tex"))
    assert map_input(short, **kw) == ("ch/two.tex", "project")  # the same path where 8.3 names are off
    assert map_input(f"{out}\\main.bbl", **kw) == ("main.bbl", "generated")
    assert map_input(r"C:\MiKTeX\tex\latex\base\article.cls", **kw) == ("article.cls", "outside")
    assert map_input(f"{project}\\..\\elsewhere.tex", **kw) == ("elsewhere.tex", "outside")
    assert map_input(r"..\up.tex", **kw) == ("up.tex", "outside")
    assert map_input(r"\\?\UNC\fileserver\share\secret\x.tex", **kw) == ("x.tex", "outside")
    assert map_input(r"\\fileserver\share\secret\x.tex", **kw) == ("x.tex", "outside")


def _gz(path: Path, data: bytes) -> Path:
    path.write_bytes(gzip.compress(data))
    return path


def test_damaged_and_truncated_files_raise_unreadable(tmp_path):
    good = (FIXTURE / "main.synctex.gz").read_bytes()
    text = gzip.decompress(good)
    cases = {
        "missing": tmp_path / "missing.synctex.gz",
        "not gzip": tmp_path / "junk.synctex.gz",
        "cut gzip": tmp_path / "cut.synctex.gz",
        "not synctex": _gz(tmp_path / "other.synctex.gz", b"hello\n"),
        "cut text": _gz(tmp_path / "cuttext.synctex.gz", text[: len(text) // 2]),
        "bad record": _gz(tmp_path / "bad.synctex.gz", text.replace(b"x5,1:10255874,11086905", b"x5,1:oops")),
        "unbalanced": _gz(tmp_path / "unbal.synctex.gz", text.replace(b"\n]\n!1980", b"\n]\n]\n]\n!1980")),
        "unit 0": _synthetic(tmp_path / "u0.synctex.gz", "Magnification:1000\nUnit:0\n"),
        "magnification 0": _synthetic(tmp_path / "m0.synctex.gz", "Magnification:0\nUnit:1\n"),
        "unit not a number": _synthetic(tmp_path / "un.synctex.gz", "Magnification:1000\nUnit:one\n"),
    }
    cases["not gzip"].write_bytes(b"not a gzip file")
    cases["cut gzip"].write_bytes(good[: len(good) // 2])
    for path in cases.values():
        with pytest.raises(SyncTexUnreadable):
            SyncTex.load(path, project_root=ROOT, link=None, out_dir=Path(r"C:\out"))
