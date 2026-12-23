import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { useConnection } from "../../stores/connection";
import { useEditor, type Tab } from "../../stores/editor";
import { newTabId } from "../../stores/editorShared";
import { renderEditor } from "../../test/editor";

const NOW = new Date(2026, 10, 19, 15, 0);
const at = (...parts: [number, number, number, number, number]) => new Date(...parts).toISOString();
const entry = (id: string, created_at: string, size: number) => ({ id, rel_path: "results.tex", size, created_at, reason: "save" });
const ENTRIES = [
  entry("e1", at(2026, 10, 19, 13, 40), 2048),
  entry("e2", at(2026, 10, 19, 9, 5), 900),
  entry("e3", at(2026, 10, 18, 17, 42), 1536),
  entry("e4", at(2026, 10, 3, 21, 15), 12_800),
];
const version = (content: string, created_at = ENTRIES[0].created_at) => ({ content, encoding: "utf-8", eol: "lf", warnings: [], created_at });
const conflict409 = () => new Response(JSON.stringify({ code: "conflict", message: "File changed on disk" }), { status: 409 });
const file = (content: string, hash: string) => ({ path: "results.tex", content, hash, encoding: "utf-8", eol: "lf", warnings: [] });

const tab = (over: Partial<Tab> = {}): Tab => ({
  id: newTabId(),
  path: "results.tex",
  text: "new text\n",
  baseHash: "h1",
  encoding: "utf-8",
  eol: "lf",
  unsaved: false,
  diskChanged: false,
  state: "normal",
  cursor: { line: 1, column: 1 },
  scrollTop: 0,
  ...over,
});
const current = () => useEditor.getState().tabs[0];

beforeEach(() => {
  useConnection.getState().reportSuccess();
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** Renders the editor with `results.tex` open and the History tab chosen. */
async function openHistory(routes: Record<string, unknown> = {}, over: Partial<Tab> = {}) {
  const user = userEvent.setup();
  const r = renderEditor({
    routes: { "GET /projects/p1/history?path=results.tex": ENTRIES, "GET /projects/p1/history/e1": version("old text\n"), ...routes },
  });
  await screen.findByRole("region", { name: "Editor" });
  act(() => useEditor.setState({ tabs: [tab(over)], active: "results.tex" }));
  await user.click(screen.getByRole("tab", { name: "History" }));
  return { user, ...r };
}

test("history: versions grouped by day with size, newest first", async () => {
  await openHistory();
  const panel = screen.getByRole("tabpanel", { name: "History" });
  await within(panel).findByRole("heading", { name: "Today" });
  const days = within(panel).getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
  expect(days[0]).toBe("Today");
  expect(days[1]).toBe("Yesterday");
  expect(days[2]).toMatch(/Nov/);
  const rows = within(panel).getAllByRole("button").map((b) => b.textContent);
  expect(rows).toEqual(["Current file", "13:40 2.0 KB", "09:05 900 B", "17:42 1.5 KB", "21:15 13 KB"]);
});

test("history: versions saved in the same minute show seconds; others show hours and minutes", async () => {
  const sec = (...parts: [number, number, number, number, number, number]) => new Date(...parts).toISOString();
  await openHistory({
    "GET /projects/p1/history?path=results.tex": [
      entry("s1", sec(2026, 10, 19, 13, 40, 52), 100),
      entry("s2", sec(2026, 10, 19, 13, 40, 5), 100),
      entry("s3", sec(2026, 10, 19, 13, 12, 0), 100),
    ],
  });
  const panel = screen.getByRole("tabpanel", { name: "History" });
  await within(panel).findByRole("heading", { name: "Today" });
  const times = Array.from(panel.querySelectorAll("li button span:first-child")).map((s) => s.textContent);
  expect(times).toEqual(["13:40:52", "13:40:05", "13:12"]);
});

test("history: viewing a version is read-only with the header copy", async () => {
  const { user } = await openHistory();
  await user.click(await screen.findByRole("button", { name: /13:40/ }));
  const view = await screen.findByRole("region", { name: "Viewing results.tex as saved before today 13:40" });
  expect(current()).toMatchObject({ state: "history", history: { entryId: "e1" } });
  const code = view.querySelector(".cm-content");
  expect(code?.textContent).toBe("old text");
  expect(code).toHaveAttribute("aria-readonly", "true");
  expect(within(view).getByRole("button", { name: "Restore this version" })).toBeInTheDocument();
  expect(within(view).getByRole("button", { name: "Copy text" })).toBeInTheDocument();
  await user.click(within(view).getByRole("button", { name: "Back to current" }));
  expect(current()).toMatchObject({ state: "normal", text: "new text\n" });
  expect(screen.queryByRole("region", { name: /Viewing/ })).not.toBeInTheDocument();
});

test("history: Back to current puts the focus in the editor", async () => {
  const { user } = await openHistory();
  await user.click(await screen.findByRole("button", { name: /13:40/ }));
  const view = await screen.findByRole("region", { name: /Viewing results\.tex/ });
  await user.click(within(view).getByRole("button", { name: "Back to current" }));
  expect(screen.getByRole("textbox", { name: "Text of results.tex" })).toHaveFocus();
});

test("history: Copy text puts the old version on the clipboard", async () => {
  const { user } = await openHistory();
  const writeText = vi.fn(async () => {});
  vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } }); // after userEvent.setup(), which installs its own
  await user.click(await screen.findByRole("button", { name: /13:40/ }));
  await user.click(await screen.findByRole("button", { name: "Copy text" }));
  expect(writeText).toHaveBeenCalledWith("old text\n");
  expect(await screen.findByText("Copied to the clipboard")).toBeInTheDocument();
});

test("history: restore saves with the current base hash and refreshes the tab", async () => {
  const { user, api } = await openHistory({ "POST /projects/p1/history/e1/restore": { hash: "h2", history_id: "e9" } });
  await user.click(await screen.findByRole("button", { name: /13:40/ }));
  await user.click(await screen.findByRole("button", { name: "Restore this version" }));
  await waitFor(() => expect(current()).toMatchObject({ state: "normal", text: "old text\n", baseHash: "h2", unsaved: false }));
  expect(api.calls.find((c) => c.key === "POST /projects/p1/history/e1/restore")?.body).toEqual({ base_hash: "h1" });
  // The list is read again: the text it replaced is a new version.
  await waitFor(() => expect(api.keys().filter((k) => k === "GET /projects/p1/history?path=results.tex")).toHaveLength(2));
  expect(screen.queryByRole("region", { name: /Viewing/ })).not.toBeInTheDocument();
});

test("history restore with unsaved edits asks first", async () => {
  const { user, api } = await openHistory(
    { "POST /projects/p1/history/e1/restore": { hash: "h2", history_id: "e9" }, "PUT /projects/p1/draft": undefined },
    { text: "my edits\n", unsaved: true },
  );
  await user.click(await screen.findByRole("button", { name: /13:40/ }));
  await user.click(await screen.findByRole("button", { name: "Restore this version" }));
  let dialog = screen.getByRole("dialog", { name: "Restore this version" });
  expect(within(dialog).getByText(/Your unsaved edits stay as a draft/)).toBeInTheDocument();
  // Cancel is the default and does nothing.
  expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
  await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(api.keys().filter((k) => k.startsWith("POST /projects"))).toEqual([]); // (the window's agent-ui announcements aside)
  expect(current()).toMatchObject({ state: "history", text: "my edits\n", unsaved: true });

  await user.click(screen.getByRole("button", { name: "Restore this version" }));
  dialog = screen.getByRole("dialog", { name: "Restore this version" });
  await user.click(within(dialog).getByRole("button", { name: "Restore anyway" }));
  await waitFor(() => expect(current()).toMatchObject({ state: "normal", baseHash: "h2" }));
  // The edits are still there, unsaved, and their draft goes again with the new base hash.
  expect(current()).toMatchObject({ text: "my edits\n", unsaved: true });
  await waitFor(() => expect(api.keys()).toContain("PUT /projects/p1/draft"), { timeout: 3000 });
  expect(api.calls.find((c) => c.key === "PUT /projects/p1/draft")?.body).toMatchObject({ content: "my edits\n", base_hash: "h2" });
});

test("history: restore conflict opens the conflict view", async () => {
  const { user } = await openHistory({
    "POST /projects/p1/history/e1/restore": conflict409,
    "GET /projects/p1/file?path=results.tex": file("on disk\n", "h-disk"),
  });
  await user.click(await screen.findByRole("button", { name: /13:40/ }));
  await user.click(await screen.findByRole("button", { name: "Restore this version" }));
  expect(await screen.findByRole("heading", { name: "results.tex changed outside the app" })).toBeInTheDocument();
  expect(current().state).toBe("conflict");
});

test("history: a reconnect while viewing a version shows the current file again; no version is marked current", async () => {
  const { user } = await openHistory({ "GET /projects/p1/file?path=results.tex": file("new text\n", "h1") });
  await user.click(await screen.findByRole("button", { name: /13:40/ }));
  await screen.findByRole("region", { name: /Viewing results\.tex/ });
  await act(async () => useConnection.setState({ state: "reconnecting" }));
  await act(async () => useConnection.setState({ state: "connected" }));
  await waitFor(() => expect(current().state).toBe("normal"));
  expect(current().history).toBeUndefined();
  expect(screen.getByRole("button", { name: /13:40/ })).toHaveAttribute("aria-current", "false");
  expect(screen.getByRole("button", { name: "Current file" })).toHaveAttribute("aria-current", "true");
});

test("history: a tab closed while viewing a version reopens on its current text", async () => {
  const { user } = await openHistory({ "GET /projects/p1/file?path=results.tex": file("new text\n", "h1") }, { text: "mine\n", unsaved: true });
  await user.click(await screen.findByRole("button", { name: /13:40/ }));
  await waitFor(() => expect(current().state).toBe("history"));
  act(() => useEditor.getState().close("results.tex"));
  await act(() => useEditor.getState().open("results.tex"));
  expect(current()).toMatchObject({ state: "normal", text: "mine\n", unsaved: true });
  expect(current().history).toBeUndefined();
});

test("history: Ctrl+S while viewing a version saves the tab's own text, not the version", async () => {
  const { user, api } = await openHistory({ "PUT /projects/p1/file": { hash: "h2", history_id: "e9" } }, { text: "mine\n", unsaved: true });
  await user.click(await screen.findByRole("button", { name: /13:40/ }));
  await waitFor(() => expect(current().state).toBe("history"));
  await act(async () => void (await useEditor.getState().save("results.tex")));
  expect(api.calls.find((c) => c.key === "PUT /projects/p1/file")?.body).toMatchObject({ content: "mine\n", base_hash: "h1" });
  expect(current()).toMatchObject({ text: "mine\n", baseHash: "h2", unsaved: false });
});

test("history: empty state for a file with no saved versions", async () => {
  await openHistory({ "GET /projects/p1/history?path=results.tex": [] });
  expect(await screen.findByText("No earlier versions of results.tex yet. One is kept each time you save it.")).toBeInTheDocument();
});
