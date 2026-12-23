import { afterEach, expect, test, vi } from "vitest";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { events } from "../../api/events";
import { useEditor } from "../../stores/editor";
import { renderEditor } from "../../test/editor";
import { mainFile, profile, project, treeFixture } from "../../test/fixtures";
import { fakeEvents } from "../../test/socket";
import type { TreeNode, TreeOut } from "../../api/types";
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
    "Move to…",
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

const PREVIEW = "POST /projects/p1/files/move/preview";
const MOVE = "POST /projects/p1/files/move";
type Items = { items: { from: string; to: string }[] };
const nothing = { macro_paths: 0, cloud_only: [], unread: [], moved_styles: [], mentions: [] };
/** The backend's answers to a move that has nothing to ask; `over` changes the preview. */
const moveRoutes = (over: Record<string, unknown> = {}) => ({
  [PREVIEW]: (b: unknown) => ({ items: (b as Items).items, clashes: [], edits: [], unfixable: [], unchecked: nothing, blocked: [], token: "t", ...over }),
  [MOVE]: (b: unknown) => ({ moves: (b as Items).items, edited: [], kept_aside: [], unchecked: nothing }),
});
const sentItems = (api: { calls: { key: string; body: unknown }[] }) => api.calls.filter((c) => c.key === MOVE).map((c) => (c.body as Items).items);

test("file tree: Rename edits inline and moves from/to", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({ routes: moveRoutes() });
  fireEvent.contextMenu(await item(/refs\.bib/));
  await user.click(screen.getByRole("menuitem", { name: /^Rename/ }));
  const input = screen.getByRole("textbox", { name: "New name for refs.bib" });
  await user.clear(input);
  await user.type(input, "library.bib{Enter}");
  await waitFor(() => expect(sentItems(api)).toEqual([[{ from: "refs.bib", to: "library.bib" }]]));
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

test("file tree: a rename the backend refuses says why in the Rename dialog, and the row has the focus again", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({ routes: moveRoutes({ blocked: [{ code: "unsaved", path: "chapters/intro.tex", only_updates: false }] }) });
  await renameInTree(user, /^chapters/, "chapters", "parts");
  const dialog = await screen.findByRole("dialog", { name: "Rename chapters" });
  expect(within(dialog).getByRole("alert")).toHaveTextContent("Save intro.tex first, then rename.");
  expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
  await user.keyboard("{Enter}");
  await waitFor(() => expect(screen.getByRole("treeitem", { name: /^chapters/ })).toHaveFocus());
  expect(api.keys()).not.toContain(MOVE);
});

test("file tree: renaming to a taken name shows the error and keeps the name being typed", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({
    routes: moveRoutes({ items: [], clashes: [{ from: "refs.bib", to: "main.tex", can_replace: false, why_not: "It is a main file." }] }),
  });
  await renameInTree(user, /^refs\.bib/, "refs.bib", "main.tex");
  expect(await screen.findByRole("alert")).toHaveTextContent("Target already exists");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await act(async () => {});
  expect(screen.getByRole("textbox", { name: "New name for refs.bib" })).toHaveFocus();
  expect(screen.getByRole("textbox", { name: "New name for refs.bib" })).toHaveValue("main.tex");
  expect(api.keys()).not.toContain(MOVE);
});

test("file tree: after a rename, open tabs follow the file when files.moved says so, and its old markers go", async () => {
  const user = userEvent.setup();
  const { emit } = fakeEvents();
  const { api } = renderEditor({ unsaved: ["chapters/intro.tex"], routes: moveRoutes() });
  act(() =>
    useEditor.setState((s) => ({
      tabs: s.tabs.map((t) => ({ ...t, unsaved: false })),
      active: "chapters/intro.tex",
      markers: { "chapters/intro.tex": [{ line: 1, severity: "error", message: "Undefined control sequence." }] },
    })),
  );
  await renameInTree(user, /^chapters/, "chapters", "parts");
  await waitFor(() => expect(sentItems(api)).toEqual([[{ from: "chapters", to: "parts" }]]));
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

// ---- Moving --------------------------------------------------------------------------------------

const MOVE_TYPE = "application/x-mylatex-paths";
const file = (path: string): TreeNode => ({ name: path.split("/").pop()!, path, kind: "file", file_class: "source", size: 1, children: null, unreadable: false });
const dir = (path: string, ...children: TreeNode[]): TreeNode => ({ ...file(path), kind: "dir", file_class: null, size: null, children });
const link = (path: string): TreeNode => ({ ...file(path), kind: "link", file_class: null });
const treeOf = (...children: TreeNode[]): TreeOut => ({ ...treeFixture, root: { ...treeFixture.root, children } });
/** chapters/{old/{x.tex},intro.tex}, figures/, main.tex, plot.png, refs.bib */
const before = treeOf(
  dir("chapters", dir("chapters/old", file("chapters/old/x.tex")), file("chapters/intro.tex")),
  dir("figures"),
  file("main.tex"),
  file("plot.png"),
  file("refs.bib"),
);

/** An editor on `before`, whose tree becomes `after` once something is moved. */
function renderMoving(after: TreeOut = before, routes: Record<string, unknown> = {}, first: TreeOut = before) {
  useNotices.setState({ items: [] });
  const { emit } = fakeEvents();
  const answers = moveRoutes();
  let tree = first;
  const { api } = renderEditor({
    routes: {
      "GET /projects/p1/tree": () => tree,
      ...answers,
      [MOVE]: (b: unknown) => {
        tree = after;
        return answers[MOVE](b);
      },
      ...routes,
    },
  });
  return { api, emit, user: userEvent.setup(), setTree: (t: TreeOut) => (tree = t) };
}

/** A drag's data. In a real drag it can be read only at the drop. */
function transfer(data: Record<string, string> = {}, files: File[] = []) {
  const held = { ...data };
  return {
    files,
    dropEffect: "none",
    effectAllowed: "all",
    get types() {
      return [...Object.keys(held), ...(files.length ? ["Files"] : [])];
    },
    setData: (type: string, value: string) => void (held[type] = value),
    getData: (type: string) => held[type] ?? "",
  };
}
const tree = () => screen.getByRole("tree");
const pick = async (user: ReturnType<typeof userEvent.setup>, from: RegExp) => {
  fireEvent.contextMenu(await item(from));
  await user.click(screen.getByRole("menuitem", { name: "Move to…" }));
  return screen.findByRole("dialog", { name: "Move to…" });
};

test("moving: a drag takes the whole selection, shows where it goes, and moves it there", async () => {
  const after = treeOf(before.root.children![0], dir("figures", file("figures/plot.png"), file("figures/refs.bib")), file("main.tex"));
  const { api, user } = renderMoving(after);
  await ctrlClick(user, /^plot\.png/, /^refs\.bib/);
  const dt = transfer();
  fireEvent.dragStart(row(/^refs\.bib/), { dataTransfer: dt });
  expect(JSON.parse(dt.getData(MOVE_TYPE))).toEqual({ project_id: "p1", paths: ["plot.png", "refs.bib"] });
  expect(dt.effectAllowed).toBe("move");
  expect(fireEvent.dragOver(row(/^figures/), { dataTransfer: dt })).toBe(false); // the drop is allowed
  expect(screen.getByText("Move to figures/")).toBeInTheDocument();
  expect(dt.dropEffect).toBe("move");
  fireEvent.drop(row(/^figures/), { dataTransfer: dt });
  expect(screen.queryByText("Move to figures/")).not.toBeInTheDocument();
  await waitFor(() =>
    expect(sentItems(api)).toEqual([
      [
        { from: "plot.png", to: "figures/plot.png" },
        { from: "refs.bib", to: "figures/refs.bib" },
      ],
    ]),
  );
  // The folder opens, and the items are selected at their new place.
  await item(/^refs\.bib/);
  await waitFor(() => expect(selectedRows()).toEqual(["figures/plot.png", "figures/refs.bib"]));
  expect(row(/^plot\.png/)).toHaveFocus();
});

test("moving: a row outside the selection is dragged alone, a link not at all", async () => {
  const { user } = renderMoving(before, {}, treeOf(link("shared"), ...before.root.children!));
  await ctrlClick(user, /^plot\.png/, /^refs\.bib/);
  const dt = transfer();
  fireEvent.dragStart(row(/^main\.tex/), { dataTransfer: dt });
  expect(JSON.parse(dt.getData(MOVE_TYPE)).paths).toEqual(["main.tex"]);
  expect(selectedRows()).toEqual(["main.tex"]);
  expect(row(/^main\.tex/)).toHaveAttribute("draggable", "true");
  expect(row(/^shared/)).not.toHaveAttribute("draggable", "true");
  // Nor is a link a place to move to.
  expect(fireEvent.dragOver(row(/^shared/), { dataTransfer: transfer({ [MOVE_TYPE]: "" }) })).toBe(true);
});

test("moving: a file row means its folder, and the empty area the top folder", async () => {
  const { api, user } = renderMoving();
  await user.click(await item(/^chapters/));
  const dt = transfer();
  fireEvent.dragStart(row(/^main\.tex/), { dataTransfer: dt });
  fireEvent.dragOver(row(/^intro\.tex/), { dataTransfer: dt });
  expect(screen.getByText("Move to chapters/")).toBeInTheDocument();
  fireEvent.dragEnd(row(/^main\.tex/));
  expect(screen.queryByText("Move to chapters/")).not.toBeInTheDocument();

  const back = transfer();
  fireEvent.dragStart(row(/^intro\.tex/), { dataTransfer: back });
  fireEvent.dragOver(tree(), { dataTransfer: back });
  expect(screen.getByText("Move to the project's top folder")).toBeInTheDocument();
  fireEvent.drop(tree(), { dataTransfer: back });
  await waitFor(() => expect(sentItems(api)).toEqual([[{ from: "chapters/intro.tex", to: "intro.tex" }]]));
});

test("moving: files from Explorer are still copied", async () => {
  const png = new File(["x"], "new.png");
  const upload = "PUT /projects/p1/upload?path=figures%2Fnew.png&on_clash=ask";
  const { api } = renderMoving(before, { [upload]: { path: "figures/new.png", outcome: "written" } });
  const dt = transfer({}, [png]);
  fireEvent.dragOver(await item(/^figures/), { dataTransfer: dt });
  expect(screen.getByText("Copy to figures/")).toBeInTheDocument();
  expect(dt.dropEffect).toBe("copy");
  fireEvent.drop(row(/^figures/), { dataTransfer: dt });
  await waitFor(() => expect(api.keys()).toContain(upload));
  expect(api.keys()).not.toContain(PREVIEW);
});

test("moving: a folder and the folders inside it refuse the drag, and items stay where they are", async () => {
  const { api, user } = renderMoving();
  await user.click(await item(/^chapters/));
  // On itself, on a folder and a file inside it, and on the folder it is in already.
  for (const at of [row(/^chapters/), row(/^old/), row(/^intro\.tex/), row(/^main\.tex/)]) {
    const dt = transfer();
    fireEvent.dragStart(row(/^chapters/), { dataTransfer: dt });
    expect(fireEvent.dragOver(at, { dataTransfer: dt })).toBe(true);
    expect(screen.queryByText(/^Move to/)).not.toBeInTheDocument();
    fireEvent.drop(at, { dataTransfer: dt });
  }
  await act(async () => {});
  expect(api.keys()).not.toContain(PREVIEW);
});

test("moving: a closed folder opens after 800 ms of resting on it", async () => {
  renderMoving();
  await item(/^chapters/);
  vi.useFakeTimers();
  try {
    const dt = transfer();
    fireEvent.dragStart(row(/^main\.tex/), { dataTransfer: dt });
    const over = (name: RegExp, ms: number) => {
      fireEvent.dragOver(row(name), { dataTransfer: dt });
      act(() => vi.advanceTimersByTime(ms));
    };
    over(/^chapters/, 700);
    over(/^figures/, 700); // gone on before the time was up
    expect(row(/^chapters/)).toHaveAttribute("aria-expanded", "false");
    over(/^chapters/, 400);
    over(/^chapters/, 399);
    expect(row(/^chapters/)).toHaveAttribute("aria-expanded", "false");
    over(/^chapters/, 1);
    expect(row(/^chapters/)).toHaveAttribute("aria-expanded", "true");
    over(/^figures/, 100);
    fireEvent.dragEnd(row(/^main\.tex/));
    act(() => vi.advanceTimersByTime(2000));
    expect(row(/^figures/)).toHaveAttribute("aria-expanded", "false");
  } finally {
    vi.useRealTimers();
  }
});

test.each([
  ["another project", JSON.stringify({ project_id: "p2", paths: ["plot.png"] }), ["Files can only be moved within their own project."]],
  ["no JSON", "{", []],
  ["not an object", "null", []],
  ["paths that aren't text", JSON.stringify({ project_id: "p1", paths: [1] }), []],
  ["no paths", JSON.stringify({ project_id: "p1", paths: [] }), []],
])("moving: a drop with data of %s moves nothing", async (_, data, told) => {
  const { api } = renderMoving();
  fireEvent.drop(await item(/^figures/), { dataTransfer: transfer({ [MOVE_TYPE]: data }) });
  await act(async () => {});
  expect(notices()).toEqual(told);
  expect(api.keys()).not.toContain(PREVIEW);
});

test("moving: a drag from another window of the same project moves", async () => {
  const { api } = renderMoving();
  fireEvent.drop(await item(/^figures/), { dataTransfer: transfer({ [MOVE_TYPE]: JSON.stringify({ project_id: "p1", paths: ["plot.png"] }) }) });
  await waitFor(() => expect(sentItems(api)).toEqual([[{ from: "plot.png", to: "figures/plot.png" }]]));
});

test("moving: Move to… offers the top folder first, and never the selected folders or what is in them", async () => {
  const { user } = renderMoving();
  await ctrlClick(user, /^chapters/, /^plot\.png/);
  const dialog = await pick(user, /^plot\.png/);
  expect(within(dialog).getAllByRole("option").map((o) => o.textContent)).toEqual(["figures/"]);
  await user.keyboard("{Escape}");
  // Items from two folders: each of those is a place to go to for the other.
  await user.click(row(/^chapters/));
  await user.click(await item(/^intro\.tex/));
  await ctrlClick(user, /^plot\.png/);
  const mixed = await pick(user, /^plot\.png/);
  expect(within(mixed).getAllByRole("option").map((o) => o.textContent)).toEqual(["The project's top folder", "chapters/", "chapters/old/", "figures/"]);
  await user.keyboard("{Escape}");
  const all = await pick(user, /^main\.tex/);
  expect(within(all).getAllByRole("option").map((o) => o.textContent)).toEqual(["chapters/", "chapters/old/", "figures/"]); // it is in the top folder already
  await user.keyboard("{Escape}");
  const inner = await pick(user, /^intro\.tex/);
  expect(within(inner).getAllByRole("option").map((o) => o.textContent)).toEqual(["The project's top folder", "chapters/old/", "figures/"]);
});

test("moving: Move to… by keyboard moves, says so, and the focus lands on the moved item", async () => {
  const after = treeOf(
    dir("chapters", dir("chapters/old", file("chapters/old/plot.png"), file("chapters/old/x.tex")), file("chapters/intro.tex")),
    dir("figures"),
    file("main.tex"),
    file("refs.bib"),
  );
  const { api, user, emit } = renderMoving(after);
  await item(/^plot\.png/);
  act(() => row(/^plot\.png/).focus());
  await user.keyboard("{Shift>}{F10}{/Shift}{ArrowDown}{ArrowDown}{Enter}");
  await screen.findByRole("dialog", { name: "Move to…" });
  await user.keyboard("chapters/old{Enter}");
  await waitFor(() => expect(sentItems(api)).toEqual([[{ from: "plot.png", to: "chapters/old/plot.png" }]]));
  act(() => emit("files.moved", { project_id: "p1", moves: [{ from: "plot.png", to: "chapters/old/plot.png" }], edited: [] }));
  await waitFor(() => expect(row(/^plot\.png/)).toHaveFocus());
  expect(selectedRows()).toEqual(["chapters/old/plot.png"]);
  expect(notices()).toEqual(["plot.png moved to chapters/old/."]); // in the app's polite live region
});

test("moving: a link can't be chosen for Move to…, and a failed move is told in the tree", async () => {
  const full = () => new Response(JSON.stringify({ code: "disk_full", message: "x" }), { status: 507 });
  const { user } = renderMoving(before, { [MOVE]: full }, treeOf(link("shared"), ...before.root.children!));
  fireEvent.contextMenu(await item(/^shared/));
  expect(screen.getByRole("menuitem", { name: "Move to…" })).toHaveAttribute("aria-disabled", "true");
  await user.keyboard("{Escape}");
  await pick(user, /^plot\.png/);
  await user.keyboard("fig{Enter}");
  expect(await screen.findByRole("alert")).toHaveTextContent("Not enough disk space. Free some space, then try again. Nothing was moved.");
});

const MOVE_CHANGED = "The files changed. Check the selection and move again.";
const swap = [
  { from: "refs.bib", to: "zold.bib" },
  { from: "plot.png", to: "refs.bib" },
];

test("moving: the tree is read again on files.moved, for this project only", async () => {
  const { api, emit } = renderMoving();
  await item(/^main\.tex/);
  const reads = () => api.keys().filter((k) => k === "GET /projects/p1/tree").length;
  const first = reads();
  act(() => emit("files.moved", { project_id: "p2", moves: swap, edited: [] }));
  expect(reads()).toBe(first);
  act(() => emit("files.moved", { project_id: "p1", moves: swap, edited: [] }));
  await waitFor(() => expect(reads()).toBe(first + 1));
});

/** A tree whose next reading waits for `arrive`. */
async function whileReading() {
  const held: ((t: TreeOut) => void)[] = [];
  let hold = false;
  const t = renderMoving(before, {
    "GET /projects/p1/tree": () => (hold ? new Promise((r) => held.push(r)) : before),
    "POST /projects/p1/file/trash": undefined,
  });
  await item(/^main\.tex/);
  hold = true;
  act(() => t.emit("files.moved", { project_id: "p1", moves: swap, edited: [] }));
  return {
    ...t,
    /** Answers every reading asked for so far. */
    arrive: async (last: TreeOut) => {
      await waitFor(() => expect(held.length).toBeGreaterThan(0));
      await act(async () => held.splice(0).forEach((r) => r(last)));
    },
  };
}
const swapped = treeOf(...before.root.children!.slice(0, 3), file("refs.bib"), file("zold.bib"));

test("moving: Delete, Move to… and a drop on a name another file has taken do nothing but say so", async () => {
  const t = await whileReading();
  fireEvent.keyDown(row(/^refs\.bib/), { key: "Delete" });
  fireEvent.contextMenu(row(/^refs\.bib/));
  fireEvent.click(screen.getByRole("menuitem", { name: "Move to…" }));
  const dt = transfer();
  fireEvent.dragStart(row(/^refs\.bib/), { dataTransfer: dt });
  fireEvent.drop(row(/^figures/), { dataTransfer: dt });
  await act(async () => {});
  expect(notices()).toEqual([]);
  await t.arrive(swapped);
  await waitFor(() => expect(notices().sort()).toEqual([CHANGED, MOVE_CHANGED, MOVE_CHANGED]));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(t.api.keys()).not.toContain(PREVIEW);
});

test("moving: other items wait for the tree, then go on", async () => {
  const t = await whileReading();
  const dt = transfer();
  fireEvent.dragStart(row(/^main\.tex/), { dataTransfer: dt });
  fireEvent.drop(row(/^figures/), { dataTransfer: dt });
  await act(async () => {});
  expect(t.api.keys()).not.toContain(PREVIEW);
  await t.arrive(swapped);
  await waitFor(() => expect(t.api.keys()).toContain(PREVIEW));
  expect(notices()).not.toContain(MOVE_CHANGED);
});

test("moving: a reading that a newer one overtook doesn't end the wait", async () => {
  const held: ((t: TreeOut) => void)[] = [];
  let hold = false;
  const t = renderMoving(before, { "GET /projects/p1/tree": () => (hold ? new Promise((r) => held.push(r)) : before) });
  await item(/^main\.tex/);
  hold = true;
  act(() => {
    t.emit("files.moved", { project_id: "p1", moves: swap, edited: [] });
    t.emit("file.tree_changed", { project_id: "p1" });
  });
  fireEvent.keyDown(row(/^main\.tex/), { key: "Delete" });
  await waitFor(() => expect(held).toHaveLength(2));
  await act(async () => held[0](swapped));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await act(async () => held[1](swapped));
  expect(await screen.findByRole("dialog", { name: "Delete main.tex?" })).toBeInTheDocument();
});

test("moving: a drag whose item another window moves meanwhile is refused at the drop", async () => {
  const t = renderMoving();
  await item(/^main\.tex/);
  const dt = transfer();
  fireEvent.dragStart(row(/^refs\.bib/), { dataTransfer: dt });
  t.setTree(swapped);
  act(() => t.emit("files.moved", { project_id: "p1", moves: swap, edited: [] }));
  await item(/^zold\.bib/);
  fireEvent.drop(row(/^figures/), { dataTransfer: dt });
  await waitFor(() => expect(notices()).toEqual([MOVE_CHANGED]));
  expect(t.api.keys()).not.toContain(PREVIEW);
});

test("moving: Move to… closes when an item is moved elsewhere meanwhile", async () => {
  const t = renderMoving();
  await pick(t.user, /^refs\.bib/);
  t.setTree(swapped);
  act(() => t.emit("files.moved", { project_id: "p1", moves: swap, edited: [] }));
  await waitFor(() => expect(notices()).toEqual([MOVE_CHANGED]));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

const RENAME_CHANGED = "The files changed. Check the selection and rename again.";
const field = () => screen.queryByRole("textbox", { name: "New name for refs.bib" });

test("renaming: F2 on a name another file has taken opens no field and says so", async () => {
  const t = await whileReading();
  fireEvent.keyDown(row(/^refs\.bib/), { key: "F2" });
  await act(async () => {});
  expect(field()).not.toBeInTheDocument();
  await t.arrive(swapped);
  await waitFor(() => expect(notices()).toEqual([RENAME_CHANGED]));
  expect(field()).not.toBeInTheDocument();
});

test("renaming: a move that touches the item closes the field, others leave it and its text alone", async () => {
  const t = renderMoving();
  fireEvent.keyDown(await item(/^refs\.bib/), { key: "F2" });
  await waitFor(() => expect(field()).toHaveFocus());
  await t.user.clear(field()!);
  await t.user.type(field()!, "lib.bib");
  act(() => t.emit("files.moved", { project_id: "p1", moves: [{ from: "main.tex", to: "figures/main.tex" }], edited: [] }));
  await act(async () => {});
  expect(field()).toHaveValue("lib.bib");
  expect(notices()).toEqual([]);
  t.setTree(swapped);
  act(() => swap.forEach((m) => t.emit("files.moved", { project_id: "p1", moves: [m], edited: [] })));
  await waitFor(() => expect(notices()).toEqual([RENAME_CHANGED]));
  expect(field()).not.toBeInTheDocument();
  expect(t.api.keys()).not.toContain(PREVIEW);
});

test("renaming: a name sent while the tree is read waits for it, and its own event closes nothing", async () => {
  const held: ((t: TreeOut) => void)[] = [];
  let hold = false;
  const t = renderMoving(before, { "GET /projects/p1/tree": () => (hold ? new Promise((r) => held.push(r)) : before) });
  fireEvent.keyDown(await item(/^refs\.bib/), { key: "F2" });
  await waitFor(() => expect(field()).toHaveFocus());
  hold = true;
  act(() => t.emit("files.moved", { project_id: "p1", moves: [{ from: "main.tex", to: "figures/main.tex" }], edited: [] }));
  await t.user.clear(field()!);
  await t.user.type(field()!, "lib.bib{Enter}");
  expect(t.api.keys()).not.toContain(PREVIEW);
  hold = false;
  await act(async () => held.splice(0).forEach((r) => r(before)));
  await waitFor(() => expect(sentItems(t.api)).toEqual([[{ from: "refs.bib", to: "lib.bib" }]]));
  act(() => t.emit("files.moved", { project_id: "p1", moves: [{ from: "refs.bib", to: "lib.bib" }], edited: [] }));
  await waitFor(() => expect(field()).not.toBeInTheDocument());
  expect(notices()).toEqual([]);
});

test("renaming: a name sent just before another file takes the item's is not sent", async () => {
  const held: ((t: TreeOut) => void)[] = [];
  let hold = false;
  const t = renderMoving(before, { "GET /projects/p1/tree": () => (hold ? new Promise((r) => held.push(r)) : before) });
  fireEvent.keyDown(await item(/^refs\.bib/), { key: "F2" });
  await waitFor(() => expect(field()).toHaveFocus());
  hold = true;
  act(() => t.emit("files.moved", { project_id: "p1", moves: [{ from: "main.tex", to: "figures/main.tex" }], edited: [] }));
  await t.user.clear(field()!);
  await t.user.type(field()!, "lib.bib{Enter}");
  act(() => t.emit("files.moved", { project_id: "p1", moves: swap, edited: [] }));
  await act(async () => held.splice(0).forEach((r) => r(swapped)));
  await waitFor(() => expect(notices()).toEqual([RENAME_CHANGED]));
  expect(field()).not.toBeInTheDocument();
  expect(t.api.keys()).not.toContain(PREVIEW);
});

test("renaming: a refused rename closes the field if another move touched the item meanwhile", async () => {
  let answer!: (r: Response) => void;
  const t = renderMoving(before, { [MOVE]: () => new Promise((r) => (answer = r)) });
  fireEvent.keyDown(await item(/^refs\.bib/), { key: "F2" });
  await waitFor(() => expect(field()).toHaveFocus());
  await t.user.clear(field()!);
  await t.user.type(field()!, "lib.bib{Enter}");
  await waitFor(() => expect(t.api.keys()).toContain(MOVE));
  act(() => t.emit("files.moved", { project_id: "p1", moves: swap, edited: [] }));
  await act(async () => answer(new Response(JSON.stringify({ code: "disk_full", message: "x" }), { status: 507 })));
  expect(await screen.findByRole("alert")).toHaveTextContent("Nothing was renamed.");
  expect(field()).not.toBeInTheDocument();
});
