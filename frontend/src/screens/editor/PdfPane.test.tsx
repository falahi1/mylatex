import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import type { Problem } from "../../api/types";
import { useProblemsUi } from "../../problems";
import { useNotices } from "../Notices";
import { useBuild } from "../../stores/build";
import { useConnection } from "../../stores/connection";
import { useEditor } from "../../stores/editor";
import { renderEditor } from "../../test/editor";
import { mainFile, profile, project } from "../../test/fixtures";
import { requestShowInPdf } from "../../pdf/showInPdf";
import { toPdf, toSource } from "../../pdf/synctex";

vi.mock("../../pdf/synctex", () => ({ toSource: vi.fn(async () => {}), toPdf: vi.fn(async () => {}) }));

/** Pages in the PDF each url names, and the text of each page; pdf.js is replaced at the getDocument boundary. */
const counts: Record<string, number> = {};
const words: Record<string, string[]> = {};
vi.mock("pdfjs-dist", () => ({
  GlobalWorkerOptions: {},
  getDocument: ({ url }: { url: string }) => ({
    destroy: async () => {},
    promise: Promise.resolve({
      numPages: counts[url] ?? 1,
      getPage: async (n: number) => ({
        getViewport: ({ scale }: { scale: number }) => ({
          width: 612 * scale,
          height: 792 * scale,
          convertToViewportPoint: (x: number, y: number) => [x * scale, (792 - y) * scale],
        }),
        render: () => ({ promise: Promise.resolve(), cancel() {} }),
        getTextContent: async () => ({ items: [{ str: words[url]?.[n - 1] ?? "", hasEOL: false, transform: [10, 0, 0, 10, 72, 700] }], styles: {} }),
        cleanup: () => true,
      }),
      destroy: async () => {},
    }),
  }),
}));

const A = "/api/v1/builds/b1/pdf";
const B = "/api/v1/builds/b2/pdf";
const finished = (over: object = {}) => ({ at: "2026-11-08T14:07:00", durationMs: 2400, errors: 1, warnings: 0, ...over });
const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
const prob = (over: Partial<Problem> = {}): Problem => ({
  severity: "error",
  category: "latex_error",
  file: "main.tex",
  line: 3,
  message: "Undefined control sequence.",
  raw_excerpt: "",
  detail: null,
  ...over,
});
const set = (s: Partial<ReturnType<typeof useBuild.getState>>) => act(() => useBuild.setState(s));
const pageField = () => screen.getByRole("textbox", { name: "Page" }) as HTMLInputElement;
const zoomField = () => screen.getByRole("combobox", { name: "Zoom" }) as HTMLSelectElement;

beforeEach(() => {
  useBuild.getState().leave();
  counts[A] = 10;
  counts[B] = 10;
  delete words[A];
  delete words[B];
});
afterEach(() => {
  useBuild.getState().leave();
  useConnection.getState().reportSuccess();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function open(routes: Record<string, unknown> = {}) {
  const r = renderEditor({ routes });
  await screen.findByRole("region", { name: "Editor" });
  await act(async () => {});
  return r;
}

test("pdf pane keeps page and zoom across reloads", async () => {
  const user = userEvent.setup();
  await open();
  set({ state: "built", buildId: "b1", lastGoodPdfUrl: A, lastGoodAt: "2026-11-08T14:02:00", finished: finished({ errors: 0 }) });
  await waitFor(() => expect(screen.getByText("/ 10")).toBeInTheDocument());
  expect(useBuild.getState().finished?.pages).toBe(10);

  await user.clear(pageField());
  await user.type(pageField(), "4{Enter}");
  await user.selectOptions(zoomField(), "150");
  expect(pageField().value).toBe("4");

  set({ buildId: "b2", lastGoodPdfUrl: B, finished: finished({ at: "2026-11-08T14:09:00", errors: 0 }) });
  await waitFor(() => expect(useBuild.getState().finished?.pages).toBe(10));
  expect(pageField().value).toBe("4");
  expect(zoomField().value).toBe("150");
});

test("pdf pane clamps to the last page when the new PDF is shorter", async () => {
  const user = userEvent.setup();
  counts[B] = 3;
  await open();
  set({ state: "built", buildId: "b1", lastGoodPdfUrl: A, finished: finished({ errors: 0 }) });
  await waitFor(() => expect(screen.getByText("/ 10")).toBeInTheDocument());
  await user.clear(pageField());
  await user.type(pageField(), "8{Enter}");
  expect(pageField().value).toBe("8");

  set({ buildId: "b2", lastGoodPdfUrl: B, finished: finished({ at: "2026-11-08T14:09:00", errors: 0 }) });
  await waitFor(() => expect(screen.getByText("/ 3")).toBeInTheDocument());
  expect(pageField().value).toBe("3");
  expect(useBuild.getState().finished?.pages).toBe(3);
});

test("pdf pane: failure strip copy, Go to error jumps to the first error", async () => {
  const user = userEvent.setup();
  await open();
  const goTo = vi.fn(async () => {});
  useEditor.setState({ goTo });
  act(() => useProblemsUi.getState().setFiles(["main.tex"]));
  set({
    state: "failed",
    buildId: "b3",
    lastGoodPdfUrl: A,
    lastGoodAt: "2026-11-08T14:02:00",
    finished: finished(),
    problems: [prob({ severity: "warning", line: 1, message: "Overfull-ish" }), prob({ line: 7 })],
  });
  const text = `Last build failed at ${clock("2026-11-08T14:07:00")}. Showing the last good build, from ${clock("2026-11-08T14:02:00")}.`;
  const el = await screen.findByText((_, node) => node?.tagName === "P" && node.textContent === text);
  expect(el.closest("[role=status]")).not.toBeNull();
  await user.click(screen.getByRole("button", { name: "Go to error (F8)" }));
  expect(goTo).toHaveBeenCalledWith("main.tex", 7);
  // The PDF is still there under the strip.
  await waitFor(() => expect(screen.getByText("/ 10")).toBeInTheDocument());
});

test("pdf pane: failed with no good PDF shows the summary and the first error instead of a page", async () => {
  await open();
  set({ state: "failed", buildId: "b3", finished: finished(), problems: [prob({ message: "Missing $ inserted." })] });
  const pane = within(screen.getByRole("region", { name: "PDF preview" }));
  expect(await pane.findByText("Missing $ inserted.")).toBeInTheDocument();
  expect(pane.getByText(/Last build failed/)).toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: "Page" })).not.toBeInTheDocument();
});

test("pdf pane: no PDF yet hides page controls", async () => {
  await open();
  const pane = screen.getByRole("region", { name: "PDF preview" });
  expect(pane).toHaveTextContent("No PDF yet. Press Ctrl+Enter to compile main.tex.");
  expect(screen.queryByRole("textbox", { name: "Page" })).not.toBeInTheDocument();
  expect(screen.queryByRole("combobox", { name: "Zoom" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Open in reader" })).not.toBeInTheDocument();
});

test("pdf pane: after a switch to a main file not built yet, it says to compile it", async () => {
  await open();
  set({ projectBuilt: true });
  const pane = screen.getByRole("region", { name: "PDF preview" });
  expect(pane).toHaveTextContent("Compile main.tex to see it.");
  expect(pane).not.toHaveTextContent("No PDF yet");
  // Built, but its preview went when another profile's build kept the project's one preview.
  set({ state: "built", buildId: "b1", finished: finished({ errors: 0 }), lastGoodPdfUrl: null });
  expect(pane).toHaveTextContent("Compile main.tex to see it.");
});

test("pdf pane: with several profiles, the empty state names the profile too", async () => {
  const p = project({
    main_files: [mainFile({ profiles: [profile(), profile({ id: "pr2", name: "Draft" })] })],
    selected: { root_id: "r1", profile_id: "pr2" },
  });
  renderEditor({ project: p });
  await screen.findByRole("region", { name: "Editor" });
  await act(async () => {});
  set({ projectBuilt: true });
  expect(screen.getByRole("region", { name: "PDF preview" })).toHaveTextContent("Compile main.tex (Draft) to see it.");
});

test("save pdf disabled before a good build", async () => {
  await open();
  const button = screen.getByRole("button", { name: "Save PDF" });
  expect(button).toBeDisabled();
  expect(button).toHaveAttribute("title", "Nothing to save yet. Compile first.");
  set({ state: "built", buildId: "b1", lastGoodPdfUrl: A, finished: finished({ errors: 0 }) });
  await waitFor(() => expect(screen.getByRole("button", { name: "Save PDF" })).toBeEnabled());
  expect(screen.getByRole("button", { name: "Save PDF" })).toHaveAttribute("title", "Save PDF");
});

const noticeTexts = () => useNotices.getState().items.map((i) => i.text);

test("save pdf shows the saved notice", async () => {
  const user = userEvent.setup();
  useNotices.setState({ items: [] });
  const { api } = await open({ "POST /builds/b1/save-pdf": { saved: "C:\\Users\\a\\Documents\\LaTeX\\thesis\\thesis.pdf" } });
  set({ state: "built", buildId: "b1", lastGoodPdfUrl: A, finished: finished({ errors: 0 }) });
  await user.click(await screen.findByRole("button", { name: "Save PDF" }));
  await waitFor(() => expect(noticeTexts()).toEqual(["Saved thesis.pdf to C:\\Users\\a\\Documents\\LaTeX\\thesis."]));
  expect(api.keys()).toContain("POST /builds/b1/save-pdf");
});

test("save pdf says nothing when the dialog was cancelled", async () => {
  const user = userEvent.setup();
  useNotices.setState({ items: [] });
  const { api } = await open({ "POST /builds/b1/save-pdf": { cancelled: true } });
  set({ state: "built", buildId: "b1", lastGoodPdfUrl: A, finished: finished({ errors: 0 }) });
  await user.click(await screen.findByRole("button", { name: "Save PDF" }));
  await waitFor(() => expect(api.keys()).toContain("POST /builds/b1/save-pdf"));
  await waitFor(() => expect(screen.getByRole("button", { name: "Save PDF" })).toBeEnabled());
  expect(noticeTexts()).toEqual([]);
});

test("save pdf locked shows \"Nothing was saved: thesis.pdf is open in another program. Close it, then Save PDF again.\"", async () => {
  const user = userEvent.setup();
  const text = "Nothing was saved: thesis.pdf is open in another program. Close it, then Save PDF again.";
  await open({ "POST /builds/b1/save-pdf": () => new Response(JSON.stringify({ code: "file_locked", message: text }), { status: 423 }) });
  set({ state: "built", buildId: "b1", lastGoodPdfUrl: A, finished: finished({ errors: 0 }) });
  await user.click(await screen.findByRole("button", { name: "Save PDF" }));
  expect(await screen.findByText(text)).toBeInTheDocument();
});

test("save pdf: closing the window while the dialog is open closes the dialog", async () => {
  const user = userEvent.setup();
  const { api, unmount } = await open({
    "POST /builds/b1/save-pdf": () => new Promise<Response>(() => {}),
    "POST /dialog/folder/cancel": () => new Response(null, { status: 204 }),
  });
  set({ state: "built", buildId: "b1", lastGoodPdfUrl: A, finished: finished({ errors: 0 }) });
  await user.click(await screen.findByRole("button", { name: "Save PDF" }));
  await waitFor(() => expect(api.keys()).toContain("POST /builds/b1/save-pdf"));
  unmount();
  expect(api.keys()).toContain("POST /dialog/folder/cancel");
});

test("pdf pane: Open in reader shows the error text when the file is gone", async () => {
  const user = userEvent.setup();
  const { api } = await open({
    "POST /builds/b1/open-pdf": () =>
      new Response(JSON.stringify({ code: "not_found", message: "The PDF of this build no longer exists" }), { status: 404 }),
  });
  set({ state: "built", buildId: "b1", lastGoodPdfUrl: A, finished: finished({ errors: 0 }) });
  await user.click(await screen.findByRole("button", { name: "Open in reader" }));
  expect(await screen.findByText("The PDF of this build no longer exists")).toBeInTheDocument();
  expect(api.keys()).toContain("POST /builds/b1/open-pdf");
  // A polite notice, not an alert; the next successful load clears it.
  const note = screen.getByText("The PDF of this build no longer exists").closest("[role]");
  expect(note).toHaveAttribute("role", "status");
  set({ buildId: "b2", lastGoodPdfUrl: B, finished: finished({ at: "2026-11-08T14:09:00", errors: 0 }) });
  await waitFor(() => expect(screen.queryByText("The PDF of this build no longer exists")).not.toBeInTheDocument());
});

test("pdf pane: toolbar labels become icons below 1180 px (container query class present)", async () => {
  await open();
  set({ state: "built", buildId: "b1", lastGoodPdfUrl: A, finished: finished({ errors: 0 }) });
  const button = await screen.findByRole("button", { name: "Save PDF" });
  // The icon button keeps its name and a tooltip; only the visible label is hidden by the query.
  expect(button).toHaveAttribute("title", "Save PDF");
  expect(button.querySelector("[data-label]")).not.toBeNull();
  // The stylesheet's source text (the test runs from the frontend folder); no node types in the app's tsconfig.
  const fsName = "node:fs";
  const fs = (await import(/* @vite-ignore */ fsName)) as { readFileSync: (p: string, enc: string) => string };
  const css = fs.readFileSync("src/screens/editor/PdfPane.module.css", "utf8");
  expect(css).toMatch(/@container \(max-width: 1180px\)\s*\{[^}]*\[data-label\]\s*\{\s*display:\s*none/);
});

/** The PDF is shown (build b1) and its pages exist; jsdom has no layout, so every page sits at (0, 0). */
async function showPages() {
  await open();
  set({ state: "built", buildId: "b1", lastGoodPdfUrl: A, finished: finished({ errors: 0 }) });
  await waitFor(() => expect(screen.getByText("/ 10")).toBeInTheDocument());
  vi.mocked(toSource).mockClear();
  return screen.getByRole("region", { name: "PDF pages" });
}

test("pdf pane: Ctrl+mousedown on a page prevents the default, so no selection starts; a plain mousedown does not", async () => {
  const pages = await showPages();
  expect(fireEvent.mouseDown(pages, { ctrlKey: true })).toBe(false);
  expect(fireEvent.mouseDown(pages)).toBe(true);
});

test("pdf pane: Ctrl+click calls toSource with the build id of the PDF shown and the point", async () => {
  const pages = await showPages();
  fireEvent.mouseDown(pages, { ctrlKey: true, clientX: 0, clientY: 0 });
  fireEvent.click(pages, { ctrlKey: true, clientX: 0, clientY: 0 });
  expect(toSource).toHaveBeenCalledTimes(1);
  expect(toSource).toHaveBeenCalledWith("b1", 1, 0, 0);
});

test("pdf pane: Ctrl+click follows the PDF shown after a new build", async () => {
  const pages = await showPages();
  set({ buildId: "b2", lastGoodPdfUrl: B, finished: finished({ at: "2026-11-08T14:09:00", errors: 0 }) });
  await waitFor(() => expect(useBuild.getState().finished?.pages).toBe(10));
  fireEvent.mouseDown(pages, { ctrlKey: true });
  fireEvent.click(pages, { ctrlKey: true });
  expect(toSource).toHaveBeenCalledWith("b2", 1, 0, 0);
});

test("pdf pane: a Ctrl+drag of more than 4 px makes no jump, and 4 px still does", async () => {
  const pages = await showPages();
  fireEvent.mouseDown(pages, { ctrlKey: true, clientX: 0, clientY: 0 });
  fireEvent.click(pages, { ctrlKey: true, clientX: 5, clientY: 0 });
  expect(toSource).not.toHaveBeenCalled();
  fireEvent.mouseDown(pages, { ctrlKey: true, clientX: 0, clientY: 0 });
  fireEvent.click(pages, { ctrlKey: true, clientX: 0, clientY: 0 });
  expect(toSource).toHaveBeenCalledTimes(1);
});

test("pdf pane: a plain click makes no jump", async () => {
  const pages = await showPages();
  fireEvent.mouseDown(pages);
  fireEvent.click(pages);
  expect(toSource).not.toHaveBeenCalled();
});

test("pdf pane: Show in PDF has the spec tooltip, is an icon-capable button, and sends the cursor line of the active tab", async () => {
  await showPages();
  useEditor.setState({
    active: "main.tex",
    tabs: [{ path: "main.tex", cursor: { line: 12, column: 3 } } as never],
  });
  const button = screen.getByRole("button", { name: "Show in PDF" });
  expect(button).toHaveAttribute("title", "Show the cursor's line in the PDF (Ctrl+Alt+J). Ctrl+click the PDF to go to the source.");
  // jsdom has no container queries: the button shares its class with Open in reader (which the narrow rule turns into an icon), and its name is not the label's text.
  const reader = screen.getByRole("button", { name: "Open in reader" });
  expect(button.className).toBe(reader.className);
  const label = button.querySelector("[data-label]") as HTMLElement;
  expect(label.textContent).toBe("Show in PDF");
  expect(button.getAttribute("aria-label")).toBe("Show in PDF"); // the name survives with the label hidden
  fireEvent.click(button);
  await waitFor(() => expect(toPdf).toHaveBeenCalledTimes(1));
  expect(vi.mocked(toPdf).mock.calls[0].slice(0, 3)).toEqual(["b1", "main.tex", 12]);
});

test("pdf pane: with no PDF shown there is no Show in PDF button, and a request does nothing and says nothing", async () => {
  await open();
  vi.mocked(toPdf).mockClear();
  expect(screen.queryByRole("button", { name: "Show in PDF" })).toBeNull();
  act(() => requestShowInPdf("main.tex", 3));
  expect(toPdf).not.toHaveBeenCalled();
  expect(useNotices.getState().items).toEqual([]);
});

const searchField = () => screen.queryByRole("textbox", { name: "Search the PDF" }) as HTMLInputElement | null;

test("pdf pane: Ctrl+F with focus in the PDF pane opens the field; in the editor it does not", async () => {
  const pages = await showPages();
  fireEvent.keyDown(screen.getByRole("region", { name: "Editor" }), { key: "f", ctrlKey: true });
  expect(searchField()).toBeNull();
  pages.focus();
  expect(fireEvent.keyDown(pages, { key: "f", ctrlKey: true })).toBe(false); // the browser's own find does not open
  await waitFor(() => expect(searchField()).toHaveFocus());
  // Again from the toolbar while open: the field is focused and its text selected.
  fireEvent.change(searchField()!, { target: { value: "cat" } });
  const save = screen.getByRole("button", { name: "Save PDF" });
  save.focus();
  fireEvent.keyDown(save, { key: "F", ctrlKey: true });
  expect(searchField()).toHaveFocus();
  expect(searchField()!.selectionStart).toBe(0);
  expect(searchField()!.selectionEnd).toBe(3);
});

test("pdf pane: the search button opens the field; it follows the toolbar's wide/icon rule; Esc closes it", async () => {
  await showPages();
  const button = screen.getByRole("button", { name: "Search the PDF" });
  expect(button).toHaveAttribute("title", "Search the PDF (Ctrl+F)");
  expect(button.className).toBe(screen.getByRole("button", { name: "Open in reader" }).className);
  expect(button.querySelector("[data-label]")?.textContent).toBe("Search");
  fireEvent.click(button);
  expect(searchField()).toHaveFocus();
  fireEvent.keyDown(searchField()!, { key: "Escape" });
  expect(searchField()).toBeNull();
  expect(screen.getByRole("region", { name: "PDF pages" })).toHaveFocus();
});

test("pdf pane: after a rebuild the search field stays open and searches the new PDF", async () => {
  words[A] = ["a cat", "no", "cat"];
  words[B] = ["cat", "cat", "cat", "cat"];
  await showPages();
  fireEvent.click(screen.getByRole("button", { name: "Search the PDF" }));
  fireEvent.change(searchField()!, { target: { value: "cat" } });
  fireEvent.keyDown(searchField()!, { key: "Enter" });
  await waitFor(() => expect(screen.getByText("1 of 2")).toBeInTheDocument());
  set({ buildId: "b2", lastGoodPdfUrl: B, finished: finished({ at: "2026-11-08T14:09:00", errors: 0 }) });
  await waitFor(() => expect(screen.getByText("1 of 4")).toBeInTheDocument());
  expect(searchField()!.value).toBe("cat");
});
