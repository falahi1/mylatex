import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { events } from "../api/events";
import { useEditor } from "../stores/editor";
import { useConnection } from "../stores/connection";
import { useNotices } from "../screens/Notices";
import { agentRoutes, editorView, editRequest } from "../test/agent";
import { renderEditor } from "../test/editor";
import { fakeEvents } from "../test/socket";
import { windowId } from "./requests";

beforeEach(() => {
  useConnection.getState().reportSuccess();
  useNotices.setState({ items: [] });
  // Only the clock is fake: the bar's time is 14:32.
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 10, 29, 14, 32));
});
afterEach(() => {
  events.disconnect();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const BLOCK_CHANGED = "This part has changed since. Its old text is under Show old.";

async function setup(extra: Record<string, unknown> = {}, main?: string) {
  const { emit } = fakeEvents();
  const r = renderEditor({ routes: agentRoutes(main, extra) });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  return { ...r, emit };
}

async function agentEdit(emit: (type: string, p: Record<string, unknown>) => void, over: Record<string, unknown> = {}) {
  const r = editRequest(over);
  act(() => emit("agent.edit_request", r));
  await screen.findByRole("group", { name: `Change by ${r.label}` });
  // The backend has recorded it (until then a Keep waits).
  act(() => emit("agent.change", { change_id: r.change_id, project_id: r.project_id, path: r.path, label: r.label, colour: r.colour, reason: r.reason, start_line: 1, end_line: 1 }));
}

const bars = () => screen.queryAllByRole("group", { name: /^Change by / });
const tinted = () => [...document.querySelectorAll("#editor-panel .cm-line.cm-agent-line")].map((l) => l.textContent);

test("block shows bar with label, time, reason, Keep/Undo/Show old", async () => {
  const user = userEvent.setup();
  const { api, emit } = await setup({ "POST /agent-ui/changes/c1/keep": { state: "kept" } });
  await agentEdit(emit);
  const [bar] = bars();
  expect(bar).toHaveTextContent("Claude rewrote 2 lines · 14:32 · split b");
  expect(within(bar).getByText("Claude")).toHaveStyle({ color: "var(--agent-claude)" });
  // Gutter edge and tint on the agent's lines, in the agent's colour.
  expect(tinted()).toEqual(["B1", "B2"]);
  expect(document.querySelector("#editor-panel .cm-agent-line")?.getAttribute("style")).toContain("var(--agent-claude)");
  expect(document.querySelectorAll("#editor-panel .cm-agent-gutter .cm-agent-edge")).toHaveLength(2);

  const show = within(bar).getByRole("button", { name: "Show old" });
  expect(show).toHaveAttribute("aria-expanded", "false");
  await user.click(show);
  const old = within(bars()[0]).getByLabelText("Old text");
  expect(old.textContent).toBe("b\n");
  expect(within(bars()[0]).getByRole("button", { name: "Hide old" })).toHaveAttribute("aria-expanded", "true");
  expect(editorView().state.doc.toString()).toBe("a\nB1\nB2\nc\n"); // read-only: not part of the text

  // The bar's buttons are real buttons: reachable and pressed from the keyboard.
  within(bars()[0]).getByRole("button", { name: "Keep" }).focus();
  await user.keyboard("{Enter}");
  expect(api.keys()).toContain("POST /agent-ui/changes/c1/keep");
  await waitFor(() => expect(bars()).toEqual([])); // once the backend has it kept
  expect(tinted()).toEqual([]);
  expect(editorView().state.doc.toString()).toBe("a\nB1\nB2\nc\n");
});

test("keep that fails leaves the mark and says why", async () => {
  const user = userEvent.setup();
  const { emit } = await setup({
    "POST /agent-ui/changes/c1/keep": () => new Response(JSON.stringify({ code: "conflict", message: "This change was undone" }), { status: 409 }),
  });
  await agentEdit(emit);
  await user.click(within(bars()[0]).getByRole("button", { name: "Keep" }));
  await waitFor(() => expect(useNotices.getState().items.map((i) => i.text)).toEqual(["This change was undone"]));
  expect(bars()).toHaveLength(1);
});

test("typing inside a block keeps it; typing elsewhere moves the marks with the text", async () => {
  const { api, emit } = await setup({ "POST /agent-ui/changes/c1/keep": { state: "kept" } });
  await agentEdit(emit);
  const view = editorView();
  act(() => view.dispatch({ changes: { from: 0, insert: "new line\n" }, userEvent: "input.type" }));
  expect(tinted()).toEqual(["B1", "B2"]);
  expect(bars()).toHaveLength(1);
  expect(api.keys()).not.toContain("POST /agent-ui/changes/c1/keep");

  const at = view.state.doc.toString().indexOf("B2");
  act(() => view.dispatch({ changes: { from: at + 2, insert: "!" }, userEvent: "input.type" }));
  expect(bars()).toEqual([]);
  expect(tinted()).toEqual([]);
  await waitFor(() => expect(api.keys()).toContain("POST /agent-ui/changes/c1/keep"));
});

test("undo after save restores the block", async () => {
  const user = userEvent.setup();
  let emitRef: (type: string, p: Record<string, unknown>) => void = () => {};
  const { api, emit } = await setup({
    "PUT /projects/p1/file": { hash: "h2", history_id: "x" },
    // The backend asks the window that has the file open, then answers once the window has.
    "POST /agent-ui/changes/c1/undo": async () => {
      emitRef("agent.undo_request", {
        request_id: "r2", window_ids: [windowId()], project_id: "p1", path: "main.tex", change_id: "c1",
        before_text: "b\n", after_text: "B1\nB2\n", occurrences: 1, occurrence: 0, create: false,
      });
      await waitFor(() => expect(api.keys()).toContain("POST /agent-ui/requests/r2/answer"));
      emitRef("agent.change_undone", { change_id: "c1", project_id: "p1", path: "main.tex" });
      return { state: "undone" };
    },
  });
  emitRef = emit;
  await agentEdit(emit);
  await act(() => useEditor.getState().save("main.tex"));
  expect(useEditor.getState().tabs[0].unsaved).toBe(false);
  // The user's own text around the block doesn't stop Undo.
  const view = editorView();
  act(() => view.dispatch({ changes: { from: view.state.doc.length, insert: "end\n" }, userEvent: "input.type" }));

  await user.click(within(bars()[0]).getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(bars()).toEqual([]));
  expect(api.calls.find((c) => c.key === "POST /agent-ui/requests/r2/answer")?.body).toEqual({ window_id: windowId(), applied: true });
  expect(view.state.doc.toString()).toBe("a\nb\nc\nend\n");
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "a\nb\nc\nend\n", unsaved: true });
  expect(tinted()).toEqual([]);
});

test("undo of a block the user changed is refused with the spec's message, and Show old keeps the old text", async () => {
  const user = userEvent.setup();
  const { emit } = await setup({
    "POST /agent-ui/changes/c1/undo": new Response(JSON.stringify({ code: "block_changed", message: BLOCK_CHANGED }), { status: 409 }),
  });
  await agentEdit(emit);
  await user.click(within(bars()[0]).getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(useNotices.getState().items.map((i) => i.text)).toEqual([BLOCK_CHANGED]));
  expect(bars()).toHaveLength(1);
});

test("the window refuses an undo when the block's text changed", async () => {
  const { api, emit } = await setup();
  await agentEdit(emit);
  const view = editorView();
  // An agent's second edit over the first block (not the user's typing, which would keep it)
  act(() => emit("agent.edit_request", editRequest({ request_id: "r2", change_id: "c2", old: "B1\n", new: "X\n" })));
  await waitFor(() => expect(view.state.doc.toString()).toBe("a\nX\nB2\nc\n"));
  act(() =>
    emit("agent.undo_request", {
      request_id: "r1", window_ids: [windowId()], project_id: "p1", path: "main.tex", change_id: "c1",
      before_text: "b\n", after_text: "B1\nB2\n", occurrences: 1, occurrence: 0, create: false,
    }),
  );
  await waitFor(() => expect(api.calls.filter((c) => c.key === "POST /agent-ui/requests/r1/answer").at(-1)?.body).toEqual({ window_id: windowId(), applied: false }));
  expect(view.state.doc.toString()).toBe("a\nX\nB2\nc\n");
});

test("two agents' blocks keep their own labels", async () => {
  const { emit } = await setup({}, "a\nb\nc\nd\n");
  await agentEdit(emit);
  await agentEdit(emit, { request_id: "r2", change_id: "c2", old: "d\n", new: "D\n", label: "Codex", colour: "agent-codex", reason: "capital d" });
  const [claude, codex] = bars();
  expect(claude).toHaveTextContent("Claude rewrote 2 lines · 14:32 · split b");
  expect(codex).toHaveTextContent("Codex rewrote 1 line · 14:32 · capital d");
  expect(within(codex).getByText("Codex")).toHaveStyle({ color: "var(--agent-codex)" });
  const lines = [...document.querySelectorAll("#editor-panel .cm-agent-line")].map((l) => [l.textContent, l.getAttribute("style")]);
  expect(lines).toEqual([
    ["B1", expect.stringContaining("--agent-claude")],
    ["B2", expect.stringContaining("--agent-claude")],
    ["D", expect.stringContaining("--agent-codex")],
  ]);
});

test("pending changes come back after a reload, anchored by their text", async () => {
  const pending = {
    id: "c9", project_id: "p1", path: "main.tex", session_id: "s", label: "Gemini", colour: "agent-gemini", reason: "fix",
    created_at: "2026-11-29T13:05:00Z", before_text: "x\n", after_text: "}\n", start_line: 2, end_line: 2,
    occurrences: 2, occurrence: 1, state: "pending",
  };
  // The user typed above the block since: it is found as the second of the two "}" lines.
  await setup({ "GET /agent-ui/p1/changes": [pending] }, "top\n}\nmid\n}\nend\n");
  await screen.findByRole("group", { name: "Change by Gemini" });
  const line = document.querySelector("#editor-panel .cm-agent-line");
  expect(line?.textContent).toBe("}");
  const editor = editorView();
  expect(editor.state.doc.lineAt(editor.posAtDOM(line!)).number).toBe(4);
});


const END = "\\end{document}";
const confirm = (r: ReturnType<typeof editRequest>) => ({ change_id: r.change_id, project_id: "p1", path: "main.tex", label: r.label, colour: r.colour, reason: r.reason, start_line: 1, end_line: 1 });
const reasons = () => bars().map((b) => /change\d/.exec(b.textContent ?? "")?.[0]);

test.each([
  ["both added before the same line", { old: END, new: `First\n${END}` }, { old: END, new: `Second\n${END}` }, [["First"], ["Second"]], ["change1", "change2"]],
  ["the second names the first's last line", { old: "alpha\n", new: "A1\nA2\n" }, { old: "A2\nmid\n", new: "A2\nmid\nnew\n" }, [["A1", "A2"], ["new"]], ["change1", "change2"]],
  ["added above, starting with the same characters", { old: "alpha\n", new: "\\section{A}\n" }, { old: "intro\n", new: "intro\n\\section{B}\n" }, [["\\section{A}"], ["\\section{B}"]], ["change2", "change1"]],
  ["both rewrite the same line", { old: "alpha\n", new: "A1\nA2\n" }, { old: "A1\n", new: "A9\n" }, [["A9", "A2"], ["A9"]], ["change1", "change2"]],
])("two pending changes, %s: both are recorded, marked and can be kept", async (_name, one, two, lines, order) => {
  const user = userEvent.setup();
  const { api, emit } = await setup({ "POST /agent-ui/changes/c1/keep": { state: "kept" }, "POST /agent-ui/changes/c2/keep": { state: "kept" } }, `intro\nalpha\nmid\nomega\n${END}\n`);
  for (const [i, e] of [one, two].entries()) {
    const r = editRequest({ ...e, request_id: `r${i + 1}`, change_id: `c${i + 1}`, reason: `change${i + 1}` });
    act(() => emit("agent.edit_request", r));
    await waitFor(() => expect(api.calls.find((c) => c.key === `POST /agent-ui/requests/r${i + 1}/answer`)?.body).toMatchObject({ applied: true }));
    act(() => emit("agent.change", confirm(r)));
  }
  expect(reasons()).toEqual(order);
  expect(new Set(tinted())).toEqual(new Set(lines.flat()));
  await user.click(within(bars()[order.indexOf("change1")]).getByRole("button", { name: "Keep" }));
  await waitFor(() => expect(reasons()).toEqual(["change2"]));
  expect(tinted()).toEqual(lines[1]);
  await user.click(within(bars()[0]).getByRole("button", { name: "Keep" }));
  await waitFor(() => expect(bars()).toEqual([]));
});

test("an added block has no old text to show", async () => {
  const { emit } = await setup();
  await agentEdit(emit, { old: "c\n", new: "new\nc\n" });
  expect(tinted()).toEqual(["new"]);
  expect(within(bars()[0]).queryByRole("button", { name: "Show old" })).toBeNull();
});
