import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { events } from "../api/events";
import { useEditor } from "../stores/editor";
import { useConnection } from "../stores/connection";
import { useNotices } from "../screens/Notices";
import { agentRoutes, editorView, editRequest, textFile } from "../test/agent";
import { renderEditor } from "../test/editor";
import { fakeEvents } from "../test/socket";
import { lineHunks } from "./outside";
import { useAgent } from "./store";

beforeEach(() => {
  useConnection.getState().reportSuccess();
  useAgent.setState({ outside: [] });
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 10, 29, 14, 32));
});
afterEach(() => {
  cleanup();
  events.disconnect();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const LABEL = "Changed by another program";
const bars = () => screen.queryAllByRole("group", { name: LABEL });
const tinted = () => [...document.querySelectorAll("#editor-panel .cm-line.cm-agent-line")].map((l) => l.textContent);

async function setup(main: string, extra: Record<string, unknown> = {}) {
  let disk = textFile("main.tex", main);
  const { emit } = fakeEvents();
  const r = renderEditor({ routes: agentRoutes(main, { "GET /projects/p1/file?path=main.tex": () => disk, ...extra }) });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  const outside = async (text: string, hash = "h2") => {
    disk = textFile("main.tex", text, hash);
    act(() => emit("file.changed", { project_id: "p1", path: "main.tex", hash, change: "modified" }));
    await waitFor(() => expect(useEditor.getState().tabs[0].text).toBe(text));
  };
  return { ...r, emit, outside };
}

test("line diff: one hunk per changed run, insertions and deletions included", () => {
  const split = (s: string) => s.split(/(?<=\n)/).filter(Boolean);
  const hunks = (a: string, b: string) => lineHunks(split(a), split(b));
  expect(hunks("a\nb\nc\n", "a\nb\nc\n")).toEqual([]);
  expect(hunks("a\nb\nc\nd\ne\n", "a\nX\nc\nd\nY\nZ\n")).toEqual([
    { oldFrom: 1, oldTo: 2, newFrom: 1, newTo: 2 },
    { oldFrom: 4, oldTo: 5, newFrom: 4, newTo: 6 },
  ]);
  expect(hunks("a\nb\nc\n", "a\nc\n")).toEqual([{ oldFrom: 1, oldTo: 2, newFrom: 1, newTo: 1 }]);
});

test("outside change to a clean tab is marked", async () => {
  const { outside } = await setup("a\nb\nc\nd\ne\n");
  await outside("a\nX\nc\nd\nY\nZ\n");
  await waitFor(() => expect(bars()).toHaveLength(2));
  expect(bars()[0]).toHaveTextContent("Changed by another program · 1 line · 14:32");
  expect(bars()[1]).toHaveTextContent("Changed by another program · 2 lines · 14:32");
  expect(within(bars()[0]).getByText(LABEL)).toHaveStyle({ color: "var(--agent-other)" });
  expect(tinted()).toEqual(["X", "Y", "Z"]);
  // Reloaded, not unsaved; the Changes tab's list (backend changes) does not hold them.
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "a\nX\nc\nd\nY\nZ\n", unsaved: false, diskChanged: false });
  expect(useAgent.getState().changes).toEqual([]);
});

test("Keep removes the mark and leaves the text", async () => {
  const user = userEvent.setup();
  const { api, outside } = await setup("a\nb\nc\n");
  await outside("a\nB\nc\n");
  await user.click(within((await screen.findAllByRole("group", { name: LABEL }))[0]).getByRole("button", { name: "Keep" }));
  expect(bars()).toEqual([]);
  expect(tinted()).toEqual([]);
  expect(editorView().state.doc.toString()).toBe("a\nB\nc\n");
  expect(api.keys().filter((k) => k.includes("/agent-ui/changes"))).toEqual([]);
});

test("undo of an outside change restores the old text as unsaved", async () => {
  const user = userEvent.setup();
  const { api, outside } = await setup("a\nb\nc\nd\ne\n");
  await outside("a\nX\nc\nd\nY\nZ\n");
  await waitFor(() => expect(bars()).toHaveLength(2));
  await user.click(within(bars()[1]).getByRole("button", { name: "Undo" }));
  expect(editorView().state.doc.toString()).toBe("a\nX\nc\nd\ne\n");
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "a\nX\nc\nd\ne\n", unsaved: true });
  expect(bars()).toHaveLength(1); // the other block stays
  expect(tinted()).toEqual(["X"]);
  await user.click(within(bars()[0]).getByRole("button", { name: "Undo" }));
  expect(editorView().state.doc.toString()).toBe("a\nb\nc\nd\ne\n");
  expect(bars()).toEqual([]);
  expect(api.keys().filter((k) => k.includes("/agent-ui/changes"))).toEqual([]);
});

test("a deleted run is marked on the line after it and Undo brings it back", async () => {
  const user = userEvent.setup();
  const { outside } = await setup("a\nb\nc\n");
  await outside("a\nc\n");
  await waitFor(() => expect(bars()).toHaveLength(1));
  expect(tinted()).toEqual(["c"]);
  await user.click(within(bars()[0]).getByRole("button", { name: "Undo" }));
  expect(editorView().state.doc.toString()).toBe("a\nb\nc\n");
});

test("outside change to a dirty tab still opens the conflict view", async () => {
  const { emit } = await setup("a\nb\nc\n");
  act(() => useEditor.getState().setText("main.tex", "a\nmine\nc\n"));
  act(() => emit("file.changed", { project_id: "p1", path: "main.tex", hash: "h2", change: "modified" }));
  await waitFor(() => expect(useEditor.getState().tabs[0].diskChanged).toBe(true));
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "a\nmine\nc\n", unsaved: true });
  expect(bars()).toEqual([]);
  expect(useAgent.getState().outside).toEqual([]);
});

test("a tab that is not open is not marked, and closing a tab drops its marks", async () => {
  const { outside } = await setup("a\nb\nc\n");
  await outside("a\nB\nc\n");
  await waitFor(() => expect(useAgent.getState().outside).toHaveLength(1));
  await act(() => useEditor.getState().close("main.tex"));
  expect(useAgent.getState().outside).toEqual([]);
});

test("inserted lines in the middle of a file are marked; Undo removes exactly them; Keep clears", async () => {
  const user = userEvent.setup();
  const { outside } = await setup("a\nb\nc\n");
  await outside("a\nb\nNEW1\nNEW2\nc\n");
  await waitFor(() => expect(bars()).toHaveLength(1));
  expect(tinted()).toEqual(["NEW1", "NEW2"]);
  expect(bars()[0]).toHaveTextContent("Changed by another program · 2 lines");
  await user.click(within(bars()[0]).getByRole("button", { name: "Undo" }));
  expect(editorView().state.doc.toString()).toBe("a\nb\nc\n");
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "a\nb\nc\n", unsaved: true });
  expect(bars()).toEqual([]);
});

test("Keep on inserted lines clears the mark and keeps them", async () => {
  const user = userEvent.setup();
  const { outside } = await setup("a\nb\nc\n");
  await outside("a\nb\nX\nc\n");
  await waitFor(() => expect(bars()).toHaveLength(1));
  await user.click(within(bars()[0]).getByRole("button", { name: "Keep" }));
  expect(bars()).toEqual([]);
  expect(editorView().state.doc.toString()).toBe("a\nb\nX\nc\n");
});

test("two deletions with one common line between, the second at the end, make one bar", async () => {
  const user = userEvent.setup();
  const { outside } = await setup("a\nb\nc\nd\n");
  await outside("a\nc\n");
  await waitFor(() => expect(bars()).toHaveLength(1));
  expect(tinted()).toEqual(["c"]);
  await user.click(within(bars()[0]).getByRole("button", { name: "Undo" }));
  expect(editorView().state.doc.toString()).toBe("a\nb\nc\nd\n");
});

test("a second outside save replaces the marks: no overlapping bars, Undo cannot clobber newer text", async () => {
  const user = userEvent.setup();
  const { outside } = await setup("a\nb\nc\n");
  await outside("a\nB\nc\n");
  await waitFor(() => expect(bars()).toHaveLength(1));
  await outside("a\nBB\nc\n", "h3"); // over the lines the first save marked
  await waitFor(() => expect(tinted()).toEqual(["BB"]));
  expect(bars()).toHaveLength(1);
  expect(useAgent.getState().outside).toHaveLength(1);
  await user.click(within(bars()[0]).getByRole("button", { name: "Undo" }));
  expect(editorView().state.doc.toString()).toBe("a\nB\nc\n"); // what the user saw before the second save
});

test("a second outside save elsewhere in the file leaves only the new block", async () => {
  const { outside } = await setup("a\nb\nc\n");
  await outside("a\nB\nc\n");
  await waitFor(() => expect(bars()).toHaveLength(1));
  await outside("a\nB\nC\n", "h3");
  await waitFor(() => expect(tinted()).toEqual(["C"]));
  expect(bars()).toHaveLength(1);
});

test("an outside change over a pending agent block leaves one bar there: the agent's", async () => {
  const { emit, outside } = await setup("a\nb\nc\n", { "PUT /projects/p1/file": { hash: "h2", history_id: "x" } });
  act(() => emit("agent.edit_request", editRequest()));
  await screen.findByRole("group", { name: "Change by Claude" });
  await act(() => useEditor.getState().save("main.tex"));
  await outside("a\nZ\nB2\nc\n", "h3");
  await waitFor(() => expect(editorView().state.doc.toString()).toBe("a\nZ\nB2\nc\n"));
  expect(screen.queryAllByRole("group", { name: /^Change by Claude/ })).toHaveLength(1);
  expect(bars()).toEqual([]);
  expect(useAgent.getState().outside).toEqual([]);
});

test("an outside change over a pending agent block says so, once per outside change", async () => {
  useNotices.setState({ items: [] });
  const { emit, outside } = await setup("a\nb\nc\n", { "PUT /projects/p1/file": { hash: "h2", history_id: "x" } });
  act(() => emit("agent.edit_request", editRequest()));
  await screen.findByRole("group", { name: "Change by Claude" });
  await act(() => useEditor.getState().save("main.tex"));
  await outside("a\nZ\nB2\nc\n", "h3");
  await waitFor(() => expect(useNotices.getState().items).toHaveLength(1));
  expect(useNotices.getState().items[0].text).toBe("main.tex was changed by another program; Claude's pending change there may no longer undo.");
  // Elsewhere in the file: no agent block under it, no notice.
  await outside("a\nZ\nB2\nC\n", "h4");
  await waitFor(() => expect(bars()).toHaveLength(1));
  expect(useNotices.getState().items).toHaveLength(1);
});

test("an agent's block over another program's mark replaces it: one bar, the agent's", async () => {
  const { emit, outside } = await setup("a\nb\nc\n");
  await outside("a\nB\nc\n");
  await waitFor(() => expect(bars()).toHaveLength(1));
  act(() => emit("agent.edit_request", editRequest({ old: "B\n", new: "B2\n" })));
  await screen.findByRole("group", { name: "Change by Claude" });
  expect(bars()).toEqual([]);
  expect(screen.getAllByRole("group", { name: /^Change by / })).toHaveLength(1);
  expect(tinted()).toEqual(["B2"]);
  expect(useAgent.getState().outside).toEqual([]);
});

test("an agent's change on disk to a clean open tab reads the file again and shows the agent's bar", async () => {
  let disk = textFile("main.tex", "a\nb\nc\n");
  let listed: unknown[] = [];
  const { emit } = await setup("a\nb\nc\n", { "GET /projects/p1/file?path=main.tex": () => disk, "GET /agent-ui/p1/changes": () => listed });
  // Studio wrote it (no window had it open as far as the backend knew): the watcher says nothing of its own writes.
  disk = textFile("main.tex", "a\nB\nc\n", "h2");
  listed = [
    {
      id: "c7", project_id: "p1", path: "main.tex", session_id: "s", label: "Claude", colour: "agent-claude", reason: "cap b",
      created_at: "2026-11-29T13:32:00Z", before_text: "b\n", after_text: "B\n", start_line: 2, end_line: 2,
      occurrences: 1, occurrence: 0, state: "pending",
    },
  ];
  act(() =>
    emit("agent.change", { change_id: "c7", project_id: "p1", path: "main.tex", label: "Claude", colour: "agent-claude", reason: "cap b", start_line: 2, end_line: 2 }),
  );
  await waitFor(() => expect(editorView().state.doc.toString()).toBe("a\nB\nc\n"));
  await screen.findByRole("group", { name: "Change by Claude" });
  await waitFor(() => expect(bars()).toEqual([]));
  expect(useAgent.getState().outside).toEqual([]);
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "a\nB\nc\n", unsaved: false, baseHash: "h2" });
});

test("Studio's own save, a history restore, a re-read with the same hash and a tab with a draft make no outside marks", async () => {
  let emitRef: (type: string, p: Record<string, unknown>) => void = () => {};
  const own = (hash: string) => () => {
    emitRef("file.changed", { project_id: "p1", path: "main.tex", hash, change: "modified" }); // before the answer, as the watcher can
    return { hash, history_id: "x" };
  };
  let disk = textFile("main.tex", "a\nb\nc\n");
  const { emit } = await setup("a\nb\nc\n", {
    "GET /projects/p1/file?path=main.tex": () => disk,
    "PUT /projects/p1/file": own("h2"),
    "GET /projects/p1/history/e1": { content: "old\n", encoding: "utf-8", eol: "lf", created_at: "2026-11-29T10:00:00Z" },
    "POST /projects/p1/history/e1/restore": own("h3"),
  });
  emitRef = emit;
  const none = () => {
    expect(useAgent.getState().outside).toEqual([]);
    expect(bars()).toEqual([]);
  };

  act(() => useEditor.getState().setText("main.tex", "a\nmine\nc\n"));
  expect(await act(() => useEditor.getState().save("main.tex"))).toBe("saved");
  await act(async () => {});
  none();

  await act(() => useEditor.getState().viewVersion("main.tex", "e1"));
  await act(() => useEditor.getState().restoreVersion("main.tex"));
  await waitFor(() => expect(useEditor.getState().tabs[0].text).toBe("old\n"));
  await act(async () => {});
  none();

  // Reconnect: the file is read again, its hash is the tab's.
  disk = textFile("main.tex", "old\n", "h3");
  useConnection.setState({ state: "down" });
  act(() => useConnection.getState().reportSuccess());
  await act(async () => {});
  none();
});

test("a tab restored with a draft keeps it when the file changes, and is not marked", async () => {
  const { emit } = await setup("a\nb\nc\n", {
    "GET /projects/p1/drafts": [{ path: "main.tex", content: "a\ndraft\nc\n", base_hash: "h1", encoding: "utf-8", eol: "lf", saved_at: "2026-11-29T10:00:00Z" }],
  });
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "a\ndraft\nc\n", unsaved: true });
  act(() => emit("file.changed", { project_id: "p1", path: "main.tex", hash: "h2", change: "modified" }));
  await act(async () => {});
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "a\ndraft\nc\n", unsaved: true, diskChanged: true });
  expect(useAgent.getState().outside).toEqual([]);
  expect(bars()).toEqual([]);
});
