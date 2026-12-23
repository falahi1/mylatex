"""Browser tests: a real backend, and the installed Microsoft Edge driven through Playwright's sync API.

Each Edge is headless, with its own temporary profile under tmp_path. Kills reach only the processes whose
command line contains that profile's folder, never any other Edge on the machine.
"""
import hashlib
import json
import os
import subprocess
import time
import zipfile
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

from realserver import signed_in_client, start_server, stop_server

_HERE = Path(__file__).parent
KILL_TIMEOUT_S = 30  # a kill takes a few seconds here, longer when the whole suite loads the machine


def pytest_collection_modifyitems(config, items):
    """Every test in this folder drives a real Edge."""
    for item in items:
        if _HERE in Path(item.path).parents:
            item.add_marker(pytest.mark.browser)


# ---------------------------------------------------------------- typing-loss report

TYPING_LOSS_LIMIT_S = 6.0  # user decision 2026-12-11 (plan 6 spec 7.2); the goal stays "about 5 s"
_typing_lost: dict[str, float] = {}  # scenario -> seconds, in the order the tests ran


def record_typing_loss(scenario: str, seconds: float) -> None:
    """Keep a kill test's measured figure for the summary line at the end of the run."""
    _typing_lost[scenario] = seconds


def pytest_terminal_summary(terminalreporter):
    """Every run prints the typing lost in each kill scenario that ran, and adds it to the GitHub step summary."""
    if not _typing_lost:
        return
    figures = ", ".join(f"{scenario} {seconds:.1f} s" for scenario, seconds in _typing_lost.items())
    line = f"Typing lost when killed: {figures} (limit {TYPING_LOSS_LIMIT_S:.1f} s)"
    terminalreporter.write_line(line)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as f:
            f.write(line + "\n")


# ---------------------------------------------------------------- backend

class Studio:
    """A real `python -m studio` on root and data; started on creation."""

    def __init__(self, root: Path, data: Path):
        self.root, self.data = root, data
        self._proc = None
        self.url = self.base = ""
        self._start()

    def _start(self) -> None:
        self._proc, self.url = start_server(self.root, self.data)
        c, self.base = signed_in_client(self.url)  # waits until the server answers
        c.close()

    def kill(self) -> None:
        """Hard kill, like a crash."""
        if self._proc is not None:
            stop_server(self._proc)
            self._proc = None

    def restart(self) -> None:
        """Same root and data: the backend reuses last_port.txt and session.key, so an open window reconnects."""
        self.kill()
        self._start()

    def client(self) -> httpx.Client:
        """A signed-in HTTP client; the caller closes it."""
        return signed_in_client(self.url)[0]


@pytest.fixture
def studio(tmp_path):
    s = Studio(tmp_path / "app", tmp_path / "data")
    yield s
    s.kill()


# ---------------------------------------------------------------- Edge

def edge_pids(profile: Path) -> list[int]:
    """The msedge.exe processes whose command line contains this profile's folder."""
    cmd = ("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Select ProcessId,CommandLine "
           "| ConvertTo-Json")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                         errors="replace", timeout=60, check=True).stdout.strip()
    if not out:
        return []
    found = json.loads(out)
    if isinstance(found, dict):  # ConvertTo-Json gives a lone object for one process
        found = [found]
    return [p["ProcessId"] for p in found if str(profile) in (p["CommandLine"] or "")]


def _end(profile: Path, pids: list[int]) -> None:
    """taskkill /PID <pid> /T /F for each pid, in one call (the first takes the tree, so later ones may find their
    process gone); then wait until nothing runs on the profile."""
    subprocess.run(["taskkill", *[a for pid in pids for a in ("/PID", str(pid))], "/T", "/F"],
                   capture_output=True, check=False)
    deadline = time.monotonic() + KILL_TIMEOUT_S
    while edge_pids(profile):
        assert time.monotonic() < deadline, f"Edge on {profile} still running {KILL_TIMEOUT_S} s after the kill"
        time.sleep(0.2)


def kill_edge(profile: Path) -> int:
    """Kill the tree of every Edge process on this profile; return how many there were. Waits until they are gone."""
    pids = edge_pids(profile)
    assert pids, f"no Edge is running on {profile}"
    _end(profile, pids)
    return len(pids)


class Edge:
    """One headless Edge on its own profile, with one page."""

    def __init__(self, playwright, profile: Path, width: int, height: int, scale: float):
        self.profile = profile
        self.context = playwright.chromium.launch_persistent_context(
            str(profile), channel="msedge", headless=True,
            viewport={"width": round(width / scale), "height": round(height / scale)},
            device_scale_factor=scale, permissions=["clipboard-read", "clipboard-write"])
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()

    def kill(self) -> None:
        kill_edge(self.profile)

    def close(self) -> None:
        """Close the browser; anything left on this profile (or a browser already killed) is cleaned up."""
        try:
            self.context.close()
        except Exception:  # noqa: BLE001 - the browser may already be dead
            pass
        left = edge_pids(self.profile)
        if left:
            _end(self.profile, left)


@pytest.fixture
def edge_factory(tmp_path):
    """open_edge(url, width, height, scale): a new Edge on its own profile, at url. All are closed at teardown."""
    pw = sync_playwright().start()
    edges: list[Edge] = []

    def open_edge(url: str, width: int = 1366, height: int = 768, scale: float = 1.0) -> Edge:
        # The "-profile" suffix keeps one profile's folder from being a prefix of another's (edge-1, edge-10).
        edge = Edge(pw, tmp_path / f"edge-{len(edges) + 1}-profile", width, height, scale)
        edges.append(edge)
        edge.page.goto(url)
        return edge

    try:
        yield open_edge
    finally:
        try:
            for edge in edges:
                edge.close()
        finally:
            pw.stop()


# ---------------------------------------------------------------- page helpers

def pick_folder(page, path: Path) -> None:
    """Answer the app's folder dialog request with path, inside the browser: the Windows dialog never opens."""
    page.route("**/api/v1/dialog/folder", lambda route: route.fulfill(json={"path": str(path)}))


def editor_text(page) -> str:
    """The text of the editor's lines, as shown. An empty line holds only a <br>, whose innerText is "\\n"."""
    return "\n".join("" if t == "\n" else t for t in page.locator(".cm-content .cm-line").all_inner_texts())


def snapshot(folder: Path) -> dict[str, str]:
    """Relative path (with /) to the SHA-256 of every file under folder."""
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


# ---------------------------------------------------------------- importing a ZIP

MANY_FILES = 15_000  # Windows needs seconds to create so many, time enough to stop an import while it unpacks
REMOVE_TIMEOUT_S = 60


def make_zip(path: Path, files: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
    return path


def choose_zip(page, zip_path: Path, location: Path):
    """Choose a ZIP on the project list and return the dialog. Location is always filled in: it starts as the user's
    real folder."""
    page.get_by_label("Choose a ZIP to import").set_input_files(zip_path)
    dialog = page.get_by_role("dialog", name="Import ZIP")
    dialog.get_by_role("textbox", name="Location").fill(str(location))
    return dialog


def import_until_unpacking(page, tmp_path: Path, location: Path):
    """Import a ZIP of many files into the new folder `location`; return the dialog while files are being written."""
    location.mkdir()
    big = make_zip(tmp_path / "big.zip", {"main.tex": "\\documentclass{article}\n",
                                          **{f"data/{n}.txt": "x" for n in range(MANY_FILES)}})
    dialog = choose_zip(page, big, location)
    dialog.get_by_role("button", name="Import", exact=True).click()
    expect(dialog.get_by_role("status")).to_have_text("Unpacking…", timeout=30_000)
    deadline = time.monotonic() + 10  # the stage is told just before the first file is written
    while not list(location.glob(".mylatex-import-*/main.tex")):
        assert time.monotonic() < deadline, f"nothing is being unpacked: {list(location.iterdir())}"
        time.sleep(0.05)
    return dialog


def wait_until_empty(folder: Path) -> None:
    deadline = time.monotonic() + REMOVE_TIMEOUT_S
    while left := list(folder.iterdir()):
        assert time.monotonic() < deadline, f"still there after {REMOVE_TIMEOUT_S} s: {left}"
        time.sleep(0.2)
