"""The MyLaTeX logo: bold pixel grid, half-block terminal banner and SVG output."""
import io
import re
import shutil

from studio import brand

ANSI = re.compile(r"\x1b\[[0-9;]*m")


class FakeStream(io.StringIO):
    def __init__(self, tty: bool):
        super().__init__()
        self._tty = tty

    def isatty(self):
        return self._tty


def test_glyph_grid_matches_constraints():
    grid = brand.bold_grid()
    assert len(grid) == 21
    assert all(len(row) == brand.banner_width() for row in grid)
    # Glyph indices: 0 backslash, 1 M, 2 y, 3 L, 4 a, 5 T, 6 e, 7 X. Only the y's tail goes below the baseline.
    for row in grid[15:19]:
        assert {cell for cell in row if cell >= 0} == {2}
    assert any(cell == 2 for cell in grid[18])
    assert all(cell < 0 for cell in grid[19] + grid[20])  # the two shadow rows hold no letters
    # Capitals fill rows 0..14, lowercase start at row 4 (top pixel row 2).
    assert {cell for cell in grid[0] if cell >= 0} == {0, 1, 3, 5, 7}
    assert {cell for cell in grid[3] if cell >= 0}.isdisjoint({2, 4, 6})
    assert {2, 4, 6} <= {cell for cell in grid[4] if cell >= 0}


def test_banner_lines_use_half_blocks():
    for color in (True, False):
        lines = brand.banner_lines(color)
        assert len(lines) == 11
        for line in lines:
            plain = ANSI.sub("", line)
            assert len(plain) <= brand.banner_width()
            assert set(plain) <= set(" ▀▄█")
    assert "▀" in "".join(brand.banner_lines(False)) and "█" in "".join(brand.banner_lines(False))


def test_banner_falls_back_when_narrow(monkeypatch):
    monkeypatch.setattr(shutil, "get_terminal_size", lambda *a, **k: shutil.os.terminal_size((80, 24)))
    stream = FakeStream(tty=True)
    brand.print_banner(stream, "0.1.0")
    assert stream.getvalue() == "MyLaTeX 0.1.0\n"


def test_banner_shows_on_a_wide_terminal(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(shutil, "get_terminal_size", lambda *a, **k: shutil.os.terminal_size((200, 50)))
    stream = FakeStream(tty=True)
    brand.print_banner(stream, "0.1.0")
    assert "█" in stream.getvalue() and "\x1b[38;2;217;119;87m" in stream.getvalue()  # orange #D97757


def test_no_escape_codes_when_not_a_tty_or_no_color(monkeypatch):
    monkeypatch.setattr(shutil, "get_terminal_size", lambda *a, **k: shutil.os.terminal_size((200, 50)))
    plain = FakeStream(tty=False)
    brand.print_banner(plain, "0.1.0")
    assert "\x1b" not in plain.getvalue()
    monkeypatch.setenv("NO_COLOR", "1")
    no_color = FakeStream(tty=True)
    brand.print_banner(no_color, "0.1.0")
    assert "\x1b" not in no_color.getvalue() and "█" in no_color.getvalue()


def test_print_banner_never_raises():
    class Broken:
        def isatty(self):
            raise OSError("closed")

        def write(self, text):
            raise OSError("closed")
    brand.print_banner(Broken(), "0.1.0")


def test_svg_colours():
    dark, light = brand.svg("dark", True), brand.svg("light", False)
    assert "#D97757" in dark and "#F0F2F5" in dark and "#2A3140" in dark
    assert "#1F2328" in light and "#E4E1DA" in light and "#0D1117" not in light
    assert "gradient" not in dark and "gradient" not in light


def test_svgs_are_one_crisp_path_per_colour():
    for text, paths in ((brand.svg("dark", False), 3), (brand.svg("light", False), 3), (brand.icon_svg(), 1)):
        assert 'shape-rendering="crispEdges"' in text
        assert text.count("<path") == paths
    assert brand.svg("dark", False).count("<rect") == 0
    assert brand.svg("dark", True).count("<rect") == 1  # only the background
    assert brand.icon_svg().count("<rect") == 1  # only the rounded square


def test_orange_over_shadow_is_an_upper_half_block_with_background():
    # Orange letter cell over a shadow cell: foreground orange, background shadow, character ▀.
    joined = "".join(brand.banner_lines(True))
    assert "\x1b[38;2;217;119;87m\x1b[48;2;42;49;64m▀" in joined


def test_icon_is_an_orange_backslash_on_dark():
    icon = brand.icon_svg()
    assert icon.startswith("<svg") and "#0D1117" in icon and "#D97757" in icon and "gradient" not in icon
