"""Kill tests (J6): hard-kill the backend, the browser or both while a real Edge types steadily, restart, and measure
how much typing was lost (plan 6 spec 7.2; workflow design 6.1 to 6.6).

The loss is the time from the last character typed to the last one that came back; above 6.0 s fails. The editor gets
only lowercase letters and spaces, so nothing is auto-paired or indented and the restored text can be compared exactly.
"""
import random
import re
import time
from pathlib import Path

from playwright.sync_api import expect

from ui.conftest import TYPING_LOSS_LIMIT_S, editor_text, pick_folder, record_typing_loss

CYCLE = "abcdefghij klmnopqrst "
MAIN = "\\documentclass{article}\n\\begin{document}\nKilled while typing.\n\\end{document}\n"

# Kill points: between 8 and 18 s of typing, the same every run.
_rng = random.Random(6)
KILL_AFTER_S = {scenario: _rng.uniform(8.0, 18.0) for scenario in ("browser", "both", "backend")}

DOWN_MS = 15_000  # the window calls the backend down after the socket closes and two pings fail (about 2 s)
RESCUE_MS = 35_000  # Copy unsaved text appears 30 s after the down banner (RESCUE_AFTER_MS)
RECONNECT_MS = 30_000
RESTORE_MS = 30_000


def type_steadily(page, seconds: float, rate_hz: float = 10.0) -> list[tuple[str, float]]:
    """Type CYCLE over and over, one character every 1/rate_hz s, for `seconds`; each character with the
    time.monotonic() just after it was typed."""
    typed: list[tuple[str, float]] = []
    start = time.monotonic()
    while len(typed) / rate_hz < seconds:
        wait = start + len(typed) / rate_hz - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        ch = CYCLE[len(typed) % len(CYCLE)]
        page.keyboard.type(ch)
        typed.append((ch, time.monotonic()))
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


def _open_and_type(studio, edge_factory, tmp_path: Path, scenario: str):
    """Open a project with main.tex, click into it, go to its end and type until this scenario's kill point.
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
    typed = type_steadily(page, KILL_AFTER_S[scenario])
    assert editor_text(page) == MAIN + _text(typed)
    return edge, typed


def _restored(page) -> str:
    """The text of main.tex in a window that has just restored it, marked unsaved."""
    tab = _tab(page)
    expect(tab).to_contain_text("unsaved", timeout=RESTORE_MS)
    expect(page.locator(".cm-content")).to_contain_text("Killed while typing.")
    return editor_text(page)


def _measure(scenario: str, typed, restored: str) -> None:
    loss = typing_loss(typed, restored, MAIN)
    record_typing_loss(scenario, loss)
    assert loss <= TYPING_LOSS_LIMIT_S, f"{loss:.2f} s of typing lost when the {scenario} was killed"


def test_kill_browser_while_typing(studio, edge_factory, tmp_path):
    edge, typed = _open_and_type(studio, edge_factory, tmp_path, "browser")
    # The kill lands about a second after the last key (edge.kill() first looks up the Edge's processes), when the
    # 1 s idle send would already have stored everything typed. So the window's requests stop here, at the kill
    # point; one already on its way still lands, as it might in a real crash.
    edge.page.route("**/api/**", lambda route: route.abort())
    edge.kill()

    page = edge_factory(studio.url).page
    _measure("browser", typed, _restored(page))


def test_kill_both_while_typing(studio, edge_factory, tmp_path):
    """J6: a power cut. Both die at once; the next start restores the drafts with the crash notice."""
    edge, typed = _open_and_type(studio, edge_factory, tmp_path, "both")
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
    edge, typed = _open_and_type(studio, edge_factory, tmp_path, "backend")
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
    page.wait_for_timeout(2000)
    edge.close()

    page = edge_factory(studio.url).page
    _measure("backend", typed, _restored(page))
