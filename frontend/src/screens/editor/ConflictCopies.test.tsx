import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { EditorView } from "@codemirror/view";
import { useConnection } from "../../stores/connection";
import { renderEditor } from "../../test/editor";
import { treeFixture } from "../../test/fixtures";
import { mockApi } from "../../test/mockApi";
import { ConflictCopies } from "./ConflictCopies";

const file = (path: string, content: string) => ({ path, content, hash: "h", encoding: "utf-8", eol: "lf", warnings: [] });
const copies = [
  { copy: "main-LAPTOP7.tex", original: "main.tex" },
  { copy: "chapters/intro-PC2.tex", original: "chapters/intro.tex" },
];
const readRoutes = {
  "GET /projects/p1/file?path=main-LAPTOP7.tex": file("main-LAPTOP7.tex", "their text\n"),
  "GET /projects/p1/file?path=main.tex": file("main.tex", "my text\n"),
};
const mergeSides = () =>
  [...document.querySelectorAll(".cm-mergeView .cm-editor")].map((el) => EditorView.findFromDOM(el as HTMLElement)!.state.doc.toString());

beforeEach(() => useConnection.getState().reportSuccess());
afterEach(() => vi.unstubAllGlobals());

test("one banner per copy, with Compare and Dismiss", () => {
  mockApi({});
  render(<ConflictCopies projectId="p1" copies={copies.slice(0, 1)} onTrashed={vi.fn()} />);
  const banner = screen.getByRole("status");
  expect(banner).toHaveTextContent("OneDrive kept a conflicting copy of main.tex (main-LAPTOP7.tex).");
  expect(within(banner).getByRole("button", { name: "Compare…" })).toBeInTheDocument();
  expect(within(banner).getByRole("button", { name: "Dismiss" })).toBeInTheDocument();
});

test("dismiss hides only that copy's banner", async () => {
  const user = userEvent.setup();
  mockApi({});
  render(<ConflictCopies projectId="p1" copies={copies} onTrashed={vi.fn()} />);
  expect(screen.getAllByRole("status")).toHaveLength(2);
  await user.click(within(screen.getAllByRole("status")[0]).getByRole("button", { name: "Dismiss" }));
  const left = screen.getAllByRole("status");
  expect(left).toHaveLength(1);
  expect(left[0]).toHaveTextContent("chapters/intro-PC2.tex");
});

test("Compare shows both texts read-only, with the copy on the left", async () => {
  const user = userEvent.setup();
  const api = mockApi(readRoutes);
  render(<ConflictCopies projectId="p1" copies={copies.slice(0, 1)} onTrashed={vi.fn()} />);
  await user.click(screen.getByRole("button", { name: "Compare…" }));
  const dialog = await screen.findByRole("dialog", { name: "Compare main.tex with OneDrive's copy" });
  await waitFor(() => expect(mergeSides()).toEqual(["their text\n", "my text\n"]));
  expect(within(dialog).getByRole("button", { name: "Move copy to Recycle Bin" })).toBeInTheDocument();
  expect(within(dialog).getAllByRole("button", { name: "Close" }).length).toBeGreaterThan(0);
  expect(api.keys()).toEqual(
    expect.arrayContaining(["GET /projects/p1/file?path=main-LAPTOP7.tex", "GET /projects/p1/file?path=main.tex"]),
  );
  const views = [...dialog.querySelectorAll(".cm-mergeView .cm-editor")].map((el) => EditorView.findFromDOM(el as HTMLElement)!);
  expect(views.map((v) => v.state.readOnly)).toEqual([true, true]);
  expect(screen.getByLabelText("OneDrive's copy of main.tex")).toBeInTheDocument();
});

test("Move copy to Recycle Bin trashes the copy, closes the dialog and reloads", async () => {
  const user = userEvent.setup();
  const onTrashed = vi.fn();
  const api = mockApi({ ...readRoutes, "POST /projects/p1/file/trash": undefined });
  render(<ConflictCopies projectId="p1" copies={copies.slice(0, 1)} onTrashed={onTrashed} />);
  await user.click(screen.getByRole("button", { name: "Compare…" }));
  await user.click(await screen.findByRole("button", { name: "Move copy to Recycle Bin" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(api.calls.find((c) => c.key === "POST /projects/p1/file/trash")?.body).toEqual({ paths: ["main-LAPTOP7.tex"] });
  expect(onTrashed).toHaveBeenCalledTimes(1);
});

test("a failed trash shows the API message and keeps the dialog open", async () => {
  const user = userEvent.setup();
  const onTrashed = vi.fn();
  mockApi({
    ...readRoutes,
    "POST /projects/p1/file/trash": () => new Response(JSON.stringify({ code: "busy", message: "File is in use" }), { status: 409 }),
  });
  render(<ConflictCopies projectId="p1" copies={copies.slice(0, 1)} onTrashed={onTrashed} />);
  await user.click(screen.getByRole("button", { name: "Compare…" }));
  await user.click(await screen.findByRole("button", { name: "Move copy to Recycle Bin" }));
  const dialog = screen.getByRole("dialog");
  expect(await within(dialog).findByText(/File is in use/)).toBeInTheDocument();
  expect(onTrashed).not.toHaveBeenCalled();
});

test("a failed read shows the API message instead of the compare view", async () => {
  const user = userEvent.setup();
  mockApi({
    "GET /projects/p1/file?path=main-LAPTOP7.tex": () =>
      new Response(
        JSON.stringify({
          code: "cloud_file_unavailable",
          message: "main-LAPTOP7.tex is only in OneDrive and couldn't be downloaded. Start OneDrive or check your connection, then try again.",
          detail: { path: "main-LAPTOP7.tex" },
        }),
        { status: 503 },
      ),
    "GET /projects/p1/file?path=main.tex": file("main.tex", "my text\n"),
  });
  render(<ConflictCopies projectId="p1" copies={copies.slice(0, 1)} onTrashed={vi.fn()} />);
  await user.click(screen.getByRole("button", { name: "Compare…" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByText(/main-LAPTOP7\.tex is only in OneDrive and couldn't be downloaded/)).toBeInTheDocument();
  expect(document.querySelector(".cm-mergeView")).toBeNull();
});

test("the editor shows the tree's conflict copies and reloads the tree after a trash", async () => {
  const user = userEvent.setup();
  const tree = { ...treeFixture, conflict_copies: copies.slice(0, 1) };
  const { api } = renderEditor({ routes: { ...readRoutes, "GET /projects/p1/tree": tree, "POST /projects/p1/file/trash": undefined } });
  await screen.findByText(/OneDrive kept a conflicting copy of main\.tex/);
  const trees = () => api.keys().filter((k) => k === "GET /projects/p1/tree").length;
  const before = trees();
  await user.click(screen.getByRole("button", { name: "Compare…" }));
  await user.click(await screen.findByRole("button", { name: "Move copy to Recycle Bin" }));
  await waitFor(() => expect(trees()).toBeGreaterThan(before));
});

test("the dialog opens on Close, lists Close before the danger button, and keeps trash disabled while loading", async () => {
  const user = userEvent.setup();
  let release!: () => void;
  const gate = new Promise<void>((r) => (release = r));
  mockApi({
    "GET /projects/p1/file?path=main-LAPTOP7.tex": async () => {
      await gate;
      return file("main-LAPTOP7.tex", "their text\n");
    },
    "GET /projects/p1/file?path=main.tex": file("main.tex", "my text\n"),
  });
  render(<ConflictCopies projectId="p1" copies={copies.slice(0, 1)} onTrashed={vi.fn()} />);
  await user.click(screen.getByRole("button", { name: "Compare…" }));
  const dialog = await screen.findByRole("dialog");
  const footer = dialog.querySelector("footer")!;
  const buttons = within(footer).getAllByRole("button");
  expect(buttons.map((b) => b.textContent)).toEqual(["Close", "Move copy to Recycle Bin"]);
  expect(buttons[0]).toHaveFocus();
  expect(buttons[1]).toBeDisabled();
  release();
  await waitFor(() => expect(buttons[1]).toBeEnabled());
});
