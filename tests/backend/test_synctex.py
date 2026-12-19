import gzip
import threading
from pathlib import Path

import pytest

from studio.build.command import short_path
from studio.build.synctex import Box, Source, SyncTex, SyncTexCache, SyncTexUnreadable, map_input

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


def _sp(pt: float) -> int:
    return round(pt * 65781.76)


def _lines(path: Path, *lines: tuple[str, float, list[str]]) -> SyncTex:
    """A one-page SyncTeX file of text lines: (hbox tag,line; baseline in pt; child records with h in pt)."""
    body = []
    for tagline, base, kids in lines:
        body.append(f"({tagline}:{_sp(100)},{_sp(base)}:{_sp(300)},{_sp(7)},{_sp(2)}")
        for kid in kids:
            kind, tl, h, *w = kid.split()
            body.append(f"{kind}{tl}:{_sp(float(h))},{_sp(base)}" + (f":{_sp(float(w[0]))}" if w else ""))
        body.append(")")
    text = ("SyncTeX Version:1\nInput:1:C:\\fixture\\two-file\\main.tex\nInput:2:C:\\fixture\\two-file\\ch\\two.tex\n"
            "Output:pdf\nMagnification:1000\nUnit:1\nX Offset:0\nY Offset:0\nContent:\n{1\n[1,8:0,0:0,0,0\n"
            + "\n".join(body) + "\n]\n}1\nPostamble:\nCount:1\nPost scriptum:\n")
    path.write_bytes(gzip.compress(text.encode()))
    return SyncTex.load(path, project_root=ROOT, link=None, out_dir=Path(r"C:\out"))


def test_reverse_passes_over_luatex_s_font_kerns_and_math_in_a_line_with_glue(tmp_path):
    # LuaTeX (real build, 2026-12-18): a kern inside a word, the x after it and math records carry main.tex 6,
    # the \include that ended the page, among words of ch/two.tex line 1. The tool answers the words' line.
    s = _lines(tmp_path / "lua.synctex.gz", ("2,6", 100, [
        "g 2,1 110", "x 2,1 130", "g 2,1 133", "k 1,6 133 0.3", "x 1,6 150", "g 2,1 153", "$ 1,6 153", "x 2,1 170"]))
    assert s.reverse(1, 140, 98) == Source("ch/two.tex", 1, "project")
    assert s.reverse(1, 160, 98) == Source("ch/two.tex", 1, "project")


def test_reverse_takes_a_kern_from_where_it_starts_in_a_line_without_glue(tmp_path):
    # XeTeX (real build): the spaces between words are kerns, and a kern's h is where it ends. A point inside the
    # space [177, 180] is the tool's line 5, not the line of the kern before.
    s = _lines(tmp_path / "xe.synctex.gz", ("2,6", 100, ["k 2,4 150 3", "x 2,4 170", "k 2,5 180 3", "x 2,5 200"]))
    assert s.reverse(1, 178, 98) == Source("ch/two.tex", 5, "project")
    assert s.reverse(1, 160, 98) == Source("ch/two.tex", 4, "project")


def test_forward_of_a_blank_line_after_a_paragraph_is_its_last_line_not_all_of_it(tmp_path):
    # Every line of a paragraph (its hbox, the x at its start) carries the blank line that ended it [T]; only the
    # closing kern and glue at the end of the last line are that line's own.
    s = _lines(tmp_path / "par.synctex.gz",
               ("2,6", 100, ["x 2,6 101", "g 2,1 120", "x 2,1 130"]),
               ("2,6", 112, ["x 2,6 101", "g 2,2 120", "x 2,2 130", "k 2,6 400 270", "g 2,6 400"]),
               ("1,8", 124, ["g 2,7 120", "x 2,7 130"]))
    page, boxes = s.forward("ch/two.tex", 6)
    assert page == 1 and boxes == [Box(pytest.approx(100), pytest.approx(105), pytest.approx(300), pytest.approx(9))]
    assert s.forward("ch/two.tex", 1) == (1, [Box(pytest.approx(100), pytest.approx(93), pytest.approx(300),
                                                  pytest.approx(9))])  # a text line: its own line only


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


def test_the_cache_keeps_the_eight_builds_used_last():
    cache, loads = SyncTexCache(), []

    def get(key):
        return cache.get(key, lambda: loads.append(key) or f"parsed {key}")

    for k in range(8):
        assert get(k) == f"parsed {k}"
    assert get(0) == "parsed 0" and loads == list(range(8))  # held: not parsed again, and now the newest used
    get(8)  # a ninth build: the one used longest ago (1) goes
    assert get(0) == "parsed 0" and get(2) == "parsed 2" and loads == list(range(9))
    get(1)
    assert loads == [*range(9), 1]


def test_the_cache_keeps_nothing_that_failed_to_load():
    cache = SyncTexCache()

    def fail():
        raise SyncTexUnreadable("damaged")

    with pytest.raises(SyncTexUnreadable):
        cache.get("b", fail)
    assert cache.get("b", lambda: "parsed") == "parsed"


def test_the_cache_is_safe_across_threads():
    cache, errors = SyncTexCache(), []

    def work(n):
        try:
            for i in range(300):
                key = (n * 7 + i) % 12
                assert cache.get(key, lambda: f"parsed {key}") == f"parsed {key}"
                assert len(cache) <= 8
        except Exception as e:  # reported below
            errors.append(e)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and len(cache) == 8
