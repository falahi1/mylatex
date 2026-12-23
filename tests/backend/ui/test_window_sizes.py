"""Window sizes: at each size and scaling, nothing on any screen, menu or dialog lies outside the window or is cut off.

Sizes are the window's inner size; Windows scaling is the device scale factor (the viewport is size / scaling).
MyLaTeX's own interface size (ui.scale, CSS zoom) is tried at 150 % at both sizes. A PDF toolbar on two rows passes.
"""
import re
import shutil
import time
from contextlib import closing

import pytest
from playwright.sync_api import expect

from ui.conftest import choose_zip, make_zip
from ui.layout import layout_faults

pytestmark = pytest.mark.tex

API = "/api/v1"
BUILD_WAIT_S = 180
FIRST_SCREEN_MS = 30_000  # the first page load on a busy runner, as the kill and restore tests allow
COMBOS = [(w, h, s, 100) for (w, h) in ((1024, 768), (1366, 768)) for s in (1.0, 1.25, 1.5)] + [
    (1024, 768, 1.0, 150), (1366, 768, 1.0, 150)]

# An undefined citation in a project with two .bib files: the Problems row offers the "Open .bib file" menu.
CITING = "\\documentclass{article}\n\\begin{document}\nSee \\cite{nowhere}.\n\\end{document}\n"
PLAIN = "\\documentclass{article}\n\\begin{document}\nHello.\n\\end{document}\n"
# Opened in this order, so the list shows them the other way round: the project with the unsaved draft is the last
# row, below the fold at every size (24 rows of 36 px are more than the tallest list area, 1366x768 at 100 %).
OTHERS = ["lab-notes", *(f"chapter-{i:02}" for i in range(1, 17)),
          "thesis", "conference-poster", "grant-proposal", "lecture-slides", "old-draft", "gone"]
PROJECTS = len(OTHERS) + 1  # and the built one


def _build(studio, c, pid: str, want_status: str) -> None:
    """Build the project and wait until it has finished with a PDF."""
    r = c.post(f"{studio.base}{API}/projects/{pid}/builds")
    assert r.status_code == 202, r.text
    bid = r.json()["build_id"]
    deadline = time.monotonic() + BUILD_WAIT_S
    while (b := c.get(f"{studio.base}{API}/builds/{bid}").json())["finished_at"] is None:
        assert time.monotonic() < deadline, f"the build did not finish within {BUILD_WAIT_S} s"
        time.sleep(0.2)
    assert b["status"] == want_status and b["has_pdf"], b


def _setup(studio, tmp_path, ui_scale: int) -> None:
    """The projects in OTHERS (one whose folder has gone, one with an unsaved draft) and the built, citing one."""
    with closing(studio.client()) as c:
        def open_project(name: str, tex: str) -> str:
            folder = tmp_path / "projects" / name
            folder.mkdir(parents=True)
            (folder / "main.tex").write_text(tex, encoding="utf-8", newline="\n")
            r = c.post(f"{studio.base}{API}/projects/open", json={"path": str(folder)})
            assert r.status_code == 200, r.text
            return r.json()["id"]

        for name in OTHERS:
            pid = open_project(name, PLAIN)
            if name == "lab-notes":
                r = c.put(f"{studio.base}{API}/projects/{pid}/draft", json={
                    "path": "main.tex", "content": PLAIN + "more\n", "base_hash": None, "encoding": "utf-8",
                    "eol": "lf"})
                assert r.status_code == 204, r.text
        shutil.rmtree(tmp_path / "projects" / "gone")

        pid = open_project("citations", CITING)
        for bib in ("refs.bib", "more.bib"):
            (tmp_path / "projects" / "citations" / bib).write_text("", encoding="utf-8")
        _build(studio, c, pid, "succeeded_with_warnings")

        if ui_scale != 100:
            r = c.patch(f"{studio.base}{API}/settings", json={"ui.scale": ui_scale})
            assert r.status_code == 200, r.text


def _settle(page) -> None:
    """Two frames: layout and the menus' own placement (a layout effect) are done."""
    page.evaluate("() => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)))")


def _check(page, where: str, seen: list[str]) -> None:
    _settle(page)
    seen.extend(f"{where}: {f}" for f in layout_faults(page))


def _every_menu(page, where: str, seen: list[str]) -> list[str]:
    """Open each visible menu trigger in turn, check, close it with Escape; return the triggers' names."""
    names = []
    triggers = page.locator("[aria-haspopup=menu]")
    for i in range(triggers.count()):
        t = triggers.nth(i)
        if not t.is_visible():
            continue
        name = t.get_attribute("aria-label")
        names.append(name)
        t.click()
        menu = page.get_by_role("menu")
        expect(menu).to_be_visible()
        _check(page, f"{where}, menu {name!r}", seen)
        page.keyboard.press("Escape")
        expect(menu).to_have_count(0)
    return names


def _search_field(page, where: str, seen: list[str], want_count: str = "No matches") -> None:
    """The PDF toolbar with its search field open and showing want_count; checked, then closed with Escape."""
    page.get_by_role("button", name="Search the PDF").click()
    field = page.get_by_role("textbox", name="Search the PDF")
    expect(field).to_be_focused()
    if want_count == "No matches":
        field.fill("qqzxqq")
    expect(page.get_by_role("search").get_by_role("status")).to_have_text(want_count, timeout=30_000)
    _check(page, f"{where}, PDF search showing {want_count!r}", seen)
    page.keyboard.press("Escape")
    expect(field).to_have_count(0)


def _dialog(page, where: str, seen: list[str]) -> None:
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()
    # Delete reads the folder's size after opening: a folder walk, which a runner's antivirus can slow past 5 s.
    expect(dialog.get_by_text("Counting files…")).to_have_count(0, timeout=30_000)
    _check(page, where, seen)
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)


@pytest.mark.parametrize("w,h,s,ui", COMBOS, ids=[f"{w}x{h}@{s}-ui{ui}" for w, h, s, ui in COMBOS])
def test_nothing_outside_the_window(studio, edge_factory, tmp_path, w, h, s, ui):
    _setup(studio, tmp_path, ui)
    page = edge_factory(studio.url, width=w, height=h, scale=s).page
    seen: list[str] = []
    try:
        _walk(page, seen)
    except Exception as e:  # a step that can't go on: still report the faults found before it
        try:  # and what the page showed; a dead page must not hide the error above
            shown = f"{page.url}: {page.inner_text('body', timeout=2_000)[:800]!r}"
        except Exception as read_error:
            shown = f"(the page could not be read: {read_error})"
        pytest.fail("\n".join([*seen, f"stopped: {e}", f"page showed {shown}"]))
    assert seen == [], "\n".join(seen)


def _walk(page, seen: list[str]) -> None:
    """Every screen, menu and dialog in turn; each fault goes into seen."""
    # 1. The project list, and every row's menu (the last row's opens nearest the bottom edge).
    rows = page.locator("tr[data-id]")
    expect(rows).to_have_count(PROJECTS, timeout=FIRST_SCREEN_MS)
    # The list scrolls, and the draft's row (with its hidden "unsaved, draft kept" label) is below the fold.
    assert "lab-notes" in rows.last.inner_text()
    assert rows.last.evaluate("(r) => r.getBoundingClientRect().top >= r.closest('table').parentElement"
                              ".getBoundingClientRect().bottom")
    expect(page.get_by_role("button", name="Locate…")).to_be_visible()  # the missing folder's row
    expect(page.get_by_role("button", name="Import ZIP…")).to_be_visible()
    _check(page, "project list", seen)
    names = _every_menu(page, "project list", seen)
    assert len(names) == PROJECTS, names
    assert names[-1] == rows.last.locator("[aria-haspopup=menu]").get_attribute("aria-label"), names

    # 2. The dialogs: New project, then Rename and Delete from a row's menu.
    page.get_by_role("button", name="New project").first.click()
    _dialog(page, "New project dialog", seen)
    row = rows.filter(has_text="thesis")
    for item, title in (("Rename…", "Rename"), ("Delete project…", "Delete")):
        row.get_by_role("button", name="Actions for thesis").click()
        page.get_by_role("menuitem", name=item).click()
        _dialog(page, f"{title} dialog", seen)

    # 3. The editor of the built project: PDF shown, Problems open, a file open; every menu; the palette and
    #    Quick open.
    page.get_by_role("button", name="citations", exact=True).click()
    files = page.get_by_role("button", name="Files", exact=True)
    expect(files).to_be_visible()

    def show_files() -> None:  # a narrow window starts with the files hidden, and its drawer closes on a pick
        _settle(page)
        if files.get_attribute("aria-pressed") == "false":
            files.click()
        expect(page.get_by_role("tree")).to_be_visible()

    show_files()
    page.get_by_role("tree").get_by_text("main.tex", exact=True).click()
    expect(page.get_by_role("tab", name="main.tex")).to_be_visible()
    show_files()
    expect(page.locator("[aria-label='PDF pages'] canvas").first).to_be_visible()
    expect(page.get_by_role("button", name="Open .bib file")).to_be_visible()
    _check(page, "editor", seen)
    _search_field(page, "editor", seen)
    names = _every_menu(page, "editor", seen)
    for want in ("Project: citations", "Main file and profile: main.tex › Default", "Compile options",
                 "File tree options", "Actions for main.tex", "Open .bib file"):
        assert want in names, (want, names)
    for keys, what in (("Control+Shift+P", "Command palette"), ("Control+P", "Quick open")):
        page.keyboard.press(keys)  # bound on the window: no need to click into the editor
        _dialog(page, what, seen)

    # 4. Settings (from the editor, with its scope switch, and from the list) and Unsaved work.
    def settings(where: str) -> None:
        page.get_by_role("button", name="Settings").click()
        expect(page.get_by_role("heading", name="Settings", level=1)).to_be_visible()
        expect(page.get_by_role("table", name="TeX tools")).to_be_visible()  # drawn once the TeX status is in
        _check(page, where, seen)
        page.get_by_role("button", name="Back").click()

    settings("Settings from the editor")
    page.get_by_role("button", name="All projects").click()
    settings("Settings from the project list")
    page.get_by_role("button", name="Unsaved work").click()
    # The count comes with the drafts, whose request queues behind the project list's (one per project).
    expect(page.get_by_role("heading", name="Unsaved work (1)", level=1)).to_be_visible(timeout=FIRST_SCREEN_MS)
    _check(page, "Unsaved work", seen)


# A page with only a drawn box (and no page number): the PDF has no text, so the search field shows its longest message.
BLANK = "\\documentclass{article}\n\\pagestyle{empty}\n\\begin{document}\n\\rule{3cm}{1cm}\n\\end{document}\n"
NO_TEXT = [(1024, 768, 1.0, 100), (1366, 768, 1.0, 100), (1024, 768, 1.0, 150)]


@pytest.mark.parametrize("w,h,s,ui", NO_TEXT, ids=[f"{w}x{h}@{s}-ui{ui}" for w, h, s, ui in NO_TEXT])
def test_pdf_search_field_with_no_searchable_text(studio, edge_factory, tmp_path, w, h, s, ui):
    folder = tmp_path / "projects" / "blank"
    folder.mkdir(parents=True)
    (folder / "main.tex").write_text(BLANK, encoding="utf-8", newline="\n")
    with closing(studio.client()) as c:
        r = c.post(f"{studio.base}{API}/projects/open", json={"path": str(folder)})
        assert r.status_code == 200, r.text
        _build(studio, c, r.json()["id"], "succeeded")
        if ui != 100:
            r = c.patch(f"{studio.base}{API}/settings", json={"ui.scale": ui})
            assert r.status_code == 200, r.text
    page = edge_factory(studio.url, width=w, height=h, scale=s).page
    seen: list[str] = []
    page.get_by_role("button", name="blank", exact=True).click(timeout=FIRST_SCREEN_MS)
    expect(page.locator("[aria-label='PDF pages'] canvas").first).to_be_visible(timeout=FIRST_SCREEN_MS)
    _check(page, "toolbar with Show in PDF and Search", seen)
    _search_field(page, "blank PDF", seen, want_count="This PDF has no searchable text")
    assert seen == [], "\n".join(seen)


# The Main file › Profile control with a long main-file name and a 40-character profile name (the longest allowed),
# a second profile and a document under "Other documents found"; its menu and the profiles dialog.
LONG_MAIN = "final-thesis-submitted-to-the-graduate-school.tex"
LONG_PROFILE = "Examiners copy with Biber and an index 2"
OTHER_DOC = "appendix-for-the-examiners-only-version.tex"


@pytest.mark.parametrize("w,h,s,ui", COMBOS, ids=[f"{w}x{h}@{s}-ui{ui}" for w, h, s, ui in COMBOS])
def test_main_file_and_profile_with_long_names(studio, edge_factory, tmp_path, w, h, s, ui):
    folder = tmp_path / "projects" / "long-names"
    folder.mkdir(parents=True)
    (folder / LONG_MAIN).write_text(PLAIN, encoding="utf-8", newline="\n")
    with closing(studio.client()) as c:
        r = c.post(f"{studio.base}{API}/projects/open", json={"path": str(folder)})
        assert r.status_code == 200, r.text
        main = r.json()["main_files"][0]
        assert main["rel_path"] == LONG_MAIN, r.json()
        r = c.patch(f"{studio.base}{API}/profiles/{main['profiles'][0]['id']}", json={"name": LONG_PROFILE})
        assert r.status_code == 200, r.text
        r = c.post(f"{studio.base}{API}/roots/{main['id']}/profiles", json={"name": "Draft", "engine": "xelatex"})
        assert r.status_code == 201, r.text
        if ui != 100:
            r = c.patch(f"{studio.base}{API}/settings", json={"ui.scale": ui})
            assert r.status_code == 200, r.text
    (folder / OTHER_DOC).write_text(PLAIN, encoding="utf-8", newline="\n")  # found, not yet a main file

    page = edge_factory(studio.url, width=w, height=h, scale=s).page
    seen: list[str] = []
    page.get_by_role("button", name="long-names", exact=True).click(timeout=FIRST_SCREEN_MS)
    trigger = page.get_by_role("button", name=f"Main file and profile: {LONG_MAIN} › {LONG_PROFILE}")
    expect(trigger).to_be_visible(timeout=FIRST_SCREEN_MS)
    _check(page, "editor with long names", seen)

    trigger.click()
    menu = page.get_by_role("menu")
    expect(menu.get_by_role("menuitem", name=OTHER_DOC)).to_be_visible()
    expect(menu.get_by_role("menuitem", name=re.compile(rf"^{re.escape(LONG_PROFILE)}"))).to_be_visible()
    _check(page, "Main file › Profile menu with long names", seen)
    menu.get_by_role("menuitem", name="Edit profiles…").click()
    expect(page.get_by_role("dialog", name=f"Profiles of {LONG_MAIN}")).to_be_visible()
    _dialog(page, "Profiles dialog with long names", seen)
    assert seen == [], "\n".join(seen)


# Moving and importing, with the longest contents their dialogs are likely to get.
LONG_FOLDER = "figures-for-the-chapter-about-measurements-made-in-the-second-year"
LONG_LINES = [f"\\includegraphics[width=0.45\\textwidth,height=0.3\\textheight,keepaspectratio]"
              f"{{measurement-series-{n:02}-with-a-long-name}} % {'every line of this file is long ' * 4}"
              for n in range(1, 31)]
LONG_NAMES = [f"{'a-folder-with-a-long-name/' * 6}..{n:02}/../../{'chapter-' * 12}{n:02}.tex" for n in range(10)]


@pytest.mark.parametrize("w,h,s,ui", COMBOS, ids=[f"{w}x{h}@{s}-ui{ui}" for w, h, s, ui in COMBOS])
def test_import_and_move_dialogs(studio, edge_factory, tmp_path, w, h, s, ui):
    folder = tmp_path / "projects" / "long-lines"
    (folder / LONG_FOLDER).mkdir(parents=True)
    main = PLAIN.replace("Hello.", "\n".join(LONG_LINES))
    (folder / "main.tex").write_text(main, encoding="utf-8", newline="\n")
    for n in range(1, 31):
        (folder / f"measurement-series-{n:02}-with-a-long-name.png").write_bytes(b"")
    with closing(studio.client()) as c:
        r = c.post(f"{studio.base}{API}/projects/open", json={"path": str(folder)})
        assert r.status_code == 200, r.text
        if ui != 100:
            r = c.patch(f"{studio.base}{API}/settings", json={"ui.scale": ui})
            assert r.status_code == 200, r.text
    page = edge_factory(studio.url, width=w, height=h, scale=s).page
    seen: list[str] = []
    location = tmp_path / "imported"
    location.mkdir()

    # The import dialog: as it opens, refused with ten long names, and at work (its request is held back).
    expect(page.locator("tr[data-id]")).to_have_count(1, timeout=FIRST_SCREEN_MS)
    refused = make_zip(tmp_path / f"{'a-long-zip-name-' * 6}.zip", dict.fromkeys(LONG_NAMES, "x"))
    dialog = choose_zip(page, refused, location)
    submit, cancel = (dialog.get_by_role("button", name=name, exact=True) for name in ("Import", "Cancel"))
    _check(page, "Import ZIP dialog", seen)
    submit.click()
    expect(dialog.get_by_role("list", name="Names in the ZIP").get_by_role("listitem")).to_have_count(10)
    _check(page, "Import ZIP dialog, refused", seen)
    _in_view(submit, cancel)
    page.route("**/import-zip?*", lambda route: None)
    submit.click()
    expect(dialog.get_by_role("progressbar")).to_be_visible()
    _check(page, "Import ZIP dialog, running", seen)
    _in_view(submit, cancel)
    cancel.click()
    expect(dialog).to_have_count(0)

    # The move dialog, with 30 long lines.
    page.get_by_role("button", name="long-lines", exact=True).click()
    files = page.get_by_role("button", name="Files", exact=True)
    expect(files).to_be_visible()
    _settle(page)
    if files.get_attribute("aria-pressed") == "false":
        files.click()
    # The images follow main.tex. A plain click would open one, and close the drawer of a narrow window.
    page.get_by_role("tree").get_by_role("treeitem").last.click(modifiers=["Control"])
    first = page.get_by_role("treeitem", name=re.compile("^measurement-series-01"))
    first.scroll_into_view_if_needed()
    first.click(modifiers=["Shift"])
    page.keyboard.press("Shift+F10")
    page.get_by_role("menuitem", name="Move to…").click()
    _check(page, "Move to… list", seen)
    page.keyboard.type("figures")
    page.keyboard.press("Enter")
    dialog = page.get_by_role("dialog", name=f"Move 30 items to {LONG_FOLDER}/")
    expect(dialog).to_contain_text("30 lines name these files:")
    _check(page, "Move dialog", seen)
    buttons = [dialog.get_by_role("button", name=name, exact=True)
               for name in ("Move and update", "Move only", "Cancel")]
    _in_view(*buttons)

    # The keyboard reaches the list and scrolls it to its end; the buttons stay where they are.
    lines = dialog.get_by_role("group", name="Lines that name these files")
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Shift+Tab")
    expect(lines).to_be_focused()
    page.keyboard.press("ArrowDown")
    page.wait_for_function("(e) => e.scrollTop > 0", arg=lines.element_handle())
    page.keyboard.press("End")
    page.wait_for_function("(e) => e.scrollTop + e.clientHeight >= e.scrollHeight - 1", arg=lines.element_handle())
    expect(lines.get_by_role("listitem").last).to_be_in_viewport()
    _check(page, "Move dialog, scrolled", seen)
    _in_view(*buttons)
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    assert (folder / "main.tex").read_text(encoding="utf-8") == main
    assert seen == [], "\n".join(seen)


def _in_view(*buttons) -> None:
    """layout_faults leaves out what is scrolled out of view: these must not be."""
    for button in buttons:
        expect(button).to_be_in_viewport(ratio=0.99)
