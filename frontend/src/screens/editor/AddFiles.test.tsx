import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { EditorView } from "@codemirror/view";
import { events } from "../../api/events";
import { useEditor } from "../../stores/editor";
import { renderEditor } from "../../test/editor";
import { useNotices } from "../Notices";
import { ClashDialog } from "./AddFiles";

beforeEach(() => useNotices.setState({ items: [] }));
afterEach(() => {
  events.disconnect();
  vi.unstubAllGlobals();
});

const png = (name: string) => new File([new Uint8Array([1, 2, 3])], name, { type: "image/png" });
const drop = (el: Element, files: File[]) => fireEvent.drop(el, { dataTransfer: { files, types: ["Files"] } });
const notices = () => useNotices.getState().items.map((i) => i.text);
const reply = (outcome: string, path: string, status = 201) => new Response(JSON.stringify({ path, outcome }), { status });
const clash = () => new Response(JSON.stringify({ code: "target_exists", message: "A file with that name exists" }), { status: 409 });
const up = (path: string, mode: string) => `PUT /projects/p1/upload?path=${encodeURIComponent(path)}&on_clash=${mode}`;

test("add files: drop on a folder uploads into it", async () => {
  const file = png("fig.png");
  const { api } = renderEditor({ routes: { [up("chapters/fig.png", "ask")]: () => reply("written", "chapters/fig.png") } });
  drop(await screen.findByRole("treeitem", { name: /chapters/ }), [file]);
  await waitFor(() => expect(notices()).toEqual(["1 added"]));
  const call = api.calls.find((c) => c.key === up("chapters/fig.png", "ask"));
  expect(call?.body).toBe(file); // the raw file, not JSON
  // The tree is read again afterwards.
  expect(api.keys().filter((k) => k === "GET /projects/p1/tree").length).toBeGreaterThan(1);
});

test("add files: the empty area of the tree means the project root", async () => {
  const { api } = renderEditor({ routes: { [up("fig2.png", "ask")]: () => reply("written", "fig2.png") } });
  await screen.findByRole("treeitem", { name: /main\.tex/ });
  drop(screen.getByRole("tree", { name: "Project files" }), [png("fig2.png")]);
  await waitFor(() => expect(api.keys()).toContain(up("fig2.png", "ask")));
});

test("add files: the button picks files into the selected folder", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({ routes: { [up("chapters/a.png", "ask")]: () => reply("written", "chapters/a.png") } });
  await user.click(await screen.findByRole("treeitem", { name: /chapters/ }));
  expect(screen.getByRole("button", { name: "Add files…" })).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Choose files to add"), { target: { files: [png("a.png")] } });
  await waitFor(() => expect(api.keys()).toContain(up("chapters/a.png", "ask")));
});

test("add files: one clash question for the batch", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({
    routes: {
      [up("a.png", "ask")]: clash,
      [up("a.png", "replace")]: () => reply("replaced", "a.png"),
      [up("b.png", "replace")]: () => reply("replaced", "b.png"),
      [up("c.png", "replace")]: () => reply("written", "c.png"),
    },
  });
  drop(await screen.findByRole("tree", { name: "Project files" }), [png("a.png"), png("b.png"), png("c.png")]);
  const dialog = await screen.findByRole("dialog", { name: /a\.png/ });
  await waitFor(() => expect(within(dialog).getByRole("button", { name: "Skip" })).toHaveFocus()); // nothing destructive by default
  await user.click(within(dialog).getByRole("checkbox", { name: "Apply to all remaining clashes" }));
  await user.click(within(dialog).getByRole("button", { name: "Replace" }));
  await waitFor(() => expect(notices()).toEqual(["1 added, 2 replaced"]));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  // b and c went straight out with the chosen answer, one request each, in order.
  expect(api.keys().filter((k) => k.startsWith("PUT /projects/p1/upload"))).toEqual([up("a.png", "ask"), up("a.png", "replace"), up("b.png", "replace"), up("c.png", "replace")]);
});

test("add files: without apply to all, each clash asks again", async () => {
  const user = userEvent.setup();
  renderEditor({
    routes: {
      [up("a.png", "ask")]: clash,
      [up("b.png", "ask")]: clash,
      [up("b.png", "keep_both")]: () => reply("written", "b (2).png"),
    },
  });
  drop(await screen.findByRole("tree", { name: "Project files" }), [png("a.png"), png("b.png")]);
  await user.click(within(await screen.findByRole("dialog", { name: /a\.png/ })).getByRole("button", { name: "Skip" }));
  await user.click(within(await screen.findByRole("dialog", { name: /b\.png/ })).getByRole("button", { name: "Keep both" }));
  await waitFor(() => expect(notices()).toEqual(["1 added, 1 skipped"]));
});

const items = () => useNotices.getState().items;
const failed = (code: string, status: number, message: string, detail: unknown = null) =>
  new Response(JSON.stringify({ code, message, detail }), { status });

test("add files: too-large file shows the limit and continues with the rest", async () => {
  renderEditor({
    routes: {
      [up("big.pdf", "ask")]: () => failed("file_too_large", 413, "The file is too large to import", { limit_bytes: 536870912 }),
      [up("small.png", "ask")]: () => reply("written", "small.png"),
    },
  });
  drop(await screen.findByRole("tree", { name: "Project files" }), [png("big.pdf"), png("small.png")]);
  await waitFor(() => expect(items()).toHaveLength(1));
  expect(items()[0].text).toBe("1 added, 1 failed");
  expect(items()[0].details?.[0]).toMatch(/big\.pdf: too large \(the limit is 512.MB\)/);
  expect(items()[0].persistent).toBe(true);
});

test("add files: a batch where every file fails still shows a persistent summary with next steps", async () => {
  renderEditor({
    routes: {
      [up("a.png", "ask")]: () => failed("disk_full", 507, "Not enough disk space"),
      [up("b.png", "ask")]: () => failed("path_too_long", 400, "Path too long"),
      [up("c.png", "ask")]: () => failed("file_operation_failed", 500, "The file could not be written"),
    },
  });
  drop(await screen.findByRole("tree", { name: "Project files" }), [png("a.png"), png("b.png"), png("c.png")]);
  await waitFor(() => expect(items()).toHaveLength(1));
  expect(items()[0].text).toBe("3 failed");
  expect(items()[0].persistent).toBe(true);
  expect(items()[0].details).toEqual([
    "a.png: not enough disk space. Free some space, then add it again.",
    "b.png: the path is too long. Use a shorter name or folder.",
    "c.png: The file could not be written. Try adding it again.",
  ]);
});

test("add files: a file OneDrive couldn't fetch says so once, without asking to add it again", async () => {
  renderEditor({
    routes: {
      [up("a.png", "ask")]: () =>
        failed("cloud_file_unavailable", 503, "a.png is only in OneDrive and couldn't be downloaded. Start OneDrive or check your connection, then try again."),
    },
  });
  drop(await screen.findByRole("tree", { name: "Project files" }), [png("a.png")]);
  await waitFor(() => expect(items()).toHaveLength(1));
  expect(items()[0].details).toEqual([
    "a.png: it's only in OneDrive and couldn't be downloaded. Start OneDrive or check your connection, then try again.",
  ]);
});

test("add files: a drop during a running batch waits and uploads after it", async () => {
  let release!: () => void;
  const gate = new Promise<void>((r) => (release = r));
  const { api } = renderEditor({
    routes: {
      [up("a.png", "ask")]: async () => {
        await gate;
        return reply("written", "a.png");
      },
      [up("b.png", "ask")]: () => reply("written", "b.png"),
    },
  });
  const tree = await screen.findByRole("tree", { name: "Project files" });
  drop(tree, [png("a.png")]);
  await waitFor(() => expect(api.keys()).toContain(up("a.png", "ask")));
  drop(tree, [png("b.png")]);
  expect(api.keys()).not.toContain(up("b.png", "ask")); // not started yet
  release();
  await waitFor(() => expect(notices()).toEqual(["1 added", "1 added"]));
  expect(api.keys().filter((k) => k.startsWith("PUT /projects/p1/upload"))).toEqual([up("a.png", "ask"), up("b.png", "ask")]);
});

test("add files: a dropped folder is left out with a notice", async () => {
  const { api } = renderEditor({ routes: { [up("a.png", "ask")]: () => reply("written", "a.png") } });
  const item = (kind: string, file: File, dir: boolean) => ({ kind, getAsFile: () => file, webkitGetAsEntry: () => ({ isDirectory: dir }) });
  const dataTransfer = { types: ["Files"], files: [], items: [item("file", png("a.png"), false), item("file", png("stuff"), true)] };
  fireEvent.drop(await screen.findByRole("tree", { name: "Project files" }), { dataTransfer });
  await waitFor(() => expect(notices()).toEqual(["Folders can't be added yet. Add the files inside them instead.", "1 added"]));
  expect(api.keys().filter((k) => k.startsWith("PUT /projects/p1/upload"))).toEqual([up("a.png", "ask")]);
});

test("add files: a name that needs escaping reaches the request encoded", async () => {
  const name = "fig #1 & ü.png";
  const { api } = renderEditor({ routes: { [up(`chapters/${name}`, "ask")]: () => reply("written", `chapters/${name}`) } });
  drop(await screen.findByRole("treeitem", { name: /chapters/ }), [png(name)]);
  await waitFor(() => expect(api.keys()).toContain("PUT /projects/p1/upload?path=chapters%2Ffig%20%231%20%26%20%C3%BC.png&on_clash=ask"));
});
test("add files: summary notice counts", async () => {
  const user = userEvent.setup();
  renderEditor({
    routes: {
      [up("new.png", "ask")]: () => reply("written", "new.png"),
      [up("old.png", "ask")]: clash,
      [up("old.png", "replace")]: () => reply("replaced", "old.png"),
      [up("same.png", "ask")]: clash,
    },
  });
  drop(await screen.findByRole("tree", { name: "Project files" }), [png("new.png"), png("old.png"), png("same.png")]);
  await user.click(within(await screen.findByRole("dialog", { name: /old\.png/ })).getByRole("button", { name: "Replace" }));
  await user.click(within(await screen.findByRole("dialog", { name: /same\.png/ })).getByRole("button", { name: "Skip" }));
  await waitFor(() => expect(notices()).toEqual(["1 added, 1 replaced, 1 skipped"]));
});

const source = (path: string, content: string) => ({ path, content, hash: "h1", encoding: "utf-8", eol: "lf", warnings: [] });

test("add files: a file dropped on the editor is neither pasted into the text nor uploaded", async () => {
  const { api } = renderEditor({ routes: { "GET /projects/p1/file?path=main.tex": source("main.tex", "abc") } });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  const text = screen.getByRole("textbox", { name: "Text of main.tex" });
  const over = fireEvent.dragOver(text, { dataTransfer: { files: [], types: ["Files"], dropEffect: "copy" } });
  expect(over).toBe(false); // default prevented: the browser doesn't take the file
  const dropped = fireEvent.drop(text, { dataTransfer: { files: [new File(["x"], "refs.bib")], types: ["Files"] } });
  expect(dropped).toBe(false);
  await act(() => new Promise((r) => setTimeout(r, 50)));
  const view = EditorView.findFromDOM(document.querySelector(".cm-editor") as HTMLElement)!;
  expect(view.state.doc.toString()).toBe("abc");
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "abc", unsaved: false });
  expect(api.keys().filter((k) => k.startsWith("PUT /projects/p1/"))).toEqual([]); // no upload, no draft
});

test("add files: a text drag in the editor still reaches CodeMirror's own drop handling", async () => {
  renderEditor({ routes: { "GET /projects/p1/file?path=main.tex": source("main.tex", "abc") } });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  const getData = vi.fn(() => "moved");
  // jsdom has no layout, so CodeMirror can't place the text; that it reads the dragged text shows the drop wasn't refused.
  fireEvent.drop(screen.getByRole("textbox", { name: "Text of main.tex" }), {
    dataTransfer: { files: [], types: ["text/plain"], getData },
  });
  expect(getData).toHaveBeenCalled();
});

test("clash dialog: without canReplace there is no Replace, and the reason shows", () => {
  const onAnswer = vi.fn();
  render(<ClashDialog name="plot.png" canReplace={false} whyNot="It is a main file." onAnswer={onAnswer} />);
  const dialog = screen.getByRole("dialog", { name: "plot.png already exists" });
  expect(within(dialog).queryByRole("button", { name: "Replace" })).not.toBeInTheDocument();
  expect(dialog).toHaveTextContent("It is a main file.");
  fireEvent.click(within(dialog).getByRole("button", { name: "Keep both" }));
  expect(onAnswer).toHaveBeenCalledExactlyOnceWith("keep_both", false);
});

test("clash dialog: Escape skips an upload, but calls off where there is a Cancel", async () => {
  const user = userEvent.setup();
  const onAnswer = vi.fn();
  const onCancel = vi.fn();
  const { rerender } = render(<ClashDialog name="plot.png" onAnswer={onAnswer} />);
  expect(screen.queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
  await user.keyboard("{Escape}");
  expect(onAnswer).toHaveBeenCalledExactlyOnceWith("skip", false);
  rerender(<ClashDialog name="plot.png" onAnswer={onAnswer} onCancel={onCancel} />);
  await user.keyboard("{Escape}");
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  expect(onCancel).toHaveBeenCalledTimes(2);
  expect(onAnswer).toHaveBeenCalledTimes(1);
});
