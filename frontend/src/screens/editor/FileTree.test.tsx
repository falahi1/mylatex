import { afterEach, expect, test, vi } from "vitest";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { events } from "../../api/events";
import { useEditor } from "../../stores/editor";
import { renderEditor } from "../../test/editor";
import { mainFile, profile, project, treeFixture } from "../../test/fixtures";
import { fakeEvents } from "../../test/socket";
import { useNotices } from "../Notices";

afterEach(() => {
  events.disconnect();
  vi.unstubAllGlobals();
});

const item = (name: RegExp | string) => screen.findByRole("treeitem", { name });

test("file tree: main file marked, leftovers dimmed with tooltip, unsaved dot", async () => {
  renderEditor({ unsaved: ["main.tex"] });
  const main = await item(/^main\.tex/);
  expect(within(main).getByText("main")).toBeInTheDocument();
  expect(within(main).getByText("unsaved, draft kept")).toBeInTheDocument();
  const aux = await item(/main\.aux/);
  expect(within(aux).getByText("leftover")).toBeInTheDocument();
  expect(aux).toHaveAttribute("title", expect.stringMatching(/never deletes/));
  const bib = await item(/refs\.bib/);
  expect(within(bib).queryByText("leftover")).not.toBeInTheDocument();
  expect(screen.getByRole("tree", { name: "Project files" })).toBeInTheDocument();
});

test("file tree: arrow keys move, Right opens a folder, Enter opens a file", async () => {
  const user = userEvent.setup();
  const { cmd } = renderEditor();
  const folder = await item(/chapters/);
  expect(folder).toHaveAttribute("aria-expanded", "false");
  folder.focus();
  await user.keyboard("{ArrowRight}");
  expect(folder).toHaveAttribute("aria-expanded", "true");
  await user.keyboard("{ArrowDown}");
  expect(await item(/intro\.tex/)).toHaveFocus();
  await user.keyboard("{Enter}");
  expect(cmd.onOpenFile).toHaveBeenCalledWith("chapters/intro.tex");
  await user.keyboard("{ArrowLeft}");
  expect(folder).toHaveFocus();
});

test("file tree: Set as main file patches default_root", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({ routes: { "PATCH /projects/p1": project({ default_root: "chapters/intro.tex" }) } });
  await user.click(await item(/chapters/));
  const intro = await item(/intro\.tex/);
  fireEvent.contextMenu(intro);
  expect(screen.getAllByRole("menuitem").map((m) => m.textContent)).toEqual([
    "Open",
    "Set as main file",
    "RenameF2",
    "DeleteDel",
    "Copy path",
    "Show in Explorer",
  ]);
  await user.click(screen.getByRole("menuitem", { name: "Set as main file" }));
  expect(api.calls.find((c) => c.key === "PATCH /projects/p1")?.body).toEqual({ default_root: "chapters/intro.tex" });
});

test("file tree: New file creates it from an inline name", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({ routes: { "POST /projects/p1/file/create": undefined } });
  await item(/main\.tex/);
  await user.click(screen.getByRole("button", { name: "New file" }));
  await user.type(screen.getByRole("textbox", { name: "New file name" }), "notes.tex{Enter}");
  await waitFor(() =>
    expect(api.calls.find((c) => c.key === "POST /projects/p1/file/create")?.body).toEqual({ path: "notes.tex", kind: "file" }),
  );
});

test("file tree: a refused New folder says so", async () => {
  const user = userEvent.setup();
  renderEditor({
    routes: {
      "POST /projects/p1/file/create": () => {
        throw new Error("x");
      },
    },
  });
  await item(/main\.tex/);
  await user.click(screen.getByRole("button", { name: "New folder" }));
  await user.type(screen.getByRole("textbox", { name: "New folder name" }), "figs{Enter}");
  expect(await screen.findByRole("alert")).toBeInTheDocument();
});

test("file tree: Rename edits inline and posts from/to", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({ routes: { "POST /projects/p1/file/rename": undefined } });
  fireEvent.contextMenu(await item(/refs\.bib/));
  await user.click(screen.getByRole("menuitem", { name: /^Rename/ }));
  const input = screen.getByRole("textbox", { name: "New name for refs.bib" });
  await user.clear(input);
  await user.type(input, "library.bib{Enter}");
  await waitFor(() =>
    expect(api.calls.find((c) => c.key === "POST /projects/p1/file/rename")?.body).toEqual({ from: "refs.bib", to: "library.bib" }),
  );
});

test("file tree: Delete asks first, with Cancel as the default", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({ routes: { "POST /projects/p1/file/trash": undefined } });
  fireEvent.contextMenu(await item(/fig\.png/));
  await user.click(screen.getByRole("menuitem", { name: /^Delete/ }));
  const dialog = screen.getByRole("dialog", { name: "Delete fig.png?" });
  expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
  expect(api.keys()).not.toContain("POST /projects/p1/file/trash");
  await user.click(within(dialog).getByRole("button", { name: "Move to Recycle Bin" }));
  await waitFor(() => expect(api.calls.find((c) => c.key === "POST /projects/p1/file/trash")?.body).toEqual({ paths: ["fig.png"] }));
});

class FakeSocket {
  static last: FakeSocket;
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor() {
    FakeSocket.last = this;
  }
  close() {}
}

test("file tree: reloads on file.tree_changed for this project only", async () => {
  vi.stubGlobal("WebSocket", FakeSocket);
  const { api } = renderEditor();
  await item(/main\.tex/);
  events.connect();
  const count = () => api.keys().filter((k) => k === "GET /projects/p1/tree").length;
  const send = (project_id: string) =>
    act(() => FakeSocket.last.onmessage!({ data: JSON.stringify({ type: "file.tree_changed", ts: "", seq: 1, project_id }) }));
  const before = count();
  send("p2");
  expect(count()).toBe(before);
  send("p1");
  await waitFor(() => expect(count()).toBe(before + 1));
});

test("file tree and save badge: a closed tab with unsaved edits keeps its dot and its count", async () => {
  renderEditor({ unsaved: ["main.tex"] });
  expect(within(await item(/^main\.tex/)).getByText("unsaved, draft kept")).toBeInTheDocument();
  act(() => useEditor.getState().close("main.tex"));
  expect(within(await item(/^main\.tex/)).getByText("unsaved, draft kept")).toBeInTheDocument();
  expect(screen.getByText(/^1 unsaved/)).toBeInTheDocument();
});

async function renameInTree(user: ReturnType<typeof userEvent.setup>, row: RegExp, from: string, to: string) {
  fireEvent.contextMenu(await item(row));
  await user.click(screen.getByRole("menuitem", { name: /^Rename/ }));
  const input = screen.getByRole("textbox", { name: `New name for ${from}` });
  await user.clear(input);
  await user.type(input, `${to}{Enter}`);
}

test("file tree: a file with unsaved edits, or a folder holding one, isn't renamed until it is saved", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({ unsaved: ["main.tex"], routes: { "POST /projects/p1/file/rename": undefined } });
  await renameInTree(user, /^main\.tex/, "main.tex", "thesis.tex");
  expect(await screen.findByRole("alert")).toHaveTextContent("Save main.tex first, then rename.");
  expect(api.keys()).not.toContain("POST /projects/p1/file/rename");

  // A closed tab's kept edits count too, and so does any file under a renamed folder.
  act(() => {
    const kept = useEditor.getState().tabs[0];
    useEditor.getState().close("main.tex");
    useEditor.setState({ tabs: [{ ...kept, path: "chapters/intro.tex" }], active: "chapters/intro.tex" });
  });
  await renameInTree(user, /^main\.tex/, "main.tex", "thesis.tex");
  expect(await screen.findByRole("alert")).toHaveTextContent("Save main.tex first, then rename.");
  await renameInTree(user, /^chapters/, "chapters", "parts");
  expect(await screen.findByRole("alert")).toHaveTextContent("Save intro.tex first, then rename.");
  expect(api.keys()).not.toContain("POST /projects/p1/file/rename");
});

test("file tree: after a rename, open tabs follow the file when files.moved says so, and its old markers go", async () => {
  const user = userEvent.setup();
  const { emit } = fakeEvents();
  const { api } = renderEditor({ unsaved: ["chapters/intro.tex"], routes: { "POST /projects/p1/file/rename": undefined } });
  act(() =>
    useEditor.setState((s) => ({
      tabs: s.tabs.map((t) => ({ ...t, unsaved: false })),
      active: "chapters/intro.tex",
      markers: { "chapters/intro.tex": [{ line: 1, severity: "error", message: "Undefined control sequence." }] },
    })),
  );
  await renameInTree(user, /^chapters/, "chapters", "parts");
  await waitFor(() => expect(api.calls.find((c) => c.key === "POST /projects/p1/file/rename")?.body).toEqual({ from: "chapters", to: "parts" }));
  await waitFor(() => expect(screen.queryByRole("textbox", { name: "New name for chapters" })).not.toBeInTheDocument());
  // Not the tree's to do: by now another file could be at the old path.
  expect(useEditor.getState().tabs.map((t) => t.path)).toEqual(["chapters/intro.tex"]);
  act(() => emit("files.moved", { project_id: "p1", moves: [{ from: "chapters", to: "parts" }], edited: [] }));
  expect(useEditor.getState().tabs.map((t) => t.path)).toEqual(["parts/intro.tex"]);
  expect(useEditor.getState().active).toBe("parts/intro.tex");
  expect(useEditor.getState().markers).toEqual({});
});

const hhmm = (iso: string) => {
  const d = new Date(iso);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};
const deps = (over: Record<string, unknown> = {}) => ({
  unused: [],
  estimated_for: [],
  last_builds: [{ root: "main.tex", profile_name: "Final", finished_at: "2026-12-19T14:02:00+00:00" }],
  ...over,
});
const DEPS = "GET /projects/p1/analysis/dependencies";

test("unused files: dimmed with an unused mark and the last builds in the tooltip", async () => {
  renderEditor({ routes: { [DEPS]: deps({ unused: ["refs.bib"] }) } });
  const bib = await screen.findByRole("treeitem", { name: /^refs\.bib, unused/ });
  expect(within(bib).getByText("unused")).toBeInTheDocument();
  expect(bib).toHaveAttribute("title", `No main file uses this file (last builds: main.tex ${hhmm("2026-12-19T14:02:00+00:00")})`);
  const main = await item(/^main\.tex/);
  expect(within(main).queryByText("unused")).not.toBeInTheDocument();
});

test("unused files: a folder is marked only when all its files are unused", async () => {
  const { unmount } = renderEditor({ routes: { [DEPS]: deps({ unused: ["chapters/intro.tex"] }) } });
  expect(await screen.findByRole("treeitem", { name: /^chapters, unused/ })).toBeInTheDocument();
  unmount();
  renderEditor({ routes: { [DEPS]: deps({ unused: ["fig.png"] }) } });
  await screen.findByRole("treeitem", { name: /^fig\.png, unused/ });
  expect(screen.getByRole("treeitem", { name: /^chapters$/ })).toBeInTheDocument();
});

test("unused files: an estimate says which main file has not been built", async () => {
  renderEditor({ routes: { [DEPS]: deps({ unused: ["refs.bib"], estimated_for: ["slides.tex"], last_builds: [] }) } });
  const bib = await screen.findByRole("treeitem", { name: /^refs\.bib, unused/ });
  expect(bib).toHaveAttribute("title", "No main file uses this file (estimated: slides.tex has not been built yet)");
});

test("unused files: Hide unused hides marked files and folders that become empty", async () => {
  const user = userEvent.setup();
  renderEditor({ routes: { [DEPS]: deps({ unused: ["refs.bib", "chapters/intro.tex"] }) } });
  await screen.findByRole("treeitem", { name: /^refs\.bib, unused/ });
  await user.click(screen.getByRole("button", { name: "File tree options" }));
  await user.click(screen.getByRole("menuitem", { name: /Hide unused/ }));
  expect(screen.queryByRole("treeitem", { name: /refs\.bib/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("treeitem", { name: /chapters/ })).not.toBeInTheDocument();
  expect(screen.getByRole("treeitem", { name: /^main\.tex/ })).toBeInTheDocument();
  expect(screen.getByRole("treeitem", { name: /fig\.png/ })).toBeInTheDocument();
});

test("unused files: marks refresh on build.finished and on tree changes", async () => {
  vi.stubGlobal("WebSocket", FakeSocket);
  let answer = deps();
  const { api } = renderEditor({ routes: { [DEPS]: () => answer } });
  await item(/^main\.tex/);
  events.connect();
  const count = () => api.keys().filter((k) => k === DEPS).length;
  const send = (type: string, project_id = "p1") =>
    act(() => FakeSocket.last.onmessage!({ data: JSON.stringify({ type, ts: "", seq: 1, project_id, build_id: "b" }) }));
  const before = count();
  answer = deps({ unused: ["refs.bib"] });
  send("build.finished");
  expect(await screen.findByRole("treeitem", { name: /^refs\.bib, unused/ })).toBeInTheDocument();
  const afterOwn = count();
  expect(afterOwn).toBeGreaterThan(before);
  send("build.finished", "p2");
  expect(count()).toBe(afterOwn);
  answer = deps();
  send("file.tree_changed");
  await waitFor(() => expect(screen.queryByRole("treeitem", { name: /unused/ })).not.toBeInTheDocument());
});

test("unused files: an empty unused list marks nothing", async () => {
  renderEditor({ routes: { [DEPS]: deps({ last_builds: [] }) } });
  await item(/^refs\.bib/);
  expect(screen.queryByText("unused")).not.toBeInTheDocument();
});

test("unused files: no marks when the dependencies request fails", async () => {
  const { api } = renderEditor({ routes: { [DEPS]: () => { throw new Error("x"); } } });
  await item(/^refs\.bib/);
  await waitFor(() => expect(api.keys()).toContain(DEPS));
  expect(screen.queryByText("unused")).not.toBeInTheDocument();
});

test("unused files: marks refresh when a main file is added", async () => {
  vi.stubGlobal("WebSocket", FakeSocket);
  let p = project();
  const { api } = renderEditor({ routes: { [DEPS]: deps(), "GET /projects/p1": () => p } });
  await item(/^main\.tex/);
  events.connect();
  const count = () => api.keys().filter((k) => k === DEPS).length;
  await waitFor(() => expect(count()).toBeGreaterThan(0));
  const before = count();
  p = project({ main_files: [mainFile(), mainFile({ id: "r2", rel_path: "slides.tex", profiles: [profile({ id: "pr2" })] })] });
  act(() => FakeSocket.last.onmessage!({ data: JSON.stringify({ type: "projects.changed", ts: "", seq: 1, project_id: "p1", kind: "main_files" }) }));
  await waitFor(() => expect(count()).toBe(before + 1));
});

const row = (name: RegExp) => screen.getByRole("treeitem", { name });
const selectedRows = () =>
  within(screen.getByRole("tree"))
    .getAllByRole("treeitem", { selected: true })
    .map((r) => r.dataset.path);
/** The tree's own count, among the editor's other status regions. */
const counted = () => screen.getAllByRole("status").map((s) => s.textContent).find((t) => / selected$/.test(t ?? ""));

async function ctrlClick(user: ReturnType<typeof userEvent.setup>, ...names: RegExp[]) {
  await user.keyboard("{Control>}");
  for (const name of names) await user.click(await item(name));
  await user.keyboard("{/Control}");
}

test("selecting several: Ctrl+click and Shift+click select without opening, a plain click selects one and opens it", async () => {
  const user = userEvent.setup();
  const { cmd } = renderEditor();
  await ctrlClick(user, /^main\.tex/, /^refs\.bib/, /^chapters/);
  expect(screen.getByRole("tree")).toHaveAttribute("aria-multiselectable", "true");
  expect(selectedRows()).toEqual(["chapters", "main.tex", "refs.bib"]);
  expect(row(/^fig\.png/)).toHaveAttribute("aria-selected", "false");
  expect(counted()).toBe("3 items selected");
  expect(row(/^chapters/)).toHaveAttribute("aria-expanded", "false");
  expect(screen.getAllByRole("treeitem").filter((r) => r.tabIndex === 0)).toEqual([row(/^chapters/)]);

  await user.keyboard("{Shift>}");
  await user.click(row(/^main\.aux/));
  await user.keyboard("{/Shift}");
  expect(selectedRows()).toEqual(["chapters", "main.tex", "main.aux"]);
  expect(cmd.onOpenFile).not.toHaveBeenCalled();

  await user.click(row(/^refs\.bib/));
  expect(selectedRows()).toEqual(["refs.bib"]);
  expect(counted()).toBe("1 item selected");
  expect(cmd.onOpenFile).toHaveBeenCalledExactlyOnceWith("refs.bib");
});

test("selecting several: by keyboard, with the focus on the row that moved", async () => {
  const user = userEvent.setup();
  renderEditor();
  await item(/^main\.tex/);
  act(() => row(/^chapters/).focus());
  await user.keyboard("{ArrowDown}{Shift>}{ArrowDown}{ArrowDown}{/Shift}");
  expect(selectedRows()).toEqual(["main.tex", "main.aux", "fig.png"]);
  expect(row(/^fig\.png/)).toHaveFocus();
  await user.keyboard("{Shift>}{ArrowUp}{/Shift}");
  expect(selectedRows()).toEqual(["main.tex", "main.aux"]);
  await user.keyboard("{Control>}{ArrowDown}{ArrowDown}{/Control}");
  expect(selectedRows()).toEqual(["main.tex", "main.aux"]);
  expect(row(/^refs\.bib/)).toHaveFocus();
  expect(row(/^refs\.bib/)).toHaveAttribute("tabindex", "0");
  await user.keyboard("{Control>} {/Control}");
  expect(selectedRows()).toEqual(["main.tex", "main.aux", "refs.bib"]);
  await user.keyboard("{Control>}a{/Control}");
  expect(selectedRows()).toEqual(["chapters", "main.tex", "main.aux", "fig.png", "refs.bib"]);
  await user.keyboard("{Escape}");
  expect(selectedRows()).toEqual(["refs.bib"]);
  await user.keyboard("{ArrowUp}");
  expect(selectedRows()).toEqual(["fig.png"]);
});

test("selecting several: F2 and Enter do nothing, Delete asks for all of them", async () => {
  const user = userEvent.setup();
  const { cmd } = renderEditor();
  await ctrlClick(user, /^main\.tex/, /^refs\.bib/);
  await user.keyboard("{F2}{Enter}");
  expect(screen.queryByRole("textbox", { name: /^New name/ })).not.toBeInTheDocument();
  expect(cmd.onOpenFile).not.toHaveBeenCalled();
  await user.keyboard("{Delete}");
  expect(screen.getByRole("dialog", { name: "Delete 2 items?" })).toBeInTheDocument();
});

test("selecting several: a key on a row outside the selection acts on that row alone", async () => {
  const user = userEvent.setup();
  renderEditor();
  await ctrlClick(user, /^main\.tex/, /^fig\.png/);
  await user.keyboard("{Control>}{ArrowDown}{/Control}{Delete}");
  expect(screen.getByRole("dialog", { name: "Delete refs.bib?" })).toBeInTheDocument();
  expect(row(/^refs\.bib/)).toHaveAttribute("aria-selected", "true");
  expect(row(/^main\.tex/)).toHaveAttribute("aria-selected", "false");
});

test("selecting several: a right-click on a selected row keeps them, on another row selects that one", async () => {
  const user = userEvent.setup();
  renderEditor();
  await ctrlClick(user, /^main\.tex/, /^refs\.bib/);
  fireEvent.contextMenu(row(/^main\.tex/));
  expect(selectedRows()).toEqual(["main.tex", "refs.bib"]);
  const disabled = () =>
    screen
      .getAllByRole("menuitem")
      .filter((m) => m.getAttribute("aria-disabled") === "true")
      .map((m) => m.textContent);
  expect(disabled()).toEqual(["Open", "Set as main file", "RenameF2", "Show in Explorer"]);
  await user.keyboard("{Escape}");
  fireEvent.contextMenu(row(/^fig\.png/));
  expect(selectedRows()).toEqual(["fig.png"]);
  expect(disabled()).toEqual([]);
});

test("selecting several: Delete posts every top item in one request, a folder standing for what is in it", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({ routes: { "POST /projects/p1/file/trash": undefined } });
  await user.click(await item(/^chapters/));
  await ctrlClick(user, /^refs\.bib/, /^intro\.tex/, /^fig\.png/);
  expect(selectedRows()).toEqual(["chapters", "chapters/intro.tex", "fig.png", "refs.bib"]);
  expect(counted()).toBe("3 items selected");
  fireEvent.contextMenu(row(/^fig\.png/));
  await user.click(screen.getByRole("menuitem", { name: /^Delete/ }));
  const dialog = screen.getByRole("dialog", { name: "Delete 3 items?" });
  await user.click(within(dialog).getByRole("button", { name: "Move to Recycle Bin" }));
  await waitFor(() =>
    expect(api.calls.filter((c) => c.key === "POST /projects/p1/file/trash").map((c) => c.body)).toEqual([
      { paths: ["chapters", "fig.png", "refs.bib"] },
    ]),
  );
});

test("selecting several: Copy path copies one path per line", async () => {
  const user = userEvent.setup();
  renderEditor({ project: project({ path: "C:\\work\\thesis" }) });
  await ctrlClick(user, /^refs\.bib/, /^main\.tex/);
  fireEvent.contextMenu(row(/^refs\.bib/));
  await user.click(screen.getByRole("menuitem", { name: "Copy path" }));
  expect(await navigator.clipboard.readText()).toBe("C:\\work\\thesis\\main.tex\nC:\\work\\thesis\\refs.bib");
});

test("selecting several: items hidden by a closed folder or Hide unused aren't counted", async () => {
  const user = userEvent.setup();
  renderEditor({ routes: { [DEPS]: deps({ unused: ["refs.bib"] }) } });
  await screen.findByRole("treeitem", { name: /^refs\.bib, unused/ });
  await user.click(row(/^chapters/));
  await ctrlClick(user, /^chapters/, /^intro\.tex/, /^main\.tex/, /^refs\.bib/);
  expect(counted()).toBe("3 items selected");
  await user.click(screen.getByRole("button", { name: "File tree options" }));
  await user.click(screen.getByRole("menuitem", { name: /Hide unused/ }));
  expect(counted()).toBe("2 items selected");
  act(() => row(/^chapters/).focus());
  await user.keyboard("{ArrowLeft}");
  expect(selectedRows()).toEqual(["main.tex"]);
  expect(counted()).toBe("1 item selected");
});

test("selecting several: a moved file stays selected at its new place", async () => {
  const user = userEvent.setup();
  const { emit } = fakeEvents();
  let tree = treeFixture;
  renderEditor({ routes: { "GET /projects/p1/tree": () => tree } });
  await ctrlClick(user, /^main\.tex/, /^refs\.bib/);
  tree = {
    ...treeFixture,
    root: { ...treeFixture.root, children: treeFixture.root.children!.map((n) => (n.path === "refs.bib" ? { ...n, name: "library.bib", path: "library.bib" } : n)) },
  };
  act(() => {
    emit("files.moved", { project_id: "p2", moves: [{ from: "main.tex", to: "x.tex" }], edited: [] });
    emit("files.moved", { project_id: "p1", moves: [{ from: "refs.bib", to: "library.bib" }], edited: [] });
    emit("file.tree_changed", { project_id: "p1" });
  });
  await item(/^library\.bib/);
  expect(selectedRows()).toEqual(["main.tex", "library.bib"]);
});

test("selecting several: New file goes to the selected folder, though the focus has moved on", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({ routes: { "POST /projects/p1/file/create": undefined } });
  await ctrlClick(user, /^chapters/);
  await user.keyboard("{Control>}{ArrowDown}{/Control}");
  await user.click(screen.getByRole("button", { name: "New file" }));
  await user.type(screen.getByRole("textbox", { name: "New file name" }), "notes.tex{Enter}");
  await waitFor(() =>
    expect(api.calls.find((c) => c.key === "POST /projects/p1/file/create")?.body).toEqual({ path: "chapters/notes.tex", kind: "file" }),
  );
});

const CHANGED = "The files changed. Check the selection and delete again.";
const notices = () => useNotices.getState().items.map((i) => i.text);

/** An open Delete dialog for `names`, and what other windows then do: rename files, and have the tree read again. */
async function whileDeleting(...names: RegExp[]) {
  useNotices.setState({ items: [] });
  const user = userEvent.setup();
  const { emit } = fakeEvents();
  let tree = treeFixture;
  const { api } = renderEditor({ routes: { "GET /projects/p1/tree": () => tree, "POST /projects/p1/file/trash": undefined } });
  await ctrlClick(user, ...names);
  await user.keyboard("{Delete}");
  expect(screen.getByRole("dialog", { name: /^Delete/ })).toBeInTheDocument();
  const nodes = treeFixture.root.children!;
  return {
    user,
    api,
    /** The tree is read again; `rename` maps old top-level names to new ones, null for a file that is gone. */
    reload: async (rename: Record<string, string | null>) => {
      tree = {
        ...treeFixture,
        root: {
          ...treeFixture.root,
          children: nodes.flatMap((n) => {
            const name = rename[n.name] === undefined ? n.name : rename[n.name];
            return name === null ? [] : [{ ...n, name, path: name }];
          }),
        },
      };
      const reads = () => api.keys().filter((k) => k === "GET /projects/p1/tree").length;
      const before = reads();
      act(() => emit("file.tree_changed", { project_id: "p1" }));
      await waitFor(() => expect(reads()).toBe(before + 1));
      await act(async () => {});
    },
    moved: (from: string, to: string, project_id = "p1") => act(() => emit("files.moved", { project_id, moves: [{ from, to }], edited: [] })),
  };
}

const expectClosed = (api: { keys: () => string[] }) => {
  expect(screen.queryByRole("dialog", { name: /^Delete/ })).not.toBeInTheDocument();
  expect(notices()).toEqual([CHANGED]);
  expect(api.keys()).not.toContain("POST /projects/p1/file/trash");
};

const SWAP = { "refs.bib": "zold.bib", "fig.png": "refs.bib" };

test.each(["the news", "the tree"])("deleting: closes when another file took an item's name, %s first", async (first) => {
  const t = await whileDeleting(/^main\.tex/, /^refs\.bib/);
  if (first === "the tree") {
    await t.reload(SWAP);
    expect(await item(/^zold\.bib/)).toBeInTheDocument();
  }
  t.moved("refs.bib", "zold.bib");
  t.moved("fig.png", "refs.bib");
  if (first === "the news") await t.reload(SWAP);
  expectClosed(t.api);
});

test.each(["the news", "the tree"])("deleting: closes when an item was renamed, %s first", async (first) => {
  const t = await whileDeleting(/^main\.tex/, /^refs\.bib/, /^fig\.png/);
  if (first === "the tree") await t.reload({ "refs.bib": "zold.bib" });
  else t.moved("refs.bib", "zold.bib");
  expectClosed(t.api);
  if (first === "the tree") t.moved("refs.bib", "zold.bib");
  else await t.reload({ "refs.bib": "zold.bib" });
  expectClosed(t.api); // and says so once
});

test("deleting: closes when one of three items was deleted elsewhere", async () => {
  const t = await whileDeleting(/^main\.tex/, /^refs\.bib/, /^fig\.png/);
  await t.reload({ "refs.bib": null });
  expectClosed(t.api);
});

test("deleting: a single item is watched the same way", async () => {
  const t = await whileDeleting(/^refs\.bib/);
  t.moved("refs.bib", "zold.bib");
  expectClosed(t.api);
});

test("deleting: closes when something is moved into or out of a folder to be deleted", async () => {
  const t = await whileDeleting(/^chapters/);
  t.moved("main.tex", "chapters/main.tex");
  expectClosed(t.api);
});

test("deleting: other changes, and other projects', leave the dialog open", async () => {
  const t = await whileDeleting(/^main\.tex/, /^refs\.bib/);
  t.moved("refs.bib", "zold.bib", "p2");
  t.moved("fig.png", "plot.png");
  await t.reload({ "fig.png": "plot.png" });
  expect(notices()).toEqual([]);
  await t.user.click(within(screen.getByRole("dialog", { name: "Delete 2 items?" })).getByRole("button", { name: "Move to Recycle Bin" }));
  await waitFor(() => expect(t.api.calls.find((c) => c.key === "POST /projects/p1/file/trash")?.body).toEqual({ paths: ["main.tex", "refs.bib"] }));
});

test("deleting: a failed delete shows the message and reads the tree again", async () => {
  const user = userEvent.setup();
  const message = "Could not move refs.bib to the Recycle Bin. 1 item was already deleted.";
  const { api } = renderEditor({
    routes: { "POST /projects/p1/file/trash": () => new Response(JSON.stringify({ code: "trash_failed", message }), { status: 500 }) },
  });
  await ctrlClick(user, /^main\.tex/, /^refs\.bib/);
  await user.keyboard("{Delete}");
  const reads = () => api.keys().filter((k) => k === "GET /projects/p1/tree").length;
  const before = reads();
  await user.click(screen.getByRole("button", { name: "Move to Recycle Bin" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(message);
  await waitFor(() => expect(reads()).toBe(before + 1));
});
