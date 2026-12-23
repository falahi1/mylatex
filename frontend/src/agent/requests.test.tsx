import { afterEach, beforeEach, expect, onTestFinished, test, vi } from "vitest";
import { act, cleanup, screen, waitFor } from "@testing-library/react";
import { events } from "../api/events";
import { flushDrafts, useEditor } from "../stores/editor";
import { useNotices } from "../screens/Notices";
import { useConnection } from "../stores/connection";
import { agentRoutes, editorView, editRequest, textFile } from "../test/agent";
import { renderEditor } from "../test/editor";
import { mockApi } from "../test/mockApi";
import { fakeEvents } from "../test/socket";
import { startAgentWindow, windowId } from "./requests";
import { useAgent } from "./store";

beforeEach(() => {
  useConnection.getState().reportSuccess();
  useNotices.setState({ items: [] });
});
afterEach(() => {
  cleanup();
  events.disconnect();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const answerOf = (api: ReturnType<typeof mockApi>, id = "r1") => api.calls.find((c) => c.key === `POST /agent-ui/requests/${id}/answer`)?.body;

async function openMain(main?: string) {
  const { emit } = fakeEvents();
  const view = renderEditor({ routes: agentRoutes(main) });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  return { ...view, emit };
}

test("agent edit applies to the live buffer of a dirty tab", async () => {
  const { api, emit } = await openMain();
  const view = editorView();
  // The user is typing: unsaved text, cursor after it.
  act(() => view.dispatch({ changes: { from: 0, insert: "typed " }, selection: { anchor: 6 }, userEvent: "input.type" }));
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "typed a\nb\nc\n", unsaved: true });

  act(() => emit("agent.edit_request", editRequest()));
  await waitFor(() => expect(answerOf(api)).toBeDefined());
  expect(answerOf(api)).toEqual({
    window_id: windowId(),
    applied: true,
    before_text: "b\n",
    after_text: "B1\nB2\n",
    start_line: 2,
    end_line: 3,
    occurrences: 1,
    occurrence: 0,
  });
  // Applied to the buffer as an ordinary unsaved edit: the user's typing stays, the cursor too; nothing on disk.
  expect(view.state.doc.toString()).toBe("typed a\nB1\nB2\nc\n");
  expect(view.state.selection.main.head).toBe(6);
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "typed a\nB1\nB2\nc\n", unsaved: true });
  expect(api.keys()).not.toContain("PUT /projects/p1/file");
  await act(() => flushDrafts());
  expect(api.calls.filter((c) => c.key === "PUT /projects/p1/draft").at(-1)?.body).toMatchObject({ content: "typed a\nB1\nB2\nc\n" });
  expect(useAgent.getState().changes.map((c) => [c.id, c.label, c.before_text])).toEqual([["c1", "Claude", "b\n"]]);
});

test.each([
  ["not found", "zzz"],
  ["found twice", "\n"],
])("edit %s once answers not applied", async (_why, old) => {
  const { api, emit } = await openMain();
  act(() => emit("agent.edit_request", editRequest({ old })));
  await waitFor(() => expect(answerOf(api)).toEqual({ window_id: windowId(), applied: false }));
  expect(editorView().state.doc.toString()).toBe("a\nb\nc\n");
  expect(useEditor.getState().tabs[0].unsaved).toBe(false);
  expect(useAgent.getState().changes).toEqual([]);
});

const notTaken = () => new Response(JSON.stringify({ accepted: false }), { status: 409 });

async function openWith(routes: Record<string, unknown>, main?: string) {
  const { emit } = fakeEvents();
  const view = renderEditor({ routes: agentRoutes(main, routes) });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  return { ...view, emit };
}

test("an applied edit the backend didn't take (too late) is taken back", async () => {
  const { api, emit } = await openWith({ "POST /agent-ui/requests/r1/answer": notTaken });
  const view = editorView();
  act(() => view.dispatch({ changes: { from: 0, insert: "top\n" }, userEvent: "input.type" }));
  act(() => emit("agent.edit_request", editRequest()));
  await waitFor(() => expect(view.state.doc.toString()).toBe("top\na\nb\nc\n"));
  expect(answerOf(api)).toMatchObject({ applied: true });
  expect(useAgent.getState().changes).toEqual([]);
  expect(useEditor.getState().tabs[0].text).toBe("top\na\nb\nc\n"); // the user's own typing stays
});

test("an applied edit the user typed into before it was refused stays theirs", async () => {
  const typeInside = () => {
    const view = editorView();
    const at = view.state.doc.toString().indexOf("B2");
    view.dispatch({ changes: { from: at + 2, insert: "!" }, userEvent: "input.type" });
    return notTaken();
  };
  const { emit } = await openWith({ "POST /agent-ui/requests/r1/answer": typeInside, "POST /agent-ui/changes/c1/keep": notTaken });
  act(() => emit("agent.edit_request", editRequest()));
  await waitFor(() => expect(useAgent.getState().changes).toEqual([]));
  expect(editorView().state.doc.toString()).toBe("a\nB1\nB2!\nc\n");
  expect(document.querySelector("#editor-panel .cm-agent-line")).toBeNull();
});

test("an undo the backend didn't take puts the agent's text and its mark back", async () => {
  let listed: unknown[] = [];
  const record = {
    id: "c1", project_id: "p1", path: "main.tex", session_id: "s", label: "Claude", colour: "agent-claude", reason: "split b",
    created_at: "2026-11-29T13:05:00Z", before_text: "b\n", after_text: "B1\nB2\n", start_line: 2, end_line: 3,
    occurrences: 1, occurrence: 0, state: "pending",
  };
  const { emit } = await openWith({ "GET /agent-ui/p1/changes": () => listed, "POST /agent-ui/requests/r2/answer": notTaken });
  act(() => emit("agent.edit_request", editRequest()));
  await screen.findByRole("group", { name: "Change by Claude" });
  listed = [record];
  act(() =>
    emit("agent.undo_request", {
      request_id: "r2", window_ids: [windowId()], project_id: "p1", path: "main.tex", change_id: "c1",
      before_text: "b\n", after_text: "B1\nB2\n", occurrences: 1, occurrence: 0, create: false,
    }),
  );
  await waitFor(() => expect(useAgent.getState().changes.map((c) => c.id)).toEqual(["c1"]));
  await screen.findByRole("group", { name: "Change by Claude" });
  expect(editorView().state.doc.toString()).toBe("a\nB1\nB2\nc\n");
});

test.each(["conflict", "deleted", "unchecked"] as const)("an edit to a tab that is %s answers that it waits for the user", async (state) => {
  const { api, emit } = await openMain();
  act(() => useEditor.setState((s) => ({ tabs: s.tabs.map((t) => ({ ...t, state })) })));
  act(() => emit("agent.edit_request", editRequest()));
  await waitFor(() => expect(answerOf(api)).toEqual({ window_id: windowId(), applied: false, needs_decision: true }));
  expect(useEditor.getState().tabs[0].text).toBe("a\nb\nc\n");
  expect(useAgent.getState().changes).toEqual([]);
});

test("typing in a block whose answer is still on its way keeps it once the backend has recorded it", async () => {
  let release = () => {};
  const held = new Promise<void>((r) => (release = r));
  const { api, emit } = await openWith({
    "POST /agent-ui/requests/r1/answer": async () => {
      await held;
      return undefined;
    },
    "POST /agent-ui/changes/c1/keep": { state: "kept" },
  });
  act(() => emit("agent.edit_request", editRequest()));
  await waitFor(() => expect(editorView().state.doc.toString()).toBe("a\nB1\nB2\nc\n"));
  act(() => {
    const view = editorView();
    view.dispatch({ changes: { from: view.state.doc.toString().indexOf("B2") + 2, insert: "!" }, userEvent: "input.type" });
  });
  await act(async () => {});
  expect(api.keys()).not.toContain("POST /agent-ui/changes/c1/keep"); // the backend has no record of c1 yet
  release();
  act(() =>
    emit("agent.change", { change_id: "c1", project_id: "p1", path: "main.tex", label: "Claude", colour: "agent-claude", reason: "split b", start_line: 2, end_line: 3 }),
  );
  await waitFor(() => expect(api.keys()).toContain("POST /agent-ui/changes/c1/keep"));
  expect(api.keys().filter((k) => k === "POST /agent-ui/changes/c1/keep")).toHaveLength(1);
  expect(editorView().state.doc.toString()).toBe("a\nB1\nB2!\nc\n");
});

test("requests for another window, or a file with no tab, are not this window's", async () => {
  const { api, emit } = await openMain();
  act(() => emit("agent.edit_request", editRequest({ window_ids: ["someone-else"] })));
  act(() => emit("agent.edit_request", editRequest({ request_id: "r2", path: "refs.bib" })));
  await waitFor(() => expect(answerOf(api, "r2")).toEqual({ window_id: windowId(), applied: false }));
  expect(answerOf(api)).toBeUndefined();
  expect(editorView().state.doc.toString()).toBe("a\nb\nc\n");
});

test("flush request sends the drafts, then answers", async () => {
  const { api, emit } = await openMain();
  const view = editorView();
  act(() => view.dispatch({ changes: { from: 0, insert: "x" } }));
  act(() => emit("agent.flush_request", { request_id: "r1", window_ids: [windowId()], path: "main.tex" }));
  await waitFor(() => expect(answerOf(api)).toEqual({ window_id: windowId() }));
  const draft = api.calls.findIndex((c) => c.key === "PUT /projects/p1/draft");
  expect(draft).toBeGreaterThanOrEqual(0);
  expect(draft).toBeLessThan(api.calls.findIndex((c) => c.key === "POST /agent-ui/requests/r1/answer"));
});

const saveRequest = (over: Record<string, unknown> = {}) => ({ request_id: "r1", window_ids: [windowId()], project_id: "p1", label: "Claude", ...over });

test("save request runs save-all and answers", async () => {
  const { api, emit } = await openWith({
    "POST /projects/p1/files/save-all": { saved: [{ path: "main.tex", hash: "h2", history_id: null }], conflict: null },
  });
  act(() => editorView().dispatch({ changes: { from: 0, insert: "x" }, userEvent: "input.type" }));
  act(() => emit("agent.save_request", saveRequest()));
  await waitFor(() => expect(answerOf(api)).toEqual({ window_id: windowId(), saved: true }));
  const keys = api.keys();
  expect(keys).toContain("POST /projects/p1/files/save-all");
  expect(keys.indexOf("POST /projects/p1/files/save-all")).toBeLessThan(keys.indexOf("POST /agent-ui/requests/r1/answer"));
});

test("save request that cannot save answers with the reason", async () => {
  const { api, emit } = await openMain();
  act(() => editorView().dispatch({ changes: { from: 0, insert: "x" }, userEvent: "input.type" }));
  const real = useEditor.getState().saveAll;
  onTestFinished(() => useEditor.setState({ saveAll: real }));
  useEditor.setState({ saveAll: () => Promise.reject(new Error("The file is locked by another program.")) });
  act(() => emit("agent.save_request", saveRequest()));
  await waitFor(() => expect(answerOf(api)).toEqual({ window_id: windowId(), save_failed: "The file is locked by another program." }));
  expect(useNotices.getState().items.map((n) => n.text)).not.toContain("Claude started a build");
});

test("save request answers with the file that needs a decision", async () => {
  const { api, emit } = await openMain();
  act(() => editorView().dispatch({ changes: { from: 0, insert: "x" }, userEvent: "input.type" }));
  const real = useEditor.getState().saveAll;
  onTestFinished(() => useEditor.setState({ saveAll: real }));
  useEditor.setState({ saveAll: () => Promise.resolve("conflict" as const) });
  useEditor.setState((s) => ({ tabs: s.tabs.map((t) => ({ ...t, state: "conflict" as const })) }));
  act(() => emit("agent.save_request", saveRequest()));
  await waitFor(() => expect(answerOf(api)).toEqual({ window_id: windowId(), needs_decision: "main.tex" }));
  // The user is shown what waits: a notice, and the file's tab in front.
  expect(useNotices.getState().items.map((n) => n.text)).toEqual(["Claude wants to build: main.tex needs a decision first."]);
  expect(useEditor.getState().active).toBe("main.tex");
});

test("agent build notice", async () => {
  const { api, emit } = await openMain();
  act(() => emit("agent.save_request", saveRequest({ label: "Codex" })));
  await waitFor(() => expect(answerOf(api)).toEqual({ window_id: windowId(), saved: true }));
  expect(useNotices.getState().items.map((n) => n.text)).toContain("Codex started a build");
});

test("save request for another window is not this window's", async () => {
  const { api, emit } = await openMain();
  act(() => emit("agent.save_request", saveRequest({ window_ids: ["someone-else"] })));
  await act(() => flushDrafts());
  expect(answerOf(api)).toBeUndefined();
});

test("the window announces its tabs on entering, on tab changes, every 20 s and after a reconnect", async () => {
  vi.useFakeTimers();
  const api = mockApi({
    ...agentRoutes(),
    "GET /projects/p1/drafts": [],
    "GET /projects/p1/file?path=refs.bib": textFile("refs.bib", "@book{a,}\n"),
  });
  const announced = () => api.calls.filter((c) => c.key === `POST /agent-ui/windows/${windowId()}/active`).map((c) => c.body);
  useEditor.getState().leave();
  useEditor.getState().enter("p1");
  const stop = startAgentWindow("p1");
  await vi.advanceTimersByTimeAsync(0);
  expect(announced()).toEqual([{ project_id: "p1", path: null, open_paths: [] }]);
  await useEditor.getState().open("main.tex");
  await useEditor.getState().open("refs.bib");
  await vi.advanceTimersByTimeAsync(0);
  expect(announced().at(-1)).toEqual({ project_id: "p1", path: "refs.bib", open_paths: ["main.tex", "refs.bib"] });
  useEditor.getState().activate("main.tex");
  await vi.advanceTimersByTimeAsync(0);
  expect(announced().at(-1)).toEqual({ project_id: "p1", path: "main.tex", open_paths: ["main.tex", "refs.bib"] });
  useEditor.getState().setText("main.tex", "typing changes no tab\n");
  await vi.advanceTimersByTimeAsync(0);
  const count = announced().length;
  await vi.advanceTimersByTimeAsync(20_000);
  expect(announced()).toHaveLength(count + 1);
  useConnection.getState().reportFailure("socket");
  useConnection.getState().reportSuccess();
  await vi.advanceTimersByTimeAsync(0);
  expect(announced()).toHaveLength(count + 2);
  stop();
  await vi.advanceTimersByTimeAsync(60_000);
  expect(announced()).toHaveLength(count + 2);
  // Leaving the project: the backend forgets this window's files, so agents' edits to them go to disk.
  expect(api.keys()).toContain(`DELETE /agent-ui/windows/${windowId()}?project_id=p1`);
  useEditor.getState().leave();
});

test("the event socket carries the window id", () => {
  const { socket } = fakeEvents();
  expect(socket.url).toMatch(new RegExp(`/ws\\?window=${windowId()}$`));
  expect(windowId()).toMatch(/^[A-Za-z0-9_-]{1,64}$/);
});


test("an undo of added lines the backend didn't take puts them back", async () => {
  const { emit } = await openWith({ "POST /agent-ui/requests/r2/answer": notTaken });
  act(() => emit("agent.edit_request", editRequest({ old: "c\n", new: "new\nc\n" })));
  await screen.findByRole("group", { name: "Change by Claude" });
  const texts: string[] = [];
  const stop = useEditor.subscribe((s) => texts.push(s.tabs[0].text));
  act(() =>
    emit("agent.undo_request", {
      request_id: "r2", window_ids: [windowId()], project_id: "p1", path: "main.tex", change_id: "c1",
      before_text: "", after_text: "new\n", occurrences: 1, occurrence: 0, create: false,
    }),
  );
  await waitFor(() => expect(texts.at(-1)).toBe("a\nb\nnew\nc\n"));
  stop();
  expect(texts).toContain("a\nb\nc\n");
});

test("the unsaved request is answered with open and kept closed unsaved paths, also when there are none", async () => {
  const { api, emit } = await openWith({ "GET /projects/p1/file?path=notes.tex": textFile("notes.tex", "n\n"), "GET /projects/p1/file?path=clean.tex": textFile("clean.tex", "c\n") });
  const ask = (request_id: string) => act(() => emit("agent.unsaved_request", { request_id, window_ids: [windowId()], project_id: "p1" }));
  ask("r1");
  await waitFor(() => expect(answerOf(api)).toEqual({ window_id: windowId(), unsaved: [] }));

  await act(() => useEditor.getState().open("notes.tex"));
  await act(() => useEditor.getState().open("clean.tex"));
  act(() => {
    useEditor.getState().setText("main.tex", "typed\n");
    useEditor.getState().setText("notes.tex", "typed\n");
    useEditor.getState().close("notes.tex");
  });
  ask("r2");
  // At once: it doesn't wait for the drafts, which the backend has not got yet.
  await waitFor(() => expect(answerOf(api, "r2")).toEqual({ window_id: windowId(), unsaved: ["main.tex", "notes.tex"] }));
});

test("an unsaved request for other windows is not answered", async () => {
  const { api, emit } = await openMain();
  act(() => emit("agent.unsaved_request", { request_id: "r1", window_ids: ["other"], project_id: "p1" }));
  act(() => emit("agent.unsaved_request", { request_id: "r2", window_ids: [windowId()], project_id: "p1" }));
  await waitFor(() => expect(answerOf(api, "r2")).toBeDefined());
  expect(answerOf(api)).toBeUndefined();
});

test("pending agent changes are read again after a move, and a mark in the open file stays", async () => {
  const change = (path: string) => ({
    id: "c9", project_id: "p1", path, label: "Claude", colour: "agent-claude", reason: "", created_at: "2026-12-23T10:00:00Z",
    before_text: "x\n", after_text: "b\n", start_line: 2, end_line: 2, occurrences: 1, occurrence: 0,
  });
  let listed = [change("main.tex")];
  const { api, emit } = await openWith({
    "GET /agent-ui/p1/changes": () => listed,
    "GET /projects/p1/file?path=sub/main.tex": textFile("sub/main.tex", "a\nb\nc\n"),
  });
  await screen.findByRole("group", { name: "Change by Claude" });
  const reads = () => api.keys().filter((k) => k === "GET /agent-ui/p1/changes").length;
  const before = reads();
  act(() => emit("files.moved", { project_id: "p2", moves: [{ from: "main.tex", to: "x.tex" }], edited: [] }));
  expect(reads()).toBe(before);
  listed = [change("sub/main.tex")];
  act(() => emit("files.moved", { project_id: "p1", moves: [{ from: "main.tex", to: "sub/main.tex" }], edited: [] }));
  // At once, before the answer.
  expect(useAgent.getState().changes.map((c) => c.path)).toEqual(["sub/main.tex"]);
  expect(reads()).toBe(before + 1);
  await waitFor(() => expect(useAgent.getState().changes).toEqual(listed));
  expect(await screen.findByRole("group", { name: "Change by Claude" })).toBeInTheDocument();
  expect(editorView().state.doc.toString()).toBe("a\nb\nc\n");
});

test("typing goes on in the moved file: its text and cursor stay in the editor", async () => {
  const { api, emit } = await openWith({
    "GET /projects/p1/file?path=sub/main.tex": textFile("sub/main.tex", "a\nb\nc\n"),
    "DELETE /projects/p1/draft?path=main.tex": undefined,
  });
  const type = (insert: string) => {
    const view = editorView();
    const at = view.state.selection.main.head;
    act(() => view.dispatch({ changes: { from: at, insert }, selection: { anchor: at + insert.length }, userEvent: "input.type" }));
  };
  act(() => editorView().dispatch({ selection: { anchor: 3 } })); // after b
  type("1");
  act(() => emit("files.moved", { project_id: "p1", moves: [{ from: "main.tex", to: "sub/main.tex" }], edited: [] }));
  type("2");
  expect(editorView().state.doc.toString()).toBe("a\nb12\nc\n");
  expect(useEditor.getState().tabs).toMatchObject([{ path: "sub/main.tex", text: "a\nb12\nc\n", unsaved: true, cursor: { line: 2, column: 4 } }]);
  await act(() => flushDrafts());
  expect(api.calls.filter((c) => c.key === "PUT /projects/p1/draft").at(-1)?.body).toMatchObject({ path: "sub/main.tex", content: "a\nb12\nc\n" });
});
