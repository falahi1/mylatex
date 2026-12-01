import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { events } from "../../api/events";
import { useAgent, type AgentChange } from "../../agent/store";
import { useConnection } from "../../stores/connection";
import { useEditor } from "../../stores/editor";
import { useNotices } from "../Notices";
import { agentRoutes, editorView, editRequest } from "../../test/agent";
import { renderEditor } from "../../test/editor";
import { fakeEvents } from "../../test/socket";

beforeEach(() => {
  useConnection.getState().reportSuccess();
  useNotices.setState({ items: [] });
});
afterEach(() => {
  cleanup();
  events.disconnect();
  vi.unstubAllGlobals();
});

const pending = (over: Partial<AgentChange> = {}): AgentChange => ({
  id: "c1", project_id: "p1", path: "main.tex", label: "Claude", colour: "agent-claude", reason: "split b",
  created_at: "2026-11-29T14:32:00Z", before_text: "b\n", after_text: "B1\nB2\n", start_line: 2, end_line: 3,
  occurrences: 1, occurrence: 0, ...over,
});

async function setup(changes: AgentChange[] = [], extra: Record<string, unknown> = {}) {
  const { emit } = fakeEvents();
  const r = renderEditor({ routes: agentRoutes("a\nb\nc\n", { "GET /agent-ui/p1/changes": changes, ...extra }) });
  await screen.findByRole("region", { name: "Editor" });
  return { ...r, emit };
}

const bottomTabs = () => within(screen.getByRole("tablist", { name: "Bottom panel" })).getAllByRole("tab").map((t) => t.textContent);
const openChanges = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(await screen.findByRole("tab", { name: /^Changes/ }));
  return screen.getByRole("tabpanel", { name: /^Changes/ });
};

test("changes tab hidden without an agent", async () => {
  const { emit } = await setup();
  await waitFor(() => expect(useAgent.getState().projectId).toBe("p1"));
  expect(bottomTabs()).toEqual(["Problems", "Build log", "History"]);
  // Another project's agent does not show it here.
  act(() => emit("agent.connected", { project_id: "p2", session_id: "s", label: "Claude", colour: "agent-claude" }));
  expect(bottomTabs()).toEqual(["Problems", "Build log", "History"]);
  // Once an agent has connected, the tab is there even with nothing pending.
  act(() => emit("agent.connected", { project_id: "p1", session_id: "s", label: "Claude", colour: "agent-claude" }));
  expect(bottomTabs()).toEqual(["Problems", "Build log", "History", "Changes (0)"]);
  const user = userEvent.setup();
  expect(await openChanges(user)).toHaveTextContent("No changes waiting. Changes by AI agents show here until you keep or undo them.");
  expect(screen.getByRole("button", { name: "Keep all" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Undo all" })).toBeDisabled();
});

test("lists pending changes grouped by file", async () => {
  const user = userEvent.setup();
  await setup([
    pending(),
    pending({ id: "c2", path: "chapters/results.tex", label: "Codex", colour: "agent-codex", reason: "fix table", start_line: 40, end_line: 41 }),
    pending({ id: "c3", reason: "tidy c", start_line: 7, end_line: 7 }),
  ]);
  const panel = await openChanges(user);
  expect(screen.getByRole("tab", { name: "Changes (3)" })).toHaveAttribute("aria-selected", "true");
  const groups = within(panel).getAllByRole("group");
  expect(groups.map((g) => g.getAttribute("aria-label"))).toEqual(["main.tex", "chapters/results.tex"]);
  const [main, results] = groups;
  expect(within(main).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
    "Claudemain.tex 2–3 · split bKeepUndo",
    "Claudemain.tex 7 · tidy cKeepUndo",
  ]);
  expect(within(results).getByRole("listitem")).toHaveTextContent("Codexresults.tex 40–41 · fix tableKeepUndo");
  // The agent's name is text; its colour is a token.
  expect(within(results).getByText("Codex")).toHaveStyle({ color: "var(--agent-codex)" });
});

test("keep and undo from the tab update the editor marks", async () => {
  const user = userEvent.setup();
  const { api, emit } = await setup([], {
    "POST /agent-ui/changes/c1/keep": { state: "kept" },
    "POST /agent-ui/changes/c2/undo": { state: "undone" },
  });
  await act(() => useEditor.getState().open("main.tex"));
  act(() => emit("agent.edit_request", editRequest()));
  act(() => emit("agent.edit_request", editRequest({ request_id: "r2", change_id: "c2", old: "c\n", new: "C\n", reason: "cap c" })));
  await waitFor(() => expect(screen.getAllByRole("group", { name: /^Change by / })).toHaveLength(2));
  for (const id of ["c1", "c2"]) {
    // The backend has recorded them (until then a Keep waits).
    act(() => emit("agent.change", { change_id: id, project_id: "p1", path: "main.tex", label: "Claude", colour: "agent-claude", reason: "r", start_line: 1, end_line: 1 }));
  }
  const panel = await openChanges(user);
  expect(screen.getByRole("tab", { name: "Changes (2)" })).toBeInTheDocument();

  await user.click(within(panel).getByRole("button", { name: /^Keep change by Claude at main\.tex 2–3/ }));
  expect(api.keys()).toContain("POST /agent-ui/changes/c1/keep");
  await waitFor(() => expect(screen.getAllByRole("group", { name: /^Change by / })).toHaveLength(1)); // c1's bar is gone

  await user.click(within(panel).getByRole("button", { name: /^Undo change by Claude at main\.tex 4/ }));
  expect(api.keys()).toContain("POST /agent-ui/changes/c2/undo");
  await waitFor(() => expect(screen.queryAllByRole("group", { name: /^Change by / })).toEqual([]));
  expect(screen.getByRole("tab", { name: "Changes (0)" })).toBeInTheDocument();
  expect(within(panel).queryAllByRole("listitem")).toEqual([]);
  // The text is the editor's (the backend asks the window to put the old text back; the mock doesn't).
  expect(editorView().state.doc.toString()).toBe("a\nB1\nB2\nC\n");
});

test("keep all keeps every change", async () => {
  const user = userEvent.setup();
  const { api } = await setup([pending(), pending({ id: "c2", start_line: 7, end_line: 7 })], {
    "POST /agent-ui/p1/keep-all": { kept: ["c1", "c2"] },
  });
  const panel = await openChanges(user);
  await user.click(screen.getByRole("button", { name: "Keep all" }));
  expect(api.keys()).toContain("POST /agent-ui/p1/keep-all");
  await waitFor(() => expect(within(panel).queryAllByRole("listitem")).toEqual([]));
});

test("undo all asks first", async () => {
  const user = userEvent.setup();
  const { api } = await setup([pending(), pending({ id: "c2", start_line: 7, end_line: 7 }), pending({ id: "c3", start_line: 9, end_line: 9 })], {
    "POST /agent-ui/p1/undo-all": {
      undone: ["c1"],
      skipped: [
        { change_id: "c2", path: "main.tex", message: "x" },
        { change_id: "c3", path: "main.tex", message: "x" },
      ],
    },
  });
  const panel = await openChanges(user);
  await user.click(screen.getByRole("button", { name: "Undo all" }));
  const dialog = screen.getByRole("dialog", { name: "Undo all changes?" });
  expect(dialog).toHaveTextContent("Undo all 3 changes by AI agents? Your own edits stay.");
  expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
  expect(api.keys()).not.toContain("POST /agent-ui/p1/undo-all");

  await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(api.keys()).not.toContain("POST /agent-ui/p1/undo-all");
  expect(within(panel).getAllByRole("listitem")).toHaveLength(3);

  await user.click(screen.getByRole("button", { name: "Undo all" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Undo all" }));
  expect(api.keys()).toContain("POST /agent-ui/p1/undo-all");
  await waitFor(() =>
    expect(useNotices.getState().items.map((i) => i.text)).toEqual(["2 changes couldn't be undone because their text has changed since."]),
  );
  expect(screen.queryByRole("dialog")).toBeNull();
  // Only the undone one left the list.
  expect(useAgent.getState().changes.map((c) => c.id)).toEqual(["c2", "c3"]);
});

test("undo all asks for one change in the singular", async () => {
  const user = userEvent.setup();
  await setup([pending()]);
  await openChanges(user);
  await user.click(screen.getByRole("button", { name: "Undo all" }));
  expect(screen.getByRole("dialog", { name: "Undo all changes?" })).toHaveTextContent("Undo all 1 change by AI agents? Your own edits stay.");
});

test("after Keep or Undo, focus goes to the next row's Keep, then to the tab when none is left", async () => {
  const user = userEvent.setup();
  await setup([pending(), pending({ id: "c2", start_line: 7, end_line: 7 }), pending({ id: "c3", path: "refs.bib", start_line: 1, end_line: 1 })], {
    "POST /agent-ui/changes/c1/keep": { state: "kept" },
    "POST /agent-ui/changes/c2/undo": { state: "undone" },
    "POST /agent-ui/changes/c3/keep": { state: "kept" },
  });
  const panel = await openChanges(user);
  await user.click(within(panel).getByRole("button", { name: /^Keep change by Claude at main\.tex 2–3/ }));
  await waitFor(() => expect(within(panel).getByRole("button", { name: /^Keep change by Claude at main\.tex 7/ })).toHaveFocus());
  await user.click(within(panel).getByRole("button", { name: /^Undo change by Claude at main\.tex 7/ }));
  await waitFor(() => expect(within(panel).getByRole("button", { name: /^Keep change by Claude at refs\.bib 1/ })).toHaveFocus());
  await user.keyboard("{Enter}");
  await waitFor(() => expect(screen.getByRole("tab", { name: "Changes (0)" })).toHaveFocus());
});

test("after Undo all, focus goes to the tab", async () => {
  const user = userEvent.setup();
  await setup([pending(), pending({ id: "c2", start_line: 7, end_line: 7 })], {
    "POST /agent-ui/p1/undo-all": { undone: ["c1", "c2"], skipped: [] },
  });
  await openChanges(user);
  await user.click(screen.getByRole("button", { name: "Undo all" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Undo all" }));
  await waitFor(() => expect(screen.getByRole("tab", { name: "Changes (0)" })).toHaveFocus());
});

test("a refused Undo from the tab does not pull focus into the tab when the change is resolved elsewhere", async () => {
  const user = userEvent.setup();
  const { emit } = await setup([], {
    "POST /agent-ui/changes/c1/undo": () => new Response(JSON.stringify({ code: "conflict", message: "The text has changed." }), { status: 409 }),
    "POST /agent-ui/changes/c1/keep": { state: "kept" },
  });
  await act(() => useEditor.getState().open("main.tex"));
  act(() => emit("agent.edit_request", editRequest()));
  await waitFor(() => expect(screen.getAllByRole("group", { name: /^Change by / })).toHaveLength(1));
  act(() => emit("agent.change", { change_id: "c1", project_id: "p1", path: "main.tex", label: "Claude", colour: "agent-claude", reason: "r", start_line: 2, end_line: 3 }));
  const panel = await openChanges(user);
  await user.click(within(panel).getByRole("button", { name: /^Undo change by Claude at main\.tex 2–3/ }));
  await waitFor(() => expect(useNotices.getState().items.map((i) => i.text)).toEqual(["The text has changed."]));
  expect(useAgent.getState().changes).toHaveLength(1); // refused: the change stays
  // The editor bar's Keep resolves it later: focus is no longer in the panel and must not be pulled back in.
  await user.click(within(screen.getByRole("group", { name: /^Change by / })).getByRole("button", { name: "Keep" }));
  await waitFor(() => expect(useAgent.getState().changes).toEqual([]));
  await act(async () => {});
  expect(screen.getByRole("tab", { name: "Changes (0)" })).not.toHaveFocus();
  expect(panel.contains(document.activeElement)).toBe(false);
});

const bottom = () => screen.getByRole("region", { name: "Problems and build output" });

test("the Changes tab appearing opens the panel as a failed build does", async () => {
  const { emit } = await setup();
  await waitFor(() => expect(useAgent.getState().projectId).toBe("p1"));
  expect(bottom()).toHaveStyle({ height: "104px" });
  act(() => emit("agent.connected", { project_id: "p1", session_id: "s", label: "Claude", colour: "agent-claude" }));
  await waitFor(() => expect(bottom()).toHaveStyle({ height: "196px" }));
});

test("the Changes tab appearing keeps a panel size the user set", async () => {
  await setup([pending()], {
    "GET /session": {
      session: {
        windows: [
          {
            project_id: "p1",
            tabs: [],
            active_tab: null,
            layout: { tree_px: 260, tree_visible: true, pdf_px: 500, bottom_px: 140, bottom_visible: true, bottom_user_set: true },
          },
        ],
      },
    },
  });
  await screen.findByRole("tab", { name: "Changes (1)" });
  await waitFor(() => expect(bottom()).toHaveStyle({ height: "140px" }));
  await act(async () => {});
  expect(bottom()).toHaveStyle({ height: "140px" });
});

test("jump to a change", async () => {
  const user = userEvent.setup();
  const { emit } = await setup();
  await act(() => useEditor.getState().open("main.tex"));
  act(() => emit("agent.edit_request", editRequest({ old: "c\n", new: "C1\nC2\n" })));
  await waitFor(() => expect(useAgent.getState().changes).toHaveLength(1));
  const view = editorView();
  expect(view.state.doc.lineAt(view.state.selection.main.head).number).toBe(1);
  const panel = await openChanges(user);
  await user.click(within(panel).getByRole("button", { name: /main\.tex 3–4 · split b/ }));
  await waitFor(() => expect(view.state.doc.lineAt(view.state.selection.main.head).number).toBe(3));
});
