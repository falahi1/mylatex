import { afterEach, expect, test, vi } from "vitest";
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { useShowInPdf } from "../../pdf/showInPdf";
import { useSession } from "../../stores/session";
import { useConnection } from "../../stores/connection";
import { useEditor } from "../../stores/editor";
import { useProjects } from "../../stores/projects";
import { project } from "../../test/fixtures";
import { renderEditor } from "../../test/editor";

afterEach(() => {
  cleanup(); // unmounting sends requests (the agent bridge forgets this window): still to the stubbed fetch
  vi.unstubAllGlobals();
  useConnection.getState().reportSuccess();
});

const layoutOf = () => useSession.getState().windows.find((w) => w.project_id === "p1")?.layout;

test("editor layout: tree, editor with bottom panel, PDF full height", async () => {
  renderEditor();
  const tree = await screen.findByRole("complementary", { name: "Files" });
  const editor = screen.getByRole("region", { name: "Editor" });
  const bottom = screen.getByRole("region", { name: "Problems and build output" });
  const pdf = screen.getByRole("region", { name: "PDF preview" });
  const centre = editor.parentElement!;
  expect(centre.contains(bottom)).toBe(true);
  expect(centre.contains(pdf)).toBe(false);
  expect(centre.contains(tree)).toBe(false);
  const before = (a: Node, b: Node) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
  expect(before(tree, editor)).toBe(true);
  expect(before(editor, bottom)).toBe(true);
  expect(before(centre, pdf)).toBe(true);
  expect(within(bottom).getAllByRole("tab").map((t) => t.textContent)).toEqual(["Problems", "Build log", "History"]);
  expect(tree).toHaveStyle({ width: "200px" });
  expect(bottom).toHaveStyle({ height: "104px" });
});

test("editor layout: Ctrl+B and Ctrl+J toggle and are saved in the session layout", async () => {
  const user = userEvent.setup();
  renderEditor();
  await screen.findByRole("complementary", { name: "Files" });
  await user.keyboard("{Control>}b{/Control}");
  expect(screen.queryByRole("complementary", { name: "Files" })).not.toBeInTheDocument();
  expect(layoutOf()?.tree_visible).toBe(false);
  await user.keyboard("{Control>}j{/Control}");
  expect(screen.queryByRole("region", { name: "Problems and build output" })).not.toBeInTheDocument();
  expect(layoutOf()?.bottom_visible).toBe(false);
  await user.keyboard("{Control>}b{/Control}");
  expect(await screen.findByRole("complementary", { name: "Files" })).toBeInTheDocument();
  expect(layoutOf()?.tree_visible).toBe(true);
  // The files button in the top bar does the same as Ctrl+B.
  await user.click(screen.getByRole("button", { name: /Files/ }));
  expect(screen.queryByRole("complementary", { name: "Files" })).not.toBeInTheDocument();
});

test("editor layout: dividers move with arrow keys", async () => {
  const user = userEvent.setup();
  renderEditor();
  const tree = await screen.findByRole("complementary", { name: "Files" });
  const sep = screen.getByRole("separator", { name: "Resize files panel" });
  expect(sep).toHaveAttribute("aria-orientation", "vertical");
  expect(sep).toHaveAttribute("tabindex", "0");
  sep.focus();
  await user.keyboard("{ArrowRight}");
  expect(tree).toHaveStyle({ width: "216px" });
  expect(layoutOf()?.tree_px).toBe(216);
  await user.keyboard("{ArrowLeft}{ArrowLeft}");
  expect(tree).toHaveStyle({ width: "184px" });
  fireEvent.doubleClick(sep);
  expect(tree).toHaveStyle({ width: "200px" });

  // The bottom divider is horizontal, grows upward, and marks the size as the user's own.
  const bottom = screen.getByRole("region", { name: "Problems and build output" });
  const hsep = screen.getByRole("separator", { name: "Resize problems panel" });
  expect(hsep).toHaveAttribute("aria-orientation", "horizontal");
  hsep.focus();
  await user.keyboard("{ArrowUp}");
  expect(bottom).toHaveStyle({ height: "120px" });
  expect(layoutOf()).toMatchObject({ bottom_px: 120, bottom_user_set: true });
  fireEvent.doubleClick(hsep);
  expect(layoutOf()).toMatchObject({ bottom_px: 104, bottom_user_set: false });

  // The PDF divider grows the PDF to the left; 0 px (the 42 % default) becomes a real size.
  const pdf = screen.getByRole("region", { name: "PDF preview" });
  const psep = screen.getByRole("separator", { name: "Resize PDF preview" });
  psep.focus();
  await user.keyboard("{ArrowLeft}");
  expect(layoutOf()?.pdf_px).toBeGreaterThan(0);
  expect(pdf).toHaveStyle({ width: `${layoutOf()!.pdf_px}px` });
});

test("editor layout: the History tab opens the panel at 196 px unless the user sized it", async () => {
  const user = userEvent.setup();
  renderEditor();
  const bottom = await screen.findByRole("region", { name: "Problems and build output" });
  expect(bottom).toHaveStyle({ height: "104px" });
  await user.click(within(bottom).getByRole("tab", { name: "History" }));
  expect(bottom).toHaveStyle({ height: "196px" });
  expect(layoutOf()).toMatchObject({ bottom_px: 196, bottom_user_set: false });

  // A size the user chose stays.
  fireEvent.doubleClick(screen.getByRole("separator", { name: "Resize problems panel" }));
  await user.click(within(bottom).getByRole("tab", { name: "Problems" }));
  screen.getByRole("separator", { name: "Resize problems panel" }).focus();
  await user.keyboard("{ArrowUp}");
  await user.click(within(bottom).getByRole("tab", { name: "History" }));
  expect(bottom).toHaveStyle({ height: "120px" });
});

test("editor layout: restores sizes from the session", async () => {
  renderEditor({
    routes: {
      "GET /session": {
        session: {
          windows: [
            {
              project_id: "p1",
              tabs: [],
              active_tab: null,
              layout: { tree_px: 260, tree_visible: true, pdf_px: 500, bottom_px: 180, bottom_visible: true, bottom_user_set: true },
            },
          ],
        },
      },
    },
  });
  await waitFor(() => expect(screen.getByRole("complementary", { name: "Files" })).toHaveStyle({ width: "260px" }));
  expect(screen.getByRole("region", { name: "PDF preview" })).toHaveStyle({ width: "500px" });
  expect(screen.getByRole("region", { name: "Problems and build output" })).toHaveStyle({ height: "180px" });
});

test("editor layout: narrow mode follows the editor root width", async () => {
  const callbacks: ((e: { contentRect: { width: number } }[]) => void)[] = [];
  const notify = (width: number) => act(() => callbacks.forEach((cb) => cb([{ contentRect: { width } }])));
  class FakeObserver {
    constructor(cb: (e: { contentRect: { width: number } }[]) => void) {
      callbacks.push(cb);
    }
    observe() {}
    disconnect() {}
  }
  vi.stubGlobal("ResizeObserver", FakeObserver);
  const user = userEvent.setup();
  renderEditor();
  await screen.findByRole("region", { name: "Editor" });
  notify(1400);
  expect(screen.getByRole("complementary", { name: "Files" })).toBeInTheDocument();
  notify(1000); // e.g. a 1280 px window at 150 % interface size
  expect(screen.queryByRole("complementary", { name: "Files" })).not.toBeInTheDocument();
  await user.keyboard("{Control>}b{/Control}");
  expect(await screen.findByRole("complementary", { name: "Files" })).toBeInTheDocument();
});

test("editor layout: in narrow mode the files are a drawer that picking a file or Esc closes", async () => {
  const callbacks: ((e: { contentRect: { width: number } }[]) => void)[] = [];
  const notify = (width: number) => act(() => callbacks.forEach((cb) => cb([{ contentRect: { width } }])));
  class FakeObserver {
    constructor(cb: (e: { contentRect: { width: number } }[]) => void) {
      callbacks.push(cb);
    }
    observe() {}
    disconnect() {}
  }
  vi.stubGlobal("ResizeObserver", FakeObserver);
  const user = userEvent.setup();
  // Opening a file shows it in a tab, as the real command does once the file has been read.
  const onOpenFile = vi.fn((path: string) => {
    const tab = { path, text: "x", baseHash: "h", encoding: "utf-8", eol: "lf", unsaved: false, diskChanged: false,
      state: "normal", cursor: { line: 1, column: 1 }, scrollTop: 0 } as const;
    useEditor.setState({ tabs: [tab], active: path });
  });
  renderEditor({ commands: { onOpenFile } });
  await screen.findByRole("treeitem", { name: /main\.tex/ });
  expect(screen.getByRole("separator", { name: "Resize files panel" })).toBeInTheDocument(); // wide: a side panel
  notify(1000);
  const files = screen.getByRole("button", { name: /Files/ });

  // Open, then pick a file: the file opens, the drawer closes and the focus is in the editor. It lies over the
  // editor, so it has no divider.
  await user.click(files);
  await user.click(await screen.findByRole("treeitem", { name: /main\.tex/ }));
  expect(onOpenFile).toHaveBeenCalledWith("main.tex");
  expect(screen.queryByRole("complementary", { name: "Files" })).not.toBeInTheDocument();
  await waitFor(() => expect(document.activeElement).toHaveClass("cm-content"));

  // Esc from inside the drawer closes it and gives the focus to the Files button.
  await user.click(files);
  expect(await screen.findByRole("complementary", { name: "Files" })).toBeInTheDocument();
  expect(screen.queryByRole("separator", { name: "Resize files panel" })).not.toBeInTheDocument();
  act(() => screen.getByRole("treeitem", { name: /main\.tex/ }).focus());
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("complementary", { name: "Files" })).not.toBeInTheDocument();
  expect(files).toHaveFocus();

  // Wide again: picking a file leaves the side panel open.
  notify(1400);
  await user.click(await screen.findByRole("treeitem", { name: /main\.tex/ }));
  expect(screen.getByRole("complementary", { name: "Files" })).toBeInTheDocument();
});

test("top bar: Compile shows Ctrl+Enter; save badge reads '1 unsaved · draft kept' or 'All saved'", async () => {
  const user = userEvent.setup();
  const a = renderEditor({ unsaved: ["main.tex"] });
  const compile = await screen.findByRole("button", { name: /^Compile(?! options)/ });
  expect(within(compile).getByText("Ctrl+Enter")).toBeInTheDocument();
  await user.click(compile);
  expect(a.cmd.onCompile).toHaveBeenCalledTimes(1);
  expect(screen.getByText(/^1 unsaved/).closest("[role=status]")).toHaveTextContent("1 unsaved · draft kept");
  a.unmount();
  renderEditor({ unsaved: [] });
  expect(await screen.findByText("All saved")).toBeInTheDocument();
});

test("top bar: Restricted badge and bar appear for a restricted project", async () => {
  const user = userEvent.setup();
  renderEditor({ project: project({ trust: "restricted" }) });
  const badge = await screen.findByRole("button", { name: "Restricted" });
  expect(screen.getByText(/Restricted project: its latexmkrc isn't run and shell escape is off\./)).toBeInTheDocument();
  await user.click(badge);
  expect(screen.getByRole("dialog", { name: "Trust this project?" })).toBeInTheDocument();
});

test("top bar: no Restricted badge or bar for a trusted project", async () => {
  renderEditor();
  await screen.findByRole("region", { name: "Editor" });
  expect(screen.queryByRole("button", { name: "Restricted" })).not.toBeInTheDocument();
  expect(screen.queryByText(/Restricted project/)).not.toBeInTheDocument();
});

test("top bar: main file and engine dropdowns patch the project; the trust dialog warns about shell escape", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({
    project: project({ trust: "restricted" }),
    routes: {
      "PATCH /projects/p1": (b: unknown) => project({ trust: "restricted", ...(b as object) }),
      "PATCH /projects/p1/settings": { "compile.default_engine": { value: "xelatex", source: "project" } },
    },
  });
  await user.click(await screen.findByRole("button", { name: /Main file: main\.tex/ }));
  await user.click(await screen.findByRole("menuitem", { name: /chapters\/intro\.tex/ }));
  expect(api.calls.find((c) => c.key === "PATCH /projects/p1")?.body).toEqual({ default_root: "chapters/intro.tex" });
  expect(await screen.findByRole("button", { name: /Main file: chapters\/intro\.tex/ })).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: /Engine: pdfLaTeX/ }));
  await user.click(await screen.findByRole("menuitem", { name: "XeLaTeX" }));
  expect(api.calls.find((c) => c.key === "PATCH /projects/p1/settings")?.body).toEqual({ "compile.default_engine": "xelatex" });
  expect(await screen.findByRole("button", { name: /Engine: XeLaTeX/ })).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Restricted" }));
  const dialog = screen.getByRole("dialog", { name: "Trust this project?" });
  await user.click(within(dialog).getByRole("radio", { name: /Trusted with shell escape/ }));
  expect(within(dialog).getByText(/lets the document run programs/)).toBeInTheDocument();
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  await waitFor(() =>
    expect(api.calls.find((c) => c.key === "PATCH /projects/p1" && (c.body as { trust?: string }).trust)?.body).toEqual({
      trust: "trusted_shell",
    }),
  );
});

test("top bar: the project name opens recent projects and All projects", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({ routes: { "POST /projects/open": project({ id: "p2", name: "notes" }) } });
  await user.click(await screen.findByRole("button", { name: /Project: thesis/ }));
  expect(screen.getByRole("menuitem", { name: "All projects" })).toBeInTheDocument();
  await user.click(screen.getByRole("menuitem", { name: "notes" }));
  await waitFor(() => expect(api.keys()).toContain("POST /projects/open"));
});

test("top bar: All projects goes back to the list", async () => {
  const user = userEvent.setup();
  renderEditor();
  await user.click(await screen.findByRole("button", { name: "All projects" }));
  expect(useProjects.getState().current).toBeNull();
});

test("keys: Ctrl+P opens quick open and Enter opens the file", async () => {
  const user = userEvent.setup();
  const { cmd } = renderEditor();
  await screen.findByRole("treeitem", { name: /main\.tex/ });
  await user.keyboard("{Control>}p{/Control}");
  const dialog = screen.getByRole("dialog", { name: "Go to file" });
  await user.type(within(dialog).getByRole("combobox"), "intro");
  expect(within(dialog).getAllByRole("option")).toHaveLength(1);
  await user.keyboard("{Enter}");
  expect(cmd.onOpenFile).toHaveBeenCalledWith("chapters/intro.tex");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("keys: Ctrl+Shift+P opens the palette with shortcuts and runs a command", async () => {
  const user = userEvent.setup();
  const { cmd } = renderEditor();
  await screen.findByRole("region", { name: "Editor" });
  await user.keyboard("{Control>}{Shift>}P{/Shift}{/Control}");
  const dialog = screen.getByRole("dialog", { name: "Command palette" });
  const names = within(dialog).getAllByRole("option").map((o) => o.textContent);
  expect(names).toEqual([
    "CompileCtrl+Enter",
    "StopCtrl+Shift+.",
    "SaveCtrl+S",
    "Save all",
    "Toggle filesCtrl+B",
    "Toggle bottom panelCtrl+J",
    "Go to next problemF8",
    "Show in PDFCtrl+Alt+J",
    "All projects",
    "Switch theme",
  ]);
  await user.type(within(dialog).getByRole("combobox"), "comp");
  await user.keyboard("{Enter}");
  expect(cmd.onCompile).toHaveBeenCalledTimes(1);
});

test("keys: editor shortcuts call the commands", async () => {
  const user = userEvent.setup();
  const { cmd } = renderEditor();
  await screen.findByRole("region", { name: "Editor" });
  await user.keyboard("{Control>}{Enter}{/Control}");
  await user.keyboard("{Control>}s{/Control}");
  await user.keyboard("{F8}");
  await user.keyboard("{Shift>}{F8}{/Shift}");
  await user.keyboard("{Control>}{Shift>}>{/Shift}{/Control}");
  expect(cmd.onCompile).toHaveBeenCalledTimes(1);
  expect(cmd.onSave).toHaveBeenCalledTimes(1);
  expect(cmd.onNextProblem).toHaveBeenCalledTimes(1);
  expect(cmd.onPreviousProblem).toHaveBeenCalledTimes(1);
  expect(cmd.onStop).toHaveBeenCalledTimes(1);
});

test("status bar: shows the build state and engine, and says when the connection is lost", async () => {
  renderEditor();
  const bar = await screen.findByRole("contentinfo");
  expect(within(bar).getByText("Not built yet")).toBeInTheDocument();
  expect(within(bar).getByText(/pdfLaTeX/)).toBeInTheDocument();
  expect(within(bar).queryByText(/Disconnected/)).not.toBeInTheDocument();
  await waitFor(() => useConnection.setState({ state: "reconnecting" }));
  expect(await within(bar).findByText("Disconnected · reconnecting…")).toBeInTheDocument();
});

test("keys: Ctrl+Alt+J asks the PDF pane to show the active tab's cursor line", async () => {
  const user = userEvent.setup();
  renderEditor();
  await screen.findByRole("region", { name: "Editor" });
  useShowInPdf.setState({ request: null });
  act(() => useEditor.setState({ active: "main.tex", tabs: [{ path: "main.tex", cursor: { line: 5, column: 1 } } as never] }));
  await user.keyboard("{Control>}{Alt>}j{/Alt}{/Control}");
  expect(useShowInPdf.getState().request).toMatchObject({ path: "main.tex", line: 5 });
});
