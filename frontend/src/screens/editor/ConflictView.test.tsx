import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { EditorView } from "@codemirror/view";
import { useConnection } from "../../stores/connection";
import { useEditor } from "../../stores/editor";
import { useSettings } from "../../stores/settings";
import { renderEditor } from "../../test/editor";

const file = (path: string, content: string, hash: string) => ({ path, content, hash, encoding: "utf-8", eol: "lf", warnings: [] });
const draft = (path: string, content: string, base_hash: string) => ({
  path,
  content,
  base_hash,
  encoding: "utf-8",
  eol: "lf",
  saved_at: new Date(2026, 10, 8, 14, 9).toISOString(),
});
const conflict409 = () => new Response(JSON.stringify({ code: "conflict", message: "File changed on disk" }), { status: 409 });
const mergeSides = () =>
  [...document.querySelectorAll(".cm-mergeView .cm-editor")].map((el) => EditorView.findFromDOM(el as HTMLElement)!.state.doc.toString());
const tabOf = (path: string) => useEditor.getState().tabs.find((t) => t.path === path);

beforeEach(() => useConnection.getState().reportSuccess());
afterEach(() => vi.unstubAllGlobals());

test("save conflict opens conflict view, file untouched", async () => {
  let disk = file("main.tex", "base\n", "h1");
  const { api } = renderEditor({
    routes: {
      "GET /projects/p1/file?path=main.tex": () => disk,
      "PUT /projects/p1/file": conflict409,
      "POST /projects/p1/files/save-all": { saved: [], conflict: { path: "main.tex", disk_hash: "h2" } },
      "PUT /projects/p1/draft": undefined,
    },
  });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));
  act(() => useEditor.getState().setText("main.tex", "mine\n"));
  disk = file("main.tex", "theirs\n", "h2");
  await act(() => useEditor.getState().save("main.tex"));

  expect(await screen.findByRole("heading", { name: "main.tex changed outside the app" })).toBeInTheDocument();
  expect(screen.getByText(/Your unsaved edits are in this window\./)).toBeInTheDocument();
  expect(screen.getByText("Your text")).toBeInTheDocument();
  await waitFor(() => expect(mergeSides()).toEqual(["mine\n", "theirs\n"]));
  // The normal editor is out of the way while the choice is open.
  const plain = [...document.querySelectorAll(".cm-editor")].filter((el) => !el.closest(".cm-mergeView"));
  expect(plain).toHaveLength(1);
  expect(plain[0].closest("[hidden]")).toBeTruthy();

  // No further write until a choice is made: Ctrl+S and Save all both refuse.
  expect(await act(() => useEditor.getState().save("main.tex"))).toBe("conflict");
  expect(await act(() => useEditor.getState().saveAll())).toBe("conflict");
  expect(api.keys().filter((k) => k === "PUT /projects/p1/file")).toHaveLength(1);
  expect(api.keys()).not.toContain("POST /projects/p1/files/save-all");
});

test("conflict: keep mine, take the file, save mine as a copy", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({
    routes: {
      "GET /projects/p1/file?path=a.tex": file("a.tex", "A theirs\n", "ha2"),
      "GET /projects/p1/file?path=b.tex": file("b.tex", "B theirs\n", "hb2"),
      "GET /projects/p1/file?path=chapters/c.tex": file("chapters/c.tex", "C theirs\n", "hc2"),
      "GET /projects/p1/drafts": [
        draft("a.tex", "A mine\n", "ha1"),
        draft("b.tex", "B mine\n", "hb1"),
        draft("chapters/c.tex", "C mine\n", "hc1"),
      ],
      "DELETE /projects/p1/draft?path=b.tex": undefined,
      "DELETE /projects/p1/draft?path=chapters/c.tex": undefined,
      "PUT /projects/p1/file": (body: unknown) =>
        (body as { path: string }).path === "chapters/c (draft).tex" ? { hash: "hcopy", history_id: null } : { hash: "ha3", history_id: null },
      "PUT /projects/p1/draft": undefined,
    },
  });
  await screen.findByRole("region", { name: "Editor" });

  // Keep mine: your text on top of the new file, as unsaved edits.
  await act(() => useEditor.getState().open("a.tex"));
  expect(tabOf("a.tex")).toMatchObject({ state: "conflict" });
  await user.click(await screen.findByRole("button", { name: "Keep mine" }));
  expect(tabOf("a.tex")).toMatchObject({ text: "A mine\n", baseHash: "ha2", unsaved: true, state: "normal" });
  expect(screen.queryByRole("heading", { name: /changed outside the app/ })).not.toBeInTheDocument();
  expect(await act(() => useEditor.getState().save("a.tex"))).toBe("saved");
  expect(api.calls.find((c) => c.key === "PUT /projects/p1/file")?.body).toMatchObject({ path: "a.tex", content: "A mine\n", base_hash: "ha2" });

  // Take the file: the draft goes, the disk text comes in.
  await act(() => useEditor.getState().open("b.tex"));
  await user.click(await screen.findByRole("button", { name: "Take the file" }));
  await waitFor(() => expect(tabOf("b.tex")).toMatchObject({ text: "B theirs\n", baseHash: "hb2", unsaved: false, state: "normal" }));
  expect(api.keys()).toContain("DELETE /projects/p1/draft?path=b.tex");

  // Save mine as a copy: a new file next to it, then the file is taken.
  await act(() => useEditor.getState().open("chapters/c.tex"));
  await user.click(await screen.findByRole("button", { name: "Save mine as a copy…" }));
  const dialog = screen.getByRole("dialog", { name: "Save mine as a copy" });
  const name = within(dialog).getByRole("textbox", { name: "Name" });
  expect(name).toHaveValue("c (draft).tex");
  await user.click(within(dialog).getByRole("button", { name: "Save copy" }));
  await waitFor(() => expect(tabOf("chapters/c.tex")).toMatchObject({ text: "C theirs\n", unsaved: false, state: "normal" }));
  expect(api.calls.find((c) => (c.body as { path?: string } | undefined)?.path === "chapters/c (draft).tex")?.body).toEqual({
    path: "chapters/c (draft).tex",
    content: "C mine\n",
    base_hash: null,
    encoding: "utf-8",
    eol: "lf",
  });
  expect(api.keys()).toContain("DELETE /projects/p1/draft?path=chapters/c.tex");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("conflict: a copy name that is taken is refused in the dialog and nothing else changes", async () => {
  const user = userEvent.setup();
  const { api } = renderEditor({
    routes: {
      "GET /projects/p1/file?path=a.tex": file("a.tex", "A theirs\n", "ha2"),
      "GET /projects/p1/drafts": [draft("a.tex", "A mine\n", "ha1")],
      "PUT /projects/p1/file": conflict409,
    },
  });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("a.tex"));
  await user.click(await screen.findByRole("button", { name: "Save mine as a copy…" }));
  const dialog = screen.getByRole("dialog", { name: "Save mine as a copy" });
  await user.click(within(dialog).getByRole("button", { name: "Save copy" }));
  expect(await within(dialog).findByText(/already exists/)).toBeInTheDocument();
  expect(tabOf("a.tex")).toMatchObject({ text: "A mine\n", state: "conflict" });
  expect(api.keys().filter((k) => k.startsWith("DELETE"))).toEqual([]);
});

test("conflict: both sides follow editor.wrap, live", async () => {
  renderEditor({
    routes: {
      "GET /projects/p1/file?path=a.tex": file("a.tex", "A theirs\n", "ha2"),
      "GET /projects/p1/drafts": [draft("a.tex", "A mine\n", "ha1")],
    },
  });
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("a.tex"));
  await waitFor(() => expect(mergeSides()).toEqual(["A mine\n", "A theirs\n"]));
  const wrapping = () =>
    [...document.querySelectorAll(".cm-mergeView .cm-content")].map((el) => el.classList.contains("cm-lineWrapping"));
  expect(wrapping()).toEqual([true, true]);
  act(() => useSettings.setState({ values: { "editor.wrap": { value: false, source: "global" } } }));
  expect(wrapping()).toEqual([false, false]);
});
