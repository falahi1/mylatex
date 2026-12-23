import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { useConnection } from "../../stores/connection";
import { useEditor, type Tab } from "../../stores/editor";
import { newTabId } from "../../stores/editorShared";
import { renderEditor } from "../../test/editor";

const file = (path: string, content: string, hash: string) => ({ path, content, hash, encoding: "utf-8", eol: "lf", warnings: [] });
const deletedTab = (path: string, text: string): Tab => ({
  id: newTabId(),
  path,
  text,
  baseHash: "h-gone",
  encoding: "utf-8",
  eol: "lf",
  unsaved: true,
  diskChanged: false,
  state: "deleted",
  cursor: { line: 1, column: 1 },
  scrollTop: 0,
  draftAt: new Date(2026, 10, 7, 17, 42).toISOString(),
});
const paths = () => useEditor.getState().tabs.map((t) => t.path);

beforeEach(() => useConnection.getState().reportSuccess());
afterEach(() => vi.unstubAllGlobals());

test("deleted: the view says the file is gone and shows your text", async () => {
  renderEditor();
  await screen.findByRole("region", { name: "Editor" });
  act(() => useEditor.setState({ tabs: [deletedTab("old.tex", "\\appendix\n")], active: "old.tex" }));
  expect(screen.getByRole("heading", { name: "old.tex no longer exists" })).toBeInTheDocument();
  expect(screen.getByText(/It was deleted or moved while you had unsaved edits in it/)).toBeInTheDocument();
  expect(within(screen.getByRole("tab", { name: /old\.tex/ })).getByText("needs a decision")).toBeInTheDocument();
  expect(document.querySelector(".cm-content")?.textContent).toBe("\\appendix");
});

test("deleted: Save as… writes the text under a new name and opens it", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({
    routes: {
      "PUT /projects/p1/file": { hash: "h-new", history_id: null },
      "DELETE /projects/p1/draft?path=old.tex": undefined,
      "GET /projects/p1/file?path=appendix.tex": file("appendix.tex", "\\appendix\n", "h-new"),
    },
  });
  await screen.findByRole("region", { name: "Editor" });
  act(() => useEditor.setState({ tabs: [deletedTab("old.tex", "\\appendix\n")], active: "old.tex" }));
  await user.click(screen.getByRole("button", { name: "Save as…" }));
  const dialog = screen.getByRole("dialog", { name: "Save as" });
  const name = within(dialog).getByRole("textbox", { name: "Name" });
  expect(name).toHaveValue("old.tex");
  await user.clear(name);
  await user.type(name, "appendix.tex");
  await user.click(within(dialog).getByRole("button", { name: "Save" }));
  await waitFor(() => expect(paths()).toEqual(["appendix.tex"]));
  expect(api.calls.find((c) => c.key === "PUT /projects/p1/file")?.body).toEqual({
    path: "appendix.tex",
    content: "\\appendix\n",
    base_hash: null,
    encoding: "utf-8",
    eol: "lf",
  });
  expect(api.keys()).toContain("DELETE /projects/p1/draft?path=old.tex");
  expect(useEditor.getState().tabs[0]).toMatchObject({ unsaved: false, state: "normal", baseHash: "h-new" });
});

test("deleted: Discard draft… asks first, then deletes the draft and closes the tab", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({ routes: { "DELETE /projects/p1/draft?path=old.tex": undefined } });
  await screen.findByRole("region", { name: "Editor" });
  act(() => useEditor.setState({ tabs: [deletedTab("old.tex", "\\appendix\n")], active: "old.tex" }));

  await user.click(screen.getByRole("button", { name: "Discard draft…" }));
  let dialog = screen.getByRole("dialog", { name: "Discard draft" });
  expect(within(dialog).getByText(/can't be undone/)).toBeInTheDocument();
  // Cancel is the default, and changes nothing.
  expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
  await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(paths()).toEqual(["old.tex"]);
  expect(api.keys().filter((k) => k.startsWith("DELETE"))).toEqual([]);

  await user.click(screen.getByRole("button", { name: "Discard draft…" }));
  dialog = screen.getByRole("dialog", { name: "Discard draft" });
  await user.click(within(dialog).getByRole("button", { name: "Discard draft" }));
  await waitFor(() => expect(paths()).toEqual([]));
  expect(api.keys()).toContain("DELETE /projects/p1/draft?path=old.tex");
  // It doesn't come back from a kept copy either.
  await act(() => useEditor.getState().open("old.tex"));
  expect(paths()).toEqual([]);
});

test("deleted: a tab with no unsaved edits offers Close instead of Discard draft, and sends nothing", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor();
  await screen.findByRole("region", { name: "Editor" });
  act(() => useEditor.setState({ tabs: [{ ...deletedTab("old.tex", "x\n"), unsaved: false, draftAt: null }], active: "old.tex" }));
  expect(screen.queryByRole("button", { name: "Discard draft…" })).not.toBeInTheDocument();
  const before = api.calls.length;
  await user.click(screen.getByRole("button", { name: "Close" }));
  expect(paths()).toEqual([]);
  expect(api.calls.slice(before).filter((c) => c.key.includes("/projects/") && !c.key.startsWith("GET"))).toEqual([]);
});
