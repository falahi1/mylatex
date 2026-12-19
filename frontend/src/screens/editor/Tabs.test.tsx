import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, fireEvent, screen, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { EditorView } from "@codemirror/view";
import { openFile, saveActive, useEditor } from "../../stores/editor";
import { useConnection } from "../../stores/connection";
import { useSettings } from "../../stores/settings";
import { renderEditor } from "../../test/editor";

const file = (path: string, content: string, hash: string) => ({ path, content, hash, encoding: "utf-8", eol: "lf", warnings: [] });

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  useConnection.getState().reportSuccess();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const editorView = () => EditorView.findFromDOM(document.querySelector(".cm-editor") as HTMLElement)!;
const openTabs = () => within(screen.getByRole("tablist", { name: "Open files" })).getAllByRole("tab");

test("editor: Ctrl+S saves LF text with the base hash, clears the dot and the draft", async () => {
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
  const { api } = renderEditor({
    routes: {
      "GET /projects/p1/file?path=main.tex": file("main.tex", "\\documentclass{article}\n", "h1"),
      "PUT /projects/p1/file": { hash: "h2", history_id: "x" },
      "PUT /projects/p1/draft": undefined,
    },
    commands: { onSave: saveActive, onOpenFile: openFile },
  });
  await user.click(await screen.findByRole("treeitem", { name: /^main\.tex/ }));
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(openTabs().map((t) => t.textContent)).toEqual(["main.tex"]);

  const view = editorView();
  expect(view.state.doc.toString()).toBe("\\documentclass{article}\n");
  act(() => view.dispatch({ changes: { from: view.state.doc.length, insert: "\\begin{document}\n" } }));
  expect(within(openTabs()[0]).getByText("unsaved, draft kept")).toBeInTheDocument();
  expect(within(screen.getByRole("treeitem", { name: /^main\.tex/ })).getByText("unsaved, draft kept")).toBeInTheDocument();

  await user.keyboard("{Control>}s{/Control}");
  await act(() => vi.advanceTimersByTimeAsync(0));
  const put = api.calls.find((c) => c.key === "PUT /projects/p1/file");
  expect(put?.body).toEqual({
    path: "main.tex",
    content: "\\documentclass{article}\n\\begin{document}\n",
    base_hash: "h1",
    encoding: "utf-8",
    eol: "lf",
  });
  expect(within(openTabs()[0]).queryByText("unsaved, draft kept")).not.toBeInTheDocument();
  expect(within(screen.getByRole("treeitem", { name: /^main\.tex/ })).queryByText("unsaved, draft kept")).not.toBeInTheDocument();
  expect(screen.getByText("All saved")).toBeInTheDocument();
  expect(useEditor.getState().tabs[0].baseHash).toBe("h2");

  // The backend cleared the draft with the save; the pending draft is not sent after it.
  await act(() => vi.advanceTimersByTimeAsync(10_000));
  expect(api.keys()).not.toContain("PUT /projects/p1/draft");
});

test("editor: two files named main.tex show their parent folders in the tabs", async () => {
  renderEditor({
    routes: {
      "GET /projects/p1/file?path=main.tex": file("main.tex", "a\n", "h1"),
      "GET /projects/p1/file?path=chapters/main.tex": file("chapters/main.tex", "b\n", "h2"),
      "GET /projects/p1/file?path=refs.bib": file("refs.bib", "c\n", "h3"),
    },
  });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  await act(() => useEditor.getState().open("refs.bib"));
  expect(openTabs().map((t) => t.textContent)).toEqual(["main.tex", "refs.bib"]);
  await act(() => useEditor.getState().open("chapters/main.tex"));
  expect(openTabs().map((t) => t.textContent)).toEqual(["main.texthesis", "refs.bib", "main.texchapters"]);
  expect(openTabs()[2]).toHaveAttribute("aria-selected", "true");
  expect(openTabs()[2]).toHaveAttribute("title", "chapters/main.tex");
});

test("editor: Ctrl+wheel changes the code size setting", async () => {
  const { api } = renderEditor({
    routes: {
      "GET /projects/p1/file?path=main.tex": file("main.tex", "a\n", "h1"),
      "PATCH /settings": (body: unknown) => ({ "editor.font_size": { value: (body as Record<string, number>)["editor.font_size"], source: "global" } }),
    },
  });
  useSettings.setState({ values: { "editor.font_size": { value: 13, source: "default" } } });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  const editor = document.querySelector(".cm-editor") as HTMLElement;

  fireEvent.wheel(editor, { deltaY: 100 }); // plain wheel scrolls; no setting
  expect(api.keys()).not.toContain("PATCH /settings");

  const up = new WheelEvent("wheel", { deltaY: -100, ctrlKey: true, bubbles: true, cancelable: true });
  act(() => void editor.dispatchEvent(up));
  expect(up.defaultPrevented).toBe(true);
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(api.calls.filter((c) => c.key === "PATCH /settings").map((c) => c.body)).toEqual([{ "editor.font_size": 14 }]);

  fireEvent.wheel(editor, { deltaY: 100, ctrlKey: true });
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(api.calls.filter((c) => c.key === "PATCH /settings").map((c) => c.body).at(-1)).toEqual({ "editor.font_size": 13 });
});

test("editor: Restricted bar sits under the tabs; a conflicted tab shows the conflict view", async () => {
  const { project } = await import("../../test/fixtures");
  renderEditor({
    project: project({ trust: "restricted" }),
    routes: {
      "GET /projects/p1/file?path=main.tex": file("main.tex", "a\n", "h1"),
      "PUT /projects/p1/file": () => new Response(JSON.stringify({ code: "conflict", message: "x" }), { status: 409 }),
    },
  });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  const tabs = screen.getByRole("tablist", { name: "Open files" });
  const bar = screen.getByText(/Restricted project/);
  expect(tabs.compareDocumentPosition(bar) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  act(() => useEditor.getState().setText("main.tex", "b\n"));
  await act(() => useEditor.getState().save("main.tex"));
  expect(screen.getByRole("heading", { name: "main.tex changed outside the app" })).toBeInTheDocument();
});

test("editor: Ctrl+Enter does not change the document", async () => {
  const { cmd } = renderEditor({ routes: { "GET /projects/p1/file?path=main.tex": file("main.tex", "a\nb\n", "h1") } });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  const view = editorView();
  act(() => view.dispatch({ selection: { anchor: 1 } }));
  const e = new KeyboardEvent("keydown", { key: "Enter", keyCode: 13, ctrlKey: true, bubbles: true, cancelable: true });
  act(() => void view.contentDOM.dispatchEvent(e));
  expect(cmd.onCompile).toHaveBeenCalledTimes(1);
  expect(view.state.doc.toString()).toBe("a\nb\n");
  expect(useEditor.getState().tabs[0].unsaved).toBe(false);
});

test("editor: the text area says how Tab works", async () => {
  renderEditor({ routes: { "GET /projects/p1/file?path=main.tex": file("main.tex", "a\n", "h1") } });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  expect(screen.getByRole("textbox", { name: "Text of main.tex" })).toHaveAccessibleDescription(
    "Tab indents. Press Escape then Tab to leave the editor.",
  );
});

const wraps = () => editorView().contentDOM.classList.contains("cm-lineWrapping");
const setWrap = (value: boolean) =>
  act(() => useSettings.setState({ values: { ...useSettings.getState().values, "editor.wrap": { value, source: "global" } } }));

test("editor: long lines wrap by default", async () => {
  renderEditor({ routes: { "GET /projects/p1/file?path=main.tex": file("main.tex", "a\n", "h1") } });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  expect(wraps()).toBe(true);
});

test("editor: lines don't wrap when editor.wrap is off", async () => {
  renderEditor({ routes: { "GET /projects/p1/file?path=main.tex": file("main.tex", "a\n", "h1") } });
  setWrap(false);
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  expect(wraps()).toBe(false);
});

test("editor: a project override of editor.wrap=false turns wrapping off in that project's editor; the global value stays on", async () => {
  renderEditor({
    routes: {
      "GET /projects/p1/file?path=main.tex": file("main.tex", "a\n", "h1"),
      "GET /projects/p1/settings": { "editor.wrap": { value: false, source: "project", project_override: true } },
    },
  });
  setWrap(true);
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  await vi.waitFor(() => expect(wraps()).toBe(false));
  expect(useSettings.getState().values["editor.wrap"].value).toBe(true);
});

test("editor: tab width follows the project-resolved editor.tab_width", async () => {
  renderEditor({
    routes: {
      "GET /projects/p1/file?path=main.tex": file("main.tex", "a\n", "h1"),
      "GET /projects/p1/settings": { "editor.tab_width": { value: 6, source: "project", project_override: true } },
    },
  });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  await vi.waitFor(() => expect(editorView().state.tabSize).toBe(6));
});

test("editor: a change to editor.wrap applies at once, also to tabs not shown", async () => {
  renderEditor({
    routes: {
      "GET /projects/p1/file?path=main.tex": file("main.tex", "a\n", "h1"),
      "GET /projects/p1/file?path=refs.bib": file("refs.bib", "c\n", "h3"),
    },
  });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  await act(() => useEditor.getState().open("refs.bib"));
  setWrap(false);
  expect(wraps()).toBe(false);
  act(() => useEditor.getState().activate("main.tex"));
  expect(editorView().state.doc.toString()).toBe("a\n");
  expect(wraps()).toBe(false);
  setWrap(true);
  expect(wraps()).toBe(true);
});

test("tabs: a file changed outside the app has a tooltip on its warning icon", async () => {
  renderEditor({ routes: { "GET /projects/p1/file?path=main.tex": file("main.tex", "a\n", "h1") } });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  act(() => useEditor.setState((s) => ({ tabs: s.tabs.map((t) => ({ ...t, diskChanged: true })) })));
  const tab = openTabs()[0];
  expect(within(tab).getByTitle("Changed outside the app")).toBeInTheDocument();
  expect(within(tab).getByText("changed outside the app")).toBeInTheDocument();
});

const flashed = () => document.querySelectorAll(".cm-line.cm-flashLine");

async function jumpTo(flash: boolean) {
  renderEditor({ routes: { "GET /projects/p1/file?path=main.tex": file("main.tex", "a\nb\nc\n", "h1") } });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().goTo("main.tex", 2, flash ? { flash: true } : undefined));
}

test("editor: a jump with flash marks the line for about 1 s, with a fade", async () => {
  await jumpTo(true);
  expect([...flashed()].map((l) => l.textContent)).toEqual(["b"]);
  expect(flashed()[0].className).toMatch(/cm-flashLine-fade\d/);
  await act(() => vi.advanceTimersByTimeAsync(900));
  expect(flashed()).toHaveLength(1);
  await act(() => vi.advanceTimersByTimeAsync(200));
  expect(flashed()).toHaveLength(0);
});

test("editor: under reduced motion the flash is a static highlight, then gone", async () => {
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("reduce"), media: q, addEventListener() {}, removeEventListener() {} }));
  await jumpTo(true);
  expect(flashed()).toHaveLength(1);
  expect(flashed()[0].className).not.toMatch(/cm-flashLine-fade/);
  await act(() => vi.advanceTimersByTimeAsync(1100));
  expect(flashed()).toHaveLength(0);
});

test("editor: a jump without flash (a problem) marks nothing", async () => {
  await jumpTo(false);
  expect(editorView().state.selection.main.head).toBe(2);
  expect(flashed()).toHaveLength(0);
});

test("editor: a flash does not wait in a tab's saved state after a switch", async () => {
  renderEditor({
    routes: {
      "GET /projects/p1/file?path=main.tex": file("main.tex", "a\nb\nc\n", "h1"),
      "GET /projects/p1/file?path=two.tex": file("two.tex", "x\ny\n", "h2"),
    },
  });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().goTo("main.tex", 2, { flash: true }));
  expect(flashed()).toHaveLength(1);
  await act(() => useEditor.getState().open("two.tex"));
  await act(() => vi.advanceTimersByTimeAsync(50));
  expect(flashed()).toHaveLength(0);
  await act(() => vi.advanceTimersByTimeAsync(2000));
  await act(async () => useEditor.getState().activate("main.tex"));
  expect(flashed()).toHaveLength(0);
});

test("editor: closing the editor with a flash pending leaves no timer to fire on the destroyed view", async () => {
  const r = renderEditor({ routes: { "GET /projects/p1/file?path=main.tex": file("main.tex", "a\nb\n", "h1") } });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().goTo("main.tex", 2, { flash: true }));
  const before = vi.getTimerCount();
  r.unmount();
  expect(vi.getTimerCount()).toBeLessThan(before);
  await expect(vi.advanceTimersByTimeAsync(1500)).resolves.not.toThrow();
});

test("editor: a repeat flash on the same line restarts the fade (another animation)", async () => {
  await jumpTo(true);
  const first = flashed()[0].className.match(/cm-flashLine-fade\d/)?.[0];
  await act(() => useEditor.getState().goTo("main.tex", 2, { flash: true }));
  const second = flashed()[0].className.match(/cm-flashLine-fade\d/)?.[0];
  expect(first).toBeDefined();
  expect(second).toBeDefined();
  expect(second).not.toBe(first);
});

test("editor: the fade classes name keyframes that are emitted", async () => {
  await jumpTo(true);
  const css = [...document.querySelectorAll("style")].map((s) => s.textContent).join("\n");
  for (const n of [0, 1]) {
    expect(css).toMatch(new RegExp(`@keyframes cm-flash-fade${n}\\b`));
    expect(css).toMatch(new RegExp(`animation: cm-flash-fade${n} `));
  }
});
