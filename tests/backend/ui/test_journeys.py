"""The user journeys J1 to J10 (J1 to J5 are the design spec's appendix A.6), in a real Edge against a real backend and MiKTeX.

Builds go to the app-data build folder (<data>\\builds), never into the project. J3 installs a real package into
this laptop's MiKTeX, so it runs only with --run-miktex-install (and the user's approval of that run).
"""
import re
import shutil
import subprocess
import time
import zlib
from contextlib import closing
from pathlib import Path

import pytest
from playwright.sync_api import expect

from ui.conftest import (choose_zip, editor_text, import_until_unpacking, make_zip, pick_folder, snapshot,
                         wait_until_empty)

pytestmark = pytest.mark.tex

BUILD_MS = 180_000  # a cold MiKTeX build under a loaded machine
INSTALL_MS = 600_000  # MiKTeX downloads and installs the package, then the build reruns

ARTICLE = "\\documentclass{article}\n\\begin{document}\n{body}\n\\end{document}\n"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _open(page, folder: Path) -> None:
    """Open folder answers the folder dialog with `folder`; the editor shows its files."""
    pick_folder(page, folder)
    page.get_by_role("button", name="Open folder").first.click()
    expect(page.get_by_role("tree")).to_be_visible()


def _status(page):
    return page.get_by_role("contentinfo", name="Status")


def _canvas(page):
    return page.locator("[aria-label='PDF pages'] canvas").first


def _compile(page, expect_text: str, timeout: int = BUILD_MS) -> None:
    """Ctrl+Enter (bound on the window), then wait until the status bar says expect_text."""
    page.keyboard.press("Control+Enter")
    expect(_status(page)).to_contain_text(expect_text, timeout=timeout)


def _problems(page):
    """The Problems list. A build starting switches the bottom panel to the Build log, and only a failure switches
    it back, so the tab is chosen here."""
    page.get_by_role("tablist", name="Bottom panel").get_by_role("tab", name="Problems").click()
    return page.get_by_role("list", name="Problems")


# ---------------------------------------------------------------- J1

UNIVERSITY_CLS = ("\\NeedsTeXFormat{LaTeX2e}\n\\ProvidesClass{university}[2026/12/12 A university report]\n"
                  "\\LoadClass{article}\n")
REPORT = ("\\documentclass{university}\n\\begin{document}\n\\section{Results}\n"
          "The report builds with its own class.\n\\end{document}\n")


def test_j1_open_and_build(studio, edge_factory, tmp_path):
    project = tmp_path / "Engineering_Report"
    _write(project / "report.tex", REPORT)
    _write(project / "university.cls", UNIVERSITY_CLS)
    before = snapshot(project)
    page = edge_factory(studio.url).page

    _open(page, project)
    expect(page.get_by_role("tree").get_by_text("report.tex", exact=True)).to_be_visible()
    expect(page.get_by_role("dialog")).to_have_count(0)  # no trust question, no main-file question

    _compile(page, "Built at")
    expect(_canvas(page)).to_be_visible()
    built = list((studio.data / "builds").rglob("report.pdf"))
    assert len(built) == 1, built
    assert built[0].read_bytes().startswith(b"%PDF")
    assert snapshot(project) == before


# ---------------------------------------------------------------- J2

MAIN_WITH_CHAPTER = ARTICLE.replace("{body}", "\\input{chapters/one}")
CHAPTER_LINES = [f"Line {n} of the first chapter." for n in range(1, 21)]
CHAPTER_GOOD = "\n".join(CHAPTER_LINES) + "\n"
CHAPTER_BAD = "\n".join([*CHAPTER_LINES[:13], "\\foo", *CHAPTER_LINES[14:]]) + "\n"  # \foo on line 14

# Each animation frame while the status bar says Building: was the PDF canvas there and visible?
_WATCH_PDF = """() => {
  const seen = window.__pdfWhileBuilding = { frames: 0, missing: 0 };
  const tick = () => {
    const status = document.querySelector("footer[aria-label='Status']")?.innerText ?? "";
    if (status.includes("Building")) {
      seen.frames++;
      const c = document.querySelector("[aria-label='PDF pages'] canvas");
      if (!c || !c.checkVisibility({ visibilityProperty: true })) seen.missing++;
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}"""


def test_j2_fix_an_error(studio, edge_factory, tmp_path):
    project = tmp_path / "paper"
    _write(project / "main.tex", MAIN_WITH_CHAPTER)
    _write(project / "chapters" / "one.tex", CHAPTER_GOOD)
    page = edge_factory(studio.url).page
    _open(page, project)

    _compile(page, "Built at")  # the first good build: its PDF must stay in view
    expect(_canvas(page)).to_be_visible()

    _write(project / "chapters" / "one.tex", CHAPTER_BAD)
    page.evaluate(_WATCH_PDF)
    _compile(page, "Failed at")
    watched = page.evaluate("() => window.__pdfWhileBuilding")
    assert watched["frames"] > 0, "the status bar never showed the build running"
    assert watched["missing"] == 0, f"the PDF canvas was gone in {watched['missing']} of {watched['frames']} frames"
    expect(_canvas(page)).to_be_visible()

    group = _problems(page).locator(":scope > li").filter(has=page.get_by_text("chapters/one.tex", exact=True))
    row = group.get_by_role("button", name=re.compile(r"\b14\b.*Undefined control sequence"))
    expect(row).to_have_count(1)
    row.click()
    expect(page.get_by_role("tab", name=re.compile(r"one\.tex"), selected=True)).to_be_visible()
    expect(_status(page)).to_contain_text(re.compile(r"Ln 14, Col \d+"))
    line_14 = page.locator(".cm-content .cm-line").nth(13)
    expect(line_14).to_have_text("\\foo")

    page.keyboard.press("Home")
    page.keyboard.press("Shift+End")
    page.keyboard.type("fixed line")  # lowercase and a space: nothing for the editor to pair or indent
    expect(line_14).to_have_text("fixed line")
    page.keyboard.press("Control+s")
    fixed = CHAPTER_BAD.replace("\\foo", "fixed line")
    expect(page.get_by_role("tab", name=re.compile(r"one\.tex"), selected=True)).not_to_contain_text("unsaved")
    assert (project / "chapters" / "one.tex").read_text(encoding="utf-8") == fixed

    _compile(page, "Built at")
    _problems(page)
    expect(page.get_by_role("button", name=re.compile(r"^Errors 0$"))).to_be_visible()
    expect(_canvas(page)).to_be_visible()


# ---------------------------------------------------------------- J3

# Small packages that need nothing outside the LaTeX core; the first one this MiKTeX lacks is installed.
J3_CANDIDATES = ("cancel.sty", "dashrule.sty", "lineno.sty")


def _find(name: str) -> str:
    """Where kpsewhich finds name with MiKTeX's installer off; "" if nowhere."""
    kpsewhich = shutil.which("kpsewhich")
    if kpsewhich is None:
        pytest.skip("kpsewhich is not on PATH")
    return subprocess.run([kpsewhich, "--miktex-disable-installer", name], capture_output=True, text=True,
                          timeout=60, check=False).stdout.strip()


def _not_installed(candidates) -> str:
    """The first candidate kpsewhich can't find; skips, naming them, if all are installed."""
    for name in candidates:
        if not _find(name):
            return name
    pytest.skip(f"all of {', '.join(candidates)} are installed already")


@pytest.mark.miktex_install
def test_j3_install_a_missing_package(studio, edge_factory, tmp_path):
    sty = _not_installed(J3_CANDIDATES)
    project = tmp_path / "needs-a-package"
    _write(project / "main.tex", ARTICLE.replace("{body}", "Hello.").replace(
        "\\begin{document}", f"\\usepackage{{{sty[:-4]}}}\n\\begin{{document}}"))
    page = edge_factory(studio.url).page
    browser_dialogs: list[str] = []
    page.on("dialog", lambda d: (browser_dialogs.append(d.message), d.dismiss()))
    _open(page, project)

    _compile(page, "Failed at")
    row = _problems(page).get_by_role("listitem").filter(has_text=sty).filter(
        has=page.get_by_role("button", name="Install", exact=True)).last
    row.get_by_role("button", name="Install", exact=True).click()
    dialog = page.get_by_role("dialog", name=f"Install the package that provides {sty}?")
    expect(dialog).to_be_visible()
    expect(page.get_by_role("dialog")).to_have_count(1)  # the app's own question, and nothing else
    dialog.get_by_role("button", name="Install", exact=True).click()

    # The install runs inside the request; a MiKTeX window waiting for an answer would hold it past this wait.
    expect(_status(page)).to_contain_text("Built at", timeout=INSTALL_MS)
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(_canvas(page)).to_be_visible()
    assert browser_dialogs == []
    assert _find(sty), f"{sty} is still not found after the install"


# ---------------------------------------------------------------- J4

J4_MINE = ARTICLE.replace("{body}", "hello")
J4_THEIRS = ARTICLE.replace("{body}", "Written by another program.")


def test_j4_external_edit_while_unsaved(studio, edge_factory, tmp_path):
    project = tmp_path / "letter"
    _write(project / "main.tex", J4_MINE)
    page = edge_factory(studio.url).page
    _open(page, project)
    page.get_by_role("tree").get_by_text("main.tex", exact=True).click()
    tab = page.get_by_role("tab", name=re.compile(r"main\.tex"), selected=True)
    expect(tab).to_be_visible()

    page.locator(".cm-line", has_text="hello").click()
    page.keyboard.press("End")
    page.keyboard.type(" mine")  # lowercase and a space only
    typed = J4_MINE.replace("hello", "hello mine")
    expect(page.locator(".cm-content .cm-line", has_text="hello mine")).to_have_count(1)
    assert editor_text(page) == typed
    expect(tab).to_contain_text("unsaved")

    before = snapshot(project)
    _write(project / "main.tex", J4_THEIRS)
    expect(tab).to_contain_text("changed outside the app")
    assert editor_text(page) == typed  # an unsaved tab keeps its text

    page.keyboard.press("Control+s")  # meets the change on disk: the choice comes first
    conflict = page.get_by_role("region", name="main.tex changed outside the app")
    expect(conflict).to_be_visible()
    for choice in ("Keep mine", "Take the file", "Save mine as a copy…"):
        expect(conflict.get_by_role("button", name=choice, exact=True)).to_be_visible()
    assert (project / "main.tex").read_text(encoding="utf-8") == J4_THEIRS

    conflict.get_by_role("button", name="Save mine as a copy…", exact=True).click()
    dialog = page.get_by_role("dialog", name="Save mine as a copy")
    expect(dialog.get_by_role("textbox", name="Name")).to_have_value("main (draft).tex")
    dialog.get_by_role("button", name="Save copy", exact=True).click()
    expect(dialog).to_have_count(0)
    expect(conflict).to_have_count(0)
    expect(page.locator(".cm-content")).to_contain_text("Written by another program.")

    after = snapshot(project)
    copy = project / "main (draft).tex"
    assert copy.read_text(encoding="utf-8") == typed
    assert (project / "main.tex").read_text(encoding="utf-8") == J4_THEIRS
    assert set(after) == set(before) | {"main (draft).tex"}, sorted(after)
    assert editor_text(page) == J4_THEIRS


# ---------------------------------------------------------------- J5

def test_j5_downloaded_project(studio, edge_factory, tmp_path):
    project = tmp_path / "downloaded"
    _write(project / "main.tex", ARTICLE.replace("{body}", "From somewhere else."))
    _write(project / "latexmkrc", "$pdflatex = 'echo';\n")  # run, it would leave no PDF
    page = edge_factory(studio.url).page
    _open(page, project)
    expect(page.get_by_role("button", name="Restricted", exact=True)).to_be_visible()
    banner = page.get_by_text("Restricted project: its latexmkrc isn't run and shell escape is off.")
    expect(banner).to_be_visible()

    _compile(page, "Built at")
    expect(_canvas(page)).to_be_visible()
    assert len(list((studio.data / "builds").rglob("main.pdf"))) == 1

    problems = _problems(page)
    page.get_by_role("button", name=re.compile(r"^Info \d+$")).click()  # info problems are hidden until asked for
    row = problems.get_by_role("listitem").filter(
        has_text="latexmkrc was not run: the project is Restricted. Trust it to use it.").last
    expect(row).to_be_visible()
    trust = page.get_by_role("dialog", name="Trust this project?")
    row.get_by_role("button", name="Review and trust…", exact=True).click()
    expect(trust).to_be_visible()
    expect(trust.get_by_role("radio", name=re.compile(r"^Restricted"))).to_be_checked()
    page.keyboard.press("Escape")
    expect(trust).to_have_count(0)

    editor = page.get_by_role("region", name="Editor")
    editor.get_by_role("button", name="Review and trust…", exact=True).click()  # the banner's offer
    expect(trust).to_be_visible()


# ---------------------------------------------------------------- J6

# Two pages without page numbers. Each marker word is unique; the drags below must not reach the Distant lines.
J6_BODY = ("\\pagestyle{empty}\nSelectable words in the PDF.\n\n\\vspace{2cm}\nUpper line Alpha before the gap.\n\n"
           "\\vspace{3cm}\nLower line Bravo after the gap.\n\n\\vspace{2cm}\nDistant Charlie text.\n\n"
           "\\vspace*{\\fill}\nClosing Delta of page one.\n\\newpage\nOpening Echo of page two.\n\n"
           "\\vspace*{\\fill}\nDistant Foxtrot text.\n")

# The box of `word` in the first text layer holding it, in viewport pixels; null if no layer holds it.
_WORD_BOX = """(word) => {
    for (const layer of document.querySelectorAll("[aria-label='PDF pages'] .textLayer")) {
        const walker = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT);
        for (let node = walker.nextNode(); node; node = walker.nextNode()) {
            const at = node.data.indexOf(word);
            if (at < 0) continue;
            const range = document.createRange();
            range.setStart(node, at);
            range.setEnd(node, at + word.length);
            const r = range.getBoundingClientRect();
            return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, y: r.top + r.height / 2 };
        }
    }
    return null;
}"""


def _word_box(page, word: str) -> dict:
    box = page.evaluate(_WORD_BOX, word)
    assert box, f"{word!r} is not in a text layer"
    return box


def _clipboard(page) -> str:
    page.keyboard.press("Control+c")
    return page.evaluate("() => navigator.clipboard.readText()")


def _copy_word(page, word: str) -> str:
    """Double-click `word` in the PDF's text layer, copy it, and return the clipboard text."""
    box = _word_box(page, word)
    page.mouse.dblclick((box["left"] + box["right"]) / 2, box["y"])
    # Windows may add the space after the word to a double-click selection, and CRLF line ends.
    return _clipboard(page).strip()


def _drag_copy(page, start: tuple[float, float], *path: tuple[float, float]) -> str:
    """Press at start, drag through each point of path in small steps, release; copy and return the clipboard
    text."""
    page.evaluate("() => document.getSelection().removeAllRanges()")
    page.mouse.move(*start)
    page.mouse.down()
    for point in path:
        page.mouse.move(*point, steps=15)
    page.mouse.up()
    return _clipboard(page)


def test_j6_select_and_copy_pdf_text(studio, edge_factory, tmp_path):
    project = tmp_path / "words"
    _write(project / "main.tex", ARTICLE.replace("{body}", J6_BODY))
    page = edge_factory(studio.url).page
    _open(page, project)
    _compile(page, "Built at")
    expect(page.locator("[aria-label='PDF pages'] .textLayer").first).to_be_attached(timeout=30_000)
    assert _copy_word(page, "Selectable") == "Selectable"

    # Across two lines with empty space between them, on one page.
    alpha, bravo = _word_box(page, "Alpha"), _word_box(page, "Bravo")
    text = _drag_copy(page, (alpha["left"] + 1, alpha["y"]), (bravo["right"] - 1, bravo["y"]))
    assert "Alpha" in text and "Bravo" in text, text
    assert "Selectable" not in text and "Charlie" not in text, text

    # Along Alpha, then down into the empty space between those lines and released there: the selection keeps
    # Alpha and does not jump to the page's start or end.
    gap_y = (alpha["bottom"] + bravo["top"]) / 2
    text = _drag_copy(page, (alpha["left"] + 1, alpha["y"]), (alpha["right"] - 1, alpha["y"]),
                      (alpha["right"] + 40, gap_y))
    assert "Alpha" in text, text
    assert "Selectable" not in text and "Charlie" not in text and "Delta" not in text, text

    # Across the page boundary: scroll so the end of page 1 and the start of page 2 are both in view.
    page.evaluate("""() => {
        const pane = document.querySelector("[aria-label='PDF pages']");
        const two = pane.querySelector("[data-page='2']");
        pane.scrollTop = two.offsetTop - pane.clientHeight / 2;
    }""")
    expect(page.locator("[aria-label='PDF pages'] [data-page='2'] .textLayer")).to_be_attached(timeout=30_000)
    expect(page.locator("[aria-label='PDF pages'] [data-page='2'] .textLayer")).to_contain_text("Echo")
    delta, echo = _word_box(page, "Delta"), _word_box(page, "Echo")
    text = _drag_copy(page, (delta["left"] + 1, delta["y"]), (echo["right"] - 1, echo["y"]))
    assert "Delta" in text and "Echo" in text, text
    assert "Charlie" not in text and "Foxtrot" not in text, text

    # Released in the grey gap between the pages.
    sheet_one = page.locator("[aria-label='PDF pages'] [data-page='1']").bounding_box()
    text = _drag_copy(page, (delta["left"] + 1, delta["y"]), (delta["right"] - 1, delta["y"]),
                      (delta["right"], sheet_one["y"] + sheet_one["height"] + 6))
    assert "Delta" in text, text
    assert "Charlie" not in text and "Foxtrot" not in text, text

    page.evaluate("() => { document.querySelector(\"[aria-label='PDF pages']\").scrollTop = 0; }")
    page.get_by_role("button", name="Switch to dark theme").click()
    expect(page.get_by_role("button", name="Switch to light theme")).to_be_visible()
    sheet = page.locator("[aria-label='PDF pages'] [data-page='1']")
    expect(sheet).to_have_css("background-color", "rgb(255, 255, 255)")
    assert _copy_word(page, "words") == "words"


# ---------------------------------------------------------------- J7

# Page one: a heading, a paragraph, a chapter file, a phrase broken by \\ across two lines, a file outside the
# project. Page two: one line. No page numbers, so every glyph on a page comes from a file named below.
J7_MAIN = ("\\documentclass{article}\n\\pagestyle{empty}\n\\begin{document}\n\\section{Main heading}\n"
           "Intro text of the main file.\n\n\\input{chapters/one}\n\n"
           "\\noindent Night watch: kestrel\\\\lantern glows.\n\n\\input{../outside}\n\\newpage\n"
           "Tango second page.\n\\end{document}\n")
J7_CHAPTER = "Chapter start Xray.\n\nChapter anchor Zulu.\n"  # Zulu is on line 3
J7_OUTSIDE = "Outside paragraph Whiskey.\n"
J7_INTRO_LINE = 5  # main.tex
J7_TANGO_LINE = 13


def _ctrl_click(page, x: float, y: float) -> None:
    page.mouse.move(x, y)
    page.keyboard.down("Control")
    page.mouse.down()
    page.mouse.up()
    page.keyboard.up("Control")


def _shot(page, shots: Path, name: str) -> None:
    shots.mkdir(exist_ok=True)
    page.screenshot(path=str(shots / f"{name}.png"))


def _tab(page, name: str):
    return page.get_by_role("tab", name=re.compile(rf"^{re.escape(name)}\b"))


# Records when a .syncBox is first added and last removed (ms), its page and its last drawn place (viewport pixels).
_WATCH_BOX = """() => {
    const seen = window.__syncBox = { page: null, added: null, removed: null, rect: null };
    const pane = document.querySelector("[aria-label='PDF pages']");
    new MutationObserver((records) => {
        for (const r of records) {
            for (const n of r.addedNodes) {
                if (!(n instanceof Element) || !n.matches(".syncBox")) continue;
                if (seen.added === null) seen.added = performance.now();  // a redraw re-adds it: the first counts
                seen.page = n.parentElement.dataset.page;
                requestAnimationFrame(() => {
                    const b = n.getBoundingClientRect();
                    seen.rect = { x: b.x, y: b.y, width: b.width, height: b.height };
                });
            }
            for (const n of r.removedNodes) {
                if (n instanceof Element && n.matches(".syncBox")) seen.removed = performance.now();  // the last removal counts
            }
        }
    }).observe(pane, { childList: true, subtree: true });
}"""


def _j7_jumps(page, shots: Path, theme: str) -> None:
    """Every jump and the search, with a screenshot of each colour; run once per theme."""
    # Ctrl+click on a word of chapters/one.tex: that tab, the cursor on the word's line, a flash that goes.
    zulu = _word_box(page, "Zulu")
    _ctrl_click(page, (zulu["left"] + zulu["right"]) / 2, zulu["y"])
    flash = page.locator(".cm-line.cm-flashLine")
    expect(flash).to_have_count(1)
    expect(flash).to_have_text("Chapter anchor Zulu.")  # the cheap checks first: the flash lasts 1 s
    expect(_tab(page, "one.tex")).to_have_attribute("aria-selected", "true")
    expect(_status(page)).to_contain_text(re.compile(r"Ln 3, Col \d+"))
    _shot(page, shots, f"{theme}-source-line-flash")  # last, and fine if the flash has gone by now
    expect(flash).to_have_count(0, timeout=3_000)

    # The cursor on a line of main.tex, Ctrl+Alt+J: a box on that line's page, gone after about 2 s. The page
    # itself times the box (when it was added and removed) and records where it was, so nothing here is slow.
    for line_text, sheet, word in (("Intro text of the main file.", 1, "Intro"), ("Tango second page.", 2, "Tango")):
        _tab(page, "main.tex").click()
        page.locator(".cm-content .cm-line", has_text=line_text).click()
        page.evaluate(_WATCH_BOX)
        page.keyboard.press("Control+Alt+J")
        sync_box = page.locator(f"[aria-label='PDF pages'] [data-page='{sheet}'] .syncBox")
        expect(sync_box).to_have_count(1)
        if sheet == 1:
            _shot(page, shots, f"{theme}-pdf-box")
        expect(page.locator(".syncBox")).to_have_count(0, timeout=5_000)
        seen = page.evaluate("() => window.__syncBox")
        assert seen["page"] == str(sheet), seen
        assert 1.0 <= (seen["removed"] - seen["added"]) / 1000 <= 4.0, seen
        word_box, drawn = _word_box(page, word), seen["rect"]
        assert drawn["y"] - 2 <= word_box["y"] <= drawn["y"] + drawn["height"] + 2, (word_box, drawn)
        assert drawn["x"] - 2 <= word_box["left"] <= drawn["x"] + drawn["width"] + 2, (word_box, drawn)

    # Ctrl+click on text that comes from a file outside the project: the notice, and no tab opens.
    page.evaluate("() => { document.querySelector(\"[aria-label='PDF pages']\").scrollTop = 0; }")
    tabs_before = page.get_by_role("tab").count()
    whiskey = _word_box(page, "Whiskey")
    _ctrl_click(page, (whiskey["left"] + whiskey["right"]) / 2, whiskey["y"])
    expect(page.get_by_text("This part of the PDF comes from outside.tex, outside the project.")).to_be_visible()
    assert page.get_by_role("tab").count() == tabs_before

    # Search a phrase that a line break splits; the plain copy of a word still works with the field open.
    page.locator("[aria-label='PDF pages']").click(position={"x": 5, "y": 5})
    page.keyboard.press("Control+f")
    field = page.get_by_role("textbox", name="Search the PDF")
    expect(field).to_be_focused()
    field.fill("kestrel lantern")
    count = page.get_by_role("search").get_by_role("status")
    expect(count).to_have_text("1 of 1")
    assert page.evaluate("() => CSS.highlights.get('pdf-search-current').size") == 1
    _shot(page, shots, f"{theme}-search-highlight")
    assert _copy_word(page, "Intro") == "Intro"
    field.focus()
    page.keyboard.press("Escape")
    expect(field).to_have_count(0)
    assert page.evaluate("() => CSS.highlights.get('pdf-search-current')?.size ?? 0") == 0


def test_j7_jump_between_source_and_pdf(studio, edge_factory, tmp_path):
    project = tmp_path / "book"
    _write(project / "main.tex", J7_MAIN)
    _write(project / "chapters" / "one.tex", J7_CHAPTER)
    _write(tmp_path / "outside.tex", J7_OUTSIDE)
    before = snapshot(project)
    page = edge_factory(studio.url).page
    _open(page, project)
    page.get_by_role("tree").get_by_text("main.tex", exact=True).click()
    expect(_tab(page, "main.tex")).to_be_visible()
    _compile(page, "Built at")
    expect(page.locator("[aria-label='PDF pages'] .textLayer").first).to_be_attached(timeout=30_000)
    expect(page.locator("[aria-label='PDF pages'] [data-page='1'] .textLayer")).to_contain_text("Zulu")

    shots = tmp_path / "shots"
    _j7_jumps(page, shots, "light")
    page.get_by_role("button", name="Switch to dark theme").click()
    expect(page.get_by_role("button", name="Switch to light theme")).to_be_visible()
    page.locator(".cm-content .cm-line", has_text="Intro text").click()  # back on main.tex's first lines
    _j7_jumps(page, shots, "dark")
    assert snapshot(project) == before


# ---------------------------------------------------------------- J8

# Two documents share a chapter; thesis.tex needs XeLaTeX or LuaLaTeX, and its Automatic profile starts on pdfLaTeX.
J8_THESIS = ("\\documentclass{article}\n\\usepackage{fontspec}\n\\begin{document}\nThesis title page.\n\n"
             "\\input{chapters/shared}\n\\end{document}\n")
J8_SLIDES = "\\documentclass{article}\n\\begin{document}\nSlides title.\n\n\\input{chapters/shared}\n\\end{document}\n"
J8_SHARED = "A chapter both documents use.\n"
J8_EXPLANATION = "This document uses system fonts, which pdfLaTeX cannot load. Build it with XeLaTeX or LuaLaTeX."


def _main_menu(page):
    """Opens the Main file › Profile menu and returns it."""
    page.locator("[aria-haspopup=menu][aria-label^='Main file and profile: ']").click()
    menu = page.get_by_role("menu")
    expect(menu).to_be_visible()
    return menu


def test_j8_main_files_profiles_and_errors(studio, edge_factory, tmp_path):
    project = tmp_path / "thesis"
    _write(project / "thesis.tex", J8_THESIS)
    _write(project / "slides.tex", J8_SLIDES)
    _write(project / "chapters" / "shared.tex", J8_SHARED)
    _write(project / "notes.txt", "Ideas for later.\n")
    before = snapshot(project)
    page = edge_factory(studio.url).page

    # Two documents: opening asks which is the main file.
    pick_folder(page, project)
    page.get_by_role("button", name="Open folder").first.click()
    which = page.get_by_role("dialog", name="Which file is the main file?")
    which.get_by_role("radio", name=re.compile(r"^thesis\.tex")).check()
    which.get_by_role("button", name="Open project", exact=True).click()
    expect(page.get_by_role("tree")).to_be_visible()
    expect(page.locator("[aria-label^='Main file and profile: thesis.tex › ']")).to_be_visible()

    # pdfLaTeX can't load fontspec: the problem says why and offers the engines that can.
    _compile(page, "Failed at")
    row = _problems(page).get_by_role("listitem").filter(has_text="fontspec").filter(
        has=page.get_by_role("button", name="Use XeLaTeX", exact=True)).last
    expect(row).to_contain_text(J8_EXPLANATION)
    expect(row.get_by_role("button", name="Use LuaLaTeX", exact=True)).to_be_visible()
    row.get_by_role("button", name="Use XeLaTeX", exact=True).click()
    expect(page.get_by_text("profile now uses XeLaTeX.")).to_be_visible()
    expect(page.get_by_role("button", name="Undo", exact=True)).to_be_visible()
    expect(_status(page)).to_contain_text("Built at", timeout=BUILD_MS)
    expect(_canvas(page)).to_be_visible()
    assert len(list((studio.data / "builds").rglob("thesis.pdf"))) == 1

    # slides.tex from Other documents found: it becomes a main file and is selected, with no PDF of its own yet.
    menu = _main_menu(page)
    expect(menu.get_by_text("Other documents found", exact=True)).to_be_visible()
    menu.get_by_role("menuitem", name="slides.tex", exact=True).click()
    expect(page.locator("[aria-label^='Main file and profile: slides.tex › ']")).to_be_visible()
    empty = page.get_by_text("Compile slides.tex to see it.")
    expect(empty).to_be_visible()
    page.keyboard.press("Control+Enter")
    expect(empty).to_have_count(0, timeout=BUILD_MS)
    expect(_canvas(page)).to_be_visible(timeout=BUILD_MS)
    expect(_status(page)).to_contain_text("Built at")
    assert len(list((studio.data / "builds").rglob("slides.pdf"))) == 1

    # Back to thesis.tex: one preview per project, so slides' build took thesis' PDF away.
    _main_menu(page).get_by_role("menuitem", name="thesis.tex", exact=True).click()
    expect(page.locator("[aria-label^='Main file and profile: thesis.tex › ']")).to_be_visible()
    expect(page.get_by_text("Compile thesis.tex to see it.")).to_be_visible()

    # notes.txt is used by neither document; the shared chapter is used by both.
    tree = page.get_by_role("tree")
    expect(tree.get_by_role("treeitem", name=re.compile(r"^notes\.txt, unused"))).to_be_visible()
    chapters = tree.get_by_role("treeitem", name="chapters", exact=True)
    if chapters.get_attribute("aria-expanded") == "false":
        chapters.click()
    shared = tree.get_by_role("treeitem", name=re.compile(r"^shared\.tex"))
    expect(shared).to_be_visible()
    expect(shared).not_to_have_attribute("aria-label", re.compile("unused"))
    assert snapshot(project) == before


# ---------------------------------------------------------------- J9

J9_MAIN = ("\\documentclass{article}\n\\usepackage{graphicx}\n\\begin{document}\n\\input{one}\n\n\\input{two}\n\n"
           "\\includegraphics{plot}\n\\end{document}\n")
J9_ONE = "Quebec opens the first chapter.\n"
J9_TWO = "Romeo opens the second chapter.\n"
# A dialog of a move or an import ignores the mouse for its first 500 ms (DOUBLE_CLICK_MS in MoveFiles.tsx), and
# nothing on the page tells when that ends.
DOUBLE_CLICK_MS = 500
GUARD_MS = DOUBLE_CLICK_MS + 100
HELLO = ARTICLE.replace("{body}", "Hello.")


def _png() -> bytes:
    """A grey image of one pixel."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return len(data).to_bytes(4) + kind + data + zlib.crc32(kind + data).to_bytes(4)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", (1).to_bytes(4) * 2 + bytes([8, 0, 0, 0, 0]))
            + chunk(b"IDAT", zlib.compress(b"\0\x80")) + chunk(b"IEND", b""))


def _open_with(studio, edge_factory, project: Path, files: dict[str, str]):
    """Write the files, open the project in a new window and return its page."""
    for path, text in files.items():
        _write(project / path, text)
    page = edge_factory(studio.url).page
    _open(page, project)
    return page


def _row(page, name: str):
    """An item's row in the tree; its label may go on with ", main file" and the like."""
    return page.get_by_role("tree").get_by_role("treeitem", name=re.compile(rf"^{re.escape(name)}(,|$)"))


def _middle(locator) -> tuple[float, float]:
    box = locator.bounding_box()
    assert box, f"{locator} is not on the page"
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def _start_drag(page, row) -> None:
    """Press on a row and move far enough for the browser to start a drag of its own; the button stays down."""
    x, y = _middle(row)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 10, y, steps=4)


def _drag_to(page, x: float, y: float) -> None:
    """Go on dragging to a point and rest there. A real drag tells the page where it is again and again; here only a
    mouse move does, and the first one on another row counts as entering it, so one more follows."""
    page.mouse.move(x, y, steps=8)
    page.mouse.move(x + 1, y)


def _drop_label(page, where: str):
    return page.get_by_text(f"Move to {where}", exact=True)


def _drag(page, row, onto, where: str) -> None:
    """Drag a row onto another one, and let go once the tree says where it would go."""
    _start_drag(page, row)
    _drag_to(page, *_middle(onto))
    expect(_drop_label(page, where)).to_be_visible()
    page.mouse.up()


def _second_window(studio, edge_factory, file: str):
    """Another window, in an Edge of its own, on the project that is open; `file` is open in it."""
    page = edge_factory(studio.url).page
    expect(page.get_by_role("tree")).to_be_visible(timeout=30_000)
    _row(page, file).click()
    expect(_tab(page, file)).to_have_attribute("aria-selected", "true")
    return page


def test_j9_move_files_and_update_paths(studio, edge_factory, tmp_path):
    project = tmp_path / "report"
    for folder in ("chapters", "figures"):
        (project / folder).mkdir(parents=True)
    (project / "plot.png").write_bytes(_png())
    page = _open_with(studio, edge_factory, project, {"main.tex": J9_MAIN, "one.tex": J9_ONE, "two.tex": J9_TWO})
    other = _second_window(studio, edge_factory, "one.tex")

    # Two files by one drag: the lines that name them are shown before anything changes.
    before = snapshot(project)
    for name in ("one.tex", "two.tex"):
        _row(page, name).click(modifiers=["Control"])
    _drag(page, _row(page, "two.tex"), _row(page, "chapters"), "chapters/")
    dialog = page.get_by_role("dialog", name="Move 2 items to chapters/")
    expect(dialog).to_contain_text("2 lines name these files:")
    for line in ("\\input{one}", "\\input{chapters/one}", "\\input{two}", "\\input{chapters/two}"):
        expect(dialog.get_by_text(line)).to_be_visible()
    assert snapshot(project) == before
    page.wait_for_timeout(GUARD_MS)
    dialog.get_by_role("button", name="Move and update", exact=True).click()
    expect(page.get_by_text("2 items moved to chapters/.")).to_be_visible()
    main = J9_MAIN.replace("{one}", "{chapters/one}").replace("{two}", "{chapters/two}")
    assert (project / "main.tex").read_text(encoding="utf-8") == main
    assert set(snapshot(project)) == {"main.tex", "plot.png", "chapters/one.tex", "chapters/two.tex"}

    # The other window's tab went along: it is not "deleted", and what is typed there is saved in the new place.
    tab = _tab(other, "one.tex")
    expect(tab).to_have_attribute("title", "chapters/one.tex")
    expect(tab).not_to_contain_text("needs a decision")
    other.locator(".cm-line", has_text="Quebec").click()
    other.keyboard.press("End")
    other.keyboard.type(" typed after the move")
    expect(tab).to_contain_text("unsaved")
    other.keyboard.press("Control+s")
    expect(tab).not_to_contain_text("unsaved")
    assert (project / "chapters" / "one.tex").read_text(encoding="utf-8") == J9_ONE.replace(
        "\n", " typed after the move\n")
    assert not (project / "one.tex").exists()

    # The image by keyboard only, from where the move left the focus: the first moved file, both still selected.
    expect(_row(page, "one.tex")).to_be_focused()
    for name in ("one.tex", "two.tex"):
        expect(_row(page, name)).to_have_attribute("aria-selected", "true")
    page.keyboard.press("End")
    expect(_row(page, "plot.png")).to_be_focused()
    page.keyboard.press("Shift+F10")
    move_to = page.get_by_role("menuitem", name="Move to…")
    expect(page.get_by_role("menuitem", name="Open")).to_be_focused()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")  # past Rename
    expect(move_to).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.get_by_role("combobox", name="Move to…")).to_be_focused()
    page.keyboard.type("fig")
    page.keyboard.press("Enter")
    dialog = page.get_by_role("dialog", name="Move plot.png to figures/")
    expect(dialog).to_contain_text("1 line names these files:")
    expect(dialog.get_by_text("\\includegraphics{figures/plot}")).to_be_visible()
    expect(dialog.get_by_role("button", name="Cancel", exact=True)).to_be_focused()
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Shift+Tab")
    expect(dialog.get_by_role("button", name="Move and update", exact=True)).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.get_by_text("plot.png moved to figures/.")).to_be_visible()
    expect(_row(page, "plot.png")).to_be_focused()
    assert (project / "main.tex").read_text(encoding="utf-8") == main.replace("{plot}", "{figures/plot}")
    assert (project / "figures" / "plot.png").read_bytes() == _png()
    assert not (project / "plot.png").exists()

    _compile(page, "Built at")
    pdf = page.locator("[aria-label='PDF pages'] [data-page='1'] .textLayer")
    expect(pdf).to_contain_text("Quebec", timeout=30_000)
    expect(pdf).to_contain_text("Romeo")


def test_dragging_in_the_tree(studio, edge_factory, tmp_path):
    """Escape, a drop on the editor, a closed folder that opens, and the empty area below the rows."""
    project = tmp_path / "drags"
    page = _open_with(studio, edge_factory, project, {
        "main.tex": HELLO, "notes.txt": "Ideas.\n", "parts/deep/old.txt": "Old.\n"})
    before = snapshot(project)
    parts, notes = _row(page, "parts"), _row(page, "notes.txt")
    asked: list[str] = []
    page.on("request", lambda r: "/files/move" in r.url and asked.append(r.url))

    _start_drag(page, notes)
    _drag_to(page, *_middle(parts))
    expect(_drop_label(page, "parts/")).to_be_visible()
    page.keyboard.press("Escape")
    expect(_drop_label(page, "parts/")).to_have_count(0)
    page.mouse.up()

    _row(page, "main.tex").click()
    editor = page.locator(".cm-content")
    expect(editor).to_contain_text("Hello.")
    _start_drag(page, notes)
    _drag_to(page, *_middle(editor))
    page.mouse.up()
    assert editor_text(page) == HELLO
    expect(_tab(page, "main.tex")).not_to_contain_text("unsaved")

    # Resting on a closed folder opens it, after 0.8 s; then a folder inside it can be the target.
    expect(parts).to_have_attribute("aria-expanded", "false")
    _start_drag(page, notes)
    began = time.monotonic()
    _drag_to(page, *_middle(parts))
    expect(parts).to_have_attribute("aria-expanded", "true")
    assert time.monotonic() - began >= 0.8
    assert asked == [] and snapshot(project) == before  # nothing so far has moved anything
    _drag_to(page, *_middle(_row(page, "deep")))
    expect(_drop_label(page, "parts/deep/")).to_be_visible()
    page.mouse.up()
    expect(page.get_by_text("notes.txt moved to parts/deep/.")).to_be_visible()
    assert set(snapshot(project)) == {"main.tex", "parts/deep/old.txt", "parts/deep/notes.txt"}
    expect(notes).to_have_attribute("aria-level", "3")  # the tree has been read again: the rows are at rest
    expect(notes).to_be_focused()

    # Below the last row is the project's top folder.
    tree, last = page.get_by_role("tree").bounding_box(), _row(page, "main.tex").bounding_box()
    below = last["y"] + last["height"] + 60
    assert below < tree["y"] + tree["height"]
    _start_drag(page, notes)
    _drag_to(page, tree["x"] + tree["width"] / 2, below)
    expect(_drop_label(page, "the project's top folder")).to_be_visible()
    page.mouse.up()
    expect(page.get_by_text("notes.txt moved to the project's top folder.")).to_be_visible()
    assert snapshot(project) == before


def test_the_drop_label_does_not_block_the_last_rows(studio, edge_factory, tmp_path):
    project = tmp_path / "long-list"
    page = _open_with(studio, edge_factory, project, {
        "main.tex": HELLO, "notes.txt": "Ideas.\n", **{f"data/run-{n:02}.txt": f"{n}\n" for n in range(1, 61)}})
    _row(page, "data").click()
    expect(_row(page, "run-60.txt")).to_be_attached()
    page.get_by_role("tree").evaluate("(t) => { t.scrollTop = t.scrollHeight; }")

    _start_drag(page, _row(page, "run-55.txt"))
    x, y = _middle(_row(page, "notes.txt"))  # the last row, in the top folder
    _drag_to(page, x, y)
    label = _drop_label(page, "the project's top folder")
    expect(label).to_be_visible()
    box = label.bounding_box()
    assert box["x"] < x < box["x"] + box["width"] and box["y"] < y < box["y"] + box["height"], (x, y, box)
    page.mouse.up()
    expect(page.get_by_text("run-55.txt moved to the project's top folder.")).to_be_visible()
    assert (project / "run-55.txt").read_text(encoding="utf-8") == "55\n"
    assert not (project / "data" / "run-55.txt").exists()


# Which dialog and button each mouse click reached, and how long that dialog had been there in ms (null: from the
# start), noted before the app sees the click.
_WATCH_CLICKS = """() => {
  const title = (box) => box.querySelector("h2")?.innerText;
  const shown = new Map([...document.querySelectorAll("[role=dialog]")].map((box) => [title(box), null]));
  new MutationObserver(() => {
    for (const box of document.querySelectorAll("[role=dialog]"))
      if (!shown.has(title(box))) shown.set(title(box), performance.now());
  }).observe(document.body, { childList: true, subtree: true, characterData: true });
  window.__clicks = [];
  window.addEventListener("click", (e) => {
    const box = e.target.closest("[role=dialog]");
    const button = e.target.closest("button")?.innerText;
    const since = box && shown.get(title(box));
    if (box && e.detail) window.__clicks.push([title(box), button, since == null ? null : performance.now() - since]);
  }, true);
}"""


def _double_click(page, button, next_dialog, onto: str) -> None:
    """Double-click `button`, whose first click brings up another dialog: the second click falls on that one's button
    `onto` as soon as it is there. Skips the test if it came too late to be the second half of a double click."""
    label = button.inner_text()
    page.evaluate(_WATCH_CLICKS)
    page.mouse.click(*_middle(button))
    next_dialog.wait_for()
    page.mouse.move(*_middle(next_dialog.get_by_role("button", name=onto, exact=True)))
    page.mouse.down(click_count=2)
    page.mouse.up(click_count=2)
    (first, clicked, _), (second, hit, waited) = page.evaluate("() => window.__clicks")
    assert first != second and (clicked, hit) == (label, onto)
    if waited >= DOUBLE_CLICK_MS:
        pytest.skip(f"this machine was too slow to test the double click: its second half came {waited:.0f} ms after "
                    f"the dialog, which ignores clicks for {DOUBLE_CLICK_MS} ms")


def test_each_clash_needs_its_own_answer(studio, edge_factory, tmp_path):
    files = {"main.tex": HELLO, "a.tex": "New a.\n", "b.tex": "New b.\n", "parts/a.tex": "Old a.\n",
             "parts/b.tex": "Old b.\n"}
    project = tmp_path / "clashes"
    page = _open_with(studio, edge_factory, project, files)
    before = snapshot(project)
    a_clash, b_clash = (page.get_by_role("dialog", name=f"{name} already exists") for name in ("a.tex", "b.tex"))
    for name in ("a.tex", "b.tex"):
        _row(page, name).click(modifiers=["Control"])

    # Enter held down in "Move to…" picks the folder and does nothing more, before and after the clash appears.
    page.keyboard.press("Shift+F10")
    page.get_by_role("menuitem", name="Move to…").click()
    page.keyboard.type("parts")
    page.keyboard.down("Enter")
    for _ in range(10):
        page.keyboard.down("Enter")  # of a key that is down: a repeat
    expect(a_clash).to_be_visible()
    for _ in range(10):
        page.keyboard.down("Enter")
    page.keyboard.up("Enter")
    expect(a_clash.get_by_role("button", name="Skip", exact=True)).to_be_focused()
    expect(page.get_by_role("tablist", name="Open files").get_by_role("tab")).to_have_count(0)

    page.wait_for_timeout(GUARD_MS)
    a_clash.get_by_role("button", name="Cancel", exact=True).click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    assert snapshot(project) == before

    # A double click on Replace answers for a.tex only.
    _drag(page, _row(page, "a.tex"), _row(page, "parts"), "parts/")
    expect(a_clash).to_be_visible()
    page.wait_for_timeout(GUARD_MS)
    _double_click(page, a_clash.get_by_role("button", name="Replace", exact=True), b_clash, "Replace")
    page.wait_for_timeout(GUARD_MS)
    assert snapshot(project) == before
    b_clash.get_by_role("button", name="Skip", exact=True).click()
    expect(page.get_by_text("a.tex moved to parts/.")).to_be_visible()
    now = {path: (project / path).read_text(encoding="utf-8") for path in snapshot(project)}
    assert now == {"main.tex": HELLO, "b.tex": "New b.\n", "parts/a.tex": "New a.\n", "parts/b.tex": "Old b.\n"}


def test_f2_updates_paths(studio, edge_factory, tmp_path):
    project = tmp_path / "renames"
    page = _open_with(studio, edge_factory, project, {
        "main.tex": ARTICLE.replace("{body}", "\\input{one}"), "one.tex": J9_ONE})
    _row(page, "one.tex").click()
    expect(_tab(page, "one.tex")).to_be_visible()
    _row(page, "one.tex").press("F2")
    field = page.get_by_role("textbox", name="New name for one.tex")
    expect(field).to_be_focused()
    page.keyboard.type("intro")  # over the name only: its ending is not selected
    expect(field).to_have_value("intro.tex")
    page.keyboard.press("Enter")
    dialog = page.get_by_role("dialog", name="Rename one.tex")
    expect(dialog.get_by_text("\\input{intro}")).to_be_visible()
    page.wait_for_timeout(GUARD_MS)
    dialog.get_by_role("button", name="Rename and update", exact=True).click()
    expect(_row(page, "intro.tex")).to_be_focused()
    expect(_tab(page, "intro.tex")).to_have_attribute("aria-selected", "true")
    assert (project / "main.tex").read_text(encoding="utf-8") == ARTICLE.replace("{body}", "\\input{intro}")
    assert set(snapshot(project)) == {"main.tex", "intro.tex"}


def test_unsaved_typing_in_another_window_refuses_a_move(studio, edge_factory, tmp_path):
    project = tmp_path / "two-windows"
    page = _open_with(studio, edge_factory, project, {
        "main.tex": HELLO, "one.tex": J9_ONE, "chapters/two.tex": J9_TWO})
    before = snapshot(project)
    other = _second_window(studio, edge_factory, "one.tex")
    other.route("**/draft", lambda route: route.abort())  # so that only the window itself can tell of the typing
    other.locator(".cm-line", has_text="Quebec").click()
    other.keyboard.press("End")
    other.keyboard.type(" not saved")
    expect(_tab(other, "one.tex")).to_contain_text("unsaved")

    _drag(page, _row(page, "one.tex"), _row(page, "chapters"), "chapters/")
    dialog = page.get_by_role("dialog", name="Move one.tex to chapters/")
    expect(dialog.get_by_role("alert")).to_have_text("Save one.tex first, then move.")
    expect(dialog.get_by_role("button", name=re.compile("^Move"))).to_have_count(0)
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    assert snapshot(project) == before
    assert editor_text(other) == J9_ONE.replace("\n", " not saved\n")


# ---------------------------------------------------------------- J10

def test_j10_import_a_zip(studio, edge_factory, tmp_path):
    location = tmp_path / "imported"
    location.mkdir()
    page = edge_factory(studio.url).page

    # One path that leads outside refuses the whole ZIP, and is named.
    evil = make_zip(tmp_path / "evil.zip", {"main.tex": HELLO, "../evil.tex": "Out.\n"})
    dialog = choose_zip(page, evil, location)
    dialog.get_by_role("button", name="Import", exact=True).click()
    expect(dialog.get_by_role("alert")).to_have_text(
        "The ZIP holds a path that leads outside its folder or isn't valid.")
    expect(dialog.get_by_role("list", name="Names in the ZIP").get_by_role("listitem")).to_have_text(["../evil.tex"])
    assert list(location.iterdir()) == [] and list(tmp_path.rglob("evil.tex")) == []
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)

    files = {"main.tex": MAIN_WITH_CHAPTER, "chapters/one.tex": J9_ONE,
             "latexmkrc": "$pdflatex = 'echo';\n"}  # run, it would leave no PDF
    good = make_zip(tmp_path / "thesis.zip", {f"thesis-main/{path}": text for path, text in files.items()})
    dialog = choose_zip(page, good, location)
    expect(dialog.get_by_role("textbox", name="Name")).to_have_value("thesis")
    dialog.get_by_role("button", name="Import", exact=True).click()
    expect(page.get_by_role("tree")).to_be_visible(timeout=30_000)
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.get_by_role("button", name="Restricted", exact=True)).to_be_visible()
    expect(page.get_by_text("Restricted project: its latexmkrc isn't run and shell escape is off.")).to_be_visible()
    _compile(page, "Built at")
    expect(page.locator("[aria-label='PDF pages'] [data-page='1'] .textLayer")).to_contain_text(
        "Quebec", timeout=30_000)
    assert [p.name for p in location.iterdir()] == ["thesis"]  # without the ZIP's own top folder, and nothing left over
    made = location / "thesis"
    assert {path: (made / path).read_text(encoding="utf-8") for path in snapshot(made)} == files


def test_import_a_taken_name_and_a_zip_without_tex(studio, edge_factory, tmp_path):
    location = tmp_path / "imported"
    _write(location / "taken" / "mine.txt", "Mine.\n")
    page = edge_factory(studio.url).page
    dialog = choose_zip(page, make_zip(tmp_path / "taken.zip", {"readme.txt": "No TeX here.\n"}), location)
    submit = dialog.get_by_role("button", name="Import", exact=True)
    submit.click()
    name = dialog.get_by_role("textbox", name="Name")
    expect(name).to_have_attribute("aria-invalid", "true")
    expect(name).to_be_focused()
    expect(dialog.get_by_role("alert")).to_contain_text('A folder named "taken" already exists')

    # A double click on Import brings up the question, and doesn't answer it.
    name.fill("fresh")
    question = page.get_by_role("dialog", name="This ZIP has no .tex files. Import anyway?")
    imports: list[str] = []
    page.on("request", lambda r: "/projects/import-zip?" in r.url and imports.append(r.url))
    _double_click(page, submit, question, "Import anyway")
    page.wait_for_timeout(GUARD_MS)
    expect(question.get_by_role("status")).to_have_text("")  # no import is running
    assert len(imports) == 1 and "confirm_no_tex=false" in imports[0]  # nor has one been: this is the first click's
    assert set(snapshot(location)) == {"taken/mine.txt"}
    question.get_by_role("button", name="Import anyway", exact=True).click()
    expect(_row(page, "readme.txt")).to_be_visible(timeout=30_000)
    assert set(snapshot(location)) == {"taken/mine.txt", "fresh/readme.txt"}


def test_cancel_while_unpacking_leaves_nothing(studio, edge_factory, tmp_path):
    location = tmp_path / "imported"
    page = edge_factory(studio.url).page
    dialog = import_until_unpacking(page, tmp_path, location)
    dialog.get_by_role("button", name="Cancel", exact=True).click()
    expect(dialog).to_have_count(0)
    wait_until_empty(location)
    with closing(studio.client()) as c:
        assert c.get(f"{studio.base}/api/v1/projects").json() == []
    wait_until_empty(studio.data / "imports")
