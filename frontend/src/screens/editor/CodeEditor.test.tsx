import { undo } from "@codemirror/commands";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, cleanup, screen, waitFor } from "@testing-library/react";
import { events } from "../../api/events";
import { useConnection } from "../../stores/connection";
import { useEditor } from "../../stores/editor";
import { agentRoutes, editorView, textFile } from "../../test/agent";
import { renderEditor } from "../../test/editor";
import { fakeEvents } from "../../test/socket";

beforeEach(() => useConnection.getState().reportSuccess());
afterEach(() => {
  cleanup();
  events.disconnect();
  vi.unstubAllGlobals();
});

const ed = () => useEditor.getState();
const show = (path: string) => act(() => ed().open(path));
const doc = () => editorView().state.doc.toString();
const line = () => editorView().state.doc.lineAt(editorView().state.selection.main.head).number;
/** Replaces `old` in the shown text with `by`, as typing does. */
function type(old: string, by: string) {
  const from = doc().indexOf(old);
  act(() => editorView().dispatch({ changes: { from, to: from + old.length, insert: by }, selection: { anchor: from + by.length }, userEvent: "input.type" }));
}

async function setup(files: Record<string, string>, extra: Record<string, unknown> = {}) {
  const { emit } = fakeEvents();
  let saves = 0;
  const routes: Record<string, unknown> = {
    "PUT /projects/p1/file": (b: { path: string; content: string }) => {
      files[b.path] = b.content;
      return { hash: `s${++saves}`, history_id: null };
    },
  };
  for (const path of Object.keys(files)) {
    routes[`GET /projects/p1/file?path=${path}`] = () => textFile(path, files[path], ed().tabs.find((t) => t.path === path)?.baseHash ?? "h1");
    routes[`DELETE /projects/p1/draft?path=${path}`] = undefined;
  }
  renderEditor({ routes: agentRoutes("", { ...routes, ...extra }) });
  await screen.findByRole("region", { name: "Editor" });
  const move = (from: string, to: string) => {
    files[to] = files[from];
    act(() => emit("files.moved", { project_id: "p1", moves: [{ from, to }], edited: [] }));
  };
  return { emit, move };
}

test.each([
  ["the replaced file", "b.tex"],
  ["the moving file", "a.tex"],
  ["neither", "c.tex"],
])("a file moved over an open one keeps its own cursor and Ctrl+Z history (shown: %s)", async (_what, shown) => {
  const { move } = await setup({ "a.tex": "one\ntwo\nthree\n", "b.tex": "SECRET\nb\n", "c.tex": "c\n" });
  await show("a.tex");
  type("three", "THREE"); // the cursor is on line 3
  await act(() => ed().save("a.tex"));
  await show("b.tex");
  type("SECRET\n", "");
  await act(() => ed().save("b.tex"));
  await show(shown);

  move("a.tex", "b.tex");
  await show("b.tex");
  await waitFor(() => expect(doc()).toBe("one\ntwo\nTHREE\n"));
  expect(ed().tabs.filter((t) => t.path === "b.tex")).toHaveLength(1);
  expect(line()).toBe(3);
  act(() => void undo(editorView()));
  expect(doc()).toBe("one\ntwo\nthree\n");
  act(() => void undo(editorView()));
  expect(doc()).toBe("one\ntwo\nthree\n");
  expect(ed().tabs.find((t) => t.path === "b.tex")).toMatchObject({ text: "one\ntwo\nthree\n", unsaved: true });
});

test.each(["shown", "in the background"])("a moved tab keeps its Ctrl+Z history, and the editor takes its new name (%s)", async (where) => {
  const { move } = await setup({ "a.tex": "one\n", "c.tex": "c\n", "sub/new.tex": "" });
  await show("a.tex");
  type("one", "ONE");
  if (where !== "shown") await show("c.tex");
  move("a.tex", "sub/new.tex");
  await show("sub/new.tex");
  expect(screen.getByRole("textbox", { name: "Text of new.tex" })).toBeInTheDocument();
  expect(doc()).toBe("ONE\n");
  type("ONE", "ONE!"); // goes to the tab at its new path
  expect(ed().tabs.find((t) => t.path === "sub/new.tex")?.text).toBe("ONE!\n");
  act(() => void undo(editorView()));
  act(() => void undo(editorView()));
  expect(doc()).toBe("one\n");
});

test("a closed file opened again starts without the history it had", async () => {
  await setup({ "a.tex": "one\n" });
  await show("a.tex");
  type("one", "ONE");
  await act(() => ed().save("a.tex"));
  act(() => ed().close("a.tex"));
  await show("a.tex");
  act(() => void undo(editorView()));
  expect(doc()).toBe("ONE\n");
});
