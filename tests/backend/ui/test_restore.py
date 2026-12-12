"""Every row of the restore table (workflow design 6.5) through the interface: open a project, type into main.tex,
wait until the draft is stored, kill the Edge, change the disk as the row says, and open a new Edge.

The typed text is lowercase letters and spaces only (see test_kill), so the editor holds exactly what was typed.
"""
import re
import time
from pathlib import Path

from playwright.sync_api import expect

from ui.conftest import editor_text, pick_folder
from ui.test_kill import MAIN, _open_and_type, _restored, _tab, _text, type_steadily

TYPING_S = 2.0  # at 10 characters a second: "abcdefghij klmnopqrs"
IDLE_WAIT_MS = 2000  # past IDLE_MS (1 s), so the window has sent the draft
STORED_S = 15  # then the backend must hold it
DISK_S = 15
RESTORE_MS = 30_000


def _until(done, timeout_s: float, page, what: str) -> None:
    """Poll done() every 200 ms (letting the page's events through) until it is true; fail naming `what`."""
    deadline = time.monotonic() + timeout_s
    while not done():
        assert time.monotonic() < deadline, f"{what} within {timeout_s} s"
        page.wait_for_timeout(200)


def _project_id(c, studio, folder: Path) -> str:
    return next(p["id"] for p in c.get(f"{studio.base}/api/v1/projects").json() if Path(p["path"]) == folder)


def _stored(c, studio, pid: str) -> str | None:
    """The backend's draft of main.tex, or None."""
    drafts = c.get(f"{studio.base}/api/v1/projects/{pid}/drafts").json()
    return next((d["content"] for d in drafts if d["path"] == "main.tex"), None)


def _type_and_kill(studio, edge_factory, tmp_path: Path) -> tuple[Path, str, str]:
    """Open paper/main.tex, type at its end, wait until the backend holds the draft, and kill the Edge.
    Answers the project folder, its id and the editor's text at the kill (MAIN plus what was typed)."""
    edge, typed = _open_and_type(studio, edge_factory, tmp_path, lambda page: type_steadily(page, TYPING_S))
    text = MAIN + _text(typed)
    project = tmp_path / "paper"
    edge.page.wait_for_timeout(IDLE_WAIT_MS)
    c = studio.client()
    try:
        pid = _project_id(c, studio, project)
        _until(lambda: _stored(c, studio, pid) == text, STORED_S, edge.page, "the typed text was not stored")
    finally:
        c.close()
    edge.kill()
    return project, pid, text


def _no_dialog_or_error(page, browser_dialogs: list[str]) -> None:
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.get_by_role("alertdialog")).to_have_count(0)
    expect(page.get_by_role("alert")).to_have_count(0)  # error banners are alerts
    assert browser_dialogs == []


def _new_edge(studio, edge_factory):
    """A new Edge on the app; answers its page and the browser dialogs (alert, confirm) it shows, dismissed."""
    page = edge_factory(studio.url).page
    browser_dialogs: list[str] = []
    page.on("dialog", lambda d: (browser_dialogs.append(d.message), d.dismiss()))
    return page, browser_dialogs


def test_restore_unchanged_file(studio, edge_factory, tmp_path):
    _project, _pid, text = _type_and_kill(studio, edge_factory, tmp_path)

    page, browser_dialogs = _new_edge(studio, edge_factory)
    assert _restored(page) == text  # marked unsaved
    expect(page.get_by_role("region", name=re.compile("changed outside the app|no longer exists"))).to_have_count(0)
    _no_dialog_or_error(page, browser_dialogs)


def test_restore_draft_equal_to_file(studio, edge_factory, tmp_path):
    project, pid, text = _type_and_kill(studio, edge_factory, tmp_path)
    (project / "main.tex").write_text(text, encoding="utf-8", newline="\n")

    page, browser_dialogs = _new_edge(studio, edge_factory)
    tab = _tab(page)
    expect(tab).to_be_visible(timeout=RESTORE_MS)
    expect(page.locator(".cm-content")).to_contain_text("abcdefghij")
    assert editor_text(page) == text
    expect(tab).not_to_contain_text("unsaved")
    _no_dialog_or_error(page, browser_dialogs)

    # The Unsaved work button shows only when some draft exists, so another project gets one: the screen then has
    # something to list, and must not list this project.
    other = tmp_path / "other"
    other.mkdir()
    (other / "other.tex").write_text("Saved.\n", encoding="utf-8", newline="\n")
    c = studio.client()
    try:
        assert _stored(c, studio, pid) is None
        other_id = c.post(f"{studio.base}/api/v1/projects/open", json={"path": str(other)}).json()["id"]
        f = c.get(f"{studio.base}/api/v1/projects/{other_id}/file", params={"path": "other.tex"}).json()
        r = c.put(f"{studio.base}/api/v1/projects/{other_id}/draft",
                  json={"path": "other.tex", "content": "Saved.\nunsaved\n", "base_hash": f["hash"],
                        "encoding": f["encoding"], "eol": f["eol"]})
        assert r.status_code == 204, r.text
    finally:
        c.close()

    page.get_by_role("button", name="All projects", exact=True).click()
    page.get_by_role("button", name=re.compile(r"^Unsaved work")).click()
    expect(page.get_by_role("heading", name="Unsaved work (1)", exact=True)).to_be_visible()
    expect(page.get_by_role("region", name="other", exact=True)).to_be_visible()
    expect(page.get_by_role("region", name="paper", exact=True)).to_have_count(0)


def test_restore_file_changed_elsewhere(studio, edge_factory, tmp_path):
    project, _pid, text = _type_and_kill(studio, edge_factory, tmp_path)
    theirs = MAIN.replace("Killed while typing.", "Written by another program.")
    (project / "main.tex").write_text(theirs, encoding="utf-8", newline="\n")

    page, _ = _new_edge(studio, edge_factory)
    conflict = page.get_by_role("region", name="main.tex changed outside the app")
    expect(conflict).to_be_visible(timeout=RESTORE_MS)
    for choice in ("Keep mine", "Take the file", "Save mine as a copy…"):
        expect(conflict.get_by_role("button", name=choice, exact=True)).to_be_visible()
    assert (project / "main.tex").read_text(encoding="utf-8") == theirs  # nothing written before the choice

    conflict.get_by_role("button", name="Keep mine", exact=True).click()
    expect(conflict).to_have_count(0)
    tab = _tab(page)
    expect(tab).to_contain_text("unsaved")
    assert editor_text(page) == text
    page.keyboard.press("Control+s")
    expect(tab).not_to_contain_text("unsaved")
    assert (project / "main.tex").read_text(encoding="utf-8") == text


def test_restore_file_deleted(studio, edge_factory, tmp_path):
    project, _pid, text = _type_and_kill(studio, edge_factory, tmp_path)
    (project / "main.tex").unlink()

    page, _ = _new_edge(studio, edge_factory)
    gone = page.get_by_role("region", name="main.tex no longer exists")
    expect(gone).to_be_visible(timeout=RESTORE_MS)
    recreate = gone.get_by_role("button", name="Recreate the file", exact=True)
    expect(recreate).to_be_visible()
    expect(gone.get_by_role("button", name="Discard draft…", exact=True)).to_be_visible()
    assert editor_text(page) == text  # the text is shown below the choice
    assert not (project / "main.tex").exists()

    recreate.click()
    expect(gone).to_have_count(0)
    main = project / "main.tex"
    _until(lambda: main.is_file() and main.read_text(encoding="utf-8") == text, DISK_S, page,
           "main.tex was not recreated with the typed text")
    expect(_tab(page)).not_to_contain_text("unsaved")


def test_restore_folder_missing_then_locate(studio, edge_factory, tmp_path):
    project, _pid, text = _type_and_kill(studio, edge_factory, tmp_path)
    moved = tmp_path / "paper moved"
    project.rename(moved)

    page, _ = _new_edge(studio, edge_factory)
    row = page.locator("tr", has=page.get_by_text("paper", exact=True))
    expect(row).to_contain_text("Folder not found · 1 unsaved draft kept", timeout=RESTORE_MS)
    pick_folder(page, moved)
    row.get_by_role("button", name="Locate…", exact=True).click()
    locate = page.get_by_role("dialog", name="Locate project")
    expect(locate).to_contain_text(str(moved))
    locate.get_by_role("button", name="Yes", exact=True).click()

    assert _restored(page) == text
    assert (moved / "main.tex").read_text(encoding="utf-8") == MAIN  # restored as unsaved, not written


def test_restore_damaged_draft(studio, edge_factory, tmp_path):
    project, pid, _ = _type_and_kill(studio, edge_factory, tmp_path)
    # One draft file per open file: <data>\drafts\<project id>\<sha256 of the path>.json (studio/files/drafts.py).
    stored = list((studio.data / "drafts" / pid).glob("*.json"))
    assert len(stored) == 1, stored
    draft = stored[0]
    whole = draft.read_bytes()
    damaged = whole[: len(whole) // 2]  # cut off mid-write: not JSON
    draft.write_bytes(damaged)

    page, browser_dialogs = _new_edge(studio, edge_factory)
    tab = _tab(page)
    expect(tab).to_be_visible(timeout=RESTORE_MS)
    expect(page.locator(".cm-content")).to_contain_text("Killed while typing.")
    assert editor_text(page) == MAIN == (project / "main.tex").read_text(encoding="utf-8")
    expect(tab).not_to_contain_text("unsaved")
    _no_dialog_or_error(page, browser_dialogs)
    assert draft.read_bytes() == damaged
