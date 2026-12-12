"""The browser harness itself: Edge opens the app, kills hit only their own Edge, the folder dialog is answered."""
import re

from playwright.sync_api import expect

from ui.conftest import edge_pids, editor_text, pick_folder


def test_edge_opens_the_app(studio, edge_factory):
    edge = edge_factory(studio.url)
    expect(edge.page).to_have_title("MyLaTeX")
    expect(edge.page.get_by_role("button", name="New project").first).to_be_visible()


def test_kill_edge_kills_only_its_own_instance(studio, edge_factory):
    a = edge_factory(studio.url)
    b = edge_factory(studio.url)
    a.kill()
    assert b.page.title() == "MyLaTeX"
    assert edge_pids(a.profile) == []
    assert edge_pids(b.profile)


def test_pick_folder_opens_a_project(studio, edge_factory, tmp_path):
    folder = tmp_path / "paper"
    folder.mkdir()
    content = "\\documentclass{article}\n\n\\begin{document}\nhello\n\\end{document}"  # with an empty line
    (folder / "main.tex").write_text(content, encoding="utf-8", newline="\n")
    edge = edge_factory(studio.url)
    pick_folder(edge.page, folder)
    edge.page.get_by_role("button", name="Open folder").first.click()
    edge.page.get_by_role("tree").get_by_text("main.tex", exact=True).click()  # a project opens with no file open
    tabs = edge.page.get_by_role("tablist", name="Open files")
    expect(tabs.get_by_role("tab", name=re.compile(r"main\.tex"), selected=True)).to_be_visible()
    expect(edge.page.locator(".cm-content")).to_contain_text("hello")
    assert editor_text(edge.page) == content
