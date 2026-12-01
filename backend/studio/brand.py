"""The MyLaTeX pixel logo: one bitmap font feeding the terminal banner, the favicon and the README images.

Each 5x9 bitmap pixel is drawn bold as a 3x3 block of cells at 2-cell spacing, so a glyph is 11 cells wide and 19 tall.
The shadow is the letters shifted by (2, 2) cells; it only shows where no letter is.
"""
import os
import shutil
from typing import Literal

ORANGE = "#D97757"
WHITE = "#F0F2F5"
INK = "#1F2328"
SHADOW_DARK = "#2A3140"
SHADOW_LIGHT = "#E4E1DA"
ICON_BG = "#0D1117"
LIGHT_BG = "#FFFFFF"

# (rows top to bottom, top pixel row, gap after the glyph in cells). Indices: 0 backslash, 1 M, 2 y, 3 L, 4 a, 5 T, 6 e, 7 X.
_GLYPHS = [
    (["10000", "10000", "01000", "00100", "00010", "00001", "00001"], 0, 5),
    (["10001", "11011", "10101", "10101", "10001", "10001", "10001"], 0, 3),
    (["10001", "10001", "10001", "01111", "00001", "10001", "01110"], 2, 3),
    (["10000"] * 6 + ["11111"], 0, 3),
    (["01110", "00001", "01111", "10001", "01111"], 2, 3),
    (["11111"] + ["00100"] * 6, 0, 3),
    (["01110", "10001", "11111", "10000", "01110"], 2, 3),
    (["10001", "10001", "01010", "00100", "01010", "10001", "10001"], 0, 0),
]
_ORANGE_GLYPHS = {0, 1, 2}  # the backslash and "My"
_GLYPH_W = 11
_GLYPH_H = 19
_SHADOW = 2
_HEIGHT = _GLYPH_H + _SHADOW
_BLOCKS = {(False, False): " ", (True, False): "▀", (False, True): "▄", (True, True): "█"}


def banner_width() -> int:
    return sum(_GLYPH_W + gap for _, _, gap in _GLYPHS) + _SHADOW


def bold_grid() -> list[list[int]]:
    """Rows of cells: -1 empty, else the glyph index. Includes the blank rows and columns the shadow needs."""
    grid = [[-1] * banner_width() for _ in range(_HEIGHT)]
    x = 0
    for index, (rows, top, gap) in enumerate(_GLYPHS):
        for r, bits in enumerate(rows):
            for c, bit in enumerate(bits):
                if bit != "1":
                    continue
                for dr in range(3):
                    for dc in range(3):
                        row = (top + r) * 2 + dr
                        if row < _GLYPH_H:
                            grid[row][x + c * 2 + dc] = index
        x += _GLYPH_W + gap
    return grid


def _cell_kinds(grid: list[list[int]]) -> list[list[int | str | None]]:
    """Per cell: the glyph index, "shadow" or None."""
    kinds: list[list[int | str | None]] = []
    for r, row in enumerate(grid):
        out: list[int | str | None] = []
        for c, cell in enumerate(row):
            if cell >= 0:
                out.append(cell)
            elif r >= _SHADOW and c >= _SHADOW and grid[r - _SHADOW][c - _SHADOW] >= 0:
                out.append("shadow")
            else:
                out.append(None)
        kinds.append(out)
    return kinds


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    return int(hex_colour[1:3], 16), int(hex_colour[3:5], 16), int(hex_colour[5:7], 16)


def _terminal_colour(kind: int | str | None) -> str | None:
    if kind is None:
        return None
    if kind == "shadow":
        return SHADOW_DARK
    return ORANGE if kind in _ORANGE_GLYPHS else WHITE


def banner_lines(color: bool) -> list[str]:
    """The banner as text lines, two grid rows per line. Without colour the shadow is left out."""
    kinds = _cell_kinds(bold_grid())
    width = banner_width()
    lines = []
    for top in range(0, _HEIGHT, 2):
        upper = kinds[top]
        lower = kinds[top + 1] if top + 1 < _HEIGHT else [None] * width
        text = ""
        for c in range(width):
            if not color:
                text += _BLOCKS[(isinstance(upper[c], int), isinstance(lower[c], int))]
                continue
            up, low = _terminal_colour(upper[c]), _terminal_colour(lower[c])
            if up is None and low is None:
                text += " "
            elif up == low:
                text += "\x1b[38;2;%d;%d;%dm█" % _rgb(up)
            elif low is None:
                text += "\x1b[38;2;%d;%d;%dm▀" % _rgb(up)
            elif up is None:
                text += "\x1b[38;2;%d;%d;%dm▄" % _rgb(low)
            else:  # different colours: the upper half is the foreground, the lower half the background
                text += "\x1b[38;2;%d;%d;%dm\x1b[48;2;%d;%d;%dm▀" % (_rgb(up) + _rgb(low))
            text += "\x1b[0m"
        lines.append(text)
    return lines


def _enable_virtual_terminal(stream) -> bool:
    """Turn on ANSI colours for a Windows console. True when colours can be used."""
    if os.name != "nt":
        return True
    try:
        import msvcrt
        handle = msvcrt.get_osfhandle(stream.fileno())
    except (OSError, ValueError, AttributeError):
        return True  # not a real console handle (a wrapper or a test stream): nothing to switch on
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        return False


def print_banner(stream, version: str) -> None:
    """The full banner on a wide terminal, else one line `MyLaTeX <version>`. Never raises."""
    title = f"MyLaTeX {version}"
    try:
        tty = bool(stream.isatty())
        if not tty or shutil.get_terminal_size().columns < banner_width():
            stream.write(title + "\n")
            return
        color = "NO_COLOR" not in os.environ
        if color and not _enable_virtual_terminal(stream):
            stream.write(title + "\n")
            return
        stream.write("\n".join(banner_lines(color)) + "\n" + f"{version}".rjust(banner_width()) + "\n")
        stream.flush()
    except Exception:
        try:
            stream.write(title + "\n")
        except Exception:
            pass


def _runs(grid: list[list[int | str | None]], keep) -> list[tuple[int, int, int, int | str | None]]:
    """Horizontal runs (row, start, length, kind) of equal cells for which keep(kind) is true."""
    runs = []
    for r, row in enumerate(grid):
        c = 0
        while c < len(row):
            if keep(row[c]):
                start = c
                while c + 1 < len(row) and row[c + 1] == row[start]:
                    c += 1
                runs.append((r, start, c - start + 1, row[start]))
            c += 1
    return runs


def _subpath(x: float, y: float, w: float, h: float) -> str:
    return f"M{x:g} {y:g}h{w:g}v{h:g}h{-w:g}z"


def svg(theme: Literal["dark", "light"], with_background: bool) -> str:
    cell, pad = 8, 24
    kinds = _cell_kinds(bold_grid())
    shadow = SHADOW_DARK if theme == "dark" else SHADOW_LIGHT
    latex = WHITE if theme == "dark" else INK
    width, height = banner_width() * cell + 2 * pad, _HEIGHT * cell + 2 * pad
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
             'shape-rendering="crispEdges" role="img" aria-label="MyLaTeX">']
    if with_background:
        parts.append(f'<rect width="{width}" height="{height}" fill="{ICON_BG if theme == "dark" else LIGHT_BG}"/>')

    def colour_of(kind):
        return shadow if kind == "shadow" else ORANGE if kind in _ORANGE_GLYPHS else latex

    # One path per colour (not one rect per run): same-colour runs union, so no seams show when the SVG is scaled.
    paths: dict[str, list[str]] = {}
    for r, c, n, k in _runs(kinds, lambda k: k is not None):
        paths.setdefault(colour_of(k), []).append(_subpath(pad + c * cell, pad + r * cell, n * cell, cell))
    for colour in (shadow, ORANGE, latex):  # shadow first, so letters paint over it
        if colour in paths:
            parts.append(f'<path fill="{colour}" d="{"".join(paths[colour])}"/>')
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def icon_svg() -> str:
    """The backslash alone, orange on a dark rounded square (the favicon)."""
    grid = [[0 if cell == 0 else -1 for cell in row[:_GLYPH_W]] for row in bold_grid()[:15]]
    cell, size = 3, 64
    x0, y0 = (size - _GLYPH_W * cell) / 2, (size - 15 * cell) / 2
    d = "".join(_subpath(x0 + c * cell, y0 + r * cell, n * cell, cell) for r, c, n, _ in _runs(grid, lambda k: k == 0))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" shape-rendering="crispEdges">'
            f'<rect width="{size}" height="{size}" rx="12" fill="{ICON_BG}"/><path fill="{ORANGE}" d="{d}"/></svg>\n')
