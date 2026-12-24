"""Kill tests (J6): hard-kill the backend, the browser or both while a real Edge types steadily, restart, and measure
how much typing was lost (plan 6 spec 7.2; workflow design 6.1 to 6.6).

The loss is the time from the last character typed to the last one that came back; above 6.0 s fails. The editor gets
only lowercase letters and spaces, so nothing is auto-paired or indented and the restored text can be compared exactly.
"""
import re
import time
from pathlib import Path

from playwright.sync_api import expect

from ui.conftest import (TYPING_LOSS_LIMIT_S, editor_text, import_until_unpacking, pick_folder, record_typing_loss,
                         wait_until_empty)

CYCLE = "abcdefghij klmnopqrst "
MAIN = "\\documentclass{article}\n\\begin{document}\nKilled while typing.\n\\end{document}\n"
RATE_HZ = 10.0
MIN_TYPING_S = 8.0

# The window sends a draft at least every MAX_WAIT_MS during continuous typing (frontend/src/drafts/sender.ts).
_SENDER = Path(__file__).parents[3] / "frontend" / "src" / "drafts" / "sender.ts"
_max_wait = re.search(r"export const MAX_WAIT_MS = (\d+);", _SENDER.read_text(encoding="utf-8"))
assert _max_wait, f"MAX_WAIT_MS not found in {_SENDER}"
MAX_WAIT_S = int(_max_wait[1]) / 1000
# The worst point to be killed: just before the next forced send. That send goes MAX_WAIT_S after the first key
# typed after the last one, so three keys early is still before it, and leaves about 0.3 s for a stalled runner.
KILL_AFTER_SEND_S = MAX_WAIT_S - 3 / RATE_HZ
WORST_POINT_TIMEOUT_S = MIN_TYPING_S + 2 * MAX_WAIT_S + 5  # by then a send has been seen and the point reached

DOWN_MS = 15_000  # the window calls the backend down after the socket closes and two pings fail (about 2 s)
RESCUE_MS = 35_000  # Copy unsaved text appears 30 s after the down banner (RESCUE_AFTER_MS)
RECONNECT_MS = 30_000
RESTORE_MS = 30_000


def _type_until(page, done, rate_hz: float) -> list[tuple[str, float]]:
    """Type CYCLE over and over, one character every 1/rate_hz s, until done(seconds typed so far) is true."""
    typed: list[tuple[str, float]] = []
    start = time.monotonic()
    while not done(len(typed) / rate_hz):
        wait = start + len(typed) / rate_hz - time.monotonic()
        if wait > 0:
            page.wait_for_timeout(wait * 1000)  # unlike time.sleep, lets the page's events through on time
        ch = CYCLE[len(typed) % len(CYCLE)]
        page.keyboard.type(ch)
        typed.append((ch, time.monotonic()))
    return typed


def type_steadily(page, seconds: float, rate_hz: float = RATE_HZ) -> list[tuple[str, float]]:
    """Type CYCLE over and over, one character every 1/rate_hz s, for `seconds`; each character with the
    time.monotonic() just after it was typed."""
    return _type_until(page, lambda elapsed: elapsed >= seconds, rate_hz)


def _is_draft_send(request) -> bool:
    return request.method == "PUT" and request.url.split("?")[0].endswith("/draft")


def type_to_the_worst_point(page) -> list[tuple[str, float]]:
    """Type for at least MIN_TYPING_S, then on until KILL_AFTER_SEND_S after the window's last draft send, just
    before its next forced send; then stop every request from the window, so the kill lands at the last key.
    (A kill takes about a second to land, by which time the 1 s idle send would have stored everything.)"""
    sends: list[float] = []
    on_request = lambda request: _is_draft_send(request) and sends.append(time.monotonic())  # noqa: E731
    page.on("request", on_request)
    start = time.monotonic()

    def done(elapsed: float) -> bool:
        assert time.monotonic() - start < WORST_POINT_TIMEOUT_S, f"no worst point reached; draft sends at {sends}"
        return elapsed >= MIN_TYPING_S and bool(sends) and time.monotonic() >= sends[-1] + KILL_AFTER_SEND_S

    typed = _type_until(page, done, RATE_HZ)
    page.route("**/api/**", lambda route: route.abort())
    page.remove_listener("request", on_request)
    assert sends[-1] < typed[-1][1], "a draft send went after the last key, before the kill point"
    return typed


def typing_loss(typed: list[tuple[str, float]], restored: str, before: str) -> float:
    """Seconds of typing lost: 0.0 when all of it came back, else the time of the last character typed minus that
    of the last one restored (or of the first one typed, the start, when none was). `restored` must be `before`
    plus a prefix of the typed text."""
    text = _text(typed)
    assert restored.startswith(before) and text.startswith(restored[len(before):]), (
        f"restored text is not the text before plus a prefix of what was typed: {restored!r}")
    kept = len(restored) - len(before)
    if kept == len(typed):
        return 0.0
    return typed[-1][1] - typed[max(kept - 1, 0)][1]


def _text(typed: list[tuple[str, float]]) -> str:
    return "".join(ch for ch, _ in typed)


def test_unit_typing_loss():
    typed = [("a", 10.0), ("b", 10.1), (" ", 10.2), ("c", 13.0)]
    before = "x\n"
    assert typing_loss(typed, before + "ab c", before) == 0.0
    assert typing_loss(typed, before + "ab", before) == 13.0 - 10.1
    assert typing_loss(typed, before + "ab ", before) == 13.0 - 10.2
    assert typing_loss(typed, before, before) == 13.0 - 10.0  # none survived: from the start
    assert typing_loss([], before, before) == 0.0
    for wrong in (before + "ac", before + "ab cd", "y\nab", "ab c", before + "b"):
        try:
            typing_loss(typed, wrong, before)
        except AssertionError:
            continue
        raise AssertionError(f"{wrong!r} was taken as before plus a prefix of the typed text")


# ---------------------------------------------------------------- the browser tests

def _tab(page):
    return page.get_by_role("tablist", name="Open files").get_by_role("tab", name=re.compile(r"main\.tex"),
                                                                       selected=True)


def _open_and_type(studio, edge_factory, tmp_path: Path, type_it):
    """Open a project with main.tex, click into it, go to its end and type with type_it(page) up to the kill point.
    Answers the Edge and what was typed; the editor holds exactly MAIN plus the typed text."""
    project = tmp_path / "paper"
    project.mkdir()
    (project / "main.tex").write_text(MAIN, encoding="utf-8", newline="\n")
    edge = edge_factory(studio.url)
    page = edge.page
    pick_folder(page, project)
    page.get_by_role("button", name="Open folder").first.click()
    page.get_by_role("tree").get_by_text("main.tex", exact=True).click()  # a project opens with no file open
    expect(_tab(page)).to_be_visible()
    expect(page.locator(".cm-content")).to_contain_text("Killed while typing.")
    assert editor_text(page) == MAIN

    page.locator(".cm-content").click()
    page.keyboard.press("Control+End")
    typed = type_it(page)
    assert editor_text(page) == MAIN + _text(typed)
    return edge, typed


def _restored(page) -> str:
    """The text of main.tex in a window that has just restored it, marked unsaved."""
    tab = _tab(page)
    expect(tab).to_contain_text("unsaved", timeout=RESTORE_MS)
    expect(page.locator(".cm-content")).to_contain_text("Killed while typing.")
    return editor_text(page)


def _measure(scenario: str, typed, restored: str) -> float:
    loss = typing_loss(typed, restored, MAIN)
    record_typing_loss(scenario, loss)
    assert loss <= TYPING_LOSS_LIMIT_S, f"{loss:.2f} s of typing lost when the {scenario} was killed"
    return loss


def test_kill_browser_while_typing(studio, edge_factory, tmp_path):
    edge, typed = _open_and_type(studio, edge_factory, tmp_path, type_to_the_worst_point)
    edge.kill()

    page = edge_factory(studio.url).page
    _measure("browser", typed, _restored(page))


def test_kill_both_while_typing(studio, edge_factory, tmp_path):
    """J6: a power cut. Both die at once; the next start restores the drafts with the crash notice."""
    edge, typed = _open_and_type(studio, edge_factory, tmp_path, type_to_the_worst_point)
    studio.kill()
    edge.kill()
    studio.restart()

    page = edge_factory(studio.url).page
    restored = _restored(page)
    notice = ("The app didn't close properly last time. Your unsaved work has been restored: 1 file, "
              "marked with a dot.")
    expect(page.get_by_text(notice)).to_be_visible()
    _measure("both", typed, restored)


def test_kill_backend_while_typing(studio, edge_factory, tmp_path):
    """The window lives: it keeps everything, offers the text, asks before closing, and reconnects."""
    edge, typed = _open_and_type(studio, edge_factory, tmp_path, lambda page: type_steadily(page, MIN_TYPING_S))
    page = edge.page
    studio.kill()
    typed += type_steadily(page, 2.0)
    assert editor_text(page) == MAIN + _text(typed)

    banner = page.get_by_text("Lost contact with the app")
    expect(banner).to_be_visible(timeout=DOWN_MS)
    copy = page.get_by_role("button", name="Copy unsaved text", exact=True)
    expect(copy).to_be_visible(timeout=RESCUE_MS)
    copy.click()
    expect(banner).to_contain_text("Copied 1 file.")
    clipboard = page.evaluate("() => navigator.clipboard.readText()")
    # On Windows the browser puts text on the clipboard with CRLF line ends, whatever the app wrote.
    assert clipboard.replace("\r\n", "\n") == "=== main.tex ===\n" + MAIN + _text(typed) + "\n"

    dialogs: list[str] = []
    page.on("dialog", lambda d: (dialogs.append(d.type), d.dismiss()))
    page.close(run_before_unload=True)
    deadline = time.monotonic() + 10
    while not dialogs:
        assert time.monotonic() < deadline, "closing the window asked nothing"
        page.wait_for_timeout(100)
    assert dialogs == ["beforeunload"]
    page.wait_for_timeout(1000)
    assert not page.is_closed()
    expect(banner).to_be_visible()

    studio.restart()
    expect(banner).to_have_count(0, timeout=RECONNECT_MS)
    # Reconnected, the window sends what it kept: everything typed must reach the restarted backend.
    expected = MAIN + _text(typed)
    stored = None
    c = studio.client()
    try:
        project = next(p for p in c.get(f"{studio.base}/api/v1/projects").json()
                       if Path(p["path"]) == tmp_path / "paper")
        deadline = time.monotonic() + RECONNECT_MS / 1000
        while stored != expected:
            assert time.monotonic() < deadline, f"the restarted backend's draft of main.tex is {stored!r}"
            page.wait_for_timeout(200)
            drafts = c.get(f"{studio.base}/api/v1/projects/{project['id']}/drafts").json()
            stored = next((d["content"] for d in drafts if d["path"] == "main.tex"), None)
    finally:
        c.close()
    edge.close()

    page = edge_factory(studio.url).page
    loss = _measure("backend", typed, _restored(page))
    assert loss == 0.0, f"{loss:.2f} s of typing lost although the window kept it all"


def test_kill_backend_while_unpacking_a_zip(studio, edge_factory, tmp_path):
    """The half-unpacked folder outlives the kill; the next start deletes it, and there is no project."""
    location = tmp_path / "imported"
    page = edge_factory(studio.url).page
    dialog = import_until_unpacking(page, tmp_path, location)
    studio.kill()
    expect(dialog.get_by_role("alert")).to_contain_text("The connection to MyLaTeX was lost during the import.")
    assert [p.name[:16] for p in location.iterdir()] == [".mylatex-import-"]

    studio.restart()
    wait_until_empty(location)
    c = studio.client()
    try:
        assert c.get(f"{studio.base}/api/v1/projects").json() == []
    finally:
        c.close()
    wait_until_empty(studio.data / "imports")
    expect(page.get_by_text("Lost contact with the app")).to_have_count(0, timeout=RECONNECT_MS)
    expect(dialog.get_by_role("button", name="Import", exact=True)).to_be_enabled()  # it can be tried again


def test_a_move_cut_short_is_named_until_dismissed(studio, edge_factory):
    """The window that was open during the crash names the move once the app runs again; dismissed, it stays away.
    (test_move_note.py kills a real move; here only its note is left.)"""
    page = edge_factory(studio.url).page
    expect(page.get_by_role("button", name="Import ZIP").first).to_be_visible()
    studio.kill()
    (studio.data / "moves").mkdir()
    note = studio.data / "moves" / "x.json"
    note.write_text('{"project": "Thesis", "items": [["a.png", "figures/a.png"]], "aside": []}', encoding="utf-8")
    studio.restart()
    banner = page.get_by_role("status").filter(has_text="MyLaTeX stopped while moving files in Thesis")
    expect(banner).to_contain_text("Check a.png → figures/a.png.", timeout=RECONNECT_MS)
    banner.get_by_role("button", name="Dismiss").click()
    expect(banner).to_have_count(0)
    wait_until_empty(studio.data / "moves")
    studio.restart()
    page.reload()
    expect(page.get_by_role("button", name="Import ZIP").first).to_be_visible()
    expect(banner).to_have_count(0)
