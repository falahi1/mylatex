"""Two pending agent changes next to the same line, in a real Edge against a real backend (0.3.2)."""
import httpx
from playwright.sync_api import expect

from ui.conftest import editor_text, pick_folder

END = "\\end{document}"
TEXT = f"\\documentclass{{article}}\n\\begin{{document}}\nHello.\n{END}\n"


def test_two_additions_before_the_same_line_can_be_kept_and_undone(studio, edge_factory, tmp_path):
    project = tmp_path / "Report"
    project.mkdir()
    (project / "main.tex").write_text(TEXT, encoding="utf-8", newline="\n")
    page = edge_factory(studio.url).page
    pick_folder(page, project)
    page.get_by_role("button", name="Open folder").first.click()
    page.get_by_role("tree").get_by_text("main.tex", exact=True).click()
    expect(page.locator(".cm-content")).to_contain_text("Hello.")

    key = (studio.data / "agent.key").read_text(encoding="ascii").strip()
    with httpx.Client(base_url=studio.base, headers={"X-Studio-Agent-Token": key}, timeout=30) as agent:
        r = agent.post("/api/v1/agent/sessions", json={"client_name": "claude", "cwd": str(project)})
        assert r.status_code == 200, r.text
        sid = r.json()["session_id"]

        def add(text):
            r = agent.post(f"/api/v1/agent/{sid}/edit",
                           json={"path": "main.tex", "old": END, "new": f"{text}\n{END}", "reason": text.lower()})
            assert r.status_code == 200 and r.json()["applied"] is True, r.text

        bars = page.get_by_role("group", name="Change by Claude")
        for text in ("First", "Second", "Third"):  # none of them kept or undone yet
            add(text)
        expect(bars).to_have_count(3)
        bars.filter(has_text="first").get_by_role("button", name="Undo").click()
        expect(bars).to_have_count(2)
        bars.filter(has_text="second").get_by_role("button", name="Keep").click()
        expect(bars).to_have_count(1)
        bars.filter(has_text="third").get_by_role("button", name="Undo").click()
        expect(bars).to_have_count(0)
        assert editor_text(page).strip() == \
            TEXT.replace(END, f"Second\n{END}").strip()
        assert agent.get(f"/api/v1/agent/{sid}/pending").json()["text"] == "No pending changes."
